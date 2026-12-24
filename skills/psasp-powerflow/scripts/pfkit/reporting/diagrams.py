"""Standalone vector drawings of the independent study. All distances use the stored line orientation."""
from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
import unicodedata
from xml.sax.saxutils import escape, quoteattr

from ..short_circuit.fault import TYPES

INK, SLATE, PALE = "#132f46", "#456178", "#c7d6e0"
TEAL, BLUE, RED, OFF = "#00786c", "#195db0", "#bc3525", "#647383"
FONT = 'font-family="Arial, Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif"'


def _width(text, size=14):
    """Conservative advance in common CJK and Latin fallback fonts."""
    return size * sum(1.03 if unicodedata.east_asian_width(c) in "WFA" or c in "WMwm@"
                      else 0.76 if c.isupper() else 0.65 for c in str(text))


def _text(x, y, text, size=14, color=INK, anchor="middle", bold=False):
    weight = ' font-weight="bold"' if bold else ""
    return (f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" fill="{color}"{weight}>'
            f'{escape(str(text))}</text>')


def _line(x, y, x2, y2, color=INK, weight=2, attrs=""):
    return (f'<line x1="{x}" y1="{y}" x2="{x2}" y2="{y2}" stroke="{color}" '
            f'stroke-width="{weight}"{attrs}/>')


def _circle(x, y, r, color, fill="white", attrs=""):
    return f'<circle cx="{x}" cy="{y}" r="{r}" stroke="{color}" stroke-width="2" fill="{fill}"{attrs}/>'


def _save(path, w, h, title, subtitle, body, note):
    w = int(max(800, w, 80 + _width(subtitle, 15), 80 + _width(note, 13)))
    header = [_line(32, 25, 32, 74, TEAL, 5), _text(49, 44, title, 25, INK, "start", True),
              _text(49, 72, subtitle, 15, SLATE, "start"),
              _text(w - 32, 43, "独立计算   /   复核用图", 14, TEAL, "end", True),
              _line(30, 94, w - 30, 94, PALE, 1)]
    footer = [_line(30, h - 49, w - 30, h - 49, PALE, 1), _text(32, h - 21, note, 13, SLATE, "start")]
    Path(path).write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" {FONT}>'
        f'<title>{escape(title)}</title><rect width="100%" height="100%" fill="#fff"/>'
        + "".join(header + body + footer) + "</svg>\n", encoding="utf-8")


def _order(model, branches):
    """Keep radial paths together. A bus gets its own column even on a mesh or isolated island."""
    neighbors = {b["id"]: [] for b in model["buses"]}
    for _, a, b in branches:
        neighbors[a].append(b)
        neighbors[b].append(a)
    order = {}
    for root in [s["bus"] for s in model["sources"] + model["generators"]] + list(neighbors):
        stack = [root]
        while stack:
            node = stack.pop()
            if node not in order:
                order[node] = len(order)
                stack.extend(reversed(neighbors[node]))
    return order


def _lanes(branches, order):
    # Interval packing. Branches sharing only an endpoint may use the same row.
    rows = []
    for item, a, b in sorted(branches, key=lambda x: abs(order[x[1]] - order[x[2]])):
        lo, hi = sorted((order[a], order[b]))
        for row in rows:
            if all(hi <= u or lo >= v for u, v, *_ in row):
                break
        else:
            row = []
            rows.append(row)
        row.append((lo, hi, item, a, b))
    return rows


def _location(loc):
    # Older event files may contain the string form of a position dictionary.
    if isinstance(loc, str) and loc.startswith("{") and loc.endswith("}"):
        try:
            loc = ast.literal_eval(loc)
        except (ValueError, SyntaxError):
            pass
    if isinstance(loc, dict):
        pct = float(loc.get("position", .5))
        return f"{loc['line']}@{pct * 100 if pct <= 1 else pct:g}%"
    return str(loc).strip()


def _fault(body, x, y, loc):
    body.append(_circle(x, y, 5, RED, "white", f' data-location={quoteattr(loc)}'))
    body.append(_circle(x, y, 1, RED, RED))


def _branch_label(item):
    if "length_km" in item:
        return f'{item["id"]}   {item["length_km"]:g} km'
    if item.get("parent"):
        return item["id"] + "   " + {"H": "高压侧", "M": "中压侧", "L": "低压侧"}[item["winding"]]
    return f'{item["id"]}   {item["sn_mva"]:g} MVA   {item["vector_group"]}'


def _relay(x, y, label):
    return [f'<rect x="{x-6}" y="{y-6}" width="12" height="12" fill="white" stroke="{BLUE}" stroke-width="2"/>',
            _text(x, y - 14, label, 14, BLUE, bold=True)]


