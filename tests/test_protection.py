"""Grid modeling, short circuit, relay setting, verification and deliverables. Synthetic data only."""
import copy
import json
import math
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.common import Problem, load, verify
from pfkit.modeling import project, topology
from pfkit.modeling.network import load_model, normalize, read_source
from pfkit.protection import coordination
from pfkit.protection.simulation import simulate
from pfkit.reporting import setting_sheet
from pfkit.service import ACTIONS, Service
from pfkit.short_circuit import batch, parser
from pfkit.short_circuit.batch import Study
from pfkit.short_circuit.fault import solve
from pfkit.short_circuit.sequence import Network
from pfkit.standards.coefficients import Coefficients
from pfkit.verification import comparison, theoretical

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
EXAMPLE = SKILL / "assets" / "options" / "grid-example.json"


def demo():
    return {
        "name": "演示", "base_mva": 100,
        "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}, {"id": "C", "kv": 115}, {"id": "C10", "kv": 10.5}],
        "sources": [{"id": "S", "bus": "A", "sk_max_mva": 2000, "sk_min_mva": 1500, "x0_x1": 1.2}],
        "lines": [
            {"id": "L1", "from": "A", "to": "B", "length_km": 30, "r1_ohm_km": 0.17, "x1_ohm_km": 0.4, "x0_x1": 3,
             "max_load_a": 300, "ct": "600/5"},
            {"id": "L2", "from": "B", "to": "C", "length_km": 20, "r1_ohm_km": 0.17, "x1_ohm_km": 0.4, "x0_x1": 3,
             "max_load_a": 200, "ct": "400/5"}],
        "transformers": [{"id": "T1", "hv": "C", "lv": "C10", "sn_mva": 31.5, "uk_pct": 10.5, "vector_group": "YNd11"}],
        "protections": [
            {"id": "P1", "line": "L1", "types": ["overcurrent", "zero_sequence", "distance", "recloser"]},
            {"id": "P2", "line": "L2", "types": ["overcurrent", "zero_sequence", "distance", "recloser"]},
            {"id": "PT1", "transformer": "T1", "types": ["transformer"]}],
    }


