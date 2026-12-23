"""Closed-form checks for SMIB poles and balanced harmonic network response."""
import copy
import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import spectrum
from pfkit.common import Problem


class LinearizationTests(unittest.TestCase):
    def setUp(self):
        self.p = dict(H=4, pm=.8, pre=1.5, D=1, hz=50)

    def test_eigenvalues_and_equilibrium(self):
        result = spectrum.small_signal(self.p)
        self.assertEqual(result["regime"], "underdamped")
        self.assertAlmostEqual(math.sin(math.radians(result["equilibrium_deg"])) * 1.5, .8)
        self.assertAlmostEqual(result["equilibrium_error_pu"], 0)
        z = [complex(r["real_per_s"], r["imag_rad_s"]) for r in result["rows"]]
        self.assertEqual(z[1], z[0].conjugate())
        self.assertAlmostEqual(z[0] + z[1], -1 / 8)
        self.assertAlmostEqual(z[0] * z[1], 100 * math.pi * math.sqrt(1.5**2 - .8**2) / 8)
        self.assertAlmostEqual(result["damping_ratio"], -z[0].real / abs(z[0]))
        self.assertAlmostEqual(result["rows"][0]["decay_time_s"], 16)
        self.assertAlmostEqual(result["rows"][0]["frequency_hz"], 1.12341319258)

    def test_damping_regimes(self):
        p = dict(H=4, pm=3, pre=5)
        natural = math.sqrt(100 * math.pi * 4 / 8)
        undamped = spectrum.small_signal(p)
        self.assertFalse(undamped["asymptotically_stable"])
        self.assertIsNone(undamped["rows"][0]["decay_time_s"])
        self.assertAlmostEqual(undamped["natural_hz"], natural / (2 * math.pi))
        critical = spectrum.small_signal({**p, "D": 16 * natural})
        self.assertEqual(critical["regime"], "critical")
        for row in critical["rows"]:
            self.assertAlmostEqual(row["real_per_s"], -natural)
            self.assertEqual(row["imag_rad_s"], 0)
        overdamped = spectrum.small_signal({**p, "D": 32 * natural})
        self.assertEqual(overdamped["regime"], "overdamped")
        roots = sorted(r["real_per_s"] for r in overdamped["rows"])
        self.assertAlmostEqual(roots[0], natural * (-2 - math.sqrt(3)))
        self.assertAlmostEqual(roots[1], natural * (-2 + math.sqrt(3)))

    def test_invalid_equilibrium(self):
        for update in (dict(H=0), dict(pm=0), dict(pm=1.5), dict(D=-1), dict(hz=0),
                       dict(pm="NaN"), dict(fault=0)):
            with self.subTest(update=update), self.assertRaises(Problem):
                spectrum.small_signal({**self.p, **update})


