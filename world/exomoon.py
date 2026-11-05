"""A world that is the moon of a giant planet (Exomoon mode).

Turned on with ``exomoon_enabled``, the world orbits a gas giant or a brown
dwarf, and that orbit -- not an authored number -- decides its day, its year
and its tilt:

* **Host-locked rotation.** A moon this close to a giant is spun down into
  synchronous rotation within a few million years, one face always toward
  the host (Heller & Barnes 2013, Astrobiology 13:18-46, sec. 2). Its solar
  day is then the *synodic* period: the orbit around the host, lengthened by
  the host's own motion around the star, 1/P_day = 1/P_orbit - 1/P_year.
  The host stands fixed in the near side's sky (over longitude 0 here) and
  never rises on the far side.
* **Nested planes.** A moon in a Cassini state keeps its equator in its
  orbit, so its axial tilt is its orbit's tilt to the host's orbit: the
  host's obliquity plus the moon's inclination to the host's equator (the
  moon's node is taken on the host's equinox line, so the two add). The
  same geometry makes the moon's equinoxes its eclipse seasons: the star is
  in the moon's orbital plane exactly when it crosses the moon's equator.
* **Eclipses.** Once per orbit, while the star lies within the host's
  angular reach of that plane, the moon passes through the host's shadow.
  It is in shadow for ``arccos(sqrt(1 - rho^2) / cos(beta)) / pi`` of the
  orbit, where rho = R_host / a and beta is the star's height above the
  orbital plane -- ``arcsin(rho) / pi`` when the star lies in it (Heller &
  Barnes 2013, eq. 5). The eclipse falls at the near side's noon, so the
  near side alone loses that sunlight.
* **The host's light.** The host reflects starlight (a Lambert sphere of
  Bond albedo 0.343, Jupiter's; Hanel et al. 1981) and glows with its own
  heat, both onto the near side only: orbit-mean fluxes
  ``F (2/3) A (R/a)^2 (4/pi^2)`` and ``sigma T^4 (R/a)^2`` at the point
  under the host (Heller & Barnes 2013, eqs. 2-4, in their orbit mean).
* **Tidal heating.** An eccentric orbit flexes the moon:
  ``E = (21/2) (k2/Q) G M^2 R^5 n e^2 / a^6`` (Segatz et al. 1988; Heller &
  Barnes 2013, eq. 6). With Io's k2/Q of 0.015 the formula returns Io's
  measured 1e14 W (Lainey et al. 2009); an Earth-like rocky moon takes
  k2/Q = 0.3/100. The heat enters the climate's energy balance evenly, and
  never more than Io's 2.5 W/m^2 (Veeder et al. 1994): past ~2 W/m^2 a
  moon is a "tidal Venus" (Barnes et al. 2013), which the report says.
* **Tides.** The host raises a static bulge -- a fixed shape, not a tide. A
  periodic tide comes only from the eccentricity: the bulge breathes with
  the distance (3e) and rocks east-west with the libration (2e radians),
  each up to ``3 e H`` in height, a range of ``6 e H``, once per orbit. The
  star's tide turns twice a synodic day. A moon of a moon is rarely stable
  (Kollmeier & Raymond 2019, MNRAS 483:L80), so the world's own moon is set
  to none.

Plausibility is a screen, not an integration: the orbit must lie outside
the fluid Roche limit ``2.44 R_moon (M_host / M_moon)^(1/3)`` and inside
0.4895 of the host's Hill radius, the prograde stability limit of Domingos,
Winter & Yokoyama (2006, MNRAS 373:1227).

Everything here is gated on ``exomoon_enabled``: a world that is not a moon
never reaches this module. The evidence packet is
docs/scientific-evidence/exomoon-2026-10-24/.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Dict, List

import numpy as np

from .config import CONFIG, LIMITS
from .orbit import (AU_KM, EARTH_GRAVITY_MS2, EARTH_RADIUS_KM,
                    SOLAR_MASS_EARTH, effective_obliquity,
                    precessed_periapsis_phase_deg)

GRAVITATIONAL_CONSTANT = 6.67430e-11
EARTH_MASS_KG = 5.9722e24
JUPITER_MASS_EARTH = 317.828
JUPITER_RADIUS_KM = 71_492.0
EARTH_YEAR_DAYS = 365.2568983
STEFAN_BOLTZMANN = 5.670374419e-8
#: Jupiter's Bond albedo (Hanel et al. 1981, J. Geophys. Res. 86:8705).
HOST_BOND_ALBEDO = 0.343
#: An Earth-like rocky moon's tidal response (Heller & Barnes 2013, sec. 3).
MOON_K2_OVER_Q = 0.3 / 100.0
#: Turns internal heat into the stellar flux that would warm the surface as
#: much: absorbed sunlight is S (1 - A) / 4, with an Earth-like A.
MOON_BOND_ALBEDO = 0.3
#: Prograde stability limit as a share of the Hill radius, circular orbits
#: (Domingos, Winter & Yokoyama 2006).
STABLE_HILL_SHARE = 0.4895
#: Fluid Roche limit coefficient.
ROCHE_FLUID = 2.44
#: Deuterium burning: heavier hosts are brown dwarfs.
BROWN_DWARF_MASS_JUPITER = 13.0
#: Lighter hosts are ice giants (Neptune 0.054, Saturn 0.30 Jupiter masses).
ICE_GIANT_MASS_JUPITER = 0.15
#: Earth's mean heat flow (Pollack, Hurter & Johnson 1993) and Io's
#: (Veeder et al. 1994), W/m^2.
EARTH_HEAT_FLOW_WM2 = 0.087
IO_HEAT_FLOW_WM2 = 2.5
#: Above this a moon's tidal heat drives a runaway greenhouse (Barnes et
#: al. 2013, Astrobiology 13:225; Heller & Barnes 2013).
TIDAL_VENUS_WM2 = 2.0
#: The longitude under the host. The near side is centred on the map.
SUB_HOST_LON_DEG = 0.0
#: The settings that describe the host and the moon's orbit around it.
HOST_SETTINGS = frozenset((
    "host_mass_jupiter", "host_radius_jupiter", "host_internal_temperature_k",
    "host_obliquity_deg", "exomoon_distance_km", "exomoon_inclination_deg",
    "exomoon_eccentricity"))

APPROXIMATIONS = (
    "Host-locked rotation is assumed: one face always toward the host. The "
    "face's own libration is not modelled; it only sets the tide.",
    "The moon's equator lies in its orbit (a Cassini state), and its orbital "
    "node is taken on the host's equinox line, so the host's obliquity and the "
    "moon's inclination add into one tilt.",
    "Eclipses use the host's shadow as a cylinder: no penumbra, no light bent "
    "through the host's atmosphere, no star of finite size.",
    "The host's reflected light and glow are orbit means from a Lambert sphere "
    "of Bond albedo 0.343; their cycle through the host's phases is not resolved.",
    "Tidal heating uses one k2/Q of 0.003 (Earth-like rock) and warms the whole "
    "moon evenly through the climate's energy balance, at most Io's 2.5 W/m²; "
    "it raises no volcanoes.",
    "Host tides are equilibrium heights from the eccentricity's breathing and "
    "rocking; the host's static bulge is a fixed shape, not a tide.",
    "Orbital stability is a Hill-sphere and Roche-limit screen, not an N-body "
    "integration; the resonances that would keep the eccentricity are not "
    "modelled.",
    "The Weather year, the ground's day and night and Deep Time use the "
    "synodic day but not the host's eclipses or light.",
)

REFERENCES = (
    "Heller & Barnes 2013, Astrobiology 13:18-46: exomoon habitability "
    "constrained by illumination and tidal heating.",
    "Domingos, Winter & Yokoyama 2006, MNRAS 373:1227: stable satellites "
    "within 0.4895 Hill radii (prograde).",
    "Segatz et al. 1988, Icarus 75:187; Lainey et al. 2009, Nature 459:957: "
    "tidal dissipation and Io's 1e14 W.",
    "Hanel et al. 1981, J. Geophys. Res. 86:8705: Jupiter's albedo and "
    "internal heat.",
    "Kollmeier & Raymond 2019, MNRAS 483:L80: moons of moons are rarely stable.",
)


def _value(source: Mapping[str, Any] | object, name: str) -> Any:
    if isinstance(source, Mapping):
        return source.get(name, getattr(CONFIG, name))
    return getattr(source, name, getattr(CONFIG, name))


def _number(source: Mapping[str, Any] | object, name: str) -> float:
    """A setting as a finite number inside its bounds."""
    try:
        value = float(_value(source, name))
    except (TypeError, ValueError):
        value = float(getattr(CONFIG, name))
    if not math.isfinite(value):
        value = float(getattr(CONFIG, name))
    low, high = LIMITS.get(name, (None, None))
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    return value


class _Settings:
    """A world's settings as bounded numbers, from a config or a mapping."""

    def __init__(self, source: Mapping[str, Any] | object):
        self._source = source

    def __getattr__(self, name: str) -> float:
        return _number(self._source, name)


