## PSASP Powerflow v2.8.0

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.0/docs/install.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.0/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.0/docs/compatibility.md)

### 核心升级

- **无头出图对齐 PSASP 视觉风格与 300/600 DPI 无损光栅化**：`powsybl` 新增 `style="psasp"` 官方配置，调用 `NadParameters`/`NadProfile` 与 `SldParameters`/`SldProfile` 原生启用中文母线名与 PSASP 7.4.1 `system_slg.xml` 原厂电压等级配色（500kV+ `#AA0000`、220kV `#AA007F`、110kV `#0000FF`、35kV `#00557F`、10kV及以下 `#005500`）；新增 `slg.extract_bus_positions` 与 `slg_positions`，将 `.slg` 母线几何坐标注入 PowSyBl NAD 官方固定布局；新增 `deliver.render_svg_to_png` 与 `export_png=true`，通过系统无头 Edge/Chrome 将原生 SVG 无损转存为 300/600 DPI 白底 PNG（非白像素守恒校验，可直接嵌入 Word）。全程零 AI / Python 自绘。
- **科研出版全栈报告（Word + 公式 Excel + LaTeX `booktabs`）与去 AI 味学术排版**：`word.py` 升级为国标 GB/T 7713 学术排版（五号宋体/黑体 + Times New Roman 三线表、加权列宽网格、首行缩进正文、表注与页眉页码）；`powerflow_report.py` 去除套话并同步生成 `潮流计算分析报告.docx`、`潮流计算汇总表.xlsx` 与可直接复制的 `潮流计算三线表.tex`；内置双工况对比、调压/无功补偿前后对比分析表及 N-1 开断静态安全越限矩阵，支持直接传入 `.png`/`.emf`/`.svg` 原生图自动无头嵌入。
- **PSASP 7.4.1 多专业实机适配与 EXE 纠偏**：修正 `discovery.py` 模块映射（`mscnew.exe` 为 `SCCalc.dll` 调度的短路核心，`wmms.exe` 实为马达启动模块并新增 `native_sc` 误配拦截，补充 `Wsstlin.exe`）；`native.py` 新增 `allow_dc=true` 适配交直流潮流（兼容 `LF.L1` `NULL1` 占位、`LF.L4`/`LF.NL4` 与 58 字段 `LF.NP4` 解码，实机 `WMLFRTMsg.exe` 求解官方 `TESTPRO` 交直流功率闭合误差 `-0.00004 MW`）；`dynamics.py` 扩展支持 PSASP 7.x 13 列 `STANA.DAT` 与 `STCRIT.RES`（功角超 180°、低电压持续时长、频偏统计）及小干扰特征值频段分类、弱/负阻尼排序与 `dynamics_booktabs.tex` 导出。
- **Windows + PowSyBl MCP 稳定性加固**：`xiidm` 加载预检改用按次退出的隔离子进程，`mcp_server.py` 主线程预热 `openpyxl`，彻底消除 Windows 下可选 `numpy`/OpenBLAS 在工作线程引发的 `DllMain` 死锁。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.0.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
