"""The compiled plate passes paint, blur and measure what NumPy does, bit for bit."""
import numpy as np
import pytest

from world import plate_kernel
from world.atlas import _box, _soft
from world.atlas_stages import Canvas
from world.labels import depth_inside, squared_distance_to
from world.relief_depth import cast_shadow, depth_shade, sky_view
from world.transport_kernel import thread_scope

pytestmark = pytest.mark.skipif(not plate_kernel.available(),
                                reason="the compiled plate passes are not built here")


def _both(compute, threads=(1, 3, 8)):
    """``compute()`` in NumPy, and compiled at several thread counts."""
    with plate_kernel.numpy_only():
        reference = compute()
    for count in threads:
        with thread_scope(count):
            compiled = compute()
        if not isinstance(reference, tuple):
            compiled, reference_parts = (compiled,), (reference,)
        else:
            reference_parts = reference
        for got, want in zip(compiled, reference_parts):
            assert got.dtype == want.dtype and got.shape == want.shape
            assert got.tobytes() == want.tobytes(), count
    return reference


def _canvas(rng, h, w):
    return (rng.random((h, w, 3)) * 255).astype(np.float32)


@pytest.mark.parametrize("seed", [1, 2])
def test_tints_and_layers_are_numpys(seed, monkeypatch):
    rng = np.random.default_rng(seed)
    h, w = 300, 517
    start = _canvas(rng, h, w)
    wide = rng.random((h, w)) * 1.6 - 0.3
    wide[5, :4] = (-0.0, 0.0, np.nan, np.inf)
    narrow = (rng.random((h, w)) * 1.2 - 0.1).astype(np.float32)
    flags = rng.random((h, w)) < 0.3
    column = np.broadcast_to(rng.random((h, 1)), (h, w))
    flipped = narrow[::-1, ::-1]
    layer = rng.integers(0, 256, (h, w, 4), dtype=np.uint8)
    used = []
    original = plate_kernel.tint_rows
    monkeypatch.setattr(plate_kernel, "tint_rows",
                        lambda *a: used.append(1) or original(*a))

    def paint():
        canvas = Canvas(start.copy())
        for index, mask in enumerate((wide, narrow, flags, column, flipped, 0.5)):
            canvas.tint(mask, (13 * index, 255, 0, 255 if index == 2 else 37 * index + 20))
        canvas.over(layer)
        canvas.over_rows(slice(10, 60), layer[100:150])
        canvas.tint_rows(slice(3, 9), flags[3:9], (1, 2, 3, 0))
        return canvas.rgb

    _both(paint)
    assert used


def test_a_band_of_the_canvas_is_painted_alone():
    rng = np.random.default_rng(5)
    start = _canvas(rng, 40, 33)
    mask = rng.random((40, 33))

    def paint():
        canvas = Canvas(start.copy())
        canvas.tint_rows(slice(7, 19), mask[7:19], (200, 100, 50, 128))
        return canvas.rgb

    painted = _both(paint)
    assert painted[:7].tobytes() == start[:7].tobytes()
    assert painted[19:].tobytes() == start[19:].tobytes()


@pytest.mark.parametrize("shape,k", [((257, 391), 1), ((64, 2000), 7), ((5, 9), 30),
                                     ((1, 40), 3), ((40, 1), 3), ((600, 700), 15)])
def test_box_blurs_are_numpys(shape, k):
    rng = np.random.default_rng(k)
    plane = rng.normal(size=shape).astype(np.float32) * 100
    plane.flat[::97] = 0.0
    _both(lambda: _box(plane, k))


def test_box_blurs_read_any_plane_and_leave_it_alone():
    rng = np.random.default_rng(8)
    plane = rng.random((120, 90))
    before = plane.copy()
    _both(lambda: _box(plane[::2, 1:], 4))
    _both(lambda: _soft(plane.astype(np.float32), 40))
    assert plane.tobytes() == before.tobytes()


