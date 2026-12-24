"""Static format checks only. No engine, UI or generated power-flow solution."""
import itertools
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "skills" /
                    "psasp-powerflow" / "scripts"))
from pfkit import probe, protocol
from pfkit.common import Problem


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.job = self.root / "Temp"
        self.job.mkdir()
        self.reference = dict(confirmed=True, base_mva=100,
                              bus=dict(id=2, vm_pu=.99, angle_deg=-2.3),
                              branch=dict(kind="line", i=1, j=2, circuit=1, pi_mw=20,
                                          qi_mvar=5, pj_mw=-19.9, qj_mvar=-4.8))

    def fields(self, voltage="pu", angle="deg", power="pu", j_end="injection"):
        u = 1 if voltage == "pu" else 220
        a = -2.3 if angle == "deg" else math.radians(-2.3)
        p = 1 if power == "MW" else .01
        j = p if j_end == "through" else -p
        for name, body in {
            "LF.L0": "2,1,0,0,\n100,1.1,0.9,1D-4,\n2,'校准,副本',\n",
            "LF.L1": "'甲',220,\n'乙',220,\n",
            "LF.L2": "1,1,2,1,0.01,0.02,0,\n",
            "LF.CAL": "1,0,\n",
            "LFCAL.LIS": "1,乙,1D-5\n",
            "LF.LP1": f"1,{u},0,\n2,{u*.99},{a},\n",
            "LF.LP2": f"1,2,1,{20*p},{5*p},{19.9*j},{4.8*j},\n",
        }.items():
            (self.job / name).write_bytes(body.encode("gb18030"))

    def test_matching_file_release_and_patches(self):
        self.assertFalse(probe.conflicting_versions("7.4.1.20", "7.4.1.30"))
        self.assertTrue(probe.conflicting_versions("7.41.0", "7.4.1"))
        self.assertTrue(probe.conflicting_versions("7.4.1.0", "7.4.2.0"))
        self.assertFalse(probe.conflicting_versions(None, "7.4.1"))
        self.assertFalse(probe.conflicting_versions("unknown", "7.4.1"))

    def test_project_header_version_is_verbatim_not_runtime_confirmation(self):
        self.fields()
        project = self.root / "case.psasp"
        project.write_bytes(b"[Project]\r\nname=case\r\nversion=7.4104\r\n[Database]\r\nversion=6.2\r\n")
        report = protocol.detect(self.root)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["markers"]["psasp_project_versions"], ["7.4104"])
        self.assertEqual(report["project_family"], "7.x")
        self.assertFalse(report["runtime_verified"])
        self.assertFalse(report["probe"]["exact_version_verified"])
        project.write_bytes(b"[Project]\nversion=6.2\n")
        (self.root / "other.psasp").write_bytes(b"[Project]\nversion=7.4.1\n")
        self.assertFalse(protocol.detect(self.root)["ok"])

    def test_resource_number(self):
        self.assertEqual(probe.file_family("6.28.0.7"), "6.x")
        self.assertEqual(probe.file_family("7.4.11"), "7.x")
        self.assertEqual(probe.file_family("7.41.0.0"), "7.x")
        self.assertEqual(probe._family("7.41.0.0"), "7.41-hint-only")
        self.assertEqual(probe._family("7.4.1.1"), "target-file-version")
        for text in ("unknown", "8.2", "PSASP6.exe", "7.4.1 bad"):
            self.assertEqual(probe.file_family(text), "unknown")

    def test_family_needs_more_than_extension(self):
        (self.root / "x.psasp").touch()
        (self.root / "x.pro").touch()
        path = self.root / "x.DAT"
        path.write_bytes(b"PSASP6.21 LF\r\n")
        self.assertEqual(protocol.detect(self.root)["project_family"], "unknown")
        path.write_bytes(b"PSASP6.21 LF\r\n9L\r\n0BMA\r\n")
        report = protocol.detect(self.root)
        self.assertEqual(report["project_family"], "6.x")
        self.assertEqual(report["protocol"], "unknown")
        db = self.root / "db"
        db.mkdir()
        for ext in (".frm", ".MYD", ".MYI"):
            (db / ("cdb_load" + ext)).touch()
        report = protocol.detect(self.root)
        self.assertFalse(report["ok"])
        self.assertEqual(report["project_family"], "unknown")
        path.unlink()
        self.assertEqual(protocol.detect(self.root)["project_family"], "7.x")

    def test_detect_no_version_guess_or_modification(self):
        self.fields()
        before = {p: p.read_bytes() for p in self.job.iterdir()}
        report = protocol.detect(self.root)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["lf_directory"], "Temp")
        self.assertTrue(report["read_only"])
        self.assertFalse(report["runtime_verified"])
        self.assertEqual(report["project_family"], "unknown")
        self.assertEqual(report["layout"]["LF.LP1"]["columns"], [4])
        receipt = protocol.calibrate(self.job, self.reference)
        self.assertEqual(report["layout_fingerprint"], receipt["layout_fingerprint"])
        self.assertEqual(report["input_hash"], receipt["profile"]["expected_input_hash"])
        self.assertEqual(receipt["profile"]["expected_case"], "校准,副本")
        self.assertEqual(before, {p: p.read_bytes() for p in self.job.iterdir()})
        self.assertNotIn("profile", report)
        (self.root / "LF.CAL").touch()
        self.assertFalse(protocol.detect(self.root)["ok"])

    def test_all_sixteen_unit_and_sign_conventions(self):
        for combination in itertools.product(("kV", "pu"), ("deg", "rad"),
                                             ("pu", "MW"), ("injection", "through")):
            with self.subTest(units=combination):
                self.fields(*combination)
                result = protocol.calibrate(self.job, self.reference)
                self.assertEqual(result["status"], "draft")
                self.assertEqual(result["matched"], 1)
                self.assertFalse(result["runtime_verified"])
                self.assertEqual(tuple(result["profile"][k] for k in
                                       ("voltage", "angle", "power", "j_end")), combination)

    def test_ambiguous_no_draft(self):
        self.fields()
        self.reference["bus"].update(id=1, vm_pu=1, angle_deg=0)
        with self.assertRaisesRegex(Problem, "不唯一"):
            protocol.calibrate(self.job, self.reference)

    def test_invalid_reference(self):
        self.fields()
        for changes in (dict(confirmed=1), dict(foo=1), dict(base_mva=50),
                        dict(expected_input_hash="wrong"), dict(expected_case="错"),
                        dict(branch=dict(self.reference["branch"], i=2, j=1)),
                        dict(branch=dict(self.reference["branch"], pj_mw=-20)),
                        dict(branch=dict(self.reference["branch"], qj_mvar=4.8)),
                        dict(branch=dict(self.reference["branch"], kind="transformer"))):
            with self.subTest(changes=changes), self.assertRaises(Problem):
                protocol.calibrate(self.job, {**self.reference, **changes})

    def test_stale_binary_or_missing_trace(self):
        self.fields()
        (self.job / "LFCAL.LIS").unlink()
        with self.assertRaisesRegex(Problem, "失配"):
            protocol.calibrate(self.job, self.reference)
        self.assertTrue(protocol.calibrate(self.job, dict(self.reference, require_trace=False))["ok"])
        os.utime(self.job / "LF.LP2", (1, 1))
        self.assertFalse(protocol.detect(self.job)["ok"])
        (self.job / "LF.LP2").write_bytes(b"\x00\x00\x00")
        self.assertEqual(protocol.detect(self.job)["protocol"], "unknown")

    def test_links_refused(self):
        try:
            (self.root / "db").symlink_to(self.job, target_is_directory=True)
        except OSError:
            self.skipTest("Directory symlinks unavailable")
        self.assertFalse(protocol.detect(self.root)["ok"])


if __name__ == "__main__":
    unittest.main()
