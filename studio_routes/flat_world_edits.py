"""A flat world's peoples edited and rebuilt (docs/design/flat-worlds.md, P6).

A globe's author edits of its peoples -- the Nations panel's painted,
merged and removed realms, the Sculptor's moved, added and removed towns,
rerouted, kept and drawn roads and drawn walls -- are staged in the
browser and applied by ``POST /api/worlds/<id>/resimulate``; the Realms &
settlements choices by ``POST /api/worlds/<id>/civilisation``. Both run the
globe's pipeline. On a flat world (studio_routes/flat_worlds.py
``FLAT_JOBS``) the same requests are checked by the globe's own routes and
the job they start builds the whole flat world again
(world/flat_world.py ``build``, 3 to 8 s at Sketch), whose peoples read
the edits (world/flat_author.py).
The same rebuild replays the Sculptor on the sheet in world/flat_world.py.
"""

from __future__ import annotations

import dataclasses
import os
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Callable

from .parsers import JsonResponse

if TYPE_CHECKING:
    from world.jobs import JobHandle, JobLaunch

#: Flat-world authoring reads the peoples and the Sculptor's terrain.
FLAT_EDIT_BUCKETS = ("feature_removals", "custom_pois", "elevation_nudges")


def _held_flat_refusal(target_dir: str) -> JsonResponse | None:
    from world import world_reproduction
    from world.ui_text import Text, error_body
    if world_reproduction.enabled(target_dir):
        return JsonResponse({**error_body(Text(world_reproduction.HELD)), "reason": "held_world"}, 409)
    return None


def _active_sheet(world_dir: str, body: Mapping[str, Any] | None = None,
                  context: Mapping[str, Any] | None = None) -> tuple[str, str | None, bool]:
    """Resolve ``(sheet_dir, ring_id, is_planet)`` for a flat world or ring system."""
    from world.ring_system import is_ring_system, load_system, resolve_ring, ring_dir as resolve_ring_dir
    from .parsers import query_value
    if not is_ring_system(world_dir):
        return world_dir, None, False
    system = load_system(world_dir)
    if system is None:
        return world_dir, None, False
    query = (context or {}).get("query") or {}
    requested = (str((body or {}).get("ring") or "").strip()
                 or query_value(query, "ring", "") or None)
    chosen = resolve_ring(system, requested)
    ring_id = str(chosen["id"])
    return resolve_ring_dir(world_dir, ring_id), ring_id, chosen.get("role") == "planet"


