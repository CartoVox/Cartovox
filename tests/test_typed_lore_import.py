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


def exported(result):
    """The JSON the batch view's Export typed lore records button writes."""
    return json.dumps(dict(format='atlas-authored-lore-records', version=1, records=result['entities'],
                           relationships=result['relationship_records'], relationship_targets=[]))


def test_an_exported_records_file_comes_back_with_its_types_and_pins(tmp_path):
    from world import lore_relationships as lr
    first, second = tmp_path/'first', tmp_path/'second'
    first.mkdir(); second.mkdir()
    files=[source('lore.csv','title,kind,body,aliases,latitude,longitude\nHarbor,place,Old quay.,Port;Landing,12.5,-45\nWatch,faction,Guardians.,,,\nStray,note,Only a note.,,,\n')]
    saved=save(first,files,{'1':choice('place',True),'2':choice('faction')})
    words={'since':'Year 312','until':'the flood'}
    review=lr.preview(first,saved['id'],saved['revision'],'2','1','located_in',extra=words)
    saved=lr.change(first,saved['id'],saved['revision'],source='2',target='1',kind='located_in',token=review['token'],extra=words)
    saved=li.change_location(first,saved['report']['id'],saved['revision'],page_id='1',operation='add',point={'lat':-3,'lon':44})
    package=[source('atlas-lore-records.json',exported(saved))]

    # The first review is suggestion only: nothing is converted until chosen.
    preview,_=li.prepare(second,package)
    assert [p['entity_type'] for p in preview['pages']]==['note','note'], 'notes are not exported'
    assert [p['suggested'] for p in preview['pages']]==[choice('place',True),choice('faction')]
    assert [p['title'] for p in preview['pages']]==['Harbor','Watch']
    assert any('Located in Harbor (since Year 312, until the flood)' in w for w in preview['pages'][1]['warnings'])
    assert any('Also pinned in 1 more place' in w for w in preview['pages'][0]['warnings'])
    assert all(any('becomes a new record' in w for w in p['warnings']) for p in preview['pages'])

    suggested={p['id']:p['suggested'] for p in preview['pages']}
    again=save(second,package,suggested)
    before={r['name']:r for r in saved['entities']}
    for record in again['entities']:
        original=before[record['name']]
        assert (record['type'],record['aliases'],record['markdown'],record['location'])==\
            (original['type'],original['aliases'],original['markdown'],original['location'])
        assert record['id']!=original['id'] and record['source']['file']=='atlas-lore-records.json'
        assert record['locations']==original['locations']

    assert not again['relationship_records'], 'relationships are listed, not re-created'
    # The author can still override a suggestion in the review.
    third=tmp_path/'third'; third.mkdir()
    assert [r['type'] for r in save(third,package,{'1':choice('place')})['entities']]==['place']


@pytest.mark.parametrize('text',[
    'not json', '[]', '{"format":"atlas-lore-import","version":1,"records":[]}',
    '{"format":"atlas-authored-lore-records","version":2,"records":[{"name":"A"}]}',
    '{"format":"atlas-authored-lore-records","version":1,"records":[]}',
])
def test_a_json_that_is_not_a_records_export_is_refused_whole(tmp_path,text):
    with pytest.raises(ValueError):li.prepare(tmp_path,[source('lore.json',text)])
    assert not list(tmp_path.iterdir())


def test_a_bad_record_is_reviewable_but_not_selectable(tmp_path):
    records=[dict(id='x',type='place',name='Harbor',aliases=['Port'],markdown='# Harbor',location=dict(lat=95,lon=0)),
             dict(id='y',type='nation',name='Realm',aliases=[],markdown='# Realm',location=None),
             dict(id='z',type='event',name='',aliases=[],markdown='# ?',location=None)]
    text=json.dumps(dict(format='atlas-authored-lore-records',version=1,records=records))
    preview,_=li.prepare(tmp_path,[source('lore.json',text)])
    pages=preview['pages']
    assert pages[0]['error'] and pages[1]['suggested']['type']=='note' and pages[2]['error']
    assert not pages[1]['error'], 'an unknown type falls back to a note page'


