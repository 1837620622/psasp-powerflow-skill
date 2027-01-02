"""Setting calculation workbook with live formulas, and the protection setting sheet."""
from __future__ import annotations

from ..common import Problem, check, number
from ..modeling.network import _ratio
from .excel import clean_text, finish, new_book, safe_sheet_name, sheet

COEF = "整定系数"


def _append(ws, row):
    """Append a row after stripping XML-illegal control characters (this sheet bypasses _value)."""
    ws.append([clean_text(cell) if isinstance(cell, str) else cell for cell in row])


def _ref(rows, key):
    return f"'{COEF}'!$C${rows[key]}"


def _stages(entry, kind):
    return [s for s in (entry.get(kind) or {}).get("stages", []) if not s.get("skipped")]


def _ct_ratio(entry):
    # Settings retain the configured CT as text. Secondary currents are already rounded.
    ct = (entry.get("transformer") or {}).get("ct_hv") or entry.get("ct")
    if isinstance(ct, dict):
        return ct.get("ratio")
    if ct is None or (isinstance(ct, str) and not ct.strip()):
        return None
    try:
        ratio = number(ct)
    except Problem:
        return _ratio(ct, entry["id"])["ratio"]
    check(ratio > 0, f"{entry['id']} CT 变比必须为正数")
    return ratio


def _partner_stage(stage, first, second):
    if "partner_stage" in stage:
        return stage["partner_stage"]
    # Older summaries used a fixed sentence ending. Ignore stage-like text inside a relay ID.
    if stage.get("partner"):
        return second if (stage.get("basis") or "").endswith("Ⅱ段配合") else first
    return None


def _minimum(left, right):
    # min(a,b) = -max(-a,-b), using the same functions as the offline workbook checker.
    return f"=-MAX(-{left},-{right})"


def _current_row(pid, s, keys, rowmap, crow):
    first, second, third = keys
    phase = first == "I1"
    k1, k2 = ("krel_i1", "krel_i2") if phase else ("krel_0_1", "krel_0_2")
    key = s["key"]
    r = rowmap[pid, key]
    values = s.get("values", {})
    product = f"=D{r}*E{r}"
    if key == first:
        return (f"={_ref(crow, k1)}", values["Ik_max_ka" if phase else "I0_max_ka"],
                "末端最大三相短路电流" if phase else "区外最大 3I0", product)
    if key == second:
        target = _partner_stage(s, first, second)
        partner = s.get("partner")
        if target in (first, second) and partner:
            label = "Ⅰ段" if target == first else "Ⅱ段"
            if (partner, target) in rowmap:
                return (f"={_ref(crow, k2)}", f"=G{rowmap[partner, target]}", f"下级 {partner} {label}定值", product)
            if values.get("Iref_ka") is not None:
                return (f"={_ref(crow, k2)}", values["Iref_ka"], f"下级 {partner} {label}定值（未导出，按记录值）", product)
        if phase and target == "LV" and "Ik_lv_max_ka" in values:
            bus = (s.get("reference_where") or {}).get("location", "")
            return f"={_ref(crow, k1)}", values["Ik_lv_max_ka"], f"变压器对侧 {bus} 故障时本侧最大电流", product
        if not partner and phase and values.get("Ksen_required") and "Ik2_min_ka" in values and (pid, first) in rowmap:
            own = rowmap[pid, first]
            return (values["Ksen_required"], values["Ik2_min_ka"], "末端最小两相短路电流除以灵敏系数，上限为本线Ⅰ段",
                    _minimum(f"E{r}/D{r}", f"G{own}"))
        # Historical runs store the previous calculation inputs. Reproduce them only for old workbooks.
        if not partner and phase and "Ik_max_ka" in values:
            return f"={_ref(crow, k2)}*{_ref(crow, k1)}", values["Ik_max_ka"], "按末端三相短路假设下级Ⅰ段", product
        if not partner and (pid, first) in rowmap:
            own = rowmap[pid, first]
            if phase:
                return f"={_ref(crow, k2)}", f"=G{own}", "以本线Ⅰ段代替假想下级Ⅰ段", product
            if values.get("Ksen_required") and "I0_min_ka" in values:
                return (values["Ksen_required"], values["I0_min_ka"], "末端最小 3I0 除以灵敏系数，上限为本线Ⅰ段",
                        _minimum(f"E{r}/D{r}", f"G{own}"))
    if key == third:
        if phase:
            d = f"={_ref(crow, 'krel_i3')}*{_ref(crow, 'kss')}/{_ref(crow, 'kre')}"
            return d, values["IL_max_a"] / 1000, "最大负荷电流", product
        if (pid, second) in rowmap and "i0_last_max_a" in crow:
            return (0.8, f"=G{rowmap[pid, second]}", "本线零序Ⅱ段乘 0.8，受末段电流上限约束",
                    _minimum(f"D{r}*E{r}", f"{_ref(crow, 'i0_last_max_a')}/1000"))
    return None, None, "未复算，缺少输入或配合段", s["iset_ka"]


