"""World archive, manifest, revision, and recoverable-library manager."""

from __future__ import annotations

import os
import shutil
import time
from typing import Any, Dict, List, Optional

from .manifest import (AUTHORITATIVE_FILES, atomic_write_json, ensure_manifest,
                       load_manifest, new_world_id, read_json,
                       record_revision, update_manifest)
from . import paths


def base_dir() -> str:
    return str(paths.data_root())


def worlds_dir() -> str:
    """The library root, resolved on every call.

    These were module constants captured at import. The desktop shell sets
    ``ATLAS_STUDIO_DATA_DIR`` before importing anything, so it worked — but it
    made the library's location a function of import order, and it left this
    module disagreeing with ``world.trash``, which has always resolved per
    call. Two modules deciding where worlds live by different rules is the
    kind of thing that stays invisible until the day it isn't.
    """
    return str(paths.worlds_root())


def index_path() -> str:
    return os.path.join(worlds_dir(), "index.json")


def trash_dir() -> str:
    return os.path.join(worlds_dir(), ".trash")


def _ensure_dir() -> None:
    os.makedirs(worlds_dir(), exist_ok=True)
    if not os.path.exists(index_path()):
        atomic_write_json(index_path(), {"schema_version": 1, "worlds": []})


def get_index() -> Dict[str, Any]:
    """Read the rebuildable library cache."""
    _ensure_dir()
    data = read_json(index_path(), {"schema_version": 1, "worlds": []})
    return data if isinstance(data, dict) else {"schema_version": 1, "worlds": []}


def save_index(data: Dict[str, Any]) -> None:
    """Atomically save the rebuildable library cache."""
    _ensure_dir()
    data = dict(data or {})
    data.setdefault("schema_version", 1)
    data.setdefault("worlds", [])
    atomic_write_json(index_path(), data)


def create_world_identity() -> str:
    """Create an ID independent of seed/preset and verify it is unused."""
    _ensure_dir()
    while True:
        world_id = new_world_id()
        if not os.path.exists(os.path.join(worlds_dir(), world_id)):
            return world_id


def _summary_facts(world_dir: str) -> Dict[str, Any]:
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    if not isinstance(summary, dict):
        return {}
    names = summary.get("names") or {}
    lore = summary.get("lore") or {}
    planet = summary.get("planet") or {}
    landmasses = summary.get("landmasses") or []
    continents = [item for item in landmasses
                  if item.get("area_km2", 0) >= 2.0e6]
    return {
        "name": lore.get("world_name") or names.get("world"),
        "stats": {
            "continent_count": len(continents),
            "island_count": max(0, len(landmasses) - len(continents)),
            "largest_continent_mkm2": (
                round(landmasses[0].get("area_km2", 0) / 1e6, 2)
                if landmasses else 0.0),
            "top_continents_mkm2": [
                round(item.get("area_km2", 0) / 1e6, 2)
                for item in continents[:4]
            ],
            "total_land_mkm2": round(planet.get("land_area_km2", 0) / 1e6, 2),
            "land_fraction_pct": round(planet.get("land_fraction", 0) * 100, 1),
            "polar_land_pct": round(planet.get("polar_land_fraction", 0) * 100, 1),
            "usable_land_pct": round(planet.get("usable_land_fraction", 0) * 100, 1),
            "northern_hemisphere_pct": round(
                planet.get("northern_land_fraction", 0) * 100, 1),
            "highest_peak_m": round(planet.get("highest_point_m", 0)),
            "deepest_trench_m": round(planet.get("deepest_point_m", 0)),
        },
        "summary": summary,
    }


