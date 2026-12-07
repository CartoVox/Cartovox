"""Orbital forcing shared by the finished-world and deep-time climate models.

The map generator does not integrate an N-body system.  It does preserve the
parts of an orbit that matter most to a climatology: stellar flux follows the
inverse-square law, eccentricity changes star--planet distance through the
year, obliquity moves the subsolar latitude, and apsidal precession decides
which hemisphere's summer occurs near periapsis.

Deep Time uses deterministic Milankovitch-style quasiperiodic terms.  Their
periods are deliberately expressed in millions of years so geological
snapshots can report the exact state that drove their climate proxy.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from types import SimpleNamespace
from typing import Dict, Mapping, Optional

import numpy as np


EARTH_RADIUS_KM = 6371.0
EARTH_GRAVITY_MS2 = 9.80665
LUNAR_MASS_EARTH = 0.012300037
SOLAR_MASS_EARTH = 332946.0
AU_KM = 149_597_870.7
# The shipped climate was calibrated at this top-of-atmosphere flux: the app's
# own units, in which the Sun at 1 AU is 1395. Keeping a named reference lets
# the stellar irradiance change the heat budget instead of accidentally
# dividing itself back out during calibration.
REFERENCE_SOLAR_CONSTANT_WM2 = 1395.0
#: Earth's measured solar constant (total solar irradiance, Kopp & Lean
#: 2011). An author enters ``stellar_irradiance_wm2`` on this scale, so
#: Earth's own 1361 builds the climate the app was calibrated at, and every
#: other value builds in proportion (``climate_irradiance_wm2``).
EARTH_SOLAR_CONSTANT_WM2 = 1361.0
EARTH_ORBIT_DAYS = 365.2568983
SUN_TEMPERATURE_K = 5772.0

#: The climate counts its year from northern midwinter, which is solar
#: longitude 270 degrees; the calendar counts from the northern spring
#: equinox, solar longitude 0. The climate's ``periapsis_phase_deg`` is
#: measured from its zero, so 0 puts the closest approach at northern
#: midwinter.
PHASE_ZERO_SOLAR_LONGITUDE_DEG = 270.0

#: An author enters the closest approach as astronomy tables give it: the
#: longitude of periapsis, measured from the planet's own northern spring
#: equinox (Earth 102.9 degrees). The sun then stands 180 degrees round the
#: sky from it, so the longitude that falls at northern midwinter (the
#: climate's phase 0) is 270 - 180 = 90.
PERIAPSIS_LONGITUDE_AT_PHASE_ZERO_DEG = PHASE_ZERO_SOLAR_LONGITUDE_DEG - 180.0


def climate_irradiance_wm2(stellar_irradiance_wm2) -> float:
    """The climate's sunlight, in the app's own units, for an author's
    stellar irradiance in W/m2 at 1 AU: Earth's measured 1361 is the 1395
    the climate was calibrated at, and every other value in proportion."""
    return REFERENCE_SOLAR_CONSTANT_WM2 * (
        float(stellar_irradiance_wm2) / EARTH_SOLAR_CONSTANT_WM2)


def author_irradiance_wm2(climate_wm2):
    """An app-units flux (``climate_irradiance_wm2``) back in Earth's W/m2,
    for anything shown to an author beside Earth's own figures."""
    return np.asarray(climate_wm2, dtype=float) * (
        EARTH_SOLAR_CONSTANT_WM2 / REFERENCE_SOLAR_CONSTANT_WM2)


def periapsis_phase_from_longitude(longitude_deg) -> float:
    """The climate's phase of the closest approach (degrees after northern
    midwinter) for an author's longitude of periapsis (degrees after the
    northern spring equinox): Earth's 102.9 is 12.9, Mars's 71 is 341."""
    return (float(longitude_deg) - PERIAPSIS_LONGITUDE_AT_PHASE_ZERO_DEG) % 360.0


def periapsis_longitude_from_phase(phase_deg) -> float:
    """The longitude of periapsis for a climate phase; the inverse of
    ``periapsis_phase_from_longitude``."""
    return (float(phase_deg) + PERIAPSIS_LONGITUDE_AT_PHASE_ZERO_DEG) % 360.0

#: The year length, in hours, the seasonal damping settings were calibrated
#: at: the default world's 402 local days of 26 hours.
REFERENCE_YEAR_HOURS = 402.0 * 26.0


#: Where an axial tilt turns the planet over. Past it the pole the author
#: calls north points below the orbital plane (the IAU convention: Uranus is
#: 97.8 degrees, Venus 177.4), so the planet spins against its orbit.
TURNED_OVER_DEG = 90.0


def effective_obliquity(tilt_deg) -> float:
    """The tilt the seasons see: an axial tilt folded into 0..90 degrees.

    Sunlight only knows how far the spin axis leans from the orbit's normal,
    not which end of it the author calls north: a planet tilted 97 degrees
    has the seasons of one tilted 83, and one tilted 180 has none at all.
    What does change past 90 is the spin, which ``config.rotation_sign``
    carries. Every reader that is linear in the tilt (the ITCZ's swing,
    daylight, the noon sun, the midnight-sun circle) takes this; a tilt of
    90 or less is handed back unchanged, the very same number.
    """
    tilt = float(tilt_deg)
    if tilt > TURNED_OVER_DEG:
        return 2.0 * TURNED_OVER_DEG - tilt
    return tilt


def is_turned_over(tilt_deg) -> bool:
    """True for a tilt past 90 degrees: the planet lies turned over."""
    try:
        return float(tilt_deg) > TURNED_OVER_DEG
    except (TypeError, ValueError):
        return False


#: Earth's spin axis goes once round its cone in about 25,772 years (the
#: IAU 2006 rate, 50.29 arcseconds a year), the yardstick the physical
#: estimate below is scaled from.
EARTH_AXIAL_PRECESSION_YEARS = 25_772.0
EARTH_OBLIQUITY_DEG = 23.44


def _source(source):
    return SimpleNamespace(**source) if isinstance(source, Mapping) else source


