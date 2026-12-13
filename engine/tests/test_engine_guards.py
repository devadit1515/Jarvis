import asyncio
import threading
import time

import pytest

from jarvis.config import Settings
from jarvis.engine import Engine
from jarvis.safety.control import ControlState
from tests.fakes import FakeDriver, FakeScreen


class Hooks:
    last_user_input_at = 0.0

    def start(self, **kw):
        pass

    def stop(self):
        pass


def make():
    e = Engine(FakeDriver(), FakeScreen(), Hooks(), settings=Settings(speed="fast"), persist_settings=False)
    return e


async def call(e, method, params=None):
    return await e.dispatcher.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


async def test_kill_switch_locks_out_direct_actions_until_resume():
    e = make()
    e.control.kill()
    r = await call(e, "input.click", {"x": 5, "y": 5})
    assert r["error"]["code"] == -32001 and "kill switch" in r["error"]["message"]
    e.control.resume()
    r = await call(e, "input.click", {"x": 5, "y": 5})
    assert "error" not in r


async def test_recent_physical_input_refuses_direct_actions():
    e = make()
    e.hooks.last_user_input_at = time.monotonic()
    r = await call(e, "input.click", {"x": 5, "y": 5})
    assert r["error"]["code"] == -32001 and "using the mouse" in r["error"]["message"]


async def test_pause_during_manual_action_resumes_to_idle():
    e = make()
    real = e.driver.move_to

    def touchy(x, y):
        e.control.on_user_input("mouse")
        real(x, y)

    e.driver.move_to = touchy
    await call(e, "input.move", {"x": 50, "y": 50})
    assert e.control.state is ControlState.PAUSED  # the action ended; nobody owns the task now
    e.control.resume()
    assert e.control.state is ControlState.IDLE


async def test_cards_fall_back_to_native_prompt_without_shell():
    e = make()
    seen = []
    e.cards.has_answerer = lambda: False
    e.cards.native_prompt = lambda kind, title, body: seen.append((kind, title)) or "no"
    assert await e.cards.show("confirm", "Delete it?") == "no"
    assert seen == [("confirm", "Delete it?")]


async def test_kill_from_another_thread_resolves_pending_card():
    e = make()
    task = asyncio.create_task(e.cards.show("confirm", "Buy it?"))
    await asyncio.sleep(0.01)
    e.control.begin_task()
    threading.Thread(target=e.control.kill).start()
    assert await asyncio.wait_for(task, 2) == "cancel"


async def test_consent_required_before_any_action_with_shell():
    e = Engine(FakeDriver(), FakeScreen(), Hooks(), settings=Settings(speed="fast"), persist_settings=False,
               require_consent=True)  # fmt: skip
    e.has_shell = lambda: True
    events = []
    e.set_broadcast(lambda m, p: events.append(m))
    r = await call(e, "input.click", {"x": 5, "y": 5})
    assert "first-run setup" in r["error"]["message"]
    assert "onboarding" in events
    assert not any(x[0] == "button" for x in e.driver.log)
    e.update_settings(consent_accepted=True)
    r = await call(e, "input.click", {"x": 5, "y": 5})
    assert "error" not in r


async def test_onboarding_status_reports_consent():
    e = make()
    r = await call(e, "onboarding.status")
    assert r["result"]["consent_accepted"] is False


async def test_unprivileged_client_cannot_send_mic_audio():
    from types import SimpleNamespace

    from jarvis.voice import frames
    from jarvis.voice.bridge import attach_voice

    e = make()
    got = []

    class P:
        async def on_mic(self, pcm, t):
            got.append(pcm)

        def on_agent_done(self, t):
            pass

        def reset(self):
            pass

        wake_enabled = None

    attach_voice(e, P(), asyncio.get_running_loop())
    frame = frames.encode(frames.MIC, 1, bytes(640))
    await e.on_binary(frame, SimpleNamespace(privileged=False))
    assert got == []
    await e.on_binary(frame, SimpleNamespace(privileged=True))
    assert len(got) == 1


async def test_voice_submit_respects_consent():
    from jarvis.voice.bridge import EngineVoiceSink

    e = Engine(FakeDriver(), FakeScreen(), Hooks(), settings=Settings(speed="fast"), persist_settings=False,
               require_consent=True)  # fmt: skip
    e.has_shell = lambda: True
    submitted = []

    class A:
        async def submit(self, text, echo_caption=True):
            submitted.append(text)

    e.agent = A()
    await EngineVoiceSink(e, lambda d, k=None: None).submit("delete my files")
    assert submitted == []


async def test_no_actions_while_a_card_waits():
    e = make()
    card = asyncio.create_task(e.cards.show("confirm", "Buy it?"))
    await asyncio.sleep(0.01)
    r = await call(e, "input.click", {"x": 5, "y": 5})
    assert r["error"]["code"] == -32001 and "waiting" in r["error"]["message"]
    e.cards.answer(e.cards.pending[0], "no")
    await card
