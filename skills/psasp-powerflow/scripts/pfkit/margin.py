"""Uniform load ramps with AC operating-limit screening. © 2026 传康Kk."""
from __future__ import annotations

import math
from decimal import Decimal
from pathlib import Path

from . import ac
from .common import Problem, check, fingerprint, number
from .drawing import INK, MUTED, RUST, TEAL, circle, fmt, line, rect, short, text, xml

COLORS = ("#1767a1", "#008374", "#8249a8", "#ce681b", "#ad3f62", "#36516a")
STATUS = {"CLEAR": "扫描点均正常", "BRACKETED": "已定位告警区间",
          "INITIAL_LIMIT": "起点已越限", "INITIAL_FAILED": "起点求解失败"}
LABELS = {"OK": "正常", "LIMIT": "越限", "FAILED": "求解失败"}


def _range(options):
    allowed = {"start", "stop", "step", "tolerance", "monitors"}
    check(isinstance(options, dict) and set(options) <= allowed, "负荷扫描参数名称错误")
    a, b, step, tol = (number(options.get(k, v)) for k, v in [
        ("start", 1), ("stop", 2), ("step", .1), ("tolerance", .001)])
    check(0 <= a < b <= 10 and b-a >= 1e-8 and 1e-6 <= step <= 10 and 1e-8 <= tol <= 1,
          "系数在 0 至 10 内递增，跨度至少 1e-8，步长 1e-6 至 10，容差 1e-8 至 1")
    # Decimal arithmetic prevents a rounded endpoint from being sampled twice.
    a, b, step = map(lambda x: Decimal(str(x)), (a, b, step))
    intervals = math.ceil((b-a)/step)
    check(intervals <= 200, "初始扫描最多 200 个区间")
    return [float(a+i*step) for i in range(intervals)] + [float(b)], tol


def _point(case, factor, demand, monitors, stage):
    row = dict(factor=factor, demand_mw=demand[0]*factor, demand_mvar=demand[1]*factor,
               stage=stage, status="FAILED", min_vm=None, max_vm=None, min_bus=None,
               loss_mw=None, max_load_pct=None, q_limited="", detail="")
    row.update({"vm_"+key: None for key in monitors})
    try:
        result = ac.solve(ac.perturb(case, factor))
    except Problem as exc:
        row["detail"] = str(exc)
        return row
    vm = {b["id"]: b["vm"] for b in result["buses"] if not b["virtual"]}
    loading = [e["load_pct"] for e in result["branches"] if e["load_pct"] is not None]
    limits = [r["bus"] for r in result["q_limits"]]
    row.update(status="LIMIT" if result["warnings"] else "OK", min_vm=min(vm.values()),
               max_vm=max(vm.values()), min_bus=min(vm, key=vm.get),
               loss_mw=result["summary"]["loss_mw"],
               max_load_pct=max(loading, default=None), q_limited=" / ".join(limits),
               detail=" / ".join(result["warnings"]))
    row.update({"vm_"+key: vm[key] for key in monitors})
    return row


def _scan(case, options):
    grid, tol = _range(options)
    _, buses, _, _, _ = ac.prepare(case)
    real = {b["id"]: b for b in buses if not b.get("virtual")}
    ids = [k for k, b in real.items() if b["type"] != "SLACK"] or list(real)
    selection = options.get("monitors", ids[:6])
    check(isinstance(selection, list) and 1 <= len(selection) <= 6, "指定 1 至 6 条监测母线")
    monitors = [ac.ident(s) for s in selection]
    check(len(set(monitors)) == len(monitors) and set(monitors) <= real.keys(),
          "监测编号须为存在且不重复的物理母线")
    demand = tuple(math.fsum(b[k] for b in buses) for k in ("pd", "qd"))
    check(any(b["pd"] or b["qd"] for b in buses), "算例中没有可增长的负荷")
    check(demand[0] >= 0, "有功负荷总量不能为负")
    rows, first = [], None
    for factor in grid:
        row = _point(case, factor, demand, monitors, "grid")
        if row["status"] != "OK" and first is None:
            first = len(rows)
        rows.append(row)
        if row["status"] == "FAILED":
            break
    bracket = None
    status = "CLEAR"
    if first == 0:
        status = "INITIAL_"+rows[0]["status"]
    elif first is not None:
        status = "BRACKETED"
        lo, hi = rows[first-1], rows[first]
        while hi["factor"]-lo["factor"] > tol:
            f = (lo["factor"]+hi["factor"])/2
            row = _point(case, f, demand, monitors, "refine")
            rows.append(row)
            if row["status"] == "OK":
                lo = row
            else:
                hi = row
        bracket = dict(lower=lo["factor"], upper=hi["factor"], lower_mw=lo["demand_mw"],
                       upper_mw=hi["demand_mw"], width=hi["factor"]-lo["factor"],
                       upper_status=hi["status"], detail=hi["detail"])
    rows.sort(key=lambda r: r["factor"])
    alert = next((r for r in rows if r["status"] != "OK"), None)
    valid = [r for r in rows if r["status"] != "FAILED"]
    summary = dict(start=grid[0], stop=grid[-1], tolerance=tol, samples=len(rows),
                   converged=len(valid), last_sample=rows[-1]["factor"],
                   first_alert_factor=alert["factor"] if alert else None,
                   first_alert_detail=alert["detail"] if alert else "",
                   base_demand_mw=demand[0], base_demand_mvar=demand[1])
    return dict(model="uniform-ac-load-scan", source="independent-ac", status=status,
                input_hash=fingerprint(case), monitors=monitors, bracket=bracket,
                summary=summary, rows=rows,
                caveat="均匀负荷扫描仅定位采样点间的运行约束变化。未收敛不等于物理稳定极限。")


