"""Use only explicitly reviewed Windows executables and verify them on the next launch."""
from __future__ import annotations

import os
from pathlib import Path
import sys
from uuid import uuid4

from .common import check, digest, load, save
from .desktop import GUIS
from .probe import ENGINES

PROGRAMS = {"engine": ("PSASP_LF", ENGINES), "gui": ("PSASP_UI", GUIS)}


def location():
    raw = os.environ.get("LOCALAPPDATA")
    check(raw and Path(raw).is_absolute(), "找不到本地应用目录")
    return Path(raw) / "PSASP-Powerflow" / "binding.json"


def encode(choice, workspace):
    check(not choice.get("conflict") and choice.get("engine"), "版本冲突或未找到潮流引擎")
    record = {}
    for part, (key, allowed) in PROGRAMS.items():
        if not choice.get(part):
            continue
        source = Path(choice[part])
        check(source.is_absolute() and not str(source).startswith(("\\", "//"))
              and source.name.lower() in {n.lower() for n in allowed}
              and not source.is_symlink() and source.is_file()
              and source.resolve() == source and not source.resolve().is_relative_to(workspace),
              "只能绑定独立于工作区的本地安装程序")
        sha = digest(source)
        pin = os.getenv(key + "_SHA256")
        check(not pin or sha == pin.lower(), "摘要与显式配置不符")
        record[part] = {"path": str(source), "sha256": sha}
    return record


def activate(record):
    for part, (prefix, _) in PROGRAMS.items():
        if part in record:
            os.environ[prefix + "_EXE"] = record[part]["path"]
            os.environ[prefix + "_SHA256"] = record[part]["sha256"]


def remember(record):
    target = location()
    target.parent.mkdir(exist_ok=True, parents=True)
    tmp = target.with_name("binding-" + uuid4().hex + ".tmp")
    save(tmp, record)
    os.replace(tmp, target)


def restore(workspace):
    if sys.platform != "win32" or any(os.getenv(key + "_EXE") for key, _ in PROGRAMS.values()):
        return "environment"
    try:
        path = location()
        if not path.exists():
            return "unbound"
        check(not path.is_symlink(), "拒绝链接配置")
        stored = load(path)
        choice = {k: v["path"] for k, v in stored.items() if k in PROGRAMS}
        checked = encode(choice, workspace)
        check(stored == checked, "程序已更新，请重新核实")
        activate(checked)
        return "verified"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        return "stale-rebind-required"
