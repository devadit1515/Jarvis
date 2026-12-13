"""Task control: running / paused (takeover) / idle, plus cancellation.

Thread-safe. Hook callbacks arrive on the hook thread, actuators run in worker
threads, and the agent loop runs on the asyncio loop; all of them share one
AgentControl.
"""

from __future__ import annotations

import contextlib
import threading
import time
from enum import StrEnum
from typing import Callable, Iterator


class ControlState(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"


class TaskInterrupted(Exception):
    """Base for anything that stops an action mid-flight."""


class TaskPaused(TaskInterrupted):
    pass


class TaskCancelled(TaskInterrupted):
    pass


class CancelToken:
    def __init__(self) -> None:
        self._ev = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()

    def cancel(self) -> None:
        self._ev.set()

    def check(self) -> None:
        if self._ev.is_set():
            raise TaskCancelled("task was cancelled")


Listener = Callable[[ControlState, str], None]


class AgentControl:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._state = ControlState.IDLE
        self.pause_reason = ""
        self.token = CancelToken()
        self.token.cancel()  # no task yet
        # set whenever actions must stop right now (paused or cancelled)
        self.interrupted = threading.Event()
        self._listeners: list[Listener] = []
        self._expect_input = 0
        self.paused_at: float | None = None
        self.owned = False  # a task (agent loop or a manual action) is in charge of RUNNING/PAUSED
        self.locked_out = False  # set by the kill switch: refuse direct actions until the user resumes

    # ------------------------------------------------------------ queries
    @property
    def state(self) -> ControlState:
        return self._state

    def add_listener(self, fn: Listener) -> None:
        self._listeners.append(fn)

    def check(self, token: CancelToken | None = None) -> None:
        """Raise if the current action must stop. Pass the token captured when
        the action started, so a straggler from a cancelled task can't run on
        under the next task's token."""
        with self._lock:
            (token or self.token).check()
            if self._state is ControlState.PAUSED:
                raise TaskPaused(self.pause_reason or "paused")

    # ------------------------------------------------------------ transitions
    def begin_task(self) -> CancelToken:
        with self._lock:
            self.token = CancelToken()
            self.interrupted.clear()
            self.owned = True
            self._set(ControlState.RUNNING, "task started")
            return self.token

    def end_task(self) -> None:
        with self._lock:
            self.owned = False
            if self._state is not ControlState.IDLE:
                self._set(ControlState.IDLE, "task finished")

    def release(self) -> None:
        """The owning action is gone (e.g. an MCP call that ended because the user
        took over). A later resume then returns to IDLE instead of an ownerless RUNNING."""
        with self._lock:
            self.owned = False

    def pause(self, reason: str) -> None:
        with self._lock:
            if self._state is ControlState.RUNNING:
                self.pause_reason = reason
                self.paused_at = time.monotonic()
                self.interrupted.set()
                self._set(ControlState.PAUSED, reason)

    def resume(self, clear_lockout: bool = True) -> None:
        with self._lock:
            if clear_lockout:
                self.locked_out = False
            if self._state is ControlState.PAUSED:
                self.pause_reason = ""
                self.paused_at = None
                self.interrupted.clear()
                if self.owned:
                    self._set(ControlState.RUNNING, "resumed")
                else:
                    self._set(ControlState.IDLE, "resumed")

    def kill(self, lockout: bool = True) -> None:
        """lockout: refuse further direct actions until the user resumes (the
        kill switch must stick; a model must not simply start the next action)."""
        with self._lock:
            self.token.cancel()
            self.interrupted.set()
            self.pause_reason = ""
            self.owned = False
            if lockout:
                self.locked_out = True
            if self._state is not ControlState.IDLE:
                self._set(ControlState.IDLE, "killed")

    def on_user_input(self, kind: str) -> None:
        """Physical user input from the hooks. Pauses a running task."""
        if self._expect_input:
            return
        if self._state is ControlState.RUNNING:
            self.pause("takeover")

    @contextlib.contextmanager
    def user_input_expected(self) -> Iterator[None]:
        """While a card awaits the user's click, their input is not a takeover."""
        with self._lock:
            self._expect_input += 1
        try:
            yield
        finally:
            with self._lock:
                self._expect_input -= 1

    def wait_until_running(self, timeout: float | None = None) -> bool:
        """Block until resumed. Raises TaskCancelled if killed meanwhile.
        Returns False on timeout."""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._cond:
            while True:
                self.token.check()
                if self._state is ControlState.RUNNING:
                    return True
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._cond.wait(remaining if remaining is not None else 0.5)

    # ------------------------------------------------------------ internals
    def _set(self, state: ControlState, reason: str) -> None:
        self._state = state
        self._cond.notify_all()
        for fn in list(self._listeners):
            try:
                fn(state, reason)
            except Exception:
                pass
