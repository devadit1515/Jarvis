"""Executes computer_toolset_20260801 member calls on the real desktop.

Coordinates from the model are in the pixel space of the most recent
screenshot; ScaleMap maps them to physical virtual-desktop pixels.
"""

from __future__ import annotations

import asyncio
import base64
import io
import time
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from jarvis.actuators.input import Actuator
from jarvis.actuators.screen import Screenshotter, Shot
from jarvis.brain.gate import ActionGate
from jarvis.geometry import ScaleMap
from jarvis.platform.base import MouseButton
from jarvis.safety.control import AgentControl
from jarvis.safety.inspect import NullInspector, TargetInfo, TargetInspector
from jarvis.safety.policy import ActionContext, Risk

SETTLE_SECONDS = 0.35  # let the UI repaint before a screenshot that follows an action
MAX_WAIT = 30.0


class ToolError(Exception):
    pass


@dataclass
class ToolOutput:
    content: list[dict] = field(default_factory=lambda: [{"type": "text", "text": "OK"}])
    image_png: bytes | None = None  # for the trajectory log

    @classmethod
    def text(cls, s: str) -> ToolOutput:
        return cls([{"type": "text", "text": s}])

    @classmethod
    def image(cls, shot_png: bytes) -> ToolOutput:
        data = base64.b64encode(shot_png).decode("ascii")
        return cls([{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}], shot_png)


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=3)
    return buf.getvalue()


