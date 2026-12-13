"""Minimal UI Automation reader for the risk policy: element at a point and
the focused element. The full UIA layer (snapshots, actions) is Phase 6.

All COM calls run on one dedicated thread that called CoInitialize.
"""

from __future__ import annotations

import concurrent.futures
import ctypes
import logging
from ctypes import wintypes as W

from jarvis.geometry import Rect
from jarvis.safety.inspect import UNKNOWN, TargetInfo

log = logging.getLogger(__name__)

CONTROL_TYPES = {
    50000: "button", 50001: "calendar", 50002: "checkbox", 50003: "combobox", 50004: "edit",
    50005: "link", 50006: "image", 50007: "listitem", 50008: "list", 50009: "menu", 50010: "menubar",
    50011: "menuitem", 50012: "progressbar", 50013: "radio", 50014: "scrollbar", 50015: "slider",
    50016: "spinner", 50017: "statusbar", 50018: "tab", 50019: "tabitem", 50020: "text", 50021: "toolbar",
    50022: "tooltip", 50023: "tree", 50024: "treeitem", 50025: "custom", 50026: "group", 50027: "thumb",
    50028: "datagrid", 50029: "dataitem", 50030: "document", 50031: "splitbutton", 50032: "window",
    50033: "pane", 50034: "header", 50035: "headeritem", 50036: "table", 50037: "titlebar", 50038: "separator",
}  # fmt: skip


class UIAInspector:
    def __init__(self, ancestors: int = 4, timeout: float = 1.5) -> None:
        self._ancestors = ancestors
        self._timeout = timeout
        self._pool = concurrent.futures.ThreadPoolExecutor(1, "jarvis-uia", initializer=self._init)
        self._uia = None
        self._mod = None

    def _init(self) -> None:
        import comtypes
        import comtypes.client

        comtypes.CoInitializeEx(comtypes.COINIT_APARTMENTTHREADED)
        self._mod = comtypes.client.GetModule("UIAutomationCore.dll")
        self._uia = comtypes.client.CreateObject(self._mod.CUIAutomation, interface=self._mod.IUIAutomation)

    def _run(self, fn, *args) -> TargetInfo | None:
        try:
            return self._pool.submit(fn, *args).result(self._timeout)
        except concurrent.futures.TimeoutError:
            # a hung target app blocks the COM thread; start a fresh one so later queries aren't stuck behind it
            log.warning("UIA query timed out; restarting the UIA thread")
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = concurrent.futures.ThreadPoolExecutor(1, "jarvis-uia", initializer=self._init)
            return UNKNOWN
        except Exception as e:
            log.debug("UIA query failed: %s", e)
            return UNKNOWN

    def at(self, x: int, y: int) -> TargetInfo | None:
        return self._run(self._at, x, y)

    def focused(self) -> TargetInfo | None:
        return self._run(self._focused)

    # ---------------------------------------------------------- COM thread
    def _at(self, x: int, y: int) -> TargetInfo | None:
        el = self._uia.ElementFromPoint(W.POINT(x, y))
        return self._describe(el)

    def _focused(self) -> TargetInfo | None:
        return self._describe(self._uia.GetFocusedElement())

    def _describe(self, el) -> TargetInfo | None:
        if not el:
            return None
        r = el.CurrentBoundingRectangle
        rect = Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)
        names: list[str] = []
        walker = self._uia.ControlViewWalker
        parent = el
        for _ in range(self._ancestors):
            try:
                parent = walker.GetParentElement(parent)
            except Exception:
                break
            if not parent:
                break
            n = (parent.CurrentName or "").strip()
            if n and n not in names:
                names.append(n)
        return TargetInfo(
            name=(el.CurrentName or "").strip()[:200],
            role=CONTROL_TYPES.get(el.CurrentControlType, "element"),
            is_password=bool(el.CurrentIsPassword),
            nearby_text=" | ".join(names)[:500],
            rect=rect,
        )


__all__ = ["UIAInspector", "ctypes"]
