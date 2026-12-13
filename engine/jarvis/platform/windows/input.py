"""SendInput-based InputDriver for Windows."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes as W
from functools import lru_cache

from jarvis.geometry import Rect, normalize_to_virtual_desk
from jarvis.platform.base import InputDriver, MouseButton, WindowInfo
from jarvis.platform.windows import win32
from jarvis.platform.windows.monitors import system_virtual_desktop

# Virtual-key codes by normalised name. Names follow xdotool / computer-use
# conventions as well as common Windows ones.
VK: dict[str, int] = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "control": 0x11, "alt": 0x12, "menu": 0x5D, "apps": 0x5D, "pause": 0x13, "capslock": 0x14,
    "esc": 0x1B, "escape": 0x1B, "space": 0x20, "pageup": 0x21, "pgup": 0x21, "prior": 0x21,
    "pagedown": 0x22, "pgdn": 0x22, "next": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "printscreen": 0x2C, "print": 0x2C, "insert": 0x2D, "delete": 0x2E,
    "del": 0x2E, "win": 0x5B, "super": 0x5B, "meta": 0x5B, "cmd": 0x5B, "lwin": 0x5B, "rwin": 0x5C,
    "numlock": 0x90, "scrolllock": 0x91, "lshift": 0xA0, "rshift": 0xA1, "lctrl": 0xA2, "rctrl": 0xA3,
    "lalt": 0xA4, "ralt": 0xA5,
    "volumemute": 0xAD, "audiovolumemute": 0xAD, "volumedown": 0xAE, "audiolowervolume": 0xAE,
    "volumeup": 0xAF, "audioraisevolume": 0xAF, "nexttrack": 0xB0, "medianext": 0xB0, "audionext": 0xB0,
    "prevtrack": 0xB1, "mediaprev": 0xB1, "audioprev": 0xB1, "mediastop": 0xB2, "audiostop": 0xB2,
    "playpause": 0xB3, "mediaplaypause": 0xB3, "audioplay": 0xB3,
    "semicolon": 0xBA, "plus": 0xBB, "equal": 0xBB, "comma": 0xBC, "minus": 0xBD, "period": 0xBE,
    "slash": 0xBF, "grave": 0xC0, "bracketleft": 0xDB, "backslash": 0xDC, "bracketright": 0xDD,
    "apostrophe": 0xDE,
}  # fmt: skip
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
VK.update({chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)})
VK.update({str(d): 0x30 + d for d in range(10)})
VK.update({f"kp{d}": 0x60 + d for d in range(10)})

_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x90, 0xA3, 0xA5}


def normalize_key_name(name: str) -> str:
    return name.strip().lower().replace("_", "").replace("-", "").replace(" ", "")


def vk_for(name: str) -> int:
    n = normalize_key_name(name)
    if n in VK:
        return VK[n]
    if len(name) == 1:
        res = win32.user32.VkKeyScanW(name)
        if res != -1:
            return res & 0xFF
    raise ValueError(f"unknown key: {name!r}")


def _send(*inputs: win32.INPUT) -> None:
    arr = (win32.INPUT * len(inputs))(*inputs)
    sent = win32.user32.SendInput(len(inputs), arr, ctypes.sizeof(win32.INPUT))
    if sent != len(inputs):
        raise OSError(ctypes.get_last_error(), "SendInput was blocked (UIPI or secure desktop?)")


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> win32.INPUT:
    inp = win32.INPUT(type=win32.INPUT_MOUSE)
    inp.mi = win32.MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, win32.JARVIS_EXTRA_INFO)
    return inp


def _key(vk: int, up: bool, *, scan: int = 0, unicode: bool = False) -> win32.INPUT:
    flags = win32.KEYEVENTF_KEYUP if up else 0
    if unicode:
        flags |= win32.KEYEVENTF_UNICODE
        vk = 0
    else:
        scan = win32.user32.MapVirtualKeyW(vk, 0)  # MAPVK_VK_TO_VSC
        if vk in _EXTENDED:
            flags |= win32.KEYEVENTF_EXTENDEDKEY
    inp = win32.INPUT(type=win32.INPUT_KEYBOARD)
    inp.ki = win32.KEYBDINPUT(vk, scan, flags, 0, win32.JARVIS_EXTRA_INFO)
    return inp


_BUTTON_FLAGS = {
    MouseButton.LEFT: (win32.MOUSEEVENTF_LEFTDOWN, win32.MOUSEEVENTF_LEFTUP),
    MouseButton.RIGHT: (win32.MOUSEEVENTF_RIGHTDOWN, win32.MOUSEEVENTF_RIGHTUP),
    MouseButton.MIDDLE: (win32.MOUSEEVENTF_MIDDLEDOWN, win32.MOUSEEVENTF_MIDDLEUP),
}

_INTEGRITY_HIGH = 0x3000


@lru_cache(maxsize=1)
def _own_integrity() -> int:
    return _process_integrity(win32.kernel32.GetCurrentProcess(), close=False) or 0x2000


def _process_integrity(hproc, close: bool = True) -> int | None:
    token = W.HANDLE()
    try:
        if not win32.advapi32.OpenProcessToken(hproc, win32.TOKEN_QUERY, ctypes.byref(token)):
            return None
        need = W.DWORD()
        win32.advapi32.GetTokenInformation(token, win32.TokenIntegrityLevel, None, 0, ctypes.byref(need))
        buf = ctypes.create_string_buffer(need.value)
        if not win32.advapi32.GetTokenInformation(token, win32.TokenIntegrityLevel, buf, need, ctypes.byref(need)):
            return None
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]  # TOKEN_MANDATORY_LABEL.Label.Sid
        count = win32.advapi32.GetSidSubAuthorityCount(sid)[0]
        return win32.advapi32.GetSidSubAuthority(sid, count - 1)[0]
    finally:
        if token:
            win32.kernel32.CloseHandle(token)
        if close and hproc:
            win32.kernel32.CloseHandle(hproc)


def _window_info(hwnd) -> WindowInfo | None:
    if not hwnd:
        return None
    root = win32.user32.GetAncestor(hwnd, win32.GA_ROOT) or hwnd
    n = win32.user32.GetWindowTextLengthW(root)
    buf = ctypes.create_unicode_buffer(n + 1)
    win32.user32.GetWindowTextW(root, buf, n + 1)
    pid = W.DWORD()
    win32.user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
    proc_name, elevated = "", False
    hproc = win32.kernel32.OpenProcess(win32.PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if hproc:
        size = W.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if win32.kernel32.QueryFullProcessImageNameW(hproc, 0, path, ctypes.byref(size)):
            proc_name = os.path.basename(path.value)
        il = _process_integrity(hproc, close=False)
        elevated = il is not None and il >= _INTEGRITY_HIGH > _own_integrity()
        win32.kernel32.CloseHandle(hproc)
    elif pid.value:
        # cannot even query it: a protected or elevated process
        elevated = _own_integrity() < _INTEGRITY_HIGH
    return WindowInfo(handle=int(root), title=buf.value, process_name=proc_name, pid=pid.value, elevated=elevated)


class WindowsInput(InputDriver):
    def __init__(self) -> None:
        self._vd: Rect = system_virtual_desktop()

    def refresh_layout(self) -> None:
        self._vd = system_virtual_desktop()

    def cursor_position(self) -> tuple[int, int]:
        pt = W.POINT()
        win32.user32.GetCursorPos(ctypes.byref(pt))
        return (pt.x, pt.y)

    def move_to(self, x: int, y: int) -> None:
        nx, ny = normalize_to_virtual_desk(x, y, self._vd)
        flags = win32.MOUSEEVENTF_MOVE | win32.MOUSEEVENTF_ABSOLUTE | win32.MOUSEEVENTF_VIRTUALDESK
        _send(_mouse(flags, nx, ny))

    def button(self, button: MouseButton, down: bool) -> None:
        d, u = _BUTTON_FLAGS[MouseButton(button)]
        _send(_mouse(d if down else u))

    def scroll(self, dx: int, dy: int) -> None:
        events = []
        if dy:
            events.append(_mouse(win32.MOUSEEVENTF_WHEEL, data=dy * win32.WHEEL_DELTA))
        if dx:
            events.append(_mouse(win32.MOUSEEVENTF_HWHEEL, data=dx * win32.WHEEL_DELTA))
        if events:
            _send(*events)

    def key(self, name: str, down: bool) -> None:
        _send(_key(vk_for(name), up=not down))

    def type_char(self, ch: str) -> None:
        if ch in "\r\n":
            self.tap("enter")
            return
        if ch == "\t":
            self.tap("tab")
            return
        units = ch.encode("utf-16-le")
        codes = [int.from_bytes(units[i : i + 2], "little") for i in range(0, len(units), 2)]
        downs = [_key(0, False, scan=c, unicode=True) for c in codes]
        ups = [_key(0, True, scan=c, unicode=True) for c in codes]
        _send(*downs, *ups)

    def tap(self, name: str) -> None:
        vk = vk_for(name)
        _send(_key(vk, up=False), _key(vk, up=True))

    def foreground_window(self) -> WindowInfo | None:
        return _window_info(win32.user32.GetForegroundWindow())

    def window_at(self, x: int, y: int) -> WindowInfo | None:
        return _window_info(win32.user32.WindowFromPoint(W.POINT(x, y)))


def get_clipboard_text() -> str | None:
    u, k = win32.user32, win32.kernel32
    if not u.OpenClipboard(None):
        return None
    try:
        h = u.GetClipboardData(win32.CF_UNICODETEXT)
        if not h:
            return None
        p = k.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    u, k = win32.user32, win32.kernel32
    data = text.encode("utf-16-le") + b"\x00\x00"
    h = k.GlobalAlloc(win32.GMEM_MOVEABLE, len(data))
    if not h:
        return False
    p = k.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    k.GlobalUnlock(h)
    if not u.OpenClipboard(None):
        return False
    try:
        u.EmptyClipboard()
        return bool(u.SetClipboardData(win32.CF_UNICODETEXT, h))
    finally:
        u.CloseClipboard()
