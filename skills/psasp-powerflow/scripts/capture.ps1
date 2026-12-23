param(
    [Parameter(Mandatory=$true)][string]$Root,
    [ValidateRange(0,60)][int]$Delay=5,
    [string]$Python='python',
    [string]$Options
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'A Windows desktop is required.' }
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$cmd = @((Join-Path $PSScriptRoot 'pf.py'), 'capture', '--root', $Root)
if ($Options) { $cmd += @('--options', $Options) }
Write-Host "Switch to the verified application now. Capturing in $Delay seconds."
Start-Sleep -Seconds $Delay
& $Python @cmd
if ($LASTEXITCODE -ne 0) { throw "Capture failed ($LASTEXITCODE)" }
