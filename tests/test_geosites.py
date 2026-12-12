"""Volcanoes, caves and coastal landforms read from saved fields (world/geosites.py).

A tester asked for volcanoes by kind and state with their hotspot tracks, for
karst and caves, and for fjords, atolls, guyots, lagoons and the like to be
found and named. These tests build a small world with one of each setting --
a subduction coast, a plume and its sinking chain, a wet limestone upland, a
glacier-cut inlet, a warm lagoon -- and check each landform is found where it
belongs and nowhere else, that the three map views draw, and that the sites
reach the gazetteer, the cell route and the GeoJSON export.
"""
from __future__ import annotations

from world import geosite_caves, geosite_ground, geosite_naming, geosite_specs

import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from studio_routes.world_read import dispatch_world_read_route
from world import geosites
from world.surface import BEDROCK_INDEX
from world.tectonics import SUBDUCT

ROWS, COLS = 180, 360
RADIUS = 6100.0


def _lat(row):
    return 90.0 - (row + 0.5) * 180.0 / ROWS


def _lon(col):
    return -180.0 + (col + 0.5) * 360.0 / COLS


def _bump(rows, cols, r0, c0, height, radius):
    return height * np.exp(-(((rows - r0) ** 2 + (cols - c0) ** 2) / float(radius) ** 2))


#: the plume: root at row 95 (about 5 S), carried west; links every 3 columns
PLUME_ROW = 95
PLUME_LINKS = [(PLUME_ROW, 300 - 3 * k) for k in range(5)]
PLUME_HEIGHTS = [1600.0, 900.0, -60.0, -1300.0, -1700.0]
PLUME_AGES = [0.0, 2.0, 5.5, 9.0, 13.0]


