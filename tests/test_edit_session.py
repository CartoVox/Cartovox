"""Cooperative session ownership never steals a live remote edition."""
import json
import os
import time
import pytest
from world import edit_session as sessions
from world import windows_safe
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
    monkeypatch.setattr(windows_safe, 'WINDOWS', True)
    monkeypatch.setattr(windows_safe, '_windows_alive', lambda pid: False)
    foreign(tmp_path, machine=sessions.MACHINE, pid=987654)
    assert sessions.state(tmp_path)['stale']
    assert sessions.claim(tmp_path)['owned']
    assert list((tmp_path/'.sync-preserved').glob('session-*.json'))
    sessions.release(tmp_path, sessions.state(tmp_path)['token'])


def test_windows_live_previous_session_still_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(windows_safe, 'WINDOWS', True)
    monkeypatch.setattr(windows_safe, '_windows_alive', lambda pid: True)
    original = foreign(tmp_path, machine=sessions.MACHINE, pid=987654)
    with pytest.raises(SyncConflict, match='Another project session'):
        sessions.claim(tmp_path)
    assert json.loads((tmp_path/sessions.FILENAME).read_text()) == original


@pytest.mark.skipif(os.name != 'nt', reason='the Windows process probe')
def test_windows_probe_tells_a_live_process_from_a_finished_one():
    import subprocess
    import sys
    assert windows_safe._windows_alive(os.getpid())
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    child.wait()
    assert not windows_safe._windows_alive(child.pid)


class _Kernel32:
    """OpenProcess/GetExitCodeProcess as Windows answers them, per pid."""

    def __init__(self, processes, errors):
        self.processes, self.errors, self.closed, self.last_error = processes, errors, [], 0
        for name in ('OpenProcess', 'GetExitCodeProcess', 'CloseHandle'):
            # A foreign function: callable, and takes restype/argtypes.
            setattr(self, name, type(name, (), {
                '__call__': staticmethod(getattr(self, '_' + name))})())

    def _OpenProcess(self, access, inherit, pid):
        assert access == 0x1000 and not inherit
        if pid in self.processes:
            return 1000 + pid
        self.last_error = self.errors.get(pid, 87)
        return None

    def _GetExitCodeProcess(self, handle, code):
        code._obj.value = self.processes[handle - 1000]
        return 1

    def _CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


@pytest.mark.parametrize('pid, alive', [
    (10, True),     # STILL_ACTIVE
    (11, False),    # exited, its handle still held somewhere
    (12, False),    # ERROR_INVALID_PARAMETER: no such process
    (13, True),     # ERROR_ACCESS_DENIED: another user's live process
])
def test_windows_probe_reads_open_process_and_exit_code(monkeypatch, pid, alive):
    import ctypes
    kernel = _Kernel32({10: 259, 11: 0}, {13: 5})
    monkeypatch.setattr(ctypes, 'WinDLL', lambda name, use_last_error: kernel, raising=False)
    monkeypatch.setattr(ctypes, 'get_last_error', lambda: kernel.last_error, raising=False)
    monkeypatch.setattr(sessions.os, 'kill', lambda *_a: pytest.fail('os.kill on Windows'))
    assert windows_safe._windows_alive(pid) is alive
    assert kernel.closed == ([1000 + pid] if pid in kernel.processes else [])


@pytest.mark.parametrize('error', [ProcessLookupError(3, 'No such process'),
                                   OSError(22, 'Invalid argument')])
def test_posix_dead_previous_session_is_taken_over(tmp_path, monkeypatch, error):
    monkeypatch.setattr(windows_safe, 'WINDOWS', False)

    def kill(*_args):
        raise error
    monkeypatch.setattr(sessions.os, 'kill', kill)
    assert sessions._alive(987654) is False
    foreign(tmp_path, machine=sessions.MACHINE, pid=987654)
    assert sessions.claim(tmp_path)['owned']
    sessions.release(tmp_path, sessions.state(tmp_path)['token'])


def test_a_quiet_marker_on_this_machine_is_taken_over_even_if_its_pid_was_reused(
        tmp_path, monkeypatch):
    # Windows hands a dead session's id to the next program soon enough.
    monkeypatch.setattr(sessions, '_alive', lambda pid: True)
    foreign(tmp_path, machine=sessions.MACHINE, pid=987654,
            updated=time.time() - sessions.STALE_SECONDS - 1)
    assert sessions.claim(tmp_path)['owned']
    sessions.release(tmp_path, sessions.state(tmp_path)['token'])
