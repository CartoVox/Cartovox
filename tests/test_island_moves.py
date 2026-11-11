"""Moved islands (world/island_moves.py): one rotation of the sphere.

The island keeps its shape and its true size wherever it is set down --
across the date line, near a pole, over one -- its old site becomes sea at
the depth of the floor round it, and the record reads back as written.
"""
from __future__ import annotations

import json
import math

import numpy as np
import pytest

from world import island_moves
from world.edit_schema import normalise_overrides
from world.override import apply_elevation_nudges
from world.sphere import Grid


def _km(a, b, radius=6371.0):
    va, vb = island_moves.unit(*a), island_moves.unit(*b)
    return math.atan2(float(np.linalg.norm(np.cross(va, vb))), float(va @ vb)) * radius


SHAPE = [(10.0, 20.0), (14.0, 24.0), (8.0, 29.0), (3.0, 22.0), (6.0, 18.0)]


@pytest.mark.parametrize("target, turn", [
    ((10.0, 175.0), 0.0),      # across the date line
    ((78.0, -40.0), 35.0),     # near a pole
    ((90.0, 0.0), 0.0),        # on the pole
    ((-10.0, -160.0), 180.0),  # nearly antipodal, turned round
    ((-9.0, -159.0), -72.5),
])
def test_a_move_keeps_every_distance_on_the_sphere(target, turn):
    matrix = island_moves.rotation((9.0, 23.0), target, turn)
    moved = [island_moves.move_point(matrix, *point) for point in SHAPE]
    for i, a in enumerate(SHAPE):
        for j, b in enumerate(SHAPE):
            assert _km(moved[i], moved[j]) == pytest.approx(_km(a, b), abs=1e-6)
    # The centre lands on the target, whatever the turn.
    centre = island_moves.move_point(matrix, 9.0, 23.0)
    assert _km(centre, target) < 1e-6
    # And the inverse takes it home.
    for point, there in zip(SHAPE, moved):
        assert _km(island_moves.move_point(matrix, *there, inverse=True), point) < 1e-6


def test_a_turn_is_clockwise_on_the_map():
    matrix = island_moves.rotation((0.0, 0.0), (0.0, 0.0), 90.0)
    lat, lon = island_moves.move_point(matrix, 5.0, 0.0)  # north of the centre
    assert lat == pytest.approx(0.0, abs=1e-9) and lon == pytest.approx(5.0, abs=1e-9)


def _world():
    grid = Grid(240, 120, 6371.0)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    elevation = np.full((grid.h, grid.w), -3800.0)
    # A shelf round an island at (20 N, 40 E), relief rising to 1,500 m.
    reach = np.hypot(lat - 20.0, (lon - 40.0) * math.cos(math.radians(20.0)))
    elevation = np.where(reach < 9.0, -3800.0 + (9.0 - reach) * 500.0, elevation)
    island = reach < 5.0
    elevation[island] = 1500.0 * (1.0 - reach[island] / 5.0) + 20.0
    return grid, elevation, island


def _outline(lat0=20.0, lon0=40.0, radius=5.6, corners=48):
    rows = []
    for k in range(corners):
        a = 2.0 * math.pi * k / corners
        rows.append({"lat": round(lat0 + radius * math.sin(a), 4),
                     "lon": round(lon0 + radius * math.cos(a) / math.cos(math.radians(lat0)), 4)})
    return rows


def _move(target, turn=0.0, **extra):
    return {"mode": "island_move", "id": "edit_islandmove01", "polygon": _outline(),
            "source": {"lat": 20.0, "lon": 40.0}, "target": target,
            "rotation_deg": turn, **extra}


def _land_area(grid, field):
    return float(grid.cell_area_km2[field > 0.0].sum())


@pytest.mark.parametrize("target", [{"lat": 20.0, "lon": 178.0}, {"lat": 72.0, "lon": -60.0},
                                    {"lat": -40.0, "lon": -100.0}])
