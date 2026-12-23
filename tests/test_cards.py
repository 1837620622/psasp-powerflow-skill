"""Synthetic static AC Temp cards. No licensed data or executable required."""
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import ac, cards, native
from pfkit.common import Problem


class CardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.folder = self.base / "Temp"
        self.folder.mkdir()
        self.profile = dict(confirmed=True, base_mva=100, power="pu", angle="deg",
                            voltage="pu", impedance="pu", charging="half_pu",
                            generator_layout="pg4", generator_modes={"70": "SLACK", "71": "PV"},
                            load_modes=["72"], tap_side="i", expected_case="synthetic")
        self.original = {
            "LF.L0": "2,1,0,0,1,1,0,0,\n100,1.1,0.9,0.0001,\n5,'synthetic',\n",
            "LF.L1": "'A',220,\n'B',220,\n",
            "LF.L2": "1,1,2,1,0.01,0.035,0.005,0,0,\n",
            "LF.L5": "1,1,70,0.51,0.08,1.02,0,\n",
            "LF.L6": "1,2,1,72,0.50,0.12,1,0,\n",
            "LF.LP1": "stale nonsense\n",
        }
        self.write(self.original)

    def write(self, mapping):
        for k, v in mapping.items():
            (self.folder / k).write_text(v, encoding="utf-8")

    def model(self, **params):
        return cards.import_case(self.folder, {**self.profile, **params})

    def test_static_power_flow(self):
        model = self.model()
        self.assertEqual(model["provenance"]["input_hash"],
                         native.inspect_temp(self.folder)["input_hash"])
        self.assertEqual(model["buses"][1]["pd"], 50)
        self.assertAlmostEqual(model["branches"][0]["b"], .01)
        r = ac.solve(model)
        self.assertTrue(r["converged"])
        self.assertEqual(r["source"], "independent-ac")
        self.assertAlmostEqual(r["branches"][0]["pj"], -50)
        self.assertAlmostEqual(r["branches"][0]["qj"], -12)
        self.assertGreater(r["summary"]["loss_mw"], 0)

    def test_layout_and_scaling(self):
        self.write({"LF.L5": "1,1,9,70,51,8,224.4,-0.02,\n",
                    "LF.L6": "1,2,1,72,50,12,\n"})
        model = self.model(voltage="kV", power="MW", angle="rad", generator_layout="pg5")
        self.assertAlmostEqual(model["buses"][0]["vm"], 1.02)
        self.assertAlmostEqual(model["buses"][0]["va"], -math.degrees(.02))
        self.assertAlmostEqual(ac.solve(model)["branches"][0]["pj"], -50)

    def test_parallel_load_and_pv(self):
        self.write({"LF.L0": self.original["LF.L0"].replace("0,0,1,1,", "0,0,2,2,"),
                    "LF.L5": self.original["LF.L5"] + "1,2,71,.1,0,1.015,0,.9,-.9,\n",
                    "LF.L6": self.original["LF.L6"] + "1,2,2,72,.2,.01,\n"})
        b = self.model()["buses"][1]
        self.assertEqual((b["type"], b["pd"], b["qmin"]), ("PV", 70, -90))
        self.assertAlmostEqual(ac.solve(self.model())["buses"][1]["vm"], 1.015)

    def test_shunt(self):
        self.write({"LF.L0": self.original["LF.L0"].replace("2,1,0", "2,2,0"),
                    "LF.L2": self.original["LF.L2"] + "1,2,2,1,0,-5,0,\n"})
        with self.assertRaises(Problem):
            self.model()
        b = self.model(shunt_mode="series_z")
        self.assertEqual(b["buses"][1]["bs"], 20)
        self.assertEqual(len(b["branches"]), 1)

    def test_three_winding(self):
        self.write({"LF.L0": self.original["LF.L0"].replace("2,1,0", "3,1,3"),
                    "LF.L1": self.original["LF.L1"] + "'C',110,\n",
                    "LF.L3": "".join(f"1,{i},-1,1,.01,.15,1,\n" for i in (1, 2, 3))})
        m = self.model(tap_side="j")
        self.assertEqual(m["branches"][-1]["from"], "-1")
        self.assertEqual(m["branches"][-1]["kind"], "3W")
        self.assertTrue(ac.solve(m)["converged"])

    def test_reject_unsupported_data(self):
        for k, v in (
            ("LF.L0", self.original["LF.L0"].replace("2,1,0,0", "2,1,0,1")),
            ("LF.L0", self.original["LF.L0"].replace("0,0,1,1,", "0,0,2,1,")),
            ("LF.L2", "1,1,2,1,0,0,0,\n"),
            ("LF.L2", "1,1,2,1,0,.1,0,0,1,\n"),
            ("LF.L5", "1,1,666,0,0,1,0,\n"),
            ("LF.L5", "1,1,70,0,0,1,0,.8,-.8,0,0,0,2,\n"),
            ("LF.L6", "1,2,1,88,.4,.2,\n"),
            ("LF.L7", "zone control"),
        ):
            with self.subTest(k=k, v=v), self.assertRaises(Problem):
                self.write({k: v})
                self.model()
            (self.folder / k).unlink()
            self.write(self.original)

    def test_invalid_profile(self):
        for p in (dict(confirmed=False), dict(voltage="auto"), dict(expected_case="other"),
                  dict(impedance="ohm"), dict(generator_layout="guess"), dict(auto=True),
                  dict(generator_modes={}), dict(base_mva=1000), dict(expected_input_hash="f")):
            with self.subTest(p=p), self.assertRaises(Problem):
                self.model(**p)

    def test_explicit_generator_patch(self):
        p = dict(file="LF.L5", row=1, field="pg4", expected=.51, value=.48)
        out = self.base / "patched"
        with self.assertRaises(Problem):
            native.stage_patch(self.folder, out, [p, {**p, "field": "pg5"}])
        native.stage_patch(self.folder, out, [p])
        updated = cards.import_case(out / "inputs", self.profile)
        self.assertAlmostEqual(updated["buses"][0]["pg"], 48)


if __name__ == "__main__":
    unittest.main()
