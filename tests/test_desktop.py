"""Offline Win32 boundary tests. No real user session is touched."""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import desktop as ui
from pfkit import probe
from pfkit.common import Problem


def state(**edit):
    result = dict(hwnd=7, pid=123, active=True, enabled=True, title="PSASP", token="t",
                  width=1200, height=800, menus=[dict(command=30, path="潮流 / 计算", enabled=True)],
                  controls=[dict(control=11, role="button", enabled=True, label="计算")])
    result.update(edit)
    return result


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.win = ui._Win.__new__(ui._Win)
        self.win.GetForegroundWindow = lambda: 7
        self.win.IsWindowEnabled = self.win.IsWindowVisible = lambda h: 1
        self.win._assert_window = lambda h: (123, 13)
        self.win._pid = lambda h: 123
        self.win.GetAncestor = lambda h, root: 7
        self.win.GetWindowLongW = lambda h, n: 0
        self.win._label = lambda h, cls: "Button"
        self.win._post = Mock()

    def test_probe_platform_and_resource_version(self):
        with patch.object(sys, "platform", "darwin"):
            self.assertEqual(probe.probe()["engine"]["status"], "windows-only")
        for v in ("7.4.1", "7.4.1.31"):
            self.assertEqual(probe._family(v), "target-file-version")
        self.assertEqual(probe._family("7.41.0.0"), "7.41-hint-only")
        self.assertEqual(probe._family("7.4.11"), "different-file-version")

    def test_probe_restricted_local_paths(self):
        gui = self.temp / "PSASP.exe"
        lf = self.temp / "WMLFRTMsg.exe"
        gui.touch()
        lf.touch()
        extraneous = self.temp / "other"
        extraneous.mkdir()
        (extraneous / "WMLFRTMsg.exe").touch()
        env = {"PSASP_UI_EXE": str(gui), "PSASP_LF_EXE": str(lf),
               "PSASP_INSTALL_DIR": str(self.temp), "PSASP_ALLOW_UI": "1"}
        with patch.object(sys, "platform", "win32"), patch.dict(
                ui.os.environ, env, clear=True), patch.object(
                    probe, "_version", return_value="7.4.1.27"):
            result = probe.probe()
            self.assertEqual(len(result["hints"]), 2)
            self.assertEqual(result["engine"]["status"], "found")
            self.assertEqual(result["gui"]["match"], "target-file-version")
            self.assertNotIn(str(self.temp), str(result))
            self.assertTrue(result["mutations_enabled"])
            self.assertFalse(result["runtime_verified"])
            ui.os.environ["PSASP_UI_SHA256"] = "0" * 64
            ui.os.environ["PSASP_LF_EXE"] = "//host/private"
            result = probe.probe()
            self.assertFalse(result["mutations_enabled"])
            self.assertEqual(result["engine"]["status"], "inaccessible-or-invalid")

    def test_non_windows_rejected(self):
        with patch.object(sys, "platform", "linux"):
            with self.assertRaisesRegex(Problem, "Windows"):
                ui.desktop("list_windows", {}, self.temp)

    def test_consent_and_launch(self):
        with patch.object(sys, "platform", "win32"), patch.dict(
                ui.os.environ, {"PSASP_ALLOW_UI": "0"}), patch.object(ui, "_target") as target:
            with self.assertRaises(Problem):
                ui.desktop("launch", {"confirm": True}, self.temp)
            ui.os.environ["PSASP_ALLOW_UI"] = "1"
            with self.assertRaises(Problem):
                ui.desktop("launch", {"confirm": 1}, self.temp)
            target.assert_not_called()
            target.return_value = self.temp / "PSASP.exe"
            with patch.object(ui.subprocess, "Popen") as spawn, patch.object(ui, "_version"):
                with self.assertRaises(Problem):
                    ui.desktop("launch", {"confirm": True, "args": ["foo"]}, self.temp)
                spawn.assert_not_called()
                ui.desktop("launch", {"confirm": True}, self.temp)
                self.assertEqual(spawn.call_args.args[0], [str(target.return_value)])
                self.assertFalse(spawn.call_args.kwargs["shell"])

    def test_screenshot_rgb_and_empty(self):
        # BGRX surface with red and turquoise pixels, top row first.
        png = ui._png(bytes.fromhex("00 00 ff 00 aa bb 00 00"), 2, 1)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", png[16:24]), (2, 1))
        i = png.index(b"IDAT")
        n = struct.unpack(">I", png[i - 4:i])[0]
        pixels = zlib.decompress(png[i + 4:i + 4 + n])
        self.assertEqual(pixels, bytes.fromhex("00 ff 00 00 00 bb aa"))
        with self.assertRaisesRegex(Problem, "纯色"):
            ui._png(bytes(16), 2, 2)
        with self.assertRaises(Problem):
            ui._png(bytes(4), 2, 2)

    def test_never_overwrite_capture(self):
        fake = Mock()
        fake.capture.return_value = (b"raster", (720, 480))
        receipt = ui._dispatch(fake, "screenshot", {"hwnd": 7}, self.temp)
        self.assertEqual(receipt["width"], 720)
        self.assertFalse(receipt["verified_simulation"])
        self.assertEqual((self.temp / receipt["file"]).read_bytes(), b"raster")
        with self.assertRaises(FileExistsError):
            ui._dispatch(fake, "screenshot", {"hwnd": 7}, self.temp)

    def test_readback_and_token(self):
        fake = Mock()
        fake.inspect.return_value = state()
        with self.assertRaisesRegex(Problem, "快照"):
            ui._dispatch(fake, "invoke", {"hwnd": 7, "token": "y"}, self.temp)
        fake.apply.assert_not_called()
        fake.inspect.return_value = state(active=False)
        with self.assertRaisesRegex(Problem, "置前"):
            ui._dispatch(fake, "invoke", {"hwnd": 7, "token": "t"}, self.temp)
        fake.apply.assert_not_called()

    def test_filter_retains_unfiltered_token(self):
        fake = Mock()
        controls = [dict(control=i, label="潮流计算") for i in range(30)]
        fake.inspect.return_value = state(controls=controls)
        part = ui._dispatch(fake, "controls", {"hwnd": 7, "match": "潮流", "offset": 20},
                            self.temp)
        self.assertEqual(part["token"], "t")
        self.assertEqual(part["controls_matched"], 30)
        self.assertEqual(len(part["controls"]), 10)
        self.assertEqual(len(fake.inspect.return_value["controls"]), 30)

    def test_unknown_button_and_process_changed(self):
        self.win.apply(state(), "invoke", {"control": 11})
        self.win._post.assert_called_once_with(11, ui.BM_CLICK, 0, 0)
        self.win._post.reset_mock()
        with self.assertRaises(Problem):
            self.win.apply(state(), "click", {"control": 22})
        self.win._pid = lambda h: 124
        with self.assertRaises(Problem):
            self.win.apply(state(), "click", {"control": 11})
        self.win._post.assert_not_called()

    def test_edit_protection_and_text_readback(self):
        self.assertEqual(ui._role("Edit", 0x20), "protected")
        self.assertEqual(ui._role("WindowsForms10.EDIT.app.x", 0x800), "protected")
        self.win._label = lambda h, cls: "Edit"
        snap = state(controls=[dict(control=9, role="edit", enabled=True)])
        self.win._send = Mock(return_value=1)
        self.win._text = lambda h: "0.4"
        for value in ("0.5", "0.4\n"):
            with self.assertRaises(Problem):
                self.win.apply(snap, "set_text", {"control": 9, "value": value})
        receipt = self.win.apply(snap, "set_text", {"control": 9, "value": "0.4"})
        self.assertEqual(receipt["status"], "read_back")

    def test_obscured_click(self):
        self.win._rect = lambda h: [60, 80, 1200, 800]
        self.win.WindowFromPoint = lambda point: 13
        self.win.GetAncestor = lambda h, flag: 998
        with self.assertRaisesRegex(Problem, "遮挡"):
            self.win.apply(state(), "click_at", {"x": 1, "y": 3})
        self.win._post.assert_not_called()

    def test_controlled_combo(self):
        self.win._label = lambda h, cls: "ComboBox"
        self.win._send = Mock(side_effect=[2, 2, 2])
        self.win._text = lambda h: "作业_1"
        self.win.GetParent = lambda h: 7
        self.win.GetDlgCtrlID = lambda h: 99
        snap = state(controls=[dict(control=12, role="combo", enabled=True)])
        self.win.apply(snap, "select", {"control": 12, "value": "作业_1"})
        self.win._post.assert_called_once_with(7, ui.WM_COMMAND, 0x10000 | 99, 12)
        self.win._post.reset_mock()
        self.win._send = Mock(side_effect=[2, 5])
        with self.assertRaisesRegex(Problem, "同名"):
            self.win.apply(snap, "select", {"control": 12, "value": "作业_1"})
        self.win._post.assert_not_called()

    def test_menu_whitelist(self):
        for invalid in (0, 31, 0xF000, True, "30"):
            with self.assertRaises(Problem):
                self.win.apply(state(), "menu", {"command": invalid})
        self.win._post.assert_not_called()
        self.win.apply(state(), "menu", {"command": 30})
        self.win._post.assert_called_once_with(7, ui.WM_COMMAND, 30, 0)

    def test_release_dib_on_failure(self):
        self.win._rect = lambda h: (0, 0, 160, 90)
        self.win.GetWindowDC = lambda h: 237
        self.win.CreateCompatibleDC = lambda dc: 238
        self.win.CreateCompatibleBitmap = lambda *args: 239
        self.win.SelectObject = Mock(return_value=240)
        self.win.PrintWindow = lambda *args: 0
        self.win._send = Mock()
        self.win.DeleteObject = Mock()
        self.win.DeleteDC = Mock()
        self.win.ReleaseDC = Mock()
        with self.assertRaises(Problem):
            self.win.capture(7)
        self.win.SelectObject.assert_called_with(238, 240)
        self.win.DeleteObject.assert_called_once_with(239)
        self.win.DeleteDC.assert_called_once_with(238)
        self.win.ReleaseDC.assert_called_once_with(7, 237)

    def test_macro_requires_transition(self):
        fake = Mock()
        fake.inspect.return_value = state(title="运行中")
        fake.apply.side_effect = [{"status": "queued"}, {"status": "queued"}]
        with self.assertRaises(Problem):
            ui._macro(fake, state(), [{"action": "invoke"}, {"action": "menu"}])
        with self.assertRaisesRegex(Problem, "已经可见"):
            ui._macro(fake, state(), [{"action": "menu", "await_text": "PSASP"}])
        fake.apply.assert_not_called()
        with patch.object(ui.time, "sleep"):
            result = ui._macro(fake, state(), [{"action": "invoke", "await_text": "运行中"},
                                               {"action": "menu"}])
        self.assertEqual(result["steps"][0]["observed"], "运行中")
        self.assertFalse(result["verified_simulation"])


if __name__ == "__main__":
    unittest.main()
