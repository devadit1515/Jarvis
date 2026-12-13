"""Engine composition: platform objects, safety, actuators and the RPC surface."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any, AsyncIterator, Callable

from jarvis.actuators.input import Actuator, ActionError
from jarvis.actuators.motion import Speed
from jarvis.actuators.screen import Screenshotter
from jarvis.api.rpc import ACTION_FAILED, Dispatcher, RpcError
from jarvis.config import VERSION, Settings, load_settings, save_settings
from jarvis.platform.base import InputDriver, InputHooks, MouseButton, ScreenSource
from jarvis.safety.control import AgentControl, ControlState, TaskCancelled, TaskPaused
from jarvis.ui import CardBroker

log = logging.getLogger(__name__)

Broadcast = Callable[[str, dict], None]
USER_ACTIVE_GRACE = 2.0  # seconds after physical input during which direct actions are refused

PRIVILEGED_METHODS = {
    "input.move", "input.click", "input.drag", "input.scroll", "input.type", "input.key",
    "ui.answer", "ui.replay", "control.resume", "settings.set", "secrets.set_api_key",
    "audio.playback", "task.submit",
}  # fmt: skip


class Engine:
    def __init__(
        self,
        driver: InputDriver,
        screen: ScreenSource,
        hooks: InputHooks | None,
        *,
        settings: Settings | None = None,
        persist_settings: bool = True,
        clipboard=None,
        require_consent: bool = False,
    ) -> None:
        self.driver = driver
        self.screen = screen
        self.hooks = hooks
        self.settings = settings or load_settings()
        self._persist = persist_settings
        self.require_consent = require_consent
        self.has_shell = lambda: False  # set by the daemon: is a privileged shell connected?
        self.settings_listeners: list = []
        self.start_voice = None  # set by the daemon: async () -> None, loads and attaches the voice pipeline
        self._voice_installing = False
        self.control = AgentControl()
        self._broadcast: Broadcast = lambda m, p: None
        self.actuator = Actuator(
            driver, self.control, self._emit_event, speed=Speed(self.settings.speed), clipboard=clipboard
        )
        self.shots = Screenshotter(screen, driver)
        self.cards = CardBroker(lambda m, p: self._broadcast(m, p), self.control)
        self._input_lock = asyncio.Lock()
        self.agent = None  # attached by attach_agent()
        self.voice_binary_handler = None  # set by voice.bridge.attach_voice()
        self.send_binary = lambda data, kinds=None: None  # set by the daemon to the server's binary broadcast
        self.dispatcher = Dispatcher()
        self.control.add_listener(self._on_state)
        self._register()
        self.dispatcher.privileged |= PRIVILEGED_METHODS

    # ---------------------------------------------------------- wiring
    def set_broadcast(self, fn: Broadcast) -> None:
        self._broadcast = fn

    def _emit_event(self, event: dict) -> None:
        event = dict(event)
        self._broadcast(event.pop("type"), event)

    def _on_state(self, state: ControlState, reason: str) -> None:
        self._broadcast("state", {"state": state.value, "reason": reason})
        if state is ControlState.IDLE and reason == "killed":
            self.cards.cancel_all("cancel")

    def start_hooks(self) -> None:
        if self.hooks:
            self.hooks.start(
                on_user_input=self.control.on_user_input, on_kill=self._on_kill_switch, on_resume=self._on_resume_key
            )

    def stop_hooks(self) -> None:
        if self.hooks:
            self.hooks.stop()

    def _on_resume_key(self) -> None:
        log.info("resume hotkey pressed")
        self.control.resume()

    def _on_kill_switch(self) -> None:
        log.warning("kill switch pressed")
        self.control.kill()

    async def on_binary(self, data: bytes, client) -> None:
        if self.voice_binary_handler is not None:
            await self.voice_binary_handler(data, client)

    def welcome(self) -> dict:
        return {
            "version": VERSION,
            "state": self.control.state.value,
            "monitors": [m.as_dict() for m in self.shots.monitors(refresh=True)],
            "settings": self.settings.as_dict(),
        }

    # ---------------------------------------------------------- task scoping
    async def ensure_consent(self) -> None:
        """First-run consent gate for anything that acts on the desktop."""
        if not self.require_consent or self.settings.consent_accepted:
            return
        if self.has_shell():
            self._broadcast("onboarding", {"needed": True})
            raise RpcError(ACTION_FAILED, "Finish the first-run setup in the Jarvis panel before Jarvis can act.")
        from jarvis.platform.windows.prompt import native_consent

        if await asyncio.to_thread(native_consent):
            self.update_settings(consent_accepted=True)
        else:
            raise RpcError(ACTION_FAILED, "The user has not agreed to let Jarvis control this computer.")

    @contextlib.asynccontextmanager
    async def manual_action(self) -> AsyncIterator[None]:
        """Direct input calls (CLI, MCP, panel) behave like a one-step task so
        takeover and the kill switch apply. If the user has taken over, refuse
        until they resume."""
        await self.ensure_consent()
        if self.cards.busy:
            raise TaskPaused("a question is waiting for the user's answer on screen; wait for it")
        if self.control.state is ControlState.PAUSED:
            raise TaskPaused("the user has taken control; ask them to resume (Ctrl+Alt+Enter) first")
        if self.control.locked_out:
            raise TaskCancelled("the user stopped Jarvis with the kill switch; ask them to press Ctrl+Alt+Enter "
                                "to allow actions again")  # fmt: skip
        last = getattr(self.hooks, "last_user_input_at", 0.0) if self.hooks else 0.0
        if last and time.monotonic() - last < USER_ACTIVE_GRACE:
            raise TaskPaused("the user is using the mouse or keyboard right now; wait a moment and try again")
        async with self._input_lock:
            owns_task = self.control.state is ControlState.IDLE
            if owns_task:
                self.control.begin_task()
            try:
                yield
            finally:
                if owns_task and self.control.state is ControlState.RUNNING:
                    self.control.end_task()
                elif owns_task and self.control.state is ControlState.PAUSED:
                    self.control.release()  # resume then returns to idle; nothing is left "running"

    async def _act(self, fn: Callable[[], Any]) -> Any:
        async with self.manual_action():
            try:
                return await asyncio.to_thread(fn)
            except ActionError as e:
                raise RpcError(ACTION_FAILED, str(e)) from e

    # ---------------------------------------------------------- RPC surface
    def _register(self) -> None:
        d = self.dispatcher
        a = self.actuator

        d.register("system.ping", lambda: "pong")
        d.register("system.status", self.status)

        d.register("control.pause", lambda reason="paused by user": self.control.pause(reason))
        d.register("control.resume", self.control.resume)
        d.register("control.kill", self.control.kill)

        def position():
            x, y = self.driver.cursor_position()
            return {"x": x, "y": y}

        d.register("input.position", position)

        async def move(x: int, y: int, speed: str | None = None):
            await self._act(lambda: a.move(int(x), int(y), speed=Speed(speed) if speed else None))
            px, py = self.driver.cursor_position()
            return {"x": px, "y": py, "landing_error": a.last_landing_error}

        def with_speed(speed: str | None, fn: Callable[[], Any]) -> Callable[[], Any]:
            if not speed:
                return fn

            def run():
                saved = a.speed
                a.speed = Speed(speed)
                try:
                    return fn()
                finally:
                    a.speed = saved

            return run

        async def click(x: int, y: int, button: str = "left", count: int = 1, speed: str | None = None):
            await self._act(
                with_speed(speed, lambda: a.click(int(x), int(y), button=MouseButton(button), count=int(count)))
            )

        async def drag(x0: int, y0: int, x1: int, y1: int):
            await self._act(lambda: a.drag(int(x0), int(y0), int(x1), int(y1)))

        async def scroll(x: int, y: int, dy: int, dx: int = 0):
            await self._act(lambda: a.scroll(int(x), int(y), int(dx), int(dy)))

        async def type_text(text: str, speed: str | None = None):
            await self._act(with_speed(speed, lambda: a.type_text(str(text))))

        async def key(combo: str):
            await self._act(lambda: a.key_combo(str(combo)))

        d.register("input.move", move)
        d.register("input.click", click)
        d.register("input.drag", drag)
        d.register("input.scroll", scroll)
        d.register("input.type", type_text)
        d.register("input.key", key)

        d.register("screen.monitors", lambda: [m.as_dict() for m in self.shots.monitors(refresh=True)])

        async def capture(monitor: int | None = None, max_long_edge: int | None = None, format: str = "png"):
            await self.ensure_consent()
            edge = int(max_long_edge or self.settings.max_long_edge)
            shot = await asyncio.to_thread(self.shots.take, monitor, edge)
            data, media = shot.encode("jpeg" if format == "jpeg" else "png")
            return {"image": data, "media_type": media, "scale_map": shot.scale_map.as_dict()}

        d.register("screen.capture", capture)

        d.register("settings.get", lambda: self.settings.as_dict())
        d.register("settings.set", self.update_settings)

        def answer(request_id: str, answer: str):
            if not self.cards.answer(request_id, answer):
                raise ValueError(f"no pending card {request_id}")

        d.register("ui.answer", answer)

        def replay(request_id: str):
            card = self.cards.card(request_id)
            if card is None:
                raise ValueError(f"no pending card {request_id}")
            # captions always; speech once a TTS sink is attached (Phase 7)
            self._broadcast("caption", {"text": card["title"], "role": "assistant"})
            if self.agent is not None and self.agent.narrator.tts:
                self.agent.narrator.tts(card["title"])

        d.register("ui.replay", replay)

        async def submit(text: str):
            if self.agent is None:
                raise RpcError(ACTION_FAILED, "the brain is not available in this engine")
            text = str(text).strip()
            if not text:
                raise ValueError("text is empty")
            await self.ensure_consent()
            return {"task_id": await self.agent.submit(text)}

        def onboarding_status():
            import os
            from pathlib import Path

            from jarvis import secrets

            port_file = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data" / "DevToolsActivePort"
            return {
                "consent_accepted": self.settings.consent_accepted,
                "has_api_key": secrets.has_api_key(),
                "chrome_remote_debugging": port_file.exists(),
                "voice_ready": self.voice_binary_handler is not None,
                "voice_models_installed": _voice_models_installed(),
                "voice_installing": self._voice_installing,
            }

        d.register("onboarding.status", onboarding_status)

        async def voice_install():
            """Download the local voice models (about 560 MB), then start voice."""
            if self._voice_installing:
                return {"started": False, "reason": "already downloading"}
            self._voice_installing = True

            async def run():
                from jarvis.voice import fetch

                self._broadcast("voice_install", {"status": "downloading"})
                try:
                    code = await asyncio.to_thread(fetch.main)
                    if code != 0:
                        raise RuntimeError(f"fetch exited with {code}")
                    self._broadcast("voice_install", {"status": "loading"})
                    if self.start_voice is not None and self.voice_binary_handler is None:
                        await self.start_voice()
                    self._broadcast("voice_install", {"status": "done"})
                except Exception as e:
                    log.exception("voice model download failed")
                    self._broadcast("voice_install", {"status": "error", "error": str(e)[:300]})
                finally:
                    self._voice_installing = False

            asyncio.get_running_loop().create_task(run())
            return {"started": True}

        d.register("voice.install", voice_install)
        d.privileged.add("voice.install")

        d.register("task.submit", submit)
        d.register("task.cancel", self.control.kill)

        def set_key(key: str):
            from jarvis import secrets

            if not str(key).strip():
                raise ValueError("key is empty")
            secrets.set_api_key(str(key))
            return {"has_key": True}

        def key_status():
            from jarvis import secrets

            return {"has_key": secrets.has_api_key()}

        d.register("secrets.set_api_key", set_key)
        d.register("secrets.status", key_status)

    def attach_agent(self, agent) -> None:
        """Also exposes the agent's policy-gated tools over RPC for the
        Claude Code MCP shim: same gate, same cards, same overlay."""
        self.agent = agent
        d = self.dispatcher
        from jarvis.brain.computer import ToolError
        from jarvis.brain.gate import HandedOff, ToolDenied

        async def gated(fn, read_only: bool = False):
            # looking (screenshot, zoom, snapshot) neither starts a task nor is refused while paused
            if read_only:
                await self.ensure_consent()  # screenshots and page contents leave the machine too
            scope = contextlib.nullcontext() if read_only else self.manual_action()
            async with scope:
                try:
                    out = await fn()
                except HandedOff as e:
                    return {"content": [{"type": "text", "text": str(e)}]}
                except (ToolError, ToolDenied, ActionError) as e:
                    raise RpcError(ACTION_FAILED, str(e)) from e
                return {"content": out.content}

        read_only_actions = {"screenshot", "zoom", "cursor_position"}

        async def computer_act(action: str, input: dict | None = None):
            agent.gate.next_turn()  # each MCP call counts as a turn for one-shot approvals
            return await gated(lambda: agent.computer.execute(str(action), dict(input or {})),
                               read_only=str(action) in read_only_actions)

        async def shortcut_run(name: str, input: dict | None = None):
            if agent.shortcuts is None:
                raise RpcError(ACTION_FAILED, "shortcuts are not available")
            return await gated(lambda: agent.shortcuts.run(str(name), dict(input or {})),
                               read_only=str(name) == "now_playing")

        async def handoff(message: str, reason: str = "other"):
            agent.narrator.say(message)
            answer = await self.cards.show("handoff", message, body=f"Reason: {reason}")
            return {"answer": answer}

        async def confirm(summary: str, risk: str = "other"):
            agent.narrator.say(summary)
            answer = await self.cards.show("confirm", summary, risk=risk)
            approved = answer.strip().lower() in ("yes", "y")
            if approved:
                agent.gate.grant_approval(summary)
            return {"approved": approved}

        async def uia_snapshot():
            if agent.uia is None:
                raise RpcError(ACTION_FAILED, "UI Automation is not available")
            return await gated(agent.uia.snapshot, read_only=True)

        async def uia_act(id: int, action: str, value: str = ""):
            if agent.uia is None:
                raise RpcError(ACTION_FAILED, "UI Automation is not available")
            agent.gate.next_turn()
            return await gated(lambda: agent.uia.run(int(id), str(action), str(value)))

        async def browser_run(name: str, input: dict | None = None):
            if agent.browser is None:
                raise RpcError(ACTION_FAILED, "the browser layer is not available")
            agent.gate.next_turn()
            return await gated(lambda: agent.browser.run(str(name), dict(input or {})),
                               read_only=str(name) == "browser_snapshot")

        async def open_link(url: str):
            return await gated(lambda: agent._custom("open_url", {"url": str(url)}))

        d.register("browser.run", browser_run)
        d.register("link.open", open_link)
        d.register("uia.snapshot", uia_snapshot)
        d.register("uia.act", uia_act)

        def narrate(text: str):
            agent.narrator.milestone(str(text))

        d.register("computer.act", computer_act)
        d.register("shortcut.run", shortcut_run)
        d.register("ui.handoff", handoff)
        d.register("ui.confirm", confirm)
        d.register("ui.narrate", narrate)

        def memory_list():
            return agent.memory.all() if agent.memory is not None else {}

        def memory_forget(key: str):
            return {"forgotten": bool(agent.memory and agent.memory.forget(str(key)))}

        d.register("memory.list", memory_list)
        d.register("memory.forget", memory_forget)
        d.privileged.add("memory.forget")

    def status(self) -> dict:
        backend = getattr(self.screen, "backend", type(self.screen).__name__)
        return {
            "state": self.control.state.value,
            "pause_reason": self.control.pause_reason,
            "monitors": [m.as_dict() for m in self.shots.monitors()],
            "settings": self.settings.as_dict(),
            "capture_backend": backend,
            "pending_cards": self.cards.pending,
        }

    def update_settings(self, **patch) -> dict:
        self.settings = self.settings.update(patch)
        self.actuator.speed = Speed(self.settings.speed)
        if self._persist:
            save_settings(self.settings)
        self._broadcast("settings", self.settings.as_dict())
        for fn in list(self.settings_listeners):
            try:
                fn(self.settings)
            except Exception:
                log.exception("settings listener failed")
        return self.settings.as_dict()


def _voice_models_installed() -> bool:
    from jarvis.voice.engines import models_dir

    root = models_dir()
    return all((root / p).exists() for p in ("silero-vad/silero_vad.onnx", "openwakeword/hey_jarvis_v0.1.onnx",
                                             "kokoro/kokoro-v1.0.int8.onnx", "kokoro/voices-v1.0.bin"))  # fmt: skip


def build_windows_engine(with_agent: bool = False, **kw) -> Engine:
    from jarvis.platform.windows.hooks import WindowsInputHooks
    from jarvis.platform.windows.input import WindowsInput, get_clipboard_text, set_clipboard_text
    from jarvis.platform.windows.screen import WindowsScreen

    kw.setdefault("require_consent", True)
    engine = Engine(
        WindowsInput(),
        WindowsScreen(),
        WindowsInputHooks(),
        clipboard=(get_clipboard_text, set_clipboard_text),
        **kw,
    )
    if with_agent:
        from jarvis.actuators.browser import BrowserBridge
        from jarvis.brain.agent import Agent
        from jarvis.brain.caller import AnthropicCaller
        from jarvis.brain.shortcuts import Shortcuts
        from jarvis.platform.windows.apps import WindowsAppLauncher
        from jarvis.platform.windows.media import WindowsMedia
        from jarvis.platform.windows.uia_tree import UIATree
        from jarvis.secrets import get_api_key

        launcher = WindowsAppLauncher()
        tree = UIATree()
        shortcuts = Shortcuts(launcher, WindowsMedia(key_tap=engine.driver.tap), launcher.open_uri)
        from jarvis.config import app_dir
        from jarvis.memory.store import MemoryStore

        engine.attach_agent(
            Agent(
                engine,
                AnthropicCaller(get_api_key),
                inspector=tree,
                uia_tree=tree,
                browser_bridge=BrowserBridge(),
                memory=MemoryStore(app_dir() / "memory.db"),
                open_url=launcher.open_uri,
                shortcuts=shortcuts,
            )
        )
    return engine
