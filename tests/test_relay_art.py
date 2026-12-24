"""Regression checks on vector geometry, using synthetic study rows only."""
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))
from pfkit.reporting import diagrams
from pfkit.verification import selectivity


def network():
    return {
        "buses": [{"id": b, "name": "城北 & 长名称主变电站第一段母线" if b == "B" else b,
                   "kv": {"C": 35, "D": 10}.get(b, 110)} for b in ("A", "B", "C", "D", "T.N", "E")],
        "sources": [{"id": "SYS", "bus": "A"}],
        "generators": [{"id": "G1", "bus": "A", "in_service": False}],
        "lines": [{"id": "L1", "from": "A", "to": "B", "length_km": 10},
                  {"id": "L2", "from": "B", "to": "A", "length_km": 20},
                  {"id": "L3", "from": "B", "to": "E", "length_km": 12}],
        "transformers": [{"id": "T-" + side, "parent": "T", "winding": side, "hv": a, "lv": b,
                          "sn_mva": 31.5, "vector_group": "Yd11"}
                         for side, a, b in (("H", "B", "T.N"), ("M", "T.N", "C"), ("L", "T.N", "D"))],
        "transformers3": [{"id": "T", "star": "T.N", "sn_mva": 31.5, "vector_group": "YNyn0d11"}],
        "protections": [{"id": "PA", "line": "L1", "at": "A"}, {"id": "PB", "line": "L1", "at": "B"},
                        {"id": "PT", "transformer": "T"}, {"id": "母差", "bus": "B"}],
        "modes": [{"name": "检修", "out": ["L3", "T-L"]}]
    }


class RelayArt(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.svg"

    def read(self):
        root = ET.parse(self.path).getroot()
        self.assertFalse(root.findall(".//{*}image"))
        self.assertFalse(any("href" in key for e in root.iter() for key in e.attrib))
        self.assertIn("独立计算", "".join(root.itertext()))
        return root

    def test_parallel_reversed_faults_and_all_protection_sites(self):
        diagrams.protection_map(network(), self.path, ["L1@25%", "L2@25%", "B", "B"])
        root = self.read()
        txt = "".join(root.itertext())
        for label in ("PA", "PB", "PT", "母差", "YNyn0d11", "星形", "G1", "停运"):
            self.assertIn(label, txt)
        marks = {e.get("data-location"): e for e in root.findall(".//*[@data-location]")}
        self.assertEqual(set(marks), {"L1@25%", "L2@25%", "B"})
        a, b = (marks[f"L{i}@25%"] for i in (1, 2))
        self.assertLess(float(a.get("cx")), float(b.get("cx")))
        self.assertNotEqual(a.get("cy"), b.get("cy"))

    def test_dense_positions_are_ordered_without_changing_fractions(self):
        locs = [f"L2@{n}%" for n in (100, 99, 90, 60, 40, 5, 4, 0)]
        diagrams.protection_map(network(), self.path, locs)
        root = self.read()
        txt = "".join(root.itertext())
        self.assertIn("沿图从左向右", txt)
        self.assertEqual(sorted(locs, key=txt.index), locs)
        left, right = (float(root.find(f".//*[@data-location='{loc}']").get("cx")) for loc in (locs[0], locs[-1]))
        x = float(root.find(".//*[@data-location='L2@99%']").get("cx"))
        self.assertAlmostEqual(x, left + (right-left) * .01)
        dots = root.findall(".//*[@data-location]")
        for i, a in enumerate(dots):
            for b in dots[:i]:
                self.assertGreaterEqual(sum((float(a.get(k)) - float(b.get(k)))**2 for k in ("cx", "cy")), 12**2)

    def test_distribution_applies_mode_outages_and_shows_one_explicit_case(self):
        rows = [dict(mode="检修", location=loc, type="1ph", zf_ohm=z, fault_ka=k)
                for loc, z, k in [("A", 2, 1.125), ("L2@25%", 2, 1.234), ("A", 5, 0.456)]]
        diagrams.short_circuit_map(network(), {"modes": ["检修"], "faults": rows}, self.path)
        root = self.read()
        txt = "".join(root.itertext())
        for label in ("1.125", "1.234", "单相接地", "2 Ω", "检修"):
            self.assertIn(label, txt)
        self.assertNotIn("0.456", txt)
        for name in ("L3", "T-L"):
            self.assertIsNotNone(root.find(f".//*[@data-branch='{name}'][@stroke-dasharray]"))

    def test_branch_curves_keep_both_distances_and_zero_reach(self):
        diagrams.coordination_curves(example_curves(), self.path)
        root = self.read()
        txt = "".join(root.itertext())
        for label in ("L2", "L3", "0.001", "0.002", "15 km", "25 km", "无连续动作区段"):
            self.assertIn(label, txt)
        segments = root.findall(".//*[@data-distance-km]")
        self.assertEqual([float(e.get("data-distance-km")) for e in segments], [0, 15, 0, 25])
        self.assertTrue(all(float(e.get("x1")) == float(e.get("x2")) for e in segments[::2]))
        self.assertLess(float(segments[3].get("x2")), float(segments[1].get("x2")))

    def test_legacy_next_and_unset_stages(self):
        curves = example_curves()["curves"]
        c = curves[0]
        del c["next_length_km"]
        del c["next_line"]
        c["steps"].append({"stage": "未整定Ⅲ段", "skipped": True})
        q = dict(kind=c["kind"], protection="P2", line="L2", length_km=14, at="B",
                 steps=[dict(stage="下级瞬时速断保护Ⅰ段", t_s=.000125, reach=.5)])
        diagrams.coordination_curves({"curves": [c, q]}, self.path)
        root = self.read()
        txt = "".join(root.itertext())
        self.assertNotIn("未整定Ⅲ段", txt)
        self.assertIn("17 km", txt)
        self.assertIn("0.000125 s", txt)
        self.assertIn("下级瞬时速断保护Ⅰ段", txt)
        self.assertIsNotNone(root.find(".//*[@data-distance-km][@stroke-dasharray]"))

    def test_no_numeric_extent_if_downstream_length_is_missing(self):
        cases = example_curves()
        del cases["curves"][0]["next_length_km"]
        diagrams.coordination_curves(cases, self.path)
        self.assertIn("缺下级长度", "".join(self.read().itertext()))


def example_curves():
    return {"curves": [dict(kind="电流保护", protection="P1", line="L1", at="A", far="B", length_km=10,
                            next=pid, next_line=line, next_length_km=km,
                            steps=[dict(stage="Ⅰ段", t_s=.001, reach=0), dict(stage="Ⅱ段", t_s=.002, reach=1.5)])
                       for pid, line, km in [("P2", "L2", 10), ("P3", "L3", 30)]]}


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

                def checked():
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
