"""Accepted comparisons remember unannotated generated settlements, read-only."""
import json

from tests.test_rebuild_drafts import source, ready
from tests.test_rebuild_continuity import summary
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts
from world.manuscript import create_book, create_chapter
from world.manuscript.links import continuity_report


def prepared(source, monkeypatch):
    (source/'world_summary.json').write_text(json.dumps(summary([('Lostford',0,0),('Survivor',5,5)])))
    create_book(str(source),'Book')
    create_chapter(str(source),'Book','Arrival',markdown='They reached Lostford by nightfall. Survivor slept.')
    folder,state=ready(source,monkeypatch)
    # C1 is reused for another place; C2 remains paired despite a new name.
    (folder/'world'/'world_summary.json').write_text(json.dumps(summary([('Replacement',10,10),('Renamed',5,5)])))
    state=drafts._read(folder);state['report']=drafts.compare(folder/'before',folder/'world');drafts._write(folder,state)
    return folder,state


def removed(report):
    return [item for chapter in report['chapters'] for item in chapter['scene_issues'] if item['kind']=='removed-place']


def test_accepted_unrecorded_generated_settlement_has_plain_prose_advisory(source,monkeypatch):
    folder,state=prepared(source,monkeypatch)
    assert not (source/'name_choices.json').exists() and not (source/'lore_overrides.json').exists()
    before=_fingerprints(source)
    result=drafts.act(source,state['id'],'accept');target=source.parent/result['target_id']
    findings=removed(continuity_report(str(target),'Book'))
    assert [item['quote'] for item in findings]==['Lostford']
    assert findings[0]['released_places'][0]['feature_id']=='C1'
    assert _fingerprints(source)==before


def _bytes(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}


def test_accept_retry_and_plain_checks_keep_authored_bytes_and_generated_data(source,monkeypatch):
    from world.rebuild_place_history import FILE,read_history
    from world.manuscript.check_coverage import input_fingerprint
    folder,state=prepared(source,monkeypatch);original=_bytes(source)
    result=drafts.act(source,state['id'],'accept');target=source.parent/result['target_id']
    assert _bytes(source)==original
    assert (target/'codex/novels/Book/Arrival.md').read_bytes()==(source/'codex/novels/Book/Arrival.md').read_bytes()
    continuity_report(str(target),'Book')  # Warm permitted existing derived readers.
    saved=_bytes(target);fingerprint=input_fingerprint(str(target),'Book')
    findings=removed(continuity_report(str(target),'Book'))
    assert findings[0]['released_places'][0]['provenance']['kind']=='generated-settlement'
    assert _bytes(target)==saved and input_fingerprint(str(target),'Book')==fingerprint
    drafts.act(source,state['id'],'accept')
    assert len(read_history(target)['events'])==1 and _bytes(target)==saved
    assert FILE not in original


def test_manual_reviewed_pair_and_renamed_pair_are_not_removed(source,monkeypatch):
    from world.rebuild_place_history import read_history
    folder,state=prepared(source,monkeypatch)
    report=drafts.act(source,state['id'],'status')['report']['continuity']
    old=next(row for row in report['rows'] if row.get('before',{}).get('name')=='Lostford')
    new=next(row for row in report['rows'] if row.get('after',{}).get('name')=='Replacement')
    reviewed=drafts.act(source,state['id'],'review-identity',{'review_key':old['review_key'],
        'decision':'pair','target_key':new['review_key'],'review_version':report['review_version']})
    drafts.act(source,state['id'],'review-identity',{'review_key':old['review_key'],
        'decision':'confirm','review_version':reviewed['report']['continuity']['review_version']})
    result=drafts.act(source,state['id'],'accept');target=source.parent/result['target_id']
    assert read_history(target)['events'][0]['unpaired']==[]
    assert removed(continuity_report(str(target),'Book'))==[]


