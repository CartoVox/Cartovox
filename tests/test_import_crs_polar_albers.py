"""Independent PROJ fixtures and real three-format polar/Albers imports.

Fixtures generated on 2026-10-13 with local PROJ 9.8.1, cs2cs -f %.9f
EPSG:4326 EPSG:<polar-code>, EPSG:4269 EPSG:5070 (latitude longitude), and proj for explicit
parameters. PROJ is only the offline oracle; tests/runtime need no pyproj.
Primary definitions: https://proj.org/en/stable/operations/projections/stere.html
https://proj.org/en/stable/operations/projections/aea.html
https://raw.githubusercontent.com/OSGeo/gdal/master/frmts/gtiff/gt_wkt_srs.cpp
"""
from dataclasses import replace
import json
import numpy as np
import pytest
from world import crs, terrain_interchange as ti
from world.import_workshop import inspect, read_source
from test_import_crs import _keys, _geotiff, _geojson, _sampled
from test_import_crs_extended import _user_tags
from test_terrain_imports import shapefile, zipped, _polygon_record


FIXTURES = [
    (3413, -45, 70, 0, -2187927.649279021),
    (3413, 20, 80, 984178.021628520, -458929.748473215),
    (3413, -120, 65, -2656535.253237046, -711816.475769675),
    (3031, 0, -71, 0, 2082760.108542914),
    (3031, 30, -80, 544589.727813092, 943257.077852381),
    (3031, -120, -65, -2388932.766882400, -1379250.976035470),
    (5070, -96, 23, 0, 0),
    (5070, -75, 35, 1885428.390542839, 1535969.285801268),
    (5070, -120, 45, -1869811.891981742, 2683087.865337543),
]


@pytest.mark.parametrize('code,lon,lat,x,y', FIXTURES)
def test_independent_proj_numeric_fixtures(code, lon, lat, x, y):
    projection = crs.from_epsg(code)
    np.testing.assert_allclose(projection.from_lonlat(lon, lat), [x, y], atol=1e-6, rtol=0)
    # Invert oracle coordinates, not only our own forward results.
    np.testing.assert_allclose(projection.to_lonlat(x, y), [lon, lat], atol=1e-10, rtol=0)


def _wkt(code, version=1):
    projection = crs.from_epsg(code)
    albers = code == 5070
    datum = 'North_American_Datum_1983' if albers else 'WGS_1984'
    ellipsoid = f'"ellipsoid",{projection.a},{1/projection.f:.12f}'
    if version == 1:
        base = f'GEOGCS["base",DATUM["{datum}",SPHEROID[{ellipsoid}]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]'
        params = {'latitude_of_center':23,'longitude_of_center':-96,'standard_parallel_1':29.5,'standard_parallel_2':45.5} if albers else {'latitude_of_origin':projection.lat_ts,'central_meridian':projection.lon0}
        params.update(false_easting=0, false_northing=0)
        method = 'Albers_Conic_Equal_Area' if albers else 'Polar_Stereographic'
        parameters = ','.join(f'PARAMETER["{key}",{value}]' for key,value in params.items())
        return f'PROJCS["Explicit projection",{base},PROJECTION["{method}"],{parameters},UNIT["metre",1]]'
    base = f'BASEGEOGCRS["base",DATUM["{datum}",ELLIPSOID[{ellipsoid}]],PRIMEM["Greenwich",0]]'
    params = {'Latitude of false origin':23,'Longitude of false origin':-96,'Latitude of 1st standard parallel':29.5,'Latitude of 2nd standard parallel':45.5} if albers else {'Latitude of standard parallel':projection.lat_ts,'Longitude of origin':projection.lon0}
    parameters = [f'PARAMETER["{key}",{np.radians(value):.17g},ANGLEUNIT["radian",1]]' for key,value in params.items()]
    # Test metre offsets encoded in feet and foot output axes.
    parameters += ['PARAMETER["False easting",1000,LENGTHUNIT["foot",0.3048]]', 'PARAMETER["False northing",2000,LENGTHUNIT["foot",0.3048]]']
    method = 'Albers Equal Area' if albers else 'Polar Stereographic (variant B)'
    method_id = 9822 if albers else 9829
    return f'PROJCRS["Explicit projection",{base},CONVERSION["conversion",METHOD["{method}",ID["EPSG",{method_id}]],{",".join(parameters)}],LENGTHUNIT["foot",0.3048]]'


