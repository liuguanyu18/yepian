$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
& (Join-Path $root 'Windows_Evaluator\service\scripts\stop_background.ps1')
