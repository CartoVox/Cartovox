"""Reset only the disposable library owned by this browser harness."""
from pathlib import Path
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
            shutil.rmtree(entry)
        else:
            entry.unlink()


def drain_library_writers(timeout=45.0):
    """Join this pytest process's world workers before replacing its library."""
    deadline = time.monotonic() + timeout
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
