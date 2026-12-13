"""Visible input actions built on an InputDriver.

All methods are synchronous and meant to run in a worker thread (time.sleep
has high resolution on Windows; asyncio.sleep does not). Every step checks
AgentControl so takeover or the kill switch stops an action within one step.
"""

from __future__ import annotations

import functools
import random
import threading
import time
from typing import Callable

from jarvis.actuators.motion import Speed, bezier_path
from jarvis.platform.base import InputDriver, MouseButton
from jarvis.safety.control import AgentControl

EventSink = Callable[[dict], None]
VerifyFn = Callable[[], tuple[int, int] | None]

TARGET_MOVED_PX = 10
PASTE_THRESHOLD = 200
CHAR_DELAY = {Speed.WATCH: 0.025, Speed.NORMAL: 0.010, Speed.FAST: 0.0}
DOUBLE_CLICK_GAP = 0.06
PRESS_HOLD = 0.03
MODIFIERS = {"ctrl", "control", "shift", "alt", "win", "super", "meta", "cmd", "lctrl", "rctrl", "lalt", "ralt"}


class ActionError(Exception):
    pass


class TargetMovedError(ActionError):
    pass


class ElevatedWindowError(ActionError):
    pass


def _action(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        self._begin()
        try:
            return fn(self, *args, **kwargs)
        finally:
            self._end()

    return wrapper


class Actuator:
    def __init__(
        self,
        driver: InputDriver,
        control: AgentControl,
        emit: EventSink,
        *,
        speed: Speed = Speed.NORMAL,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.perf_counter,
        clipboard: tuple[Callable[[], str | None], Callable[[str], bool]] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.driver = driver
        self.control = control
        self.emit = emit
        self.speed = speed
        self._sleep = sleep
        self._clock = clock
        self._clipboard = clipboard
        self._rng = rng or random.Random()
        self.last_landing_error = 0
        self._tokens = threading.local()

    def _begin(self) -> None:
        """Capture the task token when a top-level action starts (nested calls keep it)."""
        if getattr(self._tokens, "depth", 0) == 0:
            self._tokens.token = self.control.token
        self._tokens.depth = getattr(self._tokens, "depth", 0) + 1

    def _end(self) -> None:
        self._tokens.depth -= 1

    def _check(self) -> None:
        self.control.check(getattr(self._tokens, "token", None))

    # ------------------------------------------------------------ motion
    @_action
    def move(self, x: int, y: int, *, speed: Speed | None = None) -> None:
        speed = speed or self.speed
        self._check()
        start = self.driver.cursor_position()
        path = bezier_path(start, (x, y), speed, rng=self._rng)
        self.emit(
            {
                "type": "cursor_path",
                "points": [[round(p.t, 4), p.x, p.y] for p in path],
                "duration": path[-1].t,
                "speed": speed.value,
            }
        )
        t0 = self._clock()
        try:
            for p in path:
                self._check()
                wait = t0 + p.t - self._clock()
                if wait > 0:
                    self._sleep(wait)
                    self._check()
                self.driver.move_to(p.x, p.y)
        except Exception:
            self.emit({"type": "cursor_abort"})
            raise
        self._verify_landing(x, y)

    def _verify_landing(self, x: int, y: int) -> None:
        ax, ay = self.driver.cursor_position()
        err = max(abs(ax - x), abs(ay - y))
        self.last_landing_error = err
        if err > 1:
            # compensate for a systematic offset in the absolute-coordinate mapping
            self.driver.move_to(2 * x - ax, 2 * y - ay)

    # ------------------------------------------------------------ mouse
    @_action
    def click(
        self,
        x: int,
        y: int,
        *,
        button: MouseButton = MouseButton.LEFT,
        count: int = 1,
        verify: VerifyFn | None = None,
    ) -> None:
        win = self.driver.window_at(x, y)
        if win and win.elevated:
            raise ElevatedWindowError(
                f"'{win.title or win.process_name}' is running as administrator; Windows blocks Jarvis from clicking it"
            )
        self.move(x, y)
        if verify is not None:
            now = verify()
            if now is not None and max(abs(now[0] - x), abs(now[1] - y)) > TARGET_MOVED_PX:
                raise TargetMovedError(f"target moved from ({x}, {y}) to {now}; take a fresh look")
        self.emit({"type": "cursor_click", "x": x, "y": y, "button": MouseButton(button).value, "count": count})
        for i in range(count):
            self._check()
            if i:
                self._sleep(DOUBLE_CLICK_GAP)
            self.driver.button(button, True)
            self.driver.button(button, False)

    @_action
    def drag(self, x0: int, y0: int, x1: int, y1: int) -> None:
        self.move(x0, y0)
        self.driver.button(MouseButton.LEFT, True)
        try:
            self._sleep(PRESS_HOLD)
            self.move(x1, y1, speed=Speed.WATCH if self.speed is Speed.WATCH else Speed.NORMAL)
        finally:
            self.driver.button(MouseButton.LEFT, False)

    @_action
    def scroll(self, x: int, y: int, dx: int, dy: int) -> None:
        self.move(x, y)
        self._check()
        self.driver.scroll(dx, dy)

    # ------------------------------------------------------------ keyboard
    @_action
    def type_text(self, text: str) -> None:
        self._check()
        if len(text) > PASTE_THRESHOLD and self._clipboard:
            self._paste(text)
            return
        delay = CHAR_DELAY[self.speed]
        for ch in text:
            self._check()
            self.driver.type_char(ch)
            if delay:
                self._sleep(delay)

    def _paste(self, text: str) -> None:
        get, put = self._clipboard  # type: ignore[misc]
        saved = get()
        put(text)
        try:
            self._sleep(0.05)
            self.key_combo("ctrl+v")
            self._sleep(0.15)  # let the target read the clipboard before we restore it
        finally:
            if saved is not None:
                put(saved)

    @_action
    def key_combo(self, spec: str) -> None:
        """'ctrl+shift+t', 'Return', or a space-separated sequence 'ctrl+a Delete'."""
        for chord in spec.split():
            self._check()
            parts = [p for p in chord.split("+") if p] or ["+"]
            held: list[str] = []
            try:
                for p in parts[:-1]:
                    self.driver.key(p, True)
                    held.append(p)
                self.driver.key(parts[-1], True)
                self.driver.key(parts[-1], False)
            finally:
                for p in reversed(held):
                    self.driver.key(p, False)
