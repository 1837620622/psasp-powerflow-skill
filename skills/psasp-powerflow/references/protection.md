# 电网建模、短路计算与继电保护整定

本篇说明 v2.3 新增的建模、短路、整定、校验、动作仿真和交付文件。独立计算由本工具的 Python 代码完成，结果来源标为 `theory-python` 或 `setting-python`。PSASP 原生短路结果只通过 `scnative` 留存原始文件，再由 `scimport` 按明确映射导入，来源标为 `psasp-sc-import`。两类结果分开保存，对比时不互相替换。

## 一、准备参数文件

参数可放在一个 JSON、一个 Excel 工作簿，或一个含多个 CSV 的目录里，文件放在工作区内。工作表或 CSV 文件名可用英文或中文：

| 表 | 中文名 | 必填字段 | 常用可选字段 |
| --- | --- | --- | --- |
| `buses` | 母线 | `id`、`kv`（平均额定电压，如 115、37、10.5） | `name`、`un_kv`（额定电压，缺省按 115→110 等对应）、`pt` |
| `lines` | 线路 | `id`、`from`、`to`、`length_km`、`x1_ohm_km` | `r1_ohm_km`、`r0_ohm_km`、`x0_ohm_km`、`x0_x1`（缺零序时估算，默认 3）、`b1_us_km`、`max_load_a`、`rated_a`、`ct`（如 600/5）、`in_service` |
| `transformers` | 变压器 | `id`、`hv`、`lv`、`sn_mva`、`uk_pct` | `pk_kw`、`vector_group`（默认 YNd11）、`hv_neutral`（solid、open 或电阻欧姆值）、`lv_neutral`、`x0_x1`、`ct_hv`、`ct_lv` |
| `transformers`（三绕组） | 变压器 | `id`、`hv`、`mv`、`lv`、`sn_mva`、`uk_hm_pct`、`uk_hl_pct`、`uk_ml_pct` | `vector_group`（如 YNyn0d11）、`hv_neutral`、`mv_neutral`、`lv_neutral`、`x0_x1`、`ct_hv`、`ct_mv`、`ct_lv` |
| `mutuals` | 零序互感 | `id`、`pair`（两条线路编号）、`x0m_ohm_km` 或 `x0m_ohm` | `r0m_ohm_km`、`same_direction`（缺省按两线首末端判断） |
| `sources` | 系统电源 | `id`、`bus`、`sk_max_mva` | `sk_min_mva`、`x0_x1` 或 `x0_max_pu`/`x0_min_pu`、`r_x`、`grounded` |
| `generators` | 发电机 | `id`、`bus`、`sn_mva`（或 `pn_mw` 与 `cos_phi`）、`xd2` | `x2`、`x0`、`grounded` |
| `loads` | 负荷 | `id`、`bus` | `p_mw`、`q_mvar` |
| `modes` | 运行方式 | `name`、`kind`（max、min、normal、maintenance） | `source_level`（max 或 min）、`out`（停运设备编号，可写三绕组变压器编号）、`neutral`（{变压器: 接地方式}）、`grounded_out`（停运且两端接地的互感线路） |
| `protections` | 保护配置 | `id`，以及 `line`、`transformer` 或 `bus` 之一 | `at`（安装母线，默认线路首端）、`types`、`ct`、`pt`、`max_load_a`、`downstream`、`t_downstream` |

`types` 可选 `overcurrent`、`zero_sequence`、`distance`、`recloser`、`directional`、`pilot_differential`、`transformer`、`bus_differential`。没给运行方式时按全部投运的最大、最小两种方式计算，并写入假设。缺零序参数、缺正序电阻都会写进 `assumptions`，交付文件里能看到。

三绕组变压器给出 `mv` 时按星形等值展开：新增内部母线 `编号.N` 和 `编号-H`、`编号-M`、`编号-L` 三个绕组支路。短路电压为按额定容量归算的两两值，绕组电阻忽略（DL/T 584-2017 7.1.2 a），星形等值出现小负值属正常。三角形绕组在星形点形成零序通路，YN 绕组按各自中性点接地方式串入。保护配置用 `transformer` 引用三绕组变压器编号，差动和后备灵敏度取中、低压两侧母线故障中的较小值。

