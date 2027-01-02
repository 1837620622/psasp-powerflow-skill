"""Read-only PSASP project hints and local, evidence-bound LF profile drafts."""
from __future__ import annotations

import itertools
import math
import os
import re
import stat
from pathlib import Path

from . import native, textcodec
from .common import Problem, check, fingerprint, number
from .probe import probe

_LF = native.INPUTS | native.RESULTS
_PROTOCOL = "lf-ac-csv-candidate"
_FIELDS = ("pi_mw", "qi_mvar", "pj_mw", "qj_mvar")
_LIMITS = dict(vm_pu=0.0005, angle_deg=0.005, **dict.fromkeys(_FIELDS, 0.005))


def _entries(root):
    """Inspect only physical entries in this directory, including on Windows."""
    st = root.lstat()
    check(stat.S_ISDIR(st.st_mode) and not getattr(st, "st_file_attributes", 0) & 1024,
          "请选择实体工程或 Temp 目录")
    files, dirs = {}, {}
    with os.scandir(root) as entries:
        for index, entry in enumerate(entries):
            check(index < 15000, "目录过大，请指定单个工程或作业")
            key = entry.name.lower()
            if key.upper() not in _LF and key not in ("db", "temp") and not key.endswith(
                    (".pro", ".psasp", ".dat", ".myd", ".myi", ".frm")):
                continue
            st = entry.stat(follow_symlinks=False)
            check(not getattr(st, "st_file_attributes", 0) & 1024 and
                  (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)),
                  "工程标记或潮流文件为链接或特殊文件")
            check(key not in dirs and key not in files, "同名标记冲突，请选择单一作业")
            (dirs if stat.S_ISDIR(st.st_mode) else files)[key] = Path(entry.path)
    return files, dirs


def _markers(files, dirs):
    # Read only a small prefix, never resolve paths or commands from a data file.
    dat = [p for name, p in files.items() if name.endswith(".dat")]
    check(len(dat) <= 64, "DAT 文件过多，请选择单个工程")
    headers = []
    for path in dat:
        with path.open("rb") as f:
            head = f.read(65537)
        if len(head) > 65536:
            # Stop at a complete LF-delimited record, not mid-character.
            last = head.rfind(b"\n", 0, 65536)
            if last < 0:
                continue
            head = head[:last + (2 if b"\x00" in head and last % 2 == 0 else 1)]
        try:
            prefix = textcodec.decode(head)[0].replace("\r\n", "\n").replace("\r", "\n")
        except Problem:
            continue  # Unrelated binary DAT files are not project markers.
        match = re.match(r"PSASP\s*([67](?:\.\d{1,3}){1,3})[ \t]+LF[ \t]*\n",
                         prefix, re.I | re.ASCII)
        if match and re.search(r"(?m)^9L", prefix) and re.search(r"(?m)^0B", prefix):
            headers.append(match.group(1))
    db = _entries(dirs["db"])[0] if "db" in dirs else files
    tables = [s for s in ("cdb_bus", "cdb_acline", "cdb_load")
              if all(s + suffix in db for suffix in (".frm", ".myd", ".myi"))]
    projects = [p for name, p in files.items() if name.endswith(".psasp")]
    check(len(projects) <= 64, "PSASP 工程文件过多，请指定单个工程")
    project_versions = set()
    for path in projects:
        with path.open("rb") as stream:
            head = stream.read(65537)
        if len(head) > 65536:
            continue
        try:
            body = textcodec.decode(head)[0]
        except Problem:
            continue
        section = ""
        for line in body.splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().casefold()
            if section == "project":
                match = re.fullmatch(r"version\s*=\s*([67](?:\.\d{1,6}){1,4})", line, re.I | re.ASCII)
                if match:
                    project_versions.add(match.group(1))
    legacy = sum(k.endswith(".pro") for k in files)
    families = {v[0] + ".x" for v in (*headers, *project_versions)}
    if tables and (projects or legacy):
        families.add("7.x")
    return dict(dat_lf_headers=sorted(headers), psasp_files=len(projects), pro_files=legacy,
                psasp_project_versions=sorted(project_versions),
                cdb_triplets=tables, family_hints=sorted(families))


def _layout(data):
    result = {}
    for name, blob in sorted(data.items()):
        text, decoder = native._decode(blob)
        entry = dict(decoder=decoder)
        if not text.strip():
            result[name] = dict(entry, empty=True)
            continue
        if not name.endswith(".LIS"):
            rows = (native._row(x) for x in text.splitlines() if x.strip())
            widths = set()
            for row in rows:
                widths.add(len(row))
                check(len(widths) <= 64 and len(row) <= 1024, f"{name} 列数异常")
            entry["columns"] = sorted(widths)
        result[name] = entry
    return result


