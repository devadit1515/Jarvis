"""Per-task trajectory log: JSONL events plus screenshots as files."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


def _jsonable(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json", exclude_none=True)
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


def _strip_images(obj: Any) -> Any:
    """Replace base64 payloads so logs stay small; images are saved separately."""
    if isinstance(obj, dict):
        if obj.get("type") == "base64" and "data" in obj:
            return {**obj, "data": f"<{len(obj['data'])} b64 chars>"}
        return {k: _strip_images(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_strip_images(v) for v in obj]
    return obj


class Trajectory:
    def __init__(self, root: Path, task_text: str) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.dir = root / stamp
        n = 1
        while self.dir.exists():
            n += 1
            self.dir = root / f"{stamp}-{n}"
        self.dir.mkdir(parents=True)
        self._f = (self.dir / "events.jsonl").open("a", encoding="utf-8")
        self._t0 = time.monotonic()
        self._img = 0
        self.log("task", text=task_text)

    def log(self, kind: str, **data: Any) -> None:
        rec = {"t": round(time.monotonic() - self._t0, 3), "kind": kind, **_strip_images(_jsonable(data))}
        self._f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self._f.flush()

    def save_image(self, png: bytes) -> str:
        self._img += 1
        name = f"shot-{self._img:03d}.png"
        (self.dir / name).write_bytes(png)
        return name

    def close(self) -> None:
        self._f.close()


class NullTrajectory:
    def log(self, kind: str, **data: Any) -> None:
        pass

    def save_image(self, png: bytes) -> str:
        return ""

    def close(self) -> None:
        pass
