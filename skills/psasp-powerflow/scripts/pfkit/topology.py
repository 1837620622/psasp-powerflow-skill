"""Fixed-coordinate topology for small networks. © 2026 传康Kk."""
from __future__ import annotations

from collections import defaultdict
import math
from pathlib import Path

from . import drawing as d
from .common import Problem, check, fingerprint, number
from .report import audit_sheets, validate

# Diagram frame on a fixed-size sheet. Leave room for labels around edge nodes.
FRAME = (40, 148, 1172, 958)
PAPER = "#f7fafb"
EARTH_KM = 6371.0088


def _project(buses, options):
    """Local equirectangular approximation, preserving scale in both axes."""
    mode = options.get("mode", "singleline")
    check(mode in ("geo", "singleline"), "mode 须为 geo 或 singleline")
    raw = options.get("coordinates")
    check(isinstance(raw, dict) and set(raw) == {str(b["id"]) for b in buses},
          "coordinates 必须准确覆盖所有等值节点，含独立星点")
    coords = {}
    for uid, pair in raw.items():
        check(isinstance(pair, (tuple, list)) and len(pair) == 2, f"坐标格式错误 {uid}")
        try:
            x, y = map(number, pair)
        except (ValueError, TypeError, OverflowError) as exc:
            raise Problem(f"坐标需为有限数 {uid}") from exc
        if mode == "geo":
            check(-180 <= x <= 180 and -85 <= y <= 85, f"经纬度超出局部图范围 {uid}")
        else:
            check(max(abs(x), abs(y)) <= 1e9, f"网格坐标超界 {uid}")
        coords[uid] = (x, y)
    check(len(set(coords.values())) == len(coords), "坐标重合，无法区分等值节点")
    xs, ys = zip(*coords.values())
    cx, cy = (max(xs)+min(xs))/2, (max(ys)+min(ys))/2
    dx, dy = max(xs)-min(xs), max(ys)-min(ys)
    if mode == "geo":
        check(dx <= 8 and dy <= 8, "局部经纬图跨度限 8°，不跨日期变更线")
        sx, sy = math.cos(math.radians(cy))*math.pi*EARTH_KM/180, -math.pi*EARTH_KM/180
    else:
        sx = sy = 1.
    check(max(dx*sx, dy*abs(sy)) >= 1e-8, "坐标范围过小")
    scale = 1/max(dx*sx/900, dy*abs(sy)/594)
    pos = {uid: (606+(x-cx)*sx*scale, 552+(y-cy)*sy*scale)
           for uid, (x, y) in coords.items()}
    return coords, pos, scale


def _routes(pos, edges):
    check(all(math.dist(pos[i], pos[j]) >= 132 for i in pos for j in pos if i != j),
          "节点在图纸上过近，请缩小选区或调整电气布局")
    groups = defaultdict(list)
    for k, e in enumerate(edges):
        groups[tuple(sorted((str(e["i"]), str(e["j"]))))].append(k)
    routes, segments = {}, []
    for (i, j), indexes in groups.items():
        p, q = pos[i], pos[j]
        size = math.dist(p, q)
        ux, uy = (q[0]-p[0])/size, (q[1]-p[1])/size
        check(len(indexes) <= 3, f"{i} / {j} 平行回路超过三条")
        for rank, k in enumerate(indexes):
            off = 54*(rank-(len(indexes)-1)/2)
            mid = [d.interpolate(p, q, t) for t in (.17, .83)]
            route = [p, *((x-uy*off, y+ux*off) for x, y in mid), q]
            if str(edges[k]["i"]) != i:
                route.reverse()
            for a, b in zip(route, route[1:]):
                check(all(d.dist(a, b, pt) > 29 for name, pt in pos.items()
                          if name not in (i, j)), f"{edges[k]['id']} 经过无关母线")
                for u, v in segments:
                    if a in (u, v) or b in (u, v):
                        continue
                    crossed = (d.cross(a, b, u)*d.cross(a, b, v) < 0
                               and d.cross(u, v, a)*d.cross(u, v, b) < 0)
                    check(not crossed and min(d.dist(a, b, u), d.dist(a, b, v),
                                              d.dist(u, v, a), d.dist(u, v, b)) >= 5,
                          f"{edges[k]['id']} 与其他接线交叉或过近，请检查所选坐标")
                segments.append((a, b))
            routes[k] = route
    return routes, segments


