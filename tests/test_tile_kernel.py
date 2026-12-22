"""The compiled tile loops build the corridors, means, reads and sweeps NumPy does, bit for bit."""
import numpy as np
import pytest

from world import continent_hydrology as chyd
from world import continent_tiles as ct
from world import regional_refinement_geometry as geo
from world import regional_refinement_hydrology as hyd
from world import tile_kernel

pytestmark = pytest.mark.skipif(not tile_kernel.available(),
                                reason="the compiled tile loops are not built here")


def _same(compiled, reference):
    compiled, reference = np.asarray(compiled), np.asarray(reference)
    assert compiled.dtype == reference.dtype and compiled.shape == reference.shape
    assert compiled.tobytes() == reference.tobytes()


def _both(compute):
    """``compute()`` in NumPy and compiled, held to the same bytes."""
    with tile_kernel.numpy_only():
        reference = compute()
    compiled = compute()
    if isinstance(reference, (list, tuple)):
        assert len(compiled) == len(reference)
        for got, want in zip(compiled, reference):
            _same(got, want)
    else:
        _same(compiled, reference)
    return reference


def _counting(monkeypatch, name):
    """Count the calls of ``tile_kernel.name`` that the kernel took."""
    taken = []
    original = getattr(tile_kernel, name)

    def counted(*args, **kwargs):
        result = original(*args, **kwargs)
        if not getattr(tile_kernel._scope, "numpy", False):
            taken.append(result is not None and result is not False)
        return result
    monkeypatch.setattr(tile_kernel, name, counted)
    return taken


def _segments(rng, count, height, width):
    out = []
    for k in range(count):
        a = (float(rng.uniform(-8, height + 8)), float(rng.uniform(-8, width + 8)))
        b = (float(rng.uniform(-8, height + 8)), float(rng.uniform(-8, width + 8)))
        if k % 7 == 0:
            # Whole-cell links as the world's courses lay them, as integers.
            a = (int(a[0]), int(a[1]))
            b = (int(b[0]), int(b[1]))
        if k % 11 == 0:
            b = a
        out.append((a, b, float(rng.uniform(0.0, 4.0))))
    return out


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_river_corridors_are_the_pythons(seed, monkeypatch):
    rng = np.random.default_rng(seed)
    shape = (70, 53)
    segments = _segments(rng, 120, *shape)
    fixed = _segments(rng, 9, *shape)
    detail = rng.random(shape) * 40.0
    warp = (rng.normal(size=shape) * 0.3, rng.normal(size=shape) * 0.3)
    taken = _counting(monkeypatch, "closeness")
    _both(lambda: hyd.corridor_depth(shape, segments, 8, detail, None, warp_noise=warp,
                                     fixed=fixed))
    assert taken and all(taken)


def test_corridor_links_that_meet_the_python_on_its_own_terms():
    """A link along a row through cell centres projects onto signed zeros;
    a link off the plane lays nothing; a weight of zero lays zeros."""
    shape = (12, 15)
    segments = [((3.5, 2.5), (3.5, 9.5), 1.0), ((2.5, 6.5), (9.5, 6.5), 2.0),
                ((-40.0, -40.0), (-30.0, -35.0), 1.0), ((5.0, 5.0), (6.0, 9.0), 0.0)]
    reference = np.zeros(shape)
    for a, b, weight in segments:
        hyd._segment_closeness(shape, a, b, 3.0, weight, reference)
    _same(tile_kernel.closeness(shape, segments, 3.0), reference)


def test_the_corridors_decline_what_they_do_not_lay_the_same_way():
    shape = (8, 8)
    assert tile_kernel.closeness(shape, [((np.float32(1.5), 2.0), (3.0, 4.0), 1.0)], 2.0) is None
    assert tile_kernel.closeness(shape, [((np.nan, 2.0), (3.0, 4.0), 1.0)], 2.0) is None
    assert tile_kernel.closeness(shape, [((1.0, 2.0), (3.0, 4.0), -1.0)], 2.0) is None
    assert tile_kernel.closeness(shape, [((1.0, 2.0), (3.0, 4.0), -0.0)], 2.0) is None
    assert tile_kernel.hypot_agrees()


def _crop(full):
    crop = ct.WorldCrop.__new__(ct.WorldCrop)
    crop.full = full
    return crop


