"""Map operator requests to supported tools. Only local, read-only preflight runs here."""
from __future__ import annotations

import re
import stat
import unicodedata

from . import native, operations, route
from .common import check, inside

_NAMES = {
    "psasp": r"psasp|pasasp|电力系统分析综合程序",
    "matpower": r"matpower",
    "powsybl": r"(?:py)?powsybl|openloadflow",
    "opendss": r"open\s*dss",
    "powerfactory": r"power\s*factory|digsilent",
    "powerworld": r"power\s*world",
    "psse": r"pss\s*/?\s*e(?![a-z])",
}
_DRAWINGS = {
    "电气接线图": r"电气(?:主)?接线图|主接线图|单线图|single[ -]line|\bsld\b",
    "地理接线图": r"地理(?:接线)?图|geographic(?:al)? diagram",
    "潮流分布图": r"潮流(?:分布)?图|(?:power|load) flow diagram",
}
_DYNAMIC = {"ST.CAL", "STANA.DAT", "SST.CAL", "SST.EG1"}
_CARDS = native.INPUTS | native.RESULTS | _DYNAMIC
_ENGINES = {"powsybl", "opendss", "matpower"}
_NO_RUN = (
    r"(?:不要|不用|不想|别|不许|禁止|暂不|无需|不需要|不做|不再|先不|只查|仅检查|只看)"
    r"(?!\s*(?:截图|截屏|截取)\s*[,。;]).{0,16}(?:算|跑|仿真|求解|运行|执行|实机|启动)|"
    r"(?:do\s+not|don['’]t|never)\s+(?:re[- ]?)?(?:run|solve|execute|start|calculate)|"
    r"只读|read[ -]only|不(?:重算|运行|求解|仿真|执行)")
_REVIEW = (r"(?:只|仅)(?:检查|查看|查|看|核对|确认).{0,15}(?:n\s*-\s*1|开断|工况|批量)|"
           r"(?:看|查|核对|确认).{0,20}(?:潮流计算结果|潮流结果|计算报告|计算日志)")
_NO_CAPTURE = (
    r"(?:(?:不要|别|禁止|无需|不需要|不用|不许|不允许|不想)[^,。;]{0,16}|不(?:再|先)?)(?:截图|截屏|截取.{0,8}(?:画面|窗口|屏幕))|"
    r"(?:no|without|do\s+not|don['’]t|never)\s+(?:take\s+)?(?:a\s+)?(?:screenshots?|screen capture)")
_NO_DESKTOP = (
    r"(?:不要|别|禁止|无需|不需要|不用|不许|不允许|不想|避免|不)(?:再|去|使用|用)?\s*"
    r"(?:(?:操控|操作|控制|打开|点击|动|接管)\s*)?(?:电脑|桌面|窗口|界面|鼠标|gui|computer\s*use)|"
    r"只(?:用|走)(?:后台|命令行|脚本)|\b(?:headless|no gui|no desktop)\b")
_FIRST_CAPTURE = (
    r"(?:先|提前|优先|立即|马上)[^,。;]{0,8}(?:截图|截屏|留图|截取.{0,8}画面)|"
    r"(?:screenshot|screen capture) first|first.{0,10}(?:screenshot|screen capture)")
