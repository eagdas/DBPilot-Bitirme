param(
    [switch]$CopyPassword,
    [switch]$LabCollectors,
    [switch]$Restart
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security

$workspace = Split-Path -Parent $PSScriptRoot
$validation = Join-Path $workspace '.dbpilot-validation'
$runtime = Join-Path $workspace '.dbpilot-stage2'
$passwordPath = Join-Path $runtime 'panel-password.dpapi'
$keyPath = Join-Path $runtime 'master-key.dpapi'
$url = 'http://127.0.0.1:5275'
$username = 'dbpilot-local'
$scope = [Security.Cryptography.DataProtectionScope]::CurrentUser
$pidPath = Join-Path $runtime 'panel.pid'

function Read-ProtectedText([string]$path) {
    $bytes = [IO.File]::ReadAllBytes($path)
    $plain = [Security.Cryptography.ProtectedData]::Unprotect($bytes, $null, $scope)
    return [Text.Encoding]::UTF8.GetString($plain)
}

function Get-CryptoRandomBytes([int]$length) {
    $bytes = [byte[]]::new($length)
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) }
    finally { $generator.Dispose() }
    return ,$bytes
}

function Initialize-ProtectedText([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) {
        $value = [Convert]::ToBase64String((Get-CryptoRandomBytes 32))
        $bytes = [Text.Encoding]::UTF8.GetBytes($value)
        $protected = [Security.Cryptography.ProtectedData]::Protect($bytes, $null, $scope)
        $file = [IO.File]::Open($path, [IO.FileMode]::CreateNew)
        try { $file.Write($protected, 0, $protected.Length) }
        finally { $file.Dispose() }
    }
    return Read-ProtectedText $path
}

if ($CopyPassword) {
    if (-not (Test-Path -LiteralPath $passwordPath)) { throw 'Start the panel first.' }
    Set-Clipboard -Value (Read-ProtectedText $passwordPath)
    Write-Output 'DBPilot panel password copied to the clipboard.'
    return
}

$sdk = Join-Path $validation 'tools/dotnet-10.0.404/dotnet.exe'
$sample = 'bin/DBPilot.Sample.Sqlite/debug/DBPilot.Sample.Sqlite.dll'
$localizedApp = Join-Path $validation "artifacts-stage3a/$sample"
$baselineApp = Join-Path $validation "artifacts/$sample"
$app = if (Test-Path -LiteralPath $localizedApp) { $localizedApp } else { $baselineApp }
if (-not (Test-Path -LiteralPath $sdk) -or -not (Test-Path -LiteralPath $app)) {
    throw 'The Stage 1 portable SDK and compiled SQLite sample are required.'
}

$listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
if ($listeners.Port -contains 5275) {
    if (-not $Restart -or -not (Test-Path -LiteralPath $pidPath)) { throw 'TCP port 5275 is already in use.' }
    $previousId = [int](Get-Content -LiteralPath $pidPath)
    $previous = Get-CimInstance Win32_Process -Filter "ProcessId=$previousId"
    $knownApp = @($localizedApp, $baselineApp) | Where-Object { $previous.CommandLine -like "*$_*--urls $url*" }
    if (-not $previous -or $previous.ExecutablePath -ne $sdk -or -not $knownApp) {
        throw 'The process recorded for port 5275 is not this DBPilot panel.'
    }
    $previousProcess = Get-Process -Id $previousId
    Stop-Process -InputObject $previousProcess -ErrorAction Stop
    if (-not $previousProcess.WaitForExit(8000)) { throw 'The previous DBPilot panel did not stop.' }
}

[void](New-Item -ItemType Directory -Force -Path $runtime)
$metadata = Join-Path $runtime 'metadata.sqlite'
if ((Test-Path -LiteralPath $metadata) -and -not (Test-Path -LiteralPath $keyPath)) {
    throw 'The existing SQLite metadata requires its original master key.'
}

