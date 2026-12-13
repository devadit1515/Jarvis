"""Turn-taking and barge-in, as a pure state machine over 20 ms VAD decisions.

IDLE       waiting for the wake word or push-to-talk
LISTENING  capturing an utterance; silence (or PTT release) ends the turn
THINKING   the agent is working; ordinary speech is ignored
SPEAKING   TTS is playing; >= 250 ms of sustained speech interrupts (barge-in)

The machine only decides. The voice pipeline carries out the actions:
start/stop buffering audio, transcribe, flush TTS, cancel the model stream.
"""

from __future__ import annotations

from enum import Enum, auto


class Mode(Enum):
    IDLE = auto()
    LISTENING = auto()
    THINKING = auto()
    SPEAKING = auto()


class Action(Enum):
    START_LISTENING = auto()  # start buffering mic audio (and partial captions)
    USER_SPEECH_STARTED = auto()
    END_OF_TURN = auto()  # transcribe the buffered utterance and hand it to the agent
    CANCEL_LISTENING = auto()  # nothing was said
    BARGE_IN = auto()  # flush TTS, cancel the model stream, listen to the interruption


class TurnMachine:
    def __init__(
        self,
        end_silence: float = 0.7,
        min_speech: float = 0.15,
        barge_in: float = 0.25,
        no_speech_timeout: float = 5.0,
        max_utterance: float = 30.0,
    ) -> None:
        self.end_silence = end_silence
        self.min_speech = min_speech
        self.barge_in = barge_in
        self.no_speech_timeout = no_speech_timeout
        self.max_utterance = max_utterance  # hard cap, even with push-to-talk held (a lost key-up can't strand us)
        self.mode = Mode.IDLE
        self._ptt = False
        self._agent_busy = False
        self._speech_run_start: float | None = None  # start of the current run of speech frames
        self._silence_since: float | None = None
        self._heard_speech = False
        self._listen_started = 0.0

    # ---------------------------------------------------------- triggers
    def on_wake(self, t: float) -> list[Action]:
        out: list[Action] = []
        if self.mode in (Mode.THINKING, Mode.SPEAKING):
            out.append(Action.BARGE_IN)
        if self.mode is not Mode.LISTENING:
            self._start_listening(t)
            out.append(Action.START_LISTENING)
        return out

    def on_ptt(self, down: bool, t: float) -> list[Action]:
        if down:
            self._ptt = True
            return self.on_wake(t)
        self._ptt = False
        if self.mode is Mode.LISTENING:
            return self._end_turn()
        return []

    def on_tts(self, playing: bool, t: float) -> list[Action]:
        if playing and self.mode in (Mode.THINKING, Mode.IDLE):
            self.mode = Mode.SPEAKING
            self._speech_run_start = None
        elif not playing and self.mode is Mode.SPEAKING:
            self.mode = Mode.THINKING if self._agent_busy else Mode.IDLE
        return []

    def on_agent_done(self, t: float) -> list[Action]:
        self._agent_busy = False
        if self.mode is Mode.THINKING:
            self.mode = Mode.IDLE
        return []

    # ---------------------------------------------------------- per frame
    def on_frame(self, speech: bool, t: float) -> list[Action]:
        if speech:
            if self._speech_run_start is None:
                self._speech_run_start = t
        else:
            self._speech_run_start = None
        run = 0.0 if self._speech_run_start is None else t - self._speech_run_start + 0.02

        if self.mode is Mode.LISTENING:
            if t - self._listen_started >= self.max_utterance:
                self._ptt = False
                return self._end_turn()
            out: list[Action] = []
            if speech:
                self._silence_since = None
                if not self._heard_speech and run >= self.min_speech:
                    self._heard_speech = True
                    out.append(Action.USER_SPEECH_STARTED)
            else:
                if self._silence_since is None:
                    self._silence_since = t
                if self._ptt:
                    return out
                if self._heard_speech and t - self._silence_since + 0.02 >= self.end_silence:
                    out += self._end_turn()
                elif not self._heard_speech and t - self._listen_started >= self.no_speech_timeout:
                    self.mode = Mode.IDLE
                    out.append(Action.CANCEL_LISTENING)
            return out

        if self.mode is Mode.SPEAKING and run >= self.barge_in:
            self._start_listening(t)
            self._heard_speech = True  # the interruption already counts as speech
            return [Action.BARGE_IN]
        return []

    def reset(self) -> None:
        """Voice switched off: forget any half-heard utterance and held key."""
        self.mode = Mode.IDLE
        self._ptt = False
        self._agent_busy = False
        self._speech_run_start = None
        self._silence_since = None
        self._heard_speech = False

    # ---------------------------------------------------------- internals
    def _start_listening(self, t: float) -> None:
        self.mode = Mode.LISTENING
        self._heard_speech = False
        self._silence_since = None
        self._listen_started = t

    def _end_turn(self) -> list[Action]:
        self.mode = Mode.THINKING
        self._agent_busy = True
        return [Action.END_OF_TURN]
