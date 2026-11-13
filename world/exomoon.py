"""A world that is the moon of a giant planet (Exomoon mode).

Turned on with ``exomoon_enabled``, the world orbits a gas giant or a brown
dwarf, and that orbit -- not an authored number -- decides its day, its year
and its tilt:

* **Host-locked rotation.** A moon this close to a giant is spun down into
  synchronous rotation within a few million years, one face always toward
  the host (Heller & Barnes 2013, Astrobiology 13:18-46, sec. 2). Its solar
  day is then the *synodic* period: the orbit around the host, lengthened by
  the host's own motion around the star, 1/P_day = 1/P_orbit - 1/P_year.
  The host stands fixed in the near side's sky, over the equator at the
  longitude the author chooses (``exomoon_sub_host_lon_deg``, 0 by
  default), and never rises on the far side. It hangs over the equator
  because a locked moon's equator lies in its orbit, which the host is in.
* **Nested planes.** A moon in a Cassini state keeps its equator in its
  orbit, so its axial tilt is its orbit's tilt to the host's orbit: the
  host's obliquity combined with the moon's inclination to the host's
  equator. The host's flattening (its J2) and the star's pull turn the
  moon's orbital node round the host's equator once every
  ``node_period``, years to centuries for a close moon, so the tilt wobbles
  between the difference and the sum of the two: the sum in year 0 of the
  precession cycle, as the climate's own ``precession_year`` counts it.
  The same geometry makes the moon's equinoxes its eclipse seasons: the
  star is in the moon's orbital plane exactly when it crosses the moon's
  equator.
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
* **Tidal volcanism.** Tidal heat is what melted Io (Peale, Cassen &
  Reynolds 1979, Science 203:892), so it raises plumes: the generator's
  nine hotspots stand for an Earth-like interior's 0.087 W/m^2, and the
  tide adds plumes in proportion to the heat it delivers over the moon's
  surface (``tidal_plume_count``). They rise where the eccentricity tide
  flexes the ground most, the orbit-mean square of its potential: low
  latitudes, strongest some 32 degrees either side of the meridians under
  and opposite the host (``tidal_flexing``).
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
                    SOLAR_MASS_EARTH, climate_irradiance_wm2, effective_obliquity,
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
#: The longitude under the host when the author has not moved it.
SUB_HOST_LON_DEG = 0.0
#: The host's flattening, J2: Jupiter's (Iess et al. 2018, Nature 555:220).
#: Saturn's is 0.0163, so one figure serves every giant here.
HOST_J2 = 0.0146965
#: The plumes the generator gives an Earth-like world (config n_hotspots) for
#: Earth's own interior heat, and the most the host's tide may add to them.
EARTH_LIKE_PLUMES = 9
#: The host's own tidal response, which sets how fast the tide it raises
#: moves the moon's orbit: Jupiter's, measured from Io's drift (Lainey et
#: al. 2009, Nature 459:957: k2/Q = 1.1e-5). One figure serves every host.
HOST_K2_OVER_Q = 1.1e-5
#: The host's own day, which decides whether the moon is pulled ahead or
#: held back: Jupiter's 9.925 hours. A moon outside the orbit that keeps
#: pace with it is pushed outward, as the Moon is; inside it, or orbiting
#: against the host's turn, it is drawn in, as Phobos and Triton are.
HOST_DAY_HOURS = 9.925
SECONDS_PER_MYR = 3.15576e13
TIDAL_PLUME_CAP = 30
#: Sunlight's luminous efficacy, lumens per watt (127,000 lux from 1,361
#: W/m^2): the host's reflected light is taken to have the star's colour.
LUX_PER_WM2 = 93.0
#: Clear-sky light with the sun on the horizon, lux, and how it fades as the
#: sun sinks: tenfold every 2.5 degrees, which gives the usual 2-3 lux at the
#: end of civil twilight (-6) and 0.008 at the end of nautical (-12).
HORIZON_LUX = 500.0
TWILIGHT_DECADE_DEG = 2.5
#: The settings that describe the host and the moon's orbit around it.
HOST_SETTINGS = frozenset((
    "host_mass_jupiter", "host_radius_jupiter", "host_internal_temperature_k",
    "host_obliquity_deg", "exomoon_distance_km", "exomoon_inclination_deg",
    "exomoon_eccentricity", "exomoon_sub_host_lon_deg"))

APPROXIMATIONS = (
    "Host-locked rotation is assumed: one face always toward the host, which "
    "hangs over the equator. The face's own libration is not modelled; it only "
    "sets the tide.",
    "The moon's equator lies in its orbit (a Cassini state). Its node turns round "
    "the host's equator under the host's flattening (Jupiter's J2) and the star's "
    "pull, the two rates added; the host's equator stands in for the Laplace "
    "plane, which is right well inside the Laplace radius. The equinox's small "
    "swing against the closest approach is not applied.",
    "Eclipses use the host's shadow as a cylinder: no penumbra, no light bent "
    "through the host's atmosphere, no star of finite size.",
    "The climate takes the host's reflected light and glow as orbit means from a "
    "Lambert sphere of Bond albedo 0.343; Day and night and the Satellite look's "
    "night side draw its phase and its eclipses hour by hour, as the twilight "
    "that would light the ground as much.",
    "Tidal heating uses one k2/Q of 0.003 (Earth-like rock) and warms the whole "
    "moon evenly through the climate's energy balance, at most Io's 2.5 W/m². Its "
    "volcanoes are extra hotspot plumes, drawn as the generator's own chains and "
    "placed by a uniform moon's flexing; Io's lie 30-60° east of where models "
    "put the heat, a shift not modelled.",
    "Host tides are equilibrium heights from the eccentricity's breathing and "
    "rocking; the host's static bulge is a fixed shape, not a tide.",
    "Orbital stability is a Hill-sphere and Roche-limit screen, not an N-body "
    "integration; the resonances that would keep the eccentricity are not "
    "modelled.",
    "The Weather year marks the eclipse seasons on its dates; its frames are "
    "seasonal means.",
    "Deep Time moves the moon's orbit as the tide it raises on the host would "
    "(Jupiter's k2/Q of 1.1e-5 and 9.9-hour day for every host), closer in "
    "the past for a moon pushed outward, and scales the tide's heat (as "
    "a^-7.5), the host's light (a^-2), the eclipses (a^-1) and the host-locked "
    "day (a^1.5) with it; the orbit stops at the Roche limit and at the edge "
    "of the stable Hill sphere. The tide's plumes rise and die out with its "
    "heat, and the tilt's swing turns at the pace the host's bulge (a^-3.5) "
    "and the star (a^1.5) give each distance, between the same bounds. The "
    "eccentricity is held (as a resonance would hold it), and the tide does "
    "not move the plates.",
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
    "Peale, Cassen & Reynolds 1979, Science 203:892: tidal heat melts Io and "
    "drives its volcanism.",
    "Iess et al. 2018, Nature 555:220: Jupiter's J2; Murray & Dermott 1999, "
    "Solar System Dynamics: a node's secular precession under an oblate planet "
    "and a distant perturber.",
    "Tremaine, Touma & Namouni 2009, AJ 137:3706: the Laplace surface and radius.",
    "Hamilton et al. 2013, EPSL 361:272: where Io's volcanoes lie.",
    "Murray & Dermott 1999, Solar System Dynamics, sec. 4.9: a moon's orbit "
    "migrating under the tide it raises on its planet.",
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


def node_tilt_deg(host_obliquity_deg: float, inclination_deg: float,
                  node_deg: float) -> float:
    """The moon's orbit's tilt to the host's orbit, its node ``node_deg``
    round the host's equator from where the two tilts add.

    The moon's orbit pole sits ``inclination`` from the host's pole, which
    sits ``obliquity`` from the host's orbit pole; the spherical triangle
    between them gives ``cos t = cos e cos i - sin e sin i cos node``: the
    sum at node 0, the difference half a turn on.
    """
    if float(node_deg) % 360.0 == 0.0:
        return effective_inclination_deg(host_obliquity_deg, inclination_deg)
    obliquity = math.radians(float(host_obliquity_deg))
    inclination = math.radians(float(inclination_deg))
    cosine = (math.cos(obliquity) * math.cos(inclination)
              - math.sin(obliquity) * math.sin(inclination)
              * math.cos(math.radians(float(node_deg))))
    return math.degrees(math.acos(min(1.0, max(-1.0, cosine))))


def node_regression_rate(host_radius_km: float, distance_km: float,
                         orbit_days: float, year_days: float,
                         host_eccentricity: float, inclination_deg: float,
                         tilt_deg: float, j2: float = HOST_J2) -> float:
    """How fast the moon's orbital node turns back round the host, radians
    per Earth day.

    Two secular torques, each the standard first-order rate (Murray &
    Dermott 1999): the host's equatorial bulge, ``(3/2) n J2 (R/a)^2 cos i``,
    and the star, as a ring the host's year spreads along its orbit,
    ``(3/4) (n_star^2 / n) cos t / (1 - e^2)^(3/2)``. The two are added as if
    they turned the node about one pole. Earth's Moon, which the Sun alone
    turns, comes out at 17.9 years (18.6 measured, the rest higher order).
    """
    n = 2.0 * math.pi / float(orbit_days)
    n_star = 2.0 * math.pi / float(year_days)
    oblate = (1.5 * n * j2 * (float(host_radius_km) / float(distance_km)) ** 2
              * math.cos(math.radians(float(inclination_deg))))
    star = (0.75 * n_star ** 2 / n * math.cos(math.radians(float(tilt_deg)))
            / max(1.0 - float(host_eccentricity) ** 2, 1e-9) ** 1.5)
    return oblate + star


def laplace_radius_km(host_radius_km: float, host_mass_earth: float,
                      star_mass_solar: float, distance_au: float,
                      host_eccentricity: float, j2: float = HOST_J2) -> float:
    """Where the star's pull on a moon's orbit overtakes the host's bulge:
    ``r_L^5 = J2 R^2 a^3 (1 - e^2)^(3/2) M_host / M_star`` (Tremaine, Touma
    & Namouni 2009). Well inside it a moon's orbit keeps to the host's
    equator; well outside, to the host's own orbit."""
    a = float(distance_au) * AU_KM
    ratio = float(host_mass_earth) / (float(star_mass_solar) * SOLAR_MASS_EARTH)
    return (j2 * float(host_radius_km) ** 2 * a ** 3
            * max(1.0 - float(host_eccentricity) ** 2, 0.0) ** 1.5 * ratio) ** 0.2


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


