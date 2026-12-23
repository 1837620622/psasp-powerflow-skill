"""Self-contained flow sheets, SVG axes (positive y down). © 2026 传康Kk."""
from __future__ import annotations

from collections import defaultdict
from html import escape
import math
import unicodedata

from .common import check, fingerprint, number

SOURCES = {
    "independent-ac": "独立交流潮流",
    "psasp-native": "PSASP 原生计算",
    "psasp-import": "PSASP 结果导入",
}
INK, MUTED, TEAL, BLUE, RUST, LINE = (
    "#112d41", "#486273", "#006d67", "#245a9a", "#a53919", "#c6d7df")
FONT = "'Noto Sans CJK SC','Microsoft YaHei','PingFang SC','SimHei','WenQuanYi Zen Hei',sans-serif"
NUM = "'DejaVu Sans Mono','Consolas','Menlo',monospace"
EPS = 1e-7


def fmt(value, digits=2, signed=False):
    if value is None:
        return "—"
    v = float(value)
    if v == 0 or (digits <= 5 and abs(v) <= EPS):
        v = 0.
    flag = "+" if signed and v else ""
    if abs(v) >= 100000 or 0 < abs(v) < .5 * 10**(-digits):
        return format(v, f"{flag}.1e")
    return format(v, f"{flag}.{digits}f")


def direction(e):
    """An arrow requires a known sender and a known receiver."""
    if e["pi"] > EPS and e["pj"] < -EPS:
        return 1
    if e["pj"] > EPS and e["pi"] < -EPS:
        return -1
    return 0


def describe(e):
    sign = direction(e)
    i, j = str(e["i"]), str(e["j"])
    if sign == 1:
        return i + " → " + j
    if sign == -1:
        return j + " → " + i
    if e["pi"] > EPS and e["pj"] > EPS:
        return "双端注入"
    if abs(e["pi"]) <= EPS and abs(e["pj"]) <= EPS:
        return "零有功"
    return "无单向流"


def bad_voltage(b):
    return not b.get("virtual") and (
        (b.get("vmin") is not None and b["vm"] < b["vmin"])
        or (b.get("vmax") is not None and b["vm"] > b["vmax"])
    )


def overloaded(e):
    return (e.get("load_pct") or 0) > 100.000001


def short(s, limit):
    s, width = str(s), 0
    for k, c in enumerate(s):
        width += 2 if unicodedata.east_asian_width(c) in "WF" else 1
        if width > limit:
            return s[:max(1, k-1)] + "…"
    return s


def figure_id(value, index, branch):
    """Guarantee a distinct, short identifier even when native names share a prefix."""
    uid = str(value)
    if short(uid, 6) != uid or uid.startswith("#"):
        return "#" + ("L" if branch else "B") + str(index + 1)
    return uid


def _labels(buses, edges):
    ids = {str(b["id"]): figure_id(b["id"], k, False) for k, b in enumerate(buses)}
    nodes = [dict(b, _label=ids[str(b["id"])]) for b in buses]
    lines = [dict(e, _label=figure_id(e["id"], k, True), _i=ids[str(e["i"])],
                  _j=ids[str(e["j"])]) for k, e in enumerate(edges)]
    return nodes, lines


def xml(s):
    return escape(str(s), quote=True)


def attrs(**values):
    return " ".join(f'data-{key}="{xml(v)}"' for key, v in values.items())


def text(x, y, s, size=18, color=INK, weight=400, anchor="start", mono=False):
    fam = NUM if mono and str(s).isascii() else FONT
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{fam}" font-size="{size}" '
            f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{xml(s)}</text>')


def line(p, q, color=LINE, width=1):
    return (f'<line x1="{p[0]:.1f}" y1="{p[1]:.1f}" x2="{q[0]:.1f}" '
            f'y2="{q[1]:.1f}" stroke="{color}" stroke-width="{width}"/>')


def rect(x, y, w, h, color, r=0):
    return (f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'rx="{r}" fill="{color}"/>')