def _fields() -> dict:
    rows, cols = np.mgrid[:ROWS, :COLS].astype(float)
    lat = 90.0 - (rows + 0.5) * 180.0 / ROWS
    elevation = np.full((ROWS, COLS), -4500.0)
    land = np.zeros((ROWS, COLS), dtype=bool)
    bedrock = np.zeros((ROWS, COLS), dtype=np.int16)
    boundary = np.zeros((ROWS, COLS), dtype=np.int8)
    temp = 28.0 - 0.45 * np.abs(lat)
    precip = np.full((ROWS, COLS), 1400.0)
    glacial = np.zeros((ROWS, COLS))
    continental = np.zeros((ROWS, COLS), dtype=bool)

    # 1. A continent between columns 40 and 140, rows 60 to 120, with a
    # subduction zone along its west coast (trench at column 38) and an arc
    # of peaks three cells inland.
    cont = (cols >= 40) & (cols < 140) & (rows >= 60) & (rows < 120)
    elevation[cont] = 400.0
    continental |= cont
    bedrock[cont] = BEDROCK_INDEX["continental"]
    boundary[60:120, 38] = SUBDUCT
    elevation[60:120, 36:40] = -7000.0
    for r0 in range(62, 120, 4):
        elevation += np.where(cont, _bump(rows, cols, r0, 41.5, 2600.0, 1.3), 0.0)
    arc = cont & (cols < 47)
    bedrock[arc] = BEDROCK_INDEX["volcanic_arc"]

    # 2. Wet limestone: an upland in the continent's east (caves) and a flat,
    # low platform on its south-east coast (sinkholes).
    upland = cont & (cols >= 110) & (cols < 130) & (rows >= 70) & (rows < 90)
    bedrock[upland] = BEDROCK_INDEX["carbonate_platform"]
    elevation[upland] = 300.0 + 900.0 * ((cols[upland] + rows[upland]) % 3 == 0)
    platform = cont & (cols >= 110) & (cols < 135) & (rows >= 100) & (rows < 118)
    bedrock[platform] = BEDROCK_INDEX["carbonate_platform"]
    elevation[platform] = 20.0

    # 3. A glaciated, mountainous coast at 60 N with one deep, narrow inlet.
    north = (cols >= 200) & (cols < 260) & (rows >= 20) & (rows < 34)
    elevation[north] = 1500.0
    continental |= north
    bedrock[north] = BEDROCK_INDEX["ancient_shield"]
    glacial[north] = 180.0
    elevation[33:34, 200:260] = 1500.0
    # The inlet: open to the sea on row 34 and cut five cells north.
    elevation[28:34, 230] = -350.0

    # 4. A warm, low coast with a shallow, almost enclosed lagoon.
    south = (cols >= 160) & (cols < 190) & (rows >= 100) & (rows < 112)
    elevation[south] = 15.0
    continental |= south
    bedrock[south] = BEDROCK_INDEX["sedimentary_basin"]
    elevation[106:108, 172:175] = -8.0
    elevation[107, 175] = -8.0  # a narrow outlet towards the sea at column 176+
    elevation[107, 176:190] = -8.0

    # 5. The plume's chain in open ocean.
    for (r0, c0), height in zip(PLUME_LINKS, PLUME_HEIGHTS):
        elevation = np.maximum(elevation, -4500.0 + _bump(rows, cols, r0, c0, height + 4500.0, 1.0))

    land = elevation > 0.0
    bedrock[~land] = 0
    plume_cells = np.zeros((ROWS, COLS), dtype=bool)
    for r0, c0 in PLUME_LINKS[:2]:
        plume_cells[r0, c0] = True
    bedrock[land & plume_cells] = BEDROCK_INDEX["volcanic_arc"]
    realm = np.where(land, 0, -1).astype(np.int32)
    return {
        "land": land,
        "elevation": elevation.astype(np.float32),
        "bedrock_id": bedrock,
        "boundary_type": boundary,
        "boundary_intensity": np.where(boundary > 0, 0.8, 0.0).astype(np.float32),
        "surface_crust_age_myr": np.where(land, 400.0, 0.0).astype(np.float32),
        "continental_crust": continental,
        "temp_annual": temp.astype(np.float32),
        "precip_annual": precip.astype(np.float32),
        "substrate_permeability": np.where(land, 0.4, 0.0).astype(np.float32),
        "depth_to_water_m": np.where(upland, 300.0, np.where(platform, 4.0, 40.0)).astype(np.float32),
        "glacial_erosion_m": glacial.astype(np.float32),
        "resource_geothermal": np.where(arc, 0.9, 0.0).astype(np.float32),
        "realm": realm,
    }


def _plumes() -> list:
    chain = [{"lat": round(_lat(r), 4), "lon": round(_lon(c), 4),
              "age_fraction": k / (len(PLUME_LINKS) - 1), "age_myr": PLUME_AGES[k]}
             for k, (r, c) in enumerate(PLUME_LINKS)]
    return [{"id": "P1", "lat": chain[0]["lat"], "lon": chain[0]["lon"], "plate": 0, "chain": chain}]


def _world(root: Path, *, plumes: bool = True, seed: int = 4401) -> Path:
    world = root / "geo_world"
    world.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(world / "world_data.npz", **_fields())
    (world / "world_config.json").write_text(json.dumps({"seed": seed, "radius_km": RADIUS}))
    summary = {
        "cradles": [{"row": 90, "col": 90, "lat": _lat(90), "lon": _lon(90)}],
        "names": {"cities": {"C1": "Arcford"}, "languages": {"C1": "vahlen"},
                  "language_intent": {"ancient_family": "khorash"}},
    }
    if plumes:
        summary["mantle_plumes"] = _plumes()
    (world / "world_summary.json").write_text(json.dumps(summary))
    geosites._MEMORY.clear()
    return world


def _placed(plumes: bool = True, seed: int = 4401):
    records, _ground = geosites.place(_fields(), seed=seed, radius_km=RADIUS,
                                      plumes=_plumes() if plumes else ())
    return records


def _of(records, kind):
    return [row for row in records if row["kind"] == kind]


# ------------------------------------------------------------------ the rules

