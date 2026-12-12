"""Rings round the planet, a second star, and the planets beside it.

Three additions to the one star, one planet and moons that world/celestial.py
describes, each off unless an author turns it on:

* Rings in the planet's equatorial plane (or tilted from it). Their shadow
  falls on the winter hemisphere: sunlight bound for a place on the ground
  crosses the ring plane on its way when the sun stands on the other side
  of the equator, and a ring that thick there dims it. ``RingShadow`` takes
  that out of the climate's daily sunlight, latitude by latitude.
* A second star. Close to the first (``circumbinary``) the planet orbits
  both, and the climate gets the pair's combined light; far away
  (``companion``) it is a bright point, a second sun only when close, and
  its light is added at its distance.
* Sibling planets and an asteroid belt, authored in the Sky & planet setup
  (world/sky_observatory.py): an orrery of their circular orbits, where
  they stand in this world's night sky, their retrograde loops and the
  year's conjunctions. They are sky only; the build never reads them.

Every function reads its settings with ``getattr`` defaults, so a config
without these fields (an old record, Deep Time's own era config) reads as
a single star with no rings, and every number such a world builds is the
number it built before.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from .orbit import (AU_KM, EARTH_ORBIT_DAYS, EARTH_RADIUS_KM, effective_obliquity,
                    main_sequence_radius)


SCHEMA_VERSION = 1
SUN_RADIUS_KM = 695_700.0
STAR_SYSTEMS = ("single", "circumbinary", "companion")

#: The daily sum's hour steps. 192 steps put a ring's edge within about
#: two minutes of local time; the climate's sunlight is a ratio of two sums
#: taken on the same steps, so the coarseness cancels away from the edges.
HOURS_PER_DAY_SUM = 192
#: The latitude table the shadow is read from, degrees per step.
LATITUDE_STEP_DEG = 0.25
#: Below this the sun stands so nearly in the ring plane that the ring is
#: edge-on to it: it casts no shadow worth the name, and the slant through
#: it would divide by nothing.
EDGE_ON = 1e-6

#: A circumbinary planet nearer than this many binary separations is on the
#: edge of stability even where Holman & Wiegert's line allows it.
CIRCUMBINARY_EDGE_SEPARATIONS = 4.0
#: The companion's share of the sunlight above which it is said to warm the
#: world, not only light its sky.
COMPANION_WARMS_SHARE = 0.01
#: Apparent magnitudes said beside a companion's.
FULL_MOON_MAGNITUDE = -12.7
VENUS_MAGNITUDE = -4.6
#: Sibling planets closer than this in the sky are in conjunction.
CONJUNCTION_DEG = 2.0
#: Steps per local day of the apparent-motion walk.
APPARENT_STEPS_PER_DAY = 2


class _Settings:
    """A settings mapping read as attributes, as a config is."""

    def __init__(self, values: Mapping[str, Any]):
        self._values = values

    def __getattr__(self, name: str) -> Any:
        try:
            return self._values[name]
        except KeyError:
            raise AttributeError(name) from None


def _view(source: Any) -> Any:
    return _Settings(source) if isinstance(source, Mapping) else source


def _float(value: Any, fallback: float) -> float:
    try:
        value = float(fallback if value is None else value)
    except (TypeError, ValueError):
        return float(fallback)
    return value if math.isfinite(value) else float(fallback)


# ---------------------------------------------------------------------------
# Rings
# ---------------------------------------------------------------------------

def rings(source: Any) -> Optional[Dict[str, Any]]:
    """The ring's spec, or None for a world without rings.

    Rings are read on a rotating globe only: a disc or flat world has no
    equator for them to circle, and a star standing still would cast one
    fixed shadow the climate does not follow.
    """
    settings = _view(source)
    if not bool(getattr(settings, "rings_enabled", False)):
        return None
    if str(getattr(settings, "world_shape", "globe")) != "globe":
        return None
    inner = max(1.0, _float(getattr(settings, "ring_inner_radii", 1.5), 1.5))
    outer = _float(getattr(settings, "ring_outer_radii", 2.4), 2.4)
    if outer <= inner:
        return None
    return {
        "inner_radii": inner,
        "outer_radii": outer,
        "tilt_deg": min(max(_float(getattr(settings, "ring_tilt_deg", 0.0), 0.0), 0.0), 90.0),
        "optical_depth": max(_float(getattr(settings, "ring_optical_depth", 0.6), 0.6), 0.0),
        "colour": colour(getattr(settings, "ring_colour", DEFAULT_RING_COLOUR)),
    }


DEFAULT_RING_COLOUR = "#d9c9a3"
_HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def colour(value: Any, fallback: str = DEFAULT_RING_COLOUR) -> str:
    """A ``#rrggbb`` colour, or the fallback for anything else."""
    text = str(value or "").strip()
    return text.lower() if _HEX.match(text) else fallback


def ring_normal(tilt_deg: float) -> np.ndarray:
    """The ring plane's normal in the planet's equatorial frame.

    A ring tilted from the equator is tipped about the equinox line (the
    frame's x axis), so its node sits at the equinoxes.
    """
    tilt = math.radians(float(tilt_deg))
    return np.array([0.0, -math.sin(tilt), math.cos(tilt)])


