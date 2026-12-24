"""Sequence admittance matrices and their inverse, without third-party numerics."""
from __future__ import annotations

import copy

from ..common import Problem, check
from ..modeling import equipment
from ..modeling.topology import active

EPS = 1e-12


def invert(matrix):
    """Gauss-Jordan inverse with partial pivoting for small complex matrices."""
    n = len(matrix)
    a = [list(row) + [1 + 0j if i == j else 0j for j in range(n)] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < EPS:
            raise Problem("序网导纳矩阵奇异，检查孤岛、零阻抗支路或无接地点的零序网络")
        a[col], a[pivot] = a[pivot], a[col]
        p = a[col][col]
        row = a[col] = [v / p for v in a[col]]
        for r in range(n):
            if r != col and a[r][col] != 0:
                f = a[r][col]
                a[r] = [x - f * y for x, y in zip(a[r], row, strict=True)]
    return [row[n:] for row in a]


def split_line(model, line_id, fraction):
    """Copy the model with a temporary node at fraction (0..1) along the line, from its 'from' end."""
    check(0 < fraction < 1, "线路故障位置须在 0 与 1 之间，端点请用母线故障")
    new = copy.deepcopy(model)
    line = next((x for x in new["lines"] if x["id"] == line_id), None)
    check(line is not None, f"未知线路 {line_id}")
    node = f"{line_id}@{fraction * 100:g}%"
    kv = next(b["kv"] for b in new["buses"] if b["id"] == line["from"])
    new["buses"].append(dict(id=node, name=node, kv=kv, un_kv=kv, pt=None, temporary=True))
    second = dict(line, id=line_id + "#2", **{"from": node})
    for key in ("r1_ohm", "x1_ohm", "r0_ohm", "x0_ohm", "b1_us"):
        second[key] = line[key] * (1 - fraction)
        line[key] = line[key] * fraction
    second["length_km"] = line["length_km"] * (1 - fraction)
    line["length_km"] *= fraction
    line["to"] = node
    line["id"] = line_id + "#1"
    new["lines"].append(second)
    return new, node


class Network:
    """Three sequence Z-bus matrices for one model, mode and source level."""

    def __init__(self, model, mode, *, include_charging=False):
        self.model, self.mode = model, mode
        base = model["base_mva"]
        self.base = base
        self.buses = {b["id"]: b for b in model["buses"]}
        on = active(model, mode)
        opened = {(str(a), str(b)) for a, b in (mode or {}).get("open_ends", [])}
        if opened:
            lines = []
            for x in on["lines"]:
                x = dict(x)
                for end in ("from", "to"):
                    if (x["id"].split("#")[0], x[end]) in opened:
                        node = f"{x['id']}~开断~{x[end]}"
                        self.buses[node] = dict(id=node, name=node, kv=self.buses[x[end]]["kv"], temporary=True)
                        x[end] = node
                lines.append(x)
            on["lines"] = lines
        adj = {}
        for x in on["lines"]:
            adj.setdefault(x["from"], set()).add(x["to"])
            adj.setdefault(x["to"], set()).add(x["from"])
        for x in on["transformers"]:
            adj.setdefault(x["hv"], set()).add(x["lv"])
            adj.setdefault(x["lv"], set()).add(x["hv"])
        # Only buses connected to a source are energized; dead islands are left out.
        live, stack = set(), [x["bus"] for x in on["sources"] + on["generators"]]
        while stack:
            b = stack.pop()
            if b not in live:
                live.add(b)
                stack.extend(adj.get(b, ()))
        for kind, ends in (("lines", ("from", "to")), ("transformers", ("hv", "lv"))):
            on[kind] = [x for x in on[kind] if x[ends[0]] in live and x[ends[1]] in live]
        self.order = [b for b in self.buses if b in live]
        self.index = {b: i for i, b in enumerate(self.order)}
        n = len(self.order)
        check(n > 0, "当前运行方式下没有带电母线")
        y = {s: [[0j] * n for _ in range(n)] for s in (1, 2, 0)}
        self.branches = []

        def series(seq, a, b, z):
            if z is None:
                return
            check(abs(z) > EPS, "存在零阻抗支路，请合并母线或给出实际阻抗")
            i, j = self.index[a], self.index[b]
            v = 1 / z
            y[seq][i][i] += v
            y[seq][j][j] += v
            y[seq][i][j] -= v
            y[seq][j][i] -= v

        def shunt(seq, a, z):
            if z is None:
                return
            check(abs(z) > EPS, "电源或接地支路阻抗为零")
            y[seq][self.index[a]][self.index[a]] += 1 / z

        for x in on["lines"]:
            z = equipment.line(x, self.buses, base)
            for seq, zz in ((1, z["z1"]), (2, z["z1"]), (0, z["z0"])):
                series(seq, x["from"], x["to"], zz)
            if include_charging and z["b1"]:
                for seq in (1, 2):
                    for end in (x["from"], x["to"]):
                        y[seq][self.index[end]][self.index[end]] += complex(0, z["b1"] / 2)
            self.branches.append(dict(id=x["id"], kind="line", i=x["from"], j=x["to"], z1=z["z1"],
                                      z2=z["z1"], z0=z["z0"]))
        override = mode.get("neutral", {}) if mode else {}
        for x in on["transformers"]:
            z = equipment.transformer(x, base)
            series(1, x["hv"], x["lv"], z["z1"])
            series(2, x["hv"], x["lv"], z["z1"])
            hv_n = override.get(x["id"], x["hv_neutral"])
            zn_h = equipment.neutral_pu(hv_n, self.buses[x["hv"]]["kv"], base) \
                if x["hv_winding"] in ("YN", "ZN") else None
            zn_l = equipment.neutral_pu(x["lv_neutral"], self.buses[x["lv"]]["kv"], base) \
                if x["lv_winding"] in ("yn", "zn") else None
            hv_d, lv_d = x["hv_winding"] == "D", x["lv_winding"] == "d"
            z0 = z["z0"]
            zero = None
            if zn_h is not None and zn_l is not None:
                zero = "series"
                series(0, x["hv"], x["lv"], z0 + 3 * zn_h + 3 * zn_l)
            elif zn_h is not None and lv_d:
                zero = "hv-shunt"
                shunt(0, x["hv"], z0 + 3 * zn_h)
            elif zn_l is not None and hv_d:
                zero = "lv-shunt"
                shunt(0, x["lv"], z0 + 3 * zn_l)
            self.branches.append(dict(id=x["id"], kind="transformer", i=x["hv"], j=x["lv"], z1=z["z1"],
                                      z2=z["z1"], z0=z0 + 3 * zn_h + 3 * zn_l if zero == "series" else None,
                                      zero_path=zero, z0_shunt=(z0 + 3 * (zn_h if zero == "hv-shunt" else zn_l))
                                      if zero in ("hv-shunt", "lv-shunt") else None))
        self.injectors = []
        level = mode.get("source_level", "max") if mode else "max"
        for x in on["sources"]:
            z = equipment.source(x, level, base)
            shunt(1, x["bus"], z["z1"])
            shunt(2, x["bus"], z["z2"])
            shunt(0, x["bus"], z["z0"])
            self.injectors.append(dict(id=x["id"], kind="source", bus=x["bus"], **z))
        for x in on["generators"]:
            z = equipment.generator(x, base)
            shunt(1, x["bus"], z["z1"])
            shunt(2, x["bus"], z["z2"])
            shunt(0, x["bus"], z["z0"])
            self.injectors.append(dict(id=x["id"], kind="generator", bus=x["bus"], **z))
        self.y = y
        self.shift = self._shifts(on)
        self.z = {1: invert(y[1]), 2: invert(y[2])}
        self.z[0] = self._zero_inverse(y[0])

    def _shifts(self, on):
        """Positive-sequence angle of each bus relative to the first, from transformer clock numbers."""
        edges = {b: [] for b in self.order}
        for x in on["lines"]:
            edges[x["from"]].append((x["to"], 0.0))
            edges[x["to"]].append((x["from"], 0.0))
        for x in on["transformers"]:
            angle = -30.0 * x["clock"]
            edges[x["hv"]].append((x["lv"], angle))
            edges[x["lv"]].append((x["hv"], -angle))
        shift = {}
        self.shift_conflicts = []
        for start in self.order:
            if start in shift:
                continue
            shift[start] = 0.0
            stack = [start]
            while stack:
                k = stack.pop()
                for nxt, angle in edges[k]:
                    value = (shift[k] + angle) % 360.0
                    if nxt not in shift:
                        shift[nxt] = value
                        stack.append(nxt)
                    elif abs((shift[nxt] - value + 180) % 360 - 180) > 1e-6:
                        self.shift_conflicts.append(nxt)
        return shift

    def _zero_inverse(self, y0):
        """Buses without any zero-sequence path to ground are kept with infinite impedance."""
        n = len(self.order)
        grounded = set()
        adj = {i: set() for i in range(n)}
        for i in range(n):
            for j in range(n):
                if i != j and abs(y0[i][j]) > EPS:
                    adj[i].add(j)
            if abs(sum(y0[i])) > 1e-9:
                grounded.add(i)
        reach = set()
        for g in grounded:
            stack = [g]
            while stack:
                k = stack.pop()
                if k not in reach:
                    reach.add(k)
                    stack.extend(adj[k] - reach)
        keep = sorted(reach)
        self.zero_floating = [self.order[i] for i in range(n) if i not in reach]
        z = [[None] * n for _ in range(n)]
        if keep:
            sub = invert([[y0[i][j] for j in keep] for i in keep])
            for a, i in enumerate(keep):
                for b, j in enumerate(keep):
                    z[i][j] = sub[a][b]
        return z

    def zz(self, seq, a, b):
        i, j = self.index[a], self.index[b]
        return self.z[seq][i][j]
