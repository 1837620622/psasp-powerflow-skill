"""Synthetic relay tests. These use only the package's independent sequence network."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit.common import Problem
from pfkit.modeling.network import normalize
from pfkit.protection import advanced, coordination, overcurrent
from pfkit.protection.context import Context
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


class SolverErrors(unittest.TestCase):
    def setUp(self):
        raw, _ = feeders()
        raw["lines"][0]["max_load_a"] = 200
        raw["buses"].append({"id": "C", "kv": 115})
        raw["lines"].append({"id": "LB", "from": "B", "to": "C", "length_km": 10, "x1_ohm_km": 0.4})
        raw["protections"].append({"id": "PB", "line": "LB", "types": ["overcurrent"]})
        self.ctx = Context(normalize(raw), Coefficients())
        self.p = self.ctx.prot["P0"]

    def test_solver_exception_is_not_a_reason_to_retry_with_open_breaker(self):
        original = self.ctx.fault

        def fail_first(mode, location, fault_type):
            if location == "B":
                raise Problem("synthetic solve error")
            return original(mode, location, fault_type)

        with patch.object(self.ctx, "fault", side_effect=fail_first), self.assertRaisesRegex(Problem, "solve error"):
            self.ctx.end_min(self.p, lambda r: self.ctx.through(self.p, r), ["2ph"], "test")

    def test_sequential_fault_solver_exception_is_not_a_dead_bus(self):
        original = self.ctx.fault

        def fail_after_opening(mode, location, fault_type):
            if location == "B":
                return {"branches": []}
            if mode.startswith("最大"):
                raise Problem("synthetic solve error")
            return original(mode, location, fault_type)

        with patch.object(self.ctx, "fault", side_effect=fail_after_opening), self.assertRaisesRegex(Problem, "solve error"):
            self.ctx.end_min(self.p, lambda r: self.ctx.through(self.p, r), ["2ph"], "test")

    def test_remote_backup_and_bus_checks_propagate_fault_errors(self):
        original = self.ctx.fault

        def fail_remote(mode, location, fault_type):
            if location == "C":
                raise Problem("synthetic solve error")
            return original(mode, location, fault_type)

        with patch.object(self.ctx, "fault", side_effect=fail_remote):
            with self.assertRaisesRegex(Problem, "solve error"):
                overcurrent.stage3(self.ctx, self.p, {})
            with self.assertRaisesRegex(Problem, "solve error"):
                advanced.bus_differential(self.ctx, {"bus": "B", "id": "BUS"})


class AvailableElements(unittest.TestCase):
    def test_skip_outaged_protection_and_disconnected_downstream(self):
        raw, _ = feeders()
        raw["buses"].append({"id": "C", "kv": 115})
        raw["lines"].append({"id": "LB", "from": "B", "to": "C", "length_km": 10,
                             "x1_ohm_km": 0.4, "in_service": False})
        raw["protections"].append({"id": "PB", "line": "LB", "types": ["distance"]})
        model = normalize(raw)
        ctx = Context(model, Coefficients())
        self.assertEqual(ctx.modes_with(["LB"]), [])
        self.assertEqual(ctx.downstream(ctx.prot["P0"]), [])
        result = coordination.run(model)
        self.assertEqual([p["id"] for p in result["settings"]], ["P0"])
        self.assertEqual([p["id"] for p in result["skipped"]], ["PB"])
        with self.assertRaisesRegex(Problem, "停运"):
            coordination.run(model, {"protections": ["PB"]})

    def test_do_not_pair_feeders_that_are_never_in_service_together(self):
        raw, _ = feeders()
        raw["buses"].append({"id": "C", "kv": 115})
        raw["lines"].append({"id": "LB", "from": "B", "to": "C", "length_km": 10, "x1_ohm_km": 0.4})
        raw["protections"].append({"id": "PB", "line": "LB", "types": ["distance"]})
        raw["modes"] = [{"name": "one", "out": ["LB"]}, {"name": "two", "out": ["L0"]}]
        ctx = Context(normalize(raw), Coefficients())
        self.assertEqual(ctx.modes_with(["L0"]), ["one"])
        self.assertEqual(ctx.modes_with(["LB"]), ["two"])
        self.assertEqual(ctx.downstream(ctx.prot["P0"]), [])

    def test_open_local_terminal_never_borrows_a_remote_branch_current(self):
        raw, _ = feeders()
        raw["sources"].append({"id": "SB", "bus": "B", "sk_max_mva": 1000})
        raw["protections"][0]["at"] = "B"
        model = normalize(raw)
        model["modes"][0]["open_ends"] = [["L0", "B"]]
        ctx = Context(model, Coefficients())
        result = ctx.fault(ctx.mode_names[0], "L0@50%", "3ph")
        self.assertGreater(result["fault_ka"], 0)
        self.assertEqual(ctx.through(ctx.prot["P0"], result), 0.0)

    def test_sequential_fault_never_restores_an_already_open_terminal(self):
        raw, _ = feeders()
        raw["sources"].append({"id": "SB", "bus": "B", "sk_max_mva": 1000})
        model = normalize(raw)
        for mode in model["modes"]:
            mode["open_ends"] = [["L0", "A0"]]
        ctx = Context(model, Coefficients())
        p = ctx.prot["P0"]
        with self.assertRaisesRegex(Problem, "没有故障电流"):
            ctx.end_min(p, lambda r: ctx.through(p, r), ["2ph"], "test")


class RelayOptions(unittest.TestCase):
    def setUp(self):
        raw, _ = feeders()
        raw["protections"][0]["id"] = "P"
        raw["modes"] = [{"name": "A", "kind": "max"}, {"name": "B", "kind": "min"}]
        self.model = normalize(raw)

    def test_boolean_options_do_not_coerce_strings_or_integers(self):
        for key in ("adaptive", "directional", "reclose_all"):
            for value in ("false", "true", 0, 1, None):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(Problem, key):
                    coordination.run(self.model, {key: value})
        for value in (False, True):
            options = dict(adaptive=value, directional=value, reclose_all=value)
            relay = coordination.run(self.model, options)["settings"][0]
            for field in ("adaptive", "directional", "recloser"):
                self.assertEqual(field in relay, value)

    def test_selections_are_arrays_of_names(self):
        for key, name in (("modes", "A"), ("protections", "P")):
            for value in (name, {name: True}, [1], [""]):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(Problem, key):
                    coordination.run(self.model, {key: value})

    def test_simulation_defaults_to_first_setting_mode(self):
        for selected in (["B"], ["B", "A"]):
            result = coordination.run(self.model, {"modes": selected, "protections": ["P"]})
            sim = simulate(self.model, result, [{"location": "L0@50%"}], Coefficients())
            self.assertEqual(sim["events"][0]["mode"], "B")
        sim = simulate(self.model, result, [{"location": "L0@50%", "mode": "A"}], Coefficients())
        self.assertEqual(sim["events"][0]["mode"], "A")

    def test_event_requires_a_real_boolean_for_permanence(self):
        result = coordination.run(self.model)
        for value in ("false", "true", 0, 1, None):
            with self.subTest(value=value), self.assertRaisesRegex(Problem, "permanent"):
                simulate(self.model, result, [{"location": "B", "permanent": value}], Coefficients())


class SettingInputBounds(unittest.TestCase):
    def test_zero_lower_time_bound_allows_zero_but_not_negative_delays(self):
        for key in ("t_accel", "t_i1"):
            with self.subTest(key=key):
                self.assertEqual(Coefficients({key: 0})[key], 0)
                with self.assertRaises(Problem):
                    Coefficients({key: -0.001})

    def test_invalid_criteria_fail_during_setup(self):
        invalid = (
            [], None, "12", [1], [[10]], [[10, 1, 2]], [[True, 1]], [[10, False]],
            [[float("nan"), 1]], [[10, float("nan")]], [[10, float("inf")]], [[10, None]],
            [[-1, 1]], [[0, 1]], [[10, -1]], [[10, 0]], [[20, 1.5], [20, 1.4]],
            [[50, 1.4], [20, 1.5]], [[float("inf"), 1.5], [10, 1.4]], [["1e999", 1.4]],
        )
        for bands in invalid:
            with self.subTest(bands=bands), self.assertRaisesRegex(Problem, "ksen_i2"):
                Coefficients(criteria={"ksen_i2": bands})
        with self.assertRaises(Problem):
            Coefficients(criteria=[])

    def test_length_band_boundaries_and_finite_last_band_are_preserved(self):
        settings = Coefficients(criteria={"ksen_i2": [[5, 1.6], ["15", "1.55"], [float("inf"), 1.5]],
                                          "ksen_z2": ((10, 1.8), (40, 1.6))})
        self.assertEqual([settings.required("ksen_i2", km) for km in (5, 10, 15, 100)], [1.6, 1.55, 1.55, 1.5])
        self.assertEqual(settings.required("ksen_z2", 90), 1.6)
        self.assertEqual(settings.required("ksen_0_2", 90), 1.3)
        self.assertEqual(Coefficients().required("ksen_i2", 20), 1.5)
