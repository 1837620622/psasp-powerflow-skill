# 本机单次确认

`native`、`batch`、`fieldtest` 和 `bridge` 启动计算前，需要操作者在本机交互终端复核本次请求。请先选好工程副本、引擎和参数，确认可以占用本机软件许可。MCP 和 CLI 都必须通过同一项检查，`confirm=true` 或 `--confirm` 只表达调用意图。

## 运行一次

在技能的 `scripts` 目录使用与 MCP 相同的 Python 解释器、系统账户和本机软件绑定。Windows 安装版可在 PowerShell 运行以下命令。`工程甲\Temp` 和 `profile.json` 均在工作区内，请替换成实际名称。

```powershell
$py = "$env:LOCALAPPDATA\PSASP-Powerflow\venv\Scripts\python.exe"
$work = "$env:USERPROFILE\PSASP-Work"
& $py .\approve.py native 工程甲\Temp --root $work --profile profile.json
```

核对本机显示的路径、作业名、引擎、指纹和参数，确认无误再手动输入屏幕上的随机串。直接回车取消。此步不会启动计算。请勿让代理代填、代开交互终端或读取随机串。

批准后 **180 秒内**，让 MCP 按相同参数调用 `psasp_native` 并设置 `confirm=true`，或者在终端继续运行以下命令。两种方式共用同一次许可，只选一种。

```powershell
& $py .\pf.py native 工程甲\Temp --root $work --profile profile.json --confirm
```

## 其他入口

从准备执行的 `pf.py` 命令复制参数，把脚本名换成 `approve.py`，去掉 `--confirm`。工作区使用绝对路径。`--json` 和 `--options` 二选一，按解析后的参数核对。下列命令只做授权。

```powershell
& $py .\approve.py batch 工程甲\Temp --root $work --profile profile.json --other runs/RUN --options batch.json
& $py .\approve.py fieldtest 工程甲\Temp --root $work
& $py .\approve.py bridge 案例.xiidm --engine powsybl --root $work --options bridge.json
```

- `batch` 先运行 `prepare`，逐项复核 `plan.json` 的改动。把 `runs/RUN` 换成对应目录，在 `batch.json` 填入返回的 `plan_hash`，可另填 `timeout`。授权覆盖清单里的一整批工况，不能追加或调换顺序。
- `fieldtest` 默认尝试截图，窗口里可能有客户信息。不需要截图时，两次调用都用包含 `{"capture":false}` 的参数文件。未提供校准配置时只导出原始值。
- `bridge` 明确选择 `matpower`、`opendss` 或 `powsybl`。只有 PowSyBl 的内置 IEEE14 算例可以省略文件路径。授权时读取安装信息和文件摘要，不加载求解库。

## 授权失效与本机边界

单次许可绑定当前技能版本、解释器路径、工作区、调用命令、输入内容、配置、工况、引擎身份和选项。确认时会复核一次，执行前再核对。批量计划还要通过封存校验。许可在进入计算前原子领取，超时、启动失败和计算失败都需重新批准。若参数变了，原许可仍只适用于原始请求，过期后失效。待确认的窗口操作仍受独立的 UI 开关约束。

记录位于用户主目录下的 `.psasp-powerflow-consent`，与工程工作区分开，仅保存不含工程正文的摘要、时间、随机标识和一次性标记。需要撤销所有待用许可时，关闭相关命令，再删除该目录。POSIX 仅允许当前账户访问，Windows 使用用户主目录继承的访问权限，请勿共享该目录。

本机制防止仅能调用 MCP 工具的模型自行批准，也会拒绝标准输入输出重定向。若代理可用同一账户任意运行代码、控制伪终端、改写本机授权文件或 Python 程序，此机制无法证明操作人身份。需要更强隔离时，请限制代理的系统权限，保留独立人工复核环境。
