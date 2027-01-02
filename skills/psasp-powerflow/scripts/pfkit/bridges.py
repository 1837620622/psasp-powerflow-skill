"""Native power-flow adapters. No source code or command line comes from a case."""
from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

from . import _dss_worker, textcodec
from .scratch import child_environment
from .common import Problem, _physical, check, digest, load, number, save, table, unique

_EXE = "PSASP_MATPOWER_EXE"
_ROOT = "PSASP_MATPOWER_ROOT"
_FORMATS = {"matpower": ".m", "opendss": ".json"}
_NUM = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_FIELD = re.compile(r"mpc\.(version|baseMVA|bus|gen|branch|gencost)\s*=\s*")
_TAIL = re.compile(r"\s*;\s*")


def _installation(workspace=None):
    paths = []
    for key in (_EXE, _ROOT):
        p = Path(os.environ.get(key, ""))
        check(p.is_absolute(), f"请配置 {key} 的绝对路径")
        try:
            p = p.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise Problem(f"{key} 路径不可用") from exc
        if workspace:
            check(not p.is_relative_to(workspace), f"{key} 不能指向工程工作区")
        paths.append(p)
    exe, root = paths
    if workspace:
        check(not workspace.is_relative_to(root), "工程工作区与 MATPOWER 安装目录应分开")
    check(exe.is_file() and os.access(exe, os.X_OK), "MATLAB 或 Octave 不可执行")
    allowed = {"matlab", "octave", "octave-cli"}
    if os.name == "nt":
        allowed = {name + ".exe" for name in allowed}
    check(exe.name.lower() in allowed, "只允许指定 MATLAB、Octave 或 octave-cli")
    check(os.pathsep not in str(root), "MATPOWER 安装目录含搜索路径分隔符")
    for rel in ("lib/runpf.m", "mp-opt-model/lib/mpomver.m", "mips/lib/mipsver.m",
                "mptest/lib/have_feature.m"):
        target = root / rel
        check(target.is_file() and target.resolve().is_relative_to(root),
              f"未找到完整的 MATPOWER 发行目录，检查 {rel}")
    return exe, root


def _dss_available():
    check(sys.platform == "win32", "EPRI OpenDSS COM 需要 Windows")
    check(importlib.util.find_spec("win32com"), "请在当前 Python 环境安装 pywin32")
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"OpenDSSEngine.DSS\CLSID") as key:
            check(winreg.QueryValueEx(key, "")[0], "未找到 OpenDSSEngine.DSS 注册信息")
    except OSError as exc:
        raise Problem("当前 Python 环境无法读取 OpenDSSEngine.DSS 注册信息") from exc


def _dss_installation():
    """读取当前 OpenDSS COM 注册信息：CLSID 与进程内 DLL 路径/摘要及 pywin32 版本。"""
    import winreg
    try:
        clsid = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r"OpenDSSEngine.DSS\CLSID")
        dll = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\InprocServer32")
    except OSError as exc:
        raise Problem("当前 Python 环境无法读取 OpenDSSEngine.DSS 注册信息") from exc
    raw_dll = dll.strip().strip('"')
    check(bool(raw_dll) and not raw_dll.startswith(("\\\\", "//")), "需要本机 OpenDSS COM DLL")
    path = Path(os.path.expandvars(raw_dll))
    check(path.is_absolute() and not str(path).startswith(("\\\\", "//")), "需要本机 OpenDSS COM DLL")
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise Problem("OpenDSS COM DLL 不可用") from exc
    st = _physical(resolved)
    check(st is not None and stat.S_ISREG(st.st_mode), "OpenDSS COM DLL 不可用或为链接")
    try:
        pywin32_ver = importlib.metadata.version("pywin32")
    except importlib.metadata.PackageNotFoundError:
        pywin32_ver = None
    return dict(clsid=clsid, runtime=dict(path=str(resolved), sha256=digest(resolved)),
                pywin32=pywin32_ver)