def test_every_kind_has_a_family_a_colour_and_a_short_note():
    assert len(geosite_specs.KIND_IDS) == len(set(geosite_specs.KIND_IDS)) == 52
    for kind, family, label, colour, note in geosite_specs.KINDS:
        assert family in geosite_specs.FAMILY_LABELS
        assert colour.startswith("#") and len(colour) == 7
        assert label and len(note.split()) <= 15, kind
        assert kind in geosite_naming._GENERICS


def test_a_subduction_coast_gets_stratovolcanoes_on_the_land_not_in_the_trench():
    records = _placed()
    arc = [row for row in records if row.get("setting") in ("continental_arc", "island_arc")]
    assert len(arc) >= 3
    for row in arc:
        assert row["kind"] in ("stratovolcano", "caldera")
        assert 40 <= row["col"] <= 45, row
        assert row["elevation_m"] > 0
    assert {row["status"] for row in arc} <= set(geosite_specs.STATUSES)
    assert any(row["status"] == "active" for row in arc)


def test_a_plume_chain_is_a_live_shield_then_an_atoll_then_guyots():
    records = _placed()
    chain = sorted((row for row in records if row.get("plume") == "P1"),
                   key=lambda row: row["chain_index"])
    kinds = [row["kind"] for row in chain]
    assert kinds[0] == "shield" and chain[0]["status"] == "active"
    assert kinds[1] == "shield" and chain[1]["status"] == "dormant"
    assert "atoll" in kinds and "guyot" in kinds
    assert all(row["status"] == "extinct" for row in chain[2:])
    assert chain[-1]["age_myr"] == pytest.approx(13.0)


def test_without_saved_plumes_the_island_volcano_is_found_from_the_relief():
    records = _placed(plumes=False)
    hot = [row for row in records if row.get("setting") == "hotspot"]
    assert hot, "no hotspot volcano found from the relief"
    near_root = [row for row in hot if abs(row["row"] - PLUME_ROW) <= 2 and abs(row["col"] - 300) <= 2]
    assert near_root and near_root[0]["kind"] == "shield"
    assert not any(row.get("plume") for row in hot)


def test_karst_potential_is_in_range_and_only_on_wet_limestone():
    fields = _fields()
    karst = geosite_caves.karst_fields(fields, radius_km=RADIUS)
    land = fields["land"]
    carbonate = fields["bedrock_id"] == BEDROCK_INDEX["carbonate_platform"]
    for name in ("sinkhole_potential", "cave_potential"):
        value = karst[name]
        assert value.shape == land.shape and value.dtype == np.float32
        assert float(value.min()) >= 0.0 and float(value.max()) <= 1.0
        assert not value[~land].any()
        assert float(value[carbonate].max()) > 0.25
        assert float(value[land & ~carbonate & (fields["bedrock_id"] != BEDROCK_INDEX["sedimentary_basin"])].max()) < 0.2
    # Caves where the limestone stands up, sinkholes where it lies flat.
    assert karst["cave_potential"][70:90, 110:130].mean() > karst["cave_potential"][100:118, 110:135].mean()
    assert karst["sinkhole_potential"][100:118, 110:135].mean() > karst["sinkhole_potential"][70:90, 110:130].mean()


def test_caves_and_sinkholes_are_placed_on_the_limestone():
    records = _placed()
    caves = _of(records, "karst_cave")
    sinks = _of(records, "sinkholes")
    assert caves and sinks
    carbonate = _fields()["bedrock_id"] == BEDROCK_INDEX["carbonate_platform"]
    for row in caves + sinks:
        assert carbonate[row["row"], row["col"]], row
    for row in caves:
        assert row["length_km"] > 0 and 0 < row["depth_m"] <= 2200


def test_the_glacier_cut_inlet_is_a_fjord_and_the_warm_one_a_lagoon():
    records = _placed()
    fjords = _of(records, "fjord")
    assert len(fjords) == 1, fjords
    assert fjords[0]["col"] == 230 and 28 <= fjords[0]["row"] <= 33
    assert fjords[0]["depth_m"] >= 300 and fjords[0]["wall_m"] >= 1000
    lagoons = _of(records, "lagoon")
    assert lagoons and all(160 <= row["col"] < 190 for row in lagoons)
    assert not any(row["kind"] == "fjord" and row["col"] < 200 for row in records)


