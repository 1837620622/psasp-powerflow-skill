"""Check CLI and stdio MCP. Opt in separately for PSASP desktop or licensed native tests."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SCRIPTS = Path(__file__).resolve().parent / "skills" / "psasp-powerflow" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from pfkit import VERSION
from pfkit.common import check, inside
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


def _stage_example(svc, folder, name, record):
    source = SCRIPTS.parent / "assets/options" / name
    check(source.resolve(strict=True) == source and source.is_file(), "自检示例必须是包内文件")
    contents = source.read_bytes()
    relative = (folder / name).relative_to(svc.root).as_posix()
    with inside(svc.root, relative, existing=False).open("xb") as output:
        output.write(contents)

    def run_example(label, command, **kwargs):
        check(svc.resolve(relative).read_bytes() == contents, "自检示例文件发生变化")
        return record(label, command, relative, **kwargs)

    return run_example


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
        # Stage only packaged inputs. Keep the sealed runs outside the temporary directory.
        with TemporaryDirectory(dir=svc.resolve("."), prefix="protection-smoke-") as folder:
            radial = _stage_example(svc, Path(folder), "grid-example.json", record)
            model = radial("model", "model", options={"write_cards": True})
            check(model["ok"] and model["psasp_cards"]["lf_header"]["bus_count"] == 6, "示例模型检查未通过")
            sc = radial("shortcircuit", "shortcircuit", options={"positions": [50], "voltages": False})
            check(sc["fault_count"] > 0, "示例短路计算没有结果")
            setting = radial("setting", "setting")
            missing = [name for name in setting["files"] if not (svc.resolve(setting["run"]) / name).is_file()]
            check(not missing and setting["setting_rows"], f"整定交付文件缺失 {missing}")
            sim = radial("simulate", "simulate", options={"events": [{"location": "L1@50%", "type": "3ph"}]})
            check(sim["ok"], "示例保护动作仿真无选择性")
            report["protection_files"] = len(setting["files"])

            mutual = _stage_example(svc, Path(folder), "grid-mutual-3w-example.json", record)
            model2 = mutual("model_mutual_3w", "model", options={"write_cards": True})
            check(model2["ok"] and model2["counts"]["mutuals"] == 1 and model2["counts"]["transformers3"] == 1,
                  "互感与三绕组示例模型检查未通过")
            setting2 = mutual("setting_mutual_3w", "setting")
            check(setting2["cut_points"] and setting2["setting_rows"], "双回线示例未打开配合环路或没有定值")
            # A working verification pipeline may correctly reject a setting.
            report["protection_review"] = [
                dict(example=name, setting_ok=data["ok"], failed=data["failed_count"],
                     findings=data["finding_count"], duplicates=data["duplicate_count"],
                     skipped_stages=len(data["skipped_stages"]), cut_points=len(data["cut_points"]))
                for name, data in (("grid-example", setting), ("grid-mutual-3w-example", setting2))
            ]
            sim2 = mutual("simulate_mutual_3w", "simulate",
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