def post_flat_resimulate(world_id: str, world_dir: str, body: Mapping[str, Any],
                         context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    """``POST /api/worlds/<id>/resimulate`` on a flat world: the staged
    terrain and peoples edits kept and the flat world built again with them."""
    from world.ui_text import Text, error_body
    body = dict(body or {})
    overrides = body.get("overrides") or {}
    if not isinstance(overrides, Mapping):
        return JsonResponse({"error": "Sculpt overrides must be an object"}, 400)
    unsupported = [bucket for bucket, rows in overrides.items()
                   if isinstance(rows, list) and rows and bucket not in FLAT_EDIT_BUCKETS]
    nudges = overrides.get("elevation_nudges", [])
    if (unsupported or not isinstance(nudges, list)
            or any(not isinstance(op, Mapping) or op.get("mode") in ("plate_motion", "mountain_guide")
                   or not (op.get("mode") or {"lat", "lon"} <= op.keys())
                   for op in nudges)):
        return JsonResponse({
            **error_body(Text("This Sculpt edit is not available on this kind of world yet.")),
            **_unavailable()}, 409)
    from world.ring_system import ring_dir as resolve_ring_dir
    refused = _held_flat_refusal(resolve_ring_dir(world_dir))
    if refused is not None:
        return refused
    strategy = str(body.get("override_strategy") or "append").strip().lower()
    # The globe's checks (revision, strategy, seed), then a whole flat
    # rebuild in place of its pipeline.
    body["rebuild_scope"] = "whole"
    body.pop("recovery", None)

    def launch(job: JobLaunch) -> tuple[dict[str, Any], int]:
        label = Text("Applying your edits to the flat world…")
        return context["launch"](dataclasses.replace(
            job, first_line=f"[   0.0s] rebuilding the flat world {world_id} with your edits",
            first_step=label, cancellable=False, exclusive=True,
            runner=lambda handle: run_flat_edits(handle, world_dir, dict(overrides), strategy)))

    from .jobs import post_resimulate
    return post_resimulate(world_id, world_dir, body, {**context, "launch": launch})


def _unavailable():
    from .flat_worlds import unavailable
    return {key: value for key, value in unavailable().items() if key != "i18n"}


def post_flat_generated_lore(world_id: str, world_dir: str, body: Mapping[str, Any],
                             context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    from .jobs import post_generated_lore
    from world.ring_system import ring_dir as resolve_ring_dir
    if not (body or {}).get("preview"):
        refused = _held_flat_refusal(resolve_ring_dir(world_dir))
        if refused is not None:
            return refused

    def launch(job: JobLaunch) -> tuple[dict[str, Any], int]:
        settings = {"generated_lore": job.started_response["mode"]}
        return context["launch"](dataclasses.replace(
            job, exclusive=True,
            runner=lambda handle: rebuild_flat_settings(handle, world_dir, kind="generated_lore", label=job.first_step,
                                           settings=settings, extra={"generated_lore_settings": settings})))

    return post_generated_lore(world_id, world_dir, body, {**context, "launch": launch})


def post_flat_civilisation(world_id: str, world_dir: str, body: Mapping[str, Any],
                           context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    """``POST /api/worlds/<id>/civilisation`` on a flat world: the Realms &
    settlements choices checked by the globe's route, written into the
    world's config and the flat world built again."""
    from .jobs import LANE_SETTINGS, ROAD_SETTINGS, post_civilisation
    from world.ring_system import ring_dir as resolve_ring_dir
    if not (body or {}).get("preview"):
        refused = _held_flat_refusal(resolve_ring_dir(world_dir))
        if refused is not None:
            return refused

    def launch(job: JobLaunch) -> tuple[dict[str, Any], int]:
        started = job.started_response
        wanted = {"civilisation": started["civilisation"],
                  "realm_source": started["realm_source"],
                  "build_realms": started["build_realms"],
                  **ROAD_SETTINGS[started["roads"]], **LANE_SETTINGS[started["sea_lanes"]]}
        if body.get("authored_world") is True:
            wanted.update(generated_lore="none", generated_languages=False)
        return context["launch"](dataclasses.replace(
            job, exclusive=True,
            runner=lambda handle: run_flat_settings(handle, world_dir, wanted, job.first_step)))

    return post_civilisation(world_id, world_dir, body, {**context, "launch": launch})


def post_flat_nation_tongues(world_id: str, world_dir: str, body: Mapping[str, Any],
                             context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    """``POST /api/worlds/<id>/nation-tongues`` on a flat world: the nations
    whose language the author chose (PATCH nation-tongue) checked by the
    globe's route, and the flat world built again, its name forge reading
    the choices (world/flat_peoples.py ``name_peoples``). The places stay
    where they were and keep their names; each changed nation's generated
    names are drawn again in its language (world/name_continuity.py
    ``retongued``)."""
    from world.ring_system import ring_dir as resolve_ring_dir
    if not (body or {}).get("preview"):
        refused = _held_flat_refusal(resolve_ring_dir(world_dir))
        if refused is not None:
            return refused

    def launch(job: JobLaunch) -> tuple[dict[str, Any], int]:
        return context["launch"](dataclasses.replace(
            job, exclusive=True,
            runner=lambda handle: rebuild_flat_settings(handle, world_dir, kind="naming", label=job.first_step,
                                           extra={"realm_tongues": list(
                                               (job.started_response or {}).get("pending") or [])})))

    from .jobs import post_nation_tongues
    return post_nation_tongues(world_id, world_dir, body, {**context, "launch": launch})


def post_flat_terrain_foundation(world_id: str, world_dir: str, body: Mapping[str, Any],
                                 context: Mapping[str, Any]) -> JsonResponse:
    """``POST /api/worlds/<id>/terrain-foundation`` on a flat, torus, ring,
    multi-ring or planet+ring world.

    Reuses the globe's validation, plate review and ``terrain_snapshot``
    install path. On a planet+ring world whose active body is the planet,
    delegates to the globe terrain-foundation route scoped to ``planet/``
    while keeping root revisions in sync."""
    from world.jobs import JobLaunch
    from world.ui_text import Text, error_body
    from .jobs import _launch, _prepare_terrain_foundation, _project_conflict, post_terrain_foundation, saved_world_estimate_bytes

    body = dict(body or {})
    try:
        target_dir, ring_id, is_planet = _active_sheet(world_dir, body, context)
    except KeyError as exc:
        return JsonResponse(error_body(exc.args[0] if exc.args else Text("Ring not found in this ring system.")), 404)
    except ValueError as exc:
        return JsonResponse(error_body(exc.args[0] if exc.args else exc), 400)

    if is_planet:
        return post_terrain_foundation(
            world_id, target_dir, body, context,
            system_root=world_dir, ring_id=ring_id)

    prepared, early = _prepare_terrain_foundation(target_dir, body, revision_dir=world_dir)
    if early is not None:
        return early
    assert prepared is not None
    revision = prepared["revision"]
    guide = prepared["guide"]
    seed = prepared["seed"]
    preset = prepared["preset"]
    preserve_world = prepared["preserve_world"]
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] keeping current terrain for {world_id}",
        first_step=Text("Keeping saved heights and coastline…"),
        runner=lambda handle: run_flat_terrain_foundation(
            handle, world_dir, target_dir,
            guide=guide, preserve_world=preserve_world,
            expected_revision=revision, ring_id=ring_id),
        kind="resimulate", cancellable=False, world_dir=world_dir, exclusive=True,
        world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(target_dir)))


def run_flat_terrain_foundation(handle: JobHandle, world_dir: str, target_dir: str, *,
                                guide: Mapping[str, Any] | None = None,
                                preserve_world: bool = False,
                                expected_revision: str,
                                ring_id: str | None = None) -> None:
    """Capture, install and rebuild a flat/ring sheet on its kept terrain or
    kept world features, restoring previous foundation files on any error."""
    from world import terrain_snapshot
    from world.config import load_saved_config
    from world.flat_world import build
    from world.job_runner_common import _saved_config, _set_project_status
    from world.manager import rebuild_index
    from world.manifest import load_manifest, record_revision, update_manifest
    from world.ring_system import is_ring_system, load_system, sync_primary_root
    from world.ui_text import Figure, Text

    started = time.time()
    before_status = (load_manifest(world_dir) or {}).get("project_status") or "completed"
    previous_foundation = None
    _set_project_status(world_dir, "editing")
    try:
        if str((load_manifest(world_dir) or {}).get("active_revision") or "legacy") != expected_revision:
            raise ValueError("The world changed while this request waited. Reload and try again.")
        data = terrain_snapshot.capture(target_dir, guide)
        sheet_pre = record_revision(
            target_dir, kind="pre_terrain_foundation",
            label="Before keeping current terrain",
            resolved_config=_saved_config(target_dir))
        if os.path.abspath(target_dir) != os.path.abspath(world_dir):
            record_revision(
                world_dir, kind="pre_terrain_foundation",
                label="Before keeping current terrain",
                resolved_config=_saved_config(target_dir),
                extra={"sheet_id": ring_id or os.path.basename(target_dir),
                       "sheet_revision": sheet_pre["id"]})
        previous_foundation = terrain_snapshot.remember_files(target_dir)
        terrain_snapshot.install(target_dir, data, hold=preserve_world)
        cfg, _migration = load_saved_config(_saved_config(target_dir))
        cfg = dataclasses.replace(cfg, out_dir=target_dir)
        build(cfg, log_callback=handle.log, progress_callback=handle.progress)
        if is_ring_system(world_dir):
            system = load_system(world_dir)
            if system is not None:
                sync_primary_root(world_dir, system)
        label = ("Kept current terrain with supplied plates"
                 if guide is not None else "Kept current terrain")
        sheet_after = record_revision(
            target_dir, kind="terrain_foundation", label=label,
            resolved_config=_saved_config(target_dir),
            extra={"preserve_world": preserve_world})
        if os.path.abspath(target_dir) != os.path.abspath(world_dir):
            record_revision(
                world_dir, kind="terrain_foundation", label=label,
                resolved_config=_saved_config(target_dir),
                extra={"preserve_world": preserve_world,
                       "sheet_id": ring_id or os.path.basename(target_dir),
                       "sheet_revision": sheet_after["id"]})
        update_manifest(world_dir, {"project_status": "completed"})
        rebuild_index()
    except Exception as exc:
        if previous_foundation is not None:
            terrain_snapshot.restore_files(target_dir, previous_foundation)
        update_manifest(world_dir, {"project_status": before_status})
        handle.fail(exc, Text("Failed: {error}", error=str(exc)))
        return
    handle.complete(
        Text("Finished in {seconds}s", seconds=Figure(time.time() - started, ".1f")),
        outputs={"rebuilt": "whole", "preserve_world": preserve_world})


def post_flat_revision_restore(world_id: str, world_dir: str, _body: Mapping[str, Any],
                               context: Mapping[str, Any]) -> JsonResponse:
    """``POST /api/worlds/<id>/revisions/<rev>/restore`` on a flat, torus,
    ring, multi-ring or planet+ring world."""
    from world.jobs import JobLaunch
    from world.manifest import check_revision, load_manifest
    from world.ring_system import is_ring_system, load_system, resolve_ring, ring_dir as resolve_ring_dir
    from world.ui_text import Text, error_body
    from world.world_update_job_runners import RestoreSpec, run_restore
    from .jobs import _launch, _project_conflict, saved_world_seed

    revision_id = str(((context or {}).get("route_params") or {}).get("path") or "")
    manifest = load_manifest(world_dir)
    if not manifest:
        return JsonResponse(error_body(Text("World not found")), 404)
    row = next((item for item in manifest.get("revisions", [])
                if item.get("id") == revision_id), None)
    if not row:
        return JsonResponse(error_body(Text("Revision not found")), 404)

    target_dir = world_dir
    sheet_revision = revision_id
    is_planet = False
    ring_id: str | None = None
    if is_ring_system(world_dir):
        meta = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
        sheet_id = meta.get("sheet_id")
        sheet_rev = meta.get("sheet_revision")
        if not sheet_id or not sheet_rev:
            return JsonResponse({
                **error_body(Text("Restoring earlier revisions is not available on this kind of world yet.")),
                **_unavailable(),
            }, 409)
        system = load_system(world_dir)
        if system is None:
            return JsonResponse(error_body(Text("Ring system not found")), 404)
        try:
            chosen = resolve_ring(system, str(sheet_id))
        except (KeyError, ValueError) as exc:
            return JsonResponse(error_body(exc.args[0] if exc.args else exc), 404)
        ring_id = str(chosen["id"])
        is_planet = chosen.get("role") == "planet"
        target_dir = resolve_ring_dir(world_dir, ring_id)
        sheet_revision = str(sheet_rev)

    try:
        check_revision(target_dir, sheet_revision)
    except (OSError, ValueError) as exc:
        return JsonResponse({**error_body(exc), "reason": "revision_incomplete"}, 409)

    seed = saved_world_seed(target_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so a revision cannot "
                              "be restored without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    preset = str(manifest.get("preset") or "balanced")

    if is_planet:
        spec = RestoreSpec(world_id, target_dir, seed, preset, sheet_revision, system_root=world_dir)
        return _launch(context, JobLaunch(
            world_id=world_id, seed=seed, preset=preset,
            first_line=f"[   0.0s] restoring {revision_id} into {world_id}",
            first_step=Text("Checkpointing the current canon…"),
            runner=lambda handle: run_restore(handle, spec),
            kind="restore", cancellable=False, world_dir=world_dir,
            world_conflict=_project_conflict(world_id),
            started_response={"revision": revision_id}))

    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] restoring {revision_id} into {world_id}",
        first_step=Text("Checkpointing the current canon…"),
        runner=lambda handle: run_flat_revision_restore(
            handle, world_dir, target_dir, revision_id, sheet_revision, ring_id=ring_id),
        kind="restore", cancellable=False, world_dir=world_dir, exclusive=True,
        world_conflict=_project_conflict(world_id),
        started_response={"revision": revision_id}))


