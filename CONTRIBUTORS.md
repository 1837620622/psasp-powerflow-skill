# 作者、参考项目与贡献说明

作者与维护者 [传康Kk](https://github.com/1837620622)。下表记录本版实际查阅的公开实现、说明或样本。列入参考不代表上游参与开发、授权背书，或已经迁移其全部能力。

## PSASP 文件和作业

| 项目 | 查阅内容与本版取舍 |
| --- | --- |
| [liu2bao/PyPSASP](https://github.com/liu2bao/PyPSASP) | LF.L、LF.LP、LF.CAL、ST 和 SST 文件名、字段及计算程序线索。按本机实际文件验证 |
| [linkparkss/PSASP](https://github.com/linkparkss/PSASP) | 收敛排错、Temp 和库数据对应、结果有效期。采用副本和输入摘要，未开放在线数据库写回 |
| [CodexNewty/psasp-course-toolkit](https://github.com/CodexNewty/psasp-course-toolkit) | 固定行表的字段资料用于离线 schema，保留 [MIT 声明](THIRD_PARTY_NOTICES.md) |
| [xxh0523/Py_PSOPS](https://github.com/xxh0523/Py_PSOPS) 与 [wdk23/Parser_TS_to_EMT](https://github.com/wdk23/Parser_TS_to_EMT) | DAT 头和 PSOPS 工程配置差异。PSOPS 不作为 PSASP 的计算程序 |
| [CloudPSS/docs](https://github.com/CloudPSS/docs) | 参考 PSASP 导入与转换的适用条件，没有接入云端工程服务 |
| [PSASP IEEE 14 说明](https://github.com/QQ767172261/-PSASP-IEEE-14---PSASP-) | 核对常见作业与分析模块名称，未取用项目算例或图片 |

## 操作方式与接口

| 项目 | 参考内容 |
| --- | --- |
| [szmfan/power-system-simulation-skills](https://github.com/szmfan/power-system-simulation-skills) | 分任务说明与校验流程。不移植其中的 Python 求解器 |
| [Power-Agent/PowerMCP](https://github.com/Power-Agent/PowerMCP) | 多软件入口、软件环境隔离及工具分组 |
| [CursorTouch/Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | 读取窗口状态后操作。这里按已绑定应用限制取图和写入 |
| [jpsalamanca-co/opendss-mcp](https://github.com/jpsalamanca-co/opendss-mcp) 与 [divyesh-khandhedia/opendss-mcp](https://github.com/divyesh-khandhedia/opendss-mcp) | OpenDSS 工具分类。本项目调用 EPRI COM，输入限制为结构化三相快照 |
| [Kartha-AI/feederline-mcp](https://github.com/Kartha-AI/feederline-mcp) | 配网对象与分析边界，未引入 CIM 数据库或托管容量计算 |
| [Roger-GO/TENSA](https://github.com/Roger-GO/TENSA) 与 [VoltPilot](https://github.com/zcsnrgkh8c-ux/VoltPilot) | 对照电网分析结果呈现和工具入口，单独标记计算来源 |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | stdio、工具注解、资源、提示词和真实客户端会话测试 |

## 直接调用的软件

[MATPOWER](https://github.com/MATPOWER/matpower) 的 runpf、[OpenDSS](https://opendss.epri.com/) 的 COM 服务、[PyPowSyBl](https://github.com/powsybl/pypowsybl) 的 [OpenLoadFlow](https://github.com/powsybl/powsybl-open-loadflow) 和 [单线图接口](https://github.com/powsybl/powsybl-diagram) 分别负责各自的计算或出图。发行包不捆绑这些软件。

本项目自行实现作业输入绑定、16 种单位与符号组合交叉核对、原始画面与导出文件分开留存、修改前值校验与反向副本、批量工况复核和跨端点方向比较。提交问题时请附软件版本、命令、错误码和脱敏后的最少字段，勿附真实工程、许可文件或客户截图。

## 1.1.0 接口与维护

本次参考 [Python 标准编码表](https://docs.python.org/3/library/codecs.html)、[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)、[PyPowSyBl 潮流校验](https://powsybl.readthedocs.io/projects/pypowsybl/en/stable/reference/api/pypowsybl.loadflow.run_validation.html) 和各客户端公开配置说明。[客户端安装](docs/clients.md)与[其他客户端](docs/other-clients.md)列出逐项来源和实测范围。传康Kk 维护实机排错、原生文件收取、端点映射及发布流程。参考项目不对本工具的适配和计算结果背书。
