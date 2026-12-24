"""Offline installation hygiene, CC Switch repository layout and updater entry points."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/psasp-powerflow"
sys.path.insert(0, str(ROOT))


class Distribution(unittest.TestCase):
    def test_launchers_in_archive_and_no_script_evaluation(self):
        from tools.package import validate
        for name in ("04-update.cmd", "04-update.sh"):
            path = ROOT / name
            validate(name, path.read_bytes())
            text = path.read_text("utf-8")
            self.assertIn("auto_install.py", text)
            self.assertIn("--update", text)
            self.assertIn("--check-update", text)
            self.assertNotIn("eval ", text)
            self.assertNotIn("%*", text)

    def test_running_from_copied_skill_does_not_change_its_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / ".cc-switch/skills/psasp-powerflow"
            shutil.copytree(SKILL, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            before = {f.relative_to(dest) for f in dest.rglob("*")}
            env = dict(os.environ, PYTHONUTF8="1", PSASP_ALLOW_UI="0")
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            env.pop("PYTHONPYCACHEPREFIX", None)
            for script, command in (("pf.py", "doctor"), ("mcp_once.py", "psasp_doctor")):
                subprocess.run([sys.executable, str(dest / "scripts" / script), command,
                                "--root", str(root / "jobs")], env=env, cwd=root,
                               capture_output=True, timeout=45, check=True)
            self.assertEqual(before, {f.relative_to(dest) for f in dest.rglob("*")})

    def test_stable_repository_path_and_version(self):
        self.assertEqual(list((ROOT / "skills").rglob("SKILL.md")), [SKILL / "SKILL.md"])
        text = (SKILL / "SKILL.md").read_text("utf-8").split("---", 2)[1]
        version = (SKILL / "scripts/pfkit/__init__.py").read_text("utf-8").split('VERSION = "')[1].split('"')[0]
        self.assertIn("name: psasp-powerflow", text)
        self.assertIn('version: "' + version + '"', text)
        self.assertIn("https://github.com/1837620622/psasp-powerflow-skill", text)
