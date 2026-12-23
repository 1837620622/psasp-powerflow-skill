"""Closed-form benchmarks and active-set regressions. © 2026 传康Kk."""
import cmath
import math
import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import ac, studies
from pfkit.common import Problem


def line(uid, i, j, x, **extra):
    return {"id": uid, "from": i, "to": j, "x": x, **extra}


def pair(**branch):
    return dict(base_mva=100, buses=[dict(id="H", type="SLACK", kv=220),
                                    dict(id="L", kv=110)],
                branches=[line("T", "H", "L", **branch)])


def triangle():
    return dict(base_mva=100,
                buses=[dict(id="A", type="SLACK"), dict(id="B", type="PV", vm=1.05, qmax=10),
                       dict(id="C", type="PV", vm=.95, qmin=-80)],
                branches=[line("A", "A", "B", .2), line("B", "A", "C", .2),
                          line("AB", "B", "C", .05)])


def voltage(q, x):
    """High-voltage solution for a unit source feeding a purely reactive load."""
    return (1 + math.sqrt(1 - 4*q*x))/2


class ReferenceSolutions(unittest.TestCase):
    def test_pi_circuit_phase_shifter_bus_shunts(self):
        # Manufacture the receiving load by prescribing a physical voltage phasor.
        # Compute terminal powers across the series circuit, independently of Ybus.
        z = .023 + .126j
        case = pair(x=z.imag, r=z.real, tap=1.04, shift=8, b=.06, rate=62)
        high, low = case["buses"]
        high.update(vm=1.05, va=7, pd=4, qd=2)
        low.update(gs=.8, bs=3.5)
        send = cmath.rect(high["vm"]/1.04, math.radians(7-8))
        receive = cmath.rect(.966, math.radians(-6))
        current = (send - receive)/z
        s1 = 100 * (send * current.conjugate() - .03j * abs(send)**2)
        s2 = 100 * (-receive * current.conjugate() - .03j * abs(receive)**2)
        load = -s2 - (.8 - 3.5j)*abs(receive)**2
        low.update(pd=load.real, qd=load.imag)
        original = deepcopy(case)
        r = ac.solve(case)
        self.assertEqual(case, original)
        src, sink = r["buses"]
        edge = r["branches"][0]
        self.assertAlmostEqual(sink["vm"], .966, places=8)
        self.assertAlmostEqual(sink["deg"], -6, places=6)
        self.assertAlmostEqual(sink["kv"], 110 * .966, places=6)
        self.assertAlmostEqual(sink["pg"], 0, places=6)
        self.assertAlmostEqual(sink["qg"], 0, places=6)
        self.assertAlmostEqual(src["pg"], s1.real+4, places=6)
        self.assertAlmostEqual(src["qg"], s1.imag+2, places=6)
        for field, expected in zip(("pi", "qi", "pj", "qj"), (s1.real, s1.imag, s2.real, s2.imag)):
            self.assertAlmostEqual(edge[field], expected, places=6)
        self.assertAlmostEqual(edge["load_pct"], 100 * max(abs(s1), abs(s2))/62, places=6)
        self.assertAlmostEqual(edge["loss"], 100 * z.real * abs(current)**2, places=6)
        self.assertAlmostEqual(r["summary"]["shunt_mw"], .8 * .966**2, places=6)

    def test_parallel_resistors_with_reversed_reference(self):
        c = pair(x=0, r=.1)
        c["branches"].append(line("return", "L", "H", 0, r=.2))
        c["buses"][1]["pd"] = 90
        r = ac.solve(c)
        v = (1 + math.sqrt(1 - 4*.9/15))/2
        first, second = r["branches"]
        self.assertAlmostEqual(r["buses"][1]["vm"], v, places=8)
        self.assertAlmostEqual(first["pj"], -60, places=6)
        self.assertAlmostEqual(second["pi"], -30, places=6)
        self.assertAlmostEqual(first["pi"], 2*second["pj"], places=6)
        self.assertAlmostEqual(r["summary"]["loss_mw"], 1500*(1-v)**2, places=6)

    def test_three_winding_open_terminal_and_merged_star(self):
        for x_m in (.04, 0):
            with self.subTest(middle_reactance=x_m):
                c = dict(base_mva=100, buses=[dict(id="H", type="SLACK"), dict(id="M"),
                                             dict(id="L", qd=35)],
                         three_winding=[dict(id="T", buses=["H", "M", "L"], hm=[0, .05+x_m],
                                             ml=[0, x_m+.08], hl=[0, .13])])
                r = ac.solve(c)
                buses = {b["id"]: b for b in r["buses"]}
                v = voltage(.35, .13)
                star = 1 - .05*.35/v
                self.assertAlmostEqual(buses["L"]["vm"], v, places=8)
                self.assertAlmostEqual(buses["M"]["vm"], star, places=8)
                self.assertAlmostEqual(buses["H"]["qg"], 35/v, places=6)
                self.assertEqual("T.N" in buses, bool(x_m))
                if x_m:
                    self.assertAlmostEqual(buses["T.N"]["vm"], star, places=8)
                    self.assertTrue(buses["T.N"]["virtual"])
                    leg = next(e for e in r["branches"] if e["id"] == "T.M")
                    self.assertAlmostEqual(leg["qi"], 0, places=6)

    def test_positive_sequence_impedance_referred_through_tap(self):
        c = pair(x=.2, tap=1.1, shift=10)
        out = studies.fault(c, dict(sources={"H": [0, .15]}, zf=[.03, .015]))
        low = next(e for e in out["rows"] if e["bus"] == "L")
        xth = .2 + .15/1.1**2
        mva = 100/(1.1*math.hypot(.03, xth+.015))
        self.assertAlmostEqual(low["xth_pu"], xth, places=8)
        self.assertAlmostEqual(low["sk_mva"], mva, places=5)
        self.assertAlmostEqual(low["ik_ka"], mva/(math.sqrt(3)*110), places=6)

    def test_reactive_sensitivity_matches_finite_change(self):
        c = pair(x=.18)
        c["buses"][1]["qd"] = 30
        answer = studies.sensitivity(c, {"delta_mvar": 2})
        rows = {v["monitor"]: v for v in answer["rows"]}
        expected = (voltage(.28, .18)-voltage(.30, .18))/2
        self.assertAlmostEqual(rows["L"]["dv_pu_per_mvar"], expected, places=8)
        self.assertEqual(rows["H"]["dv_pu_per_mvar"], 0)

    def test_swing_equation_at_non_grid_clearing_instant(self):
        o = dict(H=4, pm=.7, pre=1.2, fault=0, post=1.1, clear_s=.071, dt_s=.013,
                 hz=50, end_s=.156)
        rows = studies.stability(o)["rows"]
        event = min(rows, key=lambda v: abs(v["time_s"]-o["clear_s"]))
        self.assertAlmostEqual(event["time_s"], o["clear_s"], places=12)
        time = o["clear_s"]
        acceleration = o["pm"]/(2*o["H"])
        delta = math.asin(.7/1.2) + math.pi*50*acceleration*time**2
        self.assertAlmostEqual(event["delta_deg"], math.degrees(delta), places=9)
        self.assertAlmostEqual(event["dw_pu"], acceleration*time, places=10)
        self.assertAlmostEqual(rows[-1]["time_s"], o["end_s"], places=12)


