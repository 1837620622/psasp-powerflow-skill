"""Voltage screening and first operating limit. © 2026 传康Kk."""
import math
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import margin
from pfkit.common import Problem, load


def radial(**settings):
    return dict(base_mva=100, buses=[dict(id="H", type="SLACK"), dict(id="L", **settings)],
                branches=[{"id": "feeder", "from": "H", "to": "L", "x": .25}])


class MarginTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = Path(temp.name)

    def chart(self):
        svg = (self.dest / "margin.svg").read_text(encoding="utf-8")
        root = ET.fromstring(svg)
        self.assertEqual((root.get("width"), root.get("height")), ("1920", "1080"))
        return root, svg

    def test_ring(self):
        c = load(Path(margin.__file__).resolve().parents[2] / "assets" / "ring.json")
        snapshot = deepcopy(c)
        data = margin.publish(c, self.dest, {})
        self.assertEqual(c, snapshot)
        self.assertEqual(data["status"], "BRACKETED")
        b = data["bracket"]
        self.assertIn("T1", b["detail"])
        self.assertLessEqual(b["width"], .001)
        self.assertLess(b["lower"], 1.316)
        self.assertGreater(b["upper"], 1.314)
        self.assertAlmostEqual(b["lower_mw"], 135*b["lower"])
        self.assertEqual(data["rows"][-1]["demand_mw"], 270)
        self.assertAlmostEqual(data["rows"][-1]["demand_mvar"], 100)
        self.assertIn("C", data["rows"][-1]["q_limited"])
        root, _ = self.chart()
        self.assertEqual(len(root.findall('.//*[@data-bus]')), 5)
        self.assertEqual(len(root.findall('.//{*}path')), 5)
        self.assertNotIn("T2.N", data["monitors"])

    def test_voltage_boundary_closed_form(self):
        # Unit voltage behind x. With pure Q load, V² − V + xQ = 0.
        c = radial(qd=20, vmin=.90)
        expected = .9*(1-.9)/(.25*.2)
        d = margin.publish(c, self.dest, dict(step=.37, tolerance=1e-5))
        b = d["bracket"]
        self.assertEqual(b["upper_status"], "LIMIT")
        self.assertAlmostEqual((b["lower"]+b["upper"])/2, expected, delta=1e-5)
        levels = [r["factor"] for r in d["rows"]]
        self.assertEqual(levels, sorted(set(levels)))
        self.assertEqual(levels[-1], 2.)
        self.assertIn("负荷倍数", self.chart()[1])
        for r in d["rows"]:
            self.assertAlmostEqual(r["vm_L"], (1+math.sqrt(1-.2*r["factor"]))/2, places=7)

    def test_first_nonconvergence_and_no_imputation(self):
        d = margin.publish(radial(qd=80, vmin=.3), self.dest, dict(step=.2))
        # Above lambda = 1.25 the closed-form discriminant is negative.
        self.assertEqual(d["bracket"]["upper_status"], "FAILED")
        self.assertAlmostEqual(d["bracket"]["upper"], 1.25, delta=.001)
        self.assertLess(d["summary"]["last_sample"], 2.)
        self.assertTrue(all(r["vm_L"] is None for r in d["rows"] if r["status"] == "FAILED"))
        self.assertIn("未收敛不等于物理稳定极限", self.chart()[1])

    def test_initial_failure_no_curve(self):
        d = margin.publish(radial(qd=130), self.dest, {})
        self.assertEqual(d["status"], "INITIAL_FAILED")
        self.assertIsNone(d["bracket"])
        self.assertEqual(d["summary"]["converged"], 0)
        root, svg = self.chart()
        self.assertFalse(root.findall(".//{*}path"))
        self.assertIn("无收敛样本", svg)

    def test_start_limited(self):
        d = margin.publish(radial(qd=50), self.dest, {"monitors": ["L", "H"]})
        self.assertEqual(d["status"], "INITIAL_LIMIT")
        self.assertIsNone(d["bracket"])
        self.assertEqual(d["rows"][0]["vm_H"], 1)

    def test_no_limit(self):
        d = margin.publish(radial(pd=5), self.dest, dict(start=.5, stop=.8, step=.1))
        self.assertEqual(d["status"], "CLEAR")
        self.assertIsNone(d["bracket"])
        self.assertEqual([r["factor"] for r in d["rows"]], [.5, .6, .7, .8])

    def test_bad_options(self):
        for o in [dict(start=3), dict(stop=12), dict(step=.00001), dict(tolerance=0),
                  dict(monitors=["L", "L"]), dict(monitors=["Z"]), dict(typo=5)]:
            with self.subTest(options=o), self.assertRaises(Problem):
                margin.publish(radial(pd=5), self.dest, o)
        self.assertFalse((self.dest / "margin.svg").exists())


if __name__ == "__main__":
    unittest.main()
