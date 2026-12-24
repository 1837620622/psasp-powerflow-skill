"""Independent numerical and evidence checks. Packaged synthetic examples only."""
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit.common import Problem, load
from pfkit.modeling.network import normalize
from pfkit.protection import coordination
from pfkit.short_circuit.batch import Study


def example(name="grid-example"):
    return load(SKILL / "assets" / "options" / (name + ".json"))


def settings(model, **options):
    return {r["id"]: r for r in coordination.run(normalize(model), options)["settings"]}


class Ratios(unittest.TestCase):
    def test_units_and_distance_secondary(self):
        raw = example()
        raw["buses"][0]["pt"] = "110 kV / 100 V"
        self.assertEqual(normalize(raw)["buses"][0]["pt"]["ratio"], 1100)
        raw["lines"][0]["ct"] = "0.6 kA/5 A"
        first = settings(raw)["P1"]["distance"]["stages"][0]
        self.assertAlmostEqual(first["zset_sec_ohm"], first["zset_ohm"] * 120 / 1100, places=4)

    def test_no_mixed_dimensions(self):
        for group, key, val in (("buses", "pt", "110 kV/5 A"), ("lines", "ct", "110 kV/100 V"),
                                ("buses", "pt", "600 A/5 A")):
            with self.subTest(val=val), self.assertRaises(Problem):
                raw = example()
                raw[group][0][key] = val
                normalize(raw)


class CoupledReturn(unittest.TestCase):
    def test_grounded_partner_is_one_continuous_loop(self):
        model = normalize(example("grid-mutual-3w-example"))
        study = Study(model)
        # Separate physical-ohm circuit solution, grounded only at A and B.
        for point, total, left, right in ((50, 5.0733766826, 4.1823405198, 0.8927875070),
                                          (85, 3.7665178406, 2.7567709781, 1.0141528827)):
            with self.subTest(point=point):
                r = study.fault("Ⅱ线检修两端接地", f"L1@{point}%", "1ph")
                current = {b["id"]: b["i3i0_ka"] for b in r["branches"]}
                self.assertAlmostEqual(r["i3i0_ka"], total, places=7)
                self.assertAlmostEqual(current["L1#1"], left, places=7)
                self.assertAlmostEqual(current["L1#2"], right, places=7)

    def test_reversing_grounded_line_preserves_the_physical_result(self):
        raw = example("grid-mutual-3w-example")
        raw["lines"][1].update({"from": "B", "to": "A"})
        raw["mutuals"][0]["same_direction"] = False
        study = Study(normalize(raw))
        r = study.fault("Ⅱ线检修两端接地", "L1@85%", "1ph")
        self.assertAlmostEqual(r["i3i0_ka"], 3.7665178406, places=7)


class Reach(unittest.TestCase):
    def test_arbitrary_step_and_first_gap(self):
        from pfkit.protection.overcurrent import scan_reach

        class Query:
            scan_step = 0.18

            def modes_with(self, ids):
                return ["base"]

            def along(self, p, f):
                return f

            def fault(self, mode, spot, kind):
                return spot

            def through(self, p, place, quantity):
                return 0.1 if 0.4 < place < 0.75 else 2.0

        length, _ = scan_reach(Query(), {"line": "L"}, 1, "3ph", "max")
        self.assertAlmostEqual(length, 0.4, places=4)

    def test_step_invariance_and_no_overshoot(self):
        from pfkit.protection.context import Context
        from pfkit.protection.overcurrent import scan_reach
        from pfkit.standards.coefficients import Coefficients
        model = normalize(example())
        for step in [0.05, 0.18, 0.24]:
            with self.subTest(step=step):
                ctx = Context(model, Coefficients(), scan_step=step)
                p = ctx.prot["P1"]
                spot = ctx.along(p, 0.51425)
                limit = ctx.through(p, ctx.fault("最小运行方式", spot, "2ph"))
                length, _ = scan_reach(ctx, p, limit, "2ph", "min")
                self.assertAlmostEqual(length, 0.51425, places=4)
                self.assertEqual(scan_reach(ctx, p, 0.01, "2ph", "min")[0], 1.0)


