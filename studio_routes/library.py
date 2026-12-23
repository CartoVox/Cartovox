"""Declarative Library reads, world detail, and recoverable deletion."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import dataclasses
from dataclasses import dataclass
import os
import re
import threading
from typing import Any, Literal

from studio_routes.parsers import (
    BinaryResponse, JsonResponse, RouteResponse, query_flag, query_value)
from studio_routes.request import resolve_world_directory
from studio_routes.animation_exports import get_animation
from world.manifest import load_manifest, read_json
from world.manager import saved_world_seed
from world.ui_text import Text, error_body


Query = Mapping[str, Sequence[str]]
Context = Mapping[str, Callable[..., Any]]
RouteAdapter = Callable[
    [str | None, str | None, Query, Mapping[str, str], Context], RouteResponse]


@dataclass(frozen=True)
class LibraryRoute:
    """One read/delete route owned by the saved-project Library."""

    method: Literal["GET", "DELETE"]
    pattern: str
    expression: re.Pattern[str]
    adapter: RouteAdapter
    requires_world: bool = False


def _exact(method: Literal["GET", "DELETE"], path: str,
           adapter: RouteAdapter) -> LibraryRoute:
    return LibraryRoute(method, path, re.compile(f"^{re.escape(path)}$"), adapter)


def _world_route(method: Literal["GET", "DELETE"], pattern: str, suffix: str,
                 adapter: RouteAdapter, *,
                 requires_world: bool = True) -> LibraryRoute:
    return LibraryRoute(
        method, pattern,
        re.compile(rf"^/api/worlds/(?P<world_id>[^/]+){suffix}$"),
        adapter, requires_world,
    )


def _context(context: Context, name: str) -> Callable[..., Any]:
    callback = context.get(name)
    if callback is None:
        raise RuntimeError(f"Library route lacks context {name}")
    return callback


def get_search(_world_id: str | None, _world_dir: str | None, query: Query,
               _params: Mapping[str, str], context: Context) -> JsonResponse:
    from world.manager import rebuild_search_index
    from world.search_index import load_index, search

    # A malformed request is refused before any work: rebuilding the index
    # reads every world in the library.
    try:
        limit = int(query_value(query, "limit", "40"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "limit must be a number"}, 400)
    worlds_root = str(_context(context, "worlds_root")())
    index = load_index(worlds_root)
    if not index or query_flag(query, "refresh"):
        index = rebuild_search_index(worlds_root)
    kinds = [kind for kind in (query.get("kind") or []) if kind]
    return JsonResponse(search(
        index, query_value(query, "q", "") or "", limit=limit,
        world_id=query_value(query, "world_id", "") or "",
        kinds=kinds or None))


def get_build_record(world_id: str | None, world_dir: str | None,
                     _query: Query, _params: Mapping[str, str],
                     _context_map: Context) -> JsonResponse:
    assert world_id is not None and world_dir is not None
    from world.config import load_saved_config
    from world.presets import get_preset_config
    from world.setting_help import provenance
    from world.build_history import world_builds
    from world.import_workshop import terrain_provenance

    manifest = load_manifest(world_dir) or {}
    saved_raw = read_json(
        os.path.join(world_dir, "world_config.json"), {}) or {}
    if not saved_raw:
        return JsonResponse({
            "world_id": world_id,
            "recorded": False,
            "note": (
                "This world has no saved configuration, so what it was built "
                "with cannot be recovered."),
        })
    saved_cfg, migration = load_saved_config(saved_raw)
    preset_key = str(manifest.get("preset") or "balanced")
    preset_cfg = get_preset_config(preset_key)

    shape_fields = {
        "width", "height", "moisture_iterations", "current_iterations",
    }
    skipped = 0
    changed, from_preset = [], []
    for field in dataclasses.fields(saved_cfg):
        name = field.name
        if name == "out_dir" or name.endswith("_path"):
            skipped += 1
            continue
        preset_value = getattr(preset_cfg, name, None)
        author_value = getattr(saved_cfg, name, None)
        record = provenance(name, preset_value, author_value)
        if name in shape_fields:
            continue
        entry = {
            "field": name,
            "value": record.get("value", record["preset"]),
            "default": record["default"],
            "preset": record["preset"],
        }
        if record["changed"]:
            changed.append(entry)
        elif record["from_preset"]:
            from_preset.append(entry)

    width = getattr(saved_cfg, "width", None)
    full_width = getattr(preset_cfg, "width", None)
    resolution = {
        "width": width,
        "height": getattr(saved_cfg, "height", None),
        "full_width": full_width,
        "full_height": getattr(preset_cfg, "height", None),
        "reduced": bool(width and full_width and width < full_width),
    }
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    build_timings = summary.get("build_timings")
    real_earth_names = (summary.get("names") or {}).get("real_earth_names")
    atlas_dir = os.path.join(world_dir, "atlas")
    plate_files = []
    if os.path.isdir(atlas_dir):
        plate_files = [
            name for name in os.listdir(atlas_dir)
            if name.lower().endswith(".png")
        ]
    lineage = read_json(os.path.join(world_dir, "lineage.json"), None)
    import_report = read_json(
        os.path.join(world_dir, "terrain_import_recipe.json"), None)
    # The history a world was promoted from, so the World tab can open it
    # again and the time strip can scrub the right plates over this map
    # rather than whichever history was run most recently.
    history_id = next((
        str(revision.get("metadata", {}).get("geologic_history_id"))
        for revision in (manifest.get("revisions") or [])
        if isinstance(revision, dict)
        and isinstance(revision.get("metadata"), dict)
        and revision["metadata"].get("geologic_history_id")), None)
    foundation = read_json(
        os.path.join(world_dir, "geologic_foundation.json"), None)
    from world.real_earth import observed_sources
    foundation_age = (foundation.get("selected_age_myr")
                      if isinstance(foundation, dict) else None)
    interview = (import_report.get("interview")
                 if isinstance(import_report, dict) else None)
    from world.author_seasons import record as author_seasons_record
    author_climate = author_seasons_record(saved_raw)
    return JsonResponse({
        "world_id": world_id,
        "recorded": True,
        "seed": saved_world_seed(world_dir),
        "story_seed": saved_raw.get("story_seed", -1),
        "lineage": lineage if isinstance(lineage, dict) else None,
        "interview": interview if isinstance(interview, dict) else None,
        "preset": preset_key,
        "changed": changed,
        "from_preset": from_preset,
        "resolution": resolution,
        "field_count": len(dataclasses.fields(saved_cfg)) - skipped,
        "migration": migration,
        # What the imported terrain was: a coastline mask with generated
        # relief, or elevations from the file, and its guide layers.
        **({"real_earth": saved_raw["real_earth"]} if saved_raw.get("real_earth") else {}),
        **({"earth_sources": observed_sources()} if saved_raw.get("real_earth") == "observed" else {}),
        **({"author_seasons": author_climate} if author_climate else {}),
        **({"real_earth_names": real_earth_names} if real_earth_names else {}),
        "terrain_source": (terrain_provenance(import_report)
                           if saved_raw.get("terrain_heightmap_path") else None),
        "sources": {
            "terrain_import": bool(saved_raw.get("terrain_heightmap_path")),
            "tectonic_intent": bool(saved_raw.get("tectonic_intent_path")),
            "geologic_foundation": bool(
                saved_raw.get("geologic_foundation_path")),
        },
        "geologic_history_id": history_id,
        "geologic_foundation_age_myr": (
            float(foundation_age)
            if isinstance(foundation_age, (int, float)) else None),
        "atlas": {
            "plate_count": len(plate_files),
            "source_available": os.path.isfile(
                os.path.join(world_dir, "atlas_source.json")),
        },
        # Measured on this machine when the world was built; older worlds
        # have no record and say so rather than estimating.
        "build": build_timings if isinstance(build_timings, dict) else None,
        # Every recorded build's wall time, newest first (world.json).
        "builds": world_builds(manifest),
        # The grid and peak a fit-to-my-memory build chose (world.json).
        "fit_memory": (manifest.get("fit_memory")
                       if isinstance(manifest.get("fit_memory"), Mapping) else None),
    })


def get_worlds(_world_id: str | None, _world_dir: str | None, _query: Query,
               _params: Mapping[str, str], context: Context) -> JsonResponse:
    from world.manager import list_worlds, unreadable_worlds
    from world.storage import maybe_enforce_retention
    _context(context, "reconcile")()
    # Bounded display cache: the retention preference is applied at most
    # once an hour, on the listing every Library visit already makes, beside
    # it rather than before it (world/storage.py maybe_enforce_retention).
    from world.manager import worlds_dir
    root = str(context.get("worlds_root", worlds_dir)())
    maybe_enforce_retention(root, os.path.dirname(root), background=True)
    # Where the worlds are on disk, so the Library can show a world's folder
    # (each world's folder is its id inside this one).
    from world.manager import worlds_dir
    root = worlds_dir()
    worlds = list_worlds()
    if query_flag(_query, "terrain_globes"):
        rows = []
        for world in worlds:
            if not world.get("ready") or world.get("flat_world") or world.get("region_world"):
                continue
            folder = os.path.join(root, world["id"])
            config = read_json(os.path.join(folder, "world_config.json"), {}) or {}
            if config.get("world_shape", "globe") == "globe" and os.path.isfile(os.path.join(folder, "world_data.npz")):
                rows.append({"id": world["id"], "name": world.get("name") or world["id"]})
        return JsonResponse({"worlds": rows})
    return JsonResponse({"worlds": [_with_cover(_listed(world), root) for world in worlds],
                         "unreadable": unreadable_worlds(),
                         "folder": os.path.realpath(root),
                         "separator": os.sep})


#: What the Library's list keeps of a world's resolved config: its grid and
#: its shape and size, which the cards and the opening's "large world" note
#: read. The whole config (13 KB a world) comes with the world record
#: (GET /api/worlds/<id>) when the world is opened.
LISTED_CONFIG_KEYS = ("width", "height", "radius_km", "world_shape",
                      "flat_width_km", "flat_height_km", "ring_radius_km")


def _listed(world: dict) -> dict:
    """A world as the Library list sends it: everything a card, the shelf's
    search and filters, Continue and the title screen read, without the
    parts only an opened world or a confirmation needs. A listed world was
    21 KB, 150 worlds 2.8 MB, parsed at every launch (1.3.1). The update's
    list of generator changes comes with its plan (POST .../version-update
    with ``preview``)."""
    slim = dict(world)
    manifest = slim.get("manifest")
    if isinstance(manifest, Mapping) and isinstance(manifest.get("resolved_config"), Mapping):
        config = manifest["resolved_config"]
        slim["manifest"] = {**manifest, "resolved_config": {
            key: config[key] for key in LISTED_CONFIG_KEYS if key in config}}
    update = slim.get("version_update")
    if isinstance(update, Mapping) and "changes" in update:
        slim["version_update"] = {key: value for key, value in update.items() if key != "changes"}
    return slim


def _with_cover(world: dict, root: str) -> dict:
    """The listed world with ``card``: the version its one Library picture
    (world/card_picture.py) is asked for under, so a rebuilt world's is
    fetched again, and whether it is drawn yet (else the card shows its old
    picture while it is)."""
    from world.card_picture import listing
    world_dir = os.path.join(root, str(world.get("id") or ""))
    card = listing(world_dir) if os.path.isdir(world_dir) else None
    return world if card is None else {**world, "card": card}


def get_card_picture(_world_id: str | None, world_dir: str | None, query: Query,
                     _params: Mapping[str, str], _context_map: Context) -> RouteResponse:
    """GET /api/worlds/<id>/card-picture?size=S: the world's one picture,
    drawn the same way for every kind of world and never from its map look,
    for its Library card (720, or 360 for a small card on a 1x screen), the
    Continue band (1600, 2560) and the world menus, WebP."""
    from world.card_picture import CONTENT_TYPE, NotPictured, picture
    assert world_dir is not None
    try:
        body = picture(world_dir, int(query_value(query, "size", "720") or 720))
    except NotPictured as exc:
        return JsonResponse(error_body(exc), 404)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)
    return BinaryResponse(body, CONTENT_TYPE, cache_control="private, no-cache", body_etag=True)


def get_cover(_world_id: str | None, world_dir: str | None, query: Query,
              _params: Mapping[str, str], _context_map: Context) -> RouteResponse:
    """GET /api/worlds/<id>/cover?size=S: the world's drawn art for its
    Library card (720) or the Continue band (1600, 2560), WebP."""
    from world.title_picture import CONTENT_TYPE, NotPictured, cover
    assert world_dir is not None
    try:
        body = cover(world_dir, int(query_value(query, "size", "720") or 720))
    except NotPictured as exc:
        return JsonResponse(error_body(exc), 404)
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)
    return BinaryResponse(body, CONTENT_TYPE, cache_control="private, no-cache", body_etag=True)


def get_gallery(_world_id: str | None, _world_dir: str | None, _query: Query,
                _params: Mapping[str, str], _context_map: Context) -> JsonResponse:
    """Every drawn sheet in the library, across worlds, newest first.

    Read-only: it lists what the plates, styles and city-plan folders already
    hold and never draws anything. Thumbnails come from the same preview
    cache the Atlas tab uses, built on first view and evictable.
    """
    from studio_routes.world_map_reads import world_plate_records
    from world.gallery import build_gallery
    from world.manager import list_worlds, worlds_dir

    return JsonResponse(build_gallery(list_worlds(), worlds_dir(), world_plate_records))


def get_rebuilt_library(_world_id: str | None, _world_dir: str | None,
                        _query: Query, _params: Mapping[str, str],
                        _context_map: Context) -> JsonResponse:
    from world.manager import rebuild_index
    return JsonResponse(rebuild_index())


def get_trash(_world_id: str | None, _world_dir: str | None, _query: Query,
              _params: Mapping[str, str],
              _context_map: Context) -> JsonResponse:
    from world.trash import prune_trash, trash_state
    expired = prune_trash()
    state = trash_state()
    state["expired_now"] = [
        {key: row[key] for key in ("entry_id", "name", "size_bytes")}
        for row in expired
    ]
    return JsonResponse(state)


def _config_migration_note(world_dir: str) -> dict:
    from world.config import describe_config_migration, load_saved_config
    from world.ui_text import messages
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return {"is_current": True, "no_saved_config": True}
    _cfg, report = load_saved_config(saved)
    report["summary"] = describe_config_migration(report)
    # Said in the reader's language by the World panel (world/ui_text.py).
    said = messages(report, ("summary",))
    if said is not None:
        report["i18n"] = said
    return report


def _warm_open(world_id: str, world_dir: str) -> None:
    from world import kept_answers
    try:
        # In the order the open asks: the world reads' module (its
        # catalogue, nation brief and town plans), the catalogue itself --
        # read back, or made once if it is not kept yet (a world's first
        # open after an update) while the open's own request waits for it
        # -- then the job routes (its rebuild drafts) and the manuscript
        # package the panels after the picture read, imported one thread
        # at a time (studio_routes/world_read_common.py).
        import studio_routes.world_read  # noqa: F401
        if os.path.isfile(os.path.join(world_dir, "world_data.npz")):
            kept_answers.map_catalog(world_id, world_dir)
        import studio_routes.jobs  # noqa: F401
        from studio_routes.world_read_common import import_snapshot_readers
        import_snapshot_readers()
    except Exception:  # noqa: BLE001 - the open's reads ask again and say why
        import traceback
        traceback.print_exc()
        return
    # The World map's tile workers take the world now, so its first zoom
    # finds the source loaded (world/map_tile_pool.py). Without them the
    # server loads it itself once it is quiet.
    from world import map_tile_pool
    if not map_tile_pool.target(world_dir):
        kept_answers.keep_tile_source_when_quiet(world_dir, log=print,
                                                 load=map_tile_pool.active() is not None)
    kept_answers.warm_dossiers_when_quiet(world_dir, log=print)


def warm_open(world_id: str, world_dir: str) -> threading.Thread:
    """Read ahead what the open of a world, whose head was just asked for,
    asks for next (``_warm_open``), on a thread.

    The head is the open's first read; the page then loads the World
    workspace's scripts (about half a second) before its next ones, the
    map catalogue first, which a new session's first open spent 0.75 s on.
    """
    thread = threading.Thread(target=_warm_open, args=(world_id, world_dir),
                              name="cartovox-open-warm", daemon=True)
    thread.start()
    return thread


def get_world_detail(world_id: str | None, world_dir: str | None,
                     query: Query, _params: Mapping[str, str],
                     context: Context) -> JsonResponse:
    assert world_id is not None and world_dir is not None
    from world.manager import get_world
    # The folder the id resolved to: an old id of a world whose folder
    # followed its name opens the world where it is now.
    world_id = os.path.basename(world_dir)
    _context(context, "reconcile")(world_id)
    # ``?part=head``: what the page reads before the map picture
    # (world/manager.py ``get_world``); the whole record follows it.
    head = query_value(query, "part", "") == "head"
    ring_id = query_value(query, "ring", "") or None
    try:
        world = get_world(world_id, head=head, ring_id=ring_id)
    except KeyError as exc:
        said = exc.args[0] if exc.args and isinstance(exc.args[0], Text) else Text("Ring not found in this ring system.")
        return JsonResponse(error_body(said), 404)
    if not world:
        return JsonResponse(error_body(Text("World not found")), 404)
    folder = {"name": os.path.basename(world_dir), "path": os.path.realpath(world_dir)}
    if world.get("record_part") == "head":
        from world.publication_work import status
        progress = status(world_dir)
        if progress['state'] != 'complete' or progress.get('refining'):
            world['publication'] = progress
        world["folder"] = folder
        # The terrain editor's preview says which build made the world.
        from world.build_stamp import world_generator_notice
        world["generator"] = world_generator_notice(world_dir)
        opening = query_value(query, "maps", "") == "opening"
        if opening and (world.get("region_world") or {}).get("built"):
            # The home region draws first with its saved look. Its host's
            # catalogue can wait until the local ground is on screen.
            from world.presentation import appearance_revision, load_presentation
            world["region_opening_presentation"] = {
                **load_presentation(world_dir), "appearance_revision": appearance_revision(world_dir),
            }
        # The server reads ahead what the open asks for next (warm_open).
        warm = context.get("warm_open")
        if warm is not None and not opening:
            warm(world_id, world_dir)
        elif warm is not None and "region_opening_presentation" not in world:
            # A saved opening picture bypasses the normal catalogue warm-up.
            # The article readers still need their first quiet interval.
            from world.kept_answers import warm_dossiers_when_quiet
            threading.Thread(target=warm_dossiers_when_quiet, args=(world_dir, print),
                             name="cartovox-dossier-warm", daemon=True).start()
        return JsonResponse(world)
    from world.ring_system import is_ring_system, ring_dir as resolve_ring_dir
    sheet_dir = (resolve_ring_dir(world_dir, (world.get("ring_system") or {}).get("active_ring_id"))
                 if is_ring_system(world_dir) else world_dir)
    world["config_migration"] = _config_migration_note(sheet_dir)
    # Opened: the constellations' names reach the library's search, written
    # in the background when missing or stale (world/sky_lore.py).
    from world.sky_lore import refresh_names_index
    refresh_names_index(world_dir)
    # The folder it is saved in, named for it (world/world_ids.py): shown in
    # its details, and opened by Show folder.
    world["folder"] = folder
    # Realms & settlements, said in words on the dashboard row that changes
    # it (web/realms-control.js).
    from studio_routes.jobs import realms_setting
    world["realms_setting"] = realms_setting(sheet_dir)
    # Which build made it, when that is not this generator: a rebuild
    # re-simulates from the seed, so the ground would come out differently.
    from world.build_stamp import world_generator_notice
    world["generator"] = world_generator_notice(sheet_dir)
    # Update to this version: the offer, the last update and what it moved,
    # or whose previous version this copy is (world/version_update.py).
    from world.version_update import describe as describe_version_update
    world["version_update"] = describe_version_update(
        world_dir, world.get("manifest"))
    # Names and notes let go when a rebuilt copy was adopted or a rebuild did
    # not find their place; the naming studio offers them to another place
    # (empty for a world nothing was ever released from).
    from world.name_reconciliation import released_entries, released_names
    world["released_names"] = released_names(sheet_dir)
    world["released_entries"] = released_entries(sheet_dir)
    # Chapters that name, in plain words, a place the last rebuild moved a
    # long way or did not find (world/rebuild_follow.py).
    from world.rebuild_follow import read_mentions
    world["rebuild_mentions"] = read_mentions(sheet_dir)
    # What the 3D globe draws beyond the planet: its rings
    # (world/planetary_system.py).
    world["sky_system"] = _sky_system(sheet_dir)
    return JsonResponse(world)


def _sky_system(world_dir: str) -> dict:
    from world.config import load_saved_config
    from world.manifest import read_json
    from world.planetary_system import globe_reading
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return globe_reading(load_saved_config(saved)[0])


def get_generation_status(
        _world_id: str | None, _world_dir: str | None, query: Query,
        _params: Mapping[str, str], context: Context) -> JsonResponse:
    try:
        since = max(0, int(query_value(query, "since", "0")))
    except (TypeError, ValueError):
        since = 0
    snapshot = _context(context, "generation_status")(
        query_value(query, "world_id", "") or "",
        query_value(query, "seed", "") or "",
        since,
    )
    return JsonResponse(snapshot)


def delete_saved_world(world_id: str | None, _world_dir: str | None,
                       _query: Query, _params: Mapping[str, str],
                       context: Context) -> JsonResponse:
    assert world_id is not None
    active, success = _context(context, "delete_world")(world_id)
    if active:
        return JsonResponse({
            **error_body(Text("This project has an active job. Cancel it and wait for termination before "
                              "removing the project.")),
            "world_id": world_id,
            "status": "generation_in_progress",
        }, 409)
    return JsonResponse({"success": success})


def delete_continent_map(world_id: str | None, world_dir: str | None,
                         _query: Query, params: Mapping[str, str],
                         _context: Context) -> JsonResponse:
    """Move a continent's map to the continents' Trash
    (world/continent_generation.py); the world itself is untouched."""
    from world.continent_generation import delete
    from world.continents import ContinentsUnavailable
    from world.jobs import REGISTRY
    assert world_id is not None and world_dir is not None
    number = str(params.get("path") or "")
    if not (number.isdigit() and len(number) <= 6):
        return JsonResponse(error_body(Text("A continent is named by its number")), 404)
    job = REGISTRY.describe(world_id)
    if job and job.get("status") in ("running", "queued"):
        return JsonResponse({
            **error_body(Text("This world has a job running. Wait for it to finish, or cancel it first.")),
            "world_id": world_id, "status": "generation_in_progress"}, 409)
    try:
        return JsonResponse(delete(world_dir, int(number)))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except OSError as exc:
        return JsonResponse(error_body(exc), 500)


def delete_continent_detail(world_id: str | None, world_dir: str | None,
                            _query: Query, params: Mapping[str, str],
                            _context: Context) -> JsonResponse:
    """Free a continent's finer detail (world/continent_detail.py): its Fine
    and Finest tiles go, built again where the author asks; Standard and
    the world are untouched."""
    from world.continent_detail import free
    from world.continents import ContinentsUnavailable
    from world.jobs import REGISTRY
    assert world_id is not None and world_dir is not None
    number = str(params.get("path") or "")
    if not (number.isdigit() and len(number) <= 6):
        return JsonResponse(error_body(Text("A continent is named by its number")), 404)
    job = REGISTRY.describe(world_id)
    if job and job.get("status") in ("running", "queued"):
        return JsonResponse({
            **error_body(Text("This world has a job running. Wait for it to finish, or cancel it first.")),
            "world_id": world_id, "status": "generation_in_progress"}, 409)
    try:
        return JsonResponse(free(world_dir, int(number)))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except OSError as exc:
        return JsonResponse(error_body(exc), 500)


def delete_region_map(world_id: str | None, world_dir: str | None,
                      query: Query, params: Mapping[str, str],
                      _context: Context) -> JsonResponse:
    """Move a region map (or, with ``level``, one built level of it) to the
    regions' Trash (world/region_generation.py); the world is untouched."""
    from world.jobs import REGISTRY
    from world.region_generation import delete
    from world.region_maps import RegionError
    assert world_id is not None and world_dir is not None
    job = REGISTRY.describe(world_id)
    if job and job.get("status") in ("running", "queued"):
        return JsonResponse({
            **error_body(Text("This world has a job running. Wait for it to finish, or cancel it first.")),
            "world_id": world_id, "status": "generation_in_progress"}, 409)
    level = (query or {}).get("level")
    if isinstance(level, (list, tuple)):
        level = level[0] if level else None
    try:
        return JsonResponse(delete(world_dir, str(params.get("path") or ""), level or None))
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except RegionError as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 500)


