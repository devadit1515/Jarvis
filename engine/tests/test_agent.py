import asyncio
from types import SimpleNamespace as NS

import pytest

from jarvis.brain.agent import ESCALATION_MODEL, HALT_TEXT, Agent
from jarvis.config import Settings
from jarvis.engine import Engine
from jarvis.geometry import Rect
from jarvis.safety.inspect import TargetInfo
from tests.fakes import FakeDriver, FakeScreen


def tool(name, toolset="computer", **inp):
    return NS(type="tool_use", id=f"tu_{name}_{id(inp)}", name=name, input=inp, toolset_name=toolset)


def custom(tool_name, **inp):
    return NS(type="tool_use", id=f"tu_{tool_name}_{id(inp)}", name=tool_name, input=inp, toolset_name=None)


def text(t):
    return NS(type="text", text=t)


def resp(*blocks, stop=None):
    if stop is None:
        stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    return NS(content=list(blocks), stop_reason=stop, usage=None)


class ScriptedCaller:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.gate = None  # optional asyncio.Event to block on

    async def call(self, *, model, system, tools, messages, effort, on_text):
        self.calls.append({"model": model, "messages": list(messages), "tools": tools, "effort": effort})
        if self.gate is not None:
            await self.gate.wait()
        r = self.responses.pop(0)
        for b in r.content:
            if b.type == "text":
                on_text(b.text)
        return r


class Inspector:
    def __init__(self, at=None, focused=None):
        self._at = at
        self._focused = focused

    def at(self, x, y):
        return self._at

    def focused(self):
        return self._focused


@pytest.fixture
def make():
    def _make(*responses, inspector=None, answers=None):
        engine = Engine(FakeDriver(), FakeScreen(), None, settings=Settings(speed="fast"), persist_settings=False)
        events = []
        answers = list(answers or [])

        def broadcast(m, p):
            events.append((m, p))
            if m == "card" and answers:
                ans = answers.pop(0)
                asyncio.get_running_loop().call_soon(engine.cards.answer, p["request_id"], ans)

        engine.set_broadcast(broadcast)
        caller = ScriptedCaller(*responses)
        opened = []
        agent = Agent(engine, caller, inspector=inspector, open_url=opened.append, trajectories=False)
        agent.computer.settle_seconds = 0
        engine.attach_agent(agent)
        return NS(engine=engine, agent=agent, caller=caller, events=events, driver=engine.driver, opened=opened)

    return _make


def captions(rig):
    return [p["text"] for m, p in rig.events if m == "caption" and p["role"] == "assistant"]


def presses(rig):
    return [e for e in rig.driver.log if e[0] == "button" and e[2]]


