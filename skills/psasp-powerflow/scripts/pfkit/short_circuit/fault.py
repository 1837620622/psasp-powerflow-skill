"""Symmetrical-component fault solution at one bus of a sequence network."""
from __future__ import annotations

import cmath
import math

from ..common import Problem, check, number
from ..modeling.equipment import i_base_ka
from .sequence import EPS

A = cmath.exp(2j * math.pi / 3)
TYPES = {
    "3ph": "三相短路", "2ph": "两相短路", "1ph": "单相接地", "2phg": "两相接地",
}
ALIASES = {"k3": "3ph", "k2": "2ph", "k1": "1ph", "k11": "2phg", "三相": "3ph", "两相": "2ph",
           "单相": "1ph", "单相接地": "1ph", "两相接地": "2phg", "三相短路": "3ph", "两相短路": "2ph"}


def kind(value):
    text = str(value).strip().casefold()
    text = ALIASES.get(text, text)
    check(text in TYPES, f"故障类型应为 {sorted(TYPES)}")
    return text


def prefault_voltage(value):
    try:
        v = number(value)
    except ValueError as exc:
        raise Problem("prefault_v 必须是有限数值") from exc
    check(v > 0, "prefault_v 必须为正")
    return v


def fault_resistance(value):
    try:
        zf = number(value)
    except ValueError as exc:
        raise Problem("zf_ohm 必须是有限数值") from exc
    check(zf >= 0, "zf_ohm 不能为负")
    return zf


def phases(i0, i1, i2):
    return (i0 + i1 + i2, i0 + A * A * i1 + A * i2, i0 + A * i1 + A * A * i2)


def _safe_div(num, denom, label):
    check(abs(denom) > EPS, f"{label}阻抗近似为零，无法求取短路电流")
    return num / denom


def _par(a, b):
    if a is None:
        return b
    if b is None:
        return a
    check(abs(a + b) > EPS, "并联序阻抗发生串联谐振或近似为零")
    return a * b / (a + b)


def sequence_currents(ftype, z1, z2, z0, zf, v):
    """Return (I1, I2, I0) at the fault point, phase a (or b-c for 2ph) as reference."""
    if ftype == "3ph":
        return _safe_div(v, z1 + zf, "三相短路"), 0j, 0j
    if ftype == "2ph":
        i1 = _safe_div(v, z1 + z2 + zf, "两相短路")
        return i1, -i1, 0j
    if ftype == "1ph":
        if z0 is None:
            return 0j, 0j, 0j
        i = _safe_div(v, z1 + z2 + z0 + 3 * zf, "单相接地")
        return i, i, i
    z0f = None if z0 is None else z0 + 3 * zf
    i1 = _safe_div(v, z1 + _par(z2, z0f), "两相接地")
    if z0f is None:
        return i1, -i1, 0j
    i2 = _safe_div(-i1 * z0f, z2 + z0f, "两相接地负序")
    i0 = _safe_div(-i1 * z2, z2 + z0f, "两相接地零序")
    return i1, i2, i0


def _polar(c):
    return dict(mag=abs(c), deg=math.degrees(cmath.phase(c)) if abs(c) > 1e-12 else 0.0)