def test_adoption_history_uses_actual_world_id_and_restore_puts_back_previous_history(source,monkeypatch):
    from world.rebuild_place_history import FILE,read_history
    folder,state=prepared(source,monkeypatch);original=_bytes(source)
    drafts.act(source,state['id'],'adopt')
    event=read_history(source)['events'][0]
    assert event['source_world_id']==event['target_world_id']==source.name
    assert event['target_world_id']!=state['target_id']
    assert [item['quote'] for item in removed(continuity_report(str(source),'Book'))]==['Lostford']
    drafts.act(source,state['id'],'restore-original')
    assert not (source/FILE).exists()
    # Restoration has its own bookkeeping; authored chapter bytes stay exact.
    assert (source/'codex/novels/Book/Arrival.md').read_bytes()==original['codex/novels/Book/Arrival.md']


def test_stale_source_discard_and_changed_target_never_publish_history(source,monkeypatch):
    import pytest
    from world.rebuild_place_history import FILE
    folder,state=prepared(source,monkeypatch)
    target=folder/'world';data=json.loads((target/'world_summary.json').read_text())
    data['cradles'][0]['lat']=20;(target/'world_summary.json').write_text(json.dumps(data))
    original=_bytes(source)
    with pytest.raises(RuntimeError,match='settlement evidence changed'):
        drafts.act(source,state['id'],'accept')
    assert _bytes(source)==original and not (source.parent/state['target_id']).exists()
    assert not (target/FILE).exists()
    (source/'new-author-note.md').write_text('Keep this author change.');changed=_bytes(source)
    with pytest.raises(RuntimeError,match='source world changed'):
        drafts.act(source,state['id'],'accept')
    assert _bytes(source)==changed
    drafts.act(source,state['id'],'discard')
    assert not target.exists() and not (source/FILE).exists()


def test_history_is_in_revision_backup_freshness_and_next_rebuild_copy(source,monkeypatch,tmp_path):
    import zipfile
    from world.rebuild_place_history import FILE,read_history,capture
    from world.manifest import load_manifest,record_revision,restore_revision_files,revision_file
    from world.project_backup import export_project_backup
    from world.manuscript.check_coverage import input_fingerprint
    folder,state=prepared(source,monkeypatch);result=drafts.act(source,state['id'],'accept')
    target=source.parent/result['target_id'];saved=(target/FILE).read_bytes()
    revision=load_manifest(str(target))['active_revision']
    # Revision content lives once in the revision object store (dfeccf6a).
    with open(revision_file(str(target),revision,FILE),'rb') as kept:
        assert kept.read()==saved
    packed=export_project_backup(str(target))
    with zipfile.ZipFile(packed) as archive:
        assert archive.read('project/'+FILE)==saved
    first=input_fingerprint(str(target),'Book');(target/FILE).write_text('{}')
    assert input_fingerprint(str(target),'Book')!=first
    report=continuity_report(str(target),'Book')
    assert next(row for row in report['coverage']['checks'] if row['id']=='removed_places')['status']=='unavailable'
    restore_revision_files(str(target),revision)
    assert (target/FILE).read_bytes()==saved
    # Run the real next-draft copying/acceptance adapter at its current revision.
    from tests import test_rebuild_drafts as fixtures
    original_submission=fixtures.submission
    current_revision=load_manifest(str(target))['active_revision']
    monkeypatch.setattr(fixtures,'submission',lambda:{**original_submission(),'active_revision':current_revision})
    next_folder,next_state=fixtures.ready(target,monkeypatch,identifier='b'*32)
    assert (next_folder/'world'/FILE).read_bytes()==saved
    next_result=drafts.act(target,next_state['id'],'accept')
    copy=target.parent/next_result['target_id']
    assert [e['draft_id'] for e in read_history(copy)['events']]==['a'*32,'b'*32]
    assert [item['quote'] for item in removed(continuity_report(str(copy),'Book'))]==['Lostford']


