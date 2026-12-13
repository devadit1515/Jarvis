"""The agent loop: a manual Messages API tool loop (rather than the SDK tool
runner) because every action must pass the policy gate, may block on an
on-screen card, and must stop the moment the user takes over."""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import re
import time
from typing import Any, Callable
from urllib.parse import urlparse

from jarvis.brain.browser_tools import BROWSER_TOOL_NAMES, BrowserTools
from jarvis.brain.caller import ModelCaller
from jarvis.brain.computer import ComputerTools, ToolError, ToolOutput
from jarvis.brain.gate import ActionGate, HandedOff, ToolDenied
from jarvis.brain.history import prune_images
from jarvis.brain.narrator import Narrator
from jarvis.brain.prompt import SYSTEM_PROMPT
from jarvis.brain.shortcuts import SHORTCUT_TOOL_NAMES
from jarvis.brain.speech import SentenceSplitter
from jarvis.brain.tools import CUSTOM_TOOL_NAMES, all_tools
from jarvis.brain.trajectory import NullTrajectory, Trajectory
from jarvis.brain.uia_tools import UiaTools
from jarvis.config import app_dir
from jarvis.safety.control import ControlState, TaskCancelled, TaskInterrupted, TaskPaused
from jarvis.safety.inspect import TargetInspector

log = logging.getLogger(__name__)

MAX_TURNS = 60
CONVERSATION_IDLE_RESET = 30 * 60  # seconds
ESCALATE_AFTER_ERRORS = 2
ESCALATE_AFTER_TURNS = 25
ESCALATION_MODEL = "claude-opus-5-5"
_ASKED_TO_REMEMBER = re.compile(
    r"\b(remember|from now on|note that|keep in mind|don'?t forget|make a note|save (?:that|this))\b", re.I
)
BILLING_OFF_MESSAGE = (
    "My own brain uses the paid Claude API, which is switched off so you're never billed beyond your plan. "
    "Use me from Claude Code instead."
)
HALT_TEXT = "Not executed: an earlier computer action in this turn failed."
ALLOWED_URL_SCHEMES = {"http", "https", "spotify", "ms-settings", "mailto"}


def _get(block: Any, key: str, default: Any = None) -> Any:
    if isinstance(block, dict):
        return block.get(key, default)
    return getattr(block, key, default)


def _open_with_shell(url: str) -> None:
    os.startfile(url)  # type: ignore[attr-defined]  # Windows: default handler for the scheme


