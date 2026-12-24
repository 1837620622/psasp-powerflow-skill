"""Narrow registration and prove each single-call process exits on its own."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"
sys.path.insert(0, str(SCRIPTS))
from mcp_server import server


class Registration(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve() / "项目 甲"
        env = patch.dict(os.environ, PSASP_ALLOW_UI="0", PSASP_MCP_PROFILE="inspect")
        env.start()
        self.addCleanup(env.stop)

    def tools(self, **kwargs):
        app = server(self.root, **kwargs)
        return {t.name: t for t in asyncio.run(app.list_tools())}

    def test_default_profile_and_explicit_groups(self):
        direct = self.tools()
        self.assertLessEqual(len(direct), 11)
        self.assertIn("psasp_diagnose", direct)
        self.assertNotIn("psasp_native", direct)
        self.assertEqual(set(self.tools(only="psasp_compare")), {"psasp_compare"})
        groups = {name: self.tools(profile=name) for name in ("inspect", "solve", "audit", "draw", "protect", "deliver")}
        self.assertIn("psasp_batch", groups["solve"])
        self.assertIn("psasp_collect_drawings", groups["draw"])
        self.assertIn("psasp_slg", groups["draw"])
        self.assertIn("psasp_balance", groups["audit"])
        self.assertIn("psasp_report", groups["audit"])
        self.assertIn("psasp_setting", groups["protect"])
        self.assertIn("psasp_package_delivery", groups["deliver"])
        self.assertIn("psasp_cleanup", groups["deliver"])
        self.assertNotIn("psasp_sc_native", direct)
        self.assertEqual(set().union(*groups.values()), set(self.tools(profile="all")))
        with self.assertRaises(ValueError):
            self.tools(profile="oops")
        with self.assertRaises(ValueError):
            self.tools(only="psasp_unknown")

    def test_window_writes_need_an_explicit_environment_permission(self):
        writes = {"psasp_invoke", "psasp_operate", "psasp_act"}
        self.assertFalse(writes.intersection(self.tools(profile="all")))
        for tool in writes:
            with self.assertRaises(ValueError):
                self.tools(only=tool)
        with patch.dict(os.environ, PSASP_ALLOW_UI="1"):
            enabled = self.tools(profile="draw")
            self.assertTrue(writes.issubset(enabled))
            self.assertFalse(writes.intersection(self.tools()))
            for tool in writes:
                self.assertIn("fallback_reason", enabled[tool].inputSchema["required"])

    def test_once_exits_after_success_failure_and_bad_arguments(self):
        for name, args, code in (("psasp_doctor", "{}", 0), ("psasp_scan", '{"folder":"../"}', 1),
                                 ("psasp_act", "{}", 1), ("psasp_scan", '{"x":1,"x":2}', 1)):
            with self.subTest(name=name):
                process = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "mcp_once.py"),
                                          name, "--root", str(self.root), "--json", args],
                                         capture_output=True, encoding="utf-8", timeout=45)
                self.assertEqual(process.returncode, code, process.stderr[:500])
                if not code:
                    self.assertFalse(json.loads(process.stdout)["python_solver"])
                else:
                    self.assertIn('"error"', process.stderr)
