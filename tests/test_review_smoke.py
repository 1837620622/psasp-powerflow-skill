"""Use generated workspaces and the four packaged protection examples only."""
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import selfcheck
from pfkit.common import Problem, verify

EXAMPLES = ("grid-example.json", "grid-mutual-3w-example.json", "grid-pass.json", "grid-mutual-3w-pass.json")


class ProtectionSmokeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("pfkit.binding.restore", return_value="unbound"))
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "自检 工作区"
        self.root.mkdir()
        self.legacy = self.root / "protection-smoke"

    def run_examples(self, service):
        args = SimpleNamespace(root=self.root, protection=True, capture=False, live=None)
        report = {}
        cli = dict(version=selfcheck.VERSION, actions=selfcheck.ACTIONS, python_solver=False, capabilities={})
        run_process = selfcheck.subprocess.run

        def launch(command, **options):
            if len(command) >= 4 and command[3] == str(selfcheck.SCRIPTS / "pf.py"):
                return SimpleNamespace(stdout=json.dumps(cli))
            return run_process(command, **options)

        with (patch.object(selfcheck, "Service", return_value=service),
              patch.object(selfcheck.subprocess, "run", side_effect=launch),
              patch.object(selfcheck, "smoke", side_effect=lambda root, profile="inspect": 11 if profile == "inspect" else 37)):
            selfcheck.run(args, report)
        return report

    def check_study_table(self, service, report):
        doc = Path(__file__).resolve().parents[1] / "docs/paired-studies.md"
        lines = doc.read_text(encoding="utf-8").splitlines()
        for prefix, key in (("辐射", "setting"), ("双回", "setting_mutual_3w")):
            old = service.page(report[key], "findings", limit=100)["rows"]
            values = []
            offset = 0
            while offset is not None:
                page = service.page(report[key + "_pass"], "checks", offset, 100)
                values.extend(page["rows"])
                offset = page["next_offset"]
            cases = [row for row in lines if row.startswith("| " + prefix + " ")]
            self.assertTrue(cases)
            for row, finding in zip(cases, old, strict=True):
                number, relay, before, after, limit = (s.strip() for s in row.split("|")[1:-1])
                self.assertEqual([int(v) for v in re.findall(r"\d+", number)], finding["records"])
                self.assertEqual(relay.split()[0], finding["protection"])
                current = next(r for r in values if all(r[k] == finding[k] for k in ("protection", "key", "check")))
                percent = finding.get("quantity") == "range_fraction"
                if percent:
                    self.assertEqual((before, after, limit), ("0%", f"{100 * current['actual']:.4f}%",
                                                            f"{100 * current['threshold']:g}%"))
                else:
                    self.assertEqual((before, after, limit), (f"{finding['actual']:.6f}", f"{current['actual']:.6f}",
                                                            f"{current['threshold']:g}"))

    def test_old_examples_are_ignored_and_only_sealed_runs_remain(self):
        self.legacy.mkdir()
        for name in EXAMPLES:
            (self.legacy / name).write_bytes(b'{"name": "unrelated fixture"}')
        service = selfcheck.Service(self.root)
        call = service.call
        inputs = []

        def inspect(command, path, **options):
            if command != "verify":
                source = service.resolve(path)
                self.assertNotEqual(source.parent, self.legacy)
                self.assertIn(source.name, EXAMPLES)
                self.assertEqual(source.read_bytes(), (selfcheck.SCRIPTS.parent / "assets/options" / source.name).read_bytes())
                inputs.append(source)
            return call(command, path, **options)

        with patch.object(service, "call", side_effect=inspect):
            report = self.run_examples(service)
        self.assertTrue(report["ok"])
        self.check_study_table(service, report)
        self.assertEqual([(r["setting_ok"], r["failed"], r["findings"]) for r in report["protection_review"]],
                         [(False, 6, 4), (False, 12, 11), (True, 0, 0), (True, 0, 0)])
        self.assertEqual([r["operating_failures"] for r in report["protection_review"]], [0, 8, 0, 0])
        self.assertEqual([r["remote_count"] for r in report["protection_review"]], [18, 26, 18, 32])
        self.assertEqual([r["replay_count"] for r in report["protection_review"]], [0, 80, 0, 80])
        self.assertEqual([r["checked"] for r in report["protection_review"]], [74, 113, 74, 138])
        self.assertEqual([r["zero_margin"] for r in report["protection_review"][2:]],
                         [["P2/I02", "P3/I02"], ["P3/I02", "P4/I02"]])
        self.assertEqual([p.name for p in inputs], [EXAMPLES[0]] * 4 + [EXAMPLES[1]] * 3
                         + [EXAMPLES[2]] * 3 + [EXAMPLES[3]] * 3)
        self.assertEqual(len(set(inputs)), 4)
        self.assertEqual(set(self.root.iterdir()), {self.legacy, self.root / "runs"})
        for name in EXAMPLES:
            self.assertEqual((self.legacy / name).read_bytes(), b'{"name": "unrelated fixture"}')
        for key in ("model", "shortcircuit", "setting", "simulate", "model_mutual_3w",
                    "setting_mutual_3w", "simulate_mutual_3w", "model_pass", "setting_pass",
                    "simulate_pass", "model_mutual_3w_pass", "setting_mutual_3w_pass", "simulate_mutual_3w_pass"):
            self.assertTrue(verify(service.resolve(report[key]))["ok"])

    def test_linked_legacy_folder_is_untouched_even_on_failure(self):
        outside = self.home / "outside"
        outside.mkdir()
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(self.legacy))
            self.addCleanup(self.legacy.rmdir)
        else:
            self.legacy.symlink_to(outside, target_is_directory=True)
        service = selfcheck.Service(self.root)
        with patch.object(service, "call", side_effect=Problem("stop")) as call:
            for _ in range(2):
                with self.assertRaisesRegex(Problem, "stop"):
                    self.run_examples(service)
                self.assertEqual(list(outside.iterdir()), [])
                self.assertEqual(list(self.root.iterdir()), [self.legacy])
            self.assertNotEqual(call.call_args_list[0].args[1], call.call_args_list[1].args[1])

    def test_input_changed_between_commands_stops_before_reuse(self):
        service = selfcheck.Service(self.root)
        call = service.call

        def replace_input(command, path, **options):
            self.assertIn(command, ("model", "verify"))
            result = call(command, path, **options)
            if command == "model":
                service.resolve(path).write_bytes(b"{}")
            return result

        with (patch.object(service, "call", side_effect=replace_input),
              self.assertRaisesRegex(Problem, "示例文件发生变化")):
            self.run_examples(service)
        self.assertEqual(list(self.root.iterdir()), [self.root / "runs"])
        run, = (self.root / "runs").iterdir()
        self.assertTrue(verify(run)["ok"])

    def test_reparse_check_precedes_any_input_write(self):
        service = selfcheck.Service(self.root)
        original = Path.lstat
        original_open = Path.open

        def watch_open(path, *args, **kwargs):
            if path.name in EXAMPLES and path.is_relative_to(self.root):
                self.fail("Input opened before checking the directory")
            return original_open(path, *args, **kwargs)

        def reparse(path):
            if path.parent == self.root and path.name.startswith("protection-smoke"):
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x410)
            return original(path)

        with (patch.object(Path, "lstat", reparse), patch.object(Path, "open", watch_open),
              self.assertRaisesRegex(Problem, "重解析点")):
            self.run_examples(service)
        self.assertEqual(list(self.root.iterdir()), [])
