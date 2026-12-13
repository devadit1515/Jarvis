"""Download the local voice models (about 560 MB) into the models folder.

    uv run python -m jarvis.voice.fetch
"""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

from jarvis.voice.engines import models_dir

KOKORO_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = {"kokoro-v1.0.int8.onnx": 92361271, "voices-v1.0.bin": 28214398}
SILERO_URL = "https://github.com/snakers4/silero-vad/raw/v6.3/src/silero_vad/data/silero_vad.onnx"


def fetch(url: str, dest: Path, expected_size: int | None = None) -> None:
    if dest.exists() and (expected_size is None or dest.stat().st_size == expected_size):
        print(f"  ok      {dest.name}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"  get     {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "jarvis-model-fetch/0.1"})
    with urllib.request.urlopen(req) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    if expected_size is not None and tmp.stat().st_size != expected_size:
        raise RuntimeError(f"size mismatch for {dest.name}: {tmp.stat().st_size} != {expected_size}")
    tmp.replace(dest)
    print(f"  saved   {dest.name}")


def main() -> int:
    root = models_dir()
    print(f"models folder: {root}")
    print("kokoro (TTS)")
    for name, size in KOKORO_FILES.items():
        fetch(KOKORO_BASE + name, root / "kokoro" / name, size)
    print("silero (VAD)")
    fetch(SILERO_URL, root / "silero-vad" / "silero_vad.onnx")
    print("openWakeWord hey_jarvis (personal, non-commercial use)")
    from openwakeword.utils import download_models

    download_models(model_names=["hey_jarvis"], target_directory=str(root / "openwakeword"))
    print("moonshine medium-streaming (STT)")
    from moonshine_voice.download import get_model_for_language
    from moonshine_voice.moonshine_api import ModelArch

    get_model_for_language("en", ModelArch.MEDIUM_STREAMING, cache_root=root / "moonshine")
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
