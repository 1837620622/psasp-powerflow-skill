# 本地安装与客户端连接

先把发行包完整解压到本机，按[使用授权](../LICENSE)确认使用范围。准备一个单独的工作区，只放获准处理的工程副本。安装程序会创建 Python 虚拟环境、安装依赖、自检 CLI 和 MCP，再尝试连接本机客户端。它不安装 PSASP，也不执行潮流计算。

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

安装脚本使用 `--client all --auto-register --upgrade`。它会安装 Codex 和 Claude Code 的技能文件，找到相应 CLI 后才尝试注册。检测到 Antigravity 时也会安装并合并其配置。找不到客户端时仍可使用工作区里的 [其他客户端模板和本机命令](other-clients.md)。

## 手动安装或只接一个客户端

以下示例从解压目录开始，适用于新建环境。已有上述虚拟环境时，保留设置路径的命令，跳过创建环境这一步。示例选择 Codex，可把 `codex` 换成 `claude` 或 `antigravity`。只装 Codex 和 Claude Code 用 `both`。仅复制技能和生成接入文件时，去掉 `--register`。

Windows PowerShell

```powershell
$env:PYTHONUTF8 = '1'
$work = $env:PSASP_WORKSPACE
if (-not $work) { $work = Join-Path $HOME 'PSASP-Work' }
$venv = Join-Path $env:LOCALAPPDATA 'PSASP-Powerflow\venv'
py -3.12 -m venv $venv
$py = Join-Path $venv 'Scripts\python.exe'
& $py -m pip install -r .\requirements.txt
& $py -m pip check
& $py .\selfcheck.py --root $work
& $py .\install.py --client codex --workspace $work --register
```

Linux

```bash
export PYTHONUTF8=1
work="${PSASP_WORKSPACE:-$HOME/PSASP-Work}"
venv="${XDG_DATA_HOME:-$HOME/.local/share}/psasp-powerflow/venv"
python3.12 -m venv "$venv"
py="$venv/bin/python"
"$py" -m pip install -r requirements.txt
"$py" -m pip check
"$py" selfcheck.py --root "$work"
"$py" install.py --client codex --workspace "$work" --register
```

每步成功后再继续。手动安装需要 PowSyBl 时，在 `pip check` 前用同一个解释器执行 `-m pip install --only-binary=:all: -r requirements-powsybl.txt`。上面的自检会启动随包的本地 MCP 服务，检查工具清单并调用 `psasp_doctor`。`native_tested=false` 表示还没有做 PSASP 原生验收。

## 连接到哪里，怎么检查

下表的 `~` 表示当前用户目录，在 Windows 通常是 `%USERPROFILE%`。每份技能目录下面都有 `SKILL.md`、`scripts` 和参考资料。复制技能与注册 MCP 分别检查。

