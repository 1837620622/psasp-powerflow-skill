# 调用 MATPOWER、EPRI OpenDSS 和 PowSyBl

先看 `doctor`。`configured` 只说明找到了本机文件或注册信息，检查时不会启动求解器。首次接入要用相同版本、相同参数的已知算例对照。只有明确指定外部引擎时才运行，交付时注明引擎、版本、输入摘要、收敛标志和实际输出文件。不能把外部结果当作 PSASP 作业。

下文从技能目录执行，`python` 指安装依赖的虚拟环境解释器。示例使用默认工作区，自定义过工作区时请把两条命令中的 `--root` 同时换成本机绝对路径。输入文件只用工程副本，软件安装目录须独立可信。

每次运行先由操作者在本机交互终端执行 `approve.py`，核实输入、引擎、选项和软件使用许可。按[单次确认说明](consent.md)手动完成确认，成功后在 180 秒内按相同参数执行 `pf.py`。取消、过期或输入变化时停止。`--confirm` 只表达执行意图，不能签发许可。MCP 入口 `psasp_bridge` 和 Python 接口共用同一次许可，任选一个执行入口。

MATPOWER 和 OpenDSS 的输入限 16 MB 以内的单个文本文件，优先 UTF-8，兼容 GB18030。三个引擎的超时默认都是 120 秒，允许 1 至 3600 的整数。自定义时在工作区保存 `timeout.json`，内容如 `{"timeout":300}`，确认和执行两条命令都加上 `--options timeout.json`。软件缺失、许可失败、超时或结果文件不完整时停止，保留存在的 `engine.log` 和错误说明。出现 `converged=false` 时只报告未收敛，不沿用别的作业数值。

## MATPOWER 交流潮流

本机配置 `PSASP_MATPOWER_EXE` 为 MATLAB、Octave 或 octave-cli 可执行文件的绝对路径，`PSASP_MATPOWER_ROOT` 为完整 MATPOWER 发行目录的绝对路径。以 8.1 为例，目录应包含 `lib/runpf.m`、`mptest/lib`、`mips/lib` 和 `mp-opt-model/lib`。MATLAB 需支持 `-batch`。请使用可信的本机启动环境，确保 MATLAB 的个人启动文件及默认路径不指向工程。命令仅在本次进程加入所需库路径。

把 MATPOWER 发行包的 `data/case9.m` 复制到工作区。先确认本次计算。

```bash
python scripts/approve.py bridge case9.m --root "$HOME/PSASP-Work" --engine matpower
```

确认通过后执行。

```bash
python scripts/pf.py bridge case9.m --root "$HOME/PSASP-Work" --engine matpower --confirm
```

