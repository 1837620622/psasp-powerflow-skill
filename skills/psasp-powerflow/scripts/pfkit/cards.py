"""Translate a calibrated subset of LF input cards to a static AC model."""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

from . import ac
from .common import check, number
from .native import _identity, _input_hash, _int, _rows, _source, _topology, _values


def _profile(p):
    check(isinstance(p, dict) and p.get("confirmed") is True,
          "需先逐项核对本机输入卡布局、控制方式、单位，再设 confirmed 为 true")
    allowed = {"confirmed", "base_mva", "power", "angle", "voltage", "impedance",
               "charging", "tap_side", "generator_layout", "generator_modes", "load_modes",
               "expected_case", "expected_input_hash", "vmin", "vmax", "shunt_mode"}
    check(set(p) <= allowed, "存在未知输入卡配置字段")
    check("base_mva" in p, "缺少基准容量 base_mva")
    for field, choices in (
        ("power", ("pu", "MW")), ("voltage", ("pu", "kV")), ("angle", ("deg", "rad")),
        ("impedance", ("pu",)), ("charging", ("half_pu",)), ("tap_side", ("i", "j")),
        ("generator_layout", ("pg4", "pg5")),
    ):
        check(p.get(field) in choices, f"请明确指定 {field}，支持 {choices}")
    check(p.get("shunt_mode", "reject") in ("reject", "series_z"), "未知并联元件模型")
    gen, load = p.get("generator_modes"), p.get("load_modes")
    check(isinstance(gen, dict) and "SLACK" in gen.values() and isinstance(load, list),
          "需要含 SLACK 的 generator_modes 字典和恒功率负荷 load_modes 数组")
    check(all(isinstance(k, str) and k == str(_int(k)) for k in [*gen, *load]),
          "控制方式代码应为十进制整数字符串")
    check(all(v in ("SLACK", "PV", "PQ") for v in gen.values()), "未知发电机控制模式")


def _optional(row, k, name):
    if k >= len(row) or not row[k]:
        return 0.0
    return _values(row, k, 1, name)[0]


def _equipment(data, counts, buses, p, scale):
    start = 3 if p["generator_layout"] == "pg4" else 4
    if p["angle"] == "rad":
        angle_scale = 180.0 / math.pi
    else:
        angle_scale = 1.0
    for k in (5, 6):
        file = f"LF.L{k}"
        rows = _rows(data, file)
        check(len(rows) == _int(counts[k - 1]), f"{file} 数量与 LF.L0 不符")
        seen = set()
        for row in rows:
            active = _int(row[0])
            check(active in (0, 1), f"{file} 投运标志不支持")
            if active == 0:
                continue
            pos = start if k == 5 else 4
            check(len(row) >= pos + 2, f"{file} 数据不完整")
            n, mode = _int(row[1]), str(_int(row[pos - 1]))
            check(n > 0 and n in buses, f"{file} 未知实体母线 {n}")
            bus = buses[n]
            check(_optional(row, pos + 9, file) in (0, n)
                  and not _optional(row, pos + 10, file),
                  f"{file} 不支持远方调节或线路控制")
            if k == 6:
                key = (n, _int(row[2]))
                check(key not in seen, f"负荷编号重复 {key}")
                seen.add(key)
                check(mode in p["load_modes"], f"未确认的负荷控制码 {mode}")
                pd, qd = _values(row, pos, 2, file)
                bus["pd"] += pd * scale
                bus["qd"] += qd * scale
                continue
            check(n not in seen, f"同母线多机控制未适配 {n}")
            seen.add(n)
            check(mode in p["generator_modes"], f"未确认的发电机控制码 {mode}")
            kind = p["generator_modes"][mode]
            pg, qg = _values(row, pos, 2, file)
            bus.update(type=kind, pg=pg * scale, qg=qg * scale)
            if kind != "PQ":
                vm, va = _values(row, pos + 2, 2, file)
                if p["voltage"] == "kV":
                    vm /= bus["kv"]
                check(0.02 <= vm < 3 and abs(va * angle_scale) <= 360, "发电机端电压或相角异常")
                bus.update(vm=vm, va=va * angle_scale)
                if kind == "PV" or any(row[pos + 4:pos + 6]):
                    qmax, qmin = _values(row, pos + 4, 2, file)
                    check(qmax > qmin, "调压机组无功上下限含义不明确")
                    bus.update(qmax=qmax * scale, qmin=qmin * scale)


