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


def reach_in_mode(ctx, relay, line, mode, iset_ka, ftype, quantity):
    def current(fraction):
        fault = ctx.fault(mode, ctx.along(line, fraction), ftype)
        return ctx.through(relay, fault, quantity)
    return _continuous(current, iset_ka, ctx.scan_step)


def scan_reach(ctx, p, iset_ka, ftype, kind, quantity="imax_ka"):
    """Extreme continuous reach over the operating modes of this relay."""
    candidates = ((reach_in_mode(ctx, p, p, mode, iset_ka, ftype, quantity), mode)
                  for mode in ctx.modes_with([p["line"]]))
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
        return dict(stage="Ⅰ段", key="I1", skipped=True, checks=[], where=where,
                    reason="本侧无电源（弱馈侧），末端短路时本保护几乎无电流，电流Ⅰ段无法按躲末端短路整定，宜退出，"
                           "由距离保护或纵联保护承担")
    iset = k["krel_i1"] * ik
    lmin, mode_min = scan_reach(ctx, p, iset, "2ph", "min")
    lmax, mode_max = scan_reach(ctx, p, iset, "3ph", "max")
    need = k.required("i1_min_range")
    checks = [judge("最小保护范围", lmin, need, unit="", higher=True, basis="Ⅰ段最小保护范围不小于线路全长的 15%"),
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
        if q.get("transformer"):
            tr = ctx.transformers[q["transformer"]]
            iv, loc = ctx.extreme(lambda r: ctx.through(p, r), ctx.far_buses(tr), ["3ph"], mode_kind="max",
                                  elements=[p["line"], tr["id"]], label=f"{p['id']} 躲变压器 {tr['id']} 对侧三相短路")
            side = "中压侧" if loc["location"] == tr.get("mv") else "低压侧"
            fixed = dict(iset_ka=k["krel_i1"] * iv, partner=pid, partner_stage="LV",
                         t_s=k["t_i1"], reference_where=loc, formula="Iset2 = Krel1 × Ik.max(变压器对侧)",
                         basis=f"躲过变压器 {tr['id']} {side} {loc['location']} 母线短路",
                         values=dict(Krel1=k["krel_i1"], Ik_lv_max_ka=iv))
            initial.append(fixed)
            revised.append(fixed)
    if not initial:
        ik, loc = ctx.extreme(lambda r: ctx.through(p, r), [ctx.along(p, 1.0)], ["3ph"], mode_kind="max",
                              elements=[p["line"]], label=f"{p['id']} 无下级保护时按末端短路")
        if ik < WEAK_KA:
            raise NoAvailableFault(f"{p['id']} 电流Ⅱ段无有效下级配合依据，弱馈侧末端最大三相短路电流"
                                   f" {ik:.6g} kA 小于 {WEAK_KA:g} kA，不能据此假设下级Ⅰ段")
        initial.append(dict(iset_ka=k["krel_i2"] * k["krel_i1"] * ik, partner=None, partner_stage=None,
                            t_s=k["t_i1"], reference_where=loc, basis="无下级保护，按与假想下级Ⅰ段配合",
                            formula="Iset2 = Krel2 × Krel1 × Ik.max(末端三相)",
                            values=dict(Krel2=k["krel_i2"], Krel1=k["krel_i1"], Ik_max_ka=ik)))
    return initial, revised


def stage2(ctx, p, down):
    initial, revised = _phase_constraints(ctx, p, down)
    ikmin, where = ctx.end_min(p, lambda r: ctx.through(p, r), ["2ph"], f"{p['id']} 末端两相短路最小电流")
    need = ctx.k.required("ksen_i2", ctx.length(p))

    def pick(options, changed):
        item = max(options, key=lambda c: c["iset_ka"])
        iset = item["iset_ka"]
        slow = max(options, key=lambda c: c["t_s"])
        stage = dict(item, stage="Ⅱ段", key="I2", iset_a=_a(iset), iset_sec_a=_sec(ctx, p, iset),
                     where=where, line_stage="I2" if changed else "I1", time_partner=slow["partner"],
                     t_s=slow["t_s"] + ctx.k["dt"],
                     values=dict(item["values"], Ik2_min_ka=ikmin, Ksen_required=need),
                     checks=[judge("灵敏系数", ikmin / iset, need, basis="Ⅱ段按本线末端最小两相短路校验")])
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
                return dict(iset_ka=s["iset_ka"], t_s=s["t_s"], ksen=ikmin / s["iset_ka"])
            revision = dict(stage="Ⅱ段", before=record(stage), after=record(alt),
                            reason="与下级Ⅰ段配合时灵敏度不满足")
            stage = alt
    return stage, revision


def stage3(ctx, p, down):
    k = ctx.k
    il = p.get("max_load_a")
    if not il:
        return dict(stage="Ⅲ段", key="I3", skipped=True, reason="缺少最大负荷电流", checks=[]), None
    iset = k["krel_i3"] * k["kss"] / k["kre"] * il / 1000.0
    t_down = [p["t_downstream"]] if p.get("t_downstream") is not None else []
    for q in ctx.downstream(p):
        res = down.get(q["id"], {})
        for key in ("overcurrent", "transformer"):
            if res.get(key):
                t_down.append(max(s.get("t2_s", s.get("t_s", 0.0)) for s in res[key]["stages"]
                                  if not s.get("skipped")))
    t = (max(t_down) if t_down else 0.0) + k["dt"]
    near, w_near = ctx.end_min(p, lambda r: ctx.through(p, r), ["2ph"], f"{p['id']} Ⅲ段近后备")
    checks = [judge("近后备灵敏系数", near / iset, k.required("ksen_i3_near"), basis="本线末端最小两相短路")]
    for q in ctx.downstream(p):
        if q.get("line"):
            loc = ctx.along(q, 1.0)
            label = f"下级 {q['id']} 末端"
            elements = [p["line"], q["line"]]
        else:
            loc = ctx.far_buses(ctx.transformers[q["transformer"]])
            label = f"变压器 {q['transformer']} 对侧"
            elements = [p["line"], q["transformer"]]
        try:
            remote, remote_where = ctx.extreme(lambda r: ctx.through(p, r), loc if isinstance(loc, list) else [loc], ["2ph"],
                                    mode_kind="min",
                                    elements=elements, label=f"{p['id']} Ⅲ段远后备 {label}")
        except NoAvailableFault:
            continue
        if q.get("transformer"):
            side = "中压侧" if remote_where["location"] == ctx.transformers[q["transformer"]].get("mv") else "低压侧"
            label = f"变压器 {q['transformer']} {side} {remote_where['location']}"
        checks.append(judge(f"远后备灵敏系数（{label}）", remote / iset, k.required("ksen_i3_remote"),
                            basis="相邻元件末端最小两相短路"))
    return dict(stage="Ⅲ段", key="I3", iset_ka=iset, iset_a=_a(iset), iset_sec_a=_sec(ctx, p, iset), t_s=t,
                formula="Iset3 = Krel3 × Kss / Kre × IL.max", values=dict(Krel3=k["krel_i3"], Kss=k["kss"],
                                                                          Kre=k["kre"], IL_max_a=il),
                where=w_near, checks=checks), None


def setting(ctx, p, down):
    s1 = stage1(ctx, p)
    s2, r2 = stage2(ctx, p, down)
    s3, r3 = stage3(ctx, p, down)
    stages = [s1, s2, s3]
    revisions = [r for r in (r2, r3) if r]
    suggestions = []
    if s1.get("skipped"):
        suggestions.append(s1["reason"])
    elif s1["checks"][0]["ok"] is False:
        suggestions.append("Ⅰ段最小保护范围不足，可改用距离Ⅰ段，或线路-变压器组按躲低压侧短路整定")
    if not s2["checks"][0]["ok"]:
        suggestions.append("Ⅱ段灵敏度仍不足，可改用距离Ⅱ段或加装电压闭锁，保留不通过结论")
    if any(not c["ok"] for c in s3.get("checks", [])):
        suggestions.append("Ⅲ段远后备灵敏度不足，可采用复合电压闭锁或依靠近后备，保留不通过结论")
    ok = all(c["ok"] for s in stages for c in s.get("checks", []))
    return dict(type="overcurrent", name="三段式电流保护", stages=stages, revisions=revisions,
                suggestions=suggestions, ok=ok)


def remote_reach(ctx, p, q, iset_ka, quantity="imax_ka", ftype="3ph"):
    """Fraction of downstream line q over which relay p still picks up (max over modes)."""
    step = max(ctx.scan_step, 0.1)
    fracs = [round(i * step, 6) for i in range(1, int(round(1 / step)) + 1)]
    best = 0.0
    for mode in ctx.modes_with([p["line"], q["line"]]):
        reach = 0.0
        for f in fracs:
            if ctx.through(p, ctx.fault(mode, ctx.along(q, f), ftype), quantity) >= iset_ka:
                reach = f
            else:
                break
        best = max(best, reach)
    return best
