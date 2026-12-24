"""Install local skills, export stdio settings and optionally register user-level clients."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
from uuid import uuid4

if __name__ == "__main__":
    sys.dont_write_bytecode = True

NAME = "psasp-powerflow"
SOURCE = Path(__file__).resolve().parent / "skills" / NAME


def _link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 1024)


def _linked_destination(path):
    return any(_link(p) for p in (*reversed(path.parents), path))


def _contents(folder):
    result = {}
    for item in folder.rglob("*"):
        if _link(item):
            raise ValueError(f"Link in skill directory: {item}")
        if "__pycache__" in item.parts or item.suffix == ".pyc":
            continue
        key = item.relative_to(folder).as_posix()
        if item.is_dir():
            result[key] = None
        elif stat.S_ISREG(item.stat().st_mode):
            with item.open("rb") as stream:
                result[key] = hashlib.file_digest(stream, "sha256").digest()
        else:
            raise ValueError(f"Unexpected file type in skill: {item}")
    return result


def write_copy(base, work, replace=False):
    target = base / NAME
    if _linked_destination(target) or (target.exists() and not target.is_dir()):
        raise ValueError(f"Refusing to replace a link or regular file {target}")
    if target.resolve() == SOURCE or work.is_relative_to(target.resolve()):
        raise ValueError("Keep source, installation and working files separate.")
    if _link(SOURCE):
        raise ValueError("Skill source contains links")
    incoming = _contents(SOURCE)
    if target.exists():
        if _contents(target) == incoming:
            return target, None
        if not replace:
            raise FileExistsError(f"{target} exists. To back it up and update, pass --upgrade.")
    base.mkdir(exist_ok=True, parents=True)
    backup = None
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        staged = Path(tmp) / NAME
        shutil.copytree(SOURCE, staged, ignore=shutil.ignore_patterns("*.pyc", "__pycache__", "runs"))
        if _contents(staged) != incoming:
            raise ValueError("The skill source changed or contains a runs directory.")
        if target.exists():
            backup = base.parent / "psasp-backups" / f"{NAME}-{uuid4().hex[:10]}"
            if _link(backup.parent):
                raise ValueError("Refusing a linked backup directory")
            backup.parent.mkdir(exist_ok=True, parents=True)
            target.rename(backup)
        try:
            staged.rename(target)
        except OSError:
            if backup:
                backup.rename(target)
            raise
    return target, backup


def write_configs(work, launch):
    from tools.clients import generate
    return generate(work, launch)


def _cli(client, home, work):
    # Exclude working directories and shell wrappers, including Windows' implicit CWD lookup.
    roots = [Path(p.strip('"')) for p in os.get_exec_path() if p]
    roots += [home / ".local" / "bin"]
    if os.name == "nt":
        roots += [home / "AppData" / "Roaming" / "npm"]
    blocked = (SOURCE.parent.parent, work)
    valid = []
    for folder in roots:
        if not folder.is_absolute():
            continue
        folder = folder.resolve()
        if folder == Path.cwd().resolve() or any(folder.is_relative_to(p) for p in blocked):
            continue
        valid.append(folder)

    def find(rel):
        for folder in valid:
            item = folder / rel
            if item.is_file() and os.access(item, os.X_OK):
                path = item.resolve(strict=True)
                if not any(path.is_relative_to(p) for p in blocked):
                    return str(item)
        return None

    exe = find(client + (".exe" if os.name == "nt" else ""))
    if exe:
        return [exe]
    if os.name == "nt" and client in ("codex", "claude"):
        # npm's .cmd wrappers can reinterpret arguments. Run the known JS entry point directly.
        node = find("node.exe")
        entry = find("node_modules/" + ("@openai/codex/bin/codex.js" if client == "codex"
                                        else "@anthropic-ai/claude-code/cli.js"))
        if node and entry:
            return [node, entry]
    return None


def _existing(client, home, launch):
    if client == "codex":
        path = Path(os.environ.get("CODEX_HOME") or home / ".codex") / "config.toml"
        section = "mcp_servers"
    else:
        path = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home) / ".claude.json"
        section = "mcpServers"
    if not path.is_absolute() or _linked_destination(path):
        raise ValueError("Unsupported client configuration path")
    try:
        text = path.read_text("utf-8-sig")
    except FileNotFoundError:
        return None
    data = tomllib.loads(text) if client == "codex" else json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get(section, {}), dict):
        raise ValueError("Invalid client configuration")
    records = data.get(section, {})
    if NAME not in records:
        return None
    existing = records[NAME]
    if (isinstance(existing, dict) and existing.get("command") == launch[0]
            and existing.get("args") == launch[1:] and existing.get("enabled", True) is True):
        return "already_registered"
    return "name_conflict"


def _add_args(client, launch):
    scope = [] if client == "codex" else ["--transport", "stdio", "--scope", "user"]
    return [client, "mcp", "add", *scope, NAME, "--", *launch]


def register_client(client, home, work, launch):
    """Never overwrite a known registration. Verify the user record after CLI execution."""
    try:
        status = _existing(client, home, launch)
        if status:
            return status
        command = _cli(client, home, work)
        if not command:
            return "cli_missing"
        with tempfile.TemporaryDirectory() as tmp:
            def run(argv):
                return subprocess.run([*command, *argv], cwd=tmp, shell=False,
                                      stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
            if client == "codex":
                listing = run(["mcp", "list", "--json"])
                if listing.returncode:
                    return "check_failed"
                rows = json.loads(listing.stdout)
                if not isinstance(rows, list) or any(not isinstance(r, dict) or "name" not in r for r in rows):
                    return "check_failed"
                if any(r["name"] == NAME for r in rows):
                    return "name_conflict"
            status = _existing(client, home, launch)
            if status:
                return status
            response = run(_add_args(client, launch)[1:])
            if response.returncode:
                return "registration_failed"
        status = _existing(client, home, launch)
        return "registered" if status == "already_registered" else status or "unverified"
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return "check_failed"


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return data


def _antigravity(home, launch):
    """Merge the user's Antigravity map, preserving conflicts and backing up original bytes."""
    folder = home / ".gemini" / "config"
    path = folder / "mcp_config.json"
    backup = None
    temporary = None
    try:
        if any(_link(p) for p in (folder.parent, folder, path)):
            return "check_failed", None
        folder.mkdir(parents=True, exist_ok=True)
        if path.exists() and (not path.is_file() or path.stat().st_size > 8_000_000):
            return "check_failed", None
        raw = path.read_bytes() if path.exists() else None
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique) if raw is not None else {}
        if not isinstance(data, dict) or (data and "mcpServers" not in data):
            return "check_failed", None
        servers = data.setdefault("mcpServers", {})
        if not isinstance(servers, dict) or any(not isinstance(v, dict) for v in servers.values()):
            return "check_failed", None
        new = dict(command=launch[0], args=launch[1:], env={})
        if NAME in servers:
            return ("already_registered" if servers[NAME] == new else "name_conflict"), None
        servers[NAME] = new
        encoded = (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
        if json.loads(encoded) != data:
            raise ValueError("Configuration could not be preserved")
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".mcp-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if raw is not None:
            if _link(path) or path.read_bytes() != raw:
                return "check_failed", None
            with tempfile.NamedTemporaryFile(dir=folder, prefix="mcp_config-", suffix=".bak",
                                             delete=False) as stream:
                backup = stream.name
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            if Path(backup).read_bytes() != raw or _link(path) or path.read_bytes() != raw:
                return "check_failed", backup
            os.replace(temporary, path)
        else:
            os.link(temporary, path)  # Atomic create-only, never replace a concurrent writer.
        return ("registered" if path.read_bytes() == encoded else "unverified"), backup
    except (OSError, ValueError, RuntimeError):
        return "check_failed", backup
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _skill_bases(home):
    return {"codex": home / ".agents" / "skills", "claude": home / ".claude" / "skills",
            "antigravity": home / ".gemini" / "config" / "skills"}


def _managed_paths(home):
    return home / ".cc-switch/skills" / NAME, home / ".codex/skills" / NAME


def _managed_warning(target):
    return ValueError(f"已保留可能受管理的技能目录 {target}。如由 CC Switch 管理，"
                      "请从 CC Switch 更新技能，并设置 PSASP_RUNTIME_ONLY=1 仅安装运行环境。")


def install(args):
    home = Path.home().resolve()
    workspace = args.workspace.expanduser()
    if _link(workspace):
        raise ValueError("Choose a workspace directory, not a link.")
    work = workspace.resolve()
    if work.parent == work or work == home or home.is_relative_to(work):
        raise ValueError("Use an isolated project directory.")
    bases = _skill_bases(home)
    clients = (list(bases) if args.client == "all" else
               ["codex", "claude"] if args.client == "both" else [args.client])
    managed, secondary = _managed_paths(home)
    if _link(managed) or (managed / "SKILL.md").is_file():
        raise _managed_warning(managed)
    if "codex" in clients and (_link(secondary) or secondary.exists()):
        raise _managed_warning(secondary)
    detected = False
    if "antigravity" in clients:
        detected = any((home / ".gemini" / name).is_dir() for name in ("config", "antigravity"))
        if not detected:
            try:
                detected = bool(_cli("agy", home, work))
            except (OSError, RuntimeError):
                pass
    skip_agy = args.client == "all" and not detected
    for client in clients:
        if client == "antigravity" and skip_agy:
            continue
        target = bases[client] / NAME
        if _linked_destination(target):
            raise _managed_warning(target)
        if work.is_relative_to(target.resolve()):
            raise ValueError(f"Check {target} and choose a separate workspace.")
        if target.exists() and not args.upgrade and _contents(target) != _contents(SOURCE):
            raise ValueError(f"Check {target}. To back up an existing directory pass --upgrade.")
    work.mkdir(exist_ok=True, parents=True)
    python = os.path.abspath(sys.executable)  # Preserve the virtual environment launcher.
    configs = None
    records = []
    for client in clients:
        if client == "antigravity" and skip_agy:
            record = dict(client=client, registration="not_detected", client_configs=configs,
                          next="未检测到 Antigravity，可将 mcpServers.json 中的服务条目合并到全局配置。")
        else:
            path, backup = write_copy(bases[client], work, args.upgrade)
            launch = [python, str(path / "scripts" / "mcp_server.py"), "--root", str(work)]
            if configs is None:
                configs = write_configs(work, launch)
            status, config_backup = "manual", None
            if args.register or getattr(args, "auto_register", False):
                if client == "antigravity":
                    if detected or args.register:
                        status, config_backup = _antigravity(home, launch)
                    else:
                        status = "not_detected"
                else:
                    status = register_client(client, home, work, launch)
            record = dict(client=client, skill=str(path), backup=str(backup) if backup else None,
                          registration=status, client_configs=configs, config_backup=config_backup)
            if client == "antigravity":
                record["config"] = str(bases[client].parent / "mcp_config.json")
                record["template"] = {"mcpServers": {NAME: dict(command=python, args=launch[1:], env={})}}
            else:
                record["mcp_argv"] = _add_args(client, launch)
            if status not in ("registered", "already_registered"):
                record["next"] = ("同名服务已保留，请在客户端核对原有配置。" if status == "name_conflict"
                                  else "请检查客户端是否安装并核对配置，按 mcp_argv（如有）注册，"
                                       "或将模板中的服务条目合并到现有配置。")
        records.append(record)
        # A redirected Windows console may default to a code page without these path characters.
        encoding = (getattr(sys.stdout, "encoding", None) or "utf-8").lower()
        print(json.dumps(record, ensure_ascii=encoding not in {"utf-8", "utf8", "utf-8-sig"}, indent=2))
    return records


def _receipt_path(workspace):
    if os.name == "nt":
        data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "PSASP-Powerflow"
    else:
        data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / NAME
    if not data.is_absolute() or data.parent == data or _link(data):
        raise ValueError("Choose an absolute, local installation data directory.")
    data = data.resolve()
    protected = [workspace.expanduser().resolve(), SOURCE]
    protected.extend((base / NAME).resolve() for base in _skill_bases(Path.home()).values())
    protected.extend(folder.resolve() for folder in _managed_paths(Path.home()))
    if any(data.is_relative_to(folder) for folder in protected):
        raise ValueError("Keep installation checks outside the workspace and skill directories.")
    data.mkdir(mode=0o700, exist_ok=True, parents=True)
    return data / "install-check.json"


def _write_receipt(path, report):
    from datetime import datetime, timezone
    report["utc"] = datetime.now(timezone.utc).isoformat()
    fd, name = tempfile.mkstemp(prefix="install-check-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _deployment_doctor(script, action, python, scratch, version):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("PSASP_") and k not in {"PYTHONPATH", "PYTHONHOME", "PYTHONINSPECT",
                                                      "PYTHONSAFEPATH", "PYTHONSTARTUP"}}
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PSASP_ALLOW_UI="0",
               PSASP_LIVE_TESTS="0", PSASP_NONINTERACTIVE="1")
    args = [python, "-B", "-X", "utf8", str(script), action, "--root", str(scratch)]
    try:
        proc = subprocess.run(args, cwd=scratch, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=45, shell=False, check=False)
        if proc.returncode:
            raise ValueError(f"{script.name} {action} returned exit code {proc.returncode}")
        value = json.loads(proc.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError(f"{script.name} {action} timed out or returned invalid JSON") from exc
    if not (isinstance(value, dict) and value.get("version") == version
            and isinstance(value.get("actions"), list)
            and value.get("native_tested") is False and value.get("python_solver") is False
            and value.get("allow_ui") is False and "doctor" in value["actions"]):
        raise ValueError(f"Unexpected {script.name} {action} receipt for version {version}")


def _runtime_only(args):
    return getattr(args, "runtime_only", False) or os.environ.get("PSASP_RUNTIME_ONLY") == "1"


def install_and_verify(args):
    """Check each deployed copy, without opening a user project or retaining a server."""
    import re
    path = _receipt_path(args.workspace)
    runtime = _runtime_only(args)
    report = dict(ok=False, native_tested=False, python=os.path.abspath(sys.executable),
                  mode="runtime-only" if runtime else "installed",
                  version=None, clients=[], error="installation in progress")
    if runtime:
        report["runtime"] = {"cli": False, "mcp": False}
    _write_receipt(path, report)
    step = "source"
    try:
        version_file = SOURCE / "scripts/pfkit/__init__.py"
        versions = re.findall(r'(?m)^VERSION\s*=\s*["\x27](\d+\.\d+\.\d+)["\x27]\s*$',
                              version_file.read_text(encoding="utf-8"))
        if len(versions) != 1:
            raise ValueError("Missing or ambiguous distribution version")
        report["version"] = versions[0]
        original = _contents(SOURCE)
        step = "install"
        records = [] if runtime else install(args)
        for item in records:
            if not item.get("skill"):
                continue
            row = dict(client=item["client"], skill=item["skill"], registration=item["registration"],
                       files=False, cli=False, mcp=False)
            report["clients"].append(row)
            step = row["client"] + "/files"
            skill = Path(row["skill"])
            if _linked_destination(skill) or _contents(skill) != original:
                raise ValueError(f"Deployed files do not match distribution for {row['client']}")
            row["files"] = True
        if not runtime and not report["clients"]:
            raise ValueError("No deployed skill to check")
        checks = [("runtime", SOURCE, report["runtime"])] if runtime else [
            (row["client"], Path(row["skill"]), row) for row in report["clients"]]
        with tempfile.TemporaryDirectory(dir=path.parent, prefix="check-") as scratch:
            for client, root, row in checks:
                scripts = root / "scripts"
                for key, name, action in (("cli", "pf.py", "doctor"),
                                          ("mcp", "mcp_once.py", "psasp_doctor")):
                    step = client + "/" + key
                    _deployment_doctor(scripts / name, action, report["python"], scratch, report["version"])
                    row[key] = True
    except Exception as exc:
        report["error"] = f"{step} ({type(exc).__name__})"
        raise
    else:
        report["ok"] = True
        report.pop("error")
    finally:
        _write_receipt(path, report)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=["codex", "claude", "both", "antigravity", "all"], required=True)
    parser.add_argument("--workspace", type=Path, default=Path.home() / "PSASP-Work")
    parser.add_argument("--upgrade", action="store_true", help="back up and replace a changed copy")
    parser.add_argument("--runtime-only", action="store_true",
                        help="verify the runtime only, leaving all skills and MCP settings to CC Switch")
    parser.add_argument("--verify-installed", action="store_true",
                        help="verify deployed files, CLI and one-shot MCP and save install-check.json")
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--register", action="store_true", help="register missing user MCP entries by CLI")
    flags.add_argument("--auto-register", action="store_true", help="register where a client is available")
    try:
        args = parser.parse_args()
        if args.verify_installed or _runtime_only(args):
            install_and_verify(args)
        else:
            install(args)
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        parser.exit(1, f"{e}\n")


if __name__ == "__main__":
    main()
