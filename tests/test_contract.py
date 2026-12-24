"""Offline contract for installed instructions and MCP names."""
import asyncio
from pathlib import Path
import re
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from mcp_server import server


class Contract(unittest.TestCase):
    def test_mcp_names_and_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = server(tmp)
            tools = {t.name: t for t in asyncio.run(app.list_tools())}
            self.assertIn("psasp_temp", list(tools))
            self.assertNotIn("psasp_inspect_faults", tools)
            self.assertTrue(tools["psasp_temp"].annotations.readOnlyHint)
            self.assertFalse(tools["psasp_diagnose"].annotations.readOnlyHint)
            names = set(re.findall(r"\bpsasp_[a-z_]+\b", (SKILL / "SKILL.md").read_text("utf-8")))
            self.assertFalse(names - tools.keys(), names - tools.keys())
            with self.subTest("CLI mapping"):
                async def exercise():
                    _, temp = await app.call_tool("psasp_temp", {"folder": "."})
                    _, diagnosis = await app.call_tool("psasp_diagnose", {"folder": "."})
                    self.assertIn("ready_to_run", temp)
                    self.assertEqual(diagnosis["source"], "psasp-diagnostics")
                asyncio.run(exercise())
