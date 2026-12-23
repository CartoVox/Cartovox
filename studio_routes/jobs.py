"""Background-job POST adapters: validate, then hand a launch to the registry.

Every adapter here answers synchronously with the same status semantics the
compatibility dispatcher used, and delegates the long-running body to
the generation, saved-world and atlas runners through
:class:`world.jobs.JobLaunch`. The registry
decides whether the job starts now or waits behind conflicting high-memory
work; the adapter never touches a thread.
"""

from __future__ import annotations

from world.build_process import BuildTask

import base64
import binascii
from collections.abc import Callable, Mapping
from functools import partial
from dataclasses import dataclass
import hashlib
import io
import math
import os
import re
import threading
from typing import Any, Optional
from uuid import uuid4

import numpy as np
from PIL import Image

from studio_routes.actions import number_field, referenced_world_source
from studio_routes.animation_exports import post_animation
from studio_routes.job_costs import precheck
from studio_routes.large_maps import post_large_map_export
from studio_routes.seasonal_plates import post_seasonal_plates_export
from studio_routes.web_exports import post_web_export
from studio_routes.parsers import JsonResponse
from studio_routes.request import resolve_world_directory
from studio_routes.world_actions import render_studio_plan
from studio_routes.world_setup import apply_setup
from world import atlas_job_runners, render_job_runner, world_update_job_runners
from world import job_runners
from world.config import SETTING_CHOICES
from world.generation_preflight import saved_world_estimate_bytes, tier_estimate_bytes
from world.generation_quality import normalise_tier
from world.jobs import LIGHT_MEMORY, JobLaunch
from world.manager import create_world_identity, saved_world_seed
from world.manifest import check_revision, load_manifest, read_json
from world.plates import region_framing_choice
from world.ui_text import Text, error_body, sidecars


Body = Mapping[str, Any]
Context = Mapping[str, Callable[..., Any]]
Launcher = Callable[[JobLaunch], tuple[dict[str, Any], int]]
JobAdapter = Callable[[str, str, Body, Context], JsonResponse]

NO_SEED_ERROR = {
    **error_body(Text("This world does not record the seed it was built with, so its plates cannot be "
                      "redrawn from it.")),
    "reason": "no_seed",
}
LABEL_OUTPUT_ERROR = {
    **error_body(Text("Atlas lettering must be labeled, no labels, or both"))}
ATLAS_MEMORY_FALLBACK_BYTES = 4 * 1024 ** 3


@dataclass(frozen=True)
class JobRoute:
    """One background-job POST rooted at a validated saved world, or global."""

    pattern: str
    expression: re.Pattern[str]
    adapter: JobAdapter
    requires_world: bool = True


def _world_route(pattern: str, suffix: str, adapter: JobAdapter) -> JobRoute:
    return JobRoute(
        pattern, re.compile(rf"^/api/worlds/(?P<world_id>[^/]+)/{suffix}$"),
        adapter)


def _context(context: Context, name: str) -> Callable[..., Any]:
    callback = context.get(name)
    if callback is None:
        raise RuntimeError(f"Job route lacks context {name}")
    return callback


def atlas_source_missing_response(world_dir: str) -> dict[str, Any] | None:
    """The precondition every later-plate route shares, checked up front."""
    if os.path.isfile(os.path.join(world_dir, "atlas_source.json")):
        return None
    return {
        **error_body(Text("This world predates deferred-atlas sources; re-simulate it once to enable later "
                          "plate rendering")),
        "reason": "no_atlas_source",
    }


def atlas_memory_estimate(world_dir: str) -> int | None:
    """The recorded peak plate memory for this world, if a run measured it."""
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    memory = (summary.get("atlas_render") or {}).get("memory") or {}
    try:
        peak = int(memory.get("peak_bytes") or 0)
    except (TypeError, ValueError):
        peak = 0
    return peak or ATLAS_MEMORY_FALLBACK_BYTES


def _launch(context: Context, spec: JobLaunch) -> JsonResponse:
    payload, status = _context(context, "launch")(spec)
    return JsonResponse(payload, status)


def _generation_conflict(other_id: str, job: Mapping[str, Any]) -> dict[str, Any]:
    # The error and the running step beside their messages (world/ui_text.py).
    return sidecars({
        "error": Text("CartoVox builds one world at a time. {world} is still running — wait for it "
                      "to finish, or cancel it first.", world=other_id),
        "world_id": other_id,
        "current_step": job.get("current_step"),
        "progress": job.get("progress"),
        "status": "generation_in_progress",
    })


def _project_conflict(world_id: str) -> dict[str, Any]:
    return {
        **error_body(Text("This project already has a job running. Wait for it to finish or cancel it first.")),
        "world_id": world_id,
        "status": "generation_in_progress",
    }


def _held_world_refusal(world_dir: str) -> JsonResponse | None:
    """A world holding its features only redraws them; a settings change is
    refused here rather than failing later as a simulation."""
    from world.world_reproduction import HELD, enabled
    if enabled(world_dir):
        return JsonResponse({"error": HELD, "reason": "held_world"}, 409)
    return None


# ---------------------------------------------------------------------------
# Later atlas plates
# ---------------------------------------------------------------------------

def post_pdf_atlas(world_id: str, world_dir: str, body: Body,
                   context: Context) -> JsonResponse:
    from world.pdf_atlas import atlas_plan, DEFAULT_COLOUR, DEFAULT_PAGE, DEFAULT_EDGES
    from world.atlas_freshness import AtlasNeedsReview
    try:
        page = str(body.get("page") or DEFAULT_PAGE)
        edges = str(body.get("edges") or DEFAULT_EDGES)
        colour = str(body.get("colour") or DEFAULT_COLOUR)
        labelled = body.get("labels", "named") != "unlabelled"
        refresh, older = bool(body.get("refresh")), bool(body.get("allow_older"))
        if refresh and older:
            raise ValueError("Choose refresh or saved sheets, not both.")
        plan = atlas_plan(
            world_dir, page=page, labelled=labelled, edges=edges, colour=colour,
            allow_older=older)
        # A region world's sheets are drawn as they are bound, never refreshed.
        refresh = refresh and plan.get("region_book") is None
        if colour == "cmyk" and not plan["cmyk_available"]:
            from world.pdf_cmyk import UNAVAILABLE
            return JsonResponse({"error": UNAVAILABLE, "reason": "cmyk_unavailable"}, 409)
        if not plan["ready"] and not refresh:
            raise AtlasNeedsReview(plan["freshness"]["message"])
        if refresh and not os.path.isfile(os.path.join(world_dir, "atlas_source.json")):
            return JsonResponse(atlas_source_missing_response(world_dir), 409)
        fingerprint = str(body.get("source_fingerprint") or "")
        if fingerprint and fingerprint != plan["source_fingerprint"]:
            return JsonResponse(error_body(Text("The saved world changed after review. Read the plan again "
                                                "and retry.")), 409)
    except AtlasNeedsReview as exc:
        return JsonResponse({**error_body(exc), "reason": "atlas_needs_review"}, 409)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    manifest = load_manifest(world_dir) or {}
    spec = atlas_job_runners.PdfAtlasSpec(
        world_dir, page, labelled, edges, refresh, older, fingerprint, colour)
    return _launch(context, JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line="Preparing the reviewed atlas edition", first_step=Text("Reading atlas freshness…"),
        runner=lambda handle: atlas_job_runners.run_pdf_atlas(handle, spec),
        kind="atlas_pdf", cancellable=True, world_dir=world_dir,
        memory_estimate_bytes=(atlas_memory_estimate(world_dir) if refresh
                               else max(512 * 1024**2, plan["source_bytes"] * 4))))

def _atlas_preconditions(world_dir: str
                         ) -> tuple[int | None, str | None, JsonResponse | None]:
    blocked = atlas_source_missing_response(world_dir)
    if blocked:
        return None, None, JsonResponse(blocked, 409)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return None, None, JsonResponse(dict(NO_SEED_ERROR), 409)
    manifest = load_manifest(world_dir) or {}
    return seed, str(manifest.get("preset") or "balanced"), None


def post_atlas_render_variants(world_id: str, world_dir: str, body: Body,
                               context: Context) -> JsonResponse:
    seed, preset, error = _atlas_preconditions(world_dir)
    if error is not None:
        return error
    refresh_labels = bool(body.get("refresh_labels"))
    if refresh_labels:
        running = _running_label_refresh(world_id)
        if running is not None:
            # The save that renamed something started this redraw already
            # (refresh_labels_after_edit); the page follows it.
            return JsonResponse({"status": running, "world_id": world_id})
    label_output = ("named" if refresh_labels else str(
        body.get("label_output") or "both").strip().lower())
    if label_output not in ("named", "unlabelled", "both"):
        return JsonResponse(dict(LABEL_OUTPUT_ERROR), 400)
    missing_only = bool(body.get("missing_only")) and not refresh_labels
    # The plates an author's plate edits changed (world/atlas_plate_edits.py),
    # drawn again in both letterings; empty draws every plate.
    only = body.get("plates") or ()
    if not isinstance(only, (list, tuple)) or not all(isinstance(stem, str) for stem in only):
        return JsonResponse(error_body(Text("Name the plates to draw as a list")), 400)
    retry_quality = ("draft" if str(
        body.get("quality") or "").lower() == "draft" else "")
    atlas_options = None
    if "atlas_options" in body:
        if not isinstance(body["atlas_options"], dict):
            return JsonResponse({"error": "Atlas options must be an object"}, 400)
        atlas_options, error = _atlas_options(body)
        if error is not None:
            return error
        if not any(atlas_options[key] for key in ("include_world", "include_continents", "include_regions")):
            return JsonResponse(error_body(Text("Choose at least one atlas sheet type")), 400)
    spec = atlas_job_runners.AtlasVariantsSpec(
        world_dir, label_output, missing_only, refresh_labels, retry_quality, atlas_options,
        tuple(only), refresh_labels and bool(context.get("select_changed_labels")))
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] redrawing atlas variants for {world_id}",
        first_step=Text("Loading the saved atlas source…"),
        runner=lambda handle: atlas_job_runners.run_atlas_variants(handle, spec),
        kind="atlas_variants", cancellable=True, world_dir=world_dir,
        memory_estimate_bytes=atlas_memory_estimate(world_dir)))


def _running_label_refresh(world_id: str) -> str | None:
    """``running`` or ``queued`` when a label redraw of this world is under way."""
    from world.jobs import REGISTRY
    job = REGISTRY.describe(world_id) or {}
    if job.get("kind") == "atlas_variants" and job.get("status") in ("running", "queued"):
        return str(job["status"])
    return None


def labels_changed_stamp(world_dir: str) -> Any:
    """When a save last changed the names drawn on this world's plates
    (world/lore_override.py ``reapply_to_world``), or None."""
    return ((load_manifest(world_dir) or {}).get("health") or {}).get("labels_changed")


def refresh_labels_after_edit(world_id: str, world_dir: str, before: Any,
                              context: Context) -> str | None:
    """Start the label redraw a rename asks for, on the server.

    The page used to start it once the save had answered and the world had
    been read again, so a window closed a few seconds after a rename never
    started it, and the plates kept the old names until the author found
    Refresh atlas labels. A save that moves the stamp starts the job here;
    one made while a redraw runs is drawn by it (run_atlas_variants draws
    again when the names change under it).

    A rename of the world itself moves its folder to the new name
    (world/world_move.py ``follow_name``) before this runs; the redraw
    follows it there, under the world's new id. The returned id lets the
    editor observe that job without asking for another redraw.
    """
    if not os.path.isdir(world_dir):
        from world.world_move import resolve_alias
        root, old_id = os.path.split(os.path.normpath(world_dir))
        moved_to = resolve_alias(root, old_id)
        if moved_to is None:
            return None
        world_id, world_dir = moved_to, os.path.join(root, moved_to)
    after = labels_changed_stamp(world_dir)
    if after is None or after == before:
        return None
    if _running_label_refresh(world_id) is not None:
        return world_id
    from world.atlas_freshness import label_refresh_finished, label_refresh_plates, sources

    source = sources(world_dir)
    plates = label_refresh_plates(world_dir)
    if not plates:
        label_refresh_finished(world_dir, expected=source, no_matching_names=True)
        return None
    response = post_atlas_render_variants(
        world_id, world_dir, {"refresh_labels": True, "plates": plates},
        {**context, "select_changed_labels": True})
    return world_id if response.status in (200, 202) else None


def post_player_atlas_render(world_id: str, world_dir: str, body: Body,
                             context: Context) -> JsonResponse:
    """Draw one campaign's player atlas in the background, as the author's is."""
    from world.player_handout import _campaign
    from world.region_share import home_map
    region = home_map(world_dir) is not None
    if region:
        # Its sheets are drawn from the region map, not the planet's source.
        manifest = load_manifest(world_dir) or {}
        seed, preset = manifest.get("seed"), str(manifest.get("preset") or "balanced")
    else:
        seed, preset, error = _atlas_preconditions(world_dir)
        if error is not None:
            return error
    try:
        campaign = _campaign(world_dir, str(body.get("campaign") or "") or None)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    # Plates already drawn under the same rules need no job: the page binds
    # and downloads them at once.
    from world.player_atlas import current_record
    if current_record(world_dir, campaign)["state"] == "complete":
        return JsonResponse({"status": "ready", "world_id": world_id, "campaign": campaign["id"]})
    spec = atlas_job_runners.PlayerAtlasSpec(world_dir, str(campaign["id"]))
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] drawing the player atlas for {world_id}",
        first_step=Text("Reading what the players know…"),
        runner=lambda handle: atlas_job_runners.run_player_atlas(handle, spec),
        kind="player_atlas", cancellable=True, world_dir=world_dir,
        memory_estimate_bytes=1024**3 if region else atlas_memory_estimate(world_dir)))


def post_atlas_render_unlabelled(world_id: str, world_dir: str, _body: Body,
                                 context: Context) -> JsonResponse:
    seed, preset, error = _atlas_preconditions(world_dir)
    if error is not None:
        return error
    spec = atlas_job_runners.UnlabelledPlateSpec(world_dir)
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=(f"[   0.0s] creating the no-label world plate for "
                    f"{world_id}"),
        first_step=Text("Loading the saved atlas source…"),
        runner=lambda handle: atlas_job_runners.run_unlabelled_plate(handle, spec),
        kind="atlas_unlabelled", cancellable=False, world_dir=world_dir,
        memory_estimate_bytes=atlas_memory_estimate(world_dir)))


def post_atlas_render_deferred(world_id: str, world_dir: str, body: Body,
                               context: Context) -> JsonResponse:
    seed, preset, error = _atlas_preconditions(world_dir)
    if error is not None:
        return error
    # A plate deferred for want of memory would fail identically if it were
    # retried at the size that already failed, so the retry can ask for Draft.
    retry_quality = ("draft" if str(body.get("quality") or "").lower() == "draft"
                     else "")
    label_output = str(body.get("label_output") or "").strip().lower()
    if label_output and label_output not in ("named", "unlabelled", "both"):
        return JsonResponse(dict(LABEL_OUTPUT_ERROR), 400)
    # Whose regions the waiting regional plates are framed on: the author's
    # drawn realms and child maps, or the settlement model's hearths.
    region_plates = str(body.get("region_plates") or "").strip().lower()
    if region_plates and region_plates not in ("mine", "hearths"):
        return JsonResponse({"error": "region_plates must be mine or hearths"}, 400)
    # How those plates are framed: on the whole realm or close on its hearth,
    # and whether the realm's border is drawn (world/plates.py).
    region_frame = str(body.get("region_frame") or "").strip().lower()
    if region_frame and region_frame not in ("whole", "close"):
        return JsonResponse({"error": "region_frame must be whole or close"}, 400)
    region_outline = body.get("region_outline")
    if region_outline is not None and not isinstance(region_outline, bool):
        return JsonResponse({"error": "region_outline must be true or false"}, 400)
    only_plate = body.get("only_plate", "")
    if not isinstance(only_plate, str) or len(only_plate) > 255:
        return JsonResponse(error_body(Text("Plate not found")), 400)
    spec = atlas_job_runners.DeferredAtlasSpec(world_dir, retry_quality, label_output,
                                         region_plates, region_frame, region_outline, only_plate)
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=(f"[   0.0s] resuming deferred atlas plates for {world_id}"
                    + (" at draft quality" if retry_quality else "")),
        first_step=Text("Loading the saved atlas source…"),
        runner=lambda handle: atlas_job_runners.run_deferred_atlas(handle, spec),
        kind="atlas_deferred", cancellable=True, world_dir=world_dir,
        memory_estimate_bytes=atlas_memory_estimate(world_dir)))


def post_city_plans_render(world_id: str, world_dir: str, _body: Body,
                           context: Context) -> JsonResponse:
    """Draw a plan of every capital and seat from the saved fields."""
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return JsonResponse({
            **error_body(Text("This world has no saved numerical fields; re-simulate it once to draw its "
                              "city plans.")),
            "status": "city_plans_unavailable",
        }, 409)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse(dict(NO_SEED_ERROR), 409)
    manifest = load_manifest(world_dir) or {}
    spec = atlas_job_runners.CityPlansSpec(world_dir)
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed,
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] drawing city plans for {world_id}",
        first_step=Text("Reading the saved fields around each city…"),
        runner=lambda handle: atlas_job_runners.run_city_plans(handle, spec),
        kind="city_plans", cancellable=True, world_dir=world_dir,
        memory_class=LIGHT_MEMORY))


# ---------------------------------------------------------------------------
# Continent maps
# ---------------------------------------------------------------------------

def post_continent_generate(world_id: str, world_dir: str, body: Body,
                            context: Context) -> JsonResponse:
    """Build a continent's map at the Standard level in the background
    (world/continent_generation.py). Finished tiles are kept, so a stopped
    or interrupted build carries on where it was."""
    from world.continent_generation import LEVEL
    from world.continents import ContinentsUnavailable, analyse, continent_record, solved_cells
    from world.job_costs import continent_cost, machine_room
    number = str(_context(context, "_path")())
    if not (number.isdigit() and len(number) <= 6):
        return JsonResponse(error_body(Text("A continent is named by its number")), 404)
    level = str((body or {}).get("level") or LEVEL)
    if level != LEVEL:
        return JsonResponse(error_body(Text("Only the Standard level is built for a whole continent")), 400)
    try:
        record = continent_record(world_dir, int(number))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    if record.get("status") == "generated":
        return JsonResponse({"status": "ready", "world_id": world_id,
                             "continent": int(number)})
    manifest = load_manifest(world_dir) or {}
    frame = next(row["frames"][LEVEL] for row in analyse(world_dir)["continents"]
                 if row["number"] == int(number))
    forecast = continent_cost(solved_cells(frame), len(frame.tiles), room=machine_room())
    checked = precheck(body, forecast)
    if checked is not None:
        return checked
    from world.continent_generation import run_job
    return _launch(context, JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] building the map of continent {number} of {world_id}",
        first_step=Text("Reading the world for the continent map…"),
        runner=BuildTask(run_job, world_dir, int(number)),
        kind="continent_map", cancellable=True,
        # No checkpoint in the world's folder: a continent map writes only
        # under continents/, and its record says how far it got.
        world_dir=None,
        memory_estimate_bytes=forecast["peak_bytes"],
        started_response={"continent": int(number)}))


