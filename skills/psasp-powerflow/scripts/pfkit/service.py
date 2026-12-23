"""Application layer shared by the CLI, MCP server and automated tests."""
from __future__ import annotations

import importlib.metadata
import os
import platform
import shutil
from pathlib import Path

from . import VERSION, ac, audit, native, studies
from .common import check, fingerprint, inside, load, new_run, save, seal, table, verify

ASSETS = Path(__file__).resolve().parents[2] / "assets"
STUDIES = ("fault3", "smib", "per_unit", "regulate", "sensitivity", "small_signal", "harmonics", "dispatch")
ACTIONS = ("doctor", "demo", "solve", "template", "excel", "matpower", "scan", "temp", "import", "native", "cards",
           "patch", "database", "scenarios", "audit", "diff", "verify", "desktop", "topology", "margin",
           *STUDIES)


def doctor():
    from .probe import probe
    versions = {}
    for name in ("numpy", "openpyxl", "mcp"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return dict(version=VERSION, python=platform.python_version(), packages=versions,
                platform=platform.platform(), capabilities=probe(),
                render_path_candidates=[s for s in ["inkscape", "chromium", "google-chrome",
                                                     "msedge", "chrome"] if shutil.which(s)],
                allow_ui=os.environ.get("PSASP_ALLOW_UI") == "1", actions=list(ACTIONS))


def summarize(data):
    """Never ship every LF card, matrix, or a long time series in MCP text."""
    visible = {}
    for k, value in data.items():
        if isinstance(value, list) and len(value) > 20:
            visible[k] = value[:20]
            visible[k + "_total"] = len(value)
        elif k in ("files", "reverse") and isinstance(value, dict):
            visible[k + "_total"] = len(value)
        else:
            visible[k] = value
    return visible


def checked_result(path):
    if path.is_dir():
        path = inside(path, "result.json")
    check(path.name == "result.json", "请选择已封存的运行目录或 result.json")
    check(verify(path.parent)["ok"], "运行清单校验失败，先重新生成结果")
    return load(path)


class Service:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(exist_ok=True, parents=True)
        check(self.root.parent != self.root, "请勿把整个磁盘作为工作区")

    def resolve(self, value):
        return inside(self.root, value)

    def call(self, command, path=None, *, options=None, profile=None, other=None,
             render=False, confirm=False):
        check(command in ACTIONS, "未识别的命令")
        opt = options if options is not None else {}
        check(isinstance(opt, dict), "options 必须为 JSON 对象")
        if command == "doctor":
            return doctor()
        src = None
        if command not in ("demo", "desktop", "per_unit", "smib", "small_signal", "template"):
            check(path, f"{command} 需要相对路径")
            src = self.resolve(path)
        if command == "verify":
            return verify(src)
        if command == "temp":
            return summarize(native.inspect_temp(src))
        if command == "scan":
            return summarize(audit.inventory(src))
        if command in ("import", "native", "cards"):
            check(profile, "需指定与本机核对的单位及字段 profile 文件")
            calibration = load(self.resolve(profile))
        if command in ("diff", "audit"):
            check(other, "需要第二个路径 other")
            second = self.resolve(other)
        if command == "native":
            check(confirm is True, "需确认获准在独立目录运行本机 PSASP")
        dest = new_run(self.root, command)
        rel = dest.relative_to(self.root).as_posix()
        request = dict(command=command, path=str(path) if path is not None else None,
                       options=opt, profile=profile, other=other, render=render)
        try:
            case = None
            if command == "demo":
                case = load(ASSETS / "ring.json")
            elif command in ("solve", "scenarios", "fault3", "sensitivity", "regulate", "harmonics", "dispatch", "margin"):
                case = load(src)
            if command == "excel":
                from .exchange import import_workbook
                case = import_workbook(src)
            if command == "matpower":
                from .matpower import import_m
                case = import_m(src)
            if command == "cards":
                from .cards import import_case
                case = import_case(src, calibration)
            if case is not None:
                save(dest / "case.json", case)
            if command in ("demo", "solve", "cards", "import", "native", "matpower", "excel"):
                from .report import publish
                if command == "import":
                    result = native.read_result(src, calibration)
                elif command == "native":
                    result = native.run_native(src, dest, calibration, opt.get("timeout", 120))
                else:
                    result = ac.solve(case)
                layout = opt.get("layout", (case or {}).get("layout"))
                payload = self._reports(dest, result, layout, render, publish)
            elif command in ("topology", "margin"):
                import subprocess
                from .report import _render, _renderer
                if command == "topology":
                    from .topology import publish as topology
                    result = checked_result(src)
                    payload = topology(result, dest, opt)
                    payload.update(source=result["source"], input_hash=result["input_hash"])
                else:
                    from .margin import publish as margin
                    payload = margin(case, dest, opt)
                    payload.update(source="independent-ac", input_hash=fingerprint(case))
                payload["renderer"] = None
                if render:
                    engine, exe = _renderer()
                    if exe:
                        try:
                            _render(dest / f"{command}.svg", exe, engine)
                            payload["renderer"] = engine
                        except (OSError, subprocess.SubprocessError, ValueError) as exc:
                            payload["render_note"] = f"已保留 SVG，渲染失败 {type(exc).__name__}"
                    else:
                        payload["render_note"] = "未找到 Inkscape 或 Chromium，已保留 SVG"
            elif command == "template":
                from .exchange import write_template
                payload = write_template(dest)
            elif command == "desktop":
                from .desktop import desktop
                params = {**opt, "confirm": confirm}
                action = params.pop("action")
                payload = desktop(action, params, dest)
            elif command == "scenarios":
                rows = ac.scenarios(case, opt.get("factors", []), opt.get("outages", []),
                                    opt.get("n1", True))
                payload = {"model": "ac-scenarios", "rows": rows}
            elif command == "small_signal":
                from .spectrum import small_signal
                payload = small_signal(opt)
            elif command == "harmonics":
                from .spectrum import harmonics
                payload = harmonics(case, opt)
            elif command == "dispatch":
                from .dispatch import dispatch
                payload = dispatch(case, opt)
            elif command in STUDIES:
                payload = studies.study(command, case, opt)
            elif command == "database":
                payload = audit.database(src, dest)
            elif command == "patch":
                payload = native.stage_patch(src, dest, opt["patches"])
            elif command == "diff":
                payload = audit.diff(checked_result(src), checked_result(second))
            elif command == "audit":
                payload = audit.audit_export(second, checked_result(src), opt)
            else:
                raise ValueError("未知动作")
            for k in ["rows", "issues", "differences"]:
                if payload.get(k):
                    table(dest / f"{k}.csv", payload[k])
            save(dest / "summary.json", payload)
            if command != "desktop":
                save(dest / "request.json", request)
            if profile and command in ("import", "native", "cards"):
                save(dest / "profile.json", calibration)
            seal(dest, command, payload.get("source", payload.get("model", command)),
                 request_hash=fingerprint(request))
            return {"run": rel, **summarize(payload)}
        except Exception as exc:
            save(dest / "error.json", dict(command=command, error=str(exc), completed=False))
            raise

    @staticmethod
    def _reports(dest, result, layout, render, publish):
        view = publish(result, dest, layout=layout, render=render)
        audit.workbook(dest, result)
        if result.get("shunts"):
            table(dest / "shunts.csv", result["shunts"])
        return dict(source=result["source"], converged=True, summary=result["summary"],
                    warnings=result["warnings"], q_limits=result["q_limits"],
                    input_hash=result["input_hash"], view=view,
                    buses=len(result["buses"]), branches=len(result["branches"]))
