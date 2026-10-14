"""Registered EPSG9830 CRS/conversion GeoKeys, with exact bounded refusals.

Primary references: IOGP GN7-2 December2024 pp86-87; PROJ9.8.1 EPSG
database CRS2985/base4636/conversion19983; OGC19-008r4 26.4 and 27.3-4.
GeoTIFF method keys use GeoTIFF's list, not EPSG method9830.
"""
from dataclasses import replace
import base64
import io

import numpy as np
import pytest
from PIL import Image
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from world import crs, terrain_interchange as ti
from world.import_workshop import read_source
from test_import_crs import _geojson, _sampled
from test_import_crs_polar_c import PETRELS_WKT1, PETRELS_WKT2


def tags(entries):
    directory = [1, 1, 1, len(entries)]
    doubles = []
    ascii_values = ''
    for key, value in sorted(entries.items()):
        if isinstance(value, str):
            text = value + '|'
            directory.extend([key, 34737, len(text), len(ascii_values)])
            ascii_values += text
        elif isinstance(value, float):
            directory.extend([key, 34736, 1, len(doubles)])
            doubles.append(value)
        else:
            directory.extend([key, 0, 1, value])
    return {34735: tuple(directory), 34736: tuple(doubles), 34737: ascii_values}


def geotiff(values, entries, affine, nodata=None, point=False):
    info = ImageFileDirectory_v2()
    for key, value in tags(entries | {1025: 2 if point else 1}).items():
        if value:
            info[key] = value
            info.tagtype[key] = {34735: 3, 34736: 12, 34737: 2}[key]
    a, b, c, d, e, f = affine
    info.tagtype[ti.GEOTIFF_TRANSFORM] = 12
    info[ti.GEOTIFF_TRANSFORM] = tuple(map(float,(a,b,0,c,d,e,0,f,0,0,1,0,0,0,0,1)))
    if nodata is not None:
        info[ti.GEOTIFF_NODATA] = str(nodata)
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(values, dtype=np.float32)).save(buffer, format='TIFF', tiffinfo=info)
    return buffer.getvalue()


NAMED = {1024:1, 3072:2985}
REGISTERED = {1024:1, 3072:32767, 2048:4636, 3074:19983, 3076:9001}


@pytest.mark.parametrize('name', ['EPSG:2985', 'urn:ogc:def:crs:EPSG::2985',
                                  'http://www.opengis.net/def/crs/EPSG/0/2985'])
def test_named_lookup_keeps_primary_coordinates_and_explicit_wkt_output(name):
    projection = crs.from_name(name)
    assert projection.datum == 'Petrels 1972' and projection.datum_shift == 'unknown'
    assert 'no shift applied' in projection.datum_note
    point = [140+4/60+17.04/3600, -(66+36/60+18.82/3600)]
    np.testing.assert_allclose(projection.from_lonlat(*point), [303169.522,244055.721], atol=.001, rtol=0)
    for wkt in [PETRELS_WKT1, PETRELS_WKT2]:
        assert crs.from_wkt(wkt).summary() == projection.summary()
        np.testing.assert_array_equal(crs.from_wkt(wkt).from_lonlat(*point), projection.from_lonlat(*point))
    assert crs.from_epsg(4636).geographic
    assert crs.from_epsg(4636).datum_note == projection.datum_note


@pytest.mark.parametrize('entries', [NAMED, REGISTERED,
    REGISTERED | {3075:15,3078:-67.0,3095:140.0,3086:300000.0,3087:200000.0},
    NAMED | {2048:4636,2050:6636,2056:7022,3074:19983,3075:15}])
def test_geokeys_identify_registered_variant_c_and_local_datum(entries):
    projection = crs.from_geokeys(tags(entries))
    expected = crs.from_epsg(2985)
    lon, lat = np.meshgrid(np.linspace(139.44,141.5,11),np.linspace(-66.78,-66.1,9))
    np.testing.assert_array_equal(projection.from_lonlat(lon,lat),expected.from_lonlat(lon,lat))
    np.testing.assert_allclose(projection.to_lonlat(*projection.from_lonlat(lon,lat)),[lon,lat],atol=1e-10,rtol=0)
    assert projection.datum_note == expected.datum_note


@pytest.mark.parametrize('unit,code', [(1.0,9001),(.3048,9002),(1200/3937,9003)])
def test_registered_conversion_keeps_offsets_in_metres_for_foot_axes(unit,code):
    projection = crs.from_geokeys(tags(REGISTERED | {3076:code}))
    np.testing.assert_allclose(projection.from_lonlat(140,-67),np.array([300000,200000])/unit,atol=1e-8,rtol=0)
    expected = replace(crs.from_epsg(2985),unit=unit)
    np.testing.assert_array_equal(projection.from_lonlat([139.8,140.4],[-66.5,-66.3]),
                                  expected.from_lonlat([139.8,140.4],[-66.5,-66.3]))


