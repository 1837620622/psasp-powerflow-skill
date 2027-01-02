"""Three-stage phase overcurrent protection for lines."""
from __future__ import annotations

import math

from ..verification.sensitivity import judge
from .context import NoAvailableFault


def _a(ka):
    return ka * 1000.0


# Below this current (kA) a relay is treated as seeing no fault current at all.
WEAK_KA = 1e-3


def _continuous(current, pickup, step):
    """Follow pickup from just inside the line to its first sampled gap.

    Check the far terminal exactly once. A later pickup cannot bridge a gap.
    Refine a bracket to one millionth of the line, keeping the picked-up end.
    """
    low = 0.001
    if current(low) < pickup:
        return 0.0
    for i in range(1, math.ceil(1 / step) + 1):
        high = min(1.0, round(i * step, 12))
        if current(high) >= pickup:
            low = high
            continue
        while high - low > 1e-6:
            mid = (low + high) / 2
            if current(mid) >= pickup:
                low = mid
            else:
                high = mid
        return low
    return low


def _energized(ctx, mode, item):
    study = getattr(ctx, "study", None)
    bus = item.get("at") if isinstance(item, dict) else None
    return True if (study is None or bus is None) else study.energized(mode, bus)


def reach_in_mode(ctx, relay, line, mode, iset_ka, ftype, quantity):
    if not _energized(ctx, mode, line):
        return 0.0

    def current(fraction):
        fault = ctx.fault(mode, ctx.along(line, fraction), ftype)
        return ctx.through(relay, fault, quantity)
    return _continuous(current, iset_ka, ctx.scan_step)


def scan_reach(ctx, p, iset_ka, ftype, kind, quantity="imax_ka"):
    """Extreme continuous reach over the operating modes of this relay."""
    modes = [mode for mode in ctx.modes_with([p["line"]]) if _energized(ctx, mode, p)]
    candidates = ((reach_in_mode(ctx, p, p, mode, iset_ka, ftype, quantity), mode) for mode in modes)
    choose = min if kind == "min" else max
    return choose(candidates, key=lambda pair: pair[0], default=(0.0, None))


def _sec(ctx, p, ka):
    n = ctx.ct(p)
    return round(_a(ka) / n, 3) if n else None


def stage1(ctx, p):
    k = ctx.k
    far = ctx.along(p, 1.0)
    ik, where = ctx.extreme(lambda r: ctx.through(p, r), [far], ["3ph"], mode_kind="max",
                            elements=[p["line"]], label=f"{p['id']} 末端三相短路最大电流")
    if ik < WEAK_KA:
        return dict(stage="Ⅰ段", key="I1", skipped=True, status="NOT_APPLICABLE", checks=[], where=where,
                    reason="本侧无电源（弱馈侧），末端短路时本保护几乎无电流，电流Ⅰ段无法按躲末端短路整定，宜退出，"
                           "由距离保护或纵联保护承担")
    iset = k["krel_i1"] * ik
    lmin, mode_min = scan_reach(ctx, p, iset, "2ph", "min")
    lmax, mode_max = scan_reach(ctx, p, iset, "3ph", "max")
    need = k.required("i1_min_range")
    checks = [judge("最小保护范围", lmin, need, unit="", higher=True, basis=f"Ⅰ段最小保护范围不小于线路全长的 {need:.6g} 倍"),
              dict(name="最大保护范围", value=round(lmax, 3), required="<1.0", ok=lmax < 1.0,
                   basis="Ⅰ段不得伸出本线路")]
    return dict(stage="Ⅰ段", key="I1", iset_ka=iset, iset_a=_a(iset), iset_sec_a=_sec(ctx, p, iset),
                t_s=k["t_i1"], formula="Iset1 = Krel1 × Ik.max(末端三相)",
                values=dict(Krel1=k["krel_i1"], Ik_max_ka=ik), where=where,
                range_min=lmin, range_min_mode=mode_min, range_max=lmax, range_max_mode=mode_max,
                checks=checks)


