"""Global synchronous POST actions: candidate search, previews, checks."""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
import math
import os
import re
import subprocess
from typing import Any
import zipfile

from studio_routes.parsers import JsonResponse, error_text
from world.ui_text import Text, error_body, sidecars


Body = Mapping[str, Any]
Context = Mapping[str, Callable[..., Any]]


@dataclass(frozen=True)
class ActionRoute:
    pattern: str
    expression: re.Pattern[str]
    adapter: Callable[[Body, Mapping[str, str], Context], JsonResponse]


def _context(context: Context, name: str) -> Callable[..., Any]:
    callback = context.get(name)
    if callback is None:
        raise RuntimeError(f"Action route lacks context {name}")
    return callback


def number_field(body: Body, name: str, default: Any, *,
                 cast: Callable[[Any], Any] = int) -> tuple[Any, JsonResponse | None]:
    """Coerce one request field, or return the stable 400 answer.

    Several endpoints called ``int()`` straight on a request field, which
    raised out of the handler and left the client with a dropped connection
    instead of a reason.
    """
    raw = body.get(name, default)
    if raw is None:
        raw = default
    try:
        value = cast(raw)
    except (TypeError, ValueError, OverflowError):
        return None, JsonResponse({"error": f"{name} must be a number"}, 400)
    if cast is float and not math.isfinite(value):
        return None, JsonResponse(
            {"error": f"{name} must be a finite number"}, 400)
    return value, None


# ---------------------------------------------------------------------------
# Candidate search and previews
# ---------------------------------------------------------------------------

def progressive_search(body: Body, runner: Callable) -> JsonResponse | None:
    """Opt-in progress on the existing endpoint; synchronous callers stay valid."""
    from world.search_jobs import SEARCH_JOBS
    if body.get("job_id"):
        # ``since``: the revision the browser already has, so a poll carries
        # only what changed (world/search_jobs.py).
        payload, status = SEARCH_JOBS.poll(body["job_id"], cancel=bool(body.get("cancel")),
                                           since=body.get("since") or 0)
        return JsonResponse(payload, status)
    if body.get("progressive"):
        def held(progress: Any, cancelled: Any) -> Any:
            # The job's own thread, where the policy is read.
            with card_policy(body):
                return runner(progress, cancelled)
        payload, status = SEARCH_JOBS.launch(held)
        return JsonResponse(payload, status)
    return None


def card_policy(body: Body) -> Any:
    """Low memory draws a search's cards one at a time; any other run draws
    them side by side when the machine has room (world/search_workers.py)."""
    from world.low_memory import worker_policy
    return worker_policy(body.get("memory_profile"))


def post_scan(body: Body, _params: Mapping[str, str],
              _context: Context) -> JsonResponse:
    from world.preview import scan_batch

    seeds = body.get("seeds", [60613])
    preset = body.get("preset", "balanced")
    width = body.get("width", 240)
    height = body.get("height", 120)
    overrides = body.get("overrides", None)
    results = scan_batch(seeds, preset=preset, width=width, height=height,
                         overrides=overrides)
    return JsonResponse({"results": results})


def _search_inputs(body: Body) -> dict[str, Any]:
    """The search's structural inputs, read the way the build reads its own."""
    from world.generation_inputs import structural_inputs
    inputs = structural_inputs(body)
    return {"expert_overrides": inputs["overrides"],
            "planet_profile": inputs["planet_profile"],
            "tectonic_intent": inputs["tectonic_intent"]}


def post_search(body: Body, _params: Mapping[str, str],
                _context: Context) -> JsonResponse:
    from world.search import search_candidates, wire_result
    from world.search_seed_plan import prepare
    import math
    diversity = body.get('diversity_weight',48.)
    if (isinstance(diversity,bool) or not isinstance(diversity,(int,float))
            or not math.isfinite(diversity) or not 0<=diversity<=96):
        return JsonResponse(error_body(Text("Search diversity must be between 0 and 96.")),400)
    # Read once, here, so a bad request never starts a job; the search
    # trusts what it is given.
    try:
        seed_plan, count, budget = prepare(body.get('seed_plan'), body.get('count', 12),
                                           body.get('budget', 30))
    except (TypeError,ValueError,OverflowError) as error:
        return JsonResponse(error_body(error),400)

    progressive = progressive_search(body, lambda progress, cancelled: wire_result(search_candidates(
        body.get("brief"), count=count, budget=budget,
        diversity_weight=body.get('diversity_weight',48.),
        search_seed=body.get("search_seed", 60613),
        seed_plan=seed_plan,
        width=min(480, max(60, int(body.get("width", 240)))),
        height=min(240, max(30, int(body.get("height", 120)))),
        **_search_inputs(body),
        taste_profile=body.get("taste_profile") or {},
        on_progress=progress, cancelled=cancelled)))
    if progressive is not None:
        return progressive

    with card_policy(body):
        result = search_candidates(
            body.get("brief"),
            diversity_weight=body.get('diversity_weight',48.),
            count=count,
            budget=budget,
            search_seed=body.get("search_seed", 60613),
            seed_plan=seed_plan,
            width=body.get("width", 240),
            height=body.get("height", 120),
            **_search_inputs(body),
            taste_profile=body.get("taste_profile") or {},
        )
    return JsonResponse(wire_result(result))


#: How long the server is quiet before a process's first search pace is
#: timed, and the longest it waits for that. A small laptop takes 10 to 20 s
#: to open a world the first time: at 8 s the cards were drawn in the middle
#: of it, two seconds of processor time its map was waiting for.
PACE_QUIET_SECONDS = 0.3
PACE_QUIET_LIMIT_SECONDS = 45.0


def post_search_pace(_body: Body, _params: Mapping[str, str],
                     _context: Context) -> JsonResponse:
    """What a candidate search costs on this machine (world/preview.py
    search_pace): Create's search-depth labels are worked out from it."""
    from world.preview import pace_measured, search_pace
    if not pace_measured():
        # Timed once the server is quiet: Create's sheet asks for it as the
        # app starts, and its two cards (0.35-0.6 s of the interpreter)
        # were drawn beside the reopened world's first reads, which waited
        # for them. Timed on a quiet server, the labels are truer too.
        from world.server_activity import wait_for_quiet
        wait_for_quiet(PACE_QUIET_SECONDS, PACE_QUIET_LIMIT_SECONDS, besides=1)
    return JsonResponse(search_pace())


def post_variations(body: Body, _params: Mapping[str, str],
                    _context: Context) -> JsonResponse:
    from world.search import controlled_variations, wire_result

    # Polls carry only the opaque search ID, never rerun the parent search.
    if body.get("job_id"):
        return progressive_search(body, lambda *_args: None)

    parent_seed, error = number_field(body, "parent_seed", 60613)
    if error is not None:
        return error
    width, error = number_field(body, "width", 240)
    if error is not None:
        return error
    height, error = number_field(body, "height", 120)
    if error is not None:
        return error
    width, height = min(480, max(60, width)), min(240, max(30, height))

    from world.variation_controls import prepare
    try:
        variation_options, count, budget = prepare(body.get('variation_options'), body.get('count', 24))
    except (TypeError,ValueError,OverflowError) as error:
        return JsonResponse({'error': str(error)}, 400)

    progressive = progressive_search(body, lambda progress, cancelled: wire_result(controlled_variations(
        parent_seed, body.get("brief"), count=count, budget=budget,
        variation_options=variation_options,
        width=width, height=height,
        **_search_inputs(body),
        taste_profile=body.get("taste_profile") or {},
        on_progress=progress, cancelled=cancelled)))
    if progressive is not None:
        return progressive
    with card_policy(body):
        result = controlled_variations(
            parent_seed, body.get("brief"),
            variation_options=variation_options,
            count=count,
            budget=budget,
            width=width,
            height=height,
            **_search_inputs(body),
            taste_profile=body.get("taste_profile") or {},
        )
    return JsonResponse(wire_result(result))


