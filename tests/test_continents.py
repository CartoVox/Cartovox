"""Continents: saved labels, frames, island membership, records and routes
(docs/continent-maps.md, phase C1)."""

import json
import math
import os

import numpy as np
import pytest

from world import continents as cn
from world.analysis import label_components
from world.coast_metrics import components
from world.sphere import Grid

RADIUS = 6100.0


def _labelled_world():
    """A 72 x 36 world: a continent across the date line, a south polar cap
    and four islands. Returns grid, land, crust, plate, realm."""
    grid = Grid(72, 36, RADIUS)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[10:21, 66:] = True          # the date-line continent, west half
    land[10:21, :9] = True           # ... and east half
    land[33:, :] = True              # the south polar cap
    land[22, 3] = True               # an island beside the date-line continent
    land[4, 40] = True               # a lone island far from both
    land[30, 30] = True              # an island off the polar cap
    land[22, 12] = True              # another island off the date-line continent
    crust = np.zeros((grid.h, grid.w), dtype=bool)
    crust[9:24, 64:] = True
    crust[9:24, :10] = True          # the date-line continent's shelf takes in (22, 3)
    plate = np.zeros((grid.h, grid.w), dtype=np.int16)
    plate[25:, :] = 1                # the polar cap's plate, and (30, 30) on it
    plate[:9, :] = 2                 # the lone island's plate
    plate[22, 12] = 3                # an island on a plate of its own
    realm = np.full((grid.h, grid.w), -1, dtype=np.int16)
    realm[10:21, 66:] = 0
    realm[10:21, :9] = 0
    realm[22, 12] = 0                # held by the date-line continent's realm
    return grid, land, crust, plate, realm


def _rows(grid, labels, order=None):
    """The summary's landmass rows as write_worldbook numbers them."""
    from world.analysis import LANDMASS_LIST_MIN_AREA_KM2, numbered
    _lab, comps = label_components(grid, labels > 0, min_area_km2=LANDMASS_LIST_MIN_AREA_KM2)
    rank_of = {id(c): rank + 1 for rank, c in enumerate(comps)}
    return [{"rank": number, "label": rank_of[id(c)], "area_km2": c["area_km2"]}
            for number, c in numbered(comps, order)]


def test_labels_are_label_components_ranked_by_area():
    rng = np.random.default_rng(4)
    for shape in ((18, 36), (36, 72)):
        grid = Grid(shape[1], shape[0], RADIUS)
        land = rng.random(shape) < 0.45
        land[:, 0] = land[:, -1] = True      # land across the date line
        land[0] = True                       # a polar row
        labels = cn.landmass_labels(grid, land)
        assert labels.dtype == np.uint16
        assert np.array_equal(labels > 0, land)
        lab, comps = label_components(grid, land)
        for rank, comp in enumerate(comps):
            cells = comp["cells"]
            assert set(labels[cells[:, 0], cells[:, 1]].tolist()) == {rank + 1}
        # Independently: the pieces a union-find finds, four-connected and
        # wrapping in longitude, are exactly the labels.
        pieces = components(land)
        assert len(np.unique(labels[land])) == int(pieces.max()) + 1
        east = land & np.roll(land, -1, axis=1)
        assert np.array_equal(labels[east], np.roll(labels, -1, axis=1)[east])
        south = land[:-1] & land[1:]
        assert np.array_equal(labels[:-1][south], labels[1:][south])
        areas = [grid.cell_area_km2[labels == k].sum() for k in range(1, len(comps) + 1)]
        assert areas == sorted(areas, reverse=True)


