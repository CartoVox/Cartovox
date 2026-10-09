"""Legacy author heights translate only when their replay preserves meaning."""
from copy import deepcopy
from dataclasses import replace
import json

import numpy as np
import pytest

from world.config import CONFIG, write_world_config
from world.override import apply_elevation_nudges, resimulate_with_overrides, save_world_overrides
from world.sphere import Grid
from world.terrain_datum_migration import prepare
from world.terrain_footprint import encode_mask
from world.terrain_protection import TerrainProtection


def config(tmp_path, level=1000.):
    return replace(CONFIG, width=72, height=36, out_dir=str(tmp_path),
                   terrain_heightmap_path='source.npy', sea_level_m=level,
                   terrain_ground='as_supplied')


def ground():
    return np.linspace(-2000., 3500., 72*36).reshape(36,72)


def brush(mode, **kwargs):
    return dict(dict(mode=mode, lat=0., lon=0., radius_km=800.), **kwargs)


def stroke(tool, **kwargs):
    return brush('stroke', tool=tool, path=[{'lat':0.,'lon':-15.}, {'lat':0.,'lon':15.}], **kwargs)


OPS = [brush(m) for m in ('delta','basin','smooth','roughen','flatten','plateau','coast')]
OPS += [brush(m,target_m=1750.) for m in ('flatten','plateau','coast')]
OPS += [stroke(t) for t in ('raise','lower','smooth','flatten','land','sea','cliff','noise','mountains')]
OPS += [stroke(t,target_m=1750.) for t in ('flatten','land','sea')]
OPS += [brush('range',path=[{'lat':0.,'lon':-15.},{'lat':0.,'lon':15.}])]
MASK = np.zeros((36,72),bool); MASK[10:24,24:48]=True
OPS += [brush(m, footprint=encode_mask(MASK)) for m in ('footprint_target','footprint_smooth')]
OPS += [brush('footprint_delta', footprint=encode_mask(MASK),floor_m=300.,ceiling_m=2100.)]
OPS += [brush('protect',protection_scope='terrain')]


@pytest.mark.parametrize('op', OPS, ids=lambda o:o.get('tool',o['mode']))
@pytest.mark.parametrize('level', [1000.,-1000.])
def test_actual_edit_replay_commutes_with_datum_translation(tmp_path,op,level):
    edits={'elevation_nudges':[op]}; before=deepcopy(edits)
    plan=prepare(config(tmp_path,level),edits,str(tmp_path),capture_inputs=False)
    grid=Grid(72,36,CONFIG.radius_km); old=ground()+level
    expected=apply_elevation_nudges(grid,old,[op])-level
    actual=apply_elevation_nudges(grid,ground(),plan.overrides['elevation_nudges'])
    np.testing.assert_allclose(actual,expected,rtol=0,atol=5e-10)
    assert edits==before
    assert plan.config.sea_level_m==0 and plan.config.terrain_source_sea_level_m==level


@pytest.mark.parametrize('op', [brush('level'),brush('island'),stroke('terrace'),stroke('coast'),
    stroke('canyon'),stroke('mesa'),stroke('raise',affect='land'),stroke('raise',keep_coast=True)])
def test_non_covariant_edits_are_blocked_even_when_disabled(tmp_path,op):
    with pytest.raises(ValueError,match='needs review'):
        prepare(config(tmp_path),{'elevation_nudges':[{**op,'enabled':False}]},str(tmp_path),capture_inputs=False)


def test_disabled_targets_translate_and_metadata_survives(tmp_path):
    edits={'elevation_nudges':[brush('flatten',id='my-edit',target_m=1400.,enabled=False)],
           'custom_pois':[{'name':'My place'}]}
    plan=prepare(config(tmp_path),edits,str(tmp_path),capture_inputs=False)
    assert plan.overrides['elevation_nudges'][0]['target_m']==400.
    assert not plan.overrides['elevation_nudges'][0]['enabled']
    assert plan.overrides['custom_pois']==edits['custom_pois']


def test_stroke_target_cannot_be_silently_clamped_after_translation(tmp_path):
    with pytest.raises(ValueError,match='outside the supported'):
        prepare(config(tmp_path),{'elevation_nudges':[stroke('flatten',target_m=-12000.)]},str(tmp_path),capture_inputs=False)
    # Historical out-of-range raw values were already clamped by the engine.
    edits={'elevation_nudges':[stroke('flatten',target_m=15000.)]}
    assert prepare(config(tmp_path),edits,str(tmp_path),capture_inputs=False).overrides['elevation_nudges'][0]['target_m']==11000.


