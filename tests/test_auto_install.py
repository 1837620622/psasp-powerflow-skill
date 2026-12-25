"""Offline bootstrap tests. Use synthetic assets and never launch an installer."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import Request
from zipfile import ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import auto_install as bootstrap


class ReleaseInstaller(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.target = self.root / "安装 包 !"
        self.work = self.root / "独立 工作区"
        self.work.mkdir()
        (self.work / "作业").write_bytes(b"keep")
        self.folder = f"psasp-powerflow-skill-v{bootstrap.VERSION}"
        self.archive = self.root / (self.folder + ".zip")
        self.sums = self.root / "SHA256SUMS.txt"
        self.files = {name: b"synthetic" for name in (
            "01-install.sh", "01-install.cmd", "02-test.cmd", "03-collect.cmd",
            "04-update.cmd", "04-update.sh", "LICENSE",
            "install.py", "selfcheck.py", "requirements.txt", "requirements-powsybl.txt",
            "tools/auto_install.py", "tools/bootstrap.ps1", "tools/clients.py",
            "skills/psasp-powerflow/SKILL.md", "skills/psasp-powerflow/scripts/pf.py")}
        self.version = "skills/psasp-powerflow/scripts/pfkit/__init__.py"
        self.files[self.version] = f'VERSION = "{bootstrap.VERSION}"\n'.encode()
        self.args = ["--from-dir", str(self.root), "--install-dir", str(self.target)]
        self.receipt = self.root / "app/install-check.json"
        runtime = patch.object(bootstrap, "default_root", return_value=self.receipt.parent / "releases")
        runtime.start()
        self.addCleanup(runtime.stop)
        env = patch.dict(os.environ, PSASP_WORKSPACE=str(self.work), PSASP_REGISTER_MCP="1",
                         PSASP_WITH_POWSYBL="1", PSASP_ALLOW_UI="1")
        env.start()
        self.addCleanup(env.stop)
        start = patch.object(bootstrap.subprocess, "run")
        self.launch = start.start()
        self.addCleanup(start.stop)
        self.launch.return_value.returncode = 0

    def pack(self, *extra):
        with ZipFile(self.archive, "w") as archive:
            for name, data in self.files.items():
                archive.writestr(f"{self.folder}/{name}", data)
            for name in extra:
                archive.writestr(name, b"extra")
        self.sums.write_text(sha256(self.archive.read_bytes()).hexdigest() + "  " + self.archive.name + "\n",
                             encoding="ascii")

    def invoke(self, args):
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = bootstrap.main(args)
        return code, out.getvalue()

    def test_check_only_and_online_fixed_release(self):
        self.pack()
        self.assertEqual(self.invoke([*self.args, "--check-only"])[0], 0)
        base = f"https://github.com/1837620622/psasp-powerflow-skill/releases/download/v{bootstrap.VERSION}/"
        assets = {base + p.name: p.read_bytes() for p in (self.sums, self.archive)}
        urls = []

        def fetch(url):
            urls.append(url)
            return BytesIO(assets[url])

        with patch.object(bootstrap, "_download", side_effect=fetch):
            self.assertEqual(self.invoke(["--install-dir", str(self.target), "--check-only"])[0], 0)
        self.assertCountEqual(urls, assets)
        self.assertFalse(self.target.exists())
        self.launch.assert_not_called()

    def test_redirects_stay_on_https_release_assets(self):
        handler = bootstrap._GitHubRedirect()
        req = Request(f"{bootstrap.RELEASES}/download/v{bootstrap.VERSION}/{self.archive.name}")
        for url in ("http://github.com/example", "https://example.org/file",
                    "https://github.com.example.org/file"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                handler.redirect_request(req, None, 302, "", {}, url)
        target = "https://release-assets.githubusercontent.com/test"
        self.assertEqual(handler.redirect_request(req, None, 302, "", {}, target).full_url, target)

    def test_damaged_or_ambiguous_checksum(self):
        self.pack()
        good = self.sums.read_bytes()
        for invalid in (b"", good * 2, good.replace(b".zip", b".txt"), b"0" * 64 + good[64:]):
            self.sums.write_bytes(invalid)
            self.assertEqual(self.invoke(self.args)[0], 1)
        self.sums.write_bytes(good)
        self.archive.write_bytes(self.archive.read_bytes() + b"x")
        self.assertEqual(self.invoke(self.args)[0], 1)
        self.launch.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_unsafe_archive_and_invalid_release(self):
        symlink = ZipInfo(self.folder + "/jump")
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        for item in ("extra/file", "/absolute", symlink,
                     *(self.folder + "/" + n for n in ("../escape", "type:stream", "folder/../file",
                       "FILE\\bad", "CON.txt", "a./b", "INSTALL.PY", "install.py/extra", "tools", "vendor.exe", "tools/extra.DLL"))):
            with self.subTest(item=item):
                self.pack(item)
                self.assertEqual(self.invoke(self.args)[0], 1)
        self.pack()
        with patch.object(bootstrap, "MAX_EXPANDED", 10):
            self.assertEqual(self.invoke(self.args)[0], 1)
        self.files[self.version] = b'VERSION = "0.0.1"'
        self.pack()
        self.assertEqual(self.invoke(self.args)[0], 1)
        del self.files["02-test.cmd"]
        self.pack()
        self.assertEqual(self.invoke(self.args)[0], 1)
        self.launch.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_install_preserves_workspace_and_never_enables_optional_features(self):
        self.pack()
        folder = self.target / self.folder
        for _ in range(2):
            code, out = self.invoke(self.args)
            self.assertEqual(code, 0, out)
            self.assertIn(str(folder), out)
            args, kw = self.launch.call_args
            self.assertEqual(Path(kw["cwd"]), folder)
            self.assertEqual(args[0][-1], "01-install.cmd" if os.name == "nt" else "01-install.sh")
            self.assertFalse(kw.get("shell"))
            self.assertEqual(kw["env"]["PSASP_WORKSPACE"], str(self.work))
            self.assertEqual(kw["env"]["PSASP_NONINTERACTIVE"], "1")
            for key in ("PSASP_WITH_POWSYBL", "PSASP_REGISTER_MCP", "PSASP_ALLOW_UI"):
                self.assertNotEqual(kw["env"].get(key), "1")
        self.assertEqual(self.launch.call_count, 2)
        self.assertEqual((self.work / "作业").read_bytes(), b"keep")
        self.assertTrue((folder / "03-collect.cmd").is_file())
        changed = folder / "install.py"
        changed.write_bytes(b"private change")
        self.assertEqual(self.invoke(self.args)[0], 1)
        self.assertEqual(changed.read_bytes(), b"private change")
        self.assertEqual(self.launch.call_count, 2)

    def installed(self, version, mode="installed", ok=True):
        self.receipt.parent.mkdir(exist_ok=True)
        self.receipt.write_text(json.dumps({"version": version, "ok": ok, "mode": mode}), encoding="utf-8")

    def test_runtime_only_is_explicit_and_sticky(self):
        self.pack()
        self.installed(bootstrap.VERSION)
        self.assertEqual(self.invoke([*self.args, "--runtime-only"])[0], 0)
        env = self.launch.call_args.kwargs["env"]
        self.assertEqual(env["PSASP_RUNTIME_ONLY"], "1")
        self.assertEqual(env["PYTHONIOENCODING"], "utf-8")
        self.installed(bootstrap.VERSION, mode="runtime-only")
        self.assertEqual(self.invoke(self.args)[0], 0)
        self.assertEqual(self.launch.call_args.kwargs["env"]["PSASP_RUNTIME_ONLY"], "1")

    def test_no_downgrade_or_ambiguous_mode(self):
        self.pack()
        for version, mode in (("999.0.0", "installed"), ("other", "runtime-only"),
                              (bootstrap.VERSION, "unknown")):
            with self.subTest(version=version, mode=mode):
                self.installed(version, mode=mode)
                self.assertEqual(self.invoke(self.args)[0], 1)
        self.launch.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_failed_install_and_workspace_overlap(self):
        self.pack()
        with patch.dict(os.environ, PSASP_WORKSPACE=str(self.target)):
            self.assertEqual(self.invoke(self.args)[0], 1)
        self.launch.assert_not_called()
        self.launch.return_value.returncode = 9
        code, out = self.invoke(self.args)
        self.assertEqual(code, 1)
        self.assertIn("9", out)

    def test_linked_destination_is_refused(self):
        self.pack()
        try:
            self.target.symlink_to(self.work, target_is_directory=True)
        except OSError:
            self.skipTest("This host cannot create a directory symlink")
        self.assertEqual(self.invoke(self.args)[0], 1)
        self.assertFalse((self.work / self.folder).exists())
        self.launch.assert_not_called()

    def online_release(self, version):
        base = "https://github.com/1837620622/psasp-powerflow-skill/releases/"
        self.folder = f"psasp-powerflow-skill-v{version}"
        self.archive = self.root / (self.folder + ".zip")
        self.files[self.version] = f'VERSION = "{version}"\n'.encode()
        self.pack()
        self.api = "https://api.github.com/repos/1837620622/psasp-powerflow-skill/releases/latest"
        self.urls = []
        contents = {base + f"download/v{version}/" + p.name: p.read_bytes()
                    for p in (self.archive, self.sums)}
        release = dict(tag_name="v" + version, html_url=base + "tag/v" + version,
                       draft=False, prerelease=False, assets=[
                           dict(name=link.rsplit("/", 1)[1], browser_download_url=link, state="uploaded",
                                digest="sha256:" + sha256(data).hexdigest()) for link, data in contents.items()])

        def fetch(url):
            self.urls.append(url)
            if url == self.api:
                return BytesIO(json.dumps(release).encode())
            return BytesIO(contents[url])

        return release, patch.object(bootstrap, "_download", side_effect=fetch)

    def test_check_update_only_contacts_official_metadata(self):
        _, online = self.online_release("42.12.0")
        self.installed("42.9.0")
        with online:
            code, report = self.invoke(["--check-update"])
        self.assertEqual(code, 0, report)
        self.assertIn("42.9.0", report)
        self.assertIn("42.12.0", report)
        self.assertEqual(self.urls, [self.api])
        self.launch.assert_not_called()

    def test_updater_respects_newer_install_and_script_floor(self):
        for remote, local in ((bootstrap.VERSION, "1.0.0"), ("1.1.0", "1.0.0"), ("42.9.0", "42.10.0")):
            self.installed(local)
            _, online = self.online_release(remote)
            with self.subTest(version=remote), online:
                code, report = self.invoke(["--update"])
                self.assertEqual(code, 0, report)
                self.assertEqual(self.urls, [self.api])
        self.launch.assert_not_called()

    def test_update_preserves_runtime_mode_and_uses_full_archive(self):
        self.installed("42.9.0", mode="runtime-only")
        _, online = self.online_release("42.10.0")
        with online:
            args = ["--update", "--install-dir", str(self.target)]
            self.assertEqual(self.invoke([*args, "--check-only"])[0], 0)
            self.assertFalse(self.target.exists())
            self.launch.assert_not_called()
            code, report = self.invoke(args)
        self.assertEqual(code, 0, report)
        self.assertEqual(len(self.urls), 6)
        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual(self.launch.call_args.kwargs["env"]["PSASP_RUNTIME_ONLY"], "1")
        self.assertEqual(self.launch.call_args.kwargs["cwd"], self.target / self.folder)
        self.assertTrue((self.target / self.folder / "02-test.cmd").exists())

    def test_unknown_release_or_asset_is_never_treated_as_current(self):
        for change in ({"tag_name": "v02.1.0"}, {"tag_name": "v2.1.0-rc1"}, {"tag_name": None},
                       {"tag_name": "../bad"}, {"tag_name": "2.1.0"}, {"draft": True},
                       {"prerelease": True}, {"html_url": "https://example.org/releases"},
                       {"assets": []}, {"assets": [{"name": "setup.exe"}]}):
            release, online = self.online_release(bootstrap.VERSION)
            release.update(change)
            with online, self.subTest(change=change):
                self.assertEqual(self.invoke(["--check-update"])[0], 1)
                self.assertEqual(self.urls, [self.api])
        for change in ({"name": "install.exe"}, {"state": "new"},
                       {"browser_download_url": "https://example.org/other.zip"}):
            release, online = self.online_release("42.12.0")
            release["assets"][0].update(change)
            with online, self.subTest(change=change):
                self.assertEqual(self.invoke(["--update"])[0], 1)
                self.assertEqual(self.urls, [self.api])
        self.launch.assert_not_called()

    def test_update_rechecks_github_asset_digest(self):
        release, online = self.online_release("42.12.0")
        release["assets"][0]["digest"] = "sha256:" + "0" * 64
        with online:
            self.assertEqual(self.invoke(["--update"])[0], 1)
        self.launch.assert_not_called()

    def test_updater_does_not_claim_failed_or_incomplete_install_is_current(self):
        for version in (bootstrap.VERSION, None):
            self.installed(version, ok=False)
            _, online = self.online_release(bootstrap.VERSION)
            with online, self.subTest(version=version):
                code, msg = self.invoke(["--check-update"])
                self.assertEqual(code, 1)
                self.assertIn("install-check.json", msg)
                self.assertEqual(self.urls, [])
        self.launch.assert_not_called()

    def test_first_auto_setup_respects_runtime_only_environment(self):
        self.pack()
        with patch.dict(os.environ, PSASP_RUNTIME_ONLY="1"):
            self.assertEqual(self.invoke(self.args)[0], 0)
        self.assertEqual(self.launch.call_args.kwargs["env"]["PSASP_RUNTIME_ONLY"], "1")
