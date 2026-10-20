"""Collection identity, independent edition draws and lossless edited-world archives."""
import io
import json
from pathlib import Path
import shutil
import zipfile

from PIL import Image
import pytest

from professionalization_world import build_professionalization_world, WORLD_ID
from test_world_reproduction import original as simulated_world
from world import world_collection as cards
from world.manifest import atomic_write_json, load_manifest, update_manifest, record_revision


@pytest.fixture
def saved(tmp_path,monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(tmp_path))
    directory=build_professionalization_world(tmp_path/'worlds')
    record_revision(str(directory),kind='generation',label='Collection fixture')
    return directory


def retained(directory):
    return {name:info['sha256'] for name,info in cards.inventory(directory)[0].items()}


@pytest.mark.parametrize('valid', [True, False])
def test_pre_journal_archive_marker_from_older_writer_is_recovered_safely(saved,valid):
    card=cards.ensure(saved);expected=retained(saved)
    owner=saved.parent/('.collection-'+card['id']+'.owner')
    atomic_write_json(str(owner),dict(card_id=card['id'] if valid else 'unrelated',token='a'*32))
    package=cards.card_folder(card['id'])/'archive-unreferenced.cartovox'
    package.write_bytes(b'Keep this older recovery package')
    result=cards.listing()
    assert bool(result['damaged']) is not valid
    assert owner.exists() is not valid
    assert retained(saved)==expected and package.read_bytes()==b'Keep this older recovery package'
    if valid:
        cards.archive(card['id']);cards.restore(card['id'])
        assert retained(saved)==expected


def test_mismatched_folder_identity_is_rejected_before_archiving(saved):
    card=cards.ensure(saved)
    manifest=load_manifest(str(saved))
    atomic_write_json(str(saved/'world.json'),dict(manifest,id='original-folder-name'))
    before=retained(saved)
    with pytest.raises(ValueError,match='identity does not match'):
        cards.archive(card['id'])
    assert saved.is_dir() and retained(saved)==before
    assert cards.read(card['id'])['archive'] is None


def test_edited_world_archive_restore_and_portable_backup(saved,tmp_path):
    for name in ['codex/author.md','writing/manuscript.json','campaigns.json','chronicle.json',
                 'overrides.json','unknown/future-version.data','renders/my-only-export/portrait.png']:
        path=saved/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(('Authored content for '+name).encode())
    cache=saved/'.render-cache'/'evictable.bin';cache.parent.mkdir();cache.write_bytes(b'x'*2_000_000)
    card=cards.ensure(saved,stats={'continent_count':3,'highest_peak_m':8000})
    expected=retained(saved)
    preview=cards.archive(card['id'],prepare_only=True)
    assert saved.exists() and preview['archive']['saved_bytes']>1_000_000
    archive=cards.archive(card['id'])
    assert archive['state']=='archived' and not saved.exists()
    assert cards.listing()['cards'][0]['id']==card['id']
    package=cards.archive_file(archive)
    # The package also remains a normal portable CartoVox project backup.
    from world.project_backup import import_project_backup
    elsewhere=tmp_path/'portable'/'worlds';elsewhere.mkdir(parents=True)
    imported=elsewhere/import_project_backup(str(package),str(elsewhere))['world_id']
    assert (imported/'unknown/future-version.data').read_bytes()==b'Authored content for unknown/future-version.data'
    cards.favorite(card['id'],True)
    restored=cards.restore(card['id'])
    assert restored['state']=='active' and saved.exists()
    # Favourite is the only project preference changed while it was archived.
    actual=retained(saved)
    assert {k:v for k,v in actual.items() if k!='project/world.json'}=={k:v for k,v in expected.items() if k!='project/world.json'}
    assert load_manifest(str(saved))['is_favorite'] is True
    assert not cache.exists() and not package.exists()
    assert cards.listing()['cards'][0]['is_favorite'] is True
    assert cards.ensure(saved)['id']==card['id']


@pytest.mark.parametrize('roll,edition',[(0,'mythic'),(1,'legendary'),(10,'legendary'),(11,'rare'),(110,'rare'),(111,'uncommon'),(2110,'uncommon'),(2111,'common'),(9999,'common')])
def test_discovery_odds_are_independent_and_drawn_exactly_once(saved,monkeypatch,roll,edition):
    seed=load_manifest(str(saved))['seed']
    ticket=cards.issue_ticket(seed)
    update_manifest(str(saved),{'collection_discovery':ticket})
    calls=[]
    monkeypatch.setattr(cards.secrets,'randbelow',lambda size:calls.append(size) or roll)
    first=cards.ensure(saved)
    assert first['edition']==edition and calls==[10000]
    assert cards.ensure(saved)['id']==first['id'] and calls==[10000]
    # Losing the project marker does not erase the independently saved draw.
    (saved/cards.MARKER).unlink()
    assert cards.ensure(saved)['id']==first['id'] and calls==[10000]
    cards.archive(first['id']);cards.restore(first['id'])
    assert cards.ensure(saved)['edition']==edition and calls==[10000]