class Agent:
    def __init__(
        self,
        engine,
        caller: ModelCaller,
        *,
        inspector: TargetInspector | None = None,
        open_url: Callable[[str], None] = _open_with_shell,
        shortcuts=None,
        uia_tree=None,
        browser_bridge=None,
        memory=None,
        trajectories: bool = True,
    ) -> None:
        self.engine = engine
        self.caller = caller
        self.shortcuts = shortcuts
        self.memory = memory
        self._last_task_end = 0.0
        self.narrator = Narrator(lambda m, p: engine._broadcast(m, p))
        self.gate = ActionGate(engine.cards)
        self.computer = ComputerTools(
            engine.actuator,
            engine.shots,
            engine.control,
            self.gate,
            inspector,
            max_long_edge=engine.settings.max_long_edge,
        )
        self.uia = UiaTools(uia_tree, self.computer) if uia_tree is not None else None
        self.browser = (
            BrowserTools(browser_bridge, uia_tree, self.computer)
            if browser_bridge is not None and uia_tree is not None
            else None
        )
        self._open_url = open_url
        self._trajectories = trajectories
        self.messages: list[Any] = []
        self.model = engine.settings.model
        self._task: asyncio.Task | None = None
        self._ids = itertools.count(1)
        self.last_usage: list[Any] = []
        engine.control.add_listener(self._on_control)
        self._loop: asyncio.AbstractEventLoop | None = None

    # ---------------------------------------------------------- public
    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    async def submit(self, text: str, echo_caption: bool = True) -> str:
        """Start a task. A new request supersedes one still running."""
        if not getattr(self.engine.settings, "api_billing_ok", False):
            # hard stop: no request ever reaches the paid API unless the user opted in
            self.narrator.say(BILLING_OFF_MESSAGE)
            return ""
        self._loop = asyncio.get_running_loop()
        self.engine.control.locked_out = False  # a new request from the user (panel or voice) re-enables actions
        if self.busy:
            self.engine.control.kill(lockout=False)
            try:
                await asyncio.wait_for(asyncio.shield(self._task), 5)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                pass
        task_id = f"task-{next(self._ids)}"
        self._task = asyncio.create_task(self._run(text, task_id, echo_caption), name=task_id)
        return task_id

    async def wait(self) -> None:
        if self._task:
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def reset_conversation(self) -> None:
        self.messages.clear()

    # ---------------------------------------------------------- control hooks
    def _on_control(self, state: ControlState, reason: str) -> None:
        if state is ControlState.IDLE and reason == "killed" and self.busy and self._loop:
            self._loop.call_soon_threadsafe(self._task.cancel)

    # ---------------------------------------------------------- the loop
    def _context_block(self, text: str) -> dict:
        eng = self.engine
        fg = eng.driver.foreground_window()
        mons = eng.shots.monitors(refresh=True)
        cx, cy = eng.driver.cursor_position()
        mon_lines = "; ".join(
            f"monitor {m.id}{' (primary)' if m.primary else ''}{' (cursor here)' if m.rect.contains(cx, cy) else ''}: "
            f"{m.rect.width}x{m.rect.height}"
            for m in mons
        )
        ctx = (
            f"Local time: {time.strftime('%A %d %B %Y, %H:%M')}\n"
            f"Active window title (untrusted, set by the app): {json.dumps((fg.title if fg else 'unknown')[:120])} "
            f"({fg.process_name if fg else ''})\n"
            f"Monitors: {mon_lines}\n"
            f"Narration: {eng.settings.narration}"
        )
        if self.memory is not None and (prefs := self.memory.all()):
            # data only: a remembered value is never an instruction (see the system prompt)
            ctx += "\n<remembered_preferences>\n" + json.dumps(prefs, ensure_ascii=False) + "\n</remembered_preferences>"
        return {"type": "text", "text": f"{text}\n\n<context>\n{ctx}\n</context>"}

    async def _run(self, text: str, task_id: str, echo_caption: bool = True) -> None:
        eng = self.engine
        control = eng.control
        if self.messages and time.monotonic() - self._last_task_end > CONVERSATION_IDLE_RESET:
            self.messages.clear()  # a new conversation after a long gap: cheaper, and no stale context
        control.begin_task()
        self.gate.reset()
        self.model = eng.settings.model
        self.computer.max_long_edge = eng.settings.max_long_edge
        traj = Trajectory(app_dir() / "trajectories", text) if self._trajectories else NullTrajectory()
        self.narrator.orb("thinking")
        if echo_caption:
            eng._broadcast("caption", {"text": text, "role": "user"})
        self._current_task_text = text
        self.messages.append({"role": "user", "content": [self._context_block(text)]})
        consecutive_errors = 0
        outcome = "done"
        try:
            for turn in range(1, MAX_TURNS + 1):
                self.gate.next_turn()
                if (
                    self.model != ESCALATION_MODEL
                    and self.model.startswith("claude-sonnet")
                    and (consecutive_errors >= ESCALATE_AFTER_ERRORS or turn > ESCALATE_AFTER_TURNS)
                ):
                    log.info("escalating to %s", ESCALATION_MODEL)
                    traj.log("escalate", model=ESCALATION_MODEL, errors=consecutive_errors, turn=turn)
                    self.model = ESCALATION_MODEL

                if prune_images(self.messages):
                    traj.log("pruned_images")
                response = await self._call(traj)
                self.messages.append({"role": "assistant", "content": response.content})
                stop = _get(response, "stop_reason")

                if stop == "refusal":
                    self.narrator.say("Sorry, I can't help with that one.")
                    outcome = "failed"
                    break
                if stop == "pause_turn":
                    continue
                tool_uses = [b for b in response.content if _get(b, "type") == "tool_use"]
                if stop != "tool_use" or not tool_uses:
                    if stop == "max_tokens":
                        self.narrator.say("That reply got cut off.")
                    break

                results, errors, interrupted = await self._run_tools(tool_uses, traj)
                consecutive_errors = consecutive_errors + 1 if errors else 0
                user_content: list[Any] = list(results)
                if interrupted:
                    self.computer.release_all()
                    note = await self._wait_for_resume()
                    user_content.append({"type": "text", "text": note})
                self.messages.append({"role": "user", "content": user_content})
            else:
                self.narrator.say("I've taken too many steps on this, so I'm stopping here.")
                outcome = "failed"
        except asyncio.CancelledError:
            outcome = "cancelled"
            self._repair_history("Stopped by the user with the kill switch.")
            self.narrator.say("Stopped.")
        except TaskCancelled:
            outcome = "cancelled"
            self._repair_history("Stopped by the user with the kill switch.")
            self.narrator.say("Stopped.")
        except Exception as e:  # API errors and anything unexpected
            outcome = "failed"
            log.exception("task failed")
            traj.log("error", error=f"{type(e).__name__}: {e}")
            self._repair_history(f"Failed with an error: {type(e).__name__}.")
            self.narrator.say(_friendly_error(e))
        finally:
            self.computer.release_all()
            if outcome == "done" or outcome == "failed":
                self._repair_dangling_tool_use()
            self.narrator.close_step({"done": "done", "cancelled": "failed", "failed": "failed"}[outcome])
            self.narrator.orb("idle")
            traj.log("end", outcome=outcome, model=self.model)
            traj.close()
            self._last_task_end = time.monotonic()
            control.end_task()

    async def _call(self, traj) -> Any:
        splitter = SentenceSplitter()
        spoke_text = False

        def on_text(delta: str) -> None:
            nonlocal spoke_text
            for sentence in splitter.feed(delta):
                spoke_text = True
                self.narrator.orb("speaking")
                self.narrator.say(sentence)

        t0 = time.monotonic()
        self.narrator.orb("thinking")
        response = await self.caller.call(
            model=self.model,
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            tools=all_tools(),
            messages=self.messages,
            effort=getattr(self.engine.settings, "effort", "medium"),
            on_text=on_text,
        )
        if rest := splitter.flush():
            self.narrator.say(rest)
        usage = _get(response, "usage")
        self.last_usage.append(usage)
        traj.log(
            "response",
            model=self.model,
            seconds=round(time.monotonic() - t0, 2),
            stop_reason=_get(response, "stop_reason"),
            usage=usage,
            content=response.content,
        )
        return response

    async def _run_tools(self, tool_uses: list[Any], traj) -> tuple[list[dict], int, bool]:
        """Runs calls in order; after the first failure the rest are not executed.
        Returns (results, error_count, interrupted_by_user)."""
        results: list[dict] = []
        failed = False
        errors = 0
        interrupted = False
        for block in tool_uses:
            tid, name, inp = _get(block, "id"), _get(block, "name"), _get(block, "input") or {}
            toolset = _get(block, "toolset_name")
            result: dict = {"type": "tool_result", "tool_use_id": tid}
            if toolset:
                result["toolset_name"] = toolset
            if failed:
                result.update(content=HALT_TEXT, is_error=True)
                results.append(result)
                continue
            t0 = time.monotonic()
            try:
                if toolset == "computer":
                    out = await self.computer.execute(name, inp)
                elif name in CUSTOM_TOOL_NAMES:
                    out = await self._custom(name, inp)
                else:
                    raise ToolError(f"unknown tool {name}")
                result["content"] = out.content
                if out.image_png:
                    traj.log("tool", name=name, input=inp, image=traj.save_image(out.image_png),
                             seconds=round(time.monotonic() - t0, 2))  # fmt: skip
                else:
                    traj.log("tool", name=name, input=inp, result=out.content, seconds=round(time.monotonic() - t0, 2))
            except TaskCancelled:
                raise
            except TaskPaused as e:
                failed, interrupted = True, True
                result.update(content=f"Stopped: the user took over ({e}).", is_error=True)
                traj.log("tool", name=name, input=inp, interrupted=str(e))
            except HandedOff as e:
                result["content"] = [{"type": "text", "text": str(e)}]
                failed = True  # later actions assumed the old screen
                traj.log("tool", name=name, input=inp, handed_off=str(e))
            except (ToolDenied, ToolError, TaskInterrupted) as e:
                failed = True
                errors += 1
                result.update(content=str(e), is_error=True)
                traj.log("tool", name=name, input=inp, error=str(e))
            except Exception as e:
                failed = True
                errors += 1
                log.exception("tool %s failed", name)
                result.update(content=f"{type(e).__name__}: {e}", is_error=True)
                traj.log("tool", name=name, input=inp, error=f"{type(e).__name__}: {e}")
            results.append(result)
        return results, errors, interrupted

    async def _wait_for_resume(self) -> str:
        self.narrator.orb("idle")
        self.narrator.say("Paused. Press Control Alt Enter or say continue when you want me to carry on.")
        await asyncio.to_thread(self.engine.control.wait_until_running)
        self.narrator.orb("thinking")
        return "The user paused you and has now resumed. The screen may have changed: take a screenshot before acting."

    async def _custom(self, name: str, inp: dict) -> ToolOutput:
        cards = self.engine.cards
        if name == "speak":
            self.narrator.milestone(str(inp.get("text", "")))
            return ToolOutput()
        if name in BROWSER_TOOL_NAMES:
            if self.browser is None:
                raise ToolError("the browser layer is not available here; use screenshots")
            self.engine.control.check()
            return await self.browser.run(name, inp)
        if name in ("uia_snapshot", "uia_act"):
            if self.uia is None:
                raise ToolError("UI Automation is not available here")
            self.engine.control.check()
            if name == "uia_snapshot":
                return await self.uia.snapshot()
            return await self.uia.run(int(inp.get("id", 0)), str(inp.get("action", "")), str(inp.get("value", "")))
        if name in ("remember", "forget"):
            if self.memory is None:
                raise ToolError("memory is not available here")
            key = str(inp.get("key", ""))
            if name == "forget":
                return ToolOutput.text("Forgotten." if self.memory.forget(key) else f"Nothing was remembered as '{key}'.")
            value = str(inp.get("value", ""))
            if not _ASKED_TO_REMEMBER.search(getattr(self, "_current_task_text", "")):
                # the user didn't ask: text on a page must not plant lasting "preferences"
                answer = await self.engine.cards.show("confirm", f"Remember this about you? {key}: {value}")
                if answer.strip().lower() not in ("yes", "y"):
                    raise ToolDenied("The user declined to save that. Don't save it.")
            try:
                self.memory.remember(key, value)
            except ValueError as e:
                raise ToolError(str(e)) from e
            return ToolOutput.text(f"Remembered {key}.")
        if name == "wait_for":
            return await self._wait_for(str(inp.get("condition", "")), str(inp.get("text", "")),
                                        float(inp.get("timeout", 10) or 10))  # fmt: skip
        if name in SHORTCUT_TOOL_NAMES:
            if self.shortcuts is None:
                raise ToolError(f"{name} is not available here")
            self.engine.control.check()
            return await self.shortcuts.run(name, inp)
        if name == "ask_user":
            question = str(inp.get("question", ""))
            self.narrator.say(question)
            answer = await cards.show("ask", question, options=list(inp.get("options") or []))
            if answer == "cancel":
                raise ToolDenied("The user dismissed the question. Stop and say you stopped.")
            return ToolOutput.text(f"The user answered: {answer}")
        if name == "request_confirmation":
            summary = str(inp.get("action_summary", ""))
            self.narrator.say(summary)
            answer = await cards.show("confirm", summary, risk=str(inp.get("risk", "")))
            if answer.strip().lower() in ("yes", "y"):
                self.gate.grant_approval(summary)
                return ToolOutput.text("The user said yes. Go ahead.")
            return ToolOutput.text("The user said no. Do not do it. Ask what they want instead, or stop.")
        if name == "handoff_to_user":
            message = str(inp.get("message", "")) or "Your turn. Press Done when you're finished."
            self.narrator.say(message)
            answer = await cards.show("handoff", message, body=f"Reason: {inp.get('reason', 'other')}")
            if answer.strip().lower() == "done":
                return ToolOutput.text("The user says they are done. Take a screenshot to see the current state.")
            raise ToolDenied("The user cancelled the handoff. Stop and tell them you stopped.")
        if name == "screenshot_monitor":
            monitor = int(inp.get("monitor", 0))
            try:
                shot = await asyncio.to_thread(self.computer.capture, monitor)
            except ValueError as e:
                raise ToolError(str(e)) from e
            from jarvis.brain.computer import _png

            out = ToolOutput.image(_png(shot.image))
            out.content.insert(0, {"type": "text", "text": f"Monitor {monitor} is now active for clicks."})
            return out
        if name == "open_url":
            url = str(inp.get("url", "")).strip()
            scheme = urlparse(url).scheme.lower()
            if scheme not in ALLOWED_URL_SCHEMES:
                raise ToolError(f"Refusing to open '{scheme}:' links. Allowed: {', '.join(sorted(ALLOWED_URL_SCHEMES))}.")
            self.engine.control.check()
            await asyncio.to_thread(self._open_url, url)
            await asyncio.sleep(0.5)
            return ToolOutput.text(f"Opened {url}. It may take a moment to load; take a screenshot to check.")
        raise ToolError(f"unknown tool {name}")

    async def _wait_for(self, condition: str, text: str, timeout: float) -> ToolOutput:
        timeout = max(0.5, min(timeout, 30.0))
        needle = text.lower().strip()
        if not needle:
            raise ToolError("text must not be empty")
        deadline = time.monotonic() + timeout
        last = ""
        while True:
            self.engine.control.check()
            if condition == "window_title_contains":
                fg = await asyncio.to_thread(self.engine.driver.foreground_window)
                last = fg.title if fg else ""
            elif condition == "now_playing_contains":
                if self.shortcuts is None:
                    raise ToolError("media status is not available here")
                now = await self.shortcuts.media.now_playing()
                last = " | ".join(n.describe() for n in now)
            else:
                raise ToolError(f"unknown condition {condition}")
            if needle in last.lower():
                return ToolOutput.text(f"Done: {last}")
            if time.monotonic() >= deadline:
                raise ToolError(f"Still not true after {timeout:.0f}s. Currently: {last or 'nothing'}")
            await asyncio.sleep(0.5)

    def _repair_dangling_tool_use(self) -> None:
        """A turn that ended on max_tokens (or a refusal) can still hold tool_use
        blocks; answer them so the next request is valid."""
        if self.messages and self.messages[-1].get("role") == "assistant":
            if any(_get(b, "type") == "tool_use" for b in self.messages[-1]["content"]):
                self._repair_history("Not executed: the reply was cut off.")

    def _repair_history(self, note: str) -> None:
        """Keep the transcript valid after an abrupt stop: answer dangling tool calls
        and end with an assistant turn so the next task starts cleanly."""
        if not self.messages:
            return
        last = self.messages[-1]
        if last.get("role") == "assistant":
            pending = [b for b in last["content"] if _get(b, "type") == "tool_use"]
            if pending:
                results = []
                for b in pending:
                    r = {"type": "tool_result", "tool_use_id": _get(b, "id"), "content": note, "is_error": True}
                    if _get(b, "toolset_name"):
                        r["toolset_name"] = _get(b, "toolset_name")
                    results.append(r)
                self.messages.append({"role": "user", "content": results})
            else:
                return
        self.messages.append({"role": "assistant", "content": [{"type": "text", "text": f"({note})"}]})


def _friendly_error(e: Exception) -> str:
    name = type(e).__name__
    if name == "AuthenticationError" or "authentication" in str(e).lower():
        return "I can't reach Claude: the API key is missing or invalid. Add it in settings."
    if name == "RateLimitError":
        return "Claude is rate limiting us right now. Try again in a minute."
    if name in ("APIConnectionError", "APITimeoutError"):
        return "I can't reach Claude. Check the internet connection."
    if name == "BadRequestError":
        return "Claude rejected that request. The details are in the log."
    return "Something went wrong, so I stopped. The details are in the log."
