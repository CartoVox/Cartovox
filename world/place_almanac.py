"""A place's almanac: its sun, its moon, its eclipses and its tides for a year.

A scene card gives one day's sunrise; this gives a place its whole year from
the world's own sky, as an almanac would:

* **The sun.** Sunrise, sunset, the hours of daylight and the noon sun's
  height, month by month or week by week, on the world's own clock (a day of
  ``day_length_hours``, local solar time) and from the same declination the
  scene cards read (world/manuscript/scene_context.py ``daylight_hours``), so
  the almanac and a scene never disagree. The equinoxes and solstices fall
  on the calendar's own days (world/calendar.py).
* **The moon.** New, first quarter, full and last quarter through the year,
  from the calendar's month, the one the scene cards, the journeys and the
  weather year count by.
* **Eclipses.** The observatory's own geometry (world/sky_observatory.py):
  each new moon is followed through the hours around it, and the sun's
  eclipse is kept where it reaches this place; each full moon is tested
  against the planet's shadow, and kept when the moon stands above this
  place's horizon.
* **The constellations.** Which of the author's figures stand above this
  place at midnight in the middle of each season, highest first
  (world/sky_lore.py ``tonight``).
* **Tides.** Spring tides follow new and full moon and neaps the quarters;
  the range is the typical coastal range the tide model saved (its spring
  range, the neap a ratio smaller), and the high water comes round every
  semidiurnal period (world/tides.py). It is not a tide table: the hour of
  high water at a harbour depends on its coast, which is not modelled.

Nothing here writes the world.
"""
from __future__ import annotations

import csv
import io
import math
import os
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from .ui_text import Figure, Joined, Text, messages, say

SCHEMA_VERSION = 1
STEPS = ("month", "week")
#: Minutes between looks while following an eclipse through its hours.
ECLIPSE_STEP_MINUTES = 4.0
#: Hours either side of a new moon an eclipse is looked for.
ECLIPSE_WINDOW_HOURS = 14.0
#: Tide quarters whose names the almanac uses for the moon's phases.
PHASES = ((0.0, "new"), (0.25, "first_quarter"), (0.5, "full"), (0.75, "last_quarter"))
PHASE_WORDS = {"new": Text("New moon"), "first_quarter": Text("First quarter"),
               "full": Text("Full moon"), "last_quarter": Text("Last quarter")}
MARK_WORDS = {"spring_equinox": Text("Spring equinox"), "summer_solstice": Text("Summer solstice"),
              "autumn_equinox": Text("Autumn equinox"), "winter_solstice": Text("Winter solstice")}
#: The southern hemisphere's names for the same four days.
SOUTHERN_MARKS = {"spring_equinox": "autumn_equinox", "summer_solstice": "winter_solstice",
                  "autumn_equinox": "spring_equinox", "winter_solstice": "summer_solstice"}
ECLIPSE_WORDS = {"partial": Text("Partial eclipse of the sun"),
                 "annular": Text("Annular eclipse of the sun"),
                 "total": Text("Total eclipse of the sun"),
                 "lunar_partial": Text("Partial eclipse of the moon"),
                 "lunar_total": Text("Total eclipse of the moon")}
#: How far a tide lags the moon's phase before it is at its greatest.
TIDE_LAG_DAYS = 1.5
#: Cells searched around a place for the coast whose tide it reads.
COAST_SEARCH_CELLS = 3
FORMATS = {"csv": "text/csv; charset=utf-8", "svg": "image/svg+xml", "png": "image/png",
           "pdf": "application/pdf"}


def clock(hours: Optional[float]) -> Optional[str]:
    """``h:mm`` on the world's own clock."""
    if hours is None:
        return None
    total = int(round(hours * 60))
    return f"{total // 60}:{total % 60:02d}"


def _declination(calendar: Mapping[str, Any], year_days: float, tilt: float, day_number: float) -> float:
    """The sun's declination in degrees on a 1-based day, as the scene cards read it."""
    from .gazetteer import _num
    from .orbit import effective_obliquity
    spring = next((_num(row.get("starts_on_day")) for row in (calendar.get("seasons") or [])
                   if row.get("id") == "spring"), None)
    if spring is None:
        spring = year_days * 0.25
    return effective_obliquity(tilt) * math.sin(2.0 * math.pi * (day_number - 1 - spring) / year_days)