def _entry_from_dir(world_id: str, cached: Optional[Dict[str, Any]] = None,
                    include_summary: bool = False) -> Dict[str, Any]:
    world_dir = os.path.join(worlds_dir(), world_id)
    cached = dict(cached or {})
    manifest = load_manifest(world_dir)
    facts = _summary_facts(world_dir)
    # A legacy index may contain an author-chosen display name even though the
    # old world summary still carries its generated one. Preserve that human
    # choice until migration puts it into the manifest.
    name = ((manifest or {}).get("name") or facts.get("name")
            if manifest else cached.get("name") or facts.get("name"))
    name = name or f"World {cached.get('seed', '')}".strip()
    if manifest:
        project_status = manifest.get("project_status")
        if not project_status:
            project_status = ("completed" if manifest.get("active_revision")
                              else "incomplete")
        elif project_status == "completed" and not manifest.get("active_revision"):
            # A completed project is only usable after its first committed
            # revision exists.  Treat interrupted/adopted manifests without
            # one as incomplete so the Library cannot expose broken actions.
            project_status = "incomplete"
    else:
        project_status = "legacy"
    ready = project_status == "completed" and bool(
        (manifest or {}).get("active_revision"))
    entry = {
        "id": world_id,
        "seed": (manifest or {}).get("seed", cached.get("seed")),
        "name": name,
        "preset": (manifest or {}).get("preset", cached.get("preset", "balanced")),
        "created_at": (manifest or {}).get("created_at", cached.get("created_at", 0)),
        "updated_at": (manifest or {}).get("updated_at", cached.get("created_at", 0)),
        "is_favorite": (manifest or {}).get("is_favorite", cached.get("is_favorite", False)),
        "tags": list((manifest or {}).get("tags", cached.get("tags", [])) or []),
        "notes": (manifest or {}).get("notes", cached.get("notes", "")),
        "stats": facts.get("stats") or cached.get("stats", {}),
        "active_revision": (manifest or {}).get("active_revision"),
        "revision_count": len((manifest or {}).get("revisions", [])),
        "has_dossier": os.path.exists(os.path.join(world_dir, "WORLDBOOK.md")),
        "has_atlas": (os.path.isdir(os.path.join(world_dir, "plates")) or
                      os.path.exists(os.path.join(world_dir, "16_atlas_world.png"))),
        "has_codex": os.path.isdir(os.path.join(world_dir, "codex")),
        "has_vault_zip": os.path.exists(os.path.join(world_dir, "codex_vault.zip")),
        "legacy": manifest is None,
        "project_status": project_status,
        "ready": ready,
    }
    if include_summary and facts.get("summary"):
        entry["summary"] = facts["summary"]
    if manifest:
        entry["manifest"] = manifest
        entry["brief"] = manifest.get("brief")
    return entry


def rebuild_index() -> Dict[str, Any]:
    """Rebuild the cache from manifests and legacy world folders."""
    _ensure_dir()
    previous = {item.get("id"): item for item in get_index().get("worlds", [])}
    entries = []
    for name in sorted(os.listdir(worlds_dir())):
        if name.startswith(".") or name == "index.json":
            continue
        path = os.path.join(worlds_dir(), name)
        if os.path.isdir(path):
            entries.append(_entry_from_dir(name, previous.get(name)))
    data = {"schema_version": 1, "rebuilt_at": int(time.time()), "worlds": entries}
    save_index(data)
    return data


def rebuild_search_index() -> Dict[str, Any]:
    """Rebuild the library-wide search index from every world's own files.

    Kept separate from `rebuild_index` because that runs on every library
    listing and this reads far more per world. Refreshed when a world is
    committed or renamed, and on demand.
    """
    from .search_index import write_index
    _ensure_dir()
    names = {row.get("id"): row.get("name", "")
             for row in get_index().get("worlds", [])}
    return write_index(worlds_dir(), names=names)


def invalidate_search_index() -> None:
    """Discard the derived library-search cache after searchable data changes.

    Search remains lazy: the next query rebuilds one fresh index.  Removing the
    cache is both cheaper and safer than trying to update one world's records
    in place, especially for restores and imports that may replace several
    authoritative files at once.
    """
    from .search_index import INDEX_FILENAME
    try:
        os.unlink(os.path.join(worlds_dir(), INDEX_FILENAME))
    except FileNotFoundError:
        pass


def list_worlds() -> List[Dict[str, Any]]:
    """List real world folders; manifests/summary outrank stale cache data."""
    worlds = rebuild_index().get("worlds", [])
    return sorted(worlds, key=lambda item: (
        not item.get("is_favorite", False),
        -int(item.get("updated_at") or item.get("created_at") or 0),
    ))


