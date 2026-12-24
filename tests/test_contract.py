"""Offline contract for installed instructions and MCP names."""
import asyncio
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from mcp_server import server


class Contract(unittest.TestCase):
    def test_mcp_names_and_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", PSASP_ALLOW_UI="1"):
                app = server(tmp, profile="all")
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

    def test_profile_instructions_bind_current_input(self):
        import json
        template = json.loads((SKILL / "assets/native-profile.json").read_bytes())
        guide = (SKILL / "references/native.md").read_text("utf-8")
        self.assertIn("expected_input_hash", template)
        self.assertNotRegex(template["expected_input_hash"], r"^[a-f0-9]{64}$")
        self.assertNotIn("--profile native-profile.json", guide)
        self.assertRegex(guide, "native Temp .*--profile profile.json")
        self.assertIn("input_hash", guide)

    def test_workspace_rejected_before_writing_into_skill(self):
        from pfkit.common import Problem
        from pfkit.service import Service
        with tempfile.TemporaryDirectory(dir=SKILL) as tmp:
            root = Path(tmp)
            with self.assertRaises(Problem):
                Service(root / "client" / "nested")
            self.assertFalse((root / "client").exists())
            with self.assertRaises(Problem):
                Service(SKILL)
        for doc in [SKILL / "SKILL.md", *(SKILL / "references").glob("*.md")]:
            self.assertNotIn("--root work", doc.read_text("utf-8"), str(doc))

    def test_every_cli_action_has_a_dispatch_handler(self):
        from pfkit import service
        self.assertEqual(set(service.HANDLERS), set(service.ACTIONS))
        self.assertEqual(len(service.HANDLERS), len(service.ACTIONS))
        self.assertTrue(all(callable(f) for f in service.HANDLERS.values()))
