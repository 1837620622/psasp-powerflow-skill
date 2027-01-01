"""Regression tests for v2.8.6 deep security, isolation and physics hardening."""
from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "psasp-powerflow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import auto_install  # noqa: E402
import collect_drawings  # noqa: E402
import package as pkg_tool  # noqa: E402
import windows_test  # noqa: E402
from pfkit import VERSION, audit, bridges, desktop, native, route, scratch, slg, workspace_mgr, xiidm  # noqa: E402
from pfkit.common import Problem, load  # noqa: E402
from pfkit.protection import context, transformer  # noqa: E402
from pfkit.verification import theoretical  # noqa: E402


class TestV286DeepHardening(unittest.TestCase):
    def test_01_sanitize_env_strips_secrets_and_python_hooks(self):
        raw = {
            "PATH": "C:\\Windows\\System32",
            "SYSTEMROOT": "C:\\Windows",
            "PSASP_WORKSPACE": "C:\\Work",
            "OPENAI_API_KEY": "sk-secret",
            "GITHUB_TOKEN": "ghp_secret",
            "AWS_SECRET_ACCESS_KEY": "xyz",
            "DB_PASSWORD": "pw",
            "USER_COOKIE": "sid=1",
            "AUTH_HEADER": "bearer",
            "CLOUD_CREDENTIAL": "cred",
            "PYTHONPATH": "C:\\evil",
            "PYTHONHOME": "C:\\evil",
            "PYTHONSTARTUP": "C:\\evil.py",
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "NORMAL_VAR": "ok",
        }
        clean = scratch._sanitize_env(raw)
        for keep in ("PATH", "SYSTEMROOT", "PSASP_WORKSPACE", "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE", "NORMAL_VAR"):
            self.assertIn(keep, clean)
        for drop in (
            "OPENAI_API_KEY", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "DB_PASSWORD",
            "USER_COOKIE", "AUTH_HEADER", "CLOUD_CREDENTIAL",
            "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP",
        ):
            self.assertNotIn(drop, clean)

    def test_02_run_staged_script_validates_args_and_isolates_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            workspace_mgr.stage_script(work, "probe", "ok.py", b"import sys\nprint('|'.join(sys.argv[1:]))\n")
            with self.assertRaises(Problem):
                workspace_mgr.run_staged_script(work, "probe", "ok.py", args=[123])  # type: ignore[list-item]
            with self.assertRaises(Problem):
                workspace_mgr.run_staged_script(work, "probe", "ok.py", args=["bad" + chr(0) + "arg"])
            calls = []
            real_run = workspace_mgr.subprocess.run

            def spy(cmd, *a, **kw):
                calls.append(cmd)
                return real_run(cmd, *a, **kw)

            with patch.object(workspace_mgr.subprocess, "run", side_effect=spy):
                res = workspace_mgr.run_staged_script(work, "probe", "ok.py", args=["hello"])
            self.assertTrue(res["ok"])
            self.assertEqual(calls[0][1:4], ["-E", "-s", "-B"])
            self.assertIn("hello", res["stdout"])

    def test_03_privacy_check_ooxml_vba_blocked_ext_pdf_and_utf16(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            # vbaProject.bin inside docx
            docx_vba = d / "macro.docx"
            with zipfile.ZipFile(docx_vba, "w") as zf:
                zf.writestr("word/document.xml", "<doc/>")
                zf.writestr("word/vbaProject.bin", b"macro")
            with self.assertRaises(Problem):
                workspace_mgr._privacy_check(docx_vba)

            # blocked .py inside xlsx
            xlsx_py = d / "embed.xlsx"
            with zipfile.ZipFile(xlsx_py, "w") as zf:
                zf.writestr("xl/workbook.xml", "<wb/>")
                zf.writestr("xl/scripts/helper.py", b"print(1)")
            with self.assertRaises(Problem):
                workspace_mgr._privacy_check(xlsx_py)

            # PDF plaintext secret/path scan
            pdf_bad = d / "leak.pdf"
            fake_alice = "C:" + "\\" + "Users" + "\\" + "Alice" + "\\" + "secret.txt"
            pdf_bad.write_bytes(f"%PDF-1.4\n{fake_alice}\n%%EOF".encode("ascii"))
            with self.assertRaises(Problem):
                workspace_mgr._privacy_check(pdf_bad)

            # UTF-16LE BOM path scan
            txt_u16 = d / "u16.txt"
            fake_bob = "C:" + "\\" + "Users" + "\\" + "Bob" + "\\" + "report.docx"
            txt_u16.write_bytes(fake_bob.encode("utf-16"))
            with self.assertRaises(Problem):
                workspace_mgr._privacy_check(txt_u16)

            # Clean UTF-16LE file passes
            txt_ok = d / "ok16.txt"
            txt_ok.write_bytes("正常中文内容".encode("utf-16"))
            workspace_mgr._privacy_check(txt_ok)

    def test_04_privacy_check_oversized_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "huge.txt"
            with p.open("wb") as fp:
                fp.truncate(65 * 1024 * 1024)
            with self.assertRaises(Problem):
                workspace_mgr._privacy_check(p)

    def test_05_bridges_run_rechecks_approval_input_hash_and_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "case.m"
            src.write_text("mpc.baseMVA = 100;\n", encoding="ascii")
            dest = root / "out"
            dest.mkdir()
            with self.assertRaises(Problem):
                bridges.run("matpower", src, dest, {}, approval={"input_hash": "0" * 64})

            fake_exe = root / "octave.exe"
            fake_root = root / "mp"
            (fake_root / "lib").mkdir(parents=True)
            fake_exe.write_bytes(b"exe")
            (fake_root / "lib" / "runpf.m").write_text("function r = runpf()\n", encoding="ascii")
            with patch.object(bridges, "_installation", return_value=(fake_exe, fake_root)):
                with self.assertRaises(Problem):
                    bridges._matpower(
                        {"baseMVA": 100},
                        root / "job",
                        dest / "sub" / "run",
                        10,
                        expected_install={
                            "runtime": {"path": str(fake_exe), "sha256": "0" * 64},
                            "root": str(fake_root),
                            "runpf": hashlib.sha256((fake_root / "lib" / "runpf.m").read_bytes()).hexdigest(),
                        },
                    )

    def test_06_windows_test_confirm_does_not_implicitly_load_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            job = work / "job"
            job.mkdir()
            (work / "profile.json").write_text("{}", encoding="utf-8")
            with patch.object(windows_test, "get_case", return_value=job), \
                 patch.object(windows_test, "installation", return_value={"gui": "", "gui_version": "n/a", "engine": str(work / "eng.exe"), "engine_version": "1.0"}), \
                 patch.object(windows_test.binding, "restore"), \
                 patch.object(windows_test.binding, "encode", return_value={"engine": {"path": str(work.parent / "eng.exe"), "sha256": "a" * 64}}), \
                 patch.object(windows_test.binding, "activate"), \
                 patch.object(windows_test, "_authorization", return_value=lambda *_: None) as mock_auth, \
                 patch.object(windows_test.field, "execute"), \
                 patch.object(windows_test.os, "startfile", create=True), \
                 patch.object(windows_test.sys, "platform", "win32"), \
                 patch.object(windows_test.sys, "argv", ["windows_test.py", "job", "--root", str(work), "--confirm", "--no-capture"]):
                windows_test.main()
            self.assertIsNone(mock_auth.call_args.args[2])

    def test_07_desktop_consume_token_prevents_replay(self):
        desktop._CONSUMED_TOKENS.clear()
        state = {"token": f"abc123-{time.time_ns()}"}
        tok = desktop._token(state, int(time.time()))
        desktop._verify_token(state, tok)
        desktop._consume_token(tok)
        with self.assertRaises(Problem):
            desktop._consume_token(tok)
        desktop._CONSUMED_TOKENS.clear()

    def test_08_route_capture_export_uses_physical_and_detects_parent_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "line.png"
            target.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + b"\x00" * 10 + b"IEND\x00\x00\x00\x00")
            dest = root / "dest"
            dest.mkdir()
            calls = []
            real_phys = route._physical

            def spy(p):
                calls.append(p)
                return real_phys(p)

            with patch.object(route, "_physical", side_effect=spy), \
                 patch.object(route.deliver, "_check_content") if hasattr(route, "deliver") else patch("pfkit.deliver._check_content"):
                res = route.capture_export(target, dest, time.time_ns(), 5)
            self.assertEqual(res["source"], "observed-export")
            self.assertIn(target.parent, calls)
            self.assertIn(target, calls)

    def test_09_collect_drawings_validates_trim_margin_and_glob_oserror(self):
        args = SimpleNamespace(timeout=10, drawings="flow", format="emf", trim_margin=201)
        with self.assertRaises(Problem):
            collect_drawings.choose(args, quiet=True)
        args.trim_margin = -1
        with self.assertRaises(Problem):
            collect_drawings.choose(args, quiet=True)
        # announce survives OSError from glob
        import threading
        stop = threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch.object(Path, "glob", side_effect=OSError("perm denied")):
                t = threading.Thread(target=collect_drawings.announce, args=(stop, folder, ["a.emf"], 5, True))
                t.start()
                time.sleep(0.08)
                stop.set()
                t.join(timeout=2)
            self.assertFalse(t.is_alive())

    def test_10_package_private_regex_catches_api_keys_without_false_positive_home(self):
        for secret in (
            b"sk-" + b"a" * 28,
            b"AIza" + b"B" * 35,
            b"AKIA" + b"1" * 16,
        ):
            self.assertIsNotNone(pkg_tool.PRIVATE.search(secret))
        # /home/lin/ used in docs must remain permitted
        self.assertIsNone(pkg_tool.PRIVATE.search(b"/home/lin/work/case"))

    def test_11_auto_install_version_and_expanduser(self):
        self.assertEqual(auto_install.VERSION, VERSION)
        with tempfile.TemporaryDirectory() as tmp:
            install_root = Path(tmp) / "releases"
            with patch.dict(os.environ, {"PSASP_WORKSPACE": "~/psasp-custom-work"}):
                with patch.object(Path, "home", return_value=Path(tmp) / "home"):
                    files = {"a.txt": b"hi"}
                    folder = auto_install.stage(install_root, files, "2.8.6")
                    self.assertTrue(folder.is_dir())

    def test_12_theoretical_path_detects_parallel_lines_and_guards_zero_z(self):
        model = load(ROOT / "skills" / "psasp-powerflow" / "assets" / "options" / "grid-example.json")
        # 平行双回构造两节点双边，应识别为环网而非辐射单链
        par = {
            "name": "parallel-test",
            "base_mva": 100.0,
            "buses": [
                {"id": "B1", "name": "B1", "kv": 110.0},
                {"id": "B2", "name": "B2", "kv": 110.0},
            ],
            "sources": [{"id": "S1", "bus": "B1", "sk_max_mva": 1000.0, "sk_min_mva": 800.0, "r_x": 0.0, "x0_max_pu": 0.1, "x0_min_pu": 0.1}],
            "generators": [],
            "loads": [],
            "lines": [
                {"id": "L1", "from": "B1", "to": "B2", "length_km": 10.0, "r1_ohm": 1.0, "x1_ohm": 4.0, "r0_ohm": 2.0, "x0_ohm": 12.0},
                {"id": "L2", "from": "B1", "to": "B2", "length_km": 10.0, "r1_ohm": 1.0, "x1_ohm": 4.0, "r0_ohm": 2.0, "x0_ohm": 12.0},
            ],
            "transformers": [],
            "modes": [{"name": "max", "kind": "max", "source_level": "max", "out": []}],
        }
        found, reason = theoretical._path(par, par["modes"][0], "B2")
        self.assertIsNone(found)
        self.assertIn("环网", reason)

        # Zero impedance guard in hand_calc
        class FakeNet:
            index = {"B1": 0}
            buses = {"B1": {"kv": 110.0}}

            def zz(self, seq, _a, _b):
                return 0j if seq == 1 else 0.1j

        class FakeStudy:
            def __init__(self, *_a, **_kw):
                pass

            def mode(self, name):
                return model["modes"][0]

            def network(self, _name):
                return FakeNet(), {}

        with patch.object(theoretical, "Study", FakeStudy):
            with self.assertRaises(Problem):
                theoretical.hand_calc(model, model["modes"][0]["name"], "B1")

    def test_13_transformer_3w_skips_deenergized_winding(self):
        recorded_elements = []

        class FakeCtx:
            def __init__(self):
                self.k = {
                    "idiff_min_ie": 0.5, "idiff_slope": 0.5, "idiff_fast_ie": 5.0,
                    "inrush_2nd": 0.15, "dt": 0.5, "krel_tbak": 1.2, "kre": 0.85,
                    "u_low_pu": 0.7, "u2_pu": 0.08, "krel_0_2": 1.2,
                }
                self.k = type("K", (dict,), {"required": lambda _s, _n: 1.5})(self.k)
                self.buses = {"H": {"un_kv": 220.0}, "M": {"un_kv": 110.0}, "L": {"un_kv": 35.0}}
                self.transformers = {
                    "T1": {
                        "id": "T1", "hv": "H", "mv": "M", "lv": "L",
                        "hv_winding": "D", "hv_neutral": "open", "sn_mva": 120.0,
                        "windings": {"H": "T1-H", "M": "T1-M", "L": "T1-L"},
                    }
                }
                self.model = {"protections": []}

            def i_rated(self, _tr, side):
                return {"hv": 0.315, "mv": 0.63, "lv": 1.98}[side]

            def far_buses(self, tr):
                return [tr["mv"], tr["lv"]]

            def tr_side(self, _tr, _r, _side="hv"):
                return 0.0

            def downstream(self, _p):
                return []

            def extreme(self, _measure, locs, types, mode_kind="max", elements=(), **_kw):
                recorded_elements.append((list(locs), list(elements)))
                if locs == ["L"]:
                    raise context.NoAvailableFault("低压侧停运")
                val = 1.8 if mode_kind == "min" else 4.5
                return val, {"mode": mode_kind, "location": locs[0], "type": types[0]}

        res = transformer.setting(FakeCtx(), {"id": "PT1", "transformer": "T1"}, {})
        self.assertEqual(res["stages"][0]["where"]["location"], "M")
        self.assertEqual(res["stages"][0]["where_3ph"]["location"], "M")
        self.assertIn((["M"], ["T1-H", "T1-M"]), recorded_elements)
        self.assertIn((["L"], ["T1-H", "T1-L"]), recorded_elements)

    def test_14_slg_liang_barsky_and_vertical_bus_bounds(self):
        # Diagonal segment passing strictly outside the rect corner despite bbox overlap
        rect = (10.0, 10.0, 20.0, 20.0)
        self.assertFalse(slg._seg_hits_rect((0, 0), (30, 5), rect, pad=0.0))
        self.assertTrue(slg._seg_hits_rect((0, 0), (30, 30), rect, pad=0.0))

        # Vertical bus bounds should expand in Y, not X
        doc = {
            "elements": [{
                "kind": "bus", "name": "B1", "x": 100, "y": 200,
                "width": 80, "direction": 1, "labels": [],
            }],
            "wires": [],
            "font": {"size": 12, "style": 0, "name": "宋体", "editable": True},
        }
        sc = slg._score(doc)
        self.assertEqual(sc["bounds"], {"min_x": 100, "max_x": 100, "min_y": 160, "max_y": 240})

    def test_15_xiidm_filters_unused_internal_star_bus(self):
        model = {
            "name": "internal-filter",
            "base_mva": 100.0,
            "buses": [
                {"id": "B1", "name": "B1", "kv": 110.0},
                {"id": "B2", "name": "B2", "kv": 110.0},
                {"id": "STAR_OFF", "name": "STAR", "kv": 110.0, "internal": True},
            ],
            "sources": [{"id": "S1", "bus": "B1", "sk_max_mva": 1000.0, "sk_min_mva": 800.0}],
            "generators": [],
            "loads": [{"id": "LD1", "bus": "B2", "p_mw": 10.0, "q_mvar": 2.0}],
            "lines": [{"id": "L1", "from": "B1", "to": "B2", "length_km": 10.0, "r1_ohm": 1.0, "x1_ohm": 4.0, "r0_ohm": 2.0, "x0_ohm": 12.0}],
            "transformers": [],
            "modes": [{"name": "normal", "kind": "max", "source_level": "max", "out": []}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            mpath = Path(tmp) / "grid.json"
            out = Path(tmp) / "out"
            import json
            mpath.write_text(json.dumps(model), encoding="utf-8")
            with patch("pfkit.modeling.network.load_model", return_value=model), \
                 patch("pfkit.modeling.topology.check_model", return_value={"ok": True, "errors": []}):
                info = xiidm.from_grid_model(mpath, out, {"validate_load": False})
            self.assertEqual(info["counts"]["buses"], 2)
            xml_text = (out / "network.xiidm").read_text(encoding="utf-8")
            self.assertNotIn("STAR_OFF", xml_text)

    def test_16_audit_database_maps_non_basekv_nan_to_none_and_rejects_inf(self):
        schema = {
            "cdb_bus": {
                "bytes": 24,
                "fields": {
                    "Bus_Name": [1, "str", 7],
                    "Base_kV": [8, "float", 8],
                    "Vmax": [16, "float", 8],
                },
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "db"
            dest = Path(tmp) / "out"
            db.mkdir()
            dest.mkdir()
            row = bytearray(24)
            row[0] = 1
            row[1:5] = b"BUS1"
            row[8:16] = struct.pack("<d", 110.0)
            row[16:24] = struct.pack("<d", math.nan)
            (db / "cdb_bus.MYD").write_bytes(bytes(row))
            with patch.object(audit, "load", return_value=schema):
                res = audit.database(db, dest)
            self.assertEqual(res["counts"]["cdb_bus"]["rows"], 1)
            self.assertIn("BUS1,110.0,", (dest / "cdb_bus.csv").read_text(encoding="utf-8"))

            # Inf must still fail
            row[16:24] = struct.pack("<d", math.inf)
            (db / "cdb_bus.MYD").write_bytes(bytes(row))
            with patch.object(audit, "load", return_value=schema):
                with self.assertRaises(Problem):
                    audit.database(db, dest / "bad")

    def test_17_native_topology_supports_deleted_null_slots_in_count_and_lp1(self):
        data = {
            "LF.L0": b"3,1,0\n100,0,0,1e-4\n1,'NULLSLOT'\n",
            "LF.L1": b"'B1',220.0\n'NULL2',0.0\n'B3',220.0\n",
            "LF.L2": b"1,1,3,1,0.01,0.05,0.0\n",
            "LF.L3": b"",
            "LF.LP1": b"1,1.02,0.0\n2,0.0,0.0\n3,1.01,-1.5\n",
        }
        info = native._header(data)
        nodes, elements, deleted = native._topology_with_deleted(data, info)
        self.assertEqual(sorted(nodes), [1, 3])
        self.assertEqual(deleted, {2})
        # Backward compatible 2-tuple signature preserved
        n2, e2 = native._topology(data, info)
        self.assertEqual(sorted(n2), [1, 3])
        self.assertEqual(set(e2), {2, 3})
        volts = native._voltage_rows(data, nodes, False, deleted)
        self.assertEqual(sorted(volts), [1, 3])


if __name__ == "__main__":
    unittest.main()
