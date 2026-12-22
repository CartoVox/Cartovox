"""Reviewed lore pages preserve sources, author work and recovery boundaries."""
import base64
import json
from pathlib import Path
import zipfile
import pytest
from world import lore_import as li
from world.manuscript import list_link_targets


def source(name,text):
    return dict(name=name,data=base64.b64encode(text.encode('utf-8') if isinstance(text,str) else text).decode())


def imported(root,files):
    report,_=li.prepare(root,files)
    return li.commit(root,files,report['token'],[p['id'] for p in report['pages'] if not p['error']])


def test_csv_review_accounts_for_rows_extra_fields_and_links(tmp_path):
    files=[source('places.csv','title,kind,body,aliases,links,population\nEast Quay,place,"Old dock, new cranes",Old Landing,[[Watch]],100\nWatch,faction,Guards.,The Watch,[[Unknown]],\n,place,Broken,,,\nEast Quay,note,Another dock.,,,\n')]
    report,_=li.prepare(tmp_path,files)
    assert len(report['pages'])==4
    first=report['pages'][0]
    assert first['unknown']==['population'] and '100' in first['markdown']
    assert first['links'][0]['status']=='unique'
    assert report['pages'][1]['links'][0]['status']=='unresolved'
    assert report['pages'][2]['error']=='A title is required.'
    assert first['warnings'] and report['pages'][3]['file']!=first['file']
    assert not list(tmp_path.iterdir())
    result=li.commit(tmp_path,files,report['token'],['1','2'])
    stored=li.read(tmp_path,result['id'])['report']
    assert [p['imported'] for p in stored['pages']]==[True,True,False,False]
    assert li.originals(tmp_path,result['id'])['files']==files
    targets=list_link_targets(str(tmp_path))['targets']
    assert {t['title'] for t in targets}=={'East Quay','Watch'}


def test_markdown_preserves_unicode_crlf_frontmatter_and_original_bytes(tmp_path):
    raw='\ufeff---\r\ntags: [coast]\r\n---\r\n# Éast Port\r\n\r\n[[Harbor]] ![[image.png]]\r\n'
    files=[source('port.md',raw)]
    result=imported(tmp_path,files)
    report=li.read(tmp_path,result['id'])['report']
    # Path.read_text normalizes line endings; the stored file retains input CRLF.
    page=report['pages'][0]
    path=li.batch_folder(tmp_path,result['id'])/page['file']
    assert path.read_bytes()==raw.lstrip('\ufeff').encode()
    assert li.originals(tmp_path,result['id'])['files']==files
    assert page['warnings'] and page['title']=='Éast Port'


@pytest.mark.parametrize('files',[
    [],[source('../escape.md','x')],[source('wrong.zip','x')],
    [source('binary.md',b'\xff')],[source('control.md','x\x00y')],
    [source('headerless.csv','')],
    [source('duplicates.csv','title,title\nA,B')],
    [source('bad.csv','title,body\nA,"unterminated')],
    [source('big.md','x'*(li.MAX_FILE_BYTES+1))],
    [source(str(i)+'.md','# X') for i in range(51)],
    [source('many.csv','title\n'+'X\n'*601)],
])
def test_bad_sources_leave_no_files(tmp_path,files):
    with pytest.raises(ValueError):li.prepare(tmp_path,files)
    assert not list(tmp_path.iterdir())


def test_csv_columns_are_read_by_their_common_names(tmp_path):
    files=[source('places.csv','Name,Category,Notes,Lat,Lng,Population\nAshford,place,A ford.,10.5,20.25,900\n')]
    report,_=li.prepare(tmp_path,files)
    roles={'Name':'title','Category':'kind','Notes':'body','Lat':'latitude','Lng':'longitude','Population':'field'}
    assert report['columns']==[dict(source=0,key='0',name='places.csv',headers=['Name','Category','Notes','Lat','Lng','Population'],
                                    roles=roles,suggested=roles,chosen=False,error='',note='')]
    page=report['pages'][0]
    assert (page['title'],page['kind'],page['fields'])==('Ashford','place',{'Population':'900'})
    assert 'A ford.' in page['markdown'] and page['source_coordinates']=={'latitude':'10.5','longitude':'20.25'}
    # The exact name wins over a common word for the same role.
    report,_=li.prepare(tmp_path,[source('both.csv','name,title\nFirst,Second\n')])
    assert report['columns'][0]['roles']=={'name':'field','title':'title'} and report['pages'][0]['title']=='Second'


