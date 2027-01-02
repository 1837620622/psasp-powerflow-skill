"""Verify and install one PSASP Powerflow release. Standalone Python 3.11+."""
from __future__ import annotations

import argparse
from hashlib import sha256
from http.client import HTTPException
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler
from zipfile import BadZipFile, ZipFile, ZIP_STORED, ZIP_DEFLATED
from zlib import error as ZipDataError

VERSION = "2.8.11"
RELEASES = "https://github.com/1837620622/psasp-powerflow-skill/releases"
LATEST = "https://api.github.com/repos/1837620622/psasp-powerflow-skill/releases/latest"
MAX_ARCHIVE = 16_000_000
MAX_EXPANDED = 32_000_000
VERSION_FILE = "skills/psasp-powerflow/scripts/pfkit/__init__.py"
REQUIRED = {
    "01-install.cmd", "01-install.sh", "02-test.cmd", "03-collect.cmd",
    "04-update.cmd", "04-update.sh", "LICENSE",
    "install.py", "selfcheck.py", "tools/auto_install.py", "tools/bootstrap.ps1", "tools/clients.py",
    "requirements.txt", "requirements-powsybl.txt",
    "skills/psasp-powerflow/SKILL.md", "skills/psasp-powerflow/scripts/pf.py", VERSION_FILE,
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


class _GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require(req.full_url != LATEST, "拒绝将本仓库版本查询重定向到其他位置")
        parts = urlsplit(newurl)
        require(parts.scheme == "https" and parts.netloc in (
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"),
            "拒绝非官方发布地址的重定向")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url):
    return build_opener(_GitHubRedirect()).open(url, timeout=60)


def _ordinary(path, *, directory=False):
    mode = path.lstat()
    check_type = stat.S_ISDIR if directory else stat.S_ISREG
    require(check_type(mode.st_mode) and not getattr(mode, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT, f"拒绝链接、重解析点或特殊文件 {path}")


def _asset(source, name, limit, version, digests):
    if source is None:
        stream = _download(f"{RELEASES}/download/v{version}/{name}")
    else:
        path = source / name
        _ordinary(path)
        stream = path.open("rb")
    with stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit, f"发布文件为空或超出大小限制 {name}")
    if name in digests:
        require(sha256(data).hexdigest() == digests[name], f"GitHub 资产摘要不一致 {name}")
    return data


def _members(data, version=VERSION):
    """The release builder writes only regular files below one versioned root."""
    files, directories, sizes = {}, set(), 0
    with ZipFile(BytesIO(data)) as bundle:
        entries = bundle.infolist()
        require(1 <= len(entries) <= 1024, "ZIP 文件数量异常")
        for info in entries:
            path = info.orig_filename
            parts = path.split("/")
            require(path == info.filename and len(path) <= 220 and 2 <= len(parts) <= 16
                    and parts[0] == f"psasp-powerflow-skill-v{version}", "ZIP 目录与版本不符")
            for part in parts[1:]:
                require(re.fullmatch(r"[a-zA-Z0-9_.-]+", part) and not part.endswith(".")
                        and not re.fullmatch(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])",
                                             part.split(".")[0], re.I), "ZIP 含无效路径")
            file_type = stat.S_IFMT(info.external_attr >> 16)
            require(file_type in (0, stat.S_IFREG)
                    and not info.external_attr & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY)
                    and not info.flag_bits & 1 and info.compress_type in (ZIP_STORED, ZIP_DEFLATED),
                    "ZIP 只接受普通文件，拒绝链接、加密或不支持的压缩格式")
            sizes += info.file_size
            require(info.file_size <= 8_000_000 and sizes <= MAX_EXPANDED
                    and info.file_size <= max(1, info.compress_size) * 200, "ZIP 解压大小或压缩比异常")
            name = "/".join(parts[1:])
            require(name in {"LICENSE", ".gitattributes", ".gitignore"} or
                    Path(name).suffix in {".cmd", ".sh", ".py", ".ps1", ".txt", ".md",
                                          ".svg", ".json", ".yml", ".yaml"},
                    "拒绝发行源码格式以外的文件")
            key = name.casefold()
            require(key not in files and key not in directories, "ZIP 文件重复或与目录冲突")
            for i in range(2, len(parts)):
                parent = "/".join(parts[1:i]).casefold()
                require(parent not in files, "ZIP 文件与目录冲突")
                directories.add(parent)
            body = bundle.read(info)
            require(len(body) == info.file_size and b"\0" not in body, "ZIP 文件不完整或包含二进制内容")
            body.decode("utf-8")
            files[key] = (name, body)
    contents = dict(files.values())
    require(REQUIRED <= contents.keys(), "发布包缺少必需文件")
    versions = re.findall(r"""(?m)^VERSION\s*=\s*["']([^"']+)["']\s*$""",
                          contents[VERSION_FILE].decode("utf-8"))
    require(versions == [version], "发行包内部版本不一致")
    return contents


