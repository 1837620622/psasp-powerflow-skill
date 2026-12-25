"""Regression & hardening suite for v2.8.1 fixes, zero-occlusion diagrams, reports and commercial license."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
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

from pfkit import consent, deliver, native, probe, slg, workspace_mgr
from pfkit.common import Problem
from pfkit.reporting import powerflow_report
from pfkit.service import Service
from pfkit.short_circuit import native_sc

from test_slg import _synthetic_slg
from test_v280_research_suite import _sample_ac_case, _write_acdc_case


def _tiny_png(w=48, h=24) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x1b\x36\x5d" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


def _write_5v_ac_case(folder: Path):
    """5-voltage-level (500/220/110/35/10.5 kV) Chinese grid with 3W transformer + double-circuit line."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "LF.L0").write_text(
        "6,3,4,0,2,3,0,0,0,0,0,\r\n"
        "100.0,1.15,0.95,0.0001,1,50,\r\n"
        "1,'五级电压典型网架',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L1").write_text(
        "'华北枢纽变_500',500.0,1,550.0,475.0,0,0,\r\n"
        "'东郊主变_220',220.0,1,231.0,209.0,0,0,\r\n"
        "'西山变电站_110',110.0,1,115.5,104.5,0,0,\r\n"
        "'工业园变_35',35.0,1,36.75,33.25,0,0,\r\n"
        "'电厂一号机_10.5',10.5,1,11.2,9.8,0,0,\r\n"
        "'南城枢纽变_220',220.0,1,231.0,209.0,0,0,\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L2").write_text(
        "1,2,6,1,0.012,0.068,0.025,1,0,0,0,0,0,1.2,0,'东郊-南城I回',16,'东郊-南城I回',\r\n"
        "1,2,6,2,0.012,0.068,0.025,1,0,0,0,0,0,1.2,0,'东郊-南城II回',16,'东郊-南城II回',\r\n"
        "1,3,3,1,0.0,-4.0,0.0,1,0,0,0,0,0,0,0,'西山电容',16,'西山电容',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L3").write_text(
        "1,1,-1,1,0.002,0.045,1.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n"
        "1,2,-1,1,0.003,0.032,1.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n"
        "1,3,-1,1,0.004,0.055,1.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n"
        "1,3,4,1,0.005,0.080,1.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n"
        "1,5,6,1,0.004,0.070,1.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n",
        encoding="gb18030",
    )
    # Fix LF.L0 transformer count to 5 (3 legs + 2 two-winding)
    (folder / "LF.L0").write_text(
        "6,3,5,0,2,3,0,0,0,0,0,\r\n"
        "100.0,1.15,0.95,0.0001,1,50,\r\n"
        "1,'五级电压典型网架',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L5").write_text(
        "1,1,0,0.0,0.0,1.03,0,\r\n"
        "1,5,-1,1.2,0.0,1.02,0,\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L6").write_text(
        "1,2,1,0,0.95,0.35,1.0,0,\r\n"
        "1,3,1,0,0.75,0.28,1.0,0,\r\n"
        "1,4,1,0,0.45,0.18,1.0,0,\r\n",
        encoding="gb18030",
    )


