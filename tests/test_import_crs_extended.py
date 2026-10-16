"""Added projection fixtures from primary PROJ, IOGP and IGN references.

https://proj.org/en/stable/operations/projections/merc.html (scaling example)
https://www.iogp.org/wp-content/uploads/2019/09/373-07-02.pdf pp19-20 (Texas)
https://geodesie.ign.fr/que-sont-les-projections-lambert-93-et-coniques-conformes-9-zones
No fixture requires PROJ/pyproj at runtime. The projection fixtures are on
each datum's own longitude/latitude (datum=False); the shift onto WGS 84 is
tests/test_import_crs_datums.py.
"""
from dataclasses import replace
import numpy as np
import pytest
from world import crs
from world.import_workshop import read_source
from test_import_crs import GDAL_LAMBERT_93, WORLD_MERCATOR, _keys, _geotiff, _geojson
from test_terrain_imports import shapefile, zipped, _polygon_record


def test_primary_proj_ellipsoidal_mercator_example():
    # PROJ's default ellipsoid is GRS80: +proj=merc +k_0=2.
    projection = replace(crs.from_epsg(3395), k0=2, f=crs.GRS80_F)
    x, y = projection.from_lonlat(56.35, 12.32)
    assert float(x) == pytest.approx(12545706.61, abs=.005)
    assert float(y) == pytest.approx(2746073.80, abs=.005)
    np.testing.assert_allclose(projection.to_lonlat(x, y), [56.35, 12.32], atol=1e-10)
    assert abs(float(crs.from_epsg(3395).from_lonlat(0, 60)[1]) - float(crs.from_epsg(3857).from_lonlat(0, 60)[1])) > 30000


def test_primary_iogp_lcc_texas_fixture_in_us_survey_feet():
    foot = 1200 / 3937
    projection = crs.CRS(name='NAD27 / Texas South Central', kind=crs.LAMBERT_CONFORMAL_CONIC,
                         a=6378206.4, f=1/294.97870, datum='NAD27', datum_shift='large',
                         lat0=27+50/60, lon0=-99, lat1=28+23/60, lat2=30+17/60,
                         false_easting=2000000*foot, unit=foot, unit_name='US survey foot')
    x, y = projection.from_lonlat(-96, 28.5, datum=False)
    assert float(x) == pytest.approx(2963503.91, abs=.01)
    assert float(y) == pytest.approx(254759.80, abs=.01)
    np.testing.assert_allclose(projection.to_lonlat(x, y, datum=False), [-96, 28.5], atol=1e-10)
    # IOGP's rounded inverse flattening is still Clarke 1866.
    assert 'NAD27 → WGS 84 (EPSG:1173' in projection.datum_note


def test_lambert93_ign_origin_and_wkt_without_authority():
    projection = crs.from_epsg(2154)
    # IGN gives false origin 3°E,46°30'N,700000m,6600000m.
    np.testing.assert_allclose(projection.from_lonlat(3,46.5), [700000,6600000], atol=1e-8)
    wkt = GDAL_LAMBERT_93.rsplit(',AUTHORITY["EPSG","2154"]',1)[0] + ']'
    parsed = crs.from_wkt(wkt)
    assert parsed.kind == projection.kind
    lon,lat = np.meshgrid(np.linspace(-5,9,17), np.linspace(41,51,19))
    np.testing.assert_allclose(parsed.from_lonlat(lon,lat), projection.from_lonlat(lon,lat), atol=1e-7)
    x,y=projection.from_lonlat(lon,lat)
    np.testing.assert_allclose(projection.to_lonlat(x,y), [lon,lat], atol=1e-10)
    assert 'not applied' in projection.datum_note


