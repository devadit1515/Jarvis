"""Model-ready screenshots: capture one monitor, downscale, remember the ScaleMap."""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass

from PIL import Image

from jarvis.geometry import Monitor, ScaleMap
from jarvis.platform.base import InputDriver, ScreenSource


@dataclass(frozen=True)
class Shot:
    image: Image.Image  # already downscaled to scale_map.image_width x image_height
    scale_map: ScaleMap
    monitor: Monitor

    def encode(self, fmt: str = "png", quality: int = 80) -> tuple[str, str]:
        """Returns (base64 data, media type)."""
        buf = io.BytesIO()
        if fmt == "jpeg":
            self.image.convert("RGB").save(buf, "JPEG", quality=quality, optimize=True)
            media = "image/jpeg"
        else:
            self.image.save(buf, "PNG", optimize=False, compress_level=3)
            media = "image/png"
        return base64.b64encode(buf.getvalue()).decode("ascii"), media


def pick_monitor(monitors: list[Monitor], cursor: tuple[int, int], requested: int | None = None) -> Monitor:
    if requested is not None:
        for m in monitors:
            if m.id == requested:
                return m
        raise ValueError(f"no monitor {requested}; have {[m.id for m in monitors]}")
    for m in monitors:
        if m.rect.contains(*cursor):
            return m
    return next((m for m in monitors if m.primary), monitors[0])


class Screenshotter:
    def __init__(self, source: ScreenSource, driver: InputDriver) -> None:
        self.source = source
        self.driver = driver
        self.last: Shot | None = None
        self._monitors: list[Monitor] | None = None

    def monitors(self, refresh: bool = False) -> list[Monitor]:
        if refresh or self._monitors is None:
            self._monitors = self.source.monitors()
        return self._monitors

    def take(self, monitor: int | None = None, max_long_edge: int = 1280) -> Shot:
        mons = self.monitors(refresh=True)
        m = pick_monitor(mons, self.driver.cursor_position(), monitor)
        sm = ScaleMap.for_monitor(m, max_long_edge=max_long_edge)
        full = self.source.capture(m)
        if full.size != (m.rect.width, m.rect.height):
            # capture backend disagrees with the monitor rect; trust the pixels
            full = full.resize((m.rect.width, m.rect.height), Image.Resampling.LANCZOS)
        img = full if sm.scale == 1.0 else full.resize((sm.image_width, sm.image_height), Image.Resampling.LANCZOS)
        shot = Shot(img, sm, m)
        self.last = shot
        return shot