def test_the_old_site_is_sea_and_the_island_stands_at_the_new_one(target):
    grid, elevation, island = _world()
    moved = apply_elevation_nudges(grid, elevation.copy(), [_move(target)])
    # The old site is open sea, as deep as the floor round it, no pit.
    assert not (moved[island] > 0.0).any()
    assert moved[island].min() >= -3800.0 - 1e-6
    # The island stands at the new one: its true area within a few cells,
    # and its summit within the step between cells.
    t = island_moves.unit(target["lat"], target["lon"])
    near = (grid.xyz @ t) > math.cos(math.radians(8.0))
    before_area = _land_area(grid, elevation)
    after_area = float(grid.cell_area_km2[(moved > 0.0) & near].sum())
    cell = float(grid.cell_area_km2[near].max())
    assert abs(after_area - before_area) < 0.12 * before_area + 6 * cell
    assert moved[near].max() == pytest.approx(elevation.max(), rel=0.15)
    assert not ((moved > 0.0) & ~near).any()


def test_set_down_on_land_it_merges_with_the_higher_ground():
    grid, elevation, island = _world()
    elevation[(grid.lat2d_deg > -30) & (grid.lat2d_deg < -10)
              & (np.abs(grid.lon2d_deg + 100) < 15)] = 300.0
    moved = apply_elevation_nudges(grid, elevation.copy(),
                                   [_move({"lat": -20.0, "lon": -100.0})])
    plain = (np.abs(grid.lat2d_deg + 20) < 9) & (np.abs(grid.lon2d_deg + 100) < 14)
    assert moved[plain].min() >= 300.0 - 1e-9
    assert moved[plain].max() > 1000.0


def test_a_landmass_round_a_pole_is_refused():
    ring = [{"lat": 70.0, "lon": float(lon)} for lon in range(-180, 180, 30)]
    with pytest.raises(ValueError, match="round a pole"):
        island_moves.validate({**_move({"lat": 0, "lon": 0}), "polygon": ring})


def test_the_record_round_trips_through_the_edit_list():
    record = _move({"lat": -12.5, "lon": 171.25}, 30.0, name="Isle of Tor")
    stored = normalise_overrides({"elevation_nudges": [record]})
    again = normalise_overrides(json.loads(json.dumps(stored)))
    row = again["elevation_nudges"][0]
    assert row["mode"] == "island_move" and row["id"] == "edit_islandmove01"
    assert row["polygon"] == record["polygon"] and row["target"] == record["target"]
    params = island_moves.validate(row)
    assert params["rotation_deg"] == 30.0 and params["target"] == (-12.5, 171.25)
    assert island_moves.moves(again["elevation_nudges"])[0]["source"] == {"lat": 20.0, "lon": 40.0}


