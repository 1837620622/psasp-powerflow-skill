"""Formula checks on synthetic relay results, including deliberately corrupted program columns."""
import unittest
from io import BytesIO

from openpyxl import load_workbook

from test_protection import _evaluate
from pfkit.reporting import setting_sheet
from pfkit.standards.coefficients import Coefficients


def workbook(*entries, writer=setting_sheet.calculation_book):
    stream = BytesIO()
    writer(dict(settings=list(entries), coefficients=Coefficients().table()), stream)
    return load_workbook(stream)


def current(key, **kwargs):
    return dict(stage=key, key=key, iset_ka=99, t_s=0, **kwargs)


class CurrentFormulas(unittest.TestCase):
    def test_current_selected_stage_is_not_guessed_from_label(self):
        for kind, title, first, second, maximum in (
            ("overcurrent", "电流保护", "I1", "I2", "Ik_max_ka"),
            ("zero_sequence", "零序保护", "I01", "I02", "I0_max_ka"),
        ):
            with self.subTest(kind=kind):
                end = current(first, values={maximum: 1.2})
                local = current(second, partner=None, partner_stage=None,
                                values=dict(Ik_max_ka=1.2, I0_min_ka=0.9, Ksen_required=1.5))
                child = dict(id="Q", **{kind: dict(stages=[end, local])})
                parent = dict(id="P", **{kind: dict(stages=[
                    current(second, partner="Q", partner_stage=second, basis="改配合")
                ])})
                book = workbook(parent, child)
                cell = _evaluate(book)
                expected = 1.1 * 1.3 * 1.2 if second == "I2" else 0.6
                self.assertAlmostEqual(cell(title, "G2"), 1.1 * expected)
                self.assertGreater(cell(title, "I2"), 0)
                self.assertIn("Ⅱ段", book[title]["F2"].value)
                parent[kind]["stages"][0].update(partner_stage=first, basis="误含Ⅱ段配合")
                self.assertAlmostEqual(_evaluate(workbook(parent, child))(title, "G2"), 1.1 * 1.3 * 1.2)

    def test_zero_sequence_caps_use_ka_and_follow_input_changes(self):
        book = workbook(dict(id="P", zero_sequence=dict(stages=[
            current("I01", values=dict(I0_max_ka=1.0)),
            current("I02", partner=None, values=dict(I0_min_ka=3.0, Ksen_required=1.5)),
            current("I03")])))
        ws = book["零序保护"]
        self.assertIn("3I0", ws["F2"].value)
        self.assertAlmostEqual(_evaluate(book)(ws.title, "G3"), 1.3)
        self.assertAlmostEqual(_evaluate(book)(ws.title, "G4"), 0.3)
        ws["E2"] = 0.1
        self.assertAlmostEqual(_evaluate(book)(ws.title, "G4"), 0.104)

    def test_transformer_low_side_and_missing_partner_are_different(self):
        book = workbook(dict(id="P", overcurrent=dict(stages=[
            current("I2", partner="T", partner_stage="LV", values=dict(Ik_lv_max_ka=0.8))])),
            dict(id="R", overcurrent=dict(stages=[current("I2", partner="absent", partner_stage="I1")])))
        self.assertAlmostEqual(_evaluate(book)("电流保护", "G2"), 1.3 * 0.8)
        ws = book["电流保护"]
        self.assertIsNone(ws["I3"].value)
        self.assertIn("未复算", ws["F3"].value)


def distance(key, **kwargs):
    return dict(stage=key, key=key, zset_ohm=99, zset_sec_ohm=0, t_s=0, **kwargs)


class DistanceFormulas(unittest.TestCase):
    def test_revised_zone_two_and_transformer_use_selected_inputs(self):
        first = distance("Z1", values=dict(ZL_ohm=10))
        end = distance("Z2", partner=None, values=dict(ZL_ohm=10, Ksen_required=1.4))
        parent = distance("Z2", partner="Q", partner_stage="Z2", values=dict(ZL_ohm=10, Kb_min=0.75))
        side = distance("Z2", partner="T", partner_stage="LV", values=dict(ZL_ohm=10, Kb_min=0.5, Zt_ohm=40))
        book = workbook(dict(id="P", distance=dict(stages=[first, parent])),
                        dict(id="Q", distance=dict(stages=[first, end])),
                        dict(id="R", distance=dict(stages=[first, side])))
        cell = _evaluate(book)
        self.assertAlmostEqual(cell("距离保护", "H3"), 0.8 * (10 + 0.75 * 14))
        self.assertAlmostEqual(cell("距离保护", "H7"), 0.7 * (10 + 0.5 * 40))
        self.assertGreater(cell("距离保护", "J3"), 0)

    def test_zone_three_voltage_and_ct_pt_do_not_use_rounded_result(self):
        first = distance("Z1", values=dict(ZL_ohm=0.0001))
        third = distance("Z3", values=dict(Un_kv=110, IL_max_a=200, Zload_min_ohm=999, phi_line=25.8))
        book = workbook(dict(id="P", ct="600/5", distance=dict(pt_ratio=1100, pt_assumed=True,
                                                               stages=[first, third])))
        ws = book["距离保护"]
        cell = _evaluate(book)
        self.assertAlmostEqual(cell(ws.title, "K2"), 0.0001 * 0.85 * 120 / 1100, places=10)
        self.assertIn("假定", ws["P2"].value)
        self.assertAlmostEqual(cell(ws.title, "H3"), 0.9 * 110000 / (3**0.5 * 200) / (1.2 * 1.5 / 0.85))
        ws["N2"] = 240
        self.assertAlmostEqual(_evaluate(book)(ws.title, "K2"), 0.0001 * 0.85 * 240 / 1100, places=10)


