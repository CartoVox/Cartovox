"""Where a continent map's names go at every zoom, its places, dossiers and
focus, and the endpoints that serve them (docs/continent-maps.md, phase C6).
"""

import hashlib
import json
import os

import numpy as np
import pytest

from world import continent_features as cf
from world import continent_generation as gen
from world import continent_gazetteer as gz
from world import continent_labels as cl
from world import continent_names as cnames
from world import continent_tiles as ct
from world import continents as cn
from world.sphere import Grid

from test_continent_features import CELL_KM, SUMMARY, _sheet

RADIUS = 6100.0


def _placed():
    fields = _sheet()
    features = cf.extract(fields, CELL_KM)
    realm = fields["realm"]
    for feature in features:
        if feature["kind"] == "realm":
            key = f"C{feature['realm_index'] + 1}"
            feature["world"] = {"id": key, "name": SUMMARY["names"]["realms"][key],
                                "bucket": "realms"}
    namer = cnames.ContinentNamer("/nonexistent", 1, seed=5, summary=SUMMARY, specs={})
    cnames.name_features(namer, features, lambda f: int(realm[tuple(f["anchor"])])
                         if realm[tuple(f["anchor"])] >= 0 else None)
    places = [
        {"id": "C1", "name": "Ormhold", "class": "capital", "rank": 1, "cell": [70, 70]},
        {"id": "t1", "name": "Saltby", "class": "town", "rank": 1, "cell": [60, 118]},
        {"id": "t2", "name": "Ferry Cross", "class": "town", "rank": 2, "cell": [100, 60]},
        {"id": "pin_1", "name": "The Old Keep", "class": "fort", "rank": 1, "cell": [45, 75]},
        {"id": "wall_1", "name": "The Long Wall", "class": "wall", "rank": 1, "cell": [110, 80],
         "path": [[110.0, float(c)] for c in range(40, 120, 4)]},
    ]
    shape = fields["land"].shape
    land = fields["land"]
    return features, places, cl.place(cl.candidates(features, places, shape), shape, land), shape


def _shown(placed, zoom):
    return [label for label in placed["labels"] if label["min_zoom"] <= zoom <= label["max_zoom"]]


def test_labels_never_collide_at_any_zoom():
    _features, _places, placed, shape = _placed()
    first, last = placed["zooms"]
    assert placed["labels"]
    for zoom in range(first, last + 1):
        boxes = [(label["id"], box) for label in _shown(placed, zoom)
                 for box in cl.layout(label, label["variant"], zoom, shape)["boxes"]]
        for i, (a, box_a) in enumerate(boxes):
            for b, box_b in boxes[i + 1:]:
                if a != b:
                    assert not cl.boxes_overlap(box_a, box_b), (zoom, a, b)


def test_a_label_keeps_its_place_and_zooming_in_only_adds_names():
    _features, _places, placed, shape = _placed()
    first, last = placed["zooms"]
    leaving = {label["id"] for label in placed["labels"] if label["max_zoom"] < last}
    assert all(label["kind"] in ("continent", "realm", "sea")
               for label in placed["labels"] if label["id"] in leaving)
    for zoom in range(first, last):
        here = {label["id"] for label in _shown(placed, zoom)}
        deeper = {label["id"] for label in _shown(placed, zoom + 1)}
        assert here - leaving <= deeper
    # The same anchor and the same setting at every zoom it shows at: a
    # place's name stays on the same side of its mark.
    for label in placed["labels"]:
        drawn = [cl.drawn(label, z, shape) for z in range(label["min_zoom"], label["max_zoom"] + 1)]
        assert len({tuple(d["at"]) for d in drawn}) == 1
        if label["placement"] in ("point", "cape"):
            assert len({d["align"] for d in drawn}) == 1
    # More important names show first.
    capital = next(label for label in placed["labels"] if label["id"] == "C1")
    town = next(label for label in placed["labels"] if label["id"] == "t2")
    assert capital["min_zoom"] <= town["min_zoom"]


