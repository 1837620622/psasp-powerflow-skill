"""Single application boundary for real software, files and diagnostic evidence."""
from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import time
from pathlib import Path

from . import VERSION, audit, binding, bridges, computer, deliver, discovery, dynamics, field, native, operations, protocol, route, textcodec
from .common import check, digest, fingerprint, inside, load, new_run, save, seal, table, verify, workspace_root
from .desktop import desktop
from .probe import probe

ACTIONS = ("doctor", "route", "detect", "scan", "temp", "diagnose", "snapshot", "calibrate",
           "import", "native", "batch", "prepare", "patch", "restore", "audit", "diff", "verify",
           "desktop", "capture", "menu", "invoke", "export", "database", "dynamics", "bridge",
           "discover", "encoding", "fieldtest", "observe", "act", "collect")
WRITES = {"native", "batch", "invoke", "bridge", "act", "fieldtest"}
FALLBACK = ("no_native_interface", "dialog_only", "manual_recovery")


def guard_ui(command, opt, confirm):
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
    info = protocol.detect(src)
    check("lf-ac-input-prefix" in info["candidates"], "未匹配本机 LF 输入前缀，暂停执行")
    check(not info["probe"]["family_conflict"] and not any("冲突" in w for w in info["warnings"]),
          "程序版本或项目家族冲突，请先核对本机软件")
    # The parent project, unlike a copied Temp, may carry the only version evidence.
    if src != root and src.name.casefold() == "temp":
        parent = protocol.detect(src.parent)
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


