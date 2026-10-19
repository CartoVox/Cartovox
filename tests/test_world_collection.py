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
    with Image.open(io.BytesIO(cards.card_image(card['id']))) as image:
        assert image.size==(800,1080) and image.format=='PNG'
    assert (cards.card_folder(card['id'])/'thumbnail.png').is_file()
    cards.archive(card['id'])
    assert cards.card_image(card['id']).startswith(b'\x89PNG')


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
    cards.restore(card['id'])
    assert {p.relative_to(directory).as_posix():p.read_bytes() for p in directory.rglob('*') if p.is_file()}==before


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
    source,_=simulated_world
    data=tmp_path/'library';monkeypatch.setenv('CARTOVOX_DATA_DIR',str(data))
    directory=data/'worlds'/'world-edited';directory.parent.mkdir(parents=True)
    shutil.copytree(source,directory)
    # The simulation fixture includes authored settlement names and histories.
    manifest=load_manifest(str(directory)) or {}
    manifest['id']=directory.name
    atomic_write_json(str(directory/'world.json'),manifest)
    record_revision(str(directory),kind='generation',label='Saved edited world')
    card=cards.ensure(directory)
    expected=signature(directory)
    portable=world_reproduction.unpack(world_reproduction.pack(str(directory)))
    assert json.loads(portable[cards.MARKER])['id']==card['id']
    cards.archive(card['id']);cards.restore(card['id'])
    assert signature(directory)==expected
    assert cards.ensure(directory)['id']==card['id']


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
