"""Borders and routes on a continent's fine ground (docs/continent-maps.md,
C6, world/continent_peoples.py): realm, state and county borders settle onto
fine crests and rivers within each world cell's band, each realm keeping its
area to 2%, and the world's routes are laid again between the same places."""

import json

import numpy as np

from world import continent_generation as gen
from world import continent_peoples as cp
from world.frames import LAEAFrame

from test_continent_generation import _hashes, _saved_world, small_tiles  # noqa: F401

RADIUS = 6371.0
#: A world of 5-degree cells (556 km); the frame's cells are an eighth of one.
GRID = (36, 72)
FACTOR = 8
CELL_KM = 3.1416 * RADIUS / GRID[0] / FACTOR


def _frame(size=96):
    return LAEAFrame(0.0, 0.0, CELL_KM, size, size, RADIUS)


def _world_divisions():
    """Two realms meeting at the prime meridian, each of two states (north
    and south of the equator) and each state of two counties."""
    rows, cols = np.indices(GRID)
    realm = np.where(cols < GRID[1] // 2, 0, 1)
    north = rows < GRID[0] // 2
    state = realm * 2 + np.where(north, 0, 1)
    county = state * 2 + np.where((rows % 2) == 0, 0, 1)
    return {"land": np.ones(GRID, dtype=bool), "realm": realm, "state": state,
            "county": county}


def _fields(frame):
    """All land, with a crest running north-south beside the world's border,
    winding east and west of it within the world cells either side."""
    lat, lon = frame.lat_deg, frame.lon_deg
    ridge_lon = 2.5 * np.sin(np.radians(lat) * 30.0)
    elevation = 300.0 + 1800.0 * np.exp(-((lon - ridge_lon) / 0.9) ** 2)
    shape = (frame.h, frame.w)
    return {"land": np.ones(shape, dtype=bool), "lake": np.zeros(shape, dtype=bool),
            "is_river": np.zeros(shape, dtype=bool), "drainage_km2": np.zeros(shape),
            "elevation": elevation.astype(np.float32)}


def test_borders_settle_onto_the_crest_keep_their_area_and_nest():
    frame = _frame()
    world = _world_divisions()
    fields = _fields(frame)
    inside = np.ones((frame.h, frame.w), dtype=bool)
    out = cp.settle(world, frame, fields, inside, FACTOR)
    realm, state, county = (out["labels"][level] for level in cp.LEVELS)
    measured = out["measured"]["realm"]
    # The border left the world's cell edge for the crest.
    assert measured["settled_on_crest_or_river"] > measured["world_on_crest_or_river"] + 0.3
    # Each realm keeps its ground to 2%, and every fine cell holds a realm
    # its world cell or a neighbour does.
    assert out["measured"]["areas"]["largest_change"] <= cp.AREA_TOLERANCE
    wrow, wcol, _off = cp._world_cells(frame, GRID)
    allowed = np.zeros(realm.shape, dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            allowed |= cp._neighbour_label(world["realm"], wrow, wcol, dy, dx) == realm
    assert allowed.all()
    # States lie in their realm and counties in their state, by the world's.
    assert np.array_equal(state // 2, realm)
    assert np.array_equal(county // 2, state)
    # A level's borders are lines through the land, each traced once.
    lines = cp.border_lines(realm, np.ones(realm.shape, dtype=bool))
    assert lines and all(len(line) >= 2 for line in lines)


def test_a_realm_that_grew_too_far_gives_its_farthest_ground_back():
    home = np.zeros((10, 40), dtype=np.int64)
    home[:, 20:] = 1
    labels = home.copy()
    labels[:, 20:30] = 0
    dist = np.tile(np.arange(40, dtype=float), (10, 1))
    band = np.flatnonzero(np.ones(home.size, dtype=bool))
    usable = np.ones(home.shape, dtype=bool)
    info = cp._give_back(labels, home, dist.ravel(), band, usable)
    assert info["cells_given_back"] > 0
    for value in (0, 1):
        change = abs(int((labels == value).sum()) - int((home == value).sum()))
        assert change <= cp.AREA_TOLERANCE * int((home == value).sum())
    # The cells given back were the farthest grown: the realm stays whole.
    assert (labels[:, :20] == 0).all()


def test_roads_join_their_towns_and_bridge_or_ford_the_rivers_they_cross():
    frame = _frame(64)
    shape = (frame.h, frame.w)
    land = np.ones(shape, dtype=bool)
    land[:, 56:] = False
    river = np.zeros(shape, dtype=bool)
    river[:, 30] = True
    discharge = np.where(river, 900.0, 0.0)
    fields = {"land": land, "lake": np.zeros(shape, dtype=bool), "is_river": river,
              "discharge_mean_m3s": discharge, "elevation": np.full(shape, 200.0)}
    west, east = (32, 10), (32, 52)
    sites = {"t1": {"cell": west, "origin": (31.0, 9.0)},
             "t2": {"cell": east, "origin": (33.0, 51.0)}}

    def lonlat(cell):
        return cp._lonlat(frame, cell[0] + 0.5, cell[1] + 0.5)

    road = {"id": "road_1", "category": "roads", "kind": "spur", "endpoints": ["t1", "t2"],
            "segments": [[lonlat((30, 9)), lonlat((34, 30)), lonlat((30, 51))]]}
    railway = {"id": "rail_1", "category": "railways", "kind": "mainline",
               "endpoints": [], "segments": [[lonlat((10, 5)), lonlat((10, 50))]]}
    laid = cp.lay_routes([road, railway], frame, fields, sites, FACTOR)
    routes = {row["id"]: row for row in laid["routes"]}
    assert routes["road_1"]["from"] == "t1" and routes["road_1"]["to"] == "t2"
    start, end = routes["road_1"]["path"][0], routes["road_1"]["path"][-1]
    assert start == cp._fraction(frame, west[0] + 0.5, west[1] + 0.5)
    assert end == cp._fraction(frame, east[0] + 0.5, east[1] + 0.5)
    # The road crosses the river once, on a bridge: 4 * sqrt(900) = 120 m wide.
    crossings = [x for x in laid["crossings"] if x["route"] == "road_1"]
    assert [x["kind"] for x in crossings] == ["bridge"]
    assert crossings[0]["river_width_m"] == 120.0
    # A railway keeps its author's line.
    assert routes["rail_1"]["world_line_kept"] is True
    joined = cp.connections(laid["routes"], [road, railway], sites)
    assert joined["ends_on_frame"] == joined["ends_joined"] == 2


def test_a_generated_continent_keeps_its_borders_and_routes_and_leaves_the_world_alone(
        tmp_path, small_tiles):
    world = _saved_world(tmp_path)
    # Two realms on the continent, meeting across it.
    with np.load(world / "world_data.npz") as data:
        arrays = {name: data[name] for name in data.files}
    cols = np.indices(arrays["land"].shape)[1]
    arrays["realm"] = np.where(arrays["land"], np.where((cols >= 132) | (cols < 2), 0, 1),
                               -1).astype(np.int16)
    np.savez_compressed(world / "world_data.npz", **arrays)
    before = _hashes(world)
    record = gen.generate(str(world), 1, workers=1)
    places = record["generation"]["places"]
    assert places["algorithm"] == cp.PLACES_ALGORITHM
    assert cp.held(str(world), 1, record)
    assert places["proof"]["realm_area_largest_change"] <= cp.AREA_TOLERANCE
    assert "places_seconds" in record["generation"]["timings"]
    body = json.loads((world / "continents" / "1" / "standard" / cp.RECORD_NAME).read_text())
    assert body["borders"]["realm"]
    labels = cp.labels(str(world), 1, record)
    assert set(np.unique(labels["realm"])) >= {0, 1}
    # Generating again keeps them; the world is only read.
    again = gen.generate(str(world), 1, workers=1)
    assert again["generation"]["places"]["digest"] == places["digest"]
    assert _hashes(world) == before


def test_a_generated_continent_lays_the_road_between_its_towns(tmp_path, small_tiles,
                                                               monkeypatch):
    """The whole chain a built world takes: the world's towns in its summary,
    its road in the lore overlay, the continent generated, and the road laid
    on the fine ground from one town to the other."""
    import world.lore_map as lore_map
    world = _saved_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    # Two towns on the continent's western half (world cells of 2.5 degrees).
    summary["towns"] = [{"row": 30, "col": 3, "name": "Aster", "suitability": 0.6},
                        {"row": 39, "col": 10, "name": "Bryn", "suitability": 0.5}]
    (world / "world_summary.json").write_text(json.dumps(summary))

    def lonlat(row, col):
        return [-180.0 + (col + 0.5) * 2.5, 90.0 - (row + 0.5) * 2.5]

    road = {"id": "road_1", "category": "roads", "kind": "spur", "endpoints": ["t1", "t2"],
            "segments": [[lonlat(30, 3), lonlat(34, 6), lonlat(39, 10)]]}
    monkeypatch.setattr(lore_map, "build_lore_overlay",
                        lambda *_args, **_kw: {"features": [], "routes": [road]})
    record = gen.generate(str(world), 1, workers=1)
    proof = record["generation"]["places"]["proof"]
    assert proof["routes"] >= 1
    assert proof["ends_on_frame"] == proof["ends_joined"] == 2
    body = json.loads((world / "continents" / "1" / "standard" / cp.RECORD_NAME).read_text())
    laid = [row for row in body["routes"] if row["id"] == "road_1"]
    assert {(row["from"], row["to"]) for row in laid} == {("t1", "t2")}
    assert all(len(row["path"]) >= 2 for row in laid)
