"""Flat worlds (experimental) as Library worlds (docs/design/flat-worlds.md, P2).

``POST /api/flat-world/build`` takes Create's flat-world sheet and starts an
ordinary generation job for it (``POST /api/generate``'s own route, with the
sheet's settings as the build's settings): the world is built into the
Library and opens on the World map like any other. P1's scratch folder of
the last eight builds beside the Library is gone.

A flat world is read by its own readers (world/flat_library.py), not the
globe's, which measure a sphere. :func:`intercept` stands in front of every
route under ``/api/worlds/<id>/`` (studio_routes/registry.py
``RouteFamily.dispatch``): on a flat world it answers the routes the flat
world has readers for, lets through the routes that read nothing of the
globe (the author's writing, files, measurements, its presentation), and
answers every other one with a plain refusal rather than a globe's reading
of a plane. On a globe or a disc it returns None at once, one ``stat``
later, and the route runs as it always did.

``POST /api/worlds/<id>/flat-sculpt`` keeps the author's Sculpt marks
(raise, lower, paint land, paint sea) and rebuilds the whole flat world with
them; the rebuild holds the places whose ground did not change and their
names (world/flat_publish.py).
"""

from __future__ import annotations

import dataclasses
import math
import os
import re
import time
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, Callable

from world.flat_workshop import SHEET_FIELDS

from .parsers import JsonResponse

if TYPE_CHECKING:
    from world.jobs import JobHandle, JobLaunch
    from world.planar_grid import Sheet

#: Search and build both use the selected studio quality tier.
DETAILS = ("sketch", "quick", "full")

_WORLD_PATH = re.compile(r"^/api/worlds/(?P<world_id>[^/]+)/(?P<rest>.+)$")


def sheet_settings(body: Mapping[str, Any]) -> dict[str, Any]:
    """The sheet's settings, each checked and held in its range."""
    from world.config import SETTING_CHOICES, clamp_field
    settings = body.get("settings") if isinstance(body.get("settings"), Mapping) else {}
    values: dict[str, Any] = {"world_shape": "flat"}
    for name in SHEET_FIELDS:
        if name not in settings:
            continue
        raw = settings[name]
        if name == "generated_languages":
            if isinstance(raw, bool):
                values[name] = raw
            continue
        if name in SETTING_CHOICES:
            allowed = {key for key, _label in SETTING_CHOICES[name]}
            # A custom outline needs a picture the sheet does not take yet.
            if isinstance(raw, str) and raw in allowed and raw not in ("mask", "ring", "torus"):
                values[name] = raw
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            if name == "craton_warp":
                number = max(0, min(.5, number))
            elif name == "max_orogeny_m":
                number = max(500, min(12000, number))
            elif name == "global_mean_precip_mm":
                number = max(25, min(10000, number))
            elif name in ("flat_width_km", "flat_height_km"):
                # Only a ring may be smaller (a habitat cylinder).
                number = max(500, number)
            values[name] = clamp_field(name, number)[0]
    return values


def generate_body(body: Mapping[str, Any]) -> dict[str, Any]:
    """``POST /api/generate``'s request for a sheet: a balanced preset, no
    atlas, the sheet's detail as the tier and its settings as the build's."""
    detail = str(body.get("detail") or "sketch")
    try:
        seed = int(body.get("seed"))
    except (TypeError, ValueError):
        seed = int(time.time()) % 100000
    seed = max(0, min(seed, 2 ** 31 - 1))
    name = body.get("name")
    name = " ".join(name.split())[:120] if isinstance(name, str) else ""
    kind = body.get("kind")
    ring = kind == "ringworld"
    torus = kind == "torus"
    if ring or torus:
        options = body.get("settings", {})
        if not isinstance(options, Mapping):
            from world.ui_text import Text
            raise ValueError(Text("A doughnut planet setting is outside its allowed range.") if torus
                             else Text("A ringworld setting is outside its allowed range."))
        if torus:
            from world.torus_world import settings as torus_settings
            settings = torus_settings(options)
        else:
            from world.ringworld import settings as ring_settings
            settings = ring_settings(options)
    else:
        settings = sheet_settings(body)
    default = (f"Ringworld {seed}" if ring else f"Doughnut planet {seed}" if torus else f"Flat world {seed}")
    return {
        "seed": seed, "preset": "balanced", "atlas": False,
        "tier": detail if detail in DETAILS else "sketch",
        "overrides": settings,
        "name": name or default,
    }


#: A region world's flat host is at least this many times the region's
#: longer side across, so the search has places to choose between.
REGION_HOST_SIDES = 3.0


def region_host_settings(body: Mapping[str, Any], size: Mapping[str, Any]) -> dict[str, Any]:
    """The settings of a region world's flat host (Create's region path on
    a flat world): the sheet the author set (``settings``, as the flat-world
    sheet takes them), widened where it would not hold the region
    :data:`REGION_HOST_SIDES` times over."""
    from world.config import clamp_field
    values = sheet_settings(body)
    side = max(float(size["width_km"]), float(size["height_km"])) * REGION_HOST_SIDES
    for name, default in (("flat_width_km", 6000.0), ("flat_height_km", 4000.0)):
        values[name] = clamp_field(name, max(float(values.get(name, default)), side))[0]
    return values


