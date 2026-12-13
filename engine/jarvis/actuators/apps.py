"""Installed-app index with forgiving name matching ("vs code", "the spotify app")."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

FILLER = {"the", "app", "application", "program", "open", "launch", "start", "my", "please"}
ALIASES = {
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "edge": "microsoft edge",
    "calc": "calculator",
    "explorer": "file explorer",
    "files": "file explorer",
    "word": "word",
    "excel": "excel",
    "terminal": "terminal",
    "cmd": "command prompt",
}
THRESHOLD = 80


def normalize(s: str) -> str:
    s = re.sub(r"[^a-z0-9+ ]+", " ", s.lower())
    return " ".join(w for w in s.split() if w not in FILLER)


@dataclass(frozen=True)
class AppEntry:
    name: str
    app_id: str


@dataclass
class AppMatch:
    best: AppEntry | None
    candidates: list[AppEntry] = field(default_factory=list)
    score: float = 0.0


class AppIndex:
    def __init__(self, entries: list[AppEntry]) -> None:
        self.entries = entries
        self._norm = [(normalize(e.name), e) for e in entries]

    def _score(self, q: str, name: str) -> float:
        if not q or not name:
            return 0.0
        if q == name:
            return 100.0
        words = name.split()
        if q in words or (" " in q and f" {q} " in f" {name} "):
            return 92.0 - 0.1 * len(name)
        if name.startswith(q) or any(w.startswith(q) for w in words if len(q) >= 3):
            return 86.0 - 0.1 * len(name)
        if len(q) >= 2 and "".join(w[0] for w in words) == q:
            return 85.0
        return float(fuzz.ratio(q, name)) - 0.05 * len(name)

    def match(self, query: str) -> AppMatch:
        q = normalize(query)
        q = ALIASES.get(q, q)
        scored = sorted(((self._score(q, n), e) for n, e in self._norm), key=lambda t: -t[0])
        candidates = [e for s, e in scored if s >= 60][:5]
        if scored and scored[0][0] >= THRESHOLD:
            return AppMatch(scored[0][1], candidates, scored[0][0])
        return AppMatch(None, candidates, scored[0][0] if scored else 0.0)
