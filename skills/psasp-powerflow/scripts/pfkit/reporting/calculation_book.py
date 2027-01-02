"""Word deliverables: setting calculation book, setting explanation, and verification report."""
from __future__ import annotations

import math

from ..standards.references import DLT584, GBT14285, GBT15544
from .review import direction_rows, finding_rows, operating_rows
from .setting_sheet import setting_rows
from .word import Document

_CN_SECTION = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")


def _sec_title(index: int, text: str) -> str:
    prefix = _CN_SECTION[index - 1] if 1 <= index <= len(_CN_SECTION) else str(index)
    return f"{prefix}、{text}"


def _f(v, d=3):
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "通过" if v else "不通过"
    if isinstance(v, float):
        if math.isnan(v):
            return "—"
        if math.isinf(v):
            return "∞" if v > 0 else "-∞"
        if abs(v) < 0.5 * (10.0 ** (-d)):
            v = 0.0
        return f"{v:.{d}f}"
    return str(v)


def _state(d):
    parts = []
    if "iset_ka" in d:
        parts.append(f"Iset = {_f(d['iset_ka'] * 1000, 1)} A")
    if "zset_ohm" in d:
        parts.append(f"Zset = {_f(d['zset_ohm'], 3)} Ω")
    if "t_s" in d:
        parts.append(f"t = {_f(d['t_s'], 2)} s")
    if "ksen" in d:
        parts.append(f"灵敏系数 {_f(d['ksen'], 3)}")
    return "，".join(parts)


def _values(s):
    return "；".join(f"{k} = {_f(v, 4)}" for k, v in (s.get("values") or {}).items() if v is not None)


