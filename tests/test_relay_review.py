"""Independent numerical and evidence checks. Packaged synthetic examples only."""
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit.common import Problem, load
from pfkit.modeling.network import normalize
from pfkit.protection import coordination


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
