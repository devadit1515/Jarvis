import json

import pytest

from jarvis.api.rpc import Dispatcher, PolicyBlocked, notification
from jarvis.safety.control import TaskPaused


@pytest.fixture
def d():
    d = Dispatcher()

    @d.method("math.add")
    def add(a, b):
        return a + b

    @d.method("slow.echo")
    async def echo(text):
        return text

    @d.method("act.paused")
    def paused():
        raise TaskPaused("takeover")

    @d.method("act.blocked")
    def blocked():
        raise PolicyBlocked("needs confirmation")

    @d.method("act.boom")
    def boom():
        raise RuntimeError("kaput")

    @d.method("ctx.who")
    def who(context):
        return context

    return d


async def call(d, method, params=None, id=1, context=None):
    msg = {"jsonrpc": "2.0", "id": id, "method": method}
    if params is not None:
        msg["params"] = params
    return await d.handle(msg, context)


async def test_sync_method(d):
    assert (await call(d, "math.add", {"a": 2, "b": 3}))["result"] == 5


async def test_async_method(d):
    assert (await call(d, "slow.echo", {"text": "hi"}))["result"] == "hi"


async def test_unknown_method(d):
    assert (await call(d, "nope"))["error"]["code"] == -32601


async def test_bad_params(d):
    assert (await call(d, "math.add", {"a": 1}))["error"]["code"] == -32602
    assert (await call(d, "math.add", {"a": 1, "b": 2, "c": 3}))["error"]["code"] == -32602


async def test_interrupted(d):
    r = await call(d, "act.paused")
    assert r["error"]["code"] == -32001
    assert "takeover" in r["error"]["message"]


async def test_blocked(d):
    assert (await call(d, "act.blocked"))["error"]["code"] == -32002


async def test_internal_failure(d):
    r = await call(d, "act.boom")
    assert r["error"]["code"] == -32000
    assert "kaput" in r["error"]["message"]


async def test_context_injected(d):
    assert (await call(d, "ctx.who", context="shell"))["result"] == "shell"


async def test_notification_gets_no_reply(d):
    assert await d.handle({"jsonrpc": "2.0", "method": "math.add", "params": {"a": 1, "b": 1}}) is None


async def test_invalid_request(d):
    assert (await d.handle({"method": "math.add"}))["error"]["code"] == -32600


async def test_parse_error(d):
    out = json.loads(await d.handle_text("{not json"))
    assert out["error"]["code"] == -32700


def test_notification_format():
    n = json.loads(notification("state", {"state": "idle"}))
    assert n == {"jsonrpc": "2.0", "method": "state", "params": {"state": "idle"}}
    assert "id" not in n