def test_same_seed_cannot_reproduce_a_rare_edition(saved,tmp_path,monkeypatch):
    seed=load_manifest(str(saved))['seed']
    update_manifest(str(saved),{'collection_discovery':cards.issue_ticket(seed)})
    monkeypatch.setattr(cards.secrets,'randbelow',lambda _:0)
    rare=cards.ensure(saved)
    second=build_professionalization_world(saved.parent,world_id='second-world')
    record_revision(str(second),kind='generation',label='Seed copy')
    update_manifest(str(second),{'id':second.name,'seed':seed})
    standard=cards.ensure(second)
    assert rare['edition']=='mythic' and standard['edition']=='standard'
    assert rare['id']!=standard['id']
    # Copying a rare project carries its original receipt, not another draw.
    copy=saved.parent/'imported-copy';shutil.copytree(saved,copy)
    update_manifest(str(copy),{'id':copy.name})
    assert cards.ensure(copy)['id']==rare['id']
    assert cards.read(rare['id'])['world_id']==saved.name
    cards.archive(rare['id'])
    assert cards.ensure(copy)['world_id']==saved.name
    assert cards.read(rare['id'])['state']=='archived'


def test_exported_card_is_a_real_image_with_persistent_receipt(saved):
    card=cards.ensure(saved)
    receipt=cards.read(card['id'])
    artwork=cards.card_image(card['id'])
    assert cards.card_image(card['id'])==artwork
    assert cards.read(card['id'])==receipt
    with Image.open(io.BytesIO(artwork)) as image:
        assert image.size==(800,1080) and image.format=='PNG'
    assert (cards.card_folder(card['id'])/'thumbnail.png').is_file()
    cards.archive(card['id'])
    assert cards.card_image(card['id']).startswith(b'\x89PNG')


@pytest.mark.parametrize('edition', list(cards.COLORS))
@pytest.mark.parametrize('name', ['The Northern Kingdoms and Their Outlying Isles', 'W'*240])
def test_card_artwork_keeps_map_edges_and_text_inside_frame(tmp_path,monkeypatch,edition,name):
    from PIL import ImageDraw
    from world.collection_artwork import render_card
    source=Image.new('RGB',(300,60),'#123456')
    source.paste((255,0,255),(0,0,12,60))
    source.paste((0,255,255),(288,0,300,60))
    thumbnail=tmp_path/'wide-map.png';source.save(thumbnail)
    identifier='card_'+'a'*32
    card=dict(id=identifier,name=name,edition=edition,seed=2147483647,origin='imported',
              traits=[dict(label=label,value=value,unit=unit) for label,value,unit in
                      [('Continents',8,''),('Islands',46,''),('Land',29.0,'%'),('Highest peak',10746,' m')]])
    drawn=[]
    original=ImageDraw.ImageDraw.text
    def track_text(draw,xy,text,*args,**kwargs):
        bounds=draw.textbbox(xy,text,font=kwargs.get('font'))
        assert 34<=bounds[0]<bounds[2]<=766 and 34<=bounds[1]<bounds[3]<=1045,(text,bounds)
        for previous,box in drawn:
            assert bounds[2]<=box[0] or bounds[0]>=box[2] or bounds[3]<=box[1] or bounds[1]>=box[3],(previous,text)
        drawn.append((text,bounds))
        return original(draw,xy,text,*args,**kwargs)
    monkeypatch.setattr(ImageDraw.ImageDraw,'text',track_text)
    with Image.open(io.BytesIO(render_card(card,thumbnail))) as image:
        colors={color:count for count,color in image.getcolors(800*1080)}
        assert colors.get((255,0,255),0)>20 and colors.get((0,255,255),0)>20
    text=' '.join(value for value,_ in drawn)
    assert identifier not in text and 'Local collectible' not in text and 'reproducible' not in text
    assert '10746 m' in text and '2147483647' in text


def test_corrupt_archive_never_overwrites_or_publishes_a_world(saved):
    card=cards.ensure(saved);cards.archive(card['id'])
    source=cards.archive_file(cards.read(card['id']))
    source.write_bytes(source.read_bytes()+b'corrupt')
    with pytest.raises(ValueError,match='checksum'):cards.restore(card['id'])
    assert not saved.exists() and cards.read(card['id'])['state']=='archived' and source.exists()


def test_occupied_restore_destination_is_never_replaced(saved):
    card=cards.ensure(saved);cards.archive(card['id'])
    saved.mkdir();(saved/'precious.txt').write_text('unrelated')
    with pytest.raises(ValueError,match='occupied'):cards.restore(card['id'])
    assert (saved/'precious.txt').read_text()=='unrelated'