def _period(value) -> float:
    value = float(value or 0.0)
    return value if value > 0.0 and np.isfinite(value) else 0.0


def wobble_sense(source) -> float:
    """+1 where the axis wobbles against the orbit, -1 where it wobbles with it.

    The star's pull on the equatorial bulge turns the spin axis round the
    orbit's normal at a rate that goes as the cosine of the tilt: backwards
    against the orbit for a tilt under 90 degrees (Earth's equinoxes slip
    back), forwards with it for a planet turned over, whose cosine is
    negative. The period is the same either way.
    """
    source = _source(source)
    return -1.0 if is_turned_over(getattr(source, "axial_tilt_deg", 0.0)) else 1.0


def climatic_precession_rate_per_year(source) -> float:
    """Turns a year the closest approach makes through the seasons; signed.

    Two turns add: the spin axis's own wobble round its cone
    (``precession_period_years``), which carries the seasons round the
    orbit, and the orbit's own slow turn against the stars
    (``apsidal_precession_period_years``), which carries the closest
    approach forwards. Under 90 degrees the wobble slips the seasons back
    to meet the closest approach and the rates add (Earth's 25,772 and about
    112,000 years make its 21,000-year cycle); a planet turned over wobbles
    forwards (``wobble_sense``), so its wobble takes the orbit's turn away.
    Positive walks the closest approach later through the seasons.
    """
    source = _source(source)
    axial = _period(getattr(source, "precession_period_years", None))
    apsidal = _period(getattr(source, "apsidal_precession_period_years", None))
    rate = 0.0
    if axial:
        rate += wobble_sense(source) / axial
    if apsidal:
        rate += 1.0 / apsidal
    return rate


def climatic_precession_period_years(source) -> float:
    """Years for the closest approach to come once round the seasons, either
    way round (``climatic_precession_rate_per_year``); 0 when nothing turns
    or the two turns cancel."""
    rate = abs(climatic_precession_rate_per_year(source))
    return 1.0 / rate if rate > 0.0 else 0.0


def signed_climatic_period_years(source) -> float:
    """``climatic_precession_period_years``, negative where the closest
    approach walks earlier through the seasons."""
    rate = climatic_precession_rate_per_year(source)
    return float(np.copysign(1.0 / abs(rate), rate)) if rate else 0.0


def axial_precession_deg(source) -> float:
    """How far the spin axis has gone round its cone in the simulated year.

    The axis keeps its tilt and turns about the orbit's normal, once every
    ``precession_period_years``; ``precession_year`` is the year of the
    cycle the build simulates. Measured the way an upright planet's axis
    goes, against the orbit: a planet turned over goes the other way round
    (``wobble_sense``). 0 at year 0 and without a wobble.
    """
    source = _source(source)
    period = _period(getattr(source, "precession_period_years", None))
    year = float(getattr(source, "precession_year", None) or 0.0)
    if not period or year == 0.0:
        return 0.0
    return (wobble_sense(source) * 360.0 * year / period) % 360.0


def periapsis_at_epoch(phase: float, signed_period_years: float, year: float) -> float:
    """Apply the signed cycle to years on either side of its reference epoch."""
    if not signed_period_years or not year:
        return phase
    return (phase + 360.0 * year / signed_period_years) % 360.0


def precessed_periapsis_phase_deg(source) -> float:
    """The closest approach's phase in the year the build simulates.

    ``longitude_of_periapsis_deg`` is where the closest approach falls in
    year 0, on the astronomers' scale (``periapsis_phase_from_longitude``);
    a source that already holds the climate's ``periapsis_phase_deg`` (a
    saved year's orbit) is read as it stands. Precession turns the spin axis (and with it the seasons) against the
    orbit, and the orbit may turn too, so the closest approach walks through
    the seasons at ``climatic_precession_rate_per_year``: later for an
    upright planet, and for a planet turned over later or earlier as its
    two turns decide. ``precession_year`` is the year of that cycle the build
    simulates. One year's climate depends on the precession only through
    this phase. No turn at all is no precession.
    """
    source = _source(source)
    longitude = getattr(source, "longitude_of_periapsis_deg", None)
    if longitude is not None:
        phase = periapsis_phase_from_longitude(longitude)
    else:
        phase = float(getattr(source, "periapsis_phase_deg", None) or 0.0)
    year = float(getattr(source, "precession_year", None) or 0.0)
    return periapsis_at_epoch(phase, signed_climatic_period_years(source), year)


def _exomoon(source) -> bool:
    return bool(getattr(source, "exomoon_enabled", False))


def simulated_obliquity_deg(source) -> float:
    """The tilt in the year the build simulates.

    With an obliquity cycle the tilt swings ``obliquity_cycle_amplitude_deg``
    either side of ``axial_tilt_deg`` once every
    ``obliquity_cycle_period_years`` (Earth swings 22.1 to 24.5 degrees every
    41,000 years), counted from ``precession_year`` as the wobble is: year 0
    is the tilt as set. It stays on its own side of 90 degrees, so the cycle
    never turns the planet over. A moon's tilt is its host's to set.
    """
    source = _source(source)
    tilt = float(getattr(source, "axial_tilt_deg", EARTH_OBLIQUITY_DEG))
    swing = float(getattr(source, "obliquity_cycle_amplitude_deg", None) or 0.0)
    period = _period(getattr(source, "obliquity_cycle_period_years", None))
    year = float(getattr(source, "precession_year", None) or 0.0)
    if not swing or not period or year == 0.0 or _exomoon(source):
        return tilt
    low, high = obliquity_range_deg(source)
    now = tilt + swing * float(np.sin(2.0 * np.pi * year / period))
    return float(min(max(now, low), high))


def obliquity_range_deg(source):
    """The lowest and highest tilt the obliquity cycle reaches."""
    source = _source(source)
    tilt = float(getattr(source, "axial_tilt_deg", EARTH_OBLIQUITY_DEG))
    swing = abs(float(getattr(source, "obliquity_cycle_amplitude_deg", None) or 0.0))
    if _exomoon(source):
        swing = 0.0
    floor, ceiling = ((0.0, TURNED_OVER_DEG) if tilt <= TURNED_OVER_DEG
                      else (TURNED_OVER_DEG, 2.0 * TURNED_OVER_DEG))
    return max(tilt - swing, floor), min(tilt + swing, ceiling)