LIBRARY_ROUTES = (
    _exact("GET", "/api/animations/download", get_animation),
    _exact("GET", "/api/search", get_search),
    _world_route("GET", "/api/worlds/{world_id}/build-record",
                 "/build-record", get_build_record),
    _exact("GET", "/api/worlds", get_worlds),
    _exact("GET", "/api/library/rebuild", get_rebuilt_library),
    _exact("GET", "/api/gallery", get_gallery),
    _exact("GET", "/api/trash", get_trash),
    _exact("GET", "/api/generate/status", get_generation_status),
    _world_route("GET", "/api/worlds/{world_id}/cover", "/cover", get_cover),
    _world_route("GET", "/api/worlds/{world_id}/card-picture", "/card-picture", get_card_picture),
    _world_route("GET", "/api/worlds/{world_id}", "", get_world_detail),
    _world_route("DELETE", "/api/worlds/{world_id}", "", delete_saved_world,
                 requires_world=False),
    _world_route("DELETE", "/api/worlds/{world_id}/continents/{path}",
                 r"/continents/(?P<path>[^/]+)", delete_continent_map),
    _world_route("DELETE", "/api/worlds/{world_id}/continents/{path}/detail",
                 r"/continents/(?P<path>[^/]+)/detail", delete_continent_detail),
    _world_route("DELETE", "/api/worlds/{world_id}/region-maps/{path}",
                 r"/region-maps/(?P<path>[^/]+)", delete_region_map),
)


def dispatch_library_route(
    method: str,
    path: str,
    *,
    query: Query | None,
    worlds_root: str,
    context: Context | None = None,
) -> RouteResponse | None:
    """Dispatch a registered Library route, or return None."""

    for route in LIBRARY_ROUTES:
        if route.method != method:
            continue
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        params = match.groupdict()
        world_id = params.get("world_id")
        world_dir = None
        if route.requires_world:
            assert world_id is not None
            world_dir, error = resolve_world_directory(worlds_root, world_id)
            if error:
                return JsonResponse(error.body, error.status)
        adapter_context = dict(context or {})
        adapter_context.setdefault("worlds_root", lambda: worlds_root)
        return route.adapter(
            world_id, world_dir, query or {}, params, adapter_context)
    return None
