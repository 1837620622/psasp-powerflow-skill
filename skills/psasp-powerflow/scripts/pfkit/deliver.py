"""Receive a fixed list of newly saved drawings. Never render or invoke a GUI."""
from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
import unicodedata
from xml.etree import ElementTree as ET

from .common import Problem, check, digest, save, table
from .route import _signature

_DRAWINGS = {".pdf", ".svg", ".emf", ".wmf", ".png", ".bmp", ".jpg", ".jpeg", ".tif", ".tiff"}
_LIMIT = 64_000_000
_TOTAL = 512_000_000
_SETTLE = .4
FLOW_PAIR_STEMS = frozenset({"最大负荷潮流分布图", "最小负荷潮流分布图"})


def _key(name):
    return unicodedata.normalize("NFKC", name).rstrip(" .").casefold()


def _physical(path):
    info = path.lstat()
    check(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024,
          "拒绝链接或重解析点")
    return info


def _parent(root, parent):
    current = root
    for part in parent.relative_to(root).parts:
        current = current / part
        check(stat.S_ISDIR(_physical(current).st_mode), "另存目录必须是实体目录")
    check(parent.resolve(strict=True) == parent, "另存目录不能经过链接")
    info = _physical(parent)
    return info.st_dev, info.st_ino


def _prepare(root, files, dest):
    check(isinstance(files, list) and 1 <= len(files) <= 100, "请列出 1 至 100 个新图纸路径")
    paths, parents, occupied, seen = {}, {}, {}, set()
    for name in files:
        check(isinstance(name, str) and name.isprintable(), "路径须为可打印的相对路径")
        parts = re.split(r"[/\\]", name)
        keys = tuple(map(_key, parts))
        check(keys[0] != "runs" and all(
            key and key not in (".", "..") and not re.search(r'[<>:"/\\|?*]', key)
            and part == part.rstrip(" .")
            and not re.fullmatch(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", key)
            for key, part in zip(keys, parts, strict=True)), "另存路径包含保留名称、非法字符或越界部分")
        check(keys not in seen, f"文件路径重复或近似同名 {name}")
        seen.add(keys)
        path = root.joinpath(*parts)
        check(not path.is_relative_to(dest) and path.suffix.lower() in _DRAWINGS,
              "请指定运行目录之外的正式导图文件")
        p = path.parent
        if p not in parents:
            check(p.is_dir(), "请先建立另存目录")
            parents[p] = _parent(root, p)
            occupied[p] = {_key(x.name) for x in p.iterdir()}
        check(keys[-1] not in occupied[p] and not os.path.lexists(path),
              f"已有同名或近似同名文件，不允许覆盖 {name}")
        paths[name] = path
    return paths, parents


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _check_content(ext, blob):
    _signature(ext, blob)
    if ext in (".jpg", ".jpeg"):
        check(blob.endswith(b"\xff\xd9"), "JPEG 未写完")
    if ext == ".bmp":
        check(len(blob) >= 26 and int.from_bytes(blob[2:6], "little") == len(blob),
              "BMP 文件长度不符")
    if ext == ".emf":
        check(len(blob) >= 88 and blob[:4] == b"\x01\x00\x00\x00"
              and blob[40:44] == b" EMF"
              and int.from_bytes(blob[48:52], "little") == len(blob)
              and int.from_bytes(blob[52:56], "little") >= 2,
              "EMF 文件长度、签名或记录头不符")
        left, top, right, bottom = (int.from_bytes(blob[o:o+4], "little", signed=True) for o in (8, 12, 16, 20))
        f_left, f_top, f_right, f_bottom = (int.from_bytes(blob[o:o+4], "little", signed=True) for o in (24, 28, 32, 36))
        check((right > left and bottom > top) or (f_right > f_left and f_bottom > f_top),
              "EMF 画布边界框无效")
    if ext == ".wmf":
        start = 22 if blob.startswith(b"\xd7\xcd\xc6\x9a") else 0
        words = int.from_bytes(blob[start+6:start+10], "little")
        check(words >= 12 and len(blob) == start + words * 2, "WMF 文件长度不符")
    if ext in (".tif", ".tiff"):
        order = "little" if blob[:2] == b"II" else "big"
        check(8 <= int.from_bytes(blob[4:8], order) <= len(blob) - 2, "TIFF 目录不完整")
    if ext in (".png", ".bmp", ".jpg", ".jpeg", ".tif", ".tiff"):
        _verify_raster(blob, ext)
    if ext == ".svg":
        _check_svg_for_raster(blob)


def _verify_raster(blob, ext):
    # Verify and decode the exported data, never save, resample or re-encode it.
    from io import BytesIO
    import warnings

    try:
        from PIL import Image
    except ImportError as exc:
        raise Problem("缺少 Pillow，无法验证原图，请重新运行安装器") from exc
    fmt = {".png": "PNG", ".bmp": "BMP", ".jpg": "JPEG", ".jpeg": "JPEG",
           ".tif": "TIFF", ".tiff": "TIFF"}[ext]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(blob), formats=[fmt]) as image:
                check(image.width * image.height <= 64_000_000,
                      "位图超过 6400 万像素，需单独核实")
                image.verify()
            with Image.open(BytesIO(blob), formats=[fmt]) as image:
                image.load()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise Problem(f"{fmt} 尺寸或像素数据无法验证") from exc


