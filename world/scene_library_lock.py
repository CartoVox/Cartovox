"""Local scene membership transactions, using the existing reentrant OS lock.

The lock inode lives outside the library and is never deleted as a stale-lock
workaround. A process exit releases it. This coordinates cooperating processes
on one machine; it is not a distributed/cloud-sync lease or a render lock.
"""
from contextlib import contextmanager
from functools import wraps
import inspect
from pathlib import Path
import threading

from .document_lock import DocumentBusy, TIMEOUT, document_lock
_LOCAL = threading.local()


class SceneLibraryBusy(DocumentBusy):
    """Another request/process is changing this scene library."""


def current_root():
    """Pin namespace lookups within an operation if the save folder changes."""
    return getattr(_LOCAL, 'root', None)


@contextmanager
def library_lock(directory=None, *, timeout=TIMEOUT):
    default_directory = directory is None
    if directory is None:
        from .scene_projects import root
        directory = root()
    folder = Path(directory).absolute()
    if folder.is_symlink():
        raise ValueError('Scene library must not be a symbolic link')
    # document_lock deliberately skips nonexistent projects. Initialize only
    # the empty namespace first, so its canonical OS key always participates;
    # capacity, scene IDs and staging/publication remain inside the lock.
    folder.mkdir(parents=True, exist_ok=True)
    try:
        # document_lock takes TRANSACTIONS before the OS lock, preserving the
        # existing order for nested document/scene and world-backup operations.
        with document_lock(folder, timeout=timeout):
            previous = current_root()
            if default_directory and previous is None:
                from .scene_projects import root
                if root().resolve() != folder.resolve():
                    raise SceneLibraryBusy('The scene save folder changed. Retry in the current library.')
            if previous is None and (default_directory or folder.name == 'scenes'):
                _LOCAL.root = folder
            try:
                yield
            finally:
                _LOCAL.root = previous
    except SceneLibraryBusy:
        raise
    except DocumentBusy as error:
        raise SceneLibraryBusy('Another CartoVox process is changing the scene library. Retry after it finishes.') from error


def synchronized(function=None, *, directory=None):
    """Guard a membership operation; optional directory names an argument."""
    if function is None:
        return lambda target: synchronized(target, directory=directory)
    signature = inspect.signature(function)

    @wraps(function)
    def run(*args, **kwargs):
        folder = signature.bind(*args, **kwargs).arguments.get(directory) if directory else None
        with library_lock(folder):
            return function(*args, **kwargs)
    return run
