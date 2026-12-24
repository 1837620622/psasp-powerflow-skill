"""Regression checks on relay selectivity and coordination curves data (no synthetic SVG rendering)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))
from pfkit.verification import selectivity


class Criteria(dict):
    def required(self, name):
        return .15


class SyntheticPath:
    """A and B both energize the left branch. Only B energizes the right branch."""

    def __init__(self):
        self.prot = {pid: dict(id=pid, line=lid, at=a, far=b) for pid, lid, a, b in (
            ("P1", "L1", "A", "B"), ("P2", "L2", "B", "C"), ("P3", "L3", "B", "D"))}
        self.scan_step, self.k = .1, Criteria(dt=.5)
        self.calls = []

    def downstream(self, p):
        return [self.prot["P2"], self.prot["P3"]] if p["id"] == "P1" else []

    def length(self, p):
        return {"L1": 10, "L2": 16, "L3": 20}[p["line"]]

    def line_ohm(self, line):
        return {"L1": [10j], "L2": [16j], "L3": [20j]}[line]

    def modes_with(self, lines):
        return ["乙"] if "L3" in lines else ["甲", "乙"]

    def along(self, p, fraction):
        return p["line"], fraction

    def fault(self, mode, location, ftype):
        return mode, *location, ftype

    def through(self, p, result, quantity="imax_ka"):
        mode, line, fraction, ftype = result
        self.calls.append((p["id"], mode, line, ftype, quantity, fraction))
        if quantity == "i3i0_ka":
            return 0
        if p["id"] == "P1":
            if line == "L1":
                return 2 if mode == "甲" or fraction <= .6 else 0
            if line == "L2":
                return 2 if mode == "乙" or fraction <= .37 else 0
        return 2 if fraction <= .72 else 0


def _stage(key, t=.5):
    return dict(key=key, stage=key, iset_ka=1, iset_a=1000, t_s=t)


class RelaySelectivity(unittest.TestCase):
    def test_explicit_partner_stage_and_legacy_fallback(self):
        ctx = SyntheticPath()
        for kind, first, second in (("overcurrent", "I1", "I2"), ("zero_sequence", "I01", "I02"),
                                    ("distance", "Z1", "Z2")):
            with self.subTest(kind=kind):
                stage = dict(_stage(second), partner_stage=second, partner="P2", basis="已复核")
                rows = {"P1": {kind: dict(name=kind, stages=[stage])},
                        "P2": {kind: dict(name=kind, stages=[dict(_stage(first, 0), range_min=.5, range_max=.6),
                                                            _stage(second)])}}

                def checked(rows=rows):
                    return next(r["ok"] for r in selectivity.check(ctx, rows) if r["item"] == "Ⅱ段时间级差")

                self.assertFalse(checked())
                stage.update(line_stage=second, partner_stage="LV")
                self.assertFalse(checked())
                del stage["line_stage"]
                stage.update(partner_stage=first, basis="改与下级Ⅱ段配合")
                self.assertTrue(checked())
                del stage["partner_stage"]
                self.assertFalse(checked())
                stage.update(basis="与下级 名称误含Ⅱ段配合 电流Ⅰ段配合")
                self.assertTrue(checked())

    def test_partial_terminal_stages_and_no_zero_sequence_current(self):
        ctx = SyntheticPath()
        rows = {"P2": dict(overcurrent=dict(name="电流", stages=[_stage("I2"), _stage("I3", 1)]),
                           zero_sequence=dict(name="零序", stages=[_stage("I02"), _stage("I03", 1)]))}
        current, ground = selectivity.curves(ctx, rows)
        self.assertIsNone(current["next"])
        for s in current["steps"]:
            self.assertAlmostEqual(s["reach"], .72, delta=1e-6)
        self.assertEqual([s["reach"] for s in ground["steps"]], [0, 0])
        self.assertTrue(any(r[3:5] == ("1ph", "i3i0_ka") for r in ctx.calls))

    def test_branches_restrict_both_segments_to_one_live_mode(self):
        ctx = SyntheticPath()
        rows = {"P1": dict(overcurrent=dict(name="电流", stages=[_stage("I2"), dict(skipped=True)]))}
        curves = selectivity.curves(ctx, rows)
        self.assertEqual([c["next"] for c in curves], ["P2", "P3"])
        left, right = curves
        self.assertEqual((left["far"], left["next_line"], left["next_length_km"]), ("B", "L2", 16))
        self.assertEqual((right["next_line"], right["next_length_km"]), ("L3", 20))
        self.assertAlmostEqual(left["steps"][0]["reach"], 1.37, delta=1e-6)
        self.assertEqual(left["steps"][0]["reach_mode"], "甲")
        self.assertAlmostEqual(right["steps"][0]["reach"], .6, delta=1e-6)
        self.assertEqual(right["steps"][0]["reach_mode"], "乙")
        self.assertFalse(any(line != "L1" and mode == "乙" for _, mode, line, *_ in ctx.calls))
        self.assertEqual(len(ctx.calls), len(set(ctx.calls)), "avoid rescanning the shared upstream segment")

    def test_impedance_equivalent_uses_each_downstream_line(self):
        zone = dict(stage="距离Ⅱ段", key="Z2", zset_ohm=18, t_s=.5)
        rows = {"P1": dict(distance=dict(name="距离保护", stages=[zone]))}
        curves = selectivity.curves(SyntheticPath(), rows)
        self.assertEqual([c["steps"][0]["reach"] for c in curves], [1.5, 1.4])

    def test_common_mode_peer_trace_is_not_an_unrelated_branch_maximum(self):
        class Fork(SyntheticPath):
            def modes_with(self, lines):
                return ["丙"] if lines == ["L2"] else super().modes_with(lines)

            def through(self, p, result, quantity="imax_ka"):
                return 2 if result[0] == "丙" else super().through(p, result, quantity)

        rows = {pid: dict(overcurrent=dict(name="电流", stages=[_stage("I2")])) for pid in ("P1", "P2")}
        curves = selectivity.curves(Fork(), rows)
        self.assertAlmostEqual(curves[0]["next_steps"][0]["reach"], .72, delta=1e-6)
        self.assertEqual(curves[0]["next_steps"][0]["reach_mode"], "甲")
        self.assertEqual(curves[-1]["steps"][0]["reach"], 1)
        self.assertEqual(curves[-1]["steps"][0]["reach_mode"], "丙")
        self.assertEqual(curves[0]["steps"][0]["reach_mode"], "甲")
