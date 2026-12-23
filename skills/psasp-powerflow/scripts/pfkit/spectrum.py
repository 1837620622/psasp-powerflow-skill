"""Independent second-order SMIB modes and per-order balanced harmonic networks."""
from __future__ import annotations

import math

import numpy as np

from .ac import ident, prepare, solve
from .common import Problem, check, fingerprint, number


def small_signal(options):
    """Linearize the low-angle equilibrium of the same swing equation as smib."""
    check(isinstance(options, dict) and {"H", "pm", "pre"} <= set(options)
          and set(options) <= {"H", "pm", "pre", "hz", "D"},
          "需提供 H、pm、pre，可选 hz 和 D")
    h, pm, pre = (number(options[k]) for k in ("H", "pm", "pre"))
    hz, damp = number(options.get("hz", 50)), number(options.get("D", 0))
    check(h > 0 and 0 < pm < pre and damp >= 0 and hz > 0,
          "需 H、hz 为正，0 < pm < pre 且 D 非负")
    delta = math.asin(pm / pre)
    omega = number(2 * math.pi * hz)
    synchronizing = number(pre * math.cos(delta))
    inertia = number(2 * h)
    alpha = number(.5 * damp / inertia)
    squared = number(omega * synchronizing / inertia)
    check(squared > 0, "同步转矩系数过小，无法可靠线性化")
    omega_n = math.sqrt(squared)
    zeta = number(alpha / omega_n)
    if math.isclose(zeta, 1, rel_tol=1e-12):
        regime = "critical"
        poles = (complex(-alpha), complex(-alpha))
    elif zeta < 1:
        regime = "undamped" if damp == 0 else "underdamped"
        omega_d = math.sqrt((omega_n - alpha) * (omega_n + alpha))
        poles = (complex(-alpha, omega_d), complex(-alpha, -omega_d))
    else:
        regime = "overdamped"
        # Evaluate the slow pole by the product of the roots to avoid cancellation.
        fast = -number(alpha + math.sqrt(alpha - omega_n) * math.sqrt(alpha + omega_n))
        poles = (complex(squared / fast), complex(fast))
    check(all(abs(root) > 0 for root in poles), "极点超出数值精度范围")
    rows = [dict(mode=n, real_per_s=p.real, imag_rad_s=p.imag,
                 frequency_hz=abs(p.imag) / (2 * math.pi),
                 modal_damping_ratio=-p.real / abs(p),
                 decay_time_s=number(-1 / p.real) if p.real < 0 else None)
            for n, p in enumerate(poles, 1)]
    return dict(model="smib-small-signal", regime=regime, equilibrium_deg=math.degrees(delta),
                equilibrium_error_pu=pm - pre * math.sin(delta),
                synchronizing_pu_per_rad=synchronizing, damping_ratio=zeta,
                natural_hz=omega_n / (2 * math.pi), asymptotically_stable=damp > 0,
                state_matrix=[[0.0, omega], [-synchronizing / inertia, -damp / inertia]],
                rows=rows)


def _pairs(mapping, physical, label):
    check(isinstance(mapping, dict), f"{label} 必须为按母线编号索引的对象")
    result = {}
    for key, pair in mapping.items():
        bus = ident(key)
        check(bus in physical and bus not in result, f"{label} 未知、虚拟或重复母线 {bus}")
        check(isinstance(pair, (list, tuple)) and len(pair) == 2,
              f"{label} 每个相量必须给出实部、虚部")
        result[bus] = complex(number(pair[0]), number(pair[1]))
    return result


def _impedances(mapping, physical, label):
    result = _pairs(mapping, physical, label)
    for bus, z in result.items():
        check(z.real >= 0 and z.imag >= 0 and abs(z) >= 1e-10,
              f"{label} 母线 {bus} 要求非零、无源工频串联 R-L 阻抗")
    return result


def _network(order, buses, base, lines, shunts, index):
    """Fixed real taps and passive frequency scaling, one independent Y per order."""
    matrix = np.zeros((len(buses), len(buses)), dtype=complex)
    for n, b in enumerate(buses):
        factor = order if b["bs"] >= 0 else 1 / order
        matrix[n, n] = complex(b["gs"], b["bs"] * factor) / base
    for i, j, r, x, charging, tap in lines:
        y = 1 / complex(r, x * order)
        d = y + 0.5j * charging * order
        matrix[i, i] += d / tap**2
        matrix[j, j] += d
        matrix[i, j] -= y / tap
        matrix[j, i] -= y / tap
    for bus, z in shunts:
        n = index[bus]
        matrix[n, n] += 1 / complex(z.real, z.imag * order)
    check(np.isfinite(matrix).all(), f"{order} 次导纳超出数值范围")
    try:
        zbus = np.linalg.solve(matrix, np.eye(len(buses), dtype=complex))
    except np.linalg.LinAlgError as exc:
        raise Problem(f"{order} 次谐波导纳矩阵奇异，请检查电源阻抗或理想谐振") from exc
    cond = np.linalg.norm(matrix, np.inf) * np.linalg.norm(zbus, np.inf)
    check(math.isfinite(cond) and cond < 1e12,
          f"{order} 次谐波导纳矩阵病态，需核对阻尼和频率模型")
    return matrix, zbus


