"""Offline flow sheet checks. © 2026 传康Kk."""
import csv
import shutil
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import ac, drawing, report
from pfkit.common import Problem, load


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name)
        case = load(Path(ac.__file__).resolve().parents[2] / "assets" / "ring.json")
        self.layout = case["layout"]
        self.r = ac.solve(case)

    def test_crosslinks_and_numbers(self):
        a = report.publish(self.r, self.dest, self.layout, render=False)
        self.assertEqual(a["mode"], "network")
        self.assertEqual([a[k] for k in ("verified_buses", "verified_branches")], [7, 8])
        self.assertEqual(a, load(self.dest / "figure-audit.json"))
        self.assertEqual(load(self.dest / "result.json"), self.r)
        self.assertEqual(len(list(self.dest.glob("*.svg"))), 1)
        html = (self.dest / "report.html").read_text(encoding="utf-8")
        svg = (self.dest / "flow.svg").read_text(encoding="utf-8")
        self.assertIn(svg, html)
        self.assertIn("独立交流潮流", svg)
        self.assertIn('data-source="independent-ac"', svg)
        self.assertNotIn("<script src", html)
        self.assertNotIn('src="http', html)
        root = ET.fromstring(svg)
        for prefix, key in [("b", "buses"), ("e", "branches")]:
            with (self.dest / (key+".csv")).open(encoding="utf-8-sig", newline="") as fp:
                data = list(csv.DictReader(fp))
            self.assertEqual(len(data), len(self.r[key]))
            for k, row in enumerate(data):
                self.assertEqual(row["id"], self.r[key][k]["id"])
                self.assertEqual(html.count(f'data-key="{prefix}{k}"'), 3)
        rev = root.find('.//*[@data-edge="L2"]')
        self.assertEqual(rev.get("data-direction"), "-1")
        self.assertLess(float(rev.get("data-pi")), 0)
        self.assertGreater(float(rev.get("data-pj")), 0)
        self.assertIn("C → B", html)
        with self.assertRaises(Problem):
            report.publish(self.r, self.dest, render=False)

    def test_svg_orientation_and_data_tamper(self):
        _, sheets = drawing.flow_sheets(self.r)
        original = sheets[0]
        root = ET.fromstring(original)
        arrow = root.find('.//*[@class="flow-arrow"]')
        arrow.set("points", "1,1 1,1 1,1")
        with self.assertRaises(Problem):
            report.audit_sheets(self.r, [ET.tostring(root)])
        with self.assertRaises(Problem):
            report.audit_sheets(self.r, [original.replace('data-edge="L2"', 'data-edge="L7"')])

    def test_null_native_and_no_fake_arrow(self):
        self.r.update(source="psasp-import")
        self.r["summary"].update(residual_mw=None, max_mismatch_pu=None, iterations=None)
        for b in self.r["buses"]:
            b.update(pg=None, qg=None, pd=None, qd=None)
            if b["virtual"]:
                b.update(kv=None, base_kv=None)
        for e in self.r["branches"]:
            e["load_pct"] = None
        first, second = self.r["branches"][:2]
        first.update(pi=first["loss"]/2, pj=first["loss"]/2)
        second.update(pi=0, pj=0, loss=0)
        self.r["summary"]["loss_mw"] = sum(e["loss"] for e in self.r["branches"])
        a = report.publish(self.r, self.dest, self.layout, render=False)
        self.assertEqual(a["arrows"], 6)
        svg = (self.dest / "flow.svg").read_text(encoding="utf-8")
        self.assertIn("双端注入", svg)
        self.assertIn("零有功", svg)
        self.assertIn("PSASP 结果导入", svg)
        self.assertNotIn("None", svg)
        self.assertIn("—", svg)
        self.r.update(source="psasp-native")
        self.assertIn("PSASP 原生计算", drawing.flow_sheets(self.r)[1][0])

    def test_refuse_impossible_or_unverified_data(self):
        for section, updates in [
                (None, {"source": "unknown"}), (None, {"converged": False}),
                (None, {"stale": True}), ("buses", {"vm": float("nan")}),
                ("buses", {"kv": 0}), ("branches", {"pj": 8888}),
                ("branches", {"qi": float("inf")}), ("branches", {"i": "BAD"}),
                ("branches", {"id": "L2"}), ("summary", {"residual_mw": 0.1}),
                ("summary", {"max_mismatch_pu": 0.1})]:
            with self.subTest(section=section, updates=updates):
                r = deepcopy(self.r)
                target = r if section is None else r[section]
                if isinstance(target, list):
                    target = target[0]
                target.update(updates)
                with self.assertRaises(Problem):
                    report.publish(r, self.dest, render=False)
                self.assertFalse(list(self.dest.iterdir()))

    def test_aliases_for_ambiguous_long_identifiers(self):
        self.r["branches"][0]["id"] = "L102_237_1"
        self.r["branches"][1]["id"] = "L102_237_2"
        report.publish(self.r, self.dest, render=False)
        html = (self.dest / "report.html").read_text(encoding="utf-8")
        self.assertIn("#L1 · L102_237_1", html)
        self.assertIn("#L2 · L102_237_2", html)
        self.assertEqual(drawing.figure_id("#L1", 4, True), "#L5")

    def test_unsafe_text_is_escaped(self):
        self.r["title"] = '小于 </title><script>alert(1)</script>'
        self.r["buses"][0]["name"] = '=cmd&<img src="x">'
        self.r["branches"][0]["id"] = '"><g onload="attack()'
        report.publish(self.r, self.dest, render=False)
        html = (self.dest / "report.html").read_text(encoding="utf-8")
        self.assertEqual(html.count("<script>"), 1)
        self.assertNotIn("<img", html)
        self.assertIn("&lt;img", html)
        with (self.dest / "buses.csv").open(encoding="utf-8-sig", newline="") as fp:
            self.assertTrue(next(csv.DictReader(fp))["name"].startswith("'="))

    def test_dense_layout_and_parallel_circuits(self):
        with self.assertRaises(Problem):
            report.publish(self.r, self.dest, {"A": [2, 3]}, render=False)
        collapsed = dict.fromkeys(self.layout, [1, 1])
        self.assertEqual(drawing.flow_sheets(self.r, collapsed)[0], "ledger")
        original = self.r["branches"][0]
        for k in range(9):
            self.r["branches"].append(dict(original, id=f"parallel-{k}", loss=0,
                                           pi=-original["pj"]))
        a = report.publish(self.r, self.dest, render=False)
        self.assertEqual((a["mode"], a["sheets"]), ("ledger", 2))
        self.assertEqual(a["verified_branches"], 17)
        self.assertIn('data-edge="parallel-8"',
                      (self.dest / "flow-002.svg").read_text(encoding="utf-8"))

    @patch.object(report, "_renderer", return_value=(None, None))
    def test_no_renderer(self, _):
        a = report.publish(self.r, self.dest)
        self.assertEqual(a["rendered_sheets"], 0)
        self.assertTrue(a["render_notes"])
        self.assertTrue((self.dest / "flow.svg").exists())
        self.assertFalse((self.dest / "flow.png").exists())

    @unittest.skipUnless(shutil.which("inkscape"), "Inkscape unavailable")
    def test_real_4k_and_pdf(self):
        a = report.publish(self.r, self.dest, self.layout)
        self.assertEqual(a["rendered_sheets"], 1, a["render_notes"])
        with (self.dest / "flow.png").open("rb") as fp:
            self.assertEqual(struct.unpack(">II", fp.read(24)[16:]), (3840, 2160))
        self.assertTrue((self.dest / "flow.pdf").read_bytes().startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