def test_a_csv_without_a_title_column_asks_for_one_instead_of_failing(tmp_path):
    files=[source('people.csv','Who,Colour,Secret\nMara,red,hidden\nTeo,blue,also hidden\n')]
    report,_=li.prepare(tmp_path,files)
    assert report['pages']==[] and report['columns'][0]['error'].startswith('Choose the column')
    with pytest.raises(ValueError):li.commit(tmp_path,files,report['token'],['1'])
    columns={'0':{'Who':'title','Colour':'field','Secret':'skip'}}
    report,_=li.prepare(tmp_path,files,columns=columns)
    assert [page['title'] for page in report['pages']]==['Mara','Teo']
    assert report['columns'][0]['chosen'] and report['pages'][0]['fields']=={'Colour':'red'}
    assert 'hidden' not in report['pages'][0]['markdown']
    result=li.commit(tmp_path,files,report['token'],['1','2'],columns=columns)
    assert li.read(tmp_path,result['id'])['report']['columns'][0]['roles']['Secret']=='skip'
    # The same rows read with other roles are another import.
    other={'0':{'Who':'title','Colour':'kind','Secret':'skip'}}
    report,_=li.prepare(tmp_path,files,columns=other)
    assert report['pages'][0]['kind']=='red'
    assert li.batch_id(files,['1','2'],{},columns)!=li.batch_id(files,['1','2'],{},other)
    assert not list((tmp_path/'codex'/'Imported lore'/result['id']).glob('*hidden*'))


@pytest.mark.parametrize('columns',[
    {'0':{'Who':'title','Colour':'title','Secret':'skip'}},
    {'0':{'Who':'title','Colour':'field'}},
    {'0':{'Who':'title','Colour':'field','Secret':'nonsense'}},
    {'1':{'Who':'title'}},
    [],
])
def test_column_roles_must_describe_the_file(tmp_path,columns):
    files=[source('people.csv','Who,Colour,Secret\nMara,red,hidden\n')]
    with pytest.raises(ValueError):li.prepare(tmp_path,files,columns=columns)


def test_stale_review_and_invalid_selection_preserve_vault(tmp_path):
    files=[source('notes.md','# Harbor\n[[Watch]]')]
    report,_=li.prepare(tmp_path,files)
    folder=tmp_path/'codex';folder.mkdir();(folder/'Watch.md').write_text('My existing note')
    with pytest.raises(li.Conflict):li.commit(tmp_path,files,report['token'],['1'])
    fresh,_=li.prepare(tmp_path,files)
    with pytest.raises(ValueError):li.commit(tmp_path,files,fresh['token'],['2'])
    with pytest.raises(ValueError):li.commit(tmp_path,files,fresh['token'],['1','1'])
    assert (folder/'Watch.md').read_text()=='My existing note'


def test_retry_is_idempotent_and_trash_restore_keeps_edited_pages(tmp_path):
    files=[source('a.md','# Harbor\nFirst text')]
    review,_=li.prepare(tmp_path,files)
    result=li.commit(tmp_path,files,review['token'],['1'])
    assert li.commit(tmp_path,files,review['token'],['1'])['already_imported']
    item=li.list_batches(tmp_path)['batches'][0]
    page=li.batch_folder(tmp_path,result['id'])/'Harbor.md';page.write_text('# Harbor\nAuthor edit')
    with pytest.raises(li.Conflict):li.move(tmp_path,result['id'],item['revision'])
    item=li.list_batches(tmp_path)['batches'][0]
    moved=li.move(tmp_path,item['id'],item['revision'])['batches'][0]
    assert moved['trash'] and not list_link_targets(str(tmp_path))['targets']
    with pytest.raises(li.Conflict):li.commit(tmp_path,files,review['token'],['1'])
    restored=li.move(tmp_path,item['id'],moved['revision'],True)['batches'][0]
    assert not restored['trash'] and page.read_text().endswith('Author edit')
    assert li.originals(tmp_path,item['id'])['files']==files


