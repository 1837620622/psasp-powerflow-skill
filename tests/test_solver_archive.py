"""Synthetic archives must stay inspectable without weakening import validation."""
import os
import tempfile
import time
import unittest
from pathlib import Path

from test_native import _cards, _write
from pfkit import native, operations
from pfkit.common import Problem


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.src = Path(temp.name)
        self.archive(_cards())

    def archive(self, cards):
        for name, value in cards.items():
            _write(self.src, name, value)
        old = time.time() - 8 * 86400
        for card in self.src.iterdir():
            os.utime(card, (old, old))

    def test_age_is_a_warning_for_read_only_inspection(self):
        state = native.inspect_temp(self.src)
        self.assertTrue(state["ok"], state)
        self.assertTrue(any("168 小时" in note for note in state["warnings"]))
        diagnosis = operations.diagnose(self.src)
        self.assertTrue(diagnosis["ok"], diagnosis)
        self.assertIn(("AGE", "warning"), {(i["code"], i["severity"]) for i in diagnosis["issues"]})
        self.assertFalse(native.inspect_temp(self.src, max_age_hours=240)["warnings"])
        self.assertFalse(operations.diagnose(self.src, max_age_hours=240)["issues"])
        profile = dict(power="pu", voltage="pu", angle="deg", base_mva=100, j_end="injection")
        with self.assertRaisesRegex(Problem, "168 小时"):
            native.read_result(self.src, profile)
        with self.assertRaisesRegex(Problem, "168 小时"):
            native.read_raw(self.src)

    def zero_cross_bus_flow(self):
        cards = _cards()
        cards["LF.L0"] = cards["LF.L0"].replace("2,1,0,", "2,2,0,", 1)
        cards["LF.L2"] += "1,2,2,1,0,0.05,0,\n"
        cards["LF.LP2"] = "1,2,1,0,0,0,0,\n2,2,1,0,-0.1,0,0,\n"
        self.archive(cards)

    def test_archive_still_checks_for_zero_cross_bus_flow(self):
        self.zero_cross_bus_flow()
        result = operations.diagnose(self.src)
        self.assertFalse(result["ok"])
        self.assertIn(("ALL_ZERO", "error"), {(i["code"], i["severity"]) for i in result["issues"]})

    def test_bad_chronology_does_not_silence_independent_zero_check(self):
        self.zero_cross_bus_flow()
        (self.src / "LF.L1").touch()
        for age in (168, 240):
            with self.subTest(max_age_hours=age):
                result = operations.diagnose(self.src, max_age_hours=age)
                self.assertFalse(result["ok"])
                errors = {i["code"] for i in result["issues"] if i["severity"] == "error"}
                self.assertTrue({"AGE", "ALL_ZERO"} <= errors, errors)
        self.assertTrue(any("功率全部为零" in msg for msg in native.inspect_temp(self.src)["issues"]))

    def test_mixed_inputs_still_fail_and_age_must_be_valid(self):
        (self.src / "LF.L1").touch()
        for inspect in (native.inspect_temp, operations.diagnose):
            self.assertFalse(inspect(self.src, max_age_hours=240)["ok"])
            for age in (0, -1, 876001, True, float("inf")):
                with self.subTest(age=age), self.assertRaises(ValueError):
                    inspect(self.src, max_age_hours=age)

    def test_service_and_mcp_accept_archive_threshold(self):
        import asyncio
        from mcp_server import server
        from pfkit.service import Service
        svc = Service(self.src)
        app = server(self.src)
        for command in ("temp", "diagnose"):
            with self.subTest(command=command):
                self.assertFalse(svc.call(command, ".", options={"max_age_hours": 240})["stale"])
                _, result = asyncio.run(app.call_tool("psasp_" + command,
                                                      {"folder": ".", "max_age_hours": 240}))
                self.assertFalse(result["stale"])
                with self.assertRaises(Problem):
                    svc.call(command, ".", options={"max_age_hour": 240})

    def test_quoted_bus_with_comma_is_included_in_final_mismatch(self):
        cards = _cards()
        cards["LFCAL.LIS"] += "3,'北站,甲',2D-2,\n"
        self.archive(cards)
        state = native.inspect_temp(self.src, max_age_hours=240)
        self.assertFalse(state["ok"])
        self.assertEqual(state["trace"][-1]["bus"], "北站,甲")
        self.assertEqual(state["trace"][-1]["iteration"], 3)
        self.assertIn("末次失配", " ".join(state["issues"]))
        with self.assertRaisesRegex(Problem, "末次失配"):
            native.read_result(self.src, dict(power="pu", voltage="pu", angle="deg",
                                              base_mva=100, j_end="injection", max_age_hours=240))

    def test_corrupt_final_trace_cannot_reuse_prior_small_mismatch(self):
        for last in ("3,南站,NaN", "3,南站,****", "3,南站,", "3,南站", "3,,1D-6"):
            with self.subTest(line=last):
                cards = _cards()
                cards["LFCAL.LIS"] += last + "\n"
                self.archive(cards)
                result = operations.diagnose(self.src, max_age_hours=240)
                self.assertFalse(result["ok"])
                self.assertIn("SOLVER", {issue["code"] for issue in result["issues"]})
                with self.assertRaisesRegex(Problem, "LFCAL.LIS"):
                    native.read_result(self.src, dict(power="pu", voltage="pu", angle="deg",
                        base_mva=100, j_end="injection", require_trace=False, max_age_hours=240))

    def test_missing_voltage_file_does_not_hide_zero_branch_flows(self):
        self.zero_cross_bus_flow()
        (self.src / "LF.LP1").unlink()
        result = operations.diagnose(self.src, max_age_hours=240)
        errors = {m["code"] for m in result["issues"] if m["severity"] == "error"}
        self.assertTrue({"INCOMPLETE", "ALL_ZERO"} <= errors, errors)

    def test_only_shunts_do_not_establish_zero_cross_bus_flow(self):
        cards = _cards()
        cards["LF.L2"] = "1,2,2,1,0,0.05,0,\n"
        cards["LF.LP2"] = "2,2,1,0,-0.1,0,0,\n"
        self.archive(cards)
        result = operations.diagnose(self.src, max_age_hours=240)
        self.assertFalse(result["ok"])
        self.assertNotIn("ALL_ZERO", {m["code"] for m in result["issues"]})
        self.assertTrue(any("无在运跨母线支路" in m["detail"] for m in result["issues"]))
