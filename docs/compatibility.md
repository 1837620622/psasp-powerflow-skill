# PSASP 7.4.1 兼容范围与验收

目标版本是 PSASP 7.4.1。本项目独立开发，未取得厂商认证。公开产品说明可用来核对功能分类，不能用来证明具体版本的卡片顺序、程序命令行、窗口句柄或许可机制。未获得可验证的 7.4.1 全套官方 SDK、原生二进制和对应厂商验收算例。请让本机版本帮助与同作业实测结果优先于本文的候选配置。

## 按公开产品模块核对

| 产品能力 | 本项目能完成的工作 | 仍需厂商环境或其他实现 |
| --- | --- | --- |
| 图模一体化 | 输入检查、独立重绘、经纬度投影、Windows 控件树与截图 | 原生图形编辑器、无损读写完整工程或厂商图元 |
| LF 潮流 | 独立平衡交流求解。候选 LF 卡片转换、结果导入和引擎调用 | 全版本协议、交直流混联、复杂联动控制 |
| NL 网损 | 支路两端功率、分支损耗、全网平衡与并联有功 | 厂商完整分区、分层和网损分摊模型 |
| SA 静态安全 | 单重和指定多重支路开断、分岛、越限、倍率工况 | 全网自动校正、保护动作序列 |
| OPF 与无功优化 | 有限候选交流经济调度、分接头与无功调节枚举 | 连续非线性全网最优潮流与安全约束最优潮流 |
| VST 电压稳定 | P–V 负荷扫描、越限区间细分与无功扰动 | 连续潮流跟踪、鼻点与严格稳定裕度 |
| SC 短路 | 故障前潮流和正序网络上的对称三相故障 | 完整序网、不对称故障和标准化开断校验 |
| ST 暂态稳定 | 单机无穷大经典模型、切除时刻对齐及 RK4 轨迹 | 多机非线性时域、励磁、调速与保护 |
| SST 小扰动 | 单机线性化、模态特征值、频率与阻尼 | 全网状态矩阵、参与因子和机间振荡 |
| HMA 谐波 | 给定阶次的阻抗扫描、复电流注入和有限阶 THDv | 完整频率相关设备模型、相序耦合与实测合规评估 |
| UD/UPI 自定义与接口 | 公开的本地 stdio MCP、Python 和命令行入口 | 厂商 UPI ABI、用户模型编译和 DLL 加载 |
| 风电、光伏、储能 | 给定静态 P/Q 注入和工况对比 | 设备级控制器、动态穿越与储能跨时段约束 |
| 大系统 | 独立解算支持 2 至 500 个等值节点，建议先用小网 | 厂商大型电网容量与性能保证 |

## 首次上机验收

请在本机的合法授权环境做一次留痕对照。使用厂商自带的已知小算例或获得允许的脱敏副本。不要把实际电网数据、授权信息、界面截图或真实 Temp 公开到 Issues。

1. 记录操作系统、PSASP 关于页版本、界面和引擎的文件版本、可用模块与应用路径。运行 `doctor`。只有 `target-file-version` 表示文件版本前三项吻合。`7.41-hint-only` 仍需核实。
2. 在界面里计算一次，保存作业名、时间、容量基准、收敛标志和最大失配、平衡机出力、PV 无功、至少两条母线电压、一条有损线路及一条反向支路两端的 P/Q。复制完整的本次 Temp 及导出表，保留原始时间戳。
3. 按 [原生适配](../skills/psasp-powerflow/references/native.md) 指定功率、相角、电压、J 端符号和基准。核对 `LF.CAL` 与收敛日志，若字段不匹配即停止。`temp`、`import`、`audit` 通过后核对上一步的全部观测量。误差阈值以本机输出精度和工程要求为准。
4. 若输入可以完整表示，再按 [输入转换](../skills/psasp-powerflow/references/cards.md) 复算。核实端点、调压方式、额定值、并联补偿和三绕组星点，保存 `diff` 结果。排查差异前不要用独立值替换原始值。
5. 单独测试原生引擎。`native` 应在新目录生成新鲜结果，退出码、指纹、时间与收敛检查均需通过。再次导入并比对。重读原始目录，确认未被覆盖。引擎无法脱离 UI 时保留失败证据，改走界面计算和导入。
6. 在交互式会话进行控件枚举、原始截图、单个已授权操作、再截图和实际结果回读。记录 DPI、分辨率和遮挡情况。黑屏、内容错误或新对话框均应中断。截图只证明界面状态。
7. 复制一份导出表，将一列对应的非零数值改成零，应产生告警。另复制一份旧结果、编辑已封存副本并验证。失败样本与正确样本分开放。

[本次离线验证记录](verification.md) 只覆盖已列明的运行条件。欢迎通过 Issues 提交去标识的最小复现和版本号，不要附带工程包。

## 检索和对照依据

- [PSASP 产品模块目录](https://www.psasp.cn/pinfo_726.html) 与 [实验室产品介绍](https://www.psasp.cn/labinfo_54.html) 来自北京中电梧桐，供核对产品模块名称，未将其当成中国电科院 7.4.1 接口规范。
- [PyPSASP](https://github.com/liu2bao/PyPSASP)、[PSASP 潮流收敛辅助项目](https://github.com/linkparkss/PSASP) 供核对本机接口路径与卡片差异。[psasp-course-toolkit](https://github.com/CodexNewty/psasp-course-toolkit) 的 7.41 固定记录字段用于整理候选表，详见 [第三方声明](../THIRD_PARTY_NOTICES.md)。
- [MATPOWER Newton 潮流](https://matpower.org/docs/ref/matpower7.1/lib/newtonpf.html)、[MATPOWER case9](https://github.com/MATPOWER/matpower/blob/master/data/case9.m)、[power-system-simulation-skills](https://github.com/szmfan/power-system-simulation-skills) 用于方法和数值校核。另对照 [PowerMCP](https://github.com/Power-Agent/PowerMCP) 和 [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) 的工具定位。本项目不要求安装这些服务。
- [Agent Skills 格式](https://agentskills.io/specification)、[MCP Tools 规范](https://modelcontextprotocol.io/specification/latest/server/tools)、[Python SDK](https://github.com/modelcontextprotocol/python-sdk)、[Codex 技能](https://developers.openai.com/codex/skills)、[Codex MCP](https://developers.openai.com/codex/mcp)、[Claude Code 技能](https://code.claude.com/docs/en/skills) 与 [Claude Code MCP](https://code.claude.com/docs/en/mcp) 用于客户端安装和协议核对。

只参考可核实的公开材料。未复制未获授权的仓库实现、厂商源代码、图标、手册或客户数据。