def _flow_pixels(blob, ext):
    """核对两工况位图或原生 EMF 的实际像素，避开文件头或元数据差异。"""
    from io import BytesIO
    import sys
    from PIL import Image

    if ext == ".emf":
        if sys.platform != "win32":
            return None
        blob, _ = render_emf_to_png(blob, dpi=150, trim_margin_px=0)
        ext = ".png"
    fmt = {".bmp": "BMP", ".png": "PNG"}.get(ext)
    if not fmt:
        return None
    with Image.open(BytesIO(blob), formats=[fmt]) as image:
        with image.convert("RGBA") as pixels:
            extrema = pixels.getextrema()
            check(extrema[3][1] > 0 and any(low != high for low, high in extrema), "潮流图为纯色空图")
            checksum = hashlib.sha256(f"{pixels.width}x{pixels.height}:".encode("ascii"))
            checksum.update(pixels.tobytes())
            return checksum.hexdigest()


def render_emf_to_png(emf_bytes: bytes, *, dpi: int = 300, trim_margin_px: int = 24) -> tuple[bytes, dict]:
    """Losslessly rasterize a native Windows EMF vector drawing via GDI+ at publication DPI.

    Never redraws, modifies, or synthesizes diagram primitives. Only renders the
    software-exported vector metafile onto a pure white background, optionally
    trimming pure-white outer borders while verifying exact non-white pixel conservation.
    One PNG is capped at 32,000,000 pixels: a larger rclFrame at the requested dpi is
    scaled down proportionally and the returned dpi is the effective value written to pHYs.
    """
    import ctypes
    from ctypes import wintypes as wt
    from io import BytesIO
    import struct
    import sys

    check(sys.platform == "win32", "原生 EMF 高清转 PNG 仅支持 Windows GDI+")
    check(dpi in (150, 300, 600), "dpi 仅支持 150、300 或 600")
    check(type(trim_margin_px) is int and 0 <= trim_margin_px <= 200, "trim_margin_px 须为 0 至 200 的整数")
    _check_content(".emf", emf_bytes)

    # Read rclBounds, rclFrame (0.01 mm), szlDevice and szlMillimeters from ENHMETAHEADER.
    bl, bt, br, bb = struct.unpack_from("<4i", emf_bytes, 8)
    fl, ft, fr, fb = struct.unpack_from("<4i", emf_bytes, 24)
    dev_cx, dev_cy = struct.unpack_from("<2i", emf_bytes, 72)
    mm_cx, mm_cy = struct.unpack_from("<2i", emf_bytes, 80)
    w_mm = (fr - fl) / 100.0
    h_mm = (fb - ft) / 100.0
    warnings_list: list[str] = []
    if w_mm <= 0 or h_mm <= 0:
        w_mm = max(10.0, (br - bl) * 25.4 / 96.0)
        h_mm = max(10.0, (bb - bt) * 25.4 / 96.0)
    elif dev_cx > 0 and dev_cy > 0 and mm_cx > 0 and mm_cy > 0:
        frame_px_w = w_mm * dev_cx / mm_cx
        frame_px_h = h_mm * dev_cy / mm_cy
        # Compare content span (br - bl, bb - bt) against rclFrame span rather than absolute
        # right/bottom coordinates, since GDI auto-frames start at a non-zero left/top offset.
        tol_w = max(4.0, frame_px_w * 0.02)
        tol_h = max(4.0, frame_px_h * 0.02)
        if (br - bl) > frame_px_w + tol_w or (bb - bt) > frame_px_h + tol_h:
            warnings_list.append("EMF 图形内容边界略大于 rclFrame，请在原软件适当留白后重新导出")
    px_w = max(64, int(round(w_mm / 25.4 * dpi)))
    px_h = max(64, int(round(h_mm / 25.4 * dpi)))
    # Clamp extreme canvases while preserving aspect ratio (<= 32 MP).
    max_pixels = 32_000_000
    eff_dpi = float(dpi)
    if px_w * px_h > max_pixels:
        scale = (max_pixels / (px_w * px_h)) ** 0.5
        px_w = max(64, int(px_w * scale))
        px_h = max(64, int(px_h * scale))
        eff_dpi = dpi * scale
        # Secondary guard for extreme aspect ratios where clamping one edge to 64 would exceed max_pixels.
        if px_w * px_h > max_pixels:
            check(max(px_w, px_h) / max(1, min(px_w, px_h)) <= 100.0,
                  "EMF 物理幅面长宽比异常（超过 100:1），拒绝光栅化")
            if px_w >= px_h:
                new_w = max(64, max_pixels // px_h)
                eff_dpi *= new_w / px_w
                px_w = new_w
            else:
                new_h = max(64, max_pixels // px_w)
                eff_dpi *= new_h / px_h
                px_h = new_h

    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    gdiplus = ctypes.WinDLL("gdiplus", use_last_error=True)

    gdi32.SetEnhMetaFileBits.argtypes = [wt.UINT, ctypes.c_void_p]
    gdi32.SetEnhMetaFileBits.restype = wt.HANDLE
    gdi32.DeleteEnhMetaFile.argtypes = [wt.HANDLE]
    gdi32.DeleteEnhMetaFile.restype = wt.BOOL

    class GdiplusStartupInput(ctypes.Structure):
        _fields_ = [("GdiplusVersion", wt.UINT), ("DebugEventCallback", ctypes.c_void_p),
                    ("SuppressBackgroundThread", wt.BOOL), ("SuppressExternalCodecs", wt.BOOL)]

    gdiplus.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(GdiplusStartupInput), ctypes.c_void_p]
    gdiplus.GdiplusStartup.restype = ctypes.c_int
    gdiplus.GdiplusShutdown.argtypes = [ctypes.c_size_t]
    gdiplus.GdiplusShutdown.restype = None
    gdiplus.GdipCreateBitmapFromScan0.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    ]
    gdiplus.GdipCreateBitmapFromScan0.restype = ctypes.c_int
    gdiplus.GdipGetImageGraphicsContext.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    gdiplus.GdipGetImageGraphicsContext.restype = ctypes.c_int
    gdiplus.GdipGraphicsClear.argtypes = [ctypes.c_void_p, wt.UINT]
    gdiplus.GdipGraphicsClear.restype = ctypes.c_int
    gdiplus.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    gdiplus.GdipSetSmoothingMode.restype = ctypes.c_int
    gdiplus.GdipSetTextRenderingHint.argtypes = [ctypes.c_void_p, ctypes.c_int]
    gdiplus.GdipSetTextRenderingHint.restype = ctypes.c_int
    gdiplus.GdipSetInterpolationMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    gdiplus.GdipSetInterpolationMode.restype = ctypes.c_int
    gdiplus.GdipCreateMetafileFromEmf.argtypes = [wt.HANDLE, wt.BOOL, ctypes.POINTER(ctypes.c_void_p)]
    gdiplus.GdipCreateMetafileFromEmf.restype = ctypes.c_int
    gdiplus.GdipDrawImageRectI.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    gdiplus.GdipDrawImageRectI.restype = ctypes.c_int
    gdiplus.GdipFlush.argtypes = [ctypes.c_void_p, ctypes.c_int]
    gdiplus.GdipFlush.restype = ctypes.c_int
    gdiplus.GdipDeleteGraphics.argtypes = [ctypes.c_void_p]
    gdiplus.GdipDeleteGraphics.restype = ctypes.c_int
    gdiplus.GdipDisposeImage.argtypes = [ctypes.c_void_p]
    gdiplus.GdipDisposeImage.restype = ctypes.c_int

    token = ctypes.c_size_t(0)
    si = GdiplusStartupInput(1, None, False, False)
    check(gdiplus.GdiplusStartup(ctypes.byref(token), ctypes.byref(si), None) == 0, "GDI+ 初始化失败")
    hemf = None
    gp_meta = ctypes.c_void_p()
    gp_bmp = ctypes.c_void_p()
    gp_gfx = ctypes.c_void_p()
    try:
        hemf = gdi32.SetEnhMetaFileBits(len(emf_bytes), emf_bytes)
        check(bool(hemf), "无法解析原生 EMF 元文件句柄")
        # 24-bit/32-bit PARGB bitmap backed by our buffer
        stride = px_w * 4
        buf = ctypes.create_string_buffer(stride * px_h)
        check(gdiplus.GdipCreateBitmapFromScan0(px_w, px_h, stride, 0x26200A, buf, ctypes.byref(gp_bmp)) == 0,
              "无法创建渲染位图")
        check(gdiplus.GdipGetImageGraphicsContext(gp_bmp, ctypes.byref(gp_gfx)) == 0, "无法创建 GDI+ 画布")
        # White background (0xFFFFFFFF), HighQuality smoothing and text rendering
        gdiplus.GdipGraphicsClear(gp_gfx, wt.UINT(0xFFFFFFFF))
        gdiplus.GdipSetSmoothingMode(gp_gfx, 4)
        gdiplus.GdipSetTextRenderingHint(gp_gfx, 4)
        gdiplus.GdipSetInterpolationMode(gp_gfx, 7)
        check(gdiplus.GdipCreateMetafileFromEmf(hemf, False, ctypes.byref(gp_meta)) == 0, "GDI+ 无法载入 EMF")
        check(gdiplus.GdipDrawImageRectI(gp_gfx, gp_meta, 0, 0, px_w, px_h) == 0, "GDI+ 渲染 EMF 失败")
        gdiplus.GdipFlush(gp_gfx, 1)

        from PIL import Image, ImageChops

        img = Image.frombuffer("RGB", (px_w, px_h), buf, "raw", "BGRX", 0, 1).copy()
        white = Image.new("RGB", img.size, (255, 255, 255))
        diff = ImageChops.difference(img, white)
        bbox = diff.getbbox()
        check(bbox is not None, "EMF 渲染后为空白图像，拒绝保存")
        trimmed = False
        if trim_margin_px > 0:
            nonwhite_before = (
                sum(1 for b in diff.tobytes() if b) if px_w * px_h <= 4_000_000 else None
            )
            l, t, r, b = bbox
            l = max(0, l - trim_margin_px)
            t = max(0, t - trim_margin_px)
            r = min(img.width, r + trim_margin_px)
            b = min(img.height, b + trim_margin_px)
            img = img.crop((l, t, r, b))
            trimmed = True
            if nonwhite_before is not None:
                diff_after = ImageChops.difference(img, Image.new("RGB", img.size, (255, 255, 255)))
                nonwhite_after = sum(1 for b in diff_after.tobytes() if b)
                check(nonwhite_after == nonwhite_before, "裁边校验失败：非白像素数量不守恒")

        out = BytesIO()
        img.save(out, format="PNG", dpi=(eff_dpi, eff_dpi), optimize=True)
        png_bytes = out.getvalue()
        info = dict(width=img.width, height=img.height, rendered_width=px_w, rendered_height=px_h,
                    dpi=round(eff_dpi, 2), trimmed=trimmed, trim_margin_px=trim_margin_px,
                    source_format="EMF", renderer="Windows.GDI+",
                    warnings=warnings_list,
                    sha256=hashlib.sha256(png_bytes).hexdigest())
        return png_bytes, info
    finally:
        if gp_gfx.value:
            gdiplus.GdipDeleteGraphics(gp_gfx)
        if gp_bmp.value:
            gdiplus.GdipDisposeImage(gp_bmp)
        if gp_meta.value:
            gdiplus.GdipDisposeImage(gp_meta)
        if hemf:
            gdi32.DeleteEnhMetaFile(hemf)
        gdiplus.GdiplusShutdown(token)


