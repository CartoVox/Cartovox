"""Bounded EPSG conversion19914 GeoTIFF imports, independent of CRS28992.

OGC19-008r4 26.4,27.3-4,30.3; GDAL oblique stereographic parameter
mapping; native PROJ EPSG19914 fixes five RD New parameters in degrees/metres.
Only explicit Amersfoort4289 with coherent coordinate units is accepted.
"""
from dataclasses import replace
import base64

import numpy as np
import pytest

from world import crs
from world.import_workshop import read_source
from test_import_crs import _sampled
from test_import_crs_oblique_named import EXPLICIT
from test_import_crs_polar_c_keys import geotiff, tags

REGISTERED = {1024: 1, 3072: 32767, 2048: 4289, 3074: 19914, 3076: 9001}
UNITS = [(1.,9001),(.3048,9002),(1200/3937,9003),(2.,32767)]


def registered(unit=1.,code=9001,redundant=False):
    keys={**REGISTERED,3076:code}
    if code==32767: keys[3077]=unit
    if redundant:
        keys.update(EXPLICIT)
        keys.update({3074:19914,3076:code,3077:unit,3082:155000/unit,3083:463000/unit,
            2050:6289,2056:7004,2057:6377397.155,2058:6377397.155*(1-1/299.1528128),
            2059:299.1528128,2051:8901,2052:9001,2053:1.,2054:9102,2055:np.pi/180,2061:0.})
    return keys


@pytest.mark.parametrize('unit,code',UNITS)
@pytest.mark.parametrize('redundant',[False,True])
def test_registry_offsets_are_metres_and_redundant_geokeys_are_coordinate_units(unit,code,redundant):
    p=crs.from_geokeys(tags(registered(unit,code,redundant)))
    expected=replace(crs.from_epsg(28992),unit=unit)
    lon,lat=np.meshgrid(np.linspace(3.2,7.3,13),np.linspace(50.7,53.7,11))
    np.testing.assert_array_equal(p.from_lonlat(lon,lat),expected.from_lonlat(lon,lat))
    np.testing.assert_allclose(p.to_lonlat(*p.from_lonlat(lon,lat)),[lon,lat],atol=1e-10,rtol=0)
    assert p.kind==crs.OBLIQUE_STEREOGRAPHIC and p.code==''
    assert p.datum=='Amersfoort' and p.datum_shift=='unknown' and 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in p.datum_note
    assert (p.a,p.f)==crs.ELLIPSOIDS['Bessel 1841']
    assert (p.false_easting,p.false_northing)==(155000,463000)
    assert '19914' in p.label and '28992' not in p.label


@pytest.mark.parametrize('omitted',[(1024,),(3072,),(1024,3072)])
def test_conversion_declaration_routes_without_model_or_projected_code(omitted):
    keys={k:v for k,v in REGISTERED.items() if k not in omitted}
    assert crs.from_geokeys(tags(keys)).kind==crs.OBLIQUE_STEREOGRAPHIC
    source=read_source(geotiff(np.arange(400).reshape(20,20),keys,(100,0,155000,0,-100,463000)),'registered.tif')
    assert source['crs']['reprojected'] and source['geotiff']['degrees']


@pytest.mark.parametrize('key',[2048,3076])
def test_registry_conversion_cannot_supply_base_or_coordinate_units(key):
    keys=dict(REGISTERED);keys.pop(key)
    with pytest.raises(crs.CRSError):crs.from_geokeys(tags(keys))


@pytest.mark.parametrize('key,value',[(1024,0),(1024,2),(1024,3),(3072,3857),(3072,32631),(3072,4326),
    (2048,4326),(2048,32767),(2048,3857),(2050,6326),(2056,7030),(2057,6378137.),
    (2058,6356752.),(2059,298.257223563),(2052,9002),(2053,.3048),(2054,9101),
    (2055,1.),(2051,8903),(2061,2.3),(3075,9809),(3075,14),(3075,32767),
    (3076,9102),(3076,32767),(3077,.3048),(3080,5.2),(3081,52.),(3092,1.),
    (3082,0.),(3083,0.),(3084,5.),(3088,5.),(3093,1.)])
def test_registered_redundant_conflicts_are_refused_and_keep_raster_fallback(key,value):
    keys={**REGISTERED,key:value}
    with pytest.raises(crs.CRSError):crs.from_geokeys(tags(keys))
    values=np.arange(400).reshape(20,20)
    source=read_source(geotiff(values,keys,(100,0,155000,0,-100,463000)),'refused.tif')
    assert source['crs']['refused'] and source['geotiff']['degrees'] is False
    np.testing.assert_array_equal(source['field'],values)


@pytest.mark.parametrize('key,value',[(3082,155000.),(3083,463000.)])
def test_foot_axis_offsets_cannot_repeat_registry_metres_as_foot_values(key,value):
    with pytest.raises(crs.CRSError,match='parameters inconsistent'):
        crs.from_geokeys(tags({**registered(.3048,9002),key:value}))


@pytest.mark.parametrize('conversion',[19913,9809])
def test_other_conversion_is_not_assumed_to_be_rd_new(conversion):
    with pytest.raises(crs.CRSError):crs.from_geokeys(tags({**REGISTERED,3074:conversion}))