class Modeling(unittest.TestCase):
    def test_json_defaults_assumptions_and_ratios(self):
        m = normalize(demo())
        self.assertEqual([x["name"] for x in m["modes"]], ["最大运行方式", "最小运行方式"])
        self.assertTrue(any("X0/X1=3" in a for a in m["assumptions"]))
        self.assertEqual(m["lines"][0]["ct"]["ratio"], 120)
        self.assertEqual(m["buses"][0]["un_kv"], 110)
        self.assertEqual(m["buses"][3]["un_kv"], 10)
        p1 = m["protections"][0]
        self.assertEqual((p1["at"], p1["far"], p1["max_load_a"]), ("A", "B", 300))
        self.assertEqual(m["transformers"][0]["hv_neutral"], "solid")

    def test_csv_folder_with_chinese_headers_and_xlsx(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "参数"
            folder.mkdir()
            (folder / "母线.csv").write_text("编号,基准电压\nA,115\nB,115\n", "utf-8")
            (folder / "线路.csv").write_text("编号,首端,末端,长度,正序电抗,正序电阻\nL1,A,B,10,0.4,0.1\n", "utf-8")
            (folder / "系统电源.csv").write_text("编号,母线,最大短路容量,最小短路容量\nS,A,1000,800\n", "utf-8-sig")
            m = load_model(folder)
            self.assertAlmostEqual(m["lines"][0]["x1_ohm"], 4.0)
            self.assertEqual(m["sources"][0]["sk_min_mva"], 800)
            book = Workbook()
            ws = book.active
            ws.title = "母线"
            ws.append(["编号", "基准电压"])
            ws.append(["A", 37])
            ws2 = book.create_sheet("系统电源")
            ws2.append(["编号", "母线", "最大短路容量"])
            ws2.append(["S", "A", 300])
            path = Path(tmp) / "grid.xlsx"
            book.save(path)
            raw = read_source(path)
            self.assertEqual(normalize(raw)["buses"][0]["un_kv"], 35)

    def test_rejects_bad_models(self):
        cases = []
        bad = demo()
        bad["lines"][0]["to"] = "X"
        cases.append(bad)
        bad = demo()
        bad["buses"].append({"id": "A", "kv": 115})
        cases.append(bad)
        bad = demo()
        bad["lines"][0].pop("x1_ohm_km")
        cases.append(bad)
        bad = demo()
        bad["sources"] = []
        cases.append(bad)
        bad = demo()
        bad["transformers"][0]["vector_group"] = "Qx5"
        cases.append(bad)
        bad = demo()
        bad["modes"] = [{"name": "检修", "kind": "maintenance", "out": ["L9"]}]
        cases.append(bad)
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(Problem):
                normalize(raw)

    def test_topology_reports_islands_and_voltage_conflicts(self):
        raw = demo()
        raw["buses"][2]["kv"] = 37
        raw["modes"] = [{"name": "停线", "kind": "normal", "source_level": "min", "out": ["L1"]}]
        report = topology.check_model(normalize(raw))
        self.assertFalse(report["ok"])
        self.assertTrue(any("电压等级冲突" in e for e in report["errors"]))
        self.assertTrue(any("无电源孤岛" in e for e in report["errors"]))
        self.assertTrue(topology.check_model(normalize(demo()))["ok"])

    def test_candidate_cards_pass_the_lf_reader(self):
        m = normalize(demo())
        with tempfile.TemporaryDirectory() as tmp:
            info = project.write_cards(m, Path(tmp) / "Temp")
            self.assertEqual(info["lf_header"]["bus_count"], 4)
            self.assertEqual(info["lf_header"]["line_count"], 2)
            self.assertFalse(info["verified"])
            self.assertTrue(info["unverified_fields"])
            text = (Path(tmp) / "Temp" / "LF.L1").read_bytes().decode("gb18030")
            self.assertIn("'A',115", text)


class ShortCircuit(unittest.TestCase):
    def setUp(self):
        self.m = normalize(demo())
        self.net = Network(self.m, self.m["modes"][0])

    def test_three_phase_matches_hand_calculation(self):
        zb = 115 ** 2 / 100
        z = complex(0, 0.05) + complex(0.17 * 50, 0.4 * 50) / zb
        expected = 1 / abs(z) * 100 / (math.sqrt(3) * 115)
        r = solve(self.net, "C", "3ph")
        self.assertAlmostEqual(r["fault_ka"], expected, places=9)
        self.assertAlmostEqual(r["sk_mva"], math.sqrt(3) * 115 * expected, places=6)
        self.assertAlmostEqual(solve(self.net, "C", "2ph")["fault_ka"], expected * math.sqrt(3) / 2, places=9)
        for br in r["branches"][:2]:
            self.assertAlmostEqual(br["imax_ka"], expected, places=9)

    def test_ground_faults_and_zero_path(self):
        r1 = solve(self.net, "C", "1ph")
        z1 = self.net.zz(1, "C", "C")
        z0 = self.net.zz(0, "C", "C")
        ib = 100 / (math.sqrt(3) * 115)
        self.assertAlmostEqual(r1["fault_ka"], 3 / abs(2 * z1 + z0) * ib, places=9)
        self.assertAlmostEqual(r1["i3i0_ka"], r1["fault_ka"], places=9)
        neutral = [b for b in r1["branches"] if b["id"] == "T1"][0]
        line = [b for b in r1["branches"] if b["id"] == "L2"][0]
        # Two zero-sequence paths feed the fault: through the line and the transformer neutral.
        self.assertTrue(0 < line["i3i0_ka"] < r1["i3i0_ka"] and 0 < neutral["neutral_3i0_ka"] < r1["i3i0_ka"])
        self.assertGreaterEqual(neutral["neutral_3i0_ka"] + line["i3i0_ka"], r1["i3i0_ka"] - 1e-9)
        raw = demo()
        raw["sources"][0]["grounded"] = False
        raw["transformers"][0]["hv_neutral"] = "open"
        m = normalize(raw)
        r = solve(Network(m, m["modes"][0]), "C", "1ph")
        self.assertEqual(r["fault_ka"], 0)
        self.assertFalse(r["zero_path"])
        r2g = solve(self.net, "C", "2phg")
        self.assertGreater(r2g["fault_ka"], 0)
        self.assertGreater(r2g["i3i0_ka"], 0)

    def test_delta_wye_phase_shift_and_fault_resistance(self):
        r = solve(self.net, "C10", "2ph")
        t1 = [b for b in r["branches"] if b["id"] == "T1"][0]
        self.assertAlmostEqual(t1["j_imax_ka"], r["fault_ka"], places=6)
        self.assertAlmostEqual(t1["imax_ka"], r["fault_ka"] * 10.5 / 115 * 2 / math.sqrt(3), places=6)
        self.assertLess(solve(self.net, "C", "1ph", zf_ohm=50)["fault_ka"], solve(self.net, "C", "1ph")["fault_ka"])

    def test_line_points_modes_and_batch(self):
        study = Study(self.m)
        mid = study.fault("最大运行方式", "L1@50%", "3ph")
        near, far = study.fault("最大运行方式", "A", "3ph"), study.fault("最大运行方式", "B", "3ph")
        self.assertTrue(far["fault_ka"] < mid["fault_ka"] < near["fault_ka"])
        self.assertEqual(study.fault("最大运行方式", "L1@100%", "3ph")["bus"], "B")
        self.assertGreater(study.fault("最大运行方式", "B", "3ph")["fault_ka"],
                           study.fault("最小运行方式", "B", "3ph")["fault_ka"])
        out = batch.run(self.m, {"positions": [50], "zf_ohm": [0, 10]})
        self.assertEqual(out["source"], "theory-python")
        self.assertEqual(len(out["faults"]), 2 * (4 + 2) * 4 * 2)
        with self.assertRaises(Problem):
            batch.run(self.m, {"unknown": 1})

    def test_hand_calc_path_check_and_formulas(self):
        h = theoretical.hand_calc(self.m, "最大运行方式", "C")
        self.assertTrue(h["path_check"]["ok"])
        values = {r["type"]: r["value_ka"] for r in h["currents"]}
        study = Study(self.m)
        for t in ("3ph", "2ph", "1ph", "2phg"):
            self.assertAlmostEqual(values[t], study.fault("最大运行方式", "C", t)["fault_ka"], places=9)

    def test_import_and_compare_keep_sources_separate(self):
        theory = batch.run(self.m, {"modes": ["最大运行方式"], "buses": ["B", "C"], "types": ["3ph", "1ph"]})
        ref = {(r["location"], r["type"]): r for r in theory["faults"]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sc.csv"
            path.write_text("故障母线,故障类型,短路电流(A)\n"
                            f"乙站,三相短路,{ref[('B', '3ph')]['fault_ka'] * 1000 * 1.02:.3f}\n"
                            f"C,单相接地,{ref[('C', '1ph')]['fault_ka'] * 1000:.3f}\n", "utf-8")
            native = parser.read(path, {"columns": {"location": "故障母线", "type": "故障类型", "fault_ka": "短路电流(A)"},
                                        "units": {"current": "A"}, "location_map": {"乙站": "B"},
                                        "type_map": {"三相短路": "3ph", "单相接地": "1ph"}})
        self.assertEqual(native["source"], "psasp-sc-import")
        out = comparison.compare(theory, native, tolerance=0.01, mode="最大运行方式")
        self.assertEqual((out["passed"], out["failed"]), (1, 1))
        self.assertAlmostEqual(out["max_rel_error"], 1 - 1 / 1.02, places=4)
        self.assertTrue(out["hints"])
        with self.assertRaises(Problem):
            comparison.compare(native, theory)


class Settings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = normalize(demo())
        cls.r = coordination.run(cls.m, {"adaptive": True, "directional": True})
        cls.by = {s["id"]: s for s in cls.r["settings"]}

    def test_current_stages_follow_their_formulas(self):
        k = Coefficients()
        p1 = self.by["P1"]["overcurrent"]["stages"]
        p2 = self.by["P2"]["overcurrent"]["stages"]
        study = Study(self.m)
        ik = max(study.fault(m, "B", "3ph")["branches"][0]["imax_ka"] for m in ("最大运行方式", "最小运行方式"))
        self.assertAlmostEqual(p1[0]["iset_ka"], k["krel_i1"] * ik, places=9)
        self.assertAlmostEqual(p1[2]["iset_a"], k["krel_i3"] * k["kss"] / k["kre"] * 300, places=6)
        self.assertGreater(p1[2]["t_s"], p2[2]["t_s"])
        self.assertAlmostEqual(p1[0]["iset_sec_a"], p1[0]["iset_a"] / 120, places=3)
        self.assertTrue(0 < p1[0]["range_min"] <= p1[0]["range_max"] < 1)
        revised = [x for x in self.r["revisions"] if x["protection"] == "P1"]
        self.assertTrue(revised)
        self.assertGreater(revised[0]["after"]["ksen"], revised[0]["before"]["ksen"])

    def test_coordination_checks_and_report_rows(self):
        times = [c for c in self.r["coordination"] if c["item"].endswith("时间级差")]
        self.assertTrue(times and all(c["ok"] for c in times))
        dead = [c for c in self.r["coordination"] if c["item"] == "保护死区" and c["upstream"] == "P2"]
        self.assertTrue(dead and not dead[0]["ok"])
        self.assertFalse(self.r["ok"])
        self.assertTrue(all(c["origin"] == "default" for c in self.r["coefficients"]))
        self.assertTrue(self.r["trace"])

    def test_distance_transformer_recloser_and_options(self):
        d1 = self.by["P1"]["distance"]
        self.assertAlmostEqual(d1["stages"][0]["zset_ohm"], 0.85 * abs(complex(5.1, 12)), places=9)
        self.assertAlmostEqual(d1["k0"]["mag"], 2 / 3, places=9)
        tr = self.by["PT1"]["transformer"]["stages"]
        ie = 31.5 / (math.sqrt(3) * 110)
        self.assertAlmostEqual(tr[0]["iset_ka"], 0.4 * ie, places=9)
        self.assertEqual(self.by["P1"]["recloser"]["stages"][0]["t_s"], 1.0)
        self.assertFalse(self.by["P1"]["recloser"]["stages"][0]["double_fed"])
        self.assertFalse(any(x["needs_direction"] for x in self.by["P1"]["directional"]))
        self.assertEqual(len(self.by["P1"]["adaptive"]), 2)
        custom = coordination.run(self.m, {"coefficients": {"krel_i1": 1.25}, "protections": ["P2"]})
        self.assertAlmostEqual(custom["settings"][0]["overcurrent"]["stages"][0]["iset_ka"] / 1.25,
                               self.by["P2"]["overcurrent"]["stages"][0]["iset_ka"] / 1.3, places=9)
        for bad in ({"coefficients": {"oops": 1}}, {"coefficients": {"krel_i1": 9}}, {"x": 1},
                    {"protections": ["P9"]}):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                coordination.run(self.m, bad)

    def test_example_network_covers_every_protection_type(self):
        m = load_model(EXAMPLE)
        r = coordination.run(m, {})
        kinds = {k for s in r["settings"] for k in s if isinstance(s[k], dict)}
        self.assertTrue({"overcurrent", "zero_sequence", "distance", "transformer", "recloser",
                         "bus_differential", "directional"} - {"directional"} <= kinds)
        gap = [st for s in r["settings"] if s.get("transformer") for st in s["transformer"]["stages"] if st["key"] == "GAP"]
        self.assertTrue(gap)
        upstream = [c for c in r["coordination"] if c["upstream"] == "P1" and c["item"] == "Ⅱ段定值配合"]
        self.assertTrue(upstream and all(c["ok"] for c in upstream))

    def test_reclosing_detects_sources_on_both_sides(self):
        raw = demo()
        raw["generators"] = [{"id": "G", "bus": "B", "sn_mva": 50, "xd2": 0.2}]
        r = coordination.run(normalize(raw), {"protections": ["P1", "P2"]})
        by = {s["id"]: s["recloser"]["stages"][0] for s in r["settings"]}
        self.assertTrue(by["P1"]["double_fed"])
        self.assertFalse(by["P2"]["double_fed"])

    def test_simulation_trips_selectively_and_recloses(self):
        out = simulate(self.m, self.r, [{"location": "L1@50%", "type": "3ph"},
                                        {"location": "L2@80%", "type": "1ph", "permanent": False},
                                        {"location": "C10", "type": "2ph"}], Coefficients())
        e1, e2, e3 = out["events"]
        self.assertEqual(e1["tripped"], ["L1"])
        self.assertTrue(any(s["event"] == "重合闸" for s in e1["sequence"]))
        self.assertIn("后加速", e1["sequence"][-1]["stage"])
        self.assertEqual(e2["sequence"][-1]["event"], "瞬时故障已消失，重合成功")
        self.assertEqual(e3["tripped"], ["T1"])
        self.assertTrue(out["ok"])


def _evaluate(book):
    """Evaluate the simple formulas this tool writes, to prove they reproduce the program values."""
    cache = {}

    def cell(sheet, ref):
        key = (sheet, ref.replace("$", ""))
        if key not in cache:
            value = book[sheet][key[1]].value
            if isinstance(value, str) and value.startswith("="):
                expr = value[1:]
                expr = re.sub(r"'([^']+)'!\$?([A-Z]+)\$?(\d+)", lambda m: f'C("{m.group(1)}","{m.group(2)}{m.group(3)}")', expr)
                expr = re.sub(r'(?<!["A-Z])\b([A-Z]{1,2})(\d+)\b(?!")', lambda m: f'C("{sheet}","{m.group(1)}{m.group(2)}")', expr)
                expr = expr.replace("ABS(", "abs(").replace("MAX(", "max(").replace("COS(", "math.cos(")
                expr = expr.replace("RADIANS(", "math.radians(").replace("1E-9", "1e-9")
                value = eval(expr, {"math": math, "C": cell, "abs": abs, "max": max})  # noqa: S307
            cache[key] = value
        return cache[key]
    return cell


class Deliverables(unittest.TestCase):
    def test_service_setting_writes_sealed_consistent_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "grid.json").write_text(json.dumps(demo(), ensure_ascii=False), "utf-8")
            svc = Service(root)
            for action in ("model", "shortcircuit", "setting", "simulate", "scimport", "sccompare", "scnative"):
                self.assertIn(action, ACTIONS)
            model = svc.call("model", "grid.json", options={"write_cards": True})
            self.assertTrue(model["ok"] and model["psasp_cards"]["files"])
            out = svc.call("setting", "grid.json", options={"adaptive": True})
            run = root / out["run"]
            self.assertTrue(verify(run)["ok"])
            for name in out["files"]:
                self.assertTrue((run / name).is_file(), name)
            book = load_workbook(run / "继电保护整定计算.xlsx")
            cell = _evaluate(book)
            checked = 0
            for title, col, ref in (("电流保护", "G", "H"), ("零序保护", "G", "H"), ("距离保护", "H", "I"),
                                    ("变压器保护", "F", "G")):
                ws = book[title]
                for r in range(2, ws.max_row + 1):
                    value = cell(title, f"{col}{r}")
                    self.assertAlmostEqual(value, ws[f"{ref}{r}"].value, places=6, msg=f"{title}{r}")
                    checked += 1
            self.assertGreater(checked, 15)
            summary = load(run / "summary.json")
            sheet = load_workbook(run / "保护定值单.xlsx").active
            rows = list(sheet.iter_rows(min_row=2, values_only=True))
            self.assertEqual(len(rows), len(setting_sheet.setting_rows(summary)))
            for name in ("整定计算书.docx", "定值编制说明.docx", "计算复核报告.docx"):
                with zipfile.ZipFile(run / name) as z:
                    text = z.read("word/document.xml").decode("utf-8")
                    self.assertIn("<w:body>", text)
                    self.assertNotIn("<w:rPr><w:b/></w:rPr><w:rPr>", text)
            self.assertIn("I(3) = E/|Z1Σ|", (zipfile.ZipFile(run / "计算复核报告.docx").read("word/document.xml")
                                             .decode("utf-8")))
            self.assertFalse(list(run.glob("*.svg")))
            self.assertTrue(out.get("synthetic_diagrams_disabled"))
            self.assertTrue(out.get("native_drawing_checklist"))
            sim = svc.call("simulate", "grid.json", options={"events": [{"location": "L2@50%", "type": "3ph"}]})
            self.assertTrue(sim["ok"])

    def test_native_short_circuit_requires_confirmation_and_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Job").mkdir()
            svc = Service(root)
            with self.assertRaisesRegex(Problem, "--confirm"):
                svc.call("scnative", "Job")
            with patch("pfkit.consent.consume"), self.assertRaises(Problem):
                svc.call("scnative", "Job", confirm=True)

    def test_route_recognizes_protection_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "grid.json").write_text(json.dumps(demo(), ensure_ascii=False), "utf-8")
            svc = Service(root)
            cases = {"按参数表做继电保护整定，出定值单": ["model", "setting"],
                     "算一下短路电流": ["model", "shortcircuit"],
                     "短路电流和PSASP原生结果交叉验证": ["model", "shortcircuit", "scnative", "scimport", "sccompare"],
                     "保护动作仿真": ["model", "simulate"]}
            for text, steps in cases.items():
                with self.subTest(text=text):
                    plan = svc.call("route", options={"request": text})
                    self.assertEqual([s["action"] for s in plan["steps"]], steps)
            plan = svc.call("route", options={"request": "短路电流和PSASP原生结果交叉验证"})
            self.assertTrue(plan["requires_confirmation"])
            (root / "other.json").write_text("{}", "utf-8")
            self.assertEqual(svc.call("route", options={"request": "做整定"})["steps"], [])