def circle(p, r, fill, stroke="none", width=0):
    return (f'<circle cx="{p[0]:.1f}" cy="{p[1]:.1f}" r="{r}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{width}"/>')


def arrow(p, u, color, size=10):
    x, y = p
    a, b = u
    pts = [(x+a*size, y+b*size), (x-a*size-.63*b*size, y-b*size+.63*a*size),
           (x-a*size+.63*b*size, y-b*size-.63*a*size)]
    return '<polygon class="flow-arrow" points="' + " ".join(
        f"{x:.2f},{y:.2f}" for x, y in pts) + f'" fill="{color}"/>'


def interpolate(p, q, t):
    return tuple(x+t*(y-x) for x, y in zip(p, q))


def cross(p, q, r):
    return (q[0]-p[0])*(r[1]-p[1]) - (q[1]-p[1])*(r[0]-p[0])


def dist(p, q, r):
    a, b = q[0]-p[0], q[1]-p[1]
    t = ((r[0]-p[0])*a + (r[1]-p[1])*b) / max(1e-9, a*a+b*b)
    return math.dist(r, interpolate(p, q, max(0., min(1., t))))


def intersects(box, p, q):
    lo, hi = 0., 1.
    for a, b, lower, upper in zip(p, q, box[:2], box[2:]):
        if abs(a-b) < 1e-9:
            if not lower <= a <= upper:
                return False
        else:
            ts = (lower-a)/(b-a), (upper-a)/(b-a)
            lo, hi = max(lo, min(ts)), min(hi, max(ts))
    return lo <= hi


def candidates(buses, edges, layout):
    ids = [str(b["id"]) for b in buses]
    adj = {i: set() for i in ids}
    for e in edges:
        i, j = str(e["i"]), str(e["j"])
        adj[i].add(j)
        adj[j].add(i)
    if layout:
        check(isinstance(layout, dict), "layout 应为母线编号到 [x, y] 的映射")
        pts = {}
        for k, v in layout.items():
            if str(k) not in adj:
                continue
            check(isinstance(v, (tuple, list)) and len(v) == 2, f"母线 {k} 坐标格式错误")
            pts[str(k)] = tuple(map(number, v))
        for b in buses:
            k = str(b["id"])
            if k not in pts and b.get("virtual") and adj[k] and adj[k].issubset(pts):
                pts[k] = tuple(sum(pts[t][xy] for t in sorted(adj[k]))/len(adj[k])
                               for xy in (0, 1))
        check(set(ids) == set(pts), "layout 未覆盖全部母线")
        yield pts
        return
    if len(ids) == 2:
        yield {ids[0]: (0, 0), ids[1]: (1, 0)}
        return

    def dfs(k, order):
        order.append(k)
        for v in sorted(adj[k], key=lambda j: (len(adj[j]), j)):
            if v not in order:
                dfs(v, order)

    # Relax a few rotated circular embeddings using deterministic spring forces.
    for start in ids[:4]:
        order = []
        for k in [start] + ids:
            if k not in order:
                dfs(k, order)
        for turn in (0, .5):
            pts = {k: complex(math.sin((i+turn)*math.tau/len(order)),
                              -math.cos((i+turn)*math.tau/len(order)))
                   for i, k in enumerate(order)}
            yield {k: (z.real, z.imag) for k, z in pts.items()}
            for step in range(50):
                next_pts = {}
                for k, z in pts.items():
                    force = 0j
                    for j, v in pts.items():
                        if j != k:
                            d = max(1e-5, abs(v-z))
                            force += (v-z) * ((d if j in adj[k] else 0) - .8/(d*d))
                    next_pts[k] = z+min(.09, .11/(1+step/40)/max(1e-6, abs(force)))*force
                pts = next_pts
            yield {k: (z.real, z.imag) for k, z in pts.items()}


