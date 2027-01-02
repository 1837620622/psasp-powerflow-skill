"""将自建辅助脚本集中保存、执行和整理，自动回收本次运行的临时文件。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import unicodedata
import zipfile

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pfkit.common import _physical, check, digest, inside, workspace_root
from pfkit.scratch import child_environment


def _stamp(path):
    info = _physical(path)
    check(info and stat.S_ISREG(info.st_mode), "脚本必须是普通文件")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _verified(path, expected):
    with zipfile.ZipFile(path) as archive:
        check(archive.namelist() == list(expected) and archive.testzip() is None, "归档目录或 CRC 异常")
        for name, checksum in expected.items():
            check(hashlib.sha256(archive.read(name)).hexdigest() == checksum, "归档内容与原脚本不一致")


def _project(root, label):
    root = workspace_root(root, create=False)
    check(not Path.home().resolve().is_relative_to(root), "请指定独立的项目工作区")
    check(root.name.casefold() not in {"temp", "native-temp", "runs", "db", ".git"}
          and not any(p.suffix.casefold() == ".psasp" or p.name.casefold() in {"lf.l0", "manifest.json"}
                      for p in root.iterdir()), "请使用工程、原始卡片和封存结果之外的工作区")
    check(isinstance(label, str) and 1 <= len(label) <= 48 and all(c.isalnum() or c in "-_" for c in label),
          "用途名仅用 1 至 48 位文字、数字、短横线或下划线")
    return root


def _script_name(name):
    check(isinstance(name, str) and name.isprintable() and "/" not in name and "\\" not in name
          and name.casefold().endswith(".py") and len(name) > 3, "仅接受单个 Python 文件名")
    return unicodedata.normalize("NFKC", name).casefold()


def _work_folder(root, label, *, reuse=False):
    folder = inside(root, "临时文件", existing=False)
    folder.mkdir(exist_ok=True)
    work = inside(root, f"临时文件/{label}", existing=False)
    work.mkdir(exist_ok=reuse)
    return inside(root, work.relative_to(root))


def organize(root, label, files=(), *, move=False, gather=False):
    root = _project(root, label)
    check(not move or files, "请明确列出本次需要归档的脚本")
    check(not gather or files and not move, "分组整理与压缩归档须分别执行")
    expected, stamps, keys = {}, {}, set()
    for name in files:
        key = _script_name(name)
        check(key not in keys, "重复或近似同名脚本")
        keys.add(key)
        src = inside(root, name)
        stamps[name] = _stamp(src)
        expected[name] = digest(src)

    def unchanged(name):
        path = inside(root, name)
        check(_stamp(path) == stamps[name] and digest(path) == expected[name], "整理期间源文件发生变化")
        return path

    if not files or gather:
        work = _work_folder(root, label)
        if gather:
            identity = _physical(work)

            def destination(name):
                current = _physical(inside(root, work.relative_to(root)))
                check(current and os.path.samestat(identity, current), "目标目录发生变化")
                return inside(work, name, existing=False)

            # 逐一独占写入。全部副本验证通过前，源脚本留在原处。
            for name in expected:
                source = unchanged(name)
                target = destination(name)
                with source.open("rb") as original, target.open("xb") as copy:
                    shutil.copyfileobj(original, copy)
                shutil.copystat(source, target, follow_symlinks=False)
                check(digest(target) == expected[name], "副本摘要不一致，请保留现场")
            for name in expected:
                unchanged(name)
                check(digest(destination(name)) == expected[name], "副本已变化，保留原件")
            for name in expected:
                source = unchanged(name)
                check(digest(destination(name)) == expected[name], "副本已变化，保留其余原件")
                source.unlink()
            return dict(directory=str(work), scripts=expected, moved=True)
        return dict(directory=str(work))

    # 独占创建，绝不覆盖既有归档。整批文件验证完毕前保留所有原件。
    folder = inside(root, "临时文件", existing=False)
    folder.mkdir(exist_ok=True)
    folder = inside(root, "临时文件")
    target = inside(folder, label + ".zip", existing=False)
    identity = _physical(folder)
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in expected:
            archive.write(inside(root, name), name)
    _verified(target, expected)
    archive_stamp = _stamp(target)
    archive_hash = digest(target)

    if move:
        for name in expected:
            unchanged(name)
        for name in expected:
            path = unchanged(name)
            current = _physical(folder)
            check(current and os.path.samestat(identity, current) and _stamp(target) == archive_stamp,
                  "归档目录或文件被替换，保留其余原件")
            path.unlink()
    return dict(archive=str(target), sha256=archive_hash, scripts=expected, moved=move)


def save_script(root, label, name, body):
    """将本次编写的脚本直接保存到用途目录，保留源代码供复核。"""
    root = _project(root, label)
    key = _script_name(name)
    check(isinstance(body, bytes) and body.strip() and b"\0" not in body, "请提供 UTF-8 脚本内容")
    body.decode("utf-8-sig")
    work = _work_folder(root, label, reuse=True)
    check(not any(unicodedata.normalize("NFKC", p.name).casefold() == key for p in work.iterdir()),
          "已有同名或近似同名文件，请选择独立文件名")
    path = inside(work, name, existing=False)
    with path.open("xb") as stream:
        stream.write(body)
    checksum = hashlib.sha256(body).hexdigest()
    check(digest(path) == checksum, "脚本写入后校验失败")
    return dict(directory=str(work), file=str(path), sha256=checksum)


def run_script(root, label, name, arguments=(), *, timeout=120):
    """在本次独占临时目录执行指定的自建脚本，退出后清理工作垃圾。"""
    root = _project(root, label)
    _script_name(name)
    work = inside(root, f"临时文件/{label}")
    path = inside(work, name)
    original = _stamp(path)
    checksum = digest(path)
    check(type(timeout) is int and 1 <= timeout <= 3600, "timeout 应为 1 至 3600 之间的整数秒")
    arg_list = list(arguments)
    check(all(isinstance(a, str) and "\0" not in a for a in arg_list), "脚本参数必须为不含空字符的字符串")
    report = {}
    result = dict(directory=str(work), file=str(path), sha256=checksum, cleanup=report)
    with child_environment(work, report=report) as env:
        # 子进程的 cwd、系统临时路径均指向本轮独占目录。
        # 正式产物由脚本明确写入 PSASP_HELPER_WORKSPACE 下的目标位置。
        env.update(PSASP_HELPER_WORKSPACE=str(root), PYTHONUTF8="1")
        check(_stamp(path) == original and digest(path) == checksum, "脚本在执行前发生变化")
        try:
            process = subprocess.run([sys.executable, "-E", "-s", "-B", "-X", "utf8", str(path), *arg_list],
                                     cwd=env["TEMP"], env=env, timeout=timeout,
                                     stdin=subprocess.DEVNULL, capture_output=True, check=False)
            result.update(ok=process.returncode == 0, exit_code=process.returncode,
                          stdout=process.stdout.decode("utf-8", "replace"),
                          stderr=process.stderr.decode("utf-8", "replace"))
        except subprocess.TimeoutExpired as exc:
            result.update(ok=False, timed_out=True, exit_code=None,
                          stdout=(exc.stdout or b"").decode("utf-8", "replace"),
                          stderr=(exc.stderr or b"").decode("utf-8", "replace"))
    result["ok"] = result["ok"] and report["status"] == "removed"
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", required=True, help="独立的项目工作区")
    cli.add_argument("--label", required=True, help="脚本用途，不加扩展名")
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--gather", nargs="+", metavar="NAME", help="将指定的根目录脚本移到新建的用途目录")
    group.add_argument("--archive", nargs="+", metavar="NAME", help="只归档这些明确列出的根目录脚本")
    group.add_argument("--save", metavar="NAME", help="从标准输入直接保存 UTF-8 辅助脚本到用途目录")
    group.add_argument("--run", metavar="NAME", help="运行用途目录内指定的自建脚本，自动清理临时文件")
    cli.add_argument("--move", action="store_true", help="核对 ZIP、CRC 和逐文件摘要后移除对应原件")
    cli.add_argument("--timeout", type=int, default=120, help="辅助脚本执行时限，单位秒")
    cli.add_argument("--args", nargs=argparse.REMAINDER, default=[], help="传给辅助脚本的参数，放在末尾")
    args = cli.parse_args(argv)
    try:
        check(not args.move or args.archive, "--move 仅用于明确列出的压缩归档")
        check(not args.args or args.run, "--args 仅用于运行自建脚本")
        if args.save:
            raw = sys.stdin.buffer.read(8_000_001)
            check(len(raw) <= 8_000_000, "辅助脚本超出 8 MB 上限")
            result = save_script(args.root, args.label, args.save, raw)
        elif args.run:
            result = run_script(args.root, args.label, args.run, args.args, timeout=args.timeout)
        else:
            result = organize(args.root, args.label, args.gather or args.archive or (),
                              move=args.move, gather=bool(args.gather))
    except KeyboardInterrupt:
        print("已取消本次操作", file=sys.stderr)
        return 130
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok", True) else 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
