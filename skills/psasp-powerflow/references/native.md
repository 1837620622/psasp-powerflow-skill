# 7.4.1 候选接口与导出清零排查

运行原生引擎需要已授权的 Windows 安装。目录诊断、导入结果、改卡副本可在 Windows 和 Linux 上运行。优先适配 PSASP 7.4.1 普通交流潮流，已在工程头标识 7.4104 的 PSASP 7 系列安装上完成双工况原生求解、工程复开和 BMP 导图。实测图形程序文件版本资源为 7.3.2.5380，程序内含 7.41.04 标识。每次仍应核对本机补丁、界面状态、引擎版本、卡片格式和单位。

## 先保住现场

若界面还有数值，先保存作业名、系统基准、结果截图、导出文件，等写盘完成后把该作业的整个 Temp 复制到工作区并保留文件时间。切换作业、再次计算、点清空之前先做这一份。在技能目录执行脚本，工作区用独立的绝对路径。示例中 Temp 放在用户主目录的 PSASP-Work 里。

```bash
python scripts/pf.py temp Temp --root "$HOME/PSASP-Work"
# 确认并保存下文所述 profile.json 后再导入
python scripts/pf.py import Temp --root "$HOME/PSASP-Work" --profile profile.json
```

先看 temp 返回的 issues、warnings、case、trace、input_hash。ready_to_run 只代表通过输入结构初筛，缺少结果仍可为真。ok 通过也只说明已知的结构和时效检查通过。卡片存在且正常、导出表为零时，再用 audit 查导出列、作业、单位与匹配关系。若卡片缺失、时间冲突或求解失败，需要从保留的输入重新计算。工具不能还原已经被覆盖的数值。停运、空载、孤立母线也可能出现零，先在界面确认。

先运行上面的 `temp`，记录同一副本的 `input_hash`。按[单位校准步骤](protocol.md)用现场参考值运行 `calibrate`。核对输出目录里的 `profile.json` 草案，确认 `expected_input_hash` 与刚才的 64 位输入摘要完全相同，单位、基准容量、角度和 J 端方向也全部正确，再复制到工作区根目录。然后执行 `import`。若按厂商资料手工核对，可复制 `assets/native-profile.json` 为工作区的 `profile.json`，逐项确认，并把占位符替换为已核实的输入摘要。占位符不能用于计算。输入发生变化后必须重新复核，不可仅替换摘要。示例只代表一种布局。建议用一条明显有损的支路，核对两端有功、无功和损耗，再核对一条母线的相角、电压与发电机功率。

| 配置项 | 与界面或厂商资料核对的内容 |
| --- | --- |
| base_mva | 系统容量基准，必须与 LF.L0 一致 |
| voltage、angle | LF.LP1 为 pu 或 kV，相角为 deg 或 rad。星点无基准电压时只接受 pu |
| power | pu 乘系统容量换算，MW 表示 P、Q 已是 MW、Mvar |
| j_end | injection 表示两端均以流入支路为正。through 表示 J 端沿 I 到 J 方向为正，读入后 J 端 P、Q 同时变号 |
| expected_case、expected_input_hash | 作业名可选。native 和 batch 必须绑定已复核的输入指纹，见 [单位校准](protocol.md) |
| max_age_hours | 默认 168，归档须核对时效再调整。调整后仍检查输入先后和结果时间跨度 |
| require_trace | 模板为 true，要求能核对末次失配。仅离线导入允许明确关闭，已有末次失配超限仍拒绝 |
| vmin、vmax、title | 可选的统一电压告警界限和图名，限值单位 pu |

### 识别的文本前缀

逗号分隔，允许行尾逗号、单引号名称及 D 指数，支持 ASCII、UTF-8、GBK、GB18030 与可判定字节序的 UTF-16，编码不明确时按[字符集检查](field.md)核对。列号从 1 开始。导入前需核实本机生成的布局。

| 文件 | 实际读取的字段 |
| --- | --- |
| LF.L0 | 第 1 行母线、线路、变压器行数，第 2 行第 1、4 列为容量和容差。末行可为作业编号、名称 |
| LF.L1 | 每条非空记录依次编号，前两列为母线名与基准 kV |
| LF.L2、LF.L3 | 投运标志 1 或 0、I、J、回路号。负编号只用作变压器星点。线路第 14 列按 kA，变压器第 18 列按 MVA。缺失或非正不算负载率 |
| LF.CAL | 支持首行两个数值标志 1,0，其他组合未确认。若次行前两列可拼成 14 位日期时间则核对文件时间 |
| LFCAL.LIS、LFREPORT.LIS | 前者读取三列迭代号、母线、最大失配。后者支持牛顿法 T BUS. MAX(DVR,DVI) 表，记录最大电压修正量。检查连续编号、表尾、末次值和文件时间。多表、截断或两份末次记录冲突时先核对原始日志 |
| LF.LP1 | 母线编号、电压幅值、相角。首行零号创建时间记录须与 LF.CAL 内部时间相差不超过五分钟。其他零号行仍报错 |
| LF.LP2、LF.LP3 | I、J、回路号、Pi、Qi、Pj、Qj，必须与在运支路端点顺序和回路号一致。相同端点的并联元件单列 |
| LF.LP5、LF.LP6 | 可选，依次为母线、Pg、Qg 和母线、负荷号、Pl、Ql。无记录保留 null。同母线多机未适配。若机组号插在 Pg 前，该布局不适用 |

