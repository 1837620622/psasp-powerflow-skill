"""集中存放辅助脚本。只处理明确列出的文件，不执行脚本、扫描工程或改动求解数据。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import unicodedata
import zipfile

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pfkit.common import _physical, check, digest, inside, workspace_root


def _stamp(path):
    info = _physical(path)
    check(info and stat.S_ISREG(info.st_mode), "脚本必须是普通文件")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _verified(path, expected):
    with zipfile.ZipFile(path) as archive:
        check(archive.namelist() == list(expected) and archive.testzip() is None, "归档目录或 CRC 异常")
        for name, checksum in expected.items():
            check(hashlib.sha256(archive.read(name)).hexdigest() == checksum, "归档内容与原脚本不一致")


def organize(root, label, files=(), *, move=False):
    root = workspace_root(root, create=False)
    check(not Path.home().resolve().is_relative_to(root), "请指定独立的项目工作区")
    check(root.name.casefold() not in {"temp", "native-temp", "runs", "db", ".git"}
          and not any(p.suffix.casefold() == ".psasp" or p.name.casefold() in {"lf.l0", "manifest.json"}
                      for p in root.iterdir()), "请使用工程、原始卡片和封存结果之外的工作区")
    check(label and all(c.isalpha() or c in "-_" for c in label), "用途名只用文字、短横线或下划线")
    check(not move or files, "请明确列出本次需要归档的脚本")
    expected, stamps, keys = {}, {}, set()
    for name in files:
        key = unicodedata.normalize("NFKC", name).casefold()
        check(name.isprintable() and "/" not in name and "\\" not in name
              and name.casefold().endswith(".py") and len(name) > 3, "仅接受根目录下的单个 Python 文件名")
        check(key not in keys, "重复或近似同名脚本")
        keys.add(key)
        src = inside(root, name)
        stamps[name] = _stamp(src)
        expected[name] = digest(src)

    folder = inside(root, "临时文件", existing=False)
    folder.mkdir(exist_ok=True)
    folder = inside(root, "临时文件")
    if not files:
        work = inside(folder, label, existing=False)
        work.mkdir(exist_ok=False)
        return dict(directory=str(work))

    # 独占创建，绝不覆盖既有归档。整批文件验证完毕前保留所有原件。
    target = inside(folder, label + ".zip", existing=False)
    identity = _physical(folder)
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in expected:
            archive.write(inside(root, name), name)
    _verified(target, expected)
    archive_stamp = _stamp(target)
    archive_hash = digest(target)

    def unchanged(name):
        path = inside(root, name)
        check(_stamp(path) == stamps[name] and digest(path) == expected[name], "归档期间源文件发生变化")
        return path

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


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", required=True, help="独立的项目工作区")
    cli.add_argument("--label", required=True, help="脚本用途，不加扩展名")
    cli.add_argument("--archive", nargs="+", metavar="NAME", help="只归档这些明确列出的根目录脚本")
    cli.add_argument("--move", action="store_true", help="核对 ZIP、CRC 和逐文件摘要后移除对应原件")
    args = cli.parse_args(argv)
    try:
        result = organize(args.root, args.label, args.archive or (), move=args.move)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
