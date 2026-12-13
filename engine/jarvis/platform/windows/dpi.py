from __future__ import annotations

import logging

from jarvis.platform.windows import win32

log = logging.getLogger(__name__)

_DPI_AWARENESS_PER_MONITOR_AWARE = 2
_done = False


def ensure_dpi_aware() -> bool:
    """Set per-monitor-v2 DPI awareness once. Returns True if the process is
    per-monitor aware afterwards (it may already have been set by a manifest)."""
    global _done
    if not _done:
        _done = True
        if not win32.user32.SetProcessDpiAwarenessContext(win32.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
            # ERROR_ACCESS_DENIED means it was already set, which is fine if it is per-monitor
            log.debug("SetProcessDpiAwarenessContext failed (already set?)")
    return is_per_monitor_aware()


def is_per_monitor_aware() -> bool:
    ctx = win32.user32.GetThreadDpiAwarenessContext()
    return win32.user32.GetAwarenessFromDpiAwarenessContext(ctx) == _DPI_AWARENESS_PER_MONITOR_AWARE
