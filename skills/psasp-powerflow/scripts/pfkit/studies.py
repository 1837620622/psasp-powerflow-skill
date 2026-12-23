"""Independent study models. Outputs are deliberately separated from PSASP runs."""
from __future__ import annotations

import copy
import itertools
import math

import numpy as np

from .ac import prepare, solve
from .common import Problem, check, number


def _complex(pair):
    check(isinstance(pair, list) and len(pair) == 2, "电源阻抗须为 [R, X]")
    x = complex(*map(number, pair))
    check(x.real >= 0 and abs(x) > 1e-10, "复阻抗的实部需非负且阻抗不能为零")
    return x


def fault(case, options):
    """Balanced bolted/impedance fault, positive sequence, all sources explicitly given."""
    base, buses, y, _, _ = prepare(case)
    sources = options["sources"]
    gen = {b["id"] for b in buses if b["type"] != "PQ" or b["pg"] or b["qg"]}
    check(gen.issubset(sources), f"请显式给出所有电源的正序等值阻抗 {sorted(gen)}")
    check(set(sources) <= {b["id"] for b in buses}, "电源节点不存在")
    for k, bus in enumerate(buses):
        if bus["id"] in sources:
            y[k, k] += 1 / _complex(sources[bus["id"]])
    prefault = solve(case)
    try:
        z = np.linalg.inv(y)
    except np.linalg.LinAlgError as exc:
        raise Problem("正序网络奇异，检查电源接地等值") from exc
    fault_z = options.get("zf", [0, 0])
    check(isinstance(fault_z, list) and len(fault_z) == 2, "故障阻抗须为 [R, X]")
    zf = complex(*map(number, fault_z))
    check(zf.real >= 0, "故障电阻不能为负")
    rows = []
    for k, b in enumerate(prefault["buses"]):
        if b["virtual"]:
            continue
        check(b["base_kv"], "短路电流换算需要母线基准电压")
        check(abs(z[k, k] + zf) > 1e-10, "故障点阻抗太小")
        ipu = b["vm"] / abs(z[k, k] + zf)
        rows.append(dict(bus=b["id"], rth_pu=float(z[k, k].real), xth_pu=float(z[k, k].imag),
                         ik_ka=float(ipu * base / (math.sqrt(3) * b["base_kv"])),
                         sk_mva=float(ipu * base)))
    return {"model": "3ph-positive-sequence", "rows": rows}


def regulation(case, options):
    """Enumerate a bounded discrete tap / capacitor set. Keep the input immutable."""
    controls = options["controls"]
    target = number(options.get("target", 1.0))
    check(isinstance(controls, list) and 0 < len(controls) <= 6 and 0.7 <= target <= 1.3, "调节器或目标电压越界")
    grid, paths, labels = [], [], []
    for c in controls:
        check(isinstance(c, dict) and isinstance(c.get("values"), list), "控制量 values 应为列表")
        key, field = str(c["id"]), c["field"]
        check(field in ("tap", "bs", "vm"), "只搜索 tap、bs 或发电机 vm")
        group = "branches" if field == "tap" else "buses"
        obj = next((i for i, b in enumerate(case[group]) if str(b["id"]) == key), None)
        check(obj is not None, f"未知对象 {key}")
        check(case[group][obj].get("enabled", True), "调节对象已停运")
        check(field != "vm" or case[group][obj].get("type", "PQ").upper() in ("PV", "SLACK"),
              "PQ 节点不能直接设电压")
        check((group, obj, field) not in paths, "调节量重复")
        paths.append((group, obj, field))
        labels.append(f"{key}.{field}")
        grid.append(list(map(number, c["values"])))
    check(0 < math.prod(map(len, grid)) <= 256, "候选组合应为 1 至 256 个")
    rows = []
    for vals in itertools.product(*grid):
        d = copy.deepcopy(case)
        for (group, i, field), value in zip(paths, vals):
            d[group][i][field] = value
        row = dict(zip(labels, vals))
        try:
            r = solve(d)
            peak = max(abs(b["vm"]-target) for b in r["buses"] if not b["virtual"])
            row.update(converged=True, warnings=len(r["warnings"]), max_deviation=peak,
                       loss_mw=r["summary"]["loss_mw"])
        except Problem as e:
            row.update(converged=False, reason=str(e))
        rows.append(row)
    ranked = sorted((row for row in rows if row["converged"]), key=lambda row: (
        row["warnings"], row["max_deviation"], row["loss_mw"]))
    return {"model": "discrete-regulation", "best": ranked[0] if ranked else None, "rows": rows}


