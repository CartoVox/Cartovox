"""Author regions become the world's realms, and the atlas can follow them.

A tester, verbatim: "I have created region borders on the create page but
when simulated, the region borders, names, and capitals are completely
ignored". Measured on seed 991 at Sketch, through the routes the app uses:

* Borders drawn on the canvas with capitals, and the same realms also named
  on the Realm roster (which rides along with every Create
  generation): 0 of 2 borders held, neither name nor capital anywhere. The
  drawn realm was dropped as a duplicate of the brief's, and the brief's
  entry had no homeland, so no hearth ever carried it.
* Realms named in the brief with a capital but no pin: neither name nor
  capital anywhere, while the report said they were "placed wherever the
  settlement model prefers".
* Peoples set to "No peoples at all": everything drawn left out, and the
  report said "2 satisfied".

The canvas alone, pinned brief homelands and GeoJSON borders were already
honoured (2 of 2, capitals within 35-75 km of the dot) and still are.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np

from world import nation_brief as nb
from world.drawn_rivers import roster_from_drawing, evaluate_realms, polygon_mask
from world.sphere import Grid

W, H = 144, 72


def box(west, north, east, south):
    return [[west, north], [east, north], [east, south], [west, south]]


DRAWN = [{"name": "Aldmark", "points": box(-80, 30, -40, -20)},
         {"name": "Brennvar", "points": box(-35, 30, 5, -20)}]
CITIES = [{"name": "Westhold", "kind": "capital", "realm": "Aldmark", "lon": -60, "lat": 5},
          {"name": "Eastgate", "kind": "capital", "realm": "Brennvar", "lon": -15, "lat": 5}]


def ground():
    grid = Grid(W, H, 6371.0)
    land = np.zeros((H, W), bool)
    land[10:60, 30:80] = True
    return nb.Ground(grid, land, suitability=np.where(land, 0.5, 0.0),
                     coast_km=np.ones((H, W)))


# --- the brief and the drawing are one realm --------------------------------

def test_a_drawn_border_folds_into_the_brief_realm_of_the_same_name():
    brief = [{"name": "Aldmark", "capital": "Oldseat", "identity": "agrarian",
              "language_family": "motu"},
             {"name": "Brennvar"}, {"name": "Only in the brief"}]
    merged = nb.merge_drawn_realms(brief, roster_from_drawing(DRAWN, CITIES))
    by_name = {row["name"]: row for row in merged}
    assert [row["name"] for row in merged] == [row["name"] for row in brief]
    aldmark = by_name["Aldmark"]
    # The drawing decides where, and names the capital it placed...
    assert aldmark["border"] == DRAWN[0]["points"]
    assert aldmark["homeland"]["pinned"] is True
    assert (aldmark["homeland"]["lat"], aldmark["homeland"]["lon"]) == (5.0, -60.0)
    assert aldmark["capital"] == "Westhold"
    # ...the brief decides who.
    assert aldmark["identity"] == "agrarian" and aldmark["language_family"] == "motu"
    assert by_name["Only in the brief"] == {"name": "Only in the brief"}
    placed = nb.anchors(nb.normalise({"realms": merged}), ground())
    assert {anchor["realm"] for anchor in placed} == {"Aldmark", "Brennvar"}


def test_a_brief_capital_names_a_border_drawn_without_one():
    merged = nb.merge_drawn_realms([{"name": "Aldmark", "capital": "Oldseat"}],
                                   roster_from_drawing(DRAWN[:1], []))
    assert merged[0]["capital"] == "Oldseat"
    assert merged[0]["border"] and merged[0]["homeland"]["pinned"] is False


def test_a_saved_brief_that_lost_its_border_finds_it_again(tmp_path):
    """The re-simulation of a world built before the merge heals it."""
    (tmp_path / "nation_brief.json").write_text(json.dumps(
        {"realms": [{"name": "Aldmark", "capital": "Westhold"},
                    {"name": "Brennvar", "capital": "Eastgate"}]}))
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(
        {"drawn_canvas": {"realms": DRAWN, "cities": CITIES}}))
    brief = nb.load_roster(str(tmp_path))
    assert [bool(realm["border"]) for realm in brief["realms"]] == [True, True]
    assert all(realm["homeland"]["pinned"] for realm in brief["realms"])
    assert len(nb.anchors(brief, ground())) == 2


def test_a_brief_without_a_drawing_loads_unchanged(tmp_path):
    document = {"realms": [{"name": "Hale", "capital": "Norrow"}]}
    (tmp_path / "nation_brief.json").write_text(json.dumps(document))
    loaded = nb.load_roster(str(tmp_path))["realms"][0]
    assert (loaded["border"], loaded["homeland"], loaded["capital"]) == (None, None, "Norrow")


def test_generation_merges_rather_than_drops_a_realm_drawn_and_briefed(tmp_path):
    """Through the /api/generate route, with a GeoJSON file's borders."""
    from studio_routes.jobs import dispatch_job_route

    features = [{"type": "Feature", "properties": {"kind": "land"},
                 "geometry": {"type": "Polygon",
                              "coordinates": [box(-90, 40, 40, -40) + [[-90, 40]]]}}]
    for realm, city in zip(DRAWN, CITIES):
        features.append({"type": "Feature", "properties": {"kind": "kingdom", "name": realm["name"]},
                         "geometry": {"type": "Polygon",
                                      "coordinates": [realm["points"] + [realm["points"][0]]]}})
        features.append({"type": "Feature",
                         "properties": {"place": "city", "capital": True,
                                        "name": city["name"], "realm": city["realm"]},
                         "geometry": {"type": "Point", "coordinates": [city["lon"], city["lat"]]}})
    data = base64.b64encode(json.dumps(
        {"type": "FeatureCollection", "features": features}).encode()).decode()
    launches = []
    body = {"seed": 991, "tier": "sketch", "atlas": False,
            "terrain_import": {"name": "realms.geojson",
                               "data_url": f"data:application/geo+json;base64,{data}",
                               "interpretation": {"confirmed": True}},
            "nation_brief": {"realms": [{"name": "Aldmark", "capital": "Westhold",
                                         "identity": "agrarian"}]}}
    response = dispatch_job_route(
        "/api/generate", body=body, worlds_root=str(tmp_path),
        context={"worlds_root": lambda: str(tmp_path),
                 "launch": lambda spec: (launches.append(spec) or
                                         ({"status": "started"}, 200))})
    assert response.status == 200, response.body
    captured = {}
    with patch("world.job_runners.run_generation",
               lambda _handle, spec: captured.setdefault("spec", spec)):
        launches[0].runner(None)
    realms = {row["name"]: row for row in captured["spec"].nation_brief["realms"]}
    assert set(realms) == {"Aldmark", "Brennvar"}
    assert realms["Aldmark"]["border"] and realms["Aldmark"]["homeland"]["pinned"]
    assert realms["Aldmark"]["identity"] == "agrarian"