_TOOLS = {
    "snapshot": ("inspect", "psasp_snapshot"), "diagnose": ("inspect", "psasp_diagnose"),
    "discover": ("inspect", "psasp_discover"), "encoding": ("inspect", "psasp_encoding"),
    "capture": ("draw", "psasp_window"), "collect": ("draw", "psasp_collect_drawings"),
    "import": ("audit", "psasp_import"), "audit": ("audit", "psasp_audit_export"),
    "diff": ("audit", "psasp_compare"), "dynamics": ("audit", "psasp_dynamics"),
    "calibrate": ("audit", "psasp_calibrate"), "verify": ("inspect", "psasp_verify"),
    "native": ("solve", "psasp_native"), "bridge": ("solve", "psasp_bridge"),
    "fieldtest": ("solve", "psasp_fieldtest"), "prepare": ("solve", "psasp_prepare"),
    "batch": ("solve", "psasp_batch"),
    "model": ("protect", "psasp_model"), "shortcircuit": ("protect", "psasp_short_circuit"),
    "scnative": ("protect", "psasp_sc_native"), "scimport": ("protect", "psasp_sc_import"),
    "sccompare": ("protect", "psasp_sc_compare"), "setting": ("protect", "psasp_setting"),
    "simulate": ("protect", "psasp_simulate"),
    "slg": ("draw", "psasp_slg"), "balance": ("audit", "psasp_balance"),
    "report": ("audit", "psasp_report"),
    "packagedelivery": ("deliver", "psasp_package_delivery"),
    "cleanup": ("deliver", "psasp_cleanup"),
    "xiidm": ("draw", "psasp_xiidm"),
}
_PROTECT = ("setting", "shortcircuit", "simulate", "model")
_MODEL_SUFFIX = (".json", ".xlsx", ".xlsm")


def _normalize(request):
    check(isinstance(request, str) and 0 < len(request.strip()) <= 12000, "任务描述需为 1 至 12000 个字符")
    return unicodedata.normalize("NFKC", request).casefold().translate(str.maketrans(
        "−–—電線圖機試壓當畫輸檢轉碼導穩態許與處開負載斷計數運顯異檔對較結果",
        "---电线图机试压当画输检转码导稳态许与处开负载断计数运显异档对较结果"))


