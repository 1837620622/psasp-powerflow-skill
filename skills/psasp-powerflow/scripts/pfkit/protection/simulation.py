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
from ..modeling.topology import active
from ..short_circuit import fault as F
from ..short_circuit.batch import parse_location
from ..short_circuit.sequence import Network, split_line


# A relay that carries less than this (kA) does not start, so a relay with no source behind it,
# whose impedance would read near zero for a bus fault, does not trip.
PICKUP_KA = 0.01
MAX_ACTIONS = 12


def _mho(zm, zset, phi):
    """Any measured loop inside the mho circle through the origin along the line angle."""
    if zset <= 0 or not zm:
        return False
    centre = cmath.rect(zset / 2, math.radians(phi))
    return any(abs(z - centre) <= zset / 2 for z in zm)


def _measure(net, result, prot, k0, ftype, phi=75.0):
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
    va, vb, vc = F.phases(v0, v1, v2)
    comp = k0 * 3 * c0

    def loop(v, c):
        return v / c * zb if abs(c) > 1e-9 else None
    # Loop impedances a distance relay measures for this fault type (faulted loops only).
    if ftype == "1ph":
        zm = [loop(va, ia + comp)]
    elif ftype == "2ph":
        zm = [loop(v1 - v2, c1 - c2)]
    elif ftype == "2phg":
        zm = [loop(v1 - v2, c1 - c2), loop(vb, ib + comp), loop(vc, ic + comp)]
    else:
        zm = [loop(v1, c1)]
    zm = [z for z in zm if z is not None] or None
    # Direction from the sequence quantities at the relay: for a forward fault -V/I lies near the
    # impedance angle behind the relay. Balanced faults use I1 against the pre-fault voltage.
    turn = cmath.exp(-1j * math.radians(phi))

    def ahead(v, c):
        return ((-v / c) * turn).real > 0 if abs(c) > 1e-9 else None
    zero_forward = ahead(v0, c0)
    if ftype == "3ph":
        forward = (c1 * net_rot(net, prot["at"], result["bus"]).conjugate() / turn).real > 0
    elif abs(c2) >= abs(c0):
        forward = ahead(v2, c2)
    else:
        forward = zero_forward
    return dict(i_ka=max(abs(ia), abs(ib), abs(ic)) * base, i0_ka=3 * abs(c0) * base, zm=zm,
                forward=bool(forward), zero_forward=bool(zero_forward))


