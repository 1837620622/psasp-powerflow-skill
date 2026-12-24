"""Export per-client settings for review. Never change client homes or launch a process."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePath
import shlex
import stat

NAME = "psasp-powerflow"


def _stat(path: Path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
        raise ValueError(f"拒绝链接或重解析点 {path}")
    return info


def _save(folder: Path, name: str, data) -> str:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    raw = (text.rstrip("\n") + "\n").encode("utf-8")
    base = folder / name
    tag = hashlib.sha256(raw).hexdigest()[:12]
    for n in range(100):
        suffix = "" if n == 0 else f"-{tag}" if n == 1 else f"-{tag}-{n}"
        path = base.with_name(base.stem + suffix + base.suffix)
        info = _stat(path)
        if info is None:
            try:
                with path.open("xb") as stream:
                    stream.write(raw)
                return str(path)
            except FileExistsError:
                info = _stat(path)
        if (info and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and info.st_size == len(raw) and path.read_bytes() == raw):
            return str(path)
    raise FileExistsError(f"目录中存在过多同名配置 {base}")


def _dsh(launch):
    # A Cordis overlay (dsh web --patch), not a replacement for the user's profile.
    return f"""- insert:
    - id: mcp-{NAME}
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: {NAME}
        transport: stdio
        command: {json.dumps(launch[0], ensure_ascii=False)}
        args: {json.dumps(launch[1:], ensure_ascii=False)}
"""


def _powershell(argv):
    return "& " + " ".join("'" + a.replace("'", "''") + "'" for a in argv)


def _guide(commands):
    lines = ["# 本机命令", "",
             "先用 doctor 核对环境。示例中的 Job 和 Job/Temp 是工作区内的相对路径，请换成实际作业副本。",
             "这几条命令只检查已有文件和软件配置，不启动 PSASP。MCP 服务由支持 stdio 的客户端启动。",
             "在安装软件的电脑上运行，远程会话无法直接使用这台电脑的路径或窗口。", ""]
    for label, syntax, format_command in (("Windows PowerShell", "powershell", _powershell),
                                           ("Bash", "bash", shlex.join)):
        lines.extend([f"## {label}", "", "```" + syntax])
        lines.extend(format_command(commands[k]) for k in ("doctor", "scan", "temp"))
        lines.extend(["```", ""])
    lines.extend(["需要更多参数时查看 cli-argv.json 中的 help。请保留 --root 指定的工作区，",
                  "不要把本机绝对路径、客户工程或验证凭据上传到公共仓库。"])
    return "\n".join(lines)


def _templates(work: PurePath, launch: list[str]) -> dict:
    """Form argument vectors in the workspace's path syntax, without resolving a venv link."""
    path = type(work)
    if (not work.is_absolute() or work.parent == work or ".." in work.parts or
            not isinstance(launch, list) or len(launch) != 4 or
            any(not isinstance(x, str) or not x.isprintable() or not x for x in launch) or
            not path(launch[0]).is_absolute() or not path(launch[1]).is_absolute() or
            path(launch[1]).name != "mcp_server.py" or launch[2] != "--root" or
            path(launch[3]) != work):
        raise ValueError("请提供绝对路径的解释器、mcp_server.py、--root 和同一工作区")
    stdio = dict(command=launch[0], args=launch[1:])
    typed = dict(type="stdio", **stdio)
    common = {"mcpServers": {NAME: stdio}}
    local = dict(type="local", command=list(launch))
    pf = [launch[0], str(path(launch[1]).with_name("pf.py"))]
    commands = {k: [*pf, *args, *launch[2:]] for k, args in (
        ("doctor", ["doctor"]), ("scan", ["scan", "Job"]), ("temp", ["temp", "Job/Temp"]),
        ("diagnose", ["diagnose", "Job/Temp"]), ("verify", ["verify", "runs/RUN"]))}
    commands["help"] = [*pf, "--help"]
    commands["mcp_stdio"] = launch
    return {
        "codex-mcp.toml": (f"[mcp_servers.{NAME}]\nenabled = false\ntool_timeout_sec = 180\n"
                           f"command = {json.dumps(launch[0], ensure_ascii=False)}\n"
                           f"args = {json.dumps(launch[1:], ensure_ascii=False)}\n"),
        "mcpServers.json": common,
        "vscode-mcp.json": {"servers": {NAME: typed}},
        "cursor-mcp.json": {"mcpServers": {NAME: typed}},
        "devin-mcp.json": common,
        "pi-mcp.json": common,
        "opencode.jsonc": {"$schema": "https://opencode.ai/config.json",
                           "mcp": {"servers": {NAME: local}}},
        "opencode-v1.json": {"mcp": {NAME: {**local, "enabled": True}}},
        "dsh-mcp.yaml": _dsh(launch),
        "cli-argv.json": commands,
        "local-cli.md": _guide(commands),
    }


def generate(work: Path, launch: list[str]) -> dict[str, str]:
    """Return logical filenames mapped to actual exported paths, including any conflict suffix."""
    work = Path(work)
    exports = _templates(work, launch)
    folder = work / "client-configs"
    for parent in (*reversed(folder.parents), folder):
        info = _stat(parent)
        if info and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"输出目录不可用 {parent}")
    folder.mkdir(parents=True, exist_ok=True)
    return {name: _save(folder, name, body) for name, body in exports.items()}
