"""Shared helpers for tests that assert on JavaScript and CSS source.

Several suites here check that a file does *not* contain something — no
`innerHTML`, no literal fallback inside `var()`, no storage key outside its
owner. Those assertions kept failing against the comment that explained the
very rule being asserted, four separate times across the App settings work.

`strip_comments` is the fix, and it lives here so the next suite that needs it
finds it instead of rediscovering the problem.
"""

from source_helpers import code_between, strip_comments


__all__ = ("code_between", "strip_comments")


# ---------------------------------------------------------------------------
# The real library is not a fixture.
#
# `worlds/` at the repository root is the developer's own library, and with
# no CARTOVOX_DATA_DIR set it is also where `world.manager` resolves the
# library by default. A test that reaches a library-cache writer without
# pointing it elsewhere rewrites real files: on 2026-09-10 the search route
# test rebuilt `worlds/search_index.json` from every real world, silently, on
# every full run. Derived caches survive that; the next such test may not be
# writing a cache. So every test fails loudly the moment it writes there.
# ---------------------------------------------------------------------------

import os as _os
from pathlib import Path as _Path

import pytest as _pytest


@_pytest.fixture(scope="session")
def playwright_browser():
    """One synchronous Chromium runtime shared by every browser-backed suite.

    Playwright's sync context owns an asyncio loop for its whole lifetime. Two
    session or module fixtures cannot open nested sync contexts on the same
    thread, so the static-layout and real-journey suites share this browser and
    continue to isolate their own pages and contexts.
    """
    playwright = _pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runtime:
        options = {"headless": True}
        executable = _os.environ.get("ATLAS_E2E_EXECUTABLE")
        if executable:
            options["executable_path"] = executable
        net_log = _os.environ.get("ATLAS_E2E_NET_LOG")
        if net_log:
            net_log_path = _Path(net_log).resolve()
            net_log_path.parent.mkdir(parents=True, exist_ok=True)
            options["args"] = [f"--log-net-log={net_log_path}"]
        try:
            browser = runtime.chromium.launch(**options)
        except playwright.Error as exc:
            if "Executable doesn't exist" in str(exc):
                _pytest.skip("Playwright Chromium is not installed")
            raise
        try:
            yield browser
        finally:
            browser.close()

REAL_LIBRARY = _os.path.realpath(str(_Path(__file__).resolve().parents[1] / "worlds"))


def _real_library_roots() -> tuple[str, ...]:
    """Every folder a test must never write into or delete from.

    A source checkout keeps its library beside the code: worlds, scenes and the
    shared structure, artwork and style libraries all sit at the repository
    root. An installed copy keeps them in the per-user data folder, which a
    test run on a developer's machine can equally reach.
    """
    from world.paths import LIBRARY_FOLDERS, project_root, user_data_root
    roots = []
    for base in (project_root(), user_data_root()):
        roots.extend(_os.path.realpath(str(_Path(base) / name))
                     for name in LIBRARY_FOLDERS)
    return tuple(dict.fromkeys(roots))


REAL_LIBRARY_ROOTS = _real_library_roots()


def _under_real_library(path) -> bool:
    try:
        real = _os.path.realpath(_os.fspath(path))
    except TypeError:
        return False
    return any(real == root or real.startswith(root + _os.sep)
               for root in REAL_LIBRARY_ROOTS)


@_pytest.fixture(autouse=True)
def _no_writes_to_the_real_library(monkeypatch):
    from world import manager, manifest, search_index

    def refuse(what, path):
        raise AssertionError(
            f"this test writes into the real library: {what} -> {path}. "
            "Point it at a temporary root (CARTOVOX_DATA_DIR, a "
            "worlds_root context, or a patch) instead.")

    real_write_json = manifest.atomic_write_json

    def guarded_write_json(path, data, **kwargs):
        if _under_real_library(path):
            refuse("atomic_write_json", path)
        return real_write_json(path, data, **kwargs)

    real_write_index = search_index.write_index

    def guarded_write_index(worlds_root, **kwargs):
        if _under_real_library(worlds_root):
            refuse("search_index.write_index", worlds_root)
        return real_write_index(worlds_root, **kwargs)

    real_save_index = manager.save_index

    def guarded_save_index(data):
        if _under_real_library(manager.worlds_dir()):
            refuse("manager.save_index", manager.index_path())
        return real_save_index(data)

    real_invalidate = manager.invalidate_search_index

    def guarded_invalidate(worlds_root=None):
        root = str(worlds_root) if worlds_root else manager.worlds_dir()
        if _under_real_library(root):
            refuse("manager.invalidate_search_index",
                   _os.path.join(root, search_index.INDEX_FILENAME))
        return real_invalidate(worlds_root)

    # Deleting or moving out of the library is at least as destructive as
    # writing into it: emptying the trash, a storage cleanup or a stray
    # rmtree in a test would take an author's worlds with it.
    import shutil as _shutil

    def guard_removal(name, function, *path_arguments):
        def guarded(*args, **kwargs):
            # A name relative to an open directory (how rmtree removes the
            # children of a folder it has already been allowed to remove)
            # says nothing about the working directory; the call that opened
            # that folder was checked.
            if any(kwargs.get(key) is not None
                   for key in ("dir_fd", "src_dir_fd", "dst_dir_fd")):
                return function(*args, **kwargs)
            for index in path_arguments:
                if index < len(args) and _under_real_library(args[index]):
                    refuse(name, args[index])
            return function(*args, **kwargs)
        return guarded

    monkeypatch.setattr(_shutil, "rmtree", guard_removal("shutil.rmtree", _shutil.rmtree, 0))
    monkeypatch.setattr(_shutil, "move", guard_removal("shutil.move", _shutil.move, 0))
    for name in ("unlink", "remove", "rmdir"):
        monkeypatch.setattr(_os, name, guard_removal(f"os.{name}", getattr(_os, name), 0))
    for name in ("rename", "replace"):
        monkeypatch.setattr(_os, name, guard_removal(f"os.{name}", getattr(_os, name), 0, 1))

    # Modules bind these names at import, so patch every binding that writes.
    monkeypatch.setattr(manager, "invalidate_search_index", guarded_invalidate)
    monkeypatch.setattr(manifest, "atomic_write_json", guarded_write_json)
    monkeypatch.setattr(manager, "atomic_write_json", guarded_write_json)
    monkeypatch.setattr(search_index, "write_index", guarded_write_index)
    monkeypatch.setattr(manager, "save_index", guarded_save_index)
    yield
