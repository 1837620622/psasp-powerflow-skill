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
        self.assertIn("'--client', 'all', '--upgrade', '--workspace', $work, '--auto-register'", body)
        self.assertNotIn("'--register'", body)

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
