"""Three-bus synthetic feeder. No PSASP program or project is used."""
import unittest

from test_protection import _evaluate
from test_relay_book import workbook
from test_relay_review import normalize, coordination, Study


def network(protected=False):
    data = dict(buses=[dict(id="B1", kv=115, pt="110/0.1"), dict(id="B2", kv=115), dict(id="B3", kv=10.5)],
                sources=[dict(id="S", bus="B1", sk_max_mva=2000, sk_min_mva=2000, x0_x1=1, r_x=0)],
                lines=[{"id": "L1", "from": "B1", "to": "B2", "length_km": 50, "x1_ohm_km": 0.4,
                        "x0_ohm_km": 1.2, "r1_ohm_km": 0, "r0_ohm_km": 0, "max_load_a": 300, "ct": "600/5"}],
                transformers=[dict(id="T1", hv="B2", lv="B3", sn_mva=31.5, uk_pct=10.5, vector_group="YNd11",
                                   hv_neutral="solid", x0_x1=1)],
                protections=[dict(id="P1", line="L1", at="B1", types=["overcurrent", "zero_sequence", "distance"])])
    if protected:
        data["protections"].append(dict(id="PT1", transformer="T1", types=["transformer"]))
    return data


class TerminalCoordination(unittest.TestCase):
    def test_transformer_exists_independently_of_relay(self):
        for protected in (False, True):
            with self.subTest(relay=protected):
                model = normalize(network(protected))
                study = Study(model)
                for bus, kind, current in (("B2", "3ph", 2.495), ("B2", "2ph", 2.161),
                                           ("B2", "1ph", 2.498), ("B3", "3ph", 10.286)):
                    self.assertAlmostEqual(study.fault("最大运行方式", bus, kind)["fault_ka"], current, places=3)
                report = coordination.run(model, {})
                entry = report["settings"][0]
                i1, i2, i3 = entry["overcurrent"]["stages"]
                z2 = entry["distance"]["stages"][1]
                self.assertAlmostEqual(i1["iset_ka"], 3.243, places=3)
                self.assertAlmostEqual(i2["iset_ka"], 1.221, places=3)
                self.assertAlmostEqual(z2["zset_ohm"], 0.7 * (20 + 115**2 * 0.105 / 31.5))
                self.assertGreaterEqual(i3["t_s"], i2["t_s"] + 0.3)
                for s in (i2, z2):
                    self.assertEqual(s["partner"], "PT1" if protected else None)
                    self.assertEqual(s["reference_where"]["location"], "B3")
                cell = _evaluate(workbook(entry))
                self.assertAlmostEqual(cell("距离保护", "H3"), z2["zset_ohm"])
                self.assertAlmostEqual(cell("电流保护", "G3"), i2["iset_ka"])
                self.assertEqual(report["ok"], protected)
                if not protected:
                    self.assertIn("T1", str(report["skipped_stages"]))
                    self.assertIn("未完成", str(report["skipped_stages"]))

    def test_terminal_is_sized_by_minimum_two_phase_fault(self):
        raw = network()
        raw["transformers"] = []
        raw["buses"].pop()
        report = coordination.run(normalize(raw), {})
        entry = report["settings"][0]
        i1, i2, i3 = entry["overcurrent"]["stages"]
        self.assertAlmostEqual(i2["iset_ka"], 2.16063879756 / 1.4)
        self.assertLess(i2["iset_ka"], i1["iset_ka"])
        self.assertEqual(i2["reference_where"]["type"], "2ph")
        self.assertGreaterEqual(i3["t_s"], i2["t_s"] + 0.3)
        self.assertAlmostEqual(_evaluate(workbook(entry))("电流保护", "G3"), i2["iset_ka"])

    def test_unprotected_outgoing_line_is_not_an_empty_terminal(self):
        for reverse in (True, False):
            raw = network()
            raw["transformers"] = []
            raw["buses"][2]["kv"] = 115
            ends = ("B3", "B2") if reverse else ("B2", "B3")
            raw["lines"].append({**raw["lines"][0], "id": "L2", "from": ends[0], "to": ends[1]})
            report = coordination.run(normalize(raw), {})
            self.assertFalse(report["ok"])
            for key in ("overcurrent", "distance"):
                stage = report["settings"][0][key]["stages"][1]
                self.assertIn("L2", stage["reason"])
                self.assertEqual(stage["status"], "INCOMPLETE")
                self.assertFalse({"iset_ka", "zset_ohm"} & stage.keys())

    def test_feed_from_lv_or_mv_is_not_a_terminal(self):
        for three_windings in (False, True):
            raw = network()
            raw["protections"][0]["types"] = ["overcurrent", "distance"]
            raw["buses"][2]["kv"] = 230
            tr = raw["transformers"][0]
            tr.update(hv="B3", lv="B2", sn_mva=315)
            if three_windings:
                raw["buses"].append(dict(id="B4", kv=10.5))
                tr.update(mv="B2", lv="B4", vector_group="YNyn0d11", uk_hm_pct=10.5, uk_hl_pct=18, uk_ml_pct=10)
            report = coordination.run(normalize(raw), {})
            entry = report["settings"][0]
            zt = 115**2 / 315 * (0.10 if three_windings else 0.105)
            self.assertFalse(report["ok"])
            self.assertAlmostEqual(entry["distance"]["stages"][1]["zset_ohm"], 0.7 * (20 + zt))
            current = 115 / (3**0.5 * (115**2 / 2000 + 20 + zt))
            self.assertAlmostEqual(entry["overcurrent"]["stages"][1]["iset_ka"], 1.3 * current)

    def test_isolated_live_transformer_buses_do_not_supply_a_zero_constraint(self):
        raw = network()
        raw["buses"].append(dict(id="B4", kv=35))
        raw["transformers"][0].update(mv="B4", vector_group="YNyn0d11", uk_hm_pct=10.5, uk_hl_pct=18, uk_ml_pct=10)
        raw["sources"].extend(dict(raw["sources"][0], id="S" + bus, bus=bus) for bus in ("B3", "B4"))
        raw["protections"][0]["types"] = ["overcurrent", "distance"]
        raw["modes"] = [dict(name="检修", kind="maintenance", out=["T1-M", "T1-L"])]
        entry = coordination.run(normalize(raw), {})["settings"][0]
        self.assertAlmostEqual(entry["overcurrent"]["stages"][1]["iset_ka"], 2.16063879756 / 1.4)
        self.assertIsNone(entry["distance"]["stages"][1]["partner_stage"])

    def test_cut_parallel_line_cannot_turn_into_a_bare_terminal(self):
        raw = network()
        raw["transformers"] = []
        raw["buses"].pop()
        raw["lines"].append(dict(raw["lines"][0], id="L2"))
        raw["protections"][0]["types"] = ["overcurrent", "distance"]
        raw["protections"].append(dict(id="P2B", line="L2", at="B2", types=["distance"]))
        entry = coordination.run(normalize(raw), {})["settings"][0]
        for kind in ("overcurrent", "distance"):
            self.assertEqual(entry[kind]["stages"][1].get("status"), "INCOMPLETE")

    def test_third_winding_infeed_cannot_extend_zone_two_to_the_other_bus(self):
        from pfkit.protection import simulation
        from pfkit.standards.coefficients import Coefficients
        raw = network(True)
        raw["protections"][0]["types"] = ["distance"]
        raw["buses"].append(dict(id="B4", kv=35))
        raw["transformers"][0].update(mv="B4", vector_group="YNyn0d11", uk_hm_pct=10, uk_hl_pct=15, uk_ml_pct=1.5)
        raw["sources"].append(dict(raw["sources"][0], id="S3", bus="B3", sk_max_mva=1000, sk_min_mva=1000))
        model = normalize(raw)
        report = coordination.run(model)
        entry = report["settings"][0]
        stage = entry["distance"]["stages"][1]
        self.assertLess(stage["zset_ohm"], 41.218231)
        self.assertAlmostEqual(_evaluate(workbook(entry))("距离保护", "H3"), stage["zset_ohm"])
        events = simulation.simulate(model, report, [dict(location="B4", type="3ph")], Coefficients())["events"]
        self.assertFalse(any(e.get("protection") == "P1" and e.get("stage") == "距离Ⅱ段"
                             for e in events[0]["sequence"]))
