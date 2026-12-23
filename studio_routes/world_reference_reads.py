"""Saved-world reference, history, geology and settlement reads."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Dict, Optional
import io
import math
import os
import urllib.parse
import zipfile

from studio_routes.parsers import (
    BinaryResponse,
    FileResponse,
    JsonResponse,
    RouteResponse,
    error_text,
    query_value,
)
from studio_routes.world_read_common import (
    Query,
    _finite_query,
    _integer_query,
    _saved_report,
    document_snapshot_read,
    unreadable_project_file,
)
from world import geosite_specs
from world.manifest import UnreadableProjectFile, load_manifest, read_json
from world.ui_text import Text, error_body, sidecars


def get_calendar(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """Derive the world's calendar from its saved orbital configuration."""

    from world.calendar import date_for_day, describe, world_calendar
    from world.config import load_saved_config

    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    calendar = world_calendar(world_dir, cfg)
    calendar["summary"] = describe(calendar)
    day = query_value(query, "day", "")
    if day:
        # ``calendar=C1`` names the date in that culture's calendar too.
        design = None
        if query_value(query, "calendar", ""):
            from world.calendar_designer import find
            design = find(world_dir, query_value(query, "calendar", ""), calendar)
        try:
            calendar["date"] = date_for_day(
                calendar, _finite_query(query, "day", "0"), design)
        except ValueError as exc:
            return JsonResponse(error_body(exc), 400)
    return JsonResponse(calendar)


def get_realm_shapes(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """Every realm's ground as outlines, for tinting the map by relations;
    with ``reach_km``, as the realms stood when each had grown that far."""
    from world.realm_shapes import realm_shapes
    try:
        reach = query_value(query, "reach_km", "")
        return JsonResponse(realm_shapes(world_dir, float(reach) if reach else None))
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(Text("The realms could not be traced: {error}", error=str(exc))), 400)


def get_relations_graph(_world_id: str, world_dir: str, _query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Every recorded relation in the world as one graph (world/relations_graph.py)."""
    from world.relations_graph import graph
    from world.ui_text import sidecars
    try:
        return JsonResponse(sidecars(graph(world_dir)))
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(Text("The web of relations could not be read: {error}", error=str(exc))), 400)


def get_lineages(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    from world import lineages
    from world.lore_override import get_lore_overrides
    from world.names import installed_tongues
    from world.tongues import specs_from_world_dir
    try:
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        overrides = get_lore_overrides(world_dir)
        with installed_tongues(specs_from_world_dir(world_dir)):
            result = lineages.build(lore, summary.get("names"), overrides.get("lineages"),
                                    religion_renames=(overrides.get("renames") or {}).get("religions"))
        return JsonResponse(result)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_flags(_world_id: str, world_dir: str, _query: Query,
              _params: Mapping[str, str]) -> JsonResponse:
    from world import flags
    try:
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        return JsonResponse({"flags": flags.write(world_dir, lore), "options": flags.options()})
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_arms(_world_id: str, world_dir: str, _query: Query,
             _params: Mapping[str, str]) -> JsonResponse:
    """Every realm's coat of arms: the design, its blazon, and its drawing."""
    from world import heraldry
    try:
        heraldry.ensure(world_dir)
        rows = heraldry.realm_arms(world_dir)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(Text("The arms could not be drawn: {error}", error=str(exc))), 400)
    return JsonResponse({"realms": [{**row, "path": heraldry.path_for(row["id"])} for row in rows],
                         "options": heraldry.options()})


