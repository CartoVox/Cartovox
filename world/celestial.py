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

from .calendar import closest_approach, is_moonless, precession_cycle
from .config import CONFIG, spin_direction
from .orbit import (
    AU_KM,
    OrbitalState,
    climatic_precession_rate_per_year,
    orbital_distance_au,
    EARTH_GRAVITY_MS2,
    EARTH_RADIUS_KM,
    LUNAR_MASS_EARTH,
    EARTH_YEAR_DAYS,
    EARTH_SOLAR_CONSTANT_WM2,
    SOLAR_MASS_EARTH,
    axial_precession_deg,
    chaotic_tilt_range_deg,
    climatic_precession_period_years,
    effective_obliquity,
    is_turned_over,
    kepler_year_earth_days,
    main_sequence_luminosity,
    moon_node_period_years,
    moon_share_of_wobble,
    nutation_arcsec,
    obliquity_range_deg,
    physical_precession_period_years,
    year_in_earth_years,
    periapsis_longitude_from_phase,
    periapsis_phase_from_longitude,
    precessed_periapsis_phase_deg,
    signed_climatic_period_years,
    simulated_obliquity_deg,
    wobble_sense,
    solar_day_hours,
    spectral_class,
    spin_orbit_fields,
    star_temperature_k,
)
from .tides import semidiurnal_period_hours
from .ui_text import signed_figure


SCHEMA_VERSION = 1
EARTH_MOON_DISTANCE_KM = 384_400.0

#: How far the starlight may move the climate's mean temperature, in °C,
#: before the panel says the world will run very hot or very cold. The
#: greenhouse and air-pressure settings can carry it back.
STARLIGHT_WARNING_C = 15.0

#: A precession faster than this is a wobble within a few years; the build
#: still holds the closest approach fixed for the one year it simulates.
FAST_PRECESSION_YEARS = 20.0

#: Luminosity further than this ratio from the main-sequence value for the
#: star's mass is worth a note: a giant, a white dwarf, or a typo.
LUMINOSITY_NOTE_RATIO = 1.5

#: Above this flux a real Earth-like planet's oceans would start to boil
#: away (the runaway-greenhouse edge, Kopparapu et al. 2013); below the
#: second even a thick CO2 greenhouse would not keep it from freezing.
RUNAWAY_FLUX_RATIO = 1.1
MAXIMUM_GREENHOUSE_FLUX_RATIO = 0.36


def _star_class_name(letter: str) -> str:
    return {"M": "red dwarf", "K": "orange dwarf", "G": "yellow dwarf",
            "F": "yellow-white star", "A": "white star", "B": "blue-white star",
            "O": "blue star"}[letter]


def _system_warnings(flux_ratio_to_earth: float, temperature_offset_c: float,
                     eccentricity: float, periapsis_flux: float,
                     apoapsis_flux: float, distance_au: float,
                     star_mass: float, precession_years: float,
                     fixed_light: bool, periapsis_longitude_deg: float = 270.0,
                     runaway_note: str | None = None) -> list[str]:
    """Plain warnings for numbers that make a strange world. None refuses
    the numbers: the build runs with whatever is entered."""
    warnings = []
    shift = f"{signed_figure(temperature_offset_c)} °C"
    if temperature_offset_c >= STARLIGHT_WARNING_C:
        warnings.append(
            f"Very hot: this starlight moves the world's mean temperature by "
            f"about {shift} before air and greenhouse.")
    elif temperature_offset_c <= -STARLIGHT_WARNING_C:
        warnings.append(
            f"Very cold: this starlight moves the world's mean temperature by "
            f"about {shift} before air and greenhouse.")
    if runaway_note:
        # The edge for this planet's own mass and star, and what the
        # runaway switch makes of it (world/runaway_greenhouse.py).
        warnings.append(runaway_note)
    elif runaway_note is None and flux_ratio_to_earth > RUNAWAY_FLUX_RATIO:
        warnings.append(
            f"{flux_ratio_to_earth:.2f}× Earth's sunlight is past the inner edge "
            "of the habitable zone: a real Earth-like world would lose its "
            "oceans. CartoVox keeps the seas.")
    elif flux_ratio_to_earth < MAXIMUM_GREENHOUSE_FLUX_RATIO:
        warnings.append(
            f"{flux_ratio_to_earth:.2f}× Earth's sunlight is past the outer edge "
            "of the habitable zone: a real world would freeze over without "
            "a very thick greenhouse.")
    if eccentricity >= 0.2:
        # Which seasons the near pass sharpens follows where it falls: near
        # a solstice one hemisphere's summers, near an equinox the springs
        # against the autumns.
        ratio = f"{periapsis_flux / max(apoapsis_flux, 1e-12):.1f}×"
        toward_north = math.cos(math.radians(periapsis_longitude_deg - 90.0))
        if abs(toward_north) >= 0.5:
            near, far = (("northern", "southern") if toward_north > 0.0
                         else ("southern", "northern"))
            warnings.append(
                f"The closest approach brings {ratio} the sunlight of the "
                f"farthest point: {near} summers are far harsher than "
                f"{far} ones.")
        else:
            warnings.append(
                f"The closest approach brings {ratio} the sunlight of the "
                "farthest point, near an equinox: the springs and autumns "
                "differ more than the two hemispheres' summers do.")
    if not fixed_light and distance_au < 0.2 * max(star_mass, 0.01) ** (1.0 / 3.0):
        warnings.append(
            "An orbit this close to its star would likely be tidally locked: "
            "turn on Permanent day/night for one face always lit.")
    if precession_years > 0.0 and (eccentricity < 0.005 or fixed_light):
        warnings.append(
            "Under a star that stands still, precession moves no season: "
            "only the pole star moves." if fixed_light else
            "On a circular orbit precession moves no season, because every "
            "point of the orbit is as near the star: only the pole star moves.")
    if 0.0 < precession_years < FAST_PRECESSION_YEARS:
        warnings.append(
            "A precession this fast is a wobble within a few years. The build "
            "holds the closest approach where it stands in the simulated year; "
            "it does not simulate a wobble within one year.")
    return warnings


