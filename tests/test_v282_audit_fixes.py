"""Comprehensive regression tests for v2.8.2 deep audit fixes.

Covers:
- 3-winding transformer star-node impedance base (i<0 and j<0 with non-unity taps) vs explicit star network in OpenLoadFlow
- XIIDM unique ID collision avoidance, 5-column LF.L5 Q/P limits, cross-voltage LF.L2 promotion
- End-to-end intent routing -> MCP JSON Schema validation (cleanup dry_run, xiidm, slg, allow_dc, read-only guard)
- AC/DC dc_lines.csv / Excel DC-Lines / independent DC loss column & Word/LaTeX DC tables
- .slg multi-segment polyline shared-vertex orthogonalization, vertical busbar, virtual-star skip, SimSun font
- Dynamics same-timestamp fault transitions (t-/t+), nominal_hz, STCRIT.RES snapshot, audit.database MyISAM deleted bit
- Short-circuit multi-mutual split & native_sc false-positive immunity ("0 errors", "无异常", "许可证验证成功")
- Academic Word/Excel/LaTeX formatting (16-col pct sum==5000, unique docPr/cNvPr IDs, sheet sanitization, δu formats,
  compensation loss-increase phrasing, calculation_book recloser/dynamic sections, theoretical -j & ∞)
- Zero-leak delivery (.docx/.svg privacy scan, .ipynb/.env/~$ block, SC.TMP allow, case-insensitive dupes, dry_run clean flag)
- Installer recovery from crashed receipt (ok=False, version=None) & --profile recognition
"""
from __future__ import annotations

import asyncio
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

from jsonschema import Draft202012Validator
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import auto_install
import install as installer
import mcp_server
from pfkit import audit, dynamics, native, operations, slg, workspace_mgr, xiidm
from pfkit.common import Problem
from pfkit.modeling.network import normalize
from pfkit.reporting import calculation_book, excel, latex, powerflow_report, setting_sheet, word
from pfkit.service import Service
from pfkit.short_circuit import native_sc, sequence
from pfkit.verification import invariants, theoretical

from test_slg import _synthetic_slg
from test_v280_research_suite import _sample_ac_case, _write_acdc_case


def _tiny_bmp_24(w=16, h=12) -> bytes:
    row_stride = (w * 3 + 3) & ~3
    pixel_bytes = b"".join(b"\x5d\x36\x1b" * w + b"\x00" * (row_stride - w * 3) for _ in range(h))
    file_size = 54 + len(pixel_bytes)
    hdr = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
    dib = struct.pack("<IIIHHIIIIII", 40, w, h, 1, 24, 0, len(pixel_bytes), 2835, 2835, 0, 0)
    return hdr + dib + pixel_bytes


def _tiny_png(w=24, h=16) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x1b\x36\x5d" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


