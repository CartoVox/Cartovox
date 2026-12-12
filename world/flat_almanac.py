"""A flat world's sun by the day: its almanac and Day & night
(docs/design/flat-worlds.md, P4).

A globe's almanac (world/place_almanac.py) reads a declination and a
latitude. A flat world has neither: its sun is a point of light riding over
the plane (world/flat_sun.py), and a place sees it rise when the sun comes
within reach of its light and set when the sun passes beyond. This module
follows the sun round its path through a day, as the sun model builds the
climate:

* **Where the sun is.** A circling sun goes round the middle of the sheet
  once a day, counter-clockwise seen from above, on a path whose radius
  swings over the year (``flat_season_swing``); twin suns ride half a day
  apart, the second's path swinging against the first's; a fixed sun stands
  over the middle.
* **Sunrise and sunset.** A place is lit while a sun is within its reach
  (``flat_sun_reach`` of the sheet's half-diagonal; the twilight band is the
  sun model's). Times are local solar time: noon is when the first sun
  passes nearest, at half the world's day (``day_length_hours``), and
  sunrise and sunset stand either side of it. The second of twin suns
  rises and sets about local midnight. The sun's height at noon is its
  angle above the plane, ``atan(height / distance)``.
* **Marks of the year.** The sun's widest path (the year's turn) and its
  nearest (midyear) take the globe's solstices' place; a flat world has no
  equinoxes and, built without an orbit, no moon to keep phases or tides.
* **Day & night** (:func:`night_png`): the night over the sheet at a month
  and hour, as a picture to lay over the map: clear where a sun is up,
  falling through the twilight band to the night's ink. The hour is the
  clock of the sheet's north edge, where noon is the sun due north of the
  middle.

The almanac answers in world/place_almanac.py's shape, so its readers,
table and chart read a flat world's as a globe's. Nothing here writes the
world.
"""

from __future__ import annotations

import io
import math
import os
from typing import Any, Dict, List, Optional

import numpy as np

from .ui_text import Joined, Text, messages

#: Places on the sun's path a day is read at.
DAY_SAMPLES = 1440
#: The night's ink over the map, and how dark the deepest night is laid.
NIGHT_RGB = (12, 22, 40)
NIGHT_ALPHA = 0.74
#: The marks of a flat world's year (world/place_almanac.py MARK_WORDS).
MARK_WORDS = {"widest_path": Text("The sun's widest path"),
              "nearest_path": Text("The sun's nearest path"),
              "north_midwinter": Text("Midwinter on the tube’s north side"),
              "north_spring": Text("The equinox after the north’s midwinter"),
              "north_midsummer": Text("Midsummer on the tube’s north side"),
              "north_autumn": Text("The equinox after the north’s midsummer")}
#: Samples of a doughnut's day for its almanac (each a ray to the sun).
TORUS_DAY_STEPS = 240


def is_flat(world_dir: str) -> bool:
    from .flat_library import is_flat_world
    return is_flat_world(world_dir)


def _setup(world_dir: str):
    """The saved world's settings, its grid and its sun's reach and paths."""
    from .config import load_saved_config
    from .flat_library import saved_grid
    from .flat_sun import PATH_SHARE, clean_sun
    from .manifest import read_json
    cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {})
                                     or {})
    grid = saved_grid(world_dir)
    from .ringworld import properties
    from .planet_ring import Light
    ring = properties(cfg) if grid.edge == "ring" else None
    ring_sys = None
    if grid.edge == "ring":
        from .ring_system import system_for_ring_dir
        ring_sys = system_for_ring_dir(world_dir)
    half_diagonal = 0.5 * math.hypot(grid.width_km, grid.height_km)
    if grid.edge == "torus":
        from .torus_world import spin_hours
        return {"cfg": cfg, "grid": grid, "model": "torus", "height_km": None, "reach_km": None,
                "swing": 0.0, "mean_radius_km": 0.0, "day_hours": spin_hours(cfg),
                "year_days": float(getattr(cfg, "year_length_days", 365.25) or 365.25)}
    return {
        "cfg": cfg, "grid": grid, "model": cfg.ring_light_source if ring else clean_sun(getattr(cfg, "flat_sun", "circling")),
        "height_km": ring["radius_km"] if ring else max(1.0, float(cfg.flat_sun_height_km)),
        "reach_km": max(1.0, float(getattr(cfg, "flat_sun_reach", 1.2)) * half_diagonal),
        "swing": float(np.clip(float(getattr(cfg, "flat_season_swing", 0.35)), 0.0, 0.9)),
        "mean_radius_km": PATH_SHARE * half_diagonal,
        "day_hours": ring["cycle_hours"] if ring else float(getattr(cfg, "day_length_hours", 24.0) or 24.0),
        "year_days": float(getattr(cfg, "year_length_days", 365.25) or 365.25),
        "ring_system": ring_sys,
        "paired_light": Light(ring_sys[1]) if ring_sys and ring_sys[1].get("system_mode") == "planet_ring" else None,
    }


