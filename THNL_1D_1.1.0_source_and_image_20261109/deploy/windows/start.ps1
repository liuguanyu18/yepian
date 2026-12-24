[CmdletBinding()]
param([string]$ConfigFile = (Join-Path $PSScriptRoot "..\config\deployment.env"))
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$config = Import-DeploymentConfig $ConfigFile
$root = Get-PackageRoot
$service = Join-Path $root 'Windows_Evaluator\service'
$venvScripts = Join-Path $service '.venv\Scripts'
if (-not (Test-Path -LiteralPath (Join-Path $venvScripts 'python.exe'))) { throw 'Run install.ps1 first.' }
$env:Path = "$venvScripts;$env:Path"
& (Join-Path $service 'scripts\start_background.ps1') `
    -SshUser $config.LINUX_SSH_USER `
    -SshHost $config.LINUX_HOST `
    -SshPort ([int]$config.LINUX_SSH_PORT) `
    -LocalServicePort ([int]$config.WINDOWS_EVALUATOR_PORT) `
    -RemoteForwardPort ([int]$config.LINUX_TUNNEL_PORT)