def test_failed_publication_rolls_back_and_ignores_interrupted_staging(tmp_path,monkeypatch):
    files=[source('a.md','# A')]
    (tmp_path/'.tmp-lore-interrupted').mkdir()
    def fail(*args):raise OSError('disk error')
    monkeypatch.setattr(li.os,'rename',fail)
    with pytest.raises(OSError):imported(tmp_path,files)
    assert li.list_batches(tmp_path)['batches']==[]
    assert list(tmp_path.glob('.tmp-lore-*'))==[tmp_path/'.tmp-lore-interrupted']


def test_symlinks_cannot_redirect_import_or_recovery(tmp_path):
    outside=tmp_path/'outside';outside.mkdir()
    world=tmp_path/'world';world.mkdir();(world/'codex').symlink_to(outside,target_is_directory=True)
    files=[source('a.md','# A')]
    with pytest.raises(ValueError):imported(world,files)
    assert not list(outside.iterdir())
    (world/'codex').unlink();result=imported(world,files)
    folder=li.batch_folder(world,result['id']);(folder/'.import/originals.json').unlink();(folder/'.import/originals.json').symlink_to(outside/'secret')
    with pytest.raises(ValueError):li.originals(world,result['id'])
    with pytest.raises(ValueError):imported(world,files)


def test_capacity_and_changed_destination_are_explicit(tmp_path,monkeypatch):
    files=[source('a.md','# A')];result=imported(tmp_path,files)
    monkeypatch.setattr(li,'MAX_BATCHES',1)
    with pytest.raises(ValueError,match='100'):imported(tmp_path,[source('b.md','# B')])
    row=li.list_batches(tmp_path)['batches'][0]
    destination=li.batch_folder(tmp_path,row['id'],True);destination.mkdir(parents=True)
    with pytest.raises(li.Conflict):li.move(tmp_path,row['id'],row['revision'])
    assert li.read(tmp_path,result['id'])['report']['selected']==['1']


def test_project_backup_and_writing_exports_include_active_pages_and_sources(tmp_path):
    from world.project_backup import _world_files
    from world.writing_interchange import _collect_pages
    result=imported(tmp_path,[source('a.md','# Harbor\nMy notes')])
    members={relative for _,relative in _world_files(str(tmp_path))}
    prefix=li.ACTIVE+'/'+result['id']
    assert prefix+'/Harbor.md' in members
    assert prefix+'/.import/originals.json' in members
    assert prefix+'/.import/report.json' in members
    assert any(page['source'].endswith('Harbor.md') for page in _collect_pages(str(tmp_path)))
    row=li.list_batches(tmp_path)['batches'][0];li.move(tmp_path,row['id'],row['revision'])
    with pytest.raises(FileNotFoundError):_collect_pages(str(tmp_path))
    assert any(relative.startswith(li.TRASH) for _,relative in _world_files(str(tmp_path)))


def test_route_rejects_unreviewed_commits_and_conflicts(tmp_path):
    from studio_routes.world_actions import post_lore_import
    files=[source('a.md','# A')]
    def call(body):return post_lore_import('world_test',str(tmp_path),body,{})
    assert call({'action':'commit','files':files,'token':'invalid','selected':['1']}).status==409
    preview=call({'action':'preview','files':files});assert preview.status==200
    saved=call({'action':'commit','files':files,'token':preview.body['token'],'selected':['1']});assert saved.status==200
    assert call({'action':'read','id':saved.body['id'],'trash':'false'}).status==400
    assert call({'action':'unknown'}).status==400


def test_empty_markdown_is_reviewable_but_cannot_be_selected(tmp_path):
    files=[source('empty.md','')]
    report,_=li.prepare(tmp_path,files)
    assert report['pages'][0]['error']=='The page is empty.'
    with pytest.raises(ValueError):li.commit(tmp_path,files,report['token'],['1'])


