"""The world beside a scene: where and when it happens, in facts.

Given a gazetteer id and a day of the world's year, compose what the
generated world already knows about that place on that day: the calendar
date and season as the locals name it, sunrise and sunset, the moon, the
weather from the saved seasonal frames (and any seeded storm nearby), the
biome and climate, the realm, culture and tongue, and the distance and
travel time from the previous scene's place. Every number comes from an
existing service; nothing here simulates or writes.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Mapping, Optional

from .. import gazetteer as gz
from .base import ManuscriptError

MOON_WORDS = (
    (0.03, "new"), (0.22, "a waxing crescent"), (0.28, "at first quarter"),
    (0.47, "waxing gibbous"), (0.53, "full"), (0.72, "waning gibbous"),
    (0.78, "at last quarter"), (0.97, "a waning crescent"), (1.01, "new"),
)


def _fmt_hours(hours: float) -> str:
    total = int(round(hours * 60))
    return f"{total // 60}:{total % 60:02d}"


def daylight_hours(calendar: Mapping[str, Any], year_days: float, tilt: float,
                   day_hours: float, lat: float, day_number: float) -> float:
    """Hours of daylight at a latitude on a day of the world's own year.

    From the axial tilt and the day's distance from the spring equinox. The
    scene card and the continuity checks both read daylight from here, so a
    check can never disagree with the sunrise the card prints.
    """
    spring = next((gz._num(row.get("starts_on_day")) for row in (calendar.get("seasons") or [])
                   if row.get("id") == "spring"), None)
    if spring is None:
        spring = year_days * 0.25
    # The tilt the seasons see: a planet turned over past 90 degrees has the
    # sun of one tilted short of 90 (orbit.effective_obliquity).
    from ..orbit import effective_obliquity
    declination = effective_obliquity(tilt) * math.sin(
        2.0 * math.pi * (day_number - 1 - spring) / year_days)
    return gz._daylight_hours(lat, declination, day_hours)




def illumination_for_world(world) -> dict[str, Any]:
    """Prefer generated forcing provenance over later edits to author settings."""
    import numpy as np
    config = {**(world.summary.get("planet") or {}), **world.config}
    path = os.path.join(world.dir, "world_data.npz")
    try:
        with np.load(path, allow_pickle=False) as data:
            if "illumination_fixed" in data:
                return {"illumination_mode": "fixed" if bool(data["illumination_fixed"].item()) else "rotating",
                        "substellar_lat_deg": float(data["substellar_lat_deg"].item()),
                        "substellar_lon_deg": float(data["substellar_lon_deg"].item())}
    except (OSError, ValueError, KeyError):
        pass
    forcing = world._json("orbital_forcing.json", {}).get("illumination", {})
    if forcing.get("mode") in {"fixed", "rotating"}:
        return {"illumination_mode": forcing["mode"],
                "substellar_lat_deg": forcing.get("substellar_lat_deg", 0.0),
                "substellar_lon_deg": forcing.get("substellar_lon_deg", 0.0)}
    return config


def fixed_daylight(config: Mapping[str, Any], lat: float, lon: float,
                   day_hours: float) -> Optional[dict[str, Any]]:
    """Stationary stellar geometry; twilight is the approximate -6° to 0° band."""
    if config.get("illumination_mode", "rotating") != "fixed":
        return None
    from ..orbit import fixed_stellar_insolation
    slat = float(config.get("substellar_lat_deg", 0.0))
    slon = float(config.get("substellar_lon_deg", 0.0))
    latitude, longitude = math.radians(lat), math.radians(lon)
    cosine = float(fixed_stellar_insolation(latitude, longitude, slat, slon, 1.0)
                   - fixed_stellar_insolation(-latitude, longitude + math.pi, slat, slon, 1.0))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, cosine))))
    regime = "lit" if elevation > 1e-8 else "dark" if elevation < -6.0 else "twilight"
    note = {"lit": "permanent daylight", "dark": "permanent darkness",
            "twilight": "permanent twilight near the terminator"}[regime]
    return {"mode": "fixed", "regime": regime, "hours": day_hours if regime == "lit" else 0.0 if regime == "dark" else None,
            "sunrise": None, "sunset": None, "day_hours": day_hours,
            "stellar_elevation_deg": round(elevation, 3), "note": note, "hour_word": note}


def _moon_word(phase: Optional[float]) -> Optional[str]:
    if phase is None:
        return None
    value = float(phase) % 1.0
    for limit, word in MOON_WORDS:
        if value < limit:
            return word
    return "new"


def _phase_for_day(year, day: float) -> float:
    """The blend phase whose calendar day is closest to ``day``."""
    length = float(year.orbit["year_length_days"])
    best, best_gap = 0.0, float("inf")
    for step in range(360):
        phase = step / 360.0
        gap = abs(((year.day_for_phase(phase) - day) + length / 2.0) % length - length / 2.0)
        if gap < best_gap:
            best, best_gap = phase, gap
    return best


_STORM_CACHE: Dict[tuple, Any] = {}


def _storms(world_dir: str):
    """One seeded year of storms, cached on the world's data and sheet stamps."""
    from ..weather_events import weather_events
    from ..weather_route import StormField
    from ..weather_sheet import sheet_path
    parts = []
    for name in (os.path.join(world_dir, "world_data.npz"), sheet_path(world_dir)):
        try:
            parts.append(os.stat(name).st_mtime_ns)
        except OSError:
            parts.append(None)
    key = (os.path.realpath(world_dir), *parts)
    if key not in _STORM_CACHE:
        try:
            _STORM_CACHE[key] = StormField(
                weather_events(world_dir, storms_only=True).get("events") or [])
        except Exception:  # noqa: BLE001 - storms are an extra, never a blocker
            _STORM_CACHE[key] = None
    return _STORM_CACHE[key]


