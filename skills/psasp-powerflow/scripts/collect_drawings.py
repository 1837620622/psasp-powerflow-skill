"""Receive original drawings saved by the operator. No GUI access or rendering."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys
import threading
from uuid import uuid4

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pfkit.common import Problem, check, workspace_root
from pfkit.service import Service

DRAWINGS = {"electrical": "电气接线图", "geographic": "地理接线图", "flow": "潮流分布图"}
FORMATS = ("emf", "pdf", "svg", "png", "wmf", "bmp", "jpg", "jpeg", "tif", "tiff")


def drawings(value):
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
        print("1 电气接线图    2 地理接线图    3 潮流分布图    4 全部")
        selected = prompt("输入图种序号，多选如 1,3", drawings)
    else:
        selected = drawings(args.drawings)
    if args.format is None:
        print("下面是可接收的格式。请从软件实际能导出的格式中选一种，本轮各图使用同一格式。")
        print("   ".join(f"{i} {ext.upper()}" for i, ext in enumerate(FORMATS, 1)))
        ext = prompt("输入格式或序号", extension)
    else:
        ext = extension(args.format)
    return [f"{label}.{ext}" for label in selected]


def announce(stop, folder, names, timeout, quiet):
    # collect creates exports/ only after checking all targets. The folder itself
    # belongs to this invocation, so a previous batch cannot signal readiness.
    while not stop.is_set():
        active = any(p.is_dir() and not p.is_symlink()
                     for p in (folder / "runs").glob("*-collect-*/exports"))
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


def collect(work, names, timeout, quiet):
    base = workspace_root(work)
    check(not Path.home().resolve().is_relative_to(base), "请使用独立的工作目录")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = base / f"收图-{stamp}-{uuid4().hex[:8]}"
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
    if quiet:
        output = dict(result, event="complete", run=str(run), index=str(index),
                      manifest=str(run / "manifest.json"))
        print(json.dumps(output, ensure_ascii=False), flush=True)
    else:
        if result["timed_out"]:
            print("本轮等待时间已到，已收到的原图会保留。")
        print(f"本轮收到 {result['count']} / {result['requested']} 张，已核对文件摘要。")
        for row in result["received"]:
            print("原图副本", run / row["file"])
        for missing in result["missing"]:
            print("未收齐", missing, result["reasons"][missing])
        for message in result["warnings"]:
            print(message)
        print("收图清单", index)
        print("这里只核对文件内容，请在原软件核实图纸来源、作业和收敛状态。", flush=True)
    return 0 if result["ok"] else 1


def main(argv=None):
    cli = argparse.ArgumentParser(description="接收软件正式另存的原图，保留原始字节。")
    cli.add_argument("--drawings", help="electrical、geographic、flow，可用逗号多选或 all")
    cli.add_argument("--format", help="软件实际支持的格式，如 emf 或 pdf")
    cli.add_argument("--timeout", type=int, default=300, help="整批等待秒数，默认 300")
    cli.add_argument("--root", default=os.getenv("PSASP_WORKSPACE") or Path.home() / "PSASP-Work",
                     help="每轮在工作区新建独立收图目录")
    cli.add_argument("--non-interactive", action="store_true", help="不提问，按行输出 JSON")
    args = cli.parse_args(argv)
    quiet = (args.non_interactive or os.getenv("PSASP_NONINTERACTIVE") == "1"
             or not sys.stdin.isatty())
    try:
        return collect(args.root, choose(args, quiet), args.timeout, quiet)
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
