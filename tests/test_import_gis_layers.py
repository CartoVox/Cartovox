"""A GIS author's layers, one kind of thing to a file: towns, rivers, borders
and lakes come in beside the land, with the names a shapefile keeps in its
.dbf (world/vector_merge.py, world/terrain_interchange.py)."""
from __future__ import annotations

import base64
import json
import struct

import pytest

from test_terrain_imports import _polygon_record, _ring, shapefile, zipped
from world import import_workshop as iw
from world import vector_merge as vm
from world.geojson_geometry import carried, read, read_bytes, with_layer_kind
from world.terrain_interchange import dbf_rows, geojson_land, shapefile_document

MERCATOR = ('PROJCS["WGS 84 / Pseudo-Mercator",GEOGCS["WGS 84",DATUM["WGS_1984",'
            'SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],'
            'UNIT["degree",0.0174532925199433]],PROJECTION["Mercator_1SP"],'
            'PARAMETER["central_meridian",0],PARAMETER["scale_factor",1],'
            'PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1],'
            'AUTHORITY["EPSG","3857"]]')


def layer(*features, **members):
    return json.dumps({"type": "FeatureCollection", **members, "features": [
        {"type": "Feature", "properties": properties,
         "geometry": {"type": kind, "coordinates": coordinates}}
        for properties, kind, coordinates in features]}).encode()


def box(west, south, east, north):
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


LAND = layer(({"name": "Aster"}, "Polygon", [box(-60, -30, 60, 40)]))
TOWNS = layer(({"name": "Ash", "id": 1}, "Point", [0, 0]), ({"name": "Birch"}, "Point", [20, 10]))
RIVERS = layer(({"name": "Lune"}, "LineString", [[0, 0], [5, -15], [10, -29]]))
LAKES = layer(({"name": "Mere"}, "Polygon", [box(-10, -10, 10, 10)]))


def merged(**files):
    return vm.merge([{"data": data, "filename": name.replace("__", ".")} for name, data in files.items()])


def dbf(fields, rows, encoding="utf-8"):
    """A spec-correct dBase III table: ``fields`` are (name, kind, length)."""
    header = 32 + 32 * len(fields) + 1
    width = 1 + sum(length for _name, _kind, length in fields)
    out = struct.pack("<BBBBIHH20x", 3, 122, 12, 22, len(rows), header, width)
    for name, kind, length in fields:
        out += name.encode().ljust(11, b"\0") + kind.encode() + b"\0" * 4 + bytes([length, 0]) + b"\0" * 14
    out += b"\r"
    for row in rows:
        out += b" " + b"".join(
            str(value).encode(encoding).rjust(length) if kind == "N"
            else str(value).encode(encoding).ljust(length)
            for value, (_name, kind, length) in zip(row, fields))
    return out + b"\x1a"


