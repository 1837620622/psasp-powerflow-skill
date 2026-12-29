"""针对 v2.8.4 审计最小修复（M-1、M-2、L-1、L-2）的回归测试。"""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/psasp-powerflow/scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pfkit import audit  # noqa: E402
from pfkit.common import Problem  # noqa: E402
from pfkit.modeling import equipment  # noqa: E402
from pfkit.modeling.network import normalize  # noqa: E402
from pfkit.reporting import word  # noqa: E402
from pfkit.short_circuit import batch  # noqa: E402
from pfkit.short_circuit.batch import parse_location  # noqa: E402


def _demo():
    return {
        "name": "审计回归", "base_mva": 100,
        "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}, {"id": "C", "kv": 115}],
        "sources": [{"id": "S", "bus": "A", "sk_max_mva": 2000, "sk_min_mva": 1500, "x0_x1": 1.2}],
        "lines": [
            {"id": "L1", "from": "A", "to": "B", "length_km": 30, "r1_ohm_km": 0.17, "x1_ohm_km": 0.4,
             "x0_x1": 3},
            {"id": "L2", "from": "B", "to": "C", "length_km": 20, "r1_ohm_km": 0.17, "x1_ohm_km": 0.4,
             "x0_x1": 3},
        ],
    }


def _tiny_png(w=40, h=20) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x1b\x36\x5d" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


class TestM1ShortCircuitPositions(unittest.TestCase):
    def setUp(self):
        self.model = normalize(_demo())

    def locations(self, options):
        out = batch.run(self.model, {"types": ["3ph"], **options})
        self.assertTrue(out["ok"])
        return [row["location"] for row in out["faults"]]

    def test_one_percent_is_kept_not_swallowed(self):
        locations = self.locations({"positions": [1]})
        self.assertIn("L1@1%", locations)
        self.assertIn("L2@1%", locations)

    def test_values_below_one_are_percentages(self):
        locations = self.locations({"positions": [0.5]})
        self.assertEqual(sorted(set(locations)), ["A", "B", "C", "L1@0.5%", "L2@0.5%"])
        self.assertNotIn("L1@50%", locations)

    def test_lines_dict_values_are_percentages(self):
        locations = self.locations({"lines": {"L1": [1, 0.5]}, "buses": []})
        self.assertEqual(set(locations), {"L1@1%", "L1@0.5%"})
        self.assertEqual(len(locations), 4)  # 2 种默认运行方式 × 2 个位置

    def test_dict_location_keeps_fraction_semantics(self):
        self.assertEqual(parse_location(self.model, {"line": "L1", "position": 1}), ("B", "L1", 1.0))
        self.assertEqual(parse_location(self.model, {"line": "L1", "position": 0.5}), (None, "L1", 0.5))


class TestM2GeneratorGrounding(unittest.TestCase):
    def raw(self, **generator):
        raw = _demo()
        raw["generators"] = [{"id": "G", "bus": "B", "sn_mva": 50, "xd2": 0.2, **generator}]
        return raw

    def test_grounded_without_x0_is_rejected(self):
        with self.assertRaisesRegex(Problem, "grounded.*x0"):
            normalize(self.raw(grounded=True))

    def test_x0_without_grounded_is_rejected(self):
        with self.assertRaisesRegex(Problem, "grounded.*x0"):
            normalize(self.raw(x0=0.15))

    def test_paired_values_are_accepted(self):
        ungrounded = normalize(self.raw())["generators"][0]
        self.assertEqual((ungrounded["grounded"], ungrounded["x0"]), (False, None))
        grounded = normalize(self.raw(grounded=True, x0=0.15))["generators"][0]
        self.assertEqual((grounded["grounded"], grounded["x0"]), (True, 0.15))

    def test_equipment_generator_checks_x0_with_is_not_none(self):
        item = {"sn_mva": 50, "xd2": 0.2, "x2": 0.2, "grounded": True, "x0": 0.0}
        self.assertEqual(equipment.generator(item, 100.0)["z0"], 0j)
        self.assertIsNone(equipment.generator(dict(item, grounded=False), 100.0)["z0"])


class TestL1WordXmlSanitising(unittest.TestCase):
    def test_control_characters_in_title_caption_and_note_produce_well_formed_xml(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            png = folder / "native.png"
            png.write_bytes(_tiny_png())
            doc = word.Document("标题\x0c含控制符")
            doc.table(["母线"], [["A"]], caption="表\x0b注", note="说明\x0c")
            doc.image(png, caption="图\x0c题")
            path = doc.save(folder / "report.docx")
            with zipfile.ZipFile(path) as archive:
                document = archive.read("word/document.xml").decode("utf-8")
                core = archive.read("docProps/core.xml").decode("utf-8")
            root = ET.fromstring(document)
            ET.fromstring(core)
            self.assertNotIn("\x0b", document)
            self.assertNotIn("\x0c", document)
            self.assertNotIn("\x0c", core)
            texts = [node.text for node in root.iter() if node.tag.endswith("}t")]
            self.assertIn("标题含控制符", texts)
            self.assertIn("表 1  表注", texts)
            self.assertIn("注：说明", texts)
            self.assertIn("图 1  图题", texts)


class TestL2DiffExitContract(unittest.TestCase):
    def test_diff_reports_ok_and_cli_returns_two_on_difference(self):
        left = {"converged": True, "buses": [{"id": "A", "vm": 1.0}]}
        same = {"converged": True, "buses": [{"id": "A", "vm": 1.0}]}
        changed = {"converged": True, "buses": [{"id": "A", "vm": 1.1}]}
        self.assertTrue(audit.diff(left, same)["ok"])
        report = audit.diff(left, changed)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changed"], 1)
        import pf
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(pf.Service, "call", return_value={"run": "runs/diff-x", "ok": False}), \
                patch("sys.stdout"):
            self.assertEqual(pf.main(["diff", "a", "--other", "b", "--root", tmp]), 2)


if __name__ == "__main__":
    unittest.main()
