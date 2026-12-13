from jarvis.voice.turns import Action, Mode, TurnMachine

F = 0.02  # 20 ms frames


def feed(m, speech, seconds, t0):
    """Feed `seconds` of frames; returns (actions, t_end)."""
    actions = []
    n = round(seconds / F)
    t = t0
    for _ in range(n):
        actions += m.on_frame(speech, t)
        t += F
    return actions, t


def test_idle_ignores_speech_without_wake():
    m = TurnMachine()
    acts, _ = feed(m, True, 1.0, 0.0)
    assert acts == []
    assert m.mode is Mode.IDLE


def test_wake_starts_listening_and_silence_ends_turn():
    m = TurnMachine(end_silence=0.7)
    assert m.on_wake(0.0) == [Action.START_LISTENING]
    acts, t = feed(m, True, 1.0, 0.0)
    assert Action.USER_SPEECH_STARTED in acts
    acts, t = feed(m, False, 0.6, t)
    assert Action.END_OF_TURN not in acts
    acts, t = feed(m, False, 0.2, t)
    assert Action.END_OF_TURN in acts
    assert m.mode is Mode.THINKING


def test_wake_then_nothing_said_times_out():
    m = TurnMachine(no_speech_timeout=3.0)
    m.on_wake(0.0)
    acts, _ = feed(m, False, 3.1, 0.0)
    assert Action.CANCEL_LISTENING in acts
    assert m.mode is Mode.IDLE


def test_push_to_talk_ends_turn_on_release():
    m = TurnMachine()
    assert m.on_ptt(True, 0.0) == [Action.START_LISTENING]
    feed(m, True, 0.5, 0.0)
    assert m.on_ptt(False, 0.6) == [Action.END_OF_TURN]
    assert m.mode is Mode.THINKING


def test_ptt_silence_does_not_end_turn_while_held():
    m = TurnMachine(end_silence=0.5)
    m.on_ptt(True, 0.0)
    feed(m, True, 0.4, 0.0)
    acts, _ = feed(m, False, 2.0, 0.4)
    assert Action.END_OF_TURN not in acts


def test_short_blip_is_not_speech():
    m = TurnMachine(min_speech=0.15)
    m.on_wake(0.0)
    acts, t = feed(m, True, 0.06, 0.0)
    assert Action.USER_SPEECH_STARTED not in acts


def test_barge_in_needs_250ms_of_speech_while_speaking():
    m = TurnMachine(barge_in=0.25)
    m.on_wake(0.0)
    feed(m, True, 0.5, 0.0)
    feed(m, False, 1.0, 0.5)
    m.on_tts(True, 2.0)
    assert m.mode is Mode.SPEAKING
    acts, t = feed(m, True, 0.2, 2.0)
    assert Action.BARGE_IN not in acts
    acts, t = feed(m, True, 0.1, t)
    assert Action.BARGE_IN in acts
    assert m.mode is Mode.LISTENING  # the interruption becomes the next utterance


def test_tts_finishing_returns_to_idle_when_agent_done():
    m = TurnMachine()
    m.on_wake(0.0)
    feed(m, True, 0.5, 0.0)
    feed(m, False, 1.0, 0.5)
    m.on_tts(True, 2.0)
    m.on_agent_done(2.5)
    m.on_tts(False, 3.0)
    assert m.mode is Mode.IDLE


def test_tts_finishing_while_agent_still_working_goes_back_to_thinking():
    m = TurnMachine()
    m.on_wake(0.0)
    feed(m, True, 0.5, 0.0)
    feed(m, False, 1.0, 0.5)
    m.on_tts(True, 2.0)
    m.on_tts(False, 3.0)
    assert m.mode is Mode.THINKING


def test_speech_while_thinking_does_not_barge_in_by_default():
    # thinking with nothing playing: speech is ignored unless the wake word is said again
    m = TurnMachine()
    m.on_wake(0.0)
    feed(m, True, 0.5, 0.0)
    feed(m, False, 1.0, 0.5)
    acts, _ = feed(m, True, 1.0, 2.0)
    assert Action.BARGE_IN not in acts
    assert m.mode is Mode.THINKING


def test_wake_while_thinking_interrupts():
    m = TurnMachine()
    m.on_wake(0.0)
    feed(m, True, 0.5, 0.0)
    feed(m, False, 1.0, 0.5)
    assert m.on_wake(2.0) == [Action.BARGE_IN, Action.START_LISTENING]
    assert m.mode is Mode.LISTENING


def test_utterance_is_capped_even_with_ptt_held():
    m = TurnMachine(max_utterance=2.0)
    m.on_ptt(True, 0.0)
    acts, _ = feed(m, True, 2.1, 0.0)
    assert Action.END_OF_TURN in acts
    assert m.mode is Mode.THINKING


def test_reset_clears_listening_and_ptt():
    m = TurnMachine()
    m.on_ptt(True, 0.0)
    feed(m, True, 0.5, 0.0)
    m.reset()
    assert m.mode is Mode.IDLE
    acts, _ = feed(m, False, 2.0, 1.0)
    assert acts == []
