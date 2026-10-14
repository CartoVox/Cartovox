"""Explicit EPSG9809 imports; primary IOGP GN7-2 Dec2024 pp79-81.

Independent finite PROJ sterea oracle is recorded in the evidence directory.
Named EPSG28992 and GeoTIFF encodings deliberately remain unsupported.
"""
import base64
import math
import re

import numpy as np
import pytest

from world import crs
from world.import_workshop import read_source
from test_import_crs import _geojson, _keys
from test_terrain_imports import shapefile, zipped, _polygon_record
from test_import_crs_polar_c_keys import geotiff, tags


def wkt(version=2, lat0=52.1561605555556, lon0=5.38763888888889, unit=1,
        a=6377397.155, f=1/299.1528128, datum='Amersfoort', easting=155000, northing=463000):
    inverse = 0 if f == 0 else 1/f
    if version == 1:
        return (f'PROJCS["Explicit double stereographic",GEOGCS["{datum}",DATUM["{datum}",'
                f'SPHEROID["explicit",{a},{inverse}]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],'
                f'PROJECTION["Oblique_Stereographic"],PARAMETER["latitude_of_origin",{lat0}],'
                f'PARAMETER["central_meridian",{lon0}],PARAMETER["scale_factor",0.9999079],'
                f'PARAMETER["false_easting",{easting/unit}],PARAMETER["false_northing",{northing/unit}],UNIT["coordinate unit",{unit}]]')
    return (f'PROJCRS["Explicit double stereographic",BASEGEOGCRS["{datum}",DATUM["{datum}",'
            f'ELLIPSOID["explicit",{a},{inverse}]],PRIMEM["Greenwich",0]],'
            'CONVERSION["explicit",METHOD["Oblique Stereographic",ID["EPSG",9809]],'
            f'PARAMETER["Latitude of natural origin",{lat0},ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8801]],'
            f'PARAMETER["Longitude of natural origin",{lon0},ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],'
            'PARAMETER["Scale factor at natural origin",0.9999079,SCALEUNIT["unity",1],ID["EPSG",8805]],'
            f'PARAMETER["False easting",{easting/unit},LENGTHUNIT["coordinate unit",{unit}],ID["EPSG",8806]],'
            f'PARAMETER["False northing",{northing/unit},LENGTHUNIT["coordinate unit",{unit}],ID["EPSG",8807]]],'
            f'CS[Cartesian,2],AXIS["easting",east,ORDER[1]],AXIS["northing",north,ORDER[2]],LENGTHUNIT["coordinate unit",{unit}]]')


@pytest.mark.parametrize('version',[1,2])
def test_primary_iogp_rd_new_example_on_explicit_donor_ellipsoid(version):
    projection = crs.from_wkt(wkt(version))
    assert projection.kind == crs.OBLIQUE_STEREOGRAPHIC
    assert projection.code == '' and projection.datum == 'Amersfoort'
    assert projection.datum_shift == 'unknown' and 'no shift applied' in projection.datum_note
    np.testing.assert_allclose(projection.from_lonlat(6,53),[196105.283,557057.739],atol=.001,rtol=0)
    np.testing.assert_allclose(projection.to_lonlat(196105.283,557057.739),[6,53],atol=4e-9,rtol=0)
    np.testing.assert_allclose(projection.from_lonlat(projection.lon0,projection.lat0),[155000,463000],atol=1e-8,rtol=0)
    np.testing.assert_allclose(projection.to_lonlat(155000,463000),[projection.lon0,projection.lat0],atol=1e-13,rtol=0)


@pytest.mark.parametrize('version',[1,2])
@pytest.mark.parametrize('unit',[1,.3048,1200/3937])
@pytest.mark.parametrize('lat0',[-52.1561605555556,0,52.1561605555556])
def test_finite_roundtrip_origins_units_broadcast_and_spherical_limit(version,unit,lat0):
    p = crs.from_wkt(wkt(version,lat0=lat0,unit=unit))
    lo,la=np.meshgrid(np.linspace(-50,60,11),np.linspace(-70,70,13))
    np.testing.assert_allclose(p.to_lonlat(*p.from_lonlat(lo,la)),[lo,la],atol=1e-10,rtol=0)
    assert p.from_lonlat(np.array([5,6]),53)[0].shape == (2,)
    sphere = crs.from_wkt(wkt(version,lat0=lat0,unit=unit,a=6371000,f=0))
    np.testing.assert_allclose(sphere.to_lonlat(*sphere.from_lonlat(lo,la)),[lo,la],atol=1e-10,rtol=0)