def setting_book(model, setting, path, sc_summary=None):
    doc = Document(f"{model['name']} 继电保护整定计算书")
    sec = 0
    sec += 1
    doc.heading(_sec_title(sec, "计算依据"), 1)
    doc.bullets([DLT584, GBT14285, GBT15544, "本计算书各系数取值见“整定系数表”，来源逐项标注"])
    sec += 1
    doc.heading(_sec_title(sec, "系统概况与运行方式"), 1)
    doc.paragraph(f"基准容量 SB = {model['base_mva']:g} MVA，各电压等级取平均额定电压为基准电压。", indent=True)
    _modes(doc, model)
    _special(doc, model)
    if sc_summary:
        sec += 1
        doc.heading(_sec_title(sec, "短路电流计算结果（摘要）"), 1)
        doc.table(["运行方式", "故障位置", "类型", "短路电流\n/kA", "3I0\n/kA"],
                  [[r["mode"], r["location"], r["type_name"], _f(r["fault_ka"]), _f(r["i3i0_ka"])]
                   for r in sc_summary[:80]],
                  caption="短路电流计算结果摘要",
                  align=["left", "left", "center", "right", "right"])
    sec += 1
    doc.heading(_sec_title(sec, "整定系数表"), 1)
    doc.table(["代号", "名称", "取值", "常用范围", "来源"],
              [[c["key"], c["name"], _f(c["value"], 3), f"{c['low']:g}～{c['high']:g}",
                "用户指定" if c["origin"] == "user" else "默认"] for c in setting["coefficients"]],
              caption="继电保护整定系数取值表",
              align=["left", "left", "right", "center", "center"])
    sec += 1
    doc.heading(_sec_title(sec, "各保护整定计算"), 1)
    skipped = len(setting.get("skipped", []))
    if skipped:
        doc.table(["未整定保护", "原因"], [[r["id"], r["reason"]] for r in setting["skipped"]],
                  caption="未整定保护清单", align=["left", "left"])
    for e in setting["settings"]:
        where = e.get("line") or e.get("transformer_id") or e.get("bus")
        doc.heading(f"{e['id']}（{where}{'，安装于 ' + e['at'] if e.get('at') else ''}）", 2)
        for kind in ("overcurrent", "zero_sequence", "distance", "transformer", "bus_differential",
                     "pilot_differential", "recloser"):
            block = e.get(kind)
            if not block:
                continue
            doc.heading(block["name"], 3)
            if block.get("skipped"):
                skipped += 1
                doc.bullets(block.get("suggestions", []))
                continue
            for s in block["stages"]:
                if s.get("skipped"):
                    skipped += 1
                    doc.paragraph(f"{s['stage']}：{s.get('reason', '未整定')}")
                    continue
                if s.get("key") == "BUSDIFF" and (s.get("iset_a") or 0) <= 0:
                    value = "未整定（最小动作电流为零，灵敏度不通过）"
                else:
                    value = (f"Zset = {_f(s['zset_ohm'])} Ω（二次 {_f(s.get('zset_sec_ohm'))} Ω）" if "zset_ohm" in s else
                             f"Iset = {_f(s.get('iset_a'), 1)} A（二次 {_f(s.get('iset_sec_a'))} A）" if "iset_a" in s else "")
                lines = [f"{s['stage']}：{s.get('formula', '')}"]
                if s.get("basis"):
                    lines.append(f"依据：{s['basis']}")
                if s.get("values"):
                    lines.append(f"代入：{_values(s)}")
                res_parts = []
                if value:
                    res_parts.append(value)
                if s.get("t_s") is not None:
                    res_parts.append(f"t = {_f(s.get('t_s'), 2)} s")
                if res_parts:
                    lines.append("结果：" + "，".join(res_parts))
                if s.get("where"):
                    w = s["where"]
                    lines.append(f"取值工况：{w.get('mode')}，{w.get('location')}，{w.get('type')}"
                                 + ("（相继动作）" if w.get("sequential") else ""))
                if "range_min" in s:
                    lines.append(f"保护范围：最小 {_f(s['range_min'] * 100, 1)}%"
                                 + (f"，最大 {_f(s['range_max'] * 100, 1)}%" if s.get("range_max") is not None else ""))
                doc.paragraph("\n".join(lines))
                if s.get("checks"):
                    doc.table(["校验项", "计算值", "要求", "结论", "依据"],
                              [[c["name"], _f(c["value"]), c["required"], _f(c["ok"]), c.get("basis", "")]
                               for c in s["checks"]],
                              caption=f"{e['id']} {block['name']}{s['stage']}校验结果",
                              align=["left", "right", "center", "center", "left"])
            for rev in block.get("revisions", []):
                doc.paragraph(f"修正：{rev['stage']}，{rev['reason']}。修正前 {_state(rev['before'])}；"
                              f"修正后 {_state(rev['after'])}。")
            for note in block.get("notes", []):
                doc.paragraph(f"说明：{note}")
            for tip in block.get("suggestions", []):
                doc.paragraph(f"建议：{tip}")
    sec += 1
    doc.heading(_sec_title(sec, "配合校验"), 1)
    doc.table(["上级", "下级", "类型", "校验项", "结论", "说明"],
              [[r["upstream"], r["downstream"] or "—", r["kind"], r["item"], "未校验" if r["item"] == "不配合点" else _f(r["ok"]), r["detail"]]
               for r in setting["coordination"]],
              caption="上下级保护配合校验表",
              align=["left", "left", "center", "left", "center", "left"])
    if setting.get("sequential"):
        doc.paragraph("下列工况本侧电流接近零。相继动作按对侧断路器先跳、距断口 0.1% 处故障复算。"
                      "先跳后失电的故障点不参与最小值比较，也不计为通过。", indent=True)
        doc.table(["校验项", "运行方式", "原故障点", "类型", "相继校核点", "本侧电流\n/kA"],
                  [[x["item"], x["mode"], x["location"], x["type"], x.get("checked_at", "—"),
                    "先跳后失电" if x.get("status") == "DEENERGIZED" else _f(x.get("current_ka"), 6)]
                   for x in setting["sequential"]],
                  caption="相继动作校验表",
                  align=["left", "left", "left", "center", "left", "right"])
    if setting.get("remote_checks") or setting.get("trip_checks"):
        doc.heading("对端接地与相继跳闸", 2)
        doc.paragraph("对端接地按起动电流、方向和阻抗圆共同判断。圆外裕度为正，圆内为负。"
                      "相继跳闸抽查耦合、平行或拆环线路，重合后的结果以允许合闸为条件，未验证检同期、检无压。", indent=True)
        over = [r for r in operating_rows(setting, "remote_checks") if r["status"] in ("OVERREACH", "UNAVAILABLE")]
        if over:
            doc.table(["保护", "方式", "母线", "类型", "|Z|\n/Ω", "Ⅰ段\n/Ω", "结论"],
                      [[r["protection"], r["mode"], r["location"], r["type"], _f(r.get("zabs_ohm"), 6),
                        _f(r["zset_ohm"], 6), r["conclusion"]] for r in over],
                      caption="对端接地异常复核表",
                      align=["left", "left", "left", "center", "right", "right", "left"])
        trips = [r for r in operating_rows(setting, "trip_checks") if r["status"] != "SELECTIVE"]
        if trips:
            doc.table(["方式", "故障位置", "类型", "跳闸元件", "误切", "结论"],
                      [[r["mode"], r["location"], r["type"], "、".join(r["tripped"]), "、".join(r["unwanted"]),
                        r["conclusion"]] for r in trips],
                      caption="相继跳闸异常复核表",
                      align=["left", "left", "center", "left", "left", "left"])
    for warning in setting.get("operating_warnings", ()):
        doc.paragraph(warning)
    sec += 1
    doc.heading(_sec_title(sec, "结论"), 1)
    if "operating_ok" in setting:
        state = "未见越区或误切等异常" if setting["operating_ok"] else "存在异常或未完成项目，不能判为通过"
        doc.paragraph(f"动作复核另计。对端接地 {len(setting['remote_checks'])} 项，相继跳闸 {len(setting['trip_checks'])} 项，"
                      f"异常 {setting['operating_failed_count']} 项，无有效测量 {setting['operating_unavailable']} 项。{state}。", indent=True)
    if setting.get("invariant_checks"):
        limits = setting["invariant_checks"]
        doc.paragraph(f"另核对 {len(limits)} 项段间定值、时限与动作范围约束，"
                      f"其中 {sum(not row['ok'] for row in limits)} 项未通过，详见校验表的定值约束页。", indent=True)
    # Reference values and recorded non-coordination points are informational.
    checked = sum(c["required"] != "参考" for c in setting.get("checks", []))
    checked += sum(r["item"] != "不配合点" for r in setting["coordination"])
    if setting["failed"]:
        count = setting.get("finding_count", len(setting["failed"]))
        doc.paragraph(f"共有 {len(setting['failed'])} 项校验未通过，合并重复提示后为 {count} 项。"
                      "最小保护范围按线路全长的比例表示。零范围的电流取自距保护端 0.1% 处。", indent=True)
        if setting.get("findings"):
            doc.table(["保护", "段别", "校验项", "计算值", "要求", "原记录"],
                      [[r["protection"], r.get("stage", r["kind"]), r["check"], _f(r["actual"], 6),
                        r.get("required", "见配合表"), "、".join(map(str, r["records"]))] for r in finding_rows(setting)],
                      caption="未通过校验汇总表",
                      align=["left", "center", "left", "right", "center", "left"])
    elif checked:
        doc.paragraph(f"已完成的 {checked} 项校验通过。", indent=True)
    else:
        doc.paragraph("本次无可判定的校验结果。", indent=True)
    if skipped:
        doc.paragraph(f"本次跳过 {skipped} 项保护或段别，未计入通过项，原因见各保护说明。", indent=True)
    if setting.get("cut_points"):
        doc.paragraph(f"本次设有 {len(setting['cut_points'])} 个不配合点，未计入通过项，须核实实际配合关系。", indent=True)
    directions = list(direction_rows(setting))
    if directions:
        doc.heading("零序方向复核", 2)
        doc.paragraph("按模型的方向判据作对照，未核实现场接线与闭锁逻辑。假设值仅用于查因。", indent=True)
        doc.table(["保护", "控制方向", "原Ⅰ段\n/kA", "仅正向\n/kA", "原Ⅱ段\n/kA", "判断"],
                  [[r["id"], r["direction"], _f(r["original_iset_ka"], 5), _f(r["forward_only_iset_ka"], 5),
                    _f(r["second_iset_ka"], 5), r["conclusion"]] for r in directions],
                  caption="零序方向复核对照表",
                  align=["left", "center", "right", "right", "right", "left"])
    doc.paragraph(setting["notice"])
    return doc.save(path)


