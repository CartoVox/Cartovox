"""Background job bodies for generation, re-simulation, and later rendering.

Each runner receives a :class:`world.jobs.JobHandle` and a validated
specification, performs the long-running work, and records the terminal
outcome through the handle.  Runners never parse HTTP input and never touch
the transport; the route adapters in ``studio_routes/jobs.py`` own that.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import dataclasses
from dataclasses import dataclass, field
import os
import tempfile
import time
from typing import Any

from .jobs import GenerationCancelled, JobHandle
from .manifest import (atomic_write_json, load_manifest, read_json,
                       record_revision, restore_revision_files,
                       update_manifest)


def _pct(fraction: Any) -> float | None:
    """A fraction as a percentage, or None if it was never measured."""
    return None if fraction is None else round(float(fraction) * 100.0, 1)


def _saved_config(world_dir: str) -> dict[str, Any]:
    return read_json(os.path.join(world_dir, "world_config.json"), {})


def _set_project_status(world_dir: str, status: str) -> None:
    """Record a project lifecycle status without ever failing the job.

    The status exists to keep the Library honest about a world that is being
    rewritten.  Losing the update is far better than aborting a rebuild that
    is otherwise succeeding, so a storage error here is deliberately ignored.
    """
    try:
        update_manifest(world_dir, {"project_status": status})
    except OSError:
        pass


def _discard_live_fields(world_dir: str) -> None:
    """The numbers the author worked on while the world built are scaffolding
    for that one build; remove them however it ended (the pictures stay)."""
    from .live_preview import discard_fields
    discard_fields(world_dir)


# ---------------------------------------------------------------------------
# Later atlas plates
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AtlasVariantsSpec:
    world_dir: str
    label_output: str
    missing_only: bool
    refresh_labels: bool
    quality: str


def run_atlas_variants(handle: JobHandle, spec: AtlasVariantsSpec) -> None:
    from .deferred_atlas import render_saved_atlas_variants
    from .atlas_freshness import sources

    world_dir = spec.world_dir
    try:
        source_before = sources(world_dir)
        result = render_saved_atlas_variants(
            world_dir, label_output=spec.label_output,
            missing_only=spec.missing_only,
            progress_callback=handle.progress,
            stop_callback=handle.stop_requested, log_callback=handle.log,
            quality=spec.quality)
        completed_count = int(result.get("completed_plate_count") or 0)
        requested_count = int(result.get("requested_plate_count") or 0)
        skipped_count = len(result.get("skipped") or [])
        stopped = bool(result.get("stopped"))
        refresh_complete = (
            spec.refresh_labels and not stopped
            and not skipped_count
            and completed_count == requested_count
            and source_before == sources(world_dir))
        if refresh_complete:
            update_manifest(world_dir, {"health": {
                "maps_stale": False,
                "reason": "Atlas labels match the current canon.",
            }})
        current = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="atlas_render",
            label=("Refreshed atlas labels" if spec.refresh_labels else
                   "Created atlas lettering variants"),
            resolved_config=_saved_config(world_dir),
            brief=current.get("brief"),
            extra={"atlas_render": result.get("atlas_render"),
                   "label_output": spec.label_output,
                   "missing_only": spec.missing_only},
        )
        handle.complete(
            "Atlas redraw paused; completed sheets were kept"
            if stopped else
            "Atlas labels now match the current canon"
            if refresh_complete else
            f"Updated {completed_count} atlas plate"
            f"{'s' if completed_count != 1 else ''}; "
            f"{skipped_count} already complete",
            outputs={"atlas_requested": True,
                     "atlas_render": result.get("atlas_render") or {}})
    except Exception as exc:
        handle.fail(exc, f"Atlas redraw failed: {exc}", clear_atlas_phase=True)


@dataclass(frozen=True)
class PdfAtlasSpec:
    world_dir: str
    page: str
    labelled: bool
    edges: str
    refresh: bool = False
    allow_older: bool = False
    expected_fingerprint: str = ''


def run_pdf_atlas(handle: JobHandle, spec: PdfAtlasSpec) -> None:
    """Refresh and bind one reviewed edition, with cancellable publication."""
    from .pdf_atlas import atlas_plan, export_pdf_atlas
    from .atlas_freshness import AtlasSourceChanged, AtlasNeedsReview, sources
    from .deferred_atlas import render_saved_atlas_variants, render_deferred_atlas
    try:
        plan = atlas_plan(spec.world_dir, page=spec.page, labelled=spec.labelled,
                          edges=spec.edges, allow_older=spec.allow_older)
        if spec.expected_fingerprint and plan['source_fingerprint'] != spec.expected_fingerprint:
            raise AtlasSourceChanged('The world changed after the export review. Read the plan again and retry.')
        handle.cancel()
        if spec.refresh:
            source_before = sources(spec.world_dir)
            label_output = 'named' if spec.labelled else 'unlabelled'
            has_saved = bool((read_json(os.path.join(spec.world_dir, 'world_summary.json'), {}) or {}).get('atlas_plates'))
            has_deferred = bool(plan['freshness']['not_drawn'])
            saved_share = .375 if has_deferred else .75
            if has_saved:
                result = render_saved_atlas_variants(
                    spec.world_dir, label_output=label_output, missing_only=False,
                    progress_callback=lambda fraction, message: handle.progress(fraction * saved_share, message),
                    stop_callback=handle.stop_requested, log_callback=handle.log)
                if result.get('stopped'):
                    raise GenerationCancelled('Atlas refresh stopped before binding.')
                completed = int(result.get('completed_plate_count') or 0)
                requested = int(result.get('requested_plate_count') or 0)
                if not requested or completed != requested or result.get('skipped'):
                    raise AtlasNeedsReview('Some sheets could not be refreshed. Their saved editions were kept; review and retry.')
            if has_deferred:
                offset = saved_share if has_saved else 0
                result = render_deferred_atlas(
                    spec.world_dir, label_output=label_output,
                    progress_callback=lambda fraction, message: handle.progress(offset + fraction * (.75 - offset), message),
                    stop_callback=handle.stop_requested, log_callback=handle.log)
                handle.cancel()
                if result.get('deferred'):
                    raise AtlasNeedsReview('Some sheets could not be drawn. Their saved editions were kept; review and retry.')
            handle.cancel()
            if source_before != sources(spec.world_dir):
                raise AtlasSourceChanged('The saved world changed during refresh. Review and retry.')
            if spec.labelled:
                update_manifest(spec.world_dir, {'health': {'maps_stale': False,
                                                          'reason': 'Atlas labels match the current saved names.'}})
        handle.progress(.75 if spec.refresh else 0, 'Binding the reviewed atlas…')
        result = export_pdf_atlas(
            spec.world_dir, page=spec.page, labelled=spec.labelled, edges=spec.edges,
            allow_older=spec.allow_older, stop=handle.cancel,
            progress=lambda fraction, message: handle.progress((.75 + .25 * fraction) if spec.refresh else fraction, message))
        handle.complete('Atlas PDF ready to download', outputs={
            'atlas_pdf': {'file': os.path.basename(result['path']), 'bytes': result['bytes'],
                          'source_fingerprint': result['source_fingerprint'], 'edition': result['edition']}})
    except GenerationCancelled as exc:
        handle.cancelled(exc, 'Atlas export stopped; the previous PDF was kept.',
                         '[cancelled] Atlas export stopped at a safe boundary.')
    except Exception as exc:
        handle.fail(exc, f'Atlas export failed: {exc}')


@dataclass(frozen=True)
class PlayerAtlasSpec:
    world_dir: str
    campaign_id: str


def run_player_atlas(handle: JobHandle, spec: PlayerAtlasSpec) -> None:
    """Draw one campaign's player plates, then bind the book from them."""
    from .player_atlas import export, render_plates

    try:
        drawn = render_plates(spec.world_dir, spec.campaign_id, progress=handle.progress,
                              stop=handle.stop_requested, log=handle.log)
        deferred = list(drawn.get("deferred") or [])
        outputs = {"player_atlas": {"campaign": spec.campaign_id, "state": drawn["state"],
                                    "plates": len(drawn.get("plates") or []),
                                    "deferred": deferred, "reused": bool(drawn.get("reused"))}}
        if drawn.get("stopped"):
            handle.complete("Player atlas paused; the plates already drawn are kept for next time",
                            outputs=outputs)
            return
        # Binding is quick, and proves the book can be made before the
        # author is offered it.
        export(spec.world_dir, spec.campaign_id, allow_partial=True)
        handle.log("bound the player atlas")
        handle.complete(
            f"Player atlas ready without {len(deferred)} plate{'s' if len(deferred) != 1 else ''} "
            "that did not fit in memory" if deferred else "Player atlas ready",
            outputs=outputs)
    except GenerationCancelled as exc:
        handle.cancelled(exc, "Player atlas stopped; the plates already drawn are kept for next time")
    except Exception as exc:
        handle.fail(exc, f"Player atlas failed: {exc}")


