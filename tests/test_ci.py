"""Regression checks for synthetic-only CI and opt-in native test discovery."""
import os
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class OfflineWorkflow(unittest.TestCase):
    def test_default_workflow_requires_no_external_engine(self):
        workflow = (ROOT / ".github/workflows/verify.yml").read_text("utf-8")
        for marker in ("check_powsybl.py", "check_matpower.py", "requirements-powsybl.txt",
                       "MATPOWER/matpower", "octave-cli"):
            self.assertNotIn(marker, workflow)
        self.assertIn('PSASP_LIVE_TESTS: "0"', workflow)
        self.assertIn("ruff check --select F,B,E9 .", workflow)
        self.assertIn("ruff check --select ARG,ERA,PLW0108 --exclude tests .", workflow)
        checks, package = workflow.split("\n  package:\n")
        package, release = package.split("\n  release:\n")
        self.assertIn("python -m unittest discover -s tests", checks)
        self.assertIn("python tools/windows_ci.py", checks)
        self.assertIn("    needs: check\n", package)
        self.assertIn("    needs: package\n", release)
        self.assertIn("gh release create", release)

    def test_native_suite_requires_live_opt_in_and_module(self):
        # Only load the test definitions. Never instantiate a solver or run a case.
        for flag, available, skipped in ((None, True, True), ("0", True, True),
                                         ("true", True, True), ("1", False, True),
                                         ("1", True, False)):
            with self.subTest(flag=flag, available=available), patch.dict(os.environ):
                if flag is None:
                    os.environ.pop("PSASP_LIVE_TESTS", None)
                else:
                    os.environ["PSASP_LIVE_TESTS"] = flag
                spec = object() if available else None
                with (patch("importlib.util.find_spec", return_value=spec),
                      patch.object(sys, "path", sys.path.copy())):
                    definitions = runpy.run_path(str(ROOT / "tests/test_powsybl.py"))
                suite = definitions["NativeIntegration"]
                self.assertEqual(getattr(suite, "__unittest_skip__", False), skipped)


if __name__ == "__main__":
    unittest.main()