@pytest.mark.parametrize('unit,code',UNITS[:3])
@pytest.mark.parametrize('rotation',[False,True])
@pytest.mark.parametrize('point',[False,True])
def test_actual_geotiff_affine_gradient_nodata_and_pixel_centres(unit,code,rotation,point):
    p=crs.from_geokeys(tags(registered(unit,code)))
    x0,y0=map(float,p.from_lonlat(5.8,53.1))
    a,b,d,e=300/unit,(80 if rotation else 0)/unit,(60 if rotation else 0)/unit,-300/unit
    rr,cc=np.mgrid[:40,:50]
    x=a*(cc+.5)+b*(rr+.5)+x0;y=d*(cc+.5)+e*(rr+.5)+y0
    values=x*unit/1000+y*unit/2000;values[:4,:5]=-9999
    affine=(a,b,x0+(a+b)/2 if point else x0,d,e,y0+(d+e)/2 if point else y0)
    source=read_source(geotiff(values,registered(unit,code),affine,-9999,point),'registered.tif')
    assert source['crs']['reprojected'] and source['geotiff']['degrees']
    assert 'Amersfoort' in source['crs']['note'] and 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in source['crs']['note']
    field,east,north=_sampled(source,p)
    cols,rows=(np.linalg.inv([[a,b],[d,e]])@np.array([east-x0,north-y0]).reshape(2,-1)).reshape((2,)+east.shape)
    inside=(cols>6)&(cols<48)&(rows>5)&(rows<38)
    assert inside.sum()>600
    np.testing.assert_allclose(field[inside],(east*unit/1000+north*unit/2000)[inside],atol=.0001,rtol=0)
    assert source['geotiff']['nodata']==-9999
    assert source['geotiff']['nodata_pixels']>source['geotiff']['reprojected']['outside_footprint_pixels']
    missing=(cols>0)&(rows>0)&(np.rint(cols-.5)<5)&(np.rint(rows-.5)<4)
    assert missing.sum()>0
    np.testing.assert_array_equal(field[missing],np.full(missing.sum(),field.min()))


@pytest.mark.parametrize('first,second',[(19914,19913),(19913,19914)])
def test_raw_duplicate_conversion_both_orders_cannot_hide_added_slice(monkeypatch,first,second):
    import test_import_crs_polar_c_keys as fixtures
    entries={**REGISTERED,2048:4326};raw=tags(entries)
    directory=list(raw[34735]);directory[3]+=1
    offset=next(i for i in range(4,len(directory),4) if directory[i]==3074)
    directory[offset:offset+4]=[3074,0,1,first];directory.extend([3074,0,1,second]);raw[34735]=tuple(directory)
    with pytest.raises(crs.CRSError,match='duplicate'):crs.from_geokeys(raw)
    monkeypatch.setattr(fixtures,'tags',lambda ignored:raw)
    source=read_source(fixtures.geotiff(np.arange(400).reshape(20,20),entries,(100,0,155000,0,-100,463000)),'duplicate.tif')
    assert 'duplicate' in source['crs']['refused'] and source['geotiff']['degrees'] is False


@pytest.mark.parametrize('key,location,offset',[(2050,999,6289),(2050,34736,999),(2050,34737,999),
    (3074,999,19914),(3081,34736,999),(3073,34737,999)])
def test_registered_unreadable_redundant_metadata_is_not_discarded(monkeypatch,key,location,offset):
    import test_import_crs_polar_c_keys as fixtures
    raw=tags({**REGISTERED,2050:6289,3081:52.,3073:'RD New'})
    directory=list(raw[34735]);position=next(i for i in range(4,len(directory),4) if directory[i]==key)
    directory[position+1]=location;directory[position+3]=offset;raw[34735]=tuple(directory)
    with pytest.raises(crs.CRSError,match='locations or offsets'):crs.from_geokeys(raw)
    monkeypatch.setattr(fixtures,'tags',lambda ignored:raw)
    source=read_source(fixtures.geotiff(np.arange(400).reshape(20,20),REGISTERED,(100,0,155000,0,-100,463000)),'unreadable.tif')
    assert 'locations or offsets' in source['crs']['refused'] and source['geotiff']['degrees'] is False


@pytest.mark.parametrize('key,value',[(2057,6377397.155),(2059,299.1528128),(3077,1.),(3081,52.1561605555556)])
def test_actual_scalar_double_registered_metadata_is_normalized(key,value):
    source=read_source(geotiff(np.arange(400).reshape(20,20),{**REGISTERED,key:value},(100,0,155000,0,-100,463000)),'single-double.tif')
    assert source['crs']['reprojected'] and source['crs']['kind']==crs.OBLIQUE_STEREOGRAPHIC


def test_explicit_ct16_with_registered_conversion_is_accepted_and_inspect_report_is_truthful(tmp_path):
    from studio_routes.actions import dispatch_action_route
    payload=geotiff(np.arange(400).reshape(20,20),{**EXPLICIT,3074:19914},(100,0,155000,0,-100,463000))
    response=dispatch_action_route('/api/import-workshop/inspect',body={'filename':'registered.tif',
        'data_url':'data:application/octet-stream;base64,'+base64.b64encode(payload).decode()},
        context={'worlds_root':lambda:str(tmp_path)})
    assert response.status==200 and response.body['preview_data_url'].startswith('data:image/')
    note=response.body['source']['crs']['note']
    assert 'Amersfoort' in note and 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in note
    detail=next(row['detail'] for row in response.body['report']['transformed'] if row['what']=='Coordinate system')
    assert 'Amersfoort' in detail and 'Datum shift applied: Amersfoort → WGS 84 (EPSG:4833' in detail
