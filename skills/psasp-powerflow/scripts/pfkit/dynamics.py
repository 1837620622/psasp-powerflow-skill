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
_INPUTS = INPUTS | {f"ST.S{i}" for i in (0, 1, 2, 3, 4, 5, 6, 7, 11)} | {
    "ST.NS4", "STCRIT.DAT", "LF.CAL", "LF.LP1",
}
_OPTIONAL_RES = {"st": frozenset({"STCRIT.RES"}), "sst": frozenset()}
_ST_FIELDS = ("time_raw", "group", "gen_amax_raw", "gen_amin_raw", "angle_raw",
              "bus_vmin_raw", "vmin_raw", "gen_wmin_raw", "wmin_raw")
_ST_FIELDS_13 = _ST_FIELDS + ("bus_vmax_raw", "vmax_raw", "gen_wmax_raw", "wmax_raw")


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
    opt_res = _OPTIONAL_RES[kind]
    names = _INPUTS | set(pair) | opt_res | ({"SSTLIN.CAL"} if kind == "sst" else set())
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
        if name in pair or name in opt_res:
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
        while row and not row[-1]:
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
    excluded = set(pair) | {"STCRIT.RES"}
    latest = max((v["mtime_ns"] / 1e9 for k, v in files.items()
                  if k not in excluded and v["bytes"]), default=None)
    check(latest is None or min(stamps) >= latest, "结果早于同目录输入或前置作业，请核对作业")
    check(max(stamps) <= now + 60, "结果文件时间超前")
    check(now - min(stamps) <= age * 3600, "结果超出归档时效")
    check(max(stamps) - min(stamps) <= 300, "两份结果写入时间相差超过 5 分钟")
    # Allow up to 27h like native.py to accommodate cross-timezone inspection of archived exports.
    check(abs(local.timestamp() - stamps[0]) <= 27 * 3600, "CAL 内部时间与文件时间矛盾")
    return latest is not None


def _transient(rows, width: int):
    fields = _ST_FIELDS_13 if width == 13 else _ST_FIELDS
    num_keys = ("time_raw", "angle_raw", "vmin_raw", "wmin_raw") + (("vmax_raw", "wmax_raw") if width == 13 else ())
    previous: dict[int, float] = {}
    same_t_streak: dict[int, int] = {}
    for line, row in enumerate(rows, 1):
        check(len(row) == width, f"STANA.DAT 第 {line} 条应为 {width} 列")
        record = dict(zip(fields, row, strict=True))
        for key in num_keys:
            record[key] = _numeric(record[key])
        group = record["group"] = _int(row[1])
        t = record["time_raw"]
        prev_t = previous.get(group, -1.0)
        # PSASP outputs t- and t+ samples at identical timestamps on fault onset/clearing.
        check(group >= 0 and t >= 0 and t >= prev_t,
              f"STANA.DAT 第 {line} 条分组或时间顺序异常")
        if t == prev_t:
            same_t_streak[group] = same_t_streak.get(group, 1) + 1
            check(same_t_streak[group] <= 4, f"STANA.DAT 第 {line} 条同时间戳重复过多")
        else:
            same_t_streak[group] = 1
        previous[group] = t
        yield dict(record_no=line, **record)