def post_flat_world_candidate(body: Mapping[str, Any]) -> JsonResponse:
    from world.flat_workshop import candidate
    return JsonResponse(candidate(generate_body(dict(body, kind="flat"))))


def post_ringworld_candidate(body: Mapping[str, Any]) -> JsonResponse:
    """One seed per request allows a search to stop between candidates."""
    from world.ringworld import candidate
    from world.ui_text import error_body
    try:
        request = generate_body(dict(body, kind="ringworld"))
        return JsonResponse(candidate(request))
    except ValueError as exc:
        return JsonResponse(error_body(exc.args[0]), 400)


def post_torus_candidate(body: Mapping[str, Any]) -> JsonResponse:
    """A doughnut planet's candidate (world/torus_world.py): its strip, a
    portrait of the doughnut and the facts its size and spin give; one seed
    per request, as the ringworld's."""
    from world.torus_world import candidate
    from world.ui_text import error_body
    try:
        request = generate_body(dict(body, kind="torus"))
        return JsonResponse(candidate(request))
    except ValueError as exc:
        return JsonResponse(error_body(exc.args[0]), 400)


def post_flat_world_build(body: Mapping[str, Any], context: Mapping[str, Callable[..., Any]]
                          ) -> JsonResponse:
    """Build a flat world from Create's sheet into the Library, as a job."""
    from .jobs import post_generate
    from world.ui_text import error_body
    try:
        request = generate_body(body)
    except ValueError as exc:
        return JsonResponse(error_body(exc.args[0]), 400)
    return post_generate(request, context)


# ---------------------------------------------------------------------------
# Routes on a flat world
# ---------------------------------------------------------------------------

def _cell(world_id: str, world_dir: str, query: Mapping, _body: Any) -> JsonResponse:
    from world.flat_library import cell
    from world.ui_text import Text, error_body
    try:
        latitude = float((query.get("lat") or [""])[0])
        longitude = float((query.get("lon") or [""])[0])
        return JsonResponse(cell(world_dir, latitude, longitude))
    except (TypeError, ValueError):
        return JsonResponse(error_body(Text("Give a latitude and longitude on the map")), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 404)


def _maps(world_id: str, world_dir: str, _query: Mapping, _body: Any) -> JsonResponse:
    from world.flat_library import map_catalog
    return JsonResponse(map_catalog(world_id, world_dir))


def _map_tile(world_id, world_dir, query, _body):
    from .parsers import query_value
    from .world_map_reads import get_map_tile
    if query_value(query, "view") != "flat_relief":
        return JsonResponse(unavailable())
    return get_map_tile(world_id, world_dir, query, {})


def _places(_world_id: str, world_dir: str, _query: Mapping, _body: Any) -> JsonResponse:
    from world.flat_library import places
    from world.ui_text import error_body
    try:
        return JsonResponse(places(world_dir))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _record(_world_id: str, world_dir: str, _query: Mapping, _body: Any) -> JsonResponse:
    from world.flat_library import record
    from world.ui_text import sidecars
    return JsonResponse(sidecars(record(world_dir)))


def _geojson(_world_id: str, world_dir: str, _query: Mapping, _body: Any):
    from world.flat_library import geojson
    from world.ui_text import Text, error_body
    from .world_exports import geojson_download, _query_value
    try:
        return geojson_download(world_dir, geojson(world_dir), _query_value(_query, "features", "all"))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not export GeoJSON: {error}", error=str(exc))), 400)


def _svg(_world_id: str, world_dir: str, _query: Mapping, _body: Any):
    """The flat world as an SVG sheet (world/flat_library.py ``svg``)."""
    from world.flat_library import svg
    from world.ui_text import Text, error_body
    from .parsers import BinaryResponse
    try:
        body = svg(world_dir).encode("utf-8")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not export the SVG map: {error}", error=str(exc))), 400)
    return BinaryResponse(body, "image/svg+xml; charset=utf-8", cache_control="no-store")


def get_flat_world(_world_id: str, world_dir: str, _query: Mapping, _params: Mapping
                   ) -> JsonResponse:
    """``GET /api/worlds/<id>/flat-world``: the flat world's card. A flat world
    is answered by :func:`intercept`; any other world is not one."""
    from world.ui_text import Text, error_body
    return JsonResponse(error_body(Text("This world is not a flat world")), 404)


def _night(_world_id: str, world_dir: str, query: Mapping, _body: Any):
    """Day & night over the flat sheet: the night at ``month`` (0-11) and
    ``hour`` (the north edge's clock) as a PNG to lay over the map."""
    from world.flat_almanac import night_png
    from world.ui_text import Text, error_body
    from .parsers import BinaryResponse
    try:
        body = night_png(world_dir, (query.get("month") or ["0"])[0],
                         (query.get("hour") or ["12"])[0])
    except (TypeError, ValueError):
        return JsonResponse(error_body(Text("Give the month and hour as numbers")), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 404)
    return BinaryResponse(body, "image/png", cache_control="no-store")


