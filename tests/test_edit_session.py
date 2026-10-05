"""Cooperative session ownership never steals a live remote edition."""
import json
import os
import time
import pytest
from world import edit_session as sessions
from world.sync_conflicts import SyncConflict


def foreign(root,**changes):
    row={**dict(schema=1,session='other-session',machine='remote-machine',pid=42,updated=time.time()),**changes}
    (root/sessions.FILENAME).write_text(json.dumps(row))
    return row


def test_claim_retry_release_and_preserved_session(tmp_path):
    first=sessions.claim(tmp_path)
    assert first['owned'] and not first['stale']
    assert sessions.claim(tmp_path)['owner']['session']==first['owner']['session']
    current=sessions.state(tmp_path)
    assert sessions.release(tmp_path,current['token'])['owner'] is None
    assert list((tmp_path/'.sync-preserved').glob('session-*.json'))


def test_live_foreign_session_refuses_writes_and_release(tmp_path):
    original=foreign(tmp_path)
    with pytest.raises(SyncConflict,match='Another project session'):sessions.claim(tmp_path)
    status=sessions.state(tmp_path)
    with pytest.raises(SyncConflict,match='live foreign'):sessions.release(tmp_path,status['token'])
    assert json.loads((tmp_path/sessions.FILENAME).read_text())==original


def test_stale_remote_marker_requires_review_before_claim(tmp_path):
    foreign(tmp_path,updated=time.time()-600)
    status=sessions.state(tmp_path);assert status['stale']
    with pytest.raises(SyncConflict):sessions.claim(tmp_path)
    sessions.release(tmp_path,status['token'])
    assert sessions.claim(tmp_path)['owned']
    sessions.release(tmp_path,sessions.state(tmp_path)['token'])


def test_changed_marker_and_conflict_copy_are_not_overwritten(tmp_path):
    row=foreign(tmp_path)
    status=sessions.state(tmp_path);row['session']='third-session'
    (tmp_path/sessions.FILENAME).write_text(json.dumps(row))
    with pytest.raises(SyncConflict,match='changed'):sessions.release(tmp_path,status['token'])
    (tmp_path/sessions.FILENAME).unlink()
    (tmp_path/'lore_overrides (conflicted copy).json').write_text('{}')
    with pytest.raises(SyncConflict,match='conflict copies'):sessions.claim(tmp_path)
    assert not (tmp_path/sessions.FILENAME).exists()