def sun_on(calendar: Mapping[str, Any], year_days: float, tilt: float, day_hours: float,
           lat: float, day_number: float) -> Dict[str, Any]:
    """Sunrise, sunset, daylight and the noon sun on one 1-based day."""
    from .gazetteer import _daylight_hours
    declination = _declination(calendar, year_days, tilt, day_number)
    hours = _daylight_hours(lat, declination, day_hours)
    noon = day_hours / 2.0
    up = 0.05 < hours < day_hours - 0.05
    return {
        "day": round(day_number, 1),
        "daylight_hours": round(hours, 2),
        "sunrise": clock(noon - hours / 2.0) if up else None,
        "sunset": clock(noon + hours / 2.0) if up else None,
        "noon_altitude_deg": round(90.0 - abs(lat - declination), 1),
        "declination_deg": round(declination, 2),
        "polar": None if up else ("day" if hours >= day_hours - 0.05 else "night"),
    }


def _moon_dates(calendar: Mapping[str, Any], year_days: float) -> List[Dict[str, Any]]:
    """Every quarter of the calendar's moon inside the year."""
    month = calendar.get("month")
    if not month:
        return []
    synodic = float(month["synodic_days"])
    out = []
    cycle = 0
    while cycle * synodic < year_days:
        for share, key in PHASES:
            day = (cycle + share) * synodic
            if day < year_days:
                out.append({"day": round(day + 1, 2), "phase": key, "label": PHASE_WORDS[key]})
        cycle += 1
    return out


def _coast_tide(world_dir: str, lat: float, lon: float,
                field: Optional[np.ndarray] = None) -> Optional[float]:
    """The saved spring tidal range at the coast nearest the place, in m, or None inland.

    ``field``: the saved ``coastal_tidal_range_m`` grid when the caller
    already holds it (world/station_card.py keeps it between clicks)."""
    if field is None:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            if "coastal_tidal_range_m" not in data.files:
                return None
            field = np.asarray(data["coastal_tidal_range_m"], dtype=np.float32)
    height, width = field.shape
    row = min(height - 1, max(0, int((90.0 - lat) / 180.0 * height)))
    col = int((lon + 180.0) / 360.0 * width) % width
    best, best_distance = None, None
    for dr in range(-COAST_SEARCH_CELLS, COAST_SEARCH_CELLS + 1):
        for dc in range(-COAST_SEARCH_CELLS, COAST_SEARCH_CELLS + 1):
            r, c = row + dr, (col + dc) % width
            if not 0 <= r < height:
                continue
            value = float(field[r, c])
            if not (math.isfinite(value) and value > 0.0):
                continue
            distance = dr * dr + dc * dc
            if best_distance is None or distance < best_distance:
                best, best_distance = value, distance
    return best


def _tides(world_dir: str, cfg: Any, lat: float, lon: float, moons: List[Dict[str, Any]]
           ) -> Dict[str, Any]:
    """Spring and neap days, the range at the nearest coast, and the tide's rhythm."""
    from .tides import semidiurnal_period_hours
    from .weather_year import _spring_to_neap
    period = semidiurnal_period_hours(float(cfg.day_length_hours), float(cfg.moon_orbital_period_days),
                                      float(cfg.moon_mass_lunar), cfg)
    spring_range = _coast_tide(world_dir, lat, lon)
    ratio = _spring_to_neap(world_dir) or None
    rows = []
    for moon in moons:
        kind = "spring" if moon["phase"] in ("new", "full") else "neap"
        rows.append({"day": round(moon["day"] + TIDE_LAG_DAYS, 1), "kind": kind,
                     "label": Text("Spring tides") if kind == "spring" else Text("Neap tides")})
    out: Dict[str, Any] = {
        "high_water_every_hours": round(period, 2) if math.isfinite(period) else None,
        "later_each_day_minutes": (round((2.0 * period - float(cfg.day_length_hours)) * 60.0)
                                   if math.isfinite(period) else None),
        "spring_range_m": round(spring_range, 2) if spring_range is not None else None,
        "neap_range_m": (round(spring_range / ratio, 2)
                         if spring_range is not None and ratio else None),
        "dates": rows,
    }
    if spring_range is None:
        out["note"] = Text("No coast within reach of this place has a saved tide; the dates hold "
                           "for the nearest shore.")
    else:
        out["note"] = Text("A typical range from the tide model, not a tide table: the hour of "
                           "high water at a harbour depends on a coast that is not modelled.")
    return out


