"""Bounded named RD New and explicit GeoTIFF CT16 metadata imports."""
import base64
import re

import numpy as np
import pytest

from world import crs
from world.import_workshop import read_source
from test_import_crs import _geojson
from test_import_crs_oblique import wkt
from test_import_crs_polar_c_keys import geotiff, tags
from test_terrain_imports import shapefile, zipped, _polygon_record

NAMED = {1024: 1, 3072: 28992}
EXPLICIT = {1024: 1, 3072: 32767, 2048: 4289, 3075: 16, 3076: 9001,
            3080: 5.38763888888889, 3081: 52.1561605555556, 3092: .9999079,
            3082: 155000., 3083: 463000.}


def named_wkt(version=2):
    return wkt(version)[:-1] + ',ID["EPSG",28992]]'


@pytest.mark.parametrize('read', [lambda: crs.from_epsg(28992), lambda: crs.from_name('EPSG:28992'),
                                 lambda: crs.from_wkt(named_wkt(1)), lambda: crs.from_wkt(named_wkt(2)),
                                 lambda: crs.from_geokeys(tags(NAMED)), lambda: crs.from_geokeys(tags(EXPLICIT))])
def test_named_and_explicit_rd_new_projection(read):
    p = read()
    assert p.kind == crs.OBLIQUE_STEREOGRAPHIC and p.datum == 'Amersfoort'
    assert p.datum_shift == 'unknown' and 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in p.datum_note
    np.testing.assert_allclose(p.from_lonlat(6, 53, datum=False), [196105.283, 557057.739], atol=.001, rtol=0)
    np.testing.assert_allclose(p.to_lonlat(196105.283, 557057.739, datum=False), [6, 53], atol=4e-9, rtol=0)


def test_named_base_is_bessel_and_shifted_by_its_published_transformation():
    p = crs.from_epsg(4289)
    assert p.geographic and p.datum == 'Amersfoort' and p.datum_shift == 'unknown'
    assert (p.a, p.f) == crs.ELLIPSOIDS['Bessel 1841']
    np.testing.assert_array_equal(p.to_lonlat([5, 6], [52, 53], datum=False), [[5, 6], [52, 53]])
    # PROJ 9.8.1: cct EPSG:4833 (Amersfoort to WGS 84 (4)), 52N 5E.
    np.testing.assert_allclose(p.to_lonlat(5, 52), [4.999620867781, 51.999030682337], atol=1e-11, rtol=0)
    assert 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in crs.from_geokeys(tags({1024: 2, 2048: 4289})).datum_note


@pytest.mark.parametrize('key,value', [(2048,4326),(2050,6326),(2056,7030),(2057,6378137.),(2058,6356752.),
        (2059,298.257223563),(2052,9002),(2053,.3048),(2054,9101),(2055,1.),(2051,8903),(2061,2.3),
        (3075,9809),(3075,14),(3074,19913),(3074,9809),(3076,9002),(3077,.3048),
        (3080,5.2),(3081,52.),(3092,1.),(3082,0.),(3083,0.),(3084,5.),(3093,1.)])
def test_named_geotiff_redundant_conflicts_refused(key, value):
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags({**NAMED,key:value}))


@pytest.mark.parametrize('key,value', [(2048,3857),(2050,6326),(2056,7030),(2057,6378137.),(2059,298.2),
        (2052,9002),(2053,.3048),(2054,9101),(2055,1.),(2051,8903),(2061,2.3),
        (3074,9809),(3076,32767),(3077,.3048),(3078,30.),(3084,5.),(3093,1.),(3081,90.),(3092,0.)])
def test_explicit_geotiff_ambiguities_refused(key, value):
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags({**EXPLICIT,key:value}))


@pytest.mark.parametrize('key',[2048,3076,3080,3081,3092,3082,3083])
def test_explicit_geotiff_each_required_declaration(key):
    keys = dict(EXPLICIT); keys.pop(key)
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags(keys))


