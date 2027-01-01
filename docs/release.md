## PSASP Powerflow v2.8.7

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.7/docs/install.md) · [商业授权说明](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.7/docs/commercial-license.md) · [实机验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.7/docs/verification.md) · [版本与兼容范围](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.7/docs/compatibility.md)

### 核心升级

- **母线差动与保护整定修复**：`protection/advanced.py` 的 `bus_differential()` 计及母线所接变压器的额定电流与对侧三相故障穿越电流，并采纳保护条目的 `max_load_a`；最小动作电流算得为零时判不通过，二次定值留空，不再输出 0 A 定值。`pilot_differential()` 在区内中点无零序通路、查不到单相接地电流时记录缺口并继续。`modeling/network.py` 对 `Y`/`y`/`Z`/`z` 绕组同样拒绝显式中性点，仅 `YN`/`yn`/`ZN`/`zn` 可接地。`short_circuit/sequence.py` 在环路内变压器钟点数冲突时直接报错。
- **导出文档控制字符清洗**：`reporting/excel.py` 新增 `clean_text()`，在单元格、表头、工作表名以及列表、字典取值中剔除 XML 1.0 非法控制字符；`reporting/setting_sheet.py` 直接写入的行经 `_append()` 同步清洗；`reporting/latex.py` 的 `escape_tex()` 一并剔除，避免损坏 `.xlsx`、`.tex`。
- **桌面写动作令牌防重放与隐私扫描加固**：`desktop.py` 的 `_consume_token()` 将令牌 SHA-256 摘要写入本机私有状态目录（`~/.psasp-powerflow-state`，0700/0600 权限、跨进程文件锁、过期清理），拒绝跨进程重放，状态不可写时拒绝写动作。`scratch._sanitize_env()` 先于 `PSASP_*` 放行规则剔除敏感键，补充 `PASSWD`、`ACCESS_KEY`、`PRIVATE`、`PROXY`、`DATABASE_URL`、`SIGNING`、`BEARER` 等；`workspace_mgr.run_staged_script()` 追加 `-X utf8`。隐私扫描改为 `_privacy_views()` 逐视图产出：按文件头魔数跳过压缩包、可执行文件、图片等二进制格式，UTF-16 BOM 文件尾部截断或含孤立代理仍全文解码复检，无 BOM 含 NUL 的文件按两种字节序全文解码，并用摘要去重及时释放内存。`bridges.py` 的 OpenDSS 运行前复核授权记录的 COM CLSID、DLL 路径与 SHA-256。
- **规范与文档**：`SKILL.md` frontmatter 补 `license` 与 `compatibility`；`references/protection.md` 写明中性点字段的适用范围、钟点数冲突报错与母线差动计入项；版本号、文档链接与安装器 SHA-256 同步到 2.8.7。
- 新增 `tests/test_v286_logic_fixes.py` 5 项与 `tests/test_v286_blindspot_fixes.py` 12 项回归测试。

### 升级

- 已安装用户运行 `04-update.cmd` 或 `sh 04-update.sh`；CC Switch 用户同步仓库后更新运行环境。
- 默认按需启动 MCP。手动安装时可根据需要设置 `PSASP_REGISTER_MCP=1` 注册。
- 如需 PowSyBl 无头出图，请在安装前设置 `PSASP_WITH_POWSYBL=1`（或单独安装可选 `pypowsybl==1.16.1`）。
- 可下载 `psasp-powerflow-skill-v2.8.7.zip`，校验 `SHA256SUMS.txt` 后按安装指南部署。
