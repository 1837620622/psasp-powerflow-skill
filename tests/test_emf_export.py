"""Tests for native Windows EMF header validation and publication-DPI lossless rasterization."""
import ctypes
import sys
import unittest
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/psasp-powerflow/scripts"))
from pfkit import deliver
from pfkit.common import Problem


def _make_win32_emf() -> bytes:
    """Create a genuine minimal Win32 EMF drawing via GDI (Windows only)."""
    from ctypes import wintypes as w
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    gdi.CreateEnhMetaFileW.argtypes = [w.HDC, w.LPCWSTR, ctypes.POINTER(w.RECT), w.LPCWSTR]
    gdi.CreateEnhMetaFileW.restype = w.HDC
    gdi.CloseEnhMetaFile.argtypes = [w.HDC]
    gdi.CloseEnhMetaFile.restype = w.HANDLE
    gdi.GetEnhMetaFileBits.argtypes = [w.HANDLE, w.UINT, ctypes.c_void_p]
    gdi.GetEnhMetaFileBits.restype = w.UINT
    gdi.DeleteEnhMetaFile.argtypes = [w.HANDLE]
    gdi.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, w.DWORD]
    gdi.CreatePen.restype = w.HANDLE
    gdi.SelectObject.argtypes = [w.HDC, w.HANDLE]
    gdi.SelectObject.restype = w.HANDLE
    gdi.MoveToEx.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi.LineTo.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
    gdi.DeleteObject.argtypes = [w.HANDLE]

    rect = w.RECT(0, 0, 10000, 6000)  # 100 mm x 60 mm
    hdc = gdi.CreateEnhMetaFileW(None, None, ctypes.byref(rect), "PSASP-Smoke\0\0")
    if not hdc:
        raise RuntimeError("CreateEnhMetaFileW failed")
    pen = gdi.CreatePen(0, 20, 0x00FF0000)
    old = gdi.SelectObject(hdc, pen)
    gdi.MoveToEx(hdc, 50, 50, None)
    gdi.LineTo(hdc, 350, 180)
    gdi.SelectObject(hdc, old)
    gdi.DeleteObject(pen)
    hemf = gdi.CloseEnhMetaFile(hdc)
    try:
        size = gdi.GetEnhMetaFileBits(hemf, 0, None)
        buf = ctypes.create_string_buffer(size)
        gdi.GetEnhMetaFileBits(hemf, size, buf)
        return buf.raw
    finally:
        gdi.DeleteEnhMetaFile(hemf)