def book_storms(world_dir: str, book: Any, year: Any = None):
    """The storms a scene of a book tied to a campaign meets: the seeded
    storms of that campaign's year (world/living_world.py), the scene's own
    year read as the world calendar numbers it (year 1 is the campaign's
    first), else the year the campaign's clock stands in. None for a book
    tied to no campaign, whose scenes keep the Weather Year panel's year."""
    from ..campaign import find_campaign
    from .storage import _book_dir, _load_manifest
    if not book:
        return None
    try:
        style = _load_manifest(_book_dir(world_dir, book))["style"]
    except (ManuscriptError, OSError):
        return None
    campaign = find_campaign(world_dir, style.get("campaign"))
    if campaign is None:
        return None
    from ..living_world import facts, storm_field
    if year is None:
        clock = campaign["clock"]
        year_index = int(math.floor((float(clock["start_day_of_year"]) + int(clock["day"])) / facts(world_dir).year_days))
    else:
        year_index = int(year) - 1
    return storm_field(world_dir, year_index)


def _describe_day(temperature: float, rain: float, u: float, v: float) -> dict:
    from ..weather_route import _compass
    speed = math.hypot(u, v)
    if rain < 0.08:
        sky, water = ("clear" if speed < 9 else "clear and blustery"), "dry"
    elif rain < 0.3:
        sky, water = "broken cloud", "showers"
    elif rain < 0.6:
        sky, water = "overcast", "rain"
    else:
        sky, water = "low heavy cloud", "heavy rain"
    if water != "dry":
        if temperature <= -2:
            water = water.replace("rain", "snow").replace("showers", "snow showers")
        elif temperature <= 1:
            water = "sleet"
    wind = ("calm" if speed < 2 else "a light breeze" if speed < 5 else "a fresh wind"
            if speed < 9 else "a strong wind" if speed < 14 else "a gale")
    return {"temperature_c": round(temperature, 1), "rain": round(rain, 2), "sky": sky, "water": water,
            "wind_ms": round(speed, 1), "wind": wind, "wind_from": _compass(-u, -v)}