平行线零序互感按全线平行、两两成对计入零序网络。线路故障时两回线在同一位置同时插入节点，互感按长度分配。检修线路两端接地用 `grounded_out` 表示，该线只保留零序回路。部分平行（长度相差超过 10%）请拆分线路后再填互感。直流设备不在范围内。

## 二、命令

以下命令在技能目录执行，`grid.json` 是工作区里的参数文件。

```sh
python scripts/pf.py model grid.json --root "$HOME/PSASP-Work"
python scripts/pf.py model grid.json --root "$HOME/PSASP-Work" --json '{"write_cards": true}'
python scripts/pf.py shortcircuit grid.json --root "$HOME/PSASP-Work" --json '{"positions": [15, 50, 85]}'
python scripts/pf.py setting grid.json --root "$HOME/PSASP-Work" --json '{"adaptive": true, "directional": true}'
python scripts/pf.py simulate grid.json --root "$HOME/PSASP-Work" --json '{"events": [{"location": "L1@50%", "type": "1ph"}]}'
```

| 命令 | MCP | 作用 | 主要输出 |
| --- | --- | --- | --- |
| `model` | `psasp_model` | 检查孤岛、缺参数、重复编号、电压等级冲突，可写候选 PSASP 卡片 | `model.json`、电网原始参数表.xlsx、保护配置图.svg、`psasp-cards/` |
| `shortcircuit` | `psasp_short_circuit` | 四种故障、母线和线路任意百分比位置、过渡电阻、多运行方式批量 | 短路电流计算表.xlsx、短路电流分布图.svg |
| `scnative` | `psasp_sc_native` | 本机确认后调用 `PSASP_SC_EXE` 指定的短路程序，只留原始文件 | `native-sc/`、`native-sc-run.json` |
| `scimport` | `psasp_sc_import` | 按映射导入原生短路报表（CSV 或 Excel） | 导入行及问题清单 |
| `sccompare` | `psasp_sc_compare` | 独立计算与原生结果逐项对比，给出偏差和可能来源 | 对比表 |
| `setting` | `psasp_setting` | 整定、灵敏度和配合校验、修正、全部交付文件 | 见第五节 |
| `simulate` | `psasp_simulate` | 准稳态保护动作时序，含重合闸和后加速 | 保护动作时序.xlsx、故障位置图.svg |

`shortcircuit` 选项：`modes`、`types`（3ph、2ph、1ph、2phg）、`buses`（默认全部）、`lines`（{线路: [位置%]}）、`positions`（对全部线路）、`zf_ohm`（数值或列表）、`prefault_v`、`include_charging`、`voltages`。故障位置也可写成 `L1@50%`。

`setting` 选项：`coefficients`（覆盖任一整定系数）、`criteria`（覆盖灵敏度判据）、`modes`、`scan_step`（保护范围扫描步长，默认 0.05）、`protections`（只算部分保护）、`adaptive`（按运行方式给出Ⅰ段自适应定值）、`directional`（判断是否需要方向元件）、`reclose_all`（为所选线路保护启用重合闸计算，默认关闭）、`hand_buses`（手算的母线）、`compare_run`（`sccompare` 运行目录）、`powerflow_run`（已核对的潮流运行目录）、`short_circuit`（短路汇总表的选项）。

## 三、短路计算方法

- 正、负、零序节点导纳矩阵求逆得节点阻抗矩阵，故障点按对称分量法求序电流，再求各母线序电压、各支路序电流和相电流。
- 变压器零序通路按接线组别和中性点接地方式确定：YNd 在高压侧接地，Dyn 在低压侧接地，YNyn 两侧均接地时串联，中性点经电阻时计 3Zn。
- 计及变压器钟点数引起的正、负序相移，Dy 变压器另一侧两相短路的相电流分布（1:1:2）按相移计算。
- 线路故障点在副本中插入临时节点，原模型不变。没有零序通路时单相接地电流为零，结果中 `zero_path` 为 false。
- 故障前电压统一取 `prefault_v`，忽略负荷电流，可选计入线路充电。各电压等级取平均额定电压为基准。

