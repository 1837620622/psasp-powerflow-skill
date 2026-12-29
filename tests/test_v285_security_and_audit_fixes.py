"""针对 v2.8.5 纵深安全加固、契约一致性与建模边界修复的 14 项回归测试。"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/psasp-powerflow/scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import mcp_server  # noqa: E402
from pfkit import audit, common, deliver, powsybl, slg, workspace_mgr  # noqa: E402
from pfkit.common import Problem  # noqa: E402
from pfkit.modeling import network, project  # noqa: E402
from pfkit.reporting import powerflow_report  # noqa: E402
from pfkit.service import Service  # noqa: E402
from pfkit.short_circuit import batch  # noqa: E402


def _demo_raw():
    return {
        "name": "安全回归",
        "base_mva": 100,
        "buses": [{"id": "A", "kv": 115}, {"id": "B", "kv": 115}, {"id": "C", "kv": 115}],
        "sources": [{"id": "S", "bus": "A", "sk_max_mva": 2000, "sk_min_mva": 1500, "x0_x1": 1.2}],
        "lines": [
            {"id": "L1", "from": "A", "to": "B", "length_km": 30, "r1_ohm_km": 0.17, "x1_ohm_km": 0.4, "x0_x1": 3},
            {"id": "L2", "from": "B", "to": "C", "length_km": 20, "r1_ohm_km": 0.17, "x1_ohm_km": 0.4, "x0_x1": 3},
        ],
    }


class TestV285SecurityAndAuditFixes(unittest.TestCase):
    def test_01_batch_high_precision_positions_do_not_collide(self):
        model = network.normalize(_demo_raw())
        out = batch.run(model, {"types": ["3ph"], "buses": [], "lines": {"L1": [12.34561, 12.34564]}})
        self.assertTrue(out["ok"])
        locs = sorted({row["location"] for row in out["faults"]})
        self.assertEqual(locs, ["L1@12.34561%", "L1@12.34564%"])

    def test_02_parse_location_dict_rejects_position_above_one(self):
        model = network.normalize(_demo_raw())
        with self.assertRaises(Problem):
            batch.parse_location(model, {"line": "L1", "position": 50})
        self.assertEqual(batch.parse_location(model, {"line": "L1", "position": 0.5}), (None, "L1", 0.5))

    def test_03_package_delivery_rejects_drive_prefix_ads_and_cleans_bad_zip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve() / "proj"
            dest = Path(td).resolve() / "out"
            root.mkdir()
            dest.mkdir()
            rep = root / "report.txt"
            rep.write_text("ok", encoding="utf-8")
            for bad_name in ("C:out.zip", "a:b.zip", "CON.zip"):
                with self.assertRaises(Problem):
                    workspace_mgr.package_delivery(root, dest, {"reports": ["report.txt"], "archive_name": bad_name})
            with patch.object(workspace_mgr, "_verify_extracted", side_effect=Problem("损坏")):
                with self.assertRaises(Problem):
                    workspace_mgr.package_delivery(root, dest, {"reports": ["report.txt"], "archive_name": "bad.zip"})
            self.assertFalse((dest / "bad.zip").exists())

    def test_04_service_slg_rejects_drive_or_ads_output_name(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve() / "proj"
            root.mkdir()
            fake_slg = root / "a.slg"
            fake_slg.write_bytes(b"psasp70-")
            svc = Service(root)
            for bad in ("C:evil.slg", "out.slg:ads.slg", "NUL.slg"):
                with self.assertRaises(Problem):
                    svc.call("slg", "a.slg", options={"action": "beautify", "output": bad})

    def test_05_svg_raster_check_blocks_meta_cdata_entities_and_allows_static_svg(self):
        safe = (
            b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60">'
            b'<foreignObject x="0" y="0" width="80" height="30">'
            b'<div xmlns="http://www.w3.org/1999/xhtml"><span>VL1</span></div>'
            b'</foreignObject></svg>'
        )
        deliver._check_svg_for_raster(safe)
        for bad in (
            b'<svg xmlns="http://www.w3.org/2000/svg"><meta http-equiv="refresh" content="0;url=file:///etc/passwd"/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><title><![CDATA[</title><script>alert(1)</script>]]></title></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>@&#x69;mport "x.css";</style></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><a href="https://example.com"/></svg>',
        ):
            with self.assertRaises(Problem):
                deliver._check_svg_for_raster(bad)

    def test_06_inventory_and_dir_size_use_lstat_stack_without_crashing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root / "sub").mkdir()
            (root / "sub" / "demo.psasp").write_bytes(b"abc")
            inv = audit.inventory(root)
            self.assertEqual([x["path"] for x in inv["artifacts"]], ["sub/demo.psasp"])
            self.assertEqual(workspace_mgr._dir_size(root), 3)
            with patch.object(workspace_mgr, "_physical", side_effect=Problem("link")):
                self.assertEqual(workspace_mgr._dir_size(root), 3)

    def test_07_powerflow_report_v_limits_validation_and_base_kv_rounding(self):
        result = {
            "source": "psasp-native",
            "converged": True,
            "buses": [{"id": 1, "name": "B1", "kv": 112.2, "vm": 1.02}],
            "branches": [],
        }
        for bad in (
            {"default": ["-Infinity", "Infinity"]},
            {"default": ["NaN", "NaN"]},
            {"default": [1.10, 0.90]},
            {"110": [0.95]},
        ):
            with self.assertRaises(Problem):
                powerflow_report.audit_balance(result, v_limits=bad)
        rep = powerflow_report.audit_balance(result, v_limits={"110": [0.95, 1.01]})
        self.assertEqual(len(rep["voltage_violations"]), 1)
        self.assertEqual(rep["voltage_violations"][0]["band"], [0.95, 1.01])

    def test_08_powsybl_load_fixed_positions_rejects_nan_and_out_of_range(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "pos.json"
            bad_nan = json.dumps({"positions": [{"id": "VL1", "x": "NaN", "y": 10}]}).encode("utf-8")
            with self.assertRaises(Problem):
                powsybl._load_fixed_positions(p, {"VL1"}, raw_bytes=bad_nan)
            bad_far = json.dumps({"positions": [{"id": "VL1", "x": 2e6, "y": 10}]}).encode("utf-8")
            with self.assertRaises(Problem):
                powsybl._load_fixed_positions(p, {"VL1"}, raw_bytes=bad_far)

    def test_09_service_report_rejects_unsealed_n1_result_injection(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            svc = Service(root)
            with self.assertRaises(Problem):
                svc.call(
                    "report",
                    options={
                        "cases": [],
                        "n1_results": [{"outage": "L1", "converged": True, "result": {"buses": []}}],
                    },
                )

    def test_10_slg_beautify_rejects_string_bool_and_non_physical(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.slg"
            p.write_bytes(b"psasp70-")
            with self.assertRaises(Problem):
                slg.beautify_slg(p, Path(td) / "b.slg", options={"orthogonalize": "false"})
            with patch.object(slg, "_physical", return_value=None):
                with self.assertRaises(Problem):
                    slg.inspect_slg(p)

    def test_11_mcp_server_accepts_none_arguments_and_rejects_nonfinite(self):
        with tempfile.TemporaryDirectory() as td:
            srv = mcp_server.server(Path(td).resolve(), only="psasp_doctor")
            res = asyncio.run(srv.call_tool("psasp_doctor", None))
            self.assertIsNotNone(res)
            with self.assertRaises(Problem):
                asyncio.run(srv.call_tool("psasp_doctor", {"x": float("nan")}))
            with self.assertRaises(Problem):
                asyncio.run(srv.call_tool("psasp_doctor", {"x": float("inf")}))

    def test_12_common_number_rejects_overlong_string(self):
        with self.assertRaises(Problem):
            common.number("1." + "0" * 200)

    def test_13_network_validation_and_project_st_outage_flags(self):
        raw_bad_clock = _demo_raw()
        raw_bad_clock["transformers"] = [
            {"id": "T1", "hv": "A", "lv": "B", "sn_mva": 50, "uk_pct": 10, "vector_group": "YNd15"}
        ]
        with self.assertRaises(Problem):
            network.normalize(raw_bad_clock)

        raw_bad_d = _demo_raw()
        raw_bad_d["transformers"] = [
            {"id": "T1", "hv": "A", "lv": "B", "sn_mva": 50, "uk_pct": 10, "vector_group": "YNd11", "lv_neutral": "solid"}
        ]
        with self.assertRaises(Problem):
            network.normalize(raw_bad_d)

        raw_bad_mu = _demo_raw()
        raw_bad_mu["mutuals"] = [{"id": "M1", "pair": ["L1", "L2"], "x0m_ohm": -1.0}]
        with self.assertRaises(Problem):
            network.normalize(raw_bad_mu)

        raw_ok = _demo_raw()
        raw_ok["modes"] = [{"name": "停L2", "kind": "maintenance", "source_level": "max", "out": ["L2"]}]
        model = network.normalize(raw_ok)
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "cards"
            project.write_cards(model, out_dir, mode=model["modes"][0])
            st_l2 = (out_dir / "ST.L2").read_bytes().decode("gb18030").splitlines()
            self.assertEqual(len(st_l2), 2)
            self.assertTrue(st_l2[1].lstrip().startswith("0"))

    def test_14_installers_and_launchers_hardening(self):
        bs = (ROOT / "tools/bootstrap.ps1").read_bytes()
        self.assertTrue(bs.startswith(b"\xef\xbb\xbf"))
        bs_text = bs.decode("utf-8-sig")
        self.assertIn("Test-TrustedExecutable", bs_text)
        self.assertIn("ReparsePoint", bs_text)
        self.assertIn("-E -s -B -X utf8", (ROOT / "02-test.cmd").read_text("ascii"))
        self.assertIn("-E -s -B -u -X utf8", (ROOT / "03-collect.cmd").read_text("ascii"))
        self.assertIn('Refusing UNC workspace path.', (ROOT / "install.py").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
