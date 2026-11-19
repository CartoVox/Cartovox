import json
from pathlib import Path
import numpy as np
import pytest
from tests.professionalization_world import build_professionalization_world
from world.settlement_context import catalog, settlement_context
from studio_routes.world_read import dispatch_world_read_route
from settlement_world_fixtures import inland_site


def add_features(world, features, replace=False):
    path=world/'world_features.geojson';saved=json.loads(path.read_text())
    if replace:saved['features']=[f for f in saved['features'] if (f.get('properties') or {}).get('type')!='River Reach']
    saved['features']+=features;path.write_text(json.dumps(saved))


def town_metres(world, site='C1'):
    """(x east, y south) metres from a place -> (lon, lat), the inverse of the studio's frame."""
    import math
    summary=json.loads((world/'world_summary.json').read_text());config=json.loads((world/'world_config.json').read_text())
    prefix={'cradles':'C','secondary_centres':'s','towns':'t'}
    place=next(row for group in prefix for i,row in enumerate(summary.get(group) or [],1) if f'{prefix[group]}{i}'==site)
    lat,lon=place['lat'],place['lon'];k=math.pi*float(config.get('radius_km') or 6371)*1000/180
    return lambda x,y:[lon+x/(k*math.cos(math.radians(lat))),lat-y/k]


def river_reach(world, points, discharge=100.0, number=1):
    at=town_metres(world)
    return {'type':'Feature','geometry':{'type':'LineString','coordinates':[at(x,y) for x,y in points]},
            'properties':{'id':f'river_reach_{number}','type':'River Reach','mean_discharge_m3s':discharge,'downstream_reach':-1,'upstream_reaches':[]}}


def test_catalog_keeps_all_minor_towns_and_stable_ids(tmp_path):
    world=build_professionalization_world(tmp_path)
    path=world/'world_summary.json';summary=json.loads(path.read_text())
    summary['towns']=[{'name':f'Village {i}', 'row':12,'col':9,'population':250} for i in range(160)]
    path.write_text(json.dumps(summary))
    result=catalog(str(world),offset=150,limit=50)
    assert result['all_settlements']==162
    assert result['settlements'][-1]['id']=='t160'
    assert catalog(str(world),query='Village 159')['settlements'][0]['id']=='t160'


def test_world_context_samples_saved_season_and_keeps_missing_fields_unknown(tmp_path):
    world=build_professionalization_world(tmp_path)
    # This case needs an inland town. The shared fixture's named ports now
    # actually reach the sea; their coastal plans correctly have no ponds.
    inland_site(world)
    a=settlement_context(str(world),world.name,'C1','midwinter')
    e=a['context']['evidence']
    assert e['elevation']==260
    assert e['season_temperature_c']<e['temp_annual']
    assert e['farming_potential'] is None
    assert 'farming_potential' in a['context']['missing_fields']
    assert a['context']['population_basis'].startswith('design estimate')
    assert a['recipe']['settlement']['roadBearings']
    assert 'oceanBearing' not in a['recipe']['settlement'], 'Distant coarse water must not become a local coastline'
    assert a['recipe']['worldContext']['source']['archive_sha256']
    assert a['recipe']['worldContext']['source']['reading_version'] == 2
    assert a['context']['evidence']['nearest_surface_water']['river']['cell_distance_km'] > 0
    assert a['recipe']['waterSystem']['showAquifer'] is True
    assert a['recipe']['waterSystem']['wellCount'] > 0
    assert a['recipe']['waterSystem']['pondCount'] > 0
    assert a['recipe']['waterSystem']['surface'] == 'none'
    with pytest.raises(ValueError):settlement_context(str(world),world.name,'missing')
    with pytest.raises(ValueError):settlement_context(str(world),world.name,'C1','no-season')


