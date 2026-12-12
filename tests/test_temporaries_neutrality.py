"""The scratch-buffer forms of the hot loops are bit for bit the expressions.

These routines were rewritten to stop making a fresh array for every
intermediate, because on Windows each of those is a page-faulted allocation
and the climate makes hundreds of thousands of them.  Nothing about the
arithmetic was allowed to change: same operands, same order, same rounding.
Each test recomputes the original expression and demands equality, not
closeness.
"""

from __future__ import annotations

import dataclasses

import numpy as np

from world.atlas import _box
from world.climate import Climate
from world.config import CONFIG
from world.sphere import SMOOTH_PASS_VARIANCE, Grid


def _grid():
    return Grid(96, 48, 6371.0)


def _field(seed=7, shape=(48, 96)):
    rng = np.random.default_rng(seed)
    return rng.random(shape) * 300.0 - 100.0


def test_roll_into_matches_numpy_roll_and_the_pole_reflection():
    g = _grid()
    f = _field()
    for n in (1, -1, 3, -7, 0, 96, 200, -96):
        assert np.array_equal(g.roll_x_into(f, n, np.empty_like(f)),
                              np.roll(f, n, axis=1)), n
    for n in (1, -1, 3, -5, 0):
        assert np.array_equal(g.roll_y_into(f, n, np.empty_like(f)),
                              g.roll_y(f, n)), n


def _smooth_reference(g, field, passes, weight):
    out = field.astype(np.float64, copy=True)
    for _ in range(passes):
        nb = g.neighbors8(out)
        avg = (nb[0] + nb[2] + nb[4] + nb[6]) * 0.175 + (
            nb[1] + nb[3] + nb[5] + nb[7]) * 0.075
        out = out * (1.0 - weight) + avg * weight
    return out


def test_smooth_is_bit_identical_to_its_expression_form():
    # GR3 (epoch 228): smooth is the stencil's passes, then each row spread
    # east-west by what they leave short in km. The stencil (isotropic=False)
    # is the expression form bit for bit, and the default is that same
    # stencil followed by Grid.isotropic, bit for bit.
    g = _grid()
    f = _field()
    for passes, weight in ((1, 0.5), (3, 0.4), (10, 0.5), (6, 0.55), (2, 0.1)):
        stencil = _smooth_reference(g, f, passes, weight)
        assert np.array_equal(g.smooth(f, passes, weight, isotropic=False), stencil)
        assert np.array_equal(g.smooth(f, passes, weight),
                              g.isotropic(stencil, SMOOTH_PASS_VARIANCE * weight * passes))
    mask = f > 0
    assert np.array_equal(g.smooth(mask, 5, 0.45, isotropic=False),
                          _smooth_reference(g, mask, 5, 0.45))
    assert np.array_equal(g.smooth(mask, 5, 0.45),
                          g.isotropic(_smooth_reference(g, mask, 5, 0.45),
                                      SMOOTH_PASS_VARIANCE * 0.45 * 5))
    assert np.array_equal(g.smooth(f, 0, 0.5), f)
    assert g.smooth(f, 2, 0.5) is not f


def _eddy_reference(g, field, strength, length_km):
    cell_km = np.pi * g.radius_km / g.h
    k = max(1, int(round(length_km / cell_km)))
    out = field
    offs = [o for o in (k, max(1, k // 2), max(1, k // 4), max(1, k // 8))]
    s = 1.0 - (1.0 - strength) ** (1.0 / len(offs))
    for o in offs:
        wide = (g.roll_x(out, o) + g.roll_x(out, -o)
                + g.roll_y(out, o) + g.roll_y(out, -o)) * 0.25
        out = out * (1.0 - s) + wide * s
    return out


def _climate():
    g = _grid()
    cfg = dataclasses.replace(CONFIG, width=96, height=48, seed=3)
    elev = _field(2) * 10.0
    return g, Climate(g, cfg, elev, elev > 0)


def test_eddy_mixing_is_bit_identical_and_leaves_its_input_alone():
    g, clim = _climate()
    f = _field()
    copy = f.copy()
    for strength, km in ((0.3, 800.0), (0.6, 2500.0), (0.1, 100.0)):
        assert np.array_equal(clim._eddy_mix(f, strength, km),
                              _eddy_reference(g, f, strength, km))
    assert np.array_equal(f, copy)
    # A tracer that is not float64 takes the expression path unchanged.
    f32 = f.astype(np.float32)
    assert np.array_equal(clim._eddy_mix(f32, 0.3, 800.0),
                          _eddy_reference(g, f32, 0.3, 800.0))


def test_advection_sampling_is_bit_identical_to_the_gather_expression():
    _g, clim = _climate()
    rng = np.random.default_rng(11)
    u = rng.random((48, 96)) * 20 - 10
    v = rng.random((48, 96)) * 20 - 10
    sample = clim._advection_sampler(u, v, 3.0e4)
    env = dict(zip(sample.__code__.co_freevars,
                   (cell.cell_contents for cell in sample.__closure__)))
    f = _field(4)
    flat = np.ascontiguousarray(f).reshape(-1)
    reference = (flat[env["i00"]] * env["gx"] * env["gy"]
                 + flat[env["i01"]] * env["fx"] * env["gy"]
                 + flat[env["i10"]] * env["gx"] * env["fy"]
                 + flat[env["i11"]] * env["fx"] * env["fy"])
    assert np.array_equal(sample(f), reference)
    flat32 = np.ascontiguousarray(f.astype(np.float32)).reshape(-1)
    reference32 = (flat32[env["i00"]] * env["gx"] * env["gy"]
                   + flat32[env["i01"]] * env["fx"] * env["gy"]
                   + flat32[env["i10"]] * env["gx"] * env["fy"]
                   + flat32[env["i11"]] * env["fx"] * env["fy"])
    assert np.array_equal(sample(f.astype(np.float32)), reference32)


def _box_reference(a, k):
    out = np.asarray(a, np.float32)
    win = 2 * k + 1
    for _ in range(2):
        for axis in (0, 1):
            n = out.shape[axis]
            shape = ((n + 2 * k + 1, out.shape[1]) if axis == 0
                     else (out.shape[0], n + 2 * k + 1))
            c = np.empty(shape, np.float32)
            if axis == 0:
                c[0] = 0.0
                c[1:k + 1] = out[0]
                c[k + 1:k + 1 + n] = out
                c[k + 1 + n:] = out[-1]
            else:
                c[:, 0] = 0.0
                c[:, 1:k + 1] = out[:, :1]
                c[:, k + 1:k + 1 + n] = out
                c[:, k + 1 + n:] = out[:, -1:]
            np.cumsum(c, axis=axis, out=c)
            out = c[win:] - c[:-win] if axis == 0 else c[:, win:] - c[:, :-win]
            out /= win
    return out


def test_box_blur_is_bit_identical_and_leaves_its_input_alone():
    rng = np.random.default_rng(9)
    mask = (rng.random((130, 210)) > 0.6).astype(np.float32)
    field = rng.random((64, 300)).astype(np.float32)
    keep = field.copy()
    for k in (1, 3, 7, 15, 40):
        assert np.array_equal(_box(mask, k), _box_reference(mask, k)), k
        assert np.array_equal(_box(field, k), _box_reference(field, k)), k
    assert np.array_equal(field, keep)
