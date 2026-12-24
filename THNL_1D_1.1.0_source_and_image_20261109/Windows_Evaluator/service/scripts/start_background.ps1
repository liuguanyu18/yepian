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

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

# Resolve every path from this script, so the command works from any directory.
$ServiceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ControlRoot = Join-Path $ServiceRoot "runtime\service_manager"
$WatchdogPath = Join-Path $PSScriptRoot "service_watchdog.ps1"
$WatchdogPidPath = Join-Path $ControlRoot "watchdog.pid"
$SshPidPath = Join-Path $ControlRoot "ssh.pid"
$StopRequestPath = Join-Path $ControlRoot "stop.request"

New-Item -ItemType Directory -Path $ControlRoot -Force | Out-Null

function Get-LiveProcessFromPidFile {
    param([string]$PidFile)

    if (-not (Test-Path -LiteralPath $PidFile)) {
        return $null
    }

    $storedPid = 0
    $content = (Get-Content -LiteralPath $PidFile -Raw).Trim()
    if (-not [int]::TryParse($content, [ref]$storedPid)) {
        return $null
    }

    return Get-Process -Id $storedPid -ErrorAction SilentlyContinue
}

function Test-LocalService {
    param([int]$Port)

    try {
        $health = Invoke-RestMethod `
            -Method Get `
            -Uri "http://127.0.0.1:$Port/health" `
            -TimeoutSec 3
        return $health.status -eq "ok"
    }
    catch {
        return $false
    }
}

function Test-PortAvailable {
    param([int]$Port)

    $listener = [System.Net.Sockets.TcpListener]::new(
        [System.Net.IPAddress]::Loopback,
        $Port
    )
    try {
        $listener.Start()
        return $true
    }
    catch {
        return $false
    }
    finally {
        $listener.Stop()
    }
}

$existingWatchdog = Get-LiveProcessFromPidFile -PidFile $WatchdogPidPath
if (
    $null -ne $existingWatchdog `
    -and $existingWatchdog.ProcessName -in @("powershell", "pwsh")
) {
    Write-Host "The managed service is already running."
    Write-Host "Watchdog PID: $($existingWatchdog.Id)"
    Write-Host "Run .\scripts\status_background.ps1 to check both endpoints."
    exit 0
}

# Only these manager state files are removed. Job results are never touched.
Remove-Item -LiteralPath $WatchdogPidPath -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $SshPidPath -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $StopRequestPath -Force -ErrorAction SilentlyContinue

$PythonPath = (Get-Command python -ErrorAction Stop).Source
$SshPath = (Get-Command ssh.exe -ErrorAction Stop).Source

Write-Host "Checking Python dependencies..."
& $PythonPath -c "import fastapi, uvicorn"
if ($LASTEXITCODE -ne 0) {
    throw "The current Python environment does not contain fastapi and uvicorn."
}

# A healthy but unmanaged server is usually an older manually started Uvicorn.
if (Test-LocalService -Port $LocalServicePort) {
    $message = "127.0.0.1:$LocalServicePort already has an unmanaged "
    $message += "evaluator service. Stop the old service before running this script."
    throw $message
}
if (-not (Test-PortAvailable -Port $LocalServicePort)) {
    throw "Local port $LocalServicePort is already occupied by another process."
}

Write-Host "Checking passwordless SSH access..."
& $SshPath `
    -o BatchMode=yes `
    -o ConnectTimeout=10 `
    -o StrictHostKeyChecking=yes `
    -p $SshPort `
    "$SshUser@$SshHost" `
    "exit 0"
if ($LASTEXITCODE -ne 0) {
    throw @"
Passwordless SSH login failed. A hidden process cannot type a password.
First run this command in a normal terminal and finish SSH key setup:
ssh $SshUser@$SshHost -p $SshPort
The host must also be present in your SSH known_hosts file.
"@
}

$WatchdogArguments = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$WatchdogPath`"",
    "-ServiceRoot", "`"$ServiceRoot`"",
    "-PythonPath", "`"$PythonPath`"",
    "-SshPath", "`"$SshPath`"",
    "-SshUser", $SshUser,
    "-SshHost", $SshHost,
    "-SshPort", $SshPort,
    "-LocalServicePort", $LocalServicePort,
    "-RemoteForwardPort", $RemoteForwardPort
)

Write-Host "Starting the hidden watchdog..."
$watchdog = Start-Process `
    -FilePath "powershell.exe" `
    -ArgumentList $WatchdogArguments `
    -WindowStyle Hidden `
    -PassThru

Set-Content -LiteralPath $WatchdogPidPath -Value $watchdog.Id -Encoding ASCII

Write-Host "Waiting for the local service and reverse tunnel..."
$localReady = $false
$remoteReady = $false
for ($attempt = 1; $attempt -le 20; $attempt++) {
    Start-Sleep -Seconds 1
    $localReady = Test-LocalService -Port $LocalServicePort
    $managedSsh = Get-LiveProcessFromPidFile -PidFile $SshPidPath

    if ($localReady -and $null -ne $managedSsh) {
        & $SshPath `
            -o BatchMode=yes `
            -o ConnectTimeout=5 `
            -o StrictHostKeyChecking=yes `
            -p $SshPort `
            "$SshUser@$SshHost" `
            "curl -fsS --max-time 5 http://127.0.0.1:$RemoteForwardPort/health >/dev/null"
        $remoteReady = $LASTEXITCODE -eq 0
    }

    if ($localReady -and $remoteReady) {
        break
    }
}

if (-not ($localReady -and $remoteReady)) {
    Write-Warning "The watchdog started, but health checks did not pass within 20 seconds."
    Write-Host "Run .\scripts\status_background.ps1 and inspect:"
    Write-Host "  runtime\service_manager\watchdog.log"
    Write-Host "  runtime\service_manager\uvicorn.stderr.log"
    Write-Host "  runtime\service_manager\ssh.stderr.log"
    exit 1
}

Write-Host ""
Write-Host "Background service started successfully."
Write-Host "Windows endpoint: http://127.0.0.1:$LocalServicePort"
Write-Host "Linux 89 endpoint: http://127.0.0.1:$RemoteForwardPort"
Write-Host "Watchdog PID: $($watchdog.Id)"
Write-Host "This PowerShell window can now be closed."
