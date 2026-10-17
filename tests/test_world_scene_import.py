"""World imports reconnect exact identities and publish scenes as one recoverable set."""
import copy
import io
import json
import os
import zipfile
from pathlib import Path
import pytest
from test_scene_links import linked_world, connect
from test_scene_hotspots import pin, save
from world import scene_projects as scenes, scene_hierarchy as hierarchy, scene_hotspots as pins
from world import project_backup as backup, map_documents as docs, world_scene_import as batch
from world.manifest import atomic_write_json


def setup(folder):
    parent=scenes.create('Village');child=scenes.create('Tavern',parent_id=parent['id'])
    for row in [parent,child]:connect(row,folder)
    save(parent,[pin(child)])
    return parent,child


def unlinked(scene):
    # A child starts in its parent's place (scene_inherit); these stay unlinked.
    from world import scene_links as links
    links.save(scene['id'],{'revision':links.read(scene['id'])['revision'],'world_id':''})
    return scene


def imported(result,name):
    return next(scenes.metadata(scenes.resolve(key)) for key in result['scene_ids'] if scenes.metadata(scenes.resolve(key))['name']==name+' (Imported)')


def pack(files):
    target=io.BytesIO()
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,data in files.items():archive.writestr(name,data)
    return target.getvalue()


def change_archive(source,destination,change):
    with zipfile.ZipFile(source) as archive:files={name:archive.read(name) for name in archive.namelist()}
    change(files);destination.write_bytes(pack(files));return str(destination)


def test_internal_parent_hotspot_named_maps_and_external_context(linked_world):
    parent,child=setup(linked_world)
    external=scenes.create('External parent')
    third=scenes.create('Outside branch',parent_id=external['id']);connect(third,linked_world)
    save(child,[pin(external)])
    folder=scenes.resolve(parent['id']);document=docs.read_document(folder,'composition')
    alternate=copy.deepcopy(document);alternate.update(id='alternate',revision=0,name='Night map');docs.save_document(folder,alternate)
    save(parent,[pin(child),{**pin(third),'id':'night','document':'alternate'}],1)
    before={key:docs.read_document(folder,key) for key in ['composition','alternate']}
    source_meta={row['id']:scenes.metadata(scenes.resolve(row['id'])) for row in [parent,child,third]}
    result=backup.import_project_backup(backup.export_project_backup(str(linked_world)),str(linked_world.parent))
    a,b,c=[imported(result,name) for name in ['Village','Tavern','Outside branch']]
    assert b['parent']==hierarchy.reference(a) and not b.get('source_parent')
    assert c.get('parent') is None and c['source_parent']==hierarchy.reference(external)
    assert hierarchy.read(b['id'])['ancestors']==[hierarchy.reference(a)]
    restored=pins.read(a['id'])['pins']
    assert [p['target']['id'] for p in restored]==[b['id'],c['id']]
    assert all(p['available'] and p['source_target'] is None for p in restored)
    outside=pins.read(b['id'])['pins'][0]
    assert outside['target'] is None and outside['source_target']==hierarchy.reference(external)
    assert all(docs.read_document(scenes.resolve(a['id']),key)==value for key,value in before.items())
    assert all(scenes.metadata(scenes.resolve(key))==value for key,value in source_meta.items())
    assert len(scenes.listing()['scenes'])==7
    assert not list(scenes.root().glob(batch.PREFIX+'*'))
    assert not list(scenes.root().glob('scene_*/'+batch.MARKER))
    assert not (linked_world.parent/result['world_id']/batch.MARKER).exists()


def test_identity_mismatch_does_not_reconnect_parent_or_pin(linked_world):
    parent,child=setup(linked_world)
    save(child,[pin(parent)])
    meta=scenes.metadata(scenes.resolve(parent['id']));meta['created_at']+=1
    atomic_write_json(str(scenes.resolve(parent['id'])/'scene.json'),meta)
    result=backup.import_project_backup(backup.export_project_backup(str(linked_world)),str(linked_world.parent))
    b=imported(result,'Tavern')
    assert b.get('parent') is None and b['source_parent']==hierarchy.reference(parent)
    restored=pins.read(b['id'])['pins'][0]
    assert restored['target'] is None and restored['source_target']==hierarchy.reference(parent)


