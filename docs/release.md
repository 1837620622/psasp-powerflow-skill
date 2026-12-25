## PSASP Powerflow v2.8.2

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.2/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.2/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.2/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.2/docs/compatibility.md)

### 核心升级

- **物理精度与无头出图深水修复**：修复 `xiidm.py` 三绕组变压器绕组阻抗统一折算至星点额定基准 `rated_u0 = max(u_kv)`，精确兼容 `i < 0`/`j < 0` 双方向与非 1.0 分接头，经 `pypowsybl` OpenLoadFlow 与显式星点网络对账误差 `≤ 1e-6`；补全 `LF.L5` 真实无功/有功上下限与跨压 `LF.L2` 晋升；修复 `powsybl.py` 斜向图例防压圆与 `NaN` 防护、`deliver.py` 符号链接无头浏览器放行与固定画布渲染、`slg.py` 多段折线共享拐点同步与竖直母线支持。
- **意图路由、MCP Schema 与多专业全链路闭环**：对齐 `intent.py`/`mcp_server.py`/`service.py` 全链路参数（`cleanup` 默认安全预览、`xiidm` 协同、`slg`、只读防误触、`allow_dc` 全链路透传）；打通交直流 `dc_lines.csv` / Excel `DC-Lines` / 报告直流独立表；修复 `audit.py` MyISAM 删除位与 `\x00` 截断、`dynamics.py` 故障瞬间同时间戳与 `nominal_hz`、`sequence.py` 多重互感全量拆分与 `native_sc.py` 误杀免疫。
- **科研排版精修与零泄露门禁加固**：Word 宽表列宽迭代归一化恒为 `5000`、独立绘图 ID、表头/表注防拆页；Excel 清洗非法表名并去重、修复 `δu(pu)`/`δu(%)`/`相对偏差` 数字格式与 `-0.0`；补偿模式网损上升动态切换“增加”并支持原生 `.bmp` 嵌入；LaTeX 补全科学符号转义与宽表 `\small`；整定计算书补全表题/动态节号并修复重合闸逗号与负虚部；`workspace_mgr.py` 新增 `.docx`/`.xlsx`/`.svg` 内部隐私路径扫描、递归清理子目录 `__pycache__`、放行官方 `SC.TMP`；`auto_install.py` 支持从初次崩溃回执恢复重装。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.2.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
