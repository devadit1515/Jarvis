"""Cursor motion paths.

A cubic Bezier from the current position to the target, bowed perpendicular
to the straight line by up to min(0.2 * dist, 80) px, with ease-in-out timing.
The curve exists so the user can follow the cursor by eye. It is not tuned to
look human to bot detectors and must never be.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import StrEnum

STEP_HZ = 120
ARC_FRACTION = 0.2
ARC_MAX_PX = 80.0
PX_PER_SECOND = 800.0
MIN_DURATION = 0.25
MAX_DURATION = 1.0


class Speed(StrEnum):
    WATCH = "watch"
    NORMAL = "normal"
    FAST = "fast"


_SPEED_MULT = {Speed.WATCH: 1.6, Speed.NORMAL: 1.0, Speed.FAST: 0.0}


@dataclass(frozen=True, slots=True)
class PathPoint:
    t: float  # seconds from the start of the move
    x: int
    y: int


def ease_in_out(u: float) -> float:
    """Cubic ease-in-out on [0, 1]."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    if u < 0.5:
        return 4 * u * u * u
    return 1 - (-2 * u + 2) ** 3 / 2


def motion_duration(dist: float, speed: Speed) -> float:
    if speed is Speed.FAST:
        return 0.0
    base = min(max(dist / PX_PER_SECOND, MIN_DURATION), MAX_DURATION)
    return base * _SPEED_MULT[speed]


def bezier_path(
    start: tuple[int, int],
    end: tuple[int, int],
    speed: Speed,
    rng: random.Random | None = None,
) -> list[PathPoint]:
    x0, y0 = start
    x3, y3 = end
    dx, dy = x3 - x0, y3 - y0
    dist = math.hypot(dx, dy)
    if speed is Speed.FAST or dist < 1:
        return [PathPoint(0.0, int(x3), int(y3))]

    rng = rng or random.Random()
    # unit normal to the line
    nx, ny = -dy / dist, dx / dist
    offset = min(ARC_FRACTION * dist, ARC_MAX_PX) * rng.uniform(0.5, 1.0) * rng.choice((-1, 1))
    x1, y1 = x0 + dx / 3 + nx * offset, y0 + dy / 3 + ny * offset
    x2, y2 = x0 + 2 * dx / 3 + nx * offset, y0 + 2 * dy / 3 + ny * offset

    duration = motion_duration(dist, speed)
    n = max(1, math.ceil(duration * STEP_HZ))
    points: list[PathPoint] = []
    for i in range(n + 1):
        u = ease_in_out(i / n)
        a = (1 - u) ** 3
        b = 3 * (1 - u) ** 2 * u
        c = 3 * (1 - u) * u * u
        d = u**3
        x = a * x0 + b * x1 + c * x2 + d * x3
        y = a * y0 + b * y1 + c * y2 + d * y3
        points.append(PathPoint(duration * i / n, round(x), round(y)))
    # land exactly
    points[0] = PathPoint(0.0, int(x0), int(y0))
    points[-1] = PathPoint(duration, int(x3), int(y3))
    return points