class Robustness(unittest.TestCase):
    def test_open_line_end_and_dead_island(self):
        m = normalize(demo())
        mode = dict(m["modes"][0], open_ends=[["L1", "A"]])
        net = Network(m, mode)
        self.assertNotIn("B", net.index)
        m2, node = __import__("pfkit.short_circuit.sequence", fromlist=["split_line"]).split_line(m, "L1", 0.5)
        net2 = Network(m2, dict(m2["modes"][0], open_ends=[["L1", "B"]]))
        self.assertIn(node, net2.index)

    def test_mode_outage_and_deepcopy_isolation(self):
        raw = demo()
        raw["modes"] = [{"name": "全", "kind": "max"}, {"name": "主变检修", "kind": "maintenance", "out": ["T1"]}]
        m = normalize(raw)
        before = copy.deepcopy(m)
        batch.run(m, {"positions": [30]})
        self.assertEqual(m, before)
        r = batch.run(m, {"modes": ["主变检修"], "buses": ["C10"]})
        self.assertEqual(r["faults"], [])
        self.assertTrue(r["skipped"])


MUTUAL = SKILL / "assets" / "options" / "grid-mutual-3w-example.json"


def double_line():
    return {
        "base_mva": 100,
        "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}],
        "lines": [{"id": "L1", "from": "A", "to": "B", "length_km": 30, "x1_ohm_km": 0.4, "x0_ohm_km": 1.2},
                  {"id": "L2", "from": "B", "to": "A", "length_km": 30, "x1_ohm_km": 0.4, "x0_ohm_km": 1.2}],
        "mutuals": [{"id": "M", "pair": ["L1", "L2"], "x0m_ohm_km": 0.5}],
        "sources": [{"id": "S", "bus": "A", "sk_max_mva": 2000}, {"id": "S2", "bus": "B", "sk_max_mva": 1000}],
        "modes": [{"name": "全", "kind": "max"},
                  {"name": "L2检修接地", "kind": "maintenance", "out": ["L2"], "grounded_out": ["L2"]},
                  {"name": "L2检修", "kind": "maintenance", "out": ["L2"]}],
    }


