"""Bounded EPSG9830 WKT math; no native-GIS dependency or named EPSG extension.

Primary fixture: IOGP GN7-2 (December2024), pp86-87, EPSG2985 example.
https://www.iogp.org/bookstore/wp-content/uploads/sites/2/woocommerce_uploads/2017/01/373-07-02.pdf
WKT1/2 definitions below were exported from local PROJ9.8.1 EPSG2985.
The independent projection oracle is shifted PROJ variant B, not native C:
PROJ9.8.1 does not implement/export the native variant-C conversion.
"""
from dataclasses import replace
import base64
import io
import json
import math

import numpy as np
import pytest
from PIL import Image

from world import crs
from world.import_workshop import read_source
from test_import_crs import _geojson
from test_terrain_imports import shapefile, zipped, _polygon_record

PETRELS_WKT1 = 'PROJCS["Petrels 1972 / Terre Adelie Polar Stereographic",\n    GEOGCS["Petrels 1972",\n        DATUM["Petrels_1972",\n            SPHEROID["International 1924",6378388,297,\n                AUTHORITY["EPSG","7022"]],\n            AUTHORITY["EPSG","6636"]],\n        PRIMEM["Greenwich",0,\n            AUTHORITY["EPSG","8901"]],\n        UNIT["degree",0.0174532925199433,\n            AUTHORITY["EPSG","9122"]],\n        AUTHORITY["EPSG","4636"]],\n    PROJECTION["Polar_Stereographic_(variant_C)"],\n    PARAMETER["Latitude of standard parallel",-67],\n    PARAMETER["Longitude of origin",140],\n    PARAMETER["Easting at false origin",300000],\n    PARAMETER["Northing at false origin",200000],\n    UNIT["metre",1,\n        AUTHORITY["EPSG","9001"]],\n    AUTHORITY["EPSG","2985"]]'

PETRELS_WKT2 = 'PROJCRS["Petrels 1972 / Terre Adelie Polar Stereographic",\n    BASEGEOGCRS["Petrels 1972",\n        DATUM["Petrels 1972",\n            ELLIPSOID["International 1924",6378388,297,\n                LENGTHUNIT["metre",1]]],\n        PRIMEM["Greenwich",0,\n            ANGLEUNIT["degree",0.0174532925199433]],\n        ID["EPSG",4636]],\n    CONVERSION["Terre Adelie Polar Stereographic",\n        METHOD["Polar Stereographic (variant C)",\n            ID["EPSG",9830]],\n        PARAMETER["Latitude of standard parallel",-67,\n            ANGLEUNIT["degree",0.0174532925199433],\n            ID["EPSG",8832]],\n        PARAMETER["Longitude of origin",140,\n            ANGLEUNIT["degree",0.0174532925199433],\n            ID["EPSG",8833]],\n        PARAMETER["Easting at false origin",300000,\n            LENGTHUNIT["metre",1],\n            ID["EPSG",8826]],\n        PARAMETER["Northing at false origin",200000,\n            LENGTHUNIT["metre",1],\n            ID["EPSG",8827]]],\n    CS[Cartesian,2],\n        AXIS["easting (X)",north,\n            MERIDIAN[-130,\n                ANGLEUNIT["degree",0.0174532925199433]],\n            ORDER[1],\n            LENGTHUNIT["metre",1]],\n        AXIS["northing (Y)",north,\n            MERIDIAN[140,\n                ANGLEUNIT["degree",0.0174532925199433]],\n            ORDER[2],\n            LENGTHUNIT["metre",1]],\n    USAGE[\n        SCOPE["Engineering survey, topographic mapping."],\n        AREA["Antarctica - Adelie Land - Petrels island."],\n        BBOX[-66.78,139.44,-66.1,141.5]],\n    ID["EPSG",2985]]'



