"""Strict decoding of PSASP text. Detection never rewrites the source bytes."""
from __future__ import annotations

import codecs
import re

from .common import Problem, check

_BOMS = ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16-le"),
         (codecs.BOM_UTF16_BE, "utf-16-be"))
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f\ufffd]")
_ALLOWED = {"ascii", "utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be",
            "gbk", "gb18030"}


def _detect(blob, encoding):
    check(not blob.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)),
          "不支持 UTF-32，请核实文件编码")
    requested = None
    if encoding is not None:
        try:
            requested = codecs.lookup(encoding).name
        except (LookupError, TypeError) as exc:
            raise Problem("无法识别指定编码") from exc
        check(requested in _ALLOWED, "不支持指定的文本编码")
    for bom, name in _BOMS:
        if blob.startswith(bom):
            generic = "utf-8" if name == "utf-8-sig" else "utf-16"
            check(requested in (None, name, generic), "指定编码与文件 BOM 不一致")
            return name, bom
    if requested:
        check(requested != "utf-16", "无 BOM 时请指定 UTF-16 字节序")
        return ("utf-8" if requested == "utf-8-sig" else requested), b""
    if b"\0" in blob:
        # BOM-less UTF-16 records must show a strong byte-order signal from ASCII
        # delimiters and numeric columns. A few isolated NUL bytes prove nothing.
        part = blob[:65536]
        even, odd = part[::2].count(0), part[1::2].count(0)
        check(len(blob) % 2 == 0 and max(even, odd) >= max(3, len(part) // 8)
              and max(even, odd) >= 4 * min(even, odd), "含空字节，不能确认 UTF-16 字节序")
        return ("utf-16-le" if odd > even else "utf-16-be"), b""
    if blob.isascii():
        return "ascii", b""
    return None, b""


def decode(blob: bytes, encoding=None) -> tuple[str, str]:
    """Return text and the actual decoder. Preserve all original line separators."""
    selected, bom = _detect(blob, encoding)
    for name in ((selected,) if selected else ("utf-8", "gbk", "gb18030")):
        try:
            text = blob[len(bom):].decode("utf-8" if name == "utf-8-sig" else name)
        except UnicodeDecodeError:
            continue
        check(not _CONTROL.search(text) and not text.startswith("\ufeff"),
              "文本含控制符、替换字符或重复 BOM，拒绝继续解析")
        return text, name
    raise Problem(f"文本编码无效或字节截断，检查 {selected or 'UTF-8、GBK、GB18030、UTF-16'}")


def describe(blob: bytes, encoding=None) -> dict:
    return decode_with_info(blob, encoding)[1]


def decode_with_info(blob: bytes, encoding=None) -> tuple[str, dict]:
    """Record the chosen decoder and distinguish ambiguous, unmarked UTF-8."""
    text, name = decode(blob, encoding)
    ambiguous = False
    if name == "utf-8" and not encoding:
        try:
            ambiguous = blob.decode("gb18030") != text
        except UnicodeDecodeError:
            pass
    crlf = text.count("\r\n")
    styles = [label for label, n in (("CRLF", crlf), ("LF", text.count("\n") - crlf),
              ("CR", text.count("\r") - crlf)) if n]
    return text, dict(encoding=name, bom=any(blob.startswith(bom) for bom, _ in _BOMS),
                      newline="mixed" if len(styles) > 1 else next(iter(styles), "none"),
                      ambiguous=ambiguous)


def replace_number(blob, text, codec, start, old, new):
    """Splice an ASCII field in-place in the byte stream, without transcoding its neighbours."""
    bom = next((prefix for prefix, _ in _BOMS if blob.startswith(prefix)), b"")
    codec = "utf-8" if codec == "utf-8-sig" else codec
    check(old.isascii() and new.isascii() and text.startswith(old, start),
          "仅允许修改已确认的 ASCII 数值字段")
    try:
        check(bom + text.encode(codec) == blob, "编码无法无损往返，拒绝修改")
        offset = len(bom) + len(text[:start].encode(codec))
        target = old.encode(codec)
        check(blob.startswith(target, offset), "原始数值字节位置不一致")
        result = blob[:offset] + new.encode(codec) + blob[offset + len(target):]
    except UnicodeEncodeError as exc:
        raise Problem("文本无法按原编码安全回写") from exc
    check(decode(result)[0] == text[:start] + new + text[start + len(old):],
          "修改后编码判断或数据发生变化，已停止")
    return result
