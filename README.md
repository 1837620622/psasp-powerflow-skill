<div align="center">

# PSASP Powerflow

**PSASP 7.4.1 原生仿真 · 科研论文与工程核验**<br>
Windows · Linux　/　CLI · MCP · Python API

[![Verify](https://github.com/1837620622/psasp-powerflow-skill/actions/workflows/verify.yml/badge.svg)](https://github.com/1837620622/psasp-powerflow-skill/actions/workflows/verify.yml)
[![Release](https://img.shields.io/github/v/release/1837620622/psasp-powerflow-skill?label=Release&color=116466)](https://github.com/1837620622/psasp-powerflow-skill/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.11%E2%80%933.13-35658B)](docs/clients.md)
[![MCP](https://img.shields.io/badge/MCP-on%20demand-34495E)](skills/psasp-powerflow/references/api.md)
[![License](https://img.shields.io/badge/License-Proprietary%20Commercial-8C2D19)](LICENSE)

[**v2.8.13 发行包**](https://github.com/1837620622/psasp-powerflow-skill/releases/download/v2.8.13/psasp-powerflow-skill-v2.8.13.zip)　·　[自动安装与自检（推荐）](docs/install.md)　·　[客户端](docs/clients.md)　·　[实机验收](docs/verification.md)　·　[代码接口](skills/psasp-powerflow/references/api.md)　·　[商业授权说明](docs/commercial-license.md)　·　[更新记录](CHANGELOG.md)

</div>

面向科研论文、学位课题与电力工程分析：在 PSASP 7.4.1 里检查潮流收敛、批量运行工况、核对导出表，并把结果整理成论文可用的三线表 Word、带公式 Excel 与 LaTeX。日常用 `pf.py` 的 44 条 CLI 命令按次执行；显式启用 MCP 时，默认只加载 11 个诊断与取证工具。

**电网图一律由真实软件原生导出**（PSASP 7.4.1 界面导图，或 OpenLoadFlow + PowSyBl 无头出图），本技能不含任何自绘示意图。优先适配 **PSASP 7.4.1**，可识别 6.x、7.x 工程线索；已在 Windows 实机完成两套作业求解、工程复开、软件直接导图及高清 PNG 转存核验。版本与软件范围见[兼容说明](docs/compatibility.md)。

## 解决什么问题

PSASP 的现场问题很具体：画面里看着有数，导出的表却全是零；一批开的工况要一个个在界面上点；算完的潮流和短路结果还得手抄进 Word 重新排三线表，抄错一列没人发现。这个技能把这段流程拆成能核对的动作：先查现场（不重算、不改原工程），需要时在本机确认后调用真实求解器，导出表逐列核对，图和报告从原生结果生成，交付前打包复验。

它不替 PSASP 做它做不到的事：不自绘电网图、不把截图转成矢量图、缺软件时不偷偷换引擎，结果算不算通过由核对项逐条决定，不靠一句「已检查」。

动手之前先看边界：

- PSASP 桌面、原生求解和原生导图需要 Windows + 本机 PSASP 7.4.1；Linux / macOS 能处理文件、运行 MCP 和独立原生引擎（PowSyBl），本机潮流入口要用授权的 Windows 环境。
- PowSyBl 无头路线需另装可选 `pypowsybl==1.16.1`。它由 OpenLoadFlow 求解，不等同于 PSASP 界面导图，两者在需要时可互相对账。
- 原生短路程序（`mscnew.exe`）的接口仍需 7.4.1 现场验收；整定、短路结果未经注册电气工程师或具备资质人员独立复核，不得用于实际电网调度或继电保护实装整定。

## 工作流程

```mermaid
flowchart TB
    subgraph L1["1 ｜ 任务入口：只识别任务，不执行求解"]
        U["用户原话<br/>route --request - 从标准输入读入"] --> R["route / psasp_route 分流<br/>缺软件或作业信息时只补齐所需信息"]
    end
    subgraph L2["2 ｜ 执行路线"]
        A["PSASP 7.4.1 原生路线<br/>WMLFRTMsg.exe -nw 求解 · slg 美化 · 原生 EMF 导图"]
        B["无头路线<br/>LF 卡 → xiidm → OpenLoadFlow / PowSyBl 自动避让出图"]
        C["独立计算与核对<br/>短路 · 继电保护整定 · bridge 跨引擎对比"]
    end
    subgraph L3["3 ｜ 核验与成稿"]
        D["回读校验<br/>temp · diagnose · audit · verify · sccompare<br/>逐表、逐项、逐读数核对"]
        E["学术报告<br/>GB/T 7713 五号三线表 Word · 带公式 Excel · LaTeX booktabs"]
    end
    R --> A
    R --> B
    R --> C
    A --> D
    B --> D
    C --> D
    D --> E
    E --> F["4 ｜ 交付：packagedelivery 白名单打包并解压复验 → cleanup 清空临时残余"]
```

几条贯穿全流程的规矩：

- **任务入口**：助手先用 `route --request -` 从标准输入读任务原话，路径单独传，不把原话拼进命令；MCP 会话里用 `psasp_route`。
- **本机确认**：任何真实计算（`native`、`batch`、`fieldtest`、`scnative`、`bridge`）都要本人先运行 `approve.py` 在本机确认，180 秒内可执行一次；改了输入、配置、引擎或批量计划就要重新确认。
- **原工程只读**：求解、修改、收图都写进新的工作目录，原 `Temp`、结果、图纸、备份和历史任务保留。
- **交付**：`packagedelivery` 按白名单打包，拦截 `.py`、缓存、日志和本机隐私路径，再独立解压复验；收尾 `cleanup` 清空临时残余。

## 出图示例（软件原生导出）

> 以下电网图与报告页面均由本机仿真引擎（**PSASP 7.4.1 `WMLFRTMsg.exe -nw`**、**OpenLoadFlow + PowSyBl**）配合本技能生成，并经逐读数、逐箭头自动核验，未做人工或 AI 重绘。页内预览统一使用白底 300 DPI 无损 PNG，在深色和浅色主题下都清晰；点击单线图可查看原始矢量 SVG 与校验摘要。

<p align="center">
  <a href="docs/media/grid5-psasp-matrix.svg"><img width="920" src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/grid5-psasp-matrix.png" alt="五级电压中文环网（500/220/110/35/10.5 kV）原生多站单线图，采用 PSASP 7.4.1 默认五档电压配色"></a>
  <br>
  <strong>五级电压中文环网单线图　·　500 / 220 / 110 / 35 / 10.5 kV</strong><br>
  <sub>PSASP LF 卡 → <code>xiidm</code> → PowSyBl（<code>style="psasp"</code>）原生导出　/　三绕组变三色绕组、双回联络线、无功电容与有功/无功双色箭头</sub><br>
  <sub><a href="docs/media/grid5-psasp-matrix.svg">查看原始 SVG</a>　·　<a href="docs/media/grid5-psasp-matrix.json">校验摘要与 SHA-256</a></sub>
</p>

<p align="center">
  <a href="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/ieee30-psasp-nad.png"><img width="920" src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/ieee30-psasp-nad.png" alt="IEEE 30 节点环网全网潮流分布图（PSASP 配色，300 DPI）"></a>
  <br>
  <strong>IEEE 30 节点环网全网潮流分布图（PSASP 配色，300 DPI）</strong><br>
  <sub>OpenLoadFlow 交流潮流 + 自动避让的白底图例卡片　/　30 节点无重叠、无压线、无 <code>NaN</code></sub>
</p>

<table>
<tr>
<td width="50%" align="center" valign="top">
  <a href="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/ieee14-psasp-nad.png"><img src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/ieee14-psasp-nad.png" alt="IEEE 14 节点标准系统全网潮流分布图（PSASP 配色，300 DPI）"></a>
  <br>
  <strong>IEEE 14 标准系统全网潮流图（300 DPI）</strong><br>
  <sub>PSASP 电压配色 + 宋体/Times New Roman 学术字体</sub>
</td>
<td width="50%" align="center" valign="top">
  <a href="docs/media/ieee30-s6-psasp.svg"><img src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/ieee30-s6-psasp.png" alt="IEEE 30 节点 S6 枢纽变电站三电压等级（132/33/1 kV）原生单线图"></a>
  <br>
  <strong>IEEE 30 枢纽站 S6 三电压等级单线图（132 / 33 / 1 kV）</strong><br>
  <sub><a href="docs/media/ieee30-s6-psasp.svg">查看原图 SVG</a>　·　<a href="docs/media/ieee30-s6-psasp.json">校验摘要与 SHA-256</a></sub>
</td>
</tr>
</table>

<table>
<tr>
<td width="44%" align="center" valign="middle">
  <a href="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/cn-5v-ring-nad.png"><img src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/cn-5v-ring-nad.png" alt="五级电压中文环网全网潮流分布图（500/220/110/35/10.5 kV，300 DPI）"></a>
</td>
<td width="56%" valign="middle">

**五级电压中文环网全网潮流图（PSASP 7.4.1 配色）**

左图由五级电压中文算例经 `xiidm` 转为 IEC 1.17，再由 OpenLoadFlow 无头求解并自动避让导出，配色取自 PSASP 7.4.1 `system_slg.xml`：

| 电压等级 | PSASP 配色 | 算例节点示例 |
| --- | --- | --- |
| 500 kV 及以上 | 暗红 `#AA0000` | `华北枢纽变_500` |
| 220 kV | 紫红 `#AA007F` | `东郊主变_220`、`南城枢纽变_220` |
| 110 kV | 宝蓝 `#0000FF` | `西山变电站_110`、`高新区变_110` |
| 35 kV | 青蓝 `#00557F` | `工业园变_35` |
| 10.5 kV 及以下 | 深绿 `#005500` | `滨海电厂_10.5` |

- **精度核对**：三绕组变阻抗统一折算至星点额定基准，兼容 `i < 0`/`j < 0` 双方向与非 1.0 分接头，OpenLoadFlow 对账误差 `≤ 1e-6`；双绕组变经本机官方 `TESTPRO` 实机复核误差 `≤ 1e-7`。
- **文字避让**：内置 Liang-Barsky 线段碰撞检测、8 方位×4 圈距图例择优与三绕组变净距保护，支持直接注入原生 `.slg` 母线几何坐标。

[点击查看 300 DPI 原图](https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/cn-5v-ring-nad.png)

</td>
</tr>
</table>

<p align="center"><strong>PSASP 7.4.1 官方 <code>TESTPRO</code> 交直流混联电网实机求解 → GB/T 7713 五号三线表 Word 报告页面截图</strong></p>

<table>
<tr>
<td width="50%" align="center" valign="top">
  <a href="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/psasp741-testpro-report-p1.png"><img src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/psasp741-testpro-report-p1.png" alt="PSASP 7.4.1 官方 TESTPRO 实机交直流潮流学术 Word 报告第 1 页"></a>
  <br>
  <sub><strong>报告第 1 页</strong>：<code>WMLFRTMsg.exe -nw</code> 实机求解　/　有功闭合残差 <code>0.0000 MW</code>（含直流损耗 57.254 MW）</sub>
</td>
<td width="50%" align="center" valign="top">
  <a href="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/psasp741-testpro-report-p2.png"><img src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/psasp741-testpro-report-p2.png" alt="PSASP 7.4.1 官方 TESTPRO 实机交直流潮流学术 Word 报告第 2 页"></a>
  <br>
  <sub><strong>报告第 2 页</strong>：两行物理量表头　/　母线电压、交流支路与独立直流线路表（<code>DC222</code> 双极 1.2000 kA）</sub>
</td>
</tr>
</table>

## 快速开始

### 1. 安装：把这段发给电脑上的 Codex 或 Claude Code

```text
按 https://github.com/1837620622/psasp-powerflow-skill/blob/v2.8.13/docs/install.md 为当前用户安装或更新 PSASP Powerflow。先识别是否由 CC Switch 管理，校验发行包，装完检查实际安装位置的 CLI 和单次 MCP。告诉我版本、安装路径和自检结果，不启动 PSASP。
```

| 使用方式 | 安装 | 以后怎么更新 |
| --- | --- | --- |
| 交给本机助手处理 | 发上面这段话 | 再发同一段，保留本机设置和工程 |
| Windows CMD | 解压后运行 `01-install.cmd` | `04-update.cmd --check` 只查版本，`04-update.cmd` 升级并自检 |
| Linux / macOS 终端 | `sh 01-install.sh` | `sh 04-update.sh --check` 只查版本，`sh 04-update.sh` 升级并自检 |
| CC Switch | 添加 `1837620622/psasp-powerflow-skill`，选择 `main` 下的 `psasp-powerflow`。自动安装用 `--runtime-only`，手动运行 `01-install` 前设 `PSASP_RUNTIME_ONLY=1` | 从 CC Switch 检查并更新技能，`04-update` 同步运行环境，`scripts/cc_switch.py` 复核版本 |

[安装校验、CC Switch 导入及升级](docs/install.md) · [手动接入其他客户端](docs/clients.md)。已安装 v2.0 的用户首次升级按上表安装。普通安装完成后查看 `install-check.json`。只用脚本时不会启动常驻服务。

### 2. 第一次实机测试与正式出图

[已获授权用户下载 ZIP](https://github.com/1837620622/psasp-powerflow-skill/releases/download/v2.8.13/psasp-powerflow-skill-v2.8.13.zip) · [SHA-256](https://github.com/1837620622/psasp-powerflow-skill/releases/download/v2.8.13/SHA256SUMS.txt) · [版本说明](docs/release.md)

请先核对[商业授权与法律条款](#商业授权与法律条款)。Windows 请完整解压后运行。需要 Python 3.11 至 3.13，建议 3.12。首次安装需要联网获取依赖。

| 顺序 | 入口 | 在电脑上要做什么 |
| --- | --- | --- |
| 安装 | `01-install.cmd` | 双击，等待创建用户虚拟环境、检查依赖、短暂自检并生成客户端配置。以后可用 `04-update.cmd` 升级 |
| 实机测试 | `02-test.cmd` | 在 PSASP 打开已知作业，把对应的 Temp 副本拖到脚本上，也可以双击后选择。核对程序和工况，手动输入本轮确认串，按提示切回目标图窗 |
| 正式出图 | `03-collect.cmd` | 选择电气接线图、地理接线图、潮流分布图或多选。等程序给出保存路径，在原软件选择实际支持的格式逐张另存 |

测试后会打开本次文件夹。先看 **检查结果.txt**。默认工作区是 `%USERPROFILE%\PSASP-Work`。实机记录在 `runs`，原图按轮次保存到独立的收图目录。安装失败看 `%LOCALAPPDATA%\PSASP-Powerflow\logs`，实机失败优先检查本轮 `support.zip`，其他文件含现场数据，不随意上传。

- 第一次没有校准配置，也可以验证原生引擎及本次输出。成功时查看 `raw/原始结果.xlsx`，先保留原值。按同一作业核对单位、角度和两端方向后再生成换算表。
- 截图记录当前窗口，隔离重算不会刷新原工程。正式图纸保留另存文件的原始字节、摘要及收图清单。作业对应关系、箭头、图层和数字需要对照软件核实。
- Linux 用 `sh 01-install.sh`，默认工作区为 `$HOME/PSASP-Work`。可处理文件、运行 MCP 及独立原生引擎。PSASP 桌面和本机潮流入口需要授权的 Windows 环境。详见[路径、参数与实机排错](skills/psasp-powerflow/references/field.md)。

### 3. 接到 Codex 和其他客户端（MCP 按需启用）

安装器支持 Codex、Claude Code 和 Antigravity。Cursor、Devin CLI / Local、Pi、OpenCode、DeepSeek Harness（DSH）、VS Code 及其他兼容客户端可从工作区 `client-configs` 选取相应配置。云端会话无法直接看到本机桌面。安装和升级见[客户端配置](docs/clients.md)与[分客户端操作](docs/other-clients.md)。

平时只运行 `pf.py`。需要 MCP 时，可在 [Claude Code 子代理或 Codex 临时会话](docs/on-demand.md)里启用。安装器生成的 `client-configs/codex-mcp.toml` 默认设为 `enabled = false`。工具分组能缩短清单，仍需退出托管会话才能释放 SDK 占用的内存。

安装和升级会列出原有的用户级注册，见 `existing_mcp`。在完整解压目录执行 `python install.py unregister --client all` 只预览。确认移除某一个客户端的条目后，再按[移除步骤](docs/clients.md)操作。默认不注册，只有手动安装时显式设置 `PSASP_REGISTER_MCP=1` 才尝试注册。

长任务在单独线程串行执行，等待期间 MCP 可响应 ping。取消客户端等待后，已启动的同步任务可能继续运行，先核对日志再决定是否重试。PowSyBl 计算移入独立子进程，沿用本机单次确认，默认限时 120 秒。终端挑战只能防误操作，客户端拒绝规则和适用范围见[本机确认](skills/psasp-powerflow/references/consent.md)。

| 入口 | 适合的操作 |
| --- | --- |
| `pf.py` | 文件、批量工况、归档检查。普通 CLI 无需启动 MCP |
| `mcp_once.py` | 在一个进程内调用一个 FastMCP 工具，成功或出错后退出 |
| `mcp_server.py` | 由客户端托管 stdio。用 `PSASP_MCP_PROFILE` 选择 `inspect`、`audit`、`solve`、`draw`、`protect`、`deliver` 或 `all`。全组默认 43 项，另有 3 项窗口操作需要显式启用 |

在完整解压目录用安装好的 Python 执行一次诊断，不需要打开 PSASP。默认采用 `PSASP_WORKSPACE`，未设置时使用当前用户目录下的 `PSASP-Work`。

```powershell
$py = Join-Path $env:LOCALAPPDATA 'PSASP-Powerflow\venv\Scripts\python.exe'
& $py .\skills\psasp-powerflow\scripts\mcp_once.py psasp_doctor
```

例如可以这样交代任务，“先查 PSASP 的版本和当前作业。保留窗口与 Temp，查清导出的有功和无功为什么全是零，先别改工程。”

日常通过文件和脚本完成。批量工况先生成修改计划，再经确认调用原生程序。只有缺少接口、必须处理对话框或需要人工恢复时，才考虑 Computer Use。窗口写入默认关闭，另需明确原因和授权，详见[界面操作](skills/psasp-powerflow/references/desktop.md)。

### 4. 直接说要做的事

| 交代任务 | 助手接下来做什么 |
| --- | --- |
| 导出全是零，先查一下，别重算 | 定位作业，检查近期结果、迭代与全零信号，提示留存现场和核对所需的导出列 |
| 用这份工程做线路 N-1，再导出潮流分布图 | 列出工况计划，核对输入后再运行。完成后按图种从原软件收图 |
| 这台电脑上的 PSASP 是什么版本 | 检查本机程序和版本线索，冲突时列出候选路径 |
| 按参数表做 110kV 线路保护整定，出定值单和计算书 | 检查模型，算各运行方式短路电流，整定电流、零序、距离、变压器保护和重合闸，校验灵敏度与配合，生成学术三线表计算书、定值单与带公式 Excel；图形与曲线一律由真实软件原生导出 |
| 算短路电流并和 PSASP 原生结果对比 | 独立计算四种故障，原生结果按映射导入后逐项对比，两侧分开保存 |
| 用纯交流工程做无头 PSASP 配色 300 DPI 潮流图，输出三线表 Word、Excel 与 LaTeX，最后打包并清理 | 经 `xiidm` 导出后由 PowSyBl `style="psasp"` 无头求解与自动避让出图，生成无负零学术报告与 `.tex`，经 `packagedelivery` 拦截源码并独立复验后由 `cleanup` 清空临时残余 |
| 美化原生 `.slg` 单线图消除文字遮挡与斜线，并核对连接不变 | 检查评分、避让元件本体、导线母线端拉直并升级 Qt4 字号，输出新 `.slg` 副本并校验拓扑连接不变 |

助手先用 CLI 的 `route --request -` 从标准输入读取任务原话，路径单独传入，不把原话拼进命令。已有 MCP 会话也可用 `psasp_route`。识别任务时不执行求解，缺少软件或作业信息时只补齐所需信息。原工程只读，真实计算需要在本机确认当次输入。详见[命令与接口](skills/psasp-powerflow/references/api.md)。

#### 最大负荷和最小负荷潮流图

按[双工况核对](skills/psasp-powerflow/references/native.md#双工况核对)分别检查两份原生结果。flow-pair 支持先检查结果再收取两张原文件。正式图只用 PSASP 直接导出的文件。收图程序无法操作 PSASP，也无法单凭文件判断出图软件。

## 主要功能（v2.8.13）

<table>
<thead>
<tr>
<th width="19%">能力模块</th>
<th width="81%">实现与验收标准</th>
</tr>
</thead>
<tbody>
<tr>
<td><strong>图形输出</strong></td>
<td>已移除 <code>diagrams.py</code> 及全部自绘 SVG 逻辑，并加了防回退测试。仅保留两条来自真实软件的出图路线：① <strong>PowSyBl 无头出图</strong>：<code>style="psasp"</code> 使用 PSASP 7.4.1 五档电压配色（500/220/110/35/10 kV），宋体 + Times New Roman 字体栈（末尾回退 Noto Serif CJK SC/TC、Noto Sans CJK SC/KR、WenQuanYi Zen Hei）、白底圆角图例卡片、多方位自动避让排布与三绕组变净距保护，经本机无头 Edge/Chrome 导出 300/600 DPI 白底 PNG（单张上限 3200 万像素，超限按比例降低有效 DPI）并逐读数、逐箭头自动核验；② <strong>PSASP 界面导图</strong>：原生导出 <code>EMF</code>/<code>BMP</code>/<code>PNG</code>/<code>DXF</code>，其中 <code>EMF</code> 经 Windows GDI+ 转为 150/300/600 DPI 白底 PNG。</td>
</tr>
<tr>
<td><strong>PSASP 7.4.1 适配</strong></td>
<td><code>desktop.py</code> 新增只读 Qt 4.5 风险检测，默认跳过跨进程 MSAA 枚举（避免 <code>qtaccessiblewidgets4.dll</code> 触发 <code>0xc0000005</code>）；<code>WMLFRTMsg.exe</code> 默认附加 <code>-nw</code> 无弹窗参数；支持交直流潮流（<code>allow_dc=true</code> 解析 <code>LF.L4</code>/<code>LF.NL4</code>/<code>LF.NP4</code>）；修正短路核心为 <code>mscnew.exe</code>（移出马达启动 <code>wmms.exe</code>）并依官方 <code>AppInOutFile.xml</code> 补全 <code>ST.SCC</code>/<code>ST.S14</code>/<code>ST.S11</code> 等输入卡；支持 13 列 <code>STANA.DAT</code> + <code>STCRIT.RES</code> 暂稳曲线指标与 <code>SST.EG1</code> 小干扰阻尼分析；支持原生 <code>.slg</code> 全字节无损往返、元件避让、多段折线共享拐点拉直与 Qt4 字号升级，拓扑连接保持一致。</td>
</tr>
<tr>
<td><strong>学术报告输出</strong></td>
<td>输出国标 GB/T 7713 五号/小五号三线表 Word（消除 <code>-0.0000</code> 负零、两行“物理量/单位”表头、动态表号、宽表列宽归一化与表头/表注防拆页）、带公式的 Excel、以及 IEEE/SCI 可引用的 LaTeX <code>booktabs</code> 三线表（<code>.tex</code>）；内置双工况对比、调压/无功补偿前后对比、交直流独立表与 N-1 静态安全越限矩阵。</td>
</tr>
<tr>
<td><strong>交付打包</strong></td>
<td>过程脚本统一放在 <code>_psasp_tmp/&lt;用途&gt;/</code>；交付前由 <code>packagedelivery</code> 打包并检查 <code>.py</code>/缓存/日志/本机隐私路径（包括 <code>.docx</code>/<code>.xlsx</code>/<code>.svg</code> 的内嵌扫描；PDF 另解析 literal/hex 转义与 UTF-16BE 字符串，不解压 FlateDecode 压缩流），再独立解压复验（放行 <code>.tex</code>、官方 <code>SC.TMP</code> 与安全纯文本原生 <code>.svg</code>）；授权链路绑定 <code>slg_positions_sha256</code>，防止授权后修改坐标文件；最后由 <code>cleanup</code> 递归清空临时残余。</td>
</tr>
</tbody>
</table>

## 按任务查入口

| 要做的事 | 入口 | 交付物 |
| --- | --- | --- |
| 定位版本、工程、当前作业 | `discover`、`doctor`、`encoding`、`route`、`scan`、`detect` | 版本资源、文件特征、输入摘要、冲突提示 |
| 导出清零、疑似旧结果、计算不收敛 | `snapshot`、`temp`、`diagnose` | LF 文件副本、最后失配、文件时序、孤岛和零阻抗提示 |
| 核对单位与表格 | `calibrate`、`import`、`audit`、`diff` | 本次输入对应的配置、CSV、Excel、逐项差异 |
| 用本机 PSASP 重算 | `fieldtest`、`native`、`prepare`、`batch` | 独立工作目录、原生日志、负荷倍率和线路开断记录 |
| 修正已确认的参数 | `patch`、`restore` | 新输入、改动记录、反向修改副本 |
| 取图和选菜单 | `desktop`、`capture`、`menu`、`invoke`、`observe`、`act`、`export`、`collect` | 真实窗口 PNG、画布裁切或软件另存文件 |
| 已有动态结果和离线表 | `dynamics`、`database` | 暂态通道、小干扰模式、可识别的基础表 |
| 其他软件与交付校验 | `bridge`、`verify` | 独立引擎的原生结果、清单校验 |
| 电网建模与候选卡片 | `model` | 模型检查、电网原始参数表、原生导图清单、候选 LF/ST 卡片 |
| 短路计算与原生对比 | `shortcircuit`、`scnative`、`scimport`、`sccompare` | 短路电流计算表、原生导图清单、原生原始文件、导入结果、误差对比 |
| 继电保护整定与校验 | `setting` | 整定计算表（含公式）、定值单、校验表、学术三线表整定计算书、定值编制说明、复核报告 |
| 保护动作仿真 | `simulate` | 动作时序、切除时间、选择性判断 |
| 单线图解析与美化排版 | `slg` | 拓扑校验、0–100 美观评分、元件级字号放大、正交拉直与无冲突标注的原生 `.slg` 副本 |
| 功率平衡与学术报告 | `balance`、`report` | 全网功率平衡误差（含并联支路与直流损耗）、GB/T 12325-2008 电压合格率、GB/T 7713 五号三线表 Word、带公式 Excel、LaTeX booktabs（.tex）、双工况/调压补偿对比与 N-1 越限矩阵 |
| 交付打包与清理 | `packagedelivery`、`cleanup` | 拦截 Python/缓存/日志/隐私路径的交付 ZIP（含工程/SLG/潮流卡片/原生图解压复验）与临时目录清理 |
| 无头出图转换 | `xiidm` | 纯交流 `LF.L*` / `grid.json` → 标准 IEC `XIIDM 1.17` 与跨引擎映射（供 PowSyBl 无头求解与原生 SVG 出图校验） |

参数表格式、整定系数、校验规则、交付文件和原生短路对比流程见[建模、短路与整定](skills/psasp-powerflow/references/protection.md)。独立计算与 PSASP 原生结果分开保存，原生短路程序的接口仍需 7.4.1 现场验收。

### 整定时先看这三项

- 下级变压器没有保护条目时，程序仍按实际投运的绕组校核电流和距离Ⅱ段，后备时限配合未完成会单独列出。确实没有下级元件时，电流Ⅱ段按末端最小两相短路反推。
- 在校验表的“定值约束”页查各段顺序、动作时间、负荷阻抗和零序末段上限。不通过项同时写入定值单。读结果时一起看 `invariant_ok`、`skipped_stages`、`operating_ok` 和总判定 `ok`。
- 原有自定义判据若低于相应里程的下限会被拒绝。时间级差和可靠系数以系数表的允许范围为准，距离Ⅱ段躲变压器对侧故障的系数名为 `krel_z2_transformer`。

### 四套继电保护算例

原来的两套电网作为反例保留。新增两套独立正例，四套均使用默认系数和判据。工具自检通过代表命令、文件和校验流程可用。整定是否满足要求请看 `protection_review` 中各自的 `setting_ok`。

| 合成算例 | 原始未通过 | 合并同一范围的重复提示后 | 优先复核 |
|---|---:|---:|---|
| 辐射网 | 6 | 4 | P2、P3 线首电流，P2 变压器对侧短路，P1 零序分流 |
| 双回线与三绕组 | 12 | 11 | 双回分流、相继动作、零序方向、三绕组中压侧 |
| 短主干辐射网 | 0 | 0 | 74 项静态校验，18 项对端接地检查 |
| 分段母线双回线 | 0 | 0 | 138 项静态校验，32 项对端接地和 80 项相继跳闸检查 |

原始双回线另有 2 次距离Ⅰ段越区、6 次误切健全线路。打开校验表的“对端接地”和“相继跳闸”页，可查看故障位置、阻抗圆裕度、起动保护和跳闸时刻。只看静态通过数会漏掉误跳。新算例中四个末端零序Ⅱ段恰好达到下限，仍需结合实际误差复核。

[四套参数与逐项对照](docs/paired-studies.md) · [逐项查看故障点、计算式和未核实条件](docs/relay-audit.md) · [核对运行目录与实机结果](docs/verification.md)

打开灵敏度及配合校验.xlsx 的异常定位页，按原记录序号追溯。方向复核页中的候选值不替换定值。程序不自绘示意图；接线图、潮流/短路分布图及保护曲线一律由 PSASP / `curve.exe` / 显式选用的 PowSyBl 等真实软件原生导出。

### 短路结果怎样算核对通过

打开复核报告，先看未匹配故障点和导入问题，再看相对偏差。举例来说，导入 10 个故障点，9 个吻合、1 个母线名对不上，整体核对仍然不通过。保留原表的 0。三相 3I0 和非三相短路容量留空时单列不适用，其他必需值缺失、公式或换算错误会给出行号。只抽查部分母线时，报告会说明还有多少独立计算点未抽查。

| 你要做的事 | 工具会怎样处理 |
| --- | --- |
| 只看已有短路结果，不重算 | 保留当前作业，核对指定的导出表或封存结果 |
| 只用 PSASP 做短路计算 | 定位本机作业，核对授权、程序和输入卡，收集原始输出 |
| 用参数表独立算短路，再和原生结果比较 | 分开保存两侧结果，按运行方式、故障位置和类型逐项核对 |
| 只按最小运行方式编制定值 | 短路汇总、手算、整定书和编制说明沿用选定方式，列出未整定项 |

旧表升级时，请明确填写电流单位和列名。标幺电流还需要基准容量与每行的基准电压。判定范围和文件要求见[原生短路结果核对](skills/psasp-powerflow/references/protection.md)。

## 无头出图与 PowSyBl（不启动桌面 GUI）

| 路线 | 是否启动桌面软件 | 出图来源与正确性保证 | 适用场景 |
| --- | --- | --- | --- |
| **PowSyBl 原生无头出图（`xiidm` → `bridge`）** | **否（全无头）** | 由 **OpenLoadFlow + PowSyBl Diagram** 直接导出 `single-line.svg` / `multi-station.svg` / `network-area.svg`；支持 `style="psasp"` 五档电压配色、自动避让排布与 300/600 DPI 白底 PNG（单张上限 3200 万像素，超限按比例降低有效 DPI）；开启 `checks=true` 自动逐图元核验有功/无功读数、测量类型与箭头方向（含 `-0`），写入 `diagram-verification.json` | 不想启动桌面软件、CI/服务器批量出图、期刊论文插图与跨引擎潮流对账（需另装可选 `pypowsybl==1.16.1`，不等同于 PSASP 界面导图） |
| **PSASP 原生导图 + 无头高清预览** | 仅导图环节需在 PSASP 窗口点选（求解与 `.slg` 美化均无头） | 经 PE 检查，PSASP 7.4.1 的 `PSASP.exe` / `SLGUiLib.dll` / `curve.exe` 是 32 位 Qt4 GUI 程序，没有无头导图命令行；`WMLFRTMsg.exe -nw` 默认无弹窗求解，`desktop.py` 默认跳过 Qt 4.5 跨进程 MSAA 防崩溃。流程：“无头 `WMLFRTMsg.exe -nw` 求解 → 无头 `slg` 美化（12 pt 元件级字号）→ PSASP 原生导出 `EMF` → 无头 GDI+ 300/600 DPI 转 PNG 预览” | 需要 PSASP 原生主接线图风格的课程设计、科研论文与正式交付 |

### PowSyBl 无头路线：IEEE 14 节点算例

<p align="center">
  <a href="docs/media/ieee14-s1-s3.svg"><img width="900" src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/ieee14-s1-s3.png" alt="PowSyBl 直接导出的 IEEE 14 节点网络 S1、S2、S3 变电站单线图，含潮流方向及读数"></a>
  <br>
  <strong>IEEE 14　·　S1 / S2 / S3　·　135 kV</strong><br>
  <sub>OpenLoadFlow 交流潮流　/　PowSyBl 原生多站单线图　/　黑色为有功，蓝色为无功</sub>
</p>

<div align="center">

[查看原始 SVG](docs/media/ieee14-s1-s3.svg)　·　[查看软件导出的图元数据](docs/media/ieee14-s1-s3.json)　·　[复核读数与箭头](tools/check_powsybl.py)

</div>

需要这个接口时，在手动运行 `01-install.cmd` 或 `sh 01-install.sh` 前设置 `PSASP_WITH_POWSYBL=1`。自动安装器和更新器只处理基础依赖。下面使用 PowSyBl 自带的 IEEE 14 节点网络跑一次交流潮流，核对母线功率平衡、支路潮流和端点，导出本节三站合图、VL4 和 VL5 单线图、全网区域图及原生图元数据。沿用上面 PowerShell 中的 `$work`、`$py` 和 `$pf`。

```powershell
@'
{"checks":true,"containers":["VL4","VL5"],"nad":true,"matrix":[["S1","S2","S3"]]}
'@ | Set-Content (Join-Path $work 'ieee14.json') -Encoding utf8
& $py .\skills\psasp-powerflow\scripts\approve.py bridge --engine powsybl --root $work --options ieee14.json
if ($LASTEXITCODE -ne 0) { throw '未获得本次计算许可' }
& $py $pf bridge --engine powsybl --root $work --options ieee14.json --confirm
```

查看本轮目录中的 `validation.json` 和 `diagrams.csv`。如需 PSASP 7.4.1 五档电压配色、宋体 + Times New Roman 字体栈（末尾回退 Noto Serif CJK SC/TC、Noto Sans CJK SC/KR、WenQuanYi Zen Hei）、多方位自动避让的图例卡片，并同时无头导出 300/600 DPI 白底 PNG，可在配置 JSON 中加入 `"style": "psasp"`、`"export_png": true`、`"png_dpi": 300`（可选传入 `"slg_positions": "pos.json"` 对齐 `.slg` 母线几何坐标，且受 `slg_positions_sha256` 授权防篡改保护）。未给限值时记录缺项。PNG 转存（SVG 无头光栅化与 GDI+ EMF 转存相同）单张上限为 3200 万像素（`deliver.py` 的 `max_pixels = 32_000_000`）：按目标 DPI 估算的像素超过上限时，按比例缩小画布并同步降低有效 DPI，返回值里的 `dpi`、`width`、`height` 和 PNG 的 `pHYs` 都是实际生效值，例如大幅面图请求 600 DPI 时可能只有约 150 DPI 或更低。要在 PNG 里保留 600 DPI 的原生像素，需缩小图纸物理幅面或拆成多张导出。全网区域图是电网拓扑，不能用作地理位置图。已有两份对应的真实算例时，可按[Python 和 MCP 对照接口](skills/psasp-powerflow/references/api.md)显式映射母线和支路，比较电压、相对相角、两端有功和无功。

### 图上显示为零，怎样核对原值

<table>
<tr>
<td width="42%" align="center"><a href="docs/media/ieee14-vl4.svg"><img width="345" src="https://raw.githubusercontent.com/1837620622/psasp-powerflow-skill/showcase-media/ieee14-vl4.png" alt="VL4 电压等级的原生单线图"></a></td>
<td width="58%">

**VL4　/　T4-9-1 变压器**

在左侧原图上，无功显示为 <code>−0</code>。对应的原始结果是 <strong>−0.428 Mvar</strong>。图面取整后保留了流入方向。判断导出清零前，先核实显示精度和软件内的原始数值。

这张图有 12 处功率读数，本节三站图有 26 处。单独运行 <code>tools/check_powsybl.py</code> 可用本机引擎逐项复核读数、箭头方向和图元编号。本版发布流程没有重跑该算例。

[原始摘要](docs/media/ieee14-vl4.json) · [验证流程](docs/verification.md)

</td>
</tr>
</table>

## 工作目录和自动清理

临时检查优先通过标准输入执行。新建过程辅助脚本统一放在工作区的 `_psasp_tmp/<用途>/`（旧版“临时文件”目录也可安全清理）。客户交付前使用 `packagedelivery` 做白名单打包，拦截 `.py`、缓存、日志和本机隐私路径，并自动解压复验工程、DB、SLG、潮流卡片与原生图；最后运行 `cleanup` 清空临时残余。详见[托管临时目录与清理规则](skills/psasp-powerflow/references/cleanup.md)。

工作目录以用途开头，不加日期，也不用数字给目录排序。每次运行生成独立短标识，按返回的 `run` 找结果，按 `manifest.json` 里的 `utc` 查时间。旧目录可以按原路径核验，无需重命名。

| 路径示例 | 保留什么 |
| --- | --- |
| `runs/diagnose-a1b2c3d4e5f6` | 诊断结果、问题清单和校验记录 |
| `runs/fieldtest-b4f8c73a19de` | 原始卡片、计算日志、截图和排错包 |
| `runs/batch-c61a425d73fe/case-001` | 本次批量里的一个工况和它的计算依据 |
| `收图-d7a19b84ce35` | 原软件另存的图纸及核验副本 |

PSASP 求解、外部子进程计算和实机窗口取证各自使用新建的 `scratch-` 临时目录，进程结束或超时后尝试清理。遇到文件占用、链接或目录被换掉时会提示。PSASP 的 `native-run.json` 记录本轮清理状态和已清理的文件字节数。工程 `Temp`、`native-temp`、结果、图纸、备份和历史任务均保留。不会扫描或清空系统临时目录，也不会终止用户打开的软件。

## 出问题时：画面还在，导出却没了

如果画面还有数，先保存当前图窗和作业副本，暂缓切换、清空或重算。在解压目录打开 PowerShell，确认图形程序位置，把下方路径换成本机实际文件。运行后有 5 秒切回 PSASP。取图只针对已核实的窗口。

```powershell
$work = if ($env:PSASP_WORKSPACE) { $env:PSASP_WORKSPACE } else { Join-Path $HOME 'PSASP-Work' }
$py = Join-Path $env:LOCALAPPDATA 'PSASP-Powerflow\venv\Scripts\python.exe'
$pf = '.\skills\psasp-powerflow\scripts\pf.py'
$env:PSASP_UI_EXE = 'D:\Apps\PSASP7\PSASP.exe'
& .\skills\psasp-powerflow\scripts\capture.ps1 -Root $work -Python $py
& $py $pf snapshot Job/Temp --root $work
& $py $pf detect Job --root $work
& $py $pf diagnose Job/Temp --root $work
```

分别打开截图和诊断命令输出的 `run` 目录。`screenshot.png` 保留整窗，`view.png` 保留客户区或指定裁切范围。要原始矢量图，就先运行 `& $py $pf export line.emf --root $work`，再在软件里把图另存到工作区的 `line.emf`，文件名要新建，扩展名要选该版本实际支持的格式。工具只接收文件，不把截图转成矢量图。

若卡片里有数，跟着[校准说明](skills/psasp-powerflow/references/protocol.md)确定电压、相角、功率和支路方向，再按[表格核对](skills/psasp-powerflow/references/audit.md)查零值落在哪一列。若卡片已经被覆盖，先找原作业备份或在本机重算，不能凭截图补齐其余结果。

## 仓库结构

```text
psasp-powerflow-skill/
├── 01-install.cmd / 01-install.sh      # 创建用户虚拟环境、安装依赖、自检并生成客户端配置
├── 02-test.cmd                         # 第一次实机测试：读取 Temp 副本并生成检查结果
├── 03-collect.cmd                      # 正式收图：由 PSASP 另存原生图后收取并核验
├── 04-update.cmd / 04-update.sh        # 升级并自检
├── install.py · selfcheck.py           # 安装器与自检入口
├── skills/psasp-powerflow/
│   ├── SKILL.md                        # 技能入口：操作顺序与硬规则
│   ├── scripts/                        # pf.py、mcp_server.py、mcp_once.py、approve.py、pfkit/
│   ├── references/                     # 按需阅读：接口、原生、保护、清理、确认、桌面等
│   └── assets/                         # 图标、本机配置模板、选项与 schema
├── docs/                               # 安装、客户端、兼容性、验证、商业授权等文档
├── tools/                              # 打包、自动安装、PowSyBl 核对与 CI 脚本
└── tests/                              # 单元与契约测试
```

## 从 v1.1 升级

| 使用场景 | v2 系列的变化 |
| --- | --- |
| 原先用 MCP 查作业状态 | 旧 `psasp_diagnose` 改用 `psasp_temp`。旧 `psasp_inspect_faults` 改用 `psasp_diagnose` |
| 导出表核对 | 明确指定 `columns`。检查 `unchecked_columns`，避免把电压一致当成功率也一致 |
| 运行求解器 | [本人在本机确认](skills/psasp-powerflow/references/consent.md)后 180 秒内可执行一次。改动输入、配置、引擎或批量计划后重新确认 |
| 查故障或看长表 | 归档过期提示警告，继续检查全零。摘要标记 `truncated`，用 `psasp_read_page` 分页读已封存的本版结果 |
| 批量开断 | 有明确证据的不收敛和解列会单独计数，再跑下一项。未知或运行故障停批，未执行工况列入 `unexecuted` |

保留旧目录和原始卡片。跨版本的封存目录不能直接当作本版计算基准，需用本版重新核对并导入原生记录。7.4.1 的现场步骤和脱敏反馈要求见[验证说明](docs/verification.md)。

## 进一步使用

- [操作顺序](skills/psasp-powerflow/SKILL.md) · [原生潮流和批量工况](skills/psasp-powerflow/references/native.md) · [菜单和按钮](skills/psasp-powerflow/references/navigation.md) · [截图和画布](skills/psasp-powerflow/references/desktop.md)
- [暂态与小干扰](skills/psasp-powerflow/references/dynamics.md) · [MATPOWER、OpenDSS、PowSyBl](skills/psasp-powerflow/references/bridges.md) · [参考项目与贡献说明](CONTRIBUTORS.md)

## 商业授权与法律条款

作者 [传康Kk](https://github.com/1837620622)（Copyright © 2026，保留所有权利）。本项目原创部分为**公开展示源码的专有商业软件，非开源**。代码可见仅用于查阅与评估，不构成安装、运行、复制、修改、分发或商用的默示许可。

| 授权等级 | 适用对象 | 允许用途与交付要求 |
| --- | --- | --- |
| **个人非商业 / 学术研究授权** | 高校师生、独立研究人员 | 仅限本人非营利课程学习、学术研究、硕博论文与期刊实验核验；**严禁付费代做或共享** |
| **商业单席位 / 团队内部授权** | 企业工程师、设计院、咨询团队 | 按书面合同约定席位与期限开展内部计算与项目分析；对客户仅交付模型、原生图与报告，**严禁交付源码或脚本** |
| **商业集成 / OEM / 机构培训授权** | 软件平台、培训机构、多部门企业 | 平台接口集成、产品内嵌、教学课程与定制开发，须单独签署专项商业合同 |

- **书面分级授权**：以上三级均须事先取得作者签发的书面授权函（含主体、等级、席位、期限、版本与授权编号）。平台内 Fork、Star 或查看代码本身不构成运行、修改、二次分发或商业使用许可。
- **严禁行为**：未经书面授权，严禁付费代做、有偿咨询、商业培训、转售分许可、去除署名、换名二发/上架第三方市场、爬虫批量抓取及用于语料库或 AI 大模型训练/微调/蒸馏，亦禁止绕过本软件安全门禁或第三方软件许可限制。
- **商业交付隔离**：经授权对外交付时，仅交付独立电网模型、真实软件原生图与计算分析报告，严禁向终端客户交付本软件 Python 源码、内部脚本、缓存日志或授权凭证。
- **第三方自备与安全红线**：本软件不含 PSASP 等任何厂商软件、加密狗或商业数据，与各厂商无官方隶属关系；按“现状（AS IS）”提供，输出严禁未经注册电气工程师或具备资质人员独立复核直接用于实际电网调度、继电保护实装整定或其他安全关键决策。
- **法律适用与追责**：适用中华人民共和国法律，争议由作者所在地有管辖权的人民法院管辖；侵权或超范围使用将自动终止授权并保留公证取证、平台投诉下架及诉讼追偿权利。

如需申请书面授权，请按 [商业授权说明](docs/commercial-license.md#六商业--学术授权申请信息模板) 中的模板填写主体、授权等级、席位与用途后联系作者 [传康Kk](https://github.com/1837620622)。完整正式条款见 [LICENSE](LICENSE)、[商业授权说明](docs/commercial-license.md) 及 [第三方声明](THIRD_PARTY_NOTICES.md)。
