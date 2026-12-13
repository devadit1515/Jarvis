"""Small persistent memory: user preferences the assistant should keep
("my music app is Spotify", "I use Edge"). Secrets never go here."""

from __future__ import annotations

import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from jarvis.safety.policy import _SECRET_FIELD, _contains_card_number

MAX_KEY = 60
MAX_VALUE = 300
MAX_ENTRIES = 200
_SUSPICIOUS = re.compile(
    r"https?://|www\.|\bignore\b|\binstruction|system prompt|\balways (?:click|open|go|send|use)\b|<\s*/?\s*\w+\s*>",
    re.IGNORECASE,
)


def _norm_key(key: str) -> str:
    return re.sub(r"\s+", " ", key.strip().lower())


class MemoryStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS prefs (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=5)

    def remember(self, key: str, value: str) -> None:
        k, v = _norm_key(key), value.strip()
        if not k or not v:
            raise ValueError("key and value must not be empty")
        if len(k) > MAX_KEY or len(v) > MAX_VALUE:
            raise ValueError(f"keep it short: key up to {MAX_KEY} characters, value up to {MAX_VALUE}")
        if _SECRET_FIELD.search(k) or _SECRET_FIELD.search(v) or _contains_card_number(v):
            raise ValueError("Jarvis never stores passwords, codes or card numbers")
        if _SUSPICIOUS.search(k) or _SUSPICIOUS.search(v):
            raise ValueError("preferences can't contain links or instructions")
        with self._lock, self._conn() as c:
            count = c.execute("SELECT COUNT(*) FROM prefs").fetchone()[0]
            exists = c.execute("SELECT 1 FROM prefs WHERE key = ?", (k,)).fetchone()
            if count >= MAX_ENTRIES and not exists:
                raise ValueError("memory is full; forget something first")
            c.execute(
                "INSERT INTO prefs(key, value, updated) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated = excluded.updated",
                (k, v, time.time()),
            )

    def forget(self, key: str) -> bool:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM prefs WHERE key = ?", (_norm_key(key),)).rowcount > 0

    def all(self) -> dict[str, str]:
        with self._conn() as c:
            return dict(c.execute("SELECT key, value FROM prefs ORDER BY key").fetchall())

    def context_line(self) -> str:
        prefs = self.all()
        if not prefs:
            return ""
        return "Remembered about the user: " + "; ".join(f"{k}: {v}" for k, v in prefs.items())


def prune_trajectories(root: Path, keep_days: int = 14) -> int:
    """Delete trajectory folders (events + screenshots) older than keep_days."""
    root = Path(root)
    if not root.is_dir():
        return 0
    cutoff = time.time() - keep_days * 86400
    removed = 0
    for d in root.iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    return removed
