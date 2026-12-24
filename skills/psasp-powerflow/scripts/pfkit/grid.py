"""Service handlers for modeling, short circuit, protection setting, verification and deliverables."""
from __future__ import annotations

from .common import check, fingerprint, load, save


def _model(req):
    from .modeling.network import load_model
    check(req.src.exists(), "模型文件或目录不存在")
    return load_model(req.src)


def _take(opt, keys):
    return {k: opt[k] for k in keys if k in opt}


def model(req):
    from .modeling import project, topology
    from .reporting import excel
    allowed = {"write_cards", "mode", "pv_code"}
    check(set(req.opt) <= allowed, f"model 只接受 {sorted(allowed)}")
    check(type(req.opt.get("write_cards", False)) is bool, "write_cards 必须为布尔值")
    check(type(req.opt.get("pv_code", -1)) is int, "pv_code 必须为整数")
    m = _model(req)
    report = topology.check_model(m)
    save(req.dest / "model.json", m)
    excel.model_book(m, req.dest / "电网原始参数表.xlsx")
    payload = dict(source="model", name=m["name"], ok=report["ok"], errors=report["errors"],
                   warnings=report["warnings"], counts=report["counts"], modes=report["modes"],
                   assumptions=m["assumptions"], files=["model.json", "电网原始参数表.xlsx"],
                   synthetic_diagrams_disabled=True,
                   native_drawing_checklist=[
                       "电气接线图 / 单线图：请在 PSASP 中打开对应工程并执行“文件 → 图形导出”（首选 EMF 矢量格式，或 BMP），"
                       "再用 collect 收图"])
    if req.opt.get("write_cards"):
        check(report["ok"], "模型检查未通过，不生成 PSASP 卡片")
        mode = next((x for x in m["modes"] if x["name"] == req.opt.get("mode")), None) if req.opt.get("mode") else None
        check(mode is not None or not req.opt.get("mode"), "未知运行方式")
        cards = project.write_cards(m, req.dest / "psasp-cards", mode=mode, pv_code=req.opt.get("pv_code", -1))
        payload["psasp_cards"] = cards
        payload["files"].append("psasp-cards/")
    return payload


def shortcircuit(req):
    from .reporting import excel
    from .short_circuit import batch
    m = _model(req)
    opt = dict(req.opt)
    result = batch.run(m, opt)
    save(req.dest / "model.json", m)
    excel.short_circuit_book(result, req.dest / "短路电流计算表.xlsx")
    result["files"] = ["短路电流计算表.xlsx", "model.json"]
    result["fault_count"] = len(result["faults"])
    result["model_hash"] = fingerprint(m)
    result["include_charging"] = opt.get("include_charging", False)
    result["synthetic_diagrams_disabled"] = True
    result["native_drawing_checklist"] = [
        "短路电流分布图：请在 PSASP 短路计算模块导出单线图（首选 EMF 矢量格式，或 BMP）",
        "线路短路电流扫描曲线：请在 PSASP curve.exe 曲线阅览室导出原生 EMF 矢量图",
    ]
    return result


def scnative(req):
    from .short_circuit import native_sc
    check(set(req.opt) <= {"inputs", "timeout"}, "scnative 只接受 inputs、timeout")
    check(req.src.is_dir(), "请指定作业 Temp 目录")
    return native_sc.run(req.src, req.dest, req.opt, req.opt.get("timeout", 180), approval=req.approval)


def scimport(req):
    from .short_circuit import parser
    check(req.src.is_file(), "请指定导出的短路结果表")
    return parser.read(req.src, req.opt)