def _terrain3d(_world_id: str, world_dir: str, query: Mapping, _body: Any):
    """The whole sheet as ground for Explore in 3D, a ringworld's bent into
    its cylinder by the viewer (world/flythrough.py ``flat_payload``)."""
    from world.flythrough import flat_payload
    from world.ui_text import error_body
    from .parsers import BinaryResponse
    try:
        body = flat_payload(world_dir, (query.get("nodes") or [None])[0])
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    except (OSError, KeyError) as exc:
        return JsonResponse(error_body(exc), 404)
    return BinaryResponse(body, "application/octet-stream", cache_control="no-store")


def _sharpen(world_id: str, world_dir: str, query: Mapping, _body: Any):
    """Draw a built map where it covers the window, otherwise refine the sheet."""
    from world.downscale import MAP_STYLES
    from world.flat_closer import sheet_for
    from world.planar_grid import measuring
    from world.sharpen_views import SETTLEMENT, VIEWS
    from .parsers import query_value
    from .world_map_reads import _flat_sharpen

    view = query_value(query, "view", "relief") or "relief"
    if view not in MAP_STYLES and view not in VIEWS and view != SETTLEMENT:
        return JsonResponse(unavailable(), 200)
    plain = {name: value for name, value in query.items()
             if name not in ("projection", "centre_lon", "sheet", "piece")}
    with measuring(sheet_for(world_dir)):
        return _flat_sharpen(world_id, world_dir, plain, {"world_id": world_id})


def _land_map(world_id: str, world_dir: str, query: Mapping, _body: Any):
    from world.flat_closer import sheet_for
    from world.planar_grid import measuring
    from world.sharpen_views import VIEWS
    from .parsers import query_value
    from .world_map_reads import get_dynamic_map

    view = query_value(query, "view", "")
    if view == "civilization":
        from world import render_cache
        from world.flat_world import png_bytes, saved_settlement_map
        from world.freshness import input_stamp
        from world.ui_text import error_body
        from .parsers import BinaryResponse
        inputs = ("world_data.npz", "world_config.json", "atlas_source.json")
        stamp = input_stamp(world_dir, inputs)
        try:
            body = render_cache.cached(
                world_dir, render_cache.key("flat-settlement", 1, stamp),
                lambda: png_bytes(saved_settlement_map(world_dir)),
                keep=lambda: input_stamp(world_dir, inputs) == stamp)
        except (KeyError, OSError, ValueError) as exc:
            return JsonResponse(error_body(exc), 400)
        return BinaryResponse(body, "image/png", body_etag=True)
    if view not in VIEWS:
        return JsonResponse(unavailable(), 200)
    plain = {key: value for key, value in query.items() if key not in ("projection", "centre_lon", "caption", "globe")}
    with measuring(sheet_for(world_dir)):
        return get_dynamic_map(world_id, world_dir, plain, {"world_id": world_id})


#: Answered by the flat world's own readers: (family, route tail) -> answer.
FLAT_ANSWERS: dict[tuple[str, str], Callable[..., Any]] = {
    ("world_read", "cell"): _cell,
    ("world_read", "maps"): _maps,
    ("world_read", "map-tile"): _map_tile,
    ("world_read", "dynamic-map"): _land_map,
    ("world_read", "place-finder"): _places,
    ("world_read", "flat-world"): _record,
    ("world_read", "flat-world/night"): _night,
    ("world_read", "flat-world/terrain3d"): _terrain3d,
    ("world_read", "downscale/sharpen"): _sharpen,
    ("world_exports", "export/geojson"): _geojson,
    ("world_exports", "export/svg"): _svg,
    # Export -> SVG asks for the globe's vector map; a flat world answers
    # with its own sheet rather than refusing.
    ("world_exports", "export/vector-map/svg"): _svg,
}

#: The climate's readers a flat world opens (P3, and the almanac in P4): it saves the four seasons
#: under the globe archive's names, its twelve months, currents and Köppen
#: classes (world/flat_world.py ``seasonal_fields``), so the climograph, the
#: Climate Lab's seasons and checks, and the Weather year read it as they
#: read a globe; their few latitude readings take the flat world's spin
#: latitude (world/flat_climate.py ``spin_latitude``). The Lab's "change one
#: thing" is the flat world's own since P4: its comparison solves the flat
#: climate twice (world/flat_lab.py) and applying it is a flat rebuild
#: (:func:`post_flat_climate_apply`); the review bundle stays refused.
CLIMATE_READS = frozenset({
    "climograph", "climograph/file", "climate-seasons", "climate-profiles",
    "climate-moisture-path", "climate-plausibility", "weather-year", "weather-year/frame",
    "weather-year/vectors", "weather-year/events", "weather-year/sheet",
    # P4: the almanac follows the flat sun (world/flat_almanac.py).
    "almanac", "almanac/file",
})

