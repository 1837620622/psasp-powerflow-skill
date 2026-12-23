# 本地安装与连接

在发行包根目录运行。安装器把技能复制到当前用户目录，默认只打印注册参数。添加 `--register` 才调用已安装的客户端命令。Windows 下用 README 创建的 `$py` 和 `$work`。

```powershell
& $py install.py --client codex --workspace $work --register
codex mcp list
& $py install.py --client claude --workspace $work --register
claude mcp list
```

两端都要安装也可用 `--client both`。Codex 目录为 `~/.agents/skills/psasp-powerflow`，Claude Code 目录为 `~/.claude/skills/psasp-powerflow`。现有安装需加 `--upgrade`，旧目录移入同级技能根目录之外的 psasp-backups。若原注册还有效，升级时省略 `--register`。保留虚拟环境，重新打开客户端检查工具。

手动配置本地 stdio 时，command 使用虚拟环境解释器的绝对路径，args 依次填已安装目录下 `scripts/mcp_server.py` 的绝对路径、`--root`、工作区绝对路径。运行中只接受工作区相对路径。需要 Windows 桌面时，在启动客户端的同一环境设置 PSASP_UI_EXE 和 PSASP_LF_EXE，重启服务后用 psasp_doctor 验证。图形写操作单独设置 PSASP_ALLOW_UI=1，使用结束后关闭。

在 Linux 可以用 `python3.12 -m venv .venv`，再执行 `.venv/bin/python -m pip install -r requirements.txt`、`.venv/bin/python selfcheck.py --root work` 和 `.venv/bin/python install.py --client codex --workspace "$HOME/PSASP-Work" --register`。

## 对话中使用

“检查 Job 里的 PSASP 作业。先保存当前图窗和 Temp，查导出清零原因，不改原工程。”

“用已经确认的 profile.json 和 Temp 生成 90% 与 110% 负荷工况。先给我看修改行和摘要，等我确认后再用 PSASP 执行。”

MCP 提供 26 个工具、资源 `psasp://guide/sop` 以及提示词 `diagnose_export`。启动失败时先核对注册的解释器和工作区，再从同一解释器运行自检。
