"""Portable saved worlds preserve numerical rivers, peoples and authored canon."""
import dataclasses
import io
import json
from pathlib import Path
import zipfile

import numpy as np
import pytest

from world import terrain_snapshot, world_reproduction as reproduction
from world.config import CONFIG
from world.manifest import read_json


@pytest.fixture(scope='module')
def original(tmp_path_factory):
    from generate import build_world
    from world.lore_override import save_lore_overrides, reapply_to_world
    root=tmp_path_factory.mktemp('reproduced-world')
    cfg=dataclasses.replace(CONFIG,seed=991,width=180,height=90,out_dir=str(root),
        moisture_iterations=40,current_iterations=60,erosion_passes=1,
        n_cradles=4,n_secondary=6,n_towns=24,plate_width_world=600,
        plate_width_continent=600,plate_width_region=600,atlas_supersample=1)
    build_world(cfg,atlas_enabled=False,prepare_deferred_atlas=True)
    save_lore_overrides(str(root),{'renames':{'cities':{'C1':'Silver Gate'}},
        'settlements':{'C1':{'history':'Tester canon: the river treaty was signed here.',
                              'notes':'Do not reroll this settlement.'}}})
    reapply_to_world(str(root),strict=True)
    return root, cfg


def signature(root):
    keys=('world_data.npz','world_lore.json','world_lore.generated.json',
          'world_names.generated.json','hydrology_graph.json','atlas_source.json',
          'lore_overrides.json','name_registry.json')
    return {key:(root/key).read_bytes() for key in keys if (root/key).exists()}


def test_portable_world_import_rebuild_and_repeat_are_exact(original,tmp_path):
    from generate import build_world
    from world.import_workshop import prepare_generation, inspect
    from world.override import resimulate_with_overrides
    source, cfg=original
    expected=signature(source)
    payload=terrain_snapshot.capture(str(source),preserve_world=True)
    report=inspect(payload,'rebuild.npz')
    assert report['preserved_world'] is True
    prepared=prepare_generation(payload,'rebuild.npz',sea_level=0,preserve_world=True)
    assert prepared['world_reproduction']
    target=tmp_path/'imported'; target.mkdir()
    (target/'source.npz').write_bytes(prepared['data'])
    restored=reproduction.restore(str(target),prepared['world_reproduction'],terrain_filename='source.npz')
    assert reproduction.enabled(str(target))
    build_world(restored,atlas_enabled=False)
    assert signature(target)==expected
    resimulate_with_overrides('recreated',991,'balanced',{},output_dir=str(target),register=False,
        name_continuity=True,reuse_checkpoint=False,log_callback=lambda *_:None)
    assert signature(target)==expected
    assert (target/'01_relief.png').exists() and (target/'12_civilisation.png').exists()
    assert (target/'realm_handbooks.zip').exists()
    assert (target/'codex'/'_generated').is_dir()
    assert (target/'WORLDBOOK.md').read_bytes() == (source/'WORLDBOOK.md').read_bytes()
    assert (target/'vectors_bundle.zip').read_bytes() == (source/'vectors_bundle.zip').read_bytes()
    for asset in (source/'city_plans').glob('*.webp'):
        assert (target/'city_plans'/asset.name).read_bytes()==asset.read_bytes()
    for asset in (source/'arms').glob('*.svg'):
        assert (target/'arms'/asset.name).read_bytes()==asset.read_bytes()
    assert 'Silver Gate' in (target/'world_summary.json').read_text()


def test_in_place_preservation_and_explicit_terrain_only_release(original,tmp_path):
    import shutil
    from world.override import resimulate_with_overrides
    source,cfg=original
    target=tmp_path/'saved'; shutil.copytree(source,target)
    cfg=dataclasses.replace(cfg,out_dir=str(target))
    config=read_json(str(target/'world_config.json'),{}); config['out_dir']=str(target)
    (target/'world_config.json').write_text(json.dumps(config))
    expected=signature(target)
    terrain_snapshot.install(str(target),terrain_snapshot.capture(str(target)),hold=True)
    # Holding in place keeps no second copy of the world inside its foundation.
    with np.load(target/terrain_snapshot.FILENAME,allow_pickle=False) as foundation:
        assert reproduction.MEMBER not in foundation.files
    resimulate_with_overrides('saved',991,'balanced',{},output_dir=str(target),register=False,
        reuse_checkpoint=False,log_callback=lambda *_:None)
    assert signature(target)==expected
    # Later author text is current canon, rather than the original exported text.
    from world.lore_override import get_lore_overrides, save_lore_overrides, reapply_to_world
    author=get_lore_overrides(str(target))
    author['renames']['cities']['C1']='Treaty Harbour'
    save_lore_overrides(str(target),author)
    reapply_to_world(str(target),strict=True)
    expected=signature(target)
    resimulate_with_overrides('saved',991,'balanced',{},output_dir=str(target),register=False,
        reuse_checkpoint=False,log_callback=lambda *_:None)
    assert signature(target)==expected
    with pytest.raises(ValueError,match='preserving its rivers'):
        resimulate_with_overrides('saved',991,'balanced',{'elevation_nudges':[
            {'lat':0,'lon':20,'radius_km':100,'delta_m':50}]},output_dir=str(target),register=False)
    assert signature(target)==expected
    terrain_snapshot.install(str(target),terrain_snapshot.capture(str(target),preserve_world=False))
    assert not reproduction.enabled(str(target))