@pytest.mark.parametrize('code', [3413,3031,5070])
@pytest.mark.parametrize('version', [1,2])
def test_explicit_wkt1_and_wkt2_units_and_parameters(code, version):
    parsed = crs.from_wkt(_wkt(code, version))
    expected = crs.from_epsg(code)
    if version == 2:
        expected = replace(expected, unit=.3048, false_easting=304.8, false_northing=609.6)
    lon, lat = (-75,35) if code == 5070 else (20,80 if code == 3413 else -80)
    np.testing.assert_allclose(parsed.from_lonlat(lon,lat), expected.from_lonlat(lon,lat), atol=1e-6, rtol=0)
    assert parsed.datum_shift == expected.datum_shift


@pytest.mark.parametrize('code', [3413,3031,5070])
def test_geojson_shapefile_and_geotiff_actual_import_and_review(code):
    projection = crs.from_epsg(code)
    lon,lat = (-100,35) if code == 5070 else (-40,75 if code == 3413 else -75)
    box = [[lon,lat],[lon+4,lat],[lon+4,lat+2],[lon,lat+2],[lon,lat]]
    x,y = projection.from_lonlat(*np.array(box).T)
    ring = np.column_stack([x,y]).tolist()
    member = {'type':'name','properties':{'name':f'EPSG:{code}'}}
    projected = _geojson(ring,member)
    plain = _geojson(box)
    assert int((ti.geojson_field(projected) != ti.geojson_field(plain)).sum()) <= 2
    for payload,name in [(projected,'map.geojson'), (zipped({'map.shp':shapefile([_polygon_record(1,[ring])]),'map.prj':_wkt(code)}),'map.zip')]:
        source = read_source(payload,name)
        assert source['crs']['kind'] == projection.kind
        assert source['crs']['reprojected'] is True
        report = inspect(payload,name)['report']
        assert report
        assert ('not applied' in source['crs']['note']) == (code == 5070)
    # Linear easting DEM: verify actual bilinear remap values, not metadata alone.
    pixel = 1000.0
    x0,y0 = map(float, projection.from_lonlat(lon,lat))
    values = np.tile((x0 + (np.arange(50)+.5)*pixel)/1000,(40,1))
    source = read_source(_geotiff(values,pixel,(x0,y0),_keys((1024,1),(3072,code))),'dem.tif')
    assert source['geotiff']['degrees'] and source['crs']['reprojected']
    field,east,north = _sampled(source,projection)
    interior = (east > x0+pixel) & (east < x0+49*pixel) & (north < y0-pixel) & (north > y0-39*pixel)
    assert interior.sum() > 800
    np.testing.assert_allclose(field[interior],east[interior]/1000,atol=.0005,rtol=0)


@pytest.mark.parametrize('code', [3413,3031,5070])
def test_user_geotiff_keys_with_feet_and_false_origins(code):
    expected = replace(crs.from_epsg(code),unit=.3048,false_easting=304.8,false_northing=609.6)
    parameters = {3082:1000,3083:2000}
    if code == 5070:
        parameters.update({3080:-96,3081:23,3078:29.5,3079:45.5})
    else:
        parameters.update({3095:expected.lon0,3081:expected.lat_ts,3092:1})
    tags = _user_tags(parameters,11 if code == 5070 else 15)
    # Directory's geographic base and projected unit.
    tags[34735][15] = 4269 if code == 5070 else 4326
    tags[34735][23] = 9002
    parsed = crs.from_geokeys(tags)
    lon,lat = (-75,35) if code == 5070 else (20,80 if code == 3413 else -80)
    np.testing.assert_allclose(parsed.from_lonlat(lon,lat),expected.from_lonlat(lon,lat),atol=1e-6,rtol=0)


