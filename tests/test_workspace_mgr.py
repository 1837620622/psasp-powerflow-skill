"""Tests for _psasp_tmp staging, zero-leak client delivery packaging and safe workspace cleanup."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit import workspace_mgr
from pfkit.common import Problem


class WorkspaceMgrTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        self.root.mkdir()

    def test_stage_and_run_script_under_psasp_tmp_then_cleanup(self):
        saved = workspace_mgr.stage_script(
            self.root, "helper", "calc.py", b"from pathlib import Path\nPath('junk.tmp').write_text('x')\nprint('ok')\n"
        )
        self.assertIn("_psasp_tmp", saved["relative"])
        run = workspace_mgr.run_staged_script(self.root, "helper", "calc.py")
        self.assertTrue(run["ok"])
        self.assertIn("ok", run["stdout"])
        self.assertEqual(run["cleanup"]["status"], "removed")

        preview = workspace_mgr.cleanup_workspace(self.root, dry_run=True)
        self.assertTrue((self.root / "_psasp_tmp").exists())
        self.assertGreater(preview["bytes_planned"], 0)
        done = workspace_mgr.cleanup_workspace(self.root, dry_run=False)
        self.assertTrue(done["ok"] and done["clean"])
        self.assertFalse((self.root / "_psasp_tmp").exists())

    def test_package_delivery_blocks_python_and_verifies_clean_zip(self):
        proj = self.root / "model"
        (proj / "db").mkdir(parents=True)
        (proj / "a1.psasp").write_text("[Project]\nname=a1\nversion=7.4104\n", encoding="gbk")
        (proj / "db" / "cdb_bus.MYD").write_bytes(b"\x01\x02\x03\x04")
        rep = self.root / "report.txt"
        rep.write_text("Clean delivery report\n", encoding="utf-8")

        # Negative test: Python script inside project must be rejected
        stray = proj / "debug.py"
        stray.write_text("print('leak')\n", encoding="utf-8")
        with self.assertRaisesRegex(Problem, "禁止交付"):
            workspace_mgr.package_delivery(
                self.root, self.root / "out1",
                dict(project_dir="model", reports=["report.txt"], archive_name="bad.zip"),
            )
        stray.unlink()

        # Positive test: clean project passes zero-leak check and fresh extraction verification
        res = workspace_mgr.package_delivery(
            self.root, self.root / "out2",
            dict(project_dir="model", reports=["report.txt"], archive_name="clean.zip"),
        )
        self.assertTrue(res["ok"] and res["delivery_verified"] and res["zero_python_verified"])
        self.assertEqual(res["checks"]["models_checked"], 1)
        self.assertFalse(any(p.endswith(".py") for p in res["included"]))