def _ticks(values):
    low, high = min(values), max(values)
    span = max(.01, high-low)
    unit = 10**math.floor(math.log10(span/6))
    step = next(k*unit for k in (1, 2, 2.5, 5, 10) if k*unit >= span/6)
    first, last = math.floor((low-.045*span)/step), math.ceil((high+.045*span)/step)
    return [k*step for k in range(first, last+1)]


def _precision(step, minimum):
    if step <= 0:
        return minimum
    return min(10, max(minimum, math.ceil(-math.log10(step))))


def _span(out, x, y, name, value, color=INK):
    out.append(text(x, y, name, 18, MUTED, 500))
    out.append(text(x, y+47, value, 28, color, 700))


def _svg(case, data):
    rows, monitors = data["rows"], data["monitors"]
    summary, bracket = data["summary"], data["bracket"]
    good = [r for r in rows if r["status"] != "FAILED"]
    alert = next((r for r in rows if r["status"] != "OK"), None)
    names = {ac.ident(b["id"]): str(b.get("name") or "") for b in case["buses"]}
    title = str(case.get("title") or "静态电压分析")
    status = data["status"]
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" '
           'viewBox="0 0 1920 1080" lang="zh-CN" data-source="independent-ac" '
           f'data-input="{data["input_hash"]}">',
           f'<title>{xml(title)} · 负荷增长与母线电压</title>',
           f'<desc>{xml(data["caveat"])}</desc>', rect(0, 0, 1920, 1080, "#fff"),
           rect(58, 40, 7, 88, TEAL),
           text(86, 62, "静态电压分析     /     独立交流潮流     /     均匀负荷增长", 19, MUTED, 500),
           text(84, 122, short(title, 33), 41, INK, 700),
           line((58, 159), (1862, 159), INK, 2)]
    _span(out, 893, 65, "计划扫描倍数", f'{summary["start"]:g} – {summary["stop"]:g}')
    _span(out, 1167, 65, "收敛点 / 试算点", f'{len(good)} / {len(rows)}')
    _span(out, 1440, 65, "扫描状态", STATUS[status], RUST if alert else TEAL)
    mw = summary["base_demand_mw"]
    x0, x1, y0, y1 = 155, 1308, 281, 850
    a, b = summary["start"], summary["stop"]

    def px(f):
        return x0+(x1-x0)*(f-a)/(b-a)

    out.extend([text(58, 218, "P–V 曲线" if mw else "负荷倍数与电压", 27, INK, 700),
                text(x1, 218, "母线电压   /   pu", 18, MUTED, 500, "end"),
                line((1367, 190), (1367, 926))])
    values = [r["vm_"+k] for r in good for k in monitors]
    ticks = _ticks(values) if values else [.90, .95, 1, 1.05, 1.10]

    def py(v):
        return y1-(v-ticks[0])/(ticks[-1]-ticks[0])*(y1-y0)

    for val in ticks:
        out.extend([line((x0, py(val)), (x1, py(val)), "#d4e1e7", 1.4),
                    text(x0-18, py(val)+7, fmt(val, 3), 18, MUTED, 400, "end", True)])
    digits = _precision((mw or 1)*(b-a)/5, 2 if mw else 3)
    for i in range(6):
        f = a+(b-a)*i/5
        x = px(f)
        out.extend([line((x, y0), (x, y1), "#e1e9ed"),
                    text(x, y1+35, f"{(mw or 1)*f:.{digits}f}",
                         17 if digits < 6 else 14, MUTED, 400, "middle", True)])
    out.extend([line((x0, y0), (x0, y1), MUTED, 1.6), line((x0, y1), (x1, y1), MUTED, 1.6),
                text((x0+x1)/2, y1+77, "总有功负荷   /   MW" if mw else "负荷倍数",
                     21, INK, 500, "middle")])
    if alert:
        x = px(alert["factor"])
        out.extend([f'<line x1="{x:.2f}" y1="{y0}" x2="{x:.2f}" y2="{y1}" '
                    f'stroke="{RUST}" stroke-dasharray="7 7" stroke-width="2.2"/>',
                    text(max(x0+75, min(x1-75, x)), y0-17,
                         "首次"+LABELS[alert["status"]], 18, RUST, 600, "middle")])
    if not good:
        out.extend([rect(425, 494, 631, 104, "#fff4ef", 6),
                    text(740, 555, "无收敛样本，未绘制电压曲线", 24, RUST, 600, "middle")])
    out.extend([text(1404, 218, "监测母线", 26, INK, 700),
                text(1862, 216, "首、末收敛点   /   pu", 17, MUTED, 500, "end"),
                line((1404, 241), (1862, 241))])
    for idx, key in enumerate(monitors):
        field = "vm_"+key
        color = COLORS[idx]
        dash = ' stroke-dasharray="11 6"' if idx % 2 else ""
        out.append(f'<g data-bus="{xml(key)}"><title>{xml(key)}</title>')
        pieces = []
        for r in rows:
            if r[field] is None:
                if pieces:
                    pieces.append("")
                continue
            x, y = px(r["factor"]), py(r[field])
            cmd = "L" if pieces and pieces[-1] else "M"
            pieces.append(f"{cmd}{x:.3f},{y:.3f}")
        if pieces:
            out.append(f'<path d="{" ".join(pieces)}" stroke="{color}" stroke-width="3.7" '
                       f'fill="none" stroke-linejoin="round"{dash}/>')
        for r in good:
            event = r is alert
            if not event and r is not good[-1] and r is not good[0] and (
                    r["stage"] != "grid" or len(rows) > 50):
                continue
            x, y = px(r["factor"]), py(r[field])
            out.append(f'<g data-factor="{r["factor"]}" data-vm="{r[field]}">'
                       f'<title>{xml(key)}  ×{r["factor"]:.6g}   {r[field]:.6f} pu</title>')
            out.extend([circle((x, y), 6 if event else 3.9, "white", color, 2.5), "</g>"])
        ly = 281+idx*50
        title = key if names[key] in ("", key) else key+"  "+names[key]
        pair = (fmt(good[0][field], 4)+"  /  "+fmt(good[-1][field], 4)) if good else "—"
        out.extend([f'<line x1="1406" y1="{ly}" x2="1450" y2="{ly}" '
                    f'stroke="{color}" stroke-width="4"{dash}/>',
                    text(1463, ly+6, short(title, 15), 18, color, 600),
                    text(1862, ly+6, pair, 17, INK, 400, "end", True), "</g>"])
    out.extend([line((1404, 575), (1862, 575)),
                text(1404, 621, "首个告警区间", 25, INK, 700)])
    if bracket:
        places = _precision(bracket["width"], 6)
        decimals = _precision(bracket["width"]*mw, 3)
        span = f'{bracket["lower"]:.{places}f} – {bracket["upper"]:.{places}f} 倍'
        label = (f'{bracket["lower_mw"]:.{decimals}f} – {bracket["upper_mw"]:.{decimals}f} MW'
                 if mw else "总有功为零，按负荷倍数显示")
        note = "下界正常，上界"+LABELS[bracket["upper_status"]]+"。"
    elif alert:
        span, label, note = "起点无正常下界", f"起点 {a:g} 倍", "请先核对起始工况。"
    else:
        span, label, note = "未观察到告警", "全部试算点均收敛。", "未测试区间仍需另行核实。"
    out.extend([text(1404, 681, span, 26, RUST if alert else TEAL, 700),
                text(1404, 722, short(label, 36), 20, MUTED),
                text(1404, 784, note, 19, INK, 500),
                text(1404, 822, short(alert["detail"], 41) if alert else "", 18, RUST, 500),
                text(1404, 903, "精确试算值与限值记录见数据表。", 17, MUTED),
                line((58, 959), (1862, 959), INK, 1.6),
                text(58, 996, "有功、无功负荷同比例变化。虚线竖标指向首个告警样本，求解失败处不补点、不连线。", 18, MUTED),
                text(58, 1036, data["caveat"], 18, MUTED),
                text(1862, 998, "算例指纹   "+data["input_hash"][:12].upper(), 17, MUTED, 400, "end"),
                text(1862, 1036, "PSASP Powerflow    /    传康Kk", 17, INK, 600, "end"),
                "</svg>"])
    return "\n".join(out)


def publish(case, dest, options):
    """Return sorted table rows; the service handles CSV, JSON, rendering and sealing."""
    data = _scan(case, options)
    folder = Path(dest)
    folder.mkdir(parents=True, exist_ok=True)
    svg = _svg(case, data)
    with (folder / "margin.svg").open("x", encoding="utf-8") as stream:
        stream.write(svg)
    return data
