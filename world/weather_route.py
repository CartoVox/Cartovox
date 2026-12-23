"""Weather along a solved journey, by the day it leaves.

The travel planner solves *where* a journey goes; the weather year knows
*when* the sky and sea are kind. This joins them. Given a route the planner
already drew and the day it departs, it walks the route day by day through
the solved seasons and the seeded year of storms, and answers the questions a
harbour master or caravan master actually asks:

* what wind will we have, and is it with us or against us;
* which days are we in sea ice, in the rains, or over storm-prone water;
* which named storms of this year cross our path, and where;
* which departure days across the year are kindest, and which are foolish;
* for a ship, what tide the ports will have on the days we leave and arrive.

Everything is read from fields the world already has. The route is never
re-solved here, nothing is written beside the world, and the storms are the
same seeded year the Weather panel shows, so a captain who plans by the loop
and a captain who plans by this table are looking at the same weather. A
passage that runs on into the next year meets that year's own storms, the
Weather panel's year with the seed one higher (:func:`later_years`).
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .weather_events import (
    DayClock, category_for, normalise_option, normalise_seed, spin_latitude_at,
    storm_fuel, weather_events,
)
from .planar_grid import current_sheet, measuring, sheet_of
from .ui_text import Text, messages, unavailable_note
from .weather_year import (
    DEFAULT_STEPS, YearData, assert_year_current, date_label, load_year, normalise_steps,
)

WEATHER_ROUTE_SCHEMA_VERSION = 1
WEATHER_ROUTE_READING_VERSION = 4

# Ground annotations also read the forcing sidecar; weather options read the
# saved sheet. These guards cover a single calculation, not portable provenance.
ROUTE_INPUTS = ('world_data.npz', 'world_config.json', 'orbital_forcing.json',
                'weather_sheet.json')

#: How close a storm's daily position must pass to count as an encounter.
CYCLONE_REACH_KM = 450.0
FRONTAL_REACH_KM = 350.0
#: An iceberg this close to a ship's day counts as one sighted in its lanes.
ICEBERG_REACH_KM = 80.0

#: Sailing speed responds to the wind along the course, as the travel
#: planner already assumes for prevailing winds; land modes do not.
WIND_SPEED_EFFECT_PCT_PER_ALIGNMENT = 18.0

#: Rain above this share of the world's brightest seasonal rainfall counts as
#: a wet day for the party.
WET_DAY_SHARE = 0.45

DEFAULT_SWEEP = 24
MAX_SWEEP = 96
MAX_ROUTE_POINTS = 600
MAX_TRAVEL_DAYS = 400.0

#: The moon and the tide: springs at new and full, neaps at the quarters.
SPRING_WINDOW = 0.07


def _haversine_km(lat1, lon1, lat2, lon2, radius_km: float):
    """Km between places: round the globe, or straight across the sheet of
    the flat world being measured (world/planar_grid.py ``measuring``)."""
    sheet = current_sheet()
    if sheet is not None:
        return sheet.km(lat1, lon1, lat2, lon2)
    a1, a2 = np.deg2rad(lat1), np.deg2rad(lat2)
    dlat = a2 - a1
    dlon = np.deg2rad(np.asarray(lon2) - np.asarray(lon1))
    h = np.sin(dlat / 2.0) ** 2 + np.cos(a1) * np.cos(a2) * np.sin(dlon / 2.0) ** 2
    return 2.0 * radius_km * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))


def _clean_route(coordinates: Any, *, ends_east: bool = False) -> List[Tuple[float, float]]:
    """[lon, lat] pairs as the travel planner emits them, validated. The
    east edge of a flat world that ends there (``ends_east``) is not its
    west edge, as a globe's 180 is its -180."""
    if not isinstance(coordinates, (list, tuple)) or len(coordinates) < 2:
        raise ValueError("A route needs at least two points")
    if len(coordinates) > MAX_ROUTE_POINTS:
        raise ValueError(f"A route may carry at most {MAX_ROUTE_POINTS} points")
    out = []
    for point in coordinates:
        try:
            lon, lat = float(point[0]), float(point[1])
        except (TypeError, ValueError, IndexError) as exc:
            raise ValueError("Route points must be [longitude, latitude]") from exc
        if not (math.isfinite(lon) and math.isfinite(lat)) or abs(lat) > 90:
            raise ValueError("Route points must be finite coordinates")
        out.append((min(180.0, max(-180.0, lon)) if ends_east else ((lon + 180.0) % 360.0) - 180.0, lat))
    return out


