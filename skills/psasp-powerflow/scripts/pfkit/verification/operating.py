"""Check actual relay inputs at the remote bus and replay selected internal faults.

Static coordination links may be removed to order a cyclic network. No such
link changes the network used here, or filters out an unwanted breaker trip.
"""
from __future__ import annotations

import cmath
import math
from collections import defaultdict
from itertools import islice

from ..protection import simulation
from ..protection.zero_sequence import GROUND

MAX_REPLAYS = 200
POSITIONS = (0.1, 10, 90, 99.9)


def _remote(ctx, entry):
    p = ctx.prot[entry["id"]]
    block = entry.get("distance")
    if (not block or block.get("skipped") or not block.get("stages")
            or block["stages"][0].get("skipped") or "zset_ohm" not in block["stages"][0]):
        return
    phi = block["line_angle_deg"]
    limit = block["stages"][0]["zset_ohm"]
    k0 = cmath.rect(block["k0"]["mag"], math.radians(block["k0"]["deg"]))
    center = cmath.rect(limit / 2, math.radians(phi))
    for mode in ctx.protection_modes(p):
        net, _ = ctx.study.network(mode)
        for kind in GROUND:
            row = dict(protection=p["id"], mode=mode, type=kind, location=p["far"],
                       zset_ohm=limit, status="UNAVAILABLE")
            if p["far"] in net.index:
                fault = ctx.fault(mode, p["far"], kind, keep_complex=True)
                m = simulation._measure(net, fault, p, k0, kind, phi)
                if m:
                    row.update(i_ka=m["i_ka"], forward=m["forward"])
                    if m["i_ka"] < simulation.PICKUP_KA:
                        row["status"] = "NO_PICKUP"
                    elif m["zm"]:
                        # Select the loop closest to the mho centre, not the smallest |Z|.
                        z = min(m["zm"], key=lambda v: abs(v - center))
                        hit = m["forward"] and simulation._mho(m["zm"], limit, phi)
                        row.update(zabs_ohm=abs(z), r_ohm=z.real, x_ohm=z.imag,
                                   circle_margin_ohm=abs(z - center) - limit / 2,
                                   status="OVERREACH" if hit else "RESTRAINED")
            yield row


def _corridors(ctx):
    peers = defaultdict(set)
    for line in ctx.lines.values():
        peers[frozenset((line["from"], line["to"]))].add(line["id"])
    lines = {lid for group in peers.values() if len(group) > 1 for lid in group}
    lines.update(lid for pair in ctx.model["mutuals"] for lid in pair["pair"])
    lines.update(ctx.prot[pid]["line"] for edge in ctx.cut for pid in edge if ctx.prot[pid].get("line"))
    return lines


def _cases(ctx, lines):
    for mode in ctx.mode_names:
        for line in sorted(lines.intersection(ctx.study.active_lines(mode))):
            for pos in POSITIONS:
                for kind in ("3ph", "2ph", "1ph", "2phg"):
                    yield line, dict(mode=mode, location=f"{line}@{pos}%", type=kind, permanent=True)


_EXEMPT_TRIP_STATUS = {"DEENERGIZED", "OUT_OF_SERVICE", "NO_ZERO_SEQUENCE_PATH"}


def _replay(ctx, ordered, cases):
    if not cases:
        return []
    args = dict(settings=ordered, modes=ctx.mode_names)
    events = simulation.simulate(ctx.model, args, [ev for _, ev in cases], ctx.k)["events"]
    rows = []
    for (line, ev), result in zip(cases, events, strict=True):
        tripped = result["tripped"]
        unwanted = sorted(set(tripped) - {line})
        trips = [s for s in result["sequence"] if s["event"] == "跳闸"]
        if result["status"] in _EXEMPT_TRIP_STATUS and not tripped:
            status = result["status"]
        elif unwanted:
            status = "UNSELECTIVE"
        elif result["isolated"] and result["selective"] and tripped == [line]:
            status = "SELECTIVE"
        else:
            status = "NOT_CLEARED"
        rows.append(dict(**ev, status=status, tripped=tripped, unwanted=unwanted,
                         isolated=result["isolated"], reclose_status=result["reclose_status"],
                         protections=[s["protection"] for s in trips],
                         actions=[f"{s['t_s']:g} s {s['protection']} {s['stage']}" for s in trips]))
    return rows


def review(ctx, ordered):
    remote = [row for entry in ordered if "distance" in entry for row in _remote(ctx, entry)]
    lines = _corridors(ctx)
    warnings = []
    levels = {ctx.study.mode(m)["source_level"] for m in ctx.mode_names}
    for level, label in (("max", "最大"), ("min", "最小")):
        if level not in levels:
            warnings.append(f"整定范围未包含{label}电源方式，仅对所选方式有效。")
    partial = False
    replay = []
    if lines:
        selected = {entry["id"] for entry in ordered}
        partial = any(pid not in selected and ctx.protection_modes(p) for pid, p in ctx.prot.items())
        if partial:
            warnings.append("仅选部分保护，未复核全网相继动作。")
        else:
            cases = list(islice(_cases(ctx, lines), MAX_REPLAYS + 1))
            if len(cases) > MAX_REPLAYS:
                partial = True
                warnings.append(f"相继动作抽查超过 {MAX_REPLAYS} 项，仅完成前 {MAX_REPLAYS} 项，需分方式复核。")
            replay = _replay(ctx, ordered, cases[:MAX_REPLAYS])
    failures = (sum(r["status"] == "OVERREACH" for r in remote)
                + sum(r["status"] not in (_EXEMPT_TRIP_STATUS | {"SELECTIVE"}) for r in replay))
    unavailable = sum(r["status"] == "UNAVAILABLE" for r in remote)
    return dict(remote_checks=remote, trip_checks=replay, operating_failed_count=failures,
                operating_unavailable=unavailable, operating_warnings=warnings,
                operating_ok=not (failures or partial or unavailable))