def _intent(text):
    def has(pattern):
        return re.search(pattern, text) is not None

    # Failures take precedence over the verbs in an incident description.
    if has(r"原理|推导|理论题|什么是|what is|explain the theory"):
        return "theory"
    if has(r"乱码|编码|gbk|gb18030|utf-?8|encoding|mojibake"):
        return "encoding"
    if has(r"清理|整理.{0,8}(?:文件夹|目录|临时)|删除临时|clean\s*up"):
        return "cleanup"
    if has(r"打包交付|客户交付|交付包|package\s*delivery"):
        return "packagedelivery"
    if has(r"美化.{0,8}(?:单线图|接线图|slg)|(?:单线图|接线图|slg).{0,8}(?:检查|体检|美化|排版)|(?:提取|导出).{0,8}slg.{0,6}坐标"):
        return "slg"
    if has(r"无头出图|不启动软件.*出图|转\s*xiidm|xiidm|powsybl.*出图|headless.*(?:diagram|svg|plot)"):
        return "xiidm"
    if has(r"功率平衡|网损核算|电压合格率|voltage compliance"):
        return "balance"
    if not has(_REVIEW) and not has(_NO_RUN) and has(r"(?:生成|导出|制作|编写|出具|输出).{0,10}(?:潮流.{0,8}(?:报告|分析书|三线表)|三线表)|潮流.{0,8}(?:分析报告|分析书|三线表)"):
        return "report"
    if has(r"保护动作仿真|动作时序|动作过程|保护.{0,6}仿真|跳闸.{0,6}重合|protection (?:operation|simulation)"):
        return "simulate"
    if has(r"整定|定值|继电保护|保护配合|配合校验|灵敏度|灵敏系数|距离保护|零序(?:电流)?保护|电流保护|三段式|"
           r"重合闸|差动保护|计算书|relay setting|protection setting"):
        return "setting"
    if has(r"短路|故障电流|short[- ]circuit|fault current"):
        return "shortcircuit"
    if has(r"建模|建立.{0,6}(?:模型|工程)|参数表|生成.{0,6}卡片|网络模型|grid model"):
        return "model"
    if not has(_NO_RUN) and has(r"实机测试|现场验收|实机验收|field\s*test"):
        return "fieldtest"
    if has(r"(?:检测|检查|查看|识别|寻找|查找|找不到|装没装|有没有).{0,16}(?:安装|版本|引擎|装好)|安装路径|是否安装|installation"):
        return "discover"
    if has(r"暂态|小干扰|小信号|特征值|阻尼比|(?:s?st\.(?:cal|eg1)|stana\.dat)|small[ -]signal|transient"):
        return "dynamics"
    if has(r"两次.{0,10}(?:对比|比较|差异)|对比两次|compare (?:two )?runs|\bdiff\b"):
        return "diff"
    if has(r"核验清单|校验清单|验证封存|verify (?:the )?(?:run|manifest)"):
        return "verify"
    if has(r"清零|全[是为变成了]*[0零]|对不上|导出.{0,16}(?:丢失|没了|不一致|空白|无数据|为空)|核对.{0,8}(表|导出)|报表核对|all zeros?|mismatch.{0,12}export|audit export"):
        return "audit"
    if has(r"不收敛|未收敛|没收敛|失配|解列|孤岛|零阻抗|算不出来|算不出|不平衡|not converge|non.?conver|diverg|failed to converge"):
        return "diagnose"
    if has(r"校准|功率方向|单位换算|calibrat"):
        return "calibrate"
    if has(r"导入.{0,12}(?:卡片|结果|潮流)|import results?"):
        return "import"
    if has(r"(?:不(?:要|用|做)|别|禁止|无需).{0,7}(?:n\s*-\s*1|开断|批量)"):
        return "export" if has(r"(?:导出|另存).{0,12}图") else "diagnose"
    if has(_REVIEW):
        return "diagnose"
    if has(r"n\s*-\s*1(?!\d)|开断|批量|负荷倍率|批处理|contingenc|outages?|batch"):
        return "batch"
    if not has(_NO_CAPTURE) and has(r"截图|截屏|截取.{0,8}画面|screenshot|screen capture"):
        return "capture"
    if has(_NO_RUN) and has(r"(?:导出|获取|另存|保存).{0,12}图|图.{0,8}(?:保存|另存|导出)|出图"):
        return "export"
    if has(_NO_RUN):
        return "diagnose"
    if has(r"检查.{0,10}潮流|查.{0,8}日志|排查|诊断|查错|看.{0,6}(?:收敛|故障)|diagnos|troubleshoot"):
        return "diagnose"
    if len(_flow_cases(text)) == 2 and has(r"(?:计算|跑|求解).{0,24}潮流"):
        return "solve"
    if has(r"潮流计算|计算.{0,6}潮流|(?:跑|重算|求解|算一下|算下|算网络).{0,10}潮流|做(?:个|一下)?(?:网络|电网)?潮流(?!图|分布图)|重算|跑一下|运行仿真|run.{0,18}(?:flow|solver)|solve (?:the )?(?:case|model)|算这个"):
        return "solve"
    if has(r"接线图|潮流图|潮流分布图|地理图|单线图|出图|导.{0,8}图|导出.{0,6}画面|原图|diagram|\bsld\b"):
        return "export"
    if has(r"潮流|lf\.(?:l|cal)|psasp|pasasp|temp.{0,4}(?:目录|作业)|power flow|load flow"):
        return "diagnose"
    return "unknown"


def _jobs(root):
    """Find LF or stability evidence at root, Job or Job/Temp. Ignore generated runs."""
    candidates = []
    visited = 0
    pending = [(root, 0)]
    while pending:
        folder, depth = pending.pop()
        marked = False
        for child in folder.iterdir():
            visited += 1
            check(visited <= 5000, "工作区项目过多，请明确指定工程路径")
            if child.name.startswith(".") or child.name.casefold() in {
                "runs", "client-configs", "exports", "临时文件", "_psasp_tmp", "__pycache__"
            }:
                continue
            info = child.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                continue
            if stat.S_ISDIR(info.st_mode) and (depth == 0 or depth == 1 and child.name.casefold() == "temp"):
                pending.append((inside(root, child.relative_to(root)), depth + 1))
            elif stat.S_ISREG(info.st_mode) and child.name.upper() in _CARDS:
                marked = True
        if marked:
            candidates.append(folder)
    return sorted(candidates)


