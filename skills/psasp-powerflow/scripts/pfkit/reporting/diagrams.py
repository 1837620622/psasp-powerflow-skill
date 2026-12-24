"""Standalone vector drawings of the independent study. All distances use the stored line orientation."""
from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
import unicodedata
from xml.sax.saxutils import escape, quoteattr

from ..short_circuit.fault import TYPES

INK = "#000"
FONT = 'font-family="Times New Roman, SimSun, Songti SC, Noto Serif CJK SC, serif"'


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
    w = int(max(800, w, 190 + _width(subtitle, 16), 80 + _width(note, 14)))
    header = [_text(w / 2, 41, title, 25, bold=True),
              _text(32, 77, subtitle, 16, anchor="start"),
              _text(w - 32, 77, "独立计算图", 15, anchor="end"),
              _line(30, 92, w - 30, 92, weight=1.4)]
    footer = [_line(30, h - 49, w - 30, h - 49, weight=1),
              _text(32, h - 21, note, 14, anchor="start")]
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


def _feeders(model, branches, stars):
    """Stack subtrees after the first physical bus fork. Meshes retain interval packing."""
    rank = _order(model, branches)
    flat = rank, [(list(rank), branches)]
    if len(branches) != len(rank) - 1:
        return flat
    parent = {}
    children = defaultdict(list)
    for _, a, b in branches:
        near, far = sorted((a, b), key=rank.get)
        if far in parent or near == far:  # parallel edge, cycle or disconnected component
            return flat
        parent[far] = near
        children[near].append(far)
    fork = next((b for b in rank if len(children[b]) > 1), None)
    if fork is None or fork in stars:
        return flat
    # A feeder and the next feeder can share x positions, never a bus or y coordinate.
    columns, row = {}, {}
    block = {b: i for i, b in enumerate(sorted(children[fork], key=rank.get))}
    groups = [([], []) for _ in block]
    for b in rank:
        row[b] = block[b] if b in block else row.get(parent.get(b), 0)
        buses, _ = groups[row[b]]
        columns[b] = len(buses) + (rank[fork] + 1 if row[b] else 0)
        buses.append(b)
    for e, a, b in branches:
        groups[row[max(a, b, key=rank.get)]][1].append((e, a, b))
    return columns, groups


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
    body.append(_circle(x, y, 6, INK, attrs=f' data-location={quoteattr(loc)}'))
    body.append(f'<path data-fault-cross={quoteattr(loc)} '
                f'd="M{x-4},{y-4} l8,8 M{x-4},{y+4} l8,-8" stroke="{INK}" stroke-width="1.8"/>')


def _source(x, y, supply, symbol, offline):
    attrs = ' stroke-dasharray="5 3"' if offline else ""
    label = supply["id"] + ("   停运" if offline else "")
    if symbol == "S":
        mark = (f'<path data-ac-source={quoteattr(supply["id"])} d="M{x-36},{y} '
                f'c3,-11 6,-11 9,0 s6,11 9,0" fill="none" stroke="{INK}" stroke-width="1.6"/>')
    else:
        mark = _text(x - 27, y + 5, symbol, 15)
    return [_line(x - 27, y, x, y, attrs=attrs), _circle(x - 27, y, 14, INK),
            mark, _text(x + 10, y + 5, label, 15, anchor="start")]


def _load_labels(load, offline):
    if offline:
        return load["id"] + "   停运", ""
    return load["id"], f'{load["p_mw"]:g} MW   {load["q_mvar"]:g} Mvar'


def _taps(x, y, loads):
    """Feeders on one bus share a continuous bar. Arrows indicate model loads, not solved flows."""
    elements = []
    span = sum(width for _, _, width in loads)
    cursor = x - span / 2
    if len(loads) > 1:
        elements.append(_line(cursor + loads[0][2] / 2, y, cursor + span - loads[-1][2] / 2, y, weight=4))
    for load, (tag, rating), width in loads:
        cx = cursor + width / 2
        cursor += width
        dash = "" if rating else ' stroke-dasharray="5 4"'
        elements.extend([_line(cx, y, cx, y + 25, attrs=dash),
                         f'<polygon data-load={quoteattr(load)} points="{cx-6},{y+22} {cx+6},{y+22} {cx},{y+34}" '
                         f'stroke="{INK}" fill="{INK if rating else "white"}"/>',
                         _text(cx, y + 52, tag, 15, bold=True)])
        if rating:
            elements.append(_text(cx, y + 72, rating, 15))
    return elements


