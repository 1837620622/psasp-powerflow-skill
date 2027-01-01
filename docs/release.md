## PSASP Powerflow v2.8.8

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.8/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.8/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.8/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.8/docs/compatibility.md)

### 修复

- **Word 报告列宽**：`reporting/word.py` 的 `_column_pcts()` 为每一列按表头文字长度、表字号（6 列及以下 10.5 pt，7 列及以上 9 pt）和单元格边距计算最小列宽，首列另按最长工况名留宽（上限 30% 版心），宽表按比例压缩下限；表 1 的「母线数」「支路数」和首列工况名不再折行，列宽仍合计版心宽度 8730 twips。
- **基准容量文案**：`reporting/powerflow_report.py` 在 `base_mva` 缺失时输出「基准容量为按原工程设定。」，不再多一个空格；有基准容量时仍为「基准容量为 100 MVA。」。
- **PNG 转存上限写明**：README、`SKILL.md`、`references/api.md` 与 `deliver.py` 文档字符串写明 SVG 无头光栅化与 GDI+ EMF 转存单张上限 3200 万像素（`max_pixels = 32_000_000`），超限按比例缩小画布并降低有效 DPI，返回值 `dpi`、`width`、`height` 与 PNG `pHYs` 为实际生效值。默认行为不变。
- **安装文档编码**：`docs/install.md` 去掉 UTF-8 BOM；`tools/bootstrap.ps1` 的 BOM 保留（Windows PowerShell 5.1 读取中文所需）。
- 新增 `tests/test_v288_fixes.py` 5 项回归测试；版本号与安装器 SHA-256 同步到 2.8.8。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.8.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
