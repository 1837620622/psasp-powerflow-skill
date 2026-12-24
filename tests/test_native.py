"""Static parsing fixtures only. Never launch a substitute engine."""
from datetime import datetime, timedelta
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import native
from pfkit.common import Problem


def _cards():
    return {
        "LF.L0": "2,1,0,0,1,1,0,0,0,0,0,\n100,1.1,0.9,1D-4,1,30,\n3,'冬季,方式',\n",
        "LF.L1": "'北站,甲'   ,220.0,\n'南站',220.0,\n",
        "LF.L2": "1,1,2,1,0.01,0.035,0.005,0,0,0,0,0,0,0.5,\n",
        "LF.L5": "1,1,0,0.510,0.08,1.02,0,\n",
        "LF.L6": "1,2,1,0,0.50,0.12,1.00,0,\n",
        "LF.CAL": " 1, 0,\n",
        "LFCAL.LIS": "1,北站,2.0E-2\n2,南站,7.0D-5\n",
        "LF.LP1": "1,1.02,0,\n2,0.998,-1.5,\n",
        "LF.LP2": "1,2,1,0.51,0.08,-0.50,-0.12,0.0,0.0,'北南',\n",
        "LF.LP5": "1,.51,0.08,\n",
        "LF.LP6": "2,1,.50,0.12,\n",
    }


def _write(folder, name, value):
    (folder / name).write_bytes(value.replace("\n", "\r\n").encode("gb18030"))


