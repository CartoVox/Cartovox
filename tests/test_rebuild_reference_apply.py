"""Selected reference changes are explicit, collision-aware and recoverable."""
import json
import zipfile
import pytest
from tests.test_rebuild_identity import source, prepared, decide
from tests.test_rebuild_reassignment import reassign
from tests.test_rebuild_manual_pairs import pair, target_key
from tests.test_rebuild_references import impact
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts, rebuild_reference_apply as changes
from world.manifest import read_json, load_manifest, restore_revision_files
from world.project_backup import export_project_backup

CAMPAIGN='campaigns.json#/campaigns/0/revealed_feature_ids/'
REGION='regional_projects.json#/projects/0/inherited_feature_ids/0'


def fixture(source,monkeypatch,swap=False):
    (source/'campaigns.json').write_text(json.dumps({'campaigns':[{'id':'quest','name':'Quest',
        'revealed_feature_ids':['C1','C3'] if swap else ['C1'], 'snapshots':[{'revealed_feature_ids':['C1']}]}]}))
    (source/'regional_projects.json').write_text(json.dumps({'projects':[{'id':'region','title':'Region','inherited_feature_ids':['C1'],'pins':[]}]}))
    folder,state=prepared(source,monkeypatch)
    for key in ['C1','C3']: decide(source,state,key,'reject');reassign(source,state,key)
    gamma=target_key(source,state,'Gamma');alpha=target_key(source,state,'Alpha')
    pair(source,state,'C1',gamma)
    if swap: pair(source,state,'C3',alpha)
    decide(source,state,'C1')
    if swap: decide(source,state,'C3')
    return folder,state


def select(source,state,location=CAMPAIGN+'0',selected=True,version=None):
    report=drafts.act(source,state['id'],'status')['report']['continuity']
    return drafts.act(source,state['id'],'review-reference',dict(location=location,selected=selected,
        review_version=report['review_version'] if version is None else version))


def test_swaps_collisions_selected_only_publication_revision_backup(source,monkeypatch):
    folder,state=fixture(source,monkeypatch,swap=True);before=_fingerprints(source)
    originals={name:(folder/'world'/name).read_bytes() for name in changes.FIELDS}
    select(source,state)
    assert impact(source,state)['blocked_count']==1
    with pytest.raises(RuntimeError,match='duplicate destinations'): drafts.act(source,state['id'],'accept')
    assert not (source.parent/state['target_id']).exists()
    select(source,state,CAMPAIGN+'1');select(source,state,REGION)
    assert impact(source,state)['blocked_count']==0
    assert all((folder/'world'/name).read_bytes()==raw for name,raw in originals.items())
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    campaign=read_json(str(target/'campaigns.json'))['campaigns'][0]
    assert campaign['revealed_feature_ids']==['C3','C1']
    assert campaign['snapshots']==[{'revealed_feature_ids':['C1']}]
    assert read_json(str(target/'regional_projects.json'))['projects'][0]['inherited_feature_ids']==['C3']
    saved=read_json(str(target/'identity_review.json'))['report']['reference_impact']
    assert saved['applied_count']==3 and saved['counts']=={'applied':3}
    assert impact(source,state)==saved
    revision=load_manifest(str(target))['active_revision'];expected={name:(target/name).read_bytes() for name in [*changes.FIELDS,'identity_review.json']}
    for name in expected: (target/name).unlink()
    restore_revision_files(str(target),revision)
    assert all((target/name).read_bytes()==raw for name,raw in expected.items())
    with zipfile.ZipFile(export_project_backup(str(target))) as archive:
        for name,raw in expected.items(): assert archive.read('project/'+name)==raw
    assert _fingerprints(source)==before and not (folder/changes.JOURNAL).exists()
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_no_selection_and_unselected_region_stay_original(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state)
    original=(source/'regional_projects.json').read_bytes()
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert (target/'regional_projects.json').read_bytes()==original
    assert impact(source,state)['applied_count']==1


def test_version_retry_and_identity_changes_clear_selections(source,monkeypatch):
    folder,state=fixture(source,monkeypatch)
    version=drafts.act(source,state['id'],'status')['report']['continuity']['review_version']
    select(source,state,version=version);select(source,state,version=version)
    with pytest.raises(RuntimeError,match='changed elsewhere'): select(source,state,REGION,version=version)
    assert impact(source,state)['selection_count']==1
    decide(source,state,'C2')
    current=drafts.act(source,state['id'],'status')['report']['continuity']
    assert current['reference_impact']['selection_count']==0 and current['cleared_reference_selections']==1
    select(source,state);select(source,state,selected=False)
    assert impact(source,state)['selection_count']==0


@pytest.mark.parametrize('payload',[{'location':'../../outside','selected':True,'review_version':0},
    {'location':CAMPAIGN+'0','selected':'yes','review_version':0},
    {'location':CAMPAIGN+'0','selected':True,'review_version':True}])
def test_invalid_selections_never_write(source,monkeypatch,payload):
    folder,state=fixture(source,monkeypatch);before=(folder/'draft.json').read_bytes()
    with pytest.raises(ValueError): drafts.act(source,state['id'],'review-reference',payload)
    assert (folder/'draft.json').read_bytes()==before