def _shape(pos, edges):
    routes, segments = _routes(pos, edges)
    occupied = [(x-14, y-25, x+14, y+25) for x, y in pos.values()]
    for route in routes.values():
        for t in (.30, .45, .78):
            x, y = d.interpolate(*route[1:3], t)
            occupied.append((x-14, y-14, x+14, y+14))

    def place(choices, w, h, uid):
        for x, y in choices:
            a, b, c, e = box = (x-w/2, y-h/2, x+w/2, y+h/2)
            if a < FRAME[0]+8 or b < FRAME[1]+8 or c > FRAME[2]-8 or e > FRAME[3]-8:
                continue
            if any(a < u+4 and c > s-4 and b < v+4 and e > t-4 for s, t, u, v in occupied):
                continue
            if any(d.intersects(box, p, q) for p, q in segments):
                continue
            occupied.append(box)
            return x, y
        raise Problem(f"{uid} 周围没有足够的标注空间，请检查布局或改用标准报告")

    nodes, tags = {}, {}
    for uid, (x, y) in pos.items():
        sign = -1 if y < 555 else 1
        offsets = [(0, 63*sign), (0, -63*sign), (102, 0), (-102, 0)]
        offsets.extend((a, b) for b in (58*sign, -58*sign) for a in (85, -85))
        nodes[uid] = place(((x+u, y+v) for u, v in offsets), 160, 56, uid)
    for k in sorted(routes, key=lambda n: math.dist(*routes[n][1:3])):
        p, q = routes[k][1:3]
        size = math.dist(p, q)
        nx, ny = (p[1]-q[1])/size, (q[0]-p[0])/size
        gap = abs(nx)*70 + abs(ny)*20 + 20
        choices = []
        for t in (.5, .32, .68, .15, .85):
            x, y = d.interpolate(p, q, t)
            choices.extend((x+s*nx*gap, y+s*ny*gap) for s in (1, -1))
        # Prefer a label closer to its own branch than to any unrelated wire.
        other = [(a, b) for n, route in routes.items() if n != k
                 for a, b in zip(route, route[1:])]
        choices.sort(key=lambda xy: any(d.dist(a, b, xy) < gap+12 for a, b in other))
        tags[k] = place(choices, 136, 38, edges[k]["id"])
    return pos, routes, nodes, tags

def _scale_bar(scale):
    km = 140/scale
    step = 10**math.floor(math.log10(km))
    length = max(n*step for n in (1, 2, 5) if n*step <= km)
    x = 1120-length*scale
    return [d.line((x, 1012), (1120, 1012), d.INK, 3),
            d.line((x, 1006), (x, 1018), d.INK, 2),
            d.line((1120, 1006), (1120, 1018), d.INK, 2),
            d.text(1120, 1001, f"约 {length:g} km", 16, d.INK, 500, "end")]


