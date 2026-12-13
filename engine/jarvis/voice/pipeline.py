"""Hand-rolled asyncio voice pipeline.

mic frames -> wake word + VAD -> TurnMachine -> STT -> agent
narration  -> TTS (sentence by sentence) -> shell playback
talking over TTS -> flush playback, pause the agent, listen

Engines (VAD, wake word, STT, TTS) are injected so local and cloud
providers are interchangeable and the logic is testable with fakes.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import deque
from typing import AsyncIterator, Protocol

from jarvis.voice import frames
from jarvis.voice.turns import Action, Mode, TurnMachine

log = logging.getLogger(__name__)

RESUME_WORDS = {"continue", "go on", "carry on", "resume", "keep going", "go ahead", "proceed"}
STOP_WORDS = {"stop", "cancel", "cancel that", "never mind", "nevermind", "abort", "stop it", "forget it"}
WAIT_WORDS = {"wait", "hold on", "pause", "one second", "hang on", "just a sec", "wait a second"}


class Vad(Protocol):
    def is_speech(self, pcm: bytes) -> bool: ...


class WakeWord(Protocol):
    def process(self, pcm: bytes) -> bool: ...


class Stt(Protocol):
    async def transcribe(self, pcm: bytes) -> str: ...


class Tts(Protocol):
    def synthesize(self, text: str) -> AsyncIterator[bytes]: ...


class Sink(Protocol):
    """What the pipeline drives: the agent, task control and the shell."""

    async def submit(self, text: str) -> None: ...

    def kill(self) -> None: ...

    def pause(self, reason: str) -> None: ...

    def resume(self) -> None: ...

    def send_audio(self, data: bytes) -> None: ...

    def broadcast(self, method: str, params: dict) -> None: ...


_WAKE_PREFIX = re.compile(r"^\s*(?:(?:hey|hi|ok|okay)\s+)?jarvis\b[\s,.!?]*", re.IGNORECASE)


def strip_wake_phrase(text: str) -> str:
    """'Hey Jarvis, open Notepad.' -> 'open Notepad.'"""
    return _WAKE_PREFIX.sub("", text, count=1).strip()


def _norm(text: str) -> str:
    return re.sub(r"[^a-z' ]+", "", text.lower()).strip()


class VoicePipeline:
    def __init__(self, vad: Vad, wake: WakeWord | None, stt: Stt, tts: Tts, sink: Sink, *, clock=None,
                 preroll: float = 0.3) -> None:  # fmt: skip
        self.vad, self.wake, self.stt, self.tts, self.sink = vad, wake, stt, tts, sink
        self.machine = TurnMachine()
        self._buf = bytearray()
        self._preroll: deque[bytes] = deque(maxlen=max(1, int(preroll / 0.02)))
        self._seq = 0
        self._tasks: set[asyncio.Task] = set()
        self._tts_queue: asyncio.Queue[str] = asyncio.Queue()
        self._tts_task: asyncio.Task | None = None
        self.muted = False  # narration off: captions only
        self.wake_enabled = lambda: True

    # ---------------------------------------------------------- inputs
    async def on_mic(self, pcm: bytes, t: float) -> None:
        actions: list[Action] = []
        woke = self.wake.process(pcm) if self.wake else False  # always fed: the model needs continuous audio
        woke = woke and self.wake_enabled()
        if woke and self.machine.mode is not Mode.LISTENING:
            actions += self.machine.on_wake(t)
            self._apply_listen_start(actions)
        speech = self.vad.is_speech(pcm)
        if self.machine.mode is Mode.LISTENING:
            self._buf += pcm
            if self._streaming:
                self.stt.feed(pcm)
        else:
            self._preroll.append(pcm)
        frame_actions = self.machine.on_frame(speech, t)
        if Action.BARGE_IN in frame_actions:
            self._apply_listen_start(frame_actions)
        actions += frame_actions
        await self._handle(actions)

    async def on_ptt(self, down: bool, t: float) -> None:
        actions = self.machine.on_ptt(down, t)
        self._apply_listen_start(actions)
        await self._handle(actions)

    async def on_playback(self, playing: bool, t: float) -> None:
        """The shell reports when TTS audio actually starts and stops playing."""
        self.machine.on_tts(playing, t)
        self.sink.broadcast("orb", {"mode": "speaking" if playing else self._orb_for_mode()})

    def on_agent_done(self, t: float) -> None:
        self.machine.on_agent_done(t)

    # ---------------------------------------------------------- outputs
    async def speak(self, text: str) -> None:
        if self.muted or not text.strip():
            return
        self._tts_queue.put_nowait(text)
        if self._tts_task is None or self._tts_task.done():
            self._tts_task = asyncio.create_task(self._tts_loop())

    async def idle(self) -> None:
        """Wait for pending transcriptions and queued speech (tests, shutdown)."""
        while True:
            pending = list(self._tasks)
            if self._tts_task and not self._tts_task.done():
                pending.append(self._tts_task)
            if not pending:
                return
            await asyncio.gather(*pending, return_exceptions=True)

    # ---------------------------------------------------------- internals
    @property
    def _streaming(self) -> bool:
        return hasattr(self.stt, "begin") and hasattr(self.stt, "feed") and hasattr(self.stt, "finish")

    def _apply_listen_start(self, actions: list[Action]) -> None:
        if Action.START_LISTENING in actions or Action.BARGE_IN in actions:
            self._buf = bytearray(b"".join(self._preroll))
            if self._streaming:
                self.stt.begin()
                if self._buf:
                    self.stt.feed(bytes(self._buf))

    def _orb_for_mode(self) -> str:
        return {Mode.IDLE: "idle", Mode.LISTENING: "listening", Mode.THINKING: "thinking",
                Mode.SPEAKING: "speaking"}[self.machine.mode]  # fmt: skip

    async def _handle(self, actions: list[Action]) -> None:
        for a in actions:
            if a is Action.START_LISTENING:
                self.sink.broadcast("orb", {"mode": "listening"})
            elif a is Action.CANCEL_LISTENING:
                self.sink.broadcast("orb", {"mode": "idle"})
            elif a is Action.BARGE_IN:
                self._flush_tts()
                self.sink.pause("voice")
                self.sink.broadcast("orb", {"mode": "listening"})
            elif a is Action.END_OF_TURN:
                audio = bytes(self._buf)
                self._buf = bytearray()
                self.sink.broadcast("orb", {"mode": "thinking"})
                task = asyncio.create_task(self._transcribe_and_route(audio))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

    async def _transcribe_and_route(self, audio: bytes) -> None:
        try:
            text = (await (self.stt.finish() if self._streaming else self.stt.transcribe(audio))).strip()
            text = strip_wake_phrase(text)
        except Exception:
            log.exception("transcription failed")
            text = ""
        said = _norm(text)
        if not said:
            self.machine.on_agent_done(0)
            self.sink.broadcast("orb", {"mode": "idle"})
            return
        self.sink.broadcast("caption", {"text": text, "role": "user"})
        if said in RESUME_WORDS:
            self.sink.resume()
        elif said in STOP_WORDS:
            self.sink.kill()
            self.machine.on_agent_done(0)
        elif said in WAIT_WORDS:
            self.sink.pause("voice")
        else:
            await self.sink.submit(text)

    async def _tts_loop(self) -> None:
        while not self._tts_queue.empty():
            text = self._tts_queue.get_nowait()
            try:
                async for chunk in self.tts.synthesize(text):
                    self._seq += 1
                    self.sink.send_audio(frames.encode(frames.TTS, self._seq, chunk))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("TTS failed for %r", text)

    def _flush_tts(self) -> None:
        if self._tts_task and not self._tts_task.done():
            self._tts_task.cancel()
        self._tts_queue = asyncio.Queue()
        self._seq += 1
        self.sink.send_audio(frames.encode(frames.FLUSH, self._seq))
