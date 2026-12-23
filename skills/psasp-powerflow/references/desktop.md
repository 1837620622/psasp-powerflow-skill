# PSASP 7.4.1 窗口操作与原生截图

## 本机识别

使用已有授权的 Windows 安装，在登录用户的交互式会话里操作工程副本。窗口程序和潮流计算程序是两条独立路径。桌面模块只用 Python 标准库和 Win32，推荐 Windows 10 或 11，不需要另外安装 Windows-MCP。把下面的路径改为实际位置，再使用同一个 PowerShell 会话启动客户端或 MCP。

```powershell
$env:PSASP_INSTALL_DIR = 'D:\Apps\PSASP7'
$env:PSASP_UI_EXE = 'D:\Apps\PSASP7\PSASP.exe'
$env:PSASP_LF_EXE = 'D:\Apps\PSASP7\WMLFRTMsg.exe'
```

先运行环境检查，查看 `pfkit.probe.probe()` 提供的 `gui`、`engine` 和 `hints`。程序不扫描全盘，不读取注册表、授权文件或数据库密码。若设置 `PSASP_INSTALL_DIR`，只检查该目录及其 `bin` 和 `.program` 两个子目录中已知的程序名。找到的候选文件不会自动执行。

- `target-file-version` 表示 Windows 文件版本号的前三项为 7.4.1。请同时核对软件关于页和工程的实际数据格式。
- `7.41-hint-only` 表示文件标成 7.41，需单独核对。主界面和计算引擎可能有不同的编号规则。
- `found` 只表示该路径存在且符合文件命名规则。即使版本匹配，也要用已知结果的算例对照测试。环境检查不启动程序，`runtime_verified` 为假。
- 可选的 `PSASP_UI_SHA256` 用来锁定已确认的图形程序文件。只有在本机核对程序来源后再保存它的 SHA-256 值。升级后需要重新核对。

## 操作顺序

通过桌面工具传入 `action` 与 `options`。表中的 `confirm` 由命令行的 `--confirm` 或工具的顶层确认字段单独传入，不要写进 JSON 配置里。每次执行使用新的输出目录。窗口编号和控件编号是本次运行时的整数句柄，换机器、重开窗口或切换作业后都要重新读取。不能沿用别人的坐标或按钮编号。

| action | 必需参数 | 用途 |
| --- | --- | --- |
| list_windows | 空对象 | 按实际进程映像路径列出可见的 PSASP 顶层窗口 |
| controls | hwnd | 读取窗口标题、文件版本、按钮、菜单路径、相对位置、状态与 token |
| screenshot | hwnd | 用 PrintWindow 生成窗口原始像素的 screenshot.png，返回尺寸和摘要 |
| launch | confirm | 启动已配置的 PSASP 图形程序，不接收参数或命令行 |
| invoke 或 click | hwnd, token, confirm, control | 触发当前可用的标准按钮 |
| menu | hwnd, token, confirm, command | 调用本次枚举结果里唯一且启用的菜单编号 |
| select | hwnd, token, confirm, control, value | 按完整名称选中标准下拉框中的唯一一项并回读 |
| set_text | hwnd, token, confirm, control, value | 设置可编辑文本框并核对回读，跳过密码和只读字段 |
| click_at | hwnd, token, confirm, x, y | 以最近一次原始截图左上角为原点，用未缩放的像素在窗口客户区单击 |
| macro | hwnd, token, confirm, steps | 顺序执行至多 16 个有明确预期的窗口动作 |

前三种读取无需开启写操作。启动程序、修改字段或触发控件时，在运行服务的环境设置 `PSASP_ALLOW_UI=1`，并在本次请求中明确确认操作。把目标窗口置前。重新读取 `controls` 取得最新 `token`。token 绑定进程启动时间、窗口、可见控件布局和可读标签、菜单及版本，不能代替核对工程名和作业名。工具不读取编辑框里的现有文本。修改前先核对截图中的旧值，修改后检查界面并确认是否还需要应用或另存。

