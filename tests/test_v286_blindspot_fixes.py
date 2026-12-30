"""Regression tests for the v2.8.6 blind-spot audit fixes (M-1, M-2, L-1 to L-5)."""
from __future__ import annotations

from io import BytesIO
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "psasp-powerflow"
SCRIPTS = SKILL / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from openpyxl import load_workbook  # noqa: E402

from pfkit import scratch, workspace_mgr  # noqa: E402
from pfkit.common import Problem  # noqa: E402
from pfkit.modeling.network import normalize  # noqa: E402
from pfkit.protection import advanced, coordination  # noqa: E402
from pfkit.protection.context import Context  # noqa: E402
from pfkit.reporting import excel, latex, setting_sheet  # noqa: E402
from pfkit.short_circuit.batch import Study  # noqa: E402
from pfkit.standards.coefficients import Coefficients  # noqa: E402


def busdiff_raw(*, transformer=True, line_load=True, protection_load=None):
    line = {"id": "L1", "from": "A", "to": "B", "length_km": 30,
            "r1_ohm_km": 0.17, "x1_ohm_km": 0.4, "x0_x1": 3}
    if line_load:
        line.update(max_load_a=300, ct="600/5")
    protection = {"id": "PBUS", "bus": "B", "types": ["bus_differential"], "ct": "600/5"}
    if protection_load is not None:
        protection["max_load_a"] = protection_load
    raw = {"name": "busdiff", "base_mva": 100,
           "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}, {"id": "L", "kv": 10.5}],
           "sources": [{"id": "S", "bus": "A", "sk_max_mva": 2000, "sk_min_mva": 1500, "x0_x1": 1.2}],
           "lines": [line],
           "protections": [protection, {"id": "P1", "line": "L1", "types": ["overcurrent"]}]}
    if transformer:
        raw["transformers"] = [{"id": "T1", "hv": "B", "lv": "L", "sn_mva": 180, "uk_pct": 10.5,
                                "vector_group": "YNd11"}]
    return raw


class BusDifferentialTransformers(unittest.TestCase):
    def test_m1_transformer_through_fault_and_rated_current_are_counted(self):
        model = normalize(busdiff_raw())
        ctx = Context(model, Coefficients())
        block = advanced.bus_differential(ctx, ctx.prot["PBUS"])
        stage = block["stages"][0]
        fault = Study(model).fault("最大运行方式", "L", "3ph")
        through = next(b["imax_ka"] for b in fault["branches"] if b["id"] == "T1")
        self.assertAlmostEqual(through, 2.4759103984483093, places=6)
        self.assertAlmostEqual(stage["values"]["Ik_ext_max_ka"], through, places=9)
        rated_a = 180 / (math.sqrt(3) * ctx.buses["B"]["un_kv"]) * 1000
        self.assertAlmostEqual(stage["values"]["IL_max_a"], max(300.0, rated_a), places=6)
        krel = Coefficients()["krel_bus"]
        expected = krel * max(0.1 * through, max(300.0, rated_a) / 1000)
        self.assertAlmostEqual(stage["iset_ka"], expected, places=9)

    def test_m1_bus_protection_max_load_is_honoured(self):
        model = normalize(busdiff_raw(protection_load=2000))
        ctx = Context(model, Coefficients())
        stage = advanced.bus_differential(ctx, ctx.prot["PBUS"])["stages"][0]
        self.assertAlmostEqual(stage["values"]["IL_max_a"], 2000.0)
        self.assertAlmostEqual(stage["iset_ka"], Coefficients()["krel_bus"] * 2.0, places=9)

    def test_m1_zero_pickup_can_never_pass(self):
        block = advanced.bus_differential(Context(normalize(busdiff_raw(transformer=False, line_load=False)),
                                                 Coefficients()), {"id": "PBUS", "bus": "B"})
        stage = block["stages"][0]
        self.assertEqual(stage["iset_ka"], 0.0)
        self.assertFalse(block["ok"])
        self.assertTrue(all(not c["ok"] for c in stage["checks"]))
        self.assertIn("为零", block["suggestions"][0])

    def test_m1_three_winding_transformer_uses_winding_branch_current(self):
        raw = json.loads((SKILL / "assets/options/grid-mutual-3w-example.json").read_text("utf-8"))
        raw["protections"].append({"id": "PBUS", "bus": "C", "types": ["bus_differential"], "ct": "600/5"})
        model = normalize(raw)
        ctx = Context(model, Coefficients())
        block = advanced.bus_differential(ctx, ctx.prot["PBUS"])
        stage = block["stages"][0]
        tr = ctx.transformers["T1"]
        best = max(ctx.tr_side(tr, ctx.study.fault(mode, other, "3ph"), "hv")
                   for mode in ctx.modes_with(["T1"]) for other in ("C35", "C10"))
        self.assertGreater(best, 1.0)
        self.assertAlmostEqual(stage["values"]["Ik_ext_max_ka"], best, places=9)
        self.assertTrue(block["ok"])


