"""Plain result workbooks: model parameters, power flow and short-circuit tables."""
from __future__ import annotations

import math
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

THIN = Side(style="thin", color="CBD5E1")
BOTTOM_RULE = Side(style="medium", color="1B365D")
HEAD_RULE = Side(style="thin", color="1B365D")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="1B365D")
ZEBRA_FILL = PatternFill("solid", fgColor="F5F8FB")
HEAD = Font(name="黑体", bold=True, color="FFFFFF", size=11)
BODY = Font(name="宋体", color="111827", size=10.5)
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def clean_text(text) -> str:
    """Remove characters XML 1.0 and openpyxl reject (control chars other than tab/LF/CR)."""
    return _XML_ILLEGAL_RE.sub("", str(text))


def _value(v):
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (list, tuple)):
        return clean_text("、".join(map(str, v)))
    if isinstance(v, dict):
        return clean_text(v.get("text") or ", ".join(f"{k}={x}" for k, x in v.items()))
    if isinstance(v, float):
        if math.isnan(v):
            return "—"
        if math.isinf(v):
            return "∞" if v > 0 else "-∞"
        r = round(v, 6)
        return 0.0 if r == 0.0 else r
    return clean_text(v) if isinstance(v, str) else v


def safe_sheet_name(book, title: str) -> str:
    """清洗工作表名非法字符、截断至 31 字符并避免重名。"""
    cleaned = re.sub(r"[:\\/?*\[\]]", "_", clean_text(title or "Sheet")).strip().strip("'") or "Sheet"
    base = cleaned[:31].strip("'") or "Sheet"
    existing = {ws.title.casefold() for ws in book.worksheets}
    if base.casefold() not in existing:
        return base
    n = 2
    while True:
        suffix = f"_{n}"
        cand = (base[:31 - len(suffix)].strip("'") or "Sheet") + suffix
        if cand.casefold() not in existing:
            return cand
        n += 1


def sheet(book, title, header, rows, *, widths=None):
    ws = book.create_sheet(safe_sheet_name(book, title))
    ws.append([clean_text(h) for h, _ in header])
    for row in rows:
        ws.append([
            _value(row.get(k)) if isinstance(row, dict) else _value(row[i] if i < len(row) else None)
            for i, (_, k) in enumerate(header)
        ])
    finish(ws, widths)
    return ws


def _display_width(text):
    return sum(2.0 if ord(ch) > 127 else 1.1 for ch in str(text))


def _col_num_format(header_text: str) -> str:
    txt = str(header_text or "").lower()
    if "相对偏差" in txt:
        return "0.000000"
    if any(k in txt for k in ("%", "率", "相角", "δu(%)")):
        return "0.00"
    if any(k in txt for k in ("误差", "pu", "p.u.", "损耗", "δu(pu)")):
        return "0.0000"
    return "0.000"


def finish(ws, widths=None, *, formula_columns=()):
    last_row = ws.max_row
    headers = {c.column_letter: str(c.value or "") for c in next(ws.iter_rows(min_row=1, max_row=1), ())}
    for r, row in enumerate(ws.iter_rows(), 1):
        ws.row_dimensions[r].height = 28 if r == 1 else 21
        for c in row:
            # openpyxl auto-detects formulas and Excel errors even in labels and identifiers.
            if c.data_type == "e" or (c.data_type == "f" and (r == 1 or c.column_letter not in formula_columns)):
                c.data_type = "s"
                c.quotePrefix = True
            elif (isinstance(c.value, str) and (r == 1 or c.column_letter not in formula_columns)
                  and c.value.lstrip().startswith(("=", "+", "-", "@"))):
                c.data_type = "s"
                c.quotePrefix = True
            if r == 1:
                c.fill = HEAD_FILL
                c.font = HEAD
                c.border = Border(top=BOTTOM_RULE, bottom=HEAD_RULE, left=THIN, right=THIN)
            else:
                if r % 2 == 1:
                    c.fill = ZEBRA_FILL
                c.font = BODY
                c.border = Border(
                    top=THIN,
                    bottom=BOTTOM_RULE if r == last_row else THIN,
                    left=THIN,
                    right=THIN,
                )
                is_formula = c.data_type == "f" and c.column_letter in formula_columns
                is_float = isinstance(c.value, float) and not isinstance(c.value, bool)
                if is_formula or is_float:
                    c.number_format = _col_num_format(headers.get(c.column_letter, ""))
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, col in enumerate(ws.columns, 1):
        width = (widths or {}).get(i)
        if width is None:
            width = min(max(_display_width(c.value or "") for c in col) + 4, 52)
        ws.column_dimensions[get_column_letter(i)].width = max(width, 10)
    ws.freeze_panes = "A2"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:1"