def _wkt(hemisphere=-1, version=2, unit=1.0):
    latitude=67*hemisphere
    if version==1:
        base='GEOGCS["WGS84",DATUM["WGS1984",SPHEROID["WGS84",6378137,298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]'
        return (f'PROJCS["Explicit polar C",{base},PROJECTION["Polar_Stereographic_(variant_C)"],'
                f'PARAMETER["Latitude of standard parallel",{latitude}],PARAMETER["Longitude of origin",140],'
                f'PARAMETER["Easting at false origin",{300000/unit}],PARAMETER["Northing at false origin",{200000/unit}],'
                f'UNIT["coordinate unit",{unit}]]')
    base='BASEGEOGCRS["WGS84",DATUM["WGS1984",ELLIPSOID["WGS84",6378137,298.257223563]],PRIMEM["Greenwich",0]]'
    return (f'PROJCRS["Explicit polar C",{base},CONVERSION["C",METHOD["Polar Stereographic (variant C)",ID["EPSG",9830]],'
            f'PARAMETER["Latitude of standard parallel",{latitude},ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8832]],'
            'PARAMETER["Longitude of origin",140,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8833]],'
            f'PARAMETER["Easting at false origin",{300000/unit},LENGTHUNIT["coordinate unit",{unit}],ID["EPSG",8826]],'
            f'PARAMETER["Northing at false origin",{200000/unit},LENGTHUNIT["coordinate unit",{unit}],ID["EPSG",8827]]],'
            f'LENGTHUNIT["coordinate unit",{unit}]]')


@pytest.mark.parametrize('wkt',[PETRELS_WKT1,PETRELS_WKT2])
def test_real_world_wkt_and_primary_iogp_coordinate_example(wkt):
    projection=crs.from_wkt(wkt)
    longitude=140+4/60+17.04/3600
    latitude=-(66+36/60+18.82/3600)
    assert projection.polar_false_origin is True
    assert projection.code=='EPSG:2985'
    assert projection.datum=='Petrels 1972'
    assert 'no shift applied' in projection.datum_note
    np.testing.assert_allclose(projection.from_lonlat(longitude,latitude),[303169.522,244055.721],atol=.001,rtol=0)
    # Invert independent published coordinates, not only our own forward output.
    np.testing.assert_allclose(projection.to_lonlat(303169.522,244055.721),[longitude,latitude],atol=1e-8,rtol=0)
    np.testing.assert_allclose(projection.from_lonlat(140,-67),[300000,200000],atol=1e-8,rtol=0)


@pytest.mark.parametrize('hemisphere',[-1,1])
@pytest.mark.parametrize('version',[1,2])
@pytest.mark.parametrize('unit',[1.0,.3048,1200/3937])
def test_false_origin_not_pole_and_unit_offsets(hemisphere,version,unit):
    projection=crs.from_wkt(_wkt(hemisphere,version,unit))
    np.testing.assert_allclose(projection.from_lonlat(140,67*hemisphere),np.array([300000,200000])/unit,atol=1e-8,rtol=0)
    expected_shift=hemisphere*crs.WGS84_A*math.cos(math.radians(67))/math.sqrt(1-crs.WGS84_F*(2-crs.WGS84_F)*math.sin(math.radians(67))**2)
    pole=projection.from_lonlat(140,90*hemisphere)
    np.testing.assert_allclose(pole,np.array([300000,200000+expected_shift])/unit,atol=1e-8,rtol=0)
    np.testing.assert_allclose(projection.to_lonlat(*pole),[140,90*hemisphere],atol=1e-10,rtol=0)
    lon=np.array([-179.999,20,130,150,179.999])
    lat=np.array([60,65,70,80,89.999])*hemisphere
    np.testing.assert_allclose(projection.to_lonlat(*projection.from_lonlat(lon,lat)),[lon,lat],atol=1e-10,rtol=0)
    assert np.isnan(projection.from_lonlat(140,-90*hemisphere)[0])
    assert np.isnan(projection.from_lonlat(140,91)[0])


def test_radian_angles_and_independent_parameter_length_units():
    wkt=_wkt().replace('PARAMETER["Latitude of standard parallel",-67,ANGLEUNIT["degree",0.0174532925199433]',
                       f'PARAMETER["Latitude of standard parallel",{math.radians(-67):.17g},ANGLEUNIT["radian",1]')
    wkt=wkt.replace('PARAMETER["Longitude of origin",140,ANGLEUNIT["degree",0.0174532925199433]',
                    f'PARAMETER["Longitude of origin",{math.radians(140):.17g},ANGLEUNIT["radian",1]')
    wkt=wkt.replace('PARAMETER["Easting at false origin",300000.0,LENGTHUNIT["coordinate unit",1.0]',
                    'PARAMETER["Easting at false origin",984251.968503937,LENGTHUNIT["foot",0.3048]')
    projection=crs.from_wkt(wkt)
    np.testing.assert_allclose(projection.from_lonlat(140,-67),[300000,200000],atol=1e-8,rtol=0)