def post_continent_detail(world_id: str, world_dir: str, body: Body,
                          context: Context) -> JsonResponse:
    """Build a continent's finer detail where the author looks
    (world/continent_detail.py): ``level`` fine or finest, ``window`` the
    rows and columns of its Standard frame ``[r0, r1, c0, c1]`` (the whole
    continent when left out), within its disk budget; ``mountains`` true
    builds the ranges, foothills and piedmont of the whole continent (and at
    Finest a collar of Fine round them). ``budget_mb`` keeps a
    new budget first; with ``build`` false nothing more is done. Finished
    tiles are kept, so a stopped build carries on where it was."""
    from world import continent_detail as cd
    from world.continents import ContinentsUnavailable
    number = str(_context(context, "_path")())
    if not (number.isdigit() and len(number) <= 6):
        return JsonResponse(error_body(Text("A continent is named by its number")), 404)
    body = body or {}
    level = str(body.get("level") or "fine")
    if level not in cd.FINER:
        return JsonResponse(error_body(Text("Finer detail is fine or finest")), 400)
    window = body.get("window")
    mountains = body.get("mountains", False)
    if not isinstance(mountains, bool):
        return JsonResponse(error_body(Text("Mountains and foothills is on or off")), 400)
    if mountains:
        # The whole continent's ranges, foothills and piedmont.
        window = None
    asked_tiles = None
    raw_tiles = body.get("tile_ids")
    if raw_tiles is not None:
        if not isinstance(raw_tiles, list) or len(raw_tiles) > 400:
            return JsonResponse(error_body(Text("Choose the coast tiles to rebuild")), 400)
        asked_tiles = []
        for tile_id in raw_tiles:
            if not isinstance(tile_id, str) or not tile_id or len(tile_id) > 80:
                return JsonResponse(error_body(Text("Choose the coast tiles to rebuild")), 400)
            asked_tiles.append(tile_id)
        if not asked_tiles:
            return JsonResponse({**error_body(Text("No tile of this continent lies here to add finer detail to")),
                                 "status": "nothing_here"}, 409)
        window = None
    if window is not None:
        if not (isinstance(window, (list, tuple)) and len(window) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in window)
                and window[0] < window[1] and window[2] < window[3]):
            return JsonResponse({"error": "A window is [r0, r1, c0, c1] of the Standard frame"},
                                400)
        window = [float(v) for v in window]
    try:
        budget = body.get("budget_mb")
        if budget is not None and body.get("estimate_only") is not True:
            cd.set_budget(world_dir, int(number), budget)
        if body.get("build") is False:
            return JsonResponse({"status": "saved", "continent": int(number),
                                 "detail": cd.summary(world_dir, int(number))})
        if cd.standard_stamp(world_dir, int(number)) is None:
            return JsonResponse(error_body(Text("Generate the continent map, or update it, before adding "
                                                "finer detail")), 409)
        planned = cd.plan(world_dir, int(number), level, window,
                          budget_bytes=cd.clean_budget(budget) if budget is not None else None,
                          tile_ids=asked_tiles, mountains=mountains and asked_tiles is None)
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    if not planned["wanted"] and planned.get("mountains"):
        return JsonResponse({**error_body(Text("This continent has no mountains or foothills to add finer detail to")),
                             "status": "nothing_here"}, 409)
    if not planned["wanted"]:
        return JsonResponse({**error_body(Text("No tile of this continent lies here to add finer detail to")), "status": "nothing_here"}, 409)
    if not planned["new"]["fine"] and not planned["new"]["finest"]:
        out = {"world_id": world_id, "continent": int(number), "level": level,
               "left_out": planned["left_out"], "detail": cd.summary(world_dir, int(number))}
        if planned["left_out"]:
            # Nothing more fits the budget the author set.
            return JsonResponse({**out, "status": "over_budget",
                                 **error_body(Text("The finer detail has reached its disk budget"))}, 409)
        return JsonResponse({**out, "status": "ready"})
    from world.job_costs import continent_cost, machine_room

    tiles = len(planned["new"]["fine"]) + len(planned["new"]["finest"])
    # The finer detail plan counts the core cells. Allow for its tile margins.
    forecast = continent_cost(int(sum(planned["cells"].values()) * 1.4), tiles, room=machine_room())
    checked = precheck(body, forecast)
    if checked is not None:
        return checked
    manifest = load_manifest(world_dir) or {}
    return _launch(context, JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] adding {level} detail to continent {number} of {world_id}",
        first_step=Text("Reading the world for the finer detail…"),
        # Successive windows share the continent's prepared world inputs.
        # The detail coordinator keeps them warm. _build_level dispatches
        # the heavy tile work to its own process pool when needed.
        runner=lambda handle: cd.run_job(
            handle, world_dir, int(number), level, window, tile_ids=asked_tiles,
            mountains=mountains and asked_tiles is None),
        kind="continent_detail", cancellable=True,
        # Writes only under continents/<n>/, and its record says how far it got.
        world_dir=None,
        memory_estimate_bytes=forecast["peak_bytes"],
        started_response={"continent": int(number), "level": level, "plan": planned}))


def post_continent_slope_detail(world_id: str, world_dir: str, body: Body,
                                context: Context) -> JsonResponse:
    """Build Ringworld software slope-curve & shoreline-ribbon micro-patches in
    out-of-tree staging and swap atomically with ``detail_prev`` for instant
    rollback."""
    from world import continent_slope_detail as csd
    from world.continents import ContinentsUnavailable

    number = str(_context(context, "_path")())
    if not (number.isdigit() and len(number) <= 6):
        return JsonResponse(error_body(Text("A continent is named by its number")), 404)
    payload = body or {}
    try:
        csd.require_supported_world(world_dir)
        quote = csd.estimate_curve(world_dir, int(number), payload)["estimate"]
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except (KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    if not quote["fits_memory"]:
        return JsonResponse({
            **error_body(Text("This curve needs more memory than is free. Raise the curve on gentle slopes or choose larger finest cells.")),
            "estimate": quote,
        }, 409)
    if not quote["fits_budget"]:
        return JsonResponse({
            **error_body(Text("This curve needs more disk than the continent's budget. Raise the budget or the curve on gentle slopes.")),
            "estimate": quote,
        }, 409)
    config = {
        "knots": quote["knots"],
        "max_per": quote["max_per"],
        "shoreline_enabled": quote["shoreline_enabled"],
        "shoreline_per": quote["shoreline_per"],
        "rivers_enabled": quote.get("rivers_enabled", True),
        "rivers_per": quote.get("rivers_per", 8),
        "keep_existing_base": quote["keep_existing_base"],
        "budget_bytes": quote["budget_bytes"],
    }
    manifest = load_manifest(world_dir) or {}
    return _launch(context, JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] building slope detail curve for continent {number} of {world_id}",
        first_step=Text("Measuring the slopes and coasts…"),
        runner=lambda handle, cfg=config, num=int(number): csd.run_job(
            handle, world_dir, num, cfg),
        kind="continent_slope_detail", cancellable=True,
        world_dir=None,
        memory_estimate_bytes=quote["peak_ram_bytes"],
        started_response={"continent": int(number), "estimate": quote}))


def post_world_slope_detail(world_id: str, world_dir: str, body: Body,
                            context: Context) -> JsonResponse:
    """Rebuild a flat world with the Slope Detail Curve: finer ground where
    it is steep, on the coasts and in carved canyons, built on a staged copy
    by the flat world's own pipeline and swapped in; the version it replaced
    is kept in the world's derived cache for Swap with previous
    (world/world_slope_detail.py)."""
    from world import world_reproduction
    from world import world_slope_detail as wsd

    payload = body or {}
    if world_reproduction.enabled(world_dir):
        return JsonResponse({**error_body(Text(world_reproduction.HELD)), "reason": "held_world"}, 409)
    try:
        wsd.require_supported_world(world_dir)
        quote = wsd.estimate_world_curve(world_dir, payload)["estimate"]
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    if not quote["fits_memory"]:
        return JsonResponse({
            **error_body(Text("This curve needs more memory than is free. Raise the curve on gentle slopes or choose larger finest cells.")),
            "estimate": quote,
        }, 409)
    if not quote["fits_budget"]:
        return JsonResponse({
            **error_body(Text("This curve needs more disk than the world map's budget. Raise the curve on gentle slopes or choose larger finest cells.")),
            "estimate": quote,
        }, 409)
    config = {
        "knots": quote["knots"],
        "max_per": quote["max_per"],
        "shoreline_enabled": quote["shoreline_enabled"],
        "shoreline_per": quote["shoreline_per"],
        "rivers_enabled": quote.get("rivers_enabled", True),
        "rivers_per": quote.get("rivers_per", 8),
        "budget_bytes": quote["budget_bytes"],
    }
    manifest = load_manifest(world_dir) or {}
    return _launch(context, JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] rebuilding World Map by slope curve for {world_id}",
        first_step=Text("Copying the world to a staging folder…"),
        runner=lambda handle, cfg=config: wsd.run_world_job(handle, world_dir, cfg),
        # A whole flat rebuild: one at a time with every other build.
        kind="world_slope_detail", cancellable=True,
        world_dir=None, exclusive=True, exclusive_conflict=_generation_conflict,
        memory_estimate_bytes=quote["peak_ram_bytes"],
        started_response={"scope": "world", "estimate": quote}))


def post_region_generate(world_id: str, world_dir: str, body: Body,
                         context: Context) -> JsonResponse:
    """Build a region map at a detail level in the background
    (world/region_generation.py). A level that will not fit this machine's
    disk or memory is refused with its estimate; finished tiles are kept, so
    a stopped build carries on where it was. With ``window`` (rows and
    columns ``[r0, r1, c0, c1]`` of the finest frame of the level open,
    ``from``, Standard by default) a finer level is built only there, within
    the region's finer-detail budget (Finer detail here); ``budget_mb``
    keeps a new budget first, and with ``build`` false nothing more is done."""
    from world.continents import ContinentsUnavailable
    from world.region_maps import LEVEL_ORDER, RegionError, region_record
    rid = str(_context(context, "_path")())
    level = str((body or {}).get("level") or "standard")
    if level not in LEVEL_ORDER:
        return JsonResponse(error_body(Text("Choose standard, high or ultra")), 400)
    if (body or {}).get("window") is not None or (body or {}).get("budget_mb") is not None:
        return _launch_region_window(world_id, world_dir, rid, level, body, context)
    try:
        record = region_record(world_dir, rid)
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except RegionError as exc:
        return JsonResponse(error_body(exc), 400)
    # peoples: settle the region's towns, roads and divisions after its
    # water (a region world's own region always is).
    peoples = (body or {}).get("peoples")
    return _launch_region_level(world_id, world_dir, rid, level, record, context,
                                peoples=None if peoples is None else bool(peoples), body=body)


def _launch_region_window(world_id: str, world_dir: str, rid: str, level: str, body: Body,
                          context: Context) -> JsonResponse:
    """Finer detail here on a region map: ``level`` built under ``window``
    of the open level's finest frame (world/region_generation.py
    ``plan_window``), or the region's finer-detail budget kept."""
    from world import region_generation as rg
    from world import region_maps as rm
    from world.continents import ContinentsUnavailable
    from world.disc_worlds import disc_of
    base = str(body.get("from") or "standard")
    window = body.get("window")
    try:
        if body.get("budget_mb") is not None:
            rg.set_budget(world_dir, rid, body.get("budget_mb"))
        if body.get("build") is False or window is None:
            return JsonResponse({"status": "saved", "region": rid,
                                 "budget_bytes": rg.budget_bytes(world_dir, rid),
                                 "disk_bytes": rg.finer_disk_bytes(world_dir, rid)})
        if base not in rm.LEVEL_ORDER or rm.LEVEL_ORDER.index(level) \
                <= rm.LEVEL_ORDER.index(base):
            return JsonResponse(error_body(Text("Finer detail is a level finer than the one open")),
                                400)
        if not (isinstance(window, (list, tuple)) and len(window) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                        for v in window)
                and window[0] < window[1] and window[2] < window[3]):
            return JsonResponse({"error": "A window is [r0, r1, c0, c1] of the open level's "
                                          "frame"}, 400)
        spec = rm.read_spec(world_dir, rid)
        grid = rm.world_grid(world_dir)
        finest = rm.plan_level(world_dir, spec, base, grid)["steps"][-1]
        window_km = rm.cells_to_km(finest, [float(v) for v in window])
        asked = rg.plan_window(world_dir, rid, level, window_km)
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except (rm.RegionError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    out = {"world_id": world_id, "region": rid, "level": level,
           "window": {k: v for k, v in asked.items() if k != "steps"}}
    if not asked["wanted"]:
        return JsonResponse({**out, "status": "nothing_here",
                             **error_body(Text("No tile of this region lies here to add finer detail to"))},
                            409)
    if not asked["chosen"]:
        return JsonResponse({**out, "status": "over_budget",
                             **error_body(Text("The finer detail has reached its disk budget"))}, 409)
    if not asked["new"]:
        return JsonResponse({**out, "status": "ready"})
    estimate = rm.estimate(asked["steps"], rm.machine_room(world_dir))
    checked = _region_check(body, estimate, out)
    if checked is not None:
        return checked
    manifest = load_manifest(world_dir) or {}
    return _launch(context, JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] adding {level} detail to region map {rid} of {world_id}",
        first_step=Text("Reading the world for the finer detail…"),
        runner=BuildTask(rg.run_job, world_dir, rid, level, window=window_km),
        kind="region_map", cancellable=True,
        subject="disc" if disc_of(world_dir) is not None else "region",
        # Writes only under regions/, and its build record says how far it got.
        world_dir=None,
        memory_estimate_bytes=int(estimate["peak_bytes"]),
        started_response={**out, "estimate": estimate}))


def _region_check(body, estimate, fields):
    refusal = estimate.get("refusal")
    if refusal and refusal["reason"] == "disk":
        return JsonResponse({**fields, "error": refusal["message"], "refused": True,
                             "estimate": estimate}, 409)
    checked = precheck(body, estimate["cost"])
    if checked is not None:
        return JsonResponse({**fields, **checked.body, "estimate": estimate}, checked.status)
    return None


def _launch_region_level(world_id: str, world_dir: str, rid: str, level: str,
                         record: Mapping[str, Any], context: Context,
                         peoples: Optional[bool] = None, body: Body = None) -> JsonResponse:
    """Start building a region map's level, refuse it with its estimate, or
    say it is ready."""
    from world import region_peoples as rp
    chosen = record["levels"][level]
    # An explicit rebuild of a finished level puts that level in the regions'
    # Trash and builds it again. A plain request for a level that is already
    # current still answers ready and starts nothing.
    if (body or {}).get("replace") is True and chosen.get("status") == "generated":
        from world.region_generation import delete as discard_level
        from world.region_maps import region_record
        discard_level(world_dir, rid, level)
        record = region_record(world_dir, rid)
        chosen = record["levels"][level]
    settle = rp.wanted(world_dir, rid) if peoples is None else peoples
    if chosen.get("status") == "generated" and (
            not settle or rp.status(world_dir, rid, level) == "fresh"):
        return JsonResponse({"status": "ready", "world_id": world_id, "region": rid,
                             "level": level})
    estimate = chosen["estimate"]
    checked = _region_check(body, estimate, {"region": rid, "level": level})
    if checked is not None:
        return checked
    manifest = load_manifest(world_dir) or {}
    from world.disc_worlds import disc_of
    from world.region_generation import run_job
    subject = "disc" if disc_of(world_dir) is not None else "region"
    return _launch(context, JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] building {subject} map {rid} of {world_id} at {level}",
        first_step=(Text("Reading the world for the disc map…") if subject == "disc"
                    else Text("Reading the world for the region map…")),
        runner=BuildTask(run_job, world_dir, rid, level, peoples=settle),
        kind="region_map", cancellable=True, subject=subject,
        # No checkpoint in the world's folder: a region map writes only
        # under regions/, and its build record says how far it got.
        world_dir=None,
        memory_estimate_bytes=int(estimate["peak_bytes"]),
        started_response={"region": rid, "level": level, "estimate": estimate}))


def post_region_world_host(body: Body, context: Context) -> JsonResponse:
    """Build a region world's host planet (world/region_worlds.py): a Sketch
    world, or Quick for a large region, from the region's own choices and
    brief, on the planet chosen, with the star and orbit the author set, with
    the atlas off. Its manifest says it is a region world from the start; the
    region is chosen once it is built."""
    from world import disc_worlds as dw
    from world import region_worlds as rw
    disc = None
    try:
        if body.get("shape") == "disc":
            # A disc world's globe: sized and shaped so its cap is the disc.
            disc = dw.clean_disc(body)
            size = dw.region_size(disc)
        else:
            size = rw.clean_size(body)
        level = str(body.get("level") or "standard")
        record = rw.host_record(size, level, body.get("brief"), body.get("latitude_band"),
                                body.get("choices"), body.get("orbit"), disc=disc)
        flat = None
        if body.get("shape") == "flat" and disc is None:
            # A region of a flat world (docs/design/flat-worlds.md section 14):
            # its host is a flat sheet that holds the region.
            from .flat_worlds import region_host_settings
            flat = region_host_settings(body, size)
            record["shape"] = "flat"
        rw.read_aim(body.get("brief"), body.get("latitude_band"), body.get("choices"))
        planet = rw.clean_planet(body.get("choices"))
        orbit = rw.clean_orbit(body.get("orbit"))
    except (rw.RegionWorldError, dw.DiscWorldError) as exc:
        return JsonResponse(error_body(exc), 400)
    from world.job_costs import cost, machine_room

    tier = dw.host_tier(disc) if disc else rw.host_tier(size)
    peak = tier_estimate_bytes(tier)
    forecast = cost(peak, rw.host_seconds(tier), room=machine_room(),
                    fallback=Text("Choose a smaller region or free some memory."))
    checked = precheck(body, forecast)
    if checked is not None:
        return checked
    # The planet searched before the brief changed, and any the author left,
    # go: a host planet is never a world of its own.
    from world.manager import rebuild_index
    replaces = body.get("replaces")
    shapes = body.get("workshop_shapes")
    if shapes is not None:
        from world.workshop_shape import validate_hosts
        try:
            host_seed = validate_hosts(shapes, str(_context(context, "worlds_root")()),
                                       body.get("shape_host"), disc)
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
            return JsonResponse({"error": "source"}, 400)
    elif rw.discard_hosts(str(_context(context, "worlds_root")()),
                        replaces=replaces if isinstance(replaces, str) else None):
        rebuild_index()
    seed = body.get("seed")
    if not isinstance(seed, int) or isinstance(seed, bool):
        import secrets
        seed = secrets.randbelow(2 ** 31)
    request = {"seed": seed, "preset": "balanced", "atlas": False,
               "tier": tier,
               "brief": rw.host_brief(body.get("brief"), body.get("choices")),
               "planet_profile": planet}
    # The author's own star and orbit win last, as Create's Advanced
    # changes do; none set leaves the request as it always was. A disc's
    # shape and globe win over them.
    if orbit or disc:
        request["overrides"] = {**dict(orbit or {}), **(dw.host_overrides(disc) if disc else {})}
    if flat:
        request["overrides"] = {**request.get("overrides", {}), **flat}
    name = body.get("name")
    if isinstance(name, str) and name.strip():
        request["name"] = name
    if shapes:
        request["seed"] = host_seed
        return post_generate(request, context, manifest_extras={rw.MANIFEST_KEY: record}, workshop_shapes=shapes)
    return post_generate(request, context, manifest_extras={rw.MANIFEST_KEY: record})


def post_region_world_build(world_id: str, world_dir: str, body: Body,
                            context: Context) -> JsonResponse:
    """Make the chosen window of a region world's host planet its home map:
    frame it as a region map, keep the choice in the manifest, and build it
    at the chosen level through the region map job."""
    from world import region_worlds as rw
    from world.continents import ContinentsUnavailable
    from world.region_maps import LEVEL_ORDER, RegionError, create_region
    record = (load_manifest(world_dir) or {}).get(rw.MANIFEST_KEY)
    if not isinstance(record, Mapping):
        return JsonResponse(error_body(Text("This world is not a region world")), 409)
    try:
        size = rw.clean_size(body if body.get("width") or body.get("size")
                             else record.get("size") or {})
        rw.clean_choices(body.get("choices"))
        lat, lon = float(body.get("lat")), float(body.get("lon"))
    except rw.RegionWorldError as exc:
        return JsonResponse(error_body(exc), 400)
    except (TypeError, ValueError):
        return JsonResponse(error_body(Text("Choose the region's centre")), 400)
    level = str(body.get("level") or record.get("level") or "standard")
    if level not in LEVEL_ORDER:
        return JsonResponse(error_body(Text("Choose standard, high or ultra")), 400)
    extent = {"kind": "centre", "lat": lat, "lon": lon, "width": size["width"],
              "height": size["height"], "unit": size["unit"]}
    if record.get("real_earth") and isinstance(record.get("earth_extent"), Mapping):
        extent = record["earth_extent"]
        size = record["size"]
        if extent["kind"] == "rectangle":
            lat = (extent["south"] + extent["north"]) / 2
            lon = (extent["west"] + extent["east"]) / 2
        else:
            lat, lon = extent["lat"], extent["lon"]
    if isinstance(record.get("disc"), Mapping):
        # A disc world's region is always its globe's cap round the pole.
        # Its Edge is drawn, not built: the one chosen now is kept.
        from world.disc_worlds import EDGES
        from world.disc_worlds import extent as disc_extent
        extent = disc_extent(record["disc"])
        lat, lon = 90.0, 0.0
        asked = body.get("disc") if isinstance(body.get("disc"), Mapping) else {}
        if (body.get("estimate_only") is not True and asked.get("edge") in EDGES
                and asked["edge"] != record["disc"].get("edge")):
            from world.manifest import update_manifest
            update_manifest(world_dir, {rw.MANIFEST_KEY: {
                **record, "disc": {**record["disc"], "edge": asked["edge"]}}})
    name = body.get("name") if isinstance(body.get("name"), str) and body["name"].strip() \
        else (load_manifest(world_dir) or {}).get("name")
    # A region from the author's own map: the drawing its candidates were
    # read from (world/region_drawing.py), and the version chosen.
    drawing = drawn = None
    if body.get("drawing") is not None:
        from world import region_drawing as rd
        number = body.get("variant", 0)
        if isinstance(number, bool) or not isinstance(number, int) \
                or not 0 <= number < len(rd.CHARACTERS):
            return JsonResponse(error_body(Text("Choose one of the versions")), 400)
        try:
            sheet = rd.load(rd.base_path(world_dir, str(body["drawing"])))
            peak = rd.peak_for(rd.place_peak(world_dir, size, lat, lon), number, sheet)
            drawing = rd.variant(sheet, number, width_km=size["width_km"],
                                 height_km=size["height_km"], peak_m=peak)
        except (rd.DrawingError, FileNotFoundError, OSError, KeyError):
            return JsonResponse(error_body(Text("Read the map's versions again: its drawing is no longer "
                                                "here")), 409)
        drawn = {"drawing": drawing["base"], "variant": number,
                 "character": drawing["character"], "towns": len(drawing.get("cities") or [])}
    back = None
    try:
        made = create_region(world_dir, extent, name, drawing=drawing,
                             dry_run=body.get("estimate_only") is True)
        if body.get("estimate_only") is True:
            return _region_check(body, made["levels"][level]["estimate"], {"level": level})
        if isinstance(record.get("disc"), Mapping) and record["disc"].get("faces") == "two":
            # A two-sided disc's back (world/disc_faces.py): its globe's south
            # cap, a second region built with the front.
            from world.disc_worlds import extent as disc_extent
            back = create_region(world_dir, disc_extent(record["disc"], "back"), name)
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except RegionError as exc:
        return JsonResponse(error_body(exc), 400)
    if made["levels"][level]["estimate"]["fits"]:
        chosen = rw.record_choice(world_dir, made["id"], lat, lon, size, level, drawn=drawn,
                                  choices=body.get("choices"))
        if back is not None:
            from world.manifest import update_manifest
            update_manifest(world_dir, {rw.MANIFEST_KEY: {**chosen, "back_region": back["id"]}})
    return _launch_region_level(world_id, world_dir, made["id"], level, made, context)