def _phase_constraints(ctx, p, down):
    k = ctx.k
    initial, revised = [], []
    for q in ctx.downstream(p):
        pid = q["id"]
        res = down.get(pid, {})
        stages = res.get("overcurrent", {}).get("stages", [])
        if q.get("line") and stages:
            for n, target in enumerate((initial, revised)):
                if n >= len(stages) or stages[n].get("skipped"):
                    if n == 1 and not stages[0].get("skipped"):
                        revised.append(initial[-1])
                    continue
                ref = stages[n]
                label = "Ⅱ" if n else "Ⅰ"
                target.append(dict(iset_ka=k["krel_i2"] * ref["iset_ka"], partner=pid,
                                   partner_stage=f"I{n+1}", t_s=ref["t_s"], reference_where=ref.get("where"),
                                   basis=f"与下级 {pid} 电流{label}段配合",
                                   formula=f"Iset2 = Krel2 × Iset{n+1}(下级)",
                                   values=dict(Krel2=k["krel_i2"], Iref_ka=ref["iset_ka"])))
    for path in ctx.transformer_paths(p):
        tid = path.transformer["id"]
        iv, loc = ctx.extreme(lambda r: ctx.through(p, r), [path.bus], ["3ph"], mode_kind="max",
                              elements=path.elements, label=f"{p['id']} 躲变压器 {tid} 对侧三相短路")
        if iv <= 0:
            raise NoAvailableFault(f"{p['id']} 电流Ⅱ段在 {tid} 对侧短路时无有效电流，配合未完成")
        fixed = dict(iset_ka=k["krel_i1"] * iv, partner=path.partner, partner_stage="LV",
                     t_s=k["t_i1"], reference_where=loc, formula="Iset2 = Krel1 × Ik.max(变压器对侧)",
                     basis=f"躲过变压器 {tid} {path.label} {loc['location']} 母线短路",
                     values=dict(Krel1=k["krel_i1"], Ik_lv_max_ka=iv))
        initial.append(fixed)
        revised.append(fixed)
    return initial, revised


def stage2(ctx, p, down, first=None):
    missing = ctx.missing_feeders(p, down, "overcurrent")
    if missing:
        return dict(stage="Ⅱ段", key="I2", skipped=True, status="INCOMPLETE", checks=[],
                    reason=f"线路 {'、'.join(missing)} 缺少可用下级电流Ⅰ段，配合未完成"), None
    initial, revised = _phase_constraints(ctx, p, down)
    if not initial:
        first = first if first is not None else stage1(ctx, p)
        if first.get("skipped"):
            raise NoAvailableFault(f"{p['id']} 电流Ⅱ段无有效配合依据，弱馈侧不能用本线Ⅰ段反推")
    ikmin, where = ctx.end_min(p, lambda r: ctx.through(p, r), ["2ph"], f"{p['id']} 末端两相短路最小电流")
    need = ctx.k.required("ksen_i2", ctx.length(p))

    if not initial:
        # A true line end has no downstream stage to grade with.
        initial.append(dict(iset_ka=min(ikmin / need, first["iset_ka"]), partner=None, partner_stage=None,
                            t_s=first["t_s"], reference_where=where, basis="无下级元件，按末端最小两相短路反推",
                            formula="Iset2 = min(Ik2.min / Ksen, Iset1)", values=dict(I1_ka=first["iset_ka"])))

    def pick(options, changed):
        item = max(options, key=lambda c: c["iset_ka"])
        iset = item["iset_ka"]
        slow = max(options, key=lambda c: c["t_s"])
        stage = dict(item, stage="Ⅱ段", key="I2", iset_a=_a(iset), iset_sec_a=_sec(ctx, p, iset),
                     where=where, line_stage="I2" if changed else "I1", time_partner=slow["partner"],
                     t_s=slow["t_s"] + ctx.k["dt"],
                     values=dict(item["values"], Ik2_min_ka=ikmin, Ksen_required=need),
                     checks=[judge("灵敏系数", ikmin / iset if iset > 0 else 0.0, need, basis="Ⅱ段按本线末端最小两相短路校验")])
        if changed:
            prefix = "灵敏度不足，改" if item["partner_stage"] == "I2" else "改与下级电流Ⅱ段配合，"
            stage["basis"] = prefix + item["basis"]
            stage["formula"] += "，t2 = max(t配合段) + Δt"
        return stage

    stage = pick(initial, False)
    revision = None
    if not stage["checks"][0]["ok"] and revised:
        alt = pick(revised, True)
        if alt["iset_ka"] < stage["iset_ka"]:
            def record(s):
                return dict(iset_ka=s["iset_ka"], t_s=s["t_s"], ksen=ikmin / s["iset_ka"] if s["iset_ka"] > 0 else 0.0)
            revision = dict(stage="Ⅱ段", before=record(stage), after=record(alt),
                            reason="与下级Ⅰ段配合时灵敏度不满足")
            stage = alt
    return stage, revision


