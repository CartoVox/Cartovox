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


def test_windows_never_probes_a_marker_with_os_kill(tmp_path, monkeypatch):
    # On Windows signal 0 is CTRL_C_EVENT: the windowed app (no console) got
    # OSError back, and every write to a world an earlier session had marked
    # answered 500 -- a Delta V9 tester's restore and render both did.
    def kill(*_args):
        raise OSError(22, 'The handle is invalid', None, 6)
    monkeypatch.setattr(sessions.os, 'kill', kill)
    monkeypatch.setattr(sessions, '_WINDOWS', True)
    monkeypatch.setattr(sessions, '_windows_alive', lambda pid: False)
    foreign(tmp_path, machine=sessions.MACHINE, pid=987654)
    assert sessions.state(tmp_path)['stale']
    assert sessions.claim(tmp_path)['owned']
    assert list((tmp_path/'.sync-preserved').glob('session-*.json'))
    sessions.release(tmp_path, sessions.state(tmp_path)['token'])


def test_windows_live_previous_session_still_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, '_WINDOWS', True)
    monkeypatch.setattr(sessions, '_windows_alive', lambda pid: True)
    original = foreign(tmp_path, machine=sessions.MACHINE, pid=987654)
    with pytest.raises(SyncConflict, match='Another project session'):
        sessions.claim(tmp_path)
    assert json.loads((tmp_path/sessions.FILENAME).read_text()) == original


@pytest.mark.skipif(os.name != 'nt', reason='the Windows process probe')
def test_windows_probe_tells_a_live_process_from_a_finished_one():
    import subprocess
    import sys
    assert sessions._windows_alive(os.getpid())
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    child.wait()
    assert not sessions._windows_alive(child.pid)
