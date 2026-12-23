"""Solve IEEE 14 in OpenLoadFlow and match both VL4 diagrams to the raw terminal data."""
import csv
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "psasp-powerflow" / "scripts"))
from pfkit.powsybl import run
from pfkit.common import check, digest, load, save, seal, verify


def terminal_values(folder):
    expected = {}
    for table in ("lines", "transformers", "loads"):
        with (folder / (table + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                for end, suffix in (("", ""),) if table == "loads" else (("1", "_ONE"), ("2", "_TWO")):
                    if row["voltage_level" + end + "_id"] != "VL4":
                        continue
                    for col, marker in (("p", "ACTIVE"), ("q", "REACTIVE")):
                        key = row["id"] + suffix + "_ARROW_" + marker
                        expected[key] = float(row[col + end])
    check(len(expected) == 12, "Expected P and Q on six VL4 feeders")
    for marker in ("_ACTIVE", "_REACTIVE"):
        total = math.fsum(v for k, v in expected.items() if k.endswith(marker))
        check(abs(total) < 1e-4, f"Unbalanced VL4 {marker}: {total}")
    return expected


def verify_diagram(path, values):
    # Diagram IDs encode '-' as _45_ and '_' as _95_. Check direction even for '-0'.
    svg = ET.parse(path).getroot()
    seen = {}
    for group in svg.findall(".//{*}g"):
        classes = group.get("class", "").split()
        if "sld-feeder-info" not in classes:
            continue
        key = re.sub(r"_(\d+)_", lambda m: chr(int(m.group(1))), group.get("id", "")[2:])
        check(key in values and key not in seen, f"Unexpected or repeated SVG terminal {key}")
        value = values[key]
        label = group.findtext("{*}text")
        check(label and abs(float(label) - value) <= .500001, f"Bad rounded value for {key}")
        direction = "sld-in" if value < 0 else "sld-out"
        check(set(classes) & {"sld-in", "sld-out"} == {direction}, f"Wrong arrow for {key}")
        measure = "sld-reactive-power" if key.endswith("_REACTIVE") else "sld-active-power"
        check(measure in classes, f"Wrong power type for {key}")
        seen[key] = dict(measured=value, displayed=label, direction=direction)
    check(seen.keys() == values.keys(), "VL4 diagram lacks terminal measurements")
    return seen


if __name__ == "__main__":
    dest = Path("out/powsybl")
    dest.mkdir(exist_ok=False, parents=True)
    result = run(None, dest, {})
    check(result["buses"] == 14 and result["converged"], "IEEE14 did not solve")
    expected = terminal_values(dest)
    actual = verify_diagram(dest / "single-line.svg", expected)
    media = ROOT / "docs/media"
    original = media / "ieee14-vl4.svg"
    check(load(original.with_suffix(".json"))["diagram_sha256"] == digest(original),
          "README SVG checksum differs")
    check(verify_diagram(original, expected) == actual, "README terminal values differ")
    save(dest / "diagram-check.json", actual)
    seal(dest, "ieee14", result["source"])
    check(verify(dest)["ok"], "Invalid PowSyBl manifest")
    print(json.dumps(dict(result, verified_diagram_values=len(actual)), ensure_ascii=False, indent=2))