class EmfExportTests(unittest.TestCase):
    def test_invalid_emf_signature_rejected(self):
        fake = bytearray(88)
        fake[:4] = b"\x01\x00\x00\x00"
        fake[40:44] = b" BAD"
        fake[48:52] = (88).to_bytes(4, "little")
        fake[52:56] = (2).to_bytes(4, "little")
        with self.assertRaises(Problem):
            deliver._check_content(".emf", bytes(fake))

    @unittest.skipUnless(sys.platform == "win32", "Windows GDI+ EMF rendering")
    def test_real_emf_renders_to_300dpi_png_with_pixel_conservation(self):
        from PIL import Image
        emf = _make_win32_emf()
        deliver._check_content(".emf", emf)
        png, info = deliver.render_emf_to_png(emf, dpi=300, trim_margin_px=16)
        self.assertEqual(info["dpi"], 300.0)
        self.assertEqual(info["source_format"], "EMF")
        self.assertTrue(info["trimmed"])
        with Image.open(BytesIO(png), formats=["PNG"]) as img:
            self.assertGreater(img.width, 100)
            self.assertGreater(img.height, 40)
            dpi_x, dpi_y = img.info.get("dpi", (0, 0))
            self.assertAlmostEqual(dpi_x, 300.0, delta=1.5)
            self.assertAlmostEqual(dpi_y, 300.0, delta=1.5)
        # _flow_pixels also hashes genuine EMF drawings
        ph = deliver._flow_pixels(emf, ".emf")
        self.assertIsNotNone(ph)
        self.assertEqual(len(ph), 64)

    @unittest.skipUnless(sys.platform == "win32", "Windows GDI+ EMF RGB & clip check")
    def test_emf_rgb_channel_order_and_clip_warning(self):
        from ctypes import wintypes as w
        from PIL import Image

        gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        gdi.CreateEnhMetaFileW.argtypes = [w.HDC, w.LPCWSTR, ctypes.POINTER(w.RECT), w.LPCWSTR]
        gdi.CreateEnhMetaFileW.restype = w.HDC
        gdi.CloseEnhMetaFile.argtypes = [w.HDC]
        gdi.CloseEnhMetaFile.restype = w.HANDLE
        gdi.GetEnhMetaFileBits.argtypes = [w.HANDLE, w.UINT, ctypes.c_void_p]
        gdi.GetEnhMetaFileBits.restype = w.UINT
        gdi.DeleteEnhMetaFile.argtypes = [w.HANDLE]
        gdi.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, w.DWORD]
        gdi.CreatePen.restype = w.HANDLE
        gdi.SelectObject.argtypes = [w.HDC, w.HANDLE]
        gdi.SelectObject.restype = w.HANDLE
        gdi.MoveToEx.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        gdi.LineTo.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
        gdi.DeleteObject.argtypes = [w.HANDLE]

        # 1. Auto frame (None) drawing a pure red line (COLORREF = 0x000000FF)
        hdc = gdi.CreateEnhMetaFileW(None, None, None, "PSASP-RGB\0\0")
        red_pen = gdi.CreatePen(0, 12, 0x000000FF)
        old = gdi.SelectObject(hdc, red_pen)
        gdi.MoveToEx(hdc, 20, 20, None)
        gdi.LineTo(hdc, 180, 20)
        gdi.SelectObject(hdc, old)
        gdi.DeleteObject(red_pen)
        hemf = gdi.CloseEnhMetaFile(hdc)
        try:
            sz = gdi.GetEnhMetaFileBits(hemf, 0, None)
            buf = ctypes.create_string_buffer(sz)
            gdi.GetEnhMetaFileBits(hemf, sz, buf)
            emf_rgb = buf.raw
        finally:
            gdi.DeleteEnhMetaFile(hemf)

        png, info = deliver.render_emf_to_png(emf_rgb, dpi=300, trim_margin_px=8)
        self.assertEqual(info["warnings"], [])
        with Image.open(BytesIO(png), formats=["PNG"]) as img:
            raw = img.convert("RGB").tobytes()
            r_px = sum(1 for i in range(0, len(raw), 3) if raw[i] > 200 and raw[i + 1] < 60 and raw[i + 2] < 60)
            b_px = sum(1 for i in range(0, len(raw), 3) if raw[i + 2] > 200 and raw[i] < 60 and raw[i + 1] < 60)
            self.assertGreater(r_px, 200)
            self.assertEqual(b_px, 0)

        # 2. Intentionally narrow rclFrame triggers clip warning
        tiny_rect = w.RECT(0, 0, 1000, 1000)  # 10 mm x 10 mm
        hdc2 = gdi.CreateEnhMetaFileW(None, None, ctypes.byref(tiny_rect), "PSASP-Clip\0\0")
        gdi.MoveToEx(hdc2, 0, 0, None)
        gdi.LineTo(hdc2, 500, 400)
        hemf2 = gdi.CloseEnhMetaFile(hdc2)
        try:
            sz2 = gdi.GetEnhMetaFileBits(hemf2, 0, None)
            buf2 = ctypes.create_string_buffer(sz2)
            gdi.GetEnhMetaFileBits(hemf2, sz2, buf2)
            emf_clip = buf2.raw
        finally:
            gdi.DeleteEnhMetaFile(hemf2)
        _, clip_info = deliver.render_emf_to_png(emf_clip, dpi=150, trim_margin_px=0)
        self.assertTrue(any("rclFrame" in msg for msg in clip_info["warnings"]), clip_info["warnings"])
