from __future__ import annotations

import ctypes
from ctypes import wintypes as W

from jarvis.geometry import Monitor, Rect, virtual_desktop
from jarvis.platform.windows import win32


def enumerate_monitors() -> list[Monitor]:
    """All monitors in physical pixels, ids assigned left-to-right then top-to-bottom."""
    found: list[tuple[Rect, float, bool, str]] = []

    def _cb(hmon, _hdc, _rect, _lparam):
        info = win32.MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if win32.user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            dx, dy = W.UINT(96), W.UINT(96)
            win32.shcore.GetDpiForMonitor(hmon, win32.MDT_EFFECTIVE_DPI, ctypes.byref(dx), ctypes.byref(dy))
            found.append(
                (
                    Rect(r.left, r.top, r.right - r.left, r.bottom - r.top),
                    dx.value / 96.0,
                    bool(info.dwFlags & win32.MONITORINFOF_PRIMARY),
                    info.szDevice,
                )
            )
        return True

    win32.user32.EnumDisplayMonitors(None, None, win32.MONITORENUMPROC(_cb), 0)
    found.sort(key=lambda f: (f[0].left, f[0].top))
    return [Monitor(id=i, rect=r, dpi_scale=s, primary=p, name=n) for i, (r, s, p, n) in enumerate(found)]


def system_virtual_desktop() -> Rect:
    u = win32.user32
    return Rect(
        u.GetSystemMetrics(win32.SM_XVIRTUALSCREEN),
        u.GetSystemMetrics(win32.SM_YVIRTUALSCREEN),
        u.GetSystemMetrics(win32.SM_CXVIRTUALSCREEN),
        u.GetSystemMetrics(win32.SM_CYVIRTUALSCREEN),
    )


def monitor_at(monitors: list[Monitor], x: int, y: int) -> Monitor:
    for m in monitors:
        if m.rect.contains(x, y):
            return m
    # off-screen point: nearest monitor by center distance
    return min(monitors, key=lambda m: (m.rect.center[0] - x) ** 2 + (m.rect.center[1] - y) ** 2)


__all__ = ["enumerate_monitors", "system_virtual_desktop", "monitor_at", "virtual_desktop"]
