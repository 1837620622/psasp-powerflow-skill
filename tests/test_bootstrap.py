"""Installer contract and an isolated Windows failure path. Never install host software."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CMD = ROOT / "01-install.cmd"
SCRIPT = ROOT / "tools" / "bootstrap.ps1"


class BootstrapTests(unittest.TestCase):
    def test_unicode_launcher_and_silent_gate(self):
        launcher = CMD.read_text("ascii")
        self.assertIn('"%~dp0tools\\bootstrap.ps1"', launcher)
        self.assertIn('if not "%PSASP_NONINTERACTIVE%"=="1" pause', launcher)
        self.assertIn("exit /b %PSASP_STATUS%", launcher)
        self.assertTrue(SCRIPT.read_bytes().startswith(b"\xef\xbb\xbf"))
        body = SCRIPT.read_text("utf-8-sig")
        consent = body[body.index("function Request-UserPython"):]
        self.assertLess(consent.index("if ($quiet)"), consent.index("Read-Host"))
        self.assertLess(consent.index("$answer -notin"), consent.index("Python.Python.3.12"))
        self.assertIn("'--scope', 'user'", consent)
        self.assertNotIn("Start-Process", body)
        self.assertNotIn("Set-ExecutionPolicy", body)

    def test_selfcheck_before_registration(self):
        body = SCRIPT.read_text("utf-8-sig")
        self.assertLess(body.index("'pip', 'check'"), body.index("Join-Path $source 'selfcheck.py'"))
        self.assertLess(body.index("Join-Path $source 'selfcheck.py'"), body.index("Join-Path $source 'install.py'"))
        self.assertIn("'--client', 'all', '--upgrade', '--workspace', $work", body)
        self.assertNotIn("'--register'", body)
        self.assertEqual(body.count("'--auto-register'"), 1)
        self.assertRegex(body, r"if \(\$env:PSASP_REGISTER_MCP -eq '1'\) \{\s*"
                               r"\$installArgs \+= '--auto-register'")

    @unittest.skipUnless(os.name == "posix", "requires POSIX sh")
    def test_linux_registration_is_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "用户 文件"
            venv = home / "data/psasp-powerflow/venv"
            launcher = venv / "bin/python"
            launcher.parent.mkdir(parents=True)
            (venv / "pyvenv.cfg").touch()
            (venv.parent / "install-check.json").write_text('{"ok": true}', encoding="utf-8")
            # Record the installer invocation without running pip or changing a client.
            launcher.write_text(
                '#!/bin/sh\ncase "$1" in\n'
                '  */install.py) printf "%s\\n" "$@" > "$HOME/argv" ;;\n'
                'esac\n', encoding="utf-8")
            launcher.chmod(0o700)
            work = home / "潮流 工程"
            env = dict(HOME=str(home), PATH=os.defpath, XDG_DATA_HOME=str(home / "data"),
                       PSASP_WORKSPACE=str(work))
            for opt in (None, "0", "true", "1"):
                with self.subTest(opt=opt):
                    if opt is not None:
                        env["PSASP_REGISTER_MCP"] = opt
                    subprocess.run(["sh", ROOT / "01-install.sh"], cwd=home, env=env,
                                   timeout=15, check=True, capture_output=True)
                    args = (home / "argv").read_text("utf-8").splitlines()
                    self.assertEqual(args[args.index("--workspace") + 1], str(work))
                    self.assertIn("--upgrade", args)
                    self.assertIn("--verify-installed", args)
                    self.assertNotIn("--register", args)
                    self.assertEqual(args.count("--auto-register"), int(opt == "1"))

    @unittest.skipUnless(os.name == "nt", "uses Windows PowerShell 5.1")
    def test_incomplete_zip_fails_without_prompt_or_python_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "安装 包 !"
            (root / "tools").mkdir(parents=True)
            shutil.copyfile(CMD, root / CMD.name)
            shutil.copyfile(SCRIPT, root / "tools" / SCRIPT.name)
            local = root / "本地 缓存"
            local.mkdir()
            env = dict(os.environ, USERPROFILE=str(root), LOCALAPPDATA=str(local),
                       PSASP_NONINTERACTIVE="1", PSASP_WORKSPACE=str(root / "隔离 工作"))
            done = subprocess.run([os.environ["ComSpec"], "/d", "/c", CMD.name],
                                  cwd=root, env=env, timeout=25, capture_output=True,
                                  stdin=subprocess.DEVNULL, check=False)
            self.assertNotEqual(done.returncode, 0)
            app = local / "PSASP-Powerflow"
            logs = list((app / "logs").glob("install-*.log"))
            self.assertEqual(len(logs), 1, done.stderr)
            self.assertIn("requirements.txt", logs[0].read_text("utf-8-sig"))
            self.assertFalse((app / "venv").exists())


if __name__ == "__main__":
    unittest.main()