def geometry(buses, edges, points):
    """Return None if this topology cannot carry every label without a collision."""
    def scale(v, span, lo, hi):
        low, high = min(span), max(span)
        return (v-low)/(high-low)*(hi-lo)+lo if high != low else (lo+hi)/2

    xs, ys = zip(*points.values())
    pos = {k: (scale(x, xs, 157, 1040), scale(y, ys, 335, 816))
           for k, (x, y) in points.items()}
    if any(math.dist(pos[i], pos[j]) < 124 for i in pos for j in pos if i != j):
        return None
    groups = defaultdict(list)
    for k, e in enumerate(edges):
        groups[tuple(sorted((str(e["i"]), str(e["j"]))))].append(k)
    lines, segments = {}, []
    for (a, b), indices in groups.items():
        p, q = pos[a], pos[b]
        length = math.dist(p, q)
        ux, uy = (q[0]-p[0])/length, (q[1]-p[1])/length
        for r, k in enumerate(indices):
            offset = (r-(len(indices)-1)/2)*60
            mid = []
            for t in (.18, .82):
                x, y = interpolate(p, q, t)
                mid.append((x-uy*offset, y+ux*offset))
            route = [p, *mid, q]
            if str(edges[k]["i"]) != a:
                route.reverse()
            lines[k] = route
            for u, v in zip(route, route[1:]):
                if any(dist(u, v, pos[m]) < 28 for m in pos if m not in (a, b)):
                    return None
                for s, t in segments:
                    if cross(u, v, s)*cross(u, v, t) < -1e-6 and cross(s, t, u)*cross(s, t, v) < -1e-6:
                        return None
                segments.append((u, v))
    occupied = [(x-13, y-23, x+13, y+23) for x, y in pos.values()]

    def place(proposals, w, h):
        for x, y in proposals:
            box = (x-w/2, y-h/2, x+w/2, y+h/2)
            x0, y0, x1, y1 = box
            if x0 < 55 or x1 > 1142 or y0 < 238 or y1 > 926:
                continue
            if any(x0 < c+3 and x1 > a-3 and y0 < d+3 and y1 > b-3
                   for a, b, c, d in occupied):
                continue
            if any(intersects(box, p, q) for p, q in segments):
                continue
            occupied.append(box)
            return x, y

    nodes, labels = {}, {}
    for b in buses:
        key = str(b["id"])
        x, y = pos[key]
        offsets = [(0, -60), (0, 60), (97, 0), (-97, 0),
                   (-84, -59), (84, -59), (84, 59), (-84, 59)]
        if y > 750:
            offsets[:2] = offsets[1::-1]
        node = place(((x+u, y+v) for u, v in offsets), 154, 60)
        if node is None:
            return None
        nodes[key] = node
    for k in sorted(lines, key=lambda j: math.dist(*lines[j][1:3])):
        p, q = lines[k][1:3]
        length = math.dist(p, q)
        a, b = (q[0]-p[0])/length, (q[1]-p[1])/length
        nx, ny = -b, a
        if (abs(ny) >= .5 and ny > 0) or (abs(ny) < .5 and nx < 0):
            nx, ny = -nx, -ny
        proposals = []
        for t in (.5, .32, .68, .18, .82):
            x, y = interpolate(p, q, t)
            for f in (1, -1):
                gap = 66*abs(nx) + 16*abs(ny) + 18
                proposals.append((x+gap*f*nx, y+gap*f*ny))
        label = place(proposals, 132, 34)
        if label is None:
            return None
        labels[k] = label
    return pos, lines, nodes, labels


def key_group(key, title, extra=""):
    return (f'<g class="hit" data-key="{key}" tabindex="0" role="button" '
            f'aria-label="{xml(title)}" {extra}><title>{xml(title)}</title>')


def element_color(b):
    if bad_voltage(b):
        return RUST
    if b.get("virtual"):
        return MUTED
    kv = b.get("base_kv")
    if kv is None:
        return INK
    return BLUE if kv >= 200 else TEAL if kv >= 35 else "#7e4890"


def edge_color(e):
    return RUST if overloaded(e) else "#284e66"


