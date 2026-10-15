"""Equivalent spellings of supported systems read like the canonical ones.

Fixtures were generated on 2026-10-15 with local PROJ 9.8.1 (projinfo for the
WKT, cs2cs/proj for the coordinates, from each system's own geographic base so
no datum shift enters). PROJ is only the offline oracle: nothing here needs it
at runtime.
"""
import io
import json

import numpy as np
import pytest
from PIL import Image, TiffImagePlugin

from world import crs
from world.import_workshop import read_source
from world.terrain_interchange import geojson_land
from test_import_crs import _geotiff, _keys

#: EPSG:2263 as WKT 2, with the generic UNIT keyword in place of LENGTHUNIT,
#: ANGLEUNIT and SCALEUNIT, which ISO 19162 and PROJ accept.
NEW_YORK_GENERIC_UNIT = (
    'PROJCRS["NAD83 / New York Long Island (ftUS)",BASEGEOGCRS["NAD83",DATUM["North American Datum 1983",'
    'ELLIPSOID["GRS 1980",6378137,298.257222101,UNIT["metre",1]]],PRIMEM["Greenwich",0,'
    'UNIT["degree",0.0174532925199433]],ID["EPSG",4269]],CONVERSION["SPCS83 New York Long Island zone '
    '(US survey foot)",METHOD["Lambert Conic Conformal (2SP)",ID["EPSG",9802]],'
    'PARAMETER["Latitude of false origin",40.1666666666667,UNIT["degree",0.0174532925199433],ID["EPSG",8821]],'
    'PARAMETER["Longitude of false origin",-74,UNIT["degree",0.0174532925199433],ID["EPSG",8822]],'
    'PARAMETER["Latitude of 1st standard parallel",41.0333333333333,UNIT["degree",0.0174532925199433],ID["EPSG",8823]],'
    'PARAMETER["Latitude of 2nd standard parallel",40.6666666666667,UNIT["degree",0.0174532925199433],ID["EPSG",8824]],'
    'PARAMETER["Easting at false origin",984250,UNIT["US survey foot",0.304800609601219],ID["EPSG",8826]],'
    'PARAMETER["Northing at false origin",0,UNIT["US survey foot",0.304800609601219],ID["EPSG",8827]]],'
    'CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],UNIT["US survey foot",0.304800609601219]],'
    'AXIS["northing (Y)",north,ORDER[2],UNIT["US survey foot",0.304800609601219]]{authority}]')

#: EPSG:3976 as WKT 2 with generic units, a polar variant B.
NSIDC_SOUTH_GENERIC_UNIT = (
    'PROJCRS["WGS 84 / NSIDC Sea Ice Polar Stereographic South",BASEGEOGCRS["WGS 84",'
    'DATUM["World Geodetic System 1984",ELLIPSOID["WGS 84",6378137,298.257223563,UNIT["metre",1]]],'
    'PRIMEM["Greenwich",0,UNIT["degree",0.0174532925199433]],ID["EPSG",4326]],'
    'CONVERSION["US NSIDC Sea Ice polar stereographic south",METHOD["Polar Stereographic (variant B)",ID["EPSG",9829]],'
    'PARAMETER["Latitude of standard parallel",-70,UNIT["degree",0.0174532925199433],ID["EPSG",8832]],'
    'PARAMETER["Longitude of origin",0,UNIT["degree",0.0174532925199433],ID["EPSG",8833]],'
    'PARAMETER["False easting",0,UNIT["metre",1],ID["EPSG",8806]],'
    'PARAMETER["False northing",0,UNIT["metre",1],ID["EPSG",8807]]],'
    'CS[Cartesian,2],AXIS["easting (X)",north,ORDER[1],UNIT["metre",1]],'
    'AXIS["northing (Y)",north,ORDER[2],UNIT["metre",1]]{authority}]')

#: What ArcGIS, and GDAL and QGIS in ESRI mode, write to a shapefile's .prj.
ESRI_WORLD_MERCATOR = (
    'PROJCS["WGS_1984_World_Mercator",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
    'SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
    'PROJECTION["Mercator"],PARAMETER["False_Easting",0.0],PARAMETER["False_Northing",0.0],'
    'PARAMETER["Central_Meridian",0.0],PARAMETER["Standard_Parallel_1",0.0],UNIT["Meter",1.0]]')
ESRI_MAKASSAR = (
    'PROJCS["Makassar_NEIEZ",GEOGCS["GCS_Makassar",DATUM["D_Makassar",SPHEROID["Bessel_1841",6377397.155,'
    '299.1528128]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["Mercator"],'
    'PARAMETER["False_Easting",3900000.0],PARAMETER["False_Northing",900000.0],PARAMETER["Central_Meridian",110.0],'
    'PARAMETER["Standard_Parallel_1",4.45405154589748],UNIT["Meter",1.0]]')
