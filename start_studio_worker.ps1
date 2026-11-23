# Automation Studio worker watchdog for Windows (OPS-015) — PowerShell equivalent of
# start_studio_worker.sh, same restart policy: a worker that had been up for
# WATCHDOG_HEALTHY_SECONDS (default 60) is restarted after WATCHDOG_MIN_BACKOFF seconds
# (default 3); one that dies almost immediately is retried with a doubling delay up to
# WATCHDOG_MAX_BACKOFF (default 60) instead of every few seconds forever.
#
# Run from the project's root folder (the one with app.py and .venv\):
#   powershell -ExecutionPolicy Bypass -File start_studio_worker.ps1
# Leave the window open (or run it under Task Scheduler / NSSM — see below) — closing
# it stops the watchdog and the worker it started. Ctrl+C stops both cleanly.
#
# This script only supervises the process; it does not install anything. Before the
# first run:
#   .venv\Scripts\python.exe -m pip install -r requirements-worker.txt
#   .venv\Scripts\python.exe -m playwright install chromium
#
# To keep this running after you log off, register it as a Scheduled Task set to run
# "whether user is logged on or not":
#   schtasks /create /tn "QAVA Studio Worker" /sc onstart /rl highest ^
#     /tr "powershell -ExecutionPolicy Bypass -File C:\erp-ai-demo\start_studio_worker.ps1"
# (adjust the path; run that command once from an elevated prompt). NSSM is the other
# common option if you'd rather manage it as a Windows service.

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "No .venv found at $venvPython -- run windows_setup.ps1 first." -ForegroundColor Red
    exit 1
}

function Env-Or-Default($name, $default) {
    $v = [System.Environment]::GetEnvironmentVariable($name)
    if ([string]::IsNullOrEmpty($v)) { return $default }
    return $v
}

$MinBackoff      = [int](Env-Or-Default "WATCHDOG_MIN_BACKOFF" 3)
$MaxBackoff      = [int](Env-Or-Default "WATCHDOG_MAX_BACKOFF" 60)
$HealthySeconds  = [int](Env-Or-Default "WATCHDOG_HEALTHY_SECONDS" 60)
$WorkerName      = Env-Or-Default "STUDIO_WORKER_NAME" "demo-1"
$Concurrency     = Env-Or-Default "STUDIO_WORKER_CONCURRENCY" "1"
$env:LOG_FILE    = Env-Or-Default "STUDIO_WORKER_LOG_FILE" "studio_worker.log"
$env:LOG_STDOUT  = Env-Or-Default "LOG_STDOUT" "false"

function Timestamp { Get-Date -Format "yyyy-MM-dd HH:mm:ss" }

$stopping = $false
$currentProcess = $null
[Console]::TreatControlCAsInput = $false
Register-EngineEvent PowerShell.Exiting -Action {
    if ($currentProcess -and -not $currentProcess.HasExited) {
        try { $currentProcess.Kill() } catch {}
    }
} | Out-Null

$backoff = $MinBackoff
while (-not $stopping) {
    $started = Get-Date
    Write-Host "[$(Timestamp)] Starting Studio worker (name=$WorkerName concurrency=$Concurrency)..."
    $currentProcess = Start-Process -FilePath $venvPython `
        -ArgumentList @("-m", "core.automation_studio.worker", "--name", $WorkerName, "--concurrency", $Concurrency) `
        -NoNewWindow -PassThru
    try {
        Wait-Process -Id $currentProcess.Id
        $exitCode = $currentProcess.ExitCode
    } catch {
        # Wait-Process throws if Ctrl+C already tore the process down; treat as a normal exit.
        $exitCode = -1
    }
    $ran = [int]((Get-Date) - $started).TotalSeconds
    if ($ran -ge $HealthySeconds) { $backoff = $MinBackoff }
    Write-Host "[$(Timestamp)] Studio worker exited (code $exitCode) after ${ran}s. Restarting in ${backoff}s..."
    Start-Sleep -Seconds $backoff
    if ($ran -lt $HealthySeconds) {
        $backoff = [Math]::Min($backoff * 2, $MaxBackoff)
    }
}
