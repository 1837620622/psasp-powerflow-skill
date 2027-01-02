# 版本记录

## 2.8.13

### 三路深度审计全链路修复：安装路由安全、原生引擎与交直流/SLG、继电保护物理校验及学术报告

- **安全门禁、安装器、路由与洁净交付（`tools/bootstrap.ps1`、`intent.py`、`workspace_mgr.py`、`desktop.py`、`service.py`）**：
  - `bootstrap.ps1` `Test-TrustedExecutable` 对当前目录仅拦截直接位于 CWD 的可执行文件，仅对 `$source`/`$work` 做子树拦截，修复默认 `%USERPROFILE%` 终端执行 `01-install.cmd` 时误拦截用户虚拟环境与每用户 Python 的问题。
  - `intent._choose()` 显式补齐工作区父目录识别出 PSASP 作业时的 `capture`（输出 `capture_view` + `application="psasp"`）与 `export`（输出 `collect` 与导图 `needs`）分支，消除 `KeyError: 'export'`。
  - `workspace_mgr.py` 禁止直接将 `_psasp_tmp`/`临时文件`/`client-configs`/`scratch-*`/`trash` 作为 `project_dir` 打包；大小写不敏感匹配 LF 卡片并在无 `.psasp` 文件时仍独立解压复验 LF 卡片目录；`cleanup_workspace` 遍历阶段使用 `_lstat_non_link`，遇符号链接或 Windows Junction 记入 `skipped_links` 安全跳过。
  - `desktop._load_consumed()` 改为闭区间 `expiry >= now`，消除与 `_verify_token()` 之间的 1 秒重放窗口。
  - `service.py` 在双工况收图复核后回写 `index.json` 消除与 `summary.json` 不一致；`_patch()` 补缺键校验；`_report()` 强校验 `cases`/`drawings`/`n1_results` 路径为非空字符串。
- **原生 PSASP 引擎、无头出图、动态与 SLG（`xiidm.py`、`deliver.py`、`field.py`、`native.py`、`protocol.py`、`powsybl.py`、`operations.py`、`dynamics.py`、`slg.py`、`audit.py`）**：
  - `xiidm.py` 将 `LF.L5` `l5_layout="auto"` 升级为整表综合判定，避免 5 列无功落入 `[0.5, 1.5]` 时按行误判为 4 列导致电压与无功错位。
  - `deliver.render_emf_to_png()` 在最小尺寸钳制后二次核验总像素上限（3200 万）并拒绝超 100:1 畸形长宽比。
  - `field.py` 基准对比向 `native.inspect_temp` 透传 `max_age_hours` 并在 `require_trace=True` 缺迭代序列时跳过读结果。
  - `native.py` 改写 `_row()` 状态机保留引号内合法空格与双引号内逗号/单引号；`_solver_clock()` 捕获无效 14 位日期转 `Problem` 并在 `_diagnose()` 收录；`_dc_rows()` 校验 `(i, j, circuit)` 不重复、保留唯一名作 `id` 仅重名消歧并补充 `name` 字段；`protocol.detect(allow_dc=True)` 同步核验 `LF.NP4` 结构。
  - `powsybl._fmt_nad_pq()` 在直流潮流无功为 `None` 时仅输出有功，不再伪造 `+j0.0`；`operations.diagnose()` 捕获非数值阻抗记 `FORMAT` 问题，`expand_plan()` 校验 `cases` 列表类型；`dynamics._transient_metrics()` 按全局最早时间确定 `t_first_exceed_180_s`；`slg.beautify_slg()` 拉直多段折线前核验净减少斜线段数；`audit.database()` 对定长 GB18030 字段直接按 GB18030 解码，避免合法汉字首字节 `0xEF 0xBB 0xBF` 误触发 UTF-8 BOM 冲突。
- **电网建模、短路、继电保护整定、动作仿真与学术报告（`short_circuit/batch.py`、`protection/*`、`verification/*`、`modeling/*`、`reporting/*`）**：
  - `short_circuit/batch.py` 与 `protection/context.py` 消除极小位置分数科学计数法并放宽 `_LOC` 兼容解析；`batch.run(..., buses="all")` 过滤三绕组变内部星形点（`internal=True`）。
  - `overcurrent.py`、`selectivity.py`、`direction.py`、`advanced.py` 与 `sensitivity.py` 过滤合法检修不带电孤岛方式（同时兼容轻量测试桩）；`context.open_end_modes()` 跳过断开后失电点。
  - `distance.py` 的 `_kb`/`_transformer_limits` 优先按正方向过滤外汲反流方式（无正向方式时兼容弱馈基准回退），并在 `_zone_two` 与距离Ⅲ段捕获 `NoAvailableFault` 防弱馈崩。
  - `transformer.py` 移除主循环内提前写入 `T0` 的重复分支，完全交由 `attach_neutral_zero_sequence()` 消除保护 ID 字典序依赖。
  - `zero_sequence.py` 零序Ⅱ段补齐 `missing_feeders` 缺失校验与下游零序可穿透变压器约束；`overcurrent.stage3` 纳入下级距离时限；`recloser.py` 纳入对侧零序Ⅱ段并在对侧Ⅱ段跳过时正确回退 `dt + t_i1`。
  - `advanced.pilot_differential()` 仅在存在零序通路时执行高阻接地校验；`directional_need()` 排除平行双回线对端 `p["far"]` 并以复数方向判据剔除正向绕行电流。
  - `simulation.py` 零序跳闸事件回报 `3I0`（`i0_ka`）；`operating.py` 与 `review.py` 保留 `NO_ZERO_SEQUENCE_PATH`/`DEENERGIZED`/`OUT_OF_SERVICE` 免判状态且不计入失败。
  - `modeling/network.py` 拒绝负 `r1_ohm`/`r0_ohm`/`b1_us`/`r0m_ohm`/`pk_kw`、拒绝 `modes[].neutral` 给无中性点绕组接地、母线保护默认 `["bus_differential"]`；`modeling/project.py` 写入 `model["frequency_hz"]` 且 `files` 仅列实际非空落盘文件。
  - `reporting/powerflow_report.py` 清洗工作表名与汇总/对比表中的非法 XML 控制字符并将 `converged=False` 判 `ok=False`；`calculation_book.py` 互感表“同向”显示“是/否”；`theoretical.py` 对带电阻电源/主变按复阻抗 `|Z1|` 与 `Z1 = R + jX` 展示。
- **回归测试与版本**：新增 `tests/test_v2813_deep_audit_fixes.py` 共 28 项独立单元测试（正常与无 `pandas` 均通过）；`pfkit.VERSION`、`tools/auto_install.py`、`SKILL.md`、`README.md`、`docs/install.md`（保持无 UTF-8 BOM）、`docs/release.md` 与 `docs/commercial-license.md` 同步到 `2.8.13`，安装器 SHA-256 一并更新。

## 2.8.12

### 畸形 PDF 隐私扫描重同步、状态文件链接报错附路径与文档笔误

- **畸形 PDF 隐私扫描重同步（`workspace_mgr.py`）**：`_pdf_text_strings()` 拆出 `_pdf_hex_string()`、`_pdf_literal_string()` 与 `_pdf_recover_span()`。hex 串只接受十六进制数字与 PDF 空白，遇到其他字节或到 64 KB 窗口上限仍未闭合时按游离 `<` 处理并从其后重同步；literal 串到窗口上限仍未闭合时，在吞掉的窗口内补扫成对的 literal 与 hex 串（嵌套未闭合最多下钻 8 层）后再继续。合法串前出现单个未闭合的 `<` 或 `(` 时，后续 `(...)`、`<FEFF…>` 等可提取字符串不再被丢掉；扫描仍为线性、无回溯，单串上限 2048 字节、hex 串上限 4096 字符、总量上限 4 MB、不解压 FlateDecode 压缩流的边界不变。
- **状态文件链接报错附路径（`desktop.py`）**：新增 `_state_physical()`，`_load_consumed()`、`_save_consumed()`、`_token_state_lock()` 与 `_token_state_dir()` 被 `common._physical()` 以符号链接、Windows 重解析点或硬链接拦截时，`Problem` 文案带上完整状态文件、锁文件或目录路径并保留拒绝原因，fail-closed 语义不变；`_token_state_lock()` 的“链接或非常规文件”报错也补上锁文件路径。
- **文档笔误（`CHANGELOG.md`）**：2.8.11 条目“本机路径隐私正则”说明中多出的一个“片”字已删除，改为“Windows 用户名后由 `[\\/]` 改为分隔符或串尾/空白/引号/尖括号/竖线收尾”。
- **回归测试与版本**：新增 `tests/test_v2812_p3_fixes.py` 共 7 项独立单元测试；`pfkit.VERSION`、`tools/auto_install.py`、`SKILL.md`、`README.md`、`docs/install.md`（保持无 UTF-8 BOM）、`docs/release.md` 与 `docs/commercial-license.md` 同步到 `2.8.12`，安装器 SHA-256 一并更新。

## 2.8.11

### PDF 隐私扫描补全、本机路径正则边界与子进程环境加固

