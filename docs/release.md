## PSASP Powerflow v2.8.9

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.9/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.9/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.9/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.9/docs/compatibility.md)

### 修复

- **HTML 渲染壳字体栈补 Linux CJK 回退**：`deliver.py` 的 `_FONT_STACK` 保持宋体 + Times New Roman 优先，在 `Noto Serif CJK SC` 后依次补 `Noto Serif CJK TC`、`Noto Sans CJK SC`、`Noto Sans CJK KR`、`WenQuanYi Zen Hei`，最后以 `serif` 兜底（serif 在前、sans 兜底）；只影响无头渲染时的只读 HTML 壳，原生 SVG 字节与默认行为不变。README 两处字体栈说明同步补出回退字体。
- 新增 `tests/test_v289_fixes.py` 2 项静态断言（字体栈顺序与 CSS 注入完整字体栈）；版本号与安装器 SHA-256 同步到 2.8.9。
- 未验证：本机无无头 Edge/Chrome/Chromium，改动后的实际渲染效果未实跑。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.9.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
