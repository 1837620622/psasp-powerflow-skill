"""Inspect existing PSASP ST/SST records. Nothing here runs a program or solves a model."""
from __future__ import annotations

import csv
import hashlib
import math
import re
import stat
import time
from datetime import datetime
from pathlib import Path

from . import textcodec
from .common import Problem, cell, check, fingerprint, number
from .native import INPUTS, MAX_FILE, MAX_TOTAL, _NUMBER, _decode, _int, _row

_PAIRS = {"st": ("ST.CAL", "STANA.DAT"), "sst": ("SST.CAL", "SST.EG1")}
_CAL_WIDTHS = {"st": (1, 2, 2, 7, 3), "sst": (1, 2, 9, 2)}
_INPUTS = INPUTS | {f"ST.S{i}" for i in (0, 1, 2, 3, 5, 6, 7, 11)} | {
    "ST.NS4", "STCRIT.DAT", "LF.CAL", "LF.LP1",
}
_ST_FIELDS = ("time_raw", "group", "gen_amax_raw", "gen_amin_raw", "angle_raw",
              "bus_vmin_raw", "vmin_raw", "gen_wmin_raw", "wmin_raw")


def _inventory(folder, names):
    found = {}
    st = folder.lstat()
    check(stat.S_ISDIR(st.st_mode) and not getattr(st, "st_file_attributes", 0) & 1024,
          "请指定实体作业目录")
    for path in folder.iterdir():
        name = path.name.upper()
        if name not in names:
            continue
        st = path.lstat()
        check(name not in found and stat.S_ISREG(st.st_mode)
              and not getattr(st, "st_file_attributes", 0) & 1024,
              f"{name} 重名、链接或特殊文件")
        found[name] = (path, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    return found


def _snapshot(folder, kind):
    if kind == "auto":
        names = _inventory(folder, {name for pair in _PAIRS.values() for name in pair})
        kinds = [k for k, pair in _PAIRS.items() if set(pair) & names.keys()]
        check(len(kinds) == 1, "未找到唯一的结果组，请指定 kind 为 st 或 sst")
        kind = kinds[0]
    pair = _PAIRS[kind]
    names = _INPUTS | set(pair) | ({"SSTLIN.CAL"} if kind == "sst" else set())
    inventory = _inventory(folder, names)
    check(set(pair) <= inventory.keys(), f"同一目录需同时有 {pair[0]} 和 {pair[1]}")
    check(sum(v[-2] for v in inventory.values()) <= MAX_TOTAL, "作业文件超过总量上限")
    blobs, evidence = {}, {}
    for name, (path, _, _, size, mtime) in inventory.items():
        check(size <= MAX_FILE, f"{name} 超出读取上限")
        with path.open("rb") as fp:
            data = fp.read(size + 1)
        check(len(data) == size, f"{name} 正在写入")
        evidence[name] = dict(bytes=size, sha256=hashlib.sha256(data).hexdigest(), mtime_ns=mtime)
        if name in pair:
            blobs[name] = data
    check(_inventory(folder, names) == inventory, "文件正在变化，待作业写盘结束再试")
    return kind, blobs, evidence


def _records(data, name, limit):
    text, _ = _decode(data)
    check("\0" not in text, f"{name} 含非文本数据")
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        check(len(rows) < limit and len(line) <= 8192, f"{name} 行数或行长超限")
        row = _row(line)
        if row and not row[-1]:
            row.pop()
        check(row and all(x and x.isprintable() for x in row), f"{name} 有空字段或控制字符")
        rows.append(row)
    check(rows, f"{name} 没有记录")
    return rows


def _numeric(value):
    check(_NUMBER.fullmatch(value), "结果数值格式不匹配")
    return number(value)


def _status(kind, rows):
    check(tuple(map(len, rows)) == _CAL_WIDTHS[kind], "CAL 行数或列数与候选布局不符")
    flag = _int(rows[0][0])
    date, clock = rows[1]
    check(re.fullmatch(r"(?:\d{8}|\d{4}-\d{2}-\d{2}|\d{4}/\d{2}/\d{2})", date)
          and re.fullmatch(r"(?:\d{6}|\d{2}:\d{2}:\d{2})", clock), "CAL 日期时间格式未识别")
    try:
        local = datetime.strptime(re.sub(r"[-/:]", "", date + clock), "%Y%m%d%H%M%S")
    except ValueError as exc:
        raise Problem("CAL 日期时间无效") from exc
    for line in rows[2:4]:
        check(all(_int(x) >= 0 for x in line), "CAL 控制字段或设备计数异常")
    if kind == "st":
        _int(rows[4][0])
        _numeric(rows[4][1])
        _int(rows[4][2])
    return flag, local


def _time_checks(pair, files, local, age):
    now = time.time()
    stamps = [files[name]["mtime_ns"] / 1e9 for name in pair]
    latest = max((v["mtime_ns"] / 1e9 for k, v in files.items()
                  if k not in pair and v["bytes"]), default=None)
    check(latest is None or min(stamps) >= latest, "结果早于同目录输入或前置作业，请核对作业")
    check(max(stamps) <= now + 60, "结果文件时间超前")
    check(now - min(stamps) <= age * 3600, "结果超出归档时效")
    check(max(stamps) - min(stamps) <= 300, "两份结果写入时间相差超过 5 分钟")
    check(abs(local.timestamp() - stamps[0]) <= 300, "CAL 内部时间与文件时间不符，请核对本机时区")
    return latest is not None


def _transient(rows):
    previous = {}
    for line, row in enumerate(rows, 1):
        check(len(row) == 9, f"STANA.DAT 第 {line} 条应为 9 列")
        record = dict(zip(_ST_FIELDS, row, strict=True))
        for key in ("time_raw", "angle_raw", "vmin_raw", "wmin_raw"):
            record[key] = _numeric(record[key])
        group = record["group"] = _int(row[1])
        t = record["time_raw"]
        check(group >= 0 and t >= 0 and t > previous.get(group, -1),
              f"STANA.DAT 第 {line} 条分组或时间顺序异常")
        previous[group] = t
        yield dict(record_no=line, **record)


def _modes(rows, threshold):
    seen = set()
    for line, row in enumerate(rows, 1):
        check(len(row) == 4, f"SST.EG1 第 {line} 条应为 4 列")
        mode = _int(row[0])
        check(mode > 0 and mode not in seen, f"SST.EG1 第 {line} 条序号无效或重复")
        seen.add(mode)
        real, imag, participation = map(_numeric, row[1:])
        norm = math.hypot(real, imag)
        check(math.isfinite(norm), "特征值模超出范围")
        ratio = -real / norm if norm else None
        yield dict(record_no=line, mode=mode, real_per_s=real, imag_rad_per_s=imag,
                   participation_raw=participation, oscillation_hz=abs(imag) / math.tau,
                   damping_ratio=ratio, positive_real=real > 0,
                   low_damping=bool(imag and real <= 0 and ratio < threshold))


def inspect(folder: Path, dest: Path, options: dict) -> dict:
    """Inventory by default. Require locally checked status and field semantics for export."""
    allowed = {"kind", "max_age_hours", "confirmed", "success_code", "eigenvalue_unit",
               "min_damping_ratio", "expected_snapshot"}
    check(isinstance(options, dict) and set(options) <= allowed, "存在未知的动态结果参数")
    kind = options.get("kind", "auto")
    check(kind in ("st", "sst", "auto"), "kind 仅支持 st、sst 或 auto")
    confirmed = options.get("confirmed", False)
    check(type(confirmed) is bool, "confirmed 须为布尔值")
    age = number(options.get("max_age_hours", 168))
    check(0 < age <= 876000, "时效范围无效")
    kind, data, files = _snapshot(Path(folder), kind)
    pair = _PAIRS[kind]
    snap = fingerprint(files)
    check(options.get("expected_snapshot", snap) == snap, "作业文件指纹不同，请重新检查")
    cal = _records(data[pair[0]], pair[0], 8)
    flag, local = _status(kind, cal)
    checked = _time_checks(pair, files, local, age)
    rows = _records(data[pair[1]], pair[1], 200000)
    width = 9 if kind == "st" else 4
    check(all(len(row) == width for row in rows), f"{pair[1]} 仅支持 {width} 列候选布局")
    out = dict(ok=True, kind=kind, source="psasp-existing-files", runtime_verified=False,
               status="structure-only", exported=False, files=files, snapshot=snap,
               text_formats={name: textcodec.describe(blob) for name, blob in data.items()},
               cal_code_raw=flag, cal_local_time=local.isoformat(), records=len(rows),
               columns=width, predecessor_time_checked=checked,
               warnings=["仅检查已有文件，时间戳无法独立证明作业身份。"])
    if not checked:
        out["warnings"].append("未见可比对的输入或前置文件，无法核实输入先后。")
    if not confirmed:
        out["warnings"].append("尚未确认本机字段、单位和成功码，不解释结果或导出。")
        return out
    check(type(options.get("success_code")) is int and options["success_code"] == flag,
          "须明确指定本机已核实的成功码，且与 CAL 首行完全匹配")
    if kind == "st":
        check(not {"min_damping_ratio", "eigenvalue_unit"} & options.keys(),
              "暂态记录不能指定特征值参数")
        out["st_status_raw"] = cal[4]
        records = list(_transient(rows))
    else:
        check(options.get("eigenvalue_unit") == "1/s", "请确认连续时间特征值单位为 1/s，虚部为 rad/s")
        threshold = number(options.get("min_damping_ratio", 0.05))
        check(0 <= threshold <= 1, "阻尼比阈值须在 0 至 1 之间")
        records = list(_modes(rows, threshold))
        out["min_damping_ratio"] = threshold
        for field in ("positive_real", "low_damping"):
            modes = [r["mode"] for r in records if r[field]]
            out[field] = dict(count=len(modes), first_modes=modes[:20])
    dest = Path(dest)
    check(dest.is_dir() and not dest.is_symlink() and dest.resolve() != Path(folder).resolve(),
          "请使用独立的输出目录")
    filename = "dynamics.csv"
    with (dest / filename).open("x", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(records[0])
        writer.writerows([cell(x) for x in row.values()] for row in records)
    out.update(exported=True, status="confirmed-layout", csv=filename)
    return out