def run_flat_revision_restore(handle: JobHandle, world_dir: str, target_dir: str,
                              root_revision_id: str, sheet_revision_id: str, *,
                              ring_id: str | None = None) -> None:
    """Restore a flat/ring revision's authoritative files and rebuild it."""
    from world.config import load_saved_config
    from world.flat_world import build
    from world.job_runner_common import _saved_config, _set_project_status
    from world.manager import rebuild_index
    from world.manifest import check_revision, record_revision, restore_revision_files, update_manifest
    from world.ring_system import is_ring_system, load_system, sync_primary_root
    from world.ui_text import Text
    from world.world_update_job_runners import _revision_name

    try:
        check_revision(target_dir, sheet_revision_id)
    except (OSError, ValueError) as exc:
        handle.fail(exc)
        return
    _set_project_status(world_dir, "editing")
    name = _revision_name(world_dir, root_revision_id)
    try:
        sheet_pre = record_revision(
            target_dir, kind="pre_restore",
            label=Text("Before restoring {revision}", revision=name),
            resolved_config=_saved_config(target_dir))
        if os.path.abspath(target_dir) != os.path.abspath(world_dir):
            record_revision(
                world_dir, kind="pre_restore",
                label=Text("Before restoring {revision}", revision=name),
                resolved_config=_saved_config(target_dir),
                extra={"sheet_id": ring_id or os.path.basename(target_dir),
                       "sheet_revision": sheet_pre["id"]})
        restored = restore_revision_files(target_dir, sheet_revision_id)
        handle.log(f"restored {len(restored['files'])} authoritative files from {sheet_revision_id}")
        cfg, _migration = load_saved_config(_saved_config(target_dir))
        cfg = dataclasses.replace(cfg, out_dir=target_dir)
        build(cfg, log_callback=handle.log, progress_callback=handle.progress)
        if is_ring_system(world_dir):
            system = load_system(world_dir)
            if system is not None:
                sync_primary_root(world_dir, system)
        sheet_after = record_revision(
            target_dir, kind="restore",
            label=Text("Restored {revision}", revision=name),
            resolved_config=_saved_config(target_dir),
            extra={"restored_from": sheet_revision_id})
        if os.path.abspath(target_dir) != os.path.abspath(world_dir):
            record_revision(
                world_dir, kind="restore",
                label=Text("Restored {revision}", revision=name),
                resolved_config=_saved_config(target_dir),
                extra={"restored_from": root_revision_id,
                       "sheet_id": ring_id or os.path.basename(target_dir),
                       "sheet_revision": sheet_after["id"]})
        update_manifest(world_dir, {"project_status": "completed"})
        rebuild_index()
        handle.complete(Text("Restored {revision_id}", revision_id=name), eta=None,
                        clear_atlas_phase=False)
    except Exception as exc:
        update_manifest(world_dir, {"project_status": "incomplete"})
        handle.fail(exc)


