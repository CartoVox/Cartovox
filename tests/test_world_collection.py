"""Collection identity, independent edition draws and lossless edited-world archives.

An archive is a verified compact project backup in the card's folder; the
world itself goes to the Trash. Exits are simulated between every two steps.
"""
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


def test_mismatched_folder_identity_is_rejected_before_archiving(saved):
    card=cards.ensure(saved)
    manifest=load_manifest(str(saved))
    atomic_write_json(str(saved/'world.json'),dict(manifest,id='original-folder-name'))
    before=retained(saved)
    with pytest.raises(ValueError,match='identity does not match'):
        cards.archive(card['id'])
    assert saved.is_dir() and retained(saved)==before
    assert cards.read(card['id'])['archive'] is None


def test_the_planet_a_region_is_looked_for_on_gets_its_card_with_its_region(saved):
    """The Library leaves that planet out and deletes it unchosen; its card
    stood in the collection with an empty picture and opened it as a world."""
    from world.region_worlds import MANIFEST_KEY
    update_manifest(str(saved),{MANIFEST_KEY:{'stage':'host','region':None}})
    assert cards.ensure(saved) is None and cards.issue_missing(saved) is None
    assert cards.listing()['cards']==[] and 'collection_card_id' not in load_manifest(str(saved))
    update_manifest(str(saved),{MANIFEST_KEY:{'stage':'region','region':'r559eb2f084'}})
    card=cards.issue_missing(saved)
    assert [row['id'] for row in cards.listing()['cards']]==[card['id']]


def test_edited_world_archive_restore_and_portable_backup(saved,tmp_path):
    from world.trash import list_trash
    for name in ['codex/author.md','writing/manuscript.json','campaigns.json','chronicle.json',
                 'overrides.json','unknown/future-version.data','renders/my-only-export/portrait.png']:
        path=saved/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(('Authored content for '+name).encode())
    cache=saved/'.render-cache'/'evictable.bin';cache.parent.mkdir();cache.write_bytes(b'x'*2_000_000)
    card=cards.ensure(saved,stats={'continent_count':3,'highest_peak_m':8000})
    update_manifest(str(saved),{'name':'The Renamed Reach'})
    expected=retained(saved)
    preview=cards.archive(card['id'],prepare_only=True)
    assert saved.exists() and preview['archive']['saved_bytes']>1_000_000
    archive=cards.archive(card['id'])
    assert archive['state']=='archived' and not saved.exists()
    # The world is in the Trash, recoverable there too, not deleted.
    assert [row['world_id'] for row in list_trash()]==[saved.name]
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
    assert load_manifest(str(saved))['name']=='The Renamed Reach'
    assert not cache.exists() and not package.exists()
    assert cards.listing()['cards'][0]['is_favorite'] is True
    assert cards.listing()['cards'][0]['name']=='The Renamed Reach'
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



def test_card_map_is_the_uncaptioned_projection_source(saved):
    # The saved map PNG carries the printed map title in its top band; the
    # card shows the map, and the clean source beside it has no title.
    (saved/'projection_sources').mkdir(exist_ok=True)
    Image.new('RGB',(360,180),(10,200,30)).save(saved/'projection_sources'/'02_biomes.png')
    Image.new('RGB',(360,180),(200,10,30)).save(saved/'02_biomes.png')
    card=cards.ensure(saved)
    with Image.open(cards.card_folder(card['id'])/'thumbnail.png') as image:
        assert image.convert('RGB').getpixel((5,5))==(10,200,30)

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
    # Measurements are grouped like the app's numbers (web/formatting.js);
    # the seed is an identifier and is not.
    assert '10\u00a0746 m' in text and '29%' in text and '2147483647' in text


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
    terrain_snapshot.install(str(directory),terrain_snapshot.capture(str(directory)),hold=True)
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


class Interrupted(BaseException):
    """A process exit, as far as the code under test can tell."""