def new_book():
    book = Workbook()
    book.remove(book.active)
    return book


def model_book(model, path):
    book = new_book()
    sheet(book, "系统参数", [("项目", "k"), ("数值", "v")],
          [dict(k="名称", v=model["name"]), dict(k="基准容量 MVA", v=model["base_mva"]),
           dict(k="频率 Hz", v=model["frequency_hz"])] + [dict(k="假设", v=a) for a in model["assumptions"]])
    sheet(book, "母线", [("编号", "id"), ("名称", "name"), ("基准电压 kV", "kv"), ("额定电压 kV", "un_kv"),
                       ("PT 变比", "pt")], model["buses"])
    sheet(book, "线路", [("编号", "id"), ("首端", "from"), ("末端", "to"), ("长度 km", "length_km"), ("R1 Ω", "r1_ohm"),
                       ("X1 Ω", "x1_ohm"), ("R0 Ω", "r0_ohm"), ("X0 Ω", "x0_ohm"), ("B1 μS", "b1_us"),
                       ("最大负荷 A", "max_load_a"), ("CT", "ct"), ("投运", "in_service")], model["lines"])
    sheet(book, "变压器", [("编号", "id"), ("高压侧", "hv"), ("低压侧", "lv"), ("容量 MVA", "sn_mva"), ("Uk %", "uk_pct"),
                        ("Pk kW", "pk_kw"), ("接线组别", "vector_group"), ("高压中性点", "hv_neutral"),
                        ("低压中性点", "lv_neutral"), ("X0/X1", "x0_x1"), ("投运", "in_service")], model["transformers"])
    if model.get("transformers3"):
        sheet(book, "三绕组变压器", [("编号", "id"), ("高压侧", "hv"), ("中压侧", "mv"), ("低压侧", "lv"),
                                 ("容量 MVA", "sn_mva"), ("Uk高中 %", "uk_hm_pct"), ("Uk高低 %", "uk_hl_pct"),
                                 ("Uk中低 %", "uk_ml_pct"), ("星形等值 %", "star_uk_pct"), ("接线组别", "vector_group"),
                                 ("星形点", "star")], model["transformers3"])
    if model.get("mutuals"):
        sheet(book, "零序互感", [("编号", "id"), ("线路", "pair"), ("R0m Ω", "r0m_ohm"), ("X0m Ω", "x0m_ohm"),
                             ("同向", "same_direction")], model["mutuals"])
    sheet(book, "系统电源", [("编号", "id"), ("母线", "bus"), ("最大短路容量 MVA", "sk_max_mva"),
                         ("最小短路容量 MVA", "sk_min_mva"), ("X0/X1", "x0_x1"), ("接地", "grounded")], model["sources"])
    sheet(book, "发电机", [("编号", "id"), ("母线", "bus"), ("容量 MVA", "sn_mva"), ("Xd''", "xd2"), ("X2", "x2"),
                        ("X0", "x0"), ("接地", "grounded")], model["generators"])
    sheet(book, "负荷", [("编号", "id"), ("母线", "bus"), ("P MW", "p_mw"), ("Q Mvar", "q_mvar")], model["loads"])
    sheet(book, "运行方式", [("名称", "name"), ("类型", "kind"), ("电源水平", "source_level"), ("停运设备", "out"),
                         ("检修两端接地", "grounded_out")],
          model["modes"])
    sheet(book, "保护配置", [("编号", "id"), ("线路", "line"), ("变压器", "transformer"), ("母线", "bus"),
                         ("安装母线", "at"), ("类型", "types"), ("CT", "ct"), ("最大负荷 A", "max_load_a")],
          model["protections"])
    book.save(path)


