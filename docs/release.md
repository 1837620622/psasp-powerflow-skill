## PSASP Powerflow v2.4.0

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.4.0/docs/install.md) · [变更记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.4.0/CHANGELOG.md) · [建模、短路与整定](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.4.0/skills/psasp-powerflow/references/protection.md) · [Windows 现场验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.4.0/docs/verification.md)

### 整定与动作时序

- 新增对端接地阻抗圆检查和相继跳闸复核。打开配合环路只影响整定顺序，动作推演保留完整拓扑。静态通过但有越区、误切或未完成复核时不发出整体通过结论。
- 修复断路器动作后连续起动计时重置、已发令动作漏记、重合后瞬时段反被延迟。双端检无压和检同期标为未验证。分开统计不适用、未切除与选择性隔离。
- 保留两套原始反例，新增短主干与分段母线两套正例、密集扫描和独立电路校验。保护图改为黑白线型，三绕组高压侧保护与分段母线按实际模型分开标注。

### 表格与兼容性

- 修复中文中性点字段歧义，拒绝负配合延时、重复列和系统参数覆盖。校验 Excel 结构、样式、单元格地址和 DTD，区分纯文本备注、空白边框和公式。
- 短路导入列出有明确物理依据的空白项，逐行核对选定字段，保留极小非零残流差异。原始问题行、缺键和不适用项不会计入数值通过项。
- 升级时保留旧运行目录作归档。要跨命令引用旧结果，请用同一版本重新生成相关运行。模型表拒绝公式，候选卡片的 pv_code 必须是整数，原生接口仍需 PSASP 7.4.1 现场验收。

[四套算例与复算](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.4.0/docs/paired-studies.md)

### 使用前核对

- 导入表请填写 `units.current`。标幺电流还须给出 `units.base_mva` 和 `kv_base` 列。已有公式的表请在副本中转为数值。
- 旧版运行目录留作归档。需要跨命令引用结果时，请在同一版本重新生成相关记录。
- `python selfcheck.py --root "$HOME/PSASP-Work" --protection` 使用四份合成电网检查交付流程。自检成功只说明流程与文件检查通过，请单独查看各项校验结论。

### 升级

- 已安装的用户运行 `04-update.cmd` 或 `sh 04-update.sh`。CC Switch 用户先更新仓库里的技能，再同步本机运行环境。
- 已获授权用户也可下载 `psasp-powerflow-skill-v2.4.0.zip`，核对 `SHA256SUMS.txt` 后解压。手动安装时可选 `PSASP_REGISTER_MCP=1`。默认按需运行。

自动检查覆盖合成数据、安装、自检、CLI、MCP、整定公式与交付文件一致性。未启动厂商软件。PSASP 7.4.1 的真实潮流、短路计算、窗口截图和图纸仍需现场验收。