def _draw_network(model, path, title, subtitle, currents, faults, protections, out=()):
    branches = [(e, e["from"], e["to"]) for e in model["lines"]]
    branches += [(e, e["hv"], e["lv"]) for e in model["transformers"]]
    order = _order(model, branches)
    stars = {t["star"]: t for t in model.get("transformers3", [])}
    supplies = defaultdict(list)
    for key, symbol in (("sources", "S"), ("generators", "G")):
        for s in model[key]:
            supplies[s["bus"]].append((s, symbol))

    def off(e):
        return (not e.get("in_service", True) or e["id"] in out or e["id"].split("#")[0] in out
                or e.get("parent") in out)

    relays = defaultdict(list)
    for p in protections:
        if "line" in p:
            key = ("line", p["line"], p["at"])
        elif "transformer" in p:
            key = ("transformer", p["transformer"])
        else:
            key = ("bus", p["bus"])
        relays[key].append(p["id"])
    labels = {k: " / ".join(ids) for k, ids in relays.items()}
    points = defaultdict(list)
    for loc in dict.fromkeys([*faults, *currents]):
        if loc in order:
            continue
        lid, _, part = loc.rpartition("@")
        if part.endswith("%"):
            points[lid].append((float(part[:-1]) / 100, loc))

    # Each bus owns the space directly above its column. Reserve enough clearance for
    # endpoint labels and branch captions separately, including wide Chinese names.
    half = [92] * len(order)
    descriptions = {}
    for b in model["buses"]:
        bid = b["id"]
        name = b.get("name") or bid
        star = stars.get(bid)
        if star:
            name = f'{star["id"]}  ·  星形等值'
            detail = f'{star["sn_mva"]:g} MVA   {star["vector_group"]}'
        else:
            detail = (f"{bid}   /   " if name != bid else "") + f'{b["kv"]:g} kV'
        desc = [(name, 17, INK), (detail, 14, SLATE)]
        if bid in currents:
            desc.append((currents[bid], 16, RED))
        if bid in faults:
            desc.append((f"故障点   {bid}", 14, RED))
        for key in (("bus", bid), ("transformer", star["id"] if star else None)):
            if key in labels:
                desc.append(("□  " + labels[key], 14, BLUE))
        descriptions[bid] = desc
        size = max(_width(s, z) for s, z, _ in desc)
        for s, _ in supplies[bid]:
            size = max(size, 2 * (_width(s["id"] + (" 停运" if off(s) else "")) + 48))
        half[order[bid]] = max(92, int(size / 2) + 16)

    captions, offsets = {}, {}
    gaps = [a + b for a, b in zip(half, half[1:])]
    for e, a, b in branches:
        eid = e["id"]
        label = _branch_label(e) + ("   停运" if off(e) else "")
        captions[eid] = label
        mid = (order[a] + order[b] - 1) // 2
        reserve = _width(label) + 48
        for bus in (a, b):
            relay = labels.get(("line", eid, bus), "")
            delta = 21 + _width(relay) / 2
            offsets[eid, bus] = delta
            if relay:
                edge = min(order[a], order[b]) if order[bus] < order[b if bus == a else a] else max(order[a], order[b]) - 1
                gaps[edge] = max(gaps[edge], int(4 * delta))
                if edge == mid:
                    reserve = max(reserve, _width(label) + 4 * delta)
        gaps[mid] = max(gaps[mid], int(reserve), int(_width(labels.get(("transformer", eid), "")) + 70))
    width = max(800, sum(gaps) + half[0] + half[-1] + 60, int(80 + _width(subtitle, 15)))
    columns = [half[0] + (width - sum(gaps) - half[0] - half[-1]) / 2]
    for gap in gaps:
        columns.append(columns[-1] + gap)
    xs = {bid: columns[i] for bid, i in order.items()}
    body, bars = [], []
    top = 139 + max(22 * len(descriptions[b]) + 36 * len(supplies[b]) for b in order)
    ends = dict.fromkeys(order, top + 27)
    for bid, x in xs.items():
        y = top - 26
        for s, symbol in reversed(supplies[bid]):
            color = OFF if off(s) else TEAL
            body.append(_line(x, y, x, min(y + 36, top), INK))
            body.append(_line(x - 27, y, x, y, color, 2, ' stroke-dasharray="4 3"' if off(s) else ""))
            body.append(_circle(x - 27, y, 13, color))
            body.append(_text(x - 27, y + 5, symbol, 14, color, bold=True))
            body.append(_text(x + 10, y + 5, s["id"] + (" 停运" if off(s) else ""), 14, color, "start"))
            y -= 36
        for text, size, color in reversed(descriptions[bid]):
            body.append(_text(x, y, text, size, color, bold=color != SLATE))
            y -= 22
        if bid in faults:
            _fault(body, x, top - 4, bid)
    y = top + 13
    for lane in _lanes(branches, order):
        depth = 0
        for lo, hi, e, a, b in lane:
            eid, left, right = e["id"], columns[lo], columns[hi]
            ends[a], ends[b] = y + 14, y + 14
            color = OFF if off(e) else INK
            attrs = f' data-branch={quoteattr(eid)}' + (' stroke-dasharray="8 5"' if off(e) else "")
            body.append(_line(left + 5, y, right - 5, y, "white", 12))
            body.append(_line(xs[a], y, xs[b], y, color, 2.4, attrs))
            for bid in (a, b):
                x = xs[bid]
                body.append(_circle(x, y, 3.2, color, color))
                key = ("line", eid, bid)
                if key in labels:
                    body.extend(_relay(x + (1 if x == left else -1) * offsets[eid, bid], y, labels[key]))
            mid = (lo + hi - 1) // 2
            center = (columns[mid] + columns[mid + 1]) / 2
            transformer = "hv" in e
            if transformer:
                body.append(_circle(center - 8, y, 12, color))
                body.append(_line(center + 5, y, center + 19, y, "white", 4))
                body.append(_circle(center + 8, y, 12, color, "none"))
                if ("transformer", eid) in labels:
                    body.append(_text(center, y + 36, "□  " + labels["transformer", eid], 14, BLUE, bold=True))
                    depth = max(depth, 36)
            body.append(_text(center, y - (23 if transformer else 14), captions[eid], 14, color, bold=True))
            # Leaders preserve the actual fraction even when adjacent fault points are nearly coincident.
            slots, tags = [], []
            for f, loc in sorted(points[eid]):
                x = xs[a] + f * (xs[b] - xs[a])
                label = (loc.split("@")[-1] + "   " + currents[loc]) if loc in currents else loc
                radius = _width(label, 13) / 2 + 7
                # Keep callouts in a single gap to avoid intermediate busbars.
                gap = min(range(lo, hi), key=lambda i: abs((columns[i] + columns[i + 1]) / 2 - x))
                cx = max(columns[gap] + radius + 5, min(x, columns[gap + 1] - radius - 5))
                row = next((i for i, used in enumerate(slots) if all(abs(cx-u) >= radius+r for u, r in used)), len(slots))
                if row == len(slots):
                    slots.append([])
                slots[row].append((cx, radius))
                level = 34 + 23 * row
                body.append(_line(x, y + 5, cx, y + level - 15, RED, 1))
                _fault(body, x, y, loc)
                tags.append(f'<rect x="{cx-radius}" y="{y + level-13}" width="{radius*2}" height="17" fill="white"/>')
                tags.append(_text(cx, y + level, label, 13, RED, bold=True))
                depth = max(depth, level)
            body.extend(tags)
        y += 84 + depth
    for bid, x in xs.items():
        bars.append(_line(x, top - 4, x, ends[bid], INK, 6))
    note = "实线为投运支路，虚线为停运支路。交叉处有圆点表示连接。"
    if protections:
        note += "  蓝色方框标示保护，红色圆点标示故障位置。" if faults else "  蓝色方框标示保护。"
    if points:
        note += "  百分比自线路定义的首端起算。"
    _save(path, width, y + 15, title, subtitle, bars + body, note)


