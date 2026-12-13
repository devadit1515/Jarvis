import asyncio

import numpy as np
import pytest

from jarvis.voice import frames
from jarvis.voice.pipeline import VoicePipeline

SPEECH = (np.sin(np.linspace(0, 200, 320)) * 8000).astype("<i2").tobytes()
SILENCE = bytes(640)


class EnergyVad:
    def is_speech(self, pcm: bytes) -> bool:
        return np.abs(np.frombuffer(pcm, "<i2")).mean() > 500


class FakeWake:
    def __init__(self):
        self.fire_at = set()
        self.n = 0

    def process(self, pcm: bytes) -> bool:
        self.n += 1
        return self.n in self.fire_at


class FakeStt:
    def __init__(self, text="open notepad"):
        self.text = text
        self.got = None

    async def transcribe(self, pcm: bytes) -> str:
        self.got = pcm
        return self.text


class FakeTts:
    async def synthesize(self, text: str):
        yield b"\x01\x00" * 2400  # 0.1 s at 24 kHz
        yield b"\x01\x00" * 2400


class Sink:
    def __init__(self):
        self.submitted = []
        self.killed = 0
        self.paused = []
        self.resumed = 0
        self.binary = []
        self.events = []

    async def submit(self, text):
        self.submitted.append(text)

    def kill(self):
        self.killed += 1

    def pause(self, reason):
        self.paused.append(reason)

    def resume(self):
        self.resumed += 1

    def resume_voice_pause(self):
        self.voice_resumed = getattr(self, "voice_resumed", 0) + 1

    def is_idle(self):
        return True

    def send_audio(self, data):
        self.binary.append(frames.decode(data))

    def broadcast(self, m, p):
        self.events.append((m, p))


@pytest.fixture
def rig():
    sink = Sink()
    wake = FakeWake()
    stt = FakeStt()
    p = VoicePipeline(EnergyVad(), wake, stt, FakeTts(), sink, clock=None)
    return p, sink, wake, stt


async def push(p, pcm, n, t0=0.0):
    t = t0
    for _ in range(n):
        await p.on_mic(pcm, t)
        t += 0.02
    return t


async def test_wake_then_speech_then_silence_submits_transcript(rig):
    p, sink, wake, stt = rig
    wake.fire_at = {1}
    t = await push(p, SILENCE, 1)
    t = await push(p, SPEECH, 40, t)
    await push(p, SILENCE, 50, t)
    await p.idle()
    assert sink.submitted == ["open notepad"]
    assert stt.got is not None and len(stt.got) >= 40 * 640
    assert ("caption", {"text": "open notepad", "role": "user"}) in sink.events


async def test_preroll_keeps_audio_from_just_before_listening(rig):
    p, sink, wake, stt = rig
    t = await push(p, SPEECH, 10)  # speech before the wake fires
    wake.fire_at = {wake.n + 1}
    t = await push(p, SPEECH, 30, t)
    await push(p, SILENCE, 50, t)
    await p.idle()
    assert len(stt.got) >= 30 * 640 + 5 * 640  # includes some preroll


async def test_ptt_round_trip(rig):
    p, sink, wake, stt = rig
    await p.on_ptt(True, 0.0)
    t = await push(p, SPEECH, 20)
    await p.on_ptt(False, t)
    await p.idle()
    assert sink.submitted == ["open notepad"]


async def test_speak_streams_tts_frames_to_shell(rig):
    p, sink, wake, stt = rig
    await p.speak("Opening Notepad.")
    await p.idle()
    kinds = [k for k, _, _ in sink.binary]
    assert kinds == [frames.TTS, frames.TTS]
    seqs = [s for _, s, _ in sink.binary]
    assert seqs == sorted(seqs)


