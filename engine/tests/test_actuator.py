import random

import pytest

from jarvis.actuators.input import Actuator, ElevatedWindowError, TargetMovedError
from jarvis.actuators.motion import Speed
from jarvis.platform.base import InputDriver, MouseButton, WindowInfo
from jarvis.safety.control import AgentControl, TaskCancelled, TaskPaused


class FakeDriver(InputDriver):
    def __init__(self, elevated=False):
        self.pos = (0, 0)
        self.log = []
        self.elevated = elevated

    def cursor_position(self):
        return self.pos

    def move_to(self, x, y):
        self.pos = (x, y)
        self.log.append(("move", x, y))

    def button(self, button, down):
        self.log.append(("button", MouseButton(button).value, down))

    def scroll(self, dx, dy):
        self.log.append(("scroll", dx, dy))

    def key(self, name, down):
        self.log.append(("key", name, down))

    def type_char(self, ch):
        self.log.append(("char", ch))

    def foreground_window(self):
        return WindowInfo(1, "Notepad", "notepad.exe", 42, False)

    def window_at(self, x, y):
        return WindowInfo(2, "Admin thing", "regedit.exe", 43, self.elevated)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.on_sleep = None

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += max(s, 0)
        if self.on_sleep:
            self.on_sleep()


class Clipboard:
    def __init__(self, text="original"):
        self.text = text
        self.history = []

    def get(self):
        return self.text

    def set(self, t):
        self.text = t
        self.history.append(t)
        return True


@pytest.fixture
def rig():
    driver = FakeDriver()
    control = AgentControl()
    control.begin_task()
    events = []
    clock = FakeClock()
    clip = Clipboard()
    act = Actuator(
        driver,
        control,
        events.append,
        speed=Speed.NORMAL,
        sleep=clock.sleep,
        clock=clock.time,
        clipboard=(clip.get, clip.set),
        rng=random.Random(0),
    )
    return act, driver, control, events, clock, clip


def moves(driver):
    return [e for e in driver.log if e[0] == "move"]


class TestMove:
    def test_lands_on_target(self, rig):
        act, driver, *_ = rig
        act.move(800, 600)
        assert driver.pos == (800, 600)
        assert len(moves(driver)) > 30  # animated, not teleported

    def test_announces_path_before_moving(self, rig):
        act, driver, _, events, *_ = rig
        act.move(800, 600)
        first = events[0]
        assert first["type"] == "cursor_path"
        assert first["points"][-1][1:] == [800, 600]
        assert first["duration"] > 0

    def test_takes_about_the_planned_duration(self, rig):
        act, driver, _, events, clock, _ = rig
        act.move(800, 0)
        assert clock.now == pytest.approx(events[0]["duration"], abs=0.02)

    def test_fast_mode_teleports(self, rig):
        act, driver, *_ = rig
        act.speed = Speed.FAST
        act.move(800, 600)
        assert moves(driver) == [("move", 800, 600)]

    def test_takeover_mid_move_aborts(self, rig):
        act, driver, control, events, clock, _ = rig
        n = {"i": 0}

        def maybe_takeover():
            n["i"] += 1
            if n["i"] == 10:
                control.on_user_input("mouse")

        clock.on_sleep = maybe_takeover
        with pytest.raises(TaskPaused):
            act.move(1000, 800)
        assert driver.pos != (1000, 800)
        assert events[-1]["type"] == "cursor_abort"

    def test_kill_mid_move_aborts(self, rig):
        act, driver, control, events, clock, _ = rig
        clock.on_sleep = control.kill
        with pytest.raises(TaskCancelled):
            act.move(1000, 800)

    def test_corrects_landing_error(self, rig):
        act, driver, *_ = rig
        real_move = driver.move_to

        def off_by_three(x, y):
            real_move(x + 3, y)

        driver.move_to = off_by_three
        act.speed = Speed.FAST
        act.move(500, 500)
        # first lands at 503, a correction lands at 500+3 as well; we only assert we tried to correct
        assert act.last_landing_error == 3