CLICK_MEMBERS = {
    "left_click": (MouseButton.LEFT, 1),
    "right_click": (MouseButton.RIGHT, 1),
    "middle_click": (MouseButton.MIDDLE, 1),
    "double_click": (MouseButton.LEFT, 2),
    "triple_click": (MouseButton.LEFT, 3),
}
_MODIFIER_NAMES = {"shift": "shift", "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "super": "win", "cmd": "win", "win": "win", "meta": "win"}


class ComputerTools:
    def __init__(
        self,
        actuator: Actuator,
        shots: Screenshotter,
        control: AgentControl,
        gate: ActionGate,
        inspector: TargetInspector | None = None,
        max_long_edge: int = 1280,
    ) -> None:
        self.act = actuator
        self.shots = shots
        self.control = control
        self.gate = gate
        self.inspector = inspector or NullInspector()
        self.max_long_edge = max_long_edge
        self.scale_map: ScaleMap | None = None
        self.monitor_id: int | None = None
        self._last_action_at = 0.0
        self.settle_seconds = SETTLE_SECONDS
        self.held_left = False

    # ---------------------------------------------------------- helpers
    def _phys(self, coord: Any) -> tuple[int, int]:
        if self.scale_map is None:
            raise ToolError("No screenshot yet, so coordinates have no meaning. Take a screenshot first.")
        if not (isinstance(coord, (list, tuple)) and len(coord) == 2):
            raise ToolError(f"coordinate must be [x, y], got {coord!r}")
        x, y = coord
        sm = self.scale_map
        if not (0 <= x < sm.image_width and 0 <= y < sm.image_height):
            raise ToolError(f"coordinate {coord} is outside the {sm.image_width}x{sm.image_height} screenshot")
        return sm.to_physical(x, y)

    def _image_coords(self, px: int, py: int) -> tuple[int, int]:
        return self.scale_map.to_image(px, py) if self.scale_map else (px, py)

    def _modifiers(self, text: str | None) -> list[str]:
        if not text:
            return []
        out = []
        for part in text.lower().split("+"):
            part = part.strip()
            if part not in _MODIFIER_NAMES:
                raise ToolError(f"unknown modifier {part!r}; use shift, ctrl, alt or super")
            out.append(_MODIFIER_NAMES[part])
        return out

    def _with_modifiers(self, mods: list[str], fn) -> None:
        held = []
        try:
            for m in mods:
                self.act.driver.key(m, True)
                held.append(m)
            fn()
        finally:
            for m in reversed(held):
                self.act.driver.key(m, False)

    def capture(self, monitor: int | None = None) -> Shot:
        wait = self.settle_seconds - (time.monotonic() - self._last_action_at)
        if wait > 0:
            time.sleep(wait)
        shot = self.shots.take(monitor if monitor is not None else self.monitor_id, self.max_long_edge)
        self.scale_map = shot.scale_map
        self.monitor_id = shot.monitor.id
        return shot

    def _done(self) -> None:
        self._last_action_at = time.monotonic()

    # ---------------------------------------------------------- policy
    def _inspect_point(self, phys: tuple[int, int]) -> TargetInfo | None:
        return self.inspector.at(*phys)

    async def _gate_click(self, name: str, phys: tuple[int, int], verb: str = "click") -> TargetInfo | None:
        """Runs the policy for a pointer action at phys. Returns the inspected target
        (re-inspected after any confirmation card, so a changed screen aborts)."""
        info = await asyncio.to_thread(self._inspect_point, phys)
        ctx = ActionContext(
            tool="click",
            target_name=info.name if info else "",
            target_role=info.role if info else "",
            nearby_text=info.nearby_text if info else "",
            is_password=info.is_password if info else False,
            target_unknown=bool(info and info.unknown),
        )
        what = info.summary() if info and not info.unknown else "that spot"
        verdict = await self.gate.check(ctx, f"Allow Jarvis to {verb} {what}?")
        if verdict.risk is not Risk.SAFE and info and not info.unknown:
            # the card may have been up for minutes: make sure the same thing is still there
            now = await asyncio.to_thread(self._inspect_point, phys)
            if now is None or now.unknown or (now.name, now.role) != (info.name, info.role):
                raise ToolError("The screen changed while waiting for the user's answer. Take a new screenshot.")
        return info

    def _verify_for(self, info: TargetInfo | None, phys: tuple[int, int]):
        """Pre-click check for Actuator.click: the named target must still be under the point."""
        if info is None or info.unknown or not info.name or info.rect is None:
            return None
        x, y = phys

        def verify():
            now = self._inspect_point(phys)
            if now is None or now.unknown:
                return None
            if (now.name, now.role) != (info.name, info.role):
                return (x + 10_000, y)  # a different element is under the point: abort
            if now.rect is not None:
                (cx0, cy0), (cx1, cy1) = info.rect.center, now.rect.center
                return (x + cx1 - cx0, y + cy1 - cy0)
            return None

        return verify

    async def _gate_typing(self, tool: str, text: str = "", key: str = "") -> None:
        info = await asyncio.to_thread(self.inspector.focused)
        ctx = ActionContext(
            tool=tool,
            text=text,
            key=key,
            target_name=info.name if info else "",
            target_role=info.role if info else "",
            nearby_text=info.nearby_text if info else "",
            is_password=info.is_password if info else False,
            target_unknown=bool(info and info.unknown),
        )
        where = f" into {info.summary()}" if info and info.name else ""
        summary = f"Allow Jarvis to press {key}{where}?" if key else f"Allow Jarvis to type{where}?"
        await self.gate.check(ctx, summary)

    # ---------------------------------------------------------- dispatch
    async def execute(self, name: str, inp: dict) -> ToolOutput:
        """Runs one member call. Raises ToolError/ToolDenied/HandedOff/TaskInterrupted."""
        if name not in ("screenshot", "zoom", "cursor_position"):
            self.control.check()
        th = asyncio.to_thread

        if name == "screenshot":
            monitor = inp.get("monitor")  # not part of the model toolset; used by the MCP shim
            try:
                shot = await th(self.capture, None if monitor is None else int(monitor))
            except ValueError as e:
                raise ToolError(str(e)) from e
            return ToolOutput.image(_png(shot.image))

        if name == "zoom":
            return await th(self._zoom, inp.get("region"))

        if name == "cursor_position":
            x, y = self._image_coords(*self.act.driver.cursor_position())
            return ToolOutput.text(f"X={x}, Y={y}")

        if name in CLICK_MEMBERS:
            button, count = CLICK_MEMBERS[name]
            phys = self._phys(inp["coordinate"]) if inp.get("coordinate") is not None else self.act.driver.cursor_position()
            mods = self._modifiers(inp.get("text"))
            info = await self._gate_click(name, phys)
            verify = self._verify_for(info, phys)
            await th(self._with_modifiers, mods,
                     lambda: self.act.click(*phys, button=button, count=count, verify=verify))  # fmt: skip
            self._done()
            return ToolOutput()

        if name == "mouse_move":
            phys = self._phys(inp["coordinate"])
            await th(self.act.move, *phys)
            self._done()
            return ToolOutput()

        if name == "left_click_drag":
            start = self._phys(inp["start_coordinate"])
            end = self._phys(inp["coordinate"])
            mods = self._modifiers(inp.get("text"))
            await self._gate_click(name, start, verb="drag")
            await self._gate_click(name, end, verb="drop onto")  # dragging onto Trash is a delete
            await th(self._with_modifiers, mods, lambda: self.act.drag(*start, *end))
            self._done()
            return ToolOutput()

        if name == "left_mouse_down":
            await self._gate_click(name, self.act.driver.cursor_position(), verb="press on")
            await th(self.act.driver.button, MouseButton.LEFT, True)
            self.held_left = True
            return ToolOutput()

        if name == "left_mouse_up":
            if self.held_left:
                await self._gate_click(name, self.act.driver.cursor_position(), verb="drop onto")
            await th(self.act.driver.button, MouseButton.LEFT, False)
            self.held_left = False
            self._done()
            return ToolOutput()

        if name == "scroll":
            phys = self._phys(inp["coordinate"]) if inp.get("coordinate") is not None else self.act.driver.cursor_position()
            amount = int(inp.get("scroll_amount", 3))
            direction = inp.get("scroll_direction", "down")
            dx, dy = {"up": (0, amount), "down": (0, -amount), "left": (-amount, 0), "right": (amount, 0)}.get(
                direction, (None, None)
            )
            if dx is None:
                raise ToolError(f"bad scroll_direction {direction!r}")
            mods = self._modifiers(inp.get("text"))
            await th(self._with_modifiers, mods, lambda: self.act.scroll(*phys, dx, dy))
            self._done()
            return ToolOutput()

        if name == "type":
            text = str(inp.get("text", ""))
            await self._gate_typing("type_text", text=text)
            await th(self.act.type_text, text)
            self._done()
            return ToolOutput()

        if name == "key":
            combo = str(inp.get("text", ""))
            repeat = max(1, min(int(inp.get("repeat", 1)), 100))
            await self._gate_typing("key", key=combo)

            def press():
                for _ in range(repeat):
                    self.act.key_combo(combo)

            await th(press)
            self._done()
            return ToolOutput()

        if name == "hold_key":
            combo = str(inp.get("text", ""))
            duration = min(float(inp.get("duration", 1)), MAX_WAIT)
            await self._gate_typing("key", key=combo)
            await th(self._hold, combo, duration)
            self._done()
            return ToolOutput()

        if name == "wait":
            await th(self._wait, min(float(inp.get("duration", 1)), MAX_WAIT))
            return ToolOutput()

        raise ToolError(f"unsupported computer action {name!r}")

    def release_all(self) -> None:
        """After an interruption or at task end: never leave a button held down,
        or the user's own mouse movement would drag things."""
        if self.held_left:
            try:
                self.act.driver.button(MouseButton.LEFT, False)
            finally:
                self.held_left = False

    # ---------------------------------------------------------- blocking bits
    def _hold(self, combo: str, duration: float) -> None:
        keys = [k for k in combo.split("+") if k]
        for k in keys:
            self.act.driver.key(k, True)
        try:
            self._wait(duration)
        finally:
            for k in reversed(keys):
                self.act.driver.key(k, False)

    def _wait(self, duration: float) -> None:
        end = time.monotonic() + duration
        while (left := end - time.monotonic()) > 0:
            self.control.check()
            time.sleep(min(left, 0.05))

    def _zoom(self, region: Any) -> ToolOutput:
        if self.scale_map is None:
            raise ToolError("Take a screenshot before zooming.")
        if not (isinstance(region, (list, tuple)) and len(region) == 4):
            raise ToolError("region must be [x0, y0, x1, y1]")
        x0, y0, x1, y1 = region
        if x1 <= x0 or y1 <= y0:
            raise ToolError("region must have x1 > x0 and y1 > y0")
        sm = self.scale_map
        p0 = sm.to_physical(x0, y0)
        p1 = sm.to_physical(x1, y1)
        mon = next((m for m in self.shots.monitors() if m.id == sm.monitor_id), None)
        if mon is None:
            raise ToolError("the monitor of the last screenshot is gone; take a new screenshot")
        full = self.shots.source.capture(mon)
        crop = full.crop((p0[0] - sm.origin_x, p0[1] - sm.origin_y, p1[0] - sm.origin_x + 1, p1[1] - sm.origin_y + 1))
        scale = min(sm.image_width / crop.width, sm.image_height / crop.height)
        out = crop.resize((max(1, int(crop.width * scale)), max(1, int(crop.height * scale))), Image.Resampling.LANCZOS)
        return ToolOutput.image(_png(out))