def post_import_candidates(body: Body, _params: Mapping[str, str],
                           context: Context) -> JsonResponse:
    """Candidates for an imported or drawn map (world/import_candidates.py).

    The request is the build's own: the map upload and the structural
    inputs, without a seed. ``plan_only`` draws two seeds and says what the
    map leaves to choose; otherwise ``count`` cards of a seed stream. Both
    run as progressive searches behind the memory gate, like Generate's.
    """
    if body.get("job_id"):
        return progressive_search(body, lambda *_args: None)
    from studio_routes.jobs import _terrain_upload
    from world.import_candidates import COUNTS, search
    from world.generation_inputs import structural_inputs
    plan_only = body.get("plan_only") is True
    count = body.get("count", 12)
    if isinstance(count, bool) or count not in COUNTS:
        return JsonResponse(error_body(Text("Choose 6, 9 or 12 candidates.")), 400)
    search_seed, error = number_field(body, "search_seed", 60613)
    if error is not None:
        return error
    if not 0 <= search_seed <= 2_147_483_647:
        return JsonResponse({"error": "search_seed must be between 0 and 2147483647"}, 400)
    try:
        terrain = _terrain_upload(body.get("terrain_import"),
                                  str(_context(context, "worlds_root")()))
    except (ValueError, TypeError, binascii.Error, OSError) as exc:
        return JsonResponse(error_body(exc), 400)
    inputs = structural_inputs(body)
    if inputs["brief"]:
        from world.brief import build_refusal
        refusal = build_refusal(inputs["brief"])
        if refusal:
            return JsonResponse(error_body(refusal), 400)

    def run(progress: Callable[[dict[str, Any]], None] | None,
            cancelled: Callable[[], bool] | None) -> dict[str, Any]:
        return search(inputs, terrain, count=count, search_seed=search_seed,
                      plan_only=plan_only, on_progress=progress, cancelled=cancelled)

    progressive = progressive_search(body, run)
    if progressive is not None:
        return progressive
    return JsonResponse(run(None, None))


def post_preview(body: Body, _params: Mapping[str, str],
                 _context: Context) -> JsonResponse:
    from world.brief import normalize_brief, validate_brief
    from world.generation_inputs import (compiled_overrides, inputs_hash,
                                         intent_as_built, structural_inputs)
    from world.metrics import evaluate_brief_contract, story_affordances
    from world.preview import generate_preview

    seed, error = number_field(body, "seed", 60613)
    if error is not None:
        return error
    tier = body.get("tier")
    if tier is not None:
        from world.generation_quality import normalise_tier
        try:
            tier = normalise_tier(tier)
        except (TypeError, ValueError) as exc:
            return JsonResponse(error_body(exc), 400)
    preset = body.get("preset", "balanced")
    width = body.get("width", 720)
    height = body.get("height", 360)
    # The width the picture shows at, in device pixels: the picture is drawn
    # for it; the grid and its measurements are not touched.
    picture = {"picture_width": body["picture_width"]} if body.get("picture_width") else {}
    # The build's own structural inputs, read the way the search reads them:
    # a preview of a seed is the world that seed builds, drawn smaller.
    inputs = structural_inputs(body)
    intent = intent_as_built(inputs["tectonic_intent"])
    brief = inputs["brief"]
    if brief:
        from world.climate_zones import zone_plan
        from world.composition import compose
        preset, overrides = compiled_overrides(inputs)
        normalised = normalize_brief(brief)
        # Placed climates are applied and measured here as on the cards.
        zones = zone_plan(normalised)
        preview = generate_preview(seed, preset=preset, width=width,
                                   height=height, overrides=overrides,
                                   **({"tier": tier} if tier is not None else {}),
                                   tectonic_intent=intent,
                                   climate_zones=zones["applied"],
                                   measured_zones=zones["measured"],
                                   region_briefs=normalised.get("region_briefs"),
                                   mountain_guide=normalised.get("mountain_guide") or None,
                                   **picture)
        preview["contract"] = evaluate_brief_contract(
            normalised, preview["metrics"], inputs["planet_profile"],
            effective_config=compose(normalised, inputs["planet_profile"], inputs["overrides"])["config"])
        preview["story_affordances"] = story_affordances(
            preview["metrics"], preset, normalised.get("avoid"), planet_profile=inputs["planet_profile"])
        preview["brief_messages"] = validate_brief(brief)
    else:
        # No brief: the land shape, the planet, then the Advanced changes,
        # composed as a brief-less build composes them.
        preset, overrides = compiled_overrides(inputs, preset=preset)
        preview = generate_preview(seed, preset=preset, width=width,
                                   height=height, overrides=overrides,
                                   **({"tier": tier} if tier is not None else {}),
                                   tectonic_intent=intent, **picture)
    preview["inputs_hash"] = inputs_hash(inputs)
    return JsonResponse(preview)


def post_shape_preview(body: Body, _params: Mapping[str, str],
                       context: Context) -> JsonResponse:
    from world.candidate_shape import request
    terrain = None
    if "terrain_import" in body:
        from .jobs import _terrain_upload
        from PIL import Image
        if body.get("action") != "open":
            return JsonResponse({"error": "invalid"}, 400)
        body = dict(body)
        try:
            terrain = _terrain_upload(body.pop("terrain_import"), str(_context(context, "worlds_root")()))
        except (ValueError, TypeError, binascii.Error, OSError, Image.DecompressionBombError):
            return JsonResponse({"error": "source"}, 400)
    if isinstance(body.get("recipe"), dict) and body["recipe"].get("workshop") == "disc":
        return JsonResponse(*request(body, root=str(_context(context, "worlds_root")()), terrain=terrain))
    return JsonResponse(*request(body, terrain=terrain))


def post_strait_preview(body: Body, _params: Mapping[str, str],
                        _context: Context) -> JsonResponse:
    from world.candidate_strait import inspect

    seed, error = number_field(body, "seed", 60613)
    if error is not None:
        return error
    try:
        return JsonResponse(inspect(seed, body))
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        return JsonResponse(error_body(exc), 400)


# ---------------------------------------------------------------------------
# Planning and inspection helpers
# ---------------------------------------------------------------------------