def test_fields_are_sized_by_how_well_they_grow_not_by_the_wild_crop_package(tmp_path):
    """The builder sized its fields from the founder-package strength and
    called it "Saved farming potential"; the dossier calls the same reading
    the wild crop package, which is not how well fields grow."""
    from world.decision_maps import growing_scores_at
    world=build_professionalization_world(tmp_path)
    row,col=inland_site(world)
    path=world/'world_data.npz'
    with np.load(path,allow_pickle=False) as saved:
        fields={key:saved[key].copy() for key in saved.files}
    shape=fields['land'].shape
    fields.update(farming_potential=np.full(shape,.05,np.float32),soil_fertility=np.full(shape,.8,np.float32),
                  soil_depth_m=np.full(shape,1.5,np.float32),soil_drainage=np.full(shape,.6,np.float32),
                  groundwater_storage_mm=np.full(shape,400.,np.float32))
    np.savez_compressed(path,**fields)
    a=settlement_context(str(world),world.name,'C1')
    e,d=a['context']['evidence'],a['context']['design']
    expected=growing_scores_at(fields,[row],[col],radius_km=6371.0)[:,0]
    assert e['growing_best']==round(float(expected.max()),3) and e['growing_windows']>=1
    assert e['farming_potential']==pytest.approx(.05)
    assert d['farm_fraction']==pytest.approx(e['growing_best']*(.45 if e['regional_relief_m']>500 else 1))
    assert d['farm_fraction']>.3 and 'best seasonal growing score' in d['farming_basis']
    assert 'farming potential' not in d['farming_basis']
    # Too cold to ripen a crop: no fields at all, as its plan and market say.
    fields['temp_warmest'][row,col]=7.5
    np.savez_compressed(path,**fields)
    cold=settlement_context(str(world),world.name,'C1')['context']['design']
    assert cold['farm_fraction']==0 and cold['farming_basis'].startswith('too cold to ripen a crop')


def test_the_builder_farms_where_the_towns_own_verdict_does(tmp_path, monkeypatch):
    """Dim Star t119 farms by its kind and its market (its world cell's
    warmest month 10.34 C), but on a refined child map its site's finer
    relief drew tundra at 9.96 C, and the builder, reading the refined
    biome, gave it no fields. The builder reads the verdict the town's
    record keeps, as its kind, market and plan do; the refined biome is
    still the ground it draws. A record too cold by its seasons has none."""
    import world.settlement_context as context_module
    from world.biomes import BIOME_INDEX
    world=build_professionalization_world(tmp_path)
    inland_site(world)
    path=world/'world_summary.json';summary=json.loads(path.read_text())
    summary['cradles'][0].update(kind='rain-fed agrarian heartland',biome='Temperate broadleaf forest',
                                 temp_warmest_c=10.34,too_cold_to_farm=False)
    path.write_text(json.dumps(summary))
    plain=settlement_context(str(world),world.name,'C1')
    site,seen=summary['cradles'][0],plain['context']['evidence']
    # The refined site: the same height, warmth and rain, drawn as tundra.
    monkeypatch.setattr(context_module,'_refined_ground',lambda folder,region,key:{
        'lat':site['lat'],'lon':site['lon'],'elevation':seen['elevation'],'temp_annual':seen['temp_annual'],
        'precip_annual':seen['precip_annual'],'biome_id':BIOME_INDEX['tundra'],'relief_m':40.0,'uphill_angle_rad':None,
        'beside_river':False,'fine_cell_km':6.0,'fine_cell_east_km':6.0,'factor':4,'relief_reach_km':12.0,
        'child_map_id':'regional_probe','child_map':'Probe','transport':[]})
    refined=settlement_context(str(world),world.name,'C1',region='regional_probe')
    evidence,design=refined['context']['evidence'],refined['context']['design']
    assert evidence['refined_ground']['child_map_id']=='regional_probe' and evidence['biome']=='Tundra'
    assert design['farm_fraction']>0 and design['farm_fraction']==plain['context']['design']['farm_fraction']
    assert design['farming_basis']==plain['context']['design']['farming_basis']
    summary['cradles'][0]['too_cold_to_farm']=True
    path.write_text(json.dumps(summary))
    cold=settlement_context(str(world),world.name,'C1',region='regional_probe')['context']['design']
    assert cold['farm_fraction']==0
    assert cold['farming_basis'].startswith('too cold to ripen a crop: the seasons wet enough to grow in')
    # Too dry for any window, with no river or lake within reach to water
    # fields: none either, and the basis says why.
    summary['cradles'][0].update(too_cold_to_farm=False,too_dry_to_farm=True)
    path.write_text(json.dumps(summary))
    dry=settlement_context(str(world),world.name,'C1')['context']['design']
    assert dry['farm_fraction']==0
    assert dry['farming_basis'].startswith('too dry to ripen a crop, with no river, lake, oasis or spring within reach')