def verified_release(source, version=VERSION, digests=None):
    _version_key(version)
    archive = f"psasp-powerflow-skill-v{version}.zip"
    sums = _asset(source, "SHA256SUMS.txt", 4096, version, digests or {}).decode("ascii")
    expected = re.fullmatch(r"([a-fA-F0-9]{64})  " + re.escape(archive) + r"(?:\r?\n)?", sums)
    require(expected, "SHA256SUMS.txt 必须只含对应发行包的校验值")
    data = _asset(source, archive, MAX_ARCHIVE, version, digests or {})
    actual = sha256(data).hexdigest()
    require(actual == expected.group(1).lower(), "ZIP 的 SHA-256 不一致")
    result = _members(data, version)
    print(f"校验通过 {archive}  SHA-256 {actual}", flush=True)
    return result


def default_root():
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return base / "PSASP-Powerflow/releases"
    base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "psasp-powerflow/releases"


def _version_key(value):
    component = r"(?:0|[1-9][0-9]{0,8})"
    require(isinstance(value, str) and re.fullmatch(rf"{component}\.{component}\.{component}", value),
            "无法识别正式版本号")
    return tuple(map(int, value.split(".")))


def _unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "版本信息字段重复")
    return result


def local_state(*, updating=False):
    """An older copy of this installer must respect the latest local install record."""
    record = default_root().parent / "install-check.json"
    if not os.path.lexists(record):
        return VERSION, False
    _ordinary(record)
    require(record.stat().st_size <= 1_000_000, "本机安装记录异常")
    info = json.loads(record.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    require(isinstance(info, dict) and type(info.get("ok")) is bool
            and info.get("mode") in ("runtime-only", "installed"), "请核对本机 install-check.json")
    require(not updating or info["ok"], "上次安装尚未完成，请检查 install-check.json，用同版 01-install 修复后再更新")
    # Allow same-machine repair when a first install crashed before recording a version.
    recorded_ver = info.get("version")
    if not updating and not info["ok"] and recorded_ver is None:
        return VERSION, info["mode"] == "runtime-only"
    # A failed check with a recorded version does not prove that an older installation is safe to overwrite.
    version = max(VERSION, recorded_ver, key=_version_key)
    return version, info["mode"] == "runtime-only"


def latest_release():
    with _download(LATEST) as stream:
        data = stream.read(1_000_001)
    require(len(data) <= 1_000_000, "版本信息超出读取上限")
    release = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    require(isinstance(release, dict) and release.get("draft") is False
            and release.get("prerelease") is False, "未获得本仓库的正式发布信息")
    tag = release.get("tag_name")
    require(isinstance(tag, str) and tag.startswith("v"), "正式版标签缺失或格式无效")
    version = tag[1:]
    _version_key(version)
    require(release.get("html_url") == f"{RELEASES}/tag/{tag}", "正式版标签与来源不匹配")
    assets = release.get("assets")
    require(isinstance(assets, list) and len(assets) == 2, "正式版资产清单异常")
    required = {f"psasp-powerflow-skill-{tag}.zip", "SHA256SUMS.txt"}
    digests = {}
    for asset in assets:
        require(isinstance(asset, dict) and asset.get("state") == "uploaded", "正式版资产尚未就绪")
        name = asset.get("name")
        require(isinstance(name, str) and name in required and
                asset.get("browser_download_url") == f"{RELEASES}/download/{tag}/{name}",
                "正式版资产名称或来源不匹配")
        required.remove(name)
        digest = asset.get("digest")
        if digest is not None:
            require(isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest),
                    "正式版资产校验值格式无效")
            digests[name] = digest[7:]
    return version, digests


