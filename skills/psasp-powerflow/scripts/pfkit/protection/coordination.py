"""Run every configured protection in dependency order, then check coordination."""
from __future__ import annotations

from ..common import check, number
from ..standards.coefficients import Coefficients
from ..verification import selectivity, sensitivity
from . import advanced, distance, overcurrent, recloser, transformer, zero_sequence
from .context import Context

OPTIONS = {"coefficients", "criteria", "modes", "scan_step", "protections", "adaptive", "directional"}


def _order(ctx, chosen):
    seen, done, order = set(), set(), []

    def visit(pid, path):
        check(pid not in path, f"保护上下级关系存在环路 {path + [pid]}")
        if pid in done:
            return
        path = path + [pid]
        for q in ctx.downstream(ctx.prot[pid]):
            visit(q["id"], path)
        done.add(pid)
        order.append(pid)
    for pid in chosen:
        if pid not in seen:
            seen.add(pid)
            visit(pid, [])
    return order


def run(model, options=None):
    opt = dict(options or {})
    check(set(opt) <= OPTIONS, f"整定选项只接受 {sorted(OPTIONS)}")
    check(model["protections"], "模型没有保护配置 protections")
    coeffs = Coefficients(opt.get("coefficients"), opt.get("criteria"))
    step = number(opt.get("scan_step", 0.05))
    check(0.005 <= step <= 0.25, "scan_step 应在 0.005 至 0.25")
    ctx = Context(model, coeffs, modes=opt.get("modes"), scan_step=step)
    for m in ctx.mode_names:
        ctx.study.mode(m)
    chosen = opt.get("protections") or list(ctx.prot)
    unknown = set(chosen) - set(ctx.prot)
    check(not unknown, f"未知保护 {sorted(unknown)}")
    results = {}
    for pid in _order(ctx, chosen):
        p = ctx.prot[pid]
        entry = dict(id=pid, name=p["name"], line=p.get("line"), at=p.get("at"), transformer_id=p.get("transformer"),
                     bus=p.get("bus"), ct=(p.get("ct") or {}).get("text"))
        types = p["types"]
        if p.get("line"):
            if "overcurrent" in types or "directional" in types:
                entry["overcurrent"] = overcurrent.setting(ctx, p, results)
            if "zero_sequence" in types:
                entry["zero_sequence"] = zero_sequence.setting(ctx, p, results)
            if "distance" in types:
                entry["distance"] = distance.setting(ctx, p, results)
            if "pilot_differential" in types:
                entry["pilot_differential"] = advanced.pilot_differential(ctx, p)
        if p.get("transformer"):
            entry["transformer"] = transformer.setting(ctx, p, results)
        if p.get("bus") and "bus_differential" in types:
            entry["bus_differential"] = advanced.bus_differential(ctx, p)
        results[pid] = entry
    for pid in list(results):
        p = ctx.prot[pid]
        if p.get("line") and ("recloser" in p["types"] or opt.get("reclose_all")):
            results[pid]["recloser"] = recloser.setting(ctx, p, results)
        if p.get("line") and ("directional" in p["types"] or opt.get("directional")):
            results[pid]["directional"] = advanced.directional_need(ctx, p, results[pid])
        if p.get("line") and opt.get("adaptive") and "overcurrent" in p["types"]:
            results[pid]["adaptive"] = advanced.adaptive(ctx, p)
    for entry in results.values():
        for block in entry.values():
            for st in (block.get("stages", []) if isinstance(block, dict) else []):
                for key in ("t_s", "t2_s"):
                    if isinstance(st.get(key), float):
                        st[key] = round(st[key], 3)
    ordered = [results[pid] for pid in chosen]
    checks = sensitivity.summarize(ordered)
    coord = selectivity.check(ctx, {pid: results[pid] for pid in chosen})
    revisions = [dict(protection=r["id"], kind=b["name"], **rev) for r in ordered
                 for b in (r.get(k) for k in ("overcurrent", "zero_sequence", "distance")) if b
                 for rev in b.get("revisions", [])]
    failed = [c for c in checks if not c["ok"]] + [c for c in coord if not c["ok"]]
    return dict(source="setting-python", settings=ordered, checks=checks, coordination=coord,
                curves=selectivity.curves(ctx, {pid: results[pid] for pid in chosen}),
                revisions=revisions, failed=failed, ok=not failed, coefficients=coeffs.table(),
                notice=coeffs.notice, trace=ctx.trace, modes=ctx.mode_names,
                assumptions=model["assumptions"])