def branch_group(e, k):
    detail = (f"{e['id']}   {e['i']} / {e['j']}   {describe(e)}   "
              f"Pi {fmt(e['pi'], 5)}    Qi {fmt(e['qi'], 5)}    "
              f"Pj {fmt(e['pj'], 5)}    Qj {fmt(e['qj'], 5)}")
    fields = attrs(edge=e["id"], i=e["i"], j=e["j"], pi=e["pi"], qi=e["qi"],
                   pj=e["pj"], qj=e["qj"], direction=direction(e))
    return key_group(f"e{k}", detail, fields)


def diagram(buses, edges, shape):
    pos, lines, nodes, labels = shape
    out = []
    for k, e in enumerate(edges):
        c, s, route = edge_color(e), direction(e), lines[k]
        p, q = route[1:3]
        length = math.dist(p, q)
        a, b = (q[0]-p[0])/length, (q[1]-p[1])/length
        points = " ".join(f"{x:.2f},{y:.2f}" for x, y in route)
        out.extend([branch_group(e, k), f'<polyline points="{points}" fill="none" '
                    f'stroke="{c}" stroke-linejoin="round" stroke-width="3.3"/>'])
        if e.get("kind") in ("2W", "3W", "transformer"):
            x, y = interpolate(p, q, .30)
            out.append(circle((x, y), 11, "white", c, 2.6))
            out.append(circle((x+13*a, y+13*b), 11, "none", c, 2.6))
        if s:
            out.append(arrow(interpolate(p, q, .78), (a*s, b*s), c))
        x, y = labels[k]
        out.append(rect(x-66, y-16, 132, 32, "#fff1ea" if overloaded(e) else "#eaf2f5", 5))
        badge = e["_label"]
        out.append(text(x-58, y+6, badge, 16 if len(badge) <= 4 else 13, c, 700))
        sent = fmt(e["pi"] if s == 1 else e["pj"]) if s else describe(e)
        out.append(text(x+58, y+6, sent, 17 if len(sent) <= 6 else 13, INK, 600, "end", True))
        out.append("</g>")
    for k, b in enumerate(buses):
        i = str(b["id"])
        x, y = pos[i]
        lx, ly = nodes[i]
        c = element_color(b)
        label = b["_label"]
        if b.get("virtual"):
            label += "  星点"
        elif b.get("name") not in (None, "", i):
            label += "  "+str(b["name"])
        out.append(key_group(f"b{k}", f"{i}  {b.get('name') or ''}   {b['vm']:.6f} pu   {b['deg']:.4f}°",
                             attrs(bus=i, vm=b["vm"], deg=b["deg"])))
        if b.get("virtual"):
            out.append(circle((x, y), 9, "#fff", c, 3))
            out.append(circle((x, y), 3, c))
        else:
            out.append(rect(x-5, y-20, 10, 40, c, 1))
        out.append(text(lx, ly-4, short(label, 13), 21, c, 700, "middle"))
        out.append(text(lx, ly+21, fmt(b["vm"], 4)+" pu", 18, INK, 400, "middle", True))
        out.append("</g>")
    return "\n".join(out)



def _summary(r):
    buses, edges = r["buses"], r["branches"]
    actual = [b for b in buses if not b.get("virtual")]
    loss = sum(e["loss"] for e in edges)
    count = len(r.get("warnings", []))
    code = fingerprint(r)[:12].upper()
    limits = f"{min(b['vm'] for b in actual):.4f} – {max(b['vm'] for b in actual):.4f}"
    return code, len(actual), len(edges), loss, limits, count