@dataclass(frozen=True)
class UnlabelledPlateSpec:
    world_dir: str


def run_unlabelled_plate(handle: JobHandle, spec: UnlabelledPlateSpec) -> None:
    from .deferred_atlas import render_unlabelled_world_plate

    world_dir = spec.world_dir
    try:
        result = render_unlabelled_world_plate(
            world_dir, progress_callback=handle.progress,
            log_callback=handle.log)
        handle.log("created plates/00-world-unlabelled.png")
        current = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="atlas_render",
            label="Created no-label world plate",
            resolved_config=_saved_config(world_dir),
            brief=current.get("brief"),
            extra={"atlas_render": result.get("atlas_render")},
        )
        handle.complete(
            "The no-label world plate is ready",
            outputs={"atlas_requested": True,
                     "atlas_render": result.get("atlas_render") or {}},
            clear_atlas_phase=False)
    except Exception as exc:
        handle.fail(exc, f"No-label plate failed: {exc}")


@dataclass(frozen=True)
class CityPlansSpec:
    world_dir: str


def run_city_plans(handle: JobHandle, spec: CityPlansSpec) -> None:
    from .city_plans import render_saved_city_plans

    world_dir = spec.world_dir
    try:
        result = render_saved_city_plans(
            world_dir, progress_callback=handle.progress,
            stop_callback=handle.stop_requested, log_callback=handle.log)
        count = int(result.get("count") or 0)
        current = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="city_plans",
            label=f"Drew {count} city plan{'s' if count != 1 else ''}",
            resolved_config=_saved_config(world_dir),
            brief=current.get("brief"),
            extra={"city_plans": count},
        )
        handle.complete(
            f"{count} city plan{'s are' if count != 1 else ' is'} ready",
            outputs={"city_plans": result.get("city_plans") or []},
            clear_atlas_phase=False)
    except Exception as exc:
        handle.fail(exc, f"City plans failed: {exc}")


@dataclass(frozen=True)
class LivingHistorySpec:
    world_dir: str
    body: Mapping[str, Any]


def run_living_history(handle: JobHandle, spec: LivingHistorySpec) -> None:
    """Advance the world's realms through the years asked for (world/living_history.py)."""
    from .history_engine import Stopped
    from .living_history import run_history

    world_dir = spec.world_dir
    try:
        result = run_history(world_dir, spec.body, progress=handle.progress,
                             stop=handle.stop_requested, log=handle.log)
        span = int(spec.body.get("span") or 400)
        current = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="living_history",
            label=f"Ran {span} years of Living History",
            resolved_config=_saved_config(world_dir),
            brief=current.get("brief"),
            extra={"living_history": {"events": result.get("events"), "key": result.get("key")}},
        )
        handle.complete(
            f"{span} years of history: {result.get('events', 0)} events, "
            f"{result.get('realms_alive', 0)} realms standing",
            outputs={"living_history": {key: result.get(key) for key in (
                "events", "kinds", "realms_alive", "realms_total", "health", "pins", "chronicle", "timings")}},
            clear_atlas_phase=False)
    except (Stopped, GenerationCancelled) as exc:
        handle.cancelled(exc, "History stopped; run it again with the same settings to carry on from the last "
                              "checkpoint.", "[cancelled] Living History stopped by the author")
    except Exception as exc:
        handle.fail(exc, f"History failed: {exc}")