def test_archive_export_failure_and_changed_source_keep_every_file(saved,monkeypatch):
    card=cards.ensure(saved);before=retained(saved)
    from world import project_backup
    real=project_backup.export_project_backup
    def changed(*args,**kwargs):
        result=real(*args,**kwargs)
        (saved/'notes.md').write_text('A new edit arrived during the export')
        return result
    monkeypatch.setattr(project_backup,'export_project_backup',changed)
    with pytest.raises(ValueError,match='changed'):cards.archive(card['id'])
    assert saved.exists() and (saved/'notes.md').read_text().startswith('A new edit')
    assert all(cards._digest(saved/name.removeprefix('project/'))==value for name,value in before.items())
    assert cards.read(card['id'])['state']=='active'


def test_archive_commit_failure_rolls_the_original_folder_back(saved,monkeypatch):
    card=cards.ensure(saved);before=retained(saved);real=cards.write
    def fail(value):
        if value['state']=='archived':raise OSError('simulated full disk')
        real(value)
    monkeypatch.setattr(cards,'write',fail)
    with pytest.raises(OSError,match='full disk'):cards.archive(card['id'])
    assert saved.exists() and retained(saved)==before
    assert cards.read(card['id'])['state']=='active'


def test_restore_publish_failure_keeps_archive_for_retry(saved,monkeypatch):
    card=cards.ensure(saved);cards.archive(card['id']);source=cards.archive_file(cards.read(card['id']))
    real=cards.rename_path
    monkeypatch.setattr(cards,'rename_path',lambda *_:(_ for _ in ()).throw(OSError('publish failed')))
    with pytest.raises(OSError,match='publish failed'):cards.restore(card['id'])
    assert source.exists() and not saved.exists() and cards.read(card['id'])['state']=='archived'
    monkeypatch.setattr(cards,'rename_path',real)
    assert cards.restore(card['id'])['state']=='active'


def test_symlinks_are_refused_before_any_world_is_removed(saved,tmp_path):
    card=cards.ensure(saved);outside=tmp_path/'outside.txt';outside.write_text('only copy')
    (saved/'linked.txt').symlink_to(outside)
    with pytest.raises(ValueError,match='symbolic'):cards.archive(card['id'])
    assert saved.exists() and outside.read_text()=='only copy'


def test_cancelled_preview_removes_only_its_generated_package(saved):
    card=cards.ensure(saved);cards.archive(card['id'],prepare_only=True)
    package=cards.archive_file(cards.read(card['id']))
    before=retained(saved)
    cards.discard_preview(card['id'])
    assert retained(saved)==before and not package.exists()


def test_external_imported_input_is_bundled_and_restores_without_the_original(saved,tmp_path):
    outside=tmp_path/'original-heightmap.png';outside.write_bytes((saved/'01_relief.png').read_bytes())
    config=json.loads((saved/'world_config.json').read_text());config['terrain_heightmap_path']=str(outside)
    atomic_write_json(str(saved/'world_config.json'),config)
    card=cards.ensure(saved);cards.archive(card['id']);outside.unlink()
    cards.restore(card['id'])
    config=json.loads((saved/'world_config.json').read_text())
    assert config['terrain_heightmap_path'].startswith('.collection-inputs/')
    assert (saved/config['terrain_heightmap_path']).is_file()


def test_linked_scenes_and_their_snapshots_are_preserved(saved):
    from world import scene_projects as scenes
    scene=scenes.create('Edited tavern')
    directory=scenes.resolve(scene['id'])
    value=json.loads((directory/'scene.json').read_text())
    value['link']={'world_id':saved.name,'world_created_at':load_manifest(str(saved))['created_at']}
    atomic_write_json(str(directory/'scene.json'),value)
    before={p.relative_to(directory).as_posix():p.read_bytes() for p in directory.rglob('*') if p.is_file()}
    card=cards.ensure(saved);archived=cards.archive(card['id'])
    with zipfile.ZipFile(cards.archive_file(archived)) as package:
        assert 'project/linked_scenes/'+scene['id']+'.atlas-scene' in package.namelist()
        snapshot=package.read('project/linked_scenes/'+scene['id']+'.atlas-scene')
    cards.restore(card['id'])
    assert {p.relative_to(directory).as_posix():p.read_bytes() for p in directory.rglob('*') if p.is_file()}==before
    recovered=list((saved/'snapshots'/'collection-scenes').glob(scene['id']+'-*.atlas-scene'))
    assert len(recovered)==1 and recovered[0].read_bytes()==snapshot


def test_interrupted_archive_and_cleanup_recover_without_data_loss(saved,monkeypatch):
    card=cards.ensure(saved);before=retained(saved);real=cards.write
    class Interrupted(BaseException):pass
    def stop(value):
        if value['state']=='archived':raise Interrupted()
        real(value)
    monkeypatch.setattr(cards,'write',stop)
    with pytest.raises(Interrupted):cards.archive(card['id'])
    assert not saved.exists() and cards.read(card['id'])['state']=='archiving'
    monkeypatch.setattr(cards,'write',real)
    with cards.transaction():cards.recover(cards.read(card['id']))
    assert retained(saved)==before and cards.read(card['id'])['state']=='active'


