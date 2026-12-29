"""Interactive Windows launcher. No external control, no surrogate engine, no GUI writes."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import sys
import time

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pfkit import VERSION, binding, consent, discovery, field
from pfkit.common import check, inside, workspace_root
from pfkit.fieldlog import Journal


def choose(prompt, options, quiet):
    check(not quiet, "需人工确认。" + prompt)
    for i, item in enumerate(options, 1):
        print(f"{i}. {item}")
    response = input(prompt + "，输入序号，留空取消 > ").strip()
    check(response.isdecimal() and 0 < int(response) <= len(options), "取消选择或序号无效")
    return int(response) - 1


def pick_dir(prompt):
    try:
        import tkinter as tk
        from tkinter.filedialog import askdirectory
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            selected = askdirectory(title=prompt, mustexist=True, parent=root)
        finally:
            root.destroy()
    except Exception:
        selected = input(prompt + "，粘贴文件夹路径 > ").strip().strip('"')
    check(selected, "已取消目录选择")
    return Path(selected).absolute()


def installation(args, quiet):
    info = discovery.discover(extra_roots=[args.install_dir] if args.install_dir else [])
    for warning in info["warnings"]:
        print(warning)
    valid = [c for c in info["candidates"] if c["engine"] and not c["conflict"]
             and c["matches_configuration"]]
    if not valid and not quiet and not args.install_dir:
        print("没有找到可用的引擎，请选已安装 PSASP 的目录，保留工程目录不动。")
        info = discovery.discover(extra_roots=[str(pick_dir("选择可信 PSASP 安装目录"))])
        valid = [c for c in info["candidates"] if c["engine"] and not c["conflict"]
                 and c["matches_configuration"]]
    check(valid, "没有找到匹配的计算引擎，请检查安装、版本和路径配置")
    if info["selected"] in valid:
        return info["selected"]
    labels = [f"{c['engine']} ({c['engine_version']})  {c['gui']} ({c['gui_version']})" for c in valid]
    return valid[choose("选择本次安装，核对关于页和安装位置", labels, quiet)]


def _selected_path(work, raw, preapproved):
    """Keep drag-and-drop paths intact. Approved CLI paths follow approve.py's --root."""
    path = Path(raw).expanduser()
    if not preapproved:
        return path.absolute()
    if path.is_absolute():
        check(path.is_relative_to(work), "--confirm 仅接受工作区内的文件和目录")
        path = path.relative_to(work)
    return inside(work, path)


def get_case(work, choice, args, quiet):
    job = args.job or os.getenv("PSASP_JOB")
    if job:
        return field.selected_folder(_selected_path(work, job, args.confirm))
    hits = field.folders([work])
    if not hits:
        base = Path(choice["root"])
        hits = field.folders([base / n for n in ("Examples", "Samples", "Example", "算例", "示例", "Temp")])
    if len(hits) == 1:
        return hits[0]
    if hits:
        n = choose("选择同一作业的 Temp", [*map(str, hits), "另选文件夹"], quiet)
        if n < len(hits):
            return hits[n]
    check(not quiet, "未找到作业，请通过 PSASP_JOB 或拖放提供工程副本")
    print("请选包含 LF.L0、LF.L1 的真实作业 Temp。空工程请先用软件打开算例并生成数据。")
    return field.selected_folder(pick_dir("选择工程副本或作业的 Temp 文件夹"))


@dataclass(frozen=True)
class _Selection:
    """Only the two files/locations explicitly picked in the interactive launcher."""
    root: Path
    job: Path
    profile: Path | None

    def resolve(self, path):
        if path == self.job:
            return workspace_root(self.job, create=False)
        check(path == self.profile and self.profile is not None, "未选择此文件")
        return inside(self.profile.parent, self.profile.name)


