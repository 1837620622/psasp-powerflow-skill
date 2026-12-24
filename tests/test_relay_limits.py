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
