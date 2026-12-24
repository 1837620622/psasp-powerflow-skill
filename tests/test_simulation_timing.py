"""Synthetic time-graded relay checks without any vendor software."""
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit.common import Problem, load
from pfkit.modeling.network import normalize
from pfkit.protection import coordination
from pfkit.protection.simulation import simulate
from pfkit.standards.coefficients import Coefficients


def feeds(*delays):
    """Independently fed branches start together for a solid fault at B."""
    raw = dict(buses=[dict(id="B", kv=115)], lines=[], sources=[], protections=[])
    entries = []
    for i, delay in enumerate(delays):
        bus, pid, line = f"A{i}", f"P{i}", f"L{i}"
        raw["buses"].append(dict(id=bus, kv=115))
        raw["sources"].append(dict(id=f"S{i}", bus=bus, sk_max_mva=2000))
        raw["lines"].append({"id": line, "from": bus, "to": "B", "length_km": 20, "x1_ohm_km": 0.4})
        raw["protections"].append(dict(id=pid, line=line, types=["overcurrent"]))
        first = dict(stage="Ⅰ段", key="I1", t_s=delay, iset_ka=0.2)
        entries.append(dict(id=pid, overcurrent=dict(stages=[first])))
    return raw, dict(settings=entries)


def event(raw, settings, location="B", **options):
    result = simulate(normalize(raw), settings, [dict(location=location, **options)], Coefficients())
    return result["events"][0]


class DefiniteTime(unittest.TestCase):
    def test_continuously_picked_stages_keep_their_clocks(self):
        raw, settings = feeds(0, 0.1, 0.2)
        row = event(raw, settings)
        self.assertEqual([trip["t_s"] for trip in row["sequence"]], [0.06, 0.16, 0.26])
        self.assertEqual([trip["pickup_s"] for trip in row["sequence"]], [0, 0, 0])

    def test_latched_breaker_still_opens_if_fault_clears_during_travel(self):
        raw, settings = feeds(0, 0.01, 0.03, 0.059, 0.07)
        # Series feeders. Four commands precede the first opening. The last timer resets.
        raw["sources"] = raw["sources"][-1:]
        for i in range(1, 5):
            raw["lines"][i]["to"] = f"A{i - 1}"
        row = event(raw, settings)
        self.assertEqual(row["cleared_s"], 0.06)
        self.assertEqual([trip["t_s"] for trip in row["sequence"]], [0.06, 0.07, 0.09, 0.119])
        self.assertEqual(row["tripped"], ["L0", "L1", "L2", "L3"])
        self.assertFalse(row["selective"])

    def test_loss_of_ground_return_does_not_cancel_a_trip_or_prove_isolation(self):
        raw, settings = feeds(0, 0.03)
        raw["sources"].pop(0)
        raw["lines"][1]["to"] = "A0"
        raw["sources"].append(dict(id="SB", bus="B", sk_max_mva=1200, grounded=False))
        row = event(raw, settings, type="1ph")
        self.assertEqual(row["tripped"], ["L0", "L1"])
        self.assertEqual(row["status"], "NO_ZERO_SEQUENCE_PATH")
        self.assertFalse(row["isolated"])
        self.assertIsNone(row["cleared_s"])

    def test_original_parallel_case_has_two_continuous_distance_pickups(self):
        model = normalize(load(SKILL / "assets/options/grid-mutual-3w-example.json"))
        settings = coordination.run(model)
        row = simulate(model, settings, [dict(location="L1@10%")], Coefficients())["events"][0]
        first, weak, parallel = row["sequence"][:3]
        self.assertEqual((first["protection"], first["t_s"]), ("P1", 0.06))
        self.assertEqual([weak["protection"], parallel["protection"]], ["P1B", "P2"])
        for trip in (weak, parallel):
            self.assertEqual(trip["t_s"], 0.36)
            self.assertEqual(trip["pickup_s"], 0)
            self.assertEqual(trip["stage"], "距离Ⅱ段")
            self.assertAlmostEqual(trip["current_ka"], 2.3474, places=4)
        self.assertFalse(row["selective"])

        # Both overcurrent II elements start only after P1 opens at 0.06 s.
        for entry in settings["settings"]:
            if entry["id"] in {"P1B", "P2"}:
                entry.pop("distance")
                entry["overcurrent"]["stages"][1]["t_s"] = 0.2
        row = simulate(model, settings, [dict(location="L1@10%")], Coefficients())["events"][0]
        for trip in row["sequence"][1:3]:
            self.assertEqual((trip["pickup_s"], trip["t_s"]), (0.06, 0.32))

    def test_only_second_stage_accelerates_and_never_becomes_slower(self):
        for key, delay, expected in [("I1", 0, 0), ("I2", 0.4, 0.1), ("I2", 0.04, 0.04), ("I3", 0.8, 0.8)]:
            raw, settings = feeds(delay)
            entry = settings["settings"][0]
            entry["recloser"] = dict(stages=[dict(t_s=1, double_fed=False)])
            entry["overcurrent"]["stages"][0].update(key=key, stage=key)
            trips = event(raw, settings)["sequence"]
            with self.subTest(key=key, delay=delay):
                self.assertAlmostEqual(trips[-1]["t_s"] - trips[-2]["t_s"], expected + 0.06)
                self.assertEqual(trips[-1]["accelerated"], expected < delay)

    def test_double_fed_close_is_not_verified_by_short_circuit_calculation(self):
        raw, settings = feeds(0)
        raw["sources"].append(dict(id="SB", bus="B", sk_max_mva=1500))
        raw["protections"].append(dict(id="PB", line="L0", at="B", types=["overcurrent"]))
        settings["settings"].append(dict(settings["settings"][0], id="PB"))
        for entry in settings["settings"]:
            entry["recloser"] = dict(stages=[dict(t_s=1, double_fed=True)])
        for permanent in (True, False):
            row = event(raw, settings, "L0@50%", permanent=permanent)
            self.assertTrue(row["isolated"])
            self.assertEqual(row["reclose_status"], "UNVERIFIED")
            self.assertIn("未验证", row["note"])
            sequence = row["sequence"]
            self.assertIn("检无压", sequence[2]["event"])
            self.assertIn("检同期", sequence[2]["event"])
            self.assertIn("未验证", sequence[2]["event"])
            self.assertTrue(sequence[2]["conditional"])
            if permanent:
                self.assertEqual([s["event"] for s in sequence[3:]], ["跳闸", "跳闸"])
            else:
                self.assertIn("假设", sequence[-1]["event"])


class OperatingMode(unittest.TestCase):
    def test_mode_outside_setting_scope_is_rejected(self):
        raw, settings = feeds(0)
        raw["modes"] = [dict(name="A"), dict(name="B")]
        settings["modes"] = ["A"]
        with self.assertRaisesRegex(Problem, "整定"):
            event(raw, settings, mode="B")

    def test_dead_outaged_and_ungrounded_locations_are_distinct(self):
        raw, settings = feeds(0)
        raw["sources"][0]["grounded"] = False
        raw["modes"] = [dict(name="base"), dict(name="open", out=["L0"]), dict(name="off", out=["S0"])]
        self.assertEqual(event(raw, settings, type="1ph")["status"], "NO_ZERO_SEQUENCE_PATH")
        self.assertEqual(event(raw, settings, "L0@50%", mode="open")["status"], "OUT_OF_SERVICE")
        for mode in ("open", "off"):
            self.assertEqual(event(raw, settings, mode=mode)["status"], "DEENERGIZED")
        self.assertEqual(event(raw, settings, zf_ohm=1e7)["status"], "NEGLIGIBLE_CURRENT")
