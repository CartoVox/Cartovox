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
            **error_body(Text("Flat worlds are experimental: this is not on a flat world yet.")),
            **_unavailable()}, 409)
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

    def launch(job: JobLaunch) -> tuple[dict[str, Any], int]:
        return context["launch"](dataclasses.replace(
            job, exclusive=True,
            runner=lambda handle: rebuild_flat_settings(handle, world_dir, kind="naming", label=job.first_step,
                                           extra={"realm_tongues": list(
                                               (job.started_response or {}).get("pending") or [])})))

    from .jobs import post_nation_tongues
    return post_nation_tongues(world_id, world_dir, body, {**context, "launch": launch})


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
