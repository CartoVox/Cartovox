"""Reset only the disposable library owned by this browser harness."""
from pathlib import Path
import errno
import shutil
import threading
import time

OWNER = '.e2e-owned-library'


def reset_library(root):
    root = Path(root)
    if (root / OWNER).read_text() != str(root.resolve()):
        raise ValueError('Refusing to reset a library not owned by the E2E harness')
    for entry in root.iterdir():
        if entry.name == OWNER:
            continue
        if entry.is_dir() and not entry.is_symlink():
            _remove_tree(entry)
        else:
            entry.unlink()


def _remove_tree(path, attempts=5):
    # A map tile drawn ahead can land in a world's .map-tiles between
    # rmtree listing the folder and removing it (ENOTEMPTY); the pool is
    # settled first (drain_library_writers), so a second pass finds it empty.
    for attempt in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except OSError as exc:
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST) or attempt == attempts - 1:
                raise
            time.sleep(0.2 * (attempt + 1))


def drain_library_writers(timeout=45.0):
    """Join this pytest process's world workers before replacing its library."""
    deadline = time.monotonic() + timeout
    # Tiles drawn ahead are written by the map pool's worker processes, not
    # by a thread here: let the pool finish what it is drawing, then stop it
    # (the next journey's open starts it again).
    from world import map_tile_pool
    pool = map_tile_pool.active()
    if pool is not None:
        pool.settle(min(30.0, timeout))
        pool.stop()
    while True:
        writers = [
            thread for thread in threading.enumerate()
            if thread.name.startswith(("cartovox-generation-", "kept-answers-"))
            or thread.name == "cartovox-open-warm"
        ]
        if not writers:
            return
        for thread in writers:
            thread.join(max(0, deadline - time.monotonic()))
        pending = [thread.name for thread in writers if thread.is_alive()]
        if pending:
            raise TimeoutError(f"Library writers still active before cleanup: {pending}")
        # A finished generation worker can start its warm-up just before exit.
