"""Install a local copy for Codex or Claude Code. Optional stdio registration."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

NAME = "psasp-powerflow"
SOURCE = Path(__file__).resolve().parent / "skills" / NAME


def write_copy(base, work, replace=False):
    base.mkdir(exist_ok=True, parents=True)
    target = base / NAME
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError("Refusing to replace a link or regular file " + str(target))
    if target.resolve() == SOURCE or work.is_relative_to(target.resolve()):
        raise ValueError("Keep source, installation and working files separate.")
    if target.exists() and not replace:
        raise FileExistsError(f"{target} exists. To back it up and update, pass --upgrade.")
    if any(p.is_symlink() for p in SOURCE.rglob("*")):
        raise ValueError("Skill source contains links")
    backup = None
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        staged = Path(tmp) / NAME
        shutil.copytree(SOURCE, staged, ignore=shutil.ignore_patterns("*.pyc", "__pycache__", "runs"))
        if target.exists():
            backup = base.parent / "psasp-backups" / f"{NAME}-{uuid4().hex[:10]}"
            backup.parent.mkdir(exist_ok=True, parents=True)
            target.rename(backup)
        try:
            staged.rename(target)
        except OSError:
            if backup:
                backup.rename(target)
            raise
    return target, backup


def install(args):
    home = Path.home()
    work = args.workspace.expanduser().resolve()
    if work.parent == work or work == home or home.is_relative_to(work):
        raise ValueError("Use an isolated project directory.")
    clients = ["codex", "claude"] if args.client == "both" else [args.client]
    bases = {"codex": home / ".agents" / "skills", "claude": home / ".claude" / "skills"}
    for client in clients:
        target = bases[client] / NAME
        if target.is_symlink() or (target.exists() and not args.upgrade):
            raise ValueError(f"Check {target}. To back up an existing directory pass --upgrade.")
        if args.register and not shutil.which(client):
            raise ValueError(f"Cannot find {client} CLI. Omit --register for manual configuration.")
    work.mkdir(exist_ok=True, parents=True)
    for client in clients:
        path, backup = write_copy(bases[client], work, args.upgrade)
        python = os.path.abspath(sys.executable)  # Keep the virtual environment launcher.
        launch = [python, str(path / "scripts" / "mcp_server.py"), "--root", str(work)]
        add = ([client, "mcp", "add", NAME, "--"] if client == "codex" else
               [client, "mcp", "add", "--transport", "stdio", "--scope", "user", NAME, "--"])
        print(json.dumps(dict(client=client, skill=str(path), backup=str(backup) if backup else None,
                              mcp_argv=add + launch), ensure_ascii=False, indent=2))
        if args.register:
            exe = shutil.which(client)
            if not exe:
                raise FileNotFoundError(client)
            subprocess.run([exe, *add[1:], *launch], check=True, shell=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=["codex", "claude", "both"], required=True)
    parser.add_argument("--workspace", type=Path, default=Path.home() / "PSASP-Work")
    parser.add_argument("--upgrade", action="store_true", help="back up and replace installed copy")
    parser.add_argument("--register", action="store_true", help="use the client CLI to add a user MCP server")
    try:
        install(parser.parse_args())
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        parser.exit(1, f"{e}\n")


if __name__ == "__main__":
    main()
