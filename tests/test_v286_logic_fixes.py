"""Regression tests for the v2.8.6 deep-review logic fixes (M2/M3/M4/L1/L2)."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "psasp-powerflow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pfkit import bridges, scratch, workspace_mgr  # noqa: E402
from pfkit.common import Problem  # noqa: E402


class TestV286LogicFixes(unittest.TestCase):
    def test_m2_staged_script_enables_utf8_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            workspace_mgr.stage_script(
                work, "probe", "flags.py", b"import sys\nprint(sys.flags.utf8_mode)\n")
            res = workspace_mgr.run_staged_script(work, "probe", "flags.py")
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["stdout"].strip(), "1")

    def test_m3_consumed_token_rejected_across_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home),
                   "PYTHONDONTWRITEBYTECODE": "1"}
            token = f"cross-process-{time.time_ns()}"
            code = (
                "import sys\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "from pfkit import desktop\n"
                "from pfkit.common import Problem\n"
                "try:\n"
                "    desktop._consume_token(sys.argv[2])\n"
                "except Problem as exc:\n"
                "    print(exc)\n"
                "    sys.exit(3)\n"
            )
            args = [sys.executable, "-B", "-c", code, str(SCRIPTS), token]
            first = subprocess.run(args, env=env, cwd=tmp, capture_output=True, text=True, timeout=60)
            self.assertEqual(first.returncode, 0, first.stderr)
            second = subprocess.run(args, env=env, cwd=tmp, capture_output=True, text=True, timeout=60)
            self.assertEqual(second.returncode, 3, second.stderr)
            self.assertIn("已被写动作消费", second.stdout)
            self.assertTrue((home / ".psasp-powerflow-state" / "consumed-tokens.json").is_file())
            saved = (home / ".psasp-powerflow-state" / "consumed-tokens.json").read_text("ascii")
            self.assertNotIn(token, saved)

    def test_m4_no_bom_utf16_cjk_prefix_with_path_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = "潮流计算正常中文说明" * 220
            encoded_prefix = prefix.encode("utf-16-le")
            self.assertGreater(len(encoded_prefix), 4096)
            self.assertNotIn(0, encoded_prefix)
            fake_alice = "C:" + "\\" + "Users" + "\\" + "Alice" + "\\" + "secret.docx"
            leaked = root / "u16_cjk.txt"
            leaked.write_bytes((prefix + " " + fake_alice).encode("utf-16-le"))
            with self.assertRaisesRegex(Problem, "隐私"):
                workspace_mgr._privacy_check(leaked)

            clean_utf8 = root / "clean.txt"
            clean_utf8.write_text("潮流计算正常中文说明", encoding="utf-8")
            workspace_mgr._privacy_check(clean_utf8)

            clean_u16 = root / "clean16.txt"
            clean_u16.write_bytes((prefix + " 全部正常").encode("utf-16-le"))
            workspace_mgr._privacy_check(clean_u16)

            binary = root / "data.bin"
            binary.write_bytes(b"\x00\x01\x02\x03" * 2048)
            workspace_mgr._privacy_check(binary)

    def test_l1_sanitize_env_filters_common_credential_variables(self):
        home_dir = "C:" + "\\" + "Users" + "\\" + "lin"
        raw = {
            "PATH": "C:\\Windows\\System32",
            "PATHEXT": ".EXE;.CMD",
            "SYSTEMROOT": "C:\\Windows",
            "COMSPEC": "C:\\Windows\\system32\\cmd.exe",
            "TEMP": "C:\\Temp",
            "TMP": "C:\\Temp",
            "USERPROFILE": home_dir,
            "LOCALAPPDATA": home_dir + "\\AppData\\Local",
            "APPDATA": home_dir + "\\AppData\\Roaming",
            "PROGRAMFILES": "C:\\Program Files",
            "PSASP_WORKSPACE": "C:\\Work",
            "PYTHONUTF8": "1",
            "AWS_ACCESS_KEY_ID": "AKIA" + "1" * 16,
            "SSH_PRIVATE_KEY": "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
            "DATABASE_URL": "postgres://user:pw@host/db",
            "HTTP_PROXY": "http://user:pw@proxy:8080",
            "OPENAI_API_KEY": "sk-test",
            "DB_PASSWD": "pw",
            "CODE_SIGNING_KEY": "sig",
            "BEARER_HEADER": "Bearer x",
            "NORMAL_VAR": "ok",
        }
        clean = scratch._sanitize_env(raw)
        for drop in ("AWS_ACCESS_KEY_ID", "SSH_PRIVATE_KEY", "DATABASE_URL", "HTTP_PROXY",
                     "OPENAI_API_KEY", "DB_PASSWD", "CODE_SIGNING_KEY", "BEARER_HEADER"):
            self.assertNotIn(drop, clean)
        for keep in ("PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "USERPROFILE",
                     "LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "PSASP_WORKSPACE", "PYTHONUTF8",
                     "NORMAL_VAR"):
            self.assertIn(keep, clean)

    def test_l2_opendss_rechecks_expected_install_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = {
                "source": dict(bus="S", kv=10, pu=1, hz=50, r1=.01, x1=.2, r0=.04, x0=.5),
                "lines": [dict(id="L1", **{"from": "S", "to": "B"}, km=2, r1=.2, x1=.3,
                               r0=.5, x0=.9, c1=10, c0=5)],
                "loads": [dict(id="D1", bus="B", kv=10, kw=150, kvar=40)],
            }
            current = dict(clsid="CLSID-A",
                           runtime=dict(path=str(root / "dss.dll"), sha256="a" * 64))
            with patch.object(bridges, "_dss_available"), \
                 patch.object(bridges, "_dss_installation", return_value=current), \
                 patch.object(bridges.subprocess, "run") as launch:
                for approval, pattern in (
                    ({"clsid": "CLSID-B"}, "CLSID"),
                    ({"runtime": {"path": str(root / "other.dll")}}, "路径"),
                    ({"runtime": {"sha256": "b" * 64}}, "摘要"),
                ):
                    with self.subTest(pattern=pattern), self.assertRaisesRegex(Problem, pattern):
                        bridges._opendss(model, root, root / "out", 10, expected_install=approval)
                launch.assert_not_called()
            self.assertFalse((root / "out" / "submitted.json").exists())

            inp = root / "feeder.json"
            inp.write_text('{"source": {}}', encoding="ascii")
            dest = root / "runout"
            dest.mkdir()
            with patch.object(bridges, "_opendss", return_value={"source": "EPRI OpenDSS COM"}) as opendss:
                bridges.run("opendss", inp, dest, {}, approval={"installation": {"clsid": "CLSID-A"}})
            self.assertEqual(opendss.call_args.kwargs, {"expected_install": {"clsid": "CLSID-A"}})


if __name__ == "__main__":
    unittest.main()
