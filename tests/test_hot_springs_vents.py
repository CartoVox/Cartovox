"""Hot springs and sea-floor vents read from saved fields (world/geosites.py).

A tester: "We forgot to add hot springs and geysers. And active volcanoes I
think, underwater vents in the ocean too." Geyser fields and active volcanoes
existed but were hard to find; hot springs away from volcanoes and the vents
on the sea floor did not. These tests take the small world of
test_geosites.py, add a spreading ridge, a continental rift, a young fault,
an island arc with a basin behind it and an oil-bearing quiet margin, and
check each spring and vent is found in its setting, that the springs carry a
temperature class as a rule over the fields, that adding them moved or
renamed none of the older sites, and that they reach the views, the marine
habitats, the Landmarks overlay, the gazetteer and the GeoJSON export.
"""
from __future__ import annotations

from world import geosite_candidates, geosite_ground, geosite_specs, geosite_volcanic

import json
import math
from pathlib import Path

import numpy as np
import pytest

from test_geosites import COLS, RADIUS, ROWS, _bump, _fields, _lat, _lon, _plumes
from world import geosites
from world.tectonics import RIDGE, RIFT, SUBDUCT, TRANSFORM

#: the ridge: open ocean, column 330
RIDGE_COL = 330
#: the island arc: trench at column 262, rows 130-170, islands and
#: submarine summits inboard to the west, its basin further west
TRENCH_COL = 262


def _thermal_fields() -> dict:
    fields = _fields()
    rows, cols = np.mgrid[:ROWS, :COLS].astype(float)
    elevation = fields["elevation"].astype(float)
    boundary = fields["boundary_type"].copy()
    intensity = fields["boundary_intensity"].astype(float)
    land = fields["land"]

    # A spreading ridge, its crest at 2,500 m.
    elevation[30:80, RIDGE_COL - 1:RIDGE_COL + 2] = -2500.0
    boundary[30:80, RIDGE_COL] = RIDGE
    intensity[30:80, RIDGE_COL] = np.linspace(0.3, 0.9, 50)

    # A continental rift through the continent's middle, and a young fault
    # (a transform) along its southern edge.
    boundary[64:80, 80] = RIFT
    intensity[64:80, 80] = 0.8
    boundary[117, 55:100] = TRANSFORM
    intensity[117, 55:100] = 0.7

    # An island arc: a trench, two volcanic islands and two summits that
    # stay under the sea, and a deep basin behind them.
    boundary[130:170, TRENCH_COL] = SUBDUCT
    intensity[130:170, TRENCH_COL] = 0.85
    elevation[130:170, TRENCH_COL - 1:TRENCH_COL + 2] = -7000.0
    for r0, height in ((136, 4700.0), (148, 3800.0)):
        elevation = np.maximum(elevation, -4500.0 + _bump(rows, cols, r0, TRENCH_COL - 3, height, 1.0))
    for r0 in (158, 166):
        elevation = np.maximum(elevation, -4500.0 + _bump(rows, cols, r0, TRENCH_COL - 3, 3300.0, 1.0))
    elevation[130:170, TRENCH_COL - 8:TRENCH_COL - 5] = -3200.0

    # A quiet margin: the continent's east coast holds oil, and the slope
    # below it runs down to the abyss.
    hydrocarbons = np.zeros((ROWS, COLS), dtype=np.float32)
    hydrocarbons[85:100, 130:140] = 0.7
    elevation[85:100, 140:143] = -1500.0

    land = elevation > 0.0
    fields.update({
        "elevation": elevation.astype(np.float32),
        "land": land,
        "boundary_type": boundary,
        "boundary_intensity": intensity.astype(np.float32),
        "resource_hydrocarbons": np.where(land, hydrocarbons, 0.0).astype(np.float32),
        "realm": np.where(land, 0, -1).astype(np.int32),
    })
    fields["bedrock_id"] = np.where(land, fields["bedrock_id"], 0).astype(np.int16)
    return fields


