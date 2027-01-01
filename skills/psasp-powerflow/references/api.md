# Python 接口与跨软件结果比对

在已安装的技能目录或发行包的 `skills/psasp-powerflow` 目录执行。`pfkit.service.Service` 与 CLI、MCP 共用同一组检查。传给 `Service` 的是技能目录以外的本机绝对工作区路径，后续文件路径均相对于它。下文默认使用 `$HOME/PSASP-Work`，自定义过 `PSASP_WORKSPACE` 时请同步替换。软件只能从可信的本机安装位置启动。不要把外来工程加入 `sys.path`。

```python
from pathlib import Path
import os
import sys

sys.path.insert(0, str(Path("scripts").resolve(strict=True)))
from pfkit.service import Service

svc = Service(os.environ.get("PSASP_WORKSPACE") or Path.home() / "PSASP-Work")
info = svc.call("doctor")
print(info["version"], info["capabilities"], info["binding"])
print(svc.call("discover")["warnings"])
print(svc.call("encoding", "Job/Temp/LF.L1"))
inspection = svc.call("detect", "Job")
print(inspection["candidates"], inspection["warnings"], inspection["issues"])
```

有封存记录的操作会返回 `run`，例如 `runs/snapshot-a1b2c3d4e5f6`。操作名后面是 12 位随机十六进制标识。请保存返回路径。查找最近一轮时，按 `manifest.json` 中的 `utc` 比较封存时间。旧版带日期的目录仍可按原路径核验和分页读取。

### 从任务描述进入

代码直接传用户原话即可，路径可省略。有明确的工作区相对路径时建议同时提供，尤其是同一工作区存有多份作业时。

```python
plan = svc.call("route", "Job", options={"request": "潮流不收敛，别重算，先看看最后一次失配"})
print(plan.get("inspection"), plan["needs"])
for step in plan["steps"]:
    print(step["tool"], step["arguments"], step["requires_confirmation"])
```

通过 MCP 可传 `psasp_route(request="做线路 N-1，先只生成计划", path="Job")`。旧的固定 `task` 仍可单独使用。新入口按关键词、否定语句和文件证据选择工具。空项目会提示提供作业，多个作业不会自动选最新一个。工作区自动定位覆盖根目录、一级工程及其 Temp，不扫描已生成的 runs。更深的目录请显式给出。此处只执行只读预查，返回的后续步骤由宿主按参数及权限继续处理。调用时使用正确 JSON 类型，参数名拼写错误与字符串形式的布尔值会被拒绝。

### 诊断、导出核对和结果分页

`temp` 对应 `psasp_temp`，检查时效、收敛及卡片完整性。`diagnose` 对应 `psasp_diagnose`，排查孤岛、零阻抗和异常全零等问题。两个接口均接受 `max_age_hours`，默认 168。只读诊断会提示归档超期，其他检查继续。这个参数不放宽导入、校准和原生计算的时效要求。

```python
print(svc.call("temp", "Job/Temp", options={"max_age_hours": 168}))
print(svc.call("diagnose", "Job/Temp"))
```

把下面的 `runs/BASE` 换成已核实单位、方向和作业的封存结果目录。示例假设 `export.csv` 有同名的母线编号、电压和功率列。使用 `psasp_audit_export(run, exported, mapping)` 时，`mapping` 与 Python 的 `options` 相同。

```python
mapping = {"table": "buses", "key": "id",
           "columns": {k: k for k in ("vm", "pg", "qg", "pd", "qd")}}
report = svc.call("audit", "runs/BASE", other="export.csv", options=mapping)
print(report["status"], report["unchecked_columns"])
```

`columns` 必须明确填写，字段名对应实际表头。`MATCH` 仅适用于已映射字段。`unchecked_columns` 提示同名未核对的数值列，自定义表头请逐项确认。缺少基准值会标记 `REFERENCE_MISSING`，不能把缺失值填成 0。详见[导出表核对](audit.md)。

