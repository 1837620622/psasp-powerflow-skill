"""Read-only parser, aesthetic auditor and topology-preserving beautifier for PSASP 7.x .slg single-line diagrams.

Only edits a *new* copy, never touches originals, and asserts exact byte length,
record counts and wire connectivity set {(elem_id, term, bus_id)} before returning.
"""
from __future__ import annotations

import stat
import struct
from pathlib import Path

from .common import _physical, check


def _read_slg_bytes(path: Path) -> bytes:
    info = _physical(path)
    check(info is not None and stat.S_ISREG(info.st_mode) and info.st_size <= 64_000_000,
          "SLG 文件不存在、为链接或超过 64 MB")
    return path.read_bytes()

HEADER_SIZE = 3747
TAIL_SIZE = 36
LABEL_STRIDE = 222
_MAGIC_PREFIX = b"psasp70-"

# Record layout: header count offset, kind, record size, label start, label count, bus trailing trim.
_SPECS = (
    (3466, "bus", 637, 165, 2, True),
    (3468, "generator", 628, 157, 2, False),
    (3470, "load", 850, 157, 3, False),
    (3472, "acline", 1294, 157, 5, False),
    (3476, "transformer_2w", 1294, 157, 5, False),
    (3480, "transformer_3w", 2544, 297, 10, False),
    (3488, "pcap", 1072, 157, 4, False),
)
_KNOWN_COUNT_OFFSETS = frozenset({s[0] for s in _SPECS} | {3504})
_WIRE_COUNT_OFFSET = 3504
_FONT_SIZE_OFFSET = 3634 - 8  # <int32 size><int32 style><GBK font name>
_VALID_FONTS = frozenset({
    "宋体", "新宋体", "黑体", "仿宋", "楷体", "微软雅黑",
    "SimSun", "NSimSun", "Times New Roman", "Arial", "Tahoma",
})


def _read_cstr(buf: bytes, start: int, maxlen: int = 64) -> str:
    raw = buf[start:start + maxlen].split(b"\0", 1)[0]
    return raw.decode("gb18030", errors="replace").strip()


def _text_bbox(tx: int, ty: int, text: str, font_pt: int = 10) -> tuple[float, float, float, float]:
    """Conservative axis-aligned bounding box in SLG canvas pixels for a label string."""
    scale = max(font_pt, 8) / 10.0
    width = 0.0
    for ch in text:
        width += (12.5 if ord(ch) > 127 else 6.8) * scale
    width = max(width, 14.0 * scale)
    height = 14.0 * scale
    return float(tx), float(ty - height * 0.85), float(tx + width), float(ty + height * 0.15)


def _rect_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 1.0) -> bool:
    return (a[0] - pad < b[2] and a[2] + pad > b[0]
            and a[1] - pad < b[3] and a[3] + pad > b[1])


def _seg_hits_rect(p1: tuple[int, int], p2: tuple[int, int], r: tuple[float, float, float, float], pad: float = 2.0) -> bool:
    """精确 Liang-Barsky 线段与轴对齐矩形（含外扩 pad）相交检测。"""
    x1, y1 = float(p1[0]), float(p1[1])
    x2, y2 = float(p2[0]), float(p2[1])
    xmin, ymin, xmax, ymax = r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - xmin), (dx, xmax - x1), (-dy, y1 - ymin), (dy, ymax - y1)):
        if p == 0.0:
            if q < 0.0:
                return False
        else:
            t = q / p
            if p < 0.0:
                if t > t1:
                    return False
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return False
                if t < t1:
                    t1 = t
    return t0 <= t1


def _decode_header_font(header: bytes) -> dict:
    size, style = struct.unpack_from("<ii", header, _FONT_SIZE_OFFSET)
    font_name = _read_cstr(header, _FONT_SIZE_OFFSET + 8, 32)
    valid = (6 <= size <= 36 and font_name in _VALID_FONTS)
    return dict(size=size, style=style, name=font_name, editable=valid)