async def test_barge_in_flushes_and_pauses(rig):
    p, sink, wake, stt = rig
    p.machine.on_wake(0.0)
    t = await push(p, SPEECH, 20)
    t = await push(p, SILENCE, 50, t)
    await p.idle()
    assert sink.submitted == ["open notepad"]
    sink.submitted.clear()
    stt.text = "wait"
    await p.on_playback(True, t)
    t = await push(p, SPEECH, 20, t)  # talk over it
    assert frames.FLUSH in [k for k, _, _ in sink.binary]
    assert sink.paused == ["voice"]
    await push(p, SILENCE, 50, t)
    await p.idle()
    assert sink.submitted == []  # "wait" keeps the agent paused, it is not a new task


@pytest.mark.parametrize("said,expect", [("continue", "resume"), ("go on", "resume"), ("stop", "kill"),
                                         ("cancel that", "kill"), ("play some jazz instead", "submit")])  # fmt: skip
async def test_voice_commands(rig, said, expect):
    p, sink, wake, stt = rig
    stt.text = said
    await p.on_ptt(True, 0.0)
    t = await push(p, SPEECH, 20)
    await p.on_ptt(False, t)
    await p.idle()
    if expect == "resume":
        assert sink.resumed == 1 and sink.submitted == []
    elif expect == "kill":
        assert sink.killed == 1 and sink.submitted == []
    else:
        assert sink.submitted == [said]


async def test_empty_transcript_is_ignored(rig):
    p, sink, wake, stt = rig
    stt.text = "  "
    await p.on_ptt(True, 0.0)
    t = await push(p, SPEECH, 20)
    await p.on_ptt(False, t)
    await p.idle()
    assert sink.submitted == []


@pytest.mark.parametrize("raw,clean", [("Hey Jarvis, open Notepad.", "open Notepad."), ("jarvis play music", "play music"),
                                       ("OK Jarvis... stop", "stop"), ("Open Jarvis docs", "Open Jarvis docs")])  # fmt: skip
def test_strip_wake_phrase(raw, clean):
    from jarvis.voice.pipeline import strip_wake_phrase

    assert strip_wake_phrase(raw) == clean


async def test_wake_phrase_only_is_ignored(rig):
    p, sink, wake, stt = rig
    stt.text = "Hey Jarvis."
    await p.on_ptt(True, 0.0)
    t = await push(p, SPEECH, 20)
    await p.on_ptt(False, t)
    await p.idle()
    assert sink.submitted == []


async def _barge(p, sink, stt, said):
    p.machine.on_wake(0.0)
    t = await push(p, SPEECH, 20)
    t = await push(p, SILENCE, 50, t)
    await p.idle()
    sink.submitted.clear()
    stt.text = said
    await p.on_playback(True, t)
    t = await push(p, SPEECH, 20, t)
    await push(p, SILENCE, 50, t)
    await p.idle()


async def test_barge_in_with_new_content_needs_wake_word(rig):
    p, sink, wake, stt = rig
    await _barge(p, sink, stt, "buy the most expensive one")
    assert sink.submitted == []
    assert any("Hey Jarvis" in e[1].get("text", "") for e in sink.events if e[0] == "caption")


async def test_barge_in_addressed_to_jarvis_is_submitted(rig):
    p, sink, wake, stt = rig
    await _barge(p, sink, stt, "Hey Jarvis, play some jazz instead")
    assert sink.submitted == ["play some jazz instead"]


async def test_echo_of_own_speech_is_ignored(rig):
    p, sink, wake, stt = rig
    await p.speak("Opening Spotify and searching for the song now.")
    await p.idle()
    stt.text = "opening spotify searching for the song"
    await p.on_ptt(True, 0.0)
    t = await push(p, SPEECH, 20)
    await p.on_ptt(False, t)
    await p.idle()
    assert sink.submitted == []


async def test_false_barge_in_resumes_voice_pause(rig):
    p, sink, wake, stt = rig
    await _barge(p, sink, stt, "")
    assert getattr(sink, "voice_resumed", 0) == 1


async def test_reset_drops_half_heard_utterance(rig):
    p, sink, wake, stt = rig
    await p.on_ptt(True, 0.0)
    await push(p, SPEECH, 20)
    p.reset()
    await push(p, SILENCE, 60, 1.0)
    await p.idle()
    assert sink.submitted == []
