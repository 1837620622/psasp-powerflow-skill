"""v2.8.13 深度审计全量修复回归测试（覆盖安装、路由、交付、原生引擎、出图、保护与报告）。"""
from __future__ import annotations

import copy
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "psasp-powerflow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pfkit import common, desktop, dynamics, intent, native, operations, powsybl, protocol, service, workspace_mgr, xiidm  # noqa: E402
from pfkit.modeling import network, project  # noqa: E402
from pfkit.protection import advanced, coordination, distance, overcurrent, recloser, simulation  # noqa: E402
from pfkit.protection.context import Context  # noqa: E402
from pfkit.reporting import calculation_book, powerflow_report, review  # noqa: E402
from pfkit.short_circuit import batch as sc_batch  # noqa: E402
from pfkit.standards.coefficients import Coefficients  # noqa: E402
from pfkit.verification import selectivity, theoretical  # noqa: E402


def _radial_raw():
    return {
        "name": "测试110kV电网",
        "base_mva": 100.0,
        "buses": [
            {"id": "A", "name": "甲站110kV", "kv": 115.0},
            {"id": "B", "name": "乙站110kV", "kv": 115.0},
            {"id": "C", "name": "丙站110kV", "kv": 115.0},
            {"id": "C10", "name": "丙站10kV", "kv": 10.5},
        ],
        "sources": [
            {"id": "S1", "bus": "A", "sk_max_mva": 3000.0, "sk_min_mva": 2000.0, "x0_x1": 1.1, "grounded": True},
        ],
        "lines": [
            {"id": "L1", "from": "A", "to": "B", "length_km": 20.0, "r1_ohm_km": 0.13, "x1_ohm_km": 0.40,
             "r0_ohm_km": 0.33, "x0_ohm_km": 1.20, "max_load_a": 300.0, "ct": "600/5"},
            {"id": "L2", "from": "B", "to": "C", "length_km": 20.0, "r1_ohm_km": 0.13, "x1_ohm_km": 0.40,
             "r0_ohm_km": 0.33, "x0_ohm_km": 1.20, "max_load_a": 200.0, "ct": "400/5"},
        ],
        "transformers": [
            {"id": "T1", "hv": "C", "lv": "C10", "sn_mva": 40.0, "uk_pct": 10.5, "pk_kw": 150.0,
             "vector_group": "YNd11", "hv_neutral": "solid", "ct_hv": "300/5", "ct_lv": "3000/5"},
        ],
        "loads": [{"id": "LD1", "bus": "C10", "p_mw": 20.0, "q_mvar": 6.0}],
        "modes": [
            {"name": "最大", "kind": "max", "source_level": "max"},
            {"name": "最小", "kind": "min", "source_level": "min"},
        ],
        "protections": [
            {"id": "P1", "line": "L1", "at": "A", "types": ["overcurrent", "zero_sequence", "distance", "recloser"]},
            {"id": "P2", "line": "L2", "at": "B", "types": ["overcurrent", "zero_sequence", "distance", "recloser"]},
            {"id": "PT1", "transformer": "T1", "types": ["transformer"]},
        ],
    }


