from jarvis.actuators.browser import DomRect, find_uid_line, map_to_screen, snapshot_flags
from jarvis.geometry import Rect

SNAPSHOT = """\
## Page content
uid=1_0 RootWebArea "Example Store"
  uid=1_1 link "Home"
  uid=1_2 button "Place order"
  uid=1_3 textbox "Email" value="me@example.com"
  uid=1_4 textbox "Password"
  uid=1_5 Iframe "reCAPTCHA"
"""


def test_find_uid_line_parses_role_and_name():
    assert find_uid_line(SNAPSHOT, "1_2") == ("button", "Place order")
    assert find_uid_line(SNAPSHOT, "1_3") == ("textbox", "Email")
    assert find_uid_line(SNAPSHOT, "9_9") is None


def test_snapshot_flags_detect_captcha():
    flags = snapshot_flags(SNAPSHOT)
    assert flags["captcha"] is True


def test_snapshot_flags_clean_page():
    assert snapshot_flags('uid=1_0 RootWebArea "News"\n  uid=1_1 link "Story"')["captcha"] is False


def test_map_to_screen_scales_css_to_physical():
    # 1280 css px viewport drawn into a 1920 px wide pane at (100, 200): zoom/DPI factor 1.5
    pane = Rect(100, 200, 1920, 1000)
    rect = DomRect(x=200, y=100, w=100, h=40, inner_width=1280, inner_height=667)
    assert map_to_screen(rect, pane) == (100 + int(250 * 1.5), 200 + int(120 * 1.5))


def test_map_to_screen_identity_at_100_percent():
    pane = Rect(0, 80, 1280, 700)
    rect = DomRect(x=10, y=10, w=20, h=20, inner_width=1280, inner_height=700)
    assert map_to_screen(rect, pane) == (20, 100)


def test_map_to_screen_rejects_offscreen():
    pane = Rect(0, 80, 1280, 700)
    rect = DomRect(x=10, y=900, w=20, h=20, inner_width=1280, inner_height=700)
    assert map_to_screen(rect, pane) is None


def test_lines_around_returns_dialog_context():
    snap = 'uid=1_0 RootWebArea "Files"\n  uid=1_7 dialog "Delete 5 files?"\n    uid=1_8 button "OK"\n'
    from jarvis.actuators.browser import lines_around

    around = lines_around(snap, "1_8")
    assert "Delete 5 files?" in around
