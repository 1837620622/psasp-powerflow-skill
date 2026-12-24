"""Use the terminal power fields exactly as printed in synthetic LF results."""
import tempfile
import unittest
from pathlib import Path

from test_native import _cards, _write
from pfkit import native
from pfkit.common import Problem


class LossTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.src = Path(temp.name)

    def read(self, pi, pj, *, base=100, **units):
        cards = _cards()
        cards["LF.L0"] = cards["LF.L0"].replace("\n100,", f"\n{base},")
        cards["LF.L2"] = cards["LF.L2"].replace(",0.01,", ",0,")
        cards["LF.LP2"] = f"1,2,1,{pi},0.08,{pj},-0.12,\n"
        for key, value in cards.items():
            _write(self.src, key, value)
        profile = dict(power="pu", voltage="pu", angle="deg", j_end="injection", base_mva=base,
                       expected_case="冬季,方式")
        return native.read_result(self.src, {**profile, **units})

    def test_last_digit_warning_does_not_rewrite_power(self):
        result = self.read("0.5000", "-0.5001")
        self.assertAlmostEqual(result["summary"]["loss_mw"], -0.01)
        self.assertAlmostEqual(result["branches"][0]["pj"], -50.01)
        self.assertTrue(any("L1_2_1" in note and "舍入" in note and "0.01 MW" in note
                            for note in result["warnings"]))
        self.assertFalse(self.read("0.5000", "-0.5000")["warnings"])

    def test_scientific_notation_mixed_precision_and_units(self):
        cases = [
            ("5.000D-1", "-5.001e-1", {"base": 250}, "0.025 MW"),
            ("0.5000", "-0.50005", {}, "0.0055 MW"),
            ("50.00", "50.01", {"j_end": "through", "power": "MW"}, "0.01 MW"),
        ]
        for pi, pj, options, limit in cases:
            with self.subTest(pi=pi, pj=pj):
                result = self.read(pi, pj, **options)
                self.assertTrue(any("舍入" in note and limit in note for note in result["warnings"]))

    def test_binary_cancellation_cannot_hide_negative_card_loss(self):
        for pi, pj in (("9007199254740992", "-9007199254740993"),
                       ("1", "-1.00000000000000001"),
                       ("0.500000000000000000", "-0.500000000000000002")):
            with self.subTest(pi=pi, pj=pj), self.assertRaisesRegex(Problem, "有功损耗为负"):
                self.read(pi, pj)

    def test_binary_cancellation_preserves_exact_loss_and_warning(self):
        result = self.read("0.500000000000000000", "-0.500000000000000001")
        self.assertEqual(result["summary"]["loss_mw"], -1e-16)
        self.assertTrue(any("舍入" in note for note in result["warnings"]))
        self.assertEqual(self.read("1", "-1")["summary"]["loss_mw"], 0)
        self.assertEqual(self.read("9007199254740993", "-9007199254740992")["summary"]["loss_mw"], 100)

    def test_reject_loss_outside_both_rounding_intervals(self):
        for pi, pj in (("0.5000", "-0.5002"), ("0.5000", "-0.50006"), ("0", "-1"),
                       ("0.50000000", "-0.50000002"), ("0.50000", "-0.50010"),
                       ("0.5000", "-0.50005000000000000000000000001")):
            with self.subTest(pi=pi, pj=pj), self.assertRaisesRegex(Problem, "有功损耗为负"):
                self.read(pi, pj)