def _runaway_note(source) -> str | None:
    """The runaway-greenhouse edge as the panel says it: past it, what a
    real planet would lose and the switch that lets it go; with the switch
    on, what the build makes of the world. "" short of the edge, and None
    where the question does not arise (a disc, a flat world, an import)."""
    from . import runaway_greenhouse
    from .config import apply_dict_overrides
    from .ui_text import Figure, Joined, Text
    cfg = (source if hasattr(source, "__dataclass_fields__")
           else apply_dict_overrides(CONFIG, dict(source)))
    found = runaway_greenhouse.reading(cfg)
    if found is None:
        return None
    told = runaway_greenhouse.describe(cfg)
    if told is not None:
        return Joined((told["note"], told["outcome"])) if told["applied"] else told["note"]
    if not found["past"]:
        return ""
    return Text(
        "{sunlight}× Earth's sunlight is past the runaway-greenhouse edge ({edge}× for a planet "
        "of this mass round this star): a real world would lose its oceans. CartoVox keeps the "
        "seas unless you turn on Let the seas boil away.",
        sunlight=Figure(found["sunlight"], ".2f"), edge=Figure(found["edge"], ".2f"))


def _axis_reading(source, wobble: Mapping[str, float], tilt: float,
                  periapsis_phase: float, eccentricity: float) -> dict[str, Any]:
    """The spin axis as a gyroscope: its wobble round the orbit's normal,
    where it stands in the simulated year, and the wobble a planet like
    this would have, for the Planet panel's diagram and readouts."""
    period = wobble["precession_period_years"]
    apsidal = wobble["apsidal_precession_period_years"]
    estimate = physical_precession_period_years({name: _value(source, name) for name in (
        "axial_tilt_deg", "day_length_hours", "radius_km", "gravity",
        "orbital_distance_au", "orbital_eccentricity", "star_mass_solar",
        "moon_mass_lunar", "moon_distance_km")})
    # Worked in Earth years, offered in the world's own, the years the
    # wobble's settings count ("Use 25,772 years" on a 402-day world filled
    # in Earth years beside a year of the wobble counted in its own).
    own_year = year_in_earth_years({name: _value(source, name) for name in (
        "year_length_days", "day_length_hours")})
    if estimate is not None:
        estimate = estimate / own_year
    return {
        "precession_period_years": round(period, 3),
        "apsidal_precession_period_years": round(apsidal, 3),
        "climatic_period_years": round(climatic_precession_period_years(wobble), 3),
        "simulated_year": round(wobble["precession_year"], 3),
        # Degrees the axis has gone round its cone since year 0, the way an
        # upright planet's goes; -1 says this one goes the other way round.
        "phase_deg": round(axial_precession_deg(wobble), 3),
        "sense": int(wobble_sense(wobble)),
        # The cone's half-angle is the tilt the seasons see.
        "cone_half_angle_deg": round(effective_obliquity(tilt), 3),
        "turned_over": is_turned_over(tilt),
        "periapsis_phase_deg": round(periapsis_phase, 3),
        "longitude_of_periapsis_deg": round(
            periapsis_longitude_from_phase(periapsis_phase), 3),
        "eccentricity": round(eccentricity, 5),
        "physical_period_years": (None if estimate is None
                                  else round(estimate, 0)),
        # The wobble in Earth years, beside the moon's node, which is worked
        # in them.
        **_cycles_reading(source, wobble, None if not (period or estimate)
                          else (period or estimate) * own_year),
        "seasons_cycle": _seasons_cycle(source, wobble, eccentricity),
    }


