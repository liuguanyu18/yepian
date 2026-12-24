[CmdletBinding()]
param(
    [string]$CondaEnv = "evaluator",
    [string]$BindAddress = "0.0.0.0",
    [int]$Port = 8080,
    [switch]$OpenFirewall,
    [string]$AllowedRemoteAddress
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$root = $PSScriptRoot
$serviceDir = Join-Path $root "service"
if (-not (Test-Path -LiteralPath $serviceDir)) {
    throw "Windows Evaluator service directory not found: $serviceDir"
}

if ($OpenFirewall) {
    if ([string]::IsNullOrWhiteSpace($AllowedRemoteAddress)) {
        throw "-OpenFirewall requires -AllowedRemoteAddress <LinuxServerIP>."
    }
    $ruleName = "THNL Windows Evaluator TCP $Port"
    if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule `
            -DisplayName $ruleName `
            -Direction Inbound `
            -Action Allow `
            -Protocol TCP `
            -LocalPort $Port `
            -RemoteAddress $AllowedRemoteAddress | Out-Null
    }
}

Set-Location $serviceDir
Write-Host "Starting Windows Evaluator on ${BindAddress}:${Port}"
Write-Host "For cross-machine deployment, restrict Windows Firewall source IP to the Linux server."

# conda run avoids relying on Activate.ps1 state in Task Scheduler/service contexts.
& conda run -n $CondaEnv python -m uvicorn app.main:app --host $BindAddress --port $Port
exit $LASTEXITCODE
