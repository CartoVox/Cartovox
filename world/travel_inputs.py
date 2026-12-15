"""Saved travel endpoint catalogue, JSON reads and railway availability."""

from __future__ import annotations

import os
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from world.freshness import stat_stamp
from world.manifest import load_json
from world.read_cache import ReadCache
from world.travel_settings import FLYING, LAND_COSTS, MODES, NAVIGABLE_M, PROFILES, SEASONS
from world.ui_text import Text


def _load_json(path: str, default):
    try:
        return load_json(path)
    except (OSError, ValueError, TypeError):
        return default


def _place_rows(summary: Mapping[str, Any]) -> Iterable[Tuple[str, str, dict]]:
    from .nations import settlement_roles
    names = summary.get("names") or {}
    roles = settlement_roles(names)
    groups = (
        ("C", "Capital", summary.get("cradles") or []),
        ("s", "Regional centre", summary.get("secondary_centres") or []),
        ("t", "Town", summary.get("towns") or []),
    )
    for prefix, tier, rows in groups:
        for index, row in enumerate(rows, 1):
            if isinstance(row, Mapping):
                key = f"{prefix}{index}"
                yield key, roles.get(key, tier), dict(row)


def travel_places(world_dir: str, town_limit: Optional[int] = None,
                  include: Iterable[str] = (), *, year=None, history_branch="canon", _history=None,
                  _shared: bool = False) -> Dict[str, Any]:
    """List named route endpoints and the modes each can support.

    Every settlement a journey can be planned between is listed: the
    pickers filter as the author types, and a town the dossier's "Journey
    from here" accepts must be one Travel's own pickers offer. They used to
    keep only the 90 most suitable towns, so most of a world's towns could
    be reached only by a detour through another workspace. ``town_limit``
    still trims the towns for a caller that wants fewer, keeping any that
    ``include`` names.

    ``_shared`` hands out the kept places themselves, for a caller that only
    reads them and copies any it returns (world/travel.py's solver)."""
    from .historical_cache import state_at as HistoricalState
    from .historical_state import choices, scene_year
    historical_year = scene_year(year)
    wanted = {str(place_id) for place_id in include or ()}
    key = (os.path.realpath(world_dir), tuple(stat_stamp(os.path.join(world_dir, name)) for name in PLACE_INPUTS),
           town_limit, tuple(sorted(wanted)) if town_limit is not None else ())
    kept = _PLACES.peek(key) if _shared else _PLACES.get(key)
    if kept is None:
        kept = _current_places(world_dir, town_limit, wanted)
        _PLACES.put(key, kept)
    places, railed = kept
    ringed = _rim_transit(world_dir)
    history = None
    if historical_year is not None:
        # A solver already captured its complete dated state. Reuse that same
        # read for its endpoint catalogue instead of loading the snapshot twice.
        history = _history or HistoricalState(world_dir, historical_year, history_branch, places=places)
        if history.metadata["status"] == "unavailable":
            places = []
        else:
            # Dated states are cached. Route-specific modes/cells must never
            # modify another reader's historical facts: each caller gets its
            # own rows and modes, made from the ones the state keeps.
            keep = getattr(history, "kept", None)
            kept_places, railed = (keep("travel_places", lambda: _dated_places(history))
                                   if callable(keep) else _dated_places(history))
            places = [{**row, "modes": list(row["modes"]) + (["rim"] if ringed else [])}
                      for row in kept_places]
    note = Text("Routes use the saved physical simulation and are story-scale estimates, "
                "not turn-by-turn navigation.")
    return {
        "places": places,
        "modes": [{"id": key, **value} for key, value in MODES.items()
                  if (key != "rail" or railed) and (key != "rim" or ringed)],
        "seasons": [{"id": key, "label": value} for key, value in SEASONS.items()],
        "profiles": [{"id": key, **value} for key, value in PROFILES.items()],
        "history_branches": choices(world_dir),
        "history": history.metadata if history else None,
        # The world's own rim-transit pace, which a journey may change.
        "rim_kmh": float(ringed) if ringed else None,
        "note": note,
        "i18n": {"note": note.message()},
    }


