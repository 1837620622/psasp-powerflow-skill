## PSASP Powerflow v2.6.0

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.6.0/docs/install.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.6.0/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.6.0/docs/compatibility.md)

### 核心升级

- **彻底移除全部 AI / Python 自绘示意图**：删除 `diagrams.py` 及全部自绘 SVG 逻辑，新增静态防回退测试；所有图纸 100% 由真实软件（PSASP 7.x、curve.exe、PSASPGEO.exe 或用户点名的 PowSyBl）原生导出，科研论文首选 `EMF` 矢量图。
- **深度适配本地 PSASP 7.4.1 / 7.x**：自动发现 13 个官方模块与管理员权限要求；新增纯 `ctypes` Windows MSAA `IAccessible` 枚举 Qt4 菜单（实测在 `curve.exe` 枚举出 57 条菜单并精准定位 `保存EMF`）；新增 GDI+ `EMF -> 150/300/600 DPI` 高清无损 PNG 渲染（对称裁边、非白像素守恒、精确 DPI 元数据）。
- **原生 `.slg` 单线图解析与智能美学排版**：支持 `psasp70-1.0.6` 全字节无损往返、美观度体检评分（0–100）、正交拉直、无冲突标注避让与安全字号提升，严格断言拓扑 100% 守恒。
- **学术三线表与潮流报告**：Word 文档全面升级为国标学术三线表（顶底 1.5pt、表头下 0.75pt、零竖线、跨页重复表头、自动表题/图题与页脚页码），支持嵌入真图 PNG；美化 Excel 样式；新增功率平衡误差、GB/T 12325 电压合格率核算与双工况分析报告。
- **零 Python 泄露交付与一键清理**：新建 `workspace_mgr.py`，统一过程脚本至 `_psasp_tmp/`，提供拦截 `.py`/缓存/日志/隐私路径并自动解压复验的 `package_delivery`，以及安全回收残余缓存的 `cleanup`。
- **MCP 协议升级**：CLI 扩展至 43 条命令，MCP 新增 `deliver` 工具组及 5 个新工具（非 UI 共 42 项），全部通过真实 stdio 端到端测试；`install.py` 兼容带 `-B` 的启动参数。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 可下载 `psasp-powerflow-skill-v2.6.0.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