def test_shared_fixture_port_keeps_its_actual_coast_instead_of_inventing_ponds(tmp_path):
    world=build_professionalization_world(tmp_path)
    result=settlement_context(str(world),world.name,'C1','midwinter')
    water=result['recipe']['waterSystem']
    coast=result['context']['evidence']['surroundings']['coast']
    assert water['surface']=='coast' and water['pondCount']==0
    assert water['bearingDeg']==270 and result['recipe']['settlement']['port']
    assert coast['recorded'] and coast['kept'] and coast['distance_km']>60


def test_a_realm_seated_in_a_regional_centre_builds_it_as_its_capital(tmp_path):
    """Eastmere (s1) is Eastmark's capital. Most realms sit in a regional
    centre or a town; built from the tier alone, their capitals had no
    citadel and the population of an ordinary place."""
    world=build_professionalization_world(tmp_path)
    capital=settlement_context(str(world),world.name,'s1')
    town=capital['recipe']['settlement']
    assert town['capital'] and town['citadel'] and town['walls']
    assert not town['port'] or town['harbourSize']=='large'
    assert town['population']==12000 and capital['context']['population_basis']=='design estimate for a realm capital'
    path=world/'world_lore.json';lore=json.loads(path.read_text())
    lore['realms'][1]['capital']='Somewhere else';path.write_text(json.dumps(lore))
    seat=settlement_context(str(world),world.name,'s1')
    assert not seat['recipe']['settlement']['capital'] and seat['recipe']['settlement']['population']==3000


@pytest.mark.parametrize('ground,sea', [(.5,-1000.),(.1,-.9),(.0001,-.0003),(2.,-.5)])
def test_fractional_shore_agrees_with_saved_render_studio_contour(tmp_path,ground,sea):
    from world.render_studio import contour_polylines
    from world.settlement_surroundings import nearest_on_line
    import math
    world=build_professionalization_world(tmp_path)
    path=world/'world_data.npz'
    with np.load(path,allow_pickle=False) as saved:fields=dict(saved)
    fields['land'][:]=True;fields['land'][:,:8]=False
    fields['elevation'][:]=np.where(fields['land'],ground,sea)
    np.savez_compressed(path,**fields)
    result=settlement_context(str(world),world.name,'C1')
    lat=-3.75;east=math.pi*6100*1000/24*math.cos(math.radians(lat))
    north=math.pi*6100*1000/24
    lines=contour_polylines(fields['elevation'],0.)
    # Independently use the renderer's actual global contour, not the context
    # function or its mask-based neighbours, as the nearest-shore oracle.
    nearest=min(nearest_on_line([((x-8)*east,(y-12)*north) for x,y in line])[0] for line in lines)
    observed=result['context']['evidence']['surroundings']['coast']
    assert observed['distance_m']==pytest.approx(nearest,abs=.15)
    assert observed['distance_m']==pytest.approx(east*ground/(ground-sea),abs=.15)
    assert observed['bearing_deg']==270