def test_longitude_bounds_cross_the_date_line_and_encircle_the_pole():
    grid, land, *_ = _labelled_world()
    labels = cn.landmass_labels(grid, land)
    rows = _rows(grid, labels)
    bounds = {row["number"]: row for row in cn.continent_bounds(grid, labels, rows)}
    assert set(bounds) == {1, 2}
    across = next(row for row in bounds.values() if not row["encircles"])
    assert across["crosses_date_line"]
    assert (across["west"], across["east"], across["lon_span_deg"]) == (150.0, -135.0, 75.0)
    assert (across["north"], across["south"]) == (40.0, -15.0)
    cap = next(row for row in bounds.values() if row["encircles"])
    assert (cap["west"], cap["east"], cap["lon_span_deg"]) == (-180.0, 180.0, 360.0)
    assert cap["south"] == -90.0 and cap["centroid_lat"] == pytest.approx(-90.0)


def test_continent_numbers_follow_the_kept_feature_order():
    grid, land, *_ = _labelled_world()
    labels = cn.landmass_labels(grid, land)
    swapped = _rows(grid, labels, order=[1, 0])
    bounds = cn.continent_bounds(grid, labels, swapped)
    # Number 1 names the second-largest landmass, so its cells carry label 2.
    assert [(row["number"], row["label"]) for row in bounds] == [(1, 2), (2, 1)]
    assert bounds[0]["area_km2"] < bounds[1]["area_km2"]
    assert cn.number_labels(swapped)[1] == 2


def test_detail_levels_follow_the_plan_table():
    # Fine and Finest are nested steps of the level above (about 3.5 and
    # 1.7 km cells on every tier), each at least twice as fine.
    table = {720: (4, 8, 16), 360: (8, 16, 32), 180: (8, 32, 64)}
    for height, factors in table.items():
        grid = Grid(height * 2, height, 6371.0)
        assert tuple(cn.level_factor(grid, level) for level in cn.LEVEL_ORDER) == factors
    # A fine imported grid is never made coarser than itself, and each finer
    # level still halves its cells.
    fine_grid = Grid(8192, 4096, 6371.0)
    assert [cn.level_factor(fine_grid, level) for level in cn.LEVEL_ORDER] == [1, 2, 4]


def _neighbour_km(frame):
    from world.frames import _great_circle_km
    lat, lon = frame.lat_deg, frame.lon_deg
    across = _great_circle_km(lat[:, :-1], lon[:, :-1], lat[:, 1:], lon[:, 1:], frame.radius_km)
    down = _great_circle_km(lat[:-1], lon[:-1], lat[1:], lon[1:], frame.radius_km)
    return across, down


