"""Academic .docx writer with GB/T 7713 five-point three-line tables, captions, headers/footers and real PNG embedding."""
from __future__ import annotations

import math
import re
import struct
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from ..common import check

_XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xml_text(value) -> str:
    return escape(_XML_ILLEGAL.sub("", str(value)))


def _xml_attr(value) -> str:
    return escape(_XML_ILLEGAL.sub("", str(value)), {'"': "&quot;", "'": "&apos;"})

_FIXED = (2026, 1, 1, 0, 0, 0)
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
WP = 'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
PIC = 'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'
_BODY_WIDTH_DXA = 8730  # A4 11906 - left 1588 - right 1588 (2.8 cm margins, 15.4 cm text width)


def _fonts(east: str, size: int) -> str:
    return (f'<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="{east}" w:cs="Times New Roman"/>'
            f'<w:color w:val="000000"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')


_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>{_fonts("宋体", 24)}</w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:line="300" w:lineRule="auto" w:after="60"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '<w:pPr><w:jc w:val="both"/></w:pPr></w:style>'
    + "".join(
        f'<w:style w:type="paragraph" w:styleId="Heading{i}"><w:name w:val="heading {i}"/>'
        f'<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
        f'<w:pPr><w:keepNext/><w:jc w:val="left"/><w:spacing w:before="{before}" w:after="{after}" w:line="280" w:lineRule="auto"/>'
        f'<w:outlineLvl w:val="{i - 1}"/></w:pPr>'
        f'<w:rPr>{_fonts("黑体", size)}<w:b/></w:rPr></w:style>'
        for i, size, before, after in ((1, 30, 260, 120), (2, 28, 200, 80), (3, 24, 140, 60))
    )
    + '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
    f'<w:pPr><w:jc w:val="center"/><w:spacing w:before="80" w:after="240" w:line="300" w:lineRule="auto"/></w:pPr>'
    f'<w:rPr>{_fonts("黑体", 36)}<w:b/></w:rPr></w:style>'
    + '<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="Caption"/><w:basedOn w:val="Normal"/>'
    f'<w:pPr><w:jc w:val="center"/><w:spacing w:before="140" w:after="60" w:line="240" w:lineRule="auto"/></w:pPr>'
    f'<w:rPr>{_fonts("黑体", 21)}<w:b/></w:rPr></w:style>'
    + '<w:style w:type="paragraph" w:styleId="TableNote"><w:name w:val="Table Note"/><w:basedOn w:val="Normal"/>'
    f'<w:pPr><w:jc w:val="left"/><w:spacing w:before="40" w:after="140" w:line="240" w:lineRule="auto"/></w:pPr>'
    f'<w:rPr>{_fonts("宋体", 18)}</w:rPr></w:style>'
    # Standard GB/T 7713 five-point (10.5pt) three-line academic table: 1.5pt top & bottom, 0 vertical rules.
    + '<w:style w:type="table" w:styleId="ThreeLine"><w:name w:val="Three Line Table"/>'
    '<w:tblPr>'
    '<w:tblBorders>'
    '<w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
    '<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '<w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
    '<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '<w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '</w:tblBorders>'
    '<w:tblCellMar>'
    '<w:top w:w="55" w:type="dxa"/><w:left w:w="80" w:type="dxa"/>'
    '<w:bottom w:w="55" w:type="dxa"/><w:right w:w="80" w:type="dxa"/>'
    '</w:tblCellMar>'
    '</w:tblPr></w:style></w:styles>'
)

_FOOTER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:ftr {W}><w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    '<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>'
    '<w:sz w:val="18"/><w:szCs w:val="18"/><w:color w:val="333333"/></w:rPr><w:t>1</w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    '</w:p></w:ftr>'
)


def _header_xml(text: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:hdr {W}><w:p><w:pPr><w:jc w:val="center"/>'
        '<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="4" w:color="666666"/></w:pBdr>'
        '</w:pPr>'
        f'<w:r><w:rPr>{_fonts("宋体", 18)}<w:color w:val="444444"/></w:rPr>'
        f'<w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r></w:p></w:hdr>'
    )


def _png_size(raw: bytes) -> tuple[int, int]:
    check(len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR",
          "仅支持嵌入合法的原生导出 PNG 图片")
    width, height = struct.unpack_from(">II", raw, 16)
    check(width > 0 and height > 0, "PNG 尺寸无效")
    return width, height


def _text_weight(text) -> float:
    lines = str(text or "").split("\n")
    best = 3.5
    for line in lines:
        w = sum(1.95 if ord(ch) > 127 else 1.0 for ch in line)
        if w > best:
            best = w
    return min(28.0, best)


