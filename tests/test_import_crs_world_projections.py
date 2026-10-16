"""World maps in Plate Carrée, World Equidistant Cylindrical and Robinson.

These were the last common systems refused by name (Delta V9): EPSG:32662
(WGS 84 / Plate Carree), EPSG:4087 (WGS 84 / World Equidistant Cylindrical)
and ESRI:54030 (World Robinson). PROJ reads the first two as its ellipsoidal
eqc (EPSG method 1028) and Robinson as its robin on a sphere of the WGS 84
equatorial radius; world/crs.py does the same.

Reference values are PROJ 9.8.1, ``cs2cs -f %.6f EPSG:4326 <code>``, run on
2026-10-16, and the WKT is what ``projinfo -o WKT1_GDAL`` / ``WKT2_2019`` and
ArcGIS write. Over 4,000 random points the forward agreed with PROJ to
0.1 micrometre; Robinson's inverse is the forward's own, to within the metre
or two the single-precision table jumps at its five-degree nodes.
"""
from __future__ import annotations

import io
import json

import numpy as np
import pytest
from PIL import Image
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from test_terrain_imports import _polygon_record, shapefile, zipped
from world import crs
from world import terrain_interchange as ti
from world.import_workshop import read_source

GDAL_4087 = (
    'PROJCS["WGS 84 / World Equidistant Cylindrical",GEOGCS["WGS 84",DATUM["WGS_1984",'
    'SPHEROID["WGS 84",6378137,298.257223563,AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],'
    'PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,'
    'AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4326"]],PROJECTION["Equirectangular"],'
    'PARAMETER["standard_parallel_1",0],PARAMETER["central_meridian",0],'
    'PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1,'
    'AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],AXIS["Northing",NORTH],AUTHORITY["EPSG","4087"]]')
ESRI_4087 = (
    'PROJCS["WGS_1984_World_Equidistant_Cylindrical",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
    'SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],'
    'UNIT["Degree",0.0174532925199433]],PROJECTION["Equidistant_Cylindrical"],'
    'PARAMETER["False_Easting",0.0],PARAMETER["False_Northing",0.0],'
    'PARAMETER["Central_Meridian",0.0],PARAMETER["Standard_Parallel_1",0.0],UNIT["Meter",1.0]]')
ESRI_PLATE_CARREE = (
    'PROJCS["World_Plate_Carree",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
    'SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],'
    'UNIT["Degree",0.0174532925199433]],PROJECTION["Plate_Carree"],PARAMETER["False_Easting",0.0],'
    'PARAMETER["False_Northing",0.0],PARAMETER["Central_Meridian",0.0],UNIT["Meter",1.0]]')
WKT2_32662 = (
    'PROJCRS["WGS 84 / Plate Carree",BASEGEOGCRS["WGS 84",ENSEMBLE["World Geodetic System 1984 '
    'ensemble",MEMBER["World Geodetic System 1984 (Transit)"],ELLIPSOID["WGS 84",6378137,'
    '298.257223563,LENGTHUNIT["metre",1]],ENSEMBLEACCURACY[2.0]],PRIMEM["Greenwich",0,'
    'ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4326]],CONVERSION["World Equidistant '
    'Cylindrical (Sphere)",METHOD["Equidistant Cylindrical (Spherical)",ID["EPSG",9823]],'
    'PARAMETER["Latitude of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],'
    'ID["EPSG",8801]],PARAMETER["Longitude of natural origin",0,ANGLEUNIT["degree",'
    '0.0174532925199433],ID["EPSG",8802]],PARAMETER["False easting",0,LENGTHUNIT["metre",1],'
    'ID["EPSG",8806]],PARAMETER["False northing",0,LENGTHUNIT["metre",1],ID["EPSG",8807]]],'
    'CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],'
    'AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],ID["EPSG",32662]]')
GDAL_ROBINSON = (
    'PROJCS["World_Robinson",GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,'
    '298.257223563,AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0],'
    'UNIT["Degree",0.0174532925199433]],PROJECTION["Robinson"],PARAMETER["longitude_of_center",0],'
    'PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1,'
    'AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],AXIS["Northing",NORTH],AUTHORITY["ESRI","54030"]]')
ESRI_ROBINSON = (
    'PROJCS["World_Robinson",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",'
    '6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
    'PROJECTION["Robinson"],PARAMETER["False_Easting",0.0],PARAMETER["False_Northing",0.0],'
    'PARAMETER["Central_Meridian",0.0],UNIT["Meter",1.0]]')


