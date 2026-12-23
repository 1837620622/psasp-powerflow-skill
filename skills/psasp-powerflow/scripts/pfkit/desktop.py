"""PSASP's Windows desktop. 传康Kk. No desktop-wide input or screen capture."""
from __future__ import annotations

import ctypes as c
import os
import struct
import subprocess
import sys
import threading
import time
import zlib
from ctypes import wintypes as w
from pathlib import Path

from .common import Problem, check, digest, env_path, fingerprint

READ = {"list_windows", "controls", "screenshot"}
EDIT = {"invoke", "click", "click_at", "menu", "select", "set_text"}
ACTIONS = READ | EDIT | {"launch", "macro"}
_LOCK = threading.Lock()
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


def _target():
    raw = os.getenv("PSASP_UI_EXE", "")
    check(raw and not raw.startswith(("\\", "//")), "请设置 PSASP_UI_EXE，指向本机 PSASP.exe")
    path = env_path("PSASP_UI_EXE")
    check(path and path.is_file() and path.name.lower().startswith("psasp")
          and path.suffix.lower() == ".exe" and not str(path).startswith(("\\", "//")),
          "只允许已配置的本机 PSASP 图形程序")
    pinned = os.getenv("PSASP_UI_SHA256")
    if pinned:
        check(digest(path) == pinned.lower(), "PSASP 程序摘要与本机配置不符")
    return path


def _chunk(kind, raw):
    return (struct.pack(">I", len(raw)) + kind + raw
            + struct.pack(">I", zlib.crc32(kind + raw)))