def catalog() -> dict:
    """Only inspect local prerequisites. Never launch software or check out a licence."""
    result = {}
    for name, probe, dependency in (
        ("matpower", _installation, f"{_EXE}, {_ROOT}"),
        ("opendss", _dss_available, "Windows, OpenDSSEngine.DSS COM, pywin32"),
    ):
        entry = dict(input=_FORMATS[name], requires=dependency, configured=False, tested=False)
        try:
            probe()
            entry["configured"] = True
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            entry["reason"] = (str(exc) if isinstance(exc, Problem) else
                               "安装路径或系统注册信息不可用")
        result[name] = entry
    return result


def _matrix(field, body):
    rows = []
    for line in re.split(r"[;\r\n]+", body):
        if not line.strip():
            continue
        check(not re.search(r"^\s*,|,\s*,|,\s*$", line), f"mpc.{field} 缺值")
        tokens = line.replace(",", " ").split()
        check(tokens and all(_NUM.fullmatch(v) for v in tokens),
              f"mpc.{field} 只接受十进制数值")
        check(not rows or len(tokens) == len(rows[0]), f"mpc.{field} 各行列数不等")
        rows.append([number(v) for v in tokens])
    check(rows, f"mpc.{field} 为空")
    return rows


def _parse_m(text):
    """Parse the entire input, including the optional, inert function declaration."""
    check(not re.search(r"(?m)^\s*%[{}]", text), "拒绝块注释")
    text = re.sub(r"%[^\r\n]*", "", text).strip()
    header = re.match(r"function[ \t]+mpc[ \t]*=[ \t]*[A-Za-z]\w*(?:\(\))?[ \t]*;?[ \t]*[\r\n]+",
                      text, re.ASCII)
    pos, case = (header.end() if header else 0), {}
    while pos < len(text):
        if header and re.fullmatch(r"end\s*;?", text[pos:]):
            break
        field = _FIELD.match(text, pos)
        check(field, "仅接受 MATPOWER v2 静态矩阵和标量，拒绝脚本或扩展字段")
        key = field[1]
        check(key not in case, f"mpc.{key} 重复赋值")
        pos = field.end()
        if key in ("version", "baseMVA"):
            end = text.find(";", pos)
            check(end != -1, f"mpc.{key} 缺少分号")
            value = text[pos:end].strip()
            if key == "version":
                check(value in ("'2'", '"2"'), "仅支持 MATPOWER v2")
                case[key] = "2"
            else:
                check(_NUM.fullmatch(value) and number(value) > 0, "baseMVA 必须是正数")
                case[key] = number(value)
            pos = end
        else:
            end = text.find("]", pos)
            check(text.startswith("[", pos) and end > pos, f"mpc.{key} 必须直接给出矩阵")
            case[key] = _matrix(key, text[pos + 1:end])
            pos = end + 1
        tail = _TAIL.match(text, pos)
        check(tail, f"mpc.{key} 结尾缺分号")
        pos = tail.end()
    check({"version", "baseMVA", "bus", "gen", "branch"} <= case.keys(),
          "缺 version、baseMVA、bus、gen 或 branch")
    for key, widths in (("bus", (13,)), ("gen", (10, 21)), ("branch", (13,))):
        check(len(case[key][0]) in widths, f"mpc.{key} 不符合 v2 输入列数 {widths}")
    ids = set()
    for r in case["bus"]:
        check(r[0].is_integer() and 1 <= r[0] <= 10_000_000 and r[0] not in ids
              and r[1] in (1, 2, 3), "母线编号、类型无效或重复")
        ids.add(r[0])
    for r in case["gen"]:
        check(r[0] in ids and r[7] in (0, 1), "机组母线或状态无效")
    online = {r[0] for r in case["gen"] if r[7] == 1}
    check(any(r[1] == 3 for r in case["bus"])
          and all(r[1] == 1 or r[0] in online for r in case["bus"]),
          "缺平衡母线，或调压母线缺在线机组")
    for r in case["branch"]:
        check(r[0] in ids and r[1] in ids and r[0] != r[1] and r[10] in (0, 1),
              "支路端点或状态无效")
    if "gencost" in case:
        check(len(case["gencost"]) in (len(case["gen"]), 2 * len(case["gen"])),
              "gencost 行数与机组数不符")
        for r in case["gencost"]:
            check(len(r) >= 5 and r[0] in (1, 2) and r[3].is_integer()
                  and 1 <= r[3] <= (len(r) - 4) / (2 if r[0] == 1 else 1),
                  "gencost 数据不完整")
    return case