#: The peoples' readers a flat world opens (P5b): it saves its places,
#: realms, roads, sea lanes, names and lore under the globe's names
#: (world/flat_publish.py), and these read them as they read a globe's.
#: Their few measurements of distance and position read the sheet: the
#: gazetteer's distances, bearings and "Where" (world/gazetteer.py
#: ``_World.sheet``), the routes' lengths (world/measurements.py
#: ``route_length_km``) and the lore's (world/lore.py ``LoreForge.sheet``).
PEOPLE_READS = frozenset({
    # The World map's names: towns, realms and routes (the lore overlay),
    # and the features' names at every zoom.
    "lore-map", "map-names", "waterworks",
    # The gazetteer's dossiers and hover cards, the Compendium's lore.
    "gazetteer", "gazetteer/entry", "gazetteer/cards", "omni-search", "lore-detail", "settlement-catalog",
    "arms", "flags", "coinage", "relations-graph",
    # The Naming studio and the Lexicon's tools.
    "names/by-meaning", "name-forge", "name-forge/file", "tongues/figure", "tongues/say",
    "tongues/voice",
})

#: The natural regions and the author's own peoples a flat world opens
#: (P6). Its natural regions are measured on the sheet and saved under the
#: globe's names (world/flat_regions.py), so the Regions panel, the
#: gazetteer's Lands and the region links read them as a globe's; its own
#: regions' areas and brushes are the sheet's (world/own_regions.py
#: ``SheetGround``). The realm roster, the Nations panel and the divisions
#: read what the flat build saved, measured on the sheet (world/nations.py,
#: world/nation_brief.py, world/divisions.py), and their edits are rebuilt
#: by the flat build (studio_routes/flat_world_edits.py).
REGION_READS = frozenset({"physiography", "physiography/{path}", "own-regions", "own-regions/field"})
NATION_READS = frozenset({"nations", "nations/field", "nation-brief", "divisions"})
NATION_ACTIONS = frozenset({
    "own-regions", "nation-brief", "nation-brief/check", "nation-operation", "nations/preview",
    "feature-realm-operation", "feature-route-operation", "feature-civilization-operation",
})
NATION_MUTATIONS = frozenset({"nation-colour", "nation-powers", "nation-tongue", "drawn-relations", "waterworks"})

#: Travel, trade and towns on a flat world (P6). A journey is costed on the
#: sheet (world/travel_geometry.py ``SheetTravelGrid``: straight steps, the
#: planar router, the seam closed unless the sheet is a torus), so the
#: Journey Lab's routes, itineraries, reach maps, news, distance charts and
#: pointcrawls are in straight km; the markets' prices and the trade flows
#: are measured on the sheet (world/markets.py); a town's Settlement Studio
#: reading, its town plan and the city builder are framed on the sheet
#: (world/settlement_context.py, world/city_site.py).
TRAVEL_READS = frozenset({
    "travel/places", "travel/distances", "travel/distances/file", "travel/reach",
    "travel/reach/file", "travel/pointcrawl", "travel/pointcrawl/file", "travel/news",
    "trade-flows", "trade-flows/file", "price-list", "price-list/file",
    "settlement-context", "town-plans", "town-plans/drawing", "places/{place_id}/city",
    "places/{place_id}/city-site", "town-services", "town-services/file", "town-services/inn",
    "town-services/inn/file",
})
TRAVEL_ACTIONS = frozenset({"travel/route", "travel/itinerary", "travel/roll", "city-ground",
                            "city-names"})

#: Living History on a flat world (P6): the run and the border tracer are
#: measured on the sheet (world/living_history.py ``run_history``,
#: world/history_ground.py: straight distances, cells of one size, the
#: east and west edges joined only on a torus).
HISTORY_READS = frozenset({"history", "history/eras", "history/why"})

#: Render Studio on a flat world (P6): its sheets take the flat world's
#: shape, a km grid for meridians, a scale bar that holds everywhere and
#: ground per pixel the same at every row (world/render_studio.py, the
#: source's ``sheet``). Since section 15 the tilted camera reads the
#: sheet's ground scale (``sheet_elevation``) and says nothing of poles,
#: and the decorated seas, editable terrain and the feature-label groups
#: place their marks on the sheet's own fractions.
RENDER_TOOLS = frozenset({"render-studio/view", "render-studio/job", "render-studio/renders",
                          "render-studio/download", "render-studio/{path}",
                          "render-studio/oblique", "render-studio/psd"})
RENDER_ACTIONS = frozenset({"render-studio/plan", "render-studio/preview",
                            "render-studio/preview-layers", "render-studio/oblique",
                            "render-studio/decorate-seas", "render-studio/editable-terrain", "render-studio/flyover"})
RENDER_READS = frozenset({"render-studio/feature-labels"})

#: The atlas on a flat world (section 13 of docs/design/flat-worlds.md):
#: the build frames its plates on the sheet in km (world/flat_atlas.py),
#: the renderer draws them flat with a km grid and a km scale bar, and the
#: label editor, the plate editor, closer looks, the bound atlas and the
#: plates' freshness read them as a globe's.
ATLAS_READS = frozenset({"plates", "atlas-labels", "atlas-plate-edits", "plate-poster",
                         "plate-preview/{path}", "plate-zoom", "plate-zoom/block",
                         "plate-zoom/labels"})