def harmonics(case, options):
    """Driving-point impedance and RMS voltage distortion, indexed by harmonic order."""
    check(isinstance(options, dict) and {"sources", "orders"} <= set(options)
          and set(options) <= {"sources", "orders", "currents", "impedances", "hz"},
          "谐波参数需包含 sources 和 orders，可选 currents、impedances、hz")
    orders, hz = options["orders"], number(options.get("hz", 50))
    check(isinstance(orders, list) and 1 <= len(orders) <= 50
          and all(type(n) is int and 2 <= n <= 100 and n % 3 for n in orders)
          and len(set(orders)) == len(orders),
          "请输入 1 至 50 个互不重复的整数阶次，范围 2 至 100，不支持三的倍数")
    check(hz > 0 and math.isfinite(hz * max(orders)), "工频频率无效")
    base, buses, _, edges, _ = prepare(case)
    index = {b["id"]: n for n, b in enumerate(buses)}
    physical = {b["id"]: index[b["id"]] for b in buses if not b.get("virtual")}
    check(physical, "缺少实体母线")
    gen = {b["id"] for b in buses if b["type"] != "PQ" or b["pg"] or b["qg"]}
    sources = _impedances(options["sources"], physical, "sources")
    check(gen <= set(sources), f"需为每个电源提供工频阻抗，尚缺 {sorted(gen - set(sources))}")
    loads = _impedances(options.get("impedances", {}), physical, "impedances")
    shunts = [*sources.items(), *loads.items()]
    check(all(b["gs"] >= 0 for b in buses), "不支持负电导")
    lines = []
    for e, i, j, *_ in edges:
        check(number(e.get("shift", 0)) == 0, "仅支持未移相的实变比网络")
        x, b = number(e["x"]), number(e.get("b", 0))
        check(x >= 0 and b >= 0, "不支持负串联电抗或负线路充电电纳")
        lines.append((i, j, number(e.get("r", 0)), x, b, number(e.get("tap", 1))))
    spectra = options.get("currents", {})
    check(isinstance(spectra, dict) and set(spectra) <= {str(h) for h in orders},
          "currents 键须为已指定阶次的十进制字符串")
    currents = {int(h): _pairs(inj, physical, f"{h} 次电流") for h, inj in spectra.items()}
    check(all(currents.values()), "没有电流数据的扫描阶次应从 currents 中略去")
    fundamental = solve(case) if currents else None
    u1 = {b["id"]: b["vm"] for b in fundamental["buses"]} if fundamental else {}
    rows = []
    rms = {key: 0.0 for key in physical}
    for h in sorted(orders):
        y, z = _network(h, buses, base, lines, shunts, index)
        inj = np.zeros(len(buses), dtype=complex)
        for key, val in currents.get(h, {}).items():
            inj[index[key]] = val
        voltages = None
        if h in currents:
            voltages = z @ inj
            residual = np.max(np.abs(y @ voltages - inj))
            check(np.isfinite(voltages).all() and residual <= 1e-8 * max(1, np.max(np.abs(inj))),
                  f"{h} 次电流回代超出误差范围")
        for key, n in physical.items():
            zth = complex(z[n, n])
            row = dict(bus=key, order=h, frequency_hz=h * hz, zth_re_pu=zth.real,
                       zth_im_pu=zth.imag, zth_pu=abs(zth), current_re_pu=None,
                       current_im_pu=None, vh_pu=None, vh_deg=None, distortion_pct=None,
                       u1_pu=u1.get(key))
            if voltages is not None:
                v, current = complex(voltages[n]), complex(inj[n])
                rms[key] = math.hypot(rms[key], abs(v))
                row.update(current_re_pu=current.real, current_im_pu=current.imag,
                           vh_pu=abs(v), vh_deg=math.degrees(math.atan2(v.imag, v.real)) if v else None,
                           distortion_pct=number(100 * abs(v) / u1[key]))
            rows.append(row)
    thdv = {key: number(100 * rms[key] / u1[key]) for key in physical} if currents else {}
    for row in rows:
        row["thdv_pct"] = thdv.get(row["bus"])
    return dict(model="balanced-harmonic-scan", base_mva=base, hz=hz,
                case_hash=fingerprint(case), orders=sorted(orders), injected_orders=sorted(currents),
                thdv_pct=thdv, rows=rows,
                warnings=["仅计给定电流的阶次。恒功率负荷不自动换算谐波阻抗。"]
                if currents else ["只扫描驱动点阻抗，未指定谐波电流，无法计算 THDv。"])