def post_edit_plan(body: Body, _params: Mapping[str, str],
                   context: Context) -> JsonResponse:
    """What a batch of pending edits would rebuild.  Read-only."""

    from world.build_history import load as load_build_history
    from world.config import CONFIG
    from world.edit_plan import plan as edit_plan
    from studio_routes.creation import studio_grid

    edits = body.get("edits")
    if edits is not None and not isinstance(edits, dict):
        return JsonResponse({"error": "Pending edits must be an object"}, 400)
    fields = body.get("settings_fields")
    if fields is not None and not isinstance(fields, list):
        return JsonResponse(error_body(Text("Settings fields must be a list")), 400)
    tier = str(body.get("tier") or "full")
    grid = studio_grid(CONFIG, tier)
    # Priced against a world, a batch that leaves the simulation's inputs as
    # they were starts at the names (world/stage_checkpoint.py).
    resumes, resume_reason = False, "no world was named"
    at_peoples = False
    saved_stage = None
    priced_world = None
    local_share = None
    local_ground = None
    plates = whole_plates = atlas_finish = None
    whole_reason = None
    atlas = bool(body.get("atlas"))
    if body.get("world_id") and not fields:
        from studio_routes.request import resolve_world_directory
        world_dir, problem = resolve_world_directory(
            str(_context(context, "worlds_root")()), str(body.get("world_id")))
        if problem is None:
            priced_world = world_dir
            # A rebuild runs on the world's own grid and redraws the plates
            # it has, as the rebuild review prices it (world/sculpt_review.py),
            # not at the tier Create's header happens to show: a Quick world
            # was quoted a Full rebuild of a quarter of an hour.
            from world.generation_quality import tier_for_grid
            from world.manifest import read_json
            saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
            try:
                grid = (int(saved["width"]), int(saved["height"]))
                tier = tier_for_grid(grid[0])
            except (KeyError, TypeError, ValueError):
                pass
            atlas = (os.path.isdir(os.path.join(world_dir, "plates"))
                     or os.path.isfile(os.path.join(world_dir, "16_atlas_world.png")))
            from world.override import _merge_overrides, get_world_overrides
            from world.stage_checkpoint import would_resume, would_resume_terrain
            try:
                stored = get_world_overrides(world_dir)
                merged = _merge_overrides(stored, edits or {})
                resumes, resume_reason = would_resume(world_dir, merged)
                at_peoples = (not resumes) and would_resume_terrain(world_dir, merged)[0]
                if not resumes:
                    from world.stage_points import planned_after
                    saved_stage = planned_after(world_dir, merged, at_peoples=at_peoples)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                resumes, resume_reason = False, f"the world could not be read ({type(exc).__name__})"
            else:
                # A batch that reaches a small part of the world rebuilds only
                # that part (world/edit_influence.py), priced as such.
                if not resumes and not at_peoples:
                    from world.edit_influence import analyse
                    try:
                        influence = analyse(world_dir, stored, merged)
                    except (OSError, ValueError, TypeError, KeyError):
                        influence = None
                    if influence is not None and influence.local:
                        local_share = influence.report["share_of_world"]
                        local_ground = influence.masks["ground"]
                    elif influence is not None:
                        # Why the whole world, said where the price is: an
                        # edit that was local a moment ago and now costs the
                        # whole planet read as a fault otherwise.
                        whole_reason = next(
                            (row["reason"] for row in influence.report.get("blockers") or []
                             if row.get("reason") and row.get("code") != "nothing"), None)
    if priced_world is not None and atlas:
        # The plates the rebuild draws again, as its bar counts them: a
        # local rebuild keeps those framed away from its area.
        from world.build_estimate import plates_to_draw
        from world.manifest import read_json as read_saved
        summary = read_saved(os.path.join(priced_world, "world_summary.json"), {}) or {}
        atlas_finish = summary.get("atlas_render")
        whole_plates = plates_to_draw(summary)
        plates = (whole_plates if local_ground is None
                  else plates_to_draw(summary, local_ground))
    try:
        result = edit_plan(
            edits or {},
            settings_fields=[str(f) for f in (fields or [])],
            history=load_build_history(),
            width=grid[0], height=grid[1],
            tier=tier, atlas=atlas, resumes=resumes,
            resumes_at_peoples=at_peoples, saved_stage=saved_stage, local_share=local_share,
            plates=plates, whole_plates=whole_plates, atlas_finish=atlas_finish)
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    if whole_reason is not None and result.get("applied_via") == "resimulation":
        result["whole_reason"] = whole_reason
        result = sidecars(result)
    result["resume"] = {"available": bool(resumes), "reason": resume_reason,
                        "at_peoples": bool(at_peoples)}
    # A full re-simulation of a world another generator made comes out on
    # different ground; say so while the edits are still pending.
    if priced_world is not None:
        from world.build_stamp import world_generator_notice
        result["generator"] = (None if resumes or at_peoples or result.get("restart")
                               else world_generator_notice(priced_world))
    return JsonResponse(result)


def post_recipe_inspect(body: Body, _params: Mapping[str, str],
                        context: Context) -> JsonResponse:
    """Validate a world recipe with the studio's own normalisers."""
    from world.import_limits import import_limit
    from world.world_recipe import MAX_EMBEDDED_TERRAIN_BYTES, normalise_recipe
    worlds_root = str(_context(context, "worlds_root")())
    source_limit = min(MAX_EMBEDDED_TERRAIN_BYTES,
                       int(import_limit(worlds_root)["source_bytes"]))
    result = normalise_recipe(body.get("recipe"), max_terrain_bytes=source_limit)
    return JsonResponse(result, 200 if result["recipe"] else 422)


def post_world_canvas_export(body: Body, _params: Mapping[str, str],
                             _context: Context) -> JsonResponse:
    from world.import_workshop import read_source, _elevation_from
    from world.terrain_interchange import land_features, mesh_bytes
    import json
    kind = body.get("format")
    if kind not in {"geojson", "stl", "obj"}:
        return JsonResponse(error_body(Text("Choose GeoJSON, STL or OBJ")), 400)
    try:
        header, encoded = str(body.get("data_url") or "").split(",", 1)
        if header != "data:image/png;base64":
            raise ValueError("Supply the drawing as a PNG heightmap")
        source = read_source(base64.b64decode(encoded, validate=True), "drawing.png")
        field = source["field"]
        land = field > 0.5
        if kind == "geojson":
            data = json.dumps({"type": "FeatureCollection", "features": [land_features(land)]}).encode()
            mime = "application/geo+json"
        else:
            elevation = _elevation_from(field, "heightfield", 0.5, land)
            data = mesh_bytes(elevation, kind, str(body.get("detail") or "full"))
            mime = "model/stl" if kind == "stl" else "text/plain"
    except (OSError, ValueError, binascii.Error) as exc:
        if kind in {"stl", "obj"} and "mesh would exceed" in str(exc).lower():
            return JsonResponse({"error": "The drawing file was not saved: " + str(exc)
                                 + " Choose Heightmap PNG beside Save drawing to save your terrain without a 3D mesh.",
                                 "code": "drawing_mesh_limit"}, 400)
        return JsonResponse(error_body(exc), 400)
    return JsonResponse({"name": f"drawn-world.{kind}",
                         "data_url": f"data:{mime};base64," + base64.b64encode(data).decode("ascii")})


def scene_vtt_pack(kind: str, folder: Any, geojson: Any, image: bytes, *, name: str, grid: Any,
                   extent: Any, lights: Any, pixels: int, table_notes: bool) -> bytes:
    """A saved scene as a Fantasy Grounds Unity module, an Owlbear Rodeo pack
    or a Roll20 pack.

    ``image`` is the scene's picture at exactly its whole squares times
    ``pixels`` (world/vtt_export.py scene_picture), so the walls, doors,
    lights and pins land where the picture draws them.
    """
    from world import tabletop
    from world.room_key import foundry_pins
    from world.scene_hotspots import read_folder as read_hotspots
    from world.vtt_export import foundry_scene
    from world.vtt_exporters import fgu_module, owlbear_pack, roll20_pack
    pins = [dict(id=pin["id"], label=pin["label"], x=pin["x"], y=pin["y"],
                 text=(pin.get("destination") or pin.get("target") or pin.get("source_target") or {}).get("name") or "")
            for pin in read_hotspots(folder)["pins"] if pin["document"] == "composition"]
    pins += foundry_pins(folder.name)
    notes_only = (lambda *size: {"notes": tabletop.foundry_pieces(folder.name, *size, drawings=False,
                                                                  notes=True).get("notes", [])}) if table_notes else None
    scene = foundry_scene(geojson, name=name, grid=grid, pixels_per_grid=pixels, extent=extent,
                          lights_m=lights, pins=pins, table=notes_only)
    marks = [dict(id=f"note_{index + 1}", label=note["text"], px=note["x"], py=note["y"],
                  body=note["flags"]["cartovox"].get("body") or note["flags"]["cartovox"].get("leads_to") or "")
             for index, note in enumerate(scene["notes"])]
    exporter = {"fgu": fgu_module, "owlbear": owlbear_pack, "roll20": roll20_pack}[kind]
    return exporter(image, name=name, grid_px=pixels, walls=scene["walls"], lights=scene["lights"], pins=marks,
                    **_square(kind, scene))


