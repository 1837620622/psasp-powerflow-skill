"""Short-circuit evidence contracts. No installed software or live solver."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.common import Problem, digest, load, verify
from pfkit.service import Service
from pfkit.short_circuit import native_sc, parser
from pfkit.verification import comparison


class RawEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "work"
        self.service = Service(self.root)
        self.src = self.root / "Job"
        self.src.mkdir()
        self.card = self.src / "LF.L1"
        self.card.write_bytes(b"input")
        self.binary = self.root.parent / "placeholder.exe"
        self.binary.write_bytes(b"unexecutable test data")
        self.approval = dict(inputs={"LF.L1": digest(self.card)},
                             installation=dict(path=str(self.binary.resolve()), sha256=digest(self.binary)))

    def collect(self, message, change=None):
        def evidence(*args, cwd, **kwargs):
            if change:
                change(cwd)
            (cwd / "SC.OUT").write_bytes(message)
            return SimpleNamespace(returncode=0)

        with patch("pfkit.consent.consume", return_value=self.approval), \
                patch.object(native_sc, "_executable", return_value=self.binary), \
                patch.object(native_sc.subprocess, "run", side_effect=evidence):
            return self.service.call("scnative", "Job", confirm=True)

    def test_seals_raw_evidence_without_patch_profile(self):
        result = self.collect(b"short-circuit calculation completed")
        self.assertTrue(result["ok"])
        self.assertFalse(result["verified"])
        self.assertNotIn("profile_hint", result)
        self.assertTrue(verify(self.root / result["run"])["ok"])
        self.assertEqual(result["inputs"], self.approval["inputs"])

    def test_unknown_result_kept_but_not_reported_successful(self):
        result = self.collect(b"no completion marker")
        self.assertFalse(result["ok"])
        self.assertFalse(result["verified"])
        log = load(self.root / result["run"] / "native-sc-run.json")
        self.assertEqual(log["ok"], result["ok"])

    def test_changed_inputs_and_engine_rejected_before_launch(self):
        for file in (self.card, self.binary):
            with self.subTest(file=file.name):
                original = file.read_bytes()
                file.write_bytes(b"changed after consuming approval")
                with self.assertRaisesRegex(Problem, "授权"):
                    self.collect(b"short-circuit completed", lambda _: self.fail("unexpected launch"))
                file.write_bytes(original)

    def test_disappearing_input_in_work_copy_invalidates_outputs(self):
        with self.assertRaisesRegex(Problem, "输入"):
            self.collect(b"short-circuit completed", lambda wd: (wd / "LF.L1").unlink())
        self.assertEqual(self.card.read_bytes(), b"input")

    def test_lowercase_source_names(self):
        self.card.rename(self.src / "lf.l1")
        self.assertTrue(self.collect(b"short-circuit completed")["ok"])

    def test_result_is_not_an_input_card(self):
        (self.src / "LF.LP1").write_bytes(b"result")
        with self.assertRaises(Problem):
            native_sc.plan(self.src, {"inputs": ["LF.LP1"]})


class ImportRows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "短路.csv"
        self.columns = dict(location="位置", type="类型", fault_ka="电流")
        self.mapping = dict(columns=self.columns, units={"current": "kA"})
        self.file.write_text("位置,类型,电流\nA,3ph,1\n", "gbk")

    def test_explicit_column_and_unit_contract(self):
        for bad in (dict(columns=self.columns), dict(columns=dict(self.columns, fault_ka=-1)),
                    dict(columns=dict(self.columns, i3i0_ka=2)), dict(header_row=True),
                    dict(units={"current": "pu", "base_mva": 0}, columns=dict(self.columns, kv_base=3))):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                parser.read(self.file, bad if bad == {"columns": self.columns} else self.mapping | bad)

    def test_empty_mapped_cell_does_not_turn_into_zero(self):
        self.file.write_text("位置,类型,电流\nA,3ph,0\nB,2ph,\n,3ph,1\nD,3ph,-1\nE,3ph,=0\n", "gbk")
        result = parser.read(self.file, self.mapping)
        self.assertEqual([row["fault_ka"] for row in result["faults"]], [0])
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["problems"]), 4)

    def test_three_phase_max_requires_all_three_magnitudes(self):
        self.file.write_text("位置,类型,A,B,C\n甲,2ph,0,5,6\n", "utf-8")
        cols = dict(location="位置", type="类型", ia_ka="A")
        with self.assertRaises(Problem):
            parser.read(self.file, dict(self.mapping, columns=cols))
        row = parser.read(self.file, dict(self.mapping, columns=dict(cols, ib_ka="B", ic_ka="C")))["faults"][0]
        self.assertEqual(row["fault_ka"], 6)

    def test_sheet_selection_and_literal_values_only(self):
        from openpyxl import Workbook
        file = self.file.with_suffix(".xlsx")
        book = Workbook()
        book.active.append(["位置", "类型", "电流"])
        book.active.append(["B", "1ph", "=1"])
        book.active.append(["A", "3ph", 2])
        book.create_sheet("备注")
        book.save(file)
        with self.assertRaisesRegex(Problem, "sheet"):
            parser.read(file, self.mapping)
        rows = parser.read(file, dict(self.mapping, sheet=book.active.title))
        self.assertFalse(rows["ok"])
        self.assertEqual([r["location"] for r in rows["faults"]], ["A"])


class CompareRows(unittest.TestCase):
    def setUp(self):
        self.row = dict(mode="大", location="甲", type="3ph", fault_ka=1.0)
        self.theory = dict(source="theory-python", faults=[self.row])
        self.native = dict(source="psasp-sc-import", faults=[self.row])

    def test_problem_rows_cannot_disappear_behind_matching_values(self):
        for extra in (dict(problems=["第 3 行 电流缺失"]), dict(faults=[self.row, dict(self.row, location="乙")])):
            with self.subTest(extra=extra):
                result = comparison.compare(self.theory, self.native | extra)
                self.assertFalse(result["ok"])
                self.assertEqual(result["passed"], 1)
                self.assertTrue(result["missing"] or result["problems"])

    def test_duplicate_fault_key_does_not_overwrite_or_count_twice(self):
        for side in ("native", "theory"):
            with self.subTest(side=side):
                duplicate = dict(faults=[self.row, self.row])
                a = self.theory | duplicate if side == "theory" else self.theory
                b = self.native | duplicate if side == "native" else self.native
                with self.assertRaisesRegex(Problem, "重复"):
                    comparison.compare(a, b)

    def test_checks_mapped_currents_and_unsigned_absolute_error(self):
        a = dict(self.theory, faults=[dict(self.row, ia_ka=1)])
        b = dict(self.native, faults=[dict(self.row, ia_ka=2)])
        out = comparison.compare(a, b)
        self.assertFalse(out["ok"])
        self.assertEqual(out["worst"]["quantity"], "ia_ka")
        self.assertEqual(out["worst"]["abs_diff"], 1.0)

    def test_coverage_is_explicit_for_subset_of_theory(self):
        a = dict(self.theory, faults=[self.row, dict(self.row, location="乙")])
        out = comparison.compare(a, self.native)
        self.assertEqual(out["unchecked_theory_count"], 1)
        self.assertEqual(out["matched_fault_count"], 1)
        self.assertTrue(out["ok"])

    def test_ambiguous_mode_returns_missing_without_cross_matching(self):
        a = dict(self.theory, faults=[self.row, dict(self.row, mode="小")])
        b = dict(self.native, faults=[self.row, dict(self.row, mode=None)])
        out = comparison.compare(a, b)
        self.assertEqual(len(out["missing"]), 1)
        self.assertFalse(out["ok"])