def test_names_are_set_by_kind():
    features, _places, placed, shape = _placed()
    land = _sheet()["land"]
    by_id = {label["id"]: label for label in placed["labels"]}
    ranges = [f for f in features if f["kind"] == "range" and f["id"] in by_id]
    assert ranges and by_id[ranges[0]["id"]]["placement"] == "line"
    drawn_range = cl.drawn(by_id[ranges[0]["id"]], by_id[ranges[0]["id"]]["min_zoom"], shape)
    assert len(drawn_range["glyphs"]) == len(drawn_range["text"])
    realm = next(label for label in placed["labels"] if label["kind"] == "realm")
    assert realm["text"].isupper() and realm["tracking"] > 0.2
    wall = by_id["wall_1"]
    assert wall["placement"] == "line"
    # A coast's names stand off the land.
    for label in placed["labels"]:
        if label["placement"] == "water":
            r, c = (int(v) for v in label["anchor"])
            assert not land[r, c]


def test_a_tile_serves_the_labels_that_touch_it():
    _features, _places, placed, shape = _placed()
    zoom = placed["zooms"][1]
    whole = {label["id"] for label in cl.tile_labels(placed, shape, zoom)}
    columns, rows = cl.tile_grid(shape, zoom)
    assert columns * rows > 1
    seen = set()
    for x in range(columns):
        for y in range(rows):
            for label in cl.tile_labels(placed, shape, zoom, x, y):
                x0, y0, x1, y1 = label["box_px"]
                assert x1 >= x * cl.TILE_PX and x0 <= (x + 1) * cl.TILE_PX
                assert y1 >= y * cl.TILE_PX and y0 <= (y + 1) * cl.TILE_PX
                seen.add(label["id"])
    assert seen == whole
    with pytest.raises(ValueError):
        cl.tile_labels(placed, shape, zoom, columns, 0)
    # Deeper than the deepest zoom placed: the deepest zoom's names, scaled.
    assert {label["id"] for label in cl.tile_labels(placed, shape, zoom + 2)} == whole


# ---------------------------------------------------------------------------
# A generated continent, end to end
# ---------------------------------------------------------------------------

@pytest.fixture
def small_tiles(monkeypatch):
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    cn._ANALYSES.clear()
    gz._CACHE.clear()
    yield
    cn._ANALYSES.clear()
    gz._CACHE.clear()


