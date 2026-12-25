"""Read-only, local PSASP version inventory. 传康Kk."""
from __future__ import annotations

import os
import re
import sys

from .common import Problem, check, digest, env_path
from .desktop import GUIS, _target, _version

TARGET = "7.4.1"
ENGINES = ("WMLFRTMsg.exe", "Wmlfmsg.exe")
SC_ENGINES = ("mscnew.exe",)  # wmms.exe 是马达启动计算（MSCalc），不是短路核心


def file_family(version):
    """Only the version resource, never an assumption about project compatibility."""
    if re.fullmatch(r"[67](?:\.\d+){1,3}", version):
        return version[0] + ".x"
    return "unknown"


def _family(version):
    # Some community summaries say "7.41". Never expand that into "7.4.1".
    if re.fullmatch(r"7\.4\.1(?:\.\d+)?", version):
        return "target-file-version"
    if re.fullmatch(r"7\.41(?:\.\d+){0,2}", version):
        return "7.41-hint-only"
    return "unknown" if version == "unknown" else "different-file-version"


def conflicting_versions(gui, engine):
    """Compare published version components up to patch, excluding build numbers."""
    if not all(isinstance(x, str) and re.fullmatch(r"\d+(?:\.\d+){1,3}", x)
               for x in (gui, engine)):
        return False
    return gui.split(".")[:3] != engine.split(".")[:3]


def _resources(engine):
    # Files reported in public community examples. Do not load vendor DLLs
    # or infer that every release must include these filenames.
    result = {}
    for name in ("WMLFRTMsg.dll", "UDCore.dll", "fastdb.dll", "lforDLL.DLL"):
        candidate = engine.parent / name
        try:
            if candidate.is_file() and not candidate.is_symlink() and candidate.resolve() == candidate:
                result[name] = _metadata(candidate)["file_version"]
        except (ValueError, OSError, RuntimeError):
            continue
    return result


def _metadata(path):
    try:
        version = _version(path)
    except (OSError, ValueError, AttributeError):
        version = "unknown"
    return dict(name=path.name, file_version=version, family=file_family(version),
                match=_family(version))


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
        elif key == "PSASP_SC_EXE":
            path = _local(key)
            if path.is_file() and path.name.lower() == "wmms.exe":
                return dict(status="misconfigured-motor-exe", **_metadata(path),
                            detail="wmms.exe 为马达启动模块（MSCalc），PSASP 7.x 短路核心程序为 mscnew.exe")
            check(path.is_file() and path.name.lower() in {v.lower() for v in SC_ENGINES},
                  "不支持的短路计算程序文件")
            pinned = os.environ.get("PSASP_SC_SHA256")
            if pinned:
                check(digest(path) == pinned.lower(), "短路程序摘要与本机配置不符")
        else:
            path = _local(key)
            check(path.is_file() and path.name.lower() in {v.lower() for v in ENGINES},
                  "不支持的潮流引擎文件")
            pinned = os.environ.get("PSASP_LF_SHA256")
            if pinned:
                check(digest(path) == pinned.lower(), "引擎摘要与本机配置不符")
        info = dict(status="found", **_metadata(path))
        if key == "PSASP_LF_EXE":
            info["adjacent_dll_versions"] = _resources(path)
        return info
    except FileNotFoundError:
        return {"status": "not-found"}
    except (OSError, Problem, RuntimeError, ValueError):
        return {"status": "inaccessible-or-invalid"}


def probe() -> dict:
    """Report version hints only, without invoking or licensing any application."""
    result = dict(target=TARGET, platform=sys.platform, windows=sys.platform == "win32",
                  gui={"status": "windows-only"}, engine={"status": "windows-only"},
                  hints=[], mutations_enabled=False, runtime_verified=False,
                  version_hints=["6.x", "7.x", "7.4.1"], installed_family="unknown",
                  family_conflict=False, version_conflict=False, exact_version_verified=False)
    if not result["windows"]:
        result["next"] = "可只读检查工程和已有原生结果。运行引擎和操作界面需要已授权的 Windows 主机。"
        return result
    result["gui"] = _configured("PSASP_UI_EXE")
    result["engine"] = _configured("PSASP_LF_EXE")
    if os.environ.get("PSASP_SC_EXE"):
        result["sc_engine"] = _configured("PSASP_SC_EXE")
    families = {result[k].get("family", "unknown") for k in ("gui", "engine")}
    families.discard("unknown")
    if len(families) == 1:
        result["installed_family"] = families.pop()
    elif len(families) > 1:
        result["family_conflict"] = True
    result["version_conflict"] = conflicting_versions(
        result["gui"].get("file_version"), result["engine"].get("file_version"))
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
    result["next"] = ("分别对照文件版本、软件关于页和作业格式。7.41 不等于 7.4.1。"
                      "程序存在不代表版本、模块授权、桌面会话或结果有效性已验证。")
    return result
