# 本地客户端接入

先在仓库根目录按 [README](../README.md) 建立 Python 虚拟环境。已获许可的用户可运行 `python install.py --client both --workspace work`。安装会复制完整的 `skills/psasp-powerflow` 到以下位置，并在终端打印两份注册参数。默认没有任何客户端配置变更。

| 客户端 | 用户级技能位置 | 注册检查 |
| --- | --- | --- |
| Codex | `~/.agents/skills/psasp-powerflow` | `codex mcp get psasp-powerflow` |
| Claude Code | `~/.claude/skills/psasp-powerflow` | `claude mcp get psasp-powerflow` |

支持单独安装 `--client codex` 或 `--client claude`。若客户端命令已在 PATH 中，安装时可加 `--register`。如已手动添加同名服务，可保留原登记或先移除登记再更新。安装程序不会自动删除旧服务。移动虚拟环境或工作目录后，重新核对注册的解释器、脚本路径和根目录。

## 手动登记

同一个工作区只放同一个获准处理的项目，避免把整个用户目录或共享盘作为根目录。服务进程使用 stdio，不起 HTTP 监听，不需要在项目里保存令牌。把下面的路径全部替换成真实的绝对路径，Python 路径要指向安装依赖时的虚拟环境。

Codex 的 config.toml 片段如下。

```toml
[mcp_servers.psasp-powerflow]
command = "/absolute/path/.venv/bin/python"
args = ["/absolute/path/skills/psasp-powerflow/scripts/mcp_server.py", "--root", "/absolute/path/work"]
```

Claude Code 可在终端用 `claude mcp add --transport stdio --scope user psasp-powerflow -- /absolute/path/.venv/bin/python /absolute/path/skills/psasp-powerflow/scripts/mcp_server.py --root /absolute/path/work`。支持项目配置的客户端也可使用如下 JSON。示例为 Windows，正斜杠可以避免 JSON 反斜杠转义错误。

```json
{
  "mcpServers": {
    "psasp-powerflow": {
      "type": "stdio",
      "command": "D:/PSASP-Tools/.venv/Scripts/python.exe",
      "args": ["D:/PSASP-Tools/skills/psasp-powerflow/scripts/mcp_server.py", "--root", "D:/PSASP-Work"]
    }
  }
}
```

打开新会话，先调 `psasp_doctor`，然后调用 `psasp_demo(render=true)`、`psasp_verify(run=返回的运行目录)`、`psasp_figure(run=同一目录)`。未配置渲染器时查看 SVG 和 HTML。完整表格保存在工作区，长列表在工具返回中截取前 20 行，同时返回总数。可读取资源 `psasp://guide/studies` 和提示 `diagnose_export`。

## Windows 原生模式

按 [窗口说明](../skills/psasp-powerflow/references/desktop.md) 指定可信安装目录中的 PSASP_UI_EXE 及 [计算说明](../skills/psasp-powerflow/references/native.md) 中的 PSASP_LF_EXE。环境变量必须在服务进程可见，先用 doctor 检查。使用交互式登录，核对前台窗口与作业。不要指向从工程压缩包解压出的程序。

界面写操作需要服务环境的 PSASP_ALLOW_UI=1 和单次 confirm=true。核对最新控件、进程和窗口令牌，先用副本测试。只要截图时无需开启写操作。原生求解单独要求确认。遇到菜单、弹窗或结果格式差异时停止自动操作。

## 更新和卸载

用原命令加 `--upgrade`，旧技能会备份到 `~/.agents/psasp-backups` 或 `~/.claude/psasp-backups`。移除注册可分别执行 `codex mcp remove psasp-powerflow` 和 `claude mcp remove --scope user psasp-powerflow`。再检查上表中的目录是否为本次安装的副本，按需移除这份副本。保留工作区、备份和用户原始工程。
