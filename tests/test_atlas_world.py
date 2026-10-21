"""Tester migration report: preserve the whole saved source and useful native objects."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import zipfile

import numpy as np
import pytest
from PIL import Image

from test_vtt_maps import saved
from test_world_reproduction import original as generated_world
from world import atlas_vtt_import, hexcrawl, vtt_maps
from world.project_backup import import_project_backup, export_project_backup


def collection(root, **kwargs):
    return vtt_maps.build(str(root), 'atlas', 600, options={
        'long_side':4096, 'compass':False, 'pins':False}, **kwargs)


def opened(data):
    archive=zipfile.ZipFile(io.BytesIO(data))
    manifest=json.loads(archive.read('manifest.json'))
    def attachment(suffix):
        path=next(row['vaultPath'] for row in manifest['files'] if row['vaultPath'].endswith(suffix))
        return archive.read('files/'+path)
    scene_path=next(row['vaultPath'] for row in manifest['files'] if row['role']=='scene-map')
    scene=json.loads(archive.read('files/'+scene_path))['state']
    return archive, manifest, scene, attachment


def test_world_collection_keeps_every_map_realm_place_and_authored_record(saved,tmp_path):
    # Reproduce the tester's asset counts, plus a realm with no majority hex.
    picture=(saved/'01_relief.png').read_bytes()
    for folder,count in (('plates',24),('city_plans',21)):
        (saved/folder).mkdir(exist_ok=True)
        for i in range(count):
            (saved/folder/f'{i:02d}-tester.png').write_bytes(picture)
    for i in range(24):
        (saved/f'{i:02d}_tester.png').write_bytes(picture)
    summary=json.loads((saved/'world_summary.json').read_text())
    summary['names']['realms']['C3']='Small Island Realm'
    (saved/'world_summary.json').write_text(json.dumps(summary))
    lore=json.loads((saved/'world_lore.json').read_text())
    lore['cultures']=[dict(id='culture_tester',name='Harbour culture',home_realm='C3')]
    lore['religions']=[dict(id='religion_tester',name='River faith',culture_id='culture_tester')]
    lore['markets']=[dict(id='market_tester',settlement_id='C1',goods=['tin','silver'])]
    lore['regiments']=[dict(id='regiment_tester',realm_id='C3')]
    (saved/'world_lore.json').write_text(json.dumps(lore))
    (saved/'historical_map.json').write_text(json.dumps(dict(eras=[dict(id='era_tester',title='Tester era')])))
    notes=saved/'codex'/'author'; notes.mkdir(parents=True,exist_ok=True)
    for i in range(43):
        (notes/f'Page_{i}.md').write_text('---\nstatus: author_canon\n---\n\n[[Page_0]]\nTester prose and history.')
    (notes/'Map.md').write_text('![World](../../01_relief.png)')
    required=['world_data.npz','world_lore.json','historical_map.json','codex/author/Page_0.md',
              '01_relief.png','plates/00-tester.png','city_plans/00-tester.png']
    original={name:(saved/name).read_bytes() for name in required}
    raw,meta=collection(saved)
    archive,manifest,scene,attachment=opened(raw)
    with archive:
        assert archive.testzip() is None
        assert manifest['cartovoxProject']['counts']['maps'] >= 69
        records=json.loads(attachment('/cartovox-world.json'))
        assert any(row['name']=='Small Island Realm' for row in records['entities'])
        assert any(row['id']=='cities:C1' and row['lat'] is not None for row in records['entities'])
        city=next(row for row in records['entities'] if row['id']=='cities:C1')
        pin=next(row for row in scene['objects']['pins'].values() if row['label']==city['name'])
        radius=json.loads((saved/'world_config.json').read_text())['radius_km']
        scale=2*np.pi*radius/360/600*meta['hex_width_px']
        assert pin['x']==pytest.approx((city['lon']+180)*scale+meta['hex_width_px']/2)
        assert pin['y']==pytest.approx((90-city['lat'])*scale+meta['hex_width_px']/np.sqrt(3))
        assert len(scene['objects']['pins']) <= vtt_maps.MAX_MAP_PINS
        assert scene['objects']['drawings']  # Roads are editable strokes, never walls.
        assert not scene['objects']['walls']
        native_notes='\n'.join(archive.read('files/'+row['vaultPath']).decode()
            for row in manifest['files'] if row['role']=='linked-note')
        for value in ('Small Island Realm','Harbour culture','River faith','market_tester',
                      'regiment_tester','Tester era','Tester prose and history.'):
            assert value in native_notes
        original_note=records['original_note_paths']['codex/author/Page_1.md']
        text=archive.read('files/'+original_note).decode()
        assert text.startswith('---\nstatus: author_canon\n---')
        assert records['original_note_paths']['codex/author/Page_0.md'] in text
        image_note=records['original_note_paths']['codex/author/Map.md']
        assert records['original_map_paths']['01_relief.png'] in archive.read('files/'+image_note).decode()
        for row in manifest['files']:
            assert hashlib.sha256(archive.read('files/'+row['vaultPath'])).hexdigest()==row['sha256']
    source=tmp_path/'collection.atlas-collection.zip'; source.write_bytes(raw)
    destination=tmp_path/'restored'; destination.mkdir()
    restored=destination/import_project_backup(str(source),str(destination))['world_id']
    for name,data in original.items():
        assert (restored/name).read_bytes()==data
    radius=json.loads((saved/'world_config.json').read_text()).get('radius_km',6371)
    assert meta['hexes']==hexcrawl.plan(radius,600)['hexes']


def test_sparse_all_and_no_pin_modes_keep_the_same_complete_notes(saved):
    sparse,meta=collection(saved,world_material=False)
    all_pins,_=collection(saved,world_material=False,pin_mode='all')
    none,_=collection(saved,world_material=False,pin_mode='none')
    counts=[]
    note_counts=[]
    for data in (sparse,all_pins,none):
        archive,manifest,scene,attachment=opened(data)
        with archive:
            counts.append(len(scene['objects']['pins']))
            note_counts.append(len([row for row in manifest['assets'] if row['type']=='note']))
    assert 0 < counts[0] <= vtt_maps.MAX_MAP_PINS < counts[1]
    assert counts[2]==0 and len(set(note_counts))==1
    assert meta['hex_note_group_size'] > 1


def test_player_collection_cannot_carry_gm_world_material(saved):
    raw,_=vtt_maps.build(saved,'atlas',1500,options={'long_side':2048,'players':True})
    archive,manifest,scene,attachment=opened(raw)
    with archive:
        assert 'cartovoxProject' not in manifest
        assert not any(row['vaultPath'].endswith('cartovox-project.cartovox') for row in manifest['files'])


def test_world_asset_ids_do_not_shift_when_maps_and_notes_are_added(saved):
    folder=saved/'codex'; folder.mkdir(exist_ok=True)
    (folder/'Z-author-note.md').write_text('An established author note.')
    first,_=collection(saved)
    a,_,_,attachment=opened(first)
    with a:
        before=json.loads(attachment('/cartovox-world.json'))
    (folder/'A-new-note.md').write_text('Added before the existing note.')
    (saved/'00_added.png').write_bytes((saved/'01_relief.png').read_bytes())
    second,_=collection(saved)
    a,_,_,attachment=opened(second)
    with a:
        after=json.loads(attachment('/cartovox-world.json'))
    assert before['original_note_paths']['codex/Z-author-note.md']==after['original_note_paths']['codex/Z-author-note.md']
    assert before['original_map_paths']['01_relief.png']==after['original_map_paths']['01_relief.png']


def test_corrupt_original_project_is_refused_without_creating_a_world(saved,tmp_path):
    raw,_=collection(saved)
    archive,manifest,scene,attachment=opened(raw)
    with archive:
        files={name:archive.read(name) for name in archive.namelist()}
    path='files/'+manifest['cartovoxProject']['vaultPath']
    files[path]+=b'tampered'
    output=tmp_path/'damaged.zip'
    with zipfile.ZipFile(output,'w') as target:
        for name,data in files.items(): target.writestr(name,data)
    destination=tmp_path/'no-import'; destination.mkdir()
    with pytest.raises(ValueError,match='checksum'):
        import_project_backup(str(output),str(destination))
    assert not list(destination.iterdir())


def test_complete_backup_preserves_cached_projections_and_relief_bytes(saved,tmp_path):
    paths=['projections/mercator/presentation-v1/01_relief.png',
           'projections/mollweide/presentation-v1/01_relief.png',
           'projections/robinson/presentation-v1/01_relief.png', 'styles/style_ink.png',
           'renders/author-export/sheet.png']
    for i,name in enumerate(paths):
        target=saved/name; target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(b'tester derived bytes '+str(i).encode())
    backup=export_project_backup(str(saved),include_cache=True)
    dest=tmp_path/'complete'; dest.mkdir()
    restored=dest/import_project_backup(backup,str(dest))['world_id']
    assert all((restored/name).read_bytes()==(saved/name).read_bytes() for name in paths)


def test_generated_world_export_restores_exact_rivers_settlements_and_lore(generated_world,tmp_path):
    from world.manifest import record_revision
    from test_world_reproduction import signature
    source,_=generated_world
    record_revision(str(source),kind='generation',label='Atlas migration fixture')
    expected=signature(source)
    data,_=vtt_maps.build(str(source),'atlas',1500,options={'long_side':2048,'pins':False})
    original=tmp_path/'generated.atlas-collection.zip'; original.write_bytes(data)
    destination=tmp_path/'worlds'; destination.mkdir()
    target=destination/import_project_backup(str(original),str(destination))['world_id']
    assert signature(source)==expected
    assert signature(target)==expected


@pytest.mark.parametrize('size,bounds',[(600,None),(500,dict(north=40,south=-20,west=170,east=210)),
    (100,dict(north=1,south=-1,west=0,east=4)),(1500,None),
    (2*np.pi*6100/360*70*np.cos(np.radians(10.12345))/40,
        dict(north=40.2469,south=-20,west=0,east=70))])
def test_plan_and_actual_hex_counts_match(saved,size,bounds):
    radius=json.loads((saved/'world_config.json').read_text()).get('radius_km',6371)
    planned=hexcrawl.plan(radius,size,bounds)
    sheet=hexcrawl.build(str(saved),size,bounds)
    assert planned['hexes']==len(sheet['hexes'])
    assert planned['columns']==sheet['columns'] and planned['rows']==sheet['rows']


@pytest.mark.parametrize('ok',[False,True])
def test_failed_backup_download_never_saves_api_error_bytes(ok):
    module=Path(__file__).resolve().parents[1]/'web/app-shell.js'
    script="""
    const api=require(MODULE);const calls=[];
    global.document={body:{appendChild(){throw Error('must not download');}}};
    global.window={open(){throw Error('must check response');}};
    global.fetch=async()=>({ok:OK,status:409,headers:{get:()=> 'application/json'},json:async()=>({error:'Backup is busy; retry.'})});
    const app=api.create({InteractionState:{notify(d,n){calls.push(n);return{remove(){}};}},
      actions:{},elements:{},services:{},state:{}});
    app.openAppFile('/api/worlds/x/export/project_backup','_self').then(result=>{
      process.stdout.write(JSON.stringify({result,calls}));});
    """.replace('MODULE',json.dumps(str(module))).replace('OK',json.dumps(ok))
    result=json.loads(subprocess.check_output(['node','-e',script],text=True))
    assert result['result'] is False
    assert result['calls'][-1]['kind']=='failed'
    assert result['calls'][-1]['detail']=='Backup is busy; retry.'


def test_failed_rebuild_download_names_the_rebuild_map():
    module=Path(__file__).resolve().parents[1]/'web/app-shell.js'
    script="""
    const api=require(MODULE);const calls=[];
    global.document={};global.window={};
    global.fetch=async()=>({ok:false,status:400,json:async()=>({error:'Rebuild map is too large.'})});
    const app=api.create({InteractionState:{notify(d,n){calls.push(n);return{remove(){}};}},
      actions:{},elements:{},services:{},state:{}});
    app.openAppFile('/api/worlds/x/export/heightmap?format=rebuild','_self').then(result=>{
      process.stdout.write(JSON.stringify({result,calls}));});
    """.replace('MODULE',json.dumps(str(module)))
    result=json.loads(subprocess.check_output(['node','-e',script],text=True))
    assert result['result'] is False
    assert result['calls'][-1]['title']=='Could not export rebuild map'
    assert result['calls'][-1]['detail']=='Rebuild map is too large.'


def test_embedded_snapshot_does_not_recursively_nest_previous_vtt_transfers(saved):
    exports=saved/'exports'; exports.mkdir(exist_ok=True)
    previous=exports/'.vtt-map-previous.zip'; previous.write_bytes(b'previous transfer')
    ordinary=exports/'tester-map.png'; ordinary.write_bytes((saved/'01_relief.png').read_bytes())
    raw,_=collection(saved)
    archive,_,_,attachment=opened(raw)
    with archive, zipfile.ZipFile(io.BytesIO(attachment('/cartovox-project.cartovox'))) as snapshot:
        assert 'project/exports/.vtt-map-previous.zip' not in snapshot.namelist()
        assert snapshot.read('project/exports/tester-map.png')==ordinary.read_bytes()
    from world.project_backup import export_project_backup
    with zipfile.ZipFile(export_project_backup(str(saved),include_cache=True)) as complete:
        assert complete.read('project/exports/.vtt-map-previous.zip')==previous.read_bytes()


def test_oversized_backup_does_not_replace_a_previous_good_backup(saved,monkeypatch):
    from world import project_backup
    previous=Path(project_backup.export_project_backup(str(saved)))
    good=previous.read_bytes()
    monkeypatch.setattr(project_backup,'MAX_COMPRESSED_BYTES',512)
    with pytest.raises(ValueError,match='20 GiB import limit'):
        project_backup.export_project_backup(str(saved),include_cache=True)
    assert previous.read_bytes()==good
    assert not list(saved.glob('.tmp-cartovox-*'))


def test_finer_world_sheets_exceed_old_limits_without_dropping_hex_references(saved):
    import re
    table=hexcrawl.build(str(saved),200)
    assert 20_000 < len(table['hexes']) <= 100_000
    raw,meta=vtt_maps.build(str(saved),'atlas',300,world_material=False,
        options={'long_side':4096,'pins':False,'compass':False})
    assert meta['hexes'] > 3000 and meta['hex_note_count'] <= 2000
    expected={row['hex'] for row in hexcrawl.build(str(saved),300)['hexes']}
    archive,manifest,_,_=opened(raw)
    with archive:
        text='\n'.join(archive.read('files/'+row['vaultPath']).decode()
            for row in manifest['files'] if row['role']=='linked-note')
    assert expected <= set(re.findall(r'^\d{4,}$',text,flags=re.M))