def _modes(doc, model):
    doc.table(["运行方式", "类型", "电源水平", "停运设备", "检修两端接地"],
              [[m["name"], m["kind"], m["source_level"], "、".join(m["out"]) or "无",
                "、".join(m.get("grounded_out", [])) or "无"] for m in model["modes"]],
              caption="系统运行方式一览表",
              align=["left", "center", "center", "left", "left"])


def _special(doc, model):
    if model.get("mutuals"):
        doc.paragraph("平行线路零序互感（按全线平行计入）：", indent=True)
        doc.table(["编号", "线路", "R0m\n/Ω", "X0m\n/Ω", "同向"],
                  [[m["id"], "、".join(m["pair"]), _f(m["r0m_ohm"]), _f(m["x0m_ohm"]),
                    "是" if m["same_direction"] else "否"]
                   for m in model["mutuals"]],
                  caption="平行线路零序互感参数表",
                  align=["left", "left", "right", "right", "center"])
    if model.get("transformers3"):
        doc.paragraph("三绕组变压器按星形等值计算，绕组电阻忽略（DL/T 584-2017 7.1.2 a）：", indent=True)
        doc.table(["编号", "高/中/低", "容量\n/MVA", "Uk高中/高低/中低\n/%", "星形等值 H/M/L\n/%", "接线组别"],
                  [[t["id"], f"{t['hv']}/{t['mv']}/{t['lv']}", _f(t["sn_mva"], 1),
                    f"{t['uk_hm_pct']:g}/{t['uk_hl_pct']:g}/{t['uk_ml_pct']:g}",
                    "/".join(f"{t['star_uk_pct'][k]:.2f}" for k in "HML"), t["vector_group"]]
                   for t in model["transformers3"]],
                  caption="三绕组变压器星形等值参数表",
                  align=["left", "center", "right", "center", "center", "center"])


