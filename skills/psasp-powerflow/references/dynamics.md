# 检查 PSASP 已有的暂态和小干扰结果

先从 PSASP 保存同一方案、同一次作业的文件，复制时保留原始时间。工具只读这份副本，不运行程序、不生成波形或特征值。目录下只有一组记录时会自动选择，同时有两组时请用 `kind` 明确指定。

```powershell
python scripts/pf.py dynamics Job/Temp --root "$HOME/PSASP-Work"
python scripts/pf.py dynamics Job/Temp --root "$HOME/PSASP-Work" --options read-sst.json
```

首次检查只读结构和时间，记录 `cal_code_raw`、`records`、`snapshot` 和文件摘要。`status=structure-only` 时不会导出 CSV 或判定稳定性，`ok` 仅说明这次检查通过。需要导出时，先根据本机同版本帮助和原生报表核实成功码、字段顺序、单位、作业名和时间。在工作区保存对应的 JSON，再把 `confirmed` 设为 `true`。下方的 1 仅示意成功码位置，不是预设的厂商返回值。请用本机已知成功作业的码值核对，不能直接把待查文件首行当成成功码。

暂态文件用以下配置。

```json
{"kind":"st","confirmed":false,"success_code":1}
```

小干扰文件的 `read-sst.json` 可按此填写。

```json
{
  "kind":"sst",
  "confirmed":false,
  "success_code":1,
  "eigenvalue_unit":"1/s",
  "min_damping_ratio":0.05
}
```

可加 `expected_snapshot`，值取首次检查的 `snapshot`，用于确认两次所见文件内容和修改时间相同。已核对归档时间时可调整 `max_age_hours`，默认 168。导出写入本次运行目录的 `dynamics.csv`，不会覆盖同名文件。

## 文件要求

字段顺序参考 [PyPSASP 的结果字段表](https://github.com/liu2bao/PyPSASP/blob/master/PyPSASP/constants/const.py#L636-L674)，仅识别下表中的文本布局。按非空行计数，逗号分隔，允许行尾一个逗号。UTF-8 失败时尝试 GB18030，数值可用 D 指数。两类 CAL 首行各一列，为原始状态码，次行按本机当地时间读取日期和时刻，可写 YYYYMMDD、YYYY-MM-DD、YYYY/MM/DD 及 HHMMSS、HH:MM:SS。

| 结果组 | 状态文件 | 记录文件 |
| --- | --- | --- |
| st | ST.CAL 共 5 行，分别为 1、2、2、7、3 列。末行另存为 st_status_raw | STANA.DAT 每条 9 列，依次为时间、组、最大角机组标识、最小角机组标识、角度字段、最低电压母线标识、电压字段、最低转速机组标识、转速字段 |
| sst | SST.CAL 共 4 行，分别为 1、2、9、2 列 | SST.EG1 每条 4 列，依次为正整数序号、实部、虚部、机电回路相关比字段。序号不能重复 |

同一组的两个结果文件写入时间相差超过五分钟、CAL 内部时间与其写入时间相差超过五分钟、结果超出时效或时间超前超过一分钟，均停止。若同目录有识别到的非空 ST 输入、LF 输入、LF.CAL、LF.LP1 或小干扰的 SSTLIN.CAL，还检查结果不早于这些文件。缺少可比对的前置文件会发出警告。即使时间吻合，也需要人工核对作业身份。每个文件至多 48 MiB，所查文件合计至多 160 MiB，结果记录至多 20 万条。

## 如何读导出表

暂态记录保留原始量和标识，要求同组时间严格递增。角度、电压、转速的单位不自动换算。原始状态字段不直接翻译成稳定或失稳。STANA.DAT 只代表文件中已有的分析记录，无法由此还原完整时域曲线。

小干扰仅接受连续时间特征值，实部按每秒，虚部按 rad/s。若文件中虚部已经是 Hz，或只有离散时间特征值，请停止。对已核对的连续时间特征值 λ = σ + jω，振荡频率取 |ω| / (2π)，[阻尼比](https://www.mathworks.com/help/ident/ref/dynamicsystem.damp.html)取 −σ / √(σ² + ω²)。零特征值的阻尼比留空。第四列原值保留，不判断参与程度。

实部严格大于零单列在 `positive_real`。实部非正且虚部非零时，阻尼比严格小于 `min_damping_ratio` 的记录列在 `low_damping`。默认 0.05 表示 5%，属于可调整的筛查阈值。摘要提供计数和前 20 个序号，完整标记见 CSV。共轭记录按原文件分行计数。提示仅覆盖文件中的记录，不能证明结果完整或系统整体稳定。