def test_held_world_refuses_sculpt_and_settings_before_any_job(original,tmp_path):
    import shutil
    from studio_routes import jobs
    from test_studio_job_routes import Launcher
    source,_=original
    target=tmp_path/'held'; shutil.copytree(source,target)
    (target/'world.json').write_text(json.dumps({'id':'held','seed':991,'active_revision':'r1'}))
    terrain_snapshot.install(str(target),terrain_snapshot.capture(str(target)),hold=True)
    launcher=Launcher();context={'launch':launcher}
    nudge={'elevation_nudges':[{'lat':0,'lon':20,'radius_km':100,'delta_m':50}]}
    sculpt=jobs.post_resimulate('held',str(target),{'overrides':nudge},context)
    erosion=jobs.post_erosion_accept('held',str(target),{'settings':{}},context)
    assert sculpt.status==erosion.status==409 and sculpt.body['reason']=='held_world'
    assert 'Keep terrain only' in erosion.body['error'] and launcher.launches==[]
    # An unchanged redraw (a recovery or an empty Apply) still runs.
    assert jobs.post_resimulate('held',str(target),{},context).status==200
    assert len(launcher.launches)==1


def test_terrain_only_import_explicitly_releases_saved_features(original):
    from world.import_workshop import prepare_generation
    source,_=original
    payload=terrain_snapshot.capture(str(source),preserve_world=True)
    prepared=prepare_generation(payload,'rebuild.npz',sea_level=0,preserve_world=False)
    assert 'world_reproduction' not in prepared
    with np.load(io.BytesIO(prepared['data']),allow_pickle=False) as fields:
        assert reproduction.MEMBER not in fields.files


def test_world_without_optional_atlas_source_can_be_preserved(original,tmp_path):
    import shutil
    from world.override import resimulate_with_overrides
    source,_=original
    target=tmp_path/'no-atlas'; shutil.copytree(source,target)
    (target/'atlas_source.json').unlink()
    expected=signature(target)
    terrain_snapshot.install(str(target),terrain_snapshot.capture(str(target)),hold=True)
    resimulate_with_overrides('saved',991,'balanced',{},output_dir=str(target),register=False,
        reuse_checkpoint=False,log_callback=lambda *_:None)
    actual=signature(target)
    assert all(actual[key]==value for key,value in expected.items())
    assert read_json(str(target/'atlas_source.json'),{})['civilization']['cradles']


def test_cancel_before_redraw_keeps_completed_world(original,tmp_path):
    import shutil
    from world.override import resimulate_with_overrides
    from world.jobs import GenerationCancelled
    source,_=original
    target=tmp_path/'cancel'; shutil.copytree(source,target)
    terrain_snapshot.install(str(target),terrain_snapshot.capture(str(target)),hold=True)
    expected=signature(target)
    def cancel():
        raise GenerationCancelled('Tester cancelled')
    with pytest.raises(GenerationCancelled):
        resimulate_with_overrides('saved',991,'balanced',{},output_dir=str(target),register=False,
            cancel_callback=cancel,log_callback=lambda *_:None)
    assert signature(target)==expected


def test_restored_config_cannot_reference_sender_files(original,tmp_path):
    source,_=original
    records=reproduction.unpack(reproduction.pack(str(source)))
    config=json.loads(records['world_config.json'])
    for key in config:
        if key.endswith('_path'):
            config[key]='/sender/private/source'
    records['world_config.json']=json.dumps(config).encode()
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as archive:
        for name,data in records.items():
            archive.writestr(name,data)
    target=tmp_path/'safe'; target.mkdir()
    cfg=reproduction.restore(str(target),output.getvalue(),terrain_filename='local.npz')
    assert cfg.terrain_heightmap_path=='local.npz'
    assert all(not value for key,value in dataclasses.asdict(cfg).items()
               if key.endswith('_path') and key!='terrain_heightmap_path')
    from world.build_stamp import read_stamp
    assert read_stamp(read_json(str(target/'world_config.json'),{})) == read_stamp(config)


