"""Bus differential, line pilot differential, directional element need and per-mode (adaptive) settings."""
from __future__ import annotations

import math

from ..common import Problem
from ..verification.sensitivity import judge
from .context import NoAvailableFault


def bus_differential(ctx, p):
    k = ctx.k
    bus = p["bus"]
    feeders = [x for x in ctx.model["lines"]
               if bus in (x["from"], x["to"]) and ctx.modes_with([x["id"]])]
    ext = 0.0
    for x in feeders:
        other = x["to"] if x["from"] == bus else x["from"]
        q = dict(line=x["id"], at=bus)
        try:
            v, _ = ctx.extreme(lambda r, q=q: ctx.through(q, r), [other], ["3ph"], mode_kind="max",
                               elements=[x["id"]], label=f"{p['id']} 区外故障穿越电流 {x['id']}")
        except NoAvailableFault:
            continue
        ext = max(ext, v)
    loads = [x.get("max_load_a") or x.get("rated_a") or 0.0 for x in feeders]
    # Transformers on the bus also bound the zone: a far-side fault drives through-fault
    # current into the bus, and their rated current is load current at the bus CT.
    for tr in ctx.transformers.values():
        side = next((s for s in ("hv", "mv", "lv") if tr.get(s) == bus), None)
        if side is None:
            continue
        windings = tr.get("windings") or {}
        own_w = windings.get(side[0].upper()) or tr["id"]
        if not ctx.modes_with([own_w]):
            continue
        loads.append(ctx.i_rated(tr, side) * 1000.0)
        for other in (s for s in ("hv", "mv", "lv") if tr.get(s) and s != side):
            other_w = windings.get(other[0].upper())
            pair_elems = [own_w, other_w] if (windings and other_w) else [tr["id"]]
            try:
                v, _ = ctx.extreme(lambda r, tr=tr, side=side: ctx.tr_side(tr, r, side), [tr[other]],
                                   ["3ph"], mode_kind="max", elements=pair_elems,
                                   label=f"{p['id']} 区外故障穿越电流 {tr['id']}")
            except NoAvailableFault:
                continue
            ext = max(ext, v)
    if p.get("max_load_a"):
        loads.append(p["max_load_a"])
    iunb = 0.1 * ext
    max_load = max(loads, default=0.0)
    iop = max(k["krel_bus"] * iunb, k["krel_bus"] * max_load / 1000.0)
    if iop < 1e-9:
        iop = 0.0  # Numerical noise on a zero through-fault current is not a setting.
    ik2, w = ctx.extreme(lambda r: r["fault_ka"], [bus], ["2ph"], mode_kind="min", label=f"{p['id']} 母线最小两相短路")
    stage = dict(stage="母线差动", key="BUSDIFF", iset_ka=iop, iset_a=iop * 1000, slope=k["kbus_slope"], t_s=0.0,
                 formula="Iop.min = Krel × max(0.1 × Ik.ext.max, IL.max)", where=w,
                 values=dict(Ik_ext_max_ka=ext, IL_max_a=max_load),
                 basis="躲区外故障最大不平衡电流（10% 误差）和最大负荷电流（CT 断线闭锁另设）",
                 checks=[judge("灵敏系数", ik2 / iop if iop else 0.0, k.required("ksen_bus"),
                               basis="母线最小两相短路")])
    n = ctx.ct(p)
    stage["iset_sec_a"] = round(iop * 1000 / n, 3) if n and iop else None
    ok = all(c["ok"] for c in stage["checks"])
    if iop == 0:
        suggestions = [f"母线 {bus} 差动最小动作电流为零（无负荷电流且区外无穿越电流），无法整定，"
                       f"请检查所接线路 max_load_a 或变压器参数，保留不通过结论"]
    else:
        suggestions = [] if ok else ["母差灵敏度不足，复核 CT 误差取值或启用复式比率差动"]
    return dict(type="bus_differential", name="母线差动保护", stages=[stage], revisions=[], ok=ok,
                suggestions=suggestions)