def _ring_place(world_dir: str, setup, x_km: float, y_km: float) -> Dict[str, float]:
    """A place on a ring: its ground's height and the spin gravity there
    (world/ringworld.py ``gravity_at``)."""
    from .flat_library import _fields
    from .ringworld import gravity_at, properties
    spec = properties(setup["cfg"])
    row, col = setup["grid"].cell_at(x_km, y_km)
    try:
        height = float(_fields(world_dir, ("elevation",))["elevation"][row, col])
    except (OSError, KeyError, IndexError, FileNotFoundError):
        height = 0.0
    height = max(height, 0.0)
    gravity = gravity_at(height, spec["gravity_ms2"], spec["radius_km"])
    if (light := setup.get("paired_light")) and light.outside:
        r = spec["radius_km"]
        gravity = spec["gravity_ms2"] * (r / (r + height / 1000)) ** 2
    # The nearest rim wall stands at the belt's edge, half its width away
    # from the middle line.
    rim_km = max(setup["grid"].height_km / 2.0 - abs(y_km), 0.0)
    return {"height_m": round(height, 1), "gravity_ms2": round(gravity, 4),
            "lighter_percent": round(100 * (1 - gravity / spec["gravity_ms2"]), 3),
            "rotation_hours": round(spec["rotation_hours"], 3), "speed_kms": round(spec["speed_kms"], 3),
            "rim_km": round(rim_km, 1), "rim_height_m": round(float(spec["rim_height_m"]), 0),
            "air_holder": spec["air_holder"],
            "field_inset_km": round(float(spec.get("field_inset_km", 0.0)), 1),
            "lamp_wm2": round(float(spec["lamp_wm2"]), 0),
            "daylight_percent": round(100 * float(spec["daylight_fraction"]), 0),
            "cycle_hours": round(float(spec["cycle_hours"]), 2)}


def _hours(value: float) -> str:
    """A span of hours as a reader says it: minutes under an hour."""
    if value < 1.0:
        return f"{value * 60:.0f} min"
    return f"{value:,.1f} h" if value < 100 else f"{value:,.0f} h"


def year_marks(model: str, swing: float, year_days: float, tilt: float = 0.0) -> list[dict]:
    """The two turns of a moving sun's path, on days counted from zero; a
    tilted doughnut's solstices and equinoxes."""
    if model == "torus":
        if tilt <= 0.0:
            return []
        return [{"id": key, "label": MARK_WORDS[key], "day_of_year": year_days * share}
                for key, share in (("north_midwinter", 0.0), ("north_spring", 0.25),
                                   ("north_midsummer", 0.5), ("north_autumn", 0.75))]
    if model in ("fixed", "orbital", "central", "distributed") or swing <= 0.0:
        return []
    return [{"id": key, "label": MARK_WORDS[key], "day_of_year": day}
            for key, day in (("widest_path", 0.0), ("nearest_path", year_days / 2.0))]


def suns(setup, phase: float) -> List[Dict[str, float]]:
    """Each sun at a phase of the year (0 at its turn): its path's radius,
    its place on the path at the day's start, its brightness."""
    from .flat_sun import TWIN_SECOND
    if setup["model"] == "fixed":
        return [{"radius": 0.0, "offset": 0.0, "brightness": 1.0}]
    out = [{"radius": setup["mean_radius_km"] * (1.0 + setup["swing"] * math.cos(phase)),
            "offset": 0.0, "brightness": 1.0}]
    if setup["model"] == "twin":
        out.append({"radius": setup["mean_radius_km"] * (1.0 - setup["swing"] * math.cos(phase)),
                    "offset": math.pi, "brightness": TWIN_SECOND})
    return out


def _clock(hours: Optional[float]) -> Optional[str]:
    from .place_almanac import clock
    return clock(hours)


