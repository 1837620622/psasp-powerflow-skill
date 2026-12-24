## PSASP Powerflow v2.3.0

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.0/docs/install.md) · [变更记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.0/CHANGELOG.md) · [建模、短路与整定](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.0/skills/psasp-powerflow/references/protection.md) · [Windows 现场验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.3.0/docs/verification.md)

### 新增：建模、短路计算与继电保护整定

- `model` 从 JSON、Excel 或 CSV 参数表建立电网模型，检查孤岛、缺参数、重复编号和电压等级冲突，可写出候选 PSASP LF/ST 卡片。
- `shortcircuit` 用对称分量法和节点阻抗矩阵独立计算三相、两相、单相接地、两相接地短路，支持母线和线路任意百分比位置、过渡电阻、最大、最小、正常、检修方式批量，计及变压器接线组别和中性点接地方式。
- `scnative` 在本机确认后调用 `PSASP_SC_EXE` 指定的短路程序并留存原始文件，`scimport` 按明确映射导入原生报表，`sccompare` 与独立计算逐项对比。原生短路接口仍需 7.4.1 现场验收。
- `setting` 整定三段式电流、零序电流、距离、变压器差动和复压过流、自动重合闸、母线差动和线路纵差，校验灵敏度、保护范围、时间级差和上下级配合，不满足时修正并保留不通过结论。系数和判据均可配置并注明来源。
- `setting` 一次生成继电保护整定计算表（含公式）、保护定值单、灵敏度及配合校验表、整定计算书、定值编制说明、计算复核报告、短路电流计算表、电网原始参数表、保护配合曲线和保护配置图。
- `simulate` 推演故障后的保护动作、跳闸、重合闸和后加速时序，判断选择性。
- MCP 新增 `protect` 工具组，默认 `inspect` 组不变。

### 修复

- 临时目录清理在 Docker 等 overlayfs 环境中误判路径变化、保留缓存的问题已修复，只比较目录的设备号。

### 升级

- v2.2 用户运行 `04-update.cmd` 或 `sh 04-update.sh`。CC Switch 用户先更新仓库里的技能，再同步本机运行环境。
- 已获授权用户也可下载 `psasp-powerflow-skill-v2.3.0.zip`，核对 `SHA256SUMS.txt` 后解压。手动安装时可选 `PSASP_REGISTER_MCP=1`。默认按需运行。

自动检查覆盖合成数据、安装、自检、CLI、MCP、整定公式与交付文件一致性。未启动厂商软件。PSASP 7.4.1 的真实潮流、短路计算、窗口截图和图纸仍需现场验收。
