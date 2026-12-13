from jarvis.safety.takeover import MotionFilter


def test_first_physical_event_only_sets_anchor():
    f = MotionFilter(threshold=4)
    assert f.feed(100, 100, t=0.0) is False


def test_slow_drift_accumulates_to_threshold():
    f = MotionFilter(threshold=4)
    f.feed(100, 100, t=0.00)
    assert f.feed(101, 100, t=0.01) is False
    assert f.feed(102, 100, t=0.02) is False
    assert f.feed(103, 100, t=0.03) is False
    assert f.feed(104, 100, t=0.04) is True


def test_sensor_noise_in_place_never_fires():
    f = MotionFilter(threshold=4)
    f.feed(100, 100, t=0.0)
    for i in range(50):
        assert f.feed(100 + (i % 2), 100, t=0.01 * i) is False


def test_anchor_expires_after_quiet_period():
    f = MotionFilter(threshold=4, settle=0.3)
    f.feed(100, 100, t=0.0)
    f.feed(102, 100, t=0.1)
    # long pause: tiny bump much later starts a fresh anchor
    assert f.feed(104, 100, t=5.0) is False


def test_injected_move_resets_anchor():
    f = MotionFilter(threshold=4)
    f.feed(100, 100, t=0.0)
    f.injected()  # Jarvis moved the cursor far away
    # physical event now reports the new cursor position; that jump is not the user's
    assert f.feed(900, 500, t=0.05) is False
    assert f.feed(901, 500, t=0.06) is False


def test_fires_once_then_rearms():
    f = MotionFilter(threshold=4)
    f.feed(0, 0, t=0.0)
    assert f.feed(10, 0, t=0.01) is True
    assert f.feed(11, 0, t=0.02) is False
    assert f.feed(15, 0, t=0.03) is True