def test_polar_variant_a_scale_and_origin_fixture():
    projection = replace(crs.from_epsg(3031),lat_ts=None,k0=.994,lon0=10,false_easting=2000000,false_northing=3000000)
    expected = [2380651.707375783,4045831.970691811]
    np.testing.assert_allclose(projection.from_lonlat(30,-80), expected, atol=1e-6,rtol=0)
    np.testing.assert_allclose(projection.to_lonlat(*expected),[30,-80],atol=1e-10)
    wkt = _wkt(3031).replace('PARAMETER["latitude_of_origin",-71]', 'PARAMETER["latitude_of_origin",-90],PARAMETER["scale_factor",0.994]')
    parsed = crs.from_wkt(wkt)
    assert parsed.lat0 == -90 and parsed.lat_ts is None and parsed.k0 == .994
    keys = crs.from_geokeys(_user_tags({3081:-90,3095:10,3092:.994,3082:2000000,3083:3000000},15))
    np.testing.assert_allclose(keys.from_lonlat(30,-80),expected,atol=1e-6,rtol=0)


def test_albers_south_and_spherical_equal_parallels_independent_fixtures():
    south = replace(crs.from_epsg(5070),lat0=-20,lon0=135,lat1=-18,lat2=-36)
    sphere = replace(south,a=6371000,f=0,lat0=10,lon0=20,lat1=30,lat2=30)
    for projection,point,expected in [(south,[145,-30],[953099.510630385,-1156542.722700295]),(sphere,[40,45],[1630290.655448643,3973653.015616149])]:
        np.testing.assert_allclose(projection.from_lonlat(*point),expected,atol=1e-6,rtol=0)
        np.testing.assert_allclose(projection.to_lonlat(*expected),point,atol=1e-10)


@pytest.mark.parametrize('code', [3413,3031])
def test_polar_poles_antipodes_nonfinite_and_near_pole(code):
    projection = crs.from_epsg(code)
    pole = projection.lat0
    np.testing.assert_allclose(projection.from_lonlat(123,pole),[0,0],atol=0)
    np.testing.assert_allclose(projection.to_lonlat(0,0),[projection.lon0,pole],atol=0)
    assert np.isnan(projection.from_lonlat(0,-pole)[0])
    assert np.isnan(projection.from_lonlat(0,91)[0])
    assert np.isnan(projection.to_lonlat(np.inf,0)[0])
    points = [20, pole-np.sign(pole)*.001]
    np.testing.assert_allclose(projection.to_lonlat(*projection.from_lonlat(*points)),points,atol=1e-10)


@pytest.mark.parametrize('code', [3413,3031])
def test_polar_raster_interior_pole_retained_and_sampling(code):
    projection = crs.from_epsg(code)
    values = np.ones((40,40))
    grid,extent,_,outside = crs.reproject_raster(values,np.ones_like(values,dtype=bool),(50000,0,-1000000,0,-50000,1000000),projection)
    assert extent[0] == -180 and extent[2] == 180
    assert extent[3] == 90 if code == 3413 else extent[1] == -90
    assert np.nanmax(grid) == 1 and np.isfinite(grid).sum() > 500 and outside > 0


def test_polar_raster_branch_cut_tile_stays_compact():
    projection = crs.from_epsg(3413)
    grid,extent,_,_ = crs.reproject_raster(np.ones((40,40)),np.ones((40,40),dtype=bool),(1000,0,-20000,0,-1000,1100000),projection)
    assert extent[2]-extent[0] < 3
    assert np.isfinite(grid).sum() > 1000


