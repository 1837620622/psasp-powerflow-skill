"""Synthetic model inputs only. Preserve circuit rows and physical path checks."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Border, Side

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.common import Problem
from pfkit.modeling.network import load_model, normalize, read_source


def case():
    return {"buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}],
            "sources": [{"id": "SYS", "bus": "A", "sk_max_mva": 4000}],
            "lines": [{"id": "L", "from": "A", "to": "B", "length_km": 10, "x1_ohm_km": 0.4}]}


class InputShape(unittest.TestCase):
    def test_invalid_table_or_row_reports_the_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grid.json"
            for field, data in (("buses", "A"), ("buses", {"id": "A"}), ("buses", [12]),
                                ("buses", None), ("lines", [None]), ("modes", [{"neutral": "solid"}]),
                                ("protections", {}), ("assumptions", 1)):
                path.write_text(json.dumps(dict(case(), **{field: data})), encoding="utf-8")
                with self.subTest(field=field, value=data), self.assertRaisesRegex(Problem, field):
                    load_model(path)

    def test_malformed_number_identifies_equipment_and_field(self):
        for group, equipment, field in (("buses", "A", "kv"), ("lines", "L", "length_km"),
                                        ("lines", "L", "x1_ohm_km"), ("sources", "SYS", "sk_max_mva")):
            for bad in ("missing", "1e999", True):
                raw = case()
                raw[group][0][field] = bad
                with self.subTest(group=group, field=field, value=bad), self.assertRaisesRegex(
                        Problem, equipment + ".*" + field):
                    normalize(raw)
        for field in ("frequency_hz", "base_mva"):
            with self.subTest(field=field), self.assertRaisesRegex(Problem, field):
                normalize(dict(case(), **{field: "oops"}))

    def test_instrument_and_neutral_errors_identify_the_winding(self):
        for group, eq, key in (("buses", "A", "pt"), ("lines", "L", "ct"), ("transformers", "T", "ct_lv"),
                               ("transformers", "T", "hv_neutral")):
            for value in ("not-a-number", float("inf")):
                raw = case()
                raw["buses"].append(dict(id="C", kv=10.5))
                raw["transformers"] = [dict(id="T", hv="B", lv="C", sn_mva=40, uk_pct=12.5)]
                raw[group][0][key] = value
                with self.subTest(key=key, bad=value), self.assertRaisesRegex(Problem, eq + ".*" + key):
                    normalize(raw)

    def test_no_negative_downstream_time_on_lines_or_transformers(self):
        for target in (dict(line="L"), dict(transformer="T")):
            raw = case()
            raw["buses"].append(dict(id="C", kv=10.5))
            raw["transformers"] = [dict(id="T", hv="B", lv="C", sn_mva=40, uk_pct=12.5)]
            raw["protections"] = [dict(target, id="P", t_downstream=-0.5)]
            with self.subTest(target=target), self.assertRaisesRegex(Problem, "P.*t_downstream"):
                normalize(raw)
            raw["protections"][0]["t_downstream"] = 0
            self.assertEqual(normalize(raw)["protections"][0]["t_downstream"], 0)


class SheetInputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.book = Workbook()
        self.addCleanup(self.book.close)
        self.path = self.folder / "模型.xlsx"
        self.bus = self.book.active
        self.bus.title = "母线"
        self.bus.append(["编号", "基准电压"])
        self.bus.append(["A", 115])
        source = self.book.create_sheet("系统电源")
        source.append(["编号", "母线", "最大短路容量"])
        source.append(["S", "A", 4000])

    def edited(self, transform):
        self.book.save(self.path)
        target = self.folder / "edited.xlsx"
        with ZipFile(self.path) as original, ZipFile(target, "w") as edited:
            for key in original.namelist():
                blob = original.read(key)
                if key == "xl/worksheets/sheet1.xml":
                    modified = transform(blob)
                    self.assertNotEqual(blob, modified)
                    blob = modified
                edited.writestr(key, blob)
        return target

    def test_metadata_cannot_replace_tables_or_previous_keys(self):
        sheet = self.book.create_sheet("系统参数")
        sheet.append(["base_mva", 100])
        for key in ("buses", "lines", "sources", "base_mva"):
            sheet.append([key, "other"])
            self.book.save(self.path)
            with self.subTest(key=key), self.assertRaisesRegex(Problem, "系统参数.*" + key):
                read_source(self.path)
            sheet.delete_rows(2)

    def test_duplicate_alias_columns_are_never_overwritten(self):
        self.bus["C1"] = "kv"
        self.bus["C2"] = 10.5
        self.book.save(self.path)
        with self.assertRaisesRegex(Problem, "母线.*重复.*kv"):
            read_source(self.path)
        (self.folder / "buses.csv").write_text("id,kv,基准电压\nA,115,10.5\n", encoding="gbk")
        with self.assertRaisesRegex(Problem, "buses.*重复.*kv"):
            read_source(self.folder)

    def test_csv_directory_in_place_of_file_has_a_clear_error(self):
        (self.folder / "buses.csv").mkdir()
        with self.assertRaisesRegex(Problem, "buses.csv.*文件"):
            read_source(self.folder)

    def test_hydrated_files_allowed_reparse_or_online_only_refused(self):
        target = self.folder.resolve() / "buses.csv"
        target.write_text("id,kv\nA,115\n", encoding="utf-8")
        for bits in (0x400, 0x1000, 0x40000, 0x400000):
            orig = Path.lstat

            def attrs(path, extra=bits, original=orig):
                info = original(path)
                return SimpleNamespace(st_mode=info.st_mode, st_nlink=info.st_nlink, st_file_attributes=extra) \
                    if path == target else info

            with self.subTest(bits=bits), patch.object(Path, "lstat", attrs), self.assertRaises(Problem):
                read_source(self.folder)
        self.assertEqual(read_source(self.folder)["buses"][0]["id"], "A")

    def test_bad_reference_and_style_are_model_problems(self):
        for attribute in (b'r="B0"', b'r="?"', b'r="B2" s="broke"', b'r="B2" s="50000"',
                          b'r="B2" s="-1"', b'r="A2"'):
            file = self.edited(lambda b, attr=attribute: b.replace(b'r="B2"', attr))
            with self.subTest(attribute=attribute), self.assertRaisesRegex(Problem, "工作簿|母线"):
                read_source(file)

    def test_doctype_is_refused_even_without_external_resources(self):
        for enc in ("utf-8", "utf-16"):
            file = self.edited(lambda b, codec=enc: ('<!DOCTYPE worksheet>' + b.decode()).encode(codec))
            with self.subTest(enc=enc), self.assertRaisesRegex(Problem, "DTD|DOCTYPE"):
                read_source(file)

    def test_ordinary_empty_rows_and_cached_formulas(self):
        self.bus["B4"].border = Border(bottom=Side(style="thin"))
        self.book.save(self.path)
        self.assertEqual(len(load_model(self.path)["buses"]), 1)
        self.bus["B4"] = "=2+2"

        def cache_value(xml):
            root = ET.fromstring(xml)
            cell = root.find(".//{*}c[@r='B4']")
            self.assertEqual(cell.findtext("{*}f"), "2+2")
            value = cell.find("{*}v")
            if value is None:
                value = ET.SubElement(cell, cell.tag.removesuffix("c") + "v")
            value.text = "4"
            return ET.tostring(root, encoding="utf-8")

        file = self.edited(cache_value)
        # Verify both views, including openpyxl's stdlib-only XML writer in CI.
        for data_only, expected in ((True, 4), (False, "=2+2")):
            book = load_workbook(file, data_only=data_only)
            try:
                self.assertEqual(book["母线"]["B4"].value, expected)
            finally:
                book.close()
        with self.assertRaisesRegex(Problem, "母线.*B4.*公式"):
            read_source(file)

    def test_metadata_file_never_silently_discards_duplicate_table(self):
        (self.folder / "buses.csv").write_text("id,kv\nA,115\n", encoding="utf-8")
        (self.folder / "network.json").write_text('{"buses": []}', encoding="utf-8")
        with self.assertRaisesRegex(Problem, "network.json.*buses"):
            read_source(self.folder)

    def test_interchange_headers_are_case_insensitive_and_contextual(self):
        self.bus["A1"], self.bus["B1"] = "ID", "kV"
        self.bus.append(["B", 10.5])
        xf = self.book.create_sheet("变压器")
        xf.append(["编号", "高压侧", "低压侧", "额定容量", "短路电压", "中性点接地"])
        xf.append(["T", "A", "B", 40, 10.5, "不接地"])
        self.book.save(self.path)
        self.assertEqual(load_model(self.path)["transformers"][0]["hv_neutral"], "open")

    def test_formatting_scattered_past_normal_rows_is_not_real_data(self):
        self.bus["B600"].border = Border(bottom=Side(style="thin"))
        self.book.save(self.path)
        self.assertEqual(len(load_model(self.path)["buses"]), 1)

    def test_border_only_row_past_limit_must_not_hide_data(self):
        self.bus["B60001"].border = Border(bottom=Side(style="thin"))
        self.book.save(self.path)
        self.assertEqual(len(load_model(self.path)["buses"]), 1)
        for value in (115, "=115"):
            self.bus["B60001"].value = value
            self.book.save(self.path)
            with self.assertRaisesRegex(Problem, "范围"):
                load_model(self.path)

    def test_literal_equals_note_is_not_an_executable_excel_formula(self):
        self.bus["C1"] = "备注"
        self.bus["C2"] = "=进线侧"
        self.bus["C2"].data_type = "s"
        self.book.save(self.path)
        self.assertEqual(len(load_model(self.path)["buses"]), 1)
        self.bus["C2"] = "=100+10"
        self.book.save(self.path)
        with self.assertRaisesRegex(Problem, "公式"):
            load_model(self.path)


class NumericErrors(unittest.TestCase):
    def test_number_does_not_leak_float_errors(self):
        from datetime import date
        from pfkit.common import number
        for v in (date(2026, 1, 1), "-", "#N/A", "1,000"):
            with self.subTest(value=v), self.assertRaisesRegex(Problem, "数值"):
                number(v)