def _eclipses(world_dir: str, lat: float, lon: float) -> Dict[str, Any]:
    """Eclipses of the sun seen here and of the moon with the moon up here, in a year."""
    from .config import rotation_sign
    from .sky_observatory import (SUN_RADIUS_KM, _saved_sky, _star_direction, bodies,
                                  eclipse_class, unit)
    cfg, setup = _saved_sky(world_dir)
    if cfg.illumination_mode == "fixed":
        return {"available": False, "events": [],
                "note": Text("The star never moves over this world, so eclipses are not followed "
                             "here; the Sky observatory shows them.")}
    if not cfg.moon_mass_lunar or cfg.moon_mass_lunar <= 0:
        return {"available": True, "events": [], "note": Text("This world has no moon to eclipse its sun.")}
    year = float(cfg.year_length_days)
    star_radius = float(setup["star_radius_solar"]) * SUN_RADIUS_KM
    moon_radius = float(setup["primary_radius_km"])
    observer = unit(lat, lon) * float(cfg.radius_km)
    up = observer / float(cfg.radius_km)
    sign = rotation_sign(cfg)

    def elongation(day: float) -> float:
        sun, _dist, moons, *_rest = bodies(cfg, setup, day)
        moon = moons[0]["position"]
        moon = moon / np.linalg.norm(moon)
        return math.degrees(math.acos(float(np.clip(np.dot(sun, moon), -1.0, 1.0))))

    def local_hour(day: float) -> float:
        return ((day % 1.0) + sign * lon / 360.0) % 1.0 * float(cfg.day_length_hours)

    # Conjunctions and oppositions: the moon's elongation at its least and
    # greatest, found on a coarse walk and refined.
    step = 0.1
    samples = np.arange(0.0, year + step, step)
    values = np.array([elongation(day) for day in samples])
    events = []
    for index in range(1, len(samples) - 1):
        low = values[index] <= values[index - 1] and values[index] < values[index + 1]
        high = values[index] >= values[index - 1] and values[index] > values[index + 1]
        if not (low or high):
            continue
        a, b = samples[index - 1], samples[index + 1]
        for _ in range(30):
            m1, m2 = a + (b - a) / 3.0, b - (b - a) / 3.0
            worse = (elongation(m1) > elongation(m2)) if low else (elongation(m1) < elongation(m2))
            if worse:
                a = m1
            else:
                b = m2
        moment = (a + b) / 2.0
        if moment >= year:
            continue
        if low:
            found = _solar_eclipse(cfg, setup, moment, observer, star_radius, moon_radius,
                                   bodies, _star_direction, eclipse_class)
            if found:
                kind, at = found
                events.append({"day": round(float(at) + 1, 2), "kind": kind, "label": ECLIPSE_WORDS[kind],
                               "local_time": clock(local_hour(at))})
        else:
            sun, dist, moons, *_rest = bodies(cfg, setup, moment)
            pos = moons[0]["position"]
            shadow = np.linalg.norm(pos - np.dot(pos, sun) * sun)
            umbra = max(0.0, float(cfg.radius_km) - np.linalg.norm(pos) * (star_radius - float(cfg.radius_km)) / dist)
            if np.dot(pos, sun) >= 0 or shadow >= umbra + moon_radius:
                continue
            theta, _sun_geo = _star_direction(cfg, sun, moment % 1.0)
            from .sky_observatory import rz
            local = rz(pos, -theta) - observer
            if float(np.dot(local, up)) <= 0:
                continue
            kind = "lunar_total" if shadow + moon_radius < umbra else "lunar_partial"
            events.append({"day": round(float(moment) + 1, 2), "kind": kind, "label": ECLIPSE_WORDS[kind],
                           "local_time": clock(local_hour(moment))})
    note = Text("From the Sky observatory's circular, geometric orbits: no refraction, and the "
                "moon's nodes do not move.")
    return {"available": True, "events": events, "note": note}