def _windings(center, y, item):
    # The H/M/L branches of a three-winding unit are its equivalent star impedances,
    # never three additional two-winding transformers.
    if item.get("parent"):
        return [f'<rect data-star-winding={quoteattr(item["id"])} x="{center-17}" y="{y-6}" '
                f'width="34" height="12" stroke="{INK}" stroke-width="2" fill="white"/>']
    return [_line(center - 21, y, center + 21, y, "white", 4),
            _circle(center - 9, y, 13, INK, attrs=f' data-winding-pair={quoteattr(item["id"])}'),
            _circle(center + 9, y, 13, INK, "none")]


def _branch_label(item):
    if "length_km" in item:
        return f'{item["id"]}   {item["length_km"]:g} km'
    if item.get("parent"):
        return item["id"] + "   " + {"H": "高压侧", "M": "中压侧", "L": "低压侧"}[item["winding"]]
    return f'{item["id"]}   {item["sn_mva"]:g} MVA   {item["vector_group"]}'


def _relay(x, y, label):
    return [f'<rect data-protection={quoteattr(label)} x="{x-6}" y="{y-6}" width="12" height="12" '
            f'fill="white" stroke="{INK}" stroke-width="2"/>', _text(x, y - 14, label, 15, bold=True)]


def _tag(x, y, label):
    """Protection identifier separate from the electrical path."""
    width = _width(label, 14) + 10
    return [f'<rect data-protection={quoteattr(label)} x="{x-width/2}" y="{y-15}" width="{width}" '
            f'height="19" fill="white" stroke="{INK}" stroke-width="1.2"/>', _text(x, y, label, 14)]


