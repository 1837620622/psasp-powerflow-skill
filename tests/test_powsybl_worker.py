"""Process-boundary tests with a synthetic import sentinel. No solver is available."""
from contextlib import chdir, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"
sys.path.insert(0, str(SCRIPTS))
from pfkit import consent, powsybl
from pfkit.common import Problem, digest, load, new_run, verify
from pfkit.service import Service

# Replace just the optional binding, in a temporary location outside the project.
# Its import records the child PID. Empty frames carry no electrical measurements.
_SENTINEL = '''
import os
from pathlib import Path
from types import SimpleNamespace
Path(__file__).with_name("import.pid").write_text(str(os.getpid()), encoding="ascii")
class Empty:
    index = []
    def reset_index(self):
        return self
    def to_dict(self, *args):
        return []
class Network:
    def __getattr__(self, name):
        if name.startswith("get_"):
            return Empty
        raise AttributeError(name)
component = SimpleNamespace(connected_component_num=0, synchronous_component_num=0,
    status="CONVERGED", iteration_count=0, reference_bus_id="fixture", slack_bus_results=[])
network = SimpleNamespace(load_from_string=lambda *a: Network(), create_ieee14=Network)
loadflow = SimpleNamespace(get_provider_names=lambda: ["OpenLoadFlow"],
                           run_ac=lambda *a, **kw: [component], run_dc=lambda *a, **kw: [component])
'''


