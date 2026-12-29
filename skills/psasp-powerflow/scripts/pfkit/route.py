"""Conservative software routing and evidence collection for native exports."""
from __future__ import annotations

import importlib.util
import locale
import os
import re
import stat
import time
import xml.etree.ElementTree as ET
import sys

from . import native, protocol
from .common import check, digest, load, Problem, _physical
from .desktop import GUI_APPLICATIONS

EXPORT = {".png", ".jpg", ".jpeg", ".bmp", ".wmf", ".emf", ".pdf", ".svg",
          ".tif", ".tiff", ".csv", ".xlsx", ".txt"}
EXTENSION = {".psasp":"psasp", ".pro":"psasp", ".slg":"psasp", ".m":"matpower",
             ".xiidm":"powsybl", ".pwb":"powerworld", ".pfd":"powerfactory",
             ".sav":"psse", ".dss":"opendss", ".dyr":"psse", ".raw":"psse"}


def languages():
    try:
        loc = locale.getlocale()[0] or "und"
    except (ValueError, TypeError):
        loc = "und"
    return dict(system=loc, menu_matching=["zh-Hans", "zh-Hant", "en"],
                card_encodings=["ascii", "utf-8-sig", "utf-8", "gbk/cp936", "gb18030", "utf-16-le", "utf-16-be"])


def plan(path, task="inspect", *, allow_dc: bool = False):
    from .bridges import catalog
    check(task in ("inspect", "solve", "capture", "export", "compare"), "未知任务")
    info = None
    engines = catalog()
    apps = set()
    detect_opts = {"allow_dc": True} if allow_dc else None
    if path.is_dir():
        info = protocol.detect(path, detect_opts)
        if info["files"] or info["candidates"] or info.get("markers", {}).get("family_hints"):
            apps.add("psasp")
        for p in path.iterdir():
            if p.is_symlink() or not p.is_file():
                continue
            suffix = p.suffix.lower()
            if suffix in EXTENSION:
                apps.add(EXTENSION[suffix])
            if p.name.upper() in ("ST.CAL", "SST.CAL"):
                apps.add("psasp")
    elif path.name.upper() in native.INPUTS | native.RESULTS:
        apps.add("psasp")
    elif path.suffix.lower() == ".json":
        obj = load(path)
        if isinstance(obj, dict) and {"source", "lines", "loads"} <= obj.keys():
            apps.add("opendss")
    elif path.suffix.lower() in EXTENSION:
        apps.add(EXTENSION[path.suffix.lower()])
    elif path.suffix.lower() == ".dat" and path.stat().st_size < 64_000_000:
        with path.open("rb") as stream:
            if re.match(rb"PSASP\s*[67]\.", stream.read(64).lstrip(b"\xef\xbb\xbf ")):
                apps.add("psasp")
    app = next(iter(apps)) if len(apps) == 1 else None
    read = dict(application=app, candidates=sorted(apps), task=task, languages=languages(),
                execution=False, computer_use=False, interface=None, needs=[], next_action=None)
    if not app:
        read["needs"].append("请指定单个软件及作业，不能自动合并或替换")
        return read
    if task in ("capture", "export"):
        if app in GUI_APPLICATIONS and task == "export":
            read.update(interface="file receiver", next_action="collect", ready_for_delivery=False,
                        native_export_required=True)
            read["needs"].append("先启动收图，再用对应软件原生导出到新文件。仅界面受阻时经授权操作")
        elif app in GUI_APPLICATIONS:
            key = GUI_APPLICATIONS[app][0]
            read.update(interface="Win32", next_action="capture")
            if sys.platform != "win32" or not os.environ.get(key):
                read["needs"].append("交互式 Windows 与已核实的 " + key)
        elif app == "powsybl":
            read.update(interface="PowSyBl SLD", next_action="bridge")
        else:
            read["needs"].append("无可自动选取的绘图窗口")
    elif task == "compare":
        read.update(interface="files", next_action="audit")
    elif app == "psasp":
        info = info or protocol.detect(path.parent, detect_opts)
        read.update(project_family=info["project_family"], protocol=info["protocol"],
                    layout_fingerprint=info["layout_fingerprint"], warnings=info["warnings"],
                    lf_directory=info.get("lf_directory"), interface="PSASP files", next_action="detect")
        if ("lf-ac-input-prefix" in info["candidates"]
                or (allow_dc and "lf-acdc-input-prefix" in info["candidates"])):
            read.update(next_action="diagnose")
            if task == "solve":
                ready = info["probe"]["engine"]["status"] == "found"
                if not ready or info["probe"]["family_conflict"] or any("冲突" in w for w in info["warnings"]):
                    read["needs"].append("核对本机版本与 PSASP_LF_EXE，必要时用软件界面计算")
                else:
                    read.update(interface="PSASP LF", next_action="native")
                    read["needs"].append("核实单位、作业身份和输入指纹后明确授权")
        else:
            read["needs"].append("先用匹配版本的 PSASP 打开工程，定位本作业原生数据")
    elif app in ("matpower", "powsybl", "opendss"):
        read.update(interface=app, next_action="bridge")
        if app == "opendss" and path.suffix.lower() != ".json":
            read.update(next_action=None)
            read["needs"].append("不执行外来 DSS 脚本。使用结构化 OpenDSS 输入或原生窗口")
        if app == "powsybl":
            read["binding_found"] = importlib.util.find_spec("pypowsybl") is not None
        else:
            read["installation"] = engines.get(app)
    else:
        read.update(interface="Win32 read-only", next_action="desktop")
        read["needs"].append("当前仅支持已核实窗口的读取和截图，未调用该软件求解器")
    return read


