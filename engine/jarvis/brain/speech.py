"""Turn streamed text deltas into speakable sentences as early as possible."""

from __future__ import annotations

import re

_ABBREV = {"e.g", "i.e", "mr", "mrs", "ms", "dr", "vs", "etc", "st", "no", "approx"}
_END = re.compile(r"([.!?]+)(\s+)|(\n+)")
_MD = re.compile(r"(\*\*|__|`|#{1,6}\s)")


def clean_for_speech(text: str) -> str:
    return re.sub(r"\s+", " ", _MD.sub("", text)).strip()


class SentenceSplitter:
    def __init__(self) -> None:
        self._buf = ""

    def feed(self, delta: str) -> list[str]:
        self._buf += delta
        out: list[str] = []
        start = 0
        for m in _END.finditer(self._buf):
            if m.group(3) is None:
                # punctuation followed by whitespace: skip abbreviations like "e.g. "
                word = self._buf[start : m.start()].rsplit(None, 1)
                last = word[-1].lower() if word else ""
                if m.group(1) == "." and last.rstrip(".") in _ABBREV:
                    continue
                end = m.end(1)
            else:
                end = m.start()
            sentence = clean_for_speech(self._buf[start:end])
            if sentence:
                out.append(sentence)
            start = m.end()
        self._buf = self._buf[start:]
        return out

    def flush(self) -> str:
        rest = clean_for_speech(self._buf)
        self._buf = ""
        return rest
