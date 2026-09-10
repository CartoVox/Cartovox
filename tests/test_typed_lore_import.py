"""Typed author records retain source provenance and the atomic import boundary."""
import json
import pytest
from world import lore_import as li
from test_lore_import import source


def choice(kind,coordinates=False):return {'type':kind,'coordinates':coordinates}
def save(root,files,conversion,selected=None):
    review,_=li.prepare(root,files,conversion)
    return li.commit(root,files,review['token'],selected or [p['id'] for p in review['pages'] if not p['error']],conversion)


def test_types_are_explicit_and_source_fields_are_preserved(tmp_path):
    files=[source('lore.csv','title,kind,body,aliases,latitude,longitude,extra\nHarbor,place,Old quay.,Port;Landing,12.5,-45,Keep me\nWatch,faction,Guardians.,,,,\nCaptain,character,Leads them.,,,,\nStorm,event,The old storm.,,,,\n'),source('draft.md','# Draft\n---\ntype: event\n---\n[[Watch]]')]
    preview,_=li.prepare(tmp_path,files)
    assert all(p['entity_type']=='note' and p['import_point'] is None for p in preview['pages'])
    conversion={str(i):choice(kind,i==1) for i,kind in enumerate(['place','faction','character','event','character'],1)}
    result=save(tmp_path,files,conversion)
    records=result['entities'];assert [x['type'] for x in records]==['place','faction','character','event','character']
    assert records[0]['name']=='Harbor' and records[0]['aliases']==['Port','Landing']
    assert records[0]['location']=={'lat':12.5,'lon':-45}
    assert 'Keep me' in records[0]['markdown'] and '[[Watch]]' in records[4]['markdown']
    assert records[0]['source']==dict(batch_id=result['id'],page_id='1',file='lore.csv',row=2,sha256=li.digest(li.decode_files(files)[0]['raw']))
    assert li.originals(tmp_path,result['id'])['files']==files
    assert not (tmp_path/'lore.json').exists()


@pytest.mark.parametrize('conversion',[[],{'9':choice('place')},{'1':{'type':'place'}},{'1':choice('nation')},{'1':choice('place',1)},{'1':choice('character',True)}])
def test_invalid_conversion_is_atomic(tmp_path,conversion):
    with pytest.raises(ValueError):li.prepare(tmp_path,[source('a.md','# A')],conversion)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('latitude,longitude',[('nan','2'),('91','2'),('0','181'),('','0'),('0','inf')])
def test_coordinate_errors_are_reviewable_and_can_be_kept_as_text(tmp_path,latitude,longitude):
    files=[source('a.csv',f'title,latitude,longitude\nPort,{latitude},{longitude}')]
    conversion={'1':choice('place',True)};report,_=li.prepare(tmp_path,files,conversion)
    assert report['pages'][0]['error'] and report['pages'][0]['import_point'] is None
    with pytest.raises(ValueError):li.commit(tmp_path,files,report['token'],['1'],conversion)
    assert save(tmp_path,files,{'1':choice('place')})['entities'][0]['location'] is None


def test_conversion_token_retry_selection_and_latest_page_text(tmp_path):
    files=[source('a.md','# A'),source('b.md','# B')];conversion={'1':choice('character'),'2':choice('place')}
    review,_=li.prepare(tmp_path,files)
    with pytest.raises(li.Conflict):li.commit(tmp_path,files,review['token'],['1'],conversion)
    review,_=li.prepare(tmp_path,files,conversion)
    saved=li.commit(tmp_path,files,review['token'],['1'],conversion)
    assert len(saved['entities'])==1 and not saved['locations']['points']
    page=li.batch_folder(tmp_path,saved['id'])/'A.md';page.write_text('# A\nAn author edit')
    retry=li.commit(tmp_path,files,review['token'],['1'],conversion)
    assert retry['already_imported'] and retry['entities'][0]['markdown'].endswith('An author edit')
    # Choices on skipped pages do not create another copy of the selected record.
    other={'1':choice('character')};assert save(tmp_path,files,other,['1'])['id']==saved['id']
    assert len(li.list_batches(tmp_path)['batches'])==1


def test_location_authority_undo_trash_backup_and_identity(tmp_path):
    from world.project_backup import export_project_backup,import_project_backup
    from world.lore_map import build_lore_overlay
    world=tmp_path/'world';world.mkdir()
    (world/'world.json').write_text(json.dumps(dict(id='world_source',name='QA',active_revision='r0001')))
    (world/'world_summary.json').write_text('{"name":"QA"}');(world/'world_data.npz').write_bytes(b'unchanged')
    files=[source('a.csv','title,latitude,longitude\nPort,-90,180')]
    saved=save(world,files,{'1':choice('place',True)});identifier=saved['id'];record=saved['entities'][0]
    pin=next(x for x in build_lore_overlay(str(world))['features'] if x['source']=='imported_lore')
    assert pin['id']==record['id'] and pin['kind']=='note' # source kind stays separate
    assert li.mapped_pages(world)[0][0]['entity_type']=='place'
    undone=li.change_location(world,identifier,saved['revision'],operation='undo');assert undone['entities'][0]['location'] is None
    redone=li.change_location(world,identifier,undone['revision'],operation='redo');assert redone['entities']==saved['entities']
    trash=li.move(world,identifier,redone['revision'])['batches'][0];assert li.mapped_pages(world)==([],[])
    archive=export_project_backup(str(world));destination=tmp_path/'restored';destination.mkdir()
    restored=destination/import_project_backup(archive,str(destination))['world_id']
    li.move(restored,identifier,trash['revision'],True)
    assert li.read(restored,identifier)['entities']==saved['entities']
    assert (restored/'world_data.npz').read_bytes()==b'unchanged'


def test_typed_publication_failure_and_legacy_note_identity(tmp_path,monkeypatch):
    files=[source('a.csv','title,latitude,longitude\nPort,0,0')]
    plain=li.batch_id(files,['1']);assert li.batch_id(files,['1'],{})==plain
    def fail(*args):raise OSError('disk full')
    monkeypatch.setattr(li.os,'rename',fail)
    with pytest.raises(OSError):save(tmp_path,files,{'1':choice('place',True)})
    assert not li.list_batches(tmp_path)['batches'] and not list(tmp_path.glob('.tmp-lore-*'))


def test_typed_route_contract(tmp_path):
    from studio_routes.world_actions import post_lore_import
    files=[source('a.md','# A')];conversion={'1':choice('event')}
    def call(**body):return post_lore_import('world_test',str(tmp_path),body,{})
    preview=call(action='preview',files=files,conversion=conversion);assert preview.status==200
    stale=call(action='commit',files=files,conversion={},token=preview.body['token'],selected=['1']);assert stale.status==409
    saved=call(action='commit',files=files,conversion=conversion,token=preview.body['token'],selected=['1'])
    assert saved.status==200 and saved.body['entities'][0]['type']=='event'


def test_saved_unknown_types_are_rejected_and_legacy_notes_remain_readable(tmp_path):
    files=[source('a.md','# A')];saved=save(tmp_path,files,{})
    path=li.batch_folder(tmp_path,saved['id'])/'.import/report.json';report=json.loads(path.read_text())
    report['pages'][0].pop('entity_type');report.pop('conversion');path.write_text(json.dumps(report))
    assert li.read(tmp_path,saved['id'])['entities']==[]
    report['pages'][0]['entity_type']='unsupported';path.write_text(json.dumps(report))
    with pytest.raises(ValueError,match='record type'):li.read(tmp_path,saved['id'])
