"""Static output cards at a mocked process boundary. No executable runs here."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_native import _cards, _write
from pfkit import native, operations
from pfkit.common import load


class BatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "source"
        self.src.mkdir()
        for key, value in _cards().items():
            _write(self.src, key, value)
        plan = operations.batch(self.src, self.root / "plan", {"load_factors": [0.9, 0.8, 0.7]})
        self.profile = dict(power="pu", voltage="pu", angle="deg", j_end="injection", base_mva=100,
                            expected_input_hash=plan["input_hash"], require_trace=True)
        self.options = dict(plan=load(self.root / "plan/plan.json"), plan_hash=plan["plan_hash"])

    def batch(self, *fixtures, write_result=None):
        pending = iter(fixtures)

        def inject(*args, cwd, stdout, stderr, **kwargs):
            case = next(pending)
            if "raise" in case:
                raise case["raise"]
            for name, value in case.get("cards", {}).items():
                _write(cwd, name, value)
            if case.get("stale"):
                os.utime(cwd / "LFCAL.LIS", (1_000_000_000, 1_000_000_000))
            if case.get("source_changed"):
                _write(self.src, "LF.L6", _cards()["LF.L6"].replace("0.50", "0.48"))
            stdout.write(case.get("out", b""))
            stderr.write(case.get("err", b""))
            return SimpleNamespace(returncode=case.get("code", 0))

        dest = Path(tempfile.mkdtemp(dir=self.root))
        with patch.object(native, "_executable", return_value=Path(__file__)), \
                patch("pfkit.desktop._version", return_value="synthetic"), \
                patch.object(native.subprocess, "run", side_effect=inject) as launch, \
                patch.object(operations, "write_result", side_effect=write_result) as write:
            result = operations.batch(self.src, dest, self.options, self.profile)
        self.assertEqual(launch.call_count, len(fixtures))
        self.assertEqual(write.call_count, sum(c.get("success", False) for c in fixtures))
        return result

    @staticmethod
    def failed(message="潮流计算不收敛", **kwargs):
        return dict(cards={"LF.CAL": "0,0,\n", "LFCAL.LIS": message + "\n"}, **kwargs)

    def test_explicit_outcomes_do_not_mask_the_next_case(self):
        success = {k: v for k, v in _cards().items() if k in native.RESULTS}
        result = self.batch(self.failed(), self.failed("系统解列"), dict(cards=success, success=True))
        self.assertFalse(result["ok"])
        self.assertEqual(result["requested"], 3)
        self.assertEqual(result["completed"], 3)
        self.assertEqual(result["unexecuted"], [])
        self.assertEqual(result["status_counts"]["FAILED"], 0)
        self.assertEqual([r["status"] for r in result["rows"]],
                         ["NOT_CONVERGED", "ISLANDED", "CONVERGED"])
        for status in ("NOT_CONVERGED", "ISLANDED", "CONVERGED"):
            self.assertEqual(result["status_counts"][status], 1)

    def test_explicit_license_success_is_not_license_failure(self):
        cards = {k: v for k, v in _cards().items() if k in native.RESULTS}
        result = self.batch(dict(cards=cards, out=b"License check passed", success=True),
                            dict(cards=cards, out="授权成功".encode("gbk"), success=True),
                            dict(cards=cards, success=True))
        self.assertTrue(result["ok"])
        self.assertEqual(result["status_counts"]["CONVERGED"], 3)

    def test_unknown_failure_stops_even_after_explicit_outcome(self):
        result = self.batch(self.failed("Power flow did not converge"), self.failed("计算失败"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["status_counts"]["FAILED"], 1)
        self.assertEqual(result["status_counts"]["NOT_CONVERGED"], 1)
        self.assertEqual(result["unexecuted"], ["load-0.7"])

    def test_fatal_or_ambiguous_evidence_never_continues(self):
        cases = [
            {"raise": OSError("启动失败")},
            {"raise": subprocess.TimeoutExpired("synthetic", 1)},
            self.failed(code=1), self.failed(stale=True),
            self.failed(err=b"license denied"), self.failed(out=b"fatal error"),
            self.failed("没有解列"), self.failed("系统解列\n许可证失效"),
            self.failed("系统解列\n潮流计算不收敛"), self.failed("未知错误"),
            self.failed("1,不收敛,0.5"), self.failed(out=b"network islanded"),
            {"cards": {**self.failed()["cards"], "LF.CAL": "0,0,\n许可证过期\n"}},
            {"cards": {**self.failed()["cards"], "LF.CAL": "0,0,\n20010101,010101,\n"}},
            {"cards": {**self.failed()["cards"], "LF.CAL": "1,0,\n"}},
            {"cards": {**self.failed()["cards"], "LF.L6": "changed\n"}},
        ]
        for case in cases:
            with self.subTest(case=case):
                result = self.batch(case)
                self.assertFalse(result["ok"])
                self.assertEqual(result["status_counts"]["FAILED"], 1)
                self.assertEqual(result["completed"], 1)
                self.assertEqual(result["unexecuted"], ["load-0.8", "load-0.7"])

    def test_conflicting_logs_cannot_validate_a_success_flag(self):
        cards = {k: v for k, v in _cards().items() if k in native.RESULTS}
        for stream, message in (("out", "控制台提示：潮流计算未收敛，请核查"),
                                ("err", "Solver: did not converge after 30 iterations"),
                                ("out", "PSASP_LICENSE_EXPIRED"),
                                ("out", "status: network islanded during load flow")):
            with self.subTest(stream=stream, message=message):
                result = self.batch(dict(cards=cards, **{stream: message.encode("gbk")}))
                self.assertEqual(result["rows"][0]["status"], "FAILED")
                self.assertEqual(result["unexecuted"], ["load-0.8", "load-0.7"])

    def test_conflicting_card_evidence_is_never_imported(self):
        for name, message in (("LF.CAL", "潮流计算不收敛"),
                              ("LFCAL.LIS", "许可证失效"),
                              ("LFREPORT.LIS", "PSASP_LICENSE_EXPIRED"),
                              ("LFREPORT.LIS", "运行报告：系统解列，请检查")):
            with self.subTest(name=name, message=message):
                _write(self.src, name, _cards().get(name, "") + message + "\n")
                self.assertFalse(native.inspect_temp(self.src)["ok"])
                with self.assertRaises(ValueError):
                    native.read_result(self.src, self.profile)
            if name in _cards():
                _write(self.src, name, _cards()[name])
            else:
                (self.src / name).unlink()

    def test_explicit_success_and_failed_report_are_ambiguous(self):
        for extra in ("潮流计算收敛", "Power flow converged", "PSASP_LICENSE_EXPIRED"):
            with self.subTest(extra=extra):
                result = self.batch(self.failed("潮流计算不收敛\n" + extra))
                self.assertEqual(result["rows"][0]["status"], "FAILED")

    def test_changed_source_does_not_publish_successful_case(self):
        cards = {k: v for k, v in _cards().items() if k in native.RESULTS}
        result = self.batch(dict(cards=cards, source_changed=True))
        self.assertEqual(result["rows"][0]["status"], "FAILED")
        self.assertNotIn("loss_mw", result["rows"][0])

    def test_changed_source_stops_immediately(self):
        result = self.batch(self.failed(source_changed=True))
        self.assertEqual(result["rows"][0]["status"], "FAILED")
        self.assertIn("原始输入", result["rows"][0]["detail"])
        self.assertEqual(result["unexecuted"], ["load-0.8", "load-0.7"])

    def test_unknown_exception_keeps_partial_summary_and_stops(self):
        result = self.batch(self.failed(), {"raise": RuntimeError("读取原生日志失败")})
        self.assertFalse(result["ok"])
        self.assertEqual(result["completed"], 2)
        self.assertEqual(result["status_counts"]["NOT_CONVERGED"], 1)
        self.assertEqual(result["status_counts"]["FAILED"], 1)
        self.assertEqual(result["rows"][1]["error_type"], "RuntimeError")
        self.assertIn("读取原生日志失败", result["rows"][1]["detail"])
        self.assertEqual(result["unexecuted"], ["load-0.7"])

    def test_operator_interrupt_is_not_a_failed_solver_case(self):
        with self.assertRaises(KeyboardInterrupt):
            self.batch({"raise": KeyboardInterrupt()})

    def test_input_change_during_staging_stops_before_any_launch(self):
        stage_patch = native.stage_patch

        def staged(*args):
            receipt = stage_patch(*args)
            _write(self.src, "LF.L6", _cards()["LF.L6"].replace("0.50", "0.48"))
            return receipt

        with patch.object(native, "stage_patch", side_effect=staged):
            result = self.batch()
        self.assertEqual(result["status_counts"]["FAILED"], 1)
        self.assertIn("原始输入", result["rows"][0]["detail"])
        self.assertEqual(result["unexecuted"], ["load-0.8", "load-0.7"])

    def test_change_during_last_export_invalidates_case(self):
        def export(folder, result):
            if folder.name == "case-003":
                _write(self.src, "LF.L6", _cards()["LF.L6"].replace("0.50", "0.48"))

        cards = {k: v for k, v in _cards().items() if k in native.RESULTS}
        result = self.batch(*[dict(cards=cards, success=True)] * 3, write_result=export)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status_counts"]["CONVERGED"], 2)
        self.assertEqual(result["status_counts"]["FAILED"], 1)
        self.assertEqual(result["rows"][-1]["status"], "FAILED")
        self.assertNotIn("loss_mw", result["rows"][-1])
        self.assertIn("原始输入", result["rows"][-1]["detail"])
