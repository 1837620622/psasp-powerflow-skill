"""Independent theory versus PSASP native short-circuit results, kept as separate sources."""
from __future__ import annotations

from ..common import check, number

HINTS = [
    "故障前电压：独立计算取统一标幺值，PSASP 可能取潮流结果",
    "基准电压：独立计算取平均额定电压，PSASP 可能取实际变比和分接头",
    "负荷与充电电容：独立计算默认忽略",
    "零序参数：缺省 X0/X1 估算或平行线互感未计",
    "单位与方向：导入映射的电流单位及相别是否一致",
]


def compare(theory, native, *, tolerance=0.05, mode=None, quantities=("fault_ka", "i3i0_ka")):
    check(theory.get("source") == "theory-python", "左侧须为 shortcircuit 独立计算结果")
    check(native.get("source") == "psasp-sc-import", "右侧须为 scimport 导入的原生结果")
    tol = number(tolerance)
    check(0 < tol < 1, "tolerance 应在 0 与 1 之间")
    index = {}
    for row in theory["faults"]:
        if row.get("zf_ohm", 0) == 0:
            index[(row["mode"], row["location"], row["type"])] = row
    rows, missing = [], []
    for item in native["faults"]:
        m = item.get("mode") or mode
        key = (m, item["location"], item["type"])
        ref = index.get(key)
        if ref is None and m is None:
            cands = [v for k, v in index.items() if k[1:] == key[1:]]
            ref = cands[0] if len(cands) == 1 else None
        if ref is None:
            missing.append(dict(location=item["location"], type=item["type"], mode=m))
            continue
        for q in quantities:
            if item.get(q) is None or ref.get(q) is None:
                continue
            a, b = ref[q], item[q]
            err = abs(a - b) / abs(b) if abs(b) > 1e-9 else (0.0 if abs(a) < 1e-9 else 1.0)
            rows.append(dict(mode=ref["mode"], location=item["location"], type=item["type"], quantity=q,
                             theory=a, native=b, abs_diff=a - b, rel_error=err, ok=err <= tol))
    check(rows, "没有可对比的同名故障点，请检查 location、type 和 mode 映射")
    worst = max(rows, key=lambda r: r["rel_error"])
    return dict(source="sc-comparison", tolerance=tol, rows=rows, missing=missing,
                passed=sum(r["ok"] for r in rows), failed=sum(not r["ok"] for r in rows),
                max_rel_error=worst["rel_error"], worst=worst, ok=all(r["ok"] for r in rows),
                hints=HINTS if not all(r["ok"] for r in rows) else [],
                note="两侧结果分别保存，差异只作解释，不替换任何一方")
