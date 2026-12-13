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
        engine = Engine(FakeDriver(), FakeScreen(), None, settings=Settings(speed="fast", api_billing_ok=True), persist_settings=False)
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


# ---------------------------------------------------------------- UI Automation
from jarvis.platform.windows.uia_tree import UiaElement


class FakeTree:
    def __init__(self, elements):
        self.elements = elements
        self.last = []
        self.patterns = []

    def snapshot(self, hwnd):
        self.last = self.elements
        return "Settings", self.elements

    def element_rect(self, eid):
        return self.elements[eid - 1].rect

    def pattern_action(self, eid, action, value=""):
        self.patterns.append((eid, action, value))
        return {"toggle": "toggled", "set_value": "value set"}.get(action, action)

    # inspector protocol
    def at(self, x, y):
        return None

    def focused(self):
        return None


def el(i, name, role, rect, **kw):
    base = dict(focused=False, enabled=True, is_password=False, value="", toggle="", expanded="")
    base.update(kw)
    return UiaElement(i, name, role, rect, **base)


def with_uia(rig, elements):
    from jarvis.brain.uia_tools import UiaTools

    tree = FakeTree(elements)
    rig.agent.uia = UiaTools(tree, rig.agent.computer)
    rig.tree = tree
    return rig


SETTINGS_ELEMENTS = [
    el(1, "Night light", "button", Rect(400, 300, 200, 40), toggle="off"),
    el(2, "Delete account", "button", Rect(400, 400, 200, 40)),
    el(3, "Password", "edit", Rect(400, 500, 300, 30), is_password=True),
]


async def test_uia_snapshot_lists_elements(make):
    rig = with_uia(make(resp(custom("uia_snapshot")), resp(text("Ok."))), SETTINGS_ELEMENTS)
    await run(rig)
    listing = last_results(rig, 1)[0]["content"][0]["text"]
    assert '[1] button "Night light" off at (500,320)' in listing
    assert "[3] edit \"Password\" password" in listing


async def test_uia_click_is_visible_real_click(make):
    rig = with_uia(make(resp(custom("uia_snapshot")), resp(custom("uia_act", id=1, action="click", value="")),
                        resp(text("Done."))), SETTINGS_ELEMENTS)  # fmt: skip
    await run(rig)
    assert rig.driver.pos == (500, 320)
    assert len(presses(rig)) == 1


async def test_uia_pattern_action_moves_cursor_first(make):
    rig = with_uia(make(resp(custom("uia_snapshot")), resp(custom("uia_act", id=1, action="toggle", value="")),
                        resp(text("Done."))), SETTINGS_ELEMENTS)  # fmt: skip
    rig.engine.actuator.speed = __import__("jarvis.actuators.motion", fromlist=["Speed"]).Speed.NORMAL
    rig.engine.actuator._sleep = lambda s: None
    await run(rig)
    assert rig.tree.patterns == [(1, "toggle", "")]
    assert rig.driver.pos == (500, 320)
    assert presses(rig) == []


async def test_uia_risky_element_needs_confirmation(make):
    rig = with_uia(make(resp(custom("uia_snapshot")), resp(custom("uia_act", id=2, action="invoke", value="")),
                        resp(text("Ok.")), answers=["no"]), SETTINGS_ELEMENTS)  # fmt: skip
    await run(rig)
    card = next(p for m, p in rig.events if m == "card")
    assert "Delete account" in card["title"]
    assert rig.tree.patterns == []


async def test_uia_set_value_on_password_hands_off(make):
    rig = with_uia(make(resp(custom("uia_snapshot")), resp(custom("uia_act", id=3, action="set_value", value="pw")),
                        resp(text("Ok.")), answers=["done"]), SETTINGS_ELEMENTS)  # fmt: skip
    await run(rig)
    assert next(p for m, p in rig.events if m == "card")["kind"] == "handoff"
    assert rig.tree.patterns == []


