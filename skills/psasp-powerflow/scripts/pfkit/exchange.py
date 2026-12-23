"""Versioned engineering workbook exchange. 传康Kk. Does not run Excel or VBA."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from . import ac
from .common import Problem, check, digest, load, number

SCHEMA = "PSASP-PF/1"
SAMPLE = Path(__file__).resolve().parents[2] / "assets" / "ring.json"
FIRST = 5
MAX_ROWS = 5000
NAVY, TEAL, INK = "10334A", "007E78", "142A3A"
BLUE, PALE, WHITE = "145889", "EBF5F5", "FFFFFF"

# Machine keys are stable across translations. Human labels carry units.
SHEETS = {
    "Case": (
        "01   /   工况与统一基准",
        "保持格式版本不变。工况名称和基准容量只填一行。",
        {"schema": "格式版本", "title": "工况名称", "base_mva": "基准容量 · MVA"},
    ),
    "Buses": (
        "02   /   母线、发电与负荷",
        "全网只设一个 SLACK。未填写类型按 PQ 处理。功率单位为 MW 和 Mvar，电压限值为标幺值。",
        {"id": "母线编号", "name": "母线名称", "kv": "基准电压 · kV", "type": "母线类型",
         "vm": "电压 · pu", "va": "相角 · °", "pd": "负荷 · MW", "qd": "负荷 · Mvar",
         "pg": "发电 · MW", "qg": "发电 · Mvar", "qmin": "无功下限 · Mvar",
         "qmax": "无功上限 · Mvar", "gs": "并联电导 · MW", "bs": "并联电纳 · Mvar",
         "vmin": "电压下限 · pu", "vmax": "电压上限 · pu"},
    ),
    "Branches": (
        "03   /   线路与双绕组变压器",
        "线路按 π 型等值。b 是全线总充电电纳。变比和相移作用在首端。并联回路必须分别编号。",
        {"id": "支路编号", "from": "首端母线", "to": "末端母线", "kind": "元件类型",
         "r": "电阻 · pu", "x": "电抗 · pu", "b": "总电纳 · pu", "tap": "变比 · pu",
         "shift": "移相 · °", "rate": "容量 · MVA", "enabled": "投运 · 1 或 0"},
    ),
    "ThreeWinding": (
        "04   /   三绕组变压器",
        "HM、HL、ML 分别为高中、高低、中低绕组间试验阻抗，务必换算到相同基准。每组三列全填或全空。",
        {"id": "设备编号", "h": "高压母线", "m": "中压母线", "l": "低压母线",
         "hm_r": "HM 电阻 · pu", "hm_x": "HM 电抗 · pu", "hl_r": "HL 电阻 · pu",
         "hl_x": "HL 电抗 · pu", "ml_r": "ML 电阻 · pu", "ml_x": "ML 电抗 · pu",
         "tap_h": "高压变比", "tap_m": "中压变比", "tap_l": "低压变比",
         "rate_h": "高压 · MVA", "rate_m": "中压 · MVA", "rate_l": "低压 · MVA",
         "enabled": "投运 · 1 或 0"},
    ),
    "Layout": (
        "05   /   单线图布局",
        "网格坐标向右、向下递增。手动布局至少覆盖所有实际母线。清空全部数据行后使用自动布局。",
        {"id": "节点或星点编号", "x": "水平坐标", "y": "垂直坐标"},
    ),
}
REQUIRED = {
    "Case": ("schema", "title", "base_mva"),
    "Buses": ("id",),
    "Branches": ("id", "from", "to", "x"),
    "ThreeWinding": ("id", "h", "m", "l", "hm_r", "hm_x", "hl_r", "hl_x", "ml_r", "ml_x"),
    "Layout": ("id", "x", "y"),
}
IDS = {"id", "from", "to", "h", "m", "l"}
GUIDE = [
    ("01", "统一基准", "在 Case 填基准容量。将所有线路和变压器阻抗换算到这个基准，避免混用欧姆和标幺值。"),
    ("02", "母线编号", "保留第 1 至 4 行，从第 5 行录入。首列使用文本编号。含前导零或超长编号必须以文本保存。"),
    ("03", "母线类型", "SLACK 指定电压和相角，PV 指定有功和电压，PQ 指定注入功率。负荷消耗取正。"),
    ("04", "默认参数", "空白功率为零，电压为 1 pu，相角为 0°，电压范围为 0.90 至 1.10 pu。无功上下限可选。"),
    ("05", "线路与变压器", "类型可选 line 或 2W。默认投运，默认变比为 1。容量留空时不校验热负荷。"),
    ("06", "三绕组试验", "在 ThreeWinding 单独填写，不要在 Branches 重复画三条星形支路。没有该设备就删除数据行。"),
    ("07", "布局与星点", "用 Layout 标注相对位置。非零星形等值可用设备编号加 .N 指定星点，省略时自动定位。"),
    ("08", "数值与公式", "首选粘贴数值。公式必须先完整重算并保存，工具仅读取缓存值，不启动 Excel。禁止宏和外链。"),
    ("09", "提交前复核", "检查蓝色输入区，清除不需要的样例行。筛选或隐藏的行仍会读取，停运请把 enabled 改为 0。"),
    ("10", "结果来源", "通过此表建立独立交流模型。PSASP 原生计算需要本机授权软件和对应作业，另走原生流程。"),
]


def _banner(ws, row, n, value, height, color, fill, size):
    from openpyxl.styles import Alignment, Font, PatternFill

    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=n)
    c = ws.cell(row, 1, value)
    c.font = Font(name="Microsoft YaHei", color=color, size=size, bold=row == 1)
    c.fill = PatternFill("solid", fgColor=fill)
    c.alignment = Alignment(vertical="center", horizontal="left", indent=1, wrap_text=True)
    ws.row_dimensions[row].height = height


def _style_sheet(ws, name, rows):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    caption, note, labels = SHEETS[name]
    n = len(labels)
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 90
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:4"
    ws.sheet_properties.tabColor = TEAL
    _banner(ws, 1, n, caption, 36, WHITE, NAVY, 15)
    _banner(ws, 2, n, note, 40, NAVY, PALE, 10)
    ws.freeze_panes = "B5"
    ws.row_dimensions[3].height = 24
    ws.row_dimensions[4].height = 23
    for k, (key, label) in enumerate(labels.items(), 1):
        letter = get_column_letter(k)
        col = ws.column_dimensions[letter]
        col.width = (38 if n == 3 else 21 if key in {"id", "name"} else 19)
        is_text = key in IDS or key in {"name", "schema", "title"}
        if is_text:
            col.number_format = "@"
        for row, title, fg in ((3, label, TEAL), (4, key, NAVY)):
            c = ws.cell(row, k, title)
            c.font = Font(name="Microsoft YaHei", size=10, color=WHITE, bold=True)
            c.fill = PatternFill("solid", fgColor=fg)
            c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        choices = {"enabled": "1,0", "type": "SLACK,PV,PQ", "kind": "line,2W"}
        if key in choices:
            dv = DataValidation(type="list", formula1=f'"{choices[key]}"', allow_blank=True)
            dv.showErrorMessage = True
            dv.error = "请使用下拉选项"
            ws.add_data_validation(dv)
            dv.add(f"{letter}{FIRST}:{letter}{MAX_ROWS + 4}")
        for j, record in enumerate(rows, FIRST):
            c = ws.cell(j, k, record.get(key))
            c.number_format = "@" if is_text else "General"
            c.font = Font(name="Microsoft YaHei", color=BLUE, size=10)
            c.fill = PatternFill("solid", fgColor=WHITE if j % 2 else "F0F6FA")
            c.alignment = Alignment(horizontal="left" if is_text else "right",
                                    vertical="center", indent=1)
            ws.row_dimensions[j].height = 23
    ws.auto_filter.ref = f"A4:{get_column_letter(n)}{max(5, 4 + len(rows))}"


def _flatten(t):
    record = dict(zip("hml", t["buses"]))
    record["id"] = t["id"]
    for key in ("hm", "hl", "ml"):
        record[key + "_r"], record[key + "_x"] = t[key]
    for field, tag in (("taps", "tap"), ("ratings", "rate")):
        if field in t:
            record.update({f"{tag}_{side}": v for side, v in zip("hml", t[field])})
    if "enabled" in t:
        record["enabled"] = int(t["enabled"])
    return record


def write_template(dest: Path) -> dict:
    """Write a self-contained, non-macro input workbook to a fresh run folder."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    source = load(SAMPLE)
    pages = {
        "Case": [dict(schema=SCHEMA, title=source["title"], base_mva=source["base_mva"])],
        "Buses": source["buses"],
        "Branches": source["branches"],
        "ThreeWinding": [_flatten(t) for t in source["three_winding"]],
        "Layout": [dict(id=k, x=v[0], y=v[1]) for k, v in source["layout"].items()],
    }
    book = Workbook()
    book.properties.creator = "传康Kk"
    book.properties.title = "PSASP Powerflow · 交流潮流输入工作簿"
    first = book.active
    first.title = "Guide"
    first.sheet_view.showGridLines = False
    first.sheet_properties.tabColor = NAVY
    for col, width in zip("ABC", (10, 22, 94)):
        first.column_dimensions[col].width = width
    _banner(first, 1, 3, "PSASP Powerflow    /    交流潮流输入工作簿", 44, WHITE, NAVY, 17)
    _banner(first, 2, 3, f"{SCHEMA}     ·     传康Kk     ·     仅供授权使用", 27, WHITE, TEAL, 10)
    for r, row in enumerate(GUIDE, 3):
        first.row_dimensions[r].height = 44
        for j, text in enumerate(row, 1):
            c = first.cell(r, j, text)
            c.font = Font(name="Microsoft YaHei", color=TEAL if j == 1 else INK,
                          size=11, bold=j < 3)
            c.fill = PatternFill("solid", fgColor=WHITE if r % 2 else PALE)
            c.alignment = Alignment(wrap_text=True, vertical="center", indent=1,
                                    horizontal="left")
    for name, rows in pages.items():
        _style_sheet(book.create_sheet(name), name, rows)
    path = Path(dest) / "case.xlsx"
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as fh:
        book.save(fh)
    book.close()
    return dict(file=path.name, schema=SCHEMA, source="workbook-template",
                sha256=digest(path), sheets=["Guide", *pages])