#: Samples drawn across one cycle of the seasons.
SEASONS_CYCLE_SAMPLES = 48


def _midsummer_share(eccentricity: float, periapsis_phase_deg: float,
                     phase: float) -> float:
    """Midsummer sunlight at a turning point of the year against a round
    orbit's: the inverse-square law at the star's distance then. Phase 0.5
    is northern midsummer, 0 southern (the climate's own year)."""
    state = OrbitalState(age_myr=0.0, obliquity_deg=0.0, eccentricity=eccentricity,
                         precession_deg=periapsis_phase_deg, semi_major_axis_au=1.0,
                         star_luminosity_solar=1.0, star_mass_solar=1.0,
                         solar_constant_wm2=1.0)
    return float(1.0 / orbital_distance_au(state, phase) ** 2)


def _seasons_cycle(source, wobble: Mapping[str, float],
                   eccentricity: float) -> dict[str, Any] | None:
    """How strong each hemisphere's summer is over one cycle of the seasons.

    As the closest approach walks round the seasons (world/orbit.py
    ``precessed_periapsis_phase_deg``), the summer it falls in gets the
    star nearer and brighter and the opposite one farther: this is each
    hemisphere's midsummer sunlight against a round orbit's (the same share
    at every latitude), read across one cycle centred on the year the build
    simulates, from the
    same orbit the climate uses (no second simulation). The tilt is the
    year built's. None where the seasons have no such cycle: a round orbit,
    no wobble or orbit turn, a star that stands still or almost no tilt.
    """
    period = climatic_precession_period_years(wobble)
    tilt = effective_obliquity(simulated_obliquity_deg(
        {**wobble, **{name: _value(source, name) for name in (
            "obliquity_cycle_amplitude_deg", "obliquity_cycle_period_years",
            "exomoon_enabled")}}))
    fixed = _value(source, "illumination_mode") == "fixed"
    if period <= 0.0 or eccentricity <= 0.0 or fixed or tilt < 0.5:
        return None
    built = float(wobble["precession_year"])
    samples = []
    for step in range(SEASONS_CYCLE_SAMPLES + 1):
        offset = period * (step / SEASONS_CYCLE_SAMPLES - 0.5)
        phase = precessed_periapsis_phase_deg({**wobble, "precession_year": built + offset})
        samples.append({
            "years_from_built": round(offset, 1),
            "north_pct": round(100.0 * (_midsummer_share(eccentricity, phase, 0.5) - 1.0), 2),
            "south_pct": round(100.0 * (_midsummer_share(eccentricity, phase, 0.0) - 1.0), 2),
        })
    rate = climatic_precession_rate_per_year(wobble)
    now = precessed_periapsis_phase_deg(wobble)

    def years_to(target):
        # The closest approach at a midsummer: phase 180 is northern, 0 southern.
        gap = (target - now) if rate > 0.0 else (now - target)
        return round((gap % 360.0) / 360.0 * period, 1)

    return {
        "period_years": round(period, 3),
        "tilt_deg": round(tilt, 3),
        "samples": samples,
        "now": {
            "north_pct": round(100.0 * (_midsummer_share(eccentricity, now, 0.5) - 1.0), 2),
            "south_pct": round(100.0 * (_midsummer_share(eccentricity, now, 0.0) - 1.0), 2),
        },
        "north_strongest_in_years": years_to(180.0),
        "south_strongest_in_years": years_to(0.0),
    }


#: A nod this large is worth a warning: the build holds the tilt at its mean.
NUTATION_NOTE_ARCSEC = 3600.0