def test_retention_and_oversized_new_event_preserve_existing_ledger(source,monkeypatch):
    import copy,pytest
    from world import rebuild_place_history as history
    from world.rebuild_identity import binding
    folder,state=prepared(source,monkeypatch);drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id'];state=drafts._read(folder)
    monkeypatch.setattr(history,'MAX_EVENTS',2)
    for ident in ('b','c'):
        extra=copy.deepcopy(state);extra['id']=ident*32;history.capture(target,extra)
    data=history.read_history(target)
    assert [e['draft_id'] for e in data['events']]==['b'*32,'c'*32] and data['discarded_events']==1
    report=continuity_report(str(target),'Book')
    assert [item['quote'] for item in removed(report)]==['Lostford']
    coverage=next(row for row in report['coverage']['checks'] if row['id']=='removed_places')
    assert coverage['status']=='checked'
    assert 'settlement comparisons' in coverage['reason'] and '1 older events were discarded' in coverage['reason']
    saved=(target/history.FILE).read_bytes()
    monkeypatch.setattr(history,'MAX_BYTES',len(saved)+1000)
    extra=copy.deepcopy(state);extra['id']='d'*32
    old=next(row for row in extra['report']['continuity']['rows'] if row.get('before',{}).get('name')=='Lostford')
    old['before']['name']='Lostford'+'x'*20000;old['source_identity']['binding']=binding(old['before'])
    with pytest.raises(ValueError,match='size bound'):
        history.capture(target,extra)
    assert (target/history.FILE).read_bytes()==saved


def test_actual_unicode_json_size_boundary_stays_readable(source,monkeypatch,tmp_path):
    import copy,shutil
    from world import rebuild_place_history as history
    from world.rebuild_identity import binding
    folder,state=prepared(source,monkeypatch);drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id'];state=drafts._read(folder)
    extra=copy.deepcopy(state);extra['id']='b'*32
    old=next(row for row in extra['report']['continuity']['rows'] if row.get('before',{}).get('name')=='Lostford')
    old['before']['name']='LostÁrvore'+'x'*200;old['source_identity']['binding']=binding(old['before'])
    probe=tmp_path/'size-probe';shutil.copytree(target,probe);history.capture(probe,extra)
    two_events=(probe/history.FILE).read_bytes()
    assert b'Lost\xc3\x81rvore' in two_events
    # One byte below the actual pretty UTF-8 file requires discarding the old
    # event. Bounding json.dumps defaults would instead write an unreadable file.
    monkeypatch.setattr(history,'MAX_BYTES',len(two_events)-1)
    history.capture(target,extra)
    assert (target/history.FILE).stat().st_size<=history.MAX_BYTES
    assert len(history.read_history(target)['events'])==1
    assert history.read_history(target)['discarded_events']==1


def test_damaged_history_and_incomplete_comparison_are_unavailable_not_zero(source,monkeypatch):
    from world.rebuild_place_history import FILE
    folder,state=prepared(source,monkeypatch)
    # A legacy comparison cannot claim a complete settlement identity snapshot.
    state['report']['continuity'].pop('identity_review_version');drafts._write(folder,state)
    result=drafts.act(source,state['id'],'accept');target=source.parent/result['target_id']
    report=continuity_report(str(target),'Book')
    coverage=next(row for row in report['coverage']['checks'] if row['id']=='removed_places')
    assert coverage['status']=='unavailable' and not removed(report)
    saved=(target/FILE).read_bytes()
    for bad in ({},{'schema_version':True,'events':[],'discarded_events':0},
                {'schema_version':1,'events':[],'discarded_events':True}):
        (target/FILE).write_text(json.dumps(bad))
        report=continuity_report(str(target),'Book')
        assert next(row for row in report['coverage']['checks'] if row['id']=='removed_places')['status']=='unavailable'
        assert not removed(report)
    (target/FILE).write_bytes(saved)
