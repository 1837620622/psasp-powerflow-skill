"""Synthetic relay tests. These use only the package's independent sequence network."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit.modeling.network import normalize
from pfkit.protection.simulation import simulate
from pfkit.standards.coefficients import Coefficients


def feeders(count=1):
    """Independent feeds to one bus, with deliberately distinct relay times."""
    model = {"buses": [{"id": "B", "kv": 115}], "lines": [], "sources": [], "protections": []}
    entries = []
    for i in range(count):
        bus, line, pid = f"A{i}", f"L{i}", f"P{i}"
        model["buses"].append({"id": bus, "kv": 115})
        model["sources"].append({"id": f"S{i}", "bus": bus, "sk_max_mva": 2000})
        model["lines"].append({"id": line, "from": bus, "to": "B", "length_km": 20, "x1_ohm_km": 0.4})
        model["protections"].append({"id": pid, "line": line, "types": ["overcurrent"]})
        entries.append(dict(id=pid, overcurrent=dict(stages=[dict(stage="Ⅰ段", iset_ka=0.1, t_s=i / 10)])))
    return model, dict(settings=entries)


class IsolationEvidence(unittest.TestCase):
    def assert_uncleared(self, result):
        self.assertFalse(result["ok"])
        for row in result["events"]:
            self.assertFalse(row["isolated"])
            self.assertFalse(row["selective"])
            self.assertIsNone(row["cleared_s"])
            self.assertTrue(row["sequence"])

    def test_outaged_targets_and_dead_bus_do_not_pass(self):
        raw, entries = feeders()
        raw["modes"] = [{"name": "检修", "out": ["L0"]}]
        result = simulate(normalize(raw), entries, [{"location": loc} for loc in ("B", "L0@50%", "L0@0%")],
                          Coefficients())
        self.assert_uncleared(result)
        self.assertIn("不带电", result["events"][0]["sequence"][0]["event"])
        self.assertIn("停运", result["events"][2]["sequence"][0]["event"])
        raw["modes"][0]["out"] = []
        raw["lines"][0]["in_service"] = False
        self.assert_uncleared(simulate(normalize(raw), entries, [{"location": "L0@50%"}], Coefficients()))

    def test_zero_initial_current_and_unprotected_fault_have_no_clearing_time(self):
        raw, _ = feeders()
        raw["sources"][0]["grounded"] = False
        events = [dict(location="B", type=t) for t in ("1ph", "3ph")]
        result = simulate(normalize(raw), {"settings": []}, events, Coefficients())
        self.assert_uncleared(result)
        self.assertIn("故障电流近似为零", result["events"][0]["sequence"][0]["event"])
        self.assertIn("无保护动作", result["events"][1]["sequence"][0]["event"])

    def test_action_limit_requires_a_final_network_check(self):
        raw, entries = feeders(13)
        result = simulate(normalize(raw), entries, [{"location": "B"}], Coefficients())
        self.assert_uncleared(result)
        self.assertIn("上限", result["events"][0]["sequence"][-1]["event"])
        raw, entries = feeders(12)
        result = simulate(normalize(raw), entries, [{"location": "B"}], Coefficients())
        self.assertTrue(result["ok"])
        self.assertEqual(result["events"][0]["cleared_s"], result["events"][0]["sequence"][-1]["t_s"])


class BreakerState(unittest.TestCase):
    def test_only_breakers_with_reclosers_reclose_and_accelerate(self):
        raw, entries = feeders()
        raw["sources"].append({"id": "SB", "bus": "B", "sk_max_mva": 1000})
        raw["protections"][0]["types"].append("recloser")
        raw["protections"].append({"id": "PB", "line": "L0", "at": "B", "types": ["overcurrent"]})
        entries["settings"].append(dict(id="PB", overcurrent=dict(stages=[dict(stage="Ⅰ段", iset_ka=0.1, t_s=0)])))
        entries["settings"][0]["recloser"] = {"stages": [{"t_s": 1.0}]}
        events = [dict(location="L0@50%", permanent=v) for v in (True, False)]
        result = simulate(normalize(raw), entries, events, Coefficients())
        self.assertTrue(result["ok"])
        for row in result["events"]:
            operations = row["sequence"]
            self.assertEqual([s["protection"] for s in operations if s["event"] == "重合闸"], ["P0"])
            tripped = [s["protection"] for s in operations if s["event"] == "跳闸"]
            self.assertEqual(tripped, ["P0", "PB", "P0"] if row["permanent"] else ["P0", "PB"])

    def test_previously_open_end_remains_open(self):
        raw, entries = feeders()
        raw["sources"].append({"id": "SB", "bus": "B", "sk_max_mva": 1000})
        model = normalize(raw)
        mode = model["modes"][0]
        mode["open_ends"] = [["L0", "B"]]
        entries["settings"][0]["recloser"] = {"stages": [{"t_s": 1.0}]}
        result = simulate(model, entries, [{"location": "L0@50%"}], Coefficients())
        self.assertTrue(result["ok"])
        self.assertEqual(mode["open_ends"], [["L0", "B"]])
