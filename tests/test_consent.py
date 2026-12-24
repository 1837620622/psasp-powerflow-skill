"""One-use local approvals. All cards and binary identities are synthetic."""
from contextlib import redirect_stdout
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from pathlib import Path
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
import approve
from pfkit import consent, native
from pfkit.common import Problem, load, save, seal
from pfkit.service import Service
from test_native import _cards, _write


class LocalApproval(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.store = self.home / ".psasp-powerflow-consent"
        self.svc = Service(self.home / "workspace")
        self.job = self.svc.root / "工程" / "Temp"
        self.job.mkdir(parents=True)
        for name, text in _cards().items():
            _write(self.job, name, text)
        self.profile = self.svc.root / "profile.json"
        self.cfg = dict(voltage="pu", angle="deg", power="pu", j_end="injection",
                        base_mva=100, expected_case="冬季,方式", require_trace=True,
                        expected_input_hash=native.inspect_temp(self.job)["input_hash"])
        save(self.profile, self.cfg)
        self.binary = self.home / "synthetic.fixture"
        self.binary.write_bytes(b"synthetic identity only")
        self.output = StringIO()
        self.request = dict(command="native", path="工程/Temp", profile="profile.json")
        self.clock = 1770000000
        for mock in (patch.object(Path, "home", return_value=self.home),
                     patch.object(native, "_executable", return_value=self.binary),
                     patch.object(consent.time, "time", side_effect=lambda: self.clock),
                     patch.object(consent, "_terminal", return_value=True),
                     patch.object(consent, "_challenge", return_value="a223f598"),
                     patch("builtins.input", return_value="a223f598")):
            mock.start()
            self.addCleanup(mock.stop)

    def grant(self, **changes):
        with redirect_stdout(self.output):
            consent.approve(self.svc, **{**self.request, **changes})

    def deny(self, **changes):
        with self.assertRaises(Problem):
            consent.consume(self.svc, **{**self.request, **changes})

    def test_confirmation_alone_cannot_grant_or_replay(self):
        self.deny()
        self.grant()
        self.assertIn(self.cfg["expected_input_hash"], self.output.getvalue())
        self.assertFalse((self.svc.root / "runs").exists())
        self.assertTrue(self.store.is_dir())
        if os.name != "nt":
            self.assertEqual(self.store.stat().st_mode & 0o077, 0)
        pending, = self.store.glob("*.json")
        saved = pending.read_bytes()
        consent.consume(self.svc, **self.request, options={"timeout": 120})
        self.deny()
        pending.write_bytes(saved)
        pending.chmod(0o600)
        self.deny()
        self.grant()
        consent.consume(self.svc, **self.request)

    def test_expiry_clock_rollback_and_changed_receipt(self):
        self.grant()
        self.clock += consent.TTL
        self.deny()
        self.grant()
        self.clock -= 1
        self.deny()
        self.grant()
        grant, = self.store.glob("*.json")
        save(grant, dict(load(grant), digest="0" * 64))
        self.deny()

    def test_terminal_required_and_cancelled(self):
        with patch.object(consent, "_terminal", return_value=False), \
                patch("builtins.input") as read, self.assertRaises(Problem):
            self.grant()
        read.assert_not_called()
        with patch("builtins.input", return_value="yes"), self.assertRaises(Problem):
            self.grant()
        self.deny()

    def test_cancelled_repeat_review_disarms_only_the_matching_grant(self):
        self.grant()
        pending, = self.store.glob("*.json")
        old = pending.read_bytes()
        self.grant(options={"timeout": 90})
        with patch("builtins.input", return_value=""), self.assertRaises(Problem):
            self.grant()
        self.deny()
        # Restoring only the old receipt must not bring the cancelled grant back.
        pending.write_bytes(old)
        pending.chmod(0o600)
        self.deny()
        consent.consume(self.svc, **self.request, options={"timeout": 90})
        self.assertFalse(list(self.store.glob("*.armed")))

    def test_fresh_review_retires_old_receipt_before_prompt(self):
        self.grant()
        def review(_):
            self.deny()
            return "a223f598"
        with patch("builtins.input", side_effect=review):
            self.grant()
        consent.consume(self.svc, **self.request)
        self.assertFalse(list(self.store.glob("*.armed")))

    def test_cli_approval_uses_matching_defaults(self):
        with redirect_stdout(self.output):
            result = approve.main(["native", "工程/Temp", "--root", str(self.svc.root),
                                   "--profile", "profile.json"])
        self.assertEqual(result, 0)
        consent.consume(self.svc, **self.request, options={"timeout": 120})

    def test_path_workspace_profile_and_options_bound(self):
        self.grant()
        shutil.copytree(self.job, self.svc.root / "other")
        self.deny(path="other")
        self.deny(options={"timeout": 30})
        shutil.copyfile(self.profile, self.svc.root / "other.json")
        self.deny(profile="other.json")
        second = self.home / "another"
        shutil.copytree(self.svc.root, second)
        with self.assertRaises(Problem):
            consent.consume(Service(second), **self.request)
        save(self.profile, dict(self.cfg, angle="rad"))
        self.deny()
        save(self.profile, self.cfg)
        _write(self.job, "LF.L1", _cards()["LF.L1"] + "\n")
        self.deny()

    def test_loaded_calibration_must_match_reviewed_file(self):
        supplied = dict(self.cfg)
        del supplied["require_trace"]
        save(self.profile, supplied)
        self.grant()
        self.deny(calibration=dict(self.cfg, voltage="kV"))
        consent.consume(self.svc, **self.request, calibration=self.cfg)

    def test_engine_file_path_version_and_bytes_bound(self):
        self.grant()
        second = self.home / "other.fixture"
        shutil.copyfile(self.binary, second)
        with patch.object(native, "_executable", return_value=second):
            self.deny()
        with patch.object(consent, "VERSION", "0.0.0"):
            self.deny()
        self.binary.write_bytes(b"changed")
        self.deny()

    def test_change_during_interactive_review(self):
        def edit(*args):
            self.binary.write_bytes(b"changed")
            return "a223f598"
        with patch("builtins.input", side_effect=edit), self.assertRaises(Problem):
            self.grant()
        self.deny()

    def test_batch_plan_and_command_bound(self):
        plan = self.svc.call("prepare", "工程/Temp", options={"load_factors": [0.9, 1.1]})
        args = dict(command="batch", other=plan["run"], options={"plan_hash": plan["plan_hash"]})
        self.grant(**args)
        self.assertIn("load-0.9", self.output.getvalue())
        self.assertIn("load-1.1", self.output.getvalue())
        self.deny()
        self.deny(**dict(args, options={"plan_hash": "x"}))
        target = self.svc.resolve(plan["run"])
        path = target / "plan.json"
        data = load(path)
        data["cases"].reverse()
        save(path, data)
        self.deny(**args)
        seal(target, "prepare", "psasp-plan")
        self.deny(**args)

    def test_fieldtest_capture_bound(self):
        self.request = dict(command="fieldtest", path="工程", options={"capture": False})
        self.grant()
        self.deny(options={"capture": True})
        self.deny(options={"capture": False, "hwnd": 2})
        consent.consume(self.svc, **self.request)

    def test_bridge_input_and_mode_bound(self):
        src = self.svc.root / "demo.xiidm"
        src.write_bytes(b"<network/>")
        self.request = dict(command="bridge", path="demo.xiidm", engine="powsybl",
                            options={"method": "ac"})
        with patch.object(consent, "_bridge", return_value={"version": "fixture"}):
            self.grant()
            self.deny(options={"method": "dc"})
            self.deny(engine="matpower")
            self.deny(path=None)
            src.write_bytes(b"<network />")
            self.deny()
            self.grant(path=None)
            consent.consume(self.svc, **dict(self.request, path=None))

    def test_overlap_rejected(self):
        with patch.object(Path, "home", return_value=self.svc.root), self.assertRaises(Problem):
            self.grant()
        self.assertFalse((self.svc.root / self.store.name).exists())

    def test_concurrent_consumption_has_one_winner(self):
        self.grant()

        def attempt(_):
            try:
                consent.consume(self.svc, **self.request)
            except Problem:
                return False
            return True

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(attempt, range(8))), 1)



    def test_all_service_launches_require_independent_approval(self):
        prepared = self.svc.call("prepare", self.request["path"], options={"load_factors": [.9]})
        requests = [self.request,
                    dict(self.request, command="batch", other=prepared["run"],
                         options={"plan_hash": prepared["plan_hash"]}),
                    dict(command="bridge", engine="powsybl")]
        with patch.object(native, "run_native") as lf, patch("pfkit.powsybl._launch") as external, \
                patch.object(consent, "_bridge", return_value={"synthetic": True}):
            for request in requests:
                with self.subTest(cmd=request["command"]), self.assertRaisesRegex(Problem, "单次授权"):
                    self.svc.call(**request, confirm=True)
            lf.assert_not_called()
            external.assert_not_called()

    def test_field_authorization_cannot_be_skipped(self):
        info = {"gui": {}, "engine": {"status": "found"}}
        with patch("pfkit.field.probe", return_value=info), patch("pfkit.field._legacy_path", return_value={}), \
                patch.object(native, "run_unscaled") as lf:
            receipt = self.svc.call("fieldtest", self.request["path"], confirm=True, options={"capture": False})
            lf.assert_not_called()
            self.assertFalse(receipt["ok"])
            self.assertIn("单次授权", (self.svc.resolve(receipt["run"]) / "检查结果.txt").read_text("utf-8"))

    def test_service_fieldtest_uses_one_review_across_both_engine_checks(self):
        info = {"gui": {}, "engine": {"status": "found"}}
        job = "工程/Temp"
        options = {"capture": False}
        self.grant(command="fieldtest", path=job, options=options, profile=None)
        with patch("pfkit.field.probe", return_value=info), \
                patch.object(native, "run_unscaled", side_effect=Problem("stop")) as launch:
            for _ in range(2):
                result = self.svc.call("fieldtest", job, options=options, confirm=True)
                self.assertFalse(result["ok"])
            launch.assert_called_once()

    def test_process_failure_spends_the_only_grant(self):
        self.grant()
        with patch.object(native, "run_native", side_effect=Problem("synthetic failure")) as launch:
            with self.assertRaisesRegex(Problem, "synthetic failure"):
                self.svc.call(**self.request, confirm=True)
            with self.assertRaisesRegex(Problem, "单次授权"):
                self.svc.call(**self.request, confirm=True)
            self.assertEqual(launch.call_count, 1)


class PlainTerminal(unittest.TestCase):
    def test_redirected_input_is_not_a_human_confirmation(self):
        with patch.object(sys, "stdin", StringIO("yes\n")):
            self.assertFalse(consent._terminal())
