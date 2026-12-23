"""Analytic checks and integration through the same service used by the CLI."""
from __future__ import annotations

import copy
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
SKILL = PROJECT / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit import ac, audit, studies
from pfkit.common import Problem, cell, inside, load, save, verify
from pfkit.service import ASSETS, Service


def two_bus():
    return dict(base_mva=100,
                buses=[dict(id="A", type="SLACK", kv=220), dict(id="B", kv=220, pd=100)],
                branches=[{"id": "AB", "from": "A", "to": "B", "x": .1}])


class Physics(unittest.TestCase):
    def setUp(self):
        self.ring = load(ASSETS / "ring.json")

    def test_analytic_two_bus_high_voltage_solution(self):
        out = ac.solve(two_bus())
        v = complex((1+math.sqrt(1-4*.1**2))/2, -.1)
        b = out["buses"][1]
        self.assertAlmostEqual(b["vm"], abs(v), places=9)
        self.assertAlmostEqual(b["deg"], math.degrees(math.atan2(v.imag, v.real)), places=8)
        self.assertAlmostEqual(out["branches"][0]["pi"], 100., places=7)
        self.assertLess(out["summary"]["max_mismatch_pu"], 1e-9)

    def test_ring_and_purity(self):
        initial = copy.deepcopy(self.ring)
        r = ac.solve(self.ring)
        self.assertEqual(initial, self.ring)
        self.assertAlmostEqual(r["summary"]["loss_mw"], .86106858674, places=8)
        self.assertEqual(len(r["buses"]), 7)
        self.assertTrue(r["buses"][-1]["virtual"])
        self.assertEqual(len(r["branches"]), 8)
        self.assertLess(abs(r["summary"]["residual_mw"]), 1e-8)
        self.assertLess(r["branches"][1]["pi"], 0)

    def test_zero_arm_and_nonunity_tap(self):
        t = self.ring["three_winding"][0]
        t.update(hm=[0, .1], hl=[0, .2], ml=[0, .1])
        self.assertEqual(len(ac.solve(self.ring)["buses"]), 6)
        t.update(taps=[1, 1.05, 1])
        with self.assertRaises(Problem):
            ac.solve(self.ring)

    def test_pv_limit_and_thermal_overload(self):
        self.ring["buses"][2].update(qmax=0, qmin=0)
        self.ring["branches"][0].update(rate=1)
        r = ac.solve(self.ring)
        self.assertEqual(r["buses"][2]["type"], "PQ")
        self.assertAlmostEqual(r["buses"][2]["qg"], 0, places=6)
        self.assertEqual(r["q_limits"][0]["bus"], "C")
        self.assertTrue(r["warnings"])

    def test_phase_and_tap_at_no_load(self):
        d = two_bus()
        d["buses"][1]["pd"] = 0
        d["branches"][0].update(shift=8, tap=1.04)
        b = ac.solve(d)["buses"][1]
        self.assertAlmostEqual(b["vm"], 1/1.04)
        self.assertAlmostEqual(b["deg"], -8)

    def test_nonconvergence_and_invalid_input(self):
        with self.assertRaises(Problem):
            ac.solve(self.ring, max_iter=1)
        for f, value in [("enabled", False), ("enabled", "0"), ("x", 0), ("r", -1),
                         ("x", float("nan")), ("to", "A"), ("from", "X"), ("tap", 0)]:
            with self.subTest(f=f, value=value), self.assertRaises(Problem):
                d = two_bus()
                d["branches"][0][f] = value
                ac.solve(d)

    def test_n1_and_combined_outage(self):
        rows = ac.scenarios(self.ring, [.8, 1, 1.1], [["L1", "L3"]], True)
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[3]["status"], "ISLAND")
        self.assertEqual(rows[-1]["case"], "out T2")
        self.assertEqual(rows[-1]["status"], "ISLAND")

    def test_positive_sequence_fault(self):
        d = two_bus()
        d["buses"][1]["pd"] = 0
        b = studies.fault(d, {"sources": {"A": [0, .2]}})["rows"][1]
        self.assertAlmostEqual(b["xth_pu"], .3)
        self.assertAlmostEqual(b["ik_ka"], 100/(.3*math.sqrt(3)*220))
        with self.assertRaises(Problem):
            studies.fault(self.ring, {"sources": {"A": [0, .2]}})

    def test_regulation(self):
        r = studies.regulation(self.ring, dict(controls=[dict(id="T1", field="tap", values=[1, 1.02]),
                                                       dict(id="E", field="bs", values=[0, 6, 12])]))
        self.assertEqual(len(r["rows"]), 6)
        self.assertTrue(r["best"]["converged"])
        with self.assertRaises(Problem):
            studies.regulation(self.ring, dict(controls=[dict(id="B", field="vm", values=[1])]))

    def test_stability_event_and_steady_state(self):
        opts = dict(H=4, pm=.8, pre=1.4, fault=1.4, post=1.4, clear_s=.077, dt_s=.01, end_s=1)
        r = studies.stability(opts)
        self.assertAlmostEqual(r["peak_abs_deg"], math.degrees(math.asin(.8/1.4)))
        self.assertIn(.077, [x["time_s"] for x in r["rows"]])
        self.assertAlmostEqual(r["rows"][-1]["time_s"], 1)

    def test_impedance(self):
        z = studies.impedance(dict(base_mva=100, base_kv=110, x_ohm=12.1))["rows"][0]
        self.assertAlmostEqual(z["x"], .1)