def _square(kind, scene) -> dict[str, Any]:
    """What one grid square is, for an exporter's lights and ruler. A Fantasy
    Grounds light is measured in squares, so it takes no unit."""
    unit = {} if kind == "fgu" else {"grid_units": scene["grid"]["units"]}
    return {"grid_distance": scene["grid"]["distance"], **unit}


def post_vtt_export(body: Body, _params: Mapping[str, str],
                    _context: Context) -> JsonResponse:
    """Turn settlement geometry, or a saved scene, into a virtual-tabletop map.

    Settlement geometry arrives from the caller rather than being read from a
    saved scene, because the settlement studio is where an encounter map is
    made and its geometry is live there. A scene is read from its saved
    composition by ``scene_id``; save before exporting.
    """
    import json

    from world.vtt_export import (DEFAULT_GRID, DEFAULT_PIXELS_PER_GRID,
                                  filename, foundry_bundle, foundry_scene, plan, universal_vtt)

    kind = str(body.get("format") or "dd2vtt")
    if kind not in {"dd2vtt", "foundry", "atlas", "plan", "fgu", "owlbear", "roll20", "picture"}:
        return JsonResponse(
            error_body(Text("Choose Universal VTT, Foundry, Atlas VTT, Fantasy Grounds Unity, Owlbear Rodeo or Roll20")), 400)
    geojson = body.get("geojson")
    grid = body.get("grid") or DEFAULT_GRID
    pixels = body.get("pixels_per_grid") or DEFAULT_PIXELS_PER_GRID
    name = str(body.get("name") or "settlement")

    image = None
    supplied = str(body.get("image_data_url") or "")
    if supplied:
        header, _, encoded = supplied.partition(",")
        if header != "data:image/png;base64":
            return JsonResponse(
                error_body(Text("Supply the map image as a PNG data URL")), 400)
        try:
            image = base64.b64decode(encoded, validate=True)
        except binascii.Error:
            return JsonResponse(error_body(Text("The map image is not valid base64")),
                                400)

    # Files that go beside the export (a Universal VTT map's table notes).
    extra = []
    try:
        if body.get("scene_id") is not None:
            # A saved scene: its own grid square is the tabletop's, its whole
            # canvas is the map, and its walls are the shapes tall enough.
            # Its picture is drawn here from the saved composition at the
            # pixels a square asked for (70 to 256, 140 unless chosen), so
            # the picture is exactly its squares x pixels and every wall an
            # exporter lays at square x pixels lands on the wall it draws.
            # A picture the editor sends is not used: it was its 1K preview.
            from world import map_documents, scene_projects
            from world.cartography import DEFAULTS
            from world.map_scene import clean as clean_scene
            from world.vtt_export import (DEFAULT_SCENE_PIXELS, scene_features, scene_picture,
                                          scene_pixels, scene_plan)
            folder = scene_projects.resolve(str(body.get("scene_id")))
            settings = map_documents.read_document(folder, "composition")["settings"]
            appearance = {**DEFAULTS, **(settings.get("appearance") or {})}
            appearance["scene"] = clean_scene(appearance["scene"])
            wanted = body.get("pixels_per_grid") or DEFAULT_SCENE_PIXELS
            if kind == "plan":
                return JsonResponse(scene_plan(appearance, wanted))
            # Atlas reads pictures up to 8K and 32 million pixels.
            pixels = (scene_pixels(appearance, wanted, side=8192, area=32_000_000) if kind == "atlas"
                      else scene_pixels(appearance, wanted))
            # Doors stand as the table left them (open, closed, locked or
            # found secret) unless the author asks for them as drawn.
            doors = str(body.get("doors") or "played")
            if doors not in ("played", "drawn"):
                return JsonResponse(error_body(Text("Choose doors as drawn or as left in play")), 400)
            drawn = appearance
            if doors == "played":
                from world.tabletop import table_doors
                appearance = table_doors(folder.name, appearance)
            geojson, extent, grid, lights = scene_features(appearance)
            name = str(body.get("name") or scene_projects.metadata(folder).get("name") or "scene")
            # The table's pen strokes and marked areas drawn into the picture
            # (Universal VTT has no drawings of its own), its pinned notes in
            # a .notes.json beside the map; Atlas and Foundry take both
            # natively. Each goes only when its box is ticked.
            table_drawings, table_notes = bool(body.get("table_drawings")), bool(body.get("table_notes"))
            from world import tabletop

            def picture(shown: dict[str, Any], level: int | None = None, marked: bool = False,
                        whole: bool = True) -> bytes:
                """The scene as ``shown``, at the export's pixels a square."""
                marks = None
                if marked and table_drawings:
                    from functools import partial

                    from world.tabletop_invite import with_marks
                    state = tabletop.read(folder.name) if level is None else tabletop.read(folder.name, floor=level)
                    marks = partial(lambda table, png: with_marks(png, table), state)
                return scene_picture(folder, settings, shown, pixels, marks=marks, whole=whole)
            if kind == "picture":
                # The battle map picture alone (Owlbear Rodeo, Roll20): whole
                # squares, named for them by the page.
                document = picture(drawn)
            elif kind == "atlas":
                from world import atlas_vtt, atlas_vtt_import
                # Atlas calibrates its grid to the picture's own width, so
                # the picture is the sheet itself, not padded to whole squares.
                image = picture(drawn, whole=False)
                rig = appearance.get('lighting') or {}
                lights = [dict(x=item['x'] / 100 * extent[2], y=item['y'] / 100 * extent[3],
                               radius_m=item['radius'] / 100 * extent[2], color=item['color'],
                               intensity=item['intensity']) for item in rig.get('lights') or []]
                native = atlas_vtt.geometry(geojson, image, name=name, square=grid, extent=extent,
                                            lights=lights, scene=appearance['scene'])
                notes, pins = atlas_vtt.scene_notes(folder, appearance, image)
                if table_drawings or table_notes:
                    strokes, found, pinned = atlas_vtt.table_pieces(tabletop.read(folder.name), image,
                                                                    drawings=table_drawings, notes=table_notes)
                    native['objects']['drawings'].update(strokes)
                    notes += found
                    pins += pinned
                original = atlas_vtt_import.read(folder)
                if original:
                    width, height = atlas_vtt.image_size(image)
                    for index, note in enumerate(original['notes']):
                        key = 'atlas-note-' + str(index)
                        notes.append(dict(key=key, name=note['name'], text=note['text']))
                        if note['x'] is not None and note['y'] is not None:
                            pins.append(dict(key=key, journal=key, text=note['name'],
                                             x=note['x'] * width / 100, y=note['y'] * height / 100))
                document = atlas_vtt.collection(image, native, name=name, identity=folder.name,
                    notes=notes, pins=pins, metadata=dict(scene=appearance['scene'],
                    note='Square grids are calibrated. Hex grids remain gridless; configure against the background.'))
            elif kind == "dd2vtt" and body.get("every_floor"):
                # One map per floor, each drawn here with the scene showing it.
                from world.vtt_export import every_floor

                def floor_picture(level: int) -> bytes:
                    return picture({**drawn, "scene": {**drawn["scene"], "level": level}}, level, marked=True)
                played = None
                if doors == "played":
                    def played(level: int, shown: dict[str, Any]) -> dict[str, Any]:
                        return table_doors(folder.name, shown, floor=level)

                def pinned(level: int, size: Any) -> dict[str, Any] | None:
                    return tabletop.uvtt_notes(folder.name, size, floor=level)
                document = every_floor(drawn, floor_picture, name, pixels, doors=played,
                                       notes=pinned if table_notes else None)
                kind = "floors_zip"
            elif kind == "dd2vtt":
                document = universal_vtt(geojson, grid=grid, pixels_per_grid=pixels,
                                         image_png=picture(drawn, marked=True), extent=extent, lights_m=lights)
                pinned = tabletop.uvtt_notes(folder.name, document["resolution"]["map_size"]) if table_notes else None
                if pinned:
                    beside = json.dumps(pinned, ensure_ascii=False, indent=1).encode()
                    extra.append(dict(name=filename(name, kind).removesuffix(".dd2vtt") + ".notes.json",
                                      data_url="data:application/json;base64," + base64.b64encode(beside).decode("ascii")))
            elif kind in ("fgu", "owlbear", "roll20"):
                # Fantasy Grounds Unity, Owlbear Rodeo and Roll20 take the
                # scene as Foundry reads it: its walls and doors (as left in
                # play or as drawn), its lamps, and its hotspots and numbered
                # rooms (with the table's notes, when ticked) as pins.
                document = scene_vtt_pack(kind, folder, geojson, picture(drawn, marked=True), name=name,
                                          grid=grid, extent=extent, lights=lights, pixels=pixels,
                                          table_notes=table_notes)
            else:
                # The scene's tabletop goes with it: tokens and placed areas,
                # and its hotspots as map notes.
                from world.scene_hotspots import read_folder as read_hotspots
                pins = [dict(id=pin['id'], label=pin['label'], x=pin['x'], y=pin['y'],
                             text=(pin.get('destination') or pin.get('target') or pin.get('source_target') or {}).get('name') or '')
                        for pin in read_hotspots(folder)['pins'] if pin['document'] == 'composition']
                # Each numbered room of the room key, as a note opening its entry.
                from world.room_key import foundry_pins
                pins += foundry_pins(folder.name)
                from world.vtt_export import scene_regions
                document = foundry_scene(geojson, name=name, grid=grid, pixels_per_grid=pixels,
                                         extent=extent, lights_m=lights, pins=pins,
                                         regions_m=scene_regions(appearance),
                                         table=lambda *size: tabletop.foundry_pieces(
                                             folder.name, *size, drawings=table_drawings, notes=table_notes))
                # The scene's picture goes with it, as its background, in a
                # one-scene module the game master unzips into modules; an
                # animated battle map, when one is sent, plays instead.
                video = None
                moving = str(body.get("video_data_url") or "")
                if moving:
                    header, _, encoded = moving.partition(",")
                    if header not in ("data:video/webm;base64",):
                        return JsonResponse(error_body(Text("Supply the animated map as a WebM data URL")), 400)
                    try:
                        video = base64.b64decode(encoded, validate=True)
                    except binascii.Error:
                        return JsonResponse(error_body(Text("The animated map is not valid base64")), 400)
                document = foundry_bundle(document, picture(drawn), name, folder.name, video=video)
                kind = "foundry_zip"
            mime = "application/json"
        elif kind == "picture":
            raise ValueError(Text("Only a saved scene is drawn as a battle map picture here"))
        elif kind == "plan":
            return JsonResponse(plan(geojson, grid=grid))
        elif kind == 'atlas':
            from world import atlas_vtt
            extent = body.get('extent')
            if extent is not None:
                import math
                if (not isinstance(extent, list) or len(extent) != 4
                        or any(isinstance(value, bool) or not isinstance(value, (float, int))
                               or not math.isfinite(value) or abs(value) > 1e9 for value in extent)):
                    raise ValueError('Supply a finite map extent')
            native = atlas_vtt.geometry(geojson, image, name=name, square=grid, extent=extent)
            document = atlas_vtt.collection(image, native, name=name)
        elif kind == "dd2vtt":
            document = universal_vtt(geojson, grid=grid,
                                     pixels_per_grid=int(pixels),
                                     image_png=image)
            mime = "application/json"
        elif kind in ("fgu", "owlbear", "roll20"):
            from world.vtt_exporters import fgu_module, owlbear_pack, roll20_pack
            if not image:
                raise ValueError(Text("Supply the map image as a PNG data URL"))
            fdoc = foundry_scene(geojson, name=name, grid=grid, pixels_per_grid=int(pixels))
            walls = fdoc.get("walls") or []
            lights = fdoc.get("lights") or []
            pins = body.get("pins") or []
            terrain = body.get("terrain") or []
            exporter = {"fgu": fgu_module, "owlbear": owlbear_pack, "roll20": roll20_pack}[kind]
            document = exporter(image, name=name, grid_px=int(pixels), walls=walls, terrain=terrain,
                                lights=lights, pins=pins, **_square(kind, fdoc))
            mime = "application/zip"
        else:
            document = foundry_scene(geojson, name=name, grid=grid,
                                     pixels_per_grid=int(pixels))
            mime = "application/json"
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc) or "That scene is not in the library"}, 404)
    except (TypeError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)

    data = document if kind in ('atlas', 'foundry_zip', 'floors_zip', 'fgu', 'owlbear', 'roll20', 'picture') else json.dumps(document, ensure_ascii=False, allow_nan=False).encode()
    if kind in ('atlas', 'foundry_zip', 'floors_zip', 'fgu', 'owlbear', 'roll20'):
        mime = 'application/zip'
    if kind == 'picture':
        mime = 'image/png'
    return JsonResponse({
        "name": filename(name, kind),
        "format": kind,
        "bytes": len(data),
        "data_url": f"data:{mime};base64," + base64.b64encode(data).decode("ascii"),
        # A scene's picture is drawn at these pixels a square: the ones asked
        # for, or fewer where the picture would pass its size limit.
        **({"pixels_per_grid": pixels} if body.get("scene_id") is not None else {}),
        **({"extra": extra} if extra else {}),
    })


