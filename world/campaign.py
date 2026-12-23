"""Durable campaign profiles and spoiler-safe player presentation state.

Campaigns are author data, not simulation output. They point at stable world
features, saved routes and regional coordinates so regenerating cartography
does not erase what a table has discovered.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import time
from typing import Any, Dict, Mapping, Sequence

from . import annotations as anno
from . import campaign_battles
from . import campaign_board
from . import campaign_fog
from . import campaign_war
from . import discovery
from .manifest import atomic_write_json, load_json, read_json, read_shared_json
from .ui_text import Text, messages


CAMPAIGN_FILE = "campaigns.json"
SCHEMA_VERSION = 1
DEFAULT_MAP_VIEWS = ["relief"]
DEFAULT_LORE_CATEGORIES = []
#: Geometry each campaign annotation contributes to the shared vocabulary.
TRACK_KIND = anno.LINE
REGION_KIND = anno.CIRCLE

#: Safety rails, not policy. Both lists were previously unbounded, which is
#: the one place a client loop could grow campaigns.json without limit. The
#: ceilings sit far above any hand-authored campaign.
MAX_TRACKS = 400
# Travel/Weather Route can return 600 points. Keep the full solved path.
MAX_TRACK_POINTS = 600
MAX_REGIONS = 400
#: The table (F-1): what a game master tracks between and during sessions.
MAX_SESSIONS = 300
#: A session's prepared secrets and clues (the Lazy GM's "ten secrets").
MAX_SECRETS = 20
MAX_TOKENS = 120
MAX_SUPPLY_DAYS = 10000
#: Days of rations or water at or under which a token is running low.
LOW_SUPPLY_DAYS = 3
#: How far a token may stand from a town to restock at its inns and markets.
RESTOCK_KM = 25.0
#: Days of rations and water one restock buys, unless the game master says.
RESTOCK_DAYS = 7
MAX_TRAIL = 300
MAX_QUESTS = 300
MAX_OPERATIONS = 300
MAX_TERRITORY = 400
MAX_DAY = 1_000_000
# Advances of the clock kept to undo, newest last (action undo_advance).
MAX_ADVANCES = 20
#: Notes players pin on the shared campaign map, and the record of what
#: players did from their own devices (world/campaign_invite.py).
MAX_PLAYER_NOTES = 120
MAX_PLAYER_LOG = 300
PLAYER_LOG_KINDS = ("roll", "move", "note", "journey", "accepted", "declined", "removed")
TOKEN_KINDS = ("party", "army", "fleet", "unit", "marker")
#: How a token travels (world/travel_settings.py MODES), for the time a move
#: on the table takes; "" is a marker that does not travel. The modes that
#: need a railway, a ring or the Underworld are left to the Travel tab.
TOKEN_PACES = ("foot", "horse", "caravan", "wagon", "march", "courier", "ship",
               "riverboat", "griffon", "dragon", "airship")
DEFAULT_PACE = {"party": "foot", "army": "march", "fleet": "ship", "unit": "foot", "marker": ""}
QUEST_STATUSES = ("open", "done", "failed")
OPERATION_KINDS = ("advance", "retreat", "raid", "supply")

_text = anno.text
_identifier = anno.identifier


def _new_campaign(name: str = "First campaign") -> Dict[str, Any]:
    now = int(time.time())
    return {
        "id": _identifier("campaign"),
        "name": _text(name, 80) or "First campaign",
        "player_title": "The known world",
        "player_summary": "What the party has learned so far.",
        "base_map_view": "relief",
        "visible_map_views": list(DEFAULT_MAP_VIEWS),
        "visible_lore_categories": list(DEFAULT_LORE_CATEGORIES),
        "revealed_feature_ids": [],
        "tracks": [],
        "regions": [],
        "snapshots": [],
        "clock": {"day": 0, "start_day_of_year": 0.0, "weather_shown": False},
        # Each clock advance, so Undo can take back its days, the rations
        # they used and the world clocks they moved (_normalise_advance).
        "advances": [],
        # The culture's calendar the clock is read in (world/calendar_designer.py);
        # empty for the world's own count of days.
        "calendar": "",
        "sessions": [],
        "tokens": [],
        "quests": [],
        "operations": [],
        "fog": campaign_fog.empty(),
        "territory": [],
        # The game master's plans for sessions and arcs (world/campaign_board.py).
        "board": campaign_board.empty(),
        # Battles fought with the simulator and kept (world/campaign_battles.py).
        "battles": [],
        # Wars told on the map by the war animator (world/campaign_war.py).
        "wars": [],
        # The living world's news the game master has told the players
        # (world/living_world.py); everything else it reads is never saved.
        "living": {"revealed": []},
        # Notes the players pinned from their own devices, shown to every
        # player, and what players did there, for the session recap.
        "player_notes": [],
        "player_log": [],
        "created_at": now,
        "updated_at": now,
    }


def _normalise_campaign(value: Mapping[str, Any]) -> Dict[str, Any]:
    campaign = _new_campaign(value.get("name") or "Campaign")
    campaign["id"] = _text(value.get("id"), 80) or campaign["id"]
    for key, limit in (("name", 80), ("player_title", 120),
                       ("player_summary", 1200)):
        campaign[key] = _text(value.get(key), limit) or campaign[key]
    campaign["visible_map_views"] = anno.unique_strings(
        value["visible_map_views"]
        if "visible_map_views" in value else DEFAULT_MAP_VIEWS)
    campaign["visible_lore_categories"] = anno.unique_strings(
        value["visible_lore_categories"]
        if "visible_lore_categories" in value else DEFAULT_LORE_CATEGORIES)
    campaign["revealed_feature_ids"] = anno.unique_strings(
        value.get("revealed_feature_ids") or [])
    base = _text(value.get("base_map_view"), 120)
    campaign["base_map_view"] = (
        base if base in campaign["visible_map_views"]
        else campaign["visible_map_views"][0] if campaign["visible_map_views"]
        else "relief")
    campaign["tracks"] = anno.normalise_children(
        value.get("tracks"), _normalise_track, MAX_TRACKS)
    campaign["regions"] = anno.normalise_children(
        value.get("regions"), _normalise_region, MAX_REGIONS)
    # Campaigns saved before discovery snapshots existed simply have none.
    campaign["snapshots"], _dropped = discovery.prune(
        anno.normalise_children(value.get("snapshots"), discovery.normalise,
                                discovery.MAX_SNAPSHOTS + 1))
    campaign["clock"] = _normalise_clock(value.get("clock"))
    campaign["advances"] = [row for row in (_normalise_advance(row) for row in (value.get("advances") or [])[-MAX_ADVANCES:]
                                            if isinstance(row, Mapping)) if row]
    campaign["calendar"] = _text(value.get("calendar"), 80)
    campaign["sessions"] = anno.normalise_children(
        value.get("sessions"), _normalise_session, MAX_SESSIONS)
    campaign["tokens"] = anno.normalise_children(
        value.get("tokens"), _normalise_token, MAX_TOKENS)
    campaign["quests"] = anno.normalise_children(
        value.get("quests"), _normalise_quest, MAX_QUESTS)
    campaign["operations"] = anno.normalise_children(
        value.get("operations"), _normalise_operation, MAX_OPERATIONS)
    start = value.get("starting_place")
    if isinstance(start, Mapping) and start.get("category") in ("capitals", "ports", "settlements"):
        place_id, name = _text(start.get("id"), 80), _text(start.get("name"), 120)
        if place_id and name:
            try:
                campaign["starting_place"] = {
                    "id": place_id, "name": name, "category": start["category"],
                    "lat": anno.latitude(start.get("lat")), "lon": anno.longitude(start.get("lon")),
                }
            except ValueError:
                pass
    campaign["fog"] = campaign_fog.clean(value.get("fog"))
    campaign["territory"] = anno.normalise_children(
        value.get("territory"), _normalise_territory, MAX_TERRITORY)
    campaign["board"] = campaign_board.clean(value.get("board"))
    campaign["battles"] = campaign_battles.clean(value.get("battles"))
    # The war animator's wars (world/campaign_war.py).
    campaign["wars"] = campaign_war.clean(value.get("wars"))
    from .living_world import clean_living
    campaign["living"] = clean_living(value.get("living"))
    campaign["player_notes"] = anno.normalise_children(
        value.get("player_notes"), _normalise_player_note, MAX_PLAYER_NOTES)
    campaign["player_log"] = anno.normalise_children(
        value.get("player_log"), _normalise_player_log, MAX_PLAYER_LOG)
    # A region world's campaign table (world/region_table.py), once opened.
    table = _normalise_region_table(value.get("region_table"))
    if table:
        campaign["region_table"] = table
    campaign["created_at"] = int(value.get("created_at") or campaign["created_at"])
    campaign["updated_at"] = int(value.get("updated_at") or campaign["updated_at"])
    return campaign


WEATHER_VERDICTS = ("fair", "unsettled", "dangerous")
WEATHER_TIMELINE_LIMIT = 500  # 400 baseline days / 0.82 worst headwind, plus arrival
WEATHER_ENCOUNTER_LIMIT = 60
WEATHER_TIDE_LIMIT = 4
WEATHER_FLAG_LIMIT = 8


def _number(value: Any, low: float, high: float, default: float = 0.0) -> float:
    """A bounded number for a weather record; anything odd becomes the default."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return round(min(high, max(low, number)), 2)


def _texts(values: Any, limit: int, each: int) -> list[str]:
    if not isinstance(values, (list, tuple)):
        return []
    out = [_text(item, each) for item in values[:limit]]
    return [item for item in out if item]


def _weather_evidence(value: Mapping[str, Any]) -> Dict[str, Any]:
    """Keep optional scenario context without inventing it for older plans.

    A local climate revision records which read produced the plan; it is not a
    portable content proof or a promise that the world is still unchanged.
    """
    from .weather_events import normalise_option
    from .weather_year import normalise_steps
    result = {}
    revision = value.get('climate_revision')
    if isinstance(revision, str) and len(revision) == 64 and all(c in '0123456789abcdef' for c in revision):
        result['climate_revision'] = revision
    version = value.get('reading_version')
    if type(version) is int and 1 <= version <= 1000:
        result['reading_version'] = version
    radius = value.get('radius_km')
    if type(radius) in (int, float) and 800 <= radius <= 40000:
        result['radius_km'] = radius
    if type(value.get('steps')) is int:
        try:
            result['steps'] = normalise_steps(value['steps'])
        except (TypeError, ValueError):
            pass
    options = value.get('options')
    if isinstance(options, Mapping) and all(type(options.get(key)) in (int, float)
                                           for key in ('frequency', 'intensity', 'variability')):
        try:
            result['options'] = {key: normalise_option(key, options[key])
                                 for key in ('frequency', 'intensity', 'variability')}
        except (TypeError, ValueError):
            pass
    return result


