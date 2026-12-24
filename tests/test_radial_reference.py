"""Closed-form checks for currents at the relays in grid-pass.json."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_radial as ref


class RadialReference(unittest.TestCase):
    def test_terminal_and_interior_currents(self):
        result = ref.run()
        self.assertTrue(result["ok"])
        self.assertEqual(result["comparisons"], 3 * 3 * 4 * 4)
        self.assertLess(result["max_error_ka"], 1e-8)
        raw = json.loads(ref.EXAMPLE.read_text(encoding="utf-8"))
        self.assertAlmostEqual(ref.reference(raw, "max", "L1", 0.001)["1ph"], 18.8606119307, places=8)

    def test_changed_circuit_is_refused(self):
        with patch.object(ref, "EXAMPLE") as changed:
            changed.read_text.return_value = "{}"
            with self.assertRaisesRegex(ValueError, "changed"):
                ref.run()

    def test_one_wrong_residual_current_fails(self):
        through = ref.Context.through

        def biased(ctx, relay, result, quantity):
            value = through(ctx, relay, result, quantity)
            if (result["mode"], result["location"], result["type"], relay["id"]) == (
                "最大运行方式", "L2@50%", "2phg", "P2"
            ):
                return value + 1e-5
            return value

        with patch.object(ref.Context, "through", biased):
            result = ref.run()
        self.assertFalse(result["ok"])
        self.assertGreater(result["max_error_ka"], 9e-6)