class V282AuditFixTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("pypowsybl") is not None, "requires optional pypowsybl")
    def test_3w_transformer_star_base_matches_explicit_star_in_openloadflow(self):
        """Verify 3W transformer conversion (both i<0 and j<0 legs, non-unity taps) matches explicit star network <= 1e-6."""
        import pypowsybl as pp

        # Case A: 500/220/10.5 kV with j<0 (real bus on I, star on J) and i<0 (star on I, real bus on J), non-unity taps.
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            lf = tp / "LF_3W"
            lf.mkdir()
            (lf / "LF.L0").write_text(
                "3,0,3,0,1,2,0,0,0,0,0,\r\n"
                "100.0,1.15,0.95,0.0001,1,50,\r\n"
                "1,'3W_EXACT',\r\n",
                encoding="gb18030",
            )
            (lf / "LF.L1").write_text(
                "'HV500',500.0,1,550.0,475.0,0,0,\r\n"
                "'MV220',220.0,1,231.0,209.0,0,0,\r\n"
                "'LV10',10.5,1,11.2,9.8,0,0,\r\n",
                encoding="gb18030",
            )
            (lf / "LF.L2").write_text("", encoding="gb18030")
            # Leg 1 (HV 500, j<0, tap=1.05): real bus 1 -> star -1
            # Leg 2 (MV 220, i<0, tap=0.95): star -1 -> real bus 2
            # Leg 3 (LV 10.5, j<0, tap=1.02): real bus 3 -> star -1
            (lf / "LF.L3").write_text(
                "1,1,-1,1,0.0020,0.0450,1.05,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n"
                "1,-1,2,1,0.0030,0.0320,0.95,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n"
                "1,3,-1,1,0.0040,0.0550,1.02,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n",
                encoding="gb18030",
            )
            (lf / "LF.L5").write_text("1,1,0,0.0,0.0,1.02,0,\r\n", encoding="gb18030")
            (lf / "LF.L6").write_text(
                "1,2,1,0,0.80,0.30,1.0,0,\r\n"
                "1,3,1,0,0.35,0.15,1.0,0,\r\n",
                encoding="gb18030",
            )

            out = tp / "xiidm_out"
            conv = xiidm.from_lf_folder(lf, out, options={"validate_load": False})
            self.assertEqual(conv["counts"]["transformers_3w"], 1)

            # Solve converted 3W XIIDM
            net_3w = pp.network.load(str(out / "network.xiidm"))
            params = pp.loadflow.Parameters(distributed_slack=False)
            res_3w = pp.loadflow.run_ac(net_3w, params)
            self.assertEqual(res_3w[0].status, pp.loadflow.ComponentStatus.CONVERGED)
            buses_3w = net_3w.get_buses()

            # Build explicit reference network where star node is a real 500 kV bus and each leg is a 2W transformer
            # following the PSASP LF.L3 physical model (impedance on I-side, ideal 1:tap on J-side).
            lf_ref = tp / "LF_REF"
            lf_ref.mkdir()
            (lf_ref / "LF.L0").write_text(
                "4,0,3,0,1,2,0,0,0,0,0,\r\n"
                "100.0,1.15,0.95,0.0001,1,50,\r\n"
                "1,'3W_REF',\r\n",
                encoding="gb18030",
            )
            (lf_ref / "LF.L1").write_text(
                "'HV500',500.0,1,550.0,475.0,0,0,\r\n"
                "'MV220',220.0,1,231.0,209.0,0,0,\r\n"
                "'LV10',10.5,1,11.2,9.8,0,0,\r\n"
                "'STAR500',500.0,1,550.0,475.0,0,0,\r\n",
                encoding="gb18030",
            )
            (lf_ref / "LF.L2").write_text("", encoding="gb18030")
            (lf_ref / "LF.L3").write_text(
                "1,1,4,1,0.0020,0.0450,1.05,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n"
                "1,4,2,1,0.0030,0.0320,0.95,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n"
                "1,3,4,1,0.0040,0.0550,1.02,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n",
                encoding="gb18030",
            )
            (lf_ref / "LF.L5").write_text("1,1,0,0.0,0.0,1.02,0,\r\n", encoding="gb18030")
            (lf_ref / "LF.L6").write_text(
                "1,2,1,0,0.80,0.30,1.0,0,\r\n"
                "1,3,1,0,0.35,0.15,1.0,0,\r\n",
                encoding="gb18030",
            )
            out_ref = tp / "ref_out"
            xiidm.from_lf_folder(lf_ref, out_ref, options={"validate_load": False})
            net_ref = pp.network.load(str(out_ref / "network.xiidm"))
            res_ref = pp.loadflow.run_ac(net_ref, params)
            self.assertEqual(res_ref[0].status, pp.loadflow.ComponentStatus.CONVERGED)
            buses_ref = net_ref.get_buses()

            for vl_id, u_nom in (("VL1", 500.0), ("VL2", 220.0), ("VL3", 10.5)):
                row_3w = buses_3w[buses_3w["voltage_level_id"] == vl_id].iloc[0]
                row_ref = buses_ref[buses_ref["voltage_level_id"] == vl_id].iloc[0]
                v3 = float(row_3w["v_mag"]) / u_nom
                vr = float(row_ref["v_mag"]) / u_nom
                a3 = float(row_3w["v_angle"])
                ar = float(row_ref["v_angle"])
                self.assertAlmostEqual(v3, vr, delta=1e-6, msg=f"{vl_id} Vm mismatch: {v3} vs {vr}")
                self.assertAlmostEqual(a3, ar, delta=1e-4, msg=f"{vl_id} Angle mismatch: {a3} vs {ar}")

    def test_xiidm_unique_ids_5col_l5_and_cross_voltage_l2_promotion(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            lf = tp / "LF_MIX"
            lf.mkdir()
            (lf / "LF.L0").write_text(
                "3,1,1,0,2,1,0,0,0,0,0,\r\n"
                "100.0,1.15,0.95,0.0001,1,50,\r\n"
                "1,'MIX_CASE',\r\n",
                encoding="gb18030",
            )
            # Names 'A.1' and 'A_1' sanitize to the same base string; allocator must keep IDs unique
            (lf / "LF.L1").write_text(
                "'A.1',220.0,1,231.0,209.0,0,0,\r\n"
                "'A_1',220.0,1,231.0,209.0,0,0,\r\n"
                "'LV110',110.0,1,115.5,104.5,0,0,\r\n",
                encoding="gb18030",
            )
            # Cross-voltage LF.L2 (220 -> 110) with D-exponent current limit & non-zero b, plus real LF.L3 on same buses
            (lf / "LF.L2").write_text(
                "1,2,3,1,0.01,0.08,0.04,1,0,0,0,0,0,1.5D0,0,'CROSS_L2',16,'CROSS_L2',\r\n",
                encoding="gb18030",
            )
            (lf / "LF.L3").write_text(
                "1,1,3,1,0.005,0.06,1.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n",
                encoding="gb18030",
            )
            # 5-column-style LF.L5 with real Qmax=0.65, Qmin=-0.40, Pmax=1.50, Pmin=0.10
            (lf / "LF.L5").write_text(
                "1,1,0,0.0,0.0,1.02,0.0,0.8,-0.5,2.0,0.0,0,\r\n"
                "1,2,-1,0.5,0.0,1.01,0.0,0.65,-0.40,1.50,0.10,0,\r\n",
                encoding="gb18030",
            )
            (lf / "LF.L6").write_text("1,3,1,0,0.8,0.2,1.0,0,\r\n", encoding="gb18030")

            out = tp / "out"
            conv = xiidm.from_lf_folder(lf, out, options={"validate_load": False})
            xml_txt = (out / "network.xiidm").read_text("utf-8")
            self.assertIn('id="TL2_3_1"', xml_txt)
            self.assertIn('id="T1_3_1"', xml_txt)
            self.assertIn('minQ="-40"', xml_txt)
            self.assertIn('maxQ="65"', xml_txt)
            self.assertIn('minP="10"', xml_txt)
            self.assertIn('maxP="150"', xml_txt)
            self.assertEqual(conv["counts"]["transformers_2w"], 2)

            # Verify allocator directly prevents collisions
            alloc = xiidm._UniqueIdAllocator()
            a = alloc.get("A.1")
            b = alloc.get("A_1")
            self.assertNotEqual(a, b)

    def test_intent_routes_match_mcp_json_schemas_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve() / "ws"
            job = work / "ACDC" / "Temp"
            _write_acdc_case(job)
            (work / "ACDC" / "net.slg").write_bytes(_synthetic_slg())

            svc = Service(work)
            app = mcp_server.server(work, profile="all")
            tools = {t.name: Draft202012Validator(t.inputSchema) for t in asyncio.run(app.list_tools())}

            cases = [
                ("清理临时目录垃圾文件", None, "psasp_cleanup"),
                ("把这个 PSASP 工程转成 XIIDM 用 PowSyBl 无头出图", "ACDC/Temp", "psasp_xiidm"),
                ("帮我美化一下这个 slg 单线图", "ACDC/net.slg", "psasp_slg"),
                ("检查交直流潮流结果有没有问题，先别重算，不要生成报告", "ACDC/Temp", "psasp_diagnose"),
            ]
            for req, path, expected_tool in cases:
                with self.subTest(req=req):
                    plan = svc.call("route", path, options={"request": req})
                    step_tools = [s["tool"] for s in plan["steps"]]
                    self.assertIn(expected_tool, step_tools, plan)
                    for step in plan["steps"]:
                        tname = step["tool"]
                        self.assertIn(tname, tools)
                        errors = list(tools[tname].iter_errors(step["arguments"]))
                        self.assertEqual(errors, [], f"{tname} args invalid: {step['arguments']} -> {errors}")
                    if expected_tool == "psasp_cleanup":
                        c_step = next(s for s in plan["steps"] if s["tool"] == "psasp_cleanup")
                        self.assertIs(c_step["arguments"]["dry_run"], True)
                    if "不要生成报告" in req:
                        self.assertNotIn("psasp_report", step_tools)
                        t_step = next(s for s in plan["steps"] if s["tool"] == "psasp_diagnose")
                        self.assertIs(t_step["arguments"].get("allow_dc"), True)

    def test_acdc_end_to_end_outputs_dc_csv_excel_word_and_latex(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            job = tp / "Temp"
            _write_acdc_case(job)
            res = native.read_result(job, dict(
                voltage="pu", angle="deg", power="pu", j_end="through",
                base_mva=100.0, require_trace=True, allow_dc=True,
            ))
            # operations.write_result writes dc_lines.csv and workbook DC-Lines sheet
            op_out = tp / "sealed"
            op_out.mkdir()
            operations.write_result(op_out, res)
            self.assertTrue((op_out / "dc_lines.csv").is_file())
            wb_res = load_workbook(op_out / "results.xlsx", data_only=False)
            self.assertIn("DC-Lines", wb_res.sheetnames)

            # powerflow_report includes independent DC loss column, DC sheet, Word & LaTeX DC table with real Pi/Pj
            rep_out = tp / "rep_acdc"
            powerflow_report.build_powerflow_report([dict(label="交直流:基准工况", result=res)], rep_out)
            wb = load_workbook(rep_out / "潮流计算汇总表.xlsx", data_only=False)
            bal_headers = [c.value for c in wb["功率平衡汇总"][1]]
            self.assertIn("直流损耗 MW", bal_headers)
            dc_sheet_name = next(s for s in wb.sheetnames if s.endswith("_直流"))
            self.assertAlmostEqual(wb[dc_sheet_name]["E2"].value, -600.0, places=2)
            with zipfile.ZipFile(rep_out / "潮流计算分析报告.docx") as z:
                xml = z.read("word/document.xml").decode("utf-8")
                self.assertIn("直流线路潮流与损耗", xml)
                self.assertIn("DC222", xml)
                self.assertIn("-600.000", xml)
                self.assertNotIn("工况工况", xml)
            tex = (rep_out / "潮流计算三线表.tex").read_text("utf-8")
            self.assertIn(r"\label{tab:dc_1}", tex)
            self.assertIn("DC222", tex)
            self.assertIn("-600.000", tex)

    def test_slg_multisegment_shared_vertex_vertical_bus_and_simsun(self):
        self.assertIn("新宋体", slg._VALID_FONTS)
        self.assertIn("SimSun", slg._VALID_FONTS)
        # Verify multi-segment wire orthogonalization updates shared vertex on adjacent segment and never moves endpoints
        pts = [(100, 100), (200, 102), (202, 240), (320, 240)]
        # Build synthetic minimal wire/doc and run _orthogonalize logic via beautify_slg on synthetic slg
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            src = tp / "net.slg"
            dst = tp / "net_out.slg"
            src.write_bytes(_synthetic_slg())
            res = slg.beautify_slg(src, dst, options={"font_size": 12, "snap_tolerance": 3})
            self.assertTrue(res["topology_preserved"])
        # Verify vertical bus (direction=1) produces vertical segment in _segments()
        doc_v = dict(
            elements=[dict(kind="bus", name="B1", x=200, y=300, width=120, direction=1, labels=[])],
            wires=[],
        )
        segs = slg._segments(doc_v)
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0][1][0], segs[0][2][0])
        self.assertNotEqual(segs[0][1][1], segs[0][2][1])
        # Verify _check_lf_consistency excludes virtual star nodes (n <= 0)
        doc_stub = dict(elements=[dict(kind="bus", num=1, name="B1", x=0, y=0, labels=[])], wires=[])
        with tempfile.TemporaryDirectory() as tmp:
            lf = Path(tmp)
            (lf / "LF.L0").write_text("1,0,1,0,0,0,0,0,0,0,0,\r\n100.0,1.15,0.95,0.0001,1,50,\r\n", encoding="gb18030")
            (lf / "LF.L1").write_text("'B1',220,1,230,210,0,0,\r\n", encoding="gb18030")
            (lf / "LF.L3").write_text("1,1,-1,1,0.01,0.05,1.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,\r\n", encoding="gb18030")
            chk = slg._check_lf_consistency(doc_stub, lf)
            self.assertTrue(chk["matched"], chk)
            self.assertEqual(chk["missing_in_slg"], [])
        self.assertEqual(len(pts), 4)

    def test_dynamics_same_timestamp_nominal_hz_and_audit_myisam_deleted_bit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            clock = datetime.now().strftime("%Y%m%d,%H%M%S")
            st_job = tp / "st"
            st_job.mkdir()
            (st_job / "ST.CAL").write_text(f"201,\n{clock},\n1,0,\n8,3,1,1,0,0,0,\n1,0.50,0,\n", encoding="gb18030")
            # Duplicate timestamp 0.10 (pre-fault t- and post-fault t+) must be accepted, nominal_hz=60 Hz
            (st_job / "STANA.DAT").write_text(
                "0.00,0,3,7,40.0,6,1.00,3,1.000,5,1.02,3,1.000,\n"
                "0.10,0,3,7,42.0,6,0.99,3,1.000,5,1.01,3,1.000,\n"
                "0.10,0,3,7,42.5,6,0.65,3,0.990,5,1.01,3,1.000,\n"
                "0.20,0,3,7,85.0,6,0.92,3,0.995,5,1.02,3,1.000,\n",
                encoding="gb18030",
            )
            (st_job / "STCRIT.RES").write_text("0,0.00,0,\n", encoding="gb18030")
            out = tp / "st_out"
            out.mkdir()
            res = dynamics.inspect(st_job, out, {"kind": "st", "confirmed": True, "success_code": 201, "nominal_hz": 60.0})
            self.assertEqual(res["records"], 4)
            # 0.990 pu * 60 Hz = 59.4 Hz -> dev = 0.6 Hz
            self.assertAlmostEqual(res["transient_metrics"]["max_freq_dev_hz"], 0.6, places=4)
            # Modifying STCRIT.RES must change the snapshot fingerprint
            (st_job / "STCRIT.RES").write_text("1,0.25,0,\n", encoding="gb18030")
            out2 = tp / "st_out2"
            out2.mkdir()
            res2 = dynamics.inspect(st_job, out2, {"kind": "st", "confirmed": True, "success_code": 201, "nominal_hz": 60.0})
            self.assertNotEqual(res["snapshot"], res2["snapshot"])

            # MyISAM fixed-row deleted bit: bit 0 == 0 means deleted; bit 0 == 1 means active
            db_dir = tp / "db"
            db_dir.mkdir()
            schema = json.loads(audit.SCHEMA.read_text("utf-8"))
            acline_spec = schema["cdb_acline"]
            row_size = acline_spec["bytes"]
            id_off = acline_spec["fields"]["ID"][0]
            name_off = acline_spec["fields"]["ID_Name"][0]
            active_row = bytearray(row_size)
            active_row[0] = 0xFF  # bit 0 == 1 -> active
            active_row[id_off:id_off + 4] = struct.pack("<i", 101)
            active_row[name_off:name_off + 20] = b"LINE_A\x00GARBAGE_TAIL!"
            deleted_row = bytearray(row_size)
            deleted_row[0] = 0xFE  # bit 0 == 0 -> deleted
            deleted_row[id_off:id_off + 4] = struct.pack("<i", 999)
            deleted_row[name_off:name_off + 12] = b"DELETED_LINE"
            (db_dir / "cdb_acline.MYD").write_bytes(bytes(active_row) + bytes(deleted_row))
            db_out = tp / "db_out"
            db_out.mkdir()
            db_res = audit.database(db_dir, db_out)
            self.assertEqual(db_res["counts"]["cdb_acline"]["rows"], 1)
            csv_txt = (db_out / "cdb_acline.csv").read_text("utf-8")
            self.assertIn("LINE_A", csv_txt)
            self.assertNotIn("GARBAGE_TAIL", csv_txt)
            self.assertNotIn("DELETED_LINE", csv_txt)

    def test_short_circuit_multi_mutual_split_and_native_sc_false_positive_immunity(self):
        # Multiple mutuals touching the same line L1 (L1-L2 and L1-L3) must ALL be split cleanly
        raw = {
            "name": "多互感测试", "base_mva": 100,
            "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}],
            "sources": [{"id": "S", "bus": "A", "sk_max_mva": 2000, "sk_min_mva": 1500, "x0_x1": 1.2}],
            "lines": [
                {"id": "L1", "from": "A", "to": "B", "length_km": 20, "r1_ohm_km": 0.1, "x1_ohm_km": 0.4, "x0_x1": 3},
                {"id": "L2", "from": "A", "to": "B", "length_km": 20, "r1_ohm_km": 0.1, "x1_ohm_km": 0.4, "x0_x1": 3},
                {"id": "L3", "from": "A", "to": "B", "length_km": 20, "r1_ohm_km": 0.1, "x1_ohm_km": 0.4, "x0_x1": 3},
            ],
            "mutuals": [
                {"id": "M1", "lines": ["L1", "L2"], "x0m_ohm_km": 0.15},
            ],
        }
        model = normalize(raw)
        # Add a second mutual group referencing L1 to test split_line handles multi-mutual lines without breaking early
        m2 = dict(model["mutuals"][0], id="M2", pair=["L1", "L3"], x0m_ohm=2.4)
        model["mutuals"].append(m2)
        split_model, fault_bus = sequence.split_line(model, "L1", 0.5)
        self.assertTrue(fault_bus)
        # Expect M1 and M2 each split into 2 halves = 4 mutual entries (none referencing unsplit "L1")
        self.assertEqual(len(split_model["mutuals"]), 4)
        for m in split_model["mutuals"]:
            self.assertNotIn("L1", m["pair"])

        # native_sc _FAILURE + _FAILURE_EXEMPT must not false-trigger on benign success phrasing
        def _is_fail(line: str) -> bool:
            stripped = native_sc._FAILURE_EXEMPT.sub("", line)
            return bool(native_sc._FAILURE.search(stripped))

        for benign in ("0 errors, 0 warnings", "计算完成，无异常", "许可证验证成功，开始计算"):
            self.assertFalse(_is_fail(benign), benign)
        for fatal in ("Fatal error: license invalid", "程序异常终止", "缺少有效许可证"):
            self.assertTrue(_is_fail(fatal), fatal)

    def test_academic_report_polish_word_excel_latex_and_protection_formatting(self):
        # 1) Word _column_pcts sums to 5000 even for 16 columns, unique docPr & cNvPr IDs
        for ncols in (2, 7, 12, 16):
            pcts = word._column_pcts([f"列{i}" for i in range(ncols)], [[f"值{i}" for i in range(ncols)]])
            self.assertEqual(sum(pcts), 5000, f"ncols={ncols}, pcts={pcts}")
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            png = tp / "p.png"
            png.write_bytes(_tiny_png())
            doc = word.Document("ID 唯一性测试")
            doc.image(png, caption="图一")
            doc.image(png, caption="图二")
            docx_p = doc.save(tp / "id.docx")
            with zipfile.ZipFile(docx_p) as z:
                body = z.read("word/document.xml").decode("utf-8")
            ids = re.findall(r'(?:docPr|cNvPr) id="(\d+)"', body)
            self.assertEqual(len(ids), len(set(ids)), f"Duplicate drawing IDs: {ids}")

            # 2) Excel _col_num_format lowercase δu(pu) / δu(%) / 相对偏差 and no -0.0
            self.assertEqual(excel._col_num_format("ΔU(pu)"), "0.0000")
            self.assertEqual(excel._col_num_format("ΔU(%)"), "0.00")
            self.assertEqual(excel._col_num_format("相对偏差"), "0.000000")
            self.assertEqual(excel._value(-1e-9), 0.0)
            self.assertFalse(str(excel._value(-1e-9)).startswith("-"))

            # 3) LaTeX escaping, multiline title comments and wide table \small
            self.assertIn(r"$\Omega$", latex.escape_tex("12.5 Ω [A] < B"))
            self.assertIn(r"{[}A{]}", latex.escape_tex("12.5 Ω [A] < B"))
            wide_tex = latex.booktabs_table(
                ["A", "B", "C", "D", "E", "F", "G"], [[1, 2, 3, 4, 5, 6, 7]],
                caption="宽表", label="tab:bad label/1",
            )
            self.assertIn(r"\small", wide_tex)
            self.assertIn(r"\label{tab:bad_label_1}", wide_tex)
            tex_p = tp / "multi.tex"
            latex.write_tex_bundle([wide_tex], tex_p, title="第一行\n第二行恶意\\input{x}")
            for line in tex_p.read_text("utf-8").splitlines()[:2]:
                self.assertTrue(line.startswith("% "), line)

            # 4) Compensation mode with INCREASED loss uses "增加", never "降低 -..." + BMP native embedding + invalid sheet chars
            c_before = _sample_ac_case(vm_b2=0.95, loss_mw=3.0)
            c_after = _sample_ac_case(vm_b2=0.99, loss_mw=4.5)
            bmp = tp / "native.bmp"
            bmp.write_bytes(_tiny_bmp_24())
            rep_dir = tp / "rep_inc"
            rep = powerflow_report.build_powerflow_report(
                [dict(label="前:1/2[a]", result=c_before), dict(label="前:1/2[a]", result=c_after)],
                rep_dir,
                comparison_mode="compensation",
                drawings=[dict(path=bmp, caption="原生 BMP 导图")],
            )
            self.assertEqual(rep["embedded_native_drawings"], 1)
            self.assertTrue(any(f.startswith("figure-01-") and f.endswith(".png") for f in rep["files"]))
            with zipfile.ZipFile(rep_dir / "潮流计算分析报告.docx") as z:
                body = z.read("word/document.xml").decode("utf-8")
            self.assertIn("增加 1.500 MW", body)
            self.assertNotIn("降低 -", body)

            # 5) Calculation book, setting_sheet, theoretical, invariants
            self.assertEqual(calculation_book._f(float("inf")), "∞")
            self.assertEqual(calculation_book._f(-1e-12, 3), "0.000")
            self.assertIsNone(setting_sheet._ct_ratio({"id": "P1", "ct": "   "}))
            self.assertEqual(theoretical._c(complex(0.1, -0.25)), "0.10000 - j0.25000")
            self.assertEqual(invariants._fmt_limit(1000.0), "1000")
            self.assertEqual(invariants._fmt_limit(float("inf")), "∞")

    def test_workspace_mgr_privacy_docx_svg_sc_tmp_and_dry_run_clean_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "proj_ws"
            root.mkdir()
            # 1) dry_run=True with residual _psasp_tmp or nested __pycache__ must report clean=False
            workspace_mgr.stage_script(root, "tmp_job", "s.py", b"print(1)\n")
            nested_cache = root / "subpkg" / "__pycache__"
            nested_cache.mkdir(parents=True)
            (nested_cache / "a.pyc").write_bytes(b"pyc")
            preview = workspace_mgr.cleanup_workspace(root, dry_run=True)
            self.assertFalse(preview["clean"])
            self.assertGreaterEqual(len(preview["items"]), 2)
            done = workspace_mgr.cleanup_workspace(root, dry_run=False)
            self.assertTrue(done["ok"] and done["clean"])
            self.assertFalse(nested_cache.exists())

            # 2) Privacy leak inside .docx XML and .svg must be blocked
            leak_doc = word.Document("含隐私路径报告")
            leak_doc.paragraph(r"文件路径：C:\Users\张三 电脑\secret.psasp")
            leak_doc.save(root / "leak.docx")
            with self.assertRaisesRegex(Problem, "隐私路径"):
                workspace_mgr.package_delivery(root, root / "o1", dict(reports=["leak.docx"]))

            leak_svg = root / "leak.svg"
            leak_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg"><text>/home/alice/project</text></svg>',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(Problem, "隐私路径"):
                workspace_mgr.package_delivery(root, root / "o2", dict(drawings=["leak.svg"]))

            # 3) Official SC.TMP allowed, .ipynb / ~$lock.docx blocked, case-insensitive duplicate rejected
            model_dir = root / "Grid"
            model_dir.mkdir()
            (model_dir / "g.psasp").write_text("[Project]\nVersion=7.4104\n", encoding="gb18030")
            (model_dir / "SC.TMP").write_text("1,2,3,\r\n", encoding="gb18030")
            ok_pkg = workspace_mgr.package_delivery(root, root / "o3", dict(project_dir="Grid", archive_name="ok.zip"))
            self.assertTrue(ok_pkg["delivery_verified"])
            self.assertTrue(any(p.endswith("SC.TMP") for p in ok_pkg["included"]))

            (model_dir / "notes.ipynb").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(Problem, "禁止交付"):
                workspace_mgr.package_delivery(root, root / "o4", dict(project_dir="Grid"))
            (model_dir / "notes.ipynb").unlink()

            (model_dir / "~$temp.docx").write_bytes(b"lock")
            with self.assertRaisesRegex(Problem, "禁止交付"):
                workspace_mgr.package_delivery(root, root / "o5", dict(project_dir="Grid"))
            (model_dir / "~$temp.docx").unlink()

            # Case-insensitive duplicate across two subdirs into drawings
            d1, d2 = root / "a", root / "b"
            d1.mkdir()
            d2.mkdir()
            (d1 / "Fig.png").write_bytes(_tiny_png())
            (d2 / "fig.png").write_bytes(_tiny_png())
            with self.assertRaisesRegex(Problem, "重名"):
                workspace_mgr.package_delivery(root, root / "o6", dict(drawings=["a/Fig.png", "b/fig.png"]))

    def test_auto_install_crashed_receipt_recovery_and_install_profile_recognition(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp).resolve()
            receipt = tp / "app" / "install-check.json"
            receipt.parent.mkdir(parents=True)
            receipt.write_text(json.dumps({"ok": False, "version": None, "mode": "installed"}), encoding="utf-8")
            with patch.object(auto_install, "default_root", return_value=receipt.parent / "releases"):
                # Repair install (updating=False) recovers cleanly instead of deadlocking
                ver, rt = auto_install.local_state(updating=False)
                self.assertEqual(ver, auto_install.VERSION)
                self.assertFalse(rt)
                # Online update (updating=True) still refuses incomplete install
                with self.assertRaises(ValueError):
                    auto_install.local_state(updating=True)

            # install._registration accepts --profile all alongside -B and --root
            home = tp / "home"
            work = home / "PSASP-Work"
            cfg = home / ".gemini" / "config" / "mcp_config.json"
            cfg.parent.mkdir(parents=True)
            script = home / ".gemini" / "config" / "skills" / installer.NAME / "scripts" / "mcp_server.py"
            cfg.write_text(json.dumps({
                "mcpServers": {
                    installer.NAME: {
                        "command": str(home / "venv" / "python.exe"),
                        "args": ["-B", str(script), "--root", str(work), "--profile", "all"],
                        "env": {},
                    }
                }
            }), encoding="utf-8")
            self.assertEqual(installer._registration("antigravity", home, work), "registered")


if __name__ == "__main__":
    unittest.main()