class V281HardeningTests(unittest.TestCase):
    def test_probe_removes_wmms_and_sc_plan_includes_official_cards(self):
        self.assertEqual(probe.SC_ENGINES, ("mscnew.exe",))
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            fake_wmms = tp / "wmms.exe"
            fake_wmms.write_bytes(b"MZ")
            with patch.dict(os.environ, PSASP_SC_EXE=str(fake_wmms)):
                info = probe._configured("PSASP_SC_EXE")
                self.assertEqual(info["status"], "misconfigured-motor-exe")
                self.assertIn("mscnew.exe", info["detail"])

            job = tp / "Job"
            job.mkdir()
            for fn in ("LF.L1", "ST.SCC", "ST.S14", "ST.S11", "SC.TMP"):
                (job / fn).write_text("1,\r\n", encoding="gb18030")
            sc_plan = native_sc.plan(job, {})
            for fn in ("LF.L1", "ST.SCC", "ST.S14", "ST.S11", "SC.TMP"):
                self.assertIn(fn, sc_plan["inputs"])

    def test_wmlfrtmsg_no_window_flag(self):
        exe = Path("C:/mock/WMLFRTMsg.exe")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PSASP_LF_NO_WINDOW", None)
            self.assertEqual(native._command(exe), [str(exe), "-nw"])
        with patch.dict(os.environ, PSASP_LF_NO_WINDOW="0"):
            self.assertEqual(native._command(exe), [str(exe)])
        self.assertEqual(native._command(Path("C:/mock/Wmlfmsg.exe")), [str(Path("C:/mock/Wmlfmsg.exe"))])

    def test_acdc_service_pipeline_and_package_delivery_tex_svg(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve() / "ws"
            svc = Service(work)
            job = work / "Proj" / "Temp"
            _write_acdc_case(job)
            (work / "Proj" / "test.psasp").write_text("[Project]\nVersion=7.4104\n", encoding="gb18030")

            # Service temp & detect must accept allow_dc=True
            st = svc.call("temp", "Proj/Temp", options={"allow_dc": True})
            self.assertTrue(st["ok"], st)
            det = svc.call("detect", "Proj/Temp", options={"allow_dc": True})
            self.assertTrue(det["ok"], det)
            self.assertEqual(det["protocol"], "lf-acdc-csv-candidate")

            # Default pure-AC must still reject DC
            det_ac = svc.call("detect", "Proj/Temp")
            self.assertFalse(det_ac["ok"])

            # consent._request accepts allow_dc profile
            fake_lf = Path(tmp).resolve() / "WMLFRTMsg.exe"
            fake_lf.write_bytes(b"MZ")
            prof = work / "acdc_profile.json"
            prof.write_text(json.dumps({
                "voltage": "pu", "angle": "deg", "power": "pu", "j_end": "through",
                "base_mva": 100.0, "expected_input_hash": st["input_hash"],
                "require_trace": True, "allow_dc": True, "max_age_hours": 87600,
            }), encoding="utf-8")
            with patch.object(native, "_executable", return_value=fake_lf):
                req = consent._request(svc, "native", "Proj/Temp", profile="acdc_profile.json")
                self.assertEqual(req["engine"], "PSASP")
                self.assertEqual(req["input_hash"], st["input_hash"])

            # package_delivery allows .tex and static-foreignObject NAD .svg, blocks <script> SVG
            tex = work / "三线表.tex"
            tex.write_text("\\begin{tabular}{lr}\\toprule A & 1\\\\\\bottomrule\\end{tabular}\n", encoding="utf-8")
            safe_svg = work / "nad.svg"
            safe_svg.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80">'
                '<g><foreignObject x="0" y="0" width="60" height="24">'
                '<div xmlns="http://www.w3.org/1999/xhtml"><span>500 kV</span></div>'
                '</foreignObject></g></svg>',
                encoding="utf-8",
            )
            bad_svg = work / "bad.svg"
            bad_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', encoding="utf-8")
            with self.assertRaises(Problem):
                workspace_mgr.package_delivery(work, work / "dist_bad", dict(drawings=["bad.svg"]))
            pkg = workspace_mgr.package_delivery(
                work, work / "dist_ok",
                dict(project_dir="Proj", drawings=["nad.svg"], reports=["三线表.tex"], archive_name="交付.zip"),
            )
            self.assertTrue(pkg["delivery_verified"])
            self.assertTrue(pkg["zero_python_verified"])
            self.assertEqual(pkg["checks"]["drawings_checked"], 1)
            self.assertEqual(pkg["checks"]["lf_dirs_checked"], 1)

    def test_consent_pins_slg_positions_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve() / "ws"
            svc = Service(work)
            pos = work / "pos.json"
            pos.write_text(json.dumps({"positions": [{"id": "VL1", "x": 0.0, "y": 0.0}]}), encoding="utf-8")
            opts = {"nad": True, "style": "psasp", "slg_positions": "pos.json"}
            if importlib.util.find_spec("pypowsybl") is None:
                self.skipTest("optional pypowsybl not installed")
            req1 = consent._request(svc, "bridge", None, engine="powsybl", options=opts)
            self.assertIn("slg_positions_sha256", req1)
            pos.write_text(json.dumps({"positions": [{"id": "VL1", "x": 100.0, "y": 50.0}]}), encoding="utf-8")
            req2 = consent._request(svc, "bridge", None, engine="powsybl", options=opts)
            self.assertNotEqual(req1["slg_positions_sha256"], req2["slg_positions_sha256"])

    def test_slg_beautify_avoids_symbol_and_snaps_to_first_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            src = tp / "orig.slg"
            dst = tp / "out.slg"
            src.write_bytes(_synthetic_slg())
            res = slg.beautify_slg(src, dst, options={"font_size": 12, "snap_tolerance": 3})
            self.assertTrue(res["topology_preserved"])
            after_doc = slg.parse_slg(dst.read_bytes())
            # Wire 1 started at (300, 200) and ended at (384, 202) -> snapped to y=200 (first endpoint)
            w1 = after_doc["wires"][0]
            self.assertEqual(w1["pts"][0], (300, 200))
            self.assertEqual(w1["pts"][1], (384, 200))
            self.assertGreaterEqual(slg.extract_bus_positions(src)["positions"][0]["x"], -10000.0)

    def test_report_no_negative_zero_two_line_headers_and_excel_formats(self):
        case = _sample_ac_case(vm_b2=0.99, loss_mw=4.0, qg=35.0)
        # Force tiny negative balance residual to verify -0.0000 is completely suppressed
        case["buses"][0]["pg"] = 104.0 - 1e-12
        self.assertEqual(powerflow_report._num(-1e-12, 4), "0.0000")
        self.assertEqual(powerflow_report._signed(-1e-12, 4), "0.0000")
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            png = tp / "fig.png"
            png.write_bytes(_tiny_png())
            out = tp / "rep"
            powerflow_report.build_powerflow_report(
                [dict(label="基准", result=case)], out, drawings=[dict(path=png, caption="原生导图")],
            )
            with zipfile.ZipFile(out / "潮流计算分析报告.docx") as z:
                body = z.read("word/document.xml").decode("utf-8")
            self.assertNotIn("-0.0000", body)
            self.assertNotIn("残差 -0.0000", body)
            self.assertNotIn("见下表", body)
            self.assertIn("表\u00a02", body)
            self.assertIn("发电有功", body)
            self.assertIn("/MW", body)
            wb = load_workbook(out / "潮流计算汇总表.xlsx", data_only=False)
            ws = wb["功率平衡汇总"]
            self.assertEqual(ws["G2"].number_format, "0.0000")  # 平衡误差 MW
            self.assertEqual(ws["F2"].number_format, "0.00")    # 网损率 %
            self.assertEqual(ws["B2"].number_format, "0.000")   # 总发电 MW
            tex = (out / "潮流计算三线表.tex").read_text("utf-8")
            self.assertIn("发电有功 /MW", tex)

    def test_commercial_license_and_legal_terms_complete(self):
        lic = (ROOT / "LICENSE").read_text("utf-8")
        doc = (ROOT / "docs/commercial-license.md").read_text("utf-8")
        auth = (SKILL / "references/authorization.md").read_text("utf-8")
        for marker in ("专有商业软件", "非开源", "商业单席位", "严禁", "中华人民共和国法律", "安全关键"):
            self.assertIn(marker, lic)
            self.assertIn(marker, doc)
            self.assertIn(marker, auth)
        self.assertIn("授权申请", doc)
        self.assertIn("English Legal Summary", lic)
        self.assertIn("docs/commercial-license.md", (ROOT / "README.md").read_text("utf-8"))

    @unittest.skipUnless(
        importlib.util.find_spec("pypowsybl") is not None and deliver._find_headless_browser() is not None,
        "requires optional pypowsybl and local Chromium-family headless browser",
    )
    def test_powsybl_psasp_nad_auto_layout_zero_nan_and_readings(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve() / "ws"
            svc = Service(work)
            _write_5v_ac_case(work / "Grid5" / "Temp")
            conv = svc.call("xiidm", "Grid5/Temp")
            self.assertTrue(conv["powsybl_load_verified"])
            opts = {
                "method": "ac", "checks": True, "nad": True,
                "distributed_slack": False, "style": "psasp",
                "export_png": True, "png_dpi": 300,
            }
            with patch.object(consent, "_terminal", return_value=True), \
                 patch.object(consent.secrets, "token_hex", return_value="1234abcd"), \
                 patch("builtins.input", return_value="1234abcd"):
                with contextlib.redirect_stdout(io.StringIO()):
                    consent.approve(svc, "bridge", f"{conv['run']}/network.xiidm", engine="powsybl", options=opts)
                res = svc.call("bridge", f"{conv['run']}/network.xiidm", engine="powsybl", options=opts, confirm=True)
            self.assertTrue(res["converged"])
            self.assertTrue(res["diagram_verification"]["ok"])
            nad = next(d for d in res["diagrams"] if d["kind"] == "NAD")
            self.assertTrue(nad.get("legend_layout_optimized"))
            self.assertNotIn("fixed_positions_applied", nad)
            run_dir = svc.resolve(res["run"])
            svg_txt = (run_dir / nad["file"]).read_text("utf-8")
            self.assertNotIn("NaN", svg_txt)
            for col in ("#AA0000", "#AA007F", "#0000FF", "#00557F", "#005500"):
                self.assertIn(col, svg_txt)
            self.assertTrue((run_dir / nad["png_file"]).is_file())


if __name__ == "__main__":
    unittest.main()