def _finite_readings(value, bounds):
    """Keep supplied measurements exactly; absent or invalid is not zero."""
    return {key: value[key] for key, (low, high) in bounds.items()
            if type(value.get(key)) in (int, float)
            and low <= value[key] <= high and math.isfinite(value[key])}


def _ground_evidence(value):
    from .ground_forcing import normalise_ground_status
    result = _finite_readings(value, {
        'ground_reading_version': (1, 1000), 'ground_days': (0, WEATHER_TIMELINE_LIMIT),
        'scorching_ground_days': (0, WEATHER_TIMELINE_LIMIT),
        'hottest_ground_c': (-273.15, 10000)})
    status = normalise_ground_status(value.get('ground_status'))
    if status is not None:
        result['ground_status'] = status
    for key in ('ground_reading_version', 'ground_days', 'scorching_ground_days'):
        if key in result and type(result[key]) is not int:
            del result[key]
    for key in ('hottest_ground', 'underfoot'):
        if isinstance(value.get(key), str):
            result[key] = _text(value[key], 120)
    if value.get('ground_light') == 'fixed':
        result['ground_light'] = 'fixed'
    forcing = value.get('ground_forcing')
    if isinstance(forcing, Mapping):
        bounds = {'reading_version': (1, 1000), 'obliquity_deg': (0, 180),
                  'eccentricity': (0, .92), 'precession_deg': (-1e9, 1e9),
                  'semi_major_axis_au': (.01, 1e9)}
        kept = _finite_readings(forcing, bounds)
        annual = _finite_readings(forcing, {'annual_flux_wm2': (0, 1e12)})
        if (type(kept.get('reading_version')) is int and len(kept) == len(bounds)
                and (annual.get('annual_flux_wm2', 0) > 0
                     or forcing.get('annual_flux_wm2', 'missing') is None)):
            kept['annual_flux_wm2'] = annual.get('annual_flux_wm2')
            kept.update(flux_unit='W/m2', declination_unit='degrees')
            sources = forcing.get('sources')
            if isinstance(sources, Mapping):
                kept['sources'] = {key: _text(sources[key], 120) for key in
                    ('obliquity_deg', 'eccentricity', 'precession_deg',
                     'semi_major_axis_au', 'stellar_flux') if isinstance(sources.get(key), str)}
            atmosphere = forcing.get('atmosphere')
            if isinstance(atmosphere, Mapping):
                inputs = _finite_readings(atmosphere, {'surface_pressure_bar': (0, 20),
                    'gravity_ms2': (.5, 40), 'gas_constant_j_kg_k': (287, 287)})
                if len(inputs) == 3 and atmosphere.get('model') == 'dry-air grey column':
                    kept['atmosphere'] = {**inputs, 'model': atmosphere['model'],
                        'source': _text(atmosphere.get('source'), 120),
                        'pressure_unit': 'bar', 'gravity_unit': 'm/s2'}
            result['ground_forcing'] = kept
    return result


def _original_weather_route(value):
    # Unlike authored geometry, evidence cannot skip or truncate bad vertices:
    # that would claim the weather was read on a different route.
    from .weather_route import _clean_route
    try:
        return {'original_route': [list(point) for point in _clean_route(value)]}
    except (ValueError, TypeError, KeyError, OverflowError):
        return {}


def _normalise_weather(value: Any) -> Dict[str, Any] | None:
    """The weather a journey was planned by, kept compact enough to store.

    The Travel tab's day-by-day reading is copied here so the table can see
    what the party sailed into; it is a record of one plan, never re-read
    by the simulation.
    """
    if not isinstance(value, Mapping):
        return None
    timeline = []
    for row in (value.get("timeline") or [])[:WEATHER_TIMELINE_LIMIT]:
        if not isinstance(row, Mapping):
            continue
        timeline.append({
            "day": round(_number(row.get("day"), 0, 100000), 3),
            "date": _text(row.get("date"), 80),
            "at_sea": bool(row.get("at_sea", False)),
            "wind_ms": _number(row.get("wind_ms"), 0, 200),
            "wind_toward": _text(row.get("wind_toward"), 3),
            "temperature_c": _number(row.get("temperature_c"), -150, 150),
            "flags": _texts(row.get("flags"), WEATHER_FLAG_LIMIT, 60),
            **_finite_readings(row, {'ground_midday_c': (-273.15, 10000),
                'ground_predawn_c': (-273.15, 10000), 'ground_c': (-273.15, 10000),
                'ground_stellar_flux_wm2': (0, 1e12), 'ground_declination_deg': (-90, 90),
                'ground_pressure_bar': (0, 20),
                'ground_energy_residual_wm2': (-.1, .1), 'ground_cycle_change_c': (0, .05),
                'ground_spinup_days': (3, 60),
                'lat': (-90, 90), 'lon': (-180, 180), 'day_of_year': (0, 100000)}),
            **({'ground': _text(row['ground'], 120)} if isinstance(row.get('ground'), str) else {}),
            **({'ground_light': row['ground_light']}
               if row.get('ground_light') in ('day', 'twilight', 'night') else {}),
        })
    encounters = []
    for row in (value.get("encounters") or [])[:WEATHER_ENCOUNTER_LIMIT]:
        if not isinstance(row, Mapping):
            continue
        encounters.append({
            "name": _text(row.get("name"), 80),
            "kind": _text(row.get("kind"), 20) or "cyclone",
            "category": _text(row.get("category"), 40),
            "day": round(_number(row.get("day"), 0, 100000), 3),
            "distance_km": int(_number(row.get("distance_km"), 0, 100000)),
            **_finite_readings(row, {"gust": (0, 300)}),
        })
    tides = []
    for row in (value.get("tides") or [])[:WEATHER_TIDE_LIMIT]:
        if not isinstance(row, Mapping):
            continue
        tides.append({
            "name": _text(row.get("name"), 80),
            "state": _text(row.get("state"), 40),
            "typical_range_m": _number(row.get("typical_range_m"), 0, 100),
            "expected_range_m": _number(row.get("expected_range_m"), 0, 100),
            "days_to_next_spring_tide": _number(
                row.get("days_to_next_spring_tide"), 0, 1000),
        })
    verdict = _text(value.get("verdict"), 20).lower()
    return {
        **_weather_evidence(value),
        **_ground_evidence(value),
        **_original_weather_route(value.get('original_route')),
        "seed": int(_number(value.get("seed"), 0, 2**31 - 1)),
        "mode": _text(value.get("mode"), 20) or "ship",
        "departure_day": _number(value.get("departure_day"), 0, 100000),
        "departure_date": _text(value.get("departure_date"), 80),
        "arrival_date": _text(value.get("arrival_date"), 80),
        "adjusted_days": _number(value.get("adjusted_days"), 0, 100000),
        "wind_effect_pct": _number(value.get("wind_effect_pct"), -100, 100),
        "risk": _number(value.get("risk"), 0, 1),
        "verdict": verdict if verdict in WEATHER_VERDICTS else "unsettled",
        "cyclones": int(_number(value.get("cyclones"), 0, 10000)),
        "fronts": int(_number(value.get("fronts"), 0, 10000)),
        "ice_days": int(_number(value.get("ice_days"), 0, 100000)),
        **_finite_readings(value, {"worst_gust_ms": (0, 300), "heatwave_days": (0, 100000),
                                   "cold_snap_days": (0, 100000)}),
        "sheet_saved": bool(value.get("sheet_saved", False)),
        "timeline": timeline,
        "encounters": encounters,
        "tides": tides,
        "note": _text(value.get("note"), 400),
    }


#: Encounters a saved journey keeps from its rolled road.
ROAD_ENCOUNTER_LIMIT = 120


def _normalise_road(value: Any) -> Dict[str, Any] | None:
    """The encounters Travel's "Roll the road" met on the way (world/travel_reading.py
    roll_road): a record of one plan, for the session sheet; never re-rolled."""
    if not isinstance(value, Mapping):
        return None
    encounters = []
    for row in (value.get("encounters") or [])[:ROAD_ENCOUNTER_LIMIT]:
        if not isinstance(row, Mapping) or not _text(row.get("text"), 1000):
            continue
        encounters.append({"day": int(_number(row.get("day"), 1, 100000, 1)),
                           "roll": int(_number(row.get("roll"), 1, 100, 1)),
                           "chance": int(_number(row.get("chance"), 0, 100, 0)),
                           "text": _text(row.get("text"), 1000), "table": _text(row.get("table"), 160)})
    return {"seed": int(_number(value.get("seed"), 0, 2**31 - 1)), "encounters": encounters}


def _normalise_journey(value: Any) -> Dict[str, Any] | None:
    """What a journey saved from Travel was planned from, so Travel can open
    it again: its two places and its stops, or the line the author drew.
    None for a track that came from anywhere else, or that no longer reads."""
    from .travel_drawn import drawn_points
    from .travel_settings import MODES
    if not isinstance(value, Mapping):
        return None
    try:
        line = drawn_points(value["drawn"]) if value.get("drawn") else None
    except ValueError:
        return None
    ends = {key: _text(value.get(key), 80) for key in ("from", "to")}
    if line is None and not all(ends.values()):
        return None
    way = ({"drawn": [[round(lon, 6), round(lat, 6)] for lon, lat in line]} if line else
           {**ends, "stops": [{"id": _text(row.get("id"), 80), "mode": _text(row.get("mode"), 20),
                               "rest_days": int(_number(row.get("rest_days"), 0, 60, 0))}
                              for row in value.get("stops") or [] if isinstance(row, Mapping)][:6]})
    region = value.get("scope") == "region"
    mode = _text(value.get("mode"), 20)
    return {
        **way, "scope": "region" if region else "planet",
        # The side of a two-sided disc its line was drawn on.
        **({"face": "back"} if region and value.get("face") == "back" else {}),
        # A region's own modes (world/region_travel.py) are not the planet's.
        "mode": mode if region or mode in MODES else "foot",
        "season": _text(value.get("season"), 20), "profile": _text(value.get("profile"), 20) or "balanced",
        "party_size": int(_number(value.get("party_size"), 1, 1_000_000, 4)),
        "year": _text(value.get("year"), 12), "history_branch": _text(value.get("history_branch"), 80) or "canon",
        "departure_day": _text(value.get("departure_day"), 8),
        **({"rim_kmh": _number(value.get("rim_kmh"), 0.1, 100000.0, 0.1)} if value.get("rim_kmh") else {}),
    }


