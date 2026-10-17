"""Every reference to a world kept outside its own folder, for a move.

world/world_move.py moves a world's folder when it takes the world's name.
These are the places that name it from outside, read and planned before the
folder moves so the move rewrites them all or none:

``scenes``          ``<data>/scenes/scene_*/``: a scene's link to its world
                    (``scene.json`` ``link``/``source_link``), its hotspots'
                    articles and attachments (``hotspots.json``), its table's
                    campaign world and token sources (``tabletop.json``), and
                    the world context a settlement, cave or atlas scene was
                    made from;
``drafts``          ``<worlds>/.rebuild-drafts/*/draft.json``: a rebuilt
                    draft's source world and, once saved, the copy it became;
``other worlds``    the provenance another world keeps of this one: a
                    reseed's ``lineage.json``, an upgraded copy's
                    ``resolution_upgrade.json``, a saved draft's
                    ``rebuild_origin.json``, the world an update kept a copy
                    of (``version_update.json``) and the copy's ``kept_version``
                    in its manifest, and revision notes naming a source world.

A scene's link also carries the world's creation time; only links whose time
is this world's are rewritten, so a scene linked to a different world that
happens to share the old id (a scene imported from another machine) is left
alone. Every id is matched whole, never as part of a longer id.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

#: A world's files that may name another world.
PROVENANCE_FILES = ("world.json", "lineage.json", "resolution_upgrade.json",
                    "rebuild_origin.json", "version_update.json",
                    "world_recipe.json")

#: A manifest's keys that say which world it is itself, never which world it
#: refers to.
_OWN_IDENTITY = frozenset({"id", "former_ids"})

#: The keys a scene file holds a world identity under, beside its creation time.
_LINK_KEYS = (("world_id", "world_created_at"), ("id", "created_at"))


def _relink(value: Any, old_id: str, new_id: str, created_at: Any) -> Any:
    """A scene file's links to the world, moved to its new id.

    A mapping that names the old id and also a creation time is moved only
    when the time is this world's; one without a time (a hotspot's article)
    always is.
    """
    if isinstance(value, list):
        return [_relink(item, old_id, new_id, created_at) for item in value]
    if not isinstance(value, dict):
        return value
    out = {key: _relink(item, old_id, new_id, created_at)
           for key, item in value.items()}
    for id_key, time_key in _LINK_KEYS:
        if out.get(id_key) != old_id:
            continue
        if time_key in out and created_at is not None and out[time_key] != created_at:
            continue
        if id_key == "id" and time_key not in out:
            # A bare "id" is anything's id; only a world identity has a time.
            continue
        out[id_key] = new_id
    return out


def _read(path: Path) -> Tuple[Optional[bytes], Any]:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
            return None, None
        raw = path.read_bytes()
        return raw, json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None, None


def _plan_scene_files(plan, scenes_root: Path, old_id: str, new_id: str,
                      created_at: Any) -> int:
    if not scenes_root.is_dir() or scenes_root.is_symlink():
        return 0
    scenes = 0
    for folder in sorted(scenes_root.glob("scene_*")):
        if folder.is_symlink() or not folder.is_dir():
            continue
        touched = False
        for path in sorted(folder.rglob("*.json")):
            raw, document = _read(path)
            if raw is None or old_id.encode() not in raw:
                continue
            moved = _relink(document, old_id, new_id, created_at)
            if moved != document:
                plan.add(str(path), raw, moved)
                touched = True
        scenes += touched
    return scenes


def _plan_drafts(plan, worlds_root: Path, old_id: str, new_id: str,
                 resign: List[Any]) -> int:
    root = worlds_root / ".rebuild-drafts"
    if not root.is_dir() or root.is_symlink():
        return 0
    from .rebuild_drafts import signature
    old_dir = worlds_root / old_id
    count = 0
    for folder in sorted(root.iterdir()):
        path = folder / "draft.json"
        raw, state = _read(path)
        if raw is None or not isinstance(state, dict):
            continue
        changed = dict(state)
        if changed.get("source_id") == old_id:
            changed["source_id"] = new_id
            # A draft whose source had not changed must stay fresh: the
            # move rewrites the world's manifest, which the freshness
            # signature counts, so it is signed again once the folder moved.
            version = state.get("signature_version", 1)
            for key in ("source_signature", "adopted_signature"):
                recorded = state.get(key)
                if recorded and signature(old_dir, version) == recorded:
                    resign.append((str(path), key, version))
        if changed.get("target_id") == old_id:
            changed["target_id"] = new_id
        if changed != state:
            plan.add(str(path), raw, changed)
            count += 1
    return count


def _whole(value: Any, old_id: str, new_id: str) -> Any:
    """Every string that is exactly the old id, moved."""
    if isinstance(value, dict):
        return {key: _whole(item, old_id, new_id) for key, item in value.items()}
    if isinstance(value, list):
        return [_whole(item, old_id, new_id) for item in value]
    return new_id if value == old_id else value


def _plan_other_worlds(plan, worlds_root: Path, old_id: str, new_id: str) -> int:
    count = 0
    for folder in sorted(worlds_root.iterdir()):
        if (folder.name == old_id or folder.name.startswith(".")
                or folder.is_symlink() or not folder.is_dir()):
            continue
        touched = False
        for name in PROVENANCE_FILES:
            path = folder / name
            raw, document = _read(path)
            if raw is None or old_id.encode() not in raw:
                continue
            if name == "world.json":
                # The other world's own identity is never this one's: not its
                # id, and not the ids it had before its own moves. A folder
                # can be made again under an id another world once had (a
                # fixture, a hand-named folder); moving that one must not
                # rewrite the other's history to a folder it never was.
                moved = {key: (_whole(item, old_id, new_id)
                               if key not in _OWN_IDENTITY else item)
                         for key, item in document.items()} \
                    if isinstance(document, dict) else document
            else:
                moved = _whole(document, old_id, new_id)
            if moved != document:
                plan.add(str(path), raw, moved)
                touched = True
        count += touched
    return count


def plan(worlds_root: str, old_id: str, new_id: str, created_at: Any):
    """The outside rewrites for one move, and what they are, in words."""
    from .world_move import _Plan
    out = _Plan()
    root = Path(worlds_root)
    resign: List[Any] = []
    scenes = _plan_scene_files(out, root.parent / "scenes", old_id, new_id, created_at)
    drafts = _plan_drafts(out, root, old_id, new_id, resign)
    others = _plan_other_worlds(out, root, old_id, new_id)
    if resign:
        out.after.append(lambda: _resign(root / new_id, resign))
    described = []
    for count, one, many in ((scenes, "scene linked to it", "scenes linked to it"),
                             (drafts, "rebuilt draft of it", "rebuilt drafts of it"),
                             (others, "world that records where it came from",
                              "worlds that record where they came from")):
        if count:
            described.append(f"{count} {one if count == 1 else many}")
    return out, described


def _resign(new_dir: Path, rows: List[Any]) -> None:
    from .manifest import atomic_write_json, read_json
    from .rebuild_drafts import signature
    for path, key, version in rows:
        state = read_json(path, None)
        if isinstance(state, dict):
            state[key] = signature(new_dir, version)
            atomic_write_json(path, state)