def test_world_backup_roundtrip_preserves_active_and_trashed_batches(tmp_path):
    from world.project_backup import export_project_backup,import_project_backup
    world=tmp_path/'original';world.mkdir()
    (world/'world.json').write_text(json.dumps({'id':'world_original','name':'QA','active_revision':'r0001'}))
    (world/'world_summary.json').write_text('{"name":"QA"}');(world/'world_data.npz').write_bytes(b'unchanged terrain fixture')
    active=imported(world,[source('a.md','# A')]);removed=imported(world,[source('b.md','# B')])
    row=next(x for x in li.list_batches(world)['batches'] if x['id']==removed['id'])
    li.move(world,row['id'],row['revision'])
    archive=export_project_backup(str(world));destination=tmp_path/'restored';destination.mkdir()
    restored=destination/import_project_backup(archive,str(destination))['world_id']
    assert li.list_batches(restored)==li.list_batches(world)
    assert li.originals(restored,active['id'])==li.originals(world,active['id'])
    trashed=next(x for x in li.list_batches(restored)['batches'] if x['trash'])
    li.move(restored,trashed['id'],trashed['revision'],True)
    assert (restored/'world_data.npz').read_bytes()==b'unchanged terrain fixture'


def test_portable_filenames_and_source_integrity(tmp_path):
    result=imported(tmp_path,[source('a.md','# CON'),source('b.md','# '+'🌊'*100)])
    folder=li.batch_folder(tmp_path,result['id'])
    assert (folder/'Page CON.md').exists()
    assert all(len(path.name.encode())<255 for path in folder.iterdir())
    originals=folder/'.import/originals.json'
    originals.write_text(json.dumps([source('a.md','# changed'),source('b.md','# '+'🌊'*100)]))
    with pytest.raises(ValueError,match='checksum'):li.originals(tmp_path,result['id'])


@pytest.mark.parametrize('point', [True, {}, {'lat':True,'lon':0}, {'lat':91,'lon':0}, {'lat':0,'lon':181}, {'lat':float('nan'),'lon':0}, {'lat':0,'lon':float('inf')}, {'lat':'2','lon':0}])
def test_location_rejects_invalid_coordinates(tmp_path,point):
    saved=imported(tmp_path,[source('a.md','# A')])
    with pytest.raises(ValueError):li.change_location(tmp_path,saved['id'],saved['revision'],page_id='1',point=point)
    assert li.read(tmp_path,saved['id'])['locations']['points']=={}


def test_location_history_conflicts_and_immutable_sources(tmp_path):
    files=[source('a.md','# A'),source('b.md','# B')]
    report,_=li.prepare(tmp_path,files)
    saved=li.commit(tmp_path,files,report['token'],['1'])
    folder=li.batch_folder(tmp_path,saved['id'])
    before={str(p.relative_to(folder)):p.read_bytes() for p in folder.rglob('*') if p.is_file()}
    with pytest.raises(ValueError):li.change_location(tmp_path,saved['id'],saved['revision'],page_id='2',point={'lat':0,'lon':0})
    def change(**kwargs):
        row=li.read(tmp_path,saved['id'])
        return li.change_location(tmp_path,saved['id'],row['revision'],**kwargs)
    first=change(page_id='1',point={'lat':90,'lon':180})
    assert change(page_id='1',point={'lat':90,'lon':180})==first
    with pytest.raises(li.Conflict):li.change_location(tmp_path,saved['id'],saved['revision'],page_id='1',point=None)
    change(page_id='1',point=None)
    assert change(operation='undo')['locations']['points']=={'1':{'lat':90.,'lon':180.}}
    assert change(operation='redo')['locations']['points']=={}
    for i in range(24):change(page_id='1',point={'lat':i,'lon':-180})
    assert len(li.read(tmp_path,saved['id'])['locations']['undo'])==20
    change(operation='undo')
    assert not change(page_id='1',point={'lat':-90,'lon':0})['locations']['redo']
    assert all((folder/name).read_bytes()==raw for name,raw in before.items())


def test_location_atomic_failure_and_corrupt_batch_isolation(tmp_path,monkeypatch):
    from world import manifest
    saved=imported(tmp_path,[source('a.md','# A')])
    other=imported(tmp_path,[source('b.md','# B')])
    def setpoint(item):
        row=li.read(tmp_path,item['id'])
        return li.change_location(tmp_path,item['id'],row['revision'],page_id='1',point={'lat':1,'lon':2})
    first=setpoint(saved);setpoint(other)
    def fail(*args):raise OSError('disk full')
    with monkeypatch.context() as m:
        m.setattr(manifest,'atomic_write_json',fail)
        with pytest.raises(OSError):li.change_location(tmp_path,saved['id'],first['revision'],page_id='1',point=None)
    assert li.read(tmp_path,saved['id'])==first
    (li.batch_folder(tmp_path,other['id'])/'.import/locations.json').write_text('{bad')
    features,warnings=li.mapped_pages(tmp_path)
    assert len(features)==1 and features[0]['batch_id']==saved['id'] and len(warnings)==1


