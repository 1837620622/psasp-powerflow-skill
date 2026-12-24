"""End-to-end checks of the drawing receiver, using an actual PowSyBl SVG."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/psasp-powerflow/scripts/collect_drawings.py"
CMD = ROOT / "03-collect.cmd"
SVG = ROOT / "docs/media/ieee14-vl4.svg"
sys.path.insert(0, str(SCRIPT.parent))
sys.path.insert(0, str(ROOT))
import collect_drawings as cli
from pfkit import flowpair, native
from pfkit.common import digest, load, verify
from tools.package import validate


class CollectLauncher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / "客户 资料 !"
        self.env = dict(os.environ, PSASP_WORKSPACE=str(self.work), PSASP_NONINTERACTIVE="1",
                        LOCALAPPDATA=str(self.work.parent / "本地缓存"))

    def test_flow_pair_preflight_rejects_mixups_and_missing_results(self):
        from test_native import _cards, _write
        for index, folder in enumerate(("高", "低")):
            work = self.work / folder
            work.mkdir(parents=True)
            for name, text in _cards().items():
                if index and name == "LF.L0":
                    text = text.replace("冬季,方式", "春季")
                if index and name in ("LF.L6", "LF.LP6"):
                    text = text.replace(".50", ".30")
                _write(work, name, text)
        args = ["--root", str(self.work), "--drawings", "flow-pair", "--check-only",
                "--non-interactive", "--max-temp", "高", "--min-temp", "低"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(args), 0)
        info = json.loads(out.getvalue())
        self.assertFalse(info["ready_for_delivery"])
        self.assertFalse(info["producer_verified"])
        self.assertEqual([row["load_raw"] for row in info["expected_cases"]], [.5, .3])
        for cases in (("高", "高"), ("低", "高"), ("高", "../低")):
            with self.subTest(cases=cases), self.assertRaises(ValueError):
                cli.inspect_pair(self.work, *cases)
        (self.work / "低/LF.LP6").unlink()
        with self.assertRaises(ValueError):
            cli.inspect_pair(self.work, "高", "低")
        self.assertEqual(len(list(self.work.iterdir())), 2)

    def test_flow_pair_load_records_include_all_active_loads(self):
        from test_native import _cards
        data = {name: body.encode("gb18030") for name, body in _cards().items()}
        nodes, _ = native._topology(data, native._header(data))
        flowpair._check_load_records(data, nodes)
        data["LF.L6"] += b"1,2,2,0,.1,.02,1,0,\n"
        with self.assertRaisesRegex(ValueError, "缺少投运负荷"):
            flowpair._check_load_records(data, nodes)
        data["LF.L6"] = data["LF.L6"].replace(b"1,2,2,0", b"0,2,2,0")
        flowpair._check_load_records(data, nodes)
        data["LF.LP6"] = b"2,1,.5,.12,\n2,2,.1,.02,\n"
        with self.assertRaisesRegex(ValueError, "停运负荷"):
            flowpair._check_load_records(data, nodes)

    def test_flow_pair_interactive_selects_results_and_png(self):
        from test_native import _cards, _write
        for index, folder in enumerate(("高", "低")):
            work = self.work / folder
            work.mkdir(parents=True)
            for name, body in _cards().items():
                if index and name == "LF.L0":
                    body = body.replace("冬季,方式", "春季,方式")
                if index and name in ("LF.L6", "LF.LP6"):
                    body = body.replace(".50", ".30")
                _write(work, name, body)
        with patch.dict(os.environ, {"PSASP_NONINTERACTIVE": "0"}), \
                patch.object(sys.stdin, "isatty", return_value=True), \
                patch("builtins.input", side_effect=["5", "png", "高", "低"]), \
                patch.object(cli, "collect", return_value=0) as collect, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--root", str(self.work), "--timeout", "5"]), 0)
        args = collect.call_args.args
        self.assertEqual(args[1], [f"{name}.bmp" for name in cli.PAIR])
        self.assertEqual(args[4][:2], ("高", "低"))
        self.assertTrue(args[5])

    def test_png_conversion_preserves_every_pixel_and_original_hash(self):
        from PIL import Image
        self.work.mkdir()
        source = self.work / "原件.bmp"
        # 小型内存测试样本只用于校验位图转码，包含非灰度颜色和行填充。
        pixels = bytes(range(18))
        Image.frombytes("RGB", (3, 2), pixels).save(source, format="BMP")
        record = dict(file=source.name, sha256=digest(source))
        folder = self.work / "副本"
        result = cli.copy_png(self.work, [record], folder)
        self.assertTrue(result[0]["same_pixels"])
        self.assertEqual(record["sha256"], digest(source))
        with Image.open(folder / "原件.png") as png:
            self.assertEqual(png.convert("RGB").tobytes(), pixels)
        self.assertFalse(load(folder / "copies.json")["producer_verified"])
        with self.assertRaises(FileExistsError):
            cli.copy_png(self.work, [record], folder)
        record["sha256"] = "invalid"
        with self.assertRaisesRegex(ValueError, "摘要"):
            cli.copy_png(self.work, [record], self.work / "错误摘要")

    def test_release_paths_and_cmd(self):
        for path in (CMD, SCRIPT, Path(__file__).resolve()):
            validate(path.relative_to(ROOT).as_posix(), path.read_bytes())
        launcher = CMD.read_bytes()
        self.assertNotIn(b"\n", launcher.replace(b"\r\n", b""))
        body = launcher.decode("ascii")
        self.assertIn("DisableDelayedExpansion", body)
        self.assertIn(r"%~dp0skills\psasp-powerflow\scripts\collect_drawings.py", body)
        self.assertIn('if not "%PSASP_NONINTERACTIVE%"=="1" pause', body)
        self.assertIn("exit /b %STATUS%", body)

    def test_interactive_choices_retry_and_cancel(self):
        class Args:
            timeout = 30
            drawings = None
            format = None

        with contextlib.redirect_stdout(io.StringIO()), patch(
                "builtins.input", side_effect=["?", "1，3", "不支持", "EMF"]):
            self.assertEqual(cli.choose(Args, False), ["电气接线图.emf", "潮流分布图.emf"])
        with contextlib.redirect_stdout(io.StringIO()), patch("builtins.input", return_value=""):
            with self.assertRaises(EOFError):
                cli.choose(Args, False)
        self.assertEqual(cli.drawings("地理接线图"), ["地理接线图"])
        self.assertEqual(cli.drawings("4"), ["电气接线图", "地理接线图", "潮流分布图"])
        self.assertEqual(cli.extension("2"), "pdf")
        self.assertFalse(self.work.exists())

    def receive(self, selected, supply, expected, timeout):
        self.assertEqual(digest(SVG), load(SVG.with_suffix(".json"))["diagram_sha256"])
        cmd = [sys.executable, "-B", "-X", "utf8", str(SCRIPT), "--non-interactive",
               "--drawings", selected, "--format", "SVG", "--timeout", str(timeout)]
        with subprocess.Popen(cmd, env=self.env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding="utf-8") as task:
            try:
                first = task.stdout.readline()
                if not first:
                    self.fail(task.stderr.read())
                event = json.loads(first)
                self.assertEqual(event["event"], "ready")
                paths = [Path(item) for item in event["files"]]
                folder = paths[0].parent
                self.assertEqual(folder.parent, self.work)
                self.assertRegex(folder.name, r"^收图-[a-f0-9]{12}$")
                self.assertEqual(len(list((folder / "runs").glob("collect-*/exports"))), 1)
                self.assertTrue(all(p.is_absolute() and not p.exists() for p in paths))
                for p in paths[:supply]:
                    with p.open("xb") as out:
                        out.write(SVG.read_bytes())
                text, error = task.communicate(timeout=timeout + 5)
            finally:
                if task.poll() is None:
                    task.kill()
                    task.wait()
        self.assertEqual(task.returncode, expected, error)
        result = json.loads(text)
        self.assertEqual(result["event"], "complete")
        self.assertFalse(result["verified_simulation"])
        self.assertFalse(result["producer_verified"])
        run = Path(result["run"])
        self.assertEqual(run.parent, folder / "runs")
        self.assertRegex(run.name, r"^collect-[a-f0-9]{12}$")
        self.assertTrue(verify(run)["ok"])
        self.assertEqual(digest(Path(result["index"])), result["index_sha256"])
        self.assertEqual(load(result["manifest"])["action"], "collect")
        self.assertEqual(result["count"], supply)
        for record in result["received"]:
            self.assertEqual((run / record["file"]).read_bytes(), SVG.read_bytes())
        return folder, result

    def test_fresh_rounds_single_and_batch(self):
        first, single = self.receive("geographic", 1, 0, 5)
        second, batch = self.receive("all", 3, 0, 5)
        self.assertNotEqual(first, second)
        self.assertEqual(single["received"][0]["requested"], "地理接线图.svg")
        self.assertEqual((first / "地理接线图.svg").read_bytes(), SVG.read_bytes())
        self.assertEqual(batch["missing"], [])
        self.assertEqual(len(batch["warnings"]), 2)

    def test_timeout_keeps_original_and_lists_missing(self):
        _, partial = self.receive("1,3", 1, 1, 2)
        self.assertTrue(partial["timed_out"])
        self.assertEqual(partial["missing"], ["潮流分布图.svg"])

    def test_silent_mode_never_prompts_or_creates_bad_job(self):
        for args in ([], ["--drawings", "all"], ["--drawings", "1,1", "--format", "emf"],
                     ["--drawings", "flow", "--format", "../svg"],
                     ["--drawings", "all", "--format", "pdf", "--timeout", "0"]):
            task = subprocess.run([sys.executable, "-B", str(SCRIPT), *args],
                                  input="1\n1\n", env=self.env, timeout=10, capture_output=True,
                                  encoding="utf-8")
            self.assertEqual(task.returncode, 2)
            self.assertEqual(json.loads(task.stderr)["event"], "error")
            self.assertEqual(task.stdout, "")
        self.assertFalse(self.work.exists())

    @unittest.skipUnless(os.name == "nt", "Windows batch entry point")
    def test_missing_install_fails_without_prompt(self):
        task = subprocess.run([os.environ["ComSpec"], "/d", "/c", CMD.name],
                              cwd=ROOT, env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=10)
        self.assertEqual(task.returncode, 3)
        self.assertIn(b"01-install.cmd", task.stdout)


if __name__ == "__main__":
    unittest.main()