def _resolve_browser(cand: Path) -> Path | None:
    try:
        resolved = cand.resolve(strict=True)
        if resolved.is_file():
            return resolved
    except OSError:
        return None
    return None


def _find_headless_browser() -> Path | None:
    """Locate an installed local Chromium-family browser (Edge / Chrome / Chromium)."""
    override = os.getenv("PSASP_BROWSER_EXE", "").strip().strip('"')
    if override:
        resolved = _resolve_browser(Path(override))
        check(resolved is not None, "PSASP_BROWSER_EXE 未指向有效浏览器可执行文件")
        return resolved
    candidates: list[Path] = []
    if os.name == "nt":
        for env_key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            base = os.getenv(env_key)
            if not base:
                continue
            bp = Path(base)
            candidates.extend([
                bp / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                bp / "Google" / "Chrome" / "Application" / "chrome.exe",
                bp / "Chromium" / "Application" / "chrome.exe",
            ])
        for name in ("msedge.exe", "chrome.exe", "chromium.exe"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
    else:
        for name in ("chromium", "chromium-browser", "google-chrome", "microsoft-edge"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
    for cand in candidates:
        resolved = _resolve_browser(cand)
        if resolved is not None:
            return resolved
    return None


def _parse_svg_len(raw: str | None) -> float | None:
    if not raw:
        return None
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(px|pt|mm|cm|in)?\s*$", raw, re.I)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "px").lower()
    factor = {"px": 1.0, "pt": 96.0 / 72.0, "mm": 96.0 / 25.4, "cm": 96.0 / 2.54, "in": 96.0}[unit]
    return val * factor if val > 0 else None


def _svg_canvas_size(svg_bytes: bytes) -> tuple[int, int]:
    root = ET.fromstring(svg_bytes.decode("utf-8-sig"))
    w = _parse_svg_len(root.attrib.get("width"))
    h = _parse_svg_len(root.attrib.get("height"))
    vb = root.attrib.get("viewBox")
    if (w is None or h is None) and vb:
        parts = re.split(r"[\s,]+", vb.strip())
        if len(parts) == 4:
            try:
                vw, vh = float(parts[2]), float(parts[3])
                if vw > 0 and vh > 0:
                    w = w or vw
                    h = h or vh
            except ValueError:
                pass
    w = max(64.0, min(8000.0, float(w or 1200.0)))
    h = max(64.0, min(8000.0, float(h or 800.0)))
    return int(math.ceil(w)), int(math.ceil(h))


_STATIC_FOREIGN_TAGS = frozenset({
    "div", "span", "p", "br", "table", "thead", "tbody", "tr", "td", "th", "ul", "ol", "li", "b", "i", "small", "strong",
})
_FORBIDDEN_SVG_TAGS = frozenset({
    "script", "iframe", "object", "embed", "animate", "animatetransform", "set",
    "meta", "link", "base", "form", "input", "textarea", "button",
    "audio", "video", "source", "track", "frame", "frameset", "applet", "math", "portal",
})
_DANGEROUS_SVG_TEXT = re.compile(
    r"@import|url\(\s*['\"]?[^#\s'\"]|javascript:|file://|https?://|data:", re.I,
)


def _check_svg_for_raster(svg_bytes: bytes) -> None:
    """Validate SVG strictly for headless rasterization, permitting static text-only foreignObject (PowSyBl NAD)."""
    _signature(".svg", svg_bytes)
    check(not re.search(br"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet|@import|url\(\s*['\"]?[^#\s'\"]|javascript:", svg_bytes, re.I),
          "不接受外部样式、实体或活动脚本引用")
    for cdata in re.finditer(br"<!\[CDATA\[(.*?)\]\]>", svg_bytes, re.S):
        check(not re.search(rb"</(?:style|title|textarea|xmp|iframe|noembed|noframes|noscript|svg)\b|<script\b|<meta\b",
                            cdata.group(1), re.I),
              "SVG CDATA 包含不允许的闭合或活动标签")
    root = ET.fromstring(svg_bytes.decode("utf-8-sig"))
    check(root.tag.split("}")[-1].lower() == "svg", "不是合法的 SVG 根节点")
    for element in root.iter():
        tag = element.tag.split("}")[-1].lower()
        check(tag not in _FORBIDDEN_SVG_TAGS, "不接受活动 SVG 内容")
        if element.text:
            body_text = re.sub(r"/\*.*?\*/", "", element.text, flags=re.S) if tag == "style" else element.text
            check(not _DANGEROUS_SVG_TEXT.search(body_text), "SVG 文本包含不允许的外部或活动引用")
        if element.tail and _DANGEROUS_SVG_TEXT.search(element.tail):
            raise Problem("SVG 节点尾部包含不允许的外部或活动引用")
        if tag == "foreignobject":
            for child in element.iter():
                if child is element:
                    continue
                ctag = child.tag.split("}")[-1].lower()
                check(ctag in _STATIC_FOREIGN_TAGS, f"foreignObject 包含不允许的标签 {ctag}")
        for k, v in element.attrib.items():
            key = k.split("}")[-1].lower()
            check(not key.startswith("on")
                  and (key not in ("href", "src", "action", "formaction") or v.startswith("#"))
                  and not _DANGEROUS_SVG_TEXT.search(v),
                  "不接受活动 SVG 属性或外部引用")


# 仅用于只读 HTML 渲染壳，原生 SVG 文件字节不变：宋体 + Times New Roman、白底图例、支路读数白色描边。
# 字体栈保持宋体风格优先，末尾补 Linux 常见的 CJK 回退（Noto Serif CJK TC、Noto Sans CJK SC/KR、
# WenQuanYi Zen Hei），最后以 serif 兜底。
_FONT_STACK = (
    "'Times New Roman','SimSun','宋体','Songti SC','Noto Serif CJK SC','Noto Serif CJK TC',"
    "'Noto Sans CJK SC','Noto Sans CJK KR','WenQuanYi Zen Hei',serif"
)
_ACADEMIC_CSS = (
    f'svg text,svg foreignObject{{font-family:{_FONT_STACK} !important;}}'
    f'.nad-text-nodes{{font-family:{_FONT_STACK} !important;color:#0f172a !important;fill:#0f172a !important;}}'
    '.nad-label-box{background-color:rgba(255,255,255,0.96) !important;border:1.2px solid #94a3b8 !important;'
    'border-radius:6px !important;padding:8px 12px !important;line-height:1.36 !important;}'
    '.nad-edge-infos text,.nad-edge-label text{fill:#0f172a !important;stroke:#ffffff !important;'
    'stroke-width:11px !important;stroke-linejoin:round !important;paint-order:stroke !important;}'
    '.nad-text-edges{stroke:#64748b !important;stroke-width:2 !important;stroke-dasharray:5,5 !important;}'
    '.sld-label,.sld-bus-legend-info text{paint-order:stroke fill !important;stroke:#ffffff !important;'
    'stroke-width:4px !important;stroke-linejoin:round !important;fill:#0f172a !important;}'
    '.sld-feeder-info text{paint-order:stroke fill !important;stroke:#ffffff !important;'
    'stroke-width:3px !important;stroke-linejoin:round !important;}'
)


def render_svg_to_png(
    svg_bytes: bytes,
    *,
    dpi: int = 300,
    trim_margin_px: int = 28,
    timeout: int = 30,
) -> tuple[bytes, dict]:
    """Losslessly rasterize a verified native-exported SVG to publication-DPI white-background PNG
    using the host's headless Chromium-family browser (Edge / Chrome / Chromium).

    Never redraws, modifies, or synthesizes any vector primitive.
    One PNG is capped at 32,000,000 pixels: a larger canvas at the requested dpi is
    scaled down proportionally and the returned dpi is the effective value written to pHYs.
    """
    from io import BytesIO
    from PIL import Image, ImageChops

    check(dpi in (150, 300, 600), "dpi 仅支持 150、300 或 600")
    check(type(trim_margin_px) is int and 0 <= trim_margin_px <= 200, "trim_margin_px 须为 0 至 200 的整数")
    check(type(timeout) is int and 5 <= timeout <= 180, "timeout 须为 5 至 180 秒")
    _check_svg_for_raster(svg_bytes)

    browser = _find_headless_browser()
    check(browser is not None, "未检测到本机 Edge/Chrome/Chromium 无头浏览器，无法无损转存 SVG 为高清 PNG（可设置 PSASP_BROWSER_EXE）")

    win_w, win_h = _svg_canvas_size(svg_bytes)
    # Give wide CJK foreignObject legends generous white margin & overflow:visible
    # inside a read-only HTML shell (never mutating the original SVG file).
    pad_x = max(280, int(round(win_w * 0.30)))
    pad_y = max(140, int(round(win_h * 0.20)))
    canvas_w = win_w + pad_x * 2
    canvas_h = win_h + pad_y * 2
    scale = dpi / 96.0
    max_pixels = 32_000_000
    est_pixels = (canvas_w * scale) * (canvas_h * scale)
    eff_dpi = float(dpi)
    if est_pixels > max_pixels:
        shrink = (max_pixels / est_pixels) ** 0.5
        scale *= shrink
        eff_dpi *= shrink

    svg_markup = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", svg_bytes.decode("utf-8-sig"), count=1)
    html_text = (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; font-src 'none';\">"
        '<style>'
        'html,body{margin:0;padding:0;background:#ffffff;overflow:visible;}'
        f'body{{padding:{pad_y}px {pad_x}px;display:inline-block;}}'
        f'svg{{display:block;width:{win_w}px;height:{win_h}px;overflow:visible !important;}}'
        + _ACADEMIC_CSS +
        '</style></head><body>'
        + svg_markup
        + '</body></html>'
    )

    with tempfile.TemporaryDirectory(prefix="psasp-svg-", ignore_cleanup_errors=True) as tmp:
        tmp_dir = Path(tmp)
        html_file = tmp_dir / "diagram.html"
        png_file = tmp_dir / "rendered.png"
        profile_dir = tmp_dir / "profile"
        html_file.write_text(html_text, encoding="utf-8")
        cmd = [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--disable-extensions",
            "--disable-background-networking",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--run-all-compositor-stages-before-draw",
            "--default-background-color=ffffffff",
            f"--user-data-dir={profile_dir}",
            f"--force-device-scale-factor={scale:.4f}",
            f"--window-size={canvas_w},{canvas_h}",
            f"--screenshot={png_file}",
            html_file.as_uri(),
        ]
        if os.name != "nt":
            cmd.insert(2, "--no-sandbox")
        from .scratch import _sanitize_env
        browser_env = _sanitize_env(os.environ)
        browser_env.update(TEMP=str(tmp_dir), TMP=str(tmp_dir), TMPDIR=str(tmp_dir))
        try:
            proc = subprocess.run(cmd, env=browser_env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise Problem(f"无头浏览器渲染 SVG 超时（>{timeout}s）") from exc
        check(proc.returncode == 0 and png_file.is_file() and png_file.stat().st_size > 0,
              f"无头浏览器渲染 SVG 失败（exit={proc.returncode}）")
        raw_png = png_file.read_bytes()

    with Image.open(BytesIO(raw_png), formats=["PNG"]) as opened:
        img = opened.convert("RGB")
    rendered_w, rendered_h = img.size
    white = Image.new("RGB", img.size, (255, 255, 255))
    diff = ImageChops.difference(img, white)
    bbox = diff.getbbox()
    check(bbox is not None, "SVG 渲染后为空白图像，拒绝保存")
    trimmed = False
    if trim_margin_px > 0:
        nonwhite_before = (
            sum(1 for b in diff.tobytes() if b) if rendered_w * rendered_h <= 4_000_000 else None
        )
        left, top, right, bottom = bbox
        left = max(0, left - trim_margin_px)
        top = max(0, top - trim_margin_px)
        right = min(img.width, right + trim_margin_px)
        bottom = min(img.height, bottom + trim_margin_px)
        img = img.crop((left, top, right, bottom))
        trimmed = True
        if nonwhite_before is not None:
            diff_after = ImageChops.difference(img, Image.new("RGB", img.size, (255, 255, 255)))
            nonwhite_after = sum(1 for b in diff_after.tobytes() if b)
            check(nonwhite_after == nonwhite_before, "裁边校验失败：非白像素数量不守恒")

    out = BytesIO()
    img.save(out, format="PNG", dpi=(eff_dpi, eff_dpi), optimize=True)
    png_bytes = out.getvalue()
    info = dict(
        width=img.width,
        height=img.height,
        rendered_width=rendered_w,
        rendered_height=rendered_h,
        dpi=round(eff_dpi, 2),
        trimmed=trimmed,
        trim_margin_px=trim_margin_px,
        source_format="SVG",
        renderer=f"HeadlessBrowser:{browser.name}",
        sha256=hashlib.sha256(png_bytes).hexdigest(),
    )
    return png_bytes, info


def _read(path, stamp):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb") as stream:
        current = os.fstat(stream.fileno())
        # Windows lstat and CRT descriptor metadata may use different time
        # precision and volume IDs. Compare each source to its own snapshot.
        handle_stamp = _stamp(current)
        check(stat.S_ISREG(current.st_mode) and current.st_nlink == 1
              and current.st_size == stamp[2], "文件类型、链接数或长度发生变化")
        if os.name == "nt":
            with path.open("rb") as other:
                check(os.path.samestat(current, os.fstat(other.fileno()))
                      and _stamp(_physical(path)) == stamp, "打开时文件发生变化")
        else:
            check(handle_stamp == stamp, "打开时文件发生变化")
        blob = stream.read(current.st_size + 1)
        check(len(blob) == current.st_size and _stamp(os.fstat(stream.fileno())) == handle_stamp,
              "仍在写入")
    _check_content(path.suffix.lower(), blob)
    check(_stamp(_physical(path)) == stamp, "读取后文件又已变化")
    return blob


def collect(root: Path, dest: Path, options: dict) -> dict:
    """Collect independent files under one monotonic deadline, including partial receipts."""
    check(isinstance(options, dict) and options.keys() <= {"files", "timeout"},
          "批量收图只接受 files 和 timeout")
    timeout = options.get("timeout", 120)
    check(type(timeout) is int and 1 <= timeout <= 3600, "timeout 为 1 至 3600 的整数秒")
    check(stat.S_ISDIR(_physical(root).st_mode) and stat.S_ISDIR(_physical(dest).st_mode)
          and not any(dest.iterdir()), "收图需要独立的空目录")
    root, dest = root.resolve(), dest.resolve()
    start, started_ns = time.monotonic(), time.time_ns()
    paths, parents = _prepare(root, options.get("files"), dest)
    pair = len(paths) == 2 and {path.stem for path in paths.values()} == FLOW_PAIR_STEMS
    deadline = start + timeout
    store = dest / "exports"
    store.mkdir()
    states, invalid, reasons = {}, {}, {}
    done, duplicate, pixels, accepted_stamps, warnings = {}, {}, {}, {}, []
    total = 0
    while len(done) < len(paths) and time.monotonic() < deadline:
        for name, path in paths.items():
            if name in done or time.monotonic() >= deadline:
                continue
            try:
                check(_parent(root, path.parent) == parents[path.parent], "另存目录发生变化")
                st = _physical(path)
                check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "拒绝特殊文件或硬链接")
                check(st.st_mtime_ns >= started_ns - 2_000_000_000, "文件时间早于本次收图")
                check(0 < st.st_size <= _LIMIT and total + st.st_size <= _TOTAL,
                      "文件为空或超出大小上限")
                stamp, now = _stamp(st), time.monotonic()
                if invalid.get(name) == stamp:
                    continue
                if states.get(name, (None,))[0] != stamp:
                    states[name] = (stamp, now)
                    reasons[name] = "仍在等待写盘稳定"
                    continue
                if now - states[name][1] < _SETTLE:
                    continue
                matches = [p.name for p in path.parent.iterdir() if _key(p.name) == _key(path.name)]
                check(matches == [path.name], "出现近似同名或名称不完全匹配")
                try:
                    blob = _read(path, stamp)
                    pixel_hash = _flow_pixels(blob, path.suffix.lower()) if pair else None
                except (Problem, UnicodeError, ET.ParseError):
                    invalid[name] = stamp
                    raise
                check(_parent(root, path.parent) == parents[path.parent], "另存目录已更换")
            except FileNotFoundError:
                states.pop(name, None)
                reasons[name] = "尚未收到"
                continue
            except (Problem, UnicodeError, ET.ParseError) as exc:
                reasons[name] = str(exc) if isinstance(exc, Problem) else "文件编码或图形结构无效"
                # A paused write may finish later. Only inspect this same version once.
                states.pop(name, None)
                continue
            except OSError:
                states.pop(name, None)
                reasons[name] = "文件被占用或无法读取"
                continue
            if time.monotonic() >= deadline:
                break
            target = store / path.relative_to(root)
            directory = store
            _parent(dest, directory)
            for segment in path.parent.relative_to(root).parts:
                directory /= segment
                directory.mkdir(exist_ok=True)
                _parent(dest, directory)
            with target.open("xb") as stream:
                stream.write(blob)
            sha = hashlib.sha256(blob).hexdigest()
            check(digest(target) == sha, "导图副本回读摘要不符")
            total += len(blob)
            first = duplicate.get(sha)
            if first:
                warnings.append(f"{name} 与 {first} 的原始字节完全一致，请核实图层及工况")
            duplicate.setdefault(sha, name)
            if pair and pixel_hash:
                original = pixels.get(pixel_hash)
                if original and not first:
                    warnings.append(f"{name} 与 {original} 的解码像素完全一致，请核实工况")
                pixels.setdefault(pixel_hash, name)
                first = first or original
            done[name] = dict(requested=name, status="received",
                              file=target.relative_to(dest).as_posix(), bytes=len(blob),
                              mtime_ns=st.st_mtime_ns, sha256=sha, duplicate_of=first)
            if pair and pixel_hash:
                done[name]["pixel_sha256"] = pixel_hash
            accepted_stamps[name] = stamp
        if len(done) < len(paths):
            time.sleep(max(0, min(.1, deadline - time.monotonic())))
    missing = [name for name in paths if name not in done]
    records = [done.get(name, dict(requested=name, status="missing",
                                   reason=reasons.get(name, "尚未收到"))) for name in paths]
    table(dest / "index.csv", records)
    repeated = pair and any(row["duplicate_of"] for row in done.values())
    if repeated:
        warnings.append("最大、最小负荷图内容完全相同，请检查是否切换了作业并重新导出")
    changed = []
    if pair:
        for name, row in done.items():
            path = paths[name]
            try:
                check(_parent(root, path.parent) == parents[path.parent], "另存目录发生变化")
                check(_stamp(_physical(path)) == accepted_stamps[name] and digest(path) == row["sha256"],
                      "已接收的原图发生变化")
            except (OSError, Problem):
                changed.append(name)
        if changed:
            warnings.append("收图期间存在已接收的原图被修改或移走，请重新导出核对")
    receipt = dict(source="observed-exports", ok=not missing and not repeated and not changed, timed_out=bool(missing),
                   producer_verified=False, verified_simulation=False, ready_for_delivery=False,
                   count=len(done), requested=len(paths), bytes=total,
                   received=[done[name] for name in paths if name in done], missing=missing,
                   changed_sources=changed,
                   reasons={k: reasons.get(k, "尚未收到") for k in missing}, warnings=warnings,
                   index="index.csv", index_sha256=digest(dest / "index.csv"),
                   elapsed_seconds=round(time.monotonic() - start, 3))
    check(all(_physical(dest / row["file"]).st_nlink == 1
              and digest(dest / row["file"]) == row["sha256"] for row in done.values()),
          "目录内的导图副本发生变化，不能确认收到的文件")
    save(dest / "index.json", receipt)
    return receipt