ATLAS_MUTATIONS = frozenset({"atlas-labels", "atlas-plate-edits"})
ATLAS_EXPORTS = frozenset({"export/atlas_pdf", "export/atlas_pdf/plan"})
ATLAS_JOBS = frozenset({"atlas/render-deferred", "atlas/render-unlabelled",
                        "atlas/render-variants", "export/atlas_pdf"})

#: Closer maps of a flat world (docs/design/flat-worlds.md section 14): its
#: continent and region maps, re-simulated 2, 4 and 8 times finer on the
#: sheet. They run the globe's own routes and engines measured on the sheet
#: (world/flat_closer.py): every frame is a window of the sheet, straight
#: km and no projection, and the world they read is the sheet's grid. A
#: job's runner is measured too (:class:`Measured`). A flat map has no
#: projection to choose: its large map and plates are the plain km sheet
#: (:data:`LARGE_MAP_READS`); the close-up samples a circle on the same sheet.
CLOSER_MAP_READS = frozenset({
    "continents", "continents/{path}", "continent-map", "continent-tile", "continent-cell",
    "continent-heightmap", "continent-terrain3d", "continent-engine-pack", "continent-print-tiles", "continent-overlays", "continent-weather",
    "continents/{path}/labels", "continents/{path}/features", "continents/{path}/feature",
    "continents/{path}/focus",
    "region-maps", "region-maps/{path}", "region-maps/{path}/places", "region-maps/{path}/roads",
    "region-maps/{path}/labels", "region-maps/{path}/features", "region-maps/{path}/feature",
    "region-maps/{path}/focus", "region-world", "region-world/picture",
    "regions", "region", "region/image", "region-world/sheet", "region-world/sheet-info",
    "region-heightmap", "region-terrain3d", "region-engine-pack", "region-print-tiles", "region-view", "region-tile", "region-cell",
    "region-overlays", "region-weather",
})
CLOSER_MAP_ACTIONS = frozenset({"region-maps", "region-world/candidates", "continent-sculpt",
                                "region-sculpt"})
CLOSER_MAP_JOBS = frozenset({"continents/{path}/generate", "continents/{path}/detail",
                             "region-maps/{path}/generate", "region-world"})
#: Campaigns on a flat world (docs/design/flat-worlds.md section 15): the
#: table, its clock and weather, the living world's news and markets, the
#: battles, the fog and the players' pages run the globe's routes measured
#: on the sheet, so a token's reach, a fog circle, the nearest town and a
#: battle's ground are straight km (world/campaign_fog.py,
#: world/living_world.py ``_km``, world/battle_sim.py). The players' atlas
#: draws the flat atlas plates again with what the party knows, and its
#: hidden places' ground goes to the nearest place on the sheet
#: (world/player_atlas.py). The handout and the interactive page are built
#: on the flat build's clean copy of the sheet (``projection_sources``).
CAMPAIGN_READS = frozenset({
    "campaigns", "campaigns/heard", "campaigns/invite", "campaigns/living", "campaigns/market",
    "campaigns/since", "campaigns/snapshot-diff", "campaigns/starters", "campaigns/today",
})
CAMPAIGN_MUTATIONS = frozenset({"campaigns", "campaigns/invite"})
CAMPAIGN_ACTIONS = frozenset({"campaign-battle", "campaign-war", "campaigns/region-table"})
CAMPAIGN_EXPORTS = frozenset({"export/campaign-board", "export/session-sheet",
                              "export/player-handout", "export/player-vault",
                              "export/player-atlas", "export/interactive"})
CAMPAIGN_JOBS = frozenset({"player-atlas/render"})

#: Closer maps' and the whole world's large maps and closer maps' atlas
#: plates on a flat world (section 15). A continent's or a region's large
#: map, its Render Studio sheet and its plates are drawn on its window of
#: the sheet, the legend saying where on the sheet it lies; the whole world
#: is the plain sheet in km, with no projection to choose
#: (world/world_large_map.py ``SheetFrame`` with a sheet).
LARGE_MAP_READS = frozenset({
    "large-map/download", "large-map/latest", "large-map/plan", "large-map/poster",
    "large-map/sheet", "large-map/oblique", "continent-atlas", "continent-atlas/plate",
    "region-atlas", "region-atlas/plate",
})
LARGE_MAP_ACTIONS = frozenset({"large-map/preview", "large-map/sheet", "large-map/oblique"})
LARGE_MAP_JOBS = frozenset({"large-map/export"})

#: (family -> route tails) run measured on the flat world's sheet. The
#: Regions panel's own regions are among them: on a closer map they read
#: its frame.
MEASURED: dict[str, frozenset[str]] = {
    "world_read": CLOSER_MAP_READS | frozenset({"own-regions", "own-regions/field"})
    | CAMPAIGN_READS | LARGE_MAP_READS,
    "world_actions": CLOSER_MAP_ACTIONS | frozenset({"own-regions"}) | CAMPAIGN_ACTIONS
    | LARGE_MAP_ACTIONS,
    "world_mutations": CAMPAIGN_MUTATIONS,
    "world_exports": CAMPAIGN_EXPORTS,
    "jobs": CLOSER_MAP_JOBS | CAMPAIGN_JOBS | LARGE_MAP_JOBS | frozenset({"rebuild-drafts"}),
}

