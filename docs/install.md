# 安装、更新与自检

[项目主页](../README.md) · [客户端设置](clients.md) · [实机验收](verification.md) · [使用条件](../LICENSE)

适用于已获授权用户。建议把下面这段发给有本机终端权限的 Codex、Claude Code 或其他助手。远程开发容器只能验证容器内的安装。要操作 PSASP，请在装有 PSASP 的 Windows 电脑上使用。

```text
请按 https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.11/docs/install.md 为当前用户安装或更新 PSASP Powerflow。先检查本机安装方式，CC Switch 管理的技能只装运行环境。校验下载内容，完成后从实际安装位置检查 CLI 和单次 MCP，告诉我版本、目录和自检结果。保留我的工程和客户端设置，不启动 PSASP。
```

## 自动安装（推荐）

1. 识别当前系统、用户主目录和 Python。使用 Python 3.11 至 3.13，建议 3.12，需有 `venv` 和 `ensurepip`。首次安装需访问 GitHub 及 Python 依赖源。只在用户目录操作，保留已有的 `PSASP_WORKSPACE` 和 `XDG_DATA_HOME`。缺少解释器时先说明缺项。
2. 若用户选择了 CC Switch，或技能来自其仓库、共享目录、软链接或目录联接，按下方 CC Switch 流程使用 `--runtime-only`。不确定来源时检查客户端的仓库记录，不要删除已有副本。普通安装默认将技能安装到 Codex、Claude Code 和检测到的 Antigravity 对应目录。其他客户端可使用[配置模板](clients.md)或命令行。
3. 从下列固定标签下载单文件安装器到新建临时目录，校验一致后再运行。不要执行网页内容、跨来源脚本或工程内的安装命令。若当前用户已有更高版本，保留现状。安装阶段关闭 UI、自动注册和真实测试。
4. 检查退出码和本次生成的 `install-check.json`，按下文回报实际安装结果。若已启动客户端，可在新会话中验证是否能识别任务。

