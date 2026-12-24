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
    partners = []
    for q in ctx.downstream(p):
        res = down.get(q["id"], {}).get("zero_sequence")
        if res and res.get("stages"):
            if not res["stages"][0].get("skipped"):
                partners.append((k["krel_0_2"] * res["stages"][0]["iset_ka"], q["id"]))
    imin, w_min = ctx.end_min(p, _i0(ctx, p), GROUND, f"{p['id']} 末端接地短路最小 3I0")
    need = k.required("ksen_0_2", ctx.length(p))
    if partners:
        i2, partner = max(partners)
        basis = f"与下级 {partner} 零序Ⅰ段配合"
    else:
        i2, partner = min(imin / need, s1["iset_ka"]), None
        basis = "无下级零序保护，按本线末端灵敏系数反推，且不大于零序Ⅰ段"
    s2 = dict(stage="零序Ⅱ段", key="I02", iset_ka=i2, t_s=k["t_i1"] + k["dt"], basis=basis, partner=partner,
              formula="I02 = Krel02 × I01(下级)", values=dict(Krel02=k["krel_0_2"], I0_min_ka=imin), where=w_min,
              checks=[judge("灵敏系数", imin / i2, need, basis="本线末端接地故障最小 3I0")])
    revisions = []
    if imin / i2 < need:
        alt = []
        for q in ctx.downstream(p):
            res = down.get(q["id"], {}).get("zero_sequence")
            if res and len(res.get("stages", [])) > 1:
                alt.append((k["krel_0_2"] * res["stages"][1]["iset_ka"], res["stages"][1]["t_s"] + k["dt"], q["id"]))
        if alt:
            new_i, new_t, qid = max(alt)
            if new_i < i2:
                revisions.append(dict(stage="零序Ⅱ段", before=dict(iset_ka=i2, t_s=s2["t_s"], ksen=imin / i2),
                                      after=dict(iset_ka=new_i, t_s=new_t, ksen=imin / new_i),
                                      reason="与下级零序Ⅰ段配合时灵敏度不足，改与下级零序Ⅱ段配合"))
                i2 = new_i
                s2.update(iset_ka=i2, t_s=new_t, basis=f"改与下级 {qid} 零序Ⅱ段配合", partner=qid,
                          formula="I02 = Krel02 × I02(下级)，t = t02(下级) + Δt",
                          checks=[judge("灵敏系数", imin / i2, need, basis="改配合后复校")])
    i3 = min(k["i0_last_max_a"] / 1000.0, i2 * 0.8)
    t_down = [p["t_downstream"]] if p.get("t_downstream") is not None else []
    for q in ctx.downstream(p):
        res = down.get(q["id"], {}).get("zero_sequence")
        if res and res.get("stages"):
            t_down.append(res["stages"][-1]["t_s"])
    t3 = max([s2["t_s"] + k["dt"]] + [t + k["dt"] for t in t_down])
    checks = [judge("近后备灵敏系数", imin / i3, k.required("ksen_i3_near"), basis="本线末端接地故障")]
    for q in ctx.downstream(p):
        if not q.get("line"):
            continue
        try:
            rem, _ = ctx.extreme(_i0(ctx, p), [ctx.along(q, 1.0)], GROUND, mode_kind="min",
                                 elements=[p["line"], q["line"]], label=f"{p['id']} 零序末段远后备 {q['id']}")
        except NoAvailableFault:
            continue
        checks.append(judge(f"远后备灵敏系数（{q['id']} 末端）", rem / i3, k.required("ksen_i3_remote"),
                            basis="相邻线路末端接地故障"))
    s3 = dict(stage="零序Ⅲ段", key="I03", iset_ka=i3, t_s=t3,
              formula=f"I03 ≤ {k['i0_last_max_a']:g} A，且不大于 0.8×I02", basis="最末段按规程上限及灵敏度取值",
              checks=checks)
    stages = [s1, s2, s3]
    for s in stages:
        s.update(iset_a=s["iset_ka"] * 1000, iset_sec_a=sec(s["iset_ka"]))
    ok = all(c["ok"] for s in stages for c in s["checks"])
    suggestions = [] if ok else ["零序保护灵敏度或范围不足，可配合接地距离保护，保留不通过结论"]
    return dict(type="zero_sequence", name="零序电流保护", stages=stages, revisions=revisions, ok=ok,
                suggestions=suggestions)