def _placed(seed: int = 4401):
    records, _ground = geosites.place(_thermal_fields(), seed=seed, radius_km=RADIUS,
                                      plumes=_plumes())
    return records


def _world(root: Path, fields=None) -> Path:
    world = root / "thermal_world"
    world.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(world / "world_data.npz", **(fields or _thermal_fields()))
    (world / "world_config.json").write_text(json.dumps({"seed": 4401, "radius_km": RADIUS}))
    summary = {
        "cradles": [{"row": 90, "col": 90, "lat": _lat(90), "lon": _lon(90)}],
        "names": {"cities": {"C1": "Arcford"}, "languages": {"C1": "vahlen"},
                  "language_intent": {"ancient_family": "khorash"}},
        "mantle_plumes": _plumes(),
    }
    (world / "world_summary.json").write_text(json.dumps(summary))
    geosites._MEMORY.clear()
    geosites._GROUND_MEMORY.clear()
    return world


def _of(records, kind, setting=None):
    return [row for row in records if row["kind"] == kind
            and (setting is None or row.get("setting") == setting)]


def _km(a, b):
    va, vb = geosite_candidates._unitv(a["lat"], a["lon"]), geosite_candidates._unitv(b["lat"], b["lon"])
    return math.acos(max(-1.0, min(1.0, float(va @ vb)))) * RADIUS


# ------------------------------------------------------------------ the rules

def test_the_new_kinds_are_their_own_families():
    assert geosite_specs.SPRING_KINDS == ("hot_spring",)
    assert geosite_specs.VENT_KINDS == ("vent_field", "cold_seep")
    # The volcano view's old classes keep their values; the new ones follow.
    assert geosite_specs.VOLCANO_VIEW_KINDS[:9] == geosite_specs.VOLCANO_KINDS[:8] + ("atoll",)
    assert geosite_specs.VOLCANO_VIEW_KINDS[9:12] == ("hot_spring", "vent_field", "cold_seep")
    assert geosite_specs.VOLCANO_VIEW_KINDS[12:] == ("crater_lake", "maar", "mud_volcano")


def test_hot_springs_come_from_every_setting_not_only_volcanoes():
    records = _placed()
    springs = _of(records, "hot_spring")
    settings = {row["setting"] for row in springs}
    assert {"volcanic", "rift", "fault"} <= settings, settings
    for row in springs:
        assert row["elevation_m"] > 0
        assert row["temperature_class"] in geosite_specs.SPRING_CLASSES
        assert row["temperature_class"] == geosite_volcanic.spring_class(row["temperature_c"], row["elevation_m"])
        assert row["temperature_c"] <= geosite_volcanic._boiling_c(row["elevation_m"]) + 0.5
        assert row["reason"]
    # Clear of every older site, so no symbol sits on another.
    others = [row for row in records if row["family"] in ("volcano", "cave", "coast")]
    for row in springs:
        assert min(_km(row, other) for other in others) >= 85.0


def test_small_world_spring_minimum_is_not_truncated(monkeypatch):
    shape = (24, 48)
    ground = geosite_ground._Ground({'land': np.ones(shape, bool),
                              'elevation': np.full(shape, 1000.)}, radius_km=6100)
    ground.area = np.ones(shape)  # The smallest world's count would be two.
    terms = {key: np.zeros(shape) for key in geosite_volcanic._SPRING_SETTINGS}
    for index, key in enumerate(geosite_volcanic._SPRING_SETTINGS):
        terms[key][12, index * 8] = .9
    monkeypatch.setattr(geosite_volcanic, '_spring_heat', lambda *_: terms)
    springs = geosite_volcanic.hot_springs(ground, 42, [], [])
    assert {row['setting'] for row in springs} == set(geosite_volcanic._SPRING_SETTINGS)
    assert len(springs) == len(geosite_volcanic._SPRING_SETTINGS)


