"""Shared paths, test utterances and WER normalisation for the voice spike."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO / "models"
OUT_DIR = REPO / "spikes" / "out" / "voice"  # spikes/out/ is gitignored

WHISPER_MODELS = ["base.en", "small.en", "distil-large-v3", "large-v3-turbo"]

# (text, kokoro voice). Voices rotate across US/UK, female/male so the STT
# test is not a single speaker. Text is what Kokoro is asked to say and is
# also the WER reference.
UTTERANCES: list[tuple[str, str]] = [
    ("Open Spotify and play Blinding Lights by The Weeknd.", "af_heart"),
    ("What's on my screen right now?", "am_michael"),
    ("Go to example dot com and sign in.", "bf_emma"),
    ("Set a timer for twenty five minutes.", "bm_george"),
    ("Send a message to Priya saying I'll be there at six thirty.", "af_bella"),
    ("Turn the volume down to forty percent.", "am_adam"),
    ("Open Notepad and write a short haiku about autumn.", "af_heart"),
    ("Search YouTube for lofi hip hop beats to study to.", "am_michael"),
    ("Close all Chrome windows except the one with my email.", "bf_emma"),
    ("Remind me to call Doctor Mehta tomorrow at nine in the morning.", "bm_george"),
    ("Scroll down and click the second link.", "af_bella"),
    ("Switch to my left monitor and maximize Visual Studio Code.", "am_adam"),
    ("How much free space is left on my C drive?", "af_heart"),
    ("Pause the music and read me the last three notifications.", "am_michael"),
    ("Reply to Arjun's email and say the meeting moved to Thursday at three.", "bf_emma"),
    ("Never mind, cancel that.", "bm_george"),
]

# Wake-word clips: (name, text, voice, should_fire)
WAKE_CLIPS: list[tuple[str, str, str, bool]] = [
    ("hey_jarvis_af_heart", "Hey Jarvis, open Spotify.", "af_heart", True),
    ("hey_jarvis_am_michael", "Hey Jarvis, open Spotify.", "am_michael", True),
    ("hey_jarvis_bm_george", "Hey Jarvis, open Spotify.", "bm_george", True),
    ("neg_open_spotify", "Open Spotify and play some music.", "af_heart", False),
    ("neg_hey_travis", "Hey Travis, open Spotify.", "am_michael", False),
    ("neg_jars", "Put the jars on the shelf, please.", "bm_george", False),
]

# Short assistant sentence for Kokoro time-to-first-audio (10 words).
TTFA_SENTENCE = "Okay, opening Spotify and playing Blinding Lights for you now."
# Longer paragraph for steady-state real-time factor.
RTF_PARAGRAPH = (
    "I found three unread emails from this morning. The first is from Priya about "
    "the design review, the second is a shipping update for your order, and the "
    "third is a calendar invite for Thursday at three. Would you like me to read "
    "the first one?"
)

_ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
# Spelling variants that should not count as recognition errors.
_EQUIV = {
    "lo-fi": "lofi", "lo fi": "lofi", "hip-hop": "hip hop", "dr": "doctor",
    "ok": "okay", "e-mail": "email", "c:": "c", "a.m.": "am", "a.m": "am",
    "in the morning": "am",
}


def _words_to_digits(tokens: list[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in _TENS:
            v = _TENS[t]
            if i + 1 < len(tokens) and tokens[i + 1] in _ONES and 0 < _ONES[tokens[i + 1]] < 10:
                v += _ONES[tokens[i + 1]]
                i += 1
            out.append(str(v))
        elif t in _ONES:
            out.append(str(_ONES[t]))
        else:
            out.append(t)
        i += 1
    return out


def normalize(text: str) -> str:
    """Lower-case, strip punctuation, unify number and spelling forms.

    Applied identically to reference and hypothesis, so "6:30" == "six thirty",
    "example.com" == "example dot com", "40%" == "forty percent".
    """
    t = text.lower().replace("’", "'")
    t = t.replace("%", " percent ")
    t = re.sub(r"\b([ap])\.m\b\.?", r"\1m", t)  # a.m. -> am
    t = re.sub(r"(?<=[a-z0-9])\.(?=[a-z])", " dot ", t)  # example.com
    t = re.sub(r"(\d+):(\d+)", r"\1 \2", t)  # 6:30 -> 6 30
    t = re.sub(r"(\d+):00", r"\1", t)
    for k, v in _EQUIV.items():
        t = re.sub(rf"(?<![a-z]){re.escape(k)}(?![a-z])", v, t)
    t = re.sub(r"\b(\d+)\s*(am|pm)\b", r"\1 \2", t)
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    t = t.replace("'s ", "s ").replace("'", "")
    tokens = _words_to_digits(t.split())
    # "6 30" from "six thirty" and "6:30" now match; drop trailing ":00" style zeros
    return " ".join(tokens)


def wer(refs: list[str], hyps: list[str]) -> float:
    import jiwer

    return jiwer.wer([normalize(r) for r in refs], [normalize(h) for h in hyps])