@pytest.mark.parametrize("code, lon, lat, easting, northing", [
    ("EPSG:4087", 10.0, 45.0, 1113194.907933, 4984944.377978),
    ("EPSG:4087", -75.0, -30.0, -8348961.809496, -3320113.397940),
    ("EPSG:32662", -30.0, -75.0, -3339584.723798, -8326937.587280),
    ("ESRI:54002", 45.0, 10.0, 2511000.070760, 1105854.833234),
    ("ESRI:54030", 10.0, 45.0, 846701.547328, 4805073.646653),
    ("ESRI:54030", -30.0, -75.0, -1908054.531580, -7707438.096865),
])
def test_world_projections_match_proj(code, lon, lat, easting, northing):
    system = crs.from_name(code)
    x, y = system.from_lonlat(lon, lat)
    assert abs(float(x) - easting) < 1e-5 and abs(float(y) - northing) < 1e-5
    back_lon, back_lat = system.to_lonlat(x, y)
    assert abs(float(back_lon) - lon) < 1e-9 and abs(float(back_lat) - lat) < 1e-9


def test_a_parallel_and_origin_read_from_wkt_match_proj():
    """eqc +lat_ts=30 +lat_0=20 on WGS 84: (10E, 45N) is 964862.8025, 2772578.1238."""
    wkt = ESRI_4087.replace('"Standard_Parallel_1",0.0', '"Standard_Parallel_1",30.0').replace(
        'UNIT["Meter"', 'PARAMETER["Latitude_Of_Origin",20.0],UNIT["Meter"')
    system = crs.from_wkt(wkt)
    x, y = system.from_lonlat(10.0, 45.0)
    assert abs(float(x) - 964862.802509) < 1e-5 and abs(float(y) - 2772578.123806) < 1e-5


@pytest.mark.parametrize("wkt, kind, code", [
    (GDAL_4087, crs.EQUIDISTANT_CYLINDRICAL, "EPSG:4087"),
    (ESRI_4087, crs.EQUIDISTANT_CYLINDRICAL, ""),
    (ESRI_PLATE_CARREE, crs.EQUIDISTANT_CYLINDRICAL, ""),
    (WKT2_32662, crs.EQUIDISTANT_CYLINDRICAL, "EPSG:32662"),
    (GDAL_ROBINSON, crs.ROBINSON, "ESRI:54030"),
    (ESRI_ROBINSON, crs.ROBINSON, ""),
])
def test_every_way_tools_write_them_reads_as_the_named_system(wkt, kind, code):
    system = crs.from_wkt(wkt)
    assert system.kind == kind and system.code == code
    named = crs.from_name("EPSG:4087" if kind == crs.EQUIDISTANT_CYLINDRICAL else "ESRI:54030")
    lon, lat = np.array([-170.0, 0.0, 33.3, 179.0]), np.array([-89.0, 0.0, 51.5, 70.0])
    assert np.allclose(system.from_lonlat(lon, lat), named.from_lonlat(lon, lat), atol=1e-9, rtol=0)


def test_a_code_that_contradicts_its_definition_is_refused():
    with pytest.raises(crs.CRSError) as caught:
        crs.from_wkt(GDAL_4087.replace('"standard_parallel_1",0', '"standard_parallel_1",45'))
    assert "inconsistent with its authority code" in str(caught.value)
    with pytest.raises(crs.CRSError) as caught:
        crs.from_wkt(ESRI_ROBINSON.replace('UNIT["Meter"', 'PARAMETER["Standard_Parallel_1",10.0],UNIT["Meter"'))
    assert "unsupported projection parameter" in str(caught.value)


# ---------------------------------------------------------------------------
# Round trips through each kind of file
# ---------------------------------------------------------------------------

def _box(west, south, east, north, steps=24):
    t = np.linspace(0.0, 1.0, steps, endpoint=False)
    edges = [np.column_stack([np.full(steps, west), south + t * (north - south)]),
             np.column_stack([west + t * (east - west), np.full(steps, north)]),
             np.column_stack([np.full(steps, east), north - t * (north - south)]),
             np.column_stack([east - t * (east - west), np.full(steps, south)])]
    return [(float(x), float(y)) for x, y in np.vstack(edges + [edges[0][:1]])]


def _projected(ring, system):
    x, y = system.from_lonlat(*np.asarray(ring).T)
    out = [(float(a), float(b)) for a, b in zip(x, y)]
    out[-1] = out[0]
    return out


def _geojson(ring, member=None):
    document = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {},
        "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in ring]]}}]}
    if member:
        document["crs"] = {"type": "name", "properties": {"name": member}}
    return json.dumps(document).encode()


@pytest.mark.parametrize("member", ["urn:ogc:def:crs:EPSG::32662", "EPSG:4087", "ESRI:54030"])
def test_a_geojson_lands_where_its_degrees_would(member):
    system = crs.from_name(member)
    box = _box(-40.0, 30.0, 25.0, 70.0)
    plain = ti.geojson_field(_geojson(box))
    projected = ti.geojson_field(_geojson(_projected(box, system), member))
    assert plain.sum() > 1000
    assert int((projected != plain).sum()) <= 2


@pytest.mark.parametrize("prj, code", [(GDAL_4087, "EPSG:4087"), (ESRI_PLATE_CARREE, "EPSG:32662"),
                                       (ESRI_ROBINSON, "ESRI:54030")])