class ShiftConflicts(unittest.TestCase):
    @staticmethod
    def _model(*groups):
        return normalize({"name": "shift", "base_mva": 100,
                          "buses": [{"id": "H", "kv": 115}, {"id": "L", "kv": 10.5}],
                          "sources": [{"id": "S", "bus": "H", "sk_max_mva": 2000, "sk_min_mva": 1500}],
                          "transformers": [{"id": f"T{k}", "hv": "H", "lv": "L", "sn_mva": 31.5,
                                            "uk_pct": 10.5, "vector_group": g} for k, g in enumerate(groups)]})

    def test_m2_conflicting_clock_numbers_are_rejected(self):
        with self.assertRaisesRegex(Problem, "接线组别"):
            Study(self._model("YNd11", "YNd1")).network("最大运行方式")
        net, _ = Study(self._model("YNd11", "YNd11")).network("最大运行方式")
        self.assertEqual(net.shift_conflicts, [])

    def test_m2_builtin_examples_have_no_shift_conflicts(self):
        for name in ("grid-example.json", "grid-pass.json",
                     "grid-mutual-3w-example.json", "grid-mutual-3w-pass.json"):
            model = normalize(json.loads((SKILL / "assets/options" / name).read_text("utf-8")))
            study = Study(model)
            for mode in model["modes"]:
                self.assertEqual(study.network(mode["name"])[0].shift_conflicts, [], (name, mode["name"]))


class PrivacyBomUtf16(unittest.TestCase):
    def test_l1_malformed_bom_utf16_tail_still_scanned(self):
        secret = "C:" + "\\" + "Users" + "\\" + "Alice" + "\\" + "secret.docx"
        body = ("潮流计算正常中文说明" * 300 + " " + secret).encode("utf-16-le")
        for name, data in (("valid", b"\xff\xfe" + body),
                           ("lone-surrogate", b"\xff\xfe" + body + b"\x00\xd8"),
                           ("odd-tail", b"\xff\xfe" + body + b"\x41")):
            with self.subTest(name=name), self.assertRaisesRegex(Problem, "隐私"):
                workspace_mgr._check_privacy_bytes(data, name)
        clean = ("潮流计算正常中文说明" * 300).encode("utf-16-le")
        workspace_mgr._check_privacy_bytes(b"\xff\xfe" + clean + b"\x41", "clean")


class EnvSanitize(unittest.TestCase):
    def test_l3_psasp_credentials_are_stripped(self):
        raw = {"PATH": "/bin", "PSASP_WORKSPACE": "/w", "PSASP_HELPER_WORKSPACE": "/h",
               "PSASP_MATPOWER_DATA": "/m", "PSASP_SC_MODE": "x",
               "PSASP_TOKEN": "t", "PSASP_API_KEY": "k", "psasp_password": "p"}
        clean = scratch._sanitize_env(raw)
        for drop in ("PSASP_TOKEN", "PSASP_API_KEY", "psasp_password"):
            self.assertNotIn(drop, clean)
        for keep in ("PATH", "PSASP_WORKSPACE", "PSASP_HELPER_WORKSPACE",
                     "PSASP_MATPOWER_DATA", "PSASP_SC_MODE"):
            self.assertIn(keep, clean)


class PilotDifferentialUngrounded(unittest.TestCase):
    def test_l4_midpoint_ground_lookup_skipped_without_zero_sequence_path(self):
        raw = {"name": "ungrounded", "base_mva": 100,
               "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 10.5}, {"id": "C", "kv": 10.5}],
               "sources": [{"id": "S", "bus": "A", "sk_max_mva": 2000, "sk_min_mva": 1500, "x0_x1": 1.2}],
               "transformers": [{"id": "T1", "hv": "A", "lv": "B", "sn_mva": 31.5, "uk_pct": 10.5,
                                 "vector_group": "YNd11"}],
               "lines": [{"id": "L1", "from": "B", "to": "C", "length_km": 10, "r1_ohm_km": 0.17,
                          "x1_ohm_km": 0.4, "x0_x1": 3, "rated_a": 400, "ct": "600/5"}],
               "protections": [{"id": "P1", "line": "L1", "types": ["pilot_differential"]}]}
        result = coordination.run(normalize(raw), {})
        block = result["settings"][0]["pilot_differential"]
        stage = block["stages"][0]
        self.assertIsNone(stage["values"]["Ik_1ph_min_ka"])
        self.assertTrue(any("单相接地" in note for note in block["notes"]))
        self.assertTrue(stage["checks"])


