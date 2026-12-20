import numpy as np
import pytest
from world.sphere import Grid
from world.moisture_transport import projected_sampler, exchange_mix, _reduced_geometry


@pytest.mark.parametrize('shape', [(1, 1), (1, 2), (18, 36), (19, 37)])
def test_positive_conservative_and_source_linear(shape):
    h, w = shape
    g = Grid(w, h, 6100)
    rng = np.random.default_rng(55)
    sources = [rng.random(shape) for _ in range(3)]
    u, v = rng.normal(0, 30, (2, h, w))
    for op in (projected_sampler(g, u, v, 30000),
               lambda f: exchange_mix(g, f, .45, (8, 4, 2, 1))):
        outputs = [op(f) for f in sources]
        for before, after in zip(sources, outputs):
            assert after.min() >= 0
            assert np.sum(after*g.cell_area_km2) == pytest.approx(
                np.sum(before*g.cell_area_km2), rel=2e-14)
        np.testing.assert_allclose(op(sum(sources)), sum(outputs), rtol=2e-14, atol=2e-14)


def test_equatorial_translation_and_local_deposition():
    g = Grid(8, 18, 6100)
    q = np.zeros((18, 8)); q[9, 7] = 1
    u = g.dlon_km*1000/30000*.5
    result = projected_sampler(g, u, np.zeros_like(q), 30000)(q)
    expected = np.zeros_like(q); expected[9, 7] = .5; expected[9, 0] = .5
    np.testing.assert_allclose(result, expected)
    np.testing.assert_allclose(projected_sampler(g, u*0, u*0, 30000)(q), q)


def test_symmetric_mixing_preserves_constant_and_locality():
    g = Grid(36, 18, 6100)
    np.testing.assert_allclose(exchange_mix(g, np.ones((18,36)), .55), 1)
    q = np.zeros((18,36)); q[0,0] = 1
    result = exchange_mix(g,q,1,isotropic=False)
    assert set(map(tuple,np.argwhere(result))) == {(0,0),(0,1),(0,35),(1,0)}
    assert result.max() <= 1
    # Isotropic (GR3): the links' rows only, spread along them, nothing lost.
    spread = exchange_mix(g,q,1)
    assert set(np.argwhere(spread)[:, 0]) == {0, 1}
    assert spread.min() >= 0 and spread.max() <= 1
    assert np.sum(spread*g.cell_area_km2) == pytest.approx(np.sum(q*g.cell_area_km2), rel=1e-14)
    assert spread[1].sum() == pytest.approx(result[1].sum(), rel=1e-13)


def test_persistent_convergence_cannot_compress_a_uniform_carrier():
    g = Grid(36, 18, 6100)
    u = -20*np.sin(g.lon2d)/np.cos(g.lat2d)
    v = np.zeros_like(u)
    apply = projected_sampler(g, u, v, 30000)
    q = np.ones_like(u)
    for _ in range(40):
        q = apply(q)
    np.testing.assert_allclose(q, 1, rtol=2e-14, atol=2e-14)
    assert apply.diagnostics['maximum_transport_carrier_divergence_fraction'] < 1e-12


def test_zero_flow_averages_only_declared_polar_groups():
    g = Grid(36, 18, 6100)
    cells, area, *_ = _reduced_geometry(g)
    q = np.arange(18*36).reshape(18,36).astype(float)
    result = projected_sampler(g, q*0, q*0, 30000)(q)
    expected = np.bincount(cells.ravel(), weights=(q*g.cell_area_km2).ravel())/area
    np.testing.assert_allclose(result, expected[cells])
    np.testing.assert_allclose(result[4:14], q[4:14], rtol=2e-15, atol=1e-13)
    assert result.min() >= q.min() and result.max() <= q.max()
    assert np.sum(result*g.cell_area_km2) == pytest.approx(np.sum(q*g.cell_area_km2), rel=2e-14)


def test_high_courant_uses_actual_substeps_and_preserves_bounds():
    g = Grid(36,18,6100)
    u = np.full((18,36), 200.)
    q = np.zeros_like(u); q[9,3] = 1
    apply = projected_sampler(g, u, u*0, 30000)
    assert apply.diagnostics['cfl_substeps'] > 1
    assert apply.diagnostics['cfl_substeps'] == int(np.ceil(
        apply.diagnostics['maximum_transport_outgoing_courant']))
    result = apply(q)
    assert result.min() >= 0 and result.max() <= 1
    assert np.sum(result*g.cell_area_km2) == pytest.approx(np.sum(q*g.cell_area_km2), rel=2e-14)


def test_single_cell_no_face_transport_is_identity():
    g = Grid(1, 1, 6100)
    apply = projected_sampler(g, np.array([[90.]]), np.array([[40.]]), 30000)
    np.testing.assert_array_equal(apply(np.array([[.75]])), [[.75]])
    assert apply.diagnostics["cfl_substeps"] == 1


@pytest.mark.parametrize('direction', [1, -1])
def test_registered_rain_shadow_follows_wind_and_ridge_causally(direction):
    from dataclasses import replace
    from world.climate import Climate
    from world.config import CONFIG
    from world.reference_worlds import rain_shadow_transect

    reference = rain_shadow_transect()
    ridge = reference.fields['elevation']
    ocean = reference.fields['moisture_source'] > .75
    h, w = ridge.shape
    grid = Grid(w, h, CONFIG.radius_km)
    # The ridge's lift alone: no recycling, no wander, and no convection,
    # which reads high ground's warmth against the air above it and this
    # transect holds one temperature at every height.
    cfg = replace(CONFIG, width=w, height=h, moisture_iterations=260,
                  storm_wander_ms=0, land_recycle=0, convective_gain=0)
    rows = abs(grid.lat2d_deg[:, 0]) <= 30
    middle = w//2
    band = int(reference.tolerances['transect_band_cells'])
    west, east = slice(middle-band-1, middle-1), slice(middle+2, middle+band+2)
    results = []
    for elevation in (ridge, np.zeros_like(ridge)):
        climate = Climate(grid, cfg, elevation, ~ocean)
        rain = climate.precipitation(np.full((h, w), 8.*direction),
                                     np.zeros((h, w)), np.full((h, w), 20.),
                                     np.where(ocean, 20., 0.), _wander=[])
        means = [float(np.average(rain[rows, sl],
                                  weights=grid.cell_area_km2[rows, sl]))
                 for sl in (west, east)]
        results.append(means if direction==1 else means[::-1])
    windward, leeward = results[0]
    flat_windward, flat_leeward = results[1]
    assert windward > leeward
    assert windward > flat_windward
    assert leeward < flat_leeward


def test_discarded_flow_and_exchange_release_their_planes_without_a_gc_pass():
    """A native season packs six carriers. Their double edges and mixing
    planes must go away immediately, even if cyclic GC has not run."""
    import gc
    import sys
    import weakref
    from world.moisture_transport import weighted_exchange

    if sys.implementation.name != "cpython":
        pytest.skip("immediate release relies on reference counting")
    g = Grid(64, 32, 6100)
    u, v = np.random.default_rng(25).normal(size=(2, g.h, g.w))
    flow = projected_sampler(g, u, v, 30000.)
    mix = weighted_exchange(g, .45, (8, 4, 2, 1), np.ones_like(u))
    edges = weakref.ref(flow.flow["volume"])
    weights = weakref.ref(mix.mixing[0][0][1])
    enabled = gc.isenabled()
    gc.disable()
    try:
        del flow, mix
        assert edges() is None
        assert weights() is None
    finally:
        if enabled:
            gc.enable()
