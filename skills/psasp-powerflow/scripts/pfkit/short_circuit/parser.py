"""Import native short-circuit results from an exported table with an explicit column mapping."""
from __future__ import annotations

import csv
import io
import math
from pathlib import Path

from .. import textcodec
from ..common import check, number
from . import fault as F

FIELDS = ("mode", "location", "type", "fault_ka", "ia_ka", "ib_ka", "ic_ka", "i1_ka", "i2_ka", "i0_ka",
          "i3i0_ka", "sk_mva", "kv_base")


def _rows(path, sheet):
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            ws = book[sheet] if sheet else book.worksheets[0]
            return [list(r) for r in ws.iter_rows(values_only=True)]
        finally:
            book.close()
    check(path.stat().st_size <= 48 * 1024**2, "导入文件过大")
    text = textcodec.decode(path.read_bytes())[0]
    dialect = "excel-tab" if text.count("\t") > text.count(",") else "excel"
    return [r for r in csv.reader(io.StringIO(text), dialect=dialect)]


def read(path, mapping):
    """mapping: {columns: {field: header or 0-based index}, header_row, sheet, units, type_map, mode}."""
    check(isinstance(mapping, dict) and isinstance(mapping.get("columns"), dict), "需要 mapping.columns")
    allowed = {"columns", "header_row", "sheet", "units", "type_map", "mode", "location_map"}
    check(set(mapping) <= allowed, f"mapping 只接受 {sorted(allowed)}")
    cols = mapping["columns"]
    check(set(cols) <= set(FIELDS), f"columns 字段只接受 {FIELDS}")
    check("location" in cols and "type" in cols and ("fault_ka" in cols or "ia_ka" in cols),
          "至少映射 location、type 和 fault_ka（或 ia_ka）")
    rows = _rows(path, mapping.get("sheet"))
    header_row = int(mapping.get("header_row", 1))
    check(0 <= header_row <= len(rows), "header_row 超出表格行数")
    header = [str(c).strip() if c is not None else "" for c in rows[header_row - 1]] if header_row else []
    index = {}
    for field, col in cols.items():
        if isinstance(col, int) and not isinstance(col, bool):
            index[field] = col
        else:
            check(str(col) in header, f"表头中没有 {col!r}")
            check(header.count(str(col)) == 1, f"表头 {col!r} 重复")
            index[field] = header.index(str(col))
    units = mapping.get("units") or {}
    cur = str(units.get("current", "kA"))
    check(cur in ("kA", "A", "pu"), "units.current 只接受 kA、A 或 pu")
    scale = 0.001 if cur == "A" else 1.0
    base_mva = number(units.get("base_mva", 100))
    type_map = {str(k).strip(): F.kind(v) for k, v in (mapping.get("type_map") or {}).items()}
    loc_map = {str(k).strip(): str(v) for k, v in (mapping.get("location_map") or {}).items()}
    out, problems = [], []
    for n, row in enumerate(rows[header_row:], header_row + 1):
        if not any(c not in (None, "") for c in row):
            continue
        try:
            def get(field, row=row):
                i = index[field]
                return row[i] if i < len(row) else None
            raw_type = str(get("type")).strip()
            item = dict(row=n, location=loc_map.get(str(get("location")).strip(), str(get("location")).strip()),
                        type=type_map.get(raw_type) or F.kind(raw_type),
                        mode=str(get("mode")).strip() if "mode" in index else mapping.get("mode"))
            if "kv_base" in index and get("kv_base") not in (None, ""):
                item["kv_base"] = number(get("kv_base"))
            for field in FIELDS[3:-1]:
                if field in index and get(field) not in (None, ""):
                    v = number(get(field))
                    if field.endswith("_ka") and cur == "pu":
                        check(item.get("kv_base"), "电流单位为 pu 时需要映射 kv_base")
                        v = v * base_mva / (math.sqrt(3) * item["kv_base"])
                    elif field.endswith("_ka"):
                        v *= scale
                    item[field] = v
            if "fault_ka" not in item:
                item["fault_ka"] = max(item.get(k, 0.0) for k in ("ia_ka", "ib_ka", "ic_ka"))
            out.append(item)
        except ValueError as exc:
            problems.append(f"第 {n} 行 {exc}")
    check(out, "没有导入任何短路结果行")
    return dict(source="psasp-sc-import", file=Path(path).name, faults=out, problems=problems,
                units=cur, verified=False, note="导入值按映射换算，需对照原软件界面抽查")
