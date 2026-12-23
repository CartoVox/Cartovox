"""World archive, manifest, revision, and recoverable-library manager."""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Mapping
from typing import Any, Dict, List, Optional

from .manifest import (atomic_write_json, ensure_manifest,
                       load_manifest, load_world_brief, manifest_path, new_world_id, read_json,
                       read_shared_json,
                       record_revision, update_manifest)
from . import paths
from .sheet_files import is_sheet
from .ui_text import Text


def base_dir() -> str:
    return str(paths.data_root())


def worlds_dir() -> str:
    """The library root, resolved on every call.

    These were module constants captured at import. The desktop shell sets
    ``CARTOVOX_DATA_DIR`` before importing anything, so it worked — but it
    made the library's location a function of import order, and it left this
    module disagreeing with ``world.trash``, which has always resolved per
    call. Two modules deciding where worlds live by different rules is the
    kind of thing that stays invisible until the day it isn't.
    """
    return str(paths.worlds_root())


def index_path(worlds_root: Optional[str] = None) -> str:
    return os.path.join(worlds_root or worlds_dir(), "index.json")


def trash_dir() -> str:
    return os.path.join(worlds_dir(), ".trash")


def _ensure_dir(worlds_root: Optional[str] = None) -> None:
    root = worlds_root or worlds_dir()
    os.makedirs(root, exist_ok=True)
    if not os.path.exists(index_path(root)):
        atomic_write_json(index_path(root), {"schema_version": 1, "worlds": []})


def get_index(worlds_root: Optional[str] = None) -> Dict[str, Any]:
    """Read the rebuildable library cache."""
    root = worlds_root or worlds_dir()
    _ensure_dir(root)
    data = read_json(index_path(root), {"schema_version": 1, "worlds": []})
    return data if isinstance(data, dict) else {"schema_version": 1, "worlds": []}


def save_index(data: Dict[str, Any], worlds_root: Optional[str] = None) -> None:
    """Atomically save the rebuildable library cache."""
    root = worlds_root or worlds_dir()
    _ensure_dir(root)
    data = dict(data or {})
    data.setdefault("schema_version", 1)
    data.setdefault("worlds", [])
    atomic_write_json(index_path(root), data)


def create_world_identity(worlds_root: Optional[str] = None,
                          name: str = "") -> str:
    """Create an ID independent of seed/preset and verify it is unused.

    ``worlds_root`` is the library the world will be created in; a route
    that was handed a root checks against that library, not this module's
    default one. ``name`` is the world's name where it is already known (an
    import, a reseed, a kept copy), so its folder is named for it from the
    start; a world named only by its first build gets ``world-<hex>`` and
    is moved to its name when that build finishes (world/world_move.py).
    """
    root = str(worlds_root) if worlds_root else worlds_dir()
    if os.path.realpath(root) == os.path.realpath(worlds_dir()):
        _ensure_dir()
    while True:
        world_id = new_world_id(name)
        if not os.path.exists(os.path.join(root, world_id)):
            return world_id


def _placeholder_name(seed: Any) -> str:
    """The name this module invents when the world's own files cannot say.

    Kept as one function because it is also used to *recognise* the result: a
    placeholder that reached the index must never outrank the real name once
    the world's summary can supply one. `seed` is frequently None here, and
    an f-string would render that as the word "None".
    """
    return f"World {seed}".strip() if seed is not None else "World"


def _saved_seed(world_dir: str) -> Optional[int]:
    """The seed the world was actually built with, from its own saved config.

    `world_config.json` is written by every path that produces a world,
    including the command line, so this is recoverable long before a manifest
    exists. Without it a CLI-generated world sat in the library with no seed
    at all — and the seed is how a world is reproduced.
    """
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not isinstance(config, dict):
        return None
    try:
        return int(config["seed"])
    except (KeyError, TypeError, ValueError):
        return None


def saved_world_seed(world_dir: str) -> int | None:
    """The seed a saved world was built with, or None if it cannot be known.

    The manifest is authoritative, and ``world_config.json`` answers for a
    world that has not been adopted yet.  A caller that cannot establish the
    seed is expected to refuse rather than guess: re-deriving an existing
    world under a different seed is exactly the silent change of geography
    CartoVox promises not to make.
    """
    manifest = load_manifest(world_dir) or {}
    seed = manifest.get("seed")
    if seed is None:
        seed = _saved_seed(world_dir)
    try:
        return None if seed is None else int(seed)
    except (TypeError, ValueError):
        return None


_SUMMARY_FACTS_LOCK = threading.Lock()
_SUMMARY_FACTS_CACHE: Dict[str, tuple[tuple[int, int], Dict[str, Any]]] = {}


