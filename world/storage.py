"""Storage accounting, evictable derived cache, and retention policy.

CartoVox owns several kinds of bytes beside a saved world.  This module names
them so the app can show where disk goes and reclaim only what is safe:

* ``canonical`` — simulated fields, manifests, saved maps, and every sidecar
  the world's maps, inspectors, and exports read.  Never cache.
* ``authored`` — Lore edits, Campaign, Chronicle, regional projects, Compendium
  notes, tester reports, and anything else an author typed.  Never cache.
* ``atlas_plates`` — illustrated plates; expensive to redraw but rebuildable.
* ``derived_cache`` — scaled display sheets, sheets warped into another
  projection, derived style images, generated Compendium pages, job checkpoints,
  render previews and bundles packed on request.  Rebuilt automatically when
  a view asks for them; the only category the cleaner may remove.
* ``exports`` — bundles and Render Studio sheets the author asked for.  They
  may be the only copy of that export, so they are shown, never auto-removed.
* ``revisions`` — revision snapshots, world diffs, and migration backups.
* ``backups`` — the project backup archive kept beside the world.

Unknown files are counted as ``canonical`` on purpose: a file the classifier
has never seen must be treated as part of the project rather than as cache.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import hashlib
import json
import os
import re
import threading
import time
from typing import Any

from .manifest import atomic_write_json, read_json
from . import paths


STORAGE_SCHEMA_VERSION = 1
POLICY_FILENAME = "storage-policy.json"
DEFAULT_CACHE_MAX_BYTES = 2 * 1024 ** 3
DEFAULT_CACHE_MAX_AGE_DAYS = 45
MIN_CACHE_MAX_BYTES = 64 * 1024 ** 2
MAX_CACHE_MAX_BYTES = 64 * 1024 ** 3
MIN_CACHE_MAX_AGE_DAYS = 1
MAX_CACHE_MAX_AGE_DAYS = 3650
DAY_SECONDS = 86400

CATEGORY_ORDER = (
    "canonical", "authored", "atlas_plates", "derived_cache", "exports",
    "revisions", "backups",
)
CATEGORY_LABELS = {
    "canonical": "Simulation and saved maps",
    "authored": "Author content",
    "atlas_plates": "Atlas plates",
    "derived_cache": "Display cache (rebuildable)",
    "exports": "Exports and renders",
    "revisions": "Revisions and safety copies",
    "backups": "Project backups",
}
EVICTABLE_CATEGORIES = frozenset({"derived_cache"})

AUTHORED_FILES = frozenset({
    "sky_scenario.json",
    "sky_constellations.json",
    "stellar_neighbourhood.json",
    "roll_tables.json",
    "relations.json",
    "calendars.json",
    "hex_keys.json",
    "dynasties.json",
    "timeline_links.json",
    "vector_edits.json",
    "tokens.json",
    "bestiary.json",
    "world_lore.json", "lore_overrides.json", "campaigns.json",
    "chronicle.json", "regional_projects.json", "world_edits.json",
    "naming_overrides.json", "nation_brief.json", "climate_review.json",
    "custom_pois.json", "historical_maps.json", "notes.md", "world_hotspots.json",
    "lexicon.json", "history_pins.json", "historical_map.json", "calendar_eras.json",
    "map_measurements.json", "world_tour.json", "map_sketches.json", "story_canvases.json", "deposit_edits.json",
    "underworld_edits.json",
    "atlas_label_edits.json", "own_regions.json", "atlas_plate_edits.json", "sculpt_levels.json",
    # Sections edited at the working grid and baked finer (world/detail_sections.py).
    # Absent unless the author has added a section.
    "detail_sections.json",
    # A ruined or recovering home (world/home_fate.py). Absent on a living world.
    "home_fate.json",
    # The author's choices for the maps of moons and planets (world/body_maps.py).
    "body_maps.json",
    # The Empire Builder's committed runs (studio_routes/empire_sim.py).
    "empire_vaults.json",
})
# ``cities`` holds the author's city documents (world/city_document.py), one
# folder per place; they travel in the world's backup. ``render_sheets`` holds
# a closer map's art direction, painting and artwork (world/closer_sheet.py).
AUTHORED_DIRS = frozenset({"tester_reports", "writing", "map_documents", "history_states", ".sync-preserved",
                           "cities", "render_sheets", "story_canvas_images", "token_portraits"})
AUTHORED_PREFIXES = ("codex/", "history/trade/", "history_chronicle_ids_trade_")
EXPORT_FILES = frozenset({
    "realm_handbooks.zip", "vectors_bundle.zip", "scientific_data.zip",
})
EXPORT_DIRS = frozenset({"renders", "handbooks", "vectors", "exports"})
REVISION_DIRS = frozenset({"revisions", "snapshots", ".migration-backup", ".retired-generated"})
BACKUP_FILES = frozenset({"project_backup.cartovox"})
# ``.export-cache`` holds bundles packed on request from files the world
# already keeps (the Obsidian vault is zipped from ``codex/`` when asked for).
# ``.stage-cache`` holds the simulated world a story-only rebuild resumes from
# (world/stage_checkpoint.py); without it the next rebuild simulates in full.
# ``.regional-refinements`` holds a refined child map's arrays and sheets
# (world/regional_refinement.py); the child map keeps the seeded record and
# they are simulated again, identically, when missing.
# ``.detail-sections`` holds a detail section's baked arrays
# (world/detail_sections.py); the section record keeps the bounds and the
# bake is simulated again, from the saved world, when the arrays are missing.
# ``.deposits-cache`` holds the placed mineral deposits (world/deposits.py),
# placed again from the saved fields whenever it is missing or stale.
# ``.geosites-cache`` holds the measured volcanoes, caves, coastal landforms,
# springs and vents (world/geosites.py), measured again from the saved fields
# whenever it is missing or stale.
# ``.kept-answers`` holds read answers a world's open waits for (its map
# catalogue, world/kept_answers.py), built again when the files move.
# ``.render-cache`` holds map pictures already drawn (world/render_cache.py),
# so a second visit to a view does not draw it again.
# ``.body-maps-cache`` holds the maps of the world's moons and planets
# (world/body_maps.py), drawn again from the seed and the sky when missing.
# ``.tides-cache`` holds the tide solved on the saved sea floor
# (world/tide_solver.py), solved again when the floor or the sky changes.
# ``continents`` holds each continent map's record (world/continents.py),
# framed again from the saved world, byte for byte, when it is missing, and
# its generated tiles (world/continent_generation.py), built again to the same
# bytes from the saved world.
# ``.slope-detail`` holds a Slope Detail Curve rebuild's staging copy and the
# version it replaced, kept for one-click A/B (world/world_slope_detail.py);
# without it the world simply has no previous version to swap back.
CACHE_DIRS = frozenset({".atlas-jobs", "previews", ".export-cache", ".stage-cache",
                        ".regional-refinements", ".detail-sections", ".deposits-cache",
                        ".geosites-cache", ".render-cache", ".map-tiles", ".kept-answers",
                        "continents", ".body-maps-cache", ".tides-cache", ".slope-detail"})
CACHE_PREFIXES = ("codex/_generated/",)
# Region maps (world/region_maps.py): regions/<id>/region.json is the
# author's extent, and drawing.npz with its JSON the map the author drew or
# imported for it (world/region_drawing.py): no build can make that again.
# Everything else under regions/ is built from those.
REGIONS_DIR = "regions"
REGION_AUTHORED_FILES = frozenset({"region.json", "drawing.npz", "drawing.json"})
REGION_CARD_FILES = frozenset({"card.png", "card.json"})
# Worlds built before the vault was packed on request kept a second copy of
# ``codex/`` here. Nothing reads it now; it is reclaimable like any cache.
# map_frames.json: each map sheet's measured frame (world/map_frame.py), measured again when missing.
# sky_names.json: the constellations' names for the library's search (world/sky_lore.py), written again when stale.
CACHE_FILES = frozenset({"codex_vault.zip", "map_frames.json", "sky_names.json"})
# A saved sheet shown in another projection is warped once and kept under
# ``projections/<projection>/presentation-v<N>/``; older builds used a bare
# ``presentation`` folder. Both are rebuilt from the saved sheet on request.
PROJECTION_CACHE_RE = re.compile(r"^projections/[a-z0-9_-]+/presentation(-v[0-9]+)?/")
STYLE_CACHE_RE = re.compile(r"^styles/(style_[a-z0-9_]+\.png|\.style_[a-z0-9_]+\.version)$")
RENDER_PREVIEW = "renders/_preview.png"
TEMP_PREFIXES = (".tmp", ".upload-")


@dataclass(frozen=True)
class StorageEntry:
    relative: str
    category: str
    bytes: int
    modified: float
    rebuildable: bool
    content_key: str | None = None


def classify_path(relative: str) -> str:
    """Classify one world-relative path into a storage category."""

    from .upsample import is_rebuildable_scaled_cache_path

    relative = relative.replace(os.sep, "/")
    top = relative.split("/", 1)[0]
    if relative == RENDER_PREVIEW or top in CACHE_DIRS or relative in CACHE_FILES:
        return "derived_cache"
    if top == REGIONS_DIR:
        # A region's extent and its drawn map are the author's; what Generate
        # builds from them is derived and built again on request.
        parts = relative.split("/")
        if len(parts) == 3 and parts[2] in REGION_AUTHORED_FILES and not parts[1].startswith("."):
            return "authored"
        # A region world's Library card (world/region_worlds.py): kept with
        # the world, so a copy or an evicted region still shows its region.
        if len(parts) == 3 and parts[2] in REGION_CARD_FILES and not parts[1].startswith("."):
            return "canonical"
        return "derived_cache"
    if PROJECTION_CACHE_RE.match(relative):
        return "derived_cache"
    if any(relative.startswith(prefix) for prefix in CACHE_PREFIXES):
        return "derived_cache"
    if STYLE_CACHE_RE.match(relative):
        return "derived_cache"
    if is_rebuildable_scaled_cache_path(relative):
        return "derived_cache"
    if relative in BACKUP_FILES:
        return "backups"
    if top in REVISION_DIRS:
        return "revisions"
    if top == "plates":
        return "atlas_plates"
    if relative in EXPORT_FILES or top in EXPORT_DIRS or (
            top == "renders"):
        return "exports"
    if (relative in AUTHORED_FILES or top in AUTHORED_DIRS
            or any(relative.startswith(prefix) for prefix in AUTHORED_PREFIXES)):
        return "authored"
    return "canonical"


def _content_key(path: str, stat: os.stat_result) -> str:
    """A cheap content address: size and mtime, plus the sidecar fingerprint.

    The scaled-cache sidecar already records the dependency fingerprint the
    renderer used; hashing multi-megabyte PNGs on every storage read would be
    slower than rebuilding some of them.
    """
    digest = hashlib.sha256()
    digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode("ascii"))
    sidecar = path + ".cache.json"
    if os.path.isfile(sidecar):
        try:
            with open(sidecar, "rb") as handle:
                digest.update(handle.read(65536))
        except OSError:
            pass
    return digest.hexdigest()[:16]


def scan_world(world_dir: str) -> list[StorageEntry]:
    """Return every file beneath one world with its storage category."""

    entries: list[StorageEntry] = []
    root = os.path.realpath(world_dir)
    for current, directories, files in os.walk(root):
        directories[:] = sorted(
            name for name in directories
            if not name.startswith(TEMP_PREFIXES))
        for filename in sorted(files):
            if filename.startswith(TEMP_PREFIXES):
                continue
            path = os.path.join(current, filename)
            if os.path.islink(path):
                continue
            try:
                stat = os.stat(path)
            except OSError:
                continue
            relative = os.path.relpath(path, root).replace(os.sep, "/")
            category = classify_path(relative)
            rebuildable = category in EVICTABLE_CATEGORIES
            entries.append(StorageEntry(
                relative=relative, category=category,
                bytes=int(stat.st_size), modified=float(stat.st_mtime),
                rebuildable=rebuildable,
                content_key=_content_key(path, stat) if rebuildable else None))
    return entries


def _directory_size(path: str) -> tuple[int, int]:
    total = count = 0
    for current, _directories, files in os.walk(path):
        for filename in files:
            try:
                total += os.path.getsize(os.path.join(current, filename))
                count += 1
            except OSError:
                continue
    return total, count


#: The folders a world's continent and region maps keep their tiles in.
MAP_DIRS = {"continents": "continents", "regions": REGIONS_DIR}


def map_disk_use(world_dir: str) -> dict[str, int] | None:
    """What a world's continent and region maps take on disk, and the whole
    world with them (the Library card says both). None for a world with
    neither, without walking the rest of it."""
    present = {key: os.path.join(world_dir, name) for key, name in MAP_DIRS.items()
               if os.path.isdir(os.path.join(world_dir, name))}
    if not present:
        return None
    out = {key: (_directory_size(present[key])[0] if key in present else 0)
           for key in MAP_DIRS}
    if not any(out.values()):
        return None
    out["world"] = _directory_size(world_dir)[0]
    return out


def _disk_stamp(world_dir: str) -> str:
    """A cheap fingerprint of a world folder: every entry at its top and one
    level down, by name, size and modification time. The manifest itself is
    left out: it changes on every small edit and weighs next to nothing."""
    rows = []

    def _scan(path: str, prefix: str, deeper: bool) -> None:
        try:
            listing = list(os.scandir(path))
        except OSError:
            return
        for item in listing:
            if not prefix and item.name == "world.json":
                continue
            try:
                stat = item.stat(follow_symlinks=False)
            except OSError:
                continue
            rows.append(f"{prefix}{item.name}:{stat.st_size}:{stat.st_mtime_ns}")
            if deeper and item.is_dir(follow_symlinks=False):
                _scan(item.path, f"{prefix}{item.name}/", False)

    _scan(world_dir, "", True)
    return hashlib.sha1("\n".join(sorted(rows)).encode("utf-8")).hexdigest()[:16]


def library_disk_use(world_dir: str, cached_map: dict[str, Any] | None = None,
                     cached_use: dict[str, Any] | None = None
                     ) -> tuple[dict[str, int] | None, dict[str, Any]]:
    """:func:`map_disk_use` and :func:`world_disk_use` for one Library
    listing, as ``(map_disk, disk_use)``, reusing the index's last records.

    A world with continent or region maps (and every world keeps its
    continents' outlines in ``continents/``) was walked whole on each
    listing to total the world beside them: some 1,500 files a Sketch world,
    and every world on the shelf, each time the Library was shown. The map
    folders are still walked, so a built or removed map is seen at once; the
    whole world is walked again only when they or the folder's fingerprint
    (:func:`_disk_stamp`) changed, as :func:`world_disk_use` already decides
    for a world without maps."""
    maps = {key: (_directory_size(os.path.join(world_dir, name))[0]
                  if os.path.isdir(os.path.join(world_dir, name)) else 0)
            for key, name in MAP_DIRS.items()}
    has_maps = any(maps.values())
    stamp = _disk_stamp(world_dir)
    same = (isinstance(cached_use, dict) and cached_use.get("stamp") == stamp
            and isinstance(cached_use.get("bytes"), int)
            and (not has_maps or (isinstance(cached_map, dict) and all(
                cached_map.get(key) == maps[key] for key in MAP_DIRS))))
    total = cached_use["bytes"] if same else _directory_size(world_dir)[0]
    map_disk = {**maps, "world": int(total)} if has_maps else None
    return map_disk, {"bytes": int(total), "stamp": stamp}


def world_disk_use(world_dir: str, cached: dict[str, Any] | None = None,
                   *, measured: int | None = None) -> dict[str, Any]:
    """What the whole world takes on disk, for the Library's size sort, as
    ``{"bytes", "stamp"}``.

    Walking every world on each Library listing is too slow for a big
    shelf, so the Library's index keeps this record beside a fingerprint of
    the folder's top two levels, and ``cached`` (the index's last record) is
    reused until that changes. ``measured`` is a total someone just walked
    (map_disk_use's), taken as is. Nothing is written into the world: a
    listing must leave every world's files as they were."""
    stamp = _disk_stamp(world_dir)
    if measured is None and isinstance(cached, dict) and cached.get("stamp") == stamp \
            and isinstance(cached.get("bytes"), int):
        return {"bytes": cached["bytes"], "stamp": stamp}
    total = measured if measured is not None else _directory_size(world_dir)[0]
    return {"bytes": int(total), "stamp": stamp}


def world_breakdown(world_dir: str, world_id: str | None = None,
                    *, entries: Iterable[StorageEntry] | None = None) -> dict[str, Any]:
    """Category totals for one world without listing its content."""

    rows = list(entries) if entries is not None else scan_world(world_dir)
    categories = {key: {"bytes": 0, "files": 0} for key in CATEGORY_ORDER}
    for entry in rows:
        bucket = categories[entry.category]
        bucket["bytes"] += entry.bytes
        bucket["files"] += 1
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    return {
        "world_id": world_id or os.path.basename(world_dir),
        "name": manifest.get("name") or os.path.basename(world_dir),
        "total_bytes": sum(entry.bytes for entry in rows),
        "file_count": len(rows),
        "categories": categories,
        "evictable_bytes": sum(
            entry.bytes for entry in rows if entry.rebuildable),
    }


def _library_worlds(worlds_root: str) -> list[tuple[str, str]]:
    """The Library's worlds: every world folder but a region world's host
    planet before its region is chosen (world/region_worlds.py)."""
    from .manifest import load_manifest
    from .region_worlds import unchosen_host
    root = os.path.realpath(worlds_root)
    try:
        children = sorted(os.scandir(root), key=lambda child: child.name)
    except OSError:
        return []
    return [
        (child.name, child.path) for child in children
        if child.is_dir(follow_symlinks=False) and not child.name.startswith(".")
        and not unchosen_host(load_manifest(child.path))
    ]


def storage_report(worlds_root: str | None = None,
                   data_root: str | None = None) -> dict[str, Any]:
    """The whole-library breakdown the App settings storage panel shows."""

    from .generation_preflight import disk_space

    worlds_root = str(worlds_root or paths.worlds_root())
    data_root = str(data_root or paths.data_root())
    worlds = []
    totals = {key: {"bytes": 0, "files": 0} for key in CATEGORY_ORDER}
    for world_id, world_dir in _library_worlds(worlds_root):
        breakdown = world_breakdown(world_dir, world_id)
        worlds.append(breakdown)
        for key, bucket in breakdown["categories"].items():
            totals[key]["bytes"] += bucket["bytes"]
            totals[key]["files"] += bucket["files"]
    worlds.sort(key=lambda row: -row["total_bytes"])

    owned = {}
    for key, path in (
            ("world_collection", os.path.join(data_root, "world-collection")),
            ("trash", os.path.join(worlds_root, ".trash")),
            ("geologic_histories", os.path.join(worlds_root, ".geologic-history")),
            ("logs", os.path.join(data_root, "logs")),
            ("update_downloads", os.path.join(data_root, "updates", "downloads")),
            ("support_bundles", os.path.join(data_root, "support")),
            ("matplotlib_cache", os.path.join(data_root, "cache"))):
        size, count = _directory_size(path) if os.path.isdir(path) else (0, 0)
        owned[key] = {"bytes": size, "files": count, "path_exists": os.path.isdir(path)}

    policy = read_policy(data_root)
    evictable = totals["derived_cache"]["bytes"]
    return {
        "schema_version": STORAGE_SCHEMA_VERSION,
        "generated_at": int(time.time()),
        "category_labels": dict(CATEGORY_LABELS),
        "category_order": list(CATEGORY_ORDER),
        "evictable_categories": sorted(EVICTABLE_CATEGORIES),
        "worlds": worlds,
        "totals": totals,
        "library_bytes": sum(row["total_bytes"] for row in worlds),
        "owned": owned,
        "disk": disk_space(worlds_root),
        "policy": policy,
        "cache": {
            "bytes": evictable,
            "over_budget_bytes": max(0, evictable - int(policy["cache_max_bytes"])),
            "note": ("Display cache is rebuilt automatically the next time a "
                     "view asks for it. Removing it never changes a world."),
        },
        "guarantees": [
            "Simulated fields, saved maps, and author content are never "
            "classified as cache.",
            "Exports, renders, backups, and revisions are shown but only "
            "removed when you choose them explicitly.",
            "Cleanup previews every file before anything is deleted.",
        ],
    }


# ---------------------------------------------------------------------------
# Retention policy
# ---------------------------------------------------------------------------

def policy_path(data_root: str | None = None) -> str:
    return os.path.join(str(data_root or paths.data_root()), POLICY_FILENAME)


def _clamp(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def normalise_policy(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    return {
        "schema_version": STORAGE_SCHEMA_VERSION,
        "cache_max_bytes": _clamp(
            raw.get("cache_max_bytes"), MIN_CACHE_MAX_BYTES,
            MAX_CACHE_MAX_BYTES, DEFAULT_CACHE_MAX_BYTES),
        "cache_max_age_days": _clamp(
            raw.get("cache_max_age_days"), MIN_CACHE_MAX_AGE_DAYS,
            MAX_CACHE_MAX_AGE_DAYS, DEFAULT_CACHE_MAX_AGE_DAYS),
        "auto_evict": bool(raw.get("auto_evict", True)),
        "backups_include_cache": bool(raw.get("backups_include_cache", False)),
    }


def read_policy(data_root: str | None = None) -> dict[str, Any]:
    payload = read_json(policy_path(data_root), None)
    return normalise_policy(payload if isinstance(payload, dict) else None)


def write_policy(updates: Mapping[str, Any],
                 data_root: str | None = None) -> dict[str, Any]:
    current = read_policy(data_root)
    merged = dict(current)
    for key in ("cache_max_bytes", "cache_max_age_days", "auto_evict",
                "backups_include_cache"):
        if key in updates:
            merged[key] = updates[key]
    policy = normalise_policy(merged)
    atomic_write_json(policy_path(data_root), policy)
    return policy


# ---------------------------------------------------------------------------
# Cleanup: preview first, then remove only what the preview listed
# ---------------------------------------------------------------------------

def _candidates(worlds_root: str, *, world_ids: Iterable[str] | None,
                categories: Iterable[str]) -> list[dict[str, Any]]:
    wanted = {str(category) for category in categories}
    unsafe = wanted - set(CATEGORY_ORDER)
    if unsafe:
        raise ValueError(f"Unknown storage category: {', '.join(sorted(unsafe))}")
    protected = wanted & {"canonical", "authored"}
    if protected:
        raise ValueError(
            "Simulation fields and author content can never be removed by "
            "storage cleanup")
    selected = set(world_ids) if world_ids is not None else None
    rows = []
    for world_id, world_dir in _library_worlds(worlds_root):
        if selected is not None and world_id not in selected:
            continue
        for entry in scan_world(world_dir):
            if entry.category not in wanted:
                continue
            rows.append({
                "world_id": world_id,
                "path": entry.relative,
                "category": entry.category,
                "bytes": entry.bytes,
                "modified": entry.modified,
                "rebuildable": entry.rebuildable,
                "content_key": entry.content_key,
            })
    return rows


def _recoverability(category: str) -> str:
    if category == "derived_cache":
        return "rebuilt automatically the next time the view is opened"
    if category == "atlas_plates":
        return "redrawn from the saved world with Create publication atlas"
    if category == "exports":
        return "regenerated from the saved world by exporting again"
    if category == "backups":
        return "regenerated by exporting a new project backup"
    if category == "revisions":
        return "not recoverable; earlier revisions could no longer be restored"
    return "not recoverable"


def plan_cleanup(worlds_root: str | None = None, *,
                 world_ids: Iterable[str] | None = None,
                 categories: Iterable[str] = ("derived_cache",),
                 older_than_days: int | None = None,
                 max_entries: int = 5000) -> dict[str, Any]:
    """List exactly what a cleanup would remove and how each item recovers."""

    worlds_root = str(worlds_root or paths.worlds_root())
    categories = tuple(categories) or ("derived_cache",)
    rows = _candidates(worlds_root, world_ids=world_ids, categories=categories)
    if older_than_days is not None:
        cutoff = time.time() - max(0, int(older_than_days)) * DAY_SECONDS
        rows = [row for row in rows if row["modified"] <= cutoff]
    rows.sort(key=lambda row: (row["world_id"], row["path"]))
    truncated = len(rows) > max_entries
    listed = rows[:max_entries]
    by_world: dict[str, dict[str, Any]] = {}
    for row in rows:
        bucket = by_world.setdefault(row["world_id"], {"bytes": 0, "files": 0})
        bucket["bytes"] += row["bytes"]
        bucket["files"] += 1
    token = hashlib.sha256(json.dumps(
        [(row["world_id"], row["path"], row["bytes"]) for row in rows],
        sort_keys=True).encode("utf-8")).hexdigest()[:24]
    return {
        "schema_version": STORAGE_SCHEMA_VERSION,
        "categories": list(categories),
        "world_ids": sorted(by_world),
        "older_than_days": older_than_days,
        "entries": listed,
        "truncated": truncated,
        "entry_count": len(rows),
        "total_bytes": sum(row["bytes"] for row in rows),
        "by_world": by_world,
        "recoverability": {category: _recoverability(category)
                           for category in categories},
        "never_removed": ["canonical", "authored"],
        "plan_token": token,
    }


def apply_cleanup(plan: Mapping[str, Any],
                  worlds_root: str | None = None) -> dict[str, Any]:
    """Remove the files a previewed plan listed, and nothing else.

    The plan token is recomputed from disk so a preview that has gone stale
    (a world re-simulated, a cache rebuilt) is refused instead of deleting
    files the author never saw.
    """

    worlds_root = str(worlds_root or paths.worlds_root())
    current = plan_cleanup(
        worlds_root, world_ids=plan.get("world_ids"),
        categories=tuple(plan.get("categories") or ("derived_cache",)),
        older_than_days=plan.get("older_than_days"),
        max_entries=10 ** 9)
    if current["plan_token"] != plan.get("plan_token"):
        raise ValueError(
            "The storage preview is out of date. Preview the cleanup again "
            "before removing anything.")
    root = os.path.realpath(worlds_root)
    removed_bytes = removed = failed = 0
    failures = []
    touched_dirs = set()
    for row in current["entries"]:
        if row["category"] in ("canonical", "authored"):
            continue
        world_dir = os.path.realpath(os.path.join(root, row["world_id"]))
        target = os.path.realpath(os.path.join(world_dir, row["path"]))
        if os.path.dirname(world_dir) != root or not target.startswith(
                world_dir + os.sep):
            failed += 1
            failures.append(row["path"])
            continue
        try:
            os.unlink(target)
            removed += 1
            removed_bytes += int(row["bytes"])
            touched_dirs.add(os.path.dirname(target))
        except FileNotFoundError:
            continue
        except OSError:
            failed += 1
            failures.append(row["path"])
    for directory in sorted(touched_dirs, key=len, reverse=True):
        try:
            if not os.listdir(directory):
                os.rmdir(directory)
        except OSError:
            pass
    return {
        "removed_files": removed,
        "removed_bytes": removed_bytes,
        "failed_files": failed,
        "failures": failures[:50],
        "categories": current["categories"],
        "recoverability": current["recoverability"],
    }


def _saved_map_input(relative: str) -> bool:
    """Expensive map builds survive automatic Library retention.

    Readers can redraw presentation tiles. Their source arrays and build
    records must remain together, including the input stamps needed to
    recognise the same saved terrain in a new process. Explicit cleanup
    and the portable backup's include-cache choice have their own policy.
    """
    parts = relative.split("/")
    if len(parts) < 3:
        return False
    if parts[0] == "continents" and parts[1].isdigit():
        return parts[2:] == ["continent.json"] or (
            parts[2] == "standard" and relative.endswith(".npz"))
    if (parts[0] == "regions" and not parts[1].startswith(".")
            and parts[2] in ("standard", "high", "ultra") and len(parts) >= 4):
        return (parts[3:] in (["build.json"], ["peoples.json"], ["peoples-inputs.npz"])
                or (parts[3].startswith("step-") and relative.endswith(".npz")))
    return False


def enforce_retention(worlds_root: str | None = None,
                      data_root: str | None = None, *,
                      now: float | None = None) -> dict[str, Any]:
    """Bound derived cache by age and total size according to the policy.

    Only ``derived_cache`` entries are ever touched.  Age eviction removes
    entries older than the policy allows; size eviction then removes the
    least-recently-modified entries until the library cache fits the budget.
    """

    worlds_root = str(worlds_root or paths.worlds_root())
    policy = read_policy(data_root)
    if not policy["auto_evict"]:
        return {"applied": False, "reason": "automatic eviction is off",
                "policy": policy, "removed_files": 0, "removed_bytes": 0}
    now = time.time() if now is None else now
    rows = _candidates(worlds_root, world_ids=None,
                       categories=("derived_cache",))
    rows = [row for row in rows if not _saved_map_input(row["path"])]
    cutoff = now - policy["cache_max_age_days"] * DAY_SECONDS
    doomed = [row for row in rows if row["modified"] <= cutoff]
    survivors = sorted((row for row in rows if row["modified"] > cutoff),
                       key=lambda row: row["modified"])
    total = sum(row["bytes"] for row in survivors)
    budget = int(policy["cache_max_bytes"])
    while survivors and total > budget:
        row = survivors.pop(0)
        doomed.append(row)
        total -= row["bytes"]
    root = os.path.realpath(worlds_root)
    removed = removed_bytes = 0
    for row in doomed:
        target = os.path.realpath(os.path.join(root, row["world_id"], row["path"]))
        if not target.startswith(root + os.sep):
            continue
        try:
            os.unlink(target)
        except OSError:
            continue
        removed += 1
        removed_bytes += int(row["bytes"])
    return {"applied": True, "policy": policy, "removed_files": removed,
            "removed_bytes": removed_bytes,
            "remaining_cache_bytes": total}


_LAST_RETENTION_RUN = 0.0
RETENTION_INTERVAL_SECONDS = 3600.0


def maybe_enforce_retention(worlds_root: str | None = None,
                            data_root: str | None = None, *,
                            now: float | None = None,
                            background: bool = False) -> dict[str, Any] | None:
    """Run retention at most once an hour per process, never in a request
    that cannot afford it twice.

    ``background`` runs it on its own thread, once the server has had a
    quiet second (at most half a minute on), and returns at once. The
    Library's listing asks so: retention classifies every file of every
    world (0.7 s for thirteen Sketch and Quick worlds, far longer for a
    shelf of Full worlds with continent maps), and the session's first
    listing, which the Library paints from, waited for all of it."""

    global _LAST_RETENTION_RUN
    now = time.time() if now is None else now
    if now - _LAST_RETENTION_RUN < RETENTION_INTERVAL_SECONDS:
        return None
    _LAST_RETENTION_RUN = now
    if background:
        threading.Thread(target=_retain, args=(worlds_root, data_root, now, True),
                         name="cartovox-retention", daemon=True).start()
        return None
    return _retain(worlds_root, data_root, now)


#: How long the server is quiet before background retention starts, and the
#: longest it waits for that.
RETENTION_QUIET_SECONDS = 1.0
RETENTION_QUIET_LIMIT_SECONDS = 30.0


def _retain(worlds_root: str | None, data_root: str | None,
            now: float, after_quiet: bool = False) -> dict[str, Any] | None:
    if after_quiet:
        from . import server_activity
        server_activity.wait_for_quiet(RETENTION_QUIET_SECONDS, RETENTION_QUIET_LIMIT_SECONDS)
    try:
        return enforce_retention(worlds_root, data_root, now=now)
    except OSError:
        return None


def backup_excludes(relative: str, *, include_cache: bool = False) -> bool:
    """Whether a world file stays out of a portable project backup."""

    if relative in {'.cartovox-edit-session.json', '.cartovox-documents.lock'}:
        return True
    # A city moved to the Trash is recoverable on this computer; a backup
    # carries the cities the world keeps.
    if relative.startswith('cities/.trash/'):
        return True
    if include_cache:
        return False
    return classify_path(relative) == "derived_cache"