# ---------------------------------------------------------------------------
# Living History
# ---------------------------------------------------------------------------

def post_living_history(world_id: str, world_dir: str, body: Body,
                        context: Context) -> JsonResponse:
    """Run centuries of history over the saved world (world/living_history.py)."""
    from world.history_engine import RunParams
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return JsonResponse({
            **error_body(Text("This world has no saved numerical fields; rebuild it once to run its history.")),
            "status": "history_unavailable",
        }, 409)
    try:
        params = RunParams.read(body or {})
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse(dict(NO_SEED_ERROR), 409)
    manifest = load_manifest(world_dir) or {}
    if body and body.get("mode") == "trade_apply":
        from world.jobs import REGISTRY
        from world.trade_publish import pending, publish_job
        if world_id in REGISTRY.live_world_ids():
            return JsonResponse(error_body(Text("Wait for this world's current job to finish before accepting trade.")), 409)
        run_id = body.get("run_id")
        try:
            pending(world_dir, run_id)
        except (KeyError, TypeError, ValueError, OSError):
            return JsonResponse(error_body(Text("The world changed. Discard this preview and try again.")), 409)
        return _launch(context, JobLaunch(
            world_id=world_id, seed=seed, preset=str(manifest.get("preset") or "balanced"),
            first_line="Accepting trade", first_step=Text("Accept trade"),
            runner=lambda handle: publish_job(handle, world_dir, run_id, Text("Trade & empire growth")),
            kind="trade_accept", cancellable=False,
            world_conflict=error_body(Text("Wait for this world's current job to finish before accepting trade."))))
    if body and body.get("mode") == "trade":
        from world import trade_preview
        try:
            options = trade_preview.request(body)
        except (TypeError, ValueError, OverflowError):
            return JsonResponse(error_body(Text("Check the trade settings.")), 400)
        # No world_dir on this launch. Even a job checkpoint would edit
        # the world before the author has chosen to accept the run.
        return _launch(context, JobLaunch(
            world_id=world_id, seed=seed, preset=str(manifest.get("preset") or "balanced"),
            first_line="Starting trade preview", first_step=Text("Growing trade…"),
            runner=lambda handle: trade_preview.run(handle, world_dir, options),
            kind="trade_history", cancellable=True, memory_class=LIGHT_MEMORY))
    spec = atlas_job_runners.LivingHistorySpec(world_dir, params.as_dict())
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed,
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] running {params.span} years of history for {world_id}",
        first_step=Text("Reading the saved world…"),
        runner=lambda handle: atlas_job_runners.run_living_history(handle, spec),
        kind="living_history", cancellable=True, world_dir=world_dir,
        memory_class=LIGHT_MEMORY))


# ---------------------------------------------------------------------------
# Render Studio
# ---------------------------------------------------------------------------

def post_render_studio_render(world_id: str, world_dir: str, body: Body,
                              context: Context) -> JsonResponse:
    from world import render_studio as render_studio_mod

    render_plan, error = render_studio_plan(world_dir, body)
    if error is not None:
        return error
    from world.job_costs import render_cost

    forecast = render_cost(render_plan)
    checked = precheck(body, forecast)
    if checked is not None:
        return checked
    # Each launch is a new composition, even with identical style/resolution.
    # Allocate the identity before queueing so queued jobs cannot share outputs.
    name = render_studio_mod.render_dirname(
        render_plan["base"], render_plan["resolution"]["width"], suffix=uuid4().hex)
    try:
        out_dir = render_studio_mod.resolve_render(world_dir, name)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    spec = render_job_runner.RenderStudioSpec(world_dir, out_dir, render_plan)
    payload, status = _context(context, "launch_render")(
        world_id, name, render_plan["honesty"]["statement"],
        render_job_runner.render_studio_runner(spec),
        memory_estimate_bytes=forecast["peak_bytes"])
    if status >= 400:
        return JsonResponse(payload, status)
    payload = dict(payload)
    payload.update({
        "tiles": render_plan["tiles"],
        "honesty": render_plan["honesty"],
        "empty_layers": render_plan["empty_layers"]})
    return JsonResponse(payload, status)


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

MIME_EXTENSIONS = {
    "data:image/png;base64": ".png",
    "data:image/jpeg;base64": ".jpg",
    "data:image/tiff;base64": ".tiff",
    "data:image/webp;base64": ".webp",
    "data:image/bmp;base64": ".bmp",
    "data:image/gif;base64": ".gif",
    "data:application/octet-stream;base64": ".npy",
    "data:application/x-npy;base64": ".npy",
    "data:text/csv;base64": ".csv",
    "data:text/plain;base64": ".txt",
}
TEXT_OR_ARRAY_EXTENSIONS = frozenset({
    ".npy", ".npz", ".csv", ".tsv", ".txt", ".asc", ".geojson", ".json", ".warmap", ".stl", ".obj",
    ".shp", ".zip"})


def _atlas_options(body: Body) -> tuple[dict[str, Any] | None, JsonResponse | None]:
    raw_atlas_options = body.get("atlas_options") or {}
    if not isinstance(raw_atlas_options, dict):
        return None, JsonResponse({"error": "Atlas options must be an object"}, 400)
    world_format = str(raw_atlas_options.get("world_format") or "projected")
    from world.plates import WORLD_FORMATS
    if world_format not in WORLD_FORMATS:
        return None, JsonResponse(error_body(Text("World format must be projected, rectangular, or both")), 400)
    if "city_maps" in raw_atlas_options and not isinstance(raw_atlas_options["city_maps"], bool):
        return None, JsonResponse(error_body(Text("City maps must be enabled or disabled")), 400)
    village_label_density = None
    if "village_label_density" in raw_atlas_options:
        try:
            village_label_density = max(0.0, min(
                1.0, float(raw_atlas_options["village_label_density"])))
        except (TypeError, ValueError):
            return None, JsonResponse(
                error_body(Text("Atlas village-label density must be between 0 and 1")),
                400)
    if "label_profile" in raw_atlas_options:
        label_profile = str(raw_atlas_options["label_profile"]).strip().lower()
    elif village_label_density is not None:
        # Compatibility for a cached pre-profile Studio client.
        label_profile = ("quiet" if village_label_density <= 0.3 else
                         "reference" if village_label_density >= 0.8 else
                         "balanced")
    else:
        label_profile = "balanced"
    if label_profile not in ("quiet", "balanced", "reference"):
        return None, JsonResponse(
            error_body(Text("Atlas label profile must be quiet, balanced, or reference")),
            400)
    label_output = str(raw_atlas_options.get(
        "label_output", "both")).strip().lower()
    if label_output not in ("named", "unlabelled", "both"):
        return None, JsonResponse(dict(LABEL_OUTPUT_ERROR), 400)
    raw_lake_profile = str(raw_atlas_options.get(
        "lake_profile", "balanced")).strip().lower()
    if raw_lake_profile not in ("all", "scientific", "balanced", "major"):
        return None, JsonResponse({
            **error_body(Text("Lake detail must be scientific, balanced, or major"))
        }, 400)
    from world.atlas_edition import EDITION_PAGES, NO_EDITION, normalise_edition
    raw_edition = str(raw_atlas_options.get("edition") or NO_EDITION).strip().lower()
    edition = normalise_edition(raw_edition)
    if raw_edition != edition:
        return None, JsonResponse({
            "error": "Atlas edition must be none or one of: " + ", ".join(EDITION_PAGES)}, 400)
    from world.lake_display import normalise_lake_display_profile
    has_regions = bool(raw_atlas_options.get('include_regions', True))
    subject = str(raw_atlas_options.get('region_plates') or 'hearths') if has_regions else 'hearths'
    if subject not in ('hearths','mine','realms','rectangle'):
        return None,JsonResponse(error_body(Text("Choose hearths, your regions, all realms or a rectangle")),400)
    custom={}
    if subject=='rectangle':
        from world.atlas_subjects import rectangle
        try:rectangle(raw_atlas_options.get('region_bounds'))
        except ValueError as exc:return None,JsonResponse({'error':str(exc)},400)
        title=raw_atlas_options.get('region_title') or 'Selected atlas region'
        if not isinstance(title,str) or len(title)>120:return None,JsonResponse(error_body(Text("Atlas region title must be at most 120 "
                                                                                                "characters")),400)
        custom=dict(region_bounds=list(raw_atlas_options['region_bounds']),region_title=title)
    from world.presentation import PROJECTIONS, normalise_projection
    raw_projection = str(raw_atlas_options.get("projection") or "equal-earth")
    if normalise_projection(raw_projection) != raw_projection.strip().lower().replace("_", "-") \
            and raw_projection.strip().lower() not in ("", "stretched", "grid", "plate-carree"):
        return None, JsonResponse({
            "error": "Map projection must be one of: " + ", ".join(PROJECTIONS)}, 400)
    return {
        "projection": normalise_projection(raw_projection),
        "quality": ("draft" if raw_atlas_options.get("quality") == "draft"
                    else "publication"),
        "include_world": bool(raw_atlas_options.get("include_world", True)),
        "world_format": world_format,
        "include_continents": bool(
            raw_atlas_options.get("include_continents", True)),
        "include_regions": bool(raw_atlas_options.get("include_regions", True)),
        **({"city_maps": raw_atlas_options["city_maps"]} if "city_maps" in raw_atlas_options else {}),
        # The author's drawn realms and child maps frame the regional plates
        # (world/author_plates.py); absent, the hearths do, as before.
        **({'region_plates': subject}
           if has_regions and ('region_plates' in raw_atlas_options or subject != 'hearths') else {}), **custom,
        # Whole regions, outlined, unless the author turns either off
        # (world/plates.py); recorded only when they do.
        **region_framing_choice(raw_atlas_options),
        "label_output": label_output,
        "label_profile": label_profile,
        "lake_profile": normalise_lake_display_profile(raw_lake_profile),
        "village_label_density": village_label_density,
        # The Atlas Edition: a paper to bind the plates into once they are
        # drawn (world/atlas_edition.py), or none.
        "edition": edition,
    }, None


def _check_terrain_picture(source: Any) -> None:
    """Refuse a map picture that is damaged, too small or too big to build.

    The size comes from the header alone (world/import_picture.py): a PNG or
    TIFF the importer reads in bands may be as big as the import cap
    (``MAX_SOURCE_PIXELS``, 537 MP), a JPEG is read at a reduced scale, and
    formats decoded whole keep 80 MP. Pillow's own whole-image check refused
    anything over 80 MP here, so a map that could be inspected could not be
    built (IM-1). A picture the old cap allowed is still verified by Pillow,
    exactly as before.
    """
    from world.import_picture import (WHOLE_DECODE_PIXELS, PictureTooLarge,
                                      open_picture)
    try:
        picture = open_picture(source)
    except PictureTooLarge as exc:
        raise ValueError("map image has too many pixels") from exc
    if picture.width < 16 or picture.height < 8:
        raise ValueError("map image is too small")
    if picture.width * picture.height <= WHOLE_DECODE_PIXELS:
        img_src = source if isinstance(source, (str, os.PathLike)) else io.BytesIO(source)
        with Image.open(img_src) as image:
            image.verify()


def _terrain_upload(terrain_upload: Any, worlds_root: str) -> dict[str, Any]:
    """Validate and prepare an imported map; raises ValueError on refusal."""

    from world.import_limits import import_limit, source_limit as import_source_limit, too_large_text
    from world.import_workshop import (SUPPORTED_SOURCE_EXTENSIONS,
                                       prepare_generation)
    from world.upload_stream import UploadError, resolve_upload, sha256_of

    if not isinstance(terrain_upload, dict):
        raise ValueError("map upload is invalid")
    # Recreate names a saved world rather than carrying its ground.
    referenced = referenced_world_source(terrain_upload, worlds_root)
    upload_id = terrain_upload.get("upload_id")
    if referenced is not None:
        source_payload: Any = referenced
        source_size = len(referenced)
        supplied_name = str(terrain_upload.get("name") or "source-map")
        header = "data:application/octet-stream;base64"
    elif upload_id:
        try:
            uploaded = resolve_upload(str(upload_id))
        except UploadError as exc:
            raise ValueError(str(exc)) from exc
        source_payload = uploaded.path
        source_size = uploaded.size
        supplied_name = str(terrain_upload.get("name") or uploaded.filename or "source-map")
        header = f"data:{uploaded.content_type};base64"
    else:
        data_url = str(terrain_upload.get("data_url") or "")
        header, encoded = data_url.split(",", 1)
        if not header.startswith("data:") or not header.endswith(";base64"):
            raise ValueError("map upload must use base64 file data")
        supplied_name = str(terrain_upload.get("name") or "source-map")
        source_payload = base64.b64decode(encoded, validate=True)
        source_size = len(source_payload)
    supplied_extension = os.path.splitext(supplied_name)[1].lower()
    extension = (supplied_extension
                 if supplied_extension in SUPPORTED_SOURCE_EXTENSIONS
                 else MIME_EXTENSIONS.get(header))
    if extension not in SUPPORTED_SOURCE_EXTENSIONS:
        raise ValueError(
            "map must be PNG, JPEG, TIFF, WebP, BMP, GIF, NPY, "
            "NPZ, CSV, TSV, TXT, ESRI ASCII Grid, GeoJSON, shapefile, Merak .warmap, STL, or OBJ")
    source_bytes = source_payload
    source_limit_report = import_limit(worlds_root)
    source_limit = import_source_limit(source_limit_report, supplied_name, source_bytes)
    if source_size > source_limit:
        raise ValueError(too_large_text(supplied_name, source_limit, source_limit_report))
    if extension not in TEXT_OR_ARRAY_EXTENSIONS:
        _check_terrain_picture(source_bytes)
    interpretation = terrain_upload.get("interpretation")
    if not isinstance(interpretation, dict) \
            or not interpretation.get("confirmed"):
        raise ValueError(
            "Review the interpreted coastline and choose Use "
            "this coastline before generating")
    shape = interpretation.get("shape")
    if shape is not None:
        from world.shape_import import SHAPES
        if shape not in SHAPES:
            raise ValueError(Text("Choose an available world shape for this map."))
    operations = interpretation.get("operations") or []
    if not isinstance(operations, list):
        raise ValueError("map cleanup operations must be a list")
    # A fully trimmed margin is 0.0, which is falsy: read it explicitly so
    # "trim every drop of my ocean" does not silently become "keep it all".
    margin = interpretation.get("ocean_margin")
    from world.import_guides import decode_guides
    guides, follow_biomes = decode_guides(terrain_upload.get("guides"), int(source_limit_report['source_bytes']))
    preparation = prepare_generation(
        source_bytes,
        supplied_name,
        operations,
        kind=str(interpretation.get("requested_kind", interpretation.get("kind")) or ""),
        # The confirmed preview carries the water line it was read at,
        # whether the author set it or the sheet's own tones did. Absent, the
        # reader works it out again on the same field.
        sea_level=(None if interpretation.get("sea_level") is None
                   else float(interpretation["sea_level"])),
        ocean_sensitivity=float(interpretation.get(
            "ocean_sensitivity", 0.22)),
        max_source_bytes=source_limit,
        crop_frame=interpretation.get("crop_frame") is not False,
        complete_world=not shape and bool(interpretation.get("complete_world", False)),
        completion_fill=str(interpretation.get("completion_fill", "generated")),
        coverage_fraction=float(interpretation.get(
            "coverage_fraction", 0.68)),
        centre_latitude=float(interpretation.get("centre_latitude", 0.0) or 0.0),
        ocean_margin=1.0 if margin is None else float(margin),
        import_rivers=interpretation.get("import_rivers"),
        legend=(interpretation.get("legend")
                if isinstance(interpretation.get("legend"), list) else []),
        # The interview travels as one envelope: the worded answers, plus
        # the author's own typed measurements under their own key.
        answers={
            **(interpretation.get("answers")
               if isinstance(interpretation.get("answers"), dict) else {}),
            "measurements": (interpretation.get("measurements")
                             if isinstance(interpretation.get("measurements"), dict)
                             else {}),
        },
        drawn=isinstance(terrain_upload.get("drawn"), dict),
        guides=guides, follow_biomes=follow_biomes,
        # What the author wants from the map: rebuilt, kept as supplied,
        # kept as the picture, or taken as a project with its own places.
        outcome=str(interpretation.get("outcome") or "reconstruct"),
        preserve_world=interpretation.get("preserve_world") is True,
        # Names read off the picture and accepted in the review
        # (world.map_text); they become towns and labels like a drawing's.
        map_labels=(interpretation.get("map_labels")
                    if isinstance(interpretation.get("map_labels"), list) else None),
        painted_classes=[
            str(c) for c in (((terrain_upload.get("drawn") or {}).get("cover") or {})
                             .get("classes") or [])
            if isinstance(c, str)] if isinstance(terrain_upload.get("drawn"), dict) else [])
    placement = None
    if shape:
        from world.shape_import import plan
        if preparation.get("rebuild_snapshot"):
            raise ValueError(Text("A saved rebuild map keeps its original world shape."))
        placement = plan(shape, *preparation["report"]["working_shape"],
                         sheet=preparation["report"].get("sheet"))
        preparation["shape_placement"] = placement
    preparation["report"]["source_sha256"] = sha256_of(source_bytes)
    if isinstance(preparation["report"].get("mosaic"), dict):
        _keep_mosaic_sections(terrain_upload.get("mosaic"), preparation, source_limit)
    traced = terrain_upload.get("traced")
    if isinstance(traced, dict):
        # A hand-traced coastline arrives as a plain land/water mask; keep
        # the fact that an author drew it, and over which file, in the
        # provenance so the world's dossier does not call it a detected read.
        preparation["report"]["traced_outline"] = {
            "source": str(traced.get("source") or supplied_name)[:200],
            "land_outlines": int(traced.get("land_outlines") or 0),
            "water_outlines": int(traced.get("water_outlines") or 0),
            "mask_width": int(traced.get("width") or 0),
            "mask_height": int(traced.get("height") or 0),
        }
    # Rivers read off the author's own picture become author rivers, placed
    # through the same transform a drawn canvas river goes through, so from
    # here on generation cannot tell the two apart -- and should not.
    read_rivers = (preparation["report"].get("map_rivers") or {}).get("rivers")
    if read_rivers:
        from world.drawn_rivers import normalise_rivers
        from world.map_rivers import as_geometry
        # `rivers` stays the reading in sheet fractions; `placed` is where
        # those lines land on the world, which is what generation carves.
        preparation["report"]["map_rivers"]["placed"] = _place_drawn_geometry(
            {"rivers": normalise_rivers(
                as_geometry(preparation["report"]["map_rivers"]))},
            preparation)["rivers"]
    river_guide = preparation["report"].get("river_guide")
    if river_guide:
        # The river guide's rivers, lakes and basins, placed as a drawing's
        # are (world/river_guide.py).
        from world.river_guide import as_geometry
        from world.drawn_rivers import normalise_rivers
        geometry = as_geometry(river_guide)
        geometry["rivers"] = normalise_rivers(geometry["rivers"])
        river_guide["placed"] = _place_drawn_geometry(geometry, preparation)
    drawn = terrain_upload.get("drawn")
    # A replicated world brings its import's geometry back as `drawn`, saying
    # which file it came from (world/world_recipe.py); the file itself is the
    # truer record, so it is read again, whole, as the import read it.
    reread = isinstance(drawn, dict) and drawn.get("source") in ("geojson", "azgaar", "merak")
    if ((not isinstance(drawn, dict) or reread)
            and supplied_name.lower().endswith((".geojson", ".json", ".warmap", ".zip"))):
        # A GeoJSON file's (or a zipped shapefile's) rivers, roads, towns, labels and realm borders take
        # the path a drawing's do, marked as coming from the file.
        from world.geojson_geometry import carried, read_bytes
        if isinstance(source_bytes, (str, os.PathLike)):
            with open(source_bytes, "rb") as handle:
                raw_vector_bytes = handle.read()
        else:
            raw_vector_bytes = source_bytes
        geometry = read_bytes(raw_vector_bytes)
        origin = "geojson"
        if geometry is None:
            # An Azgaar Fantasy Map Generator export carries a whole world:
            # its burgs, states, rivers and roads, as well as the heights.
            from world import azgaar_geometry
            geometry = azgaar_geometry.read_bytes(raw_vector_bytes)
            origin = "azgaar"
        if geometry is None:
            from world.merak_import import read_bytes as read_merak
            geometry = read_merak(raw_vector_bytes)
            origin = "merak"
        if geometry and any(carried(geometry).values()):
            source_geometry = {key: geometry.get(key) or [] for key in
                               ("rivers", "labels", "realms", "cities", "roads", "sea_lanes")}
            placed = _place_drawn_geometry(source_geometry, preparation)
            counts = carried(placed)
            preparation["report"]["drawn_canvas"] = {
                **({"source_geometry": source_geometry}
                   if preparation["report"]["world_completion"]["enabled"] else {}),
                "source": origin,
                "rivers": placed["rivers"], "rivers_mode": "author",
                "labels": placed["labels"], "realms": placed["realms"],
                "cities": placed["cities"], "roads": placed["roads"],
                # An Azgaar map's sea routes: the author's own sea lanes.
                "sea_lanes": placed["sea_lanes"], "cover": None,
                "river_count": counts["rivers"], "label_count": counts["labels"],
                "realm_count": counts["realms"], "city_count": counts["cities"],
                "road_count": counts["roads"], "sea_lane_count": counts["sea_lanes"],
                "skipped_features": geometry["skipped"],
                # An Azgaar state's culture, naming language, way of life and
                # relations, for the realm roster entry its border becomes.
                **({"realm_details": geometry["realm_details"]}
                   if geometry.get("realm_details") else {}),
                # The look the author's FMG style preset is nearest to.
                **({"map_look": geometry["map_look"]} if geometry.get("map_look") else {}),
                # FMG's provinces (seated at kept towns) and religions (with
                # the realms that follow them) become the world's own; see
                # world.provinces and world.imported_structure.
                # Its cultures become the world's peoples, and where each
                # faith and people is held is kept as rings the map fills;
                # its markers are the author's landmarks (world/lore_map.py).
                **{key: _place_drawn_geometry({key: geometry[key]}, preparation)[key]
                   for key in ("provinces", "religions", "cultures", "religion_areas",
                               "culture_areas", "markers") if geometry.get(key)},
                # FMG's own name for the map names the world.
                **({"world_name": geometry["world_name"]} if geometry.get("world_name") else {}),
                "canvas_width": 0, "canvas_height": 0, "strokes": 0, "tools_used": [],
                "starter_seed": None, "land_share": 0.0,
            }
            drawn = None
    if isinstance(drawn, dict):
        from world.drawn_rivers import (normalise_cities, normalise_labels,
                                        normalise_realms, normalise_rivers,
                                        normalise_roads, normalise_sources)
        # A blank-canvas drawing is authored relief, not a detected read of
        # somebody's picture. Record that, and how much work went into it,
        # so the dossier can say "drawn by the author" rather than
        # "imported from drawn-world.png".
        rivers = normalise_rivers(drawn.get("rivers"))
        river_sources = normalise_sources(drawn.get("river_sources"))
        labels = normalise_labels(drawn.get("labels"))
        realms = normalise_realms(drawn.get("realms"))
        cities = normalise_cities(drawn.get("cities"))
        roads = normalise_roads(drawn.get("roads"))
        sea_lanes = normalise_roads(drawn.get("sea_lanes"))
        # The Outline tool's Exact shape land fills: the first build makes
        # them Sculpt's crisp islands (world/recipe_coasts.py).
        from world.recipe_coasts import normalise_coasts
        exact_coasts = normalise_coasts(drawn.get("exact_coasts"), int(drawn.get("width") or 0))
        source_geometry = {"rivers": rivers, "labels": labels, "realms": realms,
                           "cities": cities, "roads": roads, "sea_lanes": sea_lanes}
        if river_sources:
            source_geometry["river_sources"] = river_sources
        if exact_coasts:
            source_geometry["exact_coasts"] = exact_coasts
        geometry = _place_drawn_geometry(source_geometry, preparation)
        rivers, labels, realms, cities, roads, sea_lanes = (
            geometry[key] for key in
            ("rivers", "labels", "realms", "cities", "roads", "sea_lanes"))
        exact_coasts = geometry.get("exact_coasts") or []
        cover = _drawn_cover(drawn.get("cover"), preparation) or None
        biomes = _drawn_biomes(drawn.get("biome_paint"), preparation) or None
        preparation["report"]["drawn_canvas"] = {
            **({"source_geometry": source_geometry}
               if preparation["report"]["world_completion"]["enabled"] else {}),
            "rivers": rivers,
            **({"river_sources": river_sources} if river_sources else {}),
            # Whose rivers this world gets. The canvas has already agreed:
            # the surface it exported carries the drawn valleys only when the
            # answer is the author's own.
            "rivers_mode": ("generated"
                            if str(drawn.get("rivers_mode")) == "generated"
                            else "author"),
            "labels": labels,
            "realms": realms,
            "cities": cities,
            "roads": roads,
            "sea_lanes": sea_lanes,
            **({"exact_coasts": exact_coasts} if exact_coasts else {}),
            # Where the geometry came from: a drawing, or (a replicated
            # world's) the GeoJSON or Azgaar map it was imported from, so its
            # roads still say so (world/recipe_roads.py).
            **({"source": str(drawn["source"])}
               if drawn.get("source") in ("geojson", "azgaar", "merak") else {}),
            "cover": cover,
            **({"biomes": biomes} if biomes else {}),
            "river_count": len(rivers),
            "label_count": len(labels),
            "realm_count": len(realms),
            "city_count": len(cities),
            "road_count": len(roads),
            "sea_lane_count": len(sea_lanes),
            "canvas_width": int(drawn.get("width") or 0),
            "canvas_height": int(drawn.get("height") or 0),
            "strokes": int(drawn.get("strokes") or 0),
            "tools_used": sorted(
                str(tool)[:24] for tool in (drawn.get("tools") or [])
                if isinstance(tool, str))[:12],
            "starter_seed": (int(drawn["starter_seed"])
                             if isinstance(drawn.get("starter_seed"), int)
                             else None),
            "land_share": round(float(drawn.get("land_share") or 0.0), 4),
        }
    if placement:
        from world.shape_import import map_point, place_rasters
        names = preparation["report"].get("map_labels") or {}
        for group in ("labels", "cities"):
            for label in names.get(group, ()):
                label["lon"], label["lat"] = map_point(placement, label["lon"], label["lat"])
        place_rasters(preparation, placement)
    return {
        "preparation": preparation,
        "bytes": preparation["data"],
        "filename": f"source_heightfield{preparation['extension']}",
        "source_bytes": source_bytes,
        "source_filename": f"source_map_original{extension}",
    }


