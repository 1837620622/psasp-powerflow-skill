"""Check the packaged split-bus example in physical phase coordinates.

An independent complex KCL/KVL system in kV, kA and ohms is compared to the
repository's sequence-network solution. This is a synthetic regression check,
not a PSASP run. The reference is limited to this fixed circuit, 1 pu pre-fault
voltage, no load or charging current, and zero fault resistance.
"""

from __future__ import annotations

import argparse
import cmath
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
EXAMPLE = SKILL / "assets" / "options" / "grid-mutual-3w-pass.json"
sys.path.insert(0, str(SKILL / "scripts"))

# Only run() uses the implementation being checked.
from pfkit.modeling.network import normalize
from pfkit.short_circuit.batch import Study

# A different circuit requires a separate review of the reference assumptions.
EXPECTED = "9c0a237765e4526d185ae47795a369633d6b0f3885c40c4f3a9cad50a0b15e89"
CURRENT_LIMIT = 1e-8
RESIDUAL_LIMIT = 1e-9
PHASES = range(3)
A, B, C = (1, 0, 0), (0, 1, 0), (0, 0, 1)
FAULTS = {"3ph": (A, B, C), "2ph": ((0, 1, -1),), "1ph": (A,), "2phg": (B, C)}


@dataclass(frozen=True)
class Branch:
    start: str | None
    end: str | None
    positive: complex
    zero: complex
    fraction: float = 1.0
    emf: tuple = (0, 0, 0)


def _solve(rows):
    """Gaussian elimination with partial pivoting, retaining rows for a residual check."""
    m = [row.copy() for row in rows]
    n = len(rows)
    for i in range(n):
        pivot = max(range(i, n), key=lambda r, col=i: abs(m[r][col]))
        m[i], m[pivot] = m[pivot], m[i]
        head = m[i]
        if abs(head[i]) < 1e-14:
            raise ValueError("Singular phase-domain circuit")
        for row in m[i + 1 :]:
            if row[i]:
                f = row[i] / head[i]
                for j in range(i + 1, n + 1):
                    row[j] -= f * head[j]
    x = [0j] * n
    for i in reversed(range(n)):
        row = m[i]
        x[i] = (row[-1] - sum(row[j] * x[j] for j in range(i + 1, n))) / row[i]
    residuals = [abs(sum(row[j] * x[j] for j in range(n)) - row[-1]) for row in rows]
    if not all(math.isfinite(error) for error in residuals):
        raise ValueError("Non-finite phase-domain solution")
    return x, residuals


def _circuit(raw, mode, location, voltage):
    """Retain a single uninterrupted companion circuit when the fault splits its neighbour."""
    side, sep, percent = location.partition("@")
    branches, members = [], {}
    nodes = [b["id"] for b in raw["buses"] if b["kv"] == voltage]
    if sep:
        nodes.append(location)
    for line in raw["lines"]:
        lid = line["id"]
        start, end = line["from"], line["to"]
        if lid in mode.get("out", []):
            if lid not in mode.get("grounded_out", []):
                continue
            start = end = None  # Both physical ends grounded, no third ground at the split.
        path = [(start, end, 1)]
        if sep and lid == side:
            f = float(percent.rstrip("%")) / 100
            path = [(start, location, f), (location, end, 1 - f)]
        z1 = complex(line["r1_ohm_km"], line["x1_ohm_km"])
        z0 = complex(line["r0_ohm_km"], line["x0_ohm_km"])
        members[lid] = []
        for u, v, fraction in path:
            km = line["length_km"] * fraction
            members[lid].append(len(branches))
            branches.append(Branch(u, v, z1 * km, z0 * km, fraction))
    emf = tuple(cmath.rect(voltage / math.sqrt(3), k * math.tau / 3) for k in (0, -1, 1))
    for source in raw["sources"]:
        z = 1j * voltage**2 / source[f"sk_{mode['source_level']}_mva"]
        branches.append(Branch(source["bus"], None, z, z * source["x0_x1"], emf=emf))
    return nodes, members, branches


def _fault_port(raw, kv, location, kind):
    """Refer the ungrounded secondary port to 115 kV, including the d11 phase shift."""
    basis = FAULTS[kind]
    for t in raw["transformers"]:
        if location not in (t["mv"], t["lv"]):
            continue
        low = location == t["lv"]
        v = kv[t["hv"]]
        leakage = 0.01j * v**2 / t["sn_mva"] * t["uk_hl_pct" if low else "uk_hm_pct"]
        # No earth path on either secondary. A double-earth fault then reduces to B-C.
        if kind == "1ph":
            basis = ()
        elif kind == "2phg":
            basis = FAULTS["2ph"]
        if low:
            reflected = [tuple((w[k] - w[k - 1]) / math.sqrt(3) for k in PHASES) for w in basis]
        else:
            reflected = [tuple(w[k] - sum(w) / 3 for k in PHASES) for w in basis]
        return t["hv"], basis, reflected, leakage, v / kv[location]
    return location, basis, basis, 0j, 1


def _amplitudes(i):
    a, b, c = map(abs, i)
    return dict(ia_ka=a, ib_ka=b, ic_ka=c, imax_ka=max(a, b, c), i3i0_ka=abs(sum(i)))