def _packages(card):
    return sorted(path.name for path in cards.card_folder(card['id']).glob('archive-*.cartovox'))


def test_an_exit_before_the_archive_commits_keeps_the_world_and_no_package(saved,monkeypatch):
    card=cards.ensure(saved);before=retained(saved);real=cards.write
    def stop(value):
        if value['state']=='archived':raise Interrupted()
        real(value)
    with monkeypatch.context() as patch:
        patch.setattr(cards,'write',stop)
        with pytest.raises(Interrupted):cards.archive(card['id'])
    assert retained(saved)==before and cards.read(card['id'])['state']=='active'
    assert _packages(card)==[]
    assert cards.archive(card['id'])['state']=='archived'


@pytest.mark.parametrize('moved',[False,True])
def test_an_exit_around_the_move_to_trash_recovers_without_data_loss(saved,monkeypatch,moved):
    from world import trash
    card=cards.ensure(saved);before=retained(saved);real=trash.move_to_trash
    def exit_at_move(directory,world_id):
        if moved:real(directory,world_id)
        raise Interrupted()
    with monkeypatch.context() as patch:
        patch.setattr(trash,'move_to_trash',exit_at_move)
        with pytest.raises(Interrupted):cards.archive(card['id'])
    assert cards.read(card['id'])['state']=='archived' and len(_packages(card))==1
    row=cards.listing()['cards'][0]
    if moved:
        # Committed and moved: an ordinary archive.
        assert row['state']=='archived' and not saved.exists()
        cards.restore(card['id'])
    else:
        # Committed but still here: the world wins, its package is a prepared backup.
        assert row['state']=='active' and row['archive'] and retained(saved)==before
        with cards.transaction():assert cards.recover(cards.read(card['id']))['state']=='active'
        cards.archive(card['id']);cards.restore(card['id'])
    assert retained(saved)==before and _packages(card)==[]


def test_a_restore_an_hour_later_keeps_the_last_edit_time(saved,monkeypatch):
    # The exit tests above compare world.json byte for byte, which only held
    # when the restore landed in the same second as the build.
    import time
    card=cards.ensure(saved);before=retained(saved)
    cards.archive(card['id'])
    later=time.time()+3600
    monkeypatch.setattr(time,'time',lambda:later)
    cards.restore(card['id'])
    assert retained(saved)==before
    cards.archive(card['id']);cards.favorite(card['id'],True);cards.restore(card['id'])
    assert load_manifest(str(saved))['is_favorite'] is True and load_manifest(str(saved))['updated_at']==int(later)