def enabled(cfg: Mapping[str, Any] | object) -> bool:
    """True when the world is the moon of a giant planet."""
    value = (cfg.get("exomoon_enabled", False) if isinstance(cfg, Mapping)
             else getattr(cfg, "exomoon_enabled", False))
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


# ---------------------------------------------------------------------------
# The physical terms
# ---------------------------------------------------------------------------

def moon_mass_earth(radius_km: float, gravity_ms2: float) -> float:
    """The world's mass in Earth masses, from its size and surface gravity."""
    return max(float(gravity_ms2) / EARTH_GRAVITY_MS2
               * (float(radius_km) / EARTH_RADIUS_KM) ** 2, 1e-9)


def orbital_period_days(host_mass_earth: float, moon_mass_earth: float,
                        distance_km: float) -> float:
    """Kepler's third law: the moon's orbit around its host, in Earth days."""
    mu = GRAVITATIONAL_CONSTANT * EARTH_MASS_KG * (
        float(host_mass_earth) + float(moon_mass_earth))
    a = float(distance_km) * 1000.0
    return 2.0 * math.pi * math.sqrt(a ** 3 / mu) / 86400.0


def host_year_days(star_mass_solar: float, distance_au: float) -> float:
    """The host's year around its star, in Earth days."""
    return EARTH_YEAR_DAYS * math.sqrt(float(distance_au) ** 3
                                       / max(float(star_mass_solar), 1e-9))


