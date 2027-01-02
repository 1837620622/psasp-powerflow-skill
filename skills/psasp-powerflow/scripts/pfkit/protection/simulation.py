"""Quasi-steady-state protection operation sequence for a fault: pickup, trip, reclose, acceleration.

This is not an electromagnetic transient simulation. Each step re-solves the
short circuit with the breakers opened so far and applies the settings as
time-graded elements with the operating times from the setting result.
"""
from __future__ import annotations

import cmath
import copy
import math
from dataclasses import dataclass

from ..common import check
from ..modeling.equipment import z_base
from ..modeling.topology import active
from ..short_circuit import fault as F
from ..short_circuit.batch import parse_location
from ..short_circuit.sequence import Network, split_line
from . import direction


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
    phasors = direction.terminal(result, prot)
    if phasors is None:
        return None
    (v0, v1, v2), (c0, c1, c2), base = phasors
    ia, ib, ic = F.phases(c0, c1, c2)
    zb = z_base(net.buses[prot["at"]]["kv"], net.base)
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

    zero_forward = direction.ahead(v0, c0, turn)
    if ftype == "3ph":
        forward = (c1 * net_rot(net, prot["at"], result["bus"]).conjugate() / turn).real > 0
    elif abs(c2) >= abs(c0):
        forward = direction.ahead(v2, c2, turn)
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


def _picked_stages(net, result, entries, prots, three):
    """Yield *all* picked-up elements. A slower stage may still be timing after a topology change."""
    for pid, entry in entries.items():
        p = prots[pid]
        if p.get("transformer") and entry.get("transformer") and not entry["transformer"].get("skipped"):
            tid = p["transformer"]
            branch = three[tid]["windings"]["H"] if tid in three else tid
            hv = next((b["imax_ka"] for b in result["branches"] if b["id"] == branch), 0.0)
            backup = next((s for s in entry["transformer"].get("stages", [])
                           if s.get("key") == "TBAK" and not s.get("skipped") and "iset_ka" in s), None)
            if backup and hv >= backup["iset_ka"]:
                yield pid, "transformer", backup, hv
        if not p.get("line"):
            continue
        # terminal() returns no phasors for a disconnected local terminal.
        dist = entry.get("distance") or {}
        compensation = dist.get("k0", {})
        k0 = cmath.rect(compensation.get("mag", 0.0), math.radians(compensation.get("deg", 0.0)))
        phi = dist.get("line_angle_deg", 75.0)
        m = _measure(net, result, p, k0, result["type"], phi)
        if m is None or m["i_ka"] < PICKUP_KA:
            continue
        directional = any(d["needs_direction"] for d in entry.get("directional", ()))
        for kind, stage in _stages(entry):
            if kind == "overcurrent":
                hit = m["i_ka"] >= stage["iset_ka"] and (not directional or m["forward"])
            elif kind == "zero_sequence":
                hit = (result["type"] in ("1ph", "2phg") and m["i0_ka"] >= stage["iset_ka"]
                       and m["zero_forward"])
            else:
                hit = m["forward"] and _mho(m["zm"], stage["zset_ohm"], phi)
            if hit:
                yield pid, kind, stage, m["i0_ka"] if kind == "zero_sequence" else m["i_ka"]


@dataclass(frozen=True)
class _Trip:
    kind: str
    label: str
    pickup: float
    command: float
    current: float
    accelerated: bool


_SECOND_STAGE = {"overcurrent": "I2", "zero_sequence": "I02", "distance": "Z2"}
TIME_EPS = 1e-9


