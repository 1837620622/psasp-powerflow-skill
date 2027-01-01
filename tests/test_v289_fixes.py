"""Regression tests for the v2.8.9 fix: Linux CJK fallbacks in the HTML render-shell font stack."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "psasp-powerflow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pfkit import deliver  # noqa: E402


class TestV289Fixes(unittest.TestCase):
    def test_01_font_stack_keeps_serif_style_first_and_adds_linux_cjk_fallbacks(self):
        tokens = [t.strip().strip("'\"") for t in deliver._FONT_STACK.split(",")]
        self.assertEqual(tokens[-1], "serif")
        fonts = tokens[:-1]
        # Song-style serif first, unchanged from v2.8.8
        self.assertEqual(fonts[:5], ["Times New Roman", "SimSun", "宋体", "Songti SC", "Noto Serif CJK SC"])
        # serif fallback, then sans fallbacks for Linux CJK fonts, at the end of the stack
        expected_tail = ["Noto Serif CJK TC", "Noto Sans CJK SC", "Noto Sans CJK KR", "WenQuanYi Zen Hei"]
        self.assertEqual(fonts[5:], expected_tail)

    def test_02_academic_css_embeds_the_whole_stack(self):
        self.assertEqual(deliver._ACADEMIC_CSS.count(f"font-family:{deliver._FONT_STACK} !important;"), 2)
        for name in ("Noto Serif CJK TC", "Noto Sans CJK SC", "Noto Sans CJK KR", "WenQuanYi Zen Hei"):
            self.assertIn(name, deliver._ACADEMIC_CSS)


if __name__ == "__main__":
    unittest.main()
