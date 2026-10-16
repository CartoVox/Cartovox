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