# --- a realm briefed by name alone is still a realm -------------------------

def test_only_realms_with_nowhere_of_their_own_are_adopted():
    brief = nb.normalise({"realms": [
        {"name": "Named only", "capital": "Somewhere"},
        {"name": "Pinned", "homeland": {"lat": 0, "lon": -30, "pinned": True}},
        {"name": "At sea", "homeland": {"lat": 0, "lon": 120}},
    ]})
    placed = nb.anchors(brief, ground())
    assert [row["realm"] for row in nb.unhomed_realms(brief, placed)] == ["Named only"]


def test_the_models_best_hearths_carry_briefed_names():
    from tests.test_placed_settlements import world
    from world.biomes import BIOME_INDEX
    from world.civilization import Civilization
    from types import SimpleNamespace

    def run(**overrides):
        grid, config, shape, climate, hydro, surface = world(**overrides)
        return Civilization(
            grid, config, np.full(shape, 250.0), np.ones(shape, bool), climate,
            hydro, np.full(shape, BIOME_INDEX["temperate_grass"], np.int16),
            np.zeros(shape), np.full(shape, 1.0), surface=surface,
            resources=SimpleNamespace(development_potential=np.zeros(shape),
                                      prospectivity=np.zeros(shape),
                                      primary_id=np.zeros(shape, np.int16),
                                      early_prospectivity=np.zeros(shape),
                                      early_primary_id=np.zeros(shape, np.int16)),
            adopt=[{"id": "r1", "realm": "Aldmark"}, {"id": "r2", "realm": "Brennvar"}]).run()

    full = run(n_cradles=3, n_secondary=2, n_towns=0)
    assert len(full.cradles) == 3
    assert [row.get("nation_realm_name") for row in full.cradles] == [
        "Aldmark", "Brennvar", None]
    # "Only the places I placed" still founds the realms the author named.
    authored = run(civilisation="authored")
    assert [row.get("nation_realm_id") for row in authored.cradles] == ["r1", "r2"]
    # The names follow the hearth into the registry.
    brief = {"realms": [{"id": "r1", "name": "Aldmark", "capital": "Westhold"},
                        {"id": "r2", "name": "Brennvar", "capital": "Eastgate"}]}
    locks = nb.resolve_name_locks(brief, authored.cradles)["entities"]
    assert locks["realms:C1"]["name"] == "Aldmark" and locks["cities:C2"]["name"] == "Eastgate"


