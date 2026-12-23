"""A world's calendar, derived from its own orbit rather than invented.

Most fantasy calendars are twelve months of thirty days with a festival to
soak up the remainder, which is Earth's calendar with the names changed. A
world that has already had its year, its day, its moon, its tilt and its
orbital eccentricity simulated deserves better: its calendar is a *fact about
it*, and the arithmetic is not hard.

What is derived here, and from what:

* **The day** is `day_length_hours`. A twenty-six hour day is a different
  working day and the calendar should say so.
* **A slow world's days are counted, not lived.** Past
  :data:`LONGEST_LIVED_DAY_HOURS` nobody sleeps from one turn to the next, and
  a planet locked to its star has no days at all. Its calendar, its campaign
  clock, its weather year and its cultures count days of 24 hours instead
  (:func:`counted_calendar`), and say so.
* **The month** is the moon's synodic period — how long the moon takes to
  return to the same phase as seen from the ground, which is longer than its
  orbit because the planet has moved meanwhile. This is the *only* honest
  basis for a month; a month is a moon. A moonless world (a moon of no mass)
  has no months, no weeks and no phases, whatever its orbital period says.
* **The year** is `year_length_days`, and it almost never divides evenly by
  the month. What is left over is the intercalation problem every real
  civilisation has had to solve, and the report states it rather than hiding
  it in a festival.
* **The seasons are unequal.** On an eccentric orbit the planet moves faster
  near periapsis, so the season containing it is *shorter* — Kepler's second
  law, which CartoVox already applies to climate. On Earth this makes northern
  winter about five days shorter than northern summer; on an eccentric world
  it is dramatic. Which seasons are short follows the closest approach: the
  author's ``longitude_of_periapsis_deg`` (after the northern spring
  equinox, Earth 102.9), read here as the climate reads it,
  ``periapsis_phase_deg``: degrees of the year after northern midwinter.
* **Precession** walks the closest approach through the seasons: the spin
  axis's wobble (``precession_period_years``) and the orbit's own turn
  (``apsidal_precession_period_years``) together; the calendar says where in
  that cycle the build's year stands and when the closest approach reaches
  each season.

None of this is a naming scheme. Names belong to the cultures that keep the
calendar, and a world usually has several who disagree: each keeps its own in
world/calendar_designer.py, laid on this one.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional

from .orbit import (PERIAPSIS_LONGITUDE_AT_PHASE_ZERO_DEG, OrbitalState, fixed_orbital_state,
                    periapsis_at_epoch, periapsis_longitude_from_phase,
                    periapsis_phase_from_longitude,
                    periapsis_solar_longitude_deg, precessed_periapsis_phase_deg,
                    signed_climatic_period_years)

SCHEMA_VERSION = 1

#: Quarter points of the tropical year, by solar longitude from the northern
#: spring equinox.
SEASON_MARKS = (
    ("spring_equinox", 0.0, "Spring equinox"),
    ("summer_solstice", 90.0, "Summer solstice"),
    ("autumn_equinox", 180.0, "Autumn equinox"),
    ("winter_solstice", 270.0, "Winter solstice"),
)

#: Seasons named for the northern hemisphere, which is the convention every
#: other CartoVox surface already uses.
SEASON_SPANS = (
    ("spring", "spring_equinox", "summer_solstice"),
    ("summer", "summer_solstice", "autumn_equinox"),
    ("autumn", "autumn_equinox", "winter_solstice"),
    ("winter", "winter_solstice", "spring_equinox"),
)

#: A week is the moon quartered. Real weeks cluster around this because the
#: quarters are what anybody can see without instruments.
WEEK_QUARTERS = 4


#: The longest turn a calendar counts as its day. A twenty-six or a forty hour
#: day is a different working day; a turn of weeks is not a day anyone keeps.
LONGEST_LIVED_DAY_HOURS = 48.0
#: What a calendar counts past it.
COUNTED_DAY_HOURS = 24.0


def counted_per_turn(day_length_hours: Any) -> float:
    """How many of the calendar's days one turn of the planet takes: 1 where
    the turn is the day, its hours over 24 where days are counted."""
    try:
        hours = float(day_length_hours)
    except (TypeError, ValueError):
        return 1.0
    return hours / COUNTED_DAY_HOURS if hours > LONGEST_LIVED_DAY_HOURS else 1.0


def counted_calendar(calendar: Dict[str, Any]) -> Dict[str, Any]:
    """The calendar in the days its people count (see the module's note).

    An ordinary world's comes back as it is. A slow world's has every length
    and date in days of 24 hours, ``day.hours`` 24, and the planet's own turn
    kept as ``day.turn_hours`` and ``day.per_turn`` (counted days in a turn),
    by which a reader that asks the sky converts a date."""
    day = calendar.get("day") or {}
    per_turn = counted_per_turn(day.get("hours"))
    if per_turn == 1.0 or day.get("per_turn"):
        return calendar

    def days(value, places=3):
        return round(float(value) * per_turn, places)
    out = dict(calendar)
    out["day"] = {**day, "hours": COUNTED_DAY_HOURS, "ratio_to_earth_day": 1.0,
                  "turn_hours": day["hours"], "per_turn": per_turn}
    year = days(calendar["year"]["days"], 4)
    out["year"] = {**calendar["year"], "days": year}
    out["marks"] = [{**row, "day_of_year": days(row["day_of_year"])} for row in calendar.get("marks") or []]
    out["seasons"] = [{**row, "starts_on_day": days(row["starts_on_day"]), "length_days": days(row["length_days"])}
                      for row in calendar.get("seasons") or []]
    if "season_inequality_days" in calendar:
        out["season_inequality_days"] = days(calendar["season_inequality_days"])
    month = calendar.get("month")
    if month:
        synodic = days(month["synodic_days"], 4)
        out["month"] = {**month, "synodic_days": synodic, "orbital_days": days(month["orbital_days"], 4)}
        week = synodic / WEEK_QUARTERS
        out["week"] = {**(calendar.get("week") or {}), "days": round(week, 4), "whole_days": max(1, int(round(week)))}
        whole = month["whole_months_in_a_year"]
        out["intercalation"] = _intercalation(year, synodic, whole, year - whole * synodic,
                                              bool(calendar.get("seasonless")))
    if calendar.get("syzygy"):
        syzygy = calendar["syzygy"]
        out["syzygy"] = {**syzygy, "period_days": days(syzygy["period_days"]),
                         "dates": [days(float(value) - 1.0) + 1.0 for value in syzygy["dates"]]}
    return out


def hours_in_day(calendar: Optional[Mapping[str, Any]], lived_hours: float) -> float:
    """Hours in the day a world's dates count: ``lived_hours``, the planet's
    own, unless its calendar counts days of 24 hours."""
    day = (calendar or {}).get("day") or {}
    return float(day["hours"]) if day.get("per_turn") else float(lived_hours)


def counted_day_note(calendar: Optional[Mapping[str, Any]]):
    """Which day the dates mean, where it is not the planet's own; else None."""
    turn = ((calendar or {}).get("day") or {}).get("turn_hours")
    if not turn:
        return None
    from .ui_text import Figure, Text
    return Text("Days here are days of 24 hours: one turn of this world takes {hours} hours.",
                hours=Figure(float(turn), ",.0f"))


def turns_of(calendar: Optional[Mapping[str, Any]], day: float) -> float:
    """A calendar's day as turns of the planet, which the sky is reckoned by."""
    return float(day) / float(((calendar or {}).get("day") or {}).get("per_turn") or 1.0)


def is_moonless(moon_mass_lunar: Any) -> bool:
    """Whether a world has no moon at all.

    A moon of no mass is how a world says it has none — it is what
    "moonless" in the world brief sets — while its orbital period keeps
    whatever value the settings clamp it to. A missing or unreadable mass is
    not moonless: the default world has Earth's moon.
    """
    try:
        return float(moon_mass_lunar) <= 0.0
    except (TypeError, ValueError):
        return False


def synodic_period_days(orbital_period_days: float,
                        year_length_days: float) -> float:
    """How long the moon takes to return to the same phase.

    Longer than its orbit, because the planet has moved along its own orbit
    meanwhile and the moon has to catch up with the new direction of the sun.
    """
    orbital = float(orbital_period_days)
    year = float(year_length_days)
    if orbital <= 0.0 or year <= 0.0:
        return max(orbital, 0.0)
    difference = 1.0 / orbital - 1.0 / year
    if abs(difference) < 1e-12:
        # A moon whose orbit matches the year never changes phase.
        return float("inf")
    return abs(1.0 / difference)


def _true_anomaly_to_mean(true_anomaly: float, eccentricity: float) -> float:
    """Mean anomaly for a true anomaly, via the eccentric anomaly."""
    e = float(eccentricity)
    eccentric = 2.0 * math.atan2(
        math.sqrt(max(1.0 - e, 0.0)) * math.sin(true_anomaly / 2.0),
        math.sqrt(max(1.0 + e, 1e-12)) * math.cos(true_anomaly / 2.0))
    return eccentric - e * math.sin(eccentric)


def day_for_solar_longitude(longitude_deg: float, year_length_days: float,
                            eccentricity: float = 0.0,
                            periapsis_phase_deg: float = 0.0) -> float:
    """Day of the year at which the sun reaches a given solar longitude.

    Solar longitude is measured from the northern spring equinox, which is
    day zero of the calendar. The climate solver samples the year at equal
    steps of solar longitude, so this is what places one of its samples on a
    calendar day; on an eccentric orbit the steps are not equal in days.
    ``periapsis_phase_deg`` is measured from northern midwinter, as the
    climate measures it.
    """
    year = float(year_length_days)
    e = float(max(0.0, min(eccentricity, 0.999)))
    periapsis = math.radians(periapsis_solar_longitude_deg(periapsis_phase_deg))

    def fraction(longitude):
        mean = _true_anomaly_to_mean(math.radians(longitude) - periapsis, e)
        return (mean / (2.0 * math.pi)) % 1.0

    return ((fraction(float(longitude_deg)) - fraction(0.0)) % 1.0) * year


def season_boundaries(year_length_days: float, eccentricity: float = 0.0,
                      periapsis_phase_deg: float = 0.0) -> List[Dict[str, Any]]:
    """Day of the year on which each solstice and equinox falls.

    Day zero is the northern spring equinox. On a circular orbit the four
    marks are evenly spaced; on an eccentric one they are not, because the
    planet sweeps equal areas in equal times and therefore covers the arc
    near periapsis faster.
    """
    return [{"id": key, "label": label, "solar_longitude_deg": longitude,
             "day_of_year": round(day_for_solar_longitude(
                 longitude, year_length_days, eccentricity, periapsis_phase_deg), 3)}
            for key, longitude, label in SEASON_MARKS]


#: The northern season the closest approach falls in, by its solar
#: longitude: spring runs from the spring equinox (0) to midsummer (90).
_NORTHERN_SEASON_BY_QUARTER = ("spring", "summer", "autumn", "winter")

#: The four turning points of the year, by solar longitude, as the
#: precession cycle reports them.
_TURNING_POINTS = (
    ("northern_midwinter", 270.0, "northern midwinter"),
    ("spring_equinox", 0.0, "the northern spring equinox"),
    ("northern_midsummer", 90.0, "northern midsummer"),
    ("autumn_equinox", 180.0, "the northern autumn equinox"),
)


def closest_approach(periapsis_phase_deg: float) -> Dict[str, Any]:
    """Where in the year the closest approach falls, in an author's terms."""
    longitude = periapsis_solar_longitude_deg(periapsis_phase_deg)
    season = _NORTHERN_SEASON_BY_QUARTER[int(longitude // 90.0) % 4]
    return {
        "phase_after_northern_midwinter_deg": round(
            float(periapsis_phase_deg) % 360.0, 3),
        "longitude_of_periapsis_deg": round(
            periapsis_longitude_from_phase(periapsis_phase_deg), 3),
        "solar_longitude_deg": round(longitude, 3),
        "northern_season": season,
    }


def precession_cycle(periapsis_phase_deg: float, period_years: float,
                     year: float, *, resolved_phase: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """How the seasons shift over the precession cycle, or None without one.

    The closest approach walks later through the seasons by a full turn
    every ``period_years``; a negative period walks it earlier, as a planet
    turned over whose wobble outruns its orbit's turn does
    (world/orbit.py ``climatic_precession_rate_per_year``). For each turning
    point of the year this says how many years after the simulated one the
    closest approach reaches it, so "in N years the closest approach falls
    at northern midwinter" is a read, not a sum.
    """
    signed_period = float(period_years)
    period = abs(signed_period)
    if period <= 0.0:
        return None
    later = signed_period > 0.0
    now = (periapsis_at_epoch(periapsis_phase_deg, signed_period, year)
           if resolved_phase is None else resolved_phase)
    longitude = periapsis_solar_longitude_deg(now)
    ahead = []
    for key, target, label in _TURNING_POINTS:
        gap = (target - longitude) if later else (longitude - target)
        years = (gap % 360.0) / 360.0 * period
        ahead.append({"id": key, "label": label,
                      "years_from_simulated_year": round(years, 1)})
    ahead.sort(key=lambda row: row["years_from_simulated_year"])
    return {
        "period_years": round(period, 3),
        "simulated_year": round(float(year), 3),
        "periapsis_phase_deg": round(float(now), 3),
        "degrees_per_year": round(math.copysign(360.0 / period, signed_period), 6),
        "turning_points": ahead,
    }


def season_lengths(marks, year_length_days: float) -> List[Dict[str, Any]]:
    """Length of each season in days, in the order they occur."""
    by_id = {mark["id"]: mark["day_of_year"] for mark in marks}
    year = float(year_length_days)
    seasons = []
    for name, start_key, end_key in SEASON_SPANS:
        start = by_id[start_key]
        end = by_id[end_key]
        length = (end - start) % year
        if length <= 0.0:
            length = year
        seasons.append({"id": name, "starts_on_day": round(start, 3),
                        "length_days": round(length, 3)})
    return seasons


def seasonless(cfg: Any, world_dir: Optional[str] = None) -> bool:
    """Whether the sun keeps one path all year, so that no part of the year
    is warmer or lighter than another: a planet locked to its star, a lamp
    over the middle of a disc or a sheet, a ring round its own sun. A ring
    whose lamp bobs, or whose plane tilts in its system (``world_dir``), has
    its seasons."""
    def setting(name, default):
        return cfg.get(name, default) if isinstance(cfg, Mapping) else getattr(cfg, name, default)
    if setting("world_shape", "globe") != "flat":
        return setting("illumination_mode", "rotating") == "fixed"
    if _flat_marks(setting, 1.0) or float(setting("ring_lamp_swing_deg", 0.0) or 0.0):
        return False
    return not (world_dir and setting("flat_edge", "sea") == "ring" and _orbital_marks(world_dir, 1.0))


def _orbital_marks(world_dir: str, year: float) -> List[Dict[str, Any]]:
    from .ring_system import orbital_season_context, orbital_season_marks, system_for_ring_dir
    found = system_for_ring_dir(world_dir)
    return ([] if found is None else
            orbital_season_marks(orbital_season_context(found[1], str(found[2]["id"])), year))


def _flat_marks(setting, year: float) -> List[Dict[str, Any]]:
    from .flat_almanac import year_marks
    # A doughnut's seasons come of its tilt, not of a sun's path.
    torus = setting("flat_edge", "sea") == "torus"
    return year_marks("torus" if torus else setting("flat_sun", "circling"),
                      setting("flat_season_swing", 0.35), year,
                      float(setting("axial_tilt_deg", 23.4)) if torus else 0.0)


def build_calendar(cfg: Mapping[str, Any] = None, *, orbital_state: Optional[OrbitalState] = None,
                   world_dir: Optional[str] = None, **overrides) -> Dict[str, Any]:
    """A world's calendar, from its year, its day, its moon and its orbit."""
    def setting(name, default):
        if name in overrides:
            return overrides[name]
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    year = float(setting("year_length_days", 365.25))
    day_hours = float(setting("day_length_hours", 24.0))
    clock = {
        "day": {
            "hours": round(day_hours, 4),
            "ratio_to_earth_day": round(day_hours / 24.0, 4),
        },
        "year": {
            "days": round(year, 4),
            "hours": round(year * day_hours, 2),
            "ratio_to_earth_year": round(year * day_hours / (365.25 * 24.0), 4),
        },
    }
    if setting("world_shape", "globe") == "flat":
        marks = _flat_marks(setting, year)
        still_sun = seasonless(cfg if cfg is not None else overrides, world_dir)
        return {"schema_version": SCHEMA_VERSION, **clock, "flat_world": True,
                "marks": marks, "seasons": [], **({"seasonless": True} if still_sun else {}), "month": None, "week": None,
                "intercalation": {"note": "This world has no moon to keep months by, so its year "
                                           "is divided by agreement rather than by observation."}}
    moon_orbit = float(setting("moon_orbital_period_days", 0.0))
    moonless = is_moonless(setting("moon_mass_lunar", 1.0)) or moon_orbit <= 0.0
    eccentricity = float(setting("orbital_eccentricity", 0.0))
    precession = {
        name: float(setting(name, 0.0))
        for name in ("precession_period_years", "precession_year",
                     "apsidal_precession_period_years")}
    # The orbit a climate ran under holds its closest approach as the
    # climate's phase; a setting is the author's longitude of periapsis.
    if "periapsis_phase_deg" in overrides:
        precession["periapsis_phase_deg"] = float(overrides["periapsis_phase_deg"])
    else:
        precession["periapsis_phase_deg"] = periapsis_phase_from_longitude(
            setting("longitude_of_periapsis_deg",
                    PERIAPSIS_LONGITUDE_AT_PHASE_ZERO_DEG))
    # A planet turned over wobbles the other way (world/orbit.py wobble_sense).
    precession["axial_tilt_deg"] = float(setting("axial_tilt_deg", 23.4))
    tilt = precession["axial_tilt_deg"]
    if orbital_state is None:
        periapsis = precessed_periapsis_phase_deg(precession)
    else:
        periapsis = orbital_state.precession_deg
        eccentricity = orbital_state.eccentricity
        tilt = orbital_state.obliquity_deg

    synodic = synodic_period_days(moon_orbit, year)
    has_moon = not moonless and math.isfinite(synodic) and synodic > 0.0

    # A sun that never moves in the sky (a spin locked 1:1 to the orbit, or a
    # disc's lamp over its hub) turns no seasons: the year has no solstices.
    still_sun = setting("illumination_mode", "rotating") == "fixed"
    marks = [] if still_sun else season_boundaries(year, eccentricity, periapsis)
    seasons = [] if still_sun else season_lengths(marks, year)

    lengths = [row["length_days"] for row in seasons] or [0.0]
    inequality = round(max(lengths) - min(lengths), 3)

    calendar: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, **clock,
        # A spin locked to the orbit has a sun that keeps its own time: two
        # orbits for 3:2, never for 1:1 (world/orbit.py solar_day_hours).
        "spin_orbit_resonance": str(setting("spin_orbit_resonance", "none") or "none"),
        "axial_tilt_deg": round(tilt, 3),
        "orbital_eccentricity": round(eccentricity, 5),
        "periapsis": closest_approach(periapsis),
        "marks": marks,
        "seasons": seasons,
    }
    if setting("world_shape", "globe") == "disc":
        # A disc has no north: its seasons are told at its hub, or on the
        # front of one with two faces (world/disc_shape.py).
        calendar["seasons_at"] = "front" if int(setting("disc_faces", 1) or 1) == 2 else "hub"
    from .author_seasons import by_light, choice
    author_seasons = {name: setting(name, None) for name in ("season_strength", "season_hold")}
    if still_sun:
        calendar["seasonless"] = True
    elif by_light(author_seasons):
        # The author's year stays near one season's warmth: its quarters are
        # told by the length of the days (world/author_seasons.py).
        calendar["seasons_by_light"] = True
        calendar["seasons_held"] = choice(author_seasons)[1]
    cycle = precession_cycle(precession["periapsis_phase_deg"],
                             signed_climatic_period_years(precession),
                             precession["precession_year"], resolved_phase=periapsis)
    if cycle is not None and not still_sun:
        calendar["precession"] = cycle

    if calendar["spin_orbit_resonance"] == "3:2":
        calendar["day"]["solar_day_hours"] = round(2.0 * year * day_hours, 2)
    elif calendar["spin_orbit_resonance"] == "1:1":
        calendar["day"]["solar_day_hours"] = None

    if not has_moon:
        calendar["month"] = None
        calendar["week"] = None
        calendar["intercalation"] = {
            "note": (("This world has no moon to keep months by" if moonless
                      else "This world's moon shows the same phase all year")
                     + ", so its year is divided by agreement rather than "
                     "by observation."),
        }
        calendar["season_inequality_days"] = inequality
        return calendar

    whole_months = max(1, int(round(year / synodic)))
    remainder = year - whole_months * synodic
    week = synodic / WEEK_QUARTERS

    calendar["month"] = {
        "synodic_days": round(synodic, 4),
        "orbital_days": round(moon_orbit, 4),
        "whole_months_in_a_year": whole_months,
        "note": ("A month is a moon: the synodic period is how long the moon "
                 "takes to return to the same phase, which is longer than its "
                 "orbit because the planet has moved meanwhile."),
    }
    calendar["week"] = {
        "days": round(week, 4),
        "whole_days": max(1, int(round(week))),
        "note": "The moon quartered — the divisions anyone can see.",
    }
    calendar["intercalation"] = _intercalation(year, synodic, whole_months,
                                               remainder, still_sun)
    calendar["season_inequality_days"] = inequality
    return calendar


ORBITAL_FORCING_FILE = "orbital_forcing.json"
SAVED_ORBIT_RANGES = {
    "obliquity_deg": (0.0, 180.0),
    "eccentricity": (0.0, 0.92),
    "precession_deg": (0.0, 360.0),
    "semi_major_axis_au": (0.01, math.inf),
}


def _valid_orbit(values) -> dict[str, float]:
    if not isinstance(values, Mapping):
        return {}
    result = {}
    for key, (low, high) in SAVED_ORBIT_RANGES.items():
        value = values.get(key)
        if (type(value) in (int, float) and math.isfinite(value)
                and low <= value <= high + 1e-7):
            result[key] = min(float(value), high)
    return result


def saved_climate_orbit(world_dir: str, *, archive_orbit=None) -> dict[str, float]:
    """Read the climate's solved orbit, with the numerical archive as fallback.

    The forcing record has the full-precision values. Older or partial
    projects may only have the corresponding numerical archive fields.
    Readers which already opened the archive can supply those fields.
    """
    import os
    from zipfile import BadZipFile

    from .manifest import load_json

    try:
        forcing = load_json(os.path.join(world_dir, ORBITAL_FORCING_FILE))
        recorded = _valid_orbit(forcing.get("orbital_state")) if isinstance(forcing, dict) else {}
    except (OSError, ValueError):
        recorded = {}
    if SAVED_ORBIT_RANGES.keys() <= recorded.keys():
        return recorded
    if archive_orbit is None:
        import numpy as np
        from .environment_maps import saved_orbit

        try:
            with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as archive:
                archive_orbit = saved_orbit(archive)
        except (OSError, ValueError, BadZipFile):
            archive_orbit = {}
    return {**_valid_orbit(archive_orbit), **recorded}


def world_calendar(world_dir: str, cfg) -> Dict[str, Any]:
    """A saved world's equinox-based calendar on its solved climate orbit, in
    the days its people count (:func:`counted_calendar`)."""
    return counted_calendar(turn_calendar(world_dir, cfg))


def turn_calendar(world_dir: str, cfg) -> Dict[str, Any]:
    """The same calendar in turns of the planet, whatever their length."""
    shape = cfg.get("world_shape") if isinstance(cfg, Mapping) else getattr(cfg, "world_shape", None)
    if shape == "flat":
        cal = build_calendar(cfg, world_dir=world_dir)
        cal["marks"] += _orbital_marks(world_dir, float(cal["year"]["days"]))
        from .ring_system import DEFAULT_SYZYGY_DAYS, syzygy_dates, system_for_ring_dir
        found = system_for_ring_dir(world_dir)
        if found is not None and found[1].get("system_mode") != "planet_ring":
            _root, system, ring = found
            clock = system.get("clock") or {}
            syz_period = float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
            year_days = float(cal["year"]["days"])
            dates = syzygy_dates(year_days, syz_period)
            cal["syzygy"] = {
                "system_name": str(system.get("name") or ""),
                "ring_id": str(ring["id"]),
                "ring_name": str(ring.get("name") or ring["id"]),
                "period_days": round(syz_period, 3),
                "cycles_per_year": round(year_days / syz_period, 3),
                "precession_enabled": bool(clock.get("precession_enabled", False)),
                "dates": [d["day"] for d in dates],
            }
            cal["marks"] = list(cal.get("marks") or []) + [
                {"id": f"syzygy_{d['cycle']}", "label": "System syzygy", "day_of_year": round(d["day"] - 1.0, 3)}
                for d in dates
            ]
        return cal
    override = saved_climate_orbit(world_dir)
    if isinstance(cfg, Mapping):
        # Fixed-state fallback uses the same authored config as the solver.
        from types import SimpleNamespace
        cfg = SimpleNamespace(**cfg)
    return build_calendar(cfg, orbital_state=fixed_orbital_state(cfg, override))


def _intercalation(year: float, synodic: float, whole_months: int,
                   remainder: float, seasonless: bool = False) -> Dict[str, Any]:
    """What is left over when whole months are laid against the year.

    Every real civilisation has had to answer this and none of them found a
    tidy answer, so the calendar states the problem instead of pretending a
    festival absorbs it.
    """
    drift_per_year = remainder
    if abs(drift_per_year) < 1e-9:
        return {"days_left_over": 0.0,
                "note": "The year is a whole number of months exactly."}
    years_to_a_month = abs(synodic / drift_per_year) if drift_per_year else 0.0
    return {
        "days_left_over": round(drift_per_year, 4),
        "years_until_a_whole_month_drifts": round(years_to_a_month, 2),
        "note": (
            f"{whole_months} months fall {abs(drift_per_year):.2f} days "
            f"{'short of' if drift_per_year > 0 else 'beyond'} the year. "
            f"Left uncorrected the months walk through the {'year' if seasonless else 'seasons'}, and a "
            "whole month has slipped after about "
            f"{years_to_a_month:.0f} years."),
    }


def date_for_day(calendar: Mapping[str, Any], day_of_year: float,
                 design: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Which month, week and season a given day of the year falls in.

    With a culture's calendar (world/calendar_designer.py) the result also
    carries ``named``: the date as that culture writes it ("3 Hearthmoon,
    412 AR"). A day past the first year names its own year.
    """
    year = float(calendar["year"]["days"])
    absolute = float(day_of_year)
    day = float(day_of_year) % year if year > 0 else 0.0

    season = None
    for row in calendar.get("seasons") or []:
        start = float(row["starts_on_day"])
        length = float(row["length_days"])
        if ((day - start) % year) < length:
            season = row["id"]
            break

    result: Dict[str, Any] = {
        "day_of_year": round(day, 3),
        "season": season,
    }
    if calendar.get("seasons_by_light"):
        result["by_light"] = True
    if calendar.get("seasons_at"):
        result["at"] = calendar["seasons_at"]
    month = calendar.get("month")
    if month:
        synodic = float(month["synodic_days"])
        index = int(day // synodic)
        into = day - index * synodic
        result["month_index"] = index
        result["day_of_month"] = round(into, 3)
        # Phase runs 0 at new moon to 0.5 at full and back.
        result["moon_phase"] = round((day % synodic) / synodic, 4)
    week = calendar.get("week")
    if week:
        result["day_of_week"] = int(day // float(week["days"])) % WEEK_QUARTERS
    if design is not None:
        from .calendar_designer import civil_date
        result["named"] = civil_date(design, calendar, absolute)
    return result


def describe(calendar: Mapping[str, Any]) -> List[str]:
    """A few readable lines about the calendar, for a dossier."""
    lines = [
        f"A day is {calendar['day']['hours']:.1f} hours "
        f"({calendar['day']['ratio_to_earth_day']:.2f} of Earth's).",
        f"A year is {calendar['year']['days']:.1f} local days.",
    ]
    if "solar_day_hours" in calendar["day"]:
        solar = calendar["day"]["solar_day_hours"]
        lines[0] = (
            f"The planet spins once every {calendar['day']['hours']:.1f} hours, "
            + ("but its sun takes two whole years to come back to the same "
               f"place in the sky ({solar / 24.0:,.1f} Earth days)."
               if solar else
               "always with the same face to its sun: there is no solar day."))
    turn = calendar["day"].get("turn_hours")
    if turn:
        lines[0] = lines[0].replace(f"{calendar['day']['hours']:.1f} hours", f"{turn:.1f} hours", 1)
        if "solar_day_hours" not in calendar["day"]:
            lines[0] = f"The planet turns once every {turn:.1f} hours."
        lines[1] = (f"So slow a turn is no day to live by: the calendar counts days of "
                    f"{calendar['day']['hours']:.0f} hours, and a year is {calendar['year']['days']:.1f} of them.")
    if calendar.get("seasons_by_light"):
        held = {"winter": "Winter's cold stays all year",
                "summer": "Summer's warmth stays all year"}.get(calendar.get("seasons_held"),
                                                              "Every month is about as warm as the last")
        lines.append(f"{held}, so the year is told by its light: the days lengthen and shorten.")
    if calendar.get("seasonless"):
        lines.append("The sun keeps the same path all year, so there are no seasons.")
    month = calendar.get("month")
    if month:
        lines.append(
            f"A month is {month['synodic_days']:.2f} days — the moon's own "
            f"period — and {month['whole_months_in_a_year']} of them nearly "
            "fill the year.")
        lines.append(calendar["intercalation"]["note"])
    else:
        lines.append(calendar["intercalation"]["note"])
    cycle = calendar.get("precession")
    if cycle:
        upcoming = next((row for row in cycle["turning_points"]
                         if row["years_from_simulated_year"] > 0.0),
                        cycle["turning_points"][0])
        lines.append(
            f"The seasons precess once every {cycle['period_years']:,.0f} "
            f"years: in about {upcoming['years_from_simulated_year']:,.0f} "
            f"years the closest approach falls at {upcoming['label']}.")
    syz = calendar.get("syzygy")
    if syz:
        lines.append(
            f"The {syz['system_name']} ring planes realign at syzygy every "
            f"{syz['period_days']:g} days ({syz['cycles_per_year']:g} cycles a year).")
    inequality = calendar.get("season_inequality_days", 0.0)
    if inequality > 1.0:
        lines.append(
            f"The seasons are unequal: the longest runs {inequality:.1f} days "
            "beyond the shortest, because the planet sweeps its orbit fastest "
            "when closest to its star.")
    return lines
