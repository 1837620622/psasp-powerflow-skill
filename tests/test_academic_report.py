"""Tests for academic three-line-table Word reports, real PNG embedding and power balance audit."""
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit.reporting import powerflow_report
from pfkit.reporting.word import Document


def _tiny_png(w=40, h=20) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x1b\x36\x5d" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


def _sample_result():
    return dict(
        source="psasp-native",
        input_hash="abc123def4567890",
        converged=True,
        buses=[
            dict(id=1, name="A-110", base_kv=110.0, kv=112.2, vm=1.02, deg=0.0, pg=102.0, qg=31.0, pd=0.0, qd=0.0),
            dict(id=2, name="B-110", base_kv=110.0, kv=108.9, vm=0.99, deg=-2.5, pg=0.0, qg=0.0, pd=100.0, qd=30.0),
        ],
        branches=[
            dict(id="L1", kind="line", i=1, j=2, circuit=1, pi=102.0, qi=31.0, pj=-100.0, qj=-30.0, loss=2.0, load_pct=65.0),
        ],
    )


class AcademicReportTests(unittest.TestCase):
    def test_word_three_line_table_and_real_png_embed(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "native.png"
            png.write_bytes(_tiny_png())
            docx = Path(tmp) / "paper.docx"
            doc = Document("测试学术报告")
            doc.table(["母线", "U/p.u."], [["A-110", "1.020"], ["B-110", "0.990"]], caption="节点电压结果")
            doc.image(png, caption="原生导图", width_cm=12.0)
            doc.save(docx)
            with zipfile.ZipFile(docx) as z:
                styles = z.read("word/styles.xml").decode("utf-8")
                body = z.read("word/document.xml").decode("utf-8")
                self.assertIn('styleId="ThreeLine"', styles)
                self.assertIn('w:val="single" w:sz="12"', styles)
                self.assertIn('<w:insideV w:val="none"', styles)
                self.assertIn('<w:tblHeader/>', body)
                self.assertIn('<w:cantSplit/>', body)
                self.assertIn("表 1  节点电压结果", body)
                self.assertIn("图 1  原生导图", body)
                self.assertIn("word/media/image1.png", z.namelist())
                self.assertIn("word/footer1.xml", z.namelist())

    def test_powerflow_balance_and_dual_case_report(self):
        res = _sample_result()
        bal = powerflow_report.audit_balance(res)
        self.assertTrue(bal["ok"])
        self.assertAlmostEqual(bal["balance_error_mw"], 0.0, places=4)
        self.assertAlmostEqual(bal["voltage_pass_rate_pct"], 100.0)
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "flow.png"
            png.write_bytes(_tiny_png())
            out = powerflow_report.build_powerflow_report(
                [dict(label="最大负荷", result=res), dict(label="最小负荷", result=res)],
                Path(tmp) / "out",
                drawings=[dict(path=png, caption="PSASP 导出潮流图")],
            )
            self.assertTrue(out["ok"])
            self.assertTrue(out["synthetic_diagrams_disabled"])
            self.assertEqual(out["embedded_native_drawings"], 1)
            for name in out["files"]:
                self.assertTrue((Path(tmp) / "out" / name).is_file())
            # Dual-case Word doc uses a single section-4 heading plus 4.1 / 4.2 subheadings
            with zipfile.ZipFile(Path(tmp) / "out" / "潮流计算分析报告.docx") as z:
                body = z.read("word/document.xml").decode("utf-8")
                self.assertIn("四、各工况详细潮流结果", body)
                self.assertIn("4.1 最大负荷", body)
                self.assertIn("4.2 最小负荷", body)

    def test_native_result_kv_fallback_virtual_star_shunts_and_gbt12325_bands(self):
        # Simulate native.read_result() payload: kv omitted on bus 1, virtual 3W star node, shunt loss
        res = dict(
            source="psasp-import",
            input_hash="deadbeef12345678",
            converged=True,
            buses=[
                dict(id="1", name="H-110", base_kv=110.0, vm=1.06, deg=0.0, virtual=False, pg=103.0, qg=20.0, pd=0.0, qd=0.0),
                dict(id="2", name="M-10", base_kv=10.0, kv=None, vm=1.06, deg=-1.0, virtual=False, pg=0.0, qg=0.0, pd=100.0, qd=20.0),
                dict(id="-1", name="STAR", base_kv=None, kv=None, vm=1.20, deg=-0.5, virtual=True, pg=None, qg=None, pd=None, qd=None),
            ],
            branches=[
                dict(id="L1_2_1", kind="line", i="1", j="2", circuit=1, pi=103.0, qi=20.0, pj=-101.0, qj=-19.0, loss=2.0, load_pct=50.0),
            ],
            shunts=[
                dict(id="L2_2_1", kind="line", i="2", j="2", circuit=1, pi=1.0, qi=0.0, pj=0.0, qj=0.0, loss=1.0),
            ],
        )
        bal = powerflow_report.audit_balance(res)
        # 110kV uses ±5% (0.95..1.05) -> 1.06 violates; 10kV uses ±7% (0.93..1.07) -> 1.06 passes; virtual excluded
        self.assertEqual(bal["bus_count"], 2)
        self.assertEqual(bal["virtual_bus_count"], 1)
        self.assertEqual(bal["shunt_count"], 1)
        self.assertAlmostEqual(bal["shunt_loss_mw"], 1.0, places=4)
        self.assertAlmostEqual(bal["balance_error_mw"], 0.0, places=4)
        self.assertAlmostEqual(bal["voltage_pass_rate_pct"], 50.0, places=2)
        self.assertEqual(len(bal["voltage_violations"]), 1)
        self.assertEqual(bal["voltage_violations"][0]["name"], "H-110")
        self.assertEqual(bal["voltage_violations"][0]["band"], [0.95, 1.05])
        # Override 110kV band to ±7% -> both real buses pass
        bal_ov = powerflow_report.audit_balance(res, v_limits={"110": [0.93, 1.07]})
        self.assertTrue(bal_ov["ok"])
        self.assertAlmostEqual(bal_ov["voltage_pass_rate_pct"], 100.0, places=2)
        # Word report computes U/kV from base_kv * vm when kv is None
        with tempfile.TemporaryDirectory() as tmp:
            powerflow_report.build_powerflow_report([dict(label="单工况", result=res)], Path(tmp))
            with zipfile.ZipFile(Path(tmp) / "潮流计算分析报告.docx") as z:
                body = z.read("word/document.xml").decode("utf-8")
                self.assertIn("116.600", body)  # 110.0 * 1.06
                self.assertIn("10.600", body)   # 10.0 * 1.06
                self.assertIn("（虚拟星点）", body)