def _zone_two(stage, r, zl, rowmap, crow):
    v = stage.get("values", {})
    partner = stage.get("partner")
    target = _partner_stage(stage, "Z1", "Z2")
    kb = v.get("Kb_min")
    formula = f"=D{r}*(E{r}+F{r}*G{r})"
    if target is None and not partner and v.get("Ksen_required"):
        return [v["Ksen_required"], zl, None, None, f"=D{r}*E{r}"]
    if kb is not None:
        if target == "LV" and v.get("Zt_ohm") is not None:
            factor = (f"={_ref(crow, 'krel_z2_transformer')}" if "krel_z2_transformer" in crow
                      else v.get("Krel2"))
            if "Zm_limit_ohm" in v:
                return [factor, zl, None, v["Zm_limit_ohm"], f"=D{r}*G{r}"]
            return [factor, zl, kb, v["Zt_ohm"], formula]
        # Legacy revisions retained the pre-revision Kb. Never use it for the new partner.
        if partner and (target == "Z1" or stage.get("partner_stage") == "Z2"):
            source = f"=H{rowmap[partner, target]}" if (partner, target) in rowmap else v.get("Zref_ohm")
            if source is not None:
                return [f"={_ref(crow, 'krel_z2')}", zl, kb, source, formula]
    return [None, zl, None, None, stage["zset_ohm"]]


