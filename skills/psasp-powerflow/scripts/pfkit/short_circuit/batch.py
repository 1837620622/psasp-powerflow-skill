"""Independent short-circuit study over operating modes, locations and fault types."""
from __future__ import annotations

import re

from ..common import check, number
from ..modeling.topology import active, islands
from . import fault as F
from .sequence import Network, split_line

_LOC = re.compile(r"^(?P<line>.+?)@(?P<pct>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)%$")


def format_pct(frac: float) -> str:
    """将 0~1 分数格式化为不含科学计数法的百分比文本。"""
    text = f"{frac * 100:.9f}".rstrip("0").rstrip(".")
    return text if text and text != "-0" else "0"


def parse_location(model, value):
    """Bus id, 'L1@50%' or {'line': 'L1', 'position': 0.5}. Returns (bus or None, line, fraction)."""
    buses = {b["id"] for b in model["buses"]}
    lines = {x["id"]: x for x in model["lines"]}
    if isinstance(value, dict):
        lid = str(value.get("line", ""))
        check(lid in lines, f"未知线路 {lid}")
        frac = number(value.get("position", 0.5))
        check(0 <= frac <= 1, "字典形式 position 须为 0 至 1 的分数")
        return _endpoint(lines[lid], lid, frac)
    text = str(value).strip()
    if text in buses:
        return text, None, None
    m = _LOC.match(text)
    check(m and m.group("line") in lines, f"无法识别的故障位置 {value!r}，用母线编号或 线路@百分比")
    return _endpoint(lines[m.group("line")], m.group("line"), number(m.group("pct")) / 100)


def _endpoint(line, lid, frac):
    check(0 <= frac <= 1, "线路故障位置须在 0% 至 100%")
    if frac <= 1e-9:
        return line["from"], lid, 0.0
    if frac >= 1 - 1e-9:
        return line["to"], lid, 1.0
    return None, lid, frac


class Study:
    """Memoized sequence networks for one model."""

    def __init__(self, model, *, prefault_v=1.0, include_charging=False):
        self.model = model
        self.prefault_v = F.prefault_voltage(prefault_v)
        check(isinstance(include_charging, bool), "include_charging 必须为布尔值")
        self.include_charging = include_charging
        self.modes = {m["name"]: m for m in model["modes"]}
        self._nets = {}
        self._active_lines = {}

    def mode(self, name):
        check(name in self.modes, f"未知运行方式 {name}")
        return self.modes[name]

    def active_lines(self, mode_name):
        if mode_name not in self._active_lines:
            on = active(self.model, self.mode(mode_name))
            self._active_lines[mode_name] = {x["id"]: x for x in on["lines"]}
        return self._active_lines[mode_name]

    def network(self, mode_name, line=None, frac=None):
        key = (mode_name, line, frac)
        if key not in self._nets:
            model, node = self.model, None
            if line is not None and frac is not None:
                check(any(x["id"] == line for x in model["lines"]), f"未知线路 {line}")
                check(line in self.active_lines(mode_name), f"线路 {line} 在 {mode_name} 停运")
                model, node = split_line(self.model, line, frac)
            self._nets[key] = (Network(model, self.mode(mode_name), include_charging=self.include_charging), node)
        return self._nets[key]

    def fault(self, mode_name, location, ftype, *, zf_ohm=0.0, observe=None, keep_complex=False):
        bus, line, frac = parse_location(self.model, location)
        if bus is None:
            net, node = self.network(mode_name, line, frac)
            bus = node
        else:
            if line is not None:
                check(line in self.active_lines(mode_name), f"线路 {line} 在 {mode_name} 停运")
            net, _ = self.network(mode_name)
        result = F.solve(net, bus, ftype, zf_ohm=zf_ohm, prefault_v=self.prefault_v, observe=observe,
                         keep_complex=keep_complex)
        result.update(mode=mode_name, location=str(location) if not isinstance(location, dict)
                      else f"{line}@{format_pct(frac)}%", line=line, position=frac)
        return result

    def energized(self, mode_name, bus):
        net, _ = self.network(mode_name)
        return bus in net.index


def _positions(values):
    check(isinstance(values, list), "线路故障位置须为列表")
    positions = [number(p) for p in values]
    check(all(0 <= p <= 100 for p in positions), "线路故障位置须在 0% 至 100%")
    return positions


