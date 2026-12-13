"""Engine daemon: `jarvis-engine` (spawned by the shell, or run by hand)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.handlers
import os
import secrets
import signal
import sys
import threading

from jarvis.api.server import EngineServer
from jarvis.config import VERSION, app_dir, runtime_file
from jarvis.engine import Engine

log = logging.getLogger("jarvis")


def setup_logging(verbose: bool = False) -> None:
    logs = app_dir() / "logs"
    logs.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(logs / "engine.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    root = logging.getLogger()
    root.handlers[:] = [fh, sh]
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("comtypes").setLevel(logging.WARNING)


_voice_lock: asyncio.Lock | None = None


async def _start_voice(engine: Engine) -> None:
    """Load the voice models in the background so the API is up immediately.
    Guarded: startup and voice.install must never load two pipelines."""
    global _voice_lock
    _voice_lock = _voice_lock or asyncio.Lock()
    async with _voice_lock:
        if engine.voice_binary_handler is not None:
            return
        await _load_voice(engine)


async def _load_voice(engine: Engine) -> None:
    try:
        from jarvis.voice.bridge import attach_voice
        from jarvis.voice.engines import assemble_pipeline, load_local_engines

        parts = await asyncio.to_thread(load_local_engines)
        if parts is not None:
            attach_voice(engine, assemble_pipeline(engine, parts), asyncio.get_running_loop())
            engine._broadcast("voice", {"ready": True})
            log.info("voice pipeline ready")
    except Exception:
        log.exception("voice unavailable; continuing without it")


async def serve(engine: Engine, port: int, token: str, stop: asyncio.Event) -> None:
    server = EngineServer(engine.dispatcher, token, engine.welcome, port=port, on_binary=engine.on_binary,
                          shell_token=os.environ.get("JARVIS_SHELL_TOKEN") or None)  # fmt: skip
    engine.cards.has_answerer = lambda: server.has_privileged_client
    engine.has_shell = lambda: server.has_privileged_client
    from jarvis.platform.windows.prompt import native_prompt

    engine.cards.native_prompt = native_prompt
    engine.set_broadcast(server.broadcast)
    engine.send_binary = server.broadcast_binary
    actual = await server.start()
    rt = runtime_file()
    rt.write_text(json.dumps({"port": actual, "token": token, "pid": os.getpid(), "version": VERSION}), "utf-8")
    engine.start_hooks()
    log.info("engine %s ready (pid %d)", VERSION, os.getpid())
    engine.start_voice = lambda: _start_voice(engine)
    voice_task = asyncio.create_task(_start_voice(engine))
    try:
        await stop.wait()
    finally:
        engine.control.kill()
        engine.stop_hooks()
        browser = getattr(getattr(engine.agent, "browser", None), "bridge", None)
        if browser is not None:
            await browser.close()  # don't orphan the node child
        await server.stop()
        try:
            data = json.loads(rt.read_text("utf-8"))
            if data.get("pid") == os.getpid():
                rt.unlink()
        except (OSError, ValueError):
            pass
        log.info("engine stopped")


def _detach_stdin() -> int:
    """Keep a private, non-inheritable copy of the parent's stdin pipe and point
    fd 0 at NUL. Otherwise any child process a library spawns (platform's `ver`,
    helper tools) inherits the pipe and can block waiting for it to close."""
    watch_fd = os.dup(0)  # non-inheritable by default (PEP 446)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)  # on Windows this also updates the process's standard input handle
    os.close(null)
    sys.stdin = open(os.devnull, encoding="utf-8")
    return watch_fd


def _wait_for_stdin_close(watch_fd: int, loop: asyncio.AbstractEventLoop, stop: asyncio.Event) -> None:
    """Exit when the parent closes our stdin pipe."""
    try:
        while os.read(watch_fd, 4096):
            pass
    except OSError:
        pass
    loop.call_soon_threadsafe(stop.set)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="jarvis-engine")
    p.add_argument("--port", type=int, default=int(os.environ.get("JARVIS_PORT", "0")))
    p.add_argument("--verbose", "-v", action="store_true")
    args = p.parse_args(argv)
    token = os.environ.get("JARVIS_TOKEN") or secrets.token_urlsafe(32)
    watch_fd = _detach_stdin() if os.environ.get("JARVIS_WATCH_STDIN") == "1" else None
    setup_logging(args.verbose)

    from jarvis.engine import build_windows_engine

    engine = build_windows_engine(with_agent=True)
    from jarvis.config import app_dir
    from jarvis.memory.store import prune_trajectories

    removed = prune_trajectories(app_dir() / "trajectories", engine.settings.keep_trajectories_days)
    if removed:
        log.info("removed %d old trajectories", removed)

    async def run() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError):
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
        # the shell closes our stdin when it wants us gone (more reliable than signals on Windows)
        if watch_fd is not None:
            # a daemon thread, not the executor: shutdown must not wait on a blocked os.read
            threading.Thread(target=_wait_for_stdin_close, args=(watch_fd, loop, stop), daemon=True).start()
        await serve(engine, args.port, token, stop)

    asyncio.run(run())


if __name__ == "__main__":
    main()
