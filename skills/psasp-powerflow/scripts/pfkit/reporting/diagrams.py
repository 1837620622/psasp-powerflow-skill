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
            label = f"{part}   {currents[loc]}" if loc in currents else loc
            points[lid].append((float(part[:-1]) / 100, loc, label))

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
    gaps = [a + b for a, b in zip(half, half[1:], strict=False)]
    for e, a, b in branches:
        eid = e["id"]
        label = _branch_label(e) + ("   停运" if off(e) else "")
        captions[eid] = label
        mid = (order[a] + order[b] - 1) // 2
        reserve = _width(label) + 48
        if 0 < len(points[eid]) <= 3:
            reserve = max(reserve, 28 + sum(_width(tag, 13) + 12 for _, _, tag in points[eid]))
        for bus in (a, b):
            relay = labels.get(("line", eid, bus), "")
            delta = 21 + _width(relay) / 2
            offsets[eid, bus] = delta
            if relay:
                edge = order[bus] if order[bus] <= mid else order[bus] - 1
                gaps[edge] = max(gaps[edge], int(4 * delta))
                if edge == mid:
                    reserve = max(reserve, _width(label) + 4 * delta)
        gaps[mid] = max(gaps[mid], int(reserve), int(_width(labels.get(("transformer", eid), "")) + 70))
    width = max(800, sum(gaps) + half[0] + half[-1] + 60, int(80 + _width(subtitle, 15)))
    columns = [half[0] + (width - sum(gaps) - half[0] - half[-1]) / 2]
    for gap in gaps:
        columns.append(columns[-1] + gap)
    xs = {bid: columns[i] for bid, i in order.items()}
    body, bars, dense = [], [], []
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
            marks = sorted((xs[a] + f * (xs[b] - xs[a]), loc, tag) for f, loc, tag in points[eid])
            if not marks:
                continue
            # Move dots clear of the relay glyph, without displacing them along the line.
            levels, dots = [], []
            for x, loc, _ in marks:
                row = next((i for i, last in enumerate(levels) if x - last >= 13), len(levels))
                if row == len(levels):
                    levels.append(x)
                levels[row] = x
                dot_y = y + 15 + 14 * row
                body.append(_line(x, y + 6, x, dot_y, RED, 1))
                dots.append((x, dot_y, loc))
            bottom = 15 + 14 * (len(levels) - 1)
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
                body.append(_line(x, dots[i][1] + 5, cx, y + bottom + 23, RED, 1))
                body.append(_text(cx, y + bottom + 38, label, 13, RED, bold=True))
            depth = max(depth, bottom + 38)
        y += 84 + depth
    for bid, x in xs.items():
        bars.append(_line(x, top - 4, x, ends[bid], INK, 6))
    for eid, marks in dense:
        heading = f"{eid}    /    故障点沿图从左向右排列"
        width = max(width, 80 + _width(heading, 15))
        body.append(_line(30, y - 35, width - 30, y - 35, PALE, 1))
        body.append(_text(32, y - 10, heading, 15, SLATE, "start", True))
        step = max(100, int(max(_width(tag, 14) for _, _, tag in marks)) + 25)
        width = max(width, 70 + step)
        count = int((width - 60) // step)
        for j, (_, _, tag) in enumerate(marks):
            body.append(_text(32 + (j % count) * step, y + 17 + 25 * (j // count), tag, 14, RED, "start"))
        y += 80 + 25 * ((len(marks) - 1) // count)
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
    colors = (TEAL, BLUE, "#a95012", "#70439b", "#076985", "#ae275e")
    if not curves:
        body.append(_text(32, top + 20, "没有可绘制的已整定段。", 16, SLATE, "start"))
        top += 60
    for index, c in enumerate(curves, 1):
        nxt = c.get("next")
        other = by_id.get(nxt, {})
        length = c["length_km"]
        downstream = c.get("next_length_km") or other.get("length_km")
        span = length + (downstream or 0)
        heading = f'{index:02}    {c["kind"]}    /    {c["protection"]}    ·    {c["line"]}    {length:g} km'
        if nxt:
            heading += f'    →    {nxt}    ·    {c.get("next_line") or other.get("line") or "下级线路"}'
            if downstream:
                heading += f"    {downstream:g} km"
        route = f'起点  {c["at"]}'
        if c.get("far") or other.get("at"):
            route += f'    /    本线末端  {c.get("far") or other["at"]}    {length:g} km'
        if c.get("protection_type") == "distance":
            route += "    /    按正序阻抗折算距离，未模拟距离元件动作"
        elif c.get("protection_type") in ("overcurrent", "zero_sequence"):
            fault = "三相短路" if c["protection_type"] == "overcurrent" else "单相接地"
            route += f"    /    {fault}，各段分别取可用方式下的最大连续范围"
        width = max(width, 70 + _width(heading, 18), 70 + _width(route))
        if index > 1:
            body.append(_line(30, top - 28, width - 30, top - 28, PALE, 1))
        body.extend([_text(32, top, heading, 18, INK, "start", True),
                     _text(32, top + 26, route, 14, SLATE, "start")])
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
            body.append(_line(x0, y, x0 + pw, y, PALE, 1))
            body.append(_text(x0 - 12, y + 5, f"{tmax * i / 4:.6g}", 13, SLATE, "end"))
        for i in range(6):
            x = x0 + pw * i / 5
            body.append(_line(x, y0, x, y0 + 6, SLATE, 1))
            body.append(_text(x, y0 + 23, f"{span * i / 5:.6g}", 13, SLATE))
        body.extend([_text(x0 - 12, top + 60, "时限 / s", 14, SLATE, "end"),
                     _line(x0, y0, x0 + pw, y0, SLATE, 1), _line(x0, y0, x0, y0 - ph, SLATE, 1),
                     _text(x0 + pw, y0 + 48, "距起点 / km", 14, SLATE, "end")])
        if downstream:
            x = x0 + pw * length / span
            body.append(_line(x, y0, x, y0 - ph - 9, SLATE, 1.5, ' stroke-dasharray="4 4"'))
            body.append(_text(x, top + 62, "本线末端", 13, SLATE))
        legend = 762
        stage_width = max(_width("下级 " + s["stage"]) for s, _ in rows)
        time_width = max(_width(f'{s["t_s"]:g} s') for s, _ in rows)
        time_x = max(963, int(legend + 64 + stage_width + time_width))
        mode_x = time_x + 195
        modes = [s.get("reach_mode") for s, _ in rows if s.get("reach_mode")]
        if modes:
            width = max(width, mode_x + max(65, max(_width(m) for m in modes)) + 40)
            body.append(_text(mode_x, top + 66, "运行方式", 14, SLATE, "start"))
        width = max(width, time_x + 214)
        body.extend([_text(legend, top + 66, "保护段", 14, SLATE, "start"),
                     _text(time_x, top + 66, "时限", 14, SLATE, "end"),
                     _text(time_x + 36, top + 66, "终点距起点", 14, SLATE, "start"),
                     _line(legend, top + 77, width - 32, top + 77, PALE, 1)])
        markers = []
        endpoint_count = defaultdict(int)
        for j, (s, lower) in enumerate(rows):
            color = colors[j % len(colors)]
            dash = ' stroke-dasharray="8 4"' if lower else ""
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
                attrs = f' data-distance-km="{km}"' + dash
                if lower:
                    # Keep a coincident dashed trace distinguishable even in monochrome.
                    body.append(_line(x1, y, x2, y, "white", 5, dash))
                body.append(_line(x1, y, x2, y, color, 3, attrs))
                # Preserve every endpoint at its true coordinates even when stages coincide.
                count = endpoint_count[x2, y]
                fill = "none" if count else (color if reach else "white")
                markers.append(_circle(x2, y, 4 + count * 4, color, fill))
                endpoint_count[x2, y] += 1
            y = top + 100 + 28 * j
            if s.get("reach_mode"):
                body.append(_text(mode_x, y, s["reach_mode"], 14, INK, "start"))
            body.extend([_line(legend, y - 5, legend + 25, y - 5, color, 3, dash),
                         _text(legend + 36, y, ("下级 " if lower else "本级 ") + s["stage"], 14, color, "start", True),
                         _text(time_x, y, f'{s["t_s"]:g} s', 14, INK, "end"),
                         _text(time_x + 36, y, label, 14, INK, "start")])
        body.extend(markers)
        top = y0 + 99
    _save(path, width, top + 22, "保护配合曲线", "分支路时限与保护范围    /    横轴从本级保护安装处起算", body,
          "实线为本级，虚线为下级。下级只绘至相邻线路末端。空心点表示无连续动作区段，同心圆表示多个终点重合。")