@pytest.mark.parametrize('row,latitude', [(0,86.25),(2,71.25)])
@pytest.mark.parametrize('columns,expected_surface', [(1,'coast'),(2,'none')])
@pytest.mark.parametrize('water_kind', ['ocean','lake'])
def test_high_latitude_touching_shore_uses_grid_neighbours(tmp_path,row,latitude,columns,expected_surface,water_kind):
    world=build_professionalization_world(tmp_path)
    path=world/'world_data.npz'
    with np.load(path,allow_pickle=False) as saved:fields=dict(saved)
    fields['land'][:]=True;fields['elevation'][:]=260.
    fields['lake'][:]=False;fields['is_river'][:]=False
    if water_kind=='ocean':
        fields['land'][row,8+columns]=False;fields['elevation'][row,8+columns]=-260.
    else:
        fields['lake'][row,8+columns]=True
    np.savez_compressed(path,**fields)
    summary_path=world/'world_summary.json';summary=json.loads(summary_path.read_text())
    summary['cradles'][0].update(row=row,col=8,lat=latitude,lon=-116.25,port=False,kind='inland capital')
    summary_path.write_text(json.dumps(summary))
    result=settlement_context(str(world),world.name,'C1')
    evidence=result['context']['evidence']
    assert evidence['nearest_water_cell']['kind']==water_kind
    assert (evidence['shore'] is None)==(columns>1)
    surface='lake' if water_kind=='lake' and columns==1 else expected_surface
    assert result['recipe']['waterSystem']['surface']==surface
    assert not result['recipe']['settlement']['port']


def test_bent_shore_keeps_the_nearest_rendered_direction_not_cell_centre_bearing(tmp_path):
    from world.render_studio import contour_polylines
    from world.settlement_surroundings import nearest_on_line,bearing
    import math
    world=build_professionalization_world(tmp_path)
    path=world/'world_data.npz'
    with np.load(path,allow_pickle=False) as saved:fields=dict(saved)
    fields['elevation'][12,8]=260;fields['elevation'][12,7]=-260
    np.savez_compressed(path,**fields)
    east=math.pi*6100*1000/24*math.cos(math.radians(-3.75));north=math.pi*6100*1000/24
    nearest=min((nearest_on_line([((x-8)*east,(y-12)*north) for x,y in line])
                 for line in contour_polylines(fields['elevation'],0.)),key=lambda row:row[0])
    result=settlement_context(str(world),world.name,'C1')
    coast=result['context']['evidence']['surroundings']['coast']
    assert coast['distance_m']==pytest.approx(nearest[0],abs=.15)
    assert coast['bearing_deg']==bearing(*nearest[1])==292.5
    assert result['recipe']['waterSystem']['bearingDeg']==292.5


