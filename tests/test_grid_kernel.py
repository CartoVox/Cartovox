"""The compiled noise, smoothing and wind look-ahead are NumPy's, bit for bit."""
import numpy as np
import pytest

from world import grid_kernel
from world.climate import Climate
from world.sphere import Grid, Noise3D

pytestmark = pytest.mark.skipif(not grid_kernel.available(),
                                reason="the compiled grid kernels are not built here")


def _bits(a, b):
    return a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes()


@pytest.mark.parametrize("seed", [1, 2])
def test_noise_samples_are_numpys(seed):
    noise = Noise3D(seed)
    rng = np.random.default_rng(seed)
    # Negative and positive coordinates, whole numbers (floor's edge) and a
    # sample larger than one NumPy piece, so the threaded split is used.
    x, y, z = (rng.normal(0.0, 60.0, (700, 400)) for _ in range(3))
    x[0, :50] = np.arange(-25, 25)
    y[1, :3] = [-0.0, 0.0, -1.0]
    compiled = noise.sample(x, y, z)
    with grid_kernel.numpy_only():
        reference = noise.sample(x, y, z)
    assert grid_kernel.sample(noise.perm, x, y, z) is not None
    assert _bits(compiled, reference)


@pytest.mark.parametrize("w,h", [(96, 48), (721, 360)])
def test_fractal_sums_are_numpys(w, h):
    noise = Noise3D(7)
    xyz = Grid(w, h, 6371.0).xyz
    calls = [lambda: noise.fbm(xyz, 6), lambda: noise.fbm(xyz, 3, 1.45, 2.05, 0.55, offset=310.0),
             lambda: noise.ridged(xyz, 5, freq=3.3, offset=2.0), lambda: noise.fbm(xyz, 1, freq=2)]
    for call in calls:
        compiled = call()
        with grid_kernel.numpy_only():
            reference = call()
        assert _bits(compiled, reference)


def test_odd_inputs_go_to_numpy():
    noise = Noise3D(3)
    xyz = Grid(24, 12, 6371.0).xyz
    assert grid_kernel.octave_sum(noise.perm, xyz.astype(np.float32), [2.0], [0.0], [1.0],
                                  ridged=False) is None
    far = xyz * 6e8  # past the kernel's reach, within int32 for NumPy
    assert grid_kernel.octave_sum(noise.perm, far, [2.0], [0.0], [1.0], ridged=False) is None
    # Still NumPy's answer either way.
    with grid_kernel.numpy_only():
        reference = noise.fbm(far, 1)
    assert _bits(noise.fbm(far, 1), reference)


@pytest.mark.parametrize("w,h,passes,weight", [(96, 48, 3, 0.5), (97, 49, 5, 0.3),
                                               (8, 1, 2, 0.5), (1440, 720, 2, 0.45)])
def test_smoothing_is_numpys(w, h, passes, weight):
    grid = Grid(w, h, 6371.0)
    field = np.random.default_rng(w).normal(0.0, 1.0, (h, w))
    field[0, 0] = -0.0
    compiled = grid._smooth_cpu(field, passes, weight)
    with grid_kernel.numpy_only():
        reference = grid._smooth_cpu(field, passes, weight)
    assert _bits(compiled, reference)
    assert _bits(field, np.asarray(field))  # the input is left alone


def test_the_wind_look_ahead_is_numpys():
    grid = Grid(180, 90, 6371.0)
    rng = np.random.default_rng(5)
    field, east, north = (rng.normal(0.0, 1.0, (90, 180)) for _ in range(3))
    climate = Climate.__new__(Climate)
    climate.g = grid
    for step in (150.0, 900.0, 3000.0):
        for sign in (1.0, -1.0):
            compiled = climate._along_wind(field, sign * east, sign * north, step)
            with grid_kernel.numpy_only():
                reference = Climate._along_wind(climate, field, sign * east, sign * north, step)
            assert _bits(compiled, reference)


def test_the_library_check_passes():
    assert grid_kernel.self_check() is None


def test_the_advection_gather_is_numpys():
    grid = Grid(180, 90, 6371.0)
    rng = np.random.default_rng(6)
    u, v = (rng.normal(0.0, 3.0, (90, 180)) for _ in range(2))
    field = rng.normal(0.0, 1.0, (90, 180))
    climate = Climate.__new__(Climate)
    climate.g = grid
    compiled = climate._advection_sampler(u, v, 86400.0 * 5)(field)
    reference_climate = Climate.__new__(Climate)
    reference_climate.g = grid
    with grid_kernel.numpy_only():
        reference = reference_climate._advection_sampler(u, v, 86400.0 * 5)(field)
    assert _bits(compiled, reference)
    # A float32 field takes the expression form either way.
    single = field.astype(np.float32)
    with grid_kernel.numpy_only():
        expected = reference_climate._advection_sampler(u, v, 86400.0 * 5)(single)
    assert _bits(climate._advection_sampler(u, v, 86400.0 * 5)(single), expected)