def _png(bgra, width, height):
    """Encode an unscaled 32-bit top-down Win32 DIB, discarding padding bytes."""
    check(len(bgra) == width * height * 4 and width > 0 and height > 0, "窗口像素长度异常")
    rgb = bytearray(width * height * 3)
    for i in range(3):
        rgb[i::3] = bgra[2 - i::4]
    check(rgb != rgb[:3] * (width * height), "窗口返回纯色画面，未保存截图")
    stride = 3 * width
    comp = zlib.compressobj(level=5)
    rows = [comp.compress(b"\0" + rgb[j:j+stride]) for j in range(0, len(rgb), stride)]
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", head)
            + _chunk(b"IDAT", b"".join(rows) + comp.flush()) + _chunk(b"IEND", b""))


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
    if cls == "static":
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
        if hasattr(u, "SetThreadDpiAwarenessContext"):
            signatures.append((u, "SetThreadDpiAwarenessContext", ptr, ptr))
        for lib, name, ret, *args in signatures:
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, ret
            setattr(self, name, fn)
        self.dpi = getattr(self, "SetThreadDpiAwarenessContext", lambda ctx: None)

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
            if Path(s.value) != self.path:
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

    def windows(self):
        result = []
        for h in self._enumerate():
            if self.IsWindowVisible(h) and (identity := self._identity(h)):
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
              and not self.IsIconic(h) and not self.IsHungAppWindow(h),
              "需选择可见、未最小化且有响应的顶层窗口")
        identity = self._identity(h)
        check(identity, "窗口不属于获准的 PSASP 程序")
        return identity

    def inspect(self, h):
        identity = self._assert_window(h)
        x, y, width, height = self._rect(h)
        controls = []
        for child in self._enumerate(h):
            if not self.IsWindowVisible(child) or self._pid(child) != identity[0]:
                continue
            cls = self._label(child, cls=True)
            role = _role(cls, self.GetWindowLongW(child, GWL_STYLE))
            left, top, cw, ch = self._rect(child)
            label = self._text(child) if role in {"label", "button", "combo"} else ""
            controls.append(dict(control=child, role=role, win_class=cls, label=label,
                                 enabled=bool(self.IsWindowEnabled(child)),
                                 rect=[left-x, top-y, cw, ch]))
            check(len(controls) <= 1500, "可见控件过多，请单独打开作业窗口")
        payload = dict(hwnd=h, pid=identity[0], title=self._label(h), file_version=self.version,
                       width=width, height=height, controls=controls,
                       enabled=bool(self.IsWindowEnabled(h)),
                       menus=list(self._menu(self.GetMenu(h))))
        check(self._identity(h) == identity, "窗口已切换")
        payload["token"] = fingerprint([payload, identity[1]])[:24]
        payload["active"] = h == self.GetForegroundWindow()
        return payload


    def capture(self, h):
        identity = self._assert_window(h)
        size = self._rect(h)[2:]
        width, height = size
        check(width >= 8 and height >= 8 and width * height <= 33_554_432, "窗口尺寸异常")
        src = self.GetWindowDC(h)
        check(src, "无法读取 PSASP 窗口")
        dc = bitmap = prev = None
        try:
            dc = self.CreateCompatibleDC(src)
            bitmap = self.CreateCompatibleBitmap(src, width, height)
            check(dc and bitmap, "无法分配截图缓冲区")
            prev = self.SelectObject(dc, bitmap)
            check(prev, "无法初始化截图")
            # PrintWindow targets this HWND, never another application's pixels.
            self._send(h, 0, 0, 0)
            check(self.PrintWindow(h, dc, 2) or self.PrintWindow(h, dc, 0),
                  "PSASP 未返回窗口图像")
            self.SelectObject(dc, prev)
            prev = None
            header = c.create_string_buffer(struct.pack(
                "<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0))
            buf = c.create_string_buffer(width * height * 4)
            lines = self.GetDIBits(dc, bitmap, 0, height, buf, header, 0)
            check(lines == height, "截图数据不完整")
            check(self._assert_window(h) == identity and self._rect(h)[2:] == size,
                  "截图时窗口发生变化，已放弃保存")
            return _png(buf.raw, width, height), size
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
              and self._assert_window(h)[0] == pid, "焦点已变更或存在弹窗，请重新读取控件")
        if action == "menu":
            cmd = _integer(op.get("command"), "command", 1, 0xEFFF)
            choices = [m for m in state["menus"] if m["command"] == cmd and m["enabled"]]
            check(len(choices) == 1, "该命令未出现在本窗口中，或菜单项不可用、不唯一")
            self._post(h, WM_COMMAND, cmd, 0)
            return dict(status="queued", item=choices[0]["path"])
        if action == "click_at":
            x = _integer(op.get("x"), "x", 0, state["width"] - 1)
            y = _integer(op.get("y"), "y", 0, state["height"] - 1)
            left, top, width, height = self._rect(h)
            check([width, height] == [state["width"], state["height"]], "窗口尺寸已变更")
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
                    check(now["pid"] == state["pid"] and now["enabled"] and now["active"],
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


def _dispatch(api, action, opts, dest):
    if action == "list_windows":
        return api.windows()
    h = _integer(opts.get("hwnd"), "hwnd")
    if action == "screenshot":
        path = Path(dest) / "screenshot.png"
        raw, size = api.capture(h)
        with path.open("xb") as stream:
            stream.write(raw)
        return dict(hwnd=h, file=path.name, width=size[0], height=size[1], sha256=digest(path),
                    source="PSASP_WINDOW", verified_simulation=False)
    state = api.inspect(h)
    if action == "controls":
        if "match" not in opts and "offset" not in opts:
            return state
        needle = _safe_text(opts.get("match", ""), empty=True).casefold()
        offset = _integer(opts.get("offset", 0), "offset", 0, 65535)
        output = dict(state, offset=offset)
        for group in ("controls", "menus"):
            rows = [row for row in state[group] if needle in str(row).casefold()]
            output[group + "_matched"] = len(rows)
            output[group] = rows[offset:offset + 20]
        return output
    check(opts.get("token") == state["token"], "控件快照已变更，请重新获取 controls")
    if action == "macro":
        return _macro(api, state, opts.get("steps"))
    return dict(_action(api, state, action, opts), verified_simulation=False)


def desktop(action: str, options: dict, dest: Path) -> dict:
    """Inspect a verified PSASP window, issue a scoped action, or save a window capture."""
    check(sys.platform == "win32", "原生窗口操作需要交互式 Windows 桌面")
    check(isinstance(action, str) and action in ACTIONS and isinstance(options, dict),
          "未知桌面操作或参数格式错误")
    if action not in READ:
        check(os.getenv("PSASP_ALLOW_UI") == "1" and options.get("confirm") is True,
              "操作需本机开启 PSASP_ALLOW_UI=1 并提供 confirm=true")
    with _LOCK:
        path = _target()
        if action == "launch":
            check(not set(options) - {"confirm"}, "启动时不接受其他参数")
            proc = subprocess.Popen([str(path)], cwd=path.parent, shell=False,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, close_fds=True)
            return dict(status="launched", pid=proc.pid, file_version=_version(path))
        api = _Win(path)
        previous = api.dpi(-4)
        try:
            return _dispatch(api, action, options, dest)
        finally:
            if previous:
                api.dpi(previous)