def calculation_book(setting, path):
    book = new_book()
    ws = book.create_sheet(COEF)
    ws.append(["代号", "名称", "取值", "常用范围", "来源", "依据"])
    crow = {}
    for n, c in enumerate(setting["coefficients"], 2):
        _append(ws, [c["key"], c["name"], c["value"], f"{c['low']:g}～{c['high']:g}",
                     "用户指定" if c["origin"] == "user" else "默认", c["basis"]])
        crow[c["key"]] = n
    finish(ws)
    entries = setting["settings"]

    # Current and zero-sequence share one layout.
    for kind, title, keys in (("overcurrent", "电流保护", ("I1", "I2", "I3")),
                              ("zero_sequence", "零序保护", ("I01", "I02", "I03"))):
        ws = book.create_sheet(title)
        ws.append(["保护", "线路", "段别", "系数", "输入量 kA", "输入说明", "一次定值 kA", "程序计算 kA", "相对偏差",
                   "CT 变比", "二次定值 A", "动作时间 s", "依据"])
        rowmap, n = {}, 2
        for e in entries:
            for s in _stages(e, kind):
                rowmap[(e["id"], s["key"])] = n
                n += 1
        for e in entries:
            ratio = _ct_ratio(e)
            for s in _stages(e, kind):
                r = rowmap[(e["id"], s["key"])]
                basis = s.get("basis") or s.get("formula", "")
                d, ein, note, primary = _current_row(e["id"], s, keys, rowmap, crow)
                error = f"=ABS(G{r}-H{r})/MAX(ABS(H{r}),1E-9)" if d is not None else None
                _append(ws, [e["id"], e.get("line"), s["stage"], d, ein, note, primary, s["iset_ka"],
                             error, ratio, f"=G{r}*1000/J{r}" if ratio else None,
                             s["t_s"], basis])
        finish(ws, {13: 46}, formula_columns=("D", "E", "G", "I", "K"))

    ws = book.create_sheet("距离保护")
    ws.append(["保护", "线路", "段别", "系数", "线路或最小负荷阻抗 Ω", "分支系数或角度修正系数", "配合阻抗 Ω", "一次定值 Ω", "程序计算 Ω",
               "相对偏差", "二次定值 Ω", "动作时间 s", "依据", "CT 变比", "PT 变比",
               "二次折算依据", "额定电压 kV", "最大负荷 A", "线路阻抗角 °"])
    rowmap, n = {}, 2
    for e in entries:
        for s in _stages(e, "distance"):
            rowmap[(e["id"], s["key"])] = n
            n += 1
    for e in entries:
        for s in _stages(e, "distance"):
            r = rowmap[(e["id"], s["key"])]
            block = e["distance"]
            v = s.get("values", {})
            zl_line = v.get("ZL_ohm")
            basis = s.get("basis") or s.get("formula", "")
            if s["key"] == "Z1":
                row = [f"={_ref(crow, 'krel_z1')}", zl_line, None, None, f"=D{r}*E{r}"]
            elif s["key"] == "Z2":
                row = _zone_two(s, r, zl_line, rowmap, crow)
                if row[0] is None:
                    basis += "（缺少配合输入，未复算）"
                elif s.get("partner_stage") in ("Z1", "Z2") and (s["partner"], s["partner_stage"]) not in rowmap:
                    basis += "（下级未导出，配合阻抗按记录值）"
            elif s["key"] == "Z3":
                load = (f"={_ref(crow, 'load_voltage_factor')}*Q{r}*1000/({3 ** 0.5}*R{r})"
                        if v.get("Un_kv") and v.get("IL_max_a") else v["Zload_min_ohm"])
                row = [f"={_ref(crow, 'krel_z3')}*{_ref(crow, 'kss')}/{_ref(crow, 'kre')}", load,
                       f"=MAX(COS(RADIANS(S{r}-{_ref(crow, 'phi_load_deg')})),0.2)", None,
                       f"=E{r}/(D{r}*F{r})"]
            else:
                row = [1, zl_line, None, s["zset_ohm"], f"=D{r}*G{r}"]
            ct, pt = _ct_ratio(e), block.get("pt_ratio")
            if ct and pt:
                sec = f"=H{r}*N{r}/O{r}"
                conversion = "PT 按额定电压与 0.1 kV 假定" if block.get("pt_assumed") else "按配置 CT / PT"
            else:
                sec = s.get("zset_sec_ohm")
                conversion = "缺少变比，二次值未复算" if sec is not None else "缺少变比，未折算"
            _append(ws, [e["id"], e.get("line"), s["stage"], *row, s["zset_ohm"],
                         f"=ABS(H{r}-I{r})/MAX(ABS(I{r}),1E-9)" if row[0] is not None else None,
                         sec, s["t_s"], basis, ct, pt, conversion, v.get("Un_kv"), v.get("IL_max_a"), v.get("phi_line")])
    finish(ws, {13: 46}, formula_columns=("D", "E", "F", "G", "H", "J", "K"))

    ws = book.create_sheet("变压器保护")
    ws.append(["保护", "变压器", "保护项", "系数", "输入电流 kA", "一次定值 kA", "程序计算 kA", "相对偏差", "动作时间 s",
               "依据", "高压侧 CT 变比", "二次定值 A", "第二时限 s", "低电压 kV", "负序电压 kV", "开口三角电压 V"])
    r = 2
    for e in entries:
        stages = _stages(e, "transformer")
        rated = next((s["values"]["Ie_hv_a"] / 1000 for s in stages if s["key"] == "DIFF"), None)
        for s in stages:
            ratio = _ct_ratio(e)
            basis = s.get("basis") or s.get("formula") or ""
            v = s.get("values", {})
            if s["key"] == "DIFF":
                d, ie = f"={_ref(crow, 'idiff_min_ie')}", rated
            elif s["key"] == "TBAK" and rated is not None:
                d, ie = f"={_ref(crow, 'krel_tbak')}/{_ref(crow, 'kre')}", rated
            elif s["key"] == "T0" and v.get("I02_max_ka") is not None:
                d, ie = f"={_ref(crow, 'krel_0_2')}", v["I02_max_ka"]
            elif s["key"] == "GAP":
                d, ie = 1, 0.1
                basis += "（间隙一次电流固定取 100 A）"
            else:
                d, ie = None, None
                basis += "（缺少输入，未复算）"
            primary = f"=D{r}*E{r}" if d is not None else s["iset_ka"]
            error = f"=ABS(F{r}-G{r})/MAX(ABS(G{r}),1E-9)" if d is not None else None
            _append(ws, [e["id"], e.get("transformer_id"), s["stage"], d, ie, primary, s["iset_ka"],
                         error, s.get("t_s"), basis, ratio, f"=F{r}*1000/K{r}" if ratio else s.get("iset_sec_a"),
                         s.get("t2_s"), s.get("u_low_kv"), s.get("u2_kv"), s.get("u0_v")])
            r += 1
    finish(ws, {10: 46}, formula_columns=("D", "F", "H", "L"))
    _differential(book, entries, crow)
    _recloser(book, entries, crow)
    _skipped(book, setting)
    book.save(path)