def _format_check(raw):
    """Limit OOXML size and reject files that depend on active content."""
    try:
        with ZipFile(BytesIO(raw)) as z:
            parts = z.infolist()
            names = [p.filename.lower() for p in parts]
            check(0 < len(parts) <= 400 and sum(p.file_size for p in parts) <= 64_000_000,
                  "工作簿解压大小超过 64 MB 或部件过多")
            check(len(set(names)) == len(names), "工作簿中有重复部件")
            forbidden = ("vbaproject", "macrosheet", "externallinks/", "embeddings/",
                         "activex/", "connections.xml", "querytables/")
            check(not any(any(key in n for key in forbidden) for n in names),
                  "工作簿包含宏、嵌入对象或外部连接，请先转换成静态 XLSX")
            check(not any(p.flag_bits & 1 for p in parts), "不支持加密工作簿")
            check(b"macroenabled" not in z.read("[Content_Types].xml").lower(),
                  "不接受启用宏的工作簿")
            for p in parts:
                if p.filename.lower().endswith((".xml", ".rels")):
                    text = z.read(p).lower()
                    check(b"<!doctype" not in text and b"<!entity" not in text,
                          "工作簿含实体或文档类型声明")
                    if p.filename.lower().endswith(".rels"):
                        check(b'targetmode="external"' not in text.replace(b"'", b'"'),
                              "工作簿含外部关系，请移除链接")
    except (BadZipFile, KeyError) as exc:
        raise Problem("损坏或不完整的 XLSX 文件") from exc