#: The orbit-mean square of the eccentricity tide's potential (in units of
#: n^2 R^2 e, squared): its mean over the sphere and its peak.
FLEX_MEAN = 2.1
FLEX_PEAK = 36.0 / 7.0


def tidal_flexing(lat_rad, lon_rad, sub_host_lon_deg: float = SUB_HOST_LON_DEG):
    """Where an eccentric orbit flexes a locked moon's ground most, as a
    share of the moon's mean (1 on average over the sphere).

    The part of the host's tidal potential that changes round an eccentric
    orbit is ``n^2 R^2 e [-(3/2) P20 cos M + (1/4) P22 (3 cos M cos 2phi +
    4 sin M sin 2phi)]``, with phi the longitude from the sub-host meridian
    and M the mean anomaly (the standard form; e.g. Wahr et al. 2009,
    Icarus 200:188). Its mean square over an orbit is ``(A^2 + B^2) / 2``
    for the amplitudes of cos M and sin M: the radial flexing the ground
    goes through. It peaks on the equator 32 degrees either side of the
    meridians under and opposite the host (36/7), is 9/8 at the poles and
    on the quarter meridians, and vanishes at 55 degrees of latitude on the
    meridians under and opposite the host; its sphere mean is 2.1.
    """
    lat = np.asarray(lat_rad, dtype=float)
    phi = np.asarray(lon_rad, dtype=float) - math.radians(float(sub_host_lon_deg))
    sin2 = np.sin(lat) ** 2
    cos2 = 1.0 - sin2
    a = -0.75 * (3.0 * sin2 - 1.0) + 2.25 * cos2 * np.cos(2.0 * phi)
    b = 3.0 * cos2 * np.sin(2.0 * phi)
    return 0.5 * (a * a + b * b) / FLEX_MEAN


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
        self.sub_host_lon_deg = cfg.exomoon_sub_host_lon_deg
        self.host_obliquity_deg = cfg.host_obliquity_deg
        self.inclination_deg = cfg.exomoon_inclination_deg
        self.orbit_days = orbital_period_days(self.host_mass, self.moon_mass,
                                              self.distance_km)
        self.year_days = host_year_days(self.star_mass, self.distance_au)
        # The node turns back round the host's equator; year 0 of the
        # precession cycle has the two tilts adding, as the build always had.
        self.max_tilt_deg = effective_inclination_deg(self.host_obliquity_deg,
                                                      self.inclination_deg)
        rate = node_regression_rate(self.host_radius_km, self.distance_km,
                                    self.orbit_days, self.year_days,
                                    self.host_eccentricity, self.inclination_deg,
                                    self.max_tilt_deg)
        self.node_period_days = 2.0 * math.pi / rate if rate > 0.0 else math.inf
        year = cfg.precession_year
        self.node_deg = 0.0
        if year != 0.0 and math.isfinite(self.node_period_days):
            self.node_deg = (-360.0 * year * self.year_days
                             / self.node_period_days) % 360.0
        self.tilt_deg = node_tilt_deg(self.host_obliquity_deg, self.inclination_deg,
                                      self.node_deg)
        self.retrograde = self.tilt_deg > 90.0
        self.day_hours = synodic_day_hours(self.orbit_days, self.year_days,
                                           self.retrograde)
        self.shadow_ratio = min(self.host_radius_km / self.distance_km, 1.0)
        self.stellar_flux = (
            climate_irradiance_wm2(cfg.stellar_irradiance_wm2) * cfg.star_luminosity_solar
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

    def tidal_recession(self) -> Dict[str, float]:
        """How the tide the moon raises on its host moves the orbit.

        The host's bulge, dragged ahead of the moon by the host's faster
        turn, pulls the moon forward and lifts its orbit:
        ``da/dt = 3 (k2/Q) (m/M) (R/a)^5 n a`` (Murray & Dermott 1999,
        eq. 4.162), which integrates to ``a^(13/2)`` growing at a constant
        rate. Returned as that rate on the orbit taken as today's, per
        million years -- ``(a/a_now)^(13/2) = 1 + rate t`` -- signed
        inward for a moon inside the host's synchronous orbit or orbiting
        against its turn, with the innermost and outermost orbits the moon
        could hold, as shares of today's."""
        host_kg = self.host_mass * EARTH_MASS_KG
        moon_kg = self.moon_mass * EARTH_MASS_KG
        mu = GRAVITATIONAL_CONSTANT * (host_kg + moon_kg)
        a = self.distance_km * 1000.0
        reach = (3.0 * HOST_K2_OVER_Q * (moon_kg / host_kg)
                 * (self.host_radius_km * 1000.0) ** 5 * math.sqrt(mu))
        rate = 6.5 * reach / a ** 6.5 * SECONDS_PER_MYR
        spin = HOST_DAY_HOURS * 3600.0
        synchronous_km = (mu * spin ** 2 / (4.0 * math.pi ** 2)) ** (1.0 / 3.0) / 1000.0
        outward = not self.retrograde and self.distance_km > synchronous_km
        floor = max(roche_limit_km(self.radius_km, self.host_mass, self.moon_mass),
                    self.host_radius_km + self.radius_km)
        ceiling = STABLE_HILL_SHARE * hill_radius_km(
            self.distance_au, self.host_eccentricity, self.host_mass, self.star_mass)
        return {"rate_per_myr": rate if outward else -rate,
                "floor": min(1.0, floor / self.distance_km),
                "ceiling": max(1.0, ceiling / self.distance_km),
                "synchronous_km": synchronous_km}

    def tidal_heating(self) -> float:
        return tidal_heating_wm2(self.host_mass, self.radius_km, self.distance_km,
                                 self.eccentricity, self.orbit_days)

    def node_precession(self) -> Dict[str, Any]:
        """The node's turn, the tilt it gives this year and over the cycle,
        and whether the host's equator is the plane it turns about."""
        laplace = laplace_radius_km(self.host_radius_km, self.host_mass, self.star_mass,
                                    self.distance_au, self.host_eccentricity)
        low = abs(self.host_obliquity_deg - self.inclination_deg)
        if self.distance_km < 0.5 * laplace:
            note = ("The orbit keeps to the host's equator: the host's bulge "
                    "turns it far more than the star does.")
        elif self.distance_km < 2.0 * laplace:
            note = ("Near the Laplace radius the star's pull matters as much as the "
                    "host's bulge: a real orbit would settle between the host's "
                    "equator and its orbit, which the tilt here does not follow.")
        else:
            note = ("Far beyond the Laplace radius the star sets the plane, not the "
                    "host's equator; the tilt here, taken on the host's equator, "
                    "overstates the wobble.")
        return {
            "period_earth_years": round(self.node_period_days / EARTH_YEAR_DAYS, 3),
            "period_local_years": round(self.node_period_days / self.year_days, 3),
            "node_deg": round(self.node_deg, 3),
            "tilt_now_deg": round(self.tilt_deg, 3),
            "tilt_range_deg": [round(low, 3), round(self.max_tilt_deg, 3)],
            "laplace_radius_km": round(laplace),
            "note": note,
        }

    def volcanism(self) -> Dict[str, Any]:
        heat = self.tidal_heating()
        plumes = tidal_plume_count_for(heat, self.radius_km)
        if plumes:
            note = (f"The tide's heat raises {plumes} more volcanic plume"
                    f"{'' if plumes == 1 else 's'}, along the equator either side "
                    "of the meridians under and opposite the host.")
        elif heat > 0.0:
            note = "Too little tidal heat to raise a volcano of its own."
        else:
            note = "A circular orbit raises no tidal volcanoes."
        return {"tidal_plumes": plumes, "earth_like_plumes": EARTH_LIKE_PLUMES,
                "cap": TIDAL_PLUME_CAP, "note": note}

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


def tidal_plume_count_for(heat_wm2: float, radius_km: float) -> int:
    """The plumes a moon's tidal heat adds: the generator's nine for an
    Earth-like interior's heat, scaled by the heat the tide delivers over
    the moon's whole surface, whole plumes only, at most ``TIDAL_PLUME_CAP``."""
    area = (float(radius_km) / EARTH_RADIUS_KM) ** 2
    plumes = EARTH_LIKE_PLUMES * float(heat_wm2) / EARTH_HEAT_FLOW_WM2 * area
    return int(min(TIDAL_PLUME_CAP, math.floor(plumes + 1e-9)))


def tidal_plume_count(source: Mapping[str, Any] | object) -> int:
    """How many volcanic plumes the host's tide raises on this world; 0 for
    a planet and for a moon in a circular orbit."""
    if not enabled(source):
        return 0
    orbit = _Orbit(source)
    return tidal_plume_count_for(orbit.tidal_heating(), orbit.radius_km)


def tidal_plume_sites(source: Mapping[str, Any] | object, count: int, rng,
                      separation_deg: float = 6.0, tries: int = 20000) -> List[np.ndarray]:
    """Where the tidal plumes rise: ``count`` unit vectors in the map's own
    frame, drawn in proportion to ``tidal_flexing`` and kept
    ``separation_deg`` apart so two never build one edifice."""
    lon0 = sub_host_lon_deg(source)
    limit = math.cos(math.radians(separation_deg))
    sites: List[np.ndarray] = []
    for _ in range(int(tries)):
        if len(sites) >= count:
            break
        point = rng.normal(size=3)
        point /= max(float(np.linalg.norm(point)), 1e-12)
        weight = float(tidal_flexing(math.asin(float(np.clip(point[2], -1.0, 1.0))),
                                     math.atan2(float(point[1]), float(point[0])), lon0))
        if rng.random() * FLEX_PEAK / FLEX_MEAN > weight:
            continue
        if any(float(np.dot(point, other)) > limit for other in sites):
            continue
        sites.append(point)
    return sites


def sub_host_lon_deg(source: Mapping[str, Any] | object) -> float:
    """The longitude the host hangs over, on the equator."""
    return _number(source, "exomoon_sub_host_lon_deg")


def host_direction(source: Mapping[str, Any] | object) -> np.ndarray:
    """The unit vector toward the host in the moon's own frame."""
    lon = math.radians(sub_host_lon_deg(source))
    return np.array([math.cos(lon), math.sin(lon), 0.0])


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
        heat = orbit.tidal_heating()
        self.tidal_heating_wm2 = heat
        self.climate_tidal_heating_wm2 = min(heat, IO_HEAT_FLOW_WM2)
        lon_host = math.radians(orbit.sub_host_lon_deg)
        self.sin_lat = np.sin(lat_rad)
        self.cos_lat = np.cos(lat_rad)
        self.cos_lon = np.cos(np.asarray(lon_rad) - lon_host)
        # The host stands at the zenith over the sub-host point: its light
        # falls on the near hemisphere by the cosine of its height there.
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
        "host_obliquity_deg", "exomoon_inclination_deg", "stellar_irradiance_wm2",
        "star_luminosity_solar", "longitude_of_periapsis_deg",
        "precession_period_years", "precession_year",
        "apsidal_precession_period_years", "exomoon_sub_host_lon_deg")}, **derived)
    state = fixed_orbital_state(cfg)
    lat = np.zeros(2)
    lon = np.radians([orbit.sub_host_lon_deg, orbit.sub_host_lon_deg + 180.0])
    near, far = annual_insolation(lat, lon, cfg, state, samples=96)

    return {
        "enabled": True,
        "host": {
            "kind": host_kind(orbit.host_mass_jupiter),
            "mass_jupiter": round(orbit.host_mass_jupiter, 4),
            "mass_earth": round(orbit.host_mass, 2),
            "radius_km": round(orbit.host_radius_km),
            "internal_temperature_k": round(orbit.host_temperature_k, 1),
            "sub_host_longitude_deg": round(orbit.sub_host_lon_deg, 4),
        },
        "orbit": {
            "distance_km": round(orbit.distance_km),
            "distance_host_radii": round(orbit.distance_km / orbit.host_radius_km, 2),
            "period_earth_days": round(orbit.orbit_days, 4),
            "host_year_earth_days": round(orbit.year_days, 3),
            "synodic_day_hours": round(orbit.day_hours, 4),
            "inclination_to_host_orbit_deg": round(orbit.tilt_deg, 3),
            "node_precession": orbit.node_precession(),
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
        "volcanism": orbit.volcanism(),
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


def deep_time_terms(source: Mapping[str, Any] | object) -> Dict[str, Any]:
    """What a moon's host gives its Deep Time history
    (world/geologic_history.py ``CycleConfig``), or {} for a planet.

    Today's orbit is the run's present, and the tide moves it through the
    rest of the run (``tidal_recession``; the history scales the terms
    below with it): the tide's heat (at most Io's, as the climate takes it), the
    plumes it raises and the longitude they gather round, the host's light
    and the year's eclipses in the heat budget, the host-locked synodic
    day the circulation turns with, and the tilt the node's turn swings
    between, as the history's obliquity cycle. A node period of decades
    is far shorter than a history's step, as Earth's 41,000 years are."""
    if not enabled(source):
        return {}
    orbit = _Orbit(source)
    heat = orbit.tidal_heating()
    light = host_light_wm2(orbit.stellar_flux, orbit.shadow_ratio,
                           orbit.host_temperature_k)
    low, high = orbit.node_precession()["tilt_range_deg"]
    period = orbit.node_period_days / EARTH_YEAR_DAYS / 1.0e6
    drift = orbit.tidal_recession()
    # The node's two torques today, radians per million years, so the
    # history can turn the tilt's swing at another distance: the host's
    # bulge alone (no star), and the star's ring as the rest.
    per_myr = EARTH_YEAR_DAYS * 1.0e6
    bulge = node_regression_rate(orbit.host_radius_km, orbit.distance_km, orbit.orbit_days,
                                 math.inf, orbit.host_eccentricity, orbit.inclination_deg,
                                 orbit.max_tilt_deg)
    total = 2.0 * math.pi / orbit.node_period_days if math.isfinite(orbit.node_period_days) else 0.0
    return {
        # The orbit the tide moves through the run (``tidal_recession``):
        # today's is the present's, and the others scale from it.
        "host_orbit_km": round(orbit.distance_km, 3),
        "host_orbit_recession_per_myr": drift["rate_per_myr"],
        "host_orbit_floor": round(drift["floor"], 9),
        "host_orbit_ceiling": round(drift["ceiling"], 9),
        "host_tidal_heating_uncapped_wm2": round(heat, 9),
        "host_tidal_heating_wm2": round(min(heat, IO_HEAT_FLOW_WM2), 6),
        "host_tidal_plumes": tidal_plume_count_for(heat, orbit.radius_km),
        # The plumes each W/m^2 of the tide's heat raises on this moon
        # (``tidal_plume_count_for``), so the count follows the drifting heat.
        "host_plumes_per_wm2": round(EARTH_LIKE_PLUMES / EARTH_HEAT_FLOW_WM2
                                     * (orbit.radius_km / EARTH_RADIUS_KM) ** 2, 9),
        "host_swing_bulge_per_myr": bulge * per_myr,
        "host_swing_star_per_myr": max(0.0, total - bulge) * per_myr,
        "host_sub_lon_deg": round(orbit.sub_host_lon_deg, 6),
        # As starlight would add to it (``HostLight.mean_flux``): the host's
        # light at the point under it falls off over the near side as the
        # star's does over the day side.
        "host_light_wm2": round(light["total_wm2"], 6),
        "host_eclipse_share": round(annual_eclipse_fraction(orbit.shadow_ratio,
                                                            orbit.tilt_deg), 6),
        "day_length_hours": orbit.derived()["day_length_hours"],
        "obliquity_mean_deg": round((low + high) / 2.0, 6),
        "obliquity_amplitude_deg": round((high - low) / 2.0, 6),
        **({"obliquity_period_myr": round(period, 9)}
           if math.isfinite(period) and period > 0.0 else {}),
    }


def sky_host(cfg) -> Dict[str, Any]:
    """The host as the sky explorer draws it: a body fixed over the
    sub-host point, with its size, albedo and the orbit's numbers."""
    orbit = _Orbit(cfg)
    return {"name": "Giant host", "radius_km": orbit.host_radius_km,
            "sub_host_lon_deg": orbit.sub_host_lon_deg,
            "distance_km": orbit.distance_km, "albedo": HOST_BOND_ALBEDO,
            "shadow_ratio": orbit.shadow_ratio, "tilt_deg": orbit.tilt_deg,
            "plausibility": orbit.plausibility()}


def ground_light(cfg, xyz, sun, elevation_deg):
    """The sun's height as the ground sees its light, for the views that
    draw day and night: none while the host eclipses it, and never less than
    the host's own reflected light.

    ``xyz`` are the ground's unit vectors (..., 3) in the moon's frame,
    ``sun`` the substellar unit vector, ``elevation_deg`` the sun's height
    over each. The moon is in the host's shadow when the host lies sunward
    within ``rho`` of the line to the star (the climate's cylinder). The host
    is lit to its phase: a Lambert sphere of geometric albedo ``2A/3`` seen
    at phase angle ``alpha``, full when the sun is behind the moon, so the
    near side's midnight is the brightest. Its light on the ground,
    ``F (2A/3) rho^2 Phi(alpha) cos z``, is drawn as the sun at the height
    that lights clear ground as much (``HORIZON_LUX``, tenfold fainter every
    ``TWILIGHT_DECADE_DEG``). Its infrared glow lights nothing a reader sees.
    """
    orbit = _Orbit(cfg)
    toward = host_direction(cfg)
    cosine = float(np.clip(np.dot(np.asarray(sun, dtype=float), toward), -1.0, 1.0))
    eclipsed = cosine > 0.0 and math.sqrt(max(1.0 - cosine * cosine, 0.0)) < orbit.shadow_ratio
    elevation = np.asarray(elevation_deg, dtype=float)
    if eclipsed:
        elevation = np.full(elevation.shape, -90.0)
    alpha = math.acos(-cosine)
    phase = (math.sin(alpha) + (math.pi - alpha) * math.cos(alpha)) / math.pi
    flux = (orbit.stellar_flux * (2.0 / 3.0) * HOST_BOND_ALBEDO
            * orbit.shadow_ratio ** 2 * max(phase, 0.0))
    facing = np.maximum(np.asarray(xyz, dtype=float) @ toward, 0.0)
    lux = flux * LUX_PER_WM2 * facing
    host = np.where(lux > 0.0,
                    TWILIGHT_DECADE_DEG * np.log10(np.maximum(lux, 1e-30) / HORIZON_LUX),
                    -90.0)
    return np.maximum(elevation, np.clip(host, -90.0, 0.0)), eclipsed


def eclipse_geometry(cfg) -> Dict[str, float]:
    """What decides when the host eclipses the sun: its shadow's reach
    (R_host / a) and the moon's tilt, which is its orbit's."""
    orbit = _Orbit(cfg)
    return {"shadow_ratio": orbit.shadow_ratio, "tilt_deg": orbit.tilt_deg}


def eclipse_share(geometry: Mapping[str, float], solar_longitude_deg: float) -> float:
    """The share of each orbit spent in the host's shadow on this solar
    longitude (from the moon's spring equinox): above 0 in an eclipse
    season, when the star stands close enough to the moon's orbital plane."""
    tilt = math.radians(effective_obliquity(geometry["tilt_deg"]))
    declination = math.asin(math.sin(tilt) * math.sin(math.radians(float(solar_longitude_deg))))
    return float(eclipse_fraction(geometry["shadow_ratio"], declination))


def _longitude_text(lon_deg: float) -> str:
    lon = round(float(lon_deg), 1)
    if lon == 0.0:
        return "0° E"
    return f"{abs(lon):g}° {'E' if lon > 0 else 'W'}"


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
    where = _longitude_text(describe_result["host"].get("sub_host_longitude_deg", 0.0))
    return [
        f"The {describe_result['host']['kind']} hangs fixed over the near side, "
        f"above the equator at {where}, and never rises on the far side.",
        f"It eclipses the sun {when}, for up to "
        f"{eclipses['longest_hours']:g} hours at the near side's noon.",
    ]