def test_places_on_the_island_follow_it_and_come_home_when_it_is_removed(tmp_path):
    record = _move({"lat": -30.0, "lon": 150.0}, 45.0)
    sites = {"sites": {"cities": {"C1": [21.0, 41.0], "t2": [-50.0, 0.0]},
                       "continents": {"L3": [20.0, 40.0]}, "authored": {"cities": []}}}
    overrides = {"elevation_nudges": [record,
                                      {"mode": "built_island", "lat": 19.0, "lon": 39.0,
                                       "polygon": [{"lat": 19.0, "lon": 38.0},
                                                   {"lat": 19.5, "lon": 39.0},
                                                   {"lat": 18.5, "lon": 39.5}]}],
                 "custom_pois": [{"name": "Tor", "lat": 22.0, "lon": 39.0}],
                 # A wall across the island, and a road from it far out to sea.
                 "feature_removals": [
                     {"domain": "settlement", "action": "draw", "feature_type": "wall",
                      "points": [[38.0, 19.0], [40.0, 20.0], [42.0, 21.0], [43.0, 25.5]]},
                     {"domain": "settlement", "action": "draw", "feature_type": "road",
                      "points": [[40.0, 20.0], [60.0, 20.0], [70.0, 20.0]]}]}
    applied = island_moves.follow(str(tmp_path), overrides, sites)
    island_moves.write_applied(str(tmp_path), applied)
    matrix = island_moves.rotation((20.0, 40.0), (-30.0, 150.0), 45.0)
    assert _km(sites["sites"]["cities"]["C1"], island_moves.move_point(matrix, 21.0, 41.0)) < 0.05
    assert sites["sites"]["cities"]["t2"] == [-50.0, 0.0]
    assert _km(sites["sites"]["continents"]["L3"], (-30.0, 150.0)) < 0.05
    pin = overrides["custom_pois"][0]
    assert _km((pin["lat"], pin["lon"]), island_moves.move_point(matrix, 22.0, 39.0)) < 0.05
    built = overrides["elevation_nudges"][1]
    assert _km((built["lat"], built["lon"]), island_moves.move_point(matrix, 19.0, 39.0)) < 0.05
    wall, road = overrides["feature_removals"]
    for (lon, lat), (old_lon, old_lat) in zip(wall["points"], [[38.0, 19.0], [40.0, 20.0],
                                                               [42.0, 21.0], [43.0, 25.5]]):
        # Every point, the one off the coast too, as the line's middle went.
        assert _km((lat, lon), island_moves.move_point(matrix, old_lat, old_lon)) < 0.05
    assert road["points"] == [[40.0, 20.0], [60.0, 20.0], [70.0, 20.0]]
    # Rebuilt again unchanged, nothing moves twice.
    again = json.loads(json.dumps(sites))
    island_moves.follow(str(tmp_path), overrides, again)
    assert again == sites
    # Removed, the places go home.
    overrides["elevation_nudges"] = overrides["elevation_nudges"][1:]
    home = island_moves.follow(str(tmp_path), overrides, sites)
    assert home == []
    assert _km(sites["sites"]["cities"]["C1"], (21.0, 41.0)) < 0.05
    assert _km((overrides["custom_pois"][0]["lat"], overrides["custom_pois"][0]["lon"]),
               (22.0, 39.0)) < 0.05


def test_a_kept_area_on_the_island_goes_with_it_and_holds_there():
    from world.terrain_protection import TerrainProtection, sculpt_protection_mask
    grid, elevation, island = _world()
    kept = {"mode": "protect", "id": "edit_kept01", "protection_scope": "terrain",
            "polygon": [{"lat": 18.0, "lon": 36.0}, {"lat": 22.0, "lon": 44.0},
                        {"lat": 16.0, "lon": 46.0}]}
    operations = [kept, _move({"lat": -40.0, "lon": -100.0})]
    protection = TerrainProtection.from_elevation(grid, elevation, operations)
    drawn = protection.mask.copy()
    moved = apply_elevation_nudges(grid, elevation.copy(), operations,
                                   terrain_protection=protection)
    # The old site sank with the island; the kept ground stands at the new one.
    assert not (moved[sculpt_protection_mask(grid, kept)] > 0.0).any()
    assert protection.mask.sum() > 0 and not (protection.mask & drawn).any()
    assert (moved[protection.mask] > 0.0).all()
    np.testing.assert_array_equal(moved[protection.mask], protection.values)
    # The world saves the area as drawn, which the list moves again next time.
    np.testing.assert_array_equal(protection.drawn.mask, drawn)


def test_the_crust_lands_with_the_island():
    from types import SimpleNamespace
    grid, elevation, island = _world()
    landings = []
    moved = apply_elevation_nudges(grid, elevation.copy(), [_move({"lat": -40.0, "lon": -100.0})],
                                   island_landings=landings)
    craton = np.where(island, 900.0, -50.0)
    tec = SimpleNamespace(craton_field=craton, btype=np.zeros((grid.h, grid.w), dtype=np.int16))
    island_moves.carry_crust(tec, landings)
    landed = moved > 0.0
    assert landed.any() and (tec.craton_field[landed] == 900.0).all()
    assert craton[landed].max() == -50.0, "the field the old site reads is not changed in place"