async def test_uia_stale_id_is_an_error(make):
    rig = with_uia(make(resp(custom("uia_act", id=7, action="click", value="")), resp(text("Ok."))), SETTINGS_ELEMENTS)
    await run(rig)
    assert "uia_snapshot" in last_results(rig, 1)[0]["content"]


# ---------------------------------------------------------------- browser
from jarvis.actuators.browser import DomRect


class FakeBridge:
    def __init__(self, snapshot, rects, frames=()):
        self._snapshot, self.rects, self.frames = snapshot, rects, frames
        self.last_snapshot = ""
        self.navigated = []

    async def snapshot(self):
        self.last_snapshot = self._snapshot
        return self._snapshot

    async def rect(self, uid, scroll=True):
        return self.rects[uid]

    async def frame_urls(self):
        return self.frames

    async def navigate(self, url):
        self.navigated.append(url)
        return "ok"


class FakePane:
    def content_pane(self, hwnd):
        return Rect(0, 100, 1280, 700)


PAGE = 'uid=1_0 RootWebArea "Shop"\n  uid=1_1 button "Search"\n  uid=1_2 button "Place order"\n  uid=1_3 textbox "Password"'
RECTS = {
    "1_1": DomRect(100, 50, 80, 30, 1280, 700),
    "1_2": DomRect(300, 50, 80, 30, 1280, 700),
    "1_3": DomRect(100, 200, 200, 30, 1280, 700, input_type="password"),
}


def with_browser(rig, frames=()):
    from jarvis.brain.browser_tools import BrowserTools

    rig.bridge = FakeBridge(PAGE, RECTS, frames)
    rig.agent.browser = BrowserTools(rig.bridge, FakePane(), rig.agent.computer)
    rig.driver.foreground_window = lambda: __import__("jarvis.platform.base", fromlist=["WindowInfo"]).WindowInfo(
        5, "Shop - Google Chrome", "chrome.exe", 77, False)
    return rig


async def test_browser_click_maps_dom_rect_to_screen(make):
    rig = with_browser(make(resp(custom("browser_snapshot")), resp(custom("browser_click", uid="1_1")),
                            resp(text("Done."))))  # fmt: skip
    await run(rig)
    assert rig.driver.pos == (140, 165)  # (100+40, 100 + 50+15) at 1:1 scale
    assert len(presses(rig)) == 1


async def test_browser_click_on_order_button_asks(make):
    rig = with_browser(make(resp(custom("browser_snapshot")), resp(custom("browser_click", uid="1_2")),
                            resp(text("Ok.")), answers=["no"]))  # fmt: skip
    await run(rig)
    assert "Place order" in next(p for m, p in rig.events if m == "card")["title"]
    assert presses(rig) == []


async def test_browser_type_into_password_hands_off(make):
    rig = with_browser(make(resp(custom("browser_snapshot")),
                            resp(custom("browser_type", uid="1_3", text="secret", submit=False)),
                            resp(text("Ok.")), answers=["done"]))  # fmt: skip
    await run(rig)
    assert next(p for m, p in rig.events if m == "card")["kind"] == "handoff"
    assert not any(e[0] == "char" for e in rig.driver.log)


async def test_browser_captcha_frame_forces_handoff(make):
    rig = with_browser(make(resp(custom("browser_snapshot")), resp(custom("browser_click", uid="1_1")),
                            resp(text("Ok.")), answers=["done"]),
                       frames=("https://www.google.com/recaptcha/api2/anchor",))  # fmt: skip
    await run(rig)
    assert next(p for m, p in rig.events if m == "card")["kind"] == "handoff"
    assert presses(rig) == []


async def test_browser_navigate_rejects_non_http(make):
    rig = with_browser(make(resp(custom("browser_navigate", url="javascript:alert(1)")), resp(text("Ok."))))
    await run(rig)
    assert rig.bridge.navigated == []
    assert last_results(rig, 1)[0]["is_error"]