## 四、整定与校验规则

所有系数和判据都可配置，交付文件逐项写明取值、常用范围和来源（默认或用户指定）。下列为程序默认值，所引规程与项目适用性需逐项核实。本线末端灵敏系数 20 km 以下不小于 1.5、20～50 km 不小于 1.4、50 km 以上不小于 1.3（电流Ⅱ段、零序Ⅱ段、距离Ⅱ段，“以下”含本数）；零序Ⅰ段可靠系数不小于 1.3；零序最末段一次值不大于 300 A；时间级差宜 0.3 s、不小于 0.2 s；重合闸后加速带 0.1 s。标注“教材”的系数为教材常用值，交付前仍须按调度部门原则核对。

- 环网和平行双回线：上下级关系出现环路时，优先在两回平行线之间打开，同等条件依次按模型电源所在端、保护编号选取，作为不配合点写入配合校验（DL/T 584-2017 5.3.2 c、e）。也可用 `downstream` 指定上下级。
- 弱馈侧：本侧无电源、末端故障时几乎无电流的保护，电流Ⅰ段不整定并说明；每种方式分别检查，对本侧无电流的故障按对侧断路器先跳、距断口 0.1% 处进行相继动作校核（DL/T 584-2017 7.1.6），交付文件标注“相继动作”。

- 电流Ⅰ段：Iset1 = Krel1 × 本线末端最大三相短路电流。扫描线路各点求最小保护范围（最小方式两相短路）和最大保护范围（最大方式三相短路），最小范围不足 15% 判为死区，最大范围达到 100% 判为越级风险。
- 电流Ⅱ段：与下级Ⅰ段配合，下级为变压器时保留对侧短路约束，三绕组比较中、低压侧的控制值。按本线末端最小两相短路校验，判据随线路长度分档。灵敏度不足时改与下级Ⅱ段配合并延长时限，记录修正前后定值。仍不满足时保留不通过结论并给出建议。
- 电流Ⅲ段：Iset3 = Krel3 × Kss / Kre × IL.max，时限按阶梯原则。分别校验近后备和远后备灵敏度。
- 零序电流保护：用单相接地和两相接地的 3I0 整定，最末段不大于 `i0_last_max_a`（300 A）。无零序通路的线路跳过并说明。有零序互感时，零序Ⅰ段还躲过另一回线一侧断开时断口处接地故障和检修线路两端接地的情况（DL/T 584-2017 7.2.1.4）。
- 距离保护：Ⅰ段 Krel1 × ZL；Ⅱ段计及短路计算得到的最小分支系数，与下级Ⅰ段配合或躲变压器低压侧；Ⅲ段躲最小负荷阻抗并按灵敏角修正，远后备用最大分支系数。给出零序补偿系数。二次值按 CT/PT 变比换算，缺 PT 时按额定电压/0.1 kV 并注明。各段按 DL/T 584-2017 7.1.8 标出是否经振荡闭锁（35 kV 及以下、单侧电源、Ⅰ段大于 0.5 s、Ⅱ段大于 1.0 s、Ⅲ段大于 1.5 s 时不经）。
- 变压器保护：纵差最小动作电流、比率制动、差动速断和二次谐波制动；复压过流的电流、低电压、负序电压和两级时限；中性点直接接地时的零序过流，经间隙接地时的间隙保护。
- 自动重合闸：判断单侧或双侧电源，按去游离和裕度时间确定重合时间，双侧电源计及对侧Ⅱ段时限，重合于永久故障时后加速。
- 母线差动、线路纵联差动、方向元件需求和自适应整定按第二节选项启用。
- 配合校验：上下级Ⅱ段定值与时间级差、末段定值与时间级差、线路与变压器后备配合。

## 五、交付文件

`setting` 在本次运行目录生成：

