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

from pfkit import deliver
from pfkit.common import Problem, check, inside, save, work_subdir_name, workspace_root
from pfkit.flowpair import PAIR, inspect_pair, recheck_pair
from pfkit.service import Service
from pfkit.scratch import child_environment

DRAWINGS = {"electrical": "电气接线图", "geographic": "地理接线图", "flow": "潮流分布图"}
FORMATS = ("emf", "pdf", "svg", "png", "wmf", "bmp", "jpg", "jpeg", "tif", "tiff")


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
    trim_margin = getattr(args, "trim_margin", 24)
    check(type(trim_margin) is int and 0 <= trim_margin <= 200, "trim-margin 须为 0 至 200 像素")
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
        check(ext in ("bmp", "emf", "png"), "双工况请选择 BMP、EMF，或 BMP 无损转存的 PNG")
        if ext == "png":
            ext = "bmp"
    return [f"{label}.{ext}" for label in selected]


def announce(stop, folder, names, timeout, quiet, cases=None):
    # collect creates exports/ only after checking all targets. The folder itself
    # belongs to this invocation, so a previous batch cannot signal readiness.
    while not stop.is_set():
        try:
            active = any(p.is_dir() and not p.is_symlink()
                         for p in (folder / "runs").glob("collect-*/exports"))
        except OSError:
            active = False
        if active:
            files = [str(folder / name) for name in names]
            if quiet:
                print(json.dumps(dict(event="ready", files=files, timeout=timeout, expected_cases=cases),
                                 ensure_ascii=False), flush=True)
            else:
                print(f"收图已就绪，共等 {timeout} 秒。现在请在软件中按下面的完整路径逐张另存。")
                print(*files, sep="\n", flush=True)
                if cases:
                    for case in cases:
                        print(case["drawing"], case["name"], "作业负荷原值", case["load_raw"], flush=True)
                print("请保留原格式和文件名，别重复加后缀。全部收齐后会自动结束。", flush=True)
            return
        stop.wait(.025)


def copy_png(run, records, target, *, dpi=300, trim_margin_px=24):
    """保留原生原件不变，支持 BMP 无损封装或 EMF 高清（150/300/600 DPI）无损转存 PNG。"""
    from hashlib import sha256
    from io import BytesIO
    from PIL import Image

    target.mkdir(exist_ok=False)
    copies = []
    for row in records:
        source = inside(run, row["file"])
        ext = source.suffix.lower()
        check(ext in (".bmp", ".emf"), "只允许转换收到的 BMP 或 EMF 原图")
        stamp = deliver._stamp(deliver._physical(source))
        check(0 < stamp[2] <= deliver._LIMIT, "原图大小超出收图范围")
        blob = deliver._read(source, stamp)
        check(sha256(blob).hexdigest() == row["sha256"], "原图与收图摘要不一致")
        dest = target / (source.stem + ".png")
        if ext == ".bmp":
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
                                   same_pixels=True, source_format="BMP"))
        else:
            png, meta = deliver.render_emf_to_png(blob, dpi=dpi, trim_margin_px=trim_margin_px)
            with dest.open("xb") as stream:
                stream.write(png)
            copies.append(dict(file=dest.name, original=row["file"], original_sha256=row["sha256"],
                               same_pixels=False, rasterized_from_vector=True, **meta))
    save(target / "copies.json", dict(copies=copies, producer_verified=False, ready_for_delivery=False))
    return copies