def _decode_label_font(rec: bytearray, text_offset: int) -> dict:
    """Decode per-label Qt4 QFont fields stored at [text_offset - 91 .. text_offset - 19]."""
    if text_offset < 91:
        return dict(font_name="", font_size=None, font_weight=None, font_editable=False)
    font_name = _read_cstr(rec, text_offset - 91, 64)
    font_size, font_weight = struct.unpack_from("<ii", rec, text_offset - 27)
    valid = (font_name in _VALID_FONTS and 6 <= font_size <= 36 and 1 <= font_weight <= 99)
    return dict(
        font_name=font_name,
        font_size=font_size if valid else None,
        font_weight=font_weight if valid else None,
        font_editable=valid,
    )


def parse_slg(data: bytes) -> dict:
    """Parse a PSASP 7.x psasp70-1.0.6 .slg binary buffer losslessly."""
    check(len(data) >= HEADER_SIZE + TAIL_SIZE, "SLG 文件过短，无法解析")
    header = bytearray(data[:HEADER_SIZE])
    magic = _read_cstr(header, 0, 32)
    check(magic.encode("ascii", errors="ignore").startswith(_MAGIC_PREFIX),
          f"暂不支持的 SLG 头部版本：{magic!r}")
    for off in range(3464, 3512, 2):
        val = struct.unpack_from("<H", header, off)[0]
        if val and off not in _KNOWN_COUNT_OFFSETS:
            raise ValueError(f"SLG 头部偏移 {off} 存在未适配元件类型（数量 {val}），保留原件不改写")

    pos = HEADER_SIZE
    elements = []
    elem_by_id = {}
    for off, kind, size, label_start, label_count, trim_last in _SPECS:
        count = struct.unpack_from("<H", header, off)[0]
        for idx in range(count):
            rec_len = size - (1 if trim_last and idx == count - 1 else 0)
            check(pos + rec_len <= len(data) - TAIL_SIZE, f"SLG 元件 {kind}[{idx}] 越界")
            rec = bytearray(data[pos:pos + rec_len])
            pos += rec_len
            rid, num, seq, x, y = struct.unpack_from("<5i", rec, 28)
            width = struct.unpack_from("<h", rec, 6)[0] if kind == "bus" else 0
            direction = rec[9]
            labels = []
            for j in range(label_count):
                a = label_start + j * LABEL_STRIDE
                if a + 121 <= len(rec):
                    txt = _read_cstr(rec, a, 64)
                    dx, dy = struct.unpack_from("<ii", rec, a + 78)
                    tx, ty = struct.unpack_from("<ii", rec, a + 113)
                    lf = _decode_label_font(rec, a)
                    labels.append(dict(index=j, offset=a, text=txt, dx=dx, dy=dy, tx=tx, ty=ty, **lf))
            name = labels[0]["text"] if labels and labels[0]["text"] else f"{kind}_{num}"
            entry = dict(kind=kind, rid=rid, num=num, seq=seq, name=name,
                         x=x, y=y, width=width, direction=direction,
                         labels=labels, raw=rec)
            elements.append(entry)
            if kind == "bus":
                elem_by_id[rid] = entry
            else:
                elem_by_id.setdefault(rid, entry)

    nwires = struct.unpack_from("<H", header, _WIRE_COUNT_OFFSET)[0]
    wires = []
    for k in range(nwires):
        check(pos + 100 <= len(data) - TAIL_SIZE, f"SLG 导线 [{k}] 越界")
        head = bytearray(data[pos:pos + 100])
        wid, bid, eid = struct.unpack_from("<3i", head, 0)
        term = head[16]
        nseg = head[17]
        pos += 100
        check(pos + 16 * nseg <= len(data) - TAIL_SIZE, f"SLG 导线 [{k}] 折点越界")
        pts = [struct.unpack_from("<ii", data, pos + 8 * p) for p in range(nseg * 2)]
        pos += 16 * nseg
        wires.append(dict(wid=wid, bus_id=bid, elem_id=eid, term=term, nseg=nseg, pts=pts, head=head))

    tail = bytes(data[pos:])
    check(len(tail) == TAIL_SIZE, f"SLG 尾部长度异常：{len(tail)}（期望 {TAIL_SIZE}）")
    return dict(magic=magic, header=header, font=_decode_header_font(header),
                elements=elements, wires=wires, tail=tail)