def _authorization(work, folder, cfg, choice, record, args):
    options = dict(timeout=args.timeout, hwnd=args.hwnd, capture=not args.no_capture)
    if args.confirm:
        from pfkit.service import Service
        service = Service(work)
        selected = _selected_path(work, args.job or os.environ["PSASP_JOB"], True)
        check(selected.is_relative_to(work) and (cfg is None or cfg.is_relative_to(work)),
              "--confirm 仅消费工作区内已有授权，外部作业请改用交互模式")
        path = selected.relative_to(work).as_posix()
        profile = cfg.relative_to(work).as_posix() if cfg else None
        check(field.selected_folder(service.resolve(path)) == folder, "所选作业已变化")
        if profile:
            check(service.resolve(profile) == cfg, "配置路径发生变化")
    else:
        service = _Selection(work, folder, cfg)
        path, profile = folder, cfg
        # Saving this binding is a separate side effect of the interactive launcher.
        # A fieldtest approval issued by another client never authorizes that write.
        options["remember_binding"] = record
        print("同意后会保存上述程序路径和摘要用于后续识别。")
        consent.approve(service, "fieldtest", path, profile=profile, options=options)

    def authorize(input_hash, calibration):
        check(binding.encode(choice, work) == record, "程序摘要已变化，请重新核对")
        reviewed = consent.consume(service, "fieldtest", path, options=options,
                                   profile=profile, calibration=calibration)
        check(reviewed["job"] == str(folder) and reviewed["input_hash"] == input_hash,
              "作业快照与授权时的输入指纹不一致")
        if not args.confirm:
            binding.remember(record)
        return reviewed

    return authorize


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("job", nargs="?")
    cli.add_argument("--root", default=os.getenv("PSASP_WORKSPACE") or Path.home() / "PSASP-Work")
    cli.add_argument("--install-dir")
    cli.add_argument("--profile")
    cli.add_argument("--timeout", type=int, default=120)
    cli.add_argument("--no-capture", action="store_true")
    cli.add_argument("--hwnd", type=int)
    cli.add_argument("--confirm", action="store_true", help="仅消费已由 approve.py 确认的本次请求")
    cli.add_argument("--check-only", action="store_true")
    cli.add_argument("--rebind", action="store_true")
    args = cli.parse_args()
    quiet = os.getenv("PSASP_NONINTERACTIVE") == "1"
    work = workspace_root(args.root)
    check(not Path.home().is_relative_to(work), "请指定独立的工作区")
    j = Journal(work)
    print("PSASP Powerflow", VERSION, "\n本地记录", j.folder, flush=True)
    try:
        check(sys.platform == "win32", "实机检查要求 Windows")
        j.step("discovery")
        j.safe["discovery_only"] = args.check_only
        if not args.rebind and not args.install_dir:
            binding.restore(work)
        choice = installation(args, quiet or args.check_only or args.confirm)
        j.local["installation"] = choice
        j.versions(choice)
        print("界面", choice["gui"], choice["gui_version"])
        print("计算", choice["engine"], choice["engine_version"])
        if args.check_only:
            print("只检查安装，不启动任何程序。")
            j.safe["ok"] = True
        else:
            j.step("project")
            if args.confirm:
                check(args.job or os.getenv("PSASP_JOB"), "--confirm 必须明确指定已授权的作业")
            else:
                check(not quiet and consent._terminal(),
                      "请在本机交互终端确认，或先用 approve.py 授权后提供 --confirm")
            folder = get_case(work, choice, args, quiet or args.confirm)
            if args.profile:
                cfg = _selected_path(work, args.profile, args.confirm)
            elif args.confirm:
                cfg = None
            else:
                candidate = inside(work, "profile.json", existing=False)
                cfg = candidate if candidate.exists() else None
            print("本次作业", folder)
            print("配置", cfg if cfg else "未校准，保留原始数值与原生卡片，不推断单位。")
            j.step("binding")
            record = binding.encode(choice, work)
            check(all(not Path(v["path"]).is_relative_to(folder) for v in record.values()),
                  "计算程序与作业须分开存放")
            print("本地程序摘要", record["engine"]["sha256"])
            binding.activate(record)
            authorize = _authorization(work, folder, cfg, choice, record, args)
            if not args.no_capture and choice["gui"] and not quiet:
                print("请切回已打开的目标 PSASP 图窗，保持可见。5 秒后只读截图，计算不会改写原工程。")
                time.sleep(5)
            field.execute(j, folder, profile=cfg, timeout=args.timeout, hwnd=args.hwnd,
                          capture_window=not args.no_capture, before_execute=authorize)
    except (Exception, KeyboardInterrupt) as exc:
        j.note(exc)
    result = j.finish()
    for error in j.local.get("messages", []):
        print(error["stage"], error["detail"])
    print("程序执行已核验", result["native_tested"], "原始表", result["raw_export"],
          "运行后截图", result["screenshot"], "单位校准", result["calibrated"])
    print("查看本地检查结果", j.folder / "检查结果.txt")
    print("排查优先使用", j.folder / "support.zip")
    if not quiet and sys.platform == "win32":
        try:
            os.startfile(str(j.folder))
        except OSError:
            pass
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
