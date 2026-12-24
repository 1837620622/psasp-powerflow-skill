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
