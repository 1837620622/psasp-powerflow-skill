## PSASP Powerflow 1.1.0

请下载资产中的 `psasp-powerflow-skill-v1.1.0.zip`，核对 `SHA256SUMS.txt` 后完整解压。

Windows 双击 `01-install.cmd`，再把已授权 PSASP 作业的 Temp 副本拖到 `02-test.cmd`。核对版本、程序和作业，输入 Y 后切回已打开的目标图窗。需要电气接线图、地理接线图或潮流分布图时，运行 `03-collect.cmd` 并在原软件按提示另存。出现问题先看 `检查结果.txt`，分享前核查 `support.zip` 的内容。

Linux 运行 `sh 01-install.sh`。需要独立使用 PowSyBl 时，在运行安装器前设置 `PSASP_WITH_POWSYBL=1`。本版新增原生交流校验、多站合图、批量导图和 PSASP 对照接口，支持 31 条 CLI 命令与 32 个 MCP 工具。详见[版本记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v1.1.0/CHANGELOG.md)和[客户端配置](https://github.com/1837620622/psasp-powerflow-skill/blob/v1.1.0/docs/clients.md)。

Windows 和 Ubuntu 验证安装、路径、MCP、PowSyBl 交流求解与导图。Ubuntu 另测 MATPOWER 8.1 和 Octave、直流潮流及带限值的 XIIDM。PSASP 7.4.1 的授权、引擎、同版卡片和实际图窗请按[实机步骤](https://github.com/1837620622/psasp-powerflow-skill/blob/v1.1.0/docs/verification.md)核验。未附带厂商程序、客户作业或授权。

作者传康Kk。非开源，仅供参考。个人学习或使用须事先取得作者书面授权。禁止商业用途和未经许可的自动抓取。详见包内 LICENSE。
