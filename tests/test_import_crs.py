"""Map imports that say they are in Web Mercator or a UTM zone (world/crs.py).

A tester's GIS files arrived in metres: a shapefile exported in its UTM zone,
a GeoJSON written by a web-map tool in EPSG:3857, a DEM tile in UTM. Each
was refused, or read as if its metres were a picture. The coordinate system
is now read from what the file says -- a shapefile's .prj, a GeoTIFF's
GeoKeys, a GeoJSON crs member -- and the coordinates turned back into
longitude and latitude before the import reads them.

Reference values, and where they come from:

* IOGP Publication 373-7-2, Geomatics Guidance Note 7 part 2 (the EPSG
  guidance note on coordinate conversions), worked examples for Popular
  Visualisation Pseudo Mercator (EPSG method 1024) and Transverse Mercator
  (EPSG method 9807, OSGB 1936 / British National Grid);
* PROJ 9.8.1, ``cs2cs -f %.4f EPSG:4326 EPSG:<code>``, run on 2026-10-12, for
  the UTM points. The same comparison over 23,000 random points (UTM north
  and south, NAD83, ETRS89, GDA94, out to 9 degrees from the central
  meridian) agreed to under a micrometre, PROJ's printed precision.

Files already in longitude/latitude are tests/test_import_crs_neutrality.py.
"""
from __future__ import annotations

import io
import json
import re

import numpy as np
import pytest
from PIL import Image
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from test_terrain_imports import _polygon_record, shapefile, zipped
from world import crs
from world import terrain_interchange as ti
from world.geojson_geometry import read as read_geometry
from world.import_workshop import inspect, read_source

# ---------------------------------------------------------------------------
# WKT as real tools write it (PROJ 9.8.1 projinfo, ESRI's dialect from ArcGIS)
# ---------------------------------------------------------------------------

ESRI_WEB_MERCATOR = (
    'PROJCS["WGS_1984_Web_Mercator_Auxiliary_Sphere",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
    'SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",'
    '0.0174532925199433]],PROJECTION["Mercator_Auxiliary_Sphere"],PARAMETER["False_Easting",0.0],'
    'PARAMETER["False_Northing",0.0],PARAMETER["Central_Meridian",0.0],PARAMETER['
    '"Standard_Parallel_1",0.0],PARAMETER["Auxiliary_Sphere_Type",0.0],UNIT["Meter",1.0]]')
GDAL_PSEUDO_MERCATOR = (
    'PROJCS["WGS 84 / Pseudo-Mercator",GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",'
    '6378137,298.257223563,AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM['
    '"Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY['
    '"EPSG","9122"]],AUTHORITY["EPSG","4326"]],PROJECTION["Mercator_1SP"],PARAMETER['
    '"central_meridian",0],PARAMETER["scale_factor",1],PARAMETER["false_easting",0],PARAMETER['
    '"false_northing",0],UNIT["metre",1,AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],AXIS['
    '"Northing",NORTH],EXTENSION["PROJ4","+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 '
    '+x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +wktext +no_defs"],AUTHORITY["EPSG","3857"]]')
WORLD_MERCATOR = (
    'PROJCS["WGS 84 / World Mercator",GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",'
    '6378137,298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],'
    'PROJECTION["Mercator_1SP"],PARAMETER["central_meridian",0],PARAMETER["scale_factor",1],'
    'PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1]]')
ESRI_UTM_33N = (
    'PROJCS["WGS_1984_UTM_Zone_33N",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID['
    '"WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",'
    '0.0174532925199433]],PROJECTION["Transverse_Mercator"],PARAMETER["False_Easting",500000.0],'
    'PARAMETER["False_Northing",0.0],PARAMETER["Central_Meridian",15.0],PARAMETER['
    '"Scale_Factor",0.9996],PARAMETER["Latitude_Of_Origin",0.0],UNIT["Meter",1.0]]')
GDAL_UTM_33S = (
    'PROJCS["WGS 84 / UTM zone 33S",GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,'
    '298.257223563,AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,'
    'AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],'
    'AUTHORITY["EPSG","4326"]],PROJECTION["Transverse_Mercator"],PARAMETER["latitude_of_origin",0],'
    'PARAMETER["central_meridian",15],PARAMETER["scale_factor",0.9996],PARAMETER['
    '"false_easting",500000],PARAMETER["false_northing",10000000],UNIT["metre",1,AUTHORITY['
    '"EPSG","9001"]],AXIS["Easting",EAST],AXIS["Northing",NORTH],AUTHORITY["EPSG","32733"]]')
