"""SVG drawings: short-circuit distribution, protection configuration, coordination curves, fault marks."""
from __future__ import annotations

from xml.sax.saxutils import escape

FONT = 'font-family="SimSun, Microsoft YaHei, Songti SC, Noto Sans CJK SC, serif" fill="#000"'


def layout(model):
    """Layer buses by electrical distance from the sources."""
    adj = {b["id"]: [] for b in model["buses"]}
    for x in model["lines"]:
        adj[x["from"]].append(x["to"])
        adj[x["to"]].append(x["from"])
    for t in model["transformers"]:
        adj[t["hv"]].append(t["lv"])
        adj[t["lv"]].append(t["hv"])
    roots = [s["bus"] for s in model["sources"] + model["generators"]] or [model["buses"][0]["id"]]
    layer, queue = {}, []
    for r in roots:
        if r not in layer:
            layer[r] = 0
            queue.append(r)
    while queue:
        b = queue.pop(0)
        for n in adj[b]:
            if n not in layer:
                layer[n] = layer[b] + 1
                queue.append(n)
    for b in adj:
        layer.setdefault(b, max(layer.values(), default=0) + 1)
    rows = {}
    pos = {}
    for b in [x["id"] for x in model["buses"]]:
        k = layer[b]
        pos[b] = (100 + k * 220, 110 + rows.get(k, 0) * 130)
        rows[k] = rows.get(k, 0) + 1
    width = 200 + (max(layer.values()) + 1) * 220
    height = 180 + max(rows.values()) * 130
    return pos, width, height


def _svg(width, height, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}"><rect width="100%" height="100%" fill="#fff"/>'
            f'<text x="20" y="28" font-size="18" {FONT}>{escape(title)}</text>{"".join(body)}</svg>\n')


def _network(model, pos, labels, marks=(), prot=None):
    body = []
    for x in model["lines"]:
        (x1, y1), (x2, y2) = pos[x["from"]], pos[x["to"]]
        dash = "" if x.get("in_service", True) else ' stroke-dasharray="6 4"'
        body.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#000" stroke-width="2"{dash}/>')
        body.append(f'<text x="{(x1 + x2) / 2}" y="{(y1 + y2) / 2 + 20}" font-size="12" text-anchor="middle" {FONT}>'
                    f'{escape(x["id"])} {x["length_km"]:g}km</text>')
    for t in model["transformers"]:
        (x1, y1), (x2, y2) = pos[t["hv"]], pos[t["lv"]]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        body.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#000" stroke-width="2"/>')
        body.append(f'<circle cx="{mx - 7}" cy="{my}" r="11" fill="#fff" stroke="#000" stroke-width="2"/>')
        body.append(f'<circle cx="{mx + 7}" cy="{my}" r="11" fill="none" stroke="#000" stroke-width="2"/>')
        body.append(f'<text x="{mx}" y="{my - 18}" font-size="12" text-anchor="middle" {FONT}>{escape(t["id"])} '
                    f'{t["sn_mva"]:g}MVA {escape(t["vector_group"])}</text>')
    for s in model["sources"] + model["generators"]:
        x, y = pos[s["bus"]]
        body.append(f'<circle cx="{x - 50}" cy="{y}" r="14" fill="#fff" stroke="#000" stroke-width="2"/>')
        body.append(f'<line x1="{x - 36}" y1="{y}" x2="{x - 22}" y2="{y}" stroke="#000" stroke-width="2"/>')
        body.append(f'<text x="{x - 50}" y="{y + 5}" font-size="12" text-anchor="middle" {FONT}>'
                    f'{"S" if s in model["sources"] else "G"}</text>')
    for b in model["buses"]:
        x, y = pos[b["id"]]
        body.append(f'<line x1="{x - 22}" y1="{y}" x2="{x + 22}" y2="{y}" stroke="#000" stroke-width="6"/>')
        body.append(f'<text x="{x}" y="{y - 14}" font-size="13" text-anchor="middle" {FONT}>'
                    f'{escape(b["name"])} {b["kv"]:g}kV</text>')
        if labels.get(b["id"]):
            body.append(f'<text x="{x}" y="{y + 22}" font-size="12" text-anchor="middle" {FONT}>'
                        f'{escape(labels[b["id"]])}</text>')
    for p in prot or []:
        if not p.get("line"):
            continue
        line = next(x for x in model["lines"] if x["id"] == p["line"])
        a, b = pos[p["at"]], pos[line["to"] if p["at"] == line["from"] else line["from"]]
        x, y = a[0] + (b[0] - a[0]) * 0.22, a[1] + (b[1] - a[1]) * 0.22
        body.append(f'<rect x="{x - 7}" y="{y - 7}" width="14" height="14" fill="#fff" stroke="#000" stroke-width="2"/>')
        body.append(f'<text x="{x}" y="{y + 24}" font-size="11" text-anchor="middle" {FONT}>{escape(p["id"])}</text>')
    for loc, (x, y) in marks:
        body.append(f'<path d="M{x - 8},{y - 8} L{x + 8},{y + 8} M{x - 8},{y + 8} L{x + 8},{y - 8}" '
                    f'stroke="#000" stroke-width="3"/>')
        body.append(f'<text x="{x}" y="{y - 14}" font-size="11" text-anchor="middle" {FONT}>k:{escape(loc)}</text>')
    return body


