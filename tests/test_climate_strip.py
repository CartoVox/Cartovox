"""Sculpt's reduced air domain keeps the planet's metric and the saved inflow."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world import climate_strip, grid_kernel, local_climate
from world.climate import Climate
from world.climate_window import ClimateWindow
from world.config import CONFIG
from world.generation_performance import worker_limit
from world.sphere import Grid


def _island():
    cfg = replace(CONFIG, width=240, height=120, climate_samples_per_year=4,
                  moisture_iterations=36, current_iterations=12)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    land = (np.abs(grid.lon2d_deg) > 161) & (np.abs(grid.lat2d_deg + 24) < 16)
    return grid, cfg, np.where(land, 500., -1800.), land


@pytest.mark.parametrize("native", [True, False])
def test_wind_crosses_the_dateline_in_world_kilometres(native):
    grid, cfg, z, land = _island()
    air = Climate(grid, cfg, z, land)
    crop, inner = climate_strip.strip_around(grid, cfg, air, ClimateWindow((60, 88), (231, 249)))
    local = climate_strip._StripClimate(crop, cfg, z, land, air)
    rows = slice(*inner.rows)
    cols = slice(*inner.cols)
    rng = np.random.default_rng(86)
    field = rng.normal(size=z.shape)
    heading = rng.uniform(-np.pi, np.pi, z.shape)
    with grid_kernel.numpy_only() if not native else worker_limit(1):
        for distance in (150., 1200., 1500.):
            args = (field, np.cos(heading), np.sin(heading))
            whole = air._along_wind(*args, distance)
            strip = local._along_wind(*(crop.cut(a) for a in args), distance)
            np.testing.assert_allclose(strip[rows, cols], crop.cut(whole)[rows, cols],
                                       atol=1e-11, rtol=0.)


def test_barrier_lookahead_agrees_with_its_eight_samples_on_the_strip(monkeypatch):
    grid, cfg, z, land = _island()
    air = Climate(grid, cfg, z, land)
    crop, _ = climate_strip.strip_around(grid, cfg, air, ClimateWindow((60, 88), (231, 249)))
    rng = np.random.default_rng(404)
    z[land] = rng.uniform(0., 3500., land.sum())
    local = climate_strip._StripClimate(crop, cfg, z, land, air)
    inputs = [rng.normal(size=local.elev.shape) for _ in range(4)]
    actual = local._mountain_blocking(*inputs)
    monkeypatch.setattr(grid_kernel, "blocking", lambda *args: None)
    reference = local._mountain_blocking(*inputs)
    np.testing.assert_allclose(actual, reference, atol=1e-12, rtol=1e-12)


def test_polar_wide_fixed_sun_and_missing_distance_keep_global_drivers():
    g, cfg, z, _ = _island()
    saved = SimpleNamespace(dist_to_sea=z)
    for w in (ClimateWindow((0, 18), (1, 6)), ClimateWindow((50, 60), (1, 180))):
        assert climate_strip.strip_around(g, cfg, saved, w) is None
    # A window wider than a third of the planet but below two thirds keeps
    # the strip; closing it would move the zonal mean too far from the world.
    medium = climate_strip.strip_around(g, cfg, saved, ClimateWindow((50, 60), (1, 120)))
    assert medium is not None and medium[0].grid.w < g.w
    # Never narrower than 40 degrees each side of the window, however few
    # columns a range is seen over there.
    w = ClimateWindow((50, 60), (1, 6))
    narrow, inner = climate_strip.strip_around(g, cfg, saved, w)
    assert inner.cols[0] >= g.w // 9 and narrow.grid.w - inner.cols[1] >= g.w // 9
    # Nor wider than 60 near the pole, where the most poleward row alone
    # sees a range over that many columns.
    polar, inner = climate_strip.strip_around(g, cfg, saved, ClimateWindow((6, 16), (1, 6)))
    reach = 1500. / g.dlon_km[6, 0]
    assert inner.cols[0] == g.w // 6 < reach < polar.grid.w - 5
    assert climate_strip.strip_around(g, cfg, SimpleNamespace(), w) is None
    assert climate_strip.strip_around(g, replace(cfg, illumination_mode="fixed"), saved, w) is None


def test_a_moved_coast_is_read_on_the_strip_with_its_own_sea(monkeypatch):
    grid, cfg, z, land = _island()
    footprint = (np.abs(grid.lon2d_deg) > 167) & (np.abs(grid.lat2d_deg + 24) < 11)
    # A bay two cells wide opened into the island's middle.
    shore, ground = land.copy(), z.copy()
    shore[74:76, -2:] = False
    ground[74:76, -2:] = -40.
    with worker_limit(2):
        saved = Climate(grid, cfg, z, land).run()
        assert climate_strip.sea_distance(grid, saved, land, land.copy()) is saved.dist_to_sea
        moved = climate_strip.sea_distance(grid, saved, land, shore)
        assert (moved[74:76, -2:] < 1e-3).all() and moved[76, -1] < saved.dist_to_sea[76, -1]
        widths, original = [], Climate.run

        def measured(air, *args, **kwargs):
            widths.append((air.g.w, float(air.dist_to_sea.max())))
            return original(air, *args, **kwargs)

        monkeypatch.setattr(Climate, "run", measured)
        # The saved ground's air, started ahead, serves an edit that moves
        # the coast: two solves in all, both on the strip.
        ahead = local_climate.SavedSolve(grid, cfg, saved, z, land, footprint)
        out, record = local_climate.solve(grid, cfg, saved, z, ground, shore, footprint,
                                          old_land=land, ahead=ahead)
        assert [w for w, _ in widths] == [record["atmosphere_columns"]] * 2
        assert widths[0][1] != widths[1][1]
        # Summer by the new bay cools as the whole planet's own solve cools it.
        monkeypatch.setattr(climate_strip, "strip_around", lambda *args: None)
        whole, _ = local_climate.solve(grid, cfg, saved, z, ground, shore, footprint,
                                       old_land=land)
    changed = whole.temp_warmest != saved.temp_warmest
    assert changed.any()
    error = np.abs(out.temp_warmest - whole.temp_warmest)[changed].mean()
    assert error < 0.1 * np.abs(whole.temp_warmest - saved.temp_warmest)[changed].mean()


def test_local_edit_warms_both_grounds_and_holds_every_cell_outside(monkeypatch):
    grid, cfg, z, land = _island()
    with worker_limit(1):
        saved = Climate(grid, cfg, z, land).run()
        footprint = (np.abs(grid.lon2d_deg) > 167) & (np.abs(grid.lat2d_deg + 24) < 11)
        edited = z.copy()
        edited[76, -1] += 240.
        runs = []
        original = Climate.run

        def measured(air, *args, **kwargs):
            result = original(air, *args, **kwargs)
            assert all(s["moisture_solve"][0]["warm_start"] for s in result.seasons.values())
            runs.append(air.g.w)
            return result

        monkeypatch.setattr(Climate, "run", measured)
        out, record = local_climate.solve(grid, cfg, saved, z, edited, land, footprint)
        assert runs == [record["atmosphere_columns"]] * 2
        assert runs[0] < grid.w // 3
        assert out.temp_annual[76, -1] < saved.temp_annual[76, -1]
        assert record["max_rain_change_mm"] > 0
        for key in ("precip_annual", "temp_annual", "wind_u_annual", "wind_v_annual"):
            np.testing.assert_array_equal(getattr(saved, key)[~footprint], getattr(out, key)[~footprint])
        identical, _ = local_climate.solve(grid, cfg, saved, z, z.copy(), land, footprint)
        np.testing.assert_array_equal(saved.precip_annual, identical.precip_annual)


def test_ahead_shares_saved_air_and_soil_only_on_the_same_ground(monkeypatch):
    from world import soil_water
    grid, cfg, z, land = _island()
    footprint = (np.abs(grid.lon2d_deg) > 167) & (np.abs(grid.lat2d_deg + 24) < 11)
    edited = z.copy()
    edited[76, -1] += 240.
    with worker_limit(2):
        saved = Climate(grid, cfg, z, land).run()
        reference, _ = local_climate.solve(grid, cfg, saved, z, edited, land, footprint)
        original = soil_water.climate_evaporation
        calls = []

        def observe(*args, **kwargs):
            calls.append(args[3].copy())
            return original(*args, **kwargs)

        monkeypatch.setattr(soil_water, "climate_evaporation", observe)
        ahead = local_climate.SavedSolve(grid, cfg, saved, z, land, footprint)
        result, _ = local_climate.solve(grid, cfg, saved, z, edited, land, footprint, ahead=ahead)
        assert len(calls) == 1
        for key in ("precip_annual", "temp_annual", "wind_u_annual", "wind_v_annual"):
            np.testing.assert_array_equal(getattr(result, key), getattr(reference, key))
        # If the shore has changed, the early soil cannot feed the new air.
        calls.clear()
        old = land.copy()
        old[76, -1] = False
        ahead = local_climate.SavedSolve(grid, cfg, saved, z, old, footprint)
        ahead.result()
        local_climate.solve(grid, cfg, saved, z, edited, land, footprint, ahead=ahead)
        assert len(calls) == 2
        np.testing.assert_array_equal(calls[-1], land)


def test_readers_solve_the_same_air_as_the_build():
    """In processes of their own (world/publication_readers.py), a pair of
    solves gives the build's own, and a lane answers only for its pair."""
    from world import publication_readers
    from world.render_cache import app_revision
    grid, cfg, z, land = _island()
    footprint = (np.abs(grid.lon2d_deg) > 167) & (np.abs(grid.lat2d_deg + 24) < 11)
    edited = z.copy()
    edited[76, -1] += 240.
    shore = land.copy()
    shore[76, -1] = False
    readers = publication_readers.Readers(2, app_revision())
    try:
        with worker_limit(2):
            saved = Climate(grid, cfg, z, land).run()
            for old in (land, shore):
                reference, _ = local_climate.solve(grid, cfg, saved, z, edited, land, footprint,
                                                   old_land=old)
                ahead = local_climate.solve_saved_ahead(grid, cfg, saved, z, old, footprint, readers=readers)
                assert isinstance(ahead, local_climate.ReaderSolve)
                result, _ = local_climate.solve(grid, cfg, saved, z, edited, land, footprint,
                                                old_land=old, ahead=ahead)
                for key in ("precip_annual", "temp_annual", "wind_u_annual", "wind_v_annual"):
                    np.testing.assert_array_equal(getattr(result, key), getattr(reference, key))
                assert not ahead.answers(grid, cfg, saved, z, old, footprint)
            # A lost reader: the build solves the pair itself.
            ahead = local_climate.solve_saved_ahead(grid, cfg, saved, z, land, footprint, readers=readers)
            readers.close()
            result, _ = local_climate.solve(grid, cfg, saved, z, edited, land, footprint, ahead=ahead)
            assert np.isfinite(result.temp_annual).all()
    finally:
        readers.close()