def _clean_stages(value: Any, points: int) -> List[Tuple[int, float, bool]]:
    """The stages of a route whose parts take different times: for each, the
    index of its last point, its share of the days and whether it is sailed.
    Empty for a route travelled at one pace."""
    if not value:
        return []
    out: List[Tuple[int, float, bool]] = []
    try:
        for row in value:
            last, share = int(row["last"]), float(row["share"])
            if not (out[-1][0] if out else 0) < last < points or not 0.0 < share <= 1.0:
                raise ValueError("stage out of order")
            out.append((last, share, bool(row["sea"])))
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError("Route stages must run in order along the route") from exc
    total = sum(share for _last, share, _sea in out)
    if out[-1][0] != points - 1 or abs(total - 1.0) > 0.01:
        raise ValueError("Route stages must cover the whole route")
    return [(last, share / total, sea) for last, share, sea in out]


class RouteWalk:
    """Positions along a route at an even pace, with the heading at each; or,
    with ``stages`` (:func:`_clean_stages`), at each stage's own pace."""

    def __init__(self, route: Sequence[Tuple[float, float]], radius_km: float,
                 stages: Sequence[Tuple[int, float, bool]] = ()):
        self.points = list(route)
        self.sheet = current_sheet()
        lons = np.array([p[0] for p in route])
        lats = np.array([p[1] for p in route])
        legs = _haversine_km(lats[:-1], lons[:-1], lats[1:], lons[1:], radius_km)
        self.stages = []
        begin = done = 0
        for last, share, sea in stages:
            # Each stage fills its own share of the days, whatever its length.
            length = float(legs[begin:last].sum())
            legs[begin:last] = share * (legs[begin:last] / length if length > 0 else 1.0 / (last - begin))
            begin, done = last, done + share
            self.stages.append((done, sea))
        self.cumulative = np.concatenate([[0.0], np.cumsum(legs)])
        self.total_km = float(self.cumulative[-1])

    def at_sea(self, fraction: float) -> Optional[bool]:
        """Whether the stage at a share of the way sails, where the route
        says; None where it does not."""
        for until, sea in self.stages:
            if fraction <= until:
                return sea
        return self.stages[-1][1] if self.stages else None

    def position(self, fraction: float) -> Tuple[float, float, float, float]:
        """(lat, lon, east_heading, north_heading) at a share of the way."""
        fraction = min(1.0, max(0.0, float(fraction)))
        target = fraction * self.total_km
        index = int(np.searchsorted(self.cumulative, target, side="right") - 1)
        index = max(0, min(index, len(self.points) - 2))
        a, b = self.points[index], self.points[index + 1]
        leg = float(self.cumulative[index + 1] - self.cumulative[index])
        t = 0.0 if leg <= 1e-9 else (target - float(self.cumulative[index])) / leg
        if self.sheet is not None:
            east, north = (float(v) for v in self.sheet.offsets(a[1], a[0], b[1], b[0]))
            norm = math.hypot(east, north) or 1.0
            lat, lon = self.sheet.step(a[1], a[0], east * t, north * t) or (b[1], b[0])
            return lat, lon, east / norm, north / norm
        dlon = ((b[0] - a[0] + 180.0) % 360.0) - 180.0
        lon = ((a[0] + dlon * t + 180.0) % 360.0) - 180.0
        lat = a[1] + (b[1] - a[1]) * t
        east = dlon * math.cos(math.radians((a[1] + b[1]) / 2.0))
        north = b[1] - a[1]
        norm = math.hypot(east, north) or 1.0
        return lat, lon, east / norm, north / norm


def _cell(year: YearData, lat: float, lon: float) -> Tuple[int, int]:
    height, width = year.shape
    row = int(min(height - 1, max(0, math.floor((90.0 - lat) / 180.0 * height))))
    if year.sheet is not None and not year.sheet.wraps:
        return row, min(width - 1, max(0, int((lon + 180.0) / 360.0 * width)))
    col = int(math.floor(((lon + 180.0) % 360.0) / 360.0 * width)) % width
    return row, col


def _blend_at(year: YearData, field: str, phase: float, row: int, col: int) -> float:
    from .weather_year import blended_field
    return blended_field(year, field, phase, cell=(row, col))


