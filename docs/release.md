## PSASP Powerflow v2.7.0

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.7.0/docs/install.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.7.0/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.7.0/docs/compatibility.md)

### 核心升级

- **新增 PSASP → IEC `XIIDM 1.17` 无头转换器（`xiidm` / `psasp_xiidm`）**：纯数据模型翻译（零绘图代码），自动按变压器拓扑归并 `substation`、换算标幺阻抗至欧姆/西门子、合并三绕组变压器虚拟星点为 `threeWindingsTransformer`、写入 GB/T 12325 电压限值与跨引擎映射模板，拒绝含直流卡 `LF.L4` 的工程，并支持 `grid.json` 模型转换。
- **PowSyBl 工业级无头出图自动校验（`diagram-verification.json`）**：在 `checks=true` 时自动核验 `NAD` 节点/支路数，以及 `SLD` / `MATRIX` 每处 `sld-feeder-info` 端点的有功/无功读数、测量类型与箭头方向（含 `-0`），发现错数或反箭头立即拦停。
- **复杂项目全链路 MCP 端到端检错测试**：新增 `tests/test_xiidm.py` 与 `tests/test_mcp_complex_e2e.py`，覆盖 9 类复杂数据错误注入与检出、双回线互感+三绕组保护反例/正例对比、以及 PSASP 原生 `WMLFRTMsg.exe` 与 PowSyBl 无头潮流出图实机联调。
- **接口扩展**：CLI 增至 **44 条**命令，MCP 非 UI 全组增至 **43 项**工具（默认 `inspect` 仍保持 11 个）。明确两条零 AI 合规出图路线（PowSyBl 全无头原生 SVG vs PSASP 界面导出 EMF + GDI+ 无头预览）。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.7.0.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