def transformer_entry():
    diff = current("DIFF", values=dict(Ie_hv_a=250))
    backup = current("TBAK", t2_s=0.645, u_low_kv=77, u2_kv=4.44)
    backup["t_s"] = 0.345
    stages = [diff, backup, current("T0", values=dict(I02_max_ka=0.8)), current("GAP", u0_v=180)]
    for s in stages:
        s.update(iset_a=99000, iset_sec_a=825)
    return dict(id="T", transformer_id="T1", transformer=dict(name="变压器保护", ct_hv="600/5", stages=stages))


class TransformerFormulas(unittest.TestCase):
    def test_transformer_ct_second_delay_and_neutral_settings(self):
        entry = transformer_entry()
        book = workbook(entry)
        ws = book["变压器保护"]
        cell = _evaluate(book)
        self.assertAlmostEqual(cell(ws.title, "F4"), 1.1 * 0.8)
        self.assertAlmostEqual(cell(ws.title, "F5"), 0.1)
        self.assertEqual(ws["K2"].value, 120)
        self.assertAlmostEqual(cell(ws.title, "L2"), 0.4 * 250 / 120)
        self.assertEqual(ws["M3"].value, 0.645)
        entry["transformer"]["stages"][2].pop("values")
        legacy = workbook(entry)["变压器保护"]
        self.assertIsNone(legacy["H4"].value)
        self.assertIn("未复算", legacy["J4"].value)


class SettingList(unittest.TestCase):
    def test_preserves_timing_units_and_discloses_missing_inputs(self):
        entry = transformer_entry()
        entry["transformer"]["stages"][1]["checks"] = [dict(name="近后备灵敏系数", ok=False)]
        line = dict(id="P", ct="120", distance=dict(name="距离保护", pt_ratio=1100, pt_assumed=True,
                    stages=[dict(key="Z1", stage="距离Ⅰ段", zset_ohm=0.00013, zset_sec_ohm=0, t_s=0)]),
                    recloser=dict(name="自动重合闸", stages=[dict(stage="重合闸", t_s=1, t_accel_s=0.12)]))
        book = workbook(entry, line, writer=setting_sheet.setting_sheet)
        ws = book.active
        self.assertEqual(ws["J3"].value, 0.345)
        self.assertEqual(ws["K3"].value, "600/5")
        self.assertEqual(ws["M3"].value, 0.645)
        self.assertIn("77 kV", ws["L3"].value)
        self.assertIn("近后备灵敏系数", ws["P3"].value)
        self.assertIn("180 V", ws["L5"].value)
        self.assertEqual(ws["F6"].value, 0.00013)
        self.assertEqual(ws["H6"].value, 0)
        self.assertEqual(ws["N6"].value, 1100)
        self.assertIn("假定", ws["L6"].value)
        self.assertEqual(ws["O7"].value, 0.12)
        self.assertIsNone(ws["F7"].value)
        self.assertTrue(ws.auto_filter.ref)

    def test_skipped_rows_are_separate_from_pickups(self):
        stream = BytesIO()
        setting_sheet.setting_sheet(dict(settings=[], skipped=[dict(id="Q", reason="停运")],
                                     skipped_stages=[dict(id="P", stage="Ⅲ段", reason="无负荷电流")]), stream)
        book = load_workbook(stream)
        self.assertEqual(book.active.max_row, 1)
        self.assertEqual(book["未整定"]["D3"].value, "无负荷电流")


class AdditionalFormulas(unittest.TestCase):
    def test_bus_and_pilot_use_raw_amps_and_ct(self):
        bus = current("BUSDIFF", values=dict(Ik_ext_max_ka=2.0, IL_max_a=160))
        pilot = current("PILOT", values=dict(Ic_a=5, IL_max_a=210))
        book = workbook(dict(id="P", bus="A", bus_differential=dict(stages=[bus])),
                        dict(id="Q", line="L", ct="600/5", pilot_differential=dict(stages=[pilot])))
        cell = _evaluate(book)
        self.assertAlmostEqual(cell("母差与纵差", "G2"), 0.3)
        self.assertAlmostEqual(cell("母差与纵差", "G3"), 0.042)
        self.assertAlmostEqual(cell("母差与纵差", "K3"), 0.35)
        self.assertGreater(cell("母差与纵差", "I2"), 0)

    def test_reclosing_time_separates_both_sources_and_legacy_missing_data(self):
        def recloser(pid, double, **inputs):
            stage = dict(key="ARC", stage="重合闸", double_fed=double, t_s=99, values=inputs)
            return dict(id=pid, line="L", recloser=dict(stages=[stage]))
        book = workbook(recloser("P", False), recloser("Q", True, t_far_s=0.7), recloser("R", True))
        cell = _evaluate(book)
        self.assertAlmostEqual(cell("重合闸", "E2"), 1)
        self.assertAlmostEqual(cell("重合闸", "E3"), 1.4)
        self.assertIsNone(book["重合闸"]["E4"].value)
