"""Read literal short-circuit magnitudes under an explicit column and unit contract."""
from __future__ import annotations

import math
import stat
from pathlib import Path

from ..audit import _blank, _formula, _recorded, sheet_rows
from ..common import _physical, check, digest, number
from . import fault as F

FIELDS = ("mode", "location", "type", "fault_ka", "ia_ka", "ib_ka", "ic_ka", "i1_ka", "i2_ka", "i0_ka",
          "i3i0_ka", "sk_mva", "kv_base")
_PHASES = ("ia_ka", "ib_ka", "ic_ka")
_BLANK_RULES = {
    "i3i0_ka": ({"3ph"}, "三相对称短路不涉及零序回路，原表 3I0 留空"),
    "sk_mva": ({"1ph", "2ph", "2phg"}, "独立模型只定义三相短路容量，原表容量留空"),
}


def blank_note(item, field):
    """Only an explicitly empty, mapped cell can be exempt. Never infer zero."""
    if field not in _BLANK_RULES or field not in item or item[field] is not None:
        return None
    kinds, reason = _BLANK_RULES[field]
    if item["type"] in kinds:
        return dict(row=item.get("row"), mode=item.get("mode"), location=item["location"], type=item["type"],
                    quantity=field, reason=reason)
    return None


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


def _item(row, index, n, loc_map, type_map, mode, cur, base, *, workbook=False):
    values = {}
    for field, i in index.items():
        # XLSX can omit empty trailing cells on disk. A short delimited row is malformed.
        check(i < len(row) or workbook, f"{field} 缺列")
        cell = row[i] if i < len(row) else None
        check(not _formula(cell), f"{field} 含公式")
        if _blank(cell):
            check(field in _BLANK_RULES, f"{field} 为空")
            values[field] = None
        else:
            values[field] = str(cell).strip()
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
            if values[field] is None:
                item[field] = None
                check(blank_note(item, field), f"{field} 为空")
                continue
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
    info = _physical(path)
    check(info is not None and stat.S_ISREG(info.st_mode), "短路结果文件必须是本地普通实体文件，拒绝链接")
    check(info.st_size < 32_000_000, "导入文件过大")
    before = digest(path)
    rows = sheet_rows(path, mapping.get("sheet"), encoding=mapping.get("encoding"), allow_xlsm=True)
    check(before == digest(path), "短路表在读取过程中发生变化")
    start = mapping.get("header_row", 1)
    index = _indexes(rows, cols, start)
    out, problems = [], []
    workbook = path.suffix.lower() in (".xlsx", ".xlsm")
    for n, row in enumerate(rows[start:], start + 1):
        if all(_blank(c) for c in row):
            continue
        try:
            out.append(_item(row, index, n, loc_map, type_map, mode.strip() if mode else None, cur, base,
                             workbook=workbook))
        except ValueError as exc:
            problems.append(f"第 {n} 行 {exc}")
    check(out, "没有导入任何短路结果行。" + "；".join(problems[:3]))
    exempt = [note for item in out for field in _BLANK_RULES if (note := blank_note(item, field))]
    return dict(source="psasp-sc-import", file=path.name, file_sha256=before, faults=out, problems=problems,
                not_applicable=exempt, ok=not problems, units=cur, verified=False,
                note="导入值按映射换算，需对照原软件界面抽查")
