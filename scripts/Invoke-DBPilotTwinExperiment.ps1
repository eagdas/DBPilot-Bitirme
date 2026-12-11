param(
    [ValidateSet('run', 'prepare')][string]$Command = 'run',
    [ValidateSet('lab', 'adventureworks')][string]$Profile = 'lab',
    [ValidateSet('pilot', 'standard')][string]$ScenarioMatrix,
    [switch]$OverheadAudit,
    [switch]$ConfirmReadThroughput,
    [ValidateSet('pilot', 'study', 'stability-pilot', 'stability-study', 'stability-diagnostic', 'stability-commit', 'crossover-pilot', 'crossover-study', 'reliability-pilot', 'reliability-pilot-diagnostics', 'reliability-study', 'fixed-window-pilot', 'fixed-window-study')][string]$ScientificPhase,
    [string]$ScientificPilot,
    [ValidateSet('all', 'lab', 'adventureworks')][string]$ScenarioProfile = 'all',
    [ValidateSet(20, 40, 60, 80, 100)][int]$Calls = 20,
    [ValidateRange(1, 30)][int]$Runs = 1,
    [ValidateRange(1, 10000)][int]$Repetitions = 16,
    [ValidateRange(0, 10000)][int]$Warmups = 4
)

$ErrorActionPreference = 'Stop'
if (($OverheadAudit -and $ScenarioMatrix) -or ($ConfirmReadThroughput -and ($OverheadAudit -or $ScenarioMatrix))) {
    throw 'Deney kipleri ayri calistirilir.'
}
if ($ScientificPhase -and ($OverheadAudit -or $ScenarioMatrix -or $ConfirmReadThroughput)) { throw 'Bilimsel deney kipi ayri calistirilir.' }
if ($ScientificPhase -in @('study', 'stability-study', 'stability-commit', 'crossover-study', 'reliability-pilot-diagnostics', 'reliability-study', 'fixed-window-study') -and -not $ScientificPilot) { throw 'On kayitli onceki calisma yolu gerekir.' }
if (($ScientificPhase -like 'crossover-*' -or $ScientificPhase -like 'reliability-*' -or $ScientificPhase -like 'fixed-window-*') -and $Runs -ne 1) { throw 'Bu deney protokolu otomatik tekrar kabul etmez.' }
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
            if ($ScientificPhase) {
                $scientificModule = if ($ScientificPhase.StartsWith('stability-')) { 'dbpilot_twin.scientific.stability' } else { 'dbpilot_twin.scientific.study' }
                $scientificArgs = @('-m', $scientificModule, '--phase', ($ScientificPhase -replace '^stability-',''), '--label', "$id/$run")
                if ($ScientificPhase.StartsWith('crossover-')) {
                    $scientificArgs = @('-m', 'dbpilot_twin.scientific.crossover', '--phase', ($ScientificPhase -replace '^crossover-',''), '--label', "$id/$run")
                }
                if ($ScientificPhase.StartsWith('reliability-')) {
                    $scientificArgs = @('-m', 'dbpilot_twin.scientific.reliability', '--phase', ($ScientificPhase -replace '^reliability-',''), '--label', "$id/$run")
                }
                if ($ScientificPhase.StartsWith('fixed-window-')) {
                    $scientificArgs = @('-m', 'dbpilot_twin.scientific.fixed_window', '--phase', ($ScientificPhase -replace '^fixed-window-',''), '--label', "$id/$run")
                }
                if ($ScientificPhase -eq 'stability-diagnostic') {
                    $scientificArgs = @('-m', 'dbpilot_twin.scientific.stability_diagnostics', '--label', "$id/$run")
                }
                if ($ScientificPhase -eq 'stability-commit') {
                    $scientificArgs = @('-m', 'dbpilot_twin.scientific.stability_commit', '--label', "$id/$run", '--study', $ScientificPilot)
                }
                elseif ($ScientificPhase -eq 'stability-diagnostic' -and $ScientificPilot) { $scientificArgs += @('--study', $ScientificPilot) }
                elseif ($ScientificPilot) { $scientificArgs += @('--pilot', $ScientificPilot) }
                & $python @scientificArgs
            }
            elseif ($ConfirmReadThroughput) {
                & $python -m dbpilot_twin.confirm_read_throughput --label "$id/$run"
            }
            elseif ($OverheadAudit) {
                & $python -m dbpilot_twin.audit_overhead --label "$id/$run"
            }
            elseif ($ScenarioMatrix) {
                & $python -m dbpilot_twin.scenario --matrix $ScenarioMatrix --profile $ScenarioProfile --calls $Calls --label "$id/$run"
            }
            else {
                & $python -m dbpilot_twin $Command --profile $Profile --repetitions $Repetitions --warmups $Warmups `
                    --collector-state $collectorState --label "$id/$run"
            }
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
