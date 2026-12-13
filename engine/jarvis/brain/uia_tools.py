"""uia_snapshot / uia_act: precise interaction with native Windows apps.

Even when a UIA pattern does the work (invoke, toggle, set_value), the cursor
first flies to the element so the user can see what is being touched.
"""

from __future__ import annotations

import asyncio

from jarvis.actuators.motion import Speed
from jarvis.brain.computer import ComputerTools, ToolError, ToolOutput
from jarvis.safety.policy import ActionContext

ACTIONS = ("click", "double_click", "right_click", "invoke", "toggle", "select", "expand", "collapse", "focus",
           "set_value", "type")  # fmt: skip


class UiaTools:
    def __init__(self, tree, computer: ComputerTools) -> None:
        self.tree = tree
        self.computer = computer

    @property
    def act(self):
        return self.computer.act

    async def snapshot(self) -> ToolOutput:
        fg = self.act.driver.foreground_window()
        if fg is None:
            raise ToolError("no foreground window")
        try:
            title, elements = await asyncio.to_thread(self.tree.snapshot, fg.handle)
        except Exception as e:
            raise ToolError(f"UI Automation snapshot failed: {e}") from e
        sm = self.computer.scale_map
        to_image = None
        if sm is not None:
            def to_image(x, y, sm=sm):
                inside = sm.origin_x <= x < sm.origin_x + sm.width and sm.origin_y <= y < sm.origin_y + sm.height
                return sm.to_image(x, y) if inside else (x, y)
        where = "screenshot pixels" if sm else "physical pixels (no screenshot yet)"
        lines = [f"Window: {title or fg.title} ({fg.process_name}). {len(elements)} interactive elements; "
                 f"positions in {where}; ids are valid until the next uia_snapshot."]  # fmt: skip
        lines += [e.line(to_image) for e in elements]
        if not elements:
            lines.append("No interactive elements exposed. This app may draw its own UI; use screenshots instead.")
        return ToolOutput.text("\n".join(lines))

    async def run(self, eid: int, action: str, value: str = "") -> ToolOutput:
        if action not in ACTIONS:
            raise ToolError(f"action must be one of {', '.join(ACTIONS)}")
        known = self.tree.last
        if not 1 <= eid <= len(known):
            raise ToolError(f"no element [{eid}] in the last snapshot; take a new uia_snapshot")
        el = known[eid - 1]
        try:
            rect = await asyncio.to_thread(self.tree.element_rect, eid)
        except ValueError as e:
            raise ToolError(str(e)) from e
        if rect is None or rect.width < 1:
            raise ToolError(f"element [{eid}] '{el.name}' is gone; take a new uia_snapshot")
        center = rect.center

        typing = action in ("set_value", "type")
        around = await asyncio.to_thread(self.tree.at, *center)  # dialog / ancestor text for "OK"-style buttons
        ctx = ActionContext(
            tool="type_text" if typing else "click",
            text=value if typing else "",
            target_name=el.name,
            target_role=el.role,
            is_password=el.is_password,
            nearby_text=around.nearby_text if around else "",
        )
        label = f"the '{el.name}' {el.role}" if el.name else f"element {eid}"
        await self.computer.gate.check(ctx, f"Allow Jarvis to {action.replace('_', ' ')} {label}?")
        self.computer.control.check()
        th = asyncio.to_thread

        if action in ("click", "double_click", "right_click"):
            from jarvis.platform.base import MouseButton

            button = MouseButton.RIGHT if action == "right_click" else MouseButton.LEFT
            count = 2 if action == "double_click" else 1
            await th(self.act.click, *center, button=button, count=count)
            msg = f"clicked {label}"
        elif action == "type":
            await th(self.act.click, *center)
            await th(self.act.type_text, value)
            msg = f"typed into {label}"
        else:
            if self.act.speed is not Speed.FAST:
                await th(self.act.move, *center)
            try:
                msg = await th(self.tree.pattern_action, eid, action, value)
            except ValueError as e:
                raise ToolError(str(e)) from e
            msg = f"{msg}: {label}"
        self.computer._done()
        return ToolOutput.text(msg.capitalize() + ". Check the result with uia_snapshot or a screenshot if it matters.")
