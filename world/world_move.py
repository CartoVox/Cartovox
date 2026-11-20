"""A world's folder follows its name.

An author looking in the app's folder used to find ``world_1a2b3c4d5e6f``
and no way to tell which world it was. A world's folder is now named for it
(world/world_ids.py): when it is created where the name is already known,
when its first build names it, and whenever the author renames it -- if
that is safe.

Moving a folder is safe only when nothing else is using it, so a move is
refused, with the reason in a sentence the author can act on, while a job is
running for the world, while another CartoVox session holds it for editing,
or while a rebuilt draft of it is being built. Otherwise every reference to
the old id is rewritten in the same operation:

* inside the folder: the manifest's id, the absolute folder path the config,
  manifest and recipe record, and the id inside the job checkpoint;
* outside it: scene links and hotspots, tabletop and campaign references,
  rebuild drafts made from it, the provenance other worlds keep of it (a
  reseed's lineage, a kept version, an upgraded or rebuilt copy), and the
  Library's index and search cache.

All of it is read and planned first; the folder is renamed only then, and if
any rewrite after the rename fails, the rename and every file already
rewritten are put back. Revision snapshots are history and are never
rewritten: their recorded digests stay true, and a restore replaces the
folder path anyway (``override._resolved_config_for_world``).
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .manifest import atomic_write_json, load_manifest, read_json
from .world_ids import is_world_id, named_world_id, new_world_id
from .windows_safe import atomic_write_bytes, remove_tree, rename_path


class MoveRefused(RuntimeError):
    """The folder stays where it is; ``str()`` says why, for the author."""


#: Folders inside a world that never hold a reference to be rewritten:
#: revision snapshots are immutable history with recorded digests, and the
#: caches are keyed by content, not by where the world is.
_SKIP_DIRS = frozenset({"revisions", ".stage-cache", ".render-cache",
                        ".map-tiles", ".rebuild-drafts", ".sync-preserved"})

#: Text files read for references; everything else is binary or rendered.
_TEXT_SUFFIXES = (".json",)

#: The largest file scanned for references. The world's summary and lore are
#: a few megabytes; anything past this is data, not a record of where things
#: are.
_MAX_SCAN_BYTES = 64 * 1024 * 1024


# ---------------------------------------------------------------------------
# Rewriting
# ---------------------------------------------------------------------------

def _id_pattern(world_id: str) -> "re.Pattern[str]":
    """``world_id`` as a whole id inside a longer string (a route, a path)."""
    return re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(world_id)
                      + r"(?![A-Za-z0-9_-])")


def _roots(world_dir: str) -> List[str]:
    """Every spelling of a folder a saved path may hold (``/tmp`` and the
    ``/private/tmp`` it resolves to, on a Mac)."""
    spellings = []
    for value in (os.path.abspath(world_dir), os.path.realpath(world_dir)):
        if value not in spellings:
            spellings.append(value)
    return spellings


def _rewrite_value(value: Any, *, old_roots: List[str], new_root: str,
                   pattern: "re.Pattern[str]", new_id: str) -> Any:
    if isinstance(value, dict):
        return {key: _rewrite_value(item, old_roots=old_roots, new_root=new_root,
                                    pattern=pattern, new_id=new_id)
                for key, item in value.items()}
    if isinstance(value, list):
        return [_rewrite_value(item, old_roots=old_roots, new_root=new_root,
                               pattern=pattern, new_id=new_id) for item in value]
    if isinstance(value, str):
        for root in old_roots:
            if value == root or value.startswith(root + os.sep):
                return new_root + value[len(root):]
        return pattern.sub(new_id, value)
    return value


class _Plan:
    """Files to rewrite, held with their original bytes so a failed move can
    be put back exactly."""

    def __init__(self) -> None:
        self.rows: List[Tuple[str, bytes, Any]] = []
        self.written: List[Tuple[str, bytes]] = []
        #: Run once every file is written (re-signing a draft against the
        #: moved folder); a failure there leaves the move standing.
        self.after: List[Callable[[], None]] = []

    def add(self, path: str, original: bytes, document: Any) -> None:
        self.rows.append((path, original, document))

    def write(self, relocate: Callable[[str], str] = lambda path: path) -> None:
        for path, original, document in self.rows:
            target = relocate(path)
            atomic_write_json(target, document)
            self.written.append((target, original))

    def undo(self) -> None:
        for path, original in reversed(self.written):
            try:
                atomic_write_bytes(path, original)
            except OSError:
                pass


def _read_document(path: str) -> Tuple[Optional[bytes], Any]:
    try:
        if os.path.islink(path) or os.path.getsize(path) > _MAX_SCAN_BYTES:
            return None, None
        with open(path, "rb") as handle:
            raw = handle.read()
        return raw, json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None, None


def _plan_file(plan: _Plan, path: str, needles: Iterable[str], **rewrite: Any) -> bool:
    """Plan one JSON file's rewrite if it mentions the old folder or id."""
    raw, document = _read_document(path)
    if raw is None:
        return False
    text = raw.decode("utf-8", "replace")
    if not any(needle in text for needle in needles):
        return False
    rewritten = _rewrite_value(document, **rewrite)
    if rewritten == document:
        return False
    plan.add(path, raw, rewritten)
    return True


