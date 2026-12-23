"""Strict MATPOWER v2 text interchange. Never interpret or execute MATLAB code."""
import re

from .common import check, number, text_file


def import_m(path):
    raw = re.sub(r"%[^\n]*", "", text_file(path))
    match = re.findall(r"\bmpc\.baseMVA\s*=\s*([.0-9eE+-]+)\s*;", raw)
    check(len(match) == 1, "baseMVA 未识别")
    check(re.search(r"""mpc\.version\s*=\s*['"]2['"]\s*;""", raw), "仅支持 MATPOWER v2")
    check(not re.search(r"mpc\.(bus|gen|branch|baseMVA)\s*\(", raw),
          "不接受通过脚本索引修改的算例")
    check(not re.search(r"mpc\.(dcline|bus_name|bus_extra|xgd)\s*=", raw),
          "此转换器仅接受基本交流网络")
    case = dict(title=path.stem, base_mva=number(match[0]), buses=[], branches=[])

    def matrix(name, minimum):
        blocks = re.findall(r"\bmpc\." + name + r"\s*=\s*\[([^\]]+)\]\s*;", raw)
        check(len(blocks) == 1, "矩阵未找到或重复 " + name)
        for line in re.split(r"[;\r\n]+", blocks[0]):
            if not line.strip():
                continue
            row = list(map(number, line.replace(",", " ").split()))
            check(len(row) >= minimum, "矩阵列不足 " + name)
            yield row

    def idx(n):
        check(n.is_integer() and n >= 1, "编号必须是正整数")
        return str(int(n))

    buses = {}
    for r in matrix("bus", 13):
        key = idx(r[0])
        check(key not in buses and r[1] in (1, 2, 3), "重复或隔离的母线")
        b = dict(id=key, type={1: "PQ", 2: "PV", 3: "SLACK"}[r[1]],
                 pd=r[2], qd=r[3], gs=r[4], bs=r[5], vm=r[7], va=r[8], kv=r[9] or None,
                 vmax=r[11], vmin=r[12])
        buses[key] = b
        case["buses"].append(b)
    for r in matrix("gen", 10):
        if r[7] <= 0:
            continue
        b = buses[idx(r[0])]
        if b["type"] in ("SLACK", "PV"):
            check("pg" not in b or b["vm"] == r[5], "同母线机组调压目标不一致")
            b["vm"] = r[5]
        for k, v in zip(("pg", "qg", "qmax", "qmin"), r[1:5]):
            b[k] = b.get(k, 0.0) + v
    for b in buses.values():
        check(b["type"] == "PQ" or "pg" in b, "调压母线无在线机组")
    for i, r in enumerate(matrix("branch", 13), 1):
        case["branches"].append({"id": "E" + str(i), "from": idx(r[0]), "to": idx(r[1]),
                                 "r": r[2], "x": r[3], "b": r[4], "rate": r[5],
                                 "kind": "2W" if r[8] or r[9] else "line",
                                 "tap": r[8] or 1, "shift": r[9], "enabled": r[10] > 0})
    return case