def sun_day(setup, x_km: float, y_km: float, phase: float) -> Dict[str, Any]:
    """One day of the sun at a place on the sheet: hours lit, sunrise and
    sunset in local solar time, the noon sun's height, and the second sun's
    rise and set under twin suns."""
    day_hours = setup["day_hours"]
    if light := setup.get("paired_light"):
        fraction = .25 + phase / math.tau
        angle = float(light.eclipse_half_angle(fraction, y_km))
        shadow = 0.0 if light.outside else day_hours * angle / math.pi
        daylight = max(0.0, day_hours / 2.0 - shadow)
        beta = math.asin(float(np.clip(light.sun(fraction) @ light.normal, -1, 1)))
        row: Dict[str, Any] = {
            "daylight_hours": round(daylight, 2),
            "sunrise": _clock(day_hours / 4.0),
            "sunset": _clock(day_hours * 0.75),
            "noon_altitude_deg": round(90.0 - abs(math.degrees(beta)), 1),
            "declination_deg": round(math.degrees(beta), 2),
            "polar": None,
        }
        if not light.outside:
            row["shadow_hours"] = round(shadow, 3)
            if shadow >= 0.01:
                noon = day_hours / 2.0
                a = max(0.0, noon - shadow / 2.0)
                b = min(day_hours, noon + shadow / 2.0)
                row["ring_shadow"] = {
                    "spans": [[_clock(a), _clock(b)]],
                    "spans_hours": [[round(a, 3), round(b, 3)]],
                    "sunlight_lost": round(min(1.0, math.sin(min(angle, math.pi / 2.0))), 3),
                }
        return row
    if setup["model"] == "torus":
        from .torus_world import day_at
        grid = setup["grid"]
        v = 2.0 * math.pi * y_km / grid.height_km
        day = day_at(setup["cfg"], v, phase, steps=TORUS_DAY_STEPS)
        return {"daylight_hours": round(day["daylight_hours"], 2),
                "sunrise": _clock(day["sunrise_h"]) if day["sunrise_h"] is not None else None,
                "sunset": _clock(day["sunset_h"]) if day["sunset_h"] is not None else None,
                "noon_altitude_deg": day["noon_altitude_deg"],
                "declination_deg": day["declination_deg"], "polar": day["polar"],
                "shadow_hours": round(day["shadow_hours"], 2)}
    if setup["model"] in ("central", "orbital", "distributed"):
        fraction = 0.5 if setup["model"] == "orbital" else setup["cfg"].ring_daylight
        hours = day_hours * fraction
        radius = setup["cfg"].ring_radius_km or setup["grid"].width_km / math.tau
        from .ringworld import lamp_declination_deg, lamp_moves, lamp_north_km
        moves = lamp_moves(setup["cfg"])
        seas_ctx = None
        if setup.get("ring_system") is not None:
            _root, system, ring_entry = setup["ring_system"]
            from .ring_system import orbital_season_context, orbital_season_declination_deg
            seas_ctx = orbital_season_context(system, str(ring_entry["id"]))
        if seas_ctx is not None and setup["model"] in ("central", "orbital"):
            base_dec = lamp_declination_deg(setup["cfg"], phase) if moves else 0.0
            dec = base_dec + orbital_season_declination_deg(seas_ctx, phase)
            beneath = radius * math.tan(math.radians(dec))
            if setup["model"] == "orbital":
                altitude = max(5.0, min(89.0, 45.0 + dec * (y_km / max(setup["grid"].height_km / 2.0, 1.0))))
            else:
                altitude = math.degrees(math.atan2(radius, abs(y_km - beneath)))
            return {"daylight_hours": round(hours, 2), "sunrise": _clock((day_hours - hours) / 2) if fraction < 1 else None,
                    "sunset": _clock((day_hours + hours) / 2) if fraction < 1 else None,
                    "noon_altitude_deg": round(altitude, 1),
                    "declination_deg": round(dec, 2),
                    "polar": "day" if fraction == 1 else None}
        beneath = lamp_north_km(setup["cfg"], radius, phase) if moves else 0.0
        altitude = {"orbital": 45.0, "distributed": 90.0}.get(
            setup["model"], math.degrees(math.atan2(radius, abs(y_km - beneath))))
        return {"daylight_hours": round(hours, 2), "sunrise": _clock((day_hours - hours) / 2) if fraction < 1 else None,
                "sunset": _clock((day_hours + hours) / 2) if fraction < 1 else None,
                "noon_altitude_deg": round(altitude, 1),
                "declination_deg": round(lamp_declination_deg(setup["cfg"], phase), 2) if moves else None,
                "polar": "day" if fraction == 1 else None}
    reach = setup["reach_km"]
    height = setup["height_km"]
    bearing = math.atan2(y_km, x_km)
    # The day's angles from local noon: the first sun nearest at 0.
    angles = 2.0 * math.pi * (np.arange(DAY_SAMPLES) + 0.5) / DAY_SAMPLES - math.pi
    lit_any = np.zeros(DAY_SAMPLES, dtype=bool)
    readings = []
    grid = setup.get("grid")
    for sun in suns(setup, phase):
        at = bearing + angles + sun["offset"]
        sx, sy = sun["radius"] * np.cos(at), sun["radius"] * np.sin(at)
        distance = (grid.distance_km(x_km, y_km, sx, sy) if grid is not None
                    else np.hypot(x_km - sx, y_km - sy))
        lit = distance < reach
        lit_any |= lit
        hours = float(lit.mean()) * day_hours
        nearest = float(distance.min())
        readings.append({"hours": hours, "altitude": math.degrees(math.atan2(height, nearest)),
                         "lit": lit})
    first = readings[0]
    hours = float(lit_any.mean()) * day_hours
    noon = day_hours / 2.0
    up = 0.05 < first["hours"] < day_hours - 0.05
    row = {
        "daylight_hours": round(hours, 2),
        "sunrise": _clock(noon - first["hours"] / 2.0) if up else None,
        "sunset": _clock(noon + first["hours"] / 2.0) if up else None,
        "noon_altitude_deg": round(first["altitude"], 1),
        "declination_deg": None,
        "polar": None if 0.05 < hours < day_hours - 0.05 else (
            "day" if hours >= day_hours - 0.05 else "night"),
    }
    if len(readings) > 1:
        second = readings[1]
        midnight = day_hours
        rises = 0.05 < second["hours"] < day_hours - 0.05
        row["second_sun"] = {
            "daylight_hours": round(second["hours"], 2),
            "sunrise": _clock((midnight - second["hours"] / 2.0) % day_hours) if rises else None,
            "sunset": _clock((midnight + second["hours"] / 2.0) % day_hours) if rises else None,
            "noon_altitude_deg": round(second["altitude"], 1),
            "always_up": second["hours"] >= day_hours - 0.05,
        }
    return row