def _inside_files(world_dir: str) -> Iterable[str]:
    for folder, dirs, files in os.walk(world_dir):
        dirs[:] = [name for name in dirs if name not in _SKIP_DIRS
                   and not os.path.islink(os.path.join(folder, name))]
        for name in files:
            if name.endswith(_TEXT_SUFFIXES):
                yield os.path.join(folder, name)


def _needles(old_id: str, old_roots: List[str]) -> List[str]:
    # A path as JSON spells it: a Windows backslash is written doubled.
    return [old_id] + [json.dumps(root)[1:-1] for root in old_roots]


def plan_inside(world_dir: str, old_id: str, new_id: str, new_dir: str, *,
                rewrite_inputs: bool = False) -> _Plan:
    """The world's own files that record its id or its folder.

    The manifest takes the new id and remembers the old ones
    (``former_ids``), so a vault or a backup exported before the move is
    still recognised as this world's. The simulation's canonical inputs
    (``freshness.CANONICAL_INPUTS``) are left as they are unless
    ``rewrite_inputs``: the only thing in them that names the folder is the
    config's ``out_dir``, which every build replaces with the folder it is
    read from (``override._resolved_config_for_world``), and rewriting them
    would make every drawn view of the world stale. A new world's first
    build has drawn none, and rewrites them too.
    """
    from .freshness import CANONICAL_INPUTS
    plan = _Plan()
    old_roots = _roots(world_dir)
    rewrite = dict(old_roots=old_roots, new_root=os.path.realpath(
        os.path.join(os.path.dirname(os.path.realpath(world_dir)),
                     os.path.basename(new_dir))),
        pattern=_id_pattern(old_id), new_id=new_id)
    needles = _needles(old_id, old_roots)
    manifest = os.path.join(world_dir, "world.json")
    inputs = {os.path.join(world_dir, name) for name in CANONICAL_INPUTS}
    for path in _inside_files(world_dir):
        if path == manifest or (path in inputs and not rewrite_inputs):
            continue
        _plan_file(plan, path, needles, **rewrite)
    raw, document = _read_document(manifest)
    if raw is not None and isinstance(document, dict):
        moved = _rewrite_value(document, **rewrite)
        moved["id"] = new_id
        former = [item for item in (document.get("former_ids") or [])
                  if isinstance(item, str) and item != new_id]
        moved["former_ids"] = former + ([old_id] if old_id not in former else [])
        plan.add(manifest, raw, moved)
    return plan


def plan_outside(worlds_root: str, old_id: str, new_id: str,
                 created_at: Any) -> Tuple[_Plan, List[str]]:
    """References to the world kept outside its folder, and what they are.

    Returns the plan and one plain line per kind of reference rewritten
    ("2 scenes linked to it"), for the response and the log.
    """
    from . import world_move_references as references
    return references.plan(worlds_root, old_id, new_id, created_at)


# ---------------------------------------------------------------------------
# Whether a move is safe
# ---------------------------------------------------------------------------

def blockers(worlds_root: str, world_id: str, *, own_job: Optional[str] = None) -> List[str]:
    """Why this world's folder cannot move now; empty when it can.

    ``own_job`` is the key of the job doing the move (a first build naming
    its own world), which does not count against it.
    """
    from .jobs import REGISTRY, RENDER_REGISTRY
    reasons: List[str] = []
    with REGISTRY.lock:
        for key, job in REGISTRY.jobs.items():
            if key == own_job or job.get("status") not in ("running", "queued"):
                continue
            if world_id in (key, job.get("world_id")):
                reasons.append("a job is running for this world; its folder can "
                               "follow the name once the job finishes")
                break
    with RENDER_REGISTRY.lock:
        job = RENDER_REGISTRY.jobs.get(world_id)
        if job and job.get("status") in ("running", "queued"):
            reasons.append("Render Studio is drawing this world; its folder can "
                           "follow the name once the drawing finishes")
    world_dir = os.path.join(worlds_root, world_id)
    try:
        from .edit_session import state as session_state
        session = session_state(world_dir)
        if session["owner"] and not session["owned"] and not session["stale"]:
            reasons.append("another CartoVox window or device holds this world "
                           "open for editing")
    except (OSError, ValueError):
        reasons.append("this world's editing session marker could not be read")
    if _drafts_building(worlds_root, world_id):
        reasons.append("a rebuilt draft of this world is being built or saved")
    staging = os.path.join(worlds_root, f".{world_id}.version-update")
    if os.path.lexists(staging):
        reasons.append("an update to this version is keeping a copy of this world")
    return reasons