def _seasonal_weather(world: gz._World, lat: float, lon: float, day: float, year_days: float,
                      ahead: int = 3) -> Optional[dict]:
    """Weather from the four saved seasons when a world kept no daily frames."""
    from ..weather_year import season_blend
    seasonal = world.seasonal(lat, lon)
    if not seasonal:
        return None
    order = [season for season in gz.SEASONS if season in seasonal]
    if not order:
        return None

    def describe(at_day: float) -> dict:
        low, high, weight = season_blend(len(order), (at_day % year_days) / year_days)
        a, b = seasonal[order[low]], seasonal[order[high]]

        def blend(key: str, fallback: float = 0.0) -> float:
            x = a.get(key) if a.get(key) is not None else fallback
            y = b.get(key) if b.get(key) is not None else fallback
            return float(x) * (1.0 - weight) + float(y) * weight
        rain = min(1.0, blend("rain_share", 0.25) * 4.0 * 0.5)
        row = _describe_day(blend("temperature_c", 10.0), rain, blend("wind_u"), blend("wind_v"))
        row.update({"day": int(math.floor(at_day)) + 1, "storms": [], "source": "seasons"})
        return row

    today = describe(day)
    today["next"] = [describe(day + offset) for offset in range(1, ahead + 1)]
    return today


def _weather(world_dir: str, lat: float, lon: float, day: float, radius_km: float,
             world: Optional[gz._World] = None, year_days: float = 365.0,
             ahead: int = 3, storms: Any = None) -> Optional[dict]:
    """The day's weather at a place and the ``ahead`` days after it (a
    campaign's Today card reads a week, world/campaign_today.py, with the
    storms of the campaign's own year in ``storms``)."""
    from ..weather_route import _blend_at, _cell, _rain_reference
    from ..weather_year import load_year
    try:
        year = load_year(world_dir)
    except Exception:  # noqa: BLE001 - a world without daily frames falls back to its seasons
        return _seasonal_weather(world, lat, lon, day, year_days, ahead) if world is not None else None
    length = float(year.orbit["year_length_days"])
    row, col = _cell(year, lat, lon)
    reference = _rain_reference(year)
    storms = storms if storms is not None else _storms(world_dir)

    def describe(at_day: float) -> dict:
        phase = _phase_for_day(year, at_day % length)
        u = _blend_at(year, "wind_u", phase, row, col)
        v = _blend_at(year, "wind_v", phase, row, col)
        temperature = _blend_at(year, "temperature", phase, row, col)
        rain = _blend_at(year, "precip_raw", phase, row, col) / reference
        described = _describe_day(temperature, rain, u, v)
        near = storms.near(at_day % length, lat, lon, length, radius_km) if storms else []
        described.update({"day": int(math.floor(at_day)) + 1, "storms": near, "source": "frames"})
        return described

    today = describe(day)
    today["next"] = [describe(day + offset) for offset in range(1, ahead + 1)]
    return today


def _travel(world: gz._World, here: dict, there: dict, mode: str = '', day=None,
            **settings) -> Optional[dict]:
    if here.get("lat") is None or there.get("lat") is None:
        return None
    distance = gz._haversine_km(there["lat"], there["lon"], here["lat"], here["lon"], world.radius_km)
    from .journeys import RouteReader
    measured = RouteReader(world.dir, world).read(there, here, mode, day, **settings)
    solved = measured.get('result') or {}
    drawn = settings.get('drawn')
    estimates = ([{'mode': solved['mode'], 'label': solved['mode_label'], 'days': solved['travel_days']}]
                 if solved else [])
    return {
        "from": {"id": there["id"], "name": there["name"], "kind": there["kind"],
                 "lat": there["lat"], "lon": there["lon"]},
        "distance_km": solved.get('distance_km', round(distance)),
        "bearing": gz._bearing(there["lat"], there["lon"], here["lat"], here["lon"]),
        "estimates": estimates,
        "status": measured['status'], "reason": measured.get('reason', ''),
        # The author's own line, and what it crosses that the party cannot.
        **({"drawn": {"points": drawn, "crossings": (solved.get('drawn') or {}).get('crossings') or []}}
           if drawn else {}),
        "route": measured.get('params'), "grid_note": solved.get('grid_note'), "history": solved.get('history'),
        # A journey into a later year: each year's leg, on its own roads
        # and borders (world/travel.solve_travel_route ``year_legs``).
        "year_legs": [{key: leg[key] for key in ("year", "from_day", "travel_days", "distance_km",
                                                 "border_crossings")}
                      for leg in solved.get('year_legs') or []],
    }


