"""Three-zone phase and ground distance protection with infeed (branch) coefficients."""
from __future__ import annotations

import cmath
import math

from ..verification.sensitivity import judge


def _kb(ctx, p, q, frac, kind):
    """Branch coefficient I(q)/I(p) for a three-phase fault at frac of the downstream line q."""
    loc = ctx.along(q, frac)

    def ratio(r):
        ip = ctx.through(p, r)
        return ctx.through(q, r) / ip if ip > 1e-9 else None
    value, where = ctx.extreme(ratio, [loc], ["3ph"], mode_kind=kind, elements=[p["line"], q["line"]],
                               label=f"{p['id']}→{q['id']} 分支系数 {'最小' if kind == 'min' else '最大'}")
    return value, where


def _kb_tr(ctx, p, tr, kind):
    def ratio(r):
        ip = ctx.through(p, r)
        return ctx.tr_side(tr, r, "hv") / ip if ip > 1e-9 else None
    value, _ = ctx.extreme(ratio, ctx.far_buses(tr), ["3ph"], mode_kind=kind, elements=[p["line"], tr["id"]],
                           label=f"{p['id']}→{tr['id']} 分支系数")
    return value


def setting(ctx, p, down):
    k = ctx.k
    z1, z0 = ctx.line_ohm(p["line"])
    zl = abs(z1)
    phi = math.degrees(cmath.phase(z1))
    kn = (z0 - z1) / (3 * z1)
    ct = ctx.ct(p)
    pt, pt_assumed = ctx.pt(p)
    ratio = ct / pt if ct else None

    def sec(z):
        return round(z * ratio, 4) if ratio else None

    s1 = dict(stage="距离Ⅰ段", key="Z1", zset_ohm=k["krel_z1"] * zl, t_s=k["t_i1"],
              formula="Zset1 = Krel1 × ZL", values=dict(Krel1=k["krel_z1"], ZL_ohm=zl, phi_deg=phi),
              checks=[dict(name="保护范围", value=k["krel_z1"], required="<1.0", ok=k["krel_z1"] < 1.0,
                           basis="Ⅰ段不伸出本线路")])
    candidates, revision = [], None
    for q in ctx.downstream(p):
        res = down.get(q["id"], {})
        if q.get("line") and res.get("distance"):
            zq1 = res["distance"]["stages"][0]["zset_ohm"]
            frac = zq1 / abs(ctx.line_ohm(q["line"])[0])
            kb, _ = _kb(ctx, p, q, min(frac, 0.99), "min")
            candidates.append((k["krel_z2"] * (zl + kb * zq1), f"与下级 {q['id']} 距离Ⅰ段配合（Kb.min={kb:.3f}）",
                               q["id"], kb))
        elif q.get("transformer"):
            tr = ctx.transformers[q["transformer"]]
            zt = ctx.tr_ohm(tr, "hv")
            kb = _kb_tr(ctx, p, tr, "min")
            candidates.append((0.7 * (zl + kb * zt), f"躲变压器 {tr['id']} 低压侧（Kb.min={kb:.3f}，Krel=0.7）",
                               q["id"], kb))
    need2 = k.required("ksen_z2", ctx.length(p))
    if candidates:
        z2, basis, partner, kb_used = min(candidates, key=lambda c: c[0])
    else:
        z2, basis, partner, kb_used = need2 * zl, "无下级保护，按本线末端灵敏系数整定", None, None
    t2 = k["t_i1"] + k["dt"]
    klm = z2 / zl
    s2 = dict(stage="距离Ⅱ段", key="Z2", zset_ohm=z2, t_s=t2, formula="Zset2 = Krel2 × (ZL + Kb.min × Zset1(下级))",
              basis=basis, partner=partner, values=dict(Krel2=k["krel_z2"], ZL_ohm=zl, Kb_min=kb_used),
              checks=[judge("灵敏系数", klm, need2, basis="Klm = Zset2 / ZL")])
    if klm < need2:
        alt = []
        for q in ctx.downstream(p):
            res = down.get(q["id"], {}).get("distance")
            if q.get("line") and res:
                zq2 = res["stages"][1]["zset_ohm"]
                kb, _ = _kb(ctx, p, q, 0.99, "min")
                alt.append((k["krel_z2"] * (zl + kb * zq2), res["stages"][1]["t_s"] + k["dt"], q["id"]))
        if alt:
            z_new, t_new, qid = min(alt, key=lambda a: a[0])
            if z_new > z2:
                revision = dict(stage="距离Ⅱ段", before=dict(zset_ohm=z2, t_s=t2, ksen=klm),
                                after=dict(zset_ohm=z_new, t_s=t_new, ksen=z_new / zl),
                                reason="与下级Ⅰ段配合时灵敏度不足，改与下级Ⅱ段配合")
                z2, t2 = z_new, t_new
                s2.update(zset_ohm=z2, t_s=t2, basis=f"改与下级 {qid} 距离Ⅱ段配合", partner=qid,
                          formula="Zset2 = Krel2 × (ZL + Kb.min × Zset2(下级))",
                          checks=[judge("灵敏系数", z2 / zl, need2, basis="改配合后复校")])
    il = p.get("max_load_a")
    stages = [s1, s2]
    if il:
        un = ctx.buses[p["at"]]["un_kv"]
        zload = k["load_voltage_factor"] * un * 1000 / (math.sqrt(3) * il)
        delta = math.radians(phi - k["phi_load_deg"])
        z3 = zload / (k["krel_z3"] * k["kss"] / k["kre"] * max(math.cos(delta), 0.2))
        t_down = [p["t_downstream"]] if p.get("t_downstream") is not None else []
        for q in ctx.downstream(p):
            for key in ("distance", "overcurrent", "transformer"):
                res = down.get(q["id"], {}).get(key)
                if res:
                    t_down.append(max(s.get("t2_s", s.get("t_s", 0)) for s in res["stages"] if not s.get("skipped")))
        t3 = max([t2] + t_down) + k["dt"]
        checks = [judge("近后备灵敏系数", z3 / zl, k.required("ksen_z3_near"), basis="Zset3 / ZL")]
        for q in ctx.downstream(p):
            if q.get("line"):
                kb, _ = _kb(ctx, p, q, 0.99, "max")
                zq = abs(ctx.line_ohm(q["line"])[0])
                checks.append(judge(f"远后备灵敏系数（{q['id']}）", z3 / (zl + kb * zq), k.required("ksen_z3_remote"),
                                    basis=f"Zset3 / (ZL + Kb.max × Z下级)，Kb.max={kb:.3f}"))
        stages.append(dict(stage="距离Ⅲ段", key="Z3", zset_ohm=z3, t_s=t3,
                           formula="Zset3 = Zload.min / (Krel3 × Kss / Kre × cos(φsen − φL))",
                           values=dict(Zload_min_ohm=zload, Krel3=k["krel_z3"], Kss=k["kss"], Kre=k["kre"],
                                       phi_line=phi, phi_load=k["phi_load_deg"]), checks=checks))
    else:
        stages.append(dict(stage="距离Ⅲ段", key="Z3", skipped=True, reason="缺少最大负荷电流", checks=[]))
    for s in stages:
        if not s.get("skipped"):
            s["zset_sec_ohm"] = sec(s["zset_ohm"])
    swing = _swing_block(ctx, p, stages)
    ok = all(c["ok"] for s in stages for c in s.get("checks", []))
    notes = [swing] + [f"零序补偿系数 K = (Z0 − Z1)/(3Z1) = {abs(kn):.3f}∠{math.degrees(cmath.phase(kn)):.1f}°，接地距离共用各段定值",
             f"灵敏角取线路阻抗角 {phi:.1f}°"]
    other, _ = ctx.partner(p["line"])
    if other:
        notes.append(f"与 {other} 有零序互感，接地距离测量阻抗会随平行线电流偏移，Ⅰ段可靠系数宜取小值并按现场整定原则复核")
    if pt_assumed:
        notes.append(f"未给 PT 变比，按 {ctx.buses[p['at']]['un_kv']:g}/0.1 kV 换算二次值")
    return dict(type="distance", name="距离保护", stages=stages, revisions=[revision] if revision else [],
                ok=ok, k0=dict(mag=abs(kn), deg=math.degrees(cmath.phase(kn))), line_angle_deg=phi,
                notes=notes, suggestions=[] if ok else ["距离保护灵敏度不足，复核分支系数或改用纵联保护，保留不通过结论"])