# --- what could not be founded is said, not dropped -------------------------

def test_a_realm_no_hearth_carries_is_reported_impossible():
    brief = nb.normalise({"realms": roster_from_drawing(
        DRAWN + [{"name": "Seaholm", "points": box(100, 30, 140, -10)}], [])})
    ids = {realm["name"]: realm["id"] for realm in brief["realms"]}
    report = nb.reconcile(brief, ground(), founded=[ids["Aldmark"], ids["Brennvar"]])
    seaholm = next(row for row in report["realms"] if row["realm"] == "Seaholm")
    assert seaholm["findings"][0]["request"] == "founded"
    assert seaholm["findings"][0]["verdict"] == "impossible"
    assert "open water" in seaholm["findings"][0]["detail"]
    assert not report["settled"]
    for name in ("Aldmark", "Brennvar"):
        row = next(row for row in report["realms"] if row["realm"] == name)
        assert all(finding["request"] != "founded" for finding in row["findings"])
    # Without the build's answer the report judges the ground alone, as before.
    before = nb.reconcile(brief, ground())
    assert all(f["request"] != "founded" for r in before["realms"] for f in r["findings"])


def test_no_peoples_says_it_left_the_drawing_out():
    brief = nb.normalise({"realms": roster_from_drawing(DRAWN, CITIES)})
    report = nb.reconcile(brief, ground(), founded=[],
                          unfounded_reason="Realms & settlements is set to no peoples at all")
    assert report["counts"]["impossible"] >= 2
    finding = report["realms"][0]["findings"][0]
    assert "no peoples at all" in finding["detail"] and "Realms & settlements" in finding["remedy"]


def test_a_border_over_the_sea_says_why_it_holds_nothing():
    land = np.zeros((H, W), bool)
    land[10:60, 30:80] = True
    owners = np.where(land, 0, -1)
    report = evaluate_realms(
        [DRAWN[0], {"name": "Seaholm", "points": box(100, 30, 140, -10)}],
        owners, {"C1": "Aldmark"}, land=land)
    rows = {row["name"]: row for row in report["realms"]}
    assert rows["Aldmark"]["reason"] is None and rows["Aldmark"]["honoured"]
    assert rows["Seaholm"]["reason"] == "drawn over open water"
    assert report["open_water_count"] == 1


# --- plates that follow the author's regions --------------------------------

def _world_dir(tmp_path: Path, projects=True) -> str:
    (tmp_path / "nation_brief.json").write_text(json.dumps(
        {"realms": roster_from_drawing(DRAWN, CITIES)}))
    if projects:
        (tmp_path / "regional_projects.json").write_text(json.dumps(
            {"projects": [{"title": "Southern Reach", "center": {"lat": -35, "lon": -40},
                           "radius_km": 800}]}))
    return str(tmp_path)


def _cfg():
    from world.config import CONFIG
    return CONFIG


def test_author_regions_are_the_drawn_realms_then_the_child_maps(tmp_path):
    from world.author_plates import author_regions
    regions = author_regions(_world_dir(tmp_path))
    assert [(row["kind"], row["title"]) for row in regions] == [
        ("realm", "Aldmark"), ("realm", "Brennvar"), ("child_map", "Southern Reach")]
    assert author_regions(str(tmp_path / "missing")) == []


def test_each_realm_plate_is_framed_on_its_border(tmp_path):
    from world.author_plates import author_regions, region_plates
    grid = Grid(W, H, 6371.0)
    land = np.ones((H, W), bool)
    plates = region_plates(grid, _cfg(), land, author_regions(_world_dir(tmp_path)))
    assert [plate["file"] for plate in plates] == [
        "11-aldmark", "12-brennvar", "13-southern-reach"]
    for plate, realm in zip(plates, DRAWN):
        lat0, lat1, lon0, lon1 = plate["region"]
        lons = [point[0] for point in realm["points"]]
        lats = [point[1] for point in realm["points"]]
        assert lon0 <= min(lons) + 3 and lon1 >= max(lons) - 3
        assert lat0 <= min(lats) + 3 and lat1 >= max(lats) - 3
        assert plate["kind"] == "region" and plate["title"] == realm["name"]