ESRI_UPS_NORTH = (
    'PROJCS["UPS_North",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
    'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["Stereographic"],'
    'PARAMETER["False_Easting",2000000.0],PARAMETER["False_Northing",2000000.0],PARAMETER["Central_Meridian",0.0],'
    'PARAMETER["Scale_Factor",0.994],PARAMETER["Latitude_Of_Origin",90.0],UNIT["Meter",1.0]]')
ESRI_SOUTH_POLE = (
    'PROJCS["South_Pole_Stereographic",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
    'SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
    'PROJECTION["Stereographic"],PARAMETER["False_Easting",0.0],PARAMETER["False_Northing",0.0],'
    'PARAMETER["Central_Meridian",0.0],PARAMETER["Scale_Factor",1.0],PARAMETER["Latitude_Of_Origin",-90.0],'
    'UNIT["Meter",1.0]]')

SOUTH = [(30, -75), (-150, -82), (100, -60)]
NORTH = [(30, 75), (-150, 82), (100, 60)]

#: (lon, lat) -> (easting, northing), cs2cs -f %.6f EPSG:4326 <code>. UPS
#: (N,E) codes are printed northing first by cs2cs; files hold easting first.
NAMED_POLAR = {
    3976: (SOUTH, [(816939.748735, 1414981.151532), (-433986.160808, -751686.080302),
                   (3272673.999029, -577060.725092)]),
    3995: (NORTH, [(819391.619204, -1419227.915757), (-435288.677736, 753942.105798),
                   (3282496.232239, 578792.649818)]),
    3032: (SOUTH, [(4946610.439390, 7255380.793258), (6559596.337371, 5333099.054536),
                   (7666567.013815, 8886578.742146)]),
    32661: (NORTH, [(2837275.096857, 549796.992332), (1555211.011108, 2770397.127408),
                    (5354137.736302, 2591424.979922)]),
    32761: (SOUTH, [(2837275.096857, 3450203.007668), (1555211.011108, 1229602.872592),
                    (5354137.736302, 1408575.020078)]),
}


def _close(projection, points, expected, atol=1e-5):
    lon, lat = np.array(points, dtype=float).T
    np.testing.assert_allclose(np.column_stack(projection.from_lonlat(lon, lat)), expected,
                               atol=atol, rtol=0)
    x, y = np.array(expected, dtype=float).T
    np.testing.assert_allclose(np.column_stack(projection.to_lonlat(x, y)), points, atol=1e-9, rtol=0)


@pytest.mark.parametrize('authority', ['', ',ID["EPSG",2263]'])
def test_generic_unit_parameters_are_converted_like_explicit_ones(authority):
    projection = crs.from_wkt(NEW_YORK_GENERIC_UNIT.format(authority=authority))
    # The false easting is 984,250 US survey feet, 300,000 m -- not 984,250 m.
    assert projection.false_easting == pytest.approx(300000.0, abs=1e-6)
    _close(projection, [(-73.9, 40.7)], [(1011978.076764, 194321.165971)])


@pytest.mark.parametrize('authority', ['', ',ID["EPSG",3976]'])
def test_generic_unit_parameters_pass_the_polar_dimension_checks(authority):
    projection = crs.from_wkt(NSIDC_SOUTH_GENERIC_UNIT.format(authority=authority))
    assert projection.kind == crs.POLAR_STEREOGRAPHIC and projection.lat_ts == -70
    points, expected = NAMED_POLAR[3976]
    _close(projection, points, expected)


def test_a_generic_unit_still_cannot_hide_a_wrong_explicit_dimension():
    wkt = NSIDC_SOUTH_GENERIC_UNIT.format(authority='').replace(
        'PARAMETER["False easting",0,UNIT["metre",1]', 'PARAMETER["False easting",0,ANGLEUNIT["degree",1]')
    with pytest.raises(crs.CRSError, match='incompatible unit dimension'):
        crs.from_wkt(wkt)


def test_esri_mercator_with_a_zero_standard_parallel_is_world_mercator():
    projection = crs.from_wkt(ESRI_WORLD_MERCATOR)
    named = crs.from_epsg(3395)
    assert projection.kind == crs.MERCATOR and projection.k0 == 1.0
    lon, lat = np.meshgrid(np.linspace(-170, 170, 9), np.linspace(-80, 80, 9))
    np.testing.assert_allclose(projection.from_lonlat(lon, lat), named.from_lonlat(lon, lat), atol=1e-9, rtol=0)


def test_esri_mercator_standard_parallel_sets_the_scale_exactly():
    # EPSG:3002 is Mercator variant A with k0 = 0.997; ESRI writes the same
    # projection as its standard parallel, 4.454...°.
    projection = crs.from_wkt(ESRI_MAKASSAR)
    assert projection.k0 == pytest.approx(0.997, abs=1e-12)
    _close(projection, [(119, -3), (105, 6), (125, 2)],
           [(4898753.924951, 569150.818614), (3345136.708361, 1562620.221471),
            (5564589.874918, 1120509.353803)])


