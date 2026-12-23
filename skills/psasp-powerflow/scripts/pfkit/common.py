"""Shared path, serialization and evidence boundaries."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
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
    v = float(str(x).strip().replace("D", "E").replace("d", "e"))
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
                      parse_constant=lambda v: number(v))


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


def inside(root, rel, *, existing=True):
    root = Path(root).resolve(strict=True)
    value = str(rel)
    check("\x00" not in value and ":" not in value and not value.startswith(("/", "\\")),
          "请用工作目录内的相对路径")
    check(".." not in re.split(r"[/\\]", value), "禁止父目录跳转")
    candidate = root / rel
    check(not candidate.is_symlink(), "拒绝链接路径")
    item = candidate.resolve(strict=existing)
    check(item.is_relative_to(root), "路径超出工作目录")
    return item


def new_run(root, label):
    root = Path(root).resolve()
    root.mkdir(exist_ok=True, parents=True)
    parent = inside(root, "runs", existing=False)
    parent.mkdir(exist_ok=True)
    tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    dest = parent / f"{tag}-{label}-{uuid4().hex[:8]}"
    dest.mkdir()
    return dest


def seal(folder, action, source, **extra):
    folder = Path(folder)
    files = {p.relative_to(folder).as_posix(): digest(p) for p in sorted(folder.rglob("*"))
             if p.is_file() and p != folder / "manifest.json" and not p.is_symlink()}
    data = dict(version=VERSION, action=action, source=source, files=files,
                utc=datetime.now(timezone.utc).isoformat(), **extra)
    save(folder / "manifest.json", data)
    return data


def verify(folder):
    folder = Path(folder)
    m = load(inside(folder, "manifest.json"))
    check(bool(m["files"]), "清单为空")
    diff = []
    for f, h in m["files"].items():
        p = inside(folder, f, existing=False)
        if not p.is_file() or digest(p) != h:
            diff.append(f)
    extra = [p.relative_to(folder).as_posix() for p in sorted(folder.rglob("*"))
             if p.is_file() and p != folder / "manifest.json"
             and p.relative_to(folder).as_posix() not in m["files"]]
    return dict(ok=not diff and not extra, changed=diff, extra=extra, files=len(m["files"]))


def cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "@", "+", "-", "\t")):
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
    check(path.is_file() and not path.is_symlink() and path.stat().st_size < 64_000_000,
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
