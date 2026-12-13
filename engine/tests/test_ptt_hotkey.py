import pytest

from jarvis.platform.windows import hooks as H
from jarvis.platform.windows import win32

DOWN, UP = win32.WM_KEYDOWN, H.WM_KEYUP


@pytest.fixture
def rig(monkeypatch):
    held = set()
    monkeypatch.setattr(H, "_down", lambda vk: vk in held or (vk == H.VK_SHIFT and held & H.VK_SHIFTS))
    h = H.WindowsInputHooks()
    events = []
    h.on_ptt = events.append

    def key(vk, wparam):
        (held.add if wparam == DOWN else held.discard)(vk)
        h._track_ptt(vk, wparam)

    return key, events


def test_shift_then_win_starts_and_release_stops(rig):
    key, events = rig
    key(0xA0, DOWN)  # left shift
    key(H.VK_LWIN, DOWN)
    key(H.VK_LWIN, UP)
    assert events == [True, False]


def test_win_then_shift_also_works(rig):
    key, events = rig
    key(H.VK_LWIN, DOWN)
    key(0xA1, DOWN)  # right shift
    key(0xA1, UP)
    assert events == [True, False]


def test_ctrl_win_no_longer_triggers(rig):
    key, events = rig
    key(0xA2, DOWN)  # left ctrl
    key(H.VK_LWIN, DOWN)
    assert events == []


def test_shift_win_s_snipping_shortcut_ends_ptt(rig):
    key, events = rig
    key(0xA0, DOWN)
    key(H.VK_LWIN, DOWN)
    key(0x53, DOWN)  # S
    assert events == [True, False]