超过单文件 48 MiB、总计 160 MiB、结果时间跨度超过 5 分钟、有效结果早于本轮输入、卡片重复、非有限值、电压非正、跨节点潮流全零、支路有功损耗超出可解释的舍入范围 等均暂停导入。复制文件会改变时间戳，文件时间和 SHA-256 不能单独证明卡片属于同一个作业。导入状态基于文件证据，不代替全网功率平衡校验。保留原生报表并按 [导出核对](audit.md) 做逐项比对。

## 在本机重新计算

在同一 PowerShell 会话设置可信安装目录中计算程序的绝对路径。支持候选名 WMLFRTMsg.exe、Wmlfmsg.exe。如已有独立核实的 SHA-256，可用 PSASP_LF_SHA256 锁定。不要从外来工程包启动任何程序。

```powershell
$env:PSASP_LF_EXE = 'D:\Apps\PSASP7\WMLFRTMsg.exe'
python scripts/pf.py doctor --root "$HOME/PSASP-Work"
python scripts/approve.py native Temp --root "$HOME/PSASP-Work" --profile profile.json
if ($LASTEXITCODE -ne 0) { throw '本次操作已取消' }
python scripts/pf.py native Temp --root "$HOME/PSASP-Work" --profile profile.json --confirm
```

只把 LF.L0 至 LF.L7、LF.NL4、LF.ML4 白名单输入复制到新建的 native-temp 子目录。非空的直流卡不受支持。命令不经 shell，不加参数，不继承旧结果文件。退出码为零后仍检查新生成的文件、时间、状态标志、输入指纹和数值。默认 120 秒，options 文件中可设 timeout 为 1 至 1800 的整数。保留 native-run.json、标准输出和错误日志。工作目录分离不能约束厂商进程访问其他文件。若安装需要界面、特定路径、额外参数或许可证对话框，请改用已授权界面计算并导入该次 Temp 结果。

## 只改副本

将下面的示例写成工作区内的 patch-options.json，核对当前行、字段和原值。执行 `python scripts/pf.py patch Temp --root "$HOME/PSASP-Work" --options patch-options.json`。

```json
{"patches":[{"file":"LF.L6","row":1,"field":"pl","expected":"0.50","value":"0.45"}]}
```

row 从 1 开始计非空记录。停运线路仅允许按记录恢复投运状态，数值沿用输入卡原单位。LF.L2 允许 in_service、r、x、b_half，LF.L3 允许 r、x、tap，LF.L6 允许 pl、ql。LF.L5 必须指定列布局。Pg 在第 4 列时用 pg4、qg4、v04，在第 5 列时用 pg5、qg5、v05。一次最多 200 项，不能混用布局。新输入在本轮目录 inputs 中。patch.json 的 reverse 可作为下次的 patches 作用于该副本，恢复数值，原始小数表示方式可能不同。变更后须重新确认输入指纹并计算。

## 格式核对线索

