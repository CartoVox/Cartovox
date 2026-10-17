"""Reentrant local OS locks for project validation and document publication.

The stable local lock inode is never removed while writers may be waiting.
It lives outside the synced project so a sync client cannot replace it. This
is cross-process coordination on one machine, not a distributed cloud lock.
"""
from __future__ import annotations
from contextlib import contextmanager
import os
import hashlib
import tempfile
import errno
from pathlib import Path
import stat
import threading
import time
import weakref

FILENAME = '.cartovox-documents.lock'
TIMEOUT = 5.0
_GUARD = threading.Lock()
_LOCKS = weakref.WeakValueDictionary()
_LOCAL = threading.local()
# Legacy scene/library transactions already use one process-wide mutex. Take
# that same mutex before any project lock, including nested manuscript writes,
# so identifier-based reads cannot invert the order of document reads.
TRANSACTIONS = threading.RLock()


class DocumentBusy(RuntimeError):
    """Another local process holds the project's document transaction."""


def _os_lock(descriptor):
    if os.name == 'nt':
        import msvcrt
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _os_unlock(descriptor):
    if os.name == 'nt':
        import msvcrt
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def lock_path(directory):
    key = os.path.normcase(os.path.realpath(directory))
    cache = Path(tempfile.gettempdir()) / ('cartovox-document-locks-' + str(getattr(os, 'getuid', lambda: 'user')()))
    return cache / (hashlib.sha256(key.encode()).hexdigest() + '.lock')


@contextmanager
def document_lock(directory, *, timeout=TIMEOUT):
    """Serialize local document access; ``None`` waits for the owner to finish.

    Saves retain the bounded default. Reads that need a complete document
    snapshot can wait through a long save without reporting a write conflict.
    The wait holds no edit-session claim and an owner's death releases the OS
    lock, just as it does for bounded writers.
    """
    acquired = (TRANSACTIONS.acquire() if timeout is None else
                TRANSACTIONS.acquire(timeout=max(0, timeout)))
    if not acquired:
        raise DocumentBusy('Another CartoVox request is saving project documents. Retry after it finishes.')
    try:
        with _project_lock(directory,timeout=timeout):yield
    finally:TRANSACTIONS.release()


@contextmanager
def _project_lock(directory, *, timeout):
    if directory is None:
        yield; return
    root = Path(directory).absolute()
    if root.is_symlink(): raise ValueError('Project lock directory must not be a symbolic link')
    # A preview of a not-yet-created project needs no publication lock.
    if not root.is_dir():
        yield; return
    key = os.path.normcase(str(root.resolve()))
    active = getattr(_LOCAL, 'active', None)
    if active is None: active = _LOCAL.active = set()
    if key in active:
        yield; return
    with _GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock(); _LOCKS[key] = lock
    acquired = (lock.acquire() if timeout is None else
                lock.acquire(timeout=max(0, timeout)))
    if not acquired:
        raise DocumentBusy('Another CartoVox request is saving this project. Retry after it finishes.')
    descriptor = None; held = False
    try:
        path = lock_path(root)
        if path.parent.is_symlink(): raise ValueError('Local project lock directory must not be a symbolic link')
        path.parent.mkdir(mode=0o700, exist_ok=True)
        if path.is_symlink(): raise ValueError('Project lock file must not be a symbolic link')
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        if not stat.S_ISREG(os.fstat(descriptor).st_mode): raise ValueError('Project lock must be a regular file')
        if os.fstat(descriptor).st_size == 0:
            try:
                os.write(descriptor, b'\0')
            except OSError:
                # Windows refuses a write to a byte another process has
                # locked: it wrote the byte first, and holds the lock now.
                pass
        deadline = None if timeout is None else time.monotonic() + max(0, timeout)
        while True:
            try:
                _os_lock(descriptor); held = True; break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN): raise
                if deadline is not None and time.monotonic() >= deadline:
                    raise DocumentBusy('Another CartoVox process is saving this project. Retry after it finishes.')
                time.sleep(.025 if deadline is None else
                           min(.025, max(0, deadline-time.monotonic())))
        active.add(key)
        try: yield
        finally: active.remove(key)
    finally:
        if descriptor is not None:
            try:
                if held: _os_unlock(descriptor)
            finally: os.close(descriptor)
        lock.release()
