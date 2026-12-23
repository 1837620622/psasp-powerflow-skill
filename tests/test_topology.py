"""Verify vector output numerically, independent of the installed renderer."""
from __future__ import annotations

import copy
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import ac, topology
from pfkit.common import Problem, load
from pfkit.report import audit_sheets

SAMPLE = Path(topology.__file__).resolve().parents[2] / "assets" / "ring.json"


class TopologyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = load(SAMPLE)
        cls.result = ac.solve(cls.case)
        cls.geo = {k: [120+x*.08, 31-y*.07] for k, (x, y) in cls.case["layout"].items()}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def draw(self, mode="singleline", coordinates=None, result=None):
        if coordinates is None:
            coordinates = self.case["layout"]
        return topology.publish(result or self.result, self.out,
                                {"mode": mode, "coordinates": coordinates})

    def svg(self):
        return (self.out / "topology.svg").read_text(encoding="utf-8")

    def test_electrical(self):
        status = self.draw()
        svg = self.svg()
        self.assertEqual(status["verified_buses"], 7)
        self.assertEqual(status["verified_branches"], 8)
        self.assertEqual(status["arrows"], 8)
        self.assertIn("无地理比例", svg)
        self.assertNotIn(" km", svg)
        self.assertIn('data-bus="T2.N"', svg)
        self.assertIn('data-edge="T2.M"', svg)
        self.assertEqual(audit_sheets(self.result, [svg])["fingerprint"], status["fingerprint"])
        with self.assertRaises(FileExistsError):
            self.draw()

    def test_geo_orientation_and_scale(self):
        self.draw("geo", self.geo)
        svg = self.svg()
        self.assertIn(" km", svg)
        places = {e.get("data-node"): [float(e.get(k)) for k in ("data-x", "data-y")]
                  for e in ET.fromstring(svg).iter() if "data-node" in e.attrib}
        self.assertEqual(places, self.geo)
        _, pos, zoom = topology._project(self.result["buses"], dict(mode="geo",
                                                                   coordinates=self.geo))
        self.assertLess(pos["C"][0], pos["B"][0])
        self.assertLess(pos["A"][1], pos["B"][1])
        self.assertAlmostEqual((pos["D"][1]-pos["C"][1])/zoom, 23.351, delta=.01)
        self.assertAlmostEqual((pos["B"][0]-pos["C"][0])/zoom, 30.557, delta=.04)

    def test_geo_rejects_invalid_ranges(self):
        for pair in ([181, 31], [119, 86], [-179, 31], [120, 20],
                     ["nan", 31], [120], [None, 31], [True, 31]):
            with self.subTest(pair=pair), self.assertRaises(Problem):
                self.draw("geo", dict(self.geo, A=pair))
        self.assertFalse((self.out / "topology.svg").exists())

    def test_all_nodes_required_and_distinct(self):
        missing = dict(self.geo)
        del missing["T2.N"]
        for wrong in (missing, dict(self.geo, Extra=[120, 31]),
                      dict(self.geo, A=self.geo["B"])):
            with self.assertRaises(Problem):
                self.draw("geo", wrong)

    def test_invalid_layout(self):
        for layout in (dict(self.case["layout"], A=[2, 2]),
                       dict(self.case["layout"], A=[1e10, 2]),
                       dict(self.case["layout"], A=[4.01, 2])):
            with self.assertRaises(Problem):
                self.draw(coordinates=layout)
        with self.assertRaises(Problem):
            self.draw(mode="automatic")

    def test_reject_stale_and_invalid_direction(self):
        with self.assertRaises(Problem):
            self.draw(result=dict(self.result, fresh=False))
        bad = copy.deepcopy(self.result)
        bad["branches"][1]["pj"] *= -1
        with self.assertRaises(Problem):
            self.draw(result=bad)

    def test_two_parallel_opposite_endpoints(self):
        small = dict(base_mva=100, buses=[dict(id="i", type="SLACK"), dict(id="j", pd=20)],
                     branches=[{"id": "L1", "from": "i", "to": "j", "x": .08},
                               {"id": "L2", "from": "j", "to": "i", "x": .08}])
        status = self.draw(coordinates={"i": [0, 0], "j": [3, 0]}, result=ac.solve(small))
        self.assertEqual(status["arrows"], 2)
        self.assertIn('data-direction="-1"', self.svg())
        self.assertIn('data-direction="1"', self.svg())

    def test_escape_names(self):
        c = copy.deepcopy(self.case)
        c["title"] = "A < B & C"
        c["buses"][0]["name"] = "<abc>"
        self.draw(result=ac.solve(c))
        self.assertIn("&lt;abc&gt;", self.svg())
        self.assertIn("A &lt; B &amp; C", self.svg())


if __name__ == "__main__":
    unittest.main()
