"""Windows release gate. Installs twice under an ephemeral profile. No solver substitution."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def check(value, note):
    if not value:
        raise RuntimeError(note)


def main():
    check(sys.platform == "win32" and os.getenv("GITHUB_ACTIONS") == "true",
          "Run only on an isolated Windows Actions runner")
    with tempfile.TemporaryDirectory() as name:
        base = Path(name)
        src = base / "安装 包 !"
        home = base / "本地 用户"
        local = home / "AppData/Local"
        work = home / "潮流 工作区"
        for path in (local, home / ".gemini/config", home / ".codex", home / ".claude"):
            path.mkdir(parents=True, exist_ok=True)
        target = home / ".gemini/config/mcp_config.json"
        target.write_text('{"mcpServers":{"other":{"command":"untouched"}}}', encoding="utf-8")
        original = target.read_bytes()
        shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", ".venv*", "out", "dist", "runs"))
        env = dict(os.environ, PSASP_NONINTERACTIVE="1", PSASP_WORKSPACE=str(work),
                   HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(local),
                   CODEX_HOME=str(home / ".codex"), CLAUDE_CONFIG_DIR=str(home / ".claude"),
                   PYTHONUTF8="1", PYTHONIOENCODING="ascii")
        env.pop("PSASP_REGISTER_MCP", None)
        app = local / "PSASP-Powerflow"

        def launch(entry, *args, expected=0):
            result = subprocess.run([env["COMSPEC"], "/d", "/c", entry, *args], env=env, cwd=src,
                                    stdin=subprocess.DEVNULL, timeout=280, check=False)
            if result.returncode != expected:
                logs = sorted((app / "logs").glob("install-*.log"))
                if logs:
                    print(logs[-1].read_text(encoding="utf-8-sig")[-3000:])
                raise RuntimeError(f"{entry} returned {result.returncode}, expected {expected}")

        def installed_check():
            report = json.loads((app / "install-check.json").read_bytes())
            check(report["ok"] and report["native_tested"] is False, "installation check failed")
            check(Path(report["python"]).samefile(app / "venv/Scripts/python.exe"), "wrong doctor Python")
            entries = {row["client"]: row for row in report["clients"]}
            check(entries.keys() == {"codex", "claude", "antigravity"}, "missing installation checks")
            for row in entries.values():
                check(all(row[name] for name in ("files", "cli", "mcp")), "incomplete checks")
                version = Path(row["skill"]) / "scripts/pfkit/__init__.py"
                check(f'VERSION = "{report["version"]}"' in version.read_text("utf-8"), "version mismatch")
            check(not list(work.rglob("install-check.json")), "installation status in project")
            return entries

        launch("02-test.cmd", expected=3)
        # Exercise the exact user package, without fetching a previous release.
        bundle = base / "发行 ZIP"
        subprocess.run([sys.executable, "tools/package.py", "--output", str(bundle)],
                       cwd=ROOT, check=True, timeout=100)
        subprocess.run([sys.executable, "-I", "-X", "utf8", str(src / "tools/auto_install.py"),
                        "--from-dir", str(bundle)], env=env, cwd=base, check=True, timeout=300,
                       stdin=subprocess.DEVNULL)
        check(len(list((app / "releases").glob("*/02-test.cmd"))) == 1, "missing release launcher")
        check(all(row["registration"] == "manual" for row in installed_check().values()),
              "unexpected registration in installation report")
        subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                        str(home / ".agents/skills/psasp-powerflow/scripts/cc_switch.py")],
                       env=env, cwd=base, stdin=subprocess.DEVNULL, check=True, timeout=110)
        check(target.read_bytes() == original, "default installation changed the MCP configuration")
        check(not list(target.parent.glob("*.bak")), "default installation touched client backups")
        check(not (home / ".codex/config.toml").exists(), "unexpected Codex registration")
        check(not (home / ".claude/.claude.json").exists(), "unexpected Claude registration")
        check((work / "client-configs/mcpServers.json").is_file(), "missing default MCP templates")
        env["PSASP_REGISTER_MCP"] = "1"
        launch("01-install.cmd")
        check(installed_check()["antigravity"]["registration"] == "registered",
              "missing registration in repeat installation report")
        backups = list(target.parent.glob("*.bak"))
        check(len(backups) == 1 and backups[0].read_bytes() == original, "missing original config")
        check(len(list((app / "logs").glob("install-*.log"))) == 2, "installation logs")
        check((app / "venv/Scripts/python.exe").is_file(), "no virtual environment")
        for dest in (".agents/skills", ".claude/skills", ".gemini/config/skills"):
            check((home / dest / "psasp-powerflow/SKILL.md").is_file(), dest)
        check(not list(home.rglob("psasp-backups")), "unexpected second backup")
        servers = json.loads(target.read_text("utf-8"))["mcpServers"]
        check(servers["other"]["command"] == "untouched", "lost unrelated config")
        # Windows TEMP can be given as an 8.3 name. Check the actual directory
        # and the complete launch chain, independently of its path spelling.
        server = servers["psasp-powerflow"]
        script, option, directory = server["args"]
        check(Path(server["command"]).samefile(app / "venv/Scripts/python.exe"), "interpreter differs")
        check(Path(script).samefile(home / ".gemini/config/skills/psasp-powerflow/scripts/mcp_server.py"),
              "server differs")
        check(option == "--root" and Path(directory).is_absolute() and Path(directory).samefile(work),
              "workspace differs")
        check((work / "client-configs/mcpServers.json").is_file(), "missing MCP templates")
        # Exercise the packaged receiver itself. No application is expected
        # to export into the isolated directory, so a timeout must be reported.
        launch("03-collect.cmd", "--drawings", "all", "--format", "emf", "--timeout", "1", expected=1)
        receipts = list(work.glob("收图-*/runs/*-collect-*/index.json"))
        check(len(receipts) == 1, "drawing receipt missing")
        check(len(json.loads(receipts[0].read_text("utf-8"))["missing"]) == 3,
              "falsely accepted a missing drawing")
        launch("02-test.cmd", "--check-only", expected=2)
        launch("02-test.cmd", expected=2)
        reports = list((work / "runs").glob("*-fieldtest-*/support.zip"))
        check(len(reports) == 2, "expected both failure reports")
        for path in reports:
            with ZipFile(path) as z:
                check(z.namelist() == ["support.json"], "unexpected sensitive data")
                report = json.loads(z.read("support.json"))
                check(not report["native_tested"] and not report["ok"], "false solver pass")
                check(report["errors"][0]["stage"] == "discovery", "unexpected failure stage")
        print("PASS: Unicode and spaces, default install, explicit MCP registration, no-PSASP diagnostics")


if __name__ == "__main__":
    main()
