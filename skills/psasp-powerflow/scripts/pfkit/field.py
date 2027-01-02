"""One run in an isolated LF directory, plus optional read-only window evidence."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from . import audit, native, operations, protocol
from .scratch import child_environment
from .common import Problem, check, load, save, table, workspace_root
from .fieldlog import Journal
from .probe import probe

BASE = Path(__file__).resolve().parents[1]


def folders(roots):
    """Find only plausible jobs in known directories, never past runs or an entire drive."""
    found, visited = [], set()
    avoid = {"runs", "dist", "node_modules", "__pycache__", "venv", "db", "client-configs"}
    pending = [(Path(r), 0) for r in roots]
    while pending and len(visited) < 450:
        p, depth = pending.pop(0)
        try:
            if p in visited or not p.is_dir() or p == p.parent or p.is_symlink() or p.resolve() != p:
                continue
            visited.add(p)
            children = []
            names = set()
            for n, f in enumerate(p.iterdir()):
                if n >= 2500:
                    break
                if f.is_symlink():
                    continue
                if f.is_file():
                    names.add(f.name.upper())
                elif depth < 3 and not f.name.startswith(".") and f.name.casefold() not in avoid:
                    children.append(f)
            if {"LF.L0", "LF.L1"} <= names:
                found.append(p)
            else:
                pending.extend((f, depth + 1) for f in sorted(children))
        except (OSError, RuntimeError):
            continue
    return sorted(set(found))


def selected_folder(path):
    path = Path(path).expanduser()
    check(path.is_absolute() and not str(path).startswith(("\\", "//"))
          and path.parent != path and not path.is_symlink(), "请选择本地作业副本目录")
    if path.name.upper() in native.INPUTS and path.is_file():
        path = path.parent
    original = workspace_root(path, create=False)
    check(original.is_dir(), "请选工程目录或 Temp 文件夹")
    info = protocol.detect(original)
    check(info.get("lf_directory") is not None, "请选择只含一份作业的工程或 Temp 目录")
    return original / info["lf_directory"] if info["lf_directory"] != "." else original


def _legacy_path(path):
    """Report old Windows path risks without including any path text."""
    text = str(path)
    info = dict(non_ascii=not text.isascii(), long_path=len(text.encode("utf-16-le")) // 2 >= 240)
    if sys.platform == "win32":
        try:
            info["ansi_roundtrip"] = text.encode("mbcs").decode("mbcs") == text
        except UnicodeError:
            info["ansi_roundtrip"] = False
    return info


def encoding_evidence(folder):
    _, metadata = native._snapshot(folder)
    return {k: {f: v.get(f) for f in ("encoding", "bom", "newline", "ambiguous")}
            for k, v in metadata.items()}


def checked_raw(dest, result):
    check(result["source"] == "psasp-native-unscaled" and result["units_verified"] is False,
          "原始结果的来源不匹配")
    out = dest / "raw"
    out.mkdir()
    for key in ("buses", "branches", "trace"):
        table(out / (key + ".csv"), result[key])
    save(out / "unscaled.json", result)
    from openpyxl import Workbook
    from .common import cell
    book = Workbook()
    book.active.title = "说明"
    book.active.append(["PSASP 本次程序输出，单位与端点方向未经校准，禁止当作 MW、kV 或角度直接引用。"])
    for code in ("buses", "branches", "trace"):
        ws = book.create_sheet(code)
        columns = list(result[code][0])
        ws.append(columns)
        for row in result[code]:
            ws.append([cell(row[k]) for k in columns])
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
    book.save(out / "原始结果.xlsx")


def _window(options, directory):
    # Bound the waiting time even when PrintWindow is blocked by a vendor dialog.
    with child_environment(directory) as env:
        process = subprocess.run([sys.executable, "-X", "utf8", str(BASE / "field_window.py"),
                                  str(directory), json.dumps(options)],
                                 cwd=BASE, timeout=25, stdin=subprocess.DEVNULL,
                                 capture_output=True, env=env, shell=False)
    if process.returncode:
        raise Problem(process.stderr.decode("utf-8", errors="replace")[-600:] or "窗口取图失败")
    return json.loads(process.stdout)


def choose_window(items, hwnd=None):
    candidates = [i for i in items if not i["minimized"] and (hwnd is None or i["hwnd"] == hwnd)]
    check(len(candidates) == 1, "PSASP 存在多个可见窗口或没有可用窗口，请只保留目标图窗或指定 hwnd")
    return candidates[0]


def capture(journal, label, hwnd=None, previous=None):
    journal.step("capture_" + label)
    out = journal.folder / label
    out.mkdir()
    try:
        items = _window({"action": "list_windows"}, out)["windows"]
        window = choose_window(items, hwnd)
        evidence = _window({"action": "capture_view", "hwnd": window["hwnd"]}, out)
        if previous:
            check(all(previous[k] == evidence[k] for k in ("pid", "process_start_filetime", "hwnd", "title")),
                  "窗口进程或作业标题发生变化，不能将两张图归入同一作业")
        journal.local[label] = evidence
        if label == "after":
            journal.safe["screenshot"] = True
        return evidence
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        journal.note(exc)
        return None


def execute(j, source, *, profile=None, capture_window=True, hwnd=None, timeout=120,
            before_execute=None):
    from . import consent
    from .service import ensure_native
    check(callable(before_execute), "请从实机测试入口确认本次计算")
    j.step("project")
    folder = selected_folder(source)
    check(not str(folder).startswith(("\\", "//")), "工程副本须位于本地")
    j.local["job"] = str(folder)
    j.step("snapshot")
    snap = operations.snapshot(folder, j.folder)
    j.safe["formats"] = encoding_evidence(j.folder / "Temp")
    j.local["input_hash"] = snap["input_hash"]
    path_info = _legacy_path(j.folder / "native-temp")
    j.safe["work_path"] = path_info
    j.step("profile")
    cfg = load(profile) if profile is not None else None
    if profile is not None:
        native._check_profile(cfg)
    guard = dict(cfg) if cfg is not None else {"expected_input_hash": snap["input_hash"]}
    ensure_native(folder, guard, j.root)
    if cfg is not None:
        check(cfg.get("expected_input_hash") == snap["input_hash"], "配置与当前输入指纹不符")
        cfg = guard
        save(j.folder / "profile.json", cfg)
    j.step("binding")
    grant = before_execute(snap["input_hash"], cfg)
    check(isinstance(grant, dict) and grant.get("command") == "fieldtest"
          and grant.get("job") == str(folder) and grant.get("input_hash") == snap["input_hash"],
          "作业快照与本机确认不一致")
    j.local["probe"] = probe()
    # The script never sends input, launches the GUI or changes a live project.
    first = capture(j, "before", hwnd) if capture_window else None
    # The window read can block for seconds. Revalidate the exact binary after it
    # completes, including users with an explicit path but no environment hash pin.
    j.step("binding")
    check(consent._binary(native._executable(), j.root) == grant.get("installation"),
          "计算程序路径或摘要在确认后发生变化，请重新核对")
    j.step("native")
    allow_dc = bool(cfg and cfg.get("allow_dc", False))
    try:
        if cfg is None:
            result = native.run_unscaled(j.folder / "Temp", j.folder, snap["input_hash"], timeout)
        else:
            result = native.run_native(j.folder / "Temp", j.folder, cfg, timeout)
        j.safe["native_tested"] = True
        j.safe["output_formats"] = encoding_evidence(j.folder / "native-temp")
        j.step("export")
        raw = result if cfg is None else native.read_raw(j.folder / "native-temp", allow_dc=allow_dc)
        checked_raw(j.folder, dict(raw, source="psasp-native-unscaled"))
        j.safe["raw_export"] = True
        if cfg is not None:
            operations.write_result(j.folder, result)
            j.safe["calibrated"] = True
            j.step("comparison")
            baseline = native.inspect_temp(j.folder / "Temp",
                                           max_age_hours=cfg.get("max_age_hours", 168),
                                           allow_dc=allow_dc)
            if (baseline.get("ok") and not baseline.get("stale")
                    and (not cfg.get("require_trace") or baseline.get("trace"))):
                original = native.read_result(j.folder / "Temp", cfg)
                report = audit.diff(original, result)
                save(j.folder / "comparison.json", report)
                j.safe["baseline"] = "different" if report["changed"] else "same"
                check(not report["changed"], "基准结果与本轮存在差异，查看 comparison.json")
            else:
                j.safe["baseline"] = "unavailable"
    except Exception as exc:
        j.note(exc)
    finally:
        if capture_window:
            capture(j, "after", first["hwnd"] if first else hwnd, first)
        if (j.folder / "native-temp").is_dir():
            try:
                report = operations.diagnose(j.folder / "native-temp", allow_dc=allow_dc)
                save(j.folder / "diagnosis.json", report)
                j.safe["diagnostics"] = sorted({m["code"] for m in report["issues"]})
                if not j.safe.get("output_formats"):
                    j.safe["output_formats"] = encoding_evidence(j.folder / "native-temp")
            except (ValueError, OSError) as exc:
                j.step("native")
                j.note(exc)
    j.step("complete")
    j.safe["ok"] = (not j.safe["errors"] and j.safe["native_tested"] and j.safe["raw_export"]
                    and (not capture_window or j.safe["screenshot"]))
    j.safe["capture_requested"] = capture_window
    j.safe["gui_result_link_verified"] = False


def run(service, job, profile, options):
    check(set(options) <= {"capture", "hwnd", "timeout"}, "实机测试参数不支持")
    j = Journal(service.root)
    try:
        j.step("binding")
        check(type(options.get("capture", True)) is bool, "capture 必须为布尔值")
        info = probe()
        j.versions({key + "_version": info[key].get("file_version") for key in ("gui", "engine")})
        check(info["engine"]["status"] == "found", "未找到已绑定的计算引擎，请运行 02-test.cmd")
        j.step("project")
        src = service.resolve(job)
        cfg = service.resolve(profile) if profile else None
        def authorize(_input_hash, calibration):
            from . import consent
            return consent.consume(service, "fieldtest", job, profile=profile, options=options,
                                   calibration=calibration)

        execute(j, src, profile=cfg, before_execute=authorize, capture_window=options.get("capture", True),
                hwnd=options.get("hwnd"), timeout=options.get("timeout", 120))
    except Exception as exc:
        j.note(exc)
    return j.finish()
