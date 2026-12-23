"""Static record and validation contracts, without any running application."""
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "skills" /
                    "psasp-powerflow" / "scripts"))
from pfkit import dynamics
from pfkit.common import Problem


class DynamicsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "out"
        self.dest.mkdir()
        self.src = self.root / "job"
        self.src.mkdir()
        self.clock = datetime.now().strftime("%Y%m%d,%H%M%S")
        self.sst = dict(confirmed=True, success_code=1, eigenvalue_unit="1/s")

    def fields(self, kind="sst"):
        if kind == "sst":
            cal = f"1,\n{self.clock},\n2,1,0,0,0,0,0,0,0,\n3,0,\n"
            (self.src / "sst.cal").write_text(cal)
            (self.src / "SST.EG1").write_text("1,.2,1,.3,\n2,-1D-2,1,.6,\n3,0,0,0,\n")
        else:
            cal = f"1,\n{self.clock},\n0,0,\n2,1,0,0,0,0,0,\n0,0,0,\n"
            (self.src / "ST.CAL").write_text(cal)
            (self.src / "STANA.DAT").write_bytes(
                "0,1,'甲','乙',2.0,1,.97,2,1,\n".encode("gb18030"))

    def read(self, **values):
        return dynamics.inspect(self.src, self.dest, values)

    def test_inventory_then_selected_export(self):
        self.fields()
        report = self.read()
        self.assertFalse(report["exported"])
        self.assertNotIn("low_damping", report)
        self.assertFalse(list(self.dest.iterdir()))
        with self.assertRaises(Problem):
            self.read(**self.sst, expected_snapshot="wrong")
        result = self.read(**self.sst, expected_snapshot=report["snapshot"])
        self.assertFalse(result["runtime_verified"])
        self.assertEqual(result["positive_real"]["first_modes"], [1])
        self.assertEqual(result["low_damping"]["first_modes"], [2])
        self.assertEqual(result["records"], 3)
        self.assertTrue((self.dest / result["csv"]).exists())
        with self.assertRaises(FileExistsError):
            self.read(**self.sst)

    def test_local_confirmation(self):
        self.fields()
        for change in ({"success_code": 0}, {"confirmed": 1}, {"success_code": True},
                       {"min_damping_ratio": 5}, {"eigenvalue_unit": "Hz"}):
            with self.subTest(change=change), self.assertRaises(Problem):
                self.read(**{**self.sst, **change})
        self.assertFalse(list(self.dest.iterdir()))

    def test_mix_or_unknown_format(self):
        self.fields("st")
        self.fields()
        with self.assertRaises(Problem):
            self.read()
        result = self.read(kind="st", confirmed=True, success_code=1)
        self.assertEqual(result["st_status_raw"], ["0", "0", "0"])
        self.assertNotIn("stable", result)
        self.assertIn("甲", (self.dest / result["csv"]).read_text(encoding="utf-8-sig"))

    def test_record_shape(self):
        self.fields()
        for row in ("1,2,3", "1,2,3,4,5", "1,NaN,3,4", "1,2,3,4\n1,5,6,7", "1,2,3,\0"):
            (self.src / "SST.EG1").write_text(row)
            with self.subTest(row=row), self.assertRaises(Problem):
                self.read(**self.sst)
        self.assertFalse(list(self.dest.iterdir()))

    def test_time_order(self):
        self.fields()
        (self.src / "ST.S1").write_text("input")
        os.utime(self.src / "ST.S1", (2**31, 2**31))
        with self.assertRaisesRegex(Problem, "早于"):
            self.read(**self.sst)
        (self.src / "ST.S1").unlink()
        os.utime(self.src / "SST.EG1", (1, 1))
        with self.assertRaisesRegex(Problem, "时效"):
            self.read(**self.sst)

    def test_missing_and_bad_header(self):
        self.fields("st")
        (self.src / "ST.CAL").write_text("1\n")
        with self.assertRaises(Problem):
            self.read()
        (self.src / "ST.CAL").unlink()
        with self.assertRaises(Problem):
            self.read()


if __name__ == "__main__":
    unittest.main()