def _drafts_building(worlds_root: str, world_id: str) -> bool:
    root = Path(worlds_root) / ".rebuild-drafts"
    if not root.is_dir() or root.is_symlink():
        return False
    for folder in root.iterdir():
        state = read_json(str(folder / "draft.json"), None)
        if (isinstance(state, dict) and state.get("source_id") == world_id
                and state.get("status") in ("queued", "building")):
            return True
    return False


# ---------------------------------------------------------------------------
# Moving
# ---------------------------------------------------------------------------

def _free_target(worlds_root: str, old_id: str, name: str) -> str:
    target = named_world_id(old_id, name)
    while target != old_id and os.path.lexists(os.path.join(worlds_root, target)):
        target = new_world_id(name)
    return target


def move_world(worlds_root: str, old_id: str, new_id: str, *,
               own_job: Optional[str] = None, rewrite_inputs: bool = False,
               log: Callable[[str], None] = lambda line: None) -> Dict[str, Any]:
    """Move ``worlds_root/old_id`` to ``worlds_root/new_id``, references and all.

    Raises :class:`MoveRefused` when it is not safe, and leaves everything as
    it was. Returns ``{"world_id", "moved_from", "references"}``.
    """
    from .document_lock import DocumentBusy, document_lock
    if not is_world_id(old_id) or not is_world_id(new_id):
        raise MoveRefused("the folder name would not be a valid world id")
    old_dir = os.path.join(worlds_root, old_id)
    new_dir = os.path.join(worlds_root, new_id)
    if not os.path.isdir(old_dir) or os.path.islink(old_dir):
        raise MoveRefused("the world's folder is not where the Library expects it")
    if os.path.lexists(new_dir):
        raise MoveRefused(f"a folder called {new_id} already exists")
    try:
        with document_lock(old_dir, timeout=2.0):
            reasons = blockers(worlds_root, old_id, own_job=own_job)
            if reasons:
                raise MoveRefused(reasons[0])
            manifest = load_manifest(old_dir) or {}
            inside = plan_inside(old_dir, old_id, new_id, new_dir,
                                 rewrite_inputs=rewrite_inputs)
            outside, described = plan_outside(worlds_root, old_id, new_id,
                                              manifest.get("created_at"))
            # Keep a missing-folder lookup out of the gap between the
            # filesystem rename and publication of its durable alias.
            with _ALIASES_LOCK:
                try:
                    rename_path(old_dir, new_dir)
                except OSError as error:
                    raise MoveRefused(
                        "the system would not rename its folder, usually because a "
                        "file in it is open in another program") from error
                def relocated(path: str) -> str:
                    # Every planned inside path was found by walking old_dir.
                    return new_dir + path[len(old_dir):]

                try:
                    inside.write(relocated)
                    outside.write()
                    _move_session(old_dir, new_dir)
                except BaseException:
                    outside.undo()
                    inside.undo()
                    try:
                        rename_path(new_dir, old_dir)
                    except OSError:
                        pass
                    raise
                try:
                    _record_alias(worlds_root, old_id, new_id)
                except OSError:
                    pass
    except DocumentBusy as error:
        raise MoveRefused("another CartoVox request is saving this world right "
                          "now; try the rename again in a moment") from error
    except OSError as error:
        raise MoveRefused(f"its files could not all be updated ({error})") from error
    for step in outside.after:
        try:
            step()
        except (OSError, ValueError):
            pass
    try:
        # The world's collection card names its folder; it follows here.
        # A move never issues a card, which would write into the world.
        from .world_collection import issue_missing
        issue_missing(new_dir, issue=False)
    except (OSError, ValueError, RuntimeError):
        pass
    _after_move(worlds_root, old_dir)
    for line in described:
        log(f"[library] updated {line}")
    return {"world_id": new_id, "moved_from": old_id, "references": described}


#: In the library root: where each moved world went, so a link, a bookmark
#: or another open window that still names an old id reaches the world.
ALIASES_NAME = ".moved.json"
_ALIASES_LIMIT = 2000
_ALIASES_LOCK = threading.RLock()


def _aliases(worlds_root: str) -> Dict[str, str]:
    data = read_json(os.path.join(worlds_root, ALIASES_NAME), {}) or {}
    moved = data.get("moved") if isinstance(data, dict) else None
    if not isinstance(moved, dict):
        return {}
    return {old: new for old, new in moved.items()
            if is_world_id(old) and is_world_id(new) and old != new}


