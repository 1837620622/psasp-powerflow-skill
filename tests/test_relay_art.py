"""Regression checks on vector geometry, using synthetic study rows only."""
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))
from pfkit.reporting import diagrams


def network():
    return {
        "buses": [{"id": b, "name": "城北 & 长名称主变电站第一段母线" if b == "B" else b,
                   "kv": {"C": 35, "D": 10}.get(b, 110)} for b in ("A", "B", "C", "D", "T.N", "E")],
        "sources": [{"id": "SYS", "bus": "A"}],
        "generators": [{"id": "G1", "bus": "A", "in_service": False}],
        "lines": [{"id": "L1", "from": "A", "to": "B", "length_km": 10},
                  {"id": "L2", "from": "B", "to": "A", "length_km": 20},
                  {"id": "L3", "from": "B", "to": "E", "length_km": 12}],
        "transformers": [{"id": "T-" + side, "parent": "T", "winding": side, "hv": a, "lv": b,
                          "sn_mva": 31.5, "vector_group": "Yd11"}
                         for side, a, b in (("H", "B", "T.N"), ("M", "T.N", "C"), ("L", "T.N", "D"))],
        "transformers3": [{"id": "T", "star": "T.N", "sn_mva": 31.5, "vector_group": "YNyn0d11"}],
        "protections": [{"id": "PA", "line": "L1", "at": "A"}, {"id": "PB", "line": "L1", "at": "B"},
                        {"id": "PT", "transformer": "T"}, {"id": "母差", "bus": "B"}],
        "modes": [{"name": "检修", "out": ["L3", "T-L"]}]
    }


class RelayArt(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.svg"

    def read(self):
        root = ET.parse(self.path).getroot()
        self.assertFalse(root.findall(".//{*}image"))
        self.assertFalse(any("href" in key for e in root.iter() for key in e.attrib))
        self.assertIn("独立计算", "".join(root.itertext()))
        return root

    def test_parallel_reversed_faults_and_all_protection_sites(self):
        diagrams.protection_map(network(), self.path, ["L1@25%", "L2@25%", "B", "B"])
        root = self.read()
        txt = "".join(root.itertext())
        for label in ("PA", "PB", "PT", "母差", "YNyn0d11", "星形", "G1", "停运"):
            self.assertIn(label, txt)
        marks = {e.get("data-location"): e for e in root.findall(".//*[@data-location]")}
        self.assertEqual(set(marks), {"L1@25%", "L2@25%", "B"})
        a, b = (marks[f"L{i}@25%"] for i in (1, 2))
        self.assertLess(float(a.get("cx")), float(b.get("cx")))
        self.assertNotEqual(a.get("cy"), b.get("cy"))

    def test_distribution_applies_mode_outages_and_shows_one_explicit_case(self):
        rows = [dict(mode="检修", location=loc, type="1ph", zf_ohm=z, fault_ka=k)
                for loc, z, k in [("A", 2, 1.125), ("L2@25%", 2, 1.234), ("A", 5, 0.456)]]
        diagrams.short_circuit_map(network(), {"modes": ["检修"], "faults": rows}, self.path)
        root = self.read()
        txt = "".join(root.itertext())
        for label in ("1.125", "1.234", "单相接地", "2 Ω", "检修"):
            self.assertIn(label, txt)
        self.assertNotIn("0.456", txt)
        for name in ("L3", "T-L"):
            self.assertIsNotNone(root.find(f".//*[@data-branch='{name}'][@stroke-dasharray]"))
