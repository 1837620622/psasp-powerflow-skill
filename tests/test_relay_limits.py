"""Check the final settings independently of the checks run by individual stages."""
import unittest
from io import BytesIO
from unittest.mock import patch

from openpyxl import load_workbook

from test_relay_feeders import network
from test_relay_review import coordination, normalize
from pfkit.reporting.setting_sheet import setting_sheet


class SettingInvariants(unittest.TestCase):
    def test_regressions_are_visible_in_verdict_and_printed_sheet(self):
        for kind, stage, field, value, expected in (
            ("overcurrent", 1, "iset_ka", 3.568, "I1 > I2"),
            ("overcurrent", 2, "iset_ka", 1.25, "I2 > I3"),
            ("distance", 1, "zset_ohm", 17.0, "Z1 < Z2"),
            ("distance", 2, "zset_ohm", 20, "Z2 < Z3"),
            ("distance", 2, "zset_ohm", 451, "负荷"),
            ("zero_sequence", 2, "iset_ka", 0.301, "零序末段"),
            ("zero_sequence", 1, "iset_ka", 0.3, "I02 > I03"),
            ("zero_sequence", 1, "t_s", 0, "t1 < t2"),
            ("distance", 2, "t_s", 0.3, "t2 < t3"),
            ("overcurrent", 2, "t_s", 0.3, "t2 < t3"),
        ):
            with self.subTest(kind=kind, field=field, value=value):
                module = getattr(coordination, kind)
                original = module.setting

                def corrupted(*args, fn=original, n=stage, key=field, new=value):
                    result = fn(*args)
                    result["stages"][n][key] = new
                    return result

                with patch.object(module, "setting", corrupted):
                    report = coordination.run(normalize(network(True)))
                self.assertFalse(report["ok"])
                self.assertFalse(report["settings"][0][kind]["ok"])
                self.assertIn(expected, str(report["failed"]))
                stream = BytesIO()
                setting_sheet(report, stream)
                book = load_workbook(stream)
                self.assertTrue(any(expected in str(row[15].value) for row in book["保护定值单"]))

    def test_load_projection_is_not_the_impedance_magnitude(self):
        result = coordination.run(normalize(network(True)))
        self.assertTrue(result["ok"])
        rows = [r for r in result["invariant_checks"] if "负荷" in r["check"]]
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["threshold"], 190.5256, places=3)
        self.assertAlmostEqual(rows[0]["actual"], 89.97, delta=0.02)


class HardBounds(unittest.TestCase):
    def test_reliability_and_time_limits(self):
        from pfkit.common import Problem
        from pfkit.standards.coefficients import Coefficients, DEFAULTS
        for key, (_, low, high, *_) in DEFAULTS.items():
            if key.startswith("krel_") or key in ("dt", "i0_last_max_a"):
                for value in (low, high):
                    self.assertEqual(Coefficients({key: value})[key], value)
                for value in (low * 0.5, high * 2):
                    with self.subTest(key=key, value=value), self.assertRaisesRegex(Problem, key):
                        Coefficients({key: value})
        for key, value in (("dt", 0.1), ("i0_last_max_a", 600), ("krel_z3", 0.55)):
            with self.subTest(key=key), self.assertRaisesRegex(Problem, key):
                coordination.run(normalize(network(True)), {"coefficients": {key: value}})

    def test_criteria_only_tighten_across_the_entire_band(self):
        from pfkit.common import Problem
        from pfkit.standards.coefficients import Coefficients, CRITERIA
        for key in CRITERIA:
            with self.subTest(key=key), self.assertRaisesRegex(Problem, key):
                Coefficients(criteria={key: [["inf", 0.01]]})
        for rows in ([[19, 1.5], [50, 1.4]], [[20, 1.5], [49, 1.4], ["inf", 1.3]]):
            with self.assertRaisesRegex(Problem, "ksen_i2"):
                Coefficients(criteria={"ksen_i2": rows})
        with self.assertRaisesRegex(Problem, "i1_min_range"):
            Coefficients(criteria={"i1_min_range": [[10, 1.01]]})

    def test_transformer_factor_is_in_formulas_and_audit_table(self):
        from pfkit.reporting.setting_sheet import calculation_book
        from test_protection import _evaluate
        key = "krel_z2_transformer"
        result = coordination.run(normalize(network(True)), {"coefficients": {key: 0.75}})
        row = next(x for x in result["coefficients"] if x["key"] == key)
        self.assertEqual((row["origin"], row["value"]), ("user", 0.75))
        stage = result["settings"][0]["distance"]["stages"][1]
        self.assertAlmostEqual(stage["zset_ohm"], 0.75 * (20 + 115**2 / 300))
        stream = BytesIO()
        calculation_book(result, stream)
        book = load_workbook(stream)
        self.assertEqual(book["距离保护"]["D3"].data_type, "f")
        self.assertAlmostEqual(_evaluate(book)("距离保护", "H3"), stage["zset_ohm"])
