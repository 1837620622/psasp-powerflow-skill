"""Compare explicitly matched measurements. Never convert or solve a network here."""
from __future__ import annotations

import csv
from pathlib import Path

from .common import check, inside, load, number, table

_UNITS = ("kV", "deg", "MW", "Mvar")


def _rows(folder: Path, name: str, wanted: set[str]):
    if not wanted:
        return {}
    path = inside(folder, name)
    check(path.stat().st_size <= 128_000_000, "PowSyBl 表过大，请拆分复核")
    selected = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        head = reader.fieldnames
        check(head and "id" in head and len(head) == len(set(head)), "表头缺失或重复")
        for row in reader:
            key = row["id"]
            if key in wanted:
                check(key not in selected and None not in row and None not in row.values(),
                      "PowSyBl 元件重复或缺列")
                selected[key] = row
    check(set(selected) == wanted, f"{name} 找不到映射的设备，请按 CSV 中的实际 id 填写")
    return selected


def _mapping(values):
    check(isinstance(values, dict) and len(values) <= 100_000
          and all(isinstance(v, str) and v and v.isprintable() for pair in values.items() for v in pair)
          and len(set(values.values())) == len(values), "映射必须是一一对应的字符串编号")
    return values


def _angle(deg):
    return (deg + 180.0) % 360.0 - 180.0


def compare(result: dict, other: Path, options: dict, dest: Path) -> dict:
    expected = {"reference", "buses", "lines", "transformers", "tolerance"}
    check(set(options) <= expected and {"reference", "buses", "tolerance"} <= set(options),
          "请给出 reference、buses、tolerance 和需要复核的 lines 或 transformers")
    meta = load(inside(other, "powsybl.json"))
    check(meta.get("engine") == "OpenLoadFlow" and meta.get("source") == "powsybl-native"
          and meta.get("method") == "ac" and meta.get("converged") is True,
          "右侧需为已收敛的 PowSyBl 交流结果")
    check(result.get("converged") is True and result.get("source") in ("psasp-import", "psasp-native"),
          "左侧需为校准后的 PSASP 交流结果")
    by_bus = _mapping(options["buses"])
    reference = options["reference"]
    check(len(by_bus) >= 2 and isinstance(reference, str) and reference in by_bus,
          "至少映射两条母线，且参考母线必须在映射内")
    tolerances = options["tolerance"]
    check(isinstance(tolerances, dict) and set(tolerances) == set(_UNITS),
          "明确给出 kV、deg、MW、Mvar 四项绝对容差")
    limits = {k: number(v) for k, v in tolerances.items()}
    check(min(limits.values()) >= 0, "容差不能为负")
    buses = {str(x["id"]): x for x in result["buses"] if not x.get("virtual")}
    branches = {x["id"]: x for x in result["branches"]}
    check(set(by_bus) <= buses.keys(), "左侧含不存在或不具备物理电压的母线")
    right = _rows(other, "buses.csv", set(by_bus.values()))
    ref = right[by_bus[reference]]
    component = ref.get("synchronous_component")
    check(component and component.isdecimal()
          and all(r.get("synchronous_component") == component for r in right.values()),
          "请按同步分区分别对照，不能跨岛相减")
    rows = []

    def record(left_id, right_id, field, unit, lhs, rhs, swapped=False):
        a, b = number(lhs), number(rhs)
        delta = number(a - b)
        if unit == "deg":
            delta = _angle(delta)
        rows.append(dict(psasp=left_id, powsybl=right_id, field=field, unit=unit,
                         psasp_value=a, powsybl_value=b, delta=delta, limit=limits[unit],
                         exceeds=abs(delta) > limits[unit], swapped=swapped))

    for key, remote in by_bus.items():
        a, b = buses[key], right[remote]
        record(key, remote, "voltage", "kV", a["kv"], b["v_mag"])
        if key != reference:
            record(key, remote, "relative_angle", "deg",
                   _angle(number(a["deg"]) - number(buses[reference]["deg"])),
                   _angle(number(b["v_angle"]) - number(ref["v_angle"])))
    seen = set()
    for group, kind in (("lines", "line"), ("transformers", "2W")):
        links = _mapping(options.get(group, {}))
        remote_rows = _rows(other, group + ".csv", set(links.values()))
        for key, remote in links.items():
            check(key in branches and branches[key]["kind"] == kind, "支路编号或设备类型不匹配")
            edge, row = branches[key], remote_rows[remote]
            check(edge["i"] in by_bus and edge["j"] in by_bus, "须先映射支路两端母线")
            pair = (by_bus[edge["i"]], by_bus[edge["j"]])
            actual = (row.get("bus1_id"), row.get("bus2_id"))
            check(pair in (actual, actual[::-1]) and pair[0] != pair[1]
                  and all(row.get(f"connected{n}", "").lower() == "true" for n in (1, 2)),
                  "支路两端未连接或不符合母线映射")
            reverse = pair != actual
            for end, column in zip("ij", "21" if reverse else "12", strict=True):
                for name, unit in (("p", "MW"), ("q", "Mvar")):
                    record(key, remote, name + end, unit, edge[name + end], row[name + column], reverse)
            seen.add(key)
    table(dest / "measurements.csv", rows)
    failures = [row for row in rows if row["exceeds"]]
    return dict(source="psasp-powsybl-comparison", reference=reference, comparison_only=True,
                verified_simulation=False, model_equivalence_verified=False,
                input_hash=result.get("input_hash"), other_input_hash=meta.get("input_hash"),
                network=meta.get("network"), mapped_buses=len(by_bus), mapped_branches=len(seen),
                unmapped_psasp_buses=len(buses) - len(by_bus),
                unmapped_psasp_branches=len(branches) - len(seen), compared=len(rows),
                changed=len(failures), ok=not failures, differences=failures, measurements="measurements.csv")