def synodic_day_hours(orbit_days: float, year_days: float,
                      retrograde: bool = False) -> float:
    """The solar day of a host-locked moon, in hours.

    The moon turns once per orbit relative to the stars; the star moves on
    meanwhile, as the host carries it round, so the sun returns a little
    later -- the synodic month of the Galilean moons. A moon orbiting
    against its host's orbit meets the sun sooner instead.
    """
    rate = 1.0 / float(orbit_days) + (1.0 if retrograde else -1.0) / float(year_days)
    if abs(rate) < 1e-12:
        return math.inf
    return 24.0 / abs(rate)


def effective_inclination_deg(host_obliquity_deg: float,
                              inclination_deg: float) -> float:
    """The moon's orbit's tilt to the host's orbit: the two planes added."""
    return min(180.0, max(0.0, float(host_obliquity_deg) + float(inclination_deg)))


def hill_radius_km(distance_au: float, eccentricity: float,
                   host_mass_earth: float, star_mass_solar: float) -> float:
    """The host's Hill radius at periapsis."""
    return (float(distance_au) * AU_KM * (1.0 - float(eccentricity))
            * (float(host_mass_earth)
               / (3.0 * float(star_mass_solar) * SOLAR_MASS_EARTH)) ** (1.0 / 3.0))


def roche_limit_km(moon_radius_km: float, host_mass_earth: float,
                   moon_mass_earth: float) -> float:
    """The fluid Roche limit: closer in, the host's tide tears the moon apart."""
    return (ROCHE_FLUID * float(moon_radius_km)
            * (float(host_mass_earth) / float(moon_mass_earth)) ** (1.0 / 3.0))