def masthead(r, index, pages, dense, summary):
    code, n_bus, n_edge, loss, limits, count = summary
    base = r.get("base_mva")
    subtitle = f"基准容量 {base:g} MVA" if base is not None else "基准容量未提供"
    if pages > 1:
        subtitle += f"   ·   第 {index+1} / {pages} 页"
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" '
        f'viewBox="0 0 1920 1080" lang="zh-CN" data-sheet="{index+1}" '
        f'data-source="{xml(r["source"])}" data-fingerprint="{code}">',
        f'<title>{xml(r.get("title") or "潮流计算")}  |  {SOURCES[r["source"]]}</title>',
        '<desc>有功方向以送端指向受端，功率以各端向支路注入为正。数据见同目录的 CSV。</desc>',
        rect(0, 0, 1920, 1080, "#ffffff"),
        rect(58, 40, 7, 90, TEAL),
        text(88, 62, "交流潮流分布图     /     "+SOURCES[r["source"]]+"     /     "+subtitle,
             19, MUTED, 500),
        text(86, 123, short(r.get("title") or "潮流计算", 34), 42, INK, 700),
        line((58, 158), (1862, 158), INK, 2),
        text(58, 207, "支路连接与两端功率" if dense else "母线与支路", 25, INK, 700),
        text(1138, 206, "有功 MW   /   无功 Mvar" if dense else
             "母线电压标幺值   /   支路送端有功 MW", 18, MUTED, 400, "end"),
        line((58, 225), (1140, 225)),
        line((1170, 183), (1170, 932)),
        line((58, 959), (1862, 959), INK, 1.6),
        text(58, 996, "Ⅰ、Ⅱ 为支路建模端序，P、Q 均以母线向支路注入为正。"
             "箭头从送端指向受端，零有功及同号支路不标单向箭头。", 18, MUTED),
        text(58, 1036, "功率单位 MW / Mvar，电压单位 pu / kV。星点不参与母线电压范围统计，"
             "横线表示缺测。#B、#L 对应母线及支路表行号。", 17, MUTED),
        text(1862, 998, f"指纹   {code}", 17, MUTED, 400, "end"),
        text(1862, 1036, "PSASP Powerflow    /    传康Kk", 17, INK, 600, "end"),
    ]
    chips = [(880, "母线 / 支路", f"{n_bus} / {n_edge}", INK),
             (1086, "支路有功损耗 · MW", fmt(loss, 3), INK),
             (1350, "电压范围 · pu", limits, INK),
             (1698, "计算状态", f"收敛 · {count} 项提示" if count else "已收敛",
              RUST if count else TEAL)]
    for x, name, val, color in chips:
        out.extend([text(x, 63, name, 17, MUTED, 500),
                    text(x, 117, val, 24 if x == 1698 else 30, color, 700)])
    return out


def columns(columns_spec, y, values, color=INK, weight=400, size=17, numeric=0):
    parts = []
    for j, ((x, anchor), s) in enumerate(zip(columns_spec, values)):
        # Size to the actual available cell width for large signed values.
        font = min(size, 125/max(len(s), 1)) if j >= numeric and s.isascii() else size
        parts.append(text(x, y, s, round(font, 1), color, weight, anchor, j >= numeric))
    return parts


def panel(buses, edges):
    out = [text(1201, 207, "支路端功率", 25, INK, 700),
           text(1862, 206, "有功 MW     /     无功 Mvar", 18, MUTED, 400, "end"),
           line((1201, 225), (1862, 225))]
    specs = [(1205, "start"), (1302, "start"), (1551, "end"),
             (1653, "end"), (1755, "end"), (1857, "end")]
    out.extend(columns(specs, 257, ["支路", "Ⅰ / Ⅱ", "PⅠ", "QⅠ", "PⅡ", "QⅡ"],
                       MUTED, 600, 17, 6))
    for k, e in enumerate(edges):
        y = 286 + (282/max(len(edges), 7)) * k
        c = RUST if overloaded(e) else INK
        out.extend([key_group(f"e{k}", str(e["id"])), line((1201, y-17), (1862, y-17))])
        values = [e["_label"], e["_i"] + " / " + e["_j"]]
        values += [fmt(e[f], 2, True) for f in ("pi", "qi", "pj", "qj")]
        out.extend(columns(specs, y+6, values, c, 500, 17, 2))
        out.append("</g>")
    out.extend([text(1201, 611, "母线电压", 25, INK, 700),
                text(1862, 610, "额定 kV     /     实际 kV     /     相角 °", 18, MUTED, 400, "end"),
                line((1201, 627), (1862, 627))])
    specs = [(1205, "start"), (1408, "end"), (1552, "end"),
             (1715, "end"), (1857, "end")]
    out.extend(columns(specs, 657, ["母线", "额定", "标幺值", "实际", "相角"], MUTED, 600, 17, 5))
    for k, b in enumerate(buses):
        c = RUST if bad_voltage(b) else INK
        y = 690 + (252/max(len(buses), 6)) * k
        out.append(key_group(f"b{k}", str(b["id"])))
        out.append(line((1201, y-18), (1862, y-18)))
        out.append(rect(1205, y-10, 5, 18, element_color(b), 1))
        out.extend([text(1221, y+6, b["_label"], 17, c, 600)])
        values = [fmt(b.get("base_kv"), 1), fmt(b["vm"], 4), fmt(b.get("kv"), 2), fmt(b["deg"], 3, True)]
        out.extend(columns(specs[1:], y+6, values, c, 500, 17))
        out.append("</g>")
    return "\n".join(out)


