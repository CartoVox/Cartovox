"""The parallel gate hands its workers the slowest test files first.

Under ``--dist loadfile`` a file is one unit of work and workers fetch the
next file as they finish one, so the run ends when the last file to start
finishes. Left to itself xdist starts the files with the most tests first,
which puts the suite's two heaviest files -- a handful of tests that each
build worlds -- near the end, where one worker grinds through them alone
while the rest sit idle. ``scripts/run_professionalization_gate.py`` records
every file's seconds from the previous run and, when it runs in parallel,
names that record in ``CARTOVOX_TEST_FILE_SECONDS``; the hook below then
orders the collection slowest file first.

Only the order of whole files changes: the tests inside a file keep the order
they were written in, and the set of tests is untouched. The order must be
identical in every worker (xdist refuses to run otherwise), so it depends on
nothing but the record and the collection. A file the record has never seen
is new, and possibly slow, so it goes first. Without the variable, which is
every run outside a parallel gate, nothing moves.

``tests/conftest.py`` installs the hook.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

FILE_SECONDS = "CARTOVOX_TEST_FILE_SECONDS"


def read_file_seconds(environ=None) -> dict[str, float]:
    path = (os.environ if environ is None else environ).get(FILE_SECONDS)
    if not path:
        return {}
    try:
        record = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(record, dict):
        return {}
    return {str(name): float(seconds) for name, seconds in record.items()
            if isinstance(seconds, (int, float))}


def order_by_file_seconds(items, seconds: dict[str, float]) -> None:
    """Sort ``items`` in place: slowest file first, written order within it."""
    if not seconds:
        return
    first_seen: dict[str, int] = {}
    for position, item in enumerate(items):
        first_seen.setdefault(item.nodeid.split("::", 1)[0], position)

    def key(item):
        name = item.nodeid.split("::", 1)[0]
        return (-seconds.get(name, float("inf")), first_seen[name])

    # A stable sort on a per-file key keeps each file's tests in order.
    items.sort(key=key)


def pytest_collection_modifyitems(config, items):
    order_by_file_seconds(items, read_file_seconds())
