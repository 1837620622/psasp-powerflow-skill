"""Validate model workbook parts before the streaming reader interprets any cells."""
from __future__ import annotations

import re
from xml.parsers.expat import ParserCreate

from ..common import Problem, check

_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")


def _reject_dtd(*_args):
    raise Problem("模型工作簿不能含 DTD 声明")


def _coordinates(part):
    """Reject row or column aliases before openpyxl can silently replace a value."""
    from openpyxl.utils.cell import column_index_from_string

    row = column = 0

    def start(tag, attrs):
        nonlocal row, column
        element = tag.rsplit("}", 1)[-1]
        if element == "row":
            index = int(attrs.get("r", row + 1))
            check(row < index <= 1_048_576, f"工作簿 {part} 行号超出范围、重复或顺序错误")
            row, column = index, 0
        elif element == "c":
            check("s" not in attrs or attrs["s"].isdecimal(), f"工作簿 {part} 的样式索引无效")
            ref = attrs.get("r")
            if ref is None:
                column += 1
                return
            match = _CELL.fullmatch(ref.upper())
            check(match and int(match[2]) == row, f"工作簿 {part} 单元格引用无效 {ref}")
            index = column_index_from_string(match[1])
            check(index > column, f"工作簿 {part} 单元格重复或顺序错误 {ref}")
            column = index
        elif element in ("v", "f", "is"):
            # Do not trust worksheet dimensions. Styles can extend beyond the data area.
            check(row <= 60_000 and column <= 200, f"工作簿 {part} 数据范围过大")

    return start


def preflight(archive):
    entries = archive.infolist()
    check(len(entries) <= 5000 and sum(e.file_size for e in entries) < 80_000_000,
          "工作簿解压后过大或条目过多")
    check(len(entries) == len({e.filename for e in entries}), "工作簿存在重复条目")
    for entry in entries:
        name = entry.filename.casefold()
        if not name.endswith((".xml", ".rels")):
            continue
        parser = ParserCreate(namespace_separator="}")
        parser.StartDoctypeDeclHandler = _reject_dtd
        if name.startswith("xl/worksheets/") and name.endswith(".xml"):
            parser.StartElementHandler = _coordinates(entry.filename)
        with archive.open(entry) as stream:
            parser.ParseFile(stream)
