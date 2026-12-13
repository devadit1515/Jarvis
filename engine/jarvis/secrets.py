"""API keys live in Windows Credential Manager (via keyring), never in files or logs."""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

SERVICE = "Jarvis"
ANTHROPIC_KEY = "anthropic_api_key"


def get_api_key() -> str | None:
    """Credential Manager first, then ANTHROPIC_API_KEY. None lets the SDK fall
    back to an `ant auth login` profile."""
    try:
        import keyring

        key = keyring.get_password(SERVICE, ANTHROPIC_KEY)
        if key:
            return key
    except Exception as e:
        log.debug("keyring unavailable: %s", e)
    return os.environ.get("ANTHROPIC_API_KEY") or None


def set_api_key(key: str) -> None:
    import keyring

    keyring.set_password(SERVICE, ANTHROPIC_KEY, key.strip())


def has_api_key() -> bool:
    return get_api_key() is not None
