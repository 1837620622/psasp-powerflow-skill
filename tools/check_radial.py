"""Compare the fixed radial relay currents with a closed-form circuit in kV, ohms and kA.

Synthetic bolted faults, 1 pu pre-fault voltage, Z2 = Z1, no load or charging
current. Only the protected line's sending end is checked. No PSASP is run.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
EXAMPLE = SKILL / "assets" / "options" / "grid-pass.json"
sys.path.insert(0, str(SKILL / "scripts"))

from pfkit.modeling.network import normalize
from pfkit.protection.context import Context
from pfkit.standards.coefficients import Coefficients

EXPECTED = "1520e9f4cf0b1636453eb311be741978d0efb85be4b0d1bafdafe179bbb173d1"
CURRENT_LIMIT = 1e-8


def reference(raw, level, line, fraction):
    """Maximum phase current for 3ph/2ph, residual |3I0| for 1ph/2phg, all in kA."""
    source = raw["sources"][0]
    kv = raw["buses"][0]["kv"]
    zsys = 1j * kv**2 / source[f"sk_{level}_mva"]
    z1, z0 = {}, {}
    for section in raw["lines"]:
        for seq, values in ((1, z1), (0, z0)):
            z = complex(section[f"r{seq}_ohm_km"], section[f"x{seq}_ohm_km"])
            values[section["id"]] = z * section["length_km"]

    # Only SYS and T1 provide zero-sequence returns. T2 is open-neutral or offline.
    tr = raw["transformers"][0]
    base = kv**2 / tr["sn_mva"]
    r = base * tr["pk_kw"] / (1000 * tr["sn_mva"])
    zt = complex(r, math.sqrt((base * tr["uk_pct"] / 100) ** 2 - r**2))
    positive = zsys + (0 if line == "L1" else z1["L1"]) + fraction * z1[line]
    upstream = zsys * source["x0_x1"]
    if line == "L3":
        a, b = upstream + z0["L1"], zt + z0["L2"]
        zero = fraction * z0[line] + a * b / (a + b)
        share = 1.0
    else:
        span = z0["L1"] + z0["L2"]
        path = (0 if line == "L1" else z0["L1"]) + fraction * z0[line]
        a, b = upstream + path, zt + (span - path)
        zero = a * b / (a + b)
        share = abs(b / (a + b))  # Split the complex current before taking its magnitude.
    return {
        "3ph": kv / math.sqrt(3) / abs(positive),
        "2ph": kv / abs(2 * positive),
        "1ph": math.sqrt(3) * kv / abs(2 * positive + zero) * share,
        "2phg": math.sqrt(3) * kv / abs(positive + 2 * zero) * share,
    }


def run(dense=False):
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    text = json.dumps(raw, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    if hashlib.sha256(text.encode()).hexdigest() != EXPECTED:
        raise ValueError("The packaged radial reference circuit has changed")
    model = normalize(raw)
    points = [0.1, *range(1, 100), 99.9, 100] if dense else [0.1, 50, 99.9, 100]
    peak, cases = 0.0, 0
    for mode in raw["modes"]:
        ctx = Context(model, Coefficients())
        for pid in ("P1", "P2", "P3"):
            relay = ctx.prot[pid]
            for percent in points:
                fraction = percent / 100
                location = ctx.along(relay, fraction)
                expected = reference(raw, mode["source_level"], relay["line"], fraction)
                for kind, value in expected.items():
                    result = ctx.study.fault(mode["name"], location, kind)
                    key = "imax_ka" if kind in ("3ph", "2ph") else "i3i0_ka"
                    error = abs(ctx.through(relay, result, key) - value)
                    if not math.isfinite(error):
                        raise ValueError("Non-finite current comparison")
                    peak = max(peak, error)
                    cases += 1
    return dict(ok=peak < CURRENT_LIMIT, source="synthetic-radial-closed-form", native_tested=False,
                faults=cases, comparisons=cases, max_error_ka=peak, tolerance_ka=CURRENT_LIMIT,
                input_sha256=EXPECTED, scope="sending-end Imax (3ph/2ph) or |3I0| (1ph/2phg), kA")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dense", action="store_true", help="102 points per line including its far bus")
    args = parser.parse_args()
    try:
        result = run(args.dense)
    except (OSError, ArithmeticError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps(dict(ok=False, error=str(exc))), file=sys.stderr)
        return 1
    print(json.dumps(result, allow_nan=False))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