def test_world_water_plan_uses_river_lake_season_and_aquifer_evidence(tmp_path):
    world=build_professionalization_world(tmp_path)
    path=world/'world_data.npz'
    with np.load(path,allow_pickle=False) as saved:
        fields={key:saved[key].copy() for key in saved.files}
    shape=fields['land'].shape;row,col=12,8
    additions={
        'flow_angle_rad':np.full(shape,np.pi/3,np.float32),
        'channel_width_m':np.zeros(shape,np.float32),
        'channel_depth_m':np.zeros(shape,np.float32),
        'floodplain_width_km':np.zeros(shape,np.float32),
        'stream_order':np.zeros(shape,np.int16),
        'channel_regime_id':np.zeros(shape,np.int8),
        'discharge_mean_m3s':np.zeros(shape,np.float32),
        'discharge_min_m3s':np.zeros(shape,np.float32),
        'discharge_peak_m3s':np.zeros(shape,np.float32),
        'discharge_midwinter_m3s':np.zeros(shape,np.float32),
        'lake_id':np.full(shape,-1,np.int32),
        'lake_depth_m':np.zeros(shape,np.float32),
        'lake_regime_id':np.zeros(shape,np.int8),
        'lake_outlet':np.zeros(shape,bool),
        'groundwater_storage_mm':np.full(shape,180,np.float32),
        'substrate_permeability':np.full(shape,.62,np.float32),
        'aquifer_thickness_m':np.where(fields['aquifer_id']>=0,180,0).astype(np.float32),
    }
    fields.update(additions);fields['is_river'][row,col]=True;fields['channel_width_m'][row,col]=34;fields['channel_depth_m'][row,col]=3.2;fields['floodplain_width_km'][row,col]=1.4;fields['stream_order'][row,col]=4;fields['channel_regime_id'][row,col]=1;fields['channel_morphology_id']=np.zeros(shape,np.int8);fields['channel_morphology_id'][row,col]=3;fields['discharge_mean_m3s'][row,col]=82;fields['discharge_min_m3s'][row,col]=19;fields['discharge_peak_m3s'][row,col]=330;fields['discharge_midwinter_m3s'][row,col]=26
    np.savez_compressed(path,**fields)
    # The river itself is the world's drawn reach, here running south past the town 200 m east.
    add_features(world,[river_reach(world,[(200,-30000),(200,30000)],discharge=82)])
    (world/'aquifers.json').write_text(json.dumps({'schema_version':1,'aquifers':[{'id':1,'name':'Meridian Basin Aquifer','renewable':True,'confined_share':.5,'estimated_well_yield_m3_day':180,'supports_arid_settlement':False}]}))
    result=settlement_context(str(world),world.name,'C1','midwinter');e=result['context']['evidence'];water=result['recipe']['waterSystem']
    assert e['river_regime']=='perennial' and e['season_discharge_m3s']==26
    assert e['stream_order']==4 and e['channel_width_m']==34
    # The reach beside the town is sized from its mean flow (about 4 Q^0.5), not the
    # cell's widest bankfull channel; the saved width stays in the evidence.
    assert water['surface']=='river' and water['riverWidthM']==round(4*82**.5,2)
    assert water['pondCount']==0, 'a river town needs no pond, and a pond beside a river was drawn in it'
    # The reach's form and floodplain reach the sheet, which traces its banks from them.
    assert e['channel_morphology']=='meandering' and water['riverForm']=='meandering' and water['floodplainWidthM']==1400
    assert water['aquiferName']=='Meridian Basin Aquifer' and water['renewable'] is True
    assert water['springCount']>=1 and water['wellCount']>=1
    assert 'riverBed' not in water

    # A braided reach on a sand bed draws sand bars.
    fields['channel_morphology_id'][row,col]=4;fields['channel_bed_id']=np.zeros(shape,np.int8);fields['channel_bed_id'][row,col]=2
    np.savez_compressed(path,**fields)
    sandy=settlement_context(str(world),world.name,'C1')['recipe']['waterSystem']
    assert sandy['riverForm']=='braided' and sandy['riverBed']=='sand'
    fields['channel_morphology_id'][row,col]=3

    fields['is_river'][row,col]=False;fields['lake'][row,col]=True;fields['lake_id'][row,col]=7;fields['lake_depth_m'][row,col]=14;fields['lake_regime_id'][row,col]=1
    np.savez_compressed(path,**fields)
    add_features(world,[],replace=True)
    lake=settlement_context(str(world),world.name,'C1')['recipe']['waterSystem']
    assert lake['surface']=='lake' and lake['lakeRegime']=='open'
    assert lake['riverForm']=='unknown' and lake['floodplainWidthM'] is None


def test_a_town_on_built_ground_carries_its_drains_to_the_plan(tmp_path):
    world=build_professionalization_world(tmp_path)
    path=world/'world_data.npz'
    with np.load(path,allow_pickle=False) as saved:
        fields={key:saved[key].copy() for key in saved.files}
    height,width=fields['land'].shape;row,col=12,8
    # The town cell's channel runs on east, into the next column.
    receiver=np.full((height,width),-1,np.int32);receiver[row,col]=row*width+col+1
    fields['channel_receiver']=receiver
    np.savez_compressed(path,**fields)
    summary_path=world/'world_summary.json'
    summary=json.loads(summary_path.read_text(encoding='utf-8'))
    assert 'drains' not in settlement_context(str(world),world.name,'C1')['context']['evidence']
    summary.setdefault('names',{}).setdefault('rivers',{})['R4']='The Long Water'
    summary['built_ground']=[{'id':0,'cells':[row*width+col+1],'area_km2':900.0,'capacity_m3s':5600.0,
        'overflow_m3s':120.0,'overflow_seasons':['spring'],'culverts':1,'culvert_km':12.0,'rivers':['R4']}]
    summary_path.write_text(json.dumps(summary),encoding='utf-8')
    drains=settlement_context(str(world),world.name,'C1')['context']['evidence']['drains']
    # Its neighbour cell is built ground: the drains, the river in its culvert and its way.
    assert drains=={'overflow_m3s':120.0,'capacity_m3s':5600.0,'area_km2':900.0,'overflow_seasons':['spring'],
                    'culvert':True,'culvert_bearing_deg':90.0,'river_name':'The Long Water'}


