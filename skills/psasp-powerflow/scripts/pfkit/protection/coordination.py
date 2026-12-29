"""Run every configured protection in dependency order, then check coordination."""
from __future__ import annotations

from ..common import check, number
from ..standards.coefficients import Coefficients
from ..verification import invariants, operating, selectivity, sensitivity
from . import advanced, direction, distance, overcurrent, recloser, transformer, zero_sequence
from .context import Context

_FLAGS = ("adaptive", "directional", "reclose_all")
OPTIONS = {"coefficients", "criteria", "modes", "scan_step", "protections", *_FLAGS}


def _parallel(ctx, a, b):
    """Two line protections on parallel circuits between the same buses."""
    pa, pb = ctx.prot[a], ctx.prot[b]
    if not (pa.get("line") and pb.get("line")):
        return False
    la, lb = ctx.lines[pa["line"]], ctx.lines[pb["line"]]
    return {la["from"], la["to"]} == {lb["from"], lb["to"]}


def _walk(ctx, chosen):
    """Depth-first order, or the first loop met."""
    done, order, found = set(), [], []

    def visit(pid, path):
        if found or pid in done:
            return
        if pid in path:
            found.append(path[path.index(pid):] + [pid])
            return
        path = path + [pid]
        for q in sorted(ctx.downstream(ctx.prot[pid]), key=lambda item: item["id"]):
            visit(q["id"], path)
            if found:
                return
        done.add(pid)
        order.append(pid)
    for pid in sorted(chosen):
        visit(pid, [])
        if found:
            return order, found[0]
    return order, None


def _order(ctx, chosen):
    """Dependency order, downstream first. Loops in a ring are opened at a non-coordination point.

    DL/T 584-2017 5.3.2 c) and e) allow internal coordination of a double-circuit line, and preset
    non-coordination points in a ring. The opened link prefers one between parallel circuits.
    """
    # A cut is a modelling assumption. Keep the weak end dependent on the
    # source end, even when the caller requests the weak end alone.
    source_buses = {s["bus"] for s in ctx.model["sources"]}

    def priority(link):
        upstream = ctx.prot[link[0]]
        return not _parallel(ctx, *link), upstream.get("at") not in source_buses, link

    while True:
        order, cycle = _walk(ctx, chosen)
        if cycle is None:
            return order
        links = list(zip(cycle, cycle[1:], strict=False))
        pick = min(links, key=priority)
        check(pick not in ctx.cut, f"保护上下级关系存在无法打开的环路 {cycle}")
        ctx.cut.add(pick)
        ctx.cut_notes.append(dict(upstream=pick[0], downstream=pick[1], loop=cycle,
                                  selection="优先平行回路，再按模型电源所在端、保护编号确定，需核实实际配合点",
                                  reason=("平行双回线内部按一回线故障两侧纵续动作考虑" if _parallel(ctx, *pick)
                                          else "环网中设置不配合点"),
                                  basis="DL/T 584-2017 5.3.2 c)、e)"))


