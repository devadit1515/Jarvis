"""Shortcut tools: the cheapest reliable way to do common things, usually with
no screenshot at all."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable
from urllib.parse import quote

from jarvis.actuators.youtube import resolve_first_video, youtube_search_url
from jarvis.brain.computer import ToolError, ToolOutput

log = logging.getLogger(__name__)


class Shortcuts:
    def __init__(
        self,
        launcher: Any,  # .index() -> AppIndex, .launch(entry)
        media: Any,  # async .now_playing(), async .control(action, app)
        open_uri: Callable[[str], None],
        resolve_video: Callable[[str], str | None] = resolve_first_video,
        settle: float = 1.5,
    ) -> None:
        self.launcher = launcher
        self.media = media
        self.open_uri = open_uri
        self.resolve_video = resolve_video
        self.settle = settle

    async def launch_app(self, name: str) -> ToolOutput:
        idx = await asyncio.to_thread(self.launcher.index)
        m = idx.match(name)
        if m.best is None:
            if m.candidates:
                options = ", ".join(c.name for c in m.candidates)
                raise ToolError(f"No app clearly matches '{name}'. Closest: {options}. Try one of those names.")
            raise ToolError(f"No installed app matches '{name}'.")
        await asyncio.to_thread(self.launcher.launch, m.best)
        await asyncio.sleep(self.settle)
        return ToolOutput.text(f"Launched {m.best.name}. Take a screenshot if you need to interact with it.")

    async def media_control(self, action: str, app: str = "") -> ToolOutput:
        try:
            msg = await self.media.control(action, app or None)
        except ValueError as e:
            raise ToolError(str(e)) from e
        await asyncio.sleep(0.4)
        now = await self.media.now_playing()
        tail = f" Now {now[0].describe()}." if now else ""
        return ToolOutput.text(f"{msg}.{tail}")

    async def now_playing(self) -> ToolOutput:
        now = await self.media.now_playing()
        if not now:
            return ToolOutput.text("Nothing is playing and no media session is open.")
        return ToolOutput.text(" ".join(n.describe() + "." for n in now[:3]))

    async def youtube_play(self, query: str) -> ToolOutput:
        url = None
        try:
            url = await asyncio.to_thread(self.resolve_video, query)
        except Exception as e:
            log.info("YouTube resolve failed: %s", e)
        if url:
            await asyncio.to_thread(self.open_uri, url)
            return ToolOutput.text(
                f"Opened the top YouTube result for '{query}' ({url}) in the default browser; it should start "
                "playing. Check with now_playing or a screenshot if it matters which video it is."
            )
        search = youtube_search_url(query)
        await asyncio.to_thread(self.open_uri, search)
        return ToolOutput.text(
            f"Opened YouTube search results for '{query}'. Take a screenshot and click the right video."
        )

    async def spotify_search(self, query: str) -> ToolOutput:
        await asyncio.to_thread(self.open_uri, f"spotify:search:{quote(query)}")
        await asyncio.sleep(self.settle + 1.0)
        return ToolOutput.text(
            f"Spotify is showing search results for '{query}'. Take a screenshot and click play on the right "
            "result (usually the top result's green play button), then confirm with now_playing."
        )

    async def run(self, name: str, inp: dict) -> ToolOutput:
        match name:
            case "launch_app":
                return await self.launch_app(str(inp.get("name", "")))
            case "media_control":
                return await self.media_control(str(inp.get("action", "")), str(inp.get("app", "")))
            case "now_playing":
                return await self.now_playing()
            case "youtube_play":
                return await self.youtube_play(str(inp.get("query", "")))
            case "spotify_search":
                return await self.spotify_search(str(inp.get("query", "")))
        raise ToolError(f"unknown shortcut {name}")


SHORTCUT_TOOL_NAMES = frozenset({"launch_app", "media_control", "now_playing", "youtube_play", "spotify_search"})
