"""Equivalent spellings of supported systems read like the canonical ones.

Fixtures were generated on 2026-10-15 with local PROJ 9.8.1 (projinfo for the
WKT, cs2cs/proj for the coordinates, from each system's own geographic base so
no datum shift enters). PROJ is only the offline oracle: nothing here needs it
at runtime.
"""
import io

import numpy as np
import pytest
from PIL import Image, TiffImagePlugin

from world import crs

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
