[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$ServiceRoot,

    [Parameter(Mandatory = $true)]
    [string]$PythonPath,

    [Parameter(Mandatory = $true)]
    [string]$SshPath,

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

$ControlRoot = Join-Path $ServiceRoot "runtime\service_manager"
$WatchdogPidPath = Join-Path $ControlRoot "watchdog.pid"
$UvicornPidPath = Join-Path $ControlRoot "uvicorn.pid"
$SshPidPath = Join-Path $ControlRoot "ssh.pid"
$StopRequestPath = Join-Path $ControlRoot "stop.request"
$WatchdogLogPath = Join-Path $ControlRoot "watchdog.log"
$UvicornStdoutPath = Join-Path $ControlRoot "uvicorn.stdout.log"
$UvicornStderrPath = Join-Path $ControlRoot "uvicorn.stderr.log"
$SshStdoutPath = Join-Path $ControlRoot "ssh.stdout.log"
$SshStderrPath = Join-Path $ControlRoot "ssh.stderr.log"

New-Item -ItemType Directory -Path $ControlRoot -Force | Out-Null

function Write-WatchdogLog {
    param([string]$Message)

    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content `
        -LiteralPath $WatchdogLogPath `
        -Value "$timestamp $Message" `
        -Encoding UTF8
}

function Start-Uvicorn {
    Write-WatchdogLog "Starting Uvicorn on 127.0.0.1:$LocalServicePort."

    $process = Start-Process `
        -FilePath $PythonPath `
        -ArgumentList @(
            "-m", "uvicorn",
            "app.main:app",
            "--host", "127.0.0.1",
            "--port", $LocalServicePort
        ) `
        -WorkingDirectory $ServiceRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $UvicornStdoutPath `
        -RedirectStandardError $UvicornStderrPath `
        -PassThru

    Set-Content -LiteralPath $UvicornPidPath -Value $process.Id -Encoding ASCII
    Write-WatchdogLog "Uvicorn started, PID=$($process.Id)."
    return $process
}

function Start-SshTunnel {
    $forward = "127.0.0.1:${RemoteForwardPort}:127.0.0.1:$LocalServicePort"
    Write-WatchdogLog "Starting reverse SSH tunnel: $forward."

    $process = Start-Process `
        -FilePath $SshPath `
        -ArgumentList @(
            "-NT",
            "-o", "BatchMode=yes",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=3",
            "-o", "TCPKeepAlive=yes",
            "-o", "StrictHostKeyChecking=yes",
            "-R", $forward,
            "-p", $SshPort,
            "$SshUser@$SshHost"
        ) `
        -WindowStyle Hidden `
        -RedirectStandardOutput $SshStdoutPath `
        -RedirectStandardError $SshStderrPath `
        -PassThru

    Set-Content -LiteralPath $SshPidPath -Value $process.Id -Encoding ASCII
    Write-WatchdogLog "SSH tunnel started, PID=$($process.Id)."
    return $process
}

function Stop-ManagedProcess {
    param(
        [System.Diagnostics.Process]$Process,
        [string]$Name
    )

    if ($null -eq $Process) {
        return
    }

    $Process.Refresh()
    if (-not $Process.HasExited) {
        Write-WatchdogLog "Stopping $Name process tree, PID=$($Process.Id)."
        & taskkill.exe /PID $Process.Id /T /F 2>&1 | Out-Null
    }
}

# A named mutex prevents two watchdogs from managing the same service.
$mutex = New-Object `
    System.Threading.Mutex($false, "Local\OneDDesignEvaluatorWatchdog")
$mutexAcquired = $false
$uvicornProcess = $null
$sshProcess = $null

try {
    try {
        $mutexAcquired = $mutex.WaitOne(0)
    }
    catch [System.Threading.AbandonedMutexException] {
        $mutexAcquired = $true
    }

    if (-not $mutexAcquired) {
        Write-WatchdogLog "Another watchdog is already running; exiting."
        exit 0
    }

    Set-Content -LiteralPath $WatchdogPidPath -Value $PID -Encoding ASCII
    Remove-Item -LiteralPath $StopRequestPath -Force -ErrorAction SilentlyContinue
    Write-WatchdogLog "Watchdog started, PID=$PID."

    while (-not (Test-Path -LiteralPath $StopRequestPath)) {
        if ($null -eq $uvicornProcess) {
            $uvicornProcess = Start-Uvicorn
        }
        else {
            $uvicornProcess.Refresh()
            if ($uvicornProcess.HasExited) {
                $message = "Uvicorn exited with code $($uvicornProcess.ExitCode); "
                $message += "restarting in 3 seconds."
                Write-WatchdogLog $message
                Start-Sleep -Seconds 3
                $uvicornProcess = Start-Uvicorn
            }
        }

        if ($null -eq $sshProcess) {
            # Give Uvicorn a short head start before creating the tunnel.
            Start-Sleep -Seconds 2
            $sshProcess = Start-SshTunnel
        }
        else {
            $sshProcess.Refresh()
            if ($sshProcess.HasExited) {
                $message = "SSH tunnel exited with code $($sshProcess.ExitCode); "
                $message += "restarting in 5 seconds."
                Write-WatchdogLog $message
                Start-Sleep -Seconds 5
                $sshProcess = Start-SshTunnel
            }
        }

        Start-Sleep -Seconds 3
    }

    Write-WatchdogLog "Stop request received."
}
catch {
    Write-WatchdogLog "Watchdog fatal error: $($_.Exception.Message)"
}
finally {
    Stop-ManagedProcess -Process $sshProcess -Name "SSH tunnel"
    Stop-ManagedProcess -Process $uvicornProcess -Name "Uvicorn"

    Remove-Item -LiteralPath $WatchdogPidPath -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $UvicornPidPath -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $SshPidPath -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $StopRequestPath -Force -ErrorAction SilentlyContinue

    if ($mutexAcquired) {
        $mutex.ReleaseMutex()
    }
    $mutex.Dispose()
    Write-WatchdogLog "Watchdog stopped."
}