class HarmonicTests(unittest.TestCase):
    def setUp(self):
        self.case = dict(base_mva=100, buses=[dict(id="A", type="SLACK"), dict(id="B")],
                         branches=[{"id": "AB", "from": "A", "to": "B", "r": .01, "x": .04}])
        self.opts = dict(sources={"A": [.02, .1]}, orders=[5, 7, 11],
                         currents={"5": {"B": [.02, 0]}, "7": {"B": [0, -.03]}})

    def test_radial_impedance_and_distortion(self):
        original = copy.deepcopy(self.case)
        result = spectrum.harmonics(self.case, self.opts)
        self.assertEqual(original, self.case)
        rows = {(r["order"], r["bus"]): r for r in result["rows"]}
        self.assertEqual(len(rows), 6)
        # A grounded source impedance in series with a line. No fundamental load.
        for bus, r, x in (("A", .02, .1), ("B", .03, .14)):
            for h in (5, 7, 11):
                rec = rows[h, bus]
                self.assertAlmostEqual(rec["zth_re_pu"], r)
                self.assertAlmostEqual(rec["zth_im_pu"], x * h)
                self.assertAlmostEqual(rec["u1_pu"], 1.0)
                if h == 11:
                    self.assertIsNone(rec["vh_pu"])
                    continue
                v = complex(r, x * h) * (.02 if h == 5 else -.03j)
                self.assertAlmostEqual(rec["vh_pu"], abs(v))
                self.assertAlmostEqual(rec["vh_deg"], math.degrees(math.atan2(v.imag, v.real)))
            thd = 100 * math.hypot(.02 * abs(complex(r, x*5)), .03 * abs(complex(r, x*7)))
            self.assertAlmostEqual(result["thdv_pct"][bus], thd)
        self.assertEqual(result["injected_orders"], [5, 7])

    def test_no_excitation_vs_known_zero(self):
        no_injection = spectrum.harmonics(self.case, {**self.opts, "currents": {}})
        self.assertEqual(no_injection["thdv_pct"], {})
        self.assertTrue(all(row["vh_pu"] is None for row in no_injection["rows"]))
        zero = spectrum.harmonics(self.case, {**self.opts, "currents": {"5": {"B": [0, 0]}}})
        self.assertEqual(zero["thdv_pct"], {"A": 0, "B": 0})

    def test_explicit_shunts(self):
        self.case["buses"][1]["bs"] = 3.0
        self.opts["impedances"] = {"B": [1.5, .1]}
        result = spectrum.harmonics(self.case, self.opts)
        rec = next(r for r in result["rows"] if r["bus"] == "B" and r["order"] == 5)
        # Three parallel admittances: source via line, R-L load, capacitor.
        equiv = 1 / (1 / (.03 + .70j) + 1 / (1.5 + .5j) + .15j)
        self.assertAlmostEqual(rec["zth_pu"], abs(equiv))
        self.assertAlmostEqual(rec["vh_pu"], .02 * abs(equiv))
        self.assertAlmostEqual(rec["distortion_pct"], .02 * abs(equiv) * 100 / rec["u1_pu"])

    def test_branch_tap_and_voltage_base(self):
        self.case["branches"][0]["tap"] = 1.1
        self.case["buses"][0]["vm"] = 1.1
        result = spectrum.harmonics(self.case, self.opts)
        rec = next(r for r in result["rows"] if r["bus"] == "B" and r["order"] == 5)
        self.assertAlmostEqual(rec["zth_pu"], abs((.02 + .5j) / 1.1**2 + (.01 + .2j)))
        self.assertAlmostEqual(rec["u1_pu"], 1)

    def test_unsupported_assumptions(self):
        for update in (dict(sources={}), dict(sources={"A": [0, 0]}), dict(orders=[1, 2]),
                       dict(orders=[3]), dict(orders=[5, 5]), dict(orders=[5.0]),
                       dict(currents={"9": {"B": [1, 0]}}), dict(currents={"5": {"Z": [1, 1]}}),
                       dict(currents={"5": {"A": [0, "NaN"]}}), dict(hz=0),
                       dict(impedances={"B": [-1, 0]})):
            with self.subTest(update=update), self.assertRaises(Problem):
                spectrum.harmonics(self.case, {**self.opts, **update})
        for spec in (dict(x=-.1), dict(b=-.02), dict(shift=30)):
            with self.subTest(spec=spec), self.assertRaises(Problem):
                case = copy.deepcopy(self.case)
                case["branches"][0].update(spec)
                spectrum.harmonics(case, self.opts)

    def test_example(self):
        ring = Path(spectrum.__file__).resolve().parents[2] / "assets" / "ring.json"
        result = spectrum.harmonics(json.loads(ring.read_text(encoding="utf-8")), {
            "sources": {"A": [.01, .15], "C": [.02, .2]}, "orders": [5, 7, 11, 13],
            "currents": {"5": {"B": [.02, 0]}, "7": {"B": [.01, -.002]}},
        })
        self.assertEqual(len(result["rows"]), 24)
        self.assertAlmostEqual(result["thdv_pct"]["B"], 5.58401322)


if __name__ == "__main__":
    unittest.main()
