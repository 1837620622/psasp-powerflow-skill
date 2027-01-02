"""Three-phase one-shot auto-reclosing time and acceleration."""
from __future__ import annotations

from ..modeling.topology import islands
from ..verification.sensitivity import judge


def double_fed(ctx, p):
    """Both ends stay energized with the line open: a source feeds each side."""
    line = ctx.lines[p["line"]]
    for mode in ctx.modes_with([p["line"]]):
        m = dict(ctx.study.mode(mode))
        m["out"] = list(m["out"]) + [p["line"]]
        live = {b for g in islands(ctx.model, m) if g["energized"] for b in g["buses"]}
        if line["from"] in live and line["to"] in live:
            return True
    return False


def setting(ctx, p, results):
    k = ctx.k
    double = double_fed(ctx, p)
    t_min = k["t_deion"] + k["t_margin"]
    basis = "单侧电源：t ≥ t去游离 + t裕度，且不小于规程最小值"
    t_arc = max(k["t_arc_min"], t_min)
    if double:
        far = [q for q in ctx.model["protections"] if q.get("line") == p["line"] and q["at"] == p["far"]]
        t_far = None
        for q in far:
            for key in ("distance", "overcurrent", "zero_sequence"):
                res = results.get(q["id"], {}).get(key)
                if res and len(res["stages"]) > 1 and not res["stages"][1].get("skipped") and "t_s" in res["stages"][1]:
                    t_far = res["stages"][1]["t_s"] if t_far is None else max(t_far, res["stages"][1]["t_s"])
        if t_far is None:
            t_far = k["dt"] + k["t_i1"]
        t_need = t_far + k["t_breaker"] - (k["t_i1"] + k["t_breaker"]) + k["t_deion"] + k["t_margin"]
        t_arc = max(t_arc, t_need)
        basis = "双侧电源：t ≥ t对侧Ⅱ段 + t对侧跳闸 − t本侧Ⅰ段 − t本侧跳闸 + t去游离 + t裕度"
    stage = dict(stage="三相一次重合闸", key="ARC", t_s=t_arc, double_fed=double, basis=basis,
                 accel="后加速", t_accel_s=k["t_accel"],
                 formula="见依据", checks=[judge("重合闸时间", t_arc, t_min, basis="不小于去游离与裕度时间之和")])
    if double:
        stage["values"] = dict(t_far_s=t_far)
    mode = "检同期/检无压" if double else "不检定"
    return dict(type="recloser", name="自动重合闸", stages=[stage], revisions=[], ok=True,
                notes=[f"重合方式：{mode}", "重合于永久故障时由Ⅱ段（或距离Ⅱ段、零序Ⅱ段）后加速瞬时跳闸"],
                suggestions=[])