def sccompare(req):
    from .service import sealed
    from .verification import comparison
    check(set(req.opt) <= {"tolerance", "mode"}, "sccompare 只接受 tolerance、mode")
    sealed(req.src, "shortcircuit")
    sealed(req.second, "scimport")
    theory = load(req.src / "summary.json")
    native = load(req.second / "summary.json")
    model_hash = fingerprint(load(req.src / "model.json"))
    check(theory.get("model_hash") == model_hash, "短路计算与封存模型不一致")
    report = comparison.compare(theory, native, tolerance=req.opt.get("tolerance", 0.05), mode=req.opt.get("mode"))
    report.update(model_hash=model_hash, native_file_sha256=native["file_sha256"],
                  prefault_v=theory["prefault_v"], include_charging=theory["include_charging"])
    return report


def setting(req):
    from .protection import coordination
    from .reporting import calculation_book, excel, setting_sheet
    from .short_circuit import batch
    from .verification import theoretical
    extra = {"hand_buses", "compare_run", "powerflow_run", "short_circuit"}
    check(set(req.opt) <= coordination.OPTIONS | extra, f"setting 只接受 {sorted(coordination.OPTIONS | extra)}")
    m = _model(req)
    result = coordination.run(m, _take(req.opt, coordination.OPTIONS))
    result["model_hash"] = fingerprint(m)
    comparison = None
    if req.opt.get("compare_run"):
        from .service import sealed
        run = req.service.resolve(req.opt["compare_run"])
        sealed(run, "sccompare")
        comparison = load(run / "summary.json")
        check(comparison.get("model_hash") == result["model_hash"], "复核报告与当前电网模型不一致")
        check(comparison["prefault_v"] == result_prefault(result) and not comparison["include_charging"]
              and all(r["mode"] in result["modes"] for r in comparison["rows"]),
              "复核报告与当前整定的运行方式、故障前电压或充电设置不一致")
        result["comparison_ok"] = comparison["ok"]
        result["ok"] = result["ok"] and comparison["ok"]
    check(isinstance(req.opt.get("short_circuit", {}), dict), "short_circuit 须为整定短路汇总表选项")
    sc_opt = dict(req.opt.get("short_circuit", {}))
    check(sc_opt.setdefault("modes", result["modes"]) == result["modes"]
          and sc_opt.setdefault("prefault_v", result_prefault(result)) == result_prefault(result)
          and sc_opt.get("include_charging", False) is False,
          "短路汇总与整定须使用相同的运行方式、故障前电压及充电设置")
    sc_opt.setdefault("voltages", False)
    sc = batch.run(m, sc_opt)
    d = req.dest
    save(d / "model.json", m)
    excel.model_book(m, d / "电网原始参数表.xlsx")
    excel.short_circuit_book(sc, d / "短路电流计算表.xlsx")
    by_name = {x["name"]: x for x in m["modes"]}
    scope = dict(m, modes=[by_name[name] for name in sc["modes"]])
    setting_sheet.calculation_book(result, d / "继电保护整定计算.xlsx")
    setting_sheet.setting_sheet(result, d / "保护定值单.xlsx")
    excel.checks_book(result, d / "灵敏度及配合校验.xlsx")
    calculation_book.setting_book(scope, result, d / "整定计算书.docx",
                                  [r for r in sc["faults"] if r["location"] in {b["id"] for b in m["buses"]}])
    calculation_book.explanation(scope, result, d / "定值编制说明.docx")
    hand_buses = req.opt.get("hand_buses") or [p.get("far") or p.get("at") for p in m["protections"] if p.get("line")][:3]
    hand, hand_problems = [], []
    check(isinstance(hand_buses, list) and all(isinstance(x, str) for x in hand_buses),
          "hand_buses 须为母线编号列表")
    for bus in hand_buses:
        for mode in sc["modes"][:2]:
            try:
                record = theoretical.hand_calc(m, mode, bus, prefault_v=result_prefault(result))
                hand.append(record)
                if record.get("path_check") and not record["path_check"]["ok"]:
                    hand_problems.append(f"{mode} 母线 {bus} 串联阻抗校验未通过")
            except ValueError as exc:
                hand_problems.append(f"{mode} 母线 {bus} 无法手算，{exc}")
                hand.append(dict(mode=mode, bus=bus, steps=[f"无法手算：{exc}"], currents=[], path_check=None))
    calculation_book.verification_report(m, hand, comparison, d / "计算复核报告.docx")
    files = ["继电保护整定计算.xlsx", "保护定值单.xlsx", "灵敏度及配合校验.xlsx", "整定计算书.docx", "定值编制说明.docx",
             "计算复核报告.docx", "电网原始参数表.xlsx", "短路电流计算表.xlsx"]
    if req.opt.get("powerflow_run"):
        from .service import checked_result
        pf = checked_result(req.service.resolve(req.opt["powerflow_run"]))
        excel.powerflow_book(pf, d / "潮流计算结果.xlsx")
        files.append("潮流计算结果.xlsx")
    result["ok"] = result["ok"] and sc["ok"] and not hand_problems
    result["hand_problems"] = hand_problems
    result["synthetic_diagrams_disabled"] = True
    result["native_drawing_checklist"] = [
        "接线与保护安装图：请在 PSASP 单线图导出原生 EMF 矢量图（或 BMP），不再生成 Python 示意图",
        "动作与短路特性曲线：请在 PSASP curve.exe 或相应仿真软件原生导出 EMF 矢量图",
    ]
    result.update(files=files, hand=hand, sc_fault_count=len(sc["faults"]), sc_prefault_v=sc["prefault_v"],
                  sc_skipped=sc["skipped"],
                  setting_rows=setting_sheet.setting_rows(result),
                  failed_count=len(result["failed"]))
    return result