@dataclass(frozen=True)
class DeferredAtlasSpec:
    world_dir: str
    quality: str
    label_output: str
    region_plates: str = ""


def run_deferred_atlas(handle: JobHandle, spec: DeferredAtlasSpec) -> None:
    from .deferred_atlas import render_deferred_atlas

    world_dir = spec.world_dir
    try:
        result = render_deferred_atlas(
            world_dir, progress_callback=handle.progress,
            stop_callback=handle.stop_requested, log_callback=handle.log,
            quality=spec.quality, label_output=spec.label_output,
            region_plates=spec.region_plates)
        remaining = len(result.get("deferred") or [])
        completed_count = int(result.get("completed_plate_count") or 0)
        handle.log(
            f"rendered {completed_count} deferred plate"
            f"{'s' if completed_count != 1 else ''}; "
            f"{remaining} remaining")
        current = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="atlas_render",
            label="Rendered deferred atlas plates",
            resolved_config=_saved_config(world_dir),
            brief=current.get("brief"),
            extra={"atlas_render": result.get("atlas_render")},
        )
        # A build that asked for the Atlas Edition and stopped before its
        # last plate is bound here, when the last plate is drawn.
        edition = {"state": "none", "books": []}
        if not remaining:
            from .atlas_edition import bind, requested_edition
            from .manifest import read_json
            wanted = requested_edition(world_dir)
            if wanted != "none":
                recipe = read_json(os.path.join(world_dir, "world_recipe.json"), {}) or {}
                handle.update(current_step="Binding the Atlas Edition")
                edition = bind(world_dir, wanted,
                               (recipe.get("atlas_options") or {}).get("label_output"),
                               log=handle.log)
        handle.complete(
            f"CartoVox paused with {remaining} plates remaining"
            if remaining else "All requested atlas plates are ready",
            outputs={"atlas_requested": True,
                     "atlas_render": result.get("atlas_render") or {},
                     "atlas_edition": edition})
    except Exception as exc:
        handle.fail(exc, f"Deferred atlas failed: {exc}",
                    clear_atlas_phase=True)


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GenerationSpec:
    world_id: str
    out_dir: str
    seed: int
    preset: str
    atlas: bool
    atlas_options: Mapping[str, Any]
    tier: str
    world_name: str
    user_overrides: Mapping[str, Any]
    world_brief: Mapping[str, Any] | None
    foundation_history_id: str
    foundation_path: str
    terrain_bytes: bytes | None
    terrain_filename: str
    terrain_source_bytes: bytes | None
    terrain_source_filename: str
    terrain_preparation: Mapping[str, Any] | None
    nation_brief: Mapping[str, Any] | None
    tectonic_intent: Mapping[str, Any] | None
    #: Where this build came from when it is a reseed of a saved world.
    lineage: Mapping[str, Any] | None = None
    resolved_config: Mapping[str, Any] | None = None
    #: Extra manifest keys written with the project's first manifest. The
    #: example world marks itself this way, so the marker exists before the
    #: build finishes and a second one can never be offered mid-run.
    manifest_extras: Mapping[str, Any] | None = None