def stage3(ctx, p, down, *, t2=0.0):
    k = ctx.k
    il = p.get("max_load_a")
    if not il:
        return dict(stage="Ⅲ段", key="I3", skipped=True, reason="缺少最大负荷电流", checks=[]), None
    iset = k["krel_i3"] * k["kss"] / k["kre"] * il / 1000.0
    t_down = [p["t_downstream"]] if p.get("t_downstream") is not None else []
    for q in ctx.downstream(p):
        res = down.get(q["id"], {})
        for key in ("overcurrent", "distance", "transformer"):
            if res.get(key):
                active_t = [s.get("t2_s", s.get("t_s", 0.0)) for s in res[key]["stages"] if not s.get("skipped")]
                if active_t:
                    t_down.append(max(active_t))
    t = max([t2, *t_down]) + k["dt"]
    near, w_near = ctx.end_min(p, lambda r: ctx.through(p, r), ["2ph"], f"{p['id']} Ⅲ段近后备")
    checks = [judge("近后备灵敏系数", near / iset, k.required("ksen_i3_near"), basis="本线末端最小两相短路")]
    targets = [(q["line"], ctx.along(q, 1.0), (p["line"], q["line"]), f"下级 {q['id']} 末端")
               for q in ctx.downstream(p) if q.get("line")]
    targets.extend((path.transformer["id"], path.bus, path.elements, f"变压器 {path.transformer['id']} {path.label} {path.bus}")
                   for path in ctx.transformer_paths(p))
    # Keep the limiting winding per device. The trace retains both paired measurements.
    limiting = {}
    for equipment, loc, elements, label in targets:
        try:
            remote, _ = ctx.extreme(lambda r: ctx.through(p, r), [loc], ["2ph"], mode_kind="min",
                                    elements=elements, label=f"{p['id']} Ⅲ段远后备 {label}")
        except NoAvailableFault:
            continue
        if equipment not in limiting or remote < limiting[equipment][0]:
            limiting[equipment] = remote, label
    for remote, label in limiting.values():
        checks.append(judge(f"远后备灵敏系数（{label}）", remote / iset, k.required("ksen_i3_remote"),
                            basis="相邻元件末端最小两相短路"))
    return dict(stage="Ⅲ段", key="I3", iset_ka=iset, iset_a=_a(iset), iset_sec_a=_sec(ctx, p, iset), t_s=t,
                formula="Iset3 = Krel3 × Kss / Kre × IL.max", values=dict(Krel3=k["krel_i3"], Kss=k["kss"],
                                                                          Kre=k["kre"], IL_max_a=il, Ik2_min_ka=near),
                where=w_near, checks=checks), None


def setting(ctx, p, down):
    s1 = stage1(ctx, p)
    s2, r2 = stage2(ctx, p, down, s1)
    s3, r3 = stage3(ctx, p, down, t2=s2.get("t_s", ctx.k["t_i1"] + ctx.k["dt"]))
    gap = ctx.backup_gap(p)
    if gap:
        s3["incomplete"] = gap
    stages = [s1, s2, s3]
    revisions = [r for r in (r2, r3) if r]
    suggestions = []
    if s1.get("skipped"):
        suggestions.append(s1["reason"])
    elif s1["checks"][0]["ok"] is False:
        suggestions.append("Ⅰ段最小保护范围不足，可改用距离Ⅰ段，或线路-变压器组按躲低压侧短路整定")
    if s2.get("skipped"):
        suggestions.append(s2["reason"])
    elif not s2["checks"][0]["ok"]:
        suggestions.append("Ⅱ段灵敏度仍不足，可改用距离Ⅱ段或加装电压闭锁，保留不通过结论")
    if any(not c["ok"] for c in s3.get("checks", [])):
        suggestions.append("Ⅲ段远后备灵敏度不足，可采用复合电压闭锁或依靠近后备，保留不通过结论")
    ok = not gap and not s2.get("skipped") and all(c["ok"] for s in stages for c in s.get("checks", []))
    return dict(type="overcurrent", name="三段式电流保护", stages=stages, revisions=revisions,
                suggestions=suggestions, ok=ok)
