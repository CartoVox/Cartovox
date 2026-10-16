"""Datum shifts to WGS 84 for map imports on older datums (world/crs.py).

A map on OSGB 1936, BD72, NTF, CH1903, Amersfoort, ED50, NAD27 and the
other datums in crs.DATUM_TRANSFORMATIONS used to land where its datum's
longitude/latitude would sit on WGS 84: 40 to 500 metres off. Each is now
moved through Earth-centred coordinates by the published EPSG Helmert
transformation, after the inverse projection.

Reference values, and where they come from:

* IOGP Guidance Note 7-2, the worked example for the position vector and
  coordinate frame Helmert methods (EPSG 1033/1032): 55°N 4°E on WGS 72,
  X 3657660.66, Y 255768.55, Z 5201382.11 m, with tz +4.5 m, rz +0.554"
  (position vector; -0.554" coordinate frame) and +0.219 ppm is WGS 84
  X 3657660.78, Y 255778.43, Z 5201387.75 m, all printed to the centimetre.
* PROJ 9.8.1, ``cct -d 12`` on the pipeline ``projinfo -s EPSG:<crs> -t
  EPSG:4326`` gives for the same EPSG transformation, run on 2026-10-15. A
  200-point comparison per system over each datum's area agreed to under
  0.0003 mm.
"""
from __future__ import annotations

import io
import json

import numpy as np
import pytest

from test_import_crs import _geotiff, _keys
from test_terrain_imports import _polygon_record, shapefile, zipped
from world import crs
from world import terrain_interchange as ti
from world.import_workshop import inspect, read_source

#: (code, x, y in the system, WGS 84 longitude and latitude by PROJ).
PROJ_FIXTURES = [
    (27700, 529930.272, 180412.111, -0.129206320023, 51.507710348028),  # EPSG:1314
    (27700, 325808.154, 673996.285, -3.189724609462, 55.953242072877),  # EPSG:1314
    (4277, -1.25, 52.0, -1.251497325646, 52.000435803295),  # EPSG:1314
    (31370, 148888.265, 171039.56, 4.352965354053, 50.849755454746),  # EPSG:15929
    (31370, 254585.247, 42250.563, 5.817988930464, 49.682714027830),  # EPSG:15929
    (27572, 600849.629, 2428332.088, 2.348076922675, 48.853330733412),  # EPSG:1193
    (27572, 846456.609, 1815604.9, 5.369457579269, 43.300023609037),  # EPSG:1193
    (21781, 683220.755, 247772.849, 8.540570858503, 47.375536519724),  # EPSG:1766
    (2056, 2499956.536, 1117683.861, 6.142458900166, 46.203157054565),  # EPSG:1676
    (28992, 121793.919, 486901.274, 4.899637489666, 52.368987506603),  # EPSG:4833
    (28992, 196105.283, 557057.739, 5.999475940574, 52.998912148864),  # EPSG:4833
    (4230, 2.35, 48.85, 2.348714454423, 48.849085255948),  # EPSG:1133
    (4230, 10.0, 60.0, 9.998541177251, 59.999543827718),  # EPSG:1133
    (4267, -77.0365, 38.8977, -77.036176120016, 38.897732792174),  # EPSG:1173
    (4267, -122.4194, 37.7749, -122.420450295401, 37.774801151221),  # EPSG:1173
    (4301, 139.6917, 35.6895, 139.688472086536, 35.692735926600),  # EPSG:15484
    (4284, 37.6173, 55.7558, 37.615395950793, 55.755841008859),  # EPSG:15865
    (4202, 151.2093, -33.8688, 151.210460560823, -33.867214295510),  # EPSG:15788
    (4203, 115.8605, -31.9505, 115.861982116494, -31.949280130282),  # EPSG:1669
    (4272, 174.7633, -36.8485, 174.763481197842, -36.846698079265),  # EPSG:1564
]

