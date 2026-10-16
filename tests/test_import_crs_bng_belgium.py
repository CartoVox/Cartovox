"""British National Grid (EPSG:27700) and Belgian Lambert 72 (EPSG:31370) by code.

Delta V9: both methods were read from a .prj that spelled them out, but a
GeoJSON or GeoTIFF naming only the code was refused. Belgian Lambert 72 puts
its false origin at the North Pole, the apex of its cone, which world/crs.py
refused as an "invalid Lambert latitude" even when spelled out.

Reference values, and where they come from:

* Ordnance Survey, "A guide to coordinate systems in Great Britain",
  annex C worked example: 52°39'27.2531"N 1°43'4.5177"E on Airy 1830 is
  E 651409.903 m, N 313177.270 m. PROJ gives 651409.902910, 313177.270320.
* PROJ 9.8.1, ``proj -f %.6f`` with each code's definition (``projinfo -o
  PROJ EPSG:<code>``), run on 2026-10-15. A 400-point comparison per code
  over Great Britain and Belgium agreed to under 0.0001 mm.
"""
from __future__ import annotations

import re

import numpy as np
import pytest

from test_import_crs import GDAL_BRITISH_NATIONAL_GRID, _geojson, _geotiff, _keys, _sampled
from world import crs
from world import terrain_interchange as ti
from world.import_workshop import inspect, read_source

ESRI_BRITISH_NATIONAL_GRID = (
    'PROJCS["British_National_Grid",GEOGCS["GCS_OSGB_1936",DATUM["D_OSGB_1936",SPHEROID["Airy_1830",'
    '6377563.396,299.3249646]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION['
    '"Transverse_Mercator"],PARAMETER["False_Easting",400000.0],PARAMETER["False_Northing",-100000.0],'
    'PARAMETER["Central_Meridian",-2.0],PARAMETER["Scale_Factor",0.9996012717],PARAMETER["Latitude_Of_'
    'Origin",49.0],UNIT["Meter",1.0]]')
GDAL_LAMBERT_72 = (
    'PROJCS["BD72 / Belgian Lambert 72",GEOGCS["BD72",DATUM["Reseau_National_Belge_1972",SPHEROID['
    '"International 1924",6378388,297,AUTHORITY["EPSG","7022"]],AUTHORITY["EPSG","6313"]],PRIMEM['
    '"Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],'
    'AUTHORITY["EPSG","4313"]],PROJECTION["Lambert_Conformal_Conic_2SP"],PARAMETER["latitude_of_origin",'
    '90],PARAMETER["central_meridian",4.36748666666667],PARAMETER["standard_parallel_1",51.1666672333333],'
    'PARAMETER["standard_parallel_2",49.8333339],PARAMETER["false_easting",150000.013],PARAMETER['
    '"false_northing",5400088.438],UNIT["metre",1,AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],AXIS['
    '"Northing",NORTH],AUTHORITY["EPSG","31370"]]')
ESRI_LAMBERT_72 = (
    'PROJCS["Belge_Lambert_1972",GEOGCS["GCS_Belge_1972",DATUM["D_Belge_1972",SPHEROID["International_'
    '1924",6378388.0,297.0]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION['
    '"Lambert_Conformal_Conic"],PARAMETER["False_Easting",150000.013],PARAMETER["False_Northing",'
    '5400088.438],PARAMETER["Central_Meridian",4.36748666666667],PARAMETER["Standard_Parallel_1",'
    '51.1666672333333],PARAMETER["Standard_Parallel_2",49.8333339],PARAMETER["Latitude_Of_Origin",90.0],'
    'UNIT["Meter",1.0]]')
WKT2_LAMBERT_72 = (
    'PROJCRS["BD72 / Belgian Lambert 72",BASEGEOGCRS["BD72",DATUM["Reseau National Belge 1972",ELLIPSOID['
    '"International 1924",6378388,297,LENGTHUNIT["metre",1]]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",'
    '0.0174532925199433]],ID["EPSG",4313]],CONVERSION["Belgian Lambert 72",METHOD["Lambert Conic '
    'Conformal (2SP)",ID["EPSG",9802]],PARAMETER["Latitude of false origin",90,ANGLEUNIT["degree",'
    '0.0174532925199433],ID["EPSG",8821]],PARAMETER["Longitude of false origin",4.36748666666667,'
    'ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8822]],PARAMETER["Latitude of 1st standard '
    'parallel",51.1666672333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8823]],PARAMETER['
    '"Latitude of 2nd standard parallel",49.8333339,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",'
    '8824]],PARAMETER["Easting at false origin",150000.013,LENGTHUNIT["metre",1],ID["EPSG",8826]],'
    'PARAMETER["Northing at false origin",5400088.438,LENGTHUNIT["metre",1],ID["EPSG",8827]]],CS['
    'Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],AXIS["northing (Y)",north,'
    'ORDER[2],LENGTHUNIT["metre",1]],ID["EPSG",31370]]')

CODES = (27700, 31370)
AREA = {27700: (-8.0, 2.0, 49.8, 60.9), 31370: (2.5, 6.4, 49.5, 51.51)}     # west, east, south, north


