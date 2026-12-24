"""Reference networks must exercise both sides of the original criteria, without overrides."""
from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow"
ASSETS = SKILL / "assets" / "options"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit.common import load
from pfkit.modeling.network import normalize
from pfkit.protection import coordination, simulation
from pfkit.short_circuit.batch import Study
from pfkit.standards.coefficients import Coefficients


class ReferenceNetworks(unittest.TestCase):
    def test_counterexamples_are_unchanged(self):
        for name, digest in (
            ("grid-example", "046758a2c7b1b8c64a62f915744c74d88a85e55b4ed983d959abb39c3fbf86df"),
            ("grid-mutual-3w-example", "cfd66793ce34f7fc7757f9d5e41cbcb7e260179923666b4de26e56821e731004"),
        ):
            content = (ASSETS / (name + ".json")).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(hashlib.sha256(content).hexdigest(), digest)

    def positive(self, prefix, count):
        raw = load(ASSETS / (prefix + "-pass.json"))
        original = load(ASSETS / (prefix + "-example.json"))
        self.assertTrue({"coefficients", "criteria", "scan_step"}.isdisjoint(raw))
        self.assertEqual(raw["modes"], original["modes"])
        types = {p["id"]: set(p["types"]) for p in raw["protections"]}
        for p in original["protections"]:
            self.assertTrue(set(p["types"]) <= types[p["id"]])
        m = normalize(raw)
        r = coordination.run(m)
        self.assertTrue(r["ok"], r["failed"])
        self.assertEqual(r["checked_count"], count)
        for k in ("failed", "findings", "skipped", "skipped_stages", "cut_points"):
            self.assertEqual(r[k], [])
        self.assertEqual(r["coefficients"], Coefficients().table())
        for row in r["checks"]:
            if row["required"] == "参考":
                self.assertGreater(row["value"], 1)
            elif "margin" in row:
                self.assertGreaterEqual(row["margin"], 0)
        self.assertEqual(set(types), {p["id"] for p in r["settings"]})
        self.assertEqual(len(types), len(r["settings"]))
        return raw, r, {p["id"]: p for p in r["settings"]}

    def test_radial_branch_reach_and_winding_limit(self):
        raw, r, by = self.positive("grid", 74)
        for pid, minimum in (("P2", 0.251894), ("P3", 0.196037)):
            self.assertAlmostEqual(by[pid]["overcurrent"]["stages"][0]["range_min"], minimum, places=5)
        for pid, block, ratio in (("P1", "zero_sequence", 2.568705), ("P2", "overcurrent", 2.097686)):
            self.assertAlmostEqual(by[pid][block]["stages"][1]["checks"][0]["actual"], ratio, places=5)
        # An isolated delta winding cannot yield a successful ground-fault clearing claim.
        case = simulation.simulate(normalize(raw), r, [dict(location="C10", type="1ph")], Coefficients())
        self.assertFalse(case["ok"])
        self.assertFalse(case["events"][0]["isolated"])

    def test_sectionalised_corridor_measured_from_both_terminals(self):
        raw, r, by = self.positive("grid-mutual-3w", 138)
        for pid in ("P1", "P2", "P1B", "P2B"):
            review = by[pid]["zero_sequence"]["direction_review"]
            self.assertIs(review["controlling_forward"], True)
            self.assertIs(review["order_inverted"], False)
        # Independent phase-domain solution, terminal magnitudes in kA, L2 earthed only at its ends.
        study = Study(normalize(raw))
        for fault, total, left, right in (("1ph", 13.760874, 7.218502, 6.542667),
                                          ("2phg", 11.182386, 5.865912, 5.316714)):
            result = study.fault("Ⅱ线检修两端接地", "L1@50%", fault)
            readings = {b["id"]: b["i3i0_ka"] for b in result["branches"]}
            self.assertAlmostEqual(result["i3i0_ka"], total, places=5)
            self.assertAlmostEqual(readings["L1#1"], left, places=5)
            self.assertAlmostEqual(readings["L1#2"], right, places=5)

        # Static checks alone miss a second circuit trip under stronger mutual coupling.
        events = [dict(location="L1@99.9%", type="1ph", permanent=p) for p in (False, True)]
        good = simulation.simulate(normalize(raw), r, events, Coefficients())
        self.assertTrue(good["ok"])
        self.assertTrue(all(e["tripped"] == ["L1"] for e in good["events"]))
        raw["mutuals"][0].update(r0m_ohm_km=0.15, x0m_ohm_km=0.55)
        stronger = normalize(raw)
        revised = coordination.run(stronger)
        bad = simulation.simulate(stronger, revised, events, Coefficients())
        self.assertFalse(bad["ok"])
        self.assertTrue(all(e["isolated"] and not e["selective"] and e["tripped"] == ["L1", "L2"]
                            for e in bad["events"]))


class SweepCoverage(unittest.TestCase):
    def test_sweep_includes_both_terminal_neighbourhoods_and_all_live_modes(self):
        sys.path.insert(0, str(SKILL.parents[1] / "tools"))
        self.addCleanup(sys.path.pop, 0)
        from check_selectivity import iter_cases
        for name, count in (("grid-pass", 7272), ("grid-mutual-3w-pass", 8888)):
            model = normalize(load(ASSETS / f"{name}.json"))
            events = list(iter_cases(model, dense=True))
            self.assertEqual(len({tuple(e.items()) for e in events}), count)
            self.assertEqual(len(events), count)
            self.assertEqual({e["type"] for e in events}, {"1ph", "2ph", "2phg", "3ph"})
            self.assertIn(dict(mode="最小运行方式", location="L1@0.1%", type="2ph", permanent=False), events)
            self.assertIn(dict(mode="最大运行方式", location="L1@99.9%", type="1ph", permanent=True), events)
            self.assertFalse(any(e["mode"] == "Ⅱ线检修两端接地" and e["location"].startswith("L2@") for e in events))
