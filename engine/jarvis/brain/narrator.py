"""Everything Jarvis says goes through here: always a caption, and speech
when a TTS sink is attached (Phase 7). Each spoken milestone also becomes a
row in the action timeline."""

from __future__ import annotations

import itertools
from typing import Callable

Broadcast = Callable[[str, dict], None]


class Narrator:
    def __init__(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast
        self.tts: Callable[[str], None] | None = None
        self._ids = itertools.count(1)
        self._open_step: tuple[str, str] | None = None
        self.spoken: list[str] = []

    def say(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        self.spoken.append(text)
        self._broadcast("caption", {"text": text, "role": "assistant"})
        if self.tts:
            self.tts(text)

    def milestone(self, text: str) -> None:
        """A narrated step: spoken, captioned, and added to the timeline."""
        self.close_step("done")
        sid = f"step-{next(self._ids)}"
        label = text.strip().rstrip(".")
        self._open_step = (sid, label)
        self._broadcast("timeline", {"id": sid, "text": label, "status": "running"})
        self.say(text)

    def close_step(self, status: str) -> None:
        if self._open_step:
            sid, label = self._open_step
            self._broadcast("timeline", {"id": sid, "text": label, "status": status})
            self._open_step = None

    def orb(self, mode: str) -> None:
        self._broadcast("orb", {"mode": mode})
