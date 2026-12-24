## PSASP Powerflow v2.5.1

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.5.1/docs/install.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.5.1/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.5.1/docs/compatibility.md)

### 潮流与图纸

- 读取 LFREPORT.LIS 牛顿法迭代表及 LF.LP1 首行时间说明。核对卡片时效、作业身份及迭代完整性。
- 最大和最小负荷分别核对原生结果、投运负荷和作业指纹。双工况支持实际像素查重、空图、原图或作业变化检查，并将软件直接导出的 BMP 无损转成 PNG。
- 正式 PSASP 图纸只使用软件的原生导出文件。窗口取图核验完整客户区和阻塞弹窗，截图用于诊断。
- CLI 与 MCP 使用共同的双工况预查和收图核验逻辑。MCP 测试通过实际 stdio 调用所有已启用的工具。

### 临时脚本与文件

- 支持按用途自动保存自建 Python 脚本、分组整理根目录辅助文件、运行后清理独占临时目录。
- 归档或归类时先核对全部副本，核对原件状态后再完成移动。保留复算脚本和正式交付依据。

### PSASP 版本与测试范围

适配目标为 PSASP 7.4.1。实测安装中的工程头为 7.4104，图形程序包含 7.41.04 版本标识，Windows 文件资源为 7.3.2.5380。已完成同一工程的两套普通交流潮流、原生单线图复开、两张 BMP 原生导出及无损 PNG 核对。文件资源和工程版本分别记录，精确补丁及其他模块仍须按现场安装验证。

自动化测试覆盖 Windows、Ubuntu、CLI、MCP stdio、保护逻辑、安装升级和发行包一致性。原生软件实机证据单独在本机保留。

### 升级

- 已安装用户运行 04-update.cmd 或 sh 04-update.sh。CC Switch 用户从仓库同步技能，再升级本机运行环境。
- 可下载 psasp-powerflow-skill-v2.5.1.zip，校验 SHA256SUMS.txt，按安装指南执行。
- 默认按需启动 MCP。手动安装时可根据需要设置 PSASP_REGISTER_MCP=1 注册。
