"""Relay-side phasors and an advisory zero-sequence direction comparison."""
from __future__ import annotations

import cmath
import math

from .overcurrent import _continuous
from .zero_sequence import GROUND


def terminal(result, prot):
    """Return V012, I012 and current base at the actual terminal, outward into the line."""
    cx = result["_complex"]
    for bid, item in cx["i"].items():
        if (bid == prot["line"] or bid.split("#")[0] == prot["line"]) and prot["at"] in (item["i"], item["j"]):
            sign = 1 if item["i"] == prot["at"] else -1
            return cx["v"][prot["at"]], tuple(sign * c for c in item["seq"]), item["base_ka"]
    return None


def ahead(voltage, current, turn):
    """Use the simulator's -V/I projection. Insufficient current leaves the direction unknown."""
    return ((-voltage / current) * turn).real > 0 if abs(current) > 1e-9 else None


def review(ctx, p, block):
    """Compare forward-only pickup and reach without modifying any stage, criterion or check."""
    if not p.get("line") or not block or block.get("skipped") or not ctx.partner(p["line"])[0]:
        return None
    stages = {s["key"]: s for s in block.get("stages", []) if not s.get("skipped")}
    if "I01" not in stages:
        return None
    first = stages["I01"]
    # Simulation uses the distance element's line angle, or 75 degrees without distance.
    phi = math.degrees(cmath.phase(ctx.line_ohm(p["line"])[0])) if "distance" in p["types"] else 75.0
    turn = cmath.exp(-1j * math.radians(phi))

    def measure(mode, location, kind):
        phasors = terminal(ctx.fault(mode, location, kind, keep_complex=True), p)
        if phasors is None:
            return 0.0, None
        voltage, current, base = phasors
        return 3 * abs(current[0]) * base, ahead(voltage[0], current[0], turn)

    study = getattr(ctx, "study", None)
    modes = [m for m in ctx.modes_with([p["line"]])
             if study is None or p.get("at") is None or study.energized(m, p["at"])]
    if not modes:
        return None
    far = ctx.along(p, 1.0)
    locations = [(m, far) for m in modes if ctx.study.energized(m, far)]
    locations.extend(ctx.open_end_modes(p["line"]))
    rows = []
    controlling = None
    best = None
    best_where = None
    for mode, spot in locations:
        for kind in GROUND:
            current, forward = measure(mode, spot, kind)
            where = dict(mode=mode, location=spot, type=kind)
            rows.append(dict(**where, i3i0_ka=current, forward=forward))
            if where == first["where"]:
                controlling = forward
            if forward and (best is None or current > best):
                best, best_where = current, where

    second = stages.get("I02", {}).get("iset_ka")
    pickup = reach = limiting_mode = inverted = None
    if best is not None:
        pickup = first["values"]["Krel01"] * best

        def in_mode(mode):
            def current(fraction):
                value, forward = measure(mode, ctx.along(p, fraction), "1ph")
                return value if forward else 0.0
            return _continuous(current, pickup, ctx.scan_step)

        reach, limiting_mode = min(((in_mode(m), m) for m in modes), key=lambda pair: pair[0])
        if second is not None:
            inverted = pickup < second
    return dict(controlling_forward=controlling, controlling_where=dict(first["where"]),
                controlling_max_ka=first["values"]["I0_max_ka"], original_iset_ka=first["iset_ka"],
                forward_max_ka=best, forward_where=best_where, forward_only_iset_ka=pickup,
                forward_only_range_min=reach, forward_only_range_min_mode=limiting_mode,
                second_iset_ka=second, order_inverted=inverted, candidates=rows)
