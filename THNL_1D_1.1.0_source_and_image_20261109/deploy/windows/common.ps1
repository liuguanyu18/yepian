Set-StrictMode -Version Latest

function Get-PackageRoot {
    return (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
}

function Import-DeploymentConfig {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "Configuration not found: $Path. Copy deployment.example.env to deployment.env first."
    }
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $Path) {
        $text = $line.Trim()
        if (-not $text -or $text.StartsWith('#')) { continue }
        $parts = $text.Split('=', 2)
        if ($parts.Count -eq 2) { $values[$parts[0].Trim()] = $parts[1].Trim() }
    }
    $required = @('LINUX_HOST','LINUX_SSH_PORT','LINUX_SSH_USER','WINDOWS_EVALUATOR_PORT','LINUX_TUNNEL_PORT')
    foreach ($name in $required) {
        $value = [string]$values[$name]
        if ([string]::IsNullOrWhiteSpace($value) -or $value.Contains('<') -or $value.Contains('>')) {
            throw "Set $name in $Path"
        }
    }
    return $values
}