| 文件 | 内容 |
| --- | --- |
| 电网原始参数表.xlsx | 全部设备参数、运行方式、保护配置和假设 |
| 短路电流计算表.xlsx | 各故障点、各运行方式的电流、序分量和支路电流 |
| 继电保护整定计算.xlsx | 保留公式和单元格引用，系数集中在“整定系数”表，另列程序计算值和相对偏差 |
| 保护定值单.xlsx | 一次值、二次值、动作时间、CT 变比 |
| 灵敏度及配合校验.xlsx | 每项校验的计算值、要求和结论，定值修正和取值工况 |
| 整定计算书.docx | 依据、公式、代入、结果、校验 |
| 定值编制说明.docx | 依据、运行方式、适用范围、系数来源、假设和定值汇总 |
| 计算复核报告.docx | 典型故障点手算过程、辐射网串联阻抗互校、与原生结果的对比 |
| 保护配合曲线.svg、保护配置图.svg | 阶梯时限特性和保护安装位置 |
| 潮流计算结果.xlsx | 仅在提供 `powerflow_run` 时生成 |

Word 文件为宋体、黑色字体，可直接在 Word 中改格式。定值单、计算书和 Excel 读的是同一份整定结果。

### 异常定位与图表读法

`failed` 保留原始顺序。`findings` 只合并同一保护的电流Ⅰ段最小保护范围与死区重复提示，`records` 从 1 编号。`actual` 和 `threshold` 保存计算与比较时的精度，`margin` 为有方向的裕度，负值不满足判据。详见[两套合成算例复核](../../../docs/relay-audit.md)。

- 阻抗和电流的变比按相同量纲换算。例如 `110 kV/100 V` 为 1100，`0.6 kA/5 A` 为 120。未标单位的两端使用相同单位。
- 平行线零序保护有方向复核页时，先核对控制故障。仅正向的候选值不写回原定值。对侧先跳后失电的点记为 `DEENERGIZED`。
- 图中的电流段按各自标明的方式展示最大连续范围。相电流用三相、零序用单相接地。判定最小保护范围时相电流用两相。配合曲线不能替代最小方式核验。距离段按正序阻抗折算，未模拟阻抗元件特性。沿线路每隔 `scan_step` 采样，从保护端 0.1% 开始，检查末端并二分细化首次检测到的失配边界。离散扫描可能漏掉采样点之间的窄间隙。
- 选取部分保护导出仍计算必要的关联保护。校验表记录配合对象、未整定和不配合点。Excel 公式复算已选工况的定值，改变电网参数后要重新计算故障和控制工况。

## 六、原生短路计算与对比

PSASP 的短路计算（SC）与潮流计算（LF）是独立模块，不同版本的程序名、输入卡和报表格式不同，本工具未在 7.4.1 实机核对。所以：

1. 在可信主机设置 `PSASP_SC_EXE` 指向已授权安装目录中的短路计算程序，可加 `PSASP_SC_SHA256` 固定摘要。
2. 由本人在独立终端运行 `python scripts/approve.py scnative Job/Temp --root "$HOME/PSASP-Work"`，再执行 `python scripts/pf.py scnative Job/Temp --root "$HOME/PSASP-Work" --confirm`。默认复制 LF.L*、ST.L*、SC.L* 和 SC.DAT，可用 `inputs` 指定文件名。
3. 运行前复核程序和复制后输入的摘要。程序删除或改写输入卡、出现失败或许可提示时停止。缺少完成标志时返回 `ok=false`，未核实数值始终保留 `verified=false`。程序生成的新文件原样保存在 `native-sc/`，不解析数值。
4. 在原软件中把短路结果导出成表格，用 `scimport` 导入。映射示例：

```json
{
  "header_row": 1,
  "columns": {"location": "故障母线", "type": "故障类型", "fault_ka": "短路电流(kA)", "i3i0_ka": "3I0(kA)", "mode": "方式"},
  "units": {"current": "kA"},
  "type_map": {"三相短路": "3ph", "两相短路": "2ph", "单相接地": "1ph", "两相接地": "2phg"},
  "location_map": {"北站": "B1"}
}
```

