"""Step-by-step hand calculation of a fault, with an independent series-path check on radial feeds."""
from __future__ import annotations

import math

from ..common import check
from ..modeling import equipment
from ..modeling.topology import active
from ..short_circuit.batch import Study


def _c(z):
    re_v = 0.0 if abs(z.real) < 5e-6 else z.real
    im_v = 0.0 if abs(z.imag) < 5e-6 else z.imag
    sign = "+" if im_v >= 0 else "-"
    return f"{re_v:.5f} {sign} j{abs(im_v):.5f}"


def _path(model, mode, target):
    """Series impedance from the single source to target on a radial network, else None."""
    on = active(model, mode)
    feeds = on["sources"] + on["generators"]
    if len(feeds) != 1:
        return None, "电源不止一个，手算采用节点阻抗矩阵的戴维南等值"
    edges = {}
    for x in on["lines"]:
        z = equipment.line(x, {b["id"]: b for b in model["buses"]}, model["base_mva"])["z1"]
        for a, b in ((x["from"], x["to"]), (x["to"], x["from"])):
            edges.setdefault(a, []).append((b, z, f"线路 {x['id']}"))
    for x in on["transformers"]:
        z = equipment.transformer(x, model["base_mva"])["z1"]
        for a, b in ((x["hv"], x["lv"]), (x["lv"], x["hv"])):
            edges.setdefault(a, []).append((b, z, f"变压器 {x['id']}"))
    src = feeds[0]
    zs = (equipment.source(src, mode["source_level"], model["base_mva"])["z1"] if src in on["sources"]
          else equipment.generator(src, model["base_mva"])["z1"])
    # 先遍历电源可达连通分量，保留平行双回多边，仅在可达分量上判定环路。
    reachable = {src["bus"]}
    bfs = [src["bus"]]
    while bfs:
        cur = bfs.pop()
        for nxt, _, _ in edges.get(cur, []):
            if nxt not in reachable:
                reachable.add(nxt)
                bfs.append(nxt)
    if target not in reachable:
        return None, "故障点与电源不连通"
    reach_edges = sum(len(edges.get(u, [])) for u in reachable) // 2
    if reach_edges != len(reachable) - 1:
        return None, "网络含环网，手算采用节点阻抗矩阵的戴维南等值"
    stack, seen = [(src["bus"], zs, [f"电源 {src['id']}"])], set()
    while stack:
        node, z, names = stack.pop()
        if node == target:
            return (z, names), None
        seen.add(node)
        for nxt, zz, name in edges.get(node, []):
            if nxt not in seen:
                stack.append((nxt, z + zz, names + [name]))
    return None, "故障点与电源不连通"