def test_location_overlay_trash_restore_and_backup(tmp_path):
    from world.lore_map import build_lore_overlay
    from world.project_backup import export_project_backup,import_project_backup
    world=tmp_path/'original';world.mkdir()
    (world/'world.json').write_text(json.dumps({'id':'world_original','name':'QA','active_revision':'r0001'}))
    (world/'world_summary.json').write_text('{"name":"QA"}');(world/'world_data.npz').write_bytes(b'unchanged terrain fixture')
    item=imported(world,[source('a.md','# A')]);identifier=item['id']
    row=li.change_location(world,identifier,item['revision'],page_id='1',point={'lat':-90,'lon':180})
    features=build_lore_overlay(str(world))['features']
    pin=next(x for x in features if x.get('source')=='imported_lore')
    assert pin['category']=='imported_notes' and pin['batch_id']==identifier and pin['lon']==180
    trashed=li.move(world,identifier,row['revision'])['batches'][0]
    assert li.mapped_pages(world)==([],[])
    archive=export_project_backup(str(world));destination=tmp_path/'restored';destination.mkdir()
    restored=destination/import_project_backup(archive,str(destination))['world_id']
    li.move(restored,identifier,trashed['revision'],True)
    assert li.read(restored,identifier)['locations']==row['locations']
    assert li.mapped_pages(restored)[0][0]['id']==pin['id']
    assert (restored/'world_data.npz').read_bytes()==b'unchanged terrain fixture'


def test_location_route_and_geographic_export(tmp_path):
    import subprocess
    from studio_routes.world_actions import post_lore_import
    item=imported(tmp_path,[source('a.md','# A')])
    body=dict(action='location',id=item['id'],revision=item['revision'],page_id='1',point={'lat':10,'lon':-20})
    result=post_lore_import('world_test',str(tmp_path),body,{})
    assert result.status==200 and result.body['locations']['points']['1']['lon']==-20
    assert post_lore_import('world_test',str(tmp_path),body,{}).status==409
    script="""
    const assert=require('node:assert/strict');
    global.AtlasMapProjection={pointToLatLon:()=>{throw Error('wrong projection');}};
    const api=require('./web/lore-location.js');
    assert.deepEqual(api.pointAt({left:10,top:20,width:100,height:50},35,50),{lat:-18,lon:-90});
    assert.deepEqual(api.pointAt({left:0,top:0,width:100,height:50},100,0),{lat:90,lon:180});
    assert.equal(api.pointAt({left:0,top:0,width:100,height:50},101,0),null);
    const json=api.geojson({id:'batch',pages:[{id:'1',title:'A',kind:'place',file:'A.md'}]},{'1':{lat:10,lon:-20}});
    assert.deepEqual(json.features[0].geometry.coordinates,[-20,10]);
    assert.equal(json.features[0].properties.codex_page,'codex/Imported lore/batch/A.md');
    """
    subprocess.run(['node','-e',script],cwd=Path(__file__).resolve().parents[1],check=True)



def test_same_named_imported_notes_keep_distinct_map_identities(tmp_path):
    from world.lore_map import build_lore_overlay
    (tmp_path/'world_summary.json').write_text('{"name":"QA"}')
    item=imported(tmp_path,[source('a.md','# Harbor'),source('b.md','# Harbor')])
    for page_id in ['1','2']:
        row=li.read(tmp_path,item['id'])
        li.change_location(tmp_path,item['id'],row['revision'],page_id=page_id,point={'lat':0,'lon':0})
    features=build_lore_overlay(str(tmp_path))['features']
    assert len(features)==2 and len({f['id'] for f in features})==2
    from world.annotations import catalogue
    catalog=catalogue(str(tmp_path))
    assert {row['feature_id'] for row in catalog['annotations'] if row['system']=='lore'}=={f['id'] for f in features}


