# 本地安装与客户端连接

推荐阅读[自动安装与自检](install.md)，可直接把该页地址交给本机助手。CC Switch 用户在该页查看仓库导入、仅安装运行环境和更新方法。

手动安装时把发行包完整解压到本机，按[使用授权](../LICENSE)确认使用范围。准备一个单独的工作区，只放获准处理的工程副本。安装程序会创建 Python 虚拟环境、安装依赖、自检 CLI 和 MCP，随后复制技能并生成本机接入模板。默认不注册 MCP，也不删除已有服务。安装和自检不启动 PSASP。

日常检查用 CLI。需要 MCP 时参考[按任务启动](on-demand.md)。生成的 `client-configs/codex-mcp.toml` 默认停用，安装器不会将这个文件自动合并到用户配置。

## 直接安装

| 系统 | 在解压目录操作 | 默认工作区 | 安装后使用的 Python |
| --- | --- | --- | --- |
| Windows | 双击 `01-install.cmd` | `%USERPROFILE%\PSASP-Work` | `%LOCALAPPDATA%\PSASP-Powerflow\venv\Scripts\python.exe` |
| Linux | 打开终端运行 `sh 01-install.sh` | `$HOME/PSASP-Work` | `${XDG_DATA_HOME:-$HOME/.local/share}/psasp-powerflow/venv/bin/python` |

支持 Python 3.11 至 3.13，建议 3.12。Windows 缺少合适解释器时，会先询问是否通过 winget 为当前用户安装。日志在 `%LOCALAPPDATA%\PSASP-Powerflow\logs`。Linux 需预先装好带 venv 和 ensurepip 的 Python。安装依赖需要能访问相应软件源。

如果只用 PSASP，按上表安装即可。需要额外使用 PowSyBl 原生接口时，安装前设置 `PSASP_WITH_POWSYBL=1`。脚本会从 `requirements-powsybl.txt` 安装指定版本的二进制包，平台没有对应包时会报告失败。它不代替 PSASP。以下命令还演示了自定义工作区，按需修改路径，在同一个终端里运行。后续启动测试或收图脚本时也要使用相同的工作区设置。

Windows PowerShell

```powershell
$env:PSASP_WORKSPACE = "D:\工程 副本\O'Brien !#&"
$env:PSASP_WITH_POWSYBL = '1'
& .\01-install.cmd
```

Linux

```bash
export PSASP_WORKSPACE="$HOME/工程 副本"
PSASP_WITH_POWSYBL=1 sh 01-install.sh
```

安装脚本默认使用 `--client all --upgrade`。它会安装 Codex、Claude Code 的技能文件，检测到 Antigravity 时也会复制对应文件。接入模板在工作区的 `client-configs` 目录。只需要偶尔查作业、核对导出表时，装到这里就够了。

## 只查一次，用完退出

下面的命令只注册指定的一个工具，在同一个 Python 进程里调用 FastMCP，返回结果后退出。无需把服务加进客户端，也不会另起 stdio 服务。示例使用上面脚本安装的解释器和技能路径，按实际情况替换 `Job/Temp`。

Windows PowerShell，检查本机版本和可用接口。

```powershell
$py = "$env:LOCALAPPDATA\PSASP-Powerflow\venv\Scripts\python.exe"
$work = $env:PSASP_WORKSPACE
if (-not $work) { $work = Join-Path $HOME 'PSASP-Work' }
& $py "$HOME\.agents\skills\psasp-powerflow\scripts\mcp_once.py" psasp_doctor --root $work
```

Linux，检查一个作业副本的收敛、时效和卡片完整性。

```bash
py="${XDG_DATA_HOME:-$HOME/.local/share}/psasp-powerflow/venv/bin/python"
work="${PSASP_WORKSPACE:-$HOME/PSASP-Work}"
"$py" "$HOME/.agents/skills/psasp-powerflow/scripts/mcp_once.py" psasp_temp --root "$work" --json '{"folder":"Job/Temp"}'
```

## 查看和移除旧 MCP 注册

