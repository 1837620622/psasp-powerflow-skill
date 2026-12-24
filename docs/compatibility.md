# 软件和版本边界

| 本机软件或数据 | 当前可用接口 | 需要现场确认 |
| --- | --- | --- |
| PSASP 7.4.1 | 注册表与进程探测、版本资源、LF 卡片、候选引擎、窗口取图和原图收取 | 具体补丁、授权模块、单位、参数、运行目录和原生结果 |
| PSASP 7.x、6.x | 工程、DAT 文件头和版本家族提示，按实测布局选择 LF 接口 | 没有通过对应安装的全版本验收。7.41 不推定为 7.4.1 |
| ST、SST、候选 MYD | 只读已识别的输出与离线固定行表 | 不执行动态求解或写入服务中的数据库 |
| MATPOWER 8.1 | Octave 或 MATLAB 调用 runpf，读取静态 v2 矩阵 | 本次未实算，需本机验证 Octave 或 MATLAB |
| PowSyBl | OpenLoadFlow 交流或直流，XIIDM、内置 IEEE 14、批量单线图、网络区域图、潮流与限值核对 | 本次仅测接口与合成数据，真实交流、直流、SVG、XIIDM 需另行核验 |
| OpenDSS | 已注册的 EPRI Windows COM 三相快照、窗口只读 | 需要官方软件和 pywin32，现场核验 |
| PowerFactory、PSS/E、PowerWorld | 经进程校验的真实 Windows 窗口读取与截图 | 没有集成这些软件的求解接口 |

Windows 负责 PSASP 桌面和本机候选引擎。Ubuntu 用于文件处理、MCP 和打包。独立外部引擎的实算需在配好相应软件的环境另行执行。macOS 未列入本版持续集成。Linux 通过文件检查不代表拥有 PSASP 的 Linux 图形程序。

标准菜单和原生按钮按简体、繁体、英文现场文本匹配。自绘菜单或匹配不唯一时查看控件树并手动核对。LF 文本检查 ASCII、UTF-8、GBK/CP936、GB18030、UTF-16 与换行，不能根据系统语言判断相角、功率或正方向。

[公开产品目录](https://www.psasp.cn/pinfo_726.html)可用于识别产品。公开信息不足以确认每个补丁的私有文件协议。实际字段和校准步骤见[版本与协议](../skills/psasp-powerflow/references/protocol.md)。

## 路径和桌面

建议在 Windows 使用本地盘的完整路径，在 Linux 使用本机绝对目录。解释器、服务和工作区可在不同目录。工具的 `folder`、`path` 和 `profile` 采用工作区相对路径，统一推荐 `Job/Temp`。不接受盘符相对路径、跨目录跳转、UNC 共享或工作区内部链接。先将云端、共享盘或其他系统的作业同步到独立的本地副本。Linux 保存文件名大小写。

Windows 的图形程序、引擎和 Python 可能使用不同代码页。工具会记录路径是否过长或可能无法通过本机 ANSI 编码往返。若旧程序仅在某些目录打不开文件，可用短英文工作目录对照，不要直接重命名客户的工程内容。详见[安装与升级](clients.md)和[现场检查](../skills/psasp-powerflow/references/field.md)。
