"""YouTube shortcut: resolve a search to a watch URL without any screenshot.

Fetches the public results page and takes the first organic video. If that
fails for any reason, the caller falls back to opening the results page.
"""

from __future__ import annotations

import re
import urllib.request
from urllib.parse import quote_plus

_VIDEO = re.compile(r'"videoRenderer":\{"videoId":"([A-Za-z0-9_-]{11})"')
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0 Safari/537.36"


def youtube_search_url(query: str) -> str:
    return f"https://www.youtube.com/results?search_query={quote_plus(query)}"


def first_video_ids(html: str) -> list[str]:
    seen: list[str] = []
    for vid in _VIDEO.findall(html):
        if vid not in seen:
            seen.append(vid)
    return seen


def resolve_first_video(query: str, timeout: float = 6.0) -> str | None:
    req = urllib.request.Request(youtube_search_url(query), headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        html = r.read(3_000_000).decode("utf-8", "replace")
    ids = first_video_ids(html)
    return f"https://www.youtube.com/watch?v={ids[0]}" if ids else None