def serialize_slg(doc: dict) -> bytes:
    """Serialize a parsed SLG document back into exact PSASP 7.x binary bytes."""
    chunks = [bytes(doc["header"])]
    for el in doc["elements"]:
        rec = bytearray(el["raw"])
        struct.pack_into("<5i", rec, 28, el["rid"], el["num"], el["seq"], el["x"], el["y"])
        if el["kind"] == "bus":
            struct.pack_into("<h", rec, 6, el["width"])
        for lb in el["labels"]:
            a = lb["offset"]
            struct.pack_into("<ii", rec, a + 78, lb["dx"], lb["dy"])
            struct.pack_into("<ii", rec, a + 113, lb["tx"], lb["ty"])
            if lb.get("font_editable") and lb.get("font_size") is not None:
                struct.pack_into("<i", rec, a - 27, int(lb["font_size"]))
        chunks.append(bytes(rec))
    for w in doc["wires"]:
        head = bytearray(w["head"])
        struct.pack_into("<3i", head, 0, w["wid"], w["bus_id"], w["elem_id"])
        head[16] = w["term"]
        head[17] = len(w["pts"]) // 2
        chunks.append(bytes(head))
        for x, y in w["pts"]:
            chunks.append(struct.pack("<ii", x, y))
    chunks.append(doc["tail"])
    return b"".join(chunks)


def _connectivity(doc: dict) -> set[tuple[int, int, int]]:
    return {(w["elem_id"], w["term"], w["bus_id"]) for w in doc["wires"]}


def _label_font_pt(doc: dict, lb: dict) -> int:
    if lb.get("font_editable") and lb.get("font_size"):
        return int(lb["font_size"])
    return doc["font"]["size"] if doc["font"]["editable"] else 10


def _active_labels(doc: dict) -> list[tuple[dict, dict, tuple[float, float, float, float]]]:
    active = []
    for el in doc["elements"]:
        for lb in el["labels"]:
            txt = lb["text"]
            # Skip empty labels and unused circuit-number placeholders ("0") on non-bus elements.
            if not txt or (el["kind"] != "bus" and txt == "0"):
                continue
            active.append((el, lb, _text_bbox(lb["tx"], lb["ty"], txt, _label_font_pt(doc, lb))))
    return active


def _bus_vertical(el: dict) -> bool:
    return el.get("direction", 0) in (1, 3)


def _segments(doc: dict) -> list[tuple[str, tuple[int, int], tuple[int, int]]]:
    segs = []
    for el in doc["elements"]:
        if el["kind"] == "bus":
            hw = el["width"] // 2
            if _bus_vertical(el):
                segs.append((f"bus:{el['name']}", (el["x"], el["y"] - hw), (el["x"], el["y"] + hw)))
            else:
                segs.append((f"bus:{el['name']}", (el["x"] - hw, el["y"]), (el["x"] + hw, el["y"])))
    for i, w in enumerate(doc["wires"]):
        pts = w["pts"]
        for p in range(0, len(pts) - 1, 2):
            if pts[p] != pts[p + 1]:
                segs.append((f"wire:{i}", pts[p], pts[p + 1]))
    return segs