@pytest.mark.parametrize("which", ["date line", "polar"])
def test_frames_have_no_seam_and_hold_their_land_with_the_sea_margin(which):
    grid, land, *_ = _labelled_world()
    labels = cn.landmass_labels(grid, land)
    rows = _rows(grid, labels)
    bounds = cn.continent_bounds(grid, labels, rows)
    row = next(r for r in bounds if r["encircles"] == (which == "polar"))
    frames = cn.frame_landmass_levels(grid, labels, row["label"])
    standard = frames["standard"].frame
    assert np.isfinite(standard.lat_deg).all() and np.isfinite(standard.lon_deg).all()
    across, down = _neighbour_km(standard)
    # No seam (no jump between neighbours) and no degenerate row (no row
    # whose cells collapse together): every step is near one cell.
    for steps in (across, down):
        assert steps.max() < 1.6 * standard.cell_km
        assert steps.min() > 0.6 * standard.cell_km
    # Every cell of the continent lies inside, at least the margin from the
    # edge and from the reach.
    r, c = np.nonzero(labels == row["label"])
    x, y = standard.forward_km(grid.lat2d_deg[r, c], grid.lon2d_deg[r, c])
    assert np.hypot(x, y).max() <= frames["standard"].reach_km - cn.SEA_MARGIN_KM + 1e-6
    assert (x - standard.x_min_km).min() >= cn.SEA_MARGIN_KM
    assert (standard.x_min_km + standard.w * standard.cell_km - x).min() >= cn.SEA_MARGIN_KM
    assert (standard.y_max_km - y).max() <= standard.h * standard.cell_km - cn.SEA_MARGIN_KM
    assert (standard.y_max_km - y).min() >= cn.SEA_MARGIN_KM
    # Every land cell in the frame is on a listed tile, at every level, and
    # every level shares the extent, so finer cells nest in coarser ones.
    for cf in frames.values():
        f = cf.frame
        assert (f.x_min_km, f.y_max_km) == (standard.x_min_km, standard.y_max_km)
        assert f.w * f.cell_km == pytest.approx(standard.w * standard.cell_km)
        listed = {(t["row"], t["col"]) for t in cf.tiles}
        lr, lc = np.nonzero(land)
        fx, fy = f.fractions(grid.lat2d_deg[lr, lc], grid.lon2d_deg[lr, lc])
        inside = (fx >= 0) & (fx < 1) & (fy >= 0) & (fy < 1)
        held = {(int(v * f.h) // cn.TILE_CELLS, int(u * f.w) // cn.TILE_CELLS)
                for u, v in zip(fx[inside], fy[inside])}
        assert held <= listed
        for tile in cf.tiles:
            r0, r1, c0, c1 = tile["core"]
            h0, h1, g0, g1 = tile["halo"]
            assert r1 - r0 <= cn.TILE_CELLS and c1 - c0 <= cn.TILE_CELLS
            assert h0 == max(r0 - cn.HALO_CELLS, 0) and h1 == min(r1 + cn.HALO_CELLS, f.h)
            assert g0 == max(c0 - cn.HALO_CELLS, 0) and g1 == min(c1 + cn.HALO_CELLS, f.w)


def test_a_supercontinent_frame_keeps_the_far_corners_out_of_its_reach():
    # Land round more than half the equator: the frame's corners come near
    # the centre's antipode, where the projection spreads into a circle.
    grid = Grid(72, 36, RADIUS)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[12:24, 4:46] = True
    land[4:12, 4:8] = True
    land[24:32, 42:46] = True
    labels = cn.landmass_labels(grid, land)
    cf = cn.frame_landmass(grid, labels, 1)
    f = cf.frame
    assert not np.isfinite(f.lat_deg).all()
    inside = cf.inside()
    assert np.isfinite(f.lat_deg[inside]).all()
    lat, lon = f.lat_deg.copy(), f.lon_deg.copy()
    lat[~inside] = np.nan
    from world.frames import _great_circle_km
    across = _great_circle_km(lat[:, :-1], lon[:, :-1], lat[:, 1:], lon[:, 1:], f.radius_km)
    down = _great_circle_km(lat[:-1], lon[:-1], lat[1:], lon[1:], f.radius_km)
    # Within the reach the cells keep their area and stay within a factor of
    # two of square; the stretch past it is never built.
    for steps in (across, down):
        assert np.nanmax(steps) < 2.0 * f.cell_km and np.nanmin(steps) > 0.5 * f.cell_km
    # Every tile listed holds some cell within the reach.
    for tile in cf.tiles:
        r0, r1, c0, c1 = tile["core"]
        assert cf.inside(slice(r0, r1), slice(c0, c1)).any()


def test_an_island_belongs_by_crust_plate_or_realm_to_its_nearest_continent():
    grid, land, crust, plate, realm = _labelled_world()
    labels = cn.landmass_labels(grid, land)
    rows = _rows(grid, labels)
    bounds = cn.continent_bounds(grid, labels, rows)
    numbers = {row["label"]: row["number"] for row in bounds}
    across = next(row["number"] for row in bounds if not row["encircles"])
    cap = next(row["number"] for row in bounds if row["encircles"])
    found = cn.island_membership(grid, labels, numbers, crust=crust, plate=plate, realm=realm)

    def at(r, c):
        return found[int(labels[r, c])]

    assert at(22, 3) == {**at(22, 3), "nearest": across, "member": True}
    assert "crust" in at(22, 3)["reasons"]
    assert at(30, 30)["nearest"] == cap and at(30, 30)["reasons"] == ["plate"]
    assert at(22, 12)["nearest"] == across and at(22, 12)["reasons"] == ["realm"]
    lone = at(4, 40)
    assert not lone["member"] and lone["reasons"] == []
    assert lone["distance_km"] > 1000


def _saved_world(root, name="world_c1"):
    """A saved world folder holding what the continents read."""
    grid, land, crust, plate, realm = _labelled_world()
    labels = cn.landmass_labels(grid, land)
    rows = _rows(grid, labels)
    world = root / name
    world.mkdir(parents=True)
    np.savez_compressed(world / "world_data.npz", elevation=np.where(land, 500.0, -3000.0).astype(np.float32),
                        land=land, landmass_id=labels, continental_crust=crust,
                        plate_id=plate, realm=realm)
    bounds = cn.continent_bounds(grid, labels, rows)
    summary = {"landmasses": rows, "continent_bounds": bounds,
               "names": {"continents": {"L1": "Ostmark", "L2": "Ysmere"}}}
    (world / "world_summary.json").write_text(json.dumps(summary))
    (world / "world_config.json").write_text(json.dumps({"radius_km": RADIUS}))
    (world / "world.json").write_text(json.dumps({"id": name, "active_revision": "r0002"}))
    return world


def test_records_are_a_derived_cache_written_again_byte_for_byte(tmp_path):
    world = _saved_world(tmp_path)
    listed = cn.list_continents(str(world))
    assert [c["name"] for c in listed["continents"]] == ["Ostmark", "Ysmere"]
    path = world / "continents" / "1" / "continent.json"
    first = path.read_bytes()
    record = json.loads(first)
    assert record["status"] == "not_generated"
    assert record["algorithm"] == cn.ALGORITHM
    assert record["world"]["revision"] == "r0002"
    assert record["world"]["generation_digest"] == listed["generation_digest"]
    assert record["levels"]["standard"]["tiles"]
    for continent in listed["continents"]:
        assert set(continent["levels"]) == set(cn.LEVEL_ORDER)
        assert continent["levels"]["standard"]["estimate"]["estimated"] is True
    import shutil
    shutil.rmtree(world / "continents")
    cn._ANALYSES.clear()
    cn.continent_record(str(world), 1)
    assert path.read_bytes() == first
    from world.storage import classify_path
    assert classify_path("continents/1/continent.json") == "derived_cache"
    # A rename reaches the listing though the arrays are unchanged.
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["continents"]["L1"] = "Ostmarch"
    (world / "world_summary.json").write_text(json.dumps(summary))
    assert cn.list_continents(str(world))["continents"][0]["name"] == "Ostmarch"


def test_listing_recovers_a_saved_continents_canonical_name_from_the_registry(tmp_path):
    world = _saved_world(tmp_path)
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    del summary["names"]["continents"]["L1"]
    summary_path.write_text(json.dumps(summary))
    assert cn.list_continents(str(world))["continents"][0]["name"] is None

    registry = {"records": [
        {"type": "continents", "feature_id": "L1", "canonical": "Ostmarch"},
        {"type": "continents", "feature_id": "L9", "canonical": "Retired"},
    ]}
    (world / "name_registry.json").write_text(json.dumps(registry))
    rows = cn.list_continents(str(world))["continents"]
    assert [(row["id"], row["name"]) for row in rows] == [("L1", "Ostmarch"), ("L2", "Ysmere")]
    assert json.loads(summary_path.read_text()) == summary


def test_status_reads_generated_and_out_of_date_from_the_record(tmp_path):
    from world.continent_generation import TERRAIN_ALGORITHM
    world = _saved_world(tmp_path)
    record = cn.continent_record(str(world), 2)
    path = world / "continents" / "2" / "continent.json"
    built = {**record, "generation": {"algorithm": TERRAIN_ALGORITHM}}
    path.write_text(json.dumps({**built, "status": "generated"}))
    assert cn.continent_record(str(world), 2)["status"] == "generated"
    path.write_text(json.dumps({**built, "status": "partial"}))
    assert cn.continent_record(str(world), 2)["status"] == "partial"
    # Tiles built by other rules read out of date.
    path.write_text(json.dumps({**built, "status": "generated",
                                "generation": {"algorithm": "continent-terrain-0"}}))
    assert cn.continent_record(str(world), 2)["status"] == "out_of_date"
    stale = {**built, "status": "generated",
             "world": {**record["world"], "generation_digest": "0" * 64}}
    path.write_text(json.dumps(stale))
    assert cn.continent_record(str(world), 2)["status"] == "out_of_date"
    # Generated work is never written over by a read.
    assert json.loads(path.read_text())["world"]["generation_digest"] == "0" * 64


def test_the_routes_answer_list_record_unknown_and_unlabelled_worlds(tmp_path):
    from studio_routes.world_read import dispatch_world_read_route
    world = _saved_world(tmp_path)

    def get(path):
        return dispatch_world_read_route(path, query={}, worlds_root=str(tmp_path))

    listed = get("/api/worlds/world_c1/continents")
    assert listed.status == 200
    first = listed.body["continents"][0]
    assert {"number", "name", "area_km2", "bounds", "levels", "status",
            "island_views"} <= set(first)
    assert {"width", "height", "tile_count", "estimate"} <= set(first["levels"]["standard"])
    json.dumps(listed.body)
    one = get("/api/worlds/world_c1/continents/2")
    assert one.status == 200 and one.body["continent"]["number"] == 2
    assert get("/api/worlds/world_c1/continents/9").status == 404
    assert get("/api/worlds/world_c1/continents/L1").status == 404
    # A world made before continent maps is told to update.
    old = _saved_world(tmp_path, "world_old")
    with np.load(old / "world_data.npz") as saved:
        arrays = {name: saved[name] for name in saved.files if name != cn.LANDMASS_FIELD}
    np.savez_compressed(old / "world_data.npz", **arrays)
    answer = get("/api/worlds/world_old/continents")
    # Told quietly: the World map reads the listing ahead of every zoom.
    assert answer.status == 200 and answer.body["needs_update"] is True
    assert answer.body["continents"] == []
    assert not os.path.exists(old / "continents")


def test_nearby_islands_extend_the_frame_but_distant_members_keep_their_views(tmp_path):
    world = _saved_world(tmp_path)
    analysis = cn.analyse(str(world))
    grid, labels = analysis["grid"], analysis["labels"]
    number = analysis["membership"][int(labels[22, 3])]["nearest"]
    coast = cn._find(analysis, number)
    island = int(labels[22, 3])
    distant = int(labels[22, 12])
    original = cn.frame_landmass(grid, labels, coast["label"])
    assert cn.in_frame(grid, original, labels).get(island, {}).get("inside", 0) == 0
    assert coast["in_frame"][island]["inside"] == coast["in_frame"][island]["cells"]
    record = cn.continent_record(str(world), number)
    assert distant in {item["label"] for item in record["island_views"]}
    assert island not in {item["label"] for item in record["island_views"]}

    corners = cn._corners(grid, *np.nonzero(labels == island))
    for detail in coast["frames"].values():
        frame = detail.frame
        x, y = frame.forward_km(*corners)
        assert (x >= frame.x_min_km + cn.SEA_MARGIN_KM).all()
        assert (x <= frame.x_min_km + frame.w * frame.cell_km - cn.SEA_MARGIN_KM).all()
        assert (y <= frame.y_max_km - cn.SEA_MARGIN_KM).all()
        assert (y >= frame.y_max_km - frame.h * frame.cell_km + cn.SEA_MARGIN_KM).all()
        assert (np.hypot(x, y) <= detail.reach_km - cn.SEA_MARGIN_KM + 1e-7).all()


def test_old_tiles_keep_their_geometry_until_the_new_frame_is_built(tmp_path):
    from world.continent_generation import TERRAIN_ALGORITHM, generated_fields
    from world.continent_views import describe

    world = _saved_world(tmp_path)
    analysis = cn.analyse(str(world))
    continent = cn._find(analysis, 1)
    old = cn.frame_landmass(analysis["grid"], analysis["labels"], continent["label"])
    current = cn.continent_record(str(world), 1)
    assert old.frame.shape != continent["frames"]["standard"].frame.shape
    prior = {**current, "algorithm": "continent-frame-2", "status": "generated",
             "frame": cn.frame_description(old),
             "levels": {**current["levels"], "standard": {**old.describe(), "tiles": old.tiles}},
             "generation": {"algorithm": TERRAIN_ALGORITHM}}
    path = world / "continents" / "1" / "continent.json"
    path.write_text(json.dumps(prior))

    view = describe(str(world), 1)
    assert view["status"] == "out_of_date"
    assert view["frame"]["width"] == old.frame.w
    assert generated_fields(str(world), 1, ["land"])["land"].shape == old.frame.shape
    assert json.loads(path.read_text()) == prior
    path.write_text(json.dumps({**current, "status": "generated", "generation": prior["generation"]}))
    assert describe(str(world), 1)["frame"]["width"] == current["levels"]["standard"]["width"]


def _far_island_world():
    """A 360 x 180 world: a continent with a long peninsula, a neighbouring
    continent to its west and a far island (not near the continent) that the
    corner of the continent's frame would cut."""
    grid = Grid(360, 180, RADIUS)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[70:90, 170:190] = True      # the continent
    land[70:72, 190:215] = True      # ... and its peninsula east
    land[65:95, 140:168] = True      # the neighbouring continent, two cells west
    land[91:97, 214:220] = True      # the far island past the south-east corner
    return grid, land


def test_a_far_island_on_the_frame_edge_is_taken_in_whole_but_a_neighbour_is_not(tmp_path, monkeypatch):
    grid, land = _far_island_world()
    labels = cn.landmass_labels(grid, land)
    rows = _rows(grid, labels)
    world = tmp_path / "world_far_island"
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", land=land, landmass_id=labels,
                        elevation=np.where(land, 500.0, -3000.0).astype(np.float32))
    summary = {"landmasses": rows, "continent_bounds": cn.continent_bounds(grid, labels, rows)}
    (world / "world_summary.json").write_text(json.dumps(summary))
    (world / "world_config.json").write_text(json.dumps({"radius_km": RADIUS}))
    (world / "world.json").write_text(json.dumps({"id": world.name, "active_revision": "r0001"}))

    mainland, neighbour, island = (int(labels[80, 180]), int(labels[80, 150]), int(labels[94, 217]))
    analysis = cn.analyse(str(world))
    assert {c["label"] for c in analysis["continents"]} == {mainland, neighbour}
    entry = analysis["membership"][island]
    assert entry["distance_km"] > cn.NEARBY_ISLAND_KM + cn.world_cell_km(grid)
    continent = next(c for c in analysis["continents"] if c["label"] == mainland)

    # The mainland's own frame cuts the island and the neighbour.
    old = cn.frame_landmass(grid, labels, mainland)
    seen = cn.in_frame(grid, old, labels)
    assert 0 < seen[island]["inside"] < seen[island]["cells"]
    assert 0 < seen[neighbour]["inside"] < seen[neighbour]["cells"]

    # The settled frame holds the island whole, a World cell clear of the
    # edge, and still only part of the neighbour.
    seen = continent["in_frame"]
    assert seen[island]["inside"] == seen[island]["cells"]
    assert 0 < seen[neighbour]["inside"] < seen[neighbour]["cells"]
    clear = cn._edge_clearance_km(grid) - 1e-6
    corners = cn._corners(grid, *np.nonzero(labels == island))
    for detail in continent["frames"].values():
        assert detail.cut_islands == []
        frame = detail.frame
        x, y = frame.forward_km(*corners)
        assert (x >= frame.x_min_km + clear).all()
        assert (x <= frame.x_min_km + frame.w * frame.cell_km - clear).all()
        assert (y <= frame.y_max_km - clear).all()
        assert (y >= frame.y_max_km - frame.h * frame.cell_km + clear).all()
        assert (np.hypot(x, y) <= detail.reach_km - clear + 1e-7).all()
    record = cn.continent_record(str(world), continent["number"])
    assert record["algorithm"] == "continent-frame-5"
    rows_in_frame = {row["label"]: row for row in record["landmasses_in_frame"]}
    assert rows_in_frame[island]["whole"] and not rows_in_frame[neighbour]["whole"]
    assert rows_in_frame[neighbour]["continent"] is not None

    # With no rounds left the island stays cut and the frame says so.
    monkeypatch.setattr(cn, "WHOLE_ISLAND_ROUNDS", 0)
    capped = cn.frame_landmass_levels(grid, labels, mainland, ("standard",),
                                      continents=[mainland, neighbour])["standard"]
    assert capped.cut_islands == [island]