def short_circuit_book(sc, path):
    book = new_book()
    sheet(book, "故障点汇总", [("运行方式", "mode"), ("故障位置", "location"), ("故障类型", "type_name"),
                          ("过渡电阻 Ω", "zf_ohm"), ("基准电压 kV", "kv_base"), ("短路电流 kA", "fault_ka"),
                          ("Ia kA", "ia_ka"), ("Ib kA", "ib_ka"), ("Ic kA", "ic_ka"), ("I1 kA", "i1_ka"),
                          ("I2 kA", "i2_ka"), ("3I0 kA", "i3i0_ka"), ("短路容量 MVA", "sk_mva"), ("Z1Σ pu", "z1_pu"),
                          ("Z0Σ pu", "z0_pu")], sc["faults"])
    sheet(book, "支路电流", [("故障", "key"), ("支路", "branch"), ("I 侧", "i"), ("J 侧", "j"), ("Imax kA", "imax_ka"),
                         ("Ia kA", "ia_ka"), ("Ib kA", "ib_ka"), ("Ic kA", "ic_ka"), ("I1 kA", "i1_ka"),
                         ("I2 kA", "i2_ka"), ("3I0 kA", "i3i0_ka"), ("I→J", "i_to_j")], sc["branch_currents"])
    if sc.get("bus_voltages"):
        sheet(book, "母线电压", [("故障", "key"), ("母线", "bus"), ("Va pu", "va"), ("Vb pu", "vb"), ("Vc pu", "vc"),
                             ("V1 pu", "v1"), ("V2 pu", "v2"), ("V0 pu", "v0")], sc["bus_voltages"][:200000])
    sheet(book, "计算说明", [("项目", "k"), ("内容", "v")],
          [dict(k="来源", v="独立理论计算（theory-python），与 PSASP 原生结果分开保存"),
           dict(k="方法", v=sc["method"]), dict(k="故障前电压 pu", v=sc["prefault_v"])]
          + [dict(k="假设", v=a) for a in sc["assumptions"]])
    book.save(path)


def powerflow_book(result, path):
    book = new_book()
    sheet(book, "母线电压", [("编号", "id"), ("名称", "name"), ("电压 pu", "vm"), ("电压 kV", "kv"), ("相角 °", "deg"),
                         ("发电 MW", "pg"), ("发电 Mvar", "qg"), ("负荷 MW", "pd"), ("负荷 Mvar", "qd")],
          result.get("buses", []))
    sheet(book, "支路功率", [("支路", "id"), ("类型", "kind"), ("I", "i"), ("J", "j"), ("回路", "circuit"),
                         ("Pi MW", "pi"), ("Qi Mvar", "qi"), ("Pj MW", "pj"), ("Qj Mvar", "qj"), ("损耗 MW", "loss"),
                         ("负载率 %", "load_pct")], result.get("branches", []))
    summary = result.get("summary", {})
    sheet(book, "汇总", [("项目", "k"), ("数值", "v")],
          [dict(k=k, v=v) for k, v in summary.items()] + [dict(k="来源", v=result.get("source"))])
    book.save(path)


def _review_sheet(book, title, header, rows):
    from openpyxl.styles import PatternFill

    ws = sheet(book, title, header, rows)
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.print_title_rows = "1:1"
    for i, row in enumerate(ws.rows, 1):
        ws.row_dimensions[i].height = 31 if i == 1 else 46
        for cell in row:
            if i == 1:
                cell.fill = PatternFill("solid", fgColor="14324D")
                cell.font = Font(name="黑体", color="FFFFFF", bold=True)
            elif i % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="EDF5F6")
            cell.border = Border(bottom=Side(style="thin", color="BFCCD6"))
            if i > 1 and isinstance(cell.value, float):
                cell.number_format = "0.000000"
    return ws


