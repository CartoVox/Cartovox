"""A GeoJSON file's rivers, roads, places and realm borders reach the world."""

from __future__ import annotations

import base64
import json

from studio_routes.jobs import _terrain_upload
from world import geojson_geometry as gg
from world.import_workshop import inspect

LAND = [[-60, -30], [60, -30], [60, 40], [-60, 40], [-60, -30]]
DOCUMENT = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"name": "Mainland"},
     "geometry": {"type": "Polygon", "coordinates": [LAND]}},
    {"type": "Feature", "properties": {"name": "Long River", "waterway": "river"},
     "geometry": {"type": "LineString", "coordinates": [[-40, 30], [-20, 10], [0, -10], [20, -29]]}},
    {"type": "Feature", "properties": {"highway": "trunk"},
     "geometry": {"type": "LineString", "coordinates": [[-50, 0], [50, 0]]}},
    {"type": "Feature", "properties": {"name": "Anchor", "place": "city", "capital": "yes"},
     "geometry": {"type": "Point", "coordinates": [10, 5]}},
    {"type": "Feature", "properties": {"name": "Millbrook", "kind": "village"},
     "geometry": {"type": "Point", "coordinates": [-30, -15]}},
    {"type": "Feature", "properties": {"name": "The Spine", "natural": "mountain range"},
     "geometry": {"type": "Point", "coordinates": [30, 20]}},
    {"type": "Feature", "properties": {"name": "Kingdom of Ash", "type": "kingdom", "fill": "#AA3322"},
     "geometry": {"type": "Polygon", "coordinates": [[[-50, -20], [0, -20], [0, 30], [-50, 30], [-50, -20]]]}},
    {"type": "Feature", "properties": {},
     "geometry": {"type": "Point", "coordinates": [0, 0]}},
    {"type": "Feature", "properties": {"name": "A fence"},
     "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}},
]}


def test_features_are_read_by_what_their_properties_say():
    geometry = gg.read(DOCUMENT)
    assert gg.carried(geometry) == {"rivers": 1, "roads": 1, "sea_lanes": 0, "cities": 2,
                                    "labels": 2, "realms": 1}
    cities = {row["name"]: row for row in geometry["cities"]}
    assert cities["Anchor"]["kind"] == "capital" and cities["Millbrook"]["kind"] == "town"
    labels = {row["text"]: row["kind"] for row in geometry["labels"]}
    assert labels == {"Long River": "river", "The Spine": "range"}
    assert geometry["realms"][0]["name"] == "Kingdom of Ash"
    assert geometry["realms"][0]["colour"] == "#aa3322"
    assert geometry["skipped"] == {"lines": 1, "points": 1}


def test_a_file_that_is_not_geojson_carries_nothing():
    assert gg.read_bytes(b"not json") is None
    assert gg.read_bytes(json.dumps({"type": "Topology"}).encode()) is None


def test_the_import_report_names_what_the_file_carries_and_what_it_left():
    report = inspect(json.dumps(DOCUMENT).encode(), "world.geojson")["report"]
    carried = next(row for row in report["preserved"] if row["what"] == "Features in the file")
    assert carried["detail"].startswith("1 river; 1 road; 2 settlements; 2 named places; 1 realm border.")
    left = next(row for row in report["not_carried"] if row["what"] == "Unlabelled features")
    assert left["detail"].startswith("1 line that says neither river nor road and 1 point without a name;")


def test_generation_files_the_geometry_where_a_drawing_goes_and_says_where_it_came_from(tmp_path):
    upload = {"name": "world.geojson",
              "data_url": "data:application/geo+json;base64,"
                          + base64.b64encode(json.dumps(DOCUMENT).encode()).decode(),
              "interpretation": {"confirmed": True}}
    prepared = _terrain_upload(upload, str(tmp_path))
    drawn = prepared["preparation"]["report"]["drawn_canvas"]
    assert drawn["source"] == "geojson" and drawn["rivers_mode"] == "author"
    assert (drawn["river_count"], drawn["city_count"], drawn["realm_count"],
            drawn["road_count"], drawn["label_count"]) == (1, 2, 1, 1, 2)
    assert drawn["skipped_features"] == {"lines": 1, "points": 1}
    assert prepared["preparation"]["report"]["import_report"]["preserved"][1]["what"] == "Features in the file"


def test_a_replicated_worlds_file_is_read_again_and_its_roads_stay_its_own(tmp_path):
    """Replicate brings the import's geometry back as `drawn`, saying it came
    from a GeoJSON file; the file is read again, whole, so the replicated
    world's roads still say where they came from."""
    from world import recipe_roads
    upload = {"name": "source_map_original.geojson",
              "data_url": "data:application/geo+json;base64,"
                          + base64.b64encode(json.dumps(DOCUMENT).encode()).decode(),
              "drawn": {"source": "geojson", "restored": True,
                        "roads": [{"points": [[0, 0], [1, 1]]}]},
              "interpretation": {"confirmed": True}}
    prepared = _terrain_upload(upload, str(tmp_path))
    drawn = prepared["preparation"]["report"]["drawn_canvas"]
    assert drawn["source"] == "geojson"
    assert drawn["skipped_features"] == {"lines": 1, "points": 1}  # the file's own reading
    assert [row["id"] for row in recipe_roads.road_operations(drawn)] == ["edit_geojson_road_001"]