def _keep_mosaic_sections(mosaic: Any, preparation: dict, source_limit: int) -> None:
    """Keep a combined map's own files beside it (world/import_mosaic.py).

    The picture already says which file each part came from; the files
    themselves let the author re-open the arrangement from the world. Only
    files whose hash the picture names are kept, so a stale upload cannot
    claim a part it did not supply.
    """
    from world.import_mosaic import decode_sections, section_filename
    record = preparation["report"]["mosaic"]
    named = {str(part.get("sha256")): part for part in record.get("sections") or []
             if isinstance(part, dict)}
    raw = (mosaic or {}).get("sections") if isinstance(mosaic, dict) else None
    kept = []
    if isinstance(raw, list) and raw and all(
            isinstance(entry, dict) and (entry.get("upload_id") or entry.get("data_url")) for entry in raw):
        try:
            sections = decode_sections(raw, source_limit)
        except ValueError as exc:
            record["files_not_kept"] = str(exc)
            sections = []
        for section in sections:
            part = named.get(section["sha256"])
            if part is None:
                continue
            filename = section_filename(int(part.get("index", section["index"])), section["name"])
            payload = section["path"] if section.get("path") is not None else section["data"]
            preparation.setdefault("guide_files", []).append((filename, payload))
            part["file"] = filename
            kept.append(filename)
    record["files_kept"] = kept


def _place_drawn_geometry(geometry: dict, preparation: dict) -> dict:
    """Keep drawing annotations registered with a resized regional map."""
    from world.drawn_rivers import place_geometry
    placement = preparation.get("shape_placement")
    if placement:
        from world.shape_import import map_point
        return place_geometry(geometry, {}, project=lambda lon, lat: map_point(placement, lon, lat))
    return place_geometry(geometry, preparation["report"].get("world_completion") or {})


def _drawn_cover(cover: Any, preparation: dict) -> dict:
    """Painted ground cover from the canvas becomes the class raster the
    climate steer reads, exactly as a coloured import's reading would."""
    if not isinstance(cover, dict):
        return {}
    from world.drawn_rivers import COVER_CLASSES
    from world.map_intent import NO_READING
    from world.map_reading import CLASS_IDS
    data_url = str(cover.get("data_url") or "")
    if "," not in data_url:
        return {}
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            if image.width * image.height > 16_000_000:
                return {}
            painted = np.asarray(image.convert("L"), dtype=np.uint8)
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombError):
        return {}
    # The canvas writes the index of each class within COVER_CLASSES, 255 for
    # unpainted ground; map those onto the shared class ids.
    lookup = np.full(256, NO_READING, dtype=np.uint8)
    class_ids = list(CLASS_IDS)
    for canvas_index, class_id in enumerate(COVER_CLASSES):
        if class_id in class_ids:
            lookup[canvas_index] = class_ids.index(class_id)
    class_index = lookup[painted]
    if not bool((class_index != NO_READING).any()):
        return {}
    placement = preparation["report"].get("world_completion") or {}
    if placement.get("enabled"):
        top, left, bottom, right = placement["placed_bounds_pixels"]
        resized = np.asarray(Image.fromarray(class_index).resize(
            (right - left, bottom - top), Image.Resampling.NEAREST))
        class_index = np.full(placement["canvas_shape"], NO_READING, dtype=np.uint8)
        class_index[top:bottom, left:right] = resized
    if preparation.get("class_index") is None:
        preparation["class_index"] = class_index
    total = class_index.size
    shares = {class_id: round(float((class_index == class_ids.index(class_id)).sum()) / total, 4)
              for class_id in COVER_CLASSES if class_id in class_ids}
    return {"painted_share": round(float((class_index != NO_READING).mean()), 4),
            "classes": {k: v for k, v in shares.items() if v > 0}}


def _drawn_biomes(paint: Any, preparation: dict) -> dict:
    """A biome painted on the canvas, kept beside the heightfield.

    The raster is the biome index, 255 where the author did not paint. It
    does not become a climate class. An empty paint writes nothing.
    """
    if not isinstance(paint, dict):
        return {}
    from world.biome_author import CANVAS_NONE, catalog
    from world.map_intent import NO_READING
    data_url = str(paint.get("data_url") or "")
    if "," not in data_url:
        return {}
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            if image.width * image.height > 16_000_000:
                return {}
            painted = np.asarray(image.convert("L"), dtype=np.uint8)
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombError):
        return {}
    lookup = np.full(256, CANVAS_NONE, dtype=np.uint8)
    for row in catalog():
        index = int(row["id"])
        if 0 <= index < 256:
            lookup[index] = np.uint8(index)
    raster = lookup[painted]
    if not bool((raster != NO_READING).any()):
        return {}
    placement = preparation["report"].get("world_completion") or {}
    if placement.get("enabled"):
        top, left, bottom, right = placement["placed_bounds_pixels"]
        resized = np.asarray(Image.fromarray(raster).resize(
            (right - left, bottom - top), Image.Resampling.NEAREST))
        raster = np.full(placement["canvas_shape"], NO_READING, dtype=np.uint8)
        raster[top:bottom, left:right] = resized
    preparation["biome_author"] = raster
    return {"painted_share": round(float((raster != NO_READING).mean()), 4)}


def _run_edit(handle, spec):
    """Resolve the edit runner at execution, including for queued edits."""
    world_update_job_runners.run_erosion_accept(handle, spec)


def _run_generation(handle, spec, promise: Mapping[str, Any] | None,
                    promise_extra: Callable[[], Mapping[str, Any] | None] | None = None) -> None:
    """Generate, with the chosen candidate's promise written beside the world first.

    ``promise_extra`` measures a chosen Import/Draw card again from the
    build's own request (world/import_candidates.py), on the job's thread.
    """
    if promise is not None and promise_extra is not None:
        extra = promise_extra()
        if extra:
            promise = {**promise, **extra}
    if promise is not None:
        from world.candidate_promise import write as write_promise
        write_promise(spec.out_dir, promise)
    job_runners.run_generation(handle, spec)


def post_real_earth(body: Body, context: Context) -> JsonResponse:
    """Build the packaged Earth ground with the ordinary saved-world job.

    A ``region`` (a named continent or sea) or a ``box`` drawn on Earth's
    map builds the host on that ground and frames the region as the world's
    home map (world/earth_regions.py, world/region_worlds.py); the browser
    starts the region map when the host is ready. Without one it is the
    whole globe, unchanged."""
    import secrets
    from world.low_memory import normalize, validate_run
    from world.real_earth import build_cost, foundation, planet_settings
    tier = body.get("tier")
    mode = body.get("earth_mode", "simulated")
    if mode not in ("simulated", "observed"):
        return JsonResponse(error_body(Text("Choose Simulated Earth or Observed Earth.")), 400)
    names = body.get("physical_names", True)
    if tier not in ("quick", "full", "fit") or not isinstance(names, bool):
        return JsonResponse(error_body(Text("Choose Quick Earth, Full Earth or Fit to my memory.")), 400)
    if mode == "observed":
        # An observed build requires the packaged survey and its reader.
        # A request must never silently substitute simulated geography.
        try:
            from world.observed_earth import MANIFEST
            from world.real_earth import _asset
            _asset(MANIFEST)
        except (ImportError, FileNotFoundError):
            return JsonResponse(error_body(Text("The Observed Earth data is unavailable in this installation.")), 409)
        names = True
    try:
        profile = normalize(body.get("memory_profile"))
        validate_run(profile, tier=tier, atlas=False)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    fit_memory = None
    if tier == "fit":
        if profile == "low_memory":
            return JsonResponse(error_body(Text(
                "Fit to my memory uses the Standard build performance profile.")), 400)
        requested_fit = body.get("fit_budget_bytes")
        if isinstance(requested_fit, bool) or (
                requested_fit is not None
                and (not isinstance(requested_fit, (int, float))
                     or not 0 <= int(requested_fit))):
            return JsonResponse(error_body(Text(
                "Memory budget must be a whole number of bytes.")), 400)
        from world.config import CONFIG
        from world.generation_preflight import fit_budget_default_bytes, fit_grid
        budget = (int(requested_fit) if requested_fit is not None
                  else fit_budget_default_bytes())
        fit_memory = fit_grid(CONFIG, budget_bytes=budget,
                              memory_profile=profile, source_kind="real_earth")
        tier = str(fit_memory["base_tier"])
    from world import earth_regions, region_worlds
    region = None
    extras = None
    estimate = build_cost(tier, profile, mode)
    if fit_memory is not None:
        from world.job_costs import cost, machine_room
        estimate = cost(fit_memory["estimate_bytes"], estimate["seconds"],
                        room=machine_room(),
                        fallback=Text("Free some memory before building Earth."))
    host_cost = estimate
    if body.get("region") not in (None, "", "whole", "earth") or "box" in body:
        try:
            region = earth_regions.clean(body)
            from world.paths import worlds_root
            estimate = earth_regions.quote(region, tier, profile, host=host_cost,
                                          earth_mode=mode,
                                          worlds_root=context.get("worlds_root", worlds_root)())
        except earth_regions.EarthRegionError as exc:
            return JsonResponse(error_body(exc), 400)
        record = region_worlds.host_record(earth_regions.size(region), earth_regions.LEVEL,
                                          region["name"], None)
        record["real_earth"] = {"tier": tier, "physical_names": names}
        if mode == "observed":
            record["real_earth"]["earth_mode"] = mode
        record["earth_extent"] = earth_regions.extent(region)
        extras = {region_worlds.MANIFEST_KEY: record}
    from world import author_seasons
    try:
        seasons = author_seasons.settings(body.get("seasons"))
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    checked = precheck(body, estimate)
    if checked is not None:
        if fit_memory is not None and isinstance(checked.body, dict):
            checked.body["fit"] = fit_memory
        return checked
    request = {"tier": tier, "atlas": False, "overrides": {**planet_settings(mode), **seasons},
               "memory_profile": profile,
               "seed": body.get("seed", secrets.randbelow(2**31)), "name": body.get("name", "Earth"),
               "atlas_options": {"projection": "equirectangular"}}
    if region and not body.get("name"):
        request["name"] = earth_regions.description(region)
    response = post_generate(request, context, terrain=foundation(names, mode),
                             manifest_extras=extras, memory_estimate_bytes=host_cost["peak_bytes"],
                             fit_memory=fit_memory)
    if region and response.status == 200:
        return JsonResponse({**response.body, "region": region}, response.status)
    return response


def _import_grid(terrain: Mapping[str, Any] | None):
    return ((terrain or {}).get("preparation") or {}).get("rebuild_grid")


def _new_world_peak(tier: str, memory_profile: str, overrides: Mapping[str, Any],
                    terrain: Mapping[str, Any] | None, known: int | None) -> int:
    """The peak memory of a new world on the grid it will really be built on."""
    grid = _import_grid(terrain)
    if not grid:
        if known or memory_profile == "low_memory" or not {"width", "height"} & set(overrides):
            return known or tier_estimate_bytes(tier, memory_profile)
    from dataclasses import replace
    from world.config import CONFIG, apply_dict_overrides
    from world.generation_preflight import memory_estimate
    from world.generation_quality import enforce_studio_quality
    from world.low_memory import PROFILE, resolve
    if grid:
        cfg = replace(CONFIG, height=grid[0], width=grid[1])
    else:
        try:
            cfg = apply_dict_overrides(CONFIG, {key: overrides[key] for key in ("width", "height")
                                                if key in overrides})
        except (KeyError, TypeError, ValueError):
            cfg = CONFIG  # The build itself refuses the setting, in its own words.
        cfg, _ = enforce_studio_quality(cfg, tier=tier)
    cfg, _ = resolve(cfg, memory_profile)
    return int(memory_estimate(cfg, workers=1 if memory_profile == PROFILE else None)["estimate_bytes"])