class LimitAndOutageTests(unittest.TestCase):
    def test_release_pv_after_other_generator_hits_limit(self):
        r = ac.solve(triangle())
        _, b, c = r["buses"]
        # At B, Q = 5 Vb (Vb - 1) + 20 Vb (Vb - .95) = .10 pu.
        vb = (24 + math.sqrt(24**2 + 4*25*.10))/50
        self.assertEqual(b["type"], "PQ")
        self.assertAlmostEqual(b["qg"], 10, places=6)
        self.assertAlmostEqual(b["vm"], vb, places=7)
        self.assertEqual(c["type"], "PV")
        self.assertAlmostEqual(c["vm"], .95, places=7)
        self.assertAlmostEqual(c["qg"], 95*(5*(.95-1)+20*(.95-vb)), places=6)
        self.assertEqual([item["bus"] for item in r["q_limits"]], ["B"])

    def test_sensitivity_detects_change_of_limit_side(self):
        c = triangle()
        c["buses"][1].update(vm=1, qmin=-1, qmax=1)
        c["buses"][2] = dict(id="C", type="PQ", qd=4)
        answer = studies.sensitivity(c, {"delta_mvar": 8})
        self.assertEqual(len(answer["rows"]), 3)
        self.assertTrue(all(row["q_limit_changed"] for row in answer["rows"]))

    def test_refuse_ambiguous_outage_names(self):
        c = triangle()
        with self.assertRaises(Problem):
            ac.scenarios(c, [], ["AB"], False)
        c["three_winding"] = [dict(id="A", buses=["A", "B", "C"], hm=[0, .12],
                                   hl=[0, .15], ml=[0, .10])]
        with self.assertRaises(Problem):
            ac.scenarios(c, [], [], True)


if __name__ == "__main__":
    unittest.main()