def explanation(model, setting, path):
    doc = Document(f"{model['name']} 定值编制说明")
    doc.heading("一、编制依据", 1)
    doc.bullets([DLT584, GBT14285, "电网参数表、运行方式及设备铭牌参数"])
    doc.heading("二、适用范围", 1)
    doc.paragraph("本定值适用于下列运行方式。运行方式超出范围或设备参数变更时须重新校核。", indent=True)
    _modes(doc, model)
    doc.heading("三、整定原则", 1)
    doc.bullets(["电流Ⅰ段按躲过本线路末端最大三相短路电流整定，校验最小保护范围",
                 "电流Ⅱ段与相邻线路Ⅰ段配合，灵敏度不足时改与相邻Ⅱ段配合并延长时限",
                 "电流Ⅲ段按躲过最大负荷电流整定，校验近、远后备灵敏度，时限按阶梯原则",
                 "零序电流保护按接地故障 3I0 整定，最末段不大于规程上限",
                 "距离保护Ⅰ段按线路阻抗的可靠系数整定，Ⅱ段计及最小分支系数，Ⅲ段躲最小负荷阻抗",
                 "变压器纵差按躲不平衡电流整定，复压过流作为后备",
                 "有零序互感的平行线路，零序Ⅰ段还躲过另一回线一侧断开时断口处接地故障及检修线路两端接地的情况",
                 "环网及平行双回线的保护配合环路在双回线之间或预定点打开，作为不配合点备案",
                 "本侧无电源的弱馈侧保护，灵敏度按对侧先跳后的相继动作校核，电流Ⅰ段不能整定时退出",
                 "距离保护按 DL/T 584-2017 7.1.8 判定各段是否经振荡闭锁"])
    doc.heading("四、整定系数及来源", 1)
    doc.table(["名称", "取值", "范围内", "来源", "依据"],
              [[c["name"], _f(c["value"]), "是" if c["within_range"] else "否",
                "用户指定" if c["origin"] == "user" else "默认", c["basis"]] for c in setting["coefficients"]],
              caption="整定系数及来源说明表",
              align=["left", "right", "center", "center", "left"])
    doc.heading("五、计算假设", 1)
    doc.bullets(model["assumptions"] + setting.get("assumptions_extra", []) or ["无"])
    doc.heading("六、定值汇总", 1)
    doc.table(["保护", "元件", "类型", "段别", "一次定值", "二次定值", "时间\n/s"],
              [[r["protection"], r["location"], r["kind"], r["stage"],
                f"{_f(r['primary'])} {r['unit']}".strip(),
                f"{_f(r['secondary'])} {r['sec_unit']}".strip(), _f(r["t_s"], 2)] for r in setting_rows(setting)],
              caption="继电保护定值汇总表",
              align=["left", "left", "center", "center", "right", "right", "right"])
    doc.heading("七、注意事项", 1)
    doc.paragraph(setting["notice"])
    return doc.save(path)


