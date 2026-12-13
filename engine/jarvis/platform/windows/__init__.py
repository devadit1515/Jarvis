"""Windows implementations of the platform seams.

Importing this package makes the process per-monitor DPI aware (v2), so every
coordinate the engine sees is a physical pixel.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("jarvis.platform.windows requires Windows")

from jarvis.platform.windows.dpi import ensure_dpi_aware

ensure_dpi_aware()