def pilot_differential(ctx, p):
    k = ctx.k
    line = ctx.lines[p["line"]]
    un = ctx.buses[p["at"]]["un_kv"]
    ic = un * 1000 / math.sqrt(3) * line.get("b1_us", 0.0) * 1e-6 / 1000.0
    rated = (p.get("max_load_a") or line.get("rated_a") or 0.0) / 1000.0
    iop = max(k["krel_pilot"] * ic, 0.2 * rated)
    notes = ["电容电流按线路电纳估算，未给 b1 时为零"]
    if iop <= 0:
        primary = (p.get("ct") or {}).get("primary")
        iop = 0.2 * primary / 1000 if primary else 0.2
        notes.append("缺少负荷电流，启动值暂取 0.2 倍 CT 一次额定电流" if primary else "缺少负荷电流和 CT，启动值暂取 200 A")
    ik, w = ctx.extreme(lambda r: r["fault_ka"], [ctx.along(p, 0.5), ctx.along(p, 1.0)], ["2ph", "1ph"],
                        mode_kind="min", elements=[p["line"]], label=f"{p['id']} 区内最小故障电流")
    try:
        ikr, _ = ctx.extreme(lambda r: r["fault_ka"], [ctx.along(p, 0.5)], ["1ph"], mode_kind="min",
                             elements=[p["line"]], label=f"{p['id']} 区内中点金属性单相接地")
    except NoAvailableFault:
        ikr = None
        notes.append("区内中点无可用单相接地电流（可能无零序通路），Ik_1ph_min_ka 未计算")
    modes = ctx.modes_with([p["line"]])
    study = getattr(ctx, "study", None)
    hr_vals = []
    for m in modes:
        if study is not None and p.get("at") is not None and not study.energized(m, p["at"]):
            continue
        try:
            fr = ctx.fault(m, ctx.along(p, 0.5), "1ph", zf=100.0)
        except Problem:
            continue
        if fr.get("zero_path", True):
            hr_vals.append(fr["fault_ka"])
    ikr_hr = min(hr_vals) if hr_vals else None
    if ikr_hr is None and modes:
        notes.append("无有效零序通路，跳过高阻接地灵敏度校验")
    checks = [judge("灵敏系数", ik / iop if iop > 0 else 0.0, k.required("ksen_pilot"), basis="区内最小金属性故障")]
    if ikr_hr is not None:
        checks.append(judge("高阻接地灵敏系数", ikr_hr / iop if iop > 0 else 0.0, 1.0, basis="线路中点经 100 Ω 接地"))
    stage = dict(stage="纵联差动", key="PILOT", iset_ka=iop, iset_a=iop * 1000, t_s=0.0, ic_a=ic * 1000,
                 formula="Iop = max(Krel × Ic, 0.2 × IL)", where=w, basis="躲线路电容电流和正常不平衡电流",
                 values=dict(Ic_a=ic * 1000, IL_max_a=rated * 1000, Ik_min_ka=ik, Ik_1ph_min_ka=ikr), checks=checks)
    n = ctx.ct(p)
    stage["iset_sec_a"] = round(iop * 1000 / n, 3) if n else None
    ok = all(c["ok"] for c in checks)
    return dict(type="pilot_differential", name="线路纵联差动保护", stages=[stage], revisions=[], ok=ok,
                notes=notes,
                suggestions=[] if ok else ["纵差灵敏度不足，复核电容电流或降低启动值"])


def directional_need(ctx, p, result):
    """Does a reverse fault drive more current through the relay than its non-directional settings?"""
    import cmath
    from . import simulation

    out = []
    behind = [x for x in ctx.model["lines"] if p["at"] in (x["from"], x["to"]) and x["id"] != p["line"]]
    locations = {m: [p["at"]] for m in ctx.modes_with([p["line"]])}
    for x in behind:
        other = x["to"] if x["from"] == p["at"] else x["from"]
        if other == p["far"]:
            continue
        for m in ctx.modes_with([p["line"], x["id"]]):
            if other not in locations[m]:
                locations[m].append(other)
    oc = result.get("overcurrent")
    if not oc:
        return []
    phi = math.degrees(cmath.phase(ctx.line_ohm(p["line"])[0]))
    for stage in oc["stages"][:2]:
        if stage.get("skipped"):
            continue
        worst = 0.0
        for mode, locs in locations.items():
            net, _ = ctx.study.network(mode)
            for loc in locs:
                if loc in ctx.buses and not ctx.study.energized(mode, loc):
                    continue
                r = ctx.fault(mode, loc, "3ph", keep_complex=True)
                m = simulation._measure(net, r, p, 0j, "3ph", phi)
                if m is not None and not m["forward"]:
                    worst = max(worst, ctx.through(p, r))
        need = worst >= stage["iset_ka"]
        out.append(dict(stage=stage["stage"], reverse_max_ka=worst, iset_ka=stage["iset_ka"], needs_direction=need))
    return out


def adaptive(ctx, p):
    """Mode-specific Ⅰ-stage settings and the reach each would give in its own mode."""
    from .overcurrent import scan_reach
    rows = []
    for mode in ctx.modes_with([p["line"]]):
        try:
            r = ctx.fault(mode, ctx.along(p, 1.0), "3ph")
        except Problem:
            rows.append(dict(mode=mode, iset_ka=0.0, iset_a=0.0, range_min=0.0,
                             skipped=True, reason="该方式下末端短路电流微弱或停运"))
            continue
        iset = ctx.k["krel_i1"] * ctx.through(p, r)
        if iset <= 1e-6:
            rows.append(dict(mode=mode, iset_ka=0.0, iset_a=0.0, range_min=0.0,
                             skipped=True, reason="该方式下末端短路电流微弱或停运"))
            continue
        saved = ctx.mode_names
        ctx.mode_names = [mode]
        try:
            lmin, _ = scan_reach(ctx, p, iset, "2ph", "min")
        finally:
            ctx.mode_names = saved
        rows.append(dict(mode=mode, iset_ka=iset, iset_a=iset * 1000, range_min=lmin))
    return rows