#: The Moon's node goes round once in 18.61 years; the first-order solar
#: torque gives 17.9, so the estimate below is scaled to Earth's.
EARTH_MOON_NODE_YEARS = 18.61
EARTH_MOON_ORBIT_DAYS = 27.321661
EARTH_MOON_INCLINATION_DEG = 5.145
EARTH_YEAR_DAYS = 365.2422


def _node_years(year_days: float, moon_days: float, inclination_deg: float) -> float:
    return (4.0 / 3.0 * year_days ** 2 / moon_days
            / max(abs(np.cos(np.deg2rad(inclination_deg))), 1e-3) / EARTH_YEAR_DAYS)


def moon_node_period_years(year_earth_days, moon_earth_days,
                           inclination_deg=EARTH_MOON_INCLINATION_DEG) -> Optional[float]:
    """Years for a moon's orbit to turn its nodes once round, or None.

    The star's pull turns a moon's tilted orbit backwards round the planet's
    orbit (to first order 4/3 of the year squared over the month); the
    eclipse seasons come round with it. Scaled to Earth's 18.61 years.
    """
    year, month = float(year_earth_days), float(moon_earth_days)
    if not (year > 0.0 and month > 0.0) or month >= year:
        return None
    scale = EARTH_MOON_NODE_YEARS / _node_years(
        EARTH_ORBIT_DAYS, EARTH_MOON_ORBIT_DAYS, EARTH_MOON_INCLINATION_DEG)
    return float(_node_years(year, month, inclination_deg) * scale)


def nutation_arcsec(precession_years, moon_share, inclination_deg,
                    node_years) -> float:
    """How far a moon makes the spin axis nod, in arcseconds.

    The moon's share of the wobble's turning, swung by the tilt of its orbit
    and turned once a node period, nods the axis by about its rate times the
    sine of the inclination times the node period over 2 pi: Earth's 9.2.
    """
    if not (precession_years and node_years and moon_share > 0.0):
        return 0.0
    rate = 360.0 * 3600.0 / float(precession_years) * float(moon_share)
    return float(rate * abs(np.sin(np.deg2rad(inclination_deg)))
                 * float(node_years) / (2.0 * np.pi))


def added_moons_pull(moons) -> float:
    """What moons added in the Sky setup pull on the planet's equatorial
    bulge, in the units the wobble sums (solar masses over AU cubed): each
    moon's mass over its distance cubed, added. The torques of several moons
    on one bulge add, as their tides do (world/tides.py)."""
    pull = 0.0
    for moon in moons or ():
        distance = max(float(moon["distance_km"]), 1.0) / AU_KM
        pull += (max(float(moon["mass_lunar"]), 0.0) * LUNAR_MASS_EARTH
                 / SOLAR_MASS_EARTH / distance ** 3)
    return pull


def moon_share_of_wobble(source, added_moons=()) -> float:
    """The moons' share of the torque that wobbles the axis: the dominant
    moon's, with every moon added in the Sky setup (``added_moons``) beside
    it."""
    source = _source(source)
    distance = max(float(getattr(source, "orbital_distance_au", 1.0) or 1.0), 1e-6)
    eccentricity = min(max(float(getattr(source, "orbital_eccentricity", 0.0) or 0.0), 0.0), 0.99)
    star = (max(float(getattr(source, "star_mass_solar", 1.0) or 0.0), 0.0)
            / distance ** 3 / (1.0 - eccentricity ** 2) ** 1.5)
    moon_distance = max(float(getattr(source, "moon_distance_km", 384_400.0) or 1.0), 1.0) / AU_KM
    moon = (max(float(getattr(source, "moon_mass_lunar", 1.0) or 0.0), 0.0) * LUNAR_MASS_EARTH
            / SOLAR_MASS_EARTH / moon_distance ** 3)
    if added_moons:
        moon += added_moons_pull(added_moons)
    return moon / (star + moon) if star + moon > 0.0 else 0.0


#: Moons steady a tilt when they give at least this share of the torque that
#: wobbles the axis (Earth's Moon gives about 0.68). See ``moons_steady_tilt``.
STEADY_TILT_MOON_SHARE = 0.5


def moons_steady_tilt(source, added_moons=()) -> Dict[str, object]:
    """Whether the planet's moons, together, steady its tilt.

    A tilt wanders chaotically when the axis's wobble falls into step with
    the slow turning of the planet's orbit (Laskar and Robutel 1993); a large
    moon steadies Earth's by speeding the wobble past those rates. Every moon
    pulls on the same equatorial bulge, each as its mass over its distance
    cubed, so the moons' pulls add (``added_moons_pull``) and the rule reads
    their sum: the moons steady the tilt when they give at least
    ``STEADY_TILT_MOON_SHARE`` of the torque that turns the axis, the star
    giving the rest. Earth's Moon gives about 68%; Mars's moons almost none.
    A rule of thumb, not an integration of the axis: the chaotic zones also
    depend on the sibling planets the build does not model.
    """
    share = moon_share_of_wobble(source, added_moons)
    earth = moon_share_of_wobble({"orbital_distance_au": 1.0, "orbital_eccentricity": 0.0167,
                                  "star_mass_solar": 1.0, "moon_mass_lunar": 1.0,
                                  "moon_distance_km": 384_400.0})
    return {"moons_share": float(share), "earth_moon_share": float(earth),
            "steadied": bool(share >= STEADY_TILT_MOON_SHARE),
            "threshold": STEADY_TILT_MOON_SHARE}


#: Spin-orbit locks a world may be in: a free spin, Mercury's three turns
#: every two orbits, or one face always to its star.
SPIN_ORBIT_RESONANCES = ("none", "3:2", "1:1")