def _saved_world(root):
    """A 144 x 72 world: a continent with a range, a plateau and a forest,
    two realms speaking two tongues, a capital, a port and a story pin."""
    grid = Grid(144, 72, RADIUS)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[24:46, 20:52] = True
    land[30:40, 52:58] = True
    land[50, 30] = True
    rows, cols = np.indices(land.shape)
    range_ = (rows >= 30) & (rows < 33) & (cols >= 24) & (cols < 44)
    elevation = np.where(land, 200.0 + 40.0 * np.sin(cols / 2.0), -2500.0)
    elevation = np.where(land & range_, 2600.0 + 300.0 * np.cos(cols / 3.0), elevation)
    labels = cn.landmass_labels(grid, land)
    realm = np.where(land, np.where(cols < 36, 0, 1), -1).astype(np.int16)
    biome = np.where(land, np.where(rows > 38, 12, 14), 0).astype(np.int16)
    arrays = {
        "elevation": elevation.astype(np.float32), "land": land, "landmass_id": labels,
        "continental_crust": land, "plate_id": np.ones(land.shape, dtype=np.int16),
        "boundary_type": np.zeros(land.shape, dtype=np.int8),
        "realm": realm, "biome_id": biome,
        "drainage_km2": np.where(land, 2000.0, 0.0).astype(np.float32),
        "is_river": np.zeros(land.shape, dtype=bool),
        "channel_receiver": np.full(land.shape, -1, dtype=np.int32),
        "discharge_mean_m3s": np.where(land, 20.0, 0.0).astype(np.float32),
        "terrain_slope_m_m": np.where(range_, 0.08, 0.01).astype(np.float32),
        "surface_crust_age_myr": np.full(land.shape, 900.0, dtype=np.float32),
        "bedrock_id": np.where(land, 3, 0).astype(np.int16),
        "physiographic_region": np.where(land, np.where(rows < 35, 0, 1), -1).astype(np.int16),
        "temp_annual": (14.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "temp_warmest": (24.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "temp_coldest": (2.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "precip_annual": np.full(land.shape, 700.0, dtype=np.float32),
        "wind_u": np.full(land.shape, 6.0, dtype=np.float32),
        "wind_v": np.zeros(land.shape, dtype=np.float32),
        "runoff_annual_mm": np.where(land, 150.0, 0.0).astype(np.float32),
    }
    world = root / "world_c6"
    world.mkdir(parents=True)
    np.savez_compressed(world / "world_data.npz", **arrays)
    from world.analysis import LANDMASS_LIST_MIN_AREA_KM2, label_components
    _lab, comps = label_components(grid, land, min_area_km2=LANDMASS_LIST_MIN_AREA_KM2)
    rows_summary = [{"rank": k + 1, "label": k + 1, "area_km2": c["area_km2"]}
                    for k, c in enumerate(comps)]

    def town(row, col, **extra):
        lat = 90.0 - (row + 0.5) * 2.5
        lon = -180.0 + (col + 0.5) * 2.5
        return {"row": row, "col": col, "lat": lat, "lon": lon, "suitability": 0.8, **extra}

    summary = {
        "landmasses": rows_summary,
        "continent_bounds": cn.continent_bounds(grid, labels, rows_summary),
        "mountain_ranges": [{"rank": 1, "summit": {"row": 31, "col": 30}, "area_km2": 400000.0}],
        "cradles": [town(40, 26)], "towns": [town(45, 40, port=True, harbour=0.4)],
        "names": {"continents": {"L1": "Ostmark"}, "ranges": {"M1": "The Spine of Orm"},
                  "realms": {"C1": "Westmarch", "C2": "Eastmarch"},
                  "languages": {"C1": "vahlen", "C2": "shen"},
                  "cities": {"C1": "Ormhold", "t1": "Saltby"},
                  "etymology": {"ranges": {"M1": {"name": "The Spine of Orm",
                                                  "gloss": "spine of the worm", "lang": "vahlen"}}}},
    }
    physiography = {"regions": [
        {"id": "phys_0000", "name": "The Northern Heights", "naming_kind": "range",
         "character": "temperate"},
        {"id": "phys_0001", "name": "The Southern Weald", "naming_kind": "forest",
         "character": "humid"}]}
    overrides = {"custom_pois": [{"id": "pin_keep", "name": "The Old Keep", "type": "Fort",
                                  "lat": 90.0 - 34.5 * 2.5, "lon": -180.0 + 40.5 * 2.5}]}
    (world / "world_summary.json").write_text(json.dumps(summary))
    (world / "physiography.json").write_text(json.dumps(physiography))
    (world / "overrides.json").write_text(json.dumps(overrides))
    (world / "world_config.json").write_text(json.dumps({"radius_km": RADIUS, "seed": 3,
                                                        "width": 144, "height": 72}))
    (world / "world.json").write_text(json.dumps({"id": "world_c6", "active_revision": "r0001"}))
    return world


def _body(response):
    """A route's body as the server sends it: plain JSON."""
    return json.loads(json.dumps(response.body, allow_nan=False))


def _hashes(world):
    out = {}
    for base, _dirs, files in os.walk(world):
        for name in files:
            path = os.path.join(base, name)
            relative = os.path.relpath(path, world)
            # Continent maps and the world's kept answers (its labels) are caches.
            if relative.split(os.sep)[0] in (cn.CACHE_DIR, ".kept-answers"):
                continue
            with open(path, "rb") as handle:
                out[relative] = hashlib.sha256(handle.read()).hexdigest()
    return out


def test_a_generated_continent_is_named_labelled_and_read_without_touching_the_world(
        tmp_path, small_tiles):
    from studio_routes.world_reference_reads import (get_continent_feature,
                                                     get_continent_features,
                                                     get_continent_focus, get_continent_labels)
    world = _saved_world(tmp_path)
    path = str(world)
    params = {"path": "1"}
    # Before it is generated, the reads say so.
    response = get_continent_labels("world_c6", path, {"z": ["0"]}, params)
    assert response.status == 409 and _body(response)["needs_generate"]
    gen.generate(path, 1, workers=1)
    before = _hashes(world)

    listed = _body(get_continent_features("world_c6", path, {}, params))
    by_kind = {}
    for row in listed["features"]:
        by_kind.setdefault(row["kind"], []).append(row)
    assert by_kind["continent"][0]["name"] == "Ostmark"
    assert {row["name"] for row in by_kind["realm"]} == {"Westmarch", "Eastmarch"}
    assert {row["name"] for row in by_kind["region"]} == {"The Northern Heights",
                                                          "The Southern Weald"}
    assert any(row["name"] == "The Spine of Orm" for row in by_kind["range"])
    # The tiles' own water (phase C4) is what the rivers and lakes are found from.
    assert listed["water"] == "continent"
    names = [(row["kind"], row["name"]) for row in listed["features"]]
    assert len(names) == len(set(names))
    places = {row["id"]: row for row in listed["places"]}
    assert {"C1", "t1", "pin_keep"} <= set(places)
    assert places["pin_keep"]["class"] == "fort"

    # Settlements stand inside their own world cell, on its fine ground.
    cat = gz.catalogue(path, 1)
    frame = cat["sheet"]["frame"]
    for place in cat["places"]:
        if place["id"] in ("C1", "t1"):
            r, c = place["cell"]
            assert cat["sheet"]["fields"]["land"][r, c]
            lat, lon = float(frame.lat_deg[r, c]), float(frame.lon_deg[r, c])
            assert int((90.0 - lat) // 2.5) == place["world_cell"][0]
            assert int((lon + 180.0) // 2.5) == place["world_cell"][1]
            assert "plan_settlement" in place["actions"]
    assert "harbour" in next(p for p in cat["places"] if p["id"] == "t1")["sited_by"]

    labels = _body(get_continent_labels("world_c6", path, {"z": ["2"]}, params))
    assert labels["labels"] and labels["zooms"][0] == 0
    texts = {label["text"] for label in labels["labels"]}
    assert "OSTMARK" in texts or "Ormhold" in texts
    tile = _body(get_continent_labels("world_c6", path, {"z": ["2"], "x": ["0"], "y": ["0"]},
                                           params))
    assert {l["id"] for l in tile["labels"]} <= {l["id"] for l in labels["labels"]}

    spine = next(row for row in by_kind["range"] if row["name"] == "The Spine of Orm")
    card = _body(get_continent_feature("world_c6", path, {"id": [spine["id"]]}, params))
    assert card["naming"]["meaning"] == "spine of the worm"
    for key in ("area_km2", "height_m", "length_km", "climate", "biome", "realm"):
        assert key in card["data"], key
    assert card["data"]["climate"]["temp_annual_c"] < 14.0
    assert card["nearest_places"] and card["nearest_places"][0]["distance_km"] >= 0
    town_card = _body(get_continent_feature("world_c6", path, {"id": ["t1"]}, params))
    assert town_card["type"] == "place" and town_card["place"]["name"] == "Saltby"

    region = next(row for row in by_kind["region"] if row["name"] == "The Southern Weald")
    focus = _body(get_continent_focus("world_c6", path, {"id": [region["id"]]}, params))
    for key in ("climate", "water", "ground", "life", "peoples", "places", "frame", "map_types"):
        assert key in focus, key
    assert focus["frame"]["outline"] and len(focus["frame"]["bbox"]) == 4
    assert focus["peoples"]["realms"][0]["tongue"]["family"] in ("vahlen", "shen")
    missing = get_continent_feature("world_c6", path, {"id": ["peak-0-0"]}, params)
    assert missing.status == 404
    # Reading names, labels, dossiers and focus changes no file of the world.
    assert _hashes(world) == before


def _crowded_town(name):
    """A town ringed by capitals: their marks stand where a long one-line
    name beside it, above it or below it would go, but clear of a name of
    half its width."""
    town = {"id": "t1", "name": name, "class": "town", "rank": 1, "cell": [32, 32]}
    ring = [(32, 42), (31, 42), (33, 42), (32, 22), (31, 22), (33, 22),
            (30, 25), (30, 39), (34, 25), (34, 39)]
    capitals = [{"id": f"C{i + 1}", "name": "X", "class": "capital", "rank": 1, "cell": [r, c]}
                for i, (r, c) in enumerate(ring)]
    shape = (64, 64)
    placed = cl.place(cl.candidates([], capitals + [town], shape), shape,
                      np.ones(shape, dtype=bool), zooms=(0, 0))
    return placed, shape


def test_a_crowded_place_name_is_set_on_two_lines_rather_than_left_out():
    """A long town name that fits nowhere beside its mark on one line is set
    on two there, each line in its own box, and the viewer and the large
    maps are told the lines."""
    name = "Saint Aldric upon Wendmere"
    placed, shape = _crowded_town(name)
    assert "t1" not in placed["dropped"]
    label = next(row for row in placed["labels"] if row["id"] == "t1")
    assert label["lines"] == cl.two_lines(name) == ["Saint Aldric", "upon Wendmere"]
    geometry = cl.layout(label, label["variant"], 0, shape)
    first, second = geometry["line_boxes"]
    assert first[3] <= second[1] + 1e-6
    assert geometry["boxes"][:2] == [first, second]
    drawn = cl.drawn(label, 0, shape)
    assert drawn["lines"] == label["lines"] and drawn["mark"]
    # The two lines are clear of every other name and mark.
    others = [box for row in placed["labels"] if row["id"] != "t1"
              for box in cl.layout(row, row["variant"], 0, shape)["boxes"]]
    assert not any(cl.boxes_overlap(a, b) for a in geometry["boxes"] for b in others)


def test_a_place_name_that_fits_keeps_one_line_and_one_word_is_never_broken():
    placed, shape = _crowded_town("Wendmere")
    one = next(row for row in placed["labels"] if row["id"] == "t1")
    assert "lines" not in one and "lines" not in cl.drawn(one, 0, shape)
    placed, _shape = _crowded_town("Aldricshamwendmerefellsmoor")
    assert "t1" in placed["dropped"]


def test_a_realm_under_its_continents_name_steps_clear_rather_than_waiting_a_zoom():
    """A realm that holds most of its continent shares its anchor; its name
    steps further than one of its own lines to clear the continent's larger
    name, at the continent's own zooms, before it waits for a deeper one."""
    shape = (282, 325)
    land = np.zeros(shape, dtype=bool)
    land[60:240, 40:290] = True
    anchor = [154, 164]
    common = {"anchor": anchor, "path": None, "cells": None, "mark": False}
    continent = cl._candidate({"id": "L1"}, "WAHAT-SEPAT", {
        **common, "kind": "continent", "class": "continent", "placement": "area",
        "size": 24, "upper": True, "tracking": 0.35, "bold": True, "italic": False,
        "priority": 100, "zoom": 0, "extent_cells": 300.0, "feature": "L1"},
        shape=shape, count=1)
    realm = cl._candidate({"id": "realm-C10"}, "EMIRATE OF HAJ-ISTAN", {
        **common, "kind": "realm", "class": "realm", "placement": "area",
        "size": 15, "upper": True, "tracking": 0.35, "bold": True, "italic": False,
        "priority": 90, "zoom": 0, "extent_cells": 240.0, "feature": "realm-C10"},
        shape=shape, count=1)
    placed = cl.place([continent, realm], shape, land)
    rows = {row["id"]: row for row in placed["labels"]}
    assert set(rows) == {continent["id"], realm["id"]}
    assert rows[realm["id"]]["min_zoom"] <= rows[continent["id"]]["max_zoom"]
    assert abs(rows[realm["id"]]["variant"][1]) >= 2
    for zoom in range(rows[realm["id"]]["min_zoom"], rows[continent["id"]]["max_zoom"] + 1):
        a = cl.layout(rows[realm["id"]], rows[realm["id"]]["variant"], zoom, shape)["boxes"]
        b = cl.layout(rows[continent["id"]], rows[continent["id"]]["variant"], zoom, shape)["boxes"]
        assert not any(cl.boxes_overlap(x, y) for x in a for y in b)
    # Other kinds keep their five steps.
    assert len(cl._variants(continent)) == 5


def test_label_tiles_after_a_quiet_spell_read_the_kept_layout_not_the_catalogue(
        tmp_path, small_tiles, monkeypatch):
    from world import continent_gazetteer as cg, read_caches
    world = _saved_world(tmp_path)
    path = str(world)
    gen.generate(path, 1, workers=1)
    first = cg.labels(path, 1, 2, 0, 0)
    whole = cg.labels(path, 1, 1)
    assert first["labels"]
    # The server lets its read caches go, and this session's held layouts.
    read_caches.release()
    cg._LABELS.clear()
    cn._STATUSES.clear()

    def refused(*_args, **_kwargs):
        raise AssertionError("a kept layout needs no catalogue or analysis")
    monkeypatch.setattr(cg, "_build", refused)
    monkeypatch.setattr(cn, "analyse", refused)
    assert cg.labels(path, 1, 2, 0, 0) == first
    assert cg.labels(path, 1, 1) == whole
    # A changed summary (a rename) is a new layout, built again.
    monkeypatch.undo()
    summary = world / "world_summary.json"
    data = json.loads(summary.read_text())
    data["kept_layout_probe"] = 1
    summary.write_text(json.dumps(data))
    calls = []
    real = cg._build
    monkeypatch.setattr(cg, "_build", lambda *a, **k: calls.append(1) or real(*a, **k))
    cg.labels(path, 1, 2, 0, 0)
    assert calls == [1]