- **PDF 隐私扫描（`workspace_mgr.py`）**：`_pdf_utf16be_text()` 升级为 `_pdf_text_strings()`，按 PDF 语法静态提取 literal `(...)` 与 hex `<...>` 字符串并完整反转义：命名转义 `\n \r \t \b \f \( \) \\`、行继续符、1–3 位八进制 `\ddd`、其余 `\x` 取字符本身；hex 串忽略空白、奇数位补 0；解码后以 FE FF 开头按 UTF-16BE 转 UTF-8。单串上限 2048 字节、hex 串上限 4096 字符、总量上限 4 MB。不解压 FlateDecode 等压缩流，压缩流内文本不在扫描范围（已写入 docstring、`SKILL.md` 与 `references/cleanup.md`）。
- **本机路径隐私正则（`workspace_mgr.py`）**：Windows 用户名后由 `[\\/]` 改为分隔符或串尾/空白/引号/尖括号/竖线收尾，并补 `\\server\Users\<user>` UNC 形式；`C:\Users`、`C:\Users\` 无用户名不误报。
- **令牌状态文件报错附路径（`desktop.py`）**：`_load_consumed()` 四种损坏或类型异常与 `_save_consumed()` 非常规文件的 `Problem` 文案带上状态文件完整路径（`（{path}）`），保留原有“损坏或类型异常”“链接或非常规文件”字样。
- **子进程环境净化（`scratch.py`）**：`_DANGEROUS_PYTHON_ENV` 更名为 `_DANGEROUS_ENV`，新增 `LD_PRELOAD`、`LD_LIBRARY_PATH`、`LD_AUDIT`、`DYLD_INSERT_LIBRARIES`、`DYLD_LIBRARY_PATH`、`DYLD_FRAMEWORK_PATH`，`PATH`、`SYSTEMROOT`、`TEMP` 等运行必需项保留。
- **回归测试与文档**：新增 `tests/test_v2811_hardening_fixes.py` 共 16 项独立单元测试；`tests/test_v2810_hardening_fixes.py` 的版本断言改为与 `pfkit/__init__.py` 自洽；`pfkit.VERSION`、`tools/auto_install.py`、`SKILL.md`、`README.md`、`docs/install.md`（保持无 UTF-8 BOM）、`docs/release.md` 与 `docs/commercial-license.md` 同步到 `2.8.11`，安装器 SHA-256 一并更新。

## 2.8.10

### 令牌防重放 fail-closed、渲染环境净化、母差绕组级过滤与隐私扫描精准化

- **桌面令牌防重放加固（`desktop.py`）**：`_load_consumed()` 改为 fail-closed，仅在状态文件不存在时返回空集合，损坏/超限/类型异常或非普通文件均抛 `Problem` 拒绝写动作；`_token_state_dir()` 在 POSIX 校验属主 UID 与 `0700` 权限防预创建攻击；`_token_state_lock()` 与 `_save_consumed()` 提前经 `_physical()` 校验实体普通文件（补足 Windows `O_NOFOLLOW == 0` 缺口）。
- **无头渲染、OpenDSS 授权与辅助脚本隔离（`deliver.py`、`bridges.py`、`organize_scripts.py`）**：`render_svg_to_png()` 净化浏览器环境变量并设 `stdin=DEVNULL`；`render_svg_to_png()` 与 `render_emf_to_png()` 将全白空白图检查提前至 `trim_margin_px > 0` 之前；`bridges._dss_installation()` 拒 `//` 前缀、校验 `_physical()` 并附带 `pywin32` 版本，`_opendss()` 复核 `pywin32` 版本一致；`organize_scripts.run_script()` 校验字符串参数并以 `-E -s -B -X utf8` 启动子进程。
- **保护整定与报表一致性（`protection/advanced.py`、`reporting/setting_sheet.py`、`reporting/calculation_book.py`、`reporting/word.py`）**：`bus_differential()` 对三绕组变按 `[own_w, other_w]` 绕组对过滤单侧停运方式；母差最小动作电流为零时保留 `iset_ka=0.0` 契约且判不通过，但在 `setting_sheet.py` 定值单/计算表与 `calculation_book.py` Word 计算书中不再输出 `0 A` 定值与零值公式；`word._column_pcts()` 拒绝非有限/布尔 `explicit` 权重并确保极宽表缩放后列宽总和恒等于 `5000`。
- **隐私扫描精准化（`workspace_mgr.py`）**：`_PRIVACY_BINARY_MAGIC` 追加 `.slg` 魔数 `psasp70-`；`_privacy_views()` 对 PDF 仅定向提取并反转义解码 `\xfe\xff` UTF-16BE 字符串片段，既能检出元信息宽字符路径，又避免对压缩流做双字节序全量解码。
- **回归测试与文档**：新增 `tests/test_v2810_hardening_fixes.py` 共 10 项独立单元测试；`pfkit.VERSION`、`tools/auto_install.py`、`SKILL.md`、`README.md`、`docs/install.md`（保持无 UTF-8 BOM）、`docs/release.md` 与 `docs/commercial-license.md` 同步到 `2.8.10`，安装器 SHA-256 一并更新。

## 2.8.9

### HTML 渲染壳字体栈补齐 Linux CJK 回退字体

- **字体栈（`deliver.py`）**：`_FONT_STACK` 原为 `'Times New Roman','SimSun','宋体','Songti SC','Noto Serif CJK SC',serif`；现保持宋体 + Times New Roman 优先，在 `Noto Serif CJK SC` 后依次补 `Noto Serif CJK TC`、`Noto Sans CJK SC`、`Noto Sans CJK KR`、`WenQuanYi Zen Hei`，仍以 `serif` 兜底（serif 在前，sans 兜底）。只在无头浏览器转存 SVG 为 PNG 的只读 HTML 壳里生效，原生 SVG 文件字节与默认行为不变；README 两处字体栈说明同步列出回退字体。
- **回归测试（`tests/test_v289_fixes.py`）**：2 项静态断言，检查字体栈保持宋体风格优先、Linux 回退按序排在末尾，以及 `_ACADEMIC_CSS` 两处注入完整字体栈。
- **未验证**：本机无无头 Edge/Chrome/Chromium，改动后的实际渲染效果未实跑（CI 亦无浏览器），回退由浏览器按 CSS 字体栈解析。
- **版本与安装器**：`pfkit.VERSION`、`tools/auto_install.py`、`SKILL.md`、`README.md`、`docs/install.md`、`docs/release.md` 同步到 2.8.9，安装器 SHA-256 一并更新。

## 2.8.8

### Word 报告列宽、基准容量文案与 PNG 上限说明修复

- **Word 报告表头最小列宽（`reporting/word.py`）**：`_column_pcts()` 按每列表头文字长度、字号（6 列及以下 10.5 pt，7 列及以上 9 pt）和单元格边距（160 / 110 twips）计算最小列宽，首列另按最长工况名留宽（上限 30% 版心），列宽合计超过版心时按比例压缩下限；新增 `_single_line_pct()`。表 1 的「母线数」「支路数」和首列工况名不再折行，列宽仍合计 8730 twips。
- **基准容量文案（`reporting/powerflow_report.py`）**：`base_mva` 缺失时输出「基准容量为按原工程设定。」，不再多一个空格；有基准容量时仍为「基准容量为 100 MVA。」。
- **PNG 转存上限写进文档（`README.md`、`SKILL.md`、`references/api.md`、`deliver.py` 文档字符串）**：SVG 无头光栅化与 GDI+ EMF 转存的单张上限为 3200 万像素（`max_pixels = 32_000_000`），超限按比例缩小画布并降低有效 DPI，返回值 `dpi`、`width`、`height` 和 PNG `pHYs` 是实际生效值；代码与默认行为未改。
- **安装文档编码（`docs/install.md`）**：去掉 UTF-8 BOM；`tools/bootstrap.ps1` 的 BOM 保留（Windows PowerShell 5.1 读取中文所需）。
- **回归测试（`tests/test_v288_fixes.py`）**：5 项，覆盖基准容量两种文案、表 1 列宽与表头/首列单行所需宽度的读回校验（装有 python-docx 时同时用它读回列宽，CI 未安装则仅用 XML）、宽表列宽合计 5000、3200 万像素说明与常量、`docs/install.md` 无 BOM 而 `bootstrap.ps1` 保留 BOM。
- **版本与安装器**：`pfkit.VERSION`、`tools/auto_install.py`、`SKILL.md`、`README.md`、`docs/install.md`、`docs/release.md` 同步到 2.8.8，安装器 SHA-256 一并更新。

## 2.8.7

### 母线差动、接线组别与导出清洗修复，桌面令牌防重放与隐私扫描加固

- **母线差动与保护整定修复（`protection/advanced.py`、`modeling/network.py`、`short_circuit/sequence.py`）**：`bus_differential()` 将母线所接变压器纳入制动区，按各绕组额定电流计入负荷电流，并计算对侧母线三相故障时的穿越电流，同时采纳母线保护条目的 `max_load_a`；最小动作电流算得为零时不再给出 0 A 定值，二次定值留空，灵敏度判据保留不通过结论并写入提示。`pilot_differential()` 在区内中点无零序通路、查不到单相接地电流时记录缺口并继续，不再抛错中断。`network.py` 对三绕组变中/低压侧和双绕组变低压侧的 `y`/`z` 绕组同样拒绝显式中性点，仅 `YN`/`yn`/`ZN`/`zn` 可接地。`sequence.py` 在环路内变压器钟点数折算冲突时直接报错，不再静默取其一。
- **导出文档控制字符清洗（`reporting/excel.py`、`reporting/setting_sheet.py`、`reporting/latex.py`）**：`excel.py` 新增 `clean_text()`，在单元格、表头、工作表名以及 `_value()` 的列表、字典分支中剔除 XML 1.0 非法控制字符；`setting_sheet.py` 绕过 `_value()` 的行经 `_append()` 同步清洗；`latex.py` 的 `escape_tex()` 一并剔除，避免损坏 `.xlsx`、`.tex`。
- **子进程隔离、桌面令牌与隐私扫描加固（`desktop.py`、`scratch.py`、`workspace_mgr.py`、`bridges.py`）**：`desktop.py` 的 `_consume_token()` 在内存集合之外将令牌 SHA-256 摘要写入本机私有状态目录（`~/.psasp-powerflow-state`，0700/0600 权限、跨进程文件锁、过期清理），拒绝跨进程重放，状态不可写时拒绝写动作。`scratch._sanitize_env()` 先于 `PSASP_*` 放行规则剔除敏感键，补充 `PASSWD`、`ACCESS_KEY`、`PRIVATE`、`PROXY`、`DATABASE_URL`、`SIGNING`、`BEARER` 等，避免 `PSASP_*` 命名的凭据漏出；`workspace_mgr.run_staged_script()` 追加 `-X utf8`。`workspace_mgr` 隐私扫描改为 `_privacy_views()` 逐视图产出：按文件头魔数跳过压缩包、可执行文件、图片等二进制格式；UTF-16 BOM 文件即使尾部截断或含孤立代理也全文解码复检；无 BOM 含 NUL 的文件按两种字节序全文解码；用摘要比较去重，及时释放上一视图内存。`bridges.py` 的 OpenDSS 运行前新增 `_dss_installation()`，复核授权时记录的 COM CLSID、DLL 路径与 SHA-256。
- **规范与文档**：`pfkit.VERSION`、`SKILL.md`、`tools/auto_install.py` 同步为 `2.8.7`，`CHANGELOG.md`、`README.md`、`docs/install.md`、`docs/release.md` 与安装器 SHA-256 一并更新；`SKILL.md` frontmatter 补 `license` 与 `compatibility`；`references/protection.md` 写明中性点字段的适用范围、钟点数冲突报错与母线差动计入项；`tests/test_v286_deep_hardening.py` 的版本断言改引用 `pfkit.VERSION`。
- **回归测试**：`tests/test_v286_logic_fixes.py` 5 项（staged 脚本 UTF-8 模式、跨进程令牌重放、无 BOM UTF-16 中文前缀隐私扫描、凭据环境变量剔除、OpenDSS 授权比对）；`tests/test_v286_blindspot_fixes.py` 12 项（母线差动计入变压器与零定值拦截、钟点数冲突、BOM 截断 UTF-16 复检、Excel/LaTeX 控制字符清洗、非接地绕组拒绝中性点等）。