def spin_orbit_fields(source) -> Dict[str, object]:
    """The settings a spin-orbit lock decides, or {} for a free spin.

    The day is the spin the winds feel: two thirds of the orbit for 3:2,
    the whole orbit for 1:1 (within the day's range), and the year is the
    orbit in those days, both from Kepler's law; 1:1 also holds the star
    still over one face (Permanent day/night). Never depends on the settings
    it returns, so applying it twice changes nothing. A moon is locked to
    its host instead.
    """
    from .config import LIMITS
    source = _source(source)
    mode = str(getattr(source, "spin_orbit_resonance", "none") or "none")
    if mode not in SPIN_ORBIT_RESONANCES[1:] or _exomoon(source):
        return {}
    # A close pair is circled as one mass (world/planetary_system.py).
    from .planetary_system import system_mass
    orbit_hours = 24.0 * kepler_year_earth_days(
        getattr(source, "orbital_distance_au", 1.0),
        system_mass(source, getattr(source, "star_mass_solar", 1.0)))
    spin = orbit_hours * (2.0 / 3.0 if mode == "3:2" else 1.0)
    day_low, day_high = LIMITS["day_length_hours"]
    year_low, year_high = LIMITS["year_length_days"]
    day = min(max(spin, day_low), day_high)
    out: Dict[str, object] = {
        "day_length_hours": round(day, 6),
        "year_length_days": round(min(max(orbit_hours / day, year_low), year_high), 6),
    }
    if mode == "1:1":
        out["illumination_mode"] = "fixed"
    return out


def solar_day_hours(source) -> Optional[float]:
    """How long the sun takes to come back to the same place in the sky.

    For a free spin, the day as set. A 3:2 world's sun takes two whole
    orbits (Mercury: 176 Earth days); a 1:1 world has no solar day at all.
    """
    source = _source(source)
    mode = str(getattr(source, "spin_orbit_resonance", "none") or "none")
    if mode == "1:1" and not _exomoon(source):
        return None
    if mode == "3:2" and not _exomoon(source):
        return 2.0 * 24.0 * kepler_year_earth_days(
            getattr(source, "orbital_distance_au", 1.0), getattr(source, "star_mass_solar", 1.0))
    return float(getattr(source, "day_length_hours", 24.0))


def resolve_spin_orbit(cfg):
    """A config with its spin-orbit lock's day, year and light in place;
    ``cfg`` itself, untouched, for a free spin."""
    from dataclasses import replace
    derived = spin_orbit_fields(cfg)
    return replace(cfg, **derived) if derived else cfg


def physical_precession_period_years(source, added_moons=()) -> Optional[float]:
    """The wobble a planet like this would have, in Earth years, or None.

    A spinning planet bulges at its equator, and the star's and moon's pull
    on the bulge turns the spin axis round the orbit's normal like a
    gyroscope. The rate goes as the bulge (the spin squared, and radius
    over gravity for a fluid planet) over the spin, times the cosine of the
    tilt and the sum of each body's mass over its distance cubed; scaled
    from Earth's 25,772 years. A tilt of 90 degrees has no wobble. An
    estimate: a planet's real bulge depends on its interior.
    """
    source = _source(source)

    def number(name, fallback):
        try:
            value = float(getattr(source, name, fallback))
        except (TypeError, ValueError):
            return fallback
        return value if np.isfinite(value) else fallback

    tilt = effective_obliquity(number("axial_tilt_deg", EARTH_OBLIQUITY_DEG))
    cosine = abs(np.cos(np.deg2rad(tilt)))
    if cosine < 1e-6:
        return None
    day = max(number("day_length_hours", 24.0), 1e-6)
    radius = max(number("radius_km", EARTH_RADIUS_KM), 1.0) / EARTH_RADIUS_KM
    gravity = max(number("gravity", EARTH_GRAVITY_MS2), 1e-6) / EARTH_GRAVITY_MS2
    distance = max(number("orbital_distance_au", 1.0), 1e-6)
    eccentricity = min(max(number("orbital_eccentricity", 0.0), 0.0), 0.99)
    star = (max(number("star_mass_solar", 1.0), 0.0) / distance ** 3
            / (1.0 - eccentricity ** 2) ** 1.5)
    moon_distance = max(number("moon_distance_km", 384_400.0), 1.0) / AU_KM
    moon = (max(number("moon_mass_lunar", 1.0), 0.0) * LUNAR_MASS_EARTH
            / SOLAR_MASS_EARTH / moon_distance ** 3)
    if added_moons:
        # Moons added in the Sky setup pull on the same bulge.
        moon += added_moons_pull(added_moons)
    earth_moon = (LUNAR_MASS_EARTH / SOLAR_MASS_EARTH
                  / (384_400.0 / AU_KM) ** 3)
    pull = (star + moon) / (1.0 + earth_moon)
    rate = ((24.0 / day) * (radius / gravity)
            * (cosine / np.cos(np.deg2rad(EARTH_OBLIQUITY_DEG))) * pull)
    if rate <= 0.0:
        return None
    return float(EARTH_AXIAL_PRECESSION_YEARS / rate)


def year_in_earth_years(source) -> float:
    """The world's own year (``year_length_days`` of ``day_length_hours``)
    in Earth years. The wobble's settings and the year of the wobble count
    the world's own years, as its calendar does; an estimate worked in
    Earth years is divided by this to be offered in them."""
    source = _source(source)
    days = float(getattr(source, "year_length_days", None) or EARTH_YEAR_DAYS)
    hours = float(getattr(source, "day_length_hours", None) or 24.0)
    return max(days * hours / 24.0, 1e-9) / EARTH_YEAR_DAYS


def periapsis_solar_longitude_deg(periapsis_phase_deg) -> float:
    """Solar longitude (from the northern spring equinox) of the closest
    approach, for a phase measured from northern midwinter."""
    return (PHASE_ZERO_SOLAR_LONGITUDE_DEG + float(periapsis_phase_deg)) % 360.0


def kepler_year_earth_days(distance_au, star_mass_solar) -> float:
    """Kepler's third law: the orbit's period in Earth days."""
    return EARTH_ORBIT_DAYS * float(np.sqrt(
        float(distance_au) ** 3 / max(float(star_mass_solar), 1e-9)))