def run_generation(handle: JobHandle, spec: GenerationSpec) -> None:
    from generate import build_world
    from .brief import compile_brief
    from .config import apply_dict_overrides, clamp_field
    from .generation_quality import enforce_studio_quality
    from .manager import delete_world, rebuild_index, register_world
    from .manifest import ensure_manifest
    from .presets import get_preset_config

    world_id = spec.world_id
    out_dir = spec.out_dir
    seed = spec.seed
    atlas = spec.atlas
    atlas_options = dict(spec.atlas_options)
    user_overrides = dict(spec.user_overrides)
    t0 = time.time()
    if spec.resolved_config:
        from .config import load_saved_config
        cfg, _migration = load_saved_config(dict(spec.resolved_config))
        cfg = dataclasses.replace(cfg, seed=seed)
        resolved_brief = spec.world_brief
        brief_messages = []
        preset_name = spec.preset
    elif spec.world_brief:
        cfg, resolved_brief, brief_messages = compile_brief(
            spec.world_brief, seed=seed, expert_overrides=user_overrides)
        preset_name = resolved_brief["topology"]["archetype"]
    else:
        cfg = get_preset_config(spec.preset)
        cfg = apply_dict_overrides(cfg, user_overrides)
        cfg = dataclasses.replace(cfg, seed=seed)
        resolved_brief = None
        brief_messages = []
        preset_name = spec.preset
    if spec.foundation_path:
        cfg = dataclasses.replace(
            cfg, geologic_foundation_path=spec.foundation_path)
    cfg = dataclasses.replace(cfg, out_dir=out_dir)
    if spec.nation_brief is not None:
        from .nation_brief import BRIEF_FILE
        os.makedirs(out_dir, exist_ok=True)
        atomic_write_json(os.path.join(out_dir, BRIEF_FILE),
                          dict(spec.nation_brief))
    if spec.tectonic_intent is not None:
        os.makedirs(out_dir, exist_ok=True)
        atomic_write_json(
            os.path.join(out_dir, "tectonic_intent.json"),
            dict(spec.tectonic_intent))
        cfg = dataclasses.replace(
            cfg, tectonic_intent_path="tectonic_intent.json")
    terrain_preparation = spec.terrain_preparation
    if spec.terrain_bytes is not None and terrain_preparation is not None:
        cfg = dataclasses.replace(
            cfg, terrain_heightmap_path=spec.terrain_filename,
            terrain_image_mode=terrain_preparation["terrain_image_mode"],
            # Through the setting's bounds, as every rebuild will load it, so
            # a first build never cuts at a level its rebuilds cannot.
            terrain_sea_level_fraction=clamp_field(
                "terrain_sea_level_fraction",
                float(terrain_preparation["terrain_sea_level_fraction"]))[0],
            terrain_sea_level_auto=bool(terrain_preparation.get(
                "terrain_sea_level_auto", False)),
            terrain_complete_world=bool(
                terrain_preparation["report"]["world_completion"]["enabled"]),
            terrain_completion_fill=str(
                terrain_preparation["report"]["world_completion"].get("fill", "generated")))
        # The outcome the author chose at the import door, as the ordinary
        # settings it stands for; a reconstructed import sets none.
        from .import_outcomes import config_fields as outcome_config, road_fields
        cfg = dataclasses.replace(cfg, **outcome_config(terrain_preparation["report"]))
        if not spec.resolved_config:
            # Whose roads and sea lanes, when the drawing or the file brought
            # some and the author did not say (a reseed keeps what its world had).
            cfg = dataclasses.replace(cfg, **{
                key: value for key, value in road_fields(terrain_preparation["report"], cfg).items()
                if key not in user_overrides})
    # Reseeds already carry the effective grid and solver budgets. Applying
    # Quick again would shrink the saved grid a second time.
    quality_adjustments = {}
    if not spec.resolved_config:
        cfg, quality_adjustments = enforce_studio_quality(
            cfg, tier=spec.tier)
    # This is a renderer policy shared by relief and illustrated sheets, so it
    # remains meaningful when the atlas itself is disabled.
    cfg = dataclasses.replace(
        cfg, lake_display_profile=atlas_options["lake_profile"])
    if atlas:
        atlas_updates = {
            "atlas_label_profile": atlas_options["label_profile"],
        }
        # Old clients may still send the former header value. It remains a
        # compatible Advanced multiplier, but is no longer the product-level
        # label policy.
        if atlas_options["village_label_density"] is not None:
            atlas_updates["atlas_village_label_density"] = (
                atlas_options["village_label_density"])
        cfg = dataclasses.replace(cfg, **atlas_updates)
    if atlas:
        from .generation_quality import apply_atlas_finish
        cfg = apply_atlas_finish(cfg, atlas_options["quality"])
    for field_name, adjustment in quality_adjustments.items():
        handle.log(
            "[quality] "
            f"{field_name} {adjustment['requested']} -> "
            f"{adjustment['effective']} for the "
            f"{adjustment['tier']} tier")
    if spec.terrain_bytes is not None and terrain_preparation is not None:
        os.makedirs(out_dir, exist_ok=True)
        terrain_path = os.path.join(out_dir, spec.terrain_filename)
        with open(terrain_path + ".tmp", "wb") as handle_file:
            handle_file.write(spec.terrain_bytes)
        os.replace(terrain_path + ".tmp", terrain_path)
        class_raster = terrain_preparation.get("class_index")
        if class_raster is not None:
            # The map's classes ride beside the heightfield so the build can
            # honour them; without this file the world is built as before.
            from .map_intent import sidecar_path, write_sidecar
            write_sidecar(sidecar_path(terrain_path), class_raster,
                          flags=terrain_preparation.get("class_flags"))
        # Guide layers (a heightmap, a biome map) as the author supplied
        # them: their effect is already in the foundation and the sidecar,
        # and these copies let a recipe or backup carry them again.
        for guide_name, guide_bytes in terrain_preparation.get("guide_files") or ():
            guide_path = os.path.join(out_dir, os.path.basename(str(guide_name)))
            with open(guide_path + ".tmp", "wb") as handle_file:
                handle_file.write(guide_bytes)
            os.replace(guide_path + ".tmp", guide_path)
        source_path = os.path.join(out_dir, spec.terrain_source_filename)
        if os.path.normcase(os.path.abspath(source_path)) != os.path.normcase(os.path.abspath(terrain_path)) and spec.terrain_source_bytes:
            with open(source_path + ".tmp", "wb") as handle_file:
                handle_file.write(spec.terrain_source_bytes)
            os.replace(source_path + ".tmp", source_path)
        atomic_write_json(
            os.path.join(out_dir, "terrain_import_recipe.json"),
            terrain_preparation["report"])
        from .import_workshop import write_import_report
        write_import_report(out_dir, terrain_preparation["report"])
    if spec.lineage:
        os.makedirs(out_dir, exist_ok=True)
        atomic_write_json(os.path.join(out_dir, "lineage.json"),
                          dict(spec.lineage))
    # The presentation the author chose is part of the world from its first
    # file: every sheet drawn below, and the viewer, read it from here.
    from .presentation import save_presentation
    presentation = {"projection": atlas_options.get("projection")}
    imported_look = (((terrain_preparation or {}).get("report") or {})
                     .get("drawn_canvas") or {}).get("map_look")
    if imported_look:
        # An imported Azgaar map opens in the look its own style was nearest.
        presentation["map_style"] = imported_look
    if terrain_preparation is not None:
        # Kept as the map: the world opens on the author's own picture.
        from .import_outcomes import presentation_fields
        presentation.update(presentation_fields(terrain_preparation["report"]))
    save_presentation(out_dir, presentation)
    ensure_manifest(out_dir, world_id=world_id, seed=seed,
                    preset=preset_name,
                    name=spec.world_name or f"World {seed}",
                    brief=resolved_brief, resolved_config=cfg,
                    project_status="generating")
    if spec.manifest_extras:
        update_manifest(out_dir, dict(spec.manifest_extras))
    rebuild_index()
    handle.checkpoint.world_dir = out_dir
    if resolved_brief:
        atomic_write_json(os.path.join(out_dir, "world_brief.json"),
                          resolved_brief)
    for message in brief_messages:
        handle.log(f"[brief:{message['level']}] {message['message']}")

    try:
        stats = build_world(cfg, atlas_enabled=atlas,
                            log_callback=handle.log,
                            progress_callback=handle.progress,
                            cancel_callback=handle.cancel,
                            # Frames of the world as it is built. Carried on
                            # the job the browser is already polling, so the
                            # wait shows the world rather than only a bar.
                            preview_callback=lambda frame: handle.update(
                                live_preview=frame),
                            atlas_plan=atlas_options,
                            atlas_stop_callback=handle.skip_atlas_requested,
                            # Save the light renderer source and exact plate
                            # framing for non-atlas commits. Later atlas
                            # creation is a render batch, not a simulation.
                            prepare_deferred_atlas=not atlas)
        archive_cfg = (dataclasses.replace(
            cfg, geologic_foundation_path="geologic_foundation.json")
            if spec.foundation_path else cfg)
        actual_name = ((stats.get("names") or {}).get("world")
                       or spec.world_name or f"World {seed}")

        # Archive the FULL run's real measurements, not a low-res preview.
        p = stats.get("planet", {})
        landmasses = stats.get("landmasses", [])
        conts = [lm for lm in landmasses if lm.get("area_km2", 0) >= 2.0e6]
        reg_stats = {
            "continent_count": len(conts),
            "island_count": max(0, len(landmasses) - len(conts)),
            "largest_continent_mkm2": round(
                landmasses[0]["area_km2"] / 1e6, 2) if landmasses else 0.0,
            "top_continents_mkm2": [
                round(lm["area_km2"] / 1e6, 2) for lm in conts[:4]],
            "total_land_mkm2": round(p.get("land_area_km2", 0) / 1e6, 2),
            "land_fraction_pct": round(p.get("land_fraction", 0) * 100, 1),
            "polar_land_pct": _pct(p.get("polar_land_fraction")),
            "usable_land_pct": _pct(p.get("usable_land_fraction")),
            "northern_hemisphere_pct": _pct(p.get("northern_land_fraction")),
            "highest_peak_m": round(p.get("highest_point_m", 0)),
            "deepest_trench_m": round(p.get("deepest_point_m", 0)),
            # Which settings this world was actually built from. The full
            # resolved config is in world_config.json; the overrides are kept
            # here too so the library can show at a glance that a world is
            # not a plain preset run.
            "overrides": dict(user_overrides),
            "tier": spec.tier,
            "quality_adjustments": quality_adjustments,
        }
        register_world(world_id, seed=seed, name=actual_name,
                       preset=preset_name, stats=reg_stats,
                       resolved_config=archive_cfg, brief=resolved_brief)
        record_revision(
            out_dir, kind="generation", label="Initial generation",
            resolved_config=archive_cfg, brief=resolved_brief,
            extra={"atlas": atlas, "atlas_options": atlas_options,
                   "atlas_render": stats.get("atlas_render"),
                   "tier": spec.tier,
                   "overrides": dict(user_overrides),
                   "quality_adjustments": quality_adjustments,
                   "geologic_history_id": spec.foundation_history_id or None,
                   "lineage": dict(spec.lineage) if spec.lineage else None,
                   "terrain_import": (
                       terrain_preparation["report"]
                       if terrain_preparation else None)},
        )
        # An imported picture stays one of the world's maps, placed where the
        # import put it. Never a reason to fail a finished world.
        if terrain_preparation is not None:
            try:
                from .imported_map import write as write_imported_map
                write_imported_map(out_dir)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                handle.log(f"[import] the imported map was not kept as a sheet: {exc}")
        _discard_live_fields(out_dir)
        update_manifest(out_dir, {"project_status": "completed"})
        # The world's own recipe: what it was built from, in one readable
        # file, so it can be shared and rebuilt without digging through the
        # manifest and revision metadata.
        try:
            from .world_recipe import write_world_recipe
            write_world_recipe(out_dir)
        except (OSError, ValueError, TypeError) as exc:
            handle.log(f"[recipe] could not write world_recipe.json: {exc}")
        rebuild_index()
        # The Atlas Edition: the bound book, asked for in Create, made once
        # the plates it binds are drawn. The world is already saved, so a
        # book that cannot be bound is logged, never a failed build.
        edition = {"state": "none", "books": []}
        if atlas:
            from .atlas_edition import after_plates, normalise_edition
            if normalise_edition(atlas_options.get("edition")) != "none":
                handle.update(current_step="Binding the Atlas Edition")
                edition = after_plates(
                    out_dir, atlas_options.get("edition"),
                    atlas_options.get("label_output"), stats.get("atlas_render"),
                    log=handle.log)
        handle.complete(
            f"Finished in {time.time() - t0:.1f}s",
            outputs={"atlas_requested": atlas,
                     "atlas_render": stats.get("atlas_render") or {},
                     "atlas_edition": edition})
    except GenerationCancelled as exc:
        _discard_live_fields(out_dir)
        # A new world is built in its own opaque folder. Move the incomplete
        # folder to project-local trash so cancellation can never leave a
        # half-world in the Library.
        delete_world(world_id)
        handle.cancelled(
            exc, "Cancelled safely; incomplete files moved to trash",
            "[cancelled] The run stopped at a safe pipeline boundary.")
    except Exception as exc:
        _discard_live_fields(out_dir)
        if os.path.isdir(out_dir):
            try:
                update_manifest(out_dir, {"project_status": "failed"})
                rebuild_index()
            except OSError:
                pass
        handle.fail(exc, f"Failed: {exc}")


