"""Connects a VoicePipeline to the engine: agent, task control, shell audio."""

from __future__ import annotations

import asyncio
import logging
import time

from jarvis.safety.control import ControlState
from jarvis.voice import frames
from jarvis.voice.pipeline import VoicePipeline

log = logging.getLogger(__name__)


class EngineVoiceSink:
    def __init__(self, engine, send_binary) -> None:
        self.engine = engine
        self._send_binary = send_binary  # (bytes, kinds) -> None, thread-safe

    async def submit(self, text: str) -> None:
        if self.engine.agent is None:
            return
        try:
            await self.engine.ensure_consent()  # voice is no back door around first-run consent
        except Exception as e:
            self.engine._broadcast("caption", {"text": str(e), "role": "assistant"})
            return
        await self.engine.agent.submit(text, echo_caption=False)

    def kill(self) -> None:
        self.engine.control.kill()

    def pause(self, reason: str) -> None:
        self.engine.control.pause(reason)

    def resume(self) -> None:
        self.engine.control.resume()

    def resume_voice_pause(self) -> None:
        c = self.engine.control
        if c.state is ControlState.PAUSED and c.pause_reason == "voice":
            c.resume(clear_lockout=False)

    def is_idle(self) -> bool:
        return self.engine.control.state is ControlState.IDLE

    def send_audio(self, data: bytes) -> None:
        self._send_binary(data, {"shell"})

    def broadcast(self, method: str, params: dict) -> None:
        self.engine._broadcast(method, params)


def attach_voice(engine, pipeline: VoicePipeline, loop: asyncio.AbstractEventLoop) -> None:
    """Wire mic frames, playback reports, PTT, narration and agent-done into the pipeline."""

    def run(coro) -> None:
        # callers may be on the hook thread or a worker thread
        asyncio.run_coroutine_threadsafe(coro, loop)

    async def on_binary(data: bytes, client) -> None:
        # mic audio is user authority: only the privileged shell may send it, never a process
        # that merely read the runtime token
        if not engine.settings.voice or not getattr(client, "privileged", False):
            return
        try:
            kind, _seq, payload = frames.decode(data)
        except ValueError:
            return
        if kind == frames.MIC and len(payload) == frames.MIC_FRAME_BYTES:
            await pipeline.on_mic(payload, time.monotonic())

    def playback(playing: bool):
        run(pipeline.on_playback(bool(playing), time.monotonic()))

    engine.dispatcher.register("audio.playback", playback)
    engine.voice_binary_handler = on_binary

    if engine.hooks is not None and hasattr(engine.hooks, "on_ptt"):
        engine.hooks.on_ptt = lambda down: run(pipeline.on_ptt(down, time.monotonic())) if engine.settings.voice else None

    if engine.agent is not None:
        narrator = engine.agent.narrator

        def tts(text: str) -> None:
            if engine.settings.voice and engine.settings.narration != "off":
                run(pipeline.speak(text))

        narrator.tts = tts

    def on_state(state: ControlState, reason: str) -> None:
        if state is ControlState.IDLE:
            # may fire on the hook thread (kill switch): touch the turn machine on the loop only
            loop.call_soon_threadsafe(pipeline.on_agent_done, time.monotonic())

    engine.control.add_listener(on_state)

    def on_settings(settings) -> None:
        if not settings.voice:
            pipeline.reset()

    engine.settings_listeners.append(on_settings)
    pipeline.wake_enabled = lambda: engine.settings.wake_word
