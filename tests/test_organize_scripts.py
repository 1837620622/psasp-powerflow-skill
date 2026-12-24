"""验证辅助脚本隔离、可恢复归档和清理边界。"""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"
sys.path.insert(0, str(SCRIPTS))
import organize_scripts as scripts


class ScriptFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "项目工作区"
        self.root.mkdir()
        self.body = b"raise RuntimeError('never execute this file')\r\n"
        for name in ("核对.py", "整理.py", "用户代码.py", "报告.docx"):
            (self.root / name).write_bytes(self.body)

    def test_prepare_is_isolated_and_never_reuses_existing_folder(self):
        result = scripts.organize(self.root, "复核脚本")
        self.assertEqual(Path(result["directory"]), self.root / "临时文件/复核脚本")
        with self.assertRaises(FileExistsError):
            scripts.organize(self.root, "复核脚本")
        with self.assertRaises(ValueError):
            scripts.organize(self.root, "归档", move=True)

    def test_copy_then_explicit_move_is_recoverable(self):
        names = ["核对.py", "整理.py"]
        copy = scripts.organize(self.root, "副本", names)
        self.assertFalse(copy["moved"])
        with self.assertRaises(FileExistsError):
            scripts.organize(self.root, "副本", names, move=True)
        moved = scripts.organize(self.root, "归档", names, move=True)
        with zipfile.ZipFile(moved["archive"]) as archive:
            self.assertEqual(archive.namelist(), names)
            for name in names:
                self.assertEqual(archive.read(name), self.body)
                self.assertFalse((self.root / name).exists())
        for name in ("用户代码.py", "报告.docx"):
            self.assertEqual((self.root / name).read_bytes(), self.body)

    def test_no_sweep_aliases_or_outside_paths(self):
        for name in ("报告.docx", "核对.PY", "../其他.py", r"子目录\脚本.py", "*.py", "不存在.py"):
            with self.subTest(name=name), self.assertRaises((OSError, ValueError)):
                scripts.organize(self.root, "文件", ["核对.py", name], move=True)
        self.assertFalse((self.root / "临时文件").exists())
        with self.assertRaises(ValueError):
            scripts.organize(self.root, "../越界")
        (self.root / "工程.psasp").touch()
        with self.assertRaises(ValueError):
            scripts.organize(self.root, "文件", ["核对.py"], move=True)
        self.assertEqual((self.root / "核对.py").read_bytes(), self.body)

    def test_archive_failure_or_changed_input_keeps_originals(self):
        names = ["核对.py", "整理.py"]
        with patch.object(scripts, "_verified", side_effect=ValueError("CRC")), self.assertRaises(ValueError):
            scripts.organize(self.root, "损坏", names, move=True)

        def change(*_):
            (self.root / "整理.py").write_bytes(b"changed")

        with patch.object(scripts, "_verified", side_effect=change), self.assertRaises(ValueError):
            scripts.organize(self.root, "变化", names, move=True)
        self.assertEqual((self.root / "核对.py").read_bytes(), self.body)
        self.assertEqual((self.root / "整理.py").read_bytes(), b"changed")

    def test_link_keeps_external_file(self):
        original = self.root.parent / "外部.py"
        original.write_bytes(self.body)
        try:
            (self.root / "引用.py").hardlink_to(original)
        except OSError:
            self.skipTest("Hard links unavailable")
        with self.assertRaises(ValueError):
            scripts.organize(self.root, "归档", ["引用.py"], move=True)
        self.assertEqual(original.read_bytes(), self.body)

    def test_cli_leaves_no_script_or_cache_in_project(self):
        command = [sys.executable, "-B", str(SCRIPTS / "organize_scripts.py"),
                   "--root", str(self.root), "--label", "归档", "--archive", "核对.py", "--move"]
        result = subprocess.run(command, cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({x.name for x in self.root.iterdir()}, {"临时文件", "整理.py", "用户代码.py", "报告.docx"})