def _incident(model, bus):
    out = {x["id"] for x in model["lines"] if bus in (x["from"], x["to"])}
    out |= {x["id"] for x in model["transformers"] if not x.get("parent") and bus in (x["hv"], x["lv"])}
    out |= {t["id"] for t in model.get("transformers3", []) if bus in (t["hv"], t["mv"], t["lv"])}
    return out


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
            hit = ftype in ("1ph", "2phg") and m["i0_ka"] >= s["iset_ka"] and m["zero_forward"]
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
    selected = setting_result.get("modes", list(modes))
    check(isinstance(selected, (list, tuple)) and selected
          and all(isinstance(name, str) and name in modes for name in selected), "整定结果中的 modes 无效")
    three = {t["id"]: t for t in model.get("transformers3", [])}
    tb = coeffs["t_breaker"]
    out = []
    for n, ev in enumerate(events, 1):
        check(isinstance(ev, dict), "每个事件须为对象")
        name = ev.get("mode", selected[0])
        check(isinstance(name, str) and name in modes, f"事件 {n} 的运行方式不存在")
        mode = modes[name]
        ftype = F.kind(ev.get("type", "3ph"))
        zf = number(ev.get("zf_ohm", 0.0))
        permanent = ev.get("permanent", True)
        check(type(permanent) is bool, f"事件 {n} 的 permanent 必须为布尔值")
        bus, line, frac = parse_location(model, ev.get("location"))
        work, node = (split_line(model, line, frac) if bus is None else (copy.deepcopy(model), bus))
        state = dict(mode, open_ends=[list(end) for end in mode.get("open_ends", [])], out=list(mode["out"]))
        seq, t_now, cleared, opened_by = [], 0.0, None, []
        reclosed = set()
        # One final network check is needed even after the last permitted operation.
        for step in range(MAX_ACTIONS + 1):
            if step == 0 and line is not None and not any(
                    x["id"] == line for x in active(model, mode)["lines"]):
                seq.append(dict(t_s=0.0, event=f"线路 {line} 已停运，未模拟该故障"))
                break
            net = Network(work, state)
            r = None
            if node in net.index:
                r = F.solve(net, node, ftype, zf_ohm=zf, prefault_v=coeffs["prefault_v"], keep_complex=True)
            if r is None or r["fault_ka"] < 1e-4:
                if step == 0:
                    message = ("故障点不带电，未模拟该故障" if r is None else
                               "故障电流近似为零（无零序通路的单相接地等），保护不动作，按绝缘监察告警处理")
                    seq.append(dict(t_s=0.0, event=message))
                    break
                cleared = t_now
                arc = {pid: entries[pid]["recloser"] for pid in opened_by if entries[pid].get("recloser")}
                if not arc or reclosed:
                    break
                if step == MAX_ACTIONS:
                    cleared = None
                    seq.append(dict(t_s=round(t_now, 3), event="达到动作步数上限，重合闸尚未验证"))
                    break
                t_now += max(a["stages"][0]["t_s"] for a in arc.values())
                reclosed.update(arc)
                ends = {(prots[pid]["line"], prots[pid]["at"]) for pid in arc}
                state["open_ends"] = [end for end in state["open_ends"] if tuple(end) not in ends]
                seq.append(dict(t_s=round(t_now, 3), event="重合闸", protection=",".join(arc)))
                if not permanent:
                    seq.append(dict(t_s=round(t_now, 3), event="瞬时故障已消失，重合成功"))
                    break
                cleared = None
                continue
            if step == MAX_ACTIONS:
                seq.append(dict(t_s=round(t_now, 3), event="达到动作步数上限，故障未切除",
                                fault_ka=round(r["fault_ka"], 4)))
                break
            candidates = []
            for pid, entry in entries.items():
                p = prots[pid]
                if not p.get("line") or [p["line"], p["at"]] in state["open_ends"] or p["line"] in state["out"]:
                    continue
                dist = entry.get("distance") or {}
                k0 = cmath.rect(dist.get("k0", {}).get("mag", 0.0), math.radians(dist.get("k0", {}).get("deg", 0.0)))
                m = _measure(net, r, p, k0, ftype, dist.get("line_angle_deg", 75.0))
                if m is None or m["i_ka"] < PICKUP_KA:
                    continue
                directional = bool(entry.get("directional") and any(d["needs_direction"] for d in entry["directional"]))
                hit = _operate(entry, m, dist.get("line_angle_deg", 75.0), ftype, directional)
                if hit and pid in reclosed:
                    hit = (hit[0], dict(hit[1], t_s=coeffs["t_accel"], stage=hit[1]["stage"] + "（后加速）"))
                if hit:
                    candidates.append((hit[1]["t_s"], pid, hit, m))
            for pid, entry in entries.items():
                p = prots[pid]
                if p.get("transformer") and entry.get("transformer") and p["transformer"] not in state["out"]:
                    branch_id = three[p["transformer"]]["windings"]["H"] if p["transformer"] in three \
                        else p["transformer"]
                    i_hv = next((b["imax_ka"] for b in r["branches"] if b["id"] == branch_id), 0.0)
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
        faulted = line
        tripped = sorted({s.get("element") for s in seq if s.get("event") == "跳闸"})
        if faulted is not None:
            selective = set(tripped) <= {faulted}
        else:
            # A bus fault is isolated selectively when only elements connected to that bus trip.
            selective = set(tripped) <= _incident(model, bus)
        out.append(dict(event=n, mode=mode["name"], location=str(ev.get("location")), type=ftype, zf_ohm=zf,
                        permanent=permanent, sequence=seq, cleared_s=round(cleared, 3) if cleared is not None else None,
                        tripped=tripped, selective=cleared is not None and selective, isolated=cleared is not None,
                        note="准稳态动作时序，不含电磁暂态、CT 饱和和断路器失灵"))
    return dict(source="simulation-python", events=out, ok=all(e["selective"] and e["isolated"] for e in out))
