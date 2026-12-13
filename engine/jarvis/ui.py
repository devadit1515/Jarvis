"""On-screen cards (confirm / ask / handoff) that block until the user answers.

Questions are always shown with clickable answers; speech is an extra. There
is no timeout and no auto-accept.
"""

from __future__ import annotations

import asyncio
import itertools
from typing import Callable

from jarvis.safety.control import AgentControl

Broadcast = Callable[[str, dict], None]


class CardBroker:
    def __init__(self, broadcast: Broadcast, control: AgentControl) -> None:
        self._broadcast = broadcast
        self._control = control
        self._pending: dict[str, asyncio.Future[str]] = {}
        self._cards: dict[str, dict] = {}
        self._ids = itertools.count(1)
        self.on_card: Callable[[dict], None] | None = None  # e.g. speak the question
        self._loop: asyncio.AbstractEventLoop | None = None
        # set by the daemon: is a shell connected that can show cards and send answers?
        self.has_answerer: Callable[[], bool] = lambda: True
        # fallback when not: a native dialog only a real click can answer (kind, title, body) -> answer
        self.native_prompt: Callable[[str, str, str], str] | None = None
        self._native_open = 0

    @property
    def pending(self) -> list[str]:
        return list(self._pending)

    @property
    def busy(self) -> bool:
        """A question is waiting for the user: nothing may act meanwhile (no self-approval)."""
        return bool(self._pending) or self._native_open > 0

    async def show(
        self,
        kind: str,
        title: str,
        body: str = "",
        options: list[str] | None = None,
        risk: str | None = None,
    ) -> str:
        if kind not in ("confirm", "ask", "handoff"):
            raise ValueError(f"unknown card kind {kind}")
        self._loop = asyncio.get_running_loop()
        if not self.has_answerer() and self.native_prompt is not None:
            self._native_open += 1
            try:
                with self._control.user_input_expected():
                    return await asyncio.to_thread(self.native_prompt, kind, title, body)
            finally:
                self._native_open -= 1
        rid = f"card-{next(self._ids)}"
        fut: asyncio.Future[str] = self._loop.create_future()
        self._pending[rid] = fut
        card = {"request_id": rid, "kind": kind, "title": title, "body": body}
        if kind == "confirm":
            card["options"] = ["Yes", "No"]
        elif kind == "handoff":
            card["options"] = ["Done", "Cancel"]
        elif options:
            card["options"] = list(options)
        if risk:
            card["risk"] = risk
        self._cards[rid] = card
        self._broadcast("card", card)
        if self.on_card:
            self.on_card(card)
        try:
            # clicking the card is not a takeover; a handoff expects the user to use the desktop freely
            with self._control.user_input_expected():
                return await fut
        finally:
            self._pending.pop(rid, None)
            self._cards.pop(rid, None)
            self._broadcast("card_close", {"request_id": rid})

    def card(self, request_id: str) -> dict | None:
        return self._cards.get(request_id)

    def answer(self, request_id: str, answer: str) -> bool:
        fut = self._pending.get(request_id)
        if fut is None or fut.done():
            return False
        fut.set_result(str(answer))
        return True

    def cancel_all(self, reason: str = "cancelled") -> None:
        """Safe from any thread (the kill switch fires on the hook thread)."""
        loop = self._loop
        if loop is None:
            return
        try:
            on_loop = asyncio.get_running_loop() is loop
        except RuntimeError:
            on_loop = False
        if on_loop:
            self._cancel_now(reason)
        else:
            loop.call_soon_threadsafe(self._cancel_now, reason)

    def _cancel_now(self, reason: str) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_result(reason)
