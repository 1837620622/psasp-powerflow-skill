"""Service-level file regression tests. No programs, GUI sessions or solvers are run."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "skills" /
                    "psasp-powerflow" / "scripts"))
sys.path.append(str(Path(__file__).resolve().parent))
from pfkit.common import Problem, fingerprint, load, save
from pfkit.service import Service
from test_native import _cards, _write


class TestOperations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = self.root / "Temp"
        self.job.mkdir()
        for name, body in _cards().items():
            _write(self.job, name, body)
        self.call = Service(self.root).call
        self.input_hash = self.call("temp", "Temp")["input_hash"]
        self.profile = dict(base_mva=100, power="pu", voltage="pu", angle="deg",
                            j_end="injection", expected_input_hash=self.input_hash,
                            expected_case="冬季,方式", require_trace=True)
        save(self.root / "units.json", self.profile)
        self.change = dict(file="LF.L6", row=1, field="pl", expected="0.50", value="0.45")

    def checked(self, receipt):
        self.assertTrue(self.call("verify", receipt["run"])["ok"])
        return self.root / receipt["run"]

    def test_temp_detect_and_route_only_read(self):
        state = self.call("temp", "Temp")
        self.assertTrue(state["ok"])
        self.assertEqual(state["file_count"], len(_cards()))
        self.assertEqual(state["case"]["case_name"], "冬季,方式")
        info = self.call("detect", "Temp")
        self.assertEqual(info["input_hash"], self.input_hash)
        self.assertTrue(info["read_only"])
        self.assertFalse(info["runtime_verified"])
        self.assertTrue(self.call("scan", "Temp")["artifacts"])
        route = self.call("route", "Temp")
        self.assertEqual(route["application"], "psasp")
        self.assertEqual(route["next_action"], "diagnose")
        self.assertFalse(route["execution"])
        (self.job / "other.pwb").touch()
        ambiguous = self.call("route", "Temp", options={"task": "solve"})
        self.assertIsNone(ambiguous["application"])
        self.assertIsNone(ambiguous["next_action"])
        self.assertFalse(ambiguous["execution"])
        self.assertFalse((self.root / "runs").exists())

    def test_diagnosis_of_complete_job(self):
        result = self.call("diagnose", "Temp")
        self.checked(result)
        self.assertTrue(result["ok"], result["issues"])
        self.assertFalse(result["verified_simulation"])
        self.assertEqual(result["components"], [[1, 2]])
        self.assertEqual(result["trace"][-1]["mismatch_pu"], .00007)

    def test_diagnosis_separates_failure_age_and_missing_records(self):
        _write(self.job, "LF.CAL", "0,1,\n")
        (self.job / "LF.LP2").unlink()
        os.utime(self.job / "LF.LP1", (1, 1))
        report = self.call("diagnose", "Temp")
        self.assertFalse(report["ok"])
        self.assertTrue({"AGE", "INCOMPLETE", "SOLVER"} <= {i["code"] for i in report["issues"]})
        self.assertTrue((self.checked(report) / "issues.csv").is_file())

    def test_disconnected_and_zero_impedance_evidence(self):
        _write(self.job, "LF.L2", "0,1,2,1,.01,.035,\n")
        off = self.call("diagnose", "Temp")
        self.assertEqual(sorted(off["isolated"]), [1, 2])
        self.assertIn("ISLAND", {i["code"] for i in off["issues"]})
        _write(self.job, "LF.L2", "1,1,2,1,0,0,\n")
        short = self.call("diagnose", "Temp")
        self.assertEqual(short["zero_impedance"], [[2, 1, 2, 1]])

    def test_zero_branch_results_are_not_an_export_discrepancy(self):
        _write(self.job, "LF.LP2", "1,2,1,0,0,0,0,\n")
        issue = self.call("diagnose", "Temp")
        self.assertFalse(issue["ok"])
        self.assertIn("ALL_ZERO", {i["code"] for i in issue["issues"]})
        with self.assertRaises(Problem):
            self.call("import", "Temp", profile="units.json")

    def test_snapshot_preserves_bytes_times_and_excludes_unrelated_files(self):
        (self.job / "memo.txt").write_text("outside snapshot")
        report = self.call("snapshot", "Temp")
        target = self.checked(report) / report["snapshot"]
        self.assertEqual(set(p.name for p in target.iterdir()), set(_cards()))
        for name in _cards():
            a, b = self.job / name, target / name
            self.assertEqual(a.read_bytes(), b.read_bytes())
            self.assertEqual(a.stat().st_mtime_ns, b.stat().st_mtime_ns)
        self.assertEqual(report["input_hash"], self.input_hash)
        (target / "LF.CAL").write_bytes(b"")
        self.assertFalse(self.call("verify", report["run"])["ok"])

    def test_patch_restore_and_tamper_detection(self):
        changed = self.call("patch", "Temp", options={"patches": [self.change]})
        copy = self.checked(changed) / "inputs"
        self.assertFalse((copy / "LF.CAL").exists())
        self.assertNotEqual(changed["after_hash"], self.input_hash)
        self.assertIn(b"0.45", (copy / "LF.L6").read_bytes())
        restored = self.call("restore", changed["run"])
        self.assertTrue(restored["byte_identical"])
        self.assertEqual(restored["after_hash"], self.input_hash)
        original = (self.job / "LF.L6").read_bytes()
        self.assertEqual((self.checked(restored) / "inputs/LF.L6").read_bytes(), original)
        (copy / "LF.L6").write_bytes(original)
        with self.assertRaises(Problem):
            self.call("restore", changed["run"])

    def test_prepare_load_and_outage_without_running(self):
        report = self.call("prepare", "Temp", options={"load_factors": [1.1], "n1": True})
        folder = self.checked(report)
        self.assertFalse(report["executed"])
        self.assertRegex(folder.name, r"^prepare-[a-f0-9]{12}$")
        self.assertEqual([r["folder"] for r in report["rows"]], ["case-001", "case-002"])
        self.assertEqual([r["status"] for r in report["rows"]], ["PREPARED", "PREPARED"])
        self.assertEqual([r["changes"] for r in report["rows"]], [2, 1])
        plan = load(folder / "plan.json")
        self.assertEqual(report["plan_hash"], fingerprint(plan))
        self.assertEqual(plan["input_hash"], self.input_hash)
        self.assertIn(b"0.550,0.132", (folder / "case-001/inputs/LF.L6").read_bytes())
        self.assertTrue((folder / "case-002/inputs/LF.L2").read_bytes().startswith(b"0,"))
        self.assertEqual(self.call("temp", "Temp")["input_hash"], self.input_hash)
        self.assertFalse(list(folder.rglob("result.json")))

    def test_explicit_plan_can_be_reused_without_modifying_request(self):
        options = {"cases": [{"name": "减载", "patches": [self.change]}]}
        before = fingerprint(options)
        first = self.call("prepare", "Temp", options=options)
        self.assertEqual(fingerprint(options), before)
        request = load(self.checked(first) / "request.json")
        self.assertEqual(fingerprint(request["options"]), before)
        second = self.call("prepare", "Temp", options=options)
        self.assertEqual(first["plan_hash"], second["plan_hash"])

    def test_parent_project_family_must_agree(self):
        (self.root / "main.dat").write_bytes(b"PSASP6.21 LF\n9L\n0B\n")
        (self.job / "local.dat").write_bytes(b"PSASP7.4 LF\n9L\n0B\n")
        with self.assertRaisesRegex(Problem, "冲突"):
            self.call("native", "Temp", profile="units.json", confirm=True)

    def test_batch_rejects_unconfirmed_or_modified_plan_before_launch(self):
        prepared = self.call("prepare", "Temp", options={"outages": [[1]]})
        args = dict(other=prepared["run"], profile="units.json",
                    options={"plan_hash": "incorrect"})
        for flag in (False, 1):
            with self.assertRaisesRegex(Problem, "confirm"):
                self.call("batch", "Temp", confirm=flag, **args)
        with self.assertRaisesRegex(Problem, "计划摘要"):
            self.call("batch", "Temp", confirm=True, **args)
        (self.checked(prepared) / "plan.json").write_text("{}")
        with self.assertRaisesRegex(Problem, "校验"):
            self.call("batch", "Temp", confirm=True, **args)
        self.assertFalse(list(self.root.rglob("native-run.json")))

    def test_changed_job_cannot_reuse_plan_even_with_updated_profile(self):
        prepared = self.call("prepare", "Temp", options={"load_factors": [.9]})
        _write(self.job, "LF.L6", "1,2,1,0,0.49,0.12,1.00,0,\n")
        new_hash = self.call("temp", "Temp")["input_hash"]
        self.assertNotEqual(new_hash, self.input_hash)
        save(self.root / "units.json", dict(self.profile, expected_input_hash=new_hash))
        with self.assertRaisesRegex(Problem, "输入已有变化"):
            self.call("batch", "Temp", profile="units.json", confirm=True,
                      other=prepared["run"], options={"plan_hash": prepared["plan_hash"]})
        self.assertFalse(list(self.root.rglob("native-run.json")))

    def test_calibrate_import_audit_diff_and_seal(self):
        ref = dict(confirmed=True, base_mva=100, bus=dict(id=2, vm_pu=.998, angle_deg=-1.5),
                   branch=dict(kind="line", i=1, j=2, circuit=1, pi_mw=51,
                               qi_mvar=8, pj_mw=-50, qj_mvar=-12))
        draft = self.call("calibrate", "Temp", options=ref)
        config = self.checked(draft) / "profile.json"
        self.assertEqual(load(config)["expected_input_hash"], self.input_hash)
        report = self.call("import", "Temp", profile=config.relative_to(self.root).as_posix())
        folder = self.checked(report)
        self.assertEqual(report["source"], "psasp-import")
        self.assertFalse(report["verified_simulation"])
        self.assertAlmostEqual(report["summary"]["loss_mw"], 1)
        for filename in ("result.json", "buses.csv", "branches.csv", "results.xlsx"):
            self.assertTrue((folder / filename).is_file())
        run = report["run"]
        columns = {"vm": "vm"}
        audit = self.call("audit", run, other=run + "/results.xlsx",
                          options={"sheet": "Buses", "columns": columns})
        self.assertEqual(audit["status"], "MATCH")
        (self.root / "export.csv").write_text("id,vm\n1,0\n2,0\n")
        report = self.call("audit", run, other="export.csv", options={"columns": columns})
        self.assertEqual(report["status"], "ALL_ZERO")
        other = self.call("import", "Temp", profile="units.json")
        self.assertEqual(self.call("diff", run, other=other["run"])["changed"], 0)
        result = self.call("diff", run, other=other["run"], options={"atol": {"vm": 1e-8}})
        self.assertEqual(result["atol"]["vm"], 1e-8)
        (folder / "result.json").write_text("{}")
        with self.assertRaises(Problem):
            self.call("diff", run, other=other["run"])

    def test_failed_import_has_error_only(self):
        (self.job / "LF.CAL").unlink()
        with self.assertRaises(Problem):
            self.call("import", "Temp", profile="units.json")
        run, = (self.root / "runs").iterdir()
        self.assertFalse(load(run / "error.json")["completed"])
        self.assertFalse((run / "manifest.json").exists())
        self.assertFalse((run / "result.json").exists())


if __name__ == "__main__":
    unittest.main()