def _save(tmp_path, name, grid, land):
    labels = cn.landmass_labels(grid, land)
    rows = _rows(grid, labels)
    world = tmp_path / name
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", land=land, landmass_id=labels,
                        elevation=np.where(land, 500.0, -3000.0).astype(np.float32))
    summary = {"landmasses": rows, "continent_bounds": cn.continent_bounds(grid, labels, rows)}
    (world / "world_summary.json").write_text(json.dumps(summary))
    (world / "world_config.json").write_text(json.dumps({"radius_km": RADIUS}))
    (world / "world.json").write_text(json.dumps({"id": world.name, "active_revision": "r0001"}))
    return world, labels


def _edge_cells(grid, frame, rows, cols):
    """Cells whose centre is inside ``frame`` while a corner lies outside."""
    out = []
    w_km, h_km = frame.w * frame.cell_km, frame.h * frame.cell_km
    for r in rows:
        for c in cols:
            x, y = frame.forward_km(*cn._corners(grid, np.array([r]), np.array([c])))
            cx, cy = frame.forward_km(np.array([grid.lat2d_deg[r, c]]),
                                      np.array([grid.lon2d_deg[r, c]]))
            centre_in = (0 <= cx[0] - frame.x_min_km < w_km
                         and 0 <= frame.y_max_km - cy[0] < h_km)
            corner_out = ((x < frame.x_min_km) | (x > frame.x_min_km + w_km)
                          | (y > frame.y_max_km) | (y < frame.y_max_km - h_km)).any()
            if centre_in and corner_out:
                out.append((r, c))
    return out


