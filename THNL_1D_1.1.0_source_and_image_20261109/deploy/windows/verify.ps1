[CmdletBinding()]
param([string]$ConfigFile = (Join-Path $PSScriptRoot "..\config\deployment.env"))
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$config = Import-DeploymentConfig $ConfigFile

$health = Invoke-RestMethod -Uri "http://127.0.0.1:$($config.WINDOWS_EVALUATOR_PORT)/health" -TimeoutSec 10
if ($health.status -ne 'ok' -or -not $health.exe_exists -or -not $health.default_input_exists) {
    throw "Evaluator health check failed: $($health | ConvertTo-Json -Compress)"
}
$target = "$($config.LINUX_SSH_USER)@$($config.LINUX_HOST)"
& ssh.exe -o BatchMode=yes -p $config.LINUX_SSH_PORT $target `
    "curl -fsS http://127.0.0.1:$($config.LINUX_TUNNEL_PORT)/health >/dev/null"
if ($LASTEXITCODE -ne 0) { throw 'Linux cannot reach the Evaluator through the reverse tunnel.' }
Write-Host 'Windows Evaluator and reverse tunnel verification passed.'
