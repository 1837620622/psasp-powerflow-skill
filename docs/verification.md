# Windows 现场验收与自动测试范围

## 实机证据与自动化回归

优先适配 PSASP 7.4.1。实机环境的原始版本标识和已经完成的普通交流潮流、工程复开、双工况原生 BMP 导图及 PNG 转换范围见[版本记录](compatibility.md#已完成的实机核对)。其他安装或补丁按下列步骤复验。

## 首次使用

先完成[安装和自检](install.md)。自动安装后从数据目录的 `releases` 下进入对应版本。检查本轮 `install-check.json` 及实际版本。进入现场测试时打开已授权软件，选好普通交流作业副本，把作业的 `Temp` 文件夹拖到 `02-test.cmd`。第一次没有校准配置也能尝试保留原始结果。核对路径与版本，手动输入本次显示的确认串后切回目标窗口。打开新目录的 `检查结果.txt`，查看 `native_tested`、`raw_export`、`screenshot` 和 `calibrated`。只查安装可运行 `.\02-test.cmd --check-only`，成功也不表示求解通过。详细步骤及文件用途见[实机检查](../skills/psasp-powerflow/references/field.md)。

双击 `03-collect.cmd`，选择所需图种和软件实际支持的格式，按给出的完整路径从原软件另存。每轮在工作区新建一个目录，例如 `收图-a1b2c3d4e5f6`。原图保存在该目录，程序另建子目录存放清单和核验副本，例如 `runs/collect-4c5d6e7f8a9b`。按返回的完整路径查看 `index.csv` 和同图提示。逐张复核原图的图层、图例、标注、支路方向和边缘，勿以图像格式校验替代读数核验。截图不能证明图窗显示的是隔离计算结果。

## 复测同一份作业

在授权 Windows 桌面，用一份有完整原生结果、已知收敛的普通交流作业副本开始。在发行包目录使用 README 的 `$py`、`$pf`、`$work`。

1. 对照关于页、程序文件版本、授权模块与 `doctor`。确认 PSASP_UI_EXE 和 PSASP_LF_EXE 来自可信安装。测试前关闭自动切换作业的操作。
2. 运行 `& $py selfcheck.py --root $work --capture`，5 秒内切回当前窗口。核对画布边缘、标题、母线名和数值。分别打开需要的三种图，按 README 另存并逐张检查。
3. 将同一作业的 Temp 复制到 `$work/Job/Temp`。运行 `detect Job` 和 `temp Job/Temp`。保存原始报表。按[校准](../skills/psasp-powerflow/references/protocol.md)替换参考值并确认，执行 `& $py $pf calibrate Job/Temp --options reference.json --root $work`。把复核通过的 profile.json 复制到工作区根目录。
4. 确认同意从隔离目录启动本机潮流程序，再执行下面的实机测试。

```powershell
& $py .\skills\psasp-powerflow\scripts\approve.py native Job/Temp --root $work --profile profile.json
if ($LASTEXITCODE -ne 0) { throw '本次操作已取消' }
& $py selfcheck.py --root $work --live Job/Temp --profile profile.json --confirm
```

测试会保留原始快照，导入基准，用同一输入执行原生计算，再比对母线、机组和支路字段。核对 native-run.json 的版本、进程、开始时间与退出码，核对新 LF.CAL、LFCAL.LIS、末次失配、结果文件和 comparison 目录。任一差异需查明原因，不能直接调整容差绕过。若原作业缺少有效基准，先从软件界面重新建立一份。

5. 另从软件导出报表，按[实际表头](../skills/psasp-powerflow/references/audit.md)建立 mapping.json，用 `audit runs/RUN --other report.xlsx --options mapping.json` 检查。至少核对一条非零相角母线、一台机组和一条有损支路两端的 P、Q。只改副本中的个别数值再查一次，确认差异能定位到具体行列。

## 自动检查与实机反馈

本版 Actions 在 Windows 和 Ubuntu 跑合成数据、CLI、MCP stdio、安装与升级检查。MCP 全工具测试实际启动服务，逐项调用启用的工具，对读写文件和独立计算检查样例结果，对需要外部引擎或桌面的操作检查拒绝及参数边界。另有 Ruff 静态检查。打包阶段从同一提交构建两次，比对校验和并在含空格的目录解压自检。厂商引擎与桌面的实机测试由现场安装完成。README 的 PowSyBl 图保留在对应软件的独立算例章节。

建议现场各取一个已知收敛、不收敛、解列的作业，并用导出表副本单独清零一列，核对本版是否提示。保留原始记录，确认每项输入、软件补丁号及退出状态。未知状态会停止批量，不要修改报告以让程序继续。

反馈时只填写脱敏后的系统版本、PSASP 关于页版本和引擎版本、技能版本、操作步骤、预期与实际、报错阶段和复现频率。不要公开原工程、绝对路径、截图、许可信息或日志压缩包。分享任何诊断记录前由本人检查内容。

## 另行运行的外部引擎检查

需要本机独立验证时，先确认运行环境与许可。项目中的 `tools/check_matpower.py` 和 `tools/check_powsybl.py` 保留真实算例入口，按每次请求在本机交互确认。Powerflow 外部引擎的计算及出图结果只能标注为该引擎的算例。自动发现的原生集成测试还需显式设置 `PSASP_LIVE_TESTS=1`，该开关不能批准计算。详见[外部程序](../skills/psasp-powerflow/references/bridges.md)。