#: WGS 84 and the GRS 1980 frames read as it: nothing may move.
UNSHIFTED = (4326, 3857, 3395, 32633, 32733, 26910, 25832, 3035, 3034, 2154, 3006, 2193,
             3577, 5070, 4258, 4269, 4283, 7844, 28355, 3413, 3031, 6931)


def _metres(lon, lat, lon2, lat2):
    return np.hypot((np.asarray(lon) - lon2) * 111320 * np.cos(np.radians(lat2)),
                    (np.asarray(lat) - lat2) * 110574)


def test_helmert_matches_the_guidance_note_example_in_both_conventions():
    source = np.array(crs._geocentric(4.0, 55.0, 6378135.0, 1 / 298.26))     # WGS 72
    np.testing.assert_allclose(source, [3657660.66, 255768.55, 5201382.11], atol=0.005, rtol=0)
    rz = 0.554 * crs._ARCSEC
    for frame, sign in ((False, 1), (True, -1)):
        shift = crs.DatumTransformation("GN7-2", "WGS 84", (0.0, 0.0, 4.5),
                                        (0.0, 0.0, sign * rz), 0.219, frame)
        moved = np.asarray(shift.translation) + shift.matrix() @ source
        np.testing.assert_allclose(moved, [3657660.78, 255778.43, 5201387.75], atol=0.005, rtol=0)


def test_geocentric_and_back_is_exact():
    rng = np.random.default_rng(1)
    lon, lat = rng.uniform(-180, 180, 500), rng.uniform(-89.9, 89.9, 500)
    for name in ("Airy 1830", "Bessel 1841", "Clarke 1866", "WGS 84"):
        a, f = crs.ELLIPSOIDS[name]
        back_lon, back_lat = crs._geodetic(*crs._geocentric(lon, lat, a, f), a, f)
        assert np.abs(back_lon - lon).max() < 1e-11 and np.abs(back_lat - lat).max() < 1e-11


@pytest.mark.parametrize("code, x, y, lon, lat", PROJ_FIXTURES)
def test_the_shift_matches_proj_within_a_millimetre(code, x, y, lon, lat):
    system = crs.from_epsg(code)
    got_lon, got_lat = system.to_lonlat(x, y)
    assert float(_metres(got_lon, got_lat, lon, lat)) < 0.001
    # And back: WGS 84 to the system's own coordinates.
    back_x, back_y = system.from_lonlat(lon, lat)
    scale = 1.0 if not system.geographic else 1e-5     # degrees are ~100 km
    assert abs(float(back_x) - x) < 0.001 * scale and abs(float(back_y) - y) < 0.001 * scale


@pytest.mark.parametrize("code", sorted({row[0] for row in PROJ_FIXTURES}))
def test_every_shifted_system_round_trips_and_moves_tens_of_metres(code):
    system = crs.from_epsg(code)
    assert system.transformation is not None and system.reprojects
    x, y = (np.array([row[i] for row in PROJ_FIXTURES if row[0] == code]) for i in (1, 2))
    lon, lat = system.to_lonlat(x, y)
    back_x, back_y = system.from_lonlat(lon, lat)
    np.testing.assert_allclose([back_x, back_y], [x, y], atol=1e-6 if not system.geographic else 1e-11)
    bare_lon, bare_lat = system.to_lonlat(x, y, datum=False)
    assert (_metres(lon, lat, bare_lon, bare_lat) > 20).all()


@pytest.mark.parametrize("code, text", [
    (27700, "Datum shift applied: OSGB 1936 → WGS 84 (EPSG:1314, about 2 m accuracy in Great Britain)."),
    (31370, "Datum shift applied: BD72 → WGS 84 (EPSG:15929, about 1 m accuracy in Belgium)."),
    (27572, "Datum shift applied: NTF → WGS 84 (EPSG:1193, about 2 m accuracy in mainland France "
            "and Corsica)."),
    (4267, "Datum shift applied: NAD27 → WGS 84 (EPSG:1173, about 10 m accuracy in the "
           "contiguous United States)."),
])
def test_the_note_names_the_transformation_and_its_accuracy(code, text):
    system = crs.from_epsg(code)
    assert system.datum_note == text
    summary = system.summary()
    assert summary["note"] == text and summary["shift"]["code"] == system.transformation.code