5. 用 `sccompare` 对比：`python scripts/pf.py sccompare runs/shortcircuit-xxxx --other runs/scimport-yyyy --root "$HOME/PSASP-Work" --json '{"tolerance": 0.05}'`。偏差超出时给出可能来源（故障前电压、基准电压、负荷、零序参数、单位）。把对比运行目录传给 `setting` 的 `compare_run`，复核报告会收录对比表。

### 读表和复核范围

- 短路表须显式指定 `units.current`，取 `A`、`kA` 或 `pu`。使用 `pu` 时，`units.base_mva` 和 `kv_base` 列都须为正。位置和类型必填，电流用 `fault_ka`，或同时映射 `ia_ka`、`ib_ka`、`ic_ka` 后取最大相电流幅值。多工作表请指定 `sheet`。文本可用 `encoding` 指定编码。
- 请在副本中将需要导入的公式结果另存为数值。映射字段中的空白、公式或无效值进入 `problems`，包含原表行号。实际的 0 保留。若整表没有有效行，停止导入。模型表要求字面值，拒绝公式和错误单元格。
- 比较范围为导入表中的金属性故障，数值项逐列核对。没有运行方式时仅在唯一匹配时自动关联。重复键拒绝核对，未匹配点进入 `missing`，问题行或缺项使 `ok=false`。报告分别给出已匹配的故障点数 `matched_fault_count` 和未抽查的独立计算点数 `unchecked_theory_count`，`passed` 与 `failed` 统计已核对的数值项。
- 同一份整定报告要求 `compare_run` 关联的规范化模型摘要、运行方式范围、故障前电压和充电设置与本次整定相符。原生导出表摘要只能标识文件，请另行核对 PSASP 作业身份和单位。旧版本的封存结果保留在原目录，升级后请用同版本重建所需记录。
- `setting` 的短路汇总继承选定运行方式和故障前电压，手算取所选方式中的前两种。未整定的设备与段别列在校验表和计算书中。只剩参考项、未整定、手算失败或数值校验失败时，整体不报通过。无从判别支路方向时，结果表相应单元格留空。
- 批量短路结果里的 `requested`、`completed` 和 `skipped_fault_count` 统计故障组合。因停运、失电跳过的位置在 `skipped` 中列明。全部跳过时返回 `ok=false`。动作模拟达到步数上限仍无法确认隔离时，`cleared_s` 为空。


## 七、候选 PSASP 卡片

`model --json '{"write_cards": true}'` 按公开字段表写出 LF.L0、LF.L1、LF.L2、LF.L3、LF.L5、LF.L6 和 ST.L2、ST.L3、ST.L5，并用本工具的 LF 读取检查数量、编号和拓扑。同一对母线之间的平行支路按 1、2、3… 编回路号。零序互感未写入卡片（互感卡格式未核实），三绕组变压器按星形点和三个绕组支路写入，返回的 `omitted` 列出这些项。LF.L3 分接头字段、LF.L5 机组控制方式代码、ST 卡列位置未在 7.4.1 核对，返回的 `unverified_fields` 列出这些项。导入原软件前请在现场打开、核对并重新计算。

## 八、保护动作仿真

`simulate` 每一步按已断开的断路器重新求解短路，比较各保护的测量电流、3I0 和测量阻抗（姆欧圆），取最先动作的保护跳闸，再算下一步，直至故障切除。距离元件只取故障相回路（单相接地取故障相接地回路，两相接地取相间及两个故障相接地回路）。方向判别对不对称故障用负序（零序电流元件用零序），对三相故障用正序电流与故障前电压。电流小于 0.01 kA 的保护不启动。母线故障只跳与该母线相连的元件判为有选择性；没有保护动作、故障未切除时 `isolated` 为 false，`ok` 也为 false。配置了重合闸的线路按整定时间重合，永久故障由后加速切除，瞬时故障重合成功。结果给出每个事件的动作时序、切除时间、跳闸元件和是否有选择性。这是准稳态时序推演，不含电磁暂态、CT 饱和和断路器失灵。

## 九、适用边界

结果限于给定参数和模型。独立计算不能代替 PSASP 原生结果，也不能直接用于实际电网调度或保护定值下发。合成数据的测试与实机验证分开记录，实机验证见[验证说明](../../../docs/verification.md)。