def point_record(number, x, y):
    body = struct.pack("<i2d", 1, x, y)
    return struct.pack(">ii", number, len(body) // 2) + body


def line_record(number, points):
    body = struct.pack("<i4d", 3, 0, 0, 0, 0) + struct.pack("<iii", 1, len(points), 0)
    body += b"".join(struct.pack("<2d", *point) for point in points)
    return struct.pack(">ii", number, len(body) // 2) + body


def test_layers_without_land_join_the_one_that_has_it():
    out = merged(towns__geojson=TOWNS, rivers__geojson=RIVERS, lakes__geojson=LAKES, land__geojson=LAND)
    counts = carried(read_bytes(out["data"]))
    # The river's name is lettered as a label of its own.
    assert (counts["cities"], counts["rivers"], counts["labels"]) == (2, 1, 1)
    land, _meta = geojson_land(out["data"], 360, 180)
    assert land[90, 180] == 0 and land[90, 210] == 1 and land[90, 20] == 0
    assert "1 land outline" in out["summary"] and "1 water outline cut out of it" in out["summary"]
    row = next(row for row in iw.inspect(out["data"], out["filename"])["report"]["transformed"]
               if row["what"] == "Files combined")
    assert "towns.geojson (2 settlements," in row["detail"]
    assert "lakes.geojson (1 water outline," in row["detail"]


def test_no_land_anywhere_is_refused_and_a_land_file_called_lakes_stays_land():
    with pytest.raises(ValueError, match="None of these files holds land"):
        merged(towns__geojson=TOWNS, rivers__geojson=RIVERS)
    out = merged(lakes__geojson=LAKES, towns__geojson=TOWNS)
    assert geojson_land(out["data"], 360, 180)[0][90, 180] == 1


def test_points_in_metres_with_no_system_named_are_refused_by_name():
    far = layer(({"name": "Ash"}, "Point", [500000, 4_000_000]))
    with pytest.raises(ValueError, match="towns.geojson cannot be placed with the other files"):
        merged(land__geojson=LAND, towns__geojson=far)


def test_a_layers_name_never_overrules_what_a_feature_says():
    kind = lambda name, properties, shape="Polygon": with_layer_kind(
        [{"type": "Feature", "properties": properties, "geometry": {"type": shape}}], name,
        water=True)[0]["properties"].get("kind")
    assert kind("countries", {"name": "Vel"}) == "country"
    assert kind("countries", {"kind": "lake"}) == "lake"
    assert kind("ne_50m_lakes", {}) == "lake"
    # One word of a title is not a layer's kind.
    for title in ("Water Nation", "Kingdom of the Lake", "Lake District", "islands and lakes"):
        assert kind(title, {"name": "Vel"}) is None
    assert kind("gis_osm_roads_free_1", {"fclass": "river"}, "LineString") is None


def test_a_single_geojson_layer_is_read_by_the_name_gis_software_gives_it():
    document = json.loads(layer(({"NAME": "Vel"}, "Polygon", [box(0, 0, 20, 20)]), name="countries"))
    assert [realm["name"] for realm in read(document)["realms"]] == ["Vel"]


def countries():
    """Two countries, the first of two islands, named in the .dbf."""
    shp = shapefile([
        _polygon_record(1, [_ring([(-60, -20), (-60, 20), (-20, 20), (-20, -20)]),
                            _ring([(-10, 0), (-10, 8), (-2, 8), (-2, 0)])]),
        _polygon_record(2, [_ring([(20, -20), (20, 20), (60, 20), (60, -20)])])])
    table = dbf([("NAME", "C", 20), ("POP", "N", 8)], [("Ystävä", 1200), ("Vel", 40)])
    return shp, table


def test_a_zipped_shapefile_brings_the_names_in_its_dbf():
    shp, table = countries()
    data = zipped({"world/countries.shp": shp, "world/countries.dbf": table, "world/countries.cpg": b"UTF-8"})
    document, _found, _prj = shapefile_document(data, "world.zip")
    assert [feature["properties"]["POP"] for feature in document["features"]] == [1200, 40]
    review = iw.inspect(data, "world.zip")
    assert review["geojson_geometry"]["carried"]["realms"] == 2
    realms = read_bytes(data)["realms"]
    assert [realm["name"] for realm in realms] == ["Ystävä", "Vel"]
    assert len(realms[0]["parts"]) == 1, "a country keeps its island"


@pytest.mark.parametrize("name", ["countries.zip", "countries.shp"])
def test_a_shapefile_that_was_reviewed_can_be_built(name, tmp_path):
    """Generation took every file that is not a table for a picture, so a
    shapefile passed its review and was then refused."""
    from studio_routes.jobs import _terrain_upload
    shp, table = countries()
    data = shp if name.endswith(".shp") else zipped({"countries.shp": shp, "countries.dbf": table})
    review = iw.inspect(data, name)
    built = _terrain_upload({
        "name": name, "data_url": "data:application/octet-stream;base64," + base64.b64encode(data).decode(),
        "interpretation": {"confirmed": True, "kind": review["using_kind"], "requested_kind": "auto",
                           "sea_level": review["sea_level"], "complete_world": False}}, str(tmp_path))
    drawn = built["preparation"]["report"].get("drawn_canvas") or {}
    assert [realm["name"] for realm in drawn.get("realms") or []] == (
        ["Ystävä", "Vel"] if name.endswith(".zip") else [])


def test_every_file_the_picker_offers_can_be_streamed_and_no_table_is_opened_as_a_picture():
    from studio_routes.jobs import TEXT_OR_ARRAY_EXTENSIONS
    from world.upload_stream import ALLOWED_EXTENSIONS
    pictures = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".gif"}
    assert set(iw.SUPPORTED_SOURCE_EXTENSIONS) - pictures == set(TEXT_OR_ARRAY_EXTENSIONS)
    assert set(iw.SUPPORTED_SOURCE_EXTENSIONS) | set(vm.COMPANION_EXTENSIONS) <= set(ALLOWED_EXTENSIONS)


def test_dbf_text_follows_its_code_page_and_a_broken_table_only_loses_names():
    table = dbf([("NAME", "C", 8)], [("Åsa",)], "cp1252")
    assert dbf_rows(table)[0]["NAME"] == dbf_rows(table, "1252")[0]["NAME"] == "Åsa"
    shp, _table = countries()
    broken = zipped({"countries.shp": shp, "countries.dbf": b"\x03" + b"\xff" * 40})
    assert iw.read_source(broken, "countries.zip")["field"].any()


def test_loose_shapefile_parts_are_put_back_together():
    shp, table = countries()
    towns = shapefile([point_record(1, -4_000_000, 1_000_000)], shape_type=1)
    roads = shapefile([line_record(1, [(-40, 0), (-30, 5), (-25, 5)])], shape_type=3)
    out = vm.merge([{"data": data, "filename": name} for name, data in {
        "countries.shp": shp, "countries.dbf": table, "countries.shx": b"\0" * 100,
        "towns.shp": towns, "towns.prj": MERCATOR.encode(),
        "towns.dbf": dbf([("NAME", "C", 10)], [("Ash",)]), "roads.shp": roads}.items()])
    geometry = read_bytes(out["data"])
    assert (len(geometry["realms"]), len(geometry["roads"])) == (2, 1)
    assert geometry["cities"][0]["name"] == "Ash"
    assert geometry["cities"][0]["lon"] == pytest.approx(-35.93, abs=.05)
    assert geometry["cities"][0]["lat"] == pytest.approx(8.95, abs=.05)
    one = vm.merge([{"data": shp, "filename": "countries.shp"}, {"data": table, "filename": "countries.dbf"}])
    assert one["summary"].startswith("1 file combined: 3 land outlines")
    with pytest.raises(ValueError, match="towns.dbf goes with a .shp"):
        vm.merge([{"data": shp, "filename": "countries.shp"}, {"data": table, "filename": "towns.dbf"}])


def test_a_point_shapefile_alone_still_says_it_holds_no_land():
    with pytest.raises(ValueError, match="holds points"):
        iw.inspect(shapefile([point_record(1, 0, 0)], shape_type=1), "towns.shp")
    with pytest.raises(ValueError, match="Choose the .shp together with it"):
        iw.inspect(b"\x03" + b"\0" * 80, "countries.dbf")
