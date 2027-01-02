"""PSASP's Windows desktop. 传康Kk. No desktop-wide input or screen capture."""
from __future__ import annotations

import ctypes as c
import hashlib
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from contextlib import contextmanager
from ctypes import wintypes as w
from datetime import datetime, timezone
from pathlib import Path

from .common import Problem, _physical, check, digest, env_path, fingerprint
from .scratch import _sanitize_env

# Local name candidates only. Neither a name nor a resource version proves compatibility.
GUIS = ("PSASP.exe", "PSASP6.exe", "PSASP6.1.exe", "PSASP6.2.exe", "PSASP6.3.exe",
        "PSASP7.exe", "PSASP7.1.exe", "PSASP7.2.exe", "PSASP7.3.exe", "PSASP7.4.exe",
        "PSASP7.41.exe", "PSASP7.4.1.exe")
GUI_APPLICATIONS = {
    "psasp": ("PSASP_UI_EXE", GUIS),
    "powerworld": ("POWERWORLD_UI_EXE", ("pwrworld.exe", "Simulator.exe")),
    "powerfactory": ("POWERFACTORY_UI_EXE", ("PowerFactory.exe",)),
    "psse": ("PSSE_UI_EXE", ("psse.exe", "psse34.exe", "psse35.exe", "psse36.exe")),
    "opendss": ("OPENDSS_UI_EXE", ("OpenDSS.exe",)),
}
CAPTURE = {"screenshot", "capture_view"}
READ = {"list_windows", "controls"} | CAPTURE
TOKEN_TTL = 300
EDIT = {"invoke", "click", "click_at", "menu", "select", "set_text"}
ACTIONS = READ | EDIT | {"launch", "macro"}
_LOCK = threading.Lock()
_CONSUMED_TOKENS: dict[str, int] = {}
_TOKEN_STATE_DIR = ".psasp-powerflow-state"
_TOKEN_STATE_FILE = "consumed-tokens.json"
_TOKEN_STATE_LOCK = "consumed-tokens.lock"
WM_GETTEXT, WM_SETTEXT, WM_COMMAND = 0x0D, 0x0C, 0x111
BM_CLICK, CB_FINDSTRINGEXACT, CB_SETCURSEL = 0xF5, 0x158, 0x14E
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x201, 0x202
GWL_STYLE, ES_PASSWORD, ES_READONLY = -16, 0x20, 0x800


def _integer(value, label, lo=1, hi=(1 << 63) - 1):
    check(type(value) is int and lo <= value <= hi, f"{label} 超出整数范围")
    return value


def _safe_text(value, *, empty=False):
    check(isinstance(value, str) and (empty or value) and value.isprintable()
          and len(value) <= 512, "控件文本应为最多 512 个可显示字符")
    return value


def _target(application="psasp"):
    check(isinstance(application, str) and application in GUI_APPLICATIONS, "不支持的目标程序")
    key, allowed = GUI_APPLICATIONS[application]
    raw = os.getenv(key, "")
    check(raw and not raw.startswith(("\\", "//")), f"请设置 {key}，指向本机对应图形程序")
    path = env_path(key)
    names = {name.lower() for name in allowed}
    check(path and _physical(path) is not None and stat.S_ISREG(_physical(path).st_mode)
          and path.name.lower() in names
          and Path(raw).name.lower() in names and not str(path).startswith(("\\", "//")),
          f"只允许已配置的本机 {application} 图形程序")
    if os.name == "nt":
        drive = c.WinDLL("kernel32", use_last_error=True).GetDriveTypeW
        drive.argtypes, drive.restype = [w.LPCWSTR], w.UINT
        check(drive(path.anchor) in (2, 3, 6), "拒绝映射网络盘或未知设备上的图形程序")
    pinned = os.getenv(key.removesuffix("_EXE") + "_SHA256")
    if pinned:
        check(digest(path) == pinned.lower(), "图形程序摘要与本机配置不符")
    return path


def _chunk(kind, raw):
    return (struct.pack(">I", len(raw)) + kind + raw
            + struct.pack(">I", zlib.crc32(kind + raw)))


def _checked_rgb(bgra, width, height):
    check(len(bgra) == width * height * 4 and width > 0 and height > 0, "窗口像素长度异常")
    rgb = bytearray(width * height * 3)
    for i in range(3):
        rgb[i::3] = bgra[2 - i::4]
    check(rgb.count(rgb[:3]) != width * height, "窗口返回纯色画面，未保存截图")
    # Disregard a few lit pixels on an otherwise black surface.
    bright = rgb.translate(bytes([0] * 9 + [1] * 247)).count(1)
    check(bright > width * height // 2000, "窗口接近全黑，请恢复图层显示后重试")
    return rgb


def _png(bgra, width, height):
    """Encode an unscaled 32-bit top-down Win32 DIB, discarding padding bytes."""
    rgb = _checked_rgb(bgra, width, height)
    stride = 3 * width
    comp = zlib.compressobj(level=5)
    rows = [comp.compress(b"\0" + rgb[j:j+stride]) for j in range(0, len(rgb), stride)]
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", head)
            + _chunk(b"IDAT", b"".join(rows) + comp.flush()) + _chunk(b"IEND", b""))


def _within(rect, outer):
    x, y, width, height = rect
    left, top, ow, oh = outer
    return (width > 0 and height > 0 and left <= x and top <= y
            and x + width <= left + ow and y + height <= top + oh)


def _overlap(a, b):
    x, y, width, height = a
    left, top, ow, oh = b
    return (min(x + width, left + ow) > max(x, left)
            and min(y + height, top + oh) > max(y, top))


def _region(value, client):
    check(isinstance(value, list) and len(value) == 4
          and all(type(n) is int for n in value) and _within(value, client),
          "region 应为原图像素 [x,y,width,height]，必须完整落在客户区内")
    return value


