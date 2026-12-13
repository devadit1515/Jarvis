"""Browser layer: perceive through the DOM, act with real input.

Attaches to the user's own Chrome (default profile) through chrome-devtools-mcp
--autoConnect, run as a child MCP server. The user enables remote debugging
once at chrome://inspect/#remote-debugging (Chrome 144+). Chrome is never
launched with --remote-debugging-port on the default profile.

Element rectangles come from the DOM; the content pane's screen rectangle
comes from UI Automation; the real cursor then clicks the mapped point.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import shutil
from dataclasses import dataclass
from typing import Any

from jarvis.geometry import Rect

log = logging.getLogger(__name__)

SNAPSHOT_MAX_CHARS = 14000
CHROME_DEVTOOLS_MCP = "chrome-devtools-mcp@1.16.0"  # pinned: it gets access to the user's real Chrome profile
CALL_TIMEOUT = 45.0
_UID_LINE = re.compile(r'uid=(\S+)\s+(\w+)(?:\s+"((?:[^"\\]|\\.)*)")?')
_CAPTCHA = re.compile(r"recaptcha|hcaptcha|turnstile|cloudflare|verify you are human|i'?m not a robot|captcha", re.I)

RECT_FN = """(el) => {
  const r = el.getBoundingClientRect();
  return {x: r.x, y: r.y, w: r.width, h: r.height, iw: window.innerWidth, ih: window.innerHeight,
          type: (el.type || '').toLowerCase(), tag: el.tagName.toLowerCase(),
          autocomplete: (el.autocomplete || '').toLowerCase()};
}"""
# The element the policy checked must be what actually receives the click: no transparent
# overlays, not inside a frame (frame rects aren't window coordinates), tab visible.
HIT_FN = """(el) => {
  const r = el.getBoundingClientRect();
  const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
  return {ok: !!hit && (hit === el || el.contains(hit)), top: window.top === window,
          visible: document.visibilityState === 'visible', title: document.title,
          hit: hit ? (hit.innerText || hit.getAttribute('aria-label') || hit.tagName).slice(0, 60) : ''};
}"""
FOCUS_FN = "(el) => document.activeElement === el || el.contains(document.activeElement)"
FRAMES_FN = "() => Array.from(document.querySelectorAll('iframe')).map(f => f.src || '').slice(0, 30)"
SCROLL_FN = "(el) => { el.scrollIntoView({block: 'center', inline: 'center'}); return true; }"


@dataclass(frozen=True)
class DomRect:
    x: float
    y: float
    w: float
    h: float
    inner_width: float
    inner_height: float
    input_type: str = ""
    tag: str = ""
    autocomplete: str = ""

    @property
    def is_secret_field(self) -> bool:
        ac = self.autocomplete
        # a show-password toggle turns type=password into text; autocomplete still says what it is
        return self.input_type == "password" or "password" in ac or "cc-" in ac or ac == "one-time-code"


def find_uid_line(snapshot: str, uid: str) -> tuple[str, str] | None:
    for m in _UID_LINE.finditer(snapshot):
        if m.group(1) == uid:
            return m.group(2), (m.group(3) or "")
    return None


def lines_around(snapshot: str, uid: str, radius: int = 8) -> str:
    """Snapshot text near an element: dialog titles and messages for "OK"-style buttons."""
    lines = snapshot.splitlines()
    for i, line in enumerate(lines):
        if f"uid={uid} " in line or line.rstrip().endswith(f"uid={uid}"):
            return "\n".join(lines[max(0, i - radius) : i + radius + 1])
    return ""


def snapshot_flags(snapshot: str) -> dict:
    return {"captcha": bool(_CAPTCHA.search(snapshot))}


def map_to_screen(rect: DomRect, pane: Rect) -> tuple[int, int] | None:
    """Center of a CSS-pixel client rect -> physical screen pixel."""
    if rect.inner_width <= 0:
        return None
    k = pane.width / rect.inner_width
    cx, cy = rect.x + rect.w / 2, rect.y + rect.h / 2
    if not (0 <= cx < rect.inner_width and 0 <= cy < rect.inner_height):
        return None
    return (pane.left + int(cx * k), pane.top + int(cy * k))


class BrowserBridge:
    """Owns the chrome-devtools-mcp child session. The session lives in its own
    long-running task, so cancelling an agent task never breaks it."""

    def __init__(self) -> None:
        self._session = None
        self._runner: asyncio.Task | None = None
        self._ready: asyncio.Future | None = None
        self._closing: asyncio.Event | None = None
        self._lock = asyncio.Lock()
        self.last_snapshot = ""

    async def _run_session(self) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        try:
            npx = shutil.which("npx.cmd") or shutil.which("npx")
            if not npx:
                raise RuntimeError("Node.js (npx) is needed for the browser layer")
            params = StdioServerParameters(command=npx, args=["-y", CHROME_DEVTOOLS_MCP, "--autoConnect",
                                                              "--no-usage-statistics"])  # fmt: skip
            async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                self._session = session
                self._ready.set_result(session)
                await self._closing.wait()
        except Exception as e:
            if not self._ready.done():
                self._ready.set_exception(e)
            log.warning("browser bridge stopped: %s", e)
        finally:
            self._session = None

    async def _ensure(self):
        async with self._lock:
            if self._session is not None:
                return self._session
            self._ready = asyncio.get_running_loop().create_future()
            self._closing = asyncio.Event()
            self._runner = asyncio.get_running_loop().create_task(self._run_session(), name="browser-bridge")
        return await asyncio.wait_for(asyncio.shield(self._ready), 60)

    async def close(self) -> None:
        if self._closing is not None:
            self._closing.set()
        if self._runner is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._runner, 10)
        self._runner = self._session = None

    async def call(self, tool: str, args: dict | None = None) -> str:
        session = await self._ensure()
        try:
            res = await asyncio.wait_for(session.call_tool(tool, args or {}), CALL_TIMEOUT)
        except asyncio.TimeoutError:
            raise RuntimeError(f"Chrome didn't answer {tool} within {CALL_TIMEOUT:.0f}s") from None
        text = "\n".join(c.text for c in res.content if getattr(c, "type", "") == "text")
        if res.is_error:
            if "remote debugging" in text or "DevToolsActivePort" in text:
                raise RuntimeError(
                    "Jarvis can't see Chrome yet. Open chrome://inspect/#remote-debugging in Chrome and turn on "
                    "remote debugging (one-time setup), or use screenshots instead."
                )
            raise RuntimeError(text[:500] or f"{tool} failed")
        return text

    async def hit_test(self, uid: str) -> dict:
        return _json_in(await self.call("evaluate_script", {"function": HIT_FN, "args": [{"uid": uid}]}))

    async def has_focus(self, uid: str) -> bool:
        raw = await self.call("evaluate_script", {"function": FOCUS_FN, "args": [{"uid": uid}]})
        return "true" in raw.lower()

    async def snapshot(self) -> str:
        text = await self.call("take_snapshot", {})
        self.last_snapshot = text
        return text if len(text) <= SNAPSHOT_MAX_CHARS else text[:SNAPSHOT_MAX_CHARS] + "\n[... snapshot truncated]"

    async def rect(self, uid: str, scroll: bool = True) -> DomRect:
        if scroll:
            await self.call("evaluate_script", {"function": SCROLL_FN, "args": [{"uid": uid}]})
        raw = await self.call("evaluate_script", {"function": RECT_FN, "args": [{"uid": uid}]})
        data = _json_in(raw)
        return DomRect(data["x"], data["y"], data["w"], data["h"], data["iw"], data["ih"],
                       data.get("type", ""), data.get("tag", ""), data.get("autocomplete", ""))  # fmt: skip

    async def frame_urls(self) -> tuple[str, ...]:
        try:
            return tuple(_json_in(await self.call("evaluate_script", {"function": FRAMES_FN})) or ())
        except Exception:
            return ()

    async def navigate(self, url: str) -> str:
        return await self.call("navigate_page", {"type": "url", "url": url})


def _json_in(text: str) -> Any:
    """chrome-devtools-mcp wraps script results in prose/code fences; pull the JSON out."""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = m.group(1) if m else text
    start = min((i for i in (body.find("{"), body.find("[")) if i >= 0), default=-1)
    if start < 0:
        raise ValueError(f"no JSON in script result: {text[:200]}")
    return json.JSONDecoder().raw_decode(body[start:])[0]
