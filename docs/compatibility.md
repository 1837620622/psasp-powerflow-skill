# 软件和版本边界

## 已完成的实机核对

本技能的优先适配目标是 **PSASP 7.4.1**。Windows 实机核对时保留以下原始版本口径。

| 版本来源 | 本机记录 |
| --- | --- |
| 工程头 [Project] version | 7.4104 |
| 图形程序中的版本标识 | 7.41.04 |
| PSASP.exe Windows 文件资源 | 7.3.2.5380 |
| WMLFRTMsg.exe 文件版本资源 | 未提供可识别版本号 |

已在该安装上用原生潮流引擎完成最大、最小两套普通交流工况计算，独立解压后复算。PSASP 图形程序打开工程和单线图，切换作业并分别通过“图形导出”保存 BMP，转换 PNG 后逐像素核对。软件关于页上的精确商品版本尚待现场确认。工程头、程序内标识和 Windows 文件版本用各自的原值记录。

v2.6.0 新增实机验证：自动发现选中本地安装目录并盘点 13 个官方模块与管理员权限要求（确认图形主程序与地理图需要管理员权限，潮流/短路/曲线等后台与辅助模块可直接调用）；纯 `ctypes` MSAA 在真实 Qt4 `curve.exe` 窗口成功枚举 57 条完整嵌套菜单并精准识别 `保存EMF`；原生 `WMLFRTMsg.exe` 求解、功率平衡与学术三线表报告、`.slg` 双样本无损解析与美学排版（`53 -> 100`、`65 -> 100`）、GDI+ `EMF -> 300 DPI PNG` 渲染与非白像素守恒、`packagedelivery` 拦截 `.py` 泄露与独立解压复验、`cleanup` 一键清空临时目录以及离线 `MYD` 只读检查全部通过。

v2.6.1 精修验证：扩展盘点 17 个 PSASP 7.4.1 官方模块（补充 `WMCURVE.EXE`、`GraphCfg.exe`、`View3D.exe`、`opf_report.exe`）；实测原生 `.slg` 全部 7 类元件标注块内 Qt4 `QFont` 字号（`9 pt`）同步升级与全槽位避让并保持 100% 字节等长与拓扑守恒；验证 `powerflow_report` 对真实 `native.read_result()` 的 `base_kv * vm` 兜底、三绕组虚拟星点过滤、并联支路损耗闭合及 GB/T 12325-2008 分压电压考核；验证交付 ZIP 内潮流卡片（`LF.L1`+`LF.LP1`）收敛复验、EMF 边界防切边告警、双工况 PNG/EMF 像素查重以及 Windows 只读文件安全清理容错。

v2.7.0 无头出图与复杂项目核验：新增 `xiidm` 纯标准库转换器（PSASP 纯交流 `LF.L*` / `grid.json` → IEC `XIIDM 1.17`），结合可选 `pypowsybl==1.16.1` 在不启动任何桌面 GUI 条件下完成无头求解、导出真实 `NAD` / `SLD` / `MATRIX` SVG 与自动逐读数/逐箭头校验（`diagram-verification.json`）。在真实 PSASP 7.4.1 纯交流 8 母线 16 支路工程副本（含双回线、非标准变比变压器、并联电容器与 PV/PQ/平衡节点）上实测：`xiidm` 修正了 `LF.L5` 控制码（`ctrl<=0` 为 Vθ/PV、`ctrl>0` 为 PQ）、`LF.L2` 并联电容负电抗表示以及 `LF.L3` 变压器变比与二次侧阻抗 `tap²` 折算，在 `distributed_slack=false` 单平衡模式下两引擎 8 母线最大电压偏差 ≤ **0.00005 p.u.**、最大相角偏差 ≤ **0.001°**，无头导出的 4 张矢量图（56 处读数与箭头）100% 校验通过。PE 级核实 PSASP 7.4.1 `PSASP.exe` / `SLGUiLib.dll` / `curve.exe` 为 32 位 Qt4 GUI 且无命令行导图开关，故两套路线边界清晰。

v2.8.0 科研出版全栈与多专业实机适配：结合本机 PSASP 7.4.1 官方 `system_slg.xml`、`AppInOutFile.xml`、`SCCalc.dll`/`MSCalc.conf` 及官方 `TESTPRO` 实机验证——① 无头 PowSyBl 出图支持官方 `style="psasp"` 电压等级原厂配色（500/220/110/35/10 kV）、中文母线名、`.slg` 母线几何坐标注入 NAD 固定布局以及系统无头 Edge/Chrome 300/600 DPI 白底 PNG 无损光栅化；② 学术报告升级为 GB/T 7713 五号三线表 Word + 带公式 Excel + LaTeX `booktabs` 三线表（内置双工况对比、调压/无功补偿前后对比与 N-1 静态安全越限矩阵）；③ 修正 `mscnew.exe` 为真短路核心、`wmms.exe` 为马达启动模块；④ 实机 `WMLFRTMsg.exe` 求解官方 `TESTPRO` 交直流算例（含 `LF.L1` `NULL1` 占位、`LF.L4`/`LF.NL4` 及 58 字段 `LF.NP4`），直流双极电流 `1.2 kA`、直流损耗 `57.2544 MW`，全网有功闭合误差 `-0.00004 MW`；⑤ 实测解析官方 `TESTPRO` 13 列 `STANA.DAT` 与 `STCRIT.RES`（201 步暂稳极值与低电压持续时长），并增强 `SST.EG1` 小干扰振荡频段与关键阻尼比分析。