@pytest.mark.parametrize('bad',[True,None,np.nan,np.inf])
def test_invalid_datum_is_rejected(tmp_path,bad):
    with pytest.raises(ValueError,match='finite number'):
        prepare(config(tmp_path,bad),{},str(tmp_path),capture_inputs=False)


def saved_world(tmp_path):
    cfg=replace(config(tmp_path),width=180,height=90)
    z=np.linspace(-1000.,4500.,180*90).reshape(90,180); np.save(tmp_path/'source.npy',z)
    write_world_config(str(tmp_path),cfg)
    np.savez(tmp_path/'world_data.npz',elevation=z)
    ops=[brush('flatten',target_m=1300.),brush('protect',protection_scope='terrain',lon=40.)]
    save_world_overrides(str(tmp_path),{'elevation_nudges':ops})
    grid=Grid(cfg.width,cfg.height,cfg.radius_km)
    protection=TerrainProtection.from_world(grid,str(tmp_path),ops); protection.save(str(tmp_path),grid)
    return cfg,protection


def bytes_before(tmp_path):
    return {p.name:p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}


def test_drift_check_includes_source_and_new_files(tmp_path):
    cfg,_=saved_world(tmp_path)
    plan=prepare(cfg,{},str(tmp_path)); plan.verify_inputs(str(tmp_path))
    (tmp_path/'source.npy').write_bytes(b'changed')
    with pytest.raises(ValueError,match='source.npy'):
        plan.verify_inputs(str(tmp_path))


def test_public_rebuild_keeps_inputs_until_commit_and_translates_preservation(tmp_path,monkeypatch):
    import world.override as override
    cfg,protection=saved_world(tmp_path); before=bytes_before(tmp_path)
    class Stop(Exception): pass
    def simulate(ctx):
        assert ctx.cfg.sea_level_m==0 and ctx.cfg.terrain_source_sea_level_m==1000
        assert ctx.overrides_data['elevation_nudges'][0]['target_m']==300.
        np.testing.assert_array_equal(ctx.terrain_protection.values,protection.values-1000.)
        for name,data in before.items(): assert (tmp_path/name).read_bytes()==data
        raise Stop()
    monkeypatch.setattr(override,'_simulate_world',simulate)
    monkeypatch.setattr('world.stage_checkpoint.resume',lambda *_:pytest.fail('must not resume'))
    with pytest.raises(Stop):
        resimulate_with_overrides('legacy',cfg.seed,'balanced',{},output_dir=str(tmp_path),
                                 register=False,migrate_legacy_datum=True)
    for name,data in before.items(): assert (tmp_path/name).read_bytes()==data
    assert not (tmp_path/'terrain_datum_migration.json').exists()


def test_pending_edits_cannot_be_guessed_into_legacy_datum(tmp_path):
    cfg,_=saved_world(tmp_path)
    with pytest.raises(ValueError,match='only the existing'):
        resimulate_with_overrides('legacy',cfg.seed,'balanced',{'elevation_nudges':[brush('delta')]},
                                 output_dir=str(tmp_path),migrate_legacy_datum=True)


@pytest.mark.parametrize('drift',[False,True])
def test_late_cancel_or_changed_inputs_cannot_cross_commit(tmp_path,monkeypatch,drift):
    import world.override as override
    from world.jobs import GenerationCancelled
    cfg,_=saved_world(tmp_path); before=bytes_before(tmp_path); committed=[]
    monkeypatch.setattr(override,'_simulate_world',lambda ctx:None)
    def publish(ctx,sim):
        if drift:
            (tmp_path/'source.npy').write_bytes(b'new authored input')
        ctx.commit_callback()
        pytest.fail('must not cross commit')
    def cancel(): raise GenerationCancelled('injected at last safe boundary')
    monkeypatch.setattr(override,'_publish_world',publish)
    with pytest.raises(ValueError if drift else GenerationCancelled):
        resimulate_with_overrides('legacy',cfg.seed,'balanced',{},output_dir=str(tmp_path),
            register=False,migrate_legacy_datum=True,
            commit_callback=(lambda:committed.append(True)) if drift else cancel)
    assert not committed
    for name,data in before.items():
        if drift and name=='source.npy': continue
        assert (tmp_path/name).read_bytes()==data
    assert not (tmp_path/'terrain_datum_migration.json').exists()