def solve(net, bus, ftype, *, zf_ohm=0.0, prefault_v=1.0, observe=None, keep_complex=False):
    """Fault at bus. observe: branch ids whose currents are reported (all when None).

    The complex seq and transformer j_seq currents both point from i to j.
    Each terminal uses its own base and phase frame. direction_i_to_j is None
    when the positive-sequence current projection cannot resolve a sign.
    """
    ftype = kind(ftype)
    check(isinstance(keep_complex, bool), "keep_complex 必须为布尔值")
    prefault_v = prefault_voltage(prefault_v)
    zf_ohm = fault_resistance(zf_ohm)
    check(bus in net.index, f"母线 {bus} 在当前运行方式下不带电或不存在")
    kv = net.buses[bus]["kv"]
    zf = complex(zf_ohm, 0) / (kv * kv / net.base)
    z1, z2 = net.zz(1, bus, bus), net.zz(2, bus, bus)
    z0 = net.zz(0, bus, bus)
    v = complex(prefault_v, 0)
    i1, i2, i0 = sequence_currents(ftype, z1, z2, z0, zf, v)
    ib = i_base_ka(kv, net.base)
    ia, ib_, ic = phases(i0, i1, i2)
    fault_ka = max(abs(ia), abs(ib_), abs(ic)) * ib

    def rot(name):
        return cmath.exp(1j * math.radians(net.shift[name] - net.shift[bus]))

    def seq_v(name):
        """Sequence voltages with the transformer phase shift between name and the fault bus."""
        k = net.index[name]
        f = net.index[bus]
        r = rot(name)
        v1 = (v - net.z[1][k][f] * i1) * r
        v2 = (-net.z[2][k][f] * i2) / r
        zkf = net.z[0][k][f]
        v0 = 0j if zkf is None else -zkf * i0
        return v0, v1, v2

    voltages = {}
    for name in net.order:
        if net.buses[name].get("temporary") and name != bus:
            continue
        v0, v1, v2 = seq_v(name)
        pa, pb, pc = phases(v0, v1, v2)
        voltages[name] = dict(v1=abs(v1), v2=abs(v2), v0=abs(v0),
                              va=abs(pa), vb=abs(pb), vc=abs(pc), kv_base=net.buses[name]["kv"])
    cache = {}

    def vseq(name):
        if name not in cache:
            cache[name] = seq_v(name)
        return cache[name]

    def zero(br, vi, vj):
        coupled = net.zero_current(br["id"], lambda name: vseq(name)[0]) if br["kind"] == "line" else None
        if coupled is not None:
            return coupled
        if br.get("z0") is None:
            return 0j
        return _safe_div(vi[0] - vj[0], br["z0"], f"支路 {br['id']} 零序")

    branches = []
    complex_i = {}
    for br in net.branches:
        observed = observe is None or br["id"] in observe or br["id"].split("#")[0] in observe
        if not (observed or keep_complex):
            continue
        vi, vj = vseq(br["i"]), vseq(br["j"])
        # Series currents in the i-side frame: undo the j-side rotation across a transformer.
        q = rot(br["i"]) / rot(br["j"])
        c1 = _safe_div(vi[1] - vj[1] * q, br["z1"], f"支路 {br['id']} 正序")
        c2 = _safe_div(vi[2] - vj[2] / q, br["z2"], f"支路 {br['id']} 负序")
        c0 = zero(br, vi, vj)
        base_i = i_base_ka(net.buses[br["i"]]["kv"], net.base)
        extra = {}
        if br["kind"] == "transformer":
            base_j = i_base_ka(net.buses[br["j"]]["kv"], net.base)
            # A series zero sequence passes through both grounded windings.
            # A shunt belongs only to the grounded terminal. At j the bus-to-
            # ground shunt current is opposite to our common i -> j reference.
            j0, j1, j2 = c0, c1 / q, c2 * q
            if br.get("z0_shunt") is not None:
                if br["zero_path"] == "hv-shunt":
                    c0 = _safe_div(vi[0], br["z0_shunt"], f"变压器 {br['id']} 高压侧零序支路")
                    extra.update(neutral_3i0_ka=3 * abs(c0) * base_i, neutral_side=br["i"])
                else:
                    j0 = _safe_div(-vj[0], br["z0_shunt"], f"变压器 {br['id']} 低压侧零序支路")
                    extra.update(neutral_3i0_ka=3 * abs(j0) * base_j, neutral_side=br["j"])
            ja, jb, jc = phases(j0, j1, j2)
            extra.update(j_i0_ka=abs(j0) * base_j, j_i1_ka=abs(j1) * base_j, j_i2_ka=abs(j2) * base_j,
                         j_i3i0_ka=3 * abs(j0) * base_j,
                         j_ia_ka=abs(ja) * base_j, j_ib_ka=abs(jb) * base_j, j_ic_ka=abs(jc) * base_j,
                         j_imax_ka=max(abs(ja), abs(jb), abs(jc)) * base_j, j_base_ka=base_j)
        if keep_complex:
            item = dict(i=br["i"], j=br["j"], seq=(c0, c1, c2), base_ka=base_i)
            if br["kind"] == "transformer":
                item.update(j_seq=(j0, j1, j2), j_base_ka=base_j)
            complex_i[br["id"]] = item
        if not observed:
            continue
        pa, pb, pc = phases(c0, c1, c2)
        projection = (c1 * rot(br["i"]).conjugate()).real
        direction = projection > 0 if abs(projection) > EPS * max(1.0, abs(c1)) else None
        branches.append(dict(id=br["id"], kind=br["kind"], i=br["i"], j=br["j"],
                             i1_ka=abs(c1) * base_i, i2_ka=abs(c2) * base_i, i0_ka=abs(c0) * base_i,
                             ia_ka=abs(pa) * base_i, ib_ka=abs(pb) * base_i, ic_ka=abs(pc) * base_i,
                             i3i0_ka=3 * abs(c0) * base_i,
                             imax_ka=max(abs(pa), abs(pb), abs(pc)) * base_i,
                             direction_i_to_j=direction,
                             base_ka=base_i, **extra))
    if keep_complex:
        keep = dict(v={name: vseq(name) for name in net.order}, i=complex_i)
    else:
        keep = None
    return dict(bus=bus, type=ftype, type_name=TYPES[ftype], zf_ohm=zf_ohm, kv_base=kv, _complex=keep,
                z1_pu=_polar(z1), z2_pu=_polar(z2), z0_pu=_polar(z0) if z0 is not None else None,
                i1_ka=abs(i1) * ib, i2_ka=abs(i2) * ib, i0_ka=abs(i0) * ib, i3i0_ka=3 * abs(i0) * ib,
                ia_ka=abs(ia) * ib, ib_ka=abs(ib_) * ib, ic_ka=abs(ic) * ib, fault_ka=fault_ka,
                sk_mva=math.sqrt(3) * kv * fault_ka if ftype == "3ph" else None,
                base_ka=ib, voltages=voltages, branches=branches,
                zero_path=z0 is not None)


def branch(result, branch_id):
    for br in result["branches"]:
        if br["id"] == branch_id:
            return br
    check(False, f"故障结果中没有支路 {branch_id}")
    return None


def through(result, branch_id, at):
    """Phase current maximum and 3I0 flowing through branch at bus 'at' (split parts merged)."""
    parts = [b for b in result["branches"] if b["id"] == branch_id or b["id"].split("#")[0] == branch_id]
    check(parts, f"故障结果中没有支路 {branch_id}")
    for b in parts:
        if at in (b["i"], b["j"]):
            return b
    return parts[0]