#: Let through: these routes read the author's own files (writing,
#: measurements, pins, presentation), the saved archive's plain fields, the
#: climate a flat world saves (:data:`CLIMATE_READS`) or its peoples
#: (:data:`PEOPLE_READS`). Every other route is refused on a flat world.
PASS_THROUGH: dict[str, frozenset[str]] = {
    "world_read": frozenset({
        "file/{path}", "presentation", "annotations", "lore_overrides", "lore_entry_history",
        "observatory", "observatory/constellations", "observatory/constellations/lore",
        "observatory/eclipses", "star-chart", "map-symbols", "bestiary", "bestiary/range", "wildlife",
        # The author's moons and planets, mapped (world/body_maps.py).
        "body-maps", "body-maps/file",
        "food-web", "food-web/cascade", "foodways/file", "realm-dashboard", "realm-dashboard/file",
        "calendar", "calendars", "calendars/sheet", "calendars/dates", "calendars/foundry",
        "calendars/calendarium", "sky-dates", "sky-dates/day", "natal-sky",
        "place-shortlists", "map-measurements", "colour-ramps", "furniture-designs", "furniture-designs/preview", "edits", "sync-safety", "names", "lexicon",
        "title-picture", "rebuild-drafts", "story-canvases",
        "manuscript", "manuscript/chapter", "manuscript/history", "manuscript/search",
        "manuscript/text", "manuscript/export", "manuscript/ebook-check", "manuscript/links", "manuscript/glossary",
    }) | CLIMATE_READS | PEOPLE_READS | REGION_READS | NATION_READS | TRAVEL_READS
    | HISTORY_READS | ATLAS_READS | RENDER_READS,
    "world_exports": frozenset({"export/hexcrawl", "export/vtt-map", "export/foundry-module", "export/heightmap", "export/obj", "export/stl", "export/glb",
                                "export/project_backup", "export/mbtiles",
                                "export/xyz-tiles", "recipe",
                                "codex/zip", "export/story-canvas", "export/star-poster/plan",
                                "export/star-poster/pdf"}) | ATLAS_EXPORTS,
    "world_mutations": frozenset({
        "story-pins", "observatory", "observatory/constellations", "observatory/constellations/lore", "body-maps",
        "", "calendars", "bestiary", "wildlife", "food-web", "map-measurements", "colour-ramps", "furniture-designs", "presentation", "manuscript", "lore_overrides",
        "lore_overrides/merge", "weather-year/sheet",
        # Renaming in the Naming studio, one name or a batch (P5b).
        "names", "names/batch",
    }) | NATION_MUTATIONS | frozenset({"history/pins"}) | ATLAS_MUTATIONS,
    # P4: the Climate Lab's comparison answers a flat world from its own
    # climate (world/flat_lab.py, through world/climate_lab.py).
    "world_actions": frozenset({"place-shortlists", "sync-safety", "writing/import", "story-canvases",
                                "climate-compare", "sculpt-levels", "biome-names"}) | NATION_ACTIONS | TRAVEL_ACTIONS
    | RENDER_ACTIONS,
    "world_tools": RENDER_TOOLS,
    "jobs": frozenset({"world-setup", "flat-sculpt", "duplicate", "history/run", "render-studio/render"})
    | ATLAS_JOBS,
}


#: Jobs a flat world runs its own way: (family, route tail) -> the job's
#: route, which takes the dispatcher's context to launch it.
FLAT_JOBS: dict[tuple[str, str], Callable[..., Any]] = {}


def _tail(pattern: str) -> str:
    prefix = "/api/worlds/{world_id}"
    return pattern[len(prefix):].lstrip("/") if pattern.startswith(prefix) else pattern


def intercept(family: str, routes: Iterable[Any], path: str, method: str | None, worlds_root: str | None,
              query: Mapping | None = None, body: Any = None, context: Any = None) -> Any:
    """A flat world's answer for a route under ``/api/worlds/<id>/``, or None
    to let the family dispatch it as it always does.

    ``routes`` is the family's route table (rows with ``pattern`` and
    ``expression``, and ``method`` for PATCH routes).
    """
    if not worlds_root:
        return None
    match = _WORLD_PATH.match(path)
    if match is None:
        return None
    world_id = match.group("world_id")
    if "/" in world_id or world_id in (".", ".."):
        return None
    world_dir = os.path.join(worlds_root, world_id)
    from world.flat_library import FLAT_FILE
    if not os.path.isfile(os.path.join(world_dir, FLAT_FILE)):
        return None
    route = next((row for row in routes
                  if (method is None or getattr(row, "method", method) == method)
                  and row.expression.fullmatch(path)), None)
    if route is None:
        return None
    tail = _tail(route.pattern)
    job = FLAT_JOBS.get((family, tail))
    if job is not None:
        from .request import resolve_world_directory
        resolved, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        return job(world_id, resolved, body or {}, context or {})
    answer = FLAT_ANSWERS.get((family, tail))
    if answer is not None:
        from .request import resolve_world_directory
        resolved, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        return answer(world_id, resolved, query or {}, body)
    if tail in MEASURED.get(family, frozenset()):
        from world.flat_closer import sheet_for
        return Measured(sheet_for(world_dir))
    if tail in PASS_THROUGH.get(family, frozenset()):
        return None
    if family in READ_FAMILIES:
        return JsonResponse(unavailable(), 200)
    from world.ui_text import Text, error_body
    return JsonResponse({
        **error_body(Text("Flat worlds are experimental: this is not on a flat world yet.")),
        **unavailable(),
    }, 409)


