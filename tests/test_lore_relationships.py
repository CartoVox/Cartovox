"""Reviewed relationships share the batch's atomic recovery and backup boundary."""
import json
import pytest
from world import lore_import as li,lore_relationships as lr
from test_lore_import import source
from test_typed_lore_import import save,choice


def batch(root):return save(root,[source('people.csv','title,kind,aliases,body\nMira,character,Captain,[[Port]]\nWatch,faction,Guard,\nPort,place,Harbor,\nPort,place,Harbor,\nTide,event,,\nDraft,note,,')],{str(i):choice(kind) for i,kind in enumerate(['character','faction','place','place','event'],1)})
def link(root,saved,a='1',b='2',kind='member_of'):
    review=lr.preview(root,saved['report']['id'],saved['revision'],a,b,kind)
    return lr.change(root,saved['report']['id'],saved['revision'],source=a,target=b,kind=kind,token=review['token'])


def test_review_is_read_only_targets_are_exact_and_exports_use_record_ids(tmp_path):
    saved=batch(tmp_path);identifier=saved['report']['id'];folder=li.batch_folder(tmp_path,identifier);before=li.revision(folder);originals=li.originals(tmp_path,identifier)
    first=lr.preview(tmp_path,identifier,before,'1','3','located_in');other=lr.preview(tmp_path,identifier,before,'1','4','located_in')
    assert first['target']['name']==other['target']['name'] and first['token']!=other['token']
    assert li.revision(folder)==before and not (folder/'.import/relationships.json').exists()
    result=lr.change(tmp_path,identifier,before,source='1',target='4',kind='located_in',token=other['token'])
    exported=result['relationship_records'][0]
    assert exported['source']==result['entities'][0]['id'] and exported['target']==result['entities'][3]['id']
    assert result['entities']==saved['entities'] and result['locations']==saved['locations']
    assert li.originals(tmp_path,identifier)==originals


@pytest.mark.parametrize('a,b,kind',[('1','1','related_to'),('1','6','related_to'),('6','1','related_to'),('1','99','related_to'),('3','2','member_of'),('1','2','located_in'),('3','5','participated_in'),('1','3','knows'),({},'2','related_to')])
def test_invalid_endpoints_and_types_leave_batch_unchanged(tmp_path,a,b,kind):
    saved=batch(tmp_path)
    with pytest.raises(ValueError):lr.preview(tmp_path,saved['report']['id'],saved['revision'],a,b,kind)
    assert li.read(tmp_path,saved['report']['id'])['revision']==saved['revision']


def test_stale_preview_token_retry_and_noop_history(tmp_path):
    saved=batch(tmp_path);identifier=saved['report']['id'];proposal=lr.preview(tmp_path,identifier,saved['revision'],'1','2','member_of')
    with pytest.raises(li.Conflict):lr.change(tmp_path,identifier,saved['revision'],source='1',target='3',kind='located_in',token=proposal['token'])
    updated=li.change_location(tmp_path,identifier,saved['revision'],page_id='3',point={'lat':0,'lon':0})
    with pytest.raises(li.Conflict):lr.change(tmp_path,identifier,saved['revision'],source='1',target='2',kind='member_of',token=proposal['token'])
    result=link(tmp_path,updated);review=lr.preview(tmp_path,identifier,result['revision'],'1','2','member_of')
    again=lr.change(tmp_path,identifier,result['revision'],source='1',target='2',kind='member_of',token=review['token'])
    assert again['already_saved'] and again['relationships']==result['relationships']
    oldreview=lr.preview(tmp_path,identifier,result['revision'],'1','5','participated_in')
    new=lr.change(tmp_path,identifier,result['revision'],source='1',target='5',kind='participated_in',token=oldreview['token'])
    retry=lr.change(tmp_path,identifier,result['revision'],source='1',target='5',kind='participated_in',token=oldreview['token'])
    assert retry['already_saved'] and retry['relationships']==new['relationships']


def test_remove_undo_redo_and_new_branch_survive_reload(tmp_path):
    saved=batch(tmp_path);identifier=saved['report']['id'];one=link(tmp_path,saved);two=link(tmp_path,one,'1','5','participated_in')
    removed=lr.change(tmp_path,identifier,two['revision'],operation='remove',relationship_id=one['relationships']['links'][0]['id'])
    undo=lr.change(tmp_path,identifier,removed['revision'],operation='undo');assert undo['relationship_records']==two['relationship_records']
    redo=lr.change(tmp_path,identifier,undo['revision'],operation='redo');assert redo['relationship_records']==removed['relationship_records']
    undo=lr.change(tmp_path,identifier,redo['revision'],operation='undo');new=link(tmp_path,undo,'2','3','located_in')
    assert not new['relationships']['redo'] and li.read(tmp_path,identifier)['relationship_records']==new['relationship_records']
    with pytest.raises(li.Conflict):lr.change(tmp_path,identifier,redo['revision'],operation='undo')