def test_context_routes_are_read_only_and_world_scoped(tmp_path):
    world=build_professionalization_world(tmp_path)
    before={p.relative_to(world):p.read_bytes() for p in world.rglob('*') if p.is_file()}
    result=dispatch_world_read_route(f'/api/worlds/{world.name}/settlement-context',query={'settlement':['C1'],'season':['spring']},worlds_root=str(tmp_path))
    assert result.status==200 and result.body['settlement']['name']=='Westhaven'
    assert before=={p.relative_to(world):p.read_bytes() for p in world.rglob('*') if p.is_file()}


@pytest.mark.parametrize('legacy', [False,True])
def test_world_recipe_roundtrips_through_generator_and_editor(tmp_path,legacy):
    from test_settlement_generator import worker
    world=build_professionalization_world(tmp_path)
    recipe=settlement_context(str(world),world.name,'C1','midwinter')['recipe']
    if legacy:
        del recipe['worldContext']['source']['reading_version']
    recipe['settlement']['population']=400
    recipe['shape']='twin'
    worker("import {validateEditableScene} from './web/cartovox-settlement-edit.js';const saved="+json.dumps(recipe)+";const result=await generate(saved);validateEditableScene(result.semantic);assert.ok(result.semantic.features.some(f=>f.properties.kind==='road'&&f.properties.route_id));assert.deepEqual(result.source.geojson.metadata.cartovox_generator.recipe.worldContext,saved.worldContext);")


def test_flat_cities_have_varied_stable_layouts_and_terrain_bias():
    from collections import Counter
    from world.settlement_context import layout_suggestion
    flat=[layout_suggestion(seed,12000,{'regional_relief_m':20}) for seed in range(200)]
    rough=[layout_suggestion(seed,12000,{'regional_relief_m':800,'is_river':1}) for seed in range(200)]
    assert len(set(shape for shape,_ in flat))>=5
    # Plans are the block planner's own archetypes, so every suggestion is one it accepts.
    archetypes={'grid','linear','green','crossroads','radial','organic','harbour','hilltop','twin','boroughs'}
    assert {pattern for _,pattern in flat+rough} <= archetypes
    assert len(set(pattern for _,pattern in flat))>=5
    terrain_shapes = {'elongated','hillside','waterside'}
    assert sum(Counter(shape for shape,_ in rough)[shape] for shape in terrain_shapes) \
        > sum(Counter(shape for shape,_ in flat)[shape] for shape in terrain_shapes)
    assert Counter(shape for shape,_ in rough)['hillside']>Counter(shape for shape,_ in flat)['hillside']
    assert Counter(shape for shape,_ in rough)['waterside']>Counter(shape for shape,_ in flat)['waterside']
    assert ('rectangular', 'grid') in flat
    assert ('rectangular', 'grid') not in rough
    assert flat==[layout_suggestion(seed,12000,{'regional_relief_m':20}) for seed in range(200)]


