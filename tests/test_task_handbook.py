"""Offline examples copied by operators. No desktop or external clients required."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/psasp-powerflow"


class Handbook(unittest.TestCase):
    def test_on_demand_clients_share_a_single_tool_and_no_persistent_enable(self):
        path = ROOT / "docs/on-demand.md"
        self.assertTrue(path.is_file(), "Missing client lifecycle guidance")
        guide = path.read_text("utf-8")
        toml, = re.findall(r"```toml\n(.*?)```", guide, re.S)
        config = tomllib.loads(toml)["mcp_servers"]["psasp-powerflow"]
        self.assertIs(config["enabled"], False)
        self.assertGreater(config["tool_timeout_sec"], 120)
        self.assertIn("codex -c mcp_servers.psasp-powerflow.enabled=true", guide)
        agent, = re.findall(r"```markdown\n---\n(.*?)\n---\n", guide, re.S)
        self.assertIn("mcpServers:\n  - pfcheck:\n      type: stdio", agent)
        self.assertIn("tools: mcp__pfcheck__psasp_temp", agent)
        args = json.loads(re.search(r"^      args: (.+)$", agent, re.M).group(1))
        for argv in (args, config["args"]):
            self.assertTrue(argv[0].endswith("/scripts/mcp_server.py"))
            self.assertEqual(argv[1:], ["--root", "/home/lin/PSASP-Work", "--tool", "psasp_temp"])
        for token in ("最后", "断开", "字符串引用", "插件", "60 秒", "120 秒"):
            self.assertIn(token, guide)

    def test_review_is_local_and_blocking_rules_cover_launchers(self):
        guide = (SKILL / "references/consent.md").read_text("utf-8")
        for term in ("isatty", "伪终端", "安全边界", "MessageBoxW", "SendInput", "write_stdin", "scnative"):
            self.assertIn(term, guide)
        claude, = re.findall(r"```json\n(.*?)```", guide, re.S)
        blocked = json.loads(claude)["permissions"]["deny"]
        for tool in ("Bash", "PowerShell"):
            for marker in ("approve.py", "windows_test.py", "02-test.cmd", "check_powsybl.py"):
                self.assertIn(f"{tool}(*{marker}*)", blocked)
        codex, = re.findall(r"```toml\n(.*?)```", guide, re.S)
        rule, = tomllib.loads(codex)["hooks"]["PreToolUse"]
        self.assertTrue(re.fullmatch(rule["matcher"], "Bash"))
        handler, = rule["hooks"]
        for name in ("command", "command_windows"):
            self.assertIn("deny_signoff.py", handler[name])

    def test_shell_hook_inspects_synthetic_json_only(self):
        hook = SKILL / "scripts/deny_signoff.py"
        self.assertTrue(hook.exists())
        for command, code in [
            ("python -B scripts/pf.py doctor", 0),
            ("python scripts/pf.py native Temp --confirm", 0),
            ('python "D:/工程 甲/APPROVE.PY" native Temp', 2),
            ("python scripts/windows_test.py", 2),
            (r".\02-test.cmd", 2),
            ("python tools/check_powsybl.py", 2),
            ("consent.approve(...)", 2),
            ("", 2),
            (None, 2),
        ]:
            with self.subTest(command=command):
                data = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
                result = subprocess.run([sys.executable, "-I", "-S", str(hook)],
                                        input=json.dumps(data, ensure_ascii=False).encode("utf-8"),
                                        capture_output=True, timeout=10)
                self.assertEqual(result.returncode, code)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn("工程".encode(), result.stderr)

    def test_corrupt_and_oversized_hook_input_cannot_authorize_commands(self):
        hook = SKILL / "scripts/deny_signoff.py"
        event = b'{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"ls"}}'
        for data in (b"", b"{", b"\xff", b"[]", event + b" " * (1024 * 1024)):
            with self.subTest(size=len(data)):
                result = subprocess.run([sys.executable, "-I", "-S", str(hook)],
                                        input=data, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