# ---------------------------------------------------------------------------
# Revision restore, erosion acceptance, resolution upgrade, re-simulation
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RestoreSpec:
    world_id: str
    world_dir: str
    seed: int
    preset: str
    revision_id: str


def run_restore(handle: JobHandle, spec: RestoreSpec) -> None:
    from .override import resimulate_with_overrides

    world_dir = spec.world_dir
    revision_id = spec.revision_id
    try:
        current = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="pre_restore",
            label=f"Before restoring {revision_id}",
            resolved_config=_saved_config(world_dir),
            brief=current.get("brief"),
        )
        restored = restore_revision_files(world_dir, revision_id)
        handle.log(f"restored {len(restored['files'])} authoritative files "
                   f"from {revision_id}")
        resimulate_with_overrides(
            spec.world_id, spec.seed, spec.preset, {},
            log_callback=handle.log, progress_callback=handle.progress,
            cancel_callback=handle.cancel)
        restored_brief = read_json(
            os.path.join(world_dir, "world_brief.json"), None)
        record_revision(
            world_dir, kind="restore", label=f"Restored {revision_id}",
            resolved_config=_saved_config(world_dir),
            brief=restored_brief,
            extra={"restored_from": revision_id},
        )
        handle.complete(f"Restored {revision_id}", eta=None,
                        clear_atlas_phase=False)
    except GenerationCancelled as exc:
        handle.cancelled(
            exc, "Restore cancelled",
            "[cancelled] Restore stopped at a safe pipeline boundary.")
    except Exception as exc:
        handle.fail(exc)