def test_interrupted_restore_can_resume_from_verified_archive(saved,monkeypatch):
    card=cards.ensure(saved);cards.archive(card['id']);real=cards.rename_path
    class Interrupted(BaseException):pass
    monkeypatch.setattr(cards,'rename_path',lambda *_:(_ for _ in ()).throw(Interrupted()))
    with pytest.raises(Interrupted):cards.restore(card['id'])
    assert cards.read(card['id'])['state']=='restoring'
    monkeypatch.setattr(cards,'rename_path',real)
    with cards.transaction():cards.recover(cards.read(card['id']))
    assert cards.restore(card['id'])['state']=='active'
    assert not list(saved.parent.glob('.collection-restore-*'))


def test_collection_routes_refuse_mutations_while_jobs_are_active(saved):
    from studio_routes.collection import dispatch_collection_route
    from world.document_lock import DocumentBusy
    card=cards.ensure(saved)
    def busy(*_):raise DocumentBusy('Wait for the running job')
    response=dispatch_collection_route('POST',f"/api/collection/{card['id']}/archive",context={'with_idle':busy})
    assert response.status==409 and saved.exists()
    assert dispatch_collection_route('POST',f"/api/collection/{card['id']}/favorite",body={'is_favorite':'false'}).status==400
    assert dispatch_collection_route('GET','/api/collection/card_invalid/image') is None


def test_discover_route_assigns_a_fresh_seed_and_persists_a_ticket(saved,monkeypatch):
    from test_studio_job_routes import _dispatch
    from world import job_runners
    import studio_routes.jobs
    captured=[]
    monkeypatch.setattr(cards.secrets,'randbelow',lambda size:123456)
    response,launcher=_dispatch(saved.parent,'/api/generate',{'seed':42,'discover_card':True,'atlas':False,'tier':'quick'})
    assert response.status==200 and response.body['seed']==123456
    monkeypatch.setattr(job_runners,'run_generation',lambda handle,spec:captured.append(spec))
    launcher.launches[0].runner(None)
    ticket=captured[0].manifest_extras['collection_discovery']
    assert json.loads((cards.root()/'tickets'/(ticket+'.json')).read_text())['seed']==123456


def test_previous_backups_are_preserved_as_original_project_files(saved):
    from world.project_backup import export_project_backup
    older=Path(export_project_backup(str(saved)));expected=older.read_bytes()
    (saved/'notes.md').write_text('Newer edits made after the older backup')
    card=cards.ensure(saved);cards.archive(card['id']);cards.restore(card['id'])
    assert older.read_bytes()==expected
    assert (saved/'notes.md').read_text()=='Newer edits made after the older backup'


def test_real_generated_named_world_and_rebuild_receipt_round_trip(tmp_path,monkeypatch,simulated_world):
    from test_world_reproduction import signature
    from world import world_reproduction
    source,cfg=simulated_world
    data=tmp_path/'library';monkeypatch.setenv('CARTOVOX_DATA_DIR',str(data))
    directory=data/'worlds'/'world-edited';directory.parent.mkdir(parents=True)
    shutil.copytree(source,directory)
    # The simulation fixture includes authored settlement names and histories.
    manifest=load_manifest(str(directory)) or {}
    manifest.update(id=directory.name,seed=cfg.seed)
    atomic_write_json(str(directory/'world.json'),manifest)
    record_revision(str(directory),kind='generation',label='Saved edited world')
    update_manifest(str(directory),{'collection_discovery':cards.issue_ticket(manifest['seed'])})
    draws=[];monkeypatch.setattr(cards.secrets,'randbelow',lambda size:draws.append(size) or 0)
    card=cards.ensure(directory)
    expected=signature(directory)
    from world import terrain_snapshot
    from world.override import resimulate_with_overrides
    terrain_snapshot.install(str(directory),terrain_snapshot.capture(str(directory),preserve_world=True))
    resimulate_with_overrides(directory.name,manifest['seed'],'balanced',{},output_dir=str(directory),register=False,
                             reuse_checkpoint=False,log_callback=lambda *_:None)
    assert signature(directory)==expected
    assert cards.ensure(directory)['id']==card['id']
    portable=world_reproduction.unpack(world_reproduction.pack(str(directory)))
    assert json.loads(portable[cards.MARKER])['id']==card['id']
    cards.archive(card['id']);cards.restore(card['id'])
    assert signature(directory)==expected
    assert cards.ensure(directory)['id']==card['id']
    assert cards.read(card['id'])['edition']=='mythic' and draws==[10000]


def test_reused_folder_identity_cannot_open_archive_or_edit_an_unrelated_world(saved):
    first=cards.ensure(saved);cards.favorite(first['id'],True)
    shutil.rmtree(saved)
    replacement=build_professionalization_world(saved.parent)
    record_revision(str(replacement),kind='generation',label='Different world at old path')
    update_manifest(str(replacement),{'is_favorite':True})
    second=cards.ensure(replacement)
    assert second['id']!=first['id']
    rows={row['id']:row for row in cards.listing()['cards']}
    assert rows[first['id']]['state']=='unavailable' and rows[second['id']]['state']=='active'
    with pytest.raises(ValueError,match='no longer matches'):cards.archive(first['id'])
    cards.favorite(first['id'],False)
    assert load_manifest(str(replacement))['is_favorite'] is True
    assert replacement.exists() and cards.read(second['id'])['is_favorite'] is True


