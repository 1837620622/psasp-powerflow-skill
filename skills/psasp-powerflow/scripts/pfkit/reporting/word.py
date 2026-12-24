"""Academic .docx writer with Chinese standard three-line tables, captions, footers and real PNG embedding."""
from __future__ import annotations

import struct
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from ..common import check

_FIXED = (2026, 1, 1, 0, 0, 0)
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
WP = 'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
PIC = 'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'


def _fonts(east, size):
    return (f'<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="{east}" w:cs="Times New Roman"/>'
            f'<w:color w:val="000000"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')


_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>{_fonts("宋体", 24)}</w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    + "".join(
        f'<w:style w:type="paragraph" w:styleId="Heading{i}"><w:name w:val="heading {i}"/>'
        f'<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
        f'<w:pPr><w:keepNext/><w:spacing w:before="{before}" w:after="{after}"/><w:outlineLvl w:val="{i - 1}"/></w:pPr>'
        f'<w:rPr>{_fonts("黑体", size)}<w:b/></w:rPr></w:style>'
        for i, size, before, after in ((1, 30, 260, 120), (2, 26, 200, 90), (3, 24, 140, 60))
    )
    + '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
    f'<w:pPr><w:jc w:val="center"/><w:spacing w:before="120" w:after="220"/></w:pPr>'
    f'<w:rPr>{_fonts("黑体", 36)}<w:b/></w:rPr></w:style>'
    + '<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="Caption"/><w:basedOn w:val="Normal"/>'
    f'<w:pPr><w:jc w:val="center"/><w:spacing w:before="80" w:after="60"/></w:pPr>'
    f'<w:rPr>{_fonts("黑体", 21)}<w:b/></w:rPr></w:style>'
    # Standard academic three-line table (GB/T 7713 / IEEE / SCI): 1.5pt top & bottom, 0 vertical rules.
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
    '<w:top w:w="60" w:type="dxa"/><w:left w:w="100" w:type="dxa"/>'
    '<w:bottom w:w="60" w:type="dxa"/><w:right w:w="100" w:type="dxa"/>'
    '</w:tblCellMar>'
    '</w:tblPr></w:style></w:styles>'
)

_FOOTER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:ftr {W}><w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
    '<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>'
    '<w:sz w:val="18"/><w:szCs w:val="18"/><w:color w:val="444444"/></w:rPr>'
    '<w:t xml:space="preserve">— </w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    '<w:r><w:rPr><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr><w:t>1</w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    '<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>'
    '<w:sz w:val="18"/><w:szCs w:val="18"/><w:color w:val="444444"/></w:rPr>'
    '<w:t xml:space="preserve"> —</w:t></w:r>'
    '</w:p></w:ftr>'
)


def _png_size(raw: bytes) -> tuple[int, int]:
    check(len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR",
          "仅支持嵌入合法的原生导出 PNG 图片")
    width, height = struct.unpack_from(">II", raw, 16)
    check(width > 0 and height > 0, "PNG 尺寸无效")
    return width, height


