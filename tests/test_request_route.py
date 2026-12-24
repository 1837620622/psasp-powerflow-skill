"""Describe a task once. The router may inspect files, never start an engine or click."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_native import _cards, _write
from mcp_server import server
from pfkit.common import Problem
from pfkit.service import ACTIONS, Service

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"


class TaskRouting(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.svc = Service(base.name)
        self.folder = self.svc.root / "西安电网/Temp"
        self.cards(self.folder)

    def cards(self, folder):
        folder.mkdir(parents=True)
        for name, text in _cards().items():
            _write(folder, name, text)

    def ask(self, request, path=None):
        before = set(self.svc.root.rglob("*"))
        with patch("pfkit.native.run_native") as native, patch("pfkit.bridges.run") as bridge, \
                patch("pfkit.desktop.desktop") as gui, patch("pfkit.powsybl._launch") as external:
            result = self.svc.call("route", path, options={"request": request})
            for fn in (native, bridge, gui, external):
                fn.assert_not_called()
        self.assertEqual(set(self.svc.root.rglob("*")), before)
        self.assertFalse(result["execution"])
        self.assertFalse(result["computer_use"])
        self.assertTrue(all(step["action"] in ACTIONS for step in result["steps"]))
        return result

    def test_export_incident_takes_precedence_over_solve(self):
        r = self.ask("我做了一晚上，潮流计算导出后有功无功全是0，先排查，不要重算")
        self.assertEqual(r["task"], "audit")
        self.assertEqual(r["application"], "psasp")
        self.assertTrue(r["inspection"]["ok"])
        self.assertEqual(r["path"], "西安电网/Temp")
        self.assertEqual(r["steps"][0]["tool"], "psasp_snapshot")
        self.assertIn("psasp_audit_export", {x["tool"] for x in r["steps"]})
        self.assertFalse(r["requires_confirmation"])

    def test_flow_pair_requires_native_exports(self):
        for text in ("最大负荷和最小负荷的潮流分布图", "最大最小负荷潮流图",
                     "不需要电脑操作，先截图，再导出最大、最小负荷潮流图"):
            result = self.ask(text)
            self.assertEqual(result["drawing_cases"], ["最大负荷", "最小负荷"])
            self.assertTrue(result["native_export_required"])
            self.assertFalse(result["ready_for_delivery"])
            self.assertEqual([s["action"] for s in result["steps"]], ["collect"])
        self.assertEqual(self.ask("只要最大负荷潮流图，不要最小负荷")["drawing_cases"], ["最大负荷"])
        self.assertFalse(self.ask("不要操作桌面，截图")["steps"])
        self.assertFalse(self.ask("计算最大负荷和最小负荷的潮流，导出潮流图")["steps"])

    def test_line_outage_uses_prepare_not_gui(self):
        r = self.ask("给这份工程做线路 N−1 分析，再导出潮流分布图")
        self.assertEqual([s["action"] for s in r["steps"]], ["prepare", "batch", "collect"])
        self.assertEqual(r["steps"][0]["arguments"], {"folder": "西安电网/Temp", "options": {"n1": True}})
        self.assertEqual(r["drawings"], ["潮流分布图"])
        self.assertTrue(r["requires_confirmation"])
        self.assertEqual(r["steps"][0]["profile"], "solve")
        unsupported = self.ask("变压器N-1开断分析")
        self.assertIsNone(unsupported["next_action"])
        self.assertTrue(unsupported["needs"])

    def test_no_false_solve_for_failure_or_negation(self):
        for text in ("PSASP 潮流不收敛，帮我看看", "Power flow did not converge",
                     "不要运行求解器，只查潮流计算日志", "PSASP 只做检查，先别跑潮流"):
            with self.subTest(text=text):
                r = self.ask(text)
                self.assertEqual(r["task"], "diagnose")
                self.assertFalse(r["requires_confirmation"])
                self.assertIn("last_iteration", r["inspection"])
        self.assertFalse(self.ask("讲解一下牛顿拉夫逊潮流计算的原理")["steps"])
        self.assertFalse(self.ask("帮我写一封邮件")["steps"])

    def test_combined_study_uses_real_export_and_no_inferred_voltage_adjustment(self):
        r = self.ask("用PASASP 7.4.1做潮流计算和电压调整计算，画电气接线图，地理接线图，潮流分布图")
        self.assertEqual([s["action"] for s in r["steps"]], ["native", "collect"])
        self.assertEqual(r["drawings"], ["电气接线图", "地理接线图", "潮流分布图"])
        self.assertTrue(any("电压" in w for w in r["needs"]))
        self.assertFalse(any(s["arguments"].get("confirm") for s in r["steps"]))

    def test_drawing_capture_and_dynamics_separate(self):
        for text, expected in (("导出当前接线图", "collect"), ("幫我截圖當前畫面", "capture"),
                               ("read SST.CAL small signal results", "dynamics"),
                               ("LF.L1 文件有乱码", "encoding"), ("PSASP 实机测试", "fieldtest"),
                               ("查看PSASP是否安装", "discover")):
            with self.subTest(text=text):
                self.assertEqual(self.ask(text)["next_action"], expected)

    def test_ambiguous_jobs_never_infer_newest_or_follow_generated_copies(self):
        self.cards(self.svc.root / "临时文件/Temp")
        self.cards(self.svc.root / "__pycache__/Temp")
        self.cards(self.svc.root / "runs/old/Temp")
        self.assertEqual(self.ask("做潮流计算")["path"], "西安电网/Temp")
        self.cards(self.svc.root / "第二份/Temp")
        r = self.ask("做潮流计算")
        self.assertIsNone(r["next_action"])
        self.assertTrue(r["needs"])
        self.assertNotIn("inspection", r)
        self.assertEqual(self.ask("给西安电网做潮流计算")["path"], "西安电网/Temp")
        self.assertEqual(self.ask("做潮流计算", "第二份")["path"], "第二份/Temp")
        with self.assertRaises(Problem):
            self.ask("做潮流计算", "../")

    def test_foreign_engine_is_only_selected_explicitly(self):
        (self.svc.root / "case9.m").write_text("data only")
        r = self.ask("用MATPOWER跑潮流", "case9.m")
        self.assertEqual(r["steps"][0]["arguments"]["engine"], "matpower")
        self.assertEqual(r["next_action"], "bridge")
        self.assertEqual(self.ask("PSASP跑潮流", "case9.m")["steps"], [])
        self.assertEqual(self.ask("用 OpenDSS 算这个", "西安电网/Temp")["steps"], [])
        r = self.ask("用 PowerFactory 截图")
        self.assertEqual(r["steps"][0]["arguments"]["application"], "powerfactory")
        self.assertEqual(self.ask("用 PowSyBl 跑 IEEE14 潮流")["application"], "powsybl")

    def test_cli_mcp_parity_and_group_coverage(self):
        q = "帮忙查一下潮流计算导出后数据清零"
        proc = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "pf.py"),
                               "route", "--request", q, "--root", str(self.svc.root)],
                              capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        app = server(self.svc.root)
        _, via = asyncio.run(app.call_tool("psasp_route", {"request": q}))
        self.assertEqual(via["steps"], data["steps"])
        groups = {}
        for group in ("inspect", "solve", "audit", "draw"):
            tools = asyncio.run(server(self.svc.root, profile=group).list_tools())
            groups[group] = {t.name: t.inputSchema["properties"] for t in tools}
        for text in (q, "N-1", "潮流计算", "检查乱码", "获取接线图", "截屏", "暂态稳定结果", "机组小干扰"):
            for step in self.ask(text)["steps"]:
                fields = groups[step["profile"]][step["tool"]]
                self.assertLessEqual(step["arguments"].keys(), fields.keys())

    def test_read_only_qualifiers_apply_across_multiple_intents(self):
        for q in ("N-1 只生成计划，先不计算", "不要真的跑潮流，只做线路 N-1 预案",
                  "Do not solve. Prepare N-1 cases only"):
            with self.subTest(q=q):
                self.assertEqual([x["action"] for x in self.ask(q)["steps"]], ["prepare"])
        for q in ("不要截图，直接导出原始接线图", "只导出潮流分布图，不要重新计算"):
            with self.subTest(q=q):
                self.assertEqual(self.ask(q)["next_action"], "collect")

    def test_identify_tools_before_case_upload_and_with_bare_job_wording(self):
        self.assertEqual(self.ask("帮我做个网络潮流")["next_action"], "native")
        self.assertEqual(self.ask("做一下电力系统潮流分布图，别截图")["next_action"], "collect")
        with tempfile.TemporaryDirectory() as empty:
            plan = Service(empty).call("route", options={"request": "用PSASP计算潮流"})
            self.assertEqual(plan["next_action"], "discover")
            self.assertTrue(plan["needs"])
            self.assertFalse(plan["requires_confirmation"])

    def test_select_exact_file_and_disallow_foreign_script(self):
        (self.svc.root / "bad.dss").write_text("do not execute")
        self.assertFalse(self.ask("用 OpenDSS 跑潮流", "bad.dss")["steps"])
        self.assertEqual(self.ask("LF.L1 文件有乱码")["steps"][0]["arguments"]["path"], "西安电网/Temp/LF.L1")
        self.assertFalse(self.ask("帮忙检查PSASP潮流计算", "西安电网/Temp/LF.L1")["requires_confirmation"])

    def test_mixed_software_and_conflicting_case_require_selection(self):
        (self.folder.parent / "other.pwb").write_text("placeholder")
        r = self.ask("帮我做潮流计算", "西安电网")
        self.assertIsNone(r["next_action"])
        self.assertTrue(r["needs"])

    def test_unsupported_or_ambiguous_n_minus_one_request_does_not_expand_outages(self):
        for request in ("这次不要做N-1，只检查作业", "不做线路开断，只查一下潮流", "先别做批量，只导出接线图"):
            with self.subTest(request=request):
                result = self.ask(request)
                self.assertFalse(any(step["action"] in ("prepare", "batch") for step in result["steps"]))

    def test_negative_solver_request_beats_foreign_diagrams_and_results_words(self):
        for request in ("不用重算，帮我看一下潮流计算结果", "帮我查一下潮流计算结果",
                        "Do not rerun power flow. Just check the results.",
                        "不要截图和重算", "暂时不想跑潮流计算", "只检查 N-1 工况是否已做",
                        "PowSyBl IEEE14 只导出单线图，不要重算", "只读，PowSyBl IEEE14 导出单线图"):
            with self.subTest(request=request):
                result = self.ask(request)
                self.assertFalse(result["requires_confirmation"])
                self.assertFalse({s["action"] for s in result["steps"]} &
                                 {"native", "bridge", "fieldtest", "batch", "prepare"})
        self.assertEqual(self.ask("不要重新计算，先把当前接线图保存下来")["next_action"], "collect")
        self.assertEqual(self.ask("PowSyBl IEEE14 导出单线图")["next_action"], "bridge")

    def test_field_test_disables_explicitly_declined_capture(self):
        for request in ("PSASP实机测试，不要截图", "不要截屏，做实机测试", "实机验收，不截图",
                        "PSASP实机测试，不要保存我的任何截图", "实机测试，不允许截取当前窗口",
                        "field test without screenshots", "field test, don't take a screenshot"):
            with self.subTest(request=request):
                result = self.ask(request)
                self.assertEqual([s["action"] for s in result["steps"]], ["fieldtest"])
                self.assertIs(result["steps"][0]["arguments"]["capture"], False)
                self.assertTrue(result["requires_confirmation"])

    def test_explicit_capture_first_preserves_the_remaining_request(self):
        for request, expected in (
            ("PSASP不收敛，先截图", ["capture", "diagnose"]),
            ("帮我排查导出全零，先截图保存，再检查", ["capture", "snapshot", "import", "audit"]),
            ("先截屏，再做 N-1 线路开断", ["capture", "prepare", "batch"]),
            ("先截图，然后做一次潮流计算", ["capture", "native"]),
            ("PSASP 别重算，先留图", ["capture", "diagnose"]),
            ("先截图，但不要做 N-1，只查不收敛", ["capture", "diagnose"]),
            ("请不要先截图，查一下导出全零", ["snapshot", "import", "audit"]),
        ):
            with self.subTest(request=request):
                result = self.ask(request)
                self.assertEqual([s["action"] for s in result["steps"]], expected)
                self.assertEqual(result["next_action"], expected[0])
                self.assertEqual(result["requires_confirmation"], "native" in expected or "batch" in expected)

    def test_excluded_application_is_not_selected_as_an_engine(self):
        for request in ("非 PSASP 工程，算一下潮流", "这不是PSASP，请跑一下潮流",
                        "不用 MATPOWER，跑潮流", "not PSASP, run power flow"):
            with self.subTest(request=request):
                result = self.ask(request)
                self.assertIsNone(result["application"])
                self.assertFalse(result["steps"])
                self.assertFalse(result["requires_confirmation"])
                self.assertTrue(result["needs"])
