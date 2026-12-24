"""Exercise the 02-test entry point using only synthetic data and a stopped launch boundary."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import os
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
import windows_test
from pfkit import binding, consent, desktop, field, native
from pfkit.common import digest, save
from pfkit.service import Service
from test_native import _cards, _write


class LauncherGrant(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.service = Service(self.home / "work")
        self.job = self.service.root / "实例" / "Temp"
        self.job.mkdir(parents=True)
        for name, text in _cards().items():
            _write(self.job, name, text)
        self.snap = native.inspect_temp(self.job)["input_hash"]
        self.exe = self.home / "synthetic.fixture"
        self.exe.write_bytes(b"fixture")
        self.choice = dict(engine=str(self.exe), engine_version="7.4.1",
                           gui=None, gui_version="unknown")
        self.real_execute = field.execute
        self.output = StringIO()
        self.opened = Mock()
        self.remember = Mock()
        self.read = Mock(return_value="f30b56ae")
        self.sleep = Mock()
        env = dict(PSASP_LF_EXE=str(self.exe), PSASP_UI_EXE="", PSASP_NONINTERACTIVE="0")
        for mock in (
            patch.dict(os.environ, env),
            patch.object(Path, "home", return_value=self.home),
            patch.object(windows_test, "sys", SimpleNamespace(platform="win32")),
            patch.object(windows_test, "installation", return_value=self.choice),
            patch.object(binding, "encode", side_effect=self.identity),
            patch.object(binding, "remember", self.remember),
            patch.object(native, "_executable", return_value=self.exe),
            patch.object(desktop, "_target", return_value=self.exe),
            patch.object(field, "execute", side_effect=self.stop_at_boundary),
            patch.object(os, "startfile", create=True),
            patch.object(windows_test.time, "sleep", self.sleep),
            patch.object(consent, "_terminal", return_value=True),
            patch.object(consent, "_challenge", return_value="f30b56ae"),
            patch("builtins.input", self.read),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def identity(self, choice, work):
        return {kind: dict(path=choice[kind], sha256=digest(choice[kind]))
                for kind in ("engine", "gui") if choice.get(kind)}

    def stop_at_boundary(self, journal, src, *, before_execute=None, **params):
        cfg = None
        if params.get("profile"):
            from pfkit.common import load
            cfg = dict(load(params["profile"]), require_trace=True)
        if before_execute:
            before_execute(self.snap, cfg)
        self.opened(src, **params)

    def invoke(self, *args):
        argv = ["windows_test.py", "--root", str(self.service.root), str(self.job), *args]
        with patch.object(sys, "argv", argv), redirect_stdout(self.output):
            return windows_test.main()

    def grant(self):
        with redirect_stdout(self.output):
            consent.approve(self.service, "fieldtest", "实例/Temp", options={"capture": False})
        self.read.reset_mock()

    def test_confirm_never_authorizes_unattended_calculation(self):
        os.environ["PSASP_NONINTERACTIVE"] = "1"
        self.assertEqual(self.invoke("--confirm", "--no-capture"), 2)
        self.opened.assert_not_called()
        self.remember.assert_not_called()
        self.read.assert_not_called()

    def test_interactive_y_or_piped_text_never_grants(self):
        self.read.return_value = "yes"
        self.invoke("--no-capture")
        with patch.object(consent, "_terminal", return_value=False):
            self.invoke("--no-capture")
        self.opened.assert_not_called()
        self.remember.assert_not_called()
        self.read.assert_called_once()

    def test_external_drag_and_drop_reviews_once_then_consumes(self):
        old_job = self.job
        self.job = self.home / "外部作业"
        old_job.rename(self.job)
        profile = self.home / "单位设置.json"
        save(profile, dict(voltage="pu", angle="deg", power="pu", j_end="injection",
                           base_mva=100, expected_input_hash=self.snap))
        self.invoke("--no-capture", "--profile", str(profile))
        self.assertIn(self.snap, self.output.getvalue())
        self.opened.assert_called_once()
        self.read.assert_called_once()
        self.remember.assert_called_once()
        self.assertFalse(list((self.home / ".psasp-powerflow-consent").glob("*.json")))

    def test_existing_exact_approval_no_second_prompt_or_replay(self):
        self.grant()
        os.environ["PSASP_NONINTERACTIVE"] = "1"
        self.invoke("--confirm", "--no-capture", "--timeout", "90")
        self.opened.assert_not_called()
        self.invoke("--confirm", "--no-capture")
        self.opened.assert_called_once()
        self.invoke("--confirm", "--no-capture")
        self.opened.assert_called_once()
        self.read.assert_not_called()
        self.remember.assert_not_called()

    def test_change_during_screenshot_countdown_rejected(self):
        self.choice["gui"] = str(self.exe)
        self.sleep.side_effect = lambda seconds: _write(self.job, "LF.L1", _cards()["LF.L1"] + "\n")
        self.invoke()
        self.sleep.assert_called_once()
        self.opened.assert_not_called()
        self.remember.assert_not_called()

    def test_snapshot_must_equal_reviewed_input(self):
        self.grant()
        self.snap = "f" * 64
        self.invoke("--confirm", "--no-capture")
        self.opened.assert_not_called()
        self.remember.assert_not_called()

    def test_real_snapshot_and_callback_stop_before_any_vendor_code(self):
        with patch.object(field, "execute", self.real_execute), \
                patch.object(native, "run_unscaled", side_effect=RuntimeError("stop")) as boundary:
            self.invoke("--confirm", "--no-capture")
            boundary.assert_not_called()
            self.grant()
            self.invoke("--confirm", "--no-capture")
            boundary.assert_called_once()
            self.invoke("--confirm", "--no-capture")
            boundary.assert_called_once()

    def test_read_only_check_never_requests_authorization(self):
        os.environ["PSASP_NONINTERACTIVE"] = "1"
        self.assertEqual(self.invoke("--check-only"), 0)
        self.opened.assert_not_called()
        self.remember.assert_not_called()
        self.read.assert_not_called()

    def test_relative_approval_and_launch_resolve_from_the_same_workspace(self):
        profile = self.service.root / "单位设置.json"
        save(profile, dict(voltage="pu", angle="deg", power="pu", j_end="injection",
                           base_mva=100, expected_input_hash=self.snap))
        with redirect_stdout(self.output):
            consent.approve(self.service, "fieldtest", "实例/Temp", profile=profile.name,
                            options={"capture": False})
        self.read.reset_mock()
        self.job = Path("实例/Temp")
        self.invoke("--confirm", "--no-capture", "--profile", profile.name)
        self.opened.assert_called_once()
        self.assertEqual(self.opened.call_args.args[0], self.service.root / self.job)
        self.assertEqual(self.opened.call_args.kwargs["profile"], profile)
        self.read.assert_not_called()

    def test_preapproved_path_cannot_escape_or_silently_switch_jobs(self):
        self.grant()
        self.job = Path("实例/../实例/Temp")
        self.invoke("--confirm", "--no-capture")
        self.opened.assert_not_called()
        self.job = self.home / "其他"
        self.invoke("--confirm", "--no-capture")
        self.opened.assert_not_called()
        self.job = self.service.root / "实例/Temp"
        self.invoke("--confirm", "--no-capture")
        self.opened.assert_called_once()

    def test_no_direct_field_launch_without_verified_request(self):
        from pfkit.common import Problem
        from pfkit.fieldlog import Journal
        journal = Journal(self.service.root)
        with patch.object(native, "run_unscaled", side_effect=RuntimeError("stop")) as boundary, \
                self.assertRaises(Problem):
            self.real_execute(journal, self.job, capture_window=False)
        boundary.assert_not_called()

    def test_engine_change_during_capture_blocks_launch_after_consuming_once(self):
        def change_engine(journal, label, *args):
            if label == "before":
                self.exe.write_bytes(b"replaced after local review")
            return None

        self.choice["gui"] = str(self.exe)
        with patch.object(field, "execute", self.real_execute), \
                patch.object(field, "capture", side_effect=change_engine) as images, \
                patch.object(native, "run_unscaled", side_effect=RuntimeError("stop")) as boundary:
            self.invoke()
            self.read.assert_called_once()
            self.assertTrue(images.called)
            boundary.assert_not_called()
            self.assertFalse(list((self.home / ".psasp-powerflow-consent").glob("*.json")))