def _draw_network(model, path, title, subtitle, currents, faults, protections, out=()):
    branches = [(e, e["from"], e["to"]) for e in model["lines"]]
    branches += [(e, e["hv"], e["lv"]) for e in model["transformers"]]
    stars = {t["star"]: t for t in model.get("transformers3", [])}
    order, groups = _feeders(model, branches, stars)
    supplies = defaultdict(list)
    for key, symbol in (("sources", "S"), ("generators", "G")):
        for s in model[key]:
            supplies[s["bus"]].append((s, symbol))

    def off(e):
        return (not e.get("in_service", True) or e["id"] in out or e["id"].split("#")[0] in out
                or e.get("parent") in out)

    loads = defaultdict(list)
    for load in model.get("loads", []):
        names = _load_labels(load, off(load))
        loads[load["bus"]].append((load["id"], names, max(_width(n, 15) for n in names) + 24))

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
            label = f"{part}   {currents[loc]}" if loc in currents else loc
            points[lid].append((float(part[:-1]) / 100, loc, label))

    # Each bus owns the space directly above its column. Reserve enough clearance for
    # endpoint labels and branch captions separately, including wide Chinese names.
    half = [92] * (max(order.values()) + 1)
    descriptions = {}
    for b in model["buses"]:
        bid = b["id"]
        name = b.get("name") or bid
        star = stars.get(bid)
        if star:
            name = f'{star["id"]}   星形等值'
            detail = f'{star["sn_mva"]:g} MVA   {star["vector_group"]}'
        else:
            detail = (f"{bid}    " if name != bid else "") + f'基准 {b["kv"]:g} kV'
        desc = [(name, 18, "name"), (detail, 15, "detail")]
        if bid in currents:
            desc.append((currents[bid], 16, "current"))
        if bid in faults:
            desc.append((f"故障点   {bid}", 15, "fault"))
        if ("bus", bid) in labels:
            desc.append((labels["bus", bid], 14, "relay"))
        descriptions[bid] = desc
        size = max(_width(s, z) for s, z, _ in desc)
        for s, _ in supplies[bid]:
            size = max(size, 2 * (_width(s["id"] + ("   停运" if off(s) else ""), 15) + 24))
        size = max(size, sum(width for _, _, width in loads[bid]))
        half[order[bid]] = max(half[order[bid]], int(size / 2) + 16)

    # A star equivalent has one protection tag for the physical transformer.
    transformer_tags = {}
    for item in model["transformers"]:
        if item.get("parent") and item.get("winding") != "H":
            continue
        key = ("transformer", item.get("parent", item["id"]))
        if key in labels:
            transformer_tags[item["id"]] = labels[key]
    captions, offsets = {}, {}
    gaps = [a + b for a, b in zip(half, half[1:], strict=False)]
    for e, a, b in branches:
        eid = e["id"]
        label = _branch_label(e) + ("   停运" if off(e) else "")
        captions[eid] = label
        mid = (order[a] + order[b] - 1) // 2
        reserve = _width(label, 15) + 48
        if 0 < len(points[eid]) <= 3:
            reserve = max(reserve, 28 + sum(_width(tag, 13) + 12 for _, _, tag in points[eid]))
        for bus in (a, b):
            relay = labels.get(("line", eid, bus), "")
            delta = 21 + _width(relay, 15) / 2
            offsets[eid, bus] = delta
            if relay:
                edge = order[bus] if order[bus] <= mid else order[bus] - 1
                gaps[edge] = max(gaps[edge], int(4 * delta))
                if edge == mid:
                    reserve = max(reserve, _width(label, 15) + 4 * delta)
        gaps[mid] = max(gaps[mid], int(reserve), int(_width(transformer_tags.get(eid, "")) + 70))
    note = "实线为投运支路，虚线为停运支路。有实心点为连接，跨线处不连接。"
    if stars:
        note += " 星形等值为计算支路。"
    if protections:
        note += " 方框及编号为保护。"
    if faults or any(points.values()):
        note += " 圈内交叉为故障点。"
    if any(loads.values()):
        note += " 负荷值为模型输入。"
    if any(points.values()):
        note += "  百分比自线路定义的首端起算。"
    width = max(800, sum(gaps) + half[0] + half[-1] + 60, int(190 + _width(subtitle, 16)),
                int(80 + _width(note, 14)))
    columns = [half[0] + (width - sum(gaps) - half[0] - half[-1]) / 2]
    for gap in gaps:
        columns.append(columns[-1] + gap)
    xs = {bid: columns[i] for bid, i in order.items()}
    body, bars, dense = [], [], []
    starts, ends, load_ends = {}, {}, {}
    # A fork is shared by several groups. Send its loads below the last connection.
    load_row = {b: i for i, (bids, _) in enumerate(groups) for b in bids}
    for i, (_, edges) in enumerate(groups):
        for _, a, b in edges:
            load_row[a] = load_row[b] = i
    taps = defaultdict(list)
    for b, group in load_row.items():
        if loads[b]:
            taps[group].append(b)
    heading = 132
    for group_index, (bids, edges) in enumerate(groups):
        top = heading + 15 + max(25 * len(descriptions[b]) + 36 * len(supplies[b]) for b in bids)
        for bid in bids:
            starts[bid], ends[bid] = top, top + 27
            x = xs[bid]
            y = top - 34
            for s, symbol in reversed(supplies[bid]):
                body.append(_line(x, y, x, min(y + 36, top)))
                body.extend(_source(x, y, s, symbol, off(s)))
                y -= 36
            y = heading
            for text, size, kind in descriptions[bid]:
                if kind == "relay":
                    body.extend(_tag(x, y, text))
                else:
                    body.append(_text(x, y, text, size, bold=kind in ("name", "fault")))
                y += 25
            if bid in faults:
                _fault(body, x, top - 4, bid)
        y = top + 13
        lanes = _lanes(edges, order)
        for lane in lanes:
            depth = 0
            for lo, hi, e, a, b in lane:
                eid, left, right = e["id"], columns[lo], columns[hi]
                ends[a], ends[b] = y + 14, y + 14
                attrs = f' data-branch={quoteattr(eid)}' + (' stroke-dasharray="8 5"' if off(e) else "")
                # At an unrelated vertical bar or load tap, gap only the crossed
                # conductor. The across branch itself remains geometrically intact.
                body.append(_line(left + 5, y, right - 5, y, "white", 10))
                body.append(_line(xs[a], y, xs[b], y, INK, 2, attrs))
                for bid in (a, b):
                    x = xs[bid]
                    body.append(_circle(x, y, 4.1, INK, INK))
                    key = ("line", eid, bid)
                    if key in labels:
                        body.extend(_relay(x + (1 if x == left else -1) * offsets[eid, bid], y, labels[key]))
                mid = (lo + hi - 1) // 2
                center = (columns[mid] + columns[mid + 1]) / 2
                transformer = "hv" in e
                if transformer:
                    body.extend(_windings(center, y, e))
                    if eid in transformer_tags:
                        body.extend(_tag(center, y + 36, transformer_tags[eid]))
                        depth = max(depth, 40)
                body.append(_text(center, y - (23 if transformer else 14), captions[eid], 15))
                marks = sorted((xs[a] + f * (xs[b] - xs[a]), loc, tag) for f, loc, tag in points[eid])
                if not marks:
                    continue
                # Move dots clear of the relay glyph, without displacing them along the line.
                levels, dots = [], []
                for x, loc, _ in marks:
                    row = next((i for i, last in enumerate(levels) if x - last >= 15), len(levels))
                    if row == len(levels):
                        levels.append(x)
                    levels[row] = x
                    dot_y = y + 17 + 16 * row
                    body.append(_line(x, y + 6, x, dot_y, INK, 1))
                    dots.append((x, dot_y, loc))
                bottom = 17 + 16 * (len(levels) - 1)
                for dot in dots:
                    _fault(body, *dot)
                if len(marks) > 3 or hi - lo > 1:
                    dense.append((eid, marks))
                    depth = max(depth, bottom + 6)
                    continue
                # Spread captions in the same order as the dots, keeping their leaders uncrossed.
                widths = [_width(tag, 13) + 12 for _, _, tag in marks]
                cursor = left + 10
                for i, (x, _, label) in enumerate(marks):
                    cx = max(cursor, min(x - widths[i] / 2, right - 10 - sum(widths[i:]))) + widths[i] / 2
                    cursor = cx + widths[i] / 2
                    body.append(_line(x, dots[i][1] + 6, cx, y + bottom + 23, INK, 1))
                    body.append(_text(cx, y + bottom + 38, label, 13, INK, bold=True))
                depth = max(depth, bottom + 38)
            y += max(58, 33 + depth) if lane is lanes[-1] and taps[group_index] else max(76, 52 + depth)
        if taps[group_index]:
            for b in taps[group_index]:
                load_ends[b] = y - 19
            y += 114
        heading = y - 22
    for bid, x in xs.items():
        if bid in stars:
            bars.append(_line(x, starts[bid] + 13, x, ends[bid] - 14))
        else:
            bars.append(_line(x, starts[bid] - 4, x, ends[bid], weight=5, attrs=f' data-bus={quoteattr(bid)}'))
        if bid in load_ends:
            base = load_ends[bid]
            bars.append(_line(x, ends[bid], x, base))
            body.extend(_taps(x, base, loads[bid]))
    for eid, marks in dense:
        heading = f"{eid}    故障点沿图从左向右排列"
        width = max(width, 80 + _width(heading, 15))
        body.append(_line(30, y - 35, width - 30, y - 35, INK, 1))
        body.append(_text(32, y - 10, heading, 15, INK, "start", True))
        step = max(100, int(max(_width(tag, 14) for _, _, tag in marks)) + 25)
        width = max(width, 70 + step)
        count = int((width - 60) // step)
        for j, (_, _, tag) in enumerate(marks):
            body.append(_text(32 + (j % count) * step, y + 17 + 25 * (j // count), tag, 14, INK, "start"))
        y += 80 + 25 * ((len(marks) - 1) // count)
    _save(path, width, y + 15, title, subtitle, bars + body, note)


def short_circuit_map(model, sc, path, mode=None):
    mode = mode or next(iter(sc["modes"]), None)
    rows = [r for r in sc["faults"] if r["mode"] == mode]
    # One explicit scenario per sheet. Never combine different fault types or impedances.
    cases = list(dict.fromkeys((r["type"], r["zf_ohm"]) for r in rows))
    currents = {}
    subtitle = f"{mode}    无可用短路结果"
    if cases:
        kind, zf = min(cases, key=lambda c: (c[0] != "3ph", c[1] != 0))
        subtitle = f"{mode}    {TYPES.get(kind, kind)}    过渡阻抗 {zf:g} Ω"
        for r in rows:
            if (r["type"], r["zf_ohm"]) == (kind, zf):
                currents[r["location"]] = f'{r["fault_ka"]:.3f} kA'
    out = next((m.get("out", []) for m in model.get("modes", []) if m["name"] == mode), [])
    _draw_network(model, path, "短路电流分布图", subtitle, currents, [], [], set(out))


def protection_map(model, path, faults=()):
    locations = list(dict.fromkeys(_location(loc) for loc in faults))
    title = "故障位置图" if locations else "保护配置图"
    desc = f'{model.get("name", "电网模型")}    {len(model["protections"])} 套保护'
    if locations:
        desc += f"    {len(locations)} 处故障位置"
    _draw_network(model, path, title, desc, {}, locations, model["protections"])


def _extent(reach, length, following):
    """The integer part of reach counts lines, not kilometres or multiples of the first length."""
    if reach is None:
        return None, "范围未给出"
    if reach <= 0:
        return 0, "无连续动作区段"
    if reach > 1 and not following:
        return None, "缺下级长度"
    km = length * min(1, reach) + (following or 0) * max(0, reach - 1)
    return km, f"{km:g} km"


def coordination_curves(setting, path):
    """One distance axis per ordered pair, including forks and legacy single-next data."""
    by_id = {c["protection"]: c for c in setting["curves"]}
    curves = []
    for c in setting["curves"]:
        steps = [s for s in c["steps"] if not s.get("skipped")]
        if steps:
            curves.append(dict(c, steps=steps))
    by_kind = {(c["protection"], c["kind"]): c for c in curves}
    body = []
    top, width = 127, 1180
    peer_patterns = ("12 5", "10 4 2 4", "3 4")
    if not curves:
        body.append(_text(32, top + 20, "没有可绘制的已整定段。", 16, INK, "start"))
        top += 60
    for index, c in enumerate(curves, 1):
        nxt = c.get("next")
        other = by_id.get(nxt, {})
        length = c["length_km"]
        downstream = c.get("next_length_km") or other.get("length_km")
        span = length + (downstream or 0)
        heading = f'{index:02}    {c["kind"]}    {c["protection"]}   {c["line"]}    {length:g} km'
        if nxt:
            heading += f'    →    {nxt}   {c.get("next_line") or other.get("line") or "下级线路"}'
            if downstream:
                heading += f"    {downstream:g} km"
        route = f'起点  {c["at"]}'
        if c.get("far") or other.get("at"):
            route += f'      本线末端  {c.get("far") or other["at"]}    {length:g} km'
        if c.get("protection_type") == "distance":
            route += "      按正序阻抗折算距离，未模拟距离元件动作"
        elif c.get("protection_type") in ("overcurrent", "zero_sequence"):
            fault = "三相短路" if c["protection_type"] == "overcurrent" else "单相接地"
            route += f"      {fault}，各段分别取可用方式下的最大连续范围"
        width = max(width, 70 + _width(heading, 18), 70 + _width(route))
        body.append(f'<g data-panel="{index}" data-protection-id={quoteattr(c["protection"])} data-top="{top}">')
        if index > 1:
            body.append(_line(30, top - 28, width - 30, top - 28, INK, 1))
        body.extend([_text(32, top, heading, 18, INK, "start", True),
                     _text(32, top + 26, route, 14, INK, "start")])
        rows = [(s, False) for s in c["steps"]]
        peer = by_kind.get((nxt, c["kind"]))
        if downstream:
            peer_steps = c.get("next_steps", peer["steps"] if peer else [])
            rows += [(s, True) for s in peer_steps if not s.get("skipped")]
        tmax = max(s["t_s"] for s, _ in rows) or 1
        ph = max(178, 28 * len(rows))
        x0, pw, y0 = 108, 603, top + 83 + ph
        for i in range(5):
            y = y0 - ph * i / 4
            if i:
                body.append(_line(x0, y, x0 + pw, y, INK, .55, ' stroke-dasharray="1.5 4"'))
            body.append(_line(x0 - 5, y, x0, y, weight=1))
            body.append(_text(x0 - 12, y + 5, f"{tmax * i / 4:.6g}", 14, INK, "end"))
        for i in range(6):
            x = x0 + pw * i / 5
            body.append(_line(x, y0, x, y0 + 6, INK, 1))
            body.append(_text(x, y0 + 23, f"{span * i / 5:.6g}", 14, INK))
        body.extend([_text(x0 - 12, top + 60, "时限 / s", 14, INK, "end"),
                     _line(x0, y0, x0 + pw, y0, INK, 1), _line(x0, y0, x0, y0 - ph, INK, 1),
                     _text(x0 + pw, y0 + 48, "距起点 / km", 14, INK, "end")])
        if downstream:
            x = x0 + pw * length / span
            body.append(_line(x, y0, x, y0 - ph - 9, INK, 1, ' stroke-dasharray="14 5 2 5"'))
            body.append(_text(max(x0 + 27, min(x, x0 + pw - 27)), top + 62, "本线末端", 13, INK))
        legend = 762
        stage_width = max(_width("下级 " + s["stage"]) for s, _ in rows)
        time_width = max(_width(f'{s["t_s"]:g} s') for s, _ in rows)
        time_x = max(963, int(legend + 64 + stage_width + time_width))
        mode_x = time_x + 195
        modes = [s.get("reach_mode") for s, _ in rows if s.get("reach_mode")]
        right = time_x + 178
        if modes:
            right = mode_x + max(65, max(_width(m) for m in modes))
            body.append(_text(mode_x, top + 66, "运行方式", 14, INK, "start"))
        width = max(width, right + 40)
        body.extend([_text(legend, top + 66, "保护段", 14, INK, "start"),
                     _text(time_x, top + 66, "时限", 14, INK, "end"),
                     _text(time_x + 36, top + 66, "终点距起点", 14, INK, "start"),
                     _line(legend - 5, top + 43, right + 5, top + 43, weight=1.6),
                     _line(legend - 5, top + 77, right + 5, top + 77, weight=.8),
                     _line(legend - 5, top + 82 + 28 * len(rows), right + 5, top + 82 + 28 * len(rows), weight=1.6)])
        markers = []
        endpoint_count = defaultdict(int)
        for j, (s, lower) in enumerate(rows):
            pattern = peer_patterns[(j - len(c["steps"])) % len(peer_patterns)]
            dash = f' stroke-dasharray="{pattern}"' if lower else ""
            weight = 2.1 if lower else 3.1
            start, reach = (length, s["reach"]) if lower else (0, s["reach"])
            if lower and reach is not None and reach > 0:
                km = start + min(reach, 1) * downstream
                label = ("≥ " if reach > 1 else "") + f"{km:g} km"
            else:
                km, label = _extent(reach, length, downstream)
                if lower and km == 0:
                    km = start
            if km is not None:
                x1, x2 = x0 + pw * start / span, x0 + pw * km / span
                y = y0 - ph * s["t_s"] / tmax
                attrs = (f' data-distance-km="{km}" data-time-s="{s["t_s"]}" data-stage={quoteattr(s["stage"])}'
                         f' data-side="{"peer" if lower else "local"}"' + dash)
                if lower:
                    # Keep a coincident dashed trace distinguishable even in monochrome.
                    body.append(_line(x1, y, x2, y, "white", 6, dash))
                body.append(_line(x1, y, x2, y, INK, weight, attrs))
                # Preserve every endpoint at its true coordinates even when stages coincide.
                count = endpoint_count[x2, y]
                fill = "none" if count else (INK if reach else "white")
                markers.append(_circle(x2, y, 4 + count * 4, INK, fill))
                endpoint_count[x2, y] += 1
            y = top + 100 + 28 * j
            if s.get("reach_mode"):
                body.append(_text(mode_x, y, s["reach_mode"], 14, INK, "start"))
            body.extend([_line(legend, y - 5, legend + 29, y - 5, INK, weight, dash),
                         _text(legend + 39, y, ("下级 " if lower else "本级 ") + s["stage"], 14, INK, "start"),
                         _text(time_x, y, f'{s["t_s"]:g} s', 14, INK, "end"),
                         _text(time_x + 36, y, label, 14, INK, "start")])
        body.extend(markers)
        body.append("</g>")
        top = y0 + 99
    _save(path, width, top + 22, "保护配合曲线", "各支路动作时限及保护范围，距离自本级保护安装处起算。", body,
          "粗实线为本级，断续线为下级。下级只绘至相邻线路末端。空心点表示无连续动作区段，同心圆表示多个终点重合。")
