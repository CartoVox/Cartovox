"""A visible single-writer session marker for cooperative synced projects.

Cloud delivery is asynchronous. This marker complements local OS locks and
conflict-copy detection; it cannot arbitrate simultaneous offline writers.
"""
from __future__ import annotations
import atexit
import hashlib
import json
import math
import os
from pathlib import Path
import socket
import threading
import time
import uuid
from .document_lock import document_lock
from .sync_conflicts import PRESERVED, SyncConflict, scan

FILENAME = '.cartovox-edit-session.json'
SESSION = uuid.uuid4().hex
MACHINE = hashlib.sha256((socket.gethostname()+str(getattr(os,'getuid',lambda:'user')())).encode()).hexdigest()[:16]
STALE_SECONDS = 300
_GUARD = threading.RLock()
_OWNED = set()
_STARTED = False


def _read(root):
    path=Path(root)/FILENAME
    if path.is_symlink():raise ValueError('Project session marker must not be a symbolic link')
    if not path.exists():return None
    if not path.is_file() or path.stat().st_size>4096:raise ValueError('Project session marker is damaged')
    try:record=json.loads(path.read_text('utf-8'))
    except (ValueError,UnicodeError) as error:raise ValueError('Project session marker is damaged') from error
    if (not isinstance(record,dict) or record.get('schema')!=1 or not isinstance(record.get('session'),str)
            or not isinstance(record.get('machine'),str) or type(record.get('pid')) is not int or record['pid']<1
            or not isinstance(record.get('updated'),(int,float)) or not math.isfinite(record['updated'])):
        raise ValueError('Project session marker is damaged')
    return record


_WINDOWS = os.name == 'nt'


def _alive(pid):
    if _WINDOWS:return _windows_alive(pid)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False
    except PermissionError:return True
    except OSError:return False


def _windows_alive(pid):
    # os.kill(pid, 0) is no probe on Windows: signal 0 is CTRL_C_EVENT. The
    # windowed app has no console, so it raised OSError, and every write to a
    # world an earlier session left marked answered 500. With a console it
    # would have sent Ctrl+C instead.
    import ctypes
    from ctypes import wintypes
    kernel32=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel32.OpenProcess.restype=wintypes.HANDLE
    kernel32.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes=(wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes=(wintypes.HANDLE,)
    handle=kernel32.OpenProcess(0x1000,False,pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        # Access denied means a process exists; anything else (an invalid
        # parameter) means no process has that id.
        return ctypes.get_last_error()==5
    try:
        code=wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle,ctypes.byref(code)):return True
        return code.value==259  # STILL_ACTIVE
    finally:kernel32.CloseHandle(handle)


def state(directory):
    record=_read(directory)
    token=hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest()
    owned=bool(record and record['session']==SESSION and record['machine']==MACHINE and record['pid']==os.getpid())
    # On this machine a session that stopped heartbeating is gone even when
    # its process id now belongs to another program (Windows reuses them).
    quiet=bool(record and time.time()-record['updated']>STALE_SECONDS)
    stale=bool(record and not owned and ((record['machine']==MACHINE and (quiet or not _alive(record['pid']))) or
                                       (record['machine']!=MACHINE and quiet)))
    return dict(owner=record,owned=owned,stale=stale,token=token,
        note='One writer per project. Finish syncing before changing devices; offline devices cannot observe each other’s locks.')


def _remember(root, record):
    recovery=Path(root)/PRESERVED
    if recovery.is_symlink():raise ValueError('Session recovery must stay inside the project')
    recovery.mkdir(exist_ok=True)
    path=recovery/('session-'+str(time.time_ns())+'.json')
    with path.open('x',encoding='utf-8') as stream:json.dump(record,stream)


def _publish(root, record):
    from .manifest import atomic_write_json
    atomic_write_json(str(Path(root)/FILENAME),record)


def _heartbeat():
    while True:
        time.sleep(30)
        with _GUARD:roots=tuple(_OWNED)
        for root in roots:
            try:
                with document_lock(root,timeout=.1):
                    record=_read(root)
                    if record and record['session']==SESSION:
                        _publish(root,{**record,'updated':time.time()})
                    else:
                        with _GUARD:_OWNED.discard(root)
            except (OSError,ValueError,RuntimeError):pass


def claim(directory):
    global _STARTED
    root=str(Path(directory).absolute())
    with document_lock(root):
        status=scan(root)
        if status['conflicts']:raise SyncConflict('Sync conflict copies need review before editing. Open Project sync safety in the Compendium.')
        current=state(root)
        if current['owner'] and not current['owned']:
            if current['owner']['machine']==MACHINE and current['stale']:
                _remember(root,current['owner'])
            else:
                raise SyncConflict('Another project session owns editing. Keep this world read-only; review its session in Project sync safety.')
        _publish(root,dict(schema=1,session=SESSION,machine=MACHINE,pid=os.getpid(),updated=time.time()))
        with _GUARD:
            _OWNED.add(root)
            if not _STARTED:
                _STARTED=True;threading.Thread(target=_heartbeat,daemon=True,name='cartovox-edit-sessions').start()
    return state(root)


def release(directory, token):
    root=str(Path(directory).absolute())
    with document_lock(root):
        current=state(root)
        if current['token']!=token:raise SyncConflict('The project session changed. Refresh its state before releasing it.')
        if current['owner']:
            if not (current['owned'] or current['stale']):raise SyncConflict('A live foreign session cannot be released here.')
            _remember(root,current['owner'])
            (Path(root)/FILENAME).unlink()
        with _GUARD:_OWNED.discard(root)
    return state(root)


def _close():
    with _GUARD:roots=tuple(_OWNED)
    for root in roots:
        try:
            with document_lock(root,timeout=.1):
                current=state(root)
                if current['owned']:(Path(root)/FILENAME).unlink()
        except (OSError,ValueError,RuntimeError):pass


atexit.register(_close)
