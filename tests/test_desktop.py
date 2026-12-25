"""Offline Win32 boundary tests. No real user session is touched."""
from __future__ import annotations

import json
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
from pfkit.common import Problem


def state(**edit):
    result = dict(hwnd=7, pid=123, active=True, enabled=True, title="PSASP", token="t",
                  width=1200, height=800, window_rect=[60, 80, 1200, 800],
                  client_rect=[0, 0, 1200, 800], process_start_filetime="13", window_dpi=144,
                  file_version="unknown", foreign_children=False, menus=[dict(command=30, path="潮流 / 计算", enabled=True)],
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

    def test_exact_gui_names_and_pin(self):
        for app, (env, names) in ui.GUI_APPLICATIONS.items():
            gui = self.temp / names[-1]
            gui.touch()
            with patch.dict(ui.os.environ, {env: str(gui)}, clear=True):
                self.assertEqual(ui._target(app), gui.resolve())
                ui.os.environ[env.removesuffix("_EXE") + "_SHA256"] = "0" * 64
                with self.assertRaisesRegex(Problem, "摘要"):
                    ui._target(app)
        for name in ("PSASP6.exe", "psasp7.4.1.EXE", "PSASP-other.exe", "PowerFactory.exe"):
            gui = self.temp / name
            gui.touch()
            with patch.dict(ui.os.environ, {"PSASP_UI_EXE": str(gui)}, clear=True):
                if name in ("PSASP6.exe", "psasp7.4.1.EXE"):
                    self.assertEqual(ui._target(), gui.resolve())
                else:
                    with self.assertRaises(Problem):
                        ui._target()

    def test_external_readonly(self):
        with patch.object(sys, "platform", "win32"), patch.dict(
                ui.os.environ, {"PSASP_ALLOW_UI": "1"}), patch.object(ui, "_target") as target:
            for app in ("powerworld", "powerfactory", "psse", "opendss", "unknown", {}):
                for verb in ui.ACTIONS - ui.READ:
                    with self.assertRaises(Problem):
                        ui.desktop(verb, {"application": app, "confirm": True}, self.temp)
            target.assert_not_called()

    def test_wrong_process_image(self):
        self.win._pid = lambda h: 999
        self.win.path = self.temp / "PSASP.exe"
        self.win.OpenProcess = Mock(return_value=30)
        self.win.CloseHandle = Mock()
        def wrong_image(handle, flags, name, size):
            name.value = str(self.temp / "elsewhere" / "PSASP.exe")
            return True
        self.win.QueryFullProcessImageNameW = wrong_image
        self.assertIsNone(self.win._identity(7))
        self.win.CloseHandle.assert_called_once_with(30)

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

    def test_crop_exact_pixels_without_scaling(self):
        # A tiny byte ramp for testing pixel offsets and row stride, no application image.
        raw = bytes(range(80))
        crop = ui._crop(raw, 5, 4, [2, 1, 2, 2])
        self.assertEqual(crop, raw[28:36]+raw[48:56])
        self.assertIs(ui._crop(raw, 5, 4, [0, 0, 5, 4]), raw)
        for invalid in ([0, 0, 1, 1], [1, 1, 3, 4], [True, 1, 1, 1],
                        [1, 1, 0, 1], [1, 1, 1], [2., 1, 1, 1], None):
            with self.assertRaises(Problem):
                ui._region(invalid, [1, 1, 3, 2])
        with self.assertRaisesRegex(Problem, "全黑"):
            ui._png(bytes(39996) + bytes.fromhex("ffffff00"), 100, 100)

    def test_original_and_view_receipts(self):
        raw = bytes(range(80))
        rec = ui._save_capture(self.temp, {"window_rect": [0, 0, 5, 4]}, raw, [2, 1, 2, 2])
        self.assertEqual(rec["file"], "view.png")
        self.assertEqual(rec["screenshot"]["file"], "screenshot.png")
        self.assertEqual(rec["view"]["rect"], [2, 1, 2, 2])
        self.assertEqual((self.temp/"screenshot.png").read_bytes(), ui._png(raw, 5, 4))
        self.assertEqual((self.temp/"view.png").read_bytes(), ui._png(raw[28:36]+raw[48:56], 2, 2))
        self.assertEqual(json.loads((self.temp/"capture.json").read_text("utf-8")), rec)
        for item in ("screenshot", "view"):
            self.assertEqual(rec[item]["sha256"], ui.digest(self.temp / rec[item]["file"]))
        with self.assertRaises(FileExistsError):
            ui._save_capture(self.temp, {"window_rect": [0, 0, 5, 4]}, raw, None)

    def test_capture_fails_without_partial_files(self):
        raw = bytes(40) + bytes(range(40))
        with self.assertRaises(Problem):
            ui._save_capture(self.temp, {"window_rect": [0, 0, 5, 4]}, raw, [0, 0, 5, 2])
        self.assertEqual(list(self.temp.iterdir()), [])
        (self.temp / "view.png").write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            ui._save_capture(self.temp, {"window_rect": [0, 0, 5, 4]}, raw, [0, 2, 5, 2])
        self.assertFalse((self.temp/"screenshot.png").exists())
        self.assertEqual((self.temp/"view.png").read_bytes(), b"original")

    def test_region_control_and_occlusion(self):
        self.win.MonitorFromPoint = lambda pt, flags: 9
        self.win.GetWindow = lambda h, flags: None
        self.win.GetParent = lambda h: 7
        self.win._client = lambda h, origin: [4, 7, 30, 40]
        self.assertEqual(self.win.view_rect(state(), {}), state()["client_rect"])
        self.assertEqual(self.win.view_rect(state(), {"control": 11}), [4, 7, 30, 40])
        for opts in ({"control": 11, "region": [4, 7, 30, 40]}, {"control": 99},
                     {"control": True}, {"control": None}, {"region": [-1, 0, 1, 2]}):
            with self.assertRaises(Problem):
                self.win.view_rect(state(), opts)
        self.win._pid = lambda h: 567
        with self.assertRaises(Problem):
            self.win.view_rect(state(), {"control": 11})
        self.win.GetWindow = lambda h, flags: 44 if h == 7 else None
        self.win.IsIconic = self.win._cloaked = lambda h: False
        self.win._rect = lambda h: [60, 80, 100, 100]
        with self.assertRaisesRegex(Problem, "遮挡"):
            self.win.view_rect(state(), {})
        outside = [100, 100, 100, 100]
        self.assertEqual(self.win.view_rect(state(), {"region": outside}), outside)
        self.win.MonitorFromPoint = lambda pt, flags: None
        with self.assertRaisesRegex(Problem, "显示器"):
            self.win.view_rect(state(), {"region": outside})

    def test_capture_target_and_token_rejections(self):
        api = Mock()
        api.GetForegroundWindow.return_value = 7
        api.inspect.return_value = state()
        with patch.object(ui.time, "time", return_value=12345678):
            for bad in (None, "bad", ui._token(state(token="changed")), ui._token(state(), 12345000),
                        ui._token(state(), 12345679)):
                with self.assertRaisesRegex(Problem, "快照"):
                    ui._dispatch(api, "capture_view", {"token": bad}, self.temp)
            api.inspect.assert_called_with(7)
            api.inspect.return_value = state(active=False)
            with self.assertRaisesRegex(Problem, "前台"):
                ui._dispatch(api, "screenshot", {}, self.temp)
            api.capture.assert_not_called()
            api.inspect.return_value = state()
            with self.assertRaises(Problem):
                ui._dispatch(api, "screenshot", {"hwnd": 0}, self.temp)
            with self.assertRaises(Problem):
                ui._dispatch(api, "screenshot", {"region": [2, 2, 3, 4]}, self.temp)
            api.capture.assert_not_called()
            api.inspect.side_effect = [state(), state(token="changed")]
            api.capture.return_value = (b"", 2)
            with self.assertRaisesRegex(Problem, "发生变化"):
                ui._dispatch(api, "screenshot", {}, self.temp)
            self.assertEqual(list(self.temp.iterdir()), [])

    def test_full_window_capture_rejects_overlay_and_modal(self):
        api = Mock()
        api.GetForegroundWindow.return_value = 7
        api.inspect.return_value = state(enabled=False)
        for action in ("screenshot", "capture_view"):
            with self.assertRaisesRegex(Problem, "对话框"):
                ui._dispatch(api, action, {}, self.temp)
        api.inspect.return_value = state()
        api.view_rect.side_effect = Problem("视图区被遮挡")
        for action in ("screenshot", "capture_view"):
            with self.assertRaisesRegex(Problem, "遮挡"):
                ui._dispatch(api, action, {}, self.temp)
        api.capture.assert_not_called()
        self.assertEqual(list(self.temp.iterdir()), [])
        api.view_rect.side_effect = [state()["client_rect"], Problem("视图区被遮挡")]
        api.capture.return_value = (b"", 2)
        with self.assertRaisesRegex(Problem, "遮挡"):
            ui._dispatch(api, "screenshot", {}, self.temp)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_external_receipt_identity_and_dpi_restore(self):
        api = Mock()
        api.path = self.temp / "OpenDSS.exe"
        api.dpi.return_value = 45
        api.GetForegroundWindow.return_value = 7
        api.inspect.return_value = state(width=5, height=4, window_rect=[0, 0, 5, 4],
                                         client_rect=[0, 0, 5, 4])
        api.capture.return_value = (bytes(range(80)), 2)
        api.view_rect.return_value = [0, 0, 5, 4]
        with patch.object(sys, "platform", "win32"), patch.object(ui, "_target"), patch.object(
                ui, "_Win", return_value=api):
            result = ui.desktop("capture_view", {"application": "opendss"}, self.temp)
        self.assertEqual(result["source"], "EXTERNAL_WINDOW")
        self.assertEqual(result["application"], "opendss")
        self.assertFalse(result["verified_simulation"])
        api.dpi.assert_called_with(45)
        api.capture.assert_called_once()
        self.assertEqual(api.view_rect.call_count, 2)

    def test_black_client_under_colored_frame(self):
        raw = bytes(range(40)) + bytes(40)
        with self.assertRaisesRegex(Problem, "纯色"):
            ui._save_capture(self.temp, dict(window_rect=[50, 20, 5, 4], client_rect=[0, 2, 5, 2]),
                             raw, None)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_foreign_child_and_dpi_failure(self):
        self.win.GetWindowDC = Mock()
        with self.assertRaisesRegex(Problem, "外部"):
            self.win.capture(state(foreign_children=True))
        self.win.GetWindowDC.assert_not_called()
        api = Mock()
        api.dpi.return_value = None
        with patch.object(sys, "platform", "win32"), patch.object(ui, "_target"), patch.object(
                ui, "_Win", return_value=api), self.assertRaisesRegex(Problem, "DPI"):
            ui.desktop("screenshot", {}, self.temp)
        api.inspect.assert_not_called()

    def test_readback_and_token(self):
        fake = Mock()
        fake.inspect.return_value = state()
        with self.assertRaisesRegex(Problem, "快照"):
            ui._dispatch(fake, "invoke", {"hwnd": 7, "token": "y"}, self.temp)
        fake.apply.assert_not_called()
        fake.inspect.return_value = state(active=False)
        with self.assertRaisesRegex(Problem, "置前"):
            ui._dispatch(fake, "invoke", {"hwnd": 7, "token": ui._token(state())}, self.temp)
        fake.apply.assert_not_called()

    def test_filter_retains_unfiltered_token(self):
        fake = Mock()
        controls = [dict(control=i, label="潮流计算") for i in range(30)]
        fake.inspect.return_value = state(controls=controls)
        part = ui._dispatch(fake, "controls", {"hwnd": 7, "match": "潮流", "offset": 20},
                            self.temp)
        ui._verify_token(fake.inspect.return_value, part["token"])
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
        self.win._rect = lambda h: state()["window_rect"]
        self.win._cloaked = lambda h: False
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
            self.win.capture(state())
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


    def test_qt4_window_skips_msaa_to_prevent_crash(self):
        self.win.path = self.temp / "curve.exe"
        self.win.path.touch()
        self.win.version = "7.3.2.5380"
        self.win.GetMenu = lambda h: None
        self.win._enumerate = lambda h: []
        self.win._rect = lambda h: [0, 0, 800, 600]
        self.win._client = lambda h, origin: [0, 0, 800, 600]
        self.win._label = lambda h, cls=False: "QWidget" if cls else "Curve"
        self.win._identity = lambda h: (123, 13)
        self.win._msaa_menus = Mock(side_effect=AssertionError("Qt4 MSAA must not be invoked by default"))
        with patch.dict(ui.os.environ, {}, clear=False):
            ui.os.environ.pop("PSASP_ENABLE_QT_MSAA", None)
            info = self.win.inspect(7)
        self.win._msaa_menus.assert_not_called()
        self.assertEqual(info["backend"], "win32")
        self.assertEqual(info["menus"], [])
        self.assertIn("Qt 4.x", info["msaa_skipped_reason"])


if __name__ == "__main__":
    unittest.main()