@pytest.mark.parametrize('unit,code',[(1,9001),(.3048,9002),(1200/3937,9003),(2,32767)])
@pytest.mark.parametrize('base',[4326,4289,32767])
def test_explicit_geotiff_units_and_explicit_base_datum_not_display_citation(unit,code,base):
    keys = {**EXPLICIT,2048:base,3076:code,3082:155000/unit,3083:463000/unit,
            3073:'WGS 84',2049:'WGS 84'}
    if code == 32767:
        keys[3077] = float(unit)
    if base == 32767:
        keys.update({2050:32767,2056:7004})
    p=crs.from_geokeys(tags(keys))
    np.testing.assert_allclose(p.from_lonlat(p.lon0,p.lat0,datum=False),[155000/unit,463000/unit],atol=1e-8,rtol=0)
    assert p.datum_shift == (None if base == 4326 else 'unknown')
    if base == 32767:
        # A user-defined datum on Bessel is not Amersfoort: nothing is shifted.
        assert 'no shift applied' in p.datum_note


def test_user_base_explicit_datum_code_is_authoritative_and_ellipsoid_must_agree():
    keys={**EXPLICIT,2048:32767,2050:6289,2056:7004,2049:'WGS 84'}
    p=crs.from_geokeys(tags(keys)); assert p.datum=='Amersfoort'
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags({**keys,2056:7030}))
    p=crs.from_geokeys(tags({**keys,2056:32767,2057:6377397.155,2059:299.1528128}))
    assert p.datum=='Amersfoort'


@pytest.mark.parametrize('old,new', [('Oblique Stereographic','Transverse Mercator'),
    ('DATUM["Amersfoort"','DATUM["WGS1984"'),('6377397.155','6378137'),
    ('52.1561605555556','52'),('5.38763888888889','5'),('0.9999079','1'),
    ('155000.0','0'),('463000.0','0'),('LENGTHUNIT["coordinate unit",1]','LENGTHUNIT["foot",.3048]'),
    ('ID["EPSG",28992]','ID["EPSG",28992],ID["EPSG",28992]')])
def test_named_wkt_conflicts_cannot_be_hidden_by_outer_authority(old,new):
    text=named_wkt(); assert old in text
    with pytest.raises(crs.CRSError):
        crs.from_wkt(text.replace(old,new))


def test_named_wkt_complete_authorities_and_display_names():
    text=named_wkt().replace('BASEGEOGCRS["Amersfoort",','BASEGEOGCRS["WGS 84",ID["EPSG",4289],')
    text=text.replace('DATUM["Amersfoort",','DATUM["Amersfoort",ID["EPSG",6289],')
    text=text.replace('ELLIPSOID["explicit",6377397.155,299.1528128]',
                      'ELLIPSOID["Bessel 1841",6377397.155,299.1528128,ID["EPSG",7004]]')
    p=crs.from_wkt(text)
    assert p.code=='EPSG:28992' and p.datum=='Amersfoort' and 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in p.datum_note
    with pytest.raises(crs.CRSError):
        crs.from_wkt(text.replace('ID["EPSG",4289]','ID["EPSG",4326]'))


def test_named_geographic_wkt_explicit_metadata_checks():
    text=('GEOGCS["WGS 84",DATUM["Amersfoort",SPHEROID["Bessel 1841",6377397.155,299.1528128],'
          'AUTHORITY["EPSG",6289]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],AUTHORITY["EPSG",4289]]')
    assert crs.from_wkt(text).datum=='Amersfoort'
    for old,new in [('6377397.155','6378137'),('6289','6326'),('PRIMEM["Greenwich",0]','PRIMEM["Paris",2.3]'),
                    ('0.0174532925199433','1'),('DATUM["Amersfoort"','DATUM["WGS 84"')]:
        with pytest.raises(crs.CRSError): crs.from_wkt(text.replace(old,new))
    for key,value in [(2056,7030),(2050,6326),(2054,9101),(3075,16)]:
        with pytest.raises(crs.CRSError): crs.from_geokeys(tags({1024:2,2048:4289,key:value}))


