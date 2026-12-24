"""Independent theory versus PSASP native short-circuit results, kept as separate sources."""
from __future__ import annotations

import math

from ..common import check, number

HINTS = [
    "故障前电压：独立计算取统一标幺值，PSASP 可能取潮流结果",
    "基准电压：独立计算取平均额定电压，PSASP 可能取实际变比和分接头",
    "负荷与充电电容：独立计算默认忽略",
    "零序参数：缺省 X0/X1 估算或平行线互感未计",
    "单位与方向：导入映射的电流单位及相别是否一致",
]


def compare(theory, native, *, tolerance=0.05, mode=None, quantities=None):
    from ..short_circuit.parser import FIELDS, blank_note

    check(theory.get("source") == "theory-python", "左侧须为 shortcircuit 独立计算结果")
    check(native.get("source") == "psasp-sc-import", "右侧须为 scimport 导入的原生结果")
    tol = number(tolerance)
    check(0 < tol < 1, "tolerance 应在 0 与 1 之间")
    check(mode is None or (isinstance(mode, str) and mode.strip()), "mode 须为非空运行方式名")
    for data, required, label in ((theory, ("mode", "location", "type"), "独立计算"),
                                  (native, ("location", "type"), "导入表")):
        check(isinstance(data.get("faults"), list), f"{label} 缺少故障记录 faults")
        for n, row in enumerate(data["faults"], 1):
            check(isinstance(row, dict), f"{label} 第 {n} 条故障记录须为对象")
            for key in required:
                check(isinstance(row.get(key), str) and row[key].strip(), f"{label} 第 {n} 条 {key} 为空或格式错误")
            check(row.get("mode") is None or isinstance(row.get("mode"), str), f"{label} 第 {n} 条 mode 格式错误")
    if quantities is None:
        # scimport always supplies the maximum phase magnitude, even if derived.
        # Compare one column contract for the table, not a different subset per row.
        present = {"fault_ka"}
        for item in native["faults"]:
            present.update(item)
        fields = tuple(q for q in FIELDS[3:] if q in present)
    else:
        fields = tuple(quantities)
    check(fields and set(fields) <= set(FIELDS[3:]) and len(set(fields)) == len(fields), "对比字段无效或重复")
    index, by_point = {}, {}
    for row in theory["faults"]:
        if row.get("zf_ohm", 0) != 0:
            continue
        key = (row["mode"], row["location"], row["type"])
        check(key not in index, f"独立计算存在重复故障点 {key}")
        index[key] = row
        by_point.setdefault(key[1:], []).append(key)

    rows, missing, matched, exempt = [], [], set(), []
    problems = list(native.get("problems", []))
    if native.get("ok") is False and not problems:
        problems.append("短路表未通过导入检查")
    for item in native["faults"]:
        m = item.get("mode") or mode
        key = (m, item["location"], item["type"])
        if m is None:
            candidates = by_point.get(key[1:], [])
            if len(candidates) == 1:
                key = candidates[0]
        if key not in index:
            missing.append(dict(location=item["location"], type=item["type"], mode=m))
            continue
        check(key not in matched, f"导入表存在重复故障点 {key}")
        matched.add(key)
        ref = index[key]
        for q in fields:
            if quantities is None and (note := blank_note(item, q)):
                if q == "i3i0_ka" and ref.get(q) not in (None, 0):
                    problems.append(f"{key} 理论三相 3I0 非零，不能忽略原表空值")
                else:
                    exempt.append(dict(note, mode=key[0]))
                continue
            if item.get(q) is None or ref.get(q) is None:
                problems.append(f"{key} 缺少可比较的 {q}")
                continue
            a, b = number(ref[q]), number(item[q])
            delta = abs(a - b)
            # A nonzero residual against an exact zero must never disappear below an epsilon.
            err = delta / abs(b) if b else float(a != 0)
            check(math.isfinite(err), f"{key} {q} 相对误差超出范围")
            rows.append(dict(mode=ref["mode"], location=item["location"], type=item["type"], quantity=q,
                             theory=a, native=b, abs_diff=delta, rel_error=err, ok=err <= tol))
    check(rows, "没有可对比的同名故障点，请检查 location、type 和 mode 映射")
    worst = max(rows, key=lambda r: r["rel_error"])
    failed = sum(not r["ok"] for r in rows)
    return dict(source="sc-comparison", tolerance=tol, rows=rows, missing=missing, problems=problems,
                not_applicable=exempt, matched_fault_count=len(matched), unchecked_theory_count=len(theory["faults"]) - len(matched),
                passed=len(rows) - failed, failed=failed, max_rel_error=worst["rel_error"], worst=worst,
                ok=not (failed or missing or problems), hints=HINTS if failed else [],
                note="按导入表核对金属性故障，未抽查的独立计算点不计入通过项，两侧数据均保留")