@pytest.mark.parametrize('code',[3395,2154])
def test_explicit_metadata_in_all_formats_and_real_imports(code):
    projection=crs.from_epsg(code)
    lon,lat = (3,46.5) if code == 2154 else (10,45)
    coordinates = np.array([[lon,lat],[lon+.1,lat],[lon+.1,lat+.1],[lon,lat+.1],[lon,lat]])
    x,y=projection.from_lonlat(coordinates[:,0],coordinates[:,1]); ring=np.column_stack([x,y]).tolist()
    member={'type':'name','properties':{'name':f'urn:ogc:def:crs:EPSG::{code}'}}
    document={'type':'FeatureCollection','crs':member,'features':[]}
    assert crs.from_geojson(document).code == projection.code
    assert crs.from_geokeys({34735:_keys((1024,1),(3072,code))}).code == projection.code
    source=read_source(_geojson(ring,member),'projected.geojson')
    assert source['crs']['reprojected']
    wkt=GDAL_LAMBERT_93 if code==2154 else WORLD_MERCATOR
    source=read_source(zipped({'map.shp':shapefile([_polygon_record(1,[ring])]),'map.prj':wkt}),'map.zip')
    assert source['crs']['reprojected']
    values=np.arange(400,dtype=np.float32).reshape(20,20)
    payload=_geotiff(values,100.0,(float(x[0]),float(y[0])+2000),_keys((1024,1),(3072,code)))
    source=read_source(payload,'projected.tif')
    assert source['geotiff']['degrees'] is True
    assert source['crs']['reprojected'] and 'refused' not in source['crs']


@pytest.mark.parametrize('code',[3395,2154])
def test_added_projection_domains_and_roundtrip(code):
    projection=crs.from_epsg(code)
    assert np.isnan(projection.from_lonlat(1,90)[0])
    assert np.isnan(projection.from_lonlat(1,91)[1])
    assert np.isnan(projection.to_lonlat(np.inf,0)[0])
    assert np.isnan(projection.from_lonlat(np.inf,30)[0])
    lon=np.array([-179,-50,0,20,179]);lat=np.array([-70,-30,0,50,85])
    np.testing.assert_allclose(projection.to_lonlat(*projection.from_lonlat(lon,lat)),[lon,lat],atol=1e-9)


def test_southern_lcc_and_invalid_parallels():
    projection=replace(crs.from_epsg(2154),lat0=-46.5,lat1=-49,lat2=-44)
    np.testing.assert_allclose(projection.to_lonlat(*projection.from_lonlat([1,4],[-40,-50])), [[1,4],[-40,-50]], atol=1e-10)
    with pytest.raises(crs.CRSError, match='opposite'):
        replace(projection,lat1=30,lat2=-30).from_lonlat(3,45)


def _user_tags(parameters, transform):
    directory=[1,1,0,6+len(parameters),1024,0,1,1,3072,0,1,32767,2048,0,1,4326,
               3075,0,1,transform,3076,0,1,9001,2054,0,1,9102]
    doubles=[]
    for key,value in parameters.items():
        directory.extend([key,34736,1,len(doubles)]);doubles.append(float(value))
    return {34735:directory,34736:doubles}


def test_user_defined_geotiff_mercator_and_lcc():
    merc=crs.from_geokeys(_user_tags({3080:0,3092:1,3082:0,3083:0},7))
    np.testing.assert_allclose(merc.from_lonlat([2,10],[30,50]), crs.from_epsg(3395).from_lonlat([2,10],[30,50]), atol=1e-8)
    params={3084:3,3085:46.5,3078:49,3079:44,3086:700000,3087:6600000}
    lcc=crs.from_geokeys(_user_tags(params,8))
    expected=replace(crs.from_epsg(2154),f=crs.WGS84_F)
    np.testing.assert_allclose(lcc.from_lonlat([2,5],[43,49]), expected.from_lonlat([2,5],[43,49]), atol=1e-8)
    del params[3079]
    with pytest.raises(crs.CRSError,match='3079'):
        crs.from_geokeys(_user_tags(params,8))