def test_british_national_grid_matches_the_ordnance_survey_worked_example():
    grid = crs.from_epsg(27700)
    lon, lat = 1 + 43 / 60 + 4.5177 / 3600, 52 + 39 / 60 + 27.2531 / 3600
    x, y = grid.from_lonlat(lon, lat, datum=False)
    assert (round(float(x), 3), round(float(y), 3)) == (651409.903, 313177.270)      # OS
    np.testing.assert_allclose([x, y], [651409.902910, 313177.270320], atol=1e-5, rtol=0)  # PROJ
    np.testing.assert_allclose(grid.to_lonlat(651409.903, 313177.270, datum=False), [lon, lat],
                               atol=1e-8, rtol=0)


@pytest.mark.parametrize("code, lon, lat, x, y", [
    (27700, -0.1276, 51.5072, 529930.272280, 180412.110839),
    (27700, -3.1883, 55.9533, 325808.153658, 673996.284759),
    (27700, -1.145, 60.155, 447461.134317, 1141414.954358),
    (27700, -5.7, 50.07, 135274.682882, 25506.455425),
    (31370, 4.3517, 50.8503, 148888.264682, 171039.559662),
    (31370, 4.4025, 51.2194, 152446.402520, 212102.587358),
    (31370, 5.8167, 49.6833, 254585.247405, 42250.562669),
])
def test_named_codes_match_proj(code, lon, lat, x, y):
    projection = crs.from_epsg(code)
    np.testing.assert_allclose(projection.from_lonlat(lon, lat, datum=False), [x, y], atol=1e-5, rtol=0)
    np.testing.assert_allclose(projection.to_lonlat(x, y, datum=False), [lon, lat], atol=1e-9, rtol=0)


@pytest.mark.parametrize("code", CODES)
def test_round_trip_across_each_system(code):
    projection = crs.from_epsg(code)
    west, east, south, north = AREA[code]
    rng = np.random.default_rng(20261015)
    lon, lat = rng.uniform(west - 3, east + 3, 2000), rng.uniform(south - 3, north + 3, 2000)
    x, y = projection.from_lonlat(lon, lat)
    assert np.isfinite(x).all() and np.isfinite(y).all()
    back_lon, back_lat = projection.to_lonlat(x, y)
    assert np.abs(back_lon - lon).max() < 1e-9 and np.abs(back_lat - lat).max() < 1e-9


@pytest.mark.parametrize("code", CODES)
def test_each_code_reads_by_name_and_by_geokey(code):
    named = crs.from_epsg(code)
    assert crs.from_name(f"urn:ogc:def:crs:EPSG::{code}").code == named.code
    assert crs.from_geojson({"type": "FeatureCollection", "crs": {"type": "EPSG", "properties": {"code": code}}}).code == named.code
    assert crs.from_geokeys({34735: _keys((1024, 1), (3072, code))}).code == named.code
    assert code not in crs.KNOWN_UNSUPPORTED


def _strip_ids(text):
    return re.sub(r',(AUTHORITY|ID)\["EPSG",\s*"?\d+"?\]', "", text)


@pytest.mark.parametrize("wkt, code", [
    (GDAL_BRITISH_NATIONAL_GRID, 27700), (ESRI_BRITISH_NATIONAL_GRID, 27700),
    (GDAL_LAMBERT_72, 31370), (ESRI_LAMBERT_72, 31370), (WKT2_LAMBERT_72, 31370),
])
@pytest.mark.parametrize("with_ids", [True, False])
def test_every_dialect_reads_as_the_named_system(wkt, code, with_ids):
    named = crs.from_epsg(code)
    parsed = crs.from_wkt(wkt if with_ids else _strip_ids(wkt))
    assert parsed.kind == named.kind and parsed.datum == named.datum
    for key in ("a", "f", "lon0", "lat0", "k0", "lat1", "lat2", "false_easting", "false_northing", "unit"):
        assert getattr(parsed, key) == pytest.approx(getattr(named, key), rel=1e-11, abs=1e-9), key


def test_a_prj_naming_a_code_must_spell_out_the_same_definition():
    with pytest.raises(crs.CRSError, match="inconsistent with its authority code"):
        crs.from_wkt(GDAL_LAMBERT_72.replace("5400088.438", "5400000"))
    with pytest.raises(crs.CRSError, match="inconsistent with its authority code"):
        crs.from_wkt(GDAL_BRITISH_NATIONAL_GRID.replace("0.9996012717", "0.9996"))


def test_a_lambert_origin_at_the_far_pole_is_refused():
    """The apex is the pole the parallels lie towards; the other pole is
    infinitely far from it on the cone."""
    belgian = crs.from_epsg(31370)
    assert belgian.from_lonlat(4.36748666666667, 90.0 - 1e-9, datum=False)[1] == pytest.approx(5400088.438, abs=0.1)
    with pytest.raises(crs.CRSError, match="pole its cone opens towards"):
        crs.from_wkt(_strip_ids(GDAL_LAMBERT_72).replace('"latitude_of_origin",90', '"latitude_of_origin",-90'))