def _select(root, path, text):
    if path is not None and not path.is_dir():
        return path, []
    base = path or root
    jobs = _jobs(base)
    if len(jobs) > 1:
        named = [job for job in jobs if job != base and job.relative_to(base).parts[0].casefold() in text
                 and job.relative_to(base).parts[0].casefold() != "temp"]
        if len(named) == 1:
            return named[0], []
        return None, [p.relative_to(root).as_posix() for p in jobs]
    return (jobs[0] if jobs else path), []


def _step(command, **arguments):
    profile, tool = _TOOLS[command]
    return dict(action=command, tool=tool, profile=profile, arguments=arguments,
                requires_confirmation=command in {"native", "batch", "fieldtest", "bridge", "scnative"})


def _model_file(root, path):
    """A grid parameter file: the given one, or the only candidate at the workspace top."""
    if path is not None:
        if path.is_file() and path.suffix.lower() in _MODEL_SUFFIX:
            return path, []
        if path.is_dir() and any(p.suffix.lower() == ".csv" for p in path.iterdir()):
            return path, []
        return None, []
    found = sorted(p for p in root.iterdir() if p.is_file() and p.suffix.lower() in _MODEL_SUFFIX
                   and not p.name.startswith(("profile", "reference", "field", "plan", "mapping")))
    return (found[0], []) if len(found) == 1 else (None, [p.relative_to(root).as_posix() for p in found[:20]])


def _protect(root, path, text, result):
    task, needs = result["task"], result["needs"]
    if result["application"] not in (None, "psasp"):
        needs.append("当前保护流程不支持指定软件，请明确该软件的接口或导出结果")
        return []
    review = re.search(_NO_RUN, text) or re.search(
        r"(?:只|仅)(?:查看|核对|查阅|读|看|查)|不(?:重新计算|计算)|"
        r"(?:不要|不做|禁止|别|无需).{0,12}(?:整定|建模|仿真)|(?:review|inspect) only", text)
    if task == "shortcircuit" and re.search(r"导入|import", text) and not re.search(
            r"(?:不要|不|禁止|别|无需).{0,4}导入|(?:do not|never) import", text):
        if path is None or not path.is_file() or path.suffix.lower() not in (".csv", ".tsv", ".txt", ".xlsx", ".xlsm"):
            needs.append("请指明原生短路导出表路径和列映射")
            return []
        rel = path.relative_to(root).as_posix()
        result.update(task="scimport", application="psasp", path=rel)
        needs.append("请核对导出表的列映射和电流单位，补齐 mapping 后导入")
        return [_step("scimport", path=rel)]
    if review:
        needs.append("按要求不重算，请指明已有结果或封存目录供只读核对")
        return []
    crosscheck = re.search(r"对比|复核|交叉验证|比较|compare|cross[- ]?check", text)
    if task == "shortcircuit" and not crosscheck and re.search(r"原生|psasp|pasasp|native", text):
        job, choices = _select(root, path, text)
        if job is None or not job.is_dir() or not any(
                re.fullmatch(r"LF\.L\d", c.name, re.I) for c in job.iterdir() if c.is_file() and not c.is_symlink()):
            if choices:
                result["jobs"] = choices
            needs.append("请指明含 LF 输入卡的作业目录，原生短路请求不使用独立模型代算")
            return []
        rel = job.relative_to(root).as_posix()
        result.update(task="scnative", application="psasp", path=rel)
        needs.append("原生短路计算需设置 PSASP_SC_EXE 并本机确认，输出仅作原始记录")
        return [_step("scnative", folder=rel)]
    model, choices = _model_file(root, path)
    if model is None:
        if choices:
            result["models"] = choices
            needs.append("工作区有多份参数文件，请指明本次电网模型")
        else:
            needs.append("请提供电网参数文件（JSON、Excel 或 CSV 目录），含母线、线路、变压器、电源和保护配置")
        return []
    rel = model.relative_to(root).as_posix()
    result.update(application="psasp", path=rel)
    steps = [_step("model", model=rel)]
    if task == "model":
        if re.search(r"(?:生成|导出|写|创建).{0,12}卡片|write.{0,12}cards", text) and not re.search(
                r"(?:不要|不|禁止|别|无需).{0,12}卡片|(?:do not|never) write", text):
            steps[0]["arguments"]["options"] = {"write_cards": True}
            needs.append("候选卡片的列位置需在本机 PSASP 7.4.1 中重新打开核对")
        return steps
    if task == "shortcircuit":
        steps.append(_step("shortcircuit", model=rel))
        if crosscheck:
            needs.append("原生短路计算需设置 PSASP_SC_EXE 并本机确认，结果用 scimport 按明确映射导入后再对比")
            steps += [_step("scnative"), _step("scimport"), _step("sccompare")]
        return steps
    if task == "simulate":
        needs.append("请给出故障事件：运行方式、位置、类型和是否永久故障")
        return steps + [_step("simulate", model=rel)]
    steps.append(_step("setting", model=rel))
    if re.search(r"仿真|动作时序", text):
        steps.append(_step("simulate", model=rel))
    return steps