def _single_line_pct(text, ncols: int) -> int:
    """Smallest column width, in 1/5000 of the body, that keeps one line of text on a single line: CJK glyphs are one
    em wide and Latin glyphs about half, at the table font size (10.5 pt five-point up to 6 columns, 9 pt small-five
    from 7 columns), plus the left and right cell margins and a 4 % safety margin for bold CJK header faces."""
    font_pt = 9 if ncols >= 7 else 10.5
    cell_margin = 110 if ncols >= 7 else 160  # left + right tblCellMar, in twips (1 pt = 20 twips)
    advance = _text_weight(text) * font_pt * 20 / 1.95
    return int(math.ceil((advance * 1.04 + cell_margin) / _BODY_WIDTH_DXA * 5000))


def _column_pcts(header: list, rows: list[list], explicit: list[float] | None = None) -> list[int]:
    ncols = len(header)
    if ncols <= 0:
        return []
    if (explicit and len(explicit) == ncols
            and all(isinstance(w, (int, float)) and not isinstance(w, bool) and math.isfinite(w) and w > 0 for w in explicit)):
        weights = [float(w) for w in explicit]
    else:
        sample = rows[:40]
        weights = []
        for idx in range(ncols):
            hw = _text_weight(header[idx])
            bw = max((_text_weight(r[idx]) for r in sample if idx < len(r)), default=hw)
            weights.append(max(hw * 1.05, bw * 0.96, 4.2))
    total = sum(weights) or 1.0
    min_pct = min(380 if ncols <= 8 else 320, max(1, 5000 // ncols))
    # Each column fits its whole header on one line (short headers like 母线数 used to wrap to 母线/数 when other
    # columns carried long case names). The first column also fits its longest label, up to 30 % of the body, so a
    # case name does not end with a single orphan character on the second line.
    mins = [max(min_pct, _single_line_pct(header[idx], ncols)) for idx in range(ncols)]
    longest_first = max([_single_line_pct(row[0], ncols) for row in rows[:40] if row and row[0] is not None] or [0])
    mins[0] = max(mins[0], min(longest_first, 1500))
    min_total = sum(mins)
    if min_total > 5000:  # very wide tables: shrink the floors proportionally instead of exceeding the text width
        mins = [max(1, m * 5000 // min_total) for m in mins]
        while sum(mins) > 5000:
            widest_min = max(range(ncols), key=lambda i: mins[i])
            if mins[widest_min] <= 1:
                break
            mins[widest_min] -= 1
    pcts = [max(mins[i], int(round(5000.0 * w / total))) for i, w in enumerate(weights)]
    for _ in range(ncols * 2 + 4):
        diff = 5000 - sum(pcts)
        if diff == 0:
            break
        if diff > 0:
            widest = max(range(ncols), key=lambda i: pcts[i])
            pcts[widest] += diff
            break
        reducible = [i for i in range(ncols) if pcts[i] > mins[i]]
        if not reducible:
            break
        surplus = sum(pcts[i] - mins[i] for i in reducible)
        need = -diff
        if surplus <= need:
            for i in reducible:
                pcts[i] = mins[i]
            continue
        for i in sorted(reducible, key=lambda k: pcts[k], reverse=True):
            if need <= 0:
                break
            avail = pcts[i] - mins[i]
            take = min(avail, max(1, int(round(need * avail / surplus))))
            pcts[i] -= take
            need -= take
            surplus -= avail
    return pcts


class Document:
    def __init__(self, title: str, *, running_header: str | None = None):
        self.title = title
        self._running_header = title if running_header is None else running_header
        self.body = []
        self._media: list[tuple[str, bytes]] = []
        self._table_no = 0
        self._fig_no = 0
        self._draw_id = 10
        self.paragraph(title, style="Title")

    def paragraph(self, text, *, style=None, bold=False, center=False, indent=False, keep_next=False):
        parts = []
        if style:
            parts.append(f'<w:pStyle w:val="{style}"/>')
        if keep_next:
            parts.append("<w:keepNext/>")
        if center:
            parts.append('<w:jc w:val="center"/>')
        if indent:
            parts.append('<w:ind w:firstLineChars="200" w:firstLine="480"/>')
        ppr = f"<w:pPr>{''.join(parts)}</w:pPr>" if parts else ""
        runs = []
        for k, line in enumerate(str(text).split("\n")):
            if k:
                runs.append("<w:r><w:br/></w:r>")
            runs.append("<w:r>" + ("<w:rPr><w:b/></w:rPr>" if bold else "") +
                        f'<w:t xml:space="preserve">{_xml_text(line)}</w:t></w:r>')
        self.body.append(f"<w:p>{ppr}{''.join(runs)}</w:p>")

    def heading(self, text, level=1):
        self.paragraph(text, style=f"Heading{min(max(level, 1), 3)}")

    def bullets(self, items):
        for item in items:
            self.paragraph("· " + str(item))

    def table(
        self,
        header,
        rows,
        *,
        caption: str | None = None,
        note: str | None = None,
        col_widths: list[float] | None = None,
        align: list[str] | None = None,
    ):
        """Render a publication-grade GB/T 7713 five-point three-line academic table."""
        check(bool(header), "表格表头不能为空")
        if caption:
            self._table_no += 1
            self.body.append(
                '<w:p><w:pPr><w:pStyle w:val="Caption"/><w:keepNext/></w:pPr>'
                f'<w:r><w:t xml:space="preserve">表 {self._table_no}  {_xml_text(caption)}</w:t></w:r></w:p>'
            )

        pcts = _column_pcts(header, rows, col_widths)
        grid = "".join(
            f'<w:gridCol w:w="{max(420, int(round(_BODY_WIDTH_DXA * p / 5000.0)))}"/>'
            for p in pcts
        )
        col_aligns = align if (align and len(align) == len(header)) else ["center"] * len(header)
        # Wide academic tables (>= 7 columns) use GB/T 7713 small-five (9pt) and tighter horizontal cell padding
        # to eliminate awkward single-character wraps while keeping <= 6 column tables at five-point (10.5pt).
        font_sz = 18 if len(header) >= 7 else 21
        cell_mar = (
            '<w:tblCellMar><w:top w:w="50" w:type="dxa"/><w:left w:w="55" w:type="dxa"/>'
            '<w:bottom w:w="50" w:type="dxa"/><w:right w:w="55" w:type="dxa"/></w:tblCellMar>'
            if len(header) >= 7 else ""
        )
        keep_short_table = 1 <= len(rows) <= 10

        def _text_runs(raw_text, rpr_xml: str) -> str:
            parts = []
            for k, seg in enumerate(str(raw_text).split("\n")):
                if k:
                    parts.append("<w:r><w:br/></w:r>")
                parts.append(f'<w:r><w:rPr>{rpr_xml}</w:rPr><w:t xml:space="preserve">{_xml_text(seg)}</w:t></w:r>')
            return "".join(parts)

        def cell(text, col_idx: int, *, bold=False, header_rule=False, keep_next=False):
            r_bold = "<w:b/>" if bold else ""
            font_east = "黑体" if bold else "宋体"
            jc = "center" if bold else col_aligns[col_idx]
            tc_borders = (
                '<w:tcBorders><w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders>'
                if header_rule else ""
            )
            kn = "<w:keepNext/>" if keep_next else ""
            w_pct = pcts[col_idx] if col_idx < len(pcts) else 0
            rpr = f"{_fonts(font_east, font_sz)}{r_bold}"
            return (
                f'<w:tc><w:tcPr><w:tcW w:w="{w_pct}" w:type="pct"/>{tc_borders}<w:vAlign w:val="center"/></w:tcPr>'
                f'<w:p><w:pPr><w:jc w:val="{jc}"/>{kn}<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
                f'{_text_runs(text, rpr)}</w:p></w:tc>'
            )

        xml = [
            '<w:tbl><w:tblPr><w:tblStyle w:val="ThreeLine"/><w:tblW w:w="5000" w:type="pct"/>'
            f'<w:jc w:val="center"/>{cell_mar}<w:tblLayout w:type="fixed"/></w:tblPr>'
            f'<w:tblGrid>{grid}</w:tblGrid>'
        ]
        # Header row: repeat across pages, prevent split, keep with first data row, 0.75pt midrule underneath.
        xml.append("<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>"
                   + "".join(cell(h, idx, bold=True, header_rule=True, keep_next=bool(rows))
                             for idx, h in enumerate(header)) + "</w:tr>")
        last_idx = len(rows) - 1
        for r_idx, row in enumerate(rows):
            kn = (keep_short_table and r_idx < last_idx) or (bool(note) and r_idx == last_idx)
            xml.append("<w:tr><w:trPr><w:cantSplit/></w:trPr>"
                       + "".join(cell("" if (idx >= len(row) or row[idx] is None) else row[idx],
                                      idx, keep_next=(kn and idx == 0))
                                 for idx in range(len(header))) + "</w:tr>")
        xml.append("</w:tbl>")
        self.body.append("".join(xml))
        if note:
            self.body.append(
                '<w:p><w:pPr><w:pStyle w:val="TableNote"/></w:pPr>'
                f'<w:r><w:t xml:space="preserve">注：{_xml_text(note)}</w:t></w:r></w:p>'
            )
        else:
            self.body.append('<w:p><w:pPr><w:spacing w:before="0" w:after="80" w:line="120" w:lineRule="exact"/></w:pPr></w:p>')

    def image(self, png_path: str | Path, *, caption: str | None = None, width_cm: float = 15.0):
        """Embed a verified native-exported PNG figure with centered five-point caption."""
        path = Path(png_path)
        check(path.is_file(), f"插图文件不存在：{path.name}")
        raw = path.read_bytes()
        px_w, px_h = _png_size(raw)
        check(1.0 <= width_cm <= 16.5, "width_cm 须在 1.0 至 16.5 之间（适配 A4 版心）")
        cx = int(round(width_cm * 360000))
        cy = max(1, int(round(cx * px_h / px_w)))
        # Keep tall images within a comfortable single-page height (<= 19.5 cm).
        max_cy = int(19.5 * 360000)
        if cy > max_cy:
            scale = max_cy / cy
            cx = int(round(cx * scale))
            cy = max_cy
        self._fig_no += 1
        media_name = f"image{len(self._media) + 1}.png"
        rid = f"rIdImg{len(self._media) + 1}"
        self._draw_id += 1
        docpr_id = self._draw_id
        self._draw_id += 1
        cnvpr_id = self._draw_id
        self._media.append((media_name, raw))
        keep_next = "<w:keepNext/>" if caption else ""
        drawing = (
            f'<w:p><w:pPr><w:jc w:val="center"/>{keep_next}<w:spacing w:before="140" w:after="60"/></w:pPr>'
            '<w:r><w:drawing>'
            '<wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:docPr id="{docpr_id}" name="Figure {self._fig_no}"/>'
            '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic><pic:nvPicPr>'
            f'<pic:cNvPr id="{cnvpr_id}" name="{_xml_attr(path.name)}"/>'
            '<pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill>'
            f'<a:blip r:embed="{rid}"/>'
            '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            '<pic:spPr><a:xfrm>'
            f'<a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/>'
            '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            '</pic:pic></a:graphicData></a:graphic>'
            '</wp:inline></w:drawing></w:r></w:p>'
        )
        self.body.append(drawing)
        if caption:
            self.body.append(
                '<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="20" w:after="160" w:line="240" w:lineRule="auto"/></w:pPr>'
                f'<w:r><w:rPr>{_fonts("宋体", 21)}</w:rPr>'
                f'<w:t xml:space="preserve">图 {self._fig_no}  {_xml_text(caption)}</w:t></w:r></w:p>'
            )

    def save(self, path):
        png_ext = '<Default Extension="png" ContentType="image/png"/>' if self._media else ""
        has_hdr = bool(self._running_header)
        hdr_override = (
            '<Override PartName="/word/header1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
            if has_hdr else ""
        )
        ct = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'{png_ext}'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            f'{hdr_override}'
            '<Override PartName="/word/footer1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
            '<Override PartName="/docProps/core.xml" '
            'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            '</Types>'
        )
        rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/metadata/core-properties" '
            'Target="docProps/core.xml"/></Relationships>'
        )
        img_rels = "".join(
            f'<Relationship Id="rIdImg{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            f'Target="media/{name}"/>'
            for i, (name, _) in enumerate(self._media, 1)
        )
        hdr_rel = (
            '<Relationship Id="rIdHdr1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" '
            'Target="header1.xml"/>'
            if has_hdr else ""
        )
        doc_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            f'{hdr_rel}'
            '<Relationship Id="rIdFtr1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" '
            'Target="footer1.xml"/>'
            f'{img_rels}</Relationships>'
        )
        hdr_ref = '<w:headerReference w:type="default" r:id="rIdHdr1"/>' if has_hdr else ""
        doc = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document {W} {R} {WP} {A} {PIC}><w:body>{"".join(self.body)}'
            '<w:sectPr>'
            f'{hdr_ref}'
            '<w:footerReference w:type="default" r:id="rIdFtr1"/>'
            '<w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1440" w:right="1588" w:bottom="1440" w:left="1588" '
            'w:header="851" w:footer="851" w:gutter="0"/>'
            '</w:sectPr></w:body></w:document>'
        )
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:title>{_xml_text(self.title)}</dc:title></cp:coreProperties>'
        )
        parts: dict[str, bytes] = {
            "[Content_Types].xml": ct.encode("utf-8"),
            "_rels/.rels": rels.encode("utf-8"),
            "word/document.xml": doc.encode("utf-8"),
            "word/styles.xml": _STYLES.encode("utf-8"),
            "word/footer1.xml": _FOOTER.encode("utf-8"),
            "word/_rels/document.xml.rels": doc_rels.encode("utf-8"),
            "docProps/core.xml": core.encode("utf-8"),
        }
        if has_hdr:
            parts["word/header1.xml"] = _header_xml(self._running_header).encode("utf-8")
        for name, raw in self._media:
            parts[f"word/media/{name}"] = raw
        with zipfile.ZipFile(Path(path), "w", zipfile.ZIP_DEFLATED) as z:
            for name, payload in parts.items():
                info = zipfile.ZipInfo(name, _FIXED)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, payload)
        return Path(path)