def eclipse_fraction(shadow_ratio, star_elevation_rad):
    """Share of one orbit the moon spends in its host's shadow.

    ``shadow_ratio`` is R_host / a. The star stands ``star_elevation_rad``
    above the moon's orbital plane. A moon at orbital angle phi from the
    shadow's axis lies ``a sqrt(1 - cos^2 phi cos^2 beta)`` from it, so it is
    in shadow for ``|phi| < arccos(sqrt(1 - rho^2) / cos beta)``, and not at
    all once ``|sin beta|`` reaches rho.
    """
    rho = np.clip(np.asarray(shadow_ratio, dtype=float), 0.0, 1.0)
    cos_beta = np.maximum(np.abs(np.cos(np.asarray(star_elevation_rad, dtype=float))),
                          1e-12)
    ratio = np.sqrt(1.0 - rho * rho) / cos_beta
    return np.where(ratio < 1.0, np.arccos(np.minimum(ratio, 1.0)) / math.pi, 0.0)


def _declinations(tilt_deg: float, samples: int) -> np.ndarray:
    """The star's height above the moon's equator through one year, sampled
    evenly in solar longitude."""
    longitude = (np.arange(samples) + 0.5) * 2.0 * math.pi / samples
    tilt = math.radians(effective_obliquity(tilt_deg))
    return np.arcsin(np.clip(math.sin(tilt) * np.sin(longitude), -1.0, 1.0))


def annual_eclipse_fraction(shadow_ratio: float, tilt_deg: float,
                            samples: int = 720) -> float:
    """The year's mean share of time in eclipse. The moon's equator is its
    orbital plane, so the star's height above that plane is its declination."""
    return float(np.mean(eclipse_fraction(shadow_ratio,
                                          _declinations(tilt_deg, samples))))


def eclipse_seasons(shadow_ratio: float, tilt_deg: float,
                    year_local_days: float, eccentricity: float = 0.0,
                    periapsis_deg: float = 0.0) -> Dict[str, Any]:
    """When in the year eclipses happen.

    The star sits in the moon's orbital plane at the moon's equinoxes, so
    the eclipse seasons are centred on them, each lasting while the star's
    declination stays within arcsin(rho) of the equator. A tilt smaller
    than that has an eclipse every orbit all year round.
    """
    from .calendar import day_for_solar_longitude
    rho = float(np.clip(shadow_ratio, 0.0, 1.0))
    sin_tilt = abs(math.sin(math.radians(effective_obliquity(tilt_deg))))
    if sin_tilt <= rho:
        return {"every_orbit": True, "seasons": [], "season_length_local_days": None}
    half = math.degrees(math.asin(rho / sin_tilt))
    seasons = []
    for name, centre in (("spring_equinox", 0.0), ("autumn_equinox", 180.0)):
        start = day_for_solar_longitude((centre - half) % 360.0, year_local_days,
                                        eccentricity, periapsis_deg)
        end = day_for_solar_longitude(centre + half, year_local_days,
                                      eccentricity, periapsis_deg)
        seasons.append({"around": name, "start_day": round(start, 2),
                        "end_day": round(end, 2)})
    return {"every_orbit": False, "seasons": seasons,
            "season_length_local_days": round(
                year_local_days * 2.0 * half / 360.0, 2)}


def host_light_wm2(stellar_flux_wm2: float, shadow_ratio: float,
                   internal_temperature_k: float,
                   bond_albedo: float = HOST_BOND_ALBEDO) -> Dict[str, float]:
    """The host's light on the ground directly under it, orbit-mean, W/m^2.

    Reflected: a Lambert sphere's geometric albedo is 2/3 of its Bond
    albedo, and its phase function averages to 4/pi^2 as the moon goes
    round. Thermal: the host radiates its absorbed starlight and its own
    internal heat, ``T^4 = F (1 - A) / (4 sigma) + T_int^4``, diluted by
    (R/a)^2 at the moon.
    """
    rho2 = float(shadow_ratio) ** 2
    flux = float(stellar_flux_wm2)
    reflected = flux * (2.0 / 3.0) * bond_albedo * rho2 * 4.0 / math.pi ** 2
    emitted = (flux * (1.0 - bond_albedo) / 4.0
               + STEFAN_BOLTZMANN * float(internal_temperature_k) ** 4)
    thermal = emitted * rho2
    return {"reflected_wm2": reflected, "thermal_wm2": thermal,
            "total_wm2": reflected + thermal,
            "host_temperature_k": (emitted / STEFAN_BOLTZMANN) ** 0.25}