@pytest.mark.parametrize('wkt', [
    _wkt(3413,2).replace('9829','9830'),
    _wkt(3413,2).replace('"Polar Stereographic (variant B)"','"Oblique Stereographic"').replace('9829','9809'),
    _wkt(3413).replace('"latitude_of_origin",70','"latitude_of_origin",0'),
    _wkt(3413).replace('PARAMETER["false_easting",0]','PARAMETER["false_easting",0],PARAMETER["scale_factor",1.2]'),
    _wkt(5070).replace('"Albers_Conic_Equal_Area"','"Albers_Conic_Equal_Area",AUTHORITY["EPSG",9802]'),
    _wkt(5070).replace('"standard_parallel_2",45.5','"standard_parallel_2",-29.5'),
    _wkt(5070).replace('PARAMETER["standard_parallel_2",45.5],',''),
    _wkt(5070).replace('PARAMETER["false_easting",0]','PARAMETER["false_easting",0],PARAMETER["scale_factor",1.2]'),
])
def test_explicit_unsupported_or_invalid_variants_refused(wkt):
    with pytest.raises(crs.CRSError):
        crs.from_wkt(wkt)


@pytest.mark.parametrize('parameters,transform', [
    ({3081:70,3095:-45,3092:1.2},15),
    ({3081:0,3095:-45},15),
    ({3081:70,3095:-45,3078:30},15),
    ({3081:23,3080:-96,3078:29.5,3079:45.5,3092:1.2},11),
    ({3081:23,3080:-96,3078:29.5},11),
])
def test_user_geotiff_unsupported_parameters_refused(parameters,transform):
    with pytest.raises(crs.CRSError):
        crs.from_geokeys(_user_tags(parameters,transform))


def test_albers_poles_and_invalid_inverse_domain():
    projection = crs.from_epsg(5070)
    for pole in [-90,90]:
        np.testing.assert_allclose(projection.to_lonlat(*projection.from_lonlat(-75,pole)),[-75,pole],atol=1e-8)
    assert np.isnan(projection.to_lonlat(1e20,1e20)[1])
    assert np.isnan(projection.from_lonlat(0,91)[0])


@pytest.mark.parametrize('code', [3413,3031,5070])
def test_real_inspect_api_reports_projection_and_datum_boundary(code,tmp_path):
    import base64
    from studio_routes.actions import dispatch_action_route
    projection = crs.from_epsg(code)
    lon,lat = (-100,35) if code == 5070 else (-40,75 if code == 3413 else -75)
    points = [[lon,lat],[lon+4,lat],[lon+4,lat+2],[lon,lat+2],[lon,lat]]
    x,y = projection.from_lonlat(*np.array(points).T)
    payload = _geojson(np.column_stack([x,y]).tolist(),{'type':'name','properties':{'name':f'EPSG:{code}'}})
    response = dispatch_action_route('/api/import-workshop/inspect',body={
        'filename':'projected.geojson',
        'data_url':'data:application/geo+json;base64,'+base64.b64encode(payload).decode(),
    },context={'worlds_root':lambda:str(tmp_path)})
    assert response.status == 200
    report = response.body['report']
    transformed = [row['detail'] for row in report['transformed'] if row['what']=='Coordinate system']
    assert len(transformed) == 1 and projection.label in transformed[0]
    assert 'longitude/latitude' in transformed[0]
    if code == 5070:
        assert 'NAD83' in transformed[0] and 'not applied' in transformed[0]
    assert response.body['preview_data_url'].startswith('data:image/')


def test_polar_variant_a_wkt2_scale_unit_and_invalid_origin():
    wkt = _wkt(3031,2).replace('Polar Stereographic (variant B)','Polar Stereographic (variant A)').replace('9829','9810')
    # Avoid depending on stringified radian rounding in the fixture builder.
    import re
    wkt = re.sub(r'PARAMETER\["Latitude of standard parallel",[^,]+,',
                 'PARAMETER["Latitude of natural origin",-1.5707963267948966,',wkt)
    wkt = wkt.replace('PARAMETER["False easting"', 'PARAMETER["Scale factor at natural origin",994,SCALEUNIT["parts per thousand",0.001]],PARAMETER["False easting"')
    parsed = crs.from_wkt(wkt)
    expected = replace(crs.from_epsg(3031),lat_ts=None,k0=.994,unit=.3048,false_easting=304.8,false_northing=609.6)
    np.testing.assert_allclose(parsed.from_lonlat(30,-80),expected.from_lonlat(30,-80),atol=1e-6,rtol=0)
    with pytest.raises(crs.CRSError,match='non-polar'):
        crs.from_wkt(wkt.replace('-1.5707963267948966','-1.3962634015954636'))