def _scalar(key, value):
    if key in IDS:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            check(abs(value) < 1e15 and float(value).is_integer(),
                  "数字编号须为不超过 15 位的整数，长编号请保存为文本")
            value = int(value)
        return ac.ident(value)
    if key in {"name", "schema", "title"}:
        text = str(value).strip()
        check(text.isprintable() and 0 < len(text) <= 128, "名称过长或存在控制字符")
        return text
    if key == "type":
        val = str(value).strip().upper()
        check(val in ("SLACK", "PV", "PQ"), "母线类型仅限 SLACK、PV 或 PQ")
        return val
    if key == "kind":
        val = str(value).strip().lower()
        check(val in ("line", "2w"), "支路类型仅限 line 或 2W")
        return "line" if val == "line" else "2W"
    if key == "enabled":
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)
        val = str(value).strip().lower()
        check(val in ("true", "false", "1", "0"), "投运状态须为 1 或 0")
        return val in ("true", "1")
    parsed = number(value)
    return int(parsed) if parsed.is_integer() and abs(parsed) <= 10**15 else parsed


def _read_rows(ws, cache, name):
    from openpyxl.utils import get_column_letter

    keys = list(SHEETS[name][2])
    check((ws.max_row or 0) <= MAX_ROWS + 4 and (ws.max_column or 0) <= 64,
          f"{name} 超出最大行列限制")
    # Ignore a stale producer-supplied bounding box, but enforce our own limits.
    ws.reset_dimensions()
    cache.reset_dimensions()
    rows, ids, found_header = [], set(), False
    for i, (row, values) in enumerate(zip(ws.iter_rows(), cache.iter_rows()), 1):
        check(i <= MAX_ROWS + 4 and len(row) <= 64, f"{name} 超出最大行列限制")
        if i == 4:
            found_header = True
            check([c.value for c in row[:len(keys)]] == keys, f"{name} 第 4 行字段顺序或名称不匹配")
        if i < 4:
            continue
        check(all(c.value is None for c in row[len(keys):]), f"{name} 第 {i} 行存在多余字段")
        if i == 4:
            continue
        record = {}
        for j, (key, c, cached) in enumerate(zip(keys, row, values), 1):
            label = f"{name}!{get_column_letter(j)}{i} ({key})"
            if c.data_type == "f":
                check(cached.value is not None and cached.data_type != "e",
                      f"{label} 公式缺少有效缓存，请在 Excel 重算后保存或粘贴为值")
                c = cached
            check(c.data_type != "e", f"{label} 是 Excel 错误值")
            if c.value is None or isinstance(c.value, str) and not c.value.strip():
                continue
            try:
                record[key] = _scalar(key, c.value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise Problem(f"{label} 无效。{exc}") from exc
        if not record:
            continue
        missing = set(REQUIRED[name]).difference(record)
        check(not missing, f"{name} 第 {i} 行缺少 {sorted(missing)}")
        if "id" in record:
            check(record["id"] not in ids, f"{name} 第 {i} 行编号重复 {record['id']}")
            ids.add(record["id"])
        rows.append(record)
    check(found_header, f"{name} 缺少第 4 行字段")
    return rows


def _three(row):
    item = {"id": row["id"], "buses": [row[k] for k in "hml"]}
    if "enabled" in row:
        item["enabled"] = row["enabled"]
    for name in ("hm", "hl", "ml"):
        item[name] = [row[f"{name}_r"], row[f"{name}_x"]]
    for prefix, key in (("tap", "taps"), ("rate", "ratings")):
        cols = [f"{prefix}_{k}" for k in "hml"]
        if any(k in row for k in cols):
            check(all(k in row for k in cols), f"{item['id']} 的 {prefix} 三列须一起填写")
            item[key] = [row[k] for k in cols]
    return item


def import_workbook(path: Path) -> dict:
    """Read a static workbook and validate the AC case before returning it."""
    from openpyxl import load_workbook

    path = Path(path)
    check(path.suffix.lower() == ".xlsx", "只接受 XLSX 格式的输入工作簿")
    check(path.is_file() and path.stat().st_size <= 16_000_000, "文件不存在或超过 16 MB")
    raw = path.read_bytes()
    _format_check(raw)
    books = []
    try:
        for as_values in (False, True):
            books.append(load_workbook(BytesIO(raw), read_only=True, data_only=as_values,
                                       keep_links=False))
        src, cache = books
        names = set(src.sheetnames)
        check(names == set(SHEETS) or names == set(SHEETS) | {"Guide"},
              "工作表名称不匹配，请使用完整模板，允许删除 Guide")
        data = {name: _read_rows(src[name], cache[name], name) for name in SHEETS}
    except Problem:
        raise
    except Exception as exc:
        raise Problem(f"无法解析输入工作簿。{type(exc).__name__}") from exc
    finally:
        for book in books:
            book.close()
    check(len(data["Case"]) == 1, "Case 必须只有一条工况记录")
    meta = data["Case"][0]
    check(meta.pop("schema") == SCHEMA, "工作簿版本不匹配")
    buses = data["Buses"]
    lines = data["Branches"]
    three = [_three(row) for row in data["ThreeWinding"]]
    case = dict(meta, buses=buses, branches=lines, three_winding=three)
    node_ids = {b["id"] for b in buses}
    check(not {e["id"] for e in lines}.intersection(t["id"] for t in three),
          "支路与三绕组设备编号冲突")
    for e in lines:
        check({e["from"], e["to"]} <= node_ids, f"{e['id']} 端点不是实际母线")
    for t in three:
        check(len(set(t["buses"])) == 3 and set(t["buses"]) <= node_ids,
              f"{t['id']} 需关联三条不同的实际母线")
    _, nodes, _, _, _ = ac.prepare(case)
    layout = {row["id"]: [row["x"], row["y"]] for row in data["Layout"]}
    if layout:
        check(node_ids <= layout.keys(), "Layout 未覆盖全部实际母线，或请清空所有布局数据")
        check(layout.keys() <= {b["id"] for b in nodes}, "Layout 存在未知母线或已合并的星点")
        check(len({tuple(v) for v in layout.values()}) == len(layout), "Layout 节点坐标重叠")
        case["layout"] = layout
    return case