WKT2_UTM_33N = (
    'PROJCRS["WGS 84 / UTM zone 33N",BASEGEOGCRS["WGS 84",ENSEMBLE["World Geodetic System 1984 '
    'ensemble",MEMBER["World Geodetic System 1984 (Transit)"],MEMBER["World Geodetic System 1984 '
    '(G2296)"],ELLIPSOID["WGS 84",6378137,298.257223563,LENGTHUNIT["metre",1]],ENSEMBLEACCURACY['
    '2.0]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4326]],'
    'CONVERSION["UTM zone 33N",METHOD["Transverse Mercator",ID["EPSG",9807]],PARAMETER["Latitude '
    'of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8801]],PARAMETER['
    '"Longitude of natural origin",15,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],'
    'PARAMETER["Scale factor at natural origin",0.9996,SCALEUNIT["unity",1],ID["EPSG",8805]],'
    'PARAMETER["False easting",500000,LENGTHUNIT["metre",1],ID["EPSG",8806]],PARAMETER["False '
    'northing",0,LENGTHUNIT["metre",1],ID["EPSG",8807]]],CS[Cartesian,2],AXIS["(E)",east,ORDER[1],'
    'LENGTHUNIT["metre",1]],AXIS["(N)",north,ORDER[2],LENGTHUNIT["metre",1]],USAGE[SCOPE['
    '"Navigation and medium accuracy spatial referencing."],AREA["Between 12°E and 18°E"],'
    'BBOX[0,12,84,18]],ID["EPSG",32633]]')
GDAL_LAMBERT_93 = (
    'PROJCS["RGF93 v1 / Lambert-93",GEOGCS["RGF93 v1",DATUM["Reseau_Geodesique_Francais_1993_v1",'
    'SPHEROID["GRS 1980",6378137,298.257222101,AUTHORITY["EPSG","7019"]],AUTHORITY["EPSG",'
    '"6171"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,'
    'AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4171"]],PROJECTION['
    '"Lambert_Conformal_Conic_2SP"],PARAMETER["latitude_of_origin",46.5],PARAMETER['
    '"central_meridian",3],PARAMETER["standard_parallel_1",49],PARAMETER["standard_parallel_2",44],'
    'PARAMETER["false_easting",700000],PARAMETER["false_northing",6600000],UNIT["metre",1,'
    'AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],AXIS["Northing",NORTH],AUTHORITY["EPSG",'
    '"2154"]]')
ESRI_NAD83 = (
    'GEOGCS["GCS_North_American_1983",DATUM["D_North_American_1983",SPHEROID["GRS_1980",'
    '6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')
GDAL_BRITISH_NATIONAL_GRID = (
    'PROJCS["OSGB 1936 / British National Grid",GEOGCS["OSGB 1936",DATUM["OSGB_1936",SPHEROID['
    '"Airy 1830",6377563.396,299.3249646]],PRIMEM["Greenwich",0],UNIT["degree",'
    '0.0174532925199433]],PROJECTION["Transverse_Mercator"],PARAMETER["latitude_of_origin",49],'
    'PARAMETER["central_meridian",-2],PARAMETER["scale_factor",0.9996012717],PARAMETER['
    '"false_easting",400000],PARAMETER["false_northing",-100000],UNIT["metre",1],AUTHORITY['
    '"EPSG","27700"]]')
ESRI_IDAHO_WEST_FEET = (
    'PROJCS["NAD_1983_StatePlane_Idaho_West_FIPS_1103_Feet",GEOGCS["GCS_North_American_1983",'
    'DATUM["D_North_American_1983",SPHEROID["GRS_1980",6378137.0,298.257222101]],PRIMEM['
    '"Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],'
    'PARAMETER["False_Easting",2624666.667],PARAMETER["False_Northing",0.0],PARAMETER['
    '"Central_Meridian",-115.75],PARAMETER["Scale_Factor",0.999933333],PARAMETER['
    '"Latitude_Of_Origin",41.6666666666667],UNIT["US survey foot",0.304800609601219]]')

