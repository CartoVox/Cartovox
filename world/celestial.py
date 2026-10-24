"""Author-facing consequences of CartoVox's planet, star, orbit and moon inputs.

The generator already uses these values across climate, hydrology, tides and
calendar building.  This module does not invent a second simulation.  It turns
the same inputs into immediate, unit-bearing facts so an author can understand
the world they are configuring before committing to a long build.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import fields
from typing import Any

from .calendar import is_moonless
from .config import CONFIG, spin_direction
from .orbit import (
    AU_KM,
    EARTH_GRAVITY_MS2,
    EARTH_RADIUS_KM,
    LUNAR_MASS_EARTH,
    REFERENCE_SOLAR_CONSTANT_WM2,
    SOLAR_MASS_EARTH,
    effective_obliquity,
    is_turned_over,
)
from .tides import semidiurnal_period_hours


SCHEMA_VERSION = 1
EARTH_ORBIT_DAYS = 365.2568983
EARTH_MOON_DISTANCE_KM = 384_400.0


def _value(source: Mapping[str, Any] | object, name: str) -> Any:
    if isinstance(source, Mapping):
        return source.get(name, getattr(CONFIG, name))
    return getattr(source, name, getattr(CONFIG, name))


def _number(source: Mapping[str, Any] | object, name: str, minimum: float,
            maximum: float | None = None) -> float:
    try:
        value = float(_value(source, name))
    except (TypeError, ValueError):
        value = float(getattr(CONFIG, name))
    if not math.isfinite(value):
        value = float(getattr(CONFIG, name))
    value = max(minimum, value)
    return min(value, maximum) if maximum is not None else value


def _degrees(value: float) -> str:
    """A tilt as an author reads it: 97, 97.5, never 97.000."""
    return f"{value:.1f}".rstrip("0").rstrip(".")


def _rotation_regime(hours: float) -> tuple[str, str]:
    if hours < 18.0:
        return (
            "fast",
            "Fast rotation strengthens Coriolis steering in CartoVox climate, "
            "tightening wind and current bands.",
        )
    if hours <= 36.0:
        return (
            "earthlike",
            "An Earth-like rotation cadence keeps the circulation calibration "
            "in its best-supported range.",
        )
    if hours <= 120.0:
        return (
            "slow",
            "Slow rotation weakens Coriolis steering and broadens the modeled "
            "circulation response.",
        )
    return (
        "very_slow",
        "Very slow rotation pushes CartoVox toward its long-day climate response; "
        "it is still a zonal climatology, not a permanent day/night solver.",
    )


def _year_consistency(ratio: float) -> tuple[str, str]:
    difference = abs(ratio - 1.0)
    if difference <= 0.05:
        return "aligned", "The authored year agrees with Kepler's law within 5%."
    if difference <= 0.20:
        return (
            "loose",
            "The authored year is deliberately loose relative to the selected "
            "star mass and orbital distance.",
        )
    return (
        "review",
        "The authored year conflicts materially with the selected star mass and "
        "orbital distance. CartoVox preserves it, but offers the physical value.",
    )


def describe(source: Mapping[str, Any] | object = CONFIG) -> dict[str, Any]:
    """Return calculated celestial facts and honest model limits."""

    # A moon's host decides its day, year and tilt, as the build will
    # (world/exomoon.py); the facts below are then the moon's.
    from .exomoon import derived_fields, describe as describe_exomoon
    derived = derived_fields(source)
    if derived:
        base = (dict(source) if isinstance(source, Mapping) else
                {item.name: getattr(source, item.name) for item in fields(source)})
        source = {**base, **derived}

    radius_km = _number(source, "radius_km", 1.0)
    gravity = _number(source, "gravity", 1e-6)
    day_hours = _number(source, "day_length_hours", 1e-6)
    year_local_days = _number(source, "year_length_days", 1e-6)
    luminosity = _number(source, "star_luminosity_solar", 0.001)
    star_mass = _number(source, "star_mass_solar", 0.01)
    distance_au = _number(source, "orbital_distance_au", 0.001)
    eccentricity = _number(source, "orbital_eccentricity", 0.0, 0.999)
    solar_constant = _number(source, "solar_constant", 1e-6)
    moon_mass = _number(source, "moon_mass_lunar", 0.0)
    moon_distance = max(
        _number(source, "moon_distance_km", 1.0), radius_km * 1.01)
    moon_period = _number(source, "moon_orbital_period_days", 1e-6)
    moon_inclination = _number(source, "moon_inclination_deg", 0.0, 180.0)
    tides_enabled = bool(_value(source, "tides_enabled"))

    rotation_seconds = day_hours * 3600.0
    rotation_speed_ms = 2.0 * math.pi * radius_km * 1000.0 / rotation_seconds
    rotation_regime, rotation_effect = _rotation_regime(day_hours)
    chosen = str(_value(source, "rotation_direction") or "prograde")
    fixed_light = _value(source, "illumination_mode") == "fixed"
    tilt = _number(source, "axial_tilt_deg", 0.0, 180.0)
    turned_over = is_turned_over(tilt)
    # Which way the planet really turns: the direction chosen, reversed by a
    # tilt past 90 degrees (a planet turned over, as Uranus is).
    direction = spin_direction(chosen, tilt)
    if turned_over:
        rotation_effect += (
            f" Tilted {_degrees(tilt)}°, the planet lies turned over: it has "
            f"the seasons of a tilt of {_degrees(effective_obliquity(tilt))}°"
        )
        rotation_effect += (
            " and spins against its orbit, as Uranus and Venus do: the sun "
            "rises in "
            "the west and every wind belt, gyre and rain shadow mirrors an "
            "Earth-like world's."
            if direction == "retrograde" else
            ", and the Retrograde spin direction turns it back, so it spins "
            "with its orbit as Earth does."
        )
    elif direction == "retrograde":
        rotation_effect += (
            " The spin is retrograde, as Venus's is: the sun rises in the "
            "west, the trade winds blow from the west and the storm tracks "
            "from the east, and every gyre and rain shadow mirrors an "
            "Earth-like world's."
        )

    if fixed_light:
        rotation_effect = ("The stellar direction is fixed in world coordinates: the lit hemisphere, "
                           "dark hemisphere and terminator do not sweep around each day. "
                           "Day length still sets the modeled spin and Coriolis strength; "
                           "this option does not prove synchronous rotation or solve its circulation.")

    kepler_earth_days = EARTH_ORBIT_DAYS * math.sqrt(
        distance_au ** 3 / star_mass)
    authored_earth_days = year_local_days * day_hours / 24.0
    year_ratio = authored_earth_days / kepler_earth_days
    consistency, consistency_note = _year_consistency(year_ratio)
    physical_local_days = kepler_earth_days * 24.0 / day_hours

    circular_speed_kms = 29.7846918 * math.sqrt(star_mass / distance_au)
    periapsis_au = distance_au * (1.0 - eccentricity)
    apoapsis_au = distance_au * (1.0 + eccentricity)
    periapsis_speed = circular_speed_kms * math.sqrt(
        (1.0 + eccentricity) / max(1.0 - eccentricity, 1e-9))
    apoapsis_speed = circular_speed_kms * math.sqrt(
        max(1.0 - eccentricity, 0.0) / (1.0 + eccentricity))

    mean_flux = (
        solar_constant * luminosity
        / (distance_au ** 2 * math.sqrt(max(1.0 - eccentricity ** 2, 1e-9)))
    )
    periapsis_flux = solar_constant * luminosity / max(periapsis_au ** 2, 1e-12)
    apoapsis_flux = solar_constant * luminosity / max(apoapsis_au ** 2, 1e-12)
    flux_ratio = mean_flux / REFERENCE_SOLAR_CONSTANT_WM2

    planet_mass_earth = max(
        gravity / EARTH_GRAVITY_MS2 * (radius_km / EARTH_RADIUS_KM) ** 2,
        1e-9,
    )
    inclination_factor = 0.75 + 0.25 * abs(
        math.cos(math.radians(moon_inclination)))
    lunar_range_m = (
        2.0 * radius_km * 1000.0
        * (moon_mass * LUNAR_MASS_EARTH / planet_mass_earth)
        * (radius_km / moon_distance) ** 3
        * inclination_factor
    )
    star_distance_km = distance_au * AU_KM
    stellar_range_m = (
        2.0 * radius_km * 1000.0
        * (star_mass * SOLAR_MASS_EARTH / planet_mass_earth)
        * (radius_km / star_distance_km) ** 3
    )
    earth_lunar_range_m = (
        2.0 * EARTH_RADIUS_KM * 1000.0 * LUNAR_MASS_EARTH
        * (EARTH_RADIUS_KM / EARTH_MOON_DISTANCE_KM) ** 3
        * (0.75 + 0.25 * abs(math.cos(math.radians(5.1))))
    )
    # The tide model's own period, so the settings panel and the saved world
    # agree: the moon's rhythm, or half a local day where there is no moon.
    semidiurnal_hours = semidiurnal_period_hours(
        day_hours, moon_period, moon_mass, direction)
    if not tides_enabled:
        tide_note = "Tides are disabled; moon facts remain visible but do not shape coasts."
    elif is_moonless(moon_mass):
        tide_note = ("No lunar tide is present; the star still raises a smaller "
                     "equilibrium tide, twice a local day, with no spring or neap tides.")
    else:
        tide_note = (
            "Moon mass and distance set the equilibrium tide; shelves and funnel "
            "coasts amplify it later from the generated geography."
        )

    exomoon = describe_exomoon(source) if derived else None
    host_range_m = exomoon["tides"]["periodic_range_m"] if exomoon else 0.0
    if exomoon and tides_enabled:
        tide_note = (
            "The host raises a static bulge, a fixed shape and not a tide. Only "
            "the orbit's eccentricity makes the host's tide rise and fall, once "
            "an orbit; the star's small tide turns twice a local day.")
        if exomoon["tides"]["periodic_range_m"] <= 0.0:
            tide_note += " This orbit is circular, so the host adds no tide at all."

    static_stellar_scale_m = stellar_range_m if fixed_light else 0.0
    if fixed_light:
        stellar_range_m = 0.0
        if is_moonless(moon_mass):
            semidiurnal_hours = math.inf
            if tides_enabled:
                tide_note = ("No lunar tide is present. The fixed star supplies stationary potential, "
                             "not a twice-daily solar tide; there is no periodic tide in this scenario.")
        tide_note += (" Lunar timing, when present, still uses the authored spin and moon periods "
                      "as an approximation, not a solved tidally locked orbit.")

    summary = {
        "schema_version": SCHEMA_VERSION,
        "rotation": {
            "day_length_hours": round(day_hours, 6),
            "equatorial_speed_m_s": round(rotation_speed_ms, 3),
            "angular_speed_rad_s": rotation_seconds and round(
                2.0 * math.pi / rotation_seconds, 10),
            # Which way it really turns; the setting as chosen is beside it,
            # because a tilt past 90 degrees reverses it.
            "direction": direction,
            "chosen_direction": ("retrograde" if chosen.strip().lower()
                                 == "retrograde" else "prograde"),
            "axial_tilt_deg": round(tilt, 3),
            "turned_over": turned_over,
            "regime": rotation_regime,
            "effect": rotation_effect,
            "affected_stages": ["climate", "hydrology", "calendar", "tides"],
        },
        "illumination": {
            "mode": "fixed" if fixed_light else "rotating",
            "substellar_lat_deg": float(_value(source, "substellar_lat_deg")),
            "substellar_lon_deg": float(_value(source, "substellar_lon_deg")),
            "daily_sunrise_sunset": not fixed_light,
        },
        "orbit": {
            "authored_year_local_days": round(year_local_days, 6),
            "authored_year_earth_days": round(authored_earth_days, 4),
            "kepler_year_earth_days": round(kepler_earth_days, 4),
            "physical_year_local_days": round(physical_local_days, 4),
            "year_ratio_to_kepler": round(year_ratio, 4),
            "consistency": consistency,
            "consistency_note": consistency_note,
            "mean_orbital_speed_km_s": round(circular_speed_kms, 4),
            "periapsis_speed_km_s": round(periapsis_speed, 4),
            "apoapsis_speed_km_s": round(apoapsis_speed, 4),
            "periapsis_distance_au": round(periapsis_au, 6),
            "apoapsis_distance_au": round(apoapsis_au, 6),
            "affected_stages": ["climate", "hydrology", "calendar"],
        },
        "star": {
            "mass_solar": round(star_mass, 6),
            "luminosity_solar": round(luminosity, 6),
            "annual_mean_flux_w_m2": round(mean_flux, 3),
            "flux_ratio_to_atlas_reference": round(flux_ratio, 4),
            "periapsis_flux_w_m2": round(periapsis_flux, 3),
            "apoapsis_flux_w_m2": round(apoapsis_flux, 3),
            "effect": (
                "Luminosity and distance set stellar heating; star mass sets "
                "the physical orbit and the stellar share of the tide."
            ),
            "affected_stages": ["climate", "tides", "calendar"],
        },
        "satellite": {
            "model": "one dominant moon",
            "enabled": tides_enabled,
            "mass_lunar": round(moon_mass, 6),
            "distance_km": round(moon_distance, 3),
            "orbital_period_local_days": round(moon_period, 6),
            "inclination_deg": round(moon_inclination, 4),
            "lunar_equilibrium_range_m": round(
                lunar_range_m if tides_enabled else 0.0, 6),
            "stellar_equilibrium_range_m": round(
                stellar_range_m if tides_enabled else 0.0, 6),
            **({"static_stellar_equilibrium_scale_m": round(static_stellar_scale_m if tides_enabled else 0.0, 6)} if fixed_light else {}),
            "combined_equilibrium_range_m": round(
                (lunar_range_m + stellar_range_m + host_range_m)
                if tides_enabled else 0.0, 6),
            "lunar_tide_ratio_to_earth": round(
                lunar_range_m / max(earth_lunar_range_m, 1e-12), 4),
            "semidiurnal_period_hours": (
                None if not math.isfinite(semidiurnal_hours)
                else round(semidiurnal_hours, 4)
            ),
            "effect": tide_note,
            "affected_stages": ["tides", "coastal ecology", "calendar"],
        },
        "model_limits": [
            "CartoVox models stellar luminosity and mass, not stellar colour, spectrum, flares, or age.",
            "The orbit is a prescribed climatology, not an N-body stability simulation.",
            "One dominant moon drives tides and the calendar; additional satellites are not yet simulated.",
            "Tidal values are equilibrium ranges amplified from generated shelves and bays, not hourly tide tables.",
        ],
    }
    if exomoon:
        # The day, year and tilt come from the host; each approximation the
        # moon makes is said beside the others.
        summary["exomoon"] = exomoon
        summary["satellite"]["model"] = "giant host"
        summary["rotation"]["effect"] = (
            "Host-locked: one face always toward the host, so the solar day is "
            "the orbit around it lengthened by the host's year. "
            + summary["rotation"]["effect"])
        summary["model_limits"] = [
            limit for limit in summary["model_limits"]
            if not limit.startswith("One dominant moon")] + exomoon["approximations"]
    return summary