def _crop(raw, width, height, rect):
    check(len(raw) == width * height * 4, "窗口像素长度异常")
    x, y, cw, ch = _region(rect, [0, 0, width, height])
    if (cw, ch) == (width, height):
        return raw
    stride = width * 4
    pos = (width * y + x) * 4
    data = memoryview(raw)
    return b"".join(data[j:j + 4*cw] for j in range(pos, pos + ch*stride, stride))


def _token(state, issued=None):
    # The public token expires across CLI processes. The internal layout hash stays stable.
    stamp = int(time.time()) if issued is None else issued
    return f"{stamp:08x}" + fingerprint([stamp, state["token"]])[:24]


def _verify_token(state, value):
    try:
        stamp = int(value[:8], 16) if isinstance(value, str) and len(value) == 32 else -1
    except ValueError:
        stamp = -1
    check(0 <= int(time.time()) - stamp <= TOKEN_TTL and value == _token(state, stamp),
          "控件快照已过期或已变更，请重新获取 controls")


def _consume_token(value):
    """单次写动作令牌防重放：内存集合快速拦截，SHA-256 摘要落盘阻止跨进程重放。"""
    now = int(time.time())
    expired = [tok for tok, ts in _CONSUMED_TOKENS.items() if now - ts > TOKEN_TTL]
    for tok in expired:
        del _CONSUMED_TOKENS[tok]
    check(value not in _CONSUMED_TOKENS, "控件快照令牌已被写动作消费，请重新获取 controls")
    key = hashlib.sha256(str(value).encode("utf-8", "surrogatepass")).hexdigest()
    folder = _token_state_dir()
    path = folder / _TOKEN_STATE_FILE
    with _token_state_lock(folder):
        entries = _load_consumed(path, now)
        check(key not in entries, "控件快照令牌已被写动作消费，请重新获取 controls")
        entries[key] = now + TOKEN_TTL
        try:
            _save_consumed(path, entries)
        except OSError as exc:
            raise Problem("无法保存令牌消费状态，已拒绝写动作，请检查本机状态目录权限") from exc
    _CONSUMED_TOKENS[value] = now


def _state_physical(path: Path, label: str):
    """`_physical()` 遇链接、重解析点或硬链接等拒绝时，在报错中附上完整路径并保持 fail-closed。"""
    try:
        return _physical(path)
    except Problem as exc:
        raise Problem(f"本机令牌状态{label}（{path}）：{exc}，已拒绝写动作") from exc


def _token_state_dir() -> Path:
    """本机私有状态目录；不可写时退回用户临时目录，均限制为仅当前账户可访问。"""
    uid = os.getuid() if hasattr(os, "getuid") else "user"
    candidates: list[Path] = []
    try:
        candidates.append(Path.home() / _TOKEN_STATE_DIR)
    except RuntimeError:
        pass
    candidates.append(Path(tempfile.gettempdir()) / f"{_TOKEN_STATE_DIR}-{uid}")
    for folder in candidates:
        try:
            folder.mkdir(mode=0o700, exist_ok=True)
            info = _state_physical(folder, "目录")
            if info is None or not stat.S_ISDIR(info.st_mode):
                continue
            if os.name != "nt":
                if info.st_uid != os.getuid():
                    continue
                os.chmod(folder, 0o700)
                info = _state_physical(folder, "目录")
                if info is None or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or (info.st_mode & 0o077):
                    continue
            return folder
        except OSError:
            continue
    raise Problem("无法访问本机令牌状态目录，已拒绝写动作")


def _load_consumed(path: Path, now: int) -> dict[str, int]:
    """读取未过期的已消费令牌摘要；仅文件不存在时视为空集合，损坏/异常时 fail-closed 拒写。"""
    if not os.path.lexists(path):
        return {}
    info = _state_physical(path, "文件")
    check(info is not None and stat.S_ISREG(info.st_mode) and info.st_size <= 1_000_000,
          f"本机令牌状态文件损坏或类型异常（{path}），已拒绝写动作")
    try:
        record = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        raise Problem(f"本机令牌状态文件损坏或类型异常（{path}），已拒绝写动作") from exc
    check(isinstance(record, dict), f"本机令牌状态文件损坏或类型异常（{path}），已拒绝写动作")
    valid: dict[str, int] = {}
    for key, expiry in record.items():
        check(isinstance(key, str) and len(key) == 64 and type(expiry) is int,
              f"本机令牌状态文件损坏或类型异常（{path}），已拒绝写动作")
        if expiry >= now:
            valid[key] = expiry
    return valid