def _held_clear(grid, labels, island, detail):
    """Whether every corner of the island is a World cell inside the frame."""
    clear = cn._edge_clearance_km(grid) - 1e-6
    frame = detail.frame
    x, y = frame.forward_km(*cn._corners(grid, *np.nonzero(labels == island)))
    return bool((x >= frame.x_min_km + clear).all()
                and (x <= frame.x_min_km + frame.w * frame.cell_km - clear).all()
                and (y <= frame.y_max_km - clear).all()
                and (y >= frame.y_max_km - frame.h * frame.cell_km + clear).all())


def _left_out(grid, labels, island, detail):
    """Whether no corner of the island is inside the frame."""
    frame = detail.frame
    x, y = frame.forward_km(*cn._corners(grid, *np.nonzero(labels == island)))
    return bool(((x < frame.x_min_km) | (x > frame.x_min_km + frame.w * frame.cell_km)
                 | (y > frame.y_max_km) | (y < frame.y_max_km - frame.h * frame.cell_km)).all())


def test_an_island_whose_centres_are_all_inside_but_whose_cells_cross_the_edge_is_taken_whole(tmp_path):
    """The browser world's smallest continent drew an island sliced at its
    west edge though every one of its cell centres lay in the frame
    (continent-frame-5): an island is cut by its cell edges, not centres."""
    grid, land = _far_island_world()
    land[91:97, 214:220] = False
    mainland_only = cn.landmass_labels(grid, land)
    nominal = cn.frame_landmass(grid, mainland_only, int(mainland_only[80, 180]))
    found = _edge_cells(grid, nominal.frame, range(92, 100), range(196, 212))
    assert found, "no cell straddles the frame's south edge with its centre inside"
    r, c = found[0]
    land[r - 1:r + 1, c:c + 2] = True
    world, labels = _save(tmp_path, "world_edge_island", grid, land)
    island = int(labels[r, c])
    analysis = cn.analyse(str(world))
    assert analysis["membership"][island]["distance_km"] > cn.NEARBY_ISLAND_KM + cn.world_cell_km(grid)
    continent = next(x for x in analysis["continents"] if x["label"] == int(labels[80, 180]))

    # Counted by centres, the nominal frame held the island whole: the bug.
    seen = cn.in_frame(grid, nominal, labels)
    assert seen[island]["inside"] == seen[island]["cells"]
    assert island in cn._edge_islands(
        cn._island_corners(grid, labels, nominal.frame.lat0, nominal.frame.lon0,
                           {int(labels[80, 180]), int(labels[80, 150])}),
        (nominal.frame.x_min_km, nominal.frame.x_min_km + nominal.frame.w * nominal.frame.cell_km,
         nominal.frame.y_max_km - nominal.frame.h * nominal.frame.cell_km, nominal.frame.y_max_km),
        nominal.reach_km, 0.0)
    # The settled frame keeps it whole, clear of the edge, at every level.
    for detail in continent["frames"].values():
        assert detail.cut_islands == []
        assert _held_clear(grid, labels, island, detail)