def test_a_town_the_world_draws_no_road_to_still_has_roads_toward_its_neighbours(tmp_path):
    # Most saved worlds draw a road to few of their towns; a town with no road out of it
    # had no gates, no bridge street and fields that led nowhere.
    world=build_professionalization_world(tmp_path)
    path=world/'world_features.geojson';features=json.loads(path.read_text())
    features['features']=[f for f in features['features'] if (f.get('geometry') or {}).get('type')!='LineString']
    path.write_text(json.dumps(features))
    result=settlement_context(str(world),world.name,'C1')
    roads=result['recipe']['settlement']['roadBearings']
    assert result['context']['evidence']['regional_approaches']==[]
    assert len(roads)>=2 and all(r['basis'] in ('nearest settlement','river valley','through road') for r in roads)
    assert any(r.get('toward') for r in roads)
    bearings=sorted(r['bearing_deg'] for r in roads)
    assert all(abs((a-b+180)%360-180)>=40 for i,a in enumerate(bearings) for b in bearings[i+1:])


def test_a_town_on_a_shore_gets_its_shore_and_water_is_named_by_the_world(tmp_path):
    # Delta V4 round two. No saved-world town was ever drawn on a coast (the recipe knew
    # only a river or a lake in the town's own cell, and a town is never placed in the
    # water), a lake beside a town was left out, and every river was labelled with how it
    # flows ("perennial river"). The shore is read from the town's eight neighbours, and
    # the water carries the world's own name or none.
    world=build_professionalization_world(tmp_path)
    path=world/'world_data.npz'
    with np.load(path,allow_pickle=False) as saved:
        fields={key:saved[key].copy() for key in saved.files}
    row,col=12,8
    # Explicit straight coast, isolated from the shared port's bent inlet.
    # 0.5m land beside -1000m sea puts its true coast about398m west.
    fields['land'][row-1:row+2,col-1]=False
    fields['elevation'][row-1:row+2,col]=.5
    fields['elevation'][row-1:row+2,col-1]=-1000
    np.savez_compressed(path,**fields)
    coast=settlement_context(str(world),world.name,'C1')
    water=coast['recipe']['waterSystem']
    assert water['surface']=='coast' and abs(water['bearingDeg']-270)<1, water
    assert abs(water['shoreDistanceM']-398)<1, 'placed where the world draws its coast'
    assert water['waterName'] is None, 'no named bay nearby: no label'
    # A sea 260 m below a town at 260 m is half a cell off. The town is still the port the
    # world records beside the sea: it keeps its shore and harbour, drawn on the side where
    # the world's coast lies, and the report gives the true distance.
    fields['elevation'][row-1:row+2,col]=260
    fields['elevation'][row-1:row+2,col-1]=-260
    np.savez_compressed(path,**fields)
    far=settlement_context(str(world),world.name,'C1')
    water=far['recipe']['waterSystem']
    assert water['surface']=='coast' and abs(water['bearingDeg']-270)<1 and 'shoreDistanceM' not in water
    assert far['recipe']['settlement']['port'] and far['recipe']['settlement']['harbourSize']=='large'
    report=far['context']['evidence']['surroundings']['coast']
    assert report['kept'] and report['direction']=='west' and abs(report['distance_km']-399)<1
    assert 'Coast 398 km west of the recorded centre; drawn on the west shore.' in water['notes']
    # A town recorded in a lake cell stands on its shore, the lake named from the world's
    # lakes by its area.
    fields['land'][row,col-1]=True
    shape=fields['land'].shape
    fields['lake']=np.zeros(shape,bool);fields['lake'][row,col]=True
    fields['lake_id']=np.full(shape,-1,np.int32);fields['lake_id'][row,col]=3
    np.savez_compressed(path,**fields)
    feats=json.loads((world/'world_features.geojson').read_text())
    feats['features'].append({'type':'Feature','geometry':{'type':'Point','coordinates':[0,0]},'properties':{'id':'lake_3','type':'Lake Node','area_km2':812.0}})
    (world/'world_features.geojson').write_text(json.dumps(feats))
    summary=json.loads((world/'world_summary.json').read_text())
    summary.setdefault('names',{})['lake_sites']=[{'row':2,'col':2,'name':'Wrong Mere','area_km2':50.0},{'row':11,'col':8,'name':'Harrow Water','area_km2':810.0}]
    (world/'world_summary.json').write_text(json.dumps(summary))
    lake=settlement_context(str(world),world.name,'C1')['recipe']['waterSystem']
    assert lake['surface']=='lake' and lake['waterName']=='Harrow Water' and lake['shoreDistanceM']==0, lake


