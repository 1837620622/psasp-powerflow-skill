# PSASP Powerflow

[![Verify](https://github.com/1837620622/psasp-powerflow-skill/actions/workflows/verify.yml/badge.svg)](https://github.com/1837620622/psasp-powerflow-skill/actions/workflows/verify.yml)
[发行包](https://github.com/1837620622/psasp-powerflow-skill/releases/latest) · [版本记录](CHANGELOG.md) · [兼容范围](docs/compatibility.md) · [实机验收](docs/verification.md)

在 PSASP 里算完潮流，画面上还有数，导出的表格却全是零。这个时候先保留当前作业，再去查原始卡片和导出表，通常比马上再算一次更有用。

本项目为 Codex 和 Claude Code 提供同一套操作步骤、命令行和本地 MCP 服务。可以读取工程副本、检查作业和单位、调用已安装的原生程序、抓取当前图窗，并把导出表与本次计算逐项比对。**不提供 Python 潮流求解器，不会在 PSASP 缺失时切到另一套软件计算。**

| 要做的事 | 入口 | 交付物 |
| --- | --- | --- |
| 定位版本、工程、当前作业 | `doctor`、`route`、`scan`、`detect` | 版本资源、文件特征、输入摘要、冲突提示 |
| 导出清零、疑似旧结果、计算不收敛 | `snapshot`、`temp`、`diagnose` | LF 文件副本、最后失配、文件时序、孤岛和零阻抗提示 |
| 核对单位与表格 | `calibrate`、`import`、`audit`、`diff` | 本次输入对应的配置、CSV、Excel、逐项差异 |
| 用本机 PSASP 重算 | `native`、`prepare`、`batch` | 独立工作目录、原生日志、负荷倍率和线路开断记录 |
| 修正已确认的参数 | `patch`、`restore` | 新输入、改动记录、反向修改副本 |
| 取图和选菜单 | `desktop`、`capture`、`menu`、`invoke`、`export` | 真实窗口 PNG、画布裁切或软件另存文件 |
| 已有动态结果和离线表 | `dynamics`、`database` | 暂态通道、小干扰模式、可识别的基础表 |
| 其他软件与交付校验 | `bridge`、`verify` | 独立引擎的原生结果、清单校验 |

## 在 Windows 开始

[1.0.0 发行说明](docs/release.md) · [Windows 与 Linux 验证记录](https://github.com/1837620622/psasp-powerflow-skill/actions/runs/51396575847)

使用 Python 3.12。解压发行包后在它的根目录打开 PowerShell。工作区另建，建议每个项目单独放置。下面的 `Job\Temp` 指一份保留文件时间的作业副本。

```powershell
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
$work = Join-Path $HOME "PSASP-Work"
$pf = ".\skills\psasp-powerflow\scripts\pf.py"
& $py selfcheck.py --root $work
& $py install.py --client codex --workspace $work --register
```

用 Claude Code 就把 `codex` 换成 `claude`。首次安装、升级、手动注册和环境变量见[客户端配置](docs/clients.md)。离线自检会实际连接 MCP，输出 `native_tested=false` 表示这次没有启动 PSASP。

## 画面还在，导出却没了

在任务管理器确认图形程序位置，把下方路径换成本机实际文件。运行后有 5 秒切回 PSASP。取图只针对已核实的窗口。

```powershell
$env:PSASP_UI_EXE = 'D:\Apps\PSASP7\PSASP.exe'
& .\skills\psasp-powerflow\scripts\capture.ps1 -Root $work -Python $py
& $py $pf snapshot Job/Temp --root $work
& $py $pf detect Job --root $work
& $py $pf diagnose Job/Temp --root $work
```

打开输出里的 `run` 目录。`screenshot.png` 保留整窗，`view.png` 保留客户区或指定裁切范围。要原始矢量图，就先运行 `& $py $pf export line.emf --root $work`，再在软件里把图另存到工作区的 `line.emf`，文件名要新建，扩展名要选该版本实际支持的格式。工具只接收文件，不把截图转成矢量图。

若卡片里有数，跟着[校准说明](skills/psasp-powerflow/references/protocol.md)确定电压、相角、功率和支路方向，再按[表格核对](skills/psasp-powerflow/references/audit.md)查零值落在哪一列。若卡片已经被覆盖，先找原作业备份或在本机重算，不能凭截图补齐其余结果。

## 软件原生出图

下图是 **PowSyBl 的 IEEE 14 节点网络中 VL4 电压等级的单线图**。OpenLoadFlow 完成交流潮流后，由 PowSyBl 直接导出 SVG。图中只展示该电压等级。可对照[原始结果摘要](docs/media/ieee14-vl4.json)和[产生这张图的运行记录](https://github.com/1837620622/psasp-powerflow-skill/actions/runs/51393846087)。

![PowSyBl 原生导出，IEEE 14 节点网络的 VL4 单线图](docs/media/ieee14-vl4.svg)

图中 T4-9-1 的无功显示为 −0。原生结果是 −0.428 Mvar，图面取整后仍保留流入方向。自动检查会把 6 个连接点的 12 处有功、无功读数和箭头对回未取整的计算表。

PSASP 的电气接线图、地理接线图和潮流分布图由现场软件打开对应图窗后分别取图。项目没有附带厂商授权或客户工程。**PSASP 7.4.1 是优先适配目标，实机结果仍需在有授权的 Windows 环境核验。** 未把其他软件的图当作 PSASP 验收结果。

## 进一步使用

- [操作顺序](skills/psasp-powerflow/SKILL.md) · [原生潮流和批量工况](skills/psasp-powerflow/references/native.md) · [菜单和按钮](skills/psasp-powerflow/references/navigation.md) · [截图和画布](skills/psasp-powerflow/references/desktop.md)
- [暂态与小干扰](skills/psasp-powerflow/references/dynamics.md) · [MATPOWER、OpenDSS、PowSyBl](skills/psasp-powerflow/references/bridges.md) · [参考项目与贡献说明](CONTRIBUTORS.md)

## 作者及使用条件

作者 [传康Kk](https://github.com/1837620622)。本项目原创部分为公开可见的专有代码，非开源，仅供参考。**个人学习、安装、使用或修改均需事先取得作者书面授权。禁止商用，未经许可禁止爬虫抓取、批量采集、训练和再发布。** 需要授权请联系作者。公开仓库不能技术性阻止他人读取。具体范围和例外见 [LICENSE](LICENSE) 及[第三方声明](THIRD_PARTY_NOTICES.md)。
