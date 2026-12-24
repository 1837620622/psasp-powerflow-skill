"""The dispatch boundary must see the supplied JSON types before model coercion."""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from mcp_server import server


class Inputs(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.app = server(self.root, profile="all")

    def test_bad_parameters_do_not_reach_handlers(self):
        for tool, data in (
                ("psasp_scan", {"folde": "客户甲"}),
                ("psasp_route", {"requset": "不要重算", "path": "."}),
                ("psasp_temp", {"folder": ".", "max_age_hours": True}),
                ("psasp_fieldtest", {"folder": ".", "confirm": "true"}),
                ("psasp_fieldtest", {"folder": ".", "confirm": 1}),
                ("psasp_fieldtest", {"folder": ".", "confirm": True, "capture": "false"}),
                ("psasp_fieldtest", {"folder": ".", "confirm": True, "timeuot": 120})):
            with self.subTest(tool=tool, data=data), patch("pfkit.service.Service.call", return_value={"ok": True}) as handler:
                with self.assertRaisesRegex(ValueError, "参数"):
                    asyncio.run(self.app.call_tool(tool, data))
                handler.assert_not_called()

    def test_schema_disallows_unknown_fields(self):
        for tool in asyncio.run(self.app.list_tools()):
            self.assertIs(tool.inputSchema.get("additionalProperties"), False)
