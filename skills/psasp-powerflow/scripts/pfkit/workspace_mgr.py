"""Managed temporary script workspace, zero-leak client delivery packager and safe cleanup.

All helper scripts are staged under `<root>/_psasp_tmp/<label>/`.
Customer deliveries enforce a strict zero-leak gate blocking `.py`, bytecode,
logs, scratch/runs folders and local absolute user paths, and automatically
re-extract and verify every delivered model and native drawing inside an
isolated temporary directory before returning `delivery_verified=True`.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

from .common import _physical, _segment, check, digest, inside, workspace_root
from .scratch import child_environment

TMP_ROOT_NAME = "_psasp_tmp"

_BLOCKED_EXTS = frozenset({
    ".py", ".pyw", ".pyc", ".pyo", ".pyd", ".ipynb",
    ".ps1", ".bat", ".cmd", ".sh",
    ".log", ".tmp", ".bak", ".jsonl",
    ".env", ".pem", ".key",
})
_BLOCKED_DIRS = frozenset({
    "__pycache__", ".pytest_cache", ".ruff_cache", ".git", ".vscode", ".idea",
    TMP_ROOT_NAME.casefold(), "临时文件", "runs", "client-configs", "trash",
})
_BLOCKED_FILES = frozenset({
    "support.zip", "manifest.json", "error.json", "native-run.json",
    "request.json", "native-sc-run.json",
    "thumbs.db", ".ds_store", ".env",
})
_PRIVACY_RE = re.compile(
    rb"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\r\n\"'<>|\s][^\\/\r\n\"'<>|]{0,63}(?:[\\/]|(?=[\"'\s<>|]|$))|"
    rb"\\\\[^\\/\r\n\"'<>|\s]{1,64}[\\/]+Users[\\/]+[^\\/\r\n\"'<>|\s][^\\/\r\n\"'<>|]{0,63}(?:[\\/]|(?=[\"'\s<>|]|$))|"
    rb"(?:^|[\s\"'(=>])/(?:home|Users)/[^/\r\n\"'<>|\s]{1,64}/|"
    rb"-----BEGIN (?:OPENSSH |RSA |EC |DSA )?PRIVATE KEY-----|"
    rb"gh[pousr]_[A-Za-z0-9]{32,}|"
    rb"sk-[A-Za-z0-9_-]{24,}|"
    rb"AIza[0-9A-Za-z_-]{35}|"
    rb"AKIA[0-9A-Z]{16}",
    re.IGNORECASE,
)


def _check_project_root(root: Path) -> Path:
    base = workspace_root(root, create=False)
    check(not Path.home().resolve().is_relative_to(base), "请指定独立的项目工作区")
    return base


def _safe_label(label: str) -> str:
    check(isinstance(label, str) and label and all(ch.isalnum() or ch in "-_" for ch in label)
          and len(label) <= 48, "用途名仅允许文字、数字、短横线或下划线（≤48 字符）")
    return label


def _safe_script_name(name: str) -> str:
    check(isinstance(name, str) and name.isprintable() and "/" not in name and "\\" not in name
          and name.casefold().endswith(".py") and len(name) > 3, "仅接受单个 Python 脚本文件名")
    return unicodedata.normalize("NFKC", name).casefold()


def stage_script(root: str | Path, label: str, name: str, content: bytes) -> dict:
    """Save a temporary helper script strictly under `<root>/_psasp_tmp/<label>/`."""
    base = _check_project_root(Path(root))
    label = _safe_label(label)
    key = _safe_script_name(name)
    check(isinstance(content, bytes) and content.strip() and b"\0" not in content, "请提供 UTF-8 脚本内容")
    content.decode("utf-8-sig")
    tmp_root = inside(base, TMP_ROOT_NAME, existing=False)
    tmp_root.mkdir(exist_ok=True)
    folder = inside(base, f"{TMP_ROOT_NAME}/{label}", existing=False)
    folder.mkdir(exist_ok=True)
    check(not any(unicodedata.normalize("NFKC", p.name).casefold() == key for p in folder.iterdir()),
          f"临时目录已有同名脚本 {name}")
    path = inside(folder, name, existing=False)
    with path.open("xb") as stream:
        stream.write(content)
    checksum = hashlib.sha256(content).hexdigest()
    check(digest(path) == checksum, "脚本写入摘要不一致")
    return dict(directory=str(folder), file=str(path), relative=path.relative_to(base).as_posix(), sha256=checksum)


def run_staged_script(root: str | Path, label: str, name: str, args=(), *, timeout: int = 120) -> dict:
    """Run a staged script inside an isolated scratch working directory."""
    base = _check_project_root(Path(root))
    label = _safe_label(label)
    _safe_script_name(name)
    check(type(timeout) is int and 1 <= timeout <= 1800, "timeout 须为 1 至 1800 秒整数")
    arg_list = list(args)
    check(all(isinstance(a, str) and "\0" not in a for a in arg_list), "脚本参数必须为不含空字符的字符串")
    folder = inside(base, f"{TMP_ROOT_NAME}/{label}")
    path = inside(folder, name)
    checksum = digest(path)
    cleanup: dict = {}
    with child_environment(folder, report=cleanup) as env:
        env.update(PSASP_HELPER_WORKSPACE=str(base), PYTHONUTF8="1")
        try:
            proc = subprocess.run([sys.executable, "-E", "-s", "-B", "-X", "utf8", str(path), *arg_list],
                                  cwd=env["TEMP"], env=env, timeout=timeout,
                                  stdin=subprocess.DEVNULL, capture_output=True, check=False)
            ok = proc.returncode == 0
            out = dict(ok=ok, exit_code=proc.returncode,
                       stdout=proc.stdout.decode("utf-8", "replace"),
                       stderr=proc.stderr.decode("utf-8", "replace"))
        except subprocess.TimeoutExpired as exc:
            out = dict(ok=False, timed_out=True, exit_code=None,
                       stdout=(exc.stdout or b"").decode("utf-8", "replace"),
                       stderr=(exc.stderr or b"").decode("utf-8", "replace"))
    out["ok"] = bool(out["ok"] and cleanup.get("status") == "removed")
    out.update(file=str(path), sha256=checksum, cleanup=cleanup)
    return out


def _is_blocked_rel(rel_parts: tuple[str, ...], is_dir: bool) -> str | None:
    for part in rel_parts[:-1] if not is_dir else rel_parts:
        low = part.casefold()
        if low in _BLOCKED_DIRS or low.startswith("scratch-"):
            return f"禁止包含临时/内部目录：{part}"
    if not is_dir:
        name = rel_parts[-1]
        low = name.casefold()
        if low in _BLOCKED_FILES or low.startswith("~$") or low.startswith(".env."):
            return f"禁止交付内部记录或临时锁文件：{name}"
        if low == "sc.tmp":
            return None
        ext = Path(name).suffix.casefold()
        if ext in _BLOCKED_EXTS:
            return f"禁止交付中间脚本/缓存/日志文件：{name}"
    return None


_PRIVACY_MAX_BYTES = 64 * 1024 * 1024
# Container/executable magic: their bytes are binary payloads, not wide-character text.
_PRIVACY_BINARY_MAGIC = (
    b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", b"\x1f\x8b", b"7z\xbc\xaf\x27\x1c",
    b"Rar!", b"\x7fELF", b"\xd0\xcf\x11\xe0", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff",
    b"GIF87a", b"GIF89a", b"II*\x00", b"MM\x00*", b"SQLite format 3\x00",
    b"psasp70-",
)


_PDF_STRING_MAX = 2048
_PDF_HEX_MAX = 4096
_PDF_TEXT_TOTAL_MAX = 4 * 1024 * 1024
_PDF_STRING_SCAN_MAX = 65536
_PDF_HEX_SCAN_MAX = 65536
_PDF_ESCAPES = {
    0x6E: 0x0A, 0x72: 0x0D, 0x74: 0x09, 0x62: 0x08, 0x66: 0x0C,
    0x28: 0x28, 0x29: 0x29, 0x5C: 0x5C,
}
_PDF_HEX_DIGITS = b"0123456789abcdefABCDEF"
_PDF_WHITESPACE = b"\x00\t\n\x0c\r "
_PDF_RECOVER_DEPTH = 8


def _pdf_decode_chunk(raw: bytes) -> bytes:
    """FE FF 引导的按 UTF-16BE 解为 UTF-8，其余字节原样返回供正则扫描。"""
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="ignore").encode("utf-8", errors="ignore")
    return raw


def _pdf_hex_string(data: bytes, start: int, end: int):
    """从 `start`（`<` 之后）解析 hex 串，返回 `(chunk, next)`。

    合法 hex 串只含十六进制数字与 PDF 空白并以 `>` 结束；遇到其他字节或到 `end`
    仍未闭合时视为游离的 `<`，返回 `(None, start)` 供调用方重同步，避免吞掉后续合法串。
    """
    i = start
    digits = bytearray()
    scanned = 0
    while i < end and scanned < _PDF_HEX_SCAN_MAX:
        b = data[i]
        if b == 0x3E:  # '>'
            i += 1
            if not digits:
                return b"", i
            if len(digits) % 2:
                digits.append(0x30)
            return _pdf_decode_chunk(bytes.fromhex(digits.decode("ascii"))), i
        if b in _PDF_HEX_DIGITS:
            if len(digits) < _PDF_HEX_MAX:
                digits.append(b)
        elif b not in _PDF_WHITESPACE:
            return None, start
        i += 1
        scanned += 1
    return None, start


def _pdf_literal_string(data: bytes, start: int, end: int):
    """从 `start`（`(` 之后）解析 literal 串，返回 `(buf, next, closed)`。"""
    i = start
    buf = bytearray()
    depth = 1
    scanned = 0
    closed = False
    while i < end and scanned < _PDF_STRING_SCAN_MAX:
        b = data[i]
        if b == 0x5C:  # backslash escape
            i += 1
            scanned += 1
            if i >= end:
                break
            e = data[i]
            if e == 0x0D:  # line continuation \CR[LF]
                i += 2 if i + 1 < end and data[i + 1] == 0x0A else 1
                scanned += 2
                continue
            if e == 0x0A:  # line continuation \LF
                i += 1
                scanned += 1
                continue
            if 0x30 <= e <= 0x37:  # octal \ddd, 1-3 digits
                val = 0
                count = 0
                while i < end and count < 3 and 0x30 <= data[i] <= 0x37:
                    val = (val << 3) | (data[i] - 0x30)
                    i += 1
                    count += 1
                    scanned += 1
                if len(buf) < _PDF_STRING_MAX:
                    buf.append(val & 0xFF)
                continue
            i += 1
            scanned += 1
            if len(buf) < _PDF_STRING_MAX:
                buf.append(_PDF_ESCAPES.get(e, e))
            continue
        if b == 0x28:  # nested '('
            depth += 1
        elif b == 0x29:  # ')'
            depth -= 1
            if depth == 0:
                i += 1
                closed = True
                break
        if len(buf) < _PDF_STRING_MAX:
            buf.append(b)
        i += 1
        scanned += 1
    return buf, i, closed


def _pdf_recover_span(data: bytes, start: int, end: int, emit, depth: int = 0) -> None:
    """在未闭合 literal 吞掉的区间 [start, end) 内补扫成对的 literal 与 hex 串。

    区间来自一次到上限仍未闭合的 literal 扫描，各次调用的区间互不重叠；嵌套未闭合的
    literal 最多再下钻 `_PDF_RECOVER_DEPTH` 层，因此整体仍是线性扫描、无回溯。
    """
    pos = start
    while pos < end:
        p_lit = data.find(b"(", pos, end)
        p_hex = data.find(b"<", pos, end)
        if p_lit < 0 and p_hex < 0:
            return
        if p_lit < 0 or (0 <= p_hex < p_lit):
            if p_hex + 1 < end and data[p_hex + 1] == 0x3C:  # '<<' dictionary start
                pos = p_hex + 2
                continue
            chunk, nxt = _pdf_hex_string(data, p_hex + 1, end)
            if chunk is None:
                pos = p_hex + 1
            else:
                emit(chunk)
                pos = max(nxt, p_hex + 1)
            continue
        buf, nxt, closed = _pdf_literal_string(data, p_lit + 1, end)
        if closed:
            emit(_pdf_decode_chunk(bytes(buf)))
        elif depth < _PDF_RECOVER_DEPTH:
            _pdf_recover_span(data, p_lit + 1, nxt, emit, depth + 1)
        pos = max(nxt, p_lit + 1)


def _pdf_text_strings(data: bytes) -> bytes:
    """定向提取 PDF literal `(...)` 与 hex `<...>` 字符串并完整反转义。

    literal 串支持 `\\n \\r \\t \\b \\f \\( \\) \\\\`、行继续符、1-3 位八进制 `\\ddd`
    与其余 `\\x` 取字符本身；hex 串只含十六进制数字与空白、奇数位补 0；两者解码后若以
    FE FF 开头按 UTF-16BE 转 UTF-8。单串与总量设上限，避免异常文件放大内存。

    遇到畸形的游离 `<`（hex 串内出现非十六进制非空白字符，或到窗口上限仍未闭合）会从
    `<` 之后重同步；未闭合的 `(` 到窗口上限仍未闭合时，会在其吞掉的窗口内补扫成对的
    literal 与 hex 串后再继续，因此前面单个未闭合 `<` 或 `(` 不会让后续合法串被丢掉，
    整体仍是线性扫描，不回溯。

    只做静态字节解析，**不解压 FlateDecode 等压缩流**，压缩流内部文本不在扫描范围；
    未压缩的元数据串与内容流里的文本仍会被提取。
    """
    chunks: list[bytes] = []
    total = 0
    n = len(data)
    i = 0

    def emit(chunk: bytes) -> None:
        nonlocal total
        if chunk and total < _PDF_TEXT_TOTAL_MAX:
            chunks.append(chunk)
            total += len(chunk)

    while i < n and total < _PDF_TEXT_TOTAL_MAX:
        p_lit = data.find(b"(", i)
        p_hex = data.find(b"<", i)
        if p_lit < 0 and p_hex < 0:
            break
        if p_lit < 0 or (0 <= p_hex < p_lit):
            if p_hex + 1 < n and data[p_hex + 1] == 0x3C:  # '<<' dictionary start
                i = p_hex + 2
                continue
            chunk, nxt = _pdf_hex_string(data, p_hex + 1, n)
            if chunk is None:
                i = p_hex + 1
            else:
                emit(chunk)
                i = max(nxt, p_hex + 1)
            continue
        buf, nxt, closed = _pdf_literal_string(data, p_lit + 1, n)
        if buf:
            emit(_pdf_decode_chunk(bytes(buf)))
        if closed:
            i = max(nxt, p_lit + 1)
            continue
        _pdf_recover_span(data, p_lit + 1, nxt, emit)
        i = max(nxt, p_lit + 1)
    return b"\n".join(chunks)


def _privacy_views(data: bytes):
    """依次产出原始字节与 UTF-16 归一化视图，确保隐私正则不漏检宽字符编码。

    无 BOM 的 UTF-16 文本可能以不含 NUL 的中文字符开头，仅在头部采样会漏掉
    位于 4 KB 之后的 ASCII 本机路径，因此只要出现 NUL 就按两种字节序全文解码。
    PDF 仅定向提取 literal `(...)` 与 hex `<...>` 字符串并反转义（含 FE FF 引导的 UTF-16BE），
    不解压 FlateDecode 等压缩流，压缩流内文本不在扫描范围。
    """
    yield data
    if data.startswith(_PRIVACY_BINARY_MAGIC):
        return
    if data.startswith(b"%PDF-"):
        pdf_text = _pdf_text_strings(data)
        if pdf_text:
            yield pdf_text
        return
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        # A trailing lone surrogate or odd byte must not skip privacy scanning.
        yield data.decode("utf-16", errors="ignore").encode("utf-8", errors="ignore")
        return
    if b"\x00" not in data or len(data) < 4:
        return
    sample = data[:min(len(data), 4096)]
    odd_nul = sample[1::2].count(0)
    even_nul = sample[0::2].count(0)
    half = max(1, len(sample) // 2)
    order = ("utf-16-le", "utf-16-be")
    if len(data) % 2 == 0 and (odd_nul > half * 0.4 or even_nul > half * 0.4):
        order = ("utf-16-le", "utf-16-be") if odd_nul >= even_nul else ("utf-16-be", "utf-16-le")
    previous = None
    for enc in order:
        try:
            view = data.decode(enc, errors="ignore").encode("utf-8", errors="ignore")
        except UnicodeError:
            continue
        # Compare digests so the previous full decoded view is released before the next one is built.
        mark = hashlib.sha256(view).digest()
        if mark != previous:
            yield view
        previous = mark
        del view


def _decode_for_privacy(data: bytes) -> list[bytes]:
    return list(_privacy_views(data))


def _check_privacy_bytes(data: bytes, label: str) -> None:
    for blob in _privacy_views(data):
        check(not _PRIVACY_RE.search(blob),
              f"文件 {label} 包含本机隐私路径或凭据痕迹，已拦截")
        del blob


def _privacy_check(path: Path) -> None:
    ext = path.suffix.casefold()
    size = path.stat().st_size
    # Scan OOXML archives (.docx/.xlsx) internally for leaked host paths, secrets, or macros/scripts.
    if ext in {".docx", ".xlsx"}:
        check(size <= _PRIVACY_MAX_BYTES,
              f"交付文档 {path.name} 超过 64 MB 隐私审查上限，已拦截")
        try:
            with zipfile.ZipFile(path, "r") as zf:
                scanned = 0
                for info in zf.infolist():
                    name_low = info.filename.casefold()
                    member_ext = Path(name_low).suffix
                    check(not name_low.endswith("vbaproject.bin"),
                          f"交付文档 {path.name} 含宏文件 {info.filename}，已拦截")
                    check(member_ext not in _BLOCKED_EXTS,
                          f"交付文档 {path.name} 内嵌禁用文件 {info.filename}，已拦截")
                    if not (name_low.endswith(".xml") or name_low.endswith(".rels")):
                        continue
                    remain = _PRIVACY_MAX_BYTES - scanned
                    with zf.open(info, "r") as member:
                        data = member.read(remain + 1)
                    check(len(data) <= remain,
                          f"交付文档 {path.name} 解压体积超过 64 MB 审查上限，已拦截")
                    scanned += len(data)
                    _check_privacy_bytes(data, f"{path.name}（{info.filename}）")
        except zipfile.BadZipFile:
            check(False, f"交付文档 ZIP 结构损坏：{path.name}")
        return
    # Scan PDFs for plaintext host paths or credentials instead of silently skipping.
    if ext == ".pdf":
        check(size <= _PRIVACY_MAX_BYTES,
              f"交付 PDF {path.name} 超过 64 MB 隐私审查上限，已拦截")
        _check_privacy_bytes(path.read_bytes(), path.name)
        return
    # Skip binary image/vector formats; text/SVG/cards are scanned directly.
    if ext in {".png", ".bmp", ".jpg", ".jpeg", ".tif", ".tiff", ".emf", ".wmf"}:
        return
    check(size <= _PRIVACY_MAX_BYTES,
          f"交付文件 {path.name} 超过 64 MB 隐私审查上限，已拦截")
    _check_privacy_bytes(path.read_bytes(), path.name)


def _has_dc(lf_dir: Path) -> bool:
    """含直流卡（LF.L4/NL4/NP4/LP4）的作业按交直流规则复验。"""
    names = {p.name.upper() for p in lf_dir.iterdir() if p.is_file() and p.stat().st_size > 0}
    return bool(names & {"LF.L4", "LF.NL4", "LF.NP4", "LF.LP4"})


def _collect_source_entries(root: Path, project_dir: str | None, drawings: list[str], reports: list[str]) -> list[tuple[Path, str]]:
    entries: list[tuple[Path, str]] = []
    if project_dir:
        from . import native
        proj = inside(root, project_dir)
        check(proj.is_dir(), "project_dir 必须是工作区内的目录")
        proj_rel = proj.relative_to(root)
        if proj_rel.parts:
            proj_reason = _is_blocked_rel(proj_rel.parts, True)
            check(proj_reason is None, f"待交付工程目录本身被禁止交付：{proj_rel.as_posix()}（{proj_reason}）")
        proj_name = proj.name
        lf_dirs: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(proj, topdown=True, followlinks=False):
            cur = Path(dirpath)
            dirnames.sort()
            filenames.sort()
            for dname in dirnames:
                sub = cur / dname
                rel = sub.relative_to(proj)
                st = _physical(sub)
                check(st is not None and stat.S_ISDIR(st.st_mode), f"拒绝目录符号链接或重解析点：{rel.as_posix()}")
                reason = _is_blocked_rel(rel.parts, True)
                check(reason is None, f"待交付工程含禁用目录：{rel.as_posix()}（{reason}）")
            upper_files = {f.upper() for f in filenames}
            if {"LF.L1", "LF.LP1"} <= upper_files:
                lf_dirs.append(cur)
            for fname in filenames:
                item = cur / fname
                rel = item.relative_to(proj)
                st = _physical(item)
                check(st is not None and stat.S_ISREG(st.st_mode), f"拒绝符号链接或特殊文件：{rel.as_posix()}")
                reason = _is_blocked_rel(rel.parts, False)
                check(reason is None, f"待交付工程未通过洁净审查：{rel.as_posix()}（{reason}）")
                _privacy_check(item)
                entries.append((item, f"01_PSASP可编辑模型/{proj_name}/{rel.as_posix()}"))
        for lf_dir in sorted(lf_dirs):
            src_state = native.inspect_temp(lf_dir, max_age_hours=87600, allow_dc=_has_dc(lf_dir))
            check(not src_state["issues"],
                  f"待交付工程潮流结果卡片校验未通过：{lf_dir.relative_to(proj).as_posix()}（{'；'.join(src_state['issues'])}）")

    for d_rel in drawings:
        src = inside(root, d_rel)
        check(src.is_file(), f"图纸文件不存在：{d_rel}")
        reason = _is_blocked_rel((src.name,), False)
        check(reason is None, f"图纸未通过审查：{d_rel}（{reason}）")
        check(src.suffix.casefold() in {".emf", ".bmp", ".png", ".pdf", ".dxf", ".svg", ".jpg", ".jpeg", ".tif", ".tiff"},
              f"不支持的图纸格式：{src.name}")
        _privacy_check(src)
        entries.append((src, f"02_原生导出图纸/{src.name}"))

    for r_rel in reports:
        src = inside(root, r_rel)
        check(src.is_file(), f"报告文件不存在：{r_rel}")
        reason = _is_blocked_rel((src.name,), False)
        check(reason is None, f"报告未通过审查：{r_rel}（{reason}）")
        check(src.suffix.casefold() in {".docx", ".xlsx", ".pdf", ".csv", ".txt", ".tex"},
              f"不支持的交付报告格式：{src.name}")
        _privacy_check(src)
        entries.append((src, f"03_计算结果与分析报告/{src.name}"))

    check(entries, "交付清单为空，请至少指定 project_dir、drawings 或 reports 中的一项")
    # Ensure unique archive paths case-insensitively (protects Windows extraction).
    seen_arc: dict[str, str] = {}
    dups: list[str] = []
    for _, arc in entries:
        key = arc.casefold()
        if key in seen_arc:
            dups.append(arc)
        else:
            seen_arc[key] = arc
    check(not dups, f"交付包内存在重名文件：{', '.join(sorted(set(dups)))}")
    return entries


def _verify_extracted(extract_dir: Path, expected_hashes: dict[str, str]) -> dict:
    from . import deliver, native, slg
    checks: dict = dict(
        crc_ok=True, sha256_ok=True, models_checked=0, slg_checked=0,
        lf_dirs_checked=0, lf_dirs=[], drawings_checked=0, notes=[],
    )
    for arc_name, expected in expected_hashes.items():
        fp = extract_dir / arc_name
        check(fp.is_file() and digest(fp) == expected, f"解压核验失败：{arc_name}")

    # Verify PSASP projects (.psasp + optional .slg + solved LF card folders), case-insensitively.
    psasp_files: list[Path] = []
    slg_files: list[Path] = []
    lf_dirs: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(extract_dir, topdown=True, followlinks=False):
        cur = Path(dirpath)
        dirnames.sort()
        filenames.sort()
        upper_files = {f.upper() for f in filenames}
        if {"LF.L1", "LF.LP1"} <= upper_files:
            lf_dirs.append(cur)
        for fname in filenames:
            low = fname.casefold()
            if low.endswith(".psasp"):
                psasp_files.append(cur / fname)
            elif low.endswith(".slg"):
                slg_files.append(cur / fname)

    for psasp_file in psasp_files:
        text = psasp_file.read_text("gb18030", errors="replace")
        check("[Project]" in text, f"工程文件头异常：{psasp_file.name}")
        checks["models_checked"] += 1
        proj_root = psasp_file.parent
        db_dir = proj_root / "db"
        if db_dir.is_dir():
            myd_files = [p for p in db_dir.iterdir() if p.is_file() and p.suffix.casefold() == ".myd"]
            check(any(f.stat().st_size > 0 for f in myd_files), f"工程数据库为空：{proj_root.name}/db")

    for slg_file in slg_files:
        try:
            info = slg.inspect_slg(slg_file)
            check(info["roundtrip_exact"], f"SLG 结构异常：{slg_file.name}")
        except Exception as exc:
            raw_slg = slg_file.read_bytes()
            check(len(raw_slg) >= 24 and (b"SLG" in raw_slg[:32] or b"PSASP" in raw_slg[:64]),
                  f"SLG 文件校验失败：{slg_file.name}（{exc}）")
            checks["notes"].append(f"提示：{slg_file.name} 含未适配扩展结构，已通过头部魔数核验（{exc}）")
        checks["slg_checked"] += 1

    for lf_dir in lf_dirs:
        state = native.inspect_temp(lf_dir, max_age_hours=87600, allow_dc=_has_dc(lf_dir))
        rel_lf = lf_dir.relative_to(extract_dir).as_posix()
        # ZIP extraction resets file mtimes to extraction order (2-second precision),
        # so ignore only mtime-ordering notices on extracted archives while still
        # enforcing convergence, non-zero output and card-integrity checks.
        real_issues = [msg for msg in state["issues"] if "早于最近输入" not in msg]
        check(not real_issues,
              f"潮流结果卡片校验未通过：{rel_lf}（{'；'.join(real_issues)}）")
        checks["lf_dirs_checked"] += 1
        checks["lf_dirs"].append(dict(path=rel_lf, ok=True, warnings=len(state.get("warnings") or [])))

    # Verify native drawings (format signatures + non-empty)
    draw_root = extract_dir / "02_原生导出图纸"
    if draw_root.is_dir():
        pixel_hashes = {}
        for img in sorted(draw_root.iterdir()):
            if not img.is_file():
                continue
            blob = img.read_bytes()
            ext = img.suffix.casefold()
            if ext in {".emf", ".bmp", ".png", ".pdf", ".jpg", ".jpeg", ".tif", ".tiff", ".svg", ".wmf"}:
                deliver._check_content(ext, blob)
            if ext in {".bmp", ".png"}:
                ph = deliver._flow_pixels(blob, ext)
                if ph:
                    if ph in pixel_hashes:
                        checks["notes"].append(f"提示：图纸 {img.name} 与 {pixel_hashes[ph]} 像素完全相同")
                    pixel_hashes[ph] = img.name
            checks["drawings_checked"] += 1
    return checks


def package_delivery(root: str | Path, dest: Path, options: dict) -> dict:
    """Assemble a clean, zero-leak customer ZIP and re-verify it from a fresh extraction."""
    allowed = {"project_dir", "drawings", "reports", "archive_name"}
    check(isinstance(options, dict) and set(options) <= allowed, f"package_delivery 只接受 {sorted(allowed)}")
    base = _check_project_root(Path(root))
    project_dir = options.get("project_dir")
    drawings = options.get("drawings") or []
    reports = options.get("reports") or []
    check(isinstance(drawings, list) and all(isinstance(x, str) for x in drawings), "drawings 须为相对路径列表")
    check(isinstance(reports, list) and all(isinstance(x, str) for x in reports), "reports 须为相对路径列表")
    archive_name = str(options.get("archive_name") or "交付成果包.zip")
    check(archive_name.lower().endswith(".zip"), "archive_name 须为单个 .zip 文件名")
    _segment(archive_name)

    entries = _collect_source_entries(base, project_dir, drawings, reports)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    zip_path = inside(dest, archive_name, existing=False)
    check(zip_path.parent == dest.resolve() and not zip_path.exists(), f"目标交付包无效或已存在：{archive_name}")

    expected_hashes: dict[str, str] = {}
    try:
        with zipfile.ZipFile(zip_path, "x", compression=zipfile.ZIP_DEFLATED) as zf:
            for src, arc_name in entries:
                expected_hashes[arc_name] = digest(src)
                zf.write(src, arc_name)

        with zipfile.ZipFile(zip_path, "r") as zf:
            check(zf.testzip() is None, "交付 ZIP CRC 校验失败")
            check(len(zf.namelist()) == len(expected_hashes), "交付 ZIP 条目数量异常")
            with tempfile.TemporaryDirectory(prefix="verify-delivery-") as tmp:
                zf.extractall(tmp)
                checks = _verify_extracted(Path(tmp), expected_hashes)
    except Exception:
        zip_path.unlink(missing_ok=True)
        raise

    return dict(
        ok=True,
        delivery_verified=True,
        zero_python_verified=True,
        archive=zip_path.name,
        zip_sha256=digest(zip_path),
        bytes=zip_path.stat().st_size,
        file_count=len(expected_hashes),
        files=[archive_name],
        included=sorted(expected_hashes),
        checks=checks,
    )


def _remove_readonly(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _dir_size(path: Path) -> int:
    total = 0
    pending = [path]
    visited = 0
    while pending and visited < 50_000:
        cur = pending.pop()
        visited += 1
        try:
            st = cur.lstat()
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            continue
        if stat.S_ISDIR(st.st_mode):
            if os.path.ismount(cur) and cur != path:
                continue
            try:
                pending.extend(cur.iterdir())
            except OSError:
                continue
        elif stat.S_ISREG(st.st_mode):
            total += st.st_size
    return total


def _verify_clean_subtree(path: Path, root_dev: int) -> None:
    pending = [path]
    while pending:
        cur = pending.pop()
        st = _physical(cur)
        check(st is not None, f"子树包含链接或不可达路径：{cur.name}")
        if stat.S_ISDIR(st.st_mode):
            check(st.st_dev == root_dev and not os.path.ismount(cur), f"拒绝跨挂载点清理：{cur.name}")
            pending.extend(cur.iterdir())


def cleanup_workspace(root: str | Path, *, dry_run: bool = True, include_legacy_tmp: bool = False) -> dict:
    """Safely report or remove residual temporary folders and bytecode caches.

    Never touches original projects, `Temp/`, `native-temp/`, sealed `runs/`,
    or customer ZIP packages.
    """
    check(type(dry_run) is bool and type(include_legacy_tmp) is bool, "dry_run/include_legacy_tmp 须为布尔值")
    base = _check_project_root(Path(root))
    targets: list[tuple[Path, str, int]] = []
    skipped_links: list[str] = []

    protected_parents = {"temp", "native-temp", "db"}

    def _safe_candidate(p: Path, reason: str):
        try:
            st = p.lstat()
        except OSError:
            return
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            skipped_links.append(p.relative_to(base).as_posix())
            return
        size = _dir_size(p) if stat.S_ISDIR(st.st_mode) else st.st_size
        targets.append((p, reason, size))

    # 1. Managed temporary directory `_psasp_tmp`
    managed = base / TMP_ROOT_NAME
    if managed.exists():
        _safe_candidate(managed, "托管临时脚本目录")

    # 2. Optional legacy `临时文件` directory
    if include_legacy_tmp:
        legacy = base / "临时文件"
        if legacy.exists():
            _safe_candidate(legacy, "旧版临时文件目录")

    # 3. Bytecode caches (recursive outside protected/managed folders) & orphan empty scratch-* directories
    skip_walk_top = protected_parents | {"runs", TMP_ROOT_NAME.casefold()}
    if include_legacy_tmp:
        skip_walk_top = skip_walk_top | {"临时文件"}
    def _lstat_non_link(p: Path):
        try:
            st = p.lstat()
        except OSError:
            return None, False
        is_link = stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)
        return st, is_link

    for item in list(base.iterdir()):
        low = item.name.casefold()
        if low in protected_parents or low == "runs":
            continue
        st_top, top_link = _lstat_non_link(item)
        if st_top is None:
            continue
        if top_link:
            skipped_links.append(item.relative_to(base).as_posix())
            continue
        if low == "__pycache__":
            _safe_candidate(item, "Python 字节码缓存")
        elif stat.S_ISREG(st_top.st_mode) and low.endswith(".pyc"):
            _safe_candidate(item, "Python 编译文件")
        elif stat.S_ISDIR(st_top.st_mode) and low.startswith("scratch-"):
            try:
                if not any(item.iterdir()):
                    _safe_candidate(item, "空临时目录")
            except OSError:
                pass
        elif stat.S_ISDIR(st_top.st_mode) and low not in skip_walk_top:
            for dp, dns, fns in os.walk(item, topdown=True, followlinks=False):
                cur = Path(dp)
                keep_dns = []
                for dn in dns:
                    sub = cur / dn
                    dlow = dn.casefold()
                    if dlow in protected_parents or dlow == "runs":
                        continue
                    st_sub, sub_link = _lstat_non_link(sub)
                    if st_sub is None or sub_link or not stat.S_ISDIR(st_sub.st_mode):
                        if sub_link:
                            skipped_links.append(sub.relative_to(base).as_posix())
                        continue
                    if dlow == "__pycache__":
                        _safe_candidate(sub, "子目录 Python 字节码缓存")
                    else:
                        keep_dns.append(dn)
                dns[:] = keep_dns
                for fn in fns:
                    if fn.casefold().endswith(".pyc"):
                        _safe_candidate(cur / fn, "子目录 Python 编译文件")

    removed = []
    retained = []
    bytes_freed = 0
    for path, reason, size in targets:
        rel = path.relative_to(base).as_posix()
        if dry_run:
            removed.append(dict(path=rel, reason=reason, bytes=size, action="would_remove"))
            continue
        try:
            st = _physical(path)
            check(st is not None and not os.path.ismount(path), "拒绝跨挂载点清理")
            if stat.S_ISDIR(st.st_mode):
                _verify_clean_subtree(path, st.st_dev)
                if sys.version_info >= (3, 12):
                    shutil.rmtree(path, onexc=_remove_readonly)
                else:
                    shutil.rmtree(path, onerror=_remove_readonly)
            else:
                try:
                    path.unlink()
                except PermissionError:
                    os.chmod(path, stat.S_IWRITE)
                    path.unlink()
            removed.append(dict(path=rel, reason=reason, bytes=size, action="removed"))
            bytes_freed += size
        except (OSError, ValueError, RuntimeError) as exc:
            retained.append(dict(path=rel, reason=str(exc)))

    root_py = sorted(p.name for p in base.iterdir() if p.is_file() and p.suffix.casefold() == ".py")
    is_clean = (not targets and not retained and not root_py) if dry_run else (
        not retained and not root_py and not (base / TMP_ROOT_NAME).exists()
    )
    return dict(
        ok=not retained,
        dry_run=dry_run,
        clean=is_clean,
        items=removed,
        retained=retained,
        skipped_links=skipped_links,
        bytes_planned=sum(x[2] for x in targets),
        bytes_freed=bytes_freed,
        root_stray_python_files=root_py,
    )
