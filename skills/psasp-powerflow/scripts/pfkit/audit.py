"""Read-only PSASP engineering evidence and independent export checks."""
from __future__ import annotations

import csv
import io
import math
import re
import stat
import struct
from decimal import Decimal, InvalidOperation, localcontext
from itertools import islice
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from . import textcodec
from .common import Problem, _physical, check, digest, load, number, table

SCHEMA = Path(__file__).resolve().parents[2] / "assets" / "psasp-741-schema.json"


def inventory(folder):
    """List case artefacts by directory; never silently select the newest job."""
    folder = Path(folder)
    root_resolved = folder.resolve()
    paths, findings = [], []
    pending: list[tuple[Path, int]] = [(folder, 0)]
    visited = 0
    while pending:
        cur, depth = pending.pop()
        try:
            entries = list(cur.iterdir())
        except OSError:
            continue
        for p in entries:
            visited += 1
            check(visited <= 50_000, "工程目录文件过多，请选择单个工程目录")
            try:
                st = p.lstat()
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
                continue
            if stat.S_ISDIR(st.st_mode):
                if depth + 1 < 8:
                    pending.append((p, depth + 1))
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if not p.resolve().is_relative_to(root_resolved):
                continue
            low = p.name.lower()
            if low in ("lf.l0", "lf.cal", "lfcal.lis", "lf.lp1", "cdb_bus.myd") or (
                p.suffix.lower() in (".psasp", ".slg") or re.fullmatch(r"(?:ls|lf)_\w+_\d+\.myd", low)
            ):
                paths.append(dict(path=p.relative_to(folder).as_posix(),
                                  bytes=st.st_size, modified_ns=st.st_mtime_ns))
                check(len(paths) < 15000, "工程范围过大，请选择单个工程目录")
    if len([p for p in paths if p["path"].lower().endswith("lf.cal")]) > 1:
        findings.append("存在多份潮流结果，请按方案、作业和计算时间定位，不混拼不同目录")
    return {"artifacts": sorted(paths, key=lambda p: p["path"]), "findings": findings}