def _next_trips(picked, now, timers, pending, reclosed, breaker):
    """Track continuous pickup per element. Once issued, a trip survives breaker travel."""
    running, candidates = {}, dict(pending)
    for pid, kind, stage, current in picked:
        if pid in pending:
            continue
        key = (pid, kind, stage.get("key", stage["stage"]))
        start = running[key] = timers.get(key, now)
        delay, label = stage["t_s"], stage["stage"]
        accelerated = False
        if pid in reclosed:
            if _SECOND_STAGE.get(kind) == stage.get("key") and reclosed[pid] < delay:
                delay = reclosed[pid]
                label += "（后加速）"
                accelerated = True
            else:
                label += "（重合后沿用原时限，未后加速）"
        command = start + delay
        if pid not in candidates or command < candidates[pid].command:
            candidates[pid] = _Trip(kind, label, start, command, current, accelerated)

    timers.clear()
    timers.update(running)  # Elements no longer picked up lose their accumulated time.
    if not candidates:
        return now, {}
    first = min(trip.command for trip in candidates.values())
    opening = first + breaker
    pending.clear()
    trips = {}
    for pid, trip in candidates.items():
        if trip.command <= first + TIME_EPS:
            trips[pid] = trip
        elif trip.command <= opening + TIME_EPS:
            pending[pid] = trip  # Command already issued before the next network re-solve.
    return opening, trips