def _differential(book, entries, crow):
    stages = [(e, s) for e in entries for kind in ("bus_differential", "pilot_differential")
              for s in _stages(e, kind)]
    if not stages:
        return
    ws = book.create_sheet("母差与纵差")
    ws.append(["保护", "元件", "保护项", "系数", "区外穿越或电容电流 A", "最大负荷 A", "一次定值 kA",
               "程序计算 kA", "相对偏差", "CT 变比", "二次定值 A", "动作时间 s", "依据"])
    for r, (e, s) in enumerate(stages, 2):
        v = s.get("values", {})
        bus = s["key"] == "BUSDIFF"
        coef = "krel_bus" if bus else "krel_pilot"
        load = v.get("IL_max_a")
        amps = v.get("Ic_a")
        if bus and v.get("Ik_ext_max_ka") is not None:
            amps = v["Ik_ext_max_ka"] * 1000
        primary = error = None
        basis = s.get("formula") or s.get("basis", "")
        if amps is not None and load is not None and (amps > 0 or load > 0) and (s.get("iset_ka") or 0) > 0:
            primary = (f"=D{r}*MAX(0.1*E{r},F{r})/1000" if bus else f"=MAX(D{r}*E{r},0.2*F{r})/1000")
            error = f"=ABS(G{r}-H{r})/MAX(ABS(H{r}),1E-9)"
        elif bus and (s.get("iset_ka") or 0) <= 0:
            basis = "最小动作电流为零（无有效负荷与穿越电流），无法整定，未复算"
        else:
            basis = "输入不足或采用暂定值，未复算"
        ratio = _ct_ratio(e)
        sec = f"=G{r}*1000/J{r}" if ratio and primary else (None if bus and (s.get("iset_ka") or 0) <= 0 else s.get("iset_sec_a"))
        _append(ws, [e["id"], e.get("bus") or e.get("line"), s["stage"], f"={_ref(crow, coef)}", amps,
                     load, primary, s["iset_ka"], error, ratio, sec, s.get("t_s"), basis])
    finish(ws, {13: 46}, formula_columns=("D", "G", "I", "K"))


def _recloser(book, entries, crow):
    stages = [(e, s) for e in entries for s in _stages(e, "recloser")]
    if not stages:
        return
    ws = book.create_sheet("重合闸")
    ws.append(["保护", "线路", "电源", "对侧Ⅱ段 s", "复算时间（未舍入）s", "程序时间 s", "后加速时间 s", "依据"])
    dead = f"{_ref(crow, 't_deion')}+{_ref(crow, 't_margin')}"
    for r, (e, s) in enumerate(stages, 2):
        double = s.get("double_fed")
        far = s.get("values", {}).get("t_far_s")
        basis = s.get("basis", "")
        # The same breaker delay occurs on both sides and cancels.
        terms = [_ref(crow, "t_arc_min"), dead]
        if double:
            terms.append(f"D{r}-{_ref(crow, 't_i1')}+{dead}")
        delay = f"=MAX({','.join(terms)})"
        if double and far is None:
            delay = None
            basis += "（缺少对侧时限，未复算）"
        _append(ws, [e["id"], e.get("line"), "双侧" if double else "单侧", far,
                     delay, s["t_s"], s.get("t_accel_s"), basis])
    finish(ws, {5: 24, 8: 46}, formula_columns=("E",))