def post_generate(body: Body, context: Context,
                  manifest_extras: Mapping[str, Any] | None = None,
                  *, workshop_shapes: Mapping[str, Any] | None = None,
                  terrain: dict | None = None, memory_estimate_bytes: int | None = None,
                  fit_memory: Mapping[str, Any] | None = None,
                  ) -> JsonResponse:
    from studio_routes.geologic_history import history_dir

    worlds_root = str(_context(context, "worlds_root")())
    discovering = body.get("discover_card") is True
    if discovering:
        import secrets
        body = dict(body, seed=secrets.randbelow(2**31))
    seed, error = number_field(body, "seed", 60613)
    if error is not None:
        return error
    preset = body.get("preset", "balanced")
    atlas = bool(body.get("atlas", True))
    atlas_options, error = _atlas_options(body)
    if error is not None:
        return error
    assert atlas_options is not None
    if atlas and not any(atlas_options[key] for key in (
            "include_world", "include_continents", "include_regions")):
        return JsonResponse(
            error_body(Text("Choose at least one atlas sheet type or turn Illustrated atlas off")),
            400)
    try:
        tier = normalise_tier(body.get("tier") or "full")
        from world.low_memory import normalize as normalize_memory, validate_run
        memory_profile = normalize_memory(body.get('memory_profile'))
        validate_run(memory_profile, tier=tier, atlas=atlas)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    requested_fit = body.get("fit_budget_bytes")
    fit_requested = body.get("fit") is True or requested_fit is not None
    if fit_requested and not atlas:
        if memory_profile == 'low_memory':
            return JsonResponse(error_body(Text(
                "Fit to my memory uses the Standard build performance profile.")), 400)
        if isinstance(requested_fit, bool) or (
                requested_fit is not None
                and (not isinstance(requested_fit, (int, float))
                     or not 0 <= int(requested_fit))):
            return JsonResponse(error_body(Text(
                "Memory budget must be a whole number of bytes.")), 400)
        from world.config import CONFIG
        from world.generation_preflight import fit_budget_default_bytes, fit_grid
        budget = (int(requested_fit) if requested_fit is not None
                  else fit_budget_default_bytes())
        fit_memory = fit_grid(
            CONFIG, budget_bytes=budget, memory_profile=memory_profile,
            source_kind='imported' if body.get('terrain_import') else 'procedural')
    if fit_memory is not None and not atlas:
        tier = str(fit_memory.get("base_tier") or tier)
        memory_estimate_bytes = (int(fit_memory.get("estimate_bytes") or 0)
                                 or memory_estimate_bytes)
        fit_memory = {**fit_memory, "tier": tier}
        manifest_extras = {**(manifest_extras or {}), "fit_memory": fit_memory}
    world_name = body.get("name", "")
    if not isinstance(world_name, str) or len(world_name) > 120:
        return JsonResponse(error_body(Text("World name must be text of at most 120 characters")), 400)
    world_name = " ".join(world_name.split())
    # The structural inputs, read by the same function the candidate search
    # and every preview read theirs with (world/generation_inputs.py).
    from world.generation_inputs import inputs_hash, structural_inputs
    inputs = structural_inputs(body)
    user_overrides = inputs["overrides"]
    world_brief = inputs["brief"]
    if world_brief:
        # A brief that contradicts itself is refused here, with the reasons,
        # the way every other request this route cannot run is refused.
        from world.brief import build_refusal
        refusal = build_refusal(world_brief)
        if refusal:
            return JsonResponse(error_body(refusal), 400)
    foundation_history_id = str(body.get("foundation_history_id") or "")
    discover_setup = None
    if "discover_setup" in body:
        from world.discover_catalogue import clean_setup
        try:
            discover_setup = clean_setup(body["discover_setup"])
        except (TypeError, ValueError) as exc:
            return JsonResponse(error_body(exc), 400)
        if discover_setup.get("era_myr") and (foundation_history_id or body.get("terrain_import")):
            return JsonResponse(error_body(Text("Choose one source for the world’s terrain.")), 400)
    if body.get("terrain_import"):
        if foundation_history_id:
            return JsonResponse({
                **error_body(Text("Choose either a heightfield import or a selected deep-time era, not both"))
            }, 400)
        try:
            terrain = _terrain_upload(body.get("terrain_import"), worlds_root)
        except (ValueError, TypeError, binascii.Error, OSError,
                Image.DecompressionBombError) as exc:
            return JsonResponse(error_body(exc), 400)
        placement = terrain["preparation"].get("shape_placement")
        if placement:
            from world.shape_import import build_settings, disc_settings
            user_overrides = {**user_overrides, **build_settings(placement)}
            atlas = False
            if placement.disc:
                from world import disc_worlds as dw, region_worlds as rw
                disc = disc_settings(placement)
                record = rw.host_record(dw.region_size(disc), "standard", None, None, None, None, disc=disc)
                manifest_extras = {**(manifest_extras or {}), rw.MANIFEST_KEY: record}
        # An Azgaar map's own name is the world's until the author types one.
        world_name = world_name or str(
            (terrain["preparation"]["report"].get("drawn_canvas") or {}).get("world_name") or "")

    # A realm roster may arrive inline, which is what makes it a
    # *pre*-generation roster: it is written into the new world before the run
    # rather than needing a world directory to exist first.
    nation_brief = None
    roster_document = dict(body["nation_brief"]) if isinstance(body.get("nation_brief"), dict) else {}
    drawn_canvas = ((terrain or {}).get("preparation") or {}).get("report", {}).get("drawn_canvas")
    if isinstance(drawn_canvas, dict) and drawn_canvas.get("realms"):
        # Borders and capitals drawn on the canvas are constraints, so they
        # join the roster: seeded inside their border, names locked, and each
        # answered satisfied, compromised or impossible like any other.
        # A realm the roster already names is the same realm, drawn: its
        # border and capital fold into that entry rather than being dropped.
        from world.drawn_rivers import roster_realms_from_drawing
        from world.nation_brief import merge_drawn_realms
        existing = [row for row in (roster_document.get("realms") or [])
                    if isinstance(row, dict)]
        taken = {str(row.get("name") or "").strip().lower() for row in existing}
        drawn = roster_realms_from_drawing(drawn_canvas)
        roster_document["realms"] = (
            merge_drawn_realms(existing, drawn)
            + [row for row in drawn if row["name"].lower() not in taken])
    if roster_document.get("realms"):
        from world.names import installed_tongues
        from world.nation_brief import normalise as normalise_roster, validate_governments
        from world.tongues import specs_from_brief
        # A realm may name one of the author's tongues; the World Brief on
        # the same sheet is where those are defined.
        with installed_tongues(specs_from_brief(
                body.get("brief") if isinstance(body.get("brief"), dict) else None)):
            validate_governments(roster_document)
            candidate = normalise_roster(roster_document)
        if candidate["realms"]:
            nation_brief = candidate

    # An intent may arrive inline, so a client never has to write a file to
    # place a plate seed or a shield.
    from world.generation_inputs import tectonic_intent as accepted_intent
    tectonic_intent = accepted_intent(inputs["tectonic_intent"])
    # Built from a chosen candidate: the card's promise is kept with the
    # world, beside whether this build was given the inputs it was drawn from.
    from world.candidate_promise import promise_record
    candidate = body.get("candidate")
    restore_faces = False
    if body.get("workshop_shape") is not None:
        from world.workshop_shape import restore_setup
        try:
            if (workshop_shapes or body.get("candidate_shape") or terrain or atlas or fit_memory
                    or discover_setup or foundation_history_id or manifest_extras):
                raise ValueError("source")
            workshop_shapes, manifest_extras = restore_setup(body["workshop_shape"], seed, user_overrides)
            restore_faces = bool(manifest_extras)
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
            return JsonResponse(error_body(Text("The world or edits changed after review. Review again.")), 400)
    shape = shape_setup = None
    if body.get("candidate_shape") is not None:
        from world.candidate_build import from_request
        try:
            stamp = inputs_hash(inputs)
            if terrain:
                from world import candidate_import
                if body.get("own_map") != "copy":
                    raise ValueError("source")
                card_stamp, stamp = candidate_import.identify(inputs, terrain)
                if isinstance(candidate, dict) and candidate.get("inputs_hash") not in (None, card_stamp):
                    raise ValueError("source")
            shape = from_request(body, seed, preset, stamp,
                                 unsupported=foundation_history_id or discover_setup)
            shape_setup = dict(seed=seed, preset=preset, choice_id=(candidate or {}).get("choice_id", seed),
                               inputs=inputs)
            if terrain:
                shape_setup["foundation"] = candidate_import.setup(terrain, stamp)
            if fit_memory:
                if (fit_memory.get("too_small")
                        or any(fit_memory[k] != shape["frame"][k] for k in ("width", "height"))):
                    raise ValueError("frame")
                # Keep the admitted size even on a host with more memory.
                shape_setup["fit_budget_bytes"] = int(fit_memory["estimate_bytes"])
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
            return JsonResponse(error_body(Text("The world or edits changed after review. Review again.")), 400)
    promise_extra = None
    if terrain is not None and isinstance(candidate, Mapping) \
            and candidate.get("variation_kind") == "import":
        # A card of an imported or drawn map names the map with its inputs.
        from world import import_candidates
        promise = promise_record(candidate, seed=seed,
                                 build_inputs_hash=import_candidates.inputs_hash(inputs, terrain))
        promise_extra = partial(import_candidates.promise_extra, inputs, terrain, candidate) \
            if promise is not None else None
    else:
        promise = promise_record(candidate, seed=seed,
                                 build_inputs_hash=inputs_hash(inputs))

    foundation_path = ""
    if foundation_history_id:
        try:
            foundation_dir = history_dir(worlds_root, foundation_history_id)
            foundation_path = os.path.join(
                foundation_dir, "selected_foundation.json")
        except ValueError as exc:
            return JsonResponse(error_body(exc), 400)
        if not os.path.isfile(foundation_path):
            return JsonResponse(
                error_body(Text("Select an era from that geological history first")),
                400)
        # An aged world's era is still that planet: its star, orbit, day and
        # size come with it, under anything the author changed in Create
        # (world/geologic_from_world.py PLANET_SETTINGS).
        aged = (read_json(os.path.join(foundation_dir, "history.json"), {}) or {}).get("aged_from")
        settings = aged.get("settings") if isinstance(aged, Mapping) else None
        if isinstance(settings, Mapping):
            from world.geologic_from_world import PLANET_SETTINGS
            user_overrides = {**{key: value for key, value in settings.items()
                                 if key in PLANET_SETTINGS}, **user_overrides}

    memory_bytes = _new_world_peak(tier, memory_profile, user_overrides, terrain, memory_estimate_bytes)
    from world.generation_preflight import new_world_shortfall
    short = new_world_shortfall(memory_bytes, tier=tier, resizable=not (
        fit_memory or memory_estimate_bytes or _import_grid(terrain)
        or {"width", "height"} & set(user_overrides)))
    # Create asks what to do instead, and may be told to go on. A build this
    # computer could never finish is not started for anyone.
    if short and (not short["possible"] or (body.get("memory_check") is True
                                            and body.get("accept_memory") is not True)):
        return JsonResponse(sidecars({"error": short["text"], "refused": True, "memory": short}), 409)

    # A seed is a recipe input, not a project identity. Every commit gets its
    # own folder, named for the world where its name is already known (an
    # import's, or one the author typed) and otherwise for "world" until the
    # first build names it (world/world_move.py), so repeating a seed/preset
    # is always safe.
    world_id = create_world_identity(worlds_root, world_name)
    out_dir = os.path.join(worlds_root, world_id)

    if discovering:
        if terrain or foundation_history_id or body.get("candidate"):
            return JsonResponse(error_body(Text("Discover a world uses a fresh procedural seed; shared "
                                                "candidates and imported foundations keep ordinary cards.")), 400)
        from world.world_collection import issue_ticket
        manifest_extras = dict(manifest_extras or {}, collection_discovery=issue_ticket(seed))

    n_over = len(user_overrides)
    opening = (f"[   0.0s] starting seed {seed}, preset {preset}"
               + (f", {n_over} custom setting{'' if n_over == 1 else 's'}"
                  if n_over else "")
               + (", from selected deep-time era" if foundation_path else "")
               + (", from confirmed imported map" if terrain else "")
               + (f", {tier}" if tier != "full" else "")
               + (f", fit to {fit_memory['width']}×{fit_memory['height']}"
                  if fit_memory and fit_memory.get('width') else "")
               + ((f", with {atlas_options['quality']} atlas") if atlas else ""))
    spec = job_runners.GenerationSpec(
        world_id=world_id, out_dir=out_dir, seed=seed, preset=preset,
        atlas=atlas, atlas_options=atlas_options, tier=tier,
        memory_profile=memory_profile,
        world_name=world_name, user_overrides=user_overrides,
        world_brief=world_brief, workshop_shapes=workshop_shapes, restore_faces=restore_faces,
        candidate_shape=shape, candidate_setup=shape_setup,
        foundation_history_id=foundation_history_id,
        foundation_path=foundation_path,
        terrain_bytes=terrain["bytes"] if terrain else None,
        terrain_filename=terrain["filename"] if terrain else "",
        terrain_source_bytes=terrain["source_bytes"] if terrain else None,
        terrain_source_filename=terrain["source_filename"] if terrain else "",
        terrain_preparation=terrain["preparation"] if terrain else None,
        nation_brief=nation_brief, tectonic_intent=tectonic_intent,
        manifest_extras=dict(manifest_extras) if manifest_extras else None,
        planet_profile=inputs["planet_profile"], discover_setup=discover_setup,
        home_fate_language=body.get("lang"),
        home_fate=(body.get("home_fate")
                   if body.get("home_fate") in ("ruined", "recovering") else None),
        fit_grid=((int(fit_memory["width"]), int(fit_memory["height"]))
                  if fit_memory and fit_memory.get("width") and fit_memory.get("height")
                  else None))
    # Only a client that watches publication can offer Stop and swap the map.
    # Imports, kept eras and host planets have their own fixed source grids.
    target = None
    if (body.get("progressive") is True and tier in ("quick", "full")
            and not (terrain or fit_memory or foundation_path or restore_faces
                     or manifest_extras or discovering or workshop_shapes)):
        from dataclasses import replace
        target = spec
        spec = replace(spec, tier="sketch", atlas=False, refine_to=tier)
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset, first_line=opening,
        first_step=Text("Preparing the simulation…"),
        runner=BuildTask(_run_generation, spec, promise, promise_extra), refinement=target,
        kind="generation", cancellable=True, world_dir=out_dir,
        exclusive=True, exclusive_conflict=_generation_conflict,
        memory_estimate_bytes=memory_bytes, world_name=world_name or None,
        subject=(terrain or {}).get("preparation", {}).get("report", {}).get("real_earth"),
        started_response={"seed": seed}))


_EXAMPLE_LAUNCH_LOCK = threading.Lock()


def post_example_world(body: Body, context: Context) -> JsonResponse:
    """Build the example world, or point at the one that already exists.

    It is built on this computer when the author asks: the reference Studio
    needed about 70 seconds and 310 MB for the saved example and its Draft
    plates (``COST`` in world/example_world.py).
    """
    # A second window can arrive before the accepted job has its marker.
    # The build itself runs on the job registry's worker after this handoff.
    with _EXAMPLE_LAUNCH_LOCK:
        return _open_or_start_example(body, context)


def _open_or_start_example(body: Body, context: Context) -> JsonResponse:
    from world.example_world import MANIFEST_KEY, RECIPE, example_state
    from world.manifest import ensure_manifest, update_manifest

    worlds_root = str(_context(context, "worlds_root")())
    state = example_state(worlds_root)
    existing = state.get("world_id")
    if existing is not None:
        if body.get("open_existing") is True:
            return JsonResponse(state)
        return JsonResponse(
            {"status": "exists", "world_id": existing,
             **error_body(Text("This library already has an example world. Delete it first if you want a "
                               "fresh one."))}, 409)

    # No name override: the simulation names the world, as it does for every
    # other project, and the recipe is deterministic so it is always the same.
    response = post_generate(
        dict(RECIPE), context, manifest_extras={MANIFEST_KEY: True})

    # The runner writes its manifest several seconds in, after the config is
    # resolved -- long enough that a status read taken straight after this
    # call would answer "no example here" and offer to build a second one.
    # Marking it the moment the job is accepted closes that window; the
    # runner's own `ensure_manifest` merges into this one rather than
    # replacing it, and `manifest_extras` keeps the marker if this write is
    # ever lost.
    world_id = (response.body or {}).get("world_id")
    if response.status == 200 and world_id:
        world_dir = os.path.join(worlds_root, str(world_id))
        try:
            ensure_manifest(world_dir, world_id=str(world_id),
                            seed=int(RECIPE["seed"]),
                            preset=str(RECIPE["preset"]),
                            project_status="generating")
            update_manifest(world_dir, {MANIFEST_KEY: True})
        except OSError:
            # The marker is an optimisation, not the record of truth. Losing
            # it here only means the status lags until the runner writes it.
            pass
    return response


def post_reseed(world_id: str, world_dir: str, body: Body,
                context: Context) -> JsonResponse:
    """Build a saved world again under a new seed, beside the original.

    The prepared foundation of an imported or drawn world travels straight
    from the world folder, so the coastline is not confirmed a second time.
    ``preview`` returns the plan without launching anything.
    """
    from world.reseed import SCOPES, plan_reseed, public_plan

    worlds_root = str(_context(context, "worlds_root")())
    scope = str(body.get("scope") or "world")
    if scope not in SCOPES:
        return JsonResponse(
            {"error": "scope must be world, story or terrain"}, 400)
    seed = body.get("seed")
    if seed is not None and seed != "":
        seed, error = number_field(body, "seed", 0)
        if error is not None:
            return error
    else:
        seed = None
    try:
        plan = plan_reseed(world_dir, seed=seed, scope=scope)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(Text("Could not read the world: {error}", error=str(exc))), 400)
    if body.get("preview"):
        return JsonResponse({"plan": public_plan(plan)})
    # The saved atlas options pass through the same normaliser as a fresh
    # request, so an old record cannot hand the runner a missing key.
    atlas_options, error = _atlas_options(
        {"atlas_options": plan["atlas_options"]})
    if error is not None:
        return error

    # Named for the world it reseeds; a reseed that renames the world (a new
    # story seed) moves to its own name when the build finishes.
    new_world_id = create_world_identity(
        worlds_root, str(plan["source"].get("name") or ""))
    out_dir = os.path.join(worlds_root, new_world_id)
    terrain = plan["terrain"]
    n_over = len(plan["overrides"])
    opening = (f"[   0.0s] reseeding {plan['source']['name'] or world_id} "
               f"({plan['scope']} scope): seed {plan['seed']}"
               + (f", story seed {plan['story_seed']}"
                  if plan["story_seed"] >= 0 else "")
               + f", preset {plan['preset']}"
               + (f", {n_over} custom setting{'' if n_over == 1 else 's'}"
                  if n_over else "")
               + (", from the confirmed foundation map" if terrain else "")
               + (f", {plan['tier']}" if plan["tier"] != "full" else ""))
    spec = job_runners.GenerationSpec(
        world_id=new_world_id, out_dir=out_dir, seed=plan["seed"],
        preset=plan["preset"], atlas=plan["atlas"],
        atlas_options=atlas_options,
        tier=plan["tier"], world_name="",
        user_overrides=plan["overrides"], world_brief=plan["brief"],
        foundation_history_id="", foundation_path="",
        terrain_bytes=terrain["bytes"] if terrain else None,
        terrain_filename=terrain["filename"] if terrain else "",
        terrain_source_bytes=terrain["source_bytes"] if terrain else None,
        terrain_source_filename=terrain["source_filename"] if terrain else "",
        terrain_preparation=terrain["preparation"] if terrain else None,
        nation_brief=plan["nation_brief"],
        tectonic_intent=plan["tectonic_intent"],
        lineage=plan["lineage"], resolved_config=plan["resolved_config"])
    # The reseed is built on the source world's own grid and settings, so it
    # declares the peak a new build declares, measured on that config.
    memory_bytes = saved_world_estimate_bytes(world_dir)
    if memory_bytes is None:
        memory_bytes = tier_estimate_bytes(plan["tier"])
    return _launch(context, JobLaunch(
        world_id=new_world_id, seed=plan["seed"], preset=plan["preset"],
        first_line=opening, first_step=Text("Preparing the simulation…"),
        runner=BuildTask(job_runners.run_generation, spec),
        kind="generation", cancellable=True, world_dir=out_dir,
        exclusive=True, exclusive_conflict=_generation_conflict,
        memory_estimate_bytes=memory_bytes,
        started_response={
            "seed": plan["seed"], "story_seed": plan["story_seed"],
            "scope": plan["scope"], "source_world_id": world_id,
            "summary": plan["summary"]}))


# ---------------------------------------------------------------------------
# Revision restore, erosion acceptance, resolution upgrade, re-simulation
# ---------------------------------------------------------------------------

def post_revision_restore(world_id: str, world_dir: str, _body: Body,
                          context: Context, *, revision_id: str) -> JsonResponse:
    manifest = load_manifest(world_dir)
    if not manifest:
        return JsonResponse(error_body(Text("World not found")), 404)
    if not any(item.get("id") == revision_id
               for item in manifest.get("revisions", [])):
        return JsonResponse(error_body(Text("Revision not found")), 404)
    try:
        check_revision(world_dir, revision_id)
    except (OSError, ValueError) as exc:
        return JsonResponse({**error_body(exc), "reason": "revision_incomplete"}, 409)
    seed = saved_world_seed(world_dir)
    if seed is None:
        # Restoring re-runs the whole cascade. Without the world's own seed
        # that would rebuild a different planet under the same name, which
        # is worse than declining to restore at all.
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so a revision cannot "
                              "be restored without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    preset = manifest.get("preset") or "balanced"
    spec = world_update_job_runners.RestoreSpec(world_id, world_dir, seed, preset,
                                   revision_id)
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] restoring {revision_id} into {world_id}",
        first_step=Text("Checkpointing the current canon…"),
        runner=BuildTask(world_update_job_runners.run_restore, spec),
        kind="restore", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        started_response={"revision": revision_id}))


def post_erosion_accept(world_id: str, world_dir: str, body: Body,
                        context: Context) -> JsonResponse:
    # Accepting is the only destructive step, and it is the ordinary
    # re-simulation path: the settings are merged into the world's own config
    # and the whole cascade runs again, exactly as a sculpt does. ``preview``
    # names the change and prices the rebuild, for the confirmation before
    # it starts, without running anything (the Climate Lab's apply).
    from world.build_estimate import quote
    from world.build_history import load as load_build_history
    from world.build_stamp import world_generator_notice
    from world.erosion_lab import overrides_for, revision_label, world_settings

    settings = body.get("settings") or {}
    if not isinstance(settings, dict):
        return JsonResponse({"error": "Erosion settings must be an object"}, 400)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to re-simulate from")), 400)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so erosion settings "
                              "cannot be applied without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    current = world_settings(world_dir)
    # A control the request leaves out keeps the world's own value.
    settings = {**current, **settings}
    label = revision_label(settings, current)
    if body.get("preview"):
        atlas = (os.path.isdir(os.path.join(world_dir, "plates"))
                 or os.path.exists(os.path.join(world_dir, "16_atlas_world.png")))
        try:
            estimate = sidecars(quote("rebuild", width=int(saved.get("width") or 0),
                                      height=int(saved.get("height") or 0), atlas=atlas,
                                      history=load_build_history()))
        except (TypeError, ValueError):
            estimate = None
        return JsonResponse({"label": label, "i18n": {"label": label.message()},
                             "current": current, "estimate": estimate,
                             "unchanged": label == revision_label(current, current),
                             "generator": world_generator_notice(world_dir)})
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or body.get("preset") or "balanced"
    updated = dict(saved)
    updated.update(overrides_for(settings))
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, settings, updated)
    # The worker merges the settings into the saved config before it
    # re-simulates, so a refused launch never rewrites the recipe.
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] re-simulating {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="erosion", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        started_response={"label": label, "i18n": {"label": label.message()},
                          "settings": overrides_for(settings)}))