def _solar_eclipse(cfg, setup, moment, observer, star_radius, moon_radius, bodies,
                   star_direction, eclipse_class):
    """The greatest eclipse of the sun this place sees near a new moon, or None."""
    from .sky_observatory import rz
    steps = int(2 * ECLIPSE_WINDOW_HOURS * 60 / ECLIPSE_STEP_MINUTES) + 1
    span = ECLIPSE_WINDOW_HOURS / float(cfg.day_length_hours)
    best, best_at = 0, None
    for offset in np.linspace(-span, span, steps):
        day = moment + float(offset)
        sun, dist, moons, *_rest = bodies(cfg, setup, day)
        theta, sun_geo = star_direction(cfg, sun, day % 1.0)
        pos = rz(moons[0]["position"], -theta)
        code = int(eclipse_class(observer, sun_geo * dist, star_radius, pos, moon_radius))
        if code > best:
            best, best_at = code, day
    if not best:
        return None
    return ("partial", "annular", "total")[best - 1], best_at


def almanac(world_dir: str, lat: Any, lon: Any, *, step: str = "month",
            name: Optional[str] = None) -> Dict[str, Any]:
    """A place's year of sun, moon, eclipses and tides."""
    from .climograph import month_spans, _place_name
    from .config import load_saved_config
    from .gazetteer import _World, season_tilt
    from .manifest import read_json

    lat, lon = float(lat), float(lon)
    if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90:
        raise ValueError("A place needs a latitude from -90 to 90 and a finite longitude")
    lon = ((lon + 180.0) % 360.0) - 180.0
    if step not in STEPS:
        raise ValueError("An almanac goes month by month or week by week")
    # A flat world's sun rides over its plane: its own almanac
    # (world/flat_almanac.py), in this one's shape.
    from .flat_almanac import almanac as flat_almanac, is_flat
    if is_flat(world_dir):
        return flat_almanac(world_dir, lat, lon, step=step, name=name)
    world = _World(world_dir)
    calendar = world.calendar or {}
    if not calendar:
        raise LookupError("This world has no saved orbit to keep an almanac by")
    cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    slow = bool((calendar.get("day") or {}).get("per_turn"))
    if slow:
        # A year of sunrises goes by turns of the planet, not by the days of
        # 24 hours its people count (world/calendar.py ``counted_calendar``).
        from .calendar import turn_calendar
        calendar = turn_calendar(world_dir, cfg)
    year_days = float(calendar["year"]["days"])
    day_hours = float(calendar["day"]["hours"])
    tilt = season_tilt(world.summary.get("planet") or {}, world.config)
    from .manuscript.scene_context import illumination_for_world
    fixed = illumination_for_world(world).get("illumination_mode") == "fixed"
    # A disc's sun rides over its climate's latitudes, not its hidden
    # globe's (world/disc_shape.py climate_lat_deg): the sun's year at a
    # place on it is the year at that latitude, and past a warm ring the
    # seasons are turned round. Under a sun standing over the hub it is
    # always day, the sun as high as the climate latitude says.
    from .disc_shape import climate_lat_deg, is_disc
    disc_world = is_disc(cfg)
    sun_lat = float(climate_lat_deg(lat, cfg)) if disc_world else lat

    if step == "month":
        spans = month_spans(year_days, calendar)
        length = spans["days"]
    else:
        week = calendar.get("week") or {}
        length = float(week.get("whole_days") or 7)
    rows = []
    start = 0.0
    while start < year_days - 1e-6:
        middle = min(start + length / 2.0, year_days)
        row = sun_on(calendar, year_days, tilt, day_hours, sun_lat, middle + 1)
        row["first_day"] = round(start + 1, 1)
        row["index"] = len(rows)
        row["label"] = str(len(rows) + 1)
        rows.append(row)
        start += length
    if fixed:
        for row in rows:
            row.update(sunrise=None, sunset=None, polar=None)
            if disc_world:
                row.update(daylight_hours=round(day_hours, 2),
                           noon_altitude_deg=round(sun_lat, 1))

    # Rings and a second star (world/planetary_system.py): when the ring
    # hides the sun here, and when the second sun rises and sets.
    system_notes = []
    if not fixed and not disc_world:
        system_notes = _system_rows(cfg, calendar, rows, year_days, tilt, day_hours, lat)

    from .planet_ring import light_for_sheet, physics_summary
    paired_light = light_for_sheet(world_dir)
    paired_meta = None
    if paired_light:
        lat_rad = math.radians(lat)
        peak_shadow = 0.0
        for row in rows:
            phase = 0.25 + (row["day"] - 1) / year_days
            info = paired_light.planet_shadow_spans(lat_rad, phase, day_hours)
            row["shadow_hours"] = info["shadow_hours"]
            if info["shadow_hours"] > peak_shadow:
                peak_shadow = info["shadow_hours"]
            if info["spans_hours"]:
                row["ring_shadow"] = {
                    "spans": [[clock(a), clock(b)] for a, b in info["spans_hours"]],
                    "spans_hours": info["spans_hours"],
                    "sunlight_lost": info["sunlight_lost"],
                }
        phys = physics_summary(paired_light.system)
        s_star = float(getattr(cfg, "stellar_irradiance_wm2", 1361.0) or 1361.0)
        local_ringshine = float(paired_light.ringshine_at(lat_rad)) * s_star
        paired_meta = {
            **phys,
            "body": "planet",
            "peak_shadow_hours": round(peak_shadow, 2),
            "local_ringshine_wm2": round(local_ringshine, 2),
        }
        if peak_shadow >= 0.05:
            system_notes.append(Text(
                "The {ring} ring shades this latitude up to {peak} h per day across the seasons. "
                "Ringshine lights the night ({shine} W/m² here).",
                ring=phys["ring_name"],
                peak=f"{peak_shadow:.1f}",
                shine=f"{local_ringshine:.1f}",
            ))
        elif local_ringshine > 0.05:
            system_notes.append(Text(
                "The {ring} ring arches across the sky without shading the sun at this latitude. "
                "Ringshine lights the night ({shine} W/m² here).",
                ring=phys["ring_name"],
                shine=f"{local_ringshine:.1f}",
            ))
        else:
            system_notes.append(Text(
                "The {ring} ring lies below the horizon at this latitude.",
                ring=phys["ring_name"],
            ))
    southern = sun_lat < 0
    marks = []
    for mark in calendar.get("marks") or []:
        key = SOUTHERN_MARKS[mark["id"]] if southern and mark["id"] in SOUTHERN_MARKS else mark["id"]
        sun = sun_on(calendar, year_days, tilt, day_hours, sun_lat, float(mark["day_of_year"]) + 1)
        if fixed and disc_world:
            sun["daylight_hours"] = round(day_hours, 2)
        marks.append({"day": round(float(mark["day_of_year"]) + 1, 1), "id": key,
                      "label": MARK_WORDS.get(key, mark.get("label")),
                      "daylight_hours": sun["daylight_hours"]})
    moons = _moon_dates(calendar, year_days)
    lengths = [row["daylight_hours"] for row in rows]
    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "available": True,
        "place": {"name": _place_name(world_dir, lat, lon, name), "lat": round(lat, 4),
                  "lon": round(lon, 4)},
        "step": step, "year_days": round(year_days, 2), "day_hours": round(day_hours, 3),
        "fixed_light": fixed,
        "rows": rows, "seasons": marks, "moon": moons,
        "daylight": {"longest_hours": max(lengths), "shortest_hours": min(lengths)},
        "eclipses": _eclipses(world_dir, lat, lon),
        "tides": _tides(world_dir, cfg, lat, lon, moons) if moons else None,
        "sky": _night_sky(world_dir, lat),
        "sky_events": [] if fixed or disc_world else _sky_events(world_dir),
    }
    if paired_meta is not None:
        out["planet_ring"] = paired_meta
    notes = [Text("Times are local solar time on this world's {hours}-hour clock; noon is "
                  "{noon}.", hours=f"{day_hours:g}", noon=clock(day_hours / 2.0))]
    if slow:
        notes.append(Text("A day here is one turn of the world; its calendar counts days of 24 hours instead."))
    if fixed and disc_world:
        notes.append(Text("The sun stands over the hub: it never sets on the disc, and stands "
                          "lower toward the rim."))
    elif fixed:
        notes.append(Text("The star never moves over this world: there is no sunrise or sunset "
                          "anywhere, and daylight here is the same every day."))
    elif disc_world:
        notes.append(Text("The sun circles over the disc: its days here are those of the "
                          "climate this ring has, read on the disc, not its hidden globe."))
    if disc_world:
        from .disc_worlds import disc_of, hub_of
        disc = disc_of(world_dir)
        if disc is not None:
            out["place"]["disc"] = hub_of(disc, lat, lon)
            # A two-sided disc (world/disc_faces.py): the almanac says which
            # face the place is on; the other face's day is its night.
            face = out["place"]["disc"].get("face")
            if face:
                out["place"]["face"] = face
                notes.append(Text("This place is on the back of the disc: its noon is the front's "
                                  "midnight and its summer the front's winter.") if face == "back"
                             else Text("This place is on the front of the disc: its noon is the "
                                       "back's midnight and its summer the back's winter."))
    if not moons:
        notes.append(Text("This world has no moon's phases to keep, so no spring or neap tides."))
    notes.extend(system_notes)
    out["note"] = Joined(notes, " ")
    out["i18n"] = messages(out, ("note",))
    return out


