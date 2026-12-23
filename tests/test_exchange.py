"""Offline checks for the versioned workbook and its AC case mapping."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from xml.etree import ElementTree as ET

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import ac, exchange as ex
from pfkit.common import Problem, digest, fingerprint, load


class ExchangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "case.xlsx"
            cls.metadata = ex.write_template(path.parent)
            cls.template = path.read_bytes()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "case.xlsx"
        self.path.write_bytes(self.template)

    def edit(self, changes):
        book = load_workbook(self.path)
        try:
            for sheet, cell, value in changes:
                book[sheet][cell] = value
            book.save(self.path)
        finally:
            book.close()

    def read(self):
        return ex.import_workbook(self.path)

    def test_ring(self):
        self.assertEqual(self.metadata["sha256"], digest(self.path))
        case = self.read()
        self.assertEqual(fingerprint(case), fingerprint(load(ex.SAMPLE)))
        self.assertLess(ac.solve(case)["summary"]["max_mismatch_pu"], 1e-9)
        self.assertEqual(self.template, self.path.read_bytes())

    def test_template_cannot_replace_user_workbook(self):
        with self.assertRaises(FileExistsError):
            ex.write_template(self.path.parent)
        self.assertEqual(self.template, self.path.read_bytes())

    def test_id_conversion_with_leading_zeroes(self):
        book = load_workbook(self.path)
        try:
            for name, (_, _, fields) in ex.SHEETS.items():
                for k, key in enumerate(fields, 1):
                    if key in ex.IDS:
                        for cell in list(book[name].columns)[k-1][4:]:
                            if cell.value in {"A", "B"}:
                                cell.value = "001" if cell.value == "A" else 1
            book["Branches"]["C5"] = "1"
            book["Buses"]["G6"] = "3.8D1"
            book.save(self.path)
        finally:
            book.close()
        case = self.read()
        self.assertEqual(case["buses"][1]["pd"], 38)
        self.assertEqual(case["branches"][0]["from"], "001")
        self.assertEqual(case["branches"][0]["to"], "1")
        self.assertEqual(case["three_winding"][0]["buses"][0], "1")
        self.assertNotEqual(case["layout"]["001"], case["layout"]["1"])

    def test_layout_without_star(self):
        self.edit([("Layout", col + "9", None) for col in "ABC"])
        self.assertNotIn("T2.N", self.read()["layout"])

    def test_automatic_layout(self):
        self.edit([("Layout", f"{col}{n}", None) for n in range(5, 12) for col in "ABC"])
        self.assertNotIn("layout", self.read())

    def test_layout_missing_bus(self):
        self.edit([("Layout", col + "6", None) for col in "ABC"])
        with self.assertRaisesRegex(Problem, "Layout 未覆盖"):
            self.read()

    def test_overlapping_layout(self):
        self.edit([("Layout", "B6", 2), ("Layout", "C6", 0)])
        with self.assertRaisesRegex(Problem, "坐标重叠"):
            self.read()

    def test_tap_group_and_line_status(self):
        self.edit([("ThreeWinding", "K5", 1.01), ("ThreeWinding", "L5", 1),
                   ("ThreeWinding", "M5", 1), ("Branches", "K5", "0")])
        case = self.read()
        self.assertIs(case["branches"][0]["enabled"], False)
        self.assertEqual(case["three_winding"][0]["taps"], [1.01, 1, 1])
        self.assertLess(ac.solve(case)["summary"]["max_mismatch_pu"], 1e-9)

    def test_uncached_formula(self):
        self.edit([("Buses", "G6", "=19+19")])
        with self.assertRaisesRegex(Problem, "Buses!G6.*缓存"):
            self.read()

    def test_cached_formula(self):
        self.edit([("Buses", "G6", "=19+19")])
        with ZipFile(self.path) as z:
            parts = {name: z.read(name) for name in z.namelist()}
        sheet = "xl/worksheets/sheet3.xml"
        # openpyxl can emit an empty value as <v/>, <v /> or <v></v>.
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        worksheet = ET.fromstring(parts[sheet])
        cell = worksheet.find(f".//{ns}c[@r='G6']")
        self.assertIsNotNone(cell)
        self.assertEqual(cell.findtext(ns + "f"), "19+19")
        value = cell.find(ns + "v")
        if value is None:
            value = ET.SubElement(cell, ns + "v")
        value.text = "38"
        parts[sheet] = ET.tostring(worksheet, encoding="utf-8")
        with ZipFile(self.path, "w", ZIP_DEFLATED) as z:
            for name, data in parts.items():
                z.writestr(name, data)
        self.assertEqual(self.read()["buses"][1]["pd"], 38)

    def test_invalid_inputs(self):
        for name, cell, value, error in (
            ("Case", "A5", "unknown", "版本"),
            ("Case", "C5", "inf", "有限数"),
            ("ThreeWinding", "K5", 1.01, "三列"),
            ("ThreeWinding", "B5", "F", "不同"),
            ("Branches", "J4", "capacity", "字段"),
            ("Branches", "L6", "ignored?", "多余"),
            ("Branches", "K5", "OFF", "投运"),
            ("Branches", "B5", "Missing", "端点"),
            ("Buses", "A6", "A", "重复"),
            ("Buses", "A5", 1.5, "整数"),
            ("Buses", "A5", 10**15, "整数"),
            ("Buses", "D5", "PQ", "平衡母线"),
            ("Buses", "G6", "#DIV/0!", "错误值"),
        ):
            with self.subTest(field=f"{name}!{cell}"):
                self.path.write_bytes(self.template)
                self.edit([(name, cell, value)])
                with self.assertRaisesRegex(Problem, error):
                    self.read()

    def test_reject_macros_and_external_connections(self):
        for part in ("xl/vbaProject.bin", "xl/externalLinks/externalLink1.xml"):
            with self.subTest(part=part):
                self.path.write_bytes(self.template)
                with ZipFile(self.path, "a") as z:
                    z.writestr(part, b"test")
                with self.assertRaisesRegex(Problem, "宏"):
                    self.read()

    def test_invalid_archive(self):
        self.path.write_bytes(b"invalid")
        with self.assertRaisesRegex(Problem, "XLSX"):
            self.read()


if __name__ == "__main__":
    unittest.main()
