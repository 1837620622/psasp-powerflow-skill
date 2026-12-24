"""Watcher checks with an existing PowSyBl export. No PSASP run or GUI is assumed."""
import csv
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/psasp-powerflow/scripts"))
from pfkit import deliver
from pfkit.common import Problem, digest, load


class DeliveryChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "现场工作区"
        self.dest = self.root / "runs" / "批量收图"
        self.dest.mkdir(parents=True)
        (self.root / "另存 图纸").mkdir()
        self.svg = ROOT / "docs/media/ieee14-vl4.svg"
        self.assertEqual(digest(self.svg), load(self.svg.with_suffix(".json"))["diagram_sha256"])

    def watch(self, names, send, timeout=8):
        errors = []

        def publish_existing_export():
            try:
                deadline = time.monotonic() + 10
                while not (self.dest / "exports").exists():
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Watcher did not start")
                    time.sleep(.01)
                send(self.svg.read_bytes())
            except Exception as exc:
                errors.append(exc)

        t = threading.Thread(target=publish_existing_export, daemon=True)
        t.start()
        try:
            result = deliver.collect(self.root, self.dest, {"files": names, "timeout": timeout})
        finally:
            t.join(11)
        self.assertFalse(errors)
        self.assertFalse(t.is_alive())
        self.assertEqual(load(self.dest / "index.json"), result)
        self.assertEqual(digest(self.dest / "index.csv"), result["index_sha256"])
        self.assertFalse(result["producer_verified"])
        self.assertFalse(result["verified_simulation"])
        return result

    def test_pair_cannot_pass_with_a_renamed_copy(self):
        names = ["最大负荷潮流分布图.svg", "最小负荷潮流分布图.svg"]

        def send(body):
            for name in names:
                (self.root / name).write_bytes(body)

        receipt = self.watch(names, send)
        self.assertFalse(receipt["ok"])
        self.assertFalse(receipt["ready_for_delivery"])
        self.assertFalse(receipt["timed_out"])
        self.assertTrue(any("完全相同" in w for w in receipt["warnings"]))

    @staticmethod
    def _bmp(color, dpi=96, *, blank=False):
        from PIL import Image, ImageColor
        bio = BytesIO()
        with Image.new("RGB", (3, 4), "white") as img:
            if not blank:
                img.putpixel((1, 2), ImageColor.getrgb(color))
            img.save(bio, format="BMP", dpi=(dpi, dpi))
        return bio.getvalue()

    def test_pair_rejects_same_pixels_with_different_headers(self):
        names = ["最大负荷潮流分布图.bmp", "最小负荷潮流分布图.bmp"]
        a, b = self._bmp("red"), self._bmp("red", dpi=300)
        self.assertNotEqual(a, b)

        def send(_):
            for name, body in zip(names, (a, b), strict=True):
                (self.root / name).write_bytes(body)

        receipt = self.watch(names, send)
        self.assertFalse(receipt["ok"])
        rows = receipt["received"]
        self.assertEqual(rows[0]["pixel_sha256"], rows[1]["pixel_sha256"])
        self.assertNotEqual(rows[0]["sha256"], rows[1]["sha256"])
        self.assertTrue(rows[1]["duplicate_of"])

    def test_pair_rejects_blank_export(self):
        names = ["最大负荷潮流分布图.bmp", "最小负荷潮流分布图.bmp"]

        def send(_):
            (self.root / names[0]).write_bytes(self._bmp("red"))
            (self.root / names[1]).write_bytes(self._bmp("blue", blank=True))

        receipt = self.watch(names, send, timeout=2)
        self.assertFalse(receipt["ok"])
        self.assertEqual(receipt["missing"], [names[1]])
        self.assertIn("空图", receipt["reasons"][names[1]])

    def test_pair_recognizes_changed_received_source(self):
        names = ["最大负荷潮流分布图.bmp", "最小负荷潮流分布图.bmp"]
        initial = self._bmp("red")

        def send(_):
            (self.root / names[0]).write_bytes(initial)
            dest = self.dest / "exports" / names[0]
            limit = time.monotonic() + 5
            while not dest.exists() or dest.stat().st_size != len(initial):
                if time.monotonic() >= limit:
                    raise RuntimeError("first export not collected")
                time.sleep(.02)
            (self.root / names[0]).write_bytes(self._bmp("yellow"))
            (self.root / names[1]).write_bytes(self._bmp("blue"))

        receipt = self.watch(names, send)
        self.assertFalse(receipt["ok"])
        self.assertEqual(receipt["changed_sources"], [names[0]])
        self.assertEqual((self.dest / "exports" / names[0]).read_bytes(), initial)

    def test_original_bytes_and_duplicate_detection(self):
        names = ["另存 图纸/当前图.svg", "再次导出.svg"]

        def send(body):
            with (self.root / names[0]).open("xb") as f:
                f.write(body[:512])
                f.flush()
                time.sleep(.65)
                f.write(body[512:])
            (self.root / names[1]).write_bytes(body)

        result = self.watch(names, send)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["count"], 2)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertEqual(len([r for r in result["received"] if r["duplicate_of"]]), 1)
        for name, row in zip(names, result["received"], strict=True):
            self.assertEqual(row["requested"], name)
            self.assertEqual(row["sha256"], digest(self.svg))
            self.assertEqual((self.dest / row["file"]).read_bytes(), self.svg.read_bytes())
            self.assertEqual((self.root / name).read_bytes(), self.svg.read_bytes())

    def test_single_deadline_keeps_partial_evidence_and_rejects_false_headers(self):
        names = ["未另存.pdf", "真实原图.svg", "后缀不符.emf", "缺图.wmf"]

        def send(body):
            (self.root / names[1]).write_bytes(body)
            (self.root / names[2]).write_bytes(body)

        result = self.watch(names, send, timeout=4)
        self.assertFalse(result["ok"])
        self.assertTrue(result["timed_out"])
        self.assertLess(result["elapsed_seconds"], 6)
        self.assertEqual(result["count"], 1, result)
        self.assertEqual(result["missing"], [names[0], names[2], names[3]])
        self.assertIn("EMF", result["reasons"][names[2]])
        self.assertEqual(result["received"][0]["sha256"], digest(self.svg))
        with (self.dest / "index.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["requested"] for r in rows], names)
        self.assertEqual([r["status"] for r in rows], ["missing", "received", "missing", "missing"])

    def test_preflight_refuses_occupied_or_ambiguous_names(self):
        occupied = self.root / "线路A.svg"
        occupied.write_bytes(self.svg.read_bytes())
        for names in ([], ["线路A.svg"], ["线路a.SVG"], ["线路Ａ.svg"],
                      ["另存 图纸/a.svg", "另存 图纸\\Ａ.SVG"],
                      ["a.svg", "A.SVG"], ["a.svg "], ["../出界.svg"], ["runs/新图.emf"],
                      ["内部/新图.emf"], ["a.txt"], ["C:\\图.svg"], ["图.exe"], ["nul.svg"]):
            with self.subTest(names=names), self.assertRaises(Problem):
                deliver.collect(self.root, self.dest, {"files": names, "timeout": 1})
        self.assertEqual(occupied.read_bytes(), self.svg.read_bytes())
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_target_and_directory_links_rejected(self):
        try:
            (self.root / "图.svg").symlink_to(self.root / "未创建.svg")
            (self.root / "别名").symlink_to(self.root / "另存 图纸", target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks unavailable")
        for name in ("图.svg", "别名/图.svg"):
            with self.subTest(name=name), self.assertRaises(Problem):
                deliver.collect(self.root, self.dest, {"files": [name], "timeout": 1})

    def test_new_hard_link_is_not_a_new_export(self):
        original = self.root / "既有文件.svg"
        original.write_bytes(self.svg.read_bytes())
        check_link = self.root / "硬链接试验"
        try:
            check_link.hardlink_to(original)
        except OSError:
            self.skipTest("Hard links unavailable")
        check_link.unlink()

        def send(body):
            (self.root / "新图.svg").hardlink_to(original)

        result = self.watch(["新图.svg"], send, timeout=3)
        self.assertEqual(result["missing"], ["新图.svg"])
        self.assertIn("硬链接", result["reasons"]["新图.svg"])
        self.assertEqual(result["count"], 0)
        self.assertEqual(digest(original), digest(self.svg))

    def test_raster_header_alone_cannot_pass(self):
        damaged = b"\x89PNG\r\n\x1a\n" + bytes(4) + b"IHDR" + bytes(40) + b"IEND" + bytes(4)
        with self.assertRaisesRegex(Problem, "PNG"):
            deliver._check_content(".png", damaged)

    def test_options_are_closed(self):
        for options in ({"files": "a.svg"}, {"files": ["a.svg"], "timeout": True},
                        {"files": ["a.svg"], "timeout": 0},
                        {"files": ["a.svg"], "command": "save"}):
            with self.assertRaises(Problem):
                deliver.collect(self.root, self.dest, options)


if __name__ == "__main__":
    unittest.main()