$password = Initialize-ProtectedText $passwordPath
$masterKey = Initialize-ProtectedText $keyPath
$salt = Get-CryptoRandomBytes 16
$iterations = 100000
$derive = [Security.Cryptography.Rfc2898DeriveBytes]::new($password, $salt, $iterations, [Security.Cryptography.HashAlgorithmName]::SHA256)
try { $hash = $derive.GetBytes(32) }
finally { $derive.Dispose() }
$passwordHash = 'pbkdf2${0}${1}${2}' -f $iterations, [Convert]::ToBase64String($salt), [Convert]::ToBase64String($hash)

$settings = Join-Path $runtime 'appsettings.json'
if (-not (Test-Path -LiteralPath $settings)) {
    @{ DBPilot = @{ Jobs = @{ SlowSql = ''; Deadlock = '' }; Mcp = @{ ApiKey = '' } } } |
        ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $settings -Encoding UTF8
}

$env:DOTNET_CLI_HOME = $validation
$env:DOTNET_NOLOGO = '1'
$env:ASPNETCORE_ENVIRONMENT = 'Production'
$env:DOTNET_ENVIRONMENT = 'Production'
$env:DBPilot__ConnectionString = "Data Source=$metadata"
$env:DBPilot__Auth__Secret = $masterKey
$env:DBPilot__Auth__Username = $username
$env:DBPilot__Auth__PasswordHash = $passwordHash
$env:DBPilot__Roles__Web = 'true'
$env:DBPilot__Roles__Collector = [string][bool]$LabCollectors
$env:DBPilot__AutoInitSchema = 'true'
$env:DBPilot__Mcp__ApiKey = ' '

$launchId = [guid]::NewGuid().ToString('N')
$stdout = Join-Path $runtime "panel-$launchId.log"
$stderr = Join-Path $runtime "panel-$launchId.error.log"
$launchArguments = @('"' + $app + '"', '--urls', $url)
if ($LabCollectors) {
    foreach ($job in 'SessionSample','SampleFlush','Deadlock','SlowSql','Housekeeping','QueryPlan') {
        $launchArguments += "--DBPilot:Jobs:$job="
    }
    $launchArguments += '"--DBPilot:Jobs:IndexSnapshot=0 10 3 * * ?"'
    $launchArguments += '"--DBPilot:Jobs:InstanceMetrics=0/10 * * * * ?"'
    $launchArguments += '"--DBPilot:Jobs:TopSqlDelta=0 * * * * ?"'
}
$process = Start-Process -FilePath $sdk -ArgumentList $launchArguments `
    -WorkingDirectory $runtime -RedirectStandardOutput $stdout -RedirectStandardError $stderr -WindowStyle Hidden -PassThru

try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 25 -and -not $ready -and -not $process.HasExited; $attempt++) {
        try {
            $probe = Invoke-RestMethod -Uri "$url/health" -TimeoutSec 2
            $ready = $probe.status -eq 'ok'
        }
        catch { Start-Sleep -Milliseconds 350 }
    }
    if (-not $ready) { throw "Panel start failed. See $stderr and $stdout." }

    $session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    $login = Invoke-RestMethod -Uri "$url/api/login" -Method Post -ContentType 'application/json' `
        -Body (@{ username = $username; password = $password } | ConvertTo-Json -Compress) -WebSession $session -TimeoutSec 4
    $page = Invoke-WebRequest -UseBasicParsing -Uri "$url/login" -TimeoutSec 4
    if ($login.code -ne 0 -or $session.Cookies.Count -lt 1 -or $page.Content -notmatch '/assets/[^" ]+\.js') {
        throw 'The panel page or login could not be verified.'
    }
    $instances = Invoke-RestMethod -Uri "$url/api/instances" -WebSession $session -TimeoutSec 4
    if ($instances.code -ne 0) { throw 'The SQLite-backed instance list could not be verified.' }

    Set-Content -LiteralPath $pidPath -Value $process.Id -Encoding ASCII
    [pscustomobject]@{
        Url = "$url/login"; Username = $username; ProcessId = $process.Id
        RegisteredInstances = $instances.data.total; ApplicationPath = $app
    }
}
catch {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -ErrorAction SilentlyContinue }
    throw
}
