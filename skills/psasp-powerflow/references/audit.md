# 对照导出表

只选一份同版本已核实的 PSASP 导入或原生计算结果作为基准，记下来源。比较之前核实时间、工况、系统基准、ID、方向和单位。已有可用结果的目录应有 `result.json`、`manifest.json`。在工作区创建 `mapping.json`，按实际标题逐项填写。

```json
{
  "table": "buses",
  "key": "id",
  "sheet": "潮流母线",
  "header": 2,
  "id_column": "节点编号",
  "columns": {"vm": "电压百分值", "deg": "相角"},
  "scale": {"vm": 0.01},
  "decimals": {"vm": 2, "deg": 3},
  "atol": 0.00001
}
```

```bash
python scripts/pf.py audit runs/RUN --root "$HOME/PSASP-Work" --other exported.xlsx --options mapping.json
python scripts/pf.py diff runs/RUN --root "$HOME/PSASP-Work" --other runs/RUN2
```

- 必须填写非空的 `columns`，左边是基准字段，右边是导出表头。缺少映射会直接报错并列出可选字段。上例只核对电压和相角。若要排查功率清零，还要按实际标题加入 `pg`、`qg`、`pd`、`qd`，支路表单独核对。
- `unchecked_columns` 按表头顺序列出未选中、与基准数值字段同名的列，忽略英文大小写，保留原表头。编号、端点、回路号和基准全空的字段不在其中。自定义标题和中文别名需要手动核对，列表为空也不能证明整份报表正确。
- CSV、TSV 或单工作表 XLSX 可省略 sheet。header 从 1 起，key 可用唯一 id 或 name。母线可选 vm、deg、kv、pd、qd、pg、qg。支路选 branches，使用 pi、qi、pj、qj、loss、load_pct。空值、公式、重复和遗漏会影响判定。源表的原始百分比数值若已为 1.02，省略 0.01 换算。
- 导出数值乘 scale 后比较。容差取 atol 和末位半单位乘换算系数绝对值的较大者。只在表的输出精度明确时指定 decimals。换算与差值按读取到的十进制数字计算，恰好达到容差时通过，不再额外放宽。差异行中的 expected_decimal、observed_decimal 保留换算后的十进制值，便于核对末位。Excel 已丢失的精度无法从文件中恢复。
- MATCH 表示本次映射字段通过。EMPTY 表示缺少有效数据。ALL_ZERO、ZERO_COLUMN、PARTIAL_ZERO 分别提示全表所选量、某整列或部分值出现异常零。MISMATCH 包括缺项和其他差异。检查 summary.json 与存在时的 issues.csv。核对状态不能直接推出软件故障。
- diff 对比两个封存结果。先按编号匹配。同编号支路的元件类型、回路号或端点冲突时停止对照，并联支路也须对应同一母线。若原生支路编号随端点互换而改变，只有元件类型、回路号一致且反向编号未被占用时，才配对并对调两端量，按流入支路为正的定义比较，不取绝对值。相角参考不一致时应先处理基准。
- 两份 PSASP 结果的 `diff` 使用按字段的绝对容差，`vm` 默认为 1e-9，其余字段默认为 1e-6，单位与各字段一致。差值绝对值等于阈值时通过，记录增删、单侧缺值仍报差异。compared 统计双方都有数值的字段对数。两份结果都为空或只有缺值时停止，不将其判为一致。反向支路按左侧端点定义应用容差。`fieldtest` 对照基准时沿用这些默认值。
- 如需调整，在工作区保存 `diff-options.json`，内容例如 `{"atol":{"vm":1e-8,"pi":0}}`。上面的 `diff` 命令附加 `--options diff-options.json` 即可。未指定的字段沿用默认值，0 表示严格比较。返回的 `atol` 列出所有实际使用的阈值。导出表核对 `audit` 仍接收单个数值作为 `atol`。`diff` 返回 `ok`：`changed == 0` 时为 true，CLI 退出码 0；存在超出容差的差异时为 false，退出码 2。

对关闭并复制后的数据库，可运行 `database db --root "$HOME/PSASP-Work"`，只读取固定行布局的 MYD 候选表。支持 cdb_bus、cdb_acline、cdb_trans_2w、cdb_generat、cdb_load。核对行数、名称、标称电压、单位和本机报表后方可引用。跳过未知表，不能据此判断最后一次潮流结果。任何原始数据库、现场截图、业务文件和运行输出都应留在受控工作区。

随包 assets/options/audit.json 对应 results.xlsx 的 Buses 工作表，audit-csv.json 对应 buses.csv。虚拟星点没有额定电压、两侧 kV 也为空时，该单元格会列入 excluded_virtual_kv 并从应核项数中扣除。若导出文件给它写入了 0 或任意实数则告警。CLI 正常完成返回 0，参数或运行失败返回 1，核对不通过返回 2。读取 JSON 中的 status 和 issues 判断原因。

## 文本表乱码

先 `encoding 导出.csv` 查看编码、BOM 和换行，文件位于工作区内。若可确定软件导出的 CSV 或 TSV 为 GBK，可在映射文件中增加 `"encoding":"cp936"`。已有 BOM 与指定值冲突会报错。不要给 XLSX 指定文本编码。详见[字符集说明](field.md)。