def ledger(r, page, size=12):
    """Unambiguous rank-preserving fallback for crowded or nonplanar topologies."""
    out = []
    specs = [(60, "start"), (239, "start"), (422, "start"),
             (703, "end"), (844, "end"), (985, "end"), (1138, "end")]
    out.extend(columns(specs, 266,
                       ["支路", "Ⅰ 端", "Ⅱ 端", "PⅠ", "QⅠ", "PⅡ", "QⅡ"], MUTED, 600, 18, 7))
    for k, e in enumerate(r["branches"][page*size:(page+1)*size], page*size):
        y = 306 + (k % size)*54
        s = direction(e)
        out.extend([branch_group(e, k), line((58, y-25), (1140, y-25))])
        if s:
            out.extend([line((325, y), (392, y), edge_color(e), 2.7),
                        arrow((359, y), (s, 0), edge_color(e), 8)])
        else:
            out.append(text(359, y+5, describe(e), 13, MUTED, 500, "middle"))
        values = [e["_label"], e["_i"], e["_j"]]
        values += [fmt(e[f], 3, True) for f in ("pi", "qi", "pj", "qj")]
        out.extend(columns(specs, y+6, values, RUST if overloaded(e) else INK, 400, 18, 3))
        out.append("</g>")
    out.extend([text(1201, 207, "母线电压与相角", 25, INK, 700),
                line((1201, 225), (1862, 225))])
    bs = [(1218, "start"), (1410, "end"), (1555, "end"), (1718, "end"), (1857, "end")]
    out.extend(columns(bs, 266, ["编号", "基准 kV", "标幺值", "实际 kV", "相角 °"], MUTED, 600, 18, 5))
    for k, b in enumerate(r["buses"][page*size:(page+1)*size], page*size):
        y = 306 + (k % size)*54
        out.extend([key_group(f"b{k}", str(b["id"]), attrs(bus=b["id"], vm=b["vm"], deg=b["deg"])), line((1201, y-25), (1862, y-25)),
                    rect(1201, y-11, 5, 20, element_color(b))])
        values = [b["_label"], fmt(b.get("base_kv"), 1), fmt(b["vm"], 4),
                  fmt(b.get("kv"), 2), fmt(b["deg"], 3, True)]
        out.extend(columns(bs, y+6, values, RUST if bad_voltage(b) else INK, 400, 17, 1))
        out.append("</g>")
    return "\n".join(out)


def flow_sheets(r, layout=None):
    buses, edges = r["buses"], r["branches"]
    shape = None
    summary = _summary(r)
    buses, edges = _labels(buses, edges)
    r = dict(r, buses=buses, branches=edges)
    if len(buses) <= 9 and len(edges) <= 10:
        for pts in candidates(buses, edges, layout):
            shape = geometry(buses, edges, pts)
            if shape:
                break
    if shape:
        out = masthead(r, 0, 1, False, summary)
        out.extend([diagram(buses, edges, shape), panel(buses, edges), "</svg>"])
        return "network", ["\n".join(out)]
    count = math.ceil(max(len(buses), len(edges))/12)
    sheets = []
    for page in range(count):
        out = masthead(r, page, count, True, summary)
        out.extend([ledger(r, page), "</svg>"])
        sheets.append("\n".join(out))
    return "ledger", sheets
