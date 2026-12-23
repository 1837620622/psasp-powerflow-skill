# 调用 MATPOWER 和 EPRI OpenDSS

先看 `doctor`。这里的 `configured` 只说明找到了本机所需的文件或注册信息，检查时不会启动软件。首次接入要用相同版本、相同参数的已知算例对照。运行前确认用户有权使用对应软件，`--confirm` 会启动本机程序。软件缺失、许可失败、超时或结果文件不完整时停下，保留 `engine.log` 和错误说明。有明确的 `converged=false` 时只报告未收敛，不能沿用别的作业数值。

两种输入都限 16 MB 以内的单个文本文件，优先 UTF-8，兼容 GB18030。可在工作区另放 `timeout.json`，内容为 `{"timeout":300}`，命令后加 `--options timeout.json`。超时默认 120 秒，允许 1 至 3600 的整数。程序、命令和脚本均不能通过选项指定。工作区只放数据副本，使用独立的受信任软件安装目录。结果目录由命令返回，交付时记录原生软件名称、版本、输入摘要、收敛标志和实际输出文件。不能把这两个引擎的运行当作 PSASP 的作业。

## MATPOWER 交流潮流

本机配置 `PSASP_MATPOWER_EXE` 为 MATLAB、Octave 或 octave-cli 可执行文件的绝对路径，`PSASP_MATPOWER_ROOT` 为完整 MATPOWER 发行目录的绝对路径。以 8.1 为例，目录应包含 `lib/runpf.m`、`mptest/lib`、`mips/lib` 和 `mp-opt-model/lib`。MATLAB 需支持 `-batch`。请使用可信的本机启动环境，确保 MATLAB 的个人启动文件及默认路径不指向工程。命令仅在本次进程加入所需库路径。

把发行包的 `data/case9.m` 复制到工作区 `work` 后运行。

```text
python scripts/pf.py bridge case9.m --root work --engine matpower --confirm
```

输入按数据读取。允许可选的 `function mpc = 名称` 声明和单行百分号注释，需明确给出 `mpc.version = '2';`、正的 `baseMVA`、13 列 `bus`、10 或 21 列 `gen`、13 列 `branch` 和可选的静态 `gencost`。每项赋值以分号结束。只支持母线类型 1、2、3，设备状态 0 或 1。不要传已求解且附加结果列的文件、公式、回调、索引修改、续行、直流支路及其他扩展字段。直接保留每台机组和每条并联支路，不做合并。仅把经检查的数值矩阵写入独立临时目录，传给官方 [runpf](https://matpower.org/doc/ref-manual/legacy/functions/runpf.html) 的结构体。不会执行输入文件。使用其默认交流潮流参数，不做最优潮流，默认不强制无功限值。

先核对 `native-status.txt` 三行中的成功标志、MATPOWER 版本和迭代次数。成功后 `raw-bus.csv`、`raw-gen.csv`、`raw-branch.csv` 保留原生结果矩阵。带表头的 `buses.csv` 记录电压标幺值与角度（度），`generators.csv` 记录机组 MW、Mvar，`branches.csv` 记录从端和到端注入支路的 MW、Mvar。两端功率都按各自向支路流入为正。支路、机组的行序与输入对应。

## EPRI OpenDSS 三相快照

需要 Windows、已注册的官方 `OpenDSSEngine.DSS` COM 组件和当前 Python 环境的 `pywin32`。用独立进程建立单电源、三相对称参数线路和三相星接负荷，调用 [OpenDSS 快照潮流](https://opendss.epri.com/Workflow.html)。不加载工程里的 DSS 命令文件。以下仅为字段示例，计算前换成现场数据，保存为 `work/feeder.json`。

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

```text
python scripts/pf.py bridge feeder.json --root work --engine opendss --confirm
```

`submitted.json` 保存实际提交的固定建模指令，`native-output.json` 原样记录 COM 读取的状态和结果。核对 [Converged](https://opendss.epri.com/Converged.html) 和频率后再看 `nodes.csv` 的[节点电压](https://opendss.epri.com/AllBusVolts.html)实部与虚部，单位为 V。`line-powers.csv` 按线路、端号、相别给出[流入该端的有功和无功](https://opendss.epri.com/Powers.html)，单位为 kW、kvar。

## PowSyBl 与 OpenLoadFlow

单独安装 `python -m pip install pypowsybl==1.16.1`。选择此引擎时，Python 负责向 PowSyBl 的原生库传递数据和收集结果，实际求解由 OpenLoadFlow 完成。省略文件名会明确选择内置 IEEE 14 节点网络并导出 VL4，不能拿它替代用户工程。传入单个 UTF-8 XIIDM 网络时默认只计算。要导出指定电压等级或变电站，准备 work/diagram.json，写入 `{"method":"ac","container":"实际设备标识"}`。method 也可选 dc。

```powershell
python scripts/pf.py bridge --root work --engine powsybl --confirm
python scripts/pf.py bridge grid.xiidm --root work --engine powsybl --options diagram.json --confirm
```

核对 powsybl.json 中所有分区的收敛状态、设备数和网络来源。原生单线图由 PowSyBl 的单线图接口输出到 single-line.svg。它只画指定局部，不能代表全网地理布置。