def test_an_island_just_past_the_edge_is_left_out_and_the_land_keeps_its_sea(tmp_path):
    """The nearer move wins: a long island whose coast runs just past the
    edge (its drawn coast would touch it) is left out, the edge stopping a
    World cell short of it, and the mainland keeps at least
    MIN_SEA_MARGIN_KM of sea on that side."""
    grid, land = _far_island_world()
    land[91:97, 214:220] = False
    mainland = cn.landmass_labels(grid, land)
    label = int(mainland[80, 180])
    nominal = cn.frame_landmass(grid, mainland, label)
    found = _edge_cells(grid, nominal.frame, range(92, 100), range(196, 212))
    assert found
    r, c = found[0]
    land[r + 1:r + 13, c:c + 3] = True   # from the row below the edge, twelve rows south
    world, labels = _save(tmp_path, "world_long_island", grid, land)
    island = int(labels[r + 1, c])
    analysis = cn.analyse(str(world))
    assert analysis["membership"][island]["distance_km"] > cn.NEARBY_ISLAND_KM + cn.world_cell_km(grid)
    neighbour = int(labels[80, 150])
    box = (nominal.frame.x_min_km, nominal.frame.x_min_km + nominal.frame.w * nominal.frame.cell_km,
           nominal.frame.y_max_km - nominal.frame.h * nominal.frame.cell_km, nominal.frame.y_max_km)
    corners = cn._island_corners(grid, labels, nominal.frame.lat0, nominal.frame.lon0,
                                 {label, neighbour})
    assert island in cn._edge_islands(corners, box, nominal.reach_km, cn._edge_clearance_km(grid))
    continent = next(x for x in analysis["continents"] if x["label"] == label)
    mainland_corners = cn._corners(grid, *np.nonzero(labels == label))
    for detail in continent["frames"].values():
        assert detail.cut_islands == []
        assert _left_out(grid, labels, island, detail)
        frame = detail.frame
        _x, y = frame.forward_km(*mainland_corners)
        south = frame.y_max_km - frame.h * frame.cell_km
        assert float(y.min()) - south >= cn.MIN_SEA_MARGIN_KM - 1e-6
        assert float(y.min()) - south < cn.SEA_MARGIN_KM
