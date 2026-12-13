"""UI Automation snapshot and actions for native apps.

uia_snapshot lists the interactive elements of a window as a compact numbered
list; uia_act targets them by number. Element references live on the UIA COM
thread and are only valid until the next snapshot.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from ctypes import wintypes as W

from jarvis.geometry import Rect
from jarvis.platform.windows.uia_inspect import CONTROL_TYPES, UIAInspector

log = logging.getLogger(__name__)

# property ids
P_RECT, P_CTRL, P_NAME, P_FOCUS, P_ENABLED, P_PASSWORD, P_OFFSCREEN, P_VALUE = (
    30001, 30003, 30005, 30008, 30010, 30019, 30022, 30045)  # fmt: skip
P_TOGGLE_STATE, P_EXPAND_STATE = 30086, 30070
P_HAS_EXPAND, P_HAS_TOGGLE = 30028, 30041  # Is<Pattern>PatternAvailable
# pattern ids
PAT_INVOKE, PAT_VALUE, PAT_EXPAND, PAT_TOGGLE, PAT_SELECTION_ITEM = 10000, 10002, 10005, 10015, 10010
TREE_SCOPE_DESCENDANTS = 4

INTERACTIVE = {
    "button", "checkbox", "combobox", "edit", "link", "listitem", "menuitem", "radio", "slider", "spinner",
    "tabitem", "treeitem", "splitbutton", "dataitem", "headeritem", "document", "hyperlink",
}  # fmt: skip


@dataclass
class UiaElement:
    id: int
    name: str
    role: str
    rect: Rect
    focused: bool
    enabled: bool
    is_password: bool
    value: str
    toggle: str  # "", "on", "off", "mixed"
    expanded: str  # "", "expanded", "collapsed"

    def line(self, to_image=None) -> str:
        cx, cy = self.rect.center
        if to_image:
            cx, cy = to_image(cx, cy)
        bits = [f"[{self.id}] {self.role}"]
        bits.append(f'"{self.name}"' if self.name else "(no name)")
        if self.value and not self.is_password:
            bits.append(f'value="{self.value[:60]}"')
        if self.is_password:
            bits.append("password")
        if self.toggle:
            bits.append(self.toggle)
        if self.expanded:
            bits.append(self.expanded)
        if self.focused:
            bits.append("focused")
        if not self.enabled:
            bits.append("disabled")
        bits.append(f"at ({cx},{cy})")
        return " ".join(bits)


class UIATree(UIAInspector):
    """Adds snapshot/act on top of the point/focus inspector (same COM thread)."""

    def __init__(self, max_elements: int = 250) -> None:
        super().__init__()
        self.max_elements = max_elements
        self._refs: list = []  # COM elements from the last snapshot, index = id - 1
        self.last: list[UiaElement] = []

    # ---------------------------------------------------------- public (any thread)
    def snapshot(self, hwnd: int | None = None) -> tuple[str, list[UiaElement]]:
        res = self._pool.submit(self._snapshot, hwnd).result(10)
        self.last = res[1]
        return res

    def element_rect(self, eid: int) -> Rect | None:
        return self._pool.submit(self._current_rect, eid).result(3)

    def pattern_action(self, eid: int, action: str, value: str = "") -> str:
        return self._pool.submit(self._pattern_action, eid, action, value).result(5)

    # ---------------------------------------------------------- COM thread
    def _snapshot(self, hwnd: int | None) -> tuple[str, list[UiaElement]]:
        uia = self._uia
        root = uia.ElementFromHandle(W.HWND(hwnd)) if hwnd else uia.GetFocusedElement()
        if not hwnd:
            # climb from the focused element to its top-level window
            walker = uia.ControlViewWalker
            desktop = uia.GetRootElement()
            node = root
            while node:
                parent = walker.GetParentElement(node)
                if not parent or uia.CompareElements(parent, desktop):
                    break
                node = parent
            root = node
        title = root.CurrentName or ""
        cache = uia.CreateCacheRequest()
        for pid in (P_RECT, P_CTRL, P_NAME, P_FOCUS, P_ENABLED, P_PASSWORD, P_OFFSCREEN, P_VALUE, P_TOGGLE_STATE,
                    P_EXPAND_STATE, P_HAS_EXPAND, P_HAS_TOGGLE):  # fmt: skip
            cache.AddProperty(pid)
        found = root.FindAllBuildCache(TREE_SCOPE_DESCENDANTS, uia.ControlViewCondition, cache)
        elements: list[UiaElement] = []
        refs: list = []
        for i in range(found.Length):
            el = found.GetElement(i)
            try:
                role = CONTROL_TYPES.get(el.CachedControlType, "element")
                if role not in INTERACTIVE or el.CachedIsOffscreen:
                    continue
                r = el.CachedBoundingRectangle
                if r.right - r.left < 2 or r.bottom - r.top < 2:
                    continue
                name = (el.CachedName or "").strip().replace("\n", " ")[:80]
                value = _cached_str(el, P_VALUE)
                toggle = expanded = ""
                if _cached_bool(el, P_HAS_TOGGLE):
                    toggle = {0: "off", 1: "on", 2: "mixed"}.get(_cached_int(el, P_TOGGLE_STATE), "")
                if _cached_bool(el, P_HAS_EXPAND):
                    expanded = {0: "collapsed", 1: "expanded", 2: "expanded"}.get(_cached_int(el, P_EXPAND_STATE), "")
                refs.append(el)
                elements.append(
                    UiaElement(
                        id=len(refs), name=name, role=role,
                        rect=Rect(r.left, r.top, r.right - r.left, r.bottom - r.top),
                        focused=bool(el.CachedHasKeyboardFocus), enabled=bool(el.CachedIsEnabled),
                        is_password=bool(el.CachedIsPassword), value=value, toggle=toggle, expanded=expanded,
                    )
                )  # fmt: skip
            except Exception as e:  # elements can vanish mid-walk
                log.debug("skipping element: %s", e)
            if len(elements) >= self.max_elements:
                break
        self._refs = refs
        return title, elements

    def _ref(self, eid: int):
        if not 1 <= eid <= len(self._refs):
            raise ValueError(f"no element [{eid}] in the last snapshot; take a new uia_snapshot")
        return self._refs[eid - 1]

    def _current_rect(self, eid: int) -> Rect | None:
        try:
            r = self._ref(eid).CurrentBoundingRectangle
            return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)
        except ValueError:
            raise
        except Exception:
            return None

    def _pattern_action(self, eid: int, action: str, value: str) -> str:
        el = self._ref(eid)
        mod = self._mod
        if action == "invoke":
            p = el.GetCurrentPattern(PAT_INVOKE)
            if not p:
                raise ValueError("this element can't be invoked; use click")
            p.QueryInterface(mod.IUIAutomationInvokePattern).Invoke()
            return "invoked"
        if action == "set_value":
            p = el.GetCurrentPattern(PAT_VALUE)
            if not p:
                raise ValueError("this element has no value to set; click it and type instead")
            p.QueryInterface(mod.IUIAutomationValuePattern).SetValue(value)
            return "value set"
        if action == "toggle":
            p = el.GetCurrentPattern(PAT_TOGGLE)
            if not p:
                raise ValueError("this element can't be toggled; use click")
            p.QueryInterface(mod.IUIAutomationTogglePattern).Toggle()
            return "toggled"
        if action in ("expand", "collapse"):
            p = el.GetCurrentPattern(PAT_EXPAND)
            if not p:
                raise ValueError("this element can't expand or collapse; use click")
            ec = p.QueryInterface(mod.IUIAutomationExpandCollapsePattern)
            ec.Expand() if action == "expand" else ec.Collapse()
            return action + "ed"
        if action == "select":
            p = el.GetCurrentPattern(PAT_SELECTION_ITEM)
            if not p:
                raise ValueError("this element can't be selected; use click")
            p.QueryInterface(mod.IUIAutomationSelectionItemPattern).Select()
            return "selected"
        if action == "focus":
            el.SetFocus()
            return "focused"
        raise ValueError(f"unknown action {action}")


    def content_pane(self, hwnd: int) -> Rect | None:
        """Screen rect of a browser window's web content (the UIA Document element)."""
        return self._pool.submit(self._content_pane, hwnd).result(5)

    def _content_pane(self, hwnd: int) -> Rect | None:
        uia = self._uia
        root = uia.ElementFromHandle(W.HWND(hwnd))
        doc = root.FindFirst(TREE_SCOPE_DESCENDANTS, uia.CreatePropertyCondition(P_CTRL, 50030))  # Document
        if not doc:
            return None
        r = doc.CurrentBoundingRectangle
        return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)


def _cached_str(el, pid: int) -> str:
    try:
        v = el.GetCachedPropertyValue(pid)
        return str(v).strip()[:200] if isinstance(v, str) else ""
    except Exception:
        return ""


def _cached_int(el, pid: int) -> int:
    try:
        v = el.GetCachedPropertyValue(pid)
        return int(v) if isinstance(v, int) else -1
    except Exception:
        return -1


def _cached_bool(el, pid: int) -> bool:
    try:
        return el.GetCachedPropertyValue(pid) is True
    except Exception:
        return False