v2.8.1 加固与实机终验：① 结合 Windows 崩溃日志与 `CrashDumps`（Qt 4.5.0 `qtaccessiblewidgets4.dll` 0xc0000005），`desktop.py` 默认跳过 Qt 窗口 MSAA 深度遍历；② `WMLFRTMsg.exe -nw` 在隔离 `TESTPRO\Temp` 实测交直流潮流 1 秒静默收敛（7 母线 8 支路，`dc_loss_mw=57.2544 MW`）；③ `probe.py` 移出 `wmms.exe` 并补全官方 `AppInOutFile.xml` 短路卡 `ST.SCC`/`ST.S14`/`ST.S11`；④ 五电压等级（500/220/110/35/10.5 kV）中文长站名三绕组变算例实测 `style="psasp"` 无头 NAD/SLD/MATRIX 65/65 读数与箭头校验全通过，300 DPI PNG 与 LibreOffice 渲染的 5 页学术 Word PDF 逐页目检零遮挡、零负零、零单字竖排。

v2.8.2 全栈深水审计修复与物理验算：① 修复 `xiidm.py` 三绕组变压器绕组阻抗统一折算至星点额定基准 `rated_u0 = max(u_kv)`，兼容 `i < 0`/`j < 0` 双方向与非 1.0 分接头，经 `pypowsybl` OpenLoadFlow 与显式星点母线展开网络对账误差 `≤ 1e-6`（双绕组公式经本机官方 `TESTPRO` 真机复核误差 `≤ 1e-7`）；② 修复 `intent.py`/`mcp_server.py`/`service.py` 全链路路由与 JSON Schema 对齐（`cleanup` 预览、`xiidm` 协同、`slg`、只读防误触、`allow_dc` 全链路透传）；③ 精修 `powsybl.py`/`deliver.py`/`slg.py`（斜向图例避碰、3WT 五档配色、多段折线共享拐点同步、竖直母线与新宋体支持、符号链接无头浏览器放行）；④ 加固 `audit.py` MyISAM 删除位与 `\x00` 截断、`dynamics.py` 故障瞬间同时间戳与 `nominal_hz`、`sequence.py` 多重互感全量拆分与 `native_sc.py` 误杀免疫；⑤ 精修 Word/Excel/LaTeX 报告引擎（16 列宽精准归 5000、独立绘图 ID、表头/表注防分离、交直流独立表与直流损耗列、补偿增损动态切换“增加”、`δu` 数字格式）与 `workspace_mgr.py` 零泄露门禁（`.docx`/`.svg` 内嵌隐私扫描、子目录 `__pycache__` 递归清理、崩溃回执修复恢复）。

自动化回归另外检查双工况卡片完整性、错误工况拦截、图纸来源记录、像素查重、临时脚本和截图遮挡处理。短路、暂态、小干扰及其他补丁的原生接口仍须在对应安装验证。

## 接口适用范围

| 本机软件或数据 | 当前可用接口 | 需要现场确认 |
| --- | --- | --- |
| PSASP 7.4.1（优先适配目标） | 注册表与进程探测、版本资源、LF 卡片、工程头版本、原生潮流候选接口、窗口取图和原图收取 | 具体补丁、授权模块、单位、参数、运行目录和原生结果 |
| PSASP 7.x、6.x | 工程、DAT 文件头和版本家族提示，按实测布局选择 LF 接口 | 没有通过对应安装的全版本验收。7.41 不推定为 7.4.1 |
| ST、SST、候选 MYD | 只读已识别的输出与离线固定行表 | 不执行动态求解或写入服务中的数据库 |
| MATPOWER 8.1 | Octave 或 MATLAB 调用 runpf，读取静态 v2 矩阵 | 本次未实算，需本机验证 Octave 或 MATLAB |
| PowSyBl | OpenLoadFlow 交流或直流，XIIDM、内置 IEEE 14、批量单线图、网络区域图、潮流与限值核对 | 本次仅测接口与合成数据，真实交流、直流、SVG、XIIDM 需另行核验 |
| OpenDSS | 已注册的 EPRI Windows COM 三相快照、窗口只读 | 需要官方软件和 pywin32，现场核验 |
| PowerFactory、PSS/E、PowerWorld | 经进程校验的真实 Windows 窗口读取与截图 | 没有集成这些软件的求解接口 |

Windows 负责 PSASP 桌面和本机候选引擎。Ubuntu 用于文件处理、MCP 和打包。独立外部引擎的实算需在配好相应软件的环境另行执行。macOS 未列入本版持续集成。Linux 通过文件检查不代表拥有 PSASP 的 Linux 图形程序。

标准菜单和原生按钮按简体、繁体、英文现场文本匹配。自绘菜单或匹配不唯一时查看控件树并手动核对。LF 文本检查 ASCII、UTF-8、GBK/CP936、GB18030、UTF-16 与换行，不能根据系统语言判断相角、功率或正方向。

[公开产品目录](https://www.psasp.cn/pinfo_726.html)可用于识别产品。公开信息不足以确认每个补丁的私有文件协议。实际字段和校准步骤见[版本与协议](../skills/psasp-powerflow/references/protocol.md)。

## 路径和桌面

建议在 Windows 使用本地盘的完整路径，在 Linux 使用本机绝对目录。解释器、服务和工作区可在不同目录。工具的 `folder`、`path` 和 `profile` 采用工作区相对路径，统一推荐 `Job/Temp`。不接受盘符相对路径、跨目录跳转、UNC 共享或工作区内部链接。先将云端、共享盘或其他系统的作业同步到独立的本地副本。Linux 保存文件名大小写。

Windows 的图形程序、引擎和 Python 可能使用不同代码页。工具会记录路径是否过长或可能无法通过本机 ANSI 编码往返。若旧程序仅在某些目录打不开文件，可用短英文工作目录对照，不要直接重命名客户的工程内容。详见[安装与升级](clients.md)和[现场检查](../skills/psasp-powerflow/references/field.md)。