def test_a_shapefile_lands_where_its_degrees_would(prj, code):
    system = crs.from_name(code)
    box = _box(100.0, -45.0, 160.0, -10.0)
    expected, _ = ti.shapefile_field(shapefile([_polygon_record(1, [box])]), "box.shp")
    projected = shapefile([_polygon_record(1, [_projected(box, system)])])
    field, meta = ti.shapefile_field(zipped({"box.shp": projected, "box.prj": prj}), "box.zip")
    assert expected.sum() > 500
    assert int((field != expected).sum()) <= 2
    assert meta["crs"]["reprojected"] is True


def _geotiff(values, pixel, origin, pairs, doubles=()):
    info = ImageFileDirectory_v2()
    sx, sy = pixel if isinstance(pixel, tuple) else (pixel, pixel)
    info[ti.GEOTIFF_PIXEL_SCALE] = (sx, sy, 0.0)
    info[ti.GEOTIFF_TIEPOINT] = (0.0, 0.0, 0.0, origin[0], origin[1], 0.0)
    entries = [(1025, 0, 1, 1)] + [(key, 0, 1, value) for key, value in pairs]
    entries += [(key, crs.GEOKEY_DOUBLES, 1, index) for index, (key, _) in enumerate(doubles)]
    entries.sort()
    flat = [1, 1, 0, len(entries)]
    for entry in entries:
        flat += list(entry)
    info.tagtype[crs.GEOKEY_DIRECTORY] = 3
    info[crs.GEOKEY_DIRECTORY] = tuple(flat)
    if doubles:
        info[crs.GEOKEY_DOUBLES] = tuple(float(value) for _, value in doubles)
    buffer = io.BytesIO()
    Image.fromarray(values.astype(np.float32), mode="F").save(buffer, format="TIFF", tiffinfo=info)
    return buffer.getvalue()


def _sampled(source, system):
    meta = source["geotiff"]
    west, _south, _east, north = meta["reprojected"]["extent"]
    dlon, dlat = meta["pixel_size"]
    rows, cols = np.mgrid[0:source["field"].shape[0], 0:source["field"].shape[1]]
    return source["field"], *system.from_lonlat(west + (cols + 0.5) * dlon, north - (rows + 0.5) * dlat)


@pytest.mark.parametrize("keys, doubles", [
    ([(1024, 1), (3072, 4087)], ()),
    ([(1024, 1), (2048, 4326), (3072, 32767), (3075, 17)], [(3088, 0.0), (3078, 0.0)]),
])
def test_a_plate_carree_geotiff_is_resampled_onto_longitude_and_latitude(keys, doubles):
    """A region whose height is its own northing in km, by code and by CT 17."""
    pixel, x0, y0 = 20000.0, -2000000.0, 6000000.0
    values = np.tile(((y0 - (np.arange(60) + 0.5) * pixel) / 1000.0)[:, None], (1, 80))
    source = read_source(_geotiff(values, pixel, (x0, y0), keys, doubles), "plate.tif")
    assert source["geotiff"]["degrees"] is True
    field, east, north = _sampled(source, crs.from_name("EPSG:4087"))
    inside = ((east > x0 + pixel) & (east < x0 + 79 * pixel)
              & (north < y0 - pixel) & (north > y0 - 59 * pixel))
    assert inside.sum() > 3000
    assert np.abs(field[inside] - north[inside] / 1000.0).max() < 1e-6


def test_a_whole_world_robinson_geotiff_reaches_both_poles_and_the_antimeridian():
    """A Robinson sheet's corners are off the globe; the footprint is the
    outline inside the sheet, so the world comes back as the whole world,
    with the corners not read as ground."""
    system = crs.from_name("ESRI:54030")
    x_max = float(system.from_lonlat(180.0, 0.0)[0])
    y_max = float(system.from_lonlat(0.0, 90.0)[1])
    width, height = 180, 90
    sx, sy = 2 * x_max / width, 2 * y_max / height
    rows, cols = np.mgrid[0:height, 0:width]
    values = (-x_max + (cols + 0.5) * sx) / 1000.0
    payload = _geotiff(values, (sx, sy), (-x_max, y_max), [(1024, 1), (2048, 4326), (3072, 32767),
                                                          (3075, 23)], [(3088, 0.0)])
    source = read_source(payload, "robinson.tif")
    meta = source["geotiff"]
    west, south, east, north = meta["reprojected"]["extent"]
    assert (west, east) == (-180.0, 180.0)
    assert (south, north) == (-90.0, 90.0)
    field, x, y = _sampled(source, system)
    inside = np.isfinite(x) & (np.abs(x) < x_max - 2 * sx) & (np.abs(y) < y_max - 2 * sy)
    assert inside.sum() > 0.5 * field.size
    # Kilometres to 10 m: the TIFF holds single-precision heights of 10,000.
    assert np.abs(field[inside] - x[inside] / 1000.0).max() < 1e-2
    assert meta["reprojected"]["outside_footprint_pixels"] == 0