def _transient_metrics(records: list[dict], width: int, low_v_threshold: float, nominal_hz: float = 50.0) -> dict:
    """Compute research-grade transient stability curve indices from STANA.DAT records."""
    by_group: dict[int, list[dict]] = {}
    for r in records:
        by_group.setdefault(int(r["group"]), []).append(r)
    primary = by_group.get(0) or records
    times = [float(r["time_raw"]) for r in primary]
    dts = [times[i] - times[i - 1] for i in range(1, len(times)) if times[i] > times[i - 1]]
    step_est = round(sorted(dts)[len(dts) // 2], 6) if dts else None

    peak_angle = max(records, key=lambda r: abs(float(r["angle_raw"])))
    exceeded_180 = [r for r in records if abs(float(r["angle_raw"])) > 180.0]
    first_180 = min(exceeded_180, key=lambda r: float(r["time_raw"])) if exceeded_180 else None
    low_v = min(records, key=lambda r: float(r["vmin_raw"]))
    low_w = min(records, key=lambda r: float(r["wmin_raw"]))

    # Integrate duration where bus minimum voltage stays below low_v_threshold (e.g. 0.80 p.u.).
    low_v_dur = 0.0
    for grp_rows in by_group.values():
        grp_dur = 0.0
        for i in range(1, len(grp_rows)):
            prev_r, curr_r = grp_rows[i - 1], grp_rows[i]
            if float(prev_r["vmin_raw"]) < low_v_threshold or float(curr_r["vmin_raw"]) < low_v_threshold:
                if float(prev_r["vmin_raw"]) < low_v_threshold and float(curr_r["vmin_raw"]) < low_v_threshold:
                    grp_dur += float(curr_r["time_raw"]) - float(prev_r["time_raw"])
                else:
                    grp_dur += 0.5 * (float(curr_r["time_raw"]) - float(prev_r["time_raw"]))
        low_v_dur = max(low_v_dur, grp_dur)

    high_v = max(records, key=lambda r: float(r["vmax_raw"])) if width == 13 else None
    high_w = max(records, key=lambda r: float(r["wmax_raw"])) if width == 13 else None
    max_w_dev = abs(float(low_w["wmin_raw"]) - 1.0)
    if high_w is not None:
        max_w_dev = max(max_w_dev, abs(float(high_w["wmax_raw"]) - 1.0))

    return dict(
        layout_columns=width,
        sample_count=len(records),
        group_count=len(by_group),
        t_start_s=round(min(times), 5) if times else None,
        t_end_s=round(max(times), 5) if times else None,
        step_s_est=step_est,
        max_angle_deg=round(float(peak_angle["angle_raw"]), 4),
        t_max_angle_s=round(float(peak_angle["time_raw"]), 5),
        max_angle_pair=[str(peak_angle["gen_amax_raw"]), str(peak_angle["gen_amin_raw"])],
        angle_exceeded_180=first_180 is not None,
        t_first_exceed_180_s=round(float(first_180["time_raw"]), 5) if first_180 else None,
        min_voltage_pu=round(float(low_v["vmin_raw"]), 5),
        t_min_voltage_s=round(float(low_v["time_raw"]), 5),
        min_voltage_bus=str(low_v["bus_vmin_raw"]),
        low_voltage_threshold_pu=low_v_threshold,
        low_voltage_duration_s=round(low_v_dur, 5),
        max_voltage_pu=round(float(high_v["vmax_raw"]), 5) if high_v else None,
        t_max_voltage_s=round(float(high_v["time_raw"]), 5) if high_v else None,
        max_voltage_bus=str(high_v["bus_vmax_raw"]) if high_v else None,
        min_speed_pu=round(float(low_w["wmin_raw"]), 5),
        t_min_speed_s=round(float(low_w["time_raw"]), 5),
        max_speed_pu=round(float(high_w["wmax_raw"]), 5) if high_w else None,
        max_freq_dev_hz=round(max_w_dev * nominal_hz, 4),
    )


def _parse_stcrit_blob(blob: bytes | None) -> dict | None:
    """Parse already-snapshotted PSASP 7.x STCRIT.RES summary when present."""
    if not blob or len(blob) > 1_048_576:
        return None
    try:
        rows = _records(blob, "STCRIT.RES", 64)
        out = dict(file="STCRIT.RES", rows=rows)
        if len(rows) >= 4 and len(rows[0]) >= 3 and len(rows[1]) >= 3 and len(rows[2]) >= 2 and len(rows[3]) >= 2:
            out.update(
                criterion_flag=_int(rows[0][0]),
                criterion_time_s=_numeric(rows[0][1]),
                max_angle_pair=[rows[1][0], rows[1][1]],
                max_angle_deg=_numeric(rows[1][2]),
                min_voltage_bus=rows[2][0],
                min_voltage_pu=_numeric(rows[2][1]),
                min_speed_gen=rows[3][0],
                min_speed_pu=_numeric(rows[3][1]),
            )
        return out
    except (Problem, ValueError, OSError):
        return None


def _oscillation_band(hz: float) -> str:
    if hz <= 1e-9:
        return "非振荡/单调"
    if hz < 0.1:
        return "超低频(<0.1Hz)"
    if hz < 0.7:
        return "区间模式(0.1~0.7Hz)"
    if hz <= 2.5:
        return "局部模式(0.7~2.5Hz)"
    return "高频/次同步(>2.5Hz)"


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
        hz = abs(imag) / math.tau
        yield dict(record_no=line, mode=mode, real_per_s=real, imag_rad_per_s=imag,
                   participation_raw=participation, oscillation_hz=hz,
                   damping_ratio=ratio, band=_oscillation_band(hz),
                   positive_real=real > 0,
                   low_damping=bool(imag and real <= 0 and ratio < threshold))


def _small_signal_metrics(records: list[dict], threshold: float) -> dict:
    """Summarize oscillation frequency bands, weak/negative damping and top critical modes."""
    band_counts = {
        "ultralow_lt_0_1hz": 0,
        "interarea_0_1_to_0_7hz": 0,
        "local_0_7_to_2_5hz": 0,
        "subsynchronous_gt_2_5hz": 0,
        "aperiodic_zero_hz": 0,
    }
    monotonic_unstable = []
    ranked = []
    for r in records:
        hz = float(r["oscillation_hz"])
        if hz <= 1e-9:
            band_counts["aperiodic_zero_hz"] += 1
            if r["positive_real"]:
                monotonic_unstable.append(r["mode"])
        elif hz < 0.1:
            band_counts["ultralow_lt_0_1hz"] += 1
        elif hz < 0.7:
            band_counts["interarea_0_1_to_0_7hz"] += 1
        elif hz <= 2.5:
            band_counts["local_0_7_to_2_5hz"] += 1
        else:
            band_counts["subsynchronous_gt_2_5hz"] += 1

        if r["damping_ratio"] is not None:
            status = "负阻尼" if r["positive_real"] else ("弱阻尼" if r["low_damping"] else "正常")
            ranked.append(dict(
                mode=r["mode"],
                real_per_s=round(float(r["real_per_s"]), 5),
                imag_rad_per_s=round(float(r["imag_rad_per_s"]), 5),
                oscillation_hz=round(hz, 4),
                damping_ratio_pct=round(float(r["damping_ratio"]) * 100.0, 3),
                participation_raw=round(float(r["participation_raw"]), 4),
                band=r["band"],
                status=status,
            ))
    ranked.sort(key=lambda item: (item["damping_ratio_pct"], -abs(item["participation_raw"])))
    min_zeta = ranked[0]["damping_ratio_pct"] / 100.0 if ranked else None
    return dict(
        total_modes=len(records),
        threshold_pct=round(threshold * 100.0, 2),
        min_damping_ratio=round(min_zeta, 5) if min_zeta is not None else None,
        band_counts=band_counts,
        monotonic_unstable_modes=monotonic_unstable[:20],
        critical_modes=ranked[:10],
    )


def inspect(folder: Path, dest: Path, options: dict) -> dict:
    """Inventory by default. Require locally checked status and field semantics for export."""
    allowed = {"kind", "max_age_hours", "confirmed", "success_code", "eigenvalue_unit",
               "min_damping_ratio", "low_voltage_threshold_pu", "nominal_hz", "expected_snapshot"}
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
    if kind == "st":
        width = len(rows[0])
        check(width in (9, 13) and all(len(row) == width for row in rows),
              f"{pair[1]} 仅支持 9 列或 13 列（PSASP 7.x）候选布局")
    else:
        width = 4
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
    from .reporting import latex

    tex_blocks: list[str] = []
    if kind == "st":
        check(not {"min_damping_ratio", "eigenvalue_unit"} & options.keys(),
              "暂态记录不能指定特征值参数")
        low_v_th = number(options.get("low_voltage_threshold_pu", 0.80))
        check(0.1 <= low_v_th <= 1.2, "low_voltage_threshold_pu 须在 0.1 至 1.2 之间")
        nom_hz = number(options.get("nominal_hz", 50.0))
        check(nom_hz in (50.0, 60.0), "nominal_hz 仅支持 50 或 60")
        out["st_status_raw"] = cal[4]
        records = list(_transient(rows, width))
        metrics = _transient_metrics(records, width, low_v_th, nominal_hz=nom_hz)
        out["transient_metrics"] = metrics
        stcrit = _parse_stcrit_blob(data.get("STCRIT.RES"))
        if stcrit is not None:
            out["stcrit_summary"] = stcrit
        tex_rows = [
            ["仿真时长 / s", f"{metrics['t_start_s']}–{metrics['t_end_s']}"],
            ["最大相对功角差 / °", f"{metrics['max_angle_deg']:.3f}（t={metrics['t_max_angle_s']} s，机组 {'-'.join(metrics['max_angle_pair'])}）"],
            ["功角超 180°", "是" if metrics["angle_exceeded_180"] else "否"],
            ["最低母线电压 / p.u.", f"{metrics['min_voltage_pu']:.4f}（t={metrics['t_min_voltage_s']} s，母线 {metrics['min_voltage_bus']}）"],
            [f"低于 {low_v_th:g} p.u. 持续时长 / s", f"{metrics['low_voltage_duration_s']:.4f}"],
            ["最低转速 / p.u.", f"{metrics['min_speed_pu']:.5f}（最大频偏 {metrics['max_freq_dev_hz']:.3f} Hz）"],
        ]
        if metrics["max_voltage_pu"] is not None:
            tex_rows.insert(4, ["最高母线电压 / p.u.", f"{metrics['max_voltage_pu']:.4f}（t={metrics['t_max_voltage_s']} s，母线 {metrics['max_voltage_bus']}）"])
        tex_blocks.append(latex.booktabs_table(
            ["暂态稳定指标", "统计结果"], tex_rows,
            caption="暂态稳定曲线极值与安全指标统计", label="tab:transient_metrics", colspec="ll",
        ))
    else:
        check("low_voltage_threshold_pu" not in options, "小干扰记录不能指定暂态电压阈值参数")
        check(options.get("eigenvalue_unit") == "1/s", "请确认连续时间特征值单位为 1/s，虚部为 rad/s")
        threshold = number(options.get("min_damping_ratio", 0.05))
        check(0 <= threshold <= 1, "阻尼比阈值须在 0 至 1 之间")
        records = list(_modes(rows, threshold))
        out["min_damping_ratio"] = threshold
        for field in ("positive_real", "low_damping"):
            modes = [r["mode"] for r in records if r[field]]
            out[field] = dict(count=len(modes), first_modes=modes[:20])
        ssm = _small_signal_metrics(records, threshold)
        out["small_signal_metrics"] = ssm
        if ssm["critical_modes"]:
            tex_blocks.append(latex.booktabs_table(
                ["模态", "实部/(1/s)", "虚部/(rad/s)", "频率/Hz", "阻尼比/%", "频段", "判别"],
                [[m["mode"], f"{m['real_per_s']:.4f}", f"{m['imag_rad_per_s']:.4f}",
                  f"{m['oscillation_hz']:.3f}", f"{m['damping_ratio_pct']:.2f}", m["band"], m["status"]]
                 for m in ssm["critical_modes"]],
                caption="小干扰稳定关键模态特征值与阻尼比分析", label="tab:sst_modes",
                colspec="crrrrlc",
                note=f"弱阻尼判定阈值取 {ssm['threshold_pct']:.2f}%。",
            ))
    dest = Path(dest)
    check(dest.is_dir() and not dest.is_symlink() and dest.resolve() != Path(folder).resolve(),
          "请使用独立的输出目录")
    filename = "dynamics.csv"
    with (dest / filename).open("x", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([cell(k) for k in records[0]])
        writer.writerows([cell(x) for x in row.values()] for row in records)
    tex_name = None
    if tex_blocks:
        tex_name = "dynamics_booktabs.tex"
        latex.write_tex_bundle(tex_blocks, dest / tex_name, title="PSASP 动态稳定分析三线表")
    out.update(exported=True, status="confirmed-layout", csv=filename, latex_file=tex_name)
    return out