def test_native_atlas_source_survives_linked_world_backup(linked_world):
    from test_atlas_vtt import native_bundle, opened, encoded
    from world import atlas_vtt_import
    data = native_bundle()
    scene = atlas_vtt_import.import_scene(encoded(data), opened(data)[2])
    connect(scene, linked_world)
    original = docs.read_document(scenes.resolve(scene['id']), 'composition')
    result = backup.import_project_backup(backup.export_project_backup(str(linked_world)), str(linked_world.parent))
    restored = imported(result, 'Vault cave')
    assert atlas_vtt_import.read(scenes.resolve(restored['id']))['archive'] == encoded(data)
    assert docs.read_document(scenes.resolve(restored['id']), 'composition') == original
    assert restored['link']['world_id'] == result['world_id']


def test_table_state_rebinds_only_the_exact_world_carried_by_its_backup(linked_world):
    from world import tabletop
    from test_tabletop import act
    scene = scenes.create('At the table'); connect(scene, linked_world)
    scope = dict(id=linked_world.name, created_at=123)
    act(scene['id'], 'token', token=dict(name='Traveller', label='Traveller', source='characters:Traveller', source_world=scope))
    value = tabletop.read_folder(scenes.resolve(scene['id']))
    value['maps']['composition@0'].update(campaign='campaign_kept', campaign_world=scope)
    tabletop._write(scenes.resolve(scene['id']), value)
    result = backup.import_project_backup(backup.export_project_backup(str(linked_world)), str(linked_world.parent))
    restored = imported(result, 'At the table')
    state = tabletop.read(restored['id'])['state']
    assert state['campaign'] == 'campaign_kept'
    assert state['campaign_world'] == dict(id=result['world_id'], created_at=123)
    assert state['tokens'][0]['source'] == 'characters:Traveller'
    assert state['tokens'][0]['source_world'] == state['campaign_world']
    assert tabletop.read(scene['id'])['state']['campaign_world'] == scope


@pytest.mark.parametrize('fault',['identity','cycle','self-hotspot','corrupt-document'])
def test_invalid_scene_sets_publish_nothing(linked_world,tmp_path,fault):
    parent,child=setup(linked_world)
    source=backup.export_project_backup(str(linked_world))
    def alter(files):
        name='project/linked_scenes/'+parent['id']+'.atlas-scene'
        with zipfile.ZipFile(io.BytesIO(files[name])) as archive:nested={n:archive.read(n) for n in archive.namelist()}
        meta=json.loads(nested['scene.json'])
        if fault=='identity':meta['id']=child['id']
        elif fault=='cycle':meta['parent']=hierarchy.reference(child)
        elif fault=='self-hotspot':
            value=json.loads(nested['hotspots.json']);value['pins'][0]['target']=hierarchy.reference(parent);nested['hotspots.json']=json.dumps(value).encode()
        else:nested[next(n for n in nested if n.startswith('map_documents/snapshot-'))]=b'{}'
        nested['scene.json']=json.dumps(meta).encode();files[name]=pack(nested)
    archive=change_archive(source,tmp_path/'damaged.atlas',alter)
    with pytest.raises(ValueError):backup.import_project_backup(archive,str(linked_world.parent))
    assert len(scenes.listing()['scenes'])==2
    assert list(linked_world.parent.iterdir())==[linked_world]


def test_capacity_is_checked_for_the_complete_set(linked_world):
    setup(linked_world);archive=backup.export_project_backup(str(linked_world))
    for i in range(97):(scenes.root()/('scene_'+f'{i:032x}')).mkdir()
    with pytest.raises(ValueError,match='100 active'):backup.import_project_backup(archive,str(linked_world.parent))
    assert len(list(scenes.root().glob('scene_*')))==99
    assert list(linked_world.parent.iterdir())==[linked_world]


class Crash(BaseException):pass