def test_dry_ground_below_the_sea_is_a_depression_at_its_floor():
    assert not _of(_placed(), "depression")
    fields = _fields()
    hollow = np.zeros(fields["land"].shape, dtype=bool)
    hollow[74:78, 66:72] = True
    fields["elevation"] = np.where(hollow, np.float32(-40.0), fields["elevation"])
    fields["elevation"][76, 69] = -86.0
    fields["salt_pan"] = hollow & (np.arange(COLS)[None, :] < 68)
    assert fields["land"][hollow].all()
    records, _ground = geosites.place(fields, seed=4401, radius_km=RADIUS, plumes=_plumes())
    sites = _of(records, "depression")
    assert len(sites) == 1
    site = sites[0]
    assert (site["row"], site["col"]) == (76, 69)
    assert site["lowest_m"] == -86 and site["holds"] == "a salt flat"
    assert site["below_sea_level_km2"] > 0
    # Appended after the older landmarks, so their ids and names hold.
    before = [row["id"] for row in _placed() if row["family"] == "landmark"]
    after = [row["id"] for row in records if row["family"] == "landmark"]
    assert after[:len(before)] == before


def test_placement_is_deterministic_and_follows_the_seed():
    first, again = _placed(), _placed()
    assert first == again
    other = _placed(seed=12)
    assert [row["kind"] for row in other]  # still places
    statuses = lambda rows: [row.get("status") for row in rows if row.get("setting") == "continental_arc"]  # noqa: E731
    assert len(statuses(first)) == len(statuses(other))


def test_plume_records_read_the_tectonics_without_changing_it():
    root = np.array([1.0, 0.0, 0.0])
    link = np.array([math.cos(0.05), math.sin(0.05), 0.0])
    plate = SimpleNamespace(id=3, omega=1.0, euler=np.array([0.0, 0.0, 1.0]))
    hotspot = {"root": root.copy(), "plate": 3, "chain": [(root.copy(), 0.0), (link.copy(), 1.0)]}
    tec = SimpleNamespace(plates=[plate], hotspots=[hotspot])
    rows = geosite_ground.plume_records(tec)
    assert len(rows) == 1 and rows[0]["plate"] == 3
    assert rows[0]["lat"] == pytest.approx(0.0) and rows[0]["lon"] == pytest.approx(0.0)
    ages = [link["age_myr"] for link in rows[0]["chain"]]
    assert ages[0] == pytest.approx(0.0) and ages[1] == pytest.approx(math.degrees(0.05), abs=0.01)
    assert np.array_equal(hotspot["root"], root) and hotspot["chain"][1][1] == 1.0
    json.dumps(rows)


# ------------------------------------------------------------ the saved world

def test_build_names_every_site_in_the_realms_tongue(tmp_path, monkeypatch):
    from world.names import Language

    def unused(*args):
        raise AssertionError("geosites need no generic or exonym")

    world = _world(tmp_path)
    monkeypatch.setattr(Language, "compose", unused)
    result = geosites.build(str(world))
    sites = result["sites"]
    assert sites and all(site["name"] for site in sites)
    assert len({site["name"] for site in sites}) == len(sites)
    assert {site["name_language"] for site in sites} <= {"vahlen", "khorash"}
    assert result["plumes_saved"] and result["tracks"][0]["id"] == "P1"
    counts = {row["id"]: row["count"] for row in result["kinds"]}
    assert counts["fjord"] == 1 and counts["atoll"] >= 1


def test_sites_are_cached_by_fingerprint(tmp_path, monkeypatch):
    world = _world(tmp_path)
    first = geosites.world_geosites(str(world))
    assert (world / geosite_specs.CACHE_DIR / geosite_specs.CACHE_FILE).is_file()
    geosites._MEMORY.clear()
    calls = []
    monkeypatch.setattr(geosites, "build", lambda path: calls.append(path) or {})
    assert geosites.world_geosites(str(world))["fingerprint"] == first["fingerprint"]
    assert not calls