@pytest.mark.parametrize('old,new',[
    ('ID["EPSG",9830]','ID["EPSG",9829]'),
    ('Polar Stereographic (variant C)','Polar Stereographic (variant B)'),
    ('Polar Stereographic (variant C)','Transverse Mercator'),
    ('ID["EPSG",8832]','ID["EPSG",8821]'),
    ('ID["EPSG",8827]','ID["ESRI",8827]'),
    ('ID["EPSG",9830]','ID["EPSG",9830],ID["EPSG",9829]'),
    ('ID["EPSG",8833]','ID["EPSG",8833],ID["EPSG",8832]'),
    ('PARAMETER["Longitude of origin",140,ANGLEUNIT["degree",0.0174532925199433]',
     'PARAMETER["Longitude of origin",140,LENGTHUNIT["metre",1]'),
    ('PARAMETER["Northing at false origin",200000.0,LENGTHUNIT["coordinate unit",1.0]',
     'PARAMETER["Northing at false origin",200000.0,ANGLEUNIT["degree",0.0174532925199433]'),
    ('LENGTHUNIT["coordinate unit",1.0]','LENGTHUNIT["coordinate unit",0]'),
    ('PARAMETER["Latitude of standard parallel",-67','PARAMETER["Latitude of standard parallel",0'),
    ('PARAMETER["Latitude of standard parallel",-67','PARAMETER["Latitude of standard parallel",-90'),
    ('PARAMETER["Latitude of standard parallel",-67','PARAMETER["Latitude of standard parallel",-91'),
])
def test_method_authority_dimension_and_latitude_conflicts_refused(old,new):
    wkt=_wkt()
    assert old in wkt
    with pytest.raises(crs.CRSError):
        crs.from_wkt(wkt.replace(old,new))


@pytest.mark.parametrize('parameter',['Scale factor at natural origin','scale_factor','Latitude of natural origin',
                                     'Latitude of false origin','standard_parallel_1','rotation_angle','False easting','False northing'])
def test_extra_or_variant_ab_parameters_are_not_silently_ignored(parameter):
    with pytest.raises(crs.CRSError):
        crs.from_wkt(_wkt().replace('PARAMETER["Longitude of origin"',f'PARAMETER["{parameter}",1],PARAMETER["Longitude of origin"'))


@pytest.mark.parametrize('parameter',['Latitude of standard parallel','Longitude of origin','Easting at false origin','Northing at false origin'])
def test_all_four_parameters_required_without_default_guess(parameter):
    import re
    wkt=re.sub(r'PARAMETER\["'+parameter+r'".*?ID\["EPSG",\d+\]\],?', '',_wkt())
    with pytest.raises(crs.CRSError):
        crs.from_wkt(wkt)


@pytest.mark.parametrize('authority',[3413,3031,3395,2154,32633,4326])
def test_known_outer_authority_does_not_erase_variant_c_definition(authority):
    wkt=_wkt()[:-1]+f',ID["EPSG",{authority}]]'
    with pytest.raises(crs.CRSError,match='inconsistent'):
        crs.from_wkt(wkt)


def test_unknown_datum_needs_explicit_valid_ellipsoid():
    good=_wkt().replace('WGS84','Unknown').replace('WGS1984','Unknown')
    assert crs.from_wkt(good).datum_shift=='unknown'
    with pytest.raises(crs.CRSError):
        crs.from_wkt(good.replace('ELLIPSOID["Unknown",6378137,298.257223563]',''))
    with pytest.raises(crs.CRSError,match='invalid explicit'):
        crs.from_wkt(_wkt().replace('298.257223563','-298.257223563'))


def test_incompatible_axes_and_duplicate_parameter_units_refused():
    wkt=_wkt()[:-1]+',AXIS["x",north,LENGTHUNIT["metre",1]],AXIS["y",north,LENGTHUNIT["foot",0.3048]]]'
    with pytest.raises(crs.CRSError,match='coordinate units'):
        crs.from_wkt(wkt)
    wkt=_wkt().replace('LENGTHUNIT["coordinate unit",1.0],ID["EPSG",8826]',
                       'LENGTHUNIT["coordinate unit",1.0],LENGTHUNIT["foot",0.3048],ID["EPSG",8826]')
    with pytest.raises(crs.CRSError,match='multiple'):
        crs.from_wkt(wkt)


