"""Stepped zero-sequence (3I0) overcurrent protection for solidly grounded lines."""
from __future__ import annotations

from ..verification.sensitivity import judge
from .context import NoAvailableFault
from .overcurrent import scan_reach

GROUND = ["1ph", "2phg"]


def _i0(ctx, p):
    return lambda r: ctx.through(p, r, "i3i0_ka")


def setting(ctx, p, down):
    k = ctx.k
    n = ctx.ct(p)

    def sec(ka):
        return round(ka * 1000 / n, 3) if n else None

    imax, where = ctx.extreme(_i0(ctx, p), [ctx.along(p, 1.0)], GROUND, mode_kind="max",
                              elements=[p["line"]], label=f"{p['id']} 末端接地短路最大 3I0")
    if imax <= 1e-6:
        return dict(type="zero_sequence", name="零序电流保护", stages=[], revisions=[], ok=True,
                    skipped=True, suggestions=["本侧无零序电源或电网无零序通路（中性点不接地），零序电流保护无法整定"])
    basis1 = "躲本线路末端接地故障最大 3I0"
    for mode, spot in ctx.open_end_modes(p["line"]):
        for t in GROUND:
            value = ctx.through(p, ctx.fault(mode, spot, t), "i3i0_ka")
            if value > imax:
                imax, where = value, dict(mode=mode, location=spot, type=t)
                basis1 = "平行线有零序互感，躲另一回线一侧断开时断口处接地故障的最大 3I0（DL/T 584-2017 7.2.1.4）"
    if ctx.partner(p["line"])[0]:
        ctx.trace.append(dict(item=f"{p['id']} 零序Ⅰ段区外最大 3I0（含平行线断口故障）", value=round(imax, 4),
                              **where, kind="max"))
    s1 = dict(stage="零序Ⅰ段", key="I01", iset_ka=k["krel_0_1"] * imax, t_s=k["t_i1"], basis=basis1,
              formula="I01 = Krel01 × 3I0.max(区外)", values=dict(Krel01=k["krel_0_1"], I0_max_ka=imax), where=where)
    lmin, mode_min = scan_reach(ctx, p, s1["iset_ka"], "1ph", "min", "i3i0_ka")
    lmax, _ = scan_reach(ctx, p, s1["iset_ka"], "1ph", "max", "i3i0_ka")
    s1.update(range_min=lmin, range_min_mode=mode_min, range_max=lmax,
              checks=[judge("最小保护范围", lmin, k.required("i1_min_range"), basis="零序Ⅰ段最小保护范围")])
    missing = ctx.missing_feeders(p, down, "zero_sequence")
    imin, w_min = ctx.end_min(p, _i0(ctx, p), GROUND, f"{p['id']} 末端接地短路最小 3I0")
    need = k.required("ksen_0_2", ctx.length(p))
    revisions = []
    if missing:
        s2 = dict(stage="零序Ⅱ段", key="I02", skipped=True, status="INCOMPLETE", checks=[],
                  reason=f"线路 {'、'.join(missing)} 缺少可用下级零序Ⅰ段，配合未完成")
    else:
        partners, alternatives = [], []
        for q in ctx.downstream(p):
            stages = down.get(q["id"], {}).get("zero_sequence", {}).get("stages", [])
            if stages and not stages[0].get("skipped"):
                ref1 = stages[0]
                key1 = ref1.get("key", "I01")
                partners.append(dict(
                    iset_ka=k["krel_0_2"] * ref1["iset_ka"], t_s=ref1["t_s"],
                    partner=q["id"], partner_stage=key1, reference_where=ref1.get("where"),
                    basis=f"与下级 {q['id']} 零序Ⅰ段配合",
                    formula=f"I02 = Krel02 × {key1}(下级)，t = max(t配合段) + Δt",
                    values=dict(Krel02=k["krel_0_2"], Iref_ka=ref1["iset_ka"]),
                ))
                ref2 = stages[1] if len(stages) > 1 and not stages[1].get("skipped") else ref1
                key2 = ref2.get("key", "I02" if ref2 is not ref1 else "I01")
                lbl2 = "Ⅱ" if key2 == "I02" else "Ⅰ"
                alternatives.append(dict(
                    iset_ka=k["krel_0_2"] * ref2["iset_ka"], t_s=ref2["t_s"],
                    partner=q["id"], partner_stage=key2, reference_where=ref2.get("where"),
                    basis=f"与下级 {q['id']} 零序{lbl2}段配合",
                    formula=f"I02 = Krel02 × {key2}(下级)，t = max(t配合段) + Δt",
                    values=dict(Krel02=k["krel_0_2"], Iref_ka=ref2["iset_ka"]),
                ))
        for path in ctx.transformer_paths(p):
            tid = path.transformer["id"]
            try:
                iv, loc = ctx.extreme(_i0(ctx, p), [path.bus], GROUND, mode_kind="max",
                                      elements=path.elements,
                                      label=f"{p['id']} 躲变压器 {tid} {path.label} {path.bus} 接地短路 3I0")
            except NoAvailableFault:
                continue
            if iv > 1e-6:
                fixed = dict(
                    iset_ka=k["krel_0_1"] * iv, t_s=k["t_i1"],
                    partner=path.partner, partner_stage="LV", reference_where=loc,
                    basis=f"躲过变压器 {tid} {path.label} {loc['location']} 接地短路",
                    formula="I02 = Krel01 × 3I0.max(变压器对侧)，t = max(t配合段) + Δt",
                    values=dict(Krel01=k["krel_0_1"], I0_lv_max_ka=iv),
                )
                partners.append(fixed)
                alternatives.append(fixed)

        def pick(options, changed):
            values = dict(I0_min_ka=imin, Ksen_required=need)
            if options:
                item = max(options, key=lambda c: (c["iset_ka"], str(c["partner"] or "")))
                slow = max(options, key=lambda c: c["t_s"])
                i2 = item["iset_ka"]
                key = item["partner_stage"]
                basis = ("改" if changed and key == "I02" else ("改与下级零序Ⅱ段配合，" if changed else "")) + item["basis"]
                values.update(item["values"])
                return dict(stage="零序Ⅱ段", key="I02", iset_ka=i2, t_s=slow["t_s"] + k["dt"], basis=basis,
                            partner=item["partner"], partner_stage=key, line_stage="I02" if changed else key,
                            reference_where=item["reference_where"], time_partner=slow["partner"],
                            formula=item["formula"], values=values, where=w_min,
                            checks=[judge("灵敏系数", imin / i2 if i2 > 0 else 0.0, need, basis="本线末端接地故障最小 3I0")])
            i2 = min(imin / need, s1["iset_ka"])
            return dict(stage="零序Ⅱ段", key="I02", iset_ka=i2, t_s=s1["t_s"] + k["dt"],
                        basis="无下级零序保护，按本线末端灵敏系数反推，且不大于零序Ⅰ段",
                        partner=None, partner_stage=None, line_stage=None,
                        reference_where=s1.get("where"), time_partner=None,
                        formula="I02 = min(3I0.min / Ksen, I01)", values=values, where=w_min,
                        checks=[judge("灵敏系数", imin / i2 if i2 > 0 else 0.0, need, basis="本线末端接地故障最小 3I0")])

        s2 = pick(partners, False)
        if not s2["checks"][0]["ok"] and alternatives:
            alt = pick(alternatives, True)
            if alt["iset_ka"] < s2["iset_ka"]:
                def record(s):
                    return dict(iset_ka=s["iset_ka"], t_s=s["t_s"], ksen=imin / s["iset_ka"] if s["iset_ka"] > 0 else 0.0)
                revisions.append(dict(stage="零序Ⅱ段", before=record(s2), after=record(alt),
                                      reason="与下级零序Ⅰ段配合时灵敏度不足，改与下级零序Ⅱ段配合"))
                s2 = alt
    i2_ref = s1["iset_ka"] if s2.get("skipped") else s2["iset_ka"]
    t2_ref = k["t_i1"] + k["dt"] if s2.get("skipped") else s2["t_s"]
    i3 = min(k["i0_last_max_a"] / 1000.0, i2_ref * 0.8)
    t_down = [p["t_downstream"]] if p.get("t_downstream") is not None else []
    for q in ctx.downstream(p):
        res = down.get(q["id"], {}).get("zero_sequence")
        if res and res.get("stages"):
            valid_t = [s["t_s"] for s in res["stages"] if not s.get("skipped") and "t_s" in s]
            if valid_t:
                t_down.append(valid_t[-1])
    t3 = max([t2_ref + k["dt"]] + [t + k["dt"] for t in t_down])
    checks = [judge("近后备灵敏系数", imin / i3 if i3 > 0 else 0.0, k.required("ksen_i3_near"), basis="本线末端接地故障")]
    for q in ctx.downstream(p):
        if not q.get("line"):
            continue
        try:
            rem, _ = ctx.extreme(_i0(ctx, p), [ctx.along(q, 1.0)], GROUND, mode_kind="min",
                                 elements=[p["line"], q["line"]], label=f"{p['id']} 零序末段远后备 {q['id']}")
        except NoAvailableFault:
            continue
        checks.append(judge(f"远后备灵敏系数（{q['id']} 末端）", rem / i3 if i3 > 0 else 0.0, k.required("ksen_i3_remote"),
                            basis="相邻线路末端接地故障"))
    s3 = dict(stage="零序Ⅲ段", key="I03", iset_ka=i3, t_s=t3, values=dict(I0_min_ka=imin), where=w_min,
              formula=f"I03 ≤ {k['i0_last_max_a']:g} A，且不大于 0.8×I02", basis="最末段按规程上限及灵敏度取值",
              checks=checks)
    stages = [s1, s2, s3]
    for s in stages:
        if not s.get("skipped") and "iset_ka" in s:
            s.update(iset_a=s["iset_ka"] * 1000, iset_sec_a=sec(s["iset_ka"]))
    ok = not s2.get("skipped") and all(c["ok"] for s in stages for c in s["checks"])
    suggestions = []
    if s2.get("skipped"):
        suggestions.append(s2["reason"])
    elif not ok:
        suggestions.append("零序保护灵敏度或范围不足，可配合接地距离保护，保留不通过结论")
    return dict(type="zero_sequence", name="零序电流保护", stages=stages, revisions=revisions, ok=ok,
                suggestions=suggestions)
