## PSASP Powerflow v2.8.6

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.6/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.6/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.6/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.6/docs/compatibility.md)

### 核心升级

- **子进程隔离、隐私审查与防篡改加固**：`scratch.py` 新增 `_sanitize_env()` 剔除凭据与危险 `PYTHON*` 钩子并接入 `child_environment()` 与 `desktop("launch")`；`workspace_mgr.py` 强化 `run_staged_script()` 参数校验与 `-E -s -B` 隔离，`_privacy_check()` 取消超限静默放行（统一 64 MB 拦截）、拦截 OOXML 内嵌 `vbaProject.bin` 与禁用脚本扩展名、扫描 `.pdf` 明文路径/密钥并支持 UTF-16 BOM/空字节解码复检；`bridges.py`/`service.py` 复核授权 `input_hash` 与 MATPOWER 安装摘要并对临时目录启用 `ignore_cleanup_errors=True`。
- **桌面、启动器与打包安全收紧**：`desktop.py` 的 `_target()` 改用 `_physical()` 拒链接/重解析点并新增 `_CONSUMED_TOKENS` 防写动作令牌重放；`windows_test.py` 禁止 `--confirm` 隐式加载 `profile.json`；`capture.ps1` 自动定位非 `WindowsApps`/非重解析点 Python、`try/finally` 恢复编码环境并以 `-E -s -B -X utf8` 启动；`route.py` 锁定导出父目录与目标文件 `_physical` 身份；`collect_drawings.py` 校验 `trim_margin` 并保护 `.glob()`；`tools/package.py` 追加 API 密钥检测；`tools/auto_install.py` 规范工作区 `.expanduser()` 并兼容缺失 `SystemRoot`。
- **物理精度、解析兼容性与单线图检测升级**：`theoretical.py` 在电源可达连通分量上判定环路（保留平行双回多边）并为全零等值阻抗加 `> 1e-12` 守卫；`transformer.py` 对三绕组变分侧独立求极值并跳过停运绕组；`slg.py` 采用精确 Liang-Barsky 斜线-矩形相交并按母线方向计算四至包络；`xiidm.py` 过滤未被在运支路引用的 `internal=True` 虚拟星点母线；`audit.py` 将非 `cdb_bus.Base_kV` 的浮点 `NaN` 映射为 `None`（仍拒 `±Inf`）；`native.py` 新增 `_topology_with_deleted()` 支持 `NULL*` 占位槽位计数与 `LF.LP1` 跳过并保持 `_topology()` 2 元组兼容。
- 新增 `tests/test_v286_deep_hardening.py` 17 项回归测试。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.6.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
