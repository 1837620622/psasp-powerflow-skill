## PSASP Powerflow v2.8.3

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.3/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.3/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.3/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.3/docs/compatibility.md)

### 核心升级

- **计算、安全与边界健壮性收尾修复**：修复 `flowpair.py` 空迭代明细 `IndexError`、`short_circuit/fault.py` 零阻抗/串联谐振除零防护、`short_circuit/parser.py` 实体文件校验及 `modeling/equipment.py` 电源显式 `x0=0.0` 假值误判；
- **保护整定、动作仿真与复核崩溃根除**：修复 `coordination.py` 部分选择拉入停运对侧保护、`overcurrent.py`/`distance.py`/`zero_sequence.py`/`transformer.py` 下级全跳过段空序列与越界崩溃及零分母防护、`advanced.py` 纵差中点不带电降级与标签修正及自适应弱馈误报 100% 范围、`simulation.py` 跳过段与 `r is None`、`verification/operating.py` 跳过距离Ⅰ段防护；
- **JSON、CSV、临时目录与 COM 资源加固**：`mcp_once.py` 与 `service.py` 严格拒绝 `NaN`/`Infinity`；`common.py` 修复 CSV 注入前导控制符/`|` 绕过并加强 `text_file` 实体文件校验；`dynamics.py` 表头经过 `cell()`；`scratch.py` 兼容 Python 3.11/3.12+ 清理只读临时文件；`organize_scripts.py` 放行含数字用途名并增加超时上限与 8 MB stdin 上限；`desktop.py` 修正 MSAA `VariantClear` 释放范围避免深度剪枝泄漏。
- **物理精度与高危漏洞加审修复**：`native_sc.py` 同行豁免不再吞没致命错误；`dynamics.py` 功角失步按绝对值判定防负向减速失步漏判；`equipment.py`/`network.py` 归一化 `r_x` 阻抗模值并防负值及单边 `x0` 倒置；`xiidm.py` 转义 XML 属性引号与规范 `NCName` 首字符并保留调相机 `Pmax==Pmin==0`；`transformer.py`/`coordination.py` 消除 `T0` 段 ID 字典序依赖；`context.py` 安全跳过无零序通路方式；`powsybl.py` 正则拦截小写 `nan` 坐标并严格校验 `slg_positions`；`excel.py`/`setting_sheet.py`/`word.py`/`latex.py`/`audit.py` 全面防 `NaN`/`Inf`、非法工作表名、公式注入、XML 控制字符、空表头及负 CT 变比。
- 新增 `tests/test_v283_vulnerability_fixes.py` 20 项回归测试。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.3.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
