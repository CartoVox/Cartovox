"""One day across every calendar, and the sky over a character's birth.

A world with several cultures keeps several calendars (world/calendar_designer.py)
laid on one year (world/calendar.py). An author writing "the third of
Hearthmoon, 412" needs to know what the river people called that day, and
what was in the sky that night. This answers both from the world's own
astronomy, the same each time:

* **Converting a date.** A day written in any calendar (or the world's own
  reckoning, year and day counted from the northern spring equinox of year
  one, as the Manuscript's scenes and the campaign clock count) is turned
  into the world's absolute day, and from there into every other calendar,
  with its festivals, the season, every moon's phase, the eclipses of that
  day and what the Orrery's planets are doing (world/planetary_system.py):
  in conjunction with the sun or one another, at opposition, or turned back
  in a retrograde loop.
* **A natal sky.** For a character page with a Born date and a home (or a
  birthplace given here), the sky at the birth: the sun, the moons with
  their phases, the second sun and the Orrery's planets placed along the
  ecliptic; the ecliptic point rising in the east (the ascendant) and the
  constellation rising with it; and the figures the sun and moon stood in.
  :func:`wheel_svg` and :func:`wheel_pdf` draw it as an engraved wheel.

Nothing here writes anything. The sky is the Sky & planet explorer's
geometry (world/sky_observatory.py): circular moon orbits, the climate's
own orbit, the author's catalogue of stars and figures.
"""
from __future__ import annotations

import html
import io
import math
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .ui_text import Joined, Text

WORLD_CALENDAR = "world"
#: The widest years a conversion reaches either side of an era's first.
MAX_YEARS = 100_000
#: Samples a day is checked at for eclipses.
ECLIPSE_STEPS = 96
#: Bodies within this many degrees of the sun are lost in its glare; two
#: planets this close are in conjunction (the Orrery's own rule).
SUN_GLARE_DEG = 3.0
#: Aspects drawn on the wheel: angle and orb, degrees.
ASPECTS = (("conjunction", 0.0, 8.0), ("opposition", 180.0, 8.0),
           ("trine", 120.0, 6.0), ("square", 90.0, 6.0))
PHASES = ((0.03, "new moon"), (0.35, "crescent"), (0.65, "quarter"), (0.97, "gibbous"), (1.01, "full moon"))
SOUTHERN = {"winter": "summer", "summer": "winter", "spring": "autumn", "autumn": "spring"}
SEASON_WORDS = {"spring": Text("spring"), "summer": Text("summer"), "autumn": Text("autumn"),
                "winter": Text("winter")}


# ---------------------------------------------------------------------------
# The calendars
# ---------------------------------------------------------------------------

