## PSASP Powerflow v2.8.10

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.10/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.10/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.10/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.10/docs/compatibility.md)

### 修复

- **跨进程令牌 fail-closed 与私有目录校验（`desktop.py`）**：`_load_consumed()` 仅在状态文件缺失时视为空集，文件损坏/超限/类型异常或为链接时直接拒绝写动作；`_token_state_dir()` 在 POSIX 校验目录属主与 `0700` 权限防预创建攻击；`_token_state_lock()` 与 `_save_consumed()` 提前经 `_physical()` 校验常规实体文件。
- **渲染环境净化、空白图防漏检与子进程隔离（`deliver.py`、`bridges.py`、`organize_scripts.py`）**：`render_svg_to_png()` 净化浏览器子进程环境变量并关闭标准输入；`render_svg_to_png()` 与 `render_emf_to_png()` 将全白空白图检查提前至 `trim_margin_px > 0` 之前；`bridges.py` 对 OpenDSS COM DLL 补全 `//` 前缀拦截、`_physical()` 校验与 `pywin32` 版本复核；`organize_scripts.run_script()` 强校字符串参数并补齐 `-E -s -B -X utf8` 隔离。
- **保护整定、报告一致性与隐私扫描精准化（`protection/advanced.py`、`reporting/setting_sheet.py`、`reporting/calculation_book.py`、`reporting/word.py`、`workspace_mgr.py`）**：`bus_differential()` 对三绕组变按 `[own_w, other_w]` 绕组对过滤单侧停运方式；母差最小动作电流为零时不再向定值单、计算表与计算书输出 `0 A` 定值与零值公式；`word._column_pcts()` 拒绝非有限或布尔 `explicit` 权重并确保极宽表缩放后总宽恒等于 `5000`；`workspace_mgr._privacy_views()` 排除 `psasp70-` 二进制 `.slg` 魔数并对 PDF 定向提取解码 `\xfe\xff` UTF-16BE 字符串片段。
- 新增 `tests/test_v2810_hardening_fixes.py` 10 项回归测试；版本号与安装器 SHA-256 同步至 2.8.10。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.10.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
