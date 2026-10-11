"""Saved world regions and routes become bounded editable caption suggestions."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np

from studio_routes.world_map_reads import get_render_feature_labels
from world import feature_lettering, map_lettering


def _write(path: Path, value):
    path.write_text(json.dumps(value))


def lettering_world(tmp_path: Path) -> Path:
    root = tmp_path / "world_feature_labels"
    root.mkdir()
    elevation = np.zeros((20, 40), dtype=np.float32)
    realm = np.full((20, 40), -1, dtype=np.int16)
    realm[3:14, 4:20] = 0
    physiographic = np.full((20, 40), -1, dtype=np.int16)
    physiographic[7:17, 20:36] = 0
    np.savez_compressed(root / "world_data.npz", elevation=elevation, realm=realm,
                        physiographic_region=physiographic)
    _write(root / "world_summary.json", {
        "names": {"realms": {"C1": "The Amber Crown"},
                  "rivers": {"R1": "River Lume"}},
        "rivers": [{"rank": 1, "length_km": 820,
                    "discharge_m3s": 640, "mouth": "1.2°N 3.2°E"}],
    })
    _write(root / "physiography.json", {
        "regions": [{"id": "phys_0000", "name": "Sable Highlands",
                     "label": "temperate mountains", "area_km2": 420000}],
    })
    reaches = [
        {"id": 0, "start": {"longitude": -5, "latitude": 8},
         "end": {"longitude": 0, "latitude": 3}, "upstream_reaches": [],
         "downstream_reach": 1, "mean_discharge_m3s": 220,
         "stream_order": 2, "length_km": 410, "cells": [100, 101, 102]},
        {"id": 1, "start": {"longitude": 0, "latitude": 3},
         "end": {"longitude": 3.25, "latitude": 1.25}, "upstream_reaches": [0],
         "downstream_reach": -1, "mean_discharge_m3s": 640,
         "stream_order": 3, "length_km": 410, "cells": [102, 103, 104]},
    ]
    # The named river as generation traced it: its traced rivers by their
    # index in main_rivers, each a headwater followed to where it ends.
    _write(root / "hydrology_graph.json", {
        "river_reaches": reaches,
        "river_courses": [{"rank": 1, "main_rivers": [0], "length_km": 820}],
        "main_rivers": [{"head": 100, "mouth": 104, "drainage_km2": 9.0e5}]})
    _write(root / "world_features.geojson", {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": "river_reach_0", "type": "River Reach"},
         "geometry": {"type": "LineString", "coordinates": [[-5, 8], [-2, 5], [0, 3]]}},
        {"type": "Feature", "properties": {"id": "river_reach_1", "type": "River Reach"},
         "geometry": {"type": "LineString", "coordinates": [[0, 3], [2, 2], [3.25, 1.25]]}},
        {"type": "Feature", "properties": {"id": "road_1", "type": "Road",
          "name": "Amber Way", "route_class": "trunk", "length_km": 510},
         "geometry": {"type": "LineString", "coordinates": [[-20, -5], [-12, -2], [-5, -4]]}},
        {"type": "Feature", "properties": {"id": "sea_1", "type": "Sea Lane",
         "name": "Lantern Passage", "route_class": "sea_lane", "length_km": 900},
         "geometry": {"type": "LineString", "coordinates": [[160, 5], [170, 6], [-175, 7], [-165, 8]]}},
    ]})
    return root


def test_catalog_uses_saved_footprints_names_and_connected_river_courses(tmp_path):
    world = lettering_world(tmp_path)
    before = {path.name: hashlib.sha256(path.read_bytes()).digest()
              for path in world.iterdir() if path.is_file()}
    first = feature_lettering.catalog(world)
    second = feature_lettering.catalog(world)

    assert first == second
    assert first["total"] == 5
    assert {row["id"]: row["count"] for row in first["groups"]} == {
        "regions": 1, "terrain": 1, "rivers": 1, "routes": 2}
    rows = {row["id"]: row for row in first["candidates"]}
    assert rows["realm:C1"]["caption"]["text"] == "The Amber Crown"
    assert rows["terrain:phys_0000"]["caption"]["role"] == "terrain"
    assert rows["river:R1"]["caption"]["text"] == "River Lume"
    assert len(rows["river:R1"]["caption"]["path"]) == 5
    assert rows["route:road_1"]["caption"]["text"] == "Amber Way"
    assert rows["route:sea_1"]["caption"]["path"]
    for row in rows.values():
        assert map_lettering.clean_captions([row["caption"]])[0] == row["caption"]
    assert all(hashlib.sha256((world / name).read_bytes()).digest() == digest
               for name, digest in before.items())


def test_a_river_through_a_lake_is_offered_above_the_lake_too(tmp_path):
    """The river leaving a lake and the stretch above it are one river: its
    name is offered on its lowest stretch first and again above the lake."""
    world = lettering_world(tmp_path)
    graph = json.loads((world / "hydrology_graph.json").read_text())
    graph["river_reaches"].append(
        {"id": 2, "start": {"longitude": -12, "latitude": 14}, "end": {"longitude": -8, "latitude": 10},
         "upstream_reaches": [], "downstream_reach": -1, "mean_discharge_m3s": 180,
         "stream_order": 2, "length_km": 300, "cells": [60, 61, 62]})
    graph["main_rivers"].append({"head": 60, "mouth": 62, "drainage_km2": 6.0e5})
    graph["river_courses"] = [{"rank": 1, "main_rivers": [1, 0], "through_lakes": [3], "length_km": 1400}]
    _write(world / "hydrology_graph.json", graph)
    features = json.loads((world / "world_features.geojson").read_text())
    features["features"].append(
        {"type": "Feature", "properties": {"id": "river_reach_2", "type": "River Reach"},
         "geometry": {"type": "LineString", "coordinates": [[-12, 14], [-10, 12], [-8, 10]]}})
    _write(world / "world_features.geojson", features)

    data = feature_lettering.catalog(world)
    rivers = [row for row in data["candidates"] if row["group"] == "rivers"]
    assert [row["id"] for row in rivers] == ["river:R1", "river:R1:2"]
    assert all(row["caption"]["text"] == "River Lume" for row in rivers)
    assert len(rivers[0]["caption"]["path"]) == 5 and len(rivers[1]["caption"]["path"]) == 3
    assert rivers[1]["caption"]["x"] < rivers[0]["caption"]["x"]
    assert {row["id"]: row["count"] for row in data["groups"]}["rivers"] == 2
    for row in rivers:
        assert map_lettering.clean_captions([row["caption"]])[0] == row["caption"]


def test_feature_lettering_route_is_read_only_and_maps_errors(tmp_path, monkeypatch):
    world = lettering_world(tmp_path)
    response = get_render_feature_labels("world_feature_labels", str(world), {}, {})
    assert response.status == 200 and response.body_etag is True
    assert response.cache_control == "private, no-cache, must-revalidate"
    monkeypatch.setattr(feature_lettering, "catalog",
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("bad paths")))
    response = get_render_feature_labels("world_feature_labels", str(world), {}, {})
    assert response.status == 400 and response.body == {"error": "bad paths"}


def test_browser_catalog_validation_matches_backend_candidates(tmp_path):
    node = shutil.which("node")
    if not node:
        return
    data = feature_lettering.catalog(lettering_world(tmp_path))
    module = Path(__file__).resolve().parents[1] / "web/render-feature-lettering.js"
    script = """
      const api=require(process.argv[1]), value=JSON.parse(process.argv[2]);
      const good=api.validate(value), bad=[];
      for(const patch of [
        {...value,total:999},
        {...value,candidates:[...value.candidates,{...value.candidates[0]}]},
        {...value,candidates:[{...value.candidates[0],id:'../bad'}]},
        {...value,candidates:[{...value.candidates[0],caption:{...value.candidates[0].caption,source:'other'}}]},
      ]){try{api.validate(patch);bad.push(false)}catch(_){bad.push(true)}}
      process.stdout.write(JSON.stringify({total:good.total,groups:good.groups,bad}));
    """
    result = subprocess.run(
        [node, "-e", script, str(module), json.dumps(data)],
        text=True, capture_output=True, check=True)
    value = json.loads(result.stdout)
    assert value["total"] == data["total"]
    assert value["groups"] == data["groups"]
    assert all(value["bad"])
