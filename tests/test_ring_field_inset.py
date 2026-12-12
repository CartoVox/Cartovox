"""RF-1: a field-held ring's field set in from the belt's edges.

The strips outside the field are exposed to space (world/ringworld.py
``airless``): airless, frozen and bare, and nobody lives, travels or rules
there. Inset 0 is the field at the edge, today's ring, and is never saved.
"""
import dataclasses
import json
import math

import numpy as np
import pytest

from world import flat_climate, flat_library, ringworld
from world.biomes import BIOME_INDEX as B
from world.config import PlanetConfig, omit_unused_ring_choices
from world.planar_grid import PlanarGrid


def ring(**settings):
    return PlanetConfig(**ringworld.settings({"flat_height_km": 2000, **settings}))


# -- the setting ---------------------------------------------------------------

def test_the_inset_is_a_field_rings_and_bounded_so_air_remains():
    assert ring(ring_air_holder="field", ring_field_inset_km=300).ring_field_inset_km == 300.0
    assert ringworld.max_field_inset_km(2000) == pytest.approx(800.0)
    assert ring(ring_air_holder="field", ring_field_inset_km=800).ring_field_inset_km == 800.0
    for bad in (800.5, -1, float("nan"), float("inf"), True, "300"):
        with pytest.raises(ValueError):
            ringworld.settings({"flat_height_km": 2000, "ring_air_holder": "field",
                                "ring_field_inset_km": bad})
    # Walls, terraces and a roof hold their own air: the inset means nothing.
    for holder in ("walls", "terraces", "dome"):
        assert ring(ring_air_holder=holder, ring_field_inset_km=300).ring_field_inset_km == 0.0


def test_inset_zero_and_walled_rings_never_save_it():
    for cfg in (ring(ring_air_holder="field"), ring(ring_air_holder="walls", ring_field_inset_km=300)):
        record = omit_unused_ring_choices(dataclasses.asdict(cfg))
        assert "ring_field_inset_km" not in record
        assert "field_inset_km" not in ringworld.properties(cfg)
    kept = omit_unused_ring_choices(dataclasses.asdict(ring(ring_air_holder="field", ring_field_inset_km=300)))
    assert kept["ring_field_inset_km"] == 300.0
    assert ringworld.properties(ring(ring_air_holder="field", ring_field_inset_km=300))["field_inset_km"] == 300.0


# -- the airless mask ----------------------------------------------------------

def test_the_airless_mask_is_the_strips_beyond_the_field():
    grid = PlanarGrid(40, 20, 100.0, edge="ring")            # a 2,000 km belt
    strip = ringworld.airless(grid, ring(ring_air_holder="field", ring_field_inset_km=300))
    from_edge = grid.height_km / 2.0 - np.abs(grid.y2d_km)
    np.testing.assert_array_equal(strip, (from_edge < 300) & grid.inside)
    assert strip[:3].all() and strip[-3:].all() and not strip[3:-3].any()
    for cfg in (ring(ring_air_holder="field"), ring(ring_air_holder="walls", ring_field_inset_km=300)):
        assert not ringworld.airless(grid, cfg).any()
    # Only a ring has a belt to stand in from.
    assert not ringworld.airless(PlanarGrid(40, 20, 100.0), ring(ring_air_holder="field",
                                                                 ring_field_inset_km=300)).any()


# -- the cold ------------------------------------------------------------------

def test_airless_ground_matches_the_moon_and_freezes_under_a_rings_sun():
    # The Moon's equator: 1361/pi W/m2 over a 709-hour day. Diviner measures
    # a mean near 215 K (-58 C), noons near 390 K and nights near 95 K.
    mean, low, high = (float(v[0]) for v in ringworld.vacuum_months(
        np.array([1361.0 / math.pi]), np.array([0.5]), 709.0))
    assert -70.0 < mean < -45.0 and high > 60.0 and low < -170.0
    # A ring's strip at an Earth-mean daily sun (1361/4 W/m2), half the day dark: far below
    # freezing on average, a cryogenic night, and the ice colder still.
    rock = [float(v[0]) for v in ringworld.vacuum_months(np.array([1361.0 / 4.0]), np.array([0.5]), 24.0)]
    ice = [float(v[0]) for v in ringworld.vacuum_months(np.array([1361.0 / 4.0]), np.array([0.5]), 24.0, "ice")]
    assert rock[0] < -25.0 and rock[1] < -150.0
    assert ice[0] < rock[0] and ice[2] < 0.0


