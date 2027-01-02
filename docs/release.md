## PSASP Powerflow v2.8.11

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.11/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.11/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.11/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.11/docs/compatibility.md)

### 修复

- **PDF 隐私扫描补全（`workspace_mgr.py`）**：`_pdf_utf16be_text()` 升级为 `_pdf_text_strings()`，定向提取 PDF literal `(...)` 与 hex `<...>` 字符串并完整反转义：命名转义 `\n \r \t \b \f \( \) \\`、行继续符、1–3 位八进制 `\ddd`、其余 `\x` 取字符本身；hex 串忽略空白、奇数位补 0；解码后以 FE FF 开头按 UTF-16BE 转 UTF-8。单串上限 2048 字节、hex 串上限 4096 字符、总量上限 4 MB。不解压 FlateDecode 等压缩流，压缩流内文本不在扫描范围。
- **本机路径隐私正则（`workspace_mgr.py`）**：Windows 用户名后允许串尾、空白、引号、尖括号或竖线收尾（`C:\Users\CK`、`"C:\Users\CK"` 均拦截），并补 `\\server\Users\<user>` UNC 管理共享形式；`C:\Users`、`C:\Users\` 等没有用户名的文本不误报。
- **令牌状态文件报错附路径（`desktop.py`）**：`_load_consumed()` 四种损坏或类型异常的 `Problem` 文案与 `_save_consumed()` 非常规文件报错均带上状态文件完整路径，便于定位。
- **子进程环境净化（`scratch.py`）**：`_sanitize_env()` 的 `_DANGEROUS_PYTHON_ENV` 更名为 `_DANGEROUS_ENV`，新增 `LD_PRELOAD`、`LD_LIBRARY_PATH`、`LD_AUDIT`、`DYLD_INSERT_LIBRARIES`、`DYLD_LIBRARY_PATH`、`DYLD_FRAMEWORK_PATH`，`PATH`、`SYSTEMROOT`、`TEMP` 等运行必需项保留。
- 新增 `tests/test_v2811_hardening_fixes.py` 16 项回归测试；版本号与安装器 SHA-256 同步至 2.8.11。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.11.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