@pytest.mark.parametrize('code', [3413,5070])
@pytest.mark.parametrize('updates', [{'unit':-1},{'a':0},{'f':1},{'lon0':float('nan')}])
def test_added_projection_invalid_units_and_ellipsoids_rejected(code,updates):
    with pytest.raises(crs.CRSError,match='invalid ellipsoid, origin or units'):
        replace(crs.from_epsg(code),**updates).from_lonlat(0,30)


@pytest.mark.parametrize('code',[3413,3031,5070])
def test_known_authority_cannot_erase_contradictory_explicit_method_or_parameters(code):
    wkt = _wkt(code)[:-1] + f',AUTHORITY["EPSG","{code}"]]'
    parsed = crs.from_wkt(wkt)
    assert parsed.code == f'EPSG:{code}'
    contradictory = _wkt(5070 if code != 5070 else 3413)[:-1] + f',AUTHORITY["EPSG","{code}"]]'
    with pytest.raises(crs.CRSError, match='inconsistent'):
        crs.from_wkt(contradictory)
    with pytest.raises(crs.CRSError, match='inconsistent'):
        crs.from_wkt(wkt.replace('PARAMETER["false_easting",0]','PARAMETER["false_easting",1000]'))


@pytest.mark.parametrize('wkt',[
    _wkt(3413,2).replace('9829','9810'),
    _wkt(3413).replace('PARAMETER["false_easting",0]','PARAMETER["false_easting",0],PARAMETER["Scale factor at projection centre",1.2]'),
    _wkt(5070).replace('PARAMETER["false_easting",0]','PARAMETER["false_easting",0],PARAMETER["latitude_of_standard_parallel",30]'),
    _wkt(5070).replace('"standard_parallel_1",29.5','"standard_parallel_1",0').replace('"standard_parallel_2",45.5','"standard_parallel_2",0'),
])
def test_parameter_conflicts_and_degenerate_cones_refused(wkt):
    with pytest.raises(crs.CRSError):
        crs.from_wkt(wkt)


@pytest.mark.parametrize('code',[3413,3031])
def test_actual_pole_geotiff_gradient_retains_centre_and_inverse_seam(code):
    projection = crs.from_epsg(code)
    pixel = 50000.0
    x0,y0 = -1000000.0,1000000.0
    values = np.tile((x0 + (np.arange(40)+.5)*pixel)/1000,(40,1))
    source = read_source(_geotiff(values,pixel,(x0,y0),_keys((1024,1),(3072,code))),'pole.tif')
    extent = source['geotiff']['reprojected']['extent']
    assert extent[0] == -180 and extent[2] == 180
    assert extent[3] == 90 if code == 3413 else extent[1] == -90
    field,east,north = _sampled(source,projection)
    interior = (np.abs(east)<900000) & (np.abs(north)<900000)
    assert interior.sum() > 800
    np.testing.assert_allclose(field[interior],east[interior]/1000,atol=1e-9,rtol=0)
    longitude = np.array([-179.9999,179.9999])
    latitude = np.full(2,75 if code == 3413 else -75)
    np.testing.assert_allclose(projection.to_lonlat(*projection.from_lonlat(longitude,latitude)),[longitude,latitude],atol=1e-10)


@pytest.mark.parametrize('code',[3413,3031])
def test_rotated_pole_raster_gradient_uses_full_affine(code):
    projection = crs.from_epsg(code)
    affine = (30000,20000,-1000000,20000,-30000,200000)
    a,b,c,d,e,f = affine
    rows,cols = np.mgrid[:40,:40]
    values = (a*(cols+.5)+b*(rows+.5)+c)/1000
    grid,extent,pixels,_ = crs.reproject_raster(values,np.ones_like(values,dtype=bool),affine,projection)
    west,_,_,north = extent
    rr,cc = np.mgrid[:grid.shape[0],:grid.shape[1]]
    x,y = projection.from_lonlat(west+(cc+.5)*pixels[0],north-(rr+.5)*pixels[1])
    source_col,source_row = np.linalg.inv([[a,b],[d,e]]) @ np.array([x-c,y-f]).reshape(2,-1)
    interior = ((source_col>1)&(source_col<39)&(source_row>1)&(source_row<39)).reshape(grid.shape)
    assert interior.sum() > 500
    np.testing.assert_allclose(grid[interior],x[interior]/1000,atol=1e-9,rtol=0)