def test_failure_before_archive_journal_removes_only_owned_temporary_files(saved,monkeypatch):
    card=cards.ensure(saved);real=cards.write
    def full(value):
        if value['state']=='archiving':raise OSError('Journal disk full')
        real(value)
    monkeypatch.setattr(cards,'write',full)
    with pytest.raises(OSError,match='Journal disk full'):cards.archive(card['id'])
    assert saved.is_dir() and not list(saved.parent.glob('.collection-*.owner'))
    monkeypatch.setattr(cards,'write',real)
    assert cards.archive(card['id'])['state']=='archived'


def test_partial_cleanup_recovers_from_the_complete_verified_archive(saved,monkeypatch):
    card=cards.ensure(saved);expected=(saved/'01_relief.png').read_bytes();real=cards.shutil.rmtree
    def partial(path,*args,**kwargs):
        if Path(path).name=='.collection-'+card['id']:
            (Path(path)/'01_relief.png').unlink()
            raise OSError('Cleanup interrupted')
        return real(path,*args,**kwargs)
    monkeypatch.setattr(cards.shutil,'rmtree',partial)
    with pytest.raises(OSError,match='Cleanup interrupted'):cards.archive(card['id'])
    assert not saved.exists() and cards.read(card['id'])['state']=='archived'
    monkeypatch.setattr(cards.shutil,'rmtree',real)
    cards.restore(card['id'])
    assert (saved/'01_relief.png').read_bytes()==expected


def test_recovery_never_deletes_an_unowned_staging_directory(saved):
    card=cards.ensure(saved);cards.archive(card['id'])
    unrelated=saved.parent/('.collection-'+card['id']);unrelated.mkdir()
    (unrelated/'only-copy.txt').write_text('Do not delete')
    with pytest.raises(ValueError,match='ownership'):cards.restore(card['id'])
    assert (unrelated/'only-copy.txt').read_text()=='Do not delete'
    assert cards.archive_file(cards.read(card['id'])).exists()


def test_sculpted_heights_and_durable_brush_records_are_restored_exactly(saved):
    import numpy as np
    from world.override import apply_elevation_nudges, save_world_overrides
    from world.sphere import Grid
    with np.load(saved/'world_data.npz',allow_pickle=False) as archive:
        arrays={key:archive[key] for key in archive.files}
    before=arrays['elevation'].copy()
    edits=[dict(lat=0,lon=0,radius_km=2000,delta_m=125)]
    height,width=before.shape
    arrays['elevation']=apply_elevation_nudges(Grid(width,height,6371),before,edits)
    assert np.any(arrays['elevation']!=before)
    np.savez_compressed(saved/'world_data.npz',**arrays)
    save_world_overrides(str(saved),{'elevation_nudges':edits})
    expected={name:(saved/name).read_bytes() for name in ('world_data.npz','overrides.json')}
    card=cards.ensure(saved);cards.archive(card['id']);cards.restore(card['id'])
    assert all((saved/name).read_bytes()==value for name,value in expected.items())


def test_ticket_replay_from_a_markerless_copy_cannot_replace_an_archived_receipt(saved,monkeypatch):
    seed=load_manifest(str(saved))['seed']
    update_manifest(str(saved),{'collection_discovery':cards.issue_ticket(seed)})
    draws=[]
    monkeypatch.setattr(cards.secrets,'randbelow',lambda size:draws.append(size) or 0)
    card=cards.ensure(saved)
    clone=saved.parent/'markerless-copy';shutil.copytree(saved,clone)
    update_manifest(str(clone),{'id':clone.name})
    (clone/cards.MARKER).unlink()
    manifest=load_manifest(str(clone));manifest.pop('collection_card_id')
    atomic_write_json(str(clone/'world.json'),manifest)
    archived=cards.archive(card['id']);package=cards.archive_file(archived)
    assert cards.ensure(clone)['id']==card['id']
    assert cards.read(card['id'])==archived
    assert cards.archive_file(cards.read(card['id']))==package
    cards.restore(card['id'])
    assert cards.ensure(saved)['edition']=='mythic' and draws==[10000]


def test_markerless_ticket_replay_keeps_original_traits_and_binding(saved,monkeypatch):
    update_manifest(str(saved),{'collection_discovery':cards.issue_ticket(load_manifest(str(saved))['seed'])})
    monkeypatch.setattr(cards.secrets,'randbelow',lambda _:0)
    first=cards.ensure(saved)
    clone=saved.parent/'copy';shutil.copytree(saved,clone)
    update_manifest(str(clone),{'id':clone.name,'name':'Another name'})
    (clone/cards.MARKER).unlink()
    manifest=load_manifest(str(clone));manifest.pop('collection_card_id')
    atomic_write_json(str(clone/'world.json'),manifest)
    assert cards.ensure(clone)==first
    assert cards.read(first['id'])==first