def post_region_wind(world_id: str, world_dir: str, body: Body,
                     context: Context) -> JsonResponse:
    """A region world's what-if prevailing wind (world/whatif_wind.py, TP-7).

    ``action`` "preview" solves the region's rain under the typed
    ``direction`` and ``speed`` and answers with it, labelled a what-if;
    nothing is written. "apply" makes it the world's ``region_wind`` and
    rebuilds the world from its climate onward, keeping the terrain, as a
    Climate Lab change does; the region's tiles follow when it is opened
    again. "undo" puts the wind it replaced back the same way. A
    confirmation's ``estimate`` comes with ``confirm`` false.
    """
    from world import whatif_wind as ww
    from world.build_estimate import quote
    from world.build_history import load as load_build_history
    from world.manifest import update_manifest
    from world.stage_checkpoint import would_resume_climate

    action = str(body.get("action") or "preview")
    if action not in ("preview", "apply", "undo"):
        return JsonResponse(error_body(Text("Choose preview, apply or undo for the what-if wind.")), 400)
    try:
        record = ww.region_record(world_dir)
        if action == "preview":
            return JsonResponse(ww.preview(world_dir, body.get("direction"), body.get("speed")))
        saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        present = ww.normalise(saved.get("region_wind") or ())
        if action == "apply":
            value = ww.setting(ww.parse_direction(body.get("direction")),
                               ww.clean_speed(body.get("speed")), record)
        else:
            value = ww.normalise(record.get("wind_undo") or ())
            if "wind_undo" not in record:
                raise ww.WhatIfWindError("There is no what-if wind to undo on this region.")
    except ww.WhatIfWindError as exc:
        return JsonResponse(error_body(exc), 400)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    if tuple(value) == tuple(present):
        return JsonResponse(error_body(Text("This region already has that wind.")), 400)
    seed = saved_world_seed(world_dir)
    if seed is None or not saved:
        return JsonResponse(error_body(Text("This world does not record the seed it was built with, "
                                            "so its wind cannot be changed without rebuilding a "
                                            "different world.")), 409)
    if value:
        wind = ww.describe(value)
        label = Text("What-if wind from {compass} at {speed} m/s", compass=wind["compass"],
                     speed=wind["speed_ms"])
    else:
        label = Text("The region’s own wind back")
    fields = {"region_wind": list(value)}
    keeps_terrain, _why = would_resume_climate(world_dir, fields)
    try:
        estimate = sidecars(quote("climate_rebuild" if keeps_terrain else "rebuild",
                                  width=int(saved.get("width") or 0),
                                  height=int(saved.get("height") or 0), atlas=False,
                                  history=load_build_history()))
    except (TypeError, ValueError):
        estimate = None
    described = {"label": label, "i18n": {"label": label.message()}, "estimate": estimate,
                 "keeps_terrain": keeps_terrain, "region_wind": list(value),
                 "region": record["region"], "level": record["level"]}
    if not body.get("confirm"):
        return JsonResponse(described)
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    # The one step Undo takes back: the wind this one replaces.
    update_manifest(world_dir, {"region_world": {**record, "wind_undo": list(present)}})
    from world.manifest import load_manifest
    preset = (load_manifest(world_dir) or {}).get("preset") or "balanced"
    updated = {**saved, **fields}
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, fields, updated,
        revision_kind="climate", subject="climate", review=True)
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] re-simulating {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="climate", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
        started_response=described))


def post_climate_apply(world_id: str, world_dir: str, body: Body,
                       context: Context) -> JsonResponse:
    """Rebuild a saved world with a change the Climate Lab compared.

    The Erosion Lab's accept: the change is written into the world's own
    config and the cascade runs again, names following their places and the
    author's edits re-applied, with a restore point named for the change. A
    change of the global rainfall or temperature alone keeps the terrain and
    starts at the climate (``keeps_terrain``), and the finished job carries
    a before-and-after review (``outputs.climate_review``). ``preview`` says
    what it would do and roughly how long it takes, for the confirmation
    before it starts, without running anything.
    """
    from world.build_estimate import quote
    from world.build_history import load as load_build_history
    from world.build_stamp import world_generator_notice
    from world.climate_lab import apply_plan

    changes = body.get("changes")
    if not isinstance(changes, dict) or not changes:
        return JsonResponse(error_body(Text("Climate changes must be an object")), 400)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to rebuild from")), 400)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so a climate change "
                              "cannot be applied without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    try:
        if "orrery_revision" in body:
            from world.orrery_editor import home_plan
            from world.sky_observatory import revision
            if body["orrery_revision"] != revision(world_dir):
                return JsonResponse(error_body(Text("Sky inputs changed; reopen the explorer before saving")), 409)
            plan = home_plan(world_dir, changes)
        else:
            plan = apply_plan(world_dir, changes)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    label = plan["label"]
    # A change of the global rainfall or temperature alone keeps the terrain
    # and starts at the climate (world/climate_rebuild.py).
    from world.stage_checkpoint import would_resume_climate
    keeps_terrain, _why = would_resume_climate(world_dir, plan["fields"])
    if "sky_moons" in plan:
        keeps_terrain = False  # the tide inputs invalidate the saved checkpoint
    # A rebuild redraws the atlas plates a world already has
    # (world/override._rebuild_atlas_request), so the estimate counts them.
    atlas = (os.path.isdir(os.path.join(world_dir, "plates"))
             or os.path.exists(os.path.join(world_dir, "16_atlas_world.png")))
    try:
        estimate = sidecars(quote("climate_rebuild" if keeps_terrain else "rebuild",
                                  width=int(saved.get("width") or 0),
                                  height=int(saved.get("height") or 0), atlas=atlas,
                                  history=load_build_history()))
    except (TypeError, ValueError):
        estimate = None
    # The change's name with its message beside it (world/ui_text.py).
    described = {"label": label, "i18n": {"label": label.message()}, "changed": plan["changed"],
                 "estimate": estimate, "keeps_terrain": keeps_terrain}
    if body.get("preview"):
        return JsonResponse({**described,
                             "generator": world_generator_notice(world_dir)})
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or "balanced"
    updated = dict(saved)
    updated.update(plan["fields"])
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, plan["fields"], updated,
        revision_kind="climate", subject="climate", review=True, disc=plan.get("disc"),
        sky_moons=plan.get("sky_moons"), sky_revision=body.get("orrery_revision"))
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] re-simulating {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="climate", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
        started_response=described))


def post_rules_apply(world_id: str, world_dir: str, body: Body,
                     context: Context) -> JsonResponse:
    """Rebuild a saved world under other rules of the world or its own biomes.

    ``rules`` is ``{field: value}`` over the Rules of the world, and
    ``custom_biomes`` the world's whole list of its own biomes (absent keeps
    them). Written into the world's config and rebuilt like a Climate Lab
    change: a change to the biomes' lines or biomes alone keeps the terrain
    and starts at the climate. ``preview`` says what it would do and roughly
    how long it takes, without running anything.
    """
    if "wildlife" not in body:
        return _start_rules_rebuild(world_id, world_dir, body, context)
    from world.document_lock import DocumentBusy, document_lock
    from world.manifest import content_revision

    wildlife = body["wildlife"]
    if not isinstance(wildlife, Mapping):
        return JsonResponse(error_body(Text("Choose a species to edit.")), 400)
    try:
        with document_lock(world_dir):
            revision = content_revision(os.path.join(world_dir, "world_config.json"))
            if wildlife.get("revision") != revision:
                return JsonResponse(error_body(Text("The species rules changed. Open the editor again to see the current rules.")), 409)
            return _start_rules_rebuild(world_id, world_dir, body, context)
    except DocumentBusy as exc:
        return JsonResponse(error_body(exc), 409)


def _start_rules_rebuild(world_id: str, world_dir: str, body: Body,
                         context: Context) -> JsonResponse:
    from world.build_estimate import quote
    from world.build_history import load as load_build_history
    from world.build_stamp import world_generator_notice
    from world.custom_biomes import rules_plan
    from world.stage_checkpoint import would_resume_climate

    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to rebuild from")), 400)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so its rules "
                              "cannot be changed without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    try:
        plan = rules_plan(world_dir, body.get("rules"), body.get("custom_biomes"),
                          wildlife=body.get("wildlife"), incoming_species=body.get("custom_species"))
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    label = Text("Rules of the world changed")
    keeps_terrain, _why = would_resume_climate(world_dir, plan["fields"])
    atlas = (os.path.isdir(os.path.join(world_dir, "plates"))
             or os.path.exists(os.path.join(world_dir, "16_atlas_world.png")))
    try:
        estimate = sidecars(quote("climate_rebuild" if keeps_terrain else "rebuild",
                                  width=int(saved.get("width") or 0),
                                  height=int(saved.get("height") or 0), atlas=atlas,
                                  history=load_build_history()))
    except (TypeError, ValueError):
        estimate = None
    described = {"label": label, "i18n": {"label": label.message()}, "changed": plan["changed"],
                 "estimate": estimate, "keeps_terrain": keeps_terrain}
    if body.get("preview"):
        return JsonResponse({**described, "generator": world_generator_notice(world_dir)})
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or "balanced"
    updated = dict(saved)
    updated.update({name: (list(value) if isinstance(value, tuple) else value)
                    for name, value in plan["fields"].items()})
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, plan["fields"], updated,
        revision_kind="rules", subject="rules")
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] re-simulating {world_id} — rules of the world",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="rules", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
        started_response=described))


def post_coast_lab_apply(world_id: str, world_dir: str, body: Body,
                         context: Context) -> JsonResponse:
    """Rebuild a saved world with the coast settings the Coast Lab tried.

    The Climate Lab's apply: the settings are written into the world's own
    config and the whole cascade runs again, names following their places
    and the author's edits re-applied, with a restore point named for the
    change. ``preview`` says what it would do and roughly how long it takes,
    for the confirmation before it starts, without running anything.
    """
    from world.build_estimate import quote
    from world.build_history import load as load_build_history
    from world.build_stamp import world_generator_notice
    from world.coast_lab import apply_plan

    settings = body.get("settings")
    if not isinstance(settings, dict) or not settings:
        return JsonResponse(error_body(Text("Coast settings must be an object")), 400)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to rebuild from")), 400)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so coast settings "
                              "cannot be applied without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    try:
        plan = apply_plan(world_dir, settings)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    label = plan["label"]
    atlas = (os.path.isdir(os.path.join(world_dir, "plates"))
             or os.path.exists(os.path.join(world_dir, "16_atlas_world.png")))
    try:
        estimate = sidecars(quote("rebuild", width=int(saved.get("width") or 0),
                                  height=int(saved.get("height") or 0), atlas=atlas,
                                  history=load_build_history()))
    except (TypeError, ValueError):
        estimate = None
    described = {"label": label, "i18n": {"label": label.message()}, "changed": plan["changed"],
                 "estimate": estimate}
    if body.get("preview"):
        return JsonResponse({**described,
                             "generator": world_generator_notice(world_dir)})
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or "balanced"
    updated = dict(saved)
    updated.update(plan["fields"])
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, plan["fields"], updated,
        revision_kind="coast", subject="coast")
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] re-simulating {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="coast", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
        started_response=described))


def post_health_repair(world_id: str, world_dir: str, body: Body,
                       context: Context) -> JsonResponse:
    """Rebuild a saved world with the setting a health finding's repair names.

    The Coast Lab's apply for a health finding (world/health_repair.py): the
    setting is written into the world's own config and the whole cascade runs
    again, with a restore point named for the repair. ``preview`` measures
    how far the repair reaches on the saved world and how long the rebuild
    takes, for the confirmation before it starts, without writing anything.
    """
    if "basin_action" in body:
        return _post_basin_repair(world_id, world_dir, body, context)

    from world.build_estimate import plates_to_draw, quote
    from world.build_history import load as load_build_history
    from world.build_stamp import world_generator_notice
    from world.health_repair import repair_plan, repair_preview, said

    check_id = body.get("check_id")
    if not isinstance(check_id, str) or not check_id:
        return JsonResponse(error_body(Text("Name the health finding to repair")), 400)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to rebuild from")), 400)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so a repair cannot be "
                              "applied without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    try:
        plan = repair_plan(world_dir, check_id)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    label = str(plan["label"])
    atlas = (os.path.isdir(os.path.join(world_dir, "plates"))
             or os.path.exists(os.path.join(world_dir, "16_atlas_world.png")))
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    if not isinstance(summary, dict):
        summary = {}
    try:
        estimate = sidecars(quote("rebuild", width=int(saved.get("width") or 0),
                                  height=int(saved.get("height") or 0), atlas=atlas,
                                  history=load_build_history(),
                                  plates=plates_to_draw(summary) if atlas else None,
                                  finish=summary.get("atlas_render")))
    except (TypeError, ValueError):
        estimate = None
    described = {"label": label, "changed": plan["changed"], "estimate": estimate,
                 "check_id": check_id,
                 **({"i18n": plan["i18n"]} if "i18n" in plan else {})}
    if body.get("preview"):
        return JsonResponse({**described,
                             "preview": said(repair_preview(world_dir, plan)),
                             "generator": world_generator_notice(world_dir)})
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or "balanced"
    updated = dict(saved)
    updated.update(plan["fields"])
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, plan["fields"], updated,
        revision_kind="health_repair", subject="health_repair", repair=plan["attempt"])
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] re-simulating {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="health_repair", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
        started_response=described))


def _post_basin_repair(world_id, world_dir, body, context):
    from world.health_repair import basin_plan
    from world.world_reproduction import enabled

    action = body.get("basin_action")
    if action not in ("preview", "apply", "undo"):
        return JsonResponse(error_body(Text("Choose preview, apply or undo for the basin repair.")), 400)
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "")
    row = next((item for item in manifest.get("revisions", []) if item.get("id") == revision), {})
    try:
        if action == "undo":
            previous = (row.get("metadata") or {}).get("basin_repair_before")
            if row.get("kind") != "basin_repair" or not previous or body.get("revision") != revision:
                return JsonResponse(error_body(Text("This basin repair is no longer the active revision.")), 409)
            check_revision(world_dir, previous)
            seed = saved_world_seed(world_dir)
            if seed is None:
                return JsonResponse(error_body(Text("This world has no saved configuration to rebuild from")), 409)
            spec = world_update_job_runners.RestoreSpec(
                world_id, world_dir, seed, manifest.get("preset") or "balanced", previous, revision)
            return _launch(context, JobLaunch(
                world_id=world_id, world_dir=world_dir, seed=seed, preset=spec.preset,
                first_line=f"[   0.0s] restoring {previous} into {world_id}",
                first_step=Text("Undoing the basin repair…"),
                runner=BuildTask(world_update_job_runners.run_restore, spec),
                kind="restore", cancellable=False, world_conflict=_project_conflict(world_id),
                started_response={"revision": previous}))
        if enabled(world_dir):
            return JsonResponse(error_body(Text("This world has fixed ground and cannot accept an outlet cut.")), 409)
        if not revision:
            return JsonResponse(error_body(Text("Create a world checkpoint before planning a basin repair.")), 409)
        check_revision(world_dir, revision)
        if action == "preview":
            preview, _ = basin_plan(world_dir, body.get("pit"))
            return JsonResponse({"preview": preview})
        if body.get("revision") != revision or not isinstance(body.get("token"), str):
            return JsonResponse(error_body(Text("This world changed after the outlet was previewed. Preview it again.")), 409)
        pit, token = body.get("pit"), body["token"]
        if type(pit) is not int or not re.fullmatch(r"[0-9a-f]{24}", token):
            return JsonResponse(error_body(Text("Preview the basin outlet before applying it.")), 400)
        preview, _ = basin_plan(world_dir, pit)
        if token != preview["token"]:
            return JsonResponse(error_body(Text("This world changed after the outlet was previewed. Preview it again.")), 409)
        seed = saved_world_seed(world_dir)
        if seed is None:
            return JsonResponse(error_body(Text("This world has no saved configuration to rebuild from")), 409)
    except RuntimeError as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    spec = world_update_job_runners.ResimulateSpec(
        world_id, world_dir, seed, manifest.get("preset") or "balanced", {}, "append", local=True,
        basin_repair=preview)
    return _launch(context, JobLaunch(
        world_id=world_id, world_dir=world_dir, seed=seed, preset=spec.preset,
        first_line=f"[   0.0s] applying basin outlet in {world_id}",
        first_step=Text("Applying the basin outlet…"),
        runner=BuildTask(world_update_job_runners.run_resimulate, spec),
        kind="resimulate", cancellable=True, world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
        started_response={"revision": revision}))


def post_generated_lore(world_id: str, world_dir: str, body: Body,
                        context: Context) -> JsonResponse:
    """Take the generated lore out of a saved world, or ask for it again.

    The setting is saved in the world's config, so every later rebuild keeps
    to it, and the story is rebuilt from the saved simulation: the stage
    checkpoint does not key on it (world/stage_checkpoint.PUBLISH_ONLY_FIELDS).
    The author's own lore edits are re-applied on top, as after any rebuild.
    """
    from world.config import SETTING_CHOICES

    mode = str((body or {}).get("mode") or "").strip().lower()
    choices = [key for key, _label in SETTING_CHOICES["generated_lore"]]
    if mode not in choices:
        return JsonResponse({"error": "mode must be " + " or ".join(choices)}, 400)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to rebuild from")), 400)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so its lore cannot be "
                              "rebuilt without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    if str(saved.get("generated_lore") or "suggestions") == mode and not body.get("retry"):
        published = read_json(os.path.join(world_dir, "world_lore.json"), None)
        if published is None or (isinstance(published, dict)
                                 and published.get("generated_lore", "suggestions") == mode):
            return JsonResponse({**error_body(Text("This world already has that setting")),
                                 "mode": mode, "reason": "unchanged"}, 409)
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or "balanced"
    label = (Text("Generated lore removed") if mode == "none"
             else Text("Generated lore suggested again"))
    updated = dict(saved)
    updated["generated_lore"] = mode
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, {"generated_lore": mode},
        updated, revision_kind="generated_lore", subject="generated_lore")
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] rebuilding the story of {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="lore", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        started_response={"label": label, "mode": mode}))


#: What the saved-world choices are called where an author sees them: the
#: same words as Create, Advanced settings and the command palette
#: (world/config.SETTING_CHOICES).
CIVILISATION_LABELS = dict(SETTING_CHOICES["civilisation"])
REALM_SOURCE_LABELS = dict(SETTING_CHOICES["realm_source"])
#: Which roads a saved world has: two switches, build_roads (the generated
#: network) and drawn_roads (the roads drawn with the Sculptor's Road tool),
#: asked as one question.
ROAD_LABELS = {"generated": "Generated roads", "authored": "Only the roads I draw",
               "none": "No roads"}
ROAD_SETTINGS = {"generated": {"build_roads": True, "drawn_roads": True},
                 "authored": {"build_roads": False, "drawn_roads": True},
                 "none": {"build_roads": False, "drawn_roads": False}}


#: Which sea lanes, asked the same way: build_sea_lanes (lanes routed
#: between the harbours) and drawn_sea_lanes (the lanes the author drew with
#: the Road tool or brought with an imported map).
LANE_LABELS = {"generated": "Sea lanes between ports", "authored": "Only my sea lanes",
               "none": "No sea lanes"}
LANE_SETTINGS = {"generated": {"build_sea_lanes": True, "drawn_sea_lanes": True},
                 "authored": {"build_sea_lanes": False, "drawn_sea_lanes": True},
                 "none": {"build_sea_lanes": False, "drawn_sea_lanes": False}}


def roads_of(saved: Mapping[str, Any]) -> str:
    """Which of the three road answers a saved setting is."""
    if bool(saved.get("build_roads", True)):
        return "generated"
    return "authored" if bool(saved.get("drawn_roads", True)) else "none"


def lanes_of(saved: Mapping[str, Any]) -> str:
    """Which of the three sea-lane answers a saved setting is."""
    if bool(saved.get("build_sea_lanes", True)):
        return "generated"
    return "authored" if bool(saved.get("drawn_sea_lanes", True)) else "none"