@pytest.mark.parametrize('crash',[False,True])
def test_mid_scene_publication_rolls_back_on_error_or_next_listing(linked_world,monkeypatch,crash):
    setup(linked_world);archive=backup.export_project_backup(str(linked_world));rename=os.rename;calls=0
    def fail(source,destination):
        nonlocal calls
        source=Path(source)
        if source.name.startswith('scene_') and source.parent.name=='ready' and source.parent.parent.name.startswith(batch.PREFIX):
            calls+=1
            if calls==2:raise Crash() if crash else OSError('disk full')
        return rename(source,destination)
    monkeypatch.setattr(os,'rename',fail)
    with pytest.raises(Crash if crash else OSError):backup.import_project_backup(archive,str(linked_world.parent))
    if crash:assert len(list(scenes.root().glob('scene_*')))==3
    assert len(scenes.listing()['scenes'])==2
    assert list(linked_world.parent.iterdir())==[linked_world]
    assert not list(scenes.root().glob(batch.PREFIX+'*'))


@pytest.mark.parametrize('after_publish',[False,True])
def test_world_publication_is_the_durable_commit_point(linked_world,monkeypatch,after_publish):
    setup(linked_world);archive=backup.export_project_backup(str(linked_world));replace=backup.os.replace
    def interrupt(source,destination):
        # The staged import becomes a Library world (named for it, not world_<hex>).
        if Path(source).name.startswith('.import-') and not Path(destination).name.startswith('.'):
            if after_publish:replace(source,destination)
            raise Crash()
        return replace(source,destination)
    monkeypatch.setattr(backup.os,'replace',interrupt)
    with pytest.raises(Crash):backup.import_project_backup(archive,str(linked_world.parent))
    inventory=scenes.listing()['scenes']
    assert len(inventory)==(4 if after_publish else 2)
    assert len(list(linked_world.parent.iterdir()))==(2 if after_publish else 1)
    if after_publish:
        copied=next(row for row in inventory if row['name']=='Village (Imported)')
        assert pins.read(copied['id'])['pins'][0]['available']
    assert not list(scenes.root().glob(batch.PREFIX+'*'))
    assert not list(scenes.root().glob('scene_*/'+batch.MARKER))


def test_recovery_does_not_delete_unowned_scene(linked_world,monkeypatch):
    parent,child=setup(linked_world);archive=backup.export_project_backup(str(linked_world));rename=os.rename;calls=0
    def fail(source,destination):
        nonlocal calls
        source=Path(source)
        if source.name.startswith('scene_') and source.parent.name=='ready' and source.parent.parent.name.startswith(batch.PREFIX):
            calls+=1
            if calls==2:raise Crash()
        return rename(source,destination)
    monkeypatch.setattr(os,'rename',fail)
    with pytest.raises(Crash):backup.import_project_backup(archive,str(linked_world.parent))
    published=next(folder for folder in scenes.root().glob('scene_*') if folder.name not in [parent['id'],child['id']])
    (published/batch.MARKER).unlink()
    with pytest.raises(ValueError,match='ownership'):scenes.listing()
    assert published.exists() and scenes.resolve(parent['id']).exists()


def test_old_world_backups_without_scene_inventory_still_import(linked_world,tmp_path):
    source=backup.export_project_backup(str(linked_world))
    def old(files):
        value=json.loads(files['atlas-project.json']);value.pop('linked_scenes');files['atlas-project.json']=json.dumps(value).encode()
    archive=change_archive(source,tmp_path/'old.atlas',old)
    result=backup.import_project_backup(archive,str(linked_world.parent))
    assert not result['scene_ids']
    assert (linked_world.parent/result['world_id']/'world_data.npz').read_bytes()==b'unchanged scientific archive'