def test_the_gazetteer_and_lore_map_keep_the_sites_they_measure(tmp_path, monkeypatch):
    """No build measures the geosites; the first lore map or gazetteer read does,
    keeps them in the world's derived cache, and answers byte for byte as it did
    before. A rebuild's new fields make the cache stale."""
    import json
    import os
    from world.gazetteer import build_gazetteer_index
    from world.lore_map import build_lore_overlay
    world = _world(tmp_path)
    cache = world / geosite_specs.CACHE_DIR / geosite_specs.CACHE_FILE
    geosites._MEMORY.clear()
    real = geosites.world_geosites
    with monkeypatch.context() as patch:
        patch.setattr(geosites, "world_geosites", lambda path, write_cache=True: real(path, write_cache=False))
        before = json.dumps([build_gazetteer_index(str(world)), build_lore_overlay(str(world))], sort_keys=True)
    assert not cache.exists()
    geosites._MEMORY.clear()
    first = json.dumps([build_gazetteer_index(str(world)), build_lore_overlay(str(world))], sort_keys=True)
    assert cache.is_file() and first == before
    # Another session reads them back from the folder, not by measuring.
    geosites._MEMORY.clear()
    calls = []
    with monkeypatch.context() as patch:
        patch.setattr(geosites, "build", lambda path: calls.append(path) or {})
        again = json.dumps([build_gazetteer_index(str(world)), build_lore_overlay(str(world))], sort_keys=True)
    assert again == before and not calls
    # Rebuilt: the saved fields are new, so the sites are measured again.
    data = world / "world_data.npz"
    stat = data.stat()
    os.utime(data, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10 ** 9))
    geosites._MEMORY.clear()
    stale = json.loads(cache.read_text())["fingerprint"]
    assert geosites.world_geosites(str(world))["fingerprint"] != stale


def _dispatch(root: Path, query=None):
    return dispatch_world_read_route(
        "/api/worlds/geo_world/geosites", query=query or {}, worlds_root=str(root))


def test_the_route_lists_filters_and_answers_near_a_point(tmp_path):
    _world(tmp_path)
    body = _dispatch(tmp_path).body
    assert body["total"] == body["count"] > 0
    volcanoes = _dispatch(tmp_path, {"family": ["volcano"], "status": ["active"]}).body
    assert volcanoes["count"] >= 1
    assert all(row["family"] == "volcano" and row["status"] == "active" for row in volcanoes["sites"])
    fjord = next(row for row in body["sites"] if row["kind"] == "fjord")
    near = _dispatch(tmp_path, {"lat": [str(fjord["lat"])], "lon": [str(fjord["lon"])]}).body
    assert near["sites"][0]["id"] == fjord["id"]
    assert near["sites"][0]["gazetteer_id"] == f"coasts:{fjord['id']}"
    assert _dispatch(tmp_path, {"kind": ["dragon"]}).status == 400
    assert _dispatch(tmp_path, {"lat": ["north"], "lon": ["0"]}).status == 400
    (tmp_path / "empty_world").mkdir()
    assert dispatch_world_read_route("/api/worlds/empty_world/geosites", query={},
                                     worlds_root=str(tmp_path)).status == 404


def test_geojson_carries_sites_and_tracks(tmp_path):
    world = _world(tmp_path)
    features = geosites.geojson_features(str(world))
    types = {f["properties"]["type"] for f in features}
    assert {"Volcano", "Cave", "Coastal landform", "Hotspot track"} <= types
    track = next(f for f in features if f["properties"]["type"] == "Hotspot track")
    assert track["geometry"]["type"] == "LineString" and len(track["geometry"]["coordinates"]) == 5
    from world.geopackage import layers
    assert len(layers({"type": "FeatureCollection", "features": features})) >= 4