## 2.8.6

### 深度安全隔离、桌面防重放与物理精度加固

- **环境隔离与零泄露审查升级（`scratch.py`、`workspace_mgr.py`、`bridges.py`、`service.py`、`tools/package.py`）**：`scratch.py` 新增 `_sanitize_env()` 剔除敏感凭据与危险 `PYTHON*` 钩子变量并接入 `child_environment()` 与 `desktop("launch")`；`run_staged_script()` 强校字符串参数并以 `-E -s -B` 启动；`_privacy_check()` 取消超限静默放行（统一 64 MB 上限）、拦截 OOXML 内嵌 `vbaProject.bin` 与禁用脚本扩展名、扫描 `.pdf` 明文路径/密钥并支持 UTF-16 解码复检；`bridges.run()` 复核授权 `input_hash` 与 MATPOWER 安装摘要并开启 `ignore_cleanup_errors=True`（由 `service._bridge()` 传入 `approval`）；`tools/package.py` 追加 `sk-`/`AIza`/`AKIA` 密钥扫描。
- **桌面、导出监听与安装器加固（`desktop.py`、`windows_test.py`、`capture.ps1`、`route.py`、`collect_drawings.py`、`tools/auto_install.py`）**：`desktop.py` 的 `_target()` 改用 `_physical()` 拒链接/重解析点并新增 `_CONSUMED_TOKENS` 防写动作令牌重放；`windows_test.py` 禁止 `--confirm` 隐式加载 `profile.json`；`capture.ps1` 自动定位受信任 Python、`try/finally` 恢复环境变量并以 `-E -s -B -X utf8` 启动；`route.py` 的 `capture_export()` 轮询前后锁定父目录 `_physical` 身份；`collect_drawings.py` 校验 `trim_margin` 并保护 `.glob()` 异常；`tools/auto_install.py` 规范工作区 `.expanduser()` 并安全回退 `SystemRoot`。
- **物理精度与原生卡片/数据库兼容性修复（`verification/theoretical.py`、`protection/transformer.py`、`slg.py`、`xiidm.py`、`audit.py`、`native.py`）**：`theoretical.py` 改为对电源可达连通分量计数判定环路（保留平行双回多边）并为全零阻抗加 `> 1e-12` 守卫；`transformer.py` 对三绕组变分中/低压侧独立求极值并跳过停运绕组；`slg.py` 实现精确 Liang-Barsky 斜线-矩形相交检测并按母线方向计算四至包络；`xiidm.py` 过滤未被在运支路引用的 `internal=True` 虚拟星点母线；`audit.py` 将非 `cdb_bus.Base_kV` 浮点 `NaN` 映射为 `None`（仍拒 `±Inf`）；`native.py` 新增 `_topology_with_deleted()` 支持 `NULL*` 删除槽位计数与 `LF.LP1` 跳过，保持 `_topology()` 2 元组兼容。
- **回归测试**：新增 `tests/test_v286_deep_hardening.py` 共 17 项独立单元测试。

## 2.8.5

### 纵深安全加固、契约一致性与建模边界修复

- **修正 `v2.8.4` 遗留瑕疵（`short_circuit/batch.py`、`CHANGELOG.md`）**：`parse_location()` 对字典形式 `position > 1` 直接报错，彻底与 0～1 分数契约对齐；`Study.fault()` 与 `run()` 位置百分比升级为 `:.12g` 消除撞名；去除 `2.8.4` 小标题日期。
- **文件名逃逸、无头 SVG 隔离与 Junction 防护（`workspace_mgr.py`、`service.py`、`deliver.py`、`audit.py`）**：`package_delivery()` 与 `service._slg()` 经 `_segment()` 与 `inside()` 封堵盘符/冒号/保留名并在复验失败后自动清理残包；`deliver.py` 扩展禁标签清单、禁止 `<![CDATA[`、对解码后文本/尾部/属性复检外部引用、在 HTML 外壳注入 CSP 并为 Chromium 追加禁网与禁用扩展参数；`audit.inventory()` 与 `workspace_mgr._dir_size()` 改用基于 `lstat()` 的显式栈跳过链接/重解析点，`cleanup_workspace()` 删除前核验子树无跨挂载点。
- **数值校验、授权防篡改与 DoS 防护（`reporting/powerflow_report.py`、`powsybl.py`、`service.py`、`slg.py`、`mcp_server.py`、`common.py`）**：`powerflow_report.py` 严校 `v_limits` 拒绝 `±Infinity`/`NaN`/倒置范围并修正反推 `base_kv` 浮点尾差；`powsybl.py` 在授权前预读 `slg_positions` 字节并二次核验 `slg_positions_sha256`、校验坐标界限并对临时目录开启 `ignore_cleanup_errors=True`；`service._report()` 禁止 `n1_results` 无 `run` 注入伪造结果；`slg.py` 接入 `_physical()` 有界读与布尔校验；`mcp_server.py` 放行 `arguments=None` 并递归拒非有限浮点；`common.number()` 限制 128 字符长度防超长数字 DoS，`new_run()` 补齐创建后物理校验。
- **安装启动器与建模补盲（`tools/bootstrap.ps1`、`01-install.sh`、`02-test.cmd`、`03-collect.cmd`、`install.py`、`modeling/network.py`、`modeling/project.py`）**：`bootstrap.ps1` 与 `01-install.sh` 排除 CWD/源码/工作区与重解析点防二进制植入；`02-test.cmd`/`03-collect.cmd` 补齐 `-E -s -B` 隔离；`install.py` 拒绝 UNC 工作区；`network.py` 拒负 `x0m_ohm`、校验钟点数 `0..12` 与中/低压三角形绕组接地；`project.py` 在 `ST.L2`/`ST.L3` 正确写出停运标志 `0`。
- **回归测试**：新增 `tests/test_v285_security_and_audit_fixes.py` 共 14 项独立单元测试。

## 2.8.4

### 审计最小修复

- **短路批量位置百分比（`short_circuit/batch.py`）**：`positions` 与 `lines` 的列表值统一按 0～100 百分数解析，修复 `0 < p <= 1` 的取值（如 `positions: [1]`、`[0.5]`、`lines: {"L1": [1, 0.5]}`）被误作标幺分数导致 1% 位置被静默吞掉的问题；`parse_location` 字典形式 `position` 的 0～1 分数语义保持不变。
- **发电机接地与零序电抗配对（`modeling/network.py`、`modeling/equipment.py`）**：建模时校验 `grounded` 与 `x0` 须同时给出或同时省略，不再静默忽略（接地缺 `x0` 会按无零序通路计算）；`equipment.generator()` 改用显式 `is not None` 判断 `x0`。
- **Word 报告 XML 清洗补齐（`reporting/word.py`）**：表注、图题与 `docProps/core.xml` 的 `<dc:title>` 改用 `_xml_text()`，控制字符不再导致 `.docx` 损坏。
- **`diff` 退出码契约对齐（`audit.py`、`crosscheck.py`、`references/audit.md`、`references/api.md`）**：两份结果 `diff` 与跨引擎对照均返回 `ok`（`changed == 0` 为 true），差异超出容差时 CLI 按文档返回退出码 2。
- **文档与版本对齐**：`references/protection.md` 明确 `positions`/`lines` 为 0～100 百分数、字典形式 `position` 为 0～1 分数，以及 `generators` 的 `grounded`/`x0` 配对要求；版本号更新至 2.8.4。
- **回归测试**：新增 `tests/test_v284_audit_fixes.py`。

## 2.8.3

### 计算、保护整定、仿真与安全边界收尾修复

