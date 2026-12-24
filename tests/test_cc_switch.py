"""Offline installation checks. No application or real URL handler is started."""
import contextlib
import io
import json
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow"
SCRIPT = SKILL / "scripts/cc_switch.py"
URL = "ccswitch://v1/import?resource=skill&repo=1837620622/psasp-powerflow-skill&branch=main"


class Check(unittest.TestCase):
    def setUp(self):
        import runpy
        self.cc = runpy.run_path(str(SCRIPT))["main"]
        self.module = self.cc.__globals__
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        env = patch.dict(os.environ, LOCALAPPDATA=str(self.base), XDG_DATA_HOME=str(self.base))
        env.start()
        self.addCleanup(env.stop)
        runtime = self.base / ("PSASP-Powerflow" if os.name == "nt" else "psasp-powerflow")
        self.exe = runtime / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()
        (runtime / "venv/pyvenv.cfg").touch()
        self.receipt = runtime / "install-check.json"
        self.version = self.module["skill_version"](SKILL)
        self.stamp = {"version": self.version, "ok": True, "native_tested": False,
                      "python": str(self.exe), "mode": "runtime-only", "clients": []}
        self.write()

    def write(self, **kwargs):
        self.receipt.write_text(json.dumps({**self.stamp, **kwargs}), encoding="utf-8-sig")

    def invoke(self, *args):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            status = self.cc(list(args))
        return status, stream.getvalue().strip()

    def test_open_requires_explicit_full_flag(self):
        with patch.dict(self.module, open_link=lambda: self.fail("unexpected opener")):
            self.assertEqual(self.invoke("--link"), (0, URL))
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.invoke("--o")
        with patch.object(os, "startfile", create=True) as win, patch.object(subprocess, "run") as posix:
            self.assertEqual(self.invoke("--open")[0], 0)
            if os.name == "nt":
                win.assert_called_once_with(URL)
            else:
                self.assertEqual(posix.call_args.args[0][1:], [URL])

    def test_missing_or_untrusted_receipt_cannot_select_a_program(self):
        self.receipt.unlink()
        with patch.object(subprocess, "run") as launch:
            for override in (None, {"ok": False}, {"python": str(self.base / "bad.exe")},
                             {"python": "python"}, {"python": str(self.exe.parent / "../bin/other")}):
                if override is not None:
                    self.write(**override)
                rc, payload = self.invoke()
                self.assertNotEqual(rc, 0)
                self.assertTrue(json.loads(payload)["needs_update"])
            launch.assert_not_called()

    def test_probe_is_one_shot_and_isolated_from_the_installed_skill(self):
        self.assertNotEqual(self.version, "")
        def probe(args, **kwargs):
            self.assertEqual(args[0], str(self.exe))
            self.assertIn("-B", args)
            self.assertGreater(kwargs["timeout"], 0)
            folder = Path(args[args.index("--root") + 1])
            self.assertTrue(folder.is_dir())
            self.assertFalse(folder.is_relative_to(SKILL))
            self.assertEqual(Path(kwargs["cwd"]), folder)
            self.assertTrue(Path(args[args.index("--root") - 2]).parent.samefile(SKILL / "scripts"))
            body = {"version": self.version, "native_tested": False, "python": "3.12.1",
                    "packages": {"mcp": "1.30.0"}}
            return subprocess.CompletedProcess(args, 0, json.dumps(body), "")
        with patch.object(subprocess, "run", side_effect=probe) as launched:
            rc, raw = self.invoke()
            self.assertEqual(rc, 0, raw)
            report = json.loads(raw)
            self.assertEqual(report["skill_version"], self.version)
            self.assertEqual(report["runtime_version"], self.version)
            self.assertFalse(report["needs_update"])
            self.assertEqual(launched.call_count, 2)
            self.assertEqual([c.args[0][-3] for c in launched.call_args_list],
                             ["doctor", "psasp_doctor"])
            self.assertFalse(Path(launched.call_args.args[0][-1]).exists())
            self.write(version="0.0.1", mode="installed")
            rc, raw = self.invoke()
            self.assertNotEqual(rc, 0)
            self.assertTrue(json.loads(raw)["needs_update"])

    def test_probe_timeout_fails_closed(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("doctor", 1)):
            rc, raw = self.invoke()
            self.assertNotEqual(rc, 0)
            self.assertFalse(json.loads(raw)["ok"])

    def test_symlinked_installed_directory(self):
        alias = self.base / "中文 單次调用"
        try:
            alias.symlink_to(SKILL, target_is_directory=True)
        except OSError:
            self.skipTest("No symlink privilege")
        self.assertEqual(self.module["skill_version"](alias), self.version)

    def test_doctor_version_must_match_script_package(self):
        reply = {"version": "0.0.0", "native_tested": False}
        done = subprocess.CompletedProcess([], 0, json.dumps(reply), "")
        with patch.object(subprocess, "run", return_value=done) as launch:
            rc, body = self.invoke()
            self.assertNotEqual(rc, 0)
            self.assertFalse(json.loads(body)["ok"])
            self.assertEqual(launch.call_count, 1)

    def test_alias_for_same_venv_parent_keeps_standard_launcher(self):
        alias = self.base / "别名"
        try:
            alias.symlink_to(self.exe.parent, target_is_directory=True)
        except OSError:
            self.skipTest("No symlink privilege")
        self.write(python=str(alias / self.exe.name))
        self.assertEqual(self.module["runtime"](), (self.exe, self.version))
        self.write(python=str(self.exe.parent / ".." / self.exe.parent.name / self.exe.name))
        with self.assertRaises(ValueError):
            self.module["runtime"]()
