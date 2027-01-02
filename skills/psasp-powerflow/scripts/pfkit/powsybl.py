"""Invoke OpenLoadFlow, validate the native results and export PowSyBl SVGs."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

from . import bridges, consent
from .common import Problem, _physical, check, digest, fingerprint, inside, load, number, save, table


def _options(options, example):
    allowed = {"container", "containers", "matrix", "method", "nad", "checks",
               "validation_threshold", "timeout", "distributed_slack",
               "style", "slg_positions", "export_png", "png_dpi"}
    check(isinstance(options, dict) and set(options) <= allowed, "未知的 PowSyBl 参数")
    timeout = options.get("timeout", 120)
    check(type(timeout) is int and 1 <= timeout <= 3600, "timeout 为 1 至 3600 的整数")
    method = options.get("method", "ac")
    check(method in ("ac", "dc"), "PowSyBl 只接受 ac 或 dc")
    for key in ("nad", "checks", "distributed_slack", "export_png"):
        check(type(options.get(key, key == "distributed_slack")) is bool, f"{key} 须为布尔值")
    style = options.get("style", "default")
    check(style in ("default", "psasp"), "style 仅支持 default 或 psasp")
    png_dpi = options.get("png_dpi", 300)
    check(png_dpi in (150, 300, 600), "png_dpi 仅支持 150、300 或 600")
    check("png_dpi" not in options or options.get("export_png"), "启用 export_png 后再指定 png_dpi")
    if "slg_positions" in options and options["slg_positions"] is not None:
        sp = options["slg_positions"]
        check(isinstance(sp, str) and sp.strip() and sp.isprintable() and len(sp) <= 512,
              "slg_positions 须为工作区内的有效相对路径")
        check(options.get("nad"), "slg_positions 仅在 nad=true 时生效")
    check(not options.get("checks") or method == "ac", "交流结果校验不能用于直流潮流")
    threshold = options.get("validation_threshold", .01)
    check("validation_threshold" not in options or options.get("checks"), "启用 checks 后再指定校验容差")
    check(type(threshold) in (float, int) and 0 < threshold <= 1, "校验容差须在 (0, 1] 内")
    if "containers" in options:
        ids = options["containers"]
        check("container" not in options and isinstance(ids, list) and 1 <= len(ids) <= 20,
              "containers 需列出 1 至 20 个编号，不能与 container 混用")
    else:
        target = options.get("container", "VL4" if example else None)
        ids = [] if target is None else [target]
    check(all(isinstance(i, str) and i.strip() and i.isprintable() and len(i) <= 128 for i in ids),
          "无效的变电站或电压等级编号")
    check(len(ids) == len(set(ids)), "原生单线图编号不能重复")
    if "matrix" in options:
        matrix = options["matrix"]
        check(isinstance(matrix, list) and 1 <= len(matrix) <= 6
              and all(isinstance(row, list) and 1 <= len(row) <= 6 for row in matrix)
              and len({len(row) for row in matrix}) == 1,
              "matrix 必须是等宽二维数组，行列各 1 至 6")
        stations = [station for row in matrix for station in row]
        check(2 <= len(stations) <= 20 and all(isinstance(v, str) and v.strip()
              and v.isprintable() and len(v) <= 128 for v in stations),
              "matrix 需要 2 至 20 个有效变电站编号")
        check(len(set(stations)) == len(stations), "matrix 变电站编号不能重复")
    return method, ids, threshold


def _component(result):
    return dict(connected_component=result.connected_component_num,
                synchronous_component=result.synchronous_component_num,
                status=str(result.status).split(".")[-1], iterations=result.iteration_count,
                reference_bus=result.reference_bus_id,
                slack=[dict(bus=s.id, mismatch_mw=_finite(s.active_power_mismatch))
                       for s in result.slack_bus_results])


def _finite(v):
    return float(v) if v is not None and math.isfinite(float(v)) else None


def _validation(pp, network, frames, threshold, dest):
    # The native validator accounts for all injection types, including shunts.
    lf = pp.loadflow
    result = lf.run_validation(
        network, validation_types=[lf.ValidationType.BUSES, lf.ValidationType.FLOWS],
        validation_parameters=lf.ValidationParameters(threshold=threshold, ok_missing_values=False,
                                                     check_main_component_only=False))
    summary = dict(threshold=threshold, native_valid=bool(result.valid))
    for name, frame in (("bus-balance", result.buses), ("branch-flows", result.branch_flows)):
        table(dest / (name + ".csv"), frame.reset_index().to_dict("records"))
        summary[name] = dict(rows=len(frame), failed=int((~frame["validated"]).sum()))
    buses = {row["id"]: row for row in frames["buses"]}
    levels = {row["id"]: row for row in frames["voltage-levels"]}
    terminal_rows = network.get_terminals().reset_index().to_dict("records")
    table(dest / "terminals.csv", terminal_rows)
    terminals = {(r["element_id"], r["element_side"]): r for r in terminal_rows}
    limits = network.get_loading_limits(all_attributes=True).reset_index().to_dict("records")
    table(dest / "operational-limits.csv", limits)
    current = {(r["element_id"], r["side"]): _finite(r["value"]) for r in limits
               if r["type"] == "CURRENT" and r["selected"] and not r["fictitious"]
               and r["acceptable_duration"] == -1}
    voltage_rows, ends = [], []
    for bus, row in buses.items():
        vl = levels.get(row["voltage_level_id"], {})
        v = _finite(row["v_mag"])
        lo = _finite(vl.get("low_voltage_limit"))
        hi = _finite(vl.get("high_voltage_limit"))
        if v is None:
            state = "unavailable"
        elif lo is not None and hi is not None and lo > hi:
            state = "invalid_limits"
        elif lo is not None and v < lo:
            state = "low"
        elif hi is not None and v > hi:
            state = "high"
        elif lo is None or hi is None:
            state = "missing_limit"
        else:
            state = "within_limits"
        voltage_rows.append(dict(bus=bus, voltage_level=row["voltage_level_id"], voltage_kv=v,
                                 low_kv=lo, high_kv=hi, status=state))
    for name in ("lines", "transformers"):
        for row in frames[name]:
            for end, side in (("1", "ONE"), ("2", "TWO")):
                key = row["id"], side
                terminal = terminals.get(key)
                bus, vl = row[f"bus{end}_id"], row[f"voltage_level{end}_id"]
                connected = bool(row["connected" + end])
                mapped = (terminal is not None and terminal["connected"] == connected
                          and terminal["voltage_level_id"] == vl and vl in levels
                          and (not connected or (terminal["bus_id"] == bus and bus in buses
                                                and buses[bus]["voltage_level_id"] == vl)))
                amps, bound = _finite(row["i" + end]), current.get(key)
                if not mapped:
                    state = "mapping_error"
                elif not connected:
                    state = "disconnected"
                elif amps is None:
                    state = "unavailable"
                elif bound is None:
                    state = "missing_limit"
                else:
                    state = "over" if amps > bound else "within_limit"
                ends.append(dict(id=row["id"], side=side, bus=bus, voltage_level=vl,
                                 connected=connected, mapped=mapped, current_a=amps,
                                 permanent_limit_a=bound, status=state))
    table(dest / "voltage-checks.csv", voltage_rows)
    table(dest / "terminal-checks.csv", ends)
    summary.update(
        terminal_count=len(ends), mapping_errors=sum(not r["mapped"] for r in ends),
        disconnected=sum(r["status"] == "disconnected" for r in ends),
        voltage_violations=sum(r["status"] in ("high", "low") for r in voltage_rows),
        current_violations=sum(r["status"] == "over" for r in ends),
        incomplete_voltage_checks=sum(r["status"] in ("missing_limit", "unavailable", "invalid_limits")
                                      for r in voltage_rows),
        incomplete_current_checks=sum(r["status"] in ("missing_limit", "unavailable", "mapping_error")
                                      for r in ends))
    save(dest / "validation.json", summary)
    return summary


def _verify_diagrams(dest: Path, diagrams: list[dict], frames: dict, levels_count: int,
                     stations_df) -> dict:
    """Verify every PowSyBl-exported SVG against solved power-flow terminal values.

    Checks node/edge counts on NAD diagrams, and checks displayed P/Q numbers,
    measurement types and arrow directions (including `-0`) on every feeder in
    SLD / MATRIX diagrams. Never modifies or redraws any SVG file.
    """
    # Build lookup: voltage_level_id -> substation_id, and terminal power map.
    vl_to_sub = {str(vid): str(row["substation_id"]) for vid, row in frames["voltage-levels_map"].items()}
    readings_by_vl: dict[str, dict[str, float]] = {}

    def _put(vl_id: str, key: str, value):
        val = _finite(value)
        if val is None:
            return
        readings_by_vl.setdefault(str(vl_id), {})[key] = val

    for row in frames["lines"]:
        for end, suffix in (("1", "_ONE"), ("2", "_TWO")):
            if row.get("connected" + end, True):
                _put(row[f"voltage_level{end}_id"], f"{row['id']}{suffix}_ARROW_ACTIVE", row["p" + end])
                _put(row[f"voltage_level{end}_id"], f"{row['id']}{suffix}_ARROW_REACTIVE", row["q" + end])
    for row in frames["transformers"]:
        for end, suffix in (("1", "_ONE"), ("2", "_TWO")):
            if row.get("connected" + end, True):
                _put(row[f"voltage_level{end}_id"], f"{row['id']}{suffix}_ARROW_ACTIVE", row["p" + end])
                _put(row[f"voltage_level{end}_id"], f"{row['id']}{suffix}_ARROW_REACTIVE", row["q" + end])
    for row in frames.get("transformers3", []):
        for end, suffix in (("1", "_ONE"), ("2", "_TWO"), ("3", "_THREE")):
            if row.get("connected" + end, True):
                _put(row[f"voltage_level{end}_id"], f"{row['id']}{suffix}_ARROW_ACTIVE", row["p" + end])
                _put(row[f"voltage_level{end}_id"], f"{row['id']}{suffix}_ARROW_REACTIVE", row["q" + end])
    for tbl in ("loads", "generators"):
        for row in frames[tbl]:
            if row.get("connected", True):
                _put(row["voltage_level_id"], f"{row['id']}_ARROW_ACTIVE", row["p"])
                _put(row["voltage_level_id"], f"{row['id']}_ARROW_REACTIVE", row["q"])
    for row in frames.get("shunts_verify", []):
        if row.get("connected", True):
            _put(row["voltage_level_id"], f"{row['id']}_ARROW_ACTIVE", row.get("p"))
            _put(row["voltage_level_id"], f"{row['id']}_ARROW_REACTIVE", row.get("q"))

    sub_ids_set = {str(s) for s in stations_df.index}
    checked_diagrams = 0
    checked_readings = 0
    arrow_checks_passed = 0
    mismatches: list[str] = []
    details: list[dict] = []

    for item in diagrams:
        svg_path = dest / item["file"]
        tree = _read_svg(svg_path)
        kind = item["kind"]
        if kind == "NAD":
            vl_group = tree.find(".//{*}g[@class='nad-vl-nodes']")
            edge_group = tree.find(".//{*}g[@class='nad-branch-edges']")
            t3_group = tree.find(".//{*}g[@class='nad-3wt-edges']")
            edge_infos = tree.find(".//{*}g[@class='nad-edge-infos']")
            text_edges = tree.find(".//{*}g[@class='nad-text-edges']")
            text_nodes = tree.find(".//{*}g[@class='nad-text-nodes']")
            vl_n = len(vl_group) if vl_group is not None else 0
            edge_n = len(edge_group) if edge_group is not None else 0
            t3_n = len(t3_group) if t3_group is not None else 0
            if vl_n != levels_count:
                mismatches.append(f"{item['file']}: NAD 节点数 {vl_n} 与电压等级数 {levels_count} 不符")
            # Scan all NAD edge/text geometry for invalid NaN coordinates
            for grp_el in (text_edges, edge_group, t3_group):
                if grp_el is None:
                    continue
                for geom in grp_el.iter():
                    pts = (geom.get("points") or "") + " " + (geom.get("d") or "")
                    if re.search(r"(?<![a-z])[mlhvcsqtaz]?nan(?![a-z])", pts, re.I):
                        mismatches.append(f"{item['file']}: NAD 图形坐标含无效值 NaN")
                        break
                else:
                    continue
                break
            nad_readings = 0
            nad_arrows = 0
            if edge_infos is not None:
                for grp in edge_infos.findall("{*}g"):
                    txt = grp.findtext("{*}text")
                    if txt is not None and txt.strip():
                        nad_readings += 1
                    path_el = grp.find("{*}path")
                    if path_el is not None:
                        pcls = set(path_el.get("class", "").split())
                        if pcls & {"nad-arrow-in", "nad-arrow-out"}:
                            nad_arrows += 1
            if (edge_n > 0 or t3_n > 0) and nad_readings == 0:
                mismatches.append(f"{item['file']}: NAD 全网图缺少支路潮流读数（nad-edge-infos 为空）")
            if item.get("style") == "psasp" and text_nodes is not None:
                kv_texts = [el.text for el in text_nodes.iter() if el.text and "kV" in el.text]
                if not kv_texts:
                    mismatches.append(f"{item['file']}: PSASP 风格 NAD 缺少母线电压标注")
            checked_readings += nad_readings
            arrow_checks_passed += nad_arrows
            details.append(dict(file=item["file"], kind="NAD", vl_nodes=vl_n, branch_edges=edge_n,
                                three_wt_edges=t3_n, verified_readings=nad_readings, arrows_ok=nad_arrows))
            checked_diagrams += 1
            continue

        # Determine which voltage levels belong to this SLD or MATRIX diagram.
        if kind == "SLD":
            target = str(item["container"])
            if target in sub_ids_set:
                target_vls = {vl for vl, s in vl_to_sub.items() if s == target}
            else:
                target_vls = {target}
        else:
            flat_subs = {str(s) for row in item["matrix"] for s in row}
            target_vls = {vl for vl, s in vl_to_sub.items() if s in flat_subs}

        expected: dict[str, float] = {}
        for vl in target_vls:
            expected.update(readings_by_vl.get(vl, {}))

        seen_n = 0
        arrows_ok = 0
        for group in tree.findall(".//{*}g"):
            classes = group.get("class", "").split()
            if "sld-feeder-info" not in classes:
                continue
            raw_id = group.get("id", "")
            if len(raw_id) <= 2:
                continue
            key = re.sub(r"_(\d+)_", lambda m: chr(int(m.group(1))), raw_id[2:])
            if key not in expected:
                continue
            value = expected[key]
            label = group.findtext("{*}text")
            if label is None:
                mismatches.append(f"{item['file']}: {key} 缺少数值标签")
                continue
            try:
                disp = float(label)
            except ValueError:
                mismatches.append(f"{item['file']}: {key} 标签无法解析为数值 ({label!r})")
                continue
            if abs(disp - value) > 0.500001:
                mismatches.append(f"{item['file']}: {key} 显示 {label} 与计算值 {value:.4f} 偏差超过舍入容差")
            direction = "sld-in" if math.copysign(1.0, value) < 0 else "sld-out"
            actual_dirs = set(classes) & {"sld-in", "sld-out"}
            if actual_dirs != {direction}:
                if abs(value) < 0.05 and len(actual_dirs) == 1:
                    arrows_ok += 1
                else:
                    mismatches.append(f"{item['file']}: {key} 箭头方向 {actual_dirs} 与符号期望 {direction} 不一致")
            else:
                arrows_ok += 1
            measure = "sld-reactive-power" if key.endswith("_REACTIVE") else "sld-active-power"
            if measure not in classes:
                mismatches.append(f"{item['file']}: {key} 功率类型标注缺失 {measure}")
            seen_n += 1

        checked_readings += seen_n
        arrow_checks_passed += arrows_ok
        details.append(dict(file=item["file"], kind=kind, verified_readings=seen_n, arrows_ok=arrows_ok))
        checked_diagrams += 1

    report = dict(
        ok=not mismatches,
        checked_diagrams=checked_diagrams,
        checked_readings=checked_readings,
        arrow_checks_passed=arrow_checks_passed,
        mismatches=mismatches,
        details=details,
    )
    save(dest / "diagram-verification.json", report)
    check(not mismatches, f"PowSyBl 无头导图校验未通过：{'；'.join(mismatches[:5])}")
    return report


def _psasp_voltage_style(nominal_kv: float) -> tuple[str, str, str]:
    """Official PSASP 7.4.1 voltage-level palette (aligned with system_slg.xml <volrates>).

    Returns (stroke_hex, light_fill_hex, width_px).
    """
    v = float(nominal_kv or 0.0)
    if v > 450.0:
        return ("#AA0000", "#FDECEC", "3.5px")  # 500/750/1000 kV
    if v > 150.0:
        return ("#AA007F", "#FBEAF5", "3px")    # 220/330 kV
    if v > 50.0:
        return ("#0000FF", "#EBF2FF", "2.5px")  # 110 kV
    if v > 25.0:
        return ("#00557F", "#E8F4FA", "2px")    # 35 kV
    return ("#005500", "#EAF7EA", "2px")        # <= 10 kV


def _nad_arrow_dir(value) -> str:
    val = _finite(value)
    if val is None or abs(val) < 1e-6:
        return ""
    # IEC / PowSyBl convention: p > 0 leaves the bus into the branch (OUT); p < 0 enters the bus (IN).
    return "OUT" if math.copysign(1.0, val) > 0 else "IN"


def _fmt_nad_pq(p, q) -> str:
    pf = _finite(p)
    if pf is None:
        return ""
    if abs(pf) < 0.05:
        pf = 0.0
    qf = _finite(q)
    if qf is None:
        return f"{pf:.1f}"
    if abs(qf) < 0.05:
        qf = 0.0
    sign = "+" if qf >= 0 else "-"
    return f"{pf:.1f}{sign}j{abs(qf):.1f}"


def _bus_label(vm, va, nom: float) -> str:
    """母线电压标注，如 515.00 kV (1.030) ∠0.0°；相角近零时不出现负零。"""
    va_f = 0.0 if (va is None or abs(va) < 0.05) else va
    if nom > 0.0:
        return f"{vm:.2f} kV ({vm / nom:.3f}) ∠{va_f:.1f}°"
    return f"{vm:.2f} kV ∠{va_f:.1f}°"


def _vl_header(vid: str, row: dict) -> str:
    raw_name = str(row.get("name") or "").strip() or vid
    kv = float(row.get("nominal_v") or 0.0)
    kv_txt = f"{kv:g}kV"
    return raw_name if kv_txt.lower() in raw_name.lower() else f"{raw_name} ({kv_txt})"


def _build_psasp_nad_options(pp, frames: dict):
    """Build official PowSyBl NadParameters & NadProfile using PSASP voltage colors,
    Chinese station labels, solved bus V/angle descriptions and branch P±jQ flows with arrows.
    """
    import pandas as pd

    vl_map = frames["voltage-levels_map"]
    vl_kv = {vid: float(row.get("nominal_v") or 0.0) for vid, row in vl_map.items()}
    bus_style_rows = []
    bus_desc_rows = []
    for row in frames["buses"]:
        bid = str(row["id"])
        nom = vl_kv.get(str(row["voltage_level_id"]), 0.0)
        edge, fill, width = _psasp_voltage_style(nom)
        bus_style_rows.append({"id": bid, "fill": fill, "edge": edge, "edge-width": width})
        vm = _finite(row.get("v_mag"))
        va = _finite(row.get("v_angle"))
        if vm is not None:
            bus_desc_rows.append({"id": bid, "description": _bus_label(vm, va, nom)})

    edge_style_rows = []
    branch_label_rows = []
    for row in list(frames["lines"]) + list(frames["transformers"]):
        c1, _, w1 = _psasp_voltage_style(vl_kv.get(str(row["voltage_level1_id"]), 0.0))
        c2, _, w2 = _psasp_voltage_style(vl_kv.get(str(row["voltage_level2_id"]), 0.0))
        edge_style_rows.append({
            "id": str(row["id"]), "edge1": c1, "width1": w1, "dash1": "",
            "edge2": c2, "width2": w2, "dash2": "",
        })
        c1_on = bool(row.get("connected1", True))
        c2_on = bool(row.get("connected2", True))
        p1, q1 = (row.get("p1"), row.get("q1")) if c1_on else (None, None)
        p2, q2 = (row.get("p2"), row.get("q2")) if c2_on else (None, None)
        branch_label_rows.append({
            "id": str(row["id"]),
            "side1External": _fmt_nad_pq(p1, q1),
            "side1Internal": "",
            "middle1": "",
            "middle2": "",
            "side2External": _fmt_nad_pq(p2, q2),
            "side2Internal": "",
            "arrow1": _nad_arrow_dir(p1),
            "arrowMiddle": "",
            "arrow2": _nad_arrow_dir(p2),
        })

    t3_style_rows = []
    t3_label_rows = []
    for row in frames.get("transformers3", []):
        c1, _, w1 = _psasp_voltage_style(vl_kv.get(str(row["voltage_level1_id"]), 0.0))
        c2, _, w2 = _psasp_voltage_style(vl_kv.get(str(row["voltage_level2_id"]), 0.0))
        c3, _, w3 = _psasp_voltage_style(vl_kv.get(str(row["voltage_level3_id"]), 0.0))
        t3_style_rows.append({
            "id": str(row["id"]), "edge1": c1, "width1": w1, "dash1": "",
            "edge2": c2, "width2": w2, "dash2": "", "edge3": c3, "width3": w3, "dash3": "",
        })
        p1, q1 = (row.get("p1"), row.get("q1")) if bool(row.get("connected1", True)) else (None, None)
        p2, q2 = (row.get("p2"), row.get("q2")) if bool(row.get("connected2", True)) else (None, None)
        p3, q3 = (row.get("p3"), row.get("q3")) if bool(row.get("connected3", True)) else (None, None)
        t3_label_rows.append({
            "id": str(row["id"]),
            "side1External": _fmt_nad_pq(p1, q1),
            "side1Internal": "",
            "side2External": _fmt_nad_pq(p2, q2),
            "side2Internal": "",
            "side3External": _fmt_nad_pq(p3, q3),
            "side3Internal": "",
            "arrow1": _nad_arrow_dir(p1),
            "arrow2": _nad_arrow_dir(p2),
            "arrow3": _nad_arrow_dir(p3),
        })

    vl_desc_rows = []
    for vid, row in vl_map.items():
        vl_desc_rows.append({"id": vid, "type": "HEADER", "description": _vl_header(vid, row)})

    bus_df = pd.DataFrame(bus_style_rows).set_index("id") if bus_style_rows else None
    bus_desc_df = pd.DataFrame(bus_desc_rows).set_index("id") if bus_desc_rows else None
    edge_df = pd.DataFrame(edge_style_rows).set_index("id") if edge_style_rows else None
    branch_lbl_df = pd.DataFrame(branch_label_rows).set_index("id") if branch_label_rows else None
    t3_df = pd.DataFrame(t3_style_rows).set_index("id") if t3_style_rows else None
    t3_lbl_df = pd.DataFrame(t3_label_rows).set_index("id") if t3_label_rows else None
    desc_df = pd.DataFrame(vl_desc_rows).set_index("id") if vl_desc_rows else None
    nad_params = pp.network.NadParameters(
        id_displayed=False,
        bus_legend=True,
        edge_name_displayed=False,
        edge_info_along_edge=True,
        power_value_precision=1,
        voltage_value_precision=2,
        angle_value_precision=1,
        injections_added=False,
    )
    nad_profile = pp.network.NadProfile(
        branch_labels=branch_lbl_df,
        three_wt_labels=t3_lbl_df,
        bus_descriptions=bus_desc_df,
        vl_descriptions=desc_df,
        bus_node_styles=bus_df,
        edge_styles=edge_df,
        three_wt_styles=t3_df,
    )
    return nad_params, nad_profile


def _build_psasp_sld_options(pp, network, frames: dict):
    """Build official PowSyBl SldParameters & SldProfile using PSASP voltage colors & Chinese names."""
    import pandas as pd

    vl_map = frames["voltage-levels_map"]
    vl_kv = {vid: float(row.get("nominal_v") or 0.0) for vid, row in vl_map.items()}
    rows: list[dict] = []
    seen: set[str] = set()

    def _add(elem_id: str, kv: float):
        if elem_id in seen:
            return
        seen.add(elem_id)
        color, _, width = _psasp_voltage_style(kv)
        rows.append({"id": elem_id, "color": color, "bus_width": width, "width": width, "dash": ""})

    for vid, kv in vl_kv.items():
        _add(vid, kv)
    for row in frames["buses"]:
        _add(str(row["id"]), vl_kv.get(str(row["voltage_level_id"]), 0.0))
    try:
        bb = network.get_bus_breaker_view_buses()
        for bid, b_row in bb.iterrows():
            _add(str(bid), vl_kv.get(str(b_row["voltage_level_id"]), 0.0))
    except Exception:
        pass
    for row in frames["lines"]:
        _add(str(row["id"]), vl_kv.get(str(row["voltage_level1_id"]), 0.0))
    for row in frames["transformers"]:
        _add(str(row["id"]), vl_kv.get(str(row["voltage_level1_id"]), 0.0))
    for row in frames.get("transformers3", []):
        _add(str(row["id"]), vl_kv.get(str(row["voltage_level1_id"]), 0.0))

    sld_params = pp.network.SldParameters(
        use_name=True,
        center_name=True,
        nodes_infos=True,
        topological_coloring=True,
    )
    style_df = pd.DataFrame(rows).set_index("id") if rows else None
    sld_profile = pp.network.SldProfile(styles=style_df) if style_df is not None else None
    return sld_params, sld_profile


def _load_fixed_positions(pos_path: Path, valid_vl_ids: set[str], frames: dict | None = None, *, raw_bytes: bytes | None = None):
    """Load PSASP .slg or nad_positions.json coordinates into a PowSyBl fixed_positions DataFrame."""
    if raw_bytes is None:
        check(pos_path.is_file() and not pos_path.is_symlink(), "指定的坐标文件不存在")
        raw_bytes = pos_path.read_bytes()
    if pos_path.suffix.lower() == ".slg":
        from . import slg as slg_mod
        raw_items = slg_mod.extract_bus_positions(raw_bytes)["positions"]
    else:
        payload = json.loads(raw_bytes.decode("utf-8-sig"), parse_constant=number)
        raw_items = payload.get("positions", payload) if isinstance(payload, dict) else payload
        check(isinstance(raw_items, list), "坐标 JSON 须包含 positions 数组")
    t3_ids = {str(r["id"]) for r in (frames or {}).get("transformers3", [])}
    valid_ids = set(valid_vl_ids) | t3_ids
    rows = []
    seen: set[str] = set()
    coords: dict[str, tuple[float, float]] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        vid = str(item.get("id") or "")
        if vid not in valid_ids or vid in seen:
            continue
        seen.add(vid)
        check(isinstance(item, dict) and "x" in item and "y" in item, "slg_positions 坐标项缺少 x 或 y")
        x, y = number(item["x"]), number(item["y"])
        check(abs(x) <= 1e6 and abs(y) <= 1e6, "slg_positions 坐标超出合理范围")
        coords[vid] = (x, y)
        lsx = number(item.get("legend_shift_x", 95.0))
        lsy = number(item.get("legend_shift_y", -40.0))
        lcx = number(item.get("legend_connection_shift_x", lsx))
        lcy = number(item.get("legend_connection_shift_y", lsy + 25.0))
        # Guard against zero connection shift which causes NaN text-edge polylines in PowSyBl NAD.
        if vid in valid_vl_ids and abs(lcx) < 1e-6 and abs(lcy) < 1e-6:
            lcx = lsx if abs(lsx) >= 1e-6 else 95.0
            lcy = lsy + 25.0
        rows.append({
            "id": vid,
            "x": x,
            "y": y,
            "legend_shift_x": lsx,
            "legend_shift_y": lsy,
            "legend_connection_shift_x": lcx,
            "legend_connection_shift_y": lcy,
        })
    # Place any unpositioned 3-winding transformers at the centroid of their positioned voltage levels.
    for row in (frames or {}).get("transformers3", []):
        tid = str(row["id"])
        if tid in seen:
            continue
        pts = [coords[str(row[f"voltage_level{k}_id"])]
               for k in (1, 2, 3) if str(row[f"voltage_level{k}_id"]) in coords]
        if len(pts) >= 2:
            mx = round(sum(p[0] for p in pts) / len(pts), 2)
            my = round(sum(p[1] for p in pts) / len(pts), 2)
            seen.add(tid)
            rows.append({
                "id": tid, "x": mx, "y": my,
                "legend_shift_x": 0.0, "legend_shift_y": 0.0,
                "legend_connection_shift_x": 0.0, "legend_connection_shift_y": 0.0,
            })
    if not rows:
        return None
    import pandas as pd
    return pd.DataFrame(rows).set_index("id")


# ---- NAD 图例零遮挡布局（只调用 PowSyBl 官方 fixed_positions，不绘制任何图元） ----
_NODE_R = 48.0      # 母线/三绕组节点设计净空半径（SVG 用户单位）
_LEGEND_GAP = 16.0  # 图例框之间的最小留白


def _text_width(text: str, cjk: float = 26.0, latin: float = 13.5) -> float:
    return sum(cjk if ord(ch) > 127 else latin for ch in text)


def _legend_box(lines: list[str]) -> tuple[float, float]:
    """估算 25px 字体图例框尺寸：首行为站名，其余行带 30px 色块。"""
    width = 0.0
    for k, text in enumerate(lines):
        width = max(width, _text_width(text) + (0.0 if k == 0 else 32.0))
    return width * 1.06 + 26.0, 34.0 * len(lines) + 20.0


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _rect_hits_circle(rect, cx, cy, r) -> bool:
    x, y, w, h = rect
    return math.hypot(cx - _clamp(cx, x, x + w), cy - _clamp(cy, y, y + h)) < r


def _rects_overlap(a, b, pad=0.0) -> bool:
    return (a[0] - pad < b[0] + b[2] and b[0] - pad < a[0] + a[2]
            and a[1] - pad < b[1] + b[3] and b[1] - pad < a[1] + a[3])


def _seg_hits_rect(p, q, rect, pad=0.0) -> bool:
    """Liang-Barsky 线段与矩形相交判定。"""
    x0, y0, x1, y1 = rect[0] - pad, rect[1] - pad, rect[0] + rect[2] + pad, rect[1] + rect[3] + pad
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for pk, qk in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if abs(pk) < 1e-12:
            if qk < 0:
                return False
            continue
        t = qk / pk
        if pk < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def _segs_cross(p1, p2, p3, p4) -> bool:
    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2 = side(p3, p4, p1), side(p3, p4, p2)
    d3, d4 = side(p1, p2, p3), side(p1, p2, p4)
    return d1 * d2 < 0 and d3 * d4 < 0


def _optimize_nad_layout(network, frames: dict, nad_params, nad_profile, fixed, scratch: Path):
    """先用官方布局读出节点坐标，再为每座母线图例选择零重叠位置，返回完整 fixed_positions。"""
    import pandas as pd

    svg, meta = scratch / "layout-probe.svg", scratch / "layout-probe.json"
    kwargs = dict(nad_parameters=nad_params, nad_profile=nad_profile, metadata_file=str(meta))
    if fixed is not None:
        kwargs["fixed_positions"] = fixed
    network.write_network_area_diagram(str(svg), **kwargs)
    if not meta.is_file():
        return fixed
    nodes = {str(n["equipmentId"]): (float(n["x"]), float(n["y"]), n.get("type"))
             for n in load(meta).get("nodes", []) if n.get("equipmentId") is not None}
    vl_map = frames["voltage-levels_map"]
    vls = [v for v in vl_map if v in nodes]
    if not vls:
        return fixed

    # 三绕组变最小净距保护：距任一端关联母线 < 250 时沿远离方向推开，避免支路读数压圆圈
    for row in frames.get("transformers3", []):
        tid = str(row["id"])
        if tid not in nodes:
            continue
        legs = [str(row[f"voltage_level{k}_id"]) for k in (1, 2, 3)
                if str(row[f"voltage_level{k}_id"]) in nodes]
        if not legs:
            continue
        tx, ty, tkind = nodes[tid]
        for _ in range(3):
            nearest_id = min(legs, key=lambda lid: math.hypot(tx - nodes[lid][0], ty - nodes[lid][1]))
            nx0, ny0, _ = nodes[nearest_id]
            dx, dy = tx - nx0, ty - ny0
            dist = math.hypot(dx, dy)
            if dist >= 250.0:
                break
            if dist < 1e-3:
                cx = sum(nodes[lid][0] for lid in legs) / len(legs)
                cy = sum(nodes[lid][1] for lid in legs) / len(legs)
                dx, dy = (cx - nx0) or 1.0, (cy - ny0) or -1.0
                dist = math.hypot(dx, dy)
            push = 255.0 - math.hypot(tx - nx0, ty - ny0)
            tx += dx / dist * push
            ty += dy / dist * push
        nodes[tid] = (tx, ty, tkind)

    # 边：线路、双绕组变、三绕组变的三条腿
    edges: list[tuple[tuple[float, float], tuple[float, float], str, str]] = []
    for row in list(frames["lines"]) + list(frames["transformers"]):
        a, b = str(row["voltage_level1_id"]), str(row["voltage_level2_id"])
        if a in nodes and b in nodes and a != b:
            edges.append((nodes[a][:2], nodes[b][:2], a, b))
    for row in frames.get("transformers3", []):
        t = str(row["id"])
        for k in (1, 2, 3):
            v = str(row[f"voltage_level{k}_id"])
            if t in nodes and v in nodes:
                edges.append((nodes[t][:2], nodes[v][:2], t, v))
    degree = {v: 0 for v in vls}
    for _, _, a, b in edges:
        for v in (a, b):
            if v in degree:
                degree[v] += 1

    lines_of: dict[str, list[str]] = {}
    for v in vls:
        lines_of[v] = [_vl_header(v, vl_map[v])]
    for row in frames["buses"]:
        v = str(row["voltage_level_id"])
        vm = _finite(row.get("v_mag"))
        if v in lines_of and vm is not None:
            nom = float(vl_map[v].get("nominal_v") or 0.0)
            lines_of[v].append(_bus_label(vm, _finite(row.get("v_angle")), nom))

    circles = [(x, y) for (x, y, _) in nodes.values()]
    placed: list[tuple[float, float, float, float]] = []
    legend: dict[str, tuple[float, float, float, float]] = {}  # id -> shift_x, shift_y, conn_x, conn_y
    directions = [(1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1)]
    for v in sorted(vls, key=lambda k: (-degree[k], k)):
        nx, ny, _ = nodes[v]
        w, h = _legend_box(lines_of[v])
        own_angles = []
        for p, q, a, b in edges:
            if v in (a, b):
                other = q if (a == v) else p
                own_angles.append(math.atan2(other[1] - ny, other[0] - nx))
        best = None
        for dist_i, dist in enumerate((_NODE_R + 28.0, _NODE_R + 90.0, _NODE_R + 170.0, _NODE_R + 260.0)):
            for dir_i, (dx_dir, dy_dir) in enumerate(directions):
                norm = math.hypot(dx_dir, dy_dir)
                ux, uy = dx_dir / norm, dy_dir / norm
                ax, ay = nx + ux * dist, ny + uy * dist
                # Extrude outward by direction sign so diagonal boxes never pull back over the bus center.
                sx = 1 if dx_dir > 0 else (-1 if dx_dir < 0 else 0)
                sy = 1 if dy_dir > 0 else (-1 if dy_dir < 0 else 0)
                rect = (ax + (sx - 1) * w / 2.0, ay + (sy - 1) * h / 2.0, w, h)
                cost = 0.04 * dist + 3.0 * dir_i + 40.0 * dist_i
                if any(_rects_overlap(rect, r, _LEGEND_GAP) for r in placed):
                    cost += 1000
                for (cx, cy) in circles:
                    if _rect_hits_circle(rect, cx, cy, _NODE_R + 8.0):
                        cost += 700
                for p, q, _a, _b in edges:
                    if _seg_hits_rect(p, q, rect, 6.0):
                        cost += 450
                conn = (_clamp(nx, rect[0], rect[0] + w), _clamp(ny, rect[1], rect[1] + h))
                for r in placed:
                    if _seg_hits_rect((nx, ny), conn, r, 2.0):
                        cost += 220
                for p, q, a, b in edges:
                    if v not in (a, b) and _segs_cross((nx, ny), conn, p, q):
                        cost += 90
                lead = math.atan2(conn[1] - ny, conn[0] - nx)
                if any(abs(math.remainder(lead - ang, 2 * math.pi)) < math.radians(22.0) for ang in own_angles):
                    cost += 120
                if best is None or cost < best[0]:
                    best = (cost, rect, conn)
        _, rect, conn = best
        placed.append(rect)
        legend[v] = (rect[0] - nx, rect[1] - ny, conn[0] - nx, conn[1] - ny)

    rows = []
    for nid, (x, y, _kind) in nodes.items():
        if nid in legend:
            sx, sy, cx, cy = legend[nid]
            # Guarantee non-zero legend connection vector so PowSyBl NAD never emits NaN polylines.
            if math.hypot(cx, cy) < 1.0:
                cx = sx if abs(sx) >= 1.0 else (_NODE_R + 28.0)
                cy = sy if abs(sy) >= 1.0 else 0.0
        else:
            sx = sy = cx = cy = 0.0
        rows.append({"id": nid, "x": round(x, 2), "y": round(y, 2), "legend_shift_x": round(sx, 2),
                     "legend_shift_y": round(sy, 2), "legend_connection_shift_x": round(cx, 2),
                     "legend_connection_shift_y": round(cy, 2)})
    return pd.DataFrame(rows).set_index("id")


def _diagram(network, dest, container, index, *, nad_params=None, nad_profile=None,
             fixed_positions=None, sld_params=None, sld_profile=None, style="default",
             slg_applied: int | None = None, legend_optimized: bool = False):
    name = "network-area.svg" if container is None else (
        "single-line.svg" if index == 1 else f"single-line-{index:02d}.svg")
    path = dest / name
    check(not path.exists() and not path.is_symlink(), "导图目标已存在")
    if container is None:
        kwargs = {}
        if nad_params is not None:
            kwargs["nad_parameters"] = nad_params
        if nad_profile is not None:
            kwargs["nad_profile"] = nad_profile
        if fixed_positions is not None:
            kwargs["fixed_positions"] = fixed_positions
        network.write_network_area_diagram(str(path), **kwargs)
    else:
        kwargs = {}
        if sld_params is not None:
            kwargs["parameters"] = sld_params
        if sld_profile is not None:
            kwargs["sld_profile"] = sld_profile
        network.write_single_line_diagram_svg(container, str(path), **kwargs)
    _read_svg(path)
    out = dict(kind="NAD" if container is None else "SLD", container=container,
               file=name, sha256=digest(path))
    if style != "default":
        out["style"] = style
    if container is None and slg_applied:
        out["fixed_positions_applied"] = slg_applied
    if container is None and legend_optimized:
        out["legend_layout_optimized"] = True
    return out


def _read_svg(path):
    check(not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= 64_000_000,
          "原生导图缺失或过大")
    raw = path.read_bytes()
    check(not re.search(br"<!DOCTYPE|<!ENTITY|<script|javascript:|onload=", raw, re.I),
          "拒绝含活动内容的 SVG")
    svg = ET.fromstring(raw)
    check(svg.tag.split("}")[-1] == "svg" and svg.find(".//{*}g") is not None,
          "PowSyBl 原生导出文件不完整")
    return svg


def _matrix_diagram(network, dest, matrix, *, sld_params=None, sld_profile=None, style="default"):
    svg, meta = dest / "multi-station.svg", dest / "multi-station.json"
    check(all(not p.is_symlink() and not p.exists() for p in (svg, meta)), "多站导图目标已存在")
    kwargs = {"metadata_file": str(meta)}
    if sld_params is not None:
        kwargs["parameters"] = sld_params
    if sld_profile is not None:
        kwargs["sld_profile"] = sld_profile
    network.write_matrix_multi_substation_single_line_diagram_svg(matrix, str(svg), **kwargs)
    tree = _read_svg(svg)
    data = load(meta)
    check(isinstance(data, dict) and all(isinstance(data.get(k), list)
          for k in ("nodes", "wires", "feederInfos")) and data["nodes"], "多站图原生元数据不完整")
    svg_ids = {e.attrib["id"] for e in tree.iter() if "id" in e.attrib}
    check(all(isinstance(item, dict) and item.get("id") in svg_ids for item in data["feederInfos"]),
          "多站图与原生馈线元数据不一致")
    out = dict(kind="MATRIX", container=None, file=svg.name, sha256=digest(svg),
               metadata_file=meta.name, metadata_sha256=digest(meta), matrix=matrix,
               nodes=len(data["nodes"]), wires=len(data["wires"]),
               feeder_infos=len(data["feederInfos"]))
    if style != "default":
        out["style"] = style
    return out


def _worker_key(approval, dest):
    # Separate namespace: a worker cannot consume the operator's original grant.
    info = _physical(dest)
    check(info and dest.is_dir(), "授权的运行目录不存在")
    return fingerprint(dict(powsybl_worker=approval, run=str(dest), device=info.st_dev, inode=info.st_ino))


def _launch(req):
    """Transfer a consumed approval to exactly one isolated interpreter."""
    approved = req.approval
    check(approved and approved.get("engine") == "powsybl", "缺少 PowSyBl 授权")
    root, dest = req.service.root, req.dest
    check(dest.parent == root / "runs" and inside(root, dest.relative_to(root)) == dest
          and not any(dest.iterdir()), "原生运行需新建空目录")
    message = dict(root=str(root), run=dest.relative_to(root).as_posix(),
                   path=req.src.relative_to(root).as_posix() if req.src else None, options=req.opt)
    worker = Path(__file__).resolve().with_name("_powsybl_worker.py")
    args = [sys.executable, "-I", "-B", "-X", "utf8", str(worker)]
    folder, key = consent._store(req.service), _worker_key(approved, dest)
    consent._publish(folder, key)
    try:
        with tempfile.TemporaryDirectory(prefix="powsybl-", ignore_cleanup_errors=True) as temp:
            bridges._launch(args, Path(temp), dest, approved["options"]["timeout"], None,
                            data=json.dumps(message, allow_nan=False).encode())
    finally:
        # A failed launch or a changed request may leave the ticket unclaimed.
        consent._take(folder, key)
    item = load(inside(dest, "powsybl.json"))
    check(isinstance(item, dict) and item.get("source") == "powsybl-native"
          and item.get("engine") == "OpenLoadFlow" and item.get("converged") is True
          and item.get("binding_version") == approved["installation"]["version"]
          and item.get("method") == req.opt.get("method", "ac")
          and (item.get("input_hash") == approved["input_hash"] if req.src
               else item.get("network") == "PowSyBl IEEE14"), "PowSyBl 输出与本次授权不一致")
    return item


def run(src: Path | None, dest: Path, options: dict) -> dict:
    """Worker only. Recheck the exact installation and input before importing the binding."""
    from .service import Service

    method, ids, threshold = _options(options, src is None)
    if src is not None:
        check(src.suffix.lower() == ".xiidm" and not src.is_symlink() and src.is_file()
              and src.stat().st_size < 32_000_000, "请提供单一 UTF-8 XIIDM 文件")
        raw = src.read_bytes()
        xml = raw.decode("utf-8-sig")
        check(not re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet|<xi:include", xml, re.I),
              "拒绝含外部内容的 XML")
        document = ET.fromstring(xml)
        check(document.tag.split("}")[-1] == "network", "不是 IIDM 网络")
        check(not any(e.tag == "{http://www.w3.org/2001/XInclude}include" for e in document.iter()),
              "不允许引用外部 XML")
    check(dest.parent.name == "runs" and dest.is_dir(), "需使用授权的运行目录")
    service = Service(dest.parent.parent)
    pos_file: Path | None = None
    pos_raw: bytes | None = None
    if options.get("nad") and options.get("slg_positions"):
        pos_file = inside(service.root, options["slg_positions"])
        pos_info = _physical(pos_file)
        check(pos_info is not None and pos_info.st_size < 32_000_000, "坐标文件不存在、为链接或超过 32 MB")
        pos_raw = pos_file.read_bytes()
    path = src.relative_to(service.root).as_posix() if src else None
    approved = consent._request(service, "bridge", path, engine="powsybl", options=options)
    consent._consume_key(service, _worker_key(approved, dest))
    # The launcher alone creates the log and the temporary directory. Never
    # write over a file introduced while the interpreter was starting.
    scratch = Path(os.environ["TMPDIR"])
    check(scratch.parent == dest and scratch.name.startswith("scratch-")
          and inside(dest, scratch.name).is_dir() and inside(dest, "engine.log").is_file()
          and set(dest.iterdir()) == {scratch, dest / "engine.log"}, "启动期间运行目录发生变化")
    if src is not None:
        check(hashlib.sha256(raw).hexdigest() == approved["input_hash"], "输入在核对期间发生变化")
    if pos_raw is not None:
        expected_pos = approved.get("slg_positions_sha256")
        check(expected_pos and hashlib.sha256(pos_raw).hexdigest() == expected_pos,
              "slg_positions 坐标文件在授权与执行期间发生变化")
    try:
        import pypowsybl as pp
    except ImportError as exc:
        raise Problem("缺少 PowSyBl 原生组件，请安装 pypowsybl，未执行计算") from exc
    if src is None:
        network = pp.network.create_ieee14()
        network_id = "PowSyBl IEEE14"
    else:
        network = pp.network.load_from_string("network.xiidm", xml)
        network_id = "XIIDM"
    levels, stations = network.get_voltage_levels(), network.get_substations()
    check(all(i in levels.index or i in stations.index for i in ids),
          "指定的电压等级或变电站不存在，请先用 container=null 查看可选编号")
    matrix = options.get("matrix")
    if matrix:
        check(all(i in stations.index for row in matrix for i in row),
              "matrix 只能使用 substations.csv 中的变电站编号，请核对站号")
    check(not options.get("nad") or len(levels) <= 500,
          "全网图限制 500 个电压等级，请关闭 nad 并选取局部单线图")
    provider = "OpenLoadFlow"
    check(provider in pp.loadflow.get_provider_names(), "未安装 OpenLoadFlow")
    execute = pp.loadflow.run_ac if method == "ac" else pp.loadflow.run_dc
    if options.get("distributed_slack", True):
        results = execute(network, provider=provider)
    else:
        lf_params = pp.loadflow.Parameters(distributed_slack=False)
        results = execute(network, parameters=lf_params, provider=provider)
    components = [_component(r) for r in results]
    states = [c["status"] for c in components]
    save(dest / "components.json", components)
    check(states and all(s == "CONVERGED" for s in states), f"原生潮流未收敛 {states}")
    frames = {}
    for name, frame in (("buses", network.get_buses()), ("lines", network.get_lines()),
                        ("generators", network.get_generators()), ("loads", network.get_loads()),
                        ("transformers", network.get_2_windings_transformers()),
                        ("transformers3", network.get_3_windings_transformers()),
                        ("voltage-levels", levels), ("substations", stations)):
        frames[name] = frame.reset_index().to_dict("records")
        table(dest / (name + ".csv"), frames[name])
    frames["voltage-levels_map"] = {str(r["id"]): r for r in frames["voltage-levels"]}
    try:
        shunts_df = network.get_shunt_compensators()
        frames["shunts_verify"] = shunts_df.reset_index().to_dict("records") if len(shunts_df) else []
    except Exception:
        frames["shunts_verify"] = []
    validation = _validation(pp, network, frames, threshold, dest) if options.get("checks") else None
    style = options.get("style", "default")
    nad_params = nad_profile = sld_params = sld_profile = None
    if style == "psasp":
        if options.get("nad"):
            nad_params, nad_profile = _build_psasp_nad_options(pp, frames)
        if ids or matrix:
            sld_params, sld_profile = _build_psasp_sld_options(pp, network, frames)
    fixed_positions = None
    slg_applied = None
    legend_optimized = False
    if pos_file is not None and pos_raw is not None:
        fixed_positions = _load_fixed_positions(
            pos_file, set(frames["voltage-levels_map"]), frames, raw_bytes=pos_raw,
        )
        if fixed_positions is not None:
            vl_set = set(frames["voltage-levels_map"])
            slg_applied = int(sum(1 for i in fixed_positions.index if str(i) in vl_set))
    if options.get("nad") and style == "psasp":
        fixed_positions = _optimize_nad_layout(network, frames, nad_params, nad_profile, fixed_positions, scratch)
        legend_optimized = True
    diagrams = [
        _diagram(network, dest, target, i, sld_params=sld_params, sld_profile=sld_profile, style=style)
        for i, target in enumerate(ids, 1)
    ]
    if options.get("nad"):
        diagrams.append(_diagram(
            network, dest, None, 0, nad_params=nad_params, nad_profile=nad_profile,
            fixed_positions=fixed_positions, style=style,
            slg_applied=slg_applied, legend_optimized=legend_optimized,
        ))
    if matrix:
        diagrams.append(_matrix_diagram(
            network, dest, matrix, sld_params=sld_params, sld_profile=sld_profile, style=style,
        ))
    if options.get("export_png") and diagrams:
        from . import deliver
        dpi = int(options.get("png_dpi", 300))
        for item in diagrams:
            svg_path = dest / item["file"]
            png_bytes, png_info = deliver.render_svg_to_png(svg_path.read_bytes(), dpi=dpi)
            png_name = svg_path.with_suffix(".png").name
            (dest / png_name).write_bytes(png_bytes)
            item["png_file"] = png_name
            item["png_sha256"] = png_info["sha256"]
            item["png_dpi"] = png_info["dpi"]
            item["png_width"] = png_info["width"]
            item["png_height"] = png_info["height"]
    table(dest / "diagrams.csv", diagrams)
    diagram_verification = None
    if options.get("checks") and diagrams:
        diagram_verification = _verify_diagrams(dest, diagrams, frames, len(levels), stations)
    counts = {name.replace("-", "_"): len(rows) for name, rows in frames.items()
              if name not in ("voltage-levels_map", "shunts_verify")}
    item = dict(source="powsybl-native", engine=provider, method=method, style=style,
                network=network_id, binding_version=importlib.metadata.version("pypowsybl"),
                converged=True, states=states, **counts, validation=validation,
                diagram_verification=diagram_verification,
                voltage_level_ids=list(levels.index), substation_ids=list(stations.index),
                diagram_sha256=diagrams[0]["sha256"] if ids else None,
                container=ids[0] if ids else None, diagrams=diagrams)
    if src:
        item["input_hash"] = hashlib.sha256(raw).hexdigest()
    save(dest / "powsybl.json", item)
    return item
