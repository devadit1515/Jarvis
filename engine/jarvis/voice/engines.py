"""Concrete local voice engines, chosen by the Phase 0 benchmark (docs/spike4_voice.md):

STT   Moonshine medium-streaming (moonshine-voice), CPU
TTS   Kokoro-82M int8 (kokoro-onnx), CPU with 8 intra-op threads
VAD   Silero VAD v6 (raw onnxruntime, no torch)
Wake  openWakeWord pre-trained hey_jarvis (personal, non-commercial use only)
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import os
import re
from pathlib import Path
from typing import AsyncIterator

import numpy as np

from jarvis.config import app_dir

log = logging.getLogger(__name__)

SR = 16000
TTS_THREADS = 8  # onnxruntime's default spreads over low-power cores and halves speed on this CPU
TTS_VOICE = "af_heart"
TTS_CHUNK = 24000 // 5  # 200 ms of 24 kHz audio per frame sent to the shell
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def models_dir() -> Path:
    if env := os.environ.get("JARVIS_MODELS"):
        return Path(env)
    repo = Path(__file__).resolve().parents[3] / "models"
    return repo if repo.is_dir() else app_dir() / "models"


def _pcm16_to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0


# ---------------------------------------------------------------- VAD
class SileroVad:
    """512-sample windows with 64 samples of context and a recurrent state;
    20 ms frames are buffered and the last window's probability is reused."""

    WINDOW, CONTEXT = 512, 64

    def __init__(self, path: Path, threshold: float = 0.5) -> None:
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
        self.threshold = threshold
        self.state = np.zeros((2, 1, 128), np.float32)
        self.context = np.zeros((1, self.CONTEXT), np.float32)
        self.buf = np.zeros(0, np.float32)
        self.prob = 0.0
        self._sr = np.array(SR, np.int64)

    def is_speech(self, pcm: bytes) -> bool:
        self.buf = np.concatenate([self.buf, _pcm16_to_float(pcm)])
        while len(self.buf) >= self.WINDOW:
            x = self.buf[: self.WINDOW]
            self.buf = self.buf[self.WINDOW :]
            inp = np.concatenate([self.context, x[None, :]], axis=1)
            out, self.state = self.sess.run(None, {"input": inp, "state": self.state, "sr": self._sr})
            self.context = inp[:, -self.CONTEXT :]
            self.prob = float(out[0][0])
        return self.prob >= self.threshold


# ---------------------------------------------------------------- wake word
class HeyJarvis:
    def __init__(self, folder: Path, threshold: float = 0.5, patience: int = 2) -> None:
        from openwakeword.model import Model

        self.model = Model(
            wakeword_models=[str(folder / "hey_jarvis_v0.1.onnx")],
            inference_framework="onnx",
            melspec_model_path=str(folder / "melspectrogram.onnx"),
            embedding_model_path=str(folder / "embedding_model.onnx"),
        )
        self.key = next(iter(self.model.models))
        self.threshold = threshold
        # openWakeWord scores 80 ms windows; with 20 ms frames each window shows up in 4 frames.
        # Requiring `patience` consecutive windows rejects one-off near misses ("hey Travis" scored
        # 0.64 for a single window in the benchmark). The library's own patience option never fires
        # with 20 ms frames, so it's done here.
        self.needed_frames = patience * 4
        self._run = 0

    def process(self, pcm: bytes) -> bool:
        score = self.model.predict(np.frombuffer(pcm, "<i2")).get(self.key, 0.0)
        self._run = self._run + 1 if score >= self.threshold else 0
        if self._run >= self.needed_frames:
            self._run = 0
            self.model.reset()
            return True
        return False