def test_trash_and_world_backup_keep_relationship_identity_and_history(tmp_path):
    from world.project_backup import export_project_backup,import_project_backup
    world=tmp_path/'world';world.mkdir();(world/'world.json').write_text(json.dumps(dict(id='world_source',name='QA',active_revision='r0001')));(world/'world_summary.json').write_text('{"name":"QA"}');(world/'world_data.npz').write_bytes(b'unchanged')
    saved=link(world,batch(world));identifier=saved['report']['id'];trash=li.move(world,identifier,saved['revision'])['batches'][0]
    assert li.read(world,identifier,True)['relationships']==saved['relationships']
    with pytest.raises(ValueError):lr.preview(world,identifier,trash['revision'],'1','2','member_of')
    archive=export_project_backup(str(world));destination=tmp_path/'restored';destination.mkdir();restored=destination/import_project_backup(archive,str(destination))['world_id']
    li.move(restored,identifier,trash['revision'],True);current=li.read(restored,identifier)
    assert current['relationships']==saved['relationships'] and current['relationship_records']==saved['relationship_records']
    assert not lr.change(restored,identifier,current['revision'],operation='undo')['relationship_records']
    assert (restored/'world_data.npz').read_bytes()==b'unchanged'


def test_atomic_failure_capacity_and_corrupt_history(tmp_path,monkeypatch):
    saved=batch(tmp_path);identifier=saved['report']['id']
    def fail(*args):raise OSError('disk full')
    with monkeypatch.context() as m:
        m.setattr(lr,'atomic_write_json',fail)
        with pytest.raises(OSError):link(tmp_path,saved)
    assert li.read(tmp_path,identifier)['revision']==saved['revision']
    with monkeypatch.context() as m:
        m.setattr(lr,'MAX_LINKS',0)
        with pytest.raises(ValueError,match='500'):link(tmp_path,saved)
    with monkeypatch.context() as m:
        m.setattr(lr,'MAX_BYTES',1)
        with pytest.raises(ValueError,match='budget'):link(tmp_path,saved)
    linked=link(tmp_path,saved);path=li.batch_folder(tmp_path,identifier)/'.import/relationships.json';state=linked['relationships'];state['undo'].append([dict(id='fake',source='1',target='2',type='member_of')]);path.write_text(json.dumps(state))
    with pytest.raises(ValueError,match='identity'):li.read(tmp_path,identifier)


def test_route_requires_review_and_rejects_cross_batch_targets(tmp_path):
    from studio_routes.world_actions import post_lore_import
    saved=batch(tmp_path);identifier=saved['report']['id']
    def call(**body):return post_lore_import('world_test',str(tmp_path),dict(id=identifier,revision=saved['revision'],**body),{})
    assert call(action='relationship',source='1',target='2',type='member_of').status==409
    reviewed=call(action='relationship-preview',source='1',target='2',type='member_of');assert reviewed.status==200
    assert call(action='relationship',source='1',target='2',type='member_of',token=reviewed.body['token']).status==200
    assert call(action='relationship-preview',source='1',target='foreign_2',type='related_to').status in (400,409)


@pytest.mark.parametrize('a,b,kind',[('2','3','rules'),('1','2','leads'),('1','2','allied_with'),('2','1','rival_of'),
                                     ('1','5','caused'),('2','4','founded')])
def test_the_wider_kinds_link_the_record_types_they_name(tmp_path,a,b,kind):
    saved=batch(tmp_path)
    result=link(tmp_path,saved,a,b,kind)
    assert [row['type'] for row in result['relationship_records']]==[kind]


@pytest.mark.parametrize('a,b,kind',[('3','2','rules'),('2','1','leads'),('3','2','allied_with'),('1','2','kin_of'),('5','3','caused')])
def test_the_wider_kinds_refuse_the_types_they_do_not_name(tmp_path,a,b,kind):
    saved=batch(tmp_path)
    with pytest.raises(ValueError,match='do not support'):lr.preview(tmp_path,saved['report']['id'],saved['revision'],a,b,kind)