def main_sequence_luminosity(star_mass_solar) -> float:
    """Luminosity in Suns of a main-sequence star of this mass.

    The piecewise mass-luminosity relation (Duric 2004): 0.23 M^2.3 below
    0.43 Suns, M^4 to 2 Suns, 1.4 M^3.5 to 55 Suns, 32000 M above.
    """
    mass = max(float(star_mass_solar), 1e-6)
    if mass < 0.43:
        return 0.23 * mass ** 2.3
    if mass < 2.0:
        return mass ** 4.0
    if mass < 55.0:
        return 1.4 * mass ** 3.5
    return 32000.0 * mass


def main_sequence_radius(star_mass_solar) -> float:
    """Radius in Suns of a main-sequence star of this mass (R ~ M^0.8 below
    one Sun, M^0.57 above)."""
    mass = max(float(star_mass_solar), 1e-6)
    return mass ** 0.8 if mass < 1.0 else mass ** 0.57


def star_temperature_k(star_mass_solar, luminosity_solar) -> float:
    """Surface temperature from the luminosity and a main-sequence radius:
    Stefan-Boltzmann, L = 4 pi R^2 sigma T^4, against the Sun's 5,772 K."""
    radius = main_sequence_radius(star_mass_solar)
    return SUN_TEMPERATURE_K * (max(float(luminosity_solar), 1e-9)
                                / radius ** 2) ** 0.25


def spectral_class(temperature_k) -> str:
    """The Harvard letter for a surface temperature."""
    for letter, floor in (("O", 30000.0), ("B", 10000.0), ("A", 7500.0),
                          ("F", 6000.0), ("G", 5200.0), ("K", 3700.0)):
        if temperature_k >= floor:
            return letter
    return "M"


def seasonal_response(kept_share, year_hours):
    """Share of the seasonal swing a surface keeps over a year this long.

    A surface with heat capacity C and restoring rate L, forced at period P,
    keeps 1/sqrt(1 + (2 pi tau / P)^2) of its equilibrium swing, tau = C/L.
    The damping settings are that share at ``REFERENCE_YEAR_HOURS``, which
    fixes 2 pi tau / P there; another year scales it by P_ref / P. A longer
    year gives the sea time to warm through its summer, so the swing grows;
    a short year averages the seasons away. The reference year returns the
    share untouched.
    """
    hours = float(year_hours)
    if hours == REFERENCE_YEAR_HOURS or hours <= 0.0:
        return kept_share
    share = np.clip(np.asarray(kept_share, dtype=np.float64), 1e-6, 1.0)
    lag = np.sqrt(1.0 / share ** 2 - 1.0) * (REFERENCE_YEAR_HOURS / hours)
    return 1.0 / np.sqrt(1.0 + lag ** 2)


@dataclass(frozen=True)
class OrbitalState:
    """One fixed orbital configuration used by a climate calculation."""

    age_myr: float
    obliquity_deg: float
    eccentricity: float
    precession_deg: float
    semi_major_axis_au: float
    star_luminosity_solar: float
    star_mass_solar: float
    solar_constant_wm2: float
    milankovitch_enabled: bool = False

    def to_dict(self) -> Dict[str, object]:
        out = asdict(self)
        out["periapsis_distance_au"] = self.semi_major_axis_au * (
            1.0 - self.eccentricity)
        out["apoapsis_distance_au"] = self.semi_major_axis_au * (
            1.0 + self.eccentricity)
        out["annual_mean_stellar_flux_wm2"] = annual_mean_stellar_flux(self)
        out["precession_index"] = float(
            self.eccentricity * np.sin(np.deg2rad(self.precession_deg)))
        return out


def fixed_orbital_state(cfg,
                        override: Optional[Mapping[str, object]] = None
                        ) -> OrbitalState:
    """Resolve a normal world config, optionally using a selected-era state."""
    source = dict(override or {})
    from .planetary_system import system_luminosity, system_mass

    def value(name, fallback):
        item = source.get(name, fallback)
        return fallback if item is None else item

    return OrbitalState(
        age_myr=float(value("age_myr", 0.0)),
        obliquity_deg=float(value(
            "obliquity_deg", simulated_obliquity_deg(cfg)
            if hasattr(cfg, "axial_tilt_deg") else 23.44)),
        eccentricity=float(np.clip(value(
            "eccentricity", getattr(cfg, "orbital_eccentricity", 0.0)),
            0.0, 0.92)),
        precession_deg=float(value(
            "precession_deg", precessed_periapsis_phase_deg(cfg))) % 360.0,
        semi_major_axis_au=max(0.01, float(value(
            "semi_major_axis_au", getattr(cfg, "orbital_distance_au", 1.0)))),
        # A second star's light and mass join the first's
        # (world/planetary_system.py); a saved state already holds them.
        star_luminosity_solar=max(0.0001, float(value(
            "star_luminosity_solar", system_luminosity(
                cfg, getattr(cfg, "star_luminosity_solar", 1.0))))),
        star_mass_solar=max(0.01, float(value(
            "star_mass_solar", system_mass(cfg, getattr(cfg, "star_mass_solar", 1.0))))),
        solar_constant_wm2=max(1.0, float(value(
            "solar_constant_wm2", climate_irradiance_wm2(getattr(
                cfg, "stellar_irradiance_wm2", EARTH_SOLAR_CONSTANT_WM2))))),
        milankovitch_enabled=bool(value("milankovitch_enabled", False)),
    )


def _seed_phase(seed: int, salt: int) -> float:
    # Integer mixing avoids Python's salted hash and remains stable everywhere.
    value = (int(seed) * 2654435761 + salt * 2246822519) & 0xFFFFFFFF
    return 2.0 * np.pi * (value / 2**32)


#: A chaotic tilt (Mars: Laskar et al. 2004) wanders between a floor this
#: far below the tilt set and a ceiling this far above it, at random but
#: smoothly, with its turns about this many million years apart.
CHAOTIC_TILT_BELOW_DEG = 25.0
CHAOTIC_TILT_ABOVE_DEG = 35.0
CHAOTIC_TILT_STEP_MYR = 4.0


