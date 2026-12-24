[CmdletBinding()]
param([string]$ConfigFile = (Join-Path $PSScriptRoot "..\config\deployment.env"))
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$config = Import-DeploymentConfig $ConfigFile
$root = Get-PackageRoot
& (Join-Path $PSScriptRoot 'check.ps1') -ConfigFile $ConfigFile

$service = Join-Path $root 'Windows_Evaluator\service'
$venv = Join-Path $service '.venv'
python -m venv $venv
$python = Join-Path $venv 'Scripts\python.exe'
& $python -m pip install --upgrade pip
& $python -m pip install -r (Join-Path $service 'requirements.txt')

$sshTarget = "$($config.LINUX_SSH_USER)@$($config.LINUX_HOST)"
& ssh.exe -o BatchMode=yes -o ConnectTimeout=10 -p $config.LINUX_SSH_PORT $sshTarget 'echo ssh-ok'
if ($LASTEXITCODE -ne 0) {
    throw "Passwordless SSH is not ready. Configure an SSH key for $sshTarget, then rerun install.ps1."
}
Write-Host 'Windows Evaluator environment installed. Run start.ps1 next.'
