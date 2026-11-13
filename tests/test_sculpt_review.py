"""Rebuild review measures only what the current saved terrain can establish."""
import numpy as np
import pytest
from world.sculpt_review import review_world
from world.override import save_world_overrides, get_world_overrides
from world.manifest import update_manifest
from tests.test_sculpt_preview import _world, _fingerprints
from world.sculpt_preview import calculate_delta
from studio_routes.world_actions import post_sculpt_review


def brush():
    return dict(id='edit_peak_test', mode='delta',lat=0,lon=0,radius_km=800,delta_m=1800)


def preserve():
    return dict(id='edit_preserve_test', mode='protect',protection_scope='terrain',lat=0,lon=0,radius_km=800)


def review(world, ops, strategy='append'):
    return review_world(str(world),world.name,{'elevation_nudges':ops},strategy,'r0003')


def test_measured_review_is_read_only_and_honest(tmp_path):
    world=_world(tmp_path)
    before=_fingerprints(world)
    result=review(world,[brush(),preserve()])
    assert result['changes']==dict(added=2,changed=0,removed=0)
    assert result['terrain']['measured']
    assert result['terrain']['summary']['affected_cells']>0
    assert result['preserved']['cells']>0
    assert result['released']['cells']==0
    assert result['plan']['cost']['id']=='full'
    boundary=result['local_regeneration']
    assert boundary['requested_footprint']['cells']>0
    assert boundary['requested_footprint']['operation_count']==2
    assert boundary['execution']['current_mode']=='full_world'
    assert boundary['provenance']['active_revision']=='r0003'
    assert 'not predicted' in result['terrain']['note']
    assert 'after a successful rebuild' in result['recovery']
    assert _fingerprints(world)==before


def test_removing_last_protection_has_review_without_a_pending_brush(tmp_path):
    world=_world(tmp_path)
    save_world_overrides(str(world),{'elevation_nudges':[preserve()]})
    result=review(world,[],'replace')
    assert result['changes']['removed']==1
    assert result['released']['cells']>0
    assert result['preserved']['cells']==0
    assert result['terrain']['measured'] is False
    assert result['terrain']['summary'] is None
    assert result['plan']['cost']['id']=='full'


def test_disable_and_reorder_require_replay(tmp_path):
    world=_world(tmp_path)
    save_world_overrides(str(world),{'elevation_nudges':[brush(),preserve()]})
    rows=get_world_overrides(str(world))['elevation_nudges']
    disabled=[rows[0],{**rows[1],'enabled':False}]
    result=review(world,disabled,'replace')
    assert result['changes']['changed']==1
    assert result['released']['cells']>0
    assert not result['terrain']['measured']
    result=review(world,rows[::-1],'replace')
    assert result['changes']['changed']==2
    assert not result['terrain']['measured']


def test_existing_protection_and_story_only_review(tmp_path):
    world=_world(tmp_path)
    save_world_overrides(str(world),{'elevation_nudges':[preserve()]})
    result=review_world(str(world),world.name,{'custom_pois':[{'id':'edit_pin','name':'A <site>'}]},'append','r0003')
    assert result['preserved']['cells']>0
    assert result['changes']['added']==1
    assert result['terrain']['summary']['affected_cells']==0
    assert result['plan']['cost']['id']=='full'
    assert result['plan']['needs']['stage']=='lore'
    assert 'full world rebuild' in result['scope']
    assert not result['local_regeneration']['requested_footprint']['geometry_complete']


def test_cave_region_review_measures_the_terrain_execution_will_apply(tmp_path):
    world = _world(tmp_path)
    brief = {
        'id': 'edit_region_cave', 'shape': 'circle', 'lat': 8.79,
        'lon': -5.49, 'radius_km': 250, 'text': 'cave system',
        'name': 'Lantern Caves',
    }
    result = review_world(
        str(world), world.name, {'region_briefs': [brief]},
        'append', 'r0003')
    assert result['changes'] == dict(added=1, changed=0, removed=0)
    assert result['terrain']['measured'] is True
    assert result['terrain']['summary']['affected_cells'] > 0
    assert result['plan']['needs']['stage'] == 'climate'
    assert result['plan']['cost']['id'] == 'full'
    assert 'nothing is re-simulated' not in result['plan']['estimate']['text']
    boundary = result['local_regeneration']['requested_footprint']
    assert boundary['cells'] >= result['terrain']['summary']['affected_cells']


@pytest.mark.parametrize('payload',[
    {}, {'active_revision':'r0001','overrides':{}},
    {'active_revision':'r0003','overrides':[], 'override_strategy':'append'},
    {'active_revision':'r0003','overrides':{}, 'override_strategy':'bad'},
    {'active_revision':'r0003','overrides':{'elevation_nudges':[brush()]*513}},
    {'active_revision':'r0003','overrides':{'elevation_nudges':[brush(),brush()]}},
])
def test_invalid_review_never_writes(tmp_path,payload):
    world=_world(tmp_path); before=_fingerprints(world)
    response=post_sculpt_review(world.name,str(world),payload,{})
    assert response.status in (400,409)
    assert _fingerprints(world)==before


