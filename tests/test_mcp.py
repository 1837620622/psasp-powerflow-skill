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
                env={"PYTHONUTF8": "1", "OPENBLAS_NUM_THREADS": "1",
                     "PATH": os.environ.get("PATH", "")})
            async with stdio_client(cfg) as streams:
                async with ClientSession(*streams) as client:
                    await client.initialize()
                    items = {tool.name: tool for tool in (await client.list_tools()).tools}
                    self.assertEqual(len(items), 21)
                    self.assertIsNotNone(items["psasp_demo"].outputSchema)
                    self.assertTrue(items["psasp_native"].annotations.destructiveHint)
                    self.assertTrue(items["psasp_diagnose"].annotations.readOnlyHint)
                    guide = await client.read_resource("psasp://guide/studies")
                    self.assertIn("base_mva", guide.contents[0].text)
                    self.assertIn("diagnose_export", {p.name for p in (await client.list_prompts()).prompts})
                    async def invoke(name, **args):
                        r = await client.call_tool("psasp_" + name, args)
                        self.assertFalse(r.isError, str(r.content)[:500])
                        return r.structuredContent or json.loads(r.content[0].text)
                    self.assertIn("demo", (await invoke("doctor"))["actions"])
                    demo = await invoke("demo")
                    run = demo["run"]
                    self.assertAlmostEqual(demo["summary"]["loss_mw"], .86106859, places=6)
                    self.assertTrue((await invoke("verify", run=run))["ok"])
                    self.assertEqual((await invoke("compare", left=run, right=run))["changed"], 0)
                    out = await invoke("audit_export", run=run, exported=run+"/buses.csv",
                                       mapping={"columns": {"vm": "vm"}})
                    self.assertEqual(out["status"], "MATCH")
                    opt = json.loads((SKILL / "assets/options/dispatch.json").read_text())
                    study = await invoke("study", kind="dispatch", case=run+"/case.json", options=opt)
                    self.assertTrue(study["best"]["feasible"])
                    self.assertTrue((await client.call_tool("psasp_scan", {"folder": "../"})).isError)
                    self.assertTrue((await client.call_tool("psasp_native", {
                        "folder": run, "profile": run+"/case.json"})).isError)
                    self.assertTrue((await client.call_tool("psasp_figure", {"run": run})).isError)