def post_flat_reseed(world_id: str, world_dir: str, body: Mapping[str, Any],
                     context: Mapping[str, Any]) -> JsonResponse:
    """``POST /api/worlds/<id>/reseed`` on a flat, torus or ring world.
    Multi-ring and planet+ring systems are refused plainly."""
    from world.ring_system import is_ring_system
    from world.ui_text import Text, error_body
    if is_ring_system(world_dir):
        return JsonResponse({
            **error_body(Text("{action} is not available on this kind of world yet.",
                              action=Text("Reseeding"))),
            **_unavailable(),
        }, 409)
    from .jobs import post_reseed
    return post_reseed(world_id, world_dir, body, context)


def post_flat_version_update(world_id: str, world_dir: str, body: Mapping[str, Any],
                             context: Mapping[str, Any]) -> JsonResponse:
    """``POST /api/worlds/<id>/version-update`` on a flat, torus or ring world."""
    from world.ring_system import is_ring_system
    from world.ui_text import Text, error_body
    from .jobs import post_version_update
    body = dict(body or {})
    if body.get("action") == "put-back":
        return post_version_update(world_id, world_dir, body, context)
    if is_ring_system(world_dir):
        return JsonResponse({
            **error_body(Text("{action} is not available on this kind of world yet.",
                              action=Text("Version update"))),
            **_unavailable(),
        }, 409)
    if body.get("preview"):
        return post_version_update(world_id, world_dir, body, context)

    from world import version_update as update
    from world.manager import create_world_identity
    worlds_root = str(context["worlds_root"]())
    planned = update.plan(world_dir, worlds_root)
    if planned is None or not planned.get("available"):
        return post_version_update(world_id, world_dir, body, context)
    keep_name = planned["keep"]["name"]
    keep_id = create_world_identity(worlds_root, keep_name)
    keep_dir = os.path.join(worlds_root, keep_id)

    def launch(job: JobLaunch) -> tuple[dict[str, Any], int]:
        return context["launch"](dataclasses.replace(
            job, cancellable=False, exclusive=True,
            runner=lambda handle: run_flat_version_update(
                handle, world_id, world_dir, keep_id, keep_dir, keep_name)))

    return post_version_update(world_id, world_dir, body, {**context, "launch": launch})