def run(model, options):
    opt = dict(options or {})
    allowed = {"modes", "types", "buses", "lines", "positions", "zf_ohm", "prefault_v", "include_charging",
               "voltages"}
    check(set(opt) <= allowed, f"短路计算选项只接受 {sorted(allowed)}")
    record_voltages = opt.get("voltages", True)
    check(isinstance(record_voltages, bool), "voltages 必须为布尔值")
    study = Study(model, prefault_v=opt.get("prefault_v", 1.0),
                  include_charging=opt.get("include_charging", False))
    modes = opt.get("modes", list(study.modes))
    check(isinstance(modes, list) and modes and all(isinstance(m, str) for m in modes)
          and len(set(modes)) == len(modes), "modes 须为非空且无重复的运行方式列表")
    for m in modes:
        study.mode(m)
    requested_types = opt.get("types", list(F.TYPES))
    check(isinstance(requested_types, list) and requested_types, "types 须为非空的故障类型列表")
    types = [F.kind(t) for t in requested_types]
    check(len(set(types)) == len(types), "故障类型重复")
    buses = opt.get("buses", "all")
    check(buses == "all" or isinstance(buses, list), "buses 须为 all 或故障位置列表")
    locations = [b["id"] for b in model["buses"] if not b.get("internal")] if buses == "all" else list(buses)
    positions = _positions(opt.get("positions", []))
    lines = opt.get("lines", {})
    check(isinstance(lines, dict), "lines 须为 {线路编号: [位置...]}")
    unknown = set(lines) - {x["id"] for x in model["lines"]}
    check(not unknown, f"未知线路 {sorted(map(str, unknown))}")
    for x in model["lines"]:
        for p in _positions(lines.get(x["id"], [])) + positions:
            frac = p / 100.0
            endpoint, _, frac = _endpoint(x, x["id"], frac)
            if endpoint is None or endpoint not in locations:
                locations.append(f"{x['id']}@{format_pct(frac)}%")
    zfs = opt.get("zf_ohm", 0.0)
    zfs = [F.fault_resistance(z) for z in (zfs if isinstance(zfs, list) else [zfs])]
    check(zfs and len(set(zfs)) == len(zfs), "过渡电阻列表为空或重复")
    requested = len(modes) * len(locations) * len(types) * len(zfs)
    check(0 < requested <= 20000, "单次短路批量须为 1 至 20000 项")
    parsed = [parse_location(model, loc) for loc in locations]
    check(len(set(parsed)) == len(locations), "故障位置重复")
    faults, branches, voltages, skipped = [], [], [], []
    for mode in modes:
        on = study.active_lines(mode)
        live = {b for group in islands(model, study.mode(mode)) if group["energized"] for b in group["buses"]}
        for loc, (bus, line, _) in zip(locations, parsed, strict=True):
            if line is not None and line not in on:
                skipped.append(dict(mode=mode, location=loc, reason="线路停运"))
                continue
            # In-service lines join their endpoints in the same island.
            if line is not None and on[line]["from"] not in live:
                skipped.append(dict(mode=mode, location=loc, reason="线路在该方式下不带电"))
                continue
            if bus is not None and bus not in live:
                skipped.append(dict(mode=mode, location=loc, reason="母线在该方式下不带电"))
                continue
            for ftype in types:
                for zf in zfs:
                    r = study.fault(mode, loc, ftype, zf_ohm=zf)
                    r.pop("_complex", None)
                    label = r["location"]
                    key = f"{mode}|{label}|{ftype}|{zf!r}"
                    faults.append(dict(key=key, mode=mode, location=label, type=ftype, type_name=r["type_name"],
                                       zf_ohm=zf, kv_base=r["kv_base"], fault_ka=r["fault_ka"],
                                       ia_ka=r["ia_ka"], ib_ka=r["ib_ka"], ic_ka=r["ic_ka"],
                                       i1_ka=r["i1_ka"], i2_ka=r["i2_ka"], i0_ka=r["i0_ka"], i3i0_ka=r["i3i0_ka"],
                                       sk_mva=r["sk_mva"], z1_pu=r["z1_pu"]["mag"],
                                       z0_pu=r["z0_pu"]["mag"] if r["z0_pu"] else None))
                    for br in r["branches"]:
                        branches.append(dict(key=key, mode=mode, location=label, type=ftype, branch=br["id"],
                                             i=br["i"], j=br["j"], imax_ka=br["imax_ka"], ia_ka=br["ia_ka"],
                                             ib_ka=br["ib_ka"], ic_ka=br["ic_ka"], i1_ka=br["i1_ka"],
                                             i2_ka=br["i2_ka"], i3i0_ka=br["i3i0_ka"],
                                             i_to_j=br["direction_i_to_j"]))
                    if record_voltages:
                        for name, v in r["voltages"].items():
                            voltages.append(dict(key=key, bus=name, va=v["va"], vb=v["vb"], vc=v["vc"],
                                                 v1=v["v1"], v2=v["v2"], v0=v["v0"]))
    return dict(source="theory-python", ok=bool(faults), requested=requested, completed=len(faults),
                skipped_fault_count=requested - len(faults), method="对称分量法 + 节点阻抗矩阵", modes=modes, types=types,
                prefault_v=study.prefault_v, faults=faults, branch_currents=branches,
                bus_voltages=voltages, skipped=skipped,
                assumptions=model["assumptions"] + [
                    "故障前各节点电压取同一标幺值，忽略负荷电流和线路充电（可选计入）",
                    "各电压等级取平均额定电压为基准，变压器变比取基准电压比",
                    "支路 I→J 方向按正序电流在故障前电压方向上的投影判定，投影接近零时无法判定，方向留空",
                    ("已计入平行线路零序互感（全线平行、两两成对）" if model.get("mutuals")
                     else "模型未给零序互感 mutuals，按平行线路间无互感计算"),
                ])