def _compass(u: float, v: float) -> str:
    angle = math.degrees(math.atan2(u, v)) % 360.0
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int(round(angle / 45.0)) % 8]


def _moon_state(phase: Optional[float], spring_to_neap: Optional[float] = None
                ) -> Tuple[str, float]:
    """Spring or neap, and the share of the saved range the tide reaches.

    The saved coastal range is the spring range (the moon's and the star's
    tides in step), so a spring tide reaches all of it and a neap
    1 / ``spring_to_neap`` of it -- the tide model's own ratio, 2.7 on an
    Earth-like world. No phase means a calendar with no months: a world
    without a moon, whose tide is its star's alone, or a moon that shows one
    phase all year. Either way the tide reaches the same range every day.
    """
    if phase is None:
        return "no spring or neap tides", 1.0
    value = float(phase) % 1.0
    ratio = float(spring_to_neap) if spring_to_neap and spring_to_neap >= 1.0 else 2.7
    neap = 1.0 / ratio
    # Range swells at new and full moon and shrinks at the quarters.
    factor = (1.0 + neap) / 2.0 + (1.0 - neap) / 2.0 * math.cos(4.0 * math.pi * value)
    distance_to_syzygy = min(value, abs(value - 0.5), 1.0 - value)
    distance_to_quarter = min(abs(value - 0.25), abs(value - 0.75))
    if distance_to_syzygy <= SPRING_WINDOW:
        return "spring tide", factor
    if distance_to_quarter <= SPRING_WINDOW:
        return "neap tide", factor
    return "between springs and neaps", factor


class StormField:
    """Every daily storm position of the year, ready for vector lookups."""

    def __init__(self, events: Sequence[Dict[str, Any]]):
        days, lats, lons, winds, gusts, owners = [], [], [], [], [], []
        for index, event in enumerate(events):
            for point in event.get("track") or []:
                days.append(float(point["day"]))
                lats.append(float(point["lat"]))
                lons.append(float(point["lon"]))
                winds.append(float(point["wind"]))
                gusts.append(float(point.get("gust", point["wind"])))
                owners.append(index)
        self.events = list(events)
        self.days = np.asarray(days, dtype=float)
        self.lats = np.asarray(lats, dtype=float)
        self.lons = np.asarray(lons, dtype=float)
        self.winds = np.asarray(winds, dtype=float)
        self.gusts = np.asarray(gusts, dtype=float)
        self.owners = np.asarray(owners, dtype=int)

    def near(self, day: float, lat: float, lon: float, year_days: float,
             radius_km: float) -> List[Dict[str, Any]]:
        if self.days.size == 0:
            return []
        gap = np.abs(((self.days - day + year_days / 2.0) % year_days) - year_days / 2.0)
        candidates = np.nonzero(gap <= 1.0)[0]
        if candidates.size == 0:
            return []
        distance = _haversine_km(lat, lon, self.lats[candidates],
                                 self.lons[candidates], radius_km)
        found: Dict[int, Dict[str, Any]] = {}
        for offset, index in enumerate(candidates):
            event = self.events[int(self.owners[index])]
            reach = CYCLONE_REACH_KM if event["kind"] == "cyclone" else FRONTAL_REACH_KM
            km = float(distance[offset])
            if km > reach:
                continue
            owner = int(self.owners[index])
            if owner not in found or km < found[owner]["distance_km"]:
                found[owner] = {
                    "id": event["id"], "name": event.get("name"),
                    "kind": event["kind"], "category": event.get("category"),
                    "distance_km": round(km),
                    "wind": round(float(self.winds[index]), 1),
                    "gust": round(float(self.gusts[index]), 1),
                }
        return sorted(found.values(), key=lambda row: row["distance_km"])


class IcebergField:
    """This year's drifting icebergs (world/sea_ice_year.py), day by day."""

    def __init__(self, bergs: Sequence[Dict[str, Any]]):
        days, lats, lons, owners = [], [], [], []
        for index, berg in enumerate(bergs):
            for point in berg.get("track") or []:
                days.append(float(point["day"]))
                lats.append(float(point["lat"]))
                lons.append(float(point["lon"]))
                owners.append(index)
        self.bergs = list(bergs)
        self.days = np.asarray(days, dtype=float)
        self.lats = np.asarray(lats, dtype=float)
        self.lons = np.asarray(lons, dtype=float)
        self.owners = np.asarray(owners, dtype=int)

    def near(self, day: float, lat: float, lon: float, year_days: float,
             radius_km: float) -> List[str]:
        if self.days.size == 0:
            return []
        gap = np.abs(((self.days - day + year_days / 2.0) % year_days) - year_days / 2.0)
        candidates = np.nonzero(gap <= 0.5)[0]
        if candidates.size == 0:
            return []
        distance = np.atleast_1d(_haversine_km(lat, lon, self.lats[candidates],
                                               self.lons[candidates], radius_km))
        return sorted({self.bergs[int(self.owners[i])]["id"]
                       for i, km in zip(candidates, distance) if km <= ICEBERG_REACH_KM})