def _strip_climate():
    grid = PlanarGrid(48, 24, 2000.0 / 24, edge="ring")
    cfg = ring(ring_air_holder="field", ring_field_inset_km=400, flat_width_km=48 * 2000.0 / 24)
    rows, cols = np.indices((grid.h, grid.w))
    elevation = 600.0 * np.sin(cols / 5.0) * np.cos(rows / 4.0) + 150.0
    land = elevation > 0
    from world.flat_sun import sunlight
    sun = sunlight(grid, cfg)
    return grid, cfg, land, flat_climate.simulate(grid, cfg, sun, elevation, land)


def test_the_strip_is_airless_frozen_dry_and_bare():
    grid, cfg, land, clim = _strip_climate()
    strip = ringworld.airless(grid, cfg)
    air = grid.inside & ~strip
    assert strip.any() and air.any() and (strip & land).any() and (strip & ~land).any()
    # Far colder than anywhere under the field, all year.
    assert clim.temperature_c[strip].max() < clim.temperature_c[air].min() - 20.0
    assert clim.monthly_c[:, strip].max() < 0.0
    # No weather and no water: no rain, wind, currents, rivers or lakes.
    assert not clim.rain_monthly_mm[:, strip].any()
    assert not clim.wind_monthly_e[:, strip].any() and not clim.wind_monthly_n[:, strip].any()
    assert not clim.current_e[strip].any() and not clim.current_n[strip].any()
    assert not clim.river[strip].any() and not clim.lake[strip].any()
    assert not np.asarray(clim.discharge_m3s)[strip].any()
    # Its sea is frozen through; its ground bare, nothing grows.
    assert (clim.sea_ice_months[strip & ~land] == 12).all()
    assert (clim.biome[strip & land] == B["polar_desert"]).all()
    assert not clim.growing_months[strip].any()


def test_inset_zero_simulates_exactly_as_the_field_at_the_edge():
    grid = PlanarGrid(48, 24, 2000.0 / 24, edge="ring")
    rows, cols = np.indices((grid.h, grid.w))
    elevation = 600.0 * np.sin(cols / 5.0) * np.cos(rows / 4.0) + 150.0
    from world.flat_sun import sunlight
    cfg = ring(ring_air_holder="field", flat_width_km=48 * 2000.0 / 24)
    walled = ring(ring_air_holder="walls", flat_width_km=48 * 2000.0 / 24, ring_field_inset_km=300)
    for one in (cfg, walled):
        a = flat_climate.simulate(grid, one, sunlight(grid, one), elevation, elevation > 0)
        b = flat_climate.simulate(grid, dataclasses.replace(one, ring_field_inset_km=0.0),
                                  sunlight(grid, one), elevation, elevation > 0)
        for name in ("temperature_c", "monthly_c", "rain_monthly_mm", "biome", "river",
                     "sea_ice_months", "wind_monthly_e"):
            np.testing.assert_array_equal(getattr(a, name), getattr(b, name))


# -- nobody lives there ----------------------------------------------------------

def test_no_place_road_lane_or_realm_stands_in_the_strip(tmp_path):
    from world import flat_world
    cfg = dataclasses.replace(
        PlanetConfig(**ringworld.settings({"ring_air_holder": "field", "ring_field_inset_km": 300,
                                           "flat_height_km": 2000, "flat_width_km": 8000})),
        seed=761, width=160, height=40, out_dir=str(tmp_path / "ring"))
    flat_world.build(cfg)
    directory = tmp_path / "ring"
    with np.load(directory / "world_data.npz") as data:
        fields = {name: data[name] for name in data.files}
    grid = flat_library.saved_grid(str(directory), fields)
    strip = ringworld.airless(grid, cfg)
    assert strip.any() and (strip & fields["land"]).any()
    assert not (fields["realm"][strip] >= 0).any()
    assert not fields["is_river"][strip].any() and not fields["lake"][strip].any()
    source = json.loads((directory / "atlas_source.json").read_text())
    places = [rec for tier in source["civilization"].values() for rec in tier]
    assert places and not any(strip[rec["row"], rec["col"]] for rec in places)
    routes = source["settlement"]["roads"] + [path for lane in source["settlement"]["sea_lanes"]
                                              for path in (lane if lane and isinstance(lane[0][0], list)
                                                           else [lane])]
    assert not any(strip[int(r), int(c)] for path in routes for r, c in path)
    # The readouts say what lies there.
    row = int(np.argmax(strip.any(axis=1)))
    col = int(np.argmax(strip[row] & fields["land"][row])) if (strip[row] & fields["land"][row]).any() else 0
    reading = flat_library.cell(str(directory), float(grid.lat_deg[row]), float(grid.lon_deg[col]))
    assert reading["flat"]["exposed_to_space"] is True
    assert str(reading["ecology"]["biome"]) == "Exposed to space"
    card = flat_library.record(str(directory))
    assert card["ringworld"]["field_inset_km"] == 300.0
    assert card["ringworld"]["exposed_temperature_c"] < -25.0
