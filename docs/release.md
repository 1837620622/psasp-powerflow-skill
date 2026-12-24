## PSASP Powerflow v2.1.0

[自动安装与自检](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.1.0/docs/install.md) · [客户端接入](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.1.0/docs/clients.md) · [现场验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.1.0/docs/verification.md)

### 直接交代任务

“导出后功率全是零，保留现场，不要重算。” 将原话交给 `psasp_route` 或 `route --request`，工具返回匹配的工程、检查信息和后续动作。多份作业有冲突时先选作业。只有启动真实求解才会要求核对本轮输入和引擎。窗口写入保持默认关闭。

### 已获授权用户安装或更新

- 下载 `psasp-powerflow-skill-v2.1.0.zip`，用 `SHA256SUMS.txt` 核对后完整解压。Windows 运行 `01-install.cmd`，Linux 运行 `sh 01-install.sh`。自检会读取部署副本并保存 `install-check.json`。
- 以后用 `04-update.cmd --check` 或 `sh 04-update.sh --check` 查询正式版，去掉 `--check` 即可更新并自检。安装后按次调用，只有需要手动安装时自动注册 MCP 才设置 `PSASP_REGISTER_MCP=1`。
- CC Switch 可添加仓库 `1837620622/psasp-powerflow-skill`，选择 `main` 分支的 `psasp-powerflow`。由 CC Switch 更新技能，安装器使用 `--runtime-only`。在分发后的技能目录内用 `python -B scripts/cc_switch.py` 检查运行环境和技能版本是否一致。

### 修复

改进十进制容差边界、支路身份核对、分支功率全零诊断及末次迭代读取。批量遇到未知异常保留已完成工况和未执行清单。强化实机输入和窗口身份复核，拒绝类型错误的 MCP 请求。详见[版本记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.1.0/CHANGELOG.md)。

自动检查使用合成数据，不启动任何厂商程序。PSASP 7.4.1 的真实潮流、窗口截图及原图仍需现场验收。
