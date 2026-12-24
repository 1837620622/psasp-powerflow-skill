"""Exercise only isolated deployment directories and local doctor calls."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install


class DeploymentChecks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve() / "家庭 O'Brien !& 工作"
        self.home.mkdir()
        self.work = self.home / "工程"
        self.work.mkdir()
        (self.work / "原文件.txt").write_bytes(b"untouched")
        data = self.home / "用户 数据"
        self.report = data / ("PSASP-Powerflow" if os.name == "nt" else "psasp-powerflow") / "install-check.json"
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        LOCALAPPDATA=str(data), XDG_DATA_HOME=str(data), PSASP_ALLOW_UI="1",
                        PSASP_MCP_PROFILE="draw", PSASP_NONINTERACTIVE="1", PYTHONIOENCODING="ascii")
        self.arguments = [str(ROOT / "install.py"), "--client", "both", "--upgrade",
                          "--workspace", str(self.work), "--verify-installed"]

    def test_installers_request_deployed_verification(self):
        for name in ("01-install.sh", "tools/bootstrap.ps1"):
            with self.subTest(name=name):
                body = (ROOT / name).read_text("utf-8-sig")
                self.assertIn("--verify-installed", body)
                self.assertIn("install-check.json", body)
                self.assertIn("PSASP_REGISTER_MCP", body)

    def test_real_deployment_checked_in_own_directories_without_ui_or_vendor(self):
        result = subprocess.run([sys.executable, *self.arguments], stdin=subprocess.DEVNULL,
                                cwd=self.home, env=self.env, capture_output=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stderr.decode("ascii", "replace"))
        report = json.loads(self.report.read_bytes())
        self.assertTrue(report["ok"])
        self.assertFalse(report["native_tested"])
        self.assertEqual(report["python"], os.path.abspath(sys.executable))
        self.assertEqual({row["client"] for row in report["clients"]}, {"codex", "claude"})
        for row in report["clients"]:
            self.assertTrue(all(row[key] for key in ("files", "cli", "mcp")))
            self.assertEqual(row["registration"], "manual")
            self.assertIn('VERSION = "' + report["version"] + '"',
                          (Path(row["skill"]) / "scripts/pfkit/__init__.py").read_text("utf-8"))
        self.assertEqual((self.work / "原文件.txt").read_bytes(), b"untouched")
        self.assertEqual({path.name for path in self.work.iterdir()}, {"原文件.txt", "client-configs"})
        self.assertEqual(list(self.report.parent.iterdir()), [self.report])

    def run_broken(self, hook, launch):
        self.report.parent.mkdir(parents=True)
        self.report.write_text('{"ok": true}', encoding="utf-8")
        with patch.dict(os.environ, self.env), patch.object(sys, "argv", self.arguments), \
                patch.object(install, "install", side_effect=hook), \
                patch.object(subprocess, "run", side_effect=launch) as invoked, \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exit_code:
            install.main()
        self.assertEqual(exit_code.exception.code, 1)
        report = json.loads(self.report.read_bytes())
        self.assertFalse(report["ok"])
        self.assertTrue(report["error"])
        self.assertNotIn("confidential-test-payload", self.report.read_text("utf-8"))
        return report, invoked

    def test_corrupt_deployed_copy_never_executes(self):
        original = install.install

        def corrupt(args):
            records = original(args)
            (Path(records[-1]["skill"]) / "scripts/pf.py").write_text("broken", encoding="utf-8")
            return records

        report, invoked = self.run_broken(corrupt, AssertionError("untrusted scripts must not run"))
        invoked.assert_not_called()
        self.assertFalse(report["clients"][-1]["files"])

    def test_cli_version_mismatch_does_not_fall_back_to_source(self):
        result = subprocess.CompletedProcess([], 0, b'{"version":"0.0.0"}', b"")
        report, invoked = self.run_broken(install.install, [result])
        self.assertFalse(report["clients"][0]["cli"])
        self.assertEqual(invoked.call_count, 1)
        command = invoked.call_args.args[0]
        expected = self.home / ".agents/skills/psasp-powerflow/scripts/pf.py"
        self.assertIn(str(expected), command)

    def test_mcp_failure_fails_install_and_replaces_stale_success(self):
        run = subprocess.run

        def probe(args, **kwargs):
            if "psasp_doctor" in args:
                return subprocess.CompletedProcess(args, 1, b"", b"confidential-test-payload")
            return run(args, **kwargs)

        report, invoked = self.run_broken(install.install, probe)
        self.assertEqual(invoked.call_count, 2)
        self.assertTrue(report["clients"][0]["cli"])
        self.assertFalse(report["clients"][0]["mcp"])

    def test_workspace_cannot_be_used_as_receipt_directory(self):
        self.env.update(LOCALAPPDATA=str(self.work), XDG_DATA_HOME=str(self.work))
        result = subprocess.run([sys.executable, *self.arguments], cwd=self.home, env=self.env,
                                capture_output=True, timeout=35)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.work.glob("**/install-check.json")), [])

    def test_receipt_never_becomes_part_of_a_skill_folder(self):
        if os.name == "nt":
            self.env["LOCALAPPDATA"] = str(self.home / ".agents/skills")
        else:
            self.env["XDG_DATA_HOME"] = str(self.home / ".agents/skills")
        result = subprocess.run([sys.executable, *self.arguments], cwd=self.home, env=self.env,
                                capture_output=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list((self.home / ".agents").glob("**/install-check.json")), [])

    def test_runtime_only_verifies_without_touching_client_configuration(self):
        manager = self.home / ".cc-switch/skills/psasp-powerflow/SKILL.md"
        manager.parent.mkdir(parents=True)
        manager.write_bytes(b"retained managed skill")
        env = dict(self.env, PSASP_RUNTIME_ONLY="1", PSASP_REGISTER_MCP="1")
        env["PATH"] = os.defpath
        argv = [*self.arguments, "--auto-register"]
        with patch.dict(os.environ, env), patch.object(sys, "argv", argv), \
                patch.object(install, "register_client") as registration, redirect_stdout(StringIO()):
            install.main()
        registration.assert_not_called()
        report = json.loads(self.report.read_bytes())
        self.assertTrue(report["ok"])
        self.assertFalse(report["native_tested"])
        self.assertEqual(report["mode"], "runtime-only")
        self.assertEqual(report["clients"], [])
        self.assertEqual(report["runtime"], {"cli": True, "mcp": True})
        self.assertEqual(manager.read_bytes(), b"retained managed skill")
        self.assertFalse((self.home / ".agents").exists())
        self.assertFalse((self.home / ".claude").exists())
        self.assertFalse((self.work / "client-configs").exists())

    def test_runtime_switch_overrides_registration_in_launchers(self):
        for name in ("01-install.sh", "tools/bootstrap.ps1"):
            body = (ROOT / name).read_text("utf-8-sig")
            self.assertIn("PSASP_RUNTIME_ONLY", body)
            self.assertIn("--runtime-only", body)
            self.assertLess(body.index("PSASP_RUNTIME_ONLY"), body.index("PSASP_REGISTER_MCP"))

    def test_runtime_only_failure_is_reported_without_client_claims(self):
        self.arguments.append("--runtime-only")
        report, calls = self.run_broken(AssertionError("cannot install"), [
            subprocess.CompletedProcess([], 1, b"", b"confidential-test-payload")])
        calls.assert_called_once()
        self.assertEqual(report["clients"], [])
        self.assertEqual(report["mode"], "runtime-only")
        self.assertFalse(report["runtime"]["cli"])
        self.assertFalse(report["runtime"]["mcp"])

    def test_managed_and_secondary_sources_stop_before_any_deployment(self):
        for relative in (".cc-switch/skills", ".codex/skills"):
            with self.subTest(relative=relative):
                owner = self.home / relative / install.NAME
                owner.mkdir(parents=True)
                source = owner / "SKILL.md"
                source.write_bytes(b"preserve me")
                env = dict(self.env, PYTHONIOENCODING="utf-8")
                result = subprocess.run([sys.executable, *self.arguments], cwd=self.home, env=env,
                                        capture_output=True, timeout=45)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"PSASP_RUNTIME_ONLY=1", result.stderr)
                self.assertIn(b"CC Switch", result.stderr)
                self.assertFalse((self.work / "client-configs").exists())
                self.assertFalse((self.home / ".agents").exists())
                self.assertFalse((self.home / ".claude").exists())
                self.assertEqual(source.read_bytes(), b"preserve me")
                source.unlink()
                owner.rmdir()

    def test_managed_link_preflight_protects_every_client(self):
        target = self.home / ".claude/skills" / install.NAME
        with patch.dict(os.environ, self.env), patch.object(sys, "argv", self.arguments), \
                patch.object(install, "_linked_destination", side_effect=lambda p: p == target), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()) as messages, \
                self.assertRaises(SystemExit):
            install.main()
        self.assertIn("PSASP_RUNTIME_ONLY=1", messages.getvalue())
        self.assertIn("CC Switch", messages.getvalue())
        self.assertFalse((self.home / ".agents").exists())

    def test_nonmanaged_codex_source_does_not_block_unrelated_manual_claude(self):
        original = self.home / ".codex/skills" / install.NAME
        original.mkdir(parents=True)
        self.arguments[self.arguments.index("both")] = "claude"
        result = subprocess.run([sys.executable, *self.arguments], cwd=self.home, env=self.env,
                                capture_output=True, timeout=45)
        self.assertEqual(result.returncode, 0)
        self.assertTrue((self.home / ".claude/skills" / install.NAME / "SKILL.md").is_file())
        self.assertEqual(list(original.iterdir()), [])