def get_world(world_id: str) -> Optional[Dict[str, Any]]:
    world_dir = os.path.realpath(os.path.join(worlds_dir(), world_id))
    if os.path.dirname(world_dir) != os.path.realpath(worlds_dir()) or \
            not os.path.isdir(world_dir):
        return None
    cached = next((item for item in get_index().get("worlds", [])
                   if item.get("id") == world_id), None)
    world = _entry_from_dir(world_id, cached, include_summary=True)
    # Distance tools need the radius of this exact saved planet. Keep the
    # browser contract narrow rather than sending the whole resolved recipe,
    # and cover legacy worlds whose manifest predates resolved_config.
    saved_config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        radius_km = float(saved_config.get("radius_km"))
    except (TypeError, ValueError):
        radius_km = 0.0
    if radius_km > 0:
        world["planet_radius_km"] = radius_km
    world["files"] = [filename for filename in sorted(os.listdir(world_dir))
                      if filename.endswith((".png", ".jpg", ".md", ".json", ".npz"))]
    dossier = os.path.join(world_dir, "WORLDBOOK.md")
    try:
        with open(dossier, "r", encoding="utf-8") as handle:
            world["dossier_markdown"] = handle.read()
    except OSError:
        pass
    lore = read_json(os.path.join(world_dir, "world_lore.json"))
    if isinstance(lore, dict):
        world["lore"] = lore
    simulation_health = read_json(
        os.path.join(world_dir, "simulation_health.json"))
    if isinstance(simulation_health, dict):
        world["simulation_health"] = simulation_health
    plates_dir = os.path.join(world_dir, "plates")
    world["plates"] = (sorted(f for f in os.listdir(plates_dir) if f.endswith(".png"))
                       if os.path.isdir(plates_dir) else [])
    try:
        from .lore_override import get_lore_overrides
        overrides = get_lore_overrides(world_dir)
        has_edits = bool(
            overrides.get("renames") or overrides.get("realms") or
            overrides.get("cultures") or overrides.get("religions") or
            overrides.get("notes") or
            (overrides.get("timeline") or {}).get("append") or
            (overrides.get("story_hooks") or {}).get("append")
        )
        world["lore_overrides"] = overrides if has_edits else None
    except Exception:
        world["lore_overrides"] = None
    return world


def register_world(world_id: str, seed: int, name: str, preset: str,
                   stats: Dict[str, Any], notes: str = "",
                   resolved_config: Any = None,
                   brief: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Register/update a manifest, then rebuild the derived index."""
    _ensure_dir()
    world_dir = os.path.join(worlds_dir(), world_id)
    manifest = ensure_manifest(
        world_dir, world_id=world_id, seed=seed, preset=preset,
        name=name or f"World {seed}", brief=brief,
        resolved_config=resolved_config,
    )
    if notes and not manifest.get("notes"):
        update_manifest(world_dir, {"notes": notes})
    rebuild_index()
    invalidate_search_index()
    return _entry_from_dir(world_id, {"stats": stats})


def update_world(world_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    world_dir = os.path.join(worlds_dir(), world_id)
    if not os.path.isdir(world_dir):
        return None
    allowed = {key: value for key, value in updates.items()
               if key in ("name", "is_favorite", "tags", "notes", "brief")}
    update_manifest(world_dir, allowed)
    rebuild_index()
    invalidate_search_index()
    return _entry_from_dir(world_id)


def migrate_legacy_world(world_id: str) -> Optional[Dict[str, Any]]:
    """Adopt a pre-manifest world without moving or rewriting its outputs."""
    world_dir = os.path.realpath(os.path.join(worlds_dir(), world_id))
    if os.path.dirname(world_dir) != os.path.realpath(worlds_dir()) or \
            not os.path.isdir(world_dir):
        return None
    if load_manifest(world_dir):
        return _entry_from_dir(world_id)

    cached = next((item for item in get_index().get("worlds", [])
                   if item.get("id") == world_id), {})
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    facts = _summary_facts(world_dir)
    seed = config.get("seed", cached.get("seed"))
    preset = cached.get("preset", "balanced")
    name = facts.get("name") or cached.get("name") or f"World {seed}"

    # Keep a byte-for-byte copy of the small source-of-truth files before
    # adding modern metadata. Rendered images are left untouched in place.
    backup_dir = os.path.join(world_dir, ".migration-backup", str(int(time.time())))
    os.makedirs(backup_dir, exist_ok=False)
    for filename in AUTHORITATIVE_FILES:
        source = os.path.join(world_dir, filename)
        if os.path.isfile(source):
            shutil.copy2(source, os.path.join(backup_dir, filename))

    ensure_manifest(world_dir, world_id=world_id, seed=seed, preset=preset,
                    name=name, resolved_config=config or None)
    record_revision(world_dir, kind="migration", label="Imported legacy baseline",
                    resolved_config=config or None,
                    extra={"backup": os.path.relpath(backup_dir, world_dir)})
    rebuild_index()
    invalidate_search_index()
    return _entry_from_dir(world_id)


def delete_world(world_id: str) -> bool:
    """Move a world to project-local trash instead of destroying it.

    The move now leaves a receipt so the entry can be listed, restored, and
    aged out. Deletion used to be a one-way trip into a folder nothing ever
    read again.
    """
    from .trash import move_to_trash

    world_dir = os.path.realpath(os.path.join(worlds_dir(), world_id))
    if os.path.dirname(world_dir) != os.path.realpath(worlds_dir()):
        return False
    if not os.path.isdir(world_dir):
        rebuild_index()
        return True
    if move_to_trash(world_dir, world_id) is None:
        return False
    rebuild_index()
    invalidate_search_index()
    return True
