"""One Studio generation, two complete publications under one memory grant.

Sketch is a real saved world. The finer worker can only write in its own
folder. Stop, stale inputs, a failed check or a dead child leave Sketch usable.
"""
from __future__ import annotations

import dataclasses
import logging
import os
import re
from pathlib import Path
import shutil
import tempfile
import threading
from types import SimpleNamespace

from . import publication
from .document_lock import document_lock
from .folder_access import moving
from .manifest import atomic_write_json, load_manifest, record_revision
from .ui_text import Text
from .windows_safe import process_alive, remove_tree, rename_path

_lock = threading.RLock()
_active = {}
_log = logging.getLogger(__name__)


class _Refinement:
    """The second child reports to the strip, never to the finished Create job."""

    def __init__(self, tier):
        self.tier = tier
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.percent = 0
        self.root = self.recipe = self.build = self.error = None
        self.done = False
        self.simulating = False

    def opened(self, directory, build, recipe):
        self.root = Path(directory).resolve()
        self.world_id = self.root.name
        self.build, self.recipe = build, recipe
        self.title = (load_manifest(str(self.root)) or {}).get("name")
        with _lock:
            _active[self.root] = self

    def job(self):
        return dict(cancellable=True, cancel_requested=self.stop.is_set())

    def progress(self, fraction, _label, _estimate=None):
        self.percent = max(self.percent, min(98, int(100 * fraction)))

    def log(self, line):
        _log.debug("Refining %s: %s", self.world_id, line)

    def append_logs(self, lines):
        for line in lines:
            self.log(line)

    def update(self, **fields):
        pass  # The foreground job owns the title and previews.

    def complete(self, *args, **kwargs):
        self.done = True
        self.percent = 99

    def cancelled(self, *args, **kwargs):
        self.stop.set()

    def fail(self, error, *args, **kwargs):
        self.error = error


def simulating():
    """Whether a finer world is being built now: a whole second simulation,
    under the memory grant of the Create job that has already finished."""
    with _lock:
        return any(run.simulating for run in _active.values())


def status(directory, library, action):
    """S1's writer remains independently waitable by edits and readers."""
    root = Path(directory).resolve()
    with _lock:
        run = _active.get(root)
    if not run:
        return library
    if action == "stop-refining":
        with run.lock:
            run.stop.set()
    state = "refining" if library["state"] == "complete" else library["state"]
    return dict(library, state=state, refining=run.tier, percent=run.percent,
                stopping=run.stop.is_set())


def generate(handle, launch, held):
    from .build_process import BuildTask, supervise
    from .candidate_promise import read
    from .publication_work import library_status

    run = _Refinement(launch.refinement.tier)
    try:
        supervise(handle, launch.runner, held, live=launch.world_dir, on_map=run.opened)
        if not run.root or run.stop.is_set():
            return
        root = run.root
        if library_status(root)["state"] != "complete":
            return
        with moving(root), document_lock(root):
            if run.stop.is_set() or not _same_build(run):
                return
            before = _snapshot(root)
            promise = read(str(root))
        folder = Path(tempfile.mkdtemp(prefix=f".refining-{os.getpid()}-", dir=root.parent))
        try:
            target = folder / root.name
            target.mkdir()
            spec = dataclasses.replace(launch.refinement, world_id=root.name, out_dir=str(target),
                                       recipe_point=run.recipe, refinement_root=str(root))
            worker = BuildTask(launch.runner.function, spec, promise)
            worker.biomes = launch.runner.biomes
            run.checkpoint = SimpleNamespace(world_dir=str(target))
            # The Sketch's map was drawn in workers while its library was
            # written. A finer simulation wants that memory from here on.
            from .map_tile_pool import stop
            run.simulating = True
            stop()
            supervise(run, worker, held, live=str(target))
            if run.stop.is_set():
                return
            if run.error:
                raise run.error
            if not run.done or library_status(target)["state"] != "complete":
                raise RuntimeError("The finer build did not finish")
            if not publication.verify(target)["verified"]:
                raise RuntimeError("The finer map failed verification")
            _publish(run, target, before)
            from .kept_answers import keep_catalogue_when_quiet
            keep_catalogue_when_quiet(str(root))
        finally:
            # Never remove the only copy if the filesystem also refused rollback.
            if not (folder / "previous").exists():
                remove_tree(folder)
    except BaseException:
        if run.root is None:
            raise
        _log.exception("Kept the Sketch after refinement failed for %s", run.root)
    finally:
        with _lock:
            if _active.get(run.root) is run:
                del _active[run.root]


