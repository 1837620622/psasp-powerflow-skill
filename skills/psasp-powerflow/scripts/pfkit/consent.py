"""Local, single-use approval for one reviewed solver request. No vendor imports."""
from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import time

from . import VERSION, bridges, field, native
from .common import Problem, _physical, check, digest, fingerprint, inside, load, workspace_root

COMMANDS = ("native", "batch", "fieldtest", "bridge", "scnative")
TTL = 180
_MISSING = "缺少匹配的本机单次授权，或授权已过期、已使用。请由本人在本机终端运行 scripts/approve.py"


def _binary(path, root):
    path = path.resolve(strict=True)
    check(path.is_file() and not path.is_relative_to(root), "引擎必须位于工作区之外")
    info = dict(path=str(path), sha256=digest(path))
    if os.name == "nt":
        from .desktop import _version
        info["file_version"] = _version(path)
    return info


def _bridge(engine, root):
    if engine == "matpower":
        exe, folder = bridges._installation(root)
        return dict(runtime=_binary(exe, root), root=str(folder),
                    runpf=digest(folder / "lib/runpf.m"))
    if engine == "opendss":
        bridges._dss_available()
        import winreg
        clsid = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r"OpenDSSEngine.DSS\CLSID")
        dll = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\InprocServer32")
        path = Path(os.path.expandvars(dll.strip('"')))
        check(path.is_absolute() and not str(path).startswith("\\"), "需要本机 OpenDSS COM DLL")
        return dict(clsid=clsid, runtime=_binary(path, root),
                    pywin32=importlib.metadata.version("pywin32"))
    spec = importlib.util.find_spec("pypowsybl")
    check(spec and spec.origin, "缺少 PowSyBl 原生组件，请安装 pypowsybl，未执行计算")
    package = Path(spec.origin)
    binaries = {p.name: digest(p) for p in package.parent.iterdir()
                if p.is_file() and p.suffix.lower() in (".so", ".pyd", ".dll", ".dylib")}
    return dict(version=importlib.metadata.version("pypowsybl"),
                module=_binary(package, root), libraries=binaries)


def _batch(service, other, options, input_hash):
    from .service import sealed
    check(other, "请指定 prepare 运行目录 --other")
    folder = service.resolve(other)
    sealed(folder, "prepare")
    plan = load(inside(folder, "plan.json"))
    check(fingerprint(plan) == options.get("plan_hash"), "计划摘要不一致")
    check(plan["input_hash"] == input_hash, "输入已有变化，请重新制定计划")
    check(1 <= len(plan["cases"]) <= 100, "计划大小错误")
    return dict(path=str(folder), cases=[
        dict(name=c["name"], changes=len(c["patches"]), input_hash=c["after_hash"])
        for c in plan["cases"]])


def _request(service, command, path=None, *, options=None, profile=None, other=None, engine=None):
    check(command in COMMANDS, "本机授权只用于原生求解、批量、实机测试、短路原生计算和外部引擎")
    check(other is None or command == "batch", "--other 只适用于批量计划")
    check(options is None or isinstance(options, dict), "options 必须为 JSON 对象")
    opt = dict(options or {})
    root = service.root
    src = service.resolve(path) if path is not None else None
    req = dict(version=VERSION, python=sys.executable, root=str(root), command=command,
               path=str(src) if src else None, options=opt)
    if command == "bridge":
        check(engine in ("matpower", "opendss", "powsybl") and profile is None,
              "bridge 需指定引擎且不接受 profile")
        if engine == "powsybl":
            from .powsybl import _options
            opt.setdefault("timeout", 120)
            _options(opt, src is None)
        else:
            check(src and set(opt) <= {"timeout"}, "请指定输入算例，参数只接受 timeout")
            opt.setdefault("timeout", 120)
        if src:
            check(src.is_file() and 0 < src.stat().st_size <= 32_000_000, "需要单一算例文件")
        extra = {}
        pos = opt.get("slg_positions") if engine == "powsybl" else None
        if pos:
            pos_file = service.resolve(pos)
            check(pos_file.is_file() and not pos_file.is_symlink(), "坐标文件须为工作区内的普通文件")
            extra["slg_positions_sha256"] = digest(pos_file)
        return dict(req, engine=engine, installation=_bridge(engine, root), **extra,
                    input_hash=digest(src) if src else fingerprint("PowSyBl IEEE14"),
                    case=src.name if src else "PowSyBl IEEE14")

    check(src and engine is None, "请指定作业目录，PSASP 不接受 --engine")
    if command == "scnative":
        from .short_circuit import native_sc
        check(profile is None and src.is_dir(), "短路原生计算需要作业目录，不接受 profile")
        opt.setdefault("timeout", 180)
        inventory = native_sc._inventory(src)
        plan = native_sc.plan(src, opt, inventory=inventory)
        return dict(req, job=str(src), engine="PSASP-SC", inputs={n: inventory[n]["sha256"] for n in plan["inputs"]},
                    installation=_binary(native_sc._executable(), root))
    opt.setdefault("timeout", 120)
    folder = field.selected_folder(src) if command == "fieldtest" else src
    cfg = None
    if profile is not None:
        cfg = load(service.resolve(profile))
        native._check_profile(cfg)
    _, files, case = native._source(folder, allow_dc=bool(cfg and cfg.get("allow_dc", False)))
    input_hash = native._input_hash(files)
    req.update(job=str(folder), case=case["case_name"], input_hash=input_hash,
               engine="PSASP")
    if profile is not None:
        f = service.resolve(profile)
        check(cfg.get("expected_input_hash") == input_hash, "需要绑定本作业输入指纹的配置")
        req["profile"] = dict(path=str(f), sha256=digest(f), settings=cfg)
    else:
        check(command == "fieldtest", "请指定本作业 profile")
    if command == "batch":
        req["plan"] = _batch(service, other, opt, input_hash)
    req["installation"] = _binary(native._executable(), root)
    if command == "fieldtest":
        opt.setdefault("hwnd", None)
        opt.setdefault("capture", True)
        if opt["capture"] and os.getenv("PSASP_UI_EXE"):
            from .desktop import _target
            req["gui"] = _binary(_target(), root)
    return req


