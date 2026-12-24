"""Option boundaries and optional integration tests. No substitute network or solver."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "psasp-powerflow" / "scripts"))
from pfkit import powsybl
from pfkit.common import Problem, digest, load
from pfkit.service import Service


class PowSyBlOptions(unittest.TestCase):
    def test_old_options(self):
        self.assertEqual(powsybl._options({}, True), ("ac", ["VL4"], .01))
        self.assertEqual(powsybl._options({}, False)[1], [])
        self.assertEqual(powsybl._options({"container": None, "nad": True}, True)[1], [])
        self.assertEqual(powsybl._options({"container": "站 甲"}, False)[1], ["站 甲"])

    def test_closed_parameters(self):
        for options in ({"nad": 1}, {"checks": "false"}, {"checks": True, "method": "dc"},
                        {"method": "opf"}, {"container": "VL4", "containers": ["VL5"]},
                        {"containers": []}, {"containers": "all"}, {"containers": ["VL1"] * 2},
                        {"containers": ["  "]}, {"containers": ["VL1", None]},
                        {"containers": [str(i) for i in range(21)]}, {"container": "x\ny"},
                        {"validation_threshold": .1}, {"checks": True, "validation_threshold": 0},
                        {"checks": True, "validation_threshold": float("nan")},
                        {"checks": True, "validation_threshold": True}, {"output": "../file.svg"}):
            with self.subTest(options=options), self.assertRaises(Problem):
                powsybl._options(options, True)

    def test_matrix_shape_and_unique_station_ids(self):
        many = [[str(5 * i + j) for j in range(5)] for i in range(5)]
        for value in (None, [], "all", ["S1", "S2"], [[]], [["S1"]], [["S1"], ["S1"]],
                      [["S1", "S2"], ["S3"]], [["S1", None]], [["S1", "  "]],
                      [["S1", "x\ny"]], many, [[str(i)] for i in range(7)],
                      [[str(i) for i in range(7)]]):
            with self.subTest(matrix=value), self.assertRaises(Problem):
                powsybl._options({"matrix": value}, True)

    def test_no_external_references(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "不受信任.xiidm"
            for xml, reason in (('<!DOCTYPE network><network/>', "拒绝含外部内容"),
                                ('<other/>', "不是 IIDM 网络"),
                                ('<network xmlns:e="http://www.w3.org/2001/XInclude"><e:include/></network>',
                                 "不允许引用外部 XML")):
                path.write_text(xml, encoding="utf-8")
                with self.assertRaisesRegex(Problem, reason):
                    powsybl.run(path, Path(d), {})
            self.assertEqual(list(Path(d).iterdir()), [path])


@unittest.skipUnless(
    os.getenv("PSASP_LIVE_TESTS") == "1" and importlib.util.find_spec("pypowsybl") is not None,
    "requires PSASP_LIVE_TESTS=1 and an installed PyPowSyBl engine",
)
class NativeIntegration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.service = Service(Path(tmp.name) / "原生试验")

    def solve(self, options):
        from pfkit.consent import approve
        approve(self.service, "bridge", engine="powsybl", options=options)
        result = self.service.call("bridge", engine="powsybl", options=options, confirm=True)
        self.assertTrue(self.service.call("verify", result["run"])["ok"])
        self.assertEqual(result["source"], "powsybl-native")
        return result, self.service.resolve(result["run"])

    def test_legacy_diagram_and_default_inventory(self):
        result, folder = self.solve({})
        self.assertEqual(result["container"], "VL4")
        self.assertEqual(result["diagram_sha256"], digest(folder / "single-line.svg"))
        self.assertEqual(result["voltage_levels"], 14)
        self.assertIn("S4", result["substation_ids"])

    def test_ac_native_validation_and_multi_diagram(self):
        result, folder = self.solve(dict(nad=True, checks=True, containers=["VL4", "VL5"]))
        self.assertEqual(len(result["diagrams"]), 3)
        self.assertEqual(result["validation"], load(folder / "validation.json"))
        self.assertTrue(result["validation"]["native_valid"])
        self.assertEqual(result["validation"]["incomplete_voltage_checks"], 14)
        self.assertEqual(result["validation"]["incomplete_current_checks"], 40)
        for item in result["diagrams"]:
            self.assertEqual(digest(folder / item["file"]), item["sha256"])

    def test_matrix_native_pair_and_metadata(self):
        matrix = [["S1", "S2"], ["S4", "S5"]]
        result, folder = self.solve(dict(containers=["VL4", "VL5"], nad=True, matrix=matrix))
        self.assertEqual([d["kind"] for d in result["diagrams"]], ["SLD", "SLD", "NAD", "MATRIX"])
        record = result["diagrams"][-1]
        self.assertEqual(record["matrix"], matrix)
        self.assertEqual(record["file"], "multi-station.svg")
        self.assertEqual(record["metadata_file"], "multi-station.json")
        svg, metadata = folder / record["file"], folder / record["metadata_file"]
        self.assertEqual(record["sha256"], digest(svg))
        self.assertEqual(record["metadata_sha256"], digest(metadata))
        native = load(metadata)
        ids = {v.get("id") for v in ET.parse(svg).iter()}
        self.assertTrue(all(v["id"] in ids for v in native["feederInfos"]))
        self.assertEqual(len(native["feederInfos"]), record["feeder_infos"])
        self.assertGreater(record["feeder_infos"], 0)
        self.assertEqual(len(native["nodes"]), record["nodes"])
        self.assertEqual(len(native["wires"]), record["wires"])
        levels = {v["vid"] for v in native["nodes"] if v.get("vid")}
        self.assertTrue({"VL1", "VL2", "VL4", "VL5"}.issubset(levels))

    def test_matrix_only_and_invalid_station(self):
        for bad in ("VL4", "unknown-station"):
            with self.assertRaises(Problem):
                self.solve(dict(matrix=[["S1", bad]]))
        self.assertFalse(list(self.service.root.rglob("*.svg")))
        result, folder = self.solve(dict(container=None, matrix=[["S1", "S2"]]))
        self.assertEqual(len(result["diagrams"]), 1)
        self.assertTrue((folder / "multi-station.svg").is_file())
        self.assertFalse((folder / "single-line.svg").exists())

    def test_strict_validation_is_separate_from_convergence(self):
        result, _ = self.solve(dict(checks=True, container=None, validation_threshold=1e-8))
        self.assertTrue(result["converged"])
        self.assertFalse(result["validation"]["native_valid"])
        self.assertGreater(result["validation"]["bus-balance"]["failed"], 0)

    def test_no_fallback_on_unknown_container(self):
        with self.assertRaises(Problem):
            self.solve({"containers": ["VL4", "../missing"]})
        self.assertFalse(list(self.service.root.rglob("*.svg")))


if __name__ == "__main__":
    unittest.main()
