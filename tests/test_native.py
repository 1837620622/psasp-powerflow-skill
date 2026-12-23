"""Contract cases use synthetic Temp data and a mocked solver, never vendor binaries."""
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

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
        self.exe = self.base / "WMLFRTMsg.exe"
        self.exe.write_bytes(b"synthetic placeholder, not executable")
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

    def test_isolated_process_contract(self):
        (self.src / "rogue.dll").write_bytes(b"x")
        (self.src / "LF.LP1").write_bytes(b"garbage")
        (self.src / "LF.CAL").write_bytes(b"0,0,\n")

        def fake(args, cwd, **kw):
            self.assertEqual(args, [str(self.exe)])
            self.assertFalse(kw["shell"])
            self.assertNotEqual(self.src, cwd)
            self.assertTrue({p.name for p in cwd.iterdir()} <=
                            native.INPUTS | {"stderr.log", "stdout.log"})
            for name, s in _cards().items():
                if name in native.RESULTS:
                    _write(cwd, name, s)
            return subprocess.CompletedProcess(args, 0)

        with patch.object(native, "_executable", return_value=self.exe), \
                patch.object(native.subprocess, "run", side_effect=fake):
            r = native.run_native(self.src, self.dest, self.p)
        self.assertEqual(r["source"], "psasp-native")
        self.assertTrue(json.loads((self.dest / "native-run.json").read_text())["ok"])
        self.assertEqual((self.src / "LF.LP1").read_bytes(), b"garbage")

    def test_process_failed_closed(self):
        for i, effect in enumerate((subprocess.TimeoutExpired("dummy", timeout=1),
                                    lambda *a, **kw: subprocess.CompletedProcess([], 0),
                                    lambda *a, **kw: subprocess.CompletedProcess([], 1))):
            dst = self.base / str(i)
            with patch.object(native, "_executable", return_value=self.exe), \
                    patch.object(native.subprocess, "run", side_effect=effect), \
                    self.assertRaises(Problem):
                native.run_native(self.src, dst, self.p, timeout=1)
            self.assertFalse(json.loads((dst / "native-run.json").read_text())["ok"])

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
