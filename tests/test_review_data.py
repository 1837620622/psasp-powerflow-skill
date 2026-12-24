"""Short-circuit input and result checks on synthetic networks only."""
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))

from pfkit.common import Problem
from pfkit.modeling import topology
from pfkit.modeling.network import load_model, normalize, read_source
from pfkit.short_circuit import batch, fault
from pfkit.short_circuit.sequence import Network


def radial():
    return {
        "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}],
        "sources": [{"id": "S", "bus": "A", "sk_max_mva": 1000}],
        "lines": [{"id": "L", "from": "A", "to": "B", "length_km": 10, "x1_ohm_km": 0.4, "b1_us_km": 5}],
        "modes": [{"name": "base"}],
    }


class FaultOptions(unittest.TestCase):
    def setUp(self):
        self.model = normalize(radial())
        self.mode = self.model["modes"][0]
        self.net = Network(self.model, self.mode)

    def test_use_boolean_options_without_truthiness_coercion(self):
        for key in ("include_charging", "voltages"):
            for val in ("false", "true", 1, None):
                with self.subTest(key=key, val=val), self.assertRaisesRegex(Problem, key):
                    batch.run(self.model, {key: val})
        with self.assertRaisesRegex(Problem, "include_charging"):
            batch.Study(self.model, include_charging="false")
        with self.assertRaisesRegex(Problem, "include_charging"):
            Network(self.model, self.mode, include_charging="false")
        with self.assertRaisesRegex(Problem, "keep_complex"):
            fault.solve(self.net, "B", "3ph", keep_complex="false")

    def test_valid_boolean_options(self):
        options = {"types": ["3ph"], "buses": ["B"]}
        off = batch.run(self.model, dict(options, voltages=False, include_charging=False))
        on = batch.run(self.model, dict(options, voltages=True, include_charging=True))
        self.assertEqual(off["bus_voltages"], [])
        self.assertEqual(len(on["bus_voltages"]), 2)
        self.assertNotEqual(on["faults"][0]["fault_ka"], off["faults"][0]["fault_ka"])

    def test_validate_scalar_fault_inputs_before_solving(self):
        for key in ("prefault_v", "zf_ohm"):
            for val in (True, float("nan"), float("inf"), -0.1):
                with self.subTest(key=key, val=val), self.assertRaises(Problem):
                    fault.solve(self.net, "B", "3ph", **{key: val})
        with self.assertRaises(Problem):
            batch.Study(self.model, prefault_v=float("nan"))
        with self.assertRaisesRegex(Problem, "prefault_v"):
            batch.run(self.model, {"prefault_v": 0})
        with self.assertRaisesRegex(Problem, "zf_ohm"):
            batch.run(self.model, {"zf_ohm": [0, -1], "buses": []})


class FaultLocations(unittest.TestCase):
    def test_out_of_service_and_unfed_lines_do_not_abort_other_locations(self):
        raw = radial()
        raw["buses"].append({"id": "C", "kv": 115})
        raw["lines"] += [
            {"id": "off", "from": "A", "to": "C", "length_km": 10, "x1_ohm_km": 0.4, "in_service": "false"},
            {"id": "tail", "from": "B", "to": "C", "length_km": 10, "x1_ohm_km": 0.4},
        ]
        raw["modes"] += [{"name": "outage", "kind": "maintenance", "out": ["L"]},
                         {"name": "dead", "kind": "maintenance", "out": ["S"]}]
        result = batch.run(normalize(raw), {"buses": ["A", "off@0%"], "positions": [50], "types": ["3ph"]})
        self.assertEqual([(r["mode"], r["location"]) for r in result["faults"]],
                         [("base", "A"), ("base", "L@50%"), ("base", "tail@50%"), ("outage", "A")])
        skipped = {(r["mode"], r["location"]): r["reason"] for r in result["skipped"]}
        self.assertEqual(len(skipped), 11)
        self.assertIn("停运", skipped["base", "off@0%"])
        self.assertIn("停运", skipped["base", "off@50%"])
        self.assertIn("停运", skipped["outage", "L@50%"])
        self.assertIn("不带电", skipped["outage", "tail@50%"])
        self.assertIn("不带电", skipped["dead", "A"])

    def test_direct_line_fault_checks_service_before_endpoints_become_bus_faults(self):
        for disabled in ("model", "mode"):
            raw = radial()
            if disabled == "model":
                raw["lines"][0]["in_service"] = False
            else:
                raw["modes"][0]["out"] = ["L"]
            study = batch.Study(normalize(raw))
            for loc in ("L@0%", "L@50%", {"line": "L", "position": 1}):
                with self.subTest(disabled=disabled, loc=loc), self.assertRaisesRegex(Problem, "线路 L .*停运"):
                    study.fault("base", loc, "3ph")
            self.assertGreater(study.fault("base", "A", "3ph")["fault_ka"], 0)

    def test_invalid_locations_are_not_silently_discarded(self):
        model = normalize(radial())
        for option in ({"lines": {"typo": [50]}}, {"lines": {"L": [101]}}, {"positions": [-1]},
                       {"positions": "50"}, {"lines": {"L": "50"}}, {"buses": "AB"}):
            with self.subTest(option=option), self.assertRaises(Problem):
                batch.run(model, option)

    def test_explicit_endpoints_without_bus_requests_keep_their_line_status(self):
        raw = radial()
        raw["modes"].append({"name": "outage", "kind": "maintenance", "out": ["L"]})
        options = {"types": ["3ph"], "lines": {"L": [0, 100]}, "buses": []}
        result = batch.run(normalize(raw), options)
        self.assertEqual([r["location"] for r in result["faults"]], ["L@0%", "L@100%"])
        self.assertEqual([r["location"] for r in result["skipped"]], ["L@0%", "L@100%"])
        self.assertTrue(all("停运" in r["reason"] for r in result["skipped"]))