def _skipped(book, setting):
    missing = setting.get("skipped", []) + setting.get("skipped_stages", [])
    if missing:
        sheet(book, "未整定", [("保护", "id"), ("类型", "kind"), ("段别", "stage"), ("原因", "reason")], missing)


def _note(block, stage):
    parts = [stage.get("basis") or stage.get("formula") or ""]
    if block.get("pt_assumed"):
        parts.append("PT 按额定电压与 0.1 kV 假定")
    if "swing_block" in stage:
        parts.append("经振荡闭锁" if stage["swing_block"] else "不经振荡闭锁")
    for key, label, unit in (("u_low_kv", "低电压", "kV"), ("u2_kv", "负序电压", "kV"),
                             ("u0_v", "开口三角电压", "V"), ("fast_ie", "差动速断", "Ie"),
                             ("slope", "比率制动系数", ""), ("inrush_2nd", "二次谐波制动比", "")):
        if stage.get(key) is not None:
            parts.append(f"{label} {stage[key]:.8g} {unit}".strip())
    return "，".join(p for p in parts if p)


def setting_rows(setting):
    rows = []
    for e in setting["settings"]:
        where = e.get("line") or e.get("transformer_id") or e.get("bus")
        for kind in ("overcurrent", "zero_sequence", "distance", "transformer", "bus_differential",
                     "pilot_differential", "recloser"):
            block = e.get(kind)
            for s in (block or {}).get("stages", []):
                if s.get("skipped"):
                    continue
                zero_busdiff = s.get("key") == "BUSDIFF" and (s.get("iset_a") or 0) <= 0
                if "zset_ohm" in s:
                    pri, unit, sec, sunit = s["zset_ohm"], "Ω", s.get("zset_sec_ohm"), "Ω"
                elif zero_busdiff:
                    pri, unit, sec, sunit = None, "", None, ""
                elif "iset_a" in s:
                    pri, unit, sec, sunit = s["iset_a"], "A", s.get("iset_sec_a"), "A"
                else:
                    pri, unit, sec, sunit = None, "", None, ""
                ct = block.get("ct_hv") or e.get("ct")
                if isinstance(ct, dict):
                    ct = ct.get("text") or ct.get("ratio")
                failed = [c["name"] for c in s.get("checks", []) if c.get("ok") is False]
                failed.extend(s.get("invariant_failures", []))
                if s.get("incomplete"):
                    failed.append(s["incomplete"])
                note = _note(block, s)
                if zero_busdiff:
                    note = (note + "；" if note else "") + "最小动作电流为零，无法整定"
                rows.append(dict(protection=e["id"], location=where, at=e.get("at"), kind=block["name"],
                                 stage=s["stage"], primary=pri, unit=unit, secondary=sec, sec_unit=sunit,
                                 t_s=s.get("t_s"), ct=ct, note=note, t2_s=s.get("t2_s"),
                                 pt_ratio=block.get("pt_ratio"), t_accel_s=s.get("t_accel_s"),
                                 failed_checks="、".join(failed)))
    return rows


def setting_sheet(setting, path, title="保护定值单"):
    book = new_book()
    ws = book.create_sheet(safe_sheet_name(book, title))
    ws.append(["保护", "被保护元件", "安装位置", "保护类型", "段别", "一次定值", "单位", "二次定值", "单位",
               "动作时间 s", "CT 变比", "备注", "第二时限 s", "PT 变比", "后加速时间 s", "本段未通过项（另见配合校验）"])
    for r in setting_rows(setting):
        _append(ws, [r["protection"], r["location"], r["at"], r["kind"], r["stage"], r["primary"], r["unit"],
                     r["secondary"], r["sec_unit"], r["t_s"], r["ct"], r["note"], r["t2_s"], r["pt_ratio"],
                     r["t_accel_s"], r["failed_checks"]])
    finish(ws, {12: 46, 16: 32})
    ws.auto_filter.ref = ws.dimensions
    _skipped(book, setting)
    book.save(path)