def test_registered_conversion_uses_the_explicit_base_without_assuming_petrels():
    from test_import_crs_polar_c import _wkt
    wgs = crs.from_geokeys(tags(REGISTERED | {2048:4326}))
    explicit = crs.from_wkt(_wkt())
    np.testing.assert_array_equal(wgs.from_lonlat([139.8,140.4],[-66.5,-66.3]),
                                  explicit.from_lonlat([139.8,140.4],[-66.5,-66.3]))
    assert wgs.datum == 'WGS 84' and not wgs.datum_note
    user = REGISTERED | {2048:32767,2049:'Petrels 1972',2056:7022}
    local = crs.from_geokeys(tags(user))
    assert local.datum == 'Petrels 1972' and 'no shift applied' in local.datum_note
    np.testing.assert_allclose(local.from_lonlat(140,-67),[300000,200000],atol=1e-8,rtol=0)


@pytest.mark.parametrize('change',[{2057:-1.0,2059:297.0},{2057:6378388.0,2059:-297.0},
                                   {3076:32767,3077:0.0}])
def test_registered_conversion_refuses_invalid_explicit_ellipsoid_or_units(change):
    entries=REGISTERED | {2048:32767,2057:6378388.0,2059:297.0}
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags(entries | change))


@pytest.mark.parametrize('citation',['WGS 84','Petrels 1972'])
def test_registered_conversion_does_not_infer_missing_base_from_citation(citation):
    entries=REGISTERED | {2049:citation,2056:7022}
    del entries[2048]
    with pytest.raises(crs.CRSError,match='explicitly declare'):
        crs.from_geokeys(tags(entries))


def test_registered_user_base_needs_an_explicit_ellipsoid_even_with_known_citation():
    with pytest.raises(crs.CRSError,match='explicitly declare'):
        crs.from_geokeys(tags(REGISTERED | {2048:32767,2049:'WGS 84'}))


@pytest.mark.parametrize('change',[{2050:6326},{2056:7030},{2057:6378137.0},
    {2058:6356752.314245},{2059:298.257223563},{2056:32767},
    {3077:.3048},{2055:1.0},{2052:9002},{2053:.3048}])
def test_registered_named_base_cannot_discard_redundant_conflicting_metadata(change):
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags(REGISTERED | change))


@pytest.mark.parametrize('change',[{2050:6326},{2057:6378137.0},{2059:298.257223563},
                                   {2049:'WGS 84'}])
def test_registered_user_base_cannot_discard_conflicting_datum_or_ellipsoid(change):
    entries=REGISTERED | {2048:32767,2049:'Petrels 1972',2056:7022}
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags(entries | change))


def test_registered_consistent_redundant_metadata_retains_exact_output():
    expected=crs.from_geokeys(tags(REGISTERED))
    explicit=REGISTERED | {2050:6636,2056:7022,2057:6378388.0,
        2058:6378388.0*(1-1/297),2059:297.0,3077:1.0,2055:np.pi/180,
        2052:9001,2053:1.0}
    actual=crs.from_geokeys(tags(explicit))
    np.testing.assert_array_equal(actual.from_lonlat([139.8,140.4],[-66.5,-66.3]),
                                  expected.from_lonlat([139.8,140.4],[-66.5,-66.3]))


@pytest.mark.parametrize('entries', [NAMED,REGISTERED])
@pytest.mark.parametrize('change', [{3075:9830},{3075:16},{3078:-70.0},{3095:0.0},
    {3082:300000.0},{3083:200000.0},{3081:-67.0},{3092:1.0},{3086:0.0},
    {3087:float('nan')},{2054:9101},{2051:8903},{2061:2.0}])
def test_registered_c_metadata_conflicts_refused(entries,change):
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags(entries | change))


@pytest.mark.parametrize('change', [{2048:4326},{3074:16033},{3076:9002},{2050:6326},
                                   {2056:7030},{2057:6378137.0},{2059:298.257223563},
                                   {3077:.3048}])
def test_named_c_cannot_discard_conflicting_base_conversion_or_units(change):
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags(NAMED | change))


def test_generic_polar_keys_do_not_guess_c_or_treat_epsg_method_as_geotiff_method():
    for method in [15,9830]:
        entries = {1024:1,3072:32767,2048:4326,3075:method,3076:9001,
                   3078:-67.0,3095:140.0,3086:300000.0,3087:200000.0}
        with pytest.raises(crs.CRSError):
            crs.from_geokeys(tags(entries))
    for code in [2984,2986,19983,9830]:
        with pytest.raises(crs.CRSError):
            crs.from_epsg(code)
    with pytest.raises(crs.CRSError):
        crs.from_epsg(2985,authority='ESRI')


