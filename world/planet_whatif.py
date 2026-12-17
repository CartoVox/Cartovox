"""The planet what-if: another tilt, day, star or orbit, seen before it is built.

An author with a built world asks "what if the axis leaned further?" or
"what if the sun were an orange dwarf?" and, until now, found out by
rebuilding the world. Web tools with live sliders answer the question on a
blank sphere or on Earth; this answers it on the author's own ground.

The world's saved terrain is solved twice on the quick look's coarse grid
(world/quick_look.py): once as the world is (the same "before" the sculpt
quick look uses, cached per revision) and once with the changed planet. Both
go through the whole coarse cascade -- climate, rivers, biomes -- and then
Köppen's classes, so the two pictures differ only by what the author
changed. The answer carries both pictures of each reading (Köppen, biomes,
temperature, rain), the settings it ran with and a short account of what
changed, every number of which is measured from the two solved grids.

It writes nothing. Applying is the Climate Lab's rebuild
(studio_routes/jobs.py ``post_climate_apply``) with the same settings,
reviewed before it starts.
"""
from __future__ import annotations

import dataclasses
import math
import os
import threading
import time
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .ui_text import Figure, Joined, Text, sidecars

SCHEMA_VERSION = 1

#: The planet's settings a what-if may change, in the order the panel shows
#: them. Each is bounded by world/config.py LIMITS.
FIELDS = ("axial_tilt_deg", "day_length_hours", "year_length_days",
          "star_luminosity_solar", "star_mass_solar", "orbital_distance_au",
          "orbital_eccentricity")

#: Main-sequence stars an author can pick by kind: (id, name, mass in Suns).
#: The luminosity follows the mass (world/orbit.py main_sequence_luminosity).
STAR_TYPES = (
    ("M", "Red dwarf (M)", 0.4),
    ("K", "Orange dwarf (K)", 0.75),
    ("G", "Yellow dwarf, as the Sun (G)", 1.0),
    ("F", "Yellow-white star (F)", 1.3),
    ("A", "White star (A)", 1.9),
)

#: Köppen classes the account names one by one, and the groups it names
#: by their first letter.
NAMED_CLASSES = ("Af", "Am", "BWh", "BWk", "ET", "EF")
GROUPS = (("A", "Tropical climates"), ("B", "Dry climates"),
          ("C", "Temperate climates"), ("D", "Continental climates"),
          ("E", "Polar climates"))

#: Belts whose latitude the account follows: (id, name, Köppen codes).
BELTS = (
    ("rain", "tropical rain belt", ("Af", "Am")),
    ("monsoon", "monsoon belt", ("Am", "Aw", "Cwa", "Cwb", "Dwa", "Dwb")),
    ("desert", "desert belt", ("BWh", "BWk")),
    ("temperate", "temperate belt", ("Cfa", "Cfb", "Csa", "Csb")),
)

#: Smallest changes worth a line: a share of the land in points, degrees of
#: latitude, degrees Celsius and per cent of rain.
SHARE_POINTS = 2.0
BELT_DEGREES = 1.5
TEMPERATURE_DEGREES = 0.5
RAIN_PERCENT = 3.0
#: Ground below this height is lowland, where the polar edge is read.
LOWLAND_M = 1000.0
#: Lines in the account, at most.
SUMMARY_LINES = 7

# One what-if solves at a time: two at once would each take twice as long.
_SOLVE_LOCK = threading.Lock()
# The newest request per world. A slider dragged on asks again before the
# last answer is back; a request that a newer one overtook while it waited
# for the solver gives way instead of solving a planet nobody is looking at.
_LATEST: Dict[str, int] = {}
_LATEST_LOCK = threading.Lock()
# Planets already solved, per world revision and settings: stepping back to
# a setting just seen answers at once.
_AFTER_CACHE: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
_AFTER_CACHE_SIZE = 6

#: How the changed planet is solved. Two climate solves, as a build makes
#: (the first's soil year is what the land evaporates in the second), or
#: one that keeps the saved world's soil year. Chosen by the agreement
#: measured against full builds (docs/design/pw1-planet-whatif.md):
#: on 6 seeds x 3 tilts the double solve keeps 74-80% Köppen agreement,
#: the single one 68-78% at half the time.
DOUBLE_SOLVE = True


class Unavailable(ValueError):
    """This world cannot be previewed this way (a flat sheet, a moon)."""


class Superseded(RuntimeError):
    """A newer what-if on the same world arrived while this one waited."""


