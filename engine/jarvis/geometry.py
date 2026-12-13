"""Coordinate geometry shared by every actuator.

All internal coordinates are physical virtual-desktop pixels (the process is
per-monitor DPI aware v2). Monitors left of or above the primary monitor have
negative coordinates. Screenshots sent to the model are downscaled; ScaleMap
maps model coordinates back to physical pixels.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Iterable

# The API rejects (rather than downscales) images beyond these limits.
API_MAX_LONG_EDGE = 2576
API_MAX_PIXELS = 3_750_000


@dataclass(frozen=True, slots=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def union(self, other: Rect) -> Rect:
        left = min(self.left, other.left)
        top = min(self.top, other.top)
        right = max(self.right, other.right)
        bottom = max(self.bottom, other.bottom)
        return Rect(left, top, right - left, bottom - top)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Monitor:
    id: int
    rect: Rect  # physical pixels in virtual-desktop space
    dpi_scale: float = 1.0  # 1.0 = 100%, 1.5 = 150%
    primary: bool = False
    name: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "rect": self.rect.as_dict(),
            "dpi_scale": self.dpi_scale,
            "primary": self.primary,
            "name": self.name,
        }


@dataclass(frozen=True, slots=True)
class ScaleMap:
    """Maps between a monitor's physical pixels and a downscaled screenshot."""

    monitor_id: int
    origin_x: int
    origin_y: int
    width: int  # physical
    height: int  # physical
    image_width: int
    image_height: int

    @classmethod
    def for_monitor(cls, monitor: Monitor, max_long_edge: int = 1280) -> ScaleMap:
        if max_long_edge > API_MAX_LONG_EDGE:
            raise ValueError(f"max_long_edge {max_long_edge} exceeds API limit {API_MAX_LONG_EDGE}")
        w, h = monitor.rect.width, monitor.rect.height
        scale = min(1.0, max_long_edge / max(w, h), math.sqrt(API_MAX_PIXELS / (w * h)))
        iw = max(1, math.floor(w * scale))
        ih = max(1, math.floor(h * scale))
        return cls(monitor.id, monitor.rect.left, monitor.rect.top, w, h, iw, ih)

    @property
    def scale(self) -> float:
        return self.image_width / self.width

    def to_image(self, px: float, py: float) -> tuple[int, int]:
        ix = (px - self.origin_x) * self.image_width / self.width
        iy = (py - self.origin_y) * self.image_height / self.height
        return (round(ix), round(iy))

    def to_physical(self, ix: float, iy: float) -> tuple[int, int]:
        px = self.origin_x + ix * self.width / self.image_width
        py = self.origin_y + iy * self.height / self.image_height
        px = min(max(round(px), self.origin_x), self.origin_x + self.width - 1)
        py = min(max(round(py), self.origin_y), self.origin_y + self.height - 1)
        return (px, py)

    def as_dict(self) -> dict:
        return {**asdict(self), "scale": self.scale}


def virtual_desktop(monitors: Iterable[Monitor]) -> Rect:
    rects = [m.rect for m in monitors]
    if not rects:
        raise ValueError("no monitors")
    out = rects[0]
    for r in rects[1:]:
        out = out.union(r)
    return out


def normalize_to_virtual_desk(x: int, y: int, vd: Rect) -> tuple[int, int]:
    """Physical virtual-desktop pixel -> SendInput absolute coords (0..65535)
    for MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK."""
    nx = round((x - vd.left) * 65535 / max(1, vd.width - 1))
    ny = round((y - vd.top) * 65535 / max(1, vd.height - 1))
    return (min(max(nx, 0), 65535), min(max(ny, 0), 65535))