class BranchDirection(unittest.TestCase):
    def test_zero_or_unresolved_projection_has_no_direction(self):
        for reverse in (False, True):
            raw = radial()
            line = raw["lines"][0]
            if reverse:
                line["from"], line["to"] = line["to"], line["from"]
            for resistance in (0, 0.1):
                line["r1_ohm_km"] = resistance
                result = batch.run(normalize(raw), {"buses": ["A", "B"], "types": ["3ph"]})
                near, far = result["branch_currents"]
                with self.subTest(reverse=reverse, resistance=resistance):
                    self.assertAlmostEqual(near["i1_ka"], 0)
                    self.assertIsNone(near["i_to_j"])
                    self.assertGreater(far["i1_ka"], 0)
                    self.assertIs(far["i_to_j"], (not reverse) if resistance else None)
                    self.assertTrue(any("方向" in text and "留空" in text for text in result["assumptions"]))

    def test_direction_export_distinguishes_unknown_from_reverse(self):
        from io import BytesIO

        from openpyxl import load_workbook

        from pfkit.reporting.excel import short_circuit_book

        raw = radial()
        raw["lines"][0].update({"from": "B", "to": "A", "r1_ohm_km": 0.1})
        result = batch.run(normalize(raw), {"buses": ["A", "B"], "types": ["3ph"]})
        with BytesIO() as content:
            short_circuit_book(result, content)
            book = load_workbook(content, data_only=True)
            try:
                rows = list(book["支路电流"].values)
                col = rows[0].index("I→J")
                self.assertIsNone(rows[1][col])
                self.assertEqual(rows[2][col], "否")
            finally:
                book.close()


def with_transformer():
    raw = radial()
    raw["buses"].append({"id": "C", "kv": 37})
    raw["transformers"] = [{"id": "T", "hv": "B", "lv": "C", "sn_mva": 60, "uk_pct": 10}]
    return raw