def test_the_gazetteer_lists_and_opens_them(tmp_path):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
    world = _world(tmp_path)
    index = build_gazetteer_index(str(world))
    kinds = {row["id"]: row["count"] for row in index["kinds"]}
    assert kinds.get("volcanoes") and kinds.get("caves") and kinds.get("coasts")
    fjord = next(site for site in geosites.world_geosites(str(world))["sites"] if site["kind"] == "fjord")
    entry = next(row for row in index["entries"] if row["id"] == f"coasts:{fjord['id']}")
    dossier = build_gazetteer_entry(str(world), entry["id"])
    section = next(row for row in dossier["sections"] if row["id"] == "geosite")
    labels = {fact["label"] for fact in section["facts"]}
    assert {"Kind", "Why here", "Length", "Walls rise to"} <= labels
    volcano = next(row for row in index["entries"] if row["kind"] == "volcanoes")
    assert build_gazetteer_entry(str(world), volcano["id"])["kind_label"] == "Volcano"
    with pytest.raises(KeyError):
        build_gazetteer_entry(str(world), "volcanoes:V999")


# ---------------------------------------------------------------- the views

def test_the_three_views_draw_and_offer_their_classes(tmp_path):
    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map
    world = str(_world(tmp_path))
    volcano_spec = dynamic_map_spec(world, "volcanoes")
    keys = [row["key"] for row in volcano_spec["categories"]]
    assert keys[:2] == ["stratovolcano", "caldera"] and "atoll" in keys
    overlays = {row["key"] for row in volcano_spec["overlays"]}
    assert {"labels", "tracks"} <= overlays
    assert volcano_spec["reading_note"]
    for view, variant in (("volcanoes", None), ("coastal_landforms", None),
                          ("karst", "caves"), ("karst", "sinkholes")):
        body = render_dynamic_map(world, view, variant=variant)
        assert body[:8] == b"\x89PNG\r\n\x1a\n"
        from io import BytesIO
        from PIL import Image
        assert Image.open(BytesIO(body)).size == (COLS, ROWS)
    assert dynamic_map_spec(world, "karst")["mode"] == "variants"
    assert [row["key"] for row in dynamic_map_spec(world, "karst")["variants"]] == ["caves", "sinkholes"]


def test_without_saved_plumes_there_is_no_track_overlay(tmp_path):
    from world.dynamic_map_controls import dynamic_map_spec
    world = str(_world(tmp_path, plumes=False))
    assert "tracks" not in {row["key"] for row in dynamic_map_spec(world, "volcanoes")["overlays"]}


def test_the_views_are_heuristic_catalogue_entries():
    from world.map_catalog import MAP_EVIDENCE_CLASS_BY_ID, MAP_SPECIFIC_LIMITATIONS, STATIC_MAP_VIEWS
    rows = {row["id"]: row for row in STATIC_MAP_VIEWS}
    for view in ("volcanoes", "karst", "coastal_landforms"):
        assert rows[view]["group"] == "terrain"
        assert len(rows[view]["description"].split()) <= 15
        assert MAP_EVIDENCE_CLASS_BY_ID[view] == "heuristic"
        assert MAP_SPECIFIC_LIMITATIONS[view]


def test_geosite_windows_keep_the_original_addition_order_and_wrap():
    # Means near a threshold decide whether a site exists. The two
    # longitude edges touch, but a polar row has fewer neighbours.
    a = np.random.default_rng(42).normal(size=(9, 17))
    for radius in (0, 1, 3):
        neighbours = []
        for dr in range(-radius, radius + 1):
            shifted = geosite_ground._shift(a, dr, 0, np.nan)
            for dc in range(-radius, radius + 1):
                neighbours.append(np.roll(shifted, dc, axis=1))
        np.testing.assert_array_equal(geosite_ground._window_max(a, radius),
                                      np.nanmax(neighbours, axis=0))
        np.testing.assert_array_equal(geosite_ground._window_mean(a, radius),
                                      np.nanmean(neighbours, axis=0))