def test_a_note_can_hold_several_pins_with_one_undo_step_each(tmp_path):
    item=imported(tmp_path,[source('a.md','# A')]);identifier=item['id']
    def change(**kwargs):
        row=li.read(tmp_path,identifier)
        return li.change_location(tmp_path,identifier,row['revision'],page_id='1',**kwargs)
    # Adding to a note with no location gives it its location.
    first=change(operation='add',point={'lat':10,'lon':20})
    assert first['locations']['points']=={'1':{'lat':10.,'lon':20.}} and first['locations']['extras']=={}
    change(operation='add',point={'lat':11,'lon':21});third=change(operation='add',point={'lat':12,'lon':22})
    assert li.pins(third['locations'],'1')==[{'lat':10.,'lon':20.},{'lat':11.,'lon':21.},{'lat':12.,'lon':22.}]
    assert third['entities']==[] and third['locations']['extras']['1'][1]=={'lat':12.,'lon':22.}
    # Every pin is its own marker; the first keeps the page's own feature id.
    features,_warnings=li.mapped_pages(tmp_path)
    assert [x['pin'] for x in features]==[1,2,3]
    assert sorted(x['id'] for x in features)==sorted(['imported_'+identifier+'_1','imported_'+identifier+'_1_pin2','imported_'+identifier+'_1_pin3'])
    # Removing the location lets the next pin take its place.
    moved=change(operation='set',point=None)
    assert li.pins(moved['locations'],'1')==[{'lat':11.,'lon':21.},{'lat':12.,'lon':22.}]
    removed=change(operation='remove',index=1)
    assert li.pins(removed['locations'],'1')==[{'lat':11.,'lon':21.}] and removed['locations']['extras']=={}
    assert li.pins(change(operation='undo')['locations'],'1')[1]=={'lat':12.,'lon':22.}
    with pytest.raises(ValueError,match='saved pin'):change(operation='remove',index=5)
    for n in range(6):change(operation='add',point={'lat':n,'lon':-n})
    with pytest.raises(ValueError,match='at most 8 pins'):change(operation='add',point={'lat':1,'lon':1})


def test_a_version_one_location_file_is_read_with_its_history(tmp_path):
    item=imported(tmp_path,[source('a.md','# A')]);identifier=item['id']
    path=li.batch_folder(tmp_path,identifier)/'.import/locations.json'
    path.write_text(json.dumps({'version':1,'points':{'1':{'lat':5,'lon':6}},'undo':[{}],'redo':[]}))
    state=li.read(tmp_path,identifier)['locations']
    assert state['version']==2 and state['extras']=={} and state['undo']==[{'points':{},'extras':{}}]
    undone=li.change_location(tmp_path,identifier,li.read(tmp_path,identifier)['revision'],operation='undo')
    assert undone['locations']['points']=={}
    assert json.loads(path.read_text())['version']==2


def test_the_geographic_export_carries_every_pin():
    import shutil
    import subprocess
    node=shutil.which('node')
    if not node: pytest.skip('node is required')
    script="""
    const assert=require('node:assert/strict');
    const api=require('./web/lore-location.js');
    const report={id:'batch',pages:[{id:'1',title:'A',kind:'place',file:'A.md'},{id:'2',title:'B',kind:'place',file:'B.md'}]};
    const json=api.geojson(report,{'1':{lat:10,lon:-20}},{'1':[{lat:11,lon:-21},{lat:12,lon:-22}]});
    assert.deepEqual(json.features.map(f=>f.id),['imported_batch_1','imported_batch_1_pin2','imported_batch_1_pin3']);
    assert.deepEqual(json.features.map(f=>f.properties.pin),[1,2,3]);
    assert.deepEqual(api.pinsOf(report.pages[1],{},{}),[]);
    assert.equal(api.MAX_PINS,8);
    """
    subprocess.run([node,'-e',script],cwd=Path(__file__).resolve().parents[1],check=True)


FRONT='''---
title: "Ashford"
aliases: [the Ford, Ash Ford]
type: place
location: [12.5, -40.25]
tags:
  - town
  - river
founded: Year 312
---
# A heading that is not the title

A river town on [[the Ford]].
'''


