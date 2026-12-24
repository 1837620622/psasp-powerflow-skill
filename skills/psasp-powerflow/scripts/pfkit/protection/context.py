"""Shared fault queries for setting calculations: extremes over modes, per protection."""
from __future__ import annotations

import math

from ..common import check
from ..short_circuit.batch import Study


def _fmt(value, digits=3):
    return None if value is None else round(value, digits)


class Context:
    def __init__(self, model, coeffs, *, modes=None, scan_step=0.05):
        self.model, self.k = model, coeffs
        self.study = Study(model, prefault_v=coeffs["prefault_v"])
        self.mode_names = modes or [m["name"] for m in model["modes"]]
        self.lines = {x["id"]: x for x in model["lines"]}
        self.transformers = {x["id"]: x for x in model["transformers"]}
        self.buses = {b["id"]: b for b in model["buses"]}
        self.prot = {p["id"]: p for p in model["protections"]}
        self.scan_step = scan_step
        self._cache = {}
        self.trace = []

    # ---- locations -------------------------------------------------------------
    def along(self, p, frac):
        """Location at frac of the protected line, measured from the relay end."""
        line = self.lines[p["line"]]
        f = frac if p["at"] == line["from"] else 1 - frac
        if f <= 1e-9:
            return line["from"]
        if f >= 1 - 1e-9:
            return line["to"]
        return f"{line['id']}@{f * 100:g}%"

    def modes_with(self, element_ids):
        return [m for m in self.mode_names
                if not set(element_ids) & set(self.study.mode(m)["out"])]

    # ---- fault queries ---------------------------------------------------------
    def fault(self, mode, location, ftype, zf=0.0, keep_complex=False):
        key = (mode, str(location), ftype, zf, keep_complex)
        if key not in self._cache:
            self._cache[key] = self.study.fault(mode, location, ftype, zf_ohm=zf, keep_complex=keep_complex)
        return self._cache[key]

    def through(self, p, result, quantity="imax_ka"):
        """Current measured by a line protection at its own bus."""
        parts = [b for b in result["branches"] if b["id"] == p["line"] or b["id"].split("#")[0] == p["line"]]
        if not parts:
            return 0.0
        for b in parts:
            if p["at"] in (b["i"], b["j"]):
                return b[quantity]
        return parts[0][quantity]

    def tr_side(self, tr, result, side="hv"):
        """Maximum phase current through a transformer on its hv or lv side."""
        for b in result["branches"]:
            if b["id"] == tr["id"]:
                return b["imax_ka"] if side == "hv" else b.get("j_imax_ka", 0.0)
        return 0.0

    def extreme(self, measure, locations, types, *, mode_kind="max", elements=(), label=""):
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
                    value = measure(self.fault(mode, loc, t))
                    if value is None:
                        continue
                    if best is None or (value > best[0] if mode_kind == "max" else value < best[0]):
                        best = (value, dict(mode=mode, location=str(loc), type=t))
        check(best is not None, f"{label} 没有可用的运行方式或故障点")
        self.trace.append(dict(item=label, value=_fmt(best[0], 4), **best[1], kind=mode_kind))
        return best

    # ---- structure -------------------------------------------------------------
    def downstream(self, p):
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
            lv = self.transformers[p["transformer"]]["lv"]
            return [q for q in self.model["protections"] if q.get("line") and q["at"] == lv]
        return []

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