- **潮流、短路与模型边界修复（`flowpair.py`、`short_circuit/fault.py`、`short_circuit/parser.py`、`modeling/equipment.py`）**：修复 `inspect_pair()` 在空迭代明细 `trace == []` 时的 `IndexError`；短路求解除零与串联谐振（`3ph`/`2ph`/`1ph`/`2phg`/`_par` 及支路阻抗分母）统一经 `_safe_div` 抛出清晰 `Problem`；`parser.read()` 改用 `_physical()` 拒绝链接与特殊文件；`equipment.source()` 修正显式 `x0 == 0.0` 被 `if x0` 误判覆盖的问题。
- **保护整定、动作仿真与复核防崩溃（`coordination.py`、`overcurrent.py`、`distance.py`、`zero_sequence.py`、`transformer.py`、`advanced.py`、`simulation.py`、`verification/operating.py`）**：`coordination` 过滤在所选方式下停运的对侧重合闸保护；`overcurrent`/`distance`/`zero_sequence`/`transformer` 避免下级保护全部段跳过或零序少于 2 段时触发 `ValueError`/`IndexError`/`KeyError` 并补齐灵敏度正分母守卫；`advanced.pilot_differential()` 修正标签文案并在单一方式中点不带电时安全降级，`adaptive()` 在弱馈或停运方式下跳过计算避免误报 100% 保护范围；`simulation.py` 与 `operating.py` 对跳过的 `TBAK`、`recloser`、距离Ⅰ段及 `r is None` 补齐守卫。
- **严格校验、清理与 COM 资源释放（`mcp_once.py`、`service.py`、`common.py`、`dynamics.py`、`scratch.py`、`organize_scripts.py`、`desktop.py`）**：`mcp_once.py` 与 `Service.cli_options()` 传 `parse_constant=number` 拒绝 `NaN`/`Infinity`；`common.cell()` 修复前导 `\t`/`\r`/`\n` 与 `|` 注入绕过，`text_file()` 增加 `_physical()` 实体文件校验，`dynamics.py` 表头经 `cell()` 转义；`scratch.py` 兼容 Python 3.11/3.12+ 清理只读临时文件；`organize_scripts.py` 允许 1–48 位含数字用途名、限定 `timeout` 在 1–3600 秒并限制 stdin 8 MB 上限；`desktop.py` 将 MSAA `VariantClear` 移至外层 `finally` 避免深度剪枝泄漏 COM 引用。
- **物理精度与高危漏洞加审修复（`native_sc.py`、`dynamics.py`、`equipment.py`、`network.py`、`xiidm.py`、`context.py`、`transformer.py`、`powsybl.py`、`audit.py`、`reporting/`）**：`native_sc.py` 先剔除豁免词再检失败，杜绝同行致命错误漏报；`dynamics.py` 功角极值与 180° 失步改按绝对值判定，避免负向减速失步漏判；`equipment.source()` 按 `math.hypot(1.0, r_x)` 归一化阻抗模值，`network.py` 拒负 `r_x` 并按容量比补齐单边 `x0_max_pu`/`x0_min_pu`；`xiidm.py` 全面转义 XML 属性双引号、规范 `_xml_id` 首字符并保留调相机 `Pmax==Pmin==0` 限值；`transformer.py` 提取 `attach_neutral_zero_sequence()` 于主循环后补齐 `T0` 段，彻底消除保护 ID 字典序依赖；`context.end_min()` 正确跳过无零序通路的接地故障方式；`powsybl.py` 改用正则拦截小写 `nan` SVG 坐标并用 `number()` 校验固定坐标；`excel.py` 拦截 `NaN`/`Inf` 并提供 `safe_sheet_name()` 与 `quotePrefix=True` 防公式注入（同步用于 `setting_sheet.py` 及 `number()` 校验 CT 变比），`audit.py` 转义工作簿表头；`word.py`/`latex.py` 清洗 XML 控制字符/转义引号、处理非有限浮点与 `-0.0` 并禁止空表头生成损坏文档。
- **回归测试**：新增 `tests/test_v283_vulnerability_fixes.py` 共 20 项独立单元测试覆盖上述全部修复点。

## 2.8.2

### 物理建模精度与无头出图全链路修复

- **三绕组变压器星点统一基准修复（`pfkit/xiidm.py`）**：将三绕组变压器各绕组阻抗统一折算至星点基准电压 `rated_u0 = max(u_kv)`（`z_base0 = rated_u0² / base_mva`），精确区分 `i < 0`（星点在 I 侧）与 `j < 0`（实母线在 I 侧）的 `ratedU` 与 `tap²` 系数，经 OpenLoadFlow 与显式星点母线网络对账误差 `≤ 1e-6`（双绕组公式经官方 `TESTPRO` 真机复核误差 `≤ 1e-7`）；新增 `_UniqueIdAllocator` 杜绝 ID 碰撞；支持 `LF.L5` 真实 `Qmax/Qmin/Pmax/Pmin` 及 5 列卡 `l5_layout`；跨压 `LF.L2` 晋升为 `TL{i}_{j}_{cid}` 保留电纳与限额；支持 `D` 指数限额解析与唯一名称安全回退。
- **NAD/SLD 避碰与光栅化加固（`pfkit/powsybl.py`、`pfkit/deliver.py`、`pfkit/slg.py`）**：修复 `_optimize_nad_layout` 斜向矩形按方向符号外推与极短连接线 `NaN` 防护；补全 SLD `transformers3` 五档配色与全树 `NaN` 扫描；`_find_headless_browser` 放行实体可执行文件的符号链接；`render_svg_to_png` 显式锁定 `<svg>` 像素宽高防 `width="100%"` 塌缩、追加 `--run-all-compositor-stages-before-draw` 与安全临时目录清理；`slg.py` 修复多段折线正交拉直同步更新共享拐点不撕裂端点、支持竖直母线与 `新宋体`/`SimSun`/`NSimSun`/`Tahoma`、一致性校验剔除虚拟星点。

### 路由、MCP Schema、多专业核心与交直流全链路闭环

- **意图路由与 MCP 参数严格对齐（`intent.py`、`route.py`、`mcp_server.py`、`service.py`）**：修复 `cleanup` 路由漏传 `dry_run=True`、补全 `xiidm` 专属路由并放行 `psasp` + `powsybl` 协同、提前拦截只读/复核语句防误触 `report`、放宽 `slg` 正则并回填 `action`、自动透传 `allow_dc`；MCP 为 `psasp_temp`/`psasp_detect`/`psasp_diagnose` 暴露 `allow_dc`，为 `psasp_slg` 暴露 `target_spacing`，为 `psasp_xiidm` 暴露 `validate_load`/`l5_layout`；`checked_result` 支持读取 `batch` 子工况目录。
- **核心解析与多专业健壮性（`native.py`、`operations.py`、`protocol.py`、`field.py`、`audit.py`、`dynamics.py`、`short_circuit/native_sc.py`、`short_circuit/sequence.py`）**：`native.py` 解耦 `NULL*` 与 `allow_dc`、按首字符解析混合引号、严格校验 `LF.NP4` 58 字段并遵循 `pscale`、`stage_patch` 支持 `allow_dc` 且放宽上限至 2000；`operations.write_result` 与 `audit.workbook` 同步输出 `dc_lines.csv` 与 `DC-Lines` 页；`audit.database()` 修复 MyISAM 删除位 `(buf[0] & 1) == 0` 与 `\x00` 截断；`dynamics.py` 支持故障瞬间同时间戳 `t-`/`t+`、`STCRIT.RES` 纳入快照指纹与 `nominal_hz`；`native_sc.py` 安全归类二进制输出并对 `"0 errors"`/`"无异常"`/`"许可证验证成功"` 免疫误杀；`sequence.py` 支持同一线路关联多组互感的全量拆分。

### 学术报告精修、零泄露交付门禁与安装器恢复

- **Word / Excel / LaTeX 全栈排版精修（`word.py`、`powerflow_report.py`、`excel.py`、`latex.py`、`calculation_book.py`、`setting_sheet.py`、`theoretical.py`、`invariants.py`）**：Word `_column_pcts` 迭代归一化保证任意列数和均精确等于 `5000`，表头/表注强制防跨页分离，`wp:docPr` 与 `pic:cNvPr` 分配全局唯一 ID；Excel 清洗非法表名并自动去重、修复 `δu(pu)`/`δu(%)`/`相对偏差` 数字格式与 `-0.0` 归零；交直流报告独立输出直流线路表与 `"直流损耗 MW"` 动态公式列；补偿对比动态切换“降低/增加”并支持原生 `.bmp` 无损内嵌；LaTeX 补全 `Ω`/`μ`/`≤`/`≥`/`×`/`²`/`³`/`∞`/`[`/`]` 转义、宽表自动 `\small` 与多行标题安全注释；整定计算书补全全部表题与动态节号、修复重合闸空值逗号、规范负虚部 `- j...` 与 `∞`。
- **零泄露门禁与安装升级加固（`workspace_mgr.py`、`tools/auto_install.py`、`install.py`、`cc_switch.py`、`04-update.cmd`、`01-install.sh`）**：修复 `cleanup_workspace(dry_run=True)` 准确报告 `clean=False` 并递归清扫子目录 `__pycache__`/`.pyc`；`package_delivery` 解包扫描 `.docx`/`.xlsx` 内部 XML 与 `.svg` 拦截中文 Windows/POSIX 路径与密钥、拦截 `.ipynb`/`.env`/`~$*`、放行官方 `SC.TMP`、大小写不敏感判重并安全拒绝 junction；`auto_install.py` 允许从初次崩溃回执（`version: null`）修复重装并补全必需资产校验；`install.py` 支持识别 `--profile <group>` 与跨文件系统原子建档；`cc_switch.py` 兼容 Windows 解释器文件名大小写与 UTF-8 输出。

## 2.8.1

### 根治 PSASP 7.4.1 Qt4 崩溃隐患与引擎纠偏

