"""Validate and publish one immutable set of matching flow sheets and numeric data.

Copyright © 2026 传康Kk. See LICENSE. Report data never leaves this machine.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from .common import Problem, check, fingerprint, save, table
from .drawing import (SOURCES, bad_voltage, describe, direction, figure_id, flow_sheets, fmt,
                      overloaded, xml)


def _required_number(row, key):
    v = row.get(key)
    check(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v),
          f"数值缺失或非法 {row.get('id', '结果')} / {key}")
    return float(v)


def _key(row, field="id"):
    value = row.get(field)
    check(isinstance(value, (str, int)) and not isinstance(value, bool)
          and str(value).strip() and str(value).isprintable(), f"编号非法 {field}")
    return str(value)


def validate(result):
    """Reject incomplete flow records; never treat missing measurements as zero."""
    try:
        json.dumps(result, allow_nan=False, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise Problem("非数值结果、无穷大或 NaN，无法出图") from exc
    check(isinstance(result, dict), "结果应为对象")
    check(result.get("converged") is True, "潮流未收敛，无法发布计算图")
    check(result.get("source") in SOURCES, "计算来源未经识别")
    check(not result.get("stale") and result.get("fresh") is not False,
          "计算结果过期，需重新计算")
    check(result.get("buses") and result.get("branches"), "缺少母线或支路结果")
    check(_required_number(result, "base_mva") > 0, "基准容量应大于零")
    nodes, edges, physical = set(), set(), 0
    for b in result["buses"]:
        uid = _key(b)
        check(uid not in nodes, f"重复母线 {uid}")
        nodes.add(uid)
        physical += not b.get("virtual")
        vm = _required_number(b, "vm")
        check(vm > 0, f"母线 {uid} 电压不能为零或负值")
        _required_number(b, "deg")
        for k in ("pd", "qd", "pg", "qg", "kv", "base_kv", "vmin", "vmax"):
            if b.get(k) is not None:
                _required_number(b, k)
        if b.get("base_kv") is not None:
            check(b["base_kv"] > 0, f"母线 {uid} 基准电压非法")
            if b.get("kv") is not None:
                check(math.isclose(vm*b["base_kv"], b["kv"], abs_tol=1e-5, rel_tol=1e-5),
                      f"母线 {uid} 电压单位不符")
    check(physical, "至少需要一个物理母线")
    loss = 0.
    for e in result["branches"]:
        uid = _key(e)
        check(uid not in edges, f"重复支路 {uid}")
        edges.add(uid)
        i, j = _key(e, "i"), _key(e, "j")
        check(i != j and {i, j}.issubset(nodes), f"支路 {uid} 母线编号错误")
        for k in ("pi", "qi", "pj", "qj", "loss"):
            _required_number(e, k)
        if e.get("load_pct") is not None:
            check(_required_number(e, "load_pct") >= 0, f"支路 {uid} 负载率为负")
        check(e["loss"] >= -1e-5 and math.isclose(e["pi"] + e["pj"], e["loss"],
                                                   abs_tol=1e-5, rel_tol=1e-7),
              f"支路 {uid} 两端注入与损耗不符")
        loss += e["loss"]
    summary = result.get("summary") or {}
    if summary.get("loss_mw") is not None:
        check(math.isclose(_required_number(summary, "loss_mw"), loss,
                           rel_tol=1e-7, abs_tol=1e-5), "支路损耗合计与摘要不符")
    if summary.get("residual_mw") is not None:
        check(abs(_required_number(summary, "residual_mw")) <= 1e-5,
              "有功平衡残差超过 1e-5 MW")
    if result["source"] == "independent-ac":
        check(0 <= _required_number(summary, "max_mismatch_pu") <= 1e-6,
              "最大失配量超过 1e-6 pu")
        active = sum(_required_number(b, "pg") - _required_number(b, "pd")
                     for b in result["buses"])
        check(abs(active-loss-_required_number(summary, "shunt_mw")) <= 1e-5,
              "发电、负荷、支路和并联损耗不平衡")


def audit_sheets(result, svgs):
    """Reparse all SVG geometry and compare physical arrow orientation to exported data."""
    nodes, lines = {}, {}
    mark = fingerprint(result)[:12].upper()
    for svg in svgs:
        root = ET.fromstring(svg)
        check(root.get("data-fingerprint") == mark, "图与结果指纹不一致")
        for g in root.iter():
            if "data-bus" in g.attrib:
                bus = g.attrib["data-bus"]
                check(bus not in nodes, f"图中母线重复 {bus}")
                nodes[bus] = (float(g.attrib["data-vm"]), float(g.attrib["data-deg"]))
            if "data-edge" not in g.attrib:
                continue
            key = g.attrib["data-edge"]
            check(key not in lines, f"图中支路重复 {key}")
            sign = int(g.attrib["data-direction"])
            arrows = [p for p in g if p.get("class") == "flow-arrow"]
            check(len(arrows) == int(bool(sign)), f"箭头数量错误 {key}")
            if arrows:
                tip, a, b = _polygon(arrows[0])
                axis = next((p for p in g if p.tag.endswith("}polyline")), None)
                p, q = ((0., 0.), (1., 0.)) if axis is None else _polygon(axis)[1:3]
                dot = sum((tip[k] - (a[k]+b[k])/2) * (q[k]-p[k]) for k in (0, 1))
                check(dot * sign > 0, f"箭头几何方向不符 {key}")
            lines[key] = (g.get("data-i"), g.get("data-j"), sign,
                          *(float(g.attrib["data-"+f]) for f in ("pi", "qi", "pj", "qj")))
    expected = {str(e["id"]): (str(e["i"]), str(e["j"]), direction(e),
                               e["pi"], e["qi"], e["pj"], e["qj"])
                for e in result["branches"]}
    busvals = {str(b["id"]): (b["vm"], b["deg"]) for b in result["buses"]}
    check(lines == expected and nodes == busvals, "图与结果的母线、端点或功率数据不一致")
    return {"verified_buses": len(nodes), "verified_branches": len(lines),
            "arrows": sum(bool(v[2]) for v in lines.values()), "fingerprint": mark}


def _polygon(element):
    return [tuple(map(float, pair.split(","))) for pair in element.get("points").split()]


def _rows(values, fields, edges):
    out = ["<div class='data'><table><thead><tr>"]
    out.extend(f"<th>{xml(h)}</th>" for _, h in fields)
    out.append("</tr></thead><tbody>")
    for k, row in enumerate(values):
        key = ("e" if edges else "b") + str(k)
        bad = overloaded(row) if edges else bad_voltage(row)
        out.append(f'<tr class="hit{" alert" if bad else ""}" tabindex="0" data-key="{key}">')
        for col, _ in fields:
            val = row.get(col)
            if col == "direction":
                val = describe(row)
            elif col == "id":
                uid = figure_id(val, k, edges)
                val = str(val) if uid == str(val) else f"{uid} · {val}"
            elif col in ("i", "j", "name", "kind", "type"):
                val = str(val) if val is not None else "—"
            else:
                val = fmt(val, 5)
            out.append(f"<td>{xml(val)}</td>")
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def html_report(r, sheets, mode):
    """Escaped data only. No third-party scripts, remote fonts or server required."""
    buses = [("id", "母线"), ("name", "名称"), ("type", "类别"), ("base_kv", "基准 kV"),
             ("vm", "电压 pu"), ("kv", "电压 kV"), ("deg", "相角 °"), ("pg", "发电 MW"),
             ("qg", "发电 Mvar"), ("pd", "负荷 MW"), ("qd", "负荷 Mvar")]
    edges = [("id", "支路"), ("kind", "类别"), ("i", "Ⅰ 端"), ("j", "Ⅱ 端"),
             ("direction", "有功流向"), ("pi", "PⅠ MW"), ("qi", "QⅠ Mvar"), ("pj", "PⅡ MW"),
             ("qj", "QⅡ Mvar"), ("loss", "损耗 MW"), ("load_pct", "负载率 %")]
    notices = list(r.get("warnings", []))
    for change in r.get("q_limits", []):
        notices.append("母线 {} 由 PV 转为 PQ，无功从 {} 调整至 {} Mvar。".format(
            change["bus"], fmt(change["q_before"]), fmt(change["q_after"])))
    if mode == "ledger":
        notices.append("当前拓扑或标签较密，采用分页连接表。每行对应一条独立支路。")
    title = xml(r.get("title") or "潮流计算")
    page = ["""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow,noarchive">
