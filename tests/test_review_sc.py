"""Short-circuit evidence contracts. No installed software or live solver."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.common import Problem, digest, load, verify
from pfkit.service import Service
from pfkit.short_circuit import native_sc


class RawEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "work"
        self.service = Service(self.root)
        self.src = self.root / "Job"
        self.src.mkdir()
        self.card = self.src / "LF.L1"
        self.card.write_bytes(b"input")
        self.binary = self.root.parent / "placeholder.exe"
        self.binary.write_bytes(b"unexecutable test data")
        self.approval = dict(inputs={"LF.L1": digest(self.card)},
                             installation=dict(path=str(self.binary.resolve()), sha256=digest(self.binary)))

    def collect(self, message, change=None):
        def evidence(*args, cwd, **kwargs):
            if change:
                change(cwd)
            (cwd / "SC.OUT").write_bytes(message)
            return SimpleNamespace(returncode=0)

        with patch("pfkit.consent.consume", return_value=self.approval), \
                patch.object(native_sc, "_executable", return_value=self.binary), \
                patch.object(native_sc.subprocess, "run", side_effect=evidence):
            return self.service.call("scnative", "Job", confirm=True)

    def test_seals_raw_evidence_without_patch_profile(self):
        result = self.collect(b"short-circuit calculation completed")
        self.assertTrue(result["ok"])
        self.assertFalse(result["verified"])
        self.assertNotIn("profile_hint", result)
        self.assertTrue(verify(self.root / result["run"])["ok"])
        self.assertEqual(result["inputs"], self.approval["inputs"])

    def test_unknown_result_kept_but_not_reported_successful(self):
        result = self.collect(b"no completion marker")
        self.assertFalse(result["ok"])
        self.assertFalse(result["verified"])
        log = load(self.root / result["run"] / "native-sc-run.json")
        self.assertEqual(log["ok"], result["ok"])

    def test_changed_inputs_and_engine_rejected_before_launch(self):
        for file in (self.card, self.binary):
            with self.subTest(file=file.name):
                original = file.read_bytes()
                file.write_bytes(b"changed after consuming approval")
                with self.assertRaisesRegex(Problem, "授权"):
                    self.collect(b"short-circuit completed", lambda _: self.fail("unexpected launch"))
                file.write_bytes(original)

    def test_disappearing_input_in_work_copy_invalidates_outputs(self):
        with self.assertRaisesRegex(Problem, "输入"):
            self.collect(b"short-circuit completed", lambda wd: (wd / "LF.L1").unlink())
        self.assertEqual(self.card.read_bytes(), b"input")

    def test_lowercase_source_names(self):
        self.card.rename(self.src / "lf.l1")
        self.assertTrue(self.collect(b"short-circuit completed")["ok"])

    def test_result_is_not_an_input_card(self):
        (self.src / "LF.LP1").write_bytes(b"result")
        with self.assertRaises(Problem):
            native_sc.plan(self.src, {"inputs": ["LF.LP1"]})