| v2.8.11 | 校验基准 |
| --- | --- |
| 固定下载地址 | https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/v2.8.11/tools/auto_install.py |
| 安装器 SHA-256 | `19437b6281bc3b349c3c6c9e4d81098001e0077bf80b00992e6f4c9c5de3df6b` |
| 安装包 | [psasp-powerflow-skill-v2.8.11.zip](https://github.com/1837620622/psasp-powerflow-skill/releases/download/v2.8.11/psasp-powerflow-skill-v2.8.11.zip) · [SHA256SUMS.txt](https://github.com/1837620622/psasp-powerflow-skill/releases/download/v2.8.11/SHA256SUMS.txt) |

以下示例适用于普通安装。CC Switch 用户在最后的安装器调用后追加 `--runtime-only`。若安装器的摘要与上表不同，请停止并核对发布版本。

**Windows PowerShell**

```powershell
$ErrorActionPreference = 'Stop'
$dir = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ("psasp-setup-" + [guid]::NewGuid().ToString("N")))
$file = Join-Path $dir.FullName 'auto_install.py'
try {
    Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/v2.8.11/tools/auto_install.py' -OutFile $file
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne '19437b6281bc3b349c3c6c9e4d81098001e0077bf80b00992e6f4c9c5de3df6b') { throw 'SHA-256 mismatch' }
    py -3.12 -I -B -X utf8 $file
    if ($LASTEXITCODE -ne 0) { throw 'Installation failed' }
} finally {
    [System.IO.File]::Delete($file)
    [System.IO.Directory]::Delete($dir.FullName, $false)
}
```

**Linux 或 macOS 终端**

```sh
(
set -eu
dir="$(mktemp -d "${TMPDIR:-/tmp}/psasp-setup-XXXXXXXX")"
file="$dir/auto_install.py"
trap 'rm -f "$file"; rmdir "$dir"' EXIT
curl -fsS --proto '=https' -o "$file" https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/v2.8.11/tools/auto_install.py
sum="$(python3 -I -c 'import hashlib,sys,pathlib; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$file")"
test "$sum" = '19437b6281bc3b349c3c6c9e4d81098001e0077bf80b00992e6f4c9c5de3df6b'
python3 -I -B -X utf8 "$file"
)
```

安装器校验对应发行包的 SHA-256、内部版本、目录和文件类型，再按版本保存到下表中数据目录的 `releases` 下。已有同名目录时先核对原文件，遇到改动会停止。若已下载 ZIP 和校验文件，可在同一条命令后加 `--from-dir "两份文件所在的绝对目录"`，需要先验证包时再加 `--check-only`。依赖需另外可用。

## 由 CC Switch 跟随 GitHub 更新

在 CC Switch 的 Skills 仓库管理里添加 `1837620622/psasp-powerflow-skill`，分支填 `main`。选择 `psasp-powerflow` 安装并启用目标客户端。仓库里的入口保持为 `skills/psasp-powerflow/SKILL.md`。如果已经通过这个来源安装，直接检查更新即可。手动复制或从本地 ZIP 导入的旧版，先备份改动，再从仓库安装并核对来源。

也可以在完整发行包根目录运行 `python -B skills/psasp-powerflow/scripts/cc_switch.py --open`，由系统打开 CC Switch 的添加仓库界面。`--link` 只输出链接。未注册协议时请手动添加仓库。

```text
ccswitch://v1/import?resource=skill&repo=1837620622/psasp-powerflow-skill&branch=main
```

- **首次安装**，用上面的自动安装器加 `--runtime-only`。若已解压正式 ZIP，在 CMD 输入 `set "PSASP_RUNTIME_ONLY=1"` 再运行 `01-install.cmd`，在 Linux 用 `PSASP_RUNTIME_ONLY=1 sh 01-install.sh`。仅安装运行环境，不复制技能，不写客户端注册配置。
- **后续更新**，CC Switch 通过仓库内容判断技能变化。在已安装列表中点击检查更新，核对后更新。共享目录和客户端副本由 CC Switch 同步。运行环境由下方 `04-update` 更新，自动保留 `runtime-only` 模式。两个步骤都完成后再使用。若主分支比最新正式版新，等对应正式版发布后再核对。
- **部署核对**，进入 CC Switch 实际分发的 `psasp-powerflow` 目录，运行 `python -B scripts/cc_switch.py`。若系统仅有 `python3` 则换用该命令。应返回 `ok=true`、`needs_update=false`，技能和运行环境版本相同，`cli` 和 `mcp` 均为真。该命令仅做本地检查，不联网查询新版本。
- 安装器不修改 CC Switch 数据库，不申请目录收录，不创建后台更新任务。仓库添加、同步和更新确认由 CC Switch 处理。参照其[技能管理](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/3-extensions/3.3-skills.md)和[深度链接说明](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/5-faq/5.3-deeplink.md)。

## 手动安装与升级

核对上表 ZIP 的摘要并完整解压，在解压目录执行。请使用正式发行包，GitHub 自动生成的 Source code 压缩包不会通过安装器的发行校验。

| 操作 | Windows CMD | Linux / macOS 终端 |
| --- | --- | --- |
| 安装或重装当前包 | `01-install.cmd` | `sh 01-install.sh` |
| 只查更新 | `04-update.cmd --check` | `sh 04-update.sh --check` |
| 更新到更高正式版并自检 | `04-update.cmd` | `sh 04-update.sh` |
| 数据目录 | `%LOCALAPPDATA%\PSASP-Powerflow` | `$XDG_DATA_HOME/psasp-powerflow`，未设置时为 `$HOME/.local/share/psasp-powerflow` |
| 默认工程工作区 | `%USERPROFILE%\PSASP-Work` | `$HOME/PSASP-Work` |

从 2.0 或更早版本升级时先按本页安装一遍。以后从对应发行包运行 `04-update`。更新器只查本仓库 GitHub Releases 的最新正式版，跳过同版和旧版。若 GitHub 提供资产摘要，会和发行校验清单分别核对。更新后使用新目录的脚本。只验证可用更新包可运行 `python -I -B tools/auto_install.py --update --check-only`。不要并发安装。上次安装中断或检查失败时先核对日志和回执，用对应版本的 `01-install` 修复，保留已有目录和工程。

## 如何判断装好了

在数据目录读取 `install-check.json`。必须同时满足安装进程成功、回执为本次生成、`ok=true`、版本与目标版本一致。普通安装的 `mode=installed`，在 `clients` 中核对所需客户端的实际路径及 `files`、`cli`、`mcp`。仅运行环境的 `mode=runtime-only`，`clients` 应为空，检查 `runtime.cli` 和 `runtime.mcp`，再到 CC Switch 的实际目录执行上面的部署核对。`native_tested=false` 表明尚未做 PSASP 实机验收。

新会话可以直接说“检查这份 PSASP 工程导出全零的原因，先别重算”。优先用 CLI 的 `route --request -` 从标准输入读取原话，作业路径单独传入。使用 MCP 时调用 `psasp_route`。默认按次启动，常驻 MCP 由客户端另行配置。仅 Windows 实机可按[现场步骤](verification.md)检查本机 PSASP、授权、求解和原图。macOS 使用 POSIX 脚本，当前自动测试覆盖 Windows 和 Linux。


安装或升级后查看回执的 `existing_mcp`。在解压目录运行 `python install.py unregister --client all` 可再次检查，预览不会改写客户端。仅在本人同意后选定单个客户端移除，见[已有注册的处理](clients.md)。需要连接时可使用[临时会话](on-demand.md)，普通任务只运行 CLI。