@pytest.mark.parametrize('step',['publish','active_commit','package_delete','final_commit'])
def test_an_exit_during_restore_never_loses_the_world_or_its_package(saved,monkeypatch,step):
    from world import project_backup
    card=cards.ensure(saved);expected=retained(saved)
    cards.archive(card['id']);source=cards.archive_file(cards.read(card['id']))
    real_import=project_backup.import_project_backup;real_write=cards.write;real_unlink=Path.unlink
    def publish_then_exit(*args,**kwargs):
        real_import(*args,**kwargs)
        if step=='publish':raise Interrupted()
    def write(value):
        if step=='final_commit' and value['state']=='active' and value['archive'] is None:raise Interrupted()
        real_write(value)
        if step=='active_commit' and value['state']=='active':raise Interrupted()
    def unlink(path,*args,**kwargs):
        if step=='package_delete' and path==source:raise Interrupted()
        return real_unlink(path,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(project_backup,'import_project_backup',publish_then_exit)
        patch.setattr(cards,'write',write);patch.setattr(Path,'unlink',unlink)
        with pytest.raises(Interrupted):cards.restore(card['id'])
    assert retained(saved)==expected
    result=cards.listing()
    assert not result['damaged'] and result['cards'][0]['state']=='active'
    # The package is kept while it may be the last copy; once the world is
    # back it is an ordinary prepared backup the author can remove.
    if source.exists():
        assert cards.discard_preview(card['id'])['archive'] is None
    with cards.transaction():assert cards.recover(cards.read(card['id']))['archive'] is None
    assert not source.exists() and _packages(card)==[]
    cards.archive(card['id']);cards.restore(card['id'])
    assert retained(saved)==expected


def test_a_failed_publish_keeps_the_archive_for_a_retry(saved,monkeypatch):
    from world import project_backup
    card=cards.ensure(saved);cards.archive(card['id']);source=cards.archive_file(cards.read(card['id']))
    with monkeypatch.context() as patch:
        patch.setattr(project_backup,'replace_file',lambda *_:(_ for _ in ()).throw(OSError('publish failed')))
        with pytest.raises(OSError,match='publish failed'):cards.restore(card['id'])
    assert source.exists() and not saved.exists() and cards.read(card['id'])['state']=='archived'
    assert not list(saved.parent.glob('.import-*'))
    assert cards.restore(card['id'])['state']=='active'


def test_an_external_input_stays_where_it_is_and_still_reads(saved,tmp_path):
    outside=tmp_path/'original-heightmap.png';outside.write_bytes((saved/'01_relief.png').read_bytes())
    config=json.loads((saved/'world_config.json').read_text(encoding='utf-8'));config['terrain_heightmap_path']=str(outside)
    atomic_write_json(str(saved/'world_config.json'),config)
    card=cards.ensure(saved);cards.archive(card['id'])
    assert outside.is_file()
    cards.restore(card['id'])
    assert json.loads((saved/'world_config.json').read_text(encoding='utf-8'))['terrain_heightmap_path']==str(outside)


@pytest.mark.parametrize('changed',[False,True])
def test_archive_and_restore_keep_only_an_already_valid_completion_seal(saved,changed):
    from world import publication
    seal=dict(schema_version=1,phase='complete',build_id='a'*32,
              files={name:cards._digest(saved/name) for name in publication._inventory(saved)},
              outputs={'numerical':True,'summary':True})
    atomic_write_json(str(saved/publication.FILENAME),seal)
    assert publication.verify(saved)['verified']
    if changed:(saved/'world_lore.json').write_text('{}',encoding='utf-8')
    card=cards.ensure(saved);cards.archive(card['id']);cards.restore(card['id'])
    assert publication.verify(saved)['verified'] is (not changed)


def test_the_listing_never_writes_and_cards_are_issued_once_when_edited(saved):
    def files():
        return {path:path.stat().st_mtime_ns for path in saved.parent.parent.rglob('*') if path.is_file()}
    before=files()
    result=cards.listing()
    # A world without a card is not given one by looking at the Library.
    assert result['cards']==[] and files()==before and not cards.root().exists()
    issued=cards.issue_missing(saved)
    assert issued and cards.listing()['cards'][0]['id']==issued['id']
    stamped=files()
    assert cards.issue_missing(saved) is None and cards.ensure(saved)==issued
    # Nothing is rewritten when nothing changed.
    assert files()==stamped


def test_a_renamed_folder_takes_its_card_along(saved):
    from world.world_move import move_world
    card=cards.ensure(saved)
    moved=move_world(str(saved.parent),saved.name,'renamed-reach')
    assert moved['world_id']=='renamed-reach'
    row=cards.listing()['cards'][0]
    assert row['id']==card['id'] and row['world_id']=='renamed-reach' and row['state']=='active'


def test_disagreeing_project_receipts_are_reported_without_minting_a_card(saved):
    card=cards.ensure(saved)
    update_manifest(str(saved),{'collection_card_id':'card_'+'1'*32})
    assert cards.issue_missing(saved) is None
    with pytest.raises(ValueError,match='disagree'):cards.ensure(saved)
    result=cards.listing()
    assert len(result['cards'])==1 and result['cards'][0]['id']==card['id']
    assert result['cards'][0]['state']=='unavailable'