def tidal_heating_wm2(host_mass_earth: float, moon_radius_km: float,
                      distance_km: float, eccentricity: float,
                      orbit_days: float, k2_over_q: float = MOON_K2_OVER_Q
                      ) -> float:
    """Tidal heat flow through the moon's surface, W/m^2 (Segatz et al. 1988)."""
    mass = float(host_mass_earth) * EARTH_MASS_KG
    radius = float(moon_radius_km) * 1000.0
    a = float(distance_km) * 1000.0
    n = 2.0 * math.pi / (float(orbit_days) * 86400.0)
    power = (10.5 * k2_over_q * GRAVITATIONAL_CONSTANT * mass ** 2
             * radius ** 5 * n * float(eccentricity) ** 2 / a ** 6)
    return power / (4.0 * math.pi * radius ** 2)


def host_tide_height_m(host_mass_earth: float, moon_mass_earth: float,
                       moon_radius_km: float, distance_km: float) -> float:
    """The host's equilibrium tide height scale H = R (M/m) (R/a)^3, as the
    tide model writes the moon's and the star's."""
    radius = float(moon_radius_km)
    return (radius * 1000.0 * float(host_mass_earth) / float(moon_mass_earth)
            * (radius / float(distance_km)) ** 3)


def host_kind(mass_jupiter: float) -> str:
    if mass_jupiter >= BROWN_DWARF_MASS_JUPITER:
        return "brown dwarf"
    if mass_jupiter < ICE_GIANT_MASS_JUPITER:
        return "ice giant"
    return "gas giant"


# ---------------------------------------------------------------------------
# The world's settings
# ---------------------------------------------------------------------------

class _Orbit:
    """Every term above, worked out once for one world's settings."""

    def __init__(self, source: Mapping[str, Any] | object):
        cfg = _Settings(source)
        self.radius_km = cfg.radius_km
        self.moon_mass = moon_mass_earth(self.radius_km, cfg.gravity)
        self.host_mass_jupiter = cfg.host_mass_jupiter
        self.host_mass = self.host_mass_jupiter * JUPITER_MASS_EARTH
        self.host_radius_km = cfg.host_radius_jupiter * JUPITER_RADIUS_KM
        self.distance_km = cfg.exomoon_distance_km
        self.eccentricity = cfg.exomoon_eccentricity
        self.host_temperature_k = cfg.host_internal_temperature_k
        self.star_mass = cfg.star_mass_solar
        self.distance_au = cfg.orbital_distance_au
        self.host_eccentricity = cfg.orbital_eccentricity
        self.periapsis_deg = precessed_periapsis_phase_deg(cfg)
        self.tilt_deg = effective_inclination_deg(cfg.host_obliquity_deg,
                                                  cfg.exomoon_inclination_deg)
        self.retrograde = self.tilt_deg > 90.0
        self.orbit_days = orbital_period_days(self.host_mass, self.moon_mass,
                                              self.distance_km)
        self.year_days = host_year_days(self.star_mass, self.distance_au)
        self.day_hours = synodic_day_hours(self.orbit_days, self.year_days,
                                           self.retrograde)
        self.shadow_ratio = min(self.host_radius_km / self.distance_km, 1.0)
        self.stellar_flux = (
            cfg.solar_constant * cfg.star_luminosity_solar
            / (self.distance_au ** 2
               * math.sqrt(max(1.0 - self.host_eccentricity ** 2, 1e-9))))

    def derived(self) -> Dict[str, Any]:
        day_low, day_high = LIMITS["day_length_hours"]
        year_low, year_high = LIMITS["year_length_days"]
        day = min(max(self.day_hours, day_low), day_high)
        return {
            "day_length_hours": round(day, 6),
            "year_length_days": round(min(max(self.year_days * 24.0 / day, year_low),
                                          year_high), 6),
            "axial_tilt_deg": round(self.tilt_deg, 6),
            # The tilt carries the direction: past 90 degrees the moon
            # orbits, and so spins, against its host's orbit.
            "rotation_direction": "prograde",
            # The star rises and sets once a synodic day.
            "illumination_mode": "rotating",
            # No moon of its own (Kollmeier & Raymond 2019).
            "moon_mass_lunar": 0.0,
        }

    def plausibility(self) -> Dict[str, Any]:
        hill = hill_radius_km(self.distance_au, self.host_eccentricity,
                              self.host_mass, self.star_mass)
        stable = STABLE_HILL_SHARE * hill
        roche = roche_limit_km(self.radius_km, self.host_mass, self.moon_mass)
        touching = self.distance_km <= self.host_radius_km + self.radius_km
        inside_roche = self.distance_km <= roche
        outside_hill = self.distance_km >= stable
        if touching:
            status, note = "inside_host", (
                "The orbit lies inside the host itself. Move the moon further out.")
        elif inside_roche:
            status, note = "torn_apart", (
                f"Inside the Roche limit ({roche:,.0f} km) the host's tide would "
                "tear the moon apart. Move it further out.")
        elif outside_hill:
            status, note = "unbound", (
                f"Beyond {stable:,.0f} km (0.49 of the host's Hill radius) the star "
                "would pull the moon away. Move it closer, or the host further "
                "from its star.")
        else:
            status, note = "plausible", (
                f"Outside the Roche limit ({roche:,.0f} km) and inside the stable "
                f"part of the host's Hill sphere ({stable:,.0f} km).")
        return {"status": status, "plausible": status == "plausible", "note": note,
                "hill_radius_km": round(hill), "stable_limit_km": round(stable),
                "roche_limit_km": round(roche)}