def test_a_records_export_may_use_the_whole_batch_limit(tmp_path):
    body='x'*(li.MAX_FILE_BYTES//2)
    records=[dict(id=f'r{i}',type='event',name=f'Event {i}',aliases=[],markdown='# Event\n'+body,location=None) for i in range(3)]
    text=json.dumps(dict(format='atlas-authored-lore-records',version=1,records=records))
    assert li.MAX_FILE_BYTES<len(text)<li.MAX_BYTES
    preview,_=li.prepare(tmp_path,[source('big.json',text)])
    assert len(preview['pages'])==3 and not any(p['error'] for p in preview['pages'])
    with pytest.raises(ValueError,match='512 KiB'):li.prepare(tmp_path,[source('big.md',text)])


def test_geojson_features_come_in_as_pinned_records(tmp_path):
    collection = {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [12.5, -4.25]},
         'properties': {'name': 'Saltmere', 'description': 'A harbour town.', 'population': 4200, 'aliases': 'Salt, Mere'}},
        {'type': 'Feature', 'geometry': {'type': 'MultiPoint', 'coordinates': [[1, 1], [2, 2], [3, 3]]},
         'properties': {'title': 'The Wardens', 'kind': 'faction'}},
        {'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': [[[0, 0], [4, 0], [4, 2], [0, 2], [0, 0]]]},
         'properties': {'label': 'Greenfold'}},
        {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [900, 500]}, 'properties': {'name': 'Pixel town'}},
        {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [0, 0]}, 'properties': {'id': 7}},
    ]}
    package = [source('places.geojson', json.dumps(collection))]
    preview, _ = li.prepare(tmp_path, package)
    pages = {page['row']: page for page in preview['pages']}
    assert pages[1]['title'] == 'Saltmere' and pages[1]['aliases'] == ['Salt', 'Mere']
    assert 'A harbour town.' in pages[1]['markdown'] and '**population**: 4200' in pages[1]['markdown']
    assert pages[1]['suggested'] == choice('place', True)
    assert pages[2]['suggested'] == choice('faction') and any('choose Place' in w for w in pages[2]['warnings'])
    assert pages[3]['suggested'] == choice('place', True) and any('pinned at its middle' in w for w in pages[3]['warnings'])
    assert pages[4]['error'].startswith('The feature is not in longitude and latitude')
    assert pages[5]['error'] == 'The feature has no name, title or label property.'
    # Import the good rows with the suggestions; the area is pinned at its middle.
    chosen = {str(n): pages[n]['suggested'] for n in (1, 3)}
    chosen['2'] = choice('place', True)
    saved = save(tmp_path, package, {**chosen})
    by_name = {record['name']: record for record in saved['entities']}
    assert by_name['Saltmere']['location'] == {'lat': -4.25, 'lon': 12.5}
    assert by_name['Greenfold']['location'] == {'lat': 1.0, 'lon': 2.0}
    # A MultiPoint keeps every part as a pin once it is a place.
    assert [pin['lon'] for pin in by_name['The Wardens']['locations']] == [1.0, 2.0, 3.0]


def test_custom_fields_travel_from_columns_and_front_matter_to_the_record(tmp_path):
    import base64, json
    from world import lore_import as li
    def source(name, text):
        return dict(name=name, data=base64.b64encode(text.encode()).decode())
    files = [source('things.csv', 'title,kind,body,rarity,weight,latitude,longitude\n'
                                  'Sunblade,item,A sword.,legendary,3 kg,,\n'),
             source('wyrm.md', '---\ntitle: The Ash Wyrm\nhabitat: [caldera, ash plain]\n---\nIt sleeps.\n')]
    conversion = {'1': {'type': 'item', 'coordinates': False},
                  '2': {'type': 'creature', 'coordinates': False}}
    report, _ = li.prepare(tmp_path, files, conversion)
    assert report['pages'][0]['fields'] == {'rarity': 'legendary', 'weight': '3 kg'}
    assert report['pages'][1]['fields'] == {'habitat': 'caldera; ash plain'}
    result = li.commit(tmp_path, files, report['token'], ['1', '2'], conversion)
    records = {row['name']: row for row in li.read(tmp_path, result['id'])['entities']}
    assert records['Sunblade']['type'] == 'item' and records['Sunblade']['fields']['rarity'] == 'legendary'
    assert records['The Ash Wyrm']['type'] == 'creature'
    # An exported record comes back with its fields.
    export = json.dumps({'format': 'atlas-authored-lore-records', 'version': 1,
                         'records': [records['Sunblade']]})
    again, _ = li.prepare(tmp_path, [source('records.json', export)])
    assert again['pages'][0]['fields'] == {'rarity': 'legendary', 'weight': '3 kg'}
    assert again['pages'][0]['suggested']['type'] == 'item'


def test_custom_fields_are_bounded_by_name():
    from world import lore_import as li
    assert li.clean_fields({'a' * 61: 'x'})[1]
    assert li.clean_fields({str(i): 'x' for i in range(41)})[1]
    assert li.clean_fields({'empty': '', 'list': ['a', ' ', 'b']}) == ({'list': 'a; b'}, '')


def test_a_character_or_faction_owns_an_item():
    from world.lore_relationships import TYPES
    label, sources, targets = TYPES['owns']
    assert label == 'Owns' and sources == {'character', 'faction'} and targets == {'item'}
