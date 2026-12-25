"""Synthetic unit tests for PSASP 7.x .slg parser, aesthetic audit and topology-preserving beautifier."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit import slg


def _put_label(rec: bytearray, start: int, index: int, text: str, x: int, y: int, dx: int, dy: int,
               *, font_name: str = "宋体", font_pt: int = 9, font_weight: int = 50):
    a = start + index * 222
    fn_raw = font_name.encode("gb18030")[:63]
    rec[a - 91:a - 91 + len(fn_raw)] = fn_raw
    struct.pack_into("<ii", rec, a - 27, font_pt, font_weight)
    raw = text.encode("gb18030")[:63]
    rec[a:a + len(raw)] = raw
    struct.pack_into("<ii", rec, a + 78, dx, dy)
    struct.pack_into("<ii", rec, a + 113, x + dx, y + dy)


def _synthetic_slg() -> bytes:
    header = bytearray(slg.HEADER_SIZE)
    header[:13] = b"psasp70-1.0.6"
    # Counts: 2 buses, 1 generator, 0 load, 1 line, 0 t2w, 0 t3w, 0 pcap, 2 wires
    struct.pack_into("<H", header, 3466, 2)
    struct.pack_into("<H", header, 3468, 1)
    struct.pack_into("<H", header, 3472, 1)
    struct.pack_into("<H", header, 3504, 2)
    # Editable font block at 3626 (size=10, style=3, name=宋体)
    struct.pack_into("<ii", header, 3626, 10, 3)
    font_raw = "宋体".encode("gb18030")
    header[3634:3634 + len(font_raw)] = font_raw

    # Bus 1 (637B) & Bus 2 (636B due to native trailing trim)
    buses = []
    for idx, (rid, nm, bx, by) in enumerate(((101, "BUS1", 200, 200), (102, "BUS2", 600, 200)), 1):
        rec = bytearray(637)
        rec[0] = 1
        struct.pack_into("<h", rec, 6, 200)
        struct.pack_into("<5i", rec, 28, rid, idx, idx, bx, by)
        # Deliberately place label on top of the bus bar to trigger aesthetic penalty
        _put_label(rec, 165, 0, nm, bx, by, -10, 0)
        _put_label(rec, 165, 1, "110.000", bx, by, 70, -24)
        buses.append(rec[:636] if idx == 2 else rec)

    # Generator 1 (628B) with deliberately colliding labels
    gen = bytearray(628)
    gen[0] = 2
    struct.pack_into("<5i", gen, 28, 201, 1, 3, 120, 120)
    _put_label(gen, 157, 0, "Gen_1", 120, 120, -20, -20)
    _put_label(gen, 157, 1, "1.00+j0.00", 120, 120, -20, -20)

    # Line 1 (1294B) including J-end flow (index 3) and loss (index 4) colliding deliberately
    line = bytearray(1294)
    line[0] = 4
    struct.pack_into("<5i", line, 28, 301, 1, 4, 400, 200)
    _put_label(line, 157, 0, "AC_1", 400, 200, -10, 0)
    _put_label(line, 157, 2, "0.01+j0.04", 400, 200, -10, 2)
    _put_label(line, 157, 3, "0.52-j0.07", 400, 200, -10, 2)
    _put_label(line, 157, 4, "0.00-j0.04", 400, 200, -10, 2)

    # Wire 1: slightly slanted (2px off) between Bus1 and Line1
    w1 = bytearray(100)
    struct.pack_into("<3i", w1, 0, 501, 101, 301)
    w1[16] = 1
    w1[17] = 1
    w1_pts = struct.pack("<4i", 300, 200, 384, 202)

    # Wire 2: Bus1 to Gen1
    w2 = bytearray(100)
    struct.pack_into("<3i", w2, 0, 502, 101, 201)
    w2[16] = 1
    w2[17] = 1
    w2_pts = struct.pack("<4i", 120, 130, 120, 200)

    return bytes(header) + b"".join(buses) + bytes(gen) + bytes(line) + bytes(w1) + w1_pts + bytes(w2) + w2_pts + b"\x00" * 36


class SLGTests(unittest.TestCase):
    def test_roundtrip_audit_and_beautify_preserve_topology(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "orig.slg"
            dst = Path(tmp) / "pretty.slg"
            raw = _synthetic_slg()
            src.write_bytes(raw)
            info = slg.inspect_slg(src)
            self.assertTrue(info["roundtrip_exact"])
            self.assertEqual(info["element_count"], 4)
            self.assertEqual(info["wire_count"], 2)
            self.assertGreater(info["aesthetic"]["label_overlaps"], 0)
            self.assertGreater(info["aesthetic"]["non_orthogonal_wires"], 0)
            self.assertLess(info["aesthetic"]["score"], 90)

            res = slg.beautify_slg(src, dst, options={"font_size": 12, "snap_tolerance": 3})
            self.assertTrue(res["ok"])
            self.assertTrue(res["topology_preserved"])
            self.assertGreater(res["after_score"], res["before_score"])
            self.assertEqual(res["after"]["non_orthogonal_wires"], 0)
            self.assertEqual(src.read_bytes(), raw)  # original never modified
            self.assertEqual(dst.stat().st_size, len(raw))
            with self.assertRaises(ValueError):
                slg.beautify_slg(src, src)
            after_info = slg.inspect_slg(dst)
            self.assertEqual(after_info["font"]["size"], 12)
            # Verify every editable element label's Qt4 QFont size upgraded to 12pt
            parsed_after = slg.parse_slg(dst.read_bytes())
            label_fonts = [
                lb["font_size"]
                for el in parsed_after["elements"]
                for lb in el["labels"]
                if lb["font_editable"]
            ]
            self.assertTrue(label_fonts)
            self.assertTrue(all(pt == 12 for pt in label_fonts), label_fonts)
            # Verify line J-end flow (index 3) and loss (index 4) were repositioned cleanly
            line_after = next(el for el in parsed_after["elements"] if el["kind"] == "acline")
            self.assertEqual(line_after["labels"][3]["text"], "0.52-j0.07")
            self.assertEqual(line_after["labels"][4]["text"], "0.00-j0.04")
            self.assertEqual(res["after"]["label_overlaps"], 0)
