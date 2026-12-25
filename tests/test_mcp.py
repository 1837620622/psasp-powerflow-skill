"""Smoke tests against the running stdio server, with an isolated workspace."""
import asyncio
from datetime import datetime
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_native import _cards, _write

SKILL = Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow"


class MCPTests(unittest.TestCase):
    def test_stdio(self):
        asyncio.run(asyncio.wait_for(self.exercise(), timeout=150))

    async def exercise(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "local work"
            for index, name in enumerate(("最大", "最小")):
                folder = root / name
                folder.mkdir(parents=True)
                for card, data in _cards().items():
                    if index and card == "LF.L0":
                        data = data.replace("冬季,方式", "春季")
                    if index and card in ("LF.L6", "LF.LP6"):
                        data = data.replace(".50", ".30")
                    _write(folder, card, data)
            cfg = StdioServerParameters(
                command=sys.executable,
                args=[str(SKILL / "scripts" / "mcp_server.py"), "--root", str(root)],
                env={"PSASP_MCP_PROFILE": "all", "PSASP_ALLOW_UI": "0", "PYTHONUTF8": "1", "OPENBLAS_NUM_THREADS": "1",
                     "PSASP_UI_EXE": "", "PSASP_LF_EXE": "", "PSASP_SC_EXE": "",
                     "PATH": os.environ.get("PATH", "")})
            async with stdio_client(cfg) as streams:
                async with ClientSession(*streams) as client:
                    await client.initialize()
                    items = {tool.name: tool for tool in (await client.list_tools()).tools}
                    self.assertEqual(len(items), 43)
                    self.assertIsNotNone(items["psasp_doctor"].outputSchema)
                    self.assertTrue(items["psasp_native"].annotations.destructiveHint)
                    self.assertTrue(items["psasp_temp"].annotations.readOnlyHint)
                    guide = await client.read_resource("psasp://guide/sop")
                    self.assertIn("PSASP", guide.contents[0].text)
                    for key, phrase in [("field", "support.zip"), ("api", "psasp_compare"),
                                        ("powsybl", "OpenLoadFlow"), ("protection", "psasp_setting")]:
                        item = await client.read_resource("psasp://guide/" + key)
                        self.assertIn(phrase, item.contents[0].text)
                    self.assertIn("diagnose_export", {p.name for p in (await client.list_prompts()).prompts})
                    invoked = set()

                    async def invoke(name, **args):
                        invoked.add("psasp_" + name)
                        r = await client.call_tool("psasp_" + name, args)
                        self.assertFalse(r.isError, str(r.content)[:500])
                        return r.structuredContent or json.loads(r.content[0].text)

                    async def refuse(name, **args):
                        invoked.add("psasp_" + name)
                        r = await client.call_tool("psasp_" + name, args)
                        self.assertTrue(r.isError, f"{name}: {r.content}")
                    features = await invoke("doctor")
                    self.assertFalse(features["python_solver"])
                    self.assertTrue((await invoke("discover"))["read_only"])
                    self.assertIn("psasp_collect_drawings", items)
                    paired = await invoke("collect_drawings", max_temp="最大", min_temp="最小", check_only=True)
                    self.assertEqual([r["load_raw"] for r in paired["expected_cases"]], [.5, .3])
                    self.assertFalse(paired["producer_verified"])
                    self.assertFalse(paired["ready_for_delivery"])
                    self.assertTrue((await invoke("verify", run=paired["run"]))["ok"])
                    for folders in (("最小", "最大"), ("最大", "../最小"), ("最大", "最大")):
                        response = await client.call_tool("psasp_collect_drawings", {
                            "max_temp": folders[0], "min_temp": folders[1], "check_only": True})
                        self.assertTrue(response.isError)
                    self.assertNotIn("psasp_act", items)
                    self.assertTrue((await client.call_tool("psasp_fieldtest", {"folder": "."})).isError)
                    self.assertTrue((await client.call_tool("psasp_act", {"action": "click_at", "run": ".",
                        "options": {}, "fallback_reason": "dialog_only"})).isError)
                    self.assertFalse(features["native_tested"])
                    self.assertFalse({"psasp_demo", "psasp_study"} & set(items))
                    self.assertIn("batch", features["actions"])
                    self.assertTrue((await client.call_tool("psasp_scan", {"folder": "../"})).isError)
                    self.assertTrue((await client.call_tool("psasp_native", {
                        "folder": ".", "profile": "profile.json"})).isError)
                    self.assertTrue((await client.call_tool("psasp_figure", {"run": "."})).isError)
                    self.assertTrue((await client.call_tool("psasp_bridge", {"engine": "powsybl"})).isError)

                    # 全部已启用工具通过实际 stdio 调用。文件/独立计算用合成算例，
                    # 需要授权的软件操作验证其拒绝路径，避免启动用户机器上的求解器。
                    job = "最大"
                    self.assertTrue((await invoke("temp", folder=job))["ok"])
                    await invoke("diagnose", folder=job)
                    self.assertTrue((await invoke("detect", folder=job))["ok"])
                    await invoke("scan", folder=job)
                    await invoke("route", path=job, request="检查潮流收敛")
                    await invoke("encoding", path=f"{job}/LF.L1")
                    await invoke("snapshot", folder=job)

                    reference = dict(confirmed=True, base_mva=100, bus=dict(id=2, vm_pu=.998, angle_deg=-1.5),
                                     branch=dict(kind="line", i=1, j=2, circuit=1, pi_mw=51, qi_mvar=8,
                                                 pj_mw=-50, qj_mvar=-12))
                    draft = await invoke("calibrate", folder=job, reference=reference)
                    profile = draft["run"] + "/profile.json"
                    base = await invoke("import", folder=job, profile=profile)
                    run = base["run"]
                    self.assertAlmostEqual(base["summary"]["loss_mw"], 1)
                    page = await invoke("read_page", run=run, table="buses", limit=1)
                    self.assertEqual(len(page["rows"]), 1)
                    other = await invoke("import", folder=job, profile=profile)
                    self.assertEqual((await invoke("compare", left=run, right=other["run"]))["changed"], 0)
                    audit = await invoke("audit_export", run=run, exported=run + "/results.xlsx",
                                         mapping={"sheet": "Buses", "columns": {"vm": "vm"}})
                    self.assertEqual(audit["status"], "MATCH")
                    change = dict(file="LF.L6", row=1, field="pl", expected="0.50", value="0.45")
                    patch = await invoke("patch_copy", folder=job, patches=[change])
                    self.assertTrue((await invoke("restore", run=patch["run"]))["byte_identical"])
                    plan = await invoke("prepare", folder=job, options={"load_factors": [1.1], "n1": True})
                    self.assertFalse(plan["executed"])

                    schema = json.loads((SKILL / "assets/psasp-741-schema.json").read_text("utf-8"))
                    info = schema["cdb_bus"]
                    row = bytearray(info["bytes"])
                    row[0] = 1
                    offset, _, _ = info["fields"]["Bus_Name"]
                    row[offset:offset+1] = b"A"
                    offset, _, _ = info["fields"]["Base_kV"]
                    struct.pack_into("<d", row, offset, 110.0)
                    (root / "db").mkdir()
                    (root / "db/cdb_bus.MYD").write_bytes(row)
                    self.assertEqual((await invoke("database", folder="db"))["counts"]["cdb_bus"]["rows"], 1)
                    dynamic = root / "dynamic"
                    dynamic.mkdir()
                    clock = datetime.now().strftime("%Y%m%d,%H%M%S")
                    (dynamic / "sst.cal").write_text(f"1,\n{clock},\n2,1,0,0,0,0,0,0,0,\n3,0,\n")
                    (dynamic / "SST.EG1").write_text("1,.2,1,.3,\n2,-1D-2,1,.6,\n3,0,0,0,\n")
                    self.assertEqual((await invoke("dynamics", folder="dynamic"))["records"], 3)

                    (root / "grid.json").write_bytes((SKILL / "assets/options/grid-example.json").read_bytes())
                    self.assertTrue((await invoke("model", model="grid.json", options={"write_cards": True}))["ok"])
                    short = await invoke("short_circuit", model="grid.json", options={
                        "modes": ["最大运行方式"], "buses": ["B"], "types": ["3ph"]})
                    ka = short["faults"][0]["fault_ka"]
                    (root / "sc.csv").write_text(f"bus,type,ka\nB,3ph,{ka}\n", encoding="utf-8")
                    imp = await invoke("sc_import", path="sc.csv", mapping={
                        "columns": {"location": 0, "type": 1, "fault_ka": 2}, "units": {"current": "kA"}})
                    self.assertTrue((await invoke("sc_compare", theory_run=short["run"], native_run=imp["run"]))["ok"])
                    setting = await invoke("setting", model="grid.json")
                    self.assertTrue(setting["setting_rows"])
                    self.assertTrue((await invoke("simulate", model="grid.json",
                                                  events=[{"location": "L1@50%", "type": "3ph"}]))["ok"])

                    observed = asyncio.create_task(invoke("collect_export", path="test-export.png", timeout=8))
                    for _ in range(100):
                        if list((root / "runs").glob("export-*")):
                            break
                        await asyncio.sleep(.02)
                    from PIL import Image
                    with Image.new("RGB", (4, 4), "white") as image:
                        image.putpixel((1, 1), (0, 0, 0))
                        image.save(root / "test-export.png")
                    export = await observed
                    invoked.add("psasp_figure")
                    figure = await client.call_tool("psasp_figure", {"run": export["run"]})
                    self.assertFalse(figure.isError)
                    self.assertTrue(any(item.type == "image" for item in figure.content))

                    bal = await invoke("balance", run=base["run"])
                    self.assertIn("total_pg_mw", bal)
                    rep = await invoke("report", run=base["run"], title="MCP 学术测试报告")
                    self.assertEqual(set(rep["files"]),
                                     {"潮流计算分析报告.docx", "潮流计算汇总表.xlsx", "潮流计算三线表.tex"})
                    self.assertEqual(rep["latex_file"], "潮流计算三线表.tex")
                    (root / "sample-note.txt").write_text("clean mcp delivery\n", encoding="utf-8")
                    pkg = await invoke("package_delivery", reports=["sample-note.txt"], archive_name="mcp-clean.zip")
                    self.assertTrue(pkg["delivery_verified"] and pkg["zero_python_verified"])
                    cleaned = await invoke("cleanup", dry_run=True)
                    self.assertTrue(cleaned["ok"] and cleaned["dry_run"])
                    import importlib.util
                    spec = importlib.util.spec_from_file_location("test_slg", Path(__file__).with_name("test_slg.py"))
                    slg_mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(slg_mod)
                    (root / "sample.slg").write_bytes(slg_mod._synthetic_slg())
                    slg_info = await invoke("slg", path="sample.slg", action="inspect")
                    self.assertTrue(slg_info["roundtrip_exact"])
                    xiidm_out = await invoke("xiidm", path=job)
                    self.assertTrue(xiidm_out["ok"])
                    self.assertEqual(xiidm_out["xiidm_file"], "network.xiidm")

                    await refuse("native", folder=job, profile=profile)
                    await refuse("batch", folder=job, plan_run=plan["run"], plan_hash=plan["plan_hash"], profile=profile)
                    await refuse("bridge", engine="matpower", path=job)
                    await refuse("fieldtest", folder=job, capture=False)
                    await refuse("sc_native", folder=job)
                    await refuse("window", action="screenshot")
                    await refuse("menu", intent="图形导出")
                    await refuse("observe")
                    self.assertEqual(invoked, set(items), f"尚未调用的 MCP 工具：{set(items) - invoked}")
