"""What is under a point / has focus, for the risk policy."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from jarvis.geometry import Rect


@dataclass(frozen=True)
class TargetInfo:
    name: str = ""
    role: str = ""
    is_password: bool = False
    nearby_text: str = ""  # ancestor names, window title
    rect: Rect | None = None
    frame_urls: tuple[str, ...] = field(default_factory=tuple)
    unknown: bool = False  # the query failed: callers must not treat this as "safe"

    def summary(self) -> str:
        if self.name and self.role:
            return f"the '{self.name}' {self.role}"
        return f"'{self.name}'" if self.name else "that spot"


UNKNOWN = TargetInfo(unknown=True)


class TargetInspector(Protocol):
    def at(self, x: int, y: int) -> TargetInfo | None: ...

    def focused(self) -> TargetInfo | None: ...


class NullInspector:
    def at(self, x: int, y: int) -> TargetInfo | None:
        return None

    def focused(self) -> TargetInfo | None:
        return None