# ---------------------------------------------------------------- STT
class MoonshineStt:
    """Streaming: audio is fed while the user talks (begin/feed/finish), so only
    the tail remains to decode when they stop. transcribe() is the batch fallback."""

    def __init__(self, cache_root: Path) -> None:
        from moonshine_voice.download import get_model_for_language
        from moonshine_voice.moonshine_api import ModelArch
        from moonshine_voice.transcriber import LineTextChanged, Transcriber

        path, _ = get_model_for_language("en", ModelArch.MEDIUM_STREAMING, cache_root=cache_root)
        self.tr = Transcriber(path, ModelArch.MEDIUM_STREAMING, update_interval=0.5)
        self._line_changed = LineTextChanged
        self._pool = concurrent.futures.ThreadPoolExecutor(1, "jarvis-stt")  # all stream calls on one thread
        self._stream = None
        self._pending = bytearray()
        self.on_partial = None  # callable(text) for live captions

    # ---- streaming
    def begin(self) -> None:
        self._pending = bytearray()
        self._pool.submit(self._begin_sync)

    def _begin_sync(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
            except Exception:
                pass
        self._stream = self.tr.create_stream(update_interval=0.5)

        def on_event(ev):
            if isinstance(ev, self._line_changed) and self.on_partial:
                self.on_partial(ev.line.text)

        self._stream.add_listener(on_event)
        self._stream.start()

    def feed(self, pcm: bytes) -> None:
        self._pending += pcm
        if len(self._pending) >= SR // 10 * 2:  # hand over 100 ms at a time
            chunk, self._pending = bytes(self._pending), bytearray()
            self._pool.submit(self._feed_sync, chunk)

    def _feed_sync(self, pcm: bytes) -> None:
        if self._stream is not None:
            self._stream.add_audio(_pcm16_to_float(pcm).tolist(), SR)

    def cancel(self) -> None:
        self._pending = bytearray()
        self._pool.submit(self._cancel_sync)

    def _cancel_sync(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass

    async def finish(self) -> str:
        tail, self._pending = bytes(self._pending), bytearray()
        return await asyncio.wrap_future(self._pool.submit(self._finish_sync, tail))

    def _finish_sync(self, tail: bytes) -> str:
        if self._stream is None:
            return ""
        if tail:
            self._stream.add_audio(_pcm16_to_float(tail).tolist(), SR)
        stream, self._stream = self._stream, None
        return _text_of(stream.stop())

    # ---- batch
    def _transcribe_sync(self, pcm: bytes) -> str:
        audio = _pcm16_to_float(pcm)
        stream = self.tr.create_stream(update_interval=0.5)
        stream.start()
        step = SR // 10
        for i in range(0, len(audio), step):
            stream.add_audio(audio[i : i + step].tolist(), SR)
        return _text_of(stream.stop())

    async def transcribe(self, pcm: bytes) -> str:
        return await asyncio.wrap_future(self._pool.submit(self._transcribe_sync, pcm))


def _text_of(result) -> str:
    if isinstance(result, str):
        return result.strip()
    lines = getattr(result, "lines", None)
    if lines is not None:
        return " ".join(getattr(ln, "text", str(ln)) for ln in lines).strip()
    return str(getattr(result, "text", result) or "").strip()


# ---------------------------------------------------------------- TTS
class KokoroTts:
    def __init__(self, folder: Path, voice: str = TTS_VOICE) -> None:
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        so = ort.SessionOptions()
        so.intra_op_num_threads = TTS_THREADS
        sess = ort.InferenceSession(str(folder / "kokoro-v1.0.int8.onnx"), so, providers=["CPUExecutionProvider"])
        self.k = Kokoro.from_session(sess, str(folder / "voices-v1.0.bin"))
        self.voice = voice
        self.k.create("Warm up.", voice=voice, lang="en-us")  # first call is slow; pay it at startup

    def _synth(self, text: str) -> bytes:
        audio, _sr = self.k.create(text, voice=self.voice, lang="en-us")
        return (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        # kokoro-onnx doesn't split sentences; doing it here gets the first sound out ~4x sooner
        for sentence in (s for s in _SENTENCE_SPLIT.split(text.strip()) if s):
            pcm = await asyncio.to_thread(self._synth, sentence)
            for i in range(0, len(pcm), TTS_CHUNK * 2):
                yield pcm[i : i + TTS_CHUNK * 2]


# ---------------------------------------------------------------- assembly
def load_local_engines():
    """Slow (seconds): load the models. Safe to call from a worker thread.
    Returns (vad, wake, stt, tts), or None when the models aren't installed."""
    root = models_dir()
    needed = [
        root / "silero-vad" / "silero_vad.onnx",
        root / "openwakeword" / "hey_jarvis_v0.1.onnx",
        root / "kokoro" / "kokoro-v1.0.int8.onnx",
        root / "kokoro" / "voices-v1.0.bin",
    ]
    missing = [str(p) for p in needed if not p.exists()]
    if missing:
        log.warning("voice models missing (%s); voice disabled. Run: uv run python -m jarvis.voice.fetch", missing)
        return None
    import time

    parts = []
    for label, make in (
        ("VAD", lambda: SileroVad(root / "silero-vad" / "silero_vad.onnx")),
        ("wake word", lambda: HeyJarvis(root / "openwakeword")),
        ("STT", lambda: MoonshineStt(root / "moonshine")),
        ("TTS", lambda: KokoroTts(root / "kokoro")),
    ):
        t = time.perf_counter()
        parts.append(make())
        log.info("loaded %s in %.1fs", label, time.perf_counter() - t)
    return tuple(parts)


def assemble_pipeline(engine, parts):
    """Fast: wire loaded engines into a pipeline. Call on the event loop."""
    from jarvis.voice.bridge import EngineVoiceSink
    from jarvis.voice.pipeline import VoicePipeline

    vad, wake, stt, tts = parts
    sink = EngineVoiceSink(engine, lambda data, kinds=None: engine.send_binary(data, kinds))
    loop = asyncio.get_running_loop()
    # live captions while the user speaks (called on the STT thread)
    stt.on_partial = lambda text: loop.call_soon_threadsafe(
        engine._broadcast, "caption", {"text": text, "role": "user", "partial": True}
    )
    return VoicePipeline(vad, wake, stt, tts, sink)