def _save_consumed(path: Path, entries: dict[str, int]) -> None:
    if os.path.lexists(path):
        existing = _state_physical(path, "文件")
        check(existing is not None and stat.S_ISREG(existing.st_mode),
              f"本机令牌状态文件为链接或非常规文件（{path}），已拒绝写动作")
    payload = json.dumps(entries, separators=(",", ":"), sort_keys=True).encode("ascii")
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    flags = os.O_CREAT | os.O_WRONLY | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(tmp, flags, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def _token_state_lock(folder: Path):
    """跨进程互斥锁，避免并发写动作同时通过重放检查。"""
    path = folder / _TOKEN_STATE_LOCK
    if os.path.lexists(path):
        existing = _state_physical(path, "锁")
        check(existing is not None and stat.S_ISREG(existing.st_mode),
              f"本机令牌状态锁为链接或非常规文件（{path}），已拒绝写动作")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as exc:
        raise Problem("无法打开本机令牌状态锁，已拒绝写动作") from exc
    try:
        if os.name == "nt":
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
            import msvcrt
            deadline = time.monotonic() + 10
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        raise Problem("本机令牌状态文件被占用，请稍后重试") from exc
                    time.sleep(0.05)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _role(cls, style):
    cls = cls.lower()
    if cls.startswith("windowsforms10."):
        cls = cls.split(".")[1]
    if cls == "button":
        return "button"
    if cls == "edit":
        return "edit" if not style & (ES_PASSWORD | ES_READONLY) else "protected"
    if cls == "combobox" and (not style & 0x30 or style & 0x200):
        return "combo"
    if cls == "static" and style & 0x1F in {0, 1, 2, 11, 12}:
        # Bitmap, icon and owner-drawn statics do not return a reliable text label.
        return "label"
    return "custom"


def _version(path):
    """Read file resource numbers without assuming a vendor numbering convention."""
    api = c.WinDLL("version", use_last_error=True)
    api.GetFileVersionInfoSizeW.argtypes = [w.LPCWSTR, c.c_void_p]
    api.GetFileVersionInfoSizeW.restype = w.DWORD
    api.GetFileVersionInfoW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p]
    api.GetFileVersionInfoW.restype = w.BOOL
    api.VerQueryValueW.argtypes = [c.c_void_p, w.LPCWSTR, c.c_void_p, c.c_void_p]
    api.VerQueryValueW.restype = w.BOOL
    size = api.GetFileVersionInfoSizeW(str(path), None)
    if not 0 < size < 2**22:
        return "unknown"
    buf = c.create_string_buffer(size)
    ptr, length = c.c_void_p(), w.UINT()
    if api.GetFileVersionInfoW(str(path), 0, size, buf) and api.VerQueryValueW(
            buf, "\\", c.byref(ptr), c.byref(length)) and ptr.value and length.value >= 16:
        sig, _, ms, ls = struct.unpack("<4I", c.string_at(ptr.value, 16))
        if sig == 0xFEEF04BD:
            return f"{ms >> 16}.{ms & 65535}.{ls >> 16}.{ls & 65535}"
    return "unknown"