def test_the_temperature_class_is_a_rule_over_the_temperature():
    assert geosite_volcanic.spring_class(30.0) == "warm"
    assert geosite_volcanic.spring_class(60.0) == "hot"
    assert geosite_volcanic.spring_class(97.0) == "boiling"
    # High up, water boils cooler: 92 C at 3,000 m is at the boil.
    assert geosite_volcanic.spring_class(92.0, 3000.0) == "boiling"
    assert geosite_volcanic.spring_class(92.0, 0.0) == "hot"


def test_vents_sit_on_the_ridge_behind_the_arc_and_on_its_drowned_summits():
    records = _placed()
    ridge = _of(records, "vent_field", "ridge")
    assert ridge and all(abs(row["col"] - RIDGE_COL) <= 1 and row["elevation_m"] < -1200 for row in ridge)
    arc = _of(records, "vent_field", "submarine_arc")
    assert arc and all(row["elevation_m"] < 0 and TRENCH_COL - 6 <= row["col"] < TRENCH_COL for row in arc)
    basin = _of(records, "vent_field", "back_arc")
    # Behind the arc, never out over the trench side.
    assert basin and all(row["col"] < TRENCH_COL - 4 for row in basin)
    for row in ridge + arc + basin:
        assert row["vent_type"] == geosite_volcanic._vent_type(row["temperature_c"])
        assert 150 <= row["temperature_c"] <= 400
    seeps = _of(records, "cold_seep")
    assert seeps and all(140 <= row["col"] <= 146 and row["temperature_c"] <= 4 for row in seeps)
    assert not any(row["elevation_m"] > -200 for row in ridge + arc + basin + seeps)


def test_placement_is_deterministic():
    first, second = _placed(), _placed()
    pick = lambda rows: [(r["kind"], r["row"], r["col"], r.get("temperature_c")) for r in rows
                         if r["family"] in ("spring", "vent")]
    assert pick(first) == pick(second) and pick(first)


def test_the_older_sites_are_the_same_with_or_without_the_new_ones(monkeypatch):
    with_new = [row for row in _placed() if row["family"] in ("volcano", "cave", "coast")]
    monkeypatch.setattr(geosites, "hot_springs", lambda *a, **k: [])
    monkeypatch.setattr(geosites, "sea_vents", lambda *a, **k: [])
    without = [row for row in _placed() if row["family"] in ("volcano", "cave", "coast")]
    assert with_new == without


def test_names_of_the_older_sites_do_not_move(tmp_path, monkeypatch):
    world = _world(tmp_path)
    named = geosites.build(str(world))
    springs = [row for row in named["sites"] if row["family"] in ("spring", "vent")]
    assert springs and all(row["name"] for row in springs)
    old = [(row["id"], row["name"]) for row in named["sites"] if row["family"] not in ("spring", "vent")]
    monkeypatch.setattr(geosites, "hot_springs", lambda *a, **k: [])
    monkeypatch.setattr(geosites, "sea_vents", lambda *a, **k: [])
    again = geosites.build(str(world))
    assert old == [(row["id"], row["name"]) for row in again["sites"]]


# ---------------------------------------------------- where an author meets them

def test_the_route_filters_by_family_and_state(tmp_path):
    from studio_routes.world_read import dispatch_world_read_route
    _world(tmp_path)
    body = dispatch_world_read_route("/api/worlds/thermal_world/geosites",
                                     query={"family": ["spring"]}, worlds_root=str(tmp_path)).body
    assert body["count"] >= 3 and all(row["gazetteer_id"].startswith("springs:H") for row in body["sites"])
    vents = dispatch_world_read_route("/api/worlds/thermal_world/geosites",
                                      query={"family": ["vent"]}, worlds_root=str(tmp_path)).body
    assert all(row["gazetteer_id"].startswith("vents:D") for row in vents["sites"])