class StandardsAndExtensions(unittest.TestCase):
    def test_sensitivity_bands_follow_dlt584_2017(self):
        k = Coefficients()
        for key in ("ksen_i2", "ksen_0_2", "ksen_z2"):
            self.assertEqual([k.required(key, km) for km in (10, 20, 35, 50, 80)], [1.5, 1.5, 1.4, 1.4, 1.3])
        self.assertEqual(k["krel_0_1"], 1.3)
        self.assertEqual(k["i0_last_max_a"], 300)
        with self.assertRaises(Problem):
            Coefficients({"krel_9": 1})

    def test_mutual_coupling_driving_point_impedance(self):
        m = normalize(double_line())
        self.assertFalse(m["mutuals"][0]["same_direction"])  # L2 is entered from B to A
        zb = 115 ** 2 / 100
        z0, zm = 36j / zb, 15j / zb
        za, zbb = 100j / 2000, 100j / 1000
        study = Study(m)
        for mode, zl in (("全", (z0 + zm) / 2), ("L2检修接地", z0 - zm * zm / z0), ("L2检修", z0)):
            net, _ = study.network(mode)
            expect = zbb * (za + zl) / (zbb + za + zl)
            self.assertAlmostEqual(net.zz(0, "B", "B"), expect, places=10)

    def test_mutual_split_keeps_current_balance(self):
        m = normalize(double_line())
        r = Study(m).fault("全", "L1@40%", "1ph")
        parts = {b["id"]: b for b in r["branches"]}
        self.assertEqual(set(parts), {"L1#1", "L1#2", "L2#1", "L2#2"})
        self.assertAlmostEqual(parts["L1#1"]["i3i0_ka"] + parts["L1#2"]["i3i0_ka"], r["i3i0_ka"], delta=0.02 * r["i3i0_ka"])
        self.assertAlmostEqual(parts["L2#1"]["i3i0_ka"], parts["L2#2"]["i3i0_ka"], places=6)

    def test_mutual_validation(self):
        for change in ({"pair": ["L1"]}, {"pair": ["L1", "L9"]}, {"x0m_ohm_km": 2.0}):
            raw = double_line()
            raw["mutuals"][0].update(change)
            with self.subTest(change=change), self.assertRaises(Problem):
                normalize(raw)
        raw = double_line()
        raw["modes"][2]["grounded_out"] = ["L1"]
        with self.assertRaises(Problem):
            normalize(raw)

    def test_three_winding_star_equivalent_and_fault(self):
        raw = load(MUTUAL)
        m = normalize(raw)
        t = m["transformers3"][0]
        self.assertEqual(t["star_uk_pct"], {"H": 10.75, "M": -0.25, "L": 6.75})
        self.assertEqual({x["id"] for x in m["transformers"]}, {"T1-H", "T1-M", "T1-L"})
        self.assertTrue(topology.check_model(m)["ok"])
        net, _ = Study(m).network("最大运行方式")
        z_c = net.zz(1, "C", "C")
        expect = z_c + (10.75 + 6.75) / 100 * 100 / 50 * 1j
        self.assertAlmostEqual(net.zz(1, "C10", "C10").imag, expect.imag, places=3)
        # The delta tertiary closes a zero-sequence path at the star point: a 35 kV ground fault has no
        # zero-sequence current (35 kV neutral open), while a 110 kV ground fault sees the YN winding.
        self.assertIsNone(net.zz(0, "C35", "C35"))
        self.assertIsNotNone(net.zz(0, "C", "C"))
        sim = simulate(m, coordination.run(m), [{"location": "C35", "type": "1ph"}], Coefficients())
        self.assertIn("故障电流近似为零", sim["events"][0]["sequence"][0]["event"])

    def test_ring_is_opened_and_weak_end_uses_sequential_tripping(self):
        m = normalize(load(MUTUAL))
        r = coordination.run(m)
        cuts = {(c["upstream"], c["downstream"]) for c in r["cut_points"]}
        self.assertEqual(cuts, {("P1", "P2B"), ("P2", "P1B")})
        by = {s["id"]: s for s in r["settings"]}
        self.assertTrue(by["P1B"]["overcurrent"]["stages"][0]["skipped"])
        self.assertIn("弱馈", by["P1B"]["overcurrent"]["stages"][0]["reason"])
        self.assertTrue(by["P1B"]["overcurrent"]["stages"][1]["where"].get("sequential"))
        self.assertTrue(any("不配合点" == c["item"] for c in r["coordination"]))
        z1 = by["P1"]["zero_sequence"]["stages"][0]
        self.assertIn("检修两端接地", z1["where"]["mode"])
        self.assertTrue(all("swing_block" in s for s in by["P1"]["distance"]["stages"]))

    def test_simulation_direction_and_faulted_loops(self):
        m = normalize(load(MUTUAL))
        r = coordination.run(m)
        events = [{"location": "B", "type": "1ph"}, {"location": "L1@30%", "type": "2phg"},
                  {"location": "L2@50%", "type": "1ph", "mode": "最小运行方式"}]
        sim = simulate(m, r, events, Coefficients())
        self.assertNotIn("L3", sim["events"][0]["tripped"])
        self.assertEqual(sim["events"][1]["tripped"], ["L1"])
        self.assertEqual(sim["events"][2]["tripped"], ["L2"])
        self.assertTrue(sim["ok"])
        ex = normalize(load(EXAMPLE))
        sim = simulate(ex, coordination.run(ex), [{"location": "L1@50%", "type": "1ph"}], Coefficients())
        self.assertEqual(sim["events"][0]["tripped"], ["L1"])

    def test_unprotected_fault_is_not_reported_as_isolated(self):
        m = normalize(load(EXAMPLE))
        sim = simulate(m, coordination.run(m), [{"location": "A", "type": "3ph"}], Coefficients())
        self.assertFalse(sim["events"][0]["isolated"])
        self.assertFalse(sim["ok"])

    def test_cards_number_parallel_circuits(self):
        m = normalize(load(MUTUAL))
        with tempfile.TemporaryDirectory() as tmp:
            out = project.write_cards(m, Path(tmp) / "cards")
            rows = (Path(tmp) / "cards" / "LF.L2").read_bytes().decode("gb18030").splitlines()
            self.assertEqual([r.split(",")[3] for r in rows[:2]], ["1", "2"])
            self.assertTrue(out["omitted"])


if __name__ == "__main__":
    unittest.main()