def stability(options):
    """Classical single machine infinite bus swing equation in electrical radians."""
    h, pm, pre, during, post, clear = (number(options[k]) for k in (
        "H", "pm", "pre", "fault", "post", "clear_s"))
    hz, damp, dt, end = (number(options.get(k, v)) for k, v in [
        ("hz", 50), ("D", 0), ("dt_s", 0.005), ("end_s", 3)])
    check(h > 0 and 0 < pm < pre and during >= 0 and post > 0 and hz > 0 and damp >= 0
          and 0 <= clear < end and 0 < dt <= 0.02 and end/dt <= 30000,
          "请检查 H、机械功率、故障切除时刻和时间步长")
    y = np.array([math.asin(pm / pre), 0.0])
    rows = []
    t, slip = 0.0, None
    while True:
        rows.append(dict(time_s=t, delta_deg=math.degrees(y[0]), dw_pu=float(y[1])))
        if abs(y[0]) >= math.pi and slip is None:
            slip = t
        if t >= end - 1e-12:
            break
        step = min(dt, (clear if t < clear-1e-12 else end)-t)
        pmax = during if t < clear-1e-12 else post

        def rhs(state):
            return np.array([2*math.pi*hz*state[1],
                             (pm - pmax*math.sin(state[0]) - damp*state[1])/(2*h)])
        k1 = rhs(y)
        k2 = rhs(y + step*k1/2)
        k3 = rhs(y + step*k2/2)
        k4 = rhs(y + step*k3)
        y = y + step*(k1+2*k2+2*k3+k4)/6
        t += step
    return {"model": "smib-rk4", "first_180deg_s": slip,
            "peak_abs_deg": max(abs(r["delta_deg"]) for r in rows), "rows": rows}


def sensitivity(case, options):
    """Finite changes with generator Q limits active; include all voltage responses."""
    delta = number(options.get("delta_mvar", 1))
    check(0 < delta <= 50, "无功试探量越界")
    base = solve(case)
    rows = []
    for k, b in enumerate(case["buses"]):
        if b.get("type", "PQ").upper() != "PQ" or b.get("virtual"):
            continue
        test = copy.deepcopy(case)
        test["buses"][k]["qd"] = number(b.get("qd", 0)) - delta
        after = solve(test)
        limits = [{(r["bus"], r["q_after"]) for r in run["q_limits"]} for run in (base, after)]
        for x, y in zip(base["buses"], after["buses"]):
            if not x["virtual"]:
                rows.append(dict(injection=str(b["id"]), monitor=x["id"],
                                 dv_pu_per_mvar=(y["vm"]-x["vm"])/delta,
                                 q_limit_changed=limits[0] != limits[1]))
    return dict(model="finite-reactive-injection", rows=rows)


def impedance(options):
    base, kv = number(options["base_mva"]), number(options["base_kv"])
    r, x, b = [number(options.get(k, 0)) for k in ("r_ohm", "x_ohm", "b_siemens")]
    check(base > 0 and kv > 0 and r >= 0, "容量、电压和电阻输入错误")
    zb = kv**2/base
    return dict(model="pu-conversion", rows=[dict(z_base_ohm=zb, r=r/zb, x=x/zb,
                b=b*zb, b_half=b*zb/2, i_base_ka=base/(math.sqrt(3)*kv))])


def study(name, case, options):
    if name == "smib":
        return stability(options)
    if name == "per_unit":
        return impedance(options)
    funcs = {"fault3": fault, "regulate": regulation, "sensitivity": sensitivity}
    check(name in funcs, "未知专项计算")
    return funcs[name](case, options)
