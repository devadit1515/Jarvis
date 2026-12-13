"""Download every model the voice spike needs into <repo>/models/<name>/.

Re-runnable: files that already exist with the expected size are skipped.
Sources are the official ones only:
  - Kokoro: GitHub release model-files-v1.0 of thewh1teagle/kokoro-onnx
  - Silero VAD: snakers4/silero-vad, tag v6.3 (raw ONNX, no torch)
  - openWakeWord: the package's own download_models() helper (GitHub release v0.5.1)
  - Moonshine: the moonshine-voice package's own downloader (download.moonshine.ai)
  - Whisper: Hugging Face via faster_whisper.download_model()

Usage:
  uv run --project spikes/voice python spikes/voice/fetch_models.py [--skip-turbo]
"""

from __future__ import annotations

import os

# No telemetry from huggingface_hub; set before any import that pulls it in.
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("DO_NOT_TRACK", "1")

import argparse
import sys
import urllib.request
from pathlib import Path

from common import MODELS_DIR, WHISPER_MODELS

KOKORO_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = {
    "kokoro-v1.0.onnx": 325532387,
    "kokoro-v1.0.int8.onnx": 92361271,
    "voices-v1.0.bin": 28214398,
    "kokoro-v1.0.fp16-gpu.onnx": 177464787,  # only used by kokoro_dml.py
}
SILERO_URL = "https://github.com/snakers4/silero-vad/raw/v6.3/src/silero_vad/data/silero_vad.onnx"


def fetch(url: str, dest: Path, expected_size: int | None = None) -> None:
    if dest.exists() and (expected_size is None or dest.stat().st_size == expected_size):
        print(f"  ok      {dest.relative_to(MODELS_DIR)} ({dest.stat().st_size:,} B)")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"  get     {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "voice-spike/0.1"})
    with urllib.request.urlopen(req) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    if expected_size is not None and tmp.stat().st_size != expected_size:
        raise RuntimeError(f"size mismatch for {dest}: {tmp.stat().st_size} != {expected_size}")
    tmp.replace(dest)
    print(f"  saved   {dest.relative_to(MODELS_DIR)} ({dest.stat().st_size:,} B)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-turbo", action="store_true", help="skip large-v3-turbo (1.6 GB)")
    args = ap.parse_args()

    print("kokoro")
    for name, size in KOKORO_FILES.items():
        fetch(KOKORO_BASE + name, MODELS_DIR / "kokoro" / name, size)

    print("silero-vad v6.3")
    fetch(SILERO_URL, MODELS_DIR / "silero-vad" / "silero_vad.onnx")

    print("openwakeword")
    from openwakeword.utils import download_models

    oww_dir = MODELS_DIR / "openwakeword"
    download_models(model_names=["hey_jarvis"], target_directory=str(oww_dir))
    for p in sorted(oww_dir.iterdir()):
        print(f"  ok      {p.relative_to(MODELS_DIR)} ({p.stat().st_size:,} B)")

    print("moonshine")
    from moonshine_voice.download import get_model_for_language
    from moonshine_voice.moonshine_api import ModelArch

    for arch in (ModelArch.TINY_STREAMING, ModelArch.SMALL_STREAMING, ModelArch.MEDIUM_STREAMING):
        path, _ = get_model_for_language("en", arch, cache_root=MODELS_DIR / "moonshine")
        print(f"  ok      {arch.name}: {path}")

    print("whisper (CTranslate2)")
    from faster_whisper import download_model

    for name in WHISPER_MODELS:
        if args.skip_turbo and name == "large-v3-turbo":
            continue
        out = MODELS_DIR / "whisper" / name
        download_model(name, output_dir=str(out))
        size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
        print(f"  ok      whisper/{name} ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    sys.exit(main())
