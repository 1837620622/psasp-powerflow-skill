"""Read literal short-circuit magnitudes under an explicit column and unit contract."""
from __future__ import annotations

import math
from pathlib import Path

from ..audit import _blank, _formula, _recorded, sheet_rows
from ..common import check, digest, number
from . import fault as F

FIELDS = ("mode", "location", "type", "fault_ka", "ia_ka", "ib_ka", "ic_ka", "i1_ka", "i2_ka", "i0_ka",
          "i3i0_ka", "sk_mva", "kv_base")
_PHASES = ("ia_ka", "ib_ka", "ic_ka")


def _indexes(rows, cols, start):
    check(type(start) is int and 0 <= start < len(rows), "header_row 须为非负整数，且表头后应有数据")
    header = ["" if _blank(c) or _formula(c) else str(c).strip() for c in rows[start - 1]] if start else []
    width = len(header) if start else max(map(len, rows))
    index = {}
    for field, col in cols.items():
        if type(col) is int:
            check(0 <= col < width, f"{field} 的列号超出表格范围")
            index[field] = col
        else:
            check(isinstance(col, str) and col.strip() and header.count(col.strip()) == 1,
                  f"表头 {col!r} 不存在或重复")
            index[field] = header.index(col.strip())
    check(len(set(index.values())) == len(index), "不同字段不能映射到同一列")
    return index


def _item(row, index, n, loc_map, type_map, mode, cur, base):
    values = {}
    for field, i in index.items():
        check(i < len(row) and not _blank(row[i]) and not _formula(row[i]), f"{field} 为空或含公式")
        values[field] = str(row[i]).strip()
    loc, kind = values["location"], values["type"]
    item = dict(row=n, location=loc_map.get(loc, loc), type=type_map.get(kind) or F.kind(kind),
                mode=values.get("mode", mode))
    check(item["location"], "位置映射为空")
    if "kv_base" in values:
        item["kv_base"] = number(values["kv_base"])
        check(item["kv_base"] > 0, "基准电压须为正")
    scale = 0.001 if cur == "A" else 1.0
    if cur == "pu":
        scale = base / (math.sqrt(3) * item["kv_base"])
        check(math.isfinite(scale) and scale > 0, "基准电流超出范围")
    for field in FIELDS[3:-1]:
        if field in values:
            value = float(_recorded(values[field]))
            converted = value * scale if field.endswith("_ka") else value
            check(value >= 0 and math.isfinite(converted) and (converted or not value), f"{field} 幅值超出范围")
            item[field] = converted
    if "fault_ka" not in item:
        item["fault_ka"] = max(item[k] for k in _PHASES)
    return item


def read(path, mapping):
    check(isinstance(mapping, dict) and isinstance(mapping.get("columns"), dict), "需要 mapping.columns")
    allowed = {"columns", "header_row", "sheet", "units", "type_map", "mode", "location_map", "encoding"}
    check(set(mapping) <= allowed, f"mapping 只接受 {sorted(allowed)}")
    cols = mapping["columns"]
    check(set(cols) <= set(FIELDS), f"columns 字段只接受 {FIELDS}")
    check({"location", "type"} <= cols.keys() and ("fault_ka" in cols or set(_PHASES) <= cols.keys()),
          "至少映射 location、type 和 fault_ka，或用完整的 ia_ka、ib_ka、ic_ka 取最大相电流")
    units = mapping.get("units")
    check(isinstance(units, dict) and set(units) <= {"current", "base_mva"}, "请明确单位 units.current")
    cur = units.get("current")
    check(cur in ("kA", "A", "pu"), "units.current 只接受 kA、A 或 pu")
    base = number(units.get("base_mva", 0))
    if cur == "pu":
        check(base > 0 and "kv_base" in cols, "标幺电流需要正数 units.base_mva 和 kv_base 列")
    mode = mapping.get("mode")
    check(mode is None or ("mode" not in cols and isinstance(mode, str) and mode.strip()),
          "运行方式只能选用 mode 列或固定的非空 mode")
    for key in ("type_map", "location_map"):
        check(isinstance(mapping.get(key, {}), dict), f"{key} 须为映射表")
    type_map = {str(k).strip(): F.kind(v) for k, v in mapping.get("type_map", {}).items()}
    loc_map = {str(k).strip(): str(v).strip() if v is not None else ""
               for k, v in mapping.get("location_map", {}).items()}
    path = Path(path)
    check(path.stat().st_size < 32_000_000, "导入文件过大")
    before = digest(path)
    rows = sheet_rows(path, mapping.get("sheet"), encoding=mapping.get("encoding"), allow_xlsm=True)
    check(before == digest(path), "短路表在读取过程中发生变化")
    start = mapping.get("header_row", 1)
    index = _indexes(rows, cols, start)
    out, problems = [], []
    for n, row in enumerate(rows[start:], start + 1):
        if all(_blank(c) for c in row):
            continue
        try:
            out.append(_item(row, index, n, loc_map, type_map, mode.strip() if mode else None, cur, base))
        except ValueError as exc:
            problems.append(f"第 {n} 行 {exc}")
    check(out, "没有导入任何短路结果行。" + "；".join(problems[:3]))
    return dict(source="psasp-sc-import", file=path.name, file_sha256=before, faults=out, problems=problems,
                ok=not problems, units=cur, verified=False, note="导入值按映射换算，需对照原软件界面抽查")