def scene_context(world_dir: str, location: Any, day: Any = None, hour: Any = None,
                  from_location: Any = None, from_day: Any = None, *, mode=None, year=None,
                  from_year=None, from_hour=None, book=None, chapter=None, scene=None,
                  pov=None, chronology=None, journey_from_id=None, profile=None,
                  party_size=None, season=None, history_branch=None, journey_exception=None) -> Dict[str, Any]:
    """Everything the world knows about one place on one day."""
    entry_id = str(location or "").strip()
    if not entry_id:
        raise ManuscriptError("A place is needed")
    index = gz.build_gazetteer_index(world_dir)
    by_id = {row["id"]: row for row in index["entries"]}
    entry = by_id.get(entry_id)
    world = gz._World(world_dir)
    from .scenes import JOURNEY_EXCEPTIONS, journey_settings
    settings = journey_settings({'travel_profile': profile, 'travel_party_size': party_size,
                                 'travel_season': season}, strict=True)
    journey_note = ''
    drawn = None
    if book and chapter and scene:
        from .journeys import book_predecessor
        from .scenes import normalise_scene
        fields = {'location_id': entry_id, 'day': day, 'hour': hour, 'year': year,
                  'travel_mode': mode, 'pov': pov, 'chronology': chronology, 'journey_from_id': journey_from_id,
                  'travel_profile': profile, 'travel_party_size': party_size, 'travel_season': season,
                  'history_branch': history_branch}
        details = {key: value for key, value in fields.items() if value is not None}
        clean = normalise_scene({'id': scene, **details}) or {}
        current, before = book_predecessor(world_dir, book, chapter, scene,
                                          {key: clean[key] for key in details})
        if journey_exception is None:
            journey_exception = current.get('journey_exception')
        mode, year = current.get('travel_mode'), current.get('year')
        history_branch = current.get('history_branch', 'canon')
        settings = journey_settings(current)
        day, hour = current.get('day'), current.get('hour')
        from_location = current.get('journey_from_id') or (before or {}).get('location_id')
        from .scenes import drawn_way
        drawn = drawn_way(current, from_location, entry_id)
        from_day, from_year, from_hour = ((before or {}).get(key) for key in ('day', 'year', 'hour'))
        if current.get('chronology') in ('flashback', 'parallel'):
            from_location = None
            journey_note = f"Declared {current['chronology']}; no journey from presentation order is inferred."
        elif not current.get('pov') and not current.get('journey_from_id'):
            journey_note = 'Choose a viewpoint or an explicit journey origin; no movement between viewpoints is inferred.'
        elif current.get('journey_from_id') and current['journey_from_id'] != (before or {}).get('location_id'):
            from_day = None
            from_year = None
    from ..historical_cache import state_at as HistoricalState
    from ..historical_state import choices
    historical = HistoricalState(world_dir, year, history_branch or 'canon')
    historical_place = historical.place(entry_id) if historical.year is not None else None
    if entry is None and historical_place is not None:
        entry = {'id': f"cities:{historical_place['id']}", 'kind': 'cities', 'kind_label': 'Historical settlement',
                 'name': historical_place['name'], 'lat': historical_place['lat'], 'lon': historical_place['lon']}
    if entry is None:
        raise KeyError(f"No place {entry_id!r} in this world or selected history")
    if historical_place and historical_place.get('name_basis') == 'known':
        entry = {**entry, 'name': historical_place['name']}
    lat, lon = entry.get("lat"), entry.get("lon")
    calendar = world.calendar or {}
    year_days = gz._num(((calendar.get("year") or {}).get("days"))) or gz._num(world.config.get("year_length_days")) or 365.0
    day_number = None
    if day is not None and str(day).strip() != "":
        try:
            day_number = float(day)
        except (TypeError, ValueError) as exc:
            raise ManuscriptError("Day must be a number") from exc
        if day_number < 1 or day_number > year_days:
            raise ManuscriptError(f"Day must be between 1 and {int(year_days)}")
    hour_number = None
    if hour is not None and str(hour).strip() != "":
        try:
            hour_number = float(hour)
        except (TypeError, ValueError) as exc:
            raise ManuscriptError("Hour must be a number") from exc
    out: Dict[str, Any] = {
        "schema_version": 1,
        "entry": {"id": entry["id"], "name": entry["name"], "kind": entry["kind"],
                  "kind_label": entry.get("kind_label"), "subtitle": entry.get("subtitle"),
                  "lat": lat, "lon": lon, "page": entry.get("page")},
        "year_days": year_days,
        "date": None, "daylight": None, "weather": None,
        "place": {}, "people": None, "travel": None, "prose": [],
        "history": historical.metadata, "history_branches": choices(world_dir),
    }
    prose: List[str] = out["prose"]
    planet = world.summary.get("planet") or {}
    tilt = gz.season_tilt(planet, world.config)  # 0-90: a turned-over planet's seasons
    day_hours = gz._num(planet.get("day_length_hours")) or gz._num(world.config.get("day_length_hours")) or 24.0

    illumination = illumination_for_world(world)

    # The date, its season as the locals name it, and the moon. A moonless
    # world's calendar has no months and no phase, so neither appears here.
    if day_number is not None:
        from ..calendar import date_for_day
        date = date_for_day(calendar, day_number - 1) if calendar else {"day_of_year": day_number - 1}
        season = date.get("season")
        southern = lat is not None and lat < 0
        fixed_light = illumination.get("illumination_mode") == "fixed"
        local = {"spring": "autumn", "summer": "winter", "autumn": "spring", "winter": "summer"}.get(season, season) if southern else season
        if fixed_light:
            local = None  # Calendar phase names are not latitude-derived physical seasons.
        label = f"Day {int(day_number)}"
        if "month_index" in date:
            label += f" · month {int(date['month_index']) + 1}, day {int(math.floor(date['day_of_month'])) + 1}"
        out["date"] = {
            "day": int(day_number), "label": label, "season": season, "local_season": local,
            "month_index": date.get("month_index"), "day_of_month": date.get("day_of_month"),
            "moon_phase": date.get("moon_phase"), "moon": _moon_word(date.get("moon_phase")),
            "hour": hour_number, "named": None,
        }
        # The day as the culture whose homeland is nearest writes it, and
        # its festivals (world/calendar_designer.py).
        try:
            from ..calendar_designer import local_date
            named = local_date(world_dir, lat, lon, day_number - 1)
        except (OSError, ValueError, LookupError):
            named = None
        if named:
            out["date"]["named"] = named
            prose.append(f"In the {named['culture'] or 'local'} calendar it is {named['text']}"
                         + (f", the festival of {', '.join(named['festivals'])}." if named["festivals"] else "."))
        if fixed_light and season:
            prose.append(f"The calendar calls this phase {season}, day {int(day_number)} of the year; fixed stellar geometry has no axial light seasons.")
        elif local:
            prose.append(f"It is {local} in {entry['name']}, day {int(day_number)} of the year.")
        if out["date"]["moon"]:
            prose.append(f"The moon is {out['date']['moon']}.")
        # Daylight from the tilt and the day's distance from the spring equinox.
        if lat is not None and (lon is not None or illumination.get("illumination_mode") != "fixed"):
            fixed = fixed_daylight(illumination, lat, lon, day_hours)
            if fixed:
                out["daylight"] = fixed
                prose.append(f"In this fixed illumination scenario, the star stays at a fixed position here: {fixed['note']}, with no daily sunrise or sunset.")
            else:
                hours = daylight_hours(calendar, year_days, tilt, day_hours, lat, day_number)
                noon = day_hours / 2.0
                sunrise = max(0.0, noon - hours / 2.0)
                sunset = min(day_hours, noon + hours / 2.0)
                note = ("the sun does not set" if hours >= day_hours - 0.05 else "the sun does not rise"
                        if hours <= 0.05 else "long light evenings" if hours >= day_hours * 0.7
                        else "short days" if hours <= day_hours * 0.3 else "")
                out["daylight"] = {"hours": round(hours, 1), "sunrise": _fmt_hours(sunrise), "sunset": _fmt_hours(sunset),
                                   "day_hours": day_hours, "note": note}
                if (calendar.get("day") or {}).get("per_turn"):
                    # The sun is up for days on end: no hour of the scene's
                    # own day is its rising or its setting.
                    out["daylight"].update(sunrise=None, sunset=None)
                    if 0.05 < hours < day_hours - 0.05:
                        out["daylight"]["note"] = (f"the sun is up for {round(hours / 24.0, 1)} days of 24 hours "
                                                   "at a time")
                        prose.append(f"Here the sun is up for {round(hours / 24.0, 1)} days of 24 hours, "
                                     f"then down for {round((day_hours - hours) / 24.0, 1)}.")
                    elif note:
                        prose.append(f"This far from the equator, {note} at this time of year.")
                elif 0.05 < hours < day_hours - 0.05:
                    prose.append(f"The sun rises at {_fmt_hours(sunrise)} and sets at {_fmt_hours(sunset)}, {round(hours, 1)} hours of daylight.")
                elif note:
                    prose.append(f"This far from the equator, {note} at this time of year.")
                if hour_number is not None and out["daylight"]["sunrise"] is not None:
                    when = ("before dawn" if hour_number < sunrise - 0.5 else "at dawn" if hour_number < sunrise + 1
                            else "in the morning" if hour_number < noon - 1 else "at midday" if hour_number < noon + 1
                            else "in the afternoon" if hour_number < sunset - 1 else "at dusk" if hour_number < sunset + 0.5
                            else "after dark")
                    out["daylight"]["hour_word"] = when
        # Weather from the seasonal frames.
        if lat is not None:
            weather = _weather(world_dir, lat, lon, day_number - 1, world.radius_km, world, year_days,
                               storms=book_storms(world_dir, book, year))
            out["weather"] = weather
            if weather:
                prose.append(f"{weather['sky'].capitalize()} and {weather['water']}, {weather['temperature_c']} °C, {weather['wind']} from the {weather['wind_from']}.")
                for storm in weather.get("storms") or []:
                    prose.append(f"{(storm.get('name') or storm['kind']).capitalize()} within {storm['distance_km']} km, winds of {storm['wind']} m/s.")

    if day_number is None and lat is not None and lon is not None:
        fixed = fixed_daylight(illumination, lat, lon, day_hours)
        if fixed:
            out["daylight"] = fixed
            prose.append(f"In this fixed illumination scenario, the star stays at a fixed position here: {fixed['note']}, with no daily sunrise or sunset.")

    # The place: biome and climate, from the cell inspector when it answers.
    cell = world.cell(lat, lon) if lat is not None else None
    facts: List[dict] = []
    if cell is not None:
        try:
            for section in gz._climate_sections(world, cell, lat, lon, {}):
                for fact in section.get("facts") or []:
                    if fact.get("label") in ("Climate", "Biome", "Vegetation", "Soil", "Soils", "Mean temperature", "Rain a year", "Prevailing wind", "Ice cover"):
                        facts.append({"label": fact["label"], "value": fact["value"]})
        except Exception:  # noqa: BLE001 - the dossier helpers expect a full world
            facts = []
        biome = ((cell.get("biome") or {}).get("name") if isinstance(cell.get("biome"), dict) else cell.get("biome"))
        if biome and not any(f["label"] == "Biome" for f in facts):
            facts.insert(0, {"label": "Biome", "value": str(biome)})
    seasons = gz._seasons(world, lat, lon, cell) if lat is not None else []
    out["place"] = {"facts": facts, "seasons": seasons}
    if out["date"] and seasons:
        key = {"spring": "spring", "summer": "midsummer", "autumn": "autumn", "winter": "midwinter"}.get(out["date"]["season"])
        season_row = next((row for row in seasons if row["id"] == key), None)
        if season_row and season_row.get("notes"):
            prose.append(f"In {season_row['local_label']} here: {', '.join(season_row['notes'])}.")

    # People: realm, culture, tongue, and a few roots of the local tongue.
    if historical.year is not None:
        known = historical.place_facts(entry_id) if historical.metadata['status'] != 'unavailable' else {}
        out['history']['place'] = known
        out['people'] = {'facts': {'Realm': known.get('realm') or ('Unclaimed territory' if known.get('realm_known') else 'Unknown in this year')},
                         'language': None, 'lexicon': [], 'tongue_id': None, 'realm_id': None}
        prose.append(historical.metadata['note'])
        if known.get('presence') == 'absent':
            prose.append('This settlement did not stand in the selected year.')
        if known.get('realm'):
            from ..calendar_eras import label, load as load_reckoning
            prose.append(f"{entry['name']} lies in {known['realm']} in year "
                         f"{label(load_reckoning(world_dir), historical.year)}.")
    elif entry["kind"] == "cities":
        fid = entry["id"].split(":", 1)[1]
        realm_fid = world.settlement_realms.get(fid)
        section, _related, language = gz._people_section(world, realm_fid)
        if section:
            people = {fact["label"]: fact["value"] for fact in section.get("facts") or [] if fact.get("label")}
            lexicon = gz._lexicon(world, language, 8) if language else []
            out["people"] = {"facts": people, "language": language, "lexicon": lexicon,
                             "tongue_id": f"tongues:{language}" if language else None,
                             "realm_id": f"realms:{realm_fid}" if realm_fid else None}
            def short(value: Any) -> str:
                # "The Loredon — coastal traders" reads as a name only in prose.
                return str(value or "").split(" — ")[0].strip()
            realm_name, culture, tongue = short(people.get("Realm")), short(people.get("Culture")), short(people.get("Tongue"))
            if realm_name or culture or tongue:
                among = f", among {culture}" if culture.lower().startswith("the ") else f", among the {culture}"
                prose.append(f"{entry['name']} lies in {realm_name or 'its realm'}"
                             + (among if culture else "")
                             + (f", who speak {tongue}" if tongue else "") + ".")

    # From the previous scene's place.
    if from_location:
        there = by_id.get(str(from_location).strip())
        if there is None:
            there = next((row for row in historical.entries() if row['id'] == from_location), None)
        if there and (there["id"] != entry["id"] or drawn):
            from .journeys import year_turns
            travel = _travel(world, entry, there, mode or '', from_day if from_day not in (None, '') else day_number,
                             year=from_year if from_year not in (None, '') else year,
                             history_branch=history_branch or 'canon',
                             year_turns=year_turns(from_day, from_year, year, year_days),
                             drawn=drawn, **settings)
            if travel:
                if day_number is not None and from_day not in (None, ""):
                    try:
                        from .journeys import elapsed_days
                        elapsed = elapsed_days({'day': float(from_day), 'hour': from_hour, 'year': None if from_year in (None, '') else float(from_year)},
                                               {'day': day_number, 'hour': hour_number, 'year': None if year in (None, '') else float(year)},
                                               year_days, day_hours)
                    except (TypeError, ValueError):
                        elapsed = None
                    if elapsed is not None:
                        travel["elapsed_days"] = round(elapsed, 1)
                        fastest = min((row["days"] for row in travel["estimates"]), default=None)
                        allowance = .05 if hour_number is not None and from_hour not in (None, '') else 1.0
                        travel["too_far"] = bool(journey_exception not in JOURNEY_EXCEPTIONS
                                                 and fastest is not None and elapsed >= 0 and elapsed + allowance < fastest)
                out["travel"] = travel
                legs = ", ".join(f"{row['days']} days {row['label'].lower()}" for row in travel["estimates"][:3])
                if travel['status'] == 'available':
                    prose.append(f"From {there['name']} the way is {travel['distance_km']} km: {legs}." if drawn else
                                 f"From {there['name']} the route is {travel['distance_km']} km to the {travel['bearing']}: {legs}.")
    out['journey_note'] = journey_note
    return out
