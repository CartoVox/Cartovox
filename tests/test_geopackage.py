"""The mapped features as a GeoPackage a GIS opens as layers.

Checked here against the OGC GeoPackage 1.3 structure the file must carry
(application id, the three required tables, the geometry header) and by
decoding every stored geometry back, independently of the writer, to the
coordinates it came from. GDAL itself read the first file this wrote
(pyogrio: layers, types, fields and the custom sphere CRS) when the
exporter was built; it is not a dependency of the suite.
"""

from __future__ import annotations

import sqlite3
import struct

import pytest

from world import geopackage as gpkg

DOCUMENT = {
    "type": "FeatureCollection",
    "features": [
        {"type": "Feature", "properties": {"type": "Land", "name": "Land", "landmass_count": 2},
         "geometry": {"type": "MultiPolygon", "coordinates": [
             [[[-10, -5], [10, -5], [10, 5], [-10, 5], [-10, -5]],
              [[-2, -1], [2, -1], [2, 1], [-2, 1], [-2, -1]]],
             [[[100, 40], [120, 40], [120, 50], [100, 40]]]]}},
        {"type": "Feature", "properties": {"type": "Capital City", "name": "Veyra",
                                           "population": 41000, "realm": {"id": 3}},
         "geometry": {"type": "Point", "coordinates": [12.5, -3.25]}},
        {"type": "Feature", "properties": {"type": "Capital City", "name": "Oss",
                                           "population": None, "coastal": True},
         "geometry": {"type": "Point", "coordinates": [-150, 60]}},
        {"type": "Feature", "properties": {"type": "Road", "name": "Salt Road", "length_km": 812.5},
         "geometry": {"type": "LineString", "coordinates": [[0, 0], [5, 5], [9, 4]]}},
        {"type": "Feature", "properties": {"type": "Road", "name": "Split Road"},
         "geometry": {"type": "MultiLineString",
                      "coordinates": [[[170, 1], [180, 2]], [[-180, 2], [-170, 3]]]}},
        {"type": "Feature", "properties": {"type": "Ignored"}, "geometry": None},
    ],
}


def _read_wkb(data: bytes, at: int = 0):
    """A small independent WKB reader: (geometry as nested lists, next offset)."""
    order = "<" if data[at] == 1 else ">"
    kind, = struct.unpack_from(order + "I", data, at + 1)
    at += 5

    def point(at):
        return list(struct.unpack_from(order + "dd", data, at)), at + 16

    def line(at):
        count, = struct.unpack_from(order + "I", data, at)
        at += 4
        out = []
        for _ in range(count):
            p, at = point(at)
            out.append(p)
        return out, at

    if kind == 1:
        value, at = point(at)
        return ("Point", value), at
    if kind == 2:
        value, at = line(at)
        return ("LineString", value), at
    if kind == 3:
        count, = struct.unpack_from(order + "I", data, at)
        at += 4
        rings = []
        for _ in range(count):
            ring, at = line(at)
            rings.append(ring)
        return ("Polygon", rings), at
    count, = struct.unpack_from(order + "I", data, at)
    at += 4
    parts = []
    for _ in range(count):
        (_kind, part), at = _read_wkb(data, at)
        parts.append(part)
    return ({4: "MultiPoint", 5: "MultiLineString", 6: "MultiPolygon"}[kind], parts), at


def _decode(blob: bytes):
    assert blob[:2] == b"GP" and blob[2] == 0
    flags = blob[3]
    assert flags & 1, "little-endian header"
    envelope_code = (flags >> 1) & 0b111
    srs_id, = struct.unpack_from("<i", blob, 4)
    size = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[envelope_code]
    box = struct.unpack_from("<dddd", blob, 8) if envelope_code == 1 else None
    (kind, coords), end = _read_wkb(blob, 8 + size)
    assert end == len(blob), "no trailing bytes after the geometry"
    return srs_id, box, kind, coords


def _floats(value):
    if isinstance(value, (int, float)):
        return float(value)
    return [_floats(item) for item in value]


@pytest.fixture()
def package(tmp_path):
    target = tmp_path / "world.gpkg"
    result = gpkg.write(DOCUMENT, str(target), radius_km=4200, world_name="Hanahara")
    return target, result


def test_the_file_declares_itself_a_geopackage(package):
    target, result = package
    connection = sqlite3.connect(target)
    assert connection.execute("PRAGMA application_id").fetchone()[0] == 0x47504B47
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 10300
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"gpkg_spatial_ref_sys", "gpkg_contents", "gpkg_geometry_columns"} <= tables
    srs = {row[0] for row in connection.execute("SELECT srs_id FROM gpkg_spatial_ref_sys")}
    assert {-1, 0, 4326, gpkg.WORLD_SRS_ID} <= srs
    assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert result["layers"] == {"land": 1, "capital_city": 2, "road": 2}


def test_the_crs_is_this_worlds_sphere_not_earths(package):
    target, _ = package
    connection = sqlite3.connect(target)
    name, definition, description = connection.execute(
        "SELECT srs_name, definition, description FROM gpkg_spatial_ref_sys WHERE srs_id = ?",
        (gpkg.WORLD_SRS_ID,)).fetchone()
    assert "4,200 km" in name and "not Earth's" in description
    assert 'SPHEROID["Fantasy Sphere",4200000.000,0]' in definition
    assert {row[0] for row in connection.execute(
        "SELECT srs_id FROM gpkg_geometry_columns")} == {gpkg.WORLD_SRS_ID}


