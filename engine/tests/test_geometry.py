import pytest

from jarvis.geometry import Monitor, Rect, ScaleMap, normalize_to_virtual_desk, virtual_desktop


def mon(id, left, top, w, h, dpi=1.0, primary=False):
    return Monitor(id=id, rect=Rect(left, top, w, h), dpi_scale=dpi, primary=primary)


class TestRect:
    def test_edges_and_center(self):
        r = Rect(-1920, 0, 1920, 1080)
        assert r.right == 0
        assert r.bottom == 1080
        assert r.center == (-960, 540)

    def test_contains_is_half_open(self):
        r = Rect(0, 0, 100, 50)
        assert r.contains(0, 0)
        assert r.contains(99, 49)
        assert not r.contains(100, 10)
        assert not r.contains(10, 50)

    def test_union(self):
        a = Rect(-1920, -200, 1920, 1080)
        b = Rect(0, 0, 2560, 1600)
        assert a.union(b) == Rect(-1920, -200, 4480, 1800)


class TestScaleMap:
    def test_scale_caps_long_edge(self):
        sm = ScaleMap.for_monitor(mon(0, 0, 0, 2560, 1600), max_long_edge=1280)
        assert sm.scale == pytest.approx(0.5)
        assert (sm.image_width, sm.image_height) == (1280, 800)

    def test_never_upscales(self):
        sm = ScaleMap.for_monitor(mon(0, 0, 0, 1024, 768), max_long_edge=1280)
        assert sm.scale == 1.0
        assert (sm.image_width, sm.image_height) == (1024, 768)

    def test_portrait_monitor_uses_height_as_long_edge(self):
        sm = ScaleMap.for_monitor(mon(0, 0, 0, 1440, 2560), max_long_edge=1280)
        assert sm.scale == pytest.approx(0.5)
        assert (sm.image_width, sm.image_height) == (720, 1280)

    def test_rejects_long_edge_beyond_api_limit(self):
        with pytest.raises(ValueError):
            ScaleMap.for_monitor(mon(0, 0, 0, 3840, 2160), max_long_edge=3000)

    def test_respects_megapixel_limit(self):
        # 2560 long edge would be ~3.69 MP for 16:9 but 2560x1600 = 4.1 MP, over the 3.75 MP cap
        sm = ScaleMap.for_monitor(mon(0, 0, 0, 2560, 1600), max_long_edge=2560)
        assert sm.image_width * sm.image_height <= 3_750_000

    @pytest.mark.parametrize("dpi", [1.0, 1.25, 1.5, 1.75])
    @pytest.mark.parametrize(
        "left,top,w,h",
        [(0, 0, 1920, 1080), (-2560, -400, 2560, 1440), (1920, 0, 3840, 2160), (-1366, 312, 1366, 768)],
    )
    def test_round_trip_within_one_pixel(self, dpi, left, top, w, h):
        m = mon(1, left, top, w, h, dpi=dpi)
        sm = ScaleMap.for_monitor(m, max_long_edge=1280)
        for fx, fy in [(0, 0), (0.5, 0.5), (0.999, 0.999), (0.13, 0.87)]:
            px = left + int(fx * (w - 1))
            py = top + int(fy * (h - 1))
            ix, iy = sm.to_image(px, py)
            bx, by = sm.to_physical(ix, iy)
            # one image pixel spans 1/scale physical pixels
            tol = 1 / sm.scale
            assert abs(bx - px) <= tol
            assert abs(by - py) <= tol

    def test_to_physical_uses_origin(self):
        sm = ScaleMap.for_monitor(mon(2, -2560, -400, 2560, 1440), max_long_edge=1280)
        assert sm.to_physical(0, 0) == (-2560, -400)
        assert sm.to_physical(640, 360) == (-1280, 320)

    def test_to_physical_clamps_into_monitor(self):
        sm = ScaleMap.for_monitor(mon(0, 0, 0, 1920, 1080), max_long_edge=1280)
        assert sm.to_physical(5000, -20) == (1919, 0)

    def test_as_dict_is_json_ready(self):
        sm = ScaleMap.for_monitor(mon(3, -1920, 0, 1920, 1080), max_long_edge=1280)
        d = sm.as_dict()
        assert d["monitor_id"] == 3
        assert d["origin_x"] == -1920
        assert d["image_width"] == 1280


class TestVirtualDesktop:
    def test_bounds_include_negative_monitors(self):
        mons = [mon(0, 0, 0, 1920, 1080, primary=True), mon(1, -2560, -360, 2560, 1440)]
        assert virtual_desktop(mons) == Rect(-2560, -360, 4480, 1440)

    def test_normalize_corners(self):
        vd = Rect(-2560, -360, 4480, 1440)
        assert normalize_to_virtual_desk(-2560, -360, vd) == (0, 0)
        assert normalize_to_virtual_desk(vd.right - 1, vd.bottom - 1, vd) == (65535, 65535)

    def test_normalize_primary_origin(self):
        vd = Rect(-2560, -360, 4480, 1440)
        nx, ny = normalize_to_virtual_desk(0, 0, vd)
        # Windows maps normalized -> pixel as floor(n * (W-1) / 65535) roughly; check we land on the pixel
        back_x = vd.left + round(nx * (vd.width - 1) / 65535)
        back_y = vd.top + round(ny * (vd.height - 1) / 65535)
        assert (back_x, back_y) == (0, 0)
