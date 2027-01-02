"""Regression tests for v2.8.12: malformed PDF resync, symlink state-path errors, changelog typo."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "psasp-powerflow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pfkit import desktop, workspace_mgr  # noqa: E402
from pfkit.common import Problem  # noqa: E402

WIN_PATH = "C:" + "\\" + "Users" + "\\" + "CK" + "\\" + "secret" + "\\" + "model.psasp"
UTF16_PATH = b"\xfe\xff" + WIN_PATH.encode("utf-16-be")


def _octal_literal(raw: bytes) -> bytes:
    return b"(" + b"".join(b"\\%03o" % b for b in raw) + b")"


def _hex_string(raw: bytes) -> bytes:
    return ("<" + raw.hex().upper() + ">").encode("ascii")


def _hits(data: bytes) -> list[bool]:
    return [bool(workspace_mgr._PRIVACY_RE.search(view)) for view in workspace_mgr._decode_for_privacy(data)]


class TestV2812P3Fixes(unittest.TestCase):
    def test_01_stray_hex_does_not_swallow_following_literal_or_hex(self):
        literal_pdf = b"%PDF-1.4\n/x < stray char\n/Title " + _octal_literal(UTF16_PATH) + b"\n"
        hex_pdf = b"%PDF-1.4\n/x < stray char\n/Title " + _hex_string(UTF16_PATH) + b"\n"
        for pdf in (literal_pdf, hex_pdf):
            with self.subTest(pdf=pdf[:32]):
                self.assertEqual(_hits(pdf), [False, True])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "stray-hex.pdf"
            target.write_bytes(literal_pdf)
            with self.assertRaisesRegex(Problem, "隐私"):
                workspace_mgr._privacy_check(target)

    def test_02_unclosed_literal_does_not_swallow_following_hex_or_literal(self):
        cases = (
            b"%PDF-1.4\n/Note (unclosed before\n/Title " + _hex_string(UTF16_PATH) + b"\n",
            b"%PDF-1.4\n/Note (unclosed before\n/Title " + _octal_literal(UTF16_PATH) + b"\n",
            b"%PDF-1.4\n/Note (" + b"P" * 3000 + b" /Title " + _octal_literal(UTF16_PATH) + b"\n",
            b"%PDF-1.4\n/a (x (y " + _hex_string(UTF16_PATH) + b"\n",
        )
        for pdf in cases:
            with self.subTest(pdf=pdf[:24]):
                self.assertEqual(_hits(pdf), [False, True])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "unclosed.pdf"
            target.write_bytes(cases[0])
            with self.assertRaisesRegex(Problem, "隐私"):
                workspace_mgr._privacy_check(target)

    def test_03_hex_digits_junk_and_malformed_edges_resync(self):
        # Stray '<' followed only by hex digits and whitespace before a valid literal.
        pdf = b"%PDF-1.4\n/x < 00aa bb \n/Title " + _octal_literal(UTF16_PATH) + b"\n"
        self.assertEqual(_hits(pdf), [False, True])
        # A non-hex byte inside a candidate hex string falls back to the following literal.
        self.assertEqual(_hits(b"%PDF-1.4\n/x <0041zz>\n/Title " + _octal_literal(UTF16_PATH)), [False, True])
        # Degenerate inputs terminate and empty dictionaries/hex strings stay silent.
        for edge in (b"%PDF-1.4\n/x <", b"%PDF-1.4\n/x (", b"%PDF-1.4\n/x <>\n",
                     b"%PDF-1.4\n<< /Type /Catalog >>\n%%EOF"):
            self.assertIsInstance(workspace_mgr._pdf_text_strings(edge), bytes)
        self.assertEqual(workspace_mgr._pdf_text_strings(b"%PDF-1.4\n/x <>\n"), b"")
        self.assertEqual(workspace_mgr._pdf_text_strings(b"%PDF-1.4\n<< /Type /Catalog >>\n"), b"")

    def test_04_malformed_scan_stays_linear(self):
        noise = b"%PDF-1.4\n" + b"(x <y " * 20_000 + b"<" + b"a" * 200_000
        started = time.monotonic()
        self.assertIsInstance(workspace_mgr._pdf_text_strings(noise), bytes)
        self.assertLess(time.monotonic() - started, 10.0)

    def test_05_symlink_state_errors_include_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.json"
            real.write_text("{}", encoding="utf-8")
            link = root / "link.json"
            try:
                link.symlink_to(real)
            except (OSError, NotImplementedError):
                self.skipTest("symlink not permitted on this host")
            for call in (lambda: desktop._load_consumed(link, 100),
                         lambda: desktop._save_consumed(link, {"a" * 64: 999})):
                with self.subTest(call=call):
                    with self.assertRaises(Problem) as ctx:
                        call()
                    message = str(ctx.exception)
                    self.assertIn(str(link), message)
                    self.assertIn("拒绝链接路径", message)
                    self.assertIn("已拒绝写动作", message)
            lock_real = root / "lock-real"
            lock_real.write_text("", encoding="utf-8")
            lock_link = root / desktop._TOKEN_STATE_LOCK
            lock_link.symlink_to(lock_real)
            with self.assertRaises(Problem) as ctx:
                with desktop._token_state_lock(root):
                    pass
            self.assertIn(str(lock_link), str(ctx.exception))
            self.assertIn("拒绝链接路径", str(ctx.exception))

    def test_06_hardlink_state_error_includes_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.json"
            real.write_text("{}", encoding="utf-8")
            hard = root / "hard.json"
            try:
                os.link(real, hard)
            except (OSError, NotImplementedError):
                self.skipTest("hard link not permitted on this host")
            with self.assertRaises(Problem) as ctx:
                desktop._load_consumed(hard, 100)
            message = str(ctx.exception)
            self.assertIn(str(hard), message)
            self.assertIn("拒绝硬链接", message)

    def test_07_changelog_2811_typo_is_fixed(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertNotIn("Windows 片用户名后", changelog)
        self.assertIn("Windows 用户名后", changelog)


if __name__ == "__main__":
    unittest.main()