def derived_fields(source: Mapping[str, Any] | object) -> Dict[str, Any]:
    """The settings a host decides for its moon, or {} for a world that is
    not a moon. Never depends on the settings it returns, so applying it
    twice changes nothing."""
    if not enabled(source):
        return {}
    return _Orbit(source).derived()


def resolve(cfg):
    """A config with its host's day, year and tilt in place; ``cfg`` itself,
    untouched, for a world that is not a moon."""
    derived = derived_fields(cfg)
    if not derived:
        return cfg
    return replace(cfg, **derived)


# ---------------------------------------------------------------------------
# What the climate reads
# ---------------------------------------------------------------------------

class HostLight:
    """The near side's eclipses and the host's light, cell by cell."""

    def __init__(self, cfg, lat_rad, lon_rad):
        orbit = _Orbit(cfg)
        self.shadow_ratio = orbit.shadow_ratio
        self.tilt_deg = orbit.tilt_deg
        light = host_light_wm2(orbit.stellar_flux, orbit.shadow_ratio,
                               orbit.host_temperature_k)
        self.host_wm2 = light["total_wm2"]
        heat = tidal_heating_wm2(orbit.host_mass, orbit.radius_km, orbit.distance_km,
                                 orbit.eccentricity, orbit.orbit_days)
        self.tidal_heating_wm2 = heat
        self.climate_tidal_heating_wm2 = min(heat, IO_HEAT_FLOW_WM2)
        lon_host = math.radians(SUB_HOST_LON_DEG)
        self.sin_lat = np.sin(lat_rad)
        self.cos_lat = np.cos(lat_rad)
        self.cos_lon = np.cos(np.asarray(lon_rad) - lon_host)
        # The host stands at the zenith over (0, 0): its light falls on the
        # near hemisphere by the cosine of its height there.
        self.facing = np.maximum(self.cos_lat * self.cos_lon, 0.0)

    def apply(self, daily_mean, declination, stellar_flux):
        """Daily-mean flux with the eclipse taken out and the host's light in.

        The eclipse comes at the near side's noon, when the star stands over
        the point under the host: a cell loses the share ``f`` of a day at
        the flux it would have had then.
        """
        share = float(eclipse_fraction(self.shadow_ratio, declination))
        cos_zenith = (self.sin_lat * math.sin(declination)
                      + self.cos_lat * math.cos(declination) * self.cos_lon)
        lost = share * float(stellar_flux) * np.maximum(cos_zenith, 0.0)
        return np.maximum(daily_mean - lost, 0.0) + self.host_wm2 * self.facing

    def mean_flux(self, stellar_mean_wm2):
        """The stellar flux that would heat the moon as much as it is heated:
        the star less the year's eclipses, the host's light, and the tidal
        heat as the sunlight that would match it."""
        eclipsed = annual_eclipse_fraction(self.shadow_ratio, self.tilt_deg)
        return (float(stellar_mean_wm2) * (1.0 - eclipsed) + self.host_wm2
                + 4.0 * self.climate_tidal_heating_wm2 / (1.0 - MOON_BOND_ALBEDO))