class EquipmentParameters(unittest.TestCase):
    def test_neutral_resistance_must_be_finite_and_nonnegative(self):
        for value in ("-2", "-0.01", -2, float("nan"), float("inf"), "1e999"):
            for override in (False, True):
                raw = with_transformer()
                if override:
                    raw["modes"][0]["neutral"] = {"T": value}
                else:
                    raw["transformers"][0]["hv_neutral"] = value
                with self.subTest(value=value, override=override), self.assertRaises(Problem):
                    normalize(raw)

    def test_neutral_aliases_and_resistance_units_are_preserved(self):
        for value, expected in ((0, {"ohm": 0}), (1, {"ohm": 1}), ("2.5", {"ohm": 2.5}),
                                ("0", "open"), ("1", "solid"), ("间隙", "open"), (True, "solid")):
            raw = with_transformer()
            raw["transformers"][0]["hv_neutral"] = value
            with self.subTest(value=value):
                self.assertEqual(normalize(raw)["transformers"][0]["hv_neutral"], expected)

    def test_reject_nonfinite_or_malformed_instrument_ratios(self):
        for value in (float("inf"), float("nan"), "9" * 309 + "/5", "600/" + "9" * 309,
                      "9" * 308 + "/0.1", "1..2/1"):
            for kind, key in (("lines", "ct"), ("buses", "pt")):
                raw = radial()
                raw[kind][0][key] = value
                with self.subTest(key=key, value=value), self.assertRaises(Problem):
                    normalize(raw)

    def test_valid_ct_and_pt_ratios(self):
        raw = radial()
        raw["lines"][0]["ct"] = 120
        raw["buses"][0]["pt"] = "110 kV／.1 kV"
        model = normalize(raw)
        self.assertEqual(model["lines"][0]["ct"]["ratio"], 120)
        self.assertEqual(model["buses"][0]["pt"]["ratio"], 1100)


def three_winding():
    raw = with_transformer()
    raw["buses"].append({"id": "D", "kv": 10.5})
    raw["transformers"] = [{"id": "T", "hv": "B", "mv": "C", "lv": "D", "sn_mva": 50,
                            "uk_hm_pct": 10, "uk_hl_pct": 15, "uk_ml_pct": 8}]
    return raw


class ThreeWindingIslands(unittest.TestCase):
    def test_inactive_star_alone_is_not_an_unfed_island(self):
        for disabled in ("model", "mode", "windings"):
            raw = three_winding()
            raw["sources"] += [{"id": "S2", "bus": "C", "sk_max_mva": 300},
                               {"id": "S3", "bus": "D", "sk_max_mva": 100}]
            if disabled == "model":
                raw["transformers"][0]["in_service"] = False
            else:
                raw["modes"][0]["out"] = ["T"] if disabled == "mode" else ["T-H", "T-M", "T-L"]
            report = topology.check_model(normalize(raw))
            with self.subTest(disabled=disabled):
                self.assertTrue(report["ok"], report["errors"])
                self.assertEqual(report["modes"][0]["islands"], 3)
                self.assertEqual(report["modes"][0]["unenergized"], [])

    def test_outage_retains_real_unfed_buses_and_maintenance_warning(self):
        raw = three_winding()
        raw["modes"] = [{"name": "out", "out": ["T"]},
                        {"name": "service", "kind": "maintenance", "out": ["T"]}]
        report = topology.check_model(normalize(raw))
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["errors"]), 1)
        self.assertTrue(any("失电" in w and "service" in w for w in report["warnings"]))
        for mode in report["modes"]:
            self.assertEqual(mode["unenergized"], [["C"], ["D"]])

    def test_partially_connected_star_keeps_downstream_island(self):
        raw = three_winding()
        raw["modes"] = [{"name": "base"}, {"name": "open H", "out": ["T-H"]}]
        report = topology.check_model(normalize(raw))
        self.assertFalse(report["ok"])
        self.assertEqual(report["modes"][0]["islands"], 1)
        self.assertEqual(report["modes"][1]["islands"], 2)
        self.assertEqual(report["modes"][1]["unenergized"], [["C", "D", "T.N"]])


class ModelFilePaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.folder = self.parent / "参数"
        self.folder.mkdir()
        (self.folder / "母线.csv").write_text("编号,基准电压\nA,115\n", encoding="utf-8")
        self.inputs = {"sources.csv": "id,bus,sk_max_mva\nS,A,1000\n", "network.json": '{"base_mva":50}'}

    def test_normal_csv_and_optional_metadata(self):
        for name, text in self.inputs.items():
            (self.folder / name).write_text(text, encoding="utf-8")
        model = load_model(self.folder)
        self.assertEqual(model["base_mva"], 50)
        self.assertEqual(model["sources"][0]["bus"], "A")

    def test_csv_and_metadata_hardlinks(self):
        for name, text in self.inputs.items():
            source, link = self.parent / name, self.folder / name
            source.write_text(text, encoding="utf-8")
            try:
                link.hardlink_to(source)
            except OSError:
                self.skipTest("Hard links unavailable")
            with self.subTest(name=name), self.assertRaisesRegex(Problem, "链接"):
                read_source(self.folder)
            link.unlink()

    def test_dangling_metadata_symlink(self):
        try:
            (self.folder / "network.json").symlink_to(self.parent / "missing")
        except OSError:
            self.skipTest("Symlink privileges unavailable")
        with self.assertRaisesRegex(Problem, "链接"):
            read_source(self.folder)

    def test_csv_and_metadata_reparse_points(self):
        original = Path.lstat
        for name, text in self.inputs.items():
            item = self.folder / name
            item.write_text(text, encoding="utf-8")

            expected = item.resolve()

            def lstat(path, target=expected):
                info = original(path)
                if path == target:
                    return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
                return info

            with self.subTest(name=name), patch.object(Path, "lstat", lstat), self.assertRaisesRegex(Problem, "重解析点"):
                read_source(self.folder)
            item.unlink()


