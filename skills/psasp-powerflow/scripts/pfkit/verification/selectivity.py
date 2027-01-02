"""Upstream/downstream setting and time coordination, dead zones and overreach risk."""
from __future__ import annotations

from ..protection.overcurrent import reach_in_mode

TOL = 1e-6


def _stage(block, key):
    for s in (block or {}).get("stages", []):
        if s.get("key") == key and not s.get("skipped"):
            return s
    return None


def check(ctx, results, *, selected=None):
    dt = ctx.k["dt"]
    rows = []

    def add(p, q, kind, item, ok, detail):
        rows.append(dict(upstream=p, downstream=q, kind=kind, item=item, ok=bool(ok), detail=detail))

    for pid in results if selected is None else selected:
        res = results[pid]
        p = ctx.prot[pid]
        oc = res.get("overcurrent")
        if oc:
            s1 = _stage(oc, "I1")
            if s1:
                add(pid, None, "电流Ⅰ段", "保护死区", s1["range_min"] >= ctx.k.required("i1_min_range"),
                    f"最小保护范围 {s1['range_min'] * 100:.1f}%")
                add(pid, None, "电流Ⅰ段", "越级风险", s1["range_max"] < 1.0 - TOL,
                    f"最大保护范围 {s1['range_max'] * 100:.1f}%")
        for q in ctx.downstream(p):
            qr = results.get(q["id"], {})
            for kind, keys in (("overcurrent", ("I1", "I2", "I3")), ("zero_sequence", ("I01", "I02", "I03")),
                               ("distance", ("Z1", "Z2", "Z3"))):
                a, b = res.get(kind), qr.get(kind)
                if not a or not b:
                    continue
                up2, dn1, dn2 = _stage(a, keys[1]), _stage(b, keys[0]), _stage(b, keys[1])
                ref = None
                if up2:
                    # The transformer can set the limit while the line target is still stage II.
                    target = up2.get("line_stage", up2.get("partner_stage"))
                    if "line_stage" not in up2 and "partner_stage" not in up2:
                        # Legacy results carry only a fixed sentence ending. Relay names may include Ⅱ段配合.
                        if (up2.get("basis") or "").endswith("Ⅱ段配合"):
                            target = keys[1]
                    ref = dn2 if target == keys[1] else dn1
                if ref:
                    add(pid, q["id"], a["name"], "Ⅱ段时间级差", up2["t_s"] - ref["t_s"] >= dt - TOL,
                        f"t2={up2['t_s']:.2f}s，下级{ref['stage']} {ref['t_s']:.2f}s")
                    if kind != "distance":
                        add(pid, q["id"], a["name"], "Ⅱ段定值配合", up2["iset_ka"] >= ref["iset_ka"] - TOL,
                            f"{up2['iset_a']:.0f} A ≥ {ref['iset_ka'] * 1000:.0f} A（下级{ref['stage']}）")
                up3, dn3 = _stage(a, keys[2]), _stage(b, keys[2])
                if up3 and dn3:
                    add(pid, q["id"], a["name"], "末段时间级差", up3["t_s"] - dn3["t_s"] >= dt - TOL,
                        f"{up3['t_s']:.2f}s 与 {dn3['t_s']:.2f}s")
                    if kind != "distance":
                        add(pid, q["id"], a["name"], "末段定值配合", up3["iset_ka"] >= dn3["iset_ka"] - TOL,
                            f"{up3['iset_a']:.0f} A ≥ {dn3['iset_a']:.0f} A")
            tr = qr.get("transformer")
            if tr and res.get("overcurrent"):
                up3 = _stage(res["overcurrent"], "I3")
                bak = _stage(tr, "TBAK")
                if up3 and bak:
                    add(pid, q["id"], "线路-变压器", "后备时间级差", up3["t_s"] - bak["t2_s"] >= dt - TOL,
                        f"线路Ⅲ段 {up3['t_s']:.2f}s，变压器后备 {bak['t2_s']:.2f}s")
    return rows


def _zone_reach(ctx, p, q, stage):
    """Equivalent distance by positive-sequence impedance. This is not a relay operation simulation."""
    z = stage["zset_ohm"]
    local = abs(ctx.line_ohm(p["line"])[0])
    if z <= local or not q:
        return min(z / local, 1.0)
    adjacent = abs(ctx.line_ohm(q["line"])[0])
    return 1.0 + min((z - local) / adjacent, 1.0)


def curves(ctx, results, *, selected=None):
    """Continuous reach, with one panel per adjacent feeder and no mixing modes along a path."""
    out, scans = [], {}

    def segment(relay, line, mode, pickup, kind):
        # Sibling feeders use the same upstream segment. Retain scalars only, scoped to this study.
        key = (relay["id"], line["id"], mode, pickup, kind)
        if key not in scans:
            ftype, quantity = ("1ph", "i3i0_ka") if kind == "zero_sequence" else ("3ph", "imax_ka")
            scans[key] = reach_in_mode(ctx, relay, line, mode, pickup, ftype, quantity)
        return scans[key]

    def steps(p, q, kind, block, modes):
        series = []
        for s in block["stages"]:
            if s.get("skipped"):
                continue
            if kind == "distance":
                reach, source = _zone_reach(ctx, p, q, s), None
            else:
                reach, source = None, None
                for mode in modes:
                    value = segment(p, p, mode, s["iset_ka"], kind)
                    # Only an exact terminal pickup completes the first segment.
                    if q and value == 1.0:
                        value += segment(p, q, mode, s["iset_ka"], kind)
                    if reach is None or value > reach:
                        reach, source = value, mode
            series.append(dict(stage=s["stage"], t_s=s["t_s"], reach=reach, reach_mode=source,
                               setting=s.get("iset_a", s.get("zset_ohm"))))
        return series

    for pid in results if selected is None else selected:
        res = results[pid]
        p = ctx.prot[pid]
        if not p.get("line"):
            continue
        feeders = [q for q in ctx.downstream(p) if q.get("line") and q["at"] == p["far"] and q["line"] != p["line"]]
        study = getattr(ctx, "study", None)
        for q in feeders or [None]:
            modes = [m for m in ctx.modes_with([p["line"], q["line"]] if q else [p["line"]])
                     if study is None or p.get("at") is None or study.energized(m, p["at"])]
            if not modes:
                continue
            for kind in ("overcurrent", "distance", "zero_sequence"):
                block = res.get(kind)
                if not block:
                    continue
                peer = results.get(q["id"], {}).get(kind) if q else None
                # A downstream relay's own plot may use other modes or have several outgoing branches.
                # For this panel its dashed trace stops at the end of the common adjacent line.
                out.append(dict(protection=pid, line=p["line"], at=p["at"], far=p["far"],
                                length_km=ctx.length(p), kind=block["name"], protection_type=kind,
                                next=q["id"] if q else None, next_line=q["line"] if q else None,
                                next_length_km=ctx.length(q) if q else None,
                                steps=steps(p, q, kind, block, modes),
                                next_steps=steps(q, None, kind, peer, modes) if peer else []))
    return out