class ExtremeField:
    """This year's heatwaves and cold snaps, for "is this place in one today"."""

    def __init__(self, events: Sequence[Dict[str, Any]]):
        self.events = [e for e in events if e.get("kind") in ("heatwave", "cold_snap")]

    def at(self, day: float, lat: float, lon: float, year_days: float,
           radius_km: float) -> List[Dict[str, Any]]:
        found = []
        for event in self.events:
            since = (day - float(event["start_day"])) % year_days
            if since >= float(event["days"]):
                continue
            km = float(_haversine_km(lat, lon, event["lat"], event["lon"], radius_km))
            if km > float(event["radius_km"]):
                continue
            hot = event["kind"] == "heatwave"
            found.append({"id": event["id"], "kind": event["kind"],
                          "temperature_c": event["peak_c"] if hot else event["low_c"],
                          "distance_km": round(km)})
        return found


def _rain_reference(year: YearData) -> float:
    lo, hi = year.bounds["rain"]
    return max(hi, 1e-6)


def walk_departure(year: YearData, clock: DayClock, walk: RouteWalk,
                   storms: StormField, radius_km: float, mode: str,
                   departure_day: float, travel_days: float,
                   detail: bool, sea_at=None,
                   extremes: Optional[ExtremeField] = None,
                   bergs: Optional[IcebergField] = None,
                   later: Sequence[Tuple[StormField, Optional[ExtremeField], Optional[IcebergField]]] = ()
                   ) -> Dict[str, Any]:
    """One departure: the day-by-day weather and its summary. ``sea_at(lat,
    lon)`` says whether a point is at sea on finer ground than the world's
    (a region's), or None to ask the world's cell. ``later`` holds the
    storms, spells and icebergs of each following year (:func:`later_years`):
    a day past the year's end meets its own year's, not the departure
    year's again."""
    year_days = clock.year_days
    from .calendar import date_for_day
    elapsed = fraction = 0.0
    rain_reference = _rain_reference(year)
    ship = mode == "ship"

    timeline: List[Dict[str, Any]] = []
    alignment_days = fuel_days = 0.0
    ice_days = wet_days = headwind_days = sea_days = 0
    encounters: Dict[str, Dict[str, Any]] = {}
    worst_wind = worst_gust = 0.0
    heat_days = cold_days = 0.0
    sighted: set = set()
    from .sea_ice_year import EXTENT_CONCENTRATION, concentration_at

    while True:
        k = round(elapsed, 3)
        lat, lon, east, north = walk.position(fraction)
        day = (departure_day + elapsed) % year_days
        # Which year of the journey this day falls in, and its weather.
        turn = int((departure_day + elapsed) // year_days)
        storms_now, extremes_now, bergs_now = (
            (storms, extremes, bergs) if turn <= 0 or not later
            else later[min(turn, len(later)) - 1])
        phase = clock.phase_for_day(day)
        row, col = _cell(year, lat, lon)
        at_sea = walk.at_sea(fraction)
        if at_sea is None and sea_at is not None:
            at_sea = sea_at(lat, lon)
        if at_sea is None:
            at_sea = not bool(year.land[row, col])
        u = _blend_at(year, "wind_u", phase, row, col)
        v = _blend_at(year, "wind_v", phase, row, col)
        speed = math.hypot(u, v)
        alignment = ((u * east + v * north) / speed) if speed > 1e-9 else 0.0
        temperature = _blend_at(year, "temperature", phase, row, col)
        rain = _blend_at(year, "precip_raw", phase, row, col) / rain_reference
        # Sea ice as the year grew it (world/sea_ice_year.py), not a contour.
        ice = at_sea and concentration_at(year, phase, row, col) >= EXTENT_CONCENTRATION
        bergs_near = (bergs_now.near(day, lat, lon, year_days, radius_km)
                      if bergs_now is not None and at_sea else [])
        sighted.update((turn, berg) if turn > 0 else berg for berg in bergs_near)
        fuel = (storm_fuel(temperature, spin_latitude_at(year, lat, row), year.storm_shift_c)
                if at_sea else 0.0)
        near = storms_now.near(day, lat, lon, year_days, radius_km)
        if turn > 0 and later:
            near = [{**hit, "years_after_departure": turn} for hit in near]
        for hit in near:
            key = f"{turn}:{hit['id']}" if turn > 0 and later else hit["id"]
            if key not in encounters or hit["distance_km"] < encounters[key]["distance_km"]:
                encounters[key] = {**hit, "day": k, "lat": round(lat, 2), "lon": round(lon, 2)}
            worst_wind = max(worst_wind, hit["wind"])
            worst_gust = max(worst_gust, hit["gust"])
        spells = extremes_now.at(day, lat, lon, year_days, radius_km) if extremes_now else []
        speed_factor = 1.0 + (alignment * WIND_SPEED_EFFECT_PCT_PER_ALIGNMENT / 100.0 if ship else 0.0)
        remaining = max(0.0, (1.0 - fraction) * travel_days / speed_factor)
        duration = min(1.0, remaining)
        if duration > 0:
            alignment_days += alignment * duration if ship else 0.0
            if at_sea:
                sea_days += duration
                fuel_days += fuel * duration
            if ice:
                ice_days += duration
            if rain >= WET_DAY_SHARE:
                wet_days += duration
            if ship and alignment < -0.2:
                headwind_days += duration
            if any(row["kind"] == "heatwave" for row in spells):
                heat_days += duration
            if any(row["kind"] == "cold_snap" for row in spells):
                cold_days += duration
        if detail:
            date = date_for_day(year.calendar, round(day, 3))
            timeline.append({
                "day": k,
                "day_of_year": round(day, 1),
                "date": _label(day, date),
                "northern_season": date.get("season"),
                **({"by_light": True} if date.get("by_light") else {}),
                "lat": round(lat, 2), "lon": round(lon, 2),
                "at_sea": at_sea,
                "wind_ms": round(speed, 1),
                "wind_toward": _compass(u, v),
                "alignment": round(alignment, 2),
                "temperature_c": round(temperature, 1),
                "rain": round(rain, 2),
                "ice": bool(ice),
                "storm_index": round(fuel, 2),
                "storms": near,
                "gust_ms": max((hit["gust"] for hit in near), default=None),
                "extremes": spells,
                "icebergs": bergs_near,
            })

        if fraction >= 1.0:
            break
        elapsed += duration
        fraction = 1.0 if remaining <= 1.0 else min(1.0, fraction + duration * speed_factor / travel_days)

    adjusted_days = elapsed
    mean_alignment = alignment_days / elapsed if elapsed else 0.0
    wind_effect = (travel_days / elapsed - 1.0) * 100.0 if ship and elapsed else 0.0
    storm_mean = fuel_days / sea_days if sea_days else 0.0
    ice_share = ice_days / elapsed if elapsed else 0.0
    headwind_share = headwind_days / elapsed if elapsed else 0.0
    wet_share = wet_days / elapsed if elapsed else 0.0
    cyclones = [row for row in encounters.values() if row["kind"] == "cyclone"]
    fronts = [row for row in encounters.values() if row["kind"] == "frontal"]
    risk = min(1.0, 0.55 * storm_mean + 0.3 * ice_share
               + (0.15 * headwind_share if ship else 0.15 * wet_share)
               + 0.12 * min(3, len(cyclones)) + 0.03 * min(4, len(fronts))
               + 0.06 * min(3, len(sighted)))
    verdict = ("fair" if risk < 0.18 else "unsettled" if risk < 0.42
               else "dangerous")
    arrival_day = (departure_day + adjusted_days) % year_days
    arrival = date_for_day(year.calendar, round(arrival_day, 3))
    summary = {
        "departure_day": round(departure_day, 1),
        "departure_date": _label(departure_day,
                                 date_for_day(year.calendar, round(departure_day, 3))),
        "arrival_day": round(arrival_day, 1),
        "arrival_date": _label(arrival_day, arrival),
        "travel_days": round(travel_days, 1),
        "adjusted_days": round(adjusted_days, 1),
        "wind_effect_pct": round(wind_effect, 1),
        "mean_alignment": round(mean_alignment, 3),
        "headwind_share": round(headwind_share, 3),
        "sea_days": round(sea_days, 1),
        "ice_days": round(ice_days, 1),
        "icebergs": len(sighted),
        "wet_share": round(wet_share, 3),
        "storm_index_mean": round(storm_mean, 3),
        "cyclones": len(cyclones),
        "fronts": len(fronts),
        "worst_storm_wind": round(worst_wind, 1),
        "worst_gust_ms": round(worst_gust, 1),
        "heatwave_days": round(heat_days, 1),
        "cold_snap_days": round(cold_days, 1),
        "worst_category": category_for(worst_wind) if cyclones else None,
        "risk": round(risk, 3),
        "verdict": verdict,
    }
    result = {"summary": summary}
    if detail:
        result["timeline"] = timeline
        result["encounters"] = sorted(encounters.values(),
                                      key=lambda row: (row["day"], row["distance_km"]))
    return result


def _label(day: float, date: Dict[str, Any]) -> str:
    return date_label(day, date)


def say_dates(result: Dict[str, Any]) -> Dict[str, Any]:
    """Each date of a journey's weather with its message beside it
    (world/ui_text.py), so Travel says the dates in the reader's language.
    Called again by whoever rewrites a date afterwards (a region's
    southern seasons, world/region_travel.py)."""
    chosen = result.get("chosen") or {}
    records = [(chosen.get("summary"), ("departure_date", "arrival_date"))]
    records += [(row, ("date",)) for row in chosen.get("timeline") or []]
    records += [(row, ("departure_date",)) for row in result.get("sweep") or []]
    for record, fields in records:
        if not record:
            continue
        said = messages(record, fields)
        if said:
            record["i18n"] = said
        else:
            record.pop("i18n", None)
    return result


def _tide_window(year: YearData, name: str, lat: float, lon: float,
                 day: float, radius: int = 3) -> Dict[str, Any]:
    from .calendar import date_for_day
    row, col = _cell(year, lat, lon)
    tide = 0.0
    if year.coastal_tide_m is not None:
        # The port's own shore: the nearest cell with a recorded range, not
        # the largest range anywhere within reach (an estuary 80 km off).
        height, width = year.shape
        best = None
        for dr in range(-radius, radius + 1):
            r = row + dr
            if not 0 <= r < height:
                continue
            for dc in range(-radius, radius + 1):
                value = float(year.coastal_tide_m[r, (col + dc) % width])
                if value > 0 and (best is None or dr * dr + dc * dc < best[0]):
                    best = (dr * dr + dc * dc, value)
        tide = best[1] if best else 0.0
    date = date_for_day(year.calendar, round(day % year.orbit["year_length_days"], 3))
    phase = date.get("moon_phase")
    state, factor = _moon_state(phase, year.orbit.get("spring_to_neap"))
    month = (year.calendar.get("month") or {}).get("synodic_days")
    next_spring = None
    if month and phase is not None:
        to_new = (1.0 - float(phase)) % 1.0
        to_full = (0.5 - float(phase)) % 1.0
        next_spring = round(min(to_new, to_full) * float(month), 1)
    return {
        "name": name,
        "lat": round(lat, 2), "lon": round(lon, 2),
        "typical_range_m": round(tide, 1),
        "moon_phase": phase,
        "state": state,
        "range_factor": round(factor, 2),
        "expected_range_m": round(tide * factor, 1),
        "days_to_next_spring_tide": next_spring,
        **_solved_tide(year, lat, lon, day),
    }


def _solved_tide(year: YearData, lat: float, lon: float, day: float) -> Dict[str, Any]:
    """The day's high and low waters and the hours the sea stands above its
    mean at a port, from the tide solved on the world's sea floor
    (world/tide_year.py); nothing where the world has none."""
    from .tide_year import harbour_day
    table = harbour_day(year, (90.0 - float(lat)) / 180.0,
                        ((float(lon) + 180.0) % 360.0) / 360.0,
                        day % year.orbit["year_length_days"])
    return {"solved_tide": table} if table else {}


def later_years(world_dir: str, seed: int, steps: int, frequency, intensity, variability,
                revision, count: int) -> List[Tuple[StormField, ExtremeField, IcebergField]]:
    """The storms, spells and icebergs of the ``count`` years after the
    departure year's: each year is seeded one on from the year before (the
    Weather panel shows the year after with its weather seed one higher), so
    a journey into a new year meets that year's storms."""
    out = []
    for offset in range(1, count + 1):
        year = weather_events(world_dir, seed=(int(seed) + offset) % 2**31, steps=steps,
                              frequency=frequency, intensity=intensity,
                              variability=variability, revision=revision)
        out.append((StormField(year.get("events") or []),
                    ExtremeField((year.get("extremes") or {}).get("events") or []),
                    IcebergField((year.get("ice") or {}).get("icebergs") or [])))
    return out


def route_weather(world_dir: str, coordinates: Any, travel_days: Any,
                  mode: str = "ship", departure_day: Any = None,
                  seed: Any = None, steps: Any = DEFAULT_STEPS,
                  frequency: Any = None, intensity: Any = None,
                  variability: Any = None, sweep: Any = DEFAULT_SWEEP,
                  start_name: str = "", end_name: str = "",
                  sea_at=None, stages: Any = None) -> Dict[str, Any]:
    """Weather for one departure of a solved route, and the year's
    alternatives; ``sea_at`` as :func:`walk_departure` takes it, ``stages``
    as :func:`_clean_stages`."""
    sheet = sheet_of(world_dir)
    route = _clean_route(coordinates, ends_east=sheet is not None and not sheet.wraps)
    stages = _clean_stages(stages, len(route))
    try:
        days = float(travel_days)
    except (TypeError, ValueError) as exc:
        raise ValueError("travel_days must be a number") from exc
    if not math.isfinite(days) or days <= 0:
        raise ValueError("travel_days must be greater than 0")
    if days > MAX_TRAVEL_DAYS:
        note = Text("Weather planning is available for journeys up to "
                    "{limit} days; this route takes {days} days.",
                    limit=f"{MAX_TRAVEL_DAYS:g}", days=f"{days:g}")
        return {
            "schema_version": WEATHER_ROUTE_SCHEMA_VERSION,
            "available": False,
            "note": note,
            "i18n": {"note": note.message()},
        }
    mode = str(mode or "ship")
    try:
        sweep_count = int(sweep)
    except (TypeError, ValueError) as exc:
        raise ValueError("sweep must be a whole number") from exc
    if sweep_count < 4 or sweep_count > MAX_SWEEP:
        raise ValueError(f"sweep must be between 4 and {MAX_SWEEP}")
    count = normalise_steps(steps)
    from .freshness import input_stamp
    source_stamp = input_stamp(world_dir, ROUTE_INPUTS)
    from .weather_sheet import resolve_weather_options
    resolved = resolve_weather_options(
        world_dir, seed=seed, frequency=frequency, intensity=intensity,
        variability=variability)
    seed, frequency, intensity, variability = (
        resolved["seed"], resolved["frequency"], resolved["intensity"],
        resolved["variability"])
    for name, value in (("frequency", frequency), ("intensity", intensity),
                        ("variability", variability)):
        normalise_option(name, value)

    try:
        year = load_year(world_dir)
    except LookupError as exc:
        return {"schema_version": WEATHER_ROUTE_SCHEMA_VERSION,
                "available": False, **unavailable_note(exc)}

    seed_value = normalise_seed(seed, year.world_seed)
    clock = DayClock(year)
    year_days = clock.year_days
    if departure_day is None or departure_day == "":
        departure = 0.0
    else:
        try:
            departure = float(departure_day)
        except (TypeError, ValueError) as exc:
            raise ValueError("departure_day must be a number") from exc
        if not math.isfinite(departure):
            raise ValueError("departure_day must be finite")
        departure = departure % year_days

    storms_year = weather_events(world_dir, seed=seed_value, steps=count,
                                 frequency=frequency, intensity=intensity,
                                 variability=variability, revision=year.source_revision)
    with measuring(year.sheet):
        return _read_route(world_dir, year, clock, route, mode, days, departure, seed_value, count,
                           (frequency, intensity, variability), storms_year, sweep_count,
                           (start_name, end_name), sea_at, resolved["sheet_saved"], source_stamp, stages)


def _read_route(world_dir: str, year: YearData, clock: DayClock, route, mode: str, days: float,
                departure: float, seed_value: int, count: int, options, storms_year: Dict[str, Any],
                sweep_count: int, names: Tuple[str, str], sea_at, sheet_saved: bool,
                source_stamp, stages=()) -> Dict[str, Any]:
    """The checked journey read day by day, measured where it is (a flat
    world's on its sheet)."""
    from .freshness import input_stamp
    frequency, intensity, variability = options
    start_name, end_name = names
    radius_km, year_days = year.radius_km, clock.year_days
    storms = StormField(storms_year.get("events") or [])
    spells = ExtremeField((storms_year.get("extremes") or {}).get("events") or [])
    bergs = IcebergField((storms_year.get("ice") or {}).get("icebergs") or [])
    walk = RouteWalk(route, radius_km, stages)
    # A departure late in the year runs on into the next: the years the
    # latest departure of the sweep reaches, each with its own storms. The
    # slowest journey takes about twice its planned days against the wind.
    reach = int((year_days + 2.0 * days) // year_days)
    later = later_years(world_dir, seed_value, count, frequency, intensity, variability,
                        year.source_revision, reach)

    chosen = walk_departure(year, clock, walk, storms, radius_km, mode,
                            departure, days, detail=True, sea_at=sea_at, extremes=spells,
                            bergs=bergs, later=later)
    # Open desert ashore: how hot the ground is at midday on each day of it,
    # which is what decides whether a party can walk through the middle of
    # the day (black sand cannot be crossed at noon; white gypsum can).
    from .desert_ground import annotate_journey
    # Not on a flat world: the reading is of a globe's sun at a latitude.
    ground = (annotate_journey(world_dir, chosen.get("timeline") or [], clock.phase_for_day)
              if year.sheet is None else None)
    if ground is not None:
        chosen["summary"].update(ground)

    sweep_rows = []
    # The sweep counts no spells, the departure year's or a later one's.
    quiet_later = [(storms_k, None, bergs_k) for storms_k, _spells, bergs_k in later]
    for index in range(sweep_count):
        day = (index / sweep_count) * year_days
        row = walk_departure(year, clock, walk, storms, radius_km, mode,
                             day, days, detail=False, sea_at=sea_at, bergs=bergs,
                             later=quiet_later)["summary"]
        sweep_rows.append({
            "index": index,
            "departure_day": row["departure_day"],
            "departure_date": row["departure_date"],
            "risk": row["risk"],
            "verdict": row["verdict"],
            "adjusted_days": row["adjusted_days"],
            "wind_effect_pct": row["wind_effect_pct"],
            "ice_days": row["ice_days"],
            "icebergs": row["icebergs"],
            "cyclones": row["cyclones"],
            "fronts": row["fronts"],
            "storm_index_mean": row["storm_index_mean"],
        })
    ranked = sorted(sweep_rows, key=lambda row: (row["risk"], row["adjusted_days"]))
    best = ranked[:3]
    worst = ranked[-1] if ranked else None

    tides = None
    if mode == "ship":
        start_lon, start_lat = route[0]
        end_lon, end_lat = route[-1]
        tides = [
            _tide_window(year, start_name or "Departure port", start_lat, start_lon,
                         departure),
            _tide_window(year, end_name or "Arrival port", end_lat, end_lon,
                         departure + chosen["summary"]["adjusted_days"]),
        ]

    assert_year_current(year)
    if input_stamp(world_dir, ROUTE_INPUTS) != source_stamp:
        raise ValueError("Saved weather inputs changed while reading; refresh the journey weather")
    return say_dates({
        "schema_version": WEATHER_ROUTE_SCHEMA_VERSION,
        "reading_version": WEATHER_ROUTE_READING_VERSION,
        "climate_revision": year.source_revision,
        "radius_km": radius_km,
        "options": dict(storms_year['options']),
        "available": True,
        "seed": seed_value,
        "sheet_saved": sheet_saved,
        "mode": mode,
        "steps": count,
        "year_days": year_days,
        "route_km": round(walk.total_km),
        "original_route": [list(point) for point in route],
        "storm_year": {
            "cyclones": storms_year["summary"]["cyclones"],
            "frontal": storms_year["summary"]["frontal"],
        },
        "chosen": chosen,
        "sweep": sweep_rows,
        "best_departures": best,
        "worst_departure": worst,
        "tides": tides,
        "note": ("Weather read from this world's solved seasons and the seeded "
                 f"year of storms (weather seed {seed_value}"
                 + (", from the saved weather sheet" if sheet_saved else "")
                 + "; a day in the next year meets that year's storms, the weather "
                 "seed one higher). The route is the one the planner drew; only the day it "
                 "leaves changes here. Nothing is a forecast, and nothing is "
                 "written to the world."),
    })
