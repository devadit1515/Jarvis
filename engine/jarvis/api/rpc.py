"""Transport-independent JSON-RPC 2.0 dispatch."""

from __future__ import annotations

import inspect
import json
import logging
from typing import Any, Awaitable, Callable

from jarvis.safety.control import TaskInterrupted

log = logging.getLogger(__name__)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
ACTION_FAILED = -32000
INTERRUPTED = -32001
BLOCKED = -32002
NOT_ALLOWED = -32003


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class PolicyBlocked(RpcError):
    def __init__(self, message: str) -> None:
        super().__init__(BLOCKED, message)


Handler = Callable[..., Any | Awaitable[Any]]


class Dispatcher:
    def __init__(self) -> None:
        self._methods: dict[str, Handler] = {}
        # methods only a privileged connection (the shell) may call; in-process callers (context None) are trusted
        self.privileged: set[str] = set()

    def register(self, name: str, fn: Handler) -> None:
        self._methods[name] = fn

    def method(self, name: str) -> Callable[[Handler], Handler]:
        def deco(fn: Handler) -> Handler:
            self.register(name, fn)
            return fn

        return deco

    @property
    def names(self) -> list[str]:
        return sorted(self._methods)

    async def handle_text(self, text: str, context: Any = None) -> str | None:
        try:
            msg = json.loads(text)
        except json.JSONDecodeError:
            return json.dumps(_err(None, PARSE_ERROR, "parse error"))
        reply = await self.handle(msg, context)
        return None if reply is None else json.dumps(reply)

    async def handle(self, msg: Any, context: Any = None) -> dict | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return _err(msg.get("id") if isinstance(msg, dict) else None, INVALID_REQUEST, "invalid request")
        mid = msg.get("id")
        is_notification = "id" not in msg
        fn = self._methods.get(msg["method"])
        if fn is None:
            return None if is_notification else _err(mid, METHOD_NOT_FOUND, f"unknown method {msg['method']}")
        if msg["method"] in self.privileged and context is not None and not getattr(context, "privileged", False):
            return None if is_notification else _err(mid, NOT_ALLOWED, f"{msg['method']} is only allowed from the Jarvis shell")
        params = msg.get("params") or {}
        if not isinstance(params, dict):
            return None if is_notification else _err(mid, INVALID_PARAMS, "params must be an object")
        try:
            kwargs = dict(params)
            if "context" in inspect.signature(fn).parameters:
                kwargs["context"] = context
            result = fn(**kwargs)
            if inspect.isawaitable(result):
                result = await result
        except RpcError as e:
            return None if is_notification else _err(mid, e.code, str(e), e.data)
        except TaskInterrupted as e:
            return None if is_notification else _err(mid, INTERRUPTED, str(e) or type(e).__name__)
        except TypeError as e:
            if _is_signature_error(e, fn):
                return None if is_notification else _err(mid, INVALID_PARAMS, str(e))
            log.exception("rpc %s failed", msg["method"])
            return None if is_notification else _err(mid, ACTION_FAILED, f"{type(e).__name__}: {e}")
        except (ValueError, KeyError) as e:
            return None if is_notification else _err(mid, INVALID_PARAMS, str(e))
        except Exception as e:
            log.exception("rpc %s failed", msg["method"])
            return None if is_notification else _err(mid, ACTION_FAILED, f"{type(e).__name__}: {e}")
        return None if is_notification else {"jsonrpc": "2.0", "id": mid, "result": result}


def _is_signature_error(e: TypeError, fn: Handler) -> bool:
    s = str(e)
    name = getattr(fn, "__name__", "")
    return name in s and ("argument" in s or "positional" in s)


def _err(mid: Any, code: int, message: str, data: Any = None) -> dict:
    err: dict = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": mid, "error": err}


def notification(method: str, params: dict | None = None) -> str:
    return json.dumps({"jsonrpc": "2.0", "method": method, "params": params or {}})
