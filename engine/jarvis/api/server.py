"""Token-authenticated WebSocket server on 127.0.0.1."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import queue
import threading
from typing import Any, Awaitable, Callable

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from jarvis.api.rpc import Dispatcher, notification

log = logging.getLogger(__name__)

AUTH_TIMEOUT = 5.0
CLOSE_UNAUTHORIZED = 4401
CLIENT_KINDS = {"shell", "cli", "mcp", "test"}

BinaryHandler = Callable[[bytes, "Client"], Awaitable[None] | None]


class Client:
    """One connection. All outgoing messages go through a single queue so
    events and replies arrive in the order they were produced."""

    def __init__(self, conn: ServerConnection, kind: str, privileged: bool = False) -> None:
        self.conn = conn
        self.kind = kind
        self.privileged = privileged
        self._queue: asyncio.Queue[str | bytes | None] = asyncio.Queue()
        self._writer = asyncio.create_task(self._write_loop())

    def enqueue(self, data: str | bytes) -> None:
        self._queue.put_nowait(data)

    async def send(self, data: str | bytes) -> None:
        self.enqueue(data)

    def close(self) -> None:
        self._queue.put_nowait(None)

    async def _write_loop(self) -> None:
        while (data := await self._queue.get()) is not None:
            try:
                await self.conn.send(data)
            except ConnectionClosed:
                return


class EngineServer:
    def __init__(
        self,
        dispatcher: Dispatcher,
        token: str,
        welcome: Callable[[], dict],
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        on_binary: BinaryHandler | None = None,
        shell_token: str | None = None,
    ) -> None:
        self.dispatcher = dispatcher
        self._token = token
        self._shell_token = shell_token  # passed by the shell at spawn time; never written to disk
        self._welcome = welcome
        self.host = host
        self.port = port
        self.on_binary = on_binary
        self.clients: set[Client] = set()
        self._server: Server | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: int | None = None
        self._pending: queue.SimpleQueue[tuple[str | bytes, set[str] | None]] = queue.SimpleQueue()

    async def start(self) -> int:
        self._loop = asyncio.get_running_loop()
        self._loop_thread = threading.get_ident()
        self._server = await serve(
            self._handle, self.host, self.port, max_size=16 * 1024 * 1024, process_request=self._check_origin
        )
        self.port = self._server.sockets[0].getsockname()[1] if self._server.sockets else self.port
        log.info("engine API listening on ws://%s:%d", self.host, self.port)
        return self.port

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    # ---------------------------------------------------------- broadcast
    def broadcast(self, method: str, params: dict | None = None) -> None:
        """Thread-safe: may be called from hook or worker threads.

        Messages from other threads go through a thread-safe queue that the loop
        drains before it sends anything itself, so an event a worker emitted
        before returning always reaches clients before the loop's later
        messages (cross-thread call_soon_threadsafe ordering is not reliable)."""
        self._post(notification(method, params), None)

    def broadcast_binary(self, data: bytes, kinds: set[str] | None = None) -> None:
        self._post(data, kinds)

    def _post(self, data: str | bytes, kinds: set[str] | None) -> None:
        if self._loop is None:
            return
        if threading.get_ident() == self._loop_thread:
            self._drain()
            self._fanout(data, kinds)
        else:
            self._pending.put((data, kinds))
            self._loop.call_soon_threadsafe(self._drain)

    def _drain(self) -> None:
        while True:
            try:
                data, kinds = self._pending.get_nowait()
            except queue.Empty:
                return
            self._fanout(data, kinds)

    def _fanout(self, data: str | bytes, kinds: set[str] | None = None) -> None:
        for c in list(self.clients):
            if kinds is None or c.kind in kinds:
                c.enqueue(data)

    # ---------------------------------------------------------- connections
    @staticmethod
    def _check_origin(conn: ServerConnection, request: Any):
        # Browsers always send Origin; our own clients (Electron main via `ws`, Python) do not.
        # Refusing web origins stops a malicious page from even trying tokens.
        origin = request.headers.get("Origin")
        if origin and origin.startswith(("http://", "https://")):
            return conn.respond(403, "Forbidden\n")
        return None

    async def _handle(self, conn: ServerConnection) -> None:
        client = await self._authenticate(conn)
        if client is None:
            return
        self.clients.add(client)
        log.info("client connected: %s", client.kind)
        tasks: set[asyncio.Task] = set()
        try:
            async for message in conn:
                if isinstance(message, bytes):
                    if self.on_binary:
                        r = self.on_binary(message, client)
                        if asyncio.iscoroutine(r):
                            await r
                    continue
                # each request runs concurrently, so control.kill is never stuck behind a slow input.move
                t = asyncio.create_task(self._reply(client, message))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
        except ConnectionClosed:
            pass
        finally:
            self.clients.discard(client)
            client.close()
            log.info("client disconnected: %s", client.kind)

    async def _reply(self, client: Client, message: str) -> None:
        reply = await self.dispatcher.handle_text(message, context=client)
        if reply is not None:
            self._drain()  # events produced while handling go out before the reply
            await client.send(reply)

    async def _authenticate(self, conn: ServerConnection) -> Client | None:
        try:
            raw = await asyncio.wait_for(conn.recv(), AUTH_TIMEOUT)
            msg = json.loads(raw)
            given = msg.get("token") if isinstance(msg, dict) and msg.get("type") == "hello" else None
            privileged = bool(
                isinstance(given, str) and self._shell_token
                and hmac.compare_digest(given.encode(), self._shell_token.encode())
            )
            ok = privileged or (isinstance(given, str) and hmac.compare_digest(given.encode(), self._token.encode()))
        except (asyncio.TimeoutError, ConnectionClosed, json.JSONDecodeError, TypeError, UnicodeDecodeError):
            ok = privileged = False
            msg = {}
        if not ok:
            await conn.close(CLOSE_UNAUTHORIZED, "unauthorized")
            return None
        kind = msg.get("client") if msg.get("client") in CLIENT_KINDS else "cli"
        await conn.send(json.dumps({"type": "welcome", "privileged": privileged, **self._welcome()}))
        return Client(conn, kind, privileged)

    @property
    def has_privileged_client(self) -> bool:
        return any(c.privileged for c in self.clients)
