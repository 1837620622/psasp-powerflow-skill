"""Upstream/downstream setting and time coordination, dead zones and overreach risk."""
from __future__ import annotations

from ..protection.overcurrent import remote_reach

TOL = 1e-6


def _stage(block, key):
    for s in (block or {}).get("stages", []):
        if s.get("key") == key and not s.get("skipped"):
            return s
    return None


def check(ctx, results):
    dt = ctx.k["dt"]
    rows = []

    def add(p, q, kind, item, ok, detail):
        rows.append(dict(upstream=p, downstream=q, kind=kind, item=item, ok=bool(ok), detail=detail))

    for pid, res in results.items():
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


def curves(ctx, results):
    """Stepped time characteristic along each protected line, for the coordination diagram."""
    out = []
    for pid, res in results.items():
        p = ctx.prot[pid]
        if not p.get("line"):
            continue
        for kind in ("overcurrent", "distance", "zero_sequence"):
            block = res.get(kind)
            if not block:
                continue
            steps = []
            nxt = [q for q in ctx.downstream(p) if q.get("line")]
            for s in block["stages"]:
                if s.get("skipped"):
                    continue
                if s["key"] in ("I1", "I01"):
                    reach = s.get("range_max")
                elif s["key"].startswith("Z"):
                    zl = abs(ctx.line_ohm(p["line"])[0])
                    reach = s["zset_ohm"] / zl
                    if reach > 1 and nxt:
                        zq = abs(ctx.line_ohm(nxt[0]["line"])[0])
                        reach = 1 + min((s["zset_ohm"] - zl) / zq, 1.0)
                else:
                    quantity = "i3i0_ka" if kind == "zero_sequence" else "imax_ka"
                    ftype = "1ph" if kind == "zero_sequence" else "3ph"
                    reach = 1.0 + (remote_reach(ctx, p, nxt[0], s["iset_ka"], quantity, ftype) if nxt else 0.0)
                steps.append(dict(stage=s["stage"], t_s=s["t_s"], reach=min(reach, 2.0 if nxt else 1.0),
                                  setting=s.get("iset_a") or s.get("zset_ohm")))
            out.append(dict(protection=pid, line=p["line"], at=p["at"], length_km=ctx.length(p),
                            next=nxt[0]["id"] if nxt else None, kind=block["name"], steps=steps))
    return out
