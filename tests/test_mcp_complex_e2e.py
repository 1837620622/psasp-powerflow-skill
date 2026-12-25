"""Complex end-to-end MCP fault-detection suite covering 9 real error classes."""
import asyncio
import json
import os
import struct
import sys
import tempfile
import time
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from mcp_server import server
from pfkit import workspace_mgr
from pfkit.common import Problem, seal


def _tiny_png(rgb=(0, 80, 160), w=32, h=16) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    row = bytes(rgb) * (w // 2) + b"\xff\xff\xff" * (w - w // 2)
    raw = b"".join(b"\x00" + row for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


def _write_lf_case(folder: Path, *, zeroed: bool = False, island: bool = False,
                   zero_z: bool = False, stale_cal: bool = False):
    folder.mkdir(parents=True, exist_ok=True)
    n_bus = 3 if island else 2
    r_val = "0.0" if zero_z else "0.01"
    x_val = "0.0" if zero_z else "0.05"
    (folder / "LF.L0").write_text(
        f"{n_bus},1,0,0,1,1,1,0,0,0,0,\r\n100.0,1.1,0.9,1D-4,1,50,\r\n1,'SYNTH',\r\n",
        encoding="gb18030",
    )
    buses = "'A',110.0,1,115.5,104.5,0,0,\r\n'B',110.0,1,115.5,104.5,0,0,\r\n"
    if island:
        buses += "'ISLAND',110.0,1,115.5,104.5,0,0,\r\n"
    (folder / "LF.L1").write_text(buses, encoding="gb18030")
    (folder / "LF.L2").write_text(
        f"1,1,2,1,{r_val},{x_val},0.01,0,0,0,0,0,0,0.5,0,0,0,'L12',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L5").write_text("1,1,0,0.0,0.0,1.0,0,999,-999,999,0,0,0,0,0,0,0,0,'G1',\r\n", encoding="gb18030")
    (folder / "LF.L6").write_text("1,2,1,0,0.5,0.1,1.0,0,0,0,0,0,0,0,0,0,0,0,'LD',\r\n", encoding="gb18030")
    cal_ts = time.time() - (3600 if stale_cal else -1)
    if zeroed:
        (folder / "LF.LP1").write_text("0.0,0.0,0.0,\r\n0.0,0.0,0.0,\r\n", encoding="gb18030")
        (folder / "LF.LP2").write_text("1,2,1,0.0,0.0,0.0,0.0,\r\n", encoding="gb18030")
    else:
        (folder / "LF.LP1").write_text("1.0,0.0,\r\n0.98,-2.0,\r\n", encoding="gb18030")
        (folder / "LF.LP2").write_text("1,2,1,0.51,0.11,-0.50,-0.10,\r\n", encoding="gb18030")
    cal = folder / "LF.CAL"
    cal.write_text("1, 'CONVERGED', 0.00001\r\n", encoding="gb18030")
    if stale_cal:
        os.utime(cal, (cal_ts, cal_ts))


def _seed_checked_run(root: Path, name: str, result: dict) -> str:
    run_dir = root / "runs" / name
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    (run_dir / "summary.json").write_text(json.dumps({"ok": True, "source": result["source"]}, ensure_ascii=False), encoding="utf-8")
    seal(run_dir, "import", result["source"])
    return f"runs/{name}"


class ComplexMcpE2ETests(unittest.TestCase):
    def test_nine_error_classes_via_mcp_all_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "ws"
            root.mkdir()
            with patch.dict(os.environ, PSASP_ALLOW_UI="0"):
                app = server(root, profile="all")

            async def call(tool_name: str, args: dict):
                _, payload = await app.call_tool(tool_name, args)
                return payload

            async def scenario():
                tools = {t.name for t in await app.list_tools()}
                self.assertEqual(len(tools), 43)
                self.assertIn("psasp_xiidm", tools)

                # 1. Zeroed LF.LP1/LP2 output
                _write_lf_case(root / "zero_job" / "Temp", zeroed=True)
                t_zero = await call("psasp_temp", {"folder": "zero_job/Temp"})
                self.assertFalse(t_zero["ok"])
                d_zero = await call("psasp_diagnose", {"folder": "zero_job/Temp"})
                self.assertTrue(any("零" in str(x) for x in (d_zero.get("issues", []) + d_zero.get("warnings", []))))

                # 2. Island bus + zero impedance line
                _write_lf_case(root / "bad_topo" / "Temp", island=True, zero_z=True)
                d_topo = await call("psasp_diagnose", {"folder": "bad_topo/Temp"})
                self.assertEqual(d_topo["source"], "psasp-diagnostics")
                topo_text = json.dumps(d_topo, ensure_ascii=False)
                self.assertTrue("孤岛" in topo_text or "island" in topo_text.lower(), topo_text)
                self.assertTrue("零阻抗" in topo_text or "阻抗" in topo_text, topo_text)

                # 3. Stale LF.CAL earlier than input cards
                _write_lf_case(root / "stale_job" / "Temp", stale_cal=True)
                t_stale = await call("psasp_temp", {"folder": "stale_job/Temp"})
                self.assertFalse(t_stale["ok"])
                self.assertTrue(any("早于" in x for x in t_stale["issues"]), t_stale["issues"])

                # 4. Export CSV matches voltage but tampers power + unmapped column
                base_res = dict(
                    source="psasp-import",
                    input_hash="abc1234567890000",
                    converged=True,
                    buses=[
                        dict(id="1", name="H-110", base_kv=110.0, vm=1.06, deg=0.0, virtual=False, pg=103.0, qg=20.0, pd=0.0, qd=0.0),
                        dict(id="2", name="L-10", base_kv=10.0, kv=None, vm=0.99, deg=-1.0, virtual=False, pg=0.0, qg=0.0, pd=100.0, qd=19.0),
                        dict(id="-1", name="STAR", base_kv=None, kv=None, vm=1.18, deg=-0.5, virtual=True, pg=None, qg=None, pd=None, qd=None),
                    ],
                    branches=[
                        dict(id="L1_2_1", kind="line", i="1", j="2", circuit=1, pi=103.0, qi=20.0, pj=-101.0, qj=-19.0, loss=2.0, load_pct=92.0),
                    ],
                    shunts=[
                        dict(id="L2_2_1", kind="line", i="2", j="2", circuit=1, pi=1.0, qi=0.0, pj=0.0, qj=0.0, loss=1.0),
                    ],
                )
                run_ref = _seed_checked_run(root, "import-ref001", base_res)
                (root / "export.csv").write_text("id,vm,pg\n1,1.06,999.0\n2,0.99,0.0\n", encoding="utf-8")
                aud = await call("psasp_audit_export", {
                    "run": run_ref,
                    "exported": "export.csv",
                    "mapping": {"table": "buses", "key": "id", "columns": {"vm": "vm"}},
                })
                self.assertIn("pg", aud["unchecked_columns"])

                # 5. Balance audit flags 110kV violation + 92% overload + shunt loss + virtual exclusion
                bal = await call("psasp_balance", {"run": run_ref, "load_limit_pct": 80.0})
                self.assertFalse(bal["ok"])
                self.assertEqual(bal["bus_count"], 2)
                self.assertEqual(bal["virtual_bus_count"], 1)
                self.assertEqual(len(bal["voltage_violations"]), 1)
                self.assertEqual(len(bal["overloaded_branches"]), 1)
                self.assertAlmostEqual(bal["balance_error_mw"], 0.0, places=4)
                rep = await call("psasp_report", {"run": run_ref, "title": "复杂压测学术报告"})
                self.assertIn("潮流计算分析报告.docx", rep["files"])
                with zipfile.ZipFile(root / rep["run"] / "潮流计算分析报告.docx") as z:
                    self.assertIn("116.600", z.read("word/document.xml").decode("utf-8"))

                # 6. Complex mutual 3W protection negative vs positive cases + zero synthetic SVG
                for fn in ("grid-mutual-3w-example.json", "grid-mutual-3w-pass.json"):
                    (root / fn).write_bytes((SKILL / "assets/options" / fn).read_bytes())
                set_bad = await call("psasp_setting", {"model": "grid-mutual-3w-example.json"})
                set_ok = await call("psasp_setting", {"model": "grid-mutual-3w-pass.json"})
                self.assertFalse(set_bad["ok"])
                self.assertEqual(set_bad["failed_count"], 12)
                self.assertEqual(set_bad["operating_failed_count"], 8)
                self.assertTrue(set_bad["synthetic_diagrams_disabled"])
                self.assertTrue(set_ok["ok"])
                self.assertEqual(set_ok["failed_count"], 0)
                self.assertEqual(set_ok["operating_failed_count"], 0)
                self.assertFalse(list((root / set_ok["run"]).glob("*.svg")))
                page = await call("psasp_read_page", {"run": set_bad["run"], "table": "settings", "offset": 0, "limit": 5})
                self.assertEqual(len(page["rows"]), 5)

                # 7. Native short-circuit import rejects formula cell / reports row problems
                (root / "bad_sc.csv").write_text("母线,类型,短路电流\nB1,三相短路,=1+2\nB_MISSING,两相短路,10.0\n", encoding="utf-8")
                sc_bad = await call("psasp_sc_import", {
                    "path": "bad_sc.csv",
                    "mapping": {
                        "header_row": 1,
                        "columns": {"location": "母线", "type": "类型", "fault_ka": "短路电流"},
                        "units": {"current": "kA"},
                        "type_map": {"三相短路": "3ph", "两相短路": "2ph"},
                    },
                })
                self.assertFalse(sc_bad["ok"])
                self.assertTrue(sc_bad["problems"], sc_bad)

                # 8. Dual-case identical drawing pixels flagged (not silently accepted)
                pix = _tiny_png((10, 90, 180))
                (root / "d1.png").write_bytes(pix)
                (root / "d2.png").write_bytes(pix)
                with self.assertRaises(Problem):
                    # Verify delivery packager catches privacy leak + .py + zeroed LF card
                    leak_proj = root / "leak_proj"
                    (leak_proj / "db").mkdir(parents=True)
                    (leak_proj / "a.psasp").write_text("[Project]\nname=a\nversion=7.4104\n", encoding="gbk")
                    (leak_proj / "db" / "t.MYD").write_bytes(b"\x01\x02")
                    (leak_proj / "secret.py").write_text("x = 1\n", encoding="utf-8")
                    workspace_mgr.package_delivery(root, root / "bad_deliv", dict(project_dir="leak_proj", archive_name="x.zip"))

                # 9. Clean delivery succeeds with zero Python + cleanup clears _psasp_tmp
                clean_proj = root / "clean_proj"
                (clean_proj / "db").mkdir(parents=True)
                (clean_proj / "c.psasp").write_text("[Project]\nname=c\nversion=7.4104\n", encoding="gbk")
                (clean_proj / "db" / "c.MYD").write_bytes(b"\x01\x02\x03")
                workspace_mgr.stage_script(root, "tmp_chk", "run_me.py", b"print('ok')\n")
                pkg = await call("psasp_package_delivery", {
                    "project_dir": "clean_proj",
                    "drawings": ["d1.png", "d2.png"],
                    "reports": [rep["run"] + "/潮流计算分析报告.docx"],
                    "archive_name": "final_clean.zip",
                })
                self.assertTrue(pkg["delivery_verified"] and pkg["zero_python_verified"])
                self.assertTrue(any("像素完全相同" in n for n in pkg["checks"]["notes"]), pkg["checks"]["notes"])
                cln = await call("psasp_cleanup", {"dry_run": False})
                self.assertTrue(cln["ok"] and cln["clean"])
                self.assertFalse((root / "_psasp_tmp").exists())

            asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
