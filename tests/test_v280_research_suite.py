"""Comprehensive verification suite for v2.8.0 research features & PSASP 7.4.1 real-machine adaptations."""
from __future__ import annotations

import contextlib
from datetime import datetime
import importlib.util
import io
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))

from pfkit import consent, deliver, discovery, dynamics, native, powsybl, slg, xiidm
from pfkit.common import Problem
from pfkit.reporting import latex, powerflow_report
from pfkit.service import Service
from pfkit.short_circuit import native_sc

from test_slg import _synthetic_slg
from test_xiidm import _write_ac_lf_with_3w_and_shunt

AI_CLICHES = (
    "值得注意的是",
    "综上所述",
    "总体而言",
    "显著提升",
    "表现良好",
    "表现优异",
    "赋能",
    "助力",
    "提供重要参考",
)


def _tiny_png(w=48, h=24) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x1b\x36\x5d" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


def _sample_ac_case(*, vm_b2: float = 0.94, loss_mw: float = 4.0, qg: float = 35.0, converged: bool = True):
    pg = 100.0 + loss_mw
    return dict(
        source="psasp-native",
        input_hash="0123456789abcdef",
        converged=converged,
        base_mva=100.0,
        buses=[
            dict(id="1", name="甲站_220", base_kv=220.0, vm=1.02, deg=0.0, virtual=False, pg=pg, qg=qg, pd=0.0, qd=0.0),
            dict(id="2", name="乙站_110", base_kv=110.0, vm=vm_b2, deg=-4.2, virtual=False, pg=0.0, qg=0.0, pd=100.0, qd=30.0),
        ],
        branches=[
            dict(id="L1_2_1", kind="line", i="1", j="2", circuit=1,
                 pi=pg, qi=qg, pj=-100.0, qj=-30.0, loss=loss_mw, load_pct=78.5 if vm_b2 >= 0.95 else 92.4),
        ],
    )


def _write_acdc_case(folder: Path):
    """Create a minimal PSASP 7.x AC/DC case modeled after official TESTPRO (NULL1 + LF.L4 + LF.NL4 + LF.NP4)."""
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    (folder / "LF.L0").write_text(
        "2,1,0,1,2,1,0,0,0,0,0,\r\n"
        "100.0,1.15,0.95,0.0001,1,50,\r\n"
        "1,'ACDC_CASE',\r\n",
        encoding="gb18030",
    )
    # Row 1 is a deleted NULL1 slot; rows 2 and 3 are real buses 2 and 3.
    (folder / "LF.L1").write_text(
        "'NULL1',0.0,0,0,0,0,0,\r\n"
        "'B2-500',525.0,1,550.0,490.0,0,0,\r\n"
        "'B3-500',525.0,2,550.0,490.0,0,0,\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L2").write_text(
        "1,2,3,1,0.004,0.04,0.5,1,0,0,0,0,0,0,0,'AC1',16,'AC1',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L4").write_text("1,2,3,222,0,0,0,0,19.88,700,'DC222',\r\n", encoding="gb18030")
    (folder / "LF.NL4").write_text("1,2,3,222,1,'DC222',\r\n", encoding="gb18030")
    (folder / "LF.L5").write_text(
        "1,2,-1,10.0,0.0,1.02,0,\r\n"
        "1,3,0,0.0,0.0,1.00,0,\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L6").write_text("1,3,0,1,6.0,1.0,1.0,0,\r\n", encoding="gb18030")
    (folder / "LF.CAL").write_text(
        f"1,0,\r\n{now.strftime('%Y%m%d,%H%M%S,')}\r\n0,0,\r\n3,2,1,1,1,0,\r\n",
        encoding="gb18030",
    )
    (folder / "LFREPORT.LIS").write_text(
        "  T   BUS.   MAX(DVR,DVI)\r\n"
        " --- ------ ------------\r\n"
        "  0  B2-500  0.120000\r\n"
        "  1  B2-500  0.000005\r\n"
        " ------------------------\r\n",
        encoding="gb18030",
    )
    (folder / "LF.LP1").write_text(
        "0,'  '\r\n"
        "2,1.0200,12.5000,\r\n"
        "3,1.0000,0.0000,\r\n",
        encoding="gb18030",
    )
    # AC line: Pi=4.0, Pj=3.8 (through -> loss = 0.2 pu = 20 MW)
    (folder / "LF.LP2").write_text("2,3,1,4.0,0.5,3.8,0.4,0.0,0.0,'AC1',\r\n", encoding="gb18030")
    # Gen: bus 2 = +10.0 pu (1000 MW), bus 3 = -3.427456 pu (-342.7456 MW) -> total Pg = 657.2544 MW
    # Load: bus 3 = 6.0 pu (600 MW); AC loss = 20 MW; DC loss = 37.2544 MW -> closure = 0.0 MW
    (folder / "LF.LP5").write_text(
        "2,10.0,1.2,'G2',\r\n"
        "3,-3.427456,0.8,'S3',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.LP6").write_text("3,0,6.0,1.0,'LD3',\r\n", encoding="gb18030")
    # 58-field LF.NP4: each pole absorbs 3.0 pu (300 MW) at I and injects 2.813728 pu (281.3728 MW) at J -> loss = 18.6272 MW/pole = 37.2544 MW
    (folder / "LF.NP4").write_text(
        "2,3,222,1,'DC222',\r\n"
        "20,\r\n"
        "6.0,6.0,1.02,1.00,\r\n"
        "-3.0,-1.5,0.97,0.93,15.0,7.0,\r\n"
        "2.813728,-1.4,0.92,0.89,-5.7,\r\n"
        "-3.0,-1.5,0.97,0.93,15.0,7.0,\r\n"
        "2.813728,-1.4,0.92,0.89,-5.7,\r\n"
        "525.0,525.0,500.0,0.2,2500.0,7957.7,0.62,1.42,\r\n"
        "0,0,0,0,0.008,0.088,0,0,0.04,0.04,\r\n"
        "0.018,0.014,1.06,0.82,0.98,0.89,6.0,6.0,\r\n",
        encoding="gb18030",
    )


