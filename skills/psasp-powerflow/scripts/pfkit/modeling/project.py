"""Write the model as candidate PSASP LF and ST cards that the existing LF reader accepts.

Field order follows the public PyPSASP field tables and the cards this project
already reads. Generator control codes, transformer tap fields and the ST
generator layout are not verified against PSASP 7.4.1 and are marked as such.
"""
from __future__ import annotations

from pathlib import Path

from ..common import check
from ..modeling import equipment
from ..modeling.topology import active

UNVERIFIED = ["LF.L3 分接头与控制字段", "LF.L5 机组控制方式代码", "ST.L5 机组参数列位置",
              "ST.L2/ST.L3 零序卡在 7.4.1 中的列位置"]


def _q(text):
    return "'" + str(text).replace("'", "")[:24] + "'"


def _ri(z):
    return z.real, z.imag


def _line(values):
    return ",".join(v if isinstance(v, str) else f"{v:.6g}" for v in values) + ",\r\n"


def _circuits(model, no):
    """Circuit number per branch: parallel branches between the same two buses count 1, 2, 3..."""
    seen, out = {}, {}
    for kind, a, b in (("lines", "from", "to"), ("transformers", "hv", "lv")):
        for x in model[kind]:
            key = tuple(sorted((no[x[a]], no[x[b]])))
            seen[key] = seen.get(key, 0) + 1
            out[x["id"]] = seen[key]
    return out


def write_cards(model, folder: Path, *, mode=None, pv_code=-1):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    mode = mode or model["modes"][0]
    on = active(model, mode)
    base = model["base_mva"]
    buses = {b["id"]: b for b in model["buses"]}
    order = [b["id"] for b in model["buses"]]
    no = {b: i for i, b in enumerate(order, 1)}
    gens = [("source", s) for s in on["sources"]] + [("generator", g) for g in on["generators"]]
    check(gens, "至少需要一个电源作为平衡节点")
    cards = {}
    cards["LF.L0"] = (_line([len(order), len(model["lines"]), len(model["transformers"]), 0, len(gens),
                             len(model["loads"]), 1, 0, 0, 0, 0])
                      + _line([base, 1.1, 0.9, "1D-4", 1, model["frequency_hz"]])
                      + _line([1, _q(model["name"])]))
    cards["LF.L1"] = "".join(_line([_q(buses[b]["name"]), buses[b]["kv"], 1, buses[b]["kv"] * 1.1,
                                    buses[b]["kv"] * 0.9, 0, 0]) for b in order)
    circuit = _circuits(model, no)
    rows = []
    for x in model["lines"]:
        z = equipment.line(x, buses, base)
        rows.append(_line([1 if x in on["lines"] else 0, no[x["from"]], no[x["to"]], circuit[x["id"]], z["z1"].real,
                           z["z1"].imag,
                           z["b1"] / 2, 0, 0, 0, 0, 0, 0, (x.get("rated_a") or 0) / 1000, 0, 0, 0, _q(x["name"])]))
    cards["LF.L2"] = "".join(rows)
    rows = []
    for t in model["transformers"]:
        z = equipment.transformer(t, base)
        rows.append(_line([1 if t in on["transformers"] else 0, no[t["hv"]], no[t["lv"]], circuit[t["id"]], z["z1"].real,
                           z["z1"].imag, 1.0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, t["sn_mva"], 0, 0, 0, 0, 0, 0,
                           _q(t["name"]), buses[t["hv"]]["kv"], buses[t["lv"]]["kv"]]))
    cards["LF.L3"] = "".join(rows)
    rows = []
    for k, (kind, g) in enumerate(gens):
        ctrl = 0 if k == 0 else pv_code
        pg = 0.0 if kind == "source" else g.get("p_mw", 0.0) / base
        rows.append(_line([1, no[g["bus"]], ctrl, pg, 0.0, 1.0, 0.0, 9999, -9999, 9999, 0, 0, 0, 0, 0, 0, 0, 0,
                           _q(g["name"])]))
    cards["LF.L5"] = "".join(rows)
    cards["LF.L6"] = "".join(_line([1 if ld in on["loads"] else 0, no[ld["bus"]], n, 0, ld["p_mw"] / base,
                                    ld["q_mvar"] / base, 1.0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, _q(ld["name"])])
                             for n, ld in enumerate(model["loads"], 1))
    cards["ST.L2"] = "".join(_line([1 if x in on["lines"] else 0, no[x["from"]], no[x["to"]], circuit[x["id"]],
                                    *_ri(equipment.line(x, buses, base)["z0"]), 0,
                                    _q(x["name"])]) for x in model["lines"])
    cards["ST.L3"] = "".join(_line([1 if t in on["transformers"] else 0, no[t["hv"]], no[t["lv"]], circuit[t["id"]],
                                    *_ri(equipment.transformer(t, base)["z0"]), 1.0, 0, 0,
                                    _q(t["name"])]) for t in model["transformers"])
    rows = []
    for kind, g in gens:
        z = (equipment.source(g, mode["source_level"], base) if kind == "source" else equipment.generator(g, base))
        rows.append(_line([1, no[g["bus"]], 0, 0, 0, 0, 0, 0, 0, 0, z["z1"].imag, z["z1"].imag, z["z2"].imag,
                           0, 0, 0, _q(g["name"])]))
    cards["ST.L5"] = "".join(rows)
    for name, text in cards.items():
        if text:
            (folder / name).write_bytes(text.encode("gb18030"))
    from .. import native
    data, files = native._snapshot(folder, only_inputs=True)
    header = native._header(data)
    native._topology(data, header)
    return dict(folder=folder.name, files=sorted(name for name, text in cards.items() if text),
                bus_numbers=[dict(no=no[b], id=b, name=buses[b]["name"]) for b in order],
                lf_header=header, input_hash=native._input_hash(files), verified=False, unverified_fields=UNVERIFIED,
                note="候选卡片已通过本工具的 LF 读取检查。导入 PSASP 7.4.1 前须在现场核对列位置并重新打开计算",
                omitted=(["零序互感未写入卡片（PSASP 互感数据卡格式未核实），请在 PSASP 界面中补录"]
                         if model.get("mutuals") else [])
                + (["三绕组变压器按星形点母线和三个双绕组支路写入，也可在 PSASP 中改用三绕组变压器元件"]
                   if model.get("transformers3") else []))
