# PSASP Powerflow Skill

**传康Kk · v0.9.0**　|　Codex · Claude Code · MCP stdio · Python CLI

用于排查 PSASP 潮流导出清零、复算交流潮流、核对支路方向和生成图表。可以从一份 Excel 工况开始，也可以从已有工程的 Temp 副本开始。每一次运行单独保留输入、结果和校验记录。

[快速开始](#快速开始) · [接入助手](#接入-codex-与-claude-code) · [导出清零](#界面有结果导出却是零) · [功能清单](#功能清单) · [版本验收](docs/compatibility.md) · [测试记录](docs/verification.md) · [下载 ZIP](https://github.com/1837620622/psasp-powerflow-skill/archive/refs/heads/main.zip)

> [!IMPORTANT]
> **非开源，仅供参考。个人学习也须事先取得作者书面授权，禁止商业用途，禁止未经许可的爬虫抓取、批量采集、镜像与二次发布。** 需要授权使用请联系作者 [传康Kk](https://github.com/1837620622)。请阅读 [使用条款](LICENSE) 和 [第三方许可](THIRD_PARTY_NOTICES.md)。公开仓库无法技术性阻止全部下载与抓取，平台规则、法定例外和上游许可仍适用。

![由内置三站环网独立计算生成的潮流分布图](docs/media/flow.svg)

这张图来自随包的 [三站环网](skills/psasp-powerflow/assets/ring.json)。例如 L2 在表里按 B、C 排列，B 端有功约 −27.37 MW，C 端约 +27.49 MW。程序按两端注入判断，箭头从 C 指向 B。点击离线报告中的支路，会定位到对应的数据行。图、表和 JSON 共用本轮结果。

| [电气接线简图](docs/media/singleline.svg) | [局部地理接线图](docs/media/geo.svg) | [P–V 负荷增长曲线](docs/media/margin.svg) |
| :---: | :---: | :---: |
| ![电气拓扑](docs/media/singleline.svg) | ![地理拓扑](docs/media/geo.svg) | ![电压曲线](docs/media/margin.svg) |
| 给定网格和等值星点 | 使用示例坐标，非真实站址 | 首个告警为 T1 过载 |

## 能在哪些环境运行

| 能力 | Windows | macOS，包括 Apple Silicon | Linux |
| --- | --- | --- | --- |
| Python、CLI、MCP、独立求解、Excel 和图表 | 支持 | 支持 | 支持 |
| 诊断已复制的 Temp、导入结果、检查基础表 | 支持 | 支持 | 支持 |
| 调用已授权的 PSASP 计算引擎 | 需本机配置和验收 | 可分析 Windows 导出的副本 | 可分析 Windows 导出的副本 |
| 启动界面、控件操作和原始窗口截图 | 需本机交互式桌面 | 不提供本机 GUI 控制 | 不提供本机 GUI 控制 |

**适配目标为 PSASP 7.4.1。** 原生接口处于候选适配阶段，尚未完成厂商软件实机联调。公开资料中出现的 7.41 只作线索。代码会检查文件版本、字段、作业和单位。请在第一次使用前完成 [同版验收](docs/compatibility.md)，核实本机布局。软件主体、许可证、厂商工程与用户数据均不随附。本项目为独立工具，与厂商无隶属关系。

独立计算输出 `independent-ac`，读取已有 PSASP 结果标为 `psasp-import`，实际运行本机原生引擎并通过结果校验才标为 `psasp-native`。程序重绘的图表与 `screenshot.png` 原始窗口截图分别保存。

## 快速开始

以下操作面向已获得使用许可的用户。下载并解压仓库，在包含 `requirements.txt` 的目录打开终端。推荐 Python 3.12。需要导出 4K PNG 和 PDF 时安装 [Inkscape](https://inkscape.org/) 和中文字体，也可使用系统中已有的 Chrome、Edge 或 Chromium。无渲染器时仍可生成 SVG 和 HTML。

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe selfcheck.py --root work
```

**macOS 或 Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python selfcheck.py --root work
```

下文的 `python` 均指上面安装过依赖的解释器。可以直接把 `python` 替换为它的路径。不要删除或移动已注册的虚拟环境。

```bash
python selfcheck.py --root work --render
python -m unittest discover -s tests -v
```

`selfcheck.py` 只使用内置数据。它会生成潮流图、接线图、地理图、P–V 图，完成 Excel 往返和专项计算。命令输出 `index` 指向工作区内的运行索引。打开 `runs.flow` 对应目录下的 `report.html`，查看交互图和数据表。加 `--render` 后，四组 PNG 或 PDF 缺少任何一份都会报错。

本次 Linux 验证通过 **120 项测试**。环网 3 次迭代收敛，支路有功损耗 **0.861069 MW**，最大失配 **1.854 × 10⁻¹⁰ pu**。另外读取 MATPOWER 九节点算例，4 次迭代收敛，支路有功损耗 **4.641021 MW**。[查看数值、误差和未测环境](docs/verification.md)

## 接入 Codex 与 Claude Code

两种入口可独立使用。Skill 提供任务步骤和资料，MCP 提供本地可调用工具。仅使用 CLI 不需要注册客户端。安装脚本默认只复制到本用户的技能目录，不改工程。加 `--register` 才会调用已安装的客户端命令登记同名 MCP 服务。

```bash
python install.py --client codex --workspace work --register
codex mcp get psasp-powerflow
```

```bash
python install.py --client claude --workspace work --register
claude mcp get psasp-powerflow
```

都已安装时可以一次使用 `--client both`。已有同名目录时默认停止，确认更新时追加 `--upgrade`，旧目录会备份在技能目录同级的 `psasp-backups`。工作区只放本次获准处理的文件。首次安装后打开新的客户端会话，确认工具列表。手动配置、更新和卸载见 [接入指南](docs/clients.md)。

可以直接这样提问。

> 帮我检查 work 里的 Temp 和导出表。先保留现场，确认是哪一个作业，找出哪些母线变成了零，列出原值、导出值和行号。不要修改原工程。

> 读取 evening.xlsx，检查平衡机和三绕组参数，计算晚峰潮流。标出反向支路，给我潮流分布图、网损、母线电压表和不满足限值的设备。

> 用环网做 N−1 和负荷增长，画出 D、E、F 三个节点的 P–V 曲线，查清楚最先碰到的是电压还是线路容量限制。

## 界面有结果，导出却是零

**先保存仍能看到的结果。** 记下方案名、作业名、计算时间和系统基准。保留截图、原导出表、完整 Temp 副本与文件时间。重算、切换作业和清空结果都可能覆盖线索。

```bash
python skills/psasp-powerflow/scripts/pf.py doctor --root work
python skills/psasp-powerflow/scripts/pf.py scan . --root work
python skills/psasp-powerflow/scripts/pf.py temp Temp --root work
```

如果原生结果仍然完整，复制 [结果配置](skills/psasp-powerflow/assets/native-profile.json) 到 work，先按 [原生文件说明](skills/psasp-powerflow/references/native.md) 与本机已知作业校准。按实际表头写 [mapping.json](skills/psasp-powerflow/references/audit.md)。下面的 RUN 要换成导入命令返回的实际目录名。

```bash
python skills/psasp-powerflow/scripts/pf.py import Temp --root work --profile native-profile.json
python skills/psasp-powerflow/scripts/pf.py audit runs/RUN --root work --other exported.xlsx --options mapping.json
python skills/psasp-powerflow/scripts/pf.py verify runs/RUN --root work
```

| 检查结果 | 下一步 |
| --- | --- |
| MATCH | 所选字段通过。确认导出的确是用户要看的方案和列 |
| ALL_ZERO、ZERO_COLUMN、PARTIAL_ZERO | 在 `issues.csv` 对照行号、对象、期望值和导出值，检查选择的结果集、表头、单位与格式 |
| EMPTY、MISMATCH | 先看缺失、公式、重复编号、读错工作表和单位换算。空白不会按数值零填充 |
| 原生文件过期、缺卡、未收敛或无法确定来源 | 保留现有记录。输入完整时尝试 [输入卡复算](skills/psasp-powerflow/references/cards.md) 或在授权 Windows 环境新建一次计算。无法恢复已被覆盖的旧数值 |

示例中把东郊 B 的电压从 1.00782226 pu 改成 0，其余列保持不变，核对结果为 `PARTIAL_ZERO`，定位到第 3 行。工具能定位差异，软件清零的具体原因仍要结合现场判断。

## 功能清单

共 **21 个 MCP 工具、28 个 CLI 命令**。CLI 的基本写法为 `python skills/psasp-powerflow/scripts/pf.py 命令 相对输入路径 --root work`。配置文件也按工作区相对路径读取。所有 MCP 名称使用 `psasp_` 前缀。

| 任务 | CLI | MCP 工具名，省略前缀 |
| --- | --- | --- |
| 环境、工程、Temp | doctor、scan、temp | doctor、scan、diagnose |
| 环网、自建 JSON | demo、solve | demo、solve |
| [Excel 模板与导入](skills/psasp-powerflow/references/exchange.md)、MATPOWER v2 静态矩阵 | template、excel、matpower | exchange |
| [LF 输入转换](skills/psasp-powerflow/references/cards.md)、[原生结果与重算](skills/psasp-powerflow/references/native.md) | cards、import、native | from_cards、import、native |
| 带预期原值的副本改卡、离线 MYD 基础表 | patch、database | patch_copy、database |
| 支路开断、负荷倍率、[P–V 扫描](skills/psasp-powerflow/references/margin.md) | scenarios、margin | scenarios、margin |
| [标幺换算、三相短路、无功灵敏度、调压、经济调度、单机暂态](skills/psasp-powerflow/references/studies.md) | per_unit、fault3、sensitivity、regulate、dispatch、smib | study |
| [小扰动模态、谐波阻抗与 THDv](skills/psasp-powerflow/references/spectrum.md) | small_signal、harmonics | study |
| [导出核对、两轮差异及清单](skills/psasp-powerflow/references/audit.md) | audit、diff、verify | audit_export、compare、verify |
| [接线图](skills/psasp-powerflow/references/topology.md)、[报告与图片](skills/psasp-powerflow/references/report.md) | topology、计算时加 --render | topology、figure |
| [Windows 控件、菜单、动作序列、截图](skills/psasp-powerflow/references/desktop.md) | desktop | window、operate |

内置 [参数样例](skills/psasp-powerflow/assets/options) 可复制到工作区修改。独立潮流支持 2 至 500 个等值节点、单一平衡母线、可恢复的 PV/PQ 限幅、变比、移相、并联回路与三绕组星形等值。上限 9 个等值节点和 10 条支路时尝试自动网络布局，过密时改用分页连接表。手工坐标接线图上限 12 个等值点、20 条支路。地理图使用给定经纬度，不推断站址或真实线路走廊。

**专项分析有明确建模边界。** 经济调度按给定离散候选复算，稳定性提供单机模型和静态负荷扫描，短路采用正序对称三相模型。详见 [与 PSASP 公开模块逐项对照](docs/compatibility.md)。本项目不替代全网仿真平台或工程安全评审。

## 输出与复核

| 文件 | 用途 |
| --- | --- |
| `result.json`、`results.xlsx`、`buses.csv`、`branches.csv` | 完整数值、母线与支路表、收敛轨迹及告警 |
| `report.html`、`flow.svg`、`figure-audit.json` | 离线图表联动、矢量图、方向与渲染检查 |
| `topology.svg`、`margin.svg` | 在各自的运行目录查看接线与 P–V 图 |
| `summary.json`、`rows.csv`、`issues.csv`、`differences.csv` | 专项结果、异常与核对记录，按实际任务生成 |
| `manifest.json`、`request.json` | 完整性校验和运行参数。桌面操作不保存请求正文，校验清单不提供身份认证 |

原始工程、导出文件和截图可能包含敏感信息。请勿将它们提交到 GitHub。报告只供获授权的离线研究与校核，涉及工程决策须由具备资质的人员复核。

© 2026 [传康Kk](https://github.com/1837620622)　·　[使用授权](LICENSE)　·　[第三方声明](THIRD_PARTY_NOTICES.md)　·　[使用指南](skills/psasp-powerflow/SKILL.md)