- **修复 `pfkit/desktop.py` 触发 `curve.exe` 0xc0000005 崩溃**：结合本机 Windows 崩溃日志与 `CrashDumps` 实证（Qt 4.5.0 `accessible/qtaccessiblewidgets4.dll` 偏移 `0x00015863`），新增只读 `_qt4_accessible_crash_risk()` 检测并在 `inspect()` 中默认跳过跨进程 MSAA 菜单深度遍历（写入 `msaa_skipped_reason`，且即便显式设 `PSASP_ENABLE_QT_MSAA=1` 也仅读取顶层且避开 Qt 4.x 插件）。
- **无窗求解参数（`pfkit/native.py`）**：新增 `_command()`，对 `WMLFRTMsg.exe` 默认附加 `-nw` 无弹窗参数（设 `PSASP_LF_NO_WINDOW=0` 可恢复无参启动），已在本机隔离 `TESTPRO\Temp` 上验证交直流 1 秒静默收敛。
- **彻底移出 `wmms.exe` 并补全短路输入卡（`pfkit/probe.py`、`pfkit/short_circuit/native_sc.py`）**：`SC_ENGINES` 修正为 `("mscnew.exe",)`，误配 `PSASP_SC_EXE=...wmms.exe` 返回 `misconfigured-motor-exe`；依据官方 `AppInOutFile.xml`，`DEFAULT_INPUTS` 补全 `ST.SCC`、`ST.S14`、`ST.S11`、`ST.NS4`、`SC.TMP`、`SCCAL.DAT`。

### 顶刊学术级零遮挡出图与全栈报告精修

- **NAD 多象限防碰撞图例引擎（`pfkit/powsybl.py`）**：恢复 `branch_labels`、`three_wt_labels`、`bus_descriptions`、`vl_descriptions` 并关闭无样式注入黑球（`injections_added=False`）；新增 `_optimize_nad_layout()`（含 Liang-Barsky 线段矩形相交判定、三绕组变最小净距保护、8 方位×4 圈距零遮挡择优及精确引导线锚定），彻底根除 `NaN` 引导线与字体压线/压圆/重叠；无 `.slg` 坐标与有 `.slg` 坐标两种模式均自动优化并严格保留 `fixed_positions_applied` 契约。
- **学术 CSS 与高清白边防截断（`pfkit/deliver.py`、`pfkit/slg.py`）**：`render_svg_to_png` 在临时只读 HTML 渲染壳（不改写原生 SVG 字节）中注入宋体 + Times New Roman 学术字体栈、白底圆角图例卡片以及 NAD/SLD 白色描边光晕，扩大动态白边防长中文裁切并默认留白 `28 px`；`_check_content(".svg")` 复用静态安全过滤放行纯文本 `foreignObject`；`slg.py` 新增元件符号本体障碍框避让与端点锚定拉直，`target_spacing` 提升至 `520.0`。
- **去负零、两行表头、动态表号与 Excel 格式（`word.py`、`latex.py`、`powerflow_report.py`、`excel.py`）**：宽表（≥7 列）固定列宽与小五号（9 pt）排版、短表 `keepNext` 防碎页、插图标题同页保护；`_num()`/`_signed()` 彻底归零 `-0.0000` 并使用不间断空格 `表\u00a0N` 动态表号；7–8 列宽表统一为国标 GB/T 7713 两行“物理量/单位”表头；`excel.py` 自动按列名应用 `0.0000`/`0.00`/`0.000` 格式消除科学计数法噪音；`latex.py` 转义 `°`/`Δ`/`±`/`∠` 等科学符号。

### 交直流全链路贯通与交付门禁闭环

- 打通 `service.py`（`temp`/`diagnose`/`ensure_native`）、`protocol.py`、`operations.py` 与 `consent.py` 的 `allow_dc` 全链路透传；`consent.py` 新增 `slg_positions_sha256` 哈希绑定防授权后篡改坐标文件；`workspace_mgr.py` 放行 `.tex` 报告后缀并自动按交直流规则复验工程。

### 商业授权与完整法律条款

- 全面重写 `LICENSE` 与 `skills/psasp-powerflow/references/authorization.md`（十条中英双语专有商业软件许可协议），新增 `docs/commercial-license.md` 商业授权执行细则（三级书面授权对比、严禁行为清单、商业交付零源码隔离义务、第三方正版自备、工程安全红线、侵权追责机制、中国法管辖及标准授权申请模板），并同步更新 `README.md` 与 `SKILL.md`。

## 2.8.0

### 无头出图对齐 PSASP 原生效果与高清白底 PNG 光栅化

- 升级 `pfkit/slg.py` 与 `pfkit/xiidm.py`：新增 `extract_bus_positions`（`slg --action positions`）只读提取 PSASP `.slg` 母线真实几何坐标并映射至 PowSyBl NAD 坐标系；`xiidm` 为 `substation`/`voltageLevel` 写入中文站名与母线名，并支持传入 `slg` 同步导出 `nad_positions.json`；`xiidm` 的 `pypowsybl` 加载预检改用按次退出的隔离子进程，杜绝污染长驻 MCP 进程。
- 升级 `pfkit/powsybl.py`：新增官方原生参数 `style="psasp"`（基于 `NadParameters`/`NadProfile` 与 `SldParameters`/`SldProfile`，采用 PSASP 7.4.1 `system_slg.xml` 原厂五档电压等级配色 `#AA0000`/`#AA007F`/`#0000FF`/`#00557F`/`#005500` 与中文母线名）、`slg_positions`（将 `.slg` 几何坐标注入官方 `fixed_positions` 布局）及 `export_png` / `png_dpi`（150/300/600 DPI）。全程零 AI / Python 自绘且继续执行逐读数/逐箭头自动核验。
- 升级 `pfkit/deliver.py`：新增 `render_svg_to_png`，经严格静态安全过滤（拦截 `<script>`/`<iframe>`/`onload`/`javascript:`/外部引用，仅放行 PowSyBl NAD 纯静态文本 `foreignObject`）后调用本机无头 Edge/Chrome/Chromium 无损光栅化为 150/300/600 DPI 白底 PNG（含对称裁白边、非白像素守恒断言与 `pHYs` DPI 元数据）。

### 科研出版全栈报告、去 AI 味排版与三大对比分析表

- 升级 `pfkit/reporting/word.py`：对齐国标 GB/T 7713 学术排版，五号（10.5 pt）宋体/黑体 + Times New Roman 三线表、按内容加权的 `<w:tblGrid>` 智能列宽、正文首行缩进 2 字符两端对齐、表注样式 `TableNote` 及页眉/页码配置。
- 新增 `pfkit/reporting/latex.py` 并升级 `pfkit/reporting/powerflow_report.py`：正文改为克制、数据驱动的工程/学术写法（消除 AI 模板套话）；`report` 同步生成 `潮流计算分析报告.docx`、`潮流计算汇总表.xlsx` 与可直接复制的 `潮流计算三线表.tex`（`booktabs` 规范与特殊字符转义）；内置双工况运行对比、调压/无功补偿前后对比（`comparison_mode="compensation"`）及 N-1 开断静态安全越限矩阵（`n1_results`）；`drawings` 支持直接传入 `.png`/`.emf`/`.svg` 原生图并自动无头转 300/600 DPI PNG 嵌入 Word。

### PSASP 7.4.1 多专业实机适配与 EXE 纠偏

- **EXE 纠偏（`discovery.py`、`short_circuit/native_sc.py`）**：结合本机 PSASP 7.4.1 `SCCalc.dll` 与 `MSCalc.conf` 实证，修正 `mscnew.exe` 为真短路核心（`short_circuit`）、`wmms.exe` 为马达启动模块（`motor_starting`），新增 `Wsstlin.exe`（`small_signal_linear`）；`native_sc` 拦截误配 `PSASP_SC_EXE=...wmms.exe`。
- **交直流潮流适配（`native.py`）**：默认纯交流模式保持严格拒绝直流卡；新增 `allow_dc=true` 适配交直流潮流（兼容 `LF.L1` 的 `NULL1` 删除占位行、`LF.LP1` 空首行、`LF.L4`/`LF.NL4` 及 58 字段双极 `LF.NP4` 解码）；经本机真实 `WMLFRTMsg.exe` 实测官方 `TESTPRO` 交直流算例，直流双极电流 `1.2 kA`、直流损耗 `57.2544 MW`，全网有功闭合误差 `-0.00004 MW`。
- **暂态稳定与小干扰分析增强（`dynamics.py`）**：`STANA.DAT` 同时支持 9 列经典布局与本机实证的 PSASP 7.x 13 列布局并自动解析伴生 `STCRIT.RES`，输出 `transient_metrics`（功角峰值/超 180° 判别、最低/最高电压、低电压 `<0.80 p.u.` 持续时长与最大频偏）；`SST.EG1` 新增 `small_signal_metrics`（超低频/区间/局部/次同步/单调频段统计与按阻尼比排序的关键模态），同步导出 `dynamics_booktabs.tex`。
- **MCP 稳定性修复（`mcp_server.py`）**：主线程启动事件循环前预热 `openpyxl`，根治 Windows 下同时安装可选 `pypowsybl`/`numpy` 时工作线程延迟导入触发的 OpenBLAS `DllMain` 死锁。

## 2.7.0

### 无头出图（PSASP / `grid.json` → IEC `XIIDM 1.17` → PowSyBl）与自动图元核验

- 新增 `pfkit/xiidm.py`（纯标准库 XML 生成，零绘图逻辑）：支持将 PSASP 纯交流 `LF.L*` 目录或经校验的 `grid.json` 电网模型无头转换为标准 IEC `XIIDM 1.17`（自动按变压器合并 `substation`、无损聚合三绕组虚拟星点为 `threeWindingsTransformer`、写入 GB/T 12325 电压上下限及热稳限值、生成 `psasp_to_powsybl_mapping.json` 对照模板，拒绝含直流卡 `LF.L4` 的工程）；经真实 PSASP 7.4.1 8 母线算例对账校验 `LF.L5` PV/PQ 控制码、`LF.L2` 并联电容负电抗以及 `LF.L3` 变压器 `tap` 方向与 `tap²` 阻抗折算，电压误差 ≤ `5e-5 p.u.`、相角误差 ≤ `0.001°`。
- 升级 `pfkit/powsybl.py`：支持可选 `distributed_slack`（默认 `True`，设 `False` 时与 PSASP 单平衡节点数学模型严格等价）；新增 `_verify_diagrams`，在 `checks=true` 时自动对无头导出的每张 `NAD` / `SLD` / `MATRIX` 原生 SVG 逐节点、逐读数、逐箭头（含 `-0`）核验，结果落盘 `diagram-verification.json`，错误立即拦停。
- 新增 `xiidm` CLI 命令与 `psasp_xiidm` MCP 工具（CLI 共 44 条，MCP 非 UI 全组共 43 项，默认 `inspect` 仍保持 11 个），并在 `intent.py` 支持识别“无头出图 / 转 XIIDM / PowSyBl 出图”请求。

