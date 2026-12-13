"""browser_* tools: DOM perception in the user's own Chrome, real visible input."""

from __future__ import annotations

import asyncio
from urllib.parse import urlparse

from jarvis.actuators.browser import find_uid_line, lines_around, map_to_screen, snapshot_flags
from jarvis.brain.computer import ComputerTools, ToolError, ToolOutput
from jarvis.safety.policy import ActionContext

BROWSER_PROCESSES = {"chrome.exe", "msedge.exe", "brave.exe"}


class BrowserTools:
    def __init__(self, bridge, pane_finder, computer: ComputerTools) -> None:
        self.bridge = bridge
        self.pane_finder = pane_finder  # .content_pane(hwnd) -> Rect | None
        self.computer = computer

    @property
    def act(self):
        return self.computer.act

    async def _call(self, coro):
        try:
            return await coro
        except (RuntimeError, ValueError, KeyError) as e:
            raise ToolError(str(e)) from e

    async def snapshot(self) -> ToolOutput:
        text = await self._call(self.bridge.snapshot())
        note = ""
        if snapshot_flags(text)["captcha"]:
            note = ("\n\nThis page appears to contain a CAPTCHA or bot check. Do not interact with it: call "
                    "handoff_to_user.")
        return ToolOutput.text("Page structure (use uid values with browser_click / browser_type):\n" + text + note)

    async def _screen_point(self, uid: str):
        rect = await self._call(self.bridge.rect(uid))
        fg = self.act.driver.foreground_window()
        if fg is None or fg.process_name.lower() not in BROWSER_PROCESSES:
            raise ToolError("Chrome is not the foreground window. Bring it to the front first (e.g. click it).")
        if hasattr(self.bridge, "hit_test"):
            hit = await self._call(self.bridge.hit_test(uid))
            if not hit.get("top", True):
                raise ToolError("That element is inside a frame; use a screenshot and click it there instead.")
            if not hit.get("visible", True):
                raise ToolError("That tab isn't the visible one. Switch to it first.")
            title = (hit.get("title") or "").strip()
            if title and title[:40].lower() not in fg.title.lower():
                raise ToolError(f"The page '{title[:60]}' isn't the tab showing in the browser window.")
            if not hit.get("ok", True):
                raise ToolError(f"Something else is covering that element ({hit.get('hit', '?')}); "
                                "take a fresh snapshot or a screenshot.")  # fmt: skip
        pane = await asyncio.to_thread(self.pane_finder.content_pane, fg.handle)
        if pane is None:
            raise ToolError("Couldn't locate the page area of the browser window; use a screenshot instead.")
        pt = map_to_screen(rect, pane)
        if pt is None:
            raise ToolError(f"Element {uid} is not visible on screen; scroll to it or take a snapshot again.")
        return rect, pt

    async def _gate(self, tool: str, uid: str, text: str = "", is_secret: bool = False, key: str = ""):
        role, name = find_uid_line(self.bridge.last_snapshot, uid) or ("element", "")
        frames = await self.bridge.frame_urls()
        ctx = ActionContext(tool=tool, target_name=name, target_role="textbox" if role == "textbox" else role,
                            frame_urls=frames, text=text, key=key, is_password=is_secret,
                            nearby_text=lines_around(self.bridge.last_snapshot, uid))  # fmt: skip
        label = f"the '{name}' {role}" if name else f"element {uid}"
        verb = {"click": "click", "type_text": "type into", "key": "press Enter in"}[tool]
        await self.computer.gate.check(ctx, f"Allow Jarvis to {verb} {label}?")
        return label

    async def click(self, uid: str) -> ToolOutput:
        label = await self._gate("click", uid)
        self.computer.control.check()
        _, pt = await self._screen_point(uid)
        await asyncio.to_thread(self.act.click, *pt)
        self.computer._done()
        return ToolOutput.text(f"Clicked {label}.")

    async def type(self, uid: str, text: str, submit: bool = False) -> ToolOutput:
        rect = await self._call(self.bridge.rect(uid))
        label = await self._gate("type_text", uid, text=text, is_secret=rect.is_secret_field)
        if submit:
            await self._gate("key", uid, key="enter")
        self.computer.control.check()
        _, pt = await self._screen_point(uid)
        await asyncio.to_thread(self.act.click, *pt)
        if hasattr(self.bridge, "has_focus") and not await self._call(self.bridge.has_focus(uid)):
            # keystrokes outside the field would be site shortcuts (in Gmail, "#" deletes)
            raise ToolError("The text field didn't get focus, so nothing was typed. Take a fresh snapshot.")
        await asyncio.to_thread(self.act.key_combo, "ctrl+a")
        await asyncio.to_thread(self.act.type_text, text)
        if submit:
            await asyncio.to_thread(self.act.key_combo, "Return")
        self.computer._done()
        return ToolOutput.text(f"Typed into {label}{' and pressed Enter' if submit else ''}.")

    async def navigate(self, url: str) -> ToolOutput:
        if urlparse(url).scheme.lower() not in ("http", "https"):
            raise ToolError("browser_navigate only opens http and https addresses")
        self.computer.control.check()
        await self._call(self.bridge.navigate(url))
        return ToolOutput.text(f"Navigated to {url}. Take a browser_snapshot to see the page.")

    async def run(self, name: str, inp: dict) -> ToolOutput:
        match name:
            case "browser_snapshot":
                return await self.snapshot()
            case "browser_click":
                return await self.click(str(inp.get("uid", "")))
            case "browser_type":
                return await self.type(str(inp.get("uid", "")), str(inp.get("text", "")), bool(inp.get("submit")))
            case "browser_navigate":
                return await self.navigate(str(inp.get("url", "")))
        raise ToolError(f"unknown browser tool {name}")


BROWSER_TOOL_NAMES = frozenset({"browser_snapshot", "browser_click", "browser_type", "browser_navigate"})