class TestClick:
    def test_click_moves_then_presses(self, rig):
        act, driver, _, events, *_ = rig
        act.click(300, 200)
        assert driver.pos == (300, 200)
        assert driver.log[-2:] == [("button", "left", True), ("button", "left", False)]
        assert any(e["type"] == "cursor_click" for e in events)

    def test_double_click(self, rig):
        act, driver, *_ = rig
        act.click(300, 200, count=2)
        presses = [e for e in driver.log if e[0] == "button" and e[2]]
        assert len(presses) == 2

    def test_right_click(self, rig):
        act, driver, *_ = rig
        act.click(300, 200, button=MouseButton.RIGHT)
        assert ("button", "right", True) in driver.log

    def test_aborts_if_target_moved(self, rig):
        act, driver, *_ = rig
        with pytest.raises(TargetMovedError):
            act.click(300, 200, verify=lambda: (330, 200))
        assert not any(e[0] == "button" for e in driver.log)

    def test_small_target_drift_is_tolerated(self, rig):
        act, driver, *_ = rig
        act.click(300, 200, verify=lambda: (305, 204))
        assert ("button", "left", True) in driver.log

    def test_refuses_elevated_window(self, rig):
        act, driver, *_ = rig
        driver.elevated = True
        with pytest.raises(ElevatedWindowError):
            act.click(300, 200)
        assert not any(e[0] == "button" for e in driver.log)


class TestTyping:
    def test_types_each_char(self, rig):
        act, driver, *_ = rig
        act.type_text("hi!")
        assert [e[1] for e in driver.log if e[0] == "char"] == ["h", "i", "!"]

    def test_watch_speed_is_human_readable(self, rig):
        act, driver, _, _, clock, _ = rig
        act.speed = Speed.WATCH
        act.type_text("x" * 40)
        assert clock.now == pytest.approx(40 * 0.025, rel=0.1)

    def test_long_text_is_pasted_and_clipboard_restored(self, rig):
        act, driver, _, _, _, clip = rig
        text = "a" * 250
        act.type_text(text)
        assert clip.history[0] == text
        assert clip.text == "original"
        assert ("key", "ctrl", True) in driver.log
        assert ("key", "v", True) in driver.log
        assert not any(e[0] == "char" for e in driver.log)

    def test_kill_stops_typing(self, rig):
        act, driver, control, _, clock, _ = rig
        n = {"i": 0}

        def kill_after_5():
            n["i"] += 1
            if n["i"] == 5:
                control.kill()

        clock.on_sleep = kill_after_5
        with pytest.raises(TaskCancelled):
            act.type_text("abcdefghijklmnop")
        assert len([e for e in driver.log if e[0] == "char"]) <= 6


class TestKeys:
    def test_combo_presses_in_order_and_releases_in_reverse(self, rig):
        act, driver, *_ = rig
        act.key_combo("ctrl+shift+t")
        assert driver.log == [
            ("key", "ctrl", True),
            ("key", "shift", True),
            ("key", "t", True),
            ("key", "t", False),
            ("key", "shift", False),
            ("key", "ctrl", False),
        ]

    def test_single_key(self, rig):
        act, driver, *_ = rig
        act.key_combo("Return")
        assert driver.log == [("key", "Return", True), ("key", "Return", False)]

    def test_space_separated_sequence(self, rig):
        act, driver, *_ = rig
        act.key_combo("ctrl+a Delete")
        assert [e for e in driver.log if e[2]] == [("key", "ctrl", True), ("key", "a", True), ("key", "Delete", True)]

    def test_modifiers_released_even_on_error(self, rig):
        act, driver, *_ = rig
        real = driver.key

        def boom(name, down):
            if name == "t" and down:
                raise OSError("blocked")
            real(name, down)

        driver.key = boom
        with pytest.raises(OSError):
            act.key_combo("ctrl+t")
        assert ("key", "ctrl", False) in driver.log


def test_scroll_moves_then_scrolls(rig):
    act, driver, *_ = rig
    act.scroll(400, 300, 0, -3)
    assert driver.pos == (400, 300)
    assert driver.log[-1] == ("scroll", 0, -3)