# DL/T 584-2017 7.1.8: zone time above which no swing blocking is used, and the single-source rule.
_SWING_FREE = {"Z1": 0.5, "Z2": 1.0, "Z3": 1.5}


def _swing_block(ctx, p, stages):
    """Mark each zone with whether it should be blocked on power swing, and return a summary line."""
    from .recloser import _double_fed
    kv = ctx.buses[p["at"]]["un_kv"]
    single = not _double_fed(ctx, p)
    for st in stages:
        if st.get("skipped"):
            continue
        if kv <= 35 + 1e-6:
            st["swing_block"], why = False, "35kV 及以下不考虑振荡误动"
        elif single:
            st["swing_block"], why = False, "单侧电源线路不经振荡闭锁"
        elif st["t_s"] > _SWING_FREE[st["key"]]:
            st["swing_block"], why = False, f"动作时间大于 {_SWING_FREE[st['key']]:g} s，不经振荡闭锁"
        else:
            st["swing_block"], why = True, "双侧电源且动作时间较短，经振荡闭锁"
        st["swing_basis"] = why + "（DL/T 584-2017 7.1.8）"
    marks = [f"{st['stage']}{'经' if st['swing_block'] else '不经'}振荡闭锁" for st in stages if not st.get("skipped")]
    return "振荡闭锁：" + "，".join(marks)
