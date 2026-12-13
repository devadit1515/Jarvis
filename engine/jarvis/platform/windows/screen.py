"""Per-monitor screen capture: dxcam (DXGI desktop duplication) with mss fallback."""

from __future__ import annotations

import logging
import threading

import mss
from PIL import Image

from jarvis.geometry import Monitor
from jarvis.platform.base import ScreenSource
from jarvis.platform.windows.monitors import enumerate_monitors

log = logging.getLogger(__name__)


class _DxcamBackend:
    """Lazily creates one dxcam camera per output, matched to monitors by rect."""

    def __init__(self) -> None:
        import dxcam  # optional dependency

        self._dxcam = dxcam
        self._cams: dict[tuple, object] = {}
        self._outputs: dict[tuple[int, int, int, int], tuple[int, int]] = {}
        factory = getattr(dxcam, "__factory")  # module-level singleton; getattr avoids class-body name mangling
        for didx, outputs in enumerate(factory.outputs):
            for oidx, out in enumerate(outputs):
                out.update_desc()
                c = out.desc.DesktopCoordinates
                self._outputs[(c.left, c.top, c.right, c.bottom)] = (didx, oidx)

    def grab(self, m: Monitor) -> Image.Image | None:
        key = (m.rect.left, m.rect.top, m.rect.right, m.rect.bottom)
        idx = self._outputs.get(key)
        if idx is None:
            return None
        cam = self._cams.get(idx)
        if cam is None:
            cam = self._dxcam.create(
                device_idx=idx[0], output_idx=idx[1], output_color="RGB", processor_backend="numpy"
            )
            self._cams[idx] = cam
        frame = cam.grab(new_frame_only=False)  # type: ignore[attr-defined]
        if frame is None:
            return None
        return Image.fromarray(frame)


class WindowsScreen(ScreenSource):
    def __init__(self, prefer_dxcam: bool = True) -> None:
        self._local = threading.local()
        self._dx: _DxcamBackend | None = None
        if prefer_dxcam:
            try:
                self._dx = _DxcamBackend()
            except Exception as e:  # missing package, no DXGI, remote session...
                log.info("dxcam unavailable, using mss: %s", e)

    @property
    def backend(self) -> str:
        return "dxcam" if self._dx else "mss"

    def monitors(self) -> list[Monitor]:
        return enumerate_monitors()

    def _mss(self) -> mss.base.MSSBase:
        inst = getattr(self._local, "mss", None)
        if inst is None:
            inst = mss.mss()
            self._local.mss = inst
        return inst

    def capture(self, monitor: Monitor) -> Image.Image:
        if self._dx:
            try:
                img = self._dx.grab(monitor)
                if img is not None:
                    return img
            except Exception as e:
                log.warning("dxcam grab failed, falling back to mss: %s", e)
        r = monitor.rect
        shot = self._mss().grab({"left": r.left, "top": r.top, "width": r.width, "height": r.height})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
