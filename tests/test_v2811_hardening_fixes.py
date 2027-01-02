"""Regression tests for v2.8.11: PDF privacy scan coverage, path regex, state-path errors, env hardening."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "psasp-powerflow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pfkit import desktop, scratch, workspace_mgr  # noqa: E402
from pfkit.common import Problem  # noqa: E402

WIN_PATH = "C:" + "\\" + "Users" + "\\" + "CK" + "\\" + "secret" + "\\" + "model.psasp"


def _octal_literal(raw: bytes) -> bytes:
    """Encode raw bytes as a PDF literal string with three-digit octal escapes."""
    return b"(" + b"".join(b"\\%03o" % b for b in raw) + b")"


def _mixed_literal(text: str) -> bytes:
    """UTF-16BE text as a PDF literal string mixing named escapes and octal escapes."""
    raw = b"\xfe\xff" + text.encode("utf-16-be")
    named = {0x0A: b"\\n", 0x0D: b"\\r", 0x09: b"\\t", 0x08: b"\\b", 0x0C: b"\\f",
             0x5C: b"\\\\", 0x28: b"\\(", 0x29: b"\\)"}
    return b"(" + b"".join(named.get(b, b"\\%03o" % b) for b in raw) + b")"


def _hex_string(raw: bytes, upper: bool = True) -> bytes:
    digits = raw.hex()
    return ("<" + (digits.upper() if upper else digits) + ">").encode("ascii")


def _hits(data: bytes) -> list[bool]:
    return [bool(workspace_mgr._PRIVACY_RE.search(view)) for view in workspace_mgr._decode_for_privacy(data)]


class TestV2811HardeningFixes(unittest.TestCase):
    def test_01_pdf_octal_escaped_utf16_path_is_detected(self):
        # Raw view cannot see the path; only the unescaped literal string reveals it.
        pdf = b"%PDF-1.4\n/Title " + _octal_literal(b"\xfe\xff" + WIN_PATH.encode("utf-16-be")) + b"\n%%EOF"
        self.assertEqual(_hits(pdf), [False, True])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "octal.pdf"
            target.write_bytes(pdf)
            with self.assertRaisesRegex(Problem, "隐私"):
                workspace_mgr._privacy_check(target)

    def test_02_pdf_hex_string_utf16_path_upper_and_lower(self):
        raw = b"\xfe\xff" + WIN_PATH.encode("utf-16-be")
        for upper in (True, False):
            with self.subTest(upper=upper):
                pdf = b"%PDF-1.7\n/Author " + _hex_string(raw, upper) + b"\n"
                self.assertEqual(_hits(pdf), [False, True])

    def test_03_pdf_hex_string_ignores_whitespace_and_pads_odd_digit(self):
        digits = (b"\xfe\xff" + WIN_PATH.encode("utf-16-be")).hex().upper()
        spaced = " ".join(digits[i:i + 4] for i in range(0, len(digits), 4)).encode("ascii")
        odd = digits
        self.assertEqual(len(odd) % 2, 0)
        # Drop the last nibble of the final 's' (0x0073 -> 0x0070) and append an odd nibble:
        # the trailing odd digit is padded with 0 and the path before it is still found.
        odd_payload = ("<" + digits + "F" + ">").encode("ascii")
        for payload in (b"<" + spaced + b">", odd_payload):
            with self.subTest(payload=payload[:24]):
                pdf = b"%PDF-1.7\n/Author " + payload + b"\n"
                self.assertEqual(_hits(pdf), [False, True])

    def test_04_pdf_chinese_utf16_path_is_detected(self):
        chinese = "C:" + "\\" + "Users" + "\\" + "传康" + "\\" + "模型" + "\\" + "报告.pdf"
        pdf = b"%PDF-1.4\n/Subject " + _octal_literal(b"\xfe\xff" + chinese.encode("utf-16-be")) + b"\n"
        self.assertEqual(_hits(pdf), [False, True])
        extracted = workspace_mgr._pdf_text_strings(pdf).decode("utf-8")
        self.assertIn("传康", extracted)
        hex_pdf = b"%PDF-1.4\n/Subject " + _hex_string(b"\xfe\xff" + chinese.encode("utf-16-be")) + b"\n"
        self.assertEqual(_hits(hex_pdf), [False, True])

    def test_05_pdf_literal_mixed_named_escapes_and_octal(self):
        pdf = b"%PDF-1.4\n/Title " + _mixed_literal("C:" + "\\" + "Users" + "\\" + "CK\nsecret") + b"\n"
        self.assertEqual(_hits(pdf), [False, True])
        text = workspace_mgr._pdf_text_strings(pdf)
        self.assertEqual(text, ("C:" + "\\" + "Users" + "\\" + "CK\nsecret").encode("utf-8"))

    def test_06_pdf_literal_unescape_rules(self):
        sample = b"%PDF-1.4\n/A (line1\\nline2\\t\\(x\\)\\\\tail\\\r\njoined)\n/B (nested \\(paren\\) ok)\n"
        text = workspace_mgr._pdf_text_strings(sample)
        self.assertIn(b"line1\nline2\t(x)\\tailjoined", text)
        self.assertIn(b"(paren)", text)

    def test_07_clean_pdf_with_nul_yields_single_raw_view(self):
        clean = b"%PDF-1.4\nstream\n" + b"\x00\x01\x02\x03" * 100 + b"\nendstream\n%%EOF"
        views = workspace_mgr._decode_for_privacy(clean)
        self.assertEqual(len(views), 1)
        self.assertEqual(workspace_mgr._pdf_text_strings(clean), b"")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "clean.pdf"
            target.write_bytes(clean)
            workspace_mgr._privacy_check(target)

    def test_08_overlong_literal_and_hex_truncated_but_still_detected(self):
        path_raw = b"\xfe\xff" + WIN_PATH.encode("utf-16-be")
        long_literal = b"%PDF-1.4\n/Title " + _octal_literal(path_raw + "\u0041".encode("utf-16-be") * 2500) + b"\n"
        self.assertEqual(_hits(long_literal), [False, True])
        # Single-string cap keeps output bounded while the leading path survives truncation.
        self.assertLessEqual(len(workspace_mgr._pdf_text_strings(long_literal)), workspace_mgr._PDF_STRING_MAX)

        long_hex = b"%PDF-1.4\n/Title <" + path_raw.hex().encode("ascii") + b"00" * 5000 + b">\n"
        self.assertEqual(_hits(long_hex), [False, True])
        self.assertLessEqual(len(workspace_mgr._pdf_text_strings(long_hex)), workspace_mgr._PDF_HEX_MAX // 2)

    def test_09_dictionary_markers_are_not_hex_strings_and_scan_stays_fast(self):
        # '<<' dictionary delimiters must not be consumed as a hex string start.
        sample = b"%PDF-1.4\n<< /Type /Catalog /Pages 3 0 R >>\n"
        self.assertEqual(workspace_mgr._pdf_text_strings(sample), b"")
        # Unclosed literal at EOF in binary noise must terminate without error.
        noisy = b"%PDF-1.4\n" + b"\x00(" * 20 + b"\xff" * 1024
        self.assertIsInstance(workspace_mgr._pdf_text_strings(noisy), bytes)

    def test_10_compressed_stream_limitation_is_documented(self):
        self.assertIn("FlateDecode", workspace_mgr._pdf_text_strings.__doc__ or "")
        self.assertIn("压缩流", workspace_mgr._privacy_views.__doc__ or "")

    def test_11_windows_username_at_end_or_before_quote_is_detected(self):
        for text in (WIN_PATH.split("\\secret")[0], '"' + "C:" + "\\" + "Users" + "\\" + "CK" + '"',
                     "C:" + "\\" + "Users" + "\\" + "CK" + " Smith\\proj",
                     "path=C:" + "/" + "Users" + "/" + "CK"):
            with self.subTest(text=text):
                self.assertTrue(workspace_mgr._PRIVACY_RE.search(text.encode("utf-8")), text)

    def test_12_unc_admin_share_path_is_detected(self):
        unc = "\\\\" + "server" + "\\" + "Users" + "\\" + "CK" + "\\"
        self.assertTrue(workspace_mgr._PRIVACY_RE.search(unc.encode("utf-8")))
        self.assertTrue(workspace_mgr._PRIVACY_RE.search((unc + "proj").encode("utf-8")))
        self.assertTrue(workspace_mgr._PRIVACY_RE.search(("\\\\" + "server" + "\\" + "Users" + "\\" + "CK").encode("utf-8")))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "log.txt"
            target.write_text("share=" + unc + "\n", encoding="utf-8")
            with self.assertRaisesRegex(Problem, "隐私"):
                workspace_mgr._privacy_check(target)

    def test_13_windows_users_without_username_is_not_flagged(self):
        for text in ("C:" + "\\" + "Users", "C:" + "\\" + "Users" + "\\", "C:/Users/", "目录 C:" + "\\" + "Users 说明",
                     "\\\\" + "fileserver" + "\\" + "Users" + "\\"):
            with self.subTest(text=text):
                self.assertIsNone(workspace_mgr._PRIVACY_RE.search(text.encode("utf-8")), text)

    def test_14_corrupt_state_errors_include_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_json = root / "bad.json"
            bad_json.write_text("{corrupt", encoding="utf-8")
            bad_list = root / "list.json"
            bad_list.write_text("[]", encoding="utf-8")
            bad_val = root / "val.json"
            bad_val.write_text(json.dumps({"a" * 64: "not-an-int"}), encoding="utf-8")
            huge = root / "huge.json"
            with huge.open("wb") as fp:
                fp.truncate(1_000_001)
            for path in (bad_json, bad_list, bad_val, huge):
                with self.subTest(path=path.name):
                    with self.assertRaises(Problem) as ctx:
                        desktop._load_consumed(path, 100)
                    message = str(ctx.exception)
                    self.assertIn("损坏或类型异常", message)
                    self.assertIn(str(path), message)

    def test_15_save_consumed_non_regular_error_includes_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / desktop._TOKEN_STATE_FILE
            state_dir.mkdir()
            with self.assertRaises(Problem) as ctx:
                desktop._save_consumed(state_dir, {"a" * 64: 999999})
            self.assertIn("非常规文件", str(ctx.exception))
            self.assertIn(str(state_dir), str(ctx.exception))

    def test_16_sanitize_env_strips_loader_hooks_and_keeps_runtime_keys(self):
        raw = {
            "PATH": "/usr/bin",
            "SYSTEMROOT": "C:" + "\\" + "Windows",
            "TEMP": "/tmp",
            "LD_PRELOAD": "/tmp/evil.so",
            "LD_LIBRARY_PATH": "/tmp/evil",
            "LD_AUDIT": "/tmp/audit.so",
            "DYLD_INSERT_LIBRARIES": "/tmp/evil.dylib",
            "DYLD_LIBRARY_PATH": "/tmp/evil",
            "DYLD_FRAMEWORK_PATH": "/tmp/fw",
            "ld_preload": "/tmp/lower.so",
            "PYTHONPATH": "/tmp/py",
            "OPENAI_API_KEY": "sk-secret",
            "PSASP_WORKSPACE": "/work",
        }
        clean = scratch._sanitize_env(raw)
        for key in ("LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT", "DYLD_INSERT_LIBRARIES",
                    "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH", "ld_preload",
                    "PYTHONPATH", "OPENAI_API_KEY"):
            self.assertNotIn(key, clean)
        self.assertEqual(clean["PATH"], "/usr/bin")
        self.assertEqual(clean["SYSTEMROOT"], "C:" + "\\" + "Windows")
        self.assertEqual(clean["TEMP"], "/tmp")
        self.assertEqual(clean["PSASP_WORKSPACE"], "/work")


if __name__ == "__main__":
    unittest.main()
