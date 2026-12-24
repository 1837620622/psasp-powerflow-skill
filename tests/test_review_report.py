"""Synthetic round-trip checks for protection deliverables."""
import sys
import unittest
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.reporting import excel, setting_sheet


def current_setting():
    stage = dict(key="I1", stage="Ⅰ段", values={"Ik_max_ka": 1.0}, iset_ka=1.2, iset_a=1200,
                 iset_sec_a=10, t_s=0, basis="末端短路")
    entry = dict(id="P", line="L", ct="600/5", overcurrent=dict(name="电流保护", stages=[stage]))
    coefficient = dict(key="krel_i1", name="系数", value=1.2, low=1, high=1.3, origin="user", basis="示例")
    return dict(settings=[entry], coefficients=[coefficient])


class WorkbookTests(unittest.TestCase):
    def test_input_text_remains_literal_and_calculation_formulas_survive(self):
        output = BytesIO()
        excel.powerflow_book(dict(buses=[dict(id="#N/A", name="=1+2", vm=1.02)]), output)
        ws = load_workbook(output)["母线电压"]
        self.assertEqual([(c.value, c.data_type) for c in ws[2][:3]], [("#N/A", "s"), ("=1+2", "s"), (1.02, "n")])

        setting = current_setting()
        setting["settings"][0].update(id="=1+2", line="#N/A")
        for writer, title in ((setting_sheet.setting_sheet, "保护定值单"), (setting_sheet.calculation_book, "电流保护")):
            with self.subTest(title=title):
                output = BytesIO()
                writer(setting, output)
                ws = load_workbook(output)[title]
                self.assertEqual([(c.value, c.data_type) for c in ws[2][:2]], [("=1+2", "s"), ("#N/A", "s")])
                if title == "电流保护":
                    self.assertEqual(ws["D2"].value, "='整定系数'!$C$2")
                    self.assertEqual(ws["G2"].value, "=D2*E2")
                    for cell in ("D2", "G2", "I2", "K2"):
                        self.assertEqual(ws[cell].data_type, "f")

    def test_ct_ratio_comes_from_configuration_not_rounded_secondary_current(self):
        for ct, expected, primary in (("600/5", 120, 123.456), ("600 A:5 A", 120, 123.456),
                                      ("120", 120, 123.456), ("4000/1", 4000, 1.8), (None, None, 123.456)):
            with self.subTest(ct=ct):
                setting = current_setting()
                entry = setting["settings"][0]
                entry["ct"] = ct
                stage = entry["overcurrent"]["stages"][0]
                stage.update(iset_a=primary, iset_ka=primary / 1000, iset_sec_a=round(primary / expected, 3)
                             if expected else None, values={"Ik_max_ka": primary / 1200})
                output = BytesIO()
                setting_sheet.calculation_book(setting, output)
                ws = load_workbook(output)["电流保护"]
                self.assertEqual(ws["J2"].value, expected)
                self.assertEqual(ws["K2"].value, "=G2*1000/J2" if expected else None)