def _chaos_knot(seed: int, index: int) -> float:
    value = (int(seed) * 2654435761 + int(index) * 40503 * 2246822519
             + 0x9E3779B9) & 0xFFFFFFFF
    value = (value ^ (value >> 15)) * 2246822519 & 0xFFFFFFFF
    value = (value ^ (value >> 13)) * 3266489917 & 0xFFFFFFFF
    return ((value ^ (value >> 16)) & 0xFFFFFFFF) / 2**32


def chaotic_tilt_range_deg(mean_deg: float):
    """The floor and ceiling a chaotic tilt wanders between, on the tilt's
    own side of 90 degrees: Mars's 25 degrees wander 0 to 60."""
    floor, ceiling = ((0.0, TURNED_OVER_DEG) if mean_deg <= TURNED_OVER_DEG
                      else (TURNED_OVER_DEG, 2.0 * TURNED_OVER_DEG))
    return (max(floor, mean_deg - CHAOTIC_TILT_BELOW_DEG),
            min(ceiling, mean_deg + CHAOTIC_TILT_ABOVE_DEG))


def chaotic_tilt_deg(seed: int, mean_deg: float, age_myr: float) -> float:
    """A chaotic tilt at one era: seeded and smooth, never integrated.

    Without a large moon to steady it, a planet's tilt is pushed about by
    resonances with its neighbours and wanders over tens of degrees in a few
    million years (Laskar and Robutel 1993). This draws that wandering as
    smoothly joined random turns between ``chaotic_tilt_range_deg``: the
    same seed and era give the same tilt, as Deep Time needs.
    """
    low, high = chaotic_tilt_range_deg(float(mean_deg))
    at = float(age_myr) / CHAOTIC_TILT_STEP_MYR
    index = int(np.floor(at))
    blend = at - index
    blend = blend * blend * (3.0 - 2.0 * blend)
    share = ((1.0 - blend) * _chaos_knot(seed, index)
             + blend * _chaos_knot(seed, index + 1))
    return float(low + (high - low) * share)


def deep_time_orbit_terms(source) -> Dict[str, object]:
    """The world's own orbit as Deep Time's climate cycles read it.

    Deep Time ran every world on Earth's numbers: a 23.44 degree tilt
    swinging 2.4 every 41,000 years, Earth's eccentricity and a 23,000-year
    precession. This hands it the world's tilt, eccentricity and wobble,
    and its tilt swing (or chaotic tilt) where one is set; a cycle the world
    does not set keeps Earth's. A moon's tilt is its host's
    (world/exomoon.py ``deep_time_terms``).
    """
    source = _source(source)
    out: Dict[str, object] = {}
    if not _exomoon(source):
        tilt = getattr(source, "axial_tilt_deg", None)
        if tilt is not None:
            out["obliquity_mean_deg"] = float(tilt)
        swing = float(getattr(source, "obliquity_cycle_amplitude_deg", None) or 0.0)
        swing_years = _period(getattr(source, "obliquity_cycle_period_years", None))
        if swing > 0.0 and swing_years:
            out["obliquity_amplitude_deg"] = swing
            out["obliquity_period_myr"] = swing_years / 1.0e6
        out["chaotic_obliquity"] = bool(getattr(source, "chaotic_obliquity", False))
    eccentricity = float(getattr(source, "orbital_eccentricity", None) or 0.0)
    if eccentricity > 0.0:
        out["eccentricity_mean"] = min(eccentricity, 0.92)
    # Its length only: a step of millions of years samples the cycle far
    # too sparsely for its direction to show.
    climatic = climatic_precession_period_years(source)
    if climatic:
        out["precession_period_myr"] = climatic / 1.0e6
    return out


def deep_time_orbit_reading(cycle) -> Dict[str, object]:
    """The orbit a Deep Time run's climate cycles follow, in an author's terms.

    ``cycle`` is a history's config (world/geologic_history.py CycleConfig,
    or its saved dict): the tilt it swings about and the lowest and highest
    it reaches (a chaotic tilt's whole wandering span, the regular swing on
    top, as the glacial phase reads it), the eccentricity, the years the
    closest approach takes round the seasons, the tilt's swing, and whether
    the cycles ran at all. Without them the tilt and orbit held still.
    """
    cycle = _source(cycle)
    tilt = float(getattr(cycle, "obliquity_mean_deg", EARTH_OBLIQUITY_DEG))
    swing = float(getattr(cycle, "obliquity_amplitude_deg", 0.0) or 0.0)
    chaotic = bool(getattr(cycle, "chaotic_obliquity", False))
    cycles = bool(getattr(cycle, "milankovitch_enabled", True))
    floor, ceiling = ((0.0, TURNED_OVER_DEG) if tilt <= TURNED_OVER_DEG
                      else (TURNED_OVER_DEG, 2.0 * TURNED_OVER_DEG))
    if not cycles:
        low = high = tilt
    elif chaotic:
        low, high = chaotic_tilt_range_deg(tilt)
        low, high = max(floor, low - swing), min(ceiling, high + swing)
    else:
        low, high = max(floor, tilt - swing), min(ceiling, tilt + swing)
    return {
        "tilt_deg": round(tilt, 3),
        "tilt_low_deg": round(low, 3),
        "tilt_high_deg": round(high, 3),
        "eccentricity": round(float(getattr(cycle, "eccentricity_mean", 0.0) or 0.0), 5),
        "seasons_cycle_years": round(
            float(getattr(cycle, "precession_period_myr", 0.0) or 0.0) * 1.0e6, 1),
        "tilt_swing_deg": round(swing, 3),
        "tilt_swing_years": round(
            float(getattr(cycle, "obliquity_period_myr", 0.0) or 0.0) * 1.0e6, 1),
        "chaotic": chaotic,
        "cycles": cycles,
    }


