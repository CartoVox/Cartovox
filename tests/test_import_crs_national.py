"""National grids, Lambert Azimuthal Equal Area, Swiss oblique Mercator and LCC 1SP.

Delta V9: SWEREF99 TM (3006), NZTM2000 (2193), Australian Albers (3577) and
LCC Europe (3034) were refused by code although their methods were read;
LAEA (3035 and the polar grids), the Swiss LV95/LV03 grids (Hotine oblique
Mercator variant B) and one-parallel Lambert (the NTF zones) were refused
outright. world/crs.py now reads all of them.

Reference values, and where they come from:

* IOGP Publication 373-7-2, Geomatics Guidance Note 7 part 2, worked examples
  for Lambert Azimuthal Equal Area (ETRS89 / LAEA Europe), Lambert Conic
  Conformal 1SP (JAD69 / Jamaica National Grid) and Hotine Oblique Mercator
  variant B (Timbalai 1948 / RSO Borneo). GN7-2 prints centimetres; the
  sub-millimetre values beside them are PROJ's for the same points.
* PROJ 9.8.1, ``proj -f %.9f`` with each code's own definition (``projinfo
  -o PROJ EPSG:<code>``, datum shift removed), run on 2026-10-15. A 400-point
  comparison per code over its area agreed to under 0.0001 mm. PROJ is the
  offline oracle only; nothing here needs pyproj.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import replace

import numpy as np
import pytest

from test_import_crs import _geojson, _geotiff, _keys, _sampled
from test_import_crs_extended import _user_tags
from test_terrain_imports import _polygon_record, shapefile, zipped
from world import crs
from world import terrain_interchange as ti
from world.import_workshop import inspect, read_source

# ---------------------------------------------------------------------------
# WKT as PROJ 9.8.1 writes it (projinfo -o WKT1_GDAL / WKT1_ESRI / WKT2_2019)
# ---------------------------------------------------------------------------

GDAL_LAEA_EUROPE = (
    'PROJCS["ETRS89-extended / LAEA Europe",GEOGCS["ETRS89",DATUM["European_Terrestrial_Reference_'
    'System_1989",SPHEROID["GRS 1980",6378137,298.257222101,AUTHORITY["EPSG","7019"]],AUTHORITY['
    '"EPSG","6258"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,'
    'AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4258"]],PROJECTION["Lambert_Azimuthal_Equal_Area"],'
    'PARAMETER["latitude_of_center",52],PARAMETER["longitude_of_center",10],PARAMETER["false_easting",'
    '4321000],PARAMETER["false_northing",3210000],UNIT["metre",1,AUTHORITY["EPSG","9001"]],AUTHORITY['
    '"EPSG","3035"]]')
ESRI_LAEA_EUROPE = (
    'PROJCS["ETRS_1989_LAEA",GEOGCS["GCS_ETRS_1989",DATUM["D_ETRS_1989",SPHEROID["GRS_1980",6378137.0,'
    '298.257222101]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["Lambert_'
    'Azimuthal_Equal_Area"],PARAMETER["False_Easting",4321000.0],PARAMETER["False_Northing",3210000.0],'
    'PARAMETER["Central_Meridian",10.0],PARAMETER["Latitude_Of_Origin",52.0],UNIT["Meter",1.0]]')
ESRI_LAEA_BERING = (
    'PROJCS["WGS_1984_North_Pole_LAEA_Bering_Sea",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID['
    '"WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
    'PROJECTION["Lambert_Azimuthal_Equal_Area"],PARAMETER["False_Easting",0.0],PARAMETER["False_'
    'Northing",0.0],PARAMETER["Central_Meridian",180.0],PARAMETER["Latitude_Of_Origin",90.0],UNIT['
    '"Meter",1.0]]')
WKT2_LAEA_EUROPE = (
    'PROJCRS["ETRS89-extended / LAEA Europe",BASEGEOGCRS["ETRS89",ENSEMBLE["European Terrestrial '
    'Reference System 1989 ensemble",MEMBER["European Terrestrial Reference Frame 1989"],MEMBER['
    '"European Terrestrial Reference Frame 2020"],ELLIPSOID["GRS 1980",6378137,298.257222101,'
    'LENGTHUNIT["metre",1]],ENSEMBLEACCURACY[0.1]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",'
    '0.0174532925199433]],ID["EPSG",4258]],CONVERSION["Europe Equal Area 2001",METHOD["Lambert '
    'Azimuthal Equal Area",ID["EPSG",9820]],PARAMETER["Latitude of natural origin",52,ANGLEUNIT['
    '"degree",0.0174532925199433],ID["EPSG",8801]],PARAMETER["Longitude of natural origin",10,'
    'ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],PARAMETER["False easting",4321000,'
    'LENGTHUNIT["metre",1],ID["EPSG",8806]],PARAMETER["False northing",3210000,LENGTHUNIT["metre",1],'
    'ID["EPSG",8807]]],CS[Cartesian,2],AXIS["northing (Y)",north,ORDER[1],LENGTHUNIT["metre",1]],'
    'AXIS["easting (X)",east,ORDER[2],LENGTHUNIT["metre",1]],ID["EPSG",3035]]')
GDAL_LV95 = (
    'PROJCS["CH1903+ / LV95",GEOGCS["CH1903+",DATUM["CH1903+",SPHEROID["Bessel 1841",6377397.155,'
    '299.1528128,AUTHORITY["EPSG","7004"]],AUTHORITY["EPSG","6150"]],PRIMEM["Greenwich",0,AUTHORITY['
    '"EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG",'
    '"4150"]],PROJECTION["Hotine_Oblique_Mercator_Azimuth_Center"],PARAMETER["latitude_of_center",'
    '46.9524055555556],PARAMETER["longitude_of_center",7.43958333333333],PARAMETER["azimuth",90],'
    'PARAMETER["rectified_grid_angle",90],PARAMETER["scale_factor",1],PARAMETER["false_easting",'
    '2600000],PARAMETER["false_northing",1200000],UNIT["metre",1,AUTHORITY["EPSG","9001"]],AXIS['
    '"Easting",EAST],AXIS["Northing",NORTH],AUTHORITY["EPSG","2056"]]')
ESRI_LV95 = (
    'PROJCS["CH1903+_LV95",GEOGCS["GCS_CH1903+",DATUM["D_CH1903+",SPHEROID["Bessel_1841",6377397.155,'
    '299.1528128]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["Hotine_'
    'Oblique_Mercator_Azimuth_Center"],PARAMETER["False_Easting",2600000.0],PARAMETER["False_Northing",'
    '1200000.0],PARAMETER["Scale_Factor",1.0],PARAMETER["Azimuth",90.0],PARAMETER["Longitude_Of_'
    'Center",7.43958333333333],PARAMETER["Latitude_Of_Center",46.9524055555556],UNIT["Meter",1.0]]')
WKT2_LV95 = (
    'PROJCRS["CH1903+ / LV95",BASEGEOGCRS["CH1903+",DATUM["CH1903+",ELLIPSOID["Bessel 1841",'
    '6377397.155,299.1528128,LENGTHUNIT["metre",1]]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",'
    '0.0174532925199433]],ID["EPSG",4150]],CONVERSION["Swiss Oblique Mercator 1995",METHOD["Hotine '
    'Oblique Mercator (variant B)",ID["EPSG",9815]],PARAMETER["Latitude of projection centre",'
    '46.9524055555556,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8811]],PARAMETER["Longitude '
    'of projection centre",7.43958333333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8812]],'
    'PARAMETER["Azimuth at projection centre",90,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",'
    '8813]],PARAMETER["Angle from Rectified to Skew Grid",90,ANGLEUNIT["degree",0.0174532925199433],'
    'ID["EPSG",8814]],PARAMETER["Scale factor at projection centre",1,SCALEUNIT["unity",1],ID["EPSG",'
    '8815]],PARAMETER["Easting at projection centre",2600000,LENGTHUNIT["metre",1],ID["EPSG",8816]],'
    'PARAMETER["Northing at projection centre",1200000,LENGTHUNIT["metre",1],ID["EPSG",8817]]],CS['
    'Cartesian,2],AXIS["(E)",east,ORDER[1],LENGTHUNIT["metre",1]],AXIS["(N)",north,ORDER[2],'
    'LENGTHUNIT["metre",1]],ID["EPSG",2056]]')
GDAL_NTF_II = (
    'PROJCS["NTF (Paris) / Lambert zone II",GEOGCS["NTF (Paris)",DATUM["Nouvelle_Triangulation_'
    'Francaise_Paris",SPHEROID["Clarke 1880 (IGN)",6378249.2,293.466021293627,AUTHORITY["EPSG",'
    '"7011"]],AUTHORITY["EPSG","6807"]],PRIMEM["Paris",2.33722917,AUTHORITY["EPSG","8903"]],UNIT['
    '"grad",0.0157079632679489,AUTHORITY["EPSG","9105"]],AUTHORITY["EPSG","4807"]],PROJECTION["Lambert_'
    'Conformal_Conic_1SP"],PARAMETER["latitude_of_origin",52],PARAMETER["central_meridian",0],'
    'PARAMETER["scale_factor",0.99987742],PARAMETER["false_easting",600000],PARAMETER["false_northing",'
    '2200000],UNIT["metre",1,AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],AXIS["Northing",NORTH],'
    'AUTHORITY["EPSG","27572"]]')
ESRI_NTF_II = (
    'PROJCS["NTF_Paris_Lambert_Zone_II",GEOGCS["GCS_NTF_Paris",DATUM["Nouvelle_Triangulation_Francaise_'
    '(Paris)",SPHEROID["Clarke_1880_IGN",6378249.2,293.466021293627]],PRIMEM["Paris",2.33722917],UNIT['
    '"Grad",0.0157079632679489]],PROJECTION["Lambert_Conformal_Conic"],PARAMETER["False_Easting",'
    '600000.0],PARAMETER["False_Northing",2200000.0],PARAMETER["Central_Meridian",0.0],PARAMETER['
    '"Standard_Parallel_1",52.0],PARAMETER["Scale_Factor",0.99987742],PARAMETER["Latitude_Of_Origin",'
    '52.0],UNIT["Meter",1.0]]')
WKT2_NTF_II = (
    'PROJCRS["NTF (Paris) / Lambert zone II",BASEGEOGCRS["NTF (Paris)",DATUM["Nouvelle Triangulation '
    'Francaise (Paris)",ELLIPSOID["Clarke 1880 (IGN)",6378249.2,293.466021293627,LENGTHUNIT["metre",'
    '1]]],PRIMEM["Paris",2.5969213,ANGLEUNIT["grad",0.0157079632679489]],ID["EPSG",4807]],CONVERSION['
    '"Lambert zone II",METHOD["Lambert Conic Conformal (1SP)",ID["EPSG",9801]],PARAMETER["Latitude of '
    'natural origin",52,ANGLEUNIT["grad",0.0157079632679489],ID["EPSG",8801]],PARAMETER["Longitude of '
    'natural origin",0,ANGLEUNIT["grad",0.0157079632679489],ID["EPSG",8802]],PARAMETER["Scale factor '
    'at natural origin",0.99987742,SCALEUNIT["unity",1],ID["EPSG",8805]],PARAMETER["False easting",'
    '600000,LENGTHUNIT["metre",1],ID["EPSG",8806]],PARAMETER["False northing",2200000,LENGTHUNIT['
    '"metre",1],ID["EPSG",8807]]],CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",'
    '1]],AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],ID["EPSG",27572]]')
GDAL_JAMAICA = (
    'PROJCS["JAD69 / Jamaica National Grid",GEOGCS["JAD69",DATUM["Jamaica_1969",SPHEROID["Clarke 1866",'
    '6378206.4,294.978698213898,AUTHORITY["EPSG","7008"]],AUTHORITY["EPSG","6242"]],PRIMEM["Greenwich",'
    '0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],AUTHORITY['
    '"EPSG","4242"]],PROJECTION["Lambert_Conformal_Conic_1SP"],PARAMETER["latitude_of_origin",18],'
    'PARAMETER["central_meridian",-77],PARAMETER["scale_factor",1],PARAMETER["false_easting",250000],'
    'PARAMETER["false_northing",150000],UNIT["metre",1,AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],'
    'AXIS["Northing",NORTH],AUTHORITY["EPSG","24200"]]')
ESRI_JAMAICA = (
    'PROJCS["Jamaica_Grid",GEOGCS["GCS_Jamaica_1969",DATUM["D_Jamaica_1969",SPHEROID["Clarke_1866",'
    '6378206.4,294.978698213898]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
    'PROJECTION["Lambert_Conformal_Conic"],PARAMETER["False_Easting",250000.0],PARAMETER["False_'
    'Northing",150000.0],PARAMETER["Central_Meridian",-77.0],PARAMETER["Standard_Parallel_1",18.0],'
    'PARAMETER["Scale_Factor",1.0],PARAMETER["Latitude_Of_Origin",18.0],UNIT["Meter",1.0]]')
GDAL_SWEREF99_TM = (
    'PROJCS["SWEREF99 TM",GEOGCS["SWEREF99",DATUM["SWEREF99",SPHEROID["GRS 1980",6378137,298.257222101,'
    'AUTHORITY["EPSG","7019"]],AUTHORITY["EPSG","6619"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],'
    'UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4619"]],PROJECTION['
    '"Transverse_Mercator"],PARAMETER["latitude_of_origin",0],PARAMETER["central_meridian",15],'
    'PARAMETER["scale_factor",0.9996],PARAMETER["false_easting",500000],PARAMETER["false_northing",0],'
    'UNIT["metre",1,AUTHORITY["EPSG","9001"]],AUTHORITY["EPSG","3006"]]')
ESRI_AUSTRALIAN_ALBERS = (
    'PROJCS["GDA_1994_Australia_Albers",GEOGCS["GCS_GDA_1994",DATUM["D_GDA_1994",SPHEROID["GRS_1980",'
    '6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION['
    '"Albers"],PARAMETER["False_Easting",0.0],PARAMETER["False_Northing",0.0],PARAMETER["Central_'
    'Meridian",132.0],PARAMETER["Standard_Parallel_1",-18.0],PARAMETER["Standard_Parallel_2",-36.0],'
    'PARAMETER["Latitude_Of_Origin",0.0],UNIT["Meter",1.0]]')

ADDED_CODES = (3006, 2193, 3577, 3034, 3035, 3571, 3572, 3573, 3574, 3575, 3576, 6931, 6932,
               2056, 21781, 27561, 27562, 27563, 27564, 27571, 27572, 27573, 27574)


def _ground_error(lon, lat, lon2, lat2):
    """Degrees of latitude, and of longitude as distance along the parallel."""
    dlon = (np.asarray(lon2) - lon + 180) % 360 - 180
    return np.hypot(np.where(np.abs(lat) == 90, 0, dlon * np.cos(np.radians(lat))),
                    np.asarray(lat2) - lat)


# ---------------------------------------------------------------------------
# The mathematics, against GN7-2 and PROJ
# ---------------------------------------------------------------------------

def test_guidance_note_laea_europe():
    projection = crs.from_epsg(3035)
    x, y = projection.from_lonlat(5.0, 50.0)
    assert (round(float(x), 2), round(float(y), 2)) == (3962799.45, 2999718.85)   # GN7-2
    np.testing.assert_allclose([x, y], [3962799.450955, 2999718.853160], atol=1e-4, rtol=0)
    np.testing.assert_allclose(projection.to_lonlat(3962799.450955, 2999718.853160), [5, 50],
                               atol=1e-10, rtol=0)


def test_guidance_note_lcc_one_parallel_jamaica():
    projection = crs.from_wkt(GDAL_JAMAICA)
    assert projection.kind == crs.LAMBERT_CONFORMAL_CONIC and projection.code == "EPSG:24200"
    lon, lat = -(76 + 56 / 60 + 37.26 / 3600), 17 + 55 / 60 + 55.80 / 3600
    x, y = projection.from_lonlat(lon, lat)
    assert (round(float(x), 2), round(float(y), 2)) == (255966.58, 142493.51)       # GN7-2
    np.testing.assert_allclose([x, y], [255966.581850, 142493.511021], atol=1e-4, rtol=0)
    np.testing.assert_allclose(projection.to_lonlat(x, y), [lon, lat], atol=1e-10, rtol=0)
    esri = crs.from_wkt(ESRI_JAMAICA)
    np.testing.assert_allclose(esri.from_lonlat(lon, lat), [x, y], atol=1e-7, rtol=0)
    assert "not WGS 84" in projection.datum_note and "no shift applied" in projection.datum_note


def test_guidance_note_hotine_variant_b_rso_borneo():
    projection = crs.CRS(name="Timbalai 1948 / RSO Borneo (m)", kind=crs.OBLIQUE_MERCATOR,
                         a=6377298.556, f=1 / 300.8017, lat0=4, lon0=115,
                         azimuth=53 + 18 / 60 + 56.9537 / 3600,
                         grid_angle=53 + 7 / 60 + 48.3685 / 3600, k0=0.99984,
                         false_easting=590476.87, false_northing=442857.65)
    lon, lat = 115 + 48 / 60 + 19.8196 / 3600, 5 + 23 / 60 + 14.1129 / 3600
    x, y = projection.from_lonlat(lon, lat)
    assert (round(float(x), 2), round(float(y), 2)) == (679245.73, 596562.78)       # GN7-2
    np.testing.assert_allclose([x, y], [679245.728179, 596562.777472], atol=1e-4, rtol=0)
    np.testing.assert_allclose(projection.to_lonlat(x, y), [lon, lat], atol=1e-10, rtol=0)


PROJ_FIXTURES = [
    (3006, 18.05, 59.33, 673510.628471, 6580772.284385),
    (3006, 12.0, 56.0, 312928.560891, 6210141.326748),
    (2193, 174.76, -36.85, 1756911.944850, 5920321.818190),
    (2193, 168.5, -46.4, 1254091.167065, 4851661.261163),
    (3577, 151.2, -33.87, 1760115.357779, -3828753.558068),
    (3577, 115.86, -31.95, -1508261.295658, -3577137.741419),
    (3034, 2.35, 48.85, 3458504.693855, 2489652.491542),
    (3034, 24.0, 60.0, 4760263.187099, 3736788.777968),
    (3035, -20.0, 64.0, 2898011.976216, 4856050.389559),
    (3035, 30.0, 35.0, 6143462.000399, 1565571.766023),
    (3571, 170.0, 65.0, -480755.063904, -2726497.453606),
    (3572, -150.0, 70.0, 0.0, -2221670.887496),
    (3573, -100.0, 75.0, 0.0, -1670250.013642),
    (3574, -40.0, 72.0, 0.0, -2001584.653980),
    (3575, 20.0, 78.0, 232286.357187, -1317361.394461),
    (3576, 100.0, 72.0, 347571.527610, -1971176.085549),
    (6931, 45.0, 60.0, 2340395.849030, -2340395.849030),
    (6932, -60.0, -75.0, -1446478.942485, 835125.006821),
    (2056, 8.5417, 47.3769, 2683220.754829, 1247772.848571),
    (2056, 6.1432, 46.2044, 2499956.536284, 1117683.860689),
    (21781, 8.5417, 47.3769, 683220.754829, 247772.848571),
    (27572, 2.3488, 48.8534, 600849.628679, 2428332.087940),
    (27572, 5.37, 43.3, 846456.608693, 1815604.899533),
    (27563, 5.37, 43.3, 846037.211567, 115656.163935),
]


@pytest.mark.parametrize("code, lon, lat, x, y", PROJ_FIXTURES)
def test_named_codes_match_proj(code, lon, lat, x, y):
    projection = crs.from_epsg(code)
    np.testing.assert_allclose(projection.from_lonlat(lon, lat, datum=False), [x, y], atol=1e-5, rtol=0)
    # Invert the oracle's coordinates, not only our own.
    np.testing.assert_allclose(projection.to_lonlat(x, y, datum=False), [lon, lat], atol=1e-9, rtol=0)


def _domain(projection, count=2000):
    rng = np.random.default_rng(20261015)
    if projection.kind == crs.LAMBERT_AZIMUTHAL_EQUAL_AREA and abs(projection.lat0) == 90:
        lat = np.sign(projection.lat0) * rng.uniform(0, 90, count)
        lon = rng.uniform(-180, 180, count)
    elif projection.kind == crs.LAMBERT_AZIMUTHAL_EQUAL_AREA:
        lat, lon = rng.uniform(20, 90, count), projection.lon0 + rng.uniform(-60, 60, count)
    elif projection.kind == crs.OBLIQUE_MERCATOR:
        lat, lon = 47 + rng.uniform(-6, 6, count), 8 + rng.uniform(-9, 9, count)
    elif projection.kind == crs.TRANSVERSE_MERCATOR:
        lat = rng.uniform(-80, -20, count) if projection.false_northing else rng.uniform(40, 80, count)
        lon = projection.lon0 + rng.uniform(-8, 8, count)
    elif projection.kind == crs.ALBERS_EQUAL_AREA:
        lat, lon = rng.uniform(-60, 0, count), projection.lon0 + rng.uniform(-45, 45, count)
    else:
        lat, lon = projection.lat0 + rng.uniform(-20, 20, count), projection.lon0 + rng.uniform(-30, 30, count)
    return (lon + 180) % 360 - 180, lat


@pytest.mark.parametrize("code", ADDED_CODES)
def test_round_trip_across_each_system(code):
    projection = crs.from_epsg(code)
    lon, lat = _domain(projection)
    x, y = projection.from_lonlat(lon, lat)
    assert np.isfinite(x).all() and np.isfinite(y).all()
    back = projection.to_lonlat(x, y)
    assert _ground_error(lon, lat, *back).max() < 1e-9


def test_polar_laea_is_exact_at_and_near_its_pole():
    """PROJ's polar LAEA loses the last 11 mm to 0 at 1e-7 degrees from the
    pole (it subtracts two nearly equal authalic q); here the distance from
    the pole is computed directly, so it matches the meridian arc."""
    projection = crs.from_epsg(6931)
    np.testing.assert_allclose(projection.from_lonlat(123, 90), [0, 0], atol=0)
    np.testing.assert_allclose(projection.to_lonlat(0, 0), [0, 90], atol=0)
    e2 = crs.WGS84_F * (2 - crs.WGS84_F)
    for colatitude in (1e-7, 1e-4, 1e-2):
        x, y = projection.from_lonlat(33, 90 - colatitude)
        expected = crs.WGS84_A * math.radians(colatitude) / math.sqrt(1 - e2)
        assert float(np.hypot(x, y)) == pytest.approx(expected, rel=1e-6)
        lon, lat = projection.to_lonlat(x, y)
        assert float(lat) == pytest.approx(90 - colatitude, abs=1e-12)
        assert float(lon) == pytest.approx(33, abs=1e-6)
    south = crs.from_epsg(6932)
    np.testing.assert_allclose(south.to_lonlat(*south.from_lonlat(-60, -89.9999999)),
                               [-60, -89.9999999], atol=1e-7)


@pytest.mark.parametrize("code", [6931, 3575, 3035])
def test_laea_antipode_and_beyond_the_rim_are_refused(code):
    projection = crs.from_epsg(code)
    antipode = (projection.lon0 + 180, -projection.lat0)
    assert np.isnan(projection.from_lonlat(*antipode)[0])
    assert np.isnan(projection.from_lonlat(0, 91)[0])
    assert np.isnan(projection.to_lonlat(projection.false_easting + 1.3e7, projection.false_northing)[0])
    assert np.isnan(projection.to_lonlat(np.inf, 0)[0])


def test_hotine_outside_its_domain_is_refused():
    projection = crs.from_epsg(2056)
    assert np.isnan(projection.from_lonlat(8, 90, datum=False)[0])
    assert np.isnan(projection.to_lonlat(np.inf, 1200000)[0])
    assert np.isnan(projection.to_lonlat(1e12, 1e12)[0])


def test_lcc_1sp_scale_only_scales():
    one = crs.from_epsg(27572)
    tangent = replace(one, k0=1.0)
    lon, lat = np.array([1.0, 3.5, 6.0]), np.array([44.0, 47.0, 50.0])
    x, y = one.from_lonlat(lon, lat)
    tx, ty = tangent.from_lonlat(lon, lat)
    np.testing.assert_allclose(x - one.false_easting, (tx - one.false_easting) * one.k0, atol=1e-8)
    np.testing.assert_allclose(y - one.false_northing, (ty - one.false_northing) * one.k0, atol=1e-8)
    with pytest.raises(crs.CRSError, match="scale factor"):
        replace(one, k0=0).from_lonlat(2, 46)


# ---------------------------------------------------------------------------
# Reading the definitions: WKT, GeoJSON names and GeoKeys
# ---------------------------------------------------------------------------

def _strip_ids(text):
    return re.sub(r',(AUTHORITY|ID)\["EPSG",\s*"?\d+"?\]', "", text)


FIELDS = ("a", "f", "lon0", "lat0", "k0", "lat1", "lat2", "false_easting", "false_northing",
          "unit", "azimuth", "grid_angle")


@pytest.mark.parametrize("wkt, code", [
    (GDAL_LAEA_EUROPE, 3035), (ESRI_LAEA_EUROPE, 3035), (WKT2_LAEA_EUROPE, 3035),
    (ESRI_LAEA_BERING, 3571),
    (GDAL_LV95, 2056), (ESRI_LV95, 2056), (WKT2_LV95, 2056),
    (GDAL_NTF_II, 27572), (ESRI_NTF_II, 27572), (WKT2_NTF_II, 27572),
    (GDAL_SWEREF99_TM, 3006), (ESRI_AUSTRALIAN_ALBERS, 3577),
])
@pytest.mark.parametrize("with_ids", [True, False])
def test_every_dialect_reads_as_the_named_system(wkt, code, with_ids):
    named = crs.from_epsg(code)
    parsed = crs.from_wkt(wkt if with_ids else _strip_ids(wkt))
    assert parsed.kind == named.kind
    for key in FIELDS:
        assert getattr(parsed, key) == pytest.approx(getattr(named, key), rel=1e-11, abs=1e-9), key
    assert parsed.datum_shift == named.datum_shift
    carries = f'AUTHORITY["EPSG","{code}"]' in wkt or f'ID["EPSG",{code}]' in wkt
    assert parsed.code == (named.code if with_ids and carries else "")


def test_the_paris_meridian_is_read_only_for_paris():
    parsed = crs.from_wkt(_strip_ids(GDAL_NTF_II))
    assert parsed.lon0 == pytest.approx(crs.PARIS, abs=1e-12)
    assert parsed.lat0 == pytest.approx(46.8, abs=1e-12)          # 52 grads
    assert parsed.datum == "NTF" and "NTF → WGS 84 (EPSG:1193" in parsed.datum_note
    # Another meridian, or Paris in a method that is not Lambert, stays refused.
    with pytest.raises(crs.CRSError, match="Ferro"):
        crs.from_wkt(_strip_ids(GDAL_NTF_II).replace('PRIMEM["Paris",2.33722917]', 'PRIMEM["Ferro",-17.6666666666667]'))
    with pytest.raises(crs.CRSError, match="Paris"):
        crs.from_wkt(_strip_ids(GDAL_NTF_II).replace("Lambert_Conformal_Conic_1SP", "Transverse_Mercator"))
    with pytest.raises(crs.CRSError, match="Paris"):
        crs.from_wkt(_strip_ids(GDAL_NTF_II).replace('PRIMEM["Paris",2.33722917]', 'PRIMEM["Paris",2.4]'))
    # The geographic NTF (Paris) system itself is still refused by name.
    with pytest.raises(crs.CRSError, match="NTF"):
        crs.from_epsg(4807)


@pytest.mark.parametrize("wkt", [
    # A named code cannot erase a contradictory explicit definition.
    GDAL_LAEA_EUROPE.replace('"latitude_of_center",52', '"latitude_of_center",53'),
    GDAL_LV95.replace('"false_easting",2600000', '"false_easting",600000'),
    GDAL_NTF_II.replace('"scale_factor",0.99987742', '"scale_factor",1'),
    GDAL_SWEREF99_TM.replace('"central_meridian",15', '"central_meridian",16'),
    GDAL_LAEA_EUROPE.replace("Lambert_Azimuthal_Equal_Area", "Albers_Conic_Equal_Area"),
    # Methods that look alike and are not read.
    WKT2_LAEA_EUROPE.replace('ID["EPSG",9820]', 'ID["EPSG",1027]'),
    WKT2_LAEA_EUROPE.replace('"Lambert Azimuthal Equal Area",ID["EPSG",9820]',
                             '"Lambert Azimuthal Equal Area (Spherical)",ID["EPSG",1027]'),
    _strip_ids(GDAL_LV95).replace("Hotine_Oblique_Mercator_Azimuth_Center", "Hotine_Oblique_Mercator"),
    WKT2_LV95.replace('(variant B)",ID["EPSG",9815]', '(variant A)",ID["EPSG",9812]'),
    WKT2_LV95.replace('ID["EPSG",9815]', 'ID["EPSG",9812]'),
    WKT2_NTF_II.replace('ID["EPSG",9801]', 'ID["EPSG",1102]'),
    # Parameters the methods do not have, or that contradict them.
    _strip_ids(GDAL_LAEA_EUROPE).replace('PARAMETER["false_easting"', 'PARAMETER["scale_factor",0.9996],PARAMETER["false_easting"'),
    _strip_ids(GDAL_LAEA_EUROPE).replace('PARAMETER["false_easting"', 'PARAMETER["longitude_of_origin",11],PARAMETER["false_easting"'),
    _strip_ids(ESRI_NTF_II).replace('"Standard_Parallel_1",52.0', '"Standard_Parallel_1",50.0'),
    _strip_ids(ESRI_NTF_II).replace('PARAMETER["Scale_Factor"', 'PARAMETER["Standard_Parallel_2",50.0],PARAMETER["Scale_Factor"'),
    _strip_ids(GDAL_JAMAICA).replace('PARAMETER["scale_factor",1]', 'PARAMETER["scale_factor",1],PARAMETER["Ellipsoid scaling factor",1.1]'),
    _strip_ids(GDAL_LV95).replace('"azimuth",90', '"azimuth",120'),
    _strip_ids(GDAL_LV95).replace('"azimuth",90', '"azimuth",0'),
    _strip_ids(GDAL_LV95).replace('PARAMETER["azimuth",90],', ''),
    _strip_ids(GDAL_LV95).replace('PARAMETER["false_easting"', 'PARAMETER["standard_parallel_1",45],PARAMETER["false_easting"'),
])
def test_contradictory_or_unread_definitions_are_refused(wkt):
    with pytest.raises(crs.CRSError):
        crs.from_wkt(wkt)


def test_swiss_oblique_cylindrical_is_variant_b_at_ninety_degrees():
    swiss = _strip_ids(GDAL_LV95).replace("Hotine_Oblique_Mercator_Azimuth_Center", "Swiss_Oblique_Cylindrical")
    swiss = swiss.replace('PARAMETER["azimuth",90],PARAMETER["rectified_grid_angle",90],', '')
    parsed = crs.from_wkt(swiss)
    np.testing.assert_allclose(parsed.from_lonlat(8.5417, 47.3769, datum=False), [2683220.754829, 1247772.848571], atol=1e-5)
    with pytest.raises(crs.CRSError, match="azimuth other than 90"):
        crs.from_wkt(swiss.replace('PARAMETER["scale_factor"', 'PARAMETER["azimuth",80],PARAMETER["scale_factor"'))


@pytest.mark.parametrize("code", ADDED_CODES)
def test_every_added_code_reads_by_name_and_by_geokey(code):
    named = crs.from_epsg(code)
    assert crs.from_name(f"urn:ogc:def:crs:EPSG::{code}").code == named.code
    assert crs.from_geojson({"type": "FeatureCollection", "crs": {"type": "EPSG", "properties": {"code": code}}}).code == named.code
    assert crs.from_geokeys({34735: _keys((1024, 1), (3072, code))}).code == named.code
    assert code not in crs.KNOWN_UNSUPPORTED


def test_known_unsupported_names_only_refused_systems():
    for code, name in crs.KNOWN_UNSUPPORTED.items():
        with pytest.raises(crs.CRSError) as caught:
            crs.from_epsg(code)
        assert name in str(caught.value)


@pytest.mark.parametrize("code, extra", [
    (3035, [(2048, 4258), (3076, 9001), (3075, 10), (3088, 10.0), (3089, 52.0), (3082, 4321000.0)]),
    (3034, [(2048, 4258), (3075, 8), (3078, 35.0), (3079, 65.0), (3084, 10.0), (3087, 2800000.0)]),
    (3006, [(2048, 4619), (3075, 1), (3080, 15.0), (3092, 0.9996), (2056, 7019)]),
    (3577, [(2048, 4283), (3075, 11), (3078, -18.0), (3088, 132.0)]),
    (2056, [(2048, 4150), (3076, 9001), (2056, 7004), (2059, 299.1528128)]),
    (27572, [(2048, 4807), (2054, 9105), (2051, 8903), (3075, 9), (2056, 7011)]),
])
def test_named_geotiff_with_consistent_keys(code, extra):
    pairs = [(1024, 1), (3072, code)] + [(key, value) for key, value in extra if isinstance(value, int)]
    doubles = [(key, value) for key, value in extra if isinstance(value, float)]
    tags = {34735: _keys(*pairs), 34736: []}
    for key, value in doubles:
        tags[34735][3] += 1
        tags[34735] += [key, 34736, 1, len(tags[34736])]
        tags[34736].append(value)
    assert crs.from_geokeys(tags).code == f"EPSG:{code}"


@pytest.mark.parametrize("code, key, value", [
    (3035, 2048, 4326), (3035, 3076, 9002), (3035, 3075, 11), (3035, 2056, 7030),
    (3035, 3088, 11.0), (3035, 3092, 1.0), (3006, 3080, 16.0), (3034, 3078, 36.0),
    (2056, 3088, 7.43958333333333), (2056, 3075, 3), (27572, 3080, 0.0), (27572, 2054, 9102),
    (3577, 3079, -35.0), (6931, 3089, 89.0),
])
def test_named_geotiff_refuses_contradictory_keys(code, key, value):
    pairs = [(1024, 1), (3072, code)]
    tags = {34735: _keys(*pairs), 34736: []}
    tags[34735][3] += 1
    if isinstance(value, float):
        tags[34735] += [key, 34736, 1, 0]
        tags[34736].append(value)
    else:
        tags[34735] += [key, 0, 1, value]
    with pytest.raises(crs.CRSError, match="inconsistent with its authority code"):
        crs.from_geokeys(tags)


def test_user_defined_geotiff_laea_and_lcc_one_parallel():
    laea = crs.from_geokeys(_user_tags({3088: 10, 3089: 52, 3082: 4321000, 3083: 3210000}, 10))
    expected = replace(crs.from_epsg(3035), f=crs.WGS84_F)            # the base is EPSG:4326
    np.testing.assert_allclose(laea.from_lonlat([5, 20], [50, 60]), expected.from_lonlat([5, 20], [50, 60]), atol=1e-6)
    lcc = crs.from_geokeys(_user_tags({3080: -77, 3081: 18, 3092: 1, 3082: 250000, 3083: 150000}, 9))
    jamaica = replace(crs.from_wkt(GDAL_JAMAICA), a=crs.WGS84_A, f=crs.WGS84_F)
    np.testing.assert_allclose(lcc.from_lonlat(-76.9, 17.9), jamaica.from_lonlat(-76.9, 17.9), atol=1e-6)
    for parameters, transform in [({3088: 10, 3089: 52, 3092: 1}, 10),        # no scale in LAEA
                                  ({3088: 10, 3089: 52, 3080: 11}, 10),        # aliases disagree
                                  ({3088: 10}, 10),                            # no latitude
                                  ({3080: -77, 3081: 18}, 9),                  # 1SP needs its scale
                                  ({3080: -77, 3081: 18, 3092: 1, 3078: 20}, 9)]:
        with pytest.raises(crs.CRSError):
            crs.from_geokeys(_user_tags(parameters, transform))


# ---------------------------------------------------------------------------
# Real imports
# ---------------------------------------------------------------------------

def _box(lon, lat, width, height, steps=24):
    t = np.linspace(0, 1, steps, endpoint=False)
    edges = [np.column_stack([np.full(steps, lon), lat + t * height]),
             np.column_stack([lon + t * width, np.full(steps, lat + height)]),
             np.column_stack([np.full(steps, lon + width), lat + height - t * height]),
             np.column_stack([lon + width - t * width, np.full(steps, lat)])]
    return np.vstack(edges + [edges[0][:1]])


@pytest.mark.parametrize("code, lon, lat, prj", [
    (3006, 14.0, 58.0, GDAL_SWEREF99_TM), (2193, 172.0, -42.0, None),
    (3577, 140.0, -30.0, ESRI_AUSTRALIAN_ALBERS), (3034, 5.0, 46.0, None),
    (3035, 5.0, 46.0, ESRI_LAEA_EUROPE), (2056, 7.0, 46.3, ESRI_LV95),
    (27572, 1.0, 46.0, ESRI_NTF_II), (3575, 20.0, 70.0, None),
])
def test_geojson_and_shapefile_land_where_their_degrees_would(code, lon, lat, prj):
    projection = crs.from_epsg(code)
    box = _box(lon, lat, 4.0, 2.0)
    x, y = projection.from_lonlat(box[:, 0], box[:, 1])
    ring = np.column_stack([x, y]).tolist()
    ring[-1] = ring[0]
    projected = _geojson(ring, {"type": "name", "properties": {"name": f"EPSG:{code}"}})
    plain = _geojson(box.tolist())
    assert int((ti.geojson_field(projected) != ti.geojson_field(plain)).sum()) <= 2
    source = read_source(projected, "map.geojson")
    assert source["crs"]["reprojected"] is True and source["crs"]["kind"] == projection.kind
    assert source["units"] == f"land mask, reprojected from {projection.label} to longitude/latitude"
    if prj:
        shp = read_source(zipped({"map.shp": shapefile([_polygon_record(1, [[tuple(p) for p in ring]])]),
                                  "map.prj": prj}), "map.zip")
        assert shp["crs"]["reprojected"] is True and shp["crs"]["kind"] == projection.kind


@pytest.mark.parametrize("code, shift", [(3035, "small"), (2056, "large"), (27572, "large"), (6931, None)])
def test_review_names_the_projection_and_what_the_datum_leaves_out(code, shift):
    projection = crs.from_epsg(code)
    lon, lat = {3035: (5, 46), 2056: (7, 46.3), 27572: (1, 46), 6931: (20, 70)}[code]
    x, y = projection.from_lonlat(*_box(lon, lat, 2.0, 1.0).T)
    ring = np.column_stack([x, y]).tolist()
    ring[-1] = ring[0]
    payload = _geojson(ring, {"type": "name", "properties": {"name": f"EPSG:{code}"}})
    report = inspect(payload, "map.geojson")["report"]
    rows = [row["detail"] for row in report["transformed"] if row["what"] == "Coordinate system"]
    assert len(rows) == 1 and projection.label in rows[0]
    # The GRS 1980 frame is read as WGS 84; the older datums are shifted.
    assert ("not applied" in rows[0]) == (shift == "small")
    if shift == "large":
        assert "Datum shift applied" in rows[0] and "→ WGS 84 (EPSG:" in rows[0]


@pytest.mark.parametrize("code", [3035, 2056, 27572, 3006, 3577])
def test_a_named_geotiff_is_resampled_onto_longitude_and_latitude(code):
    """Height is the cell's own easting in km: linear, so bilinear sampling
    in the projected grid must reproduce it exactly."""
    projection = crs.from_epsg(code)
    lon, lat = {3035: (5, 46), 2056: (7, 46.3), 27572: (1, 46), 3006: (14, 58), 3577: (140, -30)}[code]
    pixel = 1000.0
    x0, y0 = map(float, projection.from_lonlat(lon, lat))
    values = np.tile((x0 + (np.arange(50) + .5) * pixel) / 1000, (40, 1))
    source = read_source(_geotiff(values, pixel, (x0, y0), _keys((1024, 1), (3072, code))), "dem.tif")
    assert source["geotiff"]["degrees"] and source["crs"]["reprojected"]
    field, east, north = _sampled(source, projection)
    interior = (east > x0 + pixel) & (east < x0 + 49 * pixel) & (north < y0 - pixel) & (north > y0 - 39 * pixel)
    assert interior.sum() > 800
    # The TIFF holds float32 heights: kilometres in the thousands keep ~1e-4.
    np.testing.assert_allclose(field[interior], east[interior] / 1000, atol=.0005, rtol=0)


# ---------------------------------------------------------------------------
# Poles and the antimeridian (polar LAEA can enclose its pole)
# ---------------------------------------------------------------------------

def _named(code, *polygons):
    return json.dumps({"type": "FeatureCollection",
                       "crs": {"type": "name", "properties": {"name": f"EPSG:{code}"}},
                       "features": [{"type": "Feature", "properties": {},
                                     "geometry": {"type": "Polygon", "coordinates": rings}}
                                    for rings in polygons]}).encode()


def _circle(cx, cy, radius, count=360, clockwise=False):
    angle = np.linspace(0, 2 * np.pi, count, endpoint=False) * (-1 if clockwise else 1)
    points = [[float(cx + radius * np.cos(a)), float(cy + radius * np.sin(a))] for a in angle]
    return points + [points[0]]


@pytest.mark.parametrize("code", [6931, 6932, 3571, 3575])
@pytest.mark.parametrize("clockwise", [False, True])
def test_a_continent_round_a_laea_pole_is_a_polar_cap(code, clockwise):
    projection = crs.from_epsg(code)
    ring = _circle(0, 0, 2_000_000, clockwise=clockwise)
    _lon, lat = projection.to_lonlat(*np.array(ring).T)
    edge = (90 - float(lat[0])) / 180 * 360 - .5
    mask = ti.geojson_land(_named(code, [ring]), 720, 360)[0] > 0.5
    rows = np.arange(360)
    north = projection.lat0 > 0
    cap = rows < edge - 1 if north else rows > edge + 1
    sea = rows > edge + 1 if north else rows < edge - 1
    assert mask[cap].all() and not mask[sea].any()


def test_a_laea_island_across_the_antimeridian_stays_an_island():
    """3571 is centred on 180 degrees: a 300 km island there must not
    become a band of land round the globe."""
    mask = ti.geojson_land(_named(3571, [_circle(0, -2_600_000, 150_000)]), 720, 360)[0] > 0.5
    assert 0 < mask.sum() < 200
    assert mask[:, :20].any() and mask[:, -20:].any() and not mask[:, 300:420].any()


@pytest.mark.parametrize("code, pole", [(6931, 90), (6932, -90), (3035, 90)])
def test_a_raster_over_a_pole_keeps_its_centre(code, pole):
    projection = crs.from_epsg(code)
    px, py = projection.from_lonlat(projection.lon0, pole)
    values = np.ones((40, 40))
    affine = (50000, 0, float(px) - 1_000_000, 0, -50000, float(py) + 1_000_000)
    grid, extent, _, _ = crs.reproject_raster(values, np.ones_like(values, dtype=bool), affine, projection)
    assert extent[0] == -180 and extent[2] == 180
    assert extent[3] == 90 if pole > 0 else extent[1] == -90
    assert np.nanmax(grid) == 1 and np.isfinite(grid).sum() > 200


def test_a_laea_raster_beside_the_antimeridian_stays_compact():
    grid, extent, _, _ = crs.reproject_raster(np.ones((40, 40)), np.ones((40, 40), dtype=bool),
                                              (1000, 0, -20000, 0, -1000, -2600000), crs.from_epsg(3571))
    assert extent[2] - extent[0] < 3 and np.isfinite(grid).sum() > 1000