@pytest.mark.parametrize("seed,share", [(1, 0.2), (2, 0.002), (3, 0.0), (4, 1.0)])
def test_distance_transforms_are_numpys(seed, share):
    rng = np.random.default_rng(seed)
    seeds = rng.random((173, 211)) < share
    seeds[:, 17] = False
    _both(lambda: squared_distance_to(seeds))
    mask = rng.random((90, 140)) < 0.7
    _both(lambda: depth_inside(mask))


def test_distance_transforms_of_lines_and_points():
    for shape in ((1, 1), (1, 9), (9, 1), (2, 2)):
        seeds = np.zeros(shape, bool)
        seeds.flat[-1] = True
        _both(lambda: squared_distance_to(seeds))


@pytest.mark.parametrize("quality", ["subtle", "full"])
def test_relief_depth_is_numpys(quality):
    rng = np.random.default_rng(11)
    ground = rng.random((70, 230)) * 2500.0 - 400.0
    ground[4, 9] = np.nan
    rows = np.linspace(700.0, 2200.0, 70)[:, None]
    _both(lambda: depth_shade(ground, metres_per_pixel_x=rows, metres_per_pixel_y=1800.0,
                              quality=quality, azimuth_deg=290.0))
    _both(lambda: cast_shadow(ground, metres_per_pixel_x=900.0, metres_per_pixel_y=900.0,
                              steps=300, penumbra=40.0))
    plane = rng.random((70, 230)) * 900.0 + 100.0
    _both(lambda: sky_view(ground, metres_per_pixel_x=plane, metres_per_pixel_y=500.0,
                           rays=5, steps=9))


def test_without_the_kernel_numpy_paints_the_same(monkeypatch):
    """The fallback is the reference path: off by the environment, every
    wrapper declines and the NumPy runs."""
    rng = np.random.default_rng(3)
    canvas = Canvas(_canvas(rng, 20, 30))
    monkeypatch.setattr(plate_kernel, "_library", None)
    monkeypatch.setattr(plate_kernel, "_looked", True)
    assert not plate_kernel.available()
    assert not plate_kernel.tint_rows(canvas.rgb[0:5], rng.random((5, 30)), (1, 2, 3, 4))
    assert not plate_kernel.over_rows(canvas.rgb[0:5], np.zeros((5, 30, 4), np.uint8))
    assert plate_kernel.box(rng.random((5, 5)), 1) is None
    assert plate_kernel.squared_distance(np.ones((3, 3), bool)) is None
    assert plate_kernel.rays(rng.random((3, 3)), 1.0, [(1, 0)]) is None
    assert "NumPy" in plate_kernel.summary()
    before = canvas.rgb.copy()
    canvas.tint(rng.random((20, 30)), (9, 9, 9, 200))
    assert canvas.rgb.tobytes() != before.tobytes()


def test_the_kernel_declines_what_it_does_not_read():
    rng = np.random.default_rng(4)
    rgb = _canvas(rng, 6, 8)
    assert not plate_kernel.tint_rows(rgb[:, ::2], rng.random((6, 4)), (1, 2, 3, 4))
    assert not plate_kernel.tint_rows(rgb.astype(np.float64), rng.random((6, 8)), (1, 2, 3, 4))
    assert not plate_kernel.tint_rows(rgb, rng.random((6, 8)).astype(np.float16), (1, 2, 3, 4))
    assert not plate_kernel.tint_rows(rgb, rng.random((5, 8)), (1, 2, 3, 4))
    assert not plate_kernel.over_rows(rgb, np.zeros((6, 8, 4), np.uint16))
    assert not plate_kernel.over_rows(rgb, np.zeros((6, 8, 3), np.uint8))
    assert plate_kernel.box(rng.random(9), 1) is None
    assert plate_kernel.squared_distance(np.ones(4, bool)) is None


def test_the_environment_turns_it_off(monkeypatch):
    monkeypatch.setenv(plate_kernel.ENV, "0")
    assert not plate_kernel.enabled()
    assert "off" in plate_kernel.summary()


def test_the_library_passes_its_self_check():
    assert plate_kernel.self_check() is None
