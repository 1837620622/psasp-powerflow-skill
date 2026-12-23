# 按当前 PSASP 界面选择原生命令

常规潮流与批处理用 [原生接口](native.md)。仅在没有对应脚本接口、功能只在对话框中提供或人工排障时才操作界面。先列出当前窗口的菜单和按钮，核对工程、作业和准备点击的完整名称。不同版本、语言和工作模块里的命令编号可能变化，不能把一台机器上的编号带到另一台机器。这里的 `menu` 只生成计划，在 `invoke` 收到确认后才向 PSASP 发送一次窗口消息。实际出现的是设置页、计算窗口还是结果图，要看当前安装和作业状态。

先按[窗口操作](desktop.md)配置 `PSASP_UI_EXE`，在有授权的 Windows 交互桌面打开工程副本。这个入口只操作 PSASP。先用 `list_windows` 查标题和窗口句柄，再看原图。省略 `hwnd` 时只检查前台窗口，终端盖在软件前面时请指定句柄。

## 选择用途

| intent | 要找的命令 |
| --- | --- |
| power_flow | 潮流计算 |
| static_security | 静态安全分析 |
| transient | 暂态稳定 |
| short_circuit | 短路计算 |
| small_signal | 小扰动稳定 |
| voltage_control | 调压 |
| voltage_stability | 电压稳定 |
| losses | 网损分析 |
| harmonics | 谐波分析 |
| opf | 最优潮流 |
| export_diagram | 导出当前图形 |

程序会检查当次窗口里的全部标准菜单和原生按钮。自动匹配只接受完整的简体、繁体或英文命令文字，忽略大小写、全半角、常见菜单助记键和尾部省略号。例如选择潮流时，最优潮流和潮流报表不会因为包含“潮流”两个字被选中。以上是可识别的用途，模块是否安装、授权和可用，仍要以现场软件为准。

## 看清计划再执行

在技能根目录运行。下面的 `$work` 是已准备好的本机工作区。

```powershell
$work = Join-Path $env:USERPROFILE 'PSASP-Work'
$window = [long](Read-Host '从窗口列表选取 PSASP hwnd')
@{ intent = 'power_flow'; hwnd = $window } | ConvertTo-Json |
    Set-Content (Join-Path $work 'power-flow.json') -Encoding utf8
python scripts/pf.py menu --root $work --options power-flow.json
```

先看 `title`、`file_version`、`display_name` 和 `action`。菜单用 `command`，标准按钮用 `control`。`language` 根据当前可读文字判断，简繁共用的文字可能只得到 `zh`。确认本次确实要选这个命令，再使用返回的 `run` 目录。只有 `status=planned` 且 `executable=true` 才有可用计划，表示已找到唯一、启用的目标。`active` 说明读取时窗口是否在前台。计划可以在后台查看，执行瞬间必须让目标窗口处于前台。

```powershell
$run = Read-Host '上一步返回的 run 相对目录'
# 此处假定该操作只在对话框内提供，原因要与现场一致
@{ fallback_reason = 'dialog_only' } | ConvertTo-Json |
    Set-Content (Join-Path $work 'fallback.json') -Encoding utf8
$env:PSASP_ALLOW_UI = '1'
try {
    # 这几秒切回计划中的 PSASP 窗口
    Start-Sleep -Seconds 4
    python scripts/pf.py invoke $run --root $work --options fallback.json --confirm
} finally {
    Remove-Item Env:PSASP_ALLOW_UI -ErrorAction SilentlyContinue
}
```

执行前重新读取原窗口的程序版本、进程、标题、菜单、标签和目标编号，并用原来的窗口令牌做最后校验。令牌 300 秒后失效。窗口布局、文字、编号变化或出现弹窗时先停下来核对，再生成计划。作业内容和编辑框旧值可能发生变化而没有改变菜单，仍要看实际窗口。收到 `queued` 只表示已发出消息，不要据此重复点击或认定计算完成。后续要从同一作业的新日志和结果文件核对。

## 菜单名称不一致或重名

`not_found` 表示没有找到精确匹配，`ambiguous` 表示匹配不唯一，`disabled` 表示当前不可用。先查看 `controls` 中的实际菜单路径和标准按钮标签。计划的 `candidates` 最多列出 20 项，`matches` 是全部匹配数。需要指定菜单时，把现场的完整 `path` 传给 `selector`，包括层级、空格和助记键。按钮用 `label`，两者只填一项。下面的名称只演示写法。

```json
{"intent":"power_flow","selector":{"path":"计算 / 潮流计算(&P)"}}
```

```json
{"intent":"export_diagram","selector":{"label":"Export Diagram"}}
```

手选时必须逐字一致。`intent_mismatch` 表示所选命令与已知的其他用途冲突。自定义文字的含义需要人工核对。`ambiguous_command` 表示同窗口出现重复命令编号，即使路径不同也不会发送。自绘工具栏没有可读取的菜单或按钮时，请在软件内选择，不能从局部文字猜坐标。

## 导出当前图

先打开目标图，核对作业名、图名和当前图层。按上面的流程把 `intent` 设为 `export_diagram`。如果 PSASP 弹出另存为窗口，请核对格式和目录，先别点保存。为本次导出选一个工作区内还不存在的新文件名。比如软件支持 PNG，可以在终端先执行下面的命令。

```powershell
python scripts/pf.py export current-diagram.png --root $work
```

监听开始后，回到另存为窗口，把图保存到相同的工作区路径和文件名。默认等待 90 秒，写盘完成后查看独立导出记录，打开原图核对标注、支路和功率方向。回执里的 `next_steps` 会提示这些操作，`verified_export` 始终为假。只需要保留眼前能看到的画面时，可直接用 `capture_view` 取同帧原图和裁图。

调用 Python 时通过 `Service.call("invoke", run, options={"fallback_reason":"dialog_only"}, confirm=True)` 传入已确认的实际计划目录和原因。命令行会从所选运行目录读取它，不用手填令牌或命令编号。
