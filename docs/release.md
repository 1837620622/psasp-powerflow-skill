## PSASP Powerflow v2.0.0

已获授权的用户请下载 `psasp-powerflow-skill-v2.0.0.zip`，对照 `SHA256SUMS.txt` 核验后完整解压。保留原来的作业副本和旧版封存记录。

### 升级前请注意

- 原来的 `psasp_diagnose` 改用 `psasp_temp` 查时效和收敛，原来的 `psasp_inspect_faults` 改用 `psasp_diagnose` 查异常全零、孤岛等问题。
- `audit` 要求明确列出 `columns`，`unchecked_columns` 提示还没核对的同名数值列。长表用 `psasp_read_page` 分页核验。
- 批量能识别有明确证据的不收敛和解列，遇到未知故障会停批并列出未执行项。旧归档可继续诊断，按卡片小数精度核对负损耗。
- 安装时默认不注册 MCP。需要时才启用 `PSASP_REGISTER_MCP=1`。保留已有客户端设置，旧连接需在客户端自行关闭。日常使用 CLI 或 `mcp_once.py`，单次调用结束即退出。
- 求解器调用须在本机单次确认，180 秒内有效。单独填写 `confirm=true` 不允许执行。[授权操作](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.0.0/skills/psasp-powerflow/references/consent.md)

Windows 使用 `01-install.cmd`，先执行 `.\02-test.cmd --check-only`，再把作业副本拖给 `02-test.cmd` 并核对本轮摘要。正式图纸用 `03-collect.cmd` 接收软件原生另存。Linux 使用 `sh 01-install.sh`。

本版自动检查只使用合成数据、CLI、MCP、安装与打包流程。未启动厂商程序，尚未通过真实 PSASP 7.4.1 求解、截图和原生导图验收。反馈前请剔除工程、许可和个人信息。

[版本记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.0.0/CHANGELOG.md) · [实机步骤](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.0.0/docs/verification.md) · [客户端配置](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.0.0/docs/clients.md)