class _Win:
    """All HWND and WPARAM types are pointer-sized, including on 64-bit Python."""

    def __init__(self, path):
        self.path = path
        self.version = _version(path)
        self.callback = c.WINFUNCTYPE(w.BOOL, w.HWND, c.c_ssize_t)
        k, u, g = (c.WinDLL(name, use_last_error=True)
                   for name in ("kernel32", "user32", "gdi32"))
        hwnd, i, ui, ptr = w.HWND, c.c_int, w.UINT, c.c_void_p
        lp, wp, h, dc = c.c_ssize_t, c.c_size_t, w.HANDLE, w.HDC
        signatures = [
            (k, "OpenProcess", h, w.DWORD, w.BOOL, w.DWORD),
            (k, "QueryFullProcessImageNameW", i, h, w.DWORD, w.LPWSTR, ptr),
            (k, "GetProcessTimes", i, h, ptr, ptr, ptr, ptr),
            (k, "CloseHandle", i, h),
            (u, "EnumWindows", i, self.callback, lp),
            (u, "EnumChildWindows", i, hwnd, self.callback, lp),
            (u, "IsWindowVisible", i, hwnd),
            (u, "IsWindowEnabled", i, hwnd),
            (u, "IsHungAppWindow", i, hwnd),
            (u, "IsIconic", i, hwnd),
            (u, "GetWindowThreadProcessId", w.DWORD, hwnd, ptr),
            (u, "GetWindowRect", i, hwnd, ptr),
            (u, "GetClientRect", i, hwnd, ptr),
            (u, "GetWindowTextW", i, hwnd, w.LPWSTR, i),
            (u, "GetClassNameW", i, hwnd, w.LPWSTR, i),
            (u, "GetWindowLongW", i, hwnd, i),
            (u, "GetForegroundWindow", hwnd),
            (u, "GetParent", hwnd, hwnd),
            (u, "GetDlgCtrlID", i, hwnd),
            (u, "GetAncestor", hwnd, hwnd, ui),
            (u, "WindowFromPoint", hwnd, w.POINT),
            (u, "ScreenToClient", i, hwnd, ptr),
            (u, "ClientToScreen", i, hwnd, ptr),
            (u, "GetWindow", hwnd, hwnd, ui),
            (u, "MonitorFromPoint", h, w.POINT, w.DWORD),
            (u, "GetMenu", h, hwnd),
            (u, "GetSubMenu", h, h, i),
            (u, "GetMenuItemCount", i, h),
            (u, "GetMenuItemID", ui, h, i),
            (u, "GetMenuStringW", i, h, ui, w.LPWSTR, i, ui),
            (u, "GetMenuState", ui, h, ui, ui),
            (u, "SendMessageTimeoutW", lp, hwnd, ui, wp, lp, ui, ui, ptr),
            (u, "PostMessageW", i, hwnd, ui, wp, lp),
            (u, "GetWindowDC", dc, hwnd),
            (u, "ReleaseDC", i, hwnd, dc),
            (u, "PrintWindow", i, hwnd, dc, ui),
            (g, "CreateCompatibleDC", dc, dc),
            (g, "CreateCompatibleBitmap", h, dc, i, i),
            (g, "SelectObject", h, dc, h),
            (g, "GetDIBits", i, dc, h, ui, ui, ptr, ptr, ui),
            (g, "DeleteObject", i, h),
            (g, "DeleteDC", i, dc),
        ]
        dwm = c.WinDLL("dwmapi", use_last_error=True)
        signatures.append((dwm, "DwmGetWindowAttribute", i, hwnd, w.DWORD, ptr, w.DWORD))
        if hasattr(u, "SetThreadDpiAwarenessContext"):
            signatures.append((u, "SetThreadDpiAwarenessContext", ptr, ptr))
        if hasattr(u, "GetDpiForWindow"):
            signatures.append((u, "GetDpiForWindow", ui, hwnd))
        for lib, name, ret, *args in signatures:
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, ret
            setattr(self, name, fn)
        self.dpi = getattr(self, "SetThreadDpiAwarenessContext", lambda _ctx: None)

    def _pid(self, target):
        pid = w.DWORD()
        self.GetWindowThreadProcessId(target, c.byref(pid))
        return pid.value

    def _identity(self, target):
        pid = self._pid(target)
        hp = self.OpenProcess(0x1000, False, pid) if pid else None
        if not hp:
            return None
        try:
            s, n = c.create_unicode_buffer(32768), w.DWORD(32768)
            if not self.QueryFullProcessImageNameW(hp, 0, s, c.byref(n)):
                return None
            image = Path(s.value)
            if image != self.path:
                return None
            try:
                if not image.samefile(self.path):
                    return None
            except OSError:
                return None
            dates = [w.FILETIME() for _ in range(4)]
            if not self.GetProcessTimes(hp, *(c.byref(d) for d in dates)):
                return None
            return pid, (dates[0].dwHighDateTime << 32) | dates[0].dwLowDateTime
        finally:
            self.CloseHandle(hp)

    def _enumerate(self, window=None):
        items = []

        @self.callback
        def collect(h, _):
            items.append(h)
            return len(items) < 8192

        if window is None:
            self.EnumWindows(collect, 0)
        else:
            self.EnumChildWindows(window, collect, 0)
        check(len(items) < 8192, "窗口或控件数量超限，请缩小操作范围")
        return items

    def _label(self, h, cls=False):
        text = c.create_unicode_buffer(512)
        fn = self.GetClassNameW if cls else self.GetWindowTextW
        fn(h, text, len(text))
        return text.value

    def _rect(self, h):
        r = w.RECT()
        check(self.GetWindowRect(h, c.byref(r)), "窗口已关闭")
        return [r.left, r.top, r.right-r.left, r.bottom-r.top]

    def _client(self, h, origin):
        client = w.RECT()
        check(self.GetClientRect(h, c.byref(client)), "无法读取客户区")
        a, b = w.POINT(client.left, client.top), w.POINT(client.right, client.bottom)
        check(self.ClientToScreen(h, c.byref(a)) and self.ClientToScreen(h, c.byref(b)),
              "无法换算客户区坐标")
        return [min(a.x, b.x) - origin[0], min(a.y, b.y) - origin[1],
                abs(b.x-a.x), abs(b.y-a.y)]

    def _cloaked(self, h):
        flag = w.DWORD()
        return (self.DwmGetWindowAttribute(h, 14, c.byref(flag), c.sizeof(flag)) == 0
                and bool(flag.value))

    def _clear(self, h, screen, top):
        # Test higher Z-order peers. Read geometry only, never another window's pixels.
        seen = {h}
        while h := self.GetWindow(h, 3):  # GW_HWNDPREV
            check(h not in seen and len(seen) < 8192, "窗口层次变化，请重新读取")
            seen.add(h)
            if self.IsWindowVisible(h) and not (top and (self.IsIconic(h) or self._cloaked(h))):
                check(not _overlap(self._rect(h), screen), "视图区被遮挡，请移开弹窗或重叠窗口")

    def view_rect(self, state, opts):
        h = state["hwnd"]
        client, origin = state["client_rect"], state["window_rect"]
        control = opts.get("control")
        check("region" not in opts or "control" not in opts, "region 和 control 不能同时使用")
        if "control" in opts:
            ctrl = _integer(control, "control")
            check(any(item["control"] == ctrl for item in state["controls"])
                  and self.GetAncestor(ctrl, 2) == h and self._pid(ctrl) == state["pid"]
                  and self.IsWindowVisible(ctrl), "所选控件不属于当前可见的目标窗口")
            rect = _region(self._client(ctrl, origin), client)
        else:
            rect = _region(opts.get("region", client), client)
        x, y, width, height = rect
        screen = [origin[0] + x, origin[1] + y, width, height]
        check(all(self.MonitorFromPoint(w.POINT(i, j), 0)
                  for i in (screen[0], screen[0]+width-1)
                  for j in (screen[1], screen[1]+height-1)), "视图区超出显示器范围")
        self._clear(h, screen, True)
        if control is not None:
            for _ in range(64):
                self._clear(ctrl, screen, False)
                ctrl = self.GetParent(ctrl)
                if ctrl == h:
                    break
                check(ctrl and self._pid(ctrl) == state["pid"] and self.IsWindowVisible(ctrl)
                      and _within(rect, self._client(ctrl, origin)), "控件被父窗口裁切或已失效")
            else:
                raise Problem("控件层次异常")
        return rect

    def windows(self):
        result = []
        for h in self._enumerate():
            if self.IsWindowVisible(h) and (identity := self._identity(h)) and not self._cloaked(h):
                result.append(dict(hwnd=h, pid=identity[0], title=self._label(h),
                                   minimized=bool(self.IsIconic(h)),
                                   active=h == self.GetForegroundWindow()))
        return dict(windows=result, file_version=self.version)

    def _send(self, h, msg, wp, lp):
        result = c.c_ssize_t()
        ok = self.SendMessageTimeoutW(h, msg, wp, lp, 0x22, 1500, c.byref(result))
        check(ok, "窗口未响应或权限不同，请检查实际界面，勿重复执行写入")
        return result.value

    def _post(self, h, msg, wp, lp):
        check(self.PostMessageW(h, msg, wp, lp), "窗口拒绝操作，请检查进程权限与当前对话框")

    def _text(self, h):
        buf = c.create_unicode_buffer(514)
        self._send(h, WM_GETTEXT, len(buf), c.addressof(buf))
        return buf.value

    def _menu(self, menu, ancestors=(), enabled=True):
        if not menu or len(ancestors) >= 10:
            return
        for i in range(min(512, self.GetMenuItemCount(menu))):
            s = c.create_unicode_buffer(512)
            self.GetMenuStringW(menu, i, s, len(s), 0x400)
            label = s.value.split("\t")[0]
            state = self.GetMenuState(menu, i, 0x400)
            allow = enabled and not state & 3
            sub = self.GetSubMenu(menu, i)
            labels = (*ancestors, label)
            if sub:
                yield from self._menu(sub, labels, allow)
            else:
                code = self.GetMenuItemID(menu, i)
                if label and 0 < code < 0xF000:
                    yield dict(command=code, path=" / ".join(labels), enabled=allow)

    def _assert_window(self, h):
        check(self.GetAncestor(h, 2) == h and self.IsWindowVisible(h)
              and not self.IsIconic(h) and not self.IsHungAppWindow(h) and not self._cloaked(h),
              "需选择可见、未最小化且有响应的顶层窗口")
        identity = self._identity(h)
        check(identity, "窗口进程映像与所配置的程序不符")
        return identity

    def _qt4_accessible_crash_risk(self) -> bool:
        """只读判断安装目录是否带 Qt 4.x 辅助功能插件（不加载 DLL）。"""
        try:
            dll = self.path.parent / "accessible" / "qtaccessiblewidgets4.dll"
            if not dll.is_file():
                return False
            return _version(dll).startswith("4.") or _version(dll) == "unknown"
        except (OSError, ValueError, AttributeError):
            return True

    def _msaa_menus(self, h, identity):
        """Read-only Qt4 MSAA menu enumeration (strictly scoped to the target PID)."""
        if os.name != "nt":
            return []
        box = []
        for child in self._enumerate(h):
            if self._pid(child) == identity[0] and self._label(child).lower() == "menubar":
                box.append(child)
        if not box:
            return []
        ole32 = c.WinDLL("ole32", use_last_error=True)
        oleacc = c.WinDLL("oleacc", use_last_error=True)
        oleaut = c.WinDLL("oleaut32", use_last_error=True)
        oleaut.SysFreeString.argtypes = [c.c_void_p]
        oleaut.VariantClear.argtypes = [c.c_void_p]

        class _GUID(c.Structure):
            _fields_ = [("d1", w.DWORD), ("d2", w.WORD), ("d3", w.WORD), ("d4", c.c_ubyte * 8)]

        class _VARIANT(c.Structure):
            _fields_ = [("vt", w.WORD), ("r1", w.WORD), ("r2", w.WORD), ("r3", w.WORD),
                        ("data", c.c_ulonglong), ("pad", c.c_ulonglong)]

        iid_acc = _GUID(0x618736E0, 0x3C3D, 0x11CF, (c.c_ubyte * 8)(0x81, 0x0C, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71))
        oleacc.AccessibleObjectFromWindow.argtypes = [w.HWND, w.UINT, c.POINTER(_GUID), c.POINTER(c.c_void_p)]
        oleacc.AccessibleObjectFromWindow.restype = c.c_long
        oleacc.AccessibleChildren.argtypes = [c.c_void_p, c.c_long, c.c_long, c.POINTER(_VARIANT), c.POINTER(c.c_long)]
        oleacc.AccessibleChildren.restype = c.c_long

        def _release(ptr):
            if ptr:
                vt = c.cast(ptr, c.POINTER(c.POINTER(c.c_void_p))).contents
                c.WINFUNCTYPE(w.ULONG, c.c_void_p)(vt[2])(ptr)

        def _acc_info(ptr, child_id):
            vt = c.cast(ptr, c.POINTER(c.POINTER(c.c_void_p))).contents
            get_name = c.WINFUNCTYPE(c.c_long, c.c_void_p, _VARIANT, c.POINTER(c.c_void_p))(vt[10])
            get_state = c.WINFUNCTYPE(c.c_long, c.c_void_p, _VARIANT, c.POINTER(_VARIANT))(vt[14])
            var_id = _VARIANT(vt=3, data=child_id)
            bstr = c.c_void_p()
            text = ""
            if get_name(ptr, var_id, c.byref(bstr)) == 0 and bstr.value:
                text = c.wstring_at(bstr.value).split("\t")[0].strip()
                oleaut.SysFreeString(bstr)
            st = _VARIANT()
            enabled = True
            if get_state(ptr, var_id, c.byref(st)) == 0 and st.vt == 3:
                enabled = not (st.data & 0x1)  # STATE_SYSTEM_UNAVAILABLE
            return text, enabled

        def _walk(ptr, ancestors, depth, items, cmd_seq):
            if depth > 4 or len(items) >= 256:
                return
            vt = c.cast(ptr, c.POINTER(c.POINTER(c.c_void_p))).contents
            get_cnt = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_long))(vt[8])
            cnt = c.c_long(0)
            if get_cnt(ptr, c.byref(cnt)) != 0 or cnt.value <= 0 or cnt.value > 128:
                return
            arr = (_VARIANT * cnt.value)()
            got = c.c_long(0)
            if oleacc.AccessibleChildren(ptr, 0, cnt.value, arr, c.byref(got)) != 0:
                return
            for i in range(got.value):
                item = arr[i]
                try:
                    nm, en = _acc_info(ptr, i + 1)
                    if item.vt == 3:
                        if nm:
                            cmd_seq[0] += 1
                            items.append(dict(command=0x8000 + cmd_seq[0],
                                              path=" / ".join((*ancestors, nm)),
                                              enabled=en, backend="msaa"))
                    elif item.vt == 9 and item.data and depth < 1:
                        sub = c.c_void_p(item.data)
                        sacc = c.c_void_p()
                        svt = c.cast(sub, c.POINTER(c.POINTER(c.c_void_p))).contents
                        qi = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(_GUID), c.POINTER(c.c_void_p))(svt[0])
                        before_len = len(items)
                        if qi(sub, c.byref(iid_acc), c.byref(sacc)) == 0 and sacc.value:
                            try:
                                if not nm:
                                    nm, en = _acc_info(sacc, 0)
                                next_ancestors = (
                                    (*ancestors, nm) if nm and (not ancestors or nm != ancestors[-1]) else ancestors
                                )
                                _walk(sacc, next_ancestors, depth + 1, items, cmd_seq)
                            finally:
                                _release(sacc)
                        if nm and len(items) == before_len:
                            cmd_seq[0] += 1
                            items.append(dict(command=0x8000 + cmd_seq[0],
                                              path=" / ".join((*ancestors, nm)),
                                              enabled=en, backend="msaa"))
                finally:
                    oleaut.VariantClear(c.byref(item))

        co_hr = ole32.CoInitialize(None)
        results = []
        cmd_seq = [0]
        try:
            for mb in box[:2]:
                pacc = c.c_void_p()
                if oleacc.AccessibleObjectFromWindow(w.HWND(mb), 0xFFFFFFFC, c.byref(iid_acc), c.byref(pacc)) == 0 and pacc.value:
                    try:
                        _walk(pacc, (), 0, results, cmd_seq)
                    finally:
                        _release(pacc)
        except OSError:
            return []
        finally:
            if co_hr in (0, 1):
                ole32.CoUninitialize()
        return results

    def inspect(self, h):
        identity = self._assert_window(h)
        x, y, width, height = self._rect(h)
        controls = []
        foreign = False
        for child in self._enumerate(h):
            if not self.IsWindowVisible(child):
                continue
            if self._pid(child) != identity[0] or self.GetAncestor(child, 2) != h:
                foreign = True
                continue
            cls = self._label(child, cls=True)
            role = _role(cls, self.GetWindowLongW(child, GWL_STYLE))
            left, top, cw, ch = self._rect(child)
            label = self._text(child) if role in {"label", "button", "combo"} else ""
            controls.append(dict(control=child, role=role, win_class=cls, label=label,
                                 enabled=bool(self.IsWindowEnabled(child)),
                                 rect=[left-x, top-y, cw, ch]))
            check(len(controls) <= 1500, "可见控件过多，请单独打开作业窗口")
        menus = list(self._menu(self.GetMenu(h)))
        backend = "win32"
        msaa_skipped = None
        if not menus and self._label(h, cls=True).startswith("Q"):
            # Qt 4.5 的 qtaccessiblewidgets4.dll 在跨进程枚举菜单时会触发 0xc0000005（实机 curve.exe 崩溃记录），
            # 默认不再遍历，仅在明确设置 PSASP_ENABLE_QT_MSAA=1 且该 DLL 不是 4.x 时才读取顶层菜单。
            if os.getenv("PSASP_ENABLE_QT_MSAA") == "1" and not self._qt4_accessible_crash_risk():
                msaa_menus = self._msaa_menus(h, identity)
                if msaa_menus:
                    menus = msaa_menus
                    backend = "msaa"
            else:
                msaa_skipped = ("为避免 Qt 4.x 辅助功能插件崩溃，已默认跳过 Qt 窗口菜单枚举；"
                                "模块菜单可离线读取安装目录下的 *.conf")
        payload = dict(hwnd=h, pid=identity[0], title=self._label(h), file_version=self.version,
                       width=width, height=height, controls=controls,
                       window_rect=[x, y, width, height], client_rect=self._client(h, (x, y)),
                       window_dpi=self.GetDpiForWindow(h) if hasattr(self, "GetDpiForWindow") else None,
                       foreign_children=foreign, process_start_filetime=str(identity[1]),
                       enabled=bool(self.IsWindowEnabled(h)),
                       backend=backend,
                       menus=menus)
        if msaa_skipped:
            payload["msaa_skipped_reason"] = msaa_skipped
        check(self._identity(h) == identity, "窗口已切换")
        payload["token"] = fingerprint([payload, str(self.path)])[:24]
        payload["active"] = h == self.GetForegroundWindow()
        return payload

    def capture(self, state):
        h = state["hwnd"]
        identity = (state["pid"], int(state["process_start_filetime"]))
        width, height = state["width"], state["height"]
        check(width >= 8 and height >= 8 and width * height <= 33_554_432, "窗口尺寸异常")
        check(not state["foreign_children"] and self._assert_window(h) == identity, "目标已切换、隐藏或含有外部程序窗口")
        src = self.GetWindowDC(h)
        check(src, "无法读取目标窗口")
        dc = bitmap = prev = None
        try:
            dc = self.CreateCompatibleDC(src)
            bitmap = self.CreateCompatibleBitmap(src, width, height)
            check(dc and bitmap, "无法分配截图缓冲区")
            prev = self.SelectObject(dc, bitmap)
            check(prev, "无法初始化截图")
            # PrintWindow targets this HWND, never another application's pixels.
            self._send(h, 0, 0, 0)
            for flag in (2, 0):
                check(self._assert_window(h) == identity and self._rect(h) == state["window_rect"],
                      "截图前窗口已发生变化")
                if self.PrintWindow(h, dc, flag):
                    break
            else:
                raise Problem("目标程序未返回窗口图像")
            check(self.SelectObject(dc, prev), "无法读取截图缓冲区")
            prev = None
            header = c.create_string_buffer(struct.pack(
                "<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0))
            buf = c.create_string_buffer(width * height * 4)
            lines = self.GetDIBits(dc, bitmap, 0, height, buf, header, 0)
            check(lines == height, "截图数据不完整")
            check(self._assert_window(h) == identity and self._rect(h) == state["window_rect"],
                  "截图时窗口发生变化，已放弃保存")
            return buf.raw, flag
        finally:
            if prev:
                self.SelectObject(dc, prev)
            if bitmap:
                self.DeleteObject(bitmap)
            if dc:
                self.DeleteDC(dc)
            self.ReleaseDC(h, src)

    def apply(self, state, action, op):
        h, pid = state["hwnd"], state["pid"]
        check(self.GetForegroundWindow() == h and self.IsWindowEnabled(h)
              and self._assert_window(h) == (pid, int(state["process_start_filetime"])),
              "焦点、进程已变更或存在弹窗，请重新读取控件")
        if action == "menu":
            cmd = _integer(op.get("command"), "command", 1, 0xEFFF)
            choices = [m for m in state["menus"] if m["command"] == cmd and m["enabled"]]
            check(len(choices) == 1 and sum(m["command"] == cmd for m in state["menus"]) == 1, "该命令未出现在本窗口中，或菜单项不可用、不唯一")
            check(choices[0].get("backend") != "msaa",
                  "Qt/MSAA 菜单不支持 Win32 WM_COMMAND 直接派发，请在原软件界面手动点击该菜单项")
            self._post(h, WM_COMMAND, cmd, 0)
            return dict(status="queued", item=choices[0]["path"])
        if action == "click_at":
            x = _integer(op.get("x"), "x", 0, state["width"] - 1)
            y = _integer(op.get("y"), "y", 0, state["height"] - 1)
            left, top, width, height = self._rect(h)
            check([left, top, width, height] == state["window_rect"]
                  and _within([x, y, 1, 1], state["client_rect"]), "窗口已移动或坐标超出客户区")
            pt = w.POINT(x + left, y + top)
            ctrl = self.WindowFromPoint(pt)
            check(ctrl and self.GetAncestor(ctrl, 2) == h and self._pid(ctrl) == pid,
                  "坐标被遮挡或超出目标窗口")
            rc = w.RECT()
            check(self.IsWindowEnabled(ctrl) and self.ScreenToClient(ctrl, c.byref(pt))
                  and self.GetClientRect(ctrl, c.byref(rc)) and 0 <= pt.x < min(rc.right, 32768)
                  and 0 <= pt.y < min(rc.bottom, 32768), "仅允许在窗口客户区内点击")
            point = pt.x | (pt.y << 16)
            self._post(ctrl, WM_LBUTTONDOWN, 1, point)
            self._post(ctrl, WM_LBUTTONUP, 0, point)
            return dict(status="queued", control=ctrl)
        ctrl = _integer(op.get("control"), "control")
        match = next((r for r in state["controls"] if r["control"] == ctrl), None)
        check(match and match["enabled"] and self._pid(ctrl) == pid and self.GetAncestor(ctrl, 2) == h
              and self.IsWindowEnabled(ctrl) and self.IsWindowVisible(ctrl), "控件已失效或不可用")
        role = _role(self._label(ctrl, True), self.GetWindowLongW(ctrl, GWL_STYLE))
        check(role == match["role"], "控件类型已变化")
        if action in {"invoke", "click"}:
            check(role == "button", "只支持原生按钮，其他控件请核对截图")
            self._post(ctrl, BM_CLICK, 0, 0)
            return dict(status="queued", control=ctrl, item=match["label"])
        value = _safe_text(op.get("value"), empty=action == "set_text")
        buf = c.create_unicode_buffer(value)
        if action == "set_text":
            check(role == "edit", "只允许普通可编辑文本框")
            check(self._send(ctrl, WM_SETTEXT, 0, c.addressof(buf)) == 1,
                  "字段写入未确认，请查验输入框")
        elif action == "select":
            check(role == "combo", "必须选择支持字符串的标准下拉框")
            idx = self._send(ctrl, CB_FINDSTRINGEXACT, -1, c.addressof(buf))
            check(idx >= 0, "下拉列表未匹配指定项")
            check(self._send(ctrl, CB_FINDSTRINGEXACT, idx, c.addressof(buf)) == idx,
                  "下拉列表中存在同名项，拒绝猜测")
            owner = self.GetParent(ctrl)
            check(owner and self._pid(owner) == pid, "下拉框父窗口不属于 PSASP")
            check(self._send(ctrl, CB_SETCURSEL, idx, 0) == idx, "下拉选项设置失败")
            self._post(owner, WM_COMMAND, (self.GetDlgCtrlID(ctrl) & 0xFFFF) | (1 << 16), ctrl)
        else:
            raise Problem("未知窗口动作")
        check(self._pid(ctrl) == pid and self._text(ctrl) == value,
              "设置后读回不一致，请检查窗口，避免重复动作")
        return dict(status="read_back", control=ctrl)


def _action(api, state, verb, opts):
    check(verb in EDIT, "宏仅允许控件、菜单或窗口内单击")
    check(state["active"] and state["enabled"], "请将指定 PSASP 窗口置前并处理遮挡弹窗")
    return api.apply(state, verb, opts)


def _contains(state, text):
    return any(text in s for s in [state["title"], *(w["label"] for w in state["controls"])])


def _macro(api, state, steps):
    """Between two writes insist on fresh visible evidence, not blind time delays."""
    check(isinstance(steps, list) and 1 <= len(steps) <= 16, "宏需要 1 至 16 个步骤")
    for i, s in enumerate(steps):
        check(isinstance(s, dict) and isinstance(s.get("action"), str)
              and s["action"] in EDIT, "宏动作不合法")
        if i < len(steps) - 1 or "await_text" in s:
            _safe_text(s.get("await_text"))
        _integer(s.get("timeout", 10), "timeout", 1, 60)
    trace = []
    h = state["hwnd"]
    for i, s in enumerate(steps):
        try:
            waiting = s.get("await_text")
            check(not waiting or not _contains(state, waiting),
                  "等待文本已经可见，不能证明作业状态发生变化")
            done = _action(api, state, s["action"], s)
            if waiting:
                deadline = time.monotonic() + s.get("timeout", 10)
                while time.monotonic() < deadline:
                    time.sleep(0.25)
                    now = api.inspect(h)
                    check(now["pid"] == state["pid"] and now["enabled"] and now["active"]
                          and now["process_start_filetime"] == state["process_start_filetime"],
                          "窗口变化、弹窗或焦点丢失")
                    if _contains(now, waiting):
                        state = now
                        done["observed"] = waiting
                        break
                else:
                    raise Problem("等待状态变化超时")
            trace.append(done)
        except (Problem, OSError) as exc:
            raise Problem(f"第 {i+1} 步停止，之前动作可能已生效。请核实窗口。{exc}") from exc
    return dict(steps=trace, status="dispatched", verified_simulation=False)


def _save_capture(dest, record, raw, rect):
    """Encode both files from the same top-down DIB. Never modify or replace originals."""
    width, height = record["window_rect"][2:]
    png = _png(raw, width, height)
    view = None
    client = record.get("client_rect")
    if rect is None and client and client != [0, 0, width, height]:
        # A rendered title bar can hide a failed, entirely black client surface.
        _checked_rgb(_crop(raw, width, height, client), *client[2:])
    if rect is not None:
        crop = _crop(raw, width, height, rect)
        view = png if crop is raw else _png(crop, *rect[2:])
    created = []

    def write(name, data):
        path = Path(dest) / name
        with path.open("xb") as stream:
            created.append(path)
            stream.write(data)
        return path

    def photo(name, data, w, h):
        return dict(file=name, width=w, height=h, sha256=digest(write(name, data)))

    try:
        record["screenshot"] = main = photo("screenshot.png", png, width, height)
        if view is not None:
            main = photo("view.png", view, *rect[2:])
            record["view"] = dict(main, rect=rect)
        record.update(main)
        write("capture.json", (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode())
        return record
    except Exception:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise


def _capture(api, state, action, opts, dest, origin):
    allowed = {"application", "hwnd", "token", "confirm"}
    if action == "capture_view":
        allowed.update(("region", "control"))
    check(not set(opts) - allowed, "未知截图参数，只有 capture_view 支持 region 或 control")
    if "token" in opts:
        _verify_token(state, opts["token"])
    check(_within(state["client_rect"], [0, 0, state["width"], state["height"]]),
          "客户区坐标异常，请检查 DPI 及窗口状态")
    check(opts.get("hwnd") is not None or state["active"], "前台窗口已切换")
    # 两种截图都会保存整窗，因此要核验整个客户区，避免只核对裁剪范围。
    check(state["enabled"], "请先处理阻塞目标窗口的对话框")
    full_client = api.view_rect(state, {})
    rect = None
    specific_view = action == "capture_view" and ("region" in opts or "control" in opts)
    if action == "capture_view":
        rect = api.view_rect(state, opts) if specific_view else full_client
    raw, flag = api.capture(state)
    utc = datetime.now(timezone.utc).isoformat()
    after = api.inspect(state["hwnd"])
    check(after["token"] == state["token"] and after["active"] == state["active"]
          and api.view_rect(after, {}) == full_client
          and (not specific_view or api.view_rect(after, opts) == rect),
          "截图时焦点、窗口或控件发生变化，请重新读取")
    if "token" in opts:
        _verify_token(after, opts["token"])
    record = {key: state[key] for key in ("hwnd", "pid", "title", "file_version", "window_rect",
              "client_rect", "window_dpi", "process_start_filetime", "active")}
    record.update(origin, action=action, token=_token(state), utc=utc,
                  executable=api.path.name, method="Win32.PrintWindow", print_flags=flag,
                  coordinates="window_physical_pixels", control=opts.get("control"),
                  occlusion_checked=True, occlusion_scope="client",
                  cursor_overlay_added=False, verified_simulation=False)
    return _save_capture(dest, record, raw, rect)


def _dispatch(api, action, opts, dest):
    application = opts.get("application", "psasp")
    origin = dict(application=application,
                  source="PSASP_WINDOW" if application == "psasp" else "EXTERNAL_WINDOW")
    if action == "list_windows":
        return dict(api.windows(), **origin)
    target = opts.get("hwnd")
    if target is None and action in READ:
        target = api.GetForegroundWindow()
        check(target, "无法定位前台窗口，请先选择目标程序")
    h = _integer(target, "hwnd")
    state = api.inspect(h)
    if action in CAPTURE:
        return _capture(api, state, action, opts, dest, origin)
    if action == "controls":
        check(opts.get("hwnd") is not None or state["active"], "前台窗口已切换")
        output = dict(state, token=_token(state), **origin)
        if "match" not in opts and "offset" not in opts:
            return output
        needle = _safe_text(opts.get("match", ""), empty=True).casefold()
        offset = _integer(opts.get("offset", 0), "offset", 0, 65535)
        output["offset"] = offset
        for group in ("controls", "menus"):
            rows = [row for row in state[group] if needle in str(row).casefold()]
            output[group + "_matched"] = len(rows)
            output[group] = rows[offset:offset + 20]
        return output
    token = opts.get("token")
    _verify_token(state, token)
    _consume_token(token)
    if action == "macro":
        return _macro(api, state, opts.get("steps"))
    return dict(_action(api, state, action, opts), verified_simulation=False)


def desktop(action: str, options: dict, dest: Path) -> dict:
    """Inspect a verified PSASP window, issue a scoped action, or save a window capture."""
    check(sys.platform == "win32", "原生窗口操作需要交互式 Windows 桌面")
    check(isinstance(action, str) and action in ACTIONS and isinstance(options, dict),
          "未知桌面操作或参数格式错误")
    application = options.get("application", "psasp")
    check(isinstance(application, str) and application in GUI_APPLICATIONS, "不支持的目标程序")
    if action not in READ:
        check(application == "psasp", "外部程序只允许读取窗口、控件与截图")
        check(os.getenv("PSASP_ALLOW_UI") == "1" and options.get("confirm") is True,
              "操作需本机开启 PSASP_ALLOW_UI=1 并提供 confirm=true")
    with _LOCK:
        path = _target(application)
        if action == "launch":
            check(not set(options) - {"application", "confirm"}, "启动时不接受其他参数")
            try:
                proc = subprocess.Popen([str(path)], cwd=path.parent, env=_sanitize_env(os.environ),
                                        shell=False, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        close_fds=True)
            except OSError as exc:
                if getattr(exc, "winerror", None) == 740:
                    raise Problem(f"{path.name} 需要管理员权限才能启动（WinError 740），请以管理员身份打开 PSASP 后再连接") from exc
                raise
            return dict(status="launched", pid=proc.pid, file_version=_version(path))
        api = _Win(path)
        previous = api.dpi(-4) or api.dpi(-3)
        try:
            check(previous or action == "list_windows", "无法切换到按显示器识别 DPI 的模式，请使用 Windows 10/11")
            return _dispatch(api, action, options, dest)
        finally:
            if previous:
                api.dpi(previous)
