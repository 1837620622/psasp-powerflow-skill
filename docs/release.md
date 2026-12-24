## PSASP Powerflow v2.5.0

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.5.0/docs/install.md) · [变更记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.5.0/CHANGELOG.md) · [建模、短路与整定](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.5.0/skills/psasp-powerflow/references/protection.md) · [Windows 现场验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.5.0/docs/verification.md)

### 保护整定

- 按共同投运的出线和变压器绕组确定电流、距离Ⅱ段约束。补查第三侧电源馈入时的对侧故障阻抗，分开记录计算依据与未完成的时间配合。线路末端不再假设存在下级Ⅰ段。电流Ⅲ段至少比本线Ⅱ段慢一个级差。
- 校验表增加“定值约束”页，检查各段一次值顺序、时限顺序、负荷角方向的动作范围和零序末段上限。失败项会阻止整体通过，并写入定值单。原有两套正例与两套反例未改参数。
- 可靠及配合系数、时间级差和零序电流上限按系数表限定，自定义灵敏度分段不得降低原判据。变压器对侧故障的距离Ⅱ段系数改为 `krel_z2_transformer`，默认值 0.7。旧配置超出支持范围时会明确报错。

### 按需运行

- 普通任务优先调用 CLI，任务原话用 `route --request -` 从标准输入读取，保护流程与清理规则分开查阅。安装器生成默认停用的 Codex 模板，补充 Claude Code 子代理配置。
- 安装和升级列出用户级 MCP 注册。先用 `python install.py unregister --client all` 预览，仅在本人同意后指定单个客户端移除。升级不会自动改写同名注册。
- MCP 的同步工具在工作线程中串行执行，长任务期间仍响应 ping。PowSyBl 改用按次退出的子进程，默认限时 120 秒，启动时复核输入、运行目录及单次授权。
- 终端确认用于防误操作。新增客户端拒绝规则和可选本地钩子，说明伪终端、同账户程序与普通 Windows 确认框的限制。

本轮只使用合成数据。真实 PSASP 7.4.1、外部求解器和实际定值工作尚未验收。

[四套算例与复算](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.5.0/docs/paired-studies.md)

### 使用前核对

- 导入表请填写 `units.current`。标幺电流还须给出 `units.base_mva` 和 `kv_base` 列。已有公式的表请在副本中转为数值。
- 旧版运行目录留作归档。需要跨命令引用结果时，请在同一版本重新生成相关记录。
- `python selfcheck.py --root "$HOME/PSASP-Work" --protection` 使用四份合成电网检查交付流程。自检成功只说明流程与文件检查通过，请单独查看各项校验结论。

### 升级

- 已安装的用户运行 `04-update.cmd` 或 `sh 04-update.sh`。CC Switch 用户先更新仓库里的技能，再同步本机运行环境。
- 已获授权用户也可下载 `psasp-powerflow-skill-v2.5.0.zip`，核对 `SHA256SUMS.txt` 后解压。手动安装时可选 `PSASP_REGISTER_MCP=1`。默认按需运行。

自动检查覆盖合成数据、安装、自检、CLI、MCP、整定公式与交付文件一致性。未启动厂商软件。PSASP 7.4.1 的真实潮流、短路计算、窗口截图和图纸仍需现场验收。