def post_tracing_drafts(body: Body, _params: Mapping[str, str], _context: Context) -> JsonResponse:
    from world.tracing_drafts import DraftConflict, draft_action
    try:
        return JsonResponse(draft_action(body))
    except DraftConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError:
        return JsonResponse(error_body(Text("That tracing draft is no longer available")), 404)
    except (ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError:
        return JsonResponse(error_body(Text("Could not save or read the tracing draft. Check free space and "
                                            "folder access; your open trace is still available to save as a "
                                            "file.")), 500)


def post_drawing_drafts(body: Body, _params: Mapping[str, str], _context: Context) -> JsonResponse:
    from world.drawing_drafts import DraftConflict, drawing_action
    try:
        return JsonResponse(drawing_action(body))
    except DraftConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError:
        return JsonResponse(error_body(Text("That drawing is no longer available")), 404)
    except (ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError:
        return JsonResponse(error_body(Text("Drawing not saved on disk. Check free space and folder access. "
                                            "Keep the canvas open and save a drawing file or draft backup.")), 500)


def referenced_world_source(upload: Any, worlds_root: str) -> bytes | None:
    """The ground of a saved world an upload names instead of carrying.

    Recreate (world/world_recipe.py) names the world; the studio reads it
    here, for the coastline check and the build alike. None when the upload
    carries its own file; ValueError when the named world is not there."""
    if not isinstance(upload, Mapping) or upload.get("data_url"):
        return None
    from world.world_recipe import source_world_reference
    name = source_world_reference(upload.get("source_world"))
    if not name:
        return None
    from studio_routes.request import resolve_world_directory
    from world.terrain_snapshot import world_source
    world_dir, problem = resolve_world_directory(worlds_root, name)
    if problem or not world_dir:
        raise ValueError("The world to recreate is no longer in the Library")
    # Kept whole (rivers, settlements, lore) only when the copy asks for it:
    # the build says so in its interpretation, the coastline check itself.
    interpretation = upload.get("interpretation")
    preserve = (upload.get("preserve_world") is True
                or (isinstance(interpretation, Mapping) and interpretation.get("preserve_world") is True))
    try:
        return world_source(world_dir, preserve_world=preserve)
    except FileNotFoundError as exc:
        raise ValueError("The world to recreate has no saved terrain") from exc


def post_import_workshop_inspect(body: Body, _params: Mapping[str, str],
                                 context: Context) -> JsonResponse:
    # A streamed upload_id (Path on disk), a data URL, or the name of a saved
    # world being recreated.
    from world.upload_stream import UploadError, resolve_upload
    raw: Any = b""
    filename = str(body.get("filename") or "")
    try:
        referenced = referenced_world_source(body, str(_context(context, "worlds_root")()))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    if referenced is not None:
        raw = referenced
    elif body.get("upload_id"):
        try:
            uploaded = resolve_upload(str(body["upload_id"]))
            raw = uploaded.path
            if not filename:
                filename = uploaded.filename
        except UploadError as exc:
            return JsonResponse(exc.body(), exc.status)
    else:
        payload = body.get("data_url") or ""
        _, _, encoded = str(payload).partition(",")
        try:
            raw = base64.b64decode(encoded or "", validate=False)
        except (ValueError, binascii.Error):
            return JsonResponse(error_body(Text("That upload could not be decoded")), 400)
    try:
        from world.import_workshop import inspect as inspect_source, json_safe
        from world.import_limits import import_limit, source_limit as import_source_limit
        from world.import_guides import decode_guides
        worlds_root = str(_context(context, "worlds_root")())
        limit_report = import_limit(worlds_root)
        source_limit = import_source_limit(limit_report, filename, raw)
        # Extra maps of the same area; each steers one part of the world.
        guides, follow_biomes = decode_guides(body.get("guides"), int(limit_report['source_bytes']))
        result = inspect_source(
            raw, filename,
            body.get("operations") or [],
            kind=body.get("kind") or "",
            # Absent means "read the water line from the sheet"; a number is
            # the author's own choice and is never overruled.
            sea_level=(None if body.get("sea_level") is None
                       else float(body["sea_level"])),
            ocean_sensitivity=float(body.get("ocean_sensitivity", 0.22)),
            intents=body.get("intents") or [],
            legend=body.get("legend") or [],
            max_source_bytes=source_limit,
            crop_frame=body.get("crop_frame") is not False,
            drawn=bool(body.get("drawn")),
            # The canvas's own river lines, for what each detail can hold.
            drawn_rivers=body.get("drawn_rivers"),
            complete_world=body.get("complete_world"),
            coverage_fraction=float(body.get("coverage_fraction", 0.68)),
            centre_latitude=float(body.get("centre_latitude", 0.0)),
            completion_fill=str(body.get("completion_fill", "generated")),
            # A fully trimmed margin is 0.0, so read it explicitly rather
            # than letting a falsy value fall back to keeping the whole sheet.
            ocean_margin=(1.0 if body.get("ocean_margin") is None
                          else float(body["ocean_margin"])),
            # When present, the map is resized until its land covers this
            # share of the planet, and the resolved width comes back with
            # the placement so the slider can follow it.
            target_land_fraction=(
                float(body["target_land_fraction"])
                if body.get("target_land_fraction") is not None else None),
            import_rivers=body.get("import_rivers"),
            painted_classes=(body.get("painted_classes")
                             if isinstance(body.get("painted_classes"), list)
                             else []),
            guides=guides, follow_biomes=follow_biomes)
        shape = body.get("shape")
        if shape is not None:
            from world.shape_import import plan
            reading = result["source"]
            result["shape_placement"] = plan(
                shape, *(reading.get("working_shape") or reading["shape"]),
                sheet=reading.get("sheet")).public()
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse(json_safe(result))


def post_import_workshop_mosaic(body: Body, _params: Mapping[str, str],
                                context: Context) -> JsonResponse:
    """Several map files of one world, combined (world/import_mosaic.py).

    ``step`` "match" finds where the sections overlap and places each
    connected group; "build" blends them, each at the transform the author
    settled on, into the one picture the ordinary import then reads.
    Nothing is kept here: the picture goes back to the workshop.
    """
    from world import import_mosaic
    from world.import_limits import import_limit
    step = str(body.get("step") or "")
    if step not in ("match", "build", "prepare", "trace"):
        return JsonResponse(error_body(Text("Ask to match the sections or to build the map")), 400)
    worlds_root = str(_context(context, "worlds_root")())
    source_limit = int(import_limit(worlds_root)["source_bytes"])
    trim = body.get("trim_margins") is not False
    try:
        sections = import_mosaic.decode_sections(
            body.get("sections"), source_limit, need_transforms=step == "build")
        if step == "prepare":
            return JsonResponse(import_mosaic.prepared_sections(sections, trim=trim))
        if step == "trace":
            if len(sections) != 2:
                raise ValueError("Send the combined source and its traced mask")
            src0 = sections[0].get("path") if sections[0].get("path") is not None else sections[0]["data"]
            src1 = sections[1].get("path") if sections[1].get("path") is not None else sections[1]["data"]
            traced = import_mosaic.preserve_traced_gaps(src0, src1)
            from world.upload_stream import store_committed_bytes
            stored = store_committed_bytes(traced, filename="traced-combined.png",
                                           worlds_root=worlds_root, purpose="import_mosaic")
            return JsonResponse({
                "upload_id": stored["upload_id"],
                "url": stored["url"],
                "size": len(traced),
                **({"data_url": import_mosaic.data_url(traced)} if len(traced) <= 16 * 1024 * 1024 else {}),
            })
        if step == "match":
            return JsonResponse(import_mosaic.match_sections(sections, trim=trim))
        gaps = str(body.get("gaps") or "unknown")
        blend = str(body.get("blend") or "feather")
        pairs = body.get("pairs") if isinstance(body.get("pairs"), list) else None
        extent = import_mosaic.normalise_bounds(body.get("extent"))
        built = import_mosaic.build_mosaic(
            sections, gaps=gaps, blend=blend, trim=trim, max_bytes=source_limit,
            provenance={"pairs": [row for row in (pairs or []) if isinstance(row, dict)],
                        "extent": extent})
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    except MemoryError:
        return JsonResponse(error_body(Text("Not enough memory to combine these map files; include fewer or "
                                            "smaller ones")), 413)
    from world.upload_stream import store_committed_bytes
    stored = store_committed_bytes(built["png"], filename="combined-map.png",
                                   worlds_root=worlds_root, purpose="import_mosaic")
    return JsonResponse({
        "name": "combined-map.png",
        "size": len(built["png"]),
        "upload_id": stored["upload_id"],
        "url": stored["url"],
        **({"data_url": import_mosaic.data_url(built["png"])}
           if len(built["png"]) <= 16 * 1024 * 1024 else {}),
        "owners_data_url": built["owners_png"],
        "arrangement": import_mosaic.arrangement_record(built),
    })


def post_import_workshop_psd(body: Body, _params: Mapping[str, str],
                             context: Context) -> JsonResponse:
    """A Photoshop file's layers (world/import_psd.py).

    ``step`` "layers" lists them with a picture and a suggested part each,
    or returns the one picture of a file without layers; "extract" writes
    the layers given a part, each as a canvas-sized PNG the ordinary import
    then reads as if the author had chosen it. Nothing is kept here.
    """
    from world import import_psd
    from world.import_limits import import_limit
    step = str(body.get("step") or "")
    if step not in ("layers", "extract"):
        return JsonResponse(error_body(Text("Ask for the layers or for the chosen ones")), 400)
    worlds_root = str(_context(context, "worlds_root")())
    source_limit = int(import_limit(worlds_root)["source_bytes"])
    filename = str(body.get("filename") or "map.psd")[:160]
    try:
        with import_psd.open_source(body, source_limit) as data:
            if step == "layers":
                return JsonResponse(import_psd.list_layers(data, filename))
            roles = body.get("roles")
            if not isinstance(roles, Mapping):
                raise import_psd.PsdError("roles", "Choose one layer as the main map.")
            return JsonResponse(import_psd.extract(data, filename, roles))
    except import_psd.PsdError as exc:
        return JsonResponse({**error_body(exc), "code": exc.code}, 400)
    except MemoryError:
        return JsonResponse({**error_body(Text("Not enough memory to read this Photoshop file")),
                             "code": "too_large"}, 413)


def post_import_workshop_merge_vectors(body: Body, _params: Mapping[str, str],
                                       context: Context) -> JsonResponse:
    """Several GeoJSON files or shapefiles, made into one GeoJSON
    (world/vector_merge.py) that the ordinary import then reads. Nothing is
    kept here: the combined file goes back to the workshop."""
    from world import vector_merge
    from world.import_limits import import_limit, too_large_text
    worlds_root = str(_context(context, "worlds_root")())
    limit_report = import_limit(worlds_root)
    source_limit = int(limit_report["source_bytes"])
    rows = body.get("files")
    if not isinstance(rows, list):
        return JsonResponse(error_body(Text("Send the files to combine")), 400)
    from world.upload_stream import UploadError, resolve_upload
    files = []
    for row in rows[:vector_merge.MAX_FILES + 1]:
        if not isinstance(row, Mapping):
            continue
        name = str(row.get("name") or "file")[:160]
        if row.get("upload_id"):
            try:
                uploaded = resolve_upload(str(row["upload_id"]))
            except UploadError as exc:
                return JsonResponse(exc.body(), exc.status)
            if uploaded.size > source_limit:
                return JsonResponse(error_body(too_large_text(name, source_limit, limit_report)), 400)
            data = uploaded.path.read_bytes()
            files.append({"data": data, "filename": name or uploaded.filename})
            continue
        header, _, encoded = str(row.get("data_url") or "").partition(",")
        try:
            if not header.startswith("data:") or not header.endswith(";base64"):
                raise ValueError
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return JsonResponse({"error": f"{name} could not be decoded"}, 400)
        if len(data) > source_limit:
            return JsonResponse({"error": f"{name} is larger than the "
                                          f"{source_limit // (1024 * 1024)} MB limit"}, 400)
        files.append({"data": data, "filename": name})
    try:
        merged = vector_merge.merge(files)
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    if len(merged["data"]) > source_limit:
        return JsonResponse({"error": (
            "Together these files are larger than the "
            f"{source_limit // (1024 * 1024)} MB limit; simplify their outlines "
            "or combine fewer")}, 400)
    return JsonResponse({
        "name": merged["filename"], "size": len(merged["data"]),
        "data_url": "data:application/geo+json;base64,"
                    + base64.b64encode(merged["data"]).decode("ascii"),
        "files": merged["files"], "bounds": merged["bounds"], "summary": merged["summary"],
    })


def post_import_workshop_labels(body: Body, _params: Mapping[str, str],
                                context: Context) -> JsonResponse:
    """Read the names written on an uploaded map picture, for review.

    Local only (world/map_text.py): Apple Vision, Windows OCR or a
    tesseract program on this computer. Nothing is kept; the review queue
    goes back to the workshop, which decides what the world receives.
    """
    from world import map_text
    from world.upload_stream import UploadError, resolve_upload
    if body.get("probe"):
        return JsonResponse(map_text.status())
    filename = str(body.get("filename") or "")
    if body.get("upload_id"):
        try:
            uploaded = resolve_upload(str(body["upload_id"]))
            raw: Any = uploaded.path
            if not filename:
                filename = uploaded.filename
        except UploadError as exc:
            return JsonResponse(exc.body(), exc.status)
    else:
        payload = body.get("data_url") or ""
        _, _, encoded = str(payload).partition(",")
        try:
            raw = base64.b64decode(encoded or "", validate=False)
        except (ValueError, binascii.Error):
            return JsonResponse(error_body(Text("That upload could not be decoded")), 400)
        if not raw:
            return JsonResponse(error_body(Text("Choose a map picture first")), 400)
    try:
        from world.import_limits import import_limit
        worlds_root = str(_context(context, "worlds_root")())
        result = map_text.read_labels(
            raw, filename,
            operations=body.get("operations") if isinstance(body.get("operations"), list) else [],
            kind=str(body.get("kind") or ""),
            sea_level=(None if body.get("sea_level") is None else float(body["sea_level"])),
            ocean_sensitivity=float(body.get("ocean_sensitivity", 0.22)),
            crop_frame=body.get("crop_frame") is not False,
            max_source_bytes=int(import_limit(worlds_root)["source_bytes"]),
            # The lettering to read: English unless the author picked another.
            language=str(body.get("language") or ""))
    except (TypeError, ValueError, OSError) as exc:
        return JsonResponse(error_body(exc), 400)
    except subprocess.TimeoutExpired:
        return JsonResponse(error_body(Text("The text reader took too long on this picture.")), 504)
    return JsonResponse(result)


def post_outline_detect(body: Body, _params: Mapping[str, str],
                        context: Context) -> JsonResponse:
    try:
        from world.outline_detection import MAX_BYTES, detect_outline
    except ModuleNotFoundError as exc:
        if exc.name != "cv2":
            raise
        return JsonResponse(error_body(Text("Coastline detection needs OpenCV, which is missing from this "
                                            "CartoVox installation. For a source checkout, install "
                                            "requirements.txt using the Python that runs CartoVox, then "
                                            "retry. For the desktop app, reinstall CartoVox.")), 503)

    from world.upload_stream import UploadError, resolve_upload
    upload_id = body.get("upload_id")
    if upload_id:
        try:
            uploaded = resolve_upload(str(upload_id))
            from world.import_limits import import_limit
            worlds_root = str(_context(context, "worlds_root")()) if "worlds_root" in context else str(uploaded.path.parent)
            source_limit = int(import_limit(worlds_root)["source_bytes"])
            options = body.get("options", {})
            if not isinstance(options, dict):
                raise ValueError("Detection options must be an object.")
            result = detect_outline(uploaded.path, options, max_bytes=source_limit)
        except UploadError as exc:
            return JsonResponse(exc.body(), exc.status)
        except (ValueError, TypeError) as exc:
            return JsonResponse(error_body(exc), 400)
        return JsonResponse(result)

    data_url = body.get("data_url")
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        return JsonResponse(error_body(Text("Choose a reference image first.")), 400)
    header, _, encoded = data_url.partition(",")
    if ";base64" not in header or len(encoded) > (MAX_BYTES + 2) // 3 * 4:
        return JsonResponse(error_body(Text("Choose a reference image smaller than 32 MB.")), 400)
    try:
        options = body.get("options", {})
        if not isinstance(options, dict):
            raise ValueError("Detection options must be an object.")
        result = detect_outline(base64.b64decode(encoded, validate=True), options)
    except (ValueError, TypeError, binascii.Error) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse(result)


def post_tectonic_director_preflight(body: Body, _params: Mapping[str, str],
                                     _context: Context) -> JsonResponse:
    from world.tectonic_director import preflight

    def _count(key: str, default: int = 0) -> int:
        try:
            return max(0, int(body.get(key) or default))
        except (TypeError, ValueError):
            return default

    try:
        return JsonResponse(preflight(
            body.get("tectonic_intent"),
            n_plates=_count("n_plates"),
            n_cratons=_count("n_cratons"),
            n_hotspots=_count("n_hotspots")))
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_tectonic_intent_check(body: Body, _params: Mapping[str, str],
                               _context: Context) -> JsonResponse:
    from world.tectonic_intent import describe, is_empty, normalise

    document = body.get("tectonic_intent")
    intent = normalise(document if isinstance(document, dict) else body)
    return JsonResponse({
        "intent": intent,
        "empty": is_empty(intent),
        "summary": describe(intent),
    })


# ---------------------------------------------------------------------------
# Trash and job control
# ---------------------------------------------------------------------------

def post_trash_action(body: Body, params: Mapping[str, str],
                      _context: Context) -> JsonResponse:
    from world.manager import get_world, invalidate_search_index, rebuild_index
    from world.trash import (delete_trash_entry, empty_trash,
                             restore_from_trash, trash_state)

    action = params.get("entry_id", "")
    entry_id = str(body.get("entry_id") or "")
    try:
        if action == "restore":
            result = restore_from_trash(entry_id)
            rebuild_index()
            invalidate_search_index()
            return JsonResponse({
                **result, "world": get_world(result["world_id"]),
                "trash": trash_state(),
            })
        if action == "delete":
            delete_trash_entry(entry_id)
            return JsonResponse({"trash": trash_state()})
        if action == "empty":
            result = empty_trash()
            return JsonResponse({**result, "trash": trash_state()})
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse(error_body(Text("Unknown trash action")), 404)


def post_generate_cancel(body: Body, _params: Mapping[str, str],
                         context: Context) -> JsonResponse:
    request_cancel = _context(context, "request_cancel")
    world_id = str(body.get("world_id") or "")
    payload, status = request_cancel(
        world_id, mode=body.get("mode"))
    return JsonResponse(payload, status)


def import_project_backup_upload(upload_path: str,
                                 worlds_root: str, *, restore_id: str | None = None) -> JsonResponse:
    """Finish a streamed ``.atlas`` upload once the bytes are on disk."""

    from world.manager import get_world, invalidate_search_index, rebuild_index
    from world.project_backup import import_project_backup
    from world.document_lock import DocumentBusy

    try:
        imported = import_project_backup(upload_path, worlds_root, restore_id=restore_id)
        try:
            # An imported project brings its card's receipt; it is issued
            # here, as a build's is when it finishes.
            from world.world_collection import ensure
            ensure(os.path.join(worlds_root, imported["world_id"]))
        except (OSError, ValueError):
            pass
        rebuild_index()
        invalidate_search_index(worlds_root)
        world = get_world(imported["world_id"])
        return JsonResponse({"world": world, **imported}, 201)
    except DocumentBusy as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)


#: Set by the desktop shell for its worker (desktop/shell.py OPENED_FILES_DIR_ENV).
OPENED_FILES_DIR_ENV = "CARTOVOX_OPENED_FILES_DIR"


def post_project_backup_import_opened(body: Body, _params: Mapping[str, str],
                                      context: Context) -> JsonResponse:
    """Import a project file the desktop app was asked to open.

    The page names it by the token the shell gave it, never by a path; the
    shell kept the path in its own folder, which is all this reads.
    """
    folder = os.environ.get(OPENED_FILES_DIR_ENV, "").strip()
    token = str(body.get("token") or "")
    if not folder or not re.fullmatch(r"[0-9a-f]{32}", token):
        return JsonResponse(error_body(Text("That opened file is not waiting to be imported.")), 404)
    ticket = os.path.join(folder, f"{token}.json")
    try:
        with open(ticket, encoding="utf-8") as handle:
            path = str(json.load(handle).get("path") or "")
    except (OSError, ValueError, AttributeError):
        return JsonResponse(error_body(Text("That opened file is not waiting to be imported.")), 404)
    try:
        if not path.lower().endswith(".cartovox") or not os.path.isfile(path):
            return JsonResponse(error_body(Text("The project file is no longer where it was opened from.")), 404)
        return import_project_backup_upload(path, str(_context(context, "worlds_root")()))
    finally:
        try:
            os.unlink(ticket)
        except OSError:
            pass


def _exact(path: str, adapter: Callable[..., JsonResponse]) -> ActionRoute:
    return ActionRoute(path, re.compile(f"^{re.escape(path)}$"), adapter)


ACTION_ROUTES = (
    _exact("/api/scan", post_scan),
    _exact("/api/search", post_search),
    _exact("/api/search/pace", post_search_pace),
    _exact("/api/variations", post_variations),
    _exact("/api/preview", post_preview),
    _exact("/api/preview/shape", post_shape_preview),
    _exact("/api/preview/strait", post_strait_preview),
    _exact("/api/edit-plan", post_edit_plan),
    _exact("/api/import-workshop/inspect", post_import_workshop_inspect),
    _exact("/api/import-workshop/labels", post_import_workshop_labels),
    _exact("/api/import-workshop/mosaic", post_import_workshop_mosaic),
    _exact("/api/import-workshop/merge-vectors", post_import_workshop_merge_vectors),
    _exact("/api/import-workshop/psd", post_import_workshop_psd),
    _exact("/api/import-workshop/candidates", post_import_candidates),
    _exact("/api/tracing-drafts", post_tracing_drafts),
    _exact("/api/drawing-drafts", post_drawing_drafts),
    _exact("/api/world-canvas/export", post_world_canvas_export),
    _exact("/api/world-canvas/detect-outline", post_outline_detect),
    _exact("/api/vtt-export", post_vtt_export),
    _exact("/api/recipe/inspect", post_recipe_inspect),
    _exact("/api/tectonic-director/preflight",
           post_tectonic_director_preflight),
    _exact("/api/tectonic-intent/check", post_tectonic_intent_check),
    _exact("/api/generate/cancel", post_generate_cancel),
    _exact("/api/project-backup/import-opened", post_project_backup_import_opened),
    ActionRoute("/api/trash/{entry_id}",
                re.compile(r"^/api/trash/(?P<entry_id>[^/]*)$"),
                post_trash_action),
)


def dispatch_action_route(
    path: str,
    *,
    body: Body | None,
    context: Context | None = None,
) -> JsonResponse | None:
    """Dispatch a registered global POST action, or return None."""

    for route in ACTION_ROUTES:
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        return route.adapter(body or {}, match.groupdict(), context or {})
    return None
