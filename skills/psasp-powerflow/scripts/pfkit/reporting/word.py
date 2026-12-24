"""Minimal, dependency-free .docx writer: headings, paragraphs and tables in black SimSun."""
from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

_FIXED = (2026, 1, 1, 0, 0, 0)
_CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
       '<Default Extension="xml" ContentType="application/xml"/>'
       '<Override PartName="/word/document.xml" '
       'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
       '<Override PartName="/word/styles.xml" '
       'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
       '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
       '</Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
         'Target="word/document.xml"/>'
         '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
         'Target="docProps/core.xml"/></Relationships>')
_DOC_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
             'Target="styles.xml"/></Relationships>')
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _fonts(east, size):
    return (f'<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="{east}" w:cs="Times New Roman"/>'
            f'<w:color w:val="000000"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')


_STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>{_fonts("宋体", 24)}</w:rPr></w:rPrDefault>'
           '<w:pPrDefault><w:pPr><w:spacing w:line="360" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
           '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
           + "".join(f'<w:style w:type="paragraph" w:styleId="Heading{i}"><w:name w:val="heading {i}"/>'
                     f'<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
                     f'<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="{i - 1}"/></w:pPr>'
                     f'<w:rPr>{_fonts("黑体", size)}<w:b/></w:rPr></w:style>'
                     for i, size in ((1, 32), (2, 28), (3, 24)))
           + '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
           f'<w:pPr><w:jc w:val="center"/><w:spacing w:after="240"/></w:pPr><w:rPr>{_fonts("黑体", 36)}<w:b/></w:rPr></w:style>'
           '<w:style w:type="table" w:styleId="Grid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
           + "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                     for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
           + '</w:tblBorders></w:tblPr></w:style></w:styles>')


class Document:
    def __init__(self, title):
        self.title = title
        self.body = []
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

    def table(self, header, rows):
        def cell(text, bold=False):
            r = "<w:b/>" if bold else ""
            return (f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr><w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
                    f'<w:r><w:rPr>{r}<w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr>'
                    f'<w:t xml:space="preserve">{escape(str(text))}</w:t></w:r></w:p></w:tc>')
        xml = ['<w:tbl><w:tblPr><w:tblStyle w:val="Grid"/><w:tblW w:w="5000" w:type="pct"/><w:jc w:val="center"/></w:tblPr>']
        xml.append("<w:tr>" + "".join(cell(h, True) for h in header) + "</w:tr>")
        for row in rows:
            xml.append("<w:tr>" + "".join(cell("" if v is None else v) for v in row) + "</w:tr>")
        xml.append("</w:tbl>")
        self.body.append("".join(xml))
        self.body.append("<w:p/>")

    def save(self, path):
        doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               f'<w:document {W}><w:body>{"".join(self.body)}'
               '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
               '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="851" w:footer="992" w:gutter="0"/>'
               '</w:sectPr></w:body></w:document>')
        core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/">'
                f'<dc:title>{escape(self.title)}</dc:title><dc:creator>PSASP Powerflow</dc:creator></cp:coreProperties>')
        parts = {"[Content_Types].xml": _CT, "_rels/.rels": _RELS, "word/document.xml": doc,
                 "word/styles.xml": _STYLES, "word/_rels/document.xml.rels": _DOC_RELS, "docProps/core.xml": core}
        with zipfile.ZipFile(Path(path), "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in parts.items():
                info = zipfile.ZipInfo(name, _FIXED)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, text.encode("utf-8"))
        return Path(path)
