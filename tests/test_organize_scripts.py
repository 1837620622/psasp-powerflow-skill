"""验证辅助脚本隔离、可恢复归档和清理边界。"""
from pathlib import Path
import subprocess
import json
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

    def test_gather_only_listed_files_into_new_folder(self):
        names = ["核对.py", "整理.py"]
        with self.assertRaises(ValueError):
            scripts.organize(self.root, "脚本", names, move=True, gather=True)
        with self.assertRaises(FileNotFoundError):
            scripts.organize(self.root, "脚本", [*names, "缺少.py"], gather=True)
        result = scripts.organize(self.root, "脚本", names, gather=True)
        folder = self.root / "临时文件/脚本"
        self.assertEqual(Path(result["directory"]), folder)
        self.assertEqual(set(p.name for p in folder.iterdir()), set(names))
        self.assertEqual({p.name for p in self.root.iterdir()}, {"用户代码.py", "报告.docx", "临时文件"})
        with self.assertRaises(FileExistsError):
            scripts.organize(self.root, "脚本", ["用户代码.py"], gather=True)
        self.assertEqual((self.root / "用户代码.py").read_bytes(), self.body)
        for name in names:
            self.assertEqual((folder / name).read_bytes(), self.body)

    def test_gather_copy_failure_preserves_all_originals(self):
        names = ["核对.py", "整理.py"]
        real_copy = scripts.shutil.copyfileobj

        def copy(original, target):
            if Path(target.name).name == "整理.py":
                raise OSError("synthetic write error")
            real_copy(original, target)

        with patch.object(scripts.shutil, "copyfileobj", side_effect=copy), self.assertRaises(OSError):
            scripts.organize(self.root, "脚本", names, gather=True)
        for name in names:
            self.assertEqual((self.root / name).read_bytes(), self.body)

    def test_save_and_execute_automatic_cleanup(self):
        body = (
            "from pathlib import Path\n"
            "import os, sys, tempfile\n"
            "import companion\n"
            "Path('relative.tmp').write_bytes(b'garbage')\n"
            "Path(tempfile.gettempdir(), 'cache.tmp').write_bytes(b'trash')\n"
            "Path(os.environ['PSASP_HELPER_WORKSPACE'], '正式结果.txt').write_text(sys.argv[1])\n"
            "print(companion.VALUE)\n"
        ).encode("utf-8")
        command = [sys.executable, "-B", str(SCRIPTS / "organize_scripts.py"),
                   "--root", str(self.root), "--label", "自建脚本"]
        for name, content in (("校核.py", body), ("companion.py", b"VALUE = 42\n")):
            saved = subprocess.run([*command, "--save", name], input=content, capture_output=True, timeout=30)
            self.assertEqual(saved.returncode, 0, saved.stderr)
            result = json.loads(saved.stdout)
            self.assertEqual(Path(result["file"]).read_bytes(), content)
        folder = self.root / "临时文件/自建脚本"
        old = folder / "scratch-older"
        old.mkdir()
        (old / "keep.tmp").write_bytes(b"preserve")
        root_file = self.root / "user.tmp"
        root_file.write_bytes(b"user content")
        repeat = subprocess.run([*command, "--save", "校核.py"], input=b"other",
                                capture_output=True, timeout=30)
        self.assertNotEqual(repeat.returncode, 0)
        run = subprocess.run([*command, "--run", "校核.py", "--args", "ok"],
                             capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result["stdout"].strip(), "42")
        self.assertEqual(result["cleanup"]["status"], "removed")
        self.assertGreater(result["cleanup"]["bytes_removed"], 0)
        self.assertEqual((self.root / "正式结果.txt").read_text(), "ok")
        self.assertEqual((folder / "校核.py").read_bytes(), body)
        self.assertEqual(root_file.read_bytes(), b"user content")
        self.assertEqual((old / "keep.tmp").read_bytes(), b"preserve")
        self.assertEqual({p.name for p in folder.iterdir()}, {"校核.py", "companion.py", "scratch-older"})
        self.assertFalse(list(self.root.rglob("__pycache__")))

    def test_timeout_and_failure_still_clean_owned_scratch(self):
        for name, code, timeout in (
            ("失败.py", "raise RuntimeError('expected')", 30),
            ("超时.py", "import time; time.sleep(10)", 1),
        ):
            scripts.save_script(self.root, "运行", name,
                                ("from pathlib import Path\nPath('tmp').write_bytes(b'abc')\n" + code).encode())
            result = scripts.run_script(self.root, "运行", name, timeout=timeout)
            self.assertFalse(result["ok"])
            self.assertEqual(result["cleanup"]["status"], "removed")
        self.assertFalse(list((self.root / "临时文件/运行").glob("scratch-*")))
        with self.assertRaises(ValueError):
            scripts.run_script(self.root, "运行", "../核对.py")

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