def _wants_dc(text, path=None):
    if re.search(r"交直流|直流(?:线路|系统|卡|潮流)|ac\s*/?\s*dc|\bhvdc\b|lf\.(?:l4|nl4|np4|lp4)", text):
        return True
    if path is not None and path.is_dir():
        try:
            return any(p.name.upper() in native.NON_AC and p.is_file() for p in path.iterdir())
        except OSError:
            return False
    return False


def _inspect(result, source, *, allow_dc: bool = False):
    state = operations.diagnose(source, allow_dc=allow_dc)
    trace = state.get("trace", [])
    result["inspection"] = dict(ok=state["ok"], input_hash=state["input_hash"],
                                last_iteration=trace[-1] if trace else None,
                                issues=state["issues"][:10], issue_count=len(state["issues"]),
                                stale=state["stale"])
    if not state["ok"]:
        result["needs"].append("请先核对本次诊断问题，旧结果不可作为有效基准")


def _choose(root, path, text, result, named):
    task = result["task"]
    needs = result["needs"]
    names = result["drawings"]
    app = result["application"]
    if task == "discover":
        return [_step("discover")]
    if task == "cleanup":
        return [_step("cleanup", dry_run=True)]
    if task == "packagedelivery":
        args = {}
        if path and path.is_dir():
            args["project_dir"] = path.relative_to(root).as_posix()
        else:
            needs.append("请明确指定 project_dir、drawings 或 reports 白名单，交付包将自动拦截 Python 代码与日志并解压复验")
        return [_step("packagedelivery", **args)]
    if task == "slg":
        slg_action = "positions" if re.search(r"坐标|position", text) else (
            "beautify" if re.search(r"美化|排版|整理|优化", text) else "inspect"
        )
        if path and path.is_file() and path.suffix.lower() == ".slg":
            return [_step("slg", path=path.relative_to(root).as_posix(), action=slg_action)]
        needs.append("请指定工作区内的 .slg 单线图文件路径")
        return [_step("slg", action=slg_action)]
    if task == "xiidm":
        if path and path.is_file() and path.suffix.lower() == ".xiidm":
            rel = path.relative_to(root).as_posix()
            result.update(application="powsybl", path=rel)
            if re.search(_NO_RUN, text):
                needs.append("已要求不运行求解器，请先核对已有 XIIDM 或原生导出文件")
                return []
            return [_step("bridge", engine="powsybl", path=rel)]
        if path and ((path.is_file() and path.suffix.lower() in _MODEL_SUFFIX)
                     or (path.is_dir() and any(p.suffix.lower() == ".csv" for p in path.iterdir()))):
            rel = path.relative_to(root).as_posix()
            result.update(application="psasp", path=rel)
            return [_step("xiidm", path=rel)]
        source, choices = _select(root, path, text)
        if choices:
            result["jobs"] = choices[:20]
            result["job_count"] = len(choices)
            needs.append("有多份作业，请指明本次工程，不能按修改时间自动选择")
            return []
        if source and source.is_file() and source.name.upper() in _CARDS:
            source = source.parent
        if source and source.is_dir():
            rel = source.relative_to(root).as_posix()
            result.update(application="psasp", path=rel)
            xiidm_args = {"path": rel}
            slgs = [p for p in source.iterdir() if p.is_file() and p.suffix.lower() == ".slg"]
            if not slgs and source.parent != root and source.name.casefold() == "temp":
                slgs = [p for p in source.parent.iterdir() if p.is_file() and p.suffix.lower() == ".slg"]
            if len(slgs) == 1:
                xiidm_args["slg"] = slgs[0].relative_to(root).as_posix()
            steps = [_step("xiidm", **xiidm_args)]
            if not re.search(_NO_RUN, text) and re.search(r"出图|powsybl|svg|png|headless|diagram", text):
                needs.append("先由 xiidm 转换为 IEC XIIDM 1.17，再经本机单次确认调用 PowSyBl 无头求解与原生 SVG/PNG 出图")
            return steps
        needs.append("请指定工作区内的纯交流 PSASP LF 目录、模型文件（JSON/Excel）或已有 .xiidm 文件")
        return [_step("xiidm")]
    if task in ("balance", "report"):
        if path and (path.is_dir() or path.name == "result.json"):
            target = path.parent if path.name == "result.json" else path
            return [_step(task, run=target.relative_to(root).as_posix())]
        needs.append("请指定已核对的潮流结果运行目录（runs/...）")
        return [_step(task)]
    if task in ("capture", "export") and app in route.GUI_APPLICATIONS:
        if task == "capture":
            return [_step("capture", action="capture_view", application=app)]
        needs.append("核对图种及原软件支持的格式，指定工作区内的新文件名")
        return [_step("collect")]
    if task in ("diff", "verify"):
        needs.append("指定需核对的封存运行目录")
        return [_step(task)]
    if task == "encoding" and path and path.is_file():
        return [_step("encoding", path=path.relative_to(root).as_posix())]
    if app in _ENGINES:
        if re.search(_NO_RUN, text):
            needs.append("已要求不运行求解器，请提供已有结果或原生导出文件")
            return []
        if not named:
            needs.append("请明确指定外部求解器")
            return []
        if path and (path.is_dir() or route.plan(path)["application"] != app
                     or (app == "opendss" and path.suffix.lower() != ".json")):
            needs.append("输入格式与指定的外部软件不一致，请提供相应的单一算例")
            return []
        if not path and not (app == "powsybl" and re.search(r"ieee\s*-?\s*14", text)):
            needs.append("请提供明确的外部算例，不能自动换成示例")
            return []
        if task not in ("solve", "export") or (task == "export" and app != "powsybl"):
            needs.append("该请求不能自动转成外部求解")
            return []
        args = {"engine": app}
        if path:
            args["path"] = path.relative_to(root).as_posix()
        return [_step("bridge", **args)]
    if app and app != "psasp":
        needs.append("当前软件只支持核对窗口和截图")
        return []
    if path and path.is_dir():
        evidence = route.plan(path)
        if len(evidence["candidates"]) > 1:
            needs.append("任务目录有多个软件的文件，请指定单个工程")
            return []
    source, choices = _select(root, path, text)
    if choices:
        result["jobs"] = choices[:20]
        result["job_count"] = len(choices)
        needs.append("有多份作业，请指明本次工程，不能按修改时间自动选择")
        return []
    if source and source.is_file() and source.name.upper() in _CARDS:
        source = source.parent
    if not source:
        needs.append("请指定工作区内的作业副本")
        return [_step("discover")] if app == "psasp" else []
    allow_dc = _wants_dc(text, source)
    info = route.plan(source, allow_dc=allow_dc)
    if info["candidates"] and info["candidates"] != ["psasp"]:
        needs.append("现场文件与任务软件不一致或含有多个软件的算例，请明确选择")
        return []
    if not source.is_dir():
        needs.append("请同时提供对应的 PSASP 作业目录")
        return []
    if not info["application"] and not any(p.name.upper() in _DYNAMIC for p in source.iterdir()):
        needs.append("没有识别到 PSASP 作业")
        return []
    folder = result["path"] = source.relative_to(root).as_posix()
    result.update(application="psasp", project_family=info.get("project_family", "unknown"),
                  protocol=info.get("protocol", "unknown"))
    if task == "encoding":
        matches = [p for p in source.iterdir() if p.name.upper() in _CARDS and p.name.casefold() in text]
        if len(matches) == 1:
            return [_step("encoding", path=inside(root, matches[0].relative_to(root)).relative_to(root).as_posix())]
        needs.append("请指定要查编码的文件")
        return [_step("encoding")]
    if task == "dynamics":
        kind = "sst" if re.search(r"小干扰|小信号|特征值|sst\.|small[ -]signal", text) else "st"
        return [_step("dynamics", folder=folder, options={"kind": kind})]
    _inspect(result, source, allow_dc=allow_dc)
    if any("冲突" in msg for msg in info.get("warnings", [])):
        needs.append("安装或工程家族冲突，先核对版本")
        return []
    if task == "audit":
        needs.append("核对同一作业的校准配置、导出表及 columns 映射，母线和支路分开处理")
        return [_step("snapshot", folder=folder), _step("import", folder=folder), _step("audit")]
    if task == "batch":
        if re.search(r"变压器|主变|transformer", text):
            needs.append("开断仅支持 LF.L2 线路，不能按变压器工况执行")
            return []
        args = {"folder": folder}
        if re.search(r"n\s*-\s*1(?!\d)", text):
            args["options"] = {"n1": True}
        else:
            needs.append("请核对负荷倍率或需要开断的线路清单")
        steps = [_step("prepare", **args)]
        if not re.search(_NO_RUN, text) and not re.search(r"只.{0,5}计划|不(?:要|用)?(?:执行|运行|重算|求解|仿真)|先别跑|plan only", text):
            steps.append(_step("batch", folder=folder))
    elif task in ("solve", "fieldtest"):
        if re.search(r"调压|电压调整|voltage adjustment", text):
            needs.append("电压调整需补充目标、可调设备及限值，禁止自动改参数")
        needs.append("本机确认求解器与输入摘要，按本作业核对配置，未校准时只做原始值实机检查")
        if task == "fieldtest" and re.search(_NO_CAPTURE, text):
            steps = [_step("fieldtest", folder=folder, capture=False)]
        else:
            steps = [_step("native" if task == "solve" else "fieldtest", folder=folder)]
    elif task == "capture":
        steps = [_step("capture", action="capture_view", application="psasp")]
    elif task == "export":
        needs.append("由操作者在原软件中手动另存原生图，程序仅负责核验和接收保存后的文件")
        steps = [_step("collect")]
    else:
        step_args = {"folder": folder}
        if allow_dc and task in ("diagnose", "temp"):
            step_args["allow_dc"] = True
        steps = [_step(task, **step_args)]
    if names and task in ("solve", "batch", "fieldtest"):
        steps.append(_step("collect"))
    return steps


