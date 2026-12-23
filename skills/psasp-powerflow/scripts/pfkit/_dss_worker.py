"""One EPRI OpenDSS COM session in a disposable child process (Windows only)."""
from __future__ import annotations

import json
import math
import re
import sys


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _fields(row, names, numeric):
    _require(isinstance(row, dict) and set(row) == set(names + numeric),
             f"字段与 {names + numeric} 不匹配")
    for k in names:
        _require(isinstance(row[k], str) and re.fullmatch(r"[A-Za-z0-9_]{1,48}", row[k]),
                 f"{k} 仅接受 1 至 48 位英文字母、数字或下划线")
    for k in numeric:
        v = row[k]
        _require(type(v) in (int, float) and abs(v) < 1e15 and math.isfinite(v),
                 f"{k} 需为有限 JSON 数字")
        if k in {"kv", "pu", "km"}:
            _require(v > 0, f"{k} 必须大于零")
        if k in {"r1", "r0", "c1", "c0", "kw"}:
            _require(v >= 0, f"{k} 不能为负")
    if "r1" in numeric:
        _require((row["r1"] or row["x1"]) and (row["r0"] or row["x0"]),
                 "正序、零序阻抗不能为零")


def prepare(data):
    """Only expand fixed object types and validated tokens, including in child mode."""
    _require(isinstance(data, dict) and set(data) == {"source", "lines", "loads"},
             "OpenDSS JSON 只接受 source、lines、loads")
    src = data["source"]
    seq = ["r1", "x1", "r0", "x0"]
    _fields(src, ["bus"], ["kv", "pu", "hz"] + seq)
    _require(src["hz"] in (50, 60), "仅支持 50 或 60 Hz")
    commands = [
        "New Circuit.PFKit phases=3 bus1={bus} basekv={kv} pu={pu} angle=0 "
        "basefreq={hz} frequency={hz} r1={r1} x1={x1} r0={r0} x0={x0}".format(**src),
        "Set BaseFrequency={hz}".format(**src),
    ]
    graph = {src["bus"].lower(): set()}
    for kind in ("lines", "loads"):
        items = data[kind]
        _require(isinstance(items, list) and 1 <= len(items) <= 50000,
                 f"{kind} 需为非空列表，至多 50000 项")
        ids = set()
        for row in items:
            if kind == "lines":
                _fields(row, ["id", "from", "to"], ["km", "c1", "c0"] + seq)
                a, b = row["from"].lower(), row["to"].lower()
                _require(a != b, "线路两端不能相同")
                graph.setdefault(a, set()).add(b)
                graph.setdefault(b, set()).add(a)
                commands.append(
                    "New Line.{id} phases=3 bus1={from} bus2={to} length={km} units=km "
                    "r1={r1} x1={x1} r0={r0} x0={x0} c1={c1} c0={c0}".format(**row))
            else:
                _fields(row, ["id", "bus"], ["kw", "kvar", "kv"])
                _require(row["bus"].lower() in graph, "负荷母线不在线路或电源上")
                commands.append(
                    "New Load.{id} phases=3 bus1={bus} conn=wye model=1 "
                    "kv={kv} kw={kw} kvar={kvar}".format(**row))
            name = row["id"].lower()
            _require(name not in ids, f"{kind} 编号重复，OpenDSS 不区分大小写")
            ids.add(name)
    todo, seen = [src["bus"].lower()], set()
    while todo:
        node = todo.pop()
        if node not in seen:
            seen.add(node)
            todo.extend(graph[node] - seen)
    _require(len(seen) == len(graph), "存在未连接到电源的线路")
    commands.append("Set Mode=Snapshot")
    return commands, {f"{bus}.{phase}" for bus in graph for phase in (1, 2, 3)}


def _check_error(dss):
    error = dss.Error
    code = error.Number
    if code:
        raise RuntimeError(f"OpenDSS {code} {error.Description}")


def _native(data):
    commands, _ = prepare(data)
    from win32com.client import DispatchEx
    dss = DispatchEx("OpenDSSEngine.DSS")
    if not dss.Start(0):
        raise RuntimeError("OpenDSS Start failed")
    dss.AllowForms = False
    text = dss.Text
    for command in commands:
        text.Command = command
        _check_error(dss)
    circuit = dss.ActiveCircuit
    solution = circuit.Solution
    solution.Solve()
    _check_error(dss)
    output = dict(version=dss.Version, converged=bool(solution.Converged),
                  iterations=solution.Iterations, frequency_hz=solution.Frequency)
    if output["converged"]:
        output.update(node_names=circuit.AllNodeNames, volts=circuit.AllBusVolts,
                      line_powers={})
        for line in data["lines"]:
            name = "Line." + line["id"]
            circuit.SetActiveElement(name)
            _check_error(dss)
            element = circuit.ActiveCktElement
            _require(element.Name.lower() == name.lower(), "OpenDSS 线路选择失败")
            output["line_powers"][line["id"]] = element.Powers
        _check_error(dss)
    return output


if __name__ == "__main__":
    result = _native(json.load(sys.stdin.buffer))
    with open("native-output.json", "x", encoding="ascii") as f:
        json.dump(result, f, allow_nan=False)
