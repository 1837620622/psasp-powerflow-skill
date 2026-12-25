"""本地检查 PSASP Powerflow 技能和运行环境，或按需添加 CC Switch 仓库。"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

LINK = "ccswitch://v1/import?resource=skill&repo=1837620622/psasp-powerflow-skill&branch=main"


def open_link():
    """Ask the system handler to add this repository, never write application state."""
    if os.name == "nt":
        os.startfile(LINK)
    else:
        launcher = "/usr/bin/open" if sys.platform == "darwin" else "xdg-open"
        subprocess.run([launcher, LINK], stdin=subprocess.DEVNULL, check=True, timeout=15)


def skill_version(root):
    """Resolve the installed folder once, including CC Switch links and junctions."""
    root = root.resolve(strict=True)
    for entry in ("SKILL.md", "scripts/pf.py", "scripts/mcp_once.py", "scripts/mcp_server.py",
                  "scripts/pfkit/__init__.py", "scripts/pfkit/service.py"):
        target = (root / entry).resolve(strict=True)
        if not target.is_file() or not target.is_relative_to(root):
            raise ValueError(f"技能文件不属于当前包 {entry}")
    front = (root / "SKILL.md").read_text("utf-8-sig").split("---", 2)
    if len(front) != 3 or not re.search(r"(?m)^name:\s*psasp-powerflow\s*$", front[1]):
        raise ValueError("技能名称与 PSASP Powerflow 不一致")
    module = (root / "scripts/pfkit/__init__.py").read_text("utf-8-sig")
    versions = re.findall(r"""(?m)^VERSION\s*=\s*["'](\d+\.\d+\.\d+)["']\s*$""", module)
    if len(versions) != 1:
        raise ValueError("未识别到唯一技能版本")
    return versions[0]


def runtime():
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        folder, command = base / "PSASP-Powerflow", "Scripts/python.exe"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        folder, command = base / "psasp-powerflow", "bin/python"
    if not folder.is_absolute() or ".." in folder.parts or str(folder).startswith(("//", "\\")):
        raise ValueError("运行环境须位于本机绝对路径")
    receipt = folder / "install-check.json"
    if not receipt.is_file() or receipt.stat().st_size > 1_000_000:
        raise ValueError("找不到有效的 install-check.json，请先安装本机运行环境")
    record = json.loads(receipt.read_text("utf-8-sig"))
    exe = folder / "venv" / command
    if not isinstance(record, dict) or record.get("ok") is not True:
        raise ValueError("上次安装未成功")
    # Never run a command from the receipt. Keep the venv launcher path intact
    # even when bin/python is a symlink to the system interpreter.
    recorded = record.get("python")
    candidate = Path(recorded) if isinstance(recorded, str) else Path()
    name_mismatch = (candidate.name.casefold() != exe.name.casefold()
                     if os.name == "nt" else candidate.name != exe.name)
    if (not candidate.is_absolute() or ".." in candidate.parts
            or str(candidate).startswith(("//", chr(92))) or name_mismatch
            or not candidate.parent.samefile(exe.parent) or not candidate.samefile(exe)):
        raise ValueError("安装回执的解释器路径与标准运行环境不符")
    if not (folder / "venv/pyvenv.cfg").is_file() or not exe.is_file():
        raise ValueError("虚拟环境不完整，请重新安装")
    return exe, record.get("version")


def probe(exe, package, script, action, work):
    args = [str(exe), "-B", "-E", "-s", "-X", "utf8", str(package / "scripts" / script),
            action, "--root", str(work)]
    proc = subprocess.run(args, cwd=work, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=45)
    if proc.returncode:
        raise ValueError(f"{script} 自检失败，退出码 {proc.returncode}")
    result = json.loads(proc.stdout)
    if not isinstance(result, dict) or result.get("native_tested") is not False:
        raise ValueError(f"{script} 返回了无法核实的自检结果")
    return result


def check_install():
    result = dict(ok=False, needs_update=True, skill_version=None, runtime_version=None,
                  cli=False, mcp=False, native_tested=False)
    try:
        package = Path(__file__).resolve(strict=True).parents[1]
        result["skill_version"] = skill_version(package)
        exe, result["runtime_version"] = runtime()
        with tempfile.TemporaryDirectory(prefix="psasp-check-") as tmp:
            work = Path(tmp).resolve()
            if work.is_relative_to(package):
                raise ValueError("请将系统临时目录设在技能目录之外")
            for kind, script, action in (("cli", "pf.py", "doctor"),
                                         ("mcp", "mcp_once.py", "psasp_doctor")):
                report = probe(exe, package, script, action, work)
                if report.get("version") != result["skill_version"]:
                    raise ValueError(f"{script} 载入了不同版本的技能")
                result[kind] = True
                result["python_version"] = report.get("python")
                result["mcp_version"] = report.get("packages", {}).get("mcp")
        if result["runtime_version"] != result["skill_version"]:
            raise ValueError("运行环境回执与当前技能版本不一致，请按同一版本重新安装运行环境")
        result.update(ok=True, needs_update=False, message="本机版本一致，CLI 和单次 MCP 自检通过")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        result.update(error=str(exc), message="请检查技能来源和本机安装回执，必要时更新运行环境后重试")
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--link", action="store_true", help="只打印 CC Switch 添加仓库链接")
    mode.add_argument("--open", action="store_true", help="通过系统协议打开固定链接，仅添加仓库")
    args = cli.parse_args(argv)
    if args.link:
        print(LINK)
        return 0
    if args.open:
        try:
            open_link()
        except (OSError, subprocess.SubprocessError) as exc:
            cli.exit(1, f"无法打开 CC Switch，请确认已安装并注册协议。{exc}\n")
        print("已请求系统打开添加仓库链接，请在 CC Switch 中核对。")
        return 0
    report = check_install()
    encoding = (sys.stdout.encoding or "").lower()
    print(json.dumps(report, ensure_ascii=encoding not in {"utf-8", "utf8", "utf-8-sig"}, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