def _rim_transit(world_dir: str) -> float:
    """The pace (km/h) of the world's rim transit (world/ringworld.py), or 0
    off a ring or without one."""
    from .ringworld import DEFAULT_TRANSIT_KMH
    config = _load_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    speed = config.get("ring_transit_kmh", DEFAULT_TRANSIT_KMH)
    ringed = (config.get("world_shape") == "flat" and config.get("flat_edge") == "ring"
              and isinstance(speed, (int, float)) and speed > 0)
    return float(speed) if ringed else 0.0


def _dated_places(history) -> Tuple[list, bool]:
    """A dated state's standing towns as route endpoints, with the modes each
    supports and the realm it stood in, and whether the year has a railway."""
    places = [dict(row) for row in history.places.values() if row.get("presence") != "absent"]
    railed = any(str((row.get("properties") or {}).get("type") or '').lower() == "railway" for row in history.routes)
    service_ends = set()
    for row in history.routes:
        props = row.get("properties") or {}
        if str(props.get("type") or "").casefold() == "river service":
            for end in props.get("endpoints") or ():
                if end:
                    service_ends.add(str(end))
    for row in places:
        row["modes"] = [mode for mode in row.get("modes", LAND_COSTS) if mode != "rail"]
        if railed:
            row["modes"].append("rail")
        if row.get("id") in service_ends and "riverboat" not in row["modes"]:
            row["modes"].append("riverboat")
        row["realm"] = history.place_facts(row["id"]).get("realm")
    return places, railed


#: The current world's endpoints by the files they are read from: a book's
#: Checks solve a journey per claim, and each read parsed the summary, the
#: saved routes and the simulation grid again. Every caller gets its own copy
#: (a dated journey moves its endpoints' cells).
_PLACES = ReadCache(32 * 1024 * 1024, max_entries=8)
PLACE_INPUTS = ("world_summary.json", "world_config.json", "world_data.npz", "transport_source.json",
                "world_features.geojson")


def _ordered_places(summary, town_limit=None, wanted=()):
    rows = list(_place_rows(summary))
    names = summary.get("names") or {}
    fixed = [item for item in rows if not item[0].startswith("t")]
    towns = sorted(
        (item for item in rows if item[0].startswith("t")),
        key=lambda item: float(item[2].get("suitability") or 0.0),
        reverse=True)
    if town_limit is not None:
        towns = towns[:max(0, int(town_limit))] + [
            item for item in towns[max(0, int(town_limit)):] if item[0] in wanted or item[1] == "Capital"]

    ordered = fixed + towns
    if names.get("capital_moves"):
        # Retain realm order for the world's first suggested journey.
        owners = {move["seat"]: int(key[1:]) for key, move in names["capital_moves"].items()}
        def capital_order(item):
            key, tier, _ = item
            if tier != "Capital":
                return (1, 0)
            return (0, owners[key] if key in owners else int(key[1:]))
        ordered.sort(key=capital_order)
    return ordered


def place_names(world_dir: str) -> dict:
    """The same named endpoints in picker order, without solving travel modes."""
    from .manifest import read_shared_json
    summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    cities = (summary.get("names") or {}).get("cities") or {}
    return {key: str(cities.get(key) or row.get("name") or key)
            for key, _tier, row in _ordered_places(summary)}


