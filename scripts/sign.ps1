<# Sign the portable build using an installed Windows code-signing certificate. #>
param(
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{40}$')][string]$Thumbprint,
    [string]$SignTool = 'signtool.exe',
    [string]$TimestampUrl = 'https://timestamp.digicert.com'
)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\dist\DriveShift.exe')).Path
& $SignTool sign /sha1 $Thumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $exe
if ($LASTEXITCODE -ne 0) { throw 'Signing failed.' }
& $SignTool verify /pa $exe
if ($LASTEXITCODE -ne 0) { throw 'Signature verification failed.' }