def _store(service):
    home = Path.home().resolve(strict=True)
    folder = home / ".psasp-powerflow-consent"
    check(not folder.is_relative_to(service.root) and not service.root.is_relative_to(folder),
          "授权目录与工作区不能重叠")
    folder.mkdir(mode=0o700, exist_ok=True)
    folder = workspace_root(folder, create=False)
    _private(folder, directory=True)
    return folder


def _private(path, *, directory=False):
    info = _physical(path)
    check(info and (stat.S_ISDIR(info.st_mode) if directory else
                    stat.S_ISREG(info.st_mode) and info.st_size <= 1024), _MISSING)
    if os.name != "nt":
        check(info.st_uid == os.getuid() and not info.st_mode & 0o077,
              "授权记录必须仅当前账户可读写")


def _terminal():
    return all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout))


def _challenge():
    return secrets.token_hex(4)


def _publish(folder, key):
    # The receipt alone is insufficient. The matching witness is removed atomically
    # on first use, so restoring a saved receipt cannot replay a spent approval.
    nonce = secrets.token_hex(16)
    record = dict(digest=key, nonce=nonce, issued=time.time())
    witness = folder / (fingerprint(record) + ".armed")
    pending = folder / (nonce + ".tmp")
    try:
        fd = os.open(pending, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            json.dump(record, f)
        witness.touch(mode=0o600, exist_ok=False)
        os.replace(pending, folder / (key + ".json"))
    finally:
        pending.unlink(missing_ok=True)


def _take(folder, key):
    """Atomically remove a matching receipt and disarm it, even on a new review."""
    pending = folder / (key + ".json")
    claim = folder / (secrets.token_hex(16) + ".claim")
    try:
        os.replace(pending, claim)
    except FileNotFoundError:
        return None
    try:
        _private(claim)
        record = load(claim)
        check(isinstance(record, dict) and record.get("digest") == key, _MISSING)
        witness = folder / (fingerprint(record) + ".armed")
        _private(witness)
        witness.unlink()
        return record.get("issued")
    except (ValueError, OSError) as exc:
        raise Problem(_MISSING) from exc
    finally:
        claim.unlink(missing_ok=True)


def approve(service, command, path=None, **params):
    """Terminal entry point only. Never register this function as an MCP tool."""
    check(_terminal(), "请本人从本机交互终端确认，拒绝管道或重定向")
    folder = _store(service)
    request = _request(service, command, path, **params)
    key = fingerprint(request)
    # Cancelling or interrupting this prompt must not leave an older grant usable.
    _take(folder, key)
    print("请核对本次求解的引擎、输入、配置和全部工况。运行可能占用许可证并写入工作区。")
    if command == "fieldtest" and request["options"]["capture"]:
        print("将尝试保存当前 PSASP 窗口截图。")
    # Escape control, bidirectional and other non-printing characters from project data.
    text = json.dumps(request, indent=2, ensure_ascii=False, allow_nan=False)
    print("".join(c if c == "\n" or c.isprintable() else ascii(c)[1:-1] for c in text))
    print(f"摘要 {key}，批准后 {TTL} 秒内仅一次有效。")
    challenge = _challenge()
    answer = input(f"同意请手动输入 {challenge}，其他输入取消 > ")
    check(answer == challenge, "已取消本机授权")
    check(fingerprint(_request(service, command, path, **params)) == key, "核对期间请求发生变化")
    _publish(folder, key)
    print("已授权本次请求，尚未启动求解器。")


def consume(service, command, path=None, *, calibration=None, **params):
    """Require an exact, unspent local grant before any solver side effect."""
    request = _request(service, command, path, **params)
    if calibration is not None:
        check("profile" in request, "未指定校准文件")
        cfg = request["profile"]["settings"]
        check(cfg.get("require_trace", True) is True and
              fingerprint(calibration) == fingerprint(dict(cfg, require_trace=True)),
              "正在执行的配置与本次核对的文件不一致")
    _consume_key(service, fingerprint(request))
    return request


def _consume_key(service, key):
    issued = _take(_store(service), key)
    check(type(issued) in (int, float) and 0 <= time.time() - issued < TTL, _MISSING)