def _normalise_track(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": _text(value.get("id"), 80) or _identifier("track"),
        "title": _text(value.get("title"), 120) or "Untitled journey",
        "notes": _text(value.get("notes"), 1200),
        "coordinates": anno.vertices(value.get("coordinates"),
                                     limit=MAX_TRACK_POINTS, label="campaign track"),
        "colour": anno.colour(value.get("colour")),
        "player_visible": bool(value.get("player_visible", True)),
        "source": _text(value.get("source"), 40) or "authored",
        "weather": _normalise_weather(value.get("weather")),
        "road": _normalise_road(value.get("road")),
        "journey": _normalise_journey(value.get("journey")),
        # The campaign day the journey sets out on and how many days it
        # takes, when it was saved from Travel; None for a drawn track.
        "start_day": _optional_day(value.get("start_day")),
        "days": (None if value.get("days") in (None, "") else int(_number(value.get("days"), 0, 100000, 0))),
        "updated_at": anno.timestamp(value.get("updated_at")),
    }


def _normalise_region(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": _text(value.get("id"), 80) or _identifier("region"),
        "title": _text(value.get("title"), 120) or "Campaign region",
        # A disc centred exactly on a pole degenerates when projected.
        "lat": anno.latitude(value.get("lat"), limit=89.5),
        "lon": anno.longitude(value.get("lon")),
        "radius_km": round(anno.number(value.get("radius_km") or 900.0,
                                       250.0, 5000.0, "radius")),
        "view": _text(value.get("view"), 80) or "relief",
        "player_visible": bool(value.get("player_visible", True)),
        "notes": _text(value.get("notes"), 800),
        "updated_at": anno.timestamp(value.get("updated_at")),
    }


def _normalise_player_note(value: Mapping[str, Any]) -> Dict[str, Any]:
    title = _text(value.get("title"), 80)
    if not title:
        raise ValueError("A player's note needs its title")
    return {
        "id": _text(value.get("id"), 80) or _identifier("note"),
        "title": title,
        "text": _text(value.get("text"), 600),
        "lat": anno.latitude(value.get("lat")),
        "lon": anno.longitude(value.get("lon")),
        # The player who pinned it, by the name they joined with.
        "by": _text(value.get("by"), 40),
        "colour": anno.colour(value.get("colour"), "#4f8fd6"),
        "day": _day(value.get("day")),
    }


def _normalise_player_log(value: Mapping[str, Any]) -> Dict[str, Any]:
    kind = _text(value.get("kind"), 20)
    if kind not in PLAYER_LOG_KINDS:
        raise ValueError("Unknown player action")
    session = value.get("session")
    row = {
        "at": anno.timestamp(value.get("at")),
        "day": _day(value.get("day")),
        # The session in play when it happened; None between sessions.
        "session": None if session is None else max(1, int(_number(session, 1, 100000, 1))),
        "by": _text(value.get("by"), 40),
        "kind": kind,
        "text": _text(value.get("text"), 240),
        # A roll for the game master alone stays out of the players' view.
        "private": value.get("private") is True,
    }
    key = value.get("player_key")
    if isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key):
        row["player_key"] = key
        row["session_id"] = _text(value.get("session_id"), 80)
        row["feature_id"] = _text(value.get("feature_id"), 160)
    return row


def _player_log_entry(campaign: Dict[str, Any], entry: Any) -> None:
    """Keep one player action in the campaign's record, dated by its clock
    and the session in play."""
    if not isinstance(entry, Mapping):
        raise ValueError("Unknown player action")
    playing = next((row for row in campaign["sessions"] if row["end_day"] is None), None)
    row = _normalise_player_log({**entry, "at": int(time.time()), "day": campaign["clock"]["day"],
                                 "session": playing["number"] if playing else None,
                                 "session_id": playing["id"] if playing else ""})
    campaign["player_log"] = (campaign["player_log"] + [row])[-MAX_PLAYER_LOG:]


def _day(value: Any, default: int = 0) -> int:
    """A campaign day: a whole number of the world's own days from day 0."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, min(MAX_DAY, number))


def _optional_day(value: Any) -> int | None:
    return None if value is None or value == "" else _day(value)


def _normalise_clock(value: Any) -> Dict[str, Any]:
    """Where the campaign is in time: its day, and the day of the year it began on."""
    value = value if isinstance(value, Mapping) else {}
    return {"day": _day(value.get("day")),
            "start_day_of_year": round(_number(value.get("start_day_of_year"), 0, 100000), 3),
            # Whether the players are shown the day's weather where the party stands.
            "weather_shown": bool(value.get("weather_shown", False))}


def _normalise_advance(value: Mapping[str, Any]) -> Dict[str, Any] | None:
    """One advance of the clock: the days it ran, what it took from each
    token's rations and water, and the steps it moved each world clock."""
    try:
        return {"from_day": _day(value.get("from_day")), "to_day": _day(value.get("to_day")),
                "tokens": [{"id": _text(row.get("id"), 80),
                            "supplies_days": round(_number(row.get("supplies_days"), -MAX_SUPPLY_DAYS, MAX_SUPPLY_DAYS), 1),
                            "water_days": round(_number(row.get("water_days"), -MAX_SUPPLY_DAYS, MAX_SUPPLY_DAYS), 1)}
                           for row in value.get("tokens") or [] if isinstance(row, Mapping)][:MAX_TOKENS],
                "clocks": [{"card": _text(row.get("card"), 80), "step": int(_number(row.get("step"), 0, 1000))}
                           for row in value.get("clocks") or [] if isinstance(row, Mapping)][:200]}
    except (TypeError, ValueError):
        return None


def can_undo_advance(campaign: Mapping[str, Any]) -> bool:
    """Whether the newest advance is still where the clock stands."""
    advances = campaign.get("advances") or []
    return bool(advances) and advances[-1]["to_day"] == (campaign.get("clock") or {}).get("day")


def _normalise_session(value: Mapping[str, Any]) -> Dict[str, Any]:
    start = _day(value.get("start_day"))
    end = _optional_day(value.get("end_day"))
    return {
        "id": _text(value.get("id"), 80) or _identifier("session"),
        "number": max(1, int(_number(value.get("number"), 1, 100000, 1))),
        "title": _text(value.get("title"), 120),
        # The game master's own notes: never shown to players.
        "notes": _text(value.get("notes"), 8000),
        "played_on": _text(value.get("played_on"), 40),
        "start_day": start,
        "end_day": None if end is None else max(start, end),
        # Prepared before play, game master only: how the session opens, and
        # the secrets and clues the party may find, ticked off as they do.
        "strong_start": _text(value.get("strong_start"), 600),
        "secrets": anno.normalise_children(value.get("secrets"), _normalise_secret, MAX_SECRETS),
        # Written when the session ends (``end_session``): what happened, what
        # the party gained, and the threads the next session picks up.
        "summary": _text(value.get("summary"), 4000),
        "rewards": _text(value.get("rewards"), 1200),
        "hooks": _text(value.get("hooks"), 1200),
        "catchup_events": [digest for digest in anno.unique_strings(value.get("catchup_events"), campaign_board.MAX_CARDS)
                           if re.fullmatch(r"[0-9a-f]{64}", digest)],
    }


def _normalise_secret(value: Mapping[str, Any]) -> Dict[str, Any]:
    text = _text(value.get("text"), 240)
    if not text:
        raise ValueError("A secret needs its sentence")
    return {"id": _text(value.get("id"), 80) or _identifier("secret"), "text": text,
            "found": value.get("found") is True,
            # The board card (a person, a threat, a scene) it is about; "" for none.
            "card_id": _text(value.get("card_id"), 80)}


def _normalise_region_table(value: Any) -> Dict[str, Any] | None:
    """The scene a campaign opens as its region table, and its settings."""
    if not isinstance(value, Mapping):
        return None
    from .region_table import clean_settings
    try:
        settings = clean_settings(value)
    except ValueError:
        return None
    scene = _text(value.get("scene"), 80)
    if not re.fullmatch(r"scene_[0-9a-f]{32}", scene or ""):
        return None
    # Where each campaign token stood when the table last seated it, by its
    # table token id (world/region_table.py _seat_tokens).
    seated = {}
    rows = value.get("seated") if isinstance(value.get("seated"), Mapping) else {}
    for key, at in list(rows.items())[:MAX_TOKENS]:
        if (isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key)
                and isinstance(at, (list, tuple)) and len(at) == 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                        and math.isfinite(v) for v in at)):
            seated[key] = [round(float(at[0]), 6), round(float(at[1]), 6)]
    return {"scene": scene, "region": _text(value.get("region"), 20),
            "level": _text(value.get("level"), 20), **settings, "seated": seated}


