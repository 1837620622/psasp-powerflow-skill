"""Regression tests for the v2.8.8 fixes: report wording, table column widths, PNG pixel cap docs and install.md BOM."""
from __future__ import annotations

import math
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "psasp-powerflow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pfkit.reporting import powerflow_report, word  # noqa: E402

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _result(source="psasp-import", base_mva=None, digest="48aab081dca3"):
    res = dict(
        source=source,
        input_hash=digest + "0" * 52,
        converged=True,
        buses=[
            dict(id=1, name="A-110", base_kv=110.0, kv=112.2, vm=1.02, deg=0.0, pg=102.0, qg=31.0, pd=0.0, qd=0.0),
            dict(id=2, name="B-110", base_kv=110.0, kv=108.9, vm=0.99, deg=-2.5, pg=0.0, qg=0.0, pd=100.0, qd=30.0),
        ],
        branches=[
            dict(id="L1", kind="line", i=1, j=2, circuit=1, pi=102.0, qi=31.0, pj=-100.0, qj=-30.0, loss=2.0,
                 load_pct=65.0),
        ],
    )
    if base_mva is not None:
        res["base_mva"] = base_mva
    return res


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    return "".join(t.text or "" for t in root.iter(f"{W}t"))


def _first_table(path: Path):
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    table = root.find(f".//{W}tbl")
    grid = [int(col.attrib[f"{W}w"]) for col in table.findall(f"{W}tblGrid/{W}gridCol")]
    rows = []
    for tr in table.findall(f"{W}tr"):
        cells = []
        for tc in tr.findall(f"{W}tc"):
            text = "".join(t.text or "" for t in tc.iter(f"{W}t"))
            sizes = [el.attrib[f"{W}val"] for el in tc.iter(f"{W}sz")]
            pct = tc.find(f"{W}tcPr/{W}tcW")
            cells.append((text, sizes, pct.attrib.get(f"{W}w"), pct.attrib.get(f"{W}type")))
        rows.append(cells)
    return grid, rows


def _single_line_dxa(text: str, font_pt: float = 10.5) -> float:
    """CJK glyphs are one em wide; Latin glyphs taken as 0.55 em (conservative for Times New Roman digits and
    capitals); plus 80 + 80 twips cell margins of the ThreeLine style."""
    cjk = sum(1 for ch in text if ord(ch) > 127)
    latin = len(text) - cjk
    return cjk * font_pt * 20 + latin * font_pt * 20 * 0.55 + 160


class TestV288Fixes(unittest.TestCase):
    def test_01_base_mva_fallback_has_no_extra_space(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "missing"
            powerflow_report.build_powerflow_report([dict(label="最大负荷", result=_result())], dest)
            text = _docx_text(dest / "潮流计算分析报告.docx")
            self.assertIn("基准容量为按原工程设定。", text)
            self.assertNotIn("基准容量为 按原工程设定", text)
            dest2 = Path(tmp) / "present"
            powerflow_report.build_powerflow_report([dict(label="最大负荷", result=_result(base_mva=100.0))], dest2)
            text2 = _docx_text(dest2 / "潮流计算分析报告.docx")
            self.assertIn("基准容量为 100 MVA。", text2)

    def test_02_table_1_header_and_case_name_fit_on_one_line(self):
        label = "TESTPRO 交直流基准工况"
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"
            powerflow_report.build_powerflow_report([dict(label=label, result=_result())], dest)
            path = dest / "潮流计算分析报告.docx"
            grid, rows = _first_table(path)
            header = [cell[0] for cell in rows[0]]
            self.assertEqual(header, ["工况名称", "结果来源", "母线数", "支路数", "收敛状态", "输入指纹（前12位）"])
            self.assertEqual(len(grid), 6)
            self.assertLessEqual(sum(grid), 8730)
            self.assertGreaterEqual(sum(grid), 8720)
            for idx, cell in enumerate(rows[0]):
                self.assertEqual(cell[1], ["21"], cell[0])  # five-point (10.5 pt) header keeps its font size
                self.assertEqual(cell[3], "pct")
                self.assertGreaterEqual(grid[idx], _single_line_dxa(cell[0]), f"{cell[0]} 会折行: {grid[idx]} dxa")
                self.assertAlmostEqual(int(cell[2]) / 5000 * 8730, grid[idx], delta=2)
            # the cells observed wrapped in the README showcase page: 母线数 / 支路数 and the case name in column 1
            self.assertGreaterEqual(grid[2], 3 * 210 + 160)
            self.assertGreaterEqual(grid[3], 3 * 210 + 160)
            self.assertEqual(rows[1][0][0], label)
            self.assertGreaterEqual(grid[0], _single_line_dxa(label))
            self.assertEqual(sum(int(cell[2]) for cell in rows[0]), 5000)
            try:
                import docx  # optional independent read-back of the written docx
            except ImportError:
                docx = None
            if docx is not None:
                table = docx.Document(str(path)).tables[0]
                self.assertEqual([int(col.width) for col in table.columns], [w * 635 for w in grid])
                self.assertEqual([cell.text for cell in table.rows[0].cells], header)

    def test_03_headered_columns_get_minimum_width_and_rows_sum_to_full_width(self):
        header = ["保护", "段别", "校验项", "计算值", "要求", "原记录", "备注", "依据"]
        rows = [["1QF", "Ⅰ段", "灵敏度", "1.25", "≥1.2", "1.20", "补算", "整定书"]]
        pcts = word._column_pcts(header, rows)
        self.assertEqual(sum(pcts), 5000)
        for name, pct in zip(header, pcts, strict=True):
            self.assertGreaterEqual(pct, word._single_line_pct(name, len(header)), name)
        # headers that need more than a 2-CJK floor (9 pt small-five, 110 twips margins from 7 columns)
        need_three = math.ceil(((3 * 9 * 20) * 1.04 + 110) / word._BODY_WIDTH_DXA * 5000)
        mixed = ["保护", "段别", "校验项", "计算值", "要求", "原记录", "备注", "说明项"]
        pcts = word._column_pcts(mixed, rows)
        self.assertEqual(sum(pcts), 5000)
        self.assertGreaterEqual(pcts[-1], need_three)
        # many wide headers cannot exceed the 15.4 cm body width: floors are scaled to fit
        crowded = ["保护名称", "段别说明", "校验项目", "计算数值", "规范要求", "原始记录", "备注说明", "依据来源", "附加项"]
        pcts = word._column_pcts(crowded, [["值"] * len(crowded)])
        self.assertEqual(sum(pcts), 5000)
        self.assertTrue(all(p > 0 for p in pcts))

    def test_04_png_pixel_cap_is_documented_and_unchanged(self):
        source = (ROOT / "skills/psasp-powerflow/scripts/pfkit/deliver.py").read_text("utf-8")
        self.assertEqual(source.count("max_pixels = 32_000_000"), 2)
        for rel in ("README.md", "skills/psasp-powerflow/SKILL.md", "skills/psasp-powerflow/references/api.md"):
            text = (ROOT / rel).read_text("utf-8")
            self.assertIn("3200 万像素", text, rel)

    def test_05_install_doc_has_no_bom_and_bootstrap_keeps_its_bom(self):
        self.assertFalse((ROOT / "docs/install.md").read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertTrue((ROOT / "tools/bootstrap.ps1").read_bytes().startswith(b"\xef\xbb\xbf"))


if __name__ == "__main__":
    unittest.main()