| 客户端 | 本包的技能位置 | 用户级 MCP 和检查方式 |
| --- | --- | --- |
| [Codex 技能](https://developers.openai.com/codex/skills/) | `~/.agents/skills/psasp-powerflow/` | [MCP 设置](https://developers.openai.com/codex/mcp/)默认位于 `~/.codex/config.toml`，设置过 `CODEX_HOME` 时看相应目录。运行 `codex mcp list`、`codex mcp get psasp-powerflow --json` |
| [Claude Code 技能](https://code.claude.com/docs/en/skills) | `~/.claude/skills/psasp-powerflow/` | 安装器通过 [Claude CLI](https://code.claude.com/docs/en/mcp) 注册用户级 stdio 服务，运行 `claude mcp list` 检查 |
| [Antigravity IDE 和 CLI 技能](https://antigravity.google/docs/skills/) | `~/.gemini/config/skills/psasp-powerflow/` | [MCP 设置](https://antigravity.google/docs/mcp/)为 `~/.gemini/config/mcp_config.json`。CLI 运行 `agy mcp list` 或进入 `/mcp`。IDE 在侧栏的 MCP Servers 中选 Manage MCP Servers、View raw config 查看 |

没有检测到 Antigravity 时，`all` 会跳过它。已确认要写入 Antigravity 用户配置时，可单独指定 `--client antigravity --register`。安装器只在原有 `mcpServers` 中增加缺少的条目，更新前保留原文件备份。只在一个可信项目内使用时，也可手动把技能目录放入 `.agents/skills/`，把服务条目合入项目的 `.agents/mcp_config.json`。同名服务只配置一次。CLI 里可以用 `/skills reload` 刷新技能。

### 看安装结果

- `registered` 或 `already_registered` 表示用户配置已写入或已匹配。重新打开客户端，调用 `psasp_doctor`，再用 `psasp_scan` 查看预期的工程副本。
- `manual`、`cli_missing`、`not_detected` 表示尚未自动连接。安装或找到对应 CLI 后再注册，也可按输出中的 `mcp_argv` 或配置模板手动添加。
- `name_conflict` 表示已有同名配置被保留。先对比解释器、脚本和工作区，再决定是否切换。`check_failed`、`registration_failed` 或 `unverified` 需要检查客户端配置和安装日志，不能据此宣称连接成功。

手动升级时加 `--upgrade`。技能内容有变化时，旧目录移到技能搜索目录之外的 `psasp-backups`，路径见 `backup`。升级不强行更改已有服务的工作区。若移动了虚拟环境或改了工作区，需要在客户端核对原注册指向。

### 路径怎么填

MCP 的 `command` 只放解释器绝对路径，`args` 依次放已安装的 `scripts/mcp_server.py` 绝对路径、`--root` 和工作区绝对路径。三个路径可以分别在 Windows 的不同盘上，例如解释器在 C 盘，脚本在 E 盘，工作区在 D 盘。请使用 `D:\工程 副本` 这类完整路径，避免 `D:工程`、网络共享或目录链接。Linux 保留虚拟环境的 `bin/python` 路径，即使它是软链接也不要解引用成系统 Python。

路径含中文、空格、单引号、`!`、`#` 或 `&` 时，直接使用生成的 JSON 数组，别把整条命令塞进 `command`。PowerShell 用 `& $py` 调用，Bash 用 `"$py"`。工作区里的 `client-configs/local-cli.md` 已按本机路径写好引号。调用工具时传入相对于工作区的路径，例如 `Job/Temp`，无需再次传盘符。

需要在 Windows 上调用 PSASP 时，先用 `psasp_discover` 查看本机安装。若有多个版本，请核对实际使用的界面和潮流程序，再在启动客户端的环境中分别设置 `PSASP_UI_EXE` 与 `PSASP_LF_EXE`，重启 MCP 服务后用 `psasp_doctor` 复查。Linux 可以检查导出的文件，不能直接操作另一台 Windows 电脑的窗口。

### 连接 Google Drive

本包不自动同步文件，也不读取 Google 登录信息。确需交接时，人工选定获准传输的副本，下载到本机工作区后再处理，核对作业与时间，完成后只手动上传授权范围内的报告或图件。只在 Drive 上保存文件不会启动 Windows 上的 PSASP。

Google 提供独立的 [Antigravity Marketplace 插件](https://antigravity.google/docs/marketplace/?source=google)和 [Drive 远程 MCP](https://developers.google.com/workspace/drive/api/guides/configure-mcp-server)。按实际账户和组织权限选用。官方插件在插件页单独登录。自行配置 Drive MCP 时，按 Google 指引启用所需服务并完成 OAuth 授权，远程地址为 `https://drivemcp.googleapis.com/mcp/v1`，应另设服务项。不要把 OAuth 密钥、令牌或凭据写进 PSASP 接入模板、共享工程或安装包。

## 本次核验范围

在 Linux 隔离用户目录中，用 Codex CLI `0.172.0-alpha.2` 完成注册、`mcp get` 读回和同版重装。重装后仍只有一条服务，用户配置文件内容未变。按读回的启动参数，用 Python MCP 客户端实际连接 stdio 服务，列出 32 个工具，`psasp_doctor` 返回 1.1.0。含中文、单引号和特殊字符的路径以及虚拟环境软链接均已跑通。

Claude Code 和 Antigravity 已检查配置生成与冲突保护，尚未在这两个客户端内逐一完成连接验收。Windows 跨盘路径按 Windows 路径规则检查过，仍需结合现场安装做[原生验收](verification.md)。其他客户端的接入方式和远程交接见[其他客户端](other-clients.md)。