def run_flat_version_update(handle: JobHandle, world_id: str, world_dir: str,
                            keep_id: str, keep_dir: str, keep_name: str) -> None:
    """Keep a copy of the flat/ring world and rebuild it with this build."""
    from world import version_update as update
    from world import world_reproduction
    from world.build_stamp import read_stamp
    from world.config import load_saved_config
    from world.flat_world import build
    from world.job_runner_common import _saved_config, _set_project_status
    from world.manager import invalidate_search_index, rebuild_index
    from world.manifest import atomic_write_json, load_manifest, read_json, record_revision, update_manifest
    from world.ui_text import Figure, Text
    from world.windows_safe import rename_path

    started = time.time()
    saved_before = _saved_config(world_dir)
    stamp_before = read_stamp(saved_before)
    made_with = update.made_with_label(saved_before)
    running = update.running_label()
    name_before = str((load_manifest(world_dir) or {}).get("name") or "")
    kept_staging = update.staged_copy_dir(keep_dir)
    kept = False
    committed = False
    held_path = os.path.join(world_dir, world_reproduction.MARKER)
    held = read_json(held_path, None) if world_reproduction.enabled(world_dir) else None
    try:
        handle.progress(0.0, Text("Keeping a copy as {keep_name}…", keep_name=keep_name))
        update.keep_previous_version(world_dir, kept_staging, keep_id, keep_name)
        kept = True
        update.prepare_staged_copy(kept_staging, keep_dir, world_id)
        before = update.measure_before(world_dir)
        _set_project_status(world_dir, "editing")
        if held is not None:
            world_reproduction.disable(world_dir)
        rename_path(kept_staging, keep_dir)
        committed = True
        update._remove_staged_marker(keep_dir)
        cfg, _migration = load_saved_config(saved_before)
        cfg = dataclasses.replace(cfg, out_dir=world_dir)
        build(cfg, log_callback=handle.log, progress_callback=handle.progress)
        seconds = round(time.time() - started, 1)
        if name_before and (load_manifest(world_dir) or {}).get("name") != name_before:
            update_manifest(world_dir, {"name": name_before})
        report = update.outcome(world_dir, before)
        record = {
            "at": int(time.time()), "seconds": seconds,
            "from": stamp_before, "from_label": made_with,
            "to": update.current_stamp(), "to_label": running,
            "kept": {"world_id": keep_id, "name": keep_name},
            "report": report, "summary": update.summary_line(report),
        }
        update.write_record(world_dir, record)
        record_revision(
            world_dir, kind="version_update", label=Text("Updated to {version}", version=running),
            resolved_config=_saved_config(world_dir),
            extra={"from": made_with, "to": running, "kept_world_id": keep_id})
        _set_project_status(world_dir, "completed")
        rebuild_index()
        invalidate_search_index()
        handle.complete(
            Text("Updated to {running} in {seconds}s", running=running, seconds=Figure(seconds, ".0f")),
            outputs={"version_update": record}, eta=None, clear_atlas_phase=False)
    except Exception as exc:
        if held is not None and not committed:
            atomic_write_json(held_path, held)
        if kept and not committed:
            update.discard_kept(kept_staging)
        _set_project_status(world_dir, "completed" if not committed else "incomplete")
        try:
            rebuild_index()
        except OSError:
            pass
        handle.fail(exc)