def _reclose_plan(arc, opened, cleared, coeffs):
    """A single conditional group closure after all local delays and the arc dead time."""
    deadlines = {pid: opened[pid] + stage["t_s"] for pid, stage in arc.items()}
    time = max(cleared + coeffs["t_deion"] + coeffs["t_margin"], *deadlines.values())
    conditional = any(stage.get("double_fed") for stage in arc.values())
    label = "重合闸（假设允许合闸，检无压、检同期未验证）" if conditional else "重合闸"
    return time, dict(t_s=round(time, 3), event=label, protection=",".join(arc), conditional=conditional,
                      scheduled_s={pid: round(t, 3) for pid, t in deadlines.items()})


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
        check(name in selected, f"事件 {n} 的运行方式 {name} 不在本次整定范围内")
        mode = modes[name]
        ftype = F.kind(ev.get("type", "3ph"))
        zf = F.fault_resistance(ev.get("zf_ohm", 0.0))
        permanent = ev.get("permanent", True)
        check(type(permanent) is bool, f"事件 {n} 的 permanent 必须为布尔值")
        bus, line, frac = parse_location(model, ev.get("location"))
        work, node = (split_line(model, line, frac) if bus is None else (copy.deepcopy(model), bus))
        state = dict(mode, open_ends=[list(end) for end in mode.get("open_ends", [])], out=list(mode["out"]))
        seq, t_now, cleared = [], 0.0, None
        timers, pending, opened, reclosed = {}, {}, {}, {}
        status, reclose_status = "NOT_CLEARED", "NOT_ATTEMPTED"
        note = "准稳态动作时序，不含电磁暂态、CT 饱和和断路器失灵"
        on = active(model, mode)
        # One final network check is needed even after the last permitted operation.
        for step in range(MAX_ACTIONS + 1):
            if step == 0 and line is not None and not any(x["id"] == line for x in on["lines"]):
                status = "OUT_OF_SERVICE"
                seq.append(dict(t_s=0.0, event=f"线路 {line} 已停运，未模拟该故障"))
                break
            net = Network(work, state) if on["sources"] or on["generators"] else None
            r = None
            if net and node in net.index:
                r = F.solve(net, node, ftype, zf_ohm=zf, prefault_v=coeffs["prefault_v"], keep_complex=True)
            negligible = r is not None and r["fault_ka"] < 1e-4
            if negligible and not pending:
                # An energized location can lose its ground return after a trip. This is not isolation.
                ungrounded = ftype == "1ph" and not r["zero_path"]
                status = "NO_ZERO_SEQUENCE_PATH" if ungrounded else "NEGLIGIBLE_CURRENT"
                cause = "单相接地无零序通路" if ungrounded else "低于仿真电流分辨限"
                seq.append(dict(t_s=round(t_now, 3), event=f"故障电流近似为零（{cause}），不能确认故障已隔离"))
                break
            if r is None:
                if step == 0:
                    status = "DEENERGIZED"
                    seq.append(dict(t_s=0.0, event="故障点不带电，未模拟该故障"))
                    break
                if cleared is None:
                    cleared = t_now
                timers.clear()
            if r is None and not pending:
                arc = {}
                for pid in opened:
                    rec = entries[pid].get("recloser")
                    if not rec or rec.get("skipped"):
                        continue
                    stages = rec.get("stages") or []
                    if stages and not stages[0].get("skipped") and "t_s" in stages[0]:
                        arc[pid] = stages[0]
                if not arc or reclosed:
                    break
                if step == MAX_ACTIONS:
                    status = "ACTION_LIMIT"
                    cleared = None
                    seq.append(dict(t_s=round(t_now, 3), event="达到动作步数上限，重合闸尚未验证"))
                    break
                t_now, close = _reclose_plan(arc, opened, cleared, coeffs)
                reclosed = {pid: stage.get("t_accel_s", coeffs["t_accel"]) for pid, stage in arc.items()}
                ends = {(prots[pid]["line"], prots[pid]["at"]) for pid in arc}
                state["open_ends"] = [end for end in state["open_ends"] if tuple(end) not in ends]
                seq.append(close)
                reclose_status = "UNVERIFIED" if close["conditional"] else "SIMULATED"
                if close["conditional"]:
                    note += "。双侧电源检无压、检同期未验证，重合及后续动作只是假设允许合闸后的推演"
                if len(arc) > 1:
                    note += "。多端按最迟计划时刻和去游离时间统一重合，未推演分端合闸次序"
                if not permanent:
                    message = ("假设瞬时故障消失且检无压、检同期均允许，则可重合，实际条件未验证"
                               if close["conditional"] else "瞬时故障已消失，重合成功")
                    seq.append(dict(t_s=round(t_now, 3), event=message))
                    break
                cleared = None
                continue
            if step == MAX_ACTIONS:
                status = "ACTION_LIMIT"
                cleared = None
                seq.append(dict(t_s=round(t_now, 3), event="达到动作步数上限，故障处置未完成",
                                fault_ka=round(r["fault_ka"], 4) if r else None))
                break
            picked = _picked_stages(net, r, entries, prots, three) if r and not negligible else ()
            t_now, trips = _next_trips(picked, t_now, timers, pending, reclosed, tb)
            if not trips:
                seq.append(dict(t_s=round(t_now, 3), event="无保护动作，故障未切除",
                                fault_ka=round(r["fault_ka"], 4) if r else None))
                break
            for pid, trip in sorted(trips.items()):
                p = prots[pid]
                seq.append(dict(t_s=round(t_now, 3), event="跳闸", protection=pid,
                                element=p.get("line") or p.get("transformer"), stage=trip.label, kind=trip.kind,
                                pickup_s=round(trip.pickup, 3), command_s=round(trip.command, 3),
                                current_ka=round(trip.current, 4), accelerated=trip.accelerated))
                if p.get("line"):
                    state["open_ends"].append([p["line"], p["at"]])
                    opened[pid] = t_now
                else:
                    state["out"].append(p["transformer"])
        tripped = sorted({s["element"] for s in seq if s["event"] == "跳闸"})
        allowed = {line} if line is not None else _incident(model, bus)
        selective = cleared is not None and set(tripped) <= allowed
        if cleared is not None:
            status = "ISOLATED" if selective else "NONSELECTIVE"
        out.append(dict(event=n, mode=mode["name"], location=str(ev.get("location")), type=ftype, zf_ohm=zf,
                        permanent=permanent, sequence=seq, cleared_s=round(cleared, 3) if cleared is not None else None,
                        tripped=tripped, selective=selective, isolated=cleared is not None, status=status,
                        reclose_status=reclose_status, note=note))
    passed = sum(e["selective"] and e["isolated"] for e in out)
    # Losing the return path AFTER a trip does not establish isolation.
    exempt = sum(e["status"] in {"DEENERGIZED", "OUT_OF_SERVICE", "NO_ZERO_SEQUENCE_PATH"}
                 and not e["tripped"] for e in out)
    failed = len(out) - passed - exempt
    status = "FAILED" if failed else ("INCOMPLETE" if exempt else "PASSED")
    return dict(source="simulation-python", events=out, status=status, passed_count=passed,
                failed_count=failed, not_applicable_count=exempt, ok=status == "PASSED")
