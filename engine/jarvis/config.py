"""Paths and user settings. Secrets never live here (see memory/secrets in Phase 9)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from jarvis.actuators.motion import Speed

VERSION = "0.1.0"


def app_dir() -> Path:
    base = os.environ.get("JARVIS_HOME") or os.path.join(os.environ.get("APPDATA", str(Path.home())), "Jarvis")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def runtime_file() -> Path:
    override = os.environ.get("JARVIS_RUNTIME_FILE")
    return Path(override) if override else app_dir() / "runtime.json"


NARRATION_LEVELS = ("off", "brief", "detailed")
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
MODELS = ("claude-sonnet-5-5", "claude-opus-5-5")


@dataclass
class Settings:
    speed: str = Speed.NORMAL.value
    narration: str = "brief"
    max_long_edge: int = 1280
    model: str = "claude-sonnet-5-5"
    effort: str = "medium"
    voice: bool = True
    wake_word: bool = True
    keep_trajectories_days: int = 14
    # Jarvis's own brain calls the paid Claude API (billed separately from a Claude plan). Off by default:
    # nothing is ever sent to the API until the user deliberately turns this on in settings.json.
    api_billing_ok: bool = False
    consent_accepted: bool = False  # first-run consent: nothing acts on the desktop until this is true

    def validate(self) -> None:
        Speed(self.speed)
        if self.effort not in EFFORT_LEVELS:
            raise ValueError(f"effort must be one of {EFFORT_LEVELS}")
        if self.model not in MODELS:
            raise ValueError(f"model must be one of {MODELS}")
        if self.narration not in NARRATION_LEVELS:
            raise ValueError(f"narration must be one of {NARRATION_LEVELS}")
        if not 640 <= int(self.max_long_edge) <= 1920:
            raise ValueError("max_long_edge must be between 640 and 1920")
        self.max_long_edge = int(self.max_long_edge)
        self.voice = bool(self.voice)
        if not 1 <= int(self.keep_trajectories_days) <= 365:
            raise ValueError("keep_trajectories_days must be between 1 and 365")
        self.keep_trajectories_days = int(self.keep_trajectories_days)
        self.consent_accepted = bool(self.consent_accepted)
        self.api_billing_ok = bool(self.api_billing_ok)
        self.wake_word = bool(self.wake_word)

    def update(self, patch: dict) -> Settings:
        known = {f.name for f in fields(self)}
        unknown = set(patch) - known
        if unknown:
            raise ValueError(f"unknown settings: {sorted(unknown)}")
        merged = Settings(**{**asdict(self), **patch})
        merged.validate()
        return merged

    def as_dict(self) -> dict:
        return asdict(self)


def settings_file() -> Path:
    return app_dir() / "settings.json"


def load_settings() -> Settings:
    try:
        data = json.loads(settings_file().read_text("utf-8"))
        return Settings().update({k: v for k, v in data.items() if k in Settings.__dataclass_fields__})
    except (FileNotFoundError, ValueError, TypeError):
        return Settings()


def save_settings(s: Settings) -> None:
    settings_file().write_text(json.dumps(s.as_dict(), indent=2), "utf-8")