宏步骤是对象列表，每项含 `action` 和本步骤的控件参数。允许 `invoke`、`click`、`select`、`set_text`、`menu` 和 `click_at`。除最后一步外，逐项填写 `await_text`，指定该步之前不可见、之后应出现的标题或控件文字。`timeout` 的默认值为 10 秒，每步可设 1 至 60 秒。出现新对话框、焦点切换、目标不唯一或等待超时，立即停下并检查界面，已经执行的动作不会自动撤销。复杂弹窗请分步处理。

### 命令行用法

在本 Skill 根目录中运行。下例把窗口发现请求写入本机 UTF-8 配置文件，避免不同版本的 PowerShell 改写行内 JSON 引号。

```powershell
$work = Join-Path $env:USERPROFILE 'PSASP-Workspace'
New-Item -ItemType Directory -Force $work | Out-Null
python scripts/pf.py doctor
@{ action = 'list_windows' } | ConvertTo-Json | Set-Content (Join-Path $work 'windows.json') -Encoding utf8
python scripts/pf.py desktop --root $work --options windows.json
```

将返回的目标窗口整数赋给 `$window` 后查看截图和控件。例如在 PowerShell 里写入以下配置。

```powershell
$window = [long](Read-Host '目标 PSASP hwnd')
@{ action = 'screenshot'; hwnd = $window } | ConvertTo-Json | Set-Content (Join-Path $work 'capture.json') -Encoding utf8
python scripts/pf.py desktop --root $work --options capture.json
@{ action = 'controls'; hwnd = $window; match = '计算' } | ConvertTo-Json | Set-Content (Join-Path $work 'controls.json') -Encoding utf8
python scripts/pf.py desktop --root $work --options controls.json
```

控件列表较长时，完整记录保存在本次运行的 `summary.json`。可以省略 `match` 获取未筛选的完整记录，也可以使用 `match` 筛选控件和菜单，再以 `offset` 为起点按 20 项翻页。菜单、控件分别计数，筛选不改变 token。运行终端置前时可以做读取，执行窗口动作时必须让目标窗口保持活动状态。

## 一次复核

1. 先在 Windows 打开已复制的工程。用 `list_windows` 找到目标标题，再通过 `controls` 和 `screenshot` 交叉检查窗口与当前作业。需要建模、导入或切换模块时，先读取本机实际菜单，避免猜测键位。
2. 对有独立快照的作业，弄清是否要用当前基础数据刷新。弹出刷新提示时暂停，先核对目标和备份。确认作业，再调用“计算”按钮或菜单。
3. 只有 `queued` 回执时继续检查计算日志和结果，不能据此认定潮流已收敛。`read_back` 也只确认控件当时的显示值。待结果写入完成，使用本次的计算记录和结果文件核验。
4. 从同一作业打开结果图或报表，重新读取窗口列表选择对应窗口并截图。对照母线编号、支路两端功率和方向，在标明来源的情况下把截图与独立绘图分开交付。另存为对话框和确认按钮应逐步核对文件名，留存原件。
5. 关闭写入权限。窗口截图保留原始分辨率，无插值和拼接。若出现空白、窗口遮挡、未绘制的图层或缺字，请停用该截图并用软件自带导出复核。

## 运行边界

- macOS 和 Linux 本地可执行独立潮流和结果处理。需要控制 PSASP 时，在 Windows 主机或虚拟机的已登录用户桌面上启动该工具。可以用远程桌面在该会话中操作客户端；不要让服务进程或普通 SSH 会话代替交互桌面。后台会话可能无法看见前台窗口。
- 操作限于与本机配置匹配的进程。若程序把报表交给其他进程或外部表格软件打开，不能跨进程控制。普通子控件和 Windows 菜单可枚举，自绘画布、第三方工具栏可能忽略窗口消息。请依据操作前后的真实截图判断。
- 不向整个桌面发键鼠事件，不以全屏截图兜底。窗口截图仍可能包含工程名或业务数据，仅保存在受控工作目录，公开发布前检查内容。
- Linux 上的测试覆盖协议边界、截图编码和模拟控件行为。实际 Windows 窗口、DPI、菜单和图层保留情况仍需在目标安装上验收。
