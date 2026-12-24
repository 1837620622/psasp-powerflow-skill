"""Numerical regressions for two operating hazards outside the static setting table."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit.common import load
from pfkit.modeling.network import normalize
from pfkit.protection import coordination


def case(name):
    return load(SKILL / "assets/options" / (name + ".json"))


class OperatingReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = coordination.run(normalize(case("grid-mutual-3w-example")))

    def test_zone_one_measures_forward_loop_at_remote_bus_in_each_online_mode(self):
        rows = [x for x in self.result["remote_checks"] if x["protection"] == "P1B"]
        self.assertEqual(len(rows), 6)
        row = next(x for x in rows if x["type"] == "1ph" and x["mode"] == "Ⅱ线检修两端接地")
        self.assertEqual(row["location"], "A")
        self.assertEqual(row["status"], "OVERREACH")
        self.assertAlmostEqual(row["zset_ohm"], 10.765259228, places=7)
        self.assertAlmostEqual(row["zabs_ohm"], 10.019883912, places=7)
        self.assertAlmostEqual(row["i_ka"], 0.21568598, places=7)
        self.assertAlmostEqual(row["circle_margin_ohm"], -0.74537, places=4)
        self.assertTrue(row["forward"])
        self.assertFalse(self.result["operating_ok"])

    def test_opened_grading_link_is_checked_as_a_real_circuit(self):
        r = self.result
        row = next(x for x in r["trip_checks"] if x["location"] == "L1@10%" and x["type"] == "3ph"
                   and x["mode"] == "最大运行方式")
        self.assertEqual(row["status"], "UNSELECTIVE")
        self.assertEqual(row["unwanted"], ["L2"])
        self.assertEqual(row["tripped"], ["L1", "L2"])
        self.assertIn("P2", row["protections"])
        self.assertFalse(any(x["mode"] == "Ⅱ线检修两端接地" and x["location"].startswith("L2@")
                             for x in r["trip_checks"]))
        self.assertEqual((r["checked_count"], len(r["failed"]), r["finding_count"]), (113, 12, 11))
        self.assertEqual([x["status"] for x in r["skipped_stages"]], ["NOT_APPLICABLE"] * 2)

    def test_static_pass_is_insufficient_when_other_circuit_is_lost(self):
        raw = case("grid-mutual-3w-pass")
        raw["mutuals"][0].update(r0m_ohm_km=0.15, x0m_ohm_km=0.55)
        r = coordination.run(normalize(raw))
        self.assertEqual((r["failed"], r["checked_count"]), ([], 138))
        self.assertGreater(r["operating_failed_count"], 0)
        self.assertFalse(r["ok"])
        self.assertTrue(any(x["location"] == "L1@99.9%" and x["type"] == "1ph"
                            and x["status"] == "UNSELECTIVE" for x in r["trip_checks"]))

    def test_scope_warnings_do_not_invent_other_relays(self):
        subset = coordination.run(normalize(case("grid-mutual-3w-pass")),
                                  {"modes": ["最小运行方式"], "protections": ["P1"]})
        self.assertEqual(subset["trip_checks"], [])
        self.assertEqual({x["protection"] for x in subset["remote_checks"]}, {"P1"})
        self.assertTrue(any("最大" in w for w in subset["operating_warnings"]))
        self.assertTrue(any("部分" in w for w in subset["operating_warnings"]))
        self.assertFalse(subset["operating_ok"])

    def test_excel_and_word_expose_separate_operating_evidence(self):
        from io import BytesIO
        from zipfile import ZipFile

        from openpyxl import load_workbook
        from pfkit.reporting import calculation_book, excel
        f = BytesIO()
        excel.checks_book(self.result, f)
        book = load_workbook(f)
        self.assertIn("对端接地", book.sheetnames)
        self.assertIn("相继跳闸", book.sheetnames)
        self.assertTrue(any("越区" in row and "P1B" in row for row in book["对端接地"].values))
        self.assertTrue(any("误切健全元件" in row and "L1@10%" in row for row in book["相继跳闸"].values))
        book.close()
        from tempfile import TemporaryDirectory
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        out = Path(folder.name) / "校核.docx"
        calculation_book.setting_book(normalize(case("grid-mutual-3w-example")), self.result, out)
        with ZipFile(out) as z:
            doc = z.read("word/document.xml").decode()
        self.assertIn("对端接地", doc)
        self.assertIn("10.019884", doc)
        self.assertIn("L1@10%", doc)
        self.assertIn("误切", doc)

    def test_no_ground_path_and_missing_service_are_not_reported_as_failure_or_success(self):
        from pfkit.protection import simulation
        from pfkit.standards.coefficients import Coefficients
        model = normalize(case("grid-pass"))
        result = simulation.simulate(model, coordination.run(model),
                                     [dict(location="C10", type="1ph"), dict(location="L2@50%", type="3ph")],
                                     Coefficients())
        self.assertEqual((result["not_applicable_count"], result["failed_count"], result["passed_count"]), (1, 0, 1))
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "INCOMPLETE")
