"""The same workspace-relative names must select the same file on both hosts."""
from __future__ import annotations

from datetime import datetime, timedelta
import os
from pathlib import Path, PureWindowsPath
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit.common import Problem, inside, new_run, save, seal, verify, workspace_root


class SafePathTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = workspace_root(self.base / "作业 A !")
        self.source = self.root / "客户 工程" / ".program" / "LF.L1"
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"test")

    def test_both_sets_of_separators(self):
        self.assertEqual(inside(self.root, "."), self.root)
        for rel in ("客户 工程/.program/LF.L1", r"客户 工程\.program\LF.L1",
                    r".\客户 工程/.program\LF.L1", "./客户 工程//.program/./LF.L1",
                    PureWindowsPath("客户 工程", ".program", "LF.L1")):
            with self.subTest(rel=rel):
                self.assertEqual(inside(self.root, rel), self.source)
        new = inside(self.root, r"客户 工程\图纸\原图.svg", existing=False)
        self.assertEqual(new, self.root / "客户 工程" / "图纸" / "原图.svg")
        with self.assertRaises(FileNotFoundError):
            inside(self.root, r"客户 工程\图纸\原图.svg")
        self.assertFalse(new.parent.exists())

    def test_traversal_unc_drives_and_device_prefixes(self):
        for bad in ("../..", r"..\..", r"客户 工程\..\越界", r"sub/..\outside", "x/../../y",
                    "/tmp/绝对", r"\tmp\绝对", "//server/share", r"\\server\share\目录",
                    r"\\?\C:\job", r"\\.\PhysicalDrive0", r"\??\C:\job", "C:/job", r"D:\job",
                    "D:relative", r"job\C:\folder", "result.csv:stream", "a\x00b",
                    "x/.. /file", "", None, b"file", 17, str(self.source)):
            for exist in (False, True):
                with self.subTest(bad=bad, exist=exist), self.assertRaises(Problem):
                    inside(self.root, bad, existing=exist)

    def test_windows_names_rejected_before_disk_access(self):
        for bad in ("NUL", "con.txt", "PrN.log", "a/AUX /f", "COM1.csv", "LPT9",
                    "coM².pdf", "LPT¹.xls", "conout$", "CONIN$.log", "NUL .log",
                    "a/FILE.", "a/trailing ", "x?.png", "a|copy", "a<b", "a*b",
                    "a\nb", "a/．．/b", "ＣＯＮ.pdf"):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                inside(self.root, bad, existing=False)
        for good in (".config", "CONNECTION", "COM10", "LPT15.log", "甲-乙 (1) [2025].csv"):
            self.assertEqual(inside(self.root, good, existing=False), self.root / good)

    def test_run_names_show_purpose_and_keep_utc_in_manifest(self):
        for label in ("fieldtest", "collect", "prepare", "batch", "export", "snapshot"):
            with self.subTest(label=label):
                run = new_run(self.root, label)
                self.assertRegex(run.name, rf"^{label}-[0-9a-f]{{12}}$")
                self.assertEqual(run.parent, self.root / "runs")
                self.assertNotEqual(run, new_run(self.root, label))
                save(run / "summary.json", {"ok": True})
                stamp = seal(run, label, "synthetic")["utc"]
                self.assertEqual(datetime.fromisoformat(stamp).utcoffset(), timedelta(0))
                self.assertTrue(verify(run)["ok"])

    def test_legacy_timestamped_run_is_verifiable_and_pageable(self):
        from pfkit.service import Service
        rel = "runs/20240102T030405-diagnose-1234abcd"
        folder = self.root / rel
        folder.mkdir(parents=True)
        save(folder / "summary.json", {"issues": ["legacy"]})
        seal(folder, "diagnose", "synthetic")
        service = Service(self.root)
        self.assertTrue(service.call("verify", rel)["ok"])
        self.assertEqual(service.page(rel, "issues")["rows"], ["legacy"])
        self.assertTrue(folder.is_dir())

    def test_root_drive_unc_and_run_labels(self):
        for value in ("", "//server/share/root", r"\\?\D:\work", r"\\server\share",
                      "C:temp", "D:", self.root.anchor, self.source):
            with self.subTest(value=value), self.assertRaises(Problem):
                workspace_root(value)
        for value in ("../window", r"..\..", "/tmp", "x:secret", "1-prepare", "20240102", ""):
            with self.assertRaises(Problem):
                new_run(self.root, value)
        self.assertFalse((self.root / "runs").exists())

    @unittest.skipIf(os.name == "nt", "POSIX path spelling")
    def test_linux_home_aliases_and_absolute_root(self):
        alias = self.base / "home-alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with patch.dict(os.environ, HOME=str(alias)):
            self.assertEqual(workspace_root("~/用户 工作区"), self.root / "用户 工作区")
        self.assertEqual(workspace_root(self.root / "hidden" / ".cache"),
                         self.root / "hidden" / ".cache")
        with self.assertRaises(Problem):
            workspace_root(r"C:\Windows\Temp")
        for name in ("工程/2024.12/.hidden", "客户 name (a) #1/运行_01", "v1.1/数据+备份"):
            self.assertEqual(inside(self.root, name, existing=False), self.root / name)

    def test_parent_leaf_broken_and_run_links(self):
        try:
            (self.root / "inside-link").symlink_to(self.source.parent, target_is_directory=True)
            (self.root / "runs").symlink_to(self.base, target_is_directory=True)
            (self.root / "leaf").symlink_to(self.source)
            (self.root / "broken").symlink_to(self.root / "absent")
        except OSError:
            self.skipTest("Symlink privileges unavailable")
        for rel in ("inside-link/LF.L1", r"inside-link\new", "runs/private", "leaf", "broken"):
            with self.subTest(rel=rel), self.assertRaises(Problem):
                inside(self.root, rel, existing=False)
        with self.assertRaises(Problem):
            workspace_root(self.root / "inside-link")
        with self.assertRaises(Problem):
            new_run(self.root, "scan")
        with self.assertRaises(Problem):
            seal(self.root, "test", "local")

    def test_hardlinks_and_fifo(self):
        link = self.root / "alias"
        try:
            link.hardlink_to(self.source)
        except OSError:
            self.skipTest("Hard links unavailable")
        with self.assertRaises(Problem):
            inside(self.root, "alias")
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "pipe")
            with self.assertRaises(Problem):
                inside(self.root, "pipe")

    def test_reparse_attribute_does_not_need_is_junction(self):
        original = Path.lstat
        def lstat(path):
            if path == self.source.parent:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x410)
            return original(path)
        with patch.object(Path, "lstat", lstat), self.assertRaisesRegex(Problem, "重解析点"):
            inside(self.root, self.source.relative_to(self.root))

    @unittest.skipUnless(os.name == "nt", "Requires Windows junctions")
    def test_native_windows_junction(self):
        import _winapi
        link = self.root / "junction"
        _winapi.CreateJunction(str(self.source.parent), str(link))
        try:
            with self.assertRaises(Problem):
                inside(self.root, "junction/LF.L1")
            with self.assertRaises(Problem):
                workspace_root(link / "new")
            with self.assertRaises(Problem):
                seal(self.root, "test", "local")
        finally:
            link.rmdir()

    def test_service_uses_the_same_root_and_relative_checks(self):
        from pfkit.service import Service
        svc = Service(self.root)
        self.assertEqual(svc.resolve(r"客户 工程\.program\LF.L1"), self.source)
        for path in (r"\drive-relative", r"\\host\resource", self.root.anchor):
            with self.assertRaises(Problem):
                Service(path)
        with self.assertRaises(Problem):
            svc.resolve(r"客户 工程\..\..\private")

    def test_manifest_missing_and_extra_files(self):
        m = seal(self.root, "scan", "local")
        self.assertEqual(list(m["files"]), ["客户 工程/.program/LF.L1"])
        self.assertTrue(verify(self.root)["ok"])
        self.source.rename(self.source.parent / "LF.L2")
        self.assertEqual(verify(self.root)["changed"], ["客户 工程/.program/LF.L1"])
        self.assertEqual(verify(self.root)["extra"], ["客户 工程/.program/LF.L2"])


if __name__ == "__main__":
    unittest.main()