def test_lcc_wkt2_parameter_units():
    angle=lambda name,value: f'PARAMETER["{name}",{np.radians(value):.17g},ANGLEUNIT["radian",1]]'
    length=lambda name,value: f'PARAMETER["{name}",{value/0.3048:.17g},LENGTHUNIT["foot",0.3048]]'
    base='BASEGEOGCRS["WGS 84",DATUM["WGS_1984",ELLIPSOID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0]]'
    params=[angle('Latitude of false origin',46.5),angle('Longitude of false origin',3),
            angle('Latitude of 1st standard parallel',49),angle('Latitude of 2nd standard parallel',44),
            length('Easting at false origin',700000),length('Northing at false origin',6600000)]
    wkt=f'PROJCRS["Explicit LCC",{base},CONVERSION["LCC",METHOD["Lambert Conic Conformal (2SP)",ID["EPSG",9802]],{",".join(params)}],LENGTHUNIT["foot",0.3048]]'
    projection=crs.from_wkt(wkt)
    np.testing.assert_allclose(projection.from_lonlat(3,46.5),np.array([700000,6600000])/0.3048,atol=1e-7)
    assert projection.unit == .3048


@pytest.mark.parametrize("parameters", [
    {3080:0,3078:30}, {3080:0,3079:30}, {3080:0,3081:30},
])
def test_mercator_geotiff_refuses_unimplemented_standard_parallel_or_origin(parameters):
    with pytest.raises(crs.CRSError, match='standard-parallel|origin'):
        crs.from_geokeys(_user_tags(parameters,7))


@pytest.mark.parametrize("wkt", [
    WORLD_MERCATOR.replace('PARAMETER["scale_factor",1]', 'PARAMETER["standard_parallel_1",30]'),
    WORLD_MERCATOR.replace('PARAMETER["scale_factor",1]', 'PARAMETER["scale_factor",1],PARAMETER["latitude_of_origin",30]'),
    WORLD_MERCATOR.replace('PROJECTION["Mercator_1SP"]', 'PROJECTION["Mercator",AUTHORITY["EPSG","9805"]]'),
])
def test_mercator_wkt_refuses_unimplemented_standard_parallel_or_origin(wkt):
    with pytest.raises(crs.CRSError, match='standard-parallel|origin'):
        crs.from_wkt(wkt)


@pytest.mark.parametrize("method_code", [9801,9803,1051,9826])
def test_named_lcc2sp_cannot_override_explicit_unsupported_method(method_code):
    # An ordinary name must not erase Belgian/Michigan/1SP/west-oriented math.
    wkt=GDAL_LAMBERT_93.rsplit(',AUTHORITY["EPSG","2154"]',1)[0]+']'
    wkt=wkt.replace('PROJECTION["Lambert_Conformal_Conic_2SP"]',
                    f'PROJECTION["Lambert_Conformal_Conic_2SP",AUTHORITY["EPSG","{method_code}"]]')
    with pytest.raises(crs.CRSError,match='EPSG:9802'):
        crs.from_wkt(wkt)


@pytest.mark.parametrize("parameter", ['scale_factor','Scale factor at natural origin','Ellipsoid scaling factor'])
def test_lcc2sp_refuses_additional_unimplemented_scale_parameter(parameter):
    wkt=GDAL_LAMBERT_93.rsplit(',AUTHORITY["EPSG","2154"]',1)[0]+']'
    wkt=wkt.replace('PARAMETER["standard_parallel_1",49]',
                    f'PARAMETER["standard_parallel_1",49],PARAMETER["{parameter}",1.2]')
    with pytest.raises(crs.CRSError,match='scale parameters'):
        crs.from_wkt(wkt)


@pytest.mark.parametrize("scale_key",[3092,3093])
def test_geotiff_lcc2sp_refuses_unimplemented_scale_parameters(scale_key):
    params={3084:3,3085:46.5,3078:49,3079:44,3086:700000,3087:6600000,scale_key:1.2}
    with pytest.raises(crs.CRSError,match='scale parameters'):
        crs.from_geokeys(_user_tags(params,8))
