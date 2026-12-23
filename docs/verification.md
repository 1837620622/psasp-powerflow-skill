# Windows 现场验收与自动测试范围

## 首次使用

在完整发行包内双击 `01-install.cmd`，打开已授权软件，选好普通交流作业副本，把作业的 `Temp` 文件夹拖到 `02-test.cmd`。第一次没有校准配置也能尝试保留原始结果。核对路径与版本，输入 Y 后切回目标窗口。打开新目录的 `检查结果.txt`，查看 `native_tested`、`raw_export`、`screenshot` 和 `calibrated`。只查安装可运行 `.\02-test.cmd --check-only`，成功也不表示求解通过。详细步骤及文件用途见[实机检查](../skills/psasp-powerflow/references/field.md)。

双击 `03-collect.cmd`，选择所需图种和软件实际支持的格式，按给出的完整路径从原软件另存。查看 `index.csv` 和同图提示。逐张复核原图的图层、图例、标注、支路方向和边缘，勿以图像格式校验替代读数核验。截图不能证明图窗显示的是隔离计算结果。

## 复测同一份作业

在授权 Windows 桌面，用一份有完整原生结果、已知收敛的普通交流作业副本开始。在发行包目录使用 README 的 `$py`、`$pf`、`$work`。

1. 对照关于页、程序文件版本、授权模块与 `doctor`。确认 PSASP_UI_EXE 和 PSASP_LF_EXE 来自可信安装。测试前关闭自动切换作业的操作。
2. 运行 `& $py selfcheck.py --root $work --capture`，5 秒内切回当前窗口。核对画布边缘、标题、母线名和数值。分别打开需要的三种图，按 README 另存并逐张检查。
3. 将同一作业的 Temp 复制到 `$work/Job/Temp`。运行 `detect Job` 和 `temp Job/Temp`。保存原始报表。按[校准](../skills/psasp-powerflow/references/protocol.md)替换参考值并确认，执行 `& $py $pf calibrate Job/Temp --options reference.json --root $work`。把复核通过的 profile.json 复制到工作区根目录。
4. 确认同意从隔离目录启动本机潮流程序，再执行下面的实机测试。

```powershell
& $py selfcheck.py --root $work --live Job/Temp --profile profile.json --confirm
```

测试会保留原始快照，导入基准，用同一输入执行原生计算，再比对母线、机组和支路字段。核对 native-run.json 的版本、进程、开始时间与退出码，核对新 LF.CAL、LFCAL.LIS、末次失配、结果文件和 comparison 目录。任一差异需查明原因，不能直接调整容差绕过。若原作业缺少有效基准，先从软件界面重新建立一份。

5. 另从软件导出报表，按[实际表头](../skills/psasp-powerflow/references/audit.md)建立 mapping.json，用 `audit runs/RUN --other report.xlsx --options mapping.json` 检查。至少核对一条非零相角母线、一台机组和一条有损支路两端的 P、Q。只改副本中的个别数值再查一次，确认差异能定位到具体行列。

## 自动检查

Windows 和 Ubuntu 跑单元测试、CLI 和真实 stdio 会话。两项独立外部程序测试分别使用 GNU Octave 运行 MATPOWER case9 以及 OpenLoadFlow 运行 IEEE 14。所有任务通过后，Actions 从同一提交打包两次，比较 SHA-256，再在含空格的解压目录里重跑自检。CI 没有安装 PSASP，不执行其图形桌面或授权验证。现场目录包含工程数据，不上传到公开 CI。

## 可复核的对照结果

[1.0.0 的历史运行记录](https://github.com/1837620622/psasp-powerflow-skill/actions/runs/51396575847)中，MATPOWER 8.1 的 case9 经过 4 次迭代收敛，发电 319.641021 MW、负荷 315 MW，支路两端有功之和 4.641021 MW。该检查还核对母线顺序、机组、额定电压范围和结果清单。

IEEE 14 取 VL4 的三条线路、两台变压器和一处负荷，按端点匹配有功和无功。check_powsybl.py 核对节点净注入、图面舍入、测量类型及方向。README 图和新生成的图都要通过同一份数值检查。详见每次 Actions 的 powsybl-evidence 中的 diagram-check.json。

## 1.1.0 验证项

[本版发布前的运行记录](https://github.com/1837620622/psasp-powerflow-skill/actions/runs/51405553428)覆盖 Windows、Ubuntu 的 Python 3.11 至 3.13 组合，真实 stdio、安装与重装、中文路径、无 PSASP 时的失败回执、缺图超时和可复现打包。Windows 和 Ubuntu 均使用 PyPowSyBl 1.16.1 运行原生接口。最终发布提交见 [Verify](https://github.com/1837620622/psasp-powerflow-skill/actions/workflows/verify.yml)。

- OpenLoadFlow 计算 IEEE 14 的交流和直流工况。交流校验检查 14 条母线、20 条支路与 40 个端点，保存 VL4、VL5 的单线图、全网区域图与 S1、S2、S3 多站合图。核对 38 处功率标注、端别和箭头。平衡母线另按求解器回执中的有功失配核对，不把显示舍入当成实际误差。IEEE 14 缺少适用的电压和电流限值，对应状态保留为缺项。
- 用 PowSyBl 自带 Eurostag 教程网络调整两处限值，导出 XIIDM 再读回，要求定位低压电压等级 `VLHV1` 和线路 `NHV1_NHV2_1` 的 ONE 端过流。这个工况用于回归测试。
- 跨软件映射用静态字段测试覆盖反向端点、跨 ±180°、无功偏差、不同同步分区和清单变化。尚未在同一真实 PSASP 与 XIIDM 工程上做数值一致性验收。