class Service:
    def __init__(self, root):
        self.root = workspace_root(root)
        self.binding_status = binding.restore(self.root)

    def resolve(self, value):
        return inside(self.root, value)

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
        if command == "doctor":
            return dict(doctor(), binding=self.binding_status,
                        interface_priority=["native", "batch", "file_export", "manual_fallback"])
        if command == "discover":
            return discovery.discover()
        if command == "encoding":
            check(path and set(opt) <= {"encoding"}, "encoding 需要文件名，可选编码名称")
            target = self.resolve(path)
            check(target.is_file() and target.stat().st_size <= native.MAX_FILE, "请选择本地纯文本文件")
            return textcodec.describe(target.read_bytes(), opt.get("encoding"))
        if command == "fieldtest":
            return field.run(self, path, profile, opt)
        interactive = guard_ui(command, opt, confirm)
        src = None
        if command not in ("desktop", "capture", "menu", "export", "observe", "collect"):
            if command != "bridge" or path is not None or engine != "powsybl":
                check(path, f"{command} 需要工作区相对路径")
                src = self.resolve(path)
        if command == "verify":
            return verify(src)
        if command == "route":
            return route.plan(src, opt.get("task", "inspect"))
        if command == "detect":
            return summarize(protocol.detect(src, opt))
        if command in ("temp", "diagnose"):
            check(set(opt) <= {"max_age_hours"}, "诊断仅接受 max_age_hours")
        if command == "temp":
            return summarize(native.inspect_temp(src, **opt))
        if command == "scan":
            return summarize(audit.inventory(src))
        if command in ("native", "import", "batch"):
            check(profile, "请指定按本机、作业和单位确认过的 profile")
            calibration = load(self.resolve(profile))
            native._check_profile(calibration)
            if command != "import":
                ensure_native(src, calibration, self.root)
        if command in ("audit", "diff", "batch"):
            check(other, "需要另一份文件或计划运行目录 --other")
            second = self.resolve(other)
        if command in ("native", "batch", "bridge"):
            from . import consent
            consent.consume(self, command, path, options=opt, profile=profile, other=other,
                            engine=engine, calibration=calibration if command != "bridge" else None)
        if command == "export":
            check(path, "指定还不存在的工作区导出路径")
            target = inside(self.root, path, existing=False)
            check(target.parent.is_dir() and not target.exists(), "导出目录必须存在，文件必须新建")
        dest = new_run(self.root, command)
        rel = dest.relative_to(self.root).as_posix()
        request = dict(command=command, path=str(path) if path is not None else None,
                       options=opt, profile=profile, other=other, engine=engine)
        if interactive:
            opt = dict(opt)
            reason = opt.pop("fallback_reason")
        try:
            if command == "collect":
                payload = deliver.collect(self.root, dest, opt)
            elif command == "observe":
                payload = computer.observe(dest, opt)
            elif command == "act":
                sealed(src, "observe")
                payload = computer.act(src, dest, opt)
            elif command == "snapshot":
                payload = operations.snapshot(src, dest)
            elif command == "diagnose":
                payload = operations.diagnose(src, **opt)
            elif command == "calibrate":
                payload = protocol.calibrate(src, opt)
                save(dest / "profile.json", payload["profile"])
            elif command in ("native", "import"):
                if command == "import":
                    result = native.read_result(src, calibration)
                else:
                    result = native.run_native(src, dest, calibration, opt.get("timeout", 120))
                payload = operations.write_result(dest, result)
            elif command == "prepare":
                payload = operations.batch(src, dest, opt)
            elif command == "batch":
                sealed(second, "prepare")
                plan = load(inside(second, "plan.json"))
                options = dict(plan=plan, plan_hash=opt.get("plan_hash"), timeout=opt.get("timeout", 120))
                payload = operations.batch(src, dest, options, calibration)
            elif command == "desktop":
                params = dict(opt, confirm=confirm)
                payload = desktop(params.pop("action"), params, dest)
            elif command == "capture":
                params = dict(opt)
                view = params.pop("view", True)
                check(type(view) is bool, "view 必须为布尔值")
                payload = desktop("capture_view" if view else "screenshot", params, dest)
            elif command == "menu":
                from . import navigation
                payload = navigation.plan(opt, dest)
            elif command == "invoke":
                from . import navigation
                sealed(src, "menu")
                frozen = load(inside(src, "summary.json"))["plan"]
                check(frozen, "菜单计划未定位到唯一动作")
                payload = navigation.invoke(dict(plan=frozen, confirm=confirm), dest)
            elif command == "export":
                check(set(opt) <= {"timeout"}, "导出监听只接受 timeout")
                payload = route.capture_export(target, dest, time.time_ns(), opt.get("timeout", 90))
            elif command == "dynamics":
                payload = dynamics.inspect(src, dest, opt)
            elif command == "bridge":
                if engine == "powsybl":
                    from . import powsybl
                    payload = powsybl.run(src, dest, opt)
                else:
                    payload = bridges.run(engine, src, dest, opt)
                payload["ok"] = payload.get("converged") is True
            elif command == "database":
                payload = audit.database(src, dest)
            elif command == "patch":
                payload = native.stage_patch(src, dest, opt["patches"])
            elif command == "restore":
                sealed(src, "patch", "restore")
                patch = load(inside(src, "patch.json"))
                payload = native.stage_patch(inside(src, "inputs"), dest, patch["reverse"])
                check(payload["before_hash"] == patch["after_hash"], "待恢复输入发生变化")
                payload["byte_identical"] = payload["after_hash"] == patch["before_hash"]
            elif command == "diff":
                left = checked_result(src)
                if opt and set(opt) != {"atol"}:
                    from .crosscheck import compare
                    right = sealed(second, "bridge")
                    check(right["source"] == "powsybl-native", "有映射时右侧应为 PowSyBl 交流运行目录")
                    payload = compare(left, second, opt, dest)
                else:
                    payload = audit.diff(left, checked_result(second), atol=opt.get("atol"))
            elif command == "audit":
                payload = audit.audit_export(second, checked_result(src), opt)
            else:
                raise ValueError("命令未绑定")
            for key in ("rows", "issues", "differences"):
                items = payload.get(key)
                if items and all(isinstance(r, dict) for r in items):
                    table(dest / f"{key}.csv", items)
            if "inputs" in payload:
                payload["profile_hint"] = {"expected_input_hash": payload["after_hash"]}
            if interactive:
                payload["fallback_reason"] = reason
            save(dest / "summary.json", payload)
            if command not in ("desktop", "capture", "menu", "invoke", "observe", "act"):
                save(dest / "request.json", request)
            if command in ("native", "import", "batch"):
                save(dest / "profile.json", calibration)
            seal(dest, command, payload.get("source", command), request_hash=fingerprint(request))
            return {"run": rel, **summarize(payload)}
        except Exception as exc:
            save(dest / "error.json", dict(command=command, error=str(exc), completed=False))
            raise