def test_front_matter_names_the_page_and_the_page_keeps_it(tmp_path):
    files=[source('ashford.md',FRONT)]
    report,_=li.prepare(tmp_path,files)
    page=report['pages'][0]
    assert page['title']=='Ashford' and page['kind']=='place'
    assert page['aliases']==['the Ford','Ash Ford']
    assert page['source_coordinates']=={'latitude':'12.5','longitude':'-40.25'}
    assert page['unknown']==['tags','founded']
    assert 'Front matter read: aliases, location, title, type' in page['warnings'][0]
    # Its own alias resolves the link inside it.
    assert page['links'][0]['target']=='the Ford' and page['links'][0]['status']=='unique'
    result=li.commit(tmp_path,files,report['token'],['1'])
    stored=li.read(tmp_path,result['id'])['report']['pages'][0]
    assert (li.batch_folder(tmp_path,result['id'])/stored['file']).read_text()==FRONT


def test_front_matter_coordinates_place_a_record_when_asked(tmp_path):
    files=[source('ashford.md',FRONT)]
    report,_=li.prepare(tmp_path,files,{'1':{'type':'place','coordinates':True}})
    assert report['pages'][0]['import_point']=={'lat':12.5,'lon':-40.25}
    assert not report['pages'][0]['error']


def test_an_earlier_imports_aliases_resolve_links_in_a_later_one(tmp_path):
    imported(tmp_path,[source('ashford.md',FRONT)])
    assert ('Ash Ford',) == tuple(alias for alias, _ in li.alias_registry(tmp_path) if alias=='Ash Ford')
    later=[source('road.md','# The North Road\n\nIt ends at [[Ash Ford]] and [[Nowhere]].\n')]
    report,_=li.prepare(tmp_path,later)
    links={row['target']:row for row in report['pages'][0]['links']}
    assert links['Ash Ford']['status']=='unique'
    assert links['Ash Ford']['existing'][0].endswith('.md')
    assert links['Nowhere']['status']=='unresolved'


def test_front_matter_that_is_not_the_simple_kind_is_kept_not_guessed():
    fields,body=li.front_matter('---\nmeta:\n  nested: {a: 1}\nplain: yes\n---\nBody')
    assert fields['plain']=='yes' and body=='Body'
    assert li.front_matter('No front matter')==({},'No front matter')
    assert li.front_matter('---\nunterminated: true\nBody')[0]=={}


def _png_bytes(colour=(200, 40, 40)):
    import io
    from PIL import Image
    stream = io.BytesIO(); Image.new('RGB', (8, 6), colour).save(stream, format='PNG')
    return stream.getvalue()


def test_images_a_page_embeds_are_kept_beside_it_and_travel_with_the_vault(tmp_path):
    from world.codex import pack_codex_vault
    page = '# The Harbour\n\n![[harbour map.png]]\n\nSee [[Old Quay]] and ![[missing.png]].\n'
    files = [source('harbour.md', page), source('harbour map.png', _png_bytes()),
             source('spare.png', _png_bytes((10, 10, 200)))]
    report, _ = li.prepare(tmp_path, files)
    assert len(report['pages']) == 1
    page_row = report['pages'][0]
    assert page_row['embeds'] == ['harbour map.png', 'missing.png']
    assert [link['target'] for link in page_row['links']] == ['Old Quay']
    assert any('missing.png' in warning for warning in page_row['warnings'])
    rows = {row['name']: row for row in report['attachments']}
    assert rows['harbour map.png']['pages'] == ['1'] and rows['spare.png']['pages'] == []
    result = li.commit(tmp_path, files, report['token'], ['1'])
    stored = li.batch_folder(tmp_path, result['id']) / 'attachments' / 'harbour map.png'
    assert stored.read_bytes() == _png_bytes()
    assert li.read(tmp_path, result['id'])['report']['attachments'][0]['name'] == 'harbour map.png'
    (tmp_path / 'codex' / '_generated').mkdir(parents=True, exist_ok=True)
    import zipfile
    with zipfile.ZipFile(pack_codex_vault(str(tmp_path))) as vault:
        assert any(name.endswith('attachments/harbour map.png') for name in vault.namelist())


@pytest.mark.parametrize('name,data,message', [
    ('fake.png', b'not a png', 'not the image its name says'),
    ('huge.png', b'\x89PNG\r\n\x1a\n' + b'0' * (8 * 1024 * 1024), 'at most 8 MiB'),
])
def test_an_attachment_is_checked_by_its_own_bytes_and_size(tmp_path, name, data, message):
    with pytest.raises(ValueError, match=message):
        li.prepare(tmp_path, [source('page.md', '# Page\n'), source(name, data)])