def test_revision_change_during_computation_is_rejected(tmp_path,monkeypatch):
    import world.sculpt_review as module
    world=_world(tmp_path)
    original=module.calculate_delta
    def racing(*args):
        result=original(*args)
        update_manifest(str(world),{'active_revision':'r0004'})
        return result
    monkeypatch.setattr(module,'calculate_delta',racing)
    with pytest.raises(RuntimeError,match='during review'):
        review(world,[brush()])


def test_saved_grid_change_during_computation_is_rejected(tmp_path,monkeypatch):
    import world.sculpt_review as module
    world=_world(tmp_path)
    original=module.review_boundary
    def racing(*args,**kwargs):
        result=original(*args,**kwargs)
        path=world/'world_data.npz';path.write_bytes(path.read_bytes())
        return result
    monkeypatch.setattr(module,'review_boundary',racing)
    with pytest.raises(RuntimeError,match='world data.*during review'):
        review(world,[brush()])


def test_running_rebuild_is_not_reviewable(tmp_path,monkeypatch):
    import world.sculpt_review as module
    world=_world(tmp_path); before=_fingerprints(world)
    monkeypatch.setattr(module.REGISTRY,'running',lambda _world:True)
    with pytest.raises(RuntimeError,match='rebuilding'):
        review(world,[brush()])
    assert _fingerprints(world)==before


def test_different_captured_heights_are_not_reported_as_zero_change(tmp_path):
    from world.terrain_protection import TerrainProtection
    world=_world(tmp_path)
    op=preserve()
    save_world_overrides(str(world),{'elevation_nudges':[op]})
    grid,original,_=calculate_delta(str(world),[])
    captured=TerrainProtection.from_world(grid,str(world),[op])
    captured.values+=150
    captured.save(str(world),grid)
    result=review(world,[])
    assert not result['terrain']['measured']
    assert result['terrain']['summary'] is None


def test_review_says_when_another_generator_made_the_world(tmp_path):
    # A full rebuild re-simulates from the seed; made by another generator,
    # the ground itself comes out differently (world/build_stamp.py).
    import json
    from world.build_stamp import STAMP_FIELD, current_stamp
    world=_world(tmp_path)
    result=review(world,[brush()])
    assert result['generator']['status']=='missing'
    assert 'replayed onto the new ground' in result['generator']['detail']
    config=world/'world_config.json'
    saved=json.loads(config.read_text(encoding='utf-8'))
    config.write_text(json.dumps({**saved,STAMP_FIELD:current_stamp()}),encoding='utf-8')
    assert review(world,[brush()])['generator'] is None


def _overwrite_influence(monkeypatch):
    # The whole world for any pending edit with Overwrite, the area round
    # it without: what a Paint land stroke with Overwrite on does to a disc.
    import world.edit_influence as influence

    class Measured:
        def __init__(self, decision):
            self.report = {'decision': decision, 'blockers': [] if decision == 'local' else [
                {'code': 'too_large', 'reason': 'the edit reaches 37% of the land, more than 15%'}]}

    def analyse(world_dir, stored, effective, **_kwargs):
        whole = any(op.get('overwrite') is True for op in effective['elevation_nudges'])
        return Measured('full' if whole else 'local')

    monkeypatch.setattr(influence, 'analyse', analyse)


def test_review_says_when_overwrite_alone_makes_an_edit_whole(tmp_path, monkeypatch):
    from world.sculpt_review import _say_when_overwrite_is_why
    from world.edit_schema import normalise_overrides
    _overwrite_influence(monkeypatch)
    world=_world(tmp_path)
    stroke=dict(id='edit_land_overwrite', mode='stroke', tool='land', radius_km=40, target_m=400,
                overwrite=True, path=[{'lat': 0, 'lon': 0}])
    effective=normalise_overrides({'elevation_nudges': [stroke]})
    report={'decision': 'full', 'blockers': [{'code': 'too_large', 'reason': 'too large'}]}
    _say_when_overwrite_is_why(str(world), {}, effective, report)
    assert [row['code'] for row in report['blockers']] == ['overwrite', 'too_large']
    assert 'Overwrite' in str(report['blockers'][0]['reason'])
    # An edit whole without Overwrite too is not blamed on it, and one
    # already saved is not this batch's.
    monkeypatch.setattr('world.edit_influence.analyse',
                        lambda *a, **k: type('M', (), {'report': {'decision': 'full'}})())
    report={'decision': 'full', 'blockers': []}
    _say_when_overwrite_is_why(str(world), {}, effective, report)
    assert report['blockers'] == []
    _overwrite_influence(monkeypatch)
    report={'decision': 'full', 'blockers': []}
    _say_when_overwrite_is_why(str(world), effective, effective, report)
    assert report['blockers'] == []