@pytest.mark.parametrize('entries', [NAMED,REGISTERED])
@pytest.mark.parametrize('rotation', [False,True])
def test_actual_geotiff_gradient_and_nodata_remain_registered(entries,rotation):
    projection = crs.from_epsg(2985)
    x0,y0 = map(float,projection.from_lonlat(139.8,-66.3))
    affine = (300,80 if rotation else 0,x0,60 if rotation else 0,-300,y0)
    rr,cc = np.mgrid[:40,:50]
    x = affine[0]*(cc+.5)+affine[1]*(rr+.5)+x0
    y = affine[3]*(cc+.5)+affine[4]*(rr+.5)+y0
    values = x/1000+y/2000
    values[:4,:5] = -9999
    payload = geotiff(values,entries,affine,-9999)
    source = read_source(payload,'petrels.tif')
    assert source['geotiff']['degrees'] and source['crs']['reprojected']
    assert 'no shift applied' in source['crs']['note']
    field,east,north = _sampled(source,projection)
    inverse = np.linalg.inv([[affine[0],affine[1]],[affine[3],affine[4]]])
    cols,rows = (inverse @ np.array([east-x0,north-y0]).reshape(2,-1)).reshape((2,)+east.shape)
    interior = (cols>6)&(cols<48)&(rows>5)&(rows<38)
    assert interior.sum()>600
    np.testing.assert_allclose(field[interior],(east/1000+north/2000)[interior],atol=.0001,rtol=0)
    assert source['geotiff']['nodata'] == -9999
    assert source['geotiff']['nodata_pixels'] > source['geotiff']['reprojected']['outside_footprint_pixels']
    missing = (cols>0)&(rows>0)&(np.rint(cols-.5)<5)&(np.rint(rows-.5)<4)
    assert missing.sum()>0
    np.testing.assert_array_equal(field[missing],np.full(missing.sum(),field.min()))


def test_unknown_geotiff_fallback_keeps_elevation_and_warning():
    values = np.arange(400).reshape(20,20)
    source = read_source(geotiff(values,{1024:1,3072:9999},(100,0,0,0,-100,2000)),'unknown.tif')
    assert source['geotiff']['degrees'] is False
    assert 'refused' in source['crs'] and 'EPSG:9999' in source['crs']['refused']
    np.testing.assert_array_equal(source['field'],values)


def test_named_geojson_actual_inspect_api_keeps_datum_warning(tmp_path):
    from studio_routes.actions import dispatch_action_route
    projection = crs.from_epsg(2985)
    box=np.array([[139.8,-66.5],[140.4,-66.5],[140.4,-66.3],[139.8,-66.3],[139.8,-66.5]])
    ring=np.column_stack(projection.from_lonlat(*box.T)).tolist()
    raw=_geojson(ring,{'type':'name','properties':{'name':'EPSG:2985'}})
    response=dispatch_action_route('/api/import-workshop/inspect',body={
        'filename':'petrels.geojson','data_url':'data:application/geo+json;base64,'+base64.b64encode(raw).decode(),
    },context={'worlds_root':lambda:str(tmp_path)})
    assert response.status==200
    assert response.body['preview_data_url'].startswith('data:image/')
    assert 'no shift applied' in response.body['source']['crs']['note']
    detail=next(row['detail'] for row in response.body['report']['transformed'] if row['what']=='Coordinate system')
    assert 'Petrels 1972' in detail and 'no shift applied' in detail


def test_pixel_is_point_geotiff_has_the_same_physical_gradient():
    projection = crs.from_epsg(2985)
    x0,y0 = map(float,projection.from_lonlat(139.8,-66.3))
    values = np.tile((x0+(np.arange(50)+.5)*300)/1000,(40,1))
    area = read_source(geotiff(values,NAMED,(300,0,x0,0,-300,y0)),'area.tif')
    point = read_source(geotiff(values,NAMED,(300,0,x0+150,0,-300,y0-150),point=True),'point.tif')
    np.testing.assert_array_equal(area['field'],point['field'])
    assert area['geotiff']['reprojected'] == point['geotiff']['reprojected']


@pytest.mark.parametrize('alteration', [
    ('DATUM["Petrels 1972"','DATUM["Other datum"'),
    ('PARAMETER["Northing at false origin",200000','PARAMETER["Northing at false origin",200001'),
])
def test_named_c_wkt_cannot_replace_a_contradictory_explicit_definition(alteration):
    with pytest.raises(crs.CRSError,match='inconsistent'):
        crs.from_wkt(PETRELS_WKT2.replace(*alteration))