def test_the_default_plan_is_untouched_and_following_replaces_only_regions(tmp_path):
    from world.author_plates import plan
    grid = Grid(W, H, 6371.0)
    land = np.ones((H, W), bool)
    hearths = [{"kind": "world", "file": "00-world"},
               {"kind": "continent", "file": "01-a"},
               {"kind": "region", "file": "11-hearth"}]
    world_dir = _world_dir(tmp_path)
    for choice in (None, "", "hearths"):
        assert plan(hearths, grid, _cfg(), land, world_dir, choice) == (hearths, None)
    followed, note = plan(hearths, grid, _cfg(), land, world_dir, "mine")
    assert [plate["file"] for plate in followed] == [
        "00-world", "01-a", "11-aldmark", "12-brennvar", "13-southern-reach"]
    assert note == "regional plates follow your regions: 2 realms and 1 working map"
    empty = tmp_path / "empty"
    empty.mkdir()
    kept, note = plan(hearths, grid, _cfg(), land, str(empty), "mine")
    assert kept == hearths and "no drawn borders" in note


def test_waiting_plates_are_reframed_and_the_choice_recorded(tmp_path):
    from world import deferred_atlas
    render_state = {"selection": {"include_regions": True}}
    deferred = [{"kind": "world", "file": "00-world"},
                {"kind": "region", "file": "11-hearth", "title": "Hearth"}]
    fresh = [{"kind": "world", "file": "00-world"},
             {"kind": "region", "file": "11-aldmark", "title": "Aldmark", "mode": "region",
              "region": (0, 1, 2, 3), "width_px": 10, "why": "yours"}]
    with patch.object(deferred_atlas, "_saved_atlas_inputs", lambda _d: {}), \
            patch.object(deferred_atlas, "_fresh_plates", lambda *_a: (fresh, "note")):
        out = deferred_atlas._replan_regions(str(tmp_path), render_state, deferred,
                                             "mine", None)
        assert [plate["file"] for plate in out] == ["00-world", "11-aldmark"]
        assert render_state["selection"]["region_plates"] == "mine"
        # Asking again for what is already recorded changes nothing.
        assert deferred_atlas._replan_regions(
            str(tmp_path), render_state, out, "mine", None) is out


def test_the_studio_records_the_choice_only_when_it_is_made():
    from studio_routes.jobs import _atlas_options
    chosen, error = _atlas_options({"atlas_options": {"region_plates": "mine"}})
    assert error is None and chosen["region_plates"] == "mine"
    default, _ = _atlas_options({"atlas_options": {}})
    assert "region_plates" not in default
    # Choosing the hearths is a choice too (f9888fc8): recorded, so plates
    # still waiting on "mine" are reframed back on the hearths.
    hearths, _ = _atlas_options({"atlas_options": {"region_plates": "hearths"}})
    assert hearths["region_plates"] == "hearths"
    # With regional plates off there is no subject to record.
    off, _ = _atlas_options({"atlas_options": {"include_regions": False, "region_plates": "mine"}})
    assert "region_plates" not in off


def test_polygon_fixture_is_narrow_enough_to_mean_what_it_says():
    """polygon_mask takes the short way round a ring; keep test borders narrow."""
    mask = polygon_mask(DRAWN[0]["points"], W, H)
    assert 0 < mask.mean() < 0.1


def test_a_realm_across_the_date_line_is_framed_whole_across_it():
    from world.atlas import plate_window
    from world.author_plates import region_plates
    from world.plates import _bbox_window
    grid = Grid(W, H, 6371.0)
    land = np.ones((H, W), bool)
    # Twenty degrees east of the date line, ten west of it.
    straddling = {"kind": "realm", "title": "Tidewrack", "points": box(160, 20, -170, -10)}
    plate, = region_plates(grid, _cfg(), land, [straddling])
    lat0, lat1, lon0, lon1 = plate["region"]
    # Not -180..180 (the whole world), and not the larger side alone: both
    # sides, the eastern edge counted on past the line.
    assert lon1 - lon0 < 60, plate["region"]
    assert 150 <= lon0 <= 160 and 190 <= lon1 <= 200, plate["region"]
    assert lat0 <= -10 + 3 and lat1 >= 20 - 3
    assert plate["why"] == "your realm Tidewrack, framed on the border you drew"
    r0, r1, c0, c1 = plate_window(grid, plate["region"])
    assert c0 < W < c1 <= c0 + W
    # A realm that does not cross the line is framed exactly as before.
    for realm in DRAWN:
        cells = np.argwhere(polygon_mask(realm["points"], grid.w, grid.h) & land)
        expected = _bbox_window(grid, cells, margin=0.12,
                                min_height_km=float(_cfg().plate_region_km) * 0.6, aspect=1.35)
        mine, = region_plates(grid, _cfg(), land, [{"kind": "realm", "title": realm["name"],
                                                    "points": realm["points"]}])
        assert mine["region"] == expected
        assert mine["why"] == f"your realm {realm['name']}, framed on the border you drew"