@dataclass(frozen=True)
class ErosionAcceptSpec:
    world_id: str
    world_dir: str
    seed: int
    preset: str
    label: str
    settings: Mapping[str, Any]
    updated_config: Mapping[str, Any]
    #: What the restore point is called, and the settings' key beside it.
    revision_kind: str = "erosion"
    subject: str = "erosion"
    #: World Brief sections the setting also lives in, written once the
    #: rebuild has finished (the naming families are both a setting and a
    #: line of the brief). Nothing the rebuild reads.
    brief_updates: Mapping[str, Any] | None = None


def _update_brief(world_dir: str, updates: Mapping[str, Any]) -> None:
    """Merge ``{section: {key: value}}`` into the world's saved brief and the
    copy its manifest keeps."""
    from .manifest import update_manifest
    path = os.path.join(world_dir, "world_brief.json")
    brief = read_json(path, None)
    if isinstance(brief, dict):
        for section, values in updates.items():
            brief[section] = {**(brief.get(section) or {}), **dict(values)}
        atomic_write_json(path, brief)
    manifest_brief = (load_manifest(world_dir) or {}).get("brief")
    if isinstance(manifest_brief, dict):
        for section, values in updates.items():
            manifest_brief[section] = {**(manifest_brief.get(section) or {}), **dict(values)}
        update_manifest(world_dir, {"brief": manifest_brief})


def run_erosion_accept(handle: JobHandle, spec: ErosionAcceptSpec) -> None:
    """Rebuild a world with accepted settings, or leave it as it was.

    Written for the Erosion Lab and shared by any saved-world setting that
    takes a rebuild (generated lore is the other). The re-simulation reads its
    settings from ``world_config.json``, so the new values have to be written
    there first. Until the rebuild commits, the saved world is still the old
    one, so a cancel or a failure before that point puts the previous settings
    back: otherwise the next edit would quietly rebuild with values the author
    never saw applied.
    """
    from .override import resimulate_with_overrides

    world_dir = spec.world_dir
    config_path = os.path.join(world_dir, "world_config.json")
    started = time.time()
    try:
        with open(config_path, "rb") as handle_in:
            previous_config = handle_in.read()
    except OSError:
        previous_config = None
    _set_project_status(world_dir, "editing")
    committed = False

    def _commit() -> None:
        nonlocal committed
        committed = True
        handle.protect(
            "Writing the updated world; cancellation is no longer "
            "offered so the maps and the archive cannot disagree.")

    def _put_back_previous_settings() -> None:
        if committed or previous_config is None:
            return
        fd, temporary = tempfile.mkstemp(prefix=".erosion-", dir=world_dir)
        with os.fdopen(fd, "wb") as out:
            out.write(previous_config)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, config_path)

    try:
        atomic_write_json(config_path, dict(spec.updated_config))
        resimulate_with_overrides(
            spec.world_id, spec.seed, spec.preset, {},
            log_callback=handle.log, progress_callback=handle.progress,
            cancel_callback=handle.cancel, commit_callback=_commit,
            name_continuity=True)
        if spec.brief_updates:
            _update_brief(world_dir, spec.brief_updates)
        record_revision(
            world_dir, kind=spec.revision_kind, label=spec.label,
            resolved_config=_saved_config(world_dir),
            brief=(load_manifest(world_dir) or {}).get("brief"),
            extra={f"{spec.subject}_settings": dict(spec.settings)})
        _set_project_status(world_dir, "completed")
        handle.complete(f"Finished in {time.time() - started:.1f}s",
                        eta=None, clear_atlas_phase=False)
    except GenerationCancelled as exc:
        _put_back_previous_settings()
        _set_project_status(world_dir, "completed")
        subject = spec.subject.replace("_", " ")
        handle.cancelled(exc, f"{subject.capitalize()} run cancelled",
                         f"[cancelled] {subject.capitalize()} run stopped at a "
                         f"safe boundary; the previous {subject} settings are "
                         "back in place.")
    except Exception as exc:
        _put_back_previous_settings()
        _set_project_status(
            world_dir, "incomplete" if committed else "completed")
        handle.fail(exc)


@dataclass(frozen=True)
class ResolutionUpgradeSpec:
    source_world_id: str
    source_dir: str
    target_world_id: str
    target_dir: str
    seed: int
    preset: str
    target_tier: str = "full"


