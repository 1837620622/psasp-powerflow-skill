---
name: psasp-powerflow
description: "用于 PSASP 安装识别、原生实机测试、批量工况、编码诊断、报表核对和原图导出。针对 PSASP 电力系统分析综合程序、6.x 和 7.x 工程、7.4.1、LF 卡片、潮流不收敛或导出清零，识别本机版本和原生接口，核对作业，运行获准的潮流计算，读回暂态与小干扰结果，截图并收取原生图。也用于明确指定的 MATPOWER、OpenDSS、PowSyBl 潮流和 PowerFactory、PSS/E、PowerWorld 窗口取图。"
---

# PSASP Powerflow

始终按实际软件和作业区分结果。用用户的语言说明现象、依据和下一步，保留原软件菜单原文、单位和方向。使用前看[授权说明](references/authorization.md)。

## 选择入口

正常作业优先通过 MCP 或本机脚本处理文件、执行单次及批量计算。先看 `psasp_doctor`、`psasp_discover` 和 `psasp_route`，按实际软件、版本线索、可用协议和授权范围选接口。Windows 原生安装与取图见[实机检查](references/field.md)，Linux 使用文件流程或已明确选择的外部引擎。远端会话不假设能操作用户电脑。中文乱码先用 `psasp_encoding`，不要改写原文件。需要从代码调用或跨软件复核时看 [Python 接口](references/api.md)。

只有缺少原生接口、必须通过对话框或需要人工恢复时才考虑 Computer Use。先说明卡在哪一步，取得该次操作授权。保持 `PSASP_ALLOW_UI` 默认关闭，批量工况不走鼠标点击。若客户端不能直接展示图像，读取封存目录中的原图。不要为上传、同步或公开工程自动授予权限。

## 接手工程

1. 先确认软件、作业、基准容量、目标工况和交付图种。若用户说导出后清零，界面仍有数时立刻保存真实窗口和作业名。避免切换、清空、覆盖或重新计算。
2. 仅在独立工作区读工程副本。通过 MCP 调用 `psasp_doctor`，再用 `psasp_route` 判断软件和接口。没有 MCP 时在本目录运行 `python scripts/pf.py doctor --root "$HOME/PSASP-Work"` 以及 `python scripts/pf.py route Job --root "$HOME/PSASP-Work"`。下文命令都用相同的 `--root "$HOME/PSASP-Work"`，其他路径相对于该目录。禁止执行外来工程内的脚本。
3. `scan Job` 定位工程，`detect Job` 检查文件家族和安装证据。只用同一次作业的 Temp。多个软件或版本线索冲突时，请用户指出目标工程，不做自动跨软件转换。7.41 只是版本线索，不能当作 7.4.1 验收结果。详见[版本与单位](references/protocol.md)。
4. `snapshot Job/Temp` 留存 LF 卡片。`temp Job/Temp` 检查输入、状态、结果和文件时间，`diagnose Job/Temp` 检查失配、孤岛、零阻抗和异常全零。MCP 分别对应 `psasp_snapshot`、`psasp_temp` 和 `psasp_diagnose`。先读 issues 和 warnings，区分正常零值、无结果和结果错配。

## 按任务操作

- **导入和导出核对**。用原软件同一作业的非零相角母线和有损支路两端量校准。`calibrate Job/Temp --options reference.json` 只在唯一匹配时给出草案。核对其他母线和机组后再 `import Job/Temp --profile profile.json`。用 `audit runs/RUN --other report.xlsx --options mapping.json` 比较原表，必要时 `diff runs/A --other runs/B`。详见[原生卡片](references/native.md)和[导出核对](references/audit.md)。
- **重新计算**。核实本机软件授权、引擎路径、输入摘要和单位。得到用户同意后才运行 `native Job/Temp --profile profile.json --confirm`。只使用匹配的 PSASP 程序。核对退出码、新生成的 LF.CAL、结果卡、末次失配和输入指纹。没有本机程序就报告缺项，不换用别的引擎。
- **修正工况**。列明文件、行、字段、原值、依据和改后值。`patch` 只写新副本，`restore` 生成反向副本。负荷倍率和开断场景先 `prepare`，展示计划、摘要和影响范围，经确认后再 `batch`。确认每项计算的状态，未执行项单列。详见[工况与还原](references/native.md)。
- **取图与界面**。在 Windows 桌面核实进程和工程。`capture` 只读取当前窗口或画布。正式出图用 `collect` 或 `export` 等待软件原生另存，逐张核实作业、母线、电压、箭头和单位。只有界面例外才用 `menu` 和 `invoke`，或 `observe`、`psasp_figure` 和 `act`。每次写操作要有明确的 `fallback_reason` 和确认。区分截图、原生导出、计算结果。使用[窗口操作](references/desktop.md)和[菜单步骤](references/navigation.md)。
- **稳定分析**。`dynamics` 读取已有 ST、SST 输出，先核对事件、通道和单位。详见[动态结果](references/dynamics.md)。`database` 仅用于关闭后复制出的已知固定行表。
- **其他软件**。用户明确选择对应软件和输入后按[外部程序](references/bridges.md)调用 `bridge`。单独注明实际求解器和算例名。不得用其他程序的结果充当 PSASP 结果。

## 交付检查

先执行 `verify runs/RUN`。交付时写清软件版本依据、作业、输入摘要、运行方式、收敛与否、原生记录位置、导出差异和未确认项。截图只证明画面，点击回执只证明消息进入队列，文件清单只证明内容与封存时相符。任何一项都不能单独证明计算正确。保留原始文件，不把客户资料、数据库、日志和软件授权上传到公开仓库。