### 复杂项目全链路 MCP 端到端压测

- 新增 `tests/test_xiidm.py`（含可选 `pypowsybl` 活体无头出图验证）与 `tests/test_mcp_complex_e2e.py`（覆盖 9 类复杂数据错误注入与精准检出）。
- 在 `README.md` 明确说明“零 AI 出图 · 两条合规路线对比”（PowSyBl 全无头原生矢量出图 vs PSASP 界面导出 EMF + GDI+ 无头预览）。

## 2.6.1

### 零 AI 出图强化、原生预览防切边与模块补全

- **全面重写 `README.md` 并彻底清零旧文档残留**：醒目置顶“严禁 AI / Python 自绘电网图；全部正式图与预览图 100% 由真实软件模块原生导出”准则；清理 `README.md`、`docs/release.md`、`references/protection-workflow.md`、`references/protection.md` 中的旧自绘图描述与误写命令名 `package_delivery`；在 `references/api.md` 补齐 `slg`、`balance`、`report`、`packagedelivery`、`cleanup` 与 `render_emf_to_png` 示例。
- **GDI+ 原生 `EMF` 预览防切边与双工况升级**：`render_emf_to_png` 新增 `rclBounds` vs `rclFrame` 换算核验，防止静默切边并返回 `warnings`；`_flow_pixels` 新增 `.emf` 渲染像素查重（Windows）；双工况 `collect` 扩展支持 `.png`（与 `PSASP.exe` 导出过滤器一致）。
- **模块盘点补全**：`discovery.py` 新增 `WMCURVE.EXE`、`GraphCfg.exe`、`View3D.exe`、`opf_report.exe` 4 个官方模块（共盘点 17 个）。

### `.slg` 元件级 Qt4 `QFont` 字号同步升级与全槽位避让

- 深度解码全部 7 类元件标注块 `a - 91 .. a - 19` 处的真实 Qt4 `QFont` 字段（字体名、字号 `pt`、字重 `weight`），`beautify_slg(..., font_size=12)` 现可同步升级头部默认字号与全部可编辑元件标注字号。
- 取消 `_active_labels` 对线路/变压器/负荷/电容的硬编码槽位过滤，补全线路 J 端潮流、损耗与三绕组变全部 10 槽无冲突象限避让；`small_font` 体检同时覆盖元件标注字号分布。

### 学术潮流报告精准修复与交付复验加固

- 修复 `powerflow_report.py` 兼容 `native.read_result()` 自动按 `base_kv * vm` 兜底计算 `kv`；严格过滤三绕组虚拟星点不计入真实母线数与电压合格率；计入 `shunts` 并联支路有功/无功损耗参与闭合核算。
- 修复 `_default_voltage_band` 实现真实 GB/T 12325-2008 分压等级限值（35 kV 及以上 ±5%、20 kV 及以下三相 ±7%、0.22 kV 单相 −10%～+7%，支持 `v_limits` 覆盖）；规范多工况 Word 章节编号（`4.1`、`4.2`）并扩展 Excel `功率平衡汇总` 动态公式列。
- `workspace_mgr.py` 的 `_verify_extracted` 新增工程内 `LF.L1`+`LF.LP1` 潮流卡片收敛与无全零复验；重名冲突提示列出具体文件名；`cleanup_workspace` 增加 Windows 只读文件自动解锁清理容错。

## 2.6.0

### 彻底移除 AI / Python 自绘示意图（100% 真实软件原生导图）

- 彻底删除 `pfkit/reporting/diagrams.py` 及 `tests/test_relay_art.py`，清理 `grid.py` 中全部自绘 SVG 调用（不再生成 `保护配置图.svg`、`短路电流分布图.svg`、`保护配合曲线.svg`、`故障位置图.svg`），并在返回体中显式输出 `synthetic_diagrams_disabled=True` 与 `native_drawing_checklist`。
- 新增静态防回归测试 `tests/test_no_synthetic_diagrams.py`，严禁在技能源码中再次引入 `matplotlib`、`reportlab`、`plotly`、`ImageDraw` 或手拼 `<svg` 假图逻辑。
- 重构 `tests/test_relay_selectivity.py`，完整保留继电保护选择性与配合算法测试。

### 深度适配本地 PSASP 7.4.1 / 7.x 与原生 EMF 高清导图

- 升级 `discovery.py` 与 `probe.py`：自动扫描 `Program Files` 与 `Program Files (x86)`、只读盘点 13 个官方模块（潮流、短路、暂稳、小干扰、OPF、保护、曲线阅览室、地理图、报表）及 PE manifest 管理员权限要求（`requires_admin`）；修复 `WMLFRTMsg.exe` 缺失 `VERSIONINFO` 资源时导致安装识别为 `selected: null` 的问题，新增 `PSASP_SC_EXE` 探测。
- 升级 `desktop.py` 与 `navigation.py`：新增纯标准库 `ctypes` Windows MSAA `IAccessible` 菜单枚举器（严格限定目标 PID、自动去重 QMenu 嵌套层），在真实 PSASP7 Qt4 应用 `curve.exe` 上实测枚举 57 条完整嵌套菜单（精准定位 `文件(F) / 另存曲线 / 保存EMF`）；补充 `PSASP.exe` 未提权启动时的 `WinError 740` 友好提示；扩展菜单意图至 14 个。
- 升级 `deliver.py` 与 `collect_drawings.py`：强化 `.emf` Win32 `ENHMETAHEADER` 结构强校验（签名、长度、记录数、画布边界）；新增纯 `ctypes` Windows GDI+ `render_emf_to_png` 原生矢量无损渲染（150/300/600 DPI、纯白背景、抗锯齿、精确 `pHYs` DPI 元数据、对称白边裁剪与非白像素守恒断言）；支持单图与双工况 `flow-pair` 直接收取原生 `EMF` 并派生高清 PNG。

### 原生 `.slg` 单线图解析、美观度体检与智能美学排版（`pfkit/slg.py`）

- 完成双样本 `psasp70-1.0.6` 二进制结构校验（母线/发电机/负荷/线路/2W变/3W变/并联电容/导线与字体块），实现 100% 字节级无损 round-trip 解析与序列化。
- 新增 `inspect_slg`（0–100 分美观体检：标注重叠、标注压线、斜线、贴边、小字号、元件过挤，以及与 `LF.L*` 节点一致性核验）和 `beautify_slg`（仅写入新副本，强制断言拓扑连接集合 100% 守恒，执行轻微斜线正交拉直、无冲突标注避让与安全字号提升）。双样本实测美观分分别从 `53 -> 100`、`65 -> 100`。

### 学术三线表 Word、Excel 美化与潮流科研报告

- 升级 `pfkit/reporting/word.py` 为标准学术**三线表**（顶底 1.5pt、表头下 0.75pt、零竖线、跨页重复表头、防断行、宋体 + Times New Roman、自动编号表题与图题、页脚页码），并支持嵌入经核验的真实软件导出 PNG 图片。
- 美化 `pfkit/reporting/excel.py`（深海蓝表头白字黑体、浅蓝斑马纹、细灰框、中文双宽自适应列宽、横向自适应打印与重复标题行），零破坏既有公式与校验契约。
- 新增 `pfkit/reporting/powerflow_report.py`：`audit_balance`（全网功率平衡误差、网损率、GB/T 12325 电压合格率与重载支路排行）与 `build_powerflow_report`（支持单/双工况对比生成 `潮流计算分析报告.docx` 与带公式 `潮流计算汇总表.xlsx`）。

### 临时目录收口、零 Python 泄露洁净交付与 MCP 协议升级

- 新增 `pfkit/workspace_mgr.py`：过程脚本统一收口至 `_psasp_tmp/<用途>/`；`package_delivery` 采用严格白名单 + 零泄露黑名单拦截 `.py`/`.pyc`/`__pycache__`/`runs/`/`_psasp_tmp`/`临时文件`/`scratch-*`/`.log`/`support.zip`/本机隐私路径，打包后自动在独立临时目录解压复验 CRC、SHA-256、工程/SLG/图纸完整性；`cleanup_workspace` 安全清理残余临时目录并保护原工程与交付成品。
- 新增 5 个 CLI 与 MCP 命令（`slg`/`psasp_slg`、`balance`/`psasp_balance`、`report`/`psasp_report`、`packagedelivery`/`psasp_package_delivery`、`cleanup`/`psasp_cleanup`），MCP 工具组新增 `deliver`（CLI 共 43 条，MCP 非 UI 共 42 项）；修复 `install.py` 兼容带 `-B` 启动参数的 MCP 注册识别。
- 完成本机真实 PSASP7 全链路冒烟测试（发现、诊断、原生潮流求解、功率平衡与学术报告、WinError 740 权限保护、Qt4 MSAA 菜单枚举、SLG 美化、零泄露拦截打包、一键清理、离线 MYD 数据库只读检查）。

## 2.5.1

- 按用途自动保存和执行自建 Python 脚本。支持按清单归类散落脚本、校验副本和归档，独占运行目录在正常退出、失败及超时后清理。自动选择作业时跳过临时目录和字节码缓存。
- 双工况从输入及结果核对全部投运负荷，支持 BMP 原件转 PNG、位图逐像素查重、空图和原件变更检测。CLI 与 MCP 共用原生作业检查逻辑。
- 整窗及裁图在保存前后核验客户区遮挡、阻塞弹窗和窗口状态。新增工程头原始版本读取。