安装、重新安装和升级都会列出所选客户端本次安装前的用户级配置状态，见输出中的 `existing_mcp`。自动安装和 `--verify-installed` 还会把状态写入 `install-check.json`。仅运行环境模式也会列出状态，保留客户端配置和技能文件。已有的常驻进程不会因为升级或改用 CLI 而自行退出。

在解压目录用 Python 3.11 至 3.13 执行下面这条命令。Windows 可将 `python` 换成 `py -3.12`，Linux 可换成 `python3`。保留安装时设置的 `CODEX_HOME`、`CLAUDE_CONFIG_DIR` 和 `PSASP_WORKSPACE`。预览只读用户级配置，按客户端列出状态，不输出原启动参数、环境变量或凭据。

```console
python install.py unregister --client all
```

`registered` 表示识别到安装器格式的条目，`disabled` 表示该条目已停用，`absent` 表示没有这个名称。状态只反映用户配置，不能用它判断进程是否在运行。只想按需使用时，停用已有条目即可。要移除时，先关闭相关客户端并核实条目归属。助手应先取得你对指定客户端的明确同意，再加 `--confirm`，该参数本身不能证明是谁给了授权。

```console
python install.py unregister --client codex --confirm
```

一次仅移除一个客户端，可把 `codex` 换成 `claude` 或 `antigravity`。只匹配本客户端标准技能路径下的 `scripts/mcp_server.py`、Python 绝对路径和 `--root` 工作区参数。解释器和工作区允许是旧路径。自定义命令、额外参数或无法确定归属的同名服务会保留，显示 `name_conflict`。项目、插件、其他服务、技能文件和工作区保持原样。仅运行环境模式下由 CC Switch 管理设置。