输入按数据读取。允许可选的 `function mpc = 名称` 声明和单行百分号注释，需明确给出 `mpc.version = '2';`、正的 `baseMVA`、13 列 `bus`、10 或 21 列 `gen`、13 列 `branch` 和可选的静态 `gencost`。每项赋值以分号结束。只支持母线类型 1、2、3，设备状态 0 或 1。不要传已求解且附加结果列的文件、公式、回调、索引修改、续行、直流支路及其他扩展字段。直接保留每台机组和每条并联支路，不做合并。仅把经检查的数值矩阵写入独立临时目录，传给官方 [runpf](https://matpower.org/doc/ref-manual/legacy/functions/runpf.html) 的结构体。不会执行输入文件。使用其默认交流潮流参数，不做最优潮流，默认不强制无功限值。

先核对 `native-status.txt` 三行中的成功标志、MATPOWER 版本和迭代次数。成功后 `raw-bus.csv`、`raw-gen.csv`、`raw-branch.csv` 保留原生结果矩阵。带表头的 `buses.csv` 记录电压标幺值与角度（度），`generators.csv` 记录机组 MW、Mvar，`branches.csv` 记录从端和到端注入支路的 MW、Mvar。两端功率都按各自向支路流入为正。支路、机组的行序与输入对应。

## EPRI OpenDSS 三相快照

需要 Windows、已注册的官方 `OpenDSSEngine.DSS` COM 组件和当前 Python 环境的 `pywin32`。用独立进程建立单电源、三相对称参数线路和三相星接负荷，调用 [OpenDSS 快照潮流](https://opendss.epri.com/Workflow.html)。不加载工程里的 DSS 命令文件。以下仅为字段示例，计算前换成现场数据，保存为工作区里的 `feeder.json`。

```json
{
  "source": {"bus":"S","kv":10,"pu":1,"hz":50,"r1":0.01,"x1":0.2,"r0":0.04,"x0":0.5},
  "lines": [
    {"id":"L1","from":"S","to":"B","km":2,"r1":0.2,"x1":0.3,"r0":0.5,"x0":0.9,"c1":10,"c0":5}
  ],
  "loads": [
    {"id":"D1","bus":"B","kv":10,"kw":150,"kvar":40}
  ]
}
```

母线和设备编号用 1 至 48 位英文字母、数字或下划线，不区分大小写。所有数值都用 JSON 数字。电源与负荷 `kv` 均为线电压 kV，电源初相角固定为 0 度，`hz` 取 50 或 60，仅设置[本次电路的基频](https://opendss.epri.com/BaseFrequency.html)。电源的正序、零序 R 和 X 用 Ω，线路用 Ω/km，线路正序、零序 C 用 nF/km，长度用 km。负荷有功、无功是三相合计 kW 和 kvar，使用原生 Load Model 1 及其默认电压范围。请勿把变压器、调节器、不平衡单相支线或分布式电源省略后当原工程引用。

```powershell
python scripts/approve.py bridge feeder.json --root "$HOME/PSASP-Work" --engine opendss
```

确认通过后执行。

```powershell
python scripts/pf.py bridge feeder.json --root "$HOME/PSASP-Work" --engine opendss --confirm
```

`submitted.json` 保存实际提交的固定建模指令，`native-output.json` 原样记录 COM 读取的状态和结果。核对 [Converged](https://opendss.epri.com/Converged.html) 和频率后再看 `nodes.csv` 的[节点电压](https://opendss.epri.com/AllBusVolts.html)实部与虚部，单位为 V。`line-powers.csv` 按线路、端号、相别给出[流入该端的有功和无功](https://opendss.epri.com/Powers.html)，单位为 kW、kvar。

## PowSyBl 与 OpenLoadFlow

单独安装 `python -m pip install pypowsybl==1.16.1`。选择此引擎时，Python 负责向 PowSyBl 的原生库传递数据和收集结果，实际求解由 OpenLoadFlow 完成。省略文件名会明确选择内置 IEEE 14 节点网络并导出 VL4，不能拿它替代用户工程。传入单个 UTF-8 XIIDM 网络时默认只计算。要导出指定电压等级或变电站，在工作区准备 `diagram.json`，写入 `{"method":"ac","container":"实际设备标识"}`。method 也可选 dc。

每次调用单独启动一个短时 Python 子进程。子进程在导入原生库前复核本次运行目录、输入摘要、选项、解释器和引擎文件，完成或超时后退出。主进程不加载 PyPowSyBl。请把组件装进运行技能的虚拟环境，隔离模式不使用 `PYTHONPATH` 或用户级包目录。启动失败或超时后先看本次运行的 `engine.log` 和 `error.json`，需要重试时重新确认。

需要延长计算和导图的总时限时，在 `diagram.json` 中加入 `"timeout":300`。MCP 使用 `psasp_bridge` 的 `options.timeout`，与本机确认时的选项保持一致。客户端的等待时限要另行配置，预留进程启动、排队与封存时间。每个 MCP 服务实例串行执行工具，等待期间仍可响应 ping。客户端取消等待后，已经开始的同步操作可能继续到完成或超时，先核对运行目录再决定是否重试。

仅测试内置 IEEE 14 时，确认本次独立算例。

```bash
python scripts/approve.py bridge --root "$HOME/PSASP-Work" --engine powsybl
```

确认通过后执行。

```bash
python scripts/pf.py bridge --root "$HOME/PSASP-Work" --engine powsybl --confirm
```

处理自己的 XIIDM 网络时，直接选用下面这组命令，确认输入为 `grid.xiidm` 和指定的出图参数。

```bash
python scripts/approve.py bridge grid.xiidm --root "$HOME/PSASP-Work" --engine powsybl --options diagram.json
```

确认通过后执行。

```bash
python scripts/pf.py bridge grid.xiidm --root "$HOME/PSASP-Work" --engine powsybl --options diagram.json --confirm
```

核对 powsybl.json 中所有分区的收敛状态、设备数和网络来源。原生单线图由 PowSyBl 的单线图接口输出到 single-line.svg。它只画指定局部，不能代表全网地理布置。

### 先查编号，再批量导图

第一次处理 XIIDM 时，可以用 `{"method":"ac","container":null}`。在 `voltage-levels.csv` 和 `substations.csv` 查原始编号，电压等级表也给出标称电压与工程中已设置的电压上下限。选择所需编号后，把下列内容保存到工作区的 `diagram.json`，为改动后的选项重新确认，再执行计算。VL4、VL5 只是 IEEE 14 的示例编号。

```json
{"method":"ac","checks":true,"validation_threshold":0.01,"containers":["VL4","VL5"],"nad":true}
```

`containers` 每次接收 1 至 20 个不同的电压等级或变电站编号，不能和 `container` 同时使用。单线图按输入顺序保存为 `single-line.svg`、`single-line-02.svg` 等。`nad=true` 另由 PowSyBl [网络区域图接口](https://powsybl.readthedocs.io/projects/pypowsybl/en/stable/reference/api/pypowsybl.network.Network.write_network_area_diagram.html) 导出全网 `network-area.svg`，最多支持 500 个电压等级。只要全网图时可用 `{"container":null,"nad":true}`。区域图用拓扑布局，不能当作地理坐标图。每张图对应的编号、文件名和 SHA-256 都列在 `diagrams.csv` 中。

### 在一张原生单线图中排列多座变电站

从 `substations.csv` 选取站号，按希望的排列顺序填写 `matrix`。例如 IEEE 14 的这组参数把 S1、S2 放在上排，S4、S5 放在下排。

```json
{"method":"ac","container":null,"matrix":[["S1","S2"],["S4","S5"]]}
```

各行必须等长，行列各 1 至 6，总共 2 至 20 个不同的有效站号，不留空格位。电压等级编号（如 VL4）不能代替站号。只收多站图时保留 `container:null`，也可以去掉它并配合 `containers`、`nad` 输出局部图和区域图。该排列不表示实际地理位置。

PowSyBl 一次写出原生 `multi-station.svg` 和 `multi-station.json`。保留两份原始文件，可在 `powsybl.json` 的 `diagrams` 中查看 `kind=MATRIX` 的站号矩阵、节点数、连线数、馈线标注数及两份文件的 SHA-256。核对箭头时用元数据 `feederInfos` 的 `id` 找 SVG 元素，再按设备编号和端别查结果表。

### 读取校验结果

`components.json` 记录实际返回的分区、参考母线、迭代次数及平衡母线有功失配。OpenLoadFlow 默认处理主连通分量，返回的分区收敛不能证明所有孤岛均已求解。

启用 `checks` 后，交流计算完成时会调用 PowSyBl [原生校验](https://powsybl.readthedocs.io/projects/pypowsybl/en/stable/reference/api/pypowsybl.loadflow.run_validation.html)。`validation_threshold` 是校验用的绝对容差，默认 0.01，接受大于 0 且不超过 1 的数值，按对应功率量的 MW 或 Mvar 使用。它不修改潮流计算的收敛条件。直流潮流请关闭 `checks`。

- `validation.json` 中的 `native_valid` 对应母线功率平衡和支路潮流一致性，原生明细见 `bus-balance.csv` 和 `branch-flows.csv`。它与 `converged`、运行限值是否满足须分开看。
- `voltage-checks.csv` 对照工程电压上下限，单位 kV。`terminal-checks.csv` 以线路和双绕组变压器的 ONE、TWO 端为单位，核对连接状态、母线和电压等级，再比较原生潮流计算得到的电流与已选限值组的非虚拟永久电流上限，单位 A。原始端子见 `terminals.csv`，存在运行限值时另有 `operational-limits.csv`。不按短时过载限值、视在功率或设备铭牌自行估算。
- `mapping_errors` 为端点映射不符数，`incomplete_voltage_checks`、`incomplete_current_checks` 表示缺限值、无可用结果等未完成的检查。未连接端单列 `disconnected`。即使 `voltage_violations` 和 `current_violations` 都为零，也要先检查覆盖范围。IEEE 14 自带算例缺少这里使用的限值，不能据此断言无越限。
