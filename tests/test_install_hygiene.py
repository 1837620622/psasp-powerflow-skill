"""Exercise clean entry points without contacting clients, pip or a solver."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path("skills/psasp-powerflow/scripts")


class InstallHygiene(unittest.TestCase):
    def test_entry_points_do_not_cache_project_imports(self):
        for script in ("install.py", "selfcheck.py", "tools/check_matpower.py", "tools/check_powsybl.py"):
            with self.subTest(script=script), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp).resolve()
                src = home / "解压 包"
                (src / "tools").mkdir(parents=True)
                (src / SCRIPTS / "pfkit").mkdir(parents=True)
                shutil.copyfile(ROOT / script, src / script)
                args = []
                if script == "install.py":
                    args = ["--client", "codex", "--workspace", str(home / "work")]
                    marker = src / "tools/clients.py"
                    (src / "tools/__init__.py").touch()
                else:
                    marker = src / SCRIPTS / "pfkit/__init__.py"
                # Stop at the first local import, before even loading the real engine adapters.
                marker.write_text("print('local import')\nraise SystemExit(0)\n", encoding="utf-8")
                env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), PSASP_RUNTIME_ONLY="0")
                # Ignore an inherited PYTHONDONTWRITEBYTECODE or PYTHONPYCACHEPREFIX.
                result = subprocess.run([sys.executable, "-E", "-X", "utf8", str(src / script), *args],
                                        cwd=home, env=env, stdin=subprocess.DEVNULL,
                                        timeout=45, capture_output=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), b"local import")
                self.assertEqual(list(src.rglob("__pycache__")), [])

    def test_loading_cc_switch_preserves_the_callers_bytecode_setting(self):
        for original in (False, True):
            with self.subTest(original=original), patch.object(sys, "dont_write_bytecode", original):
                runpy.run_path(str(ROOT / SCRIPTS / "cc_switch.py"))
                self.assertIs(sys.dont_write_bytecode, original)

    def test_each_installer_skips_pip_cache_only_on_install(self):
        for script, invocation in (("01-install.sh", "-m pip install "),
                                   ("tools/bootstrap.ps1", "'-m', 'pip', 'install', ")):
            with self.subTest(script=script):
                text = (ROOT / script).read_text("utf-8-sig")
                installs = [line for line in text.splitlines() if invocation in line]
                self.assertEqual(len(installs), 2)  # Base and optional PowSyBl wheels.
                self.assertTrue(all("--no-cache-dir" in line for line in installs))
                self.assertNotIn("PIP_NO_CACHE_DIR", text)