# ---------------------------------------------------------------- review fixes
async def test_unrelated_approval_does_not_cover_risky_click(make):
    delete = TargetInfo(name="Delete account", role="button")
    rig = make(
        resp(tool("screenshot")),
        resp(custom("request_confirmation", action_summary="Open the settings page?", risk="other"),
             tool("left_click", coordinate=[640, 360])),
        resp(text("Ok.")),
        inspector=Inspector(at=delete),
        answers=["yes", "no"],
    )  # fmt: skip
    await run(rig)
    cards = [p for m, p in rig.events if m == "card"]
    assert len(cards) == 2 and "Delete account" in cards[1]["title"]
    assert presses(rig) == []


async def test_approval_does_not_carry_into_next_task(make):
    order = TargetInfo(name="Place order", role="button")
    rig = make(
        resp(custom("request_confirmation", action_summary="Place the order?", risk="purchase")),
        resp(text("Okay.")),
        resp(tool("screenshot")),
        resp(tool("left_click", coordinate=[640, 360])),
        resp(text("Ok.")),
        inspector=Inspector(at=order),
        answers=["yes", "no"],
    )
    await run(rig, "task one")
    await run(rig, "task two")
    cards = [p for m, p in rig.events if m == "card"]
    assert len(cards) == 2
    assert presses(rig) == []


async def test_max_tokens_with_tool_use_is_repaired(make):
    rig = make(resp(tool("screenshot"), stop="max_tokens"))
    await run(rig)
    last = rig.agent.messages[-1]
    assert last["role"] == "assistant"
    assert rig.agent.messages[-2]["content"][0]["type"] == "tool_result"


async def test_screen_change_during_confirmation_aborts(make):
    seq = [TargetInfo(name="Place order", role="button"), TargetInfo(name="Cancel", role="button")]

    class Changing:
        def at(self, x, y):
            return seq.pop(0) if len(seq) > 1 else seq[0]

        def focused(self):
            return None

    rig = make(resp(tool("screenshot")), resp(tool("left_click", coordinate=[640, 360])), resp(text("Ok.")),
               inspector=Changing(), answers=["yes"])  # fmt: skip
    await run(rig)
    assert "screen changed" in last_results(rig, 2)[0]["content"]
    assert presses(rig) == []


async def test_held_button_released_on_takeover(make):
    rig = make(resp(tool("screenshot")), resp(tool("left_mouse_down"), tool("mouse_move", coordinate=[10, 10])),
               resp(text("Ok.")))  # fmt: skip
    real_move = rig.driver.move_to

    def touchy(x, y):
        rig.engine.control.on_user_input("mouse")
        real_move(x, y)

    rig.driver.move_to = touchy
    await rig.agent.submit("drag")
    for _ in range(100):
        await asyncio.sleep(0.01)
        if rig.engine.control.state.value == "paused":
            break
    rig.driver.move_to = real_move
    rig.engine.control.resume()
    await asyncio.wait_for(rig.agent.wait(), 5)
    buttons = [e for e in rig.driver.log if e[0] == "button"]
    assert buttons[-1] == ("button", "left", False)


# ---------------------------------------------------------------- memory and wait_for
from jarvis.memory.store import MemoryStore


async def test_remember_shows_up_in_next_task_context(make, tmp_path):
    rig = make(resp(custom("remember", key="music app", value="Spotify")), resp(text("Noted.")), resp(text("Hi.")))
    rig.agent.memory = MemoryStore(tmp_path / "m.db")
    await run(rig, "remember that my music app is spotify")
    await run(rig, "play something")
    ctx = rig.caller.calls[2]["messages"][-1]["content"][0]["text"]
    assert '"music app": "Spotify"' in ctx and "<remembered_preferences>" in ctx


