<#
.SYNOPSIS
  Build dist\DriveShift.exe (single file, no Python needed on the target PC).
.EXAMPLE
  .\scripts\build.ps1            # create .venv if needed, run tests, build
  .\scripts\build.ps1 -SkipTests
#>
param([switch]$SkipTests)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$venv = Join-Path $root '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $py)) {
    Write-Host 'Creating virtual environment (.venv)...' -ForegroundColor Cyan
    python -m venv $venv
    if ($LASTEXITCODE) { throw 'python -m venv failed. Install Python 3.10+ from python.org first.' }
}
& $py -m pip install --upgrade pip --quiet
& $py -m pip install -r requirements-dev.txt --quiet
if ($LASTEXITCODE) { throw 'pip install failed' }

if (-not (Test-Path 'src\driveshift\data\driveshift.ico')) { & $py scripts\make_icon.py }

if (-not $SkipTests) {
    Write-Host 'Running tests...' -ForegroundColor Cyan
    & $py -m pytest -q
    if ($LASTEXITCODE) { throw 'Tests failed; not building.' }
}

Write-Host 'Building DriveShift.exe...' -ForegroundColor Cyan
& $py -m PyInstaller --noconfirm --clean DriveShift.spec
if ($LASTEXITCODE) { throw "PyInstaller failed ($LASTEXITCODE)" }
$exe = Join-Path $root 'dist\DriveShift.exe'
'{0}  ({1:N1} MB)' -f $exe, ((Get-Item $exe).Length / 1MB)
