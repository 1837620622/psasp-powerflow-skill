"""Static mapping and rounding tests. No solver executable or substitute is used."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit.common import Problem, load, save, seal, table, verify
from pfkit.service import Service
from test_native import _cards, _write


class Crosscheck(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name).resolve()
        self.s = Service(root)
        source = root / "Temp"
        source.mkdir()
        for k, v in _cards().items():
            _write(source, k, v)
        save(root / "native.json", dict(voltage="pu", angle="deg", power="pu", j_end="injection",
                                        base_mva=100, expected_case="冬季,方式", require_trace=True))
        self.left = self.s.call("import", "Temp", profile="native.json")["run"]
        self.right = root / "csv"
        self.right.mkdir()
        self.mapping = dict(reference="1", buses={"1": "A", "2": "B"}, lines={"L1_2_1": "E"},
                            tolerance=dict(kV=.01, deg=.001, MW=.001, Mvar=.01))
        self.meta = dict(source="powsybl-native", method="ac", engine="OpenLoadFlow", converged=True)
        self.buses = [dict(id="A", v_mag=224.4, v_angle=-179, synchronous_component=0),
                      dict(id="B", v_mag=219.56, v_angle=179.5, synchronous_component=0)]
        self.line = dict(id="E", bus1_id="B", bus2_id="A", connected1=True, connected2=True,
                         p1=-50, q1=-12, p2=51, q2=8)
        self.prepare_tables()

    def prepare_tables(self):
        save(self.right / "powsybl.json", self.meta)
        table(self.right / "buses.csv", self.buses)
        table(self.right / "lines.csv", [self.line])
        seal(self.right, "bridge", "powsybl-native")

    def compare(self, **opt):
        return self.s.call("diff", self.left, other="csv", options={**self.mapping, **opt})

    def test_swapped_ends_and_wrapped_angles(self):
        result = self.compare()
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["compared"], 7)
        self.assertFalse(result["model_equivalence_verified"])
        self.assertTrue(verify(self.s.resolve(result["run"]))["ok"])
        self.line["q2"] += 1
        self.prepare_tables()
        result = self.compare()
        self.assertEqual(result["changed"], 1)
        failure = result["differences"][0]
        self.assertTrue(failure["swapped"])
        self.assertEqual((failure["field"], failure["delta"]), ("qi", -1))

    def test_reject_unknown_and_disconnected(self):
        for args in [dict(reference="3"), dict(buses={"1": "A", "2": "A"}),
                     dict(tolerance={}), dict(lines={"L1_2_1": "X"})]:
            with self.subTest(args=args), self.assertRaises(Problem):
                self.compare(**args)
        for change in [dict(connected1=False), dict(connected1=True, bus1_id="C")]:
            self.line.update(change)
            self.prepare_tables()
            with self.assertRaises(Problem):
                self.compare()

    def test_no_comparison_between_islands_or_dc_or_unsealed(self):
        self.buses[1]["synchronous_component"] = 1
        self.prepare_tables()
        with self.assertRaises(Problem):
            self.compare()
        self.buses[1]["synchronous_component"] = 0
        self.meta["method"] = "dc"
        self.prepare_tables()
        with self.assertRaises(Problem):
            self.compare()
        save(self.right / "powsybl.json", {**load(self.right / "powsybl.json"), "method": "ac"})
        with self.assertRaises(Problem):
            self.compare()