def _cycles_reading(source, wobble: Mapping[str, float],
                    wobble_years: float | None) -> dict[str, Any]:
    """The tilt's own swing, the moon's nod of the axis and its node's turn."""
    names = ("axial_tilt_deg", "obliquity_cycle_amplitude_deg",
             "obliquity_cycle_period_years", "exomoon_enabled", "chaotic_obliquity",
             "orbital_distance_au", "orbital_eccentricity", "star_mass_solar",
             "moon_mass_lunar", "moon_distance_km")
    values = {name: _value(source, name) for name in names}
    values["precession_year"] = wobble["precession_year"]
    low, high = obliquity_range_deg(values)
    swing = float(values["obliquity_cycle_amplitude_deg"] or 0.0)
    out: dict[str, Any] = {
        "obliquity": {
            "now_deg": round(simulated_obliquity_deg(values), 3),
            "low_deg": round(low, 3), "high_deg": round(high, 3),
            "amplitude_deg": round(swing, 3),
            "period_years": round(float(values["obliquity_cycle_period_years"] or 0.0), 3),
            # Deep Time's chaotic wandering, where the tilt is left to wander.
            "chaotic_range_deg": ([round(edge, 3) for edge in chaotic_tilt_range_deg(
                float(values["axial_tilt_deg"]))]
                if values["chaotic_obliquity"] and not values["exomoon_enabled"] else None),
        },
        "nutation": None,
        "moon_node": None,
    }
    if is_moonless(values["moon_mass_lunar"]) or values["exomoon_enabled"]:
        return out
    day = _number(source, "day_length_hours", 1e-6) / 24.0
    year_days = _number(source, "year_length_days", 1e-6) * day
    month_days = _number(source, "moon_orbital_period_days", 1e-6) * day
    inclination = _number(source, "moon_inclination_deg", 0.0, 180.0)
    node = moon_node_period_years(year_days, month_days, inclination)
    if node is None:
        return out
    node_days = node * EARTH_YEAR_DAYS
    eclipse_year = 1.0 / (1.0 / year_days + 1.0 / node_days)
    # Said in the world's own years, as the wobble's settings count them.
    node_own_years = node_days / year_days
    out["moon_node"] = {
        "period_years": round(node_own_years, 3),
        "eclipse_year_earth_days": round(eclipse_year, 3),
        "eclipse_year_local_days": round(eclipse_year / day, 3),
        "earlier_each_year_local_days": round((year_days - eclipse_year) / day, 3),
    }
    nod = nutation_arcsec(wobble_years, moon_share_of_wobble(values), inclination, node)
    out["nutation"] = {"period_years": round(node_own_years, 3), "amplitude_arcsec": round(nod, 2),
                       "matters": nod >= NUTATION_NOTE_ARCSEC}
    return out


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
    return f"{value:z.1f}".rstrip("0").rstrip(".")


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


#: The settings a Deep Time run sends as the world's orbit
#: (web/geologic-history.js ORBIT_RUN_SETTINGS).
DEEP_TIME_ORBIT_SETTINGS = (
    "axial_tilt_deg", "orbital_eccentricity", "precession_period_years",
    "apsidal_precession_period_years", "obliquity_cycle_amplitude_deg",
    "obliquity_cycle_period_years", "chaotic_obliquity")