def test_real_named_vector_and_tiff_inspection_and_warning(tmp_path):
    from studio_routes.actions import dispatch_action_route
    p=crs.from_epsg(28992)
    box=np.array([[5.8,52.8],[6.1,52.8],[6.1,53.1],[5.8,53.1],[5.8,52.8]])
    ring=np.column_stack(p.from_lonlat(*box.T)).tolist()
    sources=[(_geojson(ring,{'type':'name','properties':{'name':'EPSG:28992'}}),'rd.geojson'),
             (zipped({'map.shp':shapefile([_polygon_record(1,[ring])]),'map.prj':named_wkt(1)}),'rd.zip')]
    for keys in [NAMED,EXPLICIT]:
        sources.append((geotiff(np.arange(400).reshape(20,20),keys,(100,0,155000,0,-100,463000)),'rd.tif'))
    for payload,name in sources:
        source=read_source(payload,name)
        assert source['crs']['reprojected'] and source['crs']['kind']==crs.OBLIQUE_STEREOGRAPHIC
        assert 'Amersfoort' in source['crs']['note'] and 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in source['crs']['note']
        response=dispatch_action_route('/api/import-workshop/inspect',body={'filename':name,
            'data_url':'data:application/octet-stream;base64,'+base64.b64encode(payload).decode()},
            context={'worlds_root':lambda:str(tmp_path)})
        assert response.status==200 and response.body['preview_data_url'].startswith('data:image/')
        assert 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in response.body['source']['crs']['note']


def test_refused_ct_epsg_method_keeps_raster_fallback_and_advice():
    payload=geotiff(np.arange(400).reshape(20,20),{**EXPLICIT,3075:9809},(100,0,155000,0,-100,463000))
    source=read_source(payload,'unsupported.tif')
    assert source['crs']['refused'] and 'reproject' in source['crs']['refused']
    assert source['geotiff']['degrees'] is False


@pytest.mark.parametrize('model',[0,2,3])
def test_named_and_ct16_conflicting_model_never_hides_metadata(model):
    for entries in [NAMED,EXPLICIT]:
        with pytest.raises(crs.CRSError): crs.from_geokeys(tags({**entries,1024:model}))


@pytest.mark.parametrize('code',[3857,3413,4326])
def test_ct16_unrelated_projected_authority_never_hides_method(code):
    with pytest.raises(crs.CRSError): crs.from_geokeys(tags({**EXPLICIT,3072:code}))


def test_duplicate_geotiff_declarations_refused_in_added_slice():
    raw=tags(EXPLICIT)
    directory=list(raw[34735]);directory[3]+=1
    directory.extend([3075,0,1,14]);raw[34735]=tuple(directory)
    with pytest.raises(crs.CRSError): crs.from_geokeys(raw)


@pytest.mark.parametrize('wrapper',['BOUNDCRS[SOURCECRS[{inner}]]','COMPOUNDCRS["compound",{inner}]'])
def test_added_named_bound_and_compound_definitions_stay_outside_slice(wrapper):
    for inner in [named_wkt(), 'GEOGCS["Amersfoort",ID["EPSG",4289]]']:
        with pytest.raises(crs.CRSError): crs.from_wkt(wrapper.format(inner=inner))


def test_named_rd_conversion_authority_and_redundant_geokeys_agree():
    text=named_wkt().replace('CONVERSION["explicit",','CONVERSION["RD New",ID["EPSG",19914],')
    assert crs.from_wkt(text).code=='EPSG:28992'
    with pytest.raises(crs.CRSError): crs.from_wkt(text.replace('19914','19913'))
    keys={**NAMED,**EXPLICIT,3072:28992,3074:19914,2050:6289,2056:7004,2051:8901,2054:9102,2052:9001,
          2057:6377397.155,2059:299.1528128,3077:1.}
    assert crs.from_geokeys(tags(keys)).code=='EPSG:28992'


