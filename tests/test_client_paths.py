"""Platform-specific client paths and argument fidelity, isolated from real user settings."""
from __future__ import annotations

import json
import os
from pathlib import Path, PureWindowsPath
import shlex
import subprocess
import sys
import tempfile
import unittest
import tomllib
import venv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install
from tools.clients import NAME, _templates


class ClientPaths(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home = self.base / "中文 O'Brien !#& 用户"
        self.home.mkdir()
        self.work = self.base / "方案 O'Brien !#& 副本"
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        CODEX_HOME=str(self.home / ".codex"), CLAUDE_CONFIG_DIR=str(self.home),
                        XDG_CONFIG_HOME=str(self.home / ".config"), PYTHONUTF8="1",
                        PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        for key in tuple(self.env):
            if key.startswith("PSASP_") or key in {"PYTHONPATH", "PYTHONHOME"}:
                del self.env[key]

    def run_checked(self, args, *, encoding="utf-8"):
        env = dict(self.env, PYTHONIOENCODING=encoding)
        proc = subprocess.run(args, cwd=self.base, shell=False, capture_output=True,
                              timeout=60, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        return proc.stdout

    def installation(self, python, client="codex", encoding="utf-8"):
        args = [str(python), str(ROOT / "install.py"), "--client", client,
                "--workspace", str(self.work)]
        if client == "antigravity":
            args.append("--register")
        return json.loads(self.run_checked(args, encoding=encoding))

    def test_windows_independent_drives_and_shell_quoting(self):
        # Use actual Windows path grammar even when layout tests run on Linux.
        python = PureWindowsPath(r"C:\Apps & Tools\环境!\Scripts\python.exe")
        scripts = PureWindowsPath(r"E:\中文 O'Brien !#&\PSASP\scripts")
        work = PureWindowsPath(r"D:\方案 #1 !&\工作目录")
        launch = [str(python), str(scripts / "mcp_server.py"), "--root", str(work)]
        files = _templates(work, launch)
        codex = tomllib.loads(files["codex-mcp.toml"])["mcp_servers"][NAME]
        self.assertIs(codex["enabled"], False)
        self.assertEqual([codex["command"], *codex["args"]], launch)
        command = files["cli-argv.json"]["doctor"]
        self.assertEqual(command, [str(python), str(scripts / "pf.py"), "doctor",
                                   "--root", str(work)])
        self.assertEqual(files["opencode.jsonc"]["mcp"]["servers"][NAME]["command"], launch)
        for name in ("cursor-mcp.json", "devin-mcp.json", "pi-mcp.json"):
            server = files[name]["mcpServers"][NAME]
            self.assertEqual([server["command"], *server["args"]], launch)
        yaml_args = files["dsh-mcp.yaml"].split("args: ", 1)[1]
        self.assertEqual(json.loads(yaml_args), launch[1:])
        line = files["local-cli.md"].split("```powershell\n")[1].splitlines()[0]
        self.assertIn(r"'E:\中文 O''Brien !#&\PSASP\scripts\pf.py'", line)
        self.assertTrue(line.endswith("'" + str(work) + "'"))
        self.assertEqual(install._add_args("codex", launch)[-4:], launch)
        self.assertEqual(install._add_args("claude", launch)[-4:], launch)

    def test_windows_drive_relative_and_mismatched_roots(self):
        work = PureWindowsPath("D:/work")
        launch = ["C:/py/python.exe", "E:/PSASP/scripts/mcp_server.py", "--root", str(work)]
        for index, bad in ((0, "C:python.exe"), (1, "C:mcp_server.py"),
                           (3, "E:/work"), (3, "D:work")):
            args = launch[:]
            args[index] = bad
            with self.subTest(value=bad), self.assertRaises(ValueError):
                _templates(work, args)

    def test_real_install_with_ascii_output_and_quoted_user_home(self):
        record = self.installation(sys.executable, "antigravity", encoding="ascii")
        expected = self.home / ".gemini/config/skills" / NAME
        self.assertEqual(Path(record["skill"]), expected)
        self.assertEqual(record["registration"], "registered")
        config = self.home / ".gemini/config/mcp_config.json"
        data = json.loads(config.read_bytes())
        self.assertEqual(data, record["template"])
        self.assertEqual(data["mcpServers"][NAME]["args"],
                         [str(expected / "scripts/mcp_server.py"), "--root", str(self.work)])
        before = config.read_bytes()
        repeated = self.installation(sys.executable, "antigravity", encoding="ascii")
        self.assertEqual(repeated["registration"], "already_registered")
        self.assertEqual(config.read_bytes(), before)
        self.assertIsNone(repeated["config_backup"])

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux symlink venv and Bash")
    def test_linux_venv_launcher_and_real_bash_doctor(self):
        folder = self.base / "虚拟环境 O'Brien !#&"
        venv.EnvBuilder(with_pip=False, symlinks=True, system_site_packages=True).create(folder)
        python = folder / "bin/python"
        self.assertTrue(python.is_symlink())
        record = self.installation(python)
        self.assertEqual(Path(record["skill"]), self.home / ".agents/skills" / NAME)
        files = record["client_configs"]
        argv = json.loads(Path(files["cli-argv.json"]).read_bytes())
        self.assertEqual(argv["mcp_stdio"][0], str(python))
        self.assertEqual(argv["mcp_stdio"], record["mcp_argv"][-4:])
        self.assertNotEqual(argv["doctor"][0], str(python.resolve()))
        text = Path(files["local-cli.md"]).read_text(encoding="utf-8")
        line = text.split("```bash\n")[1].splitlines()[0]
        self.assertEqual(shlex.split(line), argv["doctor"])
        result = self.run_checked(["/bin/bash", "--noprofile", "--norc", "-c", line])
        self.assertIn("doctor", json.loads(result)["actions"])

    @unittest.skipUnless(os.name == "nt", "Native Windows PowerShell")
    def test_windows_powershell_runs_generated_doctor(self):
        record = self.installation(sys.executable)
        text = Path(record["client_configs"]["local-cli.md"]).read_text(encoding="utf-8")
        line = text.split("```powershell\n")[1].splitlines()[0]
        command = "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n" + line
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        output = self.run_checked([str(shell), "-NoProfile", "-NonInteractive", "-Command", command])
        self.assertIn("doctor", json.loads(output)["actions"])

    def test_linked_ancestor_does_not_redirect_an_install(self):
        outside = self.base / "outside"
        outside.mkdir()
        try:
            (self.home / ".gemini").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("Directory symlinks unavailable")
        with self.assertRaises(ValueError):
            install.write_copy(self.home / ".gemini/config/skills", self.work)
        self.assertFalse(list(outside.iterdir()))


if __name__ == "__main__":
    unittest.main()
