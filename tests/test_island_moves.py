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



def _river_edit(id, points, **extra):
    lon, lat = points[len(points) // 2]
    return {"id": id, "domain": "hydrology", "action": "draw", "feature_type": "river",
            "name": "Pale River", "points": points, "lon": lon, "lat": lat,
            "geometry": {"type": "Point", "coordinates": [lon, lat]}, **extra}


def _carve(id, river):
    return {"id": id, "mode": "stroke", "tool": "lower", "radius_km": 180.0,
            "delta_m": 250.0, "strength": 1.0, "source_line_id": river["id"],
            "lon": river["lon"], "lat": river["lat"],
            "geometry": {"type": "Point", "coordinates": [river["lon"], river["lat"]]},
            "path": [{"lon": lon, "lat": lat, "pressure": 1.0}
                     for lon, lat in river["points"]]}


def test_a_named_river_and_pin_cross_the_seam_without_reapplying_an_earlier_carve(tmp_path):
    from copy import deepcopy

    grid, elevations, island = _world()
    # Move the test island's source from 40 E to 173.5 E, a whole-cell roll.
    elevations = np.roll(elevations, 89, axis=1)
    island = np.roll(island, 89, axis=1)
    move = _move({"lat": 20, "lon": -174})
    move.update(source={"lat": 20, "lon": 173.5}, polygon=_outline(lon0=173.5))
    line = _river_edit("edit_islandriver", [[172.5, 19.0], [173.5, 20.0], [174.5, 21.0]],
                       replaces={"points": [[172.5, 19.0], [174.5, 20.0]],
                                 "leaves": {"lon": 172.5, "lat": 19.0},
                                 "meets": {"lon": 174.5, "lat": 20.0}})
    original = deepcopy(line)
    off_island = _river_edit("edit_offriver", [[171.0, 21.0], [140.0, 21.0], [144.0, 22.0]])
    other = deepcopy(off_island)
    carve = _carve("edit_islandcarve", line)
    drawn = deepcopy(carve)
    other_carve = _carve("edit_offcarve", off_island)
    unrelated = deepcopy(other_carve)
    pin = {"name": "Spring", "lon": 173.5, "lat": 20.0}
    sites = {"sites": {"cities": {"town": [20.0, 173.5], "outside": [21.0, 140.0]}}}
    edits = {"elevation_nudges": [carve, other_carve, move],
             "feature_removals": [line, off_island], "custom_pois": [pin]}
    moved = island_moves.follow(str(tmp_path), edits, sites)
    transform = island_moves.Placement(island_moves.validate(move))
    assert all(-180 < lon < -170 for lon, _ in line["points"])
    for (lon, lat), (old_lon, old_lat) in zip(line["points"], original["points"]):
        assert (lat, lon) == pytest.approx(transform.forward(old_lat, old_lon), abs=.00006)
    assert line["geometry"]["coordinates"] == [line["lon"], line["lat"]]
    for key in ("leaves", "meets"):
        place = line["replaces"][key]
        old_place = original["replaces"][key]
        assert (place["lat"], place["lon"]) == pytest.approx(
            transform.forward(old_place["lat"], old_place["lon"]), abs=.00006)
    assert pin["lon"] == pytest.approx(-174.0)
    assert sites["sites"]["cities"]["town"] == pytest.approx([20.0, -174.0])
    assert sites["sites"]["cities"]["outside"] == [21.0, 140.0]
    assert off_island == other and other_carve == unrelated and carve == drawn

    # The carve lives in the source island's ground and crosses with it.
    # The same ordered replay with no carve is measurably higher on arrival.
    with_carve = apply_elevation_nudges(grid, elevations, edits["elevation_nudges"])
    without_carve = apply_elevation_nudges(grid, elevations, [other_carve, move])
    assert (with_carve[island] <= 0).all()
    from world.river_inclusion import line_cells
    assert (with_carve.ravel()[line_cells(line, grid.w, grid.h)] > 0).all()
    assert (with_carve.ravel()[line_cells(original, grid.w, grid.h)] <= 0).all()
    destination = (np.abs(grid.lon2d_deg + 174.0) < 5.0) & (np.abs(grid.lat2d_deg - 20.0) < 4)
    assert float((without_carve - with_carve)[destination].max()) > 50
    island_moves.write_applied(str(tmp_path), moved)
    again = deepcopy(edits)
    island_moves.follow(str(tmp_path), edits, sites)
    assert edits == again

    # Removing the move returns the registered places and river. The carve
    # remains an original edit at home, ready to replay there as before.
    edits["elevation_nudges"].pop()
    assert island_moves.follow(str(tmp_path), edits, sites) == []
    np.testing.assert_allclose(line["points"], original["points"], atol=.0002)
    np.testing.assert_allclose(line["replaces"]["points"], original["replaces"]["points"], atol=.0002)
    assert carve == drawn and other_carve == unrelated
    assert pin["lon"] == pytest.approx(173.5)
    assert sites["sites"]["cities"]["town"] == pytest.approx([20.0, 173.5])


def test_a_carve_drawn_after_the_move_follows_adjustment_and_applied_undo(tmp_path):
    from world.override import save_world_overrides

    old_move = _move({"lat": 20.0, "lon": -179.0})
    line = _river_edit("edit_laterriver", [[179.0, 19.0], [-179.0, 20.0], [-177.0, 21.0]],
                       branch={"river": "Pale River", "joins": {"lat": 21.0, "lon": -177.0}})
    carve = _carve("edit_latercarve", line)
    after = _move({"lat": 20.0, "lon": 164.0})
    edits = {"feature_removals": [line], "elevation_nudges": [after, carve]}
    island_moves.write_applied(str(tmp_path), island_moves.moves([old_move]))
    adjusted = island_moves.follow(str(tmp_path), edits, None)
    assert line["lon"] == pytest.approx(164.0)
    assert carve["lon"] == line["lon"]
    assert carve["geometry"] == line["geometry"]
    for node, point in zip(carve["path"], line["points"]):
        assert [node["lon"], node["lat"]] == point
        assert node["pressure"] == 1.0
    assert line["branch"]["joins"] == {"lon": line["points"][-1][0],
                                       "lat": line["points"][-1][1]}

    island_moves.write_applied(str(tmp_path), adjusted)
    save_world_overrides(str(tmp_path), edits)
    edits["elevation_nudges"] = [carve]
    assert island_moves.follow(str(tmp_path), edits, None) == []
    assert carve["lon"] == line["lon"] == pytest.approx(40.0)
    for node, point in zip(carve["path"], line["points"]):
        assert [node["lon"], node["lat"]] == point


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


def _hollow_world():
    """The island with a dry hollow below sea level in its middle and a
    second one along its coast, closed off from the sea by a low rim the
    outline does not take in."""
    grid, elevation, island = _world()
    dy = grid.lat2d_deg - 20.0
    dx = (grid.lon2d_deg - 40.0) * math.cos(math.radians(20.0))
    reach, angle = np.hypot(dy, dx), np.degrees(np.arctan2(dy, dx))
    elevation[reach < 1.0] = -40.0
    rim = (np.abs(angle) < 35.0) & (reach >= 4.5) & (reach < 7.6)
    pocket = (np.abs(angle) < 20.0) & (reach >= 5.8) & (reach < 6.8)
    elevation[rim] = 30.0
    elevation[pocket] = -25.0
    return grid, elevation, (reach < 5.0) | rim, pocket


def test_land_below_sea_level_is_the_islands_and_goes_with_it():
    """Pressed on a dry hollow below sea level, the Move island tool found
    "sea"; and a hollow along the coast, behind a low rim the outline does
    not take in, was left behind as the island moved."""
    from world import region_island_moves as rim
    from world.sea_basins import land_mask
    grid, elevation, island, pocket = _hollow_world()
    assert land_mask(grid, elevation)[pocket].all() and land_mask(grid, elevation)[20, 70] == 0
    trace = rim.trace_landmass(grid, elevation, 20.0, 40.0)
    assert "error" not in trace
    assert trace["area_km2"] == pytest.approx(float(grid.cell_area_km2[island].sum()), rel=0.02)
    # Moved 135 degrees west: 90 columns exactly.
    moved = apply_elevation_nudges(grid, elevation.copy(), [_move({"lat": 20.0, "lon": -95.0})])
    landed = np.roll(pocket, -90, axis=1)
    assert moved[landed] == pytest.approx(-25.0), "the hollow did not go with the island"
    assert land_mask(grid, moved)[landed].all()
    assert not land_mask(grid, moved)[island | pocket].any(), "land was left at the old site"


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs Node")
def test_the_sculptor_picks_up_land_below_sea_level_as_the_world_does():
    import subprocess
    from pathlib import Path
    from world import region_island_moves as rim
    grid, elevation, _island, _pocket = _hollow_world()
    engine = (Path(__file__).resolve().parents[1] / "web" / "sculpt-engine.js").as_posix()
    source = (f"const engine = require({json.dumps(engine)});\n"
              "let raw = ''; process.stdin.on('data', c => raw += c);\n"
              "process.stdin.on('end', () => { const d = JSON.parse(raw);\n"
              "  const grid = engine.createGrid(d.w, d.h, d.radius);\n"
              "  const t = engine.traceLandmass(grid, Float64Array.from(d.z), d.lat, d.lon);\n"
              "  process.stdout.write(JSON.stringify({error: t.error || null, cells: t.cells.length}));\n"
              "});")
    payload = json.dumps({"w": grid.w, "h": grid.h, "radius": grid.radius_km,
                          "z": elevation.ravel().tolist(), "lat": 20.0, "lon": 40.0})
    done = subprocess.run(["node", "-e", source], input=payload, capture_output=True, text=True,
                          timeout=60, check=True)
    browser = json.loads(done.stdout)
    assert browser["error"] is None
    assert browser["cells"] == len(rim.trace_landmass(grid, elevation, 20.0, 40.0)["cells"])