def _supplies(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    return round(_number(value, 0, MAX_SUPPLY_DAYS), 1)


def water_near(world_dir: str, lat: float, lon: float) -> bool:
    """Whether a river or lake runs in the world cell at a point or beside it."""
    import numpy as np
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        names = [name for name in ("is_river", "lake") if name in data.files]
        if not names:
            return False
        height, width = data[names[0]].shape
        row = min(height - 1, max(0, int((90.0 - float(lat)) / 180.0 * height)))
        col = int((float(lon) + 180.0) % 360.0 / 360.0 * width) % width
        rows = slice(max(0, row - 1), row + 2)
        cols = [(col + step) % width for step in (-1, 0, 1)]
        return any(bool(np.asarray(data[name])[rows][:, cols].any()) for name in names)


def town_near(world_dir: str, lat: float, lon: float) -> Dict[str, Any] | None:
    """The nearest town within RESTOCK_KM of a point, or None."""
    from .gazetteer import build_gazetteer_index
    from .planar_grid import sheet_of
    sheet = sheet_of(world_dir)
    best = None
    for entry in build_gazetteer_index(world_dir)["entries"]:
        if entry.get("kind") != "cities" or entry.get("lat") is None:
            continue
        if sheet is not None:
            # A flat world's towns, straight across its sheet.
            km = sheet.km(float(lat), float(lon), float(entry["lat"]), float(entry["lon"]))
            if km <= RESTOCK_KM and (best is None or km < best[0]):
                best = (km, entry)
            continue
        a, b = math.radians(float(lat)), math.radians(float(entry["lat"]))
        dlon = math.radians(float(entry["lon"]) - float(lon))
        cosine = math.sin(a) * math.sin(b) + math.cos(a) * math.cos(b) * math.cos(dlon)
        km = math.acos(max(-1.0, min(1.0, cosine))) * _radius_km(world_dir)
        if km <= RESTOCK_KM and (best is None or km < best[0]):
            best = (km, entry)
    return None if best is None else {"name": best[1]["name"], "id": best[1]["id"], "km": round(best[0], 1)}


def _radius_km(world_dir: str) -> float:
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return float(config.get("radius_km") or 6371.0)


def _pace(value: Any, kind: str) -> str:
    # None is a token saved before paces: it travels as its kind does.
    # "" is chosen: no travel time.
    pace = _text(value, 20)
    if pace in TOKEN_PACES or (value is not None and pace == ""):
        return pace
    return DEFAULT_PACE.get(kind, "foot")


def km_between(world_dir: str, lat: float, lon: float, lat2: float, lon2: float) -> float:
    """How far apart two points are: over the globe, or straight across a
    flat world's sheet."""
    from .planar_grid import sheet_of
    sheet = sheet_of(world_dir)
    if sheet is not None:
        return float(sheet.km(float(lat), float(lon), float(lat2), float(lon2)))
    a, b = math.radians(float(lat)), math.radians(float(lat2))
    dlon = math.radians(float(lon2) - float(lon))
    cosine = math.sin(a) * math.sin(b) + math.cos(a) * math.cos(b) * math.cos(dlon)
    return math.acos(max(-1.0, min(1.0, cosine))) * _radius_km(world_dir)


def move_time(world_dir: str, token: Mapping[str, Any], before: Sequence[float]) -> Dict[str, Any] | None:
    """What a move on the table cost in time: the distance from where the
    token stood (lon, lat) to where it stands, as the crow flies, and the
    days that is at its pace across open country (world/travel_settings.py).
    None for a token that does not travel."""
    from .travel_settings import MODES
    pace = token.get("pace") or ""
    if pace not in MODES:
        return None
    km = km_between(world_dir, before[1], before[0], token["lat"], token["lon"])
    days = km / float(MODES[pace]["speed_km_day"])
    return {"token_id": token["id"], "pace": pace, "km": round(km, 1), "days": round(days, 1),
            # The days a game master would put on the clock for it, rounded
            # up so the party arrives (88.1 days is 89); a move under half a
            # day takes none.
            "clock_days": 0 if days < 0.5 else int(math.ceil(round(days, 1)))}


def _realm_key(value: Any) -> str:
    key = _text(value, 12)
    return key if key[:1] == "C" and key[1:].isdigit() else ""


def _normalise_token(value: Mapping[str, Any]) -> Dict[str, Any]:
    kind = _text(value.get("kind"), 20)
    trail = []
    for row in (value.get("trail") or [])[-MAX_TRAIL:]:
        if isinstance(row, Mapping):
            try:
                trail.append({"day": _day(row.get("day")),
                              "lat": anno.latitude(row.get("lat")),
                              "lon": anno.longitude(row.get("lon"))})
            except ValueError:
                continue
    result = {
        "id": _text(value.get("id"), 80) or _identifier("token"),
        "name": _text(value.get("name"), 80) or "The party",
        "kind": kind if kind in TOKEN_KINDS else "party",
        "colour": anno.colour(value.get("colour"), "#d8a13a"),
        "lat": anno.latitude(value.get("lat")),
        "lon": anno.longitude(value.get("lon")),
        "player_visible": bool(value.get("player_visible", True)),
        "notes": _text(value.get("notes"), 1200),
        # How far it sees: with the campaign's fog on, it clears that much of
        # the map around itself and along the way it goes. 0 clears nothing.
        "reveal_km": round(_number(value.get("reveal_km"), 0, 2000), 1),
        # Days of rations and of water it carries; None is not counted. The
        # clock uses one of each a day (advance_clock), never below zero.
        "supplies_days": _supplies(value.get("supplies_days")),
        "water_days": _supplies(value.get("water_days")),
        # The realm a fleet placed by hand sails for (a world realm key, "C3");
        # a copied saved force names its own. "" for none.
        "realm": _realm_key(value.get("realm")),
        # How it travels: the pace a move on the table is timed at.
        "pace": _pace(value.get("pace"), kind if kind in TOKEN_KINDS else "party"),
        "trail": trail,
    }

    from .campaign_military import clean_source
    try:
        source = clean_source(value.get('military_source'))
    except ValueError as exc:
        result['military_source_error'] = str(exc)
    else:
        if source is not None:
            result['military_source'] = source
        elif value.get('military_source_error'):
            result['military_source_error'] = _text(value['military_source_error'], 400)
    return result


def _normalise_quest(value: Mapping[str, Any]) -> Dict[str, Any]:
    status = _text(value.get("status"), 20)
    return {
        "id": _text(value.get("id"), 80) or _identifier("quest"),
        "title": _text(value.get("title"), 160) or "A new quest",
        "status": status if status in QUEST_STATUSES else "open",
        "notes": _text(value.get("notes"), 2000),
        # What the players are told; the notes are the game master's.
        "player_text": _text(value.get("player_text"), 600),
        "player_visible": bool(value.get("player_visible", False)),
        "feature_ids": anno.unique_strings(value.get("feature_ids") or [], limit=24),
        "opened_day": _day(value.get("opened_day")),
        "closed_day": _optional_day(value.get("closed_day")),
    }


def _normalise_operation(value: Mapping[str, Any]) -> Dict[str, Any]:
    kind = _text(value.get("kind"), 20)
    return {
        "id": _text(value.get("id"), 80) or _identifier("operation"),
        "title": _text(value.get("title"), 120) or "Operation",
        "kind": kind if kind in OPERATION_KINDS else "advance",
        "coordinates": anno.vertices(value.get("coordinates"), label="operation arrow", limit=200),
        "colour": anno.colour(value.get("colour"), "#b3352b"),
        "player_visible": bool(value.get("player_visible", False)),
        "day": _day(value.get("day")),
        "notes": _text(value.get("notes"), 800),
    }


def _normalise_territory(value: Mapping[str, Any]) -> Dict[str, Any]:
    """A change of who holds an area, from one campaign day (until another)."""
    start = _day(value.get("from_day"))
    until = _optional_day(value.get("until_day"))
    realm = _text(value.get("realm"), 20)
    return {
        "id": _text(value.get("id"), 80) or _identifier("territory"),
        "title": _text(value.get("title"), 120) or "Border change",
        # A realm key (C3, as the world names them), or "" for land no one holds.
        "realm": realm if realm == "" or realm[:1] == "C" and realm[1:].isdigit() else "",
        "points": anno.vertices(value.get("points"), minimum=3, limit=300, label="territory"),
        "from_day": start,
        "until_day": None if until is None else max(start, until),
        # News of a border travels: players know of a change once you say so.
        "player_visible": bool(value.get("player_visible", False)),
        "notes": _text(value.get("notes"), 1200),
    }


def territory_in_force(campaign: Mapping[str, Any], day: int | None = None) -> list:
    """The territory changes that hold on a campaign day (today by default)."""
    today = int((campaign.get("clock") or {}).get("day") or 0) if day is None else int(day)
    return [row for row in campaign.get("territory") or []
            if row["from_day"] <= today and (row["until_day"] is None or today < row["until_day"])]


#: realpath of a world_summary.json -> (its stat stamp, its names and cradles).
_SUMMARY_NAMES: Dict[str, tuple] = {}


def summary_names(world_dir: str) -> Dict[str, Any]:
    """The ``names`` and ``cradles`` of the world's summary, parsed once per
    version of the file. Every campaign read and save dates its clock in a
    culture's calendar and colours its realms from these, and parsing the
    whole summary (10 MB on a Sketch world) three times was most of the half
    second a Next day took. Shared with the next caller: read it, never
    change it (a deep copy of the names cost most of what the cache saved)."""
    from .freshness import stat_stamp
    path = os.path.realpath(os.path.join(world_dir, "world_summary.json"))
    stamp = stat_stamp(path)
    held = _SUMMARY_NAMES.get(path)
    if held is None or held[0] != stamp:
        # The shared, frozen parse the world's opening reads (read_shared_json).
        summary = read_shared_json(path, {}) or {}
        if not isinstance(summary, Mapping):
            summary = {}
        if len(_SUMMARY_NAMES) >= 8:
            _SUMMARY_NAMES.clear()
        held = _SUMMARY_NAMES[path] = (stamp, {"names": summary.get("names") or {},
                                               "cradles": summary.get("cradles") or []})
    return dict(held[1])


def world_realms(world_dir: str) -> list:
    """The world's realms as the map colours them: key, name and colour."""
    from .nations import author_colours
    from .styles import realm_colour_hex
    summary = summary_names(world_dir)
    author = author_colours(world_dir, summary=summary)
    names = ((summary.get("names") or {}).get("realms") or {}) if isinstance(summary, Mapping) else {}
    rows = []
    for key, name in names.items():
        if not (isinstance(key, str) and key[:1] == "C" and key[1:].isdigit()):
            continue
        index = int(key[1:]) - 1
        rows.append({"key": key, "name": str(name), "colour": realm_colour_hex(index, author)})
    return sorted(rows, key=lambda row: int(row["key"][1:]))


def clock_label(calendar: Mapping[str, Any] | None, clock: Mapping[str, Any],
                design: Mapping[str, Any] | None = None) -> str:
    """The campaign's date in the world's own calendar: day, year, month,
    season; with a culture's calendar, the date as that culture writes it."""
    import math
    from .ui_text import Joined, Text
    day = int(clock.get("day") or 0)
    label = Text("Day {day}", day=day + 1)
    if not calendar:
        return label
    from .calendar import date_for_day
    year_days = float(calendar["year"]["days"]) or 1.0
    absolute = float(clock.get("start_day_of_year") or 0.0) + day
    if design is not None:
        named = date_for_day(calendar, absolute, design)["named"]
        return Joined((label, named["long"]), " · ")
    date = date_for_day(calendar, absolute)
    year = int(absolute // year_days) + 1
    if "month_index" in date:
        dated = Text("year {year}, month {month}, day {day}", year=year,
                     month=int(date["month_index"]) + 1, day=int(math.floor(date["day_of_month"])) + 1)
    else:
        dated = Text("year {year}", year=year)
    parts = [label, dated]
    if date.get("season"):
        from .weather_year import season_words
        parts.append(season_words(date.get("at") or "northern", str(date["season"]), bool(date.get("by_light")))
                     if date.get("by_light") or date.get("at")
                     else Text("northern {season}", season=Text(str(date["season"]))))
    return Joined(parts, " · ")


def day_label(calendar: Mapping[str, Any] | None, clock: Mapping[str, Any], day: int,
              design: Mapping[str, Any] | None = None) -> str:
    """A campaign day as short as a journal line wants it: "1 Holtenatt" in
    a culture's calendar, "month 3, day 4" in the world's months, else
    "Day 12" of the campaign. The app's own words are ``Text``, said in
    the reader's language from the sidecar (world/ui_text.py)."""
    from .ui_text import Text
    if calendar and design is not None:
        date = date_for(calendar, design, day, clock.get("start_day_of_year") or 0.0)
        if isinstance(date["month_name"], Text):
            return Text("{day} {month}", day=date["day_of_month"], month=date["month_name"])
        return f"{date['day_of_month']} {date['month_name']}"
    if calendar:
        from .calendar import date_for_day
        date = date_for_day(calendar, float(clock.get("start_day_of_year") or 0.0) + day)
        if "month_index" in date:
            return Text("month {month}, day {day}", month=int(date["month_index"]) + 1,
                        day=int(math.floor(date["day_of_month"])) + 1)
    return Text("Day {day}", day=day + 1)


def date_journey(world_dir: str, campaign_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    """A Travel result read in a campaign's own dates: the journey sets out
    on the campaign's today, so each journal entry gets the campaign's date
    for its first and last day, and the whole journey its departure and
    arrival. A campaign that cannot be found leaves the result as it is."""
    campaign = find_campaign(world_dir, campaign_id) if campaign_id else None
    if campaign is None:
        return result
    calendar = world_calendar(world_dir)
    design = campaign_calendar(world_dir, campaign, calendar)
    clock = campaign.get("clock") or {}
    today = int(clock.get("day") or 0)
    for row in result.get("journal") or []:
        first = today + max(0, int(row.get("day") or 1) - 1)
        last = today + max(0, int(row.get("until") or row.get("day") or 1) - 1)
        row["campaign_date"] = day_label(calendar, clock, first, design)
        if last != first:
            row["campaign_until"] = day_label(calendar, clock, last, design)
        said = messages(row, ("campaign_date", "campaign_until"))
        if said:
            row["i18n"] = {**(row.get("i18n") or {}), **said}
    days = math.ceil(float(result.get("travel_days") or 0.0))
    dates = {"campaign_id": campaign["id"], "start_day": today, "days": days,
             "departure": day_label(calendar, clock, today, design),
             "arrival": day_label(calendar, clock, today + days, design)}
    said = messages(dates, ("departure", "arrival"))
    if said:
        dates["i18n"] = said
    result["campaign_dates"] = dates
    return result


def date_for(calendar: Mapping[str, Any], design: Mapping[str, Any], day: Any,
             start_day_of_year: Any = 0.0) -> Dict[str, Any]:
    """A campaign day as a culture's calendar writes it (world/calendar_designer.py)."""
    from .calendar_designer import civil_date
    return civil_date(design, calendar, float(start_day_of_year or 0.0) + int(day or 0))


def world_calendar(world_dir: str) -> Dict[str, Any] | None:
    """The world's calendar, from its saved configuration; None if it cannot be read."""
    try:
        from .calendar import world_calendar
        from .config import load_saved_config
        cfg, _migration = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
        return world_calendar(world_dir, cfg)
    except Exception:  # noqa: BLE001 - a date label is a convenience
        return None


def campaign_calendar(world_dir: str, campaign: Mapping[str, Any],
                      calendar: Mapping[str, Any] | None) -> Dict[str, Any] | None:
    """The culture's calendar a campaign keeps its clock in, or None."""
    if not calendar or not campaign.get("calendar"):
        return None
    try:
        from .calendar_designer import find
        return find(world_dir, campaign["calendar"], calendar)
    except Exception:  # noqa: BLE001 - a date label is a convenience
        return None


_PROFILE_FIELDS = ("name", "player_title", "player_summary", "base_map_view", "visible_map_views",
                   "visible_lore_categories", "revealed_feature_ids")


class ProfileConflict(ValueError):
    """The editor opened a different saved profile."""

    def __init__(self, revision: str):
        super().__init__(Text("Another window saved this campaign profile. Your draft is still here."))
        self.revision = revision


def _profile_revision(campaign: Mapping[str, Any]) -> str:
    values = [campaign.get(key) for key in _PROFILE_FIELDS]
    return hashlib.sha256(json.dumps(values, ensure_ascii=True).encode("ascii")).hexdigest()[:16]


def _with_clock_labels(world_dir: str, result: Dict[str, Any], *, map_only: bool = False) -> Dict[str, Any]:
    from .ui_text import message
    calendar = world_calendar(world_dir)
    for campaign in result.get("campaigns") or []:
        design = campaign_calendar(world_dir, campaign, calendar)
        label = clock_label(calendar, campaign.get("clock") or {}, design)
        campaign["clock_label"] = label
        campaign.setdefault("i18n", {})["clock_label"] = message(label)
        if design is not None:
            clock = campaign.get("clock") or {}
            campaign["calendar_date"] = date_for(calendar, design, clock.get("day") or 0,
                                                 clock.get("start_day_of_year") or 0.0)
        # The revision a board save names, then each card's date in the
        # world's calendar: both computed on read, never stored.
        campaign["profile_revision"] = _profile_revision(campaign)
        campaign["board_revision"] = campaign_board.revision(campaign.get("board"))
        campaign["can_undo_advance"] = can_undo_advance(campaign)
        start = (campaign.get("clock") or {}).get("start_day_of_year") or 0.0
        # A journey saved from Travel, in the campaign's dates.
        for track in campaign.get("tracks") or []:
            if track.get("start_day") is not None:
                track["departure_label"] = day_label(calendar, campaign.get("clock") or {}, track["start_day"], design)
                if track.get("days") is not None:
                    track["arrival_label"] = day_label(calendar, campaign.get("clock") or {},
                                                       track["start_day"] + track["days"], design)
                said = messages(track, ("departure_label", "arrival_label"))
                if said:
                    track["i18n"] = said
        for card in (campaign.get("board") or {}).get("cards") or []:
            if card.get("day") is not None:
                card["date_label"] = clock_label(calendar, {"day": card["day"], "start_day_of_year": start}, design)
    # What a territory change can be given to, and in which colour.
    result["realms"] = world_realms(world_dir)
    # Campaign setups kept to start from, shared by every world.
    from .campaign_templates import list_templates
    result["templates"] = list_templates()
    # The author's characters, which a campaign reveals to players by the id
    # the gazetteer gives them (world/player_vault.py known_characters).
    try:
        from .manuscript.characters import list_characters
        result["characters"] = [{"id": f"characters:{row['id']}", "name": row["name"],
                                 "aliases": list(row.get("aliases") or [])}
                                for row in list_characters(world_dir)]
    except (OSError, ValueError, KeyError):
        result["characters"] = []
    if map_only:
        # The map draws the saved tokens, tracks and fog. The editor reads
        # the available forces, their war histories and battle outcomes on entry.
        result['map_only'] = True
        return result
    from .campaign_military import catalog, source_status
    military = catalog(world_dir)
    result['military_sources'] = military['sources']
    result['military_sources_notice'] = military['notice']
    for campaign in result.get('campaigns') or []:
        for token in campaign.get('tokens') or []:
            if token.get('military_source'):
                token['military_source_status'] = source_status(token['military_source'], military)
        # The battle log's revision, each battle's date, and what each saved
        # force has left after the applied battles: computed, never stored.
        campaign['battles_revision'] = campaign_battles.revision(campaign.get('battles'))
        start = (campaign.get('clock') or {}).get('start_day_of_year') or 0.0
        design = campaign_calendar(world_dir, campaign, calendar)
        for battle in campaign.get('battles') or []:
            battle['date_label'] = clock_label(calendar, {'day': battle['day'], 'start_day_of_year': start}, design)
        campaign['force_states'] = campaign_battles.force_states(campaign, military['sources'])
    return result


def track_shape(track: Mapping[str, Any]) -> Dict[str, Any]:
    """A campaign track in the shared geometry vocabulary."""
    return anno.line_shape(track)


def region_shape(region: Mapping[str, Any]) -> Dict[str, Any]:
    """A campaign region in the shared geometry vocabulary."""
    return anno.circle_shape(region)


def _normalise_all(rows: Any) -> tuple[list[Dict[str, Any]], int]:
    return anno.normalise_all(rows, _normalise_campaign)


def load_campaigns(world_dir: str, create_default: bool = False, *, map_only: bool = False) -> Dict[str, Any]:
    from .document_lock import document_lock
    with document_lock(world_dir, timeout=None, shared=map_only and not create_default):
        return _load_campaigns(world_dir, create_default, map_only=map_only)


def _read_campaign_file(path: str) -> Mapping[str, Any]:
    problem = Text("The campaign file is damaged. Restore campaigns.json from a world backup, then reopen Campaigns.")
    try:
        raw = load_json(path)
    except FileNotFoundError:
        return {}
    except ValueError as exc:
        raise ValueError(problem) from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("campaigns"), list):
        raise ValueError(problem)
    return raw


def _load_campaigns(world_dir: str, create_default: bool = False, *, map_only: bool = False) -> Dict[str, Any]:
    path = os.path.join(world_dir, CAMPAIGN_FILE)
    raw = _read_campaign_file(path)
    campaigns, skipped = _normalise_all(raw.get("campaigns"))
    if create_default and not campaigns:
        campaigns = [_new_campaign()]
    active = anno.resolve_active(campaigns, raw.get("active_id"))
    result = {
        "schema_version": SCHEMA_VERSION,
        "active_id": active,
        "campaigns": campaigns,
        "skipped_records": skipped,
    }
    if create_default and not os.path.isfile(path):
        atomic_write_json(path, result)
    return _with_clock_labels(world_dir, result, map_only=map_only)


def campaign_names(world_dir: str) -> list:
    """The world's campaigns by id and name, read straight from the file,
    for a control that ties something to one (a book's scenes)."""
    raw = read_json(os.path.join(world_dir, CAMPAIGN_FILE), {}) or {}
    return [{"id": str(row["id"]), "name": _text(row.get("name"), 80) or str(row["id"])}
            for row in raw.get("campaigns") or [] if isinstance(row, Mapping) and row.get("id")]


def find_campaign(world_dir: str, campaign_id: Any) -> Dict[str, Any] | None:
    """One saved campaign, normalised, or None when the world has no such campaign."""
    if not campaign_id:
        return None
    raw = read_json(os.path.join(world_dir, CAMPAIGN_FILE), {}) or {}
    row = next((row for row in raw.get("campaigns") or []
                if isinstance(row, Mapping) and str(row.get("id")) == str(campaign_id)), None)
    return _normalise_campaign(row) if row is not None else None


def save_campaigns(world_dir: str, data: Mapping[str, Any]) -> Dict[str, Any]:
    from .document_lock import document_lock
    with document_lock(world_dir):
        _read_campaign_file(os.path.join(world_dir, CAMPAIGN_FILE))
        return _save_campaigns(world_dir, data)


def _save_campaigns(world_dir: str, data: Mapping[str, Any]) -> Dict[str, Any]:
    campaigns, skipped = _normalise_all(data.get("campaigns"))
    campaigns = campaigns[:24]
    active = anno.resolve_active(campaigns, data.get("active_id"))
    result = {"schema_version": SCHEMA_VERSION,
              "active_id": active, "campaigns": campaigns}
    for campaign in campaigns:
        campaign.pop("clock_label", None)
        campaign.pop("profile_revision", None)
        campaign.pop("board_revision", None)
        campaign.pop("battles_revision", None)
        campaign.pop("force_states", None)
        for battle in campaign.get("battles") or []:
            battle.pop("date_label", None)
    atomic_write_json(os.path.join(world_dir, CAMPAIGN_FILE), result)
    return _with_clock_labels(world_dir, {**result, "skipped_records": skipped})


def _find(data: Dict[str, Any], campaign_id: str) -> Dict[str, Any]:
    campaign = next((row for row in data["campaigns"]
                     if row["id"] == campaign_id), None)
    if campaign is None:
        raise KeyError("Campaign not found")
    return campaign


def update_campaigns(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    from .document_lock import document_lock
    with document_lock(world_dir):
        return _update_campaigns(world_dir, command)


def _edited_token(value: Mapping[str, Any], existing: Mapping[str, Any] | None) -> Dict[str, Any]:
    """Generic edits cannot create, replace or remove a verified source copy."""
    token = _normalise_token(value)
    for key in ('military_source', 'military_source_error'):
        previous = (existing or {}).get(key)
        if key in value and value[key] != previous:
            raise ValueError('Military source metadata is immutable; place a saved force through the campaign source picker.')
        if previous is not None:
            token[key] = copy.deepcopy(previous)
    return token


def _update_campaigns(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    data = load_campaigns(world_dir, create_default=False)
    action = str(command.get("action") or "update")
    report = None
    if action == "create":
        campaign = _new_campaign(command.get("name") or "New campaign")
        data["campaigns"].append(campaign)
        data["active_id"] = campaign["id"]
    elif action in {"create_from_discover", "create_from_shared"}:
        from .campaign_templates import from_setup
        from .discover_catalogue import entry, load
        if action == "create_from_discover":
            row = entry(load(), command.get("entry_id"))
            if row.get("kind") != "tabletop":
                raise ValueError("Choose a tabletop starter")
            setup, title = row["recipe"]["setup"], row["name"]
        else:
            setup, title = command.get("setup"), command.get("name")
            if not isinstance(setup, dict):
                raise ValueError("Choose a tabletop starter")
        campaign = _normalise_campaign(from_setup(setup, world_dir, title))
        data["campaigns"].append(campaign)
        data["active_id"] = campaign["id"]
    elif action == "create_from_template":
        from .campaign_templates import campaign_from
        campaign = _normalise_campaign(campaign_from(str(command.get("template_id") or ""), world_dir,
                                                     command.get("name")))
        data["campaigns"].append(campaign)
        data["active_id"] = campaign["id"]
    elif action == "create_from_starter":
        # A first campaign seeded from this world (world/campaign_starters.py),
        # as the preview the author chose named it.
        from .campaign_starters import campaign_from as starter_campaign
        campaign = _normalise_campaign(starter_campaign(world_dir, command.get("starter"),
                                                        command.get("token"), command.get("name")))
        data["campaigns"].append(campaign)
        data["active_id"] = campaign["id"]
    elif action == "delete_template":
        from .campaign_templates import delete as delete_template
        delete_template(str(command.get("template_id") or ""))
    elif not data["campaigns"]:
        raise ValueError("Create a campaign profile first")
    elif action == "activate":
        _find(data, str(command.get("campaign_id") or ""))
        data["active_id"] = str(command["campaign_id"])
    elif action == "delete":
        campaign_id = str(command.get("campaign_id") or "")
        if len(data["campaigns"]) <= 1:
            raise ValueError("Keep at least one campaign profile")
        _find(data, campaign_id)
        data["campaigns"] = [row for row in data["campaigns"]
                             if row["id"] != campaign_id]
        if data["active_id"] == campaign_id:
            data["active_id"] = data["campaigns"][0]["id"]
    else:
        campaign = _find(data, str(command.get("campaign_id")
                                   or data.get("active_id") or ""))
        if action == "save_template":
            from .campaign_templates import save as save_template
            report = {"template": save_template(campaign, command.get("title") or campaign.get("name"))}
        elif action == "update":
            if ("profile_revision" in command
                    and command["profile_revision"] != _profile_revision(campaign)):
                raise ProfileConflict(_profile_revision(campaign))
            updates = copy.deepcopy(dict(command.get("updates") or {}))
            # The board is saved only by save_board, and the battle log only by
            # the battle commands, which check their revisions.
            updates.pop("board", None)
            updates.pop("battles", None)
            updates.pop("wars", None)
            if 'tokens' in updates:
                old_tokens = {row['id']: row for row in campaign['tokens']}
                rows = updates['tokens'] if isinstance(updates['tokens'], list) else []
                updates['tokens'] = [_edited_token(row, old_tokens.get(_text(row.get('id'), 80)))
                                     for row in rows if isinstance(row, Mapping)]
            merged = {**campaign, **copy.deepcopy(dict(updates))}
            campaign.update(_normalise_campaign(merged))
        elif action == "reveal_feature":
            feature_id = _text(command.get("feature_id"), 120)
            revealed = set(campaign.get("revealed_feature_ids") or [])
            if bool(command.get("revealed", True)):
                revealed.add(feature_id)
            else:
                revealed.discard(feature_id)
            campaign["revealed_feature_ids"] = sorted(revealed)
        elif action == "save_track":
            track = _normalise_track(command.get("track") or {})
            campaign["tracks"] = [row for row in campaign["tracks"]
                                   if row["id"] != track["id"]]
            campaign["tracks"].append(track)
        elif action == "delete_track":
            track_id = str(command.get("track_id") or "")
            campaign["tracks"] = [row for row in campaign["tracks"]
                                   if row["id"] != track_id]
        elif action == "save_region":
            region = _normalise_region(command.get("region") or {})
            campaign["regions"] = [row for row in campaign["regions"]
                                    if row["id"] != region["id"]]
            campaign["regions"].append(region)
        elif action == "delete_region":
            region_id = str(command.get("region_id") or "")
            campaign["regions"] = [row for row in campaign["regions"]
                                    if row["id"] != region_id]
        elif action == "advance_clock":
            days = int(_number(command.get("days"), -MAX_DAY, MAX_DAY, 1))
            before = campaign["clock"]["day"]
            campaign["clock"]["day"] = _day(campaign["clock"]["day"] + days)
            advance = {"from_day": before, "to_day": campaign["clock"]["day"], "tokens": [], "clocks": []}
            # The world moves with the clock: clocks tied to a war or a
            # harvest move for the days that passed (never back).
            if campaign["clock"]["day"] > before and any(
                    (card.get("clock") or {}).get("driver") for card in campaign["board"]["cards"]):
                from .living_world import drive_clocks
                moved = drive_clocks(world_dir, campaign, before, campaign["clock"]["day"])
                advance["clocks"] = [{"card": row["card"], "step": row["step"]} for row in moved]
                if moved:
                    report = {"ticked": [row["title"] for row in moved], "moved": moved}
            # Each day on the clock is a day's rations and water used (or,
            # turning the clock back, given back).
            for token in campaign["tokens"]:
                used = {"id": token["id"], "supplies_days": 0.0, "water_days": 0.0}
                for key in ("supplies_days", "water_days"):
                    if token[key] is not None:
                        left = round(min(MAX_SUPPLY_DAYS, max(0.0, token[key] - days)), 1)
                        used[key], token[key] = round(token[key] - left, 1), left
                if used["supplies_days"] or used["water_days"]:
                    advance["tokens"].append(used)
            if advance["to_day"] != before:
                campaign["advances"] = (campaign["advances"] + [advance])[-MAX_ADVANCES:]
        elif action == "undo_advance":
            # Advance is its own undo step: the days go back, and with them
            # the rations and water they used and the world clocks they moved.
            # A move made before it is undone on its own (undo_token_move).
            if not can_undo_advance(campaign):
                raise ValueError("There is no advance of the clock to undo.")
            advance = campaign["advances"].pop()
            campaign["clock"]["day"] = advance["from_day"]
            tokens = {token["id"]: token for token in campaign["tokens"]}
            for used in advance["tokens"]:
                token = tokens.get(used["id"])
                for key in ("supplies_days", "water_days") if token else ():
                    if token[key] is not None:
                        token[key] = round(min(MAX_SUPPLY_DAYS, max(0.0, token[key] + used[key])), 1)
            cards = {card["id"]: card for card in campaign["board"]["cards"]}
            for row in advance["clocks"]:
                clock = (cards.get(row["card"]) or {}).get("clock")
                if clock:
                    clock["filled"] = max(0, clock["filled"] - row["step"])
        elif action == "set_clock":
            campaign["advances"] = []
            campaign["clock"] = _normalise_clock({**campaign["clock"], **{
                key: command[key] for key in ("day", "start_day_of_year", "weather_shown") if key in command}})
        elif action == "set_calendar":
            campaign["calendar"] = _text(command.get("calendar"), 80)
        elif action == "end_session":
            # The session in play closes today with what the game master
            # writes of it; the next one starts when they press Start.
            playing = next((row for row in campaign["sessions"] if row["end_day"] is None), None)
            if playing is None:
                raise ValueError("No session is in play: start one first")
            campaign["advances"] = []
            for key in ("summary", "rewards", "hooks"):
                if key in command:
                    playing[key] = _text(command.get(key), 4000 if key == "summary" else 1200)
            report = {"ticked": _close_session(world_dir, campaign, playing)}
        elif action == "start_session":
            # The session in play ends today, and the party's discoveries up to
            # now are kept as a snapshot named after it, so the board can be
            # put back to the end of any session.
            today = campaign["clock"]["day"]
            campaign["advances"] = []
            sessions = campaign["sessions"]
            number = max((row["number"] for row in sessions), default=0) + 1
            # Secrets the party has not found yet wait for the next session:
            # the one in play, or the last one ended with End session.
            previous = next((row for row in sessions if row["end_day"] is None), None)
            ended = previous is not None
            if previous is None and sessions:
                previous = max(sessions, key=lambda row: row["number"])
            unfound = [secret for secret in (previous or {}).get("secrets") or [] if not secret["found"]]
            # Clocks set to move at the end of a session move now.
            if ended:
                report = {"ticked": _close_session(world_dir, campaign, previous)}
            sessions.append(_normalise_session({"number": number, "start_day": today,
                                                "title": command.get("title") or "",
                                                "played_on": command.get("played_on") or "",
                                                "secrets": unfound}))
            campaign["sessions"] = sessions[-MAX_SESSIONS:]
            # The new session opens with what changed in the world since
            # the one before it began (world/living_world.py).
            if previous is not None:
                report = {**(report or {}), "since": campaign["id"]}
        elif action == "plan_next_session":
            # A card for the next session on the board's "Next session" lane,
            # carrying the threads the last one left open.
            report = {"card_id": _plan_next_session(campaign)}
        elif action == "reveal_news":
            from .living_world import reveal
            reveal(campaign, command.get("news"), command.get("revealed", True))
        elif action == "write_chronicle":
            # The campaign's battles, conquests and told news as an era of
            # the Chronicle (world/play_chronicle.py); the campaign is unchanged.
            from .play_chronicle import write_chronicle
            report = {"chronicle": write_chronicle(world_dir, campaign)}
        elif action == "save_session":
            session = _normalise_session(command.get("session") or {})
            # A secret keeps its card only while the board holds that card.
            cards = {card["id"] for card in (campaign.get("board") or {}).get("cards") or []}
            for secret in session["secrets"]:
                if secret["card_id"] not in cards:
                    secret["card_id"] = ""
            campaign["sessions"] = [
                {**session, "catchup_events": row["catchup_events"]} if row["id"] == session["id"] else row
                for row in campaign["sessions"]
            ]
        elif action == "delete_session":
            session_id = str(command.get("session_id") or "")
            campaign["sessions"] = [row for row in campaign["sessions"] if row["id"] != session_id]
        elif action == "place_military_token":
            from .campaign_military import place
            if len(campaign['tokens']) >= MAX_TOKENS:
                raise ValueError(f'Keep at most {MAX_TOKENS} campaign tokens; remove one before placing a force.')
            token = _normalise_token(place(world_dir, command))
            token['trail'] = [{'day': campaign['clock']['day'], 'lat': token['lat'], 'lon': token['lon']}]
            campaign['tokens'].append(token)
        elif action == "save_token":
            value = command.get("token") or {}
            token = _normalise_token(value)
            old = next((row for row in campaign["tokens"] if row["id"] == token["id"]), None)
            token = _edited_token(value, old)
            if old is None:
                token["trail"] = [{"day": campaign["clock"]["day"], "lat": token["lat"], "lon": token["lon"]}]
                campaign["tokens"] = (campaign["tokens"] + [token])[-MAX_TOKENS:]
                campaign_fog.token_placed(campaign["fog"], token)
            else:
                # Its path is its own history: an edit never rewrites where it went.
                token["trail"], token["lat"], token["lon"] = old["trail"], old["lat"], old["lon"]
                campaign["tokens"] = [token if row["id"] == token["id"] else row
                                      for row in campaign["tokens"]]
                if token["reveal_km"] > old["reveal_km"]:
                    campaign_fog.token_placed(campaign["fog"], token)
        elif action == "move_token":
            token = next((row for row in campaign["tokens"]
                          if row["id"] == str(command.get("token_id") or "")), None)
            if token is None:
                raise KeyError("Token not found")
            before = (token["lon"], token["lat"])
            # A token that never moved may have no trail (a starter's or a
            # template's party): where it stood is kept first, so its first
            # move can be undone like any other.
            if not token["trail"]:
                token["trail"].append({"day": campaign["clock"]["day"], "lat": token["lat"], "lon": token["lon"]})
            token["lat"] = anno.latitude(command.get("lat"))
            token["lon"] = anno.longitude(command.get("lon"))
            campaign_fog.token_moved(campaign["fog"], token, before, (token["lon"], token["lat"]))
            step = {"day": campaign["clock"]["day"], "lat": token["lat"], "lon": token["lon"]}
            # A token moved twice in a day ends the day where it was left.
            if token["trail"] and token["trail"][-1]["day"] == step["day"] and len(token["trail"]) > 1:
                token["trail"][-1] = step
            else:
                token["trail"].append(step)
            token["trail"] = token["trail"][-MAX_TRAIL:]
            timed = move_time(world_dir, token, before)
            if timed is not None:
                report = {"move": timed}
        elif action == "forage":
            # A day's foraging where the token stands: a draw from the world's
            # foraging table restocks the days of supplies it names.
            from .roll_tables import forage
            token = next((row for row in campaign["tokens"]
                          if row["id"] == str(command.get("token_id") or "")), None)
            if token is None:
                raise KeyError("Token not found")
            drawn = forage(world_dir, token["lat"], token["lon"])
            token["supplies_days"] = round(min(MAX_SUPPLY_DAYS, (token["supplies_days"] or 0) + drawn["days"]), 1)
            # Where a river or lake runs by, the party fills its water too:
            # as many days as it found food, and never less than it had.
            water = water_near(world_dir, token["lat"], token["lon"])
            if water and token["water_days"] is not None:
                token["water_days"] = round(min(MAX_SUPPLY_DAYS, token["water_days"] + max(drawn["days"], 1)), 1)
            report = {"forage": {**drawn, "token_id": token["id"], "supplies_days": token["supplies_days"],
                                 "water": water, "water_days": token["water_days"]}}
        elif action == "restock":
            # Buying rations and filling the water skins at a town's inns and
            # markets: only near one.
            token = next((row for row in campaign["tokens"]
                          if row["id"] == str(command.get("token_id") or "")), None)
            if token is None:
                raise KeyError("Token not found")
            days = round(_number(command.get("days", RESTOCK_DAYS), 1, 365), 1)
            town = town_near(world_dir, token["lat"], token["lon"])
            if town is None:
                raise ValueError(Text("No town within {km} km of {name} to restock at; forage instead, "
                                      "or move the token to a town.", km=f"{RESTOCK_KM:g}", name=token["name"]))
            for key in ("supplies_days", "water_days"):
                token[key] = round(min(MAX_SUPPLY_DAYS, (token[key] or 0) + days), 1)
            report = {"restock": {"token_id": token["id"], "town": town["name"], "days": days,
                                  "supplies_days": token["supplies_days"], "water_days": token["water_days"]}}
        elif action == "undo_token_move":
            token = next((row for row in campaign['tokens'] if row['id'] == command.get('token_id')), None)
            if token is None:
                raise KeyError('Token not found')
            if len(token['trail']) < 2:
                raise ValueError('This token has no recorded move to undo.')
            token['trail'].pop()
            last = token['trail'][-1]
            # The way it went is covered again too, so a move made by mistake
            # shows the players nothing it passed (when its march is still the
            # fog's last step; anything revealed since is left as it is).
            here = (token['lon'], token['lat'])
            token['lat'], token['lon'] = last['lat'], last['lon']
            covered = campaign_fog.token_unmoved(campaign['fog'], token, here, (token['lon'], token['lat']))
            report = {'undo_move': {'token_id': token['id'], 'fog': covered,
                                    'fog_left': bool(campaign['fog']['enabled'] and token['reveal_km'] > 0 and not covered)}}
        elif action == "delete_token":
            token_id = str(command.get("token_id") or "")
            campaign["tokens"] = [row for row in campaign["tokens"] if row["id"] != token_id]
        elif action == "save_quest":
            quest = _normalise_quest(command.get("quest") or {})
            old = next((row for row in campaign["quests"] if row["id"] == quest["id"]), None)
            today = campaign["clock"]["day"]
            if old is None:
                quest["opened_day"], quest["closed_day"] = today, (None if quest["status"] == "open" else today)
                campaign["quests"] = (campaign["quests"] + [quest])[-MAX_QUESTS:]
            else:
                quest["opened_day"] = old["opened_day"]
                if quest["status"] == "open":
                    quest["closed_day"] = None
                elif old["status"] == "open" or old["closed_day"] is None:
                    quest["closed_day"] = today
                else:
                    quest["closed_day"] = old["closed_day"]
                campaign["quests"] = [quest if row["id"] == quest["id"] else row
                                      for row in campaign["quests"]]
        elif action == "delete_quest":
            quest_id = str(command.get("quest_id") or "")
            campaign["quests"] = [row for row in campaign["quests"] if row["id"] != quest_id]
        elif action == "save_operation":
            operation = _normalise_operation({"day": campaign["clock"]["day"],
                                              **(command.get("operation") or {})})
            campaign["operations"] = ([row for row in campaign["operations"]
                                       if row["id"] != operation["id"]] + [operation])[-MAX_OPERATIONS:]
        elif action == "delete_operation":
            operation_id = str(command.get("operation_id") or "")
            campaign["operations"] = [row for row in campaign["operations"]
                                      if row["id"] != operation_id]
        elif action == "set_fog":
            campaign["fog"]["enabled"] = bool(command.get("enabled"))
        elif action == "fog_step":
            if len(campaign["fog"]["steps"]) >= campaign_fog.MAX_STEPS:
                raise ValueError("This fog has 1,000 steps. Reveal or cover everything, and go on.")
            campaign["fog"]["steps"].append(campaign_fog.clean_step(command.get("step")))
        elif action == "replace_fog":
            if not isinstance(command.get("steps"), list):
                raise ValueError("Send the fog's steps")
            campaign["fog"]["steps"] = [campaign_fog.clean_step(row) for row in command["steps"]][-campaign_fog.MAX_STEPS:]
        elif action == "save_territory":
            change = _normalise_territory({"from_day": campaign["clock"]["day"],
                                           **(command.get("territory") or {})})
            campaign["territory"] = ([row for row in campaign["territory"] if row["id"] != change["id"]]
                                     + [change])[-MAX_TERRITORY:]
        elif action == "delete_territory":
            territory_id = str(command.get("territory_id") or "")
            campaign["territory"] = [row for row in campaign["territory"] if row["id"] != territory_id]
        elif action == "save_board":
            campaign_board.save(campaign, command.get("board"), command.get("revision"))
        elif action == "tick_clock":
            # A clock's segment is one click: it needs no revision, and the
            # board comes back as it now stands.
            campaign["board"] = campaign_board.tick(campaign.get("board"), command.get("card_id"),
                                                    command.get("step", 1))
        elif action == "record_battle":
            battle = campaign_battles.record(world_dir, campaign, command.get("setup"), command.get("seed"),
                                             command.get("revision"), calendar=world_calendar(world_dir))
            report = {"battle_id": battle["id"]}
        elif action == "apply_battle":
            campaign_battles.apply(campaign, command.get("battle_id"), command.get("revision"))
        elif action == "undo_battle":
            campaign_battles.undo(campaign, command.get("battle_id"), command.get("revision"))
        elif action == "share_battle":
            campaign_battles.share(campaign, command.get("battle_id"), command.get("shown"),
                                   command.get("revision"))
        elif action == "delete_battle":
            campaign_battles.delete(campaign, command.get("battle_id"), command.get("revision"))
        elif action == "save_war":
            report = {"war_id": campaign_war.save(campaign, command.get("war"))["id"]}
        elif action == "delete_war":
            campaign_war.delete(campaign, command.get("war_id"))
        elif action == "capture_snapshot":
            snapshot = discovery.capture(campaign,
                                         command.get("label") or "",
                                         command.get("notes") or "")
            campaign["snapshots"].append(snapshot)
            campaign["snapshots"], dropped = discovery.prune(
                campaign["snapshots"])
            report = discovery.summarise(snapshot)
            report["dropped_oldest"] = dropped
        elif action == "restore_snapshot":
            report = discovery.restore(
                campaign, _find_snapshot(campaign,
                                         command.get("snapshot_id")))
        elif action == "rename_snapshot":
            snapshot = _find_snapshot(campaign, command.get("snapshot_id"))
            snapshot["label"] = (_text(command.get("label"),
                                       discovery.MAX_LABEL)
                                 or snapshot["label"])
            snapshot["notes"] = _text(command.get("notes"),
                                      discovery.MAX_NOTES)
        elif action == "delete_snapshot":
            snapshot_id = str(command.get("snapshot_id") or "")
            _find_snapshot(campaign, snapshot_id)
            campaign["snapshots"] = [row for row in campaign["snapshots"]
                                     if row["id"] != snapshot_id]
        elif action == "save_player_note":
            note = _normalise_player_note({**dict(command.get("note") or {}), "day": campaign["clock"]["day"]})
            if len(campaign["player_notes"]) >= MAX_PLAYER_NOTES:
                raise ValueError(f"A campaign map holds up to {MAX_PLAYER_NOTES} player notes; remove one first")
            campaign["player_notes"].append(note)
        elif action == "delete_player_note":
            note_id = str(command.get("note_id") or "")
            campaign["player_notes"] = [row for row in campaign["player_notes"] if row["id"] != note_id]
        elif action == "player_action":
            pass  # Only its record, below.
        elif action == "clear_player_log":
            campaign["player_log"] = []
        else:
            raise ValueError("Unknown campaign action")
        if command.get("player_log") is not None:
            # A player's action from their own device, for the session recap.
            _player_log_entry(campaign, command["player_log"])
        campaign["updated_at"] = int(time.time())
    result = _save_campaigns(world_dir, data)
    if report is not None and "template" in report:
        result["template"] = report["template"]
    elif report is not None and "battle_id" in report:
        result["battle_id"] = report["battle_id"]
    elif report is not None and "war_id" in report:
        result["war_id"] = report["war_id"]
    elif report is not None and ("ticked" in report or "since" in report):
        if "ticked" in report:
            result["clocks_ticked"] = report["ticked"]
        if report.get("moved"):
            result["clocks_moved"] = report["moved"]
        if report.get("since"):
            result["since_last_session"] = _since_last_session(world_dir, result, report["since"])
    elif report is not None and "forage" in report:
        result["forage"] = report["forage"]
    elif report is not None and "restock" in report:
        result["restock"] = report["restock"]
    elif report is not None and "chronicle" in report:
        result["chronicle"] = report["chronicle"]
    elif report is not None and "card_id" in report:
        result["card_id"] = report["card_id"]
    elif report is not None and "undo_move" in report:
        result["undo_move"] = report["undo_move"]
    elif report is not None and "move" in report:
        result["move"] = report["move"]
    elif report is not None:
        result["snapshot_report"] = report
    return result


def _close_session(world_dir: str, campaign: Dict[str, Any], session: Dict[str, Any]) -> list:
    """End a session today: its last day, a snapshot of what the party
    knows named after it, and the board's session-end clocks ticked (their
    titles are returned)."""
    from .campaign_catchup import capture_events

    session["end_day"] = max(session["start_day"], campaign["clock"]["day"])
    session["catchup_events"] = capture_events(world_dir, campaign, session)
    snapshot = discovery.capture(campaign, f"End of session {session['number']}"
                                 + (f": {session['title']}" if session["title"] else ""), "")
    campaign["snapshots"].append(snapshot)
    campaign["snapshots"], _dropped = discovery.prune(campaign["snapshots"])
    return campaign_board.session_end(campaign["board"])


def _plan_next_session(campaign: Dict[str, Any]) -> str:
    """Put the next session on the board, or find the card already there.

    The card is a session card in the "Next session" lane (the first lane
    when that one was removed), named for the session's number. Its notes
    are the hooks the last session ended on and the secrets still to find,
    so planning starts from where play stopped. Pressing it twice opens the
    same card rather than adding another.
    """
    sessions = campaign["sessions"]
    last = max(sessions, key=lambda row: row["number"]) if sessions else None
    number = (last["number"] + 1) if last and last["end_day"] is not None else (last["number"] if last else 1)
    title = f"Session {number}"
    board = campaign["board"]
    existing = next((card for card in board["cards"] if card["kind"] == "session" and card["title"] == title), None)
    if existing is not None:
        return existing["id"]
    if len(board["cards"]) >= campaign_board.MAX_CARDS:
        raise ValueError(f"A board holds at most {campaign_board.MAX_CARDS} cards")
    lanes = [lane["id"] for lane in board["lanes"]]
    lane = "lane_next" if "lane_next" in lanes else lanes[0]
    lines = []
    if last and last.get("hooks"):
        lines += ["Threads from last time:", "", last["hooks"], ""]
    unfound = [secret["text"] for secret in (last or {}).get("secrets") or [] if not secret["found"]]
    if unfound:
        lines += ["Secrets still to find:", *[f"- {text}" for text in unfound], ""]
    card = campaign_board.clean({"lanes": board["lanes"], "cards": [{
        "lane": lane, "kind": "session", "title": title, "body": "\n".join(lines).strip(),
        "day": campaign["clock"]["day"]}]})["cards"][0]
    board["cards"].append(card)
    return card["id"]


def _since_last_session(world_dir: str, result: Mapping[str, Any], campaign_id: str) -> Dict[str, Any] | None:
    """The digest a new session opens with; None if the world cannot be read
    (the session has started either way)."""
    from .living_world import session_digest
    from .ui_text import sidecars
    campaign = next((row for row in result.get("campaigns") or [] if row["id"] == campaign_id), None)
    if campaign is None:
        return None
    try:
        return sidecars(session_digest(world_dir, campaign))
    except (OSError, KeyError, LookupError, ValueError):
        return None


def _find_snapshot(campaign: Dict[str, Any],
                   snapshot_id: Any) -> Dict[str, Any]:
    wanted = _text(snapshot_id, 80)
    snapshot = next((row for row in campaign.get("snapshots") or []
                     if row["id"] == wanted), None)
    if snapshot is None:
        raise KeyError("Discovery snapshot not found")
    return snapshot


def compare_snapshots(world_dir: str, campaign_id: Any,
                      before_id: Any, after_id: Any = None) -> Dict[str, Any]:
    """Diff two snapshots, or one snapshot against the live campaign.

    Omitting `after_id` answers the question an author actually asks: what
    has the party learned since this point.
    """
    data = load_campaigns(world_dir)
    campaign = _find(data, _text(campaign_id, 80)
                     or _text(data.get("active_id"), 80))
    before = _find_snapshot(campaign, before_id)
    after = (_find_snapshot(campaign, after_id) if after_id else campaign)
    return {
        "campaign_id": campaign["id"],
        "before": discovery.summarise(before),
        "after": (discovery.summarise(after) if after_id
                  else {"id": None, "label": "Now"}),
        "changes": discovery.compare(before, after),
    }


def board_markdown(world_dir: str, campaign_id: Any = None) -> Dict[str, Any]:
    """One campaign's board as the game master's Markdown page."""
    data = load_campaigns(world_dir)
    campaign = _find(data, _text(campaign_id, 80) or _text(data.get("active_id"), 80))
    calendar = world_calendar(world_dir)
    design = campaign_calendar(world_dir, campaign, calendar)
    start = campaign["clock"]["start_day_of_year"]
    from .manifest import load_manifest
    world_name = str((load_manifest(world_dir) or {}).get("name") or "")
    text = campaign_board.markdown(
        campaign, lambda day: clock_label(calendar, {"day": day, "start_day_of_year": start}, design), world_name)
    return {"campaign": campaign["id"], "name": campaign["name"], "markdown": text}