@pytest.mark.parametrize('code',[3413,5070])
def test_explicit_wkt_missing_datum_and_invalid_units_refused(code):
    # Remove the entire base with the parser tree's balanced brackets.
    original = _wkt(code)
    start = original.index('GEOGCS[')
    depth = 0
    end = start
    for end in range(start,len(original)):
        depth += (original[end]=='[') - (original[end]==']')
        if depth == 0 and original[end] == ']':
            break
    wkt = original[:start] + original[end+2:]
    with pytest.raises(crs.CRSError,match='names no datum or ellipsoid'):
        crs.from_wkt(wkt)
    for bad in [original.replace('UNIT["metre",1]','UNIT["metre",0]'),
                _wkt(code,2).replace('ANGLEUNIT["radian",1]','ANGLEUNIT["radian",0]')]:
        with pytest.raises(crs.CRSError,match='invalid.*unit'):
            crs.from_wkt(bad)


@pytest.mark.parametrize('wkt',[
    _wkt(3413,2).replace('Polar Stereographic (variant B)','Polar Stereographic (variant C)'),
    _wkt(3413,2).replace('Polar Stereographic (variant B)','Mercator (variant A)'),
    _wkt(5070,2).replace('Albers Equal Area','Transverse Mercator'),
    _wkt(3413,2).replace('Polar Stereographic (variant B)','Polar Stereographic (variant A)'),
    _wkt(5070,2).replace('Albers Equal Area','Lambert Conic Conformal (2SP)'),
])
def test_new_method_authority_cannot_override_contradictory_method_name(wkt):
    with pytest.raises(crs.CRSError,match='inconsistent'):
        crs.from_wkt(wkt)


@pytest.mark.parametrize('wkt',[
    _wkt(3413,2).replace('PARAMETER["Longitude of origin",-0.78539816339744828,ANGLEUNIT["radian",1]]','PARAMETER["Longitude of origin",-0.78539816339744828,LENGTHUNIT["metre",1]]'),
    _wkt(3413,2).replace('PARAMETER["False easting",1000,LENGTHUNIT["foot",0.3048]]','PARAMETER["False easting",1000,ANGLEUNIT["radian",1]]'),
    _wkt(3413,2).replace('PARAMETER["False easting"','PARAMETER["standard_parallel_1",60,ANGLEUNIT["degree",0.0174532925199433]],PARAMETER["False easting"'),
    _wkt(5070).replace('PARAMETER["false_easting",0]','PARAMETER["rotation_angle",30],PARAMETER["false_easting",0]'),
    _wkt(5070).replace('PARAMETER["false_easting",0]','PARAMETER["false_easting",0],PARAMETER["false_easting",1000]'),
])
def test_added_wkt_refuses_bad_dimensions_conflicting_aliases_and_unknown_parameters(wkt):
    with pytest.raises(crs.CRSError,match='incompatible unit dimension|conflicting aliases|unsupported projection parameter'):
        crs.from_wkt(wkt)


@pytest.mark.parametrize('code',[3413,5070])
def test_unknown_empty_base_cannot_supply_guessed_ellipsoid(code):
    wkt = _wkt(code)
    start=wkt.index('GEOGCS[')
    depth=0
    for end in range(start,len(wkt)):
        depth+=(wkt[end]=='[')-(wkt[end]==']')
        if depth==0 and wkt[end]==']':
            break
    wkt=wkt[:start]+'GEOGCS["unknown"]'+wkt[end+1:]
    with pytest.raises(crs.CRSError,match='no known datum or explicit ellipsoid'):
        crs.from_wkt(wkt)