class WindingNeutral(unittest.TestCase):
    @staticmethod
    def _two(group, **extra):
        return normalize({"name": "neutral", "base_mva": 100,
                          "buses": [{"id": "H", "kv": 115}, {"id": "L", "kv": 10.5}],
                          "sources": [{"id": "S", "bus": "H", "sk_max_mva": 2000, "sk_min_mva": 1500}],
                          "transformers": [dict({"id": "T", "hv": "H", "lv": "L", "sn_mva": 31.5,
                                                 "uk_pct": 10.5, "vector_group": group}, **extra)]})

    def test_l5_non_grounded_winding_rejects_explicit_neutral(self):
        for group, extra in (("Yd11", {"hv_neutral": "solid"}),
                             ("Yd11", {"hv_neutral": {"ohm": 10}}),
                             ("Dy11", {"lv_neutral": "solid"}),
                             ("Yy0", {"lv_neutral": "solid"})):
            with self.subTest(group=group, extra=extra), self.assertRaisesRegex(Problem, "中性点"):
                self._two(group, **extra)
        self._two("Yd11")
        self._two("YNd11", hv_neutral="solid")
        self._two("Dyn11", lv_neutral="solid")

        raw = {"name": "neutral3", "base_mva": 100,
               "buses": [{"id": "H", "kv": 115}, {"id": "M", "kv": 37}, {"id": "L", "kv": 10.5}],
               "sources": [{"id": "S", "bus": "H", "sk_max_mva": 2000, "sk_min_mva": 1500}],
               "transformers": [{"id": "T1", "hv": "H", "mv": "M", "lv": "L", "sn_mva": 50,
                                 "uk_hm_pct": 10.5, "uk_hl_pct": 17.5, "uk_ml_pct": 6.5,
                                 "vector_group": "YNyn0d11", "mv_neutral": "open"}]}
        normalize(raw)
        for group, key in (("Yyn0d11", "hv_neutral"), ("Yy0d11", "mv_neutral")):
            raw2 = json.loads(json.dumps(raw))
            raw2["transformers"][0].update(vector_group=group, **{key: "solid"})
            with self.subTest(key=key), self.assertRaisesRegex(Problem, "中性点"):
                normalize(raw2)


class ControlCharacterExports(unittest.TestCase):
    def test_l2_excel_cells_sheets_and_headers_are_cleaned(self):
        book = excel.new_book()
        ws = excel.sheet(book, "表\x0c名:1", [("列\x0b名", "k")], [dict(k="值\x0cx")])
        self.assertEqual(ws.title, "表名_1")
        self.assertEqual(ws["A1"].value, "列名")
        self.assertEqual(ws["A2"].value, "值x")
        stream = BytesIO()
        book.save(stream)
        stream.seek(0)
        load_workbook(stream)

        raw = {"name": "演示\x0b", "base_mva": 100,
               "buses": [{"id": "A", "name": "母线\x0c甲", "kv": 115}, {"id": "B", "kv": 115}],
               "sources": [{"id": "S", "bus": "A", "sk_max_mva": 1000, "sk_min_mva": 800}],
               "lines": [{"id": "L1", "from": "A", "to": "B", "length_km": 10,
                          "r1_ohm_km": 0.17, "x1_ohm_km": 0.4}]}
        stream = BytesIO()
        excel.model_book(normalize(raw), stream)
        stream.seek(0)
        self.assertEqual(load_workbook(stream)["母线"]["B2"].value, "母线甲")

    def test_l2_direct_setting_sheet_rows_and_latex_are_cleaned(self):
        stage = dict(stage="Ⅰ段", key="I1", iset_ka=0.5, iset_a=500, t_s=0,
                     values=dict(Ik_max_ka=1.0), basis="依据\x0c含\x0b控制符", checks=[])
        setting = dict(settings=[dict(id="P", line="L1", overcurrent=dict(name="电流保护", stages=[stage]))],
                       coefficients=Coefficients().table(), skipped=[], skipped_stages=[])
        stream = BytesIO()
        setting_sheet.calculation_book(setting, stream)
        stream.seek(0)
        self.assertEqual(load_workbook(stream)["电流保护"]["M2"].value, "依据含控制符")

        stream = BytesIO()
        setting_sheet.setting_sheet(setting, stream)
        stream.seek(0)
        self.assertEqual(load_workbook(stream).worksheets[0]["L2"].value, "依据含控制符")

        self.assertEqual(latex.escape_tex("标\x0c题\x0b"), "标题")
        table = latex.booktabs_table(["A\x0c"], [["v\x0b1"]], caption="表\x0c题", label="t:x")
        self.assertIn("表题", table)
        self.assertIn("v1", table)
        self.assertNotIn("\x0c", table)
        self.assertNotIn("\x0b", table)


if __name__ == "__main__":
    unittest.main()
