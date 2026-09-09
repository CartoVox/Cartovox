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
    [source('missing.csv','name,body\nA,B')],
    [source('duplicates.csv','title,title\nA,B')],
    [source('bad.csv','title,body\nA,"unterminated')],
    [source('big.md','x'*(li.MAX_FILE_BYTES+1))],
    [source(str(i)+'.md','# X') for i in range(51)],
    [source('many.csv','title\n'+'X\n'*201)],
])
def test_bad_sources_leave_no_files(tmp_path,files):
    with pytest.raises(ValueError):li.prepare(tmp_path,files)
    assert not list(tmp_path.iterdir())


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
    (world/'world_summary.json').write_text('{}');(world/'world_data.npz').write_bytes(b'unchanged terrain fixture')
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