def hand_calc(model, mode_name, bus, prefault_v=1.0):
    study = Study(model, prefault_v=prefault_v)
    mode = study.mode(mode_name)
    check(bus in {b["id"] for b in model["buses"]}, f"未知母线 {bus}")
    net, _ = study.network(mode_name)
    check(bus in net.index, f"母线 {bus} 在 {mode_name} 下不带电")
    base = model["base_mva"]
    kv = net.buses[bus]["kv"]
    ib = equipment.i_base_ka(kv, base)
    z1, z2, z0 = net.zz(1, bus, bus), net.zz(2, bus, bus), net.zz(0, bus, bus)
    steps = [f"取 SB = {base:g} MVA，UB = Uav = {kv:g} kV，IB = SB/(√3·UB) = {ib:.4f} kA，"
             f"ZB = UB²/SB = {kv * kv / base:.3f} Ω。"]
    buses = {b["id"]: b for b in model["buses"]}
    on = active(model, mode)
    for s in on["sources"]:
        z = equipment.source(s, mode["source_level"], base)
        sk = s["sk_max_mva"] if mode["source_level"] == "max" else s["sk_min_mva"]
        x0_txt = f"{abs(z['z0']):.5f}" if z["z0"] is not None else "∞"
        if abs(z["z1"].real) > 1e-12:
            z0_txt = _c(z["z0"]) if z["z0"] is not None else "∞"
            steps.append(f"系统电源 {s['id']}：|Z1| = SB/Sk = {base:g}/{sk:g} = {abs(z['z1']):.5f}"
                         f"（R/X = {s.get('r_x', 0.0):g}，Z1 = {_c(z['z1'])}），Z0 = {z0_txt}。")
        else:
            steps.append(f"系统电源 {s['id']}：X1 = SB/Sk = {base:g}/{sk:g} = {z['z1'].imag:.5f}，"
                         f"X0 = {x0_txt}。")
    for g in on["generators"]:
        z = equipment.generator(g, base)
        steps.append(f"发电机 {g['id']}：X1 = Xd''×SB/SN = {g['xd2']:g}×{base:g}/{g['sn_mva']:g} = {z['z1'].imag:.5f}。")
    for x in on["lines"]:
        z = equipment.line(x, buses, base)
        steps.append(f"线路 {x['id']}：Z1 = (R1 + jX1)/ZB = ({x['r1_ohm']:.3f} + j{x['x1_ohm']:.3f})/"
                     f"{z['zb']:.3f} = {_c(z['z1'])}，Z0 = {_c(z['z0'])}。")
    for t in on["transformers"]:
        z = equipment.transformer(t, base)
        if abs(z["z1"].real) > 1e-12:
            steps.append(f"变压器 {t['id']}：|Z| = Uk%/100 × SB/SN = {t['uk_pct']:g}/100×{base:g}/{t['sn_mva']:g} = "
                         f"{abs(z['z1']):.5f}（Pk = {t.get('pk_kw', 0.0):g} kW，Z1 = {_c(z['z1'])}），接线 {t['vector_group']}。")
        else:
            steps.append(f"变压器 {t['id']}：X = Uk%/100 × SB/SN = {t['uk_pct']:g}/100×{base:g}/{t['sn_mva']:g} = "
                         f"{z['z1'].imag:.5f}，接线 {t['vector_group']}。")
    steps.append(f"由节点阻抗矩阵得故障点戴维南等值：Z1Σ = {_c(z1)}，Z2Σ = {_c(z2)}，"
                 + (f"Z0Σ = {_c(z0)}。" if z0 is not None else "零序网络无接地点（Z0Σ → ∞）。"))
    v = prefault_v
    check(abs(z1) > 1e-12, f"母线 {bus} 正序等值阻抗接近零，无法手算三相短路")
    check(abs(z1 + z2) > 1e-12, f"母线 {bus} 正负序阻抗和接近零，无法手算两相短路")
    i3 = v / abs(z1) * ib
    i2 = math.sqrt(3) * v / abs(z1 + z2) * ib
    rows = [dict(type="3ph", formula="I(3) = E/|Z1Σ| × IB", value_ka=i3),
            dict(type="2ph", formula="I(2) = √3·E/|Z1Σ + Z2Σ| × IB", value_ka=i2)]
    if z0 is not None:
        check(abs(z1 + z2 + z0) > 1e-12, f"母线 {bus} 三序阻抗和接近零，无法手算单相接地短路")
        check(abs(z2 + z0) > 1e-12, f"母线 {bus} 负零序阻抗和接近零，无法手算两相接地短路")
        i1 = 3 * v / abs(z1 + z2 + z0) * ib
        zpar = z2 * z0 / (z2 + z0)
        check(abs(z1 + zpar) > 1e-12, f"母线 {bus} 正序与并联负零序阻抗和接近零，无法手算两相接地短路")
        ia1 = v / (z1 + zpar)
        ia2 = -ia1 * z0 / (z2 + z0)
        ia0 = -ia1 * z2 / (z2 + z0)
        a = complex(-0.5, math.sqrt(3) / 2)
        i11 = max(abs(a * a * ia1 + a * ia2 + ia0), abs(a * ia1 + a * a * ia2 + ia0)) * ib
        rows += [dict(type="1ph", formula="I(1) = 3E/|Z1Σ + Z2Σ + Z0Σ| × IB", value_ka=i1),
                 dict(type="2phg", formula="I(1,1) = |a²·I1 + a·I2 + I0| × IB（I1 = E/(Z1Σ + Z2Σ∥Z0Σ)）",
                      value_ka=i11)]
    for r in rows:
        steps.append(f"{r['formula']} = {r['value_ka']:.4f} kA")
    check_row = None
    found, reason = _path(model, mode, bus)
    if found:
        zp, names = found
        err = abs(zp - z1) / abs(z1)
        check_row = dict(method="辐射网串联阻抗手算", path=names, z_path=_c(zp), z_matrix=_c(z1),
                         relative_error=err, ok=err < 1e-6)
        err_txt = "0.0000%" if err < 1e-12 else (f"{err * 100:.6f}%" if err >= 1e-8 else f"{err:.2e}")
        steps.append(f"独立复核：沿 {' → '.join(names)} 串联求和 Z1 = {_c(zp)}，与矩阵结果相对误差 {err_txt}。")
    else:
        steps.append(f"独立复核：{reason}。")
    return dict(mode=mode_name, bus=bus, kv_base=kv, i_base_ka=ib, z1=_c(z1), z2=_c(z2),
                z0=_c(z0) if z0 is not None else None, currents=rows, steps=steps, path_check=check_row)