- 用户要求 PNG 时可从已收取的 BMP 无损转存，保留原件并核对整幅像素。

- 支持读取 LFREPORT.LIS 牛顿法迭代表与 LF.LP1 首行时间说明，检查记录完整性和时间冲突。
- 双工况收图支持检查两份作业、识别负荷顺序错误和重复文件。收图回执区分文件接收与原图交付。
- 明确 PSASP 正式图只能由原软件导出，禁止用重绘或截图替代。任务识别尊重禁止桌面操作的要求。

## 2.5.0

### 保护整定

- 按共同投运的出线和变压器绕组确定电流、距离Ⅱ段约束。补查第三侧电源馈入时的对侧故障阻抗，分开记录计算依据与未完成的时间配合。线路末端不再假设存在下级Ⅰ段。电流Ⅲ段至少比本线Ⅱ段慢一个级差。
- 校验表增加“定值约束”页，检查各段一次值顺序、时限顺序、负荷角方向的动作范围和零序末段上限。失败项会阻止整体通过，并写入定值单。原有两套正例与两套反例未改参数。
- 可靠及配合系数、时间级差和零序电流上限按系数表限定，自定义灵敏度分段不得降低原判据。变压器对侧故障的距离Ⅱ段系数改为 `krel_z2_transformer`，默认值 0.7。旧配置超出支持范围时会明确报错。

### 按需运行

- 普通任务优先调用 CLI，任务原话用 `route --request -` 从标准输入读取，保护流程与清理规则分开查阅。安装器生成默认停用的 Codex 模板，补充 Claude Code 子代理配置。
- 安装和升级列出用户级 MCP 注册。先用 `python install.py unregister --client all` 预览，仅在本人同意后指定单个客户端移除。升级不会自动改写同名注册。
- MCP 的同步工具在工作线程中串行执行，长任务期间仍响应 ping。PowSyBl 改用按次退出的子进程，默认限时 120 秒，启动时复核输入、运行目录及单次授权。
- 终端确认用于防误操作。新增客户端拒绝规则和可选本地钩子，说明伪终端、同账户程序与普通 Windows 确认框的限制。

本轮只使用合成数据。真实 PSASP 7.4.1、外部求解器和实际定值工作尚未验收。

## 2.4.0

### 整定与动作时序

- 新增对端接地阻抗圆检查和相继跳闸复核。打开配合环路只影响整定顺序，动作推演保留完整拓扑。静态通过但有越区、误切或未完成复核时不发出整体通过结论。
- 修复断路器动作后连续起动计时重置、已发令动作漏记、重合后瞬时段反被延迟。双端检无压和检同期标为未验证。分开统计不适用、未切除与选择性隔离。
- 保留两套原始反例，新增短主干与分段母线两套正例、密集扫描和独立电路校验。保护图改为黑白线型，三绕组高压侧保护与分段母线按实际模型分开标注。

### 表格与兼容性

- 修复中文中性点字段歧义，拒绝负配合延时、重复列和系统参数覆盖。校验 Excel 结构、样式、单元格地址和 DTD，区分纯文本备注、空白边框和公式。
- 短路导入列出有明确物理依据的空白项，逐行核对选定字段，保留极小非零残流差异。原始问题行、缺键和不适用项不会计入数值通过项。
- 升级时保留旧运行目录作归档。要跨命令引用旧结果，请用同一版本重新生成相关运行。模型表拒绝公式，候选卡片的 pv_code 必须是整数，原生接口仍需 PSASP 7.4.1 现场验收。

[四套算例与复算](docs/paired-studies.md)

## 2.3.2

### 故障电流与保护整定

- 修复检修回路在虚拟分段点重复接地、变压器端口缺零序分量及混合单位 CT/PT 变比错误。扫描保护范围时检查准确末端，细化第一个检测到的距离边界。
- 固定平行回路配合点选择规则。单独导出仍读取关联保护和对侧重合时限。逐方式核查弱馈侧相继动作，区分跳开后失电与有故障电流。拒绝无有效下级依据的近零假想定值。
- 修正下级配合段、分支系数和时限引用，保留变压器固定约束，取所需最长时限。计算和校核使用未舍入时限。

### 复核、报告与制图

- 两套算例仍有 6 条和 12 条未通过。原始输入和阈值未修改。新增原始记录索引、方向假设复核和自检分项结论，详见[逐项复算](docs/relay-audit.md)。
- 整定表从记录的输入与系数复算，缺失时标注未复算。补齐差动、重合闸与第二时限，定值单分列未整定原因。
- 配合曲线分支出图，连续范围不拼接不同工况，重合段保留双重标记。优化变压器、平行线路、密集故障点标注与图例。
- 仅完成离线合成数据与接口测试。本版未执行 PSASP 7.4.1 原生潮流、短路和图窗验收。

## 2.3.1

### 短路计算与结果复核

- 修复原生短路结果保存时误取改卡摘要引起的 `KeyError: after_hash`。启动前核对批准的引擎和输入副本，检查卡片被删除、改写和缺少程序完成标志的情况。
- 导入时明确电流单位和三相幅值口径。对空白、公式、重复映射、多工作表和缺少基准的标幺值给出错误。修复空值被补零、未匹配点被忽略、绝对偏差为负等问题。
- 复核报告记录输入表和模型摘要，拒绝引用另一份模型或不兼容工况的复核记录。批量短路列出跳过的停运和失电位置，区分未计算与零电流。

### 保护逻辑与报告

- 修复无动作、未切除或达到动作上限却判为成功的情况。仅允许已配置且实际跳开的断路器重合并后加速。保留本侧断口，不借用对侧电流。
- 修复停运保护参与配合、三绕组内部星点被误报为实际孤岛、方向无法判定时误记为正向等问题。阻止非有限数值、负延时和无效分段判据进入计算。
- 手算与报告沿用所选运行方式和故障前电压。校验表和计算书标出未整定项，复核报告列出未匹配点。Excel 按配置的 CT 变比计算二次电流并保留公式，设备名按文本写入。

### 工作区和调用接口

- 自然语言入口区分只读检查、原生短路、已有表导入和独立计算。写卡片须显式开启，CLI 和 MCP 沿用同一套整定选项。
- 模型目录内的表和元数据先检查路径，工作簿读取限制行列与解压体积。保护自检使用包内合成参数，临时输入独立存放并在退出时清理，保留封存结果。
- 自动测试覆盖软件接口和合成算例，PSASP 7.4.1 原生计算、图纸导出和现场参数仍需实机验收。

## 2.3.0

### 建模与短路计算

- 新增 `model`：读取 JSON、Excel 工作簿或 CSV 目录（中英文表头均可），支持正序、零序参数、标幺值换算、变压器接线组别、中性点接地方式和互感器变比。检查孤岛、缺参数、重复编号、电压等级冲突和平行线，缺省参数写入假设。可写出候选 LF.L0～L6、ST.L2/L3/L5 卡片并通过本工具的 LF 读取检查，未核对的列位置单独列出。
- 新增 `shortcircuit`：三相、两相、单相接地、两相接地，母线和线路任意百分比位置，金属性或经过渡电阻，单点、批量及多运行方式组合。输出故障点总电流、各支路及保护安装处电流、故障后各相电压和正、负、零序分量，计及 Dy 变压器相移和零序通路。
- 新增 `scnative`、`scimport`、`sccompare`：原生短路程序经本机确认后运行并留存原始文件，报表按映射导入，与独立计算分开保存并逐项给出偏差及可能来源。

### 继电保护整定与校验

- 新增 `setting`：三段式电流保护、零序电流保护、相间和接地距离保护（计及分支系数和零序补偿）、变压器纵差和复压过流及中性点保护、自动重合闸、母线差动、线路纵差、方向元件需求和按运行方式的自适应Ⅰ段。
- 校验Ⅰ段最小、最大保护范围，Ⅱ段灵敏系数，Ⅲ段近、远后备灵敏度，上下级定值与时间级差，保护死区和越级风险。不满足时自动改与下级Ⅱ段配合并记录修正前后定值，仍不满足时保留不通过结论和建议。
- 所有可靠系数、返回系数、自启动系数、时间级差、灵敏度判据可配置，交付文件注明取值、常用范围和来源。
- 新增 `simulate`：准稳态保护动作时序，含断路器跳闸、重合闸和后加速，判断选择性。
- 交付文件：继电保护整定计算.xlsx（保留公式及单元格引用）、保护定值单.xlsx、灵敏度及配合校验.xlsx、整定计算书.docx、定值编制说明.docx、计算复核报告.docx、短路电流计算表.xlsx、电网原始参数表.xlsx、潮流计算结果.xlsx（可选）、保护配合曲线、保护配置图、短路电流分布图和故障位置图。
- `route --request` 识别整定、短路、建模和动作仿真请求。MCP 新增 `protect` 组 7 个工具，CLI 共 38 个命令。

### 复核修正

- 灵敏系数分档改为 DL/T 584-2017 条文：20 km 以下 1.5、20～50 km 1.4、50 km 以上 1.3（此前误用 50/200 km 分档）。零序Ⅰ段可靠系数下限 1.3、零序最末段上限 300 A、时间级差和后加速的依据标注到条文号。
- 新增平行线零序互感（`mutuals`）和检修线路两端接地（`grounded_out`），零序Ⅰ段计及另一回线断口处接地故障。
- 新增三绕组变压器（`mv` 及三组短路电压），按星形等值计算，保护取中、低压两侧较小灵敏度。
- 环网和平行双回线的配合环路自动打开为不配合点并记录；弱馈侧电流Ⅰ段退出，灵敏度按相继动作校核。
- 距离保护各段标出是否经振荡闭锁（DL/T 584-2017 7.1.8）。
- 重合闸在环网中正确判断双侧电源。
- 动作仿真：距离元件改用故障相回路（此前两相接地误用健全相），方向判别改用负序和零序，反方向母线故障不再误跳；无保护动作时不再判为通过。
- 候选卡片为平行线路编回路号，此前同一对母线间的两回线会因编号重复被 LF 读取拒绝。
- 新增示例 `grid-mutual-3w-example.json`，自检同时运行两个示例。

