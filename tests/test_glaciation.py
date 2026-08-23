"""Regression tests for bounded palaeoglacial terrain history."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from world.config import CONFIG
from world.glaciation import Glaciation
from world.scientific_export import FIELD_METADATA
from world.sphere import Grid


def synthetic_glacial_world(width=120, height=60):
    grid = Grid(width, height, CONFIG.radius_km)
    land = grid.xyz[..., 0] > -0.72
    relief = (
        280.0 + 1550.0 * np.maximum(grid.xyz[..., 2], 0.0) ** 2
        + 180.0 * np.sin(grid.lon2d * 9.0) * np.cos(grid.lat2d * 5.0)
    )
    elevation = np.where(land, np.maximum(relief, 10.0), -3500.0)
    temp = 27.0 - 43.0 * np.abs(grid.lat2d_deg) / 90.0 \
        - 0.0048 * np.maximum(elevation, 0.0)
    climate = SimpleNamespace(
        temp_annual=temp,
        temp_warmest=temp + 11.0,
        precip_annual=650.0 + 650.0 * np.cos(grid.lat2d) ** 2,
        ice_fraction=np.clip((np.abs(grid.lat2d_deg) - 66.0) / 13.0, 0.0, 1.0),
    )
    tectonics = SimpleNamespace(
        craton_field=np.where(land, 1450.0 * np.maximum(grid.xyz[..., 0], 0.0), -1.0)
    )
    cfg = replace(CONFIG, width=width, height=height, seed=8317)
    return grid, cfg, elevation, land, climate, tectonics


def test_glacial_history_is_deterministic_bounded_and_causal():
    args = synthetic_glacial_world()
    first = Glaciation(*args).run()
    second = Glaciation(*args).run()
    grid, _, elevation, land, _, _ = args

    np.testing.assert_allclose(first.elevation, second.elevation)
    np.testing.assert_allclose(first.lake_potential, second.lake_potential)
    assert np.all((first.intensity >= 0.0) & (first.intensity <= 1.0))
    assert np.all((first.ice_flux >= 0.0) & (first.ice_flux <= 1.0))
    assert np.all(first.lake_density_per_10000_km2 >= 0.0)
    assert np.all(first.elevation[land] >= 1.0)
    np.testing.assert_allclose(first.elevation[~land], elevation[~land])

    formerly_cold = land & (np.abs(grid.lat2d_deg) > 55.0)
    tropics = land & (np.abs(grid.lat2d_deg) < 20.0)
    assert formerly_cold.any() and tropics.any()
    assert float(first.intensity[formerly_cold].mean()) > \
        float(first.intensity[tropics].mean()) + 0.20
    assert float(first.erosion_m.max()) > 20.0
    assert float(first.lake_density_per_10000_km2.max()) > 1.0
    assert first.summary["glaciated_land_share"] > 0.0
    assert first.summary["estimated_subgrid_lakes"] > 0


def test_glaciation_can_be_disabled_without_changing_terrain():
    grid, cfg, elevation, land, climate, tectonics = synthetic_glacial_world()
    cfg = replace(cfg, glaciation_enabled=False)
    result = Glaciation(
        grid, cfg, elevation, land, climate, tectonics).run()

    np.testing.assert_array_equal(result.elevation, elevation)
    assert not result.intensity.any()
    assert result.summary["enabled"] is False


def test_glacial_fields_are_allowlisted_for_scientific_export():
    expected = {
        "glacial_intensity", "glacial_maximum_ice_thickness_m",
        "glacial_ice_flux", "glacial_erosion_m", "glacial_deposition_m",
        "glacial_lake_potential", "glacial_lake_density_per_10000_km2",
    }
    assert expected <= FIELD_METADATA.keys()
