"""Candidate adapter for the PSASP short-circuit (SC) module.

The SC program name, its input cards and its report layout differ between
versions and have not been verified here. This module therefore only runs a
program the operator names in PSASP_SC_EXE, on an isolated copy of the job,
keeps every new or changed file as raw evidence and never interprets numbers.
Numbers enter the workflow only through scimport with an explicit mapping.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .. import textcodec
from ..common import Problem, _physical, check, digest, inside, save
from ..scratch import child_environment

MAX_FILE = 48 * 1024**2
MAX_TOTAL = 160 * 1024**2
DEFAULT_INPUTS = re.compile(
    r"^(?:LF\.(?:L\d|NL4|ML4)|ST\.(?:SCC|S\d{1,2}|L\d{1,2}|NS4)|SC\.(?:L\d{1,2}|DAT|TMP)|SCCAL\.DAT)$", re.I)
_NAME = re.compile(r"^[A-Za-z0-9_-]{1,24}\.[A-Za-z0-9]{1,4}$")
_SUCCESS = re.compile(r"短路计算(?:成功|完成|结束)|计算(?:成功|完成)|short[- ]circuit (?:calculation )?(?:completed|successful)",
                      re.I)
_FAILURE = re.compile(
    r"计算失败|运行失败|短路计算失败|未授权|(?:许可|授权|加密狗).{0,20}(?:失效|过期|错误|无效|失败|不存在|不足)|"
    r"(?:无效|缺少|未找到).{0,16}(?:许可|授权|加密狗)|不收敛|未收敛|错误|异常|"
    r"\b(?:fatal|abort(?:ed)?|failed|failure|error|dongle|licen[cs]e\s+(?:expired|invalid|error|failed|denied|not found))\b",
    re.I,
)
_FAILURE_EXEMPT = re.compile(
    r"(?:无(?:错误|异常|失败)|(?:错误|异常)数?\s*[:=：]?\s*0\b|\b0\s+errors?\b|\bno\s+errors?\b|"
    r"(?:许可(?:证)?|授权)(?:验证)?(?:成功|有效|正常)|licen[cs]e(?: check)?\s+(?:ok|valid|granted|passed))",
    re.I,
)
_ANSI_CTRL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _decode_console(blob: bytes) -> str:
    """Decode console stdout/stderr safely even when ANSI or backspace control bytes are present."""
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return _ANSI_CTRL.sub("", blob.decode(enc))
        except UnicodeDecodeError:
            continue
    return _ANSI_CTRL.sub("", blob.decode("gb18030", errors="replace"))


def _executable():
    check(os.name == "nt", "PSASP 短路原生计算仅支持 Windows，可先用 shortcircuit 做独立计算")
    raw = os.getenv("PSASP_SC_EXE", "")
    check(raw and not raw.startswith(("\\", "//")), "请在可信主机设置 PSASP_SC_EXE 指向已授权安装目录中的短路计算程序（PSASP 7.x 为 mscnew.exe）")
    from ..discovery import _local
    exe = _local(raw)
    check(exe is not None and exe.suffix.lower() == ".exe", "PSASP_SC_EXE 必须是本机实体 .exe 文件")
    check(exe.name.lower() != "wmms.exe",
          "PSASP 7.x 中 wmms.exe 为马达启动计算模块（MSCalc），短路核心程序通常为 mscnew.exe，请核对 PSASP_SC_EXE")
    pinned = os.getenv("PSASP_SC_SHA256")
    if pinned:
        check(digest(exe) == pinned.lower(), "短路计算程序摘要与本机配置不符")
    return exe


def _inventory(folder):
    out = {}
    total = 0
    for item in sorted(Path(folder).iterdir()):
        if not _NAME.fullmatch(item.name):
            continue
        st = _physical(item)
        if not st or not stat.S_ISREG(st.st_mode):
            continue
        check(st.st_size <= MAX_FILE, f"文件过大 {item.name}")
        total += st.st_size
        check(total <= MAX_TOTAL, "短路作业目录总大小超出上限")
        check(item.name.upper() not in out, f"存在大小写同名文件 {item.name}")
        out[item.name.upper()] = dict(name=item.name, bytes=st.st_size, mtime_ns=st.st_mtime_ns,
                                      sha256=hashlib.sha256(item.read_bytes()).hexdigest())
    return out


def plan(folder, options, *, inventory=None):
    """Read-only: which files would be copied, and whether a program is configured."""
    opt = dict(options or {})
    names = opt.get("inputs")
    present = _inventory(folder) if inventory is None else inventory
    if names is None:
        chosen = sorted(n for n in present if DEFAULT_INPUTS.match(n))
    else:
        check(isinstance(names, list) and all(isinstance(n, str) and _NAME.fullmatch(n) for n in names),
              "inputs 须为文件名列表，如 [\"LF.L1\", \"SC.L1\"]")
        chosen = sorted({n.upper() for n in names})
        missing = [n for n in chosen if n not in present]
        check(not missing, f"作业目录缺少输入 {missing}")
    check(any(re.fullmatch(r"LF\.L\d", n) for n in chosen), "短路计算需要同一作业的潮流输入卡 LF.L*")
    configured_raw = os.getenv("PSASP_SC_EXE", "")
    misconfigured_motor = Path(configured_raw).name.lower() == "wmms.exe" if configured_raw else False
    return dict(inputs=chosen, present=sorted(present), configured=bool(configured_raw) and not misconfigured_motor,
                misconfigured_motor_exe=misconfigured_motor,
                recommended_exe="mscnew.exe",
                verified=False,
                note=("检测到 PSASP_SC_EXE 指向 wmms.exe（马达启动模块），PSASP 7.x 短路核心程序应为 mscnew.exe"
                      if misconfigured_motor else "PSASP 7.x 短路核心程序为 mscnew.exe（由 SCCalc.dll 调度），结果需通过 scimport 与独立理论计算对账"))


def run(folder, dest, options, timeout=180, *, approval):
    check(type(timeout) is int and 1 <= timeout <= 1800, "timeout 必须在 1 至 1800 秒之间")
    exe = _executable()
    inventory = _inventory(folder)
    info = plan(folder, options, inventory=inventory)
    check(approval and approval.get("inputs") == {n: inventory[n]["sha256"] for n in info["inputs"]},
          "短路作业输入与本机授权不一致")
    installation = approval["installation"]
    check(exe.resolve(strict=True) == Path(installation["path"]), "短路程序路径与本机授权不一致")
    folder = Path(folder)
    check(not exe.is_relative_to(folder.resolve()), "计算程序不能来自待处理的作业目录")
    work = Path(dest) / "native-sc"
    work.mkdir()
    before = {}
    for name in info["inputs"]:
        blob = inside(folder, inventory[name]["name"]).read_bytes()
        before[name] = hashlib.sha256(blob).hexdigest()
        check(before[name] == approval["inputs"][name], "复制的输入与本机授权不一致")
        with (work / name).open("xb") as handle:
            handle.write(blob)
    log = dict(engine=exe.name, engine_sha256=digest(exe), timeout_seconds=timeout, inputs=before,
               started_utc=datetime.now(timezone.utc).isoformat(), ok=False, verified=False)
    try:
        check(log["engine_sha256"] == installation["sha256"], "短路程序摘要与本机授权不一致")
        started = time.time_ns()
        with (work / "stdout.log").open("x+b") as out, (work / "stderr.log").open("x+b") as err:
            with child_environment(dest, report=log.setdefault("cleanup", {})) as env:
                proc = subprocess.run([str(exe)], cwd=work, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                      timeout=timeout, check=False, shell=False, env=env)
            log["exit_code"] = proc.returncode
            check(proc.returncode == 0, f"短路程序返回 {proc.returncode}，请核查 native-sc 日志")
            out.seek(0)
            err.seek(0)
            out_blob = out.read(MAX_FILE + 1)
            err_blob = err.read(MAX_FILE + 1)
            check(len(out_blob) <= MAX_FILE and len(err_blob) <= MAX_FILE, "短路程序控制台日志超过读取上限")
            console = _decode_console(out_blob) + "\n" + _decode_console(err_blob)
        after = _inventory(work)
        check(before.keys() <= after.keys(), "短路程序删除了输入卡，结果不予采信")
        changed = {}
        for name, meta in after.items():
            if name in ("STDOUT.LOG", "STDERR.LOG"):
                continue
            if before.get(name) == meta["sha256"]:
                continue
            check(name not in before, f"短路程序改写了输入卡 {name}，结果不予采信")
            check(meta["mtime_ns"] >= started - 2_000_000_000, f"{name} 早于本次计算")
            changed[name] = meta
        check(changed, "短路程序没有生成任何新文件")
        text_parts = [console]
        binary_outputs = []
        for name, m in changed.items():
            if m["bytes"] >= 4_000_000:
                continue
            raw_bytes = inside(work, m["name"]).read_bytes()
            try:
                text_parts.append(textcodec.decode(raw_bytes)[0])
            except Problem:
                binary_outputs.append(name)
        text = "\n".join(text_parts)
        failures = sorted({
            line.strip() for line in text.splitlines()
            if _FAILURE.search(line) and not _FAILURE_EXEMPT.search(line)
        })[:20]
        success = bool(_SUCCESS.search(text))
        log.update(outputs=changed, binary_outputs=binary_outputs, success_text=success,
                   failure_lines=failures, ok=success and not failures)
        check(not failures, "短路程序输出含失败或许可提示：" + " | ".join(failures[:3]))
        return dict(source="psasp-sc-native-raw", ok=log["ok"], verified=False, success_text=success, outputs=changed,
                    binary_outputs=binary_outputs, inputs=before, engine=log["engine"], engine_sha256=log["engine_sha256"],
                    next="在原软件或输出文件中核对短路结果，用 scimport 按明确映射导入后再与独立计算对比")
    except subprocess.TimeoutExpired as exc:
        log["error"] = "timeout"
        raise Problem(f"短路程序超过 {timeout} 秒，保留隔离现场，未采信结果") from exc
    except Exception as exc:
        log.setdefault("error", str(exc))
        raise
    finally:
        log["ended_utc"] = datetime.now(timezone.utc).isoformat()
        save(Path(dest) / "native-sc-run.json", log)