def sun_vector(declination_rad: float, solar_longitude_rad: float = 0.0,
               obliquity_deg: float = 0.0) -> np.ndarray:
    """The sun's direction in the planet's equatorial frame.

    The declination fixes its height above the equator; its right
    ascension, which only a ring tilted from the equator can tell, comes
    from the solar longitude on an orbit tilted ``obliquity_deg``.
    """
    eps = math.radians(effective_obliquity(float(obliquity_deg)))
    lam = float(solar_longitude_rad)
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = float(declination_rad)
    return np.array([math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra),
                     math.sin(dec)])


def ring_crossing(points: np.ndarray, sun: np.ndarray, normal: np.ndarray):
    """Where sunlight bound for ``points`` crosses the ring plane.

    ``points`` are places on the planet's surface in planet radii (shape
    (..., 3)) and ``sun`` the unit direction to the sun. The ray from a
    place toward the sun, ``P + t s``, meets the plane ``Q . n = 0`` at
    ``t = -(P . n) / (s . n)``; only ``t > 0`` lies between the ground and
    the sun. Returns the crossing's distance from the planet's centre in
    planet radii (NaN where the light never crosses the plane on its way)
    and ``|s . n|``, the sine of the sun's height above the ring plane,
    which sets the slant path through it.
    """
    points = np.asarray(points, dtype=np.float64)
    s_n = float(np.dot(sun, normal))
    mu = abs(s_n)
    if mu < EDGE_ON:
        return np.full(points.shape[:-1], np.nan), mu
    t = -(points @ normal) / s_n
    crossing = points + t[..., None] * sun
    radius = np.linalg.norm(crossing, axis=-1)
    return np.where(t > 0.0, radius, np.nan), mu


def transmission(radius: np.ndarray, mu: float, spec: Mapping[str, Any]) -> np.ndarray:
    """The share of sunlight that comes through the ring at ``radius``.

    Beer's law along the slant: a ring of normal optical depth tau lets
    through exp(-tau / mu) when the sun stands mu (a sine) above its plane.
    """
    radius = np.asarray(radius, dtype=np.float64)
    inside = (radius >= spec["inner_radii"]) & (radius <= spec["outer_radii"])
    if mu < EDGE_ON:
        return np.ones_like(radius)
    return np.where(inside, math.exp(-float(spec["optical_depth"]) / mu), 1.0)


def noon_crossing_radius(lat_rad: float, declination_rad: float) -> float:
    """At local noon under an equatorial ring, the crossing's radius:
    sin(dec - lat) / sin(dec), for a place and sun on opposite sides of the
    equator (NaN otherwise). The closed form the tests check
    ``ring_crossing`` against."""
    if np.sign(lat_rad) == np.sign(declination_rad) or abs(declination_rad) < EDGE_ON:
        return float("nan")
    return math.sin(declination_rad - lat_rad) / math.sin(declination_rad)


def daily_factor(lat_rad: np.ndarray, declination_rad: float, spec: Mapping[str, Any],
                 solar_longitude_rad: float = 0.0, obliquity_deg: float = 0.0,
                 hours: int = HOURS_PER_DAY_SUM) -> np.ndarray:
    """The share of a day's sunlight each latitude keeps under the ring.

    The day's sunlight summed hour by hour as the place turns under the
    sun, with and without the ring's dimming; the ratio of the two sums.
    1 where the ring never stands between the place and its sun.
    """
    lat = np.asarray(lat_rad, dtype=np.float64).reshape(-1)
    sun = sun_vector(declination_rad, solar_longitude_rad, obliquity_deg)
    normal = ring_normal(spec["tilt_deg"])
    angle = 2.0 * np.pi * (np.arange(hours) + 0.5) / hours
    cos_lat = np.cos(lat)[:, None]
    points = np.stack(np.broadcast_arrays(
        cos_lat * np.cos(angle)[None, :], cos_lat * np.sin(angle)[None, :],
        np.sin(lat)[:, None]), axis=-1)
    cosine = np.maximum(points @ sun, 0.0)
    radius, mu = ring_crossing(points, sun, normal)
    through = transmission(radius, mu, spec)
    plain = cosine.sum(axis=1)
    shaded = (cosine * through).sum(axis=1)
    factor = np.ones_like(plain)
    lit = plain > 1e-12
    factor[lit] = shaded[lit] / plain[lit]
    return factor.reshape(np.shape(lat_rad))


def solar_longitude_of_phase(phase: float) -> float:
    """The climate's phase (0 = northern midwinter) as a solar longitude,
    radians (world/orbit.py solar_declination)."""
    return 2.0 * math.pi * float(phase) - math.pi / 2.0


class RingShadow:
    """The ring's shadow on the climate's daily sunlight.

    Built once for a grid's latitudes; each season's factor is read from a
    quarter-degree latitude table, so a fine grid costs no more than a
    coarse one.
    """

    def __init__(self, cfg: Any, lat_rad: np.ndarray, obliquity_deg: float):
        self.spec = rings(cfg)
        self.lat = np.asarray(lat_rad, dtype=np.float64)
        self.obliquity_deg = float(obliquity_deg)
        self.table_deg = np.arange(-90.0, 90.0 + LATITUDE_STEP_DEG / 2, LATITUDE_STEP_DEG)
        self._cache: Dict[tuple, np.ndarray] = {}

    def factor(self, declination_rad: float, phase: float) -> np.ndarray:
        key = (round(float(declination_rad), 12), round(float(phase) % 1.0, 12))
        found = self._cache.get(key)
        if found is None:
            table = daily_factor(np.deg2rad(self.table_deg), float(declination_rad), self.spec,
                                 solar_longitude_of_phase(phase), self.obliquity_deg)
            found = np.interp(np.rad2deg(self.lat), self.table_deg, table)
            self._cache[key] = found
        return found

    def apply(self, q: np.ndarray, declination_rad: float, phase: float) -> np.ndarray:
        return q * self.factor(declination_rad, phase)