def _summary_stat(world_dir: str) -> Optional[tuple[int, int]]:
    try:
        st = os.stat(os.path.join(world_dir, "world_summary.json"))
        return (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def _summary_facts(world_dir: str, shared: bool = False, *,
                   include_summary: bool = True) -> Dict[str, Any]:
    # The world record reads the summary every opening route reads too: it
    # takes the one parsed, frozen copy they share (world/manifest.py
    # shared_document). The Library's index reads each world's once per
    # (mtime_ns, size) change so GET /api/worlds never re-parses multi-MB JSON.
    sig = _summary_stat(world_dir)
    cache_key = os.path.realpath(world_dir)
    if not include_summary and sig is not None:
        with _SUMMARY_FACTS_LOCK:
            hit = _SUMMARY_FACTS_CACHE.get(cache_key)
            if hit is not None and hit[0] == sig:
                return dict(hit[1])
    path = os.path.join(world_dir, "world_summary.json")
    summary = (read_shared_json(path, {}) if shared else read_json(path, {})) or {}
    if not isinstance(summary, dict):
        return {}
    names = summary.get("names") or {}
    lore = summary.get("lore") or {}
    planet = summary.get("planet") or {}
    landmasses = summary.get("landmasses") or []
    name = lore.get("world_name") or names.get("world")
    # A figure is given only once the build has measured it. A world whose
    # summary is not written yet (its first build is still running) used to
    # read "0 continents · 0 M km²", a solved and empty world; without the
    # figures the Library says "not solved yet".
    stats: Dict[str, Any] = {}
    if isinstance(summary.get("landmasses"), list):
        from .analysis import (CONTINENT_MIN_AREA_KM2, ISLAND_MIN_AREA_KM2,
                               LANDMASS_LIST_MIN_AREA_KM2, landmass_counts,
                               landmasses_by_area, listed_island_count)
        landmasses = [row for _, row in landmasses_by_area(landmasses)]
        continents = [item for item in landmasses
                      if item.get("area_km2", 0) >= CONTINENT_MIN_AREA_KM2]
        # The saved list runs down to 8,000 km² so small islands can be named;
        # an island is counted from 40,000 km², as on the candidate card.
        continent_count, island_count = landmass_counts(
            item.get("area_km2", 0) for item in landmasses)
        stats.update({
            "continent_count": continent_count,
            "island_count": island_count,
            # What the two counts count, so a reader can say it beside them:
            # "1 island over 40,000 km² · 13 over 8,000 km²".
            "island_min_area_km2": ISLAND_MIN_AREA_KM2,
            "listed_island_count": listed_island_count(
                item.get("area_km2", 0) for item in landmasses),
            "listed_min_area_km2": LANDMASS_LIST_MIN_AREA_KM2,
            "largest_continent_mkm2": (
                round(landmasses[0].get("area_km2", 0) / 1e6, 2)
                if landmasses else 0.0),
            "top_continents_mkm2": [
                round(item.get("area_km2", 0) / 1e6, 2)
                for item in continents[:4]
            ],
        })
    if planet:
        stats.update({
            "total_land_mkm2": round(planet.get("land_area_km2", 0) / 1e6, 2),
            "land_fraction_pct": round(planet.get("land_fraction", 0) * 100, 1),
            "polar_land_pct": round(planet.get("polar_land_fraction", 0) * 100, 1),
            "usable_land_pct": round(planet.get("usable_land_fraction", 0) * 100, 1),
            "northern_hemisphere_pct": round(
                planet.get("northern_land_fraction", 0) * 100, 1),
            "highest_peak_m": round(planet.get("highest_point_m", 0)),
            "deepest_trench_m": round(planet.get("deepest_point_m", 0)),
        })
    light = {
        "name": name,
        **({"stats": stats} if stats else {}),
    }
    if sig is not None:
        with _SUMMARY_FACTS_LOCK:
            if len(_SUMMARY_FACTS_CACHE) >= 256:
                _SUMMARY_FACTS_CACHE.clear()
            _SUMMARY_FACTS_CACHE[cache_key] = (sig, light)
    if not include_summary:
        return light
    return {**light, "summary": summary}


def _writing_saved_at(world_dir: str) -> int:
    """When a chapter of the world's books was last saved, 0 for none.

    A chapter is saved in its book's folder, not in the world's own record, so
    an evening's writing left the Library's "Last saved" where it was. The
    books' own stamps are read, not the files' dates: a copied folder has new
    dates and no new writing."""
    root = os.path.join(world_dir, "codex", "novels")
    if not os.path.isdir(root):
        return 0
    saved = 0
    for name in os.listdir(root):
        book = read_json(os.path.join(root, name, "manuscript.json"), None)
        if not isinstance(book, dict):
            continue
        for row in (book, *(book.get("chapters") or [])):
            stamp = row.get("updated_at") if isinstance(row, dict) else None
            if (isinstance(stamp, (int, float)) and not isinstance(stamp, bool)
                    and math.isfinite(stamp)):
                saved = max(saved, int(stamp))
    return saved


def _entry_from_dir(world_id: str, cached: Optional[Dict[str, Any]] = None,
                    include_summary: bool = False, *, worlds_root: Optional[str] = None,
                    read_summary: bool = True, live_job: bool = False) -> Dict[str, Any]:
    world_dir = os.path.join(worlds_root or worlds_dir(), world_id)
    cached = dict(cached or {})
    manifest = load_manifest(world_dir)
    # ``read_summary=False``: the name and figures the Library's index keeps
    # (``cached``), without parsing the summary (the world record's head).
    # When a build/rebuild job is actively writing into this world folder,
    # reuse the last cached summary facts & disk size so Library listings never
    # walk a mutating folder or re-parse half-written multi-MB summaries.
    summary_sig = _summary_stat(world_dir) if read_summary and not live_job else None
    if not read_summary:
        facts = {}
    elif live_job and isinstance(cached.get("stats"), dict):
        facts = {
            "name": cached.get("summary_name") or cached.get("name"),
            "stats": cached.get("stats"),
        }
    elif (not include_summary and summary_sig is not None
          and cached.get("summary_stat") == [summary_sig[0], summary_sig[1]]
          and isinstance(cached.get("stats"), dict)):
        facts = {
            "name": cached.get("summary_name") or cached.get("name"),
            "stats": cached.get("stats"),
        }
    else:
        facts = _summary_facts(world_dir, shared=include_summary,
                               include_summary=include_summary)

    # The seed is a fact, not a preference, so the world's own files outrank
    # the cache. A manifest wins only because migration copies the same value
    # out of world_config.json into it.
    seed = (manifest or {}).get("seed")
    if seed is None:
        seed = _saved_seed(world_dir)
    if seed is None:
        seed = cached.get("seed")

    # A legacy index may contain an author-chosen display name even though the
    # old world summary still carries its generated one. Preserve that human
    # choice until migration puts it into the manifest.
    #
    # But only a *choice*. Indexing a world whose summary is not written yet —
    # opening the library while a build is running is enough — used to cache
    # the placeholder below, and from then on the cache outranked the real name
    # forever, because a rebuild feeds itself its own previous answer. A
    # placeholder is this module's own fallback, so it never outranks facts.
    cached_name = cached.get("name")
    if cached_name and cached_name == _placeholder_name(cached.get("seed")):
        cached_name = None
    name = ((manifest or {}).get("name") or facts.get("name")
            if manifest else cached_name or facts.get("name"))
    name = name or _placeholder_name(seed)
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
        # A folder with no manifest is not a saved world: the Library does
        # not list it (rebuild_index), and nothing adopts it.
        project_status = "incomplete"
    ready = project_status == "completed" and bool(
        (manifest or {}).get("active_revision"))
    # The card's chosen book or cover map: most worlds choose none, so the
    # choice's file is looked for before the manuscript package (0.16 s to
    # import; a session's first Library list waited for it) is imported to
    # read it. Its place is world/manuscript's NOVELS_DIR and SHOWCASE_FILE.
    showcase = None
    if os.path.isfile(os.path.join(world_dir, "codex", "novels", "showcase.json")):
        from .manuscript import book_showcase
        showcase = book_showcase(world_dir)
    entry = {
        "showcase": showcase,
        "id": world_id,
        "seed": seed,
        "name": name,
        "preset": (manifest or {}).get("preset", cached.get("preset", "balanced")),
        "created_at": (manifest or {}).get("created_at", cached.get("created_at", 0)),
        "updated_at": max(int((manifest or {}).get("updated_at", cached.get("created_at", 0)) or 0),
                          _writing_saved_at(world_dir)),
        "is_favorite": (manifest or {}).get("is_favorite", cached.get("is_favorite", False)),
        "archived": bool((manifest or {}).get("archived_at")),
        "tags": list((manifest or {}).get("tags", cached.get("tags", [])) or []),
        "notes": (manifest or {}).get("notes", cached.get("notes", "")),
        "stats": facts.get("stats") or cached.get("stats", {}),
        "active_revision": (manifest or {}).get("active_revision"),
        "revision_count": len((manifest or {}).get("revisions", [])),
        "has_dossier": os.path.exists(os.path.join(world_dir, "WORLDBOOK.md")),
        "has_atlas": (os.path.isdir(os.path.join(world_dir, "plates")) or
                      os.path.exists(os.path.join(world_dir, "16_atlas_world.png"))),
        "has_codex": os.path.isdir(os.path.join(world_dir, "codex")),
        # The vault is zipped from ``codex/`` when it is asked for.
        "has_vault_zip": os.path.isdir(os.path.join(world_dir, "codex")),
        # Whether illustrated plates can be drawn later from the finished
        # world, or whether that needs one re-simulation first. Known here so
        # the answer can be given before an author commits to adopting a world,
        # rather than only when they go looking for a plate.
        "has_atlas_source": os.path.exists(
            os.path.join(world_dir, "atlas_source.json")),
        "project_status": project_status,
        "ready": ready,
    }
    # A world an older build made can be updated to this one; a copy an
    # update kept says whose previous version it is (world/version_update.py).
    from .version_update import kept_from, offer as version_offer
    from .build_stamp import read_stamp
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    entry["last_built_with"] = read_stamp(saved)
    entry["version_update"] = (version_offer(world_dir, manifest=manifest, saved=saved)
                               if manifest else None)
    entry["kept_version"] = kept_from(manifest)
    # How long its builds took on the machine that made them, newest first;
    # a world published before the record began has none.
    from .build_history import world_builds
    entry["builds"] = world_builds(manifest)
    fit_memory = (manifest or {}).get("fit_memory")
    entry["fit_memory"] = dict(fit_memory) if isinstance(fit_memory, Mapping) else None
    from .rebuild_recovery import offer as recovery_offer
    entry["rebuild_recovery"] = recovery_offer(world_dir, manifest=manifest) if manifest else None
    if project_status == "failed":
        from .jobs import explain_failed_job
        entry["last_failure"] = explain_failed_job(world_dir)
    if include_summary and facts.get("summary"):
        entry["summary"] = facts["summary"]
    if manifest:
        entry["manifest"] = manifest
        entry["brief"] = load_world_brief(world_dir)
    # A region world's card says "Region · 100 × 100 mi" and shows the
    # region, once built (world/region_worlds.py).
    # Asked only of a world that records a region (its manifest's
    # region_worlds.MANIFEST_KEY): the module and NumPy behind it held a
    # session's first Library list for 40 ms on every other world.
    region = None
    if isinstance((manifest or {}).get("region_world"), Mapping):
        from .region_worlds import library_summary
        region = library_summary(world_id, world_dir, manifest)
    entry["region_world"] = region
    # A flat world's card says "Flat world · 6,000 × 4,000 km" (world/flat_library.py).
    from .flat_library import library_card
    entry["flat_world"] = library_card(world_dir)
    if os.path.isfile(os.path.join(world_dir, "terrain_import_recipe.json")):
        config = read_shared_json(os.path.join(world_dir, "world_config.json")) or {}
        if config.get("real_earth"):
            entry["real_earth"] = config["real_earth"]
    if ready and not region and not entry["flat_world"]:
        from urllib.parse import quote
        encoded = quote(world_id, safe="")
        if os.path.isfile(os.path.join(world_dir, "01_relief.png")):
            entry["opening_picture"] = (
                f"/api/worlds/{encoded}/map-thumbnail?file=01_relief.png&opening=1")
        elif os.path.isfile(os.path.join(world_dir, ".stage-cache", "data-maps.json")):
            # Use the same small picture as the Library. Opening the map
            # must not need a full analytical sheet or even a summary parse.
            entry["opening_picture"] = f"/api/worlds/{encoded}/card-picture?size=720"
    # What its continent and region maps take on disk, and the world with
    # them; None for a world with neither (world/storage.py).
    if live_job and isinstance(cached.get("disk_use"), dict):
        entry["map_disk"] = cached.get("map_disk")
        entry["disk_use"] = cached["disk_use"]
        entry["disk_bytes"] = entry["disk_use"].get("bytes", 0)
    else:
        from .storage import library_disk_use
        # The whole world's size on disk, for the Library's size sort; the
        # index keeps it (disk_use) so a listing does not walk every world each
        # time, and never writes it into the world's own manifest.
        entry["map_disk"], entry["disk_use"] = library_disk_use(
            world_dir, cached.get("map_disk"), cached.get("disk_use"))
        entry["disk_bytes"] = entry["disk_use"]["bytes"]
    if summary_sig is not None:
        entry["summary_stat"] = [summary_sig[0], summary_sig[1]]
        if facts.get("name"):
            entry["summary_name"] = facts["name"]
    elif live_job and "summary_stat" in cached:
        entry["summary_stat"] = cached["summary_stat"]
        if cached.get("summary_name"):
            entry["summary_name"] = cached["summary_name"]
    from .library_submaps import listed as listed_submaps
    submaps = listed_submaps(world_dir)
    if submaps:
        entry["submaps"] = submaps
    return entry


def _live_job_ids() -> set[str]:
    """The worlds a running job owns, for reusing their cached facts. Only a
    shortcut, so it never waits: putting back a kept version
    (world/version_update.py put_back) rebuilds the index while it already
    holds REGISTRY.lock, a plain Lock, and waiting here hung that thread on
    itself. Busy means "none known", which is the pre-cache behaviour."""
    try:
        from .jobs import REGISTRY
        if not REGISTRY.lock.acquire(blocking=False):
            return set()
        try:
            return REGISTRY.live_world_ids()
        finally:
            REGISTRY.lock.release()
    except Exception:
        return set()


def rebuild_index(worlds_root: Optional[str] = None) -> Dict[str, Any]:
    """Rebuild the cache from the world folders that carry a manifest.

    Every world this version makes records its manifest before its first
    simulation, so a folder without one is not a saved world.
    """
    root = worlds_root or worlds_dir()
    index_data = get_index(root)
    previous_list = index_data.get("worlds", [])
    previous = {item.get("id"): item for item in previous_list if isinstance(item, dict)}
    live_ids = _live_job_ids()
    entries = []
    for name in sorted(os.listdir(root)):
        if name.startswith(".") or name == "index.json":
            continue
        path = os.path.join(root, name)
        if os.path.isdir(path) and load_manifest(path):
            entries.append(_entry_from_dir(name, previous.get(name), worlds_root=root,
                                           live_job=name in live_ids))
    data = {"schema_version": 1, "rebuilt_at": int(time.time()), "worlds": entries}
    if entries != previous_list or not os.path.isfile(os.path.join(root, "index.json")):
        save_index(data, root)
    return data


def rebuild_search_index(worlds_root: Optional[str] = None) -> Dict[str, Any]:
    """Rebuild the library-wide search index from every world's own files.

    Kept separate from `rebuild_index` because that runs on every library
    listing and this reads far more per world. Refreshed when a world is
    committed or renamed, and on demand.

    ``worlds_root`` names the library to index. A caller that read the index
    from one root must rebuild into that same root: the search route once
    read from the root its context supplied and rebuilt into this module's,
    which in a test pointed at the real library.
    """
    from .search_index import write_index
    root = str(worlds_root) if worlds_root else worlds_dir()
    if os.path.realpath(root) == os.path.realpath(worlds_dir()):
        _ensure_dir()
        library = get_index()
    else:
        library = read_json(os.path.join(root, "index.json"), {}) or {}
        if not isinstance(library, dict):
            library = {}
    names = {row.get("id"): row.get("name", "")
             for row in library.get("worlds", []) if isinstance(row, dict)}
    return write_index(root, names=names)


def invalidate_search_index(worlds_root: Optional[str] = None) -> None:
    """Discard the derived library-search cache after searchable data changes.

    Search remains lazy: the next query rebuilds one fresh index.  Removing the
    cache is both cheaper and safer than trying to update one world's records
    in place, especially for restores and imports that may replace several
    authoritative files at once.

    A route that was handed a world directory passes that library's root, so
    it discards the cache beside the world it changed rather than this
    module's default library.
    """
    from .search_index import INDEX_FILENAME
    root = str(worlds_root) if worlds_root else worlds_dir()
    try:
        os.unlink(os.path.join(root, INDEX_FILENAME))
    except FileNotFoundError:
        pass


def list_worlds() -> List[Dict[str, Any]]:
    """List real world folders; manifests/summary outrank stale cache data.

    A region world's host planet before its region is chosen is not listed:
    it is part of the region world it becomes (world/region_worlds.py)."""
    from .region_worlds import unchosen_host
    worlds = [world for world in rebuild_index().get("worlds", [])
              if not unchosen_host(world.get("manifest"))]
    return sorted(worlds, key=lambda item: (
        not item.get("is_favorite", False),
        -int(item.get("updated_at") or item.get("created_at") or 0),
    ))


def unreadable_worlds() -> List[str]:
    """The world folders whose ``world.json`` is there and cannot be read.

    They cannot be listed as worlds. The Library names them, and keeps what
    it holds for them: a world with a damaged file is not a deleted one."""
    root = worlds_dir()
    names = sorted(os.listdir(root)) if os.path.isdir(root) else []
    return [name for name in names
            if not name.startswith(".")
            and os.path.isfile(manifest_path(os.path.join(root, name)))
            and load_manifest(os.path.join(root, name)) is None]


#: Saved summary sections the world record leaves out. No client reads them
#: from the record: the routes that need them read world_summary.json. The
#: summary's copy of the lore and of the health report are sent once each,
#: at the record's top level. A Quick world's record was 12.4 MB, 4.7 MB of
#: it the lore a second time.
RECORD_OMITS_SUMMARY = frozenset({
    "lore", "simulation_health",
    "biogeographic_realms", "biome_areas", "build_timings", "city_maps_deferred",
    "climate_coupling", "coastal_deposits", "coastal_erosion", "coastal_forms",
    "continent_bounds", "delta_building", "dune_fields", "generation_intent",
    "hydrology_v2", "igneous_provinces", "impossible_layer", "lake_display",
    "latitude_bands", "mantle_plumes", "moisture_provenance", "mountain_ranges",
    "natural_region_links", "population_reference", "realm_geography",
    "realm_reach", "ridge_skeleton", "river_diagnostics", "secondary_centres",
    "standing_water", "style_render", "suitability_scale", "tectonic_provenance",
    "water_bodies",
})

#: Lore sections the record leaves out until a page needs them: the
#: markets (3.2 MB at Quick, their prices and the evidence for every good)
#: and the trade. The Compendium's trade pages and the market editor ask
#: GET /api/worlds/<id>/lore-detail for them (`deferred_lore`); the record
#: names the ones it left out in `lore_deferred`.
DEFERRED_LORE = ("markets", "trade")


def deferred_lore(world_dir: str) -> Dict[str, Any]:
    """The lore sections the world record left out, as it would have sent them."""
    from .political_maps import held_lore
    # Only read: the shared, frozen parse (read_shared_json).
    lore = held_lore(world_dir, read_shared_json(os.path.join(world_dir, "world_lore.json")))
    if not isinstance(lore, dict):
        return {}
    return {key: lore[key] for key in DEFERRED_LORE if key in lore}


_ABSENT = object()


def lore_changes(before: Any, after: Any) -> Dict[str, Any]:
    """What a lore save changed, section by section.

    A save's answer used to carry the whole lore (8 MB at Quick) back to the
    browser, though an edit changes one or two of its sections. ``set`` holds
    each top-level section that is new or differs from ``before`` and
    ``removed`` names the ones that went; the client replaces those in its
    copy of the world's lore (web/shared-helpers.js adoptWorldLore).
    """
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    return {"set": {key: value for key, value in after.items()
                    if before.get(key, _ABSENT) != value},
            "removed": [key for key in before if key not in after]}


#: The world record's parts its head leaves out (``get_world(head=True)``):
#: everything the page reads only once the map picture is shown.
RECORD_HEAD_OMITS = ("summary", "name_registry_deferred", "story_checks", "candidate_promise",
                     "brief_ledger", "resolution", "files", "dossier_markdown", "lore",
                     "lore_deferred", "simulation_health", "plates", "lore_revision",
                     "lore_overrides", "names_revision")


def get_world(world_id: str, head: bool = False, *,
              ring_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """One world as the studio opens it (GET /api/worlds/<id>).

    ``head``: what the page reads before the world's map picture is shown
    (GET /api/worlds/<id>?part=head): the Library's entry and the few facts
    the map reads, without the summary, the lore, the checks and the rest
    in RECORD_HEAD_OMITS, which the whole record carries. The whole record
    was the longest wait before the first picture (200 ms cold, 1.7 MB at
    Quick); the page asks for it once the picture is shown.

    Opening a world is the first use of its political layers: the lore this
    returns is what the province editor and the lore map start from, so a
    world whose divisions are missing is divided here, before its lore is
    read, and opens carrying them. Listing the library (`list_worlds`) reads
    only the index and each world's summary, and never divides anything.

    The record carries what the client reads when a world opens; the
    summary sections in RECORD_OMITS_SUMMARY stay on disk and the lore in
    DEFERRED_LORE is fetched when a page needs it.
    """
    world_dir = os.path.realpath(os.path.join(worlds_dir(), world_id))
    if os.path.dirname(world_dir) != os.path.realpath(worlds_dir()) or \
            not os.path.isdir(world_dir):
        return None
    cached = next((item for item in get_index().get("worlds", [])
                   if item.get("id") == world_id), None)
    from .flat_library import is_flat_world
    system_record = None
    if is_flat_world(world_dir):
        from .ring_system import load_system, public_record, ring_dir
        system = load_system(world_dir)
        if system and system.get("system_mode") == "planet_ring" and (
                ring_id or system["active_ring_id"]) == system["planet"]["id"]:
            system_record = public_record(world_dir, system, ring_id=ring_id)
            project = _entry_from_dir(world_id, cached, read_summary=False)
            world_dir = ring_dir(world_dir, system["planet"]["id"])
    if is_flat_world(world_dir):
        # A flat world (experimental) is divided as it is built
        # (world/flat_publish.py), has no globe to check a brief against,
        # and opens on its own card.
        return _flat_world_record(world_id, world_dir, cached, ring_id=ring_id)
    from .political_maps import ensure_saved
    ensure_saved(world_dir)
    if head and not system_record:
        return _world_head(world_id, world_dir, cached)
    if system_record:
        world = _entry_from_dir(os.path.basename(world_dir), worlds_root=os.path.dirname(world_dir),
                                include_summary=True)
        for key in ("id", "active_revision", "project_status", "ready", "revision_count"):
            world[key] = project[key]
        world["ring_system"] = system_record
    else:
        world = _entry_from_dir(world_id, cached, include_summary=True)
    summary = world.get("summary")
    summary_health = None
    if isinstance(summary, dict):
        summary_health = summary.get("simulation_health")
        _trim_summary(world, summary)
    from .candidate_promise import promise_report, read as read_promise, saved_checks
    from .metrics import saved_continent_checks
    count = (world.get("stats") or {}).get("continent_count")
    if count is None or "landmasses" not in (world.get("summary") or {}):
        count = None
    # The whole contract on the saved world's own land and heights, measured
    # the way the search measured its card; without the archive, only the
    # continent count the summary can answer.
    checks = saved_checks(world_dir, world.get("brief"), count)
    if checks is None:
        checks = (saved_continent_checks(world.get("brief") or {}, count)
                  if count is not None else [])
    # A world built from a chosen Import/Draw card answers that card's own
    # promises, measured on its saved ground as the card was.
    promise = read_promise(world_dir)
    from .import_candidates import saved_checks as saved_card_checks
    card_checks = saved_card_checks(world_dir, promise)
    if card_checks:
        checks = [*checks, *card_checks]
    world["story_checks"] = checks
    # What a file exported from it is called (world/world_ids.py), so a
    # download the page builds itself is named as the server names its own.
    from .world_ids import export_stem
    world["export_stem"] = export_stem(world_dir)
    # A world built from a chosen candidate says which of the card's
    # promises the saved world kept.
    world["candidate_promise"] = promise_report(promise, checks)
    # Distance tools need the radius of this exact saved planet. Keep the
    # browser contract narrow rather than sending the whole resolved recipe,
    # and cover legacy worlds whose manifest predates resolved_config.
    saved_config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    # The description is the author's design brief, not a description of
    # the map: beside it, what each clause asked for and what the build
    # measured (world/thesis_ledger.py).
    from .thesis_ledger import saved_ledger, saved_planet_profile
    try:
        world["brief_ledger"] = saved_ledger(world.get("brief"), checks,
                                             saved_config if isinstance(saved_config, dict) else None,
                                             saved_planet_profile(world_dir))
    except Exception:  # A reading that fails must not stop the world opening.
        world["brief_ledger"] = None
    try:
        radius_km = float(saved_config.get("radius_km"))
    except (TypeError, ValueError):
        radius_km = 0.0
    if radius_km > 0:
        world["planet_radius_km"] = radius_km
    # A saved Quick run is still the exact world the author chose.  Larger
    # drawings can preserve it exactly; a finer simulation must become a new
    # derivative project because downstream geography and canon can change.
    # Give the client both grids so it can explain and offer those two distinct
    # actions without pretending they are the same kind of upgrade.
    try:
        width = int(saved_config.get("width"))
        height = int(saved_config.get("height"))
    except (TypeError, ValueError):
        width = height = 0
    if width > 0 and height > 0:
        from .config import load_saved_config
        from .generation_quality import enforce_studio_quality
        saved_cfg, _migration = load_saved_config(saved_config)
        full_config, _adjustments = enforce_studio_quality(
            saved_cfg, tier="full")
        full_width = int(full_config.width)
        full_height = int(full_config.height)
        world["resolution"] = {
            "width": width,
            "height": height,
            "full_width": full_width,
            "full_height": full_height,
            "reduced": width < full_width or height < full_height,
        }
    world["has_numerical_archive"] = os.path.isfile(
        os.path.join(world_dir, "world_data.npz"))
    from .world_reproduction import enabled as preserves_world
    world["rebuild_preservation"] = {"mode": (
        "world" if preserves_world(world_dir) else
        "terrain" if saved_config.get("terrain_ground") == "as_supplied"
                     and saved_config.get("terrain_heightmap_path") else "recipe")}
    world["files"] = [filename for filename in sorted(os.listdir(world_dir))
                      if filename.endswith((".png", ".jpg", ".md", ".json", ".npz"))]
    dossier = os.path.join(world_dir, "WORLDBOOK.md")
    try:
        with open(dossier, "r", encoding="utf-8") as handle:
            world["dossier_markdown"] = handle.read()
    except OSError:
        pass
    _attach_lore(world, world_dir)
    simulation_health = read_json(
        os.path.join(world_dir, "simulation_health.json"))
    if isinstance(simulation_health, dict):
        # A saved Sketch's coarse grid reads as the tier's note rather than a
        # finding (world/health.py). The report keeps its own schema, which
        # tells the overview whether to ask for the current checks.
        from .health import draft_tier_as_note
        world["simulation_health"] = draft_tier_as_note(simulation_health)
    elif isinstance(summary_health, dict):
        world["simulation_health"] = summary_health
    plates_dir = os.path.join(world_dir, "plates")
    world["plates"] = (sorted(f for f in os.listdir(plates_dir) if is_sheet(f))
                       if os.path.isdir(plates_dir) else [])
    _attach_lore_overrides(world, world_dir)
    from .naming import names_revision
    world["names_revision"] = names_revision(world_dir)
    return world


def _world_head(world_id: str, world_dir: str,
                cached: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The world record's head (``get_world(head=True)``)."""
    world = _entry_from_dir(world_id, cached, read_summary=False)
    from .world_ids import export_stem
    world["export_stem"] = export_stem(world_dir)
    saved_config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        radius_km = float(saved_config.get("radius_km"))
    except (TypeError, ValueError, AttributeError):
        radius_km = 0.0
    if radius_km > 0:
        world["planet_radius_km"] = radius_km
    world["has_numerical_archive"] = os.path.isfile(
        os.path.join(world_dir, "world_data.npz"))
    world["record_part"] = "head"
    return world


def _trim_summary(world: Dict[str, Any], summary: Dict[str, Any]) -> None:
    """The record's summary, less what it leaves on disk."""
    world["summary"] = {key: value for key, value in summary.items()
                        if key not in RECORD_OMITS_SUMMARY}
    # The name registry's records (1 MB at Sketch) wait for the rename
    # and meaning flows and the naming pages, which read GET names
    # (web/shared-helpers.js nameRegistry); its audit stays for the
    # overview.
    registry = world["summary"].get("name_registry")
    if isinstance(registry, dict) and "records" in registry:
        world["summary"]["name_registry"] = {
            key: value for key, value in registry.items() if key != "records"}
        world["name_registry_deferred"] = True


def _attach_lore(world: Dict[str, Any], world_dir: str) -> None:
    """The world's lore as the record carries it, the deferred parts named."""
    from .political_maps import held_lore
    # The shared, frozen parse the arms, the campaign forces and the
    # divisions an open asks for next read too; the record only sends it.
    lore = held_lore(world_dir, read_shared_json(os.path.join(world_dir, "world_lore.json")))
    if isinstance(lore, dict):
        # A copy: the shared parse stays the file's, and a hidden or
        # author-added culture is applied only to what this record shows.
        shown = {key: value for key, value in lore.items() if key not in DEFERRED_LORE}
        if "cultures" in shown:
            from .culture_tree import present_cultures
            shown["cultures"] = present_cultures(world_dir, shown.get("cultures") or [])
        if isinstance(world.get("region_world"), Mapping):
            # A region world's Compendium is its region's: none of the hidden
            # planet's realms, questions or hooks from outside it.
            from .region_worlds import scoped_lore
            shown = scoped_lore(world_dir, shown)
        world["lore"] = shown
        world["lore_deferred"] = [key for key in DEFERRED_LORE if key in lore]


def _attach_lore_overrides(world: Dict[str, Any], world_dir: str) -> None:
    """The author's lore edits and their revision, as the editors read them."""
    try:
        from .lore_override import get_lore_overrides, lore_overrides_revision
        # The editors compare it with their copy's, so a rename or a colour
        # saved through its own route reaches them before their next save.
        world["lore_revision"] = lore_overrides_revision(world_dir)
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


def _flat_world_record(world_id: str, world_dir: str,
                       cached: Optional[Dict[str, Any]],
                       *, ring_id: Optional[str] = None) -> Dict[str, Any]:
    """A flat world as the studio opens it: the Library's entry, its summary,
    the flat world's card (world/flat_library.py) and the few facts every
    world's record carries."""
    from .flat_library import record
    from .ring_system import is_ring_system, public_record, ring_dir as resolve_ring_dir
    from .world_ids import export_stem
    world = _entry_from_dir(world_id, cached, include_summary=True)
    ring_sys = public_record(world_dir, ring_id=ring_id) if is_ring_system(world_dir) else None
    sheet_dir = resolve_ring_dir(world_dir, ring_id) if ring_sys is not None else world_dir
    if ring_sys is not None:
        sheet_summary = read_json(os.path.join(sheet_dir, "world_summary.json"), None)
        if isinstance(sheet_summary, dict):
            world["summary"] = sheet_summary
        world["ring_system"] = ring_sys
        from .ring_system import system_dossier_markdown
        md = system_dossier_markdown(world_dir)
        if md:
            world["dossier_markdown"] = md
    if isinstance(world.get("summary"), dict):
        _trim_summary(world, world["summary"])
    world["flat_world"] = record(
        sheet_dir,
        system_root=world_dir if ring_sys is not None else None,
        ring_id=ring_sys["active_ring_id"] if ring_sys is not None else None,
    )
    world["story_checks"] = []
    world["candidate_promise"] = None
    world["brief_ledger"] = None
    world["export_stem"] = export_stem(world_dir)
    saved_config = read_json(os.path.join(sheet_dir, "world_config.json"), {}) or {}
    try:
        world["resolution"] = {"width": int(saved_config["width"]),
                               "height": int(saved_config["height"]), "reduced": False}
    except (KeyError, TypeError, ValueError):
        pass
    world["has_numerical_archive"] = os.path.isfile(os.path.join(sheet_dir, "world_data.npz"))
    from .world_reproduction import enabled as preserves_world
    world["rebuild_preservation"] = {"mode": (
        "world" if preserves_world(sheet_dir) else
        "terrain" if saved_config.get("terrain_ground") == "as_supplied"
                     and saved_config.get("terrain_heightmap_path") else "recipe")}
    world["files"] = [filename for filename in sorted(os.listdir(sheet_dir))
                      if filename.endswith((".png", ".jpg", ".md", ".json", ".npz"))]
    world["plates"] = []
    # Its peoples' lore, as a globe's (world/flat_publish.py write_lore).
    _attach_lore(world, sheet_dir)
    _attach_lore_overrides(world, sheet_dir)
    from .naming import names_revision
    world["names_revision"] = names_revision(sheet_dir)
    return world


def register_world(world_id: str, seed: int, name: str, preset: str,
                   stats: Dict[str, Any], notes: str = "",
                   resolved_config: Any = None) -> Dict[str, Any]:
    """Register/update a manifest, then rebuild the derived index."""
    _ensure_dir()
    world_dir = os.path.join(worlds_dir(), world_id)
    manifest = ensure_manifest(
        world_dir, world_id=world_id, seed=seed, preset=preset,
        name=name or f"World {seed}", resolved_config=resolved_config,
    )
    if notes and not manifest.get("notes"):
        update_manifest(world_dir, {"notes": notes})
    rebuild_index()
    invalidate_search_index()
    # The constellations' names for the library's search, drawn once now
    # rather than at every search (world/sky_lore.py NAMES_INDEX).
    from .sky_lore import refresh_names_index
    refresh_names_index(world_dir)
    return _entry_from_dir(world_id, {"stats": stats})


def update_world(world_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    world_dir = os.path.join(worlds_dir(), world_id)
    if not os.path.isdir(world_dir):
        return None
    allowed = {key: value for key, value in updates.items()
               if key in ("name", "is_favorite", "tags", "notes")}
    if "archived" in updates:
        # The Archived shelf hides a world from the Library's main list and
        # keeps every file where it is: unlike the Trash, nothing ages out.
        allowed["archived_at"] = int(time.time()) if updates["archived"] else None
    incomplete = []
    if "name" in allowed:
        from .project_name import save_name
        allowed["name"] = save_name(world_dir, allowed["name"])
    update_manifest(world_dir, allowed)
    if "name" in allowed:
        # The Library title is the same author's choice used by lore, exports
        # and subsequent rebuilds. An unfinished world keeps the canon for its
        # first build instead of manufacturing an empty generated baseline.
        if os.path.isfile(os.path.join(world_dir, "world_lore.json")):
            from .lore_override import reapply_to_world
            try:
                reapply_to_world(world_dir, incomplete=incomplete)
            except Exception as exc:
                incomplete.append(f"The name was saved, but derived world text was not refreshed: {exc}")
        try:
            record_revision(world_dir, kind="canon_edit", label="Renamed world",
                            resolved_config=read_json(os.path.join(world_dir, "world_config.json"), {}))
        except Exception as exc:
            incomplete.append(f"The name was saved, but its revision was not recorded: {exc}")
    rebuild_index()
    invalidate_search_index()
    result = _entry_from_dir(world_id)
    if incomplete:
        result["incomplete"] = incomplete
    return result


def copy_name(name: str, worlds_root: Optional[str] = None) -> str:
    """The Library name of a duplicate: "Name (copy)", then "Name (copy 2)"."""
    root = worlds_root or worlds_dir()
    taken = set()
    try:
        for entry in os.listdir(root):
            other = load_manifest(os.path.join(root, entry)) or {}
            if other.get("name"):
                taken.add(str(other["name"]))
    except OSError:
        pass
    candidate, number = f"{name} (copy)", 2
    while candidate in taken:
        candidate, number = f"{name} (copy {number})", number + 1
    return candidate


def set_duplicate_identity(target, target_id, name, manifest, world_id, source_name):
    """Give a copied project its own Library identity before recording its revision."""
    from .version_update import KEPT_FIELD, RECORD_NAME
    from .world_collection import MARKER
    for leftover in (MARKER, RECORD_NAME):
        try:
            os.unlink(os.path.join(target, leftover))
        except FileNotFoundError:
            pass
    copied = load_manifest(target) or dict(manifest)
    now = int(time.time())
    copied.update(id=target_id, name=name, created_at=now, updated_at=now,
                  is_favorite=False, project_status="completed",
                  duplicated_from={"world_id": world_id, "name": source_name, "at": now})
    for key in ("archived_at", KEPT_FIELD, "interrupted_job", "collection_card_id",
                "collection_discovery", "example_world", "starter_world"):
        copied.pop(key, None)
    atomic_write_json(os.path.join(target, "world.json"), copied)


def duplicate_world(world_id: str, name: Optional[str] = None) -> Dict[str, Any]:
    """A full copy of a finished world under a new name and id.

    The copy holds every file the world does but its caches
    (world/version_update.copy_world_folder), its revision history with it,
    and a revision of its own saying whose copy it is. It is a world of its
    own from then on: born now, not a favourite, off the Archived shelf, not
    anyone's kept previous version, and with an ordinary collection card of
    its own rather than the original's edition. The name is the Library's:
    the planet keeps its own name in its lore until the author renames it.
    """
    from .project_name import clean_name
    from .region_worlds import unchosen_host
    from .version_update import copy_world_folder
    from .world_collection import ensure
    root = worlds_dir()
    source = os.path.join(root, world_id)
    manifest = load_manifest(source)
    if not manifest:
        raise FileNotFoundError("World not found")
    if (manifest.get("project_status") not in (None, "completed")
            or not manifest.get("active_revision") or unchosen_host(manifest)):
        raise ValueError("Only a finished world can be duplicated.")
    source_name = str(manifest.get("name") or world_id)
    name = clean_name(name) if name and str(name).strip() else copy_name(source_name, root)
    target_id = new_world_id(name)
    target = os.path.join(root, target_id)
    copy_world_folder(source, target)
    try:
        set_duplicate_identity(target, target_id, name, manifest, world_id, source_name)
        record_revision(target, kind="duplicate", label=Text("Duplicated from {name}", name=source_name),
                        resolved_config=read_json(os.path.join(target, "world_config.json"), {}))
    except BaseException:
        from .windows_safe import remove_tree
        remove_tree(target)
        raise
    try:
        ensure(target)
    except (OSError, ValueError):
        # A card is the Library's keepsake, not the world: one that cannot be
        # issued now is issued when the copy is next opened or edited.
        pass
    rebuild_index()
    invalidate_search_index()
    return _entry_from_dir(target_id)


def delete_world(world_id: str) -> bool:
    """Move a world to project-local trash instead of destroying it.

    The move now leaves a receipt so the entry can be listed, restored, and
    aged out. Deletion used to be a one-way trip into a folder nothing ever
    read again.
    """
    from .region_worlds import remove_host, unchosen_host
    from .trash import move_to_trash

    world_dir = os.path.realpath(os.path.join(worlds_dir(), world_id))
    if os.path.dirname(world_dir) != os.path.realpath(worlds_dir()):
        return False
    if not os.path.isdir(world_dir):
        rebuild_index()
        return True
    # A region world's host planet before its region is chosen is not a
    # world of its own: it is deleted, never put in the Trash.
    if unchosen_host(load_manifest(world_dir)):
        if not remove_host(world_dir):
            return False
    elif move_to_trash(world_dir, world_id) is None:
        return False
    rebuild_index()
    invalidate_search_index()
    return True