def run_resolution_upgrade(handle: JobHandle,
                           spec: ResolutionUpgradeSpec) -> None:
    from .manager import delete_world, invalidate_search_index, rebuild_index
    from .override import resimulate_with_overrides
    from .resolution_upgrade import prepare_resolution_upgrade

    target_dir = spec.target_dir
    started = time.time()
    try:
        _cfg, prepared = prepare_resolution_upgrade(
            spec.source_dir, target_dir, spec.target_world_id,
            spec.target_tier)
        handle.checkpoint.world_dir = target_dir
        handle.log(
            f"[upgrade] source project left untouched; rebuilding a "
            f"separate {spec.target_tier}-simulation project")
        handle.log(
            f"[upgrade] grid {prepared['source']['width']}x"
            f"{prepared['source']['height']} -> "
            f"{prepared['target']['width']}x"
            f"{prepared['target']['height']}")
        # The finer world is the same world: names, and everything the
        # author keyed by a place, follow each place that is still there;
        # the rest goes to the author's review, never silently elsewhere.
        stats = resimulate_with_overrides(
            spec.target_world_id, spec.seed, spec.preset, {},
            log_callback=handle.log, progress_callback=handle.progress,
            cancel_callback=handle.cancel, name_continuity=True)
        target_manifest = load_manifest(target_dir) or {}
        update_manifest(target_dir, {
            "name": prepared["target_name"],
            "project_status": "completed",
        })
        record_revision(
            target_dir, kind="resolution_upgrade",
            label="Full-resolution rebuild",
            resolved_config=_saved_config(target_dir),
            brief=target_manifest.get("brief"),
            extra={
                "source_world_id": spec.source_world_id,
                "source_resolution": prepared["source"],
                "target_resolution": prepared["target"],
                "continuity_notice": prepared["notice"],
            },
        )
        rebuild_index()
        invalidate_search_index()
        try:
            from .build_history import directory_size, record as record_build
            atlas_render = stats.get("atlas_render") or {}
            record_build(
                time.time() - started, tier=prepared["target_tier"],
                atlas=bool(atlas_render.get("requested")),
                width=prepared["target"]["width"],
                height=prepared["target"]["height"],
                samples_per_year=int(getattr(_cfg, "samples_per_year", 4)),
                label_output=(atlas_render.get("selection") or {}).get(
                    "label_output", "both"),
                requested_plate_count=int(
                    atlas_render.get("requested_count") or 0),
                completed_plate_count=int(
                    atlas_render.get("completed_count") or 0),
                atlas_source=os.path.isfile(os.path.join(
                    target_dir, "atlas_source.json")),
                output_bytes=directory_size(target_dir),
                phases=(stats.get("build_timings") or {}).get("phases"),
            )
        except Exception:
            pass
        handle.complete(
            f"Finished full-resolution rebuild in "
            f"{time.time() - started:.1f}s",
            outputs={"resolution_upgrade": prepared,
                     "atlas_render": stats.get("atlas_render") or {}},
            clear_atlas_phase=False)
    except GenerationCancelled as exc:
        if os.path.isdir(target_dir):
            delete_world(spec.target_world_id)
        handle.cancelled(
            exc, "Cancelled safely; the Quick project was not changed",
            "[cancelled] The incomplete full-resolution copy was moved to "
            "trash.")
    except Exception as exc:
        if os.path.isdir(target_dir):
            try:
                update_manifest(target_dir, {"project_status": "failed"})
                rebuild_index()
            except OSError:
                pass
        handle.fail(exc, f"Failed: {exc}")


@dataclass(frozen=True)
class ResimulateSpec:
    world_id: str
    world_dir: str
    seed: int
    preset: str
    overrides: Mapping[str, Any]
    override_strategy: str


def run_resimulate(handle: JobHandle, spec: ResimulateSpec) -> None:
    from .override import resimulate_with_overrides

    world_dir = spec.world_dir
    overrides = dict(spec.overrides)
    t0 = time.time()
    # A rebuild replaces the saved archive and every derived map.  Until it
    # finishes, the folder is neither the old world nor the new one, so the
    # Library must not advertise it as ready.  Reconciliation turns an
    # abandoned ``editing`` manifest back into an honest entry on next start.
    _set_project_status(world_dir, "editing")
    committed = False

    def _commit() -> None:
        nonlocal committed
        committed = True
        handle.protect(
            "Writing the updated world; cancellation is no longer "
            "offered so the maps and the archive cannot disagree.")

    try:
        resimulate_with_overrides(
            spec.world_id, spec.seed, spec.preset, overrides,
            log_callback=handle.log, progress_callback=handle.progress,
            cancel_callback=handle.cancel,
            commit_callback=_commit,
            merge_existing=(spec.override_strategy == "append"),
            name_continuity=True)
        manifest = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="sculpt", label="Terrain sculpt",
            resolved_config=_saved_config(world_dir),
            brief=manifest.get("brief"),
            extra={
                "operation_count": sum(
                    len(value) for value in overrides.values()
                    if isinstance(value, list)),
                "override_strategy": spec.override_strategy,
            },
        )
        from .diff import diff_world
        try:
            report = diff_world(world_dir)
        except Exception:
            report = ""
        if report:
            handle.append_logs(["", "— continuity diff —",
                                *report.splitlines()])
        _set_project_status(world_dir, "completed")
        handle.complete(f"Finished in {time.time() - t0:.1f}s", eta=None,
                        clear_atlas_phase=False)
    except GenerationCancelled as exc:
        # Cancellation is refused once the commit begins, so a cancelled
        # rebuild always leaves the previous world exactly as it was.
        _set_project_status(world_dir, "completed")
        handle.cancelled(
            exc, "Re-simulation cancelled",
            "[cancelled] Re-simulation stopped at a safe pipeline boundary.")
    except Exception as exc:
        # Before the commit the saved world is untouched.  After it, the
        # archive holds the rebuilt fields while the active revision still
        # describes the previous ones, and no revision records the new state.
        _set_project_status(
            world_dir, "incomplete" if committed else "completed")
        handle.fail(exc)


# ---------------------------------------------------------------------------
# Update to this version (world/version_update.py)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class VersionUpdateSpec:
    world_id: str
    world_dir: str
    seed: int
    preset: str
    keep_id: str
    keep_dir: str
    keep_name: str