def _saved_config(world_dir: str):
    from .config import load_saved_config
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not saved:
        raise FileNotFoundError("This world has no saved configuration")
    cfg, _report = load_saved_config(saved)
    return cfg


def _availability(cfg) -> Optional[Text]:
    shape = str(getattr(cfg, "world_shape", "globe") or "globe")
    if shape != "globe":
        return Text("The planet what-if reads a globe's tilt, day and orbit; this world "
                    "is not a globe.")
    if getattr(cfg, "exomoon_enabled", False):
        return Text("This world is a moon: its year and its sun are its host planet's.")
    return None


def _locked(cfg) -> bool:
    from .orbit import spin_orbit_fields
    return bool(spin_orbit_fields(cfg))


def describe(world_dir: str) -> Dict[str, Any]:
    """The world's own value of each setting, its bounds and the star kinds:
    what the panel starts its sliders from. Reads the config only."""
    from .config import LIMITS
    from .orbit import main_sequence_luminosity
    cfg = _saved_config(world_dir)
    reason = _availability(cfg)
    return sidecars({
        "schema_version": SCHEMA_VERSION,
        "available": reason is None,
        **({"reason": reason} if reason is not None else {}),
        "settings": {name: getattr(cfg, name) for name in FIELDS},
        "limits": {name: list(LIMITS[name]) for name in FIELDS},
        # A spin locked to the orbit takes its day and year from the orbit
        # (world/orbit.py spin_orbit_fields), so they are not the author's.
        "spin_locked": _locked(cfg),
        "star_types": [{"id": key, "name": Text(name), "mass_solar": mass,
                        "luminosity_solar": round(main_sequence_luminosity(mass), 4)}
                       for key, name, mass in STAR_TYPES],
    })


def _number(name: str, value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def resolve(cfg, changes: Mapping[str, Any], *, year_follows_orbit: bool = False
            ) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]:
    """The settings a what-if runs with: ``(fields, clamped, rejected)``.

    ``fields`` holds every setting that differs from the world's, each
    bounded by world/config.py LIMITS (``clamped`` names any that had to
    be moved into bounds, with the value asked for). With
    ``year_follows_orbit`` the year's length in local days follows Kepler's
    law from the world's own year: a wider orbit or a lighter star
    lengthens it, a longer day shortens its count of days. A spin locked to
    the orbit takes its day and year from the orbit instead.
    """
    from .config import clamp_field
    from .orbit import spin_orbit_fields

    fields: Dict[str, Any] = {}
    clamped: Dict[str, Any] = {}
    rejected: Dict[str, str] = {}
    locked = _locked(cfg)
    for name, value in (changes or {}).items():
        if name not in FIELDS:
            rejected[name] = "not a planet setting the what-if changes"
            continue
        if locked and name in ("day_length_hours", "year_length_days"):
            rejected[name] = "this world's spin is locked to its orbit, which sets its day and year"
            continue
        try:
            number = _number(name, value)
        except ValueError as exc:
            rejected[name] = str(exc)
            continue
        bounded, moved = clamp_field(name, number)
        if moved:
            clamped[name] = {"asked": number, "used": bounded}
        if bounded != getattr(cfg, name):
            fields[name] = bounded
    if year_follows_orbit and not locked and "year_length_days" not in (changes or {}):
        distance = float(fields.get("orbital_distance_au", cfg.orbital_distance_au))
        mass = float(fields.get("star_mass_solar", cfg.star_mass_solar))
        day = float(fields.get("day_length_hours", cfg.day_length_hours))
        scale = (math.sqrt((distance / float(cfg.orbital_distance_au)) ** 3
                           / (mass / float(cfg.star_mass_solar)))
                 * float(cfg.day_length_hours) / day)
        if abs(scale - 1.0) > 1e-9:
            year, moved = clamp_field("year_length_days",
                                      round(float(cfg.year_length_days) * scale, 3))
            if moved:
                clamped["year_length_days"] = {
                    "asked": round(float(cfg.year_length_days) * scale, 3), "used": year}
            if year != cfg.year_length_days:
                fields["year_length_days"] = year
    if locked:
        follows = spin_orbit_fields(dataclasses.replace(cfg, **fields))
        for name in ("day_length_hours", "year_length_days"):
            if name in follows and follows[name] != getattr(cfg, name):
                fields[name] = follows[name]
    return fields, clamped, rejected


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------