def _point(model, pos, loc):
    if loc in pos:
        return pos[loc]
    name, _, pct = str(loc).partition("@")
    line = next((x for x in model["lines"] if x["id"] == name), None)
    if line is None or not pct.endswith("%"):
        return None
    f = float(pct[:-1]) / 100
    (x1, y1), (x2, y2) = pos[line["from"]], pos[line["to"]]
    return x1 + (x2 - x1) * f, y1 + (y2 - y1) * f


def short_circuit_map(model, sc, path, mode=None):
    pos, w, h = layout(model)
    mode = mode or (sc["modes"][0] if sc["modes"] else None)
    labels = {}
    for r in sc["faults"]:
        if r["mode"] == mode and r["location"] in pos and r["type"] == "3ph" and r["zf_ohm"] == 0:
            labels[r["location"]] = f"I(3)={r['fault_ka']:.3f}kA"
    marks = [(r["location"], _point(model, pos, r["location"])) for r in sc["faults"]
             if r["mode"] == mode and r["location"] not in pos and r["type"] == "3ph"]
    marks = [(n, p) for n, p in marks if p]
    with open(path, "w", encoding="utf-8") as f:
        f.write(_svg(w, h, _network(model, pos, labels, marks), f"短路电流分布图（{mode}，三相短路）"))


def protection_map(model, path, faults=()):
    pos, w, h = layout(model)
    marks = [(loc, _point(model, pos, loc)) for loc in faults]
    labels = {b["id"]: "" for b in model["buses"]}
    with open(path, "w", encoding="utf-8") as f:
        f.write(_svg(w, h, _network(model, pos, labels, [(n, p) for n, p in marks if p], model["protections"]),
                     "保护配置图" + ("与故障位置" if faults else "")))


def coordination_curves(setting, path):
    curves = [c for c in setting["curves"] if c["steps"]]
    kinds = sorted({c["kind"] for c in curves})
    panel_h, width = 260, 860
    height = 60 + panel_h * max(len(kinds), 1)
    body = []
    for n, kind in enumerate(kinds):
        top = 50 + n * panel_h
        group = [c for c in curves if c["kind"] == kind]
        span = max(sum(c["length_km"] for c in group), 1.0)
        tmax = max(max(s["t_s"] for s in c["steps"]) for c in group) * 1.15 + 0.1
        x0, y0, pw, ph = 70, top + 200, width - 120, 170

        def X(km, x0=x0, pw=pw, span=span):
            return x0 + km / span * pw

        def Y(t, y0=y0, ph=ph, tmax=tmax):
            return y0 - t / tmax * ph
        body.append(f'<text x="{x0}" y="{top + 10}" font-size="14" {FONT}>{escape(kind)} 阶梯时限特性</text>')
        body.append(f'<line x1="{x0}" y1="{y0}" x2="{x0 + pw}" y2="{y0}" stroke="#000"/>')
        body.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0 - ph}" stroke="#000"/>')
        body.append(f'<text x="{x0 - 8}" y="{y0 - ph}" font-size="11" text-anchor="end" {FONT}>t/s</text>')
        body.append(f'<text x="{x0 + pw}" y="{y0 + 30}" font-size="11" text-anchor="end" {FONT}>距离/km</text>')
        start, lengths = {}, {}
        offset = 0.0
        for c in group:
            start[c["protection"]] = offset
            lengths[c["protection"]] = c["length_km"]
            body.append(f'<text x="{X(offset)}" y="{y0 + 16}" font-size="11" {FONT}>{escape(c["at"])}</text>')
            offset += c["length_km"]
        for t in sorted({round(s["t_s"], 2) for c in group for s in c["steps"]}):
            body.append(f'<text x="{x0 - 6}" y="{Y(t) + 4}" font-size="10" text-anchor="end" {FONT}>{t:g}</text>')
        dashes = ["", ' stroke-dasharray="6 3"', ' stroke-dasharray="2 3"']
        for i, c in enumerate(group):
            s0 = start[c["protection"]]
            nxt = lengths.get(c["next"], 0.0) if c.get("next") else 0.0
            for s in c["steps"]:
                reach = s["reach"] if s["reach"] is not None else 1.0
                end = s0 + min(reach, 1.0) * c["length_km"] + max(reach - 1.0, 0.0) * nxt
                body.append(f'<line x1="{X(s0)}" y1="{Y(s["t_s"])}" x2="{X(end)}" y2="{Y(s["t_s"])}" stroke="#000" '
                            f'stroke-width="2"{dashes[i % 3]}/>')
                body.append(f'<line x1="{X(end)}" y1="{Y(s["t_s"]) - 4}" x2="{X(end)}" y2="{Y(s["t_s"]) + 4}" stroke="#000"/>')
                body.append(f'<text x="{X(s0) + 3}" y="{Y(s["t_s"]) - 4}" font-size="10" {FONT}>'
                            f'{escape(c["protection"])} {escape(s["stage"])}</text>')
    with open(path, "w", encoding="utf-8") as f:
        f.write(_svg(width, height, body, "保护配合曲线"))
