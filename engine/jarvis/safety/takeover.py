"""Decides when physical mouse motion means the user is taking over."""

from __future__ import annotations


class MotionFilter:
    """Fires when physical motion travels `threshold` px (Chebyshev) from an
    anchor. The anchor resets after `settle` seconds of quiet and whenever
    Jarvis injects a move, because the next physical event then reports a
    position relative to wherever Jarvis left the cursor."""

    def __init__(self, threshold: int = 4, settle: float = 0.3) -> None:
        self.threshold = threshold
        self.settle = settle
        self._anchor: tuple[int, int] | None = None
        self._last_t = 0.0

    def injected(self) -> None:
        self._anchor = None

    def feed(self, x: int, y: int, t: float) -> bool:
        if self._anchor is None or t - self._last_t > self.settle:
            self._anchor = (x, y)
            self._last_t = t
            return False
        self._last_t = t
        ax, ay = self._anchor
        if max(abs(x - ax), abs(y - ay)) >= self.threshold:
            self._anchor = (x, y)
            return True
        return False
