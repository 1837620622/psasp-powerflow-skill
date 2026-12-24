"""Smoke tests against the running stdio server, with an isolated workspace."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"


class MCPTests(unittest.TestCase):
    def test_stdio(self):
        asyncio.run(asyncio.wait_for(self.exercise(), timeout=75))

    async def exercise(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "local work"
            cfg = StdioServerParameters(
                command=sys.executable,
                args=[str(SKILL / "scripts" / "mcp_server.py"), "--root", str(root)],
                env={"PSASP_MCP_PROFILE": "all", "PSASP_ALLOW_UI": "0", "PYTHONUTF8": "1", "OPENBLAS_NUM_THREADS": "1",
                     "PATH": os.environ.get("PATH", "")})
            async with stdio_client(cfg) as streams:
                async with ClientSession(*streams) as client:
                    await client.initialize()
                    items = {tool.name: tool for tool in (await client.list_tools()).tools}
                    self.assertEqual(len(items), 37)
                    self.assertIsNotNone(items["psasp_doctor"].outputSchema)
                    self.assertTrue(items["psasp_native"].annotations.destructiveHint)
                    self.assertTrue(items["psasp_temp"].annotations.readOnlyHint)
                    guide = await client.read_resource("psasp://guide/sop")
                    self.assertIn("PSASP", guide.contents[0].text)
                    for key, phrase in [("field", "support.zip"), ("api", "psasp_compare"),
                                        ("powsybl", "OpenLoadFlow"), ("protection", "psasp_setting")]:
                        item = await client.read_resource("psasp://guide/" + key)
                        self.assertIn(phrase, item.contents[0].text)
                    self.assertIn("diagnose_export", {p.name for p in (await client.list_prompts()).prompts})
                    async def invoke(name, **args):
                        r = await client.call_tool("psasp_" + name, args)
                        self.assertFalse(r.isError, str(r.content)[:500])
                        return r.structuredContent or json.loads(r.content[0].text)
                    features = await invoke("doctor")
                    self.assertFalse(features["python_solver"])
                    self.assertTrue((await invoke("discover"))["read_only"])
                    self.assertIn("psasp_collect_drawings", items)
                    self.assertNotIn("psasp_act", items)
                    self.assertTrue((await client.call_tool("psasp_fieldtest", {"folder": "."})).isError)
                    self.assertTrue((await client.call_tool("psasp_act", {"action": "click_at", "run": ".",
                        "options": {}, "fallback_reason": "dialog_only"})).isError)
                    self.assertFalse(features["native_tested"])
                    self.assertFalse({"psasp_demo", "psasp_study"} & set(items))
                    self.assertIn("batch", features["actions"])
                    self.assertTrue((await client.call_tool("psasp_scan", {"folder": "../"})).isError)
                    self.assertTrue((await client.call_tool("psasp_native", {
                        "folder": ".", "profile": "profile.json"})).isError)
                    self.assertTrue((await client.call_tool("psasp_figure", {"run": "."})).isError)
                    self.assertTrue((await client.call_tool("psasp_bridge", {"engine": "powsybl"})).isError)