def checks_book(setting, path):
    from .review import direction_rows, finding_rows, operating_rows

    book = new_book()
    if setting.get("findings"):
        _review_sheet(book, "异常定位", [
            ("保护", "protection"), ("段别", "stage"), ("校验项", "check"), ("运行方式", "mode"),
            ("故障点", "location"), ("类型", "fault"), ("电流取点", "sample"), ("本侧 / kA", "measured_ka"),
            ("动作值 / kA", "iset_ka"), ("计算值", "actual"), ("要求", "required"), ("裕度", "margin"),
            ("原记录序号", "records"), ("依据", "basis")], finding_rows(setting))
    directions = list(direction_rows(setting))
    if directions:
        _review_sheet(book, "方向复核", [
            ("保护", "id"), ("运行方式", "mode"), ("故障点", "location"), ("类型", "type"),
            ("控制方向", "direction"), ("原Ⅰ段 / kA", "original_iset_ka"),
            ("仅正向假设 / kA", "forward_only_iset_ka"), ("原Ⅱ段 / kA", "second_iset_ka"),
            ("假设单相接地最小范围 / %", "percent"), ("判断", "conclusion")], directions)
    if setting.get("invariant_checks"):
        sheet(book, "定值约束", [("保护", "protection"), ("类型", "kind"), ("段别", "stage"),
                                ("校验项", "check"), ("比较值", "actual"), ("要求", "required"),
                                ("结论", "ok"), ("依据", "basis")], setting["invariant_checks"])
    sheet(book, "灵敏度校验", [("保护", "protection"), ("保护类型", "kind"), ("段别", "stage"), ("校验项", "check"),
                          ("计算值", "value"), ("要求", "required"), ("结论", "ok"), ("依据", "basis")],
          [dict(r, value=r.get("actual", r["value"])) for r in setting["checks"]])
    sheet(book, "配合校验", [("上级", "upstream"), ("下级", "downstream"), ("类型", "kind"), ("校验项", "item"),
                         ("结论", "ok"), ("说明", "detail")],
          [dict(r, ok="未校验") if r["item"] == "不配合点" else r for r in setting["coordination"]])
    if setting.get("remote_checks"):
        _review_sheet(book, "对端接地", [
            ("保护", "protection"), ("运行方式", "mode"), ("母线", "location"), ("类型", "type"),
            ("本侧电流 / kA", "i_ka"), ("正向", "forward"), ("R / Ω", "r_ohm"), ("X / Ω", "x_ohm"),
            ("测量模值 / Ω", "zabs_ohm"), ("Ⅰ段定值 / Ω", "zset_ohm"), ("距圆边界 / Ω", "circle_margin_ohm"),
            ("结论", "conclusion")], operating_rows(setting, "remote_checks"))
    if setting.get("trip_checks"):
        _review_sheet(book, "相继跳闸", [
            ("运行方式", "mode"), ("故障位置", "location"), ("类型", "type"), ("跳闸元件", "tripped"),
            ("误切", "unwanted"), ("已隔离", "isolated"), ("动作时刻及段别", "actions"),
            ("重合条件", "reclose_status"), ("结论", "conclusion")], operating_rows(setting, "trip_checks"))
    if setting.get("operating_warnings"):
        sheet(book, "复核范围", [("说明", "note")], [dict(note=w) for w in setting["operating_warnings"]])
    missing = setting.get("skipped", []) + setting.get("skipped_stages", [])
    if missing:
        sheet(book, "未整定", [("保护", "id"), ("类型", "kind"), ("段别", "stage"), ("原因", "reason")], missing)
    sheet(book, "定值修正", [("保护", "protection"), ("类型", "kind"), ("段别", "stage"), ("原因", "reason"),
                         ("修正前", "before"), ("修正后", "after")], setting["revisions"])
    sheet(book, "取值依据", [("项目", "item"), ("数值", "value"), ("运行方式", "mode"), ("故障点", "location"),
                         ("故障类型", "type"), ("取值", "kind")], setting["trace"])
    book.save(path)
