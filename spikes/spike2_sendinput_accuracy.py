"""Spike 2: does SendInput absolute positioning land within 2 px on every monitor?

Moves the cursor (no clicks) to a grid of points on each monitor using the raw
normalised mapping, with no correction, and compares GetCursorPos.

    uv run --project engine python spikes/spike2_sendinput_accuracy.py

Keep hands off the mouse while it runs (about 5 s).
"""

import time

from jarvis.platform.windows.input import WindowsInput
from jarvis.platform.windows.monitors import enumerate_monitors, system_virtual_desktop


def main() -> None:
    d = WindowsInput()
    mons = enumerate_monitors()
    print("virtual desktop:", system_virtual_desktop())
    start = d.cursor_position()
    worst = 0
    disturbed = 0
    for m in mons:
        r = m.rect
        errs = []
        for fx in (0.0, 0.1, 0.33, 0.5, 0.77, 0.999):
            for fy in (0.0, 0.25, 0.5, 0.75, 0.999):
                x = r.left + int(fx * (r.width - 1))
                y = r.top + int(fy * (r.height - 1))
                d.move_to(x, y)
                time.sleep(0.03)
                ax, ay = d.cursor_position()
                e = max(abs(ax - x), abs(ay - y))
                if e > 50:  # the user moved the mouse; don't count it
                    disturbed += 1
                    continue
                errs.append(e)
        if errs:
            worst = max(worst, max(errs))
            print(
                f"monitor {m.id} {r} dpi={m.dpi_scale:.2f}: n={len(errs)} max_err={max(errs)} px "
                f"mean={sum(errs) / len(errs):.2f} px exact={errs.count(0)}/{len(errs)}"
            )
    d.move_to(*start)
    print(f"RESULT: {'PASS' if worst <= 2 else 'FAIL'} (worst {worst} px, {disturbed} samples disturbed by user)")


if __name__ == "__main__":
    main()
