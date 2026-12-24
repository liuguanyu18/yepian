[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$ServiceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ControlRoot = Join-Path $ServiceRoot "runtime\service_manager"
$WatchdogPidPath = Join-Path $ControlRoot "watchdog.pid"
$StopRequestPath = Join-Path $ControlRoot "stop.request"

if (-not (Test-Path -LiteralPath $WatchdogPidPath)) {
    Write-Host "No managed background service was found."
    exit 0
}

$watchdogPid = 0
$content = (Get-Content -LiteralPath $WatchdogPidPath -Raw).Trim()
if (-not [int]::TryParse($content, [ref]$watchdogPid)) {
    Write-Host "The watchdog PID file is invalid; removing it."
    Remove-Item -LiteralPath $WatchdogPidPath -Force
    exit 0
}

$watchdog = Get-Process -Id $watchdogPid -ErrorAction SilentlyContinue
if ($null -eq $watchdog) {
    Write-Host "The watchdog is not running; removing stale manager state."
    Remove-Item -LiteralPath $WatchdogPidPath -Force
    exit 0
}

# The watchdog checks this file every three seconds and then stops both children.
Set-Content -LiteralPath $StopRequestPath -Value "stop" -Encoding ASCII
Write-Host "Stop requested. Waiting for the watchdog to clean up both processes..."

for ($attempt = 1; $attempt -le 20; $attempt++) {
    Start-Sleep -Seconds 1
    if ($null -eq (Get-Process -Id $watchdogPid -ErrorAction SilentlyContinue)) {
        Write-Host "The evaluator service and SSH tunnel have stopped."
        exit 0
    }
}

Write-Warning "The watchdog did not exit within 20 seconds."
Write-Host "Inspect runtime\service_manager\watchdog.log before forcing any PID to stop."
exit 1
