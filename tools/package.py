"""Build the public distribution from clean, tracked Git blobs without executing the skill."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = "skills/psasp-powerflow/"
VERSION_PATH = SKILL + "scripts/pfkit/__init__.py"
# Keep the published surface small. Review new asset formats before adding them here.
PUBLIC = re.compile(
    r"(?:CHANGELOG\.md|CONTRIBUTORS\.md|README(?:[-.][\w-]+)?\.md|THIRD_PARTY_NOTICES\.md|01-install\.(?:cmd|sh)|02-test\.cmd|03-collect\.cmd|04-update\.(?:cmd|sh)|tools/bootstrap\.ps1|LICENSE|\.gitattributes|\.gitignore|"
    r"requirements(?:-[\w-]+)?\.txt|(?:install|selfcheck)\.py|"
    r"\.github/workflows/[\w-]+\.ya?ml|docs/[\w-]+\.md|"
    r"docs/media/(?:ieee14-(?:vl4|s1-s3)|grid5-psasp-matrix|ieee30-s6-psasp)\.(?:json|svg)|tests/test_[\w]+\.py|tools/[\w-]+\.py|"
    r"skills/psasp-powerflow/(?:SKILL\.md|agents/openai\.yaml|references/[\w-]+\.md|"
    r"scripts/capture\.ps1|scripts/(?:pfkit/(?:[a-z_]+/)?)?[\w-]+\.py|assets/(?:icon\.svg|native-profile\.json|"
    r"psasp-741-schema\.json|options/(?:audit(?:-csv)?|prepare|menu|reference|grid(?:-mutual-3w)?-(?:example|pass)|sc-mapping)\.json)))", re.ASCII)
PRIVATE = re.compile(
    rb"(?:-----BEGIN (?:OPENSSH |RSA |EC |DSA |ENCRYPTED )?PRIVATE KEY-----|"
    rb"gh[pousr]_[A-Za-z0-9]{32,}|github_pat_[A-Za-z0-9_]{40,}|"
    rb"sk-[A-Za-z0-9_-]{24,}|AIza[0-9A-Za-z_-]{35}|AKIA[0-9A-Z]{16}|"
    rb"(?:/mnt/data|/workspace/scratch|/home/agent)/[^\s]+|"
    rb"[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9_.-]+[\\/])", re.IGNORECASE)
DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)


def git(*args):
    return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=ROOT)


def validate(name, body):
    if not PUBLIC.fullmatch(name) or any(
            piece in ("", ".", "..") or DEVICE.fullmatch(piece) for piece in name.split("/")):
        raise ValueError(f"Unreviewed release path: {name!r}")
    if len(body) > 8_000_000 or b"\0" in body or PRIVATE.search(body):
        raise ValueError(f"Unexpected binary, local data or sensitive material: {name}")
    body.decode("utf-8")


def sources():
    # Ignore untracked files, including outputs from earlier local builds.
    if git("status", "--porcelain=v1", "--untracked-files=no", "--ignore-submodules=none"):
        raise ValueError("Release requires a clean tracked working tree and index")
    entries = git("ls-files", "--stage", "-z").split(b"\0")
    files, seen = {}, set()
    for entry in entries:
        if not entry:
            continue
        head, raw_name = entry.split(b"\t", 1)
        mode, oid, stage = head.split()
        name = raw_name.decode("utf-8")
        if mode not in (b"100644", b"100755") or stage != b"0" or name.casefold() in seen:
            raise ValueError(f"Link, submodule, conflict or duplicate: {name!r}")
        seen.add(name.casefold())
        # Read Git's pristine bytes, independent of platform checkout line endings.
        body = git("cat-file", "blob", oid.decode("ascii"))
        validate(name, body)
        files[name] = (body, int(mode, 8))
    required = {VERSION_PATH, SKILL + "SKILL.md", SKILL + "scripts/pf.py",
                "README.md", "LICENSE", "selfcheck.py", "install.py", "tools/package.py",
                "requirements.txt", "requirements-powsybl.txt", "tools/clients.py", "tools/bootstrap.ps1",
                "01-install.cmd", "01-install.sh", "02-test.cmd", "03-collect.cmd", "04-update.cmd", "04-update.sh", "tools/auto_install.py",
                SKILL + "scripts/windows_test.py", SKILL + "scripts/collect_drawings.py",
                SKILL + "scripts/organize_scripts.py", SKILL + "scripts/pfkit/flowpair.py",
                SKILL + "scripts/pfkit/slg.py", SKILL + "scripts/pfkit/workspace_mgr.py",
                SKILL + "scripts/pfkit/reporting/powerflow_report.py"}
    if not required <= files.keys():
        raise ValueError(f"Required release paths missing: {sorted(required - files.keys())}")
    return files


def build(files, output):
    versions = re.findall(rb'(?m)^VERSION\s*=\s*["\x27](\d+\.\d+\.\d+)["\x27][ \t]*\r?$',
                          files[VERSION_PATH][0])
    if len(versions) != 1:
        raise ValueError("Expected one literal major.minor.patch VERSION")
    stem = "psasp-powerflow-skill-v" + versions[0].decode("ascii")
    output.mkdir(parents=True, exist_ok=True)
    target, checksum = output / (stem + ".zip"), output / "SHA256SUMS.txt"
    if target.is_symlink() or checksum.is_symlink():
        raise ValueError("Refusing linked output files")
    names = sorted(files)
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        archive = Path(scratch) / target.name
        # Stored entries give byte-identical output across zlib and OS versions.
        with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_STORED) as z:
            for name in names:
                body, mode = files[name]
                validate(name, body)
                info = zipfile.ZipInfo(stem + "/" + name, (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = mode << 16
                z.writestr(info, body)
        with zipfile.ZipFile(archive) as z:
            if z.testzip() is not None or z.namelist() != [stem + "/" + name for name in names]:
                raise ValueError("Archive integrity or member paths failed validation")
            for name in names:
                if z.read(stem + "/" + name) != files[name][0]:
                    raise ValueError(f"Changed archive member: {name}")
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        sums = Path(scratch) / checksum.name
        sums.write_bytes(f"{digest}  {target.name}\n".encode("ascii"))
        os.replace(archive, target)
        os.replace(sums, checksum)
    return target, checksum


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist"))
    args = parser.parse_args()
    for path in build(sources(), args.output):
        print(path)


if __name__ == "__main__":
    main()