def run_version_update(handle: JobHandle, spec: VersionUpdateSpec) -> None:
    """Keep the world as it is, then rebuild it in place with this build.

    The rebuild is the ordinary one (the Sculptor's Apply with nothing new):
    the stored edits are replayed and every name, note and mark follows its
    place. The saved simulation is discarded first -- it belongs to the
    build that made it, and resuming from it would keep the old ground,
    which is the one thing an update must not do.
    """
    from . import version_update as update
    from .build_stamp import read_stamp
    from .manager import invalidate_search_index, rebuild_index
    from .override import resimulate_with_overrides
    from .stage_checkpoint import discard as discard_checkpoint

    world_dir = spec.world_dir
    started = time.time()
    saved_before = _saved_config(world_dir)
    stamp_before = read_stamp(saved_before)
    made_with = update.made_with_label(saved_before)
    running = update.running_label()
    name_before = str((load_manifest(world_dir) or {}).get("name") or "")
    # A cancellable update can still discard this copy. Keep it off the
    # Library shelf until the write boundary, so a refresh cannot start
    # loading its thumbnails (or invite edits) just before Stop removes it.
    kept_staging = update.staged_copy_dir(spec.keep_dir)
    kept = False
    committed = False

    def _commit() -> None:
        nonlocal committed
        if os.path.lexists(spec.keep_dir):
            raise FileExistsError(f"{spec.keep_id} already exists")
        handle.protect(
            "Writing the updated world; cancellation is no longer offered "
            "so the maps and the archive cannot disagree. The previous "
            f"version stays in the Library as {spec.keep_name}.")
        os.rename(kept_staging, spec.keep_dir)
        committed = True
        update._remove_staged_marker(spec.keep_dir)

    try:
        handle.progress(0.0, f"Keeping a copy as {spec.keep_name}…")
        copied = update.keep_previous_version(
            world_dir, kept_staging, spec.keep_id, spec.keep_name,
            cancel=handle.cancel)
        kept = True
        # Prepare paths for the final folder while stopping is still safe.
        # The commit then needs only the atomic directory rename.
        update.prepare_staged_copy(kept_staging, spec.keep_dir, spec.world_id)
        rebuild_index()
        invalidate_search_index()
        handle.log(f"[update] made with {made_with}; the world as it was is "
                   f"kept safely as {spec.keep_name}; it appears in the Library "
                   "when the updated world begins saving"
                   f"{' (a clone)' if copied['cloned'] else ''}")
        before = update.measure_before(world_dir)
        discard_checkpoint(world_dir)
        _set_project_status(world_dir, "editing")
        stats = resimulate_with_overrides(
            spec.world_id, spec.seed, spec.preset, {},
            log_callback=handle.log, progress_callback=handle.progress,
            cancel_callback=handle.cancel, commit_callback=_commit,
            merge_existing=True, name_continuity=True)
        seconds = round(time.time() - started, 1)
        # The Library name is the author's, whatever the rebuild's namer says.
        if name_before and (load_manifest(world_dir) or {}).get("name") != name_before:
            update_manifest(world_dir, {"name": name_before})
        report = update.outcome(world_dir, before)
        record = {
            "at": int(time.time()), "seconds": seconds,
            "from": stamp_before, "from_label": made_with,
            "to": update.current_stamp(), "to_label": running,
            "kept": {"world_id": spec.keep_id, "name": spec.keep_name},
            "report": report, "summary": update.summary_line(report),
        }
        update.write_record(world_dir, record)
        manifest = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="version_update", label=f"Updated to {running}",
            resolved_config=_saved_config(world_dir),
            brief=manifest.get("brief"),
            extra={"from": made_with, "to": running,
                   "kept_world_id": spec.keep_id})
        handle.append_logs(["", f"— updated from {made_with} to {running} —",
                            *([record["summary"]] if record["summary"] else [])])
        from .diff import diff_world
        try:
            diff = diff_world(world_dir)
        except Exception:
            diff = ""
        if diff:
            handle.append_logs(["", "— continuity diff —", *diff.splitlines()])
        _set_project_status(world_dir, "completed")
        rebuild_index()
        invalidate_search_index()
        try:
            from .build_history import directory_size, record as record_build
            saved = _saved_config(world_dir)
            record_build(
                seconds, tier="full", atlas=update._has_plates(world_dir),
                width=int(saved.get("width") or 0),
                height=int(saved.get("height") or 0),
                samples_per_year=int(saved.get("samples_per_year") or 4),
                output_bytes=directory_size(world_dir),
                phases=(stats.get("build_timings") or {}).get("phases"))
        except Exception:
            pass
        handle.complete(f"Updated to {running} in {seconds:.0f}s",
                        outputs={"version_update": record},
                        eta=None, clear_atlas_phase=False)
    except GenerationCancelled as exc:
        # Before the commit the world is exactly as it was, so the copy made
        # of it is not needed.
        _set_project_status(world_dir, "completed")
        if kept:
            update.discard_kept(kept_staging)
            rebuild_index()
        handle.cancelled(
            exc, "Update cancelled; the world is unchanged",
            "[cancelled] The update stopped before the world was rewritten.")
    except Exception as exc:
        _set_project_status(
            world_dir, "incomplete" if committed else "completed")
        if kept and not committed:
            update.discard_kept(kept_staging)
        try:
            rebuild_index()
        except OSError:
            pass
        handle.fail(exc, (
            f"Update failed: {exc}. The previous version is in the Library "
            f"as {spec.keep_name}.") if committed else None)


# ---------------------------------------------------------------------------
# Render Studio
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RenderStudioSpec:
    world_dir: str
    out_dir: str
    plan: Mapping[str, Any] = field(default_factory=dict)


def render_studio_runner(
        spec: RenderStudioSpec,
) -> Callable[[Callable[[int, int, str], None]], dict[str, Any]]:
    """Return the callable the render registry drives with a reporter."""

    from . import render_studio as render_studio_mod

    def run(report: Callable[[int, int, str], None]) -> dict[str, Any]:
        return render_studio_mod.render(
            spec.world_dir, spec.out_dir, plan=dict(spec.plan),
            progress=report)

    return run
