"""Shared fault queries for setting calculations: extremes over modes, per protection."""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..common import Problem, check
from ..modeling.topology import active
from ..short_circuit.batch import Study, format_pct, parse_location


@dataclass(frozen=True)
class WindingPath:
    transformer: dict
    partner: str | None
    side: str
    opposite: str
    elements: tuple[str, ...]

    @property
    def bus(self):
        return self.transformer[self.opposite]

    @property
    def label(self):
        return {"hv": "高压侧", "mv": "中压侧", "lv": "低压侧"}[self.opposite]

    @property
    def uk(self):
        pair = "".join(sorted([self.side[0], self.opposite[0]], key="hml".index))
        return self.transformer.get(f"uk_{pair}_pct", self.transformer["uk_pct"])


class NoAvailableFault(Problem):
    """All applicable cases were unavailable, dead or had no measurable current."""


def _fmt(value, digits=3):
    return None if value is None else round(value, digits)


class Context:
    def __init__(self, model, coeffs, *, modes=None, scan_step=0.05):
        self.model, self.k = model, coeffs
        self.study = Study(model, prefault_v=coeffs["prefault_v"])
        self.mode_names = modes or [m["name"] for m in model["modes"]]
        self.lines = {x["id"]: x for x in model["lines"]}
        self.transformers = {x["id"]: x for x in model["transformers"] if not x.get("parent")}
        for t in model.get("transformers3", []):
            # A three-winding unit is seen from its high-voltage side through the H winding branch.
            self.transformers[t["id"]] = dict(t, far=[t["mv"], t["lv"]],
                                              uk_pct=min(t["uk_hm_pct"], t["uk_hl_pct"]))
        self.buses = {b["id"]: b for b in model["buses"]}
        self.prot = {p["id"]: p for p in model["protections"]}
        self.scan_step = scan_step
        self._cache = {}
        self._online = {}
        self.trace = []
        self.cut, self.cut_notes = set(), []
        self.sequential = []

    # ---- locations -------------------------------------------------------------
    def along(self, p, frac):
        """Location at frac of the protected line, measured from the relay end."""
        line = self.lines[p["line"]]
        f = frac if p["at"] == line["from"] else 1 - frac
        if f <= 1e-9:
            return line["from"]
        if f >= 1 - 1e-9:
            return line["to"]
        return f"{line['id']}@{format_pct(f)}%"

    def _online_ids(self, name):
        if name not in self._online:
            equipment = active(self.model, self.study.mode(name))
            ids = {x["id"] for group in equipment.values() for x in group}
            # Transformer protection measures the high-voltage branch of a three-winding unit.
            ids.update(x["parent"] for x in equipment["transformers"] if x.get("winding") == "H")
            self._online[name] = ids
        return self._online[name]

    def modes_with(self, element_ids):
        required = set(element_ids)
        return [m for m in self.mode_names if required <= self._online_ids(m)]

    def protection_modes(self, *protections):
        elements = (p.get("line") or p.get("transformer") for p in protections)
        return self.modes_with(x for x in elements if x is not None)

    # ---- fault queries ---------------------------------------------------------
    def fault(self, mode, location, ftype, zf=0.0, keep_complex=False):
        key = (mode, str(location), ftype, zf, keep_complex)
        if key not in self._cache:
            self._cache[key] = self.study.fault(mode, location, ftype, zf_ohm=zf, keep_complex=keep_complex)
        return self._cache[key]

    def through(self, p, result, quantity="imax_ka"):
        """Current measured by a line protection at its own bus."""
        parts = [b for b in result["branches"] if b["id"] == p["line"] or b["id"].split("#")[0] == p["line"]]
        for b in parts:
            if p["at"] in (b["i"], b["j"]):
                return b[quantity]
        # A split line may still carry fault current at the opposite terminal.
        return 0.0

    def tr_side(self, tr, result, side="hv"):
        """Maximum phase current through a transformer on its hv or lv side."""
        winding = tr.get("windings", {}).get(side[0].upper(), tr["id"])
        for b in result["branches"]:
            if b["id"] == winding:
                return b["imax_ka"] if side == "hv" else b.get("j_imax_ka", 0.0)
        return 0.0

    def extreme(self, measure, locations, types, *, mode_kind="max", elements=(), label="", keep_complex=False):
        """Max (or min) of measure(result) over modes where elements are in service.

        locations: callable(mode) -> list, or a list. Returns (value, where) with where a dict.
        """
        best = None
        for mode in self.modes_with(elements):
            locs = locations(mode) if callable(locations) else locations
            for loc in locs:
                bus = loc if loc in self.buses else None
                if bus is not None and not self.study.energized(mode, bus):
                    continue
                for t in types:
                    fault_res = self.fault(mode, loc, t, keep_complex=True) if keep_complex else self.fault(mode, loc, t)
                    value = measure(fault_res)
                    if value is None:
                        continue
                    if mode_kind == "min" and value < 1e-6:
                        # No current at all: no source behind the relay in this mode. DL/T 584-2017
                        # 7.1.6 lets such a case be checked as sequential tripping after the far end opens.
                        self.sequential.append(dict(item=label, mode=mode, location=str(loc), type=t))
                        continue
                    if best is None or (value > best[0] if mode_kind == "max" else value < best[0]):
                        best = (value, dict(mode=mode, location=str(loc), type=t))
        if best is None:
            raise NoAvailableFault(f"{label} 没有可用的运行方式或故障点")
        self.trace.append(dict(item=label, value=_fmt(best[0], 4), **best[1], kind=mode_kind))
        return best

    def _open_terminal(self, base, name, line, end):
        original = self.study.mode(base)
        opened = [*original.get("open_ends", []), [line, end]]
        mode = dict(original, name=name, open_ends=opened)
        check(self.study.modes.setdefault(name, mode) == mode, f"模拟断开方式与已有方式重名 {name}")

    def end_min(self, p, measure, types, label):
        """Check each in-service mode, including weak feeds, before taking a minimum."""
        far, spot = p["far"], self.along(p, 0.999)
        best = None
        for base in self.modes_with([p["line"]]):
            if not self.study.energized(base, far):
                continue
            for kind in types:
                value = measure(self.fault(base, far, kind))
                if value is None:
                    continue
                where = dict(mode=base, location=far, type=kind)
                if value < 1e-6:
                    # The line side of the far breaker is approximated by a point
                    # just inside the line. Do not open it for other modes or faults.
                    name = f"{base}｜{p['line']} {far} 侧先跳"
                    self._open_terminal(base, name, p["line"], far)
                    _, line, frac = parse_location(self.model, spot)
                    net, node = self.study.network(name, line, frac)
                    if node not in net.index:
                        self.sequential.append(dict(item=label, **where, checked_at=spot, status="DEENERGIZED"))
                        continue
                    fault_after = self.fault(name, spot, kind)
                    value = measure(fault_after)
                    if (value is not None and value <= 1e-6 and kind in ("1ph", "2phg")
                            and (not fault_after.get("zero_path") or fault_after.get("i3i0_ka", 0.0) <= 1e-6)):
                        self.sequential.append(dict(item=label, **where, checked_at=spot, status="NO_ZERO_PATH"))
                        continue
                    check(value is not None and value > 1e-6, f"{label} 在 {name} 后仍无有效故障电流")
                    self.sequential.append(dict(item=label, **where, checked_at=spot, status="EVALUATED", current_ka=value))
                    where = dict(mode=name, location=spot, type=kind, sequential=True)
                if best is None or value < best[0]:
                    best = value, where
        check(best is not None, f"{label} 在各运行方式及相继动作下都没有故障电流，请检查电源和断口状态")
        suffix = "（相继动作）" if best[1].get("sequential") else ""
        self.trace.append(dict(item=label + suffix, value=_fmt(best[0], 4), **best[1], kind="min"))
        return best

    # ---- structure -------------------------------------------------------------
    def downstream(self, p):
        return [q for q in self._downstream(p)
                if (p["id"], q["id"]) not in self.cut and self.protection_modes(p, q)]

    def transformer_paths(self, p):
        """Only use faults while both windings and the protected line are in service."""
        partners = {q["transformer"]: q["id"] for q in self.downstream(p) if q.get("transformer")}
        for tid, tr in self.transformers.items():
            sides = [k for k in ("hv", "mv", "lv") if tr.get(k)]
            side = next((key for key in sides if tr[key] == p["far"]), None)
            if side is None:
                if tid not in partners:
                    continue
                side = "hv"  # Explicit downstream high-side relay outside the immediate bus.
            for opposite in sides:
                if opposite == side:
                    continue
                elements = (p["line"], tid)
                if tr.get("windings"):
                    elements = (p["line"], tr["windings"][side[0].upper()], tr["windings"][opposite[0].upper()])
                if self.modes_with(elements):
                    yield WindingPath(tr, partners.get(tid), side, opposite, elements)

    def missing_feeders(self, p, down, kind):
        """A grading cut is reviewed separately. A missing outgoing relay is not a cut."""
        covered = set()
        for q in self.downstream(p):
            if q.get("line") and q["at"] == p["far"]:
                stages = down.get(q["id"], {}).get(kind, {}).get("stages", [])
                if stages and not stages[0].get("skipped"):
                    covered.add(q["line"])
        # A cut can only be left to the separate replay if some real constraint remains.
        if covered or any(self.transformer_paths(p)):
            for a, b in self.cut:
                q = self.prot[b]
                if a == p["id"] and q.get("line") and (
                        kind in q["types"] or (kind == "overcurrent" and "directional" in q["types"])):
                    covered.add(q["line"])
        return sorted(lid for lid, line in self.lines.items()
                      if lid != p["line"] and lid not in covered and p["far"] in (line["from"], line["to"])
                      and self.modes_with([p["line"], lid]))

    def backup_gap(self, p):
        missing = sorted({path.transformer["id"] for path in self.transformer_paths(p) if path.partner is None})
        if missing:
            return f"变压器 {'、'.join(missing)} 缺少可用于当前送电方向的下级保护，Ⅲ段后备时间配合未完成"

    def _downstream(self, p):
        if p.get("downstream"):
            out = []
            for pid in p["downstream"]:
                check(pid in self.prot, f"保护 {p['id']} 的下级保护 {pid} 不存在")
                out.append(self.prot[pid])
            return out
        if "line" in p:
            far = p["far"]
            out = [q for q in self.model["protections"] if q.get("line") and q["at"] == far and q["line"] != p["line"]]
            out += [q for q in self.model["protections"] if q.get("transformer")
                    and self.transformers[q["transformer"]]["hv"] == far]
            return out
        if "transformer" in p:
            far = set(self.far_buses(self.transformers[p["transformer"]]))
            return [q for q in self.model["protections"] if q.get("line") and q["at"] in far]
        return []

    def far_buses(self, tr):
        """Buses beyond a transformer seen from its high-voltage side."""
        return list(tr.get("far") or [tr["lv"]])

    def partner(self, line_id):
        """The zero-sequence coupled partner line and its mutual, if any."""
        for mu in self.model.get("mutuals", []):
            if line_id in mu["pair"]:
                return (mu["pair"][1] if mu["pair"][0] == line_id else mu["pair"][0]), mu
        return None, None

    def open_end_modes(self, line_id):
        """Synthetic modes with the partner line open at one end, and the fault spot at that open end.

        DL/T 584-2017 7.2.1.4 a): for parallel lines with zero-sequence mutual, the out-of-zone fault
        for zero-sequence stage I may lie at the open breaker of the other line.
        """
        other, _ = self.partner(line_id)
        if other is None:
            return []
        line = self.lines[other]
        out = []
        for base in self.modes_with([line_id, other]):
            for end, spot in ((line["to"], f"{other}@99.9%"), (line["from"], f"{other}@0.1%")):
                name = f"{base}｜{other} {end} 侧断开"
                self._open_terminal(base, name, other, end)
                _, lid, frac = parse_location(self.model, spot)
                net, node = self.study.network(name, lid, frac)
                if node in net.index:
                    out.append((name, spot))
        return out

    def line_ohm(self, line_id):
        x = self.lines[line_id]
        return complex(x["r1_ohm"], x["x1_ohm"]), complex(x["r0_ohm"], x["x0_ohm"])

    def tr_ohm(self, tr, side="hv"):
        kv = self.buses[tr[side]]["kv"]
        zk = tr["uk_pct"] / 100 * kv * kv / tr["sn_mva"]
        return zk

    def ct(self, p):
        return p.get("ct")["ratio"] if p.get("ct") else None

    def pt(self, p):
        if p.get("pt"):
            return p["pt"]["ratio"], False
        un = self.buses[p["at"]]["un_kv"]
        return un / 0.1, True

    def i_rated(self, tr, side):
        un = self.buses[tr[side]]["un_kv"]
        return tr["sn_mva"] / (math.sqrt(3) * un)

    def length(self, p):
        return self.lines[p["line"]]["length_km"] if "line" in p else 0.0
