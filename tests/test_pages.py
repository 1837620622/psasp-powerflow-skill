"""Only sealed run tables may be paged across separate requests."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from mcp_server import server
from pfkit.common import Problem, save, seal
from pfkit.service import Service, summarize


class Pages(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.svc = Service(work.name)
        self.run = "runs/case"
        self.dest = self.svc.root / self.run
        self.dest.mkdir(parents=True)
        self.data = {"issues": [{"id": n} for n in range(47)], "ok": True}
        save(self.dest / "summary.json", self.data)
        save(self.dest / "result.json", {"buses": list(range(25))})
        seal(self.dest, "import", "psasp-import")

    def test_summary_and_mcp_pagination(self):
        obj = summarize(self.data)
        self.assertTrue(obj["truncated"])
        self.assertEqual(obj["truncated_tables"], ["issues"])
        self.assertEqual(obj["issues_total"], 47)
        self.assertEqual(len(obj["issues"]), 20)
        self.assertFalse(summarize({"rows": list(range(20))})["truncated"])
        app = server(self.svc.root)
        async def fetch():
            self.assertTrue(next(t for t in await app.list_tools()
                                 if t.name == "psasp_read_page").annotations.readOnlyHint)
            rows = []
            for i in (0, 20, 40):
                _, page = await app.call_tool("psasp_read_page", dict(run=self.run, table="issues", offset=i))
                self.assertEqual(page["total"], 47)
                rows.extend(page["rows"])
            self.assertEqual(rows, self.data["issues"])
            self.assertIsNone(page["next_offset"])
        asyncio.run(fetch())
        self.assertEqual(self.svc.page(self.run, "buses", 21, 2)["rows"], [21, 22])
        self.assertEqual(self.svc.page(self.run, "buses", 90)["rows"], [])

    def test_reject_unsafe_or_modified_pages(self):
        for args in (("issues", -1), ("issues", True), ("issues", 0, 0), ("issues", 0, 101),
                     ("issues", 0, False), ("../secret",), ("ok",), ("missing",)):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.svc.page(self.run, *args)
        outside = self.svc.root / "outside"
        outside.mkdir()
        save(outside / "summary.json", self.data)
        seal(outside, "diagnose", "diagnose")
        with self.assertRaises(Problem):
            self.svc.page("outside", "issues")
        save(self.dest / "summary.json", {"issues": ["changed"]})
        with self.assertRaises(Problem):
            self.svc.page(self.run, "issues")