class Document:
    def __init__(self, title):
        self.title = title
        self.body = []
        self._media: list[tuple[str, bytes]] = []
        self._table_no = 0
        self._fig_no = 0
        self.paragraph(title, style="Title")

    def paragraph(self, text, *, style=None, bold=False, center=False):
        ppr = ""
        if style or center:
            ppr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + \
                  ('<w:jc w:val="center"/>' if center else "") + "</w:pPr>"
        runs = []
        for k, line in enumerate(str(text).split("\n")):
            if k:
                runs.append("<w:r><w:br/></w:r>")
            runs.append("<w:r>" + ("<w:rPr><w:b/></w:rPr>" if bold else "") +
                        f'<w:t xml:space="preserve">{escape(line)}</w:t></w:r>')
        self.body.append(f"<w:p>{ppr}{''.join(runs)}</w:p>")

    def heading(self, text, level=1):
        self.paragraph(text, style=f"Heading{min(max(level, 1), 3)}")

    def bullets(self, items):
        for item in items:
            self.paragraph("· " + str(item))

    def table(self, header, rows, *, caption: str | None = None):
        """Render a publication-grade three-line academic table (GB/T 7713)."""
        if caption:
            self._table_no += 1
            self.body.append(
                '<w:p><w:pPr><w:pStyle w:val="Caption"/><w:keepNext/></w:pPr>'
                f'<w:r><w:t xml:space="preserve">表 {self._table_no}  {escape(str(caption))}</w:t></w:r></w:p>'
            )

        def cell(text, *, bold=False, header_rule=False):
            r = "<w:b/>" if bold else ""
            tc_borders = (
                '<w:tcBorders><w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders>'
                if header_rule else ""
            )
            return (
                f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/>{tc_borders}<w:vAlign w:val="center"/></w:tcPr>'
                '<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:line="240" w:lineRule="auto"/></w:pPr>'
                f'<w:r><w:rPr>{r}<w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr>'
                f'<w:t xml:space="preserve">{escape(str(text))}</w:t></w:r></w:p></w:tc>'
            )

        xml = ['<w:tbl><w:tblPr><w:tblStyle w:val="ThreeLine"/><w:tblW w:w="5000" w:type="pct"/>'
               '<w:jc w:val="center"/></w:tblPr>']
        # Header row: repeat across pages, prevent split, 0.75pt rule underneath.
        xml.append("<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>"
                   + "".join(cell(h, bold=True, header_rule=True) for h in header) + "</w:tr>")
        for row in rows:
            xml.append("<w:tr><w:trPr><w:cantSplit/></w:trPr>"
                       + "".join(cell("" if v is None else v) for v in row) + "</w:tr>")
        xml.append("</w:tbl>")
        self.body.append("".join(xml))
        self.body.append("<w:p/>")

    def image(self, png_path: str | Path, *, caption: str | None = None, width_cm: float = 14.5):
        """Embed a verified native-exported PNG figure with centered caption."""
        path = Path(png_path)
        check(path.is_file(), f"插图文件不存在：{path.name}")
        raw = path.read_bytes()
        px_w, px_h = _png_size(raw)
        check(1.0 <= width_cm <= 16.5, "width_cm 须在 1.0 至 16.5 之间（适配 A4 版心）")
        cx = int(round(width_cm * 360000))
        cy = max(1, int(round(cx * px_h / px_w)))
        # Keep tall images within a comfortable single-page height (<= 20 cm).
        max_cy = int(20.0 * 360000)
        if cy > max_cy:
            scale = max_cy / cy
            cx = int(round(cx * scale))
            cy = max_cy
        self._fig_no += 1
        media_name = f"image{len(self._media) + 1}.png"
        rid = f"rIdImg{len(self._media) + 1}"
        docpr_id = self._fig_no + 10
        self._media.append((media_name, raw))
        keep_next = "<w:keepNext/>" if caption else ""
        drawing = (
            f'<w:p><w:pPr><w:jc w:val="center"/>{keep_next}<w:spacing w:before="120" w:after="60"/></w:pPr>'
            '<w:r><w:drawing>'
            '<wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:docPr id="{docpr_id}" name="Figure {self._fig_no}"/>'
            '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic><pic:nvPicPr>'
            f'<pic:cNvPr id="{docpr_id}" name="{escape(path.name)}"/>'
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
                '<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="20" w:after="120"/></w:pPr>'
                f'<w:r><w:rPr>{_fonts("宋体", 21)}<w:b/></w:rPr>'
                f'<w:t xml:space="preserve">图 {self._fig_no}  {escape(str(caption))}</w:t></w:r></w:p>'
            )

    def save(self, path):
        png_ext = '<Default Extension="png" ContentType="image/png"/>' if self._media else ""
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
        doc_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            '<Relationship Id="rIdFtr1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" '
            'Target="footer1.xml"/>'
            f'{img_rels}</Relationships>'
        )
        doc = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document {W} {R} {WP} {A} {PIC}><w:body>{"".join(self.body)}'
            '<w:sectPr>'
            '<w:footerReference w:type="default" r:id="rIdFtr1"/>'
            '<w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
            'w:header="851" w:footer="851" w:gutter="0"/>'
            '</w:sectPr></w:body></w:document>'
        )
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:title>{escape(self.title)}</dc:title><dc:creator>PSASP Powerflow</dc:creator></cp:coreProperties>'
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
        for name, raw in self._media:
            parts[f"word/media/{name}"] = raw
        with zipfile.ZipFile(Path(path), "w", zipfile.ZIP_DEFLATED) as z:
            for name, payload in parts.items():
                info = zipfile.ZipInfo(name, _FIXED)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, payload)
        return Path(path)