@pytest.mark.parametrize("full", [False, True])
@pytest.mark.parametrize("shape", [(9, 13), (1, 7), (5, 1)])
def test_crop_reads_are_numpys(full, shape, monkeypatch):
    rng = np.random.default_rng(shape[0] * 31 + shape[1])
    field = rng.normal(size=shape) * 300.0
    field[0, 0] = -0.0
    crop = _crop(full)
    fy = rng.uniform(-2.0, shape[0] + 2.0, (23, 17))
    fx = rng.uniform(-3.0, shape[1] + 3.0, (23, 17))
    fy[0, :3] = (0.0, 0.5, float(shape[0] - 1))
    fx[0, :3] = (0.0, float(shape[1]), -1.0)
    rows = np.broadcast_to(fy[:, :1], fy.shape)
    cols = np.broadcast_to(fx[:1, :], fx.shape)
    taken = _counting(monkeypatch, "bilinear")
    _both(lambda: crop.bilinear(field, fy, fx))
    _both(lambda: crop.bilinear(field, rows, cols))
    _both(lambda: crop.bilinear(field.astype(np.float32), fy, fx))
    _both(lambda: crop.bilinear(field, fy[:, 0], fx[:, 0]))
    assert all(taken)


def test_crop_reads_decline_signed_zeros_and_other_types():
    field = np.arange(12.0).reshape(3, 4)
    point = np.array([0.0, 1.5])
    assert tile_kernel.bilinear(field, np.array([-0.0, 1.0]), point, False, False) is None
    assert tile_kernel.bilinear(field, np.array([np.nan, 1.0]), point, False, False) is None
    assert tile_kernel.bilinear(field, point.astype(np.float32), point, False, False) is None
    assert tile_kernel.bilinear(field.astype(np.float32), point, point, False, False) is None
    assert tile_kernel.bilinear(field, point, point, False, False) is not None
    # Declined, the NumPy reads it as it always has.
    crop = _crop(False)
    with tile_kernel.numpy_only():
        expected = crop.bilinear(field, np.array([-0.0, 1.0]), point)
    _same(crop.bilinear(field, np.array([-0.0, 1.0]), point), expected)


@pytest.mark.parametrize("octaves", [1, 3, 6])
def test_plane_noise_is_numpys(octaves, monkeypatch):
    taken = _counting(monkeypatch, "fbm_octave")
    for start, (y0, y1, x0, x1) in ((40.0, (-130.0, 41.0, -7.0, 93.0)),
                                    (3.7, (500.0, 512.0, -1000.0, -960.0))):
        y_km = np.linspace(y0, y1, 37)
        x_km = np.linspace(x0, x1, 29)
        _both(lambda: ct.coordinate_fbm(4242, y_km, x_km, start, octaves, 0.8))
    assert taken and all(taken)


def _blocks(rng, factor, rows, cols, sea_share=0.4):
    coarse = rng.normal(size=(rows, cols)) * 120.0 + (0.5 - sea_share) * 200.0
    fine = (np.repeat(np.repeat(coarse, factor, 0), factor, 1)
            + rng.normal(size=(rows * factor, cols * factor)) * 60.0)
    low = np.where(fine > 0.0, 1.0, -np.inf)
    high = np.where(fine <= 0.0, -1.0, np.inf)
    return coarse, fine, low, high


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_means_by_room_are_numpys(seed, monkeypatch):
    rng = np.random.default_rng(seed)
    factor = 6
    coarse, fine, low, high = _blocks(rng, factor, 9, 11)
    fixed = rng.random(fine.shape) < 0.15
    floor = np.where(rng.random(fine.shape) < 0.9, -260.0, np.nan)
    taken = []
    original = tile_kernel.RoomCells.take

    def take(*args, **kwargs):
        rooms = original(*args, **kwargs)
        if not getattr(tile_kernel._scope, "numpy", False):
            taken.append(rooms is not None)
        return rooms
    monkeypatch.setattr(tile_kernel.RoomCells, "take", take)
    for floored in (None, floor):
        _both(lambda: geo.conserve_within_room(fine, coarse, factor, low, high, fixed=fixed,
                                               floor=floored))
    _both(lambda: geo.conserve_within_room(fine, coarse, factor, low, high))
    assert taken and all(taken)


def test_means_by_room_hold_when_a_wrong_side_cell_and_a_bound_meet():
    rng = np.random.default_rng(9)
    coarse, fine, low, high = _blocks(rng, 4, 6, 6, sea_share=0.6)
    fine[0, :4] = (-3.0, 0.0, -0.0, 2.0)
    low[0, :4] = 0.5
    high[1, :4] = np.inf
    _both(lambda: geo.conserve_within_room(fine, coarse, 4, low, high,
                                           floor=np.full(fine.shape, -150.0)))


