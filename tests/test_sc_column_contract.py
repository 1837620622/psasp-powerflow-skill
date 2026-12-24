"""Short-circuit tables must use a consistent set of quantities across fault rows."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.short_circuit import parser
from pfkit.verification import comparison


class ColumnContract(unittest.TestCase):
    def setUp(self):
        self.a = dict(mode="大", location="甲", type="3ph", fault_ka=2.0)
        self.b = dict(mode="大", location="乙", type="3ph", fault_ka=0.0)
        self.theory = dict(source="theory-python", faults=[dict(self.a, ia_ka=2), dict(self.b, ia_ka=0)])

    def compare(self, *rows, **options):
        return comparison.compare(self.theory, dict(source="psasp-sc-import", faults=list(rows)), **options)

    def test_mapped_optional_blank_or_short_row_stays_invalid_through_comparison(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "短路.csv"
            path.write_text("位置,类别,短路,相电流\n甲,3ph,2,2\n乙,3ph,0,\n丙,3ph,0\n", encoding="gbk")
            native = parser.read(path, dict(mode="大", units={"current": "kA"}, columns=dict(
                location="位置", type="类别", fault_ka="短路", ia_ka="相电流")))
        self.assertFalse(native["ok"])
        self.assertEqual([r["location"] for r in native["faults"]], ["甲"])
        self.assertEqual(len(native["problems"]), 2)
        for problem, row in zip(native["problems"], (3, 4), strict=True):
            self.assertIn(f"第 {row} 行", problem)
            self.assertIn("ia_ka", problem)
        out = comparison.compare(self.theory, native)
        self.assertFalse(out["ok"])
        self.assertEqual(out["problems"], native["problems"])

    def test_quantity_unknown_to_theory_cannot_be_silently_skipped(self):
        out = self.compare(dict(self.a, i2_ka=0.0))
        self.assertFalse(out["ok"])
        self.assertIn("i2_ka", out["problems"][0])

    def test_partial_column_must_be_reported_regardless_of_row_order(self):
        full = dict(self.a, ia_ka=2)
        for rows in ((full, self.b), (self.b, full)):
            with self.subTest(rows=rows):
                out = self.compare(*rows)
                self.assertFalse(out["ok"])
                self.assertEqual(out["passed"], 3)
                self.assertEqual(len(out["problems"]), 1)
                self.assertIn("乙", out["problems"][0])
                self.assertIn("ia_ka", out["problems"][0])

    def test_fault_magnitude_is_required_even_if_absent_from_all_rows(self):
        row = dict(self.a, ia_ka=2)
        del row["fault_ka"]
        out = self.compare(row)
        self.assertFalse(out["ok"])
        self.assertIn("fault_ka", out["problems"][0])

    def test_unmapped_theoretical_extras_not_required_and_literal_zero_compares(self):
        self.assertTrue(self.compare(self.a, self.b)["ok"])
        out = self.compare(dict(self.a, ia_ka=2), dict(self.b, ia_ka=0))
        self.assertTrue(out["ok"])
        self.assertEqual(out["passed"], 4)
        self.assertTrue(self.compare(dict(self.a, ia_ka=2), self.b, quantities=["fault_ka"])["ok"])


class NotApplicable(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "混合故障.csv"
        self.header = "位置,类别,短路,剩余电流,容量"
        self.mapping = dict(mode="大", units={"current": "kA"}, type_map={"K": "3ph"},
                            columns=dict(location="位置", type="类别", fault_ka="短路",
                                         i3i0_ka="剩余电流", sk_mva="容量"))
        self.theory = dict(source="theory-python", faults=[
            dict(mode="大", location="甲", type="3ph", fault_ka=2, i3i0_ka=0, sk_mva=380),
            dict(mode="大", location="乙", type="1ph", fault_ka=1, i3i0_ka=1, sk_mva=None)])

    def read(self, *lines):
        self.path.write_text("\n".join((self.header, *lines)) + "\n", encoding="gbk")
        return parser.read(self.path, self.mapping)

    def test_blank_mixed_export_is_tracked_separately_and_never_imputed(self):
        native = self.read("甲,K,2, ,380", "乙,单相接地,1,1,")
        self.assertTrue(native["ok"])
        self.assertIsNone(native["faults"][0]["i3i0_ka"])
        self.assertIsNone(native["faults"][1]["sk_mva"])
        out = comparison.compare(self.theory, native)
        self.assertTrue(out["ok"])
        self.assertEqual((out["passed"], out["failed"]), (4, 0))
        for result in (native, out):
            self.assertEqual([(r["row"], r["quantity"]) for r in result["not_applicable"]],
                             [(2, "i3i0_ka"), (3, "sk_mva")])
            self.assertTrue(all(r["reason"] for r in result["not_applicable"]))
        explicit = comparison.compare(self.theory, native, quantities=["fault_ka", "i3i0_ka", "sk_mva"])
        self.assertFalse(explicit["ok"])
        self.assertEqual(len(explicit["problems"]), 2)

    def test_report_explains_skipped_quantities(self):
        from zipfile import ZipFile
        from pfkit.reporting.calculation_book import verification_report
        out = comparison.compare(self.theory, self.read("甲,K,2, ,380", "乙,单相接地,1,1,"))
        doc = self.path.with_suffix(".docx")
        verification_report(dict(name="混合故障"), [], out, doc)
        with ZipFile(doc) as z:
            text = z.read("word/document.xml").decode()
        self.assertIn("不适用", text)
        self.assertIn("sk_mva", text)
        self.assertIn("i3i0_ka", text)

    def test_recorded_nonzero_residual_is_compared_without_rounding(self):
        for residual in ("0", "1e-15", "0.2"):
            with self.subTest(residual=residual):
                native = self.read(f"甲,K,2,{residual},380")
                out = comparison.compare(self.theory, native)
                self.assertEqual(out["ok"], residual == "0")
                self.assertEqual(len(out["rows"]), 3)
                self.assertEqual(out["not_applicable"], [])

    def test_nonblank_single_phase_capacity_is_not_excused(self):
        native = self.read("乙,1ph,1,1,0")
        out = comparison.compare(self.theory, native)
        self.assertFalse(out["ok"])
        self.assertIn("sk_mva", out["problems"][0])

    def test_malformed_values_or_required_blanks_remain_invalid(self):
        native = self.read("甲,K,2,0,380", "丙,K,2,=0,380", "丁,K,2,0,", "戊,1ph,1,,",
                           "己,1ph,1,1,=1", "庚,1ph,1,1", "辛,2phg,1,,", "壬,K,,0,380")
        self.assertFalse(native["ok"])
        self.assertEqual(len(native["problems"]), 7)
        self.assertEqual(len(native["faults"]), 1)

    def test_excel_trailing_blank_is_a_mapped_cell_not_a_zero(self):
        from openpyxl import Workbook
        file = self.path.with_suffix(".xlsx")
        book = Workbook()
        book.active.append(self.header.split(","))
        book.active.append(["甲", "K", 2, None, 380])
        book.active.append(["乙", "1ph", 1, 1, None])
        book.save(file)
        native = parser.read(file, self.mapping)
        self.assertTrue(native["ok"])
        self.assertEqual(len(native["not_applicable"]), 2)
        self.assertTrue(comparison.compare(self.theory, native)["ok"])

    def test_non_three_phase_capacity_is_never_derived_from_current(self):
        native = self.read("甲,2ph,2,0,", "乙,2phg,1,1,")
        self.assertTrue(native["ok"])
        self.assertEqual([n["type"] for n in native["not_applicable"]], ["2ph", "2phg"])
        ref = dict(source="theory-python", faults=[dict(r, sk_mva=None) for r in native["faults"]])
        out = comparison.compare(ref, native)
        self.assertTrue(out["ok"])
        self.assertEqual((out["passed"], len(out["not_applicable"])), (4, 2))

    def test_anomalous_theoretical_residual_cannot_be_hidden_by_a_blank(self):
        native = self.read("甲,K,2,,380")
        self.theory["faults"][0]["i3i0_ka"] = 0.002
        out = comparison.compare(self.theory, native)
        self.assertFalse(out["ok"])
        self.assertTrue(out["problems"])
        self.assertEqual(out["not_applicable"], [])

class MalformedRows(unittest.TestCase):
    def test_fault_identity_never_raises_keyerror_or_infers_an_unusable_match(self):
        from pfkit.common import Problem
        for side, field in (("theory", "mode"), ("native", "type"), ("native", "location")):
            with self.subTest(side=side, field=field):
                ref = dict(mode="A", location="B", type="3ph", fault_ka=1)
                imported = dict(ref)
                del (ref if side == "theory" else imported)[field]
                with self.assertRaisesRegex(Problem, field):
                    comparison.compare(dict(source="theory-python", faults=[ref]),
                                       dict(source="psasp-sc-import", faults=[imported]))