def _png(rgb: np.ndarray) -> str:
    import base64
    import io
    from PIL import Image
    stream = io.BytesIO()
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(
        stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


#: The sea under a Köppen picture: the classes are land's.
KOPPEN_SEA = (205, 214, 222)


def _koppen_picture(codes: np.ndarray, land: np.ndarray) -> str:
    from .koppen import KOPPEN_CLASSES
    colours = np.asarray([row[2] for row in KOPPEN_CLASSES], dtype=np.float64)
    rgb = np.empty(codes.shape + (3,), dtype=np.float64)
    rgb[...] = KOPPEN_SEA
    shown = land & (codes >= 0)
    rgb[shown] = colours[codes[shown]]
    coast = land & ((land != np.roll(land, 1, axis=1)) | (land != np.roll(land, -1, axis=1)))
    coast[1:] |= land[1:] & ~land[:-1]
    coast[:-1] |= land[:-1] & ~land[1:]
    rgb[coast] = rgb[coast] * 0.55
    return _png(rgb)


def _legend(before: np.ndarray, after: np.ndarray, land: np.ndarray, area: np.ndarray):
    from .koppen import KOPPEN_CLASSES
    total = float(area[land].sum()) or 1.0
    rows = []
    for index, (code, name, colour) in enumerate(KOPPEN_CLASSES):
        was = float(area[land & (before == index)].sum()) / total
        now = float(area[land & (after == index)].sum()) / total
        if was or now:
            rows.append({"code": code, "name": Text(name), "colour": "#%02x%02x%02x" % colour,
                         "before_share": round(was, 4), "after_share": round(now, 4)})
    return rows


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------

def measures(grid, before: Mapping[str, Any], after: Mapping[str, Any]) -> Dict[str, Any]:
    """Every figure the account may quote, from the two solved grids."""
    from .koppen import KOPPEN_CLASSES, KOPPEN_INDEX

    area = np.asarray(grid.cell_area_km2, dtype=np.float64)
    if area.shape != before["land"].shape:
        area = np.broadcast_to(area, before["land"].shape)
    land = np.asarray(before["land"], dtype=bool)
    total = float(area[land].sum()) or 1.0
    latitude = np.broadcast_to(np.asarray(grid.lat2d_deg, dtype=np.float64), land.shape)
    codes = {"before": np.asarray(before["koppen"]), "after": np.asarray(after["koppen"])}

    def share(side, members):
        mask = land & np.isin(codes[side], members)
        return float(area[mask].sum()) / total

    classes = {}
    for code in NAMED_CLASSES:
        index = KOPPEN_INDEX[code]
        classes[code] = {"before": round(share("before", [index]), 4),
                         "after": round(share("after", [index]), 4)}
    groups = {}
    for letter, _name in GROUPS:
        members = [index for index, row in enumerate(KOPPEN_CLASSES) if row[0][0] == letter]
        groups[letter] = {"before": round(share("before", members), 4),
                          "after": round(share("after", members), 4)}

    belts = {}
    for key, _name, members in BELTS:
        indices = [KOPPEN_INDEX[code] for code in members]
        row = {}
        for side in ("before", "after"):
            mask = land & np.isin(codes[side], indices)
            weight = float(area[mask].sum())
            row[f"{side}_share"] = round(weight / total, 4)
            row[f"{side}_abs_lat"] = (round(float(np.average(np.abs(latitude[mask]),
                                                             weights=area[mask])), 2)
                                      if weight else None)
            row[f"{side}_lat"] = (round(float(np.average(latitude[mask], weights=area[mask])), 2)
                                  if weight else None)
        belts[key] = row

    # How near the equator polar climates (tundra and ice) reach on low
    # ground: the latitude below which only a twentieth of their lowland
    # lies. Mountain tundra stands on the equator too, and says nothing
    # about where the cold reaches.
    polar = [KOPPEN_INDEX["ET"], KOPPEN_INDEX["EF"]]
    lowland = land & (np.asarray(before["elevation"], dtype=np.float64) < LOWLAND_M)
    edge = {}
    for side in ("before", "after"):
        mask = lowland & np.isin(codes[side], polar)
        if float(area[mask].sum()) / total < 0.005:
            edge[side] = None
            continue
        values = np.abs(latitude[mask])
        order = np.argsort(values)
        cumulative = np.cumsum(area[mask][order])
        edge[side] = round(float(values[order][np.searchsorted(
            cumulative, 0.05 * cumulative[-1])]), 1)

    def land_mean(side, key):
        return float(np.average(np.asarray(side[key], dtype=np.float64)[land],
                                weights=area[land])) if land.any() else 0.0

    swing_before = np.asarray(before["temp_warmest"]) - np.asarray(before["temp_coldest"])
    swing_after = np.asarray(after["temp_warmest"]) - np.asarray(after["temp_coldest"])
    rain_before, rain_after = land_mean(before, "precip"), land_mean(after, "precip")
    changed_class = land & (codes["before"] != codes["after"])
    return {
        "land_km2": round(total),
        "classes": classes,
        "groups": groups,
        "belts": belts,
        "polar_edge_lat": edge,
        "land_temperature_c": {"before": round(land_mean(before, "temp"), 2),
                               "after": round(land_mean(after, "temp"), 2)},
        "land_seasonal_swing_c": {
            "before": round(float(np.average(swing_before[land], weights=area[land])), 2),
            "after": round(float(np.average(swing_after[land], weights=area[land])), 2)},
        "land_rain_mm": {"before": round(rain_before, 1), "after": round(rain_after, 1),
                         "change_pct": round((rain_after / rain_before - 1.0) * 100.0, 1)
                         if rain_before > 0 else 0.0},
        "changed_class_share": round(float(area[changed_class].sum()) / total, 4),
    }


def _degrees(value: float) -> Joined:
    """Degrees Celsius as a sentence writes them: "2.4 °C"."""
    return Joined([Figure(round(value, 1), ".1f"), "°C"])


def _points(value: float) -> float:
    return round(value * 100.0, 1)


def summary(found: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The account of what changed, largest first: one row per line.

    Each row carries the figures its sentence quotes, taken from
    ``measures`` and rounded only as the sentence writes them, and the
    sentence in English (``text``); the panel says it in the reader's
    language and units from the figures."""
    from .koppen import KOPPEN_CLASSES, KOPPEN_INDEX
    rows: List[Tuple[float, Dict[str, Any]]] = []

    temperature = found["land_temperature_c"]
    step = temperature["after"] - temperature["before"]
    if abs(step) >= TEMPERATURE_DEGREES:
        rows.append((abs(step) * 4.0, {
            "kind": "land_temperature", "before": round(temperature["before"], 1),
            "after": round(temperature["after"], 1), "change": round(step, 1),
            "text": Text("Land averages {after}, {change} warmer than now." if step > 0
                         else "Land averages {after}, {change} colder than now.",
                         after=_degrees(temperature["after"]), change=_degrees(abs(step)))}))

    shares = [(code, KOPPEN_CLASSES[KOPPEN_INDEX[code]][1], found["classes"][code])
              for code in NAMED_CLASSES]
    shares += [(letter, name, found["groups"][letter]) for letter, name in GROUPS]
    for code, name, row in shares:
        before, after = _points(row["before"]), _points(row["after"])
        if abs(after - before) < SHARE_POINTS:
            continue
        grows = after > before
        rows.append((abs(after - before), {
            "kind": "class_share", "code": code, "name": Text(name),
            "before": before, "after": after, "change": round(after - before, 1),
            "text": Text("{name} grow from {before}% to {after}% of the land." if grows
                         else "{name} shrink from {before}% to {after}% of the land.",
                         name=Text(name), before=Figure(before, "g"), after=Figure(after, "g"))
            if len(code) == 1 else
            Text("{name} grows from {before}% to {after}% of the land." if grows
                 else "{name} shrinks from {before}% to {after}% of the land.",
                 name=Text(name), before=Figure(before, "g"), after=Figure(after, "g"))}))

    for key, name, _members in BELTS:
        belt = found["belts"][key]
        if (belt["before_abs_lat"] is None or belt["after_abs_lat"] is None
                or min(belt["before_share"], belt["after_share"]) < 0.01):
            continue
        poleward = belt["after_abs_lat"] - belt["before_abs_lat"]
        northward = belt["after_lat"] - belt["before_lat"]
        if abs(poleward) >= BELT_DEGREES:
            degrees, way = round(abs(poleward), 1), ("poleward" if poleward > 0 else "equatorward")
        elif abs(northward) >= BELT_DEGREES:
            degrees, way = round(abs(northward), 1), ("north" if northward > 0 else "south")
        else:
            continue
        sentence = {
            "poleward": "The {belt} moves {degrees}° toward the poles.",
            "equatorward": "The {belt} moves {degrees}° toward the equator.",
            "north": "The {belt} moves {degrees}° north.",
            "south": "The {belt} moves {degrees}° south.",
        }[way]
        rows.append((degrees * 1.5, {
            "kind": "belt", "belt": key, "name": Text(name), "way": way, "degrees": degrees,
            "before_lat": belt["before_abs_lat" if way in ("poleward", "equatorward") else "before_lat"],
            "after_lat": belt["after_abs_lat" if way in ("poleward", "equatorward") else "after_lat"],
            "text": Text(sentence, belt=Text(name), degrees=Figure(degrees, "g"))}))

    edge = found["polar_edge_lat"]
    if edge["before"] is not None and edge["after"] is not None \
            and abs(edge["after"] - edge["before"]) >= BELT_DEGREES:
        rows.append((abs(edge["after"] - edge["before"]) * 1.5, {
            "kind": "polar_edge", "before": edge["before"], "after": edge["after"],
            "text": Text("Tundra and ice reach {after}° from the equator, now {before}°.",
                         after=Figure(edge["after"], "g"), before=Figure(edge["before"], "g"))}))

    swing = found["land_seasonal_swing_c"]
    step = swing["after"] - swing["before"]
    if abs(step) >= TEMPERATURE_DEGREES:
        rows.append((abs(step) * 2.0, {
            "kind": "seasonal_swing", "before": round(swing["before"], 1),
            "after": round(swing["after"], 1), "change": round(step, 1),
            "text": Text("Summer and winter lie {change} further apart." if step > 0
                         else "Summer and winter lie {change} closer together.",
                         change=_degrees(abs(step)))}))

    rain = found["land_rain_mm"]
    if abs(rain["change_pct"]) >= RAIN_PERCENT:
        rows.append((abs(rain["change_pct"]) * 0.5, {
            "kind": "land_rain", "before": round(rain["before"]), "after": round(rain["after"]),
            "change_pct": rain["change_pct"],
            "text": Text("Rain over land rises by {change}%, to {after} a year."
                         if rain["change_pct"] > 0 else
                         "Rain over land falls by {change}%, to {after} a year.",
                         change=Figure(abs(rain["change_pct"]), "g"),
                         after=Joined([Figure(round(rain["after"]), ",.0f"), "mm"]))}))

    rows.sort(key=lambda row: -row[0])
    out = [row for _weight, row in rows[:SUMMARY_LINES]]
    if not out:
        out.append({"kind": "unchanged",
                    "changed_share": _points(found["changed_class_share"]),
                    "text": Text("Little changes at this grid: {share}% of the land takes "
                                 "another Köppen class.",
                                 share=Figure(_points(found["changed_class_share"]), "g"))})
    return out


# ---------------------------------------------------------------------------
# The preview
# ---------------------------------------------------------------------------

def _labels(cfg, fields: Mapping[str, Any]) -> Dict[str, Any]:
    from .climate_lab import COMPARABLE
    return {name: {"label": Text(COMPARABLE[name]), "from": getattr(cfg, name), "to": value}
            for name, value in fields.items()}


def warm(world_dir: str, width: Optional[int] = None) -> bool:
    """Start solving the saved ground's coarse look in the background, so
    the first preview waits only for the changed planet. The author asks
    for it by touching a slider; True when a solve was started. Writes
    nothing: the look is held in memory (world/quick_look.py)."""
    from .manifest import load_manifest
    from .quick_look import QUICK_WIDTH, cached_look

    cfg = _saved_config(world_dir)
    if _availability(cfg) is not None:
        return False
    revision = str((load_manifest(world_dir) or {}).get("active_revision") or "legacy")
    if cached_look(world_dir, revision, width or QUICK_WIDTH):
        return False

    def run():
        from .quick_look import saved_look
        from .sculpt_preview import calculate_delta
        try:
            with _SOLVE_LOCK:
                full_grid, elevation, _delta = calculate_delta(world_dir, [])
                saved_look(world_dir, revision, full_grid, elevation, width or QUICK_WIDTH)
        except Exception:  # noqa: BLE001 - a warm start is only a head start
            pass

    threading.Thread(target=run, name="planet-whatif-warm", daemon=True).start()
    return True


def solve(world_dir: str, revision: str, fields: Mapping[str, Any], *,
          width: Optional[int] = None, double_solve: Optional[bool] = None):
    """``(saved, after)``: the saved ground's coarse look (world/quick_look.py
    ``saved_look``) and the cascade under the changed ``fields``."""
    from .low_memory import saved_worker_policy
    from .quick_look import QUICK_WIDTH, _cascade, saved_look
    from .sculpt_preview import calculate_delta

    double = DOUBLE_SOLVE if double_solve is None else bool(double_solve)
    place = os.path.realpath(world_dir)
    with _LATEST_LOCK:
        ticket = _LATEST.get(place, 0) + 1
        _LATEST[place] = ticket
    with _SOLVE_LOCK:
        with _LATEST_LOCK:
            if _LATEST.get(place) != ticket:
                raise Superseded("A newer what-if on this world replaced this one")
        full_grid, elevation, _delta = calculate_delta(world_dir, [])
        saved = saved_look(world_dir, revision, full_grid, elevation,
                           width or QUICK_WIDTH)
        grid, cfg, before = saved["grid"], saved["cfg"], saved["before"]
        key = (place, revision, saved["width"], double,
               tuple(sorted((name, float(value)) for name, value in fields.items())))
        after = _AFTER_CACHE.get(key)
        if after is None:
            changed_cfg = dataclasses.replace(cfg, **fields)
            with saved_worker_policy(world_dir):
                # Another planet's air settles from this one's. Solved twice,
                # its soil year is its own, as a build solves it; once, the
                # land evaporates the saved world's soil year.
                after = _cascade(grid, changed_cfg, before["ground"],
                                 warm_start=before["moisture_states"],
                                 first_solve=double,
                                 land_evaporation=None if double else before["land_evaporation"],
                                 built=saved["built"])
            for name in ("moisture_states", "first_air", "land_evaporation"):
                after.pop(name, None)
            if len(_AFTER_CACHE) >= _AFTER_CACHE_SIZE:
                _AFTER_CACHE.pop(next(iter(_AFTER_CACHE)))
            _AFTER_CACHE[key] = after
    return saved, after


def preview(world_dir: str, world_id: str, changes: Mapping[str, Any], *,
            year_follows_orbit: bool = False,
            expected_revision: Optional[str] = None,
            width: Optional[int] = None,
            double_solve: Optional[bool] = None) -> Dict[str, Any]:
    """Solve the world coarsely as it is and with ``changes``; writes nothing."""
    from .climate_lab import _comparison_maps
    from .manifest import load_manifest
    from .quick_look import _picture

    started = time.monotonic()
    saved_cfg = _saved_config(world_dir)
    reason = _availability(saved_cfg)
    if reason is not None:
        raise Unavailable(reason)
    fields, clamped, rejected = resolve(saved_cfg, changes,
                                        year_follows_orbit=year_follows_orbit)
    if rejected:
        raise ValueError("; ".join(f"{name}: {why}" for name, why in rejected.items()))
    if not fields:
        raise ValueError("Nothing differs from this world. Move a setting first.")
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")

    saved, after = solve(world_dir, revision, fields, width=width,
                         double_solve=double_solve)
    grid, before = saved["grid"], saved["before"]
    land = np.asarray(before["land"], dtype=bool)
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=np.float64), land.shape)
    found = measures(grid, before, after)
    width, height = saved["width"], saved["height"]
    statement = Text("A preview at {width} x {height}: the climate, rivers, biomes and "
                     "Köppen classes solved coarsely on this world's own ground, as it is "
                     "and with the planet you set. Nothing is saved; rebuild for the real "
                     "thing.", width=width, height=height)
    return sidecars({
        "schema_version": SCHEMA_VERSION,
        "world_id": str(world_id),
        "active_revision": revision,
        "width": width,
        "height": height,
        "fields": fields,
        "changed": _labels(saved_cfg, fields),
        "clamped": clamped,
        "maps": {
            "koppen": {"before": _koppen_picture(np.asarray(before["koppen"]), land),
                       "after": _koppen_picture(np.asarray(after["koppen"]), land),
                       "legend": _legend(np.asarray(before["koppen"]),
                                         np.asarray(after["koppen"]), land, area)},
            "biomes": {"before": before["picture"], "after": _picture(after)},
            "temperature": _comparison_maps(before["temp"], after["temp"], land, "temp_annual"),
            "rain": _comparison_maps(before["precip"], after["precip"], land, "precip_annual"),
        },
        "measures": found,
        "summary": summary(found),
        "seconds": round(time.monotonic() - started, 2),
        "statement": statement,
    })