对照了 [PyPSASP 的字段表](https://github.com/liu2bao/PyPSASP/blob/master/PyPSASP/constants/const.py)、[PSASP 收敛辅助项目](https://github.com/linkparkss/PSASP/tree/main/powerflow-convergence) 和 [CN121639396B 的卡片示例](https://patents.google.com/patent/CN121639396B/zh)。这些公开线索存在布局差异，不能替代本机 7.4.1 帮助文档和同一作业的实测对照。

## 归档及数值精度

`temp` 和 `diagnose` 默认在超过 168 小时后警告。可加 `--max-age-hours 720` 核对归档，MCP 传 `max_age_hours`。不修改文件时间，仍检查输入顺序、时间冲突和跨母线全零。该选项不会更改 import、calibrate、native 采用的严格条件。

有功损耗由两端卡片印出的十进制数按约定方向相加。两端末位单位各取一半再相加，标幺量再乘基准 MVA。例如两端均保留 4 位小数、基准 100 MVA，舍入界限为 0.01 MW。−0.01 MW 记警告并保留原值，−0.02 MW 拒绝。整数卡片不能用整单位抵扣负损耗。只对能够从卡片确认的精度应用这一规则。

## 批量工况与还原

在工作区准备 prepare.json。负荷倍率只缩放 LF.L6 投运负荷的恒功率 P、Q，不调整发电计划，需另行核实平衡机出力和约束。n1 和 outages 只支持 LF.L2 中投运且跨母线的线路，不包括变压器。三个类别独立生成，不做笛卡尔积。多线同时开断时用 `"outages":[[1,3]]` 指定 LF.L2 非空行号，避免与 n1 重复。自定义调整可用 `"cases":[{"name":"工况名","patches":[...]}]`。每批最多 100 个工况，每个工况最多 200 处修改。

```json
{"load_factors":[0.9,1.1],"n1":true}
```

```powershell
python scripts/pf.py prepare Temp --root "$HOME/PSASP-Work" --options prepare.json
```

按返回的 `run` 找到本次计划目录，例如 `runs/prepare-a1b2c3d4e5f6`。检查 `plan_hash`、`plan.json` 和每个工况的输入。工况按顺序存放在 `case-001/inputs`、`case-002/inputs` 等子目录。确认无误后把摘要写进工作区内的 batch.json，格式为 `{"plan_hash":"本次返回的摘要"}`。替换 PREPARED 为真实的目录名。

```powershell
python scripts/approve.py batch Temp --root "$HOME/PSASP-Work" --profile profile.json --other runs/PREPARED --options batch.json
if ($LASTEXITCODE -ne 0) { throw '本次操作已取消' }
python scripts/pf.py batch Temp --root "$HOME/PSASP-Work" --profile profile.json --other runs/PREPARED --options batch.json --confirm
```

原始指纹、计划或工况摘要变化会阻止启动。通过[本机单次确认](consent.md)批准一整份计划。当前只在进程正常退出、输入与文件时间相符、本轮报告明确写出不收敛（NOT_CONVERGED）或解列（ISLANDED）且无冲突时继续下一项。该识别规则还需通过 7.4.1 的真实状态记录验证。非零返回、启动或许可故障、超时、输入变动、冲突或未知错误立即停止。运行中遇到异常时保留已记录的工况，在失败行查看 error_type 和 detail。人工中断直接终止，不计作求解失败。

查看 summary.json 中的 status_counts、requested、completed 和 unexecuted，再看 rows.csv 的逐项状态。completed 包含已尝试的失败项。未执行项单列，不计作收敛。任何不收敛、解列、失败或未执行都会让整批 ok=false。

单次 patch 要还原，用 `restore runs/PATCH --root "$HOME/PSASP-Work"`，查看 byte_identical 区分数值恢复与字节完全一致。

## 双工况核对

先在 PSASP 里确认作业，保留两份独立的原生结果目录。以下命令从技能目录执行。将工作区和两个相对目录换成实际位置。

~~~bash
python scripts/collect_drawings.py --root "$HOME/PSASP-Work" --drawings flow-pair --max-temp 大负荷/Temp --min-temp 小负荷/Temp --check-only
~~~

此步只读。核对两套作业名与编号、输入指纹、母线、回路、基准容量、成功标志、迭代记录和负荷大小。按 LF.L6 中的投运标志、母线号和负荷号核查 LF.LP6，缺少投运负荷或停运负荷出现非零功率时停止。load_raw 是 LF.LP6 的有功合计，使用原始单位。负荷模型可能随电压变化，两套作业的单位须先核实一致。若接线不同或运行方式不适合直接比较，分别按单作业核对。

需要收图时，把上面命令的 --check-only 换成 --format bmp、--format emf 或 --format png（软件导出 BMP 后无损转成 PNG）。若使用交互入口，选择双工况并填两份结果目录。收到就绪提示后，依次选中两套作业并核对潮流显示。使用 PSASP 的“文件 → 图形导出”分别保存到提示的两个新路径。若安装版本的菜单或格式不同，以本机帮助为准。按提示保存原文件，保留原有扩展名。

收图程序不启动界面，不绘图。缺图、纯色空图、字节不同但像素完全相同的两幅位图，以及接收期间原图或作业变化都会提示异常。flow-pair.json 留存本轮作业检查和收图结论。接收成功只证明文件收齐且通过基本检查，producer_verified 和 ready_for_delivery 仍为 false。交付前须核对软件来源、工况、数值、箭头及可读性。

双工况选择 BMP 或 PNG 时，工具自动在本轮收图目录保存经逐像素核对的 PNG 副本。单图可使用 --format bmp --png-copy。全部转换成功后才发布 PNG 目录，转换失败时自动回收中间文件，保留已接收的原件和封存记录。

MCP 的 psasp_collect_drawings 支持 max_temp、min_temp 和 check_only。先用 check_only=true 检查工作区内两套作业，再提供两条新文件路径、同样的 max_temp 和 min_temp，并设 check_only=false 收原图。文件名分别为“最大负荷潮流分布图.bmp”“最小负荷潮流分布图.bmp”（也可使用 EMF）。MCP 返回封存的双工况摘要、接收状态和作业是否发生变化。需要 PNG 副本时使用上述 CLI。
