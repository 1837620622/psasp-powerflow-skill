"""Exercise file evidence, diagnostics and UI boundaries without launching an imitation engine."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit import binding, computer, field, native
from pfkit.common import Problem, load, verify
from pfkit.fieldlog import Journal
from pfkit.service import Service
from test_native import _cards, _write


class FieldChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.job = self.root / "工程 甲" / "Temp"
        self.job.mkdir(parents=True)
        for key, value in _cards().items():
            _write(self.job, key, value)
        self.svc = Service(self.root)

    def test_raw_only_keeps_original_units(self):
        state = native.read_raw(self.job)
        self.assertNotIn("converged", state)
        self.assertFalse(state["units_verified"])
        self.assertEqual(state["branches"][0]["pi_raw"], .51)
        self.assertEqual(state["buses"][1]["angle_raw"], -1.5)
        with self.assertRaises(Problem):
            field.checked_raw(self.root, state)
        (self.job / "LFCAL.LIS").unlink()
        with self.assertRaises(Problem):
            native.read_raw(self.job)

    def test_select_jobs_prioritize_no_old_runs(self):
        self.assertEqual(field.selected_folder(self.job.parent), self.job)
        self.assertEqual(field.selected_folder(self.job / "LF.L1"), self.job)
        self.svc.call("snapshot", "工程 甲/Temp")
        self.assertEqual(field.folders([self.root, self.root]), [self.job])
        (self.job.parent / "LF.L0").touch()
        with self.assertRaises(Problem):
            field.selected_folder(self.job.parent)

    def test_discovery_does_not_claim_a_solver_run(self):
        for success in (True, False):
            j = Journal(self.root)
            j.safe.update(discovery_only=True, ok=success)
            receipt = j.finish()
            status = (j.folder / "检查结果.txt").read_text(encoding="utf-8-sig")
            self.assertIn("安装检查通过，未执行原生计算" if success else "安装检查未通过", status)
            self.assertNotIn("实机检查通过", status)
            self.assertFalse(receipt["native_tested"])

    def test_share_contains_no_local_values(self):
        j = Journal(self.root)
        j.step("native")
        j.local.update(secret="private99", path=str(self.root))
        j.versions({"engine_version": "7.4.1.0", "gui_version": "secret_name"})
        j.note(ValueError("PSASP 原始路径 private99 个案姓名"))
        result = j.finish()
        self.assertTrue(verify(j.folder)["ok"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["gui_version"], "unknown")
        with ZipFile(j.folder / "support.zip") as z:
            self.assertEqual(z.namelist(), ["support.json"])
            data = z.read("support.json").decode()
            for word in ("private99", "secret_name", "个案姓名", self.root.name):
                self.assertNotIn(word, data)
        self.assertIn("private99", load(j.folder / "report.json")["secret"])

    def test_missing_binding_stops_and_creates_evidence(self):
        with patch.dict(os.environ, {"PSASP_LF_EXE": ""}):
            result = self.svc.call("fieldtest", "工程 甲/Temp", confirm=True)
        self.assertFalse(result["native_tested"])
        self.assertFalse(result["ok"])
        self.assertTrue(verify(self.svc.resolve(result["run"]))["ok"])
        self.assertTrue(self.svc.resolve(result["run"] + "/support.zip").is_file())

    def test_binding_rejects_project_executable_and_conflicts(self):
        with self.assertRaises(Problem):
            binding.encode({"engine": str(self.job / "LF.L0"), "conflict": True}, self.root)
        with self.assertRaises(Problem):
            binding.encode({"engine": str(self.job / "LF.L1")}, self.root)

    def test_read_only_discovery_and_encoding(self):
        self.assertTrue(self.svc.call("discover")["read_only"])
        answer = self.svc.call("encoding", "工程 甲/Temp/LF.L1", options={"encoding": "cp936"})
        self.assertEqual(answer["encoding"], "gbk")
        self.assertEqual(answer["newline"], "CRLF")
        self.assertFalse((self.root / "runs").exists())

    def test_export_route_does_not_choose_ui(self):
        route = self.svc.call("route", "工程 甲/Temp", options={"task": "export"})
        self.assertEqual(route["next_action"], "collect")
        self.assertFalse(route["computer_use"])

    def test_require_confirmation_before_native_or_interface(self):
        with self.assertRaises(Problem):
            self.svc.call("fieldtest", "工程 甲/Temp")
        with patch.dict(os.environ, {"PSASP_ALLOW_UI": "1"}):
            for command in ("act", "invoke", "desktop"):
                with self.assertRaisesRegex(Problem, "fallback_reason"):
                    self.svc.call(command, "工程 甲/Temp", options={"action": "click"}, confirm=True)
        with patch.dict(os.environ, {"PSASP_ALLOW_UI": "0"}):
            with self.assertRaisesRegex(Problem, "ALLOW_UI"):
                self.svc.call("act", "工程 甲/Temp", options={"fallback_reason": "dialog_only"}, confirm=True)
        self.assertFalse((self.root / "runs").exists())

    def test_translate_view_and_reject_untrusted_coordinates(self):
        state = dict(width=1200, height=900, client_rect=[10, 70, 1150, 800])
        photo = {"view": {"rect": [30, 100, 410, 320]}}
        params = {"space": "view", "x": 4, "y": 10}
        self.assertEqual(computer.translate("click_at", params, state, photo), {"x": 34, "y": 110})
        for extra in ({"space": "window"}, {"x": -1}, {"x": 410}, {"y": 320}, {"script": "x"}):
            with self.assertRaises(Problem):
                computer.translate("click_at", {**params, **extra}, state, photo)

    def test_never_pick_a_different_or_minimized_window(self):
        choices = [{"hwnd": n, "minimized": n == 1} for n in (1, 2, 3)]
        self.assertEqual(field.choose_window(choices, 2)["hwnd"], 2)
        for h in (1, 4, None):
            with self.assertRaises(Problem):
                field.choose_window(choices, h)