def _age(options):
    age = number(options.get("max_age_hours", 168))
    check(0 < age <= 876000, "归档时效范围无效")
    return age


def detect(folder, options=None):
    """Describe one project and at most one job. No execution or inferred units."""
    options = {} if options is None else options
    check(isinstance(options, dict) and set(options) <= {"max_age_hours", "allow_dc"},
          "detect 仅支持 max_age_hours 和 allow_dc")
    age = _age(options)
    allow_dc = options.get("allow_dc", False)
    check(type(allow_dc) is bool, "allow_dc 须为布尔值")
    root = Path(folder)
    report = dict(ok=False, read_only=True, project_family="unknown", protocol="unknown",
                  candidates=[], probe=probe(), files={}, layout_fingerprint=None,
                  issues=[], warnings=[], runtime_verified=False)
    try:
        files, dirs = _entries(root)
        markers = report["markers"] = _markers(files, dirs)
        hints = markers["family_hints"]
        check(len(hints) <= 1, "同目录的工程家族标记冲突，请分别选择工程")
        if hints:
            report["project_family"] = hints[0]
        if len(markers["psasp_project_versions"]) > 1:
            report["warnings"].append("工程头存在不同版本标记，请确认对应的工程和本机安装")
        if markers["dat_lf_headers"]:
            report["candidates"].append("dat-lf-header-only")
        if markers["cdb_triplets"]:
            report["candidates"].append("cdb-myisam-names-only")
        if markers["pro_files"] or markers["psasp_files"]:
            report["candidates"].append("project-extension-only")
        installation = report["probe"]
        if installation.get("version_conflict"):
            report["warnings"].append("图形程序与潮流引擎的版本冲突，请确认同一套安装和补丁")
        if installation["family_conflict"] or (
                hints and installation["installed_family"] not in ("unknown", hints[0])):
            report["warnings"].append("工程或本机程序家族线索冲突，请核对实际安装及对应作业")
        roots = [root] if any(k.upper() in _LF for k in files) else []
        if "temp" in dirs and any(k.upper() in _LF for k in _entries(dirs["temp"])[0]):
            roots.append(dirs["temp"])
        check(len(roots) <= 1, "当前目录和 Temp 内均有潮流文件，请明确选择单一作业")
        check(roots, "未找到原生 LF 作业，工程标记仅供定位，请选择该次计算的 Temp")
        report["lf_directory"] = roots[0].relative_to(root).as_posix()
        data, evidence = native._snapshot(roots[0])
        report["files"] = evidence
        layout = report["layout"] = _layout(data)
        report["layout_fingerprint"] = fingerprint(layout)
        state = native._diagnose(data, evidence, age, allow_dc=allow_dc)
        report.update(case=state["case"], input_hash=state["input_hash"])
        report["warnings"].extend(state["warnings"])
        report["issues"].extend(state["issues"])
        if state["ready_to_run"]:
            report["candidates"].append("lf-acdc-input-prefix" if allow_dc else "lf-ac-input-prefix")
        if state["ok"]:
            nodes, _, _ = native._parse_rows(data, state["case"], allow_dc=allow_dc)
            native._source_rows(data, {str(n): dict(pg=None, qg=None, pd=None, qd=None)
                                       for n in nodes}, 1)
            if allow_dc and state["case"].get("dc_count"):
                native._dc_rows(data, state["case"]["base_mva"], state["case"]["dc_count"], nodes)
            protocol_name = "lf-acdc-csv-candidate" if allow_dc else _PROTOCOL
            report["protocol"] = protocol_name
            report["candidates"].append(protocol_name)
            report["ok"] = True
    except (OSError, ValueError, IndexError, OverflowError) as exc:
        report["issues"].append("无法读取工程目录或文件" if isinstance(exc, OSError) else str(exc))
    return report