对照两份 PSASP 结果时，`atol` 可按字段覆盖绝对容差。`vm` 默认 1e-9，其余字段默认 1e-6。返回值会列出实际使用的阈值。MCP 调用 `psasp_compare(left, right, atol={"vm": 1e-8})`，第三个位置参数留给跨引擎映射。

```python
diff = svc.call("diff", "runs/BASE", other="runs/NEXT", options={"atol": {"vm": 1e-8}})
print(diff["changed"], diff["atol"])
offset = 0
while offset is not None:
    page = svc.page(diff["run"], "differences", offset=offset, limit=50)
    for row in page["rows"]:
        print(row)
    offset = page["next_offset"]
```

摘要列表超过 20 条时，查看 `truncated`、`truncated_tables` 和相应的 `*_total`。有 `run` 的结果可以用 `psasp_read_page(run, table, offset, limit)` 逐页读取。只接受通过校验的本版运行目录和 `summary.json` 或 `result.json` 内的顶层列表名。`offset` 从 0 开始，每页 1 至 100 条，返回 `next_offset=null` 时结束。

### 本机计算的单次确认

`native`、`batch`、`fieldtest`、`scnative` 和 `bridge` 都要求操作者在本机终端用 `scripts/approve.py` 复核输入和引擎。请按[单次确认](consent.md)使用同一个解释器、工作区、账户和选项。确认成功后 180 秒内调用一次，使用后失效。`confirm=True` 只表示调用意图，无法代替本机确认。下文 `python` 指当前虚拟环境的解释器。

### PSASP 7.4.1

