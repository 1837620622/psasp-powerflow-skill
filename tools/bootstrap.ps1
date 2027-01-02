#Requires -Version 5.1
# Per-user installer. Run from 01-install.cmd after extracting the complete ZIP.
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
$quiet = $env:PSASP_NONINTERACTIVE -eq '1'
$logFile = $null
$exitStatus = 1
$utf8 = [Text.UTF8Encoding]::new($false)

function Write-InstallLog([string]$Message) {
    # Remove credentials embedded in package-index URLs, including query strings.
    $safe = $Message -replace '(?i)(https?://)[^/\s]+@', '$1***@'
    $safe = $safe -replace '(?i)(https?://[^?\s]+)\?\S+', '$1?***'
    if ($logFile) {
        [IO.File]::AppendAllText($logFile, $safe + [Environment]::NewLine, $utf8)
    }
    if (-not $quiet) { Write-Host $safe }
}

function Invoke-InstallStep([string]$Title, [string]$Program, [string[]]$Arguments) {
    Write-InstallLog $Title
    # Windows PowerShell treats redirected native stderr as ErrorRecord objects.
    # A warning must not hide the actual process exit code.
    $previous = $ErrorActionPreference
    $global:LASTEXITCODE = -1
    try {
        $ErrorActionPreference = 'Continue'
        & $Program @Arguments 2>&1 | ForEach-Object {
            Write-InstallLog ([string]$_)
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($null -eq $code -or $code -ne 0) { throw "$Title 失败，退出码 $code" }
}

function Test-TrustedExecutable([string]$Program) {
    if (-not $Program -or $Program -notmatch '^[A-Za-z]:\\' -or $Program -match '(?i)[\\/]WindowsApps[\\/]') {
        return $false
    }
    try {
        $item = Get-Item -LiteralPath $Program -Force -ErrorAction Stop
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            return $false
        }
        $full = [IO.Path]::GetFullPath($item.FullName)
        $cwd = [IO.Path]::GetFullPath((Get-Location).Path).TrimEnd('\')
        if ([IO.Path]::GetDirectoryName($full).TrimEnd('\') -ieq $cwd) {
            return $false
        }
        foreach ($blocked in @($source, $work)) {
            if (-not $blocked) { continue }
            $prefix = [IO.Path]::GetFullPath($blocked).TrimEnd('\') + '\'
            if ($full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
                return $false
            }
        }
        return $true
    } catch { return $false }
}

function Get-PythonMinor([string]$Program, [switch]$Virtual) {
    # Ignore Store aliases, links and untrusted working/source directories before probing.
    if (-not (Test-TrustedExecutable $Program)) { return }
    $probe = 'import sys,venv,ensurepip; print(sys.version_info.minor if sys.version_info.major == 3 else 0)'
    if ($Virtual) {
        $probe = 'import os,sys; assert sys.prefix != sys.base_prefix and os.path.samefile(sys.prefix,sys.argv[1]); ' + $probe
    }
    try {
        $ErrorActionPreference = 'Continue'
        $reply = & $Program -I -X utf8 -c $probe $venv 2>$null
        if ($LASTEXITCODE -eq 0 -and "$reply" -match '^(11|12|13)$') {
            return [int]$reply
        }
    } catch { return }
}

function Get-PythonCandidates {
    foreach ($name in 'python.exe', 'python3.exe') {
        foreach ($item in (Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue)) {
            $item.Source
        }
    }
    foreach ($minor in '12', '13', '11') {
        foreach ($parent in "$env:LOCALAPPDATA\Programs\Python", $env:ProgramFiles) {
            if ($parent) { Join-Path $parent "Python3$minor\python.exe" }
        }
        foreach ($hive in 'HKCU:', 'HKLM:') {
            $key = Get-Item -LiteralPath "$hive\Software\Python\PythonCore\3.$minor\InstallPath" -ErrorAction SilentlyContinue
            if ($key) {
                $exe = $key.GetValue('ExecutablePath')
                if ($exe) { $exe }
                elseif ($key.GetValue('')) { Join-Path ($key.GetValue('')) 'python.exe' }
            }
        }
    }
    # List registered interpreter paths only. Do not invoke py with a version selector.
    foreach ($cmd in (Get-Command py.exe -CommandType Application -All -ErrorAction SilentlyContinue)) {
        if (-not (Test-TrustedExecutable $cmd.Source)) { continue }
        $ErrorActionPreference = 'Continue'
        $lines = & $cmd.Source '-0p' 2>$null
        foreach ($line in $lines) {
            if ($line -match '(?i)([A-Z]:\\.+\\python\.exe)\s*$') { $Matches[1] }
        }
    }
}

function Find-LocalPython {
    $secondChoice = $null
    $seen = @{}
    foreach ($file in (Get-PythonCandidates)) {
        if (-not $file -or $seen.ContainsKey($file)) { continue }
        $seen[$file] = $true
        $minor = Get-PythonMinor $file
        if ($minor -eq 12) { return $file }
        if ($minor -and -not $secondChoice) { $secondChoice = $file }
    }
    return $secondChoice
}

function Request-UserPython {
    $helpText = '未找到可用的 Python 3.11 至 3.13。请从 https://www.python.org/downloads/windows/ 安装 Python 3.12 和 pip，再重新运行 01-install.cmd。'
    if ($quiet) { throw $helpText }
    $winget = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\winget.exe'
    if (-not (Test-Path -LiteralPath $winget -PathType Leaf)) {
        throw "未找到 Windows 应用安装程序 winget。$helpText"
    }
    $answer = Read-Host '未找到可用 Python。是否同意 Python 和 winget 源的许可条款，并用 winget 仅为当前用户安装 Python 3.12？输入 Y 继续，直接回车取消'
    if ($answer -notin @('y', 'yes')) { throw "已取消安装。$helpText" }
    $installArgs = @('install', '--id', 'Python.Python.3.12', '--exact', '--source', 'winget',
                     '--scope', 'user', '--silent', '--disable-interactivity', '--no-upgrade',
                     '--accept-package-agreements', '--accept-source-agreements')
    try {
        Invoke-InstallStep '通过 winget 安装当前用户的 Python 3.12' $winget $installArgs
    } catch {
        throw "$($_.Exception.Message) $helpText"
    }
    $found = Find-LocalPython
    if (-not $found) { throw "安装后尚未检测到 Python，请重新打开 01-install.cmd。$helpText" }
    return $found
}

try {
    try { [Console]::OutputEncoding = $utf8 } catch { }
    $OutputEncoding = $utf8
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONHOME = $null
    $env:PYTHONPATH = $null
    $env:PYLAUNCHER_ALLOW_INSTALL = $null
    $env:PYLAUNCHER_ALWAYS_INSTALL = $null
    $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'
    $env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
    $env:PIP_NO_INPUT = '1'
    $env:PIP_REQUIRE_VIRTUALENV = '1'
    $env:PIP_USER = '0'
    $env:PIP_TARGET = $null
    $env:PIP_PREFIX = $null

    $base = Join-Path $env:LOCALAPPDATA 'PSASP-Powerflow'
    $logs = Join-Path $base 'logs'
    [void][IO.Directory]::CreateDirectory($logs)
    $logFile = Join-Path $logs ("install-{0}-{1}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss-fff'), $PID)
    Write-InstallLog "PSASP Powerflow 安装日志 $logFile"
    foreach ($name in 'requirements.txt', 'selfcheck.py', 'install.py', 'tools\clients.py',
                        'skills\psasp-powerflow\SKILL.md', 'skills\psasp-powerflow\scripts\windows_test.py',
                        'skills\psasp-powerflow\scripts\mcp_once.py',
                        'skills\psasp-powerflow\scripts\collect_drawings.py', 'requirements-powsybl.txt') {
        if (-not (Test-Path -LiteralPath (Join-Path $source $name) -PathType Leaf)) {
            throw "缺少 $name，请先完整解压下载包。"
        }
    }

    $work = $env:PSASP_WORKSPACE
    if ([string]::IsNullOrWhiteSpace($work)) { $work = Join-Path $env:USERPROFILE 'PSASP-Work' }
    if ($work -notmatch '^[a-zA-Z]:[\\/]') { throw 'PSASP_WORKSPACE 需要本机盘符和完整目录。' }
    $work = [IO.Path]::GetFullPath($work)
    if ($work -eq [IO.Path]::GetPathRoot($work) -or $work.TrimEnd('\') -eq $env:USERPROFILE.TrimEnd('\')) {
        throw '请将 PSASP_WORKSPACE 指向单独的工作文件夹。'
    }
    $work = $work.TrimEnd('\')
    $venv = Join-Path $base 'venv'
    $python = Join-Path $venv 'Scripts\python.exe'
    Write-InstallLog "工作区 $work"

    if (Test-Path -LiteralPath $venv) {
        $item = Get-Item -LiteralPath $venv -Force
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            -not (Test-Path -LiteralPath (Join-Path $venv 'pyvenv.cfg') -PathType Leaf)) {
            throw "目录 $venv 不是可识别的虚拟环境，已保留原文件，请核对。"
        }
    }
    if (-not (Get-PythonMinor $python -Virtual)) {
        $interpreter = Find-LocalPython
        if (-not $interpreter) { $interpreter = Request-UserPython }
        if (Test-Path -LiteralPath $venv) {
            $backup = "$venv.backup-" + [guid]::NewGuid().ToString('N')
            [IO.Directory]::Move($venv, $backup)
            Write-InstallLog "旧虚拟环境无法使用，已保留在 $backup"
        }
        Invoke-InstallStep "使用 $interpreter 创建虚拟环境" $interpreter @('-I', '-X', 'utf8', '-m', 'venv', $venv)
        if (-not (Get-PythonMinor $python -Virtual)) { throw "虚拟环境校验失败，请查看 $venv" }
    }
    Write-InstallLog "虚拟环境 $python"
    if (-not (Test-Path -LiteralPath (Join-Path $venv 'Lib\site-packages\pip\__init__.py') -PathType Leaf)) {
        Invoke-InstallStep '修复虚拟环境中的 pip' $python @('-I', '-m', 'ensurepip', '--upgrade')
    }
    $requirements = Join-Path $source 'requirements.txt'
    Invoke-InstallStep '检查并补齐依赖' $python @('-I', '-X', 'utf8', '-m', 'pip', 'install', '--no-cache-dir', '--no-input', '-r', $requirements)
    if ($env:PSASP_WITH_POWSYBL -eq '1') {
        $extra = Join-Path $source 'requirements-powsybl.txt'
        Invoke-InstallStep '安装可选 PowSyBl 原生接口' $python @('-I', '-X', 'utf8', '-m', 'pip', 'install', '--no-cache-dir', '--only-binary=:all:', '-r', $extra)
    }
    Invoke-InstallStep '验证依赖版本' $python @('-I', '-X', 'utf8', '-m', 'pip', 'check')
    Invoke-InstallStep '检查 CLI 和 MCP' $python @((Join-Path $source 'selfcheck.py'), '--root', $work)
    $installArgs = @(
        (Join-Path $source 'install.py'), '--client', 'all', '--upgrade', '--workspace', $work, '--verify-installed'
    )
    $runtimeOnly = $env:PSASP_RUNTIME_ONLY -eq '1'
    if ($runtimeOnly) {
        $installArgs += '--runtime-only'
        Write-InstallLog '只配置运行环境。技能安装、更新和客户端设置由 CC Switch 管理。'
    } elseif ($env:PSASP_REGISTER_MCP -eq '1') {
        $installArgs += '--auto-register'
    } else {
        Write-InstallLog '保留客户端现有 MCP 配置。需要注册时可设置 PSASP_REGISTER_MCP=1 再运行安装。'
    }
    $step = if ($runtimeOnly) { '复核运行环境' } else { '安装客户端技能并生成配置模板' }
    Invoke-InstallStep $step $python $installArgs
    $report = Join-Path $base 'install-check.json'
    if (-not (Test-Path -LiteralPath $report -PathType Leaf)) { throw '未生成安装后自检记录。' }
    # The automatic updater suppresses the installer log. Show only known status values.
    if ($quiet) {
        $previousMcp = ([IO.File]::ReadAllText($report, $utf8) | ConvertFrom-Json).existing_mcp
        foreach ($client in 'codex', 'claude', 'antigravity') {
            $state = $previousMcp.$client
            if ($state -in 'registered', 'disabled', 'name_conflict', 'check_failed') {
                Write-Host "MCP $client ($state) - review: python install.py unregister --client $client"
            }
        }
    }
    if ($runtimeOnly) {
        Write-InstallLog "运行环境检查完成，未修改技能或客户端配置。自检记录 $report"
    } else {
        Write-InstallLog "已复核安装目录、CLI 和单次 MCP。自检记录 $report"
        Write-InstallLog '安装完成。请重新打开已安装的客户端，查看 PSASP Powerflow。'
    }
    $exitStatus = 0
} catch {
    $reason = $_.Exception.Message
    try { Write-InstallLog "安装未完成。$reason" } catch { }
    [Console]::Error.WriteLine("安装未完成。$reason  日志 $logFile")
}
exit $exitStatus