<meta http-equiv="Content-Security-Policy"
content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>""", title, """ · 交流潮流核对</title><style>
*{box-sizing:border-box}body{font:16px/1.65 system-ui,'Microsoft YaHei',sans-serif;
background:#edf3f6;margin:0;color:#112d41}main{width:min(96%,1620px);margin:auto;padding:20px 0 48px}
nav{position:sticky;top:0;z-index:1;display:flex;align-items:center;gap:12px;flex-wrap:wrap;
padding:12px 2%;background:#112d41;color:white;box-shadow:0 3px 9px #1232}
nav strong{letter-spacing:.04em}nav span{font-size:14px;color:#c7dfeb;flex:auto}
button,input,a{font:inherit;font-size:14px}button,input{border-radius:4px;padding:6px 12px;
border:1px solid #b6ced7;background:white;color:#112d41;max-width:100%}
button,a,.hit{cursor:pointer}button:hover{background:#d7f7ed}
figure,section{background:white;margin:0 0 18px;padding:22px;border:1px solid #d5e0e5;border-radius:8px}
figure{padding:0;overflow:auto}svg{display:block;width:100%;min-width:930px;height:auto}
h2{margin:0 0 14px;font-size:21px}p{color:#486273;margin:6px 0}
a{color:#006d67;margin-left:15px;font-weight:500}.code{font:12px/1.6 monospace;overflow-wrap:anywhere}
.data{overflow:auto;max-height:490px}table{width:100%;border-collapse:collapse;font-size:14px;
font-variant-numeric:tabular-nums;white-space:nowrap}td,th{padding:8px 12px;text-align:right;
border-bottom:1px solid #deeaef}td:first-child,th:first-child{text-align:left;font-weight:bold}
th{background:#eef5f6;font-weight:500;position:sticky;top:0}
.alert{color:#a53919}tr.hit:hover,tr.selected{background:#c8f3e9}
svg .hit:hover text,svg .selected text{font-weight:bold;fill:#ac3600;text-decoration:underline}
svg .selected polyline,svg .hit:hover polyline{stroke:#ce5120;stroke-width:6}
svg .selected polygon{fill:#ce5120}
.hit:focus-visible{outline:3px solid #e87935}
summary{cursor:pointer;color:#006d67}.hit{scroll-margin:115px}nav #readout{font-variant-numeric:tabular-nums}
@media(max-width:900px){nav{position:static}figure,section{border-radius:4px}section{padding:14px}}
@media print{nav,button,a,input{display:none}body,main{background:white;padding:0;margin:0;width:100%}
figure{break-after:page;border:0}svg{min-width:0}.data{overflow:visible;max-height:none}
table{font-size:9pt}td,th{padding:4pt}.hit[hidden]{display:table-row}tr{break-inside:avoid}
svg .selected text{fill:inherit;text-decoration:none}}
</style></head><body>
<nav><strong>PSASP Powerflow</strong>
<span id="readout" aria-live="polite">选择图中母线或支路，查看对应数据。点击表格行可返回图中。</span>
<input id="search" type="search" aria-label="筛选数据表" placeholder="筛选数据表…">
<button id="reset">清除选择</button><button id="print">打印</button></nav><main>"""]
    page.extend(f"<figure>{svg}</figure>" for svg in sheets)
    stats = r.get("summary") or {}
    page.extend(["<section><h2>运行核对</h2><p>", xml(SOURCES[r["source"]]),
                 "　·　最大失配 ", fmt(stats.get("max_mismatch_pu"), 9),
                 " pu　·　有功平衡残差 ", fmt(stats.get("residual_mw"), 7), " MW</p>"])
    if notices:
        page.append("<ul>" + "".join(f"<li>{xml(n)}</li>" for n in notices) + "</ul>")
    page.append('<p class="code">SHA-256 · ' + fingerprint(r) + "</p>")
    page.append('<p>数据以数值文件为准，显示值按位数取舍。横线表示缺测或不适用。'
                '<a href="result.json" download>完整结果 JSON</a></p></section>')
    for heading, filename, rows, fields, is_edge in [
            ("支路端功率", "branches.csv", r["branches"], edges, True),
            ("母线数据", "buses.csv", r["buses"], buses, False)]:
        page.append(f'<section><h2>{heading}<a href="{filename}" download>下载 CSV</a></h2>')
        page.append(_rows(rows, fields, is_edge))
        page.append("</section>")
    page.append("""</main><script>
const all = s => [...document.querySelectorAll(s)];
const q = document.getElementById("search"), note = document.getElementById("readout");
const tip = note.textContent;
function clear() {
  all(".selected").forEach(n=>n.classList.remove("selected"));
  note.textContent=tip;
}
function filterRows(){
  const term=q.value.trim().toLowerCase();
  all("tbody tr").forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(term));
}
function pick(n) {
  clear();
  const k=n.dataset.key;
  const linked=all('[data-key="'+k+'"]');
  const target=linked.find(v=>v.tagName.toLowerCase()===(n.closest("svg") ? "tr" : "g"));
  if(target && target.hidden) {q.value="";filterRows();}
  linked.forEach(v=>v.classList.add("selected"));
  const g=linked.find(v=>v.matches("g"));
  note.textContent=g?.querySelector("title")?.textContent||tip;
  target?.scrollIntoView({block:"center",inline:"nearest"});
}
all("[data-key]").forEach(n=>{
  n.addEventListener("click",()=>pick(n));
  n.addEventListener("keydown",e=>{
    if(["Enter"," "].includes(e.key)){e.preventDefault();pick(n);}
  });
});
q.addEventListener("input",filterRows);
document.getElementById("reset").onclick=()=>{q.value="";filterRows();clear();};
document.getElementById("print").onclick=()=>{clear();window.print();};
window.addEventListener("keydown",e=>{if(e.key==="Escape")clear();});
</script></body></html>""")
    return "".join(page)



def _renderer():
    inkscape = shutil.which("inkscape")
    paths = [Path("/Applications/Inkscape.app/Contents/MacOS/inkscape")]
    web = [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
           Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    if sys.platform == "win32":
        for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if os.environ.get(key):
                root = Path(os.environ[key])
                paths.append(root / "Inkscape/bin/inkscape.exe")
                web.extend([root / "Google/Chrome/Application/chrome.exe",
                            root / "Microsoft/Edge/Application/msedge.exe"])
    inkscape = inkscape or next((str(p) for p in paths if p.is_file()), None)
    if inkscape:
        return "inkscape", inkscape
    for name in ("chromium", "chromium-browser", "google-chrome", "msedge", "chrome"):
        if shutil.which(name):
            return "chromium", shutil.which(name)
    browser = next((str(p) for p in web if p.is_file()), None)
    return ("chromium", browser) if browser else (None, None)


def _call(argv):
    subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.PIPE, timeout=50, check=True)


def _render(sheet, exe, engine):
    """Only generated, escaped, network-free content reaches the renderer."""
    with tempfile.TemporaryDirectory(prefix="psasp-figure-") as tmp:
        work = Path(tmp)
        pen, pdf = work / "sheet.png", work / "sheet.pdf"
        if engine == "inkscape":
            for target in (pen, pdf):
                opts = ["--export-width=3840"] if target == pen else ["--export-text-to-path"]
                _call([exe, str(sheet), *opts, "--export-filename="+str(target)])
        else:
            host = work / "sheet.html"
            host.write_text(
                '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
                'content="default-src \'none\'; style-src \'unsafe-inline\'">'
                '<style>@page{size:1920px 1080px;margin:0}html,body,svg{width:1920px;'
                'height:1080px;overflow:hidden;margin:0;display:block}</style>'
                + sheet.read_text(encoding="utf-8"), encoding="utf-8")
            cmd = [exe, "--headless", "--disable-extensions", "--no-first-run",
                   "--disable-background-networking", "--disable-sync", "--disable-gpu",
                   "--user-data-dir="+str(work/"profile"), "--window-size=1920,1080"]
            _call(cmd + ["--force-device-scale-factor=2", "--hide-scrollbars",
                         "--screenshot="+str(pen), host.as_uri()])
            _call(cmd + ["--no-pdf-header-footer", "--print-to-pdf="+str(pdf), host.as_uri()])
        with pen.open("rb") as f:
            hdr = f.read(24)
        check(hdr[:8] == b"\x89PNG\r\n\x1a\n" and len(hdr) == 24
              and struct.unpack(">II", hdr[16:]) == (3840, 2160), "PNG 尺寸校验失败")
        with pdf.open("rb") as f:
            check(f.read(5) == b"%PDF-" and pdf.stat().st_size > 800, "PDF 格式校验失败")
        shutil.copyfile(pen, sheet.with_suffix(".png"))
        shutil.copyfile(pdf, sheet.with_suffix(".pdf"))


def publish(result, dest: Path, layout=None, render=True):
    """Emit verified UTF-8 sheets. Never mix two runs in the same output folder."""
    validate(result)
    mode, svgs = flow_sheets(result, layout)
    audit = audit_sheets(result, svgs)
    html = html_report(result, svgs, mode)
    dest = Path(dest).resolve()
    dest.mkdir(exist_ok=True, parents=True)
    names = ["flow.svg"] + [f"flow-{k+1:03d}.svg" for k in range(1, len(svgs))]
    for file in dest.iterdir():
        check(not file.name.startswith(("flow.", "flow-"))
              and file.name not in {"report.html", "buses.csv", "branches.csv", "result.json",
                                    "figure-audit.json"}, f"已有结果 {file.name}，请使用新目录")
    save(dest / "result.json", result)
    table(dest / "buses.csv", result["buses"])
    table(dest / "branches.csv", result["branches"])
    for name, svg in zip(names, svgs):
        (dest / name).write_text(svg, encoding="utf-8")
    (dest / "report.html").write_text(html, encoding="utf-8")
    audit.update({"mode": mode, "sheets": len(svgs), "renderer": None,
                  "rendered_sheets": 0, "render_notes": []})
    if mode == "ledger":
        audit["render_notes"].append("网络密集或布局冲突，按独立支路绘制分页连接表。")
    if render:
        engine, exe = _renderer()
        if not engine:
            audit["render_notes"].append("未发现 Inkscape 或 Chromium，已保留 SVG 和 HTML。")
        else:
            audit["renderer"] = engine
            for name in names[:12]:
                try:
                    _render(dest / name, exe, engine)
                except (OSError, subprocess.SubprocessError, Problem) as exc:
                    audit["render_notes"].append(
                        f"{name} 渲染失败 ({type(exc).__name__})，请从 SVG 重新导出。")
                    break
                audit["rendered_sheets"] += 1
            if len(names) > 12:
                audit["render_notes"].append("超过 12 页部分保留 SVG，完整数据见表格。")
    save(dest / "figure-audit.json", audit)
    return audit
