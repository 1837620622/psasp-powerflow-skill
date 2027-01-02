## PSASP Powerflow v2.8.13

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.13/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.13/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.13/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.13/docs/compatibility.md)

### 修复

- **安装、路由、交付与安全门禁（`tools/bootstrap.ps1`、`intent.py`、`workspace_mgr.py`、`desktop.py`、`service.py`）**：修复在默认 `%USERPROFILE%` 终端运行 `01-install.cmd` 时误拦截用户虚拟环境 Python 的问题；补齐工作区父目录下 `capture` 与 `export` 路由动作，消除 `KeyError` 与非法参数；禁止 `packagedelivery` 直接打包 `_psasp_tmp` 等受控目录，统一大小写不敏感 LF 卡片识别并在无 `.psasp` 工程文件时仍独立复验；`cleanup_workspace` 遇符号链接/Windows Junction 安全跳过不崩溃；收紧令牌防重放闭区间 `expiry >= now`；双工况复核后同步回写 `index.json`，并补齐 `_patch`/`_report` 缺键与类型校验。
- **原生引擎、无头出图、交直流、动态与 SLG（`xiidm.py`、`deliver.py`、`field.py`、`native.py`、`protocol.py`、`powsybl.py`、`operations.py`、`dynamics.py`、`slg.py`、`audit.py`）**：`LF.L5` `l5_layout="auto"` 升级为整表判定消除无功落入 `[0.5, 1.5]` 时的 4/5 列错位；`render_emf_to_png` 拒绝超 100:1 畸形长宽比并做二次像素钳制；现场基准校验透传 `max_age_hours` 与 `require_trace`；改写 `native._row` 状态机保留引号内合法空格与逗号；捕获无效 14 位日期转 `Problem`；`LF.NP4` 校验 `(i, j, circuit)` 不重复、重名直流消歧并纳入 `protocol.detect(allow_dc=True)`；PowSyBl 直流潮流图不再伪造 `+j0.0`；`operations.diagnose`/`expand_plan` 优雅记录畸形阻抗与类型错误；暂稳 `t_first_exceed_180_s` 取全局最早越限时点；`beautify_slg` 拉直多段折线不增加总斜线段数；`audit.database` 改用原生 GB18030 解码消除 `0xEF 0xBB 0xBF` 误判 UTF-8 BOM。
- **电网建模、短路、继电保护与学术报告（`short_circuit/batch.py`、`protection/*`、`verification/*`、`modeling/*`、`reporting/*`）**：修复极小比例位置科学计数法格式与解析并排除内部星形点进入默认短路全母线列表；保护范围扫描、选择性曲线、零序方向复核、纵差与零范围采样全面过滤检修不带电孤岛；距离分支系数正向优先排反流并捕获弱馈 `NoAvailableFault`；移除主变主循环提前写入 `T0` 消除保护 ID 字典序依赖；补齐零序Ⅱ段缺失馈线与双侧接地主变约束、`overcurrent.stage3` 距离时限、`recloser` 零序Ⅱ段及跳过回退、`pilot_differential` 零序通路判断与 `directional_need` 平行线对端排除；动作仿真零序跳闸回报 `3I0`，运行复核保留无零序/不带电免判状态；建模校验负电阻/负电纳/负损耗与无中性点绕组接地并默认母线保护为 `bus_differential`；学术潮流报告清洗非法 XML 控制字符并将 `converged=False` 判不通过，手算书按复阻抗展示带电阻电源/主变、互感表“同向”显示是/否，候选卡片写入实际频率且仅列落盘文件。
- 新增 `tests/test_v2813_deep_audit_fixes.py` 共 28 项独立回归测试；版本号与安装器 SHA-256 同步至 `2.8.13`。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.13.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