class LocalService(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "路径 with space"
        self.app = Service(self.root)

    def test_output_and_seal(self):
        a = self.app.call("demo")
        self.assertEqual(a["view"]["arrows"], 8)
        run = self.root / a["run"]
        self.assertTrue(verify(run)["ok"])
        self.assertTrue((run / "results.xlsx").is_file())
        self.assertEqual(self.app.call("diff", a["run"], other=a["run"])["changed"], 0)
        (run / "result.json").write_text("{}", encoding="utf-8")
        self.assertFalse(verify(run)["ok"])
        with self.assertRaises(Problem):
            self.app.call("diff", a["run"], other=a["run"])

    def test_zero_voltage_and_excluded_star(self):
        import csv
        r = self.app.call("demo")["run"]
        mapping = load(ASSETS / "options" / "audit-csv.json")
        self.assertEqual(self.app.call("audit", r, other=r+"/buses.csv", options=mapping)["status"],
                         "MATCH")
        with (self.root/r/"buses.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        rows[1]["vm"] = "0"
        for raw, expected in [("", "PARTIAL_ZERO"), ("0", "MISMATCH")]:
            rows[-1]["kv"] = raw
            with (self.root/"export.csv").open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            check = self.app.call("audit", r, other="export.csv", options=mapping)
            self.assertEqual(check["status"], expected)
            self.assertEqual(check["expected"], 20)
            self.assertEqual(check["issues"][0]["id"], "B")
            self.assertEqual(check["issues"][0]["row"], 3)

    def test_paths_and_formula_safety(self):
        for name in ["../x", "/etc", r"..\x", "c:/foo", "a:stream"]:
            with self.assertRaises(Problem):
                inside(self.root, name, existing=False)
        self.assertEqual(cell(" =2+2"), "' =2+2")
        self.assertEqual(cell(-2), -2)
        save(self.root / "false.json", dict(x=True))
        (self.root / "dup.json").write_text('{"x":1,"x":2}')
        with self.assertRaises(Problem):
            load(self.root / "dup.json")

    def test_outside_link(self):
        dest = self.root / "link"
        try:
            dest.symlink_to(self.base, target_is_directory=True)
        except OSError:
            self.skipTest("Symbolic links unavailable")
        with self.assertRaises(Problem):
            self.app.call("scan", "link")

    def test_database_candidate_offline(self):
        schema = load(audit.SCHEMA)["cdb_bus"]
        rec = bytearray(schema["bytes"])
        rec[0] = 1
        pos = schema["fields"]["Bus_Name"][0]
        rec[pos:pos+4] = "测试".encode("gb18030")
        struct.pack_into("<d", rec, schema["fields"]["Base_kV"][0], 220)
        path = self.root / "cdb_bus.MYD"
        path.write_bytes(rec)
        out = self.app.call("database", ".")
        self.assertEqual(out["counts"]["cdb_bus"]["rows"], 1)
        self.assertEqual(path.read_bytes(), rec)
        path.write_bytes(b"invalid")
        with self.assertRaises(Problem):
            self.app.call("database", ".")

    def test_static_matpower(self):
        src = self.root / "two.m"
        lines = """mpc.version = '2';
mpc.baseMVA = 100;
mpc.bus = [1 3 0 0 0 0 1 1 0 220 1 1.1 .9;
2 1 100 0 0 0 1 1 0 220 1 1.1 .9;];
mpc.gen = [1 0 0 999 -999 1 100 1 1000 0;];
mpc.branch = [1 2 0 .1 0 0 0 0 0 0 1 -360 360;];"""
        src.write_text(lines)
        out = self.app.call("matpower", "two.m")
        self.assertAlmostEqual(out["summary"]["min_vm"], ac.solve(two_bus())["summary"]["min_vm"])
        src.write_text(lines + "\nmpc.bus(2,3)=200;")
        with self.assertRaises(Problem):
            self.app.call("matpower", "two.m")

    def test_install_to_isolated_home(self):
        fake = self.base / "home"
        env = dict(os.environ, HOME=str(fake), USERPROFILE=str(fake), PYTHONUTF8="1")
        cmd = [sys.executable, str(PROJECT / "install.py"), "--client", "both"]
        for suffix, code in [([], 0), ([], 1), (["--upgrade"], 0)]:
            r = subprocess.run(cmd + suffix, env=env, capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, code, r.stderr)
        for folder in [".agents", ".claude"]:
            self.assertTrue((fake/folder/"skills"/"psasp-powerflow"/"SKILL.md").is_file())
            self.assertEqual(len(list((fake/folder/"psasp-backups").iterdir())), 1)
