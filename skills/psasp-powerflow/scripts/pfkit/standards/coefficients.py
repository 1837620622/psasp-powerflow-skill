"""Default setting coefficients with their allowed range and basis.

Values are a starting point only. Callers override any key, and the result
records whether each value came from the defaults or from the user.
"""
from __future__ import annotations

from collections.abc import Mapping

from ..common import Problem, check, number
from .references import DLT584, NOTICE, TEXTBOOK

# Each entry holds the default, the usual low and high bounds, a label and its basis.
DEFAULTS = {
    "krel_i1": (1.3, 1.2, 1.5, "电流Ⅰ段可靠系数", DLT584),
    "krel_i2": (1.1, 1.05, 1.2, "电流Ⅱ段配合系数", DLT584),
    "krel_i3": (1.2, 1.1, 1.3, "电流Ⅲ段可靠系数", DLT584),
    "kss": (1.5, 1.0, 3.0, "自启动系数", TEXTBOOK),
    "kre": (0.85, 0.8, 0.95, "电流继电器返回系数", TEXTBOOK),
    "dt": (0.3, 0.2, 0.5, "时间级差 Δt (s)，宜 0.3，微机保护不小于 0.2", DLT584 + " 5.5.5"),
    "t_i1": (0.0, 0.0, 0.1, "Ⅰ段动作时间 (s)", TEXTBOOK),
    "krel_0_1": (1.3, 1.3, 1.5, "零序Ⅰ段可靠系数（不应小于1.3）", DLT584 + " 7.2.1.4 c)"),
    "krel_0_2": (1.1, 1.1, 1.3, "零序Ⅱ、Ⅲ段配合系数", DLT584 + " 7.2.1 表1"),
    "i0_last_max_a": (300.0, 100.0, 300.0, "零序最末段一次动作电流上限 (A)", DLT584 + " 5.4.3、7.2.1.3 c)"),
    "krel_z1": (0.85, 0.7, 0.85, "距离Ⅰ段可靠系数", DLT584),
    "krel_z2": (0.8, 0.7, 0.85, "距离Ⅱ段可靠系数", DLT584),
    "krel_z2_transformer": (0.7, 0.7, 0.85, "距离Ⅱ段躲变压器对侧故障系数", "软件限值，使用前按项目核定"),
    "krel_z3": (1.2, 1.1, 1.3, "距离Ⅲ段可靠系数", DLT584),
    "phi_line_deg": (75.0, 60.0, 89.0, "线路阻抗角 (°)，默认由参数计算", TEXTBOOK),
    "phi_load_deg": (25.8, 10.0, 45.0, "负荷阻抗角 (°)", TEXTBOOK),
    "load_voltage_factor": (0.9, 0.85, 0.95, "最低运行电压系数", TEXTBOOK),
    "krel_diff": (1.3, 1.2, 1.5, "差动可靠系数", DLT584),
    "idiff_min_ie": (0.4, 0.2, 0.6, "差动最小动作电流 (Ie 倍数)", DLT584),
    "idiff_slope": (0.5, 0.3, 0.7, "比率制动系数", DLT584),
    "idiff_fast_ie": (6.0, 4.0, 8.0, "差动速断 (Ie 倍数)", DLT584),
    "inrush_2nd": (0.15, 0.12, 0.2, "二次谐波制动比", DLT584),
    "krel_tbak": (1.2, 1.15, 1.3, "变压器后备过流可靠系数", DLT584),
    "u_low_pu": (0.7, 0.5, 0.75, "复压闭锁低电压 (Un 倍数)", DLT584),
    "u2_pu": (0.07, 0.04, 0.08, "复压闭锁负序电压 (Un 倍数)", DLT584),
    "t_deion": (0.3, 0.15, 0.5, "故障点去游离时间 (s)", TEXTBOOK),
    "t_margin": (0.4, 0.3, 0.6, "重合闸裕度时间 (s)", TEXTBOOK),
    "t_breaker": (0.06, 0.03, 0.1, "断路器跳闸时间 (s)", TEXTBOOK),
    "t_arc_min": (1.0, 0.5, 3.0, "单侧电源线路重合闸最小时间 (s)", DLT584),
    "t_accel": (0.1, 0.0, 0.2, "后加速动作时间 (s)", DLT584 + " 7.2.1 表1（躲三相不同步时带 0.1 s）"),
    "krel_bus": (1.5, 1.3, 2.0, "母差可靠系数", DLT584),
    "kbus_slope": (0.5, 0.3, 0.8, "母差比率制动系数", DLT584),
    "krel_pilot": (1.5, 1.3, 2.0, "纵联差动躲电容电流可靠系数", DLT584),
    "prefault_v": (1.0, 0.9, 1.1, "故障前电压 (pu)", TEXTBOOK),
}