ADVICE = "reproject to WGS 84 (EPSG:4326), Web Mercator or UTM and import again"


# ---------------------------------------------------------------------------
# The projections, against published values
# ---------------------------------------------------------------------------

def test_web_mercator_matches_the_published_values():
    web = crs.from_epsg(3857)
    # The edge of the web map: pi times the WGS 84 semi-major axis.
    x, y = web.from_lonlat(180.0, 0.0)
    assert float(x) == pytest.approx(20037508.3428, abs=1e-4)
    assert float(y) == 0.0
    # The point EPSG Guidance Note 7-2 works through for Popular Visualisation
    # Pseudo Mercator, 24°22'54.433"N 100°20'00.000"W: E -11 169 055.58 m,
    # N 2 800 000.00 m (PROJ 9.8.1: -11169055.5763, 2800000.0031).
    lat = 24 + 22 / 60 + 54.433 / 3600
    x, y = web.from_lonlat(-(100 + 20 / 60), lat)
    assert (float(x), float(y)) == pytest.approx((-11169055.58, 2800000.00), abs=0.01)
    lon, back = web.to_lonlat(-11169055.58, 2800000.00)
    # The published metres are rounded to the centimetre; so is the way back.
    assert (float(lon), float(back)) == pytest.approx((-(100 + 20 / 60), lat), abs=1e-7)


@pytest.mark.parametrize("code, lon, lat, easting, northing", [
    # PROJ 9.8.1: cs2cs -f %.4f EPSG:4326 EPSG:<code>
    (32633, 15.0, 52.0, 500000.0000, 5761038.2126),       # on the central meridian
    (32756, 151.2153, -33.8568, 334900.5697, 6252288.7529),  # Sydney, southern
    (32760, 174.8, -41.3, 315812.1865, 5425604.7410),     # Wellington, zone 60S
])
def test_utm_matches_proj(code, lon, lat, easting, northing):
    zone = crs.from_epsg(code)
    x, y = zone.from_lonlat(lon, lat)
    assert (float(x), float(y)) == pytest.approx((easting, northing), abs=1e-3)
    back_lon, back_lat = zone.to_lonlat(easting, northing)
    assert (float(back_lon), float(back_lat)) == pytest.approx((lon, lat), abs=1e-8)


def test_transverse_mercator_read_from_wkt_matches_the_guidance_note():
    """The point EPSG Guidance Note 7-2 works through for Transverse Mercator:
    OSGB 1936 / British National Grid at 50°30'N 0°30'E, which PROJ 9.8.1
    (cs2cs EPSG:4277 EPSG:27700) puts at E 577274.9838, N 69740.4923. Not
    UTM: an origin at 49°N, a scale factor of its own, a false northing below
    zero, and the Airy ellipsoid read from the WKT."""
    grid = crs.from_wkt(GDAL_BRITISH_NATIONAL_GRID)
    assert grid.kind == crs.TRANSVERSE_MERCATOR and grid.code == "EPSG:27700"
    x, y = grid.from_lonlat(0.5, 50.5, datum=False)
    assert (float(x), float(y)) == pytest.approx((577274.9838, 69740.4923), abs=1e-3)
    assert "OSGB 1936 → WGS 84 (EPSG:1314" in grid.datum_note


def test_a_projection_in_us_survey_feet_stays_in_feet():
    """PROJ 9.8.1: cs2cs EPSG:4269 EPSG:2243, 43.6N 116.2W ->
    2505467.4941, 704885.6621 US survey feet."""
    idaho = crs.from_wkt(ESRI_IDAHO_WEST_FEET)
    assert idaho.unit_name == "US survey foot"
    x, y = idaho.from_lonlat(-116.2, 43.6)
    assert (float(x), float(y)) == pytest.approx((2505467.4941, 704885.6621), abs=3e-3)


