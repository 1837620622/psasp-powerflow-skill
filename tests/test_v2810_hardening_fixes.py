"""Regression tests for v2.8.10 hardening, consistency and privacy-scan fixes."""
from __future__ import annotations

from io import BytesIO
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "psasp-powerflow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import organize_scripts  # noqa: E402
from pfkit import bridges, deliver, desktop, workspace_mgr  # noqa: E402
from pfkit.common import Problem  # noqa: E402
from pfkit.modeling.network import normalize  # noqa: E402
from pfkit.protection import advanced  # noqa: E402
from pfkit.protection.context import Context  # noqa: E402
from pfkit.reporting import calculation_book, setting_sheet, word  # noqa: E402
from pfkit.standards.coefficients import Coefficients  # noqa: E402


class TestV2810HardeningFixes(unittest.TestCase):
    def test_01_load_consumed_fails_closed_on_corrupt_or_oversized_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.json"
            self.assertEqual(desktop._load_consumed(missing, 100), {})

            bad_json = root / "bad.json"
            bad_json.write_text("{corrupt", encoding="utf-8")
            with self.assertRaisesRegex(Problem, "损坏或类型异常"):
                desktop._load_consumed(bad_json, 100)

            bad_list = root / "list.json"
            bad_list.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(Problem, "损坏或类型异常"):
                desktop._load_consumed(bad_list, 100)

            bad_val = root / "val.json"
            bad_val.write_text(json.dumps({"a" * 64: "not-an-int"}), encoding="utf-8")
            with self.assertRaisesRegex(Problem, "损坏或类型异常"):
                desktop._load_consumed(bad_val, 100)

            huge = root / "huge.json"
            with huge.open("wb") as fp:
                fp.truncate(1_000_001)
            with self.assertRaisesRegex(Problem, "损坏或类型异常"):
                desktop._load_consumed(huge, 100)

    def test_02_token_state_dir_and_lock_reject_non_regular_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            # Directory occupying lock path must be rejected before os.open
            (folder / desktop._TOKEN_STATE_LOCK).mkdir()
            with self.assertRaisesRegex(Problem, "链接或非常规文件"):
                with desktop._token_state_lock(folder):
                    pass

            # Directory occupying state file path must be rejected in _save_consumed
            state_dir = folder / desktop._TOKEN_STATE_FILE
            state_dir.mkdir()
            with self.assertRaisesRegex(Problem, "链接或非常规文件"):
                desktop._save_consumed(state_dir, {"a" * 64: 999999})

    def test_03_render_svg_sanitizes_env_and_rejects_blank_even_without_trim(self):
        from PIL import Image

        white = Image.new("RGB", (64, 64), (255, 255, 255))
        buf = BytesIO()
        white.save(buf, format="PNG")
        white_png = buf.getvalue()
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"></svg>'
        captured = {}

        def fake_run(cmd, env=None, stdin=None, **_kw):
            captured["env"] = env
            captured["stdin"] = stdin
            out_arg = next(a for a in cmd if a.startswith("--screenshot="))
            Path(out_arg.split("=", 1)[1]).write_bytes(white_png)

            class Done:
                returncode = 0

            return Done()

        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-secret", "PYTHONPATH": "C:\\evil"}), \
             patch.object(deliver, "_find_headless_browser", return_value=Path(sys.executable)), \
             patch.object(deliver.subprocess, "run", side_effect=fake_run):
            with self.assertRaisesRegex(Problem, "空白图像"):
                deliver.render_svg_to_png(svg, dpi=150, trim_margin_px=0)
        self.assertIs(captured["stdin"], deliver.subprocess.DEVNULL)
        self.assertNotIn("OPENAI_API_KEY", captured["env"])
        self.assertNotIn("PYTHONPATH", captured["env"])

    def test_04_opendss_rechecks_pywin32_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = {
                "source": dict(bus="S", kv=10, pu=1, hz=50, r1=.01, x1=.2, r0=.04, x0=.5),
                "lines": [dict(id="L1", **{"from": "S", "to": "B"}, km=2, r1=.2, x1=.3,
                               r0=.5, x0=.9, c1=10, c0=5)],
                "loads": [dict(id="D1", bus="B", kv=10, kw=150, kvar=40)],
            }
            current = dict(
                clsid="CLSID-A",
                runtime=dict(path=str(root / "dss.dll"), sha256="a" * 64),
                pywin32="306",
            )
            with patch.object(bridges, "_dss_available"), \
                 patch.object(bridges, "_dss_installation", return_value=current), \
                 patch.object(bridges.subprocess, "run") as launch:
                with self.assertRaisesRegex(Problem, "pywin32"):
                    bridges._opendss(model, root, root / "out", 10,
                                     expected_install={"clsid": "CLSID-A", "pywin32": "307"})
                launch.assert_not_called()

    def test_05_organize_scripts_validates_args_and_isolates_interpreter(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            organize_scripts.save_script(
                work, "probe", "echo.py",
                b"import sys\nprint(sys.flags.utf8_mode, sys.flags.ignore_environment, sys.flags.no_user_site)\n",
            )
            with self.assertRaises(Problem):
                organize_scripts.run_script(work, "probe", "echo.py", arguments=[123])  # type: ignore[list-item]
            with self.assertRaises(Problem):
                organize_scripts.run_script(work, "probe", "echo.py", arguments=["bad" + chr(0) + "x"])
            calls = []
            real_run = organize_scripts.subprocess.run

            def spy(cmd, *a, **kw):
                calls.append(cmd)
                return real_run(cmd, *a, **kw)

            with patch.object(organize_scripts.subprocess, "run", side_effect=spy):
                res = organize_scripts.run_script(work, "probe", "echo.py", arguments=["ok"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(calls[0][1:6], ["-E", "-s", "-B", "-X", "utf8"])
            self.assertEqual(res["stdout"].strip(), "1 1 1")

    def test_06_bus_differential_uses_per_winding_elements_for_3w(self):
        raw = json.loads((ROOT / "skills/psasp-powerflow/assets/options/grid-mutual-3w-example.json").read_text("utf-8"))
        raw["protections"].append({"id": "PBUS", "bus": "C", "types": ["bus_differential"], "ct": "600/5"})
        ctx = Context(normalize(raw), Coefficients())
        recorded = []
        real_extreme = ctx.extreme

        def spy(measure, locs, types, **kw):
            if "穿越电流 T1" in kw.get("label", ""):
                recorded.append((list(locs), list(kw.get("elements", ()))))
            return real_extreme(measure, locs, types, **kw)

        with patch.object(ctx, "extreme", side_effect=spy):
            advanced.bus_differential(ctx, ctx.prot["PBUS"])
        self.assertIn((["C35"], ["T1-H", "T1-M"]), recorded)
        self.assertIn((["C10"], ["T1-H", "T1-L"]), recorded)

    def test_07_zero_busdiff_omitted_from_setting_sheet_and_calc_book(self):
        raw = {
            "name": "zero-busdiff", "base_mva": 100,
            "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}],
            "sources": [{"id": "S", "bus": "A", "sk_max_mva": 2000, "sk_min_mva": 1500}],
            "lines": [{"id": "L1", "from": "A", "to": "B", "length_km": 20, "r1_ohm_km": 0.17, "x1_ohm_km": 0.4}],
            "protections": [{"id": "PBUS", "bus": "B", "types": ["bus_differential"], "ct": "600/5"}],
        }
        model = normalize(raw)
        ctx = Context(model, Coefficients())
        block = advanced.bus_differential(ctx, ctx.prot["PBUS"])
        self.assertEqual(block["stages"][0]["iset_ka"], 0.0)
        self.assertFalse(block["ok"])

        setting = {
            "settings": [{"id": "PBUS", "bus": "B", "at": "B", "ct": "600/5", "bus_differential": block}],
            "coefficients": Coefficients().table(),
            "skipped": [],
            "skipped_stages": [],
            "checks": [],
            "coordination": [],
            "failed": [],
            "notice": "仅供测试核验",
        }
        rows = setting_sheet.setting_rows(setting)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["primary"])
        self.assertEqual(rows[0]["unit"], "")
        self.assertIn("最小动作电流为零", rows[0]["note"])
        self.assertIn("灵敏系数", rows[0]["failed_checks"])

        stream = BytesIO()
        setting_sheet.calculation_book(setting, stream)
        stream.seek(0)
        ws = load_workbook(stream)["母差与纵差"]
        self.assertIsNone(ws["G2"].value)
        self.assertIsNone(ws["I2"].value)
        self.assertIsNone(ws["K2"].value)
        self.assertIn("最小动作电流为零", ws["M2"].value)

        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp) / "calc.docx"
            calculation_book.setting_book(model, setting, docx_path)
            import zipfile
            with zipfile.ZipFile(docx_path) as zf:
                xml = zf.read("word/document.xml").decode("utf-8")
            self.assertIn("未整定（最小动作电流为零，灵敏度不通过）", xml)
            self.assertNotIn("Iset = 0.0 A", xml)

    def test_08_word_column_pcts_rejects_non_finite_explicit_and_caps_wide_tables(self):
        header = ["列1", "列2", "列3"]
        rows = [["a", "b", "c"]]
        for bad in ([math.nan, 1.0, 1.0], [math.inf, 1.0, 1.0], [True, 1.0, 1.0]):
            pcts = word._column_pcts(header, rows, explicit=bad)
            self.assertEqual(sum(pcts), 5000)
            self.assertTrue(all(p > 0 for p in pcts))

        # Very wide table where proportional floors might overshoot 5000 due to max(1, ...)
        wide_header = [f"长表头标题{i}" for i in range(40)]
        pcts_wide = word._column_pcts(wide_header, [["数据内容"] * 40])
        self.assertEqual(sum(pcts_wide), 5000)
        self.assertTrue(all(p >= 1 for p in pcts_wide))

    def test_09_privacy_views_skips_slg_binary_and_scans_pdf_utf16be(self):
        fake_path = "C:" + "\\" + "Users" + "\\" + "Alice" + "\\" + "doc.pdf"
        # SLG magic skips UTF-16 brute-force views
        slg_bytes = b"psasp70-1.0.6" + b"\x00\x01\x02\x03" * 64
        views = workspace_mgr._decode_for_privacy(slg_bytes)
        self.assertEqual(len(views), 1)

        # PDF with UTF-16BE escaped path in /Author string is caught
        escaped = fake_path.replace("\\", "\\\\").encode("utf-16-be")
        # Re-escape ASCII backslash bytes carefully for PDF literal string
        pdf_str = b"".join(b"\\\\" if b == 0x5C else bytes([b]) for b in fake_path.encode("utf-16-be"))
        pdf_u16 = b"%PDF-1.4\n/Author (\xfe\xff" + pdf_str + b")\n%%EOF"
        self.assertTrue(len(escaped) > 0)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "meta.pdf"
            p.write_bytes(pdf_u16)
            with self.assertRaisesRegex(Problem, "隐私"):
                workspace_mgr._privacy_check(p)

            # Clean PDF with binary stream bytes containing NUL does not spawn brute-force views
            clean_pdf = Path(tmp) / "clean.pdf"
            clean_pdf.write_bytes(b"%PDF-1.4\nstream\n\x00\x01\x02\x03" * 100 + b"\nendstream\n%%EOF")
            self.assertEqual(len(workspace_mgr._decode_for_privacy(clean_pdf.read_bytes())), 1)
            workspace_mgr._privacy_check(clean_pdf)

    def test_10_version_and_install_doc_bom_hygiene(self):
        import re
        from pfkit import VERSION

        source = (SCRIPTS / "pfkit" / "__init__.py").read_text(encoding="utf-8")
        declared = re.search(r'^VERSION = "([^"]+)"$', source, re.M).group(1)
        self.assertEqual(VERSION, declared)
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertFalse((ROOT / "docs/install.md").read_bytes().startswith(b"\xef\xbb\xbf"))


if __name__ == "__main__":
    unittest.main()