@pytest.mark.parametrize("code", UNSHIFTED)
def test_wgs84_and_grs80_systems_are_unchanged_byte_for_byte(code):
    system = crs.from_epsg(code)
    assert system.transformation is None and system.reprojects == (not system.geographic)
    assert "shift" not in system.summary()
    rng = np.random.default_rng(code)
    lon, lat = system.to_lonlat(*system.from_lonlat(rng.uniform(-1, 1, 50) + (system.lon0 or 5),
                                                    rng.uniform(-1, 1, 50) + (50 if system.lat0 >= 0 else -60)))
    x, y = system.from_lonlat(lon, lat)
    for got, bare in ((system.to_lonlat(x, y), system.to_lonlat(x, y, datum=False)),
                      (system.from_lonlat(lon, lat), system.from_lonlat(lon, lat, datum=False))):
        assert all(np.array_equal(a, b, equal_nan=True) for a, b in zip(got, bare))
    if system.datum_shift == "small":
        assert "is read as WGS 84" in system.datum_note and "not applied" in system.datum_note


def test_datums_without_a_known_transformation_keep_the_warning():
    petrels = crs.from_epsg(4636)
    assert petrels.transformation is None and "no shift applied" in petrels.datum_note
    polish = crs.from_wkt('GEOGCS["Pulkovo 1942(58)",DATUM["Pulkovo_1942_58",SPHEROID["Krassowsky 1940",'
                          '6378245,298.3]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]')
    assert polish.datum == "Pulkovo 1942(58)" and polish.transformation is None
    assert "not applied" in polish.datum_note
    np.testing.assert_array_equal(polish.to_lonlat(20.0, 52.0), (20.0, 52.0))
    # A datum on an ellipsoid its parameters were not fitted to is not shifted.
    odd = crs.from_wkt('GEOGCS["OSGB 1936",DATUM["OSGB_1936",SPHEROID["WGS 84",6378137,298.257223563]],'
                       'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]')
    assert odd.datum == "OSGB 1936" and odd.transformation is None
    assert "can reach about 130 metres, is not applied" in odd.datum_note


def test_names_pick_the_right_realisation():
    assert crs.from_epsg(4150).datum == "CH1903+" and crs.from_epsg(4149).datum == "CH1903"
    assert crs.from_epsg(4150).transformation.code == "EPSG:1676"
    assert crs.from_epsg(4149).transformation.code == "EPSG:1766"
    plus = crs.from_wkt('GEOGCS["GCS_CH1903+",DATUM["D_CH1903+",SPHEROID["Bessel_1841",6377397.155,'
                        '299.1528128]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')
    assert plus.datum == "CH1903+" and plus.transformation.code == "EPSG:1676"
    assert crs.from_epsg(4275).datum == "NTF" and crs.from_epsg(4275).transformation.code == "EPSG:1193"


# ---------------------------------------------------------------------------
# Imports
# ---------------------------------------------------------------------------

OSGB_GEOGRAPHIC_PRJ = ('GEOGCS["GCS_OSGB_1936",DATUM["D_OSGB_1936",SPHEROID["Airy_1830",6377563.396,'
                       '299.3249646]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')


def _ring(west, south, east, north):
    return [(west, south), (west, north), (east, north), (east, south), (west, south)]