class Measured:
    """The answer of :func:`intercept` for a route a flat world runs the
    globe's way measured on its sheet (:data:`MEASURED`): the family's own
    dispatcher runs inside :func:`world.planar_grid.measuring`, and a job it
    starts runs its runner inside it too (a job runs on its own thread,
    which does not carry the measure)."""

    __slots__ = ("sheet",)

    def __init__(self, sheet: Sheet | None) -> None:
        self.sheet = sheet

    def run(self, dispatcher: Callable[..., Any], args: tuple, kwargs: dict) -> Any:
        from world.planar_grid import measuring
        context = kwargs.get("context")
        if isinstance(context, Mapping) and callable(context.get("launch")):
            kwargs = dict(kwargs, context=_measured_context(context, self.sheet))
        with measuring(self.sheet):
            return dispatcher(*args, **kwargs)


def _measured_context(context: Mapping[str, Any], sheet: Sheet | None) -> dict[str, Any]:
    """The job routes' context with a launch whose runner is measured."""
    launch = context["launch"]

    def measured_launch(spec: JobLaunch) -> tuple[dict[str, Any], int]:
        runner = spec.runner

        def on_sheet(handle: JobHandle) -> None:
            from world.planar_grid import measuring
            with measuring(sheet):
                return runner(handle)
        return launch(dataclasses.replace(spec, runner=on_sheet))
    return {**context, "launch": measured_launch}


#: The families whose every route only reads (GET). A read a flat world has
#: no reader for yet is not a failure: it is answered 200 with
#: :func:`unavailable`, and the panel asking says so quietly
#: (web/shared-helpers.js ``notOnFlatWorld``). A write is still refused
#: with 409, so nothing reads as saved.
READ_FAMILIES = frozenset({"world_read", "world_exports", "world_tools"})


def unavailable() -> dict[str, Any]:
    """The one answer for what a flat world does not have yet."""
    from world.ui_text import Text
    reason = Text("Not on flat worlds yet")
    return {"available": False, "reason": str(reason), "i18n": {"reason": reason.message()},
            "flat_world": True}


# ---------------------------------------------------------------------------
# Sculpt
# ---------------------------------------------------------------------------

def post_flat_sculpt(world_id: str, world_dir: str, body: Mapping[str, Any],
                     context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    """Keep a flat world's Sculpt marks and rebuild it with them, as a job.

    ``marks`` is the whole list after the author's change (each mark at
    ``lat``/``lon`` on the map, or ``x_km``/``y_km`` on the sheet), or with
    ``append`` the marks to add. ``active_revision``, when sent, must be the
    world's, so marks made on a world that changed since are not pressed into
    the new one.
    """
    from world.flat_library import is_flat_world
    from world.flat_world import submitted_marks
    from world.jobs import JobLaunch
    from world.manifest import load_manifest
    from world.ui_text import Text, error_body
    if not is_flat_world(world_dir):
        return JsonResponse(error_body(Text("This world is not a flat world")), 400)
    manifest = load_manifest(world_dir) or {}
    expected = body.get("active_revision")
    if expected is not None and str(expected) != str(manifest.get("active_revision") or ""):
        return JsonResponse({
            **error_body(Text("This world changed after the edit list was loaded. Reload it before "
                              "applying changes.")),
            "active_revision": manifest.get("active_revision")}, 409)
    try:
        marks = submitted_marks(world_dir, body.get("marks"), append=body.get("append"))
    except (TypeError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    launch = context.get("launch")
    if launch is None:
        raise RuntimeError("Job route lacks context launch")
    payload, status = launch(JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] rebuilding the flat world with {len(marks)} sculpt marks",
        first_step=Text("Rebuilding the flat world…"),
        runner=lambda handle: run_flat_rebuild(handle, world_dir, marks),
        kind="generation", cancellable=False, world_dir=world_dir, exclusive=True,
        started_response={"marks": len(marks)}))
    return JsonResponse(payload, status)