def test_the_gazetteer_finds_them_by_the_words_an_author_uses(tmp_path):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index, search_gazetteer
    world = _world(tmp_path)
    index = build_gazetteer_index(str(world))
    kinds = {row["id"]: row["count"] for row in index["kinds"]}
    assert kinds.get("springs") and kinds.get("vents")
    spring = next(row for row in index["entries"] if row["kind"] == "springs")
    assert "°C" in spring["subtitle"]
    dossier = build_gazetteer_entry(str(world), spring["id"])
    facts = {fact["label"]: fact["value"] for section in dossier["sections"] for fact in section["facts"]}
    assert "Water at the spring" in facts and "Why here" in facts
    vent = next(row for row in index["entries"] if row["kind"] == "vents")
    facts = {fact["label"] for section in build_gazetteer_entry(str(world), vent["id"])["sections"]
             for fact in section["facts"]}
    assert "Depth" in facts and ({"Water at the vent", "Water at the seep"} & facts)
    for words in ("hot spring", "hydrothermal", "black smoker", "cold seep"):
        rows = search_gazetteer(index, words)["entries"]
        assert any(row["kind"] in ("springs", "vents") for row in rows), words


def test_the_landmarks_overlay_splits_active_volcanoes_and_shows_the_hot_ground(tmp_path):
    from world.lore_map import build_lore_overlay
    world = _world(tmp_path)
    overlay = build_lore_overlay(str(world))
    categories = {row["id"]: row for row in overlay["categories"]}
    assert categories["active_volcanoes"]["default"] is True
    assert categories["hot_springs"]["default"] is True
    assert categories["volcanoes"]["default"] is False and categories["sea_vents"]["default"] is False
    by_category = {}
    for feature in overlay["features"]:
        by_category.setdefault(feature["category"], []).append(feature)
    assert all("active" in row["kind"] for row in by_category["active_volcanoes"])
    assert not any(", active" in row["kind"] for row in by_category.get("volcanoes", []))
    assert by_category["hot_springs"] and by_category["sea_vents"]
    assert {row["icon"] for row in by_category["hot_springs"]} == {"spring"}
    assert {row["icon"] for row in by_category["sea_vents"]} == {"vent"}


def test_the_volcano_view_offers_active_only_and_draws_the_new_kinds(tmp_path):
    from io import BytesIO

    from PIL import Image

    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map
    world = str(_world(tmp_path))
    spec = dynamic_map_spec(world, "volcanoes")
    keys = [row["key"] for row in spec["categories"]]
    assert keys[-6:-3] == ["hot_spring", "vent_field", "cold_seep"]
    overlays = {row["key"]: row for row in spec["overlays"]}
    assert overlays["active_only"]["default"] is False
    every = render_dynamic_map(world, "volcanoes", labels=False)
    active = render_dynamic_map(world, "volcanoes", labels=False, active_only=True)
    springs = render_dynamic_map(world, "volcanoes", ["hot_spring"], labels=False)
    nothing = render_dynamic_map(world, "volcanoes", [], labels=False)
    pixels = [np.asarray(Image.open(BytesIO(body)).convert("RGB")) for body in (every, active, springs, nothing)]
    assert pixels[0].shape == (ROWS, COLS, 3)
    # Leaving out the dormant and extinct changes the picture; so does
    # drawing the springs alone over nothing.
    assert (pixels[0] != pixels[1]).any()
    assert (pixels[2] != pixels[3]).any()


def test_active_only_reaches_the_route(tmp_path):
    from studio_routes.world_read_common import _dynamic_map_options, DYNAMIC_MAP_OVERLAY_KEYS
    assert "active_only" in DYNAMIC_MAP_OVERLAY_KEYS
    options = _dynamic_map_options({"active_only": ["1"]},
                                   {"overlays": [{"key": "active_only", "default": False}]})
    assert options["active_only"] is True


