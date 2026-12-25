"""Bounded, read-only PSASP installation inventory. A suggestion never grants launch rights."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from itertools import islice, product
import os
from pathlib import Path
import re
import stat

from .common import digest
from .desktop import GUIS, _version
from .probe import ENGINES, conflicting_versions

_GUI = {name.lower() for name in GUIS}
_ENGINE = {name.lower() for name in ENGINES}
_NAMES = _GUI | _ENGINE
_MODULES = {
    "WMLFRTMsg.exe": "powerflow",
    "WMLFUPI.exe": "powerflow_upi",
    "LFCalcEXE.exe": "powerflow_calc",
    "mscnew.exe": "short_circuit",
    "wmms.exe": "motor_starting",
    "pstwin.exe": "transient_stability",
    "Wssteig.exe": "small_signal",
    "Wsstlin.exe": "small_signal_linear",
    "WMOPF70.exe": "opf",
    "WmRelay.exe": "relay",
    "curve.exe": "curve_viewer",
    "WMCURVE.EXE": "curve_viewer_legacy",
    "PSASPGEO.exe": "geographic_diagram",
    "GraphCfg.exe": "graph_config",
    "View3D.exe": "view_3d",
    "lf_report.exe": "powerflow_report",
    "sc_report.exe": "short_circuit_report",
    "opf_report.exe": "opf_report",
}
_BINS = ("bin", ".program", "program")
_LIMIT = 128
_PRIORITY = {"PSASP_UI_EXE": 7, "PSASP_LF_EXE": 7, "PSASP_INSTALL_DIR": 6,
             "extra": 5, "process": 4, "registry": 3, "common": 2, "PATH": 1}


def _local(raw, *, directory=False):
    """Reject UNC, mapped drives and reparse points before walking through them."""
    try:
        text = os.fsdecode(raw).strip()
        if text.startswith('"') and text.endswith('"'):
            text = text[1:-1]
        if (not text or text.startswith(("\\", "//")) or '"' in text
                or "\0" in text or len(text) > 32767):
            return None
        path = Path(text)
        if not path.is_absolute() or not path.name or ".." in path.parts:
            return None
        if os.name == "nt":
            if not re.fullmatch(r"[A-Za-z]:", path.drive) or ":" in text[2:]:
                return None
            drive = c.WinDLL("kernel32", use_last_error=True).GetDriveTypeW
            drive.argtypes, drive.restype = [w.LPCWSTR], w.UINT
            if drive(path.anchor) not in (2, 3, 6):
                return None
        for part in (*reversed(path.parents), path):
            st = part.lstat()
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
                return None
        if directory:
            return path if stat.S_ISDIR(st.st_mode) else None
        if stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
            return path
    except (TypeError, OSError, ValueError, OverflowError):
        pass
    return None


def _root(exe):
    base = exe.parent
    if base.name.lower() in _BINS and base.parent.name:
        base = base.parent
    return base


def _command_image(value):
    """Extract only the leading executable path. Never interpret arguments."""
    match = re.match(r'^\s*(?:"([^"]+\.exe)"|([^"]+?\.exe))(?=\s|,|$)', value, re.I)
    if match:
        path = Path(match.group(1) or match.group(2))
        if path.name.lower() in _NAMES:
            return path
    return None


def _registry():
    import winreg as reg

    def value(key, name):
        try:
            data, kind = reg.QueryValueEx(key, name)
            if kind in (reg.REG_SZ, reg.REG_EXPAND_SZ) and len(data) <= 32767:
                return os.path.expandvars(data)
        except OSError:
            pass
        return ""

    ms = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
    keys = [(r"SOFTWARE\PSASP" + tag, ("InstallPath", "InstallDir", "Path", ""))
            for tag in ("", "6", "7")]
    keys.extend((ms + "\\App Paths\\" + name, ("",)) for name in sorted(_NAMES))
    keys.extend((rf"SOFTWARE\Classes\{cls}\shell\open\command", ("",))
                for cls in ("psaspfile", "PSASP"))
    for hive, label in ((reg.HKEY_CURRENT_USER, "HKCU"), (reg.HKEY_LOCAL_MACHINE, "HKLM")):
        for bits, view in ((64, reg.KEY_WOW64_64KEY), (32, reg.KEY_WOW64_32KEY)):
            access = reg.KEY_READ | view
            source = f"registry:{label}:{bits}"
            for key, fields in keys:
                try:
                    with reg.OpenKey(hive, key, 0, access) as handle:
                        for field in fields:
                            data = value(handle, field)
                            image = _command_image(data)
                            if image:
                                yield source, image
                            elif data and "App Paths" not in key and "Classes" not in key:
                                yield source, data
                except OSError:
                    continue
            try:
                with reg.OpenKey(hive, ms + r"\Uninstall", 0, access) as uninstall:
                    for i in range(min(reg.QueryInfoKey(uninstall)[0], 1024)):
                        try:
                            sub = reg.EnumKey(uninstall, i)
                            with reg.OpenKey(uninstall, sub, 0, access) as handle:
                                title = value(handle, "DisplayName")
                                if not re.search(r"(?i)\bPSASP(?![a-z])|电力系统分析综合程序", title):
                                    continue
                                location = value(handle, "InstallLocation")
                                image = _command_image(value(handle, "DisplayIcon"))
                                if location:
                                    yield source, location
                                if image:
                                    yield source, image
                        except OSError:
                            continue
            except OSError:
                continue


def _running():
    """Toolhelp names first. Query image paths only for exact allowlisted names."""
    class Process(c.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD),
                    ("heap", c.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                    ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD),
                    ("exe", w.WCHAR * 260)]

    kernel = c.WinDLL("kernel32", use_last_error=True)

    def api(name, result, *args):
        fn = getattr(kernel, name)
        fn.argtypes, fn.restype = list(args), result
        return fn

    snapshot = api("CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)
    first = api("Process32FirstW", w.BOOL, w.HANDLE, c.POINTER(Process))
    follow = api("Process32NextW", w.BOOL, w.HANDLE, c.POINTER(Process))
    open_process = api("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    image = api("QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR,
                c.POINTER(w.DWORD))
    close = api("CloseHandle", w.BOOL, w.HANDLE)
    handle = snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if handle in (None, c.c_void_p(-1).value):
        return
    try:
        entry = Process()
        entry.size = c.sizeof(Process)
        for i in range(4096):
            if not (first if not i else follow)(handle, c.byref(entry)):
                break
            if entry.exe.lower() not in _NAMES:
                continue
            proc = open_process(0x1000, False, entry.pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not proc:
                continue
            try:
                buf = c.create_unicode_buffer(32768)
                size = w.DWORD(len(buf))
                if image(proc, 0, buf, c.byref(size)) and Path(buf.value).name.lower() == entry.exe.lower():
                    yield "process", buf.value
            finally:
                close(proc)
    finally:
        close(handle)


def _common():
    for name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "LOCALAPPDATA"):
        base = os.getenv(name)
        if base:
            yield "common", Path(base) / "Programs" if name == "LOCALAPPDATA" else Path(base)
    # Only named folders, never enumerate a drive root.
    for drive in ("C:/", "D:/", "E:/"):
        for pf in ("Program Files", "Program Files (x86)"):
            yield "common", Path(drive) / pf
        for suffix in ("", "6", "6.2", "7", "7.0", "7.4", "7.41", "7.4.1"):
            yield "common", Path(drive) / ("PSASP" + suffix)


def _requires_admin(path):
    """Read-only PE manifest check (never launches the executable)."""
    try:
        if not path or not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
            return False
        data = path.read_bytes()
        match = re.search(rb'requestedExecutionLevel[^>]*level=["\']([^"\']+)["\']', data)
        return bool(match and match.group(1).lower() == b"requireadministrator")
    except OSError:
        return False


def _scan_modules(home):
    """Read-only inventory of sibling PSASP companion executables in one install folder."""
    found = {}
    for name, role in _MODULES.items():
        candidate = home / name
        if _local(candidate):
            found[role] = dict(name=name, file_version=_resource(candidate),
                               requires_admin=_requires_admin(candidate))
    return found


def _resource(path):
    try:
        version = _version(path)
        if re.fullmatch(r"\d+(?:\.\d+){1,3}", version or ""):
            return version
    except (AttributeError, OSError, ValueError):
        pass
    return None


def discover(extra_roots=()):
    """Find local installations, never changing environment variables or starting programs."""
    roots, explicit, warnings, seen = {}, {}, [], set()
    truncated = False
    invalid = False

    def add(source, raw):
        nonlocal truncated
        if not raw:
            return
        path = Path(str(raw).strip().strip('"'))
        if path.name.lower() in _NAMES:
            image = _local(path)
            if not image:
                return
            path = _root(image)
        root = _local(path, directory=True)
        if root:
            if root not in roots and len(roots) >= _LIMIT:
                truncated = True
                return
            roots.setdefault(root, set()).add(source)

    for key, names in (("PSASP_UI_EXE", _GUI), ("PSASP_LF_EXE", _ENGINE)):
        raw = os.environ.get(key)
        if raw:
            path = _local(raw)
            if not path or path.name.lower() not in names:
                warnings.append(f"{key} 无效或不是本机普通文件")
                invalid = True
            else:
                explicit[key] = path
                add(key, path)
    configured = os.getenv("PSASP_INSTALL_DIR")
    if configured:
        base = _local(configured, directory=True)
        if base:
            add("PSASP_INSTALL_DIR", base)
        else:
            invalid = True
            warnings.append("PSASP_INSTALL_DIR 不可用")
    if isinstance(extra_roots, (str, os.PathLike)):
        extra_roots = (extra_roots,)
    for i, root in enumerate(islice(extra_roots, 33)):
        if i == 32:
            truncated = True
            break
        add("extra", root)
    if os.name == "nt":
        for supplier in (_running, _registry, _common):
            try:
                for i, (source, path) in enumerate(supplier()):
                    if i >= _LIMIT:
                        truncated = True
                        break
                    add(source, path)
            except (ImportError, OSError, AttributeError):
                warnings.append("部分 Windows 安装线索不可读")
    for raw in os.environ.get("PATH", "").split(os.pathsep, 96)[:96]:
        # A bare PATH entry does not imply that sibling folders are trustworthy.
        if raw and Path(raw.strip('"')).name.lower() not in _NAMES:
            add("PATH", raw)

    # Limit every search to named product children and bin/.program/program.
    images = {}
    budget = 512

    def visit(folder, sources, level):
        nonlocal budget, truncated
        identity = (folder, frozenset(sources), level)
        if identity in seen:
            return
        seen.add(identity)
        if budget <= 0:
            truncated = True
            return
        budget -= 1
        try:
            with os.scandir(folder) as entries:
                for i, entry in enumerate(entries):
                    if i >= 2048:
                        # PATH-only locations are hints, never auto-selected.
                        if sources != {"PATH"}:
                            truncated = True
                        break
                    key = entry.name.lower()
                    if key in _NAMES:
                        path = _local(entry.path)
                        if path:
                            if len(images) >= _LIMIT and path not in images:
                                truncated = True
                                return
                            images.setdefault(path, set()).update(sources)
                    elif sources != {"PATH"} and level < 2 and (
                            key in _BINS or (level == 0 and key.startswith("psasp"))):
                        child = _local(entry.path, directory=True)
                        if child:
                            visit(child, sources - {"PATH"}, level + 1)
        except OSError:
            return

    for root, sources in roots.items():
        visit(root, sources, 0)

    groups, versions = {}, {}
    for path in images:
        home = _root(path)
        if not home.name:
            continue
        group = groups.setdefault(home, ([], []))
        group[0 if path.name.lower() in _GUI else 1].append(path)
        versions[path] = _resource(path)
    candidates, choices, hashes = [], [], {}
    for home, (guis, engines) in groups.items():
        for gui, engine in product(guis or [None], engines or [None]):
            if len(candidates) >= _LIMIT:
                truncated = True
                break
            sources = sorted(images.get(gui, set()) | images.get(engine, set()))
            gv, ev = versions.get(gui), versions.get(engine)
            conflict = conflicting_versions(gv, ev)
            matches = (explicit.get("PSASP_UI_EXE", gui) == gui and
                       explicit.get("PSASP_LF_EXE", engine) == engine and
                       (not configured or "PSASP_INSTALL_DIR" in sources))
            for name, path in (("PSASP_UI_SHA256", gui), ("PSASP_LF_SHA256", engine)):
                pin = os.getenv(name)
                if pin:
                    if path and path not in hashes:
                        try:
                            hashes[path] = digest(path)
                        except OSError:
                            hashes[path] = None
                    if not path or hashes.get(path) != pin.lower():
                        matches = False
                        conflict = True
            rank = max(_PRIORITY[s.split(":")[0]] for s in sources)
            item = dict(root=str(home), gui=str(gui) if gui else None,
                        engine=str(engine) if engine else None, gui_version=gv, engine_version=ev,
                        conflict=conflict, sources=sources, matches_configuration=matches,
                        gui_requires_admin=_requires_admin(gui) if gui else False,
                        engine_requires_admin=_requires_admin(engine) if engine else False,
                        modules=_scan_modules(home))
            candidates.append(item)
            if matches and rank > 1:
                choices.append((rank, item))
    candidates.sort(key=lambda x: (x["root"], x["gui"] or "", x["engine"] or ""))
    if (explicit or configured) and not choices:
        warnings.append("未找到与全部显式路径及摘要一致的本机安装，请核对配置")
    selected = None
    if choices and not invalid and not truncated:
        highest = max(rank for rank, _ in choices)
        best = [item for rank, item in choices if rank == highest]
        if len(best) == 1 and not best[0]["conflict"]:
            item = best[0]
            gui_ver_ok = not item["gui"] or (item["gui_version"] or "").startswith(("6.", "7."))
            engine_ver_ok = not item["engine"] or (item["engine_version"] or "").startswith(("6.", "7."))
            # Many PSASP 7.x builds omit Win32 VERSIONINFO in WMLFRTMsg.exe while embedding it in PSASP.exe.
            engine_unversioned_sibling = bool(
                item["gui"] and item["engine"] and gui_ver_ok and item["engine_version"] is None
            )
            if (gui_ver_ok and engine_ver_ok) or engine_unversioned_sibling or highest >= _PRIORITY["extra"]:
                selected = item
                if engine_unversioned_sibling:
                    warnings.append("潮流计算程序未嵌入 Windows 文件版本资源，已按同目录图形程序版本选定，请对照工程头与软件关于页复核")
                elif not (gui_ver_ok and engine_ver_ok):
                    warnings.append("显式路径已定位，部分程序的版本未确认，请对照软件关于页")
    if truncated:
        warnings.append("达到扫描上限，请缩小候选范围")
    if candidates and not selected:
        warnings.append("安装线索不唯一、版本未知或配置冲突，请在现场明确选择")
    return dict(candidates=candidates, selected=selected, warnings=warnings, truncated=truncated,
                windows=os.name == "nt", read_only=True, runtime_verified=False)
