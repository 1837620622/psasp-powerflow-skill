"""Offline examples copied by operators. No desktop or external clients required."""
import json
from pathlib import Path
import re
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