def _realms_choice(saved: Mapping[str, Any]) -> dict:
    return {"civilisation": str(saved.get("civilisation") or "full"),
            "realm_source": str(saved.get("realm_source") or "generated"),
            "build_realms": bool(saved.get("build_realms", True)),
            "build_roads": bool(saved.get("build_roads", True)),
            "drawn_roads": bool(saved.get("drawn_roads", True)),
            "build_sea_lanes": bool(saved.get("build_sea_lanes", True)),
            "drawn_sea_lanes": bool(saved.get("drawn_sea_lanes", True))}


def _author_route_counts(world_dir: str) -> dict:
    """How many of the author's roads and sea lanes this world has (applied,
    switched on), by who made them: ``roads_drawn`` (the Road tool or the
    blank canvas), ``roads_imported`` (an imported GeoJSON or Azgaar map), and
    the same for sea lanes. Routes a drawing or a map brought are counted
    before the next rebuild hands them over (world/recipe_roads.py)."""
    from world.recipe_roads import counts, pending
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    rows = overrides.get("feature_removals") if isinstance(overrides, Mapping) else None
    rows = [row for row in rows or [] if isinstance(row, Mapping)]
    present = {str(row.get("id")) for row in rows}
    return counts(rows + [row for row in pending(world_dir) if row["id"] not in present])


def road_join_km(saved: Mapping[str, Any]) -> float:
    """How far from a town the Road tool joins an end, on this world's grid
    (world/settlement.author_route_join_km): the same number the rebuild
    uses, so the preview and the build agree."""
    from world.settlement import author_route_join_km
    try:
        height = max(1, int(saved.get("height") or 0))
        radius = float(saved.get("radius_km") or 6371.0)
    except (TypeError, ValueError):
        height, radius = 0, 6371.0
    if height <= 1:
        return author_route_join_km(0.0)
    return round(author_route_join_km(math.pi * radius / height), 3)


def realms_setting(world_dir: str) -> dict:
    """A saved world's Realms & settlements, as the world dashboard shows it.

    The choices in its config and how many realms the last build founded, so
    the dashboard, the Lore editor and the Sculptor can say "Only the realms
    you draw · 2 realms" from the world they already loaded.
    """
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return {"available": False}
    choice = _realms_choice(saved)
    return {"available": True, **choice, "roads": roads_of(choice),
            "sea_lanes": lanes_of(choice), "road_join_km": road_join_km(saved),
            "counts": _realm_counts(world_dir)}


def _realm_counts(world_dir: str) -> dict:
    """How many realms the saved world has, and how many the author described."""
    # The shared parse the world record has just read (read_shared_json):
    # counting its realms parsed the whole summary a second time.
    from world.manifest import read_shared_json
    summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") if isinstance(summary, Mapping) else None
    realms = (names or {}).get("realms") if isinstance(names, Mapping) else None
    brief = read_json(os.path.join(world_dir, "nation_brief.json"), {}) or {}
    briefed = [realm for realm in (brief.get("realms") or [])
               if isinstance(realm, Mapping)] if isinstance(brief, Mapping) else []
    return {
        "realms": len(realms) if isinstance(realms, Mapping) else 0,
        "briefed": len(briefed),
        "drawn": sum(1 for realm in briefed if realm.get("border")),
        **_author_route_counts(world_dir),
    }


def post_civilisation(world_id: str, world_dir: str, body: Body,
                      context: Context) -> JsonResponse:
    """Choose which realms and towns a saved world has, and rebuild its peoples.

    Two questions, one route (Realms & settlements on the world dashboard,
    the Lore editor, the Sculptor's Realm tool and the command palette all
    send here):

    - ``realm_source``: ``generated`` (realms grow from the world's own
      hearths around the author's) or ``authored`` (only the realms the
      author drew, briefed or seated; every generated hearth stays a town).
      ``clear: true`` is "Clear generated realms" and ``keep: true`` is
      "Keep generated realms"; neither touches the towns.
    - ``civilisation``: ``full`` (generated towns), ``authored`` (only the
      places the author placed) or ``none`` (a physical world).

    ``build_realms`` switches realm borders off altogether ("No realm
    borders"). ``roads`` is ``generated`` (the least-cost network, and the
    roads the author drew), ``authored`` (only the author's roads: drawn
    with the Road tool, on the blank canvas, or imported) or ``none``
    (build_roads and drawn_roads), and ``sea_lanes`` asks the same of the
    shipping lanes (build_sea_lanes and drawn_sea_lanes): a world built
    without roads gets them back here. All of them are saved in the world's
    config, so every later rebuild keeps to them, and the rebuild starts at the peoples when the
    saved ground answers it: none of them is read by tectonics, climate or
    hydrology (world/stage_checkpoint.CIVILISATION_FIELDS), so the terrain is
    the one the world already had.
    """
    from world.stage_checkpoint import peoples_price

    body = body or {}
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to rebuild from")), 400)
    current = _realms_choice(saved)
    wanted = dict(current)
    if body.get("authored_world") is True:
        current.update(generated_lore=saved.get("generated_lore", "suggestions"),
                       generated_languages=saved.get("generated_languages", True))
        wanted.update(civilisation="authored", realm_source="authored", build_realms=True,
                      generated_lore="none", generated_languages=False)
    if "civilisation" in body:
        mode = str(body.get("civilisation") or "").strip().lower()
        if mode not in CIVILISATION_LABELS:
            return JsonResponse(
                {"error": "civilisation must be " + ", ".join(CIVILISATION_LABELS)}, 400)
        wanted["civilisation"] = mode
    if "realm_source" in body:
        source = str(body.get("realm_source") or "").strip().lower()
        if source not in REALM_SOURCE_LABELS:
            return JsonResponse(
                {"error": "realm_source must be " + ", ".join(REALM_SOURCE_LABELS)}, 400)
        wanted["realm_source"] = source
    if "build_realms" in body:
        if not isinstance(body.get("build_realms"), bool):
            return JsonResponse({"error": "build_realms must be true or false"}, 400)
        wanted["build_realms"] = body["build_realms"]
    if "roads" in body:
        roads = str(body.get("roads") or "").strip().lower()
        if roads not in ROAD_LABELS:
            return JsonResponse(
                {"error": "roads must be " + ", ".join(ROAD_LABELS)}, 400)
        wanted.update(ROAD_SETTINGS[roads])
    if "sea_lanes" in body:
        lanes = body.get("sea_lanes")
        lanes = str(lanes).strip().lower() if isinstance(lanes, str) else None
        if lanes not in LANE_LABELS:
            return JsonResponse(
                {"error": "sea_lanes must be " + ", ".join(LANE_LABELS)}, 400)
        wanted.update(LANE_SETTINGS[lanes])
    if body.get("clear") and body.get("keep"):
        return JsonResponse({"error": "clear and keep ask for opposite things"}, 400)
    if body.get("clear"):
        # Clear generated realms: the author's realms only, borders on so the
        # ones they draw next are grown. The towns are left as they are.
        wanted.update(realm_source="authored", build_realms=True)
    elif body.get("keep"):
        wanted.update(realm_source="generated", build_realms=True)
    counts = _realm_counts(world_dir)
    labels = {"civilisation": CIVILISATION_LABELS, "realm_source": REALM_SOURCE_LABELS,
              "roads": ROAD_LABELS, "sea_lanes": LANE_LABELS}
    if body.get("preview"):
        price = peoples_price(world_dir, settings=wanted)
        return JsonResponse({"current": current, "wanted": wanted, "price": price,
                             "counts": counts, "labels": labels})
    found_drawn = bool(body.get("found_drawn"))
    if wanted == current and not found_drawn:
        return JsonResponse({**error_body(Text("This world already has that setting")),
                             "current": current, "reason": "unchanged"}, 409)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so its peoples cannot "
                              "be rebuilt without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    price = peoples_price(world_dir, settings=wanted)
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or "balanced"
    if wanted == current:
        # The Sculptor's Realm tool: the realms drawn onto the realm roster
        # are founded by rebuilding the peoples, the settings as they are.
        label = Text("The realms you drew founded")
    elif body.get("authored_world") is True:
        label = Text("Keep terrain and use my own peoples and lore")
    elif body.get("clear"):
        label = Text("Generated realms cleared")
    elif body.get("keep"):
        label = Text("Generated realms kept")
    # The choices' own words are catalogue messages too (the settings sheet's).
    elif wanted["civilisation"] != current["civilisation"]:
        label = Text("Towns and settlements: {choice}",
                     choice=Text(CIVILISATION_LABELS[wanted['civilisation']]))
    elif roads_of(wanted) != roads_of(current):
        label = Text("Roads: {choice}", choice=Text(ROAD_LABELS[roads_of(wanted)]))
    elif lanes_of(wanted) != lanes_of(current):
        label = Text("Sea lanes: {choice}", choice=Text(LANE_LABELS[lanes_of(wanted)]))
    elif wanted["build_realms"] != current["build_realms"] and not wanted["build_realms"]:
        label = Text("Realm borders switched off")
    elif wanted["realm_source"] != current["realm_source"]:
        label = Text("Realms: {choice}", choice=Text(REALM_SOURCE_LABELS[wanted['realm_source']]))
    else:
        label = Text("Realm borders generated again")
    updated = dict(saved)
    updated.update(wanted)
    changed = {key: value for key, value in wanted.items() if current[key] != value}
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, changed, updated,
        revision_kind="civilisation", subject="civilisation")
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] rebuilding the peoples of {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="civilisation", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        started_response={"label": label, "civilisation": wanted["civilisation"],
                          "realm_source": wanted["realm_source"],
                          "build_realms": wanted["build_realms"],
                          "roads": roads_of(wanted),
                          "sea_lanes": lanes_of(wanted), "price": price,
                          "counts": counts}))


def post_naming_families(world_id: str, world_dir: str, body: Body,
                         context: Context) -> JsonResponse:
    """Choose which language families a saved world names in, and rename it.

    ``allowed`` (empty: classic families and authored tongues) and ``forbidden`` are
    family ids, including optional inspirations and ``tongue:<id>``, as
    Create's brief holds them. Both are saved in the world's settings and its
    brief, so every later rebuild keeps to them. Only the names read them
    (world/stage_checkpoint.PUBLISH_ONLY_FIELDS), so the rebuild starts at
    the names, and every generated name in a tongue the world no longer
    speaks is drawn again (world/name_continuity.carry); names the author
    chose are theirs and stay. ``preview`` prices it without running.
    """
    from world.lexicon import naming_rules
    from world.stage_checkpoint import names_price

    body = body or {}
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to rebuild from")), 400)
    rules = naming_rules(world_dir)
    known = [row["id"] for row in rules["catalog"]]
    automatic = [row["id"] for row in rules["catalog"] if not row.get("optional")]

    def families(name: str) -> list[str]:
        value = body.get(name, rules[name])
        if not isinstance(value, list):
            raise ValueError(f"{name} must be a list of language families")
        unknown = [str(item) for item in value if str(item) not in known]
        if unknown:
            raise ValueError("Not a language family of this world: " + ", ".join(unknown))
        return [key for key in known if key in {str(item) for item in value}]

    try:
        allowed, forbidden = families("allowed"), families("forbidden")
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    if set(allowed) & set(forbidden):
        return JsonResponse(error_body(Text("A family cannot be both allowed and forbidden")), 400)
    if not [key for key in (allowed or automatic) if key not in forbidden]:
        return JsonResponse(error_body(Text("At least one language family must remain available")), 400)
    settings = {"name_allowed_families": tuple(allowed),
                "name_forbidden_families": tuple(forbidden)}
    current = {"allowed": rules["allowed"], "forbidden": rules["forbidden"]}
    wanted = {"allowed": allowed, "forbidden": forbidden}
    if body.get("preview"):
        return JsonResponse({"current": current, "wanted": wanted,
                             "price": names_price(world_dir, settings=settings),
                             "catalog": rules["catalog"]})
    if wanted == current:
        return JsonResponse({**error_body(Text("This world already names in those families")),
                             "current": current, "reason": "unchanged"}, 409)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so its names cannot be"
                              " rebuilt without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    price = names_price(world_dir, settings=settings)
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or "balanced"
    labels = {row["id"]: row["label"] for row in rules["catalog"]}
    said = []
    if allowed:
        said.append("only " + ", ".join(labels[key] for key in allowed))
    if forbidden:
        said.append("never " + ", ".join(labels[key] for key in forbidden))
    label = "Language families: " + ("; ".join(said) if said else "any family")
    updated = dict(saved)
    updated.update(name_allowed_families=allowed, name_forbidden_families=forbidden)
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, wanted, updated,
        revision_kind="naming", subject="naming",
        brief_updates={"naming": {"allowed_families": allowed,
                                  "forbidden_families": forbidden}})
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] renaming {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="naming", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        started_response={"label": label, **wanted, "price": price}))


def post_nation_tongues(world_id: str, world_dir: str, body: Body,
                        context: Context) -> JsonResponse:
    """Rename the nations whose language the author changed, in it.

    The choices are already saved (PATCH nation-tongue, lore_overrides
    ``realm_tongues``); only the names read them, so the rebuild starts at
    the names: terrain, climate, rivers, borders and towns stay as they are,
    and each changed nation's generated names are drawn again in its
    language (world/name_continuity.speech_changed). Names the author chose
    stay. ``preview`` prices it without running.
    """
    from world.nations import tongues_pending
    from world.stage_checkpoint import names_price

    body = body or {}
    saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    if not isinstance(saved, dict) or not saved:
        return JsonResponse(
            error_body(Text("This world has no saved configuration to rebuild from")), 400)
    pending = tongues_pending(world_dir)
    if body.get("preview"):
        return JsonResponse({"pending": pending, "price": names_price(world_dir)})
    if not pending:
        return JsonResponse({**error_body(Text("Every nation already speaks the language chosen for it")),
                             "reason": "unchanged"}, 409)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so its names cannot be"
                              " rebuilt without rebuilding a different world.")),
            "reason": "no_seed",
        }, 409)
    price = names_price(world_dir)
    manifest = load_manifest(world_dir) or {}
    preset = manifest.get("preset") or "balanced"
    realms = ((read_json(os.path.join(world_dir, "world_summary.json"), {}) or {})
              .get("names") or {}).get("realms") or {}
    said = [str(realms.get(key) or key) for key in pending]
    label = (Text("Nation languages: {names} and {count} more", names=", ".join(said[:4]), count=len(said) - 4)
             if len(said) > 4 else Text("Nation languages: {names}", names=", ".join(said)))
    refused = _held_world_refusal(world_dir)
    if refused is not None:
        return refused
    spec = world_update_job_runners.ErosionAcceptSpec(
        world_id, world_dir, seed, preset, label, {"realm_tongues": pending}, dict(saved),
        revision_kind="naming", subject="naming")
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] renaming {world_id} — {label}",
        first_step=label,
        runner=BuildTask(_run_edit, spec),
        kind="naming", cancellable=False, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        started_response={"label": label, "pending": pending, "price": price}))


def post_upgrade_resolution(source_world_id: str, source_dir: str, body: Body,
                            context: Context) -> JsonResponse:
    from world.resolution_upgrade import resolution_upgrade_plan

    worlds_root = str(_context(context, "worlds_root")())
    try:
        target_tier = normalise_tier(body.get("tier") or "full")
        terrain_mode = body.get("terrain_mode", "recipe")
        if not isinstance(terrain_mode, str) or terrain_mode not in {"recipe", "keep_ground"}:
            raise ValueError("Terrain mode must be recipe or keep_ground.")
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    try:
        upgrade_plan = resolution_upgrade_plan(source_dir, target_tier, terrain_mode)
        seed = saved_world_seed(source_dir)
        if seed is None:
            raise ValueError(
                "This world does not record the seed needed for a full rebuild.")
        source_manifest = load_manifest(source_dir) or {}
        preset = str(source_manifest.get("preset") or "balanced")
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 409)

    # A finer grid changes simulated results, so it gets a new opaque project
    # identity.  The Quick world remains an exact, untouched fallback rather
    # than being treated as a rendering cache.
    # Named as the Library will list it: "<source> - Full simulation".
    source_name = str(source_manifest.get("name") or f"World {seed}")
    target_world_id = create_world_identity(
        worlds_root, f"{source_name} - {target_tier.capitalize()} simulation")
    target_dir = os.path.join(worlds_root, target_world_id)
    spec = world_update_job_runners.ResolutionUpgradeSpec(
        source_world_id, source_dir, target_world_id, target_dir, seed, preset,
        target_tier, terrain_mode)
    return _launch(context, JobLaunch(
        world_id=target_world_id, seed=seed, preset=preset,
        first_line=(f"[   0.0s] rebuilding {source_world_id} at "
                    f"{target_tier} simulation resolution"),
        first_step=Text("Copying the saved world recipe…"),
        runner=BuildTask(world_update_job_runners.run_resolution_upgrade, spec),
        kind="resolution_upgrade", cancellable=True, world_dir=target_dir,
        exclusive=True, exclusive_conflict=_generation_conflict,
        memory_estimate_bytes=saved_world_estimate_bytes(source_dir, target_tier),
        started_response={"source_world_id": source_world_id, "seed": seed,
                          "resolution_upgrade": upgrade_plan}))


def post_resimulate(world_id: str, world_dir: str, body: Body,
                    context: Context) -> JsonResponse:
    preset = body.get("preset", "balanced")
    overrides = body.get("overrides") or {}
    if not isinstance(overrides, dict):
        return JsonResponse({"error": "Sculpt overrides must be an object"}, 400)
    override_strategy = str(
        body.get("override_strategy") or "append").strip().lower()
    if override_strategy not in {"append", "replace"}:
        return JsonResponse({
            "error": "override_strategy must be append or replace",
        }, 400)
    recovery = body.get("recovery") is True
    # "local" (the default) rebuilds only the area the edits reach when that
    # is a small part of the world (world/edit_influence.py); "whole" is the
    # review's "Rebuild the whole world instead".
    rebuild_scope = str(body.get("rebuild_scope") or "local").strip().lower()
    if rebuild_scope not in {"local", "whole"}:
        return JsonResponse({"error": "rebuild_scope must be local or whole"}, 400)
    if recovery:
        from world.rebuild_recovery import offer
        plan = offer(world_dir)
        if not plan or not plan["available"]:
            return JsonResponse({"error": (plan or {}).get("reason") or "This world does not need recovery.",
                                 "reason": "recovery_unavailable"}, 409)
        if overrides or override_strategy != "append":
            return JsonResponse(error_body(Text("Recovery rebuilds the saved edits without replacing them.")), 400)

    # Replacing the durable operation list is safe only if the browser edited
    # the same revision that is still active on disk.
    manifest = load_manifest(world_dir) or {}
    current_revision = str(manifest.get("active_revision") or "legacy")
    expected_revision = body.get("active_revision")
    if override_strategy == "replace" and expected_revision is None:
        return JsonResponse({
            **error_body(Text("Replacing applied edits requires the active revision that was loaded in the "
                              "editor.")),
            "active_revision": current_revision,
        }, 400)
    if (expected_revision is not None
            and str(expected_revision) != current_revision):
        return JsonResponse({
            **error_body(Text("This world changed after the edit list was loaded. Reload it before applying "
                              "changes.")),
            "expected_revision": str(expected_revision),
            "active_revision": current_revision,
        }, 409)
    from world.override import validate_sculpt_protection, validate_range_path
    from world.sculpt_stroke import validate_stroke
    try:
        for operation in overrides.get("elevation_nudges", []):
            if not isinstance(operation, dict):
                continue
            if operation.get("mode") == "protect":
                validate_sculpt_protection(operation)
            elif operation.get("mode") == "range":
                validate_range_path(operation)
            elif operation.get("mode") == "stroke":
                validate_stroke(operation)
            elif operation.get("mode") == "fold":
                from world.continent_sculpt import validate_fold
                validate_fold(operation)
            elif operation.get("mode") == "built_island":
                from world.built_islands import validate as validate_built_island
                validate_built_island(operation)
            elif operation.get("mode") in ("island", "cut_water"):
                from world.crisp_coasts import validate as validate_coast
                validate_coast(operation)
            elif operation.get("mode") == "island_move":
                from world.island_moves import validate as validate_island_move
                validate_island_move(operation)
            elif operation.get("mode") == "plate_motion":
                from world.plate_motion import validate as validate_plate_motion
                validate_plate_motion(operation)
            elif operation.get("mode") == "mountain_guide":
                from world.mountain_guide import validate as validate_mountain_guide
                validate_mountain_guide(operation)
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), status=400)
    from world.world_reproduction import check_submission
    try:
        check_submission(world_dir, overrides, merge_existing=override_strategy == "append")
    except ValueError as exc:
        return JsonResponse({**error_body(exc), "reason": "held_world"}, 409)

    # The seed is the world's, never the request's. A client that omitted it
    # used to get a hard-coded default, which re-simulated a different planet
    # under the same name and id and overwrote the manifest's seed with it.
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({
            **error_body(Text("This world does not record the seed it was built with, so it cannot be "
                              "re-simulated without becoming a different world.")),
            "reason": "no_seed",
        }, 409)
    requested = body.get("seed")
    if requested is not None:
        try:
            requested = int(requested)
        except (TypeError, ValueError):
            return JsonResponse(error_body(Text("Seed must be a whole number")), 400)
        if requested != seed:
            return JsonResponse({
                **error_body(Text("The editor was opened on a different seed than this world records. Reload"
                                  " the world before applying edits.")),
                "reason": "seed_mismatch",
                "requested_seed": requested, "seed": seed,
            }, 409)
    spec = world_update_job_runners.ResimulateSpec(
        world_id, world_dir, seed, preset, overrides, override_strategy, recovery=recovery,
        local=rebuild_scope == "local" and not recovery,
        require_whole_ground=rebuild_scope == "whole" and not recovery)
    # Two re-simulations of one world write the same directory. The registry
    # refuses the second rather than letting them interleave.
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f"[   0.0s] re-simulating {world_id} with your edits",
        first_step=Text("Rebuilding saved world…") if recovery else Text("Applying sculpt edits…"),
        runner=BuildTask(world_update_job_runners.run_resimulate, spec,
                         while_starting=world_update_job_runners.show_brush if spec.local else None),
        # Cancellable while it is only simulating; the worker withdraws the
        # offer itself once it starts rewriting the world's files.
        kind="world_recovery" if recovery else "resimulate", cancellable=True, world_dir=world_dir,
        world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
        started_response={"seed": seed,
                          "override_strategy": override_strategy,
                          "rebuild_scope": rebuild_scope}))


