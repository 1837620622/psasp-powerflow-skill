"""A phase-domain reference guards the packaged split-bus short-circuit study."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_corridor as ref


class CorridorCheck(unittest.TestCase):
    def test_every_terminal_is_checked(self):
        result = ref.run()
        self.assertTrue(result["ok"])
        self.assertEqual(result["faults"], 240)
        self.assertEqual(result["comparisons"], 10_080)
        self.assertLess(result["max_error_ka"], 1e-8)
        self.assertLess(result["max_kcl_ka"], 1e-9)
        self.assertLess(result["max_kvl_kv"], 1e-9)

    def test_maintenance_midpoint_ground_currents(self):
        raw = json.loads(ref.EXAMPLE.read_text(encoding="utf-8"))
        maintenance = next(m for m in raw["modes"] if m.get("grounded_out") == ["L2"])
        for kind, expected in [
            ("1ph", (13.7608739596, 7.2185020732, 6.5426672609)),
            ("2phg", (11.1823859935, 5.8659120572, 5.3167139640)),
        ]:
            values, _, _ = ref.reference(raw, maintenance, "L1@50%", kind)
            self.assertNotIn("L2@A", values)
            for name, current in zip(("fault", "L1@A", "L1@B"), expected, strict=True):
                with self.subTest(kind=kind, name=name):
                    self.assertAlmostEqual(values[name]["i3i0_ka"], current, places=7)

    def test_either_terminal_can_fail_the_comparison(self):
        actual = ref.Study.fault

        def changed(*args, **kwargs):
            value = actual(*args, **kwargs)
            if value["location"] == "L1@99.9%" and value["type"] == "1ph":
                end = next(b for b in value["branches"] if b["j"] == "B")
                end["ia_ka"] += 0.00001
            return value

        with patch.object(ref.Study, "fault", changed):
            result = ref.run()
        self.assertFalse(result["ok"])
        self.assertGreater(result["max_error_ka"], 9e-6)