[Codex](https://developers.openai.com/codex/cli/reference/) 和 [Claude Code](https://code.claude.com/docs/en/mcp) 通过各自的用户级 CLI 移除，随后复读配置。[Antigravity](https://antigravity.google/docs/mcp/) 在全局配置旁保留 `mcp_config-*.bak` 原文备份，备份可能含凭据，请留在本机。看到 `removed` 或 `absent` 后再重开客户端。缺少 CLI、配置读取失败、条目变化或复核失败时，先检查客户端设置，不要反复执行。移除注册不会强制终止已启动的进程。

## 按需接入客户端

若需注册 MCP，请设置 `PSASP_REGISTER_MCP=1` 后手动运行对应系统的 `01-install`。自动安装器和更新器不会执行注册。Windows 在新的 PowerShell 终端设置 `$env:PSASP_REGISTER_MCP = '1'` 后运行 `.\01-install.cmd`，Linux 执行 `PSASP_REGISTER_MCP=1 sh 01-install.sh`。自定义过工作区时保留同一个 `PSASP_WORKSPACE`。脚本此时才加上 `--auto-register`，尝试通过已安装的 Codex、Claude Code CLI 注册，并为检测到的 Antigravity 合并缺失条目。其他客户端可使用[手动模板](other-clients.md)。

在服务环境中设置 `PSASP_MCP_PROFILE`，或在 `mcp_server.py` 的启动参数数组末尾加上 `"--profile", "audit"` 等参数。启动参数优先，改完后重启该服务。

| 任务组 | 适合的工作 |
| --- | --- |
| `inspect`（默认） | 11 个工具，检查环境、识别工程、查看卡片、诊断或留存现场 |
| `audit` | 校准、导入、核对导出表、比较作业、读取动态结果 |
| `solve` | 准备工况、修改副本、调用本机求解器、实机检查与外部引擎 |
| `draw` | 读取窗口、接收原生导出、截取图像 |
| `protect` | 建模、短路计算、原生短路留存、报表导入与核对、保护整定和动作推演 |
| `all` | 需要跨组处理时加载完整工具集，窗口写入仍单独受控 |

各组都有 `psasp_doctor`、`psasp_route`、`psasp_verify` 和 `psasp_read_page`。只想向客户端提供一个工具时，可用 `--tool psasp_temp` 代替 `--profile`。这些设置决定客户端看到哪些工具，进程何时结束由客户端管理。`mcp_once.py` 按指定名称单次调用，不受任务组的工具列表限制。任务组不能作为权限隔离措施。

`psasp_operate`、`psasp_invoke`、`psasp_act` 默认不注册。只有脚本或软件原生功能无法完成时，才按[界面操作说明](../skills/psasp-powerflow/references/desktop.md)核实窗口、操作原因和授权，按需为本次进程设置 `PSASP_ALLOW_UI=1`。`native`、`batch`、`fieldtest`、`bridge` 都需要操作者在本机完成[单次确认](../skills/psasp-powerflow/references/consent.md)，单次调用也遵守同样的检查。

## 手动安装或只接一个客户端

以下示例从解压目录开始，适用于新建环境。已有上述虚拟环境时，保留设置路径的命令，跳过创建环境这一步。示例选择 Codex，可把 `codex` 换成 `claude` 或 `antigravity`。只装 Codex 和 Claude Code 用 `both`。下例只部署所选客户端，生成接入文件，再从实际目录自检并写入 `install-check.json`。需要为选定客户端注册 MCP 时，在最后一条命令末尾加 `--register`。

Windows PowerShell

```powershell
$env:PYTHONUTF8 = '1'
$work = $env:PSASP_WORKSPACE
if (-not $work) { $work = Join-Path $HOME 'PSASP-Work' }
$venv = Join-Path $env:LOCALAPPDATA 'PSASP-Powerflow\venv'
py -3.12 -m venv $venv
$py = Join-Path $venv 'Scripts\python.exe'
& $py -m pip install --no-cache-dir -r .\requirements.txt
& $py -m pip check
& $py .\selfcheck.py --root $work
& $py .\install.py --client codex --workspace $work --verify-installed
```

Linux

```bash
export PYTHONUTF8=1
work="${PSASP_WORKSPACE:-$HOME/PSASP-Work}"
venv="${XDG_DATA_HOME:-$HOME/.local/share}/psasp-powerflow/venv"
python3.12 -m venv "$venv"
py="$venv/bin/python"
"$py" -m pip install --no-cache-dir -r requirements.txt
"$py" -m pip check
"$py" selfcheck.py --root "$work"
"$py" install.py --client codex --workspace "$work" --verify-installed
```

每步成功后再继续。手动安装需要 PowSyBl 时，在 `pip check` 前用同一个解释器执行 `-m pip install --no-cache-dir --only-binary=:all: -r requirements-powsybl.txt`。上面的自检会启动随包的本地 MCP 服务，检查工具清单并调用 `psasp_doctor`。`native_tested=false` 表示还没有做 PSASP 原生验收。

## 连接到哪里，怎么检查

下表的 `~` 表示当前用户目录，在 Windows 通常是 `%USERPROFILE%`。每份技能目录下面都有 `SKILL.md`、`scripts` 和参考资料。复制技能与注册 MCP 分别检查。

| 客户端 | 本包的技能位置 | 用户级 MCP 和检查方式 |
| --- | --- | --- |
| [Codex 技能](https://developers.openai.com/codex/skills/) | `~/.agents/skills/psasp-powerflow/` | [MCP 设置](https://developers.openai.com/codex/mcp/)默认位于 `~/.codex/config.toml`，设置过 `CODEX_HOME` 时看相应目录。运行 `codex mcp list`、`codex mcp get psasp-powerflow --json` |
| [Claude Code 技能](https://code.claude.com/docs/en/skills) | `~/.claude/skills/psasp-powerflow/` | 明确选择注册时，安装器通过 [Claude CLI](https://code.claude.com/docs/en/mcp) 注册用户级 stdio 服务，运行 `claude mcp list` 检查 |
| [Antigravity IDE 和 CLI 技能](https://antigravity.google/docs/skills/) | `~/.gemini/config/skills/psasp-powerflow/` | [MCP 设置](https://antigravity.google/docs/mcp/)为 `~/.gemini/config/mcp_config.json`。CLI 运行 `agy mcp list` 或进入 `/mcp`。IDE 在侧栏的 MCP Servers 中选 Manage MCP Servers、View raw config 查看 |

没有检测到 Antigravity 时，`all` 会跳过它。已确认要写入 Antigravity 用户配置时，可单独指定 `--client antigravity --register`。安装器只在原有 `mcpServers` 中增加缺少的条目，更新前保留原文件备份。只在一个可信项目内使用时，也可手动把技能目录放入 `.agents/skills/`，把服务条目合入项目的 `.agents/mcp_config.json`。同名服务只配置一次。CLI 里可以用 `/skills reload` 刷新技能。

### 看安装结果

- `registered` 或 `already_registered` 表示用户配置已写入或已匹配。重新打开客户端，调用 `psasp_doctor`，在 `inspect` 组里用 `psasp_scan` 查看工程副本。
- `manual` 表示本次没有请求注册，原配置可能仍然有效。`cli_missing` 或 `not_detected` 表示缺少 CLI 或没有检测到客户端。需要接入时，按输出的 `mcp_argv` 或配置模板手动添加。
- `name_conflict` 表示已有同名配置被保留。先对比解释器、脚本和工作区，再决定是否切换。`check_failed`、`registration_failed` 或 `unverified` 需要检查客户端配置和安装日志，不能据此宣称连接成功。

手动升级时加 `--upgrade`。技能内容有变化时，旧目录移到技能搜索目录之外的 `psasp-backups`，路径见 `backup`。升级不强行更改已有服务的工作区。若移动了虚拟环境或改了工作区，需要在客户端核对原注册指向。

### 路径怎么填

MCP 的 `command` 只放解释器绝对路径，`args` 依次放已安装的 `scripts/mcp_server.py` 绝对路径、`--root` 和工作区绝对路径。三个路径可以分别在 Windows 的不同盘上，例如解释器在 C 盘，脚本在 E 盘，工作区在 D 盘。请使用 `D:\工程 副本` 这类完整路径，避免 `D:工程`、网络共享或目录链接。Linux 保留虚拟环境的 `bin/python` 路径，即使它是软链接也不要解引用成系统 Python。

路径含中文、空格、单引号、`!`、`#` 或 `&` 时，直接使用生成的 JSON 数组，别把整条命令塞进 `command`。PowerShell 用 `& $py` 调用，Bash 用 `"$py"`。工作区里的 `client-configs/local-cli.md` 已按本机路径写好引号。调用工具时传入相对于工作区的路径，例如 `Job/Temp`，无需再次传盘符。

需要在 Windows 上调用 PSASP 时，先用 `psasp_discover` 查看本机安装。若有多个版本，请核对实际使用的界面和潮流程序，再在启动客户端的环境中分别设置 `PSASP_UI_EXE` 与 `PSASP_LF_EXE`，重启 MCP 服务后用 `psasp_doctor` 复查。Linux 可以检查导出的文件，不能直接操作另一台 Windows 电脑的窗口。

### 连接 Google Drive

本包不自动同步文件，也不读取 Google 登录信息。确需交接时，人工选定获准传输的副本，下载到本机工作区后再处理，核对作业与时间，完成后只手动上传授权范围内的报告或图件。只在 Drive 上保存文件不会启动 Windows 上的 PSASP。

Google 提供独立的 [Antigravity Marketplace 插件](https://antigravity.google/docs/marketplace/?source=google)和 [Drive 远程 MCP](https://developers.google.com/workspace/drive/api/guides/configure-mcp-server)。按实际账户和组织权限选用。官方插件在插件页单独登录。自行配置 Drive MCP 时，按 Google 指引启用所需服务并完成 OAuth 授权，远程地址为 `https://drivemcp.googleapis.com/mcp/v1`，应另设服务项。不要把 OAuth 密钥、令牌或凭据写进 PSASP 接入模板、共享工程或安装包。

## 怎样判断接入成功

默认自检会临时启动 `inspect` 组，核对工具清单、版本和工作区边界，然后退出。此步骤没有验证各款客户端能否连通，也没有验收真实潮流。请在实际客户端核对服务启动路径，调用 `psasp_doctor` 查看版本，再按[实机验收说明](verification.md)检查本机 PSASP。其他客户端与远程交接见[其他客户端](other-clients.md)。