def test_projections_round_trip_inside_their_zones():
    rng = np.random.default_rng(3)
    for code, lat_range in ((32601, (0, 84)), (32633, (0, 84)), (32733, (-80, 0)),
                            (26910, (0, 84)), (25832, (0, 84)), (3857, (-85, 85))):
        system = crs.from_epsg(code)
        lon = (system.lon0 + rng.uniform(-3.5, 3.5, 500) + 180) % 360 - 180
        lat = rng.uniform(*lat_range, 500)
        back_lon, back_lat = system.to_lonlat(*system.from_lonlat(lon, lat))
        assert np.abs((back_lon - lon + 180) % 360 - 180).max() < 1e-9, code
        assert np.abs(back_lat - lat).max() < 1e-9, code


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("wkt, kind, code, lon0, false_northing", [
    (ESRI_WEB_MERCATOR, crs.WEB_MERCATOR, "", 0.0, 0.0),
    (GDAL_PSEUDO_MERCATOR, crs.WEB_MERCATOR, "EPSG:3857", 0.0, 0.0),
    (GDAL_PSEUDO_MERCATOR.replace(',AUTHORITY["EPSG","3857"]]', ']'), crs.WEB_MERCATOR, "", 0.0, 0.0),
    (ESRI_UTM_33N, crs.TRANSVERSE_MERCATOR, "", 15.0, 0.0),
    (GDAL_UTM_33S, crs.TRANSVERSE_MERCATOR, "EPSG:32733", 15.0, 10000000.0),
    (WKT2_UTM_33N, crs.TRANSVERSE_MERCATOR, "EPSG:32633", 15.0, 0.0),
    # WKT 2 with every ID removed: read from its CONVERSION alone.
    (re.sub(r',ID\["EPSG",\d+\]', '', WKT2_UTM_33N), crs.TRANSVERSE_MERCATOR, "", 15.0, 0.0),
    # A bare name fixes every parameter of a UTM zone.
    ('PROJCS["WGS 84 / UTM zone 31N",GEOGCS["WGS 84"]]', crs.TRANSVERSE_MERCATOR, "", 3.0, 0.0),
    ('PROJCS["NAD83 / UTM zone 10N"]', crs.TRANSVERSE_MERCATOR, "", -123.0, 0.0),
    ('PROJCS["Popular_Visualisation_Pseudo_Mercator"]', crs.WEB_MERCATOR, "", 0.0, 0.0),
])
def test_a_prj_says_which_system_it_is(wkt, kind, code, lon0, false_northing):
    found = crs.from_wkt(wkt)
    assert found.kind == kind
    assert found.code == code
    assert found.lon0 == pytest.approx(lon0)
    assert found.false_northing == pytest.approx(false_northing)
    if kind == crs.TRANSVERSE_MERCATOR:
        assert found.k0 == pytest.approx(0.9996)


def test_a_geographic_prj_is_longitude_latitude_and_names_a_foreign_datum():
    wgs84 = crs.from_wkt('GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,'
                         '298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],'
                         'AUTHORITY["EPSG","4326"]]')
    assert wgs84.geographic and wgs84.code == "EPSG:4326" and wgs84.datum_note == ""
    nad83 = crs.from_wkt(ESRI_NAD83)
    assert nad83.geographic and nad83.datum == "NAD83"
    assert "read as WGS 84" in nad83.datum_note and "not applied" in nad83.datum_note


def test_a_projection_cartovox_cannot_undo_is_refused_by_name():
    assert crs.from_wkt(GDAL_LAMBERT_93).kind == crs.LAMBERT_CONFORMAL_CONIC
    assert crs.from_wkt(WORLD_MERCATOR).kind == crs.MERCATOR
    # Never a guess: a name with a zone but no hemisphere is not a UTM zone.
    with pytest.raises(crs.CRSError) as caught:
        crs.from_wkt('PROJCS["WGS 84 / UTM zone 33",GEOGCS["WGS 84"]]')
    assert "hemisphere" in str(caught.value)


def test_a_prj_that_is_not_wkt_is_unreadable_rather_than_unsupported():
    for text in ("", "hello", 'PROJCS["unfinished"'):
        with pytest.raises(crs.CRSError) as caught:
            crs.from_wkt(text)
        assert caught.value.unreadable


