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


def test_the_ground_the_ice_age_pressed_lies_lower_by_what_it_still_owes():
    """The rebound still owed (world/ice_sheets.rebound_owed) lowers the
    ground the glacial maximum's ice covered, never the sea floor, the
    land floor or the author's held ground."""
    from world.ice_sheets import rebound_owed
    grid, cfg, elevation, land, climate, tectonics = synthetic_glacial_world()
    pressed = Glaciation(grid, cfg, elevation, land, climate, tectonics).run()
    owed = rebound_owed(pressed.maximum_ice_thickness_m, 0.0)
    np.testing.assert_allclose(pressed.rebound_m, np.where(land, owed, 0.0))
    assert float(pressed.rebound_m.max()) > 20.0
    assert pressed.summary["maximum_rebound_owed_m"] > 20.0
    free = land & ~pressed.fjord_sea & (elevation - pressed.erosion_m + pressed.deposition_m
                                        - pressed.rebound_m > 1.0)
    np.testing.assert_allclose(
        pressed.elevation[free],
        (elevation - pressed.erosion_m + pressed.deposition_m - pressed.rebound_m)[free])
    assert np.all(pressed.elevation[land] >= 1.0)
    held = Glaciation(grid, cfg, elevation, land, climate, tectonics,
                      held=np.ones(land.shape, dtype=bool)).run()
    assert not held.rebound_m.any()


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


def test_a_local_rebuild_wears_an_edit_by_the_ice_age_inside_its_footprint():
    """world/local_rebuild.glaciate_again: the edit as the glaciers leave it,
    inside the footprint only, with the flux scale held at the saved run's;
    no edit, no change."""
    from world.local_rebuild import glaciate_again
    grid, cfg, elevation, land, climate, tectonics = synthetic_glacial_world()
    saved = Glaciation(grid, cfg, elevation, land, climate, tectonics=tectonics).run()
    unworn = saved.elevation
    # A dip in the northern sheet, which stays an ice sheet's seed: the ice
    # answers it across the sheet it flows in, and nowhere else.
    cold = land & (saved.intensity > 0.5) & (grid.lat2d_deg > 70.0)
    row, col = np.argwhere(cold)[len(np.argwhere(cold)) // 2]
    delta = np.zeros(land.shape)
    delta[row - 1:row + 2, col - 1:col + 2] = -20.0
    footprint = grid.lat2d_deg > 30.0
    worn, fields, record = glaciate_again(grid, cfg, saved, unworn, delta, land, climate,
                                          footprint, tectonics=tectonics)
    assert record is not None and record["flux_scale_held"] is not None
    assert np.array_equal(worn[~footprint], delta[~footprint])
    assert np.any(np.abs(worn - delta)[footprint] > 0.05), "the ice wears the edit"
    assert np.all((fields.intensity >= 0.0) & (fields.intensity <= 1.0))
    assert np.array_equal(fields.intensity[~footprint], saved.intensity[~footprint])
    same, _fields, _record = glaciate_again(grid, cfg, saved, unworn, np.zeros(land.shape),
                                            land, climate, footprint, tectonics=tectonics)
    assert not np.any(same)


def test_a_held_flux_scale_is_the_one_the_ice_uses():
    args = synthetic_glacial_world()
    measured = Glaciation(*args).run()
    held = Glaciation(*args)
    held.held_flux_scale = 2.0 * measured.flux_scale
    held.run()
    assert held.flux_scale == 2.0 * measured.flux_scale
    assert float(held.ice_flux.mean()) < float(measured.ice_flux.mean())


def test_paired_ice_ages_only_reuse_distances_on_matching_masks(monkeypatch):
    from world import glaciation
    args = synthetic_glacial_world()
    grid, _, elevation, land, *_ = args
    full = Glaciation(*args).run()
    original = glaciation.jump_flood_distance
    calls = []

    def measured(grid, mask):
        calls.append(mask.copy())
        return original(grid, mask)

    monkeypatch.setattr(glaciation, "jump_flood_distance", measured)
    pair = {}
    before = Glaciation(*args)
    before.paired_masks = pair
    before.run()
    assert calls
    count = len(calls)
    after = Glaciation(*args)
    after.paired_masks = pair
    after.run()
    assert len(calls) == count and not pair
    assert np.array_equal(after.elevation, full.elevation)
    # A moved source in either mask invalidates its read, even on a coast
    # edit that leaves the other mask alone.
    for name in ("sea", "ice"):
        mask = land.copy()
        before._distance(name, mask)
        moved = np.roll(mask, 2, axis=1)
        distance = after._distance(name, moved)
        assert np.array_equal(distance, original(grid, moved)[0])
        assert len(calls) == count + 2
        count += 2
