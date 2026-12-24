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