def result_prefault(result):
    for c in result["coefficients"]:
        if c["key"] == "prefault_v":
            return c["value"]
    return 1.0


def simulate(req):
    from .protection import coordination, simulation
    from .reporting import excel
    from .standards.coefficients import Coefficients
    check(set(req.opt) <= coordination.OPTIONS | {"events"}, "simulate 只接受 events 和整定选项")
    m = _model(req)
    opts = _take(req.opt, coordination.OPTIONS)
    result = coordination.run(m, opts)
    sim = simulation.simulate(m, result, req.opt.get("events"), Coefficients(opts.get("coefficients"), opts.get("criteria")))
    rows = [dict(no=e["event"], mode=e["mode"], location=e["location"], type=e["type"], t_s=s["t_s"],
                 action=s["event"], protection=s.get("protection"), stage=s.get("stage"), element=s.get("element"),
                 current_ka=s.get("current_ka"), pickup_s=s.get("pickup_s"), command_s=s.get("command_s"),
                 accelerated=s.get("accelerated")) for e in sim["events"] for s in e["sequence"]]
    book = excel.new_book()
    excel.sheet(book, "动作时序", [("事件", "no"), ("运行方式", "mode"), ("故障位置", "location"), ("类型", "type"),
                               ("起动 s", "pickup_s"), ("发令 s", "command_s"), ("事件时刻 s", "t_s"),
                               ("后加速", "accelerated"), ("动作", "action"), ("保护", "protection"), ("段别", "stage"),
                               ("元件", "element"), ("电流 kA", "current_ka")], rows)
    excel.sheet(book, "事件汇总", [("事件", "event"), ("故障位置", "location"), ("类型", "type"), ("永久故障", "permanent"),
                               ("切除时间 s", "cleared_s"), ("跳闸元件", "tripped"), ("选择性", "selective"),
                               ("故障已隔离", "isolated"), ("状态", "status"), ("重合条件", "reclose_status"),
                               ("说明", "note")], sim["events"])
    book.save(req.dest / "保护动作时序.xlsx")
    sim["files"] = ["保护动作时序.xlsx"]
    sim["synthetic_diagrams_disabled"] = True
    sim["native_drawing_checklist"] = [
        "故障位置与动作时序图：请在 PSASP 中打开对应工况并原生导出单线图或曲线（首选 EMF 矢量格式）",
    ]
    return sim

