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

    @property
    def pending(self) -> list[str]:
        return list(self._pending)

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
        rid = f"card-{next(self._ids)}"
        fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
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
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_result(reason)
