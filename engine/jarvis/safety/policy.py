"""Risk classification for every actuating tool call.

Runs in a pre-tool hook so the model cannot skip it. The model may raise the
risk of an action by declaring it, but never lower what the rules decide.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import IntEnum


class Risk(IntEnum):
    SAFE = 0
    CONFIRM = 1
    HANDOFF = 2


@dataclass(frozen=True, slots=True)
class ActionContext:
    tool: str
    target_name: str = ""
    target_role: str = ""
    nearby_text: str = ""
    is_password: bool = False
    url: str = ""
    frame_urls: tuple[str, ...] = field(default_factory=tuple)
    text: str = ""  # text about to be typed
    key: str = ""  # key combo about to be pressed
    declared_risk: str | None = None
    target_unknown: bool = False  # the target could not be inspected (UIA timeout or error)


@dataclass(frozen=True, slots=True)
class Verdict:
    risk: Risk
    reason: str


READ_ONLY_TOOLS = frozenset(
    {
        "screenshot",
        "screenshot_monitor",
        "zoom",
        "uia_snapshot",
        "browser_snapshot",
        "now_playing",
        "speak",
        "ask_user",
        "request_confirmation",
        "handoff_to_user",
        "remember",
        "wait_for",
        "cursor_position",
        "list_monitors",
    }
)

TYPING_TOOLS = frozenset({"type_text", "type", "browser_type", "browser_fill"})
KEY_TOOLS = frozenset({"key", "hotkey", "browser_press_key"})

_CONFIRM_WORDS = re.compile(
    r"\b("
    r"buy|purchase|pay|checkout|check\s?out|place\s+(?:your\s+)?order|submit\s+order|confirm\s+(?:purchase|payment|order)"
    r"|send|post|publish|tweet"
    r"|delete|remove|discard|erase|uninstall|install|empty\s+(?:the\s+)?(?:recycle\s+bin|trash|bin)"
    r"|move\s+to\s+(?:the\s+)?(?:trash|bin|recycle\s+bin)"
    r"|transfer"
    r"|accept(?:\s+(?:all|the))*\s+(?:terms|agreement|conditions)|i\s+agree"
    r"|subscribe"
    r")\b",
    re.IGNORECASE,
)

_GENERIC_NAMES = re.compile(
    r"^\s*(ok|okay|yes|confirm|continue|submit|done|apply|proceed|sure|i'?m sure|go)\s*[.!]?\s*$",
    re.IGNORECASE,
)

_MESSAGE_FIELD = re.compile(r"\b(message|reply|comment|tweet|post|chat|email|compose|write)\b", re.IGNORECASE)

_TEXT_ROLES = {"edit", "text", "textbox", "searchbox", "combobox", "document", "textarea"}

_TERMINAL = re.compile(
    r"(?:^|\|\s*)run\s*(?:$|\|)|powershell|command prompt|\bterminal\b|cmd\.exe|\bbash\b|\bwsl\b", re.IGNORECASE
)
_RUN_BOX_KEYS = {"win+r", "super+r", "meta+r", "cmd+r", "lwin+r"}
_DELETE_KEYS = {"delete", "del", "shift+delete", "shift+del"}

_ENTER_KEYS = {"enter", "return", "ctrl+enter", "ctrl+return", "cmd+enter"}

_CAPTCHA_URL = re.compile(r"recaptcha|hcaptcha|challenges\.cloudflare\.com|turnstile|arkoselabs|funcaptcha", re.I)

_CAPTCHA_TEXT = re.compile(
    r"captcha|verify\s+(?:that\s+)?you(?:'re|\s+are)\s+(?:a\s+)?human|not\s+a\s+robot|are\s+you\s+a\s+robot"
    r"|security\s+check|human\s+verification|bot\s+check",
    re.IGNORECASE,
)

_SECRET_FIELD = re.compile(
    r"\b(password|passcode|passphrase|verification\s+code|one[-\s]?time\s+(?:code|password|passcode)|otp|2fa"
    r"|authenticator|cvv|cvc|card\s+number|security\s+code|pin)\b",
    re.IGNORECASE,
)

_CARD_RUN = re.compile(r"(?:\d[ -]?){13,19}")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _contains_card_number(text: str) -> bool:
    for m in _CARD_RUN.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            return True
    return False


def _declared(ctx: ActionContext) -> Risk:
    match (ctx.declared_risk or "").lower():
        case "handoff":
            return Risk.HANDOFF
        case "confirm":
            return Risk.CONFIRM
        case _:
            return Risk.SAFE


def classify(ctx: ActionContext) -> Verdict:
    if ctx.tool in READ_ONLY_TOOLS:
        return Verdict(Risk.SAFE, "read-only tool")

    # ---- HANDOFF: things only a human should do ----
    for u in (ctx.url, *ctx.frame_urls):
        if u and _CAPTCHA_URL.search(u):
            return Verdict(Risk.HANDOFF, "CAPTCHA or bot check on the page")
    for t in (ctx.nearby_text, ctx.target_name):
        if t and _CAPTCHA_TEXT.search(t):
            return Verdict(Risk.HANDOFF, "CAPTCHA or bot check on the page")

    if ctx.tool in TYPING_TOOLS:
        if ctx.is_password:
            return Verdict(Risk.HANDOFF, "typing into a password field")
        if m := _SECRET_FIELD.search(ctx.target_name):
            return Verdict(Risk.HANDOFF, f"typing into a secret field ({m.group(0)})")
        if _contains_card_number(ctx.text):
            return Verdict(Risk.HANDOFF, "text looks like a payment card number")

    declared = _declared(ctx)
    if declared is Risk.HANDOFF:
        return Verdict(Risk.HANDOFF, "model declared a handoff")

    # ---- CONFIRM: irreversible or outward-facing actions ----
    rule = Verdict(Risk.SAFE, "no risky signal")
    name = ctx.target_name or ""
    is_text_field = ctx.target_role.lower() in _TEXT_ROLES
    key = ctx.key.lower().replace(" ", "")
    is_key = ctx.tool in KEY_TOOLS
    # Enter pressed, or typed as a newline: both submit
    enter = (is_key and key in _ENTER_KEYS) or (ctx.tool in TYPING_TOOLS and ("\n" in ctx.text or "\r" in ctx.text))

    if is_text_field and not enter:
        # clicking into, typing into or editing "Post a comment" is harmless; submitting it is not
        pass
    elif m := _CONFIRM_WORDS.search(name):
        rule = Verdict(Risk.CONFIRM, f"target '{name}' looks like: {m.group(1).lower()}")
    elif _GENERIC_NAMES.match(name) and (m := _CONFIRM_WORDS.search(ctx.nearby_text or "")):
        rule = Verdict(Risk.CONFIRM, f"'{name}' confirms: {m.group(1).lower()}")

    if enter:
        if _MESSAGE_FIELD.search(name):
            rule = Verdict(Risk.CONFIRM, f"pressing Enter in '{name}' may send a message")
        elif _TERMINAL.search(ctx.nearby_text or "") or _TERMINAL.search(name):
            rule = Verdict(Risk.CONFIRM, "pressing Enter in a terminal or the Run box runs a command")
    if is_key and key in _RUN_BOX_KEYS:
        rule = Verdict(Risk.CONFIRM, "Win+R opens the Run box, which can run commands")
    if is_key and key in _DELETE_KEYS and not is_text_field:
        rule = Verdict(Risk.CONFIRM, "the Delete key outside a text field deletes the selection")

    if rule.risk is Risk.SAFE and ctx.target_unknown and (
        ctx.tool in TYPING_TOOLS or ctx.tool == "click" or enter
    ):
        rule = Verdict(Risk.CONFIRM, "couldn't check what this targets, so asking first")

    if rule.risk is Risk.SAFE and declared is Risk.CONFIRM:
        return Verdict(Risk.CONFIRM, "model declared this action risky")
    return rule