def test_old_inventory_cannot_select_and_still_accepts(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);saved=drafts._read(folder)
    saved['report']['references'].pop('targets');drafts._write(folder,saved)
    assert not impact(source,state)['application_available']
    with pytest.raises(ValueError,match='eligible'): select(source,state)
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_source_and_target_freshness_and_removal_recovery(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state);select(source,state,REGION)
    file=folder/'world'/'campaigns.json';file.write_text(file.read_text()+' ')
    with pytest.raises(RuntimeError,match='copied reference file changed'): drafts.act(source,state['id'],'accept')
    select(source,state,selected=False)
    assert impact(source,state)['selection_count']==1
    (source/'later-note.md').write_text('new source data')
    with pytest.raises(RuntimeError,match='source changed'): select(source,state,REGION,False)
    (source/'later-note.md').unlink()
    drafts.act(source,state['id'],'accept')
    with pytest.raises(RuntimeError,match='unaccepted'): select(source,state,REGION,False)


def test_partial_reference_write_rolls_back_and_retries(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state);select(source,state,REGION)
    originals={name:(folder/'world'/name).read_bytes() for name in changes.FIELDS}
    real=changes.write_bytes;calls=0
    def fail_second(path,raw):
        nonlocal calls
        calls+=1
        if calls==2: raise OSError('controlled reference write failure')
        return real(path,raw)
    monkeypatch.setattr(changes,'write_bytes',fail_second)
    with pytest.raises(OSError,match='controlled'): drafts.act(source,state['id'],'accept')
    assert all((folder/'world'/name).read_bytes()==raw for name,raw in originals.items())
    assert not (folder/changes.JOURNAL).exists()
    assert impact(source,state)['selection_count']==2
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_interrupted_application_recovers_before_identity_edit(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state)
    before=(folder/'world'/'campaigns.json').read_bytes()
    changes.apply(folder,drafts._read(folder))  # Simulate an interruption before publication.
    assert (folder/changes.JOURNAL).exists() and (folder/'world'/'campaigns.json').read_bytes()!=before
    decide(source,state,'C1','clear')
    assert (folder/'world'/'campaigns.json').read_bytes()==before
    assert not (folder/changes.JOURNAL).exists() and impact(source,state)['selection_count']==0


def test_late_publication_failure_restores_and_retry_publishes(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state)
    before=(folder/'world'/'campaigns.json').read_bytes();real=drafts.record_revision
    def fail(*args,**kwargs): raise OSError('controlled revision failure')
    monkeypatch.setattr(drafts,'record_revision',fail)
    with pytest.raises(OSError,match='controlled'): drafts.act(source,state['id'],'accept')
    assert (folder/'world'/'campaigns.json').read_bytes()==before
    monkeypatch.setattr(drafts,'record_revision',real)
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'
    assert impact(source,state)['applied_count']==1


def test_post_rename_recovery_retains_applied_changes(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state);real=drafts._write
    def fail(folder,value):
        if value['status']=='accepted': raise OSError('controlled status failure')
        return real(folder,value)
    monkeypatch.setattr(drafts,'_write',fail)
    with pytest.raises(OSError,match='controlled'): drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id']
    assert read_json(str(target/'campaigns.json'))['campaigns'][0]['revealed_feature_ids']==['C3']
    monkeypatch.setattr(drafts,'_write',real)
    with pytest.raises(RuntimeError,match='already been saved'): select(source,state,selected=False)
    assert impact(source,state)['applied_count']==1 and not (folder/changes.JOURNAL).exists()


def test_selection_write_failure_and_unsupported_names(source,monkeypatch):
    (source/'name_choices.json').write_text(json.dumps({'entities':{'cities:C1':{'selected':'Author name'}}}))
    folder,state=fixture(source,monkeypatch)
    name=next(r for r in impact(source,state)['rows'] if r['kind']=='author_name')
    assert not name['selectable']
    with pytest.raises(ValueError,match='eligible'): select(source,state,name['location'])
    real=drafts._write
    def fail(*args): raise OSError('controlled selection failure')
    monkeypatch.setattr(drafts,'_write',fail)
    with pytest.raises(OSError): select(source,state)
    monkeypatch.setattr(drafts,'_write',real)
    assert impact(source,state)['selection_count']==0


def test_recovery_refuses_unexpected_file_and_discard_removes_journal(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state);before=_fingerprints(source)
    changes.apply(folder,drafts._read(folder))
    file=folder/'world'/'campaigns.json';file.write_text('{"unexpected":"external change"}')
    with pytest.raises(RuntimeError,match='changed during recovery'): decide(source,state,'C1','clear')
    assert file.read_text()=='{"unexpected":"external change"}' and (folder/changes.JOURNAL).exists()
    assert drafts.act(source,state['id'],'discard')['status']=='discarded'
    assert not (folder/changes.JOURNAL).exists() and not (folder/'world').exists()
    assert _fingerprints(source)==before