def test_each_kind_is_a_layer_with_its_geometry_type_and_columns(package):
    target, _ = package
    connection = sqlite3.connect(target)
    types = dict(connection.execute("SELECT table_name, geometry_type_name FROM gpkg_geometry_columns"))
    # Roads mix LineString and MultiLineString, so their column says GEOMETRY.
    assert types == {"land": "MULTIPOLYGON", "capital_city": "POINT", "road": "GEOMETRY"}
    columns = {row[1]: row[2] for row in connection.execute("PRAGMA table_info(capital_city)")}
    assert columns["population"] == "INTEGER" and columns["name"] == "TEXT"
    assert columns["realm"] == "TEXT" and columns["coastal"] == "TEXT"
    rows = connection.execute("SELECT name, population, realm, coastal FROM capital_city ORDER BY fid").fetchall()
    assert rows == [("Veyra", 41000, '{"id": 3}', None), ("Oss", None, None, "true")]
    contents = dict((row[0], row[1:]) for row in connection.execute(
        "SELECT table_name, data_type, min_x, min_y, max_x, max_y FROM gpkg_contents"))
    assert contents["capital_city"] == ("features", -150.0, -3.25, 12.5, 60.0)


def test_every_geometry_decodes_back_to_its_coordinates(package):
    target, _ = package
    connection = sqlite3.connect(target)
    stored = {}
    for table in ("land", "capital_city", "road"):
        for (blob,) in connection.execute(f'SELECT geom FROM "{table}" ORDER BY fid'):
            stored.setdefault(table, []).append(_decode(blob))
    features = [f for f in DOCUMENT["features"] if f["geometry"]]
    expected = {"land": features[:1], "capital_city": features[1:3], "road": features[3:5]}
    for table, rows in stored.items():
        for (srs_id, box, kind, coords), feature in zip(rows, expected[table]):
            assert srs_id == gpkg.WORLD_SRS_ID
            assert kind == feature["geometry"]["type"]
            assert coords == _floats(feature["geometry"]["coordinates"])
            assert box == gpkg.envelope(feature["geometry"])


def test_a_world_with_nothing_mapped_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no mapped features"):
        gpkg.write({"type": "FeatureCollection", "features": []}, str(tmp_path / "x.gpkg"))
    assert not (tmp_path / "x.gpkg").exists()


def test_the_route_serves_the_saved_worlds_features(tmp_path):
    import json
    import numpy as np
    from studio_routes.world_exports import dispatch_world_export_route
    root = tmp_path / "worlds"
    world = root / "world_gpkg"
    world.mkdir(parents=True)
    land = np.zeros((18, 36), dtype=bool)
    land[6:12, 10:20] = True
    np.savez_compressed(world / "world_data.npz", elevation=np.where(land, 500.0, -3000.0), land=land)
    (world / "world_features.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        DOCUMENT["features"][1]]}), encoding="utf-8")
    (world / "world.json").write_text(json.dumps({"name": "Hanahara"}), encoding="utf-8")
    response = dispatch_world_export_route("/api/worlds/world_gpkg/export/gpkg", query={},
                                           worlds_root=str(root))
    # Named for the world (world_ids.export_stem), not its folder id.
    assert response.download_name == "hanahara_features.gpkg"
    connection = sqlite3.connect(world / "exports" / "world_features.gpkg")
    assert {row[0] for row in connection.execute("SELECT table_name FROM gpkg_contents")} == {
        "land", "capital_city"}


def test_realms_towns_and_story_pins_join_the_gis_exports(tmp_path):
    import json
    import numpy as np
    from studio_routes.world_exports import _features_document
    world = tmp_path / "world_places"
    world.mkdir()
    land = np.zeros((18, 36), dtype=bool)
    land[6:12, 10:20] = True
    realm = np.full(land.shape, -1, dtype=np.int16)
    realm[6:12, 10:15] = 0
    realm[6:12, 15:20] = 1
    np.savez_compressed(world / "world_data.npz", elevation=np.where(land, 500.0, -3000.0),
                        land=land, realm=realm)
    (world / "world_features.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        DOCUMENT["features"][1]]}), encoding="utf-8")
    (world / "world_lore.json").write_text(json.dumps({"realms": [
        {"id": "realm_1", "name": "Westmarch"}, {"id": "realm_2", "name": "Eastmarch"}]}))
    (world / "world_summary.json").write_text(json.dumps({
        "secondary_centres": [{"row": 8, "col": 12}], "towns": [{"lat": 10.0, "lon": -60.0, "port": True}],
        "names": {"cities": {"s1": "Harrow", "t1": "Quay"}}}))
    (world / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": "keep", "name": "Keep", "lat": 5.0, "lon": 5.0, "icon": "castle", "colour": "#6CC4FF"},
        {"id": "lost", "name": "Lost", "lat": None, "lon": 1.0}]}))
    features = _features_document(str(world))["features"]
    by_type = {}
    for feature in features:
        by_type.setdefault(feature["properties"]["type"], []).append(feature)
    assert [row["properties"]["name"] for row in by_type["Realm"]] == ["Westmarch", "Eastmarch"]
    assert all(row["geometry"]["type"] == "MultiPolygon" for row in by_type["Realm"])
    assert by_type["Realm"][0]["properties"]["colour"].startswith("#")
    assert [row["properties"]["name"] for row in by_type["City"]] == ["Harrow"]
    assert by_type["Town"][0]["properties"] == {"id": "t1", "name": "Quay", "type": "Town", "port": True}
    assert by_type["Town"][0]["geometry"]["coordinates"] == [-60.0, 10.0]
    pin, = by_type["Story Pin"]
    assert pin["properties"]["icon"] == "castle" and pin["properties"]["colour"] == "#6cc4ff"
