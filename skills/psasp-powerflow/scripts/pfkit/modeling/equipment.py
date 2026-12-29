"""Per-unit sequence impedances on the system base. Base voltage is each bus kv."""
from __future__ import annotations

import math


def z_base(kv, base_mva):
    return kv * kv / base_mva


def i_base_ka(kv, base_mva):
    return base_mva / (math.sqrt(3) * kv)


def line(item, buses, base_mva):
    zb = z_base(buses[item["from"]]["kv"], base_mva)
    return dict(z1=complex(item["r1_ohm"], item["x1_ohm"]) / zb,
                z0=complex(item["r0_ohm"], item["x0_ohm"]) / zb,
                b1=item.get("b1_us", 0.0) * 1e-6 * zb, zb=zb)


def transformer(item, base_mva):
    zk = item["uk_pct"] / 100.0
    if zk <= 0:
        # A star-equivalent winding of a three-winding transformer may carry a small negative reactance.
        z1 = complex(0, zk) * base_mva / item["sn_mva"]
        return dict(z1=z1, z0=z1 * item.get("x0_x1", 1.0))
    rk = min(item.get("pk_kw", 0.0) / 1000.0 / item["sn_mva"], zk * 0.999)
    xk = math.sqrt(max(zk * zk - rk * rk, 0.0))
    z1 = complex(rk, xk) * base_mva / item["sn_mva"]
    return dict(z1=z1, z0=z1 * item.get("x0_x1", 1.0))


def neutral_pu(neutral, kv, base_mva):
    """None means open neutral, otherwise impedance in pu (0 for solid)."""
    if neutral == "open":
        return None
    if neutral == "solid":
        return 0j
    return complex(neutral["ohm"], 0) / z_base(kv, base_mva)


def source(item, level, base_mva):
    sk = item["sk_max_mva"] if level == "max" else item["sk_min_mva"]
    rx = item.get("r_x", 0.0)
    x1 = (base_mva / sk) / math.hypot(1.0, rx)
    z1 = complex(rx * x1, x1)
    x0 = item.get("x0_max_pu") if level == "max" else item.get("x0_min_pu")
    z0 = complex(0, x0) if x0 is not None else z1 * item.get("x0_x1", 1.0)
    return dict(z1=z1, z2=z1, z0=z0 if item.get("grounded", True) else None)


def generator(item, base_mva):
    k = base_mva / item["sn_mva"]
    z0 = complex(0, item["x0"] * k) if item.get("grounded") and item.get("x0") is not None else None
    return dict(z1=complex(0, item["xd2"] * k), z2=complex(0, item["x2"] * k), z0=z0)
