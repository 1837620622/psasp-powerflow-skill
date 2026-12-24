"""Exercise only child environments and synthetic files. No vendor programs."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_native import _cards, _write
from pfkit import bridges, field, native
from pfkit.common import Problem, load, seal, verify


class ScratchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.src = self.base / "旧工程" / "Temp"
        self.src.mkdir(parents=True)
        for key, value in _cards().items():
            _write(self.src, key, value)
        self.dest = self.base / "运行结果"
        self.dest.mkdir()
        self.other = self.dest / "scratch-older"
        self.other.mkdir()
        (self.other / "keep.tmp").write_bytes(b"old")
        self.original = {p.name: p.read_bytes() for p in self.src.iterdir()}
        self.env = {k: os.environ.get(k) for k in ("TMP", "TEMP", "TMPDIR")}
        self.seen = []

    def populate(self, env):
        self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertEqual(len({env[k] for k in self.env}), 1)
        folder = Path(env["TEMP"])
        self.assertTrue(folder.is_absolute() and folder.is_dir())
        self.assertEqual(folder.parent, self.dest)
        self.assertNotIn(folder, self.seen)
        self.assertNotEqual(folder, self.other)
        self.seen.append(folder)
        (folder / "缓存").mkdir()
        with (folder / "缓存" / "large.tmp").open("wb") as stream:
            stream.truncate(4_000_000)

    def assert_clean(self):
        self.assertTrue(self.seen)
        self.assertFalse(any(p.exists() for p in self.seen))
        self.assertEqual((self.other / "keep.tmp").read_bytes(), b"old")
        self.assertEqual({p.name: p.read_bytes() for p in self.src.iterdir()}, self.original)
        self.assertEqual({k: os.environ.get(k) for k in self.env}, self.env)

    def run_case(self, failure=None):
        def process(args, **kwargs):
            self.populate(kwargs.get("env", {}))
            if failure:
                raise failure
            for name, text in _cards().items():
                if name in native.RESULTS:
                    _write(kwargs["cwd"], name, text)
            return SimpleNamespace(returncode=0)
        with patch.object(native, "_executable", return_value=Path(__file__)), \
                patch("pfkit.desktop._version", return_value="synthetic"), \
                patch.object(subprocess, "run", side_effect=process):
            native.run_unscaled(self.src, self.dest, native.inspect_temp(self.src)["input_hash"])

    def test_native_success_preserves_sealed_files(self):
        self.run_case()
        self.assert_clean()
        log = load(self.dest / "native-run.json")
        self.assertEqual(log["cleanup"]["bytes_removed"], 4_000_000)
        self.assertTrue((self.dest / "native-temp/LF.LP2").is_file())
        seal(self.dest, "fieldtest", "psasp-field")
        self.assertTrue(verify(self.dest)["ok"])

    def test_timeout_preserves_original_error_and_logs(self):
        with self.assertRaisesRegex(Problem, "超过"):
            self.run_case(subprocess.TimeoutExpired("synthetic", 120))
        self.assert_clean()
        self.assertEqual(load(self.dest / "native-run.json")["error"], "timeout")
        self.assertTrue((self.dest / "native-temp/stderr.log").exists())

    def test_bridge_and_window_do_not_share_temp(self):
        def process(args, **kwargs):
            self.populate(kwargs["env"])
            return SimpleNamespace(returncode=0, stdout=b"{}")
        env = {"KEEP": "value"}
        with patch.object(subprocess, "run", side_effect=process):
            bridges._launch(["unused"], self.base, self.dest, 5, env)
            self.assert_clean()
            field._window({"action": "list_windows"}, self.dest)
        self.assert_clean()
        self.assertEqual(env, {"KEEP": "value"})
        self.assertEqual(len(self.seen), 2)

    def test_replaced_directory_is_never_swept(self):
        from pfkit.scratch import child_environment
        report = {}
        with self.assertWarns(RuntimeWarning), child_environment(self.dest, report=report) as env:
            owned = Path(env["TEMP"])
            owned.rename(self.base / "moved")
            owned.mkdir()
            (owned / "keep.txt").write_bytes(b"unrelated")
        self.assertEqual((owned / "keep.txt").read_bytes(), b"unrelated")
        self.assertEqual(report["status"], "retained")

    def test_nested_links_do_not_cross_cleanup_boundary(self):
        from pfkit.scratch import child_environment
        report = {}
        with self.assertWarns(RuntimeWarning), child_environment(self.dest, report=report) as env:
            try:
                (Path(env["TEMP"]) / "outside").symlink_to(self.src, target_is_directory=True)
            except OSError:
                self.skipTest("No symlink privilege")
        self.assertEqual(report["status"], "retained")
        self.assertEqual({p.name: p.read_bytes() for p in self.src.iterdir()}, self.original)
