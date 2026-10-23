"""A placed desert is steered where its check measures it (2026-10-16).

The check reads a zone where its confidence is over half; the rain was pulled
at the confidence itself, so the measured core's outer half kept half the
solve's rain and what it held was the solve's own. The card's small solve
and the build's disagreed there by up to 17 points
(docs/scientific-evidence/placed-zone-steering-2026-10-16). A drawn shape
eased in over four cells, a different distance on every grid.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from world.biomes import koppen_offset
from world.climate_zones import (CORE_CONFIDENCE, DRAWN_EDGE_KM, apply_zones,
                                 zone_fields)
from world.config import CONFIG
from world.sphere import Grid

LARGE_DESERT = [{"climate": "desert", "where": "centre", "size": "large"}]


def _continent(width=180):
    height = width // 2
    grid = Grid(width, height, 6100.0)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    land = (np.abs(lat) < 34.0) & (lon > -100.0) & (lon < 100.0)
    return grid, land


def test_a_desert_is_steered_in_full_over_the_core_its_check_measures():
    grid, land = _continent()
    fields = zone_fields(grid, land, LARGE_DESERT)
    confidence = fields["confidence"][0]
    steer = fields["moisture_confidence"]
    core = land & (confidence > CORE_CONFIDENCE)
    assert core.any()
    np.testing.assert_allclose(steer[core], 1.0)
    # Over the soft edge beyond, it eases out without a step, as a cold
    # zone's cooling does.
    edge = land & (confidence > 0.0) & (confidence <= CORE_CONFIDENCE)
    x = confidence[edge] / CORE_CONFIDENCE
    np.testing.assert_allclose(steer[edge], x * x * (3.0 - 2.0 * x))
    assert (steer[land & (confidence == 0.0)] == 0.0).all()


def test_wet_ground_in_the_core_is_desert_whatever_rain_the_solve_gave_it():
    # 1,700 mm at 20 °C is aridity 3: a wet forest. Pulled at the
    # confidence, a core cell at confidence 0.55 came out at aridity 0.9,
    # steppe, and how much of the core was desert was the solve's call.
    grid, land = _continent()
    shape = land.shape
    climate = SimpleNamespace(precip_annual=np.full(shape, 1700.0),
                              temp_annual=np.full(shape, 20.0),
                              precip_warm_half_share=np.full(shape, 0.5), seasons={})
    apply_zones(climate, grid, land, LARGE_DESERT, cfg=CONFIG)
    line = np.maximum(20.0 * climate.temp_annual + koppen_offset(CONFIG, climate), 60.0)
    aridity = climate.precip_annual / line
    confidence = zone_fields(grid, land, LARGE_DESERT)["confidence"][0]
    core = land & (confidence > CORE_CONFIDENCE)
    assert (aridity[core] < 0.5).all()
    # Beyond the soft edge the solve's rain stands.
    assert (climate.precip_annual[land & (confidence == 0.0)] == 1700.0).all()


def test_a_desert_on_wet_cold_uplands_is_held_by_its_aim_not_a_floor():
    # At -6 °C Köppen's line is 60 mm; 650 mm is aridity 11. Held at 5% of
    # the solve the core came out at 0.54, steppe; the aim alone bounds it.
    grid, land = _continent()
    shape = land.shape
    climate = SimpleNamespace(precip_annual=np.full(shape, 650.0),
                              temp_annual=np.full(shape, -6.0),
                              precip_warm_half_share=np.full(shape, 0.5), seasons={})
    apply_zones(climate, grid, land, LARGE_DESERT, cfg=CONFIG)
    confidence = zone_fields(grid, land, LARGE_DESERT)["confidence"][0]
    core = land & (confidence > CORE_CONFIDENCE)
    aridity = climate.precip_annual / 60.0
    assert (aridity[core] < 0.5).all()
    # and never below the desert's aim, a quarter of the line.
    assert (aridity[land] >= 0.25 - 1e-9).all()


def test_a_cold_zone_keeps_its_own_edge():
    grid, land = _continent()
    zones = [{"climate": "cold", "where": "centre", "size": "large"}]
    fields = zone_fields(grid, land, zones)
    np.testing.assert_array_equal(fields["temperature_confidence"], fields["confidence"][0])


def _drawn_ramp(width):
    """Mean confidence of a drawn circle, by ground distance from its edge."""
    grid = Grid(width, width // 2, 6100.0)
    land = np.ones((width // 2, width), bool)
    centre = np.array([1.0, 0.0, 0.0])
    distance = np.arccos(np.clip(grid.xyz @ centre, -1.0, 1.0)) * 6100.0
    radius = 1500.0
    mask = distance <= radius
    confidence = zone_fields(grid, land, [], masks=[mask],
                             mask_climates=["desert"])["moisture_confidence"]
    inside = radius - distance
    return [float(confidence[mask & (inside >= low) & (inside < low + 50.0)].mean())
            if (mask & (inside >= low) & (inside < low + 50.0)).any() else None
            for low in (0.0, 150.0, 400.0)]


def test_a_drawn_shape_eases_in_over_the_same_ground_on_every_grid():
    card, quick, full = _drawn_ramp(240), _drawn_ramp(720), _drawn_ramp(1440)
    # Well inside the edge the shape is steered in full on every grid; with
    # four cells it was a third of the way on a card at 400 km.
    for ramp in (card, quick, full):
        assert ramp[2] == 1.0
        assert ramp[1] == 1.0
    assert DRAWN_EDGE_KM <= 150.0
    # At the edge itself the fine grids ease in alike.
    assert abs(quick[0] - full[0]) < 0.35


def _steered_desert(precip, elevation=None, temp=20.0):
    grid, land = _continent()
    shape = land.shape
    climate = SimpleNamespace(precip_annual=np.asarray(precip, dtype=float).copy(),
                              temp_annual=np.full(shape, temp),
                              precip_warm_half_share=np.full(shape, 0.5), seasons={})
    solved = climate.precip_annual.copy()
    apply_zones(climate, grid, land, LARGE_DESERT, cfg=CONFIG, elevation=elevation)
    line = np.maximum(20.0 * climate.temp_annual + koppen_offset(CONFIG, climate), 60.0)
    core = land & (zone_fields(grid, land, LARGE_DESERT)["confidence"][0] > CORE_CONFIDENCE)
    return grid, core, solved, climate.precip_annual / line, climate.precip_annual


def test_a_massif_in_a_desert_carries_steppe_over_the_plain():
    # 1,700 mm everywhere, so only the ground differs: a massif standing
    # 3 km over a core of plain is steppe (Hoggar, Tibesti); the plain and
    # the massif's foot stay desert, and the core still reads as desert.
    grid, land = _continent()
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    massif = (np.hypot(lat - 4.0, lon - 6.0) < 9.0) & land
    ground = np.where(massif, 3200.0, 300.0)
    _grid, core, _solved, aridity, _precip = _steered_desert(
        np.full(land.shape, 1700.0), elevation=ground)
    assert (massif & core).any()
    assert (aridity[massif & core] >= 0.5).all()
    assert (aridity[core & ~massif] < 0.5).all()
    area = grid.cell_area_km2
    share = float(area[core & (aridity < 0.5)].sum() / area[core].sum())
    assert 0.8 < share < 1.0
    # Aimed at most at the line itself, the steppe's wet edge, keeping the
    # tenth of its own dryness every core cell keeps.
    line = _precip / aridity
    assert (aridity[core] <= np.power(1700.0 / line[core], 0.1) + 1e-9).all()


def test_the_wetter_side_of_a_desert_keeps_more_of_its_rain_but_never_gains_any():
    grid, land = _continent()
    lon = grid.lon2d_deg
    # A sea's air reaches the east first: 4,000 mm there, 400 mm across the
    # rest of the core.
    east_side = lon > 30.0
    solved = np.where(land & east_side, 4000.0, 400.0)
    _grid, core, solved, aridity, precip = _steered_desert(solved)
    assert (precip[land] <= solved[land] + 1e-9).all()
    east = core & east_side
    assert east.any()
    assert (aridity[east] >= 0.5).all() and (aridity[core & ~east_side] < 0.5).all()
    # Only the wettest of the core is lifted to steppe: it still reads as desert.
    area = grid.cell_area_km2
    share = float(area[core & (aridity < 0.5)].sum() / area[core].sum())
    assert 0.8 < share < 1.0, share


def test_ground_above_the_treeline_is_not_lifted():
    # Above the treeline the biome map draws the alpine zone whatever falls,
    # so a lift there would only move the check, not the map.
    grid, land = _continent()
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    peaks = (np.hypot(lat - 4.0, lon - 6.0) < 9.0) & land
    treeline = CONFIG.treeline_base_m - CONFIG.treeline_fall_m_per_deg * np.abs(lat)
    ground = np.where(peaks, treeline + 2500.0, 300.0)
    _grid, core, _solved, aridity, _precip = _steered_desert(
        np.full(land.shape, 1700.0), elevation=ground)
    assert (peaks & core).any()
    assert (aridity[core] < 0.5).all()
