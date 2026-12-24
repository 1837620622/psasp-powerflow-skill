"""Regression tests for zeroed exports, keyed comparisons and workbook formulas."""
import copy
import re
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import audit
from pfkit.common import Problem, digest


class ExportChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.r = dict(
            source="psasp-import", converged=True, input_hash="synthetic",
            base_mva=100, summary={"loss_mw": 1},
            buses=[dict(id="1", name="北,站", vm=1.005, deg=0, pd=0, qd=0),
                   dict(id="2", name="南站", vm=.981, deg=-.71, pd=50, qd=0)],
            branches=[dict(id="L1", i="1", j="2", pi=51, qi=7, pj=-50, qj=-8,
                           loss=1, load_pct=None)],
        )

    def compare(self, body, *, suffix=".csv", **opts):
        path = self.folder / ("report" + suffix)
        if suffix == ".xlsx":
            book = Workbook()
            for values in body:
                book.active.append(values)
            book.save(path)
            book.close()
        else:
            path.write_text(body, encoding="utf-8-sig")
        result = audit.audit_export(path, self.r, opts)
        self.assertEqual(result["source_sha256"], digest(path))
        return result

    def test_columns_required_for_buses_and_branches(self):
        for table, text, fields in (
            ("buses", "id,vm,pg,qg,pd,qd\n1,1.005,0,0,0,0\n2,.981,0,0,0,0\n",
             "vm deg kv pg qg pd qd"),
            ("branches", "id,pi,qi,pj,qj,loss\nL1,51,0,0,0,0\n",
             "pi qi pj qj loss load_pct"),
        ):
            for options in ({}, {"columns": {}}, {"columns": None}):
                with self.subTest(table=table, options=options):
                    with self.assertRaisesRegex(Problem, "columns") as err:
                        self.compare(text, table=table, **options)
                    for field in fields.split():
                        self.assertIn(field, str(err.exception))

    def test_unchecked_columns_show_unverified_zero_power(self):
        self.r["buses"][0].update(pg=51, qg=7)
        self.r["buses"][1].update(pg=0, qg=0, qd=8)
        data = "id,vm,pg,qg,pd,qd,note\n1,1.005,0,0,0,0,A\n2,.981,0,0,0,0,B\n"
        part = self.compare(data, columns={"vm": "vm"})
        self.assertEqual(part["checked"], 2)
        self.assertEqual(part["unchecked_columns"], ["pg", "qg", "pd", "qd"])
        full = self.compare(data, columns={f: f for f in ("vm", "pg", "qg", "pd", "qd")})
        self.assertFalse(full["ok"])
        self.assertEqual(full["status"], "ZERO_COLUMN")
        self.assertEqual(full["unchecked_columns"], [])
        self.assertEqual(full["zero_fields"], ["pg", "qg", "pd", "qd"])

    def test_unchecked_columns_only_shared_numeric_headers(self):
        data = [["id", "有功", "pi", "PJ", "load_pct", "other"],
                ["L1", 51, 0, 0, None, 7]]
        part = self.compare(data, suffix=".xlsx", table="branches", columns={"pi": "有功"})
        self.assertEqual(part["unchecked_columns"], ["pi", "PJ"])
        self.assertEqual(self.compare("", columns={"vm": "vm"})["unchecked_columns"], [])

    def test_zero_modes_and_missing(self):
        for ext in (".csv", ".xlsx"):
            for data, status in (
                ([], "EMPTY"),
                ([["1", None, None], ["2", None, None]], "EMPTY"),
                ([["1", 0, 0], ["2", 0, 0]], "ALL_ZERO"),
                ([["1", 0, 0], ["2", 0, -.71]], "ZERO_COLUMN"),
                ([["1", 1.005, 0], ["2", 0, -.71]], "PARTIAL_ZERO"),
                ([["1", 1.005, 0], ["2", .981, -.71]], "MATCH"),
                ([["2", 0, 0]], "MISMATCH"),
                ([["1", None, 0], ["2", 0, 0]], "MISMATCH"),
                ([["1", 0, 0], ["2", 0, 0], ["1", 1.005, 0]], "MISMATCH"),
            ):
                rows = [["id", "vm", "deg"], *data]
                payload = rows if ext == ".xlsx" else "\n".join(
                    ",".join("" if v is None else str(v) for v in row) for row in rows)
                with self.subTest(ext=ext, data=data, status=status):
                    report = self.compare(payload, suffix=ext, columns=dict(vm="vm", deg="deg"))
                    self.assertEqual(report["status"], status, report)
                    self.assertEqual(report["ok"], status == "MATCH")
                    if status == "ZERO_COLUMN":
                        self.assertEqual(report["zero_fields"], ["vm"])

    def test_blank_and_legitimate_zero(self):
        self.assertEqual(self.compare("", columns={"vm": "vm"})["status"], "EMPTY")
        self.assertEqual(self.compare([], suffix=".xlsx", columns={"vm": "vm"})["status"], "EMPTY")
        r = self.compare("id,q\n2,0\n1,-0.00\n", columns={"qd": "q"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["field_stats"]["qd"]["unexpected_zeros"], 0)

    def test_key_errors(self):
        result = self.compare("id,vm\n1,1.005\n1,1.005\n3,0\n,0\n", columns={"vm": "vm"})
        self.assertEqual({i["code"] for i in result["issues"]},
                         {"DUPLICATE", "UNKNOWN", "MISSING_KEY", "MISSING_ID"})
        self.assertFalse(result["ok"])

    def test_wrong_column(self):
        for text in ("id,KV\n1,0\n", "id,vm,vm\n1,0,0\n", "name,vm\n1,0\n"):
            with self.subTest(text=text), self.assertRaises(Problem):
                self.compare(text, columns={"vm": "vm"})
        r = self.compare("id,vm\n1,0\n2,0,9\n", columns={"vm": "vm"})
        self.assertEqual(r["status"], "MISMATCH")
        self.assertIn("EXTRA_COLUMNS", [v["code"] for v in r["issues"]])

    def test_localized_name_and_mapping(self):
        content = '作业 投运前\n母线;电压\n南站;98.1\n"北,站";100.5\n'
        path = self.folder / "cn.csv"
        path.write_bytes(content.encode("gb18030"))
        report = audit.audit_export(path, self.r, dict(
            header=2, id_column="母线", key="name", columns={"vm": "电压"}, scale={"vm": .01}))
        self.assertTrue(report["ok"], report)
        self.assertTrue(self.compare("id\tvm\n1\t1.005\n2\t.981\n", suffix=".tsv", columns={"vm": "vm"})["ok"])

    def test_rounding_and_scale(self):
        data = "id,x\n1,100\n2,98\n"
        opts = dict(columns=dict(vm="x"), scale=dict(vm=.01), atol=0)
        self.assertFalse(self.compare(data, **opts)["ok"])
        self.assertTrue(self.compare(data, decimals={"vm": 0}, **opts)["ok"])
        self.assertFalse(self.compare(data.replace(",98", ",99"), decimals={"vm": 0},
                                      **opts)["ok"])
        self.r["buses"][1]["qd"] = .004
        self.assertTrue(self.compare("id,qd\n1,0\n2,0\n", columns={"qd": "qd"},
                                     decimals={"qd": 2})["ok"])
        self.assertTrue(self.compare("id,to\nL1,.5", table="branches",
                                     columns={"pj": "to"}, scale={"pj": -100})["ok"])

    def test_decimal_scale_and_absolute_boundary(self):
        self.r["buses"][0]["pd"] = .3
        scaled = self.compare("id,pd\n1,3\n2,500\n", columns={"pd": "pd"},
                              scale={"pd": .1}, atol=0)
        self.assertTrue(scaled["ok"], scaled)
        scaled = self.compare("id,pd\n1,3D+0\n2,5e2\n", columns={"pd": "pd"},
                              scale={"pd": .1}, atol=0)
        self.assertTrue(scaled["ok"], scaled)

    def test_decimal_just_outside_tolerance_must_not_pass(self):
        for x, atol, decimals in (("1.00500000000000000001", 0, {}),
                                  ("1.0050000000000002", 1e-17, {}),
                                  ("1.0100000000000000001", 0, {"vm": 2})):
            with self.subTest(value=x):
                result = self.compare(f"id,vm\n1,{x}\n2,.981\n",
                                      columns={"vm": "vm"}, atol=atol, decimals=decimals)
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["issues"][0]["code"], "DIFFERENCE")

    def test_export_zero_outside_exact_threshold(self):
        self.r["buses"][0]["qd"] = 0.00010000000000000002
        result = self.compare("id,qd\n1,0\n2,0\n", columns={"qd": "qd"}, atol=.0001)
        self.assertEqual(result["status"], "ALL_ZERO")
        self.r["buses"][0]["qd"] = .0001
        self.assertTrue(self.compare("id,qd\n1,0\n2,0\n", columns={"qd": "qd"}, atol=.0001)["ok"])
        self.r["buses"][0]["qd"] = 0
        invalid = self.compare("id,qd\n1,1e-900\n2,0\n", columns={"qd": "qd"}, atol=0)
        self.assertEqual(invalid["status"], "MISMATCH")

    def test_diff_large_integer_units_not_lost_to_float_conversion(self):
        self.r["buses"][0]["qd"] = 2**53
        other = copy.deepcopy(self.r)
        other["buses"][0]["qd"] += 1
        report = audit.diff(self.r, other)
        self.assertEqual(report["changed"], 1)
        self.assertEqual(report["differences"][0]["delta"], 1)

    def test_bad_settings(self):
        for options in (dict(atol=-1), dict(scale={"vm": 0}), dict(decimals={"vm": 2.5}),
                        dict(decimals={"vm": -1}), dict(scale={"kV": 100}), dict(sheet="xyz"),
                        dict(columns={"vm": "id"}), dict(header=0), dict(comluns={"vm": "x"})):
            options.setdefault("columns", {"vm": "vm"})
            with self.subTest(options=options), self.assertRaises(Problem):
                self.compare("id,vm\n1,1.005\n2,.981\n", **options)

    def test_no_cached_formula_evidence(self):
        content = [["id", "vm"], [1, "=1+0.005"], [2, 0]]
        r = self.compare(content, suffix=".xlsx", columns={"vm": "vm"})
        self.assertEqual(r["status"], "MISMATCH")
        self.assertIn("FORMULA", [v["code"] for v in r["issues"]])
        with ZipFile(self.folder / "report.xlsx") as src:
            target = self.folder / "with-cache.xlsx"
            with ZipFile(target, "w") as dst:
                for item in src.namelist():
                    raw = src.read(item)
                    if item == "xl/worksheets/sheet1.xml":
                        raw, n = re.subn(rb"</f>(?:<v ?/>|<v></v>)?", b"</f><v>0</v>", raw)
                        self.assertEqual(n, 1)
                    dst.writestr(item, raw)
        cached = audit.audit_export(target, self.r, {"columns": {"vm": "vm"}})
        self.assertEqual(cached["status"], "MISMATCH")
        self.assertIn("FORMULA", [v["code"] for v in cached["issues"]])
        self.assertEqual(self.compare("id,vm\n1,=0\n2,0\n", columns={"vm": "vm"})["status"], "MISMATCH")

    def test_invalid_numbers(self):
        for value in ("?", "NaN", "INF", "#VALUE!", "1e900"):
            with self.subTest(value=value):
                r = self.compare(f"id,vm\n1,{value}\n2,0\n", columns={"vm": "vm"})
                self.assertEqual(r["status"], "MISMATCH")
                self.assertIn("MISSING_OR_INVALID", [v["code"] for v in r["issues"]])
        report = self.compare("id,x\nL1,0", table="branches", columns=dict(load_pct="x"))
        self.assertEqual(report["issues"][0]["code"], "REFERENCE_MISSING")

    def test_own_workbook(self):
        self.r["buses"][1]["id"] = "-1"
        audit.workbook(self.folder, self.r)
        p = self.folder / "results.xlsx"
        for options in ({}, {"sheet": "missing"}):
            with self.assertRaises(Problem):
                audit.audit_export(p, self.r, dict(columns={"vm": "vm"}, **options))
        self.assertTrue(audit.audit_export(
            p, self.r, dict(sheet="Buses", columns={"vm": "vm"}))["ok"])
        self.assertTrue(audit.audit_export(
            p, self.r, dict(table="branches", sheet="Branches", columns={"pi": "pi"}))["ok"])

    def test_diff_default_absolute_tolerances_and_missing_values(self):
        self.r["shunts"] = [dict(id="S1", qi=1)]
        other = copy.deepcopy(self.r)
        other["buses"][0]["vm"] += 1e-11
        other["branches"][0]["qi"] -= 2e-7
        other["shunts"][0]["qi"] += 1e-8
        comparison = audit.diff(self.r, other)
        self.assertEqual(comparison["changed"], 0)
        self.assertEqual(comparison["atol"]["vm"], 1e-9)
        self.assertEqual(comparison["atol"]["qi"], 1e-6)
        other["branches"][0]["load_pct"] = 0
        difference = audit.diff(self.r, other)["differences"]
        self.assertEqual(len(difference), 1)
        self.assertEqual(difference[0]["field"], "load_pct")
        self.assertIsNone(difference[0]["delta"])

    def test_diff_absolute_limits_are_per_field_and_per_call(self):
        self.r["buses"][0].update(vm=1, pd=1e9)
        other = copy.deepcopy(self.r)
        other["buses"][0].update(vm=1.001, pd=1e9 + .0001)
        limits = {"vm": .001}
        report = audit.diff(self.r, other, atol=limits)
        self.assertEqual(limits, {"vm": .001})
        self.assertEqual([d["field"] for d in report["differences"]], ["pd"])
        self.assertEqual(report["atol"]["vm"], .001)
        report["atol"]["pd"] = 1
        self.assertEqual(audit.diff(self.r, other)["changed"], 2)
        other["buses"][0]["vm"] = 1.00000000001
        self.assertEqual(audit.diff(self.r, other, atol={"vm": 0})["changed"], 2)

    def test_diff_reversed_branch_uses_left_field_limit(self):
        other = copy.deepcopy(self.r)
        other["branches"][0].update(i=2, j=1, pi=-50, qi=-8, pj=51.01, qj=7)
        self.assertEqual(audit.diff(self.r, other, atol={"pi": .01})["changed"], 0)
        self.assertEqual(audit.diff(self.r, other, atol={"pj": .01})["changed"], 1)

    def test_diff_rejects_invalid_limits_and_nonfinite_input(self):
        for setting in ([], 0, {"unknown": 1}, {"vm": -1}, {"vm": "1"}, {"vm": True},
                        {"vm": float("nan")}, {"vm": float("inf")}):
            with self.subTest(atol=setting), self.assertRaises(Problem):
                audit.diff(self.r, self.r, atol=setting)
        self.r["buses"][0]["vm"] = float("inf")
        with self.assertRaises(Problem):
            audit.diff(self.r, self.r)

    def test_diff_reversed_endpoints(self):
        other = copy.deepcopy(self.r)
        b = other["branches"][0]
        b.update(i=2, j=1, pi=-50, qi=-8, pj=51, qj=7)
        comparison = audit.diff(self.r, other)
        self.assertEqual(comparison["changed"], 0)
        self.assertEqual(comparison["reversed_branches"], ["L1"])
        b["qi"] = -9
        comparison = audit.diff(self.r, other)
        self.assertEqual(comparison["differences"][0]["field"], "qj")
        self.assertEqual(comparison["differences"][0]["delta"], -1)
        b["j"] = 3
        with self.assertRaises(Problem):
            audit.diff(self.r, other)

    def test_matching_ids_cannot_mask_circuit_or_kind_changes(self):
        self.r["branches"][0].update(kind="line", circuit=1)
        for change in (dict(circuit=2), dict(kind="2W"), dict(kind=None), dict(circuit=None)):
            other = copy.deepcopy(self.r)
            other["branches"][0].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(Problem, "回路|类型"):
                audit.diff(self.r, other)
        other = copy.deepcopy(self.r)
        other["branches"][0].update(i=2, j=1, pi=-50, qi=-8, pj=51, qj=7, circuit=2)
        with self.assertRaisesRegex(Problem, "回路"):
            audit.diff(self.r, other)

    def test_matching_shunt_ids_cannot_hide_unrelated_buses(self):
        self.r["shunts"] = [dict(id="S1", i="1", j="1", qi=4)]
        other = copy.deepcopy(self.r)
        other["shunts"][0].update(i="2", j="2")
        with self.assertRaisesRegex(Problem, "端点"):
            audit.diff(self.r, other)

    def test_native_id_changes_with_orientation(self):
        self.r["branches"][0].update(id="L1_2_1", circuit=1, kind="line")
        other = copy.deepcopy(self.r)
        b = other["branches"][0]
        b.update(id="L2_1_1", i="2", j="1", pi=-50, qi=-8, pj=51, qj=7)
        result = audit.diff(self.r, other)
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["reversed_branches"], ["L1_2_1"])
        b.update(id="L2_1_2", circuit=2)
        self.assertEqual(audit.diff(self.r, other)["changed"], 2)

    def test_shunts_compared_and_present_in_workbook(self):
        self.r["shunts"] = [dict(id="L2_2_1", i="2", j="2", pi=0, qi=-4, pj=0, qj=0, loss=0)]
        other = copy.deepcopy(self.r)
        other["shunts"][0]["qi"] = -5
        result = audit.diff(self.r, other)
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["differences"][0]["table"], "shunts")
        audit.workbook(self.folder, other)
        with ZipFile(self.folder / "results.xlsx") as archive:
            self.assertIn(b'Shunts', archive.read("xl/workbook.xml"))

    def test_empty_or_all_missing_runs_cannot_claim_no_changes(self):
        for data in ({}, {"buses": [], "branches": []}, {"buses": [{"id": "1", "vm": None}]}):
            result = {"converged": True, **data}
            with self.subTest(data=data), self.assertRaisesRegex(Problem, "可比"):
                audit.diff(result, result)
        zero = dict(converged=True, buses=[dict(id="1", pd=0)])
        self.assertEqual(audit.diff(zero, zero)["compared"], 1)
        other = dict(converged=True, buses=[dict(id="1", pd=None)])
        self.assertEqual(audit.diff(zero, other)["changed"], 1)
        self.assertEqual(audit.diff(zero, dict(converged=True, buses=[]))["changed"], 1)

    def test_reject_duplicate_reference_and_stale_run(self):
        for attr in ({"converged": False}, {"fresh": False}, {"stale": True},
                     {"buses": [self.r["buses"][0], dict(id=1)]}):
            other = {**self.r, **attr}
            with self.assertRaises(Problem):
                audit.diff(self.r, other)
            with self.assertRaises(Problem):
                audit.audit_export(self.folder / "unread.csv", other, {"columns": {"vm": "vm"}})


if __name__ == "__main__":
    unittest.main()
