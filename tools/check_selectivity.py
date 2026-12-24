"""Sweep the supplied synthetic networks using the relay sequence model, never PSASP."""
from __future__ import annotations

import argparse
import json
import sys
from itertools import islice
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit.common import check, load
from pfkit.modeling.network import normalize
from pfkit.modeling.topology import active
from pfkit.protection import coordination, simulation
from pfkit.standards.coefficients import Coefficients

STUDIES = ("grid-pass", "grid-mutual-3w-pass", "grid-example", "grid-mutual-3w-example")


def iter_cases(model, *, dense=False):
    """Only locations strictly inside the active line, measured from its 'from' bus."""
    points = (0.1, *range(1, 100), 99.9) if dense else (0.1, 1, 10, 50, 90, 99, 99.9)
    for mode in model["modes"]:
        for line in active(model, mode)["lines"]:
            for pct in points:
                for kind in ("1ph", "2ph", "2phg", "3ph"):
                    for permanent in (False, True):
                        yield dict(mode=mode["name"], location=f"{line['id']}@{pct}%", type=kind, permanent=permanent)


def sweep(name, *, dense=False):
    model = normalize(load(SKILL / "assets" / "options" / (name + ".json")))
    settings = coordination.run(model)
    cases = iter_cases(model, dense=dense)
    n = bad = 0
    first = None
    coeffs = Coefficients()
    while batch := list(islice(cases, 200)):
        events = simulation.simulate(model, settings, batch, coeffs)["events"]
        for expected, actual in zip(batch, events, strict=True):
            check(all(actual[key] == v for key, v in expected.items()), "返回工况与请求不符")
            n += 1
            if not (actual["isolated"] and actual["selective"]
                    and actual["tripped"] == [expected["location"].split("@")[0]]):
                bad += 1
                if first is None:
                    first = actual
    return dict(study=name, source="synthetic-quasi-steady-state", setting_ok=settings["ok"], total=n,
                failed=bad, passed=n-bad, first_failure=first, ok=n > 0 and not bad and settings["ok"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dense", action="store_true", help="101 positions per in-service line")
    parser.add_argument("--study", choices=STUDIES, action="append", help="repeat to include several inputs")
    args = parser.parse_args()
    results = [sweep(name, dense=args.dense) for name in args.study or STUDIES[:2]]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return int(not all(r["ok"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
