"""Portable provider exports preserve originals through reviewed additive lore."""
import base64
import io
import json
import stat
from pathlib import Path
import zipfile
import pytest
from world import lore_adapters as adapters, lore_import as li
from world.lore_merges import suggestions, merge


def source(name, data):
    return dict(name=name, data=base64.b64encode(data.encode() if isinstance(data,str) else data).decode())


def package(members):
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
        for name,value in members.items(): z.writestr(name,value)
    return output.getvalue()


@pytest.mark.parametrize('app',list(adapters.APPS))
def test_html_exports_preview_commit_source_retry_and_trash(tmp_path,app):
    files=[source('world.zip',package({'pages/Port.html':'<html><title>Port</title><h1>Port</h1><p>Old <b>quay</b>.</p><a href="Watch.html">watch</a><img src="../images/map.png"><script>attack()</script><a href="javascript:attack()">unsafe</a>',
        'pages/Watch.html':'<h1>Watch</h1><p>Guards the port.</p>', 'images/map.png':b'\x89PNG\r\n\x1a\nimage', 'index.html':'<a href="pages/Port.html">Menu</a>', 'theme.css':'body{}'}))]
    report,_=li.prepare(tmp_path,files,source_app=app)
    assert len(report['pages'])==2 and report['source_label']==adapters.APPS[app]
    first=report['pages'][0]
    assert '**quay**' in first['markdown'] and 'attack()' not in first['markdown']
    assert '[[Watch]]' in first['markdown'] and first['links'][0]['status']=='unique'
    assert len(report['attachments'])==1 and first['embeds']==[report['attachments'][0]['name']]
    assert len(report['adapter_skipped'])==2 and not list(tmp_path.iterdir())
    result=li.commit(tmp_path,files,report['token'],['1','2'],source_app=app)
    assert li.originals(tmp_path,result['id'])['files']==files
    assert li.commit(tmp_path,files,report['token'],['1','2'],source_app=app)['already_imported']
    root=li.batch_folder(tmp_path,result['id'])
    assert (root/'attachments'/report['attachments'][0]['name']).read_bytes().endswith(b'image')
    saved=li.read(tmp_path,result['id'])
    li.move(tmp_path,result['id'],saved['revision'])
    assert li.originals(tmp_path,result['id'],True)['files']==files
    trash=li.read(tmp_path,result['id'],True)
    li.move(tmp_path,result['id'],trash['revision'],True)
    assert li.read(tmp_path,result['id'])['report']['source_app']==app


def test_kanka_json_entry_envelope_and_sidecars_preserve_native_metadata(tmp_path):
    data={'name':'Mara','entry':'<p>Keeper [entity:17].</p>','age':42,'entity':{'id':9,'is_private':True},'traits':[{'name':'Secret','entry':'Hidden'}]}
    files=[source('campaign.zip',package({'characters/mara_9.json':json.dumps(data), 'settings/modules.json':'[]','info.json':'{}','campaign.json':'{}','gallery/11.json':'{}'}))]
    report,_=li.prepare(tmp_path,files,source_app='kanka')
    assert report['pages'][0]['title']=='Mara'
    assert '"is_private": true' in report['pages'][0]['markdown'] and 'Hidden' in report['pages'][0]['markdown']
    assert r'\[entity:17\]' in report['pages'][0]['markdown'] and len(report['adapter_skipped'])==4
    assert report['pages'][0]['entity_type']=='note'


def test_world_anvil_json_article_bbcode_and_duplicate_html(tmp_path):
    files=[source('world.zip',package({'port.json':json.dumps({'title':'Port','content':'[secret]Hidden[/secret]','template':'settlement','id':'port'}),'port.html':'<h1>Port</h1>Alternate rendering'}))]
    report,_=li.prepare(tmp_path,files,source_app='world-anvil')
    assert len(report['pages'])==1 and '[secret]Hidden[/secret]' in report['pages'][0]['markdown']
    assert 'settlement' in report['pages'][0]['markdown'] and len(report['adapter_skipped'])==1


def test_legendkeeper_markdown_aliases_local_link_and_missing_image(tmp_path):
    files=[source('wiki.zip',package({'Lore/Port.md':'---\ntitle: Port\naliases: [Landing]\n---\n# Port\n[Watch](Watch.md) ![lost](lost.png)', 'Lore/Watch.md':'# Watch\nGuards'}))]
    report,_=li.prepare(tmp_path,files,source_app='legendkeeper')
    assert report['pages'][0]['aliases']==['Landing']
    assert '[[Watch]]' in report['pages'][0]['markdown']
    assert any('Unresolved local' in w for w in report['pages'][0]['warnings'])