def annual_insolation(lat_rad, lon_rad, cfg, state, samples: int = 48):
    """The year's mean flux at each cell of a moon, W/m^2, as the climate
    reads it."""
    from .orbit import (daily_mean_insolation, orbital_time_weights,
                        solar_declination, stellar_flux_wm2)
    host = HostLight(cfg, lat_rad, lon_rad)
    phases = np.linspace(0.0, 1.0, samples, endpoint=False)
    weights = orbital_time_weights(state, phases)
    total = 0.0
    for weight, phase in zip(weights, phases):
        decl = float(solar_declination(state.obliquity_deg, phase))
        flux = float(stellar_flux_wm2(state, phase))
        total = total + weight * host.apply(
            daily_mean_insolation(lat_rad, decl, flux), decl, flux)
    return total


# ---------------------------------------------------------------------------
# What the author reads
# ---------------------------------------------------------------------------

def describe(source: Mapping[str, Any] | object) -> Dict[str, Any]:
    """Every term, with its numbers, its plausibility and its limits; None
    for a world that is not a moon."""
    if not enabled(source):
        return None
    from .orbit import fixed_orbital_state
    orbit = _Orbit(source)
    derived = orbit.derived()
    year_local = derived["year_length_days"]
    eclipse_equinox = float(eclipse_fraction(orbit.shadow_ratio, 0.0))
    eclipse_mean = annual_eclipse_fraction(orbit.shadow_ratio, orbit.tilt_deg)
    seasons = eclipse_seasons(orbit.shadow_ratio, orbit.tilt_deg, year_local,
                              orbit.host_eccentricity, orbit.periapsis_deg)
    light = host_light_wm2(orbit.stellar_flux, orbit.shadow_ratio,
                           orbit.host_temperature_k)
    heat = tidal_heating_wm2(orbit.host_mass, orbit.radius_km, orbit.distance_km,
                             orbit.eccentricity, orbit.orbit_days)
    height = host_tide_height_m(orbit.host_mass, orbit.moon_mass, orbit.radius_km,
                                orbit.distance_km)
    if heat >= TIDAL_VENUS_WM2:
        heat_class, heat_note = "tidal_venus", (
            "Io-like: heat this strong would drive a runaway greenhouse. The "
            "climate takes at most Io's 2.5 W/m².")
    elif heat >= EARTH_HEAT_FLOW_WM2:
        heat_class, heat_note = "strong", (
            "More than Earth's own heat flow: a geologically lively moon.")
    elif heat > 0.0:
        heat_class, heat_note = "mild", "Less than Earth's own heat flow."
    else:
        heat_class, heat_note = "none", (
            "A circular orbit flexes nothing: no tidal heating.")

    # The equator's year, directly under the host and on the far side.
    cfg = replace(CONFIG, **{key: _value(source, key) for key in (
        "radius_km", "gravity", "host_mass_jupiter", "host_radius_jupiter",
        "exomoon_distance_km", "exomoon_eccentricity", "host_internal_temperature_k",
        "star_mass_solar", "orbital_distance_au", "orbital_eccentricity",
        "host_obliquity_deg", "exomoon_inclination_deg", "solar_constant",
        "star_luminosity_solar", "periapsis_phase_deg",
        "precession_period_years", "precession_year")}, **derived)
    state = fixed_orbital_state(cfg)
    lat = np.zeros(2)
    lon = np.radians([SUB_HOST_LON_DEG, SUB_HOST_LON_DEG + 180.0])
    near, far = annual_insolation(lat, lon, cfg, state, samples=96)

    return {
        "enabled": True,
        "host": {
            "kind": host_kind(orbit.host_mass_jupiter),
            "mass_jupiter": round(orbit.host_mass_jupiter, 4),
            "mass_earth": round(orbit.host_mass, 2),
            "radius_km": round(orbit.host_radius_km),
            "internal_temperature_k": round(orbit.host_temperature_k, 1),
            "sub_host_longitude_deg": SUB_HOST_LON_DEG,
        },
        "orbit": {
            "distance_km": round(orbit.distance_km),
            "distance_host_radii": round(orbit.distance_km / orbit.host_radius_km, 2),
            "period_earth_days": round(orbit.orbit_days, 4),
            "host_year_earth_days": round(orbit.year_days, 3),
            "synodic_day_hours": round(orbit.day_hours, 4),
            "inclination_to_host_orbit_deg": round(orbit.tilt_deg, 3),
            "retrograde": orbit.retrograde,
            "eccentricity": orbit.eccentricity,
        },
        "derived": derived,
        "plausibility": orbit.plausibility(),
        "eclipses": {
            "shadow_ratio": round(orbit.shadow_ratio, 6),
            "fraction_of_orbit_at_equinox": round(eclipse_equinox, 6),
            "longest_hours": round(eclipse_equinox * derived["day_length_hours"], 3),
            "annual_mean_fraction": round(eclipse_mean, 6),
            **seasons,
        },
        "insolation": {
            "near_side_equator_wm2": round(float(near), 3),
            "far_side_equator_wm2": round(float(far), 3),
            "near_side_change": round(float(near / max(far, 1e-9) - 1.0), 5),
        },
        "host_light": {key: round(value, 4) for key, value in light.items()},
        "tidal_heating": {
            "flux_wm2": round(heat, 6),
            "climate_flux_wm2": round(min(heat, IO_HEAT_FLOW_WM2), 6),
            "earth_ratio": round(heat / EARTH_HEAT_FLOW_WM2, 4),
            "io_ratio": round(heat / IO_HEAT_FLOW_WM2, 5),
            "class": heat_class,
            "note": heat_note,
        },
        "tides": {
            "static_bulge_m": round(2.0 * height, 2),
            "periodic_range_m": round(6.0 * orbit.eccentricity * height, 4),
            "period_hours": round(orbit.orbit_days * 24.0, 3),
        },
        "approximations": list(APPROXIMATIONS),
        "references": list(REFERENCES),
    }