def verification_report(model, hand, comparison, path):
    doc = Document(f"{model['name']} 计算复核报告")
    doc.heading("一、复核方法", 1)
    doc.bullets(["对称分量法与节点阻抗矩阵独立计算短路电流",
                 "辐射网络沿电源至故障点串联阻抗手算，与矩阵结果互校",
                 "PSASP 原生结果按映射导入后与独立计算逐项比较，两侧结果分开保存"])
    doc.heading("二、典型故障点手算过程", 1)
    for h in hand:
        doc.heading(f"{h['mode']}，母线 {h['bus']}", 2)
        for step in h["steps"]:
            doc.paragraph(step)
    doc.heading("三、与 PSASP 原生结果对比", 1)
    if comparison:
        missing = comparison.get("missing") or []
        problems = comparison.get("problems") or []
        # Older summaries marked only the matched subset, even when faults were missing.
        passed = (comparison.get("ok", True) and comparison["rows"] and not comparison["failed"]
                  and not missing and not problems)
        doc.paragraph("PSASP 原生结果对比通过。" if passed else "PSASP 原生结果对比未通过。", indent=True)
        doc.paragraph(f"允许偏差 {_f(comparison['tolerance'] * 100, 1)}%，已对比的数值中通过 {comparison['passed']} 项，"
                      f"未通过 {comparison['failed']} 项，最大相对偏差 {_f(comparison['max_rel_error'] * 100, 2)}%。", indent=True)
        doc.table(["运行方式", "故障位置", "类型", "量", "独立计算", "PSASP", "相对偏差", "结论"],
                  [[r["mode"], r["location"], r["type"], r["quantity"], _f(r["theory"], 4), _f(r["native"], 4),
                    f"{_f(r['rel_error'] * 100, 2)}%", _f(r["ok"])] for r in comparison["rows"]],
                  caption="独立计算与 PSASP 原生短路结果对比表",
                  align=["left", "left", "center", "center", "right", "right", "right", "center"])
        if comparison.get("not_applicable"):
            doc.paragraph("以下原表空白项在对应故障类型下不适用，未补零，未计入通过项。", indent=True)
            doc.table(["原行", "运行方式", "位置", "类型", "量", "原因"],
                      [[r.get("row"), r["mode"], r["location"], r["type"], r["quantity"], r["reason"]]
                       for r in comparison["not_applicable"]],
                      caption="不适用空白项说明表",
                      align=["right", "left", "left", "center", "center", "left"])
        if comparison.get("unchecked_theory_count"):
            doc.paragraph(f"本次仅核对导入表中的故障点，另有 {comparison['unchecked_theory_count']} 个独立计算点未抽查。", indent=True)
        if missing:
            doc.paragraph(f"未匹配的故障点共 {len(missing)} 个，未计入数值对比。", indent=True)
            doc.table(["运行方式", "故障位置", "类型"],
                      [[r.get("mode") or "未指定", r["location"], r["type"]] for r in missing],
                      caption="未匹配故障点清单",
                      align=["left", "left", "center"])
        if problems:
            doc.paragraph("复核发现以下问题。")
            doc.bullets(problems)
        if comparison.get("hints"):
            doc.paragraph("偏差可能来源：")
            doc.bullets(comparison["hints"])
    else:
        doc.paragraph("未提供 PSASP 原生短路结果，本报告只包含独立计算和手算互校。", indent=True)
    return doc.save(path)
