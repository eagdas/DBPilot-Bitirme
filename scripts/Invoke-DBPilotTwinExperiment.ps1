param(
    [ValidateSet('run', 'prepare')][string]$Command = 'run',
    [ValidateRange(1, 30)][int]$Runs = 1,
    [ValidateRange(1, 10000)][int]$Repetitions = 16,
    [ValidateRange(0, 10000)][int]$Warmups = 4
)

$ErrorActionPreference = 'Stop'
$workspace = Split-Path -Parent $PSScriptRoot
$engine = Join-Path $workspace 'lab/twin_engine'
$python = Join-Path $engine '.venv/Scripts/python.exe'
$output = Join-Path $workspace '.dbpilot-experiments'
$runtime = Join-Path $workspace '.dbpilot-stage2'
$validation = Join-Path $workspace '.dbpilot-validation'
$sdk = Join-Path $validation 'tools/dotnet-10.0.404/dotnet.exe'
$appSuffix = 'bin/DBPilot.Sample.Sqlite/debug/DBPilot.Sample.Sqlite.dll'
$appPaths = @((Join-Path $validation "artifacts-stage3a/$appSuffix"), (Join-Path $validation "artifacts/$appSuffix"))
$panelUrl = 'http://127.0.0.1:5275'
$launcher = Join-Path $PSScriptRoot 'Start-DBPilotLocal.ps1'
$pidPath = Join-Path $runtime 'panel.pid'

function Find-LocalPanel {
    $listeners = @([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
        Where-Object Port -eq 5275)
    if ($listeners.Count -eq 0) { return $null }
    if ($listeners.Count -ne 1 -or $listeners[0].Address.ToString() -ne '127.0.0.1' -or
        -not (Test-Path -LiteralPath $pidPath)) { throw 'Panel dinleyicisi dogrulanamadi.' }
    $panelId = [int](Get-Content -LiteralPath $pidPath)
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$panelId"
    if (-not $process -or $process.ExecutablePath -ne $sdk -or $process.CommandLine -notlike "*--urls $panelUrl*") {
        throw 'Panel kimligi dogrulanamadi.'
    }
    $knownApp = @($appPaths | Where-Object { $process.CommandLine -like "*$_*" })
    if ($knownApp.Count -ne 1) { throw 'Panel derlemesi dogrulanamadi.' }
    [pscustomobject]@{ id = $panelId; collectors = $process.CommandLine -like '*--DBPilot:Jobs:TopSqlDelta=*' }
}

function Restart-LocalPanel([bool]$EnableCollectors) {
    & $launcher -Restart -LabCollectors:$EnableCollectors | Out-Host
    $panel = Find-LocalPanel
    if (-not $panel -or $panel.collectors -ne $EnableCollectors) { throw 'Panel toplayici durumu dogrulanamadi.' }
    return $panel
}

if (-not (Test-Path -LiteralPath $python)) { throw 'Deney sanal ortamini kurun. Ayrintilar STAGE_3B_REPORT.md dosyasinda.' }
New-Item -ItemType Directory -Force -Path $output | Out-Null
$guard = [IO.File]::Open((Join-Path $output 'runner.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
$id = [guid]::NewGuid().ToString('N')
$evidence = [ordered]@{ id = $id; before = $null; during = $null; after = $null; restored = $false; exit_code = $null }
$restore = $false
try {
    $evidence.before = Find-LocalPanel
    $evidence.during = $evidence.before
    if ($evidence.before -and $evidence.before.collectors) {
        $restore = $true
        $evidence.during = Restart-LocalPanel $false
    }
    $collectorState = if ($evidence.during) { 'web-only' } else { 'panel-stopped' }
    $env:PYTHONUTF8 = '1'
    Push-Location $engine
    try {
        for ($run = 1; $run -le $Runs; $run++) {
            & $python -m dbpilot_twin $Command --repetitions $Repetitions --warmups $Warmups `
                --collector-state $collectorState --label "$id/$run"
            $evidence.exit_code = $LASTEXITCODE
            if ($LASTEXITCODE -ne 0) { break }
        }
    }
    finally { Pop-Location }
}
finally {
    try {
        $evidence.after = if ($restore) { Restart-LocalPanel $true } else { Find-LocalPanel }
        $evidence.restored = $true
    }
    finally {
        try {
            $evidence | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $output "panel-$id.json") -Encoding UTF8
        }
        finally { $guard.Dispose() }
    }
}
exit $evidence.exit_code