def _draw(result, buses, edges, shape, coords, scale, geo):
    tag = fingerprint(result)[:12].upper()
    mode = "geo" if geo else "singleline"
    caption = "地理接线图" if geo else "电气接线简图"
    detail = "局部等距圆柱投影  /  以中心纬线为准" if geo else "按用户网格等比布置  /  无地理比例"
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" '
           f'viewBox="-171 0 1991.111111 1120" data-mode="{mode}" data-fingerprint="{tag}">',
           f'<title>{caption} · {d.xml(result.get("title", ""))}</title>',
           d.rect(-172, -1, 1994, 1122, "#fff"), d.rect(40, 41, 7, 73, d.TEAL),
           d.text(66, 62, f"PSASP POWERFLOW     /     {d.SOURCES[result['source']]}", 17, d.TEAL, 700),
           d.text(65, 108, caption+"    ·    "+d.short(result.get("title", ""), 36), 32, d.INK, 700),
           d.text(1608, 64, tag, 18, d.TEAL, 600, "end", True),
           d.text(1608, 105, detail, 18, d.MUTED, 400, "end"),
           d.rect(40, 148, 1132, 810, PAPER, 10)]
    for x in range(86, 1160, 52):
        for y in range(191, 951, 52):
            out.append(d.circle((x, y), 1.45, "#dae5e9"))
    out.append(d.diagram(buses, edges, shape))
    out.extend([d.rect(1200, 148, 410, 64, d.INK, 7),
                d.text(1220, 189, f"{len(buses):02d}  等值节点", 20, "white", 600),
                d.text(1590, 189, f"{len(edges):02d}  在运支路", 20, "white", 600, "end")])
    spacing = min(80, 744/len(buses))
    for index, bus in enumerate(buses):
        uid = str(bus["id"])
        x, y = coords[uid]
        label = bus["_label"]
        kind = "星点" if bus.get("virtual") else bus.get("type") or "—"
        base = bus.get("base_kv")
        if base:
            kind = f"{base:g} kV  ·  {kind}"
        if uid != label:
            label += "  "+uid
        elif bus.get("name") and uid != bus["name"] and not bus.get("virtual"):
            label += "  "+str(bus["name"])
        row = 212+index*spacing
        coord = (f"λ {x:.5f}°    φ {y:.5f}°" if geo else
                 f"U {d.fmt(bus.get('kv'), 2)} kV    δ {d.fmt(bus['deg'], 2)}°")
        if bus.get("virtual") and not geo:
            coord = f"U {d.fmt(bus['vm'], 4)} pu    δ {d.fmt(bus['deg'], 2)}°"
        out.extend([f'<g {d.attrs(node=uid, x=x, y=y)}>',
                    d.line((1200, row+spacing), (1610, row+spacing)),
                    d.text(1210, row+25, d.short(label, 16), 18, d.element_color(bus), 700),
                    d.text(1599, row+25, kind, 16, d.MUTED, 500, "end"),
                    d.text(1210, row+49, coord, 16, d.MUTED), "</g>"])
    out.extend([d.rect(47, 985, 7, 29, d.BLUE),
                d.text(66, 1006, "母线", 17), d.circle((153, 999), 8, "#fff", d.MUTED, 2),
                d.circle((153, 999), 3, d.MUTED), d.text(171, 1006, "星点", 17),
                d.circle((253, 999), 11, "#fff", d.INK, 2),
                d.circle((266, 999), 11, "none", d.INK, 2),
                d.text(287, 1006, "变压器 / 等值臂", 17),
                d.text(470, 1006, "▶  送端有功 MW", 17, d.INK, 600),
                d.text(655, 1006, "红色表示过载或电压越限", 16, d.RUST),
                d.text(1598, 1006, f"系统基准   {result['base_mva']:g} MVA", 18, d.INK, 600, "end")])
    if geo:
        out.extend(_scale_bar(scale))
        out.extend([d.text(902, 1006, "N", 17, d.INK, 700),
                    '<path d="M926 1015 L936 979 L946 1015 L936 1007Z" fill="#112d41"/>'])
    out.extend([d.line((40, 1044), (1610, 1044)),
                d.text(40, 1082, ("经度 λ 在前，纬度 φ 在后。星点为等值节点。"
                       "接线仅表示电气关系，线路走廊和距离须另行核实。" if geo else
                       "母线标注为电压标幺值。无箭头表示零有功、双端注入或没有明确的单向传输。"),
                       16, d.MUTED),
                d.text(1610, 1082, "传康Kk    /    仅供授权使用", 16, d.MUTED, 500, "end"),
                "</svg>"])
    return "\n".join(out)


def publish(result, dest: Path, options: dict) -> dict:
    """Write one audited vector diagram, with exact user-provided positions."""
    validate(result)
    check(isinstance(options, dict), "制图选项须为对象")
    check(2 <= len(result["buses"]) <= 12 and len(result["branches"]) <= 20,
          "固定图幅限 2 至 12 个等值节点和最多 20 条在运支路")
    mode = options.get("mode", "singleline")
    coords, pos, scale = _project(result["buses"], options)
    buses, edges = d._labels(result["buses"], result["branches"])
    shape = _shape(pos, edges)
    svg = _draw(result, buses, edges, shape, coords, scale, mode == "geo")
    audit = audit_sheets(result, [svg])
    dest = Path(dest)
    dest.mkdir(exist_ok=True, parents=True)
    path = dest / "topology.svg"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(svg)
    return dict(file=path.name, mode=mode, source=result["source"], **audit)