class V280ResearchSuiteTests(unittest.TestCase):
    def test_discovery_exe_correction_and_sc_motor_guard(self):
        self.assertEqual(discovery._MODULES["mscnew.exe"], "short_circuit")
        self.assertEqual(discovery._MODULES["wmms.exe"], "motor_starting")
        self.assertEqual(discovery._MODULES["Wsstlin.exe"], "small_signal_linear")

        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            job = tp / "Job"
            job.mkdir()
            (job / "LF.L1").write_text("'A',110,\n", encoding="gb18030")
            fake_wmms = tp / "wmms.exe"
            fake_wmms.write_bytes(b"MZ")
            with patch.dict(os.environ, PSASP_SC_EXE=str(fake_wmms)):
                info = native_sc.plan(job, {})
                self.assertTrue(info["misconfigured_motor_exe"])
                self.assertFalse(info["configured"])
                self.assertEqual(info["recommended_exe"], "mscnew.exe")
                if os.name == "nt":
                    with self.assertRaisesRegex(Problem, "马达启动"):
                        native_sc._executable()

    def test_psasp_voltage_palette_and_powsybl_option_validation(self):
        self.assertEqual(powsybl._psasp_voltage_style(500.0)[0], "#AA0000")
        self.assertEqual(powsybl._psasp_voltage_style(220.0)[0], "#AA007F")
        self.assertEqual(powsybl._psasp_voltage_style(110.0)[0], "#0000FF")
        self.assertEqual(powsybl._psasp_voltage_style(35.0)[0], "#00557F")
        self.assertEqual(powsybl._psasp_voltage_style(10.5)[0], "#005500")

        powsybl._options({"style": "psasp", "nad": True, "slg_positions": "pos.json",
                          "export_png": True, "png_dpi": 600}, example=True)
        with self.assertRaises(Problem):
            powsybl._options({"style": "neon"}, example=True)
        with self.assertRaises(Problem):
            powsybl._options({"png_dpi": 300}, example=True)
        with self.assertRaises(Problem):
            powsybl._options({"slg_positions": "pos.json"}, example=True)

    def test_slg_positions_extraction_and_xiidm_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            lf = tp / "Temp"
            _write_ac_lf_with_3w_and_shunt(lf)
            slg_path = tp / "net.slg"
            slg_path.write_bytes(_synthetic_slg())
            pos = slg.extract_bus_positions(slg_path)
            self.assertTrue(pos["ok"])
            self.assertEqual(pos["bus_count"], 2)
            conv = xiidm.from_lf_folder(lf, tp / "out", options={"validate_load": False}, slg_path=slg_path)
            self.assertEqual(conv["positions_file"], "nad_positions.json")
            self.assertEqual(conv["slg_matched_buses"], 2)
            xml_txt = (tp / "out" / "network.xiidm").read_text("utf-8")
            self.assertIn('name="HV220"', xml_txt)
            self.assertIn('name="MV110"', xml_txt)

    def test_svg_raster_security_filter(self):
        safe_svg = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="80">'
            b'<g><foreignObject x="0" y="0" width="50" height="20">'
            b'<div xmlns="http://www.w3.org/1999/xhtml"><span>220 kV</span></div>'
            b'</foreignObject></g></svg>'
        )
        deliver._check_svg_for_raster(safe_svg)
        for bad in (
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><iframe src="http://x"/></foreignObject></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="evil()"><g/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><a href="javascript:alert(1)">x</a></svg>',
        ):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                deliver._check_svg_for_raster(bad)

    def test_research_report_no_ai_tone_latex_compensation_and_n1_matrix(self):
        before = _sample_ac_case(vm_b2=0.935, loss_mw=4.8, qg=42.0)
        after = _sample_ac_case(vm_b2=0.992, loss_mw=3.6, qg=24.0)
        n1_pass = _sample_ac_case(vm_b2=0.965, loss_mw=4.1, qg=30.0)
        n1_viol = _sample_ac_case(vm_b2=0.915, loss_mw=5.5, qg=48.0)

        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            png = tp / "native.png"
            png.write_bytes(_tiny_png())
            out_dir = tp / "report_out"
            rep = powerflow_report.build_powerflow_report(
                [dict(label="补偿前", result=before), dict(label="补偿后", result=after)],
                out_dir,
                title="某 220 kV 电网无功调压与 N-1 静态安全分析报告",
                drawings=[dict(path=png, caption="补偿后 220 kV 电网潮流分布图")],
                comparison_mode="compensation",
                n1_results=[
                    dict(outage="L1_2_1", converged=True, result=n1_pass),
                    dict(outage="L2_3_1", converged=True, result=n1_viol),
                    dict(outage="T1_2_1", converged=False),
                ],
            )
            self.assertEqual(set(rep["files"]),
                             {"潮流计算分析报告.docx", "潮流计算汇总表.xlsx", "潮流计算三线表.tex"})
            self.assertEqual(rep["n1_summary"], dict(total=3, passed=1, violated=1, diverged=1))
            self.assertAlmostEqual(rep["comparison"]["loss_reduction_mw"], 1.2, places=3)
            self.assertAlmostEqual(rep["comparison"]["loss_reduction_pct"], 25.0, places=2)
            self.assertAlmostEqual(rep["comparison"]["vmin_delta"], 0.057, places=4)

            # Verify Word academic GB/T 7713 typography and strict absence of AI cliches
            with zipfile.ZipFile(out_dir / "潮流计算分析报告.docx") as z:
                body = z.read("word/document.xml").decode("utf-8")
                styles = z.read("word/styles.xml").decode("utf-8")
                self.assertIn("word/header1.xml", z.namelist())
                self.assertIn("word/footer1.xml", z.namelist())
                self.assertIn('w:firstLineChars="200"', body)
                self.assertIn("w:tblGrid", body)
                self.assertIn('styleId="TableNote"', styles)
                self.assertIn("调压与无功补偿前后对比分析", body)
                self.assertIn("N-1 开断静态安全校核", body)
                for cliche in AI_CLICHES:
                    self.assertNotIn(cliche, body, f"AI cliche leaked into Word report: {cliche}")

            # Verify Excel live formulas and comparison / N-1 sheets
            wb = load_workbook(out_dir / "潮流计算汇总表.xlsx", data_only=False)
            self.assertIn("调压补偿前后对比", wb.sheetnames)
            self.assertIn("N-1越限矩阵", wb.sheetnames)
            self.assertTrue(str(wb["调压补偿前后对比"]["D2"].value).startswith("="))
            self.assertEqual(wb["N-1越限矩阵"]["B4"].value, "否")

            # Verify LaTeX booktabs snippets and special-char escaping
            tex_text = (out_dir / "潮流计算三线表.tex").read_text("utf-8")
            self.assertIn(r"\toprule", tex_text)
            self.assertIn(r"\midrule", tex_text)
            self.assertIn(r"\bottomrule", tex_text)
            self.assertIn(r"甲站\_220", tex_text)
            self.assertIn(r"\label{tab:compensation_summary}", tex_text)
            self.assertIn(r"\label{tab:n1_matrix}", tex_text)
            self.assertEqual(latex.escape_tex("10% & A_1 #2 $x"), r"10\% \& A\_1 \#2 \$x")

    def test_acdc_native_parsing_and_default_ac_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "Temp"
            _write_acdc_case(job)
            # Default pure-AC mode must keep rejecting DC cards
            ac_state = native.inspect_temp(job)
            self.assertFalse(ac_state["ok"])
            self.assertTrue(any("直流" in msg for msg in ac_state["issues"]))

            # AC/DC mode parses NULL1 slot, LF.NP4 58 fields and closes active power balance
            acdc_state = native.inspect_temp(job, allow_dc=True)
            self.assertTrue(acdc_state["ok"], acdc_state)
            res = native.read_result(job, dict(
                voltage="pu", angle="deg", power="pu", j_end="through",
                base_mva=100.0, require_trace=True, allow_dc=True,
            ))
            self.assertEqual(len(res["buses"]), 2)
            self.assertEqual(len(res["dc_lines"]), 1)
            dc = res["dc_lines"][0]
            self.assertEqual(dc["id"], "DC222")
            self.assertAlmostEqual(dc["id1_ka"], 1.2, places=5)
            self.assertAlmostEqual(dc["loss_mw"], 37.2544, places=3)
            bal = powerflow_report.audit_balance(res)
            self.assertTrue(bal["balance_ok"])
            self.assertAlmostEqual(bal["balance_error_mw"], 0.0, places=3)
            self.assertAlmostEqual(bal["dc_loss_mw"], 37.2544, places=3)

    def test_dynamics_13col_transient_metrics_and_small_signal_bands(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            clock = datetime.now().strftime("%Y%m%d,%H%M%S")
            # 1) 13-column PSASP 7.x STANA.DAT + STCRIT.RES with low-voltage dip & >180 deg swing
            st_job = tp / "st_job"
            st_job.mkdir()
            (st_job / "ST.CAL").write_text(
                f"201,\n{clock},\n1,0,\n8,3,1,1,0,0,0,\n1,0.50,0,\n", encoding="gb18030",
            )
            (st_job / "STANA.DAT").write_text(
                "0.00,0,3,7,45.0,6,0.98,3,1.000,5,1.03,3,1.000,\n"
                "0.10,0,3,7,110.0,6,0.72,3,0.992,5,1.01,3,1.002,\n"
                "0.20,0,3,7,188.5,6,0.76,3,0.988,5,1.04,3,1.005,\n"
                "0.30,0,3,7,140.0,6,0.91,3,0.996,5,1.02,3,1.001,\n",
                encoding="gb18030",
            )
            (st_job / "STCRIT.RES").write_text(
                "1,0.50,0,\n3,7,188.5,\n6,0.72,\n3,0.988,\n", encoding="gb18030",
            )
            st_out = tp / "st_out"
            st_out.mkdir()
            st_res = dynamics.inspect(st_job, st_out, {"kind": "st", "confirmed": True, "success_code": 201})
            self.assertEqual(st_res["columns"], 13)
            m = st_res["transient_metrics"]
            self.assertTrue(m["angle_exceeded_180"])
            self.assertAlmostEqual(m["t_first_exceed_180_s"], 0.2, places=4)
            self.assertAlmostEqual(m["min_voltage_pu"], 0.72, places=4)
            self.assertAlmostEqual(m["max_voltage_pu"], 1.04, places=4)
            self.assertGreater(m["low_voltage_duration_s"], 0.15)
            self.assertAlmostEqual(m["max_freq_dev_hz"], 0.6, places=3)
            self.assertEqual(st_res["stcrit_summary"]["criterion_flag"], 1)
            self.assertTrue((st_out / st_res["latex_file"]).is_file())

            # 2) SST.EG1 eigenvalue band classification & critical mode ranking
            sst_job = tp / "sst_job"
            sst_job.mkdir()
            (sst_job / "SST.CAL").write_text(
                f"1,\n{clock},\n2,1,0,0,0,0,0,0,0,\n5,0,\n", encoding="gb18030",
            )
            # Mode 1: negative damping inter-area (0.4 Hz); Mode 2: weak damping local (1.2 Hz);
            # Mode 3: healthy ultra-low (0.05 Hz); Mode 4: monotonic unstable (0 Hz); Mode 5: subsynchronous (8 Hz)
            (sst_job / "SST.EG1").write_text(
                "1, 0.05, 2.51327, 0.90,\n"
                "2, -0.15, 7.53982, 0.70,\n"
                "3, -0.05, 0.31416, 0.40,\n"
                "4, 0.12, 0.0, 0.30,\n"
                "5, -5.0, 50.26548, 0.20,\n",
                encoding="gb18030",
            )
            sst_out = tp / "sst_out"
            sst_out.mkdir()
            sst_res = dynamics.inspect(sst_job, sst_out, {
                "kind": "sst", "confirmed": True, "success_code": 1, "eigenvalue_unit": "1/s",
            })
            ssm = sst_res["small_signal_metrics"]
            self.assertEqual(ssm["band_counts"]["interarea_0_1_to_0_7hz"], 1)
            self.assertEqual(ssm["band_counts"]["local_0_7_to_2_5hz"], 1)
            self.assertEqual(ssm["band_counts"]["ultralow_lt_0_1hz"], 1)
            self.assertEqual(ssm["band_counts"]["aperiodic_zero_hz"], 1)
            self.assertEqual(ssm["band_counts"]["subsynchronous_gt_2_5hz"], 1)
            self.assertEqual(ssm["monotonic_unstable_modes"], [4])
            self.assertEqual(ssm["critical_modes"][0]["status"], "负阻尼")
            self.assertTrue((sst_out / sst_res["latex_file"]).is_file())

    @unittest.skipUnless(
        importlib.util.find_spec("pypowsybl") is not None and deliver._find_headless_browser() is not None,
        "requires optional pypowsybl and local Chromium-family headless browser",
    )
    def test_headless_psasp_styled_powsybl_slg_positions_png_and_word_embed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve() / "ws"
            svc = Service(work)
            lf = work / "Job" / "Temp"
            _write_ac_lf_with_3w_and_shunt(lf)
            (work / "Job" / "net.slg").write_bytes(_synthetic_slg())
            conv = svc.call("xiidm", "Job/Temp", options={"slg": "Job/net.slg"})
            self.assertTrue(conv["powsybl_load_verified"])
            self.assertEqual(conv["positions_file"], "nad_positions.json")
            opts = {
                "method": "ac",
                "checks": True,
                "nad": True,
                "containers": ["S1"],
                "matrix": [["S1", "S4"]],
                "distributed_slack": False,
                "style": "psasp",
                "slg_positions": f"{conv['run']}/nad_positions.json",
                "export_png": True,
                "png_dpi": 300,
            }
            with patch.object(consent, "_terminal", return_value=True), \
                 patch.object(consent.secrets, "token_hex", return_value="beefcafe"), \
                 patch("builtins.input", return_value="beefcafe"):
                with contextlib.redirect_stdout(io.StringIO()):
                    consent.approve(svc, "bridge", f"{conv['run']}/network.xiidm", engine="powsybl", options=opts)
                res = svc.call("bridge", f"{conv['run']}/network.xiidm", engine="powsybl", options=opts, confirm=True)
            self.assertTrue(res["converged"])
            self.assertEqual(res["style"], "psasp")
            self.assertTrue(res["diagram_verification"]["ok"])
            run_dir = svc.resolve(res["run"])
            nad_svg = (run_dir / "network-area.svg").read_text("utf-8")
            self.assertIn("#AA007F", nad_svg)
            self.assertIn("#0000FF", nad_svg)
            self.assertIn("#005500", nad_svg)
            nad_item = next(d for d in res["diagrams"] if d["kind"] == "NAD")
            self.assertEqual(nad_item["fixed_positions_applied"], 2)
            self.assertTrue((run_dir / nad_item["png_file"]).is_file())
            # Also verify build_powerflow_report can directly embed a native SVG via headless rasterization
            rep = powerflow_report.build_powerflow_report(
                [dict(label="单工况", result=_sample_ac_case(vm_b2=0.99))],
                work / "rep_svg",
                drawings=[dict(path=run_dir / "network-area.svg", caption="PowSyBl 原生无头全网图")],
            )
            self.assertEqual(rep["embedded_native_drawings"], 1)
            with zipfile.ZipFile(work / "rep_svg" / "潮流计算分析报告.docx") as z:
                self.assertIn("word/media/image1.png", z.namelist())


if __name__ == "__main__":
    unittest.main()
