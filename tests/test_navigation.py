"""Offline checks for selecting and binding an observed command. No vendor session."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import navigation as nav
from pfkit.common import Problem
from pfkit.desktop import _token


def snapshot(*paths, buttons=(), **changes):
    result = dict(source="PSASP_WINDOW", application="psasp", title="工程", file_version="6.2.0.0",
                  token=_token({"token": "layout"}), hwnd=55, pid=72, process_start_filetime="12345",
                  active=True, enabled=True,
                  menus=[dict(path=label, command=i+2, enabled=True) for i, label in enumerate(paths)],
                  controls=[dict(role="button", label=label, enabled=True, control=i+11)
                            for i, label in enumerate(buttons)])
    result.update(changes)
    return result


class NavigationTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"PSASP_ALLOW_UI": "1"})
        env.start()
        self.addCleanup(env.stop)
        handle = patch.object(nav, "desktop")
        self.desktop = handle.start()
        self.addCleanup(handle.stop)
        self.dest = Path(".")

    def test_all_intents_in_three_languages(self):
        self.assertEqual(len(nav._CAPTIONS), 11)
        for intent, aliases in nav._CAPTIONS.items():
            for caption in aliases:
                result = nav._resolve(snapshot(caption), intent, None)
                self.assertTrue(result["executable"], (intent, caption))
                self.assertEqual(result["display_name"], caption)
        self.desktop.assert_not_called()

    def test_only_exact_leaf_with_mnemonic(self):
        self.desktop.return_value = snapshot("潮流计算 / 退出", "计算 / 潮流计算(&P)...", "最优潮流计算")
        result = nav.plan({"intent": "power_flow"}, self.dest)
        self.desktop.assert_called_once_with("controls", {"hwnd": None}, self.dest)
        self.assertEqual(result["command"], 3)
        self.assertEqual(result["language"], "zh-Hans")
        self.assertEqual(result["file_version"], "6.2.0.0")
        self.assertFalse(result["verified_simulation"])
        self.assertEqual(nav._resolve(snapshot("分析 / 暫態穩定"), "transient", None)["language"], "zh-Hant")
        self.assertEqual(nav._resolve(snapshot("&Load Flow…"), "power_flow", None)["language"], "en")

    def test_ambiguous_disabled_or_hidden(self):
        data = snapshot("分析 / 短路计算", buttons=["短路计算"])
        self.assertEqual(nav._resolve(data, "short_circuit", None)["status"], "ambiguous")
        self.assertIsNone(nav._resolve(data, "short_circuit", None)["plan"])
        selected = nav._resolve(data, "short_circuit", {"label": "短路计算"})
        self.assertEqual(selected["control"], 11)
        data["controls"][0]["enabled"] = False
        self.assertEqual(nav._resolve(data, "short_circuit", {"label": "短路计算"})["status"], "disabled")
        data["menus"].append(dict(path="其他", command=2, enabled=False))
        selected = nav._resolve(data, "short_circuit", {"path": "分析 / 短路计算"})
        self.assertEqual(selected["status"], "ambiguous_command")
        self.assertEqual(nav._resolve(data, "power_flow", None)["status"], "not_found")
        self.assertEqual(nav._resolve(data, "power_flow", {"label": "短路计算"})["status"],
                         "intent_mismatch")

    def test_explicit_complete_path_and_scope(self):
        self.desktop.return_value = snapshot("结果 / 本图存盘", "图表 / 本图存盘")
        for path, expected in (("本图存盘", False), ("结果 / 本图存盘", True)):
            result = nav.plan(dict(intent="export_diagram", selector=path), self.dest)
            self.assertEqual(result["executable"], expected)
        for bad in ({"intent": "unknown"}, {"intent": "opf", "selector": {"command": 9}},
                    {"intent": "opf", "selector": {"label": "", "path": "a"}},
                    {"intent": "opf", "application": "psse"}, {"intent": "opf", "hwnd": False}):
            with self.assertRaises(Problem):
                nav.plan(bad, self.dest)
        with self.assertRaises(Problem):
            nav._resolve(snapshot("OPF", source="EXTERNAL_WINDOW"), "opf", None)

    def test_confirmation_and_age(self):
        frozen = nav._resolve(snapshot("OPF"), "opf", None)["plan"]
        for bad in ({"plan": frozen, "confirm": 1}, {"plan": frozen},
                    {"plan": dict(frozen, command=100), "confirm": True}):
            with self.assertRaises(Problem):
                nav.invoke(bad, self.dest)
        with patch.dict(os.environ, {"PSASP_ALLOW_UI": "0"}), self.assertRaises(Problem):
            nav.invoke(dict(plan=frozen, confirm=True), self.dest)
        with patch.object(nav.time, "time", return_value=int(frozen["token"][:8], 16)+301):
            with self.assertRaisesRegex(Problem, "过期"):
                nav.invoke(dict(plan=frozen, confirm=True), self.dest)
        self.desktop.assert_not_called()

    def test_changed_state_cannot_be_submitted(self):
        frozen = nav._resolve(snapshot("OPF"), "opf", None)["plan"]
        for changed in (snapshot("Optimal Power Flow"), snapshot("OPF", active=False),
                        snapshot("OPF", pid=73), snapshot("OPF", enabled=False),
                        snapshot("OPF", "OPF"), snapshot("其他", "OPF")):
            self.desktop.reset_mock()
            self.desktop.return_value = changed
            with self.assertRaises(Problem):
                nav.invoke(dict(plan=frozen, confirm=True), self.dest)
            self.desktop.assert_called_once_with("controls", {"hwnd": 55}, self.dest)

    def test_original_token_propagates_and_queued_only(self):
        for data, action, target in ((snapshot("导出当前图"), "menu", {"command": 2}),
                                     (snapshot(buttons=["Export Diagram"]), "invoke", {"control": 11})):
            frozen = nav._resolve(data, "export_diagram", None)["plan"]
            self.desktop.side_effect = [dict(data, token="fresh"), {"status": "queued"}]
            result = nav.invoke(dict(plan=frozen, confirm=True), self.dest)
            self.desktop.assert_called_with(action, dict(hwnd=55, token=frozen["token"], confirm=True,
                                                        **target), self.dest)
            self.assertEqual(result["status"], "queued")
            self.assertFalse(result["verified_simulation"] or result["verified_export"])
            self.assertIn("另存为", result["next_steps"][0])


if __name__ == "__main__":
    unittest.main()