class ModelWorkbooks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "grid.xlsx"
        self.book = Workbook()
        self.addCleanup(self.book.close)
        buses = self.book.active
        buses.title = "母线"
        buses.append(["id", "kv", "un_kv"])
        buses.append(["A", 115, 110])
        sources = self.book.create_sheet("sources")
        sources.append(["id", "bus", "sk_max_mva"])
        sources.append(["S", "A", 1000])
        self.book.create_sheet("系统参数").append(["base_mva", 50])

    def rewrite_bus_xml(self, pattern, replacement):
        self.book.save(self.path)
        target = self.path.with_name("edited.xlsx")
        with ZipFile(self.path) as source, ZipFile(target, "w") as dest:
            for name in source.namelist():
                raw = source.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    raw, count = re.subn(pattern, replacement, raw)
                    self.assertEqual(count, 1)
                dest.writestr(name, raw)
        return target

    def test_accept_literal_model_and_metadata(self):
        for suffix in (".xlsx", ".xlsm"):
            path = self.path.with_suffix(suffix)
            self.book.save(path)
            model = load_model(path)
            self.assertEqual(model["base_mva"], 50)
            self.assertEqual(model["buses"][0]["un_kv"], 110)

    def test_reject_uncached_and_cached_formula_in_optional_field(self):
        self.book["母线"]["C2"] = "=100+10"
        cached = self.rewrite_bus_xml(rb"</f>(?:<v ?/>|<v></v>)?", b"</f><v>110</v>")
        for path in (self.path, cached):
            with self.subTest(name=path.name), self.assertRaisesRegex(Problem, "母线.*C2.*公式"):
                read_source(path)

    def test_metadata_formula_and_sheet_errors_are_not_values(self):
        self.book["系统参数"]["B1"] = "=25*2"
        self.book.save(self.path)
        with self.assertRaisesRegex(Problem, "系统参数.*B1.*公式"):
            read_source(self.path)
        self.book["系统参数"]["B1"] = 50
        self.book["母线"]["C2"] = "#VALUE!"
        self.book.save(self.path)
        with self.assertRaisesRegex(Problem, "母线.*C2.*错误"):
            read_source(self.path)

    def test_check_declared_and_actual_dimensions(self):
        for row, column in ((60_001, 1), (2, 201)):
            sheet = self.book["母线"]
            sheet.cell(row, column, 1)
            understated = self.rewrite_bus_xml(rb'<dimension ref="[^"]+"', b'<dimension ref="A1:C2"')
            for path in (self.path, understated):
                with self.subTest(row=row, col=column, name=path.name), self.assertRaisesRegex(Problem, "范围"):
                    read_source(path)
            del sheet[sheet.cell(row, column).coordinate]

    def test_preflight_archive_limits_before_openpyxl(self):
        self.book.save(self.path)
        item = SimpleNamespace(filename="part", file_size=1)
        for members in ([SimpleNamespace(filename="part", file_size=80_000_000)], [item] * 5001, [item, item]):
            with self.subTest(count=len(members)), patch.object(ZipFile, "infolist", return_value=members), \
                    patch("openpyxl.load_workbook") as loader:
                with self.assertRaisesRegex(Problem, "解压|重复"):
                    read_source(self.path)
                loader.assert_not_called()

    def test_reject_oversize_file_and_invalid_workbook(self):
        with self.path.open("wb") as stream:
            stream.truncate(32_000_000)
        with self.assertRaisesRegex(Problem, "32 MB"):
            read_source(self.path)
        self.path.write_bytes(b"invalid")
        with self.assertRaisesRegex(Problem, "工作簿"):
            read_source(self.path)
