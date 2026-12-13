"""Native fallback for confirmation and handoff cards when no shell is connected
(e.g. Claude Code mode without the overlay). A system dialog that only a real
click answers; nothing on the engine API can answer it."""

from __future__ import annotations

import ctypes
from ctypes import wintypes as W

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.MessageBoxW.argtypes = [W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT]
_user32.MessageBoxW.restype = ctypes.c_int

MB_OKCANCEL, MB_YESNO = 0x01, 0x04
MB_ICONWARNING, MB_ICONQUESTION, MB_ICONINFORMATION = 0x30, 0x20, 0x40
MB_DEFBUTTON2 = 0x100
MB_SYSTEMMODAL, MB_SETFOREGROUND, MB_TOPMOST = 0x1000, 0x10000, 0x40000
IDOK, IDYES = 1, 6


def native_prompt(kind: str, title: str, body: str = "") -> str:
    text = title if not body else f"{title}\n\n{body}"
    flags = MB_SYSTEMMODAL | MB_SETFOREGROUND | MB_TOPMOST
    if kind == "confirm":
        # default button is No: a stray Enter must not approve
        r = _user32.MessageBoxW(None, text, "Jarvis: confirm", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | flags)
        return "yes" if r == IDYES else "no"
    if kind == "handoff":
        r = _user32.MessageBoxW(None, f"{text}\n\nPress OK when you're done.", "Jarvis: your turn",
                                MB_OKCANCEL | MB_ICONINFORMATION | flags)  # fmt: skip
        return "done" if r == IDOK else "cancel"
    _user32.MessageBoxW(None, f"{text}\n\nAnswer in the Jarvis panel, or tell Claude.", "Jarvis",
                        MB_OKCANCEL | MB_ICONQUESTION | flags)  # fmt: skip
    return "cancel"


CONSENT_TEXT = (
    "Jarvis will move your real mouse and type on your real keyboard to do what you ask.\n\n"
    "- Touch the mouse or keyboard at any time to take over; press Ctrl+Alt+Enter to let it continue.\n"
    "- Ctrl+Alt+Shift+Backspace stops it immediately.\n"
    "- It asks before buying, sending, deleting or installing anything, and hands passwords, codes and "
    "CAPTCHAs to you.\n"
    "- Screenshots of your screen are sent to Anthropic's API to decide what to do.\n\n"
    "Allow Jarvis to control this computer?"
)


def native_consent() -> bool:
    flags = MB_SYSTEMMODAL | MB_SETFOREGROUND | MB_TOPMOST
    r = _user32.MessageBoxW(None, CONSENT_TEXT, "Jarvis: first-run consent", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | flags)
    return r == IDYES
