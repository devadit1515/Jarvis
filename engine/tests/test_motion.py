import math
import random

import pytest

from jarvis.actuators.motion import Speed, bezier_path, ease_in_out, motion_duration


class TestEase:
    def test_endpoints(self):
        assert ease_in_out(0.0) == 0.0
        assert ease_in_out(1.0) == 1.0

    def test_monotonic(self):
        vals = [ease_in_out(i / 100) for i in range(101)]
        assert all(b >= a for a, b in zip(vals, vals[1:]))

    def test_slow_at_edges_fast_in_middle(self):
        edge = ease_in_out(0.05) - ease_in_out(0.0)
        mid = ease_in_out(0.525) - ease_in_out(0.475)
        assert mid > edge * 3


class TestDuration:
    @pytest.mark.parametrize("dist", [0, 1, 50, 199])
    def test_short_moves_clamp_to_min(self, dist):
        assert motion_duration(dist, Speed.NORMAL) == pytest.approx(0.25)

    def test_scales_with_distance(self):
        assert motion_duration(400, Speed.NORMAL) == pytest.approx(0.5)

    @pytest.mark.parametrize("dist", [800, 2000, 10000])
    def test_long_moves_clamp_to_max(self, dist):
        assert motion_duration(dist, Speed.NORMAL) == pytest.approx(1.0)

    def test_watch_is_slower_than_normal(self):
        assert motion_duration(400, Speed.WATCH) > motion_duration(400, Speed.NORMAL)

    def test_fast_teleports(self):
        assert motion_duration(5000, Speed.FAST) == 0.0


class TestBezierPath:
    def test_starts_and_ends_exactly(self):
        path = bezier_path((10, 20), (900, 640), Speed.NORMAL, rng=random.Random(1))
        assert path[0].x == 10 and path[0].y == 20
        assert path[-1].x == 900 and path[-1].y == 640
        assert path[0].t == 0.0

    def test_step_rate_about_120hz(self):
        path = bezier_path((0, 0), (800, 0), Speed.NORMAL, rng=random.Random(2))
        duration = path[-1].t
        assert duration == pytest.approx(1.0)
        assert len(path) == pytest.approx(duration * 120 + 1, abs=2)
        steps = [b.t - a.t for a, b in zip(path, path[1:])]
        assert max(steps) <= 1 / 120 + 1e-9

    def test_arc_deviation_bounded(self):
        # control points sit at most min(0.2*dist, 80) off the line, so the curve stays within that band
        for seed in range(30):
            start, end = (0, 0), (1000, 0)
            path = bezier_path(start, end, Speed.NORMAL, rng=random.Random(seed))
            assert max(abs(p.y) for p in path) <= 80 + 1

    def test_arc_is_actually_curved(self):
        path = bezier_path((0, 0), (1000, 0), Speed.NORMAL, rng=random.Random(3))
        assert max(abs(p.y) for p in path) > 10

    def test_short_move_arc_scales_down(self):
        path = bezier_path((0, 0), (100, 0), Speed.NORMAL, rng=random.Random(4))
        assert max(abs(p.y) for p in path) <= 20 + 1

    def test_points_are_integers(self):
        path = bezier_path((0, 0), (333, 777), Speed.WATCH, rng=random.Random(5))
        assert all(isinstance(p.x, int) and isinstance(p.y, int) for p in path)

    def test_fast_mode_is_single_point(self):
        path = bezier_path((0, 0), (1000, 500), Speed.FAST)
        assert len(path) == 1
        assert (path[0].x, path[0].y, path[0].t) == (1000, 500, 0.0)

    def test_zero_distance(self):
        path = bezier_path((50, 50), (50, 50), Speed.NORMAL)
        assert path[-1].x == 50 and path[-1].y == 50

    def test_works_with_negative_coordinates(self):
        path = bezier_path((-2000, -300), (500, 400), Speed.NORMAL, rng=random.Random(6))
        assert (path[0].x, path[0].y) == (-2000, -300)
        assert (path[-1].x, path[-1].y) == (500, 400)

    def test_path_progresses_toward_target(self):
        path = bezier_path((0, 0), (1000, 0), Speed.NORMAL, rng=random.Random(7))
        xs = [p.x for p in path]
        assert all(b >= a - 1 for a, b in zip(xs, xs[1:]))
        assert math.isclose(xs[len(xs) // 2], 500, abs_tol=60)