# Sensitivity criteria. Length bands in km: (upper_km, value).
CRITERIA = {
    # DL/T 584-2017: 20 km 以下不小于 1.5，20～50 km 不小于 1.4，50 km 以上不小于 1.3（“以下”含本数）。
    "ksen_i2": [(20, 1.5), (50, 1.4), (float("inf"), 1.3)],
    "ksen_i3_near": [(float("inf"), 1.5)],
    "ksen_i3_remote": [(float("inf"), 1.2)],
    "ksen_0_2": [(20, 1.5), (50, 1.4), (float("inf"), 1.3)],
    "ksen_z2": [(20, 1.5), (50, 1.4), (float("inf"), 1.3)],
    "ksen_z3_near": [(float("inf"), 1.5)],
    "ksen_z3_remote": [(float("inf"), 1.2)],
    "ksen_diff": [(float("inf"), 2.0)],
    "ksen_tbak_near": [(float("inf"), 1.5)],
    "ksen_tbak_remote": [(float("inf"), 1.2)],
    "ksen_bus": [(float("inf"), 2.0)],
    "ksen_pilot": [(float("inf"), 2.0)],
    "i1_min_range": [(float("inf"), 0.15)],
}


def _bands(key, rows):
    check(isinstance(rows, (list, tuple)) and rows, f"{key} 须提供非空的判据分段表")
    bands = []
    lower = 0.0
    for index, row in enumerate(rows, 1):
        label = f"{key} 第 {index} 段"
        check(isinstance(row, (list, tuple)) and len(row) == 2, f"{label} 须为 [里程上限, 判据值]")
        upper, value = row
        # A deliberate final infinity is the existing catch-all convention.
        # Numerical overflow such as 1e999 must never create a catch-all band.
        unbounded = str(upper).strip().lower() in {"inf", "+inf", "infinity", "+infinity"}
        try:
            upper = float("inf") if unbounded and index == len(rows) else number(upper)
            value = number(value)
        except ValueError as exc:
            raise Problem(f"{label} 需要有效数字，只有最后一段的里程上限可为正无穷") from exc
        check(upper > lower, f"{label} 里程上限须为正且严格递增")
        check(value > 0, f"{label} 判据值须为正数")
        # The final band extends beyond its stated end. Check every built-in
        # band that overlaps the custom interval, including misaligned breaks.
        end = float("inf") if index == len(rows) else upper
        start = 0.0
        for stop, floor in CRITERIA[key]:
            if lower < stop and end > start:
                check(value >= floor, f"{label} 在 {start:g}～{stop:g} km 内不得低于 {floor:g}")
            start = stop
        if key == "i1_min_range":
            check(value <= 1.0, f"{label} 范围比例不得超过 1")
        bands.append((upper, value))
        lower = upper
    return bands


class Coefficients:
    """Resolved values plus where each came from."""

    def __init__(self, overrides=None, criteria=None):
        check(overrides is None or isinstance(overrides, Mapping), "coefficients 须为系数对象")
        overrides = dict(overrides or {})
        unknown = set(overrides) - set(DEFAULTS)
        check(not unknown, f"未知整定系数 {sorted(unknown)}")
        self.values, self.records = {}, []
        for key, (default, low, high, text, basis) in DEFAULTS.items():
            if key in overrides:
                value = number(overrides[key])
                if key.startswith("krel_") or key in ("dt", "i0_last_max_a"):
                    check(low <= value <= high, f"{key} {text} {value} 超出允许范围 {low}～{high}")
                else:
                    check(low * 0.5 <= value <= high * 2,
                          f"{key} {text} {value} 明显超出常用范围 {low}～{high}")
                origin = "user"
            else:
                value, origin = default, "default"
            self.values[key] = value
            self.records.append(dict(key=key, name=text, value=value, low=low, high=high,
                                     origin=origin, basis=basis,
                                     within_range=low <= value <= high))
        check(criteria is None or isinstance(criteria, Mapping), "criteria 须为判据对象")
        crit = dict(criteria or {})
        unknown = set(crit) - set(CRITERIA)
        check(not unknown, f"未知校验判据 {sorted(map(str, unknown))}")
        self.criteria = {k: _bands(k, crit[k]) if k in crit else list(v) for k, v in CRITERIA.items()}
        self.notice = NOTICE

    def __getitem__(self, key):
        return self.values[key]

    def required(self, key, length_km=0.0):
        for upper, value in self.criteria[key]:
            if length_km <= upper:
                return value
        return self.criteria[key][-1][1]

    def table(self):
        return list(self.records)