@pytest.mark.parametrize("code, applied", [(27700, "EPSG:1314, about 2 m accuracy in Great Britain"),
                                           (31370, "EPSG:15929, about 1 m accuracy in Belgium")])
def test_review_says_which_datum_shift_was_applied(code, applied):
    projection = crs.from_epsg(code)
    west, east, south, north = AREA[code]
    lon, lat = (west + east) / 2, (south + north) / 2
    box = np.array([[lon - .5, lat - .3], [lon + .5, lat - .3], [lon + .5, lat + .3],
                    [lon - .5, lat + .3], [lon - .5, lat - .3]])
    x, y = projection.from_lonlat(box[:, 0], box[:, 1])
    payload = _geojson(np.column_stack([x, y]).tolist(), {"type": "name", "properties": {"name": f"EPSG:{code}"}})
    report = inspect(payload, "map.geojson")["report"]
    rows = [row["detail"] for row in report["transformed"] if row["what"] == "Coordinate system"]
    assert len(rows) == 1 and projection.label in rows[0]
    assert f"Datum shift applied: {projection.datum} → WGS 84 ({applied})" in rows[0]
    assert "not applied" not in rows[0]


@pytest.mark.parametrize("code", CODES)
def test_a_named_geojson_lands_where_its_degrees_would(code):
    projection = crs.from_epsg(code)
    west, east, south, north = AREA[code]
    t = np.linspace(0, 1, 24, endpoint=False)
    box = np.vstack([np.column_stack([np.full(24, west), south + t * (north - south)]),
                     np.column_stack([west + t * (east - west), np.full(24, north)]),
                     np.column_stack([np.full(24, east), north - t * (north - south)]),
                     np.column_stack([east - t * (east - west), np.full(24, south)]), [[west, south]]])
    x, y = projection.from_lonlat(box[:, 0], box[:, 1])
    projected = _geojson(np.column_stack([x, y]).tolist(), {"type": "name", "properties": {"name": f"EPSG:{code}"}})
    assert int((ti.geojson_field(projected) != ti.geojson_field(_geojson(box.tolist()))).sum()) <= 2
    source = read_source(projected, "map.geojson")
    assert source["crs"]["reprojected"] is True and source["crs"]["kind"] == projection.kind


@pytest.mark.parametrize("code", CODES)
def test_a_named_geotiff_is_resampled_onto_longitude_and_latitude(code):
    """Height is the cell's own easting in km: linear, so bilinear sampling
    in the projected grid must reproduce it exactly."""
    projection = crs.from_epsg(code)
    west, east, south, north = AREA[code]
    pixel = 1000.0
    x0, y0 = map(float, projection.from_lonlat((west + east) / 2, (south + north) / 2))
    values = np.tile((x0 + (np.arange(50) + .5) * pixel) / 1000, (40, 1))
    source = read_source(_geotiff(values, pixel, (x0, y0), _keys((1024, 1), (3072, code))), "dem.tif")
    assert source["geotiff"]["degrees"] and source["crs"]["reprojected"]
    field, east_m, north_m = _sampled(source, projection)
    interior = (east_m > x0 + pixel) & (east_m < x0 + 49 * pixel) & (north_m < y0 - pixel) & (north_m > y0 - 39 * pixel)
    assert interior.sum() > 800
    np.testing.assert_allclose(field[interior], east_m[interior] / 1000, atol=.0005, rtol=0)


@pytest.mark.parametrize("code, extra", [
    (27700, [(2048, 4277), (3076, 9001), (3075, 1), (2056, 7001), (3080, -2.0), (3092, 0.9996012717),
             (3083, -100000.0)]),
    (31370, [(2048, 4313), (3075, 8), (2056, 7022), (3081, 90.0), (3078, 51.1666672333333)]),
])
def test_named_geotiff_with_consistent_and_contradictory_keys(code, extra):
    def tags(extra):
        pairs = [(1024, 1), (3072, code)] + [(key, value) for key, value in extra if isinstance(value, int)]
        found = {34735: _keys(*pairs), 34736: []}
        for key, value in extra:
            if isinstance(value, float):
                found[34735][3] += 1
                found[34735] += [key, 34736, 1, len(found[34736])]
                found[34736].append(value)
        return found
    assert crs.from_geokeys(tags(extra)).code == f"EPSG:{code}"
    for key, value in extra:
        wrong = value + 1 if isinstance(value, float) else value + 2
        with pytest.raises(crs.CRSError, match="inconsistent with its authority code"):
            crs.from_geokeys(tags([(k, wrong if k == key else v) for k, v in extra]))


def test_belge_lambert_72_is_still_refused_by_name():
    """EPSG:31300, the older Belgian grid, is method 9803 (2SP Belgium)."""
    with pytest.raises(crs.CRSError) as caught:
        crs.from_epsg(31300)
    assert "EPSG:31300 (BD72 / Belge Lambert 72) is not supported yet" in str(caught.value)
