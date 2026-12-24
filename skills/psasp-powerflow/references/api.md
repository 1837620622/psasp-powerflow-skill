# Python 接口与跨软件结果比对

在已安装的技能目录或发行包的 `skills/psasp-powerflow` 目录执行。`pfkit.service.Service` 与 CLI、MCP 共用同一组检查。传给 `Service` 的是本机工作区，后续文件路径均相对于它。软件只能从可信的本机安装位置启动。不要把外来工程加入 `sys.path`。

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

### PSASP 7.4.1

第一次在 Windows 上先按[实机步骤](field.md)绑定程序。`discover` 只读，不启动 EXE。`doctor` 中 `capabilities.engine.adjacent_dll_versions` 只列出程序同目录能识别的部分相关 DLL，不加载文件，也不据此认定缺少必需组件。安装版本与项目来源分别核实。若主程序和引擎的已知主、次或补丁版本相互冲突，先确认安装。版本第四段构建号可分别记录。

经授权执行时，下面的函数只调用本机 PSASP。第一次可以省略 `profile` 保留原始单位，按[协议说明](protocol.md)完成校准后再传入工作区内的 `profile.json`。交互式窗口未准备好时可关闭截图，记录中会标出该选择。

```python
def run_psasp(job, *, authorized=False, profile=None, capture=True):
    run = svc.call("fieldtest", job, profile=profile, confirm=authorized,
                   options={"capture": capture, "timeout": 180})
    print(run["run"], run["errors"])
    if not run["ok"] or not run["native_tested"]:
        raise RuntimeError(f"检查 {run['run']}/support.zip")
    if not svc.call("verify", run["run"])["ok"]:
        raise RuntimeError("现场记录有变化")
    return run
```

### PowSyBl

在运行 MCP 的同一个 Python 环境安装 `pypowsybl==1.16.1`。只有明确要运行 PowSyBl 时才调用此接口。用户指定网络时传入已核实的 XIIDM 文件，不能把 LF 输入当作 XIIDM。只有刻意选择内置 IEEE 14 进行独立测试时才省略文件名。

```python
def run_xiidm(network, *, authorized=False):
    return svc.call("bridge", network, engine="powsybl", confirm=authorized,
                    options={"method": "ac", "checks": True, "nad": True})
```

`validation.native_valid`、`converged`、越限数量和缺少限值的数量需分别查看。已收敛仍可存在数据异常。需要单线图时在选项里增加 `containers`，使用本次返回的 `voltage_level_ids` 或 `substation_ids`。详见[原生计算和出图](bridges.md)。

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

MCP 调用 `psasp_compare(left, right, mapping)`，或 Python 调用 `svc.call("diff", left, other=right, options=mapping)`。不提供映射时仍按原方式比较两份 PSASP 结果。读取 `measurements.csv` 的两侧原值、差值、容差、端点交换标记和 `exceeds`。`changed` 是超出容差的字段数，`unmapped_psasp_buses` 和 `unmapped_psasp_branches` 表示未覆盖的范围。零差异仅适用于已比对的量，不能据此认定整个模型等价。
