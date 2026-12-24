"""Quasi-steady-state protection operation sequence for a fault: pickup, trip, reclose, acceleration.

This is not an electromagnetic transient simulation. Each step re-solves the
short circuit with the breakers opened so far and applies the settings as
time-graded elements with the operating times from the setting result.
"""
from __future__ import annotations

import cmath
import copy
import math

from ..common import check, number
from ..modeling.equipment import z_base
from ..short_circuit import fault as F
from ..short_circuit.batch import parse_location
from ..short_circuit.sequence import Network, split_line


def _mho(zm, zset, phi):
    if zset <= 0 or zm is None:
        return False
    centre = cmath.rect(zset / 2, math.radians(phi))
    return abs(zm - centre) <= zset / 2


def _measure(net, result, prot, k0, ftype):
    """Phase current, 3I0, forward flag and loop impedance (ohm) at the relay."""
    cx = result["_complex"]
    entry = None
    for bid, item in cx["i"].items():
        if (bid == prot["line"] or bid.split("#")[0] == prot["line"]) and prot["at"] in (item["i"], item["j"]):
            entry = item
            break
    if entry is None:
        return None
    sign = 1 if entry["i"] == prot["at"] else -1
    c0, c1, c2 = (sign * c for c in entry["seq"])
    v0, v1, v2 = cx["v"][prot["at"]]
    ia, ib, ic = F.phases(c0, c1, c2)
    zb = z_base(net.buses[prot["at"]]["kv"], net.base)
    base = entry["base_ka"]
    if ftype in ("1ph", "2phg"):
        denom = c0 + c1 + c2 + k0 * 3 * c0
        zm = (v0 + v1 + v2) / denom * zb if abs(denom) > 1e-9 else None
    else:
        zm = (v1 - v2) / (c1 - c2) * zb if abs(c1 - c2) > 1e-9 else (v1 / c1 * zb if abs(c1) > 1e-9 else None)
    if ftype == "3ph" and abs(c1) > 1e-9:
        zm = v1 / c1 * zb
    forward = (c1 * net_rot(net, prot["at"], result["bus"]).conjugate()).real > 0
    return dict(i_ka=max(abs(ia), abs(ib), abs(ic)) * base, i0_ka=3 * abs(c0) * base, zm=zm, forward=forward)


def net_rot(net, bus, fault_bus):
    return cmath.exp(1j * math.radians(net.shift[bus] - net.shift[fault_bus]))


def _stages(entry):
    out = []
    for kind in ("overcurrent", "zero_sequence", "distance"):
        block = entry.get(kind)
        for s in (block or {}).get("stages", []):
            if not s.get("skipped"):
                out.append((kind, s))
    return out


def _operate(entry, m, k0_phi, ftype, directional):
    best = None
    for kind, s in _stages(entry):
        if kind == "overcurrent":
            hit = m["i_ka"] >= s["iset_ka"]
            if directional and not m["forward"]:
                hit = False
        elif kind == "zero_sequence":
            hit = ftype in ("1ph", "2phg") and m["i0_ka"] >= s["iset_ka"] and m["forward"]
        else:
            hit = m["forward"] and _mho(m["zm"], s["zset_ohm"], k0_phi)
        if hit and (best is None or s["t_s"] < best[1]["t_s"]):
            best = (kind, s)
    return best


