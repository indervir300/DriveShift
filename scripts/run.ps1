<#
.SYNOPSIS
  Run DriveShift from source. Extra arguments are passed through, e.g.
  .\scripts\run.ps1 scan
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
    python -m venv (Join-Path $root '.venv')
    & $py -m pip install -r (Join-Path $root 'requirements.txt') --quiet
}
$env:PYTHONPATH = Join-Path $root 'src'
& $py -m driveshift @args
exit $LASTEXITCODE