def _flow_cases(text):
    # “最大、最小负荷”省略了前一个“负荷”。排除明确不要的工况。
    expanded = re.sub(r"(最大|最小)\s*(?:、|,|和|与|及|/)?\s*(?=最[大小]负荷)", r"\1负荷,", text)
    return [name for name in ("最大负荷", "最小负荷") if name in expanded and not re.search(
        r"(?:不要|除去|取消|不需要|不用|不做|不算|不含|跳过|别做|去掉)\s*(?:做|算|导出)?\s*" + name, expanded)]


def select(root, path, request):
    """Turn text into a structured plan, never into a shell command or an approval."""
    text = _normalize(request)
    named = [name for name, pattern in _NAMES.items() if re.search(pattern, text)]
    task = _intent(text)
    no_desktop = bool(re.search(_NO_DESKTOP, text))
    first_capture = not no_desktop and re.search(_FIRST_CAPTURE, text) and not re.search(_NO_CAPTURE, text)
    if first_capture and task == "capture":
        followup = _intent(re.sub(_FIRST_CAPTURE, " ", text))
        if followup in ("solve", "batch", "export"):
            task = followup
    drawings = [name for name, pattern in _DRAWINGS.items() if re.search(pattern, text)]
    if not drawings and "接线图" in text:
        drawings.append("电气接线图")
    result = dict(task=task, application=named[0] if len(named) == 1 else None, drawings=drawings,
                  needs=[], steps=[], next_action=None, execution=False, computer_use=False,
                  requires_confirmation=False)
    if no_desktop:
        result["desktop_forbidden"] = True
        if task == "capture":
            if drawings:
                task = result["task"] = "export"
            else:
                result["needs"].append("已禁用桌面操作，无法执行窗口截图")
                return result
    if task in ("unknown", "theory"):
        result["needs"].append("没有识别到需要操作的工程任务")
    elif len(named) == 1 and re.search(
            r"(?:非|不是|不(?:要|想)?(?:使|采)?用|别用|禁止使用|\bnot(?: using)?|\bnon-)\s*(?:"
            + _NAMES[named[0]] + r")", text):
        result["application"] = None
        result["needs"].append("已排除指定软件，请明确本次使用的软件与算例")
    elif len(named) > 1 and not (task == "xiidm" and set(named) == {"psasp", "powsybl"}):
        result["needs"].append("涉及多个软件，请明确各自的输入和用途")
    else:
        if task in ("capture", "export", "discover") and not named:
            if path:
                result["application"] = route.plan(path)["application"]
            else:
                result["application"] = "psasp"
        steps = _protect(root, path, text, result) if task in _PROTECT else _choose(root, path, text, result, named)
        if no_desktop:
            for step in steps:
                if step["action"] == "fieldtest":
                    step["arguments"]["capture"] = False
        if ("潮流分布图" in drawings and result["application"] in (None, "psasp")
                and task in ("solve", "batch", "fieldtest", "export", "capture")):
            cases = _flow_cases(text)
            result.update(drawing_cases=cases, native_export_required=True, ready_for_delivery=False)
            result["needs"].append("仅收 PSASP 正式导出原图。收图工具不会操作软件或证明来源，禁止重绘和截图替代")
            if len(cases) == 2:
                result["needs"].append("分别核对两份作业、输入指纹、负荷及单位，再用 flow-pair 分别收图")
                if task == "solve":
                    # 单次求解不能代表两个工况，先确定各自的作业。
                    steps = []
            if no_desktop:
                result["needs"].append("已禁用桌面操作。没有原生导出接口或已有原图时标明缺图")
        if (first_capture and steps and task in ("diagnose", "audit", "batch", "solve", "export")
                and result["application"] in route.GUI_APPLICATIONS):
            steps.insert(0, _step("capture", action="capture_view", application=result["application"]))
        if steps:
            result.update(steps=steps, next_action=steps[0]["action"],
                          requires_confirmation=any(s["requires_confirmation"] for s in steps))
    return result