class ProtectionSelection(unittest.TestCase):
    def test_partial_request_and_permutations_use_the_same_parallel_cut(self):
        raw = example("grid-mutual-3w-example")
        raw["protections"].reverse()
        for selection in (["P1B"], ["P1B", "P2", "P1", "P2B"], None):
            result = settings(raw, **({"protections": selection} if selection else {}))
            with self.subTest(selection=selection):
                self.assertAlmostEqual(result["P1B"]["overcurrent"]["stages"][1]["iset_ka"],
                                       2.15299606798, places=8)
                self.assertAlmostEqual(result["P1B"]["zero_sequence"]["stages"][1]["iset_ka"],
                                       0.876460099, places=7)
                if selection:
                    self.assertEqual(list(result), selection)


class FailureEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.radial, cls.mutual = [coordination.run(normalize(example(name)))
                                 for name in ("grid-example", "grid-mutual-3w-example")]

    def test_full_precision_and_conservative_boundary(self):
        from pfkit.verification.sensitivity import judge
        just_below = judge("灵敏系数", 1.39999999, 1.4)
        self.assertFalse(just_below["ok"])
        self.assertLess(just_below["actual"], just_below["threshold"])
        self.assertLess(just_below["margin"], 0)
        self.assertLess(judge("小于等于", 1.0001, 1, higher=False)["margin"], 0)

    def test_only_the_same_phase_reach_is_counted_once(self):
        for result, count, unique in ((self.radial, 6, 4), (self.mutual, 12, 11)):
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["failed"]), count)
            self.assertEqual(result["finding_count"], unique)
            self.assertEqual(result["duplicate_count"], count - unique)
            indices = [i for f in result["findings"] for i in f["records"]]
            self.assertEqual(sorted(indices), list(range(1, count + 1)))
            for f in result["findings"]:
                self.assertEqual(len(f["records"]), 2 if f["key"] == "I1" else 1)

    def test_independent_ohmic_reference_currents(self):
        def check(result, expected):
            actual = {(f["protection"], f["key"]): f for f in result["findings"]}
            self.assertEqual(set(actual), set(expected))
            for key, (current, pickup) in expected.items():
                with self.subTest(key=key):
                    row = actual[key]
                    self.assertAlmostEqual(row["measured_ka"], current, places=6)
                    self.assertAlmostEqual(row["iset_ka"], pickup, places=6)
                    self.assertLess(row["margin"], 0)
                    if key[1] in ("I1", "I01"):
                        self.assertEqual(row["actual"], 0)
                        self.assertLess(current, pickup)
                        self.assertEqual(row["sample_fraction"], 0.001)
                    else:
                        self.assertAlmostEqual(row["actual"], current / pickup, places=6)
            return actual

        check(self.radial, {("P1", "I02"): (1.423751843, 1.093551913),
                            ("P2", "I1"): (2.716453272, 3.051638848), ("P3", "I1"): (2.716611568, 3.180544625),
                            ("P2", "I2"): (1.890524991, 1.378902508)})
        values = {("P3", "I1"): (3.398524181, 4.08702162), ("P3", "I2"): (2.095394766, 1.779335593),
                  ("P1B", "I01"): (1.069847304, 2.062823610)}
        for pid in ("P1", "P2"):
            values[pid, "I2"] = (2.249293717, 1.957269153)
            values[pid + "B", "I2"] = (1.815834444, 2.152996068)
            values[pid + "B", "I02"] = (0.322783898, 0.876460099)
            values[pid + "B", "I03"] = (0.322783898, 0.3)
        rows = check(self.mutual, values)
        self.assertTrue(rows["P1B", "I2"]["where"]["sequential"])
        self.assertEqual(rows["P2B", "I02"]["where"]["type"], "2phg")

    def test_review_delivery_separates_assumptions_from_results(self):
        import tempfile
        import zipfile
        from openpyxl import load_workbook
        from pfkit.reporting import calculation_book, excel
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "check.xlsx"
            excel.checks_book(self.mutual, report)
            book = load_workbook(report)
            findings = book["异常定位"]
            self.assertEqual(findings.max_row, 12)
            self.assertTrue(findings.auto_filter.ref)
            self.assertEqual(book["方向复核"].max_row, 5)
            labels = list(book["方向复核"].values)
            row = dict(zip(labels[0], next(r for r in labels if r[0] == "P1B"), strict=True))
            self.assertEqual(row["控制方向"], "反向")
            self.assertAlmostEqual(row["原Ⅰ段 / kA"], 2.0628236102, places=6)
            self.assertIn("倒置", row["判断"])
            book.close()
            path = Path(tmp) / "notes.docx"
            calculation_book.setting_book(normalize(example("grid-mutual-3w-example")), self.mutual, path)
            with zipfile.ZipFile(path) as doc:
                xml = doc.read("word/document.xml").decode()
            self.assertIn("合并重复提示后为 11 项", xml)
            self.assertIn("不配合点，未计入通过项", xml)
            self.assertIn("反向", xml)