@pytest.mark.parametrize("seed", [1, 2])
def test_upstream_sweeps_are_pythons(seed, monkeypatch):
    rng = np.random.default_rng(seed)
    shape = (31, 29)
    cells = shape[0] * shape[1]
    receiver = np.where(rng.random(cells) < 0.1, -1,
                        rng.integers(0, cells, cells)).reshape(shape)
    order = rng.permutation(cells)
    land = rng.random(shape) < 0.8
    weights = [rng.normal(size=shape), rng.random(shape), rng.normal(size=shape) * 3.0]
    taken = _counting(monkeypatch, "accumulate")
    _both(lambda: hyd.accumulate(weights[0], receiver, order, land))
    _both(lambda: chyd.accumulate_many(weights, receiver, order, clamp=[False, True, True]))
    assert taken and all(taken)


def test_upstream_sweeps_decline_what_python_would_read_from_the_end():
    weight = np.ones(4)
    assert tile_kernel.accumulate(weight, np.array([1, 2, -1, 0]), np.array([0, -1, 2])) is None
    assert tile_kernel.accumulate(weight, np.array([1, 2, -2, 0]), np.array([0, 1, 2])) is None
    assert tile_kernel.accumulate(weight, np.array([1.0, 2, -1, 0]), np.array([0, 1])) is None


def test_without_the_kernel_numpy_builds_the_same(monkeypatch):
    rng = np.random.default_rng(5)
    monkeypatch.setattr(tile_kernel, "_library", None)
    monkeypatch.setattr(tile_kernel, "_looked", True)
    assert not tile_kernel.available()
    assert tile_kernel.closeness((4, 4), [((1.0, 1.0), (2.0, 2.0), 1.0)], 2.0) is None
    assert tile_kernel.bilinear(rng.random((3, 3)), np.zeros(2), np.zeros(2), False, False) is None
    assert not tile_kernel.fbm_octave(rng.random((2, 2)), np.zeros(1, np.int64), np.zeros(1),
                                      np.zeros(1, np.int64), np.zeros(1), 1.0, np.zeros((1, 1)))
    assert tile_kernel.accumulate(np.ones(3), np.array([1, 2, -1]), np.arange(3)) is None
    assert "NumPy" in tile_kernel.summary()
    coarse, fine, low, high = _blocks(rng, 4, 3, 3)
    assert geo.conserve_within_room(fine, coarse, 4, low, high).shape == fine.shape


def test_the_environment_turns_it_off(monkeypatch):
    monkeypatch.setenv(tile_kernel.ENV, "0")
    assert not tile_kernel.enabled()
    assert "off" in tile_kernel.summary()


def test_the_library_passes_its_self_check():
    assert tile_kernel.self_check() is None


def test_the_world_maps_noise_is_numpys_in_every_projection(monkeypatch):
    from world import relief_detail
    taken = _counting(monkeypatch, "lattice_noise")
    rows, cols = np.mgrid[0:90, 0:120].astype(np.float64)
    turned = (cols * 0.031 + rows * 0.011 - 1.7, rows * 0.029 - cols * 0.007 + 40.0)
    plain = (cols * 0.05 + 355.0, rows * 0.05 - 0.5)
    for gx, gy in (turned, plain):
        for frequency in (0.25, 1.0, 3.0):
            for wrap_rows in (None, 180):
                _both(lambda: relief_detail._octave(gx, gy, 360, frequency, 91, wrap_rows))
                _both(lambda: relief_detail._land_octave(gx, gy, 360, frequency, 91, wrap_rows))
        assert _both(lambda: relief_detail.detail(gx, gy, 360, 20.0)).dtype == np.float32
    assert taken and all(taken)


def test_a_lattice_finer_than_the_points_stays_in_numpy():
    from world import relief_detail
    gx, gy = np.meshgrid(np.arange(12.0), np.arange(9.0))
    assert tile_kernel.lattice_noise(gx, gy, 4.0, 4.0, None) is None
    _both(lambda: relief_detail._octave(gx, gy, 360, 4.0, 5))
    _both(lambda: relief_detail._land_octave(gx, gy, 360, 4.0, 5, None))


@pytest.mark.parametrize("kind", ["float32", "float64", "uint8", "bool"])
def test_a_projected_tiles_field_reads_are_numpys(kind, monkeypatch):
    from world.map_tiles import _PointReader
    taken = _counting(monkeypatch, "points")
    rng = np.random.default_rng(4)
    field = (rng.normal(size=(40, 80)) * 900).astype(kind) if kind.startswith("float") \
        else rng.integers(0, 2, (40, 80)).astype(kind)
    sx = rng.uniform(-100, 200, (70, 90))
    sy = rng.uniform(-6, 46, (70, 90))
    sx[3, 4] = np.nan
    sy[0, 0], sx[0, 1] = 39.0, 80.0
    for bounded in (False, True) if kind.startswith("float") else (False,):
        _both(lambda: _PointReader(sx, sy)(field, bounded=bounded))
    if kind.startswith("float"):
        field[5, 6] = np.nan
        _both(lambda: _PointReader(sx, sy)(field))
    assert taken and all(taken)
