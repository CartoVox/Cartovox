"""Only the carrier is restricted. Rain and saved sources follow the relief."""
from dataclasses import replace

import numpy as np
import pytest

from world import moisture_scale
from world.climate import Climate
from world.config import CONFIG
from world.sphere import Grid


def test_quick_is_native_and_full_uses_quick():
    assert moisture_scale.transport_scale(Grid(720, 360, 6371.)) is None
    scale = moisture_scale.transport_scale(Grid(1440, 720, 6371.))
    assert scale.size == (720, 360)


def test_longitude_wraps_but_the_poles_do_not():
    grid = Grid(96, 48, 6371.)
    scale = moisture_scale.MoistureScale(grid, 48, 24)
    pulse = np.zeros((24, 48))
    pulse[0, 0] = 1.
    out = scale.restore(pulse)
    assert out[0, -1] > 0
    assert not np.any(out[-1])
    np.testing.assert_allclose(np.sum(out * grid.cell_area_km2),
                               scale.domain.cell_area_km2[0, 0])
    np.testing.assert_allclose(scale.reduce(np.ones_like(out)), 1.)


@pytest.mark.parametrize("east", [-1, 1])
def test_a_narrow_ridge_rains_on_the_upwind_face_and_accounts_for_every_source(monkeypatch, east):
    monkeypatch.setattr(moisture_scale, "MAX_COLUMNS", 60)
    monkeypatch.setattr(moisture_scale, "MAX_ROWS", 30)
    grid = Grid(240, 120, CONFIG.radius_km)
    cfg = replace(CONFIG, width=240, height=120, moisture_iterations=24,
                  storm_wander_ms=0.)
    elevation = np.full((120, 240), -100.)
    elevation[:, 106:135] = 100.
    elevation[:, 120] = 4500.
    model = Climate(grid, cfg, elevation, elevation > 0.)
    water = np.where(model.land, 0., 23.)
    rain = model.precipitation(np.full_like(water, east*12.), np.zeros_like(water),
                               np.full_like(water, 20.), water)
    diag = model._last_moisture_diagnostic
    assert diag["transport_execution"][0]["native_cell_count"] == 60 * 30
    assert rain.shape == water.shape
    assert rain[30:40, 120-east].mean() > rain[30:40, 120+east].mean()
    np.testing.assert_allclose(sum(diag["source_precip_raw"].values()), rain)
    assert not np.any(diag["evaporation_raw"][model.land])
    assert not np.any(diag["evapotranspiration_raw"][~model.land])
    for plane, key in [(rain, "precipitation"), (diag["evaporation_raw"], "ocean_evaporation"),
                       (diag["evapotranspiration_raw"], "recycled_evapotranspiration")]:
        assert model._area_total(plane) == pytest.approx(diag["budget"][key], rel=1e-9)
    assert all(a.shape == rain.shape for a in model._last_moisture_state["tracers"].values())
