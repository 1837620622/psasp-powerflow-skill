"""Data and launch boundaries only. None of these tests simulates an engine."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "skills" / "psasp-powerflow" / "scripts"))
from pfkit import bridges
from pfkit.common import Problem

CASE = """function mpc = grid
% No code in this input.
mpc.version = '2';
mpc.baseMVA = 1e2;
mpc.bus = [
  1 3 0 0 0 0 1 1 0 110 1 1.1 .9;
  2 1 20 5 0 0 1 1 0 110 1 1.1 .9;
];
mpc.gen = [
  1 12 0 25 -25 1 100 1 50 0;
  1 8 0 25 -25 1 100 1 50 0;
];
mpc.branch = [1 2 .01 .08 0 50 50 50 0 0 1 -360 360];
mpc.gencost = [2 0 0 2 1 0; 2 0 0 2 1 0];
"""


def feeder():
    return dict(source=dict(bus="S", kv=10, pu=1, hz=50, r1=.01, x1=.2, r0=.04, x0=.5),
                lines=[{"id": "L1", "from": "S", "to": "B", "km": 2, "r1": .2, "x1": .3,
                        "r0": .5, "x0": .9, "c1": 10, "c0": 5}],
                loads=[dict(id="D1", bus="B", kv=10, kw=150, kvar=40)])


class BridgeBoundaries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.out = self.work / "runs" / "new"
        self.out.mkdir(parents=True)
        self.case = self.work / "input.m"
        self.case.write_text(CASE, encoding="utf-8")

    def test_multigen_inputs_stay_separate(self):
        case = bridges._parse_m(CASE + "end\n")
        self.assertEqual(case["baseMVA"], 100)
        self.assertEqual([r[1] for r in case["gen"]], [12, 8])
        self.assertEqual(len(case["gencost"]), 2)

    def test_reject_executable_matpower_and_unsupported_data(self):
        for extra in ("return;", "system('date');", "mpc.bus(1,2) = 1;",
                      "mpc.bus = [1 2];", "mpc.baseMVA = 200;", "mpc.dcline = [0];",
                      "mpc.userfcn = [1];", "mpc.bus_name = {'A'};", "%{\nsystem('date')\n%}"):
            with self.subTest(extra=extra), self.assertRaises(Problem):
                bridges._parse_m(CASE + extra)

    def test_reject_bad_network_inputs(self):
        for before, after in (("1e2", "1e309"), ("1e2", "0"), ("1e2", "100*1"),
                              ("1e2", "NaN"), ("1e2", "Inf"), ("1e2", "s()"),
                              ("1 3 0", "1 2 0"), ("2 1 20", "1 1 20"),
                              ("1 2 .01", "1 3 .01"), ("1 2 .01", "1,,2 .01"),
                              ("8 0 25", "8 25"), ("1 12 0", "3 12 0"),
                              ("'2'", "'1'"), ("2 0 0 2", "2 0 0 3")):
            with self.subTest(change=after), self.assertRaises(Problem):
                bridges._parse_m(CASE.replace(before, after))

    def test_no_implicit_launch_or_replacement(self):
        with patch.dict(os.environ, {"PSASP_MATPOWER_EXE": "", "PSASP_MATPOWER_ROOT": ""}):
            entry = bridges.catalog()["matpower"]
            self.assertFalse(entry["configured"])
            self.assertFalse(entry["tested"])
            with self.assertRaisesRegex(Problem, "PSASP_MATPOWER_EXE"):
                bridges.run("matpower", self.case, self.out, {})
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(self.case.read_text(encoding="utf-8"), CASE)

    def test_bad_config_and_unknown_overrides(self):
        for exe in ("octave-cli", str(Path(sys.executable).resolve())):
            with self.subTest(exe=exe), patch.dict(
                os.environ, {"PSASP_MATPOWER_EXE": exe, "PSASP_MATPOWER_ROOT": str(self.work)}
            ), self.assertRaises(Problem):
                bridges.run("matpower", self.case, self.out, {})
        for opts in ({"exe": "matlab"}, {"script": "load"}, {"timeout": False},
                     {"timeout": -1}, {"timeout": 3601}, {"timeout": "2"}):
            with self.subTest(opts=opts), self.assertRaises(Problem):
                bridges.run("matpower", self.case, self.out, opts)
        with self.assertRaises(Problem):
            bridges.run("other", self.case, self.out, {})
        self.assertEqual(list(self.out.iterdir()), [])

    def test_reject_prior_outputs_and_foreign_scripts(self):
        dss = self.work / "model.dss"
        dss.write_text("Solve", encoding="ascii")
        with self.assertRaisesRegex(Problem, "json"):
            bridges.run("opendss", dss, self.out, {})
        old = self.out / "native-status.txt"
        old.write_text("prior job", encoding="ascii")
        with self.assertRaisesRegex(Problem, "空目录"):
            bridges.run("matpower", self.case, self.out, {})
        self.assertEqual(old.read_text(encoding="ascii"), "prior job")

    def test_dss_builds_only_fixed_statements(self):
        commands, nodes = bridges._dss_worker.prepare(feeder())
        self.assertEqual(nodes, {"s.1", "s.2", "s.3", "b.1", "b.2", "b.3"})
        self.assertEqual([s.split()[0] for s in commands], ["New", "Set", "New", "New", "Set"])
        self.assertIn("Set BaseFrequency=50", commands)
        self.assertNotIn("defaultbasefrequency", " ".join(commands).lower())

    def test_reject_command_injection_and_bad_fields(self):
        inp = self.work / "feeder.json"
        for section, field, value in (("lines", "id", "L\nSolve"), ("lines", "to", "B.1"),
                                      ("lines", "from", "C"), ("loads", "bus", "elsewhere"),
                                      ("loads", "id", "a;clear"), ("loads", "kw", "1.0"),
                                      ("loads", "kw", True), ("loads", "kw", -3),
                                      ("source", "pu", 0), ("source", "hz", 45),
                                      ("source", "bus", "x !"), ("source", "command", "Solve")):
            model = feeder()
            target = model[section] if section == "source" else model[section][0]
            target[field] = value
            inp.write_text(json.dumps(model), encoding="ascii")
            with self.subTest(field=field, value=value), self.assertRaises(Problem) as exc:
                bridges.run("opendss", inp, self.out, {})
            self.assertNotIn("Windows", str(exc.exception))
        self.assertEqual(list(self.out.iterdir()), [])

    def test_reject_duplicate_ids(self):
        model = feeder()
        model["lines"].append(dict(model["lines"][0], id="l1"))
        with self.assertRaisesRegex(ValueError, "重复"):
            bridges._dss_worker.prepare(model)


if __name__ == "__main__":
    unittest.main()