def test_variant_c_real_shapefile_and_wkt_named_geojson_imports():
    projection=crs.from_wkt(PETRELS_WKT1)
    # Rectangle inside the declared EPSG2985 Petrels area, preserving its datum.
    box=np.array([[139.8,-66.5],[140.4,-66.5],[140.4,-66.3],[139.8,-66.3],[139.8,-66.5]])
    x,y=projection.from_lonlat(*box.T)
    ring=np.column_stack([x,y]).tolist()
    payloads=[(_geojson(ring,{'type':'name','properties':{'name':PETRELS_WKT2}}),'petrels.geojson'),
              (zipped({'map.shp':shapefile([_polygon_record(1,[ring])]),'map.prj':PETRELS_WKT1}),'petrels.zip')]
    for data,name in payloads:
        source=read_source(data,name)
        assert source['crs']['reprojected'] and source['crs']['kind']==crs.POLAR_STEREOGRAPHIC
        assert 'no shift applied' in source['crs']['note']
    with pytest.raises(crs.CRSError):
        crs.from_epsg(2985)  # No named-code registry expansion in this change.


@pytest.mark.parametrize('hemisphere',[-1,1])
def test_variant_c_polar_raster_pole_location_and_gradient_sampling(hemisphere):
    projection=crs.from_wkt(_wkt(hemisphere))
    pole_x,pole_y=map(float,projection.from_lonlat(140,90*hemisphere))
    pixel=50000.0
    origin_x,origin_y=pole_x-1000000,pole_y+1000000
    values=np.tile((origin_x+(np.arange(40)+.5)*pixel)/1000,(40,1))
    grid,extent,size,_=crs.reproject_raster(values,np.ones_like(values,dtype=bool),
        (pixel,0,origin_x,0,-pixel,origin_y),projection)
    assert extent[0]==-180 and extent[2]==180
    assert extent[3]==90 if hemisphere>0 else extent[1]==-90
    rr,cc=np.mgrid[:grid.shape[0],:grid.shape[1]]
    x,y=projection.from_lonlat(extent[0]+(cc+.5)*size[0],extent[3]-(rr+.5)*size[1])
    interior=(np.abs(x-pole_x)<900000)&(np.abs(y-pole_y)<900000)
    assert interior.sum()>800
    np.testing.assert_allclose(grid[interior],x[interior]/1000,atol=1e-8,rtol=0)


@pytest.mark.parametrize('bad',[
    PETRELS_WKT2.replace('LENGTHUNIT["metre",1]]','ANGLEUNIT["degree",0.0174532925199433]]',1),
    PETRELS_WKT2.replace('LENGTHUNIT["metre",1]]','LENGTHUNIT["metre",0]]',1),
    PETRELS_WKT2.replace('CS[Cartesian,2]','CS[Cartesian,3]'),
    PETRELS_WKT2.replace('CS[Cartesian,2]','CS[ellipsoidal,2]'),
])
def test_variant_c_bad_ellipsoid_units_or_coordinate_dimension_refused(bad):
    with pytest.raises(crs.CRSError):
        crs.from_wkt(bad)


def test_shifted_pole_stable_with_large_false_origin_and_foot_coordinates():
    projection=replace(crs.from_wkt(_wkt(1,unit=.3048)),false_northing=1e10+.1)
    pole=projection.from_lonlat(140,90)
    np.testing.assert_allclose(projection.to_lonlat(*pole),[140,90],atol=1e-10,rtol=0)


def test_variant_c_real_inspect_api_keeps_datum_warning_and_preview(tmp_path):
    from studio_routes.actions import dispatch_action_route
    projection=crs.from_wkt(PETRELS_WKT2)
    box=np.array([[139.8,-66.5],[140.4,-66.5],[140.4,-66.3],[139.8,-66.3],[139.8,-66.5]])
    x,y=projection.from_lonlat(*box.T)
    raw=_geojson(np.column_stack([x,y]).tolist(),{'type':'name','properties':{'name':PETRELS_WKT2}})
    response=dispatch_action_route('/api/import-workshop/inspect',body={
        'filename':'petrels.geojson','data_url':'data:application/geo+json;base64,'+base64.b64encode(raw).decode(),
    },context={'worlds_root':lambda:str(tmp_path)})
    assert response.status==200
    assert response.body['preview_data_url'].startswith('data:image/')
    assert response.body['source']['crs']['reprojected'] is True
    assert 'no shift applied' in response.body['source']['crs']['note']
    detail=next(row['detail'] for row in response.body['report']['transformed'] if row['what']=='Coordinate system')
    assert 'Petrels 1972' in detail and 'longitude/latitude' in detail and 'no shift applied' in detail
