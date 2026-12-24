"""Checks for documentation, export evidence and client installation in isolated directories."""
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/psasp-powerflow"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SKILL / "scripts"))
from install import write_copy
from pfkit import VERSION
from pfkit.common import Problem, digest, load
from pfkit.service import Service
from pfkit.route import _signature


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.svc = Service(self.root / "work")
        self.original = ROOT / "docs/media/ieee14-vl4.svg"

    def test_real_svg_export_watcher_retains_bytes(self):
        target = self.svc.root / "当前图.svg"
        body = self.original.read_bytes()
        self.assertEqual(hashlib.sha256(body).hexdigest(),
                         load(self.original.with_suffix(".json"))["diagram_sha256"])
        def copy_native_export():
            stop = time.monotonic() + 5
            while time.monotonic() < stop:
                if any((self.svc.root / "runs").glob("export-*")):
                    time.sleep(.1)
                    target.write_bytes(body)
                    return
                time.sleep(.02)
        thread = threading.Thread(target=copy_native_export, daemon=True)
        thread.start()
        try:
            receipt = self.svc.call("export", target.name, options={"timeout": 7})
        finally:
            thread.join(6)
        self.assertEqual(receipt["sha256"], digest(self.original))
        self.assertFalse(receipt["producer_verified"])
        self.assertFalse(receipt["verified_simulation"])
        self.assertTrue(self.svc.call("verify", receipt["run"])["ok"])
        self.assertEqual(self.svc.resolve(receipt["run"] + "/export.svg").read_bytes(), body)
        with self.assertRaises(Problem):
            self.svc.call("export", target.name)

    def test_invalid_export_signatures(self):
        for ext, data in [(".png", b"broken"), (".pdf", b"%PDF-1.7"),
                          (".emf", b"not complete"), (".svg", b"<html/>")]:
            with self.subTest(ext=ext), self.assertRaises(Problem):
                _signature(ext, data)
        with self.assertRaises(Problem):
            self.svc.call("export", "../outside.png")

    def test_install_and_upgrade_preserve_edits(self):
        base = self.root / "用户文件" / "skills"
        target, backup = write_copy(base, self.svc.root)
        self.assertIsNone(backup)
        self.assertEqual(digest(target / "SKILL.md"), digest(SKILL / "SKILL.md"))
        (target / "personal.txt").write_text("local")
        with self.assertRaises(FileExistsError):
            write_copy(base, self.svc.root)
        new, preserved = write_copy(base, self.svc.root, replace=True)
        self.assertEqual((preserved / "personal.txt").read_text(), "local")
        self.assertFalse((new / "personal.txt").exists())
        self.assertTrue((new / "scripts/capture.ps1").is_file())

    def test_skill_metadata_assets_and_local_links(self):
        guide = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(guide.startswith("---\nname: psasp-powerflow\ndescription:"))
        self.assertIn(f"## {VERSION}\n", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        for asset in (SKILL / "assets").rglob("*.json"):
            json.loads(asset.read_text(encoding="utf-8"))
        for doc in [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md"), *SKILL.rglob("*.md")]:
            for path in re.findall(r'\]\(([^ )]+)\)', doc.read_text(encoding="utf-8")):
                if "://" not in path and not path.startswith("#"):
                    ref = (doc.parent / path.split("#")[0]).resolve()
                    self.assertTrue(ref.is_relative_to(ROOT) and ref.exists(), f"{doc}: {path}")

    def test_automatic_install_is_exercised_on_both_os_families(self):
        for path in (ROOT / "tools/windows_ci.py", ROOT / ".github/workflows/verify.yml"):
            text = path.read_text("utf-8")
            for marker in ("auto_install.py", "--from-dir", "install-check.json"):
                self.assertIn(marker, text)

    def test_natural_language_is_the_skill_entry_point(self):
        guide = (SKILL / "SKILL.md").read_text("utf-8")
        for marker in ("psasp_route", "--request", "request", "steps", "requires_confirmation"):
            self.assertIn(marker, guide)
        agent = (SKILL / "agents/openai.yaml").read_text("utf-8")
        self.assertIn("psasp_route", agent)
        self.assertIn("allow_implicit_invocation: true", agent)

    def test_auto_setup_link_is_pinned_and_verified(self):
        from tools import auto_install
        guide = (ROOT / "docs/install.md").read_text("utf-8")
        self.assertEqual(auto_install.VERSION, VERSION)
        self.assertIn(f"/v{VERSION}/tools/auto_install.py", guide)
        self.assertIn(hashlib.sha256((ROOT / "tools/auto_install.py").read_bytes()).hexdigest(), guide)
        for word in ("install-check.json", "01-install.cmd", "01-install.sh", "native_tested", "psasp_route"):
            self.assertIn(word, guide)
        self.assertIn("docs/install.md", (ROOT / "README.md").read_text("utf-8"))

    def test_ci_checks_cc_switch_from_a_deployed_directory(self):
        for path in (ROOT / "tools/windows_ci.py", ROOT / ".github/workflows/verify.yml"):
            self.assertIn(".agents/skills/psasp-powerflow/scripts/cc_switch.py", path.read_text("utf-8"))

    def test_versioned_links_checksums_and_changelog_follow_the_build(self):
        release = (ROOT / "CHANGELOG.md").read_text("utf-8")
        versions = re.findall(r"^## (\d+\.\d+\.\d+)$", release, re.M)
        self.assertEqual(versions[0], VERSION)
        self.assertEqual(len(versions), len(set(versions)))
        for rel in ("README.md", "docs/install.md", "docs/release.md"):
            doc = (ROOT / rel).read_text("utf-8")
            self.assertIn(f"psasp-powerflow-skill-v{VERSION}.zip", doc)
            for ref in re.findall(r"(?:/v|skill-v)(\d+\.\d+\.\d+)", doc):
                self.assertEqual(ref, VERSION, rel)
        installer = (ROOT / "docs/install.md").read_text("utf-8")
        expected = hashlib.sha256((ROOT / "tools/auto_install.py").read_bytes()).hexdigest()
        hashes = re.findall(r"\b[0-9a-f]{64}\b", installer)
        self.assertGreaterEqual(len(hashes), 3)
        self.assertEqual(set(hashes), {expected})

    def test_install_examples_cover_the_runtime_only_and_verified_paths(self):
        guide = (ROOT / "docs/clients.md").read_text("utf-8")
        commands = [line for line in guide.splitlines() if "install.py --client" in line]
        self.assertEqual(len(commands), 2)
        for command in commands:
            self.assertIn("--verify-installed", command)
        readme = (ROOT / "README.md").read_text("utf-8")
        self.assertIn("PSASP_RUNTIME_ONLY=1", readme)
        self.assertNotIn("发布检查按元件编号", readme)

    def test_workflow_documents_ownership_and_directory_rules(self):
        for path in (SKILL / "SKILL.md", ROOT / "README.md"):
            doc = path.read_text("utf-8")
            for term in ("scratch-", "native-temp", "manifest.json", "不加日期"):
                self.assertIn(term, doc, path)

    @unittest.skipIf(sys.platform == "win32", "POSIX bootstrap example")
    def test_installer_example_drops_its_download_on_bad_checksum(self):
        import os
        import subprocess
        guide = (ROOT / "docs/install.md").read_text("utf-8")
        snippet = re.search(r"```sh\n(.*?)```", guide, re.S)[1]
        self.assertNotIn("rm -rf", snippet)
        temp = self.root / "下载 缓存"
        temp.mkdir()
        keep = temp / "user"
        keep.write_bytes(b"preserve")
        # No network access. Supply a bad payload at the documented -o path.
        stub = 'curl() { while [ "$1" != "-o" ]; do shift; done; printf bad > "$2"; }\n'
        proc = subprocess.run(["/bin/sh", "-c", stub + snippet], cwd=self.root, timeout=15,
                              env=dict(os.environ, TMPDIR=str(temp)), capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(list(temp.iterdir()), [keep])
        self.assertEqual(keep.read_bytes(), b"preserve")
