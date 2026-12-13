"""Low-level mouse/keyboard hooks for takeover detection and the kill switch.

Runs on a dedicated thread with its own message loop. Events flagged as
injected (ours or any other software's) are ignored: only physical input
counts as the user taking over. Callbacks run on the hook thread and must be
quick; Windows silently removes a hook that takes longer than
LowLevelHooksTimeout (about 1 s on Windows 11).
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes as W
from typing import Callable

from jarvis.platform.base import InputHooks
from jarvis.platform.windows import win32
from jarvis.safety.takeover import MotionFilter

log = logging.getLogger(__name__)

VK_BACK = 0x08
VK_RETURN = 0x0D
VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
VK_LWIN, VK_RWIN = 0x5B, 0x5C
VK_SHIFTS = {0x10, 0xA0, 0xA1}
WM_KEYUP, WM_SYSKEYUP = 0x0101, 0x0105


def _down(vk: int) -> bool:
    return bool(win32.user32.GetAsyncKeyState(vk) & 0x8000)


class WindowsInputHooks(InputHooks):
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._on_user_input: Callable[[str], None] = lambda kind: None
        self._on_kill: Callable[[], None] = lambda: None
        self._on_resume: Callable[[], None] = lambda: None
        self.on_ptt: Callable[[bool], None] | None = None  # push-to-talk: Shift+Win held
        self._ptt_down = False
        self._motion = MotionFilter(threshold=4, settle=0.3)
        self.last_user_input_at: float = 0.0
        # keep references so ctypes callbacks are not garbage collected
        self._mouse_proc = win32.HOOKPROC(self._mouse_cb)
        self._kbd_proc = win32.HOOKPROC(self._kbd_cb)

    # ------------------------------------------------------------ public
    def start(
        self,
        on_user_input: Callable[[str], None],
        on_kill: Callable[[], None],
        on_resume: Callable[[], None] | None = None,
    ) -> None:
        if self._thread:
            return
        self._on_user_input, self._on_kill = on_user_input, on_kill
        self._on_resume = on_resume or (lambda: None)
        self._thread = threading.Thread(target=self._run, name="jarvis-input-hooks", daemon=True)
        self._thread.start()
        if not self._ready.wait(2.0):
            raise RuntimeError("input hooks failed to start")

    def stop(self) -> None:
        if self._thread_id is not None:
            win32.user32.PostThreadMessageW(self._thread_id, win32.WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(2.0)
        self._thread = None
        self._thread_id = None
        self._ready.clear()

    # ------------------------------------------------------------ thread
    def _run(self) -> None:
        self._thread_id = win32.kernel32.GetCurrentThreadId()
        hmod = win32.kernel32.GetModuleHandleW(None)
        mh = win32.user32.SetWindowsHookExW(win32.WH_MOUSE_LL, self._mouse_proc, hmod, 0)
        kh = win32.user32.SetWindowsHookExW(win32.WH_KEYBOARD_LL, self._kbd_proc, hmod, 0)
        if not mh or not kh:
            log.error("SetWindowsHookExW failed: %s", ctypes.get_last_error())
        self._ready.set()
        msg = W.MSG()
        try:
            while win32.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            if mh:
                win32.user32.UnhookWindowsHookEx(mh)
            if kh:
                win32.user32.UnhookWindowsHookEx(kh)

    def _mouse_cb(self, code: int, wparam: int, lparam: int) -> int:
        try:
            if code >= 0:
                info = ctypes.cast(lparam, ctypes.POINTER(win32.MSLLHOOKSTRUCT)).contents
                injected = info.flags & (win32.LLMHF_INJECTED | win32.LLMHF_LOWER_IL_INJECTED)
                if injected:
                    if wparam == win32.WM_MOUSEMOVE:
                        self._motion.injected()
                elif wparam == win32.WM_MOUSEMOVE:
                    if self._motion.feed(info.pt.x, info.pt.y, time.monotonic()):
                        self._fire("mouse")
                else:  # physical click or wheel: always a takeover
                    self._fire("mouse")
        except Exception:  # never let an exception escape into the OS
            log.exception("mouse hook")
        return win32.user32.CallNextHookEx(None, code, wparam, lparam)

    def _kbd_cb(self, code: int, wparam: int, lparam: int) -> int:
        try:
            if code >= 0:
                info = ctypes.cast(lparam, ctypes.POINTER(win32.KBDLLHOOKSTRUCT)).contents
                injected = info.flags & (win32.LLKHF_INJECTED | win32.LLKHF_LOWER_IL_INJECTED)
                if not injected and self.on_ptt is not None:
                    self._track_ptt(info.vkCode, wparam)
                if not injected and wparam in (win32.WM_KEYDOWN, win32.WM_SYSKEYDOWN):
                    combo = _down(VK_CONTROL) and _down(VK_MENU)
                    if info.vkCode == VK_BACK and combo and _down(VK_SHIFT):
                        self._on_kill()
                    elif info.vkCode == VK_RETURN and combo and not _down(VK_SHIFT):
                        self._on_resume()
                    else:
                        self._fire("keyboard")
        except Exception:
            log.exception("keyboard hook")
        return win32.user32.CallNextHookEx(None, code, wparam, lparam)

    def _track_ptt(self, vk: int, wparam: int) -> None:
        """Push-to-talk while Shift+Win are held. Any third key (Shift+Win+S for the
        snipping tool, Shift+Win+arrow to move a window) means it was a Windows
        shortcut, not talking: end the turn, which then transcribes to nothing."""
        is_win, is_shift = vk in (VK_LWIN, VK_RWIN), vk in VK_SHIFTS
        if not (is_win or is_shift):
            if self._ptt_down and wparam in (win32.WM_KEYDOWN, win32.WM_SYSKEYDOWN):
                self._ptt_down = False
                self.on_ptt(False)
            return
        if wparam in (win32.WM_KEYDOWN, win32.WM_SYSKEYDOWN):
            other = _down(VK_SHIFT) if is_win else (_down(VK_LWIN) or _down(VK_RWIN))
            if other and not self._ptt_down:
                self._ptt_down = True
                self.on_ptt(True)
        elif wparam in (WM_KEYUP, WM_SYSKEYUP) and self._ptt_down:
            self._ptt_down = False
            self.on_ptt(False)

    def _fire(self, kind: str) -> None:
        self.last_user_input_at = time.monotonic()
        self._on_user_input(kind)