def test_interrupted_committed_cleanup_is_idempotent(linked_world,monkeypatch):
    setup(linked_world);archive=backup.export_project_backup(str(linked_world));unlink=Path.unlink;calls=0
    def interrupt(path,*args,**kwargs):
        nonlocal calls
        if path.name==batch.MARKER and path.parent.name.startswith('scene_'):
            calls+=1
            if calls==2:raise Crash()
        return unlink(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',interrupt)
    with pytest.raises(Crash):backup.import_project_backup(archive,str(linked_world.parent))
    assert len(scenes.listing()['scenes'])==4
    assert len(scenes.listing()['scenes'])==4
    assert not list(scenes.root().glob(batch.PREFIX+'*'))
    assert not list(scenes.root().glob('scene_*/'+batch.MARKER))


@pytest.mark.parametrize('field,value',[
    ('world_directory','../worlds'),('world_directory','scenes'),('world_stage','../victim'),
    ('world_id','../victim'),('ids',['../victim']),('phase','garbage')])
def test_invalid_recovery_records_cannot_touch_other_paths(linked_world,field,value):
    parent,_=setup(linked_world);staged=scenes.root()/(batch.PREFIX+'test');staged.mkdir()
    record=dict(phase='pending',ids=[parent['id']],world_directory='worlds',world_id='world_'+'0'*12,world_stage='.import-test')
    record[field]=value;atomic_write_json(str(staged/'transaction.json'),record)
    with pytest.raises(ValueError,match='record'):scenes.listing()
    assert scenes.resolve(parent['id']).is_dir() and linked_world.is_dir()


def test_an_unlinked_scene_nested_in_a_linked_one_travels_with_the_world(linked_world):
    village=scenes.create('Village');connect(village,linked_world)
    tavern=unlinked(scenes.create('Tavern',parent_id=village['id']))
    cellar=unlinked(scenes.create('Cellar',parent_id=tavern['id']))
    loose=scenes.create('Loose sketch')
    exported=backup.export_project_backup(str(linked_world))
    with zipfile.ZipFile(exported) as archive:
        meta=json.loads(archive.read('atlas-project.json'))
    assert sorted(meta['linked_scenes'])==sorted(row['id']+'.atlas-scene' for row in [village,tavern,cellar])
    assert meta['descendant_scenes']==sorted(row['id']+'.atlas-scene' for row in [tavern,cellar])
    result=backup.import_project_backup(exported,str(linked_world.parent))
    a,b,c=[imported(result,name) for name in ['Village','Tavern','Cellar']]
    assert b['parent']==hierarchy.reference(a) and c['parent']==hierarchy.reference(b)
    # Nested scenes come back as they left: under their parent, linked to nothing.
    assert a.get('link') and not b.get('link') and not c.get('link')
    assert loose['id']+'.atlas-scene' not in meta['linked_scenes']


@pytest.mark.parametrize('tamper,message',[
    (lambda meta,top,child: meta.update(descendant_scenes=[]),'has no world link'),
    (lambda meta,top,child: meta.update(descendant_scenes=[top,child]),'must sit under a scene'),
    (lambda meta,top,child: meta.update(descendant_scenes=['scene_'+'0'*32+'.atlas-scene']),'Invalid nested scene inventory'),
])
def test_a_backup_cannot_smuggle_an_unlinked_scene(linked_world,tmp_path,tamper,message):
    village=scenes.create('Village');connect(village,linked_world)
    tavern=unlinked(scenes.create('Tavern',parent_id=village['id']))
    top,child=village['id']+'.atlas-scene',tavern['id']+'.atlas-scene'
    def change(files):
        meta=json.loads(files['atlas-project.json']);tamper(meta,top,child)
        files['atlas-project.json']=json.dumps(meta).encode()
    source=change_archive(backup.export_project_backup(str(linked_world)),tmp_path/'forged.cartovox',change)
    before=len(scenes.listing()['scenes'])
    with pytest.raises(ValueError,match=message):
        backup.import_project_backup(source,str(linked_world.parent))
    assert len(scenes.listing()['scenes'])==before


def second_world(linked_world, identifier='world_other', created=456):
    folder=linked_world.parent/identifier;folder.mkdir()
    atomic_write_json(str(folder/'world.json'),{'id':identifier,'name':'Neighbour','created_at':created,
        'active_revision':'r0001','project_status':'completed'})
    atomic_write_json(str(folder/'world_summary.json'),{'planet':{'name':'Neighbour'}})
    (folder/'world_data.npz').write_bytes(b'other archive')
    atomic_write_json(str(folder/'regional_projects.json'),{'projects':[
        {'id':'region_keep','title':'Far district','center':{'lat':0,'lon':0}}]})
    atomic_write_json(str(folder/'world_features.geojson'),{'features':[
        {'type':'Feature','geometry':{'type':'Point','coordinates':[0,0]},
         'properties':{'id':'town_far','name':'Far Keep','kind':'settlement'}}]})
    return folder


def test_a_nested_scene_linked_to_another_world_travels_and_is_linked_again(linked_world):
    other=second_world(linked_world)
    village=scenes.create('Village');connect(village,linked_world)
    tower=scenes.create('Tower',parent_id=village['id']);connect(tower,other)
    vault=unlinked(scenes.create('Vault',parent_id=tower['id']))
    exported=backup.export_project_backup(str(linked_world))
    with zipfile.ZipFile(exported) as archive:
        meta=json.loads(archive.read('atlas-project.json'))
    ids=lambda *rows:sorted(row['id']+'.atlas-scene' for row in rows)
    assert sorted(meta['linked_scenes'])==ids(village,tower,vault)
    assert meta['other_world_scenes']==ids(tower) and meta['descendant_scenes']==ids(vault)
    result=backup.import_project_backup(exported,str(linked_world.parent))
    a,b,c=[imported(result,name) for name in ['Village','Tower','Vault']]
    assert b['parent']==hierarchy.reference(a) and c['parent']==hierarchy.reference(b)
    assert a['link']['world_id']==result['world_id']
    # The other world is in this library: the tower is linked to it again.
    assert b['link']['world_id']=='world_other' and b['link']['world_created_at']==456
    assert b['link']['region_id']=='region_keep' and not b.get('source_link')
    from world import scene_links as links
    assert links.read(b['id'])['status']=='linked'
    assert not c.get('link')


def test_a_scene_linked_to_a_world_not_in_the_library_arrives_unlinked(linked_world):
    other=second_world(linked_world)
    village=scenes.create('Village');connect(village,linked_world)
    tower=scenes.create('Tower',parent_id=village['id']);connect(tower,other)
    exported=backup.export_project_backup(str(linked_world))
    manifest=json.loads((other/'world.json').read_text());manifest['created_at']=789
    atomic_write_json(str(other/'world.json'),manifest)
    result=backup.import_project_backup(exported,str(linked_world.parent))
    b=imported(result,'Tower')
    # A world with that id but another creation time is not the same world.
    assert not b.get('link') and b['source_link']['world_id']=='world_other'
    assert b['parent']==hierarchy.reference(imported(result,'Village'))


@pytest.mark.parametrize('tamper,message',[
    (lambda meta,top,child: meta.update(other_world_scenes=[top]),'linked to another world must sit under'),
    (lambda meta,top,child: meta.update(other_world_scenes=[]),'belongs to a different world'),
    (lambda meta,top,child: meta.update(other_world_scenes=[child],descendant_scenes=[child]),'Invalid other-world scene inventory'),
])
def test_a_backup_cannot_pass_off_a_scene_as_linked_elsewhere(linked_world,tmp_path,tamper,message):
    other=second_world(linked_world)
    village=scenes.create('Village');connect(village,linked_world)
    tower=scenes.create('Tower',parent_id=village['id']);connect(tower,other)
    top,child=village['id']+'.atlas-scene',tower['id']+'.atlas-scene'
    def change(files):
        meta=json.loads(files['atlas-project.json']);tamper(meta,top,child)
        files['atlas-project.json']=json.dumps(meta).encode()
    source=change_archive(backup.export_project_backup(str(linked_world)),tmp_path/'forged.cartovox',change)
    before=len(scenes.listing()['scenes'])
    with pytest.raises(ValueError,match=message):
        backup.import_project_backup(source,str(linked_world.parent))
    assert len(scenes.listing()['scenes'])==before