def database(folder, dest):
    """Read fixed-size MYD rows from an offline copy, with structural safeguards."""
    specs = load(SCHEMA)
    counts, ignored = {}, []
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() != ".myd":
            continue
        st = _physical(path)
        check(st is not None and stat.S_ISREG(st.st_mode), "禁止数据库链接或特殊文件")
        name = path.stem.lower()
        if name not in specs:
            ignored.append(path.name)
            continue
        spec = specs[name]
        size = spec["bytes"]
        length = st.st_size
        check(length % size == 0 and length < 64_000_000, f"{name} 表结构不匹配，已停止")
        check(name not in counts, "同名数据表")
        before = digest(path)
        decoded = []
        with path.open("rb") as fp:
            for _ in range(length // size):
                buf = fp.read(size)
                check(len(buf) == size, f"{name} 读取不完整")
                # MyISAM fixed-row bit 0 == 0 indicates a deleted record slot; bits 1..7 are NULL flags.
                if (buf[0] & 1) == 0:
                    continue
                record = {}
                for col, (pos, typ, n) in spec["fields"].items():
                    data = buf[pos:pos+n]
                    if typ == "str":
                        # Truncate at first NUL byte in fixed C-string slots to ignore stale tail bytes.
                        raw_str = data.split(b"\x00", 1)[0].rstrip(b" ")
                        try:
                            x = raw_str.decode("gb18030")
                        except UnicodeDecodeError as exc:
                            raise Problem(f"{name} 字符串 GB18030 解码失败") from exc
                        check(all(ch.isprintable() for ch in x), f"{name} 字符串含控制符")
                    else:
                        x = struct.unpack("<i" if typ == "int" else "<d", data)[0]
                        if typ != "int" and math.isnan(x) and not (name == "cdb_bus" and col == "Base_kV"):
                            x = None
                        else:
                            check(math.isfinite(x), f"{name} 数值异常")
                    record[col] = x
                if name == "cdb_bus":
                    check(record.get("Bus_Name") and 0 < record["Base_kV"] < 2000,
                          "母线名或基准电压校验失败")
                decoded.append(record)
        check(before == digest(path), f"{name} 在读取过程中变化，请先复制已关闭的工程")
        counts[name] = dict(rows=len(decoded), sha256=before)
        table(dest / f"{name}.csv", decoded)
    check(bool(counts), "请指定工程副本中含 cdb_*.MYD 的 db 目录")
    return dict(profile="7.41-fixed-candidate", counts=counts, skipped=ignored,
                note="仅基础库，非作业结果。需与本机同版本报表核对，跳过表不推断。")


def _bounded_rows(rows):
    result = []
    cells = 0
    for row in rows:
        cells += len(row)
        check(len(result) < 60000 and len(row) <= 200 and cells <= 3_000_000,
              "导出表范围过大，请按作业和设备类型拆分")
        result.append(row)
    return result


def sheet_rows(path, sheet=None, *, encoding=None, metadata=None, allow_xlsm=False):
    """Read literal values only. Never treat an Excel formula cache as evidence."""
    check(path.is_file() and not path.is_symlink() and path.stat().st_size < 32_000_000,
          "拒绝链接或超过 32 MB 的导出表")
    if path.suffix.lower() == ".xlsx" or (allow_xlsm and path.suffix.lower() == ".xlsm"):
        check(encoding is None, "XLSX 不能指定文本编码")
        from openpyxl import load_workbook
        from xml.etree.ElementTree import ParseError
        try:
            with ZipFile(path) as archive:
                files = archive.infolist()
                check(sum(x.file_size for x in files) < 80_000_000 and len(files) <= 5000,
                      "工作簿解压后过大")
                check(len(files) == len(set(x.filename for x in files)), "工作簿存在重复条目")
            book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
            try:
                check(sheet is not None or len(book.worksheets) == 1, "有多个工作表，请指定 sheet")
                if sheet is not None:
                    check(isinstance(sheet, str) and sheet in [s.title for s in book.worksheets],
                          "sheet 指定的工作表不存在")
                ws = book[sheet] if sheet is not None else book.worksheets[0]
                check((ws.max_row or 1) <= 60000 and (ws.max_column or 1) <= 200, "工作表范围过大")
                # Some writers set an incorrect used range. Count the records actually stored.
                ws.reset_dimensions()
                return _bounded_rows([
                    _FORMULA if c.data_type == "f" else c.value for c in row
                ] for row in ws.iter_rows())
            finally:
                book.close()
        except (BadZipFile, KeyError, ParseError) as exc:
            raise Problem("工作簿结构损坏，无法核对") from exc
    check(sheet is None, "只有 XLSX 可指定 sheet")
    check(path.suffix.lower() in (".csv", ".tsv", ".txt"), "输入须为 CSV / TSV / XLSX")
    blob = path.read_bytes()
    text, info = textcodec.decode_with_info(blob, encoding)
    if metadata is not None:
        metadata.update(info)
    check("\x00" not in text, "文本编码或格式不支持")
    # Ignore delimiters within quoted text, particularly names containing commas.
    sample = list(islice(io.StringIO(text, newline=""), 80))

    def score(c):
        widths = [len(r) for r in csv.reader(sample, delimiter=c)]
        return sum(n > 1 for n in widths), sum(widths)

    try:
        delim = "\t" if path.suffix.lower() == ".tsv" else max((",", "\t", ";"), key=score)
        return _bounded_rows(csv.reader(io.StringIO(text, newline=""), delimiter=delim, strict=True))
    except csv.Error as exc:
        raise Problem("导出文本分隔符或引用格式无效") from exc


_FORMULA = object()


def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def _formula(v):
    return v is _FORMULA or (isinstance(v, str) and v.lstrip().startswith("="))


def _recorded(value):
    """Validate the finite numeric range, preserving all digits supplied by the reader."""
    as_float = number(value)
    try:
        exact = Decimal(str(value).strip().replace("D", "E").replace("d", "e"))
    except InvalidOperation as exc:
        raise Problem("无法识别记录中的数值") from exc
    check(not exact or as_float != 0, "数值小于可记录的非零范围")
    return exact if exact else Decimal(0)


def _multiply(value, scale):
    with localcontext() as ctx:
        ctx.prec = len(value.as_tuple().digits) + len(scale.as_tuple().digits)
        return value * scale


def _gap(a, b):
    # Do not let context rounding or binary ulps extend an absolute tolerance.
    with localcontext() as ctx:
        ctx.prec = max(a.adjusted(), b.adjusted()) - min(a.as_tuple().exponent, b.as_tuple().exponent) + 2
        return a - b


def _audit_fields(kind, mapping):
    check(kind in ("buses", "branches"), "只接受母线表或支路表")
    fields = (("vm", "deg", "kv", "pd", "qd", "pg", "qg") if kind == "buses" else
              ("pi", "pj", "qi", "qj", "loss", "load_pct"))
    cols = mapping.get("columns")
    check(isinstance(cols, dict) and cols and set(cols) <= set(fields),
          f"请显式填写非空 columns 映射，{kind} 可选字段为 {', '.join(fields)}")
    eps = _recorded(mapping.get("atol", 0.0001))
    check(eps >= 0, "容差不可为负")
    scale, digits = mapping.get("scale", {}), mapping.get("decimals", {})
    check(isinstance(scale, dict) and isinstance(digits, dict)
          and (set(scale) | set(digits)) <= set(cols), "换算和精度须对应已选字段")
    rules = {}
    for field, col in cols.items():
        mult = _recorded(scale.get(field, 1))
        check(mult != 0, "换算系数不能为零")
        tolerance = eps
        if field in digits:
            dp = digits[field]
            check(type(dp) is int and 0 <= dp <= 15, "导出小数位数应为 0 至 15 的整数")
            tolerance = max(eps, _multiply(mult.copy_abs(), Decimal(f"5e-{dp + 1}")))
        rules[field] = col, mult, tolerance
    return rules


def _index(data, key):
    indexed = {}
    for row in data:
        raw = row.get(key)
        check(isinstance(raw, (str, int)) and not isinstance(raw, bool) and str(raw).strip(),
              f"基准 {key} 缺失或格式无效")
        idx = str(raw).strip()
        check(idx not in indexed, f"基准 {key} 重复 {idx}")
        indexed[idx] = row
    return indexed


def _identifier(raw, source):
    if _blank(raw):
        return ""
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    token = str(raw).strip()
    # Exported text fields that might trigger spreadsheet formulas are escaped.
    if token.startswith(("'-", "'+", "'=", "'@")) and token not in source and token[1:] in source:
        return token[1:]
    return token


def audit_export(path, result, mapping):
    """Compare complete keyed records. Missing cells never imply a numeric zero."""
    check(result.get("converged") is True and not result.get("stale") and
          result.get("fresh") is not False, "基准未收敛或已过期，无法核对导出")
    allowed = {"table", "columns", "key", "sheet", "header", "id_column", "atol",
               "scale", "decimals", "encoding"}
    check(isinstance(mapping, dict) and set(mapping) <= allowed, "存在未知导出映射参数")
    kind = mapping.get("table", "buses")
    rules = _audit_fields(kind, mapping)
    key = mapping.get("key", "id")
    check(key in ("name", "id"), "key 仅允许 id 或 name")
    source = _index(result[kind], key)
    check(source, "基准数据为空")
    head = mapping.get("header", 1)
    check(type(head) is int and head > 0, "表头行数从 1 开始")
    id_col = mapping.get("id_column", key)
    names = [id_col] + [rule[0] for rule in rules.values()]
    check(all(isinstance(c, str) and c.strip() for c in names)
          and len(set(names)) == len(names), "列映射不能空白或重复")
    check(path.is_file() and not path.is_symlink() and path.stat().st_size < 32_000_000,
          "拒绝链接或超过 32 MB 的导出表")
    initial = digest(path)
    metadata = {}
    rows = sheet_rows(path, mapping.get("sheet"), metadata=metadata, encoding=mapping.get("encoding"))
    check(digest(path) == initial, "导出文件在读取过程中发生变化")
    if any(not _blank(v) for row in rows for v in row):
        check(head <= len(rows), "表头行无效")
        header = ["" if _blank(v) or _formula(v) else str(v).strip() for v in rows[head-1]]
        check(all(header.count(c) == 1 for c in names),
              "表头缺失或重名，需显式指定 id_column 与 columns")
    else:
        header = []
    # Do not guess localised labels. Only report unused headers that also name
    # a numeric reference field. IDs and topology keys identify records.
    numeric = {field.casefold() for row in source.values() for field, value in row.items()
               if type(value) in (int, float) and field not in ("id", "i", "j", "circuit")}
    unchecked = [name for name in dict.fromkeys(header)
                 if name not in names and name.casefold() in numeric]
    seen, issues = set(), []
    stats = {field: dict(checked=0, zeros=0, unexpected_zeros=0,
                         tolerance=number(tol), scale=number(mult)) for field, (_, mult, tol) in rules.items()}
    # A three-winding star may have a pu voltage but no physical line voltage.
    exempt = {uid for uid, rec in source.items() if kind == "buses" and "kv" in rules
              and rec.get("virtual") and rec.get("kv") is None and rec.get("base_kv") is None}
    expected = len(source) * len(rules) - len(exempt)
    populated = matched = 0
    for i, raw in enumerate(rows[head:], head+1):
        if all(_blank(v) for v in raw):
            continue
        populated += 1
        rec = dict(zip(header, raw, strict=False))
        if any(not _blank(v) for v in raw[len(header):]):
            issues.append(dict(row=i, code="EXTRA_COLUMNS"))
        if _formula(rec.get(id_col)):
            issues.append(dict(row=i, code="FORMULA", field=key))
            continue
        idx = _identifier(rec.get(id_col), source)
        if not idx or idx in seen or idx not in source:
            code = "MISSING_KEY" if not idx else "DUPLICATE" if idx in seen else "UNKNOWN"
            issues.append(dict(row=i, id=idx, code=code))
            continue
        seen.add(idx)
        for field, (col, mult, eps) in rules.items():
            ref, exported = source[idx].get(field), rec.get(col)
            where = dict(row=i, id=idx, field=field)
            matched += int(not _blank(exported))
            if field == "kv" and idx in exempt and _blank(exported):
                continue
            if ref is None:
                issues.append(dict(**where, code="REFERENCE_MISSING"))
                continue
            if _formula(exported):
                issues.append(dict(**where, code="FORMULA"))
                continue
            if _blank(exported):
                issues.append(dict(**where, code="BLANK"))
                continue
            try:
                observed = _multiply(_recorded(exported), mult)
                reference = _recorded(ref)
                value, want = number(observed), number(reference)
                check(not observed or value != 0, "换算后数值过小")
            except (OverflowError, TypeError, ValueError):
                issues.append(dict(**where, code="MISSING_OR_INVALID"))
                continue
            mismatch = _gap(observed, reference).copy_abs() > eps
            details = stats[field]
            details["checked"] += 1
            details["zeros"] += int(value == 0)
            details["unexpected_zeros"] += int(value == 0 and mismatch)
            if mismatch:
                issues.append(dict(**where, code="DIFFERENCE", expected=want, observed=value,
                                   expected_decimal=str(reference), observed_decimal=str(observed)))
    for idx in sorted(set(source) - seen):
        issues.append(dict(id=idx, code="MISSING_ID"))
    count = sum(d["checked"] for d in stats.values())
    complete = (count == expected
                and all(item["code"] == "DIFFERENCE" for item in issues))
    zero_fields = [f for f, d in stats.items()
                   if d["zeros"] == d["checked"] and d["unexpected_zeros"]]
    if not populated or (not matched and len(seen) == populated == len(source)
                         and all(issue["code"] == "BLANK" for issue in issues)):
        status = "EMPTY"
    elif not complete:
        status = "MISMATCH"
    elif zero_fields:
        status = "ALL_ZERO" if all(d["zeros"] == d["checked"]
                                    for d in stats.values()) else "ZERO_COLUMN"
    elif any(d["unexpected_zeros"] for d in stats.values()):
        status = "PARTIAL_ZERO"
    else:
        status = "MISMATCH" if issues else "MATCH"
    return dict(status=status, checked=count, expected=expected, text_format=metadata,
                unchecked_columns=unchecked, excluded_virtual_kv=sorted(exempt),
                zero_fields=zero_fields, field_stats=stats, source_sha256=initial,
                issues=issues, ok=status == "MATCH")


def _pair_reversed(a, b):
    """Only pair missing native LF IDs if the complete reverse tuple exists."""
    aligned = b.copy()
    for key in sorted(a.keys() - b.keys()):
        left = a[key]
        if not re.fullmatch(r"[LT]-?[0-9]+_-?[0-9]+_[0-9]+", key):
            continue
        i, j, circuit = left["i"], left["j"], left["circuit"]
        reverse = f"{key[0]}{j}_{i}_{circuit}"
        if reverse not in b or reverse in a:
            continue
        right = b[reverse]
        if (left["kind"], circuit, i, j) == (
                right.get("kind"), right.get("circuit"), right["j"], right["i"]):
            aligned[key] = aligned.pop(reverse)
    return aligned


_DIFF_COLUMNS = {
    "buses": ("vm", "kv", "deg", "pg", "pd", "qg", "qd"),
    "branches": ("pi", "qi", "pj", "qj", "loss", "load_pct"),
    "shunts": ("pi", "qi", "pj", "qj", "loss"),
    "dc_lines": ("p_i_mw", "q_i_mvar", "p_j_mw", "q_j_mvar", "loss_mw"),
}


def _diff_limits(atol):
    limits = {field: (1e-9 if field == "vm" else 1e-6)
              for fields in _DIFF_COLUMNS.values() for field in fields}
    if atol is not None:
        check(isinstance(atol, dict) and atol.keys() <= limits.keys(),
              f"diff 的 atol 须为字段映射，可选字段为 {', '.join(limits)}")
        for field, value in atol.items():
            check(type(value) in (float, int) and value >= 0, f"{field} 容差应为非负数")
            limits[field] = number(value)
    return limits


def diff(left, right, atol=None):
    check(all(r.get("converged") is True and not r.get("stale") and r.get("fresh") is not False
              for r in (left, right)), "两批结果均须收敛且未过期")
    limits = _diff_limits(atol)
    thresholds = {key: Decimal(str(value)) for key, value in limits.items()}
    changes, reversed_branches = [], []
    compared = 0
    other_end = {"pi": "pj", "pj": "pi", "qi": "qj", "qj": "qi"}
    for name, cols in _DIFF_COLUMNS.items():
        a, b = [_index(r.get(name, []), "id") for r in (left, right)]
        if name == "branches":
            b = _pair_reversed(a, b)
        for k in sorted(a.keys() | b.keys()):
            if k not in b or k not in a:
                changes.append(dict(table=name, id=k, field="removed" if k not in b else "added"))
                continue
            flip = False
            if name in ("branches", "shunts"):
                for field, label in (("kind", "元件类型"), ("circuit", "回路号")):
                    check(a[k].get(field) == b[k].get(field), f"同编号支路 {k} 的{label}不同")
                u, v = [tuple("" if _blank(r[k].get(end)) else str(r[k][end]) for end in ("i", "j"))
                        for r in (a, b)]
                if name == "branches":
                    check(all(u) and (u == v or u == v[::-1]), f"同编号支路 {k} 的端点不同或缺失")
                    flip = u != v
                    if flip:
                        reversed_branches.append(k)
                else:
                    check(u == v and u[0] == u[1], f"同编号并联支路 {k} 的端点不同")
            for f in cols:
                g = other_end.get(f, f) if flip else f
                x, y = a[k].get(f), b[k].get(g)
                before = None if x is None else _recorded(x)
                after = None if y is None else _recorded(y)
                if before is None and after is None:
                    continue
                delta = None
                if before is not None and after is not None:
                    compared += 1
                    if before == after:
                        continue
                    gap = _gap(after, before)
                    if gap.copy_abs() <= thresholds[f]:
                        continue
                    delta = number(gap)
                changes.append(dict(table=name, id=k, field=f, before=x, after=y, delta=delta))
    check(compared or changes, "两份结果没有可比的数值，请检查母线和支路数据")
    return dict(changed=len(changes), ok=not changes, differences=changes, reversed_branches=reversed_branches,
                compared=compared, atol=limits)


def workbook(folder, result):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    from .common import cell
    book = Workbook()
    book.remove(book.active)
    for label, data in (("Run", [{"source": result["source"], "input_hash": result["input_hash"],
                                  "base_mva": result["base_mva"], **result["summary"]}]),
                        ("Buses", result["buses"]), ("Branches", result["branches"]),
                        ("Shunts", result.get("shunts")), ("DC-Lines", result.get("dc_lines")),
                        ("Iterations", result.get("trace")), ("PV-PQ", result.get("q_limits")),
                        ("Warnings", [{"warning": str(t)} for t in result.get("warnings", [])])):
        if not data:
            continue
        ws = book.create_sheet(label)
        if not isinstance(data[0], dict):
            data = [{"event": str(x)} for x in data]
        keys = list(dict.fromkeys(k for row in data for k in row))
        ws.append([cell(k) for k in keys])
        for row in data:
            ws.append([cell(str(v) if isinstance(v, (list, dict)) else v)
                       for v in (row.get(k) for k in keys)])
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for j, c in enumerate(ws[1], 1):
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="12364A")
            ws.column_dimensions[get_column_letter(j)].width = max(
                16, min(70, max(len(str(row.get(c.value, ""))) for row in data) + 4), len(c.value)+3)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if isinstance(c.value, float):
                    c.number_format = "0.000000"
    book.save(folder / "results.xlsx")