# Constant code only. Even the case name and paths are absent from the expression.
# Limit the search path to required libraries; never add the project or case directory.
_RUNPF = " ".join("""
cd(getenv('PSASP_JOB_DIR'));
root = getenv('PSASP_MATPOWER_ROOT');
addpath(fullfile(root,'mptest','lib'),fullfile(root,'mips','lib'));
addpath(fullfile(root,'mp-opt-model','lib'),fullfile(root,'lib'));
assert(strcmpi(which('runpf'),fullfile(root,'lib','runpf.m')));
mpc.version = '2';
mpc.baseMVA = dlmread('baseMVA.csv',',');
mpc.bus = dlmread('bus.csv',',');
mpc.gen = dlmread('gen.csv',',');
mpc.branch = dlmread('branch.csv',',');
if exist(fullfile(pwd,'gencost.csv'),'file') == 2, mpc.gencost = dlmread('gencost.csv',','); end;
[r,ok] = runpf(mpc,mpoption('verbose',1,'out.all',0));
if ok,
dlmwrite('raw-bus.csv',r.bus,'delimiter',',','precision',17);
dlmwrite('raw-gen.csv',r.gen,'delimiter',',','precision',17);
dlmwrite('raw-branch.csv',r.branch,'delimiter',',','precision',17);
end;
fid = fopen('native-status.txt','w');
fprintf(fid,'%d\\n%s\\n%d\\n',ok,mpver(),r.iterations);
fclose(fid);
""".strip().splitlines())