def rebuild_flat_settings(handle: JobHandle, world_dir: str, *, kind: str, label: str, settings: Mapping[str, Any] | None = None,
             extra: Mapping[str, Any] | None = None, sheet_dir: str | None = None) -> None:
    """Build the flat world again in its folder with ``settings`` laid over
    its config, record the revision and finish the job. A failure puts the
    config back."""
    from world.config import load_saved_config
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import atomic_write_json, read_json, record_revision, update_manifest
    from world.ring_system import is_ring_system, load_system, ring_dir as resolve_ring_dir, sync_primary_root
    from world.ui_text import Figure, Text
    started = time.time()
    target_dir = sheet_dir or resolve_ring_dir(world_dir)
    config_path = os.path.join(target_dir, "world_config.json")
    previous = read_json(config_path, {}) or {}
    try:
        cfg, _migration = load_saved_config(dict(previous, **dict(settings or {})))
        cfg = dataclasses.replace(cfg, out_dir=target_dir)
        summary = build(cfg, log_callback=handle.log, progress_callback=handle.progress)
        if is_ring_system(world_dir):
            system = load_system(world_dir)
            if system is not None:
                sync_primary_root(world_dir, system)
        record_revision(world_dir, kind=kind, label=str(label), resolved_config=cfg,
                        extra=dict(extra or {}))
        update_manifest(world_dir, {"project_status": "completed"})
        rebuild_index()
    except Exception as exc:
        atomic_write_json(config_path, previous)
        handle.fail(exc, Text("Failed: {error}", error=str(exc)))
        return
    edits = (summary or {}).get("feature_edits") or {}
    handle.complete(Text("Finished in {seconds}s", seconds=Figure(time.time() - started, ".1f")),
                    outputs={"rebuilt": "whole", "feature_edits": edits})


