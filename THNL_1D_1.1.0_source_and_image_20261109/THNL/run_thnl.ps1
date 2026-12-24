[CmdletBinding(DefaultParameterSetName = "File")]
param(
    [Parameter(ParameterSetName = "File")]
    [string]$InputFile = "input_example.md",

    [Parameter(Mandatory, ParameterSetName = "Text")]
    [string]$Input
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$root = $PSScriptRoot
$envFile = Join-Path $root "config\.env"
$configFile = Join-Path $root "config\config.yaml"
$examplesDir = Join-Path $root "examples"
$workspaceDir = Join-Path $root "workspace"

foreach ($path in @($envFile, $configFile, $examplesDir, $workspaceDir)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required THNL path does not exist: $path"
    }
}

$dockerArgs = @(
    "run", "--rm",
    "--env-file", $envFile,
    "-v", "${envFile}:/app/subsystems/thnl/.env:ro",
    "-v", "${configFile}:/app/subsystems/thnl/config.yaml:ro",
    "-v", "${examplesDir}:/input:ro",
    "-v", "${workspaceDir}:/app/subsystems/thnl/workspace",
    "thnl:1.5-p0"
)

if ($PSCmdlet.ParameterSetName -eq "Text") {
    $dockerArgs += @("--input", $Input)
}
else {
    if ([System.IO.Path]::IsPathRooted($InputFile) -or $InputFile -match "(^|[\\/])\.\.([\\/]|$)") {
        throw "InputFile must be a path relative to the examples directory."
    }
    if (-not (Test-Path -LiteralPath (Join-Path $examplesDir $InputFile))) {
        throw "Input file does not exist: $(Join-Path $examplesDir $InputFile)"
    }
    $containerInput = "/input/" + ($InputFile -replace "\\", "/")
    $dockerArgs += @("--input-file", $containerInput)
}

& docker @dockerArgs
exit $LASTEXITCODE
