"""PSASP 7.4.1 candidate adapter for ordinary AC power flow, with strict checks.

The conventions here are documented in references/native.md. Tests use synthetic
cards, not a vendor installation. This module never edits an input directory.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import stat
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

from . import textcodec
from .probe import ENGINES
from .scratch import child_environment
from .common import Problem, check, digest, fingerprint, number, save

# Only data files. Never take executables, libraries, batch files or previous
# solutions from an uploaded project into the working directory.
INPUTS = frozenset(f"LF.L{x}" for x in "01234567") | {"LF.NL4", "LF.ML4"}
RESULTS = frozenset(f"LF.LP{x}" for x in "1234567") | {
    "LF.CAL", "LFCAL.LIS", "LFREPORT.LIS", "LF.NP4", "LF.MP4",
}
NON_AC = {"LF.L4", "LF.NL4", "LF.ML4", "LF.LP4", "LF.NP4", "LF.MP4"}
MAX_FILE = 48 * 1024**2
MAX_TOTAL = 160 * 1024**2
FIELD_INDEX = {
    "LF.L2": {"in_service": 0, "r": 4, "x": 5, "b_half": 6},
    "LF.L3": {"r": 4, "x": 5, "tap": 6},
    "LF.L5": {"pg4": 3, "qg4": 4, "v04": 5, "pg5": 4, "qg5": 5, "v05": 6},
    "LF.L6": {"pl": 4, "ql": 5},
}
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[DdEe][+-]?\d+)?")
_FAIL = re.compile(
    r"不收敛|未收敛|不成功|计算失败|计算发散|未通过校验|"
    r"\b(?:failed to converge|did not converge|not converged|no convergence|diverged)\b",
    re.IGNORECASE,
)


# Recognize complete result lines, never a case name, input topology or an
# unverified numeric failure code. A generic Problem always stops the batch.
_NOT_CONVERGED = re.compile(
    r"(?:(?:交流)?(?:潮流)?(?:计算|迭代)?(?:不收敛|未收敛|发散)|"
    r"(?:(?:power|load) flow )?(?:failed to converge|did not converge|not converged|"
    r"no convergence|diverged))[。.!！]?", re.IGNORECASE)
_ISLANDED = re.compile(
    r"(?:(?:电力系统|系统|电网|网络)?(?:发生|已)?解列|(?:系统|电网|网络)?出现孤岛|"
    r"(?:(?:system|network|grid) (?:is )?)?islanded|islanding detected)[。.!！]?", re.IGNORECASE)
# Embedded failure text can invalidate a success flag, but it cannot
# establish a recoverable outcome (only a complete native line can do that).
_ISLAND_HINT = re.compile(
    r"(?:系统|电网|网络)(?:发生|已)?解列|出现孤岛|\b(?:islanded|islanding detected)\b",
    re.IGNORECASE)
_SUCCESS = re.compile(
    r"(?:(?:交流)?(?:潮流)?(?:计算|迭代)?(?:收敛|成功)|"
    r"(?:(?:power|load) flow )?(?:converged|successful))[。.!！]?", re.IGNORECASE)
_LICENSE_FAILURE = re.compile(
    r"未授权|(?:许可|授权|加密狗).{0,24}(?:失效|过期|错误|无效|失败|不存在|不足)|"
    r"(?:无效|缺少|未找到).{0,16}(?:许可|授权|加密狗)|"
    r"(?:licen[cs]e|dongle).{0,32}(?:expired|invalid|unavailable|error|failed|denied|not found)|"
    r"(?:no|missing|invalid|expired)[ _-]+(?:licen[cs]e|dongle)", re.IGNORECASE)
_FATAL = re.compile(
    r"许可|授权|加密狗|超时|错误|异常|失败|中止|未通过校验|"
    r"\b(?:licen[cs]e|dongle|timeout|timed out|abort(?:ed)?|fatal|error|denied|"
    r"invalid|failed|failure)\b", re.IGNORECASE)


_LICENSE_OK = re.compile(
    r"(?:(?:授权|许可(?:证)?)(?:验证)?(?:成功|有效|正常)|"
    r"licen[cs]e(?: check)? (?:ok|valid|granted|passed))[。.!！]?", re.IGNORECASE)


class NotConverged(Problem):
    status = "NOT_CONVERGED"


class Islanded(Problem):
    status = "ISLANDED"


def _snapshot(folder, only_inputs=False):
    """Read one stable binary copy. Refuse aliases and mid-read changes."""
    root = Path(folder)
    check(root.is_dir() and not root.is_symlink(), "请提供实体 Temp 目录")
    allowed = INPUTS if only_inputs else INPUTS | RESULTS
    data, files = {}, {}
    total = 0
    for item in sorted(root.iterdir()):
        name = item.name.upper()
        if name not in allowed:
            continue
        check(name not in data, f"同名文件冲突 {name}")
        st = item.lstat()
        check(stat.S_ISREG(st.st_mode) and not getattr(st, "st_file_attributes", 0) & 1024,
              f"拒绝链接或特殊文件 {name}")
        total += st.st_size
        check(st.st_size <= MAX_FILE and total <= MAX_TOTAL, "Temp 文件超出读取上限")
        blob = item.read_bytes()
        after = item.lstat()
        check(len(blob) == st.st_size and os.path.samestat(st, after)
              and st.st_mtime_ns == after.st_mtime_ns, f"文件正在变化 {name}")
        files[name] = dict(bytes=len(blob), mtime_ns=st.st_mtime_ns,
                           sha256=hashlib.sha256(blob).hexdigest())
        try:
            files[name].update(textcodec.describe(blob))
        except Problem as exc:
            # Preserve the original bytes for snapshotting even for unknown layouts.
            files[name].update(encoding="unknown", encoding_error=str(exc))
        data[name] = blob
    # Catch a new computation starting while the last file was read.
    live = [x for x in root.iterdir() if x.name.upper() in allowed]
    check(len(live) == len(files), "Temp 文件清单发生变化")
    for item in live:
        meta = files.get(item.name.upper())
        now = item.lstat()
        check(meta and now.st_mtime_ns == meta["mtime_ns"] and now.st_size == meta["bytes"],
              "Temp 有更新，请在计算结束后重试")
    return data, files


def _decode(blob):
    return textcodec.decode(blob)


def _has_text(blob):
    return bool(blob and _decode(blob)[0].strip())


def _row(line):
    """Parse one comma-separated PSASP card row supporting single- and double-quoted fields."""
    fields = []
    n = len(line)
    i = 0
    while True:
        while i < n and line[i] in " \t":
            i += 1
        if i >= n:
            fields.append("")
            break
        if line[i] in ("'", '"'):
            quote = line[i]
            i += 1
            buf = []
            closed = False
            while i < n:
                ch = line[i]
                if ch == quote:
                    if i + 1 < n and line[i + 1] == quote:
                        buf.append(quote)
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(ch)
                i += 1
            check(closed, "卡片分隔符或引号格式错误")
            while i < n and line[i] in " \t":
                i += 1
            fields.append("".join(buf).strip())
            if i >= n:
                break
            check(line[i] == ",", "卡片分隔符或引号格式错误")
            i += 1
        else:
            start = i
            while i < n and line[i] != ",":
                i += 1
            token = line[start:i].strip()
            check("'" not in token and '"' not in token, "卡片分隔符或引号格式错误")
            fields.append(token)
            if i >= n:
                break
            i += 1
    return fields


def _rows(data, filename):
    text = _decode(data.get(filename, b""))[0]
    check("\x00" not in text, f"{filename} 含非文本数据")
    return [_row(line) for line in text.splitlines() if line.strip()]


def _int(s):
    check(re.fullmatch(r"[+-]?\d{1,10}", str(s)) is not None, f"编号格式不支持 {s!r}")
    return int(s)


def _values(row, start, count, field):
    part = row[start:start + count]
    check(len(part) == count and all(_NUMBER.fullmatch(v) for v in part),
          f"{field} 第 {start+1} 至 {start+count} 列缺失或不是数值")
    return tuple(map(number, part))


def _input_hash(files):
    return fingerprint({k: v["sha256"] for k, v in files.items() if k in INPUTS})


def _header(data, *, allow_dc: bool = False):
    header = _rows(data, "LF.L0")
    check(len(header) >= 2 and len(header[0]) >= 3 and len(header[1]) >= 4,
          "LF.L0 未匹配两行式数量与参数卡")
    counts = [_int(x) for x in header[0][:3]]
    check(counts[0] > 0 and min(counts) >= 0, "LF.L0 设备数量错误")
    dc_count = 0
    if len(header[0]) > 3 and header[0][3]:
        dc_count = _int(header[0][3])
        check(dc_count >= 0, "LF.L0 直流设备数量错误")
        if not allow_dc:
            check(dc_count == 0, "LF.L0 包含直流设备，普通交流适配不支持")
    base, tol = number(header[1][0]), number(header[1][3])
    check(0 < base <= 1e6 and 0 < tol < 1, "LF.L0 基准容量或精度错误")
    name, no = None, None
    if len(header) > 2:
        tail = list(header[-1])
        while tail and not tail[-1]:
            tail.pop()
        if len(tail) == 2 and re.fullmatch(r"-?\d+", tail[0]):
            no, name = _int(tail[0]), tail[1].strip("'\" ")
    return dict(case_name=name, case_no=no, base_mva=base, tolerance_pu=tol,
                bus_count=counts[0], line_count=counts[1], transformer_count=counts[2],
                dc_count=dc_count)


def _key(row, col, field):
    check(len(row) >= col + 3, f"{field} 端点或回路编号缺失")
    i, j, circuit = map(_int, row[col:col+3])
    check(i != 0 and j != 0, f"{field} 端点为零")
    return i, j, circuit


def _topology_with_deleted(data, info):
    nodes, elements, deleted_slots = {}, {}, set()
    for n, r in enumerate(_rows(data, "LF.L1"), 1):
        check(len(r) >= 2 and bool(r[0]), f"LF.L1 第 {n} 行缺名称或基准电压")
        base = number(r[1])
        # PSASP 7.x keeps deleted bus slots as 'NULL*' with Vbase == 0.0 in some projects (e.g. TESTPRO).
        if base == 0.0 and r[0].upper().startswith("NULL"):
            deleted_slots.add(n)
            continue
        check(base > 0, f"LF.L1 第 {n} 行基准电压非法")
        nodes[n] = r[0], base
    check(len(nodes) == info["bus_count"] or len(nodes) + len(deleted_slots) == info["bus_count"],
          "LF.L1 母线数量与 LF.L0 不符")
    for k, count in ((2, "line_count"), (3, "transformer_count")):
        filename = f"LF.L{k}"
        rows = _rows(data, filename)
        check(len(rows) == info[count], f"{filename} 行数与 LF.L0 不符")
        by_key = {}
        for row in rows:
            flag = _int(row[0])
            check(flag in (0, 1), f"{filename} 开断标志不支持 {flag}")
            key = _key(row, 1, filename)
            check(key not in by_key, f"{filename} 端点及回路编号重复 {key}")
            if flag:
                for n in key[:2]:
                    if k == 3 and n < 0:
                        nodes.setdefault(n, (f"虚拟节点 {n}", None))
                    check(n in nodes, f"{filename} 引用了未知母线 {n}")
            by_key[key] = (flag, row)
        elements[k] = by_key
    return nodes, elements, deleted_slots


def _topology(data, info):
    nodes, elements, _ = _topology_with_deleted(data, info)
    return nodes, elements


def _iterations(log):
    trace = []
    for index, line in enumerate(log.splitlines(), 1):
        sequence, comma, _ = line.partition(",")
        if not comma or not sequence.strip().isdecimal():
            continue
        # A bus label may contain a quoted comma. Never silently treat the
        # previous row as final when the new mismatch is unreadable.
        try:
            fields = _row(line)
            check(len(fields) >= 3 and not any(fields[3:]) and fields[1]
                  and _NUMBER.fullmatch(fields[2]), "失配行需要序号、母线和有限数值")
            trace.append(dict(iteration=int(fields[0]), bus=fields[1],
                              mismatch_pu=abs(number(fields[2]))))
        except ValueError as exc:
            raise Problem(f"LFCAL.LIS 第 {index} 行无法核验失配记录") from exc
    return trace


_REPORT_HEADER = re.compile(r"[^\S\r\n]*T\s+BUS\.\s+MAX\(DVR,DVI\)[^\S\r\n]*", re.I)


def _has_report(data):
    return any(_REPORT_HEADER.fullmatch(line) for line in _decode(data)[0].splitlines())


def _report_iterations(log):
    """只识别牛顿法的修正量表，避免把表后的平衡节点功率误读为失配。"""
    rows = log.splitlines()
    heads = [n for n, row in enumerate(rows) if _REPORT_HEADER.fullmatch(row)]
    if not heads:
        return []
    check(len(heads) == 1, "LFREPORT.LIS 含多组迭代记录，需核对作业")
    trace = []
    for index in range(heads[0] + 1, len(rows)):
        line = rows[index].strip()
        if not line:
            continue
        if re.fullmatch(r"[-\s]+", line):
            if trace:
                return trace
            continue
        match = re.fullmatch(r"(\d{1,10})\s+(.+?)\s+(\S+)", line)
        check(match and _NUMBER.fullmatch(match[3]),
              f"LFREPORT.LIS 第 {index+1} 行无法核验失配记录")
        step = int(match[1])
        check(step == trace[-1]["iteration"] + 1 if trace else step in (0, 1),
              f"LFREPORT.LIS 第 {index+1} 行迭代编号不连续")
        trace.append(dict(iteration=step, bus=match[2], mismatch_pu=abs(number(match[3]))))
    raise Problem("LFREPORT.LIS 迭代表未结束，可能未写完")


def _solver_clock(rows):
    if len(rows) > 1 and len(rows[1]) >= 2:
        clock = "".join(rows[1][:2])
        if re.fullmatch(r"\d{14}", clock):
            try:
                return datetime.strptime(clock, "%Y%m%d%H%M%S")
            except ValueError as exc:
                raise Problem(f"LF.CAL 内部日期时间无效：{clock}") from exc
    return None


def _diagnose(data, files, max_age_h=168, *, age_as_warning=False, allow_dc: bool = False):
    problems, notes = [], []
    output = dict(files=files, issues=problems, warnings=notes, input_hash=_input_hash(files),
                  profile="lf-acdc-csv-candidate" if allow_dc else "lf-ac-csv-candidate",
                  trace=[], case={}, ready_to_run=False)
    for k in ("LF.L0", "LF.L1"):
        if not data.get(k):
            problems.append("缺少输入 " + k)
    if not allow_dc and any(_has_text(data.get(k)) for k in NON_AC & INPUTS):
        problems.append("发现直流或多端设备输入卡，仅支持纯交流适配")
    if not problems:
        try:
            case = output["case"] = _header(data, allow_dc=allow_dc)
            _topology(data, case)
            output["ready_to_run"] = True
        except (ValueError, IndexError) as exc:
            problems.append(f"输入结构 {exc}")
    if not allow_dc and any(_has_text(data.get(k)) for k in NON_AC & RESULTS):
        problems.append("发现直流或多端设备结果卡")
    required = ["LF.CAL", "LF.LP1"]
    case = output["case"]
    if case.get("line_count"):
        required.append("LF.LP2")
    if case.get("transformer_count"):
        required.append("LF.LP3")
    if allow_dc and case.get("dc_count"):
        if not (_has_text(data.get("LF.NP4")) or _has_text(data.get("LF.LP4"))):
            problems.append("缺失或空白直流结果 LF.NP4 / LF.LP4")
    for k in required:
        if not _has_text(data.get(k)):
            problems.append("缺失或空白结果 " + k)
    result_tags = [k for k in files if k in RESULTS and _has_text(data[k]) and
                   k != "LF.LP7" and (k != "LFREPORT.LIS" or _has_report(data[k]))]
    latest = max((m["mtime_ns"] for k, m in files.items() if k in INPUTS), default=0)
    now_ns = time.time_ns()
    expired = []
    for k in sorted(result_tags):
        t = files[k]["mtime_ns"]
        if t < latest:
            problems.append(f"旧结果 {k} 早于最近输入")
        if t > now_ns + 60 * 10**9:
            problems.append(f"{k} 时间戳超前，请检查系统时钟")
        if now_ns - t > max_age_h * 3600 * 10**9:
            expired.append(k)
    output.update(max_age_hours=max_age_h, stale=bool(expired))
    if expired:
        message = f"结果 {', '.join(expired)} 超过 {max_age_h:g} 小时，请重新计算或核实归档时效"
        (notes if age_as_warning else problems).append(message)
    if result_tags:
        times = [files[k]["mtime_ns"] for k in result_tags]
        if max(times) - min(times) > 300 * 10**9:
            problems.append("结果卡片写入时间跨度超过 5 分钟，疑似混用不同作业")
    if data.get("LF.CAL"):
        first = _rows(data, "LF.CAL")
        status = [s for s in first[0] if s] if first else []
        if status != ["1", "0"] or first[0][:2] != ["1", "0"]:
            problems.append("LF.CAL 首行不是已支持的成功标志 1,0")
        try:
            local = _solver_clock(first)
        except Problem as exc:
            problems.append(str(exc))
            local = None
        if local:
            output["solver_local_time"] = local.isoformat()
            if abs(local.timestamp() - files["LF.CAL"]["mtime_ns"] / 1e9) > 27 * 3600:
                problems.append("LF.CAL 内部日期与文件时间矛盾")
    for k in ("LF.CAL", "LFCAL.LIS", "LFREPORT.LIS"):
        if not data.get(k):
            continue
        log = _decode(data[k])[0]
        if _LICENSE_FAILURE.search(log):
            problems.append(f"{k} 声明许可异常，请核对本机授权")
        if _ISLAND_HINT.search(log) or any(_ISLANDED.fullmatch(line.strip()) for line in log.splitlines()):
            problems.append(f"{k} 声明解列，需核对作业")
        if _FAIL.search(log) or any(_NOT_CONVERGED.fullmatch(line.strip()) for line in log.splitlines()):
            problems.append(f"{k} 声明计算失败或未收敛")
        if k in ("LFCAL.LIS", "LFREPORT.LIS"):
            try:
                trace = _iterations(log) if k == "LFCAL.LIS" else _report_iterations(log)
            except Problem as exc:
                problems.append(str(exc))
                continue
            if trace:
                if output["trace"] and output["trace"][-1] != trace[-1]:
                    problems.append("LFCAL.LIS 和 LFREPORT.LIS 末次迭代不一致")
                if not output["trace"]:
                    output["trace"] = trace
                    output["trace_source"] = k
                    output["recurring_buses"] = dict(Counter(r["bus"] for r in trace).most_common(5))
                if case and trace[-1]["mismatch_pu"] > case["tolerance_pu"]:
                    problems.append(f"{k} 末次失配大于 LF.L0 容差")
    if not output["trace"]:
        notes.append("无可识别的迭代序列，不能核对末次失配")
    if not case.get("case_name"):
        notes.append("LF.L0 没有可识别的作业名，需在界面核对作业")
    output["ok"] = not problems
    return output


def inspect_temp(folder: Path, max_age_hours=168, *, allow_dc: bool = False) -> dict:
    """Only age since archival is advisory. Mixed or future-dated cards still fail."""
    age = number(max_age_hours)
    check(0 < age <= 876000, "归档时效范围无效")
    try:
        data, files = _snapshot(folder)
        report = _diagnose(data, files, age, age_as_warning=True, allow_dc=allow_dc)
        if report["ready_to_run"]:
            # Inspect each result family independently. A broken voltage
            # card must not hide a complete set of zero branch flows.
            nodes, elements, deleted_slots = _topology_with_deleted(data, report["case"])
            indexed = {str(n): dict(pg=None, qg=None, pd=None, qd=None) for n in nodes}
            for reader, args in ((_voltage_rows, (nodes, allow_dc, deleted_slots)), (_branch_rows, (elements,)),
                                 (_source_rows, (indexed, 1))):
                try:
                    reader(data, *args)
                except (ValueError, IndexError) as exc:
                    report["issues"].append(f"结果结构 {exc}")
            if allow_dc and report["case"].get("dc_count"):
                try:
                    _dc_rows(data, report["case"]["base_mva"], report["case"]["dc_count"], nodes)
                except (ValueError, IndexError) as exc:
                    report["issues"].append(f"直流结果结构 {exc}")
        report["ok"] = not report["issues"]
        return report
    except (ValueError, OSError, IndexError) as exc:
        return dict(ok=False, ready_to_run=False, issues=[str(exc)], warnings=[], files={})


def _parse_rows(data, case, *, power_tokens=None, allow_dc: bool = False):
    nodes, elements, deleted_slots = _topology_with_deleted(data, case)
    voltages = _voltage_rows(data, nodes, allow_dc, deleted_slots)
    lines = _branch_rows(data, elements, power_tokens=power_tokens)
    return nodes, voltages, lines


def _voltage_rows(data, nodes, allow_dc: bool = False, deleted_slots=None):
    skipped = deleted_slots or set()
    voltages = {}
    for index, row in enumerate(_rows(data, "LF.LP1")):
        # 部分原生版本把创建时间写作首条 0 号说明记录，正常母线仍从 1 开始。
        if index == 0 and row[0] == "0" and len(row) >= 2 and not any(row[2:]):
            if allow_dc and not row[1].strip():
                continue
            stamp = re.fullmatch(r"LF Result File Created on (\d{8}) at (\d\d:\d\d:\d\d)", row[1])
            if stamp:
                try:
                    created = datetime.strptime(" ".join(stamp.groups()), "%Y%m%d %H:%M:%S")
                    clock = _solver_clock(_rows(data, "LF.CAL"))
                except ValueError as exc:
                    raise Problem("LF.LP1 或 LF.CAL 的作业时间无效") from exc
                check(clock and abs((clock - created).total_seconds()) <= 300,
                      "LF.LP1 和 LF.CAL 的作业时间不一致")
                continue
        n = _int(row[0])
        if n in skipped:
            continue
        check(n in nodes, f"LF.LP1 引用了未知母线 {n}")
        check(n not in voltages, f"LF.LP1 母线重复 {n}")
        voltages[n] = _values(row, 1, 2, "LF.LP1")
        check(voltages[n][0] > 0, "LF.LP1 电压为零或为负，请核对作业、停运状态和结果时间")
    check(nodes.keys() == voltages.keys(), "LF.LP1 与输入的母线集合不一致")
    return voltages


def _dc_rows(data, pscale: float, expected_count: int, nodes: dict) -> list[dict]:
    """Decode PSASP 7.x LF.NP4 58-field HVDC result records (verified against AppInOutFile.xml & TESTPRO)."""
    if expected_count <= 0:
        return []
    check(_has_text(data.get("LF.NP4")), "直流工况缺少 LF.NP4 结果卡")
    tokens: list[str] = []
    for row in _rows(data, "LF.NP4"):
        cleaned = list(row)
        # Strip only the single trailing empty token produced by PSASP's line-ending comma.
        if cleaned and cleaned[-1] == "":
            cleaned.pop()
        tokens.extend(cleaned)
    field_count = 58
    check(len(tokens) == expected_count * field_count,
          f"LF.NP4 字段总数 {len(tokens)} 与预期直流回线数 {expected_count}（每回 {field_count} 字段）不符")
    dc_list = []
    seen_topo: set[tuple[int, int, int]] = set()
    seen_ids: set[str] = set()
    for rec_idx in range(expected_count):
        rec = tokens[rec_idx * field_count:(rec_idx + 1) * field_count]
        i_bus, j_bus, circuit = _int(rec[0]), _int(rec[1]), _int(rec[2])
        check(i_bus in nodes and j_bus in nodes, f"LF.NP4 第 {rec_idx + 1} 回引用未知交流母线 ({i_bus}, {j_bus})")
        topo_key = (i_bus, j_bus, circuit)
        check(topo_key not in seen_topo, f"LF.NP4 直流回路端点及编号重复 {topo_key}")
        seen_topo.add(topo_key)
        dc_name = rec[4].strip("'\" ") or f"DC{i_bus}_{j_bus}_{circuit}"
        dc_id = dc_name
        if dc_id in seen_ids:
            dc_id = f"{dc_name}#{circuit}"
            if dc_id in seen_ids:
                dc_id = f"{dc_name}#{i_bus}_{j_bus}_{circuit}"
        seen_ids.add(dc_id)
        op_mode = _int(rec[5])
        id1_pu, id2_pu, vac_i, vac_j = (number(rec[k]) for k in (6, 7, 8, 9))
        pd1_i, qd1_i, vd1_i_pu, tk1_i, alpha1_deg = (number(rec[k]) for k in (10, 11, 12, 13, 14))
        pd1_j, qd1_j, vd1_j_pu, tk1_j = (number(rec[k]) for k in (16, 17, 18, 19))
        pd2_i, qd2_i, vd2_i_pu, tk2_i, alpha2_deg = (number(rec[k]) for k in (21, 22, 23, 24, 25))
        pd2_j, qd2_j, vd2_j_pu, tk2_j = (number(rec[k]) for k in (27, 28, 29, 30))
        vbi_kv, vbj_kv, vdb_kv, idb_ka = (number(rec[k]) for k in (32, 33, 34, 35))
        p1_i_mw, q1_i_mvar = pd1_i * pscale, qd1_i * pscale
        p1_j_mw, q1_j_mvar = pd1_j * pscale, qd1_j * pscale
        p2_i_mw, q2_i_mvar = pd2_i * pscale, qd2_i * pscale
        p2_j_mw, q2_j_mvar = pd2_j * pscale, qd2_j * pscale
        p_i_mw = p1_i_mw + p2_i_mw
        p_j_mw = p1_j_mw + p2_j_mw
        loss_mw = -(p_i_mw + p_j_mw)
        check(loss_mw >= -0.05, f"直流线路 {dc_name} 有功损耗为负 ({loss_mw:.4f} MW)")
        dc_list.append(dict(
            id=dc_id,
            name=dc_name,
            i=str(i_bus),
            j=str(j_bus),
            circuit=circuit,
            op_mode=op_mode,
            vbase_ac_i_kv=vbi_kv,
            vbase_ac_j_kv=vbj_kv,
            vbase_dc_kv=vdb_kv,
            ibase_dc_ka=idb_ka,
            vac_i_pu=vac_i,
            vac_j_pu=vac_j,
            id1_ka=round(id1_pu * idb_ka, 6),
            id2_ka=round(id2_pu * idb_ka, 6),
            vd1_i_kv=round(vd1_i_pu * vdb_kv, 4),
            vd1_j_kv=round(vd1_j_pu * vdb_kv, 4),
            vd2_i_kv=round(vd2_i_pu * vdb_kv, 4),
            vd2_j_kv=round(vd2_j_pu * vdb_kv, 4),
            alpha1_deg=alpha1_deg,
            alpha2_deg=alpha2_deg,
            tap1_i=tk1_i,
            tap1_j=tk1_j,
            tap2_i=tk2_i,
            tap2_j=tk2_j,
            p1_i_mw=round(p1_i_mw, 4),
            q1_i_mvar=round(q1_i_mvar, 4),
            p1_j_mw=round(p1_j_mw, 4),
            q1_j_mvar=round(q1_j_mvar, 4),
            p2_i_mw=round(p2_i_mw, 4),
            q2_i_mvar=round(q2_i_mvar, 4),
            p2_j_mw=round(p2_j_mw, 4),
            q2_j_mvar=round(q2_j_mvar, 4),
            p_i_mw=round(p_i_mw, 4),
            q_i_mvar=round(q1_i_mvar + q2_i_mvar, 4),
            p_j_mw=round(p_j_mw, 4),
            q_j_mvar=round(q1_j_mvar + q2_j_mvar, 4),
            loss_mw=round(max(0.0, loss_mw), 4),
        ))
    return dc_list


def _branch_rows(data, elements, *, power_tokens=None):
    lines = []
    for k, by_key in elements.items():
        filename = f"LF.LP{k}"
        active = {key for key, (flag, _) in by_key.items() if flag}
        seen = set()
        for row in _rows(data, filename):
            key = _key(row, 0, filename)
            check(key in by_key, f"{filename} 未匹配输入端点与回路号 {key}")
            check(key not in seen, f"{filename} 重复支路 {key}")
            seen.add(key)
            flow = _values(row, 3, 4, filename)
            if key not in active:
                check(not any(flow), f"{filename} 已停运支路存在非零潮流 {key}")
                continue
            if power_tokens is not None:
                # Keep trailing zeroes and exponents only for calibrated loss checks.
                power_tokens.append((row[3], row[5]))
            lines.append((k, key, flow, by_key[key][1]))
        check(active.issubset(seen), f"{filename} 缺少在运支路结果")
    check(bool(lines), "无在运支路")
    check(any(i != j for _, (i, j, _), _, _ in lines), "无在运跨母线支路，无法核对跨节点潮流")
    check(any(any(flow) for _, (i, j, _), flow, _ in lines if i != j),
          "跨节点支路功率全部为零，请核对空载工况与作业")
    return lines


def _check_profile(p):
    check(isinstance(p, dict), "需要提供适配配置 JSON")
    allowed = {"voltage", "angle", "power", "j_end", "base_mva", "title", "expected_case",
               "expected_input_hash", "max_age_hours", "vmin", "vmax", "require_trace", "allow_dc"}
    check(all(isinstance(key, str) for key in p), "配置键需为字符串")
    check(not set(p) - allowed, f"未知适配字段 {sorted(set(p) - allowed)}")
    for k, options in (("voltage", ("pu", "kV")), ("angle", ("deg", "rad")),
                       ("power", ("pu", "MW")), ("j_end", ("injection", "through"))):
        check(p.get(k) in options, f"请明确指定 {k}，取值 {options}")
    check(0 < number(p.get("base_mva", 0)) <= 1e6, "请提供有效的 base_mva")
    check(0 < number(p.get("vmin", 0.9)) < number(p.get("vmax", 1.1)) < 3, "电压限值错误")
    check(0 < number(p.get("max_age_hours", 168)) <= 876000, "归档时效范围无效")
    check(isinstance(p.get("require_trace", False), bool), "require_trace 必须为布尔值")
    check(isinstance(p.get("allow_dc", False), bool), "allow_dc 必须为布尔值")
    for k in ("expected_case", "title"):
        if k in p:
            check(isinstance(p[k], str) and p[k].strip() and p[k].isprintable(),
                  f"{k} 应为非空文本")


def _identity(case, files, p):
    check(math.isclose(number(p["base_mva"]), case["base_mva"], abs_tol=1e-8),
          "LF.L0 与适配配置的基准容量不一致")
    if "expected_case" in p:
        check(case["case_name"] == p["expected_case"], "LF.L0 作业名与指定作业不匹配")
    if "expected_input_hash" in p:
        check(_input_hash(files) == p["expected_input_hash"], "输入指纹与指定作业不匹配")


def _load_pct(k, raw, row, indexed):
    """Use both winding MVA or both bus voltages for branch loading."""
    idx = 13 if k == 2 else 17
    if len(raw) <= idx or not raw[idx]:
        return None
    try:
        rating = number(raw[idx])
    except (Problem, ValueError):
        return None
    if rating <= 0:
        return None
    si = math.hypot(row["pi"], row["qi"])
    sj = math.hypot(row["pj"], row["qj"])
    if k == 2:
        vi, vj = indexed[row["i"]]["kv"], indexed[row["j"]]["kv"]
        if not vi or not vj:
            return None
        si /= math.sqrt(3) * vi
        sj /= math.sqrt(3) * vj
    return number(100 * max(si, sj) / rating)


def _source_rows(data, indexed, pscale):
    for file, cols, bus_fields in (("LF.LP5", 1, ("pg", "qg")), ("LF.LP6", 2, ("pd", "qd"))):
        seen = set()
        for raw in _rows(data, file):
            n = str(_int(raw[0]))
            check(n in indexed and int(n) > 0, f"{file} 未知实体母线 {n}")
            check(len(raw) >= cols + 2, f"{file} 记录过短")
            key = (n, _int(raw[1]) if cols == 2 else None)
            check(key not in seen, f"{file} 记录重复或不支持同母线多机 {key}")
            seen.add(key)
            for fld, value in zip(bus_fields, _values(raw, cols, 2, file), strict=True):
                indexed[n][fld] = number((indexed[n][fld] or 0.0) + value * pscale)


def _card_loss(tokens, j_sign, pscale, key):
    """Sum the printed values before float conversion can erase a difference."""
    message = f"{key} 有功损耗为负，请核对两端符号、单位、作业"
    try:
        pi, pj = (Decimal(s.upper().replace("D", "E")) for s in tokens)
    except InvalidOperation as exc:
        raise Problem(f"{key} 无法读取端点有功") from exc
    if j_sign == -1:
        pj = pj.copy_negate()
    if pi == pj.copy_negate():
        return 0.0, None
    exponents = (pi.as_tuple().exponent, pj.as_tuple().exponent)
    check(all(-323 <= e <= 308 for e in exponents), f"{key} 端点有功精度超出范围")
    with localcontext() as ctx:
        ctx.prec = max(ctx.prec, max(pi.adjusted(), pj.adjusted(), 0) - min(exponents) + 2)
        loss = pi + pj
        scale = Decimal(str(pscale))
        mw = number(loss * scale)
        check(mw != 0, f"{key} 有功损耗精度超出范围")
        if loss > 0:
            return mw, None
        # Never grant a full unit of rounding tolerance for integer cards.
        check(all(e < 0 for e in exponents), message)
        limit = sum(Decimal(1).scaleb(e) for e in exponents) / 2
        check(loss >= -limit, message)
        return mw, number(limit * scale)


def read_result(folder: Path, profile: dict) -> dict:
    """Parse a consistent snapshot. Never assume missing records are zero."""
    _check_profile(profile)
    return _read_result(*_snapshot(folder), profile)


def _read_result(data, files, profile):
    allow_dc = bool(profile.get("allow_dc", False))
    state = _diagnose(data, files, number(profile.get("max_age_hours", 168)), allow_dc=allow_dc)
    check(state["ok"], " | ".join(state["issues"]))
    case = state["case"]
    _identity(case, files, profile)
    power_tokens = []
    pscale = case["base_mva"] if profile["power"] == "pu" else 1.0
    j_sign = 1 if profile["j_end"] == "injection" else -1
    nodes, voltages, lines = _parse_rows(data, case, power_tokens=power_tokens, allow_dc=allow_dc)
    dc_lines = _dc_rows(data, pscale, case.get("dc_count", 0), nodes) if allow_dc else []
    notes, trace = state["warnings"], state["trace"]
    check(trace or not profile.get("require_trace"), "要求迭代记录，但无法核验 LFCAL.LIS 或 LFREPORT.LIS")
    if "expected_case" not in profile and "expected_input_hash" not in profile:
        notes.append("未指定预期作业或输入指纹，未独立验证作业身份")
    lower = number(profile.get("vmin", .9))
    upper = number(profile.get("vmax", 1.1))
    buses = []
    for n, (name, kv) in nodes.items():
        u, phase = voltages[n]
        if profile["voltage"] == "kV":
            check(kv is not None, "虚拟节点没有基准电压，不能把 kV 换算为标幺值")
            u /= kv
        if profile["angle"] == "rad":
            phase = math.degrees(phase)
        check(0.02 <= u <= 3 and abs(phase) <= 360, f"母线 {n} 电压或相角超出预期范围，请核对单位")
        if n > 0 and not lower <= u <= upper:
            notes.append(f"母线 {n} 电压越限")
        buses.append(dict(id=str(n), name=name, base_kv=kv, vm=u, deg=phase, virtual=n < 0,
                          kv=None if kv is None else number(u * kv), type="N/A", vmin=lower,
                          vmax=upper, pg=None, qg=None, pd=None, qd=None))
    indexed = {b["id"]: b for b in buses}
    _source_rows(data, indexed, pscale)
    edges, shunts = [], []
    for (k, (i, j, cid), flow, raw), tokens in zip(lines, power_tokens, strict=True):
        pi, qi, pj, qj = [number(v * pscale) for v in flow]
        pj, qj = j_sign * pj, j_sign * qj
        key = f"{'L' if k == 2 else 'T'}{i}_{j}_{cid}"
        loss, limit = _card_loss(tokens, j_sign, pscale, key)
        if limit is not None:
            notes.append(f"{key} 有功损耗 {loss:g} MW 为负，在两端卡片舍入容差 {limit:g} MW 内")
        kind = "line" if k == 2 else ("3W" if min(i, j) < 0 else "2W")
        row = dict(id=key, i=str(i), j=str(j), kind=kind, pi=pi, qi=qi, pj=pj, qj=qj,
                   loss=loss, circuit=cid)
        if i == j:
            check(k == 2, "变压器端点相同，无法判明接线")
            shunts.append(row)
            continue
        row["load_pct"] = _load_pct(k, raw, row, indexed)
        if (row["load_pct"] or 0) > 100.00001:
            notes.append(f"支路 {key} 过载")
        edges.append(row)
    check(any(any(e[f] for f in ("pi", "qi", "pj", "qj")) for e in edges),
          "跨母线功率全部为零，请核对作业与空载状态")
    if shunts:
        notes.append(f"{len(shunts)} 条同母线并联支路另列在 shunts，不参与跨节点统计")
    real = [b["vm"] for b in buses if not b["virtual"]]
    dc_loss = math.fsum(dc["loss_mw"] for dc in dc_lines) if dc_lines else None
    summary = dict(loss_mw=math.fsum(e["loss"] for e in edges),
                   shunt_mw=math.fsum(e["loss"] for e in shunts) if shunts else None,
                   min_vm=min(real), max_vm=max(real), residual_mw=None,
                   iterations=trace[-1]["iteration"] if trace else None,
                   max_mismatch_pu=trace[-1]["mismatch_pu"] if trace else None)
    if dc_loss is not None:
        summary["dc_loss_mw"] = round(dc_loss, 4)
    out = dict(source="psasp-import", converged=True, base_mva=case["base_mva"],
               title=profile.get("title") or case["case_name"] or ("PSASP 交直流潮流" if dc_lines else "PSASP 交流潮流"),
               input_hash=state["input_hash"], buses=buses, branches=edges, shunts=shunts,
               summary=summary, warnings=notes, trace=trace, q_limits=[],
               evidence=dict(profile=profile, case=case, files=files,
                             solver_local_time=state.get("solver_local_time")))
    if dc_lines:
        out["dc_lines"] = dc_lines
    return out


def _source(folder, *, allow_dc: bool = False):
    data, files = _snapshot(folder, only_inputs=True)
    if not allow_dc:
        check(not any(_has_text(data.get(k)) for k in NON_AC), "暂不支持直流卡")
    case = _header(data, allow_dc=allow_dc)
    _topology(data, case)
    return data, files, case


def _write_cards(folder, dest, name, data):
    check(Path(folder).resolve() != Path(dest).resolve(), "禁止原位操作")
    dest = Path(dest)
    dest.mkdir(exist_ok=True, parents=True)
    work = dest / name
    check(not work.exists() and not work.is_symlink(), f"输出已存在 {name}")
    work.mkdir()
    for key, blob in data.items():
        check(key in INPUTS, "遇到非法输入名称")
        with (work / key).open("xb") as handle:
            handle.write(blob)
    return work


def _executable():
    check(os.name == "nt", "PSASP 原生计算仅支持 Windows，请使用 Windows 或导入已生成的原生结果")
    raw = os.getenv("PSASP_LF_EXE", "")
    check(not raw.startswith(("\\", "//")), "拒绝网络路径")
    from .discovery import _local
    exe = _local(raw)
    check(exe and exe.name.lower() in {name.lower() for name in ENGINES},
          "请在可信主机设置 PSASP_LF_EXE 指向已授权安装目录的 WMLFRTMsg.exe 或 Wmlfmsg.exe")
    check(not str(exe).startswith("\\\\"), "仅允许本机安装路径")
    pinned = os.getenv("PSASP_LF_SHA256")
    if pinned:
        check(digest(exe) == pinned.lower(), "PSASP 计算引擎摘要与本机配置不符")
    return exe


def _command(exe: Path) -> list[str]:
    """WMLFRTMsg.exe 支持 -nw（不弹窗），默认启用；设 PSASP_LF_NO_WINDOW=0 可恢复无参启动。"""
    args = [str(exe)]
    if exe.name.lower() == "wmlfrtmsg.exe" and os.getenv("PSASP_LF_NO_WINDOW", "1") != "0":
        args.append("-nw")
    return args


def run_native(folder: Path, dest: Path, profile: dict, timeout: int = 120) -> dict:
    _check_profile(profile)
    return _execute(folder, dest, profile, timeout, None)


def read_raw(folder, *, allow_dc: bool = False):
    """Read unscaled AC (or AC/DC when allow_dc=True) results only. Do not assume units, angle or the J-end convention."""
    return _read_raw(*_snapshot(folder), allow_dc=allow_dc)


def _read_raw(data, files, *, allow_dc: bool = False):
    state = _diagnose(data, files, allow_dc=allow_dc)
    check(state["ok"], " | ".join(state["issues"]))
    check(state["trace"], "没有可识别的 LFCAL.LIS 或 LFREPORT.LIS 迭代记录")
    nodes, voltages, lines = _parse_rows(data, state["case"], allow_dc=allow_dc)
    buses = [dict(id=i, name=nodes[i][0], voltage_raw=v, angle_raw=a)
             for i, (v, a) in voltages.items()]
    branches = [dict(card=f"LF.LP{k}", i=i, j=j, circuit=n,
                     pi_raw=v[0], qi_raw=v[1], pj_raw=v[2], qj_raw=v[3])
                for k, (i, j, n), v, _ in lines]
    return dict(source="psasp-unscaled", input_hash=_input_hash(files), units_verified=False,
                buses=buses, branches=branches, trace=state["trace"],
                evidence=dict(case=state["case"], files=files))


def run_unscaled(folder, dest, expected_hash, timeout=120):
    """First use without a calibrated profile. This never creates a normalized result."""
    check(isinstance(expected_hash, str) and len(expected_hash) == 64, "缺少原始输入指纹")
    return _execute(folder, dest, None, timeout, expected_hash)


def _run_signal(name, text):
    if _NOT_CONVERGED.fullmatch(text):
        return NotConverged
    if _ISLANDED.fullmatch(text):
        return Islanded
    check(not (_FAIL.search(text) or _ISLAND_HINT.search(text)), f"{name} 含未核实的求解异常")
    check(not (_FATAL.search(text) or _LICENSE_FAILURE.search(text)) or _LICENSE_OK.fullmatch(text),
          f"{name} 含运行异常或未核实的许可信息，请检查现场")
    return None


def _check_run_reports(data, files, out, err):
    """Only a fresh, unambiguous native report permits a batch to continue."""
    signals = {}
    success = False
    for name in ("LFCAL.LIS", "LFREPORT.LIS", "LF.CAL"):
        for line in _decode(data.get(name, b""))[0].splitlines():
            text = line.strip()
            success = success or bool(_SUCCESS.fullmatch(text))
            signal = _run_signal(name, text)
            if signal:
                signals[signal] = f"{name} {text}"
    # Console messages may invalidate a report, but cannot establish a
    # recoverable outcome. Read the original descriptors, never reopen paths.
    for stream in (out, err):
        stream.seek(0)
        blob = stream.read(MAX_FILE + 1)
        check(len(blob) <= MAX_FILE, "原生程序日志超过读取上限")
        text = _decode(blob)[0]
        for line in text.splitlines():
            success = success or bool(_SUCCESS.fullmatch(line.strip()))
            signal = _run_signal("原生程序日志", line.strip())
            check(not signal or signal in signals, "原生程序日志与结果报告不一致")
        if signals and stream is err:
            check(not text.strip(), "原生程序同时写入错误日志，无法判明失败原因")
    if not signals:
        return
    check(not success and len(signals) == 1, "原生报告状态冲突，暂停批量计算")
    if _has_text(data.get("LF.CAL")):
        rows = _rows(data, "LF.CAL")
        check(rows[0][:2] == ["0", "0"] and not any(rows[0][2:]),
              "LF.CAL 与求解失败原因冲突或状态未知")
        local = _solver_clock(rows)
        if local:
            check(abs(local.timestamp() - files["LF.CAL"]["mtime_ns"] / 1e9) <= 27 * 3600,
                  "LF.CAL 内部日期与文件时间矛盾")
    latest = max(v["mtime_ns"] for k, v in files.items() if k in INPUTS)
    now = time.time_ns()
    check(all(latest <= v["mtime_ns"] <= now + 60 * 10**9
              for k, v in files.items() if k in RESULTS and v["bytes"]),
          "求解失败报告时间与输入或系统时钟不符")
    kind, detail = next(iter(signals.items()))
    raise kind(detail)


def _execute(folder, dest, profile, timeout, expected_hash):
    """Launch the configured solver without a shell or pre-existing results."""
    check(type(timeout) is int and 1 <= timeout <= 1800, "timeout 必须在 1 至 1800 秒之间")
    allow_dc = bool(profile.get("allow_dc", False)) if profile is not None else False
    exe = _executable()
    cards, files, case = _source(folder, allow_dc=allow_dc)
    if profile is None:
        check(_input_hash(files) == expected_hash, "输入指纹已变化")
    else:
        _identity(case, files, profile)
    check(not exe.is_relative_to(Path(folder).resolve()), "计算引擎不能来自待处理的输入目录")
    details = Path(dest) / "native-run.json"
    check(not details.exists() and not details.is_symlink(), "native-run.json 已存在")
    work = _write_cards(folder, dest, "native-temp", cards)
    log = dict(engine=exe.name, engine_sha256=digest(exe), timeout_seconds=timeout,
               input_hash=_input_hash(files), started_utc=datetime.now(timezone.utc).isoformat(),
               ok=False)
    if os.name == "nt":
        from .desktop import _version
        log["engine_file_version"] = _version(exe)
    try:
        started_ns = time.time_ns()
        with (work / "stdout.log").open("x+b") as out, (work / "stderr.log").open("x+b") as err:
            with child_environment(dest, report=log.setdefault("cleanup", {})) as env:
                proc = subprocess.run(_command(exe), cwd=work, stdin=subprocess.DEVNULL,
                                      stdout=out, stderr=err, timeout=timeout, check=False,
                                      shell=False, env=env)
            log["exit_code"] = proc.returncode
            log["exit_hex"] = f"0x{proc.returncode & 0xFFFFFFFF:08X}"
            check(proc.returncode == 0, f"原生程序返回 {proc.returncode}，请核查工作目录日志")
            data, current = _snapshot(work)
            check(log["input_hash"] == _input_hash(current) == _input_hash(_source(folder, allow_dc=allow_dc)[1]),
                  "运行中输入发生变化，结果不予采信")
            check(all(v["mtime_ns"] >= started_ns - 2_000_000_000
                      for k, v in current.items() if k in RESULTS and v["bytes"]),
                  "检测到早于本次计算的缓存结果")
            _check_run_reports(data, current, out, err)
        result = _read_raw(data, current) if profile is None else _read_result(data, current, profile)
        log["ok"] = True
        result["source"] = "psasp-native" if profile is not None else "psasp-native-unscaled"
        result["evidence"]["engine_sha256"] = log["engine_sha256"]
        result["evidence"]["engine_file_version"] = log.get("engine_file_version")
        return result
    except subprocess.TimeoutExpired as exc:
        log["error"] = "timeout"
        raise Problem(f"本次原生进程超过 {timeout} 秒，保留隔离现场，未采信结果") from exc
    except Exception as exc:
        log["error_type"] = type(exc).__name__
        log["error"] = str(exc)
        raise
    finally:
        log["ended_utc"] = datetime.now(timezone.utc).isoformat()
        save(details, log)


def _change_with_original(blob, name, target, field, before, after):
    """Modify numeric prefix fields only, leaving all unrelated bytes intact."""
    idx = FIELD_INDEX[name][field]
    check(type(target) is int and target > 0, "row 需从 1 开始")
    text, codec = _decode(blob)
    check(not any(c in text for c in ("\x0c", "\x85", "\u2028", "\u2029")),
          "卡片行分隔符不支持安全修改")
    lines = text.splitlines(keepends=True)
    rows = [i for i, raw in enumerate(lines) if raw.strip()]
    check(target <= len(rows), f"{name} 找不到记录 {target}")
    offset = rows[target - 1]
    raw = lines[offset]
    parts = raw.split(",")
    check(len(parts) > idx and not any(q in ",".join(parts[:idx + 1]) for q in ("'", '"')),
          "不是可修改的数值前缀，不得按位置修改")
    if field == "in_service":
        check(name == "LF.L2" and str(before) in {"0", "1"} and str(after) in {"0", "1"}
              and str(after) != str(before), "仅支持线路状态 1↔0")
        check(len(parts) > 3 and _int(parts[1].strip()) !=
              _int(parts[2].strip()), "不允许把并联补偿作为线路开断")
    else:
        check(parts[0].strip() == "1", "仅调整已投入元件的值")
    chunk = parts[idx]
    prior = chunk.strip()
    check(prior.isascii() and len(prior) <= 48 and _NUMBER.fullmatch(prior) is not None, "待调整列不是数值")
    for token in (before, after):
        check(type(token) in (float, int, str) and str(token).isascii() and len(str(token)) <= 48
              and _NUMBER.fullmatch(str(token)), "期望值与目标值须为有限数值")
        check(abs(number(token)) <= 1e7, "调整值超出范围")
    try:
        check(Decimal(prior.upper().replace("D", "E")) ==
              Decimal(str(before).upper().replace("D", "E")), "原值和 expected 不一致")
    except InvalidOperation as exc:
        raise Problem("原值的数值格式无法校验") from exc
    new_value = number(after)
    if field in {"tap", "v04", "v05"}:
        check(0 < new_value <= 5, "分接比或电压必须是合理标幺值")
    if field == "r":
        check(new_value >= 0, "有功电阻不能为负")
    replacement = str(after)
    start = (sum(len(lines[i]) for i in range(offset))
             + sum(len(p) + 1 for p in parts[:idx]) + chunk.index(prior))
    parts[idx] = replacement
    if field in {"r", "x"}:
        check(any(number(token) != 0 for token in parts[4:6]), "不接受零阻抗支路")
    return textcodec.replace_number(blob, text, codec, start, prior, replacement), prior


def stage_patch(folder: Path, dest: Path, patches: list[dict], *, allow_dc: bool = False) -> dict:
    """Prepare a fresh, reversible, inputs-only case. No in-place writes."""
    check(isinstance(patches, list) and 1 <= len(patches) <= 2000, "修改清单需有 1 至 2000 条")
    cards, files, case = _source(folder, allow_dc=allow_dc)
    seen, log, undo = set(), [], []
    layouts = set()
    for p in patches:
        check(isinstance(p, dict) and set(p) == {"file", "row", "field", "expected", "value"},
              "每项需包含 file、row、field、expected、value")
        name, field, row = str(p["file"]).upper(), str(p["field"]).lower(), p["row"]
        check(name in cards and field in FIELD_INDEX.get(name, {}), "文件或字段不在修改白名单")
        check(type(row) is int, "row 须为正整数")
        if name == "LF.L5":
            layouts.add(field[-1])
            check(len(layouts) == 1, "LF.L5 不能混用两种布局")
        k = name, row, field
        check(k not in seen, "修改清单存在重复字段")
        seen.add(k)
        cards[name], prior = _change_with_original(
            cards[name], name, row, field, p["expected"], p["value"])
        undo.append(dict(file=name, row=row, field=field, expected=p["value"], value=prior))
        log.append(dict(file=name, row=row, field=field, expected=p["expected"], value=p["value"]))
    _topology(cards, case)
    audit = Path(dest) / "patch.json"
    check(not audit.exists() and not audit.is_symlink(), "patch.json 已存在")
    work = _write_cards(folder, dest, "inputs", cards)
    _, current, _ = _source(work, allow_dc=allow_dc)
    check(all(current[k]["sha256"] == hashlib.sha256(v).hexdigest() for k, v in cards.items()),
          "输入卡写后回读失败")
    undo.reverse()
    receipt = dict(ok=True, inputs="inputs", before_hash=_input_hash(files),
                   after_hash=_input_hash(current), patches=log, reverse=undo, case=case,
                   text_formats={n: textcodec.describe(cards[n]) for n in sorted({p["file"] for p in log})})
    save(audit, receipt)
    return receipt
