## PSASP Powerflow v2.3.1

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.1/docs/install.md) · [变更记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.1/CHANGELOG.md) · [建模、短路与整定](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.1/skills/psasp-powerflow/references/protection.md) · [Windows 现场验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.1/docs/verification.md)

### 本次修复

短路表空白不再补零，复核时列出未匹配的故障点。原生程序没有给出完成标志、输入卡发生变化、故障未确认切除时，都不会报告成功。

整定计算书、手算和短路表沿用本次选定的运行方式。修复停运元件、单端重合闸、三绕组孤岛识别和 CT 变比问题。未整定项可在校验表中查看。

### 使用前核对

- 导入表请填写 `units.current`。标幺电流还须给出 `units.base_mva` 和 `kv_base` 列。已有公式的表请在副本中转为数值。
- 旧版运行目录留作归档。需要跨命令引用结果时，请在同一版本重新生成相关记录。
- `python selfcheck.py --root "$HOME/PSASP-Work" --protection` 使用两份合成电网检查交付流程。自检成功只说明流程与文件检查通过，请单独查看各项校验结论。

### 升级

- 已安装的用户运行 `04-update.cmd` 或 `sh 04-update.sh`。CC Switch 用户先更新仓库里的技能，再同步本机运行环境。
- 已获授权用户也可下载 `psasp-powerflow-skill-v2.3.1.zip`，核对 `SHA256SUMS.txt` 后解压。手动安装时可选 `PSASP_REGISTER_MCP=1`。默认按需运行。

自动检查覆盖合成数据、安装、自检、CLI、MCP、整定公式与交付文件一致性。未启动厂商软件。PSASP 7.4.1 的真实潮流、短路计算、窗口截图和图纸仍需现场验收。
