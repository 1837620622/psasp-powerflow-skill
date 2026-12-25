## PSASP Powerflow v2.6.1

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.6.1/docs/install.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.6.1/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.6.1/docs/compatibility.md)

### 核心升级

- **零 AI 出图 · 100% 原生软件导图与一致预览**：彻底移除 `diagrams.py` 及全部自绘 SVG 逻辑并强化文档清零；所有正式图与预览图必须来自 PSASP 7.4.1（`PSASP.exe`、`curve.exe`、`PSASPGEO.exe`）或用户显式选用的 PowSyBl 原生绘图模块。双工况收图新增原生 `PNG` 支持与 `.emf` 像素查重；GDI+ `EMF -> PNG` 新增 `rclBounds` vs `rclFrame` 边界防切边告警。
- **原生 `.slg` 单线图升级（元件级字号 + 全槽避让）**：精准解析并同步升级全部 7 类元件标注块中的 Qt4 `QFont` 字号字段（`a - 91 .. a - 19`），将默认 `9 pt` 同步提升至论文推荐 `11–12 pt`；补全线路 J 端/损耗与三绕组变全部 10 槽无冲突避让，强断言字节等长与拓扑 100% 守恒。
- **学术潮流报告与功率平衡精准修复**：修复 `native.read_result()` 缺 `kv` 字段时自动按 `base_kv * vm` 兜底计算（消除 `U/kV` 显示空白）；严格过滤三绕组虚拟星点不计入电压极值与合格率；计入 `shunts` 并联支路损耗参与功率平衡闭合；落实 GB/T 12325-2008 分压等级电压限值（35 kV+ ±5%、20 kV 及以下三相 ±7%、0.22 kV 单相 −10%～+7%）；规范多工况 Word 章节编号（`4.1`、`4.2`）与 Excel 平衡汇总公式列。
- **交付复验加固与清理容错**：`packagedelivery` 解压复验新增工程内潮流卡片（`LF.L1`+`LF.LP1`）收敛与无全零核查、明确列出重名冲突文件；`cleanup` 增加 Windows 只读文件自动解锁清理容错；`discovery.py` 补全至 17 个 PSASP 7.4.1 官方模块盘点。
- **README 与文档全面升级**：重写 GitHub `README.md` 突出零 AI 出图与科研三线表能力，彻底清理旧自绘图与 `package_delivery` 写法，补全 `references/api.md` 新增 5 个接口示例。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 可下载 `psasp-powerflow-skill-v2.6.1.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
