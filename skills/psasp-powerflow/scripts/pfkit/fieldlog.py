"""Local field evidence. The small handoff ZIP is generated from public fields only."""
from __future__ import annotations

import json
import platform
import re
import sys
import time
import traceback
from zipfile import ZipFile, ZIP_DEFLATED

from . import VERSION, native
from .common import digest, load, new_run, save, seal, verify

STAGES = {
    "environment": "检查 Python、Windows 交互桌面和依赖是否可用。",
    "discovery": "核对安装位置、文件版本及是否同时装有多个版本。可以手动指定安装目录。",
    "binding": "检查引擎、图形程序及本地记录的摘要。升级后请重新运行实机测试选择程序。",
    "project": "选择包含 LF.L0、LF.L1 的同一作业 Temp，保留原文件时间。",
    "snapshot": "等待软件写盘结束，检查文件占用、权限、空间和同名卡片。",
    "profile": "核对输入指纹、基准容量和方向。移开过期配置后可以只查原始单位。",
    "capture_before": "核对程序路径与当前作业，保持窗口可见，关闭遮挡和弹窗。",
    "native": "核查授权、工作目录、退出码、LF.CAL、LFCAL.LIS 和本轮新增结果。",
    "capture_after": "切回已选择的 PSASP 窗口，检查弹窗、标题和桌面状态。",
    "export": "检查结果表、磁盘空间和 Excel 依赖。",
    "comparison": "对照参考作业，检查电压、相角、两端功率方向和原始单位。",
    "complete": "核对原生文件、运行回执和图窗所显示的作业。",
}


def _error_code(exc):
    msg = str(exc)
    rules = (("超时", "TIMEOUT"), ("编码", "ENCODING"), ("冲突", "CONFLICT"),
             ("指纹", "INPUT_CHANGED"), ("摘要", "DIGEST"), ("版本", "VERSION"),
             ("结果", "RESULTS"), ("失配", "MISMATCH"), ("遮挡", "OCCLUDED"),
             ("窗口", "WINDOW"), ("取消", "CANCELLED"), ("工作区", "WORKSPACE"),
             ("退出码", "EXIT_CODE"), ("计算引擎", "ENGINE"), ("Python", "PYTHON"))
    return next((code for text, code in rules if text in msg), "CHECK_FAILED")


class Journal:
    def __init__(self, root):
        self.root = root
        self.folder = new_run(root, "fieldtest")
        self.started = time.monotonic()
        self.stage = "environment"
        self.local = {}
        self.safe = dict(version=VERSION, os=sys.platform, python=platform.python_version(),
                         events=[], errors=[], ok=False, native_tested=False, screenshot=False,
                         calibrated=False, raw_export=False)
        self.step(self.stage)

    def step(self, name):
        self.stage = name
        event = dict(stage=name, elapsed_ms=round((time.monotonic() - self.started) * 1000))
        self.safe["events"].append(event)
        with (self.folder / "progress.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def note(self, exc):
        code = _error_code(exc)
        frame = traceback.extract_tb(exc.__traceback__)[-1:] if exc.__traceback__ else []
        event = dict(stage=self.stage, code=code, error=type(exc).__name__,
                     hint=STAGES[self.stage])
        if frame:
            event["line"] = frame[0].lineno
        for attr in ("winerror", "errno"):
            n = getattr(exc, attr, None)
            if type(n) is int:
                event[attr] = n
        self.safe["errors"].append(event)
        self.local.setdefault("messages", []).append(dict(stage=self.stage, detail=str(exc)[:3000]))
        with (self.folder / "private.log").open("a", encoding="utf-8-sig") as out:
            traceback.print_exception(exc, file=out)

    def versions(self, choice):
        for field in ("gui_version", "engine_version"):
            value = str(choice.get(field, ""))
            self.safe[field] = value if re.fullmatch(r"\d{1,5}(?:\.\d{1,5}){1,3}", value) else "unknown"

    def finish(self):
        run = self.folder / "native-run.json"
        # Do not pass raw stdout, exception text, file paths or topology to support.zip.
        if run.is_file() and not run.is_symlink():
            info = load(run)
            if type(info.get("exit_code")) is int:
                self.safe["exit_code"] = info["exit_code"]
            self.safe["has_receipt"] = True
        files = {}
        for name in sorted(native.RESULTS):
            p = self.folder / "native-temp" / name
            if p.is_file() and not p.is_symlink():
                files[name] = "present" if p.stat().st_size else "empty"
        self.safe["result_files"] = files
        self.safe["elapsed_ms"] = round((time.monotonic() - self.started) * 1000)
        report = dict(self.safe, **self.local)
        save(self.folder / "report.json", report)
        save(self.folder / "support.json", self.safe)
        if self.safe.get("discovery_only"):
            status = "安装检查通过，未执行原生计算" if self.safe["ok"] else "安装检查未通过"
        else:
            status = "实机检查通过" if self.safe["ok"] else "存在未完成的检查"
        lines = ["PSASP Powerflow " + VERSION, status,
                 "原生潮流完成校验 " + str(self.safe["native_tested"]),
                 "获得原始输出表 " + str(self.safe["raw_export"]),
                 "已按校准配置换算 " + str(self.safe["calibrated"]),
                 "获得运行后窗口图 " + str(self.safe["screenshot"])]
        path_info = self.safe.get("work_path", {})
        if path_info.get("long_path") or path_info.get("ansi_roundtrip") is False:
            lines.append("工作区路径较长或当前 Windows 代码页无法无损表示。若旧程序打不开文件，可改用短英文工作区复测。")
        for m in self.local.get("messages", []):
            lines += ["", m["stage"], m["detail"], STAGES[m["stage"]]]
        lines += ["", "截图仅记录本机图窗，隔离计算不会刷新原工程。",
                  "排错时先检查 support.zip，只含结构化状态。其余资料请勿直接分享。"]
        (self.folder / "检查结果.txt").write_text("\n".join(lines), encoding="utf-8-sig")
        with ZipFile(self.folder / "support.zip", "x", compression=ZIP_DEFLATED) as z:
            z.write(self.folder / "support.json", "support.json")
        seal(self.folder, "fieldtest", "psasp-field")
        if not verify(self.folder)["ok"]:
            raise ValueError("本次现场记录校验失败")
        return dict(self.safe, run=self.folder.relative_to(self.root).as_posix(),
                    support_sha256=digest(self.folder / "support.zip"))