def _launch(args, folder, dest, timeout, env, data=None):
    with (dest / "engine.log").open("xb") as log:
        try:
            with child_environment(dest, env=env) as child:
                done = subprocess.run(args, cwd=folder, timeout=timeout, env=child, shell=False,
                                      input=data, stdin=subprocess.DEVNULL if data is None else None,
                                      stdout=log, stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired as exc:
            raise Problem("原生引擎超时，本次没有可引用的结果，检查 engine.log") from exc
    check(done.returncode == 0, f"原生引擎退出码 {done.returncode}，检查 engine.log")


def _evidence(folder, dest, name):
    item = folder / name
    check(item.is_file() and not item.is_symlink() and 0 < item.stat().st_size <= 64_000_000,
          f"本次原生输出缺失或异常 {name}")
    out = dest / name
    with out.open("xb") as stream:
        stream.write(item.read_bytes())
    return out


def _matpower(case, folder, dest, timeout, *, expected_install=None):
    exe, root = _installation(dest.resolve().parents[1])
    runpf_sha = digest(root / "lib/runpf.m")
    if isinstance(expected_install, dict):
        expected_rt = expected_install.get("runtime") or {}
        if expected_rt.get("path"):
            check(str(exe) == expected_rt["path"], "MATPOWER 可执行文件路径与授权时不一致")
        if expected_rt.get("sha256"):
            check(digest(exe) == expected_rt["sha256"], "MATPOWER 可执行文件摘要与授权时不一致")
        if expected_install.get("root"):
            check(str(root) == expected_install["root"], "MATPOWER 目录与授权时不一致")
        if expected_install.get("runpf"):
            check(runpf_sha == expected_install["runpf"], "MATPOWER runpf.m 摘要与授权时不一致")
    for key in ("baseMVA", "bus", "gen", "branch", "gencost"):
        if key in case:
            with (folder / (key + ".csv")).open("x", newline="", encoding="ascii") as f:
                csv.writer(f).writerows([[case[key]]] if key == "baseMVA" else case[key])
    env = os.environ.copy()
    for key in ("MATLABPATH", "OCTAVE_PATH", "OCTAVE_EXEC_PATH", "OCTAVE_HOME"):
        env.pop(key, None)
    env.update(PSASP_MATPOWER_ROOT=str(root), PSASP_JOB_DIR=str(folder))
    if exe.stem.lower() == "matlab":
        flags = (["-wait"] if os.name == "nt" else []) + ["-sd", str(folder), "-batch"]
    else:
        flags = ["--norc", "--no-history", "--quiet", "--eval"]
    _launch([str(exe), *flags, _RUNPF], folder, dest, timeout, env)
    status = _evidence(folder, dest, "native-status.txt").read_text(encoding="ascii").splitlines()
    check(len(status) == 3 and status[0] in ("0", "1") and status[1] and status[2].isdigit(),
          "MATPOWER 未返回有效的收敛标志、版本和迭代次数")
    info = dict(source="MATPOWER runpf", runtime=exe.name, version=status[1],
                runpf_sha256=runpf_sha, iterations=int(status[2]),
                converged=status[0] == "1", base_mva=case["baseMVA"])
    if not info["converged"]:
        return info
    specs = (
        ("bus", "buses", (0,), (0, 7, 8), ("id", "vm_pu", "va_deg")),
        ("gen", "generators", (0, 7), (0, 7, 1, 2), ("bus", "status", "pg_mw", "qg_mvar")),
        ("branch", "branches", (0, 1, 10), (0, 1, 10, 13, 14, 15, 16),
         ("from", "to", "status", "pf_mw", "qf_mvar", "pt_mw", "qt_mvar")),
    )
    tables = {}
    for key, label, identity, indices, fields in specs:
        path = _evidence(folder, dest, f"raw-{key}.csv")
        rows = _matrix(key, path.read_text(encoding="ascii"))
        check(len(rows) == len(case[key]) and len(rows[0]) > max(indices),
              f"MATPOWER {key} 结果维度不符")
        check(all(row[i] == ref[i] for row, ref in zip(rows, case[key], strict=True) for i in identity),
              f"MATPOWER {key} 编号、顺序或状态与输入不符")
        info[label] = len(rows)
        tables[label] = [dict(zip(fields, (int(row[i]) if i in identity else row[i]
                                           for i in indices), strict=True)) for row in rows]
    for label, rows in tables.items():
        table(dest / f"{label}.csv", rows)
    return info


def _opendss(model, folder, dest, timeout, *, expected_install=None):
    try:
        commands, nodes = _dss_worker.prepare(model)
    except ValueError as exc:
        raise Problem(str(exc)) from exc
    _dss_available()
    if isinstance(expected_install, dict):
        current = _dss_installation()
        if expected_install.get("clsid"):
            check(current["clsid"] == expected_install["clsid"],
                  "OpenDSS COM CLSID 与授权时不一致")
        expected_rt = expected_install.get("runtime") or {}
        if expected_rt.get("path"):
            check(current["runtime"]["path"] == expected_rt["path"],
                  "OpenDSS COM DLL 路径与授权时不一致")
        if expected_rt.get("sha256"):
            check(current["runtime"]["sha256"] == expected_rt["sha256"],
                  "OpenDSS COM DLL 摘要与授权时不一致")
        if expected_install.get("pywin32"):
            cur_pywin32 = current.get("pywin32")
            if cur_pywin32 is None:
                try:
                    cur_pywin32 = importlib.metadata.version("pywin32")
                except importlib.metadata.PackageNotFoundError:
                    cur_pywin32 = None
            check(cur_pywin32 == expected_install["pywin32"], "pywin32 版本与授权时不一致")
    worker = Path(__file__).with_name("_dss_worker.py").resolve(strict=True)
    save(dest / "submitted.json", dict(commands=commands))
    _launch([sys.executable, "-I", "-B", str(worker)], folder, dest, timeout,
            os.environ.copy(), json.dumps(model, allow_nan=False).encode("ascii"))
    record = load(_evidence(folder, dest, "native-output.json"))
    check(type(record["converged"]) is bool and record["version"]
          and record["frequency_hz"] == model["source"]["hz"], "OpenDSS 返回状态或频率异常")
    info = dict(source="EPRI OpenDSS COM", version=record["version"],
                converged=record["converged"], frequency_hz=record["frequency_hz"],
                iterations=record["iterations"])
    if not info["converged"]:
        return info
    names, volts = record["node_names"], record["volts"]
    check(len(names) == len(nodes) and {n.lower() for n in names} == nodes
          and len(volts) == 2 * len(names), "OpenDSS 返回的相节点或电压数量不符")
    data = [dict(node=name, real_v=number(volts[2*i]), imag_v=number(volts[2*i+1]))
            for i, name in enumerate(names)]
    flows = []
    for line in model["lines"]:
        values = record["line_powers"][line["id"]]
        check(len(values) == 12, "OpenDSS 三相线路两端功率数量不符")
        for i in range(6):
            flows.append(dict(line=line["id"], bus=line["from" if i < 3 else "to"],
                              terminal=i//3+1, phase=i%3+1,
                              p_kw=number(values[2*i]), q_kvar=number(values[2*i+1])))
    table(dest / "nodes.csv", data)
    table(dest / "line-powers.csv", flows)
    return dict(info, nodes=len(names), branches=len(model["lines"]), loads=len(model["loads"]))


def run(engine, src: Path, dest: Path, options: dict, *, approval: dict | None = None) -> dict:
    """Called after Service has checked the workspace and explicit authorization."""
    check(isinstance(engine, str) and engine in _FORMATS, "仅支持 matpower 或 opendss")
    check(isinstance(options, dict) and options.keys() <= {"timeout"}, "仅允许设置 timeout 秒数")
    timeout = options.get("timeout", 120)
    check(type(timeout) is int and 1 <= timeout <= 3600, "timeout 为 1 至 3600 的整数")
    check(src.suffix.lower() == _FORMATS[engine] and src.is_file() and not src.is_symlink(),
          f"请提供 {_FORMATS[engine]} 普通数据文件")
    check(dest.is_dir() and not dest.is_symlink() and not any(dest.iterdir()),
          "原生运行需新建空目录")
    before = src.stat()
    check(0 < before.st_size <= 16_000_000, "输入为空或超过 16 MB")
    blob = src.read_bytes()
    after = src.stat()
    check(os.path.samestat(before, after) and before.st_size == len(blob)
          and before.st_mtime_ns == after.st_mtime_ns, "输入正在变化，暂停运行")
    input_hash = hashlib.sha256(blob).hexdigest()
    expected_install = None
    if approval is not None:
        check(isinstance(approval, dict), "授权记录格式无效")
        if "input_hash" in approval:
            check(approval["input_hash"] == input_hash, "输入文件摘要与授权时不一致，已拦截")
        expected_install = approval.get("installation")
    text, info = textcodec.decode_with_info(blob)
    with tempfile.TemporaryDirectory(prefix="native-pf-", ignore_cleanup_errors=True) as temp:
        if engine == "matpower":
            result = _matpower(_parse_m(text), Path(temp), dest, timeout,
                               expected_install=expected_install)
        else:
            model = json.loads(text, object_pairs_hook=unique, parse_constant=number)
            result = _opendss(model, Path(temp), dest, timeout, expected_install=expected_install)
    return dict(result, engine=engine, input_hash=input_hash,
                input_format=info)