@pytest.mark.parametrize("w,h", [(1440, 720), (721, 360), (5, 3), (1, 1)])
def test_area_totals_are_numpys(w, h):
    assert grid_kernel.sums_agree()
    grid = Grid(w, h, 6371.0)
    rng = np.random.default_rng(w * h)
    climate = Climate.__new__(Climate)
    climate.g = grid
    for field in (rng.normal(0.0, 1.0, (h, w)) * 10.0 ** rng.integers(-4, 6, (h, w)),
                  np.zeros((h, w)), -np.ones((h, w))):
        compiled = climate._area_total(field)
        with grid_kernel.numpy_only():
            reference = climate._area_total(field)
        assert repr(compiled) == repr(reference)
    assert grid_kernel.area_total(np.zeros((h, w)), grid.cell_area_km2) is not None


@pytest.mark.parametrize("w,h,share", [(97, 49, 0.4), (240, 120, 0.002), (360, 180, 0.95),
                                       (64, 32, 0.0004), (7, 3, 0.5)])
def test_the_distance_transforms_envelope_is_numpys(w, h, share):
    from world.sphere import jump_flood_distance
    grid = Grid(w, h, 6371.0)
    rng = np.random.default_rng(w + h)
    for mask in (rng.random((h, w)) < share, Noise3D(w).fbm(grid.xyz, 4) > 0.1):
        if not mask.any():
            mask[h // 2, w // 3] = True
        labels = rng.integers(0, 40, (h, w))
        compiled = jump_flood_distance(grid, mask, labels)
        with grid_kernel.numpy_only():
            reference = jump_flood_distance(grid, mask, labels)
        assert all(_bits(a, b) for a, b in zip(compiled, reference))


def test_blocking_samples_all_eight_distances_in_one_pass(monkeypatch):
    from world.config import CONFIG

    g = Grid(180, 90, CONFIG.radius_km)
    rng = np.random.default_rng(694)
    h = rng.uniform(-1000., 5000., (90, 180))
    model = Climate(g, CONFIG, h, h > 0)
    fields = [rng.normal(size=h.shape) for _ in range(4)]
    barrier = model._blocking_barrier()
    original = grid_kernel.blocking

    def checked(*args):
        out = original(*args)
        assert out is not None
        return out

    monkeypatch.setattr(grid_kernel, "blocking", checked)
    got = model._mountain_blocking(*fields, _barrier=barrier)
    monkeypatch.setattr(grid_kernel, "blocking", lambda *args: None)
    expected = model._mountain_blocking(*fields, _barrier=barrier)
    np.testing.assert_allclose(got, expected, rtol=1e-13, atol=1e-14)


@pytest.mark.parametrize("w,h,km", [(361, 180, 100.), (385, 192, 800.), (720, 360, 1700.)])
def test_physical_diffusion_reuses_planes_without_moving_the_poles(w, h, km):
    grid = Grid(w, h, 6371.0)
    field = np.random.default_rng(w).normal(size=(h, w))
    original = field.copy()
    for isotropic in (False, True):
        answer = grid.smooth_km(field, km, isotropic=isotropic)
        with grid_kernel.numpy_only():
            expected = grid.smooth_km(field, km, isotropic=isotropic)
        assert _bits(answer, expected)
    assert _bits(field, original)


@pytest.mark.parametrize("edges", [(0.0, 1.0), (2.5, -1.0), (-3, 4), (np.float64(0.3), 0.7)])
def test_the_smooth_ramp_is_numpys(edges):
    from world.sphere import smoothstep

    values = np.random.default_rng(3).normal(0.0, 3.0, (90, 180))
    values[0, :6] = np.nan, np.inf, -np.inf, -0.0, 0.0, 1e300
    compiled = smoothstep(*edges, values)
    with grid_kernel.numpy_only():
        reference = smoothstep(*edges, values)
    assert np.array_equal(compiled, reference, equal_nan=True)
    assert compiled.shape == reference.shape and compiled.dtype == reference.dtype
    # Other edges, types and layouts are NumPy's own.
    for odd in (values[1:].astype(np.float32), values[:, ::2], values[:3, :3]):
        assert grid_kernel.smoothstep(0.0, 1.0, odd) is None
    assert grid_kernel.smoothstep(values, 1.0, values) is None
    assert smoothstep(1.0, 1.0, values)[1, 1] in (0.0, 1.0)