@pytest.mark.parametrize('base',[4326,4289])
def test_explicit_ct16_without_model_or_projected_code_still_reads_projected_metadata(base):
    keys={key:value for key,value in EXPLICIT.items() if key not in (1024,3072)}
    keys[2048]=base
    p=crs.from_geokeys(tags(keys)); assert p.kind==crs.OBLIQUE_STEREOGRAPHIC
    source=read_source(geotiff(np.arange(400).reshape(20,20),keys,(100,0,155000,0,-100,463000)),'ct16.tif')
    assert source['crs']['reprojected'] and source['crs']['kind']==crs.OBLIQUE_STEREOGRAPHIC
    assert source['geotiff']['degrees'] is True


@pytest.mark.parametrize('key,first,second',[(3075,16,1),(3075,1,16),(3072,28992,32631),(3072,32631,28992)])
def test_raw_duplicate_added_declarations_both_orders_cannot_hide_metadata(monkeypatch,key,first,second):
    import test_import_crs_polar_c_keys as fixtures
    entries={**EXPLICIT,2048:4326}
    raw=tags(entries)
    directory=list(raw[34735]);directory[3]+=1
    offset=next(i for i in range(4,len(directory),4) if directory[i]==key)
    directory[offset:offset+4]=[key,0,1,first]
    directory.extend([key,0,1,second]);raw[34735]=tuple(directory)
    with pytest.raises(crs.CRSError,match='duplicate'):
        crs.from_geokeys(raw)
    monkeypatch.setattr(fixtures,'tags',lambda ignored:raw)
    payload=fixtures.geotiff(np.arange(400).reshape(20,20),entries,(100,0,155000,0,-100,463000))
    source=read_source(payload,'duplicate-oblique.tif')
    assert 'duplicate' in source['crs']['refused']
    assert source['geotiff']['degrees'] is False


@pytest.mark.parametrize('code',[3857,32631,3413])
def test_amersfoort_base_cannot_be_ignored_by_unrelated_named_projected_crs(code):
    keys={1024:1,3072:code,2048:4289}
    with pytest.raises(crs.CRSError,match='base CRS inconsistent'):
        crs.from_geokeys(tags(keys))
    source=read_source(geotiff(np.arange(400).reshape(20,20),keys,(100,0,155000,0,-100,463000)),'mixed-base.tif')
    assert 'base CRS inconsistent' in source['crs']['refused'] and source['geotiff']['degrees'] is False


@pytest.mark.parametrize('key,location,value',[(2050,999,6326),(2050,34736,999),(2050,34737,999),
                                             (3081,34736,999),(3073,34737,999)])
def test_added_raw_metadata_with_unreadable_location_or_offset_is_not_discarded(monkeypatch,key,location,value):
    import test_import_crs_polar_c_keys as fixtures
    raw=tags({**NAMED,2050:6326,3081:52.,3073:'RD New'})
    directory=list(raw[34735]);offset=next(i for i in range(4,len(directory),4) if directory[i]==key)
    directory[offset+1]=location;directory[offset+3]=value;raw[34735]=tuple(directory)
    with pytest.raises(crs.CRSError,match='locations or offsets'):
        crs.from_geokeys(raw)
    monkeypatch.setattr(fixtures,'tags',lambda ignored:raw)
    source=read_source(fixtures.geotiff(np.arange(400).reshape(20,20),NAMED,(100,0,155000,0,-100,463000)),'malformed-metadata.tif')
    assert 'locations or offsets' in source['crs']['refused'] and source['geotiff']['degrees'] is False


@pytest.mark.parametrize('key,value',[(2057,6377397.155),(2059,299.1528128),(3077,1.)])
def test_named_real_tiff_single_double_metadata_normalizes_and_validates(key,value):
    source=read_source(geotiff(np.arange(400).reshape(20,20),{**NAMED,key:value},(100,0,155000,0,-100,463000)),'single-double.tif')
    assert source['crs']['kind']==crs.OBLIQUE_STEREOGRAPHIC and source['crs']['reprojected']
    assert 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in source['crs']['note']