def capture_export(path, dest, since_ns, seconds):
    """A fresh native file is evidence of export only, never of solver convergence."""
    check(type(seconds) is int and 1 <= seconds <= 300, "等待时间限 1 至 300 秒")
    ext = path.suffix.lower()
    check(ext in EXPORT, "不支持的导出文件后缀")
    parent_stat = _physical(path.parent)
    check(parent_stat is not None and stat.S_ISDIR(parent_stat.st_mode), "导出父目录不存在或为链接")
    previous, deadline = None, time.monotonic() + seconds
    while time.monotonic() < deadline:
        cur_parent = _physical(path.parent)
        check(cur_parent is not None and stat.S_ISDIR(cur_parent.st_mode)
              and os.path.samestat(parent_stat, cur_parent), "导出父目录身份变化，已停止监听")
        if path.exists():
            st = _physical(path)
            check(st is not None and stat.S_ISREG(st.st_mode) and path.resolve() == path
                  and st.st_nlink == 1,
                  "目标必须为普通文件")
            check(st.st_size <= 64_000_000, "文件太大")
            check(st.st_mtime_ns >= since_ns - 2_000_000_000, "导出文件早于本次请求")
            current = (st.st_size, st.st_mtime_ns)
            if st.st_size and previous == current:
                blob = path.read_bytes()
                after = _physical(path)
                check(after is not None and os.path.samestat(st, after)
                      and len(blob) == st.st_size and after.st_mtime_ns == st.st_mtime_ns,
                      "软件仍在写入，请稍后核对")
                from .deliver import _check_content, _DRAWINGS
                if ext in _DRAWINGS:
                    _check_content(ext, blob)
                else:
                    _signature(ext, blob)
                copy = dest / ("export" + ext)
                with copy.open("xb") as stream:
                    stream.write(blob)
                check(digest(path) == digest(copy), "保存后文件已变化")
                return dict(source="observed-export", file=copy.name, bytes=len(blob),
                            sha256=digest(copy), verified_simulation=False, producer_verified=False,
                            ready_for_delivery=False)
            previous = current
        time.sleep(.35)
    raise Problem("没有收到新导出文件，检查软件的另存为对话框、路径和写入权限")


def _signature(ext, data):
    checks = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",),
              ".jpeg": (b"\xff\xd8\xff",), ".bmp": (b"BM",), ".pdf": (b"%PDF-",),
              ".wmf": (b"\xd7\xcd\xc6\x9a", b"\x01\x00\x09\x00", b"\x02\x00\x09\x00"),
              ".tif": (b"II*\x00", b"MM\x00*"), ".xlsx": (b"PK\x03\x04",)}
    checks[".tiff"] = checks[".tif"]
    if ext in checks:
        check(data.startswith(checks[ext]), "文件头与导出类型不符")
    if ext == ".emf":
        check(data[40:44] == b" EMF", "EMF 签名错误")
    if ext == ".svg":
        text = data.decode("utf-8-sig")
        check(not re.search("(?i)<!DOCTYPE|<!ENTITY|<script|javascript:|onload=", text),
              "不接受活动 SVG 内容")
        check(ET.fromstring(text).tag.split("}")[-1] == "svg", "SVG 根元素错误")
    if ext == ".png":
        check(data[12:16] == b"IHDR" and data[-8:-4] == b"IEND", "PNG 内容不完整")
    if ext == ".pdf":
        check(b"%%EOF" in data[-1024:], "PDF 内容不完整")