@pytest.mark.parametrize("member, code", [
    ({"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::3857"}}, "EPSG:3857"),
    ({"type": "name", "properties": {"name": "EPSG:32633"}}, "EPSG:32633"),
    ({"type": "name", "properties": {"name": "http://www.opengis.net/def/crs/EPSG/0/32733"}},
     "EPSG:32733"),
    ({"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}, "OGC:CRS84"),
    ({"type": "EPSG", "properties": {"code": 102100}}, "EPSG:102100"),
])
def test_a_geojson_crs_member_says_which_system_it_is(member, code):
    assert crs.from_geojson({"type": "FeatureCollection", "crs": member}).code == code
    assert crs.from_geojson({"type": "FeatureCollection", "features": []}) is None


def test_unknown_systems_are_refused_by_what_the_file_said():
    with pytest.raises(crs.CRSError) as caught:
        crs.from_name("EPSG:31300")
    assert str(caught.value) == f"EPSG:31300 (BD72 / Belge Lambert 72) is not supported yet; {ADVICE}"
    with pytest.raises(crs.CRSError) as caught:
        crs.from_name("urn:ogc:def:crs:EPSG::99999")
    assert str(caught.value) == f"EPSG:99999 is not supported yet; {ADVICE}"
    with pytest.raises(crs.CRSError) as caught:
        crs.from_geojson({"crs": {"type": "link", "properties": {"href": "http://x/crs.wkt"}}})
    assert "only as a link" in str(caught.value)


# ---------------------------------------------------------------------------
# Shapefiles
# ---------------------------------------------------------------------------

def _box(west, south, east, north, steps=24):
    """A clockwise ring, densified so its projected edges stay straight in
    degrees (a projected straight line is a curve on the globe)."""
    t = np.linspace(0.0, 1.0, steps, endpoint=False)
    edges = [np.column_stack([np.full(steps, west), south + t * (north - south)]),
             np.column_stack([west + t * (east - west), np.full(steps, north)]),
             np.column_stack([np.full(steps, east), north - t * (north - south)]),
             np.column_stack([east - t * (east - west), np.full(steps, south)])]
    ring = np.vstack(edges + [edges[0][:1]])
    return [(float(x), float(y)) for x, y in ring]


def _projected(ring, system):
    x, y = system.from_lonlat(*np.asarray(ring).T)
    out = [(float(a), float(b)) for a, b in zip(x, y)]
    out[-1] = out[0]
    return out


@pytest.mark.parametrize("prj, system", [
    (ESRI_UTM_33N, crs.from_epsg(32633)),
    (GDAL_UTM_33S, crs.from_epsg(32733)),
    (ESRI_WEB_MERCATOR, crs.from_epsg(3857)),
])
def test_a_projected_shapefile_lands_where_its_degrees_would(prj, system):
    south = system.false_northing > 0
    box = _box(10.0, -48.0 if south else 40.0, 20.0, -40.0 if south else 48.0)
    lonlat = shapefile([_polygon_record(1, [box])])
    projected = shapefile([_polygon_record(1, [_projected(box, system)])])
    expected, _ = ti.shapefile_field(lonlat, "box.shp")
    field, meta = ti.shapefile_field(zipped({"box.shp": projected, "box.prj": prj}), "box.zip")
    assert expected.sum() > 500
    assert int((field != expected).sum()) <= 2
    assert meta["crs"]["reprojected"] is True


def test_a_utm_shapefile_reports_its_reprojection_in_the_review():
    system = crs.from_epsg(32633)
    rings = [_projected(_box(10.0, 40.0, 20.0, 48.0), system)]
    payload = zipped({"box.shp": shapefile([_polygon_record(1, rings)]),
                      "box.prj": ESRI_UTM_33N})
    source = read_source(payload, "box.zip")
    assert source["units"] == ("land mask, from a shapefile of 1 outline, reprojected from "
                               "WGS 1984 UTM Zone 33N to longitude/latitude")
    report = inspect(payload, "box.zip")["report"]
    rows = {row["what"]: row["detail"] for row in report["transformed"]}
    assert rows["Coordinate system"] == ("Reprojected from WGS 1984 UTM Zone 33N to "
                                         "longitude/latitude before its outlines were read.")


def test_cartovox_own_planet_prj_comes_back_as_it_went_out():
    """The GeoPackage and scientific export carry a "Fantasy Planet" sphere
    (world/scientific_export._crs_wkt). A shapefile saved from it in a GIS is
    longitude/latitude on that sphere: read exactly as without a .prj, and
    the review says its datum is used as it is -- not "read as WGS 84"."""
    from world.scientific_export import _crs_wkt

    box = _box(10.0, 40.0, 20.0, 48.0)
    shp = shapefile([_polygon_record(1, [box])])
    planet = zipped({"box.shp": shp, "box.prj": _crs_wkt(6100.0)})
    field, meta = ti.shapefile_field(planet, "box.zip")
    assert np.array_equal(field, ti.shapefile_field(zipped({"box.shp": shp}), "box.zip")[0])
    assert meta["crs"]["reprojected"] is False
    report = inspect(planet, "box.zip")["report"]
    rows = {row["what"]: row["detail"] for row in report["preserved"]}
    assert rows["Coordinate system"] == (
        "Longitude and latitude from Fantasy Planet, used as supplied. Its datum, "
        "Fantasy Sphere, is not WGS 84; its coordinates are used as they are, with no "
        "shift applied.")
    assert not any(row["what"] == "Coordinate system" for row in report["uncertain"])


def test_a_shapefile_in_an_unsupported_system_is_refused_by_its_name():
    lambert = shapefile([_polygon_record(1, [[(600000, 6600000), (600000, 6700000),
                                              (700000, 6700000), (700000, 6600000),
                                              (600000, 6600000)]])])
    with pytest.raises(ValueError) as caught:
        read_source(zipped({"fr.shp": lambert, "fr.prj": GDAL_LAMBERT_93.replace("2154", "31300").replace("Lambert_Conformal_Conic_2SP", "Lambert_Conformal_Conic_2SP_Belgium")}), "fr.zip")
    assert str(caught.value) == ("That shapefile is in EPSG:31300 (RGF93 v1 / Lambert-93), "
                                 f"which is not supported yet; {ADVICE}")


# ---------------------------------------------------------------------------
# GeoJSON
# ---------------------------------------------------------------------------

def _geojson(ring, crs_member=None, river=None):
    features = [{"type": "Feature", "properties": {},
                 "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in ring]]}}]
    if river:
        features.append({"type": "Feature", "properties": {"waterway": "river", "name": "Ash"},
                         "geometry": {"type": "LineString", "coordinates": river}})
    document = {"type": "FeatureCollection", "features": features}
    if crs_member is not None:
        document["crs"] = crs_member
    return json.dumps(document).encode()


@pytest.mark.parametrize("member, code", [
    ({"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::3857"}}, 3857),
    ({"type": "name", "properties": {"name": "EPSG:32633"}}, 32633),
    ({"type": "EPSG", "properties": {"code": 32633}}, 32633),
])
def test_a_geojson_with_a_crs_lands_where_its_degrees_would(member, code):
    system = crs.from_epsg(code)
    box = _box(10.0, 40.0, 20.0, 48.0)
    river = [[12.0, 41.0], [14.0, 43.0], [16.0, 45.0]]
    plain = _geojson(box, river=river)
    projected = _geojson(_projected(box, system), member,
                         [list(map(float, system.from_lonlat(*p))) for p in river])
    assert int((ti.geojson_field(projected) != ti.geojson_field(plain)).sum()) <= 2
    # The rivers, roads and towns beside the coastline move with it.
    assert read_geometry(json.loads(projected))["rivers"] == \
        read_geometry(json.loads(plain))["rivers"]
    source = read_source(projected, "box.geojson")
    assert source["units"] == f"land mask, reprojected from {system.label} to longitude/latitude"


def test_a_geojson_in_metres_that_names_no_system_is_told_to_name_it():
    """RFC 7946 is longitude/latitude, so a file without a crs is read as
    degrees -- and one whose numbers cannot be degrees is told so, not
    wrapped in "neither a GeoJSON coastline, Merak map nor an Azgaar"."""
    metres = _geojson(_projected(_box(10.0, 40.0, 20.0, 48.0), crs.from_epsg(32633)))
    for name in ("box.geojson", "box.json"):
        with pytest.raises(ValueError) as caught:
            read_source(metres, name)
        message = str(caught.value)
        assert "longitude/latitude in degrees" in message
        assert '"crs" member' in message and "EPSG:4326" in message
        assert "Azgaar" not in message


def test_a_geojson_in_an_unsupported_system_is_refused_by_name():
    lambert = _geojson([[600000, 6600000], [600000, 6700000], [700000, 6700000],
                        [700000, 6600000], [600000, 6600000]],
                       {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::31300"}})
    for name in ("fr.geojson", "fr.json"):
        with pytest.raises(ValueError) as caught:
            read_source(lambert, name)
        assert str(caught.value) == (
            f"EPSG:31300 (BD72 / Belge Lambert 72) is not supported yet; {ADVICE}")


# ---------------------------------------------------------------------------
# GeoTIFF
# ---------------------------------------------------------------------------

def _geotiff(values, pixel, origin, geokeys, nodata=None, tie_pixel=(0.0, 0.0)):
    info = ImageFileDirectory_v2()
    info[ti.GEOTIFF_PIXEL_SCALE] = (pixel, pixel, 0.0)
    info[ti.GEOTIFF_TIEPOINT] = (tie_pixel[0], tie_pixel[1], 0.0, origin[0], origin[1], 0.0)
    info.tagtype[crs.GEOKEY_DIRECTORY] = 3
    info[crs.GEOKEY_DIRECTORY] = tuple(geokeys)
    if nodata is not None:
        info[ti.GEOTIFF_NODATA] = str(nodata)
    buffer = io.BytesIO()
    Image.fromarray(values.astype(np.float32), mode="F").save(
        buffer, format="TIFF", tiffinfo=info)
    return buffer.getvalue()


def _keys(*pairs, raster=1):
    """A GeoKey directory: (key, value) pairs stored inline."""
    entries = [(1025, raster)] + list(pairs)
    flat = [1, 1, 0, len(entries)]
    for key, value in entries:
        flat += [key, 0, 1, value]
    return flat


UTM_KEYS = _keys((1024, 1), (3072, 32633))
X0, Y0, PIXEL = 450000.0, 5800000.0, 1000.0


def _easting_dem(nodata_block=False):
    """100 x 80 km of UTM 33N whose height is its own easting in km: linear,
    so bilinear resampling must reproduce it exactly."""
    values = np.tile((X0 + (np.arange(100) + 0.5) * PIXEL) / 1000.0, (80, 1))
    if nodata_block:
        values[30:40, 40:50] = -9999.0
    return values


def _sampled(source, system):
    """Each output pixel's value beside the easting of its own centre."""
    meta = source["geotiff"]
    west, _south, _east, north = meta["reprojected"]["extent"]
    dlon, dlat = meta["pixel_size"]
    rows, cols = np.mgrid[0:source["field"].shape[0], 0:source["field"].shape[1]]
    east, northing = system.from_lonlat(west + (cols + 0.5) * dlon, north - (rows + 0.5) * dlat)
    return source["field"], east, northing


def test_a_utm_geotiff_is_resampled_onto_longitude_and_latitude():
    source = read_source(_geotiff(_easting_dem(), PIXEL, (X0, Y0), UTM_KEYS), "utm.tif")
    meta = source["geotiff"]
    assert meta["degrees"] is True
    assert abs(meta["size"][0] * meta["size"][1] - 8000) < 400   # about the source's pixels
    assert "spanning 1.46" in source["units"] and "degrees" in source["units"]
    assert "reprojected from WGS 84 / UTM zone 33N (EPSG:32633) to longitude/latitude" \
        in source["units"]
    field, east, north = _sampled(source, crs.from_epsg(32633))
    inside = ((east > X0 + PIXEL) & (east < X0 + 99 * PIXEL)
              & (north < Y0 - PIXEL) & (north > Y0 - 79 * PIXEL))
    assert inside.sum() > 6000
    assert np.abs(field[inside] - east[inside] / 1000.0).max() < 1e-6
    # The corners a rotated tile leaves are outside it, and read as sea.
    assert meta["reprojected"]["outside_footprint_pixels"] > 0
    assert source["crs"]["grid"]["source_size"] == [100, 80]


def test_a_gap_in_high_ground_is_filled_when_a_geotiff_is_reprojected():
    source = read_source(_geotiff(_easting_dem(nodata_block=True), PIXEL, (X0, Y0),
                                  UTM_KEYS, nodata=-9999), "gaps.tif")
    field, east, north = _sampled(source, crs.from_epsg(32633))
    hole = ((east > X0 + 41 * PIXEL) & (east < X0 + 49 * PIXEL)
            & (north < Y0 - 31 * PIXEL) & (north > Y0 - 39 * PIXEL))
    assert hole.sum() > 30
    # A survey gap on a plateau 450-550 m high: neither -9999 nor a sea, but
    # the ground around it. This DEM's height is its own easting.
    around = field[:, np.any(hole, axis=0)][~np.any(hole, axis=1)]
    around = around[around > 0]
    assert around.min() - 1 <= field[hole].min() and field[hole].max() <= around.max() + 1
    assert source["geotiff"]["filled_pixels"] >= hole.sum()
    assert "inside high ground filled" in source["units"]


def test_a_pixel_is_point_geotiff_lands_half_a_pixel_over():
    """GTRasterTypeGeoKey 2 ties the model coordinates to a pixel's centre;
    the same raster tied by its corner must come out identical."""
    corner = read_source(_geotiff(_easting_dem(), PIXEL, (X0, Y0), UTM_KEYS), "a.tif")
    centre = read_source(_geotiff(_easting_dem(), PIXEL, (X0 + PIXEL / 2, Y0 - PIXEL / 2),
                                  _keys((1024, 1), (3072, 32633), raster=2)), "b.tif")
    assert np.allclose(centre["field"], corner["field"], atol=1e-9)


def test_user_defined_utm_geokeys_read_like_the_epsg_code():
    """ProjectedCSType "user-defined" with ProjectionGeoKey 16033 (UTM 33N)
    on GeographicType 4326, the way some older writers spell EPSG:32633."""
    by_code = read_source(_geotiff(_easting_dem(), PIXEL, (X0, Y0), UTM_KEYS), "a.tif")
    by_keys = read_source(_geotiff(_easting_dem(), PIXEL, (X0, Y0), _keys(
        (1024, 1), (2048, 4326), (3072, 32767), (3074, 16033))), "b.tif")
    assert np.array_equal(by_code["field"], by_keys["field"])


def test_a_web_mercator_geotiff_is_resampled_onto_longitude_and_latitude():
    """Web Mercator stretches north: a height equal to the source's own
    northing, resampled, must match the northing of each output centre."""
    y0 = 6000000.0
    values = np.tile(((y0 - (np.arange(80) + 0.5) * PIXEL) / 1000.0)[:, None], (1, 100))
    source = read_source(_geotiff(values, PIXEL, (1000000.0, y0),
                                  _keys((1024, 1), (3072, 3857))), "tiles.tif")
    assert "reprojected from WGS 84 / Pseudo-Mercator (EPSG:3857)" in source["units"]
    field, east, north = _sampled(source, crs.from_epsg(3857))
    inside = ((east > 1000000.0 + PIXEL) & (east < 1000000.0 + 99 * PIXEL)
              & (north < y0 - PIXEL) & (north > y0 - 79 * PIXEL))
    assert inside.sum() > 4000
    assert np.abs(field[inside] - north[inside] / 1000.0).max() < 1e-6


def test_a_geotiff_in_an_unsupported_system_is_read_as_before_and_says_why():
    """An unsupported system still imports in its own grid with a warning.

    The owner decision about stricter refusal remains open.
    """
    values = (np.indices((40, 50))[0] * 3.0).astype(np.float32)
    payload = _geotiff(values, 30.0, (700000.0, 6600000.0), _keys((1024, 1), (3072, 31300)))
    source = read_source(payload, "france.tif")
    assert source["kind"] == "elevation-metres"
    assert source["field"].shape == (40, 50)
    assert source["geotiff"]["degrees"] is False
    assert "EPSG:31300 (BD72 / Belge Lambert 72), which is not supported yet" in source["crs"]["refused"]
    assert "read in its own grid" in source["units"]
    report = inspect(payload, "france.tif")["report"]
    rows = {row["what"]: row["detail"] for row in report["uncertain"]}
    assert rows["Coordinate system"].startswith("That GeoTIFF is in EPSG:31300 (BD72 / Belge Lambert 72)")
    assert "no place on the globe" in rows["Coordinate system"]
