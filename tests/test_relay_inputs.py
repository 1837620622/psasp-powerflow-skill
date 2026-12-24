"""Relay object identity, transformer constraints and independent workbook inputs."""
import unittest
from unittest.mock import patch

from test_protection import _evaluate
from test_relay_review import example, normalize, settings
from test_relay_book import workbook
from pfkit.protection import distance, overcurrent, zero_sequence
from pfkit.protection.context import Context
from pfkit.standards.coefficients import Coefficients


def feeders():
    ctx = Context(normalize(example()), Coefficients())
    results = {}
    for pid, i2, z2, delay in (("P2", 0.5, 12, 0.3), ("P3", 0.2, 20, 1.1)):
        results[pid] = dict(overcurrent=dict(stages=[dict(iset_ka=8, t_s=0), dict(iset_ka=i2, t_s=delay)]),
                            zero_sequence=dict(stages=[dict(iset_ka=8, t_s=0), dict(iset_ka=i2, t_s=delay)]),
                            distance=dict(stages=[dict(zset_ohm=1, t_s=0), dict(zset_ohm=z2, t_s=delay)]))
    return ctx, ctx.prot["P1"], results


class ActiveConstraints(unittest.TestCase):
    def test_slowest_downstream_may_differ_from_pickup_partner(self):
        ctx, p, results = feeders()
        oc = overcurrent.stage2(ctx, p, results)[0]
        zero = zero_sequence.setting(ctx, p, results)["stages"][1]

        def kb(ctx, p, q, frac, kind):
            return (1.2 if frac == 0.99 else 0.6), dict(location=q["id"])

        with patch.object(distance, "_kb", kb):
            zone = distance.setting(ctx, p, results)["stages"][1]
        for s, reference in ((oc, "I2"), (zero, "I02"), (zone, "Z2")):
            with self.subTest(reference=reference):
                self.assertAlmostEqual(s["t_s"], 1.4)
                self.assertEqual(s["partner"], "P2")
                self.assertEqual(s["partner_stage"], reference)
                self.assertIn("Ksen_required", s["values"])
        self.assertEqual(zone["values"]["Kb_min"], 1.2)
        self.assertEqual(zone["reference_where"]["location"], "P2")

    def test_fixed_transformer_limits_survive_revision(self):
        ctx, p, results = feeders()
        p["downstream"] = ["P2", "P3", "PT1"]
        results["PT1"] = dict(transformer={})
        fixed = dict(location="C10", type="3ph")
        with patch.object(ctx, "extreme", return_value=(1.0, fixed)), patch.object(ctx, "end_min", return_value=(1, {})):
            oc = overcurrent.stage2(ctx, p, results)[0]
            with patch.object(ctx, "tr_ohm", return_value=8):
                zone = distance.setting(ctx, p, results)["stages"][1]
        self.assertAlmostEqual(oc["iset_ka"], 1.3)
        self.assertAlmostEqual(zone["zset_ohm"], 0.7 * (abs(ctx.line_ohm(p["line"])[0]) + 8))
        for s in (oc, zone):
            self.assertEqual(s["partner_stage"], "LV")
            self.assertEqual(s["partner"], "PT1")
            self.assertAlmostEqual(s["t_s"], 1.4)
            self.assertIn("C10", s["basis"])


class WorkbookInputs(unittest.TestCase):
    def test_two_and_three_winding_cases(self):
        for name in ("grid-example", "grid-mutual-3w-example"):
            data = settings(example(name))
            book = workbook(*data.values())
            cell = _evaluate(book)
            for title, computed, program, error in (("电流保护", "G", "H", "I"), ("零序保护", "G", "H", "I"),
                                                    ("距离保护", "H", "I", "J"), ("变压器保护", "F", "G", "H"),
                                                    ("母差与纵差", "G", "H", "I"), ("重合闸", "E", "F", None)):
                if title not in book:
                    continue
                for n in range(2, book[title].max_row + 1):
                    with self.subTest(case=name, sheet=title, row=n):
                        self.assertEqual(book[title][f"{computed}{n}"].data_type, "f")
                        self.assertAlmostEqual(cell(title, f"{computed}{n}"), cell(title, f"{program}{n}"), places=7)
                        if error:
                            self.assertLess(cell(title, f"{error}{n}"), 1e-9)
        text = [r[5].value for r in book["电流保护"] if r[0].value == "P3" and r[2].value == "Ⅱ段"]
        self.assertIn("C35", text[0])
        for kind in ("overcurrent", "distance"):
            stage = data["P3"][kind]["stages"][1]
            self.assertIn("C35", stage["basis"])
            self.assertEqual(stage["reference_where"]["location"], "C35")
        self.assertEqual(data["PT1"]["transformer"]["ct_hv"], "300/5")


class WeakTerminalRelay(unittest.TestCase):
    def setUp(self):
        from test_relay_feeders import network
        raw = network()
        raw["transformers"] = []
        raw["buses"].pop()
        self.ctx = Context(normalize(raw), Coefficients())
        self.p = self.ctx.prot["P1"]

    def test_no_reference_from_tiny_or_zero_end_current(self):
        from pfkit.protection.context import NoAvailableFault
        ctx, p = self.ctx, self.p
        for current in (0, 4.69e-15, 0.000999):
            with self.subTest(current=current), patch.object(ctx, "extreme", return_value=(current, {})), \
                    self.assertRaisesRegex(NoAvailableFault, "P1.*Ⅱ段.*弱馈"):
                overcurrent.stage2(ctx, p, {})

    def test_terminal_cap_and_two_phase_reference(self):
        ctx, p = self.ctx, self.p
        loc = dict(location="B2", type="2ph")
        with patch.object(ctx, "extreme", return_value=(0.001, {})), patch.object(ctx, "end_min", return_value=(1, loc)):
            stage = overcurrent.stage2(ctx, p, {})[0]
        self.assertIsNone(stage["partner_stage"])
        self.assertEqual(stage["reference_where"], loc)
        self.assertAlmostEqual(stage["iset_ka"], 0.001 * 1.3)


class FilteredReports(unittest.TestCase):
    def test_export_one_protection_retains_downstream_measurements(self):
        parent = settings(example(), protections=["P1"])["P1"]
        book = workbook(parent)
        for title, column, error in (("电流保护", "G", "I"), ("零序保护", "G", "I"), ("距离保护", "H", "J")):
            with self.subTest(title=title):
                self.assertEqual(book[title][column + "3"].data_type, "f")
                self.assertAlmostEqual(_evaluate(book)(title, error + "3"), 0)