def test_update_offer_explains_unsupported_author_edit_without_hashing_archive(tmp_path,monkeypatch):
    from world.version_update import offer
    from world.config import load_saved_config
    cfg,_=saved_world(tmp_path)
    saved=json.loads((tmp_path/'world_config.json').read_text())
    saved.pop('generator',None)
    # An unstamped saved config is an older world.
    from world.build_stamp import STAMP_FIELD
    saved.pop(STAMP_FIELD,None)
    monkeypatch.setattr('world.terrain_datum_migration._digest',lambda *_:pytest.fail('card must not hash archive'))
    manifest={'seed':cfg.seed,'project_status':'completed'}
    assert offer(str(tmp_path),saved=saved,manifest=manifest)['available']
    save_world_overrides(str(tmp_path),{'elevation_nudges':[stroke('terrace')]})
    result=offer(str(tmp_path),saved=saved,manifest=manifest)
    assert not result['available'] and 'terrace' in result['reason']


@pytest.mark.parametrize('setting,value',[('terrain_complete_world',True),('land_relief','flat')])
def test_mixed_datum_foundations_need_explicit_review(tmp_path,setting,value):
    with pytest.raises(ValueError,match='completed or levelled'):
        prepare(replace(config(tmp_path),**{setting:value}),{},str(tmp_path),capture_inputs=False)


def test_region_terrain_instructions_are_checked_even_if_disabled(tmp_path):
    brief={'id':'region_test','lat':0.,'lon':0.,'radius_km':500.,'text':'lowlands','enabled':False}
    with pytest.raises(ValueError,match='region terrain'):
        prepare(config(tmp_path),{'region_briefs':[brief]},str(tmp_path),capture_inputs=False)


def test_unsupported_runner_stops_before_copying_world(tmp_path,monkeypatch):
    from tests.test_version_update import _Handle
    from world.world_update_job_runners import VersionUpdateSpec, run_version_update
    cfg,_=saved_world(tmp_path)
    save_world_overrides(str(tmp_path),{'elevation_nudges':[stroke('terrace')]})
    monkeypatch.setattr('world.version_update.keep_previous_version',lambda *_a,**_k:pytest.fail('must preflight before copy'))
    monkeypatch.setattr('world.manager.rebuild_index',lambda:None)
    monkeypatch.setattr('world.world_update_job_runners._set_project_status',lambda *_:None)
    handle=_Handle()
    run_version_update(handle,VersionUpdateSpec('legacy',str(tmp_path),cfg.seed,'balanced',
                                              'previous',str(tmp_path/'previous'),'Previous'))
    assert handle.result[0]=='failed' and 'terrace' in handle.result[1]


def test_edits_changed_during_plan_preparation_cannot_become_accepted_baseline(tmp_path,monkeypatch):
    import world.terrain_datum_migration as migration
    cfg,_=saved_world(tmp_path)
    actual_prepare=migration.prepare
    def concurrent_edit(*args,**kwargs):
        save_world_overrides(str(tmp_path),{'elevation_nudges':[brush('flatten',target_m=1900.)]})
        return actual_prepare(*args,**kwargs)
    monkeypatch.setattr(migration,'prepare',concurrent_edit)
    monkeypatch.setattr('world.publication.begin',lambda *_:pytest.fail('must refuse before publication'))
    with pytest.raises(ValueError,match='while preparing'):
        resimulate_with_overrides('legacy',cfg.seed,'balanced',{},output_dir=str(tmp_path),migrate_legacy_datum=True)
    assert json.loads((tmp_path/'overrides.json').read_text())['elevation_nudges'][0]['target_m']==1900.


def test_corrupt_legacy_edits_disable_update_without_breaking_library_or_erasing_edits(tmp_path):
    from world.version_update import offer
    from world.build_stamp import STAMP_FIELD
    cfg,_=saved_world(tmp_path)
    saved=json.loads((tmp_path/'world_config.json').read_text()); saved.pop(STAMP_FIELD,None)
    (tmp_path/'overrides.json').write_text('{broken author edits')
    result=offer(str(tmp_path),saved=saved,manifest={'seed':cfg.seed,'project_status':'completed'})
    assert not result['available'] and 'overrides.json' in result['reason']
    assert (tmp_path/'overrides.json').read_text()=='{broken author edits'