def run(model, options=None):
    opt = dict(options or {})
    check(set(opt) <= OPTIONS, f"整定选项只接受 {sorted(OPTIONS)}")
    for key in _FLAGS:
        if key in opt:
            check(type(opt[key]) is bool, f"{key} 必须为布尔值")
    for key in ("protections", "modes"):
        if key in opt:
            names = opt[key]
            check(isinstance(names, (list, tuple)) and all(isinstance(v, str) and v.strip() for v in names),
                  f"{key} 须为名称列表")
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
    skipped = [dict(id=pid, reason="元件在所选运行方式下均停运")
               for pid in chosen if not ctx.protection_modes(ctx.prot[pid])]
    inactive = {row["id"] for row in skipped}
    chosen = [pid for pid in chosen if pid not in inactive]
    check(chosen, "所选保护对应的元件均停运，无法整定")
    results = {}
    # Selection controls the report. A two-ended recloser still needs its
    # opposite terminal even if the grading graph cuts the link to that end.
    required = set(chosen)
    for pid in chosen:
        p = ctx.prot[pid]
        if p.get("line") and ("recloser" in p["types"] or opt.get("reclose_all")) and recloser.double_fed(ctx, p):
            required.update(q["id"] for q in ctx.prot.values()
                            if q.get("line") == p["line"] and q["at"] == p["far"] and ctx.protection_modes(q))
    for pid in _order(ctx, required):
        p = ctx.prot[pid]
        if not ctx.protection_modes(p):
            continue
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
    for pid, entry in results.items():
        p = ctx.prot[pid]
        if p.get("transformer") and "transformer" in entry:
            transformer.attach_neutral_zero_sequence(ctx, p, entry, results)
    for pid in chosen:
        p = ctx.prot[pid]
        if "zero_sequence" in results[pid]:
            block = results[pid]["zero_sequence"]
            review = direction.review(ctx, p, block)
            if review:
                block["direction_review"] = review
        if p.get("line") and ("recloser" in p["types"] or opt.get("reclose_all")):
            results[pid]["recloser"] = recloser.setting(ctx, p, results)
        if p.get("line") and ("directional" in p["types"] or opt.get("directional")):
            results[pid]["directional"] = advanced.directional_need(ctx, p, results[pid])
        if p.get("line") and opt.get("adaptive") and "overcurrent" in p["types"]:
            results[pid]["adaptive"] = advanced.adaptive(ctx, p)
    ordered = [results[pid] for pid in chosen]
    constraints = invariants.review(ctx, ordered)
    checks = sensitivity.summarize(ordered)
    coord = selectivity.check(ctx, results, selected=chosen)
    for note in ctx.cut_notes:
        coord.append(dict(upstream=note["upstream"], downstream=note["downstream"], kind="上下级关系",
                          item="不配合点", ok=True,
                          detail=f"{note['reason']}，环路 {'→'.join(note['loop'])}（{note['basis']}）"))
    revisions = [dict(protection=r["id"], kind=b["name"], **rev) for r in ordered
                 for b in (r.get(k) for k in ("overcurrent", "zero_sequence", "distance")) if b
                 for rev in b.get("revisions", [])]
    failed = [c for c in checks if not c["ok"]] + [c for c in coord if not c["ok"]]
    failed.extend(row for row in constraints if not row["ok"])
    findings = sensitivity.findings(ctx, failed)
    checked = sum(c["required"] != "参考" for c in checks) + sum(c["item"] != "不配合点" for c in coord)
    incomplete = []
    for entry in ordered:
        for block in entry.values():
            if not isinstance(block, dict):
                continue
            for item in ([block] if block.get("skipped") else block.get("stages", [])):
                if item.get("incomplete"):
                    incomplete.append(dict(id=entry["id"], status="INCOMPLETE", stage=item["stage"],
                                           kind=block["name"], reason=item["incomplete"]))
                if item.get("skipped"):
                    incomplete.append(dict(id=entry["id"], status=item.get("status", "INCOMPLETE"),
                                           stage=item.get("stage", ""), kind=block.get("name"),
                                           reason=item.get("reason") or "；".join(block.get("suggestions", []))))
    review_result = operating.review(ctx, ordered)
    return dict(**review_result, source="setting-python", settings=ordered, skipped=skipped, checks=checks, coordination=coord,
                invariant_checks=constraints, invariant_ok=all(row["ok"] for row in constraints),
                curves=selectivity.curves(ctx, results, selected=chosen),
                revisions=revisions, failed=failed, checked_count=checked, skipped_stages=incomplete,
                findings=findings, finding_count=len(findings), duplicate_count=len(failed) - len(findings),
                ok=checked > 0 and review_result["operating_ok"] and not (failed or skipped or incomplete),
                coefficients=coeffs.table(),
                notice=coeffs.notice, trace=ctx.trace, modes=ctx.mode_names, cut_points=ctx.cut_notes,
                sequential=ctx.sequential,
                assumptions=model["assumptions"])
