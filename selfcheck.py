"""Check CLI and stdio MCP. Opt in separately for PSASP desktop or licensed native tests."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SCRIPTS = Path(__file__).resolve().parent / "skills" / "psasp-powerflow" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from pfkit import VERSION
from pfkit.common import check
from pfkit.service import ACTIONS, Service


async def smoke(root):
    settings = StdioServerParameters(
        command=sys.executable,
        args=[str(SCRIPTS / "mcp_server.py"), "--root", str(root)],
        env={k: v for k, v in os.environ.items() if k.startswith("PSASP_")} | {"PYTHONUTF8": "1", "PSASP_MCP_PROFILE": "inspect", "PSASP_ALLOW_UI": "0"})
    async with stdio_client(settings) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            check(len(names) == 11 and "psasp_native" not in names and "psasp_read_page" in names and "psasp_demo" not in names,
                  "MCP tool inventory differs")
            guide = await client.read_resource("psasp://guide/sop")
            check("PSASP" in guide.contents[0].text, "MCP guide not found")
            result = await client.call_tool("psasp_doctor", {})
            check(not result.isError and result.structuredContent["version"] == VERSION,
                  "MCP did not return the same version")
            check((await client.call_tool("psasp_scan", {"folder": "../"})).isError,
                  "MCP allowed an out-of-root request")
            return len(names)


def run(args, report):
    svc = Service(args.root)
    process = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "pf.py"), "doctor",
                              "--root", str(svc.root)], check=True, stdout=subprocess.PIPE, timeout=45)
    cli = json.loads(process.stdout)
    check(cli["version"] == VERSION and tuple(cli["actions"]) == ACTIONS and not cli["python_solver"],
          "CLI version or command inventory differs")
    report.update(cli=len(ACTIONS), mcp=asyncio.run(asyncio.wait_for(smoke(svc.root), 90)),
                  capabilities=cli["capabilities"])
    def record(label, *params, **kwargs):
        data = svc.call(*params, **kwargs)
        report[label] = data["run"]
        check(svc.call("verify", data["run"])["ok"], f"Invalid manifest in {label}")
        return data
    if args.protection:
        # Synthetic example only: model check, short circuit and every setting deliverable.
        folder = svc.resolve(".") / "protection-smoke"
        folder.mkdir(exist_ok=True)
        target = folder / "grid-example.json"
        if not target.exists():
            target.write_bytes((SCRIPTS.parent / "assets/options/grid-example.json").read_bytes())
        model = record("model", "model", "protection-smoke/grid-example.json", options={"write_cards": True})
        check(model["ok"] and model["psasp_cards"]["lf_header"]["bus_count"] == 6, "示例模型检查未通过")
        sc = record("shortcircuit", "shortcircuit", "protection-smoke/grid-example.json",
                    options={"positions": [50], "voltages": False})
        check(sc["fault_count"] > 0, "示例短路计算没有结果")
        setting = record("setting", "setting", "protection-smoke/grid-example.json")
        missing = [name for name in setting["files"] if not (svc.resolve(setting["run"]) / name).is_file()]
        check(not missing and setting["setting_rows"], f"整定交付文件缺失 {missing}")
        sim = record("simulate", "simulate", "protection-smoke/grid-example.json",
                     options={"events": [{"location": "L1@50%", "type": "3ph"}]})
        check(sim["ok"], "示例保护动作仿真无选择性")
        report["protection_files"] = len(setting["files"])
        # Second example: parallel lines with zero-sequence mutual and a three-winding transformer.
        target = folder / "grid-mutual-3w-example.json"
        if not target.exists():
            target.write_bytes((SCRIPTS.parent / "assets/options/grid-mutual-3w-example.json").read_bytes())
        model2 = record("model_mutual_3w", "model", "protection-smoke/grid-mutual-3w-example.json",
                        options={"write_cards": True})
        check(model2["ok"] and model2["counts"]["mutuals"] == 1 and model2["counts"]["transformers3"] == 1,
              "互感与三绕组示例模型检查未通过")
        setting2 = record("setting_mutual_3w", "setting", "protection-smoke/grid-mutual-3w-example.json")
        check(setting2["cut_points"] and setting2["setting_rows"], "双回线示例未打开配合环路或没有定值")
        sim2 = record("simulate_mutual_3w", "simulate", "protection-smoke/grid-mutual-3w-example.json",
                      options={"events": [{"location": "L1@30%", "type": "2phg"}, {"location": "C10", "type": "3ph"}]})
        check(sim2["ok"], "双回线示例保护动作仿真无选择性")
    if args.capture:
        print("请在 5 秒内切回已核对的 PSASP 窗口。", file=sys.stderr, flush=True)
        time.sleep(5)
        record("capture", "capture")
    if args.live:
        check(args.confirm and args.profile, "--live 需要 --profile 及 --confirm")
        snap = record("snapshot", "snapshot", args.live)
        source = snap["run"] + "/Temp"
        reference = record("baseline", "import", source, profile=args.profile)
        current = record("native", "native", args.live, profile=args.profile, confirm=True)
        check(current["verified_simulation"] and current["converged"] and
              current["input_hash"] == reference["input_hash"] == snap["input_hash"],
              "原生计算与基准输入不一致")
        report["native_tested"] = True
        comparison = record("comparison", "diff", reference["run"], other=current["run"])
        report["changed"] = comparison["changed"]
        check(not comparison["changed"], "结果有差异，请核对 comparison 目录中的记录")
    report["ok"] = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.getenv("PSASP_WORKSPACE") or Path.home() / "PSASP-Work")
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--protection", action="store_true", help="run the synthetic protection-setting smoke test")
    parser.add_argument("--live", metavar="TEMP")
    parser.add_argument("--profile")
    parser.add_argument("--confirm", action="store_true")
    state = dict(version=VERSION, native_tested=False, ok=False)
    try:
        run(parser.parse_args(), state)
    except Exception as error:
        state["error"] = str(error) or type(error).__name__
    print(json.dumps(state, ensure_ascii=False, indent=2))
    sys.exit(0 if state["ok"] else 1)
