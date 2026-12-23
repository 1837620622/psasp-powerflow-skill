# 软件和版本边界

| 本机软件或数据 | 当前可用接口 | 需要现场确认 |
| --- | --- | --- |
| PSASP 7.4.1 | Windows 版本资源、LF 交流卡片、候选 EXE、Win32 图窗和菜单 | 具体补丁、授权模块、单位、参数、运行目录和原生结果 |
| PSASP 7.x、6.x | 工程、DAT 文件头和版本家族提示，按实测布局选择 LF 接口 | 没有通过对应安装的全版本验收。7.41 不推定为 7.4.1 |
| ST、SST、候选 MYD | 只读已识别的输出与离线固定行表 | 不执行动态求解或写入服务中的数据库 |
| MATPOWER 8.1 | Octave 或 MATLAB 调用 runpf，读取静态 v2 矩阵 | CI 使用 Octave，MATLAB 需现场验证 |
| PowSyBl | OpenLoadFlow 交流或直流，XIIDM、内置 IEEE 14、原生局部单线图 | CI 覆盖内置网络的交流计算和出图 |
| OpenDSS | 已注册的 EPRI Windows COM 三相快照、窗口只读 | 需要官方软件和 pywin32，现场核验 |
| PowerFactory、PSS/E、PowerWorld | 经进程校验的真实 Windows 窗口读取与截图 | 没有集成这些软件的求解接口 |

Windows 负责 PSASP 桌面和本机候选引擎。Ubuntu 负责文件处理、MCP、独立外部软件测试及打包。macOS 未列入本版持续集成。Linux 通过文件检查不代表拥有 PSASP 的 Linux 图形程序。

标准菜单和原生按钮按简体、繁体、英文现场文本匹配。自绘菜单或匹配不唯一时查看控件树并手动核对。LF 文本尝试 UTF-8 与 GB18030，不能根据系统语言判断相角、功率或正方向。

[厂商产品资料入口](https://www.psasp.cn/pinfo_726.html)可用于识别产品。公开信息不足以确认每个补丁的私有文件协议。实际字段和校准步骤见[版本与协议](../skills/psasp-powerflow/references/protocol.md)。