def _system_rows(cfg, calendar: Mapping[str, Any], rows: List[Dict[str, Any]], year_days: float,
                 tilt: float, day_hours: float, lat: float) -> List[Text]:
    """Each row's ring shadow and second sun, and the notes that say them.

    The sun's place on the ecliptic follows the declination the rows read
    (``_declination``): a quarter of the year from the spring equinox is the
    solstice.
    """
    from .gazetteer import _num
    from .planetary_system import (binary_reading, rings, second_sun_times, shadow_hours,
                                   star_system, suns_from_planet)
    spec = rings(cfg)
    mode = star_system(cfg)
    if spec is None and mode == "single":
        return []
    spring = next((_num(row.get("starts_on_day")) for row in (calendar.get("seasons") or [])
                   if row.get("id") == "spring"), None)
    if spring is None:
        spring = year_days * 0.25
    eps = math.radians(tilt)

    def equatorial(longitude):
        return (math.degrees(math.asin(math.sin(eps) * math.sin(longitude))),
                math.atan2(math.cos(eps) * math.sin(longitude), math.cos(longitude)))

    notes: List[Text] = []
    lost = 0.0
    for row in rows:
        longitude = 2.0 * math.pi * (row["day"] - 1 - spring) / year_days
        if spec is not None:
            shade = shadow_hours(lat, row["declination_deg"], spec, day_hours, longitude, tilt)
            if shade["spans_hours"]:
                row["ring_shadow"] = {
                    "spans": [[clock(a), clock(b)] for a, b in shade["spans_hours"]],
                    "spans_hours": shade["spans_hours"],
                    "sunlight_lost": shade["sunlight_lost"]}
                lost = max(lost, shade["sunlight_lost"])
        if mode != "single":
            sun_ra = equatorial(longitude)[1]
            second = suns_from_planet(cfg, longitude, row["day"] - 1,
                                      float(cfg.orbital_distance_au))[1]
            star_longitude = math.atan2(second["direction"][1], second["direction"][0])
            star_dec, star_ra = equatorial(star_longitude)
            times = second_sun_times(lat, row["declination_deg"], sun_ra, star_dec, star_ra, day_hours)
            if times.get("always_up"):
                row["second_sun"] = {"always_up": True}
            elif times.get("never_up"):
                row["second_sun"] = {"sunrise": None, "sunset": None}
            else:
                row["second_sun"] = {"sunrise": clock(times["rise_hours"]), "sunset": clock(times["set_hours"]),
                                     "rise_hours": times["rise_hours"], "set_hours": times["set_hours"]}
    if spec is not None:
        notes.append(Text("The rings' shadow crosses this sky on the shaded days, taking up to "
                          "{share}% of a day's sunlight here.", share=round(lost * 100.0))
                     if lost > 0 else
                     Text("The rings never hide the sun from here: their shadow falls on other "
                          "latitudes."))
    reading = binary_reading(cfg)
    if mode == "circumbinary" and reading["eclipses"]["every_local_days"]:
        notes.append(Text("The second sun rises and sets close beside the first; if the planet "
                          "orbits in their plane, one hides the other every {days} days for about "
                          "{hours} hours.", days=reading["eclipses"]["every_local_days"],
                          hours=reading["eclipses"]["hours"]))
    elif mode == "companion":
        notes.append(Text("The second sun is the far companion: a point of light that rises with "
                          "the sun in one season and at sunset in the other."))
    return notes


