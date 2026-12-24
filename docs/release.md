## PSASP Powerflow v2.3.2

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.2/docs/install.md) · [变更记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.2/CHANGELOG.md) · [建模、短路与整定](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.2/skills/psasp-powerflow/references/protection.md) · [Windows 现场验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.2/docs/verification.md)

### 本次修复

更正检修线路虚拟接地、变压器端口零序电流、混合单位变比和单独导出时的对侧时限。逐运行方式复核相继动作，保留实际控制的配合对象与时间。整定计算表从输入复算，配合曲线分支绘制，重叠段保留真实坐标。

[两套合成算例的 18 条原始告警逐项复核](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.2/docs/relay-audit.md)

辐射网和双回线仍分别有 6 条和 12 条未通过。合并同一保护范围的重复提示后，分别是 4 项和 11 项。没有改动算例或放宽判据。方向复核中的假设值未写回定值。

### 使用前核对

- 导入表请填写 `units.current`。标幺电流还须给出 `units.base_mva` 和 `kv_base` 列。已有公式的表请在副本中转为数值。
- 旧版运行目录留作归档。需要跨命令引用结果时，请在同一版本重新生成相关记录。
- `python selfcheck.py --root "$HOME/PSASP-Work" --protection` 使用两份合成电网检查交付流程。自检成功只说明流程与文件检查通过，请单独查看各项校验结论。

### 升级

- 已安装的用户运行 `04-update.cmd` 或 `sh 04-update.sh`。CC Switch 用户先更新仓库里的技能，再同步本机运行环境。
- 已获授权用户也可下载 `psasp-powerflow-skill-v2.3.2.zip`，核对 `SHA256SUMS.txt` 后解压。手动安装时可选 `PSASP_REGISTER_MCP=1`。默认按需运行。

自动检查覆盖合成数据、安装、自检、CLI、MCP、整定公式与交付文件一致性。未启动厂商软件。PSASP 7.4.1 的真实潮流、短路计算、窗口截图和图纸仍需现场验收。