def test_current_world_recipe_restores_the_same_records(original,tmp_path):
    import base64
    from generate import build_world
    from world.world_recipe import build_recipe, normalise_recipe
    from world.import_workshop import prepare_generation
    source,_=original
    exported=build_recipe(str(source),current_terrain=True)
    checked=normalise_recipe(json.dumps(exported))
    assert not checked['problems']
    upload=checked['recipe']['terrain_import']
    assert upload['interpretation']['preserve_world'] is True
    payload=base64.b64decode(upload['data_url'].split(',',1)[1])
    prepared=prepare_generation(payload,upload['name'],sea_level=0,
        preserve_world=upload['interpretation']['preserve_world'])
    target=tmp_path/'recipe'; target.mkdir()
    (target/'local.npz').write_bytes(prepared['data'])
    cfg=reproduction.restore(str(target),prepared['world_reproduction'],terrain_filename='local.npz')
    build_world(cfg,atlas_enabled=False)
    assert signature(target)==signature(source)


def test_redraw_keeps_the_original_stamp_and_the_update_offer(original,tmp_path):
    from generate import build_world
    from world.build_stamp import STAMP_FIELD, current_stamp
    from world.version_update import offer
    source,_=original
    records=reproduction.unpack(reproduction.pack(str(source)))
    config=json.loads(records['world_config.json'])
    old=dict(current_stamp(),generator_epoch=1,release='Test old build')
    config[STAMP_FIELD]=old
    records['world_config.json']=json.dumps(config).encode()
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as archive:
        for name,data in records.items():
            archive.writestr(name,data)
    target=tmp_path/'updated'; target.mkdir()
    cfg=reproduction.restore(str(target),output.getvalue(),terrain_filename='local.npz')
    assert offer(str(target),manifest={'id':'updated','project_status':'completed'})['available']
    build_world(cfg,atlas_enabled=False)
    assert read_json(str(target/'world_config.json'),{})[STAMP_FIELD]==old
    # A redraw keeps the old build's simulation, so the update stays offered.
    assert offer(str(target),manifest={'id':'updated','project_status':'completed'})['available']
    assert signature(target)==signature(source)


def test_recreated_world_can_render_a_new_illustrated_atlas(original,tmp_path):
    from generate import build_world
    source,_=original
    target=tmp_path/'atlas'; target.mkdir()
    cfg=reproduction.restore(str(target),reproduction.pack(str(source)),terrain_filename='local.npz')
    result=build_world(cfg,atlas_enabled=True,atlas_plan={
        'quality':'draft','label_output':'unlabelled','include_world':True,
        'include_continents':False,'include_regions':False,'world_format':'projected'})
    assert result['atlas_render']['completed_count']==1
    assert result['atlas_plates'] and all((target/row['path']).is_file() for row in result['atlas_plates'])
    assert signature(target)==signature(source)


def test_terrain_rebuild_keeps_separately_added_atlas_areas(original,tmp_path):
    import shutil
    from world.deferred_atlas import render_saved_atlas_variants
    from world.override import resimulate_with_overrides
    source, cfg = original
    target = tmp_path / 'authored-atlas'
    shutil.copytree(source, target)
    config = read_json(str(target / 'world_config.json'))
    config.update(out_dir=str(target), plate_width_world=420,
                  plate_width_continent=420, plate_width_region=420)
    (target / 'world_config.json').write_text(json.dumps(config))
    for index, bounds in enumerate(([-20, 20, -80, 20], [-10, 30, 10, 90])):
        render_saved_atlas_variants(str(target), label_output='both', atlas_options=dict(
            include_world=False, include_continents=False, include_regions=True,
            region_plates='rectangle', region_bounds=bounds, region_title=f'Authored coast {index}'))
    before = read_json(str(target / 'world_summary.json'))
    custom = {row['file'] for row in before['atlas_plates'] if row.get('custom_bounds')}
    assert len(custom) == 4
    resimulate_with_overrides('authored-atlas', cfg.seed, 'balanced', {}, output_dir=str(target),
        register=False, name_continuity=True, reuse_checkpoint=False, log_callback=lambda *_: None)
    after = read_json(str(target / 'world_summary.json'))
    kept = [row for row in after['atlas_plates'] if row.get('custom_bounds')]
    assert {row['file'] for row in kept} == custom
    assert all((target / row['path']).is_file() for row in kept)


def test_full_data_must_match_the_reviewed_ground(original):
    source,_=original
    payload=reproduction.pack(str(source))
    with np.load(source/'world_data.npz') as arrays:
        with pytest.raises(ValueError,match='do not match'):
            reproduction.unpack(payload,elevation=arrays['elevation']+1,land=arrays['land'])


@pytest.mark.parametrize('name',['../world_config.json','/world_config.json','codex/evil.html','world_reproduction.json'])
def test_bundle_rejects_arbitrary_files_before_writing(name):
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as archive:
        archive.writestr(name,b'{}')
    with pytest.raises(ValueError,match='inventory'):
        reproduction.unpack(output.getvalue())