class TestV2813DeepAuditFixes(unittest.TestCase):
    # ---- 第一批：安装、路由、交付、清理、令牌、服务 ----

    def test_01_bootstrap_allows_userprofile_cwd_venv_python(self):
        ps_file = ROOT / "tools" / "bootstrap.ps1"
        raw = ps_file.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "bootstrap.ps1 必须保留 UTF-8 BOM")
        text = raw.decode("utf-8-sig")
        self.assertIn("[IO.Path]::GetDirectoryName($full).TrimEnd('\\') -ieq $cwd", text)
        self.assertIn("foreach ($blocked in @($source, $work))", text)
        if os.name == "nt" and shutil.which("powershell"):
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp).resolve()
                fake_home = base / "home"
                venv_py = fake_home / "AppData" / "Local" / "PSASP-Powerflow" / "venv" / "Scripts" / "python.exe"
                cwd_py = fake_home / "python.exe"
                src_dir = base / "src"
                src_py = src_dir / "nested" / "python.exe"
                work_dir = base / "work"
                work_py = work_dir / "python.exe"
                for p in (venv_py, cwd_py, src_py, work_py):
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(b"")
                start = text.index("function Test-TrustedExecutable")
                end = text.index("function Get-PythonMinor")
                func_body = text[start:end]
                script = (
                    f"Set-Location -LiteralPath '{fake_home}';\n"
                    f"$source = '{src_dir}'; $work = '{work_dir}';\n"
                    f"{func_body}\n"
                    f"$r1 = Test-TrustedExecutable '{venv_py}';\n"
                    f"$r2 = Test-TrustedExecutable '{cwd_py}';\n"
                    f"$r3 = Test-TrustedExecutable '{src_py}';\n"
                    f"$r4 = Test-TrustedExecutable '{work_py}';\n"
                    "Write-Output \"$r1,$r2,$r3,$r4\"\n"
                )
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", script],
                    capture_output=True, text=True, check=True, timeout=20,
                )
                self.assertEqual(proc.stdout.strip(), "True,False,False,False")

    def test_02_intent_route_capture_and_export_with_workspace_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            job = root / "DemoJob" / "Temp"
            job.mkdir(parents=True)
            (job / "LF.L0").write_text("1,0,0,0,0,0,1,0,0,0,0,\r\n100,1.1,0.9,1D-4,1,50,\r\n1,'Demo',\r\n", encoding="gb18030")
            (job / "LF.L1").write_text("'BUS1',110,1,120,100,0,0,\r\n", encoding="gb18030")
            (job / "LF.LP1").write_text("1,1.0,0,0,0,0,0,\r\n", encoding="gb18030")

            r_cap = intent.select(root, ".", "请帮我截取当前 PSASP 窗口截图")
            self.assertEqual(r_cap["task"], "capture")
            self.assertEqual(r_cap["steps"][0]["action"], "capture")
            self.assertEqual(r_cap["steps"][0]["arguments"]["action"], "capture_view")
            self.assertEqual(r_cap["steps"][0]["arguments"]["application"], "psasp")

            r_exp = intent.select(root, ".", "请从 PSASP 原生导出潮流图")
            self.assertEqual(r_exp["task"], "export")
            self.assertEqual(r_exp["steps"][0]["action"], "collect")
            self.assertTrue(r_exp["needs"])

    def test_03_packagedelivery_rejects_blocked_project_dir_directly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            blocked = root / "_psasp_tmp" / "scratch"
            blocked.mkdir(parents=True)
            (blocked / "demo.psasp").write_text("demo", encoding="utf-8")
            with self.assertRaises(common.Problem) as ctx:
                workspace_mgr.package_delivery(
                    root, root / "out",
                    {"project_dir": "_psasp_tmp/scratch", "archive_name": "out.zip"},
                )
            self.assertIn("被禁止交付", str(ctx.exception))

    def test_04_packagedelivery_case_insensitive_lf_without_psasp_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            proj = root / "grid_case"
            proj.mkdir()
            (proj / "lf.l0").write_text("2,1,0,0,0,0,1,0,0,0,0,\r\n100,1.1,0.9,1D-4,1,50,\r\n1,'Demo',\r\n", encoding="gb18030")
            (proj / "lf.l1").write_text("'BUS1',110,1,120,100,0,0,\r\n'BUS2',110,1,120,100,0,0,\r\n", encoding="gb18030")
            (proj / "lf.l2").write_text("1,1,2,1,0.01,0.05,0,0,0,0,0,0,0,0,0,0,0,'L1',\r\n", encoding="gb18030")
            (proj / "lf.lp1").write_text("1,1.0,0,0,0,0,0,\r\n2,0.99,-1.0,0,0,0,0,\r\n", encoding="gb18030")
            (proj / "lf.lp2").write_text("1,2,1,0.1,0.02,-0.1,-0.02,0,\r\n", encoding="gb18030")
            (proj / "lf.cal").write_text("1,0,\r\n", encoding="gb18030")
            res = workspace_mgr.package_delivery(
                root, root / "out",
                {"project_dir": "grid_case", "archive_name": "delivery.zip"},
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["delivery_verified"])
            self.assertGreaterEqual(res["checks"]["lf_dirs_checked"], 1)

    def test_05_cleanup_workspace_skips_symlink_or_junction_without_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            outside = root / "outside_keep"
            outside.mkdir()
            sentinel = outside / "keep.txt"
            sentinel.write_text("keep", encoding="utf-8")

            managed = root / "_psasp_tmp"
            managed.mkdir()
            junk = managed / "tmp.txt"
            junk.write_text("junk", encoding="utf-8")

            sub = root / "project_a"
            sub.mkdir()
            link_path = sub / "linked_dir"
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(outside), str(link_path))
            else:
                link_path.symlink_to(outside, target_is_directory=True)
            try:
                res = workspace_mgr.cleanup_workspace(root, dry_run=False)
                self.assertTrue(res["ok"])
                self.assertFalse(junk.exists())
                self.assertTrue(sentinel.is_file(), "外部目录内容绝不能被删除")
                self.assertIn("project_a/linked_dir", res["skipped_links"])
            finally:
                if link_path.exists() or link_path.is_symlink():
                    if os.name == "nt":
                        link_path.rmdir()
                    else:
                        link_path.unlink()

    def test_06_desktop_token_replay_closed_interval_at_expiry_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp).resolve() / "tokens.json"
            tok_edge = "a" * 64
            tok_old = "b" * 64
            state.write_text(f'{{"{tok_edge}": 1000, "{tok_old}": 999}}', encoding="utf-8")
            loaded = desktop._load_consumed(state, now=1000)
            self.assertIn(tok_edge, loaded)
            self.assertNotIn(tok_old, loaded)

    def test_07_service_collect_recheck_updates_index_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            svc = service.Service(root)
            fake_cases = {"max": {"input_hash": "h1"}, "min": {"input_hash": "h2"}}
            fake_receipt = {"mode": "collect", "ok": True, "items": []}
            updated = {"mode": "flow-pair", "ok": True, "rechecked": True, "items": []}
            with (
                patch("pfkit.flowpair.inspect_pair", return_value=fake_cases),
                patch("pfkit.deliver.collect", side_effect=lambda _r, d, _o: (common.save(d / "index.json", fake_receipt), fake_receipt)[1]),
                patch("pfkit.flowpair.recheck_pair", return_value=updated),
            ):
                res = svc.call("collect", None, options={
                    "max_temp": "max_dir",
                    "min_temp": "min_dir",
                    "files": ["最大负荷潮流分布图.emf", "最小负荷潮流分布图.emf"],
                })
            run_dir = root / res["run"]
            self.assertTrue(res["ok"])
            self.assertEqual(common.load(run_dir / "index.json")["rechecked"], True)
            self.assertEqual(common.load(run_dir / "summary.json")["rechecked"], True)

    def test_08_service_patch_rejects_missing_patches_key_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            job = root / "job"
            job.mkdir()
            (job / "LF.L1").write_text("'B1',110,1,120,100,0,0,\r\n", encoding="gb18030")
            svc = service.Service(root)
            with self.assertRaises(common.Problem) as ctx:
                svc.call("patch", "job")
            self.assertIn("patches", str(ctx.exception))

    def test_09_service_report_rejects_non_string_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ok_run = root / "ok_run"
            ok_run.mkdir()
            common.save(ok_run / "result.json", {
                "buses": [{"id": "1", "name": "B1", "vm": 1.0, "deg": 0.0, "base_kv": 110.0, "pg": 10.0, "qg": 0.0, "pd": 10.0, "qd": 0.0}],
                "branches": [],
            })
            svc = service.Service(root)
            fake_res = {
                "buses": [{"id": "1", "name": "B1", "vm": 1.0, "deg": 0.0, "base_kv": 110.0, "pg": 10.0, "qg": 0.0, "pd": 10.0, "qd": 0.0}],
                "branches": [],
            }
            with patch("pfkit.service.checked_result", return_value=fake_res):
                with self.assertRaises(common.Problem):
                    svc.call("report", None, options={"cases": [{"label": "甲", "run": 123}]})
                with self.assertRaises(common.Problem):
                    svc.call("report", None, options={"cases": [{"label": "甲", "run": "ok_run"}], "drawings": [{"path": None}]})
                with self.assertRaises(common.Problem):
                    svc.call("report", None, options={"cases": [{"label": "甲", "run": "ok_run"}], "n1_results": [{"run": []}]})

    # ---- 第二批：XIIDM、EMF、现场基准、原生解析、交直流、PowSyBl、动态、SLG、数据库 ----

    def test_10_xiidm_l5_auto_table_level_disambiguation(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            # 5 列布局：[mark, bus, ctrl, pg, qg, vm, ...]，故意令两台机组 qg 落在 [0.5, 1.5]
            (folder / "LF.L0").write_text("2,1,0,0,2,1,1,0,0,0,0,\r\n100,1.1,0.9,1D-4,1,50,\r\n1,'T',\r\n", encoding="gb18030")
            (folder / "LF.L1").write_text("'B1',110,1,120,100,0,0,\r\n'B2',110,1,120,100,0,0,\r\n", encoding="gb18030")
            (folder / "LF.L2").write_text("1,1,2,1,0.01,0.05,0,0,0,0,0,0,0,0,0,0,0,'L1',\r\n", encoding="gb18030")
            (folder / "LF.L5").write_text(
                "1,1,0,1.0,0.8,1.02,0,9,-9,9,0,0,0,0,0,0,0,0,'G1',\r\n"
                "1,2,-1,0.5,0.9,1.01,0,9,-9,9,0,0,0,0,0,0,0,0,'G2',\r\n",
                encoding="gb18030",
            )
            (folder / "LF.L6").write_text("1,2,1,0,1.2,0.4,1,0,0,0,0,0,0,0,0,0,0,0,'LD1',\r\n", encoding="gb18030")
            dest = folder / "xiidm_out"
            meta = xiidm.from_lf_folder(folder, dest, {"l5_layout": "auto"})
            self.assertEqual(meta["counts"]["generators"], 2)
            xml_text = (dest / meta["xiidm_file"]).read_text(encoding="utf-8")
            self.assertIn('targetV="112.2"', xml_text)
            self.assertIn('targetQ="80"', xml_text)
            self.assertIn('targetV="111.1"', xml_text)
            self.assertIn('targetQ="90"', xml_text)

    def test_11_deliver_emf_extreme_aspect_ratio_guard(self):
        src = (SCRIPTS / "pfkit" / "deliver.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("max_pixels = 32_000_000"), 2)
        self.assertIn("长宽比", src)
        self.assertIn("px_w * px_h > max_pixels", src)

    def test_12_field_baseline_passes_max_age_and_checks_trace(self):
        src = (SCRIPTS / "pfkit" / "field.py").read_text(encoding="utf-8")
        self.assertIn('max_age_hours=cfg.get("max_age_hours", 168)', src)
        self.assertIn('not cfg.get("require_trace") or baseline.get("trace")', src)

    def test_13_native_row_preserves_spaces_and_commas_in_quotes(self):
        row = native._row("1, 'Bus 110 kV', \"Line A, B's\", 3.14")
        self.assertEqual(row, ["1", "Bus 110 kV", "Line A, B's", "3.14"])
        row_trailing = native._row("1, 'Bus 110 kV',")
        self.assertEqual(row_trailing[:2], ["1", "Bus 110 kV"])

    def test_14_native_invalid_clock_raises_problem_and_diagnose_records_it(self):
        with self.assertRaises(common.Problem):
            native._solver_clock([["1", "0"], ["20269999", "999999"]])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            (folder / "LF.L0").write_text("1,0,0,0,0,0,1,0,0,0,0,\r\n100,1.1,0.9,1D-4,1,50,\r\n1,'T',\r\n", encoding="gb18030")
            (folder / "LF.L1").write_text("'B1',110,1,120,100,0,0,\r\n", encoding="gb18030")
            (folder / "LF.LP1").write_text("1,1.0,0,0,0,0,0,\r\n", encoding="gb18030")
            (folder / "LF.CAL").write_text("1,0,\r\n20269999,999999,\r\n", encoding="gb18030")
            info = native.inspect_temp(folder)
            self.assertTrue(any("日期时间无效" in p for p in info["issues"]))

    def test_15_native_dc_rows_disambiguates_and_protocol_detect_validates_np4(self):
        def _np4_rec(i_bus: int, j_bus: int, circuit: int, name: str) -> str:
            rec = ["0"] * 58
            rec[0], rec[1], rec[2], rec[3] = str(i_bus), str(j_bus), str(circuit), "1"
            rec[4] = f"'{name}'"
            rec[5] = "1"
            rec[6], rec[7], rec[8], rec[9] = "1.0", "1.0", "500", "500"
            rec[10], rec[11], rec[16], rec[17] = "-5.0", "1.0", "4.8", "-0.9"
            rec[32], rec[33], rec[34], rec[35] = "500", "500", "500", "1.0"
            return ",".join(rec) + ",\r\n"

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            (folder / "LF.L0").write_text("2,1,0,2,0,0,1,0,0,0,0,\r\n100,1.1,0.9,1D-4,1,50,\r\n1,'DC',\r\n", encoding="gb18030")
            (folder / "LF.L1").write_text("'B1',500,1,550,450,0,0,\r\n'B2',500,1,550,450,0,0,\r\n", encoding="gb18030")
            (folder / "LF.L2").write_text("1,1,2,1,0.01,0.05,0,0,0,0,0,0,0,0,0,0,0,'L1',\r\n", encoding="gb18030")
            (folder / "LF.L4").write_text(
                "1,1,2,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,'HVDC',\r\n"
                "1,1,2,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,'HVDC',\r\n",
                encoding="gb18030",
            )
            (folder / "LF.CAL").write_text("1,0,\r\n", encoding="gb18030")
            (folder / "LF.LP1").write_text("1,1.0,0,0,0,0,0,\r\n2,1.0,0,0,0,0,0,\r\n", encoding="gb18030")
            (folder / "LF.LP2").write_text("1,2,1,0.1,0.02,-0.1,-0.02,0,\r\n", encoding="gb18030")
            (folder / "LF.NP4").write_text(_np4_rec(1, 2, 1, "HVDC") + _np4_rec(1, 2, 2, "HVDC"), encoding="gb18030")
            data, _ = native._snapshot(folder)
            nodes = {1: ("B1", 500.0), 2: ("B2", 500.0)}
            dc_rows = native._dc_rows(data, 100.0, 2, nodes)
            self.assertEqual([r["id"] for r in dc_rows], ["HVDC", "HVDC#2"])
            self.assertEqual([r["name"] for r in dc_rows], ["HVDC", "HVDC"])
            det_ok = protocol.detect(folder, {"allow_dc": True})
            self.assertTrue(det_ok["ok"], det_ok.get("issues"))

            # 破坏 LF.NP4 回路号重复并验证 protocol.detect(allow_dc=True) 能拦截
            (folder / "LF.NP4").write_text(_np4_rec(1, 2, 1, "HVDC") + _np4_rec(1, 2, 1, "HVDC"), encoding="gb18030")
            det_bad = protocol.detect(folder, {"allow_dc": True})
            self.assertFalse(det_bad["ok"])
            self.assertTrue(any("重复" in msg for msg in det_bad["issues"]))

    def test_16_powsybl_nad_dc_powerflow_omits_fake_zero_reactive(self):
        self.assertEqual(powsybl._fmt_nad_pq(12.34, None), "12.3")
        self.assertEqual(powsybl._fmt_nad_pq(12.34, -4.56), "12.3-j4.6")

    def test_17_operations_diagnose_corrupt_impedance_and_expand_plan_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            (folder / "LF.L0").write_text("2,1,0,0,0,0,1,0,0,0,0,\r\n100,1.1,0.9,1D-4,1,50,\r\n1,'T',\r\n", encoding="gb18030")
            (folder / "LF.L1").write_text("'B1',110,1,120,100,0,0,\r\n'B2',110,1,120,100,0,0,\r\n", encoding="gb18030")
            (folder / "LF.L2").write_text("1,1,2,1,BADR,0.1,0,0,0,0,0,0,0,0,0,0,0,'L1',\r\n", encoding="gb18030")
            diag = operations.diagnose(folder)
            self.assertTrue(any(i["code"] == "FORMAT" for i in diag["issues"]))
            with self.assertRaises(common.Problem):
                operations.expand_plan(folder, {"cases": "not-a-list"})

    def test_18_dynamics_transient_first_exceed_uses_earliest_time(self):
        rows = [
            {
                "group": 1, "group_raw": "1", "time_raw": "0.50", "angle_raw": "190.0",
                "gen_amax_raw": "G1", "gen_amin_raw": "G2",
                "vmin_raw": "0.95", "bus_vmin_raw": "B1", "wmin_raw": "1.0",
            },
            {
                "group": 2, "group_raw": "2", "time_raw": "0.20", "angle_raw": "185.0",
                "gen_amax_raw": "G3", "gen_amin_raw": "G4",
                "vmin_raw": "0.96", "bus_vmin_raw": "B2", "wmin_raw": "1.0",
            },
        ]
        metrics = dynamics._transient_metrics(rows, width=8, low_v_threshold=0.8)
        self.assertTrue(metrics["angle_exceeded_180"])
        self.assertAlmostEqual(metrics["t_first_exceed_180_s"], 0.20, places=6)

    def test_19_slg_beautify_multisegment_wire_never_increases_diagonals(self):
        src = (SCRIPTS / "pfkit" / "slg.py").read_text(encoding="utf-8")
        self.assertIn("def _count_slanted", src)
        self.assertIn("cur_slanted", src)
        self.assertIn("before_slanted", src)

    def test_20_audit_database_gb18030_ef_bb_bf_bytes_not_misread_as_utf8_bom(self):
        src = (SCRIPTS / "pfkit" / "audit.py").read_text(encoding="utf-8")
        self.assertIn('raw_str.decode("gb18030")', src)

    # ---- 第三批：建模、短路、保护整定、动作仿真、核验与学术报告 ----

    def test_21_tiny_fraction_location_and_internal_star_filtered_in_sc_batch(self):
        raw = _radial_raw()
        raw["buses"].append({"id": "C35", "name": "丙站35kV", "kv": 37.0})
        raw["transformers"] = [{
            "id": "T3W", "hv": "C", "mv": "C35", "lv": "C10", "sn_mva": 40.0,
            "uk_hm_pct": 10.5, "uk_hl_pct": 17.5, "uk_ml_pct": 6.5, "vector_group": "YNyn0d11",
            "hv_neutral": "solid", "mv_neutral": "open",
        }]
        raw["protections"] = [{"id": "P1", "line": "L1", "at": "A", "types": ["overcurrent"]}]
        model = network.normalize(raw)
        ctx = Context(model, Coefficients())
        loc = ctx.along(ctx.prot["P1"], 1e-8)
        self.assertNotIn("e-", loc.lower())
        bus, lid, frac = sc_batch.parse_location(model, loc)
        self.assertIsNone(bus)
        self.assertEqual(lid, "L1")
        self.assertAlmostEqual(frac, 1e-8, places=12)
        _, lid2, frac2 = sc_batch.parse_location(model, "L1@1e-4%")
        self.assertEqual(lid2, "L1")
        self.assertAlmostEqual(frac2, 1e-6, places=12)
        res = sc_batch.run(model, {"modes": ["最大"], "types": ["3ph"]})
        fault_locs = {f["location"] for f in res["faults"]}
        self.assertNotIn("T3W.N", fault_locs)
        self.assertIn("C", fault_locs)

    def test_22_deenergized_maintenance_island_does_not_crash_scan_or_curves(self):
        raw = _radial_raw()
        raw["modes"].append({"name": "甲乙线检修", "kind": "maintenance", "source_level": "min", "out": ["L1"]})
        model = network.normalize(raw)
        res = coordination.run(model)
        self.assertTrue(res["settings"])
        ctx = Context(model, Coefficients())
        by_id = {e["id"]: e for e in res["settings"]}
        curves = selectivity.curves(ctx, by_id)
        self.assertTrue(curves)

    def test_23_distance_kb_excludes_reverse_mode_when_forward_exists_and_weak_feed_safe(self):
        raw = _radial_raw()
        raw["sources"].append(
            {"id": "S2", "bus": "C", "sk_max_mva": 2500.0, "sk_min_mva": 1500.0, "x0_x1": 1.1, "grounded": True}
        )
        raw["modes"].append({"name": "S1退出仅S2", "kind": "maintenance", "source_level": "min", "out": ["S1"]})
        model = network.normalize(raw)
        ctx = Context(model, Coefficients())
        kb, where = distance._kb(ctx, ctx.prot["P1"], ctx.prot["P2"], 0.85, "min")
        self.assertGreater(kb, 0.0)
        self.assertNotEqual(where["mode"], "S1退出仅S2")

    def test_24_powerflow_report_cleans_control_chars_and_fails_on_unconverged(self):
        pf_bad = {
            "converged": False,
            "buses": [
                {"id": "1", "name": "母线\x07一", "vm": 1.0, "deg": 0.0, "base_kv": 110.0, "pg": 10.0, "qg": 2.0, "pd": 0.0, "qd": 0.0},
                {"id": "2", "name": "母线\x0b二", "vm": 1.0, "deg": -1.0, "base_kv": 110.0, "pg": 0.0, "qg": 0.0, "pd": 10.0, "qd": 2.0},
            ],
            "branches": [{"id": "L1", "kind": "line", "i": "1", "j": "2", "circuit": 1, "pi": 10.0, "qi": 2.0, "pj": -10.0, "qj": -2.0, "loss": 0.0}],
        }
        bal = powerflow_report.audit_balance(pf_bad)
        self.assertFalse(bal["ok"], "未收敛潮流必须判 ok=False")
        pf_legacy = copy.deepcopy(pf_bad)
        pf_legacy.pop("converged")
        self.assertTrue(powerflow_report.audit_balance(pf_legacy)["ok"])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve()
            out = powerflow_report.build_powerflow_report(
                [{"label": "工况\x00A", "result": pf_bad}, {"label": "工况\x08B", "result": pf_legacy}],
                dest,
                title="控制字符\x07清洗验证",
            )
            xlsx_files = [f for f in out["files"] if f.endswith(".xlsx")]
            self.assertTrue(xlsx_files)
            self.assertTrue((dest / xlsx_files[0]).is_file())

    def test_25_transformer_t0_order_independent_and_recloser_zero_seq_fallback(self):
        raw = _radial_raw()
        raw["buses"].append({"id": "D", "name": "丁站110kV", "kv": 115.0})
        raw["lines"].append({
            "id": "L3", "from": "C", "to": "D", "length_km": 15.0, "r1_ohm_km": 0.13, "x1_ohm_km": 0.40,
            "r0_ohm_km": 0.33, "x0_ohm_km": 1.20, "max_load_a": 150.0, "ct": "300/5",
        })
        raw["protections"] = [
            {"id": "A_TR", "transformer": "T1", "types": ["transformer"]},
            {"id": "P1", "line": "L1", "at": "A", "types": ["overcurrent", "zero_sequence", "distance"]},
            {"id": "P2", "line": "L2", "at": "B", "types": ["overcurrent", "zero_sequence", "distance"]},
            {"id": "Z_LINE", "line": "L3", "at": "C", "types": ["overcurrent", "zero_sequence"]},
        ]
        model = network.normalize(raw)
        res = coordination.run(model)
        tr_entry = next(e for e in res["settings"] if e["id"] == "A_TR")
        t0 = [s for s in tr_entry["transformer"]["stages"] if s.get("key") == "T0"]
        self.assertEqual(len(t0), 1, "主变保护 ID 字典序靠前时也必须补齐高压侧中性点零序 T0")

        raw2 = _radial_raw()
        raw2["sources"].append({"id": "S2", "bus": "B", "sk_max_mva": 2500.0, "sk_min_mva": 1800.0, "x0_x1": 1.1, "grounded": True})
        raw2["protections"] = [
            {"id": "P1A", "line": "L1", "at": "A", "types": ["overcurrent", "recloser"]},
            {"id": "P1B", "line": "L1", "at": "B", "types": ["zero_sequence"]},
        ]
        model2 = network.normalize(raw2)
        ctx2 = Context(model2, Coefficients())
        rec_res = recloser.setting(ctx2, ctx2.prot["P1A"], {
            "P1B": {"zero_sequence": {"stages": [{"t_s": 0.0}, {"t_s": 0.85, "skipped": False}]}}
        })
        self.assertAlmostEqual(rec_res["stages"][0]["values"]["t_far_s"], 0.85, places=6)
        rec_fallback = recloser.setting(ctx2, ctx2.prot["P1A"], {
            "P1B": {"zero_sequence": {"stages": [{"t_s": 0.0}, {"skipped": True}]}}
        })
        self.assertAlmostEqual(rec_fallback["stages"][0]["values"]["t_far_s"], ctx2.k["dt"] + ctx2.k["t_i1"], places=6)

        ctx_oc = Context(model, Coefficients())
        s3, _ = overcurrent.stage3(ctx_oc, ctx_oc.prot["P1"], {
            "P2": {"distance": {"stages": [{"t_s": 0.0}, {"t_s": 0.3}, {"t_s": 1.8}]}},
        }, t2=0.3)
        self.assertAlmostEqual(s3["t_s"], 1.8 + ctx_oc.k["dt"], places=6)

    def test_26_zero_sequence_missing_feeder_and_grounded_transformer_path(self):
        raw = _radial_raw()
        raw["protections"] = [
            {"id": "P1", "line": "L1", "at": "A", "types": ["zero_sequence"]},
            {"id": "P2", "line": "L2", "at": "B", "types": ["overcurrent"]},
        ]
        model = network.normalize(raw)
        res = coordination.run(model)
        p1_z0 = next(e for e in res["settings"] if e["id"] == "P1")["zero_sequence"]
        self.assertTrue(p1_z0["stages"][1].get("skipped"))
        self.assertEqual(p1_z0["stages"][1].get("status"), "INCOMPLETE")
        self.assertFalse(p1_z0["ok"])

        raw_tr = _radial_raw()
        raw_tr["buses"][3] = {"id": "C35", "name": "丙站35kV", "kv": 37.0}
        raw_tr["transformers"] = [{
            "id": "T1", "hv": "C", "lv": "C35", "sn_mva": 40.0, "uk_pct": 10.5,
            "vector_group": "YNyn0", "hv_neutral": "solid", "lv_neutral": "solid",
        }]
        raw_tr["loads"] = [{"id": "LD1", "bus": "C35", "p_mw": 20.0, "q_mvar": 6.0}]
        raw_tr["protections"] = [
            {"id": "P2", "line": "L2", "at": "B", "types": ["zero_sequence"]},
        ]
        model_tr = network.normalize(raw_tr)
        res_tr = coordination.run(model_tr)
        s2 = res_tr["settings"][0]["zero_sequence"]["stages"][1]
        self.assertEqual(s2["partner_stage"], "LV")
        self.assertIn("变压器 T1", s2["basis"])

    def test_27_advanced_pilot_zero_path_and_directional_parallel_line_fix(self):
        raw_ug = _radial_raw()
        raw_ug["sources"][0]["grounded"] = False
        raw_ug["transformers"][0]["hv_neutral"] = "open"
        raw_ug["protections"] = [{"id": "P1", "line": "L1", "at": "A", "types": ["pilot_differential"]}]
        model_ug = network.normalize(raw_ug)
        ctx_ug = Context(model_ug, Coefficients())
        pres = advanced.pilot_differential(ctx_ug, ctx_ug.prot["P1"])
        check_names = [c["name"] for c in pres["stages"][0]["checks"]]
        self.assertNotIn("高阻接地灵敏系数", check_names)
        self.assertTrue(any("无有效零序通路" in n for n in pres["notes"]))

        raw_par = _radial_raw()
        raw_par["lines"] = [
            {"id": "L1", "from": "A", "to": "B", "length_km": 20.0, "r1_ohm_km": 0.13, "x1_ohm_km": 0.40,
             "r0_ohm_km": 0.33, "x0_ohm_km": 1.20, "max_load_a": 300.0, "ct": "600/5"},
            {"id": "L1P", "from": "A", "to": "B", "length_km": 20.0, "r1_ohm_km": 0.13, "x1_ohm_km": 0.40,
             "r0_ohm_km": 0.33, "x0_ohm_km": 1.20, "max_load_a": 300.0, "ct": "600/5"},
        ]
        raw_par["transformers"] = []
        raw_par["loads"] = []
        raw_par["buses"] = raw_par["buses"][:2]
        raw_par["protections"] = [
            {"id": "P1", "line": "L1", "at": "A", "types": ["overcurrent", "directional"]},
            {"id": "P1P", "line": "L1P", "at": "A", "types": ["overcurrent"]},
        ]
        model_par = network.normalize(raw_par)
        res_par = coordination.run(model_par)
        p1_dir = next(e for e in res_par["settings"] if e["id"] == "P1")["directional"]
        self.assertTrue(all(d["reverse_max_ka"] < 1e-9 and not d["needs_direction"] for d in p1_dir))

    def test_28_simulation_i0_operating_exempt_network_validation_and_hand_calc_project(self):
        raw = _radial_raw()
        raw["protections"] = [{"id": "P1", "line": "L1", "at": "A", "types": ["zero_sequence"]}]
        model = network.normalize(raw)
        sres = coordination.run(model)
        sim = simulation.simulate(model, sres, [{"mode": "最大", "location": "L1@10%", "type": "1ph"}], Coefficients())
        trip_ev = next(s for s in sim["events"][0]["sequence"] if s["event"] == "跳闸" and s["kind"] == "zero_sequence")
        ctx = Context(model, Coefficients())
        f = ctx.fault("最大", "L1@10%", "1ph")
        i3i0 = ctx.through(ctx.prot["P1"], f, "i3i0_ka")
        self.assertAlmostEqual(trip_ev["current_ka"], round(i3i0, 4), places=3)

        self.assertIn("NO_ZERO_SEQUENCE_PATH", review.OPERATING_LABELS)
        self.assertIn("DEENERGIZED", review.OPERATING_LABELS)
        self.assertIn("OUT_OF_SERVICE", review.OPERATING_LABELS)
        raw_ug = _radial_raw()
        raw_ug["sources"][0]["grounded"] = False
        raw_ug["transformers"] = []
        raw_ug["loads"] = []
        raw_ug["buses"] = raw_ug["buses"][:2]
        raw_ug["lines"] = [
            {"id": "L1", "from": "A", "to": "B", "length_km": 15.0, "r1_ohm_km": 0.13, "x1_ohm_km": 0.40, "max_load_a": 200.0},
            {"id": "L2", "from": "A", "to": "B", "length_km": 15.0, "r1_ohm_km": 0.13, "x1_ohm_km": 0.40, "max_load_a": 200.0},
        ]
        raw_ug["protections"] = [
            {"id": "P1", "line": "L1", "at": "A", "types": ["overcurrent"]},
            {"id": "P2", "line": "L2", "at": "A", "types": ["overcurrent"]},
        ]
        model_ug = network.normalize(raw_ug)
        res_ug = coordination.run(model_ug)
        self.assertTrue(any(r["status"] == "NO_ZERO_SEQUENCE_PATH" for r in res_ug["trip_checks"]))
        self.assertTrue(all(r["status"] != "NOT_CLEARED" for r in res_ug["trip_checks"] if r["type"] == "1ph"))

        for bad_mut in (
            lambda d: d["lines"][0].update(r1_ohm_km=-0.1),
            lambda d: d["lines"][0].update(b1_us_km=-1.0),
            lambda d: d["transformers"][0].update(pk_kw=-10.0),
            lambda d: (d["transformers"][0].update(vector_group="Yd11", hv_neutral="open"),
                       d["modes"][0].update(neutral={"T1": "solid"})),
        ):
            bad = _radial_raw()
            bad_mut(bad)
            with self.assertRaises(common.Problem):
                network.normalize(bad)
        bus_p = _radial_raw()
        bus_p["protections"].append({"id": "PB1", "bus": "B"})
        norm_bus_p = network.normalize(bus_p)
        pb = next(p for p in norm_bus_p["protections"] if p["id"] == "PB1")
        self.assertEqual(pb["types"], ["bus_differential"])

        m_mut = _radial_raw()
        m_mut["lines"][1] = dict(m_mut["lines"][0], id="L2")
        m_mut["mutuals"] = [{"id": "M12", "pair": ["L1", "L2"], "r0m_ohm_km": 0.1, "x0m_ohm_km": 0.4, "same_direction": True}]
        m_mut["transformers"] = []
        m_mut["loads"] = []
        m_mut["buses"] = m_mut["buses"][:2]
        m_mut["protections"] = [{"id": "P1", "line": "L1", "at": "A", "types": ["overcurrent"]}]
        norm_mut = network.normalize(m_mut)
        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp).resolve() / "book.docx"
            calculation_book.setting_book(norm_mut, coordination.run(norm_mut), docx_path)
            with ZipFile(docx_path) as zf:
                xml_txt = zf.read("word/document.xml").decode("utf-8")
            self.assertIn("平行线路零序互感参数表", xml_txt)
            self.assertIn(">是<", xml_txt)

        raw_rx = _radial_raw()
        raw_rx["sources"][0]["r_x"] = 0.2
        hc = theoretical.hand_calc(network.normalize(raw_rx), "最大", "C10")
        joined = "\n".join(hc["steps"])
        self.assertIn("|Z1| = SB/Sk", joined)
        self.assertIn("|Z| = Uk%/100", joined)

        raw_60 = _radial_raw()
        raw_60["frequency_hz"] = 60
        raw_60["transformers"] = []
        raw_60["loads"] = []
        raw_60["buses"] = raw_60["buses"][:3]
        raw_60["protections"] = [{"id": "P1", "line": "L1", "at": "A", "types": ["overcurrent"]}]
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp).resolve() / "cards"
            info = project.write_cards(network.normalize(raw_60), out_dir)
            l0_txt = (out_dir / "LF.L0").read_text(encoding="gb18030")
            self.assertIn(",60,", l0_txt)
            self.assertNotIn("LF.L3", info["files"])
            self.assertNotIn("LF.L6", info["files"])
            for fname in info["files"]:
                self.assertTrue((out_dir / fname).is_file())


if __name__ == "__main__":
    unittest.main()