class RelaySubsets(unittest.TestCase):
    def test_only_report_selected_protections_but_keep_their_grading_checks(self):
        model = normalize(example())
        whole = coordination.run(model)
        subset = coordination.run(model, {"protections": ["P1"]})
        self.assertEqual([s["id"] for s in subset["settings"]], ["P1"])
        for name, field in (("coordination", "upstream"), ("curves", "protection")):
            with self.subTest(name=name):
                self.assertEqual([r for r in whole[name] if r[field] == "P1"], subset[name])

    def test_reclosing_does_not_lose_remote_timing_in_partial_study(self):
        model = normalize(example("grid-mutual-3w-example"))
        subset = coordination.run(model, {"protections": ["P1"]})
        self.assertAlmostEqual(subset["settings"][0]["recloser"]["stages"][0]["t_s"], 1.60)


class RelayTiming(unittest.TestCase):
    def test_non_integral_millisecond_is_not_rounded_before_grading(self):
        change = 0.3004
        result = coordination.run(normalize(example()), {"coefficients": {"dt": change}})
        self.assertFalse([r for r in result["failed"] if "时间级差" in r.get("item", "")])
        self.assertEqual(result["settings"][1]["overcurrent"]["stages"][1]["t_s"], change)

    def test_reclosing_retains_its_computed_minimum(self):
        result = settings(example(), coefficients={"t_arc_min": 1.004})
        stage = result["P1"]["recloser"]["stages"][0]
        self.assertEqual(stage["t_s"], 1.004)


class SequentialModes(unittest.TestCase):
    def test_one_strong_infeed_does_not_mask_a_weaker_sequential_case(self):
        from pfkit.protection.context import Context
        from pfkit.standards.coefficients import Coefficients
        raw = example("grid-mutual-3w-example")
        raw["sources"].append(dict(id="Bfeed", bus="B", sk_max_mva=8000, sk_min_mva=8000, x0_x1=1))
        raw["modes"][1]["out"] = ["Bfeed"]
        ctx = Context(normalize(raw), Coefficients(), modes=["最大运行方式", "最小运行方式"])
        p = ctx.prot["P1B"]
        current, condition = ctx.end_min(p, lambda f: ctx.through(p, f), ["2ph"], "弱馈混合方式")
        self.assertAlmostEqual(current, 1.8158344436, places=7)
        self.assertTrue(condition["sequential"])
        self.assertIn("最小运行方式", condition["mode"])
        self.assertEqual(len(ctx.sequential), 1)

    def test_single_source_disconnected_after_trip_is_explicitly_out_of_scope(self):
        from pfkit.protection.context import Context
        from pfkit.standards.coefficients import Coefficients
        ctx = Context(normalize(example("grid-mutual-3w-example")), Coefficients())
        p = ctx.prot["P1B"]
        current, _ = ctx.end_min(p, lambda f: ctx.through(p, f), ["2ph"], "检修")
        self.assertAlmostEqual(current, 1.8158344436, places=7)
        self.assertEqual([x["status"] for x in ctx.sequential], ["EVALUATED", "EVALUATED", "DEENERGIZED"])
        self.assertNotIn("current_ka", ctx.sequential[-1])
