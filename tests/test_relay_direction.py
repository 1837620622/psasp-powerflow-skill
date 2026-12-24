"""Directional review must stay separate from the actual zero-sequence settings."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))

from pfkit.modeling.network import load_model
from pfkit.protection import coordination, direction, simulation
from pfkit.protection.context import Context
from pfkit.short_circuit.batch import parse_location
from pfkit.standards.coefficients import Coefficients


class DirectionReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_model(SKILL / "assets" / "options" / "grid-mutual-3w-example.json")
        cls.settings = {p["id"]: p for p in coordination.run(cls.model)["settings"]}

    def setUp(self):
        self.ctx = Context(self.model, Coefficients())

    def review(self, pid):
        block = self.settings[pid]["zero_sequence"]
        before = copy.deepcopy(block)
        review = direction.review(self.ctx, self.ctx.prot[pid], block)
        self.assertEqual(block, before)
        self.assertEqual(self.ctx.trace, [])
        self.assertEqual(self.ctx.sequential, [])
        json.dumps(review, allow_nan=False)
        return review

    def test_integrated_review_retains_selected_pickup(self):
        block = self.settings["P1B"]["zero_sequence"]
        self.assertEqual(block["direction_review"], self.review("P1B"))
        self.assertAlmostEqual(block["stages"][0]["iset_ka"], 2.0628236102)

    def test_p1b_reversed_companion_and_continuous_return(self):
        data = self.review("P1B")
        self.assertIs(data["controlling_forward"], False)
        self.assertEqual(data["controlling_where"]["location"], "L2@0.1%")
        self.assertAlmostEqual(data["controlling_max_ka"], 1.5867873924)
        self.assertAlmostEqual(data["original_iset_ka"], 2.0628236102)
        self.assertAlmostEqual(data["forward_max_ka"], 0.6470579425)
        self.assertEqual(data["forward_where"], dict(mode="Ⅱ线检修两端接地", location="A", type="1ph"))
        self.assertAlmostEqual(data["forward_only_iset_ka"], 0.8411753252)
        self.assertAlmostEqual(data["forward_only_range_min"], 0.6462964402, delta=1e-6)
        self.assertEqual(data["forward_only_range_min_mode"], "Ⅱ线检修两端接地")
        self.assertAlmostEqual(data["second_iset_ka"], 0.8764600987)
        self.assertIs(data["order_inverted"], True)

    def test_p2b_only_online_modes(self):
        data = self.review("P2B")
        self.assertIs(data["controlling_forward"], False)
        self.assertEqual(data["controlling_where"]["location"], "L1@0.1%")
        self.assertAlmostEqual(data["forward_max_ka"], 0.5118334983)
        self.assertEqual(data["forward_where"]["location"], "L1@99.9%")
        self.assertAlmostEqual(data["forward_only_iset_ka"], 0.6653835478)
        self.assertAlmostEqual(data["forward_only_range_min"], 0.9215560374, delta=1e-6)
        self.assertIs(data["order_inverted"], True)
        self.assertNotIn("Ⅱ线检修两端接地", {r["mode"] for r in data["candidates"]})

    def test_each_candidate_matches_simulation_with_the_same_polarity(self):
        for pid in ("P1B", "P1"):
            p = self.ctx.prot[pid]
            data = self.review(pid)
            self.assertEqual(len(data["candidates"]), 14)
            self.assertEqual(data["controlling_forward"], pid == "P1")
            for row in data["candidates"]:
                mode, spot, kind = row["mode"], row["location"], row["type"]
                _, line, frac = parse_location(self.model, spot)
                net, _ = self.ctx.study.network(mode, line, frac)
                result = self.ctx.fault(mode, spot, kind, keep_complex=True)
                phi = self.settings[pid]["distance"]["line_angle_deg"]
                m = simulation._measure(net, result, p, 0j, kind, phi)
                self.assertEqual(row["forward"], m["zero_forward"])
                self.assertAlmostEqual(row["i3i0_ka"], m["i0_ka"])

    def test_inapplicable_or_unknown_direction(self):
        self.assertIsNone(self.review("P3"))
        self.assertIsNone(direction.review(self.ctx, self.ctx.prot["P1B"], {"skipped": True, "stages": []}))
        self.assertIsNone(direction.ahead(1j, 0j, 1.0))
        with patch.object(direction, "ahead", return_value=None):
            data = self.review("P1B")
        for key in ("controlling_forward", "forward_max_ka", "forward_where", "forward_only_iset_ka",
                    "forward_only_range_min", "order_inverted"):
            self.assertIsNone(data[key])
        self.assertAlmostEqual(data["original_iset_ka"], 2.0628236102)


if __name__ == "__main__":
    unittest.main()
