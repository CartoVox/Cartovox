"""The folders a test run must never write into, delete from or move out of.

Imported by name, never through ``conftest``: when the whole tree is
collected, ``conftest`` can resolve to ``tests/e2e/conftest.py``.
"""

from __future__ import annotations

import os
from pathlib import Path


def real_library_roots() -> tuple[str, ...]:
    """Every folder a test must never write into or delete from.

    A source checkout keeps its library beside the code: worlds, scenes and the
    shared structure, artwork and style libraries all sit at the repository
    root. An installed copy keeps them in the per-user data folder, which a
    test run on a developer's machine can equally reach.
    """
    from world.paths import LIBRARY_FOLDERS, project_root, user_data_root
    roots = []
    for base in (project_root(), user_data_root()):
        roots.extend(os.path.realpath(str(Path(base) / name))
                     for name in LIBRARY_FOLDERS)
    return tuple(dict.fromkeys(roots))


REAL_LIBRARY_ROOTS = real_library_roots()
