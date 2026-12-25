"""Cross-stage constraints on unrounded primary settings, independent of sensitivity."""
from __future__ import annotations

import math

from ..standards.coefficients import DEFAULTS


def review(ctx, entries):
    rows = []
    for entry in entries:
        for kind in ("overcurrent", "zero_sequence", "distance"):
            block = entry.get(kind)
            if not block:
                continue
            stages = [s for s in block["stages"] if not s.get("skipped")]
            field = "zset_ohm" if kind == "distance" else "iset_ka"
            for left, right in zip(stages, stages[1:], strict=False):
                op = "<" if kind == "distance" else ">"
                name = f"{left['key']} {op} {right['key']}"
                check(rows, entry, block, right, name, left[field], op, right[field], "各段一次定值严格分级")
                name = f"t{left['key'][-1]} < t{right['key'][-1]}"
                check(rows, entry, block, right, name, left["t_s"], "<", right["t_s"], "动作时间严格递增，单位 s")
            for stage in stages:
                if stage["key"] == "Z3":
                    p = ctx.prot[entry["id"]]
                    un = ctx.buses[p["at"]]["un_kv"]
                    limit = ctx.k["load_voltage_factor"] * un * 1000 / (math.sqrt(3) * p["max_load_a"])
                    angle = math.radians(block["line_angle_deg"] - ctx.k["phi_load_deg"])
                    reach = stage[field] * max(0.0, math.cos(angle))
                    check(rows, entry, block, stage, "距离Ⅲ段躲最小负荷阻抗", reach, "<", limit,
                          "沿负荷阻抗角的阻抗圆动作范围须小于最小负荷阻抗，单位 Ω")
                if stage["key"] == "I03":
                    limit = min(ctx.k["i0_last_max_a"], DEFAULTS["i0_last_max_a"][2])
                    check(rows, entry, block, stage, "零序末段电流上限", stage[field], "<=", limit / 1000,
                          f"零序末段一次电流不超过 {limit:g} A，比较值单位 kA")
    return rows


def _fmt_limit(limit) -> str:
    if isinstance(limit, float):
        if math.isinf(limit):
            return "∞" if limit > 0 else "-∞"
        if limit == 0.0:
            return "0"
        if 1e-4 <= abs(limit) < 1e9:
            return f"{limit:.6f}".rstrip("0").rstrip(".")
    return f"{limit:.12g}"


def check(rows, entry, block, stage, name, actual, op, limit, basis):
    passed = {"<": actual < limit, ">": actual > limit, "<=": actual <= limit}[op]
    rows.append(dict(protection=entry["id"], kind=block["name"], stage=stage["stage"], key=stage["key"],
                     check=name, value=actual, actual=actual, threshold=limit, required=f"{op}{_fmt_limit(limit)}",
                     ok=passed, basis=basis))
    if not passed:
        block["ok"] = False
        stage.setdefault("invariant_failures", []).append(name)