def last_results(rig, call_index):
    """tool_result blocks the model saw on a given call."""
    msgs = rig.caller.calls[call_index]["messages"]
    return [b for b in msgs[-1]["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]


async def run(rig, prompt="open notepad"):
    await rig.agent.submit(prompt)
    await asyncio.wait_for(rig.agent.wait(), 5)


async def test_basic_flow_maps_coordinates_and_narrates(make):
    rig = make(
        resp(custom("speak", text="Opening Notepad."), tool("screenshot")),
        resp(tool("left_click", coordinate=[640, 360])),
        resp(text("Done. Notepad is open.")),
    )
    await run(rig)
    # cursor is on monitor 1 (2560x1440 at 0,0) -> screenshot 1280x720 -> scale 0.5
    assert rig.driver.pos == (1280, 720)
    assert len(presses(rig)) == 1
    assert captions(rig) == ["Opening Notepad.", "Done.", "Notepad is open."]
    results = last_results(rig, 1)
    assert results[1]["toolset_name"] == "computer"
    assert results[1]["content"][0]["type"] == "image"
    assert "toolset_name" not in results[0]  # custom tool
    timeline = [p for m, p in rig.events if m == "timeline"]
    assert timeline[0]["status"] == "running" and timeline[-1]["status"] == "done"
    assert rig.engine.control.state.value == "idle"


async def test_first_turn_has_context_and_no_image(make):
    rig = make(resp(text("Hi.")))
    await run(rig, "hello")
    first = rig.caller.calls[0]["messages"][0]["content"][0]["text"]
    assert first.startswith("hello")
    assert "<context>" in first and "Monitors:" in first and "Narration: brief" in first
    tools = rig.caller.calls[0]["tools"]
    assert tools[-1]["type"] == "computer_toolset_20260801"
    assert all(t.get("strict") for t in tools[:-1])


async def test_click_before_screenshot_is_an_error(make):
    rig = make(resp(tool("left_click", coordinate=[10, 10])), resp(text("Ok.")))
    await run(rig)
    r = last_results(rig, 1)[0]
    assert r["is_error"] and "screenshot" in r["content"].lower()
    assert presses(rig) == []


async def test_batch_halts_after_first_failure(make):
    rig = make(
        resp(tool("screenshot")),
        resp(tool("left_click", coordinate=[5000, 10]), tool("type", text="hi"), tool("screenshot")),
        resp(text("Ok.")),
    )
    await run(rig)
    r = last_results(rig, 2)
    assert r[0]["is_error"] and "outside" in r[0]["content"]
    assert r[1]["content"] == HALT_TEXT and r[2]["content"] == HALT_TEXT
    assert all(x["toolset_name"] == "computer" for x in r)
    assert not any(e[0] == "char" for e in rig.driver.log)


async def test_risky_click_asks_and_no_cancels(make):
    order = TargetInfo(name="Place order", role="button", rect=Rect(1200, 700, 160, 40))
    rig = make(
        resp(tool("screenshot")),
        resp(tool("left_click", coordinate=[640, 360])),
        resp(text("Okay, I won't.")),
        inspector=Inspector(at=order),
        answers=["no"],
    )
    await run(rig)
    cards = [p for m, p in rig.events if m == "card"]
    assert cards and cards[0]["kind"] == "confirm" and "Place order" in cards[0]["title"]
    r = last_results(rig, 2)[0]
    assert r["is_error"] and "declined" in r["content"]
    assert presses(rig) == []


async def test_model_confirmation_preapproves_next_risky_click(make):
    order = TargetInfo(name="Place order", role="button")
    rig = make(
        resp(tool("screenshot")),
        resp(custom("request_confirmation", action_summary="Place the order for $12?", risk="purchase")),
        resp(tool("left_click", coordinate=[640, 360])),
        resp(text("Ordered.")),
        inspector=Inspector(at=order),
        answers=["yes"],
    )
    await run(rig)
    cards = [p for m, p in rig.events if m == "card"]
    assert len(cards) == 1  # no second card from the policy gate
    assert len(presses(rig)) == 1


async def test_typing_into_password_field_hands_off(make):
    pw = TargetInfo(name="Password", role="edit", is_password=True)
    rig = make(
        resp(tool("type", text="hunter2")),
        resp(text("Thanks.")),
        inspector=Inspector(focused=pw),
        answers=["done"],
    )
    await run(rig)
    cards = [p for m, p in rig.events if m == "card"]
    assert cards[0]["kind"] == "handoff"
    r = last_results(rig, 1)[0]
    assert "handled this step themselves" in r["content"][0]["text"]
    assert not any(e[0] == "char" for e in rig.driver.log)


async def test_takeover_pauses_then_resumes_with_note(make):
    rig = make(
        resp(tool("screenshot")),
        resp(tool("left_click", coordinate=[640, 360]), tool("screenshot")),
        resp(text("Carrying on.")),
    )
    real_move = rig.driver.move_to

    def touchy(x, y):
        rig.engine.control.on_user_input("mouse")
        real_move(x, y)

    rig.driver.move_to = touchy
    await rig.agent.submit("go")
    for _ in range(100):
        await asyncio.sleep(0.01)
        if rig.engine.control.state.value == "paused":
            break
    assert rig.engine.control.state.value == "paused"
    rig.driver.move_to = real_move
    rig.engine.control.resume()
    await asyncio.wait_for(rig.agent.wait(), 5)
    msgs = rig.caller.calls[2]["messages"][-1]["content"]
    assert "took over" in msgs[0]["content"] and msgs[1]["content"] == HALT_TEXT
    assert "resumed" in msgs[2]["text"]
    assert any("Paused" in c for c in captions(rig))


async def test_kill_during_model_call_cancels_and_repairs_history(make):
    rig = make(resp(text("never")))
    rig.caller.gate = asyncio.Event()
    await rig.agent.submit("do something long")
    await asyncio.sleep(0.05)
    rig.engine.control.kill()
    await asyncio.wait_for(rig.agent.wait(), 5)
    assert rig.agent.messages[-1]["role"] == "assistant"
    assert "Stopped." in captions(rig)
    assert rig.engine.control.state.value == "idle"


async def test_kill_with_pending_tool_calls_answers_them(make):
    rig = make(resp(tool("screenshot")), resp(tool("wait", duration=5)))
    await rig.agent.submit("wait around")
    await asyncio.sleep(0.2)
    rig.engine.control.kill()
    await asyncio.wait_for(rig.agent.wait(), 5)
    msgs = rig.agent.messages
    assert msgs[-1]["role"] == "assistant"
    assert msgs[-2]["role"] == "user" and msgs[-2]["content"][0]["type"] == "tool_result"
    assert msgs[-2]["content"][0]["toolset_name"] == "computer"


async def test_escalates_to_opus_after_repeated_errors(make):
    rig = make(
        resp(tool("left_click", coordinate=[1, 1])),
        resp(tool("left_click", coordinate=[1, 1])),
        resp(text("Ok.")),
    )
    await run(rig)
    assert [c["model"] for c in rig.caller.calls] == ["claude-sonnet-5-5", "claude-sonnet-5-5", ESCALATION_MODEL]


async def test_open_url_allows_known_schemes_only(make):
    rig = make(
        resp(custom("open_url", url="spotify:search:blinding lights")),
        resp(custom("open_url", url="file:///C:/Windows/system32/calc.exe")),
        resp(text("Ok.")),
    )
    await run(rig)
    assert rig.opened == ["spotify:search:blinding lights"]
    assert last_results(rig, 2)[0]["is_error"]


async def test_ask_user_returns_answer(make):
    rig = make(
        resp(custom("ask_user", question="Which playlist?", options=["Focus", "Gym"])),
        resp(text("Playing Gym.")),
        answers=["Gym"],
    )
    await run(rig)
    card = next(p for m, p in rig.events if m == "card")
    assert card["options"] == ["Focus", "Gym"]
    assert "Gym" in last_results(rig, 1)[0]["content"][0]["text"]


# ---------------------------------------------------------------- shortcuts
from jarvis.actuators.apps import AppEntry, AppIndex
from jarvis.brain.shortcuts import Shortcuts
from jarvis.platform.windows.media import NowPlaying


class FakeLauncher:
    def __init__(self):
        self.launched = []

    def index(self):
        return AppIndex([AppEntry("Spotify", "SpotifyAB!Spotify"), AppEntry("Notepad", "Notepad!App")])

    def launch(self, entry):
        self.launched.append(entry.name)


class FakeMedia:
    def __init__(self):
        self.actions = []

    async def now_playing(self):
        return [NowPlaying("Spotify", "Blinding Lights", "The Weeknd", "playing")]

    async def control(self, action, app=None):
        if action not in ("play", "pause", "toggle", "next", "previous"):
            raise ValueError("bad action")
        self.actions.append(action)
        return f"{action} sent to Spotify"


def with_shortcuts(rig, resolve=lambda q: "https://www.youtube.com/watch?v=abcdefghijk"):
    opened = []
    rig.agent.shortcuts = Shortcuts(FakeLauncher(), FakeMedia(), opened.append, resolve_video=resolve, settle=0)
    rig.launcher, rig.media, rig.uris = rig.agent.shortcuts.launcher, rig.agent.shortcuts.media, opened
    return rig


async def test_launch_app_and_media_without_screenshots(make):
    rig = with_shortcuts(make(
        resp(custom("launch_app", name="the spotify app")),
        resp(custom("media_control", action="play", app="")),
        resp(custom("now_playing")),
        resp(text("Playing Blinding Lights.")),
    ))
    await run(rig, "play music on spotify")
    assert rig.launcher.launched == ["Spotify"]
    assert rig.media.actions == ["play"]
    assert "Blinding Lights" in last_results(rig, 3)[0]["content"][0]["text"]
    assert rig.agent.computer.scale_map is None  # never took a screenshot


async def test_launch_unknown_app_lists_candidates(make):
    rig = with_shortcuts(make(resp(custom("launch_app", name="photoshop")), resp(text("Not installed."))))
    await run(rig)
    r = last_results(rig, 1)[0]
    assert r["is_error"] and "photoshop" in r["content"].lower()


async def test_youtube_play_opens_watch_url(make):
    rig = with_shortcuts(make(resp(custom("youtube_play", query="lofi hip hop")), resp(text("Playing."))))
    await run(rig)
    assert rig.uris == ["https://www.youtube.com/watch?v=abcdefghijk"]


async def test_youtube_play_falls_back_to_results_page(make):
    def boom(q):
        raise OSError("offline")

    rig = with_shortcuts(make(resp(custom("youtube_play", query="lofi hip hop")), resp(text("Ok."))), resolve=boom)
    await run(rig)
    assert rig.uris == ["https://www.youtube.com/results?search_query=lofi+hip+hop"]
    assert "click the right video" in last_results(rig, 1)[0]["content"][0]["text"]


async def test_spotify_search_opens_uri(make):
    rig = with_shortcuts(make(resp(custom("spotify_search", query="Blinding Lights")), resp(text("Ok."))))
    await run(rig)
    assert rig.uris == ["spotify:search:Blinding%20Lights"]
