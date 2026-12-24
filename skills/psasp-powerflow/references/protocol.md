# 按本机作业识别 PSASP 文件并校准单位

先把本次作业的工程和 Temp 复制到同一工作区，保留卡片时间。校准需要同一份作业的 PSASP 界面值或已核对的原生报表。如果界面有数、导出表全零，就用仍有数值的原始界面留证，不能把清零的导出表当作参考。

## 探测

在技能根目录执行下面的命令。这里假定副本在 `$HOME/PSASP-Work/Job` 下，潮流卡片在 `$HOME/PSASP-Work/Job/Temp`。只有 Temp 副本时直接指定该目录。

```powershell
python scripts/pf.py discover --root "$HOME/PSASP-Work"
python scripts/pf.py doctor --root "$HOME/PSASP-Work"
python scripts/pf.py detect Job --root "$HOME/PSASP-Work"
```

`doctor` 分开报告 `PSASP_UI_EXE` 和 `PSASP_LF_EXE` 指定的本机程序版本。可选的 `PSASP_INSTALL_DIR` 仅在安装根目录、bin、.program 下查找候选文件。只读 Windows 版本资源，不执行文件。程序名和目录名均不用于判定版本。文件版本 7.4.1 或 7.4.1 加一段构建号会标为 `target-file-version`，7.41 单独标为 `7.41-hint-only`。`discover` 另查注册表、运行程序及有限的常见安装路径。两端文件资源的前三段冲突时，`version_conflict` 为真。两个程序的大版本冲突时，`family_conflict` 为真。未核对本机关于页、模块授权和同版作业之前，不能据此声称通过兼容性验收。

`detect` 只看指定目录、直接子目录 db 和 Temp，遇到当前目录和 Temp 各有一份潮流文件时停止。它不会连接数据库、修改卡片、操作窗口或启动任何程序。

`markers.psasp_project_versions` 保存 .psasp 文件 [Project] 节的版本原值。现场实测为 7.4104，图形程序内含 7.41.04 标识，Windows 文件版本为 7.3.2.5380。目标适配版本为 PSASP 7.4.1。版本线索帮助定位安装，实际能力由原生求解、图形复开、导出与数值核对确认。

| 返回字段 | 如何判断 |
| --- | --- |
| `markers`、`project_family` | DAT 前 64 KiB 内有 PSASP 6.x/7.x LF 文件头，且有 9L、0B 行，可记录相应家族线索。工程扩展名 .psasp 或 .pro 同时伴有 cdb_bus、cdb_acline、cdb_load 之一的同名 .frm、.MYD、.MYI 三个文件，记录 7.x 线索。单个扩展名、没有标记或家族冲突保留 unknown |
| `probe` | 本机安装线索，与工程来源分别记录。拷贝到别的机器不会用新机器的版本给旧文件定版 |
| `candidates`、`protocol` | DAT 和库文件名仅用于定位。原生 LF 通过输入、结果、状态、时效和记录匹配初筛后才给出 lf-ac-csv-candidate，仍需校准。只有输入或检查未通过时，protocol 保留 unknown |
| `layout_fingerprint` | 已识别文件名、所用解码器、非空行列数集合等结构特征的摘要。末尾逗号产生的空列计入列数。相同摘要不能证明字段语义、单位或作业相同 |
| `input_hash`、`files` | 前者绑定实际输入文件内容，后者列出所读文件的字节数、时间与摘要。需结合原生作业名、计算时间与界面核对 |

`ok` 只表示已找到通过初筛的 LF 文件组。单独的工程标记可以存在于 `ok=false` 的报告中。未见可识别卡片、出现冲突或有不支持的记录时，先看 `issues` 和 `warnings`，不要根据软件版本猜测字段。

## 单位和方向校准

找一条基准电压明确、相角明显偏离零的实体母线，再选一条有可辨识损耗的在运交流支路。按原生 I、J 顺序和回路号填写，两端 P、Q 都以从各自母线流入支路为正。如果报表给的是沿 I 到 J 的送受电量，先把 J 端有功和无功同时换成流入支路的符号。支路类型填 `line` 或 `transformer`。母线和端点使用卡片编号。

以下是 `$HOME/PSASP-Work/reference.json` 的字段示例，数值只为说明格式。请用本机实测值替换，核对同一作业后才把 `confirmed` 改成 `true`。

```json
{
  "confirmed": false,
  "base_mva": 100,
  "bus": {"id": 2, "vm_pu": 0.99, "angle_deg": -2.3},
  "branch": {
    "kind": "line", "i": 1, "j": 2, "circuit": 1,
    "pi_mw": 20, "qi_mvar": 5, "pj_mw": -19.9, "qj_mvar": -4.8
  }
}
```

```powershell
python scripts/pf.py calibrate Job/Temp --root "$HOME/PSASP-Work" --options reference.json
```

可增加 `expected_case` 和 `expected_input_hash` 限定预期作业。默认 `max_age_hours` 为 168，`require_trace` 为 true。归档经核对可调整时效。确实没有可识别的迭代轨迹时，核实原生报告后可以显式设 `require_trace=false`，报告仍保留警告。已有末次失配超限、状态失败或新旧卡片混用时均停止。

工具核对 LF.L0 的容量基准，在电压 pu/kV、相角 deg/rad、功率 pu/MW、J 端 injection/through 的 16 种组合中逐项比对。参考支路两端有功应异号，有功损耗须大于 0.01 MW。绝对误差上限为电压 0.0005 pu、相角 0.005°、各端有功 0.005 MW、无功 0.005 Mvar。没有匹配或匹配不唯一时不出草案。零相角无法区分度和弧度，基准容量为 1 MVA 时也无法仅靠这些参考值区分功率单位。

唯一匹配后，再按[原生结果校验](native.md)完整回读全部结果，确认文件未变，方可生成 `profile.json` 草案。它绑定本次输入摘要和可识别的作业名。请再核对其他母线、支路和机组的原生报表，尤其是校准未覆盖的字段。新作业或输入有变动时重新核对。校准不代表重新计算、版本认证或对任一厂商程序的实机验收。

## 公开证据的适用范围

[公开 DAT 样本](https://github.com/xxh0523/Py_PSOPS/blob/main/sample/628ieee39/ieee-39.origin.DAT)文件头为 PSASP6.21 LF，而[同仓库配置](https://github.com/xxh0523/Py_PSOPS/blob/main/config.txt)选择 PSASP628。由此只记录 6.x 家族提示，不能凭文件头锁定具体补丁。这里只核对文件标记。

[7.0 用户日志](https://tech.cepsc.com/thread-95085-1-1.html)出现 .pro 工程。[7.4 社区项目](https://github.com/CodexNewty/psasp-course-toolkit/blob/main/psasp_data.py)描述了 .psasp 与 db 下的 MyISAM 表文件。两类标记不保证同时存在，也不能据此断言具体数据库布局。

[公开的 LF 字段表](https://github.com/liu2bao/PyPSASP/blob/master/PyPSASP/constants/const.py)列出 LF.L 系列、LF.LP 系列和 LF.CAL 的用途。[CN101692575B](https://patents.google.com/patent/CN101692575B/zh)给出 LF.L1 母线顺序号与线路端点的关系。这些公开资料未证明所有 6.x、7.x 和 7.4.1 安装具有相同接口。最终以现场同版本资料和同一作业的可复核记录为准。
