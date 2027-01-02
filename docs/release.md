## PSASP Powerflow v2.8.12

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.12/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.12/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.12/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.12/docs/compatibility.md)

### 修复

- **畸形 PDF 隐私扫描重同步（`workspace_mgr.py`）**：`_pdf_text_strings()` 拆出 `_pdf_hex_string()`、`_pdf_literal_string()` 与 `_pdf_recover_span()`。hex 串只接受十六进制数字与 PDF 空白，遇到其他字节或到 64 KB 窗口上限仍未闭合时按游离 `<` 处理并从其后重同步；literal 串到窗口上限仍未闭合时，在吞掉的窗口内补扫成对的 literal 与 hex 串（嵌套未闭合最多下钻 8 层）后再继续。合法串前出现单个未闭合的 `<` 或 `(` 时，后续 `(...)`、`<FEFF…>` 等可提取字符串不再被丢掉；扫描仍为线性、无回溯，单串上限 2048 字节、hex 串上限 4096 字符、总量上限 4 MB、不解压 FlateDecode 压缩流的边界不变。
- **状态文件链接报错附路径（`desktop.py`）**：新增 `_state_physical()`，`_load_consumed()`、`_save_consumed()`、`_token_state_lock()` 与 `_token_state_dir()` 被 `common._physical()` 以符号链接、Windows 重解析点或硬链接拦截时，`Problem` 文案带上完整状态文件、锁文件或目录路径并保留拒绝原因，fail-closed 语义不变；`_token_state_lock()` 的“链接或非常规文件”报错也补上锁文件路径。
- **文档笔误（`CHANGELOG.md`）**：2.8.11 条目“本机路径隐私正则”说明中多出的一个“片”字已删除，改为“Windows 用户名后由 `[\\/]` 改为分隔符或串尾/空白/引号/尖括号/竖线收尾”。
- 新增 `tests/test_v2812_p3_fixes.py` 7 项回归测试；版本号与安装器 SHA-256 同步至 2.8.12。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.12.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
