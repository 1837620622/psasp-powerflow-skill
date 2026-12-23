"""Read-only, local PSASP version inventory. 传康Kk."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .common import Problem, check, env_path
from .desktop import _target, _version

TARGET = "7.4.1"
ENGINES = ("WMLFRTMsg.exe", "Wmlfmsg.exe")
GUIS = ("PSASP.exe", "PSASP7.exe", "PSASP7.4.exe", "PSASP7.4.1.exe")


def _family(version):
    # Some community summaries say "7.41". Never expand that into "7.4.1".
    if re.fullmatch(r"7\.4\.1(?:\.\d+)?", version):
        return "target-file-version"
    if re.fullmatch(r"7\.41(?:\.\d+){0,2}", version):
        return "7.41-hint-only"
    return "unknown" if version == "unknown" else "different-file-version"


def _metadata(path):
    try:
        version = _version(path)
    except (OSError, ValueError, AttributeError):
        version = "unknown"
    return dict(name=path.name, file_version=version, match=_family(version))


def _local(key):
    raw = os.environ.get(key)
    check(raw and not raw.startswith(("\\", "//")), "不是本机绝对路径")
    path = env_path(key)
    check(path and not str(path).startswith(("\\", "//")), "只接受本机文件")
    return path


def _configured(key):
    if not os.environ.get(key):
        return {"status": "unset"}
    try:
        if key == "PSASP_UI_EXE":
            path = _target()
        else:
            path = _local(key)
            check(path.is_file() and path.name.lower() in {v.lower() for v in ENGINES},
                  "不支持的潮流引擎文件")
        return dict(status="found", **_metadata(path))
    except FileNotFoundError:
        return {"status": "not-found"}
    except (OSError, Problem, RuntimeError, ValueError):
        return {"status": "inaccessible-or-invalid"}


def probe() -> dict:
    """Report version hints only, without invoking or licensing any application."""
    result = dict(target=TARGET, platform=sys.platform, windows=sys.platform == "win32",
                  gui={"status": "windows-only"}, engine={"status": "windows-only"},
                  hints=[], mutations_enabled=False, runtime_verified=False)
    if not result["windows"]:
        result["next"] = "本机可独立复算、导入结果、生成图表。原生仿真和界面操作请在 Windows 主机执行。"
        return result
    result["gui"] = _configured("PSASP_UI_EXE")
    result["engine"] = _configured("PSASP_LF_EXE")
    result["mutations_enabled"] = (os.environ.get("PSASP_ALLOW_UI") == "1"
                                   and result["gui"]["status"] == "found")
    if os.environ.get("PSASP_INSTALL_DIR"):
        try:
            root = _local("PSASP_INSTALL_DIR")
            check(root.is_dir(), "路径不是文件夹")
            for part in ("", "bin", ".program"):
                folder = root / part
                if not folder.is_dir() or folder.resolve() != folder:
                    continue
                for name in (*GUIS, *ENGINES):
                    test = folder / name
                    if test.is_file() and not test.is_symlink() and test.resolve() == test:
                        result["hints"].append(dict(relative=test.relative_to(root).as_posix(),
                                                    **_metadata(test)))
        except (OSError, RuntimeError, ValueError):
            result["hint_error"] = "PSASP_INSTALL_DIR 不存在、不可访问或不是本机目录"
    result["next"] = ("分别对照文件版本、软件关于页和作业格式。7.41 仅为线索。"
                      "程序存在不代表版本、模块授权、桌面会话或结果有效性已验证。")
    return result
