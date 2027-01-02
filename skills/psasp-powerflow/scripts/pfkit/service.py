"""Single application boundary for real software, files and diagnostic evidence."""
from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import platform
import time
from dataclasses import dataclass
from pathlib import Path

from . import VERSION, audit, binding, bridges, grid, native, operations, protocol, route
from .common import _segment, check, digest, fingerprint, inside, load, new_run, number, save, seal, table, unique, verify, workspace_root
from .probe import probe

WRITES = {"native", "batch", "invoke", "bridge", "act", "fieldtest", "scnative"}
FALLBACK = ("no_native_interface", "dialog_only", "manual_recovery")


def guard_ui(command, opt, confirm):
    if command not in ("desktop", "act", "invoke"):
        return False
    from .desktop import READ
    write = command in ("act", "invoke") or (command == "desktop" and opt.get("action") not in READ)
    if write:
        check(confirm is True and os.getenv("PSASP_ALLOW_UI") == "1",
              "默认只用脚本。特殊情况需设置 PSASP_ALLOW_UI=1 并确认")
        check(opt.get("fallback_reason") in FALLBACK,
              "仅脚本无法完成时允许操作窗口，需明确 fallback_reason")
    return write


def doctor():
    versions = {}
    for name in ("openpyxl", "mcp", "Pillow", "pypowsybl", "pywin32"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    vendors = bridges.catalog()
    vendors["powsybl"] = dict(configured=importlib.util.find_spec("pypowsybl") is not None,
                               tested=False, requires="pypowsybl")
    windows = {app: dict(environment=key, configured=bool(os.getenv(key)))
               for app, (key, _) in route.GUI_APPLICATIONS.items()}
    return dict(version=VERSION, python=platform.python_version(), packages=versions,
                platform=platform.platform(), capabilities=probe(), applications=windows,
                bridges=vendors, languages=route.languages(), allow_ui=os.getenv("PSASP_ALLOW_UI") == "1",
                actions=list(ACTIONS), python_solver=False, native_tested=False)


def summarize(data):
    out = {}
    shortened = []
    for k, v in data.items():
        if isinstance(v, list) and len(v) > 20:
            shortened.append(k)
            out[k], out[k + "_total"] = v[:20], len(v)
        elif k == "files" and isinstance(v, dict):
            out["file_count"] = len(v)
        else:
            out[k] = v
    out.update(truncated=bool(shortened), truncated_tables=shortened)
    return out


def sealed(path, *allowed):
    check(path.is_dir() and verify(path)["ok"], "工作目录校验失败，请检查文件变化")
    meta = load(inside(path, "manifest.json"))
    check(meta["version"] == VERSION and meta["action"] in allowed, "运行类型或版本不匹配")
    return meta


def checked_result(path):
    if path.name == "result.json":
        path = path.parent
    # Also accept a verified case subdirectory (e.g. runs/batch-xxx/case-001) sealed by a parent batch manifest.
    if not (path / "manifest.json").exists() and (path.parent / "manifest.json").is_file():
        parent_meta = sealed(path.parent, "batch")
        rel_res = f"{path.name}/result.json"
        check(rel_res in parent_meta.get("files", {}), "批量工况目录缺少已封存的 result.json")
        res_file = inside(path, "result.json")
        check(digest(res_file) == parent_meta["files"][rel_res], "批量工况 result.json 摘要校验失败")
        data = load(res_file)
        check(data.get("converged") is True and data.get("source") in ("psasp-native", "psasp-import"),
              "批量工况结果未收敛或来源不合规")
        return data
    m = sealed(path, "native", "import", "fieldtest")
    if m["action"] == "fieldtest":
        receipt = load(inside(path, "support.json"))
        check(m["source"] == "psasp-field" and all(receipt.get(k) is True for k in
              ("ok", "native_tested", "calibrated", "raw_export")), "只接受通过校准的完整实机记录")
        run = load(inside(path, "native-run.json"))
        data = load(inside(path, "result.json"))
        check(run.get("ok") is True and run.get("exit_code") == 0 and data.get("converged") is True
              and run.get("input_hash") and run["input_hash"] == data.get("input_hash")
              and data.get("source") == "psasp-native", "实机回执与结果不一致")
        return data
    data = load(inside(path, "result.json"))
    check(data.get("source") == m["source"] and m["source"] in ("psasp-import", "psasp-native"),
          "只有经核对的原生 PSASP 结果可作为基准")
    return data


def ensure_native(src, profile, root):
    allow_dc = bool(profile.get("allow_dc", False))
    info = protocol.detect(src, {"allow_dc": True} if allow_dc else None)
    check("lf-ac-input-prefix" in info["candidates"] or (allow_dc and "lf-acdc-input-prefix" in info["candidates"]),
          "未匹配本机 LF 输入前缀，暂停执行")
    check(not info["probe"]["family_conflict"] and not any("冲突" in w for w in info["warnings"]),
          "程序版本或项目家族冲突，请先核对本机软件")
    # The parent project, unlike a copied Temp, may carry the only version evidence.
    if src != root and src.name.casefold() == "temp":
        parent = protocol.detect(src.parent, {"allow_dc": True} if allow_dc else None)
        check(parent.get("lf_directory", "").casefold() == "temp" and
              parent.get("input_hash") == info["input_hash"] and
              not any("冲突" in w for w in parent["warnings"]),
              "上级工程标记冲突，存在多份作业或读取期间文件变化")
        family = parent["project_family"]
        check("unknown" in (family, info["project_family"]) or family == info["project_family"],
              "Temp 文件头与上级工程版本冲突")
    check(profile.get("expected_input_hash") == info["input_hash"], "需要绑定本作业输入指纹的配置")
    check(profile.get("require_trace", True), "原生执行必须核对迭代轨迹")
    profile["require_trace"] = True
    if os.getenv("PSASP_LF_EXE"):
        engine = Path(os.environ["PSASP_LF_EXE"]).expanduser().resolve()
        check(not engine.is_relative_to(root), "计算引擎必须位于工程工作区之外")



@dataclass
class Request:
    service: Service
    path: str | Path | None
    opt: dict
    profile: str | Path | None
    engine: str | None
    confirm: bool
    src: Path | None = None
    dest: Path | None = None
    second: Path | None = None
    target: Path | None = None
    calibration: dict | None = None
    approval: dict | None = None


def _doctor(req):
    return dict(doctor(), binding=req.service.binding_status,
                interface_priority=["native", "batch", "file_export", "manual_fallback"])


def _discover(_req):
    from . import discovery
    return discovery.discover()


def _encoding(req):
    from . import textcodec
    check(req.path and set(req.opt) <= {"encoding"}, "encoding 需要文件名，可选编码名称")
    target = req.service.resolve(req.path)
    check(target.is_file() and target.stat().st_size <= native.MAX_FILE, "请选择本地纯文本文件")
    return textcodec.describe(target.read_bytes(), req.opt.get("encoding"))


def _fieldtest(req):
    from . import field
    return field.run(req.service, req.path, req.profile, req.opt)


def _verify(req):
    return verify(req.src)


def _route(req):
    if "request" in req.opt:
        from . import intent
        check(set(req.opt) == {"request"}, "自然语言描述不可与固定任务参数混用")
        return intent.select(req.service.root, req.src, req.opt["request"])
    check(set(req.opt) <= {"task"}, "route 只接受 request 或 task")
    return route.plan(req.src, req.opt.get("task", "inspect"))


def _detect(req):
    return summarize(protocol.detect(req.src, req.opt))


def _temp(req):
    check(set(req.opt) <= {"max_age_hours", "allow_dc"}, "temp 只接受 max_age_hours 和 allow_dc")
    return summarize(native.inspect_temp(req.src, **req.opt))


def _scan(req):
    return summarize(audit.inventory(req.src))


def _collect(req):
    from . import deliver, flowpair

    options = req.opt
    check(set(options) <= {"files", "timeout", "max_temp", "min_temp", "check_only"}, "未知收图参数")
    maximum, minimum = options.get("max_temp"), options.get("min_temp")
    preflight = options.get("check_only", False)
    check(type(preflight) is bool, "check_only 应为布尔值")
    collect_options = {k: v for k, v in options.items() if k in ("files", "timeout")}
    if not ({"max_temp", "min_temp"} & options.keys() or preflight):
        return deliver.collect(req.service.root, req.dest, collect_options)

    cases = flowpair.inspect_pair(req.service.root, maximum, minimum)
    if preflight:
        return dict(source="psasp-flow-pair-check", ok=True, expected_cases=cases,
                    units_verified=False, producer_verified=False, ready_for_delivery=False)
    names = collect_options.get("files")
    check(isinstance(names, list) and len(names) == 2 and all(isinstance(name, str) for name in names),
          "双工况收图需要两个独立的原图保存路径")
    paths = [Path(name.replace("\\", "/")) for name in names]
    check({path.stem for path in paths} == deliver.FLOW_PAIR_STEMS
          and all(path.suffix.lower() in (".bmp", ".emf", ".png") for path in paths),
          "双工况保存名应为最大负荷潮流分布图、最小负荷潮流分布图，格式 EMF、BMP 或 PNG（科研论文首选 EMF）")
    receipt = deliver.collect(req.service.root, req.dest, collect_options)
    updated = flowpair.recheck_pair(req.service.root, maximum, minimum, cases, receipt)
    save(req.dest / "index.json", updated)
    return updated


def _observe(req):
    from . import computer
    return computer.observe(req.dest, req.opt)


def _act(req):
    from . import computer
    sealed(req.src, "observe")
    return computer.act(req.src, req.dest, req.opt)


def _snapshot(req):
    return operations.snapshot(req.src, req.dest)


def _diagnose(req):
    return operations.diagnose(req.src, **req.opt)


def _calibrate(req):
    payload = protocol.calibrate(req.src, req.opt)
    save(req.dest / "profile.json", payload["profile"])
    return payload


def _import(req):
    return operations.write_result(req.dest, native.read_result(req.src, req.calibration))


def _native(req):
    result = native.run_native(req.src, req.dest, req.calibration, req.opt.get("timeout", 120))
    return operations.write_result(req.dest, result)


def _prepare(req):
    return operations.batch(req.src, req.dest, req.opt)


def _batch(req):
    sealed(req.second, "prepare")
    plan = load(inside(req.second, "plan.json"))
    options = dict(plan=plan, plan_hash=req.opt.get("plan_hash"), timeout=req.opt.get("timeout", 120))
    return operations.batch(req.src, req.dest, options, req.calibration)


def _desktop(req):
    from .desktop import desktop
    params = dict(req.opt, confirm=req.confirm)
    return desktop(params.pop("action"), params, req.dest)


def _capture(req):
    from .desktop import desktop
    params = dict(req.opt)
    action = params.pop("action", None)
    if action is not None:
        check(action in ("capture_view", "screenshot"), "capture action 仅支持 capture_view 或 screenshot")
    view = params.pop("view", action != "screenshot")
    check(type(view) is bool, "view 必须为布尔值")
    return desktop("capture_view" if view else "screenshot", params, req.dest)


def _menu(req):
    from . import navigation
    return navigation.plan(req.opt, req.dest)


def _invoke(req):
    from . import navigation
    sealed(req.src, "menu")
    frozen = load(inside(req.src, "summary.json"))["plan"]
    check(frozen, "菜单计划未定位到唯一动作")
    return navigation.invoke(dict(plan=frozen, confirm=req.confirm), req.dest)


def _export(req):
    check(set(req.opt) <= {"timeout"}, "导出监听只接受 timeout")
    return route.capture_export(req.target, req.dest, time.time_ns(), req.opt.get("timeout", 90))


def _dynamics(req):
    from . import dynamics
    return dynamics.inspect(req.src, req.dest, req.opt)


def _bridge(req):
    if req.engine == "powsybl":
        from . import powsybl
        payload = powsybl._launch(req)
    else:
        payload = bridges.run(req.engine, req.src, req.dest, req.opt, approval=req.approval)
    payload["ok"] = payload.get("converged") is True
    return payload


def _database(req):
    return audit.database(req.src, req.dest)


def _patch(req):
    check(set(req.opt) == {"patches"}, "patch 仅接受且必须提供 patches 列表")
    return native.stage_patch(req.src, req.dest, req.opt["patches"])


def _restore(req):
    sealed(req.src, "patch", "restore")
    patch = load(inside(req.src, "patch.json"))
    payload = native.stage_patch(inside(req.src, "inputs"), req.dest, patch["reverse"])
    check(payload["before_hash"] == patch["after_hash"], "待恢复输入发生变化")
    payload["byte_identical"] = payload["after_hash"] == patch["before_hash"]
    return payload


def _diff(req):
    left = checked_result(req.src)
    if req.opt and set(req.opt) != {"atol"}:
        from .crosscheck import compare
        right = sealed(req.second, "bridge")
        check(right["source"] == "powsybl-native", "有映射时右侧应为 PowSyBl 交流运行目录")
        payload = compare(left, req.second, req.opt, req.dest)
    else:
        payload = audit.diff(left, checked_result(req.second), atol=req.opt.get("atol"))
    return payload


def _audit(req):
    return audit.audit_export(req.second, checked_result(req.src), req.opt)


def _slg(req):
    from . import slg
    check(set(req.opt) <= {"action", "lf_folder", "output", "beautify_options", "target_spacing"},
          "slg 只接受 action、lf_folder、output、beautify_options、target_spacing")
    action = req.opt.get("action", "inspect")
    check(action in ("inspect", "beautify", "positions"), "slg action 须为 inspect、beautify 或 positions")
    if action == "inspect":
        lf = req.service.resolve(req.opt["lf_folder"]) if req.opt.get("lf_folder") else None
        return slg.inspect_slg(req.src, lf_folder=lf)
    if action == "positions":
        pos = slg.extract_bus_positions(req.src, target_spacing=req.opt.get("target_spacing", 520.0))
        out_path = req.dest / "nad_positions.json"
        save(out_path, pos)
        return dict(pos, positions_file=out_path.name)
    out_name = req.opt.get("output") or (req.src.stem + "_beautified.slg")
    check(isinstance(out_name, str) and out_name.lower().endswith(".slg"), "output 须为单个 .slg 文件名")
    _segment(out_name)
    out_path = inside(req.dest, out_name, existing=False)
    check(out_path.parent == req.dest.resolve(), "output 须位于本次运行目录下")
    return slg.beautify_slg(req.src, out_path, options=req.opt.get("beautify_options"))


def _balance(req):
    from .reporting.powerflow_report import audit_balance
    check(set(req.opt) <= {"v_limits", "load_limit_pct"}, "balance 只接受 v_limits、load_limit_pct")
    data = checked_result(req.src)
    return audit_balance(data, v_limits=req.opt.get("v_limits"),
                         load_limit_pct=req.opt.get("load_limit_pct", 80.0))


def _report(req):
    from .reporting.powerflow_report import build_powerflow_report
    check(set(req.opt) <= {"title", "cases", "drawings", "v_limits", "load_limit_pct",
                           "comparison_mode", "n1_results", "drawing_dpi"},
          "report 只接受 title、cases、drawings、v_limits、load_limit_pct、comparison_mode、n1_results、drawing_dpi")
    raw_cases = req.opt.get("cases")
    if raw_cases is not None:
        check(isinstance(raw_cases, list) and bool(raw_cases)
              and all(isinstance(c, dict) and isinstance(c.get("run"), str) and bool(c["run"].strip())
                      for c in raw_cases),
              "cases 须为含非空字符串 run 的非空列表")
        cases = []
        for c in raw_cases:
            resolved = req.service.resolve(c["run"])
            cases.append(dict(label=c.get("label") or resolved.name, result=checked_result(resolved)))
    else:
        check(req.src is not None, "请指定已核对的潮流运行目录或 options.cases")
        cases = [dict(label=req.src.name, result=checked_result(req.src))]
    drawings = []
    for item in req.opt.get("drawings") or []:
        check(isinstance(item, dict) and isinstance(item.get("path"), str) and bool(item["path"].strip()),
              "drawings 项须含非空字符串 path")
        drawings.append(dict(path=req.service.resolve(item["path"]), caption=item.get("caption")))
    n1_items = None
    if req.opt.get("n1_results") is not None:
        raw_n1 = req.opt["n1_results"]
        check(isinstance(raw_n1, list), "n1_results 须为列表")
        n1_items = []
        for entry in raw_n1:
            check(isinstance(entry, dict), "n1_results 每项须为字典")
            if "run" in entry and entry["run"] is not None:
                check(isinstance(entry["run"], str) and bool(entry["run"].strip()),
                      "n1_results 中的 run 须为非空字符串")
                resolved_n1 = req.service.resolve(entry["run"])
                n1_items.append(dict(
                    outage=entry.get("outage") or entry.get("label") or resolved_n1.name,
                    converged=True,
                    result=checked_result(resolved_n1),
                ))
            else:
                check(entry.get("converged") is False and "result" not in entry,
                      "n1_results 收敛项必须引用已封存运行目录 run，禁止注入未核验结果")
                n1_items.append(dict(
                    outage=str(entry.get("outage") or entry.get("label") or "未命名开断"),
                    converged=False,
                    note=str(entry.get("note") or ""),
                ))
    return build_powerflow_report(
        cases, req.dest,
        title=req.opt.get("title") or "电力系统潮流计算分析报告",
        drawings=drawings,
        v_limits=req.opt.get("v_limits"),
        load_limit_pct=req.opt.get("load_limit_pct", 80.0),
        comparison_mode=req.opt.get("comparison_mode", "auto"),
        n1_results=n1_items,
        drawing_dpi=req.opt.get("drawing_dpi", 300),
    )


def _package_delivery(req):
    from . import workspace_mgr
    return workspace_mgr.package_delivery(req.service.root, req.dest, req.opt)


def _cleanup(req):
    from . import workspace_mgr
    check(set(req.opt) <= {"dry_run", "include_legacy_tmp"}, "cleanup 只接受 dry_run、include_legacy_tmp")
    return workspace_mgr.cleanup_workspace(
        req.service.root,
        dry_run=req.opt.get("dry_run", True),
        include_legacy_tmp=req.opt.get("include_legacy_tmp", False),
    )


def _xiidm(req):
    from . import xiidm
    check(req.src is not None and req.src.exists(), "请指定 PSASP 纯交流 LF 目录或电网模型文件")
    if req.src.is_dir() and any(p.name.upper() == "LF.L1" and p.is_file() for p in req.src.iterdir()):
        slg_path = req.service.resolve(req.opt["slg"]) if req.opt.get("slg") else None
        return xiidm.from_lf_folder(req.src, req.dest, req.opt, slg_path=slg_path)
    return xiidm.from_grid_model(req.src, req.dest, req.opt)


HANDLERS = {
    "doctor": _doctor,
    "route": _route,
    "detect": _detect,
    "scan": _scan,
    "temp": _temp,
    "diagnose": _diagnose,
    "snapshot": _snapshot,
    "calibrate": _calibrate,
    "import": _import,
    "native": _native,
    "batch": _batch,
    "prepare": _prepare,
    "patch": _patch,
    "restore": _restore,
    "audit": _audit,
    "diff": _diff,
    "verify": _verify,
    "desktop": _desktop,
    "capture": _capture,
    "menu": _menu,
    "invoke": _invoke,
    "export": _export,
    "database": _database,
    "dynamics": _dynamics,
    "bridge": _bridge,
    "discover": _discover,
    "encoding": _encoding,
    "fieldtest": _fieldtest,
    "observe": _observe,
    "act": _act,
    "collect": _collect,
    "model": grid.model,
    "shortcircuit": grid.shortcircuit,
    "scnative": grid.scnative,
    "scimport": grid.scimport,
    "sccompare": grid.sccompare,
    "setting": grid.setting,
    "simulate": grid.simulate,
    "slg": _slg,
    "balance": _balance,
    "report": _report,
    "packagedelivery": _package_delivery,
    "cleanup": _cleanup,
    "xiidm": _xiidm,
}

# Preserve CLI help and doctor ordering without maintaining a second command list.
ACTIONS = tuple(HANDLERS)

# These handlers validate their own inputs. They return directly
# without creating a generic result directory (fieldtest has its own journal).
_SELF_MANAGED = {"doctor", "discover", "encoding", "fieldtest", "cleanup"}
_READ_ONLY = {"verify", "route", "detect", "temp", "scan"}
_NO_SOURCE = {"desktop", "capture", "menu", "export", "observe", "collect", "packagedelivery", "cleanup"}


class Service:
    def __init__(self, root):
        self.root = workspace_root(root)
        self.binding_status = binding.restore(self.root)

    def resolve(self, value):
        return inside(self.root, value)

    def cli_options(self, filename, inline):
        """Both review and execution accept the same explicit JSON object."""
        if filename is not None:
            options = load(self.resolve(filename))
        elif inline is not None:
            options = json.loads(inline, object_pairs_hook=unique, parse_constant=number)
        else:
            return {}
        check(isinstance(options, dict), "options 必须为 JSON 对象")
        return options

    def page(self, run, table, offset=0, limit=20):
        """Return a bounded slice of a top-level array in a verified run."""
        check(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 100,
              "offset 须为非负整数，limit 须为 1 到 100 的整数")
        check(isinstance(table, str) and table.isidentifier() and len(table) <= 80, "表名无效")
        path = self.resolve(run)
        check(path.parent == self.root / "runs", "仅接受 runs 下的单次运行目录")
        meta = sealed(path, *ACTIONS)
        for name in ("summary.json", "result.json"):
            if name not in meta["files"]:
                continue
            file = inside(path, name)
            data = load(file)
            check(digest(file) == meta["files"][name], "读取过程中运行文件有变化")
            rows = data.get(table)
            if isinstance(rows, list):
                end = offset + limit
                return dict(run=run, table=table, offset=offset, limit=limit,
                            total=len(rows), rows=rows[offset:end], truncated=end < len(rows),
                            next_offset=end if end < len(rows) else None)
        check(False, "运行中没有此列表，请用 truncated_tables 中的名称或 buses、branches")

    def call(self, command, path=None, *, options=None, profile=None, other=None,
             engine=None, confirm=False):
        check(command in ACTIONS, "无此原生操作。未运行任何替代计算")
        opt = options if options is not None else {}
        check(isinstance(opt, dict), "options 必须为 JSON 对象")
        check(engine is None or command == "bridge", "--engine 只适用于 bridge")
        if command in WRITES:
            check(confirm is True, "当前操作需要明确授权和 --confirm")
        handler = HANDLERS[command]
        req = Request(self, path, opt, profile, engine, confirm)
        if command in _SELF_MANAGED:
            return handler(req)
        interactive = guard_ui(command, opt, confirm)
        example = command == "bridge" and path is None and engine == "powsybl"
        automatic = command == "route" and path is None and "request" in opt
        if command not in _NO_SOURCE and not example and not automatic and not (command == "report" and opt.get("cases")):
            check(path, f"{command} 需要工作区相对路径")
            req.src = self.resolve(path)
        if command in ("temp", "diagnose"):
            check(set(opt) <= {"max_age_hours", "allow_dc"}, "诊断仅接受 max_age_hours 和 allow_dc")
        if command in _READ_ONLY:
            return handler(req)
        if command in ("native", "import", "batch"):
            check(profile, "请指定按本机、作业和单位确认过的 profile")
            req.calibration = load(self.resolve(profile))
            native._check_profile(req.calibration)
            if command != "import":
                ensure_native(req.src, req.calibration, self.root)
        if command in ("audit", "diff", "batch", "sccompare"):
            check(other, "需要另一份文件或计划运行目录 --other")
            req.second = self.resolve(other)
        if command in ("native", "batch", "bridge", "scnative"):
            from . import consent
            req.approval = consent.consume(self, command, path, options=opt, profile=profile, other=other,
                                           engine=engine, calibration=req.calibration)
        if command == "export":
            check(path, "指定还不存在的工作区导出路径")
            req.target = inside(self.root, path, existing=False)
            check(req.target.parent.is_dir() and not req.target.exists(), "导出目录必须存在，文件必须新建")
        req.dest = dest = new_run(self.root, command)
        rel = dest.relative_to(self.root).as_posix()
        request = dict(command=command, path=str(path) if path is not None else None,
                       options=opt, profile=profile, other=other, engine=engine)
        if interactive:
            req.opt = {k: v for k, v in opt.items() if k != "fallback_reason"}
        try:
            payload = handler(req)
            for key in ("rows", "issues", "differences"):
                items = payload.get(key)
                if items and all(isinstance(r, dict) for r in items):
                    table(dest / f"{key}.csv", items)
            if command in ("patch", "restore"):
                payload["profile_hint"] = {"expected_input_hash": payload["after_hash"]}
            if interactive:
                payload["fallback_reason"] = opt["fallback_reason"]
            save(dest / "summary.json", payload)
            if command not in ("desktop", "capture", "menu", "invoke", "observe", "act"):
                save(dest / "request.json", request)
            if command in ("native", "import", "batch"):
                save(dest / "profile.json", req.calibration)
            seal(dest, command, payload.get("source", command), request_hash=fingerprint(request))
            return {"run": rel, **summarize(payload)}
        except Exception as exc:
            save(dest / "error.json", dict(command=command, error=str(exc), completed=False))
            raise