def _prepare_terrain_foundation(world_dir: str, body: Body,
                                *, revision_dir: str | None = None
                                ) -> tuple[dict[str, Any] | None, JsonResponse | None]:
    """Validate a terrain-foundation request and optionally read/preview plates."""
    from world.tectonic_guide import read as read_plates, preview
    manifest = load_manifest(revision_dir or world_dir) or {}
    revision = str(manifest.get('active_revision') or 'legacy')
    if str(body.get('active_revision') or '') != revision:
        return None, JsonResponse(error_body(Text("This world changed. Reload it before keeping terrain or "
                                                  "applying plates.")), 409)
    if body.get('action') not in {'inspect', 'apply', 'keep'}:
        return None, JsonResponse(error_body(Text("Choose inspect, apply or keep.")), 400)
    from world.world_reproduction import enabled as preserved_world
    if body.get('action') != 'keep' and preserved_world(world_dir):
        return None, JsonResponse(error_body(Text("This world is keeping its rivers, settlements and lore. Choose "
                                                  "World overview → Rebuild settings → Keep terrain only before "
                                                  "changing its plates.")), 409)
    guide = None
    try:
        if body.get('action') != 'keep':
            from world.upload_stream import UploadError, resolve_upload
            if body.get('upload_id'):
                try:
                    uploaded = resolve_upload(str(body['upload_id']))
                except UploadError as exc:
                    raise ValueError(str(exc)) from exc
                data: Any = uploaded.path
                plate_name = str(body.get('name') or uploaded.filename or 'plates.png')
            else:
                url = str(body.get('data_url') or '')
                header, separator, encoded = url.partition(',')
                if not separator or not header.startswith('data:') or not header.endswith(';base64') or len(encoded) > 24 * 1024 * 1024:
                    raise ValueError('Choose a plate map PNG or JPEG under 18 MB.')
                data = base64.b64decode(encoded, validate=True)
                plate_name = str(body.get('name') or 'plates.png')
            with np.load(os.path.join(world_dir, 'world_data.npz'), allow_pickle=False) as saved:
                land = np.asarray(saved['land'], bool)
            guide = read_plates(data, plate_name,
                                {'field': land.astype(float)},
                                format=str(body.get('format') or 'boundary-lines'))
            guide['authored_land'] = land
            guide['report'].update(schema_version=1, supplied_height_priority=True, regional=False)
            if body['action'] == 'inspect':
                return None, JsonResponse({'report': guide['report'], 'preview_data_url': preview(guide['plate_id'], land),
                                           'active_revision': revision})
        seed = saved_world_seed(world_dir)
        if seed is None:
            raise ValueError('This world does not record its seed.')
    except (ValueError, TypeError, OSError, KeyError, binascii.Error) as exc:
        return None, JsonResponse({'error': str(exc)}, 400)
    return {
        'manifest': manifest,
        'revision': revision,
        'guide': guide,
        'seed': seed,
        'preset': str(manifest.get('preset') or 'balanced'),
        'preserve_world': body.get('preserve_world') is True,
    }, None


def post_terrain_foundation(world_id: str, world_dir: str, body: Body,
                            context: Context, *,
                            system_root: str | None = None,
                            ring_id: str | None = None) -> JsonResponse:
    """Apply reviewed plates on the current saved terrain, or keep it alone."""
    prepared, early = _prepare_terrain_foundation(world_dir, body, revision_dir=system_root)
    if early is not None:
        return early
    assert prepared is not None
    revision = prepared['revision']
    guide = prepared['guide']
    seed = prepared['seed']
    preset = prepared['preset']
    foundation = {
        'active_revision': revision,
        'guide': guide,
        'preserve_world': prepared['preserve_world'],
        **({'ring_id': ring_id} if ring_id else {}),
    }
    spec = world_update_job_runners.ResimulateSpec(
        world_id, world_dir, seed, preset, {}, 'append',
        terrain_foundation=foundation,
        system_root=system_root)
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=f'[   0.0s] keeping current terrain for {world_id}',
        first_step=Text("Keeping saved heights and coastline…"),
        runner=BuildTask(world_update_job_runners.run_resimulate, spec),
        kind='resimulate', cancellable=True, world_dir=system_root or world_dir,
        world_conflict=_project_conflict(world_id),
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir)))


def post_duplicate_world(world_id: str, world_dir: str, body: Body,
                         context: Context) -> JsonResponse:
    """Duplicate world: a full copy under a new name (world/manager.duplicate_world).

    Refused while a job runs on the world, so the copy is never taken of a
    world half rewritten."""
    from world.jobs import REGISTRY
    from world.manager import duplicate_world
    if REGISTRY.status_snapshot(world_id, "", 0).get("status") in {"running", "queued"}:
        return JsonResponse({**error_body(Text("Wait for the running job to finish first.")),
                             "reason": "busy"}, 409)
    try:
        return JsonResponse(duplicate_world(os.path.basename(world_dir),
                                            (body or {}).get("name")), 201)
    except FileNotFoundError:
        return JsonResponse(error_body(Text("World not found")), 404)
    except (ValueError, FileExistsError) as exc:
        return JsonResponse(error_body(exc), 409)
    except OSError as exc:
        return JsonResponse(error_body(exc), 500)


def post_version_update(world_id: str, world_dir: str, body: Body,
                        context: Context) -> JsonResponse:
    """Update to this version: keep a copy, then rebuild with this generator.

    ``preview`` answers what the confirmation says (how long, what changed
    in the generator, the copy's name, disk room) without starting. Nothing
    is offered for a world this generator made, a later one made, or a copy
    an earlier update kept (world/version_update.py).
    """
    from world import version_update as update

    worlds_root = str(_context(context, "worlds_root")())
    body = body or {}
    if body.get("action") == "put-back":
        # On a kept copy: use it again in its world's place; the updated
        # world goes to Trash.
        from world.jobs import REGISTRY
        kept = update.kept_from(load_manifest(world_dir)) or {}
        for busy in (world_id, str(kept.get("world_id") or "")):
            if busy and REGISTRY.status_snapshot(busy, "", 0).get("status") in {
                    "running", "queued"}:
                return JsonResponse({**error_body(Text("Wait for the running job to finish first.")),
                                     "reason": "busy"}, 409)
        try:
            return JsonResponse(update.put_back(worlds_root, world_id))
        except (ValueError, RuntimeError) as exc:
            return JsonResponse(error_body(exc), 409)
        except OSError as exc:
            return JsonResponse(error_body(exc), 500)
    planned = update.plan(world_dir, worlds_root)
    if planned is None:
        manifest = load_manifest(world_dir) or {}
        if update.kept_from(manifest):
            error, reason = ("This is a previous version kept by an update; "
                             "it stays as it is."), "kept_version"
        elif not manifest:
            error, reason = "This folder is not a saved world.", "not_a_world"
        else:
            error, reason = ("This world is already made with this "
                             "version's generator."), "current"
        return JsonResponse({"error": error, "reason": reason}, 409)
    if body.get("preview"):
        return JsonResponse(planned)
    if not planned["available"]:
        return JsonResponse({"error": planned["reason"], "reason": "unavailable",
                             "plan": planned}, 409)
    seed = saved_world_seed(world_dir)
    if seed is None:
        return JsonResponse({**error_body(Text("This world does not record its seed.")),
                             "reason": "no_seed"}, 409)
    manifest = load_manifest(world_dir) or {}
    preset = str(manifest.get("preset") or "balanced")
    keep_id = create_world_identity(worlds_root, planned["keep"]["name"])
    keep_dir = os.path.join(worlds_root, keep_id)
    spec = world_update_job_runners.VersionUpdateSpec(
        world_id, world_dir, seed, preset, keep_id, keep_dir,
        planned["keep"]["name"])
    return _launch(context, JobLaunch(
        world_id=world_id, seed=seed, preset=preset,
        first_line=(f"[   0.0s] updating {world_id} from "
                    f"{planned['made_with']} to {planned['running']}"),
        first_step=Text("Keeping a copy as {name}…", name=planned['keep']['name']),
        runner=BuildTask(world_update_job_runners.run_version_update, spec),
        # Cancellable while it copies and simulates; the worker withdraws
        # the offer once it starts rewriting the world's files.
        kind="version_update", cancellable=True, world_dir=world_dir,
        exclusive=True, exclusive_conflict=_generation_conflict,
        memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
        world_conflict=_project_conflict(world_id),
        started_response={"seed": seed, "keep": planned["keep"],
                          "made_with": planned["made_with"],
                          "running": planned["running"]}))


def post_rebuild_drafts(world_id: str, world_dir: str, body: Body, context: Context) -> JsonResponse:
    from world import rebuild_drafts as drafts
    try:
        action = body.get("action")
        if action in ('accept', 'adopt'):
            from world.rebuild_identity import project
            from world.rebuild_name_apply import validate
            folder, state = drafts._own(world_dir, body.get('id'))
            job = drafts.REGISTRY.status_snapshot(state['target_id'], '', 0)
            if job.get('kind') == 'rebuild_accept' and job.get('status') in {'running', 'queued'}:
                return JsonResponse({'status': 'started', 'draft_id': state['id']})
            with drafts.LOCK:
                folder, state = drafts._own(world_dir, body.get('id'))
                report = (project(state) or {}).get('reference_impact') or {}
                if state['status'] == 'ready' and (report.get('name_transfer_count') or report.get('canon_transfer_count')):
                    if drafts.signature(world_dir, state.get('signature_version', 1)) != state['source_signature']:
                        raise RuntimeError('The source world changed. Build a fresh draft.')
                    validate(folder/'world', report)
                    from world.rebuild_canon import validate as validate_canon
                    validate_canon(folder/'world', report)
                    saving = 'Replacing the world with its rebuilt draft' if action == 'adopt' else 'Saving the rebuilt copy'
                    return _launch(context, JobLaunch(
                        world_id=state['target_id'], seed=state['seed'], preset=state['preset'],
                        first_line=f'{saving} with reviewed canon and names' if report.get('canon_transfer_count') else f'{saving} with reviewed settlement names',
                        first_step=(Text("Preparing a temporary copy for canon transfer…")
                                    if report.get('canon_transfer_count')
                                    else Text("Preparing a temporary copy for name transfer…")),
                        runner=lambda handle: drafts.run_name_accept(handle, world_dir, state['id'], action),
                        kind='rebuild_accept', cancellable=False, world_dir=str(folder),
                        exclusive=True, exclusive_conflict=_generation_conflict,
                        started_response={'draft_id': state['id']}))
        if action != "start":
            return JsonResponse(drafts.act(world_dir, body.get("id"), action, body))
        folder, state, created = drafts.reserve(world_dir, body, body.get("id"))
        if not created:
            return JsonResponse(drafts.public(world_dir, state))
        response = _launch(context, JobLaunch(
            world_id=state["target_id"], seed=state["seed"], preset=state["preset"],
            first_line="Building an isolated comparison draft", first_step=Text("Copying the saved world…"),
            runner=BuildTask(drafts.run, world_dir, state["id"]),
            kind="rebuild_draft", cancellable=True, world_dir=str(folder),
            exclusive=True, exclusive_conflict=_generation_conflict,
            memory_estimate_bytes=saved_world_estimate_bytes(world_dir),
            started_response={"draft_id": state["id"]}))
        if response.status >= 400:
            state.update(status="failed", error="Another job prevented this draft from starting.")
            drafts._write(folder, state)
        return response
    except RuntimeError as error:
        return JsonResponse(error_body(error), 409)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)


def _restore_adapter(world_id: str, world_dir: str, body: Body,
                     context: Context) -> JsonResponse:
    revision_id = str(context.get("_revision_id", lambda: "")())
    return post_revision_restore(
        world_id, world_dir, body, context, revision_id=revision_id)


WORLD_JOB_ROUTES = (
    _world_route('/api/worlds/{world_id}/export/atlas_pdf', 'export/atlas_pdf', post_pdf_atlas),
    _world_route("/api/worlds/{world_id}/rebuild-drafts", "rebuild-drafts", post_rebuild_drafts),
    _world_route("/api/worlds/{world_id}/atlas/render-variants",
                 "atlas/render-variants", post_atlas_render_variants),
    _world_route("/api/worlds/{world_id}/atlas/render-unlabelled",
                 "atlas/render-unlabelled", post_atlas_render_unlabelled),
    _world_route("/api/worlds/{world_id}/atlas/render-deferred",
                 "atlas/render-deferred", post_atlas_render_deferred),
    _world_route("/api/worlds/{world_id}/player-atlas/render",
                 "player-atlas/render", post_player_atlas_render),
    _world_route("/api/worlds/{world_id}/city-plans/render",
                 "city-plans/render", post_city_plans_render),
    _world_route("/api/worlds/{world_id}/history/run", "history/run", post_living_history),
    JobRoute("/api/worlds/{world_id}/continents/{path}/generate",
             re.compile(r"^/api/worlds/(?P<world_id>[^/]+)/continents/"
                        r"(?P<path>[^/]+)/generate$"),
             post_continent_generate),
    JobRoute("/api/worlds/{world_id}/continents/{path}/detail",
             re.compile(r"^/api/worlds/(?P<world_id>[^/]+)/continents/"
                        r"(?P<path>[^/]+)/detail$"),
             post_continent_detail),
    JobRoute("/api/worlds/{world_id}/continents/{path}/slope-detail",
             re.compile(r"^/api/worlds/(?P<world_id>[^/]+)/continents/"
                        r"(?P<path>[^/]+)/slope-detail$"),
             post_continent_slope_detail),
    _world_route("/api/worlds/{world_id}/world-slope-detail", "world-slope-detail",
                 post_world_slope_detail),
    _world_route("/api/worlds/{world_id}/region-world", "region-world",
                 post_region_world_build),
    _world_route("/api/worlds/{world_id}/region-world/wind", "region-world/wind",
                 post_region_wind),
    JobRoute("/api/worlds/{world_id}/region-maps/{path}/generate",
             re.compile(r"^/api/worlds/(?P<world_id>[^/]+)/region-maps/"
                        r"(?P<path>[^/]+)/generate$"),
             post_region_generate),
    _world_route("/api/worlds/{world_id}/render-studio/render",
                 "render-studio/render", post_render_studio_render),
    _world_route("/api/worlds/{world_id}/large-map/export", "large-map/export",
                 post_large_map_export),
    _world_route("/api/worlds/{world_id}/seasonal-plates/export", "seasonal-plates/export",
                 post_seasonal_plates_export),
    _world_route("/api/worlds/{world_id}/web-exports", "web-exports", post_web_export),
    JobRoute("/api/worlds/{world_id}/revisions/{path}/restore",
             re.compile(r"^/api/worlds/(?P<world_id>[^/]+)/revisions/"
                        r"(?P<path>[^/]+)/restore$"),
             _restore_adapter),
    _world_route("/api/worlds/{world_id}/erosion-lab/accept",
                 "erosion-lab/accept", post_erosion_accept),
    _world_route("/api/worlds/{world_id}/climate-apply",
                 "climate-apply", post_climate_apply),
    _world_route("/api/worlds/{world_id}/rules-apply",
                 "rules-apply", post_rules_apply),
    _world_route("/api/worlds/{world_id}/coast-lab/apply",
                 "coast-lab/apply", post_coast_lab_apply),
    _world_route("/api/worlds/{world_id}/health-repair",
                 "health-repair", post_health_repair),
    _world_route("/api/worlds/{world_id}/generated-lore",
                 "generated-lore", post_generated_lore),
    _world_route("/api/worlds/{world_id}/civilisation",
                 "civilisation", post_civilisation),
    _world_route("/api/worlds/{world_id}/naming-families",
                 "naming-families", post_naming_families),
    _world_route("/api/worlds/{world_id}/nation-tongues",
                 "nation-tongues", post_nation_tongues),
    _world_route("/api/worlds/{world_id}/upgrade-resolution",
                 "upgrade-resolution", post_upgrade_resolution),
    _world_route("/api/worlds/{world_id}/terrain-foundation", "terrain-foundation",
                 post_terrain_foundation),
    _world_route("/api/worlds/{world_id}/resimulate", "resimulate",
                 post_resimulate),
    _world_route("/api/worlds/{world_id}/reseed", "reseed", post_reseed),
    _world_route("/api/worlds/{world_id}/version-update", "version-update",
                 post_version_update),
    _world_route("/api/worlds/{world_id}/duplicate", "duplicate", post_duplicate_world),
    # A flat world's Sculpt marks, and its whole rebuild with them
    # (studio_routes/flat_worlds.py).
    _world_route("/api/worlds/{world_id}/world-setup", "world-setup", apply_setup),
    _world_route("/api/worlds/{world_id}/flat-sculpt", "flat-sculpt",
                 lambda world_id, world_dir, body, context: _flat_worlds().post_flat_sculpt(
                     world_id, world_dir, body, context)),
)
GLOBAL_JOB_ROUTES = (
    JobRoute("/api/animations", re.compile(r"^/api/animations$"),
             lambda _world_id, _world_dir, body, context: post_animation(
                 body, context), requires_world=False),
    JobRoute("/api/generate", re.compile(r"^/api/generate$"),
             lambda _world_id, _world_dir, body, context: post_generate(
                 body, context), requires_world=False),
    JobRoute("/api/region-world/host", re.compile(r"^/api/region-world/host$"),
             lambda _world_id, _world_dir, body, context: post_region_world_host(
                 body, context), requires_world=False),
    JobRoute("/api/real-earth/build", re.compile(r"^/api/real-earth/build$"),
             lambda _world_id, _world_dir, body, context: post_real_earth(
                 body, context), requires_world=False),
    JobRoute("/api/example-world", re.compile(r"^/api/example-world$"),
             lambda _world_id, _world_dir, body, context: post_example_world(
                 body, context), requires_world=False),
    # Create's flat-world sheet: an ordinary generation job of a flat world.
    JobRoute("/api/flat-world/build", re.compile(r"^/api/flat-world/build$"),
             lambda _world_id, _world_dir, body, context: _flat_worlds().post_flat_world_build(
                 body, context), requires_world=False),
    # Discover's curated worlds: an ordinary generation job of one recipe.
    JobRoute("/api/discover/download", re.compile(r"^/api/discover/download$"),
             lambda _world_id, _world_dir, body, context: _discover().post_discover_download(
                 body), requires_world=False),
    JobRoute("/api/discover/open-share", re.compile(r"^/api/discover/open-share$"),
             lambda _world_id, _world_dir, body, context: _discover().post_open_shared(
                 body, context), requires_world=False),
    JobRoute("/api/discover/share", re.compile(r"^/api/discover/share$"),
             lambda _world_id, _world_dir, body, context: _discover().post_discover_share(
                 body, context), requires_world=False),
    JobRoute("/api/discover/build", re.compile(r"^/api/discover/build$"),
             lambda _world_id, _world_dir, body, context: _discover().post_discover_build(
                 body, context), requires_world=False),
)


def _flat_worlds():
    from studio_routes import flat_worlds
    return flat_worlds


def _discover():
    from studio_routes import discover
    return discover


def dispatch_job_route(
    path: str,
    *,
    body: Body | None,
    worlds_root: str,
    context: Context | None = None,
) -> JsonResponse | None:
    """Dispatch a registered background-job POST, or return None."""

    for route in GLOBAL_JOB_ROUTES:
        if route.expression.fullmatch(path):
            return route.adapter("", "", body or {}, context or {})
    for route in WORLD_JOB_ROUTES:
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        params = match.groupdict()
        world_id = params["world_id"]
        world_dir, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        assert world_dir is not None
        adapter_context = dict(context or {})
        if "path" in params:
            revision = params["path"]
            adapter_context["_revision_id"] = lambda: revision
            adapter_context["_path"] = lambda: revision
        return route.adapter(world_id, world_dir, body or {}, adapter_context)
    return None