def shadow_hours(lat_deg: float, declination_deg: float, spec: Mapping[str, Any],
                 day_hours: float, solar_longitude_rad: float = 0.0,
                 obliquity_deg: float = 0.0, steps: int = 288) -> Dict[str, Any]:
    """When the ring hides the sun from one place on one day.

    Local solar time: noon is half the day. Returns the spans of the day
    the sun is up behind the ring, and the share of the day's sunlight
    the ring takes there.
    """
    lat = math.radians(float(lat_deg))
    sun = sun_vector(math.radians(float(declination_deg)), solar_longitude_rad, obliquity_deg)
    normal = ring_normal(spec["tilt_deg"])
    # Hour angle from local noon, which stands where the sun's meridian is.
    ra = math.atan2(sun[1], sun[0])
    clock = (np.arange(steps) + 0.5) / steps
    angle = ra + 2.0 * np.pi * (clock - 0.5)
    points = np.stack([math.cos(lat) * np.cos(angle), math.cos(lat) * np.sin(angle),
                       np.full(steps, math.sin(lat))], axis=-1)
    cosine = points @ sun
    radius, mu = ring_crossing(points, sun, normal)
    through = transmission(radius, mu, spec)
    behind = (cosine > 0.0) & (through < 1.0)
    spans = []
    start = None
    for index, flag in enumerate(behind):
        if flag and start is None:
            start = index
        if (not flag or index == steps - 1) and start is not None:
            end = index if not flag else index + 1
            spans.append([round(start / steps * day_hours, 3), round(end / steps * day_hours, 3)])
            start = None
    plain = float(np.maximum(cosine, 0.0).sum())
    kept = float((np.maximum(cosine, 0.0) * through).sum())
    return {"spans_hours": spans,
            "sunlight_lost": round(1.0 - kept / plain, 4) if plain > 0 else 0.0}


