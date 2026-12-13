"""Conversation history maintenance.

Screenshots are pruned in batches, not every turn: each prune changes the
prompt prefix (cache miss) and, on 5.x models, invalidates later thinking
blocks, so requests are sent with prefix_mismatch_behavior=drop_block.
"""

from __future__ import annotations

from typing import Any, Iterator

PLACEHOLDER = "[older screenshot removed]"


def _image_slots(messages: list[Any]) -> Iterator[tuple[list, int, str]]:
    """Yields (container_list, index, kind) for every image we own, oldest first.
    kind is 'result' for a tool_result whose content holds an image, 'block'
    for a bare image block in a user message."""
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("role") != "user" or not isinstance(msg.get("content"), list):
            continue
        content = msg["content"]
        for i, block in enumerate(content):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "image":
                yield content, i, "block"
            elif block.get("type") == "tool_result" and isinstance(block.get("content"), list):
                if any(isinstance(c, dict) and c.get("type") == "image" for c in block["content"]):
                    yield content, i, "result"


def count_images(messages: list[Any]) -> int:
    return sum(1 for _ in _image_slots(messages))


def prune_images(messages: list[Any], max_images: int = 20, keep_last: int = 5) -> bool:
    slots = list(_image_slots(messages))
    if len(slots) <= max_images:
        return False
    for container, i, kind in slots[: len(slots) - keep_last]:
        if kind == "result":
            block = dict(container[i])
            block["content"] = [{"type": "text", "text": PLACEHOLDER}]
            container[i] = block
        else:
            container[i] = {"type": "text", "text": PLACEHOLDER}
    return True
