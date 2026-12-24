# 用完就退出，怎样选接入方式

只做一次检查，优先在已安装的技能目录用 CLI。命令结束后 Python 进程退出。只有需要验证 MCP 参数或返回格式时，才用第二条命令替换第一条。它在本进程里调用单个 MCP 工具，不向客户端注册服务。

```sh
python -B scripts/pf.py temp Job/Temp --root "$HOME/PSASP-Work"
python -B scripts/mcp_once.py psasp_temp --root "$HOME/PSASP-Work" --json '{"folder":"Job/Temp"}'
```

`python` 指[安装时的解释器](clients.md)。下面以 Linux 用户 lin 为例，实际使用时从工作区的 `client-configs/cli-argv.json` 核对 `mcp_stdio` 里的解释器、脚本和工作区绝对路径。Windows 可写成 `D:/PSASP-Work`，含空格的路径也只占一个参数。不要把工程放进技能目录。

## Claude Code 只在子代理任务里连接

在可信的用户目录 `~/.claude/agents/psasp-check.md` 创建下面的文件。它只提供一次作业检查所需的工具。委派时给出工作区内的路径，例如 `Job/Temp`。

```markdown
---
name: psasp-check
description: 仅在需要通过 MCP 读取已有 PSASP 作业结果时使用
tools: mcp__pfcheck__psasp_temp
mcpServers:
  - pfcheck:
      type: stdio
      command: /home/lin/.local/share/psasp-powerflow/venv/bin/python
      args: ["/home/lin/.claude/skills/psasp-powerflow/scripts/mcp_server.py", "--root", "/home/lin/PSASP-Work", "--tool", "psasp_temp"]
---
只检查指定作业的时效、收敛和结果完整性。缺少路径就询问，不启动求解器。
```

[Claude Code 子代理说明](https://code.claude.com/docs/en/sub-agents#scope-mcp-servers-to-a-subagent)规定，内联服务随子代理启动而连接，最后一个使用它的代理结束时才断开。字符串引用会复用主会话连接。插件中的子代理会忽略 `mcpServers`，请使用受信任的用户或项目代理文件。不要用 `--agent` 把它设为主会话，也不要再把相同服务注册到全局。

## Codex CLI 按会话启用

安装器在工作区生成 `client-configs/codex-mcp.toml`，其中已填好本机路径，默认停用。需要时审核后合并到本机 `~/.codex/config.toml`，如设置过 `CODEX_HOME` 就使用该目录。如果已有同名表，先核对并编辑旧表，不重复添加。这里显式选择平时停用。

```toml
[mcp_servers.psasp-powerflow]
enabled = false
command = "/home/lin/.local/share/psasp-powerflow/venv/bin/python"
args = ["/home/lin/.agents/skills/psasp-powerflow/scripts/mcp_server.py", "--root", "/home/lin/PSASP-Work", "--tool", "psasp_temp"]
tool_timeout_sec = 180
```

确实需要 MCP 时，在本地终端只为这次启动[覆盖配置](https://developers.openai.com/codex/config-advanced)。

```sh
codex -c mcp_servers.psasp-powerflow.enabled=true
```

用 `/mcp` 查看连接。用完退出这次客户端会话，再按平时的方式启动即可。此配置不会在每次工具调用后断开。已有的其他会话、插件或不同名字的注册项仍可能持有连接，按[客户端说明](clients.md)逐项核对，别直接结束其他任务的进程。

## 换任务和超时

- 两个示例仅提供 `psasp_temp`。切换为某个工具组时，用 `"--profile", "audit"` 等替换 `"--tool", "psasp_temp"`，不能同时传两项。Claude Code 的 `tools` 还需同步列出所需工具。分组减少工具描述，不保证减少 SDK 的驻留内存。
- [Codex 的 MCP 配置](https://developers.openai.com/codex/mcp)将启动等待和工具调用分开计时，默认分别为 10 秒和 60 秒。`psasp_native` 的求解器等待默认 120 秒，若切到该工具，客户端需另留输入检查、复制与封存时间。示例的 180 秒只影响客户端。批量计算要按整批估时，长任务优先选 CLI。
- 客户端超时或断开后，先查运行目录、日志和实际进程状态，不能据此认定求解器已退出。不要直接重试。启动真实计算前按[本机单次确认](../skills/psasp-powerflow/references/consent.md)办理，任何接入方式都不代签。
