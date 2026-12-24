"""Exercise only temporary client homes and stubbed CLI calls."""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(tmp).resolve() / "本机设置 !"
        self.home.mkdir()
        self.work = self.home / "PSASP-Work"
        self.paths = {"codex": self.home / "自定义 Codex/config.toml",
                      "claude": self.home / "自定义 CC/.claude.json",
                      "antigravity": self.home / ".gemini/config/mcp_config.json"}
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, {
            "CODEX_HOME": str(self.paths["codex"].parent),
            "CLAUDE_CONFIG_DIR": str(self.paths["claude"].parent),
            "XDG_DATA_HOME": str(self.home / "data"), "LOCALAPPDATA": str(self.home / "data"),
            "PSASP_RUNTIME_ONLY": "0", "PSASP_WORKSPACE": str(self.work),
        }))
        self.lookup = self.enterContext(patch.object(install, "_cli", return_value=["client.exe"]))
        self.run = self.enterContext(patch.object(subprocess, "run"))

    def write(self, client, **changes):
        base = install._skill_bases(self.home)[client]
        record = dict(command=str(self.home / "旧环境/bin/python3.12"),
                      args=[str(base / install.NAME / "scripts/mcp_server.py"),
                            "--root", str(self.home / "旧工作区")])
        record.update(changes)
        if client == "codex":
            text = '[mcp_servers.psasp-powerflow]\n' + "".join(
                f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in record.items())
        else:
            text = json.dumps({"mcpServers": {install.NAME: record, "keep": {"command": "other"}},
                               "account": "secret-value", "projects": {"sample": {}}})
        path = self.paths[client]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path.read_bytes()

    def invoke(self, *argv, code=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch.object(sys, "argv", ["install.py", *argv]):
            try:
                install.main()
            except SystemExit as exc:
                self.assertEqual(exc.code, code, err.getvalue())
            else:
                self.assertEqual(0, code)
        log = out.getvalue() + err.getvalue()
        self.assertNotIn("secret-value", log)
        self.assertNotIn("旧工作区", log)
        return out.getvalue()

    def test_unregister_preview_only_including_disabled(self):
        before = {c: self.write(c, enabled=c != "codex") for c in self.paths}
        report = json.loads(self.invoke("unregister", "--client", "all"))
        self.assertEqual(report["existing_mcp"], {"codex": "disabled", "claude": "registered",
                                                   "antigravity": "registered"})
        self.assertFalse(self.work.exists())
        self.assertEqual({c: p.read_bytes() for c, p in self.paths.items()}, before)
        self.lookup.assert_not_called()
        self.run.assert_not_called()

    def test_confirmed_removal_uses_only_user_scope_and_checks_result(self):
        for client in ("codex", "claude"):
            with self.subTest(client=client):
                self.write(client)
                path = self.paths[client]

                def delete(*args, path=path, **kwargs):
                    path.unlink()
                    return subprocess.CompletedProcess([], 0, b"secret-value")
                self.run.side_effect = delete
                args = ["unregister", "--client", client, "--confirm"]
                self.assertIn("removed", self.invoke(*args))
                cmd = ["client.exe", "mcp", "remove", install.NAME]
                if client == "claude":
                    cmd += ["--scope", "user"]
                self.assertEqual(self.run.call_args.args[0], cmd)
                self.assertFalse(self.run.call_args.kwargs["shell"])
                self.assertEqual(self.run.call_args.kwargs["stdin"], subprocess.DEVNULL)
                self.run.reset_mock()
                self.assertIn("absent", self.invoke(*args))
                self.run.assert_not_called()

    def test_failed_unverified_and_changed_registrations(self):
        self.write("codex")
        args = ["unregister", "--client", "codex", "--confirm"]
        self.run.return_value = subprocess.CompletedProcess([], 0, b"secret-value")
        self.assertIn("unverified", self.invoke(*args, code=1))
        self.run.side_effect = subprocess.TimeoutExpired(["secret-value"], 1)
        self.assertIn("check_failed", self.invoke(*args, code=1))
        self.run.reset_mock()
        self.lookup.return_value = None
        self.assertIn("cli_missing", self.invoke(*args, code=1))
        self.lookup.side_effect = lambda *args: self.write("codex", command="other") and ["client.exe"]
        self.assertIn("changed", self.invoke(*args, code=1))
        self.run.assert_not_called()

    def test_antigravity_removes_only_target_with_byte_backup(self):
        original = self.write("antigravity", env={})
        path = self.paths["antigravity"]
        target = json.loads(original)
        del target["mcpServers"][install.NAME]
        result = self.invoke("unregister", "--client", "antigravity", "--confirm")
        self.assertIn("removed", result)
        self.assertEqual(json.loads(path.read_bytes()), target)
        self.assertEqual([p.read_bytes() for p in path.parent.glob("*.bak")], [original])
        self.run.assert_not_called()

    def test_declines_bad_config_conflicts_and_unsafe_invocations(self):
        args = ["unregister", "--client", "claude", "--confirm"]
        for changes in ({"command": "secret-value"}, {"args": ["other.py", "--root", str(self.work)]},
                        {"type": "http", "url": "secret-value"}, {"args": []}):
            before = self.write("claude", **changes)
            self.assertIn("name_conflict", self.invoke(*args, code=1))
            self.assertEqual(self.paths["claude"].read_bytes(), before)
        for text in ('{"mcpServers":{}, "mcpServers": {}}', '{"secret-value":'):
            self.paths["claude"].write_text(text, encoding="utf-8")
            self.assertIn("check_failed", self.invoke(*args, code=1))
        before = self.write("claude")
        for flags in (["--upgrade"], ["--register"], ["--verify-installed"], ["--runtime-only"]):
            self.invoke(*args, *flags, code=2)
        self.invoke("unregister", "--client", "all", "--confirm", code=2)
        self.invoke("unregister", "--client", "claude", "--conf", code=2)
        self.invoke("--client", "claude", "--confirm", code=2)
        with patch.dict(os.environ, PSASP_RUNTIME_ONLY="1"):
            self.invoke(*args, code=2)
        self.assertEqual(self.paths["claude"].read_bytes(), before)
        self.run.assert_not_called()

    def test_never_follows_config_aliases_or_reads_project_mcp(self):
        self.write("codex")
        path = self.paths["codex"]
        try:
            os.link(path, path.with_name("alias"))
        except OSError:
            self.skipTest("Hardlinks unavailable")
        self.assertIn("check_failed", self.invoke("unregister", "--client", "codex", "--confirm", code=1))
        self.work.mkdir()
        (self.work / ".mcp.json").write_text("secret-value")
        with patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.work)):
            self.assertIn("check_failed", self.invoke("unregister", "--client", "claude", "--confirm", code=1))
        self.run.assert_not_called()

    def test_respects_custom_project_and_its_configuration_boundaries(self):
        self.write("claude")
        with patch.dict(os.environ, PSASP_WORKSPACE=str(self.paths["claude"].parent)):
            self.assertIn("check_failed", self.invoke("unregister", "--client", "claude", "--confirm", code=1))
        self.run.assert_not_called()

    def test_install_and_upgrade_surface_previous_registration_without_mutation(self):
        before = self.write("codex")
        first = json.loads(self.invoke("--client", "codex"))
        self.assertEqual(first["existing_mcp"], "registered")
        self.assertEqual(first["registration"], "manual")
        self.assertIn("unregister", first["next"])
        with patch.object(install, "_deployment_doctor"):
            repeat = json.loads(self.invoke("--client", "codex", "--upgrade", "--verify-installed"))
        self.assertEqual(repeat["existing_mcp"], "registered")
        self.assertIsNone(repeat["backup"])
        report = json.loads(next(self.home.rglob("install-check.json")).read_bytes())
        self.assertEqual(report["existing_mcp"], {"codex": "registered"})
        self.assertNotIn("旧工作区", json.dumps(report, ensure_ascii=False))
        self.assertEqual(self.paths["codex"].read_bytes(), before)
        self.lookup.assert_not_called()
        self.run.assert_not_called()

    def test_runtime_only_reports_status_while_skipping_managed_files(self):
        before = self.write("claude", type="stdio")
        conflict = self.write("antigravity", command="secret-value")
        with patch.object(install, "_deployment_doctor"):
            output = self.invoke("--client", "all", "--runtime-only", "--upgrade", "--auto-register")
        statuses = {"codex": "absent", "claude": "registered", "antigravity": "name_conflict"}
        self.assertEqual(json.loads(output)["existing_mcp"], statuses)
        report = json.loads(next(self.home.rglob("install-check.json")).read_bytes())
        self.assertEqual(report["existing_mcp"], statuses)
        self.assertEqual(report["clients"], [])
        self.assertNotIn("secret-value", json.dumps(report))
        self.assertFalse(self.work.exists())
        self.assertEqual(self.paths["claude"].read_bytes(), before)
        self.assertEqual(self.paths["antigravity"].read_bytes(), conflict)
        self.lookup.assert_not_called()
        self.run.assert_not_called()

    def test_windows_noninteractive_bootstrap_surfaces_previous_entries(self):
        root = Path(install.__file__).parent
        source = (root / "tools/bootstrap.ps1").read_text("utf-8-sig")
        self.assertIn(".existing_mcp", source)
        self.assertIn("unregister", source)

    def test_ambiguous_or_unreadable_installation_never_recommends_removal(self):
        self.write("claude", command="secret-value")
        self.write("codex")
        self.paths["codex"].write_text("broken TOML!", encoding="utf-8")
        for client, status in (("claude", "name_conflict"), ("codex", "check_failed")):
            with self.subTest(client=client):
                record = json.loads(self.invoke("--client", client))
                self.assertEqual(record["existing_mcp"], status)
                self.assertNotIn("--confirm", record["next"])
        self.run.assert_not_called()
