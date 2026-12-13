"""Tool definitions sent to the model. Order and content are fixed so the
tools prefix stays byte-identical across requests (prompt caching)."""

from __future__ import annotations

COMPUTER_TOOLSET = {"type": "computer_toolset_20260801"}


def _tool(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required if required is not None else list(properties),
            "additionalProperties": False,
        },
    }


CUSTOM_TOOLS: list[dict] = [
    _tool(
        "speak",
        "Say one short sentence out loud (also shown as a caption). Use it at milestones only, "
        "e.g. 'Opening Spotify.' At most about 12 words. Never ask questions with it.",
        {"text": {"type": "string", "description": "One short spoken sentence, plain words, no markdown."}},
    ),
    _tool(
        "ask_user",
        "Ask the user a question. Shows an on-screen card with clickable options and a text box, "
        "speaks the question, and waits for the answer. The only way to ask the user anything.",
        {
            "question": {"type": "string"},
            "options": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Two to five short answer choices. Use an empty array for a free-text answer.",
            },
        },
    ),
    _tool(
        "request_confirmation",
        "Ask the user to approve a risky action before you do it: buying, paying, sending or posting "
        "anything, deleting, installing or uninstalling, accepting terms. Shows Yes/No buttons and waits.",
        {
            "action_summary": {
                "type": "string",
                "description": "What you are about to do, as a short question, e.g. 'Send this email to Sam?'",
            },
            "risk": {
                "type": "string",
                "enum": ["purchase", "send", "delete", "install", "account", "other"],
            },
        },
    ),
    _tool(
        "handoff_to_user",
        "Hand control to the user for something only a human should do: a CAPTCHA or bot check, a "
        "password or sign-in, a 2FA or verification code, or a payment detail. Waits until they say "
        "they are done. Never try to do these yourself.",
        {
            "reason": {"type": "string", "enum": ["captcha", "login", "two_factor", "payment", "other"]},
            "message": {
                "type": "string",
                "description": "One sentence telling the user what to do, e.g. 'Please sign in, then press Done.'",
            },
        },
    ),
    _tool(
        "screenshot_monitor",
        "Take a screenshot of a specific monitor and make it the active one for later clicks. "
        "Monitor ids are listed in the context.",
        {"monitor": {"type": "integer"}},
    ),
    _tool(
        "uia_snapshot",
        "List the interactive controls (buttons, fields, menu items, checkboxes...) of the foreground window "
        "from Windows UI Automation, numbered, with names, states and positions. More precise than a "
        "screenshot for native apps such as Settings, File Explorer or Notepad. Web pages and custom-drawn "
        "apps may expose little; use screenshots there.",
        {},
    ),
    _tool(
        "uia_act",
        "Act on a control from the last uia_snapshot by its number. click/double_click/right_click use the "
        "real mouse; invoke/toggle/select/expand/collapse/focus use UI Automation; set_value replaces a "
        "field's text; type clicks the field and types.",
        {
            "id": {"type": "integer"},
            "action": {
                "type": "string",
                "enum": ["click", "double_click", "right_click", "invoke", "toggle", "select", "expand",
                         "collapse", "focus", "set_value", "type"],  # fmt: skip
            },
            "value": {"type": "string", "description": "Text for set_value or type; empty otherwise."},
        },
    ),
    _tool(
        "browser_snapshot",
        "Read the structure of the current page in the user's Chrome (accessibility tree with uid values). "
        "More reliable than screenshots for web pages. Needs Chrome's one-time remote debugging setting.",
        {},
    ),
    _tool(
        "browser_click",
        "Click an element from the last browser_snapshot by uid, using the real visible mouse.",
        {"uid": {"type": "string"}},
    ),
    _tool(
        "browser_type",
        "Click a text field from the last browser_snapshot by uid, replace its text by typing visibly, and "
        "optionally press Enter. Never use for passwords, card numbers or codes.",
        {"uid": {"type": "string"}, "text": {"type": "string"}, "submit": {"type": "boolean"}},
    ),
    _tool(
        "browser_navigate",
        "Go to an http(s) address in the user's current Chrome tab.",
        {"url": {"type": "string"}},
    ),
    _tool(
        "launch_app",
        "Start an installed app by name (desktop or Store app), e.g. 'Spotify', 'Notepad', 'Settings'. "
        "Faster and more reliable than clicking through the Start menu.",
        {"name": {"type": "string"}},
    ),
    _tool(
        "media_control",
        "Control whatever is playing (Spotify, a browser tab, any media app) without looking at the screen.",
        {
            "action": {"type": "string", "enum": ["play", "pause", "toggle", "next", "previous"]},
            "app": {"type": "string", "description": "Optional app to target, e.g. 'spotify'. Empty for the current one."},
        },
    ),
    _tool(
        "now_playing",
        "What is playing right now, in which app, and whether it is playing or paused. Use it to confirm "
        "that music or a video actually started.",
        {},
    ),
    _tool(
        "youtube_play",
        "Play a YouTube video: searches YouTube and opens the top result in the default browser. Put the "
        "useful words in the query, e.g. 'MKBHD latest video' or 'lofi hip hop radio'.",
        {"query": {"type": "string"}},
    ),
    _tool(
        "spotify_search",
        "Open Spotify's search results for a song, artist, album or playlist. You then click play on the "
        "right result.",
        {"query": {"type": "string"}},
    ),
    _tool(
        "remember",
        "Save a lasting preference or fact the user tells you about themselves, e.g. key 'music app', value "
        "'Spotify'. Remembered items appear in the context of future requests. Never store secrets.",
        {"key": {"type": "string"}, "value": {"type": "string"}},
    ),
    _tool(
        "forget",
        "Delete a remembered preference by its key when the user asks you to forget it.",
        {"key": {"type": "string"}},
    ),
    _tool(
        "wait_for",
        "Wait until something is true, checking every half second, up to timeout seconds (max 30): the "
        "foreground window title contains some text, or what's playing contains some text. Cheaper than "
        "repeated screenshots after launching an app or starting music.",
        {
            "condition": {"type": "string", "enum": ["window_title_contains", "now_playing_contains"]},
            "text": {"type": "string"},
            "timeout": {"type": "number"},
        },
    ),
    _tool(
        "open_url",
        "Open a web address or app link with the system handler (the user's default browser for "
        "https). Supports https, http, spotify:, ms-settings:, mailto:. Faster than clicking through menus.",
        {"url": {"type": "string"}},
    ),
]


def all_tools() -> list[dict]:
    # cache breakpoint after the tools block
    tools = [dict(t) for t in CUSTOM_TOOLS]
    toolset = dict(COMPUTER_TOOLSET)
    toolset["cache_control"] = {"type": "ephemeral"}
    return tools + [toolset]


CUSTOM_TOOL_NAMES = frozenset(t["name"] for t in CUSTOM_TOOLS)