@pytest.mark.parametrize('old,new',[
    ('Oblique Stereographic','Stereographic'),('ID["EPSG",9809]','ID["EPSG",9810]'),
    ('ID["EPSG",9809]','ID["EPSG",9809],ID["EPSG",9810]'),
    ('ID["EPSG",9809]','ID["EPSG",9809.4]'),
    ('ID["EPSG",8801]','ID["EPSG",8821]'),('ID["EPSG",8807]','ID["ESRI",8807]'),
    ('ANGLEUNIT["degree",0.0174532925199433]','LENGTHUNIT["metre",1]'),
    ('SCALEUNIT["unity",1]','ANGLEUNIT["degree",0.0174532925199433]'),
    ('LENGTHUNIT["coordinate unit",1]','LENGTHUNIT["coordinate unit",0]'),
    ('LENGTHUNIT["coordinate unit",1]','LENGTHUNIT["coordinate unit",1],LENGTHUNIT["foot",.3048]'),
    ('LENGTHUNIT["coordinate unit",1]','LENGTHUNIT["coordinate unit",1,ID["EPSG",9002]]'),
    ('ANGLEUNIT["degree",0.0174532925199433]','ANGLEUNIT["degree",0.0174532925199433,ID["EPSG",9101]]'),
    ('CS[Cartesian,2]','CS[Cartesian,3]'),('CS[Cartesian,2]','CS[ellipsoidal,2]'),
    ('AXIS["easting",east','AXIS["easting",north'),('ORDER[1]','ORDER[2]'),
    ('ORDER[1]','ORDER[1],MERIDIAN[12,ANGLEUNIT["degree",0.0174532925199433]]'),
    ('PRIMEM["Greenwich",0]','PRIMEM["Paris",2.33722917]'),
    ('PRIMEM["Greenwich",0]','PRIMEM["Greenwich",0,ID["EPSG",8903]]'),
    ('6377397.155','-6377397.155'),('299.1528128','-299.1528128'),
    ('ELLIPSOID["explicit",6377397.155,299.1528128]','ELLIPSOID["explicit",6377397.155,299.1528128,ID["EPSG",7030]]'),
    ('DATUM["Amersfoort"','DATUM["WGS1984"'),
    ('BASEGEOGCRS["Amersfoort",','BASEGEOGCRS["Amersfoort",ID["EPSG",4326],'),
])
def test_ambiguities_are_refused(old,new):
    text=wkt()
    assert old in text
    with pytest.raises(crs.CRSError):
        crs.from_wkt(text.replace(old,new))


@pytest.mark.parametrize('parameter',['Latitude of natural origin','Longitude of natural origin','Scale factor at natural origin','False easting','False northing'])
def test_each_parameter_required_and_duplicate_refused(parameter):
    text=wkt()
    matched=re.search(r'PARAMETER\["'+parameter+r'".*?ID\["EPSG",\d+\]\]',text).group()
    for changed in [text.replace(matched+',','').replace(','+matched,''),text.replace(matched,matched+','+matched)]:
        with pytest.raises(crs.CRSError):
            crs.from_wkt(changed)


@pytest.mark.parametrize('extra',['rotation_angle','standard_parallel_1','Latitude of false origin','Easting at false origin'])
def test_no_extra_parameter_is_discarded(extra):
    with pytest.raises(crs.CRSError):
        crs.from_wkt(wkt().replace('METHOD[',f'PARAMETER["{extra}",1],METHOD['))


@pytest.mark.parametrize('code',[28992,3413,4326,3857,9999])
def test_outer_authority_and_unimplemented_geotiff_remain_refused(code):
    with pytest.raises(crs.CRSError):
        crs.from_wkt(wkt()[:-1]+f',ID["EPSG",{code}]]')
    if code==28992:
        with pytest.raises(crs.CRSError):
            crs.from_epsg(code)
        with pytest.raises(crs.CRSError):
            crs.from_geokeys({34735:_keys((1024,1),(3072,code))})


def test_bound_compound_missing_units_domain_and_antipode_refused():
    for text in [f'BOUNDCRS[SOURCECRS[{wkt()}]]',f'COMPOUNDCRS["compound",{wkt()}]',
                 wkt().replace('SCALEUNIT["unity",1],',''),wkt(lat0=90),wkt(lat0=-90)]:
        with pytest.raises(crs.CRSError):
            crs.from_wkt(text)
    p=crs.from_wkt(wkt(lat0=0,lon0=0,a=6371000,f=0))
    for lon,lat in [(180,0),(0,90),(0,-90),(0,91),(np.inf,20),(5,np.nan)]:
        assert np.isnan(p.from_lonlat(lon,lat)).all()
    assert np.isnan(p.to_lonlat(np.inf,0)).all()
    assert np.isnan(p.to_lonlat(1e300,1e300)).all()


