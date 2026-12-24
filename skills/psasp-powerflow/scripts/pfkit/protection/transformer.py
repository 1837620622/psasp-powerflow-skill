"""Two- and three-winding transformer protection: differential, composite-voltage overcurrent, neutral."""
from __future__ import annotations

from ..verification.sensitivity import judge
from .context import NoAvailableFault


def setting(ctx, p, down):
    k = ctx.k
    tr = ctx.transformers[p["transformer"]]
    ie_hv, ie_lv = ctx.i_rated(tr, "hv"), ctx.i_rated(tr, "lv")
    ct_hv = tr["ct_hv"]["ratio"] if tr.get("ct_hv") else None
    ct_lv = tr["ct_lv"]["ratio"] if tr.get("ct_lv") else None
    sec_hv = ie_hv * 1000 / ct_hv if ct_hv else None
    sec_lv = ie_lv * 1000 / ct_lv if ct_lv else None
    balance = round(sec_hv / sec_lv, 4) if sec_hv and sec_lv else None
    far = ctx.far_buses(tr)
    sides = "中、低压侧" if tr.get("mv") else "低压侧"
    ik2_lv, w = ctx.extreme(lambda r: ctx.tr_side(tr, r, "hv"), far, ["2ph"], mode_kind="min",
                            elements=[tr["id"]], label=f"{p['id']} {sides}两相短路最小电流（高压侧）")
    ik3_lv, w3 = ctx.extreme(lambda r: ctx.tr_side(tr, r, "hv"), far, ["3ph"], mode_kind="max",
                            elements=[tr["id"]], label=f"{p['id']} {sides}三相短路最大电流（高压侧）")
    side2 = "中压侧" if w["location"] == tr.get("mv") else "低压侧"
    side3 = "中压侧" if w3["location"] == tr.get("mv") else "低压侧"
    iop = k["idiff_min_ie"] * ie_hv
    diff = dict(stage="纵差保护", key="DIFF", iset_ka=iop, iset_ie=k["idiff_min_ie"], t_s=0.0,
                slope=k["idiff_slope"], fast_ie=k["idiff_fast_ie"], inrush_2nd=k["inrush_2nd"],
                formula="Iop.min = Kmin × Ie；差动速断 = Kfast × Ie", basis="按躲正常不平衡电流及区外故障整定",
                values=dict(Ie_hv_a=ie_hv * 1000, Ie_lv_a=ie_lv * 1000, Ie_hv_sec=sec_hv, Ie_lv_sec=sec_lv,
                            balance=balance, Ik2_min_ka=ik2_lv, Ik3_lv_max_ka=ik3_lv), where=w, where_3ph=w3,
                checks=[judge("差动灵敏系数", ik2_lv / iop, k.required("ksen_diff"),
                              basis=f"{side2}出口最小两相短路（折算至高压侧）/ 最小动作电流"),
                        dict(name="速断躲区外最大短路", value=round(k["idiff_fast_ie"] * ie_hv / ik3_lv, 3),
                             required="参考", ok=True, basis=f"速断倍数×Ie 与{side3}三相短路比值，仅供复核励磁涌流取值")])
    t_down = [p["t_downstream"]] if p.get("t_downstream") is not None else []
    for q in ctx.downstream(p):
        for key in ("overcurrent", "distance"):
            res = down.get(q["id"], {}).get(key)
            if res:
                t_down.append(max(s.get("t_s", 0) for s in res["stages"] if not s.get("skipped")))
    t1 = (max(t_down) if t_down else 0.5) + k["dt"]
    iset = k["krel_tbak"] / k["kre"] * ie_hv
    backup = dict(stage="复压过流", key="TBAK", iset_ka=iset, t_s=t1, t2_s=t1 + k["dt"], where=w,
                  u_low_kv=k["u_low_pu"] * ctx.buses[tr["hv"]]["un_kv"],
                  u2_kv=k["u2_pu"] * ctx.buses[tr["hv"]]["un_kv"] / 3 ** 0.5,
                  formula="Iset = Krel / Kre × Ie；U< = Ku × Un；U2 = Ku2 × Un/√3",
                  basis="t1 跳低压侧断路器，t2 = t1 + Δt 跳各侧", values=dict(Krel=k["krel_tbak"], Kre=k["kre"]),
                  checks=[judge("近后备灵敏系数", ik2_lv / iset, k.required("ksen_tbak_near"),
                                basis=f"{side2}母线最小两相短路")])
    for q in ctx.downstream(p):
        if q.get("line"):
            try:
                rem, _ = ctx.extreme(lambda r: ctx.tr_side(tr, r, "hv"), [ctx.along(q, 1.0)], ["2ph"],
                                     mode_kind="min", elements=[tr["id"], q["line"]],
                                     label=f"{p['id']} 远后备 {q['id']}")
            except NoAvailableFault:
                continue
            backup["checks"].append(judge(f"远后备灵敏系数（{q['id']}）", rem / iset,
                                          k.required("ksen_tbak_remote"), basis=f"{sides}出线末端两相短路"))
    stages = [diff, backup]
    if tr["hv_winding"] in ("YN", "ZN"):
        if tr["hv_neutral"] == "open":
            stages.append(dict(stage="间隙保护", key="GAP", iset_ka=0.1, u0_v=180.0, t_s=0.5,
                               formula="间隙零序电流 100 A（一次），零序电压 180 V（开口三角）",
                               basis="中性点经间隙接地，取值须按设备和调度原则核对", checks=[]))
        else:
            lines = [q for q in ctx.model["protections"] if q.get("line") and q["at"] == tr["hv"]]
            partners = [down.get(q["id"], {}).get("zero_sequence") for q in lines]
            partners = [r for r in partners if r and r.get("stages")]
            if partners:
                i02_max = max(r["stages"][1]["iset_ka"] for r in partners)
                i0 = i02_max * k["krel_0_2"]
                t0 = max(r["stages"][1]["t_s"] for r in partners) + k["dt"]
                stages.append(dict(stage="中性点零序过流", key="T0", iset_ka=i0, t_s=t0,
                                   values=dict(I02_max_ka=i02_max),
                                   formula="I0 = Krel02 × I02(出线最大)", basis="与高压侧出线零序Ⅱ段配合", checks=[]))
    for s in stages:
        s["iset_a"] = s["iset_ka"] * 1000
        s["iset_sec_a"] = round(s["iset_a"] / ct_hv, 3) if ct_hv else None
    ok = all(c["ok"] for s in stages for c in s["checks"])
    notes = [f"高压侧额定电流 {ie_hv * 1000:.1f} A，低压侧 {ie_lv * 1000:.1f} A",
             "差动比率制动、二次谐波制动按装置说明书核对，CT 接线由装置软件补偿"]
    if tr.get("mv"):
        notes.insert(1, f"三绕组变压器中压侧额定电流 {ctx.i_rated(tr, 'mv') * 1000:.1f} A，"
                        f"差动和后备灵敏度按{side2} {w['location']} 最小两相短路电流校验，"
                        f"速断参考值按{side3} {w3['location']} 最大三相短路电流计算")
    return dict(type="transformer", name="变压器保护", stages=stages, revisions=[], ok=ok,
                ct_hv=(tr.get("ct_hv") or {}).get("text"), notes=notes,
                suggestions=[] if ok else ["变压器后备灵敏度不足，可降低复压过流定值或增设低压侧后备，保留不通过结论"])
