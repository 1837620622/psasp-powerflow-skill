"""Bounded economic dispatch. AC feasibility is checked for every candidate."""
from __future__ import annotations

import copy
import itertools
import math

from .ac import ident, solve
from .common import Problem, check, number


def dispatch(case, options):
    """One aggregate unit per voltage-controlled bus. Costs in currency/hour."""
    units = options.get("units")
    check(isinstance(units, dict) and units, "必须列出所有平衡与 PV 机组成本和出力范围")
    buses = case["buses"]
    names = {ident(b["id"]): i for i, b in enumerate(buses)}
    control = {k for k, i in names.items() if buses[i].get("type", "PQ").upper() in ("SLACK", "PV")}
    check(control == set(units), "机组集合应与所有调压母线一致")
    base = solve(case)
    bounds, costs, axes = {}, {}, {}
    for uid, unit in units.items():
        check(isinstance(unit, dict), "机组参数须为对象")
        low, high = number(unit["min"]), number(unit["max"])
        check(low <= high, "机组出力上下界错误")
        bounds[uid] = (low, high)
        check(isinstance(unit.get("cost"), list) and len(unit["cost"]) == 3,
              "每台机组需要二次成本系数 [a,b,c]")
        costs[uid] = tuple(map(number, unit["cost"]))
        if buses[names[uid]]["type"].upper() == "SLACK":
            check("values" not in unit, "平衡机有功由潮流确定，不可枚举")
            continue
        grid = unit.get("values")
        check(isinstance(grid, list) and grid, "需给每个 PV 机组提供候选有功列表")
        axes[uid] = sorted(set(map(number, grid)))
        check(all(low <= x <= high for x in axes[uid]), f"{uid} 候选值超出出力区间")
    check(axes and math.prod(map(len, axes.values())) <= 256, "需要 PV 机组且组合数不能超过 256")
    rows = []
    for candidate in itertools.product(*axes.values()):
        trial = copy.deepcopy(case)
        for k, p in zip(axes, candidate):
            trial["buses"][names[k]]["pg"] = p
        rec = {f"set_{k}": v for k, v in zip(axes, candidate)}
        try:
            out = solve(trial)
            flags = list(out["warnings"])
            total = 0.0
            for uid, (lo, hi) in bounds.items():
                pg = out["buses"][names[uid]]["pg"]
                if not lo - 1e-5 <= pg <= hi + 1e-5:
                    flags.append(f"{uid} 有功越限")
                a, b, c = costs[uid]
                total += (a * pg + b) * pg + c
                rec[f"pg_{uid}"] = pg
            rec.update(cost_per_hour=total, loss_mw=out["summary"]["loss_mw"],
                       feasible=not flags, converged=True, detail=" / ".join(flags))
        except Problem as exc:
            rec.update(feasible=False, converged=False, detail=str(exc))
        rows.append(rec)
    best = min((r for r in rows if r["feasible"]),
               key=lambda r: (r["cost_per_hour"], r["loss_mw"]), default=None)
    return dict(model="finite-ac-dispatch", best=best, rows=rows,
                unconstrained_branches=[b["id"] for b in base["branches"] if b["load_pct"] is None])
