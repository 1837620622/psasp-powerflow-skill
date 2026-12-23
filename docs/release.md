## PSASP Powerflow 1.0.0

适用于 Codex、Claude Code 和本地 stdio MCP。请下载下方 `psasp-powerflow-skill-v1.0.0.zip`，核对 `SHA256SUMS.txt` 后解压，从 README 开始安装。

- 先保留作业和当前图窗，再诊断导出清零、失配、旧结果、单位和支路方向。支持独立输入副本、原生潮流调用、批量工况和逐项差异。
- 6.x、7.x 按文件与程序版本识别，优先对照 7.4.1。Windows 支持 PSASP 窗口读取与受控操作，Ubuntu 测试文件流程、MCP 和外部程序。
- 新版移除旧版自编求解和绘图。缺少原生程序时停止计算。重新使用旧工程前请保留原始文件，按本版说明校准。

### 已验证范围

发布流水线在 Windows 和 Ubuntu 测试接口，使用 MATPOWER 8.1 与 GNU Octave 实算 case9，使用 PowSyBl OpenLoadFlow 实算 IEEE 14 并核对原生单线图中的 12 个功率读数与方向。对发行包重复构建、核对摘要，并在解压目录运行自检。

PSASP 桌面、授权模块、原生执行文件及 OpenDSS COM 需在本机验收。[验收步骤](https://github.com/1837620622/psasp-powerflow-skill/blob/v1.0.0/docs/verification.md) · [更新记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v1.0.0/CHANGELOG.md)

传康Kk。非开源，仅供参考。个人学习或使用须事先取得作者书面授权。禁止商业用途和未经许可的自动抓取。详见包内 LICENSE。
