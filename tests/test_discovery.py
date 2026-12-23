"""Installation inventory rules. Static file names and version numbers only."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import discovery
from pfkit.common import digest


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.path = self.base / "本机 软件" / "PSASP 7.4.1"
        self.path.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        for name in ("_registry", "_common", "_running"):
            self.enterContext(patch.object(discovery, name, return_value=()))
        self.versions = {}
        self.enterContext(patch.object(discovery, "_version", side_effect=self.versions.get))

    def file(self, name, version=None, *, root=None):
        p = (root or self.path) / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(b"metadata placeholder")
        self.versions[p] = version
        return p

    def test_explicit_configuration_trumps_other_installations(self):
        gui = self.file("PSASP7.4.1.exe", "7.4.1.31")
        exe = self.file(".program/WMLFRTMsg.exe", "7.4.1.30")
        self.file("bin/Wmlfmsg.exe", "6.2.0.0", root=self.base / "PSASP6")
        os.environ.update(PSASP_UI_EXE=str(gui), PSASP_LF_EXE=str(exe),
                          PSASP_INSTALL_DIR=str(self.path), PATH=str(self.path))
        before = os.environ.copy()
        result = discovery.discover([self.base / "PSASP6"])
        self.assertEqual(before, os.environ.copy())
        self.assertFalse(result["runtime_verified"])
        self.assertTrue(result["read_only"])
        self.assertEqual(len(result["candidates"]), 2)
        best = json.loads(json.dumps(result))["selected"]
        self.assertEqual(best["gui"], str(gui))
        self.assertEqual(best["engine"], str(exe))
        self.assertEqual(best["root"], str(self.path))
        self.assertIn("PSASP_UI_EXE", best["sources"])
        self.assertEqual(best["gui_version"], "7.4.1.31")
        self.assertFalse(best["conflict"])

    def test_only_engine_and_pin(self):
        exe = self.file("bin/wmlfmsg.EXE", "6.2.0.0")
        os.environ.update(PSASP_LF_EXE=str(exe), PSASP_LF_SHA256=digest(exe).upper())
        result = discovery.discover()
        self.assertEqual(result["selected"]["engine"], str(exe))
        self.assertIsNone(result["selected"]["gui"])
        os.environ["PSASP_LF_SHA256"] = "0" * 64
        failed = discovery.discover()
        self.assertIsNone(failed["selected"])
        self.assertTrue(failed["candidates"][0]["conflict"])

    def test_conflicting_versions_remain_unselected(self):
        self.file("PSASP.exe", "7.4.1.2")
        engine = self.file("Wmlfmsg.exe")
        for version in ("6.2.0.0", "7.41.0.0", "7.4.11.0"):
            with self.subTest(version=version):
                self.versions[engine] = version
                report = discovery.discover(self.path)
                self.assertIsNone(report["selected"])
                self.assertTrue(report["candidates"][0]["conflict"])

    def test_equal_priority_and_split_explicit_paths(self):
        left = self.file("PSASP6.exe", "6.2.0.0", root=self.base / "PSASP6")
        right = self.file("WMLFRTMsg.exe", "7.4.1.0")
        result = discovery.discover([self.base / "PSASP6", self.path])
        self.assertIsNone(result["selected"])
        self.assertEqual(len(result["candidates"]), 2)
        os.environ.update(PSASP_UI_EXE=str(left), PSASP_LF_EXE=str(right))
        split = discovery.discover()
        self.assertIsNone(split["selected"])
        self.assertTrue(all(not (r["gui"] and r["engine"]) for r in split["candidates"]))

    def test_path_alone_and_unrecognized_names(self):
        self.file("PSASP-untrusted.exe")
        self.file("helper/WMLFRTMsg.exe")
        self.assertEqual(discovery.discover(self.path)["candidates"], [])
        self.file("PSASP.exe", "7.4.1.0")
        os.environ["PATH"] = os.pathsep.join((".", str(self.path), str(self.path)))
        result = discovery.discover()
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["sources"], ["PATH"])
        self.assertIsNone(result["selected"])

    def test_bad_configuration_disables_fallback(self):
        self.file("WMLFRTMsg.exe", "7.4.1.0")
        for raw in ("//host/share/WMLFRTMsg.exe", r"\\server\install\Wmlfmsg.exe",
                    "../Wmlfmsg.exe", "Wmlfmsg.exe", str(self.path / "other.exe")):
            os.environ["PSASP_LF_EXE"] = raw
            with self.subTest(path=raw):
                result = discovery.discover(self.path)
                self.assertIsNone(result["selected"])
                self.assertTrue(result["warnings"])

    def test_linked_files_and_parent_directories_excluded(self):
        executable = self.file("WMLFRTMsg.exe")
        alias = self.base / "alias"
        try:
            alias.symlink_to(self.path, target_is_directory=True)
            (self.path / "PSASP.exe").symlink_to(executable)
        except OSError:
            self.skipTest("Creating symlinks unavailable")
        self.assertEqual(discovery.discover(alias)["candidates"], [])
        os.environ["PSASP_LF_EXE"] = str(alias / executable.name)
        self.assertIsNone(discovery.discover(self.path)["selected"])
        self.assertIsNone(discovery.discover(self.path)["candidates"][0]["gui"])

    def test_same_root_with_multiple_engines_needs_explicit_selection(self):
        self.file("PSASP.exe", "7.4.1.2")
        exe = self.file("Wmlfmsg.exe", "7.4.1.2")
        self.file("WMLFRTMsg.exe", "7.4.1.2")
        result = discovery.discover([self.path])
        self.assertEqual(len(result["candidates"]), 2)
        self.assertIsNone(result["selected"])
        os.environ["PSASP_LF_EXE"] = str(exe)
        self.assertEqual(discovery.discover()["selected"]["engine"], str(exe))

    def test_bounded_directory_and_registry_command_parsing(self):
        gui = self.file("PSASP.exe")
        self.assertEqual(discovery._command_image(f'"{gui}" "%1"'), gui)
        self.assertEqual(discovery._command_image(f'"{gui}",0'), gui)
        self.assertIsNone(discovery._command_image(f'other.exe "{gui}"'))
        self.assertIsNone(discovery._command_image(f'"{gui}.bat"'))
        report = discovery.discover(self.path for _ in range(50))
        self.assertTrue(report["truncated"])
        self.assertIsNone(report["selected"])

    def test_no_walk_into_arbitrary_or_too_deep_folders(self):
        self.file("other/PSASP.exe")
        self.file("bin/bin/bin/PSASP.exe")
        self.assertFalse(discovery.discover(self.path)["candidates"])
        self.file("PSASP7/bin/WMLFRTMsg.exe", "7.4.1.1")
        self.assertTrue(discovery.discover(self.path)["selected"]["engine"])


if __name__ == "__main__":
    unittest.main()