def almanac(world_dir: str, lat: float, lon: float, *, step: str = "month",
            name: Optional[str] = None) -> Dict[str, Any]:
    """A place's year of sunrise and sunset on a flat world, in
    world/place_almanac.py ``almanac``'s shape."""
    from .climograph import _place_name
    from .place_almanac import SCHEMA_VERSION, STEPS
    if step not in STEPS:
        raise ValueError("An almanac goes month by month or week by week")
    setup = _setup(world_dir)
    grid = setup["grid"]
    x_km, y_km = (float(value) for value in grid.frame_point(lat, lon))
    year_days = setup["year_days"]
    day_hours = setup["day_hours"]
    length = year_days / 12.0 if step == "month" else 7.0
    if setup["model"] == "torus" and step != "month":
        # A doughnut's days are hours long: its weeks are Earth weeks.
        length = year_days / max(1.0, round(year_days * day_hours / (7.0 * 24.0)))
    rows = []
    start = 0.0
    while start < year_days - 1e-6:
        middle = min(start + length / 2.0, year_days)
        row = sun_day(setup, x_km, y_km, 2.0 * math.pi * middle / year_days)
        row.update(day=round(middle + 1, 1), first_day=round(start + 1, 1), index=len(rows),
                   label=str(len(rows) + 1))
        rows.append(row)
        start += length
    marks = []
    raw_marks = year_marks(setup["model"], setup["swing"], year_days,
                           float(getattr(setup["cfg"], "axial_tilt_deg", 0.0) or 0.0))
    if not raw_marks and setup.get("ring_system") is not None:
        _root, system, ring_entry = setup["ring_system"]
        from .ring_system import orbital_season_context, orbital_season_marks
        seas_ctx = orbital_season_context(system, str(ring_entry["id"]))
        if seas_ctx is not None:
            raw_marks = orbital_season_marks(seas_ctx, year_days)
    for mark in raw_marks:
        day = mark["day_of_year"]
        sun = sun_day(setup, x_km, y_km, 2.0 * math.pi * day / year_days)
        marks.append({"day": round(day + 1, 1), "id": mark["id"], "label": mark["label"],
                      "daylight_hours": sun["daylight_hours"]})
    lengths = [row["daylight_hours"] for row in rows]
    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "available": True, "flat_world": True,
        "place": {"name": _place_name(world_dir, lat, lon, name), "lat": round(lat, 4),
                  "lon": round(lon, 4), "x_km": round(x_km, 1), "y_km": round(y_km, 1)},
        "step": step, "year_days": round(year_days, 2), "day_hours": round(day_hours, 3),
        "fixed_light": setup["model"] == "fixed" or (setup["model"] in ("central", "distributed") and setup["cfg"].ring_daylight == 1),
        "sun": {"model": setup["model"],
                "height_km": None if setup["model"] in ("orbital", "distributed", "torus") else round(setup["height_km"], 1),
                "reach_km": None if setup["model"] in ("central", "orbital", "distributed", "torus") else round(setup["reach_km"], 1)},
        "rows": rows, "seasons": marks, "moon": [],
        "daylight": {"longest_hours": max(lengths), "shortest_hours": min(lengths)},
        "eclipses": {"events": []}, "tides": None, "sky": [],
    }
    from .place_almanac import clock
    notes = [Text("Times are local solar time on this world's {hours}-hour clock; noon is "
                  "{noon}.", hours=f"{day_hours:g}", noon=clock(day_hours / 2.0))]
    if setup["model"] == "torus":
        from .torus_world import place
        cfg = setup["cfg"]
        here = place(cfg, 2.0 * math.pi * y_km / grid.height_km)
        here["shadow_hours_rows"] = [row.get("shadow_hours") for row in rows]
        out["torus"] = here
        side = {"outer": Text("near the outer equator"), "inner": Text("near the inner equator, inside the hole"),
                "north": Text("on the tube’s north side"), "south": Text("on the tube’s south side")}[here["side"]]
        notes.append(Text("This place lies {side}, {angle}° round the tube from the outer equator, {axis} km "
                          "from the spin axis.", side=side, angle=f"{here['v_deg']:g}",
                          axis=f"{here['axis_km']:,.0f}"))
        notes.append(Text("The doughnut turns once every {turn}: a day here. Gravity is {gravity} m/s², "
                          "self-gravity less the pull of the spin.", turn=_hours(here["spin_hours"]),
                          gravity=f"{here['gravity_ms2']:.2f}"))
        notes.append(Text("Over the year it gets {flux} W/m² of sunlight on average, and the far side of the "
                          "ring hides the risen sun for {shadow} of each day.",
                          flux=f"{here['sunlight_wm2']:,.0f}", shadow=_hours(here["shadow_hours"])))
        tilt = float(getattr(cfg, "axial_tilt_deg", 0.0) or 0.0)
        if tilt <= 0.0:
            notes.append(Text("With no axial tilt there are no seasons, and the inner equator never sees the sun."))
        else:
            notes.append(Text("A {tilt}° tilt gives seasons; inside the hole they come twice a year, round "
                              "both solstices.", tilt=f"{tilt:g}"))
    elif setup["model"] in ("central", "orbital", "distributed"):
        if setup.get("paired_light"):
            pass
        elif setup["model"] == "orbital":
            notes.append(Text("An orbiting habitat faces the distant star for half of each spin."))
        elif setup["model"] == "distributed":
            notes.append(Text("Local lamps light the floor on the selected cycle."))
        else:
            notes.append(Text("A central lamp lights the inner belt. The lighting cycle is independent of spin."))
    elif setup["model"] == "fixed":
        notes.append(Text("The sun stands still over the middle of this flat world: a place "
                          "within its reach has day all year, a place beyond it night."))
    else:
        notes.append(Text("The sun circles over this flat world once a day: it rises here as it "
                          "comes within {reach} km, the reach of its light, and sets as it "
                          "passes beyond.", reach=f"{setup['reach_km']:,.0f}"))
    if grid.edge == "ring":
        ring = _ring_place(world_dir, setup, x_km, y_km)
        out["ring"] = ring
        paired = setup.get("paired_light")
        if paired is not None:
            from .planet_ring import physics_summary
            phys = physics_summary(paired.system)
            out["planet_ring"] = {**phys, "body": "ring"}
            if paired.outside:
                notes.append(Text(
                    "Gravity here comes from {planet} below ({gravity} m/s² at {altitude} km altitude), "
                    "held up as an orbital-ring highway turning with its {day} day.",
                    planet=phys["planet_name"],
                    gravity=f"{ring['gravity_ms2']:.2f}",
                    altitude=f"{phys['altitude_km']:,.0f}",
                    day=_hours(phys["ring_day_hours"]),
                ))
                notes.append(Text(
                    "The highway crosses {planet}’s shadow at night; daytime sun is unobstructed.",
                    planet=phys["planet_name"],
                ))
            else:
                if ring["lighter_percent"] >= 0.01 and paired.mode == "inside":
                    notes.append(Text("Gravity here is {gravity} m/s², {share}% less than at sea level: spin "
                                      "gravity weakens toward the ring's axis.",
                                      gravity=f"{ring['gravity_ms2']:.3f}", share=f"{ring['lighter_percent']:.2f}"))
                if paired.mode == "inside":
                    notes.append(Text(
                        "The ring spins once every {turn} ({speed} km/s) for spin gravity, with {planet} "
                        "hanging overhead ({angle}° across).",
                        turn=_hours(ring["rotation_hours"]),
                        speed=f"{ring['speed_kms']:,.2f}",
                        planet=phys["planet_name"],
                        angle=f"{phys['planet_angular_diameter_deg']:.1f}",
                    ))
                else:
                    notes.append(Text(
                        "The ring orbits {planet} once every {turn}, with {planet} always in its sky ({angle}° across).",
                        planet=phys["planet_name"],
                        turn=_hours(ring["rotation_hours"]),
                        angle=f"{phys['planet_angular_diameter_deg']:.1f}",
                    ))
                ecl_min = min(float(r.get("shadow_hours") or 0.0) for r in rows)
                ecl_max = max(float(r.get("shadow_hours") or 0.0) for r in rows)
                if ecl_max > 0.01:
                    notes.append(Text(
                        "{planet} eclipses the noon sun for {low} to {high} per cycle. Planetshine lights the night ({shine} W/m² visible, {ir} W/m² thermal glow).",
                        planet=phys["planet_name"],
                        low=_hours(ecl_min),
                        high=_hours(ecl_max),
                        shine=f"{phys['planetshine_wm2']:.1f}",
                        ir=f"{phys['planet_ir_wm2']:.1f}",
                    ))
                else:
                    notes.append(Text(
                        "{planet}’s shadow passes clear of this rim latitude. Planetshine lights the night ({shine} W/m² visible, {ir} W/m² thermal glow).",
                        planet=phys["planet_name"],
                        shine=f"{phys['planetshine_wm2']:.1f}",
                        ir=f"{phys['planet_ir_wm2']:.1f}",
                    ))
        else:
            if ring["lighter_percent"] >= 0.01:
                notes.append(Text("Gravity here is {gravity} m/s², {share}% less than at sea level: spin "
                                  "gravity weakens toward the ring's axis.",
                                  gravity=f"{ring['gravity_ms2']:.3f}", share=f"{ring['lighter_percent']:.2f}"))
            turn = _hours(ring["rotation_hours"])
            speed = f"{ring['speed_kms']:,.2f}"
            rim = f"{ring['rim_km']:,.1f}"
            inset = ring.get("field_inset_km", 0.0)
            if ring["air_holder"] == "field" and inset > 0 and ring["rim_km"] < inset:
                notes.append(Text("The ring turns once every {turn}, its floor racing round at {speed} km/s. "
                                  "This ground lies outside the air field, exposed to space: airless, "
                                  "frozen and bare. The field stands {field} km inward; the belt's open "
                                  "edge is {rim} km away.",
                                  turn=turn, speed=speed, rim=rim,
                                  field=f"{inset - ring['rim_km']:,.1f}"))
            elif ring["air_holder"] == "field" and inset > 0:
                notes.append(Text("The ring turns once every {turn}, its floor racing round at {speed} km/s. "
                                  "A transparent air field stands {field} km away, set in {inset} km from "
                                  "the belt's open edge; beyond it the ground is exposed to space.",
                                  turn=turn, speed=speed, field=f"{ring['rim_km'] - inset:,.1f}",
                                  inset=f"{inset:,.0f}"))
            elif ring["air_holder"] == "field":
                notes.append(Text("The ring turns once every {turn}, its floor racing round at {speed} km/s. "
                                  "A transparent air field stands at the open edge {rim} km away.",
                                  turn=turn, speed=speed, rim=rim))
            else:
                notes.append(Text("The ring turns once every {turn}, its floor racing round at {speed} km/s. "
                                  "The nearest rim wall stands {rim} km away and {wall} km tall.",
                                  turn=turn, speed=speed, rim=rim, wall=f"{ring['rim_height_m'] / 1000:,.1f}"))
            notes.append(Text("The light gives {flux} W/m² at its brightest and lights {share}% of each "
                              "{cycle} cycle.", flux=f"{ring['lamp_wm2']:,.0f}",
                              share=f"{ring['daylight_percent']:.0f}", cycle=_hours(ring["cycle_hours"])))
        if setup.get("paired_light") is None and setup.get("ring_system") is not None:
            _root, system, ring_entry = setup["ring_system"]
            from .ring_system import (
                DEFAULT_SYZYGY_DAYS, eclipse_attenuation_at_day, eclipse_context,
                orbital_season_context, place_eclipse_events, syzygy_dates,
            )
            clock_cfg = system.get("clock") or {}
            syzygy_days = float(clock_cfg.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
            precession_on = bool(clock_cfg.get("precession_enabled", False))
            syz_list = syzygy_dates(year_days, syzygy_days)
            out["sky_events"] = [
                {"day": ev["day"], "kind": "syzygy", "label": ev["label"]}
                for ev in syz_list
            ]
            ecl_ctx = eclipse_context(system, str(ring_entry["id"]))
            ecl_summary = place_eclipse_events(x_km, y_km, grid.width_km, ecl_ctx, year_days) if ecl_ctx else None
            if ecl_ctx and ecl_summary:
                noon = day_hours / 2.0
                for row in rows:
                    row_start = float(row["first_day"]) - 1.0
                    samples = [row_start + (k + 0.5) * length / 5.0 for k in range(5)]
                    losses = [
                        float(eclipse_attenuation_at_day(x_km, y_km, grid.width_km, ecl_ctx, d))
                        for d in samples
                    ]
                    mean_loss = sum(losses) / len(losses)
                    peak_loss = max(losses)
                    if peak_loss >= 0.03:
                        span_h = round(max(0.25, row["daylight_hours"] * min(mean_loss, 0.85)), 2)
                        a = max(0.0, noon - span_h / 2.0)
                        b = min(day_hours, noon + span_h / 2.0)
                        row["ring_shadow"] = {
                            "spans": [[clock(a), clock(b)]],
                            "spans_hours": [[round(a, 2), round(b, 2)]],
                            "sunlight_lost": round(mean_loss, 3),
                            "peak_loss": round(peak_loss, 3),
                        }
                caster_names = ", ".join(c["name"] for c in ecl_ctx["casters"])
                if ecl_summary["max_loss_percent"] >= 4.0:
                    ecl_note = Text(
                        "Inner rings ({rings}) cast moving eclipse bands across this belt, dimming this place by up to {peak}% ({annual}% across the year).",
                        rings=caster_names,
                        peak=f"{ecl_summary['max_loss_percent']:.0f}",
                        annual=f"{ecl_summary['annual_loss_percent']:.1f}",
                    )
                else:
                    ecl_note = Text(
                        "Inner rings ({rings}) cast eclipse bands on this ring, though their shadow misses this belt latitude.",
                        rings=caster_names,
                    )
                out["eclipses"] = {
                    "available": True,
                    "events": ecl_summary["events"],
                    "casters": ecl_summary["casters"],
                    "max_loss_percent": ecl_summary["max_loss_percent"],
                    "annual_loss_percent": ecl_summary["annual_loss_percent"],
                    "note": ecl_note,
                }
                notes.append(ecl_note)
            else:
                out["eclipses"] = {
                    "available": True,
                    "events": [],
                    "note": Text("No inner ring lies between this ring and the shared star, so sibling rings cast no eclipse bands here."),
                }
            seas_ctx = orbital_season_context(system, str(ring_entry["id"]))
            if seas_ctx is not None:
                notes.append(Text(
                    "The ring plane tilts {tilt}°, swinging the brightest band by ±{swing}° across the rims through the year.",
                    tilt=f"{seas_ctx['tilt_deg']:g}",
                    swing=f"{seas_ctx['seasonal_swing_deg']:.1f}",
                ))
            notes.append(Text(
                "This ring belongs to the {system} system; all ring planes realign at syzygy every {days} days.",
                system=str(system.get("name") or ""),
                days=f"{syzygy_days:g}",
            ))
            out["ring_system"] = {
                "name": str(system.get("name") or ""),
                "ring_id": str(ring_entry["id"]),
                "ring_name": str(ring_entry.get("name") or ring_entry["id"]),
                "syzygy_days": round(syzygy_days, 2),
                "precession_enabled": precession_on,
                "eclipses_enabled": bool(ecl_ctx),
                "syzygy_dates": [ev["day"] for ev in syz_list],
                "eclipse_casters": [c["name"] for c in (ecl_ctx["casters"] if ecl_ctx else ())],
                "orbital_seasons": (
                    {"tilt_deg": seas_ctx["tilt_deg"], "seasonal_swing_deg": seas_ctx["seasonal_swing_deg"],
                     "node_deg": seas_ctx["node_deg"]}
                    if seas_ctx is not None else None
                ),
            }
    if setup["model"] == "twin":
        notes.append(Text("The second sun rides half a day behind the first: it rises and sets "
                          "about local midnight."))
    if setup["model"] not in ("central", "orbital", "distributed", "torus"):
        from .sky_observatory import authored_moon_count
        if authored_moon_count(world_dir):
            notes.append(Text("Sky setup lists moons for this sheet. Their phases and tides have no model on a flat world."))
        else:
            notes.append(Text("A flat world has no orbit: no equinoxes, and no moon to keep phases "
                              "or tides by."))
    out["note"] = Joined(notes, " ")
    out["i18n"] = messages(out, ("note",))
    return out


# ---------------------------------------------------------------------------
# Day & night over the sheet
# ---------------------------------------------------------------------------

def light_at(setup, month: float, hour: float) -> np.ndarray:
    """How lit each cell of the sheet is (0-1) at a month (0-11, the sun
    model's) and an hour of the north edge's clock."""
    from .flat_sun import _lit
    grid = setup["grid"]
    if setup["model"] == "torus":
        from .torus_world import lit_cells
        return (lit_cells(grid, setup["cfg"], month, hour) > 0.0).astype(float)
    if setup["model"] in ("central", "orbital", "distributed"):
        from .ringworld import clock_offset, lit_at
        phase = clock_offset(setup["cfg"], grid.x2d_km / grid.width_km)
        lit = lit_at(phase, hour / setup["day_hours"],
                     0.5 if setup["model"] == "orbital" else setup["cfg"].ring_daylight).astype(float)
        if light := setup.get("paired_light"):
            return light.ring_night_brightness(lit, hour / setup["day_hours"], phase, month, grid.y2d_km)
        if setup.get("ring_system") is not None:
            _root, system, ring_entry = setup["ring_system"]
            from .ring_system import eclipse_attenuation_at_day, eclipse_context
            ecl_ctx = eclipse_context(system, str(ring_entry["id"]))
            if ecl_ctx is not None:
                day = ((float(month) % 12.0) + 0.5) / 12.0 * float(setup["year_days"])
                atten = eclipse_attenuation_at_day(grid.x2d_km, grid.y2d_km, grid.width_km, ecl_ctx, day)
                lit = lit * (1.0 - atten)
        return lit
    phase = 2.0 * math.pi * (float(month) % 12.0 + 0.5) / 12.0
    # Noon on the north edge's clock: the sun due north of the middle.
    turn = math.pi / 2.0 + 2.0 * math.pi * (float(hour) / setup["day_hours"] - 0.5)
    light = np.zeros((grid.h, grid.w))
    for sun in suns(setup, phase):
        at = turn + sun["offset"]
        east, north = grid.offsets_km(sun["radius"] * math.cos(at), sun["radius"] * math.sin(at))
        light = np.maximum(light, _lit(setup["reach_km"], np.hypot(east, north)))
    return light


def night_png(world_dir: str, month: Any = 0, hour: Any = 12) -> bytes:
    """The night over a flat world at a month and hour, as a PNG to lay over
    its map: clear where a sun is up, darkening through twilight."""
    from PIL import Image
    from .flat_world import MAP_LONG_SIDE_PX
    month = float(month)
    hour = float(hour)
    if not (math.isfinite(month) and math.isfinite(hour)):
        raise ValueError("Give the month and hour as numbers")
    setup = _setup(world_dir)
    grid = setup["grid"]
    hour = hour % setup["day_hours"]
    dark = 1.0 - light_at(setup, month, hour)
    rgba = np.zeros((grid.h, grid.w, 4), dtype=np.uint8)
    rgba[..., :3] = NIGHT_RGB
    rgba[..., 3] = np.round(255.0 * NIGHT_ALPHA * dark * grid.inside).astype(np.uint8)
    image = Image.fromarray(rgba, "RGBA")
    scale = max(1, int(round(MAP_LONG_SIDE_PX / max(grid.w, grid.h))))
    image = image.resize((grid.w * scale, grid.h * scale), Image.Resampling.BILINEAR)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
