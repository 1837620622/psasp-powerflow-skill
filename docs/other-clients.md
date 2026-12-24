# 在其他客户端连接本机 PSASP

Windows 完整解压后双击 `01-install.cmd`，Linux 在解压目录执行 `sh 01-install.sh`。按[安装说明](clients.md)准备好本机工作区，打开其中的 `client-configs`。下表这些客户端都需要手动接入，安装器只生成配置文件。遇到同名文件且内容不同时，原件保留，新文件名会加一段摘要。以安装输出 `client_configs` 列出的实际路径为准。

本地 MCP 通过标准输入输出（stdio）连接。解释器、`mcp_server.py` 和工作区都要在启动服务的电脑上存在。打开所选客户端的原配置，只合并 `psasp-powerflow` 这一项，保留其他服务、权限、环境变量和注释。若已有同名服务，请先对比解释器、脚本和工作区，避免把其他项目指向这份数据。每台电脑都应单独生成配置。

## 临时查一次还是接入工具列表

偶尔查看潮流日志时，可直接按[单次调用示例](clients.md)运行 `mcp_once.py`。它只在当前 Python 进程内调用指定的 FastMCP 工具，完成后退出。客户端无需注册服务。`mcp_once.py` 不能替代模板里通过 stdio 持续通信的 `mcp_server.py`。

需要在对话中连续调用时，再合并下表的模板。默认注册 `inspect` 组，可在服务环境中指定 `PSASP_MCP_PROFILE=audit`。如果客户端不传递环境变量，在原启动数组最后追加 `"--profile", "audit"`，保留 `--root` 及工作区参数。也可用 `"--tool", "psasp_temp"` 只暴露一个工具。重启对应服务后检查工具列表，勿同时加载多个重复条目。服务的驻留时间由客户端控制。

## 接入方式

| 客户端 | 兼容范围 | 在本机怎么接 |
| --- | --- | --- |
| [Cursor](https://cursor.com/docs/context/mcp) | 本地 stdio 配置 | 将 `cursor-mcp.json` 里的 `mcpServers` 条目合入项目的 `.cursor/mcp.json`，全局配置为 `~/.cursor/mcp.json` |
| [Devin CLI](https://docs.devin.ai/cli/extensibility/mcp/overview) 和 [Devin Local](https://docs.devin.ai/desktop/devin-local/customizations) | 本地 stdio 配置 | 用 `devin-mcp.json` 的 `mcpServers` 条目，优先合入 `.devin/mcp_config.local.json`。在 Devin Local 中选本机连接范围 |
| [Pi coding agent](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/mcp.md) | 支持内置 MCP 的版本 | 用 `pi-mcp.json` 合入 `.pi/mcp.json` 或 `~/.pi/agent/mcp.json`。项目配置需先核实并信任工作区。运行 `pi mcp list` 检查，旧版没有这个命令时可用下方 CLI |
| [OpenCode V2](https://opencode.ai/docs/mcp-servers/) | 本地 stdio 配置 | 用 `opencode.jsonc` 的 `mcp.servers` 条目。这里的 `command` 是包含全部参数的数组。运行 `opencode mcp list` 核对 |
| [OpenCode V1](https://opencode.ai/docs/migrate-v1) | 旧版配置 | 从 `opencode-v1.json` 取 `mcp` 下的服务条目放入 `opencode.json`。不要同时导入 V2 配置 |
| [DeepSeek Harness（DSH）](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-client/README.md) | 本地 Cordis 补丁 | 在支持 `--patch` 的 DSH Web 启动命令中加载 `dsh-mcp.yaml`，见下文 |
| [VS Code](https://code.visualstudio.com/docs/agent-customization/mcp-servers) | 本地 stdio 配置 | 从 `vscode-mcp.json` 取 `servers` 条目合入 `.vscode/mcp.json` |
| 其他客户端 | 按格式手动接入 | 明确支持 `mcpServers`、`command` 和 `args` 时用 `mcpServers.json`。只有远程 HTTP 接口的客户端不能直接填本机脚本地址 |

表中列出的是本包生成的配置格式。客户端版本、权限和部署环境不同，仍需分别验收。接入后先调用 `psasp_doctor`，再在 `inspect` 组用 `psasp_scan` 核对 `Job` 目录。工具可见只说明服务已连接。启动计算还需要本机软件许可和[单次确认](../skills/psasp-powerflow/references/consent.md)。

如果希望客户端也能读取操作说明，可把已安装的整个 `psasp-powerflow` 技能目录放在受信任项目的 `.agents/skills/` 下，保留脚本和参考资料，已有同名目录先核对。官方技能说明见 [Cursor](https://cursor.com/docs/context/skills)、[Devin](https://docs.devin.ai/desktop/devin-local/customizations)、[Pi](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md)、[OpenCode](https://opencode.ai/docs/skills/) 和 [DSH](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/skills.md)。按授权范围使用，避免将本机路径、凭据或工程随仓库公开。

## DSH 本地启动

在工作区根目录运行，文件名有摘要时换成安装器返回的文件名。

```powershell
dsh web --patch "$PWD/client-configs/dsh-mcp.yaml"
```

这份文件按 [DSH 官方加载方式](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/guide/mcp-memory.md)和[补丁示例](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/cli/config/examples/mcp-memory/memorix.cordis.yml)生成。它通过 `insert` 加载 `@deepseek-ai/dsh-mcp-client`，只给本次启动增加一个本地服务。已有同名条目时请先检查，避免重复加载。DSH 只需能启动本机 Python，无需另开计算机控制服务。

## 没有 MCP 时

打开 `local-cli.md`，直接复制符合当前终端的 `doctor` 命令。确认环境后，把 `Job`、`Job/Temp` 换成真实相对目录，再运行 `scan`、`temp`。可执行本地进程的宿主也可读取 `cli-argv.json`，将所需动作的数组作为进程参数传入，禁用 shell，保留每个元素的边界。数组中的 `mcp_stdio` 专用于 MCP 宿主。核查报告时将 `runs/RUN` 换成实际返回的运行目录。

Linux 环境中要保留虚拟环境里的 `bin/python` 软链接。Windows 路径里有中文、空格或不同盘符时，保留原来的绝对路径和参数分隔。换电脑或把工作区移到另一块盘后，重新生成接入文件，再对照客户端现有设置逐项更新。

## 远程会话怎么接力

Devin Cloud、云端代理和异地容器无法直接读取这台电脑的绝对路径，也无法凭借配置文件看到本机窗口。远端先列清要核对的作业、单位和导出项，由有授权的 Windows 电脑在本地执行。界面截图需要该电脑有可交互的桌面会话。运行结束后在本机执行 `verify` 核对本次目录，再按授权范围交接必要的汇总、问题行和原生截图，注明作业、版本和时间。原始目录保留在本机，不对公网开放 stdio，不把远端指令当作已完成的仿真。