def recover(worlds_root):
    """A power loss between the two renames must not hide the author's world.

    Only restore a missing folder, never overwrite a project or remove an
    unknown copy. A rename on the same filesystem either happened or didn't.
    """
    from .world_ids import WORLD_ID_RE
    root = Path(worlds_root)
    for folder in root.glob(".refining-*"):
        match = re.fullmatch(r"\.refining-(\d{1,9})-[a-z0-9_]+", folder.name)
        if not match or folder.is_symlink() or not folder.is_dir():
            continue
        previous = folder / "previous"
        if previous.is_symlink() or not previous.is_dir() or (previous / "world.json").is_symlink():
            continue
        if not int(match[1]) or process_alive(int(match[1])):
            continue
        name = (load_manifest(str(previous)) or {}).get("id")
        if isinstance(name, str) and WORLD_ID_RE.fullmatch(name) and not os.path.lexists(root / name):
            rename_path(previous, root / name)


def _same_build(run):
    return (run.root.is_dir() and not run.root.is_symlink()
            and publication.last_completed_build_id(run.root) == run.build)


def _snapshot(root):
    """Only generated files may be replaced. Keep new author documents too."""
    from .publication_rollback import _kept
    result = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError("A linked file cannot be moved by refinement")
        if (path.is_file() and _kept(relative) and relative not in ("presentation.json", "overrides.json")
                and not publication.on_demand_output(relative)):
            stat = path.stat()
            result[relative] = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
    return result


def _carry(root, target, before, tier):
    from .storage import classify_path
    from .windows_safe import files_equal
    manifest = load_manifest(str(root))
    fine = load_manifest(str(target))
    # Both new builds start at revision 1 and each snapshot references its
    # own revision store. Import the live store together with its index,
    # then snapshot the final (post-goods) summary into that same store.
    for name in ("revisions", "snapshots"):
        if (target / name).is_dir():
            remove_tree(target / name)
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError("A linked file cannot be moved by refinement")
        if not path.is_file() or rel in ("world.json", publication.FILENAME):
            continue
        if rel in before and rel != "lore_overrides.json":
            continue
        if classify_path(rel) == "derived_cache" or publication.on_demand_output(rel):
            continue
        dest = target / rel
        if dest.exists() and rel not in ("presentation.json", "overrides.json"):
            if not files_equal(path, dest):
                raise ValueError(f"Preserving an edit to {rel} on Sketch")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    # Keep the Library identity, the author's notes, and the entire revision
    # chain. Append the new tier as a child of the *latest* Sketch revision.
    # Automatic names depend on the land. A name entered in Create is
    # already part of both recipes. A later rename wins at the guard below.
    merged = {**fine, **manifest, "resolved_config": fine["resolved_config"],
              "name": fine["name"], "creation_name_key": fine.get("creation_name_key"),
              "builds": manifest.get("builds", []) + fine.get("builds", [])}
    atomic_write_json(str(target / "world.json"), merged)
    from .diff import snapshot_world
    snapshot_world(str(target), label="generation")
    # Named for what it is: two rows of "Initial generation" gave no way to
    # tell the Sketch from the finer world when going back to one of them.
    record_revision(str(target), kind="generation",
                    label=Text("Refined to {tier}", tier=Text("Full" if tier == "full" else "Quick")),
                    resolved_config=fine["resolved_config"], extra=fine["revisions"][-1]["metadata"])


def _publish(run, target, before):
    from .manager import rebuild_index, invalidate_search_index
    from .read_caches import release
    root = run.root
    previous = target.parent / "previous"
    with moving(root), document_lock(root):
        if run.stop.is_set() or not _same_build(run):
            return
        if (load_manifest(str(root)) or {}).get("name") != run.title:
            return
        current = _snapshot(root)
        if any(current.get(name) != stamp for name, stamp in before.items()):
            return  # A simulation or canon edit takes precedence over resolution.
        _carry(root, target, before, run.tier)
        with run.lock:
            if run.stop.is_set():
                return
            rename_path(root, previous)
            try:
                rename_path(target, root)
            except BaseException:
                rename_path(previous, root)
                raise
        release()
        invalidate_search_index()
    remove_tree(previous)
    rebuild_index()
