"""Synthetic round-trip checks for protection deliverables."""
import sys
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.reporting import calculation_book, excel, setting_sheet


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


def document_text(writer, *args):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.docx"
        writer(*args, path)
        with zipfile.ZipFile(path) as doc:
            return "".join(ElementTree.fromstring(doc.read("word/document.xml")).itertext())


class WordTests(unittest.TestCase):
    def test_skipped_protections_and_empty_checks_do_not_claim_full_pass(self):
        model = dict(name="示例", base_mva=100, modes=[])
        setting = current_setting()
        entry = setting["settings"][0]
        entry["zero_sequence"] = dict(name="零序保护", stages=[], skipped=True, suggestions=["无零序通路"])
        stage = entry["overcurrent"]["stages"].pop()
        entry["overcurrent"]["stages"].append(dict(stage="Ⅲ段", skipped=True, reason="缺少最大负荷电流"))
        setting.update(coordination=[], checks=[], failed=[], notice="示例")
        text = document_text(calculation_book.setting_book, model, setting)
        self.assertNotIn("全部灵敏度与配合校验通过", text)
        self.assertIn("无可判定的校验结果", text)
        self.assertIn("跳过 2 项", text)

        setting["coordination"] = [dict(upstream="P", downstream="Q", kind="上下级关系", item="不配合点",
                                        ok=True, detail="环网")]
        text = document_text(calculation_book.setting_book, model, setting)
        self.assertIn("无可判定的校验结果", text)

        check = dict(name="最小保护范围", value=0.2, required=">=0.15", ok=True)
        stage["checks"] = [check]
        entry["overcurrent"]["stages"].insert(0, stage)
        setting["checks"] = [check]
        text = document_text(calculation_book.setting_book, model, setting)
        self.assertNotIn("全部灵敏度与配合校验通过", text)
        self.assertIn("已完成的 1 项校验通过", text)
        self.assertIn("跳过 2 项", text)

        check.update(ok=False, value=0.1)
        setting["failed"] = [check]
        text = document_text(calculation_book.setting_book, model, setting)
        self.assertIn("1 项校验未通过", text)
        self.assertIn("跳过 2 项", text)

    def test_verification_reports_missing_native_faults_and_problems(self):
        model = dict(name="示例")
        row = dict(mode="最大", location="A", type="3ph", quantity="fault_ka", theory=1.0,
                   native=1.0, rel_error=0.0, ok=True)
        comparison = dict(rows=[row], tolerance=0.05, passed=1, failed=0, max_rel_error=0.0, ok=True)
        text = document_text(calculation_book.verification_report, model, [], comparison)
        self.assertIn("PSASP 原生结果对比通过", text)
        self.assertNotIn("未匹配", text)

        # Older comparison summaries may mark a matched subset as passing.
        comparison["missing"] = [dict(mode="最小", location="B-404", type="2phg"),
                                 dict(mode=None, location="C-404", type="1ph")]
        text = document_text(calculation_book.verification_report, model, [], comparison)
        self.assertIn("PSASP 原生结果对比未通过", text)
        self.assertIn("未匹配", text)
        for item in ("最小", "B-404", "2phg", "未指定", "C-404", "1ph"):
            self.assertIn(item, text)

        comparison.update(ok=False, missing=[], problems=["第 3 行缺少可比较量", "第 4 行重复"])
        text = document_text(calculation_book.verification_report, model, [], comparison)
        self.assertIn("PSASP 原生结果对比未通过", text)
        for problem in comparison["problems"]:
            self.assertIn(problem, text)