def _record_alias(worlds_root: str, old_id: str, new_id: str) -> None:
    with _ALIASES_LOCK:
        moved = _aliases(worlds_root)
        # Every older name of this world now leads to where it is; a world
        # renamed back to an old name is no longer an alias of anything.
        moved = {old: (new_id if new == old_id else new)
                 for old, new in moved.items() if old != new_id}
        moved[old_id] = new_id
        if len(moved) > _ALIASES_LIMIT:
            moved = dict(list(moved.items())[-_ALIASES_LIMIT:])
        atomic_write_json(os.path.join(worlds_root, ALIASES_NAME),
                          {"schema_version": 1, "moved": moved})


def resolve_alias(worlds_root: str, world_id: str) -> Optional[str]:
    """Where a world that was called ``world_id`` is now, or None.

    Only for an id with no folder of its own: a real folder always wins.
    """
    with _ALIASES_LOCK:
        if not is_world_id(world_id) or os.path.lexists(os.path.join(worlds_root, world_id)):
            return None
        target = _aliases(worlds_root).get(world_id)
        if target and os.path.isdir(os.path.join(worlds_root, target)):
            return target
        return None


def _move_session(old_dir: str, new_dir: str) -> None:
    """This process's editing claim moves with the folder it claimed."""
    from . import edit_session
    old_root = str(Path(old_dir).absolute())
    with edit_session._GUARD:
        if old_root in edit_session._OWNED:
            edit_session._OWNED.discard(old_root)
            edit_session._OWNED.add(str(Path(new_dir).absolute()))


def _after_move(worlds_root: str, old_dir: str) -> None:
    from .manager import invalidate_search_index, rebuild_index, worlds_dir
    # The index is the Library's own; a move in any other root (a test's,
    # a route handed its own) has no index of the Library's to rebuild.
    if os.path.realpath(worlds_root) == os.path.realpath(worlds_dir()):
        try:
            rebuild_index()
        except OSError:
            pass
    invalidate_search_index(worlds_root)
    # A request already reading the old folder when it moved may write a
    # cache back into it (a map tile, a thumbnail). An old path that comes
    # back holding nothing but caches is not a world; remove it.
    timer = threading.Timer(5.0, _sweep_stray, args=(old_dir,))
    timer.daemon = True
    timer.start()


def _sweep_stray(old_dir: str) -> None:
    try:
        if not os.path.isdir(old_dir) or os.path.islink(old_dir):
            return
        entries = os.listdir(old_dir)
        if any(not name.startswith(".") for name in entries):
            return
        remove_tree(old_dir)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# The two moments a folder follows its name
# ---------------------------------------------------------------------------

def follow_name(worlds_root: str, world_id: str) -> Dict[str, Any]:
    """After the author renames a world: move its folder if that is safe.

    Returns ``{"world_id": <where it is now>}`` plus ``moved_from`` when it
    moved, or ``folder_kept`` -- one plain sentence -- when it did not.
    """
    world_dir = os.path.join(worlds_root, world_id)
    name = str((load_manifest(world_dir) or {}).get("name") or "")
    if not name.strip():
        return {"world_id": world_id}
    target = _free_target(worlds_root, world_id, name)
    if target == world_id:
        return {"world_id": world_id}
    try:
        return move_world(worlds_root, world_id, target)
    except MoveRefused as refused:
        return {"world_id": world_id, "folder_kept": (
            f"The folder is still called {world_id}, because {refused}.")}


def name_new_world(handle: Any, worlds_root: str, world_id: str,
                   name: str) -> Optional[Tuple[str, str]]:
    """At the end of a new world's first build, name its folder for it.

    The build ran in a folder it could name only for "world" (the namer
    runs after the simulation); before the world is saved as complete the
    folder takes the name the build gave it. Returns ``(new_id, new_dir)``,
    or None when the folder keeps its id, which never fails the build.
    """
    target = _free_target(worlds_root, world_id, name)
    if target == world_id:
        return None
    try:
        result = move_world(worlds_root, world_id, target,
                            own_job=getattr(handle, "world_id", None), rewrite_inputs=True,
                            log=handle.log)
    except MoveRefused as refused:
        handle.log(f"[library] kept the folder {world_id}: {refused}")
        return None
    new_dir = os.path.join(worlds_root, result["world_id"])
    registry = getattr(handle, "registry", None)
    if registry is not None and hasattr(registry, "world_moved"):
        registry.world_moved(handle.world_id, result["world_id"], new_dir)
    else:
        checkpoint = getattr(handle, "checkpoint", None)
        if checkpoint is not None:
            checkpoint.world_dir = new_dir
    handle.log(f"[library] saved in the folder {result['world_id']}")
    return result["world_id"], new_dir
