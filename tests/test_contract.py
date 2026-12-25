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
        self.assertEqual(tuple(service.HANDLERS), service.ACTIONS)
        self.assertTrue(all(callable(f) for f in service.HANDLERS.values()))

    def test_operator_guide_matches_current_commands_and_schema(self):
        from pfkit.service import ACTIONS
        guide = (SKILL / "SKILL.md").read_text("utf-8")
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", PSASP_ALLOW_UI="1"):
            app = server(tmp, profile="all")
            tools = {t.name: t for t in asyncio.run(app.list_tools())}
        self.assertEqual(set(re.findall(r"\bpsasp_[a-z_]+\b", guide)), set(tools))
        self.assertEqual(set(ACTIONS) - set(re.findall(r"`([a-z]+)`", guide)), set())
        for tool, keys in {
            "psasp_temp": {"folder", "max_age_hours", "allow_dc"},
            "psasp_diagnose": {"folder", "max_age_hours", "allow_dc"},
            "psasp_read_page": {"run", "table", "offset", "limit"},
            "psasp_batch": {"folder", "plan_run", "plan_hash", "profile", "confirm", "timeout"},
            "psasp_audit_export": {"run", "exported", "mapping"},
            "psasp_compare": {"left", "right", "mapping", "atol"},
        }.items():
            self.assertEqual(set(tools[tool].inputSchema["properties"]), keys)
            for name in keys:
                self.assertIn(f"`{name}`", guide)
        for term in ("LF.L2", "变压器", "LF.L6", "同母线多机", "不调整发电",
                     "unchecked_columns", "truncated", "unexecuted", "approve.py"):
            self.assertIn(term, guide)

    def test_install_and_release_guides_have_current_boundaries(self):
        from pfkit import VERSION
        base = SKILL.parents[1]
        for path in (base / "README.md", base / "docs/release.md"):
            text = path.read_text("utf-8")
            self.assertIn("v" + VERSION, text)
            self.assertNotIn("输入 Y", text)
            self.assertIn("PSASP_REGISTER_MCP", text)
        guide = (SKILL / "references/native.md").read_text("utf-8")
        for term in ("NOT_CONVERGED", "ISLANDED", "status_counts", "unexecuted", "approve.py", "舍入"):
            self.assertIn(term, guide)

    def test_powershell_stops_after_unsuccessful_approval(self):
        base = SKILL.parents[1]
        for path in (base / "README.md", base / "docs/verification.md", SKILL / "references/native.md"):
            blocks = re.findall(r"```powershell\n(.*?)```", path.read_text("utf-8"), re.S)
            for block in blocks:
                if "approve.py" in block and "--confirm" in block:
                    chain = block.split("approve.py", 1)[1].split("--confirm", 1)[0]
                    self.assertRegex(chain, r"\$LASTEXITCODE -ne 0\) \{ throw", path)

    def test_cli_consumes_only_the_selected_option_form(self):
        import pf
        with tempfile.TemporaryDirectory() as tmp, patch.object(pf.Service, "call", return_value={}) as handler, \
                patch("pfkit.service.binding.restore"), patch("sys.stdout"), patch("sys.stderr"):
            for argv in (["route", "--request", "查清零"], ["temp", "Job", "--max-age-hours", "96"],
                         ["doctor"]):
                with self.subTest(argv=argv), patch.object(pf.json, "loads") as parse:
                    self.assertEqual(pf.main([*argv, "--root", tmp]), 0)
                    parse.assert_not_called()
            handler.reset_mock()
            for option in ("--json", "--options"):
                with self.subTest(option=option):
                    self.assertEqual(pf.main(["doctor", "--root", tmp, option, ""]), 1)
            handler.assert_not_called()

    def test_review_and_execution_reject_ambiguous_options_before_dispatch(self):
        import approve
        import pf
        with tempfile.TemporaryDirectory() as tmp, patch.object(approve.consent, "approve") as grant, \
                patch.object(pf.Service, "call", return_value={}) as handler, patch("sys.stderr"), patch("sys.stdout"):
            for entry in (approve.main, pf.main):
                for args in (["--options", ""], ["--json", ""], ["--json", "null"],
                             ["--json", "[]"], ["--json", '{"timeout":10,"timeout":20}']):
                    with self.subTest(entry=entry, args=args):
                        self.assertEqual(entry(["native", "Job", "--root", tmp, *args]), 1)
            grant.assert_not_called()
            handler.assert_not_called()

    def test_readme_lists_real_handlers_and_group_sizes(self):
        from pfkit.service import ACTIONS
        readme = (SKILL.parents[1] / "README.md").read_text("utf-8")
        commands = readme.split("## 按任务查入口", 1)[1].split("## ", 1)[0]
        self.assertCountEqual(re.findall(r"`([a-z]+)`", commands), ACTIONS)
        self.assertIn(f"{len(ACTIONS)} 条 CLI 命令", readme)
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", PSASP_ALLOW_UI="0"):
            for profile, pattern in (("inspect", "默认只加载 {} 个"), ("all", "全组默认 {} 项")):
                app = server(tmp, profile=profile)
                self.assertIn(pattern.format(len(asyncio.run(app.list_tools()))), readme)