def milankovitch_state(cfg, age_myr: float) -> OrbitalState:
    """Deterministic obliquity, eccentricity, and precession at one era.

    This is a compact quasiperiodic forcing model, not an N-body integration.
    Defaults use the familiar approximately 41 kyr obliquity, 95/405 kyr
    eccentricity, and 23 kyr climatic-precession bands.
    """
    from .planetary_system import system_luminosity, system_mass
    seed = int(getattr(cfg, "seed", 0))
    enabled = bool(getattr(cfg, "milankovitch_enabled", True))
    mean_tilt = float(getattr(cfg, "obliquity_mean_deg", 23.44))
    mean_ecc = float(getattr(cfg, "eccentricity_mean", 0.028))
    chaotic = bool(getattr(cfg, "chaotic_obliquity", False))
    if enabled:
        # A chaotic tilt wanders round the tilt set; the regular swing rides
        # on top of wherever it has wandered to.
        centre = chaotic_tilt_deg(seed, mean_tilt, age_myr) if chaotic else mean_tilt
        tilt = centre + float(getattr(
            cfg, "obliquity_amplitude_deg", 2.4)) * np.sin(
                2.0 * np.pi * age_myr / float(getattr(
                    cfg, "obliquity_period_myr", 0.041))
                + _seed_phase(seed, 11))
        eccentricity = (
            mean_ecc
            + float(getattr(cfg, "eccentricity_short_amplitude", 0.018))
            * np.sin(2.0 * np.pi * age_myr / float(getattr(
                cfg, "eccentricity_short_period_myr", 0.095))
                     + _seed_phase(seed, 17))
            + float(getattr(cfg, "eccentricity_long_amplitude", 0.012))
            * np.sin(2.0 * np.pi * age_myr / float(getattr(
                cfg, "eccentricity_long_period_myr", 0.405))
                     + _seed_phase(seed, 23)))
        precession = np.rad2deg(
            2.0 * np.pi * age_myr / float(getattr(
                cfg, "precession_period_myr", 0.023))
            + _seed_phase(seed, 31)) % 360.0
    else:
        tilt = mean_tilt
        eccentricity = mean_ecc
        precession = float(getattr(cfg, "precession_deg", 0.0))

    # The tilt keeps to its own side of 90 degrees: a planet turned over
    # stays turned over through its history.
    floor, ceiling = ((0.0, TURNED_OVER_DEG) if mean_tilt <= TURNED_OVER_DEG
                      else (TURNED_OVER_DEG, 2.0 * TURNED_OVER_DEG))
    return OrbitalState(
        age_myr=float(age_myr),
        obliquity_deg=float(np.clip(tilt, floor, ceiling)),
        eccentricity=float(np.clip(eccentricity, 0.0,
                                   0.92 if mean_ecc > 0.35 else 0.35)),
        precession_deg=float(precession % 360.0),
        semi_major_axis_au=max(0.01, float(getattr(
            cfg, "orbital_distance_au", 1.0))),
        star_luminosity_solar=max(0.0001, float(system_luminosity(
            cfg, getattr(cfg, "star_luminosity_solar", 1.0)))),
        star_mass_solar=max(0.01, float(system_mass(
            cfg, getattr(cfg, "star_mass_solar", 1.0)))),
        solar_constant_wm2=max(1.0, float(getattr(
            cfg, "solar_constant_wm2", REFERENCE_SOLAR_CONSTANT_WM2))),
        milankovitch_enabled=enabled,
    )


def orbital_distance_au(state: OrbitalState, orbital_phase) -> np.ndarray:
    """Star distance at solar longitude phase (0 = northern midwinter)."""
    phase = np.asarray(orbital_phase, dtype=np.float64)
    true_anomaly = 2.0 * np.pi * phase - np.deg2rad(state.precession_deg)
    e = state.eccentricity
    return state.semi_major_axis_au * (1.0 - e * e) / np.maximum(
        1.0 + e * np.cos(true_anomaly), 1e-9)


def stellar_flux_wm2(state: OrbitalState, orbital_phase) -> np.ndarray:
    """Top-of-atmosphere stellar flux by the inverse-square law."""
    distance = orbital_distance_au(state, orbital_phase)
    return (state.solar_constant_wm2 * state.star_luminosity_solar
            / np.maximum(distance * distance, 1e-12))


def annual_mean_stellar_flux(state: OrbitalState) -> float:
    """Time-mean flux for a Kepler ellipse."""
    return float(
        state.solar_constant_wm2 * state.star_luminosity_solar
        / (state.semi_major_axis_au ** 2
           * np.sqrt(max(1.0 - state.eccentricity ** 2, 1e-9))))


def orbital_time_weights(state: OrbitalState, phases) -> np.ndarray:
    """Residence-time weights for samples equally spaced in solar longitude."""
    distance = orbital_distance_au(state, phases)
    weights = distance * distance  # Kepler's second law: dt/dtheta proportional r^2
    return weights / np.maximum(np.sum(weights), 1e-12)


def saved_illumination(fields) -> Dict[str, object]:
    """The light a saved world was built under, from its saved fields.

    Only a fixed-light build saves the illumination fields, so a world
    without them was built rotating, whatever its settings say now.
    ``fields`` is an open world_data.npz or a mapping of its arrays.
    """
    def scalar(name):
        return float(np.asarray(fields[name]).reshape(-1)[0])
    if ("illumination_fixed" in getattr(fields, "files", fields)
            and bool(np.asarray(fields["illumination_fixed"]).reshape(-1)[0])):
        return {"illumination_mode": "fixed",
                "substellar_lat_deg": scalar("substellar_lat_deg"),
                "substellar_lon_deg": scalar("substellar_lon_deg")}
    return {"illumination_mode": "rotating", "substellar_lat_deg": 0.0,
            "substellar_lon_deg": 0.0}


def fixed_stellar_insolation(lat_rad, lon_rad, substellar_lat_deg,
                             substellar_lon_deg, stellar_flux):
    """Stationary TOA flux in W/m²; projected beam area S max(n·s, 0).

    The illuminated hemisphere integrates to pi R² S, hence global mean S/4.
    This is illumination geometry, not a synchronously rotating circulation model.
    """
    slat, slon = np.deg2rad([substellar_lat_deg, substellar_lon_deg])
    cosine = (np.sin(lat_rad) * np.sin(slat)
              + np.cos(lat_rad) * np.cos(slat) * np.cos(lon_rad - slon))
    return np.asarray(stellar_flux) * np.maximum(cosine, 0.0)