def _match(options, nodes, voltages, lines, base):
    bus, branch = options["bus"], options["branch"]
    check(isinstance(bus, dict) and set(bus) == {"id", "vm_pu", "angle_deg"},
          "母线需提供 id、vm_pu、angle_deg")
    check(isinstance(branch, dict) and set(branch) == {"kind", "i", "j", "circuit", *_FIELDS},
          "支路需指定 kind、i、j、circuit、pi_mw、qi_mvar、pj_mw、qj_mvar")
    n = native._int(bus["id"])
    check(n > 0 and n in nodes, "参考母线必须为本作业的实体母线")
    key = tuple(native._int(branch[k]) for k in ("i", "j", "circuit"))
    check(key[0] != key[1], "参考支路必须跨母线")
    check(branch["kind"] in ("line", "transformer"), "kind 仅支持 line 或 transformer")
    code = 2 if branch["kind"] == "line" else 3
    matches = [flow for k, endpoints, flow, _ in lines if k == code and key == endpoints]
    check(len(matches) == 1, "请按原生 I/J 顺序和回路编号选择一条在运支路")
    ref = {k: number((bus if k in bus else branch)[k]) for k in _LIMITS}
    check(ref["vm_pu"] > 0, "参考母线电压须为正")
    check(ref["pi_mw"] * ref["pj_mw"] < 0 and ref["pi_mw"] + ref["pj_mw"] > 0.01,
          "请选择两端有功方向相反、损耗大于 0.01 MW 的支路，两端以流入支路为正")
    u, a = voltages[n]
    hits = []
    for voltage, angle, power, j_end in itertools.product(
            ("pu", "kV"), ("deg", "rad"), ("pu", "MW"), ("injection", "through")):
        scale = base if power == "pu" else 1
        sign = 1 if j_end == "injection" else -1
        observed = dict(vm_pu=u if voltage == "pu" else u / nodes[n][1],
                        angle_deg=a if angle == "deg" else math.degrees(a))
        observed.update({k: x * scale * (sign if i >= 2 else 1)
                         for i, (k, x) in enumerate(zip(_FIELDS, matches[0], strict=True))})
        errors = {k: abs(observed[k] - ref[k]) for k in ref}
        if all(errors[k] <= limit for k, limit in _LIMITS.items()):
            hits.append((dict(voltage=voltage, angle=angle, power=power, j_end=j_end), errors))
    check(hits, "没有匹配的单位与端点符号，请复核作业、参考值、字段和 I/J 方向")
    check(len(hits) == 1, "候选不唯一，请换用相角明显非零、基准不为 1 的参考点")
    return hits[0]


def calibrate(folder, options):
    """Match 16 candidate interpretations using independently confirmed UI values."""
    required = {"confirmed", "base_mva", "bus", "branch"}
    optional = {"expected_case", "expected_input_hash", "max_age_hours", "require_trace", "allow_dc"}
    check(isinstance(options, dict) and required <= set(options) <= required | optional,
          "需提供 confirmed、base_mva、bus、branch，请检查是否有未知字段")
    check(options["confirmed"] is True, "请先确认参考值来自本机同一作业，confirmed 必须为 true")
    allow_dc = options.get("allow_dc", False)
    check(type(allow_dc) is bool, "allow_dc 必须为布尔值")
    root = Path(folder)
    _entries(root)
    data, files = native._snapshot(root)
    age = _age(options)
    state = native._diagnose(data, files, age, allow_dc=allow_dc)
    check(state["ok"], " | ".join(state["issues"]))
    case = state["case"]
    native._identity(case, files, options)
    trace = options.get("require_trace", True)
    check(type(trace) is bool, "require_trace 必须为布尔值")
    check(not trace or state["trace"], "无法核对末次失配，请检查 LFCAL.LIS")
    nodes, voltages, lines = native._parse_rows(data, case, allow_dc=allow_dc)
    units, errors = _match(options, nodes, voltages, lines, case["base_mva"])
    profile = dict(units, base_mva=case["base_mva"], expected_input_hash=state["input_hash"],
                   max_age_hours=age, require_trace=trace)
    if allow_dc:
        profile["allow_dc"] = True
    if case["case_name"]:
        profile["expected_case"] = case["case_name"]
    layout_hash = fingerprint(_layout(data))
    # Reuse all importer checks, including non-reference branches, shunts and sources.
    result = native.read_result(root, profile)
    check(result["evidence"]["files"] == files, "校准期间文件发生变化，请重新核对参考值")
    protocol_name = "lf-acdc-csv-candidate" if allow_dc else _PROTOCOL
    return dict(ok=True, read_only=True, runtime_verified=False, status="draft",
                protocol=protocol_name, profile=profile, layout_fingerprint=layout_hash,
                matched=1, tested=16, absolute_errors=errors, tolerances=dict(_LIMITS),
                warnings=result["warnings"], files=files)
