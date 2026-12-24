# Windows 现场检查

## 开始前

需要已授权的 PSASP 安装、普通交流作业和本机可交互桌面。软件仍显示计算值时，先用 [窗口取图](desktop.md) 留存作业名、母线、功率和图层。等原软件写盘结束，保留整个工程或同一作业的 Temp 副本和文件时间。不要先重算来排查旧表为什么清零。

使用完整发行包时先运行 `01-install.cmd`。只有技能目录时，在本目录用装有 openpyxl 和 MCP 的 Python 运行 `python scripts/windows_test.py --check-only`。安装检查只查找候选引擎，不检验授权、不启动程序。

## 选择本机安装和作业

- `02-test.cmd --check-only` 查运行进程、注册表、常用安装目录和显式配置。引擎候选为 `WMLFRTMsg.exe` 和 `Wmlfmsg.exe`。安装在自定义目录时用 `02-test.cmd --install-dir "D:\Power\PSASP"`。核对“关于”页和实际程序路径，不能按文件夹名推定版本。
- 双击 `02-test.cmd` 或把含 `LF.L0`、`LF.L1` 及配套卡片的作业副本文件夹拖到脚本上。未指定目录时，程序先查工作区，再查安装目录下的示例目录。找到多个候选时按编号选，找不到就手选。若只有图形工程，先在 PSASP 生成这份作业的计算输入。
- 核实程序、版本、作业、摘要和校准文件，复核截图范围和保存程序绑定的影响，手动输入本次显示的随机串。此确认只对本次计算有效。开启截图时，按提示在 5 秒内切回未最小化的目标窗口。多窗口时可传 `--hwnd` 指定句柄。截图失败单独记错，即使算完也要查缺图原因。只验引擎可用 `--no-capture`。`--timeout 300` 设置原生计算超时秒数。
- 本地用户记录 `%LOCALAPPDATA%\PSASP-Powerflow\binding.json` 保存选定的程序路径和 SHA-256。程序升级后核实更换原因，运行 `02-test.cmd --rebind`。若设置了 `PSASP_UI_EXE` 或 `PSASP_LF_EXE`，显式配置优先，先检查它们是否仍指向旧版。重启已运行的 MCP 服务。
- 批处理机器先完成可信绑定。用[本机单次确认](consent.md)批准 fieldtest，180 秒内按相同作业、配置和参数运行。启动器的 `--confirm` 仅消费已有许可，须明确指定工作区内的作业。若工作区已有 profile.json，两边都需指定同一配置。设置 `PSASP_NONINTERACTIVE=1` 只允许检查安装或消费已有许可，不能自动批准。不得让脚本在多份作业中自行择一执行。测试结束读取本次报告，退出码 0 表示所选检查通过，2 表示检查未完成或参数错误，3 表示启动器缺少安装或文件。

## 查看本轮结果

实机记录默认存放在 `%USERPROFILE%\PSASP-Work\runs`，每轮新建独立目录，例如 `fieldtest-a1b2c3d4e5f6`。`PSASP_WORKSPACE` 可指定项目专用目录。打开自动弹出的结果文件夹，依次查阅下面的文件。

| 文件 | 要看什么 |
| --- | --- |
| `检查结果.txt`、`report.json` | 是否仅检查安装，计算、导表、截图和校准是否分别通过。失败时查看阶段、原文和排查提示 |
| `Temp`、`native-temp`、`native-run.json` | 输入快照、本次原生运行目录、程序版本与退出码。核对 LF.CAL、LFCAL.LIS 和新生成的 LF.LP 系列 |
| `raw/原始结果.xlsx`、`raw/*.csv` | 原始母线、支路和迭代轨迹。未校准时保留软件原值，不能自行填 MW、kV、度或方向 |
| `results.xlsx`、`result.json`、`comparison.json` | 配置与输入指纹匹配时换算并导表。有有效基准才做对照，发现差异逐项回看 |
| `before`、`after` | 本机窗口原图、视图和截图信息。隔离计算不会刷新原工程，`gui_result_link_verified=false`，必须另行核对作业和图面读数 |
| `diagnosis.json`、`progress.jsonl`、`private.log` | 可用时查看卡片诊断、步骤耗时及错误详情，仅留本机 |
| `support.zip` | 只装入 `support.json`，记录工具和程序版本、阶段、错误码、时间及已知结果文件状态。分享前自行检查，不自动上传 |

未校准时可先跑一次检查原始文件。需要带单位的表时，按[校准步骤](protocol.md)核实同一输入，复核后将配置保存到工作区根目录 `profile.json`，或使用 `02-test.cmd "D:\Cases\Job\Temp" --profile "D:\Cases\verified.json"`。旧配置不匹配会停止，不会默默换算。

## 从 MCP 运行

先 `psasp_discover` 和 `psasp_doctor`。绑定有效后，`psasp_fieldtest` 的 `folder` 应为工作区内同一作业的相对目录，`confirm=true` 仅表示调用意图，仍须在本机先授权。MCP 需显式传入已核实的 `profile`，省略则只导出原始数值。`psasp_figure` 可取本轮运行后的 PNG，`psasp_verify` 检查清单。批量负荷和开断使用 `psasp_prepare`、`psasp_batch`，不反复点击界面。

## 字符集

用 `python scripts/pf.py encoding Job/Temp/LF.L1 --root "$HOME/PSASP-Work"` 或 `psasp_encoding` 读取编码、BOM、换行和歧义标记。支持 ASCII、UTF-8 含或不含 BOM、GBK（CP936）、GB18030、UTF-16 LE/BE。无 BOM 的 UTF-16 须有足够的字节序证据。`ambiguous=true` 时，拿软件内可辨认的中文名称核对。可在文本表格映射文件中指定 `"encoding":"cp936"` 再查。XLSX 不使用该字段。遇到字节截断或 BOM 冲突先保留原文件。改数值仅写新副本，按原编码核对可逆性和目标字节，不批量转码。
