#Requires -Version 7.4

param(
    [Parameter(Mandatory = $true)]
    [string]$WheelDirectory
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
Set-StrictMode -Version Latest

if (-not $IsWindows -or -not $env:RUNNER_TEMP -or -not $env:pythonLocation) {
    throw 'This smoke test requires the native Windows runner and setup-python.'
}
$wheels = @(Get-ChildItem -LiteralPath $WheelDirectory -Filter 'pdf_workbench-*.whl' -File)
if ($wheels.Count -ne 1) {
    throw "Expected one freshly built PDF Workbench wheel, found $($wheels.Count)."
}
$wheel = $wheels[0]
$hash = (Get-FileHash -LiteralPath $wheel.FullName -Algorithm SHA256).Hash
Write-Host "Wheel: $($wheel.Name)  SHA-256: $hash"

$env:PYTHONHOME = $null
$env:PYTHONPATH = $null
$env:PYTHONNOUSERSITE = '1'

$scratch = Join-Path $env:RUNNER_TEMP "PDF Workbench smoke $([guid]::NewGuid().ToString('N'))"
$null = New-Item -ItemType Directory -Path $scratch
$venv = Join-Path $scratch 'clean venv'
$outside = Join-Path $scratch 'unrelated working directory'
$null = New-Item -ItemType Directory -Path $outside
$env:PDF_WORKBENCH_CONFIG = Join-Path $scratch 'no config.json'

$basePython = Join-Path $env:pythonLocation 'python.exe'
& $basePython -I -m venv $venv
$venvPython = Join-Path $venv 'Scripts\python.exe'
& $venvPython -I -m pip --isolated --disable-pip-version-check --no-input install $wheel.FullName
& $venvPython -I -m pip --isolated --disable-pip-version-check check

# Use pip's Windows console launcher, not run.py or an import from the checkout.
$console = Join-Path $venv 'Scripts\pdf-workbench.exe'
Push-Location -LiteralPath $outside
try {
    $cover = 'Smoke cover.pdf'
    & $console cover --title 'Native Windows smoke' -o $cover
    $report = & $console info $cover --json
    $info = ConvertFrom-Json -InputObject ($report -join [Environment]::NewLine)
    if ($info.pages -ne 1) {
        throw "Expected a one-page PDF cover, found $($info.pages) pages."
    }
    Write-Host 'Native console smoke passed: generated and inspected a one-page PDF.'
} finally {
    Pop-Location
}