def test_a_geojson_on_osgb_degrees_is_moved_onto_wgs84():
    ring = _ring(-3.0, 51.0, -1.0, 53.0)
    document = {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "EPSG:4277"}},
                "features": [{"type": "Feature", "properties": {},
                              "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in ring]]}}]}
    system = crs.from_epsg(4277)
    moved = crs.reproject_geojson(document, system)["features"][0]["geometry"]["coordinates"][0]
    np.testing.assert_allclose(moved, np.column_stack(system.to_lonlat(*np.asarray(ring).T)), atol=1e-12)
    assert 0.0012 < abs(moved[0][0] - ring[0][0]) < 0.0018      # about 100 m west
    payload = json.dumps(document).encode()
    source = read_source(payload, "osgb.geojson")
    assert source["crs"]["shift"]["code"] == "EPSG:1314" and source["crs"]["reprojected"] is False
    assert source["units"] == "land mask, moved from OSGB 1936 (EPSG:4277) onto WGS 84"
    rows = {row["what"]: row["detail"] for row in inspect(payload, "osgb.geojson")["report"]["transformed"]}
    assert rows["Coordinate system"] == (
        "Longitude and latitude from OSGB 1936 (EPSG:4277), moved onto WGS 84 before its outlines "
        "were read. Datum shift applied: OSGB 1936 → WGS 84 (EPSG:1314, about 2 m accuracy in "
        "Great Britain).")


def test_numbers_that_are_not_degrees_are_still_refused_by_name():
    document = {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "EPSG:4277"}},
                "features": [{"type": "Feature", "properties": {}, "geometry": {
                    "type": "Polygon", "coordinates": [[list(p) for p in _ring(400000, 100000, 500000, 200000)]]}}]}
    with pytest.raises(ValueError, match=r"names OSGB 1936 \(EPSG:4277\), longitude/latitude in degrees"):
        ti.geojson_field(json.dumps(document).encode())


def test_a_shapefile_on_osgb_degrees_is_moved_onto_wgs84():
    ring = _ring(-2.9493, 51.0, -1.0, 53.0)
    payload = zipped({"box.shp": shapefile([_polygon_record(1, [ring])]), "box.prj": OSGB_GEOGRAPHIC_PRJ})
    field, meta = ti.shapefile_field(payload, "box.zip", width=3600, height=1800)
    assert meta["crs"]["shift"]["code"] == "EPSG:1314"
    # At 0.1 degrees a cell, the box's west edge moves about 90 m west,
    # across the centre of the column beside it (-2.95).
    columns = np.flatnonzero(field.any(axis=0))
    plain = ti.shapefile_field(zipped({"box.shp": shapefile([_polygon_record(1, [ring])])}), "box.zip",
                               width=3600, height=1800)[0]
    assert columns[0] == np.flatnonzero(plain.any(axis=0))[0] - 1


def test_a_geotiff_on_osgb_degrees_is_resampled_where_its_datum_puts_it():
    """Height is each pixel's own OSGB 1936 longitude: linear, so the WGS 84
    raster must give back, at each pixel, the OSGB longitude of its centre."""
    system = crs.from_epsg(4277)
    pixel, west, north = 0.01, -3.0, 53.0
    values = np.tile(west + (np.arange(60) + 0.5) * pixel, (40, 1)) * 1000
    tiff = _geotiff(values, pixel, (west, north), _keys((1024, 2), (2048, 4277)))
    source = read_source(tiff, "osgb.tif")
    meta = source["geotiff"]
    assert meta["crs"]["shift"]["code"] == "EPSG:1314" and meta["reprojected"]["from"] == "OSGB 1936 (EPSG:4277)"
    out_west, out_south, out_east, out_north = meta["reprojected"]["extent"]
    assert -0.0018 < out_west - west < -0.0012 and 0.0003 < out_north - north < 0.0006
    dlon, dlat = meta["pixel_size"]
    rows, cols = np.mgrid[0:source["field"].shape[0], 0:source["field"].shape[1]]
    lon, lat = system.from_lonlat(out_west + (cols + 0.5) * dlon, out_north - (rows + 0.5) * dlat)
    inside = (lon > west + pixel) & (lon < west + 59 * pixel) & (lat < north - pixel) & (lat > north - 39 * pixel)
    assert inside.sum() > 1500
    np.testing.assert_allclose(source["field"][inside], lon[inside] * 1000, atol=1e-6, rtol=0)
