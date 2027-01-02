"""Three-zone phase and ground distance protection with infeed (branch) coefficients."""
from __future__ import annotations

import cmath
import math

from ..short_circuit.batch import parse_location
from ..verification.sensitivity import judge
from . import simulation
from .context import NoAvailableFault


def _is_forward_3ph(ctx, p, r):
    """检查三相故障在保护 p 安装处是否为正方向电流（兼容纯电抗网）。"""
    bus, line, frac = parse_location(ctx.model, r["location"])
    net, _ = ctx.study.network(r["mode"], line, frac) if bus is None else ctx.study.network(r["mode"])
    phi = math.degrees(cmath.phase(ctx.line_ohm(p["line"])[0]))
    m = simulation._measure(net, r, p, 0j, "3ph", phi)
    return bool(m and m["forward"])


def _kb(ctx, p, q, frac, kind):
    """Branch coefficient I(q)/I(p) for a three-phase fault at frac of the downstream line q."""
    loc = ctx.along(q, frac)
    label = f"{p['id']}→{q['id']} 分支系数 {'最小' if kind == 'min' else '最大'}"

    def forward_ratio(r):
        ip = ctx.through(p, r)
        if ip <= 1e-9 or not _is_forward_3ph(ctx, p, r) or not _is_forward_3ph(ctx, q, r):
            return None
        return ctx.through(q, r) / ip

    try:
        return ctx.extreme(forward_ratio, [loc], ["3ph"], mode_kind=kind, elements=[p["line"], q["line"]],
                           label=label, keep_complex=True)
    except NoAvailableFault:
        def raw_ratio(r):
            ip = ctx.through(p, r)
            return ctx.through(q, r) / ip if ip > 1e-9 else None
        return ctx.extreme(raw_ratio, [loc], ["3ph"], mode_kind=kind, elements=[p["line"], q["line"]], label=label)


def _transformer_limits(ctx, p, path, zl):
    tr = path.transformer
    label = f"{p['id']}→{tr['id']} {path.label} {path.bus} 分支系数"

    def forward_ratio(r):
        ip = ctx.through(p, r)
        if ip <= 1e-9 or not _is_forward_3ph(ctx, p, r):
            return None
        return ctx.tr_side(tr, r, path.side) / ip

    zt = ctx.tr_ohm(dict(tr, uk_pct=path.uk), path.side)
    try:
        kb, loc = ctx.extreme(forward_ratio, [path.bus], ["3ph"], mode_kind="min", elements=path.elements,
                              label=label, keep_complex=True)
    except NoAvailableFault:
        def raw_ratio(r):
            ip = ctx.through(p, r)
            return ctx.tr_side(tr, r, path.side) / ip if ip > 1e-9 else None
        kb, loc = ctx.extreme(raw_ratio, [path.bus], ["3ph"], mode_kind="min", elements=path.elements, label=label)
    factor = ctx.k["krel_z2_transformer"]
    bound = zl + kb * zt
    values = dict(Krel2=factor, Kb_min=kb, Zt_ohm=zt)
    detail = f"Kb.min={kb:.3f}"
    formula = "Zset2 = Krel2T × (ZL + Kb.min × Zt)"
    # A third winding can supply the fault without passing the relay. Check
    # V1/I1 at this terminal against the actual mho circle in each common mode.
    phi = cmath.phase(ctx.line_ohm(p["line"])[0])
    for mode in ctx.modes_with(path.elements):
        if not ctx.study.energized(mode, path.bus):
            continue
        net, _ = ctx.study.network(mode)
        fault = ctx.fault(mode, path.bus, "3ph", keep_complex=True)
        m = simulation._measure(net, fault, p, 0j, "3ph", math.degrees(phi))
        if not m or not m["forward"] or not m["zm"] or m["i_ka"] < simulation.PICKUP_KA:
            continue
        z = m["zm"][0]
        projection = (z * cmath.rect(1, -phi)).real
        if projection > 0 and abs(z)**2 / projection < bound:
            bound = abs(z)**2 / projection
            loc = dict(mode=mode, location=path.bus, type="3ph")
            values.update(Zm_limit_ohm=bound, R_ohm=z.real, X_ohm=z.imag)
            detail = f"{mode} 三相故障测量阻抗圆边界 {bound:.6g} Ω"
            formula = "Zset2 = Krel2T × |Zm|² / Re(Zm × exp(−jφ))"
    return dict(zset_ohm=factor * bound, partner=path.partner, partner_stage="LV",
                reference_where=loc, t_s=ctx.k["t_i1"],
                basis=f"躲变压器 {tr['id']} {path.label} {path.bus}（{detail}，Krel={factor:g}）",
                formula=formula, values=values)


