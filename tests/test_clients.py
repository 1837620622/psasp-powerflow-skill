"""User configuration and upgrade checks, restricted to temporary homes."""
from argparse import Namespace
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


class ClientTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "用户 文件"
        self.home.mkdir()
        self.work = self.home / "工作区"
        self.cfg = self.home / ".gemini/config/mcp_config.json"
        self.launch = [sys.executable, str(self.home / "server.py"), "--root", str(self.work)]
        for ctx in [patch.object(Path, "home", return_value=self.home), patch("builtins.print"),
                    patch.dict(os.environ, {"CODEX_HOME": str(self.home / ".codex"),
                                            "CLAUDE_CONFIG_DIR": str(self.home)})]:
            ctx.start()
            self.addCleanup(ctx.stop)

    def run_install(self, client):
        with patch.object(install, "_cli", return_value=None):
            return install.install(Namespace(client=client, register=False, auto_register=True,
                                             workspace=self.work, upgrade=True))

    def test_both_clients_repeated_and_generic_configs(self):
        first = self.run_install("both")
        second = self.run_install("both")
        self.assertEqual(first, second)
        self.assertEqual([r["client"] for r in first], ["codex", "claude"])
        self.assertTrue(all(r["registration"] == "cli_missing" and r["backup"] is None for r in first))
        self.assertFalse((self.home / ".gemini").exists())
        self.assertFalse(list(self.home.rglob("psasp-backups")))
        for name, key in (("mcpServers.json", "mcpServers"), ("vscode-mcp.json", "servers")):
            file = self.work / "client-configs" / name
            server = json.loads(file.read_bytes())[key][install.NAME]
            self.assertEqual(Path(server["args"][0]), self.home / ".agents/skills" / install.NAME /
                             "scripts/mcp_server.py")
            self.assertTrue(Path(server["command"]).is_absolute())
            self.assertEqual(server["args"][1:], ["--root", str(self.work)])

    def test_antigravity_detection_backup_and_repeat(self):
        self.assertEqual(self.run_install("all")[-1]["registration"], "not_detected")
        self.assertFalse(self.cfg.parent.exists())
        self.cfg.parent.mkdir(parents=True)
        raw = b'{"mcpServers":{"other":{"command":"keep"}},"extra":1}'
        self.cfg.write_bytes(raw)
        result = self.run_install("all")[-1]
        self.assertEqual(result["registration"], "registered")
        self.assertEqual(Path(result["config_backup"]).read_bytes(), raw)
        merged = json.loads(self.cfg.read_bytes())
        self.assertIn("other", merged["mcpServers"])
        self.assertEqual(merged["extra"], 1)
        self.assertEqual(merged["mcpServers"][install.NAME]["env"], {})
        self.assertEqual(self.run_install("all")[-1]["registration"], "already_registered")
        self.assertEqual(len(list(self.cfg.parent.glob("*.bak"))), 1)

    def test_antigravity_new_config_and_conflict(self):
        (self.home / ".gemini/antigravity").mkdir(parents=True)
        data = self.run_install("antigravity")[0]
        self.assertEqual(data["registration"], "registered")
        self.assertEqual(data["template"], json.loads(self.cfg.read_bytes()))
        original = self.cfg.read_bytes()
        status, _ = install._antigravity(self.home, ["other", "old"])
        self.assertEqual(status, "name_conflict")
        self.assertEqual(self.cfg.read_bytes(), original)

    def test_bad_json_is_never_replaced(self):
        self.cfg.parent.mkdir(parents=True)
        for raw in (b"{", b"[]", b'{"unknown":1}', b'{"mcpServers":[]}',
                    b'{"mcpServers":{},"mcpServers":{}}'):
            self.cfg.write_bytes(raw)
            self.assertEqual(install._antigravity(self.home, self.launch)[0], "check_failed")
            self.assertEqual(self.cfg.read_bytes(), raw)

    def test_registration_never_overwrites_a_conflict(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex/config.toml").write_text('[mcp_servers.psasp-powerflow]\ncommand="other"')
        (self.home / ".claude.json").write_text('{"mcpServers":{"psasp-powerflow":{}}}')
        with patch.object(install, "_cli") as lookup:
            for client in ("codex", "claude"):
                self.assertEqual(install.register_client(client, self.home, self.work, self.launch),
                                 "name_conflict")
            lookup.assert_not_called()

    def test_user_cli_without_shell_and_failure(self):
        with patch.object(install, "_cli", return_value=["cli.exe"]), patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"")) as call:
            self.assertEqual(install.register_client("claude", self.home, self.work, self.launch),
                             "registration_failed")
            self.assertFalse(call.call_args.kwargs["shell"])
            self.assertEqual(call.call_args.args[0][-4:], self.launch)
            self.assertIn("user", call.call_args.args[0])
            self.assertEqual(install.register_client("codex", self.home, self.work, self.launch),
                             "check_failed")


if __name__ == "__main__":
    unittest.main()
