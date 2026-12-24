[CmdletBinding()]
param([string]$ConfigFile = (Join-Path $PSScriptRoot "..\config\deployment.env"))
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$config = Import-DeploymentConfig $ConfigFile
$root = Get-PackageRoot

$checksumManifest = Join-Path $root 'PACKAGE_CHECKSUMS_SHA256.txt'
if (-not (Test-Path -LiteralPath $checksumManifest)) { throw 'Package checksum manifest is missing.' }
foreach ($line in Get-Content -LiteralPath $checksumManifest) {
    if ($line -notmatch '^([0-9a-fA-F]{64})\s{2}(.+)$') { continue }
    $expected = $Matches[1].ToLowerInvariant()
    $relativePath = $Matches[2] -replace '/', '\'
    $target = Join-Path $root $relativePath
    if (-not (Test-Path -LiteralPath $target)) { throw "Checksum target is missing: $relativePath" }
    $actual = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $expected) { throw "Checksum mismatch: $relativePath" }
}

if (-not [Environment]::Is64BitOperatingSystem) { throw 'Only 64-bit Windows is supported.' }
foreach ($command in @('python.exe','ssh.exe')) {
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) { throw "Missing command: $command" }
}
foreach ($path in @(
    (Join-Path $root 'Windows_Evaluator\release\1D_Design.exe'),
    (Join-Path $root 'Windows_Evaluator\service\default_input.json'),
    (Join-Path $root 'Windows_Evaluator\service\requirements.txt')
)) {
    if (-not (Test-Path -LiteralPath $path)) { throw "Required package file missing: $path" }
}
$network = Test-NetConnection -ComputerName $config.LINUX_HOST -Port ([int]$config.LINUX_SSH_PORT) -WarningAction SilentlyContinue
if (-not $network.TcpTestSucceeded) { throw "Cannot reach Linux SSH at $($config.LINUX_HOST):$($config.LINUX_SSH_PORT)" }
Write-Host 'Windows preflight passed.'
