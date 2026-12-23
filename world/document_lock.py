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
#: How long an author's edit waits for its turn. On a large world the save
#: before it, and the reads that follow that save, each hold the documents
#: for five to seven seconds, so a second edit was refused.
EDIT_TIMEOUT = 60.0
_GUARD = threading.Lock()
_LOCKS = weakref.WeakValueDictionary()
_LOCAL = threading.local()


class DocumentBusy(RuntimeError):
    """Another local process holds the project's document transaction."""


class _Transactions:
    """A reentrant process-wide lock that readers may also hold together.

    ``acquire``/``release`` (and ``with``) are exclusive, as the RLock this
    replaced was: saves, publication and scene transactions. ``shared()``
    is for reads that need a complete snapshot of a project's documents:
    they exclude every writer but not each other. Before, the map lore, the
    gazetteer and the world facts each held the whole process's lock while
    they read, so at world open they queued behind one another.

    A writer that is waiting goes before readers that have not started, so
    a stream of reads cannot starve a save. A thread already holding the lock
    shared that asks for it again, exclusively or not, is granted another
    shared hold: inside a snapshot read every nested document lock is a read
    too (the gazetteer reads lore imports through ``map_documents``'
    synchronized readers), as it was when the outer read held the lock alone.
    Two readers waiting to become writers would wait for each other forever;
    so code inside a shared read must not save. A read that has something
    to publish takes the lock exclusively instead
    (``political_maps.publication_pending``).
    """

    def __init__(self):
        self._condition = threading.Condition(threading.Lock())
        self._owner = None
        self._depth = 0
        self._readers = {}
        self._writers_waiting = 0

    def acquire(self, blocking=True, timeout=-1):
        me = threading.get_ident()
        with self._condition:
            if self._owner == me:
                self._depth += 1
                return True
            if me in self._readers:
                self._readers[me] += 1
                return True
            free = lambda: self._owner is None and not self._readers  # noqa: E731
            if not blocking:
                acquired = free()
            else:
                self._writers_waiting += 1
                try:
                    acquired = self._condition.wait_for(
                        free, None if timeout is None or timeout < 0 else timeout)
                finally:
                    self._writers_waiting -= 1
                    if not acquired:
                        # Readers held back for this writer may go now.
                        self._condition.notify_all()
            if acquired:
                self._owner = me
                self._depth = 1
            return acquired

    def release(self):
        me = threading.get_ident()
        with self._condition:
            if self._owner == me:
                self._depth -= 1
                if not self._depth:
                    self._owner = None
                    self._condition.notify_all()
            elif me in self._readers:
                self._release_shared(me)
            else:
                raise RuntimeError('cannot release un-acquired lock')

    def reading(self):
        """Whether this thread holds the lock shared."""
        with self._condition:
            return threading.get_ident() in self._readers

    def _release_shared(self, me):
        self._readers[me] -= 1
        if not self._readers[me]:
            del self._readers[me]
            self._condition.notify_all()

    def __enter__(self):
        self.acquire()
        return True

    def __exit__(self, *_exc):
        self.release()

    @contextmanager
    def shared(self, timeout=None):
        me = threading.get_ident()
        with self._condition:
            if self._owner == me:
                # Reading inside its own save: the writer already excludes all.
                self._depth += 1
                mode = 'exclusive'
            elif me in self._readers:
                self._readers[me] += 1
                mode = 'shared'
            else:
                ready = lambda: self._owner is None and not self._writers_waiting  # noqa: E731
                if not self._condition.wait_for(
                        ready, None if timeout is None else max(0, timeout)):
                    raise DocumentBusy('Another CartoVox request is saving project documents. Retry after it finishes.')
                self._readers[me] = 1
                mode = 'shared'
        try:
            yield mode
        finally:
            with self._condition:
                if mode == 'exclusive':
                    self._depth -= 1
                else:
                    self._release_shared(me)


# Legacy scene/library transactions already use one process-wide mutex. Take
# that same mutex before any project lock, including nested manuscript writes,
# so identifier-based reads cannot invert the order of document reads.
TRANSACTIONS = _Transactions()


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
def document_lock(directory, *, timeout=TIMEOUT, shared=False):
    """Serialize local document access; ``None`` waits for the owner to finish.

    Saves retain the bounded default. Reads that need a complete document
    snapshot can wait through a long save without reporting a write conflict.
    The wait holds no edit-session claim and an owner's death releases the OS
    lock, just as it does for bounded writers.

    ``shared`` is for such reads: they still wait for every save and keep
    other processes out, but run beside each other. Code inside a shared
    hold must not save (see ``_Transactions``).
    """
    if shared or TRANSACTIONS.reading():
        # A lock asked for inside a shared read is a read as well.
        with TRANSACTIONS.shared(timeout) as mode:
            project = _project_lock if mode == 'exclusive' else _shared_project_lock
            with project(directory, timeout=timeout):
                yield
        return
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
    try:
        descriptor = _os_acquire(root, timeout)
        try:
            active.add(key)
            try: yield
            finally: active.remove(key)
        finally:
            _os_release(descriptor)
    finally:
        lock.release()


def _os_acquire(root, timeout):
    """Open the project's lock file and lock it against other processes."""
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
        return descriptor
    finally:
        if descriptor is not None and not held:
            os.close(descriptor)


def _os_release(descriptor):
    try:
        _os_unlock(descriptor)
    finally:
        os.close(descriptor)


class _SharedHold:
    """One OS lock on a project, held while any of this process's readers read."""

    def __init__(self):
        self.mutex = threading.Lock()
        self.readers = 0
        self.descriptor = None


_SHARED = weakref.WeakValueDictionary()


@contextmanager
def _shared_project_lock(directory, *, timeout):
    """The OS side of a shared read: the first reader locks, the last unlocks.

    Writers in this process are already kept out by TRANSACTIONS, which a
    reader releases only after this; other processes see one holder.
    """
    if directory is None:
        yield; return
    root = Path(directory).absolute()
    if root.is_symlink(): raise ValueError('Project lock directory must not be a symbolic link')
    if not root.is_dir():
        yield; return
    key = os.path.normcase(str(root.resolve()))
    active = getattr(_LOCAL, 'active', None)
    if active is None: active = _LOCAL.active = set()
    if key in active:
        yield; return
    with _GUARD:
        hold = _SHARED.get(key)
        if hold is None:
            hold = _SharedHold(); _SHARED[key] = hold
    with hold.mutex:
        if not hold.readers:
            hold.descriptor = _os_acquire(root, timeout)
        hold.readers += 1
    active.add(key)
    try:
        yield
    finally:
        active.remove(key)
        with hold.mutex:
            hold.readers -= 1
            if not hold.readers:
                descriptor, hold.descriptor = hold.descriptor, None
                _os_release(descriptor)