双工况可先调用 psasp_collect_drawings(max_temp="大负荷/Temp", min_temp="小负荷/Temp", check_only=true) 核对两套已保存结果，再传同样的目录与新建的两条原图路径执行收图。完整入口见[双工况核对](native.md#双工况核对)。

第一次在 Windows 上先按[实机步骤](field.md)绑定程序。`discover` 只读，不启动 EXE。`doctor` 中 `capabilities.engine.adjacent_dll_versions` 只列出程序同目录能识别的部分相关 DLL，不加载文件，也不据此认定缺少必需组件。安装版本与项目来源分别核实。若主程序和引擎的已知主、次或补丁版本相互冲突，先确认安装。版本第四段构建号可分别记录。

以下示例不截图，未传 `profile` 时保留原始单位。把 `{"capture":false,"timeout":180}` 保存到工作区里的 `field.json`。在技能目录由本人单独执行这条确认命令。

```powershell
python scripts/approve.py fieldtest Job/Temp --root "$HOME/PSASP-Work" --options field.json
```

确认通过后再调用以下代码。需要使用校准单位时，先按[协议说明](protocol.md)核实 `profile.json`，确认命令加 `--profile profile.json`，Python 调用同步传入 `profile="profile.json"`。

```python
run = svc.call("fieldtest", "Job/Temp", confirm=True, options={"capture": False, "timeout": 180})
if not run["ok"] or not run["native_tested"]:
    raise RuntimeError(f"检查 {run['run']}/support.zip")
if not svc.call("verify", run["run"])["ok"]:
    raise RuntimeError("现场记录有变化")
```

### PowSyBl

在相同的 Python 环境安装 `pypowsybl==1.16.1`。明确选择 PowSyBl 后再调用。用户指定网络时传入已核实的 XIIDM 文件，不能把 LF 输入当作 XIIDM。只有明确选择内置 IEEE 14 独立测试时才省略文件名。

将 `{"method":"ac","checks":true,"nad":true}` 保存到工作区的 `bridge.json`，由本人在技能目录确认。

```bash
python scripts/approve.py bridge grid.xiidm --engine powsybl --root "$HOME/PSASP-Work" --options bridge.json
```

确认通过后，用同一份输入和选项执行一次。

```python
result = svc.call("bridge", "grid.xiidm", engine="powsybl", confirm=True,
                  options={"method": "ac", "checks": True, "nad": True})
```

`validation.native_valid`、`converged`、越限数量和缺少限值的数量需分别查看。已收敛仍可存在数据异常。需要单线图时，在选项里增加 `containers`，使用本次返回的 `voltage_level_ids` 或 `substation_ids`，再为新参数重新确认。详见[原生计算和出图](bridges.md)。

### 对照 PSASP 与 PowSyBl

只有同一拓扑、时刻和工况才有对照意义。核实机组分担、调压方式、负荷特性、分接头和并联支路。左侧选经校准的 PSASP `import`、`native` 或通过完整检查的 `fieldtest` 目录，右侧选同版工具生成的 PowSyBl 交流 `bridge` 目录。填写真实编号，禁止按行号或相似名称自动配对。下面只是 `mapping.json` 的字段写法，容差按本次项目精度另定。

```json
{
  "reference": "1",
  "buses": {"1": "BUS_A", "2": "BUS_B"},
  "lines": {"L1_2_1": "LINE_AB"},
  "transformers": {},
  "tolerance": {"kV": 0.01, "deg": 0.01, "MW": 0.01, "Mvar": 0.01}
}
```

`reference` 是已映射的 PSASP 母线。按同一同步分区选至少两条母线。角度先减去各自的参考角，再处理 ±180° 边界。线路和双绕组变压器要同时映射两端，端点相反时交换两侧数值，均按母线流入支路为正。三绕组虚拟星点、未连接支路和直流结果不能直接使用该映射。

```bash
python scripts/pf.py diff runs/PSASP_RUN --other runs/POWSYBL_RUN --options mapping.json --root "$HOME/PSASP-Work"
```

MCP 调用 `psasp_compare(left, right, mapping)`，或 Python 调用 `svc.call("diff", left, other=right, options=mapping)`。跨引擎对照使用 `mapping.tolerance`，不能混用两份 PSASP 结果的 `atol`。读取 `measurements.csv` 的两侧原值、差值、容差、端点交换标记和 `exceeds`。`changed` 是超出容差的字段数，`ok` 在 `changed == 0` 时为 true（CLI 退出码 0，否则 2），`unmapped_psasp_buses` 和 `unmapped_psasp_branches` 表示未覆盖的范围。零差异仅适用于已比对的量，不能据此认定整个模型等价。

## 短路计算与继电保护整定

`protect` 工具组包含 `psasp_model`、`psasp_short_circuit`、`psasp_sc_native`、`psasp_sc_import`、`psasp_sc_compare`、`psasp_setting`、`psasp_simulate`。启动服务时设 `PSASP_MCP_PROFILE=protect`，或用 `mcp_once.py psasp_setting` 单次调用。Python 调用与 CLI 同名：

```python
model = svc.call("model", "grid.json")
sc = svc.call("shortcircuit", "grid.json", options={"positions": [15, 50, 85]})
result = svc.call("setting", "grid.json", options={"adaptive": True})
print(result["run"], result["ok"], result["files"])
```

`setting` 返回的 `settings`、`checks`、`coordination` 被截断时，用 `psasp_read_page` 按 `run` 和表名分页读取。参数格式和规则见[建模、短路与整定](protection.md)。

## 单线图美学、科研出版全栈报告、无头对齐出图与洁净交付

v2.8.0 科研与工程常用接口示例（MCP 对应 `deliver`、`audit`、`draw` 工具组）：

```python
# 1. 原生 .slg 单线图解析、坐标提取与美观排版（仅写新副本，拓扑 100% 守恒）
slg_audit = svc.call("slg", "Job/SLG_1.slg", options={"action": "inspect", "lf_folder": "Job/Temp"})
slg_pos = svc.call("slg", "Job/SLG_1.slg", options={"action": "positions"})
slg_pretty = svc.call("slg", "Job/SLG_1.slg", options={
    "action": "beautify", "output": "SLG_1_pretty.slg",
    "beautify_options": {"font_size": 12, "orthogonalize": True, "reposition_labels": True},
})

# 2. 全网功率平衡误差（含并联支路、直流损耗与虚拟星点过滤）与 GB/T 12325-2008 分压电压合格率核算
bal = svc.call("balance", "runs/NATIVE_RUN", options={"load_limit_pct": 80.0})

# 3. 科研全栈潮流报告：GB/T 7713 五号三线表 Word + 带公式 Excel + LaTeX booktabs (.tex)
#    支持双工况对比、调压/无功补偿前后对比（comparison_mode="compensation"）与 N-1 越限矩阵（n1_results）
rep = svc.call("report", options={
    "title": "220 kV 电网调压与 N-1 静态安全分析报告",
    "cases": [
        {"label": "补偿前", "run": "runs/BEFORE_RUN"},
        {"label": "补偿后", "run": "runs/AFTER_RUN"},
    ],
    "comparison_mode": "compensation",
    "n1_results": [{"outage": "L1_2_1", "run": "runs/N1_L12"}],
    "drawings": [{"path": "补偿后潮流图.svg", "caption": "PowSyBl 原生无头潮流分布图（300 DPI）"}],
    "drawing_dpi": 300,
})

# 4. 白名单洁净交付打包（零 Python/缓存/日志/隐私强拦截 + 独立解压复验工程/DB/SLG/潮流卡片/真图）
pkg = svc.call("packagedelivery", options={
    "project_dir": "Job_Clean",
    "drawings": ["最大负荷潮流分布图.emf", "最大负荷潮流分布图.png"],
    "reports": [
        "runs/REPORT_RUN/潮流计算分析报告.docx",
        "runs/REPORT_RUN/潮流计算汇总表.xlsx",
        "runs/REPORT_RUN/潮流计算三线表.tex",
    ],
    "archive_name": "交付成果包.zip",
})

# 5. 安全清理托管临时目录（先预览再执行，绝不触碰原工程/Temp/交付 ZIP）
preview = svc.call("cleanup", options={"dry_run": True})
done = svc.call("cleanup", options={"dry_run": False})

# 6. 纯交流 LF 目录 / grid.json 转为 IEC XIIDM 1.17（可选注入 .slg 真实母线几何坐标）
conv = svc.call("xiidm", "Job/Temp", options={"slg": "Job/SLG_1.slg"})
# 随后经本机单次确认运行 PowSyBl 无头潮流：启用 PSASP 原厂电压配色、中文母线名、SLG 固定布局与 300 DPI PNG 输出
# bridge(engine="powsybl", path=conv["run"] + "/network.xiidm", options={
#     "checks": True, "nad": True, "distributed_slack": False,
#     "style": "psasp", "slg_positions": conv["run"] + "/nad_positions.json",
#     "export_png": True, "png_dpi": 300, "containers": conv["substation_ids"][:2],
# })

# 7. PSASP 7.x 交直流潮流（LF.L4/LF.NL4/LF.NP4）需显式开启 allow_dc=True
acdc_check = svc.call("temp", "ACDC_Job/Temp", options={"allow_dc": True})
```

原生 `EMF` 矢量图可通过 `pfkit.deliver.render_emf_to_png(emf_bytes, dpi=300, trim_margin_px=24)`（Windows GDI+）无损转高清 PNG；PowSyBl 原生 `SVG` 可通过 `pfkit.deliver.render_svg_to_png(svg_bytes, dpi=300)`（本机无头 Edge/Chrome）无损转高清白底 PNG，均执行非白像素守恒校验，严禁任何重绘。两者单张上限都是 3200 万像素（`max_pixels = 32_000_000`）：估算像素超过上限时按比例缩小画布并降低有效 DPI，返回信息里的 `dpi`（及 `width`、`height`）和 PNG 的 `pHYs` 是实际生效值；需要 600 DPI 原生像素时应缩小图纸物理幅面或拆图导出。
