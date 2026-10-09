"""Wind response and heat transport must survive production solver counts."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.climate import Climate
from world.config import CONFIG
from world.sphere import Grid
from world.reference_worlds import wind_driven_basin


def make_climate(width=144, height=72, *, terrain="basin", **overrides):
    grid = Grid(width, height, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    if terrain == "basin":
        land = wind_driven_basin(width, height).fields["land"]
    elif terrain == "channel":
        land = ~((lat < -45) & (lat > -65))
    else:
        land = np.full((height, width), terrain == "land", dtype=bool)
    cfg = replace(CONFIG, width=width, height=height, **overrides)
    return Climate(grid, cfg, np.where(land, 500., -3000.), land)


@pytest.mark.parametrize("shape", [(64, 32), (65, 33), (144, 72)])
def test_production_sweeps_do_not_amplify_coastline_checkerboards(shape):
    c = make_climate(*shape)
    u = 8 * np.sin((c.g.lat2d_deg - 30) * np.pi / 40)
    cu, cv = c.ocean_currents(u, np.zeros_like(u))
    # The former 1.20 Jacobi update reached ~1e123 with only 900 sweeps,
    # then normalised that noise into seemingly ordinary current speeds.
    assert np.isfinite(c.stream_function).all()
    assert abs(c.stream_function).max() < 1e5
    assert np.isfinite(cu).all() and np.isfinite(cv).all()
    assert not cu[c.land].any() and not cv[c.land].any()
    assert np.max(np.hypot(cu, cv)) < 3.0


@pytest.mark.parametrize("shape", [(144, 72), (288, 144)])
def test_subtropical_basin_closes_gyre_and_carries_heat(shape):
    c = make_climate(*shape)
    reference = wind_driven_basin(*shape)
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    u, v = reference.fields["wind_u"], reference.fields["wind_v"]
    cu, cv = c.ocean_currents(u, v)
    west = (lon < -40) & (lon > -65) & (lat > 20) & (lat < 40)
    east = (lon > 40) & (lon < 65) & (lat > 20) & (lat < 40)
    north = (abs(lon) < 40) & (lat > 40) & (lat < 48)
    south = (abs(lon) < 40) & (lat < 20) & (lat > 12)
    # A clockwise northern subtropical gyre needs a meridional return on
    # BOTH sides; copying the local (purely zonal) winds cannot pass this.
    assert cv[west].mean() > 0.05
    assert cv[east].mean() < -0.05
    assert cu[north].mean() > 0.1
    assert cu[south].mean() < -0.1
    a = c.current_sst_anomaly(cu, cv, reference.fields["reference_sst"])
    assert a[west].mean() > 0.2
    assert a[east].mean() < -0.2
    reverse_u, reverse_v = c.ocean_currents(-u, -v)
    np.testing.assert_allclose(reverse_u, -cu, atol=1e-12)
    np.testing.assert_allclose(reverse_v, -cv, atol=1e-12)


@pytest.mark.parametrize("terrain", ["ocean", "channel"])
def test_unobstructed_zonal_wind_drives_continuous_current(terrain):
    c = make_climate(terrain=terrain)
    u = np.full(c.land.shape, 8.)
    cu, cv = c.ocean_currents(u, np.zeros_like(u))
    assert np.min(cu[c.ocean]) > 0.0
    np.testing.assert_allclose(cv, 0., atol=1e-12)
    np.testing.assert_allclose(cu, cu[:, :1] * np.ones_like(cu), atol=1e-12)


def test_maximum_saved_iteration_count_remains_finite():
    c = make_climate(64, 32, current_iterations=8000)
    u = 8 * np.sin(c.g.lat2d)
    cu, cv = c.ocean_currents(u, np.zeros_like(u))
    assert abs(c.stream_function).max() < 1e5
    assert np.isfinite(cu).all() and np.isfinite(cv).all()


@pytest.mark.parametrize("terrain", ["basin", "ocean", "land"])
def test_calm_wind_produces_no_current_or_sst_signal(terrain):
    c = make_climate(terrain=terrain)
    zero = np.zeros(c.land.shape)
    cu, cv = c.ocean_currents(zero, zero)
    assert not cu.any() and not cv.any()
    # Existing longitudinal ice/reference structure is not caused by currents.
    ref = 28 - abs(c.g.lat2d_deg) * .4 + 3 * np.sin(c.g.lon2d)
    np.testing.assert_allclose(c.current_sst_anomaly(cu, cv, ref), 0., atol=1e-12)


def test_zonal_transport_does_not_invent_sst_bands_at_coastlines():
    c = make_climate()
    ref = 28 - abs(c.g.lat2d_deg) * .4
    u = np.where(c.ocean, 0.3, 0.)
    a = c.current_sst_anomaly(u, np.zeros_like(u), ref)
    np.testing.assert_allclose(a, 0., atol=1e-12)
    # Only land temperatures change: interpolation must use wet weights.
    ref[c.land] = 500.0
    np.testing.assert_allclose(c.current_sst_anomaly(u, np.zeros_like(u), ref),
                               0., atol=1e-12)


def test_sst_mixing_cannot_carry_heat_through_a_one_cell_land_barrier():
    c = make_climate(64, 32)
    rows, cols = np.indices(c.land.shape)
    left = (cols >= 10) & (cols < 20) & (rows > 10) & (rows < 23)
    right = (cols >= 21) & (cols < 31) & (rows > 10) & (rows < 23)
    c.land = ~(left | right)
    c.ocean = ~c.land
    zero = np.zeros(c.land.shape)
    a = c.current_sst_anomaly(zero, np.where(left, .4, 0.),
                              28 - abs(c.g.lat2d_deg) * .4)
    # The quiet basin can receive a uniform zonal-mean correction, but no
    # temperature plume from the basin across its one-cell wall.
    np.testing.assert_allclose(np.ptp(a[11:23, 21:31], axis=1), 0., atol=1e-12)


@pytest.mark.parametrize("gain", [0., .05, 6.])
def test_sst_cap_preserves_ocean_zonal_mean_and_small_signals(gain):
    c = make_climate(current_sst_gain=gain)
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    u = np.zeros_like(lat)
    v = np.where(c.ocean, 0.4 * np.sin(c.g.lon2d) + .1, 0.)
    ref = 28 - abs(lat) * .4
    a = c.current_sst_anomaly(u, v, ref)
    assert abs(a).max() <= gain + 1e-12
    assert not a[c.land].any()
    np.testing.assert_allclose(a.sum(axis=1), 0., atol=1e-10)
    tiny = c.current_sst_anomaly(u, v * 1e-5, ref)
    assert abs(tiny).max() < 1e-3  # No percentile stretching to the chosen cap.
    if gain:
        assert abs(a).max() > min(gain * .5, .1)


def test_disabled_sst_transport_does_not_relabel_reference_ice_as_advection():
    c = make_climate(sst_advect_iterations=0)
    ref = 20 + np.sin(c.g.lon2d)
    assert not c.current_sst_anomaly(ref, ref, ref).any()


def test_current_renderer_uses_map_coordinates_and_stops_at_land(monkeypatch):
    from world import render
    c = make_climate(64, 32)
    current = SimpleNamespace(current_u=np.ones(c.land.shape),
                              current_v=np.ones(c.land.shape),
                              sst_anomaly=np.zeros(c.land.shape))
    captured = {}
    class Axes:
        def pcolormesh(self, *args, **kwargs):
            return None

        def streamplot(self, x, y, u, v, **kwargs):
            captured.update(x=x, y=y, u=u, v=v)

    monkeypatch.setattr(render, "_base_fig", lambda grid: (None, Axes()))
    monkeypatch.setattr(render, "_coast", lambda *args, **kwargs: None)
    monkeypatch.setattr(render, "_finish", lambda *args, **kwargs: None)
    render.render_currents(c.g, c.land, current, "unused.png")
    assert np.all(np.diff(captured["y"]) > 0)
    np.testing.assert_array_equal(np.ma.getmaskarray(captured["u"]), c.land[::-1])
    np.testing.assert_array_equal(np.ma.getmaskarray(captured["v"]), c.land[::-1])
    wet = c.ocean[::-1]
    np.testing.assert_allclose(captured["v"][wet], 1.)  # Still northward.
    np.testing.assert_allclose(captured["u"][wet] / captured["v"][wet],
                               (1 / np.cos(c.g.lat2d[::-1]))[wet])


def test_the_solve_reports_how_far_from_solved_it_stopped_and_more_sweeps_lower_it():
    from world.health import _Report, _current_solver_check
    reports = {}
    for sweeps in (100, 900):
        c = make_climate(144, 72, current_iterations=sweeps)
        u = 8 * np.sin((c.g.lat2d_deg - 30) * np.pi / 40)
        c.ocean_currents(u, np.zeros_like(u))
        reports[sweeps] = c.current_solver
    assert reports[900]["iterations"] == 900 and reports[900]["method"].startswith("Jacobi")
    assert 0 < reports[900]["relative_residual"] < reports[100]["relative_residual"]
    assert 0 < reports[900]["last_step_relative_change"] < reports[100]["last_step_relative_change"]
    report = _Report("test")
    _current_solver_check(report, reports[900])
    check = report.checks[0]
    assert check["id"] == "climate.current_solver" and check["status"] == "info" and check["score_effect"] == 0
    assert "after 900 sweeps" in check["message"]
    _current_solver_check(report, None)
    assert len(report.checks) == 1


def test_current_amplitude_is_relative_and_exported_with_its_normalization_basis():
    from world.scientific_export import build_data_dictionary
    c = make_climate(64, 32, current_iterations=40)
    u = 8 * np.sin(c.g.lat2d)
    cu, cv = c.ocean_currents(u, np.zeros_like(u))
    doubled_u, doubled_v = c.ocean_currents(2*u, np.zeros_like(u))
    np.testing.assert_allclose(doubled_u, cu, atol=1e-12)
    np.testing.assert_allclose(doubled_v, cv, atol=1e-12)
    dictionary = build_data_dictionary({'current_u': cu, 'current_v': cv}, radius_km=6100)
    for name in ('current_u', 'current_v'):
        assert dictionary['fields'][name]['units'] == 'relative vector'
        assert '98th-percentile' in dictionary['fields'][name]['basis']
        assert 'not calibrated' in dictionary['fields'][name]['basis']
    assert c.current_solver['vector_units'] == 'relative vector'