def test_campfire_docx_elements_reuse_validated_text_reader(tmp_path):
    from world.writing_interchange import _combined_docx
    raw=_combined_docx([{'title':'Mara','markdown':'# Mara\n\nThe ferryman.'}])
    report,_=li.prepare(tmp_path,[source('Mara.docx',raw)],source_app='campfire')
    assert 'ferryman' in report['pages'][0]['markdown']
    result=li.commit(tmp_path,[source('Mara.docx',raw)],report['token'],['1'],source_app='campfire')
    assert li.originals(tmp_path,result['id'])['files']==[source('Mara.docx',raw)]


@pytest.mark.parametrize('name',['../port.md','/port.md','C:/port.md','a\\port.md','a//port.md','a/../../port.md','bad\x01.md'])
def test_unsafe_archive_paths_never_publish(tmp_path,name):
    with pytest.raises(ValueError,match='unsafe path'):
        li.prepare(tmp_path,[source('wiki.zip',package({name:'# Port'}))],source_app='legendkeeper')
    assert not list(tmp_path.iterdir())


def test_symlink_duplicate_and_expansion_limits(tmp_path,monkeypatch):
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as z:
        info=zipfile.ZipInfo('port.md');info.external_attr=(stat.S_IFLNK|0o777)<<16;z.writestr(info,'/private/file')
    with pytest.raises(ValueError,match='symbolic'): li.prepare(tmp_path,[source('wiki.zip',output.getvalue())],source_app='kanka')
    with pytest.raises(ValueError,match='duplicate'): li.prepare(tmp_path,[source('wiki.zip',package({'Port.md':'# Port','port.md':'# Port'}))],source_app='kanka')
    monkeypatch.setattr(adapters,'MAX_EXPANDED',30)
    with pytest.raises(ValueError,match='32 MiB'): li.prepare(tmp_path,[source('wiki.zip',package({'port.md':'# Port\n'+'x'*40}))],source_app='kanka')
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('app,data',[('legendkeeper','{"elements":[]}'),('campfire','{"elements":[]}'),('world-anvil','{"nonsense":1}'),('kanka','{"entities":[]}')])
def test_unknown_native_structures_are_explicit(tmp_path,app,data):
    with pytest.raises(ValueError): li.prepare(tmp_path,[source('unknown.json',data)],source_app=app)
    assert not list(tmp_path.iterdir())


def test_adapter_choice_and_changed_source_invalidate_review(tmp_path):
    files=[source('port.html','<h1>Port</h1><p>Old quay</p>')]
    review,_=li.prepare(tmp_path,files,source_app='world-anvil')
    with pytest.raises(li.Conflict): li.commit(tmp_path,files,review['token'],['1'],source_app='campfire')
    with pytest.raises(li.Conflict): li.commit(tmp_path,[source('port.html','<h1>Port</h1>Changed')],review['token'],['1'],source_app='world-anvil')
    assert li.batch_id(files,['1'],source_app='world-anvil')!=li.batch_id(files,['1'],source_app='campfire')
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('app',list(adapters.APPS))
def test_provider_page_feeds_existing_merge_and_undo(tmp_path,app):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    root=build_professionalization_world(tmp_path)
    files=[source('Westreach.html','<h1>Westreach</h1><p>Imported harbour council.</p>')]
    report,_=li.prepare(root,files,source_app=app)
    result=li.commit(root,files,report['token'],['1'],source_app=app)
    assert 'realms:C1' in [r['id'] for r in suggestions(str(root),result['id'],'1')['suggestions']]
    merge(str(root),result['id'],'1','realms:C1')
    dossier=build_gazetteer_entry(str(root),'realms:C1')
    assert any('Imported harbour council' in p for section in dossier['sections'] for p in section.get('paragraphs',[]))
    merge(str(root),result['id'],'1',None)
    assert not li.read(root,result['id'])['merges']


def test_corrupt_member_returns_an_explicit_error_without_files(tmp_path):
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_STORED) as z:z.writestr('Port.md','# Port\nOriginal')
    raw=output.getvalue().replace(b'# Port\nOriginal',b'# Port\nTampered')
    with pytest.raises(ValueError,match='damaged'):
        li.prepare(tmp_path,[source('wiki.zip',raw)],source_app='legendkeeper')
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('value',[{'name':'kanka'},True,'unknown'])
def test_invalid_adapter_is_reported_without_writing(tmp_path,value):
    with pytest.raises(ValueError,match='supported lore source'):
        li.prepare(tmp_path,[source('port.html','<h1>Port</h1>')],source_app=value)
    assert not list(tmp_path.iterdir())


def test_portable_pages_and_original_archive_travel_in_project_backup(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.project_backup import _world_files
    root=build_professionalization_world(tmp_path)
    files=[source('wiki.zip',package({'Port.md':'# Port\nAuthor original.'}))]
    report,_=li.prepare(root,files,source_app='legendkeeper')
    result=li.commit(root,files,report['token'],['1'],source_app='legendkeeper')
    paths={Path(name).relative_to(root).as_posix() for name,_ in _world_files(root)}
    prefix='codex/Imported lore/'+result['id']
    assert prefix+'/Port.md' in paths and prefix+'/.import/originals.json' in paths
