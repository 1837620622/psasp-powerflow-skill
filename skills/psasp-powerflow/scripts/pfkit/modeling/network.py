"""Read grid parameters from JSON, a CSV folder or an Excel workbook into one checked model."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from xml.etree.ElementTree import ParseError
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile, ZipFile

from ..common import Problem, _physical, check, inside, load, number, text_file
from .workbook import preflight

KINDS = ("buses", "lines", "mutuals", "transformers", "sources", "generators", "loads", "modes", "protections")
META = {"name", "base_mva", "frequency_hz", "description", "assumptions"}
SHEETS = {
    "buses": ("buses", "bus", "母线", "节点"),
    "lines": ("lines", "line", "线路", "交流线路"),
    "mutuals": ("mutuals", "mutual", "零序互感", "互感"),
    "transformers": ("transformers", "transformer", "变压器", "主变"),
    "sources": ("sources", "source", "系统电源", "外部电源", "电源"),
    "generators": ("generators", "generator", "发电机", "机组"),
    "loads": ("loads", "load", "负荷"),
    "modes": ("modes", "mode", "运行方式"),
    "protections": ("protections", "protection", "保护配置", "保护"),
}
ALIASES = {
    "id": ("编号", "名称id", "设备编号"), "name": ("名称", "设备名称"),
    "kv": ("基准电压", "电压等级", "基准电压kv", "电压kv"), "un_kv": ("额定电压", "额定电压kv"),
    "from": ("首端", "起点", "i侧", "首端母线"), "to": ("末端", "终点", "j侧", "末端母线"),
    "length_km": ("长度", "长度km", "线路长度"),
    "r1_ohm_km": ("r1", "正序电阻", "单位正序电阻"), "x1_ohm_km": ("x1", "正序电抗", "单位正序电抗"),
    "r0_ohm_km": ("r0", "零序电阻", "单位零序电阻"), "x0_ohm_km": ("x0", "零序电抗", "单位零序电抗"),
    "b1_us_km": ("b1", "正序电纳", "单位电纳"),
    "rated_a": ("额定电流", "允许电流", "额定电流a"), "max_load_a": ("最大负荷电流", "最大负荷电流a"),
    "ct": ("ct变比", "电流互感器变比", "ct"), "pt": ("pt变比", "电压互感器变比", "pt"),
    "hv": ("高压侧", "高压母线"), "lv": ("低压侧", "低压母线"),
    "sn_mva": ("额定容量", "容量", "额定容量mva"), "uk_pct": ("短路电压", "阻抗电压", "uk"),
    "pk_kw": ("短路损耗", "负载损耗", "pk"), "vector_group": ("接线组别", "联结组别"),
    "hv_neutral": ("高压中性点", "中性点接地", "高压侧中性点"), "lv_neutral": ("低压中性点", "低压侧中性点"),
    "ct_hv": ("高压侧ct", "高压ct"), "ct_lv": ("低压侧ct", "低压ct"),
    "bus": ("母线", "所在母线", "接入母线"), "sk_max_mva": ("最大短路容量", "最大方式短路容量"),
    "sk_min_mva": ("最小短路容量", "最小方式短路容量"), "x0_x1": ("零序正序比", "x0/x1"),
    "xd2": ("次暂态电抗", "xd''", "xd2"), "x2": ("负序电抗",), "x0": ("零序电抗标幺",),
    "grounded": ("中性点接地", "接地"), "p_mw": ("有功", "有功mw"), "q_mvar": ("无功", "无功mvar"),
    "in_service": ("投运", "状态"), "kind": ("类型", "方式类型"), "source_level": ("电源方式", "电源水平"),
    "out": ("停运", "停运设备", "检修设备"), "line": ("线路", "保护线路"), "at": ("安装母线", "安装位置"),
    "types": ("保护类型",), "transformer": ("变压器", "保护变压器"),
    "pair": ("互感线路", "耦合线路"), "x0m_ohm_km": ("零序互感电抗", "互感电抗"),
    "r0m_ohm_km": ("零序互感电阻", "互感电阻"), "x0m_ohm": ("零序互感电抗总值",),
    "grounded_out": ("检修两端接地", "两端接地线路"), "mv": ("中压侧", "中压母线"),
    "uk_hm_pct": ("高中短路电压", "uk12"), "uk_hl_pct": ("高低短路电压", "uk13"),
    "uk_ml_pct": ("中低短路电压", "uk23"), "mv_neutral": ("中压中性点", "中压侧中性点"),
    "ct_mv": ("中压侧ct", "中压ct"),
}
_KEY = {alias.casefold(): key for key, names in ALIASES.items() for alias in names}
_ID = re.compile(r"^[^\x00-\x1f]{1,64}$")
# Average rated voltage (base) to nominal voltage, for PT ratios and load impedance.
NOMINAL = {0.4: 0.38, 3.15: 3.0, 6.3: 6.0, 10.5: 10.0, 15.75: 15.0, 37.0: 35.0, 115.0: 110.0,
           230.0: 220.0, 345.0: 330.0, 525.0: 500.0}


def _key(header, kind):
    raw = str(header or "").strip().casefold()
    norm = re.sub(r"[\s（）()\[\]【】/]", "", raw).casefold()
    if norm == "中性点接地" and kind == "transformers":
        return "hv_neutral"
    return _KEY.get(norm, _KEY.get(raw, raw if re.fullmatch(r"[a-z_0-9]+", raw) else None))


def _cell(value):
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text if text else None
    return value


def _records(rows, kind, title):
    populated = (row for row in rows if any(_cell(c) is not None for c in row))
    header = next(populated, None)
    if header is None:
        return []
    keys = [_key(h, kind) for h in header]
    check(any(keys), f"{title} 表头没有可识别的字段名")
    seen = set()
    for key in keys:
        if key:
            check(key not in seen, f"{title} 表头重复字段 {key}")
            seen.add(key)
    out = []
    for row in populated:
        item = {k: _cell(v) for k, v in zip(keys, row, strict=False) if k and _cell(v) is not None}
        if item:
            out.append(item)
    return out


def _kind(name):
    norm = Path(name).stem.strip().casefold()
    for kind, names in SHEETS.items():
        if norm in names:
            return kind
    return None


def _read_sheets(book):
    cells = 0

    def rows(sheet):
        nonlocal cells
        # The stored range can omit real cells, including formulas.
        notes = set()
        header_seen = False
        sheet.reset_dimensions()
        for n, row in enumerate(sheet.iter_rows(), 1):
            cells += len(row)
            check(n <= 1_048_576 and len(row) <= 200 and cells <= 3_000_000,
                  f"工作表 {sheet.title} 或工作簿范围过大")
            if n > 60_000:
                check(all(c.value is None and c.data_type != "f" for c in row), f"工作表 {sheet.title} 范围过大")
                continue
            if not header_seen and kind and any(_cell(c.value) is not None for c in row):
                notes = {i for i, c in enumerate(row) if str(c.value).strip().casefold() in ("备注", "remark", "notes")}
                header_seen = True
            for i, cell in enumerate(row):
                if getattr(cell, "has_style", False):
                    # Read-only cells defer style lookup until the number format is used.
                    try:
                        _ = cell.number_format
                    except IndexError as exc:
                        raise Problem(f"工作表 {sheet.title} 的 {cell.coordinate} 样式索引无效") from exc
                if cell.data_type == "f" or (i not in notes and isinstance(cell.value, str)
                                             and cell.value.lstrip().startswith("=")):
                    raise Problem(f"工作表 {sheet.title} 的 {cell.coordinate} 含公式，请先粘贴为值")
                if cell.data_type == "e":
                    raise Problem(f"工作表 {sheet.title} 的 {cell.coordinate} 含错误值")
            yield [cell.value for cell in row]

    data = {}
    for sheet in book.worksheets:
        check((sheet.max_row or 1) <= 1_048_576 and (sheet.max_column or 1) <= 200,
              f"工作表 {sheet.title} 范围过大")
        kind = _kind(sheet.title)
        if kind:
            check(kind not in data, f"重复的参数表 {kind}")
            data[kind] = _records(rows(sheet), kind, sheet.title)
        elif sheet.title.strip() in ("系统参数", "network", "参数"):
            for row in rows(sheet):
                if not row or _cell(row[0]) is None:
                    continue
                key = str(row[0]).strip()
                check(key in META, f"{sheet.title} 不支持参数 {key}，设备数据请写入相应工作表")
                check(key not in data, f"{sheet.title} 重复参数 {key}")
                check(len(row) > 1 and _cell(row[1]) is not None, f"{sheet.title} 缺少参数值 {key}")
                value = _cell(row[1])
                data[key] = [str(value)] if key == "assumptions" else value
    check(data.get("buses"), "工作簿中没有母线工作表")
    return data


def _read_workbook(path):
    from openpyxl import load_workbook

    check(path.stat().st_size < 32_000_000, "模型工作簿须小于 32 MB")
    try:
        with path.open("rb") as stream:
            with ZipFile(stream) as archive:
                preflight(archive)
            stream.seek(0)
            book = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
            try:
                return _read_sheets(book)
            finally:
                book.close()
    except Problem:
        raise
    except (BadZipFile, KeyError, IndexError, TypeError, ValueError, OverflowError, ParseError,
            ExpatError, OSError, RuntimeError) as exc:
        raise Problem("工作簿结构损坏，无法读取模型") from exc


def _local_input(path):
    info = _physical(path)
    check(info is not None, "模型文件或目录不存在")
    # Windows OFFLINE, RECALL_ON_OPEN and RECALL_ON_DATA_ACCESS may require
    # fetching the body from remote storage. Ordinary local files stay usable.
    check(not getattr(info, "st_file_attributes", 0) & (0x1000 | 0x40000 | 0x400000),
          f"{path.name} 为脱机或云端占位路径，请先在本地工作区保存实体副本")


def read_source(path: Path) -> dict:
    """Return raw model dict from .json, .xlsx or a folder of CSV files."""
    path = Path(path)
    _local_input(path)
    if path.is_dir():
        data = {}
        for item in sorted(path.iterdir()):
            kind = _kind(item.name) if item.suffix.lower() == ".csv" else None
            if kind:
                check(kind not in data, f"重复的参数表 {kind}")
                source = inside(path, item.name)
                _local_input(source)
                check(source.is_file(), f"{item.name} 必须是 CSV 文件")
                data[kind] = _records(csv.reader(io.StringIO(text_file(source))), kind, item.name)
        meta = inside(path, "network.json", existing=False)
        if meta.exists():
            _local_input(meta)
            check(meta.is_file(), "network.json 必须是文件")
            extra = load(meta)
            check(isinstance(extra, dict), "network.json 必须是对象")
            duplicate = set(data) & set(extra)
            check(not duplicate, f"network.json 与 CSV 重复定义了参数表 {sorted(duplicate)}")
            data.update(extra)
        check(data.get("buses"), "目录中没有母线表 buses.csv 或 母线.csv")
        return data
    suffix = path.suffix.lower()
    if suffix == ".json":
        data = load(path)
        check(isinstance(data, dict), "模型 JSON 必须是对象")
        return data
    if suffix in (".xlsx", ".xlsm"):
        return _read_workbook(path)
    check(False, "模型只接受 .json、.xlsx 或包含 CSV 的目录")
    return {}


def _numeric(value, where, key):
    try:
        return number(value)
    except (ValueError, OverflowError, TypeError) as exc:
        raise Problem(f"{where} 参数 {key} 必须是有限数值，不能是布尔值") from exc


def _f(item, key, default=None, *, positive=False, required=True, where=""):
    value = item.get(key, default)
    if value is None:
        check(not required, f"{where} 缺少参数 {key}")
        return None
    v = _numeric(value, where, key)
    check(not positive or v > 0, f"{where} 参数 {key} 必须为正数")
    return v


def _flag(value, default=True):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().casefold()
    check(text in ("1", "0", "true", "false", "yes", "no", "是", "否", "投运", "停运", "y", "n"),
          f"无法识别的开关量 {value!r}")
    return text in ("1", "true", "yes", "是", "投运", "y")


def _neutral(value, default, where):
    if value is None:
        return default
    # Numeric 0/1 are ohms. Their text forms and booleans are grounding flags.
    if isinstance(value, (str, bool)):
        text = str(value).strip().casefold()
        if text in ("solid", "直接接地", "接地", "1", "true", "yes", "是"):
            return "solid"
        if text in ("open", "不接地", "0", "false", "no", "否", "经间隙接地", "间隙"):
            return "open"
    try:
        resistance = number(value)
    except ValueError as exc:
        raise Problem(f"{where} 无法识别的中性点接地方式 {value!r}，电阻须为有限数值") from exc
    check(resistance >= 0, f"{where} 中性点电阻不能为负")
    return {"ohm": resistance}


def _list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    return [s.strip() for s in re.split(r"[,，;；、\s]+", str(value)) if s.strip()]


def _ratio(value, where, *, voltage=False, field=None):
    """CT/PT ratio as primary/secondary, e.g. 600/5 -> 120."""
    if value is None:
        return None
    key = field or ("pt" if voltage else "ct")

    def numeric(raw):
        return _numeric(raw, where, key)

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        text, p, ratio = str(value), None, numeric(value)
    else:
        text = str(value).replace("：", ":").replace("／", "/").strip()
        decimal = r"(?:\d+(?:\.\d*)?|\.\d+)"
        part = rf"({decimal})\s*(k?[va])?"
        m = re.fullmatch(rf"{part}\s*[/:]\s*{part}", text, re.I)
        check(m is not None, f"{where} {key} 互感器变比格式应为 600/5 或 110/0.1")
        p, s = numeric(m[1]), numeric(m[3])
        # A single unit annotation expresses a common unit for the pair.
        u = (m[2] or m[4] or "").lower()
        v = (m[4] or m[2] or "").lower()
        dim = "v" if voltage else "a"
        check(not u or (u.endswith(dim) and v.endswith(dim)), f"{where} {key} 互感器变比的电压、电流单位不一致")
        p = numeric(p * (1000 if u.startswith("k") else 1))
        s = numeric(s * (1000 if v.startswith("k") else 1))
        check(s > 0, f"{where} {key} 互感器变比必须为正")
        ratio = numeric(p / s)
    check(ratio > 0, f"{where} {key} 互感器变比必须为正")
    return dict(text=text, ratio=ratio, primary=p)


def normalize(raw: dict) -> dict:
    """Validate units, references and defaults. Return a JSON-serializable model."""
    check(isinstance(raw, dict), "模型必须是对象")
    for kind in KINDS:
        rows = raw.get(kind, [])
        check(isinstance(rows, list), f"{kind} 必须是对象列表")
        for n, item in enumerate(rows, 1):
            check(isinstance(item, dict), f"{kind} 第 {n} 行必须是对象")
    check(isinstance(raw.get("assumptions", []), list), "assumptions 必须是列表")
    unknown = set(raw) - set(KINDS) - META
    check(not unknown, f"模型含未知字段 {sorted(unknown)}")
    base = _f(raw, "base_mva", 100, where="系统")
    check(0 < base <= 10000, "base_mva 应在 0 至 10000 MVA 之间")
    freq = _f(raw, "frequency_hz", 50, where="系统")
    check(freq in (50.0, 60.0), "frequency_hz 只能为 50 或 60")
    model = dict(name=str(raw.get("name") or "未命名电网"), base_mva=base, frequency_hz=freq,
                 assumptions=[], buses=[], lines=[], mutuals=[], transformers=[], sources=[], generators=[],
                 loads=[], modes=[], protections=[], transformers3=[])
    ids = set()

    def ident(item, kind, n):
        value = item.get("id", item.get("name"))
        check(value is not None and _ID.fullmatch(str(value).strip()), f"{kind} 第 {n} 行缺少编号")
        value = str(value).strip()
        check(value not in ids, f"设备编号重复 {value}")
        ids.add(value)
        return value

    buses = {}
    for n, b in enumerate(raw.get("buses") or [], 1):
        bid = ident(b, "母线", n)
        kv = _f(b, "kv", positive=True, where=f"母线 {bid}")
        buses[bid] = dict(id=bid, name=str(b.get("name") or bid), kv=kv,
                          un_kv=_f(b, "un_kv", NOMINAL.get(round(kv, 2), kv), positive=True, where=f"母线 {bid}"),
                          pt=_ratio(b.get("pt"), f"母线 {bid}", voltage=True))
        model["buses"].append(buses[bid])
    check(buses, "至少需要一条母线")

    def bus(item, key, where):
        value = item.get(key)
        check(value is not None and str(value).strip() in buses, f"{where} 引用了未知母线 {value}")
        return str(value).strip()

    for n, x in enumerate(raw.get("lines") or [], 1):
        lid = ident(x, "线路", n)
        w = f"线路 {lid}"
        i, j = bus(x, "from", w), bus(x, "to", w)
        check(i != j, f"{w} 首末端相同")
        length = _f(x, "length_km", positive=True, where=w)
        line = dict(id=lid, name=str(x.get("name") or lid), **{"from": i, "to": j}, length_km=length,
                    in_service=_flag(x.get("in_service")))
        for seq in ("1", "0"):
            for part in ("r", "x"):
                per = x.get(f"{part}{seq}_ohm_km")
                tot = x.get(f"{part}{seq}_ohm")
                if per is not None:
                    line[f"{part}{seq}_ohm"] = _numeric(per, w, f"{part}{seq}_ohm_km") * length
                elif tot is not None:
                    line[f"{part}{seq}_ohm"] = _numeric(tot, w, f"{part}{seq}_ohm")
                elif seq == "1":
                    check(part == "r", f"{w} 缺少正序电抗 x1_ohm_km")
                    line["r1_ohm"] = 0.0
                    model["assumptions"].append(f"{w} 未给正序电阻，按 0 计")
        if line.get("x0_ohm") is None:
            k = _f(x, "x0_x1", 3.0, positive=True, where=w)
            line["x0_ohm"] = k * line["x1_ohm"]
            line["r0_ohm"] = line.get("r0_ohm") if line.get("r0_ohm") is not None else k * line["r1_ohm"]
            model["assumptions"].append(f"{w} 无零序参数，按 X0/X1={k:g} 估算")
        line.setdefault("r0_ohm", 0.0)
        check(line["r1_ohm"] >= 0 and line["r0_ohm"] >= 0, f"{w} 电阻不能为负")
        check(line["x1_ohm"] > 0 and line["x0_ohm"] > 0, f"{w} 电抗必须为正")
        line["b1_us"] = _f(x, "b1_us_km", 0.0, where=w) * length if x.get("b1_us") is None else _f(x, "b1_us", where=w)
        check(line["b1_us"] >= 0, f"{w} 电纳 b1_us 不能为负")
        line["rated_a"] = _f(x, "rated_a", required=False, positive=True, where=w)
        line["max_load_a"] = _f(x, "max_load_a", required=False, positive=True, where=w)
        line["ct"] = _ratio(x.get("ct"), w)
        model["lines"].append(line)

    by_line = {x["id"]: x for x in model["lines"]}
    coupled = set()
    for n, mu in enumerate(raw.get("mutuals") or [], 1):
        mid = ident(mu, "零序互感", n)
        w = f"零序互感 {mid}"
        pair = _list(mu.get("pair") or mu.get("lines"))
        check(len(pair) == 2 and pair[0] != pair[1], f"{w} 须给出两条不同的线路 pair")
        for lid in pair:
            check(lid in by_line, f"{w} 引用了未知线路 {lid}")
            check(lid not in coupled, f"{w}：线路 {lid} 已在其他互感组中，暂只支持两两成对的平行线")
        coupled.update(pair)
        a, b = by_line[pair[0]], by_line[pair[1]]
        la, lb = a["length_km"], b["length_km"]
        check(abs(la - lb) / max(la, lb) <= 0.1,
              f"{w} 两线长度相差超过 10%，暂只支持全线平行的互感，部分平行请拆分线路")
        length = min(la, lb)
        if mu.get("x0m_ohm") is not None:
            xm, rm = _f(mu, "x0m_ohm", positive=True, where=w), _f(mu, "r0m_ohm", 0.0, where=w)
        else:
            xm = _f(mu, "x0m_ohm_km", positive=True, where=w) * length
            rm = _f(mu, "r0m_ohm_km", 0.0, where=w) * length
        check(rm >= 0, f"{w} 互感电阻 r0m_ohm 不能为负")
        za, zb = abs(complex(a["r0_ohm"], a["x0_ohm"])), abs(complex(b["r0_ohm"], b["x0_ohm"]))
        check(0 < abs(complex(rm, xm)) < min(za, zb), f"{w} 互感阻抗须小于两线各自零序阻抗")
        if mu.get("same_direction") is not None:
            same = _flag(mu.get("same_direction"))
        else:
            same = not (a["from"] == b["to"] and a["to"] == b["from"])
        model["mutuals"].append(dict(id=mid, pair=pair, r0m_ohm=rm, x0m_ohm=xm, same_direction=same))

    for n, t in enumerate(raw.get("transformers") or [], 1):
        tid = ident(t, "变压器", n)
        w = f"变压器 {tid}"
        if t.get("mv") is not None:
            _three_winding(model, t, tid, w, bus, buses)
            for part in model["transformers"][-3:]:
                check(part["id"] not in ids, f"{w} 绕组编号 {part['id']} 与已有设备重复")
                ids.add(part["id"])
            continue
        hv, lv = bus(t, "hv", w), bus(t, "lv", w)
        check(hv != lv, f"{w} 高低压侧相同")
        group = str(t.get("vector_group") or "YNd11").strip()
        m = re.fullmatch(r"(YN|Y|D|Z|ZN)\s*(yn|y|d|z|zn)\s*(\d{1,2})", group, re.I)
        check(m is not None, f"{w} 接线组别无法识别 {group}")
        hv_w, lv_w = m.group(1).upper(), m.group(2).lower()
        clock = int(m.group(3))
        check(0 <= clock <= 12, f"{w} 接线组别钟点数须在 0 至 12 之间：{group}")
        clock = 0 if clock == 12 else clock
        tr = dict(id=tid, name=str(t.get("name") or tid), hv=hv, lv=lv,
                  sn_mva=_f(t, "sn_mva", positive=True, where=w),
                  uk_pct=_f(t, "uk_pct", positive=True, where=w), pk_kw=_f(t, "pk_kw", 0.0, where=w),
                  vector_group=group, hv_winding=hv_w, lv_winding=lv_w, clock=clock,
                  hv_neutral=_neutral(t.get("hv_neutral"), "solid" if hv_w.endswith("N") else "open", f"{w} hv_neutral"),
                  lv_neutral=_neutral(t.get("lv_neutral"), "solid" if lv_w.endswith("n") else "open", f"{w} lv_neutral"),
                  x0_x1=_f(t, "x0_x1", 1.0, positive=True, where=w),
                  ct_hv=_ratio(t.get("ct_hv"), w, field="ct_hv"),
                  ct_lv=_ratio(t.get("ct_lv"), w, field="ct_lv"),
                  in_service=_flag(t.get("in_service")))
        check(tr["uk_pct"] < 50, f"{w} 短路电压百分数应小于 50")
        check(tr["pk_kw"] >= 0, f"{w} 短路损耗 pk_kw 不能为负")
        if hv_w in ("D", "Y", "Z"):
            check(tr["hv_neutral"] == "open",
                  f"{w} {hv_w} 绕组没有可接地中性点，请改用 YN/ZN 或去掉 hv_neutral")
        if lv_w in ("d", "y", "z"):
            check(tr["lv_neutral"] == "open",
                  f"{w} {lv_w} 绕组没有可接地中性点，请改用 yn/zn 或去掉 lv_neutral")
        model["transformers"].append(tr)

    for n, s in enumerate(raw.get("sources") or [], 1):
        sid = ident(s, "电源", n)
        w = f"电源 {sid}"
        smax = _f(s, "sk_max_mva", positive=True, where=w)
        smin = _f(s, "sk_min_mva", smax, positive=True, where=w)
        check(smin <= smax, f"{w} 最小短路容量不能大于最大短路容量")
        if s.get("x0_x1") is None and s.get("x0_max_pu") is None:
            model["assumptions"].append(f"{w} 无零序等值，按 X0/X1=1.0 估算")
        rx = _f(s, "r_x", 0.0, where=w)
        check(rx >= 0, f"{w} 参数 r_x 不能为负")
        x0_max = _f(s, "x0_max_pu", required=False, positive=True, where=w)
        x0_min = _f(s, "x0_min_pu", required=False, positive=True, where=w)
        if x0_max is not None and x0_min is None and smin > 0:
            x0_min = x0_max * (smax / smin)
        elif x0_min is not None and x0_max is None and smax > 0:
            x0_max = x0_min * (smin / smax)
        model["sources"].append(dict(
            id=sid, name=str(s.get("name") or sid), bus=bus(s, "bus", w), sk_max_mva=smax, sk_min_mva=smin,
            x0_x1=_f(s, "x0_x1", 1.0, positive=True, where=w),
            x0_max_pu=x0_max,
            x0_min_pu=x0_min,
            r_x=rx, grounded=_flag(s.get("grounded")),
            in_service=_flag(s.get("in_service"))))

    for n, g in enumerate(raw.get("generators") or [], 1):
        gid = ident(g, "发电机", n)
        w = f"发电机 {gid}"
        sn = _f(g, "sn_mva", required=False, where=w)
        if sn is None and g.get("pn_mw") is not None:
            sn = _f(g, "pn_mw", where=w) / _f(g, "cos_phi", 0.85, positive=True, where=w)
        check(sn is not None and sn > 0, f"{w} 缺少额定容量 sn_mva")
        xd2 = _f(g, "xd2", positive=True, where=w)
        x0 = _f(g, "x0", required=False, positive=True, where=w)
        grounded = _flag(g.get("grounded"), False)
        check(grounded == (x0 is not None),
              f"{w} 的 grounded 与 x0 须同时给出或同时省略（接地须给 x0，给出 x0 须设 grounded=true）")
        model["generators"].append(dict(
            id=gid, name=str(g.get("name") or gid), bus=bus(g, "bus", w), sn_mva=sn, xd2=xd2,
            x2=_f(g, "x2", xd2, positive=True, where=w), x0=x0,
            grounded=grounded, p_mw=_f(g, "p_mw", 0.0, where=w),
            in_service=_flag(g.get("in_service"))))

    for n, ld in enumerate(raw.get("loads") or [], 1):
        did = ident(ld, "负荷", n)
        w = f"负荷 {did}"
        model["loads"].append(dict(id=did, name=str(ld.get("name") or did), bus=bus(ld, "bus", w),
                                   p_mw=_f(ld, "p_mw", 0.0, where=w), q_mvar=_f(ld, "q_mvar", 0.0, where=w),
                                   in_service=_flag(ld.get("in_service"))))
    check(model["sources"] or model["generators"], "至少需要一个系统电源或发电机")

    elements = {x["id"] for k in ("lines", "transformers", "sources", "generators", "loads", "transformers3")
                for x in model[k]}
    parents = {x["id"]: x for x in model["transformers3"]}
    for n, m in enumerate(raw.get("modes") or [], 1):
        name = str(m.get("name") or m.get("id") or f"方式{n}")
        kind = str(m.get("kind") or "normal").strip()
        kind = {"最大": "max", "最小": "min", "正常": "normal", "检修": "maintenance"}.get(kind, kind)
        check(kind in ("max", "min", "normal", "maintenance"), f"运行方式 {name} 类型应为 max/min/normal/maintenance")
        level = str(m.get("source_level") or ("min" if kind == "min" else "max")).strip()
        level = {"最大": "max", "最小": "min"}.get(level, level)
        check(level in ("max", "min"), f"运行方式 {name} 的电源水平应为 max 或 min")
        out = _list(m.get("out"))
        check(set(out) <= elements, f"运行方式 {name} 停运了未知设备 {sorted(set(out) - elements)}")
        check(isinstance(m.get("neutral", {}), dict), f"modes 运行方式 {name} 的 neutral 必须是对象")
        neutral = {}
        tr_by_id = {t["id"]: t for t in model["transformers"] if not t.get("parent") or t["id"].endswith("-H")}
        for key, value in (m.get("neutral") or {}).items():
            key = parents[key]["windings"]["H"] if key in parents else key
            check(key in tr_by_id, f"运行方式 {name} 中性点设置引用了未知变压器 {key}")
            n_val = _neutral(value, "open", f"运行方式 {name} neutral {key}")
            if n_val != "open":
                hw = tr_by_id[key]["hv_winding"]
                check(hw in ("YN", "ZN"),
                      f"运行方式 {name} 中性点设置无效：变压器 {key} 高压侧 {hw} 绕组没有可接地中性点")
            neutral[key] = n_val
        grounded = _list(m.get("grounded_out"))
        check(set(grounded) <= set(out), f"运行方式 {name} 的 grounded_out 须是本方式停运的线路")
        check(set(grounded) <= coupled, f"运行方式 {name} 的 grounded_out 只对有零序互感的线路有意义")
        check(name not in {x["name"] for x in model["modes"]}, f"运行方式重名 {name}")
        model["modes"].append(dict(name=name, kind=kind, source_level=level, out=out, neutral=neutral,
                                   grounded_out=grounded))
    if not model["modes"]:
        model["modes"] = [dict(name="最大运行方式", kind="max", source_level="max", out=[], neutral={},
                               grounded_out=[]),
                          dict(name="最小运行方式", kind="min", source_level="min", out=[], neutral={},
                               grounded_out=[])]
        model["assumptions"].append("未给出运行方式，按全部投运的最大、最小两种方式计算")

    lines = {x["id"]: x for x in model["lines"]}
    trs = {x["id"]: x for x in model["transformers"] if not x.get("parent")}
    trs.update(parents)
    for n, p in enumerate(raw.get("protections") or [], 1):
        pid = ident(p, "保护", n)
        w = f"保护 {pid}"
        default_types = (["overcurrent", "zero_sequence"] if p.get("line")
                         else ["transformer"] if p.get("transformer")
                         else ["bus_differential"] if p.get("bus") else [])
        types = _list(p.get("types")) or default_types
        allowed = {"overcurrent", "zero_sequence", "distance", "transformer", "recloser",
                   "bus_differential", "pilot_differential", "directional"}
        check(set(types) <= allowed, f"{w} 保护类型只能为 {sorted(allowed)}")
        delay = _f(p, "t_downstream", required=False, where=w)
        check(delay is None or delay >= 0, f"{w} 参数 t_downstream 不能为负")
        item = dict(id=pid, name=str(p.get("name") or pid), types=types)
        if p.get("line") is not None:
            lid = str(p["line"]).strip()
            check(lid in lines, f"{w} 引用了未知线路 {lid}")
            at = str(p.get("at") or lines[lid]["from"]).strip()
            check(at in (lines[lid]["from"], lines[lid]["to"]), f"{w} 安装母线须为线路端点")
            item.update(line=lid, at=at, far=lines[lid]["to"] if at == lines[lid]["from"] else lines[lid]["from"],
                        ct=_ratio(p.get("ct"), w) or lines[lid]["ct"],
                        pt=_ratio(p.get("pt"), w, voltage=True) or buses[at]["pt"],
                        max_load_a=_f(p, "max_load_a", lines[lid]["max_load_a"] or lines[lid]["rated_a"],
                                      required=False, positive=True, where=w),
                        downstream=_list(p.get("downstream")) or None,
                        t_downstream=delay)
        elif p.get("transformer") is not None:
            tid = str(p["transformer"]).strip()
            check(tid in trs, f"{w} 引用了未知变压器 {tid}")
            item.update(transformer=tid, downstream=_list(p.get("downstream")) or None,
                        t_downstream=delay)
        elif p.get("bus") is not None:
            item.update(bus=bus(p, "bus", w), ct=_ratio(p.get("ct"), w),
                        max_load_a=_f(p, "max_load_a", required=False, positive=True, where=w))
        else:
            check(False, f"{w} 需要指定 line、transformer 或 bus")
        model["protections"].append(item)
    model["assumptions"].extend(str(a) for a in raw.get("assumptions") or [])
    return model


def _winding(value, where):
    m = re.fullmatch(r"(YN|Y|D|Z|ZN)\s*(yn|y|d|z|zn)\s*(\d{1,2})\s*(yn|y|d|z|zn)\s*(\d{1,2})", value, re.I)
    check(m is not None, f"{where} 三绕组接线组别应形如 YNyn0d11，实际 {value}")
    mc, lc = int(m.group(3)), int(m.group(5))
    check(0 <= mc <= 12 and 0 <= lc <= 12, f"{where} 三绕组接线组别钟点数须在 0 至 12 之间：{value}")
    mc = 0 if mc == 12 else mc
    lc = 0 if lc == 12 else lc
    return m.group(1).upper(), m.group(2).lower(), mc, m.group(4).lower(), lc


def _three_winding(model, t, tid, w, bus, buses):
    """Expand a three-winding transformer into a star point and three winding branches.

    Short-circuit voltages are pair values on the rated capacity sn_mva. Winding resistance is
    neglected, as DL/T 584-2017 7.1.2 a) allows for transformers.
    """
    hv, mv, lv = bus(t, "hv", w), bus(t, "mv", w), bus(t, "lv", w)
    check(len({hv, mv, lv}) == 3, f"{w} 三侧母线不能相同")
    check(buses[hv]["kv"] > buses[mv]["kv"] > buses[lv]["kv"] or buses[hv]["kv"] > buses[lv]["kv"] > buses[mv]["kv"],
          f"{w} 高压侧电压须高于中、低压侧")
    group = str(t.get("vector_group") or "YNyn0d11").strip()
    hw, mw, mclock, lw, lclock = _winding(group, w)
    sn = _f(t, "sn_mva", positive=True, where=w)
    hm, hl, ml = (_f(t, k, positive=True, where=w) for k in ("uk_hm_pct", "uk_hl_pct", "uk_ml_pct"))
    for v in (hm, hl, ml):
        check(v < 50, f"{w} 短路电压百分数应小于 50")
    star_uk = dict(H=(hm + hl - ml) / 2, M=(hm + ml - hl) / 2, L=(hl + ml - hm) / 2)
    for side, value in star_uk.items():
        if abs(value) < 0.01:
            model["assumptions"].append(f"{w} {side} 侧星形等值短路电压 {value:.3f}% 接近 0，按 0.01% 计")
            star_uk[side] = 0.01 if value >= 0 else -0.01
    star = f"{tid}.N"
    check(star not in buses, f"{w} 星形点编号 {star} 与已有母线冲突")
    node = dict(id=star, name=f"{t.get('name') or tid} 星形点", kv=buses[hv]["kv"], un_kv=buses[hv]["un_kv"],
                pt=None, internal=True)
    buses[star] = node
    model["buses"].append(node)
    hv_n = _neutral(t.get("hv_neutral"), "solid" if hw.endswith("N") else "open", f"{w} hv_neutral")
    mv_n = _neutral(t.get("mv_neutral"), "solid" if mw.endswith("n") else "open", f"{w} mv_neutral")
    lv_n = _neutral(t.get("lv_neutral"), "solid" if lw.endswith("n") else "open", f"{w} lv_neutral")
    check(hw not in ("D", "Y", "Z") or hv_n == "open",
          f"{w} {hw} 绕组没有可接地中性点，请改用 YN/ZN 或去掉 hv_neutral")
    check(mw not in ("d", "y", "z") or mv_n == "open",
          f"{w} 中压 {mw} 绕组没有可接地中性点，请改用 yn/zn 或去掉 mv_neutral")
    check(lw not in ("d", "y", "z") or lv_n == "open",
          f"{w} 低压 {lw} 绕组没有可接地中性点，请改用 yn/zn 或去掉 lv_neutral")
    x0 = _f(t, "x0_x1", 1.0, positive=True, where=w)
    on = _flag(t.get("in_service"))
    common = dict(sn_mva=sn, pk_kw=0.0, x0_x1=x0, in_service=on, parent=tid, ct_hv=None, ct_lv=None)
    parts = [
        dict(id=f"{tid}-H", hv=hv, lv=star, uk_pct=star_uk["H"], vector_group=f"{hw}yn0", hv_winding=hw,
             lv_winding="yn", clock=0, hv_neutral=hv_n, lv_neutral="solid", winding="H"),
        dict(id=f"{tid}-M", hv=star, lv=mv, uk_pct=star_uk["M"], vector_group=f"YN{mw}{mclock}", hv_winding="YN",
             lv_winding=mw, clock=mclock, hv_neutral="solid", lv_neutral=mv_n, winding="M"),
        dict(id=f"{tid}-L", hv=star, lv=lv, uk_pct=star_uk["L"], vector_group=f"YN{lw}{lclock}", hv_winding="YN",
             lv_winding=lw, clock=lclock, hv_neutral="solid", lv_neutral=lv_n, winding="L"),
    ]
    for part in parts:
        part.update(common, name=f"{t.get('name') or tid} {part['winding']} 绕组")
        model["transformers"].append(part)
    model["transformers3"].append(dict(
        id=tid, name=str(t.get("name") or tid), hv=hv, mv=mv, lv=lv, star=star, sn_mva=sn,
        uk_hm_pct=hm, uk_hl_pct=hl, uk_ml_pct=ml, star_uk_pct=star_uk, vector_group=group,
        hv_winding=hw, mv_winding=mw, lv_winding=lw, hv_neutral=hv_n, mv_neutral=mv_n, lv_neutral=lv_n,
        ct_hv=_ratio(t.get("ct_hv"), w, field="ct_hv"),
        ct_mv=_ratio(t.get("ct_mv"), w, field="ct_mv"),
        ct_lv=_ratio(t.get("ct_lv"), w, field="ct_lv"),
        x0_x1=x0, in_service=on, windings={p["winding"]: p["id"] for p in parts}))
    model["assumptions"].append(f"{w} 按星形等值展开为 {star} 与三个绕组支路，短路电压按额定容量归算，忽略绕组电阻")


def load_model(path: Path) -> dict:
    return normalize(read_source(path))
