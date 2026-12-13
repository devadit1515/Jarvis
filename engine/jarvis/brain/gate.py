"""The pre-tool hook: every actuating call passes through ActionGate.check
before it runs, so the model cannot skip the risk policy."""

from __future__ import annotations

import logging

from jarvis.safety.policy import ActionContext, Risk, Verdict, classify
from jarvis.ui import CardBroker

log = logging.getLogger(__name__)


class ToolDenied(Exception):
    """The action must not run; the message goes back to the model."""


class HandedOff(Exception):
    """The user did the step themselves; the message goes back to the model."""


_HANDOFF_TITLES = {
    "password": "Your turn: please type the password",
    "captcha": "Your turn: there's a verification check",
    "secret": "Your turn: please enter this yourself",
}


class ActionGate:
    def __init__(self, cards: CardBroker) -> None:
        self.cards = cards
        self._approvals = 0  # one pre-approved CONFIRM after the model's own request_confirmation got Yes
        self._approval_turn = -1
        self.turn = 0

    def grant_approval(self) -> None:
        self._approvals = 1
        self._approval_turn = self.turn

    def _consume_approval(self) -> bool:
        if self._approvals and self.turn - self._approval_turn <= 1:
            self._approvals = 0
            return True
        self._approvals = 0
        return False

    async def check(self, ctx: ActionContext, summary: str) -> Verdict:
        verdict = classify(ctx)
        if verdict.risk is Risk.SAFE:
            return verdict
        log.info("policy %s for %s: %s", verdict.risk.name, ctx.tool, verdict.reason)
        if verdict.risk is Risk.CONFIRM:
            if self._consume_approval():
                return verdict
            answer = await self.cards.show("confirm", summary, body=verdict.reason, risk=verdict.reason)
            if answer.strip().lower() not in ("yes", "y"):
                raise ToolDenied("The user declined this action. Do not retry it. Ask what they want instead.")
            return verdict
        # HANDOFF
        kind = "password" if "password" in verdict.reason else "captcha" if "CAPTCHA" in verdict.reason else "secret"
        answer = await self.cards.show(
            "handoff",
            _HANDOFF_TITLES[kind],
            body="Jarvis won't do this part. Do it yourself, then press Done.",
        )
        if answer.strip().lower() == "done":
            raise HandedOff(
                f"Blocked by policy ({verdict.reason}); the user handled this step themselves and pressed Done. "
                "Take a screenshot to see the current state before continuing."
            )
        raise ToolDenied("The user cancelled the handoff. Stop and tell them you stopped.")
