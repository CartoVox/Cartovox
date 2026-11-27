"""Whether the local server is answering requests right now.

Work the server does for itself -- importing the map stack while the title
screen shows, keeping a world's answers ahead of the reads that want them --
shares one interpreter with the requests that paint the screen. Started at
a fixed moment it landed in the middle of a world's open (the map stack's
import began 2.5 s after the server, just as the World map asked for its
catalogue). It waits for a quiet moment instead: no request running, and
none ended for a little while.

``studio.py`` marks each request's start and end; nothing else writes here.
"""

from __future__ import annotations

import threading
import time

_LOCK = threading.Lock()
_RUNNING = 0
_LAST_END = time.monotonic()


def request_began() -> None:
    global _RUNNING
    with _LOCK:
        _RUNNING += 1


def request_ended() -> None:
    global _RUNNING, _LAST_END
    with _LOCK:
        _RUNNING = max(0, _RUNNING - 1)
        _LAST_END = time.monotonic()


def quiet_for(besides: int = 0) -> float:
    """Seconds since the last request ended; 0 while one is running.

    ``besides``: how many running requests not to count -- a request that
    waits for the others to finish counts itself."""
    with _LOCK:
        if _RUNNING > besides:
            return 0.0
        return max(0.0, time.monotonic() - _LAST_END)


def wait_for_quiet(quiet_s: float, limit_s: float, *, poll_s: float = 0.05,
                   besides: int = 0) -> bool:
    """Wait until the server has been quiet for ``quiet_s``, or ``limit_s``
    has passed; whether it went quiet. A page that never stops asking
    (a long build's progress polls) gets the work after ``limit_s``.
    ``besides`` is as :func:`quiet_for`'s."""
    deadline = time.monotonic() + limit_s
    while True:
        if quiet_for(besides) >= quiet_s:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll_s)