def test_a_river_is_named_only_where_the_town_stands_on_its_main_stem():
    from world.settlement_context import _river_name
    # Each saved reach names the river its water runs in (world/river_courses).
    reach=lambda i,coords,q,down,up=(),river='R1':{'type':'Feature','geometry':{'type':'LineString','coordinates':coords},
        'properties':{'id':f'river_reach_{i}','type':'River Reach','mean_discharge_m3s':q,'downstream_reach':down,'upstream_reaches':list(up),
                      **({'river_id':river} if river else {})}}
    # A trunk (0 -> 1 -> 2, mouth at 10E 0N) and a brook (3) joining it at reach 1.
    features=[reach(0,[[0,5],[2,4]],400,1),reach(3,[[4,6],[2,4]],20,1),reach(1,[[2,4],[6,2]],430,2,(0,3)),reach(2,[[6,2],[10,0]],450,-1,(1,))]
    summary={'rivers':[{'mouth':'0.0°N 10.0°E','discharge_m3s':450}],'names':{'rivers':{'R1':'The Long Water'}}}
    assert _river_name(summary,features,5.0,0.1,30)=={'name':'The Long Water','id':'R1'}
    # The brook ends in the same sea but is not the river it joins.
    assert _river_name(summary,features,6.0,4.0,30) is None
    # Above a lake the river crosses, its reaches end on the lake shore, far from
    # the mouth, and are still the same river under the same name.
    upper=[reach(5,[[-20,20],[-15,18]],300,-1)]
    assert _river_name(summary,upper,20.0,-20.0,30)=={'name':'The Long Water','id':'R1'}
    # A river the world did not name has no name.
    unnamed=[reach(i,f['geometry']['coordinates'],f['properties']['mean_discharge_m3s'],f['properties']['downstream_reach'],
                   f['properties']['upstream_reaches'],river=None) for i,f in zip((0,3,1,2),features)]
    assert _river_name(summary,unnamed,5.0,0.1,30) is None


def test_a_town_at_an_oasis_draws_its_spring_on_flat_ground():
    from world.settlement_context import _water_design
    evidence = {'precip_annual': 20, 'runoff_annual_mm': 0, 'season_temperature_c': 24,
                'depth_to_water_m': 3.0, 'groundwater_storage_mm': 0.0, 'aquifer_id': 2,
                'regional_relief_m': 40, 'aquifer_thickness_m': 400.0}
    aquifer = {'estimated_well_yield_m3_day': 600, 'renewable': False, 'confined_share': 0}
    assert _water_design(3000, evidence, aquifer)['springCount'] >= 1
    # Shallow water over rock too thin for a well is no spring there.
    assert _water_design(3000, {**evidence, 'aquifer_thickness_m': 100.0}, aquifer)['springCount'] == 0


def test_a_market_town_is_walled_only_where_its_size_or_its_history_warrants(tmp_path):
    """A regional centre of three thousand was walled for its tier alone. Now a town is
    walled when it is a capital, a town of five thousand or more, or a place its
    history says was fought over."""
    world=build_professionalization_world(tmp_path)
    path=world/'world_lore.json';lore=json.loads(path.read_text())
    lore['realms'][1]['capital']='Somewhere else';path.write_text(json.dumps(lore))
    quiet=settlement_context(str(world),world.name,'s1')['recipe']['settlement']
    assert quiet['population']==3000 and not quiet['walls']
    name=quiet['name']
    (world/'historical_map.json').write_text(json.dumps({'eras':[{'id':'e1','title':'The wars','start_year':100,'end_year':400,
        'events':[{'id':'a','type':'war','title':f'The siege of {name}','year':310,'participants':[name]}]}]}))
    assert settlement_context(str(world),world.name,'s1')['recipe']['settlement']['walls']
