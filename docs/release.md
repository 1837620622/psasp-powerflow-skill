## PSASP Powerflow v2.8.1

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.1/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.1/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.1/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.1/docs/compatibility.md)

### 核心升级

- **根治 PSASP 7.4.1 Qt 4.5 崩溃隐患与引擎纠偏**：`desktop.py` 新增只读 `_qt4_accessible_crash_risk()` 检测并默认跳过 Qt 窗口跨进程 MSAA 深度遍历（避免 `qtaccessiblewidgets4.dll` 触发 `0xc0000005`）；`native.py` 对 `WMLFRTMsg.exe` 默认附加 `-nw` 无窗参数；`probe.py` 将 `SC_ENGINES` 修正为 `("mscnew.exe",)` 并返回 `misconfigured-motor-exe` 纠偏提示；`native_sc.py` 依官方 `AppInOutFile.xml` 补全 `ST.SCC`/`ST.S14`/`ST.S11`/`ST.NS4`/`SC.TMP`/`SCCAL.DAT`。
- **顶刊学术级零遮挡出图**：`powsybl.py` 恢复 `branch_labels`/`three_wt_labels`/`bus_descriptions`/`vl_descriptions`、关闭无样式注入黑球、新增 `_optimize_nad_layout()` 多象限防碰撞图例布局与三绕组变最小净距保护（无论有无 `.slg` 坐标均 0 `NaN`、0 重叠、0 压线）；`deliver.py` 在临时只读 HTML 渲染壳注入宋体 + Times New Roman、白底圆角卡片与 NAD/SLD 白色描边光晕（不改写原生 SVG 字节）；`slg.py` 新增元件本体障碍框避让与端点锚定拉直。
- **全栈学术报告精修与交直流全链路闭环**：`word.py`/`powerflow_report.py`/`latex.py`/`excel.py` 彻底消除 `-0.0000` 负零与科学计数法噪音、统一国标两行“物理量/单位”表头、启用宽表 9 pt 固定列宽与短表/图文防拆页；`service.py`/`protocol.py`/`operations.py`/`consent.py`/`workspace_mgr.py` 全链路贯通 `allow_dc`、`.tex` 交付放行与 `slg_positions_sha256` 哈希防篡改。
- **商业授权与清晰法律条款**：重写 `LICENSE` 与 `skills/psasp-powerflow/references/authorization.md` 为十条中英双语专有商业软件许可协议，新增 `docs/commercial-license.md`（三级授权对比、严禁行为、交付零源码隔离、工程安全免责、中国法管辖及授权申请模板）。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.1.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