def _current_places(world_dir: str, town_limit, wanted) -> Tuple[list, bool]:
    """The current world's endpoints and whether it has a railway."""
    summary = _load_json(os.path.join(world_dir, "world_summary.json"), {})
    if not summary:
        raise FileNotFoundError("This world has no saved summary")
    config = _load_json(os.path.join(world_dir, "world_config.json"), {})
    port_reach = float(config.get("port_max_coast_km", 160.))
    names = summary.get("names") or {}
    city_names = names.get("cities") or {}
    realm_names = names.get("realms") or {}

    railed = _has_railways(world_dir)
    service_ends = _river_service_endpoints(world_dir)
    ringed = _rim_transit(world_dir)
    # The summary's settlement rows carry no realm; the saved territory does.
    realm_map = None
    boat_water = None
    try:
        import numpy as np
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            if "realm" in data.files:
                realm_map = np.asarray(data["realm"])
            if "channel_width_m" in data.files and "land" in data.files:
                # A river boat sets out from a town on or beside navigable
                # water (world/travel.py navigable_water).
                water = (np.asarray(data["land"], bool)
                         & (np.asarray(data["channel_width_m"]) >= NAVIGABLE_M))
                if "lake" in data.files:
                    water |= np.asarray(data["lake"], bool)
                boat_water = water.copy()
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                    shifted = np.roll(water, (dy, dx), axis=(0, 1))
                    if dy > 0:
                        shifted[:dy] = False
                    if dy < 0:
                        shifted[dy:] = False
                    boat_water |= shifted
    except (OSError, ValueError):
        realm_map = None
    # The coast and harbour each endpoint is said to have, as the dossier
    # and Find places say them (world/coast_reading.py).
    from .coast_reading import cell_km, coast_reading
    cell = cell_km(realm_map.shape[0] if realm_map is not None and realm_map.ndim == 2 else None,
                   (summary.get("planet") or {}).get("radius_km") or config.get("radius_km"))
    places = []
    ordered = _ordered_places(summary, town_limit, wanted)
    for place_id, tier, row in ordered:
        coast_value = row.get("coast_distance_km")
        coast = float(coast_value) if coast_value is not None else 1.0e9
        port = bool(row.get("port"))
        realm_id = row.get("realm_id")
        realm = row.get("realm")
        if realm is None and not isinstance(realm_id, (int, float)) and realm_map is not None:
            try:
                owner = int(realm_map[int(row["row"]), int(row["col"]) % realm_map.shape[1]])
            except (KeyError, TypeError, ValueError, IndexError):
                owner = -1
            realm_id = owner if owner >= 0 else None
        if realm is None and isinstance(realm_id, (int, float)):
            realm = realm_names.get(f"C{int(realm_id) + 1}")
        modes = list(LAND_COSTS)
        if port or coast <= port_reach:
            modes.append("ship")
        if railed:
            modes.append("rail")
        if (boat_water is not None and _cell_flag(boat_water, row)) or place_id in service_ends:
            modes.append("riverboat")
        # Any town may walk to a portal; whether one is in reach is the
        # journey's to say (world/travel.py).
        modes.append("underworld")
        modes.extend(FLYING)
        if ringed:
            modes.append("rim")
        places.append({
            "id": place_id,
            "name": str(city_names.get(place_id) or row.get("name") or place_id),
            "tier": tier,
            "kind": str(row.get("kind") or "settlement"),
            "lat": float(row.get("lat") or 0.0),
            "lon": float(row.get("lon") or 0.0),
            "row": int(row.get("row") or 0),
            "col": int(row.get("col") or 0),
            "port": port,
            "coast_distance_km": round(coast, 1) if coast < 1.0e8 else None,
            "coast": coast_reading(row, cell),
            "realm": realm,
            "modes": modes,
        })
    return places, railed


def _cell_flag(mask, row) -> bool:
    try:
        return bool(mask[int(row["row"]), int(row["col"]) % mask.shape[1]])
    except (KeyError, TypeError, ValueError, IndexError):
        return False


def _has_railways(world_dir: str) -> bool:
    """Whether the world has a railway a train can take."""
    from .transport_facts import saved_transport_features
    return any(str((feature.get("properties") or {}).get("type") or "").casefold() == "railway"
               for feature in saved_transport_features(world_dir))


def _river_service_endpoints(world_dir: str) -> set:
    """Settlement roles served by a recorded river service."""
    from .transport_facts import saved_transport_features
    ends = set()
    for feature in saved_transport_features(world_dir):
        props = feature.get("properties") or {}
        if str(props.get("type") or "").casefold() == "river service":
            for end in props.get("endpoints") or ():
                if end:
                    ends.add(str(end))
    return ends