def _zone_two(ctx, p, down, zl):
    k = ctx.k
    need = k.required("ksen_z2", ctx.length(p))
    missing = ctx.missing_feeders(p, down, "distance")
    if missing:
        return dict(stage="距离Ⅱ段", key="Z2", skipped=True, status="INCOMPLETE", checks=[],
                    reason=f"线路 {'、'.join(missing)} 缺少可用下级距离Ⅰ段，配合未完成"), None
    lines, fixed = [], []
    for q in ctx.downstream(p):
        res = down.get(q["id"], {}).get("distance")
        if q.get("line") and res:
            lines.append((q, res["stages"]))
    for path in ctx.transformer_paths(p):
        try:
            fixed.append(_transformer_limits(ctx, p, path, zl))
        except NoAvailableFault:
            continue

    def pick(changed):
        candidates = list(fixed)
        for q, stages in lines:
            revised = changed and len(stages) > 1 and not stages[1].get("skipped") and "zset_ohm" in stages[1]
            n = 2 if revised else 1
            if len(stages) < n or stages[n - 1].get("skipped") or "zset_ohm" not in stages[n - 1]:
                continue
            ref = stages[n - 1]
            zq = ref["zset_ohm"]
            frac = 0.99 if revised else min(zq / abs(ctx.line_ohm(q["line"])[0]), 0.99)
            try:
                kb, loc = _kb(ctx, p, q, frac, "min")
            except NoAvailableFault:
                continue
            label = "Ⅱ" if revised else "Ⅰ"
            candidates.append(dict(zset_ohm=k["krel_z2"] * (zl + kb * zq), partner=q["id"],
                                   partner_stage=f"Z{n}", t_s=ref["t_s"], reference_where=loc,
                                   basis=f"与下级 {q['id']} 距离{label}段配合（Kb.min={kb:.3f}）",
                                   formula=f"Zset2 = Krel2 × (ZL + Kb.min × Zset{n}(下级))",
                                   values=dict(Krel2=k["krel_z2"], Kb_min=kb, Zref_ohm=zq)))
        if not candidates:
            candidates.append(dict(zset_ohm=need * zl, partner=None, partner_stage=None, t_s=k["t_i1"],
                                   reference_where=None, basis="无下级保护，按本线末端灵敏系数整定",
                                   formula="Zset2 = Ksen × ZL", values=dict(Kb_min=None)))
        item = min(candidates, key=lambda x: x["zset_ohm"])
        slow = max(candidates, key=lambda x: x["t_s"])
        result = dict(item, stage="距离Ⅱ段", key="Z2", t_s=slow["t_s"] + k["dt"], time_partner=slow["partner"],
                      line_stage="Z2" if changed else "Z1", where=item["reference_where"],
                      values=dict(item["values"], ZL_ohm=zl, Ksen_required=need),
                      checks=[judge("灵敏系数", item["zset_ohm"] / zl, need, basis="Klm = Zset2 / ZL")])
        if changed:
            result["basis"] = ("改" if item["partner_stage"] == "Z2" else "改与下级距离Ⅱ段配合，") + item["basis"]
            result["formula"] += "，t2 = max(t配合段) + Δt"
        return result

    stage = pick(False)
    if lines and not stage["checks"][0]["ok"]:
        alt = pick(True)
        if alt["zset_ohm"] > stage["zset_ohm"]:
            def record(s):
                return dict(zset_ohm=s["zset_ohm"], t_s=s["t_s"], ksen=s["zset_ohm"] / zl)
            return alt, dict(stage="距离Ⅱ段", before=record(stage), after=record(alt),
                             reason="与下级Ⅰ段配合时灵敏度不足，改与下级Ⅱ段配合")
    return stage, None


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
    s2, revision = _zone_two(ctx, p, down, zl)
    t2 = s2.get("t_s", k["t_i1"] + k["dt"])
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
                    active_t = [s.get("t2_s", s.get("t_s", 0.0)) for s in res["stages"] if not s.get("skipped")]
                    if active_t:
                        t_down.append(max(active_t))
        t3 = max([t2] + t_down) + k["dt"]
        checks = [judge("近后备灵敏系数", z3 / zl if zl > 0 else 0.0, k.required("ksen_z3_near"), basis="Zset3 / ZL")]
        for q in ctx.downstream(p):
            if q.get("line"):
                try:
                    kb, _ = _kb(ctx, p, q, 0.99, "max")
                except NoAvailableFault:
                    continue
                zq = abs(ctx.line_ohm(q["line"])[0])
                denom = zl + kb * zq
                checks.append(judge(f"远后备灵敏系数（{q['id']}）", z3 / denom if denom > 0 else 0.0,
                                    k.required("ksen_z3_remote"),
                                    basis=f"Zset3 / (ZL + Kb.max × Z下级)，Kb.max={kb:.3f}"))
        stages.append(dict(stage="距离Ⅲ段", key="Z3", zset_ohm=z3, t_s=t3,
                           formula="Zset3 = Zload.min / (Krel3 × Kss / Kre × cos(φsen − φL))",
                           values=dict(Zload_min_ohm=zload, Krel3=k["krel_z3"], Kss=k["kss"], Kre=k["kre"],
                                       phi_line=phi, phi_load=k["phi_load_deg"], Un_kv=un, IL_max_a=il), checks=checks))
    else:
        stages.append(dict(stage="距离Ⅲ段", key="Z3", skipped=True, reason="缺少最大负荷电流", checks=[]))
    for s in stages:
        if not s.get("skipped"):
            s["zset_sec_ohm"] = sec(s["zset_ohm"])
    swing = _swing_block(ctx, p, stages)
    gap = ctx.backup_gap(p)
    if gap:
        stages[2]["incomplete"] = gap
    ok = not gap and not s2.get("skipped") and all(c["ok"] for s in stages for c in s.get("checks", []))
    notes = [swing] + [f"零序补偿系数 K = (Z0 − Z1)/(3Z1) = {abs(kn):.3f}∠{math.degrees(cmath.phase(kn)):.1f}°，接地距离共用各段定值",
             f"灵敏角取线路阻抗角 {phi:.1f}°"]
    other, _ = ctx.partner(p["line"])
    if other:
        notes.append(f"与 {other} 有零序互感，接地距离测量阻抗会随平行线电流偏移，Ⅰ段可靠系数宜取小值并按现场整定原则复核")
    if pt_assumed:
        notes.append(f"未给 PT 变比，按 {ctx.buses[p['at']]['un_kv']:g}/0.1 kV 换算二次值")
    suggestions = [reason for reason in (gap, s2.get("reason")) if reason]
    if not ok and not suggestions:
        suggestions.append("距离保护灵敏度不足，复核分支系数或改用纵联保护，保留不通过结论")
    return dict(type="distance", name="距离保护", stages=stages, revisions=[revision] if revision else [],
                ok=ok, pt_ratio=pt, pt_assumed=pt_assumed, k0=dict(mag=abs(kn), deg=math.degrees(cmath.phase(kn))), line_angle_deg=phi,
                notes=notes, suggestions=suggestions)


# DL/T 584-2017 7.1.8: zone time above which no swing blocking is used, and the single-source rule.
_SWING_FREE = {"Z1": 0.5, "Z2": 1.0, "Z3": 1.5}


def _swing_block(ctx, p, stages):
    """Mark each zone with whether it should be blocked on power swing, and return a summary line."""
    from .recloser import double_fed
    kv = ctx.buses[p["at"]]["un_kv"]
    single = not double_fed(ctx, p)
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