def test_the_browser_offers_exactly_the_server_kinds():
    import shutil,subprocess
    from pathlib import Path
    node=shutil.which('node')
    if not node:pytest.skip('node is required')
    module=(Path(__file__).resolve().parents[1]/'web'/'lore-relationships.js').as_posix()
    out=subprocess.run([node,'-e',f"process.stdout.write(JSON.stringify(require({json.dumps(module)}).KINDS))"],capture_output=True,text=True,check=True).stdout
    browser={key:(label,None if sources is None else set(sources),None if targets is None else set(targets))
             for key,(label,sources,targets) in json.loads(out).items()}
    assert browser==lr.TYPES


def test_a_link_carries_dates_and_a_note_that_are_reviewed_saved_and_exported(tmp_path):
    saved=batch(tmp_path);identifier=saved['report']['id']
    words={'since':'  Year 312 ','until':'the Long Winter','note':'Sworn at the harbour.\nBroken by the flood.'}
    review=lr.preview(tmp_path,identifier,saved['revision'],'1','2','member_of',extra=words)
    assert review['details']=={'since':'Year 312','until':'the Long Winter','note':'Sworn at the harbour.\nBroken by the flood.'}
    plain=lr.preview(tmp_path,identifier,saved['revision'],'1','2','member_of')
    assert plain['details']=={} and plain['token']!=review['token']
    # The review binds the words: saving other words with this token is refused.
    with pytest.raises(li.Conflict):
        lr.change(tmp_path,identifier,saved['revision'],source='1',target='2',kind='member_of',token=review['token'],extra={'since':'Year 1'})
    result=lr.change(tmp_path,identifier,saved['revision'],source='1',target='2',kind='member_of',token=review['token'],extra=words)
    link=result['relationships']['links'][0]
    assert link['since']=='Year 312' and link['until']=='the Long Winter' and link['id']==plain_id(link)
    assert result['relationship_records'][0]['since']=='Year 312' and result['relationship_records'][0]['note'].startswith('Sworn')
    assert result['relationship_context']['links'][0]['until']=='the Long Winter'
    # Describing a saved link changes only its words, and Undo takes it back.
    described=lr.change(tmp_path,identifier,result['revision'],operation='describe',relationship_id=link['id'],extra={'since':'Year 313'})
    again=described['relationships']['links'][0]
    assert again['since']=='Year 313' and 'until' not in again and 'note' not in again and again['id']==link['id']
    undone=lr.change(tmp_path,identifier,described['revision'],operation='undo')
    assert undone['relationships']['links'][0]['until']=='the Long Winter'
    # And it all survives a reload through the validating reader.
    assert li.read(tmp_path,identifier)['relationships']['links'][0]['since']=='Year 312'


def plain_id(link):
    return lr.link_id(link['source'],link['target'],link['type'])


@pytest.mark.parametrize('words,message',[({'since':'x'*61},'at most 60'),({'note':'y'*501},'at most 500'),
                                          ({'when':'now'},'since, until and a note'),({'since':7},'must be text')])
def test_relationship_words_are_bounded_and_named(tmp_path,words,message):
    saved=batch(tmp_path)
    with pytest.raises(ValueError,match=message):
        lr.preview(tmp_path,saved['report']['id'],saved['revision'],'1','2','member_of',extra=words)


def test_a_records_wiki_links_become_related_to_links_in_one_reviewed_step(tmp_path):
    saved=save(tmp_path,[source('linked.csv','title,kind,body\nMira,character,"She knows [[Watch]], [[Tide]], [[Port]] and [[Nowhere]]."\nWatch,faction,\nPort,place,\nPort,place,\nTide,event,\nNote,note,[[Mira]]\n')],
               {str(i):choice(kind) for i,kind in enumerate(['character','faction','place','place','event'],1)})
    identifier=saved['report']['id']
    review=lr.preview_links(tmp_path,identifier,saved['revision'],'1')
    assert [row['name'] for row in review['targets']]==['Watch','Tide']
    reasons={row['target']:row['reason'] for row in review['skipped']}
    assert reasons=={'Port':'ambiguous or outside this batch','Nowhere':'unresolved'}
    with pytest.raises(li.Conflict):
        lr.change(tmp_path,identifier,saved['revision'],operation='add-links',source='1',token='stale')
    result=lr.change(tmp_path,identifier,saved['revision'],operation='add-links',source='1',token=review['token'])
    links=result['relationships']['links']
    assert [(l['source'],l['target'],l['type']) for l in links]==[('1','2','related_to'),('1','5','related_to')]
    # Already related now, so a second review offers nothing; one Undo takes both back.
    again=lr.preview_links(tmp_path,identifier,result['revision'],'1')
    assert again['targets']==[] and {row['reason'] for row in again['skipped']}>={'already related'}
    undone=lr.change(tmp_path,identifier,result['revision'],operation='undo')
    assert undone['relationships']['links']==[]