def test_a_batch_of_only_images_has_no_pages_to_import(tmp_path):
    with pytest.raises(ValueError):
        li.prepare(tmp_path, [source('lonely.png', _png_bytes())])


def test_an_imported_page_can_be_edited_undone_and_redone(tmp_path):
    files=[source('notes.md','# Harbor\nOld quay.\n'),source('watch.md','# Watch\nGuards.\n')]
    result=imported(tmp_path,files)
    opened=li.read(tmp_path,result['id'])
    assert opened['edits']=={'edited':[],'undo':0,'redo':0}
    page=opened['report']['pages'][0]
    path=li.batch_folder(tmp_path,result['id'])/page['file']
    changed=li.edit_page(tmp_path,result['id'],opened['revision'],page_id='1',markdown='# Harbor\nNew quay by [[Watch]].\n')
    assert path.read_text()=='# Harbor\nNew quay by [[Watch]].\n'
    assert changed['edits']=={'edited':['1'],'undo':1,'redo':0}
    edited=changed['report']['pages'][0]
    assert edited['edited'] and edited['links'][0]['status']=='unique' and edited['links'][0]['pages']==['2']
    # The source stays exactly as it came in.
    assert li.originals(tmp_path,result['id'])['files']==files
    # A stale revision is refused.
    with pytest.raises(li.Conflict):
        li.edit_page(tmp_path,result['id'],opened['revision'],page_id='1',markdown='# Harbor\nlost\n')
    undone=li.edit_page(tmp_path,result['id'],changed['revision'],operation='undo')
    assert path.read_text()=='# Harbor\nOld quay.\n' and undone['edits']=={'edited':[],'undo':0,'redo':1}
    redone=li.edit_page(tmp_path,result['id'],undone['revision'],operation='redo')
    assert path.read_text()=='# Harbor\nNew quay by [[Watch]].\n' and redone['edits']['undo']==1
    with pytest.raises(ValueError):li.edit_page(tmp_path,result['id'],redone['revision'],operation='redo')


@pytest.mark.parametrize('page_id,markdown',[('9','# X'),('1','bad\x00text'),('1',None),('1','x'*(li.MAX_FILE_BYTES+1))])
def test_page_edits_are_checked(tmp_path,page_id,markdown):
    result=imported(tmp_path,[source('notes.md','# Harbor\n')])
    opened=li.read(tmp_path,result['id'])
    with pytest.raises(ValueError):
        li.edit_page(tmp_path,result['id'],opened['revision'],page_id=page_id,markdown=markdown)


def test_a_batch_in_trash_is_not_edited(tmp_path):
    result=imported(tmp_path,[source('notes.md','# Harbor\n')])
    opened=li.read(tmp_path,result['id'])
    li.move(tmp_path,result['id'],opened['revision'])
    trashed=li.read(tmp_path,result['id'],True)
    with pytest.raises(ValueError):
        li.edit_page(tmp_path,result['id'],trashed['revision'],page_id='1',markdown='# Harbor\nx\n')


def test_a_whole_azgaar_map_of_lore_fits_one_batch():
    """One export cannot be split, so the provinces past the old 200 pages
    could never be brought in at all."""
    provinces = [dict(i=i, name=f'Province {i}', state=1) for i in range(1, 321)]
    document = dict(info=dict(width=400, height=200), pack=dict(
        states=[dict(i=0, name='Neutrals'), dict(i=1, name='Ardenne')],
        cultures=[], religions=[], provinces=[0, *provinces], burgs=[], cells=[]))
    pages = li.azgaar_pages(0, 'map.json', json.dumps(document))
    assert len(pages) == 321
    assert not any('fit one batch' in note for page in pages for note in page['warnings'])


def test_long_link_and_alias_lists_are_not_cut_in_silence():
    text = ' '.join(f'[[Place {i}]]' for i in range(180))
    assert len(li.wiki_targets(text)) == 180
    page, = li.geojson_pages(0, 'a.geojson', json.dumps(dict(type='FeatureCollection', features=[dict(
        type='Feature', geometry=dict(type='Point', coordinates=[1, 2]),
        properties=dict(name='Old Town', aliases=[f'Name {i}' for i in range(34)]))])))
    assert len(page['aliases']) == 30 and 'Name 33' in page['markdown']
    assert any('34 aliases' in note for note in page['warnings'])
