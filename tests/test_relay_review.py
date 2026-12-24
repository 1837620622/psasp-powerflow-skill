"""Independent numerical and evidence checks. Packaged synthetic examples only."""
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit.common import Problem, load
from pfkit.modeling.network import normalize
from pfkit.protection import coordination
from pfkit.short_circuit.batch import Study


def example(name="grid-example"):
    return load(SKILL / "assets" / "options" / (name + ".json"))


def settings(model, **options):
    return {r["id"]: r for r in coordination.run(normalize(model), options)["settings"]}


class Ratios(unittest.TestCase):
    def test_units_and_distance_secondary(self):
        raw = example()
        raw["buses"][0]["pt"] = "110 kV / 100 V"
        self.assertEqual(normalize(raw)["buses"][0]["pt"]["ratio"], 1100)
        raw["lines"][0]["ct"] = "0.6 kA/5 A"
        first = settings(raw)["P1"]["distance"]["stages"][0]
        self.assertAlmostEqual(first["zset_sec_ohm"], first["zset_ohm"] * 120 / 1100, places=4)

    def test_no_mixed_dimensions(self):
        for group, key, val in (("buses", "pt", "110 kV/5 A"), ("lines", "ct", "110 kV/100 V"),
                                ("buses", "pt", "600 A/5 A")):
            with self.subTest(val=val), self.assertRaises(Problem):
                raw = example()
                raw[group][0][key] = val
                normalize(raw)


class CoupledReturn(unittest.TestCase):
    def test_grounded_partner_is_one_continuous_loop(self):
        model = normalize(example("grid-mutual-3w-example"))
        study = Study(model)
        # Separate physical-ohm circuit solution, grounded only at A and B.
        for point, total, left, right in ((50, 5.0733766826, 4.1823405198, 0.8927875070),
                                          (85, 3.7665178406, 2.7567709781, 1.0141528827)):
            with self.subTest(point=point):
                r = study.fault("Ⅱ线检修两端接地", f"L1@{point}%", "1ph")
                current = {b["id"]: b["i3i0_ka"] for b in r["branches"]}
                self.assertAlmostEqual(r["i3i0_ka"], total, places=7)
                self.assertAlmostEqual(current["L1#1"], left, places=7)
                self.assertAlmostEqual(current["L1#2"], right, places=7)

    def test_reversing_grounded_line_preserves_the_physical_result(self):
        raw = example("grid-mutual-3w-example")
        raw["lines"][1].update({"from": "B", "to": "A"})
        raw["mutuals"][0]["same_direction"] = False
        study = Study(normalize(raw))
        r = study.fault("Ⅱ线检修两端接地", "L1@85%", "1ph")
        self.assertAlmostEqual(r["i3i0_ka"], 3.7665178406, places=7)