def simulate(model, setting_result, events, coeffs):
    check(isinstance(events, list) and 0 < len(events) <= 200, "events 须为 1 至 200 个故障事件")
    entries = {e["id"]: e for e in setting_result["settings"]}
    prots = {p["id"]: p for p in model["protections"]}
    modes = {m["name"]: m for m in model["modes"]}
    tb = coeffs["t_breaker"]
    out = []
    for n, ev in enumerate(events, 1):
        check(isinstance(ev, dict), "每个事件须为对象")
        mode = modes.get(ev.get("mode") or model["modes"][0]["name"])
        check(mode is not None, f"事件 {n} 的运行方式不存在")
        ftype = F.kind(ev.get("type", "3ph"))
        zf = number(ev.get("zf_ohm", 0.0))
        permanent = bool(ev.get("permanent", True))
        bus, line, frac = parse_location(model, ev.get("location"))
        work, node = (split_line(model, line, frac) if bus is None else (copy.deepcopy(model), bus))
        state = dict(mode, open_ends=[], out=list(mode["out"]))
        seq, t_now, cleared, opened_by = [], 0.0, None, []
        reclosed = False
        for _ in range(12):
            net = Network(work, state)
            r = None
            if node in net.index:
                r = F.solve(net, node, ftype, zf_ohm=zf, prefault_v=coeffs["prefault_v"], keep_complex=True)
            if r is None or r["fault_ka"] < 1e-4:
                if cleared is None:
                    cleared = t_now
                arc = [entries[pid]["recloser"] for pid in opened_by if entries[pid].get("recloser")]
                if not arc or reclosed:
                    break
                t_now += max(a["stages"][0]["t_s"] for a in arc)
                reclosed = True
                state["open_ends"] = []
                seq.append(dict(t_s=round(t_now, 3), event="重合闸", protection=",".join(opened_by)))
                if not permanent:
                    seq.append(dict(t_s=round(t_now, 3), event="瞬时故障已消失，重合成功"))
                    break
                continue
            candidates = []
            for pid, entry in entries.items():
                p = prots[pid]
                if not p.get("line") or [p["line"], p["at"]] in state["open_ends"] or p["line"] in state["out"]:
                    continue
                dist = entry.get("distance") or {}
                k0 = cmath.rect(dist.get("k0", {}).get("mag", 0.0), math.radians(dist.get("k0", {}).get("deg", 0.0)))
                m = _measure(net, r, p, k0, ftype)
                if m is None:
                    continue
                directional = bool(entry.get("directional") and any(d["needs_direction"] for d in entry["directional"]))
                hit = _operate(entry, m, dist.get("line_angle_deg", 75.0), ftype, directional)
                if reclosed and hit and pid in opened_by:
                    hit = (hit[0], dict(hit[1], t_s=coeffs["t_accel"], stage=hit[1]["stage"] + "（后加速）"))
                if hit:
                    candidates.append((hit[1]["t_s"], pid, hit, m))
            for pid, entry in entries.items():
                p = prots[pid]
                if p.get("transformer") and entry.get("transformer") and p["transformer"] not in state["out"]:
                    i_hv = next((b["imax_ka"] for b in r["branches"] if b["id"] == p["transformer"]), 0.0)
                    bak = next((s for s in entry["transformer"]["stages"] if s["key"] == "TBAK"), None)
                    if bak and i_hv >= bak["iset_ka"]:
                        candidates.append((bak["t_s"], pid, ("transformer", bak), dict(i_ka=i_hv)))
            if not candidates:
                seq.append(dict(t_s=round(t_now, 3), event="无保护动作，故障未切除", fault_ka=round(r["fault_ka"], 4)))
                break
            t_op = min(c[0] for c in candidates)
            for _, pid, (kind, st), m in sorted((c for c in candidates if abs(c[0] - t_op) < 1e-9), key=lambda c: c[1]):
                p = prots[pid]
                seq.append(dict(t_s=round(t_now + t_op + tb, 3), event="跳闸", protection=pid,
                                element=p.get("line") or p.get("transformer"), stage=st["stage"], kind=kind,
                                current_ka=round(m["i_ka"], 4)))
                if p.get("line"):
                    state["open_ends"].append([p["line"], p["at"]])
                    if pid not in opened_by:
                        opened_by.append(pid)
                else:
                    state["out"].append(p["transformer"])
            t_now += t_op + tb
            if reclosed:
                cleared = t_now
        faulted = line
        tripped = sorted({s.get("element") for s in seq if s.get("event") == "跳闸"})
        selective = faulted is None or tripped == [faulted] or set(tripped) <= {faulted}
        out.append(dict(event=n, mode=mode["name"], location=str(ev.get("location")), type=ftype, zf_ohm=zf,
                        permanent=permanent, sequence=seq, cleared_s=round(cleared, 3) if cleared is not None else
                        (seq[-1]["t_s"] if seq else None), tripped=tripped, selective=bool(selective),
                        note="准稳态动作时序，不含电磁暂态、CT 饱和和断路器失灵"))
    return dict(source="simulation-python", events=out, ok=all(e["selective"] for e in out))