def _world(world_dir: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """The world's derived calendar and every culture's calendar."""
    from .calendar_designer import list_calendars, world_calendar
    world_cal = world_calendar(world_dir)
    if not world_cal:
        raise LookupError(Text("This world has no saved orbit to keep a calendar by"))
    return world_cal, list_calendars(world_dir)["calendars"]


def _design(calendars: Sequence[Mapping[str, Any]], calendar_id: Any) -> Optional[Mapping[str, Any]]:
    wanted = str(calendar_id or "").strip()
    return next((row for row in calendars if str(row.get("id")) == wanted), None)


def _month_rows(design: Mapping[str, Any], world_cal: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """A calendar's months as a picker lists them: each month, then the
    days outside the months or the leap month where the calendar has them."""
    from .calendar_designer import _month_name, _shape, leap_month
    shape = _shape(design, world_cal)
    leap = leap_month(design, shape)
    rows = []
    for index in range(shape["months"]):
        last = index == shape["months"] - 1
        span = shape["month_days"] if not last or shape["rule"] == "outside_days" \
            else shape["year_days"] - index * shape["month_days"]
        rows.append({"value": str(index), "name": _month_name(design.get("months") or [], index),
                     "days": int(math.ceil(span - 1e-9))})
        if leap and index == leap["after"]:
            rows.append({"value": "leap", "name": leap["name"], "days": leap["days"],
                         "every": leap["every"]})
    if not leap and shape["rule"] == "outside_days" and shape["outside_days"]:
        name = str((design.get("intercalation") or {}).get("name") or "").strip()
        rows.append({"value": "outside", "name": name or Text("Days outside"),
                     "days": int(shape["outside_days"]) + (1 if shape["leap_fraction"] > 0 else 0)})
    return rows


def calendars(world_dir: str) -> Dict[str, Any]:
    """The calendars a date can be written in, with their months, for the
    converter's pickers: the world's own reckoning first."""
    world_cal, designs = _world(world_dir)
    year = float(world_cal["year"]["days"])
    out = [{"id": WORLD_CALENDAR, "name": Text("World reckoning"), "first_year": 1,
            "months": [{"value": "day", "name": Text("Day of the year"), "days": int(math.ceil(year))}]}]
    for design in designs:
        era = design.get("era") or {}
        out.append({"id": str(design.get("id")), "name": design.get("name") or design.get("culture_name") or "",
                    "culture": design.get("culture_name") or "",
                    "era": str(era.get("name") or ""), "era_short": str(era.get("short") or ""),
                    "first_year": int(era.get("start_year", 1)),
                    "months": _month_rows(design, world_cal)})
    return {"calendars": out, "year_days": year, "day_hours": float(world_cal["day"]["hours"]),
            "flat_world": bool(world_cal.get("flat_world"))}


def _whole(value: Any, what: Text, low: int, high: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(Text("{what} must be a whole number.", what=what)) from None
    if not low <= number <= high:
        raise ValueError(Text("{what} must be between {low} and {high}.", what=what, low=low, high=high))
    return number


def to_absolute(world_cal: Mapping[str, Any], design: Optional[Mapping[str, Any]],
                year: Any, month: Any, day: Any) -> float:
    """The world's absolute day (from the northern spring equinox of year
    one) at the middle of a day written in ``design`` (None for the world's
    own reckoning, where ``month`` is unused and ``day`` the day of the year).

    ValueError for a day the calendar does not have."""
    from .calendar_designer import _is_leap, _shape, civil_date, civil_year_start, leap_month
    year_days = float(world_cal["year"]["days"])
    if design is None:
        number = _whole(year, Text("The year"), -MAX_YEARS, MAX_YEARS)
        whole = int(math.ceil(year_days))
        dom = _whole(day, Text("The day"), 1, whole)
        absolute = (number - 1) * year_days + dom - 0.5
        if absolute - (number - 1) * year_days >= year_days:
            raise ValueError(Text("Year {year} has {count} days.", year=number, count=whole))
        return absolute
    shape = _shape(design, world_cal)
    leap = leap_month(design, shape)
    start = int((design.get("era") or {}).get("start_year", 1))
    number = _whole(year, Text("The year"), start - MAX_YEARS, start + MAX_YEARS)
    dom = _whole(day, Text("The day"), 1, 400)
    begin = civil_year_start(design, world_cal, number - start)
    length, count = float(shape["month_days"]), int(shape["months"])
    which = str(month if month is not None else "").strip()
    if which == "leap":
        if not leap or not _is_leap(number, leap["every"]):
            raise ValueError(Text("{year} is not a leap year in this calendar.", year=number))
        offset = (leap["after"] + 1) * length + dom - 1
    elif which == "outside":
        offset = count * length + dom - 1
    else:
        index = _whole(which, Text("The month"), 0, count - 1)
        offset = index * length + dom - 1
        if leap and _is_leap(number, leap["every"]) and index > leap["after"]:
            offset += leap["days"]
    absolute = begin + offset + 0.5
    got = civil_date(design, world_cal, absolute)
    expected_month = None if which in ("leap", "outside") else int(which)
    if (got.get("year") != number or got.get("day_of_month") != dom
            or got.get("month_index") != expected_month
            or bool(got.get("leap_month")) != (which == "leap")):
        raise ValueError(Text("That day is not in this calendar's year {year}.", year=number))
    return absolute


def world_date(world_cal: Mapping[str, Any], absolute: float) -> Dict[str, Any]:
    """A day in the world's own reckoning: year and day of the year, both
    counted from one."""
    year_days = float(world_cal["year"]["days"])
    index = math.floor(absolute / year_days) if year_days > 0 else 0
    day = int(math.floor(absolute - index * year_days)) + 1
    return {"calendar": WORLD_CALENDAR, "culture": Text("World reckoning"), "year": index + 1, "day": day,
            "text": Text("Year {year}, day {day}", year=index + 1, day=day)}


# ---------------------------------------------------------------------------
# The sky
# ---------------------------------------------------------------------------

def _sky(world_dir: str):
    """The explorer's config and setup for a globe, or None for a flat world."""
    from .grid_for import is_flat
    if is_flat(world_dir):
        return None
    from .sky_observatory import _saved_sky
    return _saved_sky(world_dir)


def _ecliptic(vector: np.ndarray, tilt: float) -> Tuple[float, float]:
    """A celestial direction's ecliptic longitude and latitude, degrees."""
    from .sky_observatory import equatorial_inverse
    v = equatorial_inverse(np.asarray(vector, dtype=float), tilt)
    v = v / max(float(np.linalg.norm(v)), 1e-12)
    return (math.degrees(math.atan2(float(v[1]), float(v[0]))) % 360.0,
            math.degrees(math.asin(float(np.clip(v[2], -1.0, 1.0)))))


def phase_word(lit: float, waxing: bool) -> Text:
    """A moon's phase in a word or two, from its lit share."""
    if lit < PHASES[0][0]:
        return Text("new moon")
    if lit > PHASES[3][0]:
        return Text("full moon")
    if lit < PHASES[1][0]:
        return Text("waxing crescent") if waxing else Text("waning crescent")
    if lit < PHASES[2][0]:
        return Text("first quarter") if waxing else Text("last quarter")
    return Text("waxing gibbous") if waxing else Text("waning gibbous")


def _moons_at(cfg, setup, time: float) -> Tuple[List[Dict[str, Any]], Any, float, float]:
    """Every moon's phase at ``time`` seen from the planet's centre, with
    the sun's direction, its ecliptic longitude and the tilt."""
    from .sky_observatory import bodies
    sun, _dist, moons, _mass, solar_lon, tilt = bodies(cfg, setup, time)
    out = []
    for moon in moons:
        pos = np.asarray(moon["position"], dtype=float)
        hat = pos / max(float(np.linalg.norm(pos)), 1e-12)
        lit = (1.0 - float(np.dot(hat, sun))) / 2.0
        lon, lat = _ecliptic(hat, tilt)
        ahead = (lon - math.degrees(solar_lon) % 360.0) % 360.0
        waxing = ahead < 180.0
        out.append({"name": moon["name"], "lit": round(lit, 4), "waxing": waxing,
                    "phase": phase_word(lit, waxing), "longitude_deg": round(lon, 2),
                    "latitude_deg": round(lat, 2), "vector": hat})
    return out, sun, solar_lon, tilt


def eclipses_on(cfg, setup, day: float, span: float = 1.0) -> List[Dict[str, Any]]:
    """The eclipses of the whole day holding ``day``: a moon's shadow
    falling on the planet (a central eclipse of the sun) or a moon in the
    planet's shadow (an eclipse of that moon), each once with its moon.
    ``day`` is in turns of the planet and the whole day ``span`` of them."""
    from .sky_observatory import SUN_RADIUS_KM, bodies
    if cfg.illumination_mode == "fixed":
        return []
    start = math.floor(day / span) * span
    star_radius = setup["star_radius_solar"] * SUN_RADIUS_KM
    radius = float(cfg.radius_km)
    found: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for step in range(ECLIPSE_STEPS):
        moment = start + span * step / ECLIPSE_STEPS
        sun, dist, moons, *_rest = bodies(cfg, setup, moment)
        sun = np.asarray(sun, dtype=float)
        for moon in moons:
            pos = np.asarray(moon["position"], dtype=float)
            moon_radius = float(moon["radius_km"])
            if float(np.linalg.norm(pos)) <= radius + moon_radius:
                continue
            along = float(np.dot(pos, sun))
            if along < 0:
                shadow = float(np.linalg.norm(pos - along * sun))
                umbra = max(0.0, radius - float(np.linalg.norm(pos)) * (star_radius - radius) / dist)
                if shadow < umbra + moon_radius:
                    kind = "lunar_total" if shadow + moon_radius < umbra else "lunar_partial"
                    key = (moon["name"], "lunar")
                    if key not in found or kind == "lunar_total":
                        found[key] = {"kind": kind, "moon": moon["name"], "moment": round(moment, 3)}
                continue
            # A ray from the star's centre through the moon's: where it
            # meets the planet, the moon's shadow is central there.
            ray = pos - sun * dist
            ray = ray / max(float(np.linalg.norm(ray)), 1e-12)
            closest = float(np.dot(pos, ray))
            if float(np.dot(pos, pos)) - closest * closest < radius * radius and closest < 0:
                key = (moon["name"], "solar")
                found.setdefault(key, {"kind": "solar", "moon": moon["name"], "moment": round(moment, 3)})
    labels = {"solar": "A central eclipse of the sun by {moon}", "lunar_total": "A total eclipse of {moon}",
              "lunar_partial": "A partial eclipse of {moon}"}
    return [{**row, "label": Text(labels[row["kind"]], moon=row["moon"])} for row in found.values()]


def planets_on(cfg, setup, day: float) -> Dict[str, Any]:
    """The Orrery's planets on a day: each one's place along the ecliptic,
    how far from the sun, whether it is retrograde; and the conjunctions and
    oppositions that day."""
    from .planetary_system import CONJUNCTION_DEG, DEFAULT_PLANET_COLOURS, apparent_longitudes
    rows, events = [], []
    days = np.array([float(day) - 0.5, float(day), float(day) + 0.5])
    for index, body in enumerate(setup.get("planets") or []):
        longitudes, elongations = apparent_longitudes(cfg, body, days)
        lon = float(longitudes[1]) % 360.0
        elongation = float(elongations[1])
        retrograde = float(longitudes[2] - longitudes[0]) < 0.0
        colour = body.get("colour") or DEFAULT_PLANET_COLOURS[index % len(DEFAULT_PLANET_COLOURS)]
        rows.append({"name": body["name"], "longitude_deg": round(lon, 2),
                     "elongation_deg": round(elongation, 1), "retrograde": retrograde, "colour": colour})
        if abs(elongation) < SUN_GLARE_DEG:
            events.append({"kind": "conjunction", "bodies": [body["name"]],
                           "label": Text("{name} in conjunction with the sun", name=body["name"])})
        elif abs(elongation) > 180.0 - SUN_GLARE_DEG and float(body["distance_au"]) > float(cfg.orbital_distance_au):
            events.append({"kind": "opposition", "bodies": [body["name"]],
                           "label": Text("{name} at opposition: up all night", name=body["name"])})
        if retrograde:
            events.append({"kind": "retrograde", "bodies": [body["name"]],
                           "label": Text("{name} is retrograde", name=body["name"])})
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            gap = abs((rows[i]["longitude_deg"] - rows[j]["longitude_deg"] + 180.0) % 360.0 - 180.0)
            if gap < CONJUNCTION_DEG:
                events.append({"kind": "planet_conjunction", "bodies": [rows[i]["name"], rows[j]["name"]],
                               "separation_deg": round(gap, 2),
                               "label": Text("{name} and {other} in conjunction, {degrees}° apart",
                                             name=rows[i]["name"], other=rows[j]["name"], degrees=round(gap, 2))})
    return {"planets": rows, "events": events}


# ---------------------------------------------------------------------------
# One day across the calendars
# ---------------------------------------------------------------------------

def _plain(design: Mapping[str, Any], date: Mapping[str, Any]) -> Dict[str, Any]:
    keep = ("year", "month_index", "month_name", "day_of_month", "weekday", "leap_month", "leap_year",
            "text", "long", "festivals", "i18n")
    return {"calendar": str(design.get("id")), "culture": design.get("name") or design.get("culture_name") or "",
            **{key: date[key] for key in keep if key in date}}


def day_report(world_dir: str, absolute: float) -> Dict[str, Any]:
    """The day ``absolute`` in every calendar, with its season, moons,
    eclipses and planets."""
    from .calendar import counted_day_note, date_for_day, turns_of
    from .calendar_designer import civil_date
    world_cal, designs = _world(world_dir)
    year_days = float(world_cal["year"]["days"])
    absolute = float(absolute)
    if not math.isfinite(absolute) or abs(absolute) > MAX_YEARS * year_days:
        raise ValueError(Text("Choose a day within 100,000 years of the first."))
    dates = [world_date(world_cal, absolute)]
    dates.extend(_plain(design, civil_date(design, world_cal, absolute)) for design in designs)
    season = date_for_day(world_cal, absolute % year_days).get("season")
    from .series_hub import convert_series_moment
    series_dates = convert_series_moment(world_dir, absolute)
    out: Dict[str, Any] = {"absolute_day": round(absolute, 4), "dates": dates,
                           "series_dates": series_dates,
                           "season": ({"north": SEASON_WORDS[season], "south": SEASON_WORDS[SOUTHERN[season]]}
                                      if season in SEASON_WORDS else None)}
    sky = _sky(world_dir)
    if sky is None:
        out["sky"] = None
        from .sky_observatory import authored_moon_count
        out["note"] = (Text("Sky setup lists moons for this sheet. Their phases and tides have no model on a flat world.") if authored_moon_count(world_dir)
                       else Text("A flat world's sky has no moons or planets to read."))
        return out
    cfg, setup = sky
    middle = turns_of(world_cal, math.floor(absolute) + 0.5)
    moons, _sun, _solar, _tilt = _moons_at(cfg, setup, middle)
    out["sky"] = {
        "moons": [{key: row[key] for key in ("name", "lit", "waxing", "phase")} for row in moons],
        "eclipses": eclipses_on(cfg, setup, turns_of(world_cal, absolute),
                                turns_of(world_cal, 1.0)),
        **planets_on(cfg, setup, middle),
    }
    out["note"] = Text("Moon phases at the day's middle; eclipses anywhere on the world that day. "
                       "The sky is the Sky & planet explorer's: circular orbits, no refraction.")
    counted = counted_day_note(world_cal)
    if counted:
        out["note"] = Joined([out["note"], counted])
    return out


def convert(world_dir: str, calendar_id: Any, year: Any, month: Any, day: Any) -> Dict[str, Any]:
    """A day written in one calendar, in every other, with its sky."""
    world_cal, designs = _world(world_dir)
    wanted = str(calendar_id or WORLD_CALENDAR)
    design = None if wanted == WORLD_CALENDAR else _design(designs, wanted)
    if wanted != WORLD_CALENDAR and design is None:
        raise KeyError(Text("No calendar with that name in this world"))
    return {"from": wanted, **day_report(world_dir, to_absolute(world_cal, design, year, month, day))}


def scene_day(world_cal: Mapping[str, Any], year: Any, day: Any, hour: Any = None) -> float:
    """A Manuscript scene's day of the year and year (world/manuscript/scenes.py)
    as the world's absolute day; a blank year is year one."""
    year_days = float(world_cal["year"]["days"])
    number = _whole(year, Text("The year"), -MAX_YEARS, MAX_YEARS) if str(year or "").strip() else 1
    whole = _whole(day, Text("The day"), 1, int(math.ceil(year_days)))
    fraction = 0.5
    if str(hour if hour is not None else "").strip():
        hours = float(world_cal["day"]["hours"])
        fraction = min(max(float(hour), 0.0), hours) / hours
    return (number - 1) * year_days + whole - 1 + fraction


def scene_report(world_dir: str, year: Any, day: Any, hour: Any = None) -> Dict[str, Any]:
    """:func:`day_report` for a Manuscript scene's year, day and hour."""
    world_cal, _designs = _world(world_dir)
    return {"from": "scene", **day_report(world_dir, scene_day(world_cal, year, day, hour))}


# ---------------------------------------------------------------------------
# A character's natal sky
# ---------------------------------------------------------------------------

_DAY_YEAR = re.compile(r"\bday\s+(\d+)\s+(?:of\s+)?(?:year\s+)?(-?\d+)\b", re.I)
_YEAR_DAY = re.compile(r"\byear\s+(-?\d+)\s*,?\s*day\s+(\d+)\b", re.I)
_HOUR = re.compile(r"\b(?:at\s+)?(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+hour\b|\bhour\s+(\d{1,2})\b", re.I)


def read_born(text: Any, world_cal: Mapping[str, Any], designs: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The day a character page's ``born`` field states, or None.

    Read, in order: a date in one of the world's calendars ("3 Hearthmoon
    412 AR", the month by name), the world's reckoning ("year 412, day 40",
    "day 40 of 412"), then a year alone (its first day, said so). An hour
    ("the 5th hour", "hour 5") is kept when written."""
    from .manuscript.links import born_year
    raw = " ".join(str(text or "").split())
    if not raw:
        return None
    hour_match = _HOUR.search(raw)
    hour = int(next(g for g in hour_match.groups() if g)) if hour_match else None
    folded = raw.casefold()
    for design in designs:
        for row in _month_rows(design, world_cal):
            name = str(row["name"]).strip()
            if len(name) < 2:
                continue
            match = re.search(r"(\d{1,3})(?:st|nd|rd|th)?\s+(?:of\s+)?" + re.escape(name.casefold())
                              + r"\s*,?\s*(-?\d+)", folded)
            if match:
                try:
                    absolute = to_absolute(world_cal, design, int(match.group(2)), row["value"], int(match.group(1)))
                except ValueError:
                    continue
                return {"absolute": absolute, "hour": hour, "calendar": str(design.get("id")), "exact": True}
    for pattern, order in ((_YEAR_DAY, (0, 1)), (_DAY_YEAR, (1, 0))):
        match = pattern.search(raw)
        if match:
            year, day = int(match.group(order[0] + 1)), int(match.group(order[1] + 1))
            try:
                return {"absolute": to_absolute(world_cal, None, year, None, day), "hour": hour,
                        "calendar": WORLD_CALENDAR, "exact": True}
            except ValueError:
                return None
    year = born_year(raw)
    if year is None:
        return None
    return {"absolute": to_absolute(world_cal, None, year, None, 1), "hour": hour,
            "calendar": WORLD_CALENDAR, "exact": False}


def _place(world_dir: str, wanted: Any) -> Optional[Dict[str, Any]]:
    """A place by its gazetteer id or name, with where it lies."""
    from .gazetteer import build_gazetteer_index
    text = str(wanted or "").strip()
    if not text:
        return None
    rows = [row for row in build_gazetteer_index(world_dir)["entries"]
            if row.get("lat") is not None and row.get("lon") is not None]
    row = next((row for row in rows if row["id"] == text), None) or next(
        (row for row in rows if str(row["name"]).casefold() == text.casefold()), None)
    if not row:
        return None
    return {"id": row["id"], "name": row["name"], "lat": float(row["lat"]), "lon": float(row["lon"])}


def _figures(world_dir: str, cfg, setup, tilt: float) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The catalogue's figures with their centres, and the stars near the
    ecliptic, all in ecliptic longitude and latitude."""
    from .sky_constellations import read as read_edits
    from .sky_observatory import authored_sky, axis_of, named_setup, precessed_stars
    named = named_setup(world_dir, cfg, setup)
    sky = authored_sky(cfg, named, read_edits(world_dir))
    stars = precessed_stars(sky["vectors"], axis_of(world_dir, cfg))
    index = {star_id: i for i, star_id in enumerate(sky["ids"])}
    points = []
    for i, vector in enumerate(stars):
        lon, lat = _ecliptic(vector, tilt)
        points.append({"id": sky["ids"][i], "lon": lon, "lat": lat,
                       "magnitude": float(sky["magnitudes"][i]), "vector": np.asarray(vector, dtype=float)})
    figures = []
    for figure in sky["figures"]:
        members = sorted({index[s] for edge in figure.get("edges") or [] for s in edge if s in index})
        if not members:
            continue
        centre = np.sum([points[i]["vector"] for i in members], axis=0)
        if float(np.linalg.norm(centre)) < 1e-9:
            continue
        centre = centre / float(np.linalg.norm(centre))
        lon, lat = _ecliptic(centre, tilt)
        figures.append({"id": str(figure.get("id")), "name": str(figure.get("name") or ""), "lon": lon,
                        "lat": lat, "vector": centre, "stars": members,
                        "edges": [[index[a], index[b]] for a, b in figure.get("edges") or []
                                  if a in index and b in index]})
    return figures, points


def _nearest_figure(figures: Sequence[Mapping[str, Any]], vector: np.ndarray) -> Optional[str]:
    if not figures:
        return None
    best = max(figures, key=lambda row: float(np.dot(row["vector"], vector)))
    return best["name"]


def _aspects(bodies: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            gap = abs((bodies[i]["longitude_deg"] - bodies[j]["longitude_deg"] + 180.0) % 360.0 - 180.0)
            for kind, angle, orb in ASPECTS:
                if abs(gap - angle) <= orb:
                    out.append({"kind": kind, "bodies": [bodies[i]["name"], bodies[j]["name"]],
                                "separation_deg": round(gap, 1)})
                    break
    return out


def sky_at(world_dir: str, absolute: float, hour: float, lat: float, lon: float) -> Dict[str, Any]:
    """The sky over (``lat``, ``lon``) at local ``hour`` of the day holding
    ``absolute``: every body along the ecliptic, the ascendant and
    midheaven, the figures the sun and moon stand in and the one rising."""
    from .config import rotation_sign
    from .planetary_system import DEFAULT_PLANET_COLOURS, star_system, suns_from_planet
    from .sky_observatory import AU_KM, _star_direction, bodies, equatorial, rz, unit
    sky = _sky(world_dir)
    if sky is None:
        raise ValueError(Text("A flat world's sky has no wheel to draw."))
    cfg, setup = sky
    from .calendar import counted_per_turn
    per_turn = counted_per_turn(cfg.day_length_hours)
    day_hours = float(cfg.day_length_hours) / per_turn
    hour = min(max(float(hour), 0.0), day_hours)
    if per_turn == 1.0:
        clock = hour / day_hours - rotation_sign(cfg) * float(lon) / 360.0
        time = math.floor(float(absolute)) + clock
    else:
        # A counted day's hour is the same everywhere on so slow a world.
        time = (math.floor(float(absolute)) + hour / day_hours) / per_turn
        clock = time % 1.0
    sun, dist, moons_raw, _mass, solar_lon, tilt = bodies(cfg, setup, time)
    theta, sun_body = _star_direction(cfg, sun, clock, time)
    sun_cel = rz(np.asarray(sun_body, dtype=float), theta)
    zenith = rz(unit(float(lat), float(lon)), theta)
    east = rz(unit(0.0, float(lon) + 90.0), theta)
    pole = equatorial(np.array([0.0, 0.0, 1.0]), tilt)

    def altitude(vector):
        return round(math.degrees(math.asin(float(np.clip(np.dot(vector, zenith), -1.0, 1.0)))), 1)

    line = np.cross(pole, zenith)
    if float(np.linalg.norm(line)) < 1e-9:
        line = east.copy()
    line = line / float(np.linalg.norm(line))
    ascendant = line if float(np.dot(line, east)) >= 0 else -line
    meridian = np.cross(pole, east)
    meridian = meridian / max(float(np.linalg.norm(meridian)), 1e-12)
    midheaven = meridian if float(np.dot(meridian, zenith)) >= 0 else -meridian
    figures, points = _figures(world_dir, cfg, setup, tilt)
    bodies_out: List[Dict[str, Any]] = []
    sun_lon, _sun_lat = _ecliptic(sun_cel, tilt)
    bodies_out.append({"kind": "sun", "name": Text("The sun"), "longitude_deg": round(sun_lon, 2),
                       "altitude_deg": altitude(sun_cel), "in": _nearest_figure(figures, sun_cel)})
    if star_system(cfg) != "single":
        for star in suns_from_planet(cfg, solar_lon, time, dist / AU_KM)[1:]:
            direction = equatorial(np.asarray(star["direction"], dtype=float)
                                   / max(float(np.linalg.norm(star["direction"])), 1e-12), tilt)
            bodies_out.append({"kind": "second_sun", "name": Text("The second sun"),
                               "longitude_deg": round(_ecliptic(direction, tilt)[0], 2),
                               "altitude_deg": altitude(direction), "in": _nearest_figure(figures, direction)})
    moons, _s, _l, _t = _moons_at(cfg, setup, time)
    for moon in moons:
        bodies_out.append({"kind": "moon", "name": moon["name"], "longitude_deg": moon["longitude_deg"],
                           "altitude_deg": altitude(moon["vector"]), "lit": moon["lit"],
                           "waxing": moon["waxing"], "phase": moon["phase"],
                           "in": _nearest_figure(figures, moon["vector"])})
    for index, body in enumerate(setup.get("planets") or []):
        from .planetary_system import apparent_longitudes
        longitudes, _elongations = apparent_longitudes(cfg, body, np.array([time - 0.5, time, time + 0.5]))
        lon_deg = float(longitudes[1]) % 360.0
        direction = equatorial(np.array([math.cos(math.radians(lon_deg)), math.sin(math.radians(lon_deg)), 0.0]),
                               tilt)
        bodies_out.append({"kind": "planet", "name": body["name"], "longitude_deg": round(lon_deg, 2),
                           "altitude_deg": altitude(direction),
                           "retrograde": float(longitudes[2] - longitudes[0]) < 0.0,
                           "colour": body.get("colour") or DEFAULT_PLANET_COLOURS[index % len(DEFAULT_PLANET_COLOURS)],
                           "in": _nearest_figure(figures, direction)})
    asc_lon = _ecliptic(ascendant, tilt)[0]
    rising = None
    if figures:
        rising = max(figures, key=lambda row: float(np.dot(row["vector"], ascendant)))["name"]
    return {
        "time": round(time, 5), "hour": round(hour, 3), "lat": float(lat), "lon": float(lon),
        "day_hours": day_hours, "tilt_deg": round(math.degrees(tilt), 2),
        "ascendant_deg": round(asc_lon, 2), "midheaven_deg": round(_ecliptic(midheaven, tilt)[0], 2),
        "rising": rising, "bodies": bodies_out, "aspects": _aspects(bodies_out),
        "eclipses": eclipses_on(cfg, setup, time, 1.0 / per_turn),
        "figures": [{"name": row["name"], "lon": round(row["lon"], 2), "lat": round(row["lat"], 2),
                     "stars": row["stars"], "edges": row["edges"]} for row in figures],
        "stars": [{"lon": round(row["lon"], 2), "lat": round(row["lat"], 2),
                   "magnitude": round(row["magnitude"], 2)} for row in points],
    }


def natal(world_dir: str, character: Any, *, calendar: Any = None, year: Any = None, month: Any = None,
          day: Any = None, hour: Any = None, place: Any = None) -> Dict[str, Any]:
    """A character's natal sky: their birth day read from their page's Born
    field (or given here), at their home (or ``place``), at the hour the
    field names (or ``hour``, else noon)."""
    from .manuscript.characters import list_characters
    wanted = str(character or "").strip()
    person = next((row for row in list_characters(world_dir) if row["id"] == wanted), None)
    if person is None:
        raise KeyError(Text("No character {name} in this world", name=wanted))
    world_cal, designs = _world(world_dir)
    fields = person.get("fields") or {}
    notes: List[Any] = []
    if str(year if year is not None else "").strip() and str(day if day is not None else "").strip():
        chosen = str(calendar or WORLD_CALENDAR)
        design = None if chosen == WORLD_CALENDAR else _design(designs, chosen)
        if chosen != WORLD_CALENDAR and design is None:
            raise KeyError(Text("No calendar with that name in this world"))
        born = {"absolute": to_absolute(world_cal, design, year, month, day), "hour": None,
                "calendar": chosen, "exact": True}
    else:
        born = read_born(fields.get("born"), world_cal, designs)
        if born is None:
            raise ValueError(Text("Give {name} a Born date on their page, or choose one here.", name=person["name"]))
        if not born["exact"]:
            notes.append(Text("The page gives only the year, so the sky is drawn for its first day."))
    where = (_place(world_dir, place) or _place(world_dir, fields.get("birthplace"))
             or _place(world_dir, fields.get("home")))
    if where is None:
        raise ValueError(Text("Give {name} a birthplace or a home on their page, or choose a birthplace here.",
                              name=person["name"]))
    day_hours = float(world_cal["day"]["hours"])
    if str(hour if hour is not None else "").strip():
        try:
            at_hour = float(hour)
        except (TypeError, ValueError):
            raise ValueError(Text("{what} must be a whole number.", what=Text("The hour"))) from None
    elif born.get("hour") is not None:
        at_hour = float(born["hour"])
    else:
        at_hour = day_hours / 2.0
        notes.append(Text("No hour is written, so the sky is drawn at noon."))
    report = day_report(world_dir, born["absolute"])
    sky = sky_at(world_dir, born["absolute"], at_hour, where["lat"], where["lon"])
    return {"character": {"id": person["id"], "name": person["name"], "born": fields.get("born") or ""},
            "place": where, "dates": report["dates"], "season": report["season"],
            "absolute_day": report["absolute_day"], "calendar": born["calendar"], "notes": notes, **sky}


# ---------------------------------------------------------------------------
# The engraved wheel
# ---------------------------------------------------------------------------

INK = "#2b241b"
FAINT = "#8a7a62"
PAPER = "#f6f0e1"
RED = "#8b3e24"
GOLD = "#a8822f"
SIZE = 800
CENTRE = (400.0, 520.0)
R_OUTER, R_BAND, R_INNER, R_BODY, R_CORE = 330.0, 280.0, 240.0, 205.0, 120.0
BAND_LAT = 30.0


def _say(value: Any, code: str) -> str:
    from .ui_text import say
    return str(say(value, code or "en"))


def _angle(lon: float, ascendant: float) -> float:
    """The wheel's angle for an ecliptic longitude: the ascendant at the
    left, longitudes growing anticlockwise, as charts are drawn."""
    return math.radians(180.0 + (lon - ascendant))


def _xy(radius: float, angle: float) -> Tuple[float, float]:
    return CENTRE[0] + radius * math.cos(angle), CENTRE[1] - radius * math.sin(angle)


def shapes(reading: Mapping[str, Any], code: str = "en") -> List[Tuple]:
    """The wheel as drawing commands, shared by the SVG and the PDF:
    ("circle", x, y, r, stroke, width, fill, dash), ("line", x1, y1, x2, y2,
    stroke, width, dash), ("poly", points, fill, stroke, width) and
    ("text", x, y, words, size, colour, anchor, italic, bold)."""
    asc = float(reading["ascendant_deg"])
    out: List[Tuple] = []
    cx, cy = CENTRE
    for radius, width in ((R_OUTER + 6, 2.2), (R_OUTER, .8), (R_BAND, .8), (R_INNER, 1.4), (R_CORE, .8)):
        out.append(("circle", cx, cy, radius, INK, width, None, None))
    # Degree ticks round the outside, longer every ten.
    for degree in range(0, 360, 2):
        angle = _angle(degree, asc)
        inner = R_OUTER - (9 if degree % 10 == 0 else 4)
        out.append(("line", *_xy(inner, angle), *_xy(R_OUTER, angle), FAINT, .6, None))
    # The band: the stars within 30 degrees of the ecliptic, and the figures' lines.
    stars = reading.get("stars") or []

    def band_point(star):
        radius = (R_BAND + R_OUTER) / 2 + (float(star["lat"]) / BAND_LAT) * (R_OUTER - R_BAND) / 2 * .9
        return _xy(radius, _angle(float(star["lon"]), asc))
    shown = {i for i, star in enumerate(stars) if abs(float(star["lat"])) <= BAND_LAT}
    for figure in reading.get("figures") or []:
        for a, b in figure.get("edges") or []:
            if a in shown and b in shown:
                gap = abs((stars[a]["lon"] - stars[b]["lon"] + 180) % 360 - 180)
                if gap < 40:
                    out.append(("line", *band_point(stars[a]), *band_point(stars[b]), FAINT, .7, None))
    for i in sorted(shown):
        size = max(.6, 2.6 - float(stars[i]["magnitude"]) * .35)
        out.append(("circle", *band_point(stars[i]), size, None, 0, INK, None))
    # Each figure's name on the inner ring at its longitude.
    for figure in reading.get("figures") or []:
        if abs(float(figure["lat"])) > 60:
            continue
        angle = _angle(float(figure["lon"]), asc)
        out.append(("text", *_xy((R_BAND + R_INNER) / 2 - 4, angle), str(figure["name"]), 10.5, INK,
                    "middle", True, False))
    # Twelve equal houses from the ascendant.
    numerals = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII")
    for house in range(12):
        angle = _angle(asc + 30 * house, asc)
        out.append(("line", *_xy(R_CORE, angle), *_xy(R_INNER, angle), FAINT, .6, None))
        middle = _angle(asc + 30 * house + 15, asc)
        out.append(("text", *_xy(R_CORE + 14, middle), numerals[house], 8, FAINT, "middle", False, False))
    # The horizon and the meridian.
    out.append(("line", *_xy(R_OUTER + 6, _angle(asc, asc)), *_xy(R_OUTER + 6, _angle(asc + 180, asc)),
                RED, 1.6, None))
    mc = float(reading["midheaven_deg"])
    out.append(("line", *_xy(R_OUTER + 6, _angle(mc, asc)), *_xy(R_OUTER + 6, _angle(mc + 180, asc)),
                RED, 1.0, "5 4"))
    for words, lon, nudge in ((_say(Text("Rising"), code), asc, (-10, 4)), (_say(Text("Setting"), code), asc + 180, (10, 4)),
                              (_say(Text("Overhead"), code), mc, (0, -8))):
        x, y = _xy(R_OUTER + 14, _angle(lon, asc))
        anchor = "end" if nudge[0] < 0 else "start" if nudge[0] > 0 else "middle"
        out.append(("text", x + nudge[0] * .3, y + nudge[1], words, 10, RED, anchor, True, False))
    # The bodies, nudged inward when two stand close.
    placed: List[Tuple[float, float]] = []
    positions: Dict[str, Tuple[float, float]] = {}
    for body in sorted(reading.get("bodies") or [], key=lambda row: row["longitude_deg"]):
        lon = float(body["longitude_deg"])
        radius = R_BODY
        while any(abs((lon - other + 180) % 360 - 180) < 7 and abs(radius - r) < 20 for other, r in placed):
            radius -= 22
        placed.append((lon, radius))
        angle = _angle(lon, asc)
        x, y = _xy(radius, angle)
        positions[str(body["name"])] = _xy(R_CORE, angle)
        out.append(("line", *_xy(R_INNER, angle), *_xy(R_INNER - 7, angle), INK, 1.2, None))
        below = float(body.get("altitude_deg", 0)) < 0
        if body["kind"] in ("sun", "second_sun"):
            out.append(("circle", x, y, 9, INK, 1.2, PAPER if below else GOLD, None))
            out.append(("circle", x, y, 2, None, 0, INK, None))
        elif body["kind"] == "moon":
            out.append(("circle", x, y, 8, INK, 1.0, "#3b3428", None))
            out.append(("poly", _lit_shape(x, y, 8, float(body["lit"]), bool(body["waxing"])), PAPER, None, 0))
            out.append(("circle", x, y, 8, INK, 1.0, None, None))
        else:
            out.append(("circle", x, y, 6, INK, 1.0, PAPER if below else body.get("colour") or GOLD, None))
        label = _say(body["name"], code) + (" ℞" if body.get("retrograde") else "")
        lx, ly = _xy(radius - 20, angle)
        out.append(("text", lx, ly + 3, label, 8.5, INK, "middle", False, False))
    # Aspects across the centre.
    colours = {"conjunction": GOLD, "opposition": RED, "trine": "#3f6b4f", "square": RED}
    for aspect in reading.get("aspects") or []:
        a, b = (positions.get(str(name)) for name in aspect["bodies"])
        if a and b and aspect["kind"] != "conjunction":
            out.append(("line", *a, *b, colours[aspect["kind"]], .8, "3 3" if aspect["kind"] == "square" else None))
    return out


def _lit_shape(x: float, y: float, r: float, lit: float, waxing: bool, steps: int = 24) -> List[Tuple[float, float]]:
    """The lit part of a moon's disc: the lit limb's half circle and the
    terminator's half ellipse, the right side lit as it waxes."""
    side = 1 if waxing else -1
    points = []
    for k in range(steps + 1):
        a = math.pi * k / steps - math.pi / 2
        points.append((x + side * r * math.cos(a), y - r * math.sin(a)))
    squash = 1.0 - 2.0 * lit
    for k in range(steps + 1):
        a = math.pi / 2 - math.pi * k / steps
        points.append((x + side * squash * r * math.cos(a), y - r * math.sin(a)))
    return [(round(px, 2), round(py, 2)) for px, py in points]


def _titles(reading: Mapping[str, Any], code: str) -> Tuple[str, List[str], List[str]]:
    name = reading["character"]["name"]
    title = _say(Text("The sky at the birth of {name}", name=name), code)
    dates = [_say(row["text"], code) + (f" ({_say(row['culture'], code)})" if row.get("culture") else "")
             for row in (reading.get("dates") or [])[:4]]
    place = reading["place"]
    hours = reading["hour"]
    def figure(value):
        return str(int(round(value))) if abs(value - round(value)) < 0.05 else f"{value:.1f}"
    under = [_say(Text("{place}, at hour {hour} of a {length}-hour day", place=place["name"],
                       hour=figure(hours), length=figure(float(reading["day_hours"]))), code)]
    rising = reading.get("rising")
    sun = next((row for row in reading["bodies"] if row["kind"] == "sun"), None)
    moon = next((row for row in reading["bodies"] if row["kind"] == "moon"), None)
    facts = []
    if rising:
        facts.append(_say(Text("Rising: {figure}", figure=rising), code))
    if sun and sun.get("in"):
        facts.append(_say(Text("The sun in {figure}", figure=sun["in"]), code))
    if moon and moon.get("in"):
        facts.append(_say(Text("{moon} in {figure}, {phase}", moon=moon["name"], figure=moon["in"],
                               phase=moon["phase"]), code))
    for row in reading.get("eclipses") or []:
        facts.append(_say(row["label"], code))
    facts.extend(_say(note, code) for note in reading.get("notes") or [])
    return title, dates + under, facts


def _height(facts: Sequence[str]) -> float:
    return CENTRE[1] + R_OUTER + 70 + 16 * len(facts) + 40


FOOTNOTE = Text("Drawn from the world's own sky: its orbit, moons, planets and constellations.")


def wheel_svg(reading: Mapping[str, Any], code: str = "en") -> str:
    """The natal sky as an engraved wheel, SVG."""
    esc = lambda value: html.escape(str(value), quote=True)  # noqa: E731
    title, lines, facts = _titles(reading, code)
    height = _height(facts)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {height}" width="{SIZE}" height="{height}" '
             f'font-family="Georgia, \'Times New Roman\', serif">',
             f'<title>{esc(title)}</title><rect width="100%" height="100%" fill="{PAPER}"/>',
             f'<rect x="12" y="12" width="{SIZE - 24}" height="{height - 24}" fill="none" stroke="{INK}" stroke-width="1.4"/>',
             f'<rect x="18" y="18" width="{SIZE - 36}" height="{height - 36}" fill="none" stroke="{INK}" stroke-width=".5"/>',
             f'<text x="{SIZE / 2}" y="52" text-anchor="middle" font-size="22" fill="{INK}">{esc(title)}</text>']
    for i, line in enumerate(lines):
        parts.append(f'<text x="{SIZE / 2}" y="{74 + i * 15}" text-anchor="middle" font-size="11" '
                     f'font-style="italic" fill="{FAINT}">{esc(line)}</text>')
    for shape in shapes(reading, code):
        parts.append(_svg_shape(shape, esc))
    for i, line in enumerate(facts):
        parts.append(f'<text x="{SIZE / 2}" y="{CENTRE[1] + R_OUTER + 60 + i * 16}" text-anchor="middle" font-size="12" '
                     f'fill="{INK}">{esc(line)}</text>')
    note = _say(FOOTNOTE, code)
    parts.append(f'<text x="{SIZE / 2}" y="{height - 30}" text-anchor="middle" font-size="9" font-style="italic" '
                 f'fill="{FAINT}">{esc(note)}</text></svg>')
    return "".join(parts)


def _svg_shape(shape: Tuple, esc) -> str:
    kind = shape[0]
    if kind == "circle":
        _k, x, y, r, stroke, width, fill, dash = shape
        return (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{fill or "none"}"'
                + (f' stroke="{stroke}" stroke-width="{width}"' if stroke else '')
                + (f' stroke-dasharray="{dash}"' if dash else '') + '/>')
    if kind == "line":
        _k, x1, y1, x2, y2, stroke, width, dash = shape
        return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" '
                f'stroke-width="{width}"' + (f' stroke-dasharray="{dash}"' if dash else '') + '/>')
    if kind == "poly":
        _k, points, fill, stroke, width = shape
        return (f'<polygon points="{" ".join(f"{x},{y}" for x, y in points)}" fill="{fill}"'
                + (f' stroke="{stroke}" stroke-width="{width}"' if stroke else '') + '/>')
    _k, x, y, words, size, colour, anchor, italic, bold = shape
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{colour}" text-anchor="{anchor}"'
            + (' font-style="italic"' if italic else '') + (' font-weight="bold"' if bold else '')
            + f'>{esc(words)}</text>')


def wheel_pdf(reading: Mapping[str, Any], code: str = "en") -> bytes:
    """The same wheel as a one-page PDF (matplotlib, as the dynasty poster)."""
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from matplotlib.patches import Circle, Polygon
    title, lines, facts = _titles(reading, code)
    height = _height(facts)
    fig = Figure(figsize=(8.27, 8.27 * height / SIZE), facecolor=PAPER)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, SIZE)
    ax.set_ylim(height, 0)
    ax.set_axis_off()
    family = "serif"
    scale = 0.75   # SVG pixels to PDF points at this page size
    ax.add_patch(Polygon([(12, 12), (SIZE - 12, 12), (SIZE - 12, height - 12), (12, height - 12)],
                         closed=True, fill=False, edgecolor=INK, linewidth=1.4 * scale))
    ax.text(SIZE / 2, 52, title, ha="center", va="baseline", fontsize=22 * scale, color=INK, family=family)
    for i, line in enumerate(lines):
        ax.text(SIZE / 2, 74 + i * 15, line, ha="center", va="baseline", fontsize=11 * scale, color=FAINT,
                style="italic", family=family)
    for shape in shapes(reading, code):
        kind = shape[0]
        if kind == "circle":
            _k, x, y, r, stroke, width, fill, dash = shape
            ax.add_patch(Circle((x, y), r, facecolor=fill or "none", edgecolor=stroke or "none",
                                linewidth=width * scale, linestyle="--" if dash else "-"))
        elif kind == "line":
            _k, x1, y1, x2, y2, stroke, width, dash = shape
            ax.plot([x1, x2], [y1, y2], color=stroke, linewidth=width * scale, linestyle="--" if dash else "-")
        elif kind == "poly":
            _k, points, fill, stroke, width = shape
            ax.add_patch(Polygon(points, closed=True, facecolor=fill, edgecolor=stroke or "none",
                                 linewidth=width * scale))
        else:
            _k, x, y, words, size, colour, anchor, italic, bold = shape
            # The serif the PDF draws with has no prescription sign.
            words = words.replace("℞", "(R)")
            ax.text(x, y, words, ha={"middle": "center", "start": "left", "end": "right"}[anchor],
                    va="baseline", fontsize=size * scale, color=colour, style="italic" if italic else "normal",
                    weight="bold" if bold else "normal", family=family)
    for i, line in enumerate(facts):
        ax.text(SIZE / 2, CENTRE[1] + R_OUTER + 60 + i * 16, line, ha="center", va="baseline",
                fontsize=12 * scale, color=INK, family=family)
    ax.text(SIZE / 2, height - 30, _say(FOOTNOTE, code), ha="center", va="baseline", fontsize=9 * scale,
            color=FAINT, style="italic", family=family)
    buffer = io.BytesIO()
    with PdfPages(buffer, metadata={"Title": title, "Creator": "CartoVox"}) as pdf:
        pdf.savefig(fig)
    return buffer.getvalue()
