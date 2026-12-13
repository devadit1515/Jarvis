import asyncio
import json

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from jarvis.actuators.motion import Speed
from jarvis.api.server import EngineServer
from jarvis.config import Settings
from jarvis.engine import Engine
from tests.fakes import FakeDriver, FakeScreen

TOKEN = "s3cret-token"
SHELL = "shell-only-secret"


@pytest.fixture
async def rig():
    engine = Engine(FakeDriver(), FakeScreen(), None, settings=Settings(speed="fast"), persist_settings=False)
    server = EngineServer(engine.dispatcher, TOKEN, engine.welcome, shell_token=SHELL)
    engine.set_broadcast(server.broadcast)
    port = await server.start()
    yield engine, server, port
    await server.stop()


async def hello(port, token=SHELL):
    ws = await connect(f"ws://127.0.0.1:{port}/")
    await ws.send(json.dumps({"type": "hello", "token": token, "client": "test"}))
    return ws


async def rpc(ws, method, params=None, id=1):
    await ws.send(json.dumps({"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}))
    events = []
    while True:
        msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
        if msg.get("id") == id:
            return msg, events
        events.append(msg)


async def test_welcome_after_hello(rig):
    _, _, port = rig
    ws = await hello(port)
    w = json.loads(await ws.recv())
    assert w["type"] == "welcome"
    assert len(w["monitors"]) == 2
    assert w["settings"]["speed"] == "fast"
    await ws.close()


async def test_runtime_token_cannot_answer_cards_or_drive_raw_input(rig):
    engine, _, port = rig
    ws = await hello(port, token=TOKEN)
    w = json.loads(await ws.recv())
    assert w["privileged"] is False
    for i, (method, params) in enumerate([("ui.answer", {"request_id": "card-1", "answer": "yes"}),
                                          ("input.click", {"x": 1, "y": 1}), ("control.resume", {}),
                                          ("settings.set", {"speed": "fast"}), ("task.submit", {"text": "x"})], 1):  # fmt: skip
        r, _ = await rpc(ws, method, params, id=i)
        assert r["error"]["code"] == -32003, method
    r, _ = await rpc(ws, "system.ping", id=99)
    assert r["result"] == "pong"
    await ws.close()


async def test_shell_token_is_privileged(rig):
    _, _, port = rig
    ws = await hello(port)
    assert json.loads(await ws.recv())["privileged"] is True
    await ws.close()


async def test_wrong_token_is_rejected(rig):
    _, _, port = rig
    ws = await hello(port, token="nope")
    with pytest.raises(ConnectionClosed) as e:
        await ws.recv()
    assert e.value.rcvd.code == 4401


async def test_non_hello_first_message_is_rejected(rig):
    _, _, port = rig
    ws = await connect(f"ws://127.0.0.1:{port}/")
    await ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "system.ping"}))
    with pytest.raises(ConnectionClosed):
        await ws.recv()


async def test_browser_origin_is_refused(rig):
    _, _, port = rig
    with pytest.raises(InvalidStatus):
        await connect(f"ws://127.0.0.1:{port}/", origin="https://evil.example")


async def test_ping_and_move_with_events(rig):
    engine, _, port = rig
    ws = await hello(port)
    await ws.recv()
    r, _ = await rpc(ws, "system.ping")
    assert r["result"] == "pong"
    r, events = await rpc(ws, "input.move", {"x": 500, "y": 300}, id=2)
    assert r["result"]["x"] == 500
    late = []
    try:
        while True:
            late.append(json.loads(await asyncio.wait_for(ws.recv(), 0.15)))
    except asyncio.TimeoutError:
        pass
    methods = [e["method"] for e in events]
    assert methods == ["state", "cursor_path", "state"], (methods, [e.get("method") for e in late])
    assert [e["params"]["state"] for e in events if e["method"] == "state"] == ["running", "idle"]
    assert engine.driver.pos == (500, 300)
    await ws.close()


async def test_screen_capture_returns_scale_map(rig):
    _, _, port = rig
    ws = await hello(port)
    await ws.recv()
    r, _ = await rpc(ws, "screen.capture", {"monitor": 0, "max_long_edge": 1280})
    sm = r["result"]["scale_map"]
    assert sm["origin_x"] == -1920
    assert (sm["image_width"], sm["image_height"]) == (1280, 720)
    assert r["result"]["media_type"] == "image/png"
    await ws.close()


async def test_paused_engine_refuses_input(rig):
    engine, _, port = rig
    ws = await hello(port)
    await ws.recv()
    engine.control.begin_task()
    engine.control.on_user_input("mouse")
    r, _ = await rpc(ws, "input.click", {"x": 10, "y": 10})
    assert r["error"]["code"] == -32001
    await rpc(ws, "control.resume", id=2)
    engine.control.end_task()
    r, _ = await rpc(ws, "input.click", {"x": 10, "y": 10}, id=3)
    assert "error" not in r
    await ws.close()


async def test_kill_is_not_blocked_by_running_action(rig):
    engine, _, port = rig
    engine.actuator.speed = Speed.WATCH  # a long, slow move
    ws = await hello(port)
    await ws.recv()
    await ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "input.move", "params": {"x": 2000, "y": 1000}}))
    await asyncio.sleep(0.1)
    await ws.send(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "control.kill", "params": {}}))
    replies = {}
    while len(replies) < 2:
        msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
        if "id" in msg:
            replies[msg["id"]] = msg
    assert replies[1]["error"]["code"] == -32001
    assert engine.driver.pos != (2000, 1000)
    await ws.close()


async def test_settings_roundtrip_broadcasts(rig):
    _, _, port = rig
    ws = await hello(port)
    await ws.recv()
    r, events = await rpc(ws, "settings.set", {"speed": "watch"})
    assert r["result"]["speed"] == "watch"
    r, _ = await rpc(ws, "settings.set", {"speed": "warp"}, id=2)
    assert r["error"]["code"] == -32602
    await ws.close()


async def test_confirm_card_round_trip(rig):
    engine, _, port = rig
    ws = await hello(port)
    await ws.recv()
    task = asyncio.create_task(engine.cards.show("confirm", "Place the order for $42?", risk="purchase"))
    card = None
    while card is None:
        msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
        if msg.get("method") == "card":
            card = msg["params"]
    assert card["options"] == ["Yes", "No"]
    r, _ = await rpc(ws, "ui.answer", {"request_id": card["request_id"], "answer": "no"})
    assert "error" not in r
    assert await asyncio.wait_for(task, 2) == "no"
    await ws.close()
