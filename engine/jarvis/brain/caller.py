"""Streaming Messages API call. Separated from the loop so tests can script it."""

from __future__ import annotations

import logging
from typing import Any, Callable, Protocol

log = logging.getLogger(__name__)

BETAS_BASE = ["thinking-binding-controls-2026-08-01"]
FALLBACK_BETA = "server-side-fallback-2026-07-01"
NO_FALLBACK_MODELS = ("claude-haiku",)  # refusals there have no server-side fallback


class ModelCaller(Protocol):
    async def call(
        self,
        *,
        model: str,
        system: Any,
        tools: list[dict],
        messages: list[Any],
        effort: str,
        on_text: Callable[[str], None],
    ) -> Any: ...


class AnthropicCaller:
    def __init__(self, api_key: Callable[[], str | None]) -> None:
        self._api_key = api_key
        self._client = None
        self._client_key: str | None = None

    def _get_client(self):
        import anthropic

        key = self._api_key()
        if self._client is None or key != self._client_key:
            # no key -> the SDK resolves ANTHROPIC_API_KEY / `ant auth login` profile itself
            self._client = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
            self._client_key = key
        return self._client

    async def call(self, *, model, system, tools, messages, effort, on_text):
        client = self._get_client()
        betas = list(BETAS_BASE)
        extra: dict[str, Any] = {}
        if not model.startswith(NO_FALLBACK_MODELS):
            betas.append(FALLBACK_BETA)
            extra["fallbacks"] = "default"
        async with client.beta.messages.stream(
            model=model,
            max_tokens=32000,
            system=system,
            tools=tools,
            messages=messages,
            # screenshots are pruned in batches; drop (rather than reject) thinking blocks that the edit invalidates
            thinking={"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
            output_config={"effort": effort},
            cache_control={"type": "ephemeral"},
            betas=betas,
            **extra,
        ) as stream:
            async for event in stream:
                if event.type == "text":
                    on_text(event.text)
            return await stream.get_final_message()
