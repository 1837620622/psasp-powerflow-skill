# PSASP 6.x、7.x 的窗口操作与原图导出

先确认当前工程、作业和图窗。窗口截图和 capture_view 的客户区裁图仅用于排查。正式图一律从 PSASP 原生导出。图窗能显示数值不代表作业已收敛，交付前还要检查作业名、输入指纹、求解记录和单位。

若单线图窗口只支持 BMP、EMF 和 DXF，而用户指定 PNG，先用“文件 → 图形导出”保存 BMP，再按[双工况核对](native.md#双工况核对)生成无损 PNG 副本。保留原文件，注明转换过程。严禁重绘、拼接、换色、增删标注或用窗口截图冒充导出图。

## 绑定本机程序

在已登录的 Windows 10 或 11 桌面上打开有授权的工程副本。从同一个 PowerShell 会话运行命令或启动 MCP。下面的路径要换成本机实际图形程序的绝对路径。只取图时不用设置潮流引擎，也不用开写入权限。

```powershell
$env:PSASP_UI_EXE = 'D:\Apps\PSASP7\PSASP.exe'
$work = Join-Path $env:USERPROFILE 'PSASP-Work'
New-Item -ItemType Directory -Force $work | Out-Null
python scripts/pf.py doctor --root $work
```

`application` 省略时使用 `psasp`。文件名不分大小写。表里的名字用来限制允许绑定的本机程序，不能凭文件名给软件定版本。程序每次核对实际窗口的进程映像路径，遇到同名但路径不一致的程序会停止。可以额外用 `PSASP_UI_SHA256` 固定已确认的文件摘要。外部软件用对应的 `*_UI_SHA256`，升级后重新核对。不要把文件重命名成允许的程序名，也不要从工程里加载来源不明的程序。

| application | 本机环境变量 | 允许的图形程序名 |
| --- | --- | --- |
| psasp | PSASP_UI_EXE | PSASP.exe、PSASP6.exe、PSASP6.1.exe、PSASP6.2.exe、PSASP6.3.exe、PSASP7.exe、PSASP7.1.exe、PSASP7.2.exe、PSASP7.3.exe、PSASP7.4.exe、PSASP7.41.exe、PSASP7.4.1.exe |
| powerworld | POWERWORLD_UI_EXE | pwrworld.exe、Simulator.exe |
| powerfactory | POWERFACTORY_UI_EXE | PowerFactory.exe |
| psse | PSSE_UI_EXE | psse.exe、psse34.exe、psse35.exe、psse36.exe |
| opendss | OPENDSS_UI_EXE | OpenDSS.exe |

外部程序仅开放 `list_windows`、`controls`、`screenshot` 和 `capture_view`，记录为 `EXTERNAL_WINDOW` 并附上具体的 `application`。PSASP 本机窗口标为 `PSASP_WINDOW`。这些标识只说明画面的来源。界面与引擎的版本请分别核对文件资源、软件关于页和工程格式，7.41 与 7.4.1 分开记录。以上组合都需要在相应安装上实测。

## 从当前窗口取图

在技能根目录运行。使用终端时先列出窗口，查看标题、进程和活动状态，再指定整数句柄。若由 MCP 调用，且目标程序已经在最前面，`controls`、`screenshot` 和 `capture_view` 都可省略 `hwnd`。此时只尝试当前前台窗口，终端或其他程序占据前台时不会自动猜测目标。

```powershell
function Get-PsaspWindowEvidence([hashtable]$Request) {
    $Request | ConvertTo-Json -Depth 8 | Set-Content (Join-Path $work 'window.json') -Encoding utf8
    python scripts/pf.py desktop --root $work --options window.json
}
Get-PsaspWindowEvidence @{ action = 'list_windows' }
$window = [long](Read-Host '从刚才的列表选取目标 hwnd')
Get-PsaspWindowEvidence @{ action = 'screenshot'; hwnd = $window }
Get-PsaspWindowEvidence @{ action = 'capture_view'; hwnd = $window }
```

`screenshot` 保留整个目标窗口，包括标题栏。`screenshot` 和 `capture_view` 在保存前后都检查目标窗口完整客户区的位置和遮挡，发现其他窗口重叠、阻塞弹窗或窗口状态变化时停止保存。显式指定的窗口也必须可见且没有遮挡。取图使用目标窗口自己的 PrintWindow 像素，工具不添加鼠标指针、点击标记或光晕。若目标窗口来自更高权限的进程且无法操作，请记录原因，由操作者切换到目标窗口后重新读取。

PSASP 7.x 主程序（`PSASP.exe`）与地理图程序（`PSASPGEO.exe`）通常要求管理员权限（manifest 为 `requireAdministrator`）。在非提权终端调用 `launch` 时会明确提示 `WinError 740`，请以管理员身份打开 PSASP 后再连接。PSASP 7.x 的 Qt4 窗口（如 `curve.exe`）不使用 Win32 菜单句柄，v2.6.0 已通过纯标准库 `ctypes` 调用 Windows MSAA `IAccessible` 安全只读枚举 `menubar` 完整菜单路径（`backend: "msaa"`），便于核对和指引原生导出（如 `保存EMF`）。

```powershell
Start-Sleep -Seconds 4
Get-PsaspWindowEvidence @{ action = 'capture_view' }
```

默认 `capture_view` 取整个客户区，其中可能包含软件自己的工具栏、侧边栏和状态栏。只需要中间的图时，先看 `screenshot.png` 和 `controls`。软件有独立画布控件就按 `control` 选中它的客户区，没有独立控件就给 `region`。两种参数互斥。窗口放大、移动、换屏或切换作业后重新读取。

```powershell
Get-PsaspWindowEvidence @{ action = 'controls'; hwnd = $window }
$token = Read-Host '粘贴刚取得的 token'
$canvas = [long](Read-Host '从控件列表选取画布 control')
Get-PsaspWindowEvidence @{ action = 'capture_view'; hwnd = $window; control = $canvas; token = $token }
```

手选区域用 `region = @(x, y, width, height)`，四个整数以整张 `screenshot.png` 左上角为原点，按原始物理像素填写，必须全部在 `client_rect` 内。不要用聊天预览缩略图量坐标，也不用额外乘显示缩放比例。`window_rect` 的左上角是桌面坐标，副屏可以出现负值。`client_rect`、控件的 `rect` 和最终 `view.rect` 都以整窗原图为参照。控件的边框可能在它的客户区外。

```powershell
# 示例数字仅说明格式，请按本次原图测量
Get-PsaspWindowEvidence @{ action = 'capture_view'; hwnd = $window; region = @(32, 116, 940, 620); token = $token }
# 已配置外部程序后先单独列出它的窗口
Get-PsaspWindowEvidence @{ action = 'list_windows'; application = 'powerfactory' }
```

每次成功取图都在新目录写入 `screenshot.png` 和 `capture.json`，`capture_view` 同时写入 `view.png`。顶层 `file`、`width`、`height`、`sha256` 指向本次主图。查看 `screenshot` 和 `view` 能分别核对原图与裁图的尺寸、摘要及裁剪位置。记录还包括 UTC 时间、软件名、窗口标题、进程号及启动时间、文件版本、窗口 DPI、取图方式和是否做过遮挡检查。截图里的工程名、数值和控件文字属于现场资料，请控制留存和分享范围。

## 获取控件并操作 PSASP

`controls` 返回标准控件、菜单路径和可用状态。可用 `match` 筛选文字，`offset` 从 0 开始，每次增加 20，菜单和控件分别计数。筛选不会改变用于校验的完整布局。控件没有可读标签时，先用原图核实位置。工具不会主动读取编辑框旧值，截图里仍可能出现可见字段。切换方案或重算前请保留现场。

批量计算、读表或收图时保持窗口写入关闭。普通截图可用 `psasp_window`。需要处理只有图形界面才能完成的步骤时，先 `psasp_observe`，用 `psasp_figure` 查看本轮原图。优先用控件和命令。只能按原图单击时，`psasp_act` 的 `space` 与所看图一致，`view` 对应裁图，`window` 对应整窗。坐标来自原图物理像素。动作前若图像变化会拒绝坐标操作。每次观察只能消费一次，动作后重新查看截图，遇到超时先核实现场，禁止自动重复点击。

所有 CLI 写操作在选项文件中填 `fallback_reason`，MCP 的 `psasp_operate`、`psasp_invoke`、`psasp_act` 在顶层填写。按实际情况选择 `no_native_interface`（没有原生接口）、`dialog_only`（仅对话框支持）或 `manual_recovery`（人工恢复）。写入时仅对已授权的 PSASP 操作设置 `PSASP_ALLOW_UI=1`，并在本次 CLI 调用传 `--confirm` 或在工具顶层传 `confirm=true`。完成后关闭写入权限。除 `launch` 外，写入都要指定活动窗口的 `hwnd` 和最新 `token`。令牌有效期 300 秒，绑定窗口、进程、布局、可读标签和菜单。截图可以带令牌校验。图层内容或未读字段变化时令牌可能仍然有效，请同时核对实际作业。

| action | 额外参数和行为 |
| --- | --- |
| launch | 只启动绑定的 PSASP 图形程序，不传命令行参数 |
| invoke、click | 用 `control` 触发已启用的原生按钮 |
| menu | 传本窗口唯一且已启用的 `command` |
| select | 传 `control` 和完整 `value`，选择唯一匹配的标准下拉项并回读 |
| set_text | 传 `control` 和 `value`，只写普通可编辑文本框并回读 |
| click_at | 按整窗原图的 `x`、`y` 在未被遮挡的客户区单击 |
| macro | 传 `steps`，最多 16 步，仅支持表中前述按钮、菜单、选择、编辑和单击 |

宏中每步填写 `action` 和对应参数。除最后一步外还要提供 `await_text`，指定操作前不可见、操作后应出现的标题或控件文字。每步 `timeout` 默认为 10 秒，允许 1 到 60 秒。出现弹窗、失焦或超时后先查看界面，已触发的动作不会自动撤销。`queued` 只说明消息发出，`read_back` 只说明字段回读一致。是否完成计算请查厂商日志与本轮结果文件。

## 现场验收

在目标安装上用已知工程核对原图中的作业名、母线编号、线路方向和数值。换屏、改缩放、打开遮挡窗口、切换同名进程后再检查一次。`capture_view` 会检查视图区是否被更高层的窗口矩形遮挡，透明浮窗可能引发保守拒绝。脚本不会退回全屏抓取，也不会重画图。纯色、近黑、窗口变化或越界时会停下。驱动加速图层、自绘控件、远程桌面断开或截图过程中短暂变化仍可能导致缺字、缺线或局部空白。遇到这些情况，请以软件内核对和厂商提供的原生导出为准。离线测试只验证参数边界、像素处理与文件记录。

### 按来源读图

`psasp_figure` 先校验封存清单。普通截图优先返回 `view.png`，没有裁图时返回 `screenshot.png`。实机测试只读通过窗口核验的 `after` 图像。指定 `view=false` 时仅取整窗截图。`export` 任务只允许 `view=true` 读取本次接收的 `export.png`。若文件、来源或回执不匹配，不会改用其他图片。
