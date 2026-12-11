"""Regional refinement follow-ups: realms, roads and city plans on the refined
ground, sculpting the refined ground, and the water rules the wider cohort
needed (world/regional_refinement.py, world/regional_refinement_places.py,
world/regional_sculpt.py).

The synthetic planet is the one tests/test_regional_refinement.py builds (a
domed continent with a ridge and coarse-routed rivers), given two realms
split by a straight line near the ridge, a road between a capital and a
seat, a salt pan and a dry wash.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
import pytest

from tests.test_regional_refinement import HEIGHT, SEED, WIDTH, _parent_fields
from world.storage import CACHE_DIRS
from world import regional_refinement as rr
from world import regional_refinement_geometry, regional_refinement_settings
from world import regional_refinement_places as places
from world import regional_sculpt as rs
from world.regional_projects import (
    _bounds,
    load_regional_projects,
    update_regional_projects,
)


def _cell(lat, lon):
    return int(90.0 - lat), int(lon + 180.0)


@pytest.fixture(scope="module")
def parent(tmp_path_factory):
    world = tmp_path_factory.mktemp("worlds") / "world_followups"
    world.mkdir()
    fields = _parent_fields()
    land = fields["land"]
    lat = 90.0 - (np.arange(HEIGHT) + 0.5)
    lon = -180.0 + (np.arange(WIDTH) + 0.5)
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    # Two realms split by a straight meridian two degrees east of the ridge
    # (which runs along lon = 0.4 lat): a border the ground does not follow.
    realm = np.where(land, np.where(lon2 < 2.0, 0, 1), -1).astype(np.int16)
    fields["realm"] = realm
    fields["canopy"] = np.where(land, 0.4, 0.0).astype(np.float32)
    fields["discharge_peak_m3s"] = (fields["discharge_mean_m3s"] * 3.0).astype(np.float32)
    # A salt pan: a small closed flat west of the ridge.
    pan = np.zeros(land.shape, bool)
    pan[_cell(-6.5, -14.5)[0]:_cell(-6.5, -14.5)[0] + 2, _cell(-6.5, -14.5)[1]:_cell(-6.5, -14.5)[1] + 2] = True
    fields["salt_pan"] = pan & land
    # Dry washes: the small rivers of the north-west, whose water the world
    # lost on the way (too little mean or flood flow to be drawn).
    dry = (fields["is_river"] & (fields["drainage_km2"] < 70000.0)
           & (lat2 > 3.0) & (lon2 < -8.0))
    fields["is_river"] = fields["is_river"] & ~dry
    fields["discharge_mean_m3s"] = np.where(dry, 0.5, fields["discharge_mean_m3s"]).astype(np.float32)
    fields["discharge_peak_m3s"] = np.where(dry, 1.5, fields["discharge_peak_m3s"]).astype(np.float32)
    np.savez_compressed(world / "world_data.npz", **fields)
    (world / "world_config.json").write_text(json.dumps({
        "seed": SEED, "width": WIDTH, "height": HEIGHT, "radius_km": 6100.0,
        "sea_level_m": 0.0, "lapse_rate_c_per_km": 6.2,
        "river_threshold_km2": 34000.0, "river_min_mean_discharge_m3s": 6.0,
        "river_min_peak_discharge_m3s": 18.0}))
    rivers = np.argwhere(fields["is_river"] & (fields["drainage_km2"] > 30000))
    row, col = (int(v) for v in rivers[len(rivers) // 2])
    capital = {"row": row, "col": col, "lat": 90.0 - (row + 0.5), "lon": -180.0 + (col + 0.5),
               "suitability": 0.9, "kind": "river town"}
    seat_row, seat_col = row + 5, col + 6
    assert land[seat_row, seat_col]
    seat = {"row": seat_row, "col": seat_col, "lat": 90.0 - (seat_row + 0.5),
            "lon": -180.0 + (seat_col + 0.5), "suitability": 0.7, "kind": "market town"}
    (world / "world_summary.json").write_text(json.dumps({
        "cradles": [capital], "secondary_centres": [seat], "towns": [],
        "names": {"cities": {"C1": "Fordham", "s1": "Ashby"}, "realms": {"C1": "Westmarch"}}}))
    (world / "world.json").write_text(json.dumps({"id": "world_followups", "name": "Followups"}))
    # The world's road between them, on its coarse lattice (cell corners, as
    # world/export.py writes them), running on past the seat off the map.
    line = [[capital["lon"] - 0.5, capital["lat"] + 0.5]]
    for step in range(1, 13):
        line.append([capital["lon"] - 0.5 + step * 0.5, capital["lat"] + 0.5 - step * 5 / 12])
    onward = [line[-1], [seat["lon"] + 4.0, seat["lat"] - 3.5], [seat["lon"] + 12.0, seat["lat"] - 9.0]]
    (world / "world_features.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": line},
         "properties": {"id": "road_1", "name": "Fordham–Ashby road", "type": "Road",
                        "route_class": "trunk", "endpoints": ["C1", "s1"], "length_km": 900.0}},
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": onward},
         "properties": {"id": "road_2", "name": "Ashby road", "type": "Road",
                        "route_class": "spur", "endpoints": ["s1", "C9"], "length_km": 1500.0}}]}))
    return world, fields, capital, seat


def _digest(world: Path) -> dict:
    out = {}
    for path in sorted(world.rglob("*")):
        relative = path.relative_to(world).as_posix()
        # Derived caches (world/storage.py CACHE_DIRS) are not the parent's
        # saved data; reading its ground may measure geosites into one.
        if (path.is_dir() or relative == "regional_projects.json"
                or relative.split("/", 1)[0] in CACHE_DIRS):
            continue
        out[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _project(world, lat, lon, radius_km=700):
    data = update_regional_projects(str(world), {
        "action": "create", "title": "Reach", "lat": lat, "lon": lon, "radius_km": radius_km})
    return next(row for row in data["projects"] if row["id"] == data["active_id"])


def test_realm_borders_follow_the_refined_ground_and_meet_the_world(parent):
    world, fields, _capital, _seat = parent
    # Over the ridge and the straight border beside it.
    result = rr.run(str(world), _bounds(0.0, 1.0, 700), 4)
    m = result["measurements"]["realms"]
    # The world's realms are kept: a border moves at most a parent cell.
    assert m["same_as_parent_cell_share"] >= 0.9
    assert m["border_offset_max_km"] <= 1.5 * m["parent_cell_km"]
    # And it moves onto the ground that divides the realms: the refined
    # border runs on a crest or a river more often than the world's cell
    # edges do, and more often than ground picked at random.
    assert m["refined_border_on_ridge_or_river_share"] > m["parent_border_on_ridge_or_river_share"]
    assert m["refined_border_on_ridge_or_river_share"] > m["chance_on_ridge_or_river_share"]
    # At the window's rim the realms are the world's, so borders leave the
    # window where the world's do.
    window, factor = result["window"], result["factor"]
    home = np.repeat(np.repeat(regional_refinement_geometry._take(fields, "realm", window, np.int64), factor, 0), factor, 1)
    rim = np.zeros(home.shape, bool)
    rim[:factor, :] = rim[-factor:, :] = rim[:, :factor] = rim[:, -factor:] = True
    land = result["land"]
    assert np.array_equal(result["realm"][rim & land], home[rim & land])


def test_roads_are_routed_again_between_the_same_places(parent):
    world, _fields, capital, seat = parent
    bounds = _bounds(capital["lat"], capital["lon"] + 3.0, 700)
    result = rr.run(str(world), bounds, 4)
    roads = result["roads"]
    assert roads and {road["id"] for road in roads} == {"road_1", "road_2"}
    ends = {(road["from"], road["to"]) for road in roads}
    # From the capital's refined site to the seat's; then from the seat on
    # to where the world's road leaves the window.
    assert ("C1", "s1") in ends and ("s1", "rim") in ends
    sites = result["settlements"]
    first = next(road for road in roads if road["from"] == "C1")
    assert first["coordinates"][0] == pytest.approx([sites["C1"]["lon"], sites["C1"]["lat"]], abs=1e-4)
    assert first["coordinates"][-1] == pytest.approx([sites["s1"]["lon"], sites["s1"]["lat"]], abs=1e-4)
    # The rim end is the exact point where the world's line crosses the
    # window's edge: the road entering the window stays joined to it.
    onward = next(road for road in roads if road["to"] == "rim")
    window = result["window"]
    y, x = places._to_fine(window, *onward["coordinates"][-1])
    height, width = result["elevation"].shape
    assert min(y, x, height - y, width - x) < 1e-3
    # Routed on the ground: cheaper than the world's straight line over the
    # same fine ground, and within its corridor.
    for road in roads:
        assert road["cost_ratio"] <= 1.0
        assert road["max_offset_km"] <= places.ROAD_CORRIDOR_CELLS * 4 * result["dy_km"] * 1.05
    measured = result["measurements"]["roads"]
    assert measured["pieces"] == len(roads) and measured["rim_ends"] >= 1


def test_a_refined_child_map_draws_realms_roads_and_city_plans(parent, tmp_path):
    from studio_routes.world_read import dispatch_world_read_route

    world, _fields, capital, _seat = parent
    copy = tmp_path / "world_copy"
    shutil.copytree(world, copy, ignore=shutil.ignore_patterns("regional_projects.json", regional_refinement_settings.CACHE_DIR))
    before = _digest(copy)
    project = _project(copy, capital["lat"], capital["lon"] + 3.0)
    # Unrefined, the child map already carries the world's roads to draw.
    assert [road["id"] for road in project["world_roads"]] == ["road_1", "road_2"]
    data = update_regional_projects(str(copy), {"action": "refine", "project_id": project["id"],
                                                "factor": 4})
    record = data["projects"][0]["refinement"]
    assert record["roads"] and record["city_plans"]
    plans = {plan["key"]: plan for plan in record["city_plans"]}
    assert set(plans) == {"C1", "s1"}
    # Each plan stands on the town's refined site.
    assert plans["C1"]["lat"] == pytest.approx(record["settlements"]["C1"]["lat"])
    query = {"lat": [str(project["center"]["lat"])], "lon": [str(project["center"]["lon"])],
             "radius_km": [str(project["radius_km"])], "project_id": [project["id"]]}
    route = f"/api/worlds/{copy.name}/region/image"
    realms = dispatch_world_read_route(route, query={**query, "view": ["realms"]},
                                       worlds_root=str(copy.parent))
    assert realms.status == 200 and realms.body[:4] == b"\x89PNG"
    plan = dispatch_world_read_route(route, query={**query, "city_plan": ["C1"]},
                                     worlds_root=str(copy.parent))
    assert plan.status == 200 and plan.body[:4] == b"\x89PNG"
    missing = dispatch_world_read_route(route, query={**query, "city_plan": ["t9"]},
                                        worlds_root=str(copy.parent))
    assert missing.status == 404
    # Cleared, the plan is drawn again to the same bytes.
    folder = Path(rr.refinement_dir(str(copy), project["id"], record["input_digest"]))
    shutil.rmtree(folder)
    again = dispatch_world_read_route(route, query={**query, "city_plan": ["C1"]},
                                      worlds_root=str(copy.parent))
    assert again.body == plan.body
    load_regional_projects(str(copy))
    assert _digest(copy) == before


def test_a_child_map_opened_on_a_realm_draws_its_refined_border(parent, tmp_path):
    world, _fields, capital, _seat = parent
    copy = tmp_path / "world_realm"
    shutil.copytree(world, copy, ignore=shutil.ignore_patterns("regional_projects.json", regional_refinement_settings.CACHE_DIR))
    # Since 9c133580 opening a world without saved divisions fills them in
    # and redraws its Compendium, whose realm pages name each capital, so the
    # realm carries the capital every generated realm has.
    (copy / "world_lore.json").write_text(json.dumps({"realms": [
        {"id": "realm_1", "name": "Westmarch", "capital": "Fordham",
         "provenance": {"realm_owner_id": 0}}]}))
    data = update_regional_projects(str(copy), {"action": "open_region", "region_id": "realm:realm_1"})
    project = data["projects"][0]
    world_rings = project["region_outline"]["rings"]
    data = update_regional_projects(str(copy), {"action": "refine", "project_id": project["id"],
                                                "factor": 2})
    outline = data["projects"][0]["region_outline"]
    assert outline["refined"] is True and outline["rings"] != world_rings


def test_sculpting_shapes_the_refined_ground_only(parent, tmp_path):
    world, _fields, capital, _seat = parent
    copy = tmp_path / "world_sculpt"
    shutil.copytree(world, copy, ignore=shutil.ignore_patterns("regional_projects.json", regional_refinement_settings.CACHE_DIR))
    before = _digest(copy)
    project = _project(copy, capital["lat"], capital["lon"] + 3.0, 600)
    stroke = {"tool": "raise", "radius_km": 60, "delta_m": 900, "strength": 1.0,
              "path": [[capital["lon"] + 2.0, capital["lat"]], [capital["lon"] + 4.0, capital["lat"]]]}
    # Sculpting needs a refinement to shape.
    with pytest.raises(ValueError):
        update_regional_projects(str(copy), {"action": "sculpt", "project_id": project["id"],
                                             "edit": stroke})
    data = update_regional_projects(str(copy), {"action": "refine", "project_id": project["id"], "factor": 4})
    project = data["projects"][0]
    folder = rr.refinement_dir(str(copy), project["id"], project["refinement"]["input_digest"])
    plain = rr._load_arrays(folder)
    data = update_regional_projects(str(copy), {"action": "sculpt", "project_id": project["id"],
                                                "edit": stroke})
    sculpted_project = data["projects"][0]
    assert len(sculpted_project["refined_edits"]) == 1
    assert not sculpted_project["refinement"]["stale"]
    assert sculpted_project["refinement"]["measurements"]["sculpted"]["strokes"] == 1
    sculpted = rr._cached_arrays(str(copy), sculpted_project)
    # The stroke's core rises by what was asked, and cools by the lapse rate.
    edit = rs.normalise_edit(stroke)
    box, weight = rs._weights(sculpted["window"], sculpted["elevation"].shape,
                              sculpted["dy_km"], sculpted["dx_km"], edit)
    core = np.zeros(sculpted["elevation"].shape, bool)
    core[box] = weight > 0.8
    rise = (sculpted["elevation"] - plain["elevation"])[core].mean()
    assert 700.0 < rise < 1100.0
    cooled = (sculpted["temperature_c"] - plain["temperature_c"])[core].mean()
    assert cooled == pytest.approx(-6.2 * rise / 1000.0, abs=0.6)
    # Undone, the refined ground is the refinement's own again, bit for bit.
    data = update_regional_projects(str(copy), {"action": "undo_sculpt", "project_id": project["id"]})
    undone = rr._cached_arrays(str(copy), data["projects"][0])
    for name in ("elevation", "is_river", "biome_id", "realm"):
        assert np.array_equal(undone[name], plain[name]), name
    # The world never changed.
    assert _digest(copy) == before

    # After a world rebuild the refinement is stale; the strokes are kept,
    # and refining again lays them on the new refined ground.
    update_regional_projects(str(copy), {"action": "sculpt", "project_id": project["id"],
                                         "edit": stroke})
    path = copy / "world_data.npz"
    path.write_bytes(path.read_bytes())
    stale = load_regional_projects(str(copy))["projects"][0]
    assert stale["refinement"]["stale"] is True and len(stale["refined_edits"]) == 1
    with pytest.raises(ValueError):
        update_regional_projects(str(copy), {"action": "sculpt", "project_id": project["id"],
                                             "edit": stroke})
    data = update_regional_projects(str(copy), {"action": "refine", "project_id": project["id"],
                                                "factor": 4})
    again = data["projects"][0]
    assert again["refinement"]["stale"] is False
    assert again["refinement"]["edit_count"] == 1
    assert np.array_equal(rr._cached_arrays(str(copy), data["projects"][0])["elevation"], sculpted["elevation"])
    # A stroke that is not one is refused, and clearing takes them all.
    with pytest.raises(ValueError):
        update_regional_projects(str(copy), {"action": "sculpt", "project_id": project["id"],
                                             "edit": {**stroke, "tool": "melt"}})
    data = update_regional_projects(str(copy), {"action": "clear_sculpt", "project_id": project["id"]})
    assert "refined_edits" not in data["projects"][0]


def test_salt_pans_are_kept_and_dry_washes_stay_dry(parent):
    world, _fields, _capital, _seat = parent
    row, col = _cell(-6.5, -14.5)
    lat, lon = 90.0 - (row + 1.0), -180.0 + (col + 1.0)
    result = rr.run(str(world), _bounds(lat, lon, 700), 4)
    water = result["measurements"]["water"]
    assert 0.6 <= water["salt_pan_area_ratio"] <= 1.6
    # No river is drawn across a pan: rivers end on it.
    assert not (result["is_river"] & result["salt_pan"]).any()
    # A catchment the world lost its water in is not drawn as a river.
    result = rr.run(str(world), _bounds(12.0, -16.0, 700), 4)
    water = result["measurements"]["water"]
    assert water["dry_wash_cells"] > 0
    assert water["dry_washes_drawn_share"] <= 0.2


def test_the_follow_ups_are_reproducible(parent):
    world, _fields, capital, _seat = parent
    bounds = _bounds(capital["lat"], capital["lon"] + 3.0, 600)
    stroke = rs.normalise_edit({"tool": "lower", "radius_km": 40, "delta_m": 400,
                                "path": [[capital["lon"] + 3.0, capital["lat"]]]})
    first = rr.run(str(world), bounds, 4, edits=[stroke])
    second = rr.run(str(world), bounds, 4, edits=[stroke])
    for name in ("elevation", "realm", "is_river", "salt_pan"):
        assert np.array_equal(first[name], second[name]), name
    assert first["roads"] == second["roads"]
    assert first["measurements"] == second["measurements"]


def test_strokes_are_normalised_and_bounded():
    edit = rs.normalise_edit({"tool": "raise", "radius_km": 1e9, "delta_m": -5,
                              "path": [[190.0, 10.0], [200.0, 95.0]]})
    assert edit["radius_km"] == rs.MAX_RADIUS_KM
    assert edit["delta_m"] == 1.0
    assert edit["path"] == [[-170.0, 10.0], [-160.0, 90.0]]
    assert rs.normalise_edits([edit, {"tool": "nope"}, "x"]) == [edit]
    assert rs.digest([]) == "" and rs.digest([edit]) == rs.digest([dict(edit)])
    with pytest.raises(ValueError):
        rs.normalise_edit({"tool": "raise", "radius_km": 5, "path": [[float("nan"), 0.0]]})
