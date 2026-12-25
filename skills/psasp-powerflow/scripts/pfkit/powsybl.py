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
from .common import Problem, _physical, check, digest, fingerprint, inside, load, save, table


def _options(options, example):
    allowed = {"container", "containers", "matrix", "method", "nad", "checks",
               "validation_threshold", "timeout", "distributed_slack"}
    check(isinstance(options, dict) and set(options) <= allowed, "未知的 PowSyBl 参数")
    timeout = options.get("timeout", 120)
    check(type(timeout) is int and 1 <= timeout <= 3600, "timeout 为 1 至 3600 的整数")
    method = options.get("method", "ac")
    check(method in ("ac", "dc"), "PowSyBl 只接受 ac 或 dc")
    for key in ("nad", "checks", "distributed_slack"):
        check(type(options.get(key, key == "distributed_slack")) is bool, f"{key} 须为布尔值")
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
            vl_n = len(vl_group) if vl_group is not None else 0
            edge_n = len(edge_group) if edge_group is not None else 0
            if vl_n != levels_count:
                mismatches.append(f"{item['file']}: NAD 节点数 {vl_n} 与电压等级数 {levels_count} 不符")
            details.append(dict(file=item["file"], kind="NAD", vl_nodes=vl_n, branch_edges=edge_n))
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


def _diagram(network, dest, container, index):
    name = "network-area.svg" if container is None else (
        "single-line.svg" if index == 1 else f"single-line-{index:02d}.svg")
    path = dest / name
    check(not path.exists() and not path.is_symlink(), "导图目标已存在")
    if container is None:
        network.write_network_area_diagram(str(path))
    else:
        network.write_single_line_diagram_svg(container, str(path))
    _read_svg(path)
    return dict(kind="NAD" if container is None else "SLD", container=container,
                file=name, sha256=digest(path))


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


def _matrix_diagram(network, dest, matrix):
    svg, meta = dest / "multi-station.svg", dest / "multi-station.json"
    check(all(not p.is_symlink() and not p.exists() for p in (svg, meta)), "多站导图目标已存在")
    network.write_matrix_multi_substation_single_line_diagram_svg(
        matrix, str(svg), metadata_file=str(meta))
    tree = _read_svg(svg)
    data = load(meta)
    check(isinstance(data, dict) and all(isinstance(data.get(k), list)
          for k in ("nodes", "wires", "feederInfos")) and data["nodes"], "多站图原生元数据不完整")
    svg_ids = {e.attrib["id"] for e in tree.iter() if "id" in e.attrib}
    check(all(isinstance(item, dict) and item.get("id") in svg_ids for item in data["feederInfos"]),
          "多站图与原生馈线元数据不一致")
    return dict(kind="MATRIX", container=None, file=svg.name, sha256=digest(svg),
                metadata_file=meta.name, metadata_sha256=digest(meta), matrix=matrix,
                nodes=len(data["nodes"]), wires=len(data["wires"]),
                feeder_infos=len(data["feederInfos"]))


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
        with tempfile.TemporaryDirectory(prefix="powsybl-") as temp:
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
    validation = _validation(pp, network, frames, threshold, dest) if options.get("checks") else None
    diagrams = [_diagram(network, dest, target, i) for i, target in enumerate(ids, 1)]
    if options.get("nad"):
        diagrams.append(_diagram(network, dest, None, 0))
    if matrix:
        diagrams.append(_matrix_diagram(network, dest, matrix))
    table(dest / "diagrams.csv", diagrams)
    diagram_verification = None
    if options.get("checks") and diagrams:
        diagram_verification = _verify_diagrams(dest, diagrams, frames, len(levels), stations)
    counts = {name.replace("-", "_"): len(rows) for name, rows in frames.items()
              if name != "voltage-levels_map"}
    item = dict(source="powsybl-native", engine=provider, method=method,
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