def get_domestication(_world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    return _saved_report(
        world_dir, "domestication.json",
        "This world has no domestication survey; re-simulate it to derive one",
    )


def get_aquifers(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    return _saved_report(
        world_dir, "aquifers.json",
        "This world has no aquifer survey; re-simulate it to derive one",
    )


def get_physiography(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    return _saved_report(
        world_dir, "physiography.json",
        "This world has no physiographic regions; re-simulate it to derive them",
    )


def get_physiography_detail(_world_id: str, world_dir: str, _query: Query,
                            params: Mapping[str, str]) -> JsonResponse:
    report = get_physiography(_world_id, world_dir, _query, params)
    if report.status != 200:
        return report
    from world.physiography import region_detail

    detail = region_detail(
        report.body, urllib.parse.unquote(params.get("path", "")))
    if detail is None:
        return JsonResponse(error_body(Text("Physiographic region not found")), 404)
    return JsonResponse(
        detail, body_etag=True,
        cache_control="private, no-cache, must-revalidate")


def get_lore_detail(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """The lore sections the world record left out (world/manager.py DEFERRED_LORE)."""
    from world.lore_override import lore_overrides_revision
    from world.manager import deferred_lore

    try:
        return JsonResponse({"lore": deferred_lore(world_dir),
                             "lore_revision": lore_overrides_revision(world_dir)})
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)


def get_lore_map(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    from world.political_maps import ensure_saved

    try:
        # Keep slow first-open geometry outside the document lock. The
        # snapshot follows a rename that landed while we were preparing it.
        ensure_saved(world_dir)
        return _lore_map_snapshot(_world_id, world_dir, _query, _params)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


@document_snapshot_read
def _lore_map_snapshot(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    from world.kept_answers import kept
    from world.lore_map import build_lore_overlay
    from world.manifest import shared_reads
    from world.scene_projects import root as scenes_root

    with shared_reads():
        return JsonResponse(kept(
            world_dir, "lore-map",
            lambda: build_lore_overlay(world_dir, prepare=False),
            parts=(os.path.basename(world_dir), "sheet-marks"), roots=(str(scenes_root()),)))


def get_reading(_world_id: str, world_dir: str, query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """A hover line for one cell: Köppen and why, wind and belt, biome."""
    from world.hover_reading import read_point

    try:
        lat = _finite_query(query, "lat", "0")
        lon = _finite_query(query, "lon", "0")
        season = query_value(query, "season", "") or None
        layer = query_value(query, "layer", "") or None
        if layer == "species_ranges":
            from world.species_ranges import envelope_reading
            return JsonResponse(envelope_reading(
                world_dir, lat, lon, query_value(query, "species", "") or None,
                query_value(query, "compare_species", "none"),
                query_value(query, "variant", "suitability")))
        parameters={key:query_value(query,key,'') for key in ('variant','origin','season','direction','sea_level_delta','species','compare_species') if query_value(query,key,'')}
        return JsonResponse(read_point(world_dir, lat, lon, season, layer, parameters))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_station(_world_id: str, world_dir: str, query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """A weather station for one place: wind, heat, rain, tide and sunrise."""
    from world.station_card import read

    try:
        lat = _finite_query(query, "lat", "0")
        lon = _finite_query(query, "lon", "0")
        season = query_value(query, "season", "") or None
        day_text = query_value(query, "day", "")
        day = float(day_text) if day_text else None
        return JsonResponse(read(world_dir, lat, lon, season, day))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_map_histogram(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    """How much of a data map lies in each step of its key's colour scale."""
    from world.layer_reading import histogram

    view = query_value(query, "view", "")
    parameters = {key: query_value(query, key, '') for key in (
        'variant', 'origin', 'season', 'direction', 'sea_level_delta', 'species',
        'compare_species') if query_value(query, key, '')}
    try:
        result = histogram(world_dir, view, parameters)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    if result is None:
        return JsonResponse(error_body(Text("This map has no continuous colour scale")), 404)
    return JsonResponse(result)


def get_cartographer_packs(world_id: str, world_dir: str, _query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    from world.cartographer_packs import build_cartographer_packs
    from world.kept_answers import map_catalog

    # The whole catalogue again, as GET maps reads it, kept by the saved
    # files it is drawn from (world/kept_answers.py).
    return JsonResponse(build_cartographer_packs(map_catalog(world_id, world_dir)))


def get_health(_world_id: str, world_dir: str, _query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    from world.health import load_or_build_simulation_health

    try:
        return JsonResponse(load_or_build_simulation_health(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_roll_tables(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    from world.roll_tables import describe
    try:
        return JsonResponse(describe(world_dir))
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_bestiary(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """The author's creatures, each with its range read (world/bestiary.py)."""
    from world.bestiary import describe
    try:
        return JsonResponse(describe(world_dir))
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_bestiary_range(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """A creature's range drawn on the world, as a PNG."""
    from studio_routes.parsers import BinaryResponse
    from world.bestiary import range_png
    try:
        values = query.get('id') or ['']
        return BinaryResponse(range_png(world_dir, str(values[0])), content_type='image/png', cache_control='no-store')
    except KeyError as exc:
        return JsonResponse({'error': str(exc.args[0] if exc.args else exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_hex_keys(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """The game master's notes on hexcrawl hexes (world/hex_key.py)."""
    from world.hex_key import read
    try:
        return JsonResponse(read(world_dir))
    except (OSError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_campaigns(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    from world.campaign import load_campaigns

    try:
        return JsonResponse(load_campaigns(world_dir, map_only=query_value(query, "part", "") == "map"))
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_campaign_catchup(world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    from world.campaign_catchup import build
    from world.campaign_invite import catchup_key, scope
    from .tabletop_lan import current

    campaign_id = (query.get("campaign") or [""])[0]
    session_id = (query.get("session") or [""])[0]
    player = (query.get("player") or [""])[0]
    invitation = current(scope(world_id, campaign_id))
    roster = {catchup_key(row["id"]): row["name"] for row in invitation.roster()} if invitation else {}
    try:
        return JsonResponse(build(world_dir, campaign_id, session_id, player, roster))
    except KeyError:
        return JsonResponse(error_body(Text("Choose a closed session and a player in this campaign.")), 404)
    except (OSError, TypeError, ValueError):
        return JsonResponse(error_body(Text("Could not prepare the player catch-up.")), 400)


def get_campaign_starters(_world_id: str, world_dir: str, _query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    """The starter campaigns this world can make (world/campaign_starters.py)."""
    from world.campaign_starters import previews
    from world.manifest import shared_reads

    try:
        # Each starter's date read the world's calendars and cultures again,
        # parsing the summary ten times (0.5 s at Quick, on every world open).
        def build() -> Any:
            with shared_reads():
                # A generated calendar's name and date are said from sidecars.
                return sidecars(previews(world_dir))

        # Kept by the saved files it is drawn from (world/kept_answers.py).
        from world.kept_answers import kept
        return JsonResponse(kept(world_dir, "campaign-starters", build,
                                 parts=os.path.basename(world_dir)))
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_campaign_invite(world_id: str, _world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    from .tabletop_lan import campaign_status
    return JsonResponse(campaign_status(world_id, (query.get('campaign') or [''])[0]))


def get_hotspots(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    from world.world_hotspots import read

    try:
        return JsonResponse(read(world_dir))
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_campaign_snapshot_diff(_world_id: str, world_dir: str, query: Query,
                               _params: Mapping[str, str]) -> JsonResponse:
    from world.campaign import compare_snapshots

    try:
        return JsonResponse(compare_snapshots(
            world_dir,
            query_value(query, "campaign_id", "") or "",
            query_value(query, "before", "") or "",
            query_value(query, "after", "") or None,
        ))
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_regional_projects(_world_id: str, world_dir: str, _query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    from world.regional_projects import load_regional_projects

    try:
        return JsonResponse(load_regional_projects(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_continents(_world_id: str, world_dir: str, _query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """Every continent of the world, framed for a continent map.

    A world made before continent maps answers an empty listing with
    ``needs_update`` (200, not 409): the World map reads the listing ahead
    of every zoom hand-off, and a refusal there would be a console error
    on each world that only needs updating.
    """
    from world.continents import ContinentsUnavailable, list_continents

    try:
        return JsonResponse(list_continents(world_dir))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True, "continents": []})
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_continent(_world_id: str, world_dir: str, _query: Query,
                  params: Mapping[str, str]) -> JsonResponse:
    """One continent's record (``continents/<number>``): its frame, tiles,
    islands and status."""
    from world.continents import ContinentsUnavailable, continent_record

    number = str(params.get("path") or "")
    if not (number.isdigit() and len(number) <= 6):
        return JsonResponse(error_body(Text("A continent is named by its number")), 404)
    try:
        return JsonResponse(continent_record(world_dir, int(number)))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except (FileNotFoundError, KeyError) as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _continent_read(world_dir: str, params: Mapping[str, str], read) -> JsonResponse:
    """A read of a generated continent map's named things
    (world/continent_gazetteer.py): ``read(number)`` gives the body."""
    from world.continent_features import ContinentNotGenerated
    from world.continent_gazetteer import FeatureNotFound
    from world.continents import ContinentsUnavailable

    number = str(params.get("path") or "")
    if not (number.isdigit() and len(number) <= 6):
        return JsonResponse(error_body(Text("A continent is named by its number")), 404)
    try:
        return JsonResponse(read(int(number)), body_etag=True,
                            cache_control="private, no-cache, must-revalidate")
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except ContinentNotGenerated as exc:
        return JsonResponse({**error_body(exc), "needs_generate": True}, 409)
    except (FileNotFoundError, KeyError, FeatureNotFound) as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _optional_int(query: Query, name: str) -> Optional[int]:
    value = query_value(query, name)
    if value in (None, ""):
        return None
    number = int(value)
    if number < 0 or number > 1 << 20:
        raise ValueError(f"{name} is out of range")
    return number


def get_continent_labels(_world_id: str, world_dir: str, query: Query,
                         params: Mapping[str, str]) -> JsonResponse:
    """The names one tile of a continent map shows at one zoom (``z``, and
    ``x``/``y`` for the tile; every name at that zoom without them), for the
    viewer to draw as vectors."""
    from world.continent_gazetteer import labels

    def read(number: int) -> Dict[str, Any]:
        zoom = _optional_int(query, "z")
        x, y = _optional_int(query, "x"), _optional_int(query, "y")
        if (x is None) != (y is None):
            raise ValueError("A tile needs both x and y")
        return labels(world_dir, number, 0 if zoom is None else zoom, x, y,
                      level=query_value(query, "level", "standard") or "standard")

    return _continent_read(world_dir, params, read)


def get_continent_features(_world_id: str, world_dir: str, query: Query,
                           params: Mapping[str, str]) -> JsonResponse:
    """Every named feature and place of a continent map (``kind`` and ``q``
    narrow it), for Find places."""
    from world.continent_gazetteer import feature_list
    return _continent_read(world_dir, params, lambda number: feature_list(
        world_dir, number, kind=query_value(query, "kind") or None,
        query=query_value(query, "q") or None,
        level=query_value(query, "level", "standard") or "standard"))


def get_continent_feature(_world_id: str, world_dir: str, query: Query,
                          params: Mapping[str, str]) -> JsonResponse:
    """One named thing's dossier on a continent map (``id``): its measured
    figures, its name's meaning and the places nearest it."""
    from world.continent_gazetteer import dossier
    feature = query_value(query, "id") or ""
    if not feature:
        return JsonResponse(error_body(Text("Say which feature: id")), 400)
    return _continent_read(world_dir, params, lambda number: dossier(
        world_dir, number, feature,
        level=query_value(query, "level", "standard") or "standard"))


def get_continent_focus(_world_id: str, world_dir: str, query: Query,
                        params: Mapping[str, str]) -> JsonResponse:
    """A named sub-region's summary on a continent map (``id``): its
    climate, water, ground, life, peoples and places, and its outline."""
    from world.continent_gazetteer import focus
    feature = query_value(query, "id") or ""
    if not feature:
        return JsonResponse(error_body(Text("Say which region: id")), 400)
    return _continent_read(world_dir, params, lambda number: focus(
        world_dir, number, feature,
        level=query_value(query, "level", "standard") or "standard"))


def get_region_maps(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """Every region map of the world (world/region_maps.py): its extent,
    frame, and each detail level's steps, estimate and status."""
    from world.region_maps import RegionError, list_regions

    try:
        return JsonResponse(list_regions(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, RegionError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_region_map(_world_id: str, world_dir: str, _query: Query,
                   params: Mapping[str, str]) -> JsonResponse:
    """One region map's record (``regions/<id>``)."""
    from world.continents import ContinentsUnavailable
    from world.region_maps import RegionError, region_record

    try:
        return JsonResponse(region_record(world_dir, str(params.get("path") or "")))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except (FileNotFoundError, KeyError) as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, RegionError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_chronicle_connections(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    from world.chronicle_connections import event_connections
    try:
        return JsonResponse(event_connections(world_dir, query_value(query, 'event', ''),
                                              query_value(query, 'branch', 'canon')))
    except (FileNotFoundError, KeyError) as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


@document_snapshot_read
def get_historical_map(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    from world.historical_maps import load_historical_map

    try:
        # The Chronicle panel reads a never-started history as the one its
        # lore drafts (world/historical_maps.py load_historical_map).
        from world.home_fate import observed_home
        return JsonResponse({**load_historical_map(world_dir, draft=True),
                             **observed_home(_world_id, world_dir)})
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_living_history(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    """The Run History panel: the last run, its health, staleness and the pins."""
    from world.living_history import history_status
    try:
        return JsonResponse(history_status(world_dir))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_history_calendar(_world_id: str, world_dir: str, _query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """How the history's years are written in the world's calendar (FK-12)."""
    from world.calendar_eras import read
    try:
        return JsonResponse(read(world_dir))
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_trade_preview(_world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    from world.trade_preview import load
    from world.trade_features import feature_operations, story_pins
    result = load(world_dir)
    if result:
        result["review"] = [{"kind": op.get("trade_role") or op["feature_type"],
                             "name": op.get("feature_name"), "points": op.get("points", []), "action": op["action"]}
                            for op in feature_operations(result)]
        result["review"] += [{"kind": "great_work", "name": pin["name"], "points": [[pin["lon"], pin["lat"]]],
                              "action": "add"} for pin in story_pins(result)]
        for field in ("labels", "checkpoints", "events", "history_towns", "roads", "realms"):
            result.pop(field, None)
    return JsonResponse({"preview": result})



def get_living_history_eras(_world_id: str, world_dir: str, _query: Query,
                            _params: Mapping[str, str]) -> JsonResponse:
    """Parcel outlines and ownership by year, for redrawing any year in the browser."""
    from world.living_history import history_eras
    try:
        return JsonResponse(history_eras(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({**error_body(exc), "reason": "no_history_run"}, 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_living_history_why(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """Why is this border here? The events behind it, back to the ground."""
    from world.living_history import why_border
    try:
        lon = _finite_query(query, "lon", "0")
        lat = _finite_query(query, "lat", "0")
        year = _integer_query(query, "year", "0")
        return JsonResponse(why_border(world_dir, lon, lat, year))
    except FileNotFoundError as exc:
        return JsonResponse({**error_body(exc), "reason": "no_history_run"}, 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_cell(_world_id: str, world_dir: str, query: Query,
             _params: Mapping[str, str]) -> JsonResponse:
    import time

    from world.cell_data import WorldChangedError
    from world.cell_inspector import inspect_world_cell
    from world.ui_text import sidecars

    try:
        latitude = float(query_value(query, "lat", ""))
        longitude = float(query_value(query, "lon", ""))
        # How far the pointer reaches, from a click that picks features.
        raw_pick = query_value(query, "pick_km", "") or ""
        pick_km = float(raw_pick) if raw_pick else None
        # A read hashes the whole archive twice, which on a slow disk takes
        # longer than the old 25-150 ms pauses, so the retries are bounded by
        # time rather than by count: keep starting fresh reads, with growing
        # pauses, for up to three seconds while a completed edit settles.
        deadline = time.monotonic() + 3.0
        delay, paused = 0.05, 0.0
        while True:
            try:
                cell = inspect_world_cell(world_dir, latitude, longitude,
                                          pick_km=pick_km)
                break
            except WorldChangedError:
                if (paused + delay > 3.0
                        or time.monotonic() + delay > deadline):
                    raise
                time.sleep(delay)
                paused += delay
                delay = min(delay * 2, 0.5)
        if query_value(query, "layer") == "species_ranges":
            from world.species_ranges import envelope_reading

            reading = envelope_reading(
                world_dir, latitude, longitude, query_value(query, "species", "") or None,
                query_value(query, "compare_species", "none"), query_value(query, "variant", "suitability"),
                translate=False)
            cell["species"] = reading["species"]
        # Its names, details and sentences carry their messages, so the
        # inspector and the Sculptor say them in the reader's language.
        return JsonResponse(sidecars(cell))
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)


def get_meaning(_world_id: str, world_dir: str, _query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """The World panel's "What this world means" findings.

    Its own route rather than part of the world payload: the payload is
    read on every open and must stay a JSON read, while the findings
    decompress a dozen saved fields (about 100 ms, then cached until the
    archive changes). The panel asks for them after it has drawn.
    """
    from world.ui_text import sidecars
    from world.world_meaning import world_meaning

    try:
        # Its sentences carry their messages, so the card says them in the
        # reader's language (world/ui_text.py).
        return JsonResponse(sidecars(world_meaning(world_dir)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


@document_snapshot_read
def get_world_facts(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """The World facts panel: records and statistics in tables.

    Peaks with their prominence, ranges, rivers, basins and lakes, biome and
    climate shares, climate records, and each realm's and province's ground,
    residents, markets and trade -- read from the saved world, about a second
    on a 1440 x 720 world, then cached until any file it reads changes.
    """
    from world.ui_text import sidecars
    from world.world_facts import world_facts

    try:
        # Headings, labels, notes and the words in its rows carry their
        # messages, so the panel says them in the reader's language
        # (world/ui_text.py).
        return JsonResponse(sidecars(world_facts(world_dir)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_edits(world_id: str, world_dir: str, _query: Query,
              _params: Mapping[str, str]) -> JsonResponse:
    from world.edit_schema import SCHEMA_VERSION, flatten_operations
    from world.manifest import UnreadableProjectFile
    # The file alone, not the rebuild engine's module (world/saved_overrides.py).
    from world.saved_overrides import get_world_overrides, unbuilt_story_pins

    manifest = load_manifest(world_dir) or {}
    try:
        overrides = get_world_overrides(world_dir)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    return JsonResponse({
        "schema_version": SCHEMA_VERSION,
        "world_id": world_id,
        "active_revision": manifest.get("active_revision"),
        "operations": flatten_operations(overrides),
        "overrides": overrides,
        # Saved since the last rebuild, and not in the world's maps yet.
        "unbuilt_story_pins": unbuilt_story_pins(world_dir),
    })


def get_river_lines(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """What the last build made of each river line (world/river_lines.py)."""
    from world.river_lines import outcomes

    try:
        return JsonResponse(outcomes(world_dir))
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_river_source_field(_world_id: str, world_dir: str, _query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """Compact elevation/hydrology grid snapshot for live JS river-source tracing (RV3)."""
    from world.river_sources import source_field_snapshot

    try:
        return JsonResponse(source_field_snapshot(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_river_services_navigable(_world_id: str, world_dir: str, _query: Query,
                                 _params: Mapping[str, str]) -> JsonResponse:
    """Only navigable river reaches and eligible settlement landings for river services."""
    from world.river_service import navigable_reaches_geojson

    try:
        return JsonResponse(navigable_reaches_geojson(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_waterworks(_world_id: str, world_dir: str, _query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """What the last build made of each canal and dam the author drew: the
    sea lanes through a canal and what it saved, a dam's reservoir, the
    places under its water and the river's monthly flow below it
    (world/canals.py, world/dams.py)."""
    from world.dams import waterworks

    try:
        return JsonResponse(waterworks(world_dir))
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_maps(world_id: str, world_dir: str, query: Query,
             _params: Mapping[str, str]) -> JsonResponse:
    from world.kept_answers import map_catalog

    try:
        # Kept by the saved files it is drawn from (world/kept_answers.py):
        # the World map waits for it before its first picture.
        part = (query.get("part") or [""])[0]
        if part == "frame":
            from world.data_sheets import FILES, ensure
            from world.map_frame import plate_frame
            name = (query.get("file") or [""])[0]
            if name not in FILES:
                return JsonResponse(error_body(Text("Invalid path")), 400)
            ensure(world_dir, name)
            return JsonResponse({"geo_frame": plate_frame(world_dir, name)})
        if part == "warm":
            from world.jobs import MEMORY_GATE, REGISTRY
            from world.kept_answers import held
            from world import divisions, political_maps, provinces
            if MEMORY_GATE.occupant() is not None or REGISTRY.active_snapshot() or held(world_dir, "maps", parts=world_id):
                return JsonResponse({})
            # A cold legacy catalogue can publish divisions and redraw the Compendium
            # under the global document lock. Leave that work to an explicit world open.
            if political_maps.publication_pending(world_dir):
                return JsonResponse({})
            if os.path.isfile(os.path.join(world_dir, "world_data.npz")) and (
                    not all(os.path.isfile(os.path.join(world_dir, name)) for name in (provinces.RASTER, divisions.RASTER))
                    or provinces.read(world_dir) is None or divisions.read(world_dir) is None):
                return JsonResponse({})
            map_catalog(world_id, world_dir)
            return JsonResponse({})
        return JsonResponse(map_catalog(world_id, world_dir, opening=part == "opening"))
    except (EOFError, OSError, KeyError, TypeError, ValueError,
            zipfile.BadZipFile) as exc:
        return JsonResponse({
            **error_body(Text("The generated map catalogue is temporarily unavailable.")),
            "detail": str(exc),
            "world_id": world_id,
        }, 503)


def get_lore_overrides(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    from world.lore_override import get_lore_overrides, lore_overrides_revision
    from world.manifest import UnreadableProjectFile

    # The revision travels with the copy: every save of it must name it. It
    # is read first, so a save landing in between makes it older than the
    # copy (the next save is answered 409 and merged), never newer.
    try:
        revision = lore_overrides_revision(world_dir)
        return JsonResponse({"overrides": get_lore_overrides(world_dir),
                             "revision": revision})
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)


def get_lore_entry_history(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """Earlier versions of what the author wrote for one entry
    (world/lore_entry_history.py), for the Describe sheet's History."""
    from world.lore_entry_history import entry_history

    bucket = str((query.get("bucket") or [""])[0])
    entry_id = str((query.get("id") or [""])[0])
    try:
        return JsonResponse(entry_history(world_dir, bucket, entry_id))
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)


def get_names(_world_id: str, world_dir: str, _query: Query,
              _params: Mapping[str, str]) -> JsonResponse:
    from world.naming import load_name_choices, names_revision

    return JsonResponse({
        "registry": read_json(
            os.path.join(world_dir, "name_registry.json"), {}),
        "choices": load_name_choices(world_dir),
        "revision": names_revision(world_dir),
    })


def get_lexicon(_world_id: str, world_dir: str, _query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """Each tongue this world speaks: its roots, their meanings, the names
    built on them, and which families the world may name in."""
    from world.lexicon import lexicon_view

    try:
        return JsonResponse(lexicon_view(world_dir))
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_names_by_meaning(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """Names for one place that mean what the author asks, in its tongue."""
    from world.name_by_meaning import generated_suggestions, suggest

    try:
        preferences = {"style": query_value(query, "style", "balanced"), "starts": query_value(query, "starts", "")}
        if query_value(query, "draft", "") == "1":
            preferences["draft"] = {"name": query_value(query, "name", "your draft"),
                "kind": query_value(query, "kind", "city"), "language": query_value(query, "language", "")}
        else:
            preferences["tongue"] = query_value(query, "language", "")
        if query_value(query, "mode", "") == "generated":
            return JsonResponse(generated_suggestions(world_dir, query_value(query, "entity", ""),
                seed=query_value(query, "seed", "0"), **preferences))
        return JsonResponse(suggest(world_dir, query_value(query, "entity", ""),
                                    query_value(query, "meaning", ""), **preferences))
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)


def get_travel_places(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    if query_value(query, "scope", "") == "region":
        # A region world's own places (world/region_travel.py).
        try:
            from world.region_travel import catalog
            return JsonResponse(catalog(world_dir))
        except FileNotFoundError as exc:
            return JsonResponse(error_body(exc), 404)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 400)
    try:
        from world.travel_inputs import travel_places
        # ``include``: settlement ids to list even outside the busiest towns,
        # so the Manuscript's "Show the route" can open any journey.
        include = [part.strip() for part in query_value(query, "include", "").split(",") if part.strip()][:8]
        options = {"include": include} if include else {}
        if query_value(query, "year", ""):
            options.update(year=query_value(query, "year"), history_branch=query_value(query, "history_branch", "canon"))
            return JsonResponse(travel_places(world_dir, **options))
        from world.manifest import shared_reads
        # The places and the saved routes both read the world summary; both
        # only read it (rows are copied before anything is added to them).
        # A dated list goes through the historical cache, which keeps what
        # it reads, so it parses its own.
        with shared_reads():
            return JsonResponse(travel_places(world_dir, **options))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_rules(_world_id: str, world_dir: str, _query: Query,
              _params: Mapping[str, str]) -> JsonResponse:
    """The world's rules, Earth's, and its own biomes with the ground each
    took (world/custom_biomes.py)."""
    from world.custom_biomes import rules_reading

    try:
        return JsonResponse(rules_reading(world_dir))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_classification(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    from world.planet_classes import classify_planet

    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not saved:
        return JsonResponse(
            error_body(Text("This world saved no configuration to classify")), 404)
    return JsonResponse(classify_planet(saved))


def get_erosion_overlay(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    from world import erosion_lab as erosion_lab_mod
    from world.presentation import project_image, turn_source, normalise_projection

    key = query_value(query, "key", "incision") or "incision"
    settings = {}
    for control in erosion_lab_mod.CONTROLS:
        raw = query_value(query, control["id"])
        if raw is not None:
            settings[control["id"]] = raw
    try:
        projection = normalise_projection(query_value(query, "projection", "equirectangular"))
        centre = _finite_query(query, "centre", "0")
        divisor = int(query_value(
            query, "divisor", str(erosion_lab_mod.DEFAULT_DIVISOR)))
        overlay = erosion_lab_mod.overlay_field(
            world_dir, key, settings, divisor=divisor)
        image = project_image(turn_source(erosion_lab_mod.overlay_image(overlay), centre), projection)
        output = io.BytesIO()
        image.save(output, format="PNG")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    # Concurrent settings/projections must never overwrite the same disk file
    # between drawing the overlay and the HTTP server sending its bytes.
    return BinaryResponse(output.getvalue(), content_type="image/png")


def _cataclysm_event(query: Query) -> dict:
    """The Cataclysm Lab event a query names (world/cataclysm.py clean_event
    checks it)."""
    from world.cataclysm import CONTROLS

    event = {"kind": query_value(query, "kind", "") or ""}
    names = {"lat", "lon", "season", "collapse", "impactor", "style", "magma", "volcano", "ash_toward"}
    for controls in CONTROLS.values():
        names.update(controls)
    for name in sorted(names):
        raw = query_value(query, name)
        if raw is not None:
            event[name] = raw
    if "collapse" in event:
        event["collapse"] = event["collapse"] not in ("0", "false", "no")
    return event


def get_cataclysm(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """A cataclysm played over the saved world: its numbers, its frames'
    times and the places it reaches (world/cataclysm.py). Nothing is written."""
    from world.cataclysm import reading
    try:
        subject = query_value(query, "subject", "") or ""
        return JsonResponse(reading(world_dir, _cataclysm_event(query), subject=subject))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_cataclysm_frame(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """One frame of a played cataclysm as a PNG in the map's projection,
    drawn in memory."""
    from world.cataclysm import frame_image
    from world.presentation import normalise_projection, project_image, turn_source
    try:
        projection = normalise_projection(query_value(query, "projection", "equirectangular"))
        centre = _finite_query(query, "centre_lon", "0")
        index = _integer_query(query, "frame", "0")
        layer = query_value(query, "layer", "event") or "event"
        subject = query_value(query, "subject", "") or ""
        ash = query_value(query, "ash", "1") not in ("0", "false", "no")
        image = frame_image(world_dir, _cataclysm_event(query), index, layer, subject=subject, ash=ash)
        image = project_image(turn_source(image, centre), projection)
        output = io.BytesIO()
        image.save(output, format="PNG")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return BinaryResponse(output.getvalue(), content_type="image/png")


def get_cataclysm_scene(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """An eruption's scene sheet (world/cataclysm.py scene_image): the fine
    square about the vent, frame by frame, as one PNG the panel animates."""
    from world.cataclysm import scene_image
    try:
        subject = query_value(query, "subject", "") or ""
        image = scene_image(world_dir, _cataclysm_event(query), subject=subject)
        output = io.BytesIO()
        image.save(output, format="PNG")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return BinaryResponse(output.getvalue(), content_type="image/png")


def _coast_lab_view(query: Query) -> dict:
    """The Coast Lab view a query asks for: saved or tried, at a sea level."""
    from world import coast_lab as coast_lab_mod

    settings = {}
    for control_id in coast_lab_mod.CONTROL_IDS:
        raw = query_value(query, control_id)
        if raw is not None:
            settings[control_id] = raw
    return {"mode": query_value(query, "mode", "saved") or "saved",
            "sea_level": query_value(query, "sea_level", "0"),
            "settings": settings, "divisor": query_value(query, "divisor")}


def get_erosion_settings(_world_id: str, world_dir: str, _query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """This world's own erosion settings, where the Erosion Lab's sliders
    start (world/erosion_lab.py world_settings)."""
    from world.erosion_lab import world_settings
    try:
        return JsonResponse({"settings": world_settings(world_dir)})
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_coast_lab(_world_id: str, world_dir: str, _query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """What the sea did to this world's coasts, from what it saved."""
    from world.coast_lab import summary
    try:
        return JsonResponse(summary(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_coast_lab_image(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """The Coast Lab's depth view of a window of the world, as a PNG. Drawn
    in memory: nothing is written beside the world."""
    from world.coast_lab import depth_image
    try:
        view = _coast_lab_view(query)
        # A disc world's window is a square of its plane, in km from the hub.
        window = {key: query_value(query, key) for key in ("west", "south", "span_lon", "span_lat",
                                                           "x_km", "y_km", "span_km")
                  if query_value(query, key) is not None}
        image = depth_image(world_dir, overlay=query_value(query, "overlay", "none") or "none",
                            window=window, width=query_value(query, "width", "720"), **view)
        output = io.BytesIO()
        image.save(output, format="PNG")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return BinaryResponse(output.getvalue(), content_type="image/png")


def get_coast_lab_section(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    """The ground across the shore nearest a point, before and after."""
    from world.coast_lab import cross_section
    try:
        return JsonResponse(cross_section(
            world_dir, query_value(query, "lat"), query_value(query, "lon"),
            **_coast_lab_view(query)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except LookupError as exc:
        return JsonResponse({**error_body(exc), "reason": "no_coast"}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_tectonic_audit(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.tectonic_director import audit
        return JsonResponse(audit(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_nations(_world_id: str, world_dir: str, _query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """Every nation of the world, for the Nations panel (world/nations.py),
    with what a rebuild of the peoples costs it."""
    from world.lore_override import lore_overrides_revision
    from world.nations import nation_rows
    from world.stage_checkpoint import peoples_price
    try:
        # Read before the colours, so it is never newer than them: a colour
        # save names it (lore_overrides.json holds the colours).
        revision = lore_overrides_revision(world_dir)
        listing = nation_rows(world_dir)
        listing["lore_revision"] = revision
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 422)
    try:
        listing["price"] = peoples_price(world_dir)
    except Exception as exc:  # noqa: BLE001 -- a price is never worth an error page
        listing["price"] = {"starts_at": "tectonics", "seconds": None,
                            "reason": f"the world could not be read ({type(exc).__name__})"}
    if any(row.get("tongue_pending") for row in listing.get("nations") or []):
        # Only a language waits: what drawing the names again costs.
        from world.stage_checkpoint import names_price
        try:
            listing["names_price"] = names_price(world_dir)
        except Exception as exc:  # noqa: BLE001 -- a price is never worth an error page
            listing["names_price"] = {"starts_at": "tectonics", "seconds": None,
                                      "reason": f"the world could not be read ({type(exc).__name__})"}
    return JsonResponse(listing)


def get_nations_field(_world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    """The realm grid, packed, for the Nations panel's tint and painting."""
    from world.nations import FIELD_CONTENT_TYPE, field_payload
    try:
        return BinaryResponse(field_payload(world_dir), FIELD_CONTENT_TYPE,
                              body_etag=True,
                              cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse({"error": error_text(exc)}, 422)


def _own_regions_map(query: Query) -> str | None:
    """The finer map the Regions panel is open on (``?map=continent:3`` or
    ``region:<id>:<level>``, world/own_region_maps.py), or None on the World map."""
    value = (query or {}).get("map")
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    return str(value) if value else None


def get_own_regions(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """The Regions panel's list: the author's own regions and the natural
    ones with what was done to each (world/own_regions.py), measured on a
    continent's, region's or disc's own map with ``?map=``."""
    from world.own_regions import listing_for
    try:
        return JsonResponse(sidecars(listing_for(world_dir, _own_regions_map(query))))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 422)


def get_own_regions_field(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> RouteResponse:
    """The natural regions as edited, the land and each own region's cells,
    packed for the Regions panel's map tint (on a finer map's own cells with
    ``?map=``)."""
    from world.own_regions import FIELD_CONTENT_TYPE, field_payload
    try:
        return BinaryResponse(field_payload(world_dir, _own_regions_map(query)), FIELD_CONTENT_TYPE,
                              body_etag=True,
                              cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 422)


def get_nation_brief(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    from world.names import family_catalog, installed_tongues
    from world.nation_brief import IDENTITIES, load_roster, roster_revision
    from world.tongues import specs_from_world_dir

    report = read_json(
        os.path.join(world_dir, "nation_brief_report.json"), None)
    with installed_tongues(specs_from_world_dir(world_dir)):
        families = family_catalog()
    # Read before the roster, so it is never newer than the copy it names.
    revision = roster_revision(world_dir)
    return JsonResponse({
        "brief": load_roster(world_dir),
        "revision": revision,
        "report": report,
        # Each identity's label and need, said from the messages beside them.
        "identities": sidecars([
            {"id": key, **{
                item: value for item, value in spec.items()
                if item in ("label", "needs")
            }}
            for key, spec in IDENTITIES.items()
        ]),
        "language_families": families,
    })


def get_settlement_catalog(
        _world_id: str, world_dir: str, query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    from world.settlement_context import catalog
    try:
        # region: a region map the studio was opened from; its own places.
        return JsonResponse(catalog(world_dir, query=query_value(query, 'q', ''), tier=query_value(query, 'tier', ''), offset=_integer_query(query,'offset','0'),limit=_integer_query(query,'limit','50'),
                                    region=query_value(query, 'region', '') or None))
    except (ValueError, OSError, KeyError) as error:
        return JsonResponse({'error':str(error)},400)


def get_divisions(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """How deep the world is divided, and one province's or division's
    parts with their names (world/divisions.py), for the lore editor."""
    from world.divisions import describe
    try:
        return JsonResponse(describe(world_dir, query_value(query, "parent", "")))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(Text("The divisions could not be read: {error}", error=str(exc))), 400)


def get_settlement_context(
        world_id: str, world_dir: str, query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    from world.settlement_context import settlement_context
    try:
        # region: a refined child map the town was opened from (a county
        # lens); its ground stands in for the world's cell.
        from world.manifest import shared_reads
        # Its readers only read the saved files (see get_city_site).
        with shared_reads():
            return JsonResponse(settlement_context(world_dir,world_id,query_value(query,'settlement',''),query_value(query,'season','annual'),region=query_value(query,'region','') or None))
    except FileNotFoundError as error:
        return JsonResponse({'error':str(error)},404)
    except (ValueError, OSError, KeyError) as error:
        return JsonResponse({'error':str(error)},400)


def _query_list(query: Query, key: str) -> list[str]:
    """A repeatable, comma-separated query parameter as a list of words."""
    words: list[str] = []
    for value in query.get(key, ()) or ():
        words.extend(part.strip() for part in str(value).split(",") if part.strip())
    return words


def get_deposits(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """Named, pinpointed mineral and gem deposits placed from the world's
    own geology, filtered by ``mineral``/``group`` (repeatable or comma
    separated), ``status`` (worked/undiscovered/known) and ``q``; with ``lat`` and
    ``lon`` the ones within ``radius_km`` of that point, nearest first, and the
    ``ground`` there (land, shelf or ocean) by the rule a deposit added there
    is held to."""
    from world import deposit_edits, deposits

    try:
        lat = query_value(query, "lat", "")
        lon = query_value(query, "lon", "")
        if lat or lon:
            latitude, longitude = float(lat), float(lon)
            reach = query_value(query, "radius_km", "")
            radius = float(reach) if reach else None
            if not (math.isfinite(latitude) and math.isfinite(longitude)
                    and -90.0 <= latitude <= 90.0
                    and (radius is None or 0.0 < radius <= 5000.0)):
                raise ValueError("lat, lon and radius_km must be finite map coordinates")
            return JsonResponse({
                "schema_version": deposits.SCHEMA_VERSION,
                "deposits": deposits.deposits_near(
                    world_dir, latitude, longitude, radius_km=radius, limit=12),
                "ground": deposit_edits.ground_at(world_dir, latitude, longitude),
            })
        return JsonResponse(deposits.route_payload(
            world_dir,
            minerals=_query_list(query, "mineral"),
            groups=_query_list(query, "group"),
            status=query_value(query, "status", "") or None,
            query=query_value(query, "q", "") or None,
        ))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except UnreadableProjectFile as exc:
        # The author's deposit edits cannot be read: refused, never shown
        # as if there were none.
        from studio_routes.world_read_common import unreadable_project_file
        return unreadable_project_file(exc)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_geosites(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """Volcanoes, caves and coastal landforms read from the world's saved
    fields, filtered by ``family`` and ``kind`` (repeatable or comma
    separated) and ``status``; with ``lat`` and ``lon`` the ones within
    ``radius_km`` of that point, nearest first."""
    from world import geosites

    try:
        lat = query_value(query, "lat", "")
        lon = query_value(query, "lon", "")
        if lat or lon:
            latitude, longitude = float(lat), float(lon)
            reach = query_value(query, "radius_km", "")
            radius = float(reach) if reach else None
            if not (math.isfinite(latitude) and math.isfinite(longitude)
                    and -90.0 <= latitude <= 90.0
                    and (radius is None or 0.0 < radius <= 5000.0)):
                raise ValueError("lat, lon and radius_km must be finite map coordinates")
            return JsonResponse({
                "schema_version": geosite_specs.SCHEMA_VERSION,
                "sites": geosites.near(world_dir, latitude, longitude,
                                       radius_km=radius, limit=8),
            })
        return JsonResponse(geosites.route_payload(
            world_dir,
            families=_query_list(query, "family"),
            kinds=_query_list(query, "kind"),
            status=query_value(query, "status", "") or None,
        ))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_geology(world_id: str, world_dir: str, query: Query,
                params: Mapping[str, str]) -> JsonResponse:
    from world.lithology import catalogue
    try:
        return JsonResponse(catalogue(world_dir))
    except FileNotFoundError:
        return JsonResponse(error_body(Text("This world has no saved geology grid.")), 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 422)
