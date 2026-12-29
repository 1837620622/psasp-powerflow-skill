## PSASP Powerflow v2.8.5

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.5/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.5/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.5/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.5/docs/compatibility.md)

### 核心升级

- **修正 `v2.8.4` 遗留瑕疵**：`batch.parse_location()` 对字典形式 `position > 1` 直接报错以对齐 0～1 分数文档契约，位置格式化精度升级至 `:.12g` 消除撞名；`CHANGELOG.md` 去除小标题日期。
- **文件名逃逸、无头 SVG 隔离与 Junction 防护**：`workspace_mgr.package_delivery()` 与 `service._slg()` 经 `_segment()` + `inside()` 封堵 Windows 盘符与 NTFS 交替数据流，复验失败自动清除残包；`deliver.py` 扩展禁标签清单、拒绝 CDATA 与实体绕过、在 HTML 外壳注入 CSP 并为 Chromium 启用禁网参数；`audit.inventory()` 与 `workspace_mgr._dir_size()` 改用 `lstat()` 显式栈防 Windows Junction 越界与未捕获崩溃，清理前校验子树无跨挂载点。
- **数值与授权防篡改加固**：`powerflow_report.py` 严校 `v_limits` 拒绝 `±Infinity`/`NaN`/倒置上下界并修复反推 `base_kv` 浮点尾差；`powsybl.py` 授权前预读 `slg_positions` 并核验 SHA-256、用 `number()` 校验坐标并防 `TemporaryDirectory` 异常覆盖；`service._report()` 禁止 `n1_results` 无 `run` 注入未核验结果；`slg.py` 增加 `_physical()` 有界读与布尔校验；`mcp_server.py` 兼容无参 `arguments=None` 并递归拒非有限浮点；`common.number()` 限制 128 字符长度防超长数字 DoS，`new_run()` 补齐创建后物理校验。
- **安装启动器与建模补盲**：`tools/bootstrap.ps1` 与 `01-install.sh` 排除当前目录、源码目录、工作区及链接路径防二进制植入；`02-test.cmd`/`03-collect.cmd` 补齐 `-E -s -B`；`install.py` 拒绝 UNC 工作区；`modeling/network.py` 拒负 `x0m_ohm`、校验钟点数 `0..12` 与中/低压三角形绕组非法接地；`modeling/project.py` 在 `ST.L2`/`ST.L3` 正确输出停运标志 `0`。
- 新增 `tests/test_v285_security_and_audit_fixes.py` 14 项回归测试。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.5.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