def test_marine_zones_mark_the_vents_as_habitats(tmp_path):
    from world.dynamic_map_controls import dynamic_map_spec
    from world.marine import VENT_HABITAT, habitats_saved_world, mark_vents
    world = _world(tmp_path, {**_thermal_fields(),
                              "temp_annual": _thermal_fields()["temp_annual"],
                              "temp_coldest": _thermal_fields()["temp_annual"] - 4.0,
                              "ice_fraction": np.zeros((ROWS, COLS), dtype=np.float32)})
    classes = habitats_saved_world(str(world))
    sites = [row for row in geosites.world_geosites(str(world))["sites"] if row["family"] == "vent"]
    for row in sites:
        assert classes[row["row"], row["col"]] == VENT_HABITAT[row["kind"]]
    keys = {row["key"] for row in dynamic_map_spec(str(world), "marine_zones")["categories"]}
    assert {"vents", "seeps"} <= keys
    # Land is never marked.
    plain = np.where(np.arange(COLS)[None, :] < 10, 0, 7) * np.ones((ROWS, 1), dtype=np.int8)
    marked = mark_vents(plain, [{"kind": "vent_field", "row": 50, "col": 10}], RADIUS)
    assert (marked[:, :10] == 0).all() and (marked == 10).any()


def test_listing_marine_zones_measures_no_geosites(tmp_path, monkeypatch):
    """The catalogue lists every view on each world open; measuring the
    geosites for the Marine zones' vent habitats cost seconds there. The
    vents and seeps are offered on any world with sea, and the drawn map's
    key names only the ones it holds."""
    from world import marine
    from world.dynamic_map_controls import drawn_spec, dynamic_map_spec
    fields = _thermal_fields()
    world = _world(tmp_path, {**fields, "temp_coldest": fields["temp_annual"] - 4.0,
                              "ice_fraction": np.zeros((ROWS, COLS), dtype=np.float32)})

    def refuse(*_args, **_kwargs):
        raise AssertionError("listing the catalogue measured the geosites")

    with monkeypatch.context() as patched:
        patched.setattr(geosites, "build", refuse)
        spec = dynamic_map_spec(str(world), "marine_zones")
    assert {"vents", "seeps"} <= {row["key"] for row in spec["categories"]}
    assert not (world / geosite_specs.CACHE_DIR).exists()

    habitats = marine.habitats_saved_world(str(world))
    drawn = drawn_spec(str(world), "marine_zones", spec)
    assert {row["value"] for row in drawn["categories"]} == \
        {int(value) for value in np.unique(habitats)} - {0}
    no_seeps = np.where(habitats == marine.VENT_HABITAT["cold_seep"], 7, habitats)
    monkeypatch.setattr(marine, "habitats_saved_world", lambda _world: no_seeps)
    keys = {row["key"] for row in drawn_spec(str(world), "marine_zones", spec)["categories"]}
    assert "vents" in keys and "seeps" not in keys
    # Other views' keys are left as listed.
    assert drawn_spec(str(world), "volcanoes", spec) is spec


def test_geojson_carries_the_temperature(tmp_path):
    world = _world(tmp_path)
    features = geosites.geojson_features(str(world))
    springs = [f for f in features if f["properties"]["type"] == "Hot spring"]
    vents = [f for f in features if f["properties"]["type"] == "Sea-floor vent"]
    assert springs and vents
    assert all(f["properties"]["temperature_class"] in geosite_specs.SPRING_CLASSES for f in springs)
    assert all(f["properties"]["vent_type"] for f in vents)


def test_the_view_is_found_by_the_words_an_author_types():
    from world.map_catalog import STATIC_MAP_VIEWS
    view = next(row for row in STATIC_MAP_VIEWS if row["id"] == "volcanoes")
    assert view["title"] == "Volcanoes & hot springs"
    for word in ("geyser", "hot spring", "vent", "smoker"):
        assert word in view["keywords"]
    assert len(view["description"].split()) <= 15
