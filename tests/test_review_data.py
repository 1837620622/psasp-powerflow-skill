"""Short-circuit input and result checks on synthetic networks only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.common import Problem
from pfkit.modeling.network import normalize
from pfkit.short_circuit import batch, fault
from pfkit.short_circuit.sequence import Network


def radial():
    return {
        "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}],
        "sources": [{"id": "S", "bus": "A", "sk_max_mva": 1000}],
        "lines": [{"id": "L", "from": "A", "to": "B", "length_km": 10, "x1_ohm_km": 0.4, "b1_us_km": 5}],
        "modes": [{"name": "base"}],
    }


class FaultOptions(unittest.TestCase):
    def setUp(self):
        self.model = normalize(radial())
        self.mode = self.model["modes"][0]
        self.net = Network(self.model, self.mode)

    def test_use_boolean_options_without_truthiness_coercion(self):
        for key in ("include_charging", "voltages"):
            for val in ("false", "true", 1, None):
                with self.subTest(key=key, val=val), self.assertRaisesRegex(Problem, key):
                    batch.run(self.model, {key: val})
        with self.assertRaisesRegex(Problem, "include_charging"):
            batch.Study(self.model, include_charging="false")
        with self.assertRaisesRegex(Problem, "include_charging"):
            Network(self.model, self.mode, include_charging="false")
        with self.assertRaisesRegex(Problem, "keep_complex"):
            fault.solve(self.net, "B", "3ph", keep_complex="false")

    def test_valid_boolean_options(self):
        options = {"types": ["3ph"], "buses": ["B"]}
        off = batch.run(self.model, dict(options, voltages=False, include_charging=False))
        on = batch.run(self.model, dict(options, voltages=True, include_charging=True))
        self.assertEqual(off["bus_voltages"], [])
        self.assertEqual(len(on["bus_voltages"]), 2)
        self.assertNotEqual(on["faults"][0]["fault_ka"], off["faults"][0]["fault_ka"])

    def test_validate_scalar_fault_inputs_before_solving(self):
        for key in ("prefault_v", "zf_ohm"):
            for val in (True, float("nan"), float("inf"), -0.1):
                with self.subTest(key=key, val=val), self.assertRaises(Problem):
                    fault.solve(self.net, "B", "3ph", **{key: val})
        with self.assertRaises(Problem):
            batch.Study(self.model, prefault_v=float("nan"))
        with self.assertRaisesRegex(Problem, "prefault_v"):
            batch.run(self.model, {"prefault_v": 0})
        with self.assertRaisesRegex(Problem, "zf_ohm"):
            batch.run(self.model, {"zf_ohm": [0, -1], "buses": []})


class FaultLocations(unittest.TestCase):
    def test_out_of_service_and_unfed_lines_do_not_abort_other_locations(self):
        raw = radial()
        raw["buses"].append({"id": "C", "kv": 115})
        raw["lines"] += [
            {"id": "off", "from": "A", "to": "C", "length_km": 10, "x1_ohm_km": 0.4, "in_service": "false"},
            {"id": "tail", "from": "B", "to": "C", "length_km": 10, "x1_ohm_km": 0.4},
        ]
        raw["modes"] += [{"name": "outage", "kind": "maintenance", "out": ["L"]},
                         {"name": "dead", "kind": "maintenance", "out": ["S"]}]
        result = batch.run(normalize(raw), {"buses": ["A", "off@0%"], "positions": [50], "types": ["3ph"]})
        self.assertEqual([(r["mode"], r["location"]) for r in result["faults"]],
                         [("base", "A"), ("base", "L@50%"), ("base", "tail@50%"), ("outage", "A")])
        skipped = {(r["mode"], r["location"]): r["reason"] for r in result["skipped"]}
        self.assertEqual(len(skipped), 11)
        self.assertIn("停运", skipped["base", "off@0%"])
        self.assertIn("停运", skipped["base", "off@50%"])
        self.assertIn("停运", skipped["outage", "L@50%"])
        self.assertIn("不带电", skipped["outage", "tail@50%"])
        self.assertIn("不带电", skipped["dead", "A"])

    def test_direct_line_fault_checks_service_before_endpoints_become_bus_faults(self):
        for disabled in ("model", "mode"):
            raw = radial()
            if disabled == "model":
                raw["lines"][0]["in_service"] = False
            else:
                raw["modes"][0]["out"] = ["L"]
            study = batch.Study(normalize(raw))
            for loc in ("L@0%", "L@50%", {"line": "L", "position": 1}):
                with self.subTest(disabled=disabled, loc=loc), self.assertRaisesRegex(Problem, "线路 L .*停运"):
                    study.fault("base", loc, "3ph")
            self.assertGreater(study.fault("base", "A", "3ph")["fault_ka"], 0)

    def test_invalid_locations_are_not_silently_discarded(self):
        model = normalize(radial())
        for option in ({"lines": {"typo": [50]}}, {"lines": {"L": [101]}}, {"positions": [-1]},
                       {"positions": "50"}, {"lines": {"L": "50"}}, {"buses": "AB"}):
            with self.subTest(option=option), self.assertRaises(Problem):
                batch.run(model, option)

    def test_explicit_endpoints_without_bus_requests_keep_their_line_status(self):
        raw = radial()
        raw["modes"].append({"name": "outage", "kind": "maintenance", "out": ["L"]})
        options = {"types": ["3ph"], "lines": {"L": [0, 100]}, "buses": []}
        result = batch.run(normalize(raw), options)
        self.assertEqual([r["location"] for r in result["faults"]], ["L@0%", "L@100%"])
        self.assertEqual([r["location"] for r in result["skipped"]], ["L@0%", "L@100%"])
        self.assertTrue(all("停运" in r["reason"] for r in result["skipped"]))