def short_circuit_map(model, sc, path, mode=None):
    mode = mode or next(iter(sc["modes"]), None)
    rows = [r for r in sc["faults"] if r["mode"] == mode]
    # One explicit scenario per sheet. Never combine different fault types or impedances.
    cases = list(dict.fromkeys((r["type"], r["zf_ohm"]) for r in rows))
    currents = {}
    subtitle = f"{mode}    /    无可用短路结果"
    if cases:
        kind, zf = min(cases, key=lambda c: (c[0] != "3ph", c[1] != 0))
        subtitle = f"{mode}    /    {TYPES.get(kind, kind)}    /    过渡阻抗 {zf:g} Ω"
        for r in rows:
            if (r["type"], r["zf_ohm"]) == (kind, zf):
                currents[r["location"]] = f'{r["fault_ka"]:.3f} kA'
    out = next((m.get("out", []) for m in model.get("modes", []) if m["name"] == mode), [])
    _draw_network(model, path, "短路电流分布图", subtitle, currents, [], [], set(out))


def protection_map(model, path, faults=()):
    locations = list(dict.fromkeys(_location(loc) for loc in faults))
    title = "故障位置图" if locations else "保护配置图"
    desc = f'模型接线    /    {len(model["protections"])} 套保护'
    if locations:
        desc += f"    /    {len(locations)} 处故障位置"
    _draw_network(model, path, title, desc, {}, locations, model["protections"])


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
def _svg(width, height, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}"><rect width="100%" height="100%" fill="#fff"/>'
            f'<text x="20" y="28" font-size="18" {FONT}>{escape(title)}</text>{"".join(body)}</svg>\n')


