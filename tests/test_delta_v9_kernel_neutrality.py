"""Exact output and run-local reuse for Delta V9 performance kernels."""
from dataclasses import replace

import numpy as np
import pytest

from world.climate import Climate
from world.config import CONFIG
from world.generation_performance import worker_limit
from world.sphere import Grid, Noise3D, _GRAD3


def old_sample(noise, x, y, z):
    """Independent original corner hashes and three-channel gradient gather."""
    xi, yi, zi = [np.floor(a).astype(np.int32) for a in (x, y, z)]
    xf, yf, zf = x-xi, y-yi, z-zi

    def fade(t):
        return t*t*t*(t*(t*6-15)+10)

    def grad(dx, dy, dz):
        g = _GRAD3[noise._hash(xi+dx, yi+dy, zi+dz)]
        return g[..., 0]*(xf-dx) + g[..., 1]*(yf-dy) + g[..., 2]*(zf-dz)

    u, v, w = fade(xf), fade(yf), fade(zf)
    n000, n100 = grad(0, 0, 0), grad(1, 0, 0)
    n010, n110 = grad(0, 1, 0), grad(1, 1, 0)
    n001, n101 = grad(0, 0, 1), grad(1, 0, 1)
    n011, n111 = grad(0, 1, 1), grad(1, 1, 1)
    x00 = n000 + u*(n100-n000)
    x10 = n010 + u*(n110-n010)
    x01 = n001 + u*(n101-n001)
    x11 = n011 + u*(n111-n011)
    y0 = x00 + v*(x10-x00)
    y1 = x01 + v*(x11-x01)
    return (y0+w*(y1-y0))*1.4


def exact(a, b):
    if isinstance(a, np.ndarray):
        assert a.dtype == b.dtype and a.shape == b.shape
        assert a.tobytes() == b.tobytes()
    elif isinstance(a, dict):
        assert a.keys() == b.keys()
        for key in a:
            exact(a[key], b[key])
    elif isinstance(a, (tuple, list)):
        assert len(a) == len(b)
        for left, right in zip(a, b):
            exact(left, right)
    else:
        assert a == b


@pytest.mark.parametrize('seed', [7, 991, 60613])
@pytest.mark.parametrize('dtype', [np.float32, np.float64])
def test_noise_sample_fbm_and_ridged_keep_every_bit(seed, dtype):
    noise = Noise3D(seed)
    xyz = Grid(96, 48, 6100.).xyz.astype(dtype)[::2, ::3]
    saved = xyz.copy()
    for octaves, frequency, gain, offset in ((0, 2., .5, 0.),
            (3, 5., .5, -41.), (6, 2., .65, 4096.25)):
        total = np.zeros(xyz.shape[:-1])
        ridge = np.zeros_like(total)
        amp, f, norm = 1., frequency, 0.
        for octave in range(octaves):
            p = xyz*f+(offset+octave*17.31)
            total += amp*old_sample(noise, p[..., 0], p[..., 1], p[..., 2])
            p = xyz*f+(offset+octave*23.77)
            n = 1.-np.abs(old_sample(noise, p[..., 0], p[..., 1], p[..., 2]))
            ridge += amp*(n*n)
            norm += amp
            amp *= gain
            f *= 2.
        exact(noise.fbm(xyz, octaves, frequency, 2., gain, offset),
              total/max(norm, 1e-9))
        exact(noise.ridged(xyz, octaves, frequency, 2., gain, offset),
              ridge/max(norm, 1e-9)*2.-1.)
    exact(xyz, saved)


@pytest.mark.parametrize('dtype', [np.float32, np.float64])
def test_a_large_noise_sample_solved_in_pieces_keeps_every_bit(dtype):
    # A grid this size is cut into pieces solved side by side; one run at a
    # time (a Low memory build) solves it whole. Both are the original's.
    from world import sphere
    noise = Noise3D(60613)
    xyz = Grid(720, 400, 6100.).xyz.astype(dtype)
    assert xyz[..., 0].size >= 2 * sphere.NOISE_CHUNK
    p = xyz*37.5-1024.75
    reference = old_sample(noise, p[..., 0], p[..., 1], p[..., 2])
    exact(noise.sample(p[..., 0], p[..., 1], p[..., 2]), reference)
    with worker_limit(1):
        exact(noise.sample(p[..., 0], p[..., 1], p[..., 2]), reference)


class UnsharedClimate(Climate):
    """Exercise unchanged direct-call calculations for every sample."""
    def base_temperature(self, decl, phase=0., **_kwargs):
        return super().base_temperature(decl, phase)

    def pressure_field(self, temp, decl, *, _sea_decl=None, _parts=None, **_kwargs):
        # The sea's lagged sun is the sample's own input, not a shared plane,
        # and the heat lows it reports are the sample's own output.
        return super().pressure_field(temp, decl, _sea_decl=_sea_decl, _parts=_parts)

    def winds(self, pressure, *, carrier=False, friction=None, **_kwargs):
        # Which wind is asked for is the sample's own input: the carrier,
        # and the one surface's friction the coast-free divergence holds the
        # planet to (``Climate._free_divergence``, epoch 247).
        return super().winds(pressure, carrier=carrier, friction=friction)

    def precipitation(self, u, v, temp, sst, *, sst_anomaly=None, _wander=None,
                      sunlight=None, pressure=None, decl=0.0, heat_low=None, **_kwargs):
        # The sample's pressure, whose highs sink, its dry heat lows and its
        # sun are its own inputs.
        return super().precipitation(u, v, temp, sst, sst_anomaly=sst_anomaly,
                                     _wander=_wander, sunlight=sunlight,
                                     pressure=pressure, decl=decl, heat_low=heat_low)


@pytest.mark.parametrize('terrain,samples,rotation,day', [
    ('mixed', 4, 'prograde', 26.), ('ocean', 12, 'retrograde', 90.),
    ('land', 8, 'prograde', 760.), ('ridge', 12, 'prograde', 8.)])
def test_shared_constants_match_direct_calls_and_refresh_on_next_run(
        terrain, samples, rotation, day):
    grid = Grid(64, 32, 6100.)
    elevation = Noise3D(60613).fbm(grid.xyz, 4)*4000.
    if terrain == 'ridge':
        from world.reference_worlds import two_sided_ridge
        elevation = two_sided_ridge(64, 32).fields['elevation']
    elif terrain == 'land':
        elevation = np.abs(elevation)+100.
    elif terrain == 'ocean':
        elevation = -np.abs(elevation)-100.
    cfg = replace(CONFIG, width=64, height=32, seed=60613,
                  moisture_iterations=5, current_iterations=8,
                  sst_advect_iterations=5, climate_samples_per_year=samples,
                  rotation_direction=rotation, day_length_hours=day)
    shared = Climate(grid, cfg, elevation, elevation > 0)
    direct = UnsharedClimate(grid, cfg, elevation, elevation > 0)
    for gain in (cfg.continentality_gain, cfg.continentality_gain+.4):
        shared.cfg = direct.cfg = replace(cfg, continentality_gain=gain)
        with worker_limit(1):
            shared.run()
            direct.run()
        for key, value in vars(shared).items():
            if isinstance(value, (np.ndarray, dict, list, tuple, float, str, int)):
                exact(value, vars(direct)[key])
        # The borrowed forcing planes must expire with the run; direct
        # methods remain fresh readers of changed configuration.
        assert not any(name in vars(shared) for name in
                       ('_damping', '_land_pull', '_thermal_weight',
                        '_constants', '_terrain_gradient'))
