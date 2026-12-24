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

    def assert_monochrome(self, root):
        pigments = {e.get(attr) for e in root.iter() for attr in ("fill", "stroke")}
        self.assertFalse(pigments - {None, "none", "white", "#fff", "black", "#000"})
        self.assertIn("SimSun", root.get("font-family"))
        for glyph in ("□", "红色", "蓝色"):
            self.assertNotIn(glyph, "".join(root.itertext()))

    def test_printed_sites_and_faults_have_geometry_without_symbol_fonts(self):
        diagrams.protection_map(network(), self.path, ["L2@25%", "B"])
        root = self.read()
        self.assert_monochrome(root)
        self.assertCountEqual([e.get("data-protection") for e in root.findall(".//*[@data-protection]")],
                              ["PA", "PB", "母差", "PT"])
        self.assertEqual(len(root.findall(".//*[@data-fault-cross]")), 2)
        for mark in root.findall(".//*[@data-location]"):
            cross = root.find(f".//*[@data-fault-cross='{mark.get('data-location')}']")
            self.assertIsNotNone(cross)
            self.assertEqual(cross.get("d").count("M"), 2)
        self.assertIsNotNone(root.find(".//*[@data-ac-source='SYS']"))
        self.assertEqual(len(root.findall(".//*[@data-star-winding]")), 3)
        self.assertEqual(len(root.findall(".//*[@data-winding-pair]")), 0)

    def test_printed_load_arrows_use_input_values_and_keep_distinct_taps(self):
        m = network()
        m["loads"] = [dict(id="LD1", bus="C", p_mw=10, q_mvar=-2),
                      dict(id="LD2", bus="C", p_mw=23.5, q_mvar=4),
                      dict(id="LD3", bus="E", p_mw=7, q_mvar=0, in_service=False)]
        diagrams.protection_map(m, self.path)
        root = self.read()
        self.assert_monochrome(root)
        self.assertCountEqual([e.get("data-load") for e in root.findall(".//*[@data-load]")], ["LD1", "LD2", "LD3"])
        text = "".join(root.itertext())
        for label in ("10 MW", "-2 Mvar", "23.5 MW", "LD3   停运"):
            self.assertIn(label, text)
        self.assertNotIn("7 MW", text)
        self.assertNotEqual(root.find(".//*[@data-load='LD1']").get("points"),
                            root.find(".//*[@data-load='LD2']").get("points"))

    def test_common_feeder_and_split_receiving_bus_do_not_merge(self):
        m = network()
        m["buses"] = [dict(id=a, name=a, kv=115) for a in ("X", "A", "B", "B2", "C", "D")]
        m["lines"] = [dict(id=lid, length_km=14, **{"from": a, "to": b}) for lid, a, b in
                      (("TX", "X", "A"), ("L1", "A", "B"), ("L2", "B2", "A"),
                       ("L3", "B", "C"), ("L4", "B2", "D"))]
        m["sources"] = [dict(id="S" + a, bus=a) for a in ("X", "B", "B2")]
        m["transformers"] = m["transformers3"] = m["generators"] = []
        m["protections"] = [dict(id=pid, line=line, at=at) for pid, line, at in
                            (("P1", "L1", "A"), ("P1B", "L1", "B"), ("P2", "L2", "A"), ("P2B", "L2", "B2"))]
        m["loads"] = [dict(id="LD" + b, bus=b, p_mw=16, q_mvar=5) for b in ("C", "D")]
        diagrams.protection_map(m, self.path, ["L2@25%"])
        root = self.read()
        bars = {e.get("data-bus"): e for e in root.findall(".//*[@data-bus]")}
        self.assertEqual(set(bars), {"X", "A", "B", "B2", "C", "D"})
        self.assertEqual(bars["B"].get("x1"), bars["B2"].get("x1"))
        self.assertLess(float(bars["B"].get("y2")), float(bars["B2"].get("y1")))
        self.assertEqual(bars["C"].get("x1"), bars["D"].get("x1"))
        wires = {e.get("data-branch"): e for e in root.findall(".//*[@data-branch]")}
        self.assertEqual(wires["L1"].get("y1"), wires["L3"].get("y1"))
        self.assertEqual(wires["L2"].get("y1"), wires["L4"].get("y1"))
        self.assertNotEqual(wires["L1"].get("y1"), wires["L2"].get("y1"))
        for line in m["lines"]:
            wire = wires[line["id"]]
            for k, end in (("1", "from"), ("2", "to")):
                bus = bars[line[end]]
                self.assertEqual(bus.get("x1"), wire.get("x" + k))
                self.assertLess(float(bus.get("y1")), float(wire.get("y" + k)))
                self.assertGreater(float(bus.get("y2")), float(wire.get("y" + k)))
        for p in m["protections"]:
            box = root.find(f".//*[@data-protection='{p['id']}']")
            self.assertEqual(float(box.get("y")) + 6, float(wires[p["line"]].get("y1")))
            self.assertLess(abs(float(box.get("x")) + 6 - float(bars[p["at"]].get("x1"))), 50)
        mark = root.find(".//*[@data-location='L2@25%']")
        self.assertAlmostEqual(float(mark.get("cx")), .75 * float(bars["B2"].get("x1")) +
                               .25 * float(bars["A"].get("x1")))

    def test_star_equivalent_transformer_tag_is_on_the_hv_branch(self):
        diagrams.protection_map(network(), self.path)
        root = self.read()
        self.assertIn("星形等值", "".join(root.itertext()))
        rect = root.find(".//*[@data-star-winding='T-H']")
        tag = root.find(".//*[@data-protection='PT']")
        self.assertAlmostEqual(float(rect.get("x")) + 17, float(tag.get("x")) + float(tag.get("width")) / 2)
        self.assertGreater(float(tag.get("y")), float(rect.get("y")) + float(rect.get("height")))

    def test_last_fault_caption_is_above_the_legend_rule_without_loads(self):
        m = network()
        m.update(buses=m["buses"][:2], lines=m["lines"][:1], protections=m["protections"][:2],
                 transformers=[], transformers3=[])
        diagrams.protection_map(m, self.path, ["L1@50%"])
        root = self.read()
        caption = next(e for e in root.findall(".//{*}text") if e.text == "L1@50%")
        rule = root.findall(".//{*}line")[-1]
        self.assertGreaterEqual(float(rule.get("y1")) - float(caption.get("y")), 15)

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

    def test_coincident_primary_and_peer_have_distinct_strokes_and_endpoints(self):
        # P1 to P3 in the dual-circuit example has identical 0.6 s and 55 km endpoints.
        c = example_curves()["curves"][0]
        c.update(length_km=30, next_length_km=25, steps=[dict(stage="Ⅰ段", t_s=0, reach=.7),
                 dict(stage="Ⅱ段", t_s=.6, reach=2), dict(stage="Ⅲ段", t_s=.9, reach=2)],
                 next_steps=[dict(stage="Ⅰ段", t_s=0, reach=.7), dict(stage="Ⅱ段", t_s=.3, reach=1),
                             dict(stage="Ⅲ段", t_s=.6, reach=1)])
        diagrams.coordination_curves({"curves": [c]}, self.path)
        root = self.read()
        lines = root.findall(".//*[@data-distance-km]")
        primary, peer = lines[1], lines[5]
        self.assertEqual(primary.get("y1"), peer.get("y1"))
        self.assertEqual(primary.get("x2"), peer.get("x2"))
        self.assert_monochrome(root)
        self.assertEqual(primary.get("stroke"), "#000")
        self.assertEqual(peer.get("stroke"), "#000")
        self.assertIsNone(primary.get("stroke-dasharray"))
        self.assertTrue(peer.get("stroke-dasharray"))
        self.assertGreater(float(primary.get("stroke-width")), float(peer.get("stroke-width")))
        self.assertEqual(len({l.get("stroke-dasharray") for l in lines[3:]}), 3)
        self.assertEqual([float(l.get("y1")) for l in lines],
                         [388 - 178 * t / .9 for t in (0, .6, .9, 0, .3, .6)])
        self.assertAlmostEqual(float(primary.get("x2")), 711)
        self.assertAlmostEqual(float(peer.get("x1")), 108 + 603 * 30 / 55)
        markers = [m for m in root.findall(".//{*}circle")
                   if m.get("cx") == primary.get("x2") and m.get("cy") == primary.get("y1")]
        self.assertEqual(len({m.get("r") for m in markers}), 2)
        self.assertEqual(markers[-1].get("fill"), "none")
        self.assertIn("同心圆表示多个终点重合", "".join(root.itertext()))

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
        self.assertEqual(curves[-1]["steps"][0]["reach"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "curves.svg"
            diagrams.coordination_curves(dict(curves=curves), path)
            root = ET.parse(path).getroot()
        peer = root.find(".//*[@data-distance-km][@stroke-dasharray]")
        self.assertAlmostEqual(float(peer.get("data-distance-km")), 10 + .72 * 16, delta=2e-5)
        for label in ("甲", "乙", "丙", "运行方式"):
            self.assertIn(label, "".join(root.itertext()))