class Worker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.service = Service(self.home / "作业 副本")
        self.src = self.service.root / "输入.xiidm"
        self.src.write_bytes(b"<network/>")
        self.binding = self.home / "pypowsybl.py"
        self.binding.write_text(_SENTINEL, encoding="utf-8")
        self.marker = self.home / "import.pid"
        info = self.home / "pypowsybl-0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Name: pypowsybl\nVersion: 0\n", encoding="ascii")
        self.request = dict(command="bridge", path=self.src.name, engine="powsybl")
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        self.enterContext(patch.object(sys, "path", [str(self.home), *sys.path]))
        previous = sys.modules.pop("pypowsybl", None)
        if previous is not None:
            self.addCleanup(sys.modules.__setitem__, "pypowsybl", previous)
        self.addCleanup(sys.modules.pop, "pypowsybl", None)
        self.assertEqual(Path(consent._bridge("powsybl", self.service.root)["module"]["path"]), self.binding)
        self.original = subprocess.run
        self.launch = self.enterContext(patch("subprocess.run", side_effect=self.synthetic))

    def synthetic(self, args, **kwargs):
        self.assertEqual(args[:2], [sys.executable, "-I"])
        self.assertFalse(kwargs["shell"])
        self.assertNotIn(str(self.service.root), " ".join(args))
        self.assertEqual(Path(args[-1]), SCRIPTS / "pfkit" / "_powsybl_worker.py")
        # Isolated mode ignores PYTHONPATH. Inject the sentinel only in this test.
        bootstrap = ("import runpy,sys;sys.path.insert(0,sys.argv[1]);"
                     "runpy.run_path(sys.argv[2],run_name='__main__')")
        return self.original([*args[:-1], "-c", bootstrap, str(self.home), args[-1]], **kwargs)

    def review(self):
        with patch.object(consent, "_terminal", return_value=True), \
                patch.object(consent, "_challenge", return_value="fixture"), \
                patch("builtins.input", return_value="fixture"), redirect_stdout(StringIO()):
            consent.approve(self.service, **self.request)

    def invoke(self):
        return self.service.call(**self.request, confirm=True)

    def test_only_child_imports_binding_and_results_still_seal(self):
        self.review()
        result = self.invoke()
        self.assertNotIn("pypowsybl", sys.modules)
        self.assertNotEqual(int(self.marker.read_text("ascii")), os.getpid())
        self.assertTrue(self.service.call("verify", result["run"])["ok"])
        self.assertEqual(result["input_hash"], digest(self.src))
        self.assertEqual(self.launch.call_args.kwargs["timeout"], 120)
        self.assertFalse(list(self.service.root.rglob("scratch-*")))
        with self.assertRaisesRegex(Problem, "单次授权"):
            self.invoke()
        self.launch.assert_called_once()
        self.assertFalse(list((self.home / ".psasp-powerflow-consent").iterdir()))

    def test_worker_refuses_direct_entry_without_handoff(self):
        with self.assertRaisesRegex(Problem, "授权"):
            powsybl.run(self.src, new_run(self.service.root, "bridge"), {})
        self.assertFalse(self.marker.exists())
        self.launch.assert_not_called()

    def test_approved_file_changes_before_worker_reads_it(self):
        self.review()

        def changed(*args, **kwargs):
            self.src.write_bytes(b"<network id='changed'/>")
            return self.synthetic(*args, **kwargs)

        self.launch.side_effect = changed
        with self.assertRaises(Problem):
            self.invoke()
        self.assertFalse(self.marker.exists())
        self.assertFalse(list(self.service.root.rglob("manifest.json")))
        self.assertFalse(list((self.home / ".psasp-powerflow-consent").iterdir()))

    def test_timeout_is_checked_bound_and_cleans_up(self):
        for value in [0, -1, True, 1.5, 3601]:
            with self.subTest(value=value), self.assertRaises(Problem):
                powsybl._options({"timeout": value}, True)
        self.request.update(path=None, options={"timeout": 3, "container": None})
        self.review()
        self.request["options"]["timeout"] = 4
        with self.assertRaisesRegex(Problem, "单次授权"):
            self.invoke()
        self.launch.assert_not_called()
        self.request["options"]["timeout"] = 3
        children = []
        spawn = subprocess.Popen

        def observe(args, **kwargs):
            child = spawn(args, **kwargs)
            children.append(child)
            return child

        def hanging(args, **kwargs):
            self.assertEqual(kwargs["timeout"], 3)
            return self.original([sys.executable, "-I", "-c", "import time; time.sleep(30)"], **kwargs)

        self.launch.side_effect = hanging
        with patch("subprocess.Popen", side_effect=observe), self.assertRaisesRegex(Problem, "超时"):
            self.invoke()
        self.assertIsNotNone(children[0].returncode)
        self.assertEqual(self.launch.call_args.kwargs["timeout"], 3)
        self.assertFalse(self.marker.exists())
        self.assertFalse(list(self.service.root.rglob("scratch-*")))
        self.assertFalse(list((self.home / ".psasp-powerflow-consent").iterdir()))

    def test_handoff_rejects_parameter_substitution_before_import(self):
        self.review()

        def changed(args, **kwargs):
            request = json.loads(kwargs["input"])
            request["options"]["method"] = "dc"
            kwargs["input"] = json.dumps(request).encode()
            return self.synthetic(args, **kwargs)

        self.launch.side_effect = changed
        with self.assertRaises(Problem):
            self.invoke()
        self.assertFalse(self.marker.exists())
        self.assertFalse(list(self.service.root.rglob("manifest.json")))

    def test_existing_output_cannot_be_overwritten_by_the_child(self):
        self.review()

        def changed(args, **kwargs):
            dest = self.service.resolve(json.loads(kwargs["input"])["run"])
            (dest / "components.json").write_bytes(b"unrelated")
            return self.synthetic(args, **kwargs)

        self.launch.side_effect = changed
        with self.assertRaises(Problem):
            self.invoke()
        self.assertFalse(self.marker.exists())
        output, = self.service.root.rglob("components.json")
        self.assertEqual(output.read_bytes(), b"unrelated")

    def test_binding_change_cannot_be_imported_with_existing_approval(self):
        self.review()

        def changed(*args, **kwargs):
            self.binding.write_text(_SENTINEL + "\n# changed", encoding="utf-8")
            return self.synthetic(*args, **kwargs)

        self.launch.side_effect = changed
        with self.assertRaises(Problem):
            self.invoke()
        self.assertFalse(self.marker.exists())
        self.assertFalse(list(self.service.root.rglob("manifest.json")))

    def test_readme_check_uses_independent_sealed_runs(self):
        script = SCRIPTS.parents[2] / "tools/check_powsybl.py"
        report = self.home / "out/powsybl"
        report.mkdir(parents=True)
        source = report / "tutorial.xiidm"
        source.write_bytes(b"<network/>")
        with chdir(self.home), patch.object(sys, "path", sys.path.copy()), \
                patch.object(consent, "_terminal", return_value=True), \
                patch.object(consent, "_challenge", return_value="fixture"), \
                patch("builtins.input", return_value="fixture"), redirect_stdout(StringIO()):
            checker = runpy.run_path(str(script))
            run = checker["run"]
            first, ac = run(None, report, {"container": None})
            second, tutorial = run(source, report, {})
            third, dc = run(None, report, {"method": "dc", "container": None})
        self.assertEqual(self.launch.call_count, 3)
        self.assertEqual(third["method"], "dc")
        self.assertEqual(first["network"], "PowSyBl IEEE14")
        self.assertEqual(second["input_hash"], digest(source))
        self.assertNotEqual(ac, tutorial)
        self.assertEqual(ac.parent, report / "runs")
        self.assertEqual(tutorial.parent, report / "runs")
        runs = {"ac": ac, "tutorial": tutorial, "dc": dc}
        manifests = {folder: digest(folder / "manifest.json") for folder in runs.values()}
        checker["seal_report"](report, first["source"], runs, {}, {})
        self.assertTrue(verify(report)["ok"])
        self.assertTrue((report / "diagram-check.json").is_file())
        self.assertTrue((report / "stations-check.json").is_file())
        svc = Service(report)
        index = load(report / "runs.json")
        for name, folder in runs.items():
            self.assertEqual(svc.resolve(index[name]), folder)
            self.assertEqual(digest(folder / "manifest.json"), manifests[folder])
            self.assertTrue(svc.call("verify", index[name])["ok"])
        self.assertNotIn("pypowsybl", sys.modules)