class TestNative(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "Temp"
        self.src.mkdir()
        self.dest = self.base / "run"
        for k, v in _cards().items():
            _write(self.src, k, v)
        self.p = dict(voltage="pu", angle="deg", power="pu", j_end="injection",
                      base_mva=100, expected_case="冬季,方式", require_trace=True)

    def read(self, **extra):
        return native.read_result(self.src, {**self.p, **extra})

    def set_cards(self, cards):
        for k, v in cards.items():
            _write(self.src, k, v)
        for p in self.src.iterdir():
            if p.name in native.RESULTS:
                p.touch()

    def test_report_trace_and_leading_result_time(self):
        (self.src / "LFCAL.LIS").unlink()
        now = datetime.now()
        header = now.strftime("0,'LF Result File Created on %Y%m%d at %H:%M:%S',\n")
        self.set_cards({"LF.CAL": now.strftime("1,0,\n%Y%m%d,%H%M%S,\n"),
                        "LF.LP1": header + _cards()["LF.LP1"],
                        "LFREPORT.LIS": " T BUS. MAX(DVR,DVI)\n --- ---- ---\n"
                                        "0 北站 0.02\n1 南 站 7D-5\n-------\nSlack Bus P Q\n"})
        state = native.inspect_temp(self.src)
        self.assertTrue(state["ok"], state)
        self.assertEqual(state["trace_source"], "LFREPORT.LIS")
        self.assertEqual(state["trace"][-1]["bus"], "南 站")
        self.assertEqual(len(self.read()["buses"]), 2)
        self.assertEqual(len(native.read_raw(self.src)["buses"]), 2)
        later = (now + timedelta(minutes=6)).strftime("1,0,\n%Y%m%d,%H%M%S,\n")
        self.set_cards({"LF.CAL": later})
        with self.assertRaisesRegex(Problem, "作业时间"):
            self.read()

    def test_report_conflicts_partial_and_stale(self):
        report = " T BUS. MAX(DVR,DVI)\n--- ---- ----\n0 北站 1D-6\n--------\n"
        self.set_cards({"LFREPORT.LIS": report})
        self.assertFalse(native.inspect_temp(self.src)["ok"])
        (self.src / "LFCAL.LIS").unlink()
        for text in (report + report, report.split("--------")[0], report.replace("1D-6", "NaN"),
                     report.replace("1D-6", "0.3"), report.replace("0 北站", "2 北站"),
                     report.replace("--------", "2 南站 0.0\n--------")):
            with self.subTest(text=text):
                self.set_cards({"LFREPORT.LIS": text})
                self.assertFalse(native.inspect_temp(self.src)["ok"])
                with self.assertRaises(Problem):
                    self.read()
        self.set_cards({"LFREPORT.LIS": report})
        stamp = (self.src / "LF.L1").stat().st_mtime - 10
        os.utime(self.src / "LFREPORT.LIS", (stamp, stamp))
        self.assertFalse(native.inspect_temp(self.src)["ok"])

    def test_result_time_never_hides_a_bus(self):
        stamp = datetime.now().strftime("0,'LF Result File Created on %Y%m%d at %H:%M:%S',\n")
        for card in (stamp + _cards()["LF.LP1"], "0,'任意文本',\n" + _cards()["LF.LP1"],
                     _cards()["LF.LP1"] + stamp):
            self.set_cards({"LF.LP1": card})
            with self.assertRaises(Problem):
                self.read()

    def test_nominal_and_evidence(self):
        s = native.inspect_temp(self.src)
        self.assertTrue(s["ok"], s)
        r = self.read(expected_input_hash=s["input_hash"])
        self.assertEqual(r["source"], "psasp-import")
        self.assertEqual(r["buses"][0]["name"], "北站,甲")
        self.assertEqual(r["buses"][0]["pg"], 51)
        self.assertEqual(r["buses"][1]["qd"], 12)
        self.assertAlmostEqual(r["buses"][1]["kv"], 219.56)
        self.assertAlmostEqual(r["summary"]["loss_mw"], 1)
        self.assertAlmostEqual(r["summary"]["max_mismatch_pu"], 0.00007)
        self.assertAlmostEqual(r["branches"][0]["load_pct"],
                               100 * math.hypot(50, 12) / math.sqrt(3) / 219.56 / .5)
        self.assertIsNone(r["summary"]["residual_mw"])

    def test_case_or_units_mismatch(self):
        for updates in ({"expected_case": "春季"}, {"expected_input_hash": "wrong"},
                        {"power": "auto"}, {"voltage": "kV"}, {"base_mva": 50},
                        {"scale": 10}, {"angle": "auto"}):
            with self.subTest(updates=updates), self.assertRaises(Problem):
                self.read(**updates)

    def test_units_and_conventions(self):
        self.set_cards({"LF.LP1": "1,224.4,0,\n2,219.56,-0.1,\n",
                        "LF.LP2": "1,2,1,51,8,50,12,\n",
                        "LF.LP5": "1,51,8,\n", "LF.LP6": "2,1,50,12,\n"})
        r = self.read(voltage="kV", angle="rad", power="MW", j_end="through")
        self.assertAlmostEqual(r["buses"][1]["deg"], -math.degrees(.1))
        self.assertEqual(r["branches"][0]["pj"], -50)
        self.assertEqual(r["summary"]["loss_mw"], 1)

    def test_zero_failures_and_missing_results(self):
        tests = [
            ("LF.CAL", "0,0,\n"), ("LF.CAL", ""), ("LF.CAL", "1,1,\n"),
            ("LFCAL.LIS", "潮流计算不收敛\n"), ("LFCAL.LIS", "3,南站,0.01\n"),
            ("LF.LP1", "1,0,0,\n2,0,0,\n"), ("LF.LP1", "1,1,0,\n1,1,0,\n"),
            ("LF.LP2", "1,2,1,0,0,0,0,\n"), ("LF.LP2", "1,2,1,0.5,0.1,-0.8,0,\n"),
            ("LF.LP2", "1,2,1,NaN,0,0,0,\n"), ("LF.LP2", "2,1,1,1,0,-1,0,\n"),
            ("LF.LP2", _cards()["LF.LP2"] * 2), ("LF.LP3", "1,2,1,1,0,-1,0,\n"),
            ("LF.L0", "header\n"), ("LF.LP6", "3,1,1.5,0,\n"),
            ("LF.LP5", _cards()["LF.LP5"] * 2), ("LF.LP6", _cards()["LF.LP6"] * 2),
            ("LF.NL4", "unsupported DC block\n"),
        ]
        for k, v in tests:
            with self.subTest(filename=k, value=v):
                self.set_cards({k: v})
                with self.assertRaises(ValueError):
                    self.read()
                (self.src / k).unlink()
                self.set_cards(_cards())

    def test_cross_bus_guard_is_shared_by_both_readers(self):
        for line, power, error in (
                (_cards()["LF.L2"], "1,2,1,0,0,0,0,\n", "跨节点支路功率全部为零"),
                ("1,1,1,1,0.01,0.035,0.005,0,0,0,0,0,0,0.5,\n",
                 "1,1,1,0.01,0.1,0,0,\n", "无在运跨母线支路")):
            self.set_cards({"LF.L2": line, "LF.LP2": power})
            for reader in (self.read, lambda: native.read_raw(self.src)):
                with self.subTest(line=line, reader=reader), self.assertRaisesRegex(Problem, error):
                    reader()

    def test_negative_star_and_shunt(self):
        self.set_cards({"LF.L0": _cards()["LF.L0"].replace("2,1,0,", "2,2,1,", 1),
                        "LF.L2": _cards()["LF.L2"] + "1,2,2,1,0,0.05,0,\n",
                        "LF.LP2": _cards()["LF.LP2"] + "2,2,1,0,-0.1,0,0,\n",
                        "LF.L3": "1,1,-1,1,0.01,0.08,1,\n",
                        "LF.LP3": "1,-1,1,0.2,0,-0.19,0,\n",
                        "LF.LP1": _cards()["LF.LP1"] + "-1,1.03,-1,\n"})
        r = self.read()
        self.assertTrue(r["buses"][-1]["virtual"])
        self.assertIsNone(r["buses"][-1]["kv"])
        self.assertEqual(r["branches"][-1]["kind"], "3W")
        self.assertEqual(len(r["shunts"]), 1)
        self.assertAlmostEqual(r["summary"]["loss_mw"], 2)

    def test_stale_and_archive(self):
        old = time.time() - 8 * 86400
        os.utime(self.src / "LF.LP2", (old, old))
        self.assertFalse(native.inspect_temp(self.src)["ok"])
        with self.assertRaisesRegex(Problem, "旧结果"):
            self.read()
        for p in self.src.iterdir():
            os.utime(p, (old, old))
        with self.assertRaisesRegex(Problem, "小时"):
            self.read()
        self.assertTrue(self.read(max_age_hours=250)["converged"])

    def test_patch_and_reverse(self):
        p = dict(file="LF.L6", row=1, field="pl", expected="0.50", value="0.45")
        source = (self.src / "LF.L6").read_bytes()
        x = native.stage_patch(self.src, self.dest, [p])
        self.assertNotEqual(x["before_hash"], x["after_hash"])
        self.assertEqual((self.src / "LF.L6").read_bytes(), source)
        self.assertEqual((self.dest / "inputs/LF.L6").read_bytes(), source.replace(b"0.50", b"0.45"))
        self.assertFalse((self.dest / "inputs/LF.LP1").exists())
        y = native.stage_patch(self.dest / "inputs", self.base / "undo", x["reverse"])
        self.assertEqual(x["before_hash"], y["after_hash"])
        with self.assertRaises(Problem):
            native.stage_patch(self.src, self.dest, [p])

    def test_patch_mismatch(self):
        p = dict(file="LF.L6", row=1, field="pl", expected="0.50", value=".48")
        for update in (dict(file="../LF.L6"), dict(field="name"), dict(row=0),
                       dict(value="1,2"), dict(expected=0.51), dict(value="NaN")):
            with self.subTest(update=update), self.assertRaises(Problem):
                native.stage_patch(self.src, self.dest, [{**p, **update}])
        with self.assertRaises(Problem):
            native.stage_patch(self.src, self.dest, [p, p])
        self.assertFalse(self.dest.exists())

    def test_reject_symlink(self):
        path = self.src / "LF.LP1"
        path.unlink()
        try:
            path.symlink_to(self.src / "LF.LP2")
        except OSError:
            self.skipTest("Symlink unavailable")
        self.assertFalse(native.inspect_temp(self.src)["ok"])
        with self.assertRaises(Problem):
            self.read()


if __name__ == "__main__":
    unittest.main()
