"""Voice stack smoke test without a microphone or speakers.

Kokoro speaks a command, the audio is resampled to 16 kHz and fed through the
real VAD, wake word and STT in 20 ms frames, as the shell would send it.

    uv run python evals/voice_smoke.py
"""

from __future__ import annotations

import asyncio
import sys
import time

import numpy as np

from jarvis.voice.engines import HeyJarvis, KokoroTts, MoonshineStt, SileroVad, models_dir


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    n = int(len(x) * dst / src)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


async def main() -> int:
    root = models_dir()
    t = time.perf_counter()
    tts = KokoroTts(root / "kokoro")
    vad = SileroVad(root / "silero-vad" / "silero_vad.onnx")
    wake = HeyJarvis(root / "openwakeword")
    stt = MoonshineStt(root / "moonshine")
    print(f"loaded all engines in {time.perf_counter() - t:.1f}s")

    t = time.perf_counter()
    first = None
    chunks = []
    async for c in tts.synthesize("Hey Jarvis, open Notepad. Then type hello world."):
        first = first or time.perf_counter() - t
        chunks.append(c)
    pcm24 = np.frombuffer(b"".join(chunks), "<i2").astype(np.float32) / 32768
    print(f"TTS: first audio {first:.2f}s, {len(pcm24) / 24000:.1f}s of speech")

    pcm16 = (resample(pcm24, 24000, 16000) * 32767).astype("<i2")
    silence = np.zeros(16000, "<i2")
    stream = np.concatenate([silence, pcm16, silence])
    woke_at, speech_frames = None, 0
    for i in range(0, len(stream) - 320, 320):
        frame = stream[i : i + 320].tobytes()
        if vad.is_speech(frame):
            speech_frames += 1
        if woke_at is None and wake.process(frame):
            woke_at = i / 16000
    print(f"VAD: {speech_frames * 0.02:.1f}s of speech detected; wake word fired at {woke_at}s")

    partials = []
    stt.on_partial = partials.append
    stt.begin()
    raw = pcm16.tobytes()
    for i in range(0, len(raw), 640):  # stream at real-time pace, as the mic would
        stt.feed(raw[i : i + 640])
        await asyncio.sleep(0.02)
    t = time.perf_counter()
    text = await stt.finish()
    print(f"STT streaming: final transcript {time.perf_counter() - t:.2f}s after end of speech: {text!r}")
    print(f"   {len(partials)} partial captions, e.g. {partials[len(partials) // 2] if partials else None!r}")
    ok = woke_at is not None and "notepad" in text.lower() and speech_frames > 50
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