@pytest.mark.parametrize('wkt, why', [
    (ESRI_MAKASSAR.replace('PARAMETER["Standard_Parallel_1"', 'PARAMETER["Scale_Factor",1.0],PARAMETER["Standard_Parallel_1"'),
     'disagrees'),
    (ESRI_MAKASSAR.replace('PROJECTION["Mercator"]', 'PROJECTION["Mercator_1SP"]'), 'standard-parallel'),
    (ESRI_MAKASSAR.replace('PARAMETER["Standard_Parallel_1",4.45405154589748]', '').replace(
        'PROJECTION["Mercator"]', 'PROJECTION["Mercator_2SP"]'), 'standard-parallel'),
    (ESRI_MAKASSAR.replace('4.45405154589748', '90'), 'standard-parallel'),
])
def test_mercator_standard_parallel_forms_that_are_not_equivalent_are_refused(wkt, why):
    with pytest.raises(crs.CRSError, match=why):
        crs.from_wkt(wkt)


def test_esri_stereographic_on_a_pole_is_polar_stereographic():
    ups = crs.from_wkt(ESRI_UPS_NORTH)
    assert ups.kind == crs.POLAR_STEREOGRAPHIC and ups.k0 == 0.994 and ups.lat_ts is None
    points, expected = NAMED_POLAR[32661]
    _close(ups, points, expected)
    south = crs.from_wkt(ESRI_SOUTH_POLE)
    _close(south, SOUTH, [(842329.071285, 1458956.748157), (-447473.831883, -775047.411879),
                          (3374384.040545, -594994.949620)])
    # Off the pole it is a different projection, which stays refused.
    with pytest.raises(crs.CRSError, match='Stereographic projection'):
        crs.from_wkt(ESRI_SOUTH_POLE.replace('-90.0', '-60.0'))


@pytest.mark.parametrize('code', sorted(NAMED_POLAR))
def test_named_polar_codes_match_proj(code):
    points, expected = NAMED_POLAR[code]
    _close(crs.from_epsg(code), points, expected)
    assert crs.from_name(f'EPSG:{code}').code == f'EPSG:{code}'


@pytest.mark.parametrize('code', sorted(NAMED_POLAR))
def test_a_geojson_and_a_geotiff_that_only_name_the_code_are_read(code):
    projection = crs.from_epsg(code)
    points, _ = NAMED_POLAR[code]
    lon, lat = points[0]
    ring = [(lon - 4, lat - 1), (lon + 4, lat - 1), (lon + 4, lat + 1), (lon - 4, lat + 1), (lon - 4, lat - 1)]
    x, y = projection.from_lonlat(*np.array(ring).T)
    document = {'type': 'Polygon', 'coordinates': [np.column_stack([x, y]).tolist()],
                'crs': {'type': 'name', 'properties': {'name': f'EPSG:{code}'}}}
    land, meta = geojson_land(json.dumps(document).encode(), 360, 180)
    assert meta['crs']['code'] == f'EPSG:{code}' and land[int(90 - lat), int(lon + 180)]
    centre_x, centre_y = projection.from_lonlat(lon, lat)
    tiff = _geotiff(np.ones((20, 20)), 10000.0, (float(centre_x) - 1e5, float(centre_y) + 1e5),
                    _keys((1024, 1), (3072, code)))
    source = read_source(tiff, 'polar.tif')
    assert source['geotiff']['crs']['code'] == f'EPSG:{code}' and source['geotiff']['degrees'] is True


def test_a_single_geotiff_double_is_read_as_one_value():
    """Pillow returns a one-element GeoDoubleParams tag as a bare float."""
    info = TiffImagePlugin.ImageFileDirectory_v2()
    info.tagtype[crs.GEOKEY_DIRECTORY] = 3
    # A user-defined UTM 33N whose coordinates are in a user-defined unit of
    # 0.3048 m, given by ProjLinearUnitSizeGeoKey in the one double.
    info[crs.GEOKEY_DIRECTORY] = (1, 1, 0, 6,
                                  1024, 0, 1, 1,
                                  2048, 0, 1, 4326,
                                  3072, 0, 1, 32767,
                                  3074, 0, 1, 16033,
                                  3076, 0, 1, 32767,
                                  3077, crs.GEOKEY_DOUBLES, 1, 0)
    info.tagtype[crs.GEOKEY_DOUBLES] = 12
    info[crs.GEOKEY_DOUBLES] = (0.3048,)
    stream = io.BytesIO()
    Image.fromarray(np.zeros((8, 8), np.float32), mode='F').save(stream, format='TIFF', tiffinfo=info)
    with Image.open(io.BytesIO(stream.getvalue())) as image:
        tags = image.tag_v2
        assert isinstance(tags.get(crs.GEOKEY_DOUBLES), float)
        projection = crs.from_geokeys(tags)
    assert projection.kind == crs.TRANSVERSE_MERCATOR and projection.unit == 0.3048
    assert crs.geokeys({crs.GEOKEY_DIRECTORY: (1, 1, 0, 1, 2062, crs.GEOKEY_DOUBLES, 1, 0),
                        crs.GEOKEY_DOUBLES: 0.0})[2062] == 0.0