def tide_terms(cfg) -> Dict[str, float]:
    """The host's share of the tide model: its static bulge and the
    eccentricity tide's range (``6 e H``) and period, for a moon."""
    orbit = _Orbit(cfg)
    height = host_tide_height_m(orbit.host_mass, orbit.moon_mass, orbit.radius_km,
                                orbit.distance_km)
    return {"static_range_m": 2.0 * height,
            "periodic_range_m": 6.0 * orbit.eccentricity * height,
            "period_hours": orbit.orbit_days * 24.0}


def sky_host(cfg) -> Dict[str, Any]:
    """The host as the sky explorer draws it: a body fixed over the near
    side's (0, 0), with its size, albedo and the orbit's numbers."""
    orbit = _Orbit(cfg)
    return {"name": "Giant host", "radius_km": orbit.host_radius_km,
            "distance_km": orbit.distance_km, "albedo": HOST_BOND_ALBEDO,
            "shadow_ratio": orbit.shadow_ratio, "tilt_deg": orbit.tilt_deg,
            "plausibility": orbit.plausibility()}


def notes_for(describe_result: Mapping[str, Any]) -> List[str]:
    """Plain sentences for the Sky & planet note and the dossier."""
    if not describe_result:
        return []
    eclipses = describe_result["eclipses"]
    if eclipses["every_orbit"]:
        when = "every orbit, all year"
    else:
        when = (f"every orbit for {eclipses['season_length_local_days']:g} days "
                "around each equinox")
    return [
        f"The {describe_result['host']['kind']} hangs fixed over the near side "
        "and never rises on the far side.",
        f"It eclipses the sun {when}, for up to "
        f"{eclipses['longest_hours']:g} hours at the near side's noon.",
    ]