def _reuse(folder, files):
    pending = [folder]
    found = set()
    while pending:
        here = pending.pop()
        _ordinary(here, directory=True)
        for path in here.iterdir():
            name = path.relative_to(folder).as_posix()
            if path.is_dir():
                _ordinary(path, directory=True)
                require(any(k.startswith(name + "/") for k in files), f"已有目录含新增项目 {name}")
                pending.append(path)
            else:
                _ordinary(path)
                require(name in files and path.stat().st_nlink == 1
                        and path.stat().st_size == len(files[name]) and path.read_bytes() == files[name],
                        f"已有目录含新增或修改过的文件 {name}，请指定不同的 --install-dir")
                found.add(name)
    require(found == files.keys(), "已有目录不完整，请指定不同的 --install-dir")


def stage(root, files, version=VERSION):
    require(root.is_absolute() and root.parent != root and ".." not in root.parts
            and not str(root).startswith(("//", chr(92))), "请指定本地绝对安装目录")
    _version_key(version)
    folder = root / f"psasp-powerflow-skill-v{version}"
    work = Path(os.getenv("PSASP_WORKSPACE") or Path.home() / "PSASP-Work").expanduser()
    require(work.is_absolute() and not folder.resolve().is_relative_to(work.resolve())
            and not work.resolve().is_relative_to(folder.resolve()), "工作区和发行包目录不能重叠")
    for parent in (*reversed(root.parents), root):
        if os.path.lexists(parent):
            _ordinary(parent, directory=True)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.path.lexists(folder):
        _reuse(folder, files)
        return folder
    with TemporaryDirectory(dir=root) as tmp:
        unpacked = Path(tmp) / folder.name
        for name, data in files.items():
            path = unpacked / name
            path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
            with path.open("xb") as out:
                out.write(data)
        require(not os.path.lexists(folder), "目录正在被其他安装进程使用")
        unpacked.rename(folder)
    return folder


def install(folder, runtime_only=False):
    env = dict(os.environ, PSASP_NONINTERACTIVE="1", PSASP_REGISTER_MCP="0", PSASP_WITH_POWSYBL="0",
               PSASP_ALLOW_UI="0", PSASP_LIVE_TESTS="0", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
               PSASP_RUNTIME_ONLY="1" if runtime_only else "0", PYTHONIOENCODING="utf-8")
    for name in ("PYTHONPATH", "PYTHONHOME", "BASH_ENV", "ENV", "CDPATH"):
        env.pop(name, None)
    if os.name == "nt":
        cmd = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32/cmd.exe"
        args = [str(cmd), "/d", "/c", "01-install.cmd"]
    else:
        args = ["/bin/sh", "01-install.sh"]
    process = subprocess.run(args, cwd=folder, env=env, stdin=subprocess.DEVNULL, check=False)
    require(process.returncode == 0, f"安装程序退出码 {process.returncode}，请核对上方日志")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-dir", type=Path, help="从本地目录读取发行 ZIP 和 SHA256SUMS.txt")
    parser.add_argument("--install-dir", type=Path, help="发行包保存目录，内部按版本分开")
    parser.add_argument("--check-only", action="store_true", help="只校验，不解压到磁盘，不启动安装")
    parser.add_argument("--runtime-only", action="store_true", help="仅准备运行环境和自检，技能由 CC Switch 管理")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--update", action="store_true", help="检查本仓库正式版并只升级到更高版本")
    mode.add_argument("--check-update", action="store_true", help="只比较版本，不下载安装包")
    args = parser.parse_args(argv)
    try:
        version, digests = VERSION, {}
        if args.update or args.check_update:
            require(args.from_dir is None, "查询正式更新不能与 --from-dir 同用")
            current, _ = local_state(updating=True)
            version, digests = latest_release()
            print(f"本地版本下限 {current}，GitHub 正式版 {version}", flush=True)
            if _version_key(version) <= _version_key(current):
                print("没有更高的正式版本，保留现有安装。")
                return 0
            if args.check_update:
                print("有可用更新。未下载安装包。")
                return 0
        files = verified_release(args.from_dir, version, digests)
        if not args.check_only:
            current, runtime_only = local_state()
            require(_version_key(version) >= _version_key(current), f"检测到更高版本 {current}，拒绝降级")
            folder = stage(args.install_dir or default_root(), files, version)
            print(f"发行包保存位置 {folder}", flush=True)
            install(folder, args.runtime_only or runtime_only or os.getenv("PSASP_RUNTIME_ONLY") == "1")
            print(f"安装完成，版本 {version}。Windows 实机入口 {folder / '02-test.cmd'}")
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, HTTPException, BadZipFile, ZipDataError, EOFError) as exc:
        print(f"安装未完成。{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