def daily_mean_insolation(lat_rad: np.ndarray, declination_rad: float,
                          stellar_flux: float) -> np.ndarray:
    """Daily-mean top-of-atmosphere insolation, including polar day/night."""
    cos_h = np.clip(
        -np.tan(lat_rad) * np.tan(declination_rad), -1.0, 1.0)
    hour_angle = np.arccos(cos_h)
    q = (stellar_flux / np.pi) * (
        hour_angle * np.sin(lat_rad) * np.sin(declination_rad)
        + np.cos(lat_rad) * np.cos(declination_rad) * np.sin(hour_angle))
    return np.maximum(q, 0.0)


def solar_declination(obliquity_deg: float, orbital_phase):
    """Exact axial-tilt geometry; phase zero is northern midwinter.

    sin(declination) = sin(obliquity) * sin(solar longitude).
    The solar longitude here is 2*pi*phase - pi/2.

    sin(97) is sin(83) in exact arithmetic but not in the last bit of a
    float, so a turned-over tilt is folded first: a 97-degree planet's sun is
    then the very same numbers as an 83-degree one's, all the way down.
    """
    if np.ndim(obliquity_deg) == 0 and is_turned_over(obliquity_deg):
        obliquity_deg = effective_obliquity(obliquity_deg)
    return np.arcsin(np.clip(-np.sin(np.deg2rad(obliquity_deg))
                             * np.cos(2 * np.pi * np.asarray(orbital_phase)), -1, 1))


def annual_insolation_by_latitude(lat_rad: np.ndarray, state: OrbitalState,
                                  samples: int = 48) -> np.ndarray:
    phases = np.linspace(0.0, 1.0, samples, endpoint=False)
    weights = orbital_time_weights(state, phases)
    fields = []
    for phase in phases:
        decl = solar_declination(state.obliquity_deg, phase)
        fields.append(daily_mean_insolation(
            lat_rad, decl, float(stellar_flux_wm2(state, phase))))
    return np.tensordot(weights, np.stack(fields), axes=(0, 0))


def write_orbital_provenance(out_dir: str, climate, tides) -> Dict[str, object]:
    """Record the exact astronomical forcing and the model's honest limits."""
    from .manifest import atomic_write_json

    seasonal_samples = {}
    for name, season in getattr(climate, "seasons", {}).items():
        seasonal_samples[name] = {
            "declination_deg": float(season["declination_deg"]),
            "orbital_distance_au": float(season["orbital_distance_au"]),
            "stellar_flux_wm2": float(season["stellar_flux_wm2"]),
        }

    data = {
        "schema_version": 1,
        "illumination": {
            "mode": climate.cfg.illumination_mode,
            "substellar_lat_deg": climate.cfg.substellar_lat_deg,
            "substellar_lon_deg": climate.cfg.substellar_lon_deg,
            "model": "stationary projected-beam forcing with approximate climate response" if climate.cfg.illumination_mode == "fixed" else "rotating daily-mean forcing",
            "synchronous_rotation_gcm": False,
        },
        "orbital_state": dict(climate.orbital_state),
        "seasonal_samples": seasonal_samples,
        "climate_response": {
            "radiative_temperature_offset_c": float(
                climate.radiative_temperature_offset_c),
            "surface_pressure_bar": float(climate.cfg.surface_pressure_bar),
            "pressure_temperature_offset_c": float(
                climate.pressure_temperature_offset_c),
            "greenhouse_temperature_offset_c": float(
                climate.greenhouse_temperature_offset_c),
            "ocean_salinity_ppt": float(climate.cfg.ocean_salinity_ppt),
            "target_ice_fraction": (
                None if climate.cfg.target_ice_fraction < 0
                else float(climate.cfg.target_ice_fraction)),
            "ice_target_temperature_offset_c": float(
                climate.ice_target_temperature_offset_c),
            "realized_ice_fraction": float(climate.realized_ice_fraction),
        },
        "tides": dict(tides.stats),
        "model_scope": {
            "stellar_flux_uses_inverse_square_law": True,
            "eccentric_orbit_uses_kepler_residence_time": True,
            "deep_time_cycles_are_quasiperiodic_forcing": True,
            "n_body_orbital_integration": False,
            "tides_are_hourly_hydrodynamics": False,
            "notes": [
                "Milankovitch-style cycles alter forcing but do not integrate planetary perturbations.",
                "Tidal range combines equilibrium forcing with shelf and coastal-shape amplification.",
                "Tidal output is climatological and must not be read as a tide table.",
                "Atmospheric pressure and greenhouse warming use explicit compact response parameters, not radiative transfer.",
                "When an ice target is set, the reported global temperature offset is tuned to that target; ice is otherwise emergent.",
            ],
        },
    }
    from .exomoon import describe as describe_exomoon
    exomoon = describe_exomoon(climate.cfg)
    if exomoon is not None:
        # A moon of a giant: every host term, and the ones that are still
        # approximations said so (world/exomoon.py).
        data["exomoon"] = exomoon
        data["illumination"]["model"] = (
            "rotating daily-mean forcing on a host-locked moon: synodic day, "
            "near-side eclipses and host light")
        data["model_scope"]["host_locked_moon_is_approximation"] = True
        data["model_scope"]["notes"].extend(exomoon["approximations"])
    atomic_write_json(f"{out_dir}/orbital_forcing.json", data)
    return {
        "manifest": "orbital_forcing.json",
        "illumination": data["illumination"],
        "obliquity_deg": data["orbital_state"]["obliquity_deg"],
        "eccentricity": data["orbital_state"]["eccentricity"],
        "annual_mean_stellar_flux_wm2": data["orbital_state"][
            "annual_mean_stellar_flux_wm2"],
        "median_coastal_tidal_range_m": data["tides"][
            "median_coastal_range_m"],
    }
