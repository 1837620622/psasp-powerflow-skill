# 从输入卡独立复算交流潮流

cards 直接读取输入，不借用 LF.LP* 的电压或功率。可以在原生结果清空后从完好的输入建立静态模型，也可以与 [原生结果](native.md) 比较。该方式会单独求解，来源标记为 independent-ac。即使两个结果很接近，也只能说明此算例在所选模型和精度下相符。

从 assets/cards-profile.json 复制配置到工作区。模板默认关闭。用同一套已知作业对照界面和输入卡，确认下表的每一项，填入 generator_modes 和 load_modes 后再设 confirmed 为 true。模式代码必须来自实际安装。不能靠数字顺序推断平衡机。

| 字段 | 含义 |
| --- | --- |
| base_mva、power | 输入中的容量基准。功率为 pu 或 MW，前者乘系统基准换成 MW、Mvar |
| voltage、angle | 机端电压为 pu 或 kV，机组角和变压器移相角共用 deg 或 rad |
| impedance、charging | 本适配只接受系统基准 pu 阻抗和 half_pu 单端充电电纳 |
| tap_side | 分接比和移相定义所在侧。i 维持原方向，j 交换计算起止端，角度正号以分接侧为准 |
| generator_layout | pg4 表示第 3 列为控制码、第 4 列为 Pg。pg5 表示第 4 列为控制码、第 5 列为 Pg |
| generator_modes | 模式码字符串对应 SLACK、PV 或 PQ 的字典。只接受本地电压控制或给定 P、Q |
| load_modes | 已确认是恒功率负荷的模式码字符串数组。不能加入 ZIP、电压关联或调节负荷的代码 |
| shunt_mode | 默认 reject。仅在确认同端点线路以串联阻抗表示接地支路时选 series_z |
| expected_case、expected_input_hash | 可选，核对指定作业名和输入摘要 |
| vmin、vmax | 全部实体母线的统一告警限值，默认 0.9 和 1.1 pu |

合成测试中人为指定 70 表示平衡机、71 表示 PV、72 表示恒功率负荷，对应片段为 `"generator_modes":{"70":"SLACK","71":"PV"},"load_modes":["72"]`。这三个数字仅用于测试，不可照填到真实工程。

```bash
python scripts/pf.py cards Temp --root work --profile cards-profile.json --render
python scripts/pf.py import Temp --root work --profile native-profile.json
python scripts/pf.py diff runs/CARDS_RUN --root work --other runs/IMPORT_RUN
```

把最后一行的运行目录换成前两条命令返回的 run。cards 生成 case.json、result.json 和封存清单。先比较 case.json 的 provenance.input_hash 与原生 result.json 的 input_hash。独立 result.json 的 input_hash 对应转换后的模型。检查起止端、平衡机角度基准和量纲后再看数值偏差。

## 适用范围

沿用 [Temp 文本约定](native.md)，下文列号都从 1 开始。LF.L0 首行第 4 至 6 列为直流、发电机、负荷记录数量。第 7、8 列及次行第 7、8 列须缺省或为零。不接受非空 LF.L7 或直流卡。仅处理 2 到 500 个等值节点的单连通系统，要求一个平衡节点。投运标志仅接受 1 和 0。

- LF.L2 第 5 至 7 列为 R、X、单端 B。线路总 B 取两倍。第 9 列控制标志须为空或零。并联阻抗需同端点且 B 为零，以 1/(R+jX) 换算导纳。独立模型未采用线路额定电流，线路负载率留空。
- LF.L3 第 5 至 7 列为 R、X、固定变比。第 8、9、11 列有非零励磁或控制量时停止。第 17、18 列若存在，按移相角、额定 MVA 处理。只支持已折算到系统基准的支路。负编号星点需有三个不同实体端点。零阻抗臂不自动替换。
- LF.L5 第 2 列为母线，控制码和 Pg 位置由布局决定。从 Pg 起依次为 Pg、Qg、V0、角度、Qmax、Qmin。PV 必须给明确无功上下限，平衡机可省略整对限值。给定 PQ 不读取电压目标。同母线多机和远方控制不支持。
- LF.L6 第 2 至 6 列为母线、负荷编号、控制码、Pl、Ql。同一母线的不同负荷按功率累加。重复标识会停止。

只在上述静态模型足以代表完整作业时启用。程序不能识别未列出的所有尾部扩展字段。若控制码定义、励磁、区域联络交换、自定义模型、变比分接侧或单位有疑问，请保留原始输入，改用原生计算或人工核对。