def _sky_events(world_dir: str) -> List[Dict[str, Any]]:
    """The sibling planets' and companion star's year (world/planetary_system.py
    orrery): conjunctions, oppositions and retrograde loops. None without them."""
    from .planetary_system import orrery, star_system
    from .sky_observatory import _saved_sky
    try:
        cfg, setup = _saved_sky(world_dir)
        if not setup.get("planets") and star_system(cfg) != "companion":
            return []
        return orrery(cfg, setup)["events"]
    except Exception:  # noqa: BLE001 - a sky that cannot be read leaves the rest of the almanac
        return []


def _night_sky(world_dir: str, lat: float) -> List[Dict[str, Any]]:
    """The constellations up at midnight in each season here; none when the
    world's sky cannot be read, or its star never moves."""
    from .sky_lore import tonight
    try:
        return tonight(world_dir, lat)
    except Exception:  # noqa: BLE001 - a sky that cannot be read leaves the rest of the almanac
        return []


def table_csv(book: Mapping[str, Any], language: str = "en") -> bytes:
    """The almanac as CSV: the sun's rows, then the year's dated events."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["row", "first day", "daylight hours", "sunrise", "sunset",
                     "noon sun altitude", "polar"])
    for row in book["rows"]:
        writer.writerow([row["label"], row["first_day"], row["daylight_hours"],
                         row["sunrise"] or "", row["sunset"] or "", row["noon_altitude_deg"],
                         row["polar"] or ""])
    writer.writerow([])
    writer.writerow(["day", "event", "local time"])
    events = [(m["day"], say(m["label"], language), "") for m in book["seasons"]]
    events += [(m["day"], say(m["label"], language), "") for m in book["moon"]]
    events += [(e["day"], say(e["label"], language), e.get("local_time") or "")
               for e in (book.get("eclipses") or {}).get("events") or []]
    if book.get("tides"):
        events += [(t["day"], say(t["label"], language), "") for t in book["tides"]["dates"]]
    events += [(e["day"], say(e["label"], language), "") for e in book.get("sky_events") or []]
    for day, label, when in sorted(events, key=lambda row: row[0]):
        writer.writerow([day, label, when])
    if book.get("sky"):
        writer.writerow([])
        writer.writerow(["season", "day", "constellations up at midnight"])
        for season in book["sky"]:
            writer.writerow([say(season["label"], language), season["day"],
                             "; ".join(row["name"] for row in season["constellations"])])
    return buffer.getvalue().encode("utf-8")


def draw(book: Mapping[str, Any], fmt: str = "svg", *, language: str = "en",
         dpi: float = 200.0) -> bytes:
    """The year's daylight as a printable chart: sunrise and sunset through
    the year, the night shaded, the moon's quarters and the eclipses marked."""
    from .climograph import INK, figure_bytes, new_figure, plain

    rows = book["rows"]
    day_hours = float(book["day_hours"])
    figure = new_figure(6.4, 4.2)
    axes = figure.add_axes((0.1, 0.16, 0.86, 0.66))
    # The year goes round: the last row stands again before day 1 and the
    # first after the year's end, so the band reaches both edges.
    year = float(book["year_days"])
    ring = [dict(rows[-1], day=rows[-1]["day"] - year)] + list(rows) + [dict(rows[0], day=rows[0]["day"] + year)]
    days = [row["day"] for row in ring]
    noon = day_hours / 2.0
    rise = [noon - row["daylight_hours"] / 2.0 for row in ring]
    set_ = [noon + row["daylight_hours"] / 2.0 for row in ring]
    axes.set_facecolor("#1f2a44")
    daylight = axes.fill_between(days, rise, set_, color="#f6e7b0", linewidth=0, zorder=1)
    axes.plot(days, rise, color="#c98a1b", linewidth=1.2, zorder=2)
    axes.plot(days, set_, color="#c98a1b", linewidth=1.2, zorder=2)
    # The rings' shadow: the hours the sun is up behind them, each row's
    # span of days wide (world/planetary_system.py shadow_hours).
    from matplotlib.patches import Rectangle
    shaded = False
    for index, row in enumerate(rows):
        shade = row.get("ring_shadow")
        if not shade:
            continue
        nxt = rows[index + 1]["day"] if index + 1 < len(rows) else year + rows[0]["day"]
        prev = rows[index - 1]["day"] if index else rows[-1]["day"] - year
        left, right = (prev + row["day"]) / 2.0, (row["day"] + nxt) / 2.0
        for start, end in shade["spans_hours"]:
            patch = axes.add_patch(Rectangle((left, start), right - left, end - start,
                                             facecolor="#7d7f8c", edgecolor="none", alpha=0.55,
                                             zorder=1.5))
            # Only where the sun is up: the daylight band clips it.
            patch.set_clip_path(daylight.get_paths()[0], transform=axes.transData)
        shaded = True
    # The second sun's rising and setting, dashed; a break where it wraps
    # past midnight.
    second = [row.get("second_sun") or {} for row in ring]
    if any("rise_hours" in row for row in second):
        for key in ("rise_hours", "set_hours"):
            values = [row.get(key, float("nan")) for row in second]
            for i in range(1, len(values)):
                if abs(values[i] - values[i - 1]) > day_hours / 2.0:
                    values[i - 1] = float("nan")
            axes.plot(days, values, color="#6a8fc9", linewidth=1.0, linestyle=(0, (4, 2)), zorder=2.5)
    for mark in book["seasons"]:
        axes.axvline(mark["day"], color="#8a8a8a", linewidth=0.6, linestyle=(0, (3, 3)), zorder=2)
    ring_sys = book.get("ring_system") or {}
    syzygy_days = list(ring_sys.get("syzygy_dates") or [])
    for syz_day in syzygy_days:
        axes.axvline(syz_day, color="#d49b27", linewidth=1.1, linestyle=(0, (4, 2)), zorder=2.6)
    for moon in book["moon"]:
        if moon["phase"] in ("new", "full"):
            axes.scatter([moon["day"]], [day_hours * 0.97], s=14, zorder=3,
                         color="#f4f4f4" if moon["phase"] == "full" else "#1f2a44",
                         edgecolors="#f4f4f4", linewidths=0.6)
    for event in (book.get("eclipses") or {}).get("events") or []:
        axes.scatter([event["day"]], [day_hours * 0.03], s=26, marker="*", color="#e0503a", zorder=3)
    axes.set_xlim(1, book["year_days"] + 1)
    axes.set_ylim(0, day_hours)
    ticks = [0, day_hours / 4, day_hours / 2, 3 * day_hours / 4, day_hours]
    axes.set_yticks(ticks)
    axes.set_yticklabels([clock(t) for t in ticks], fontsize=7.5, color=INK)
    axes.tick_params(axis="x", labelsize=7.5, colors=INK)
    axes.set_xlabel(say(Text("Day of the year"), language), fontsize=8, color=INK)
    place = book["place"]
    figure.text(0.1, 0.92, plain(say(Text("Almanac of {place}", place=place["name"]), language)),
                fontsize=11, color=INK, weight="bold")
    light = book["daylight"]
    figure.text(0.1, 0.865, say(Text("Daylight from {short} to {long} hours · dashed lines are "
                                     "the equinoxes and solstices",
                                     short=Figure(light['shortest_hours'], ".1f"),
                                     long=Figure(light['longest_hours'], ".1f")), language),
                fontsize=8, color="#555555")
    figure.text(0.1, 0.04, say(Text("Pale: the sun is up. Dots at the top: new and full moons. "
                                    "Stars at the foot: eclipses seen from here."), language),
                fontsize=6.5, color="#666666")
    extra = []
    if shaded:
        is_ring_eclipse = (book.get("planet_ring") or {}).get("body") == "ring"
        extra.append(say(Text("Grey: the sun eclipsed by the planet." if is_ring_eclipse
                              else "Grey: the sun hidden behind the rings."), language))
    if syzygy_days:
        extra.append(say(Text("Gold dashed: system syzygy."), language))
    if any("rise_hours" in row for row in second):
        extra.append(say(Text("Dashed blue: the second sun's rising and setting."), language))
    if extra:
        figure.text(0.1, 0.015, " ".join(extra), fontsize=6.5, color="#666666")
    return figure_bytes(figure, fmt, dpi)
