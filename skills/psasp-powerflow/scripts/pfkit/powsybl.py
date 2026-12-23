"""Pass only supported files to PowSyBl OpenLoadFlow and its diagram exporter."""
from __future__ import annotations

import importlib.metadata
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from .common import Problem, check, digest, save, table


def run(src: Path | None, dest: Path, options: dict) -> dict:
    check(set(options) <= {"container", "method"}, "仅支持 container 和 method")
    method = options.get("method", "ac")
    check(method in ("ac", "dc"), "PowSyBl 只接受 ac 或 dc")
    container = options.get("container", "VL4" if src is None else None)
    if container is not None:
        check(isinstance(container, str) and 0 < len(container) <= 128 and container.isprintable(),
              "无效的变电站或电压等级编号")
    if src is not None:
        check(src.suffix.lower() == ".xiidm" and src.is_file() and src.stat().st_size < 32_000_000,
              "请提供单一 UTF-8 XIIDM 文件")
        raw = src.read_bytes()
        xml = raw.decode("utf-8-sig")
        check(not re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet|<xi:include", xml, re.I),
              "拒绝含外部内容的 XML")
        check(ET.fromstring(xml).tag.split("}")[-1] == "network", "不是 IIDM 网络")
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
    execute = pp.loadflow.run_ac if method == "ac" else pp.loadflow.run_dc
    provider = "OpenLoadFlow"
    check(provider in pp.loadflow.get_provider_names(), "未安装 OpenLoadFlow")
    results = execute(network, provider=provider)
    states = [str(item.status).split(".")[-1] for item in results]
    check(states and all(item == "CONVERGED" for item in states), f"原生潮流未收敛 {states}")
    counts = {}
    for name, fn in (("buses", network.get_buses), ("lines", network.get_lines),
                     ("generators", network.get_generators), ("loads", network.get_loads),
                     ("transformers", network.get_2_windings_transformers)):
        frame = fn()
        counts[name] = len(frame)
        table(dest / (name + ".csv"), frame.reset_index().to_dict("records"))
    if container is not None:
        check(container in network.get_voltage_levels().index or
              container in network.get_substations().index, "找不到给定的电压等级或变电站")
        diagram = dest / "single-line.svg"
        network.write_single_line_diagram_svg(container, str(diagram))
        check(diagram.is_file() and ET.parse(diagram).getroot().tag.endswith("svg"),
              "PowSyBl 原生导出文件不完整")
    item = dict(source="powsybl-native", engine=provider, method=method,
                network=network_id, binding_version=importlib.metadata.version("pypowsybl"),
                converged=True, states=states, **counts,
                diagram_sha256=digest(diagram) if container else None, container=container)
    if src:
        import hashlib
        item["input_hash"] = hashlib.sha256(raw).hexdigest()
    save(dest / "powsybl.json", item)
    return item
