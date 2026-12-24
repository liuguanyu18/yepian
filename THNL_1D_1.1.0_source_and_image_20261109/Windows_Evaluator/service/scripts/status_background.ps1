[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$SshUser,
    [Parameter(Mandatory = $true)]
    [string]$SshHost,
    [int]$SshPort = 22,
    [int]$LocalServicePort = 8080,
    [int]$RemoteForwardPort = 18080
)

$ErrorActionPreference = "Continue"
Set-StrictMode -Version 2.0

$ServiceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ControlRoot = Join-Path $ServiceRoot "runtime\service_manager"
$allHealthy = $true

function Show-ManagedProcess {
    param(
        [string]$Name,
        [string]$PidFile
    )

    if (-not (Test-Path -LiteralPath $PidFile)) {
        Write-Host "${Name}: no PID file"
        return $false
    }

    $storedPid = 0
    $content = (Get-Content -LiteralPath $PidFile -Raw).Trim()
    if (-not [int]::TryParse($content, [ref]$storedPid)) {
        Write-Host "${Name}: invalid PID file"
        return $false
    }

    $process = Get-Process -Id $storedPid -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        Write-Host "${Name}: not running (stale PID=$storedPid)"
        return $false
    }

    Write-Host "${Name}: running, PID=$storedPid, process=$($process.ProcessName)"
    return $true
}

if (-not (Show-ManagedProcess `
    -Name "Watchdog" `
    -PidFile (Join-Path $ControlRoot "watchdog.pid"))) {
    $allHealthy = $false
}
if (-not (Show-ManagedProcess `
    -Name "Uvicorn" `
    -PidFile (Join-Path $ControlRoot "uvicorn.pid"))) {
    $allHealthy = $false
}
if (-not (Show-ManagedProcess `
    -Name "SSH tunnel" `
    -PidFile (Join-Path $ControlRoot "ssh.pid"))) {
    $allHealthy = $false
}

Write-Host ""
try {
    $localHealth = Invoke-RestMethod `
        -Uri "http://127.0.0.1:$LocalServicePort/health" `
        -TimeoutSec 5
    Write-Host "Windows health check: OK (status=$($localHealth.status))"
}
catch {
    Write-Host "Windows health check: FAILED"
    $allHealthy = $false
}

$ssh = (Get-Command ssh.exe -ErrorAction SilentlyContinue).Source
if ($null -eq $ssh) {
    Write-Host "Linux 89 health check: FAILED (ssh.exe was not found)"
    exit 1
}

& $ssh `
    -o BatchMode=yes `
    -o ConnectTimeout=5 `
    -o StrictHostKeyChecking=yes `
    -p $SshPort `
    "$SshUser@$SshHost" `
    "curl -fsS --max-time 5 http://127.0.0.1:$RemoteForwardPort/health"

if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "Linux 89 health check: OK"
}
else {
    Write-Host ""
    Write-Host "Linux 89 health check: FAILED"
    $allHealthy = $false
}

if ($allHealthy) {
    exit 0
}
exit 1
