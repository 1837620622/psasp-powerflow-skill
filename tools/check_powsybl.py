"""Exercise real OpenLoadFlow, native validation, SLD, NAD and XIIDM limit checks."""
import csv
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

if __name__ == "__main__":
    sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "psasp-powerflow" / "scripts"))
from pfkit import consent
from pfkit.service import Service
from pfkit.common import check, digest, load, save, seal, verify


def run(source, report, options):
    """Keep each solver run sealed. All additional checks live in the parent report."""
    service = Service(report)
    path = source.relative_to(report).as_posix() if source else None
    params = dict(engine="powsybl", options=options)
    consent.approve(service, "bridge", path, **params)
    result = service.call("bridge", path, confirm=True, **params)
    dest = service.resolve(result["run"])
    check(verify(dest)["ok"], "Invalid PowSyBl run manifest")
    return load(dest / "powsybl.json"), dest


def terminal_values(folder, levels=("VL4",)):
    expected, balances = {}, {}
    for table in ("lines", "transformers", "loads", "generators"):
        with (folder / (table + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                for end, suffix in (("", ""),) if table in ("loads", "generators") else (("1", "_ONE"), ("2", "_TWO")):
                    if row["voltage_level" + end + "_id"] not in levels:
                        continue
                    for col, marker in (("p", "ACTIVE"), ("q", "REACTIVE")):
                        key = row["id"] + suffix + "_ARROW_" + marker
                        expected[key] = float(row[col + end])
                        balances.setdefault((row["bus" + end + "_id"], marker), []).append(expected[key])
    check(len(expected) == (12 if len(levels) == 1 else 26), "Incomplete terminal measurements")
    # OpenLoadFlow reports a residual on the slack bus separately. Compare it
    # with the sum of the original (unrounded) terminal readings at that bus.
    component, = load(folder / "components.json")
    slack = {x["bus"]: x["mismatch_mw"] for x in component["slack"]}
    for (bus, marker), values in balances.items():
        residual = slack.get(bus, 0.) if marker == "ACTIVE" else 0.
        check(abs(math.fsum(values) - residual) < 1e-4, f"Unbalanced {bus} {marker}")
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
        direction = "sld-in" if math.copysign(1., value) < 0 else "sld-out"
        check(set(classes) & {"sld-in", "sld-out"} == {direction}, f"Wrong arrow for {key}")
        measure = "sld-reactive-power" if key.endswith("_REACTIVE") else "sld-active-power"
        check(measure in classes, f"Wrong power type for {key}")
        seen[key] = dict(measured=value, displayed=label, direction=direction)
    check(seen.keys() == values.keys(), "Diagram lacks terminal measurements")
    return seen


def verify_checks(dest, result):
    checks = result["validation"]
    check(checks["native_valid"] and checks["bus-balance"] == {"rows": 14, "failed": 0}
          and checks["branch-flows"] == {"rows": 20, "failed": 0},
          "IEEE14 native balance or branch validation failed")
    check(checks["terminal_count"] == 40 and not checks["mapping_errors"],
          "Not all line and transformer ends match the network topology")
    check(checks["incomplete_voltage_checks"] == 14 and checks["incomplete_current_checks"] == 40,
          "IEEE14 missing limits should remain unassessed")
    check(result["voltage_levels"] == 14 and "VL5" in result["voltage_level_ids"],
          "Voltage level inventory incomplete")
    check([(d["kind"], d["container"]) for d in result["diagrams"]] ==
          [("SLD", "VL4"), ("SLD", "VL5"), ("NAD", None), ("MATRIX", None)], "Unexpected SVG inventory")
    for record in result["diagrams"]:
        check(digest(dest / record["file"]) == record["sha256"], "SVG hash mismatch")
    nad = ET.parse(dest / "network-area.svg")
    for name, expected in (("nad-vl-nodes", 14), ("nad-branch-edges", 20)):
        group = nad.find(".//{*}g[@class='" + name + "']")
        check(group is not None and len(group) == expected, "Invalid NAD group " + name)


def verify_xiidm_limits(folder):
    # Adjust two limits on a fresh copy of the official tutorial example so the
    # comparison has known positive cases. Re-import and solve the actual XIIDM.
    import pypowsybl as pp
    example = pp.network.create_eurostag_tutorial_example1_network()
    example.update_voltage_levels(id="VLHV1", low_voltage_limit=410.)
    example.update_loading_limits(element_id="NHV1_NHV2_1", side="ONE", type="CURRENT",
                                      acceptable_duration=-1, group_name="DEFAULT", value=400.)
    source = folder / "modified-tutorial.xiidm"
    source.write_text(example.save_to_string("XIIDM"), encoding="utf-8")
    result, dest = run(source, folder, {"checks": True})
    c = result["validation"]
    check(result["input_hash"] == digest(source) and not result["diagrams"], "XIIDM identity lost")
    check(c["native_valid"] and c["voltage_violations"] == c["current_violations"] == 1,
          "Unexpected tutorial voltage or current assessment")
    with (dest / "terminal-checks.csv").open(encoding="utf-8-sig", newline="") as stream:
        hits = [(r["id"], r["side"]) for r in csv.DictReader(stream) if r["status"] == "over"]
    check(hits == [("NHV1_NHV2_1", "ONE")], "A limit was associated with the wrong end")
    with (dest / "voltage-checks.csv").open(encoding="utf-8-sig", newline="") as stream:
        hits = [r["voltage_level"] for r in csv.DictReader(stream) if r["status"] == "low"]
    check(hits == ["VLHV1"], "Wrong voltage level on the low-voltage alarm")
    return dest


def seal_report(report, source, runs, actual, displayed):
    for path in runs.values():
        check(verify(path)["ok"], f"PowSyBl run changed during verification: {path.name}")
    root = report.resolve()
    save(report / "diagram-check.json", actual)
    save(report / "stations-check.json", displayed)
    save(report / "runs.json", {key: path.relative_to(root).as_posix() for key, path in runs.items()})
    seal(report, "ieee14", source)
    check(verify(report)["ok"], "Invalid PowSyBl manifest")


if __name__ == "__main__":
    report = Path("out/powsybl")
    report.mkdir(exist_ok=False, parents=True)
    result, dest = run(None, report, {"checks": True, "containers": ["VL4", "VL5"], "nad": True,
                                      "matrix": [["S1", "S2", "S3"]]})
    verify_checks(dest, result)
    tutorial = verify_xiidm_limits(report)
    dc_result, dc = run(None, report, {"method": "dc", "container": None})
    check(dc_result["converged"] and dc_result["validation"] is None
          and not dc_result["diagrams"], "DC case incorrectly used AC post-processing")
    check(result["buses"] == 14 and result["converged"], "IEEE14 did not solve")
    expected = terminal_values(dest)
    actual = verify_diagram(dest / "single-line.svg", expected)
    media = ROOT / "docs/media"
    original = media / "ieee14-vl4.svg"
    check(load(original.with_suffix(".json"))["diagram_sha256"] == digest(original),
          "README SVG checksum differs")
    check(verify_diagram(original, expected) == actual, "README terminal values differ")
    stations = terminal_values(dest, ("VL1", "VL2", "VL3"))
    displayed = verify_diagram(dest / "multi-station.svg", stations)
    banner = media / "ieee14-s1-s3.svg"
    check(verify_diagram(banner, stations) == displayed, "README three-station measurements differ")
    for meta, svg in [(banner.with_suffix(".json"), banner),
                      (dest / "multi-station.json", dest / "multi-station.svg")]:
        sheet = load(meta)
        ids = {item["id"] for item in sheet["feederInfos"]}
        markers = {g.get("id") for g in ET.parse(svg).findall(".//{*}g")
                   if "sld-feeder-info" in g.get("class", "").split()}
        check(ids == markers and len(ids) == 26, "Incorrect multi-station feeder metadata")
        check(len(sheet["nodes"]) == 58 and len(sheet["wires"]) == 54, "Unexpected native layout")
    seal_report(report, result["source"], {"ac": dest, "tutorial": tutorial, "dc": dc}, actual, displayed)
    print(json.dumps(dict(result, verified_diagram_values=len(actual) + len(displayed)), ensure_ascii=False, indent=2))
