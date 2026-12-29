## PSASP Powerflow v2.8.4

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.4/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.4/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.4/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.4/docs/compatibility.md)

### 核心升级

- **短路批量位置百分比（`short_circuit/batch.py`）**：`positions` 与 `lines` 的列表值统一按 0～100 百分数解析，修复 `0 < p <= 1` 的取值被误作标幺分数、1% 位置被静默丢弃的问题；`parse_location` 字典形式 `position` 的 0～1 分数语义保持不变。
- **发电机接地与零序电抗配对（`modeling/network.py`、`modeling/equipment.py`）**：建模校验 `grounded` 与 `x0` 须同时给出或同时省略，不一致时直接报错，不再静默忽略；`equipment.generator()` 改用显式 `is not None` 判断 `x0`。
- **Word 报告 XML 清洗补齐（`reporting/word.py`）**：表注、图题与 `docProps/core.xml` 的 `<dc:title>` 改用 `_xml_text()`，控制字符不再导致 `.docx` 损坏。
- **`diff` 退出码契约对齐（`audit.py`、`crosscheck.py`、`references/audit.md`、`references/api.md`）**：两份结果 `diff` 与跨引擎对照返回 `ok`（`changed == 0` 为 true），差异超出容差时 CLI 返回退出码 2。
- **文档对齐**：`references/protection.md` 明确 `positions`/`lines` 百分数与字典形式 `position` 分数语义，以及 `generators` 的 `grounded`/`x0` 配对要求。
- 新增 `tests/test_v284_audit_fixes.py` 回归测试。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.4.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