def test_imported_receipt_without_marker_or_local_ticket_does_not_get_a_second_card(saved,tmp_path,monkeypatch):
    update_manifest(str(saved),{'collection_discovery':cards.issue_ticket(load_manifest(str(saved))['seed'])})
    monkeypatch.setattr(cards.secrets,'randbelow',lambda _:0)
    original=cards.ensure(saved)
    elsewhere=tmp_path/'other-library';destination=elsewhere/'worlds'/saved.name
    destination.parent.mkdir(parents=True);shutil.copytree(saved,destination)
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(elsewhere))
    imported=cards.ensure(destination)
    (destination/cards.MARKER).unlink()
    assert cards.ensure(destination)['id']==imported['id']==original['id']
    assert len(cards.listing()['cards'])==1


@pytest.mark.parametrize('interrupt_at',['publish','active_commit','archive_unlink'])
def test_restore_recovery_finishes_publication_and_cleanup(saved,monkeypatch,interrupt_at):
    card=cards.ensure(saved);expected=retained(saved)
    cards.archive(card['id']);source=cards.archive_file(cards.read(card['id']))
    class Interrupted(BaseException):pass
    real_rename=cards.rename_path;real_write=cards.write;real_unlink=Path.unlink
    def rename(*args):
        real_rename(*args)
        if interrupt_at=='publish':raise Interrupted()
    def write(value):
        real_write(value)
        if interrupt_at=='active_commit' and value['state']=='active':raise Interrupted()
    def unlink(path,*args,**kwargs):
        real_unlink(path,*args,**kwargs)
        if interrupt_at=='archive_unlink' and path==source:raise Interrupted()
    with monkeypatch.context() as patch:
        patch.setattr(cards,'rename_path',rename);patch.setattr(cards,'write',write);patch.setattr(Path,'unlink',unlink)
        with pytest.raises(Interrupted):cards.restore(card['id'])
    result=cards.listing()
    assert not result['damaged'] and result['cards'][0]['state']=='active'
    assert cards.read(card['id'])['archive'] is None and not source.exists()
    assert not list(saved.parent.glob('.collection-*'))
    assert retained(saved)==expected
    cards.archive(card['id']);cards.restore(card['id'])
    assert retained(saved)==expected


def test_restore_journal_failure_does_not_leave_staging_files(saved,monkeypatch):
    card=cards.ensure(saved);cards.archive(card['id']);real=cards.write
    def fail(value):
        if value['state']=='restoring':raise OSError('Full disk before restore')
        return real(value)
    with monkeypatch.context() as patch:
        patch.setattr(cards,'write',fail)
        with pytest.raises(OSError,match='Full disk'):cards.restore(card['id'])
    assert not list(saved.parent.glob('.collection-*'))
    assert cards.restore(card['id'])['state']=='active'


def test_archive_cleanup_owner_is_recovered_even_when_staged_world_is_gone(saved,monkeypatch):
    card=cards.ensure(saved);real=Path.unlink
    def fail(path,*args,**kwargs):
        if path.name=='.collection-'+card['id']+'.owner':raise OSError('Owner cleanup failed')
        return real(path,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'unlink',fail)
        with pytest.raises(OSError,match='Owner cleanup'):cards.archive(card['id'])
    cards.restore(card['id'])
    assert not list(saved.parent.glob('.collection-*'))
    assert cards.archive(card['id'])['state']=='archived'


def test_edits_arriving_at_archive_rename_are_kept(saved,monkeypatch):
    card=cards.ensure(saved);real=cards.rename_path
    def changed(source,destination):
        real(source,destination)
        if Path(source)==saved:(Path(destination)/'late-author-edit.md').write_text('Keep this edit')
    monkeypatch.setattr(cards,'rename_path',changed)
    with pytest.raises(ValueError,match='changed'):cards.archive(card['id'])
    assert saved.is_dir() and (saved/'late-author-edit.md').read_text()=='Keep this edit'
    assert cards.read(card['id'])['state']=='active'


