"""Client templates are installed as local review files, never as global registrations."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.clients import NAME, generate


class ClientAdapters(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.work = self.base / "项目 副本 O'Brien & test"
        self.folder = self.work / "client-configs"
        self.scripts = ROOT / "skills" / NAME / "scripts"
        self.launch = [sys.executable, str(self.scripts / "mcp_server.py"), "--root", str(self.work)]

    def read(self, name):
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def test_codex_is_disabled_until_the_operator_requests_a_session(self):
        generate(self.work, self.launch)
        cfg = tomllib.loads((self.folder / "codex-mcp.toml").read_text(encoding="utf-8"))
        entry = cfg["mcp_servers"][NAME]
        self.assertIs(entry["enabled"], False)
        self.assertEqual([entry["command"], *entry["args"]], self.launch)
        self.assertGreater(entry["tool_timeout_sec"], 120)

    def test_local_stdio_layouts(self):
        original = self.launch[:]
        paths = generate(self.work, self.launch)
        self.assertEqual(self.launch, original)
        self.assertEqual(list(self.work.iterdir()), [self.folder])
        for name, file in paths.items():
            self.assertEqual(Path(file), self.folder / name)
        for name in ("cursor-mcp.json", "devin-mcp.json", "pi-mcp.json", "mcpServers.json",
                     "vscode-mcp.json"):
            root = "servers" if name == "vscode-mcp.json" else "mcpServers"
            entry = self.read(name)[root][NAME]
            self.assertEqual([entry["command"], *entry["args"]], self.launch)
            self.assertNotIn("env", entry)
        self.assertEqual(self.read("cursor-mcp.json")["mcpServers"][NAME]["type"], "stdio")
        v2 = self.read("opencode.jsonc")["mcp"]["servers"][NAME]
        self.assertEqual(v2, dict(type="local", command=self.launch))
        v1 = self.read("opencode-v1.json")["mcp"][NAME]
        self.assertEqual(v1, dict(type="local", command=self.launch, enabled=True))

    def test_dsh_patch_and_quoted_commands(self):
        generate(self.work, self.launch)
        text = (self.folder / "dsh-mcp.yaml").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("- insert:\n"))
        self.assertIn("'@deepseek-ai/dsh-mcp-client'", text)
        self.assertIn("transport: stdio", text)
        lines = [json.loads(s.split(": ", 1)[1]) for s in text.splitlines()
                 if s.strip().startswith(("command:", "args:"))]
        self.assertEqual([lines[0], *lines[1]], self.launch)
        guide = (self.folder / "local-cli.md").read_text(encoding="utf-8")
        self.assertIn("O''Brien", guide)
        command = guide.split("```bash\n")[1].splitlines()[0]
        self.assertEqual(shlex.split(command), self.read("cli-argv.json")["doctor"])

    def test_real_cli_accepts_generated_arguments(self):
        generate(self.work, self.launch)
        cmds = self.read("cli-argv.json")
        self.assertEqual(cmds["mcp_stdio"], self.launch)
        self.assertEqual(cmds["doctor"], [sys.executable, str(self.scripts / "pf.py"),
                                         "doctor", "--root", str(self.work)])
        process = subprocess.run(cmds["doctor"], shell=False, cwd=self.base, capture_output=True,
                                 timeout=30, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                                                      PYTHONIOENCODING="utf-8"))
        self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8", "replace"))
        self.assertIn("doctor", json.loads(process.stdout)["actions"])
        self.assertNotIn("--confirm", str(cmds))

    def test_conflicts_and_repeat_install(self):
        paths = generate(self.work, self.launch)
        self.assertEqual(paths, generate(self.work, self.launch))
        name = "devin-mcp.json"
        Path(paths[name]).write_text("personal settings", encoding="utf-8")
        next_paths = generate(self.work, self.launch)
        self.assertNotEqual(next_paths[name], paths[name])
        self.assertEqual(self.read(Path(next_paths[name]).name), self.read("mcpServers.json"))
        self.assertEqual(Path(paths[name]).read_text(encoding="utf-8"), "personal settings")
        self.assertEqual(next_paths, generate(self.work, self.launch))

    def test_reject_launch_path_or_work_mismatch(self):
        for candidate in (["python", *self.launch[1:]], [self.launch[0], "mcp_server.py",
                          *self.launch[2:]], self.launch + ["--confirm"],
                          [*self.launch[:3], str(self.base)], ["bad\nline", *self.launch[1:]]):
            with self.subTest(argv=candidate), self.assertRaises(ValueError):
                generate(self.work, candidate)
        self.assertFalse(self.folder.exists())

    def test_linked_folder_and_target(self):
        self.work.mkdir()
        outside = self.base / "outside"
        outside.mkdir()
        try:
            self.folder.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("Directory symlinks unavailable")
        with self.assertRaises(ValueError):
            generate(self.work, self.launch)
        self.assertFalse(list(outside.iterdir()))
        self.folder.unlink()
        self.folder.mkdir()
        (self.folder / "mcpServers.json").symlink_to(outside / "file")
        with self.assertRaises(ValueError):
            generate(self.work, self.launch)
        self.assertFalse(list(outside.iterdir()))


if __name__ == "__main__":
    unittest.main()