def run_flat_edits(handle: JobHandle, world_dir: str, incoming: Mapping[str, Any], strategy: str) -> None:
    """The job: the staged edits kept in ``overrides.json`` (appended to the
    ones there, or in their place), then the whole flat world built again.
    Its Sculpt marks stay as they are."""
    from world.override import _merge_overrides, get_world_overrides, save_world_overrides
    from world.ring_system import ring_dir as resolve_ring_dir
    target_dir = resolve_ring_dir(world_dir)
    stored = get_world_overrides(target_dir)
    if strategy == "replace":
        merged = dict(stored)
        for bucket in FLAT_EDIT_BUCKETS:
            merged[bucket] = list(incoming.get(bucket) or [])
    else:
        merged = _merge_overrides(stored, {bucket: list(incoming.get(bucket) or [])
                                           for bucket in FLAT_EDIT_BUCKETS})
    save_world_overrides(target_dir, merged)
    count = sum(len(incoming.get(bucket) or []) for bucket in FLAT_EDIT_BUCKETS)
    label = "Flat world sculpt" if incoming.get("elevation_nudges") else "Flat world peoples edited"
    rebuild_flat_settings(handle, world_dir, kind="edit", label=label,
             extra={"flat_edits": count}, sheet_dir=target_dir)


def run_flat_settings(handle: JobHandle, world_dir: str, wanted: Mapping[str, Any], label: str) -> None:
    """The job: the Realms & settlements choices into the config, and the
    whole flat world built again with them."""
    rebuild_flat_settings(handle, world_dir, kind="civilisation", label=label, settings=wanted,
             extra={"civilisation_settings": dict(wanted)})
