"""Cross-command regressions with a synthetic model only."""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))

from pfkit.common import Problem, load, save
from pfkit.service import Service


class GridWorkflows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.grid = self.root / "grid.json"
        self.service = Service(self.root)
        self.data = load(SKILL / "assets" / "options" / "grid-example.json")
        save(self.grid, self.data)

    def _comparison(self):
        calc = self.service.call("shortcircuit", "grid.json", options=dict(
            modes=["最大运行方式"], buses=["B"], types=["3ph"]))
        ka = calc["faults"][0]["fault_ka"]
        (self.root / "sc.csv").write_text(f"bus,type,ka\nB,3ph,{ka}\n", "utf-8")
        imp = self.service.call("scimport", "sc.csv", options=dict(
            columns=dict(location=0, type=1, fault_ka=2), units={"current": "kA"}))
        result = self.service.call("sccompare", calc["run"], other=imp["run"])
        self.assertTrue(result["ok"])
        return result["run"]

    def test_comparison_from_different_network_cannot_enter_setting_report(self):
        run = self._comparison()
        self.data["lines"][0]["length_km"] += 4
        save(self.grid, self.data)
        with self.assertRaisesRegex(Problem, "模型"):
            self.service.call("setting", "grid.json", options={"compare_run": run})

    def test_comparison_from_same_network_is_traceable(self):
        run = self._comparison()
        out = self.service.call("setting", "grid.json", options={"compare_run": run})
        evidence = load(self.root / run / "summary.json")
        self.assertEqual(out["model_hash"], evidence["model_hash"])
        self.assertTrue(out["comparison_ok"])
        self.assertEqual(len(evidence["native_file_sha256"]), 64)

    def test_setting_uses_selected_modes_and_voltage_for_all_outputs(self):
        opts = {"modes": ["最小运行方式"], "coefficients": {"prefault_v": 1.05}, "hand_buses": ["B"]}
        out = self.service.call("setting", "grid.json", options=opts)
        self.assertEqual([r["mode"] for r in out["hand"]], opts["modes"])
        self.assertEqual(out["sc_fault_count"], len(self.data["buses"]) * 4)
        self.assertEqual(out["sc_prefault_v"], 1.05)
        for filename in ("整定计算书.docx", "定值编制说明.docx"):
            with zipfile.ZipFile(self.root / out["run"] / filename) as archive:
                text = archive.read("word/document.xml").decode()
                self.assertNotIn("最大运行方式", text)
                self.assertIn("最小运行方式", text)

    def test_inconsistent_reporting_options_are_rejected(self):
        for option in [{"modes": ["最大运行方式"]}, {"prefault_v": 1.05}, {"include_charging": True}]:
            with self.subTest(option=option), self.assertRaisesRegex(Problem, "整定"):
                self.service.call("setting", "grid.json", options=dict(
                    modes=["最小运行方式"], short_circuit=option))

    def test_explicitly_read_only_requests_do_not_recompute(self):
        for text in ("只看短路计算结果，不要重算", "只查看保护定值", "不要做保护动作仿真",
                     "Read-only relay setting review", "不要重算，只核对原生短路报表"):
            with self.subTest(text=text):
                plan = self.service.call("route", options={"request": text})
                self.assertFalse(plan["requires_confirmation"])
                self.assertFalse(set(s["action"] for s in plan["steps"]) &
                                 {"model", "shortcircuit", "setting", "simulate", "scnative"})

    def test_route_does_not_switch_software_or_write_cards_implicitly(self):
        for text in ("PowerFactory 短路计算", "MATPOWER 短路计算"):
            with self.subTest(text=text):
                plan = self.service.call("route", options={"request": text})
                self.assertEqual(plan["steps"], [])
                self.assertTrue(plan["needs"])
        for text in ("检查 PSASP 网络模型", "电网建模，不要写卡片"):
            plan = self.service.call("route", options={"request": text})
            self.assertNotIn("options", plan["steps"][0]["arguments"])
        plan = self.service.call("route", options={"request": "从参数表生成 PSASP 卡片"})
        self.assertTrue(plan["steps"][0]["arguments"]["options"]["write_cards"])

    def test_only_native_short_circuit_uses_job_not_synthetic_engine(self):
        (self.root / "Job").mkdir()
        (self.root / "Job" / "LF.L1").write_bytes(b"input")
        out = self.service.call("route", "Job", options={"request": "只用 PSASP 原生短路计算"})
        self.assertEqual([s["action"] for s in out["steps"]], ["scnative"])
        self.assertEqual(out["steps"][0]["arguments"]["folder"], "Job")
        self.assertTrue(out["requires_confirmation"])
        self.assertFalse(out["execution"])

    def test_native_table_import_does_not_need_a_model(self):
        (self.root / "sc.csv").write_bytes(b"table")
        out = self.service.call("route", "sc.csv", options={"request": "导入原生短路结果，不重新计算"})
        self.assertEqual([s["action"] for s in out["steps"]], ["scimport"])
        self.assertEqual(out["steps"][0]["arguments"]["path"], "sc.csv")
        self.assertFalse(out["requires_confirmation"])

    def test_model_write_switch_and_card_code_are_typed(self):
        for opts in ({"write_cards": "false"}, {"write_cards": 1},
                     {"write_cards": True, "pv_code": True}, {"write_cards": True, "pv_code": -1.5}):
            with self.subTest(opts=opts), self.assertRaises(Problem):
                self.service.call("model", "grid.json", options=opts)
        self.assertEqual(list(self.root.rglob("psasp-cards")), [])

    def test_empty_and_duplicate_fault_jobs_are_not_success(self):
        for option in ({"types": []}, {"modes": []}, {"modes": "最大运行方式"}, {"zf_ohm": []},
                       {"types": ["3ph", "三相"]}, {"buses": ["A", "A"]}, {"zf_ohm": [1, 1.0]}):
            with self.subTest(option=option), self.assertRaises(Problem):
                self.service.call("shortcircuit", "grid.json", options=option)
        out = self.service.call("shortcircuit", "grid.json", options={"modes": ["丁站检修"], "buses": ["D10"]})
        self.assertFalse(out["ok"])
        self.assertEqual(len(out["skipped"]), 1)
        self.assertEqual(out["fault_count"], 0)

    def test_outaged_protection_reported_in_word_excel_and_overall_status(self):
        from openpyxl import load_workbook
        result = self.service.call("setting", "grid.json",
                                   options={"protections": ["PB", "PT2"], "modes": ["丁站检修"]})
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed_count"], 0)
        self.assertEqual(result["skipped"][0]["id"], "PT2")
        run = self.root / result["run"]
        with zipfile.ZipFile(run / "整定计算书.docx") as archive:
            text = archive.read("word/document.xml").decode()
            self.assertIn("PT2", text)
            self.assertIn("均停运", text)
        book = load_workbook(run / "灵敏度及配合校验.xlsx", read_only=True)
        try:
            self.assertEqual(book["未整定"]["A2"].value, "PT2")
        finally:
            book.close()

    def test_missing_explicit_hand_bus_cannot_pass_or_disappear(self):
        result = self.service.call("setting", "grid.json",
                                   options={"protections": ["PB"], "hand_buses": ["未知站"]})
        self.assertFalse(result["ok"])
        self.assertTrue(result["hand_problems"])

    def test_service_and_solver_share_reclosing_flag(self):
        for p in self.data["protections"]:
            if "recloser" in p["types"]:
                p["types"].remove("recloser")
        save(self.grid, self.data)
        out = self.service.call("setting", "grid.json", options={"reclose_all": True})
        self.assertIn("recloser", out["settings"][0])
        with self.assertRaisesRegex(Problem, "reclose_all"):
            self.service.call("simulate", "grid.json", options={"reclose_all": "false"})