def ring_arc(spec: Mapping[str, Any], normal: np.ndarray, observer: np.ndarray,
             zenith: np.ndarray, north: np.ndarray, east: np.ndarray,
             sun: np.ndarray, samples: int = 241, lanes: int = 12) -> Dict[str, Any]:
    """The rings across one observer's sky.

    ``lanes`` circles from the inner edge to the outer, each cut into the
    stretches above the horizon and split where it passes into or out of
    the planet's shadow: ``{"shadow": bool, "points": [[altitude,
    azimuth], ...]}``, radians, azimuth from north through east. Every
    vector is in planet radii in one frame; ``observer`` is on the surface.
    """
    normal = np.asarray(normal, dtype=np.float64)
    helper = np.array([1.0, 0.0, 0.0]) if abs(normal[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(normal, helper)
    u /= np.linalg.norm(u)
    v = np.cross(normal, u)
    angle = np.linspace(0.0, 2.0 * np.pi, samples)
    segments = []
    for radius in np.linspace(spec["inner_radii"], spec["outer_radii"], lanes):
        ring = radius * (np.cos(angle)[:, None] * u + np.sin(angle)[:, None] * v)
        delta = ring - observer
        direction = delta / np.linalg.norm(delta, axis=-1)[:, None]
        altitude = np.arcsin(np.clip(direction @ zenith, -1.0, 1.0))
        azimuth = np.arctan2(direction @ east, direction @ north)
        along = ring @ sun
        aside = np.linalg.norm(ring - along[:, None] * sun, axis=-1)
        shadow = (along < 0.0) & (aside < 1.0)
        current = None
        for a, z, dark in zip(altitude, azimuth, shadow):
            if a < 0.0:
                current = None
                continue
            point = [round(float(a), 5), round(float(z), 5)]
            if current is None or current["shadow"] != bool(dark):
                if current is not None:
                    current["points"].append(point)
                current = {"shadow": bool(dark), "points": [point]}
                segments.append(current)
            else:
                current["points"].append(point)
    segments = [row for row in segments if len(row["points"]) > 1]
    sun_side = float(np.dot(sun, normal))
    observer_side = float(np.dot(observer, normal))
    return {"segments": segments,
            # From the dark face the ring is seen against its own unlit side.
            "seen_lit": bool(sun_side * observer_side > 0.0),
            "colour": spec["colour"],
            "opacity": round(1.0 - math.exp(-float(spec["optical_depth"])), 4)}


def ring_reading(source: Any) -> Optional[Dict[str, Any]]:
    """The rings in numbers for the settings panel: their span in km, the
    latitudes their shadow can reach at the solstice, and the share of
    the winter noon light it takes there."""
    settings = _view(source)
    spec = rings(source)
    if spec is None:
        return None
    radius_km = _float(getattr(settings, "radius_km", EARTH_RADIUS_KM), EARTH_RADIUS_KM)
    tilt = effective_obliquity(_float(getattr(settings, "axial_tilt_deg", 23.44), 23.44))
    solstice = -math.radians(tilt)
    lats = np.arange(0.0, 90.01, 0.25)
    factor = daily_factor(np.deg2rad(lats), solstice, spec,
                          solar_longitude_of_phase(0.0), _float(getattr(settings, "axial_tilt_deg", 23.44), 23.44))
    shaded = lats[factor < 0.999]
    band = ([round(float(shaded.min()), 1), round(float(shaded.max()), 1)]
            if shaded.size else None)
    deepest = float(1.0 - factor.min()) if factor.size else 0.0
    warnings = []
    if spec["inner_radii"] < 2.44 and spec["outer_radii"] > 2.44:
        warnings.append({"code": "rings_inside_roche"})
    if spec["outer_radii"] > 20.0:
        warnings.append({"code": "rings_very_wide"})
    return {
        **spec,
        "inner_km": round(spec["inner_radii"] * radius_km),
        "outer_km": round(spec["outer_radii"] * radius_km),
        "opacity": round(1.0 - math.exp(-spec["optical_depth"]), 4),
        "winter_shadow_band_deg": band,
        "deepest_winter_loss": round(deepest, 4),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# A second star
# ---------------------------------------------------------------------------

def star_system(source: Any) -> str:
    settings = _view(source)
    mode = str(getattr(settings, "star_system", "single")).strip().lower()
    return mode if mode in STAR_SYSTEMS else "single"


def _pair(source: Any):
    settings = _view(source)
    m1 = max(_float(getattr(settings, "star_mass_solar", 1.0), 1.0), 0.01)
    m2 = max(_float(getattr(settings, "companion_mass_solar", 0.6), 0.6), 0.01)
    l1 = max(_float(getattr(settings, "star_luminosity_solar", 1.0), 1.0), 1e-4)
    l2 = max(_float(getattr(settings, "companion_luminosity_solar", 0.1), 0.1), 0.0)
    return m1, m2, l1, l2


def _mean_inverse_square(distance: float, offset: float) -> float:
    """The year's mean of 1/d^2 for a light ``offset`` from the centre of
    a planet's circle of radius ``distance``, both in one plane: it is
    1 / (distance^2 - offset^2) for either inside the other."""
    gap = abs(distance * distance - offset * offset)
    return 1.0 / max(gap, 0.05 * max(distance, offset) ** 2)


def system_luminosity(source: Any, luminosity: Optional[float] = None) -> float:
    """The one star's luminosity at the planet's distance that gives the
    climate the system's year-mean starlight.

    A single star's is the star's own, unchanged. A close pair adds both
    stars' light as it reaches the planet circling their centre of mass;
    a far companion adds its light at its distance.
    """
    settings = _view(source)
    mode = star_system(source)
    base = _pair(source)[2] if luminosity is None else float(luminosity)
    if mode == "single":
        return base
    m1, m2, _l1, l2 = _pair(source)
    a = max(_float(getattr(settings, "orbital_distance_au", 1.0), 1.0), 0.01)
    if mode == "circumbinary":
        separation = max(_float(getattr(settings, "binary_separation_au", 0.15), 0.15), 1e-4)
        r1 = separation * m2 / (m1 + m2)
        r2 = separation * m1 / (m1 + m2)
        return (base * a * a * _mean_inverse_square(a, r1)
                + l2 * a * a * _mean_inverse_square(a, r2))
    distance = max(_float(getattr(settings, "companion_distance_au", 40.0), 40.0), 0.01)
    return base + l2 * a * a * _mean_inverse_square(distance, a)


def system_mass(source: Any, mass: Optional[float] = None) -> float:
    """The mass the planet orbits: both stars of a close pair, else the
    first star's alone."""
    base = _pair(source)[0] if mass is None else float(mass)
    if star_system(source) != "circumbinary":
        return base
    return base + _pair(source)[1]


def _kepler_days(separation_au: float, mass_solar: float) -> float:
    return EARTH_ORBIT_DAYS * math.sqrt(separation_au ** 3 / max(mass_solar, 1e-6))


def apparent_magnitude(flux_suns_at_1au: float) -> float:
    """A star's brightness from its flux in Suns-at-1-AU."""
    return -26.74 - 2.5 * math.log10(max(flux_suns_at_1au, 1e-30))


def binary_reading(source: Any) -> Optional[Dict[str, Any]]:
    """The second star in numbers: its period, the light it adds, how
    steady the pair's light is, the eclipses, and whether the planet's
    orbit can last. None for a single star."""
    settings = _view(source)
    mode = star_system(source)
    if mode == "single":
        return None
    m1, m2, l1, l2 = _pair(source)
    a = max(_float(getattr(settings, "orbital_distance_au", 1.0), 1.0), 0.01)
    day_hours = max(_float(getattr(settings, "day_length_hours", 24.0), 24.0), 1e-3)
    year_local = max(_float(getattr(settings, "year_length_days", 365.0), 365.0), 1e-3)
    year_earth = year_local * day_hours / 24.0
    lighter = min(m1, m2) / (m1 + m2)
    combined = system_luminosity(source)
    warnings: List[Dict[str, Any]] = []
    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "mode": mode,
        "masses_solar": [round(m1, 4), round(m2, 4)],
        "luminosities_solar": [round(l1, 6), round(l2, 6)],
        "combined_luminosity_solar": round(combined, 6),
        "companion_share": round(1.0 - l1 / max(combined, 1e-12), 6),
    }
    if mode == "circumbinary":
        separation = max(_float(getattr(settings, "binary_separation_au", 0.15), 0.15), 1e-4)
        period_earth = _kepler_days(separation, m1 + m2)
        synodic = (1.0 / abs(1.0 / period_earth - 1.0 / year_earth)
                   if abs(period_earth - year_earth) > 1e-9 else math.inf)
        # The pair's light at the planet as the two turn: the planet at
        # (a, 0), the stars either side of their centre of mass.
        theta = np.linspace(0.0, 2.0 * np.pi, 720, endpoint=False)
        r1 = separation * m2 / (m1 + m2)
        r2 = separation * m1 / (m1 + m2)
        d1 = (a + r1 * np.cos(theta)) ** 2 + (r1 * np.sin(theta)) ** 2
        d2 = (a - r2 * np.cos(theta)) ** 2 + (r2 * np.sin(theta)) ** 2
        flux = l1 / d1 + l2 / d2
        mean = float(flux.mean())
        critical = separation * (1.60 + 4.12 * lighter - 5.09 * lighter ** 2)
        if a < critical:
            verdict = "unstable"
            warnings.append({"code": "circumbinary_unstable", "critical_au": round(critical, 4),
                             "separations": round(a / separation, 2)})
        elif a < CIRCUMBINARY_EDGE_SEPARATIONS * separation:
            verdict = "edge"
            warnings.append({"code": "circumbinary_edge", "critical_au": round(critical, 4),
                             "separations": round(a / separation, 2)})
        else:
            verdict = "stable"
        radius_a = main_sequence_radius(m1) * SUN_RADIUS_KM
        radius_b = main_sequence_radius(m2) * SUN_RADIUS_KM
        if separation * AU_KM <= radius_a + radius_b:
            warnings.append({"code": "binary_touching"})
        # Seen edge-on from a planet in the pair's plane, each star passes
        # before the other twice a synodic period; the drift across is the
        # pair's separation turning at the synodic rate.
        speed = (2.0 * math.pi * separation * AU_KM / (synodic * 86400.0)
                 if math.isfinite(synodic) else 0.0)
        hours = (2.0 * (radius_a + radius_b) / speed / 3600.0) if speed > 0 else None
        out.update({
            "separation_au": round(separation, 6),
            "period_earth_days": round(period_earth, 4),
            "period_local_days": round(period_earth * 24.0 / day_hours, 4),
            "synodic_local_days": (round(synodic * 24.0 / day_hours, 4)
                                   if math.isfinite(synodic) else None),
            "light_range_pct": [round((float(flux.min()) / mean - 1.0) * 100.0, 2),
                                round((float(flux.max()) / mean - 1.0) * 100.0, 2)],
            "angular_separation_deg": round(math.degrees(math.atan2(separation, a)), 3),
            "stability": {"critical_au": round(critical, 4), "verdict": verdict,
                          "separations": round(a / separation, 2),
                          "rule": "Holman & Wiegert 1999, circular orbits"},
            "eclipses": {
                "every_local_days": (round(synodic / 2.0 * 24.0 / day_hours, 4)
                                     if math.isfinite(synodic) else None),
                "first_dims_pct": round(100.0 * l1 * min(1.0, (radius_b / radius_a) ** 2)
                                        / (l1 + l2), 2),
                "second_dims_pct": round(100.0 * l2 * min(1.0, (radius_a / radius_b) ** 2)
                                         / (l1 + l2), 2),
                "hours": None if hours is None else round(hours, 2),
                "assumes": "the planet's orbit in the pair's plane",
            },
        })
    else:
        distance = max(_float(getattr(settings, "companion_distance_au", 40.0), 40.0), 0.01)
        period_earth = _kepler_days(distance, m1 + m2)
        critical = distance * (0.464 - 0.380 * m2 / (m1 + m2))
        verdict = "unstable" if a > critical else "stable"
        if verdict == "unstable":
            warnings.append({"code": "companion_unstable", "critical_au": round(critical, 4)})
        flux = l2 / max(distance * distance, 1e-12)
        magnitude = apparent_magnitude(flux)
        share = out["companion_share"]
        if share >= COMPANION_WARMS_SHARE:
            warnings.append({"code": "companion_warms", "share_pct": round(share * 100.0, 2)})
        out.update({
            "distance_au": round(distance, 4),
            "longitude_deg": round(_float(getattr(settings, "companion_longitude_deg", 120.0), 120.0) % 360.0, 3),
            "period_earth_years": round(period_earth / 365.2422, 2),
            "apparent_magnitude": round(magnitude, 2),
            "brighter_than_full_moon": magnitude < FULL_MOON_MAGNITUDE,
            "brighter_than_venus": magnitude < VENUS_MAGNITUDE,
            "angular_diameter_arcsec": round(math.degrees(
                2.0 * main_sequence_radius(m2) * SUN_RADIUS_KM / (distance * AU_KM)) * 3600.0, 3),
            "stability": {"critical_au": round(critical, 4), "verdict": verdict,
                          "rule": "Holman & Wiegert 1999, circular orbits"},
        })
    out["warnings"] = warnings
    return out


def suns_from_planet(source: Any, solar_longitude_rad: float, time_local_days: float,
                     planet_distance_au: float) -> List[Dict[str, Any]]:
    """Each star's direction from the planet in the orbit's own (ecliptic)
    frame, with its distance and angular radius.

    The first entry is the star the climate's sun stands for: the pair's
    centre of mass for a close pair, the first star otherwise. The planet
    sits opposite the sun's solar longitude.
    """
    settings = _view(source)
    mode = star_system(source)
    lam = float(solar_longitude_rad)
    home = -np.array([math.cos(lam), math.sin(lam), 0.0]) * float(planet_distance_au)
    m1, m2, l1, l2 = _pair(source)
    day_hours = max(_float(getattr(settings, "day_length_hours", 24.0), 24.0), 1e-3)
    out = []

    def star(name, position, mass, luminosity):
        delta = np.asarray(position, dtype=np.float64) - home
        distance = float(np.linalg.norm(delta))
        out.append({"name": name, "direction": delta / max(distance, 1e-12),
                    "distance_au": distance, "luminosity_solar": luminosity,
                    "angular_radius_deg": math.degrees(math.atan2(
                        main_sequence_radius(mass) * SUN_RADIUS_KM, distance * AU_KM))})

    if mode == "circumbinary":
        separation = max(_float(getattr(settings, "binary_separation_au", 0.15), 0.15), 1e-4)
        period_local = _kepler_days(separation, m1 + m2) * 24.0 / day_hours
        turn = 2.0 * math.pi * float(time_local_days) / period_local
        along = np.array([math.cos(turn), math.sin(turn), 0.0]) * separation
        star("first", -along * m2 / (m1 + m2), m1, l1)
        star("second", along * m1 / (m1 + m2), m2, l2)
    else:
        star("first", np.zeros(3), m1, l1)
        if mode == "companion":
            distance = max(_float(getattr(settings, "companion_distance_au", 40.0), 40.0), 0.01)
            lon = math.radians(_float(getattr(settings, "companion_longitude_deg", 120.0), 120.0))
            star("second", np.array([math.cos(lon), math.sin(lon), 0.0]) * distance, m2, l2)
    return out


def second_sun_times(lat_deg: float, sun_dec_deg: float, sun_ra_rad: float,
                     star_dec_deg: float, star_ra_rad: float,
                     day_hours: float) -> Dict[str, Any]:
    """A second star's rising and setting in local solar time.

    It crosses the meridian when the sky has turned by the difference of
    its right ascension and the sun's; its half-arc above the horizon is
    the sunrise equation's.
    """
    lat = math.radians(float(lat_deg))
    dec = math.radians(float(star_dec_deg))
    transit = (day_hours / 2.0 + (star_ra_rad - sun_ra_rad) / (2.0 * math.pi) * day_hours) % day_hours
    cos_h = -math.tan(lat) * math.tan(dec)
    if cos_h <= -1.0:
        return {"always_up": True, "transit_hours": round(transit, 3)}
    if cos_h >= 1.0:
        return {"never_up": True, "transit_hours": round(transit, 3)}
    half = math.acos(cos_h) / (2.0 * math.pi) * day_hours
    return {"rise_hours": round((transit - half) % day_hours, 3),
            "set_hours": round((transit + half) % day_hours, 3),
            "transit_hours": round(transit, 3)}


# ---------------------------------------------------------------------------
# The orrery: sibling planets and a belt
# ---------------------------------------------------------------------------

DEFAULT_PLANET_COLOURS = ("#c9a46b", "#8fb3d9", "#d98f6b", "#a7c48a", "#c7a0d6", "#d9d08f")


def _home(cfg: Any):
    """The home planet's barycentric position (AU, orbit frame) on a local
    day of its year, from the sky's own sun (world/sky_observatory.py)."""
    from .orbit import periapsis_solar_longitude_deg, precessed_periapsis_phase_deg
    from .sky_observatory import solar_longitude
    phase = precessed_periapsis_phase_deg(cfg)
    e = float(cfg.orbital_eccentricity)
    periapsis = math.radians(periapsis_solar_longitude_deg(phase))
    year = float(cfg.year_length_days)

    def at(day):
        lam = solar_longitude(day, year, e, phase)
        distance = (float(cfg.orbital_distance_au) * (1 - e * e)
                    / (1 + e * math.cos(lam - periapsis)))
        return lam, -np.array([math.cos(lam), math.sin(lam)]) * distance

    return at


def sibling_period_local_days(cfg: Any, distance_au: float, mass_earth: float = 0) -> float:
    from .orbit import SOLAR_MASS_EARTH
    total = system_mass(cfg, float(cfg.star_mass_solar)) + mass_earth/SOLAR_MASS_EARTH
    return (_kepler_days(float(distance_au), total)
            * 24.0 / float(cfg.day_length_hours))


def sibling_position(cfg: Any, body: Mapping[str, Any], day: float) -> np.ndarray:
    """A sibling's barycentric position (AU) on a local day: a circle in
    the orbit's plane, at its phase on day 0."""
    period = (body.get("period_local_days") if "mass_earth" in body else None) or sibling_period_local_days(
        cfg, body["distance_au"], body.get("mass_earth", 0))
    angle = 2.0 * math.pi * float(day) / period + math.radians(float(body["phase_deg"]))
    return np.array([math.cos(angle), math.sin(angle)]) * float(body["distance_au"])


def apparent_longitudes(cfg: Any, body: Mapping[str, Any], days: np.ndarray):
    """A sibling's ecliptic longitude in this world's sky on each day,
    degrees, unwrapped, and its elongation from the sun."""
    at = _home(cfg)
    longitudes, elongations = [], []
    for day in days:
        lam, home = at(float(day))
        delta = sibling_position(cfg, body, float(day)) - home
        lon = math.atan2(delta[1], delta[0])
        longitudes.append(lon)
        diff = (lon - lam + math.pi) % (2.0 * math.pi) - math.pi
        elongations.append(math.degrees(diff))
    return np.rad2deg(np.unwrap(np.array(longitudes))), np.array(elongations)


def _spans(flags: np.ndarray, days: np.ndarray) -> List[List[float]]:
    spans, start = [], None
    for index, flag in enumerate(flags):
        if flag and start is None:
            start = days[index]
        if not flag and start is not None:
            spans.append([round(float(start), 2), round(float(days[index]), 2)])
            start = None
    if start is not None:
        spans.append([round(float(start), 2), round(float(days[-1]), 2)])
    return spans


def _crossings(values: np.ndarray, days: np.ndarray, level: float = 0.0):
    """Days a sampled curve crosses ``level``, linearly between samples,
    with the direction it crossed in."""
    shifted = values - level
    found = []
    for index in range(1, len(days)):
        a, b = shifted[index - 1], shifted[index]
        if a == 0.0 or (a < 0.0) != (b < 0.0):
            if abs(a - b) > 180.0:
                continue                        # a wrap, not a crossing
            share = 0.0 if a == b else a / (a - b)
            found.append((float(days[index - 1] + share * (days[index] - days[index - 1])),
                          1 if b > a else -1))
    return found


def orrery_layout(cfg: Any, setup: Mapping[str, Any]) -> Dict[str, Any]:
    """Shared star, planet and belt geometry for the moving and printed views."""
    from .orrery_editor import habitable_zone, moon_period, visual_config
    cfg = visual_config(cfg, setup)
    day_hours = float(cfg.day_length_hours)
    mode = star_system(cfg)
    m1, m2, l1, l2 = _pair(cfg)
    stars = [{"name": "first", "mass_solar": m1, "luminosity_solar": l1}]
    if mode == "circumbinary":
        separation = max(_float(getattr(cfg, "binary_separation_au", 0.15), 0.15), 1e-4)
        stars = [{"name": "first", "mass_solar": m1, "luminosity_solar": l1,
                  "orbit_au": separation * m2 / (m1 + m2)},
                 {"name": "second", "mass_solar": m2, "luminosity_solar": l2,
                  "orbit_au": separation * m1 / (m1 + m2)}]
        for row in stars:
            period = _kepler_days(separation, m1 + m2) * 24.0 / day_hours
            row["period_local_days"] = period if setup.get("system") else round(period, 4)
        stars[1]["phase_deg"] = 0.0
        stars[0]["phase_deg"] = 180.0
    elif mode == "companion":
        stars.append({"name": "second", "mass_solar": m2, "luminosity_solar": l2,
                      "distance_au": _float(getattr(cfg, "companion_distance_au", 40.0), 40.0),
                      "longitude_deg": _float(getattr(cfg, "companion_longitude_deg", 120.0), 120.0) % 360.0})
    if system := setup.get("system"):
        for row, key in zip(stars, ("primary", "companion")):
            row.update(display_name=system[key]["name"], temperature_k=system[key]["temperature_k"])
    planets = []
    for index, body in enumerate(setup.get("planets") or []):
        colour = body.get("colour") or DEFAULT_PLANET_COLOURS[index % len(DEFAULT_PLANET_COLOURS)]
        period = sibling_period_local_days(cfg, body["distance_au"], body.get("mass_earth", 0))
        planets.append({"name": body["name"], "distance_au": body["distance_au"],
                        "period_local_days": period if system else round(period, 4), "phase_deg": body["phase_deg"],
                        "radius_earth": body["radius_earth"], "colour": colour})
        if "mass_earth" in body:
            planets[-1].update(mass_earth=body["mass_earth"], type=body["type"], rings=body["rings"],
                               satellites=[dict(moon, period_local_days=moon_period(moon,body["mass_earth"],day_hours))
                                           for moon in body["satellites"]])
    belt = None
    inner = float(setup.get("belt_inner_au") or 0.0)
    outer = float(setup.get("belt_outer_au") or 0.0)
    if inner > 0.0 and outer > inner:
        belt = {"inner_au": inner, "outer_au": outer,
                "periods_local_days": [round(sibling_period_local_days(cfg, inner), 2),
                                       round(sibling_period_local_days(cfg, outer), 2)]}
    return {"star_system": mode, "stars": stars, "planets": planets, "belt": belt,
            **({"habitable_zone":habitable_zone(cfg)} if system else {})}


def orrery(cfg: Any, setup: Mapping[str, Any]) -> Dict[str, Any]:
    """The system from above and this world's sky through one year.

    ``setup`` is the Sky & planet setup (world/sky_observatory.py clean):
    its planets and belt. Everything is circular and in one plane except
    the home planet's own orbit, which is the climate's.
    """
    from .ui_text import Text
    from .orrery_editor import visual_config
    cfg = visual_config(cfg, setup)
    year = float(cfg.year_length_days)
    day_hours = float(cfg.day_length_hours)
    at = _home(cfg)
    # A long fictional year must not create millions of samples on open.
    step = max(1.0 / APPARENT_STEPS_PER_DAY, year / 4096)
    days = np.arange(0.0, year + 1e-9, step)
    home_path = []
    for day in np.arange(0.0, year + 1e-9, max(year / 360.0, 0.25)):
        _lam, home = at(float(day))
        home_path.append([round(float(day), 3), round(float(home[0]), 5), round(float(home[1]), 5)])
    layout = orrery_layout(cfg, setup)
    mode = layout["star_system"]
    apparent, events = [], []
    for body in layout["planets"]:
        colour = body["colour"]
        longitudes, elongations = apparent_longitudes(cfg, body, days)
        rate = np.gradient(longitudes, days)
        retrograde = rate < 0.0
        apparent.append({"name": body["name"], "colour": colour,
                         "longitude_deg": [round(float(v % 360.0), 3) for v in longitudes],
                         "retrograde": _spans(retrograde, days)})
        outer = float(body["distance_au"]) > float(cfg.orbital_distance_au)
        for day, sense in _crossings(rate, days):
            events.append({"day": round(day + 1, 2), "kind": "retrograde_start" if sense < 0
                           else "retrograde_end", "bodies": [body["name"]],
                           "label": (Text("{name} turns back on its course: retrograde", name=body["name"])
                                     if sense < 0 else
                                     Text("{name} ends its retrograde loop", name=body["name"]))})
        for day, _sense in _crossings(elongations, days):
            events.append({"day": round(day + 1, 2), "kind": "conjunction",
                           "bodies": [body["name"]],
                           "label": Text("{name} in conjunction with the sun", name=body["name"])})
        if outer:
            folded = (elongations % 360.0) - 180.0
            for day, _sense in _crossings(folded, days):
                events.append({"day": round(day + 1, 2), "kind": "opposition",
                               "bodies": [body["name"]],
                               "label": Text("{name} at opposition: up all night", name=body["name"])})
        else:
            reach = np.abs(elongations)
            for i in range(1, len(days) - 1):
                if reach[i] >= reach[i - 1] and reach[i] > reach[i + 1] and reach[i] < 179.0:
                    events.append({"day": round(float(days[i]) + 1, 2), "kind": "greatest_elongation",
                                   "bodies": [body["name"]], "elongation_deg": round(float(reach[i]), 1),
                                   "label": Text("{name} at greatest elongation, {degrees}° from the sun",
                                                 name=body["name"], degrees=round(float(reach[i]), 1))})
    # Two siblings close together in the sky.
    for i in range(len(apparent)):
        for j in range(i + 1, len(apparent)):
            a = np.array(apparent[i]["longitude_deg"])
            b = np.array(apparent[j]["longitude_deg"])
            gap = np.abs((a - b + 180.0) % 360.0 - 180.0)
            for k in range(1, len(days) - 1):
                if gap[k] <= gap[k - 1] and gap[k] < gap[k + 1] and gap[k] < CONJUNCTION_DEG:
                    events.append({"day": round(float(days[k]) + 1, 2), "kind": "planet_conjunction",
                                   "bodies": [apparent[i]["name"], apparent[j]["name"]],
                                   "separation_deg": round(float(gap[k]), 2),
                                   "label": Text("{name} and {other} in conjunction, {degrees}° apart",
                                                 name=apparent[i]["name"], other=apparent[j]["name"],
                                                 degrees=round(float(gap[k]), 2))})
    if mode == "companion":
        from .calendar import day_for_solar_longitude
        from .orbit import precessed_periapsis_phase_deg
        lon = _float(getattr(cfg, "companion_longitude_deg", 120.0), 120.0) % 360.0
        phase = precessed_periapsis_phase_deg(cfg)
        e = float(cfg.orbital_eccentricity)
        for offset, kind, label in (
                (0.0, "companion_conjunction",
                 Text("The second star in conjunction with the sun: lost in its glare")),
                (180.0, "companion_opposition",
                 Text("The second star at opposition: up all night"))):
            day = day_for_solar_longitude((lon + offset) % 360.0, year, e, phase)
            events.append({"day": round(float(day) + 1, 2), "kind": kind, "bodies": ["second"],
                           "label": label})
    events = [row for row in events if 1.0 <= row["day"] < year + 1.0]
    events.sort(key=lambda row: (row["day"], row["kind"]))
    return {
        "schema_version": SCHEMA_VERSION,
        "year_local_days": year, "day_hours": day_hours,
        **layout,
        "home": {"distance_au": float(cfg.orbital_distance_au),
                 "eccentricity": float(cfg.orbital_eccentricity), "path": home_path},
        "apparent": {"step_days": step, "bodies": apparent},
        "events": events,
        "limits": Text("Sibling planets move on circles in the home orbit's plane, at Kepler's "
                       "periods round the system's mass; they do not pull on one another or on "
                       "this world, and the build never reads them."),
    }


def globe_reading(source: Any) -> Dict[str, Any]:
    """What the 3D globe draws beyond the planet: its rings, if any."""
    spec = rings(source)
    if spec is None:
        return {"rings": None}
    return {"rings": {"inner_radii": spec["inner_radii"], "outer_radii": spec["outer_radii"],
                      "tilt_deg": spec["tilt_deg"], "colour": spec["colour"],
                      "opacity": round(1.0 - math.exp(-spec["optical_depth"]), 4)}}
