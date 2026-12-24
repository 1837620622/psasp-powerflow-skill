# 本机单次确认

`native`、`batch`、`fieldtest`、`scnative` 和 `bridge` 启动计算前，需要操作者在本机交互终端复核本次请求。请先选好工程副本、引擎和参数，确认可以占用本机软件许可。MCP 和 CLI 都必须通过同一项检查，`confirm=true` 或 `--confirm` 只表达调用意图。

## 运行一次

在技能的 `scripts` 目录使用与本次计算相同的 Python 解释器、系统账户和本机软件绑定。Windows 安装版可在 PowerShell 运行以下命令。`工程甲\Temp` 和 `profile.json` 均在工作区内，请替换成实际名称。

```powershell
$py = "$env:LOCALAPPDATA\PSASP-Powerflow\venv\Scripts\python.exe"
$work = "$env:USERPROFILE\PSASP-Work"
& $py .\approve.py native 工程甲\Temp --root $work --profile profile.json
```

核对本机显示的路径、作业名、引擎、指纹和参数，确认无误再手动输入屏幕上的随机串。直接回车取消。此步不会启动计算。请勿让代理代填、代开交互终端或读取随机串。

批准后 **180 秒内**，在终端继续运行以下命令。若本次通过 MCP 执行，改用同样的参数调用 `psasp_native` 并设置 `confirm=true`。两种方式共用同一次许可，只选一种。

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
- `scnative` 先核对 `PSASP_SC_EXE` 和参与计算的文件清单，不接受潮流 `profile`。见[原生短路](protection.md)。
- `bridge` 明确选择 `matpower`、`opendss` 或 `powsybl`。只有 PowSyBl 的内置 IEEE14 算例可以省略文件路径。授权时读取安装信息和文件摘要，不加载求解库。

## 授权失效与本机边界

单次许可绑定当前技能版本、解释器路径、工作区、调用命令、输入内容、配置、工况、引擎身份和选项。确认时会复核一次，执行前再核对。批量计划还要通过封存校验。许可在进入计算前原子领取，超时、启动失败和计算失败都需重新批准。若参数变了，原许可仍只适用于原始请求，过期后失效。待确认的窗口操作仍受独立的 UI 开关约束。

记录位于用户主目录下的 `.psasp-powerflow-consent`，与工程工作区分开，仅保存不含工程正文的摘要、时间、随机标识和一次性标记。需要撤销所有待用许可时，关闭相关命令，再删除该目录。POSIX 仅允许当前账户访问，Windows 使用用户主目录继承的访问权限，请勿共享该目录。

**这道确认只防误操作，不是安全边界。** `isatty()` 检查标准输入、输出是否连着终端。伪终端也能满足该条件，随机串不能证明有真人在场。即使是内置 IEEE14 也一样。摘要、时效和单次领取能限制同一份许可的用途，无法阻止同账户程序控制终端、改写代码或重建本地记录。作者本人运行也要复核，目的是避免跑错作业或误占软件许可。

## 怎样阻止代理代签

仅由操作者在独立终端复核。不要让代理执行 `approve.py`、代开实机确认入口、导入确认函数、查看随机串、代点确认框或改动许可记录。以下规则需本人检查后手动合并，安装器不代写。它们拦截命令中可见的名字，也可能拦下阅读这些脚本的命令。

### Claude Code

把下面的拒绝项追加到用户级 `~/.claude/settings.json` 的 `permissions.deny`，保留已有规则。Bash 和 PowerShell 是不同的工具。没有启用 PowerShell 工具时可仅配置 Bash，启用前补齐另一组。用 `/permissions` 复核。见[官方权限规则](https://code.claude.com/docs/en/permissions)。

```json
{
  "permissions": {
    "deny": [
      "Bash(*approve.py*)",
      "Bash(*windows_test.py*)",
      "Bash(*02-test.cmd*)",
      "Bash(*check_powsybl.py*)",
      "Bash(*consent.approve*)",
      "Bash(*.psasp-powerflow-consent*)",
      "PowerShell(*approve.py*)",
      "PowerShell(*windows_test.py*)",
      "PowerShell(*02-test.cmd*)",
      "PowerShell(*check_powsybl.py*)",
      "PowerShell(*consent.approve*)",
      "PowerShell(*.psasp-powerflow-consent*)"
    ]
  }
}
```

### Codex 本地 CLI

[命令前缀规则](https://developers.openai.com/codex/rules)针对沙箱外命令。需要检查本地 shell 调用时，在支持[执行前钩子](https://developers.openai.com/codex/hooks)的版本中，先审阅 `scripts/deny_signoff.py`，将它复制到代理无权改写的位置，再合并到 `$CODEX_HOME/config.toml`（默认 `~/.codex/config.toml`）。把下面的解释器和脚本换成实际的可信绝对路径。

```toml
[[hooks.PreToolUse]]
matcher = "^Bash$"

[[hooks.PreToolUse.hooks]]
type = "command"
command = '/usr/bin/python3 -I -S /opt/psasp-hooks/deny_signoff.py'
command_windows = 'C:\Python312\python.exe -I -S C:\PSASP-Hooks\deny_signoff.py'
timeout = 10
```

在 `/hooks` 检查来源，手动信任后再用。未信任的钩子会被跳过。脚本只读标准输入的事件 JSON，判定为代签、格式未知或事件超过 1 MiB 时退出码为 2，不运行命令、不打印请求。若解释器或钩子无法运行，先停下检查，不能假定请求已经被拦截。

两种规则都可能漏掉转发脚本、间接调用、文件编辑、其他工具或已有终端里的输入。Codex 的 `write_stdin` 不会再次触发该钩子。远程托管客户端也未必加载本机配置。需要严格隔离时，不给代理同账户终端、桌面控制或改写权限。只开放必要的检查工具，由操作者在隔离环境自行确认并执行计算。不要跨账户复制许可。

## Windows 确认框评估

当前版本仍用交互终端，未接入系统确认框。普通 [MessageBoxW](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-messageboxw) 可展示引擎、作业、摘要和工况数，默认选“否”，取消、超时或无法显示时都应停止。若以后实现，需另做超时控制。弹窗能减少误按和错看窗口，无法验证点击者身份。Windows 的 [SendInput](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput) 受到 UIPI 限制，同一桌面上同等或更高完整性级别的程序仍可能模拟输入。普通弹窗也挡不住同账户代码篡改或控制会话，不应为了弹窗把求解器提升为管理员。
