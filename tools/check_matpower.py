"""Run MATPOWER 8.1's own case9 through Octave and check the sealed native results."""
import csv
import json
import math
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))
from pfkit.common import check, digest
from pfkit.service import Service


def rows(folder, name, count):
    with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        data = list(csv.DictReader(stream, strict=True))
    check(len(data) == count, f"Expected {count} {name}, got {len(data)}")
    check(all(math.isfinite(float(v)) for row in data for v in row.values()),
          f"Non-finite native values in {name}")
    return data


def inspect_result(service, result, source):
    check(result["engine"] == "matpower" and result["runtime"] == "octave-cli"
          and result["version"] == "8.1", "Expected MATPOWER 8.1 on octave-cli")
    check(result["ok"] and result["converged"] and result["iterations"] > 0,
          "Native MATPOWER case9 did not converge")
    check(result["input_hash"] == digest(source) == digest(service.resolve("case9.m")),
          "Input differs from the installation's case9.m")
    check(service.call("verify", result["run"])["ok"], "Result manifest mismatch")
    folder = service.resolve(result["run"])
    status = (folder / "native-status.txt").read_text(encoding="ascii").splitlines()
    check(status == ["1", "8.1", str(result["iterations"])], "Native status mismatch")
    buses = rows(folder, "buses", 9)
    generators = rows(folder, "generators", 3)
    branches = rows(folder, "branches", 9)
    check([int(b["id"]) for b in buses] == list(range(1, 10)), "Unexpected bus order")
    check(all(0.9 < float(b["vm_pu"]) < 1.1 for b in buses)
          and abs(float(buses[0]["va_deg"])) < 1e-6
          and any(abs(float(b["va_deg"])) > 1 for b in buses), "Invalid bus voltages")
    check([int(g["bus"]) for g in generators] == [1, 2, 3]
          and all(int(r["status"]) == 1 for r in generators + branches),
          "Unexpected generator mapping or offline equipment")
    # case9 has 315 MW of loads and no shunt conductance. Both ends inject into each line.
    generation = math.fsum(float(g["pg_mw"]) for g in generators)
    losses = math.fsum(float(b["pf_mw"]) + float(b["pt_mw"]) for b in branches)
    check(0 < losses < 10 and abs(generation - 315 - losses) < 1e-4,
          f"Native case9 MW totals disagree, generation {generation}, losses {losses}")
    return dict(result, generation_mw=generation, line_losses_mw=losses)


def main():
    root = Path(os.environ["PSASP_MATPOWER_ROOT"])
    exe = Path(os.environ["PSASP_MATPOWER_EXE"])
    check(root.is_absolute() and exe.is_absolute() and exe.resolve().name == "octave-cli",
          "Set absolute paths for the MATPOWER distribution and octave-cli")
    source = root / "data" / "case9.m"
    check(source.is_file() and not source.is_symlink(), "Missing MATPOWER data/case9.m")
    work = Path("out/lf")
    work.mkdir(parents=True, exist_ok=True)
    case = work / "case9.m"
    if not case.exists():
        with case.open("xb") as stream:
            stream.write(source.read_bytes())
    check(not case.is_symlink() and digest(case) == digest(source), "Refusing to replace case9.m")
    service = Service(work)
    prior = set((work / "runs").glob("*"))
    try:
        from pfkit.consent import approve
        approve(service, "bridge", "case9.m", engine="matpower")
        result = service.call("bridge", "case9.m", engine="matpower", confirm=True)
        report = inspect_result(service, result, source)
    except Exception:
        for run in sorted(set((work / "runs").glob("*")) - prior):
            for name in ("error.json", "native-status.txt", "engine.log"):
                path = run / name
                if path.is_file() and not path.is_symlink():
                    print(path, path.read_text(encoding="utf-8", errors="replace")[-24000:],
                          sep="\n", file=sys.stderr)
        raise
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