def reference(raw, mode, location, kind):
    """Assemble phase voltages, branch currents and independent fault-current unknowns."""
    kv = {b["id"]: b["kv"] for b in raw["buses"]}
    nodes, members, branches = _circuit(raw, mode, location, kv["A"])
    at, basis, reflected, leakage, scale = _fault_port(raw, kv, location, kind)
    bus = {name: 3 * i for i, name in enumerate(nodes)}
    n = 3 * len(bus)
    fault = n + 3 * len(branches)
    size = fault + len(basis)
    rows = [[0j] * (size + 1) for _ in range(size)]

    for i, branch in enumerate(branches):
        port = n + 3 * i
        for a in PHASES:
            for name, sign in ((branch.start, 1), (branch.end, -1)):
                if name is not None:
                    rows[bus[name] + a][port + a] += sign
                    rows[port + a][bus[name] + a] += sign
            # Zabc = Z1 I + (Z0 - Z1) 11ᵀ/3, with Z2 = Z1.
            for b in PHASES:
                rows[port + a][port + b] -= (branch.zero - branch.positive) / 3
            rows[port + a][port + a] -= branch.positive
            rows[port + a][-1] = branch.emf[a]

    mu = raw["mutuals"][0]
    first, second = mu["pair"]
    length = next(line["length_km"] for line in raw["lines"] if line["id"] == first)
    zm = complex(mu["r0m_ohm_km"], mu["x0m_ohm_km"]) * length
    for i in members[first]:
        for j in members[second]:
            shared = min(branches[i].fraction, branches[j].fraction)
            for a in range(n + 3 * i, n + 3 * i + 3):
                for b in range(n + 3 * j, n + 3 * j + 3):
                    rows[a][b] = rows[b][a] = -shared * zm / 3

    for t in raw["transformers"]:
        # Grounded YN winding and the closed delta form a common-mode shunt.
        hv = bus[t["hv"]]
        z = 0.01j * kv[t["hv"]] ** 2 / t["sn_mva"] * t["uk_hl_pct"]
        for a in PHASES:
            for b in PHASES:
                rows[hv + a][hv + b] += 1 / (3 * z)
    for i, vector in enumerate(reflected):
        for a in PHASES:
            rows[bus[at] + a][fault + i] = rows[fault + i][bus[at] + a] = vector[a]
        for j, col in enumerate(basis):
            rows[fault + i][fault + j] = -leakage * sum(basis[i][a] * col[a] for a in PHASES)

    x, residual = _solve(rows)
    amps = [scale * sum(w[a] * x[fault + i] for i, w in enumerate(basis)) for a in PHASES]
    values = {"fault": _amplitudes(amps)}
    for lid, sections in members.items():
        if lid not in mode.get("out", []):
            for i, name in (
                (sections[0], branches[sections[0]].start),
                (sections[-1], branches[sections[-1]].end),
            ):
                port = n + 3 * i
                values[f"{lid}@{name}"] = _amplitudes(x[port : port + 3])
    return values, max(residual[:n]), max(residual[n:])


def _observed(result, label):
    if label == "fault":
        return dict(result, imax_ka=result["fault_ka"])
    line, bus = label.split("@")
    (terminal,) = [b for b in result["branches"] if b["id"].split("#")[0] == line and bus in (b["i"], b["j"])]
    return terminal


def run(dense=False):
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    text = json.dumps(raw, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    if hashlib.sha256(text.encode()).hexdigest() != EXPECTED:
        raise ValueError("The packaged corridor reference circuit has changed")
    study = Study(normalize(raw))
    points = [0.1, *range(1, 100), 99.9] if dense else [0.1, 50, 99.9]
    peak = kcl = kvl = 0.0
    comparisons = cases = 0
    for mode in raw["modes"]:
        locations = [b["id"] for b in raw["buses"]]
        for line in raw["lines"]:
            if line["id"] not in mode.get("out", []):
                locations.extend(f"{line['id']}@{f}%" for f in points)
        for location in locations:
            for kind in FAULTS:
                values, a, b = reference(raw, mode, location, kind)
                result = study.fault(mode["name"], location, kind)
                kcl, kvl = max(kcl, a), max(kvl, b)
                cases += 1
                for label, expected in values.items():
                    measured = _observed(result, label)
                    for key, value in expected.items():
                        delta = abs(value - measured[key])
                        if not math.isfinite(delta):
                            raise ValueError("Non-finite current comparison")
                        peak = max(peak, delta)
                        comparisons += 1
    ok = peak < CURRENT_LIMIT and max(kcl, kvl) < RESIDUAL_LIMIT
    return dict(
        ok=ok,
        source="synthetic-phase-domain",
        native_tested=False,
        faults=cases,
        comparisons=comparisons,
        max_error_ka=peak,
        max_kcl_ka=kcl,
        max_kvl_kv=kvl,
        tolerance_ka=CURRENT_LIMIT,
        residual_limit=RESIDUAL_LIMIT,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dense", action="store_true", help="check 101 points per live line")
    args = parser.parse_args()
    try:
        summary = run(args.dense)
    except (OSError, ArithmeticError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps(dict(ok=False, error=str(exc)), ensure_ascii=True), file=sys.stderr)
        return 1
    print(json.dumps(summary, allow_nan=False))
    return 0 if summary["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