### 修复

- 临时目录清理在 overlayfs（Docker 等容器）下文件与目录设备号不同，导致误判“路径发生变化”并保留缓存。现只比较目录的设备号，挂载点仍拒绝清理。

## 2.2.0

### 目录和清理

- 运行目录使用 `runs/操作名-短标识`，独立收图目录使用 `收图-短标识`。不加日期，批量工况仍按 `case-001` 排列。清单保留 UTC 时间。旧目录按原路径核验。依赖时间前缀的脚本请改用返回的 `run` 或 `index`。
- 给 PSASP 求解、实机窗口取证及 MATPOWER、OpenDSS 子进程分配独立临时目录。正常退出、超时和异常时尝试清理本次缓存。遇到占用、链接或目录替换时保留并提示。PSASP 在 `native-run.json` 的 `cleanup` 中记录清理状态，`bytes_removed` 按文件长度统计。
- 保留原工程、快照、`native-temp`、批量输入、结果、图纸、日志及备份。安装不新增 pip 下载缓存，安装和自检入口避免在源码目录生成字节码。安装示例结束时删除本次下载的临时安装器。

### 核验与维护

- 同一请求再次确认时，先撤销此前未使用的本机许可。取消后不再沿用上次批准。PowerShell 连续执行示例在确认失败时停止。
- MCP 根据封存动作区分原生导图、窗口截图和通过现场核验的截图。保留文件清单、本版版本、截图回执和体积检查。
- CLI 和确认脚本共用参数读取，拒绝空文件名、空 JSON 和非对象输入。大表和外部算例复用已解码的文本。删除仅供测试的改卡包装、重复分支判断、冗余常量及重复的命令清单。保留 31 个 CLI 入口和按需注册的 MCP 工具。
- 修订 README、客户端接入、安装回执、工作区和历史图例说明。自动检查核对下载链接、安装器摘要、命令列表、工具组数量和变更记录。未运行真实厂商引擎。

## 2.1.0

### 安装、更新与任务识别

- [自动安装](docs/install.md)固定发布标签与安装器摘要，校验 ZIP 后安装。普通模式从实际部署目录复核文件、CLI 和单次 MCP。Windows CMD 和 POSIX 终端保留手动入口，新增 `04-update` 检查及升级。检测到失败或未完成的安装时先报告回执问题。
- 保持 CC Switch 仓库路径 `skills/psasp-powerflow`，增加版本元数据和系统协议入口。`--runtime-only` 只准备运行环境，更新时延续该模式。避免写入被管理的技能目录，运行脚本时避免生成多余的字节码缓存。
- `psasp_route` 接收 `request`，CLI 支持 `route --request` 和标准输入。从作业副本读取线索，返回检查信息、缺项、步骤、工具分组及运行确认要求。保留不带自然语言的原入口，不默认注册更多工具。识别“只查结果”“不要重算”“不要截图”和“先截图再检查”等明确限制。
- Windows 与 Ubuntu 的检查流程增加正式包本地安装、重复安装、回执核对和已部署目录的 CC Switch 自检。打包后复查校验清单及解压目录。

### 核验与实际作业

- 导出对照按十进制数核对阈值。差异检查先确认设备身份，跳过所有字段或没有可比值时不再判为一致。
- 解析带逗号的母线名，拒绝缺失或不完整的末次迭代记录。单独核查线路两端全零，降低其他记录掩盖异常的风险。
- 批量在副本生成和输出后复核输入。遇到无法归类的异常时停止，保留已完成工况、原因和未执行清单。
- 实机测试在截图前后复核对象，统一 Windows 相对路径，无法确认窗口归属时不交付截图。MCP 请求严格核对工具参数和类型。
- 本版回归使用合成数据，未验收真实 PSASP 7.4.1、CC Switch 窗口或厂商授权环境。保留 [v2 的运行确认要求](skills/psasp-powerflow/references/consent.md)。

## 2.0.0

破坏性变更。原 `psasp_diagnose` 改名为 `psasp_temp`，对应 CLI `temp`。原 `psasp_inspect_faults` 改名为 `psasp_diagnose`，对应 CLI `diagnose`。请更新保存的调用脚本，旧名称不作为别名保留。

### 诊断与核对

- 导出核对强制填写 columns，缺失时列出可选字段。unchecked_columns 标出未核对的同名数值列。对照两份本机结果支持逐字段绝对容差，实机基准复用相同默认值。
- temp、diagnose 增加 max_age_hours，归档时效改为警告，继续查跨母线全零。仍拒绝混用作业，导入、校准和计算的检查保持独立。
- 有功损耗按两端印出的十进制精度与容量基准判断负值，舍入范围内保留数值并警告。整数字段和超出范围的负损耗仍拒绝。
- 批量遇到有明确证据的 NOT_CONVERGED、ISLANDED 记入工况后继续，未知情况、许可、启动、超时和输入变化停批。增加 status_counts 及 unexecuted。
- 每份长列表摘要标记 truncated 和 truncated_tables。psasp_read_page 校验本版封存目录后读取 summary.json 或 result.json 的顶层列表。

### 运行边界与升级

- 安装默认只生成配置，PSASP_REGISTER_MCP=1 才尝试注册。mcp_once.py 单次调用后退出。stdio 默认 inspect 组，另有 audit、solve、draw、all，支持 --tool 单项注册。PSASP_ALLOW_UI=1 才可在相应组注册写窗口的工具。
- native、batch、fieldtest、bridge 均需本机限时单次确认，绑定引擎、配置、参数和输入摘要。Windows 拖放入口核对本轮快照，--confirm 只能消费已有许可。
- 工作区不得置于安装目录内。示例使用绝对工作区，原生配置模板明确要求 expected_input_hash。保留旧封存记录，使用原生卡片在新版复核并重新导入。
- CLI 与 MCP 共用按命令分派的处理函数。增加帮助文档、接口、窗口开关、并发授权和数值边界回归，CI 增加 Ruff F、B、E9。自动验证限于合成数据、安装、通信与打包。PSASP 7.4.1 和外部引擎需另行现场验收。

## 1.1.0

### 现场计算与出图

- 增加 Windows `01-install.cmd`、`02-test.cmd`、`03-collect.cmd` 和 Linux `01-install.sh`。安装器隔离依赖、保留已有配置、升级前备份技能，支持可选 PowSyBl。
- 从环境变量、正在运行的程序、注册表和有限的安装目录识别候选软件。分开记录界面与潮流程序的文件版本，区分 7.41 和 7.4.1，检查补丁冲突、程序指纹和工作目录。
- 实机测试隔离本轮输入，调用 PSASP 程序，核对新产生的结果和迭代记录，保留前后窗口图、原始数值表与结构化排错包。已校准且核验通过的实机结果可用于报表审查和对照。
- 增加批量原图收取、同图提示、格式与字节检查、超时缺图清单。修复 Windows 文件句柄与目录元数据差异导致新图误判的问题。
- 普通任务先走脚本。界面写入需要单独开启、说明原因并确认。新观察流程对坐标操作复核原图，限制每次观察只能执行一次。

### 客户端与接口

- 31 条 CLI 命令、32 个 MCP 工具，新增现场操作、代码调用与外部程序说明资源。支持 Codex、Claude Code、Antigravity 安装，另提供 Cursor、Devin Local、Pi、OpenCode、DeepSeek Harness、VS Code 和通用配置。
- 处理 UTF-8、GBK/CP936、GB18030 和 UTF-16，报告编码歧义，数值修订保留未改字段的原始字节。修复旧编码终端输出中文路径失败、Windows 短路径误判和 Linux 虚拟环境软链接指向错误的风险。
- 接入 OpenLoadFlow 母线平衡、支路潮流校验和按端点的限值检查。支持批量单线图、网络区域图、2 至 20 座变电站的矩阵合图及原生图元清单。README 采用真实三站原图，发布前逐项核对两张图共 38 处读数和箭头。可按用户给出的设备映射对照 PSASP 与 PowSyBl 交流结果。
- CI 增加 Windows 和 Linux 重复安装、中文与特殊字符目录、无引擎排错、Windows 目录联接、PowSyBl 实算和导图检查。PSASP 7.4.1 仍需授权环境验收。

## 1.0.0

- 保持原生 SVG 的字节和换行，防止 Windows 检出时自动转换换行造成摘要不一致。

- 计算改为调用用户明确指定的原生程序，移除旧版 Python 潮流计算、替代分析和自行绘图入口。旧版目录保留作历史资料，重新导入原始卡片后再比较。
- 加入 6.x、7.x 版本线索和 7.4.1 文件版本识别、输入指纹、16 种单位与方向组合校准、原生快照、异常零值定位和同一输入的实机回归。
- 增加真实窗口取图、客户区裁切、菜单确认、原生另存文件收取，以及静态卡片修订、反向副本、负荷倍率和开断批处理。
- 接入 MATPOWER、PowSyBl 和 EPRI OpenDSS，区分可计算的软件与只读图窗。支持已有 ST、SST 结果检查。
- 合并 CLI 与 MCP 业务入口，提供 25 条命令和 26 个 MCP 工具。修复完整结果误报、重复准备工况污染原选项。Windows、Ubuntu 验证通过后构建可复现发行包。

## 0.9.0

早期版本提供原生结果导入、表格审查、独立计算和图形生成。新工作区请采用 1.0.0 的操作顺序，勿将旧版独立结果作为 PSASP 软件输出。