def collect(work, names, timeout, quiet, pair=None, png_copy=False, dpi=300, trim_margin_px=24):
    base = workspace_root(work)
    check(not Path.home().resolve().is_relative_to(base), "请使用独立的工作目录")
    folder = base / work_subdir_name("收图")
    folder.mkdir(parents=True, exist_ok=False)
    service = Service(folder)
    cases = pair[2] if pair else None
    if cases:
        save(folder / "flow-pair.json", dict(status="awaiting_exports", expected_cases=cases,
                                           producer_verified=False, ready_for_delivery=False))
    stop = threading.Event()
    notifier = threading.Thread(target=announce, args=(stop, folder, names, timeout, quiet, cases),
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
        recheck_pair(base, maximum, minimum, cases, result)
    if png_copy and result["ok"]:
        target = folder / "PNG"
        cleanup = {}
        try:
            # 两张图均通过转换和像素校验之后，才公开 PNG 目录。
            with child_environment(folder, report=cleanup) as env:
                staged = Path(env["TEMP"]) / "PNG"
                copies = copy_png(run, result["received"], staged, dpi=dpi, trim_margin_px=trim_margin_px)
                check(not target.exists(), "PNG 目标目录已存在")
                staged.rename(target)
            result["png_copies"] = copies
            result["png_folder"] = str(target)
            if not quiet:
                print("逐像素核对通过，PNG 副本在", target)
        except (ValueError, OSError, RuntimeError) as exc:
            result["ok"] = False
            result["warnings"].append(f"PNG 转换失败，原图已保留：{exc}")
        result["png_cleanup"] = cleanup
        if cleanup.get("status") == "retained":
            result["warnings"].append("本轮转换临时目录仍被占用，请参考 png_cleanup 检查")
    if pair:
        save(folder / "flow-pair.json", dict(result, status="received" if result["ok"] else "incomplete",
                                           run=str(run)))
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
    cli.add_argument("--png-copy", action="store_true", help="保留原始 BMP/EMF 并额外保存高清 PNG 副本")
    cli.add_argument("--dpi", type=int, default=300, choices=(150, 300, 600), help="EMF 转 PNG 分辨率，默认 300 DPI")
    cli.add_argument("--trim-margin", type=int, default=24, help="EMF 转 PNG 裁除多余白边后保留的像素留白，默认 24")
    cli.add_argument("--format", help="原软件支持的格式；双工况 png 使用 BMP 原件并转换")
    cli.add_argument("--timeout", type=int, default=300, help="整批等待秒数，默认 300")
    cli.add_argument("--root", default=os.getenv("PSASP_WORKSPACE") or Path.home() / "PSASP-Work",
                     help="每轮在工作区新建独立收图目录")
    cli.add_argument("--non-interactive", action="store_true", help="不提问，按行输出 JSON")
    args = cli.parse_args(argv)
    quiet = (args.non_interactive or os.getenv("PSASP_NONINTERACTIVE") == "1"
             or not sys.stdin.isatty())
    try:
        pair = None
        if args.check_only:
            check(args.drawings and drawings(args.drawings) == PAIR, "--check-only 仅用于 flow-pair")
            names = PAIR
        else:
            names = choose(args, quiet)
        is_pair = [Path(name).stem for name in names] == PAIR
        convertible = all(Path(name).suffix.lower() in (".bmp", ".emf") for name in names)
        check(not args.png_copy or (not args.check_only and convertible), "--png-copy 仅适用于 BMP 或 EMF 原图")
        if is_pair:
            base = workspace_root(args.root, create=False)
            if not quiet:
                if not args.max_temp:
                    args.max_temp = prompt("最大负荷原生结果目录，相对工作区", str)
                if not args.min_temp:
                    args.min_temp = prompt("最小负荷原生结果目录，相对工作区", str)
            checks = inspect_pair(base, args.max_temp, args.min_temp)
            if args.check_only:
                print(json.dumps(dict(event="checked", expected_cases=checks, units_verified=False,
                                      producer_verified=False, ready_for_delivery=False), ensure_ascii=False))
                return 0
            pair = (args.max_temp, args.min_temp, checks)
        else:
            check(not (args.max_temp or args.min_temp), "两套结果目录仅用于 flow-pair")
        return collect(args.root, names, args.timeout, quiet, pair,
                       args.png_copy or (is_pair and convertible),
                       dpi=args.dpi, trim_margin_px=args.trim_margin)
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
