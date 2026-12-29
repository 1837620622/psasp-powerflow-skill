"""Shared path, serialization and evidence boundaries."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import stat
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import VERSION


class Problem(ValueError):
    """A case or environment condition that must be resolved by the operator."""


def check(ok, message):
    if not ok:
        raise Problem(message)


def number(x):
    check(not isinstance(x, bool), "数字字段不能是布尔值")
    raw = str(x).strip()
    check(len(raw) <= 128, "数值字符串过长")
    try:
        v = float(raw.replace("D", "E").replace("d", "e"))
    except (ValueError, OverflowError) as exc:
        raise Problem("无法识别数值，请检查日期、占位符、分隔符或单元格错误") from exc
    check(math.isfinite(v), "数值不是有限数")
    return v


def unique(items):
    record = {}
    for k, v in items:
        check(k not in record, f"JSON 字段重复 {k}")
        record[k] = v
    return record


def load(path):
    path = Path(path)
    check(path.stat().st_size < 64_000_000, "单个 JSON 超过 64 MB")
    return json.loads(text_file(path), object_pairs_hook=unique,
                      parse_constant=number)


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, allow_nan=False, ensure_ascii=False,
                                    default=str) + "\n", encoding="utf-8", newline="\n")


def fingerprint(data):
    raw = json.dumps(data, allow_nan=False, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def digest(file):
    h = hashlib.sha256()
    with Path(file).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|com[1-9]|lpt[1-9])", re.I)
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _segment(name):
    # Validate the portable spelling, but never change a real Unicode filename.
    key = unicodedata.normalize("NFKC", name)
    check(key and key not in (".", "..") and key == key.rstrip(" .")
          and not _BAD.search(key) and not _DEVICE.fullmatch(key.split(".", 1)[0].rstrip(" ")),
          "路径含非法字符、尾部点或空格，或使用了 Windows 保留名称")


def _path_text(value):
    check(isinstance(value, (str, os.PathLike)), "路径应为非空文本")
    text = os.fspath(value)
    check(isinstance(text, str) and text and "\x00" not in text, "路径应为非空文本")
    return text.replace("\\", "/")


def _physical(path):
    # Path.is_junction() was introduced in 3.12. lstat also covers junctions on 3.11.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    check(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
          "拒绝链接路径或 Windows 重解析点")
    check(stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
          "拒绝硬链接或特殊文件")
    return info


def workspace_root(root, *, create=True):
    """Bind a local directory once, before resolving any untrusted relative inputs."""
    raw = _path_text(root)
    check(not raw.startswith("//") and not os.fspath(root).startswith("\\"),
          "工作区不接受 UNC、设备或无盘符的 Windows 根路径")
    if os.name == "nt":
        check(not raw.startswith("/") and (":" not in raw or re.match(r"^[A-Za-z]:/[^:]*$", raw)),
              "请使用本机完整盘符路径或相对目录")
    else:
        check(not re.match(r"^[A-Za-z]:", raw), "请使用本机目录，不接受 Windows 盘符")
    folder = Path(raw).expanduser()
    if os.name == "nt":
        import ctypes
        absolute = folder.absolute()
        check(re.fullmatch(r"[A-Za-z]:", absolute.drive), "请使用本机工作区")
        drive = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(absolute.anchor))
        check(drive != 4, "不接受网络映射盘作为工作区")
        for part in folder.parts[1 if folder.anchor else 0:]:
            if part != "..":
                _segment(part)
        for entry in (*reversed(absolute.parents), absolute):
            info = _physical(entry)
            check(info is None or stat.S_ISDIR(info.st_mode), "工作区路径必须是实体目录")
    # POSIX may map /tmp, /var or the user's home via links. Trust the operator's
    # chosen parent, then bind its physical location. Never accept a linked leaf.
    info = _physical(folder)
    if info is not None:
        check(stat.S_ISDIR(info.st_mode), "工作区必须是实体目录")
    folder = folder.resolve(strict=not create)
    check(not folder.is_relative_to(Path(__file__).resolve().parents[2]),
          "工作区不能放在技能安装目录内，请使用独立的绝对路径")
    check(folder.parent != folder, "请勿把整个磁盘作为工作区")
    if create:
        folder.mkdir(exist_ok=True, parents=True)
    info = _physical(folder)
    check(info and stat.S_ISDIR(info.st_mode), "工作区必须是实体目录")
    return folder


def inside(root, rel, *, existing=True):
    """Interpret both separators under the same root on all supported hosts."""
    value = _path_text(rel)
    check(not value.startswith("/") and ":" not in value, "请用工作目录内的相对路径")
    parts = [part for part in value.split("/") if part not in ("", ".")]
    check(".." not in parts, "禁止父目录跳转")
    for part in parts:
        _segment(part)
    root = workspace_root(root, create=False)
    candidate = root
    for index, part in enumerate(parts):
        candidate /= part
        info = _physical(candidate)
        if info is None:
            if existing:
                raise FileNotFoundError(candidate)
        elif index < len(parts) - 1:
            check(stat.S_ISDIR(info.st_mode), "上级路径不是目录")
    item = candidate.resolve(strict=existing)
    check(item.is_relative_to(root), "路径超出工作目录")
    return item


def work_subdir_name(label):
    """Name generated work folders by purpose. Timestamps belong in the manifest."""
    check(isinstance(label, str) and label and label[0].isalpha(), "运行名称须以文字开头")
    _segment(label)
    return f"{label}-{uuid4().hex[:12]}"


def new_run(root, label):
    name = work_subdir_name(label)
    root = workspace_root(root)
    parent = inside(root, "runs", existing=False)
    parent.mkdir(exist_ok=True)
    check(_physical(parent) is not None, "运行根目录异常")
    dest = parent / name
    dest.mkdir()
    check(_physical(dest) is not None and dest.resolve().parent == (root / "runs").resolve(),
          "运行目录异常")
    return dest


def _members(folder):
    # Inspect directory entries before descent. In particular, rglob() can
    # descend into Windows junctions even when is_symlink() returns False.
    pending = [folder]
    while pending:
        for path in sorted(pending.pop().iterdir()):
            _segment(path.name)
            info = _physical(path)
            check(info is not None, "清单生成期间文件发生变化")
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            elif path != folder / "manifest.json":
                yield path.relative_to(folder).as_posix(), path


def seal(folder, action, source, **extra):
    folder = workspace_root(folder, create=False)
    files = {name: digest(path) for name, path in _members(folder)}
    data = dict(version=VERSION, action=action, source=source, files=files,
                utc=datetime.now(timezone.utc).isoformat(), **extra)
    save(folder / "manifest.json", data)
    return data


def verify(folder):
    folder = workspace_root(folder, create=False)
    m = load(inside(folder, "manifest.json"))
    check(isinstance(m, dict) and isinstance(m.get("files"), dict) and m["files"], "清单为空")
    diff = []
    for f, h in m["files"].items():
        p = inside(folder, f, existing=False)
        if not p.is_file() or digest(p) != h:
            diff.append(f)
    extra = [name for name, _ in _members(folder) if name not in m["files"]]
    return dict(ok=not diff and not extra, changed=diff, extra=extra, files=len(m["files"]))


def cell(value):
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n"))
        or value.lstrip().startswith(("=", "@", "+", "-", "|"))
    ):
        return "'" + value
    return value


def table(path, rows):
    if not rows:
        return
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with Path(path).open("w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp)
        w.writerow(map(cell, keys))
        w.writerows([cell(row.get(k)) for k in keys] for row in rows)


def text_file(path):
    from .textcodec import decode
    path = Path(path)
    info = _physical(path)
    check(info is not None and stat.S_ISREG(info.st_mode) and info.st_size < 64_000_000,
          "拒绝链接、特殊文件或过大文件")
    try:
        return decode(path.read_bytes())[0]
    except Problem as exc:
        raise Problem(f"{path.name} {exc}") from exc


def env_path(key):
    value = os.environ.get(key, "")
    if not value:
        return None
    p = Path(value).expanduser()
    check(p.is_absolute(), f"{key} 必须是绝对路径")
    return p.resolve(strict=True)
