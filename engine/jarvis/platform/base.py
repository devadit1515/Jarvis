"""OS seams. Nothing outside jarvis/platform may import win32 modules.

A macOS port implements these same interfaces under platform/macos/.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import Callable

from PIL.Image import Image

from jarvis.geometry import Monitor


class MouseButton(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    MIDDLE = "middle"


@dataclass(frozen=True, slots=True)
class WindowInfo:
    handle: int
    title: str
    process_name: str
    pid: int
    elevated: bool  # True if the window's process runs at a higher integrity level than us (UIPI blocks input)


class InputDriver(ABC):
    """Raw input injection. Coordinates are physical virtual-desktop pixels."""

    @abstractmethod
    def cursor_position(self) -> tuple[int, int]: ...

    @abstractmethod
    def move_to(self, x: int, y: int) -> None: ...

    @abstractmethod
    def button(self, button: MouseButton, down: bool) -> None: ...

    @abstractmethod
    def scroll(self, dx: int, dy: int) -> None:
        """dy > 0 scrolls up / away from the user, in wheel notches."""

    @abstractmethod
    def key(self, name: str, down: bool) -> None: ...

    @abstractmethod
    def type_char(self, ch: str) -> None: ...

    @abstractmethod
    def foreground_window(self) -> WindowInfo | None: ...

    @abstractmethod
    def window_at(self, x: int, y: int) -> WindowInfo | None: ...


class ScreenSource(ABC):
    @abstractmethod
    def monitors(self) -> list[Monitor]: ...

    @abstractmethod
    def capture(self, monitor: Monitor) -> Image:
        """Full-resolution RGB capture of one monitor."""


class InputHooks(ABC):
    """Watches for physical (non-injected) user input."""

    @abstractmethod
    def start(
        self,
        on_user_input: Callable[[str], None],
        on_kill: Callable[[], None],
        on_resume: Callable[[], None] | None = None,
    ) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...


class AccessibilityTree(ABC):
    """UI Automation (Windows) / AX (macOS). Implemented in Phase 6."""


class AppLauncher(ABC):
    """Start-menu index and URI launching. Implemented in Phase 4."""


class MediaController(ABC):
    """System media transport controls. Implemented in Phase 4."""
