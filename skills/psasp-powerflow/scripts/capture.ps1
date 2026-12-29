param(
    [Parameter(Mandatory=$true)][string]$Root,
    [ValidateRange(0,60)][int]$Delay=5,
    [string]$Python='',
    [string]$Options
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'A Windows desktop is required.' }
function Resolve-CapturePython([string]$Requested) {
    if ($Requested) { return $Requested }
    if ($env:LOCALAPPDATA) {
        $venvPy = Join-Path $env:LOCALAPPDATA 'PSASP-Powerflow\venv\Scripts\python.exe'
        if (Test-Path -LiteralPath $venvPy -PathType Leaf) {
            $item = Get-Item -LiteralPath $venvPy -Force
            if (-not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                return $venvPy
            }
        }
    }
    $cwd = (Get-Location).ProviderPath.TrimEnd('\')
    foreach ($name in @('python.exe', 'python')) {
        $cmds = Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue
        foreach ($c in $cmds) {
            $src = $c.Source
            if (-not $src -or $src -match '\\WindowsApps\\') { continue }
            $dir = Split-Path -Parent $src
            if ($dir.TrimEnd('\') -ieq $cwd) { continue }
            $item = Get-Item -LiteralPath $src -Force -ErrorAction SilentlyContinue
            if (-not $item -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
            return $src
        }
    }
    throw 'Python runtime not found. Pass -Python explicitly.'
}
$resolvedPy = Resolve-CapturePython $Python
$prevUtf8 = $env:PYTHONUTF8
$prevIoEnc = $env:PYTHONIOENCODING
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
try {
    $cmd = @('-E', '-s', '-B', '-X', 'utf8', (Join-Path $PSScriptRoot 'pf.py'), 'capture', '--root', $Root)
    if ($Options) { $cmd += @('--options', $Options) }
    Write-Host "Switch to the verified application now. Capturing in $Delay seconds."
    Start-Sleep -Seconds $Delay
    & $resolvedPy @cmd
    if ($LASTEXITCODE -ne 0) { throw "Capture failed ($LASTEXITCODE)" }
} finally {
    if ($null -eq $prevUtf8) { Remove-Item Env:PYTHONUTF8 -ErrorAction SilentlyContinue } else { $env:PYTHONUTF8 = $prevUtf8 }
    if ($null -eq $prevIoEnc) { Remove-Item Env:PYTHONIOENCODING -ErrorAction SilentlyContinue } else { $env:PYTHONIOENCODING = $prevIoEnc }
}
