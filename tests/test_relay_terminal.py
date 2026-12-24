"""Transformer currents in the synthetic sequence network, referred to each terminal."""
import cmath
import math
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))

from pfkit.modeling.network import load_model, normalize
from pfkit.short_circuit.batch import Study
from pfkit.short_circuit.fault import branch, solve
from pfkit.short_circuit.sequence import Network


def transformer_case(group, source="H", **neutral):
    model = normalize({
        "base_mva": 100,
        "buses": [{"id": "H", "kv": 100}, {"id": "L", "kv": 10}],
        "sources": [{"id": "S", "bus": source, "sk_max_mva": 1000, "x0_x1": 1}],
        "transformers": [{"id": "T", "hv": "H", "lv": "L", "sn_mva": 100,
                          "uk_pct": 10, "vector_group": group, **neutral}],
    })
    return Network(model, model["modes"][0])


class TransformerTerminalTests(unittest.TestCase):
    def assert_terminal(self, row, prefix, phases, base):
        self.assertAlmostEqual(row[prefix + "base_ka"], base)
        for key, expected in zip(("ia_ka", "ib_ka", "ic_ka"), phases, strict=True):
            self.assertAlmostEqual(row[prefix + key], expected * base, places=9)
        self.assertAlmostEqual(row[prefix + "imax_ka"], max(phases) * base, places=9)

    def assert_sequences(self, result, high, low):
        # Both terminal records use H -> L reference, each in its local frame.
        currents = result["_complex"]["i"]["T"]
        row = branch(result, "T")
        for key, prefix, expected in (("seq", "", high), ("j_seq", "j_", low)):
            base = row[prefix + "base_ka"]
            self.assertEqual(currents[prefix + "base_ka"], base)
            for n, (value, want) in enumerate(zip(currents[key], expected, strict=True)):
                self.assertAlmostEqual(abs(value - want), 0, places=10)
                self.assertAlmostEqual(row[f"{prefix}i{n}_ka"], abs(want) * base, places=9)
            self.assertAlmostEqual(row[prefix + "i3i0_ka"], 3 * abs(expected[0]) * base, places=9)

    def test_hv_shunt_on_radial_example(self):
        model = load_model(SKILL / "assets" / "options" / "grid-example.json")
        result = Study(model).fault("最小运行方式", "B", "2phg", keep_complex=True)
        row = branch(result, "T1")
        # The unloaded delta side has no terminal current. Each grounded HV
        # phase carries one third of the independently calculated neutral current.
        self.assertAlmostEqual(row["neutral_3i0_ka"], 1.16891376793892, places=9)
        self.assertAlmostEqual(row["i3i0_ka"], row["neutral_3i0_ka"])
        for key in ("ia_ka", "ib_ka", "ic_ka", "imax_ka"):
            self.assertAlmostEqual(row[key], row["neutral_3i0_ka"] / 3, places=9)
            self.assertAlmostEqual(row["j_" + key], 0, places=9)
        self.assertAlmostEqual(row["j_i3i0_ka"], 0, places=9)

    def test_hv_shunt_and_reverse_power_flow(self):
        result = solve(transformer_case("YNd11", "L"), "H", "1ph", keep_complex=True)
        row = branch(result, "T")
        self.assertEqual(row["neutral_side"], "H")
        # Z1 = Z2 = j0.2 and Z0 = j0.1. A ground fault at H draws -2j
        # per sequence. The delta winding has zero external residual.
        h = 1 / math.sqrt(3)
        self.assert_terminal(row, "", (6, 0, 0), h)
        self.assert_terminal(row, "j_", (2 * math.sqrt(3), 0, 2 * math.sqrt(3)), 10 * h)
        a = cmath.exp(1j * math.pi / 6)
        self.assert_sequences(result, (2j, 2j, 2j), (0j, 2j * a, 2j / a))

    def test_lv_shunt_phase_rotation_and_resistance(self):
        # 0.1 ohm on the 10 kV side equals 0.1 pu, counted three times.
        net = transformer_case("Dyn11", lv_neutral=0.1)
        result = solve(net, "L", "1ph", keep_complex=True)
        row = branch(result, "T")
        self.assertEqual(row["neutral_side"], "L")
        i = 1 / (0.3 + 0.5j)
        a = cmath.exp(1j * math.pi / 6)
        h, d = 1 / math.sqrt(3), math.sqrt(3) * abs(i)
        self.assert_terminal(row, "", (d, d, 0), h)
        self.assert_terminal(row, "j_", (3 * abs(i), 0, 0), 10 * h)
        self.assertAlmostEqual(row["neutral_3i0_ka"], row["j_ia_ka"])
        self.assert_sequences(result, (0j, i / a, i * a), (i, i, i))

    def test_grounded_wye_series_both_terminals_and_observe(self):
        net = transformer_case("YNyn0")
        result = solve(net, "L", "1ph", keep_complex=True)
        row = branch(result, "T")
        h = 1 / math.sqrt(3)
        self.assert_terminal(row, "", (5, 0, 0), h)
        self.assert_terminal(row, "j_", (5, 0, 0), 10 * h)
        self.assert_sequences(result, (1 / 0.6j,) * 3, (1 / 0.6j,) * 3)
        hidden = solve(net, "L", "1ph", observe=[], keep_complex=True)
        self.assertEqual(hidden["branches"], [])
        self.assertEqual(result["_complex"], hidden["_complex"])

    def test_three_winding_delta_zero_sequence_stops_at_star(self):
        model = load_model(SKILL / "assets" / "options" / "grid-mutual-3w-example.json")
        result = Study(model).fault("最大运行方式", "C", "1ph", keep_complex=True)
        high, delta = branch(result, "T1-H"), branch(result, "T1-L")
        self.assertGreater(high["i3i0_ka"], 0)
        self.assertAlmostEqual(high["j_i3i0_ka"], high["i3i0_ka"])
        self.assertAlmostEqual(delta["i3i0_ka"], high["i3i0_ka"])
        self.assertAlmostEqual(delta["j_i3i0_ka"], 0)
        currents = result["_complex"]["i"]
        self.assertAlmostEqual(abs(currents["T1-H"]["j_seq"][0] - currents["T1-L"]["seq"][0]), 0)


if __name__ == "__main__":
    unittest.main()