def run_flat_rebuild(handle: JobHandle, world_dir: str, marks: list) -> None:
    """The job: keep the marks, build the whole flat world again in its folder,
    record the revision."""
    from world.config import load_saved_config
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import atomic_write_json, read_json, record_revision, update_manifest
    from world.ui_text import Figure, Text
    started = time.time()
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    overrides = dict(overrides, flat_sculpt=list(marks))
    atomic_write_json(os.path.join(world_dir, "overrides.json"), overrides)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _migration = load_saved_config(saved)
    cfg = dataclasses.replace(cfg, out_dir=world_dir)
    try:
        build(cfg, log_callback=handle.log, progress_callback=handle.progress)
        record_revision(world_dir, kind="edit", label="Flat world sculpt",
                        resolved_config=cfg, extra={"flat_sculpt": len(marks)})
        update_manifest(world_dir, {"project_status": "completed"})
        rebuild_index()
    except Exception as exc:
        handle.fail(exc, Text("Failed: {error}", error=str(exc)))
        return
    handle.complete(Text("Finished in {seconds}s", seconds=Figure(time.time() - started, ".1f")),
                    outputs={"flat_sculpt": len(marks)})


# ---------------------------------------------------------------------------
# The Climate Lab's apply
# ---------------------------------------------------------------------------

def post_flat_climate_apply(world_id: str, world_dir: str, body: Mapping[str, Any],
                            context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    """``POST /api/worlds/<id>/climate-apply`` on a flat world: the compared
    change written into its config and the whole flat world built again
    (3 to 8 s), with a before-and-after review. ``preview`` says what it
    would do without running anything. The plates and Sculpt marks make the
    same ground from the same seed, so the terrain stands still."""
    from world.flat_lab import plan
    from world.jobs import JobLaunch
    from world.manifest import load_manifest
    from world.ui_text import Text, error_body
    changes = body.get("changes")
    if not isinstance(changes, Mapping) or not changes:
        return JsonResponse(error_body(Text("Climate changes must be an object")), 400)
    try:
        planned = plan(world_dir, changes)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    label = planned["label"]
    described = {"label": label, "i18n": {"label": label.message()},
                 "changed": planned["changed"], "estimate": None, "keeps_terrain": True,
                 "flat_world": True}
    if body.get("preview"):
        return JsonResponse(described)
    manifest = load_manifest(world_dir) or {}
    launch = context.get("launch")
    if launch is None:
        raise RuntimeError("Job route lacks context launch")
    payload, status = launch(JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=f"[   0.0s] rebuilding the flat world — {label}",
        first_step=label,
        runner=lambda handle: run_flat_climate(handle, world_dir, planned),
        kind="climate", cancellable=False, world_dir=world_dir, exclusive=True,
        started_response={"label": label, "i18n": {"label": label.message()},
                          "settings": dict(planned["fields"])}))
    return JsonResponse(payload, status)


def run_flat_climate(handle: JobHandle, world_dir: str, planned: Mapping[str, Any]) -> None:
    """The job: the change into the config, the flat world built again in its
    folder, a revision named for the change and the review of what it did.
    A failure puts the previous settings back."""
    from world.climate_lab import climate_measures, climate_review
    from world.config import load_saved_config
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import atomic_write_json, read_json, record_revision, update_manifest
    from world.ui_text import Figure, Text
    started = time.time()
    config_path = os.path.join(world_dir, "world_config.json")
    previous = read_json(config_path, {}) or {}
    try:
        before = climate_measures(world_dir)
    except (OSError, ValueError, KeyError):
        before = None
    updated = dict(previous)
    updated.update(planned["fields"])
    try:
        cfg, _migration = load_saved_config(updated)
        cfg = dataclasses.replace(cfg, out_dir=world_dir)
        build(cfg, log_callback=handle.log, progress_callback=handle.progress)
        extra: dict = {"climate_settings": dict(planned["fields"])}
        outputs = None
        if before is not None:
            review = climate_review(before, climate_measures(world_dir), label=planned["label"])
            review["rebuilt"] = "whole"
            extra["climate_review"] = review
            outputs = {"climate_review": review}
        record_revision(world_dir, kind="climate", label=planned["label"],
                        resolved_config=cfg, extra=extra)
        update_manifest(world_dir, {"project_status": "completed"})
        rebuild_index()
    except Exception as exc:
        atomic_write_json(config_path, previous)
        handle.fail(exc, Text("Failed: {error}", error=str(exc)))
        return
    handle.complete(Text("Finished in {seconds}s", seconds=Figure(time.time() - started, ".1f")),
                    outputs=outputs)


FLAT_JOBS[("jobs", "climate-apply")] = post_flat_climate_apply


def _flat_edits(name: str) -> Callable[..., Any]:
    def route(world_id: str, world_dir: str, body: Mapping[str, Any],
              context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
        from . import flat_world_edits
        return getattr(flat_world_edits, name)(world_id, world_dir, body, context)
    return route


# P6: the edits of a flat world's peoples and its Realms & settlements
# choices, rebuilt by the flat build (studio_routes/flat_world_edits.py).
FLAT_JOBS[("jobs", "resimulate")] = _flat_edits("post_flat_resimulate")
FLAT_JOBS[("jobs", "generated-lore")] = _flat_edits("post_flat_generated_lore")
FLAT_JOBS[("jobs", "civilisation")] = _flat_edits("post_flat_civilisation")
# Section 15: the nations' chosen languages renamed by a flat rebuild.
FLAT_JOBS[("jobs", "nation-tongues")] = _flat_edits("post_flat_nation_tongues")