def _score(doc: dict) -> dict:
    issues = []
    active = _active_labels(doc)
    segs = _segments(doc)
    score = 100

    # 1. Label-label overlaps
    overlaps = 0
    for i, (e1, l1, b1) in enumerate(active):
        for e2, l2, b2 in active[i + 1:]:
            if e1 is e2 and l1["index"] == l2["index"]:
                continue
            if _rect_overlap(b1, b2, pad=0.0):
                overlaps += 1
                if overlaps <= 20:
                    issues.append(dict(code="label_overlap", severity="warn",
                                       message=f"标注 {e1['name']}[{l1['text']}] 与 {e2['name']}[{l2['text']}] 重叠"))
    score -= min(40, overlaps * 6)

    # 2. Label colliding with busbar or wire segment
    on_wire = 0
    for el, lb, box in active:
        for seg_name, p1, p2 in segs:
            if _seg_hits_rect(p1, p2, box, pad=1.0):
                on_wire += 1
                if on_wire <= 20:
                    issues.append(dict(code="label_on_wire", severity="warn",
                                       message=f"标注 {el['name']}[{lb['text']}] 压线（{seg_name}）"))
                break
    score -= min(30, on_wire * 4)

    # 3. Non-orthogonal wire segments
    slanted = 0
    for i, w in enumerate(doc["wires"]):
        pts = w["pts"]
        for p in range(0, len(pts) - 1, 2):
            x1, y1 = pts[p]
            x2, y2 = pts[p + 1]
            if x1 != x2 and y1 != y2:
                slanted += 1
                if slanted <= 10:
                    issues.append(dict(code="non_orthogonal_wire", severity="info",
                                       message=f"导线 #{i} 存在斜线段 ({x1},{y1})->({x2},{y2})"))
    score -= min(15, slanted * 3)

    # 4. Tight margin (< 20 px from origin)
    xs_lo, xs_hi, ys_lo, ys_hi = [], [], [], []
    for el in doc["elements"]:
        if el["kind"] == "bus":
            hw = el["width"] // 2
            if _bus_vertical(el):
                xs_lo.append(el["x"])
                xs_hi.append(el["x"])
                ys_lo.append(el["y"] - hw)
                ys_hi.append(el["y"] + hw)
            else:
                xs_lo.append(el["x"] - hw)
                xs_hi.append(el["x"] + hw)
                ys_lo.append(el["y"])
                ys_hi.append(el["y"])
        else:
            hw = el["width"] // 2
            xs_lo.append(el["x"] - hw)
            xs_hi.append(el["x"] + hw)
            ys_lo.append(el["y"])
            ys_hi.append(el["y"])
    min_x, max_x = (min(xs_lo), max(xs_hi)) if xs_lo else (0, 0)
    min_y, max_y = (min(ys_lo), max(ys_hi)) if ys_lo else (0, 0)
    if min_x < 20 or min_y < 20:
        score -= 5
        issues.append(dict(code="tight_margin", severity="info",
                           message=f"图元过于贴近画布左上边界 (min_x={min_x}, min_y={min_y})"))

    # 5. Small font size (header default + per-label Qt4 QFont sizes)
    elem_sizes = sorted(
        lb["font_size"]
        for el in doc["elements"]
        for lb in el["labels"]
        if lb.get("font_editable") and lb.get("font_size") and lb["text"]
    )
    elem_font_min = elem_sizes[0] if elem_sizes else None
    elem_font_max = elem_sizes[-1] if elem_sizes else None
    elem_font_median = elem_sizes[len(elem_sizes) // 2] if elem_sizes else None
    small_header = doc["font"]["editable"] and doc["font"]["size"] < 11
    small_elem = elem_font_median is not None and elem_font_median < 11
    if small_header or small_elem:
        score -= 5
        detail = []
        if small_header:
            detail.append(f"默认 {doc['font']['size']} pt")
        if small_elem:
            detail.append(f"元件标注中位 {elem_font_median} pt（范围 {elem_font_min}–{elem_font_max} pt）")
        issues.append(dict(code="small_font", severity="info",
                           message=f"单线图字号偏小（{'、'.join(detail)}），科研论文建议 11–12 pt"))

    # 6. Crowded element centers (< 36 px)
    crowded = 0
    for i, e1 in enumerate(doc["elements"]):
        if e1["kind"] == "bus":
            continue
        for e2 in doc["elements"][i + 1:]:
            if e2["kind"] == "bus":
                continue
            if abs(e1["x"] - e2["x"]) < 36 and abs(e1["y"] - e2["y"]) < 36:
                crowded += 1
                if crowded <= 10:
                    issues.append(dict(code="crowded_elements", severity="warn",
                                       message=f"元件 {e1['name']} 与 {e2['name']} 间距过近"))
    score -= min(15, crowded * 5)

    counts = {}
    for el in doc["elements"]:
        counts[el["kind"]] = counts.get(el["kind"], 0) + 1
    return dict(
        score=max(0, score),
        issue_count=len(issues),
        label_overlaps=overlaps,
        labels_on_wire=on_wire,
        non_orthogonal_wires=slanted,
        crowded_elements=crowded,
        element_font_min=elem_font_min,
        element_font_max=elem_font_max,
        bounds=dict(min_x=min_x, min_y=min_y, max_x=max_x, max_y=max_y),
        counts=counts,
        issues=issues,
    )


def _check_lf_consistency(doc: dict, lf_folder: Path) -> dict:
    from . import native
    data, _ = native._snapshot(lf_folder, only_inputs=True)
    header = native._header(data)
    nodes, _ = native._topology(data, header)
    # Exclude virtual 3-winding transformer star nodes (n < 0) which have no busbar in .slg.
    lf_buses = {name.strip() for n, (name, _) in nodes.items() if n > 0}
    slg_buses = {el["name"].strip() for el in doc["elements"] if el["kind"] == "bus"}
    return dict(
        matched=lf_buses == slg_buses,
        missing_in_slg=sorted(lf_buses - slg_buses),
        extra_in_slg=sorted(slg_buses - lf_buses),
        lf_bus_count=len(lf_buses),
        slg_bus_count=len(slg_buses),
    )


def inspect_slg(slg_path: str | Path, *, lf_folder: str | Path | None = None) -> dict:
    """Inspect a PSASP 7.x .slg file and return topology + aesthetic audit."""
    path = Path(slg_path)
    raw = _read_slg_bytes(path)
    doc = parse_slg(raw)
    roundtrip_ok = serialize_slg(doc) == raw
    audit = _score(doc)
    result = dict(
        file=path.name,
        bytes=len(raw),
        magic=doc["magic"],
        font=doc["font"],
        roundtrip_exact=roundtrip_ok,
        element_count=len(doc["elements"]),
        wire_count=len(doc["wires"]),
        aesthetic=audit,
        ok=roundtrip_ok and audit["label_overlaps"] == 0,
    )
    if lf_folder is not None:
        result["lf_consistency"] = _check_lf_consistency(doc, Path(lf_folder))
        result["ok"] = result["ok"] and result["lf_consistency"]["matched"]
    return result


_ELEM_RADIUS = {
    "generator": 22.0,
    "load": 20.0,
    "transformer_2w": 24.0,
    "transformer_3w": 36.0,
    "pcap": 18.0,
}


def _element_boxes(doc: dict) -> list[tuple[str, tuple[float, float, float, float]]]:
    """非母线元件本体的近似占位矩形，防止标注压住元件符号。"""
    boxes = []
    for el in doc["elements"]:
        r = _ELEM_RADIUS.get(el["kind"])
        if r is None:
            continue
        x, y = float(el["x"]), float(el["y"])
        boxes.append((el["name"], (x - r, y - r, x + r, y + r)))
    return boxes


def _candidate_offsets(el: dict, lb: dict, font_pt: int) -> list[tuple[int, int]]:
    scale = max(font_pt, 8) / 10.0
    bw = len(lb["text"]) * (11.5 if any(ord(c) > 127 for c in lb["text"]) else 6.8) * scale
    bw = max(24, int(bw))
    idx = lb["index"]
    base = [(lb["dx"], lb["dy"])]
    kind = el["kind"]
    if kind == "bus":
        hw = el["width"] // 2
        if _bus_vertical(el):
            if idx == 0:
                base += [(16, -hw + 12), (-bw - 16, -hw + 12), (16, 0), (-bw - 16, 0), (16, -hw - 16)]
            else:
                base += [(16, hw - 12), (-bw - 16, hw - 12), (16, 16), (-bw - 16, 16), (16, hw + 18)]
        elif idx == 0:
            base += [(-hw + 8, -22), (-hw - bw - 10, 5), (-hw + 8, 22), (-hw - 8, -22), (-hw + 8, -40)]
        else:
            base += [(hw - bw - 8, -22), (hw + 10, 5), (hw - bw - 8, 22), (hw - bw - 8, -22), (hw - bw - 8, 40)]
    elif kind == "generator":
        base += [(-bw // 2, -36), (-bw // 2, 34), (28, -6), (-bw - 28, -6),
                 (-bw // 2, -56), (-bw // 2, 52), (28, -32), (-bw - 28, -32)]
    elif kind == "load":
        ring = [(-bw // 2, 32), (26, 6), (-bw - 26, 6), (-bw // 2, -30),
                (-bw // 2, 52), (28, 32), (-bw - 28, 32), (28, -24)]
        base += ring[idx % len(ring):] + ring[:idx % len(ring)]
    elif kind == "pcap":
        ring = [(-bw // 2, 30), (-bw // 2, 50), (26, 6), (-bw - 26, 6),
                (26, 30), (-bw - 26, 30), (26, -24), (-bw - 26, -24)]
        base += ring[idx % len(ring):] + ring[:idx % len(ring)]
    elif kind == "transformer_3w":
        # Stagger 10 winding/flow label slots across distinct quadrants and two rings.
        ring = [
            (-bw - 36, -54), (36, -54), (56, -12), (56, 22), (-bw - 56, 22),
            (-bw - 56, -12), (-bw // 2, -74), (-bw // 2, 54), (62, -42), (-bw - 62, 54),
            (62, 56), (-bw - 62, -42), (0, -94), (0, 74),
        ]
        base += ring[idx % len(ring):] + ring[:idx % len(ring)]
    else:
        # AC line / 2W transformer: stagger name, circuit, I-end flow, J-end flow, and loss slots.
        ring = [
            (-bw // 2, -24), (20, -10), (-bw // 2, 24), (-bw - 20, -10),
            (22, 20), (-bw - 22, 20), (22, -30), (-bw - 22, -30),
            (-bw // 2, 44), (-bw // 2, -44), (26, 42), (-bw - 26, 42),
        ]
        base += ring[idx % len(ring):] + ring[:idx % len(ring)]
    return base


def beautify_slg(src_slg: str | Path, dst_slg: str | Path, *, options: dict | None = None) -> dict:
    """Write a beautified, topology-identical copy of a PSASP 7.x .slg file."""
    opts = dict(options or {})
    allowed = {"orthogonalize", "reposition_labels", "font_size", "snap_tolerance"}
    check(set(opts) <= allowed, f"beautify_slg 只接受 {sorted(allowed)}")
    for bkey in ("orthogonalize", "reposition_labels"):
        check(type(opts.get(bkey, True)) is bool, f"{bkey} 须为布尔值")
    src, dst = Path(src_slg), Path(dst_slg)
    raw = _read_slg_bytes(src)
    check(src.resolve() != dst.resolve(), "禁止覆盖源 SLG 文件，请指定新的输出路径")
    check(not dst.exists(), "目标 SLG 文件已存在，拒绝覆盖")
    doc = parse_slg(raw)
    before_conn = _connectivity(doc)
    before_audit = _score(doc)
    changes = []

    # 1. Optional font size upgrade (header default + every editable per-label Qt4 QFont block)
    target_font = opts.get("font_size")
    if target_font is not None:
        check(type(target_font) is int and 9 <= target_font <= 16, "font_size 须为 9 至 16 的整数")
        header_changed = False
        if doc["font"]["editable"] and doc["font"]["size"] != target_font:
            struct.pack_into("<i", doc["header"], _FONT_SIZE_OFFSET, target_font)
            doc["font"]["size"] = target_font
            header_changed = True
        label_fonts_changed = 0
        for el in doc["elements"]:
            for lb in el["labels"]:
                if lb.get("font_editable") and lb.get("font_size") != target_font:
                    lb["font_size"] = target_font
                    label_fonts_changed += 1
        if header_changed and label_fonts_changed:
            changes.append(f"同步调整头部及 {label_fonts_changed} 处元件标注字号为 {target_font} pt")
        elif header_changed:
            changes.append(f"调整头部默认字号为 {target_font} pt")
        elif label_fonts_changed:
            changes.append(f"同步调整 {label_fonts_changed} 处元件标注字号为 {target_font} pt")

    # 2. Optional micro-slant orthogonalization (snap <= tolerance px)
    tol = opts.get("snap_tolerance", 3)
    check(type(tol) is int and 0 <= tol <= 10, "snap_tolerance 须为 0 至 10 的整数")
    if opts.get("orthogonalize", True) and tol > 0:
        def _count_slanted(points):
            return sum(
                1 for idx in range(0, len(points) - 1, 2)
                if points[idx][0] != points[idx + 1][0] and points[idx][1] != points[idx + 1][1]
            )

        snapped = 0
        for w in doc["wires"]:
            pts = list(w["pts"])
            n_pts = len(pts)
            before_slanted = _count_slanted(pts)
            cur_slanted = before_slanted
            for p in range(0, n_pts - 1, 2):
                x1, y1 = pts[p]
                x2, y2 = pts[p + 1]
                if x1 == x2 or y1 == y2:
                    continue
                is_single = (n_pts == 2)
                is_last = (p + 2 >= n_pts)
                candidates = []
                if is_single:
                    # Single-segment wire: align end point to busbar-side start point.
                    if abs(x1 - x2) <= tol:
                        cand = list(pts)
                        cand[p + 1] = (x1, y2)
                        candidates.append(cand)
                    if abs(y1 - y2) <= tol:
                        cand = list(pts)
                        cand[p + 1] = (x2, y1)
                        candidates.append(cand)
                elif not is_last:
                    # Multi-segment polyline: only move shared internal corner (p+1 and p+2 together)
                    # when doing so strictly reduces slanted segments without tilting neighbors.
                    joined = (pts[p + 2] == pts[p + 1])
                    if abs(x1 - x2) <= tol:
                        cand = list(pts)
                        new_pt = (x1, y2)
                        cand[p + 1] = new_pt
                        if joined:
                            cand[p + 2] = new_pt
                        candidates.append(cand)
                    if abs(y1 - y2) <= tol:
                        cand = list(pts)
                        new_pt = (x2, y1)
                        cand[p + 1] = new_pt
                        if joined:
                            cand[p + 2] = new_pt
                        candidates.append(cand)
                else:
                    # Final segment: snap internal start (p) to fixed terminal end (p+1)
                    # only if it strictly reduces slanted segments without tilting the previous segment.
                    joined_prev = (p >= 2 and pts[p - 1] == pts[p])
                    if abs(x1 - x2) <= tol:
                        cand = list(pts)
                        new_pt = (x2, y1)
                        cand[p] = new_pt
                        if joined_prev:
                            cand[p - 1] = new_pt
                        candidates.append(cand)
                    if abs(y1 - y2) <= tol:
                        cand = list(pts)
                        new_pt = (x1, y2)
                        cand[p] = new_pt
                        if joined_prev:
                            cand[p - 1] = new_pt
                        candidates.append(cand)
                for cand in candidates:
                    c_slanted = _count_slanted(cand)
                    if c_slanted < cur_slanted:
                        pts = cand
                        cur_slanted = c_slanted
                        break
            w["pts"] = pts
            if cur_slanted < before_slanted:
                snapped += before_slanted - cur_slanted
        if snapped:
            changes.append(f"正交拉直 {snapped} 处轻微倾斜导线")

    # 3. Conflict-free label placement (zero overlap, zero wire hit)
    if opts.get("reposition_labels", True):
        segs = _segments(doc)
        elem_boxes = _element_boxes(doc)
        placed: list[tuple[float, float, float, float]] = []
        moved = 0
        active = _active_labels(doc)
        for el, lb, cur_box in active:
            font_pt = _label_font_pt(doc, lb)
            cur_dx, cur_dy = lb["dx"], lb["dy"]
            def _penalty(box, dx, dy, base_dx=cur_dx, base_dy=cur_dy):
                ov = sum(1 for pb in placed if _rect_overlap(box, pb, pad=1.0))
                sym = sum(1 for _, eb in elem_boxes if _rect_overlap(box, eb, pad=1.0))
                hit = sum(1 for _, p1, p2 in segs if _seg_hits_rect(p1, p2, box, pad=1.5))
                dist = abs(dx - base_dx) + abs(dy - base_dy)
                return (ov * 100 + sym * 60 + hit * 20, dist)

            best = (cur_dx, cur_dy, cur_box)
            best_cost = _penalty(cur_box, cur_dx, cur_dy)
            if best_cost[0] > 0:
                for cdx, cdy in _candidate_offsets(el, lb, font_pt):
                    ctx, cty = el["x"] + cdx, el["y"] + cdy
                    if ctx < 0 or cty < 12:
                        continue
                    cbox = _text_bbox(ctx, cty, lb["text"], font_pt)
                    cost = _penalty(cbox, cdx, cdy)
                    if cost < best_cost:
                        best_cost = cost
                        best = (cdx, cdy, cbox)
                        if cost[0] == 0:
                            break
            if (best[0], best[1]) != (cur_dx, cur_dy):
                lb["dx"], lb["dy"] = best[0], best[1]
                lb["tx"], lb["ty"] = el["x"] + best[0], el["y"] + best[1]
                moved += 1
            placed.append(best[2])
        if moved:
            changes.append(f"无冲突重排 {moved} 处元件标注")

    out_bytes = serialize_slg(doc)
    check(len(out_bytes) == len(raw), "优化后 SLG 字节长度异常，已中止写入")
    verify_doc = parse_slg(out_bytes)
    check(_connectivity(verify_doc) == before_conn, "拓扑连接集合发生变化，已中止写入")

    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("xb") as stream:
        stream.write(out_bytes)

    after_audit = _score(verify_doc)
    return dict(
        ok=True,
        source=str(src.name),
        output=str(dst.name),
        bytes=len(out_bytes),
        topology_preserved=True,
        before_score=before_audit["score"],
        after_score=after_audit["score"],
        score_delta=after_audit["score"] - before_audit["score"],
        before=before_audit,
        after=after_audit,
        changes=changes,
    )


def extract_bus_positions(source: Path | bytes, *, target_spacing: float = 520.0) -> dict:
    """Read-only extraction of PSASP .slg bus geometry mapped to PowSyBl NAD fixed_positions."""
    check(type(target_spacing) in (int, float) and 60.0 <= float(target_spacing) <= 2000.0,
          "target_spacing 须在 60 至 2000 之间")
    raw = bytes(source) if isinstance(source, (bytes, bytearray)) else _read_slg_bytes(Path(source))
    doc = parse_slg(raw)
    buses = [el for el in doc["elements"] if el["kind"] == "bus"]
    check(buses, "SLG 文件不包含任何母线坐标")
    cx = sum(float(b["x"]) for b in buses) / len(buses)
    cy = sum(float(b["y"]) for b in buses) / len(buses)

    nn_dists: list[float] = []
    for i, a in enumerate(buses):
        best = None
        for j, b in enumerate(buses):
            if i == j:
                continue
            d = ((float(a["x"]) - float(b["x"])) ** 2 + (float(a["y"]) - float(b["y"])) ** 2) ** 0.5
            if d > 1e-3 and (best is None or d < best):
                best = d
        if best is not None:
            nn_dists.append(best)
    nn_dists.sort()
    ref_dist = nn_dists[len(nn_dists) // 2] if nn_dists else 100.0
    scale = max(0.25, min(8.0, float(target_spacing) / max(ref_dist, 1.0)))

    scaled: list[tuple[dict, float, float]] = []
    seen_ids: set[str] = set()
    for b in sorted(buses, key=lambda item: (item["num"], item["rid"])):
        vl_id = f"VL{b['num']}"
        if vl_id in seen_ids:
            continue
        seen_ids.add(vl_id)
        nx = round((float(b["x"]) - cx) * scale, 2)
        ny = round((float(b["y"]) - cy) * scale, 2)
        scaled.append((b, nx, ny))

    positions = []
    for b, nx, ny in scaled:
        # Place legend to the right by default, or below when another bus sits close on the right.
        right_blocked = any(
            ob is not b and 0.0 < (ox - nx) < 460.0 and abs(oy - ny) < 130.0
            for ob, ox, oy in scaled
        )
        if right_blocked:
            lsx, lsy, lcx, lcy = 45.0, 60.0, 45.0, 85.0
        else:
            lsx, lsy, lcx, lcy = 95.0, -40.0, 95.0, -15.0
        positions.append(dict(
            id=f"VL{b['num']}",
            bus_no=int(b["num"]),
            name=str(b["name"]),
            raw_x=int(b["x"]),
            raw_y=int(b["y"]),
            x=nx,
            y=ny,
            legend_shift_x=lsx,
            legend_shift_y=lsy,
            legend_connection_shift_x=lcx,
            legend_connection_shift_y=lcy,
        ))
    return dict(
        ok=True,
        magic=doc["magic"],
        bus_count=len(positions),
        scale=round(scale, 4),
        positions=positions,
    )