def _branches(elements, buses, p, base):
    branches, star = [], defaultdict(list)
    for k, records in elements.items():
        for (i, j, cid), (enabled, row) in records.items():
            if not enabled:
                continue
            key = f"{'L' if k == 2 else 'T'}{i}_{j}_{cid}"
            r, x, value = _values(row, 4, 3, key)
            z = complex(r, x)
            check(abs(z) >= 1e-10 and r >= 0, f"{key} 零阻抗或负电阻不支持")
            edge = {"id": key, "from": str(i), "to": str(j), "r": r, "x": x}
            if k == 2:
                check(not _optional(row, 8, key), f"{key} 线路控制未适配")
                if i == j:
                    check(p.get("shunt_mode") == "series_z" and value == 0 and i > 0,
                          f"{key} 同端点支路需确认并联阻抗模型")
                    y = base / z
                    buses[i]["gs"] += y.real
                    buses[i]["bs"] += y.imag
                    continue
                check(i > 0 and j > 0, f"{key} 线路不能接变压器星点")
                edge.update(kind="line", b=2.0 * value)
            else:
                check(i != j and max(i, j) > 0, f"{key} 变压器端点异常")
                check(all(not _optional(row, idx, key) for idx in (7, 8, 10)),
                      f"{key} 非零励磁或调节控制未适配")
                if min(i, j) < 0:
                    star[min(i, j)].append(max(i, j))
                shift = _optional(row, 16, key)
                if p["angle"] == "rad":
                    shift = math.degrees(shift)
                check(abs(shift) <= 360, f"{key} 移相角异常")
                if p["tap_side"] == "j":
                    edge.update({"from": str(j), "to": str(i)})
                edge.update(kind="3W" if min(i, j) < 0 else "2W", tap=value,
                            shift=shift, rate=_optional(row, 17, key))
            branches.append(edge)
    for n, terminals in star.items():
        check(len(set(terminals)) == len(terminals) == 3, f"星点 {n} 必须连接三个不同绕组")
    return branches


def import_case(folder: Path, profile: dict) -> dict:
    """Only input cards are read. Native results never seed the AC solve."""
    _profile(profile)
    data, files, info = _source(folder)
    _identity(info, files, profile)
    counts, settings = _rows(data, "LF.L0")[:2]
    check(len(counts) >= 6, "LF.L0 缺少发电机与负荷计数")
    check(_int(counts[3]) == 0 and not _rows(data, "LF.L7")
          and all(not _optional(counts, i, "LF.L0") for i in (6, 7))
          and all(not _optional(settings, i, "LF.L0") for i in (6, 7)),
          "直流、区域控制或自定义模型未适配")
    nodes, elements = _topology(data, info)
    base = info["base_mva"]
    buses = {
        n: dict(id=str(n), name=name, kv=kv, type="PQ", pd=0.0, qd=0.0, gs=0.0, bs=0.0,
                virtual=n < 0, vmin=number(profile.get("vmin", .9)),
                vmax=number(profile.get("vmax", 1.1)))
        for n, (name, kv) in nodes.items()
    }
    _equipment(data, counts, buses, profile, base if profile["power"] == "pu" else 1.0)
    branches = _branches(elements, buses, profile, base)
    model = dict(title=info["case_name"] or "Temp 静态交流复算", base_mva=base,
                 buses=list(buses.values()), branches=branches,
                 provenance=dict(adapter="LF-static-ac", input_hash=_input_hash(files),
                                 profile=profile, line_current_rating_applied=False))
    ac.prepare(model)
    return model