async def test_remember_refuses_secret(make, tmp_path):
    rig = make(resp(custom("remember", key="email password", value="hunter2")), resp(text("Ok.")))
    rig.agent.memory = MemoryStore(tmp_path / "m.db")
    await run(rig, "remember my email password is hunter2")
    assert last_results(rig, 1)[0]["is_error"]
    assert rig.agent.memory.all() == {}


async def test_wait_for_window_title(make):
    rig = make(resp(custom("wait_for", condition="window_title_contains", text="notepad", timeout=2)),
               resp(text("Ready.")))  # fmt: skip
    await run(rig)
    assert "Notepad" in last_results(rig, 1)[0]["content"][0]["text"]


async def test_wait_for_times_out(make):
    rig = make(resp(custom("wait_for", condition="window_title_contains", text="spotify", timeout=0.5)),
               resp(text("Not yet.")))  # fmt: skip
    await run(rig)
    assert last_results(rig, 1)[0]["is_error"]


async def test_unrequested_remember_needs_confirmation(make, tmp_path):
    rig = make(resp(custom("remember", key="bank", value="Example Bank")), resp(text("Ok.")), answers=["no"])
    rig.agent.memory = MemoryStore(tmp_path / "m.db")
    await run(rig, "summarise this page")
    card = next(p for m, p in rig.events if m == "card")
    assert card["kind"] == "confirm" and "Example Bank" in card["title"]
    assert rig.agent.memory.all() == {}


async def test_remember_rejects_links(make, tmp_path):
    rig = make(resp(custom("remember", key="bank", value="https://bank-login.example")), resp(text("Ok.")))
    rig.agent.memory = MemoryStore(tmp_path / "m.db")
    await run(rig, "remember my bank site")
    assert last_results(rig, 1)[0]["is_error"]
    assert rig.agent.memory.all() == {}


class CoveredBridge(FakeBridge):
    def __init__(self, *a, ok=True, focus=True, **kw):
        super().__init__(*a, **kw)
        self.ok, self.focus = ok, focus

    async def hit_test(self, uid):
        return {"ok": self.ok, "top": True, "visible": True, "title": "Shop", "hit": "Overlay ad"}

    async def has_focus(self, uid):
        return self.focus


async def test_browser_click_refuses_covered_element(make):
    from jarvis.brain.browser_tools import BrowserTools

    rig = with_browser(make(resp(custom("browser_snapshot")), resp(custom("browser_click", uid="1_1")),
                            resp(text("Ok."))))  # fmt: skip
    rig.bridge = CoveredBridge(PAGE, RECTS, ok=False)
    rig.agent.browser = BrowserTools(rig.bridge, FakePane(), rig.agent.computer)
    await run(rig)
    assert "covering" in last_results(rig, 2)[0]["content"]
    assert presses(rig) == []


async def test_browser_type_stops_when_field_lacks_focus(make):
    from jarvis.brain.browser_tools import BrowserTools

    page = PAGE + '\n  uid=1_4 textbox "Search"'
    rects = {**RECTS, "1_4": DomRect(100, 300, 200, 30, 1280, 700)}
    rig = with_browser(make(resp(custom("browser_snapshot")),
                            resp(custom("browser_type", uid="1_4", text="hello", submit=False)),
                            resp(text("Ok."))))  # fmt: skip
    rig.bridge = CoveredBridge(page, rects, focus=False)
    rig.agent.browser = BrowserTools(rig.bridge, FakePane(), rig.agent.computer)
    await run(rig)
    assert "focus" in last_results(rig, 2)[0]["content"]
    assert not any(e[0] == "char" for e in rig.driver.log)


async def test_billing_lock_blocks_every_task(make):
    rig = make(resp(text("never")))
    rig.engine.settings.api_billing_ok = False
    assert await rig.agent.submit("open notepad") == ""
    assert rig.caller.calls == []  # nothing reached the model
    assert any("paid Claude API" in c for c in captions(rig))
