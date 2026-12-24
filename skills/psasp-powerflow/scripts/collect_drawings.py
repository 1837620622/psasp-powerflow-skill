"""Receive original drawings saved by the operator. No GUI access or rendering."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import threading

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pfkit import deliver, native
from pfkit.common import Problem, check, inside, save, work_subdir_name, workspace_root
from pfkit.service import Service

DRAWINGS = {"electrical": "电气接线图", "geographic": "地理接线图", "flow": "潮流分布图"}
FORMATS = ("emf", "pdf", "svg", "png", "wmf", "bmp", "jpg", "jpeg", "tif", "tiff")


PAIR = ["最大负荷潮流分布图", "最小负荷潮流分布图"]


def inspect_pair(base, maximum, minimum):
    """只比较同一基准、同一接线、同一原始功率单位下的两套交流作业。"""
    check(maximum and minimum, "分别指定 --max-temp 和 --min-temp 对应的原生结果目录")
    cases, networks = [], []
    for label, folder in zip(PAIR, (maximum, minimum), strict=True):
        data, files = native._snapshot(inside(base, folder))
        raw = native._read_raw(data, files)
        case = raw["evidence"]["case"]
        check(case["case_name"], "请先核实两套 LF.L0 的作业名")
        nodes, _ = native._topology(data, case)
        indexed = {str(i): dict(pg=None, qg=None, pd=None, qd=None) for i in nodes}
        native._source_rows(data, indexed, 1)
        loads = [row["pd"] for row in indexed.values() if row["pd"] is not None]
        check(loads, "缺少 LF.LP6 实际负荷，无法检查工况顺序")
        branches = sorted((e["card"], e["i"], e["j"], e["circuit"]) for e in raw["branches"])
        networks.append((case["base_mva"], nodes, branches))
        cases.append(dict(drawing=label, name=case["case_name"], case_no=case["case_no"],
                          input_hash=raw["input_hash"], base_mva=case["base_mva"],
                          load_raw=sum(loads), last_iteration=raw["trace"][-1],
                          result_hashes={k: v["sha256"] for k, v in files.items() if k in native.RESULTS}))
    a, b = cases
    check(networks[0] == networks[1], "两套作业基准、母线或支路不同，请分别核实")
    check(a["input_hash"] != b["input_hash"], "两份作业输入指纹相同")
    check((a["case_no"], a["name"]) != (b["case_no"], b["name"]), "两份作业身份相同")
    check(a["load_raw"] > b["load_raw"], "最大负荷未高于最小负荷，请核对结果目录及功率单位")
    return cases


def drawings(value):
    if value.strip().casefold() in ("flow-pair", "双工况", "5"):
        return list(PAIR)
    tokens = re.split(r"[,，、\s]+", value.strip().casefold())
    if len(tokens) == 1 and tokens[0] in ("all", "4", "全部"):
        return list(DRAWINGS.values())
    known = dict(DRAWINGS)
    for i, label in enumerate(DRAWINGS.values(), 1):
        known[str(i)] = known[label] = label
    check(all(t in known for t in tokens), "图种请填 1、2、3 或 all，多选用逗号分开")
    selected = [known[t] for t in tokens]
    check(len(set(selected)) == len(selected), "图种重复，请每种只选一次")
    return selected


def extension(value):
    name = value.strip().lower().removeprefix(".")
    if name in {str(i) for i in range(1, len(FORMATS) + 1)}:
        return FORMATS[int(name) - 1]
    check(name in FORMATS, "请选择软件实际支持且在接收列表中的文件格式")
    return name


def prompt(label, parse):
    while True:
        answer = input(label + "，留空取消 > ").strip()
        if not answer:
            raise EOFError
        try:
            return parse(answer)
        except Problem as exc:
            print(exc)


def choose(args, quiet):
    check(1 <= args.timeout <= 3600, "等待时间须为 1 至 3600 秒")
    if quiet:
        check(args.drawings and args.format, "非交互模式请指定 --drawings 和 --format")
    if args.drawings is None:
        print("在软件里打开需要的图，先核对作业、工况和图层，等显示保存路径后再另存。")
        print("1 电气接线图    2 地理接线图    3 潮流分布图    4 全部    5 双工况潮流图（需两份结果目录）")
        selected = prompt("输入图种序号，多选如 1,3", drawings)
    else:
        selected = drawings(args.drawings)
    if args.format is None:
        print("下面是可接收的格式。请从软件实际能导出的格式中选一种，本轮各图使用同一格式。")
        print("   ".join(f"{i} {ext.upper()}" for i, ext in enumerate(FORMATS, 1)))
        ext = prompt("输入格式或序号", extension)
    else:
        ext = extension(args.format)
    if selected == PAIR:
        check(ext in ("bmp", "emf"), "双工况收图只接收原软件直接导出的 BMP 或 EMF")
    return [f"{label}.{ext}" for label in selected]


def announce(stop, folder, names, timeout, quiet):
    # collect creates exports/ only after checking all targets. The folder itself
    # belongs to this invocation, so a previous batch cannot signal readiness.
    while not stop.is_set():
        active = any(p.is_dir() and not p.is_symlink()
                     for p in (folder / "runs").glob("collect-*/exports"))
        if active:
            files = [str(folder / name) for name in names]
            if quiet:
                print(json.dumps(dict(event="ready", files=files, timeout=timeout),
                                 ensure_ascii=False), flush=True)
            else:
                print(f"收图已就绪，共等 {timeout} 秒。现在请在软件中按下面的完整路径逐张另存。")
                print(*files, sep="\n", flush=True)
                print("请保留原格式和文件名，别重复加后缀。全部收齐后会自动结束。", flush=True)
            return
        stop.wait(.025)


def copy_png(run, records, target):
    """仅做 BMP 到 PNG 的无损封装转换，保持接收原件和封存目录不变。"""
    from hashlib import sha256
    from io import BytesIO
    from PIL import Image

    target.mkdir(exist_ok=False)
    copies = []
    for row in records:
        source = inside(run, row["file"])
        check(source.suffix.lower() == ".bmp", "只允许转换收到的 BMP")
        stamp = deliver._stamp(deliver._physical(source))
        check(0 < stamp[2] <= deliver._LIMIT, "BMP 大小超出收图范围")
        blob = deliver._read(source, stamp)
        check(sha256(blob).hexdigest() == row["sha256"], "BMP 与收图摘要不一致")
        dest = target / (source.stem + ".png")
        with Image.open(BytesIO(blob), formats=["BMP"]) as image:
            expected = image.convert("RGBA")
            with dest.open("xb") as stream:
                expected.save(stream, format="PNG")
            png = dest.read_bytes()
            with Image.open(BytesIO(png), formats=["PNG"]) as actual:
                check(actual.size == expected.size and actual.mode == expected.mode
                      and actual.tobytes() == expected.tobytes(), "PNG 副本像素不一致")
            copies.append(dict(file=dest.name, original=row["file"], original_sha256=row["sha256"],
                               sha256=sha256(png).hexdigest(), width=image.width, height=image.height,
                               same_pixels=True))
    save(target / "copies.json", dict(copies=copies, producer_verified=False, ready_for_delivery=False))
    return copies


def collect(work, names, timeout, quiet, pair=None, png_copy=False):
    base = workspace_root(work)
    check(not Path.home().resolve().is_relative_to(base), "请使用独立的工作目录")
    folder = base / work_subdir_name("收图")
    folder.mkdir(parents=True, exist_ok=False)
    service = Service(folder)
    stop = threading.Event()
    notifier = threading.Thread(target=announce, args=(stop, folder, names, timeout, quiet),
                                daemon=True)
    notifier.start()
    try:
        result = service.call("collect", options={"files": names, "timeout": timeout})
    finally:
        stop.set()
        notifier.join()
    check(service.call("verify", result["run"])["ok"], "本次收图清单未通过校验，请保留现场")
    run = service.resolve(result["run"])
    index = run / result["index"]
    if pair:
        maximum, minimum, cases = pair
        check(inspect_pair(base, maximum, minimum) == cases, "收图期间作业内容发生变化，需重新核对")
        result["expected_cases"] = cases
        result["units_verified"] = False
    if png_copy and result["ok"]:
        target = folder / "PNG"
        result["png_copies"] = copy_png(run, result["received"], target)
        result["png_folder"] = str(target)
        if not quiet:
            print("逐像素核对通过，PNG 副本在", target)
    if quiet:
        output = dict(result, event="complete", run=str(run), index=str(index),
                      manifest=str(run / "manifest.json"))
        print(json.dumps(output, ensure_ascii=False), flush=True)
    else:
        if result["timed_out"]:
            print("本轮等待时间已到，已收到的原图会保留。")
        print(f"本轮收到 {result['count']} / {result['requested']} 张，已核对文件摘要。")
        for row in result["received"]:
            print("收到的文件", run / row["file"])
        for missing in result["missing"]:
            print("未收齐", missing, result["reasons"][missing])
        for message in result["warnings"]:
            print(message)
        print("收图清单", index)
        print("这里只核对文件内容，请在原软件核实图纸来源、作业和收敛状态。", flush=True)
    return 0 if result["ok"] else 1


def main(argv=None):
    cli = argparse.ArgumentParser(description="接收软件正式另存的原图，保留原始字节。")
    cli.add_argument("--drawings", help="electrical、geographic、flow 可多选。双工况单独选 flow-pair")
    cli.add_argument("--max-temp", help="最大负荷结果目录，相对工作区")
    cli.add_argument("--min-temp", help="最小负荷结果目录，相对工作区")
    cli.add_argument("--check-only", action="store_true", help="仅检查双工况的结果卡，不收图")
    cli.add_argument("--png-copy", action="store_true", help="保留原始 BMP 并额外保存逐像素核对的 PNG")
    cli.add_argument("--format", help="软件实际支持的格式，如 emf 或 pdf")
    cli.add_argument("--timeout", type=int, default=300, help="整批等待秒数，默认 300")
    cli.add_argument("--root", default=os.getenv("PSASP_WORKSPACE") or Path.home() / "PSASP-Work",
                     help="每轮在工作区新建独立收图目录")
    cli.add_argument("--non-interactive", action="store_true", help="不提问，按行输出 JSON")
    args = cli.parse_args(argv)
    quiet = (args.non_interactive or os.getenv("PSASP_NONINTERACTIVE") == "1"
             or not sys.stdin.isatty())
    try:
        pair = None
        if args.png_copy:
            check(not args.check_only and args.format and extension(args.format) == "bmp",
                  "--png-copy 仅在收图时与 --format bmp 一起使用")
        if args.check_only:
            check(args.drawings and drawings(args.drawings) == PAIR, "--check-only 仅用于 flow-pair")
            names = PAIR
        else:
            names = choose(args, quiet)
        if [Path(name).stem for name in names] == PAIR:
            checks = inspect_pair(workspace_root(args.root, create=False), args.max_temp, args.min_temp)
            if args.check_only:
                print(json.dumps(dict(event="checked", expected_cases=checks, units_verified=False,
                                      producer_verified=False, ready_for_delivery=False), ensure_ascii=False))
                return 0
            pair = (args.max_temp, args.min_temp, checks)
        else:
            check(not (args.max_temp or args.min_temp), "两套结果目录仅用于 flow-pair")
        return collect(args.root, names, args.timeout, quiet, pair, args.png_copy)
    except (KeyboardInterrupt, EOFError):
        error, status = "已取消收图，原文件不会删除。", 130
    except (OSError, ValueError, RuntimeError) as exc:
        error, status = str(exc), 2
    print(json.dumps(dict(event="error", error=error), ensure_ascii=False) if quiet else error,
          file=sys.stderr, flush=True)
    return status


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