def _deep_time_reading(source) -> dict[str, Any]:
    """The orbit a Deep Time run would follow for this world now, read the
    way a saved history's is (world/orbit.py deep_time_orbit_reading), so the
    Deep Time panel can say when a history ran on another orbit."""
    import dataclasses
    from .geologic_history import CycleConfig
    from .orbit import deep_time_orbit_reading, deep_time_orbit_terms
    orbit = {name: _value(source, name) for name in DEEP_TIME_ORBIT_SETTINGS}
    orbit["chaotic_obliquity"] = orbit["chaotic_obliquity"] is True
    return deep_time_orbit_reading(dataclasses.replace(
        CycleConfig(), **deep_time_orbit_terms(orbit)))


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
    # So does a spin locked to its orbit (world/orbit.py spin_orbit_fields).
    locked = spin_orbit_fields(source)
    resonance = None
    if locked:
        base = (dict(source) if isinstance(source, Mapping) else
                {item.name: getattr(source, item.name) for item in fields(source)})
        mode = str(_value(source, "spin_orbit_resonance"))
        solar = solar_day_hours(base)
        source = {**base, **locked}
        resonance = {
            "mode": mode, "derived": locked,
            "spin_hours": locked["day_length_hours"],
            "solar_day_earth_days": None if solar is None else round(solar / 24.0, 3),
        }

    radius_km = _number(source, "radius_km", 1.0)
    gravity = _number(source, "gravity", 1e-6)
    day_hours = _number(source, "day_length_hours", 1e-6)
    year_local_days = _number(source, "year_length_days", 1e-6)
    luminosity = _number(source, "star_luminosity_solar", 0.0001)
    star_mass = _number(source, "star_mass_solar", 0.01)
    distance_au = _number(source, "orbital_distance_au", 0.001)
    eccentricity = _number(source, "orbital_eccentricity", 0.0, 0.999)
    periapsis_set = _number(source, "longitude_of_periapsis_deg", -1e12)
    wobble = {
        "longitude_of_periapsis_deg": periapsis_set,
        "precession_period_years": _number(source, "precession_period_years", 0.0),
        "apsidal_precession_period_years": _number(
            source, "apsidal_precession_period_years", 0.0),
        "precession_year": _number(source, "precession_year", -1e12),
        # A planet turned over wobbles the other way (world/orbit.py
        # wobble_sense).
        "axial_tilt_deg": _number(source, "axial_tilt_deg", 0.0, 180.0)}
    precession_year = wobble["precession_year"]
    # The closest approach walks round the seasons at the two turns' rates
    # together: the axis's wobble and the orbit's own turn.
    precession_years = climatic_precession_period_years(wobble)
    periapsis_phase = precessed_periapsis_phase_deg(wobble)
    irradiance = _number(source, "stellar_irradiance_wm2", 1e-6)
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

    if fixed_light and resonance and resonance["mode"] == "1:1":
        rotation_effect = ("One face always to the star: the lit hemisphere, dark hemisphere "
                           "and terminator never move. The spin is the orbit, and it sets the "
                           "Coriolis strength the locked circulation turns with.")
    elif fixed_light:
        rotation_effect = ("The stellar direction is fixed in world coordinates: the lit hemisphere, "
                           "dark hemisphere and terminator do not sweep around each day. "
                           "Day length still sets the modeled spin and Coriolis strength; "
                           "this option does not prove synchronous rotation or solve its circulation.")

    # A close second star is circled with the first, and a far one adds its
    # light at its distance (world/planetary_system.py): the year and the
    # starlight are the system's. A single star's are its own.
    from .planetary_system import (binary_reading, ring_reading, star_system,
                                   system_luminosity, system_mass)
    binary = star_system(source) != "single"
    starlight = system_luminosity(source, luminosity) if binary else luminosity
    kepler_earth_days = kepler_year_earth_days(
        distance_au, system_mass(source, star_mass) if binary else star_mass)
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
        irradiance * starlight
        / (distance_au ** 2 * math.sqrt(max(1.0 - eccentricity ** 2, 1e-9)))
    )
    periapsis_flux = irradiance * starlight / max(periapsis_au ** 2, 1e-12)
    apoapsis_flux = irradiance * starlight / max(apoapsis_au ** 2, 1e-12)
    # The irradiance is on Earth's scale, so Earth's own sunlight is the
    # climate's calibration (world/orbit.py climate_irradiance_wm2): the two
    # ratios are one.
    flux_ratio = mean_flux / EARTH_SOLAR_CONSTANT_WM2
    flux_ratio_to_earth = flux_ratio
    # The climate's own response to the starlight (world/climate.py).
    temperature_offset_c = 288.0 * (flux_ratio ** 0.25 - 1.0)
    main_sequence = main_sequence_luminosity(star_mass)
    temperature_k = star_temperature_k(star_mass, luminosity)
    letter = spectral_class(temperature_k)
    luminosity_ratio = luminosity / max(main_sequence, 1e-12)
    if luminosity_ratio > LUMINOSITY_NOTE_RATIO or luminosity_ratio < 1.0 / LUMINOSITY_NOTE_RATIO:
        likeness = ("brighter, as an ageing star or a giant would be"
                    if luminosity_ratio > 1.0 else
                    "fainter, as a white dwarf would be")
        luminosity_note = (
            f"A main-sequence star of this mass shines about "
            f"{main_sequence:.3g} Suns; {luminosity:.3g} is {likeness}. "
            "The climate uses the luminosity entered.")
    else:
        luminosity_note = (
            "The luminosity agrees with a main-sequence star of this mass.")
    approach = closest_approach(periapsis_phase)
    cycle = precession_cycle(periapsis_phase_from_longitude(periapsis_set),
                             signed_climatic_period_years(wobble),
                             precession_year)
    warnings = _system_warnings(
        flux_ratio_to_earth, temperature_offset_c, eccentricity,
        periapsis_flux, apoapsis_flux, distance_au, star_mass,
        precession_years, fixed_light, approach["solar_longitude_deg"],
        runaway_note=_runaway_note(source))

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
            # The closest approach in the simulated year, precession and all.
            "periapsis": approach,
            "precession": cycle,
            "affected_stages": ["climate", "hydrology", "calendar"],
        },
        "axis": _axis_reading(source, wobble, tilt, periapsis_phase, eccentricity),
        "star": {
            "mass_solar": round(star_mass, 6),
            "luminosity_solar": round(luminosity, 6),
            "annual_mean_flux_w_m2": round(mean_flux, 3),
            "flux_ratio_to_atlas_reference": round(flux_ratio, 4),
            "periapsis_flux_w_m2": round(periapsis_flux, 3),
            "apoapsis_flux_w_m2": round(apoapsis_flux, 3),
            "flux_ratio_to_earth": round(flux_ratio_to_earth, 4),
            "temperature_offset_c": round(temperature_offset_c, 2),
            "main_sequence_luminosity_solar": round(main_sequence, 6),
            "temperature_k": round(temperature_k, 0),
            "spectral_class": letter,
            "kind": _star_class_name(letter),
            "luminosity_note": luminosity_note,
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
        "resonance": resonance,
        "warnings": warnings,
        "model_limits": [
            "CartoVox models stellar luminosity and mass, not stellar colour, spectrum, flares, or age; the star's type and temperature are read from them.",
            "Precession is a slow turn of the spin axis round its cone and of the seasons against the orbit: each build simulates one year of it, not a wobble within a year.",
            "The wobble's own estimate assumes a fluid planet's bulge; a real planet's interior sets its true rate.",
            "The tilt's swing is simulated at one year of its cycle; Deep Time follows the whole swing. The moon's nod of the axis is shown, not simulated.",
            "The orbit is a prescribed climatology, not an N-body stability simulation.",
            ("One dominant moon sets the calendar's months. Moons added later in Sky & planet, "
             "Sky setup, add their tides to its own, join it in steadying the tilt and are "
             "checked for whether they keep their orbits."),
            "Tidal values are equilibrium ranges amplified from generated shelves and bays, not hourly tide tables.",
        ],
    }
    if resonance:
        summary["model_limits"].append(
            "A 3:2 world's sun crosses its sky once every two orbits; the climate still averages "
            "each spin's sunlight, so its year-long afternoons and nights are approximate."
            if resonance["mode"] == "3:2" else
            "A locked world is built under Permanent day/night with its spin once an orbit. "
            "Its climate is a reduced-order model of a locked atmosphere and sea, not a "
            "full simulation: radiative balance with the day's heat carried to the night "
            "by the air (more as the air thickens) and by the sea, a permanent storm under "
            "the star fed by the night's inflow, a superrotating equatorial jet on a fast "
            "turner, and the night's snow from the return flow aloft. Its tilt is taken "
            "as eroded by the tides, so only an eccentric orbit gives it seasons.")
    # Rings and a second star, said beside the rest (world/planetary_system.py).
    summary["rings"] = ring_reading(source)
    summary["star_system"] = binary_reading(source)
    if summary["rings"]:
        summary["model_limits"].append(
            "Rings shade the ground as a thin sheet of even thickness; their own "
            "reflected light and the planet's shadow on them do not warm or cool it.")
    if binary:
        summary["model_limits"].append(
            "A second star's light is averaged over its orbit: the climate gets the pair's "
            "year-mean starlight, not the few-day flicker of a close pair or a far star's "
            "slow orbit.")
    summary["deep_time_orbit"] = None if exomoon else _deep_time_reading(source)
    if exomoon:
        # The day, year and tilt come from the host; each approximation the
        # moon makes is said beside the others.
        summary["exomoon"] = exomoon
        # A host-locked moon's axis is held by its host, not wobbled by its
        # star: the planet's estimate does not apply.
        summary["axis"]["physical_period_years"] = None
        summary["satellite"]["model"] = "giant host"
        summary["rotation"]["effect"] = (
            "Host-locked: one face always toward the host, so the solar day is "
            "the orbit around it lengthened by the host's year. "
            + summary["rotation"]["effect"])
        summary["model_limits"] = [
            limit for limit in summary["model_limits"]
            if not limit.startswith("One dominant moon")] + exomoon["approximations"]
    return summary
