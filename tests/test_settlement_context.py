import json
from pathlib import Path
import numpy as np
import pytest
from tests.professionalization_world import build_professionalization_world
from world.settlement_context import catalog, settlement_context
from studio_routes.world_read import dispatch_world_read_route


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
    with pytest.raises(ValueError):settlement_context(str(world),world.name,'missing')
    with pytest.raises(ValueError):settlement_context(str(world),world.name,'C1','no-season')


def test_context_routes_are_read_only_and_world_scoped(tmp_path):
    world=build_professionalization_world(tmp_path)
    before={p.relative_to(world):p.read_bytes() for p in world.rglob('*') if p.is_file()}
    result=dispatch_world_read_route(f'/api/worlds/{world.name}/settlement-context',query={'settlement':['C1'],'season':['spring']},worlds_root=str(tmp_path))
    assert result.status==200 and result.body['settlement']['name']=='Westhaven'
    assert before=={p.relative_to(world):p.read_bytes() for p in world.rglob('*') if p.is_file()}


def test_world_recipe_roundtrips_through_generator_and_editor(tmp_path):
    from test_settlement_generator import worker
    world=build_professionalization_world(tmp_path)
    recipe=settlement_context(str(world),world.name,'C1','midwinter')['recipe']
    recipe['settlement']['population']=400
    recipe['shape']='twin'
    worker("import {validateEditableScene} from './web/atlas-settlement-edit.js';const result=await generate("+json.dumps(recipe)+");validateEditableScene(result.semantic);assert.ok(result.semantic.features.some(f=>f.properties.kind==='road'&&f.properties.route_id));")


def test_flat_cities_have_varied_stable_layouts_and_terrain_bias():
    from collections import Counter
    from world.settlement_context import layout_suggestion
    flat=[layout_suggestion(seed,12000,{'regional_relief_m':20}) for seed in range(200)]
    rough=[layout_suggestion(seed,12000,{'regional_relief_m':800,'is_river':1}) for seed in range(200)]
    assert len(set(shape for shape,_ in flat))==5
    assert len(set(pattern for _,pattern in flat))==4
    assert Counter(shape for shape,_ in rough)['elongated']>Counter(shape for shape,_ in flat)['elongated']
    assert Counter(shape for shape,_ in flat)['rectangular']<100
    assert flat==[layout_suggestion(seed,12000,{'regional_relief_m':20}) for seed in range(200)]