def test_portable_import_verifies_collection_inventory_before_publishing(saved,tmp_path):
    from world.project_backup import import_project_backup
    card=cards.ensure(saved);cards.archive(card['id'])
    original=cards.archive_file(cards.read(card['id']));damaged=tmp_path/'damaged.cartovox'
    with zipfile.ZipFile(original) as source,zipfile.ZipFile(damaged,'w',zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data=source.read(item)
            if item.filename=='project/world_data.npz':data=b'Corrupted edited heights'
            target.writestr(item,data)
    destination=tmp_path/'imported-worlds';destination.mkdir()
    with pytest.raises(ValueError,match='checksum|size mismatch'):import_project_backup(str(damaged),str(destination))
    assert not list(destination.iterdir())


@pytest.mark.parametrize('absolute',[False,True])
def test_required_import_in_a_cache_folder_survives_and_missing_input_blocks_archive(saved,absolute):
    path=saved/'.stage-cache'/'only-input.npz';path.parent.mkdir();path.write_bytes(b'Imported authored terrain')
    config=json.loads((saved/'world_config.json').read_text());config['terrain_heightmap_path']=str(path) if absolute else '.stage-cache/only-input.npz'
    atomic_write_json(str(saved/'world_config.json'),config)
    card=cards.ensure(saved)
    cards.archive(card['id']);cards.restore(card['id'])
    assert path.read_bytes()==b'Imported authored terrain'
    path.unlink()
    with pytest.raises(ValueError,match='missing'):cards.archive(card['id'])
    assert saved.is_dir() and cards.read(card['id'])['state']=='active'


def test_discovery_draw_survives_failure_before_catalogue_or_marker(saved,monkeypatch):
    update_manifest(str(saved),{'collection_discovery':cards.issue_ticket(load_manifest(str(saved))['seed'])})
    calls=[];monkeypatch.setattr(cards.secrets,'randbelow',lambda size:calls.append(size) or 11)
    with monkeypatch.context() as patch:
        patch.setattr(cards,'write',lambda _:(_ for _ in ()).throw(OSError('Catalogue unavailable')))
        with pytest.raises(OSError):cards.ensure(saved)
    card=cards.ensure(saved)
    assert card['edition']=='rare' and calls==[10000]
    assert cards.ensure(saved)['id']==card['id']


@pytest.mark.parametrize('broken',['[]','{','{"id":"broken"}'])
def test_damaged_marker_reports_a_problem_without_drawing_again(saved,monkeypatch,broken):
    update_manifest(str(saved),{'collection_discovery':cards.issue_ticket(load_manifest(str(saved))['seed'])})
    calls=[];monkeypatch.setattr(cards.secrets,'randbelow',lambda size:calls.append(size) or 0)
    card=cards.ensure(saved);(saved/cards.MARKER).write_text(broken)
    result=cards.listing()
    assert result['damaged'] and calls==[10000]
    assert cards.read(card['id'])['edition']=='mythic'


def test_archive_journal_with_missing_original_keeps_the_verified_recovery_package(saved,monkeypatch):
    card=cards.ensure(saved);real=cards.write
    class Interrupted(BaseException):pass
    def stop(value):
        if value['state']=='archived':raise Interrupted()
        real(value)
    with monkeypatch.context() as patch:
        patch.setattr(cards,'write',stop)
        with pytest.raises(Interrupted):cards.archive(card['id'])
    shutil.rmtree(saved.parent/('.collection-'+card['id']))
    with cards.transaction():recovered=cards.recover(cards.read(card['id']))
    assert recovered['state']=='archived' and cards.archive_file(recovered).is_file()
    assert cards.restore(card['id'])['state']=='active'


def test_portable_collection_import_rebinds_absolute_project_local_inputs(saved,tmp_path):
    from world.project_backup import import_project_backup
    source=saved/'authored-heightmap.png';source.write_bytes((saved/'01_relief.png').read_bytes())
    config=json.loads((saved/'world_config.json').read_text());config['terrain_heightmap_path']=str(source)
    atomic_write_json(str(saved/'world_config.json'),config)
    card=cards.ensure(saved);archived=cards.archive(card['id'])
    elsewhere=tmp_path/'elsewhere'/'worlds';elsewhere.mkdir(parents=True)
    imported=elsewhere/import_project_backup(str(cards.archive_file(archived)),str(elsewhere))['world_id']
    config=json.loads((imported/'world_config.json').read_text())
    assert config['terrain_heightmap_path']=='authored-heightmap.png'
    assert (imported/config['terrain_heightmap_path']).read_bytes()==(imported/'01_relief.png').read_bytes()


def test_restore_retains_snapshots_of_deleted_or_changed_linked_scenes(saved):
    import base64
    from world import scene_projects as scenes
    scene=scenes.create('The original tavern');directory=scenes.resolve(scene['id'])
    value=json.loads((directory/'scene.json').read_text())
    value['link']={'world_id':saved.name,'world_created_at':load_manifest(str(saved))['created_at']}
    atomic_write_json(str(directory/'scene.json'),value)
    card=cards.ensure(saved);archived=cards.archive(card['id'])
    package=cards.archive_file(archived)
    with zipfile.ZipFile(package) as archive:snapshot=archive.read('project/linked_scenes/'+scene['id']+'.atlas-scene')
    shutil.rmtree(directory)
    cards.restore(card['id'])
    backups=list((saved/'snapshots'/'collection-scenes').glob('*.atlas-scene'))
    assert len(backups)==1 and backups[0].read_bytes()==snapshot and not package.exists()
    recovered=scenes.import_backup(base64.b64encode(backups[0].read_bytes()).decode())
    assert recovered['name']=='The original tavern (Imported)'
    # Archiving/restoring again keeps that only recovery copy, without
    # duplicating it or rolling current imported scenes back.
    cards.archive(card['id']);cards.restore(card['id'])
    assert backups[0].read_bytes()==snapshot and scenes.resolve(recovered['id']).is_dir()


def test_pending_restore_does_not_delete_an_unowned_marker(saved,monkeypatch):
    card=cards.ensure(saved);cards.archive(card['id'])
    class Interrupted(BaseException):pass
    with monkeypatch.context() as patch:
        patch.setattr(cards,'rename_path',lambda *_:(_ for _ in ()).throw(Interrupted()))
        with pytest.raises(Interrupted):cards.restore(card['id'])
    pending=cards.read(card['id']);stage,owner=cards.restore_paths(pending)
    shutil.rmtree(stage);owner.write_text('An unrelated owner')
    with cards.transaction(),pytest.raises(ValueError,match='ownership'):cards.recover(pending)
    assert owner.read_text()=='An unrelated owner'
    assert cards.archive_file(cards.read(card['id'])).is_file()


@pytest.mark.parametrize('changed',[False,True])
def test_input_relocation_preserves_only_an_already_valid_completion_seal(saved,tmp_path,changed):
    from world import publication
    source=tmp_path/'external-heightmap.png';source.write_bytes((saved/'01_relief.png').read_bytes())
    config=json.loads((saved/'world_config.json').read_text());config['terrain_heightmap_path']=str(source)
    atomic_write_json(str(saved/'world_config.json'),config)
    seal=dict(schema_version=1,phase='complete',build_id='a'*32,
              files={name:cards._digest(saved/name) for name in publication._inventory(saved)},
              outputs={'numerical':True,'summary':True})
    atomic_write_json(str(saved/publication.FILENAME),seal)
    assert publication.verify(saved)['verified']
    if changed:(saved/'world_lore.json').write_text('{}')
    card=cards.ensure(saved);cards.archive(card['id']);source.unlink();cards.restore(card['id'])
    assert publication.verify(saved)['verified'] is (not changed)


def test_disagreeing_project_receipts_are_reported_without_minting_a_card(saved):
    card=cards.ensure(saved)
    update_manifest(str(saved),{'collection_card_id':'card_'+'1'*32})
    result=cards.listing()
    assert result['damaged'] and len(result['cards'])==1
    assert result['cards'][0]['id']==card['id']


def test_copy_cannot_take_a_card_when_original_marker_is_missing(saved):
    card=cards.ensure(saved)
    clone=saved.parent/'copied-world';shutil.copytree(saved,clone)
    update_manifest(str(clone),{'id':clone.name})
    (saved/cards.MARKER).unlink()
    assert cards.ensure(clone)==card
    assert cards.read(card['id'])['world_id']==saved.name
    # Direct archive calls repair the missing marker before packing, without
    # depending on a prior Library refresh to make the package restorable.
    cards.archive(card['id']);cards.restore(card['id'])
    assert cards.ensure(saved)['id']==card['id']


def test_archive_rollback_cleanup_remains_journalled_until_it_finishes(saved,monkeypatch):
    card=cards.ensure(saved);real_write=cards.write;real_unlink=Path.unlink
    class Interrupted(BaseException):pass
    def stop(value):
        if value['state']=='archived':raise Interrupted()
        return real_write(value)
    with monkeypatch.context() as patch:
        patch.setattr(cards,'write',stop)
        with pytest.raises(Interrupted):cards.archive(card['id'])
    def fail(path,*args,**kwargs):
        if path.name=='.collection-'+card['id']+'.owner':raise OSError('Rollback cleanup failed')
        return real_unlink(path,*args,**kwargs)
    with monkeypatch.context() as patch,cards.transaction():
        patch.setattr(Path,'unlink',fail)
        with pytest.raises(OSError,match='Rollback cleanup'):cards.recover(cards.read(card['id']))
    assert saved.is_dir() and cards.read(card['id'])['state']=='archiving'
    with cards.transaction():assert cards.recover(cards.read(card['id']))['state']=='active'
    assert not list(saved.parent.glob('.collection-*'))
    cards.archive(card['id']);cards.restore(card['id'])


def test_prepared_backup_becomes_recoverable_when_active_world_disappears(saved):
    card=cards.ensure(saved);expected=retained(saved)
    cards.archive(card['id'],prepare_only=True);shutil.rmtree(saved)
    with pytest.raises(ValueError,match='unused preview'):cards.discard_preview(card['id'])
    assert cards.listing()['cards'][0]['state']=='archived'
    cards.restore(card['id']);assert retained(saved)==expected


def test_discard_failure_keeps_its_reference_and_missing_preview_can_be_cleared(saved,monkeypatch):
    card=cards.ensure(saved);cards.archive(card['id'],prepare_only=True)
    package=cards.archive_file(cards.read(card['id']));real=Path.unlink
    def fail(path,*args,**kwargs):
        if path==package:raise OSError('Preview is in use')
        return real(path,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'unlink',fail)
        with pytest.raises(OSError,match='in use'):cards.discard_preview(card['id'])
    assert cards.archive_file(cards.read(card['id']))==package
    package.unlink()
    assert cards.discard_preview(card['id'])['archive'] is None and saved.exists()
