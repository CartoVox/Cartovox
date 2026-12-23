"""Saved atlas, city-plan and living-history background jobs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
from typing import Any

from .jobs import GenerationCancelled, JobHandle
from .manifest import read_json, record_revision, update_manifest
from world.job_runner_common import _saved_config
from .ui_text import Text


# ---------------------------------------------------------------------------
# Later atlas plates
# ---------------------------------------------------------------------------

#: How many times a label redraw draws again when names change under it.
LABEL_REFRESH_ATTEMPTS = 3


@dataclass(frozen=True)
class AtlasVariantsSpec:
    world_dir: str
    label_output: str
    missing_only: bool
    refresh_labels: bool
    quality: str
    atlas_options: Mapping[str, Any] | None = None
    #: The plates to draw, by stem (an author's plate edits); empty is all.
    plates: tuple = ()
    select_changed_labels: bool = False


def run_atlas_variants(handle: JobHandle, spec: AtlasVariantsSpec) -> None:
    from .deferred_atlas import render_saved_atlas_variants
    from .atlas_freshness import (AtlasSourceChanged, label_refresh_finished,
                                  label_refresh_plates, sources)

    world_dir = spec.world_dir
    try:
        attempt = 0
        while True:
            # A label redraw is started by the save that renamed something
            # (studio_routes/jobs.py ``refresh_labels_after_edit``); a second
            # save while it draws changes the names under it. It draws them
            # again with the latest names rather than leave the plates stale.
            attempt += 1
            again = spec.refresh_labels and attempt < LABEL_REFRESH_ATTEMPTS
            source_before = sources(world_dir)
            plates = spec.plates
            if spec.select_changed_labels:
                plates = label_refresh_plates(world_dir)
                if not plates and label_refresh_finished(
                        world_dir, expected=source_before, no_matching_names=True):
                    handle.complete(Text("The changed names did not appear on any drawn atlas plate."))
                    return
                if not plates:
                    if again:
                        continue
                    raise AtlasSourceChanged('The saved names changed again while choosing sheets.')
            try:
                # Drawn in the background: each report is also where the
                # plates pause for a search or build the author starts
                # meanwhile (jobs.YIELDING_KINDS).
                result = render_saved_atlas_variants(
                    world_dir, label_output=spec.label_output,
                    missing_only=spec.missing_only,
                    progress_callback=handle.yielding_progress,
                    stop_callback=handle.stop_requested, log_callback=handle.log,
                    quality=spec.quality, only=plates,
                    **({"atlas_options": spec.atlas_options}
                       if spec.atlas_options is not None else {}))
            except AtlasSourceChanged:
                if not again or handle.stop_requested():
                    raise
                handle.log("the names changed while the labels were drawn; drawing them again")
                continue
            completed_count = int(result.get("completed_plate_count") or 0)
            requested_count = int(result.get("requested_plate_count") or 0)
            skipped_count = len(result.get("skipped") or [])
            stopped = bool(result.get("stopped"))
            current = source_before == sources(world_dir)
            if again and not stopped and not current:
                handle.log("the names changed while the labels were drawn; drawing them again")
                continue
            refresh_complete = (
                spec.refresh_labels and not stopped
                and not skipped_count
                and completed_count == requested_count
                and current)
            if refresh_complete:
                refresh_complete = label_refresh_finished(world_dir, expected=source_before)
                if again and not refresh_complete:
                    handle.log("the names changed while the labels were drawn; drawing them again")
                    continue
            break
        record_revision(
            world_dir, kind="atlas_render",
            label=("Refreshed atlas labels" if spec.refresh_labels else
                   "Generated selected atlas sheets" if spec.atlas_options is not None else
                   "Created atlas lettering variants"),
            resolved_config=_saved_config(world_dir),
            extra={"atlas_render": result.get("atlas_render"),
                   "label_output": spec.label_output,
                   "missing_only": spec.missing_only,
                   **({"atlas_options": dict(spec.atlas_options)}
                      if spec.atlas_options is not None else {})},
        )
        handle.complete(
            Text("Atlas redraw paused; completed sheets were kept")
            if stopped else
            Text("Atlas labels now match the current canon")
            if refresh_complete else
            Text("Updated {count} atlas plate; {skipped} already complete",
                 count=completed_count, skipped=skipped_count)
            if completed_count == 1 else
            Text("Updated {count} atlas plates; {skipped} already complete",
                 count=completed_count, skipped=skipped_count),
            outputs={"atlas_requested": True,
                     "atlas_render": result.get("atlas_render") or {}})
    except Exception as exc:
        handle.fail(exc, Text("Atlas redraw failed: {error}", error=str(exc)), clear_atlas_phase=True)


@dataclass(frozen=True)
class PdfAtlasSpec:
    world_dir: str
    page: str
    labelled: bool
    edges: str
    refresh: bool = False
    allow_older: bool = False
    expected_fingerprint: str = ""
    colour: str = "srgb"


def run_pdf_atlas(handle: JobHandle, spec: PdfAtlasSpec) -> None:
    """Refresh and bind one reviewed edition, with cancellable publication."""
    from .pdf_atlas import atlas_plan, export_pdf_atlas
    from .atlas_freshness import AtlasSourceChanged, AtlasNeedsReview, sources
    from .deferred_atlas import render_saved_atlas_variants, render_deferred_atlas

    try:
        plan = atlas_plan(
            spec.world_dir, page=spec.page, labelled=spec.labelled,
            edges=spec.edges, colour=spec.colour, allow_older=spec.allow_older)
        if (spec.expected_fingerprint
                and plan["source_fingerprint"] != spec.expected_fingerprint):
            raise AtlasSourceChanged(
                "The world changed after the export review. "
                "Read the plan again and retry.")
        handle.cancel()
        if spec.refresh:
            source_before = sources(spec.world_dir)
            label_output = "named" if spec.labelled else "unlabelled"
            has_saved = bool((read_json(os.path.join(
                spec.world_dir, "world_summary.json"), {}) or {}).get("atlas_plates"))
            has_deferred = bool(plan["freshness"]["not_drawn"])
            saved_share = 0.375 if has_deferred else 0.75
            if has_saved:
                result = render_saved_atlas_variants(
                    spec.world_dir, label_output=label_output, missing_only=False,
                    progress_callback=lambda fraction, message: handle.progress(
                        fraction * saved_share, message),
                    stop_callback=handle.stop_requested, log_callback=handle.log)
                if result.get("stopped"):
                    raise GenerationCancelled("Atlas refresh stopped before binding.")
                completed = int(result.get("completed_plate_count") or 0)
                requested = int(result.get("requested_plate_count") or 0)
                if not requested or completed != requested or result.get("skipped"):
                    raise AtlasNeedsReview(
                        "Some sheets could not be refreshed. Their saved editions "
                        "were kept; review and retry.")
            if has_deferred:
                offset = saved_share if has_saved else 0
                result = render_deferred_atlas(
                    spec.world_dir, label_output=label_output,
                    progress_callback=lambda fraction, message: handle.progress(
                        offset + fraction * (0.75 - offset), message),
                    stop_callback=handle.stop_requested, log_callback=handle.log)
                handle.cancel()
                if result.get("deferred"):
                    raise AtlasNeedsReview(
                        "Some sheets could not be drawn. Their saved editions "
                        "were kept; review and retry.")
            handle.cancel()
            if source_before != sources(spec.world_dir):
                raise AtlasSourceChanged(
                    "The saved world changed during refresh. Review and retry.")
            if spec.labelled:
                update_manifest(spec.world_dir, {"health": {
                    "maps_stale": False,
                    "reason": "Atlas labels match the current saved names.",
                }})
        handle.progress(
            0.75 if spec.refresh else 0, Text("Binding the reviewed atlas…"))
        result = export_pdf_atlas(
            spec.world_dir, page=spec.page, labelled=spec.labelled, edges=spec.edges,
            colour=spec.colour, allow_older=spec.allow_older, stop=handle.cancel,
            progress=lambda fraction, message: handle.progress(
                (0.75 + 0.25 * fraction) if spec.refresh else fraction, message))
        handle.complete(Text("Atlas PDF ready to download"), outputs={
            "atlas_pdf": {
                "file": os.path.basename(result["path"]),
                "bytes": result["bytes"],
                "source_fingerprint": result["source_fingerprint"],
                "edition": result["edition"],
            },
        })
    except GenerationCancelled as exc:
        handle.cancelled(
            exc, Text("Atlas export stopped; the previous PDF was kept."),
            "[cancelled] Atlas export stopped at a safe boundary.")
    except Exception as exc:
        handle.fail(exc, Text("Atlas export failed: {error}", error=str(exc)))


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
            handle.complete(Text("Player atlas paused; the plates already drawn are kept for next time"),
                            outputs=outputs)
            return
        # Binding is quick, and proves the book can be made before the
        # author is offered it.
        export(spec.world_dir, spec.campaign_id, allow_partial=True)
        handle.log("bound the player atlas")
        handle.complete(
            (Text("Player atlas ready without {count} plate that did not fit in memory", count=1)
             if len(deferred) == 1 else
             Text("Player atlas ready without {count} plates that did not fit in memory",
                  count=len(deferred)))
            if deferred else Text("Player atlas ready"),
            outputs=outputs)
    except GenerationCancelled as exc:
        handle.cancelled(exc, Text("Player atlas stopped; the plates already drawn are kept for next time"),
                         "[cancelled] The player atlas stopped between plates.")
    except Exception as exc:
        handle.fail(exc, Text("Player atlas failed: {error}", error=str(exc)))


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
        record_revision(
            world_dir, kind="atlas_render",
            label="Created no-label world plate",
            resolved_config=_saved_config(world_dir),
            extra={"atlas_render": result.get("atlas_render")},
        )
        handle.complete(
            Text("The no-label world plate is ready"),
            outputs={"atlas_requested": True,
                     "atlas_render": result.get("atlas_render") or {}},
            clear_atlas_phase=False)
    except Exception as exc:
        handle.fail(exc, Text("No-label plate failed: {error}", error=str(exc)))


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
        record_revision(
            world_dir, kind="city_plans",
            label=Text("Drew {count} city plans", count=count) if count != 1 else Text("Drew 1 city plan"),
            resolved_config=_saved_config(world_dir),
            extra={"city_plans": count},
        )
        handle.complete(
            Text("{count} city plans are ready", count=count) if count != 1
            else Text("{count} city plan is ready", count=count),
            outputs={"city_plans": result.get("city_plans") or []},
            clear_atlas_phase=False)
    except Exception as exc:
        handle.fail(exc, Text("City plans failed: {error}", error=str(exc)))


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
        record_revision(
            world_dir, kind="living_history",
            label=Text("Ran {span} years of Living History", span=span),
            resolved_config=_saved_config(world_dir),
            extra={"living_history": {"events": result.get("events"), "key": result.get("key")}},
        )
        handle.complete(
            Text("{span} years of history: {events} events, {realms} realms standing", span=span,
                 events=result.get('events', 0), realms=result.get('realms_alive', 0)),
            outputs={"living_history": {key: result.get(key) for key in (
                "events", "kinds", "realms_alive", "realms_total", "health", "pins", "chronicle", "timings")}},
            clear_atlas_phase=False)
    except (Stopped, GenerationCancelled) as exc:
        handle.cancelled(exc, Text("History stopped; run it again with the same settings to carry on from the last "
                                   "checkpoint."), "[cancelled] Living History stopped by the author")
    except Exception as exc:
        handle.fail(exc, Text("History failed: {error}", error=str(exc)))


@dataclass(frozen=True)
class DeferredAtlasSpec:
    world_dir: str
    quality: str
    label_output: str
    region_plates: str = ""
    region_frame: str = ""
    region_outline: bool | None = None
    only_plate: str = ""


def run_deferred_atlas(handle: JobHandle, spec: DeferredAtlasSpec) -> None:
    from .deferred_atlas import render_deferred_atlas

    world_dir = spec.world_dir
    try:
        result = render_deferred_atlas(
            world_dir, progress_callback=handle.yielding_progress,
            stop_callback=handle.stop_requested, log_callback=handle.log,
            quality=spec.quality, label_output=spec.label_output,
            region_plates=spec.region_plates, region_frame=spec.region_frame,
            region_outline=spec.region_outline, only_plate=spec.only_plate)
        remaining = len(result.get("deferred") or [])
        completed_count = int(result.get("completed_plate_count") or 0)
        handle.log(
            f"rendered {completed_count} deferred plate"
            f"{'s' if completed_count != 1 else ''}; "
            f"{remaining} remaining")
        record_revision(
            world_dir, kind="atlas_render",
            label="Rendered deferred atlas plates",
            resolved_config=_saved_config(world_dir),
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
                handle.update(current_step=Text("Binding the Atlas Edition"))
                edition = bind(world_dir, wanted,
                               (recipe.get("atlas_options") or {}).get("label_output"),
                               log=handle.log)
        handle.complete(
            Text("CartoVox paused with {remaining} plates remaining", remaining=remaining)
            if remaining else Text("All requested atlas plates are ready"),
            outputs={"atlas_requested": True,
                     "atlas_render": result.get("atlas_render") or {},
                     "atlas_edition": edition})
    except Exception as exc:
        handle.fail(exc, Text("Deferred atlas failed: {error}", error=str(exc)),
                    clear_atlas_phase=True)