def test_conformal_longitude_branch_is_refused_and_nearby_interior_roundtrips():
    p=crs.from_wkt(wkt(lat0=40,lon0=0,a=crs.WGS84_A,f=crs.WGS84_F))
    n=crs._oblique(p)[0]
    boundary=180/n
    assert np.isnan(p.from_lonlat(boundary+.00001,20)).all()
    longitude=boundary-.00001
    np.testing.assert_allclose(p.to_lonlat(*p.from_lonlat(longitude,20)),[longitude,20],atol=1e-10,rtol=0)


@pytest.mark.parametrize('method',[16,9809])
def test_oblique_geotiff_remains_truthful_unsupported_raster_fallback(method):
    keys={1024:1,3072:32767,2048:4326,3075:method,3076:9001,
          3080:5.0,3081:52.0,3092:1.0,3082:155000.0,3083:463000.0}
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(tags(keys))
    source=read_source(geotiff(np.arange(400).reshape(20,20),keys,(100,0,155000,0,-100,463000)),'unsupported-oblique.tif')
    assert source['crs']['refused']
    assert source['geotiff']['degrees'] is False
    assert 'reproject' in source['crs']['refused']


def test_parameter_radians_independent_feet_and_explicit_wgs84():
    text=wkt(a=crs.WGS84_A,f=crs.WGS84_F,datum='WGS1984')
    text=text.replace('52.1561605555556,ANGLEUNIT["degree",0.0174532925199433]',f'{math.radians(52.1561605555556)},ANGLEUNIT["radian",1]')
    text=text.replace('155000.0,LENGTHUNIT["coordinate unit",1]',f'{155000/.3048},LENGTHUNIT["foot",.3048]')
    p=crs.from_wkt(text)
    np.testing.assert_allclose(p.from_lonlat(p.lon0,p.lat0),[155000,463000],atol=1e-8,rtol=0)
    assert p.datum_note == ''


def test_flattened_explicit_ellipsoid_inverse_converges_instead_of_returning_first_approximation():
    # The former fixed12 inverse returned 52.98189068 degrees for this point.
    # A donor with f=.5 is explicit and accepted, so it must converge or refuse.
    p=crs.from_wkt(wkt(f=.5))
    lon=np.array([p.lon0,6,4.5,7]);lat=np.array([p.lat0,53,50.5,54])
    np.testing.assert_allclose(p.to_lonlat(*p.from_lonlat(lon,lat)),[lon,lat],atol=1e-10,rtol=0)
    # These independently captured PROJ9.8.1 sterea forward coordinates use
    # +a=6377397.155 +rf=2 and the fixture's natural origin/scale/offsets.
    np.testing.assert_allclose(p.to_lonlat(211790.650832951738,524623.791250681155),[6,53],atol=1e-10,rtol=0)


@pytest.mark.parametrize('version',[1,2])
@pytest.mark.parametrize('base_name',['WGS 84','NAD83','ETRS89'])
def test_base_display_name_cannot_erase_explicit_unknown_donor_datum_warning(version,base_name):
    text=wkt(version)
    keyword='GEOGCS' if version==1 else 'BASEGEOGCRS'
    p=crs.from_wkt(text.replace(f'{keyword}["Amersfoort",',f'{keyword}["{base_name}",'))
    assert p.datum=='Amersfoort' and p.datum_shift=='unknown'
    assert 'Amersfoort' in p.datum_note and 'no shift applied' in p.datum_note


def test_actual_geojson_shapefile_inspect_and_datum_warning(tmp_path):
    from studio_routes.actions import dispatch_action_route
    p=crs.from_wkt(wkt())
    box=np.array([[5.8,52.8],[6.1,52.8],[6.1,53.1],[5.8,53.1],[5.8,52.8]])
    ring=np.column_stack(p.from_lonlat(*box.T)).tolist()
    raw=_geojson(ring,{'type':'name','properties':{'name':wkt()}})
    for payload,name in [(raw,'oblique.geojson'),(zipped({'map.shp':shapefile([_polygon_record(1,[ring])]),'map.prj':wkt(1)}),'oblique.zip')]:
        source=read_source(payload,name)
        assert source['crs']['kind']==crs.OBLIQUE_STEREOGRAPHIC and source['crs']['reprojected']
        assert 'no shift applied' in source['crs']['note']
    response=dispatch_action_route('/api/import-workshop/inspect',body={
        'filename':'oblique.geojson','data_url':'data:application/geo+json;base64,'+base64.b64encode(raw).decode(),
    },context={'worlds_root':lambda:str(tmp_path)})
    assert response.status==200
    assert response.body['preview_data_url'].startswith('data:image/')
    assert response.body['source']['crs']['kind']==crs.OBLIQUE_STEREOGRAPHIC
    assert 'no shift applied' in response.body['source']['crs']['note']
