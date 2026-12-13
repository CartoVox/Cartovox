"""A doughnut planet: a torus-shaped world (docs/design/torus-worlds.md).

The surface is a flat world's doubly periodic sheet (world/planar_grid.py
``TorusGrid``): ``u`` the long way round, about the spin axis, on the major
radius R, and ``v`` round the tube, on the minor radius r, with ``v = 0``
the outer equator and ``v = pi`` the inner. This module holds what makes
it a planet rather than a sheet, following Anders Sandberg's analysis of a
torus-shaped Earth (Andart, 2014):

* **The tube's shape.** The ground is level: self-gravity plus the spin's
  centrifugal pull has no part along it, so the tube's section is not a
  circle but the flattened, slightly egg-shaped curve of a rotating fluid
  ring (world/torus_shape.py, :func:`tube_shape`). An author may scale its
  departure from a circle, down to a round tube.
* **Self-gravity.** The pull of the uniform solid ring, as the surface
  integral ``g(x) = -G rho oint n' / |x - x'| dS'`` (exact for uniform
  density), reduced to one integral round the tube with complete
  elliptic integrals (:func:`field`).
* **Spin.** A torus holds its shape only spinning: the spin at which its
  ground is level, which on the level section is the ring's own figure of
  equilibrium (Dyson 1893; Ansorg, Kleinwächter & Meinel 2003)
  (:func:`equilibrium_spin`). It follows from the aspect and the density;
  an author may override it, within the spin that would fling the outer
  equator off.
* **Effective gravity** across ``v``: self-gravity plus the centrifugal
  pull, the part along the ground's normal (:func:`gravity_profile`).
* **Sunlight.** The day comes from the spin; the year's seasons from the
  axial tilt. Each place's daily-mean sunlight is ``S cos(zenith)`` over
  the day where a ray from it toward the sun clears the ring itself, found
  by sphere tracing the torus (:func:`insolation_table`); the time the sun
  is above a place's horizon but behind the far side of the ring is its
  *shadow hours*. The inner equator gets the least light, and none at all
  under a zero tilt.

Nothing here is read by any other kind of world.
"""
from __future__ import annotations

import functools
import math

import numpy as np

from .torus_shape import A_LEVEL, CIRCLE, SCALE as TUBE_SCALE, TubeShape, authored_section
from .torus_shape import elliptic, levelling_spin, physical_section
from .torus_shape import field as section_field
from .torus_shape import sources as section_sources
from .ui_text import Text

#: Newton's constant, m^3 kg^-1 s^-2.
G = 6.674e-11
#: The major radius R, km: (least, most, a new planet's). The most keeps
#: the long way round (2 pi R) within a flat world's 40,000 km sheet.
MAJOR_KM = (500.0, 6366.0, 6000.0)
#: R / r: a ring torus has R > r. Beyond about 3 Dyson (1893) found a thin
#: ring unstable to beading; the readout says so.
ASPECT = (1.1, 12.0, 3.0)
BEAD_ASPECT = 3.0
#: Bulk density, g/cm3 (Earth's mean is 5.51).
DENSITY_GCC = (1.0, 12.0, 5.5)
#: The year, in Earth days, and an author's own spin period, hours.
YEAR_EARTH_DAYS = (10.0, 5000.0, 365.25)
SPIN_HOURS = (1.0, 2000.0)
#: An author's spin may not leave less felt gravity than this anywhere,
#: m/s2: faster, the outer equator would be flung off.
LEAST_GRAVITY = 0.05
LANDFORMS = ("continental", "inner_sea", "outer_band", "archipelago")
#: The star's brightness: chosen so the ground's mean sunlight is Earth's
#: (1361 W/m2 over four, 340.25 W/m2), or the author's own flux.
STARS = ("earth", "custom")
EARTH_MEAN_WM2 = 1361.0 / 4.0
#: The quadrature round the tube (gravity), the samples a profile keeps,
#: and the sunlight table's samples round the tube and through a day.
FIELD_NODES = 4096
PROFILE_SAMPLES = 181
SUN_SAMPLES = 120
DAY_STEPS = 96
MONTHS = 12

#: The workshop's presets (web/torus-create.js PRESETS holds the same):
#: Sandberg's Earth-mass doughnut (R and r chosen so a 5.51 g/cm3 torus
#: weighs one Earth and its level section reaches Sandberg's inner and
#: outer equators, 1,305 and 10,633 km from the axis); a thin ring at the
#: bead limit's far side; a fat torus whose hole is barely wider than its
#: tube; and a ring whose land rims a sea round the inner equator.
PRESETS = {
    "earthlike": {"torus_major_km": 6114.0, "torus_aspect": 2.04, "torus_density_gcc": 5.51,
                  "torus_landform": "continental", "target_land_fraction": 0.3, "axial_tilt_deg": 23.44},
    "thin": {"torus_major_km": 6366.0, "torus_aspect": 8.0, "torus_density_gcc": 5.5,
             "torus_landform": "continental", "target_land_fraction": 0.35, "axial_tilt_deg": 23.44},
    "fat": {"torus_major_km": 5000.0, "torus_aspect": 1.5, "torus_density_gcc": 5.5,
            "torus_landform": "continental", "target_land_fraction": 0.3, "axial_tilt_deg": 23.44},
    "inner_sea": {"torus_major_km": 6000.0, "torus_aspect": 2.5, "torus_density_gcc": 5.5,
                  "torus_landform": "inner_sea", "target_land_fraction": 0.45, "axial_tilt_deg": 23.44},
}
DEFAULTS = {"torus_major_km": MAJOR_KM[2], "torus_aspect": ASPECT[2],
            "torus_density_gcc": DENSITY_GCC[2], "axial_tilt_deg": 23.44,
            "stellar_irradiance_wm2": 1361.0, "torus_year_earth_days": YEAR_EARTH_DAYS[2],
            "target_land_fraction": 0.3}
RANGES = {"torus_major_km": MAJOR_KM[:2], "torus_aspect": ASPECT[:2],
          "torus_density_gcc": DENSITY_GCC[:2], "axial_tilt_deg": (0.0, 90.0),
          "stellar_irradiance_wm2": (50.0, 6000.0), "torus_year_earth_days": YEAR_EARTH_DAYS[:2],
          "target_land_fraction": (0.05, 0.9)}


def clean_radii(major, minor=None):
    """(R, r), km, held to their ranges; ``minor`` None is R / the default aspect."""
    try:
        major = float(major)
    except (TypeError, ValueError):
        major = MAJOR_KM[2]
    if not math.isfinite(major):
        major = MAJOR_KM[2]
    major = min(max(major, MAJOR_KM[0]), MAJOR_KM[1])
    try:
        minor = float(minor) if minor is not None else major / ASPECT[2]
    except (TypeError, ValueError):
        minor = major / ASPECT[2]
    if not math.isfinite(minor):
        minor = major / ASPECT[2]
    return major, min(max(minor, major / ASPECT[1]), major / ASPECT[0])


def _bad():
    return ValueError(Text("A doughnut planet setting is outside its allowed range."))


def settings(raw):
    """A doughnut planet's build settings from the workshop's, checked."""
    out = {"world_shape": "flat", "flat_edge": "torus", "flat_outline": "rectangle",
           "flat_season_swing": 0.0, "flat_wind_turn_deg": 0.0}
    values = {}
    for key, default in DEFAULTS.items():
        value = raw.get(key, default)
        low, high = RANGES[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise _bad()
        values[key] = float(value)
    major = values["torus_major_km"]
    minor = major / values["torus_aspect"]
    density = values["torus_density_gcc"]
    spin = raw.get("torus_spin_hours", 0.0)
    if isinstance(spin, bool) or not isinstance(spin, (int, float)) or not (
            spin == 0 or SPIN_HOURS[0] <= spin <= SPIN_HOURS[1]):
        raise _bad()
    scale = raw.get("torus_tube_scale", TUBE_SCALE[2])
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not (
            TUBE_SCALE[0] <= scale <= TUBE_SCALE[1]):
        raise _bad()
    scale = float(scale)
    equilibrium = equilibrium_hours(major, minor, density, tube_shape(major, minor, density, 0.0, scale))
    hours = float(spin) or equilibrium
    tube = tube_shape(major, minor, density, float(spin), scale)
    profile = gravity_profile(major, minor, density, hours, tube=tube)
    if float(np.min(profile["normal"])) < LEAST_GRAVITY:
        raise ValueError(Text("This doughnut spins too fast to hold together: its outer equator would be flung off."))
    star = raw.get("torus_star", "earth")
    if star not in STARS:
        raise _bad()
    flux = values["stellar_irradiance_wm2"]
    if star == "earth":
        flux = min(max(EARTH_MEAN_WM2 / mean_share(major / minor, values["axial_tilt_deg"], tube),
                       RANGES["stellar_irradiance_wm2"][0]), RANGES["stellar_irradiance_wm2"][1])
    out.update(torus_major_km=major, torus_minor_km=minor, torus_density_gcc=density,
               torus_spin_hours=float(spin), day_length_hours=max(SPIN_HOURS[0], hours),
               flat_width_km=2.0 * math.pi * major, flat_height_km=tube.perimeter * minor,
               axial_tilt_deg=values["axial_tilt_deg"],
               stellar_irradiance_wm2=float(flux),
               target_land_fraction=values["target_land_fraction"],
               # The climate counts its year in the world's own days.
               year_length_days=values["torus_year_earth_days"] * 24.0 / max(SPIN_HOURS[0], hours),
               gravity=float(min(max(profile["mean"], 0.5), 40.0)))
    note = raw.get("torus_physics_note", "")
    if not isinstance(note, str) or len(note) > 500:
        raise _bad()
    out["torus_physics_note"] = note.strip()
    out["torus_tube_scale"] = scale
    for key, low, high in (("torus_pattern_strength", 0, 1), ("craton_warp", 0, 0.5),
                           ("max_orogeny_m", 500, 12000), ("global_mean_precip_mm", 25, 10000)):
        if key in raw:
            value = raw[key]
            if type(value) not in (int, float) or not low <= value <= high:
                raise _bad()
            out[key] = float(value)
    for key, allowed in (("torus_landform", LANDFORMS),
                         ("generated_lore", ("suggestions", "none")),
                         ("civilisation", ("full", "authored", "none")),
                         ("realm_source", ("generated", "authored"))):
        choice = raw.get(key, allowed[0])
        if choice not in allowed:
            raise _bad()
        out[key] = choice
    languages = raw.get("generated_languages", True)
    if not isinstance(languages, bool):
        raise _bad()
    out["generated_languages"] = languages
    return out


# ---------------------------------------------------------------------------
# Self-gravity and spin
# ---------------------------------------------------------------------------

def field(major_m, minor_m, density, rho, z, nodes=FIELD_NODES, tube=CIRCLE):
    """The self-gravity (m/s2) of a uniform solid torus at points ``rho``
    (distance from the spin axis, m) and ``z`` (height over the equatorial
    plane, m): (toward the axis is negative ``g_rho``, ``g_z``). ``tube``
    is the section (world/torus_shape.py); a circle by default.

    ``g = -G density oint n' / |x - x'| dS'`` over the surface. Round the
    long way the integral is closed form: with ``A = rho^2 + rho'^2 +
    (z - z')^2``, ``B = 2 rho rho'`` and ``m = 2B / (A + B)``,
    ``int du / sqrt(A - B cos u) = 4 K(m) / sqrt(A + B)`` and
    ``int cos u du / sqrt(A - B cos u) = 4 (2 (K - E) / m - K) / sqrt(A + B)``.
    Round the tube it is summed at ``nodes`` midpoints; the integrand's
    logarithmic peak where the point lies on the surface is integrable."""
    if not tube.circle:
        source = section_sources(tube.coefficients, major_m / minor_m, nodes)
        g_rho, g_z = section_field(source, np.asarray(rho, dtype=float) / minor_m,
                                   np.asarray(z, dtype=float) / minor_m)
        return G * density * minor_m * g_rho, G * density * minor_m * g_z
    angles = (np.arange(nodes) + 0.5) * (2.0 * math.pi / nodes)
    reach = major_m + minor_m * np.cos(angles)
    height = minor_m * np.sin(angles)
    rho = np.asarray(rho, dtype=float)[..., None]
    z = np.asarray(z, dtype=float)[..., None]
    a = rho * rho + reach * reach + (z - height) ** 2
    b = 2.0 * rho * reach
    m = np.minimum(2.0 * b / (a + b), 1.0 - 1e-15)
    k, e = elliptic(m)
    root = np.sqrt(a + b)
    level = 4.0 * k / root
    along = 4.0 * (2.0 * (k - e) / np.maximum(m, 1e-300) - k) / root
    weight = minor_m * reach * (2.0 * math.pi / nodes)
    g_rho = -G * density * np.sum(np.cos(angles) * along * weight, axis=-1)
    g_z = -G * density * np.sum(np.sin(angles) * level * weight, axis=-1)
    return g_rho, g_z


@functools.lru_cache(maxsize=128)
def _shape(coefficients):
    return TubeShape(coefficients)


@functools.lru_cache(maxsize=128)
def _tube(aspect, spin2, scale):
    physical = physical_section(aspect, None if spin2 < 0 else spin2)
    if scale == TUBE_SCALE[2]:
        return _shape(physical)
    return _shape(authored_section(physical, aspect, scale))


def tube_shape(major_km, minor_km, density_gcc, spin_hours=0.0, scale=TUBE_SCALE[2]):
    """The tube's section (world/torus_shape.py :class:`TubeShape`) for
    R, r, the density, an author's spin period (0: the ring's own) and an
    author's ``scale`` of its departure from a circle (1: physics', 0: a
    round tube). It depends on the aspect R / r and, under an author's
    spin, on ``Omega^2 / (G rho)``; not on the size."""
    aspect = round(float(major_km) / float(minor_km), 4)
    spin2 = -1.0
    if spin_hours:
        omega = 2.0 * math.pi / (float(spin_hours) * 3600.0)
        spin2 = round(omega * omega / (G * float(density_gcc) * 1e3), 9)
    return _tube(aspect, spin2, round(float(scale), 3))


def tube_from(get):
    """The tube's section from a setting reader ``get(name, default)``."""
    major, minor = clean_radii(get("torus_major_km", MAJOR_KM[2]), get("torus_minor_km", None))
    density = get("torus_density_gcc", DENSITY_GCC[2])
    spin = get("torus_spin_hours", 0.0)
    scale = get("torus_tube_scale", TUBE_SCALE[2])
    try:
        density = min(max(float(density), DENSITY_GCC[0]), DENSITY_GCC[1])
        spin = float(spin or 0.0)
        scale = min(max(float(scale), TUBE_SCALE[0]), TUBE_SCALE[1])
    except (TypeError, ValueError):
        density, spin, scale = DENSITY_GCC[2], 0.0, TUBE_SCALE[2]
    if not (math.isfinite(density) and math.isfinite(spin) and math.isfinite(scale)):
        density, spin, scale = DENSITY_GCC[2], 0.0, TUBE_SCALE[2]
    if not SPIN_HOURS[0] <= spin <= SPIN_HOURS[1]:
        spin = 0.0
    return tube_shape(major, minor, density, spin, scale)


def tube_of(cfg):
    """A config's tube section."""
    return tube_from(lambda name, default: getattr(cfg, name, default))


@functools.lru_cache(maxsize=128)
def _levelling(aspect, coefficients):
    return levelling_spin(coefficients, aspect)


def equilibrium_spin(major_km, minor_km, density_gcc, tube=None):
    """The spin (rad/s) at which the ring's ground is as level as its
    section lets it be (world/torus_shape.py ``levelling_spin``): on the
    level section, the ring's own figure of equilibrium, where pressure
    within it, self-gravity and the centrifugal pull balance everywhere.
    Slower, the ring would squeeze in toward a ball; faster, stretch.
    ``tube`` None is the ring's own level section."""
    if tube is None:
        tube = tube_shape(major_km, minor_km, density_gcc)
    spin2, _left = _levelling(round(float(major_km) / float(minor_km), 4), tube.coefficients)
    return math.sqrt(spin2 * G * float(density_gcc) * 1e3)


def equilibrium_hours(major_km, minor_km, density_gcc, tube=None):
    return 2.0 * math.pi / equilibrium_spin(major_km, minor_km, density_gcc, tube) / 3600.0


@functools.lru_cache(maxsize=64)
def _profile(major_km, minor_km, density_gcc, hours, samples, coefficients):
    major, minor = major_km * 1e3, minor_km * 1e3
    tube = _shape(coefficients)
    v = np.linspace(-math.pi, math.pi, samples)
    rho = major + minor * tube.x(v)
    z = minor * tube.z(v)
    g_rho, g_z = field(major, minor, density_gcc * 1e3, rho, z, tube=tube)
    omega = 2.0 * math.pi / (hours * 3600.0)
    spin = omega * omega * rho
    g_rho = g_rho + spin
    # The ground's outward normal in (rho, z), and the way along it toward
    # the tube's top; (cos v, sin v) and (-sin v, cos v) on a circle.
    across, up = tube.normal(v)
    normal = -(g_rho * across + g_z * up)
    tangent = g_rho * -up + g_z * across
    total = np.hypot(g_rho, g_z)
    # Evenly spaced v is evenly spaced ground round the tube.
    area = rho / rho.sum()
    return v, normal, total, tangent, spin, float((normal * area).sum())


def gravity_profile(major_km, minor_km, density_gcc, hours, samples=PROFILE_SAMPLES, tube=CIRCLE):
    """Felt gravity round the tube for a spin period of ``hours`` on the
    section ``tube``: ``v`` (rad, -pi..pi, by arc length), ``normal`` (the
    pull along the ground's normal, m/s2: what a scale reads), ``total``
    (its whole size), ``tangent`` (the part along the ground toward the
    tube's top: the sideways pull, near nought on the level section),
    ``centrifugal`` and the area-weighted ``mean``."""
    v, normal, total, tangent, spin, mean = _profile(
        round(float(major_km), 3), round(float(minor_km), 3), round(float(density_gcc), 4),
        round(float(hours), 6), int(samples), tube.coefficients)
    return {"v": v, "normal": normal, "total": total, "tangent": tangent,
            "centrifugal": spin, "mean": mean}


def gravity_at_v(profile, v):
    """The felt gravity (m/s2) at angles ``v`` round the tube."""
    v = (np.asarray(v, dtype=float) + math.pi) % (2.0 * math.pi) - math.pi
    return np.interp(v, profile["v"], profile["normal"])


# ---------------------------------------------------------------------------
# Sunlight and the ring's shadow
# ---------------------------------------------------------------------------

def declination(tilt_deg, phase):
    """The sun's declination (rad) at a phase of the year (0 at the
    northern midwinter: the top of the tube turned away from the sun)."""
    return math.asin(-math.sin(math.radians(tilt_deg)) * math.cos(phase))


def month_phases(months=MONTHS):
    """Each month's middle as a phase of the year; month 0 begins at the
    northern midwinter, as a flat world's year turns (world/flat_world.py
    ``SEASON_MONTHS``)."""
    return 2.0 * math.pi * (np.arange(months) + 0.5) / months


def _blocked(aspect, origin, direction, steps=160, tube=CIRCLE):
    """Whether rays from ``origin`` along unit ``direction`` (both (..., 3),
    in units of the minor radius, the ring of radius ``aspect`` about z)
    meet the torus: sphere tracing a bound on its distance (on a round tube
    the exact ``hypot(hypot(x, y) - aspect, z) - 1``; on another section
    world/torus_shape.py ``distance_bound``, with steps to match)."""
    t = np.zeros(origin.shape[:-1])
    live = np.ones(origin.shape[:-1], dtype=bool)
    hit = np.zeros(origin.shape[:-1], dtype=bool)
    reach = 1.0 if tube.circle else max(tube.measures["outer"], tube.measures["inner"], tube.measures["top"])
    far = 2.0 * (aspect + reach) + 1.0
    if not tube.circle:
        steps = int(math.ceil(steps / tube.lipschitz))
    for _ in range(steps):
        p = origin + t[..., None] * direction
        d = tube.distance_bound(aspect, p)
        touched = live & (d < 2e-4)
        hit |= touched
        live &= ~touched & (t < far)
        if not live.any():
            break
        t = np.where(live, t + np.maximum(d, 1e-4), t)
    return hit


def sun_hours(aspect, v, dec, steps=DAY_STEPS, tube=CIRCLE):
    """Through one spin, at angles ``v`` round the tube and declination
    ``dec`` (rad): the mean of ``cos(zenith)`` over the day where the sun is
    seen (the daily-mean sunlight as a share of the star's flux), the share
    of the day it is seen, and the share it is above the local horizon but
    hidden behind the ring. By symmetry the place is at ``u = 0`` and the
    sun turns about the spin axis through the day. ``tube`` is the
    section, whose normals tilt the ground toward the sun."""
    v = np.asarray(v, dtype=float)
    hour = 2.0 * math.pi * (np.arange(steps) + 0.5) / steps
    sun = np.stack([math.cos(dec) * np.cos(hour), math.cos(dec) * np.sin(hour),
                    np.full(steps, math.sin(dec))], axis=-1)
    normal, point = _ground(aspect, v, tube)
    facing = normal[:, None, :] @ sun.T[None]                      # (n, 1, steps)
    facing = facing[:, 0, :]
    up = facing > 0.0
    blocked = np.zeros_like(up)
    if up.any():
        rows, columns = np.nonzero(up)
        origin = point[rows] + 2e-3 * normal[rows]
        blocked[rows, columns] = _blocked(aspect, origin, sun[columns], tube=tube)
    seen = up & ~blocked
    flux = np.where(seen, facing, 0.0).mean(axis=1)
    return flux, seen.mean(axis=1), (up & blocked).mean(axis=1)


def _ground(aspect, v, tube):
    """The ground's outward normals and points at angles ``v`` round the
    tube, (n, 3) at ``u = 0``, in units of r."""
    across, up = tube.normal(v)
    normal = np.stack([across, np.zeros_like(across), up], axis=-1)
    point = np.stack([aspect + tube.x(v), np.zeros_like(across), tube.z(v)], axis=-1)
    return normal, point


@functools.lru_cache(maxsize=32)
def _table(aspect, tilt_deg, samples, months, coefficients):
    tube = _shape(coefficients)
    v = np.linspace(-math.pi, math.pi, samples, endpoint=False) + math.pi / samples
    flux = np.zeros((months, samples))
    lit = np.zeros((months, samples))
    shadow = np.zeros((months, samples))
    for month, phase in enumerate(month_phases(months)):
        flux[month], lit[month], shadow[month] = sun_hours(aspect, v, declination(tilt_deg, phase), tube=tube)
    return v, flux, lit, shadow


def insolation_table(aspect, tilt_deg, samples=SUN_SAMPLES, months=MONTHS, tube=CIRCLE):
    """Month by month round the tube: ``v`` (rad, by arc length), ``flux``
    (the daily-mean sunlight as a share of the star's flux at the planet),
    ``lit`` (the share of the day the sun is seen) and ``shadow`` (the
    share of the day it is up but behind the ring). It depends only on the
    shape (R / r and the section ``tube``) and the tilt."""
    v, flux, lit, shadow = _table(round(float(aspect), 4), round(float(tilt_deg), 3),
                                  int(samples), int(months), tube.coefficients)
    return {"v": v, "flux": flux, "lit": lit, "shadow": shadow}


def mean_share(aspect, tilt_deg, tube=CIRCLE):
    """The whole surface's year-mean sunlight as a share of the star's
    flux (a sphere's is a quarter), weighting each angle round the tube by
    its ground, ``R + r x(v)`` (``R + r cos v`` on a round tube)."""
    table = insolation_table(aspect, tilt_deg, tube=tube)
    reach = aspect + tube.x(table["v"])
    return float((table["flux"].mean(axis=0) * reach).sum() / reach.sum())


def _rows(table, key, v):
    """A table's ``key`` (months, samples) read at angles ``v`` (periodic)."""
    period = np.concatenate([table["v"] - 2.0 * math.pi, table["v"], table["v"] + 2.0 * math.pi])
    values = np.asarray(table[key])
    wide = np.concatenate([values, values, values], axis=1)
    return np.stack([np.interp(v, period, row) for row in wide])


def sunlight(grid, cfg):
    """The doughnut's sunlight on its grid, month by month, in the flat
    climate's form (world/flat_sun.py ``FlatSunlight``): the star's flux
    times the daily-mean share, and the share of each day it is seen."""
    from .flat_sun import FlatSunlight
    major, minor = grid.torus
    table = insolation_table(major / minor, float(cfg.axial_tilt_deg), tube=grid.tube)
    flux = float(cfg.stellar_irradiance_wm2) * _rows(table, "flux", grid.v)
    lit = _rows(table, "lit", grid.v)
    shape = (MONTHS, grid.h, grid.w)
    return FlatSunlight(np.broadcast_to(flux[:, :, None], shape).copy(),
                        np.broadcast_to(lit[:, :, None], shape).copy(), "torus", (0.0,) * MONTHS)


# ---------------------------------------------------------------------------
# The planet's measures
# ---------------------------------------------------------------------------

def spin_hours(cfg):
    """The spin period (hours) a config asks for: the author's, or the
    shape's own equilibrium spin."""
    if cfg.torus_spin_hours:
        return float(cfg.torus_spin_hours)
    major, minor = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)
    return equilibrium_hours(major, minor, cfg.torus_density_gcc, own_tube(cfg))


def own_tube(cfg):
    """The section the ring would take at its own spin, at the config's
    scale: what its equilibrium spin is read from."""
    major, minor = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)
    return tube_shape(major, minor, cfg.torus_density_gcc, 0.0,
                      getattr(cfg, "torus_tube_scale", TUBE_SCALE[2]))


def coriolis_rows(grid, cfg):
    """Twice the spin's component along each row's ground normal, s^-1:
    ``f = 2 Omega n_z`` (``2 Omega sin v`` on a round tube), and its rate
    of change northward along the ground. The tube's top acts as a north
    pole and both equators as equators."""
    omega = 2.0 * math.pi / (spin_hours(cfg) * 3600.0)
    tube = grid.tube
    # Ground km per radian of v: r on a round tube, its perimeter / 2 pi else.
    stretch = tube.perimeter / (2.0 * math.pi)
    return (2.0 * omega * tube.normal(grid.v)[1],
            2.0 * omega / (grid.minor_km * 1000.0 * stretch) * tube.normal_slope(grid.v))


def latitude_deg(v, tube=CIRCLE):
    """The latitude of the ground's normal (degrees): the angle it makes
    with the equatorial plane, ``asin(n_z)`` (``asin(sin v)`` on a round
    tube); both equators are 0, the tube's top 90."""
    return np.degrees(np.arcsin(np.clip(tube.normal(np.asarray(v, dtype=float))[1], -1.0, 1.0)))


def properties(cfg):
    """What the World map's card, the almanac and the workshop read."""
    major, minor = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)
    density = float(cfg.torus_density_gcc)
    equilibrium = equilibrium_hours(major, minor, density, own_tube(cfg))
    hours = float(cfg.torus_spin_hours or 0.0) or equilibrium
    tube = tube_of(cfg)
    profile = gravity_profile(major, minor, density, hours, tube=tube)
    tilt = float(cfg.axial_tilt_deg)
    table = insolation_table(major / minor, tilt, tube=tube)
    flux = float(cfg.stellar_irradiance_wm2)
    annual = table["flux"].mean(axis=0) * flux
    shadow = table["shadow"].mean(axis=0) * hours
    reach = major + minor * tube.x(table["v"])
    mean_sun = float((annual * reach).sum() / reach.sum())
    pole = tube.pole_v

    def at(values, v, axis_v):
        return float(np.interp(v, axis_v, values, period=2.0 * math.pi))

    pv = profile["v"]
    sv = table["v"]
    mass = density * 1e3 * 2.0 * math.pi ** 2 * (major * 1e3) * (minor * 1e3) ** 2
    omega = 2.0 * math.pi / (hours * 3600.0)
    return {
        "major_km": major, "minor_km": minor, "aspect": major / minor,
        "density_gcc": density, "mass_earths": mass / 5.972e24,
        "area_km2": tube.surface_area(major / minor) * minor * minor,
        "outer_circumference_km": 2.0 * math.pi * (major + minor * float(tube.x(0.0))),
        "inner_circumference_km": 2.0 * math.pi * (major + minor * float(tube.x(math.pi))),
        "tube_circumference_km": tube.perimeter * minor,
        "tube": tube_facts(cfg, tube, profile),
        "spin_hours": hours, "equilibrium_hours": equilibrium,
        "author_override": bool(cfg.torus_spin_hours) and abs(hours - equilibrium) > 1e-6 * equilibrium,
        "outer_speed_kms": omega * (major + minor * float(tube.x(0.0))),
        "gravity": {"outer": at(profile["normal"], 0.0, pv), "poles": at(profile["normal"], pole, pv),
                    "inner": at(profile["normal"], math.pi, pv), "mean": profile["mean"],
                    "most": float(profile["normal"].max()),
                    "most_at_deg": abs(float(np.degrees(pv[int(np.argmax(profile["normal"]))])))},
        "sunlight_wm2": {"outer": at(annual, 0.0, sv), "poles": at(annual, pole, sv),
                         "inner": at(annual, math.pi, sv), "mean": mean_sun},
        "inner_shadow_hours": at(shadow, math.pi, sv),
        "tilt_deg": tilt, "star_wm2": flux,
        "year_days": float(cfg.year_length_days),
        "year_earth_days": float(cfg.year_length_days) * hours / 24.0,
        "bead_unstable": major / minor > BEAD_ASPECT,
        "landform": getattr(cfg, "torus_landform", "continental"),
        "physics_note": getattr(cfg, "torus_physics_note", ""),
    }


def tube_facts(cfg, tube, profile):
    """The tube's section as the workshop, the card and the exports read
    it: its size in km (the reach of the outer and inner equators and the
    top from the tube's centre, its width and height), how much wider than
    tall it is, which end is the more pointed (``outward``, toward the
    outer equator, ``inward`` or ``neither``), where the poles of the tube
    lie, the way round, the author's scale, whether a fluid ring this fat
    can stand, the most sideways pull left on the ground (m/s2) and the
    series a picture draws it with."""
    minor = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)[1]
    measures = tube.measures
    outer, inner = measures["outer_curvature"], measures["inner_curvature"]
    point = "neither"
    if abs(outer - inner) > 0.01 * max(outer, inner):
        point = "outward" if outer > inner else "inward"
    aspect = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)
    return {"scale": float(getattr(cfg, "torus_tube_scale", TUBE_SCALE[2])),
            "round": tube.circle, "fluid": aspect[0] / aspect[1] >= A_LEVEL,
            "outer_km": measures["outer"] * minor, "inner_km": measures["inner"] * minor,
            "top_km": measures["top"] * minor, "width_km": measures["width"] * minor,
            "height_km": measures["height"] * minor, "wide_by": measures["wide_by"],
            "point": point, "pole_deg": math.degrees(tube.pole_v),
            "sideways_ms2": float(np.abs(profile["tangent"]).max()),
            "series": tube.series()}


def side_of(v):
    """Which part of the doughnut an angle round the tube is on: the outer
    or inner equator's band, or the tube's top or bottom (``north`` and
    ``south``), each a quarter of the way round."""
    v = (float(v) + math.pi) % (2.0 * math.pi) - math.pi
    if abs(v) <= math.pi / 4:
        return "outer"
    if abs(v) >= 3 * math.pi / 4:
        return "inner"
    return "north" if v > 0 else "south"


def place(cfg, v):
    """A place's doughnut facts at angle ``v`` round the tube: where it is,
    the gravity felt there, its distance from the spin axis, its year's
    mean sunlight and the hours of each day the far side of the ring hides
    the risen sun, on average over the year."""
    major, minor = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)
    hours = spin_hours(cfg)
    tube = tube_of(cfg)
    profile = gravity_profile(major, minor, float(cfg.torus_density_gcc), hours, tube=tube)
    table = insolation_table(major / minor, float(cfg.axial_tilt_deg), tube=tube)
    annual = table["flux"].mean(axis=0) * float(cfg.stellar_irradiance_wm2)
    shadow = table["shadow"].mean(axis=0) * hours
    wrapped = (float(v) + math.pi) % (2.0 * math.pi) - math.pi
    return {"v_deg": round(math.degrees(wrapped), 2),
            "latitude_deg": round(float(latitude_deg(wrapped, tube)), 2),
            "side": side_of(wrapped), "gravity_ms2": round(float(gravity_at_v(profile, wrapped)), 3),
            "axis_km": round(major + minor * float(tube.x(wrapped)), 1),
            "sunlight_wm2": round(float(np.interp(wrapped, table["v"], annual, period=2.0 * math.pi)), 1),
            "shadow_hours": round(float(np.interp(wrapped, table["v"], shadow, period=2.0 * math.pi)), 3),
            "spin_hours": round(hours, 3)}


def day_at(cfg, v, phase, steps=240):
    """One spin's sunlight at angle ``v`` round the tube on a day of the
    year (``phase``, 0 at the northern midwinter): the hours the sun is
    seen, sunrise and sunset in hours from local midnight (None under a
    polar day or night), its height at local noon (degrees, None if it
    stays down or hidden), the hours it is up but behind the ring, and
    the declination (degrees)."""
    major, minor = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)
    aspect = major / minor
    hours = spin_hours(cfg)
    tube = tube_of(cfg)
    dec = declination(float(cfg.axial_tilt_deg), phase)
    angle = 2.0 * math.pi * (np.arange(steps) + 0.5) / steps        # 0 at local midnight
    # The sun at hour angle pi (local noon) is due over the place's meridian.
    sun = np.stack([-math.cos(dec) * np.cos(angle), -math.cos(dec) * np.sin(angle),
                    np.full(steps, math.sin(dec))], axis=-1)
    normals, points = _ground(aspect, np.array([float(v)]), tube)
    normal, point = normals[0], points[0]
    facing = sun @ normal
    up = facing > 0.0
    blocked = np.zeros(steps, dtype=bool)
    if up.any():
        origin = np.broadcast_to(point + 2e-3 * normal, (int(up.sum()), 3))
        blocked[up] = _blocked(aspect, origin, sun[up], tube=tube)
    seen = up & ~blocked
    step_hours = hours / steps
    lit_hours = float(seen.sum()) * step_hours
    rise = set_ = None
    if seen.any() and not seen.all():
        # The longest run of seen steps (round midnight too) is the day.
        doubled = np.concatenate([seen, seen])
        best, start, run = 0, 0, 0
        for index, value in enumerate(doubled):
            run = run + 1 if value else 0
            if run > best:
                best, start = run, index - run + 1
        best = min(best, steps)
        rise = (start % steps) * step_hours
        set_ = ((start + best) % steps) * step_hours
    noon = float(np.degrees(np.arcsin(np.clip(facing[seen].max(), -1.0, 1.0)))) if seen.any() else None
    return {"daylight_hours": round(lit_hours, 3), "sunrise_h": rise, "sunset_h": set_,
            "noon_altitude_deg": None if noon is None else round(noon, 1),
            "shadow_hours": round(float((up & blocked).sum()) * step_hours, 3),
            "declination_deg": round(math.degrees(dec), 2),
            "polar": None if 0 < seen.sum() < steps else ("day" if seen.all() else "night")}


def local_sun(grid, cfg, y_km, phase, hour):
    """The observatory's star relative to the local tube, with day_at's shadow test."""
    angle = math.tau * (hour / spin_hours(cfg) - .5)
    dec = declination(float(cfg.axial_tilt_deg), phase)
    sun = np.array([math.cos(dec) * math.cos(angle), math.cos(dec) * math.sin(angle), math.sin(dec)])
    aspect = grid.torus[0] / grid.torus[1]
    v = math.tau * y_km / grid.height_km
    normals, points = _ground(aspect, np.array([v]), grid.tube)
    normal = normals[0]
    facing = float(sun @ normal)
    north = sun[2] * normal[0] - sun[0] * normal[2]
    visible = facing > 0 and not _blocked(aspect, points + 2e-3 * normals, sun[None, :], tube=grid.tube)[0]
    return dict(altitude_deg=round(math.degrees(math.asin(max(-1., min(1., facing)))), 2),
                azimuth=round(math.atan2(sun[1], north), 6), visible=visible)


def lit_cells(grid, cfg, month, hour, angles=360, *, phase=None):
    """Whether each cell sees the sun at a month (0-11) and an hour of the
    clock of the sheet's west edge (``u = -pi``): the sun's own height
    there, 0 where it is down or behind the ring. Read from each tube
    angle's day at ``angles`` hour angles, so it costs a few rows of rays,
    not one per cell."""
    major, minor = grid.torus
    aspect = major / minor
    hours = spin_hours(cfg)
    if phase is None:
        phase = month_phases()[int(month) % MONTHS]
    dec = declination(float(cfg.axial_tilt_deg), phase)
    v = np.linspace(-math.pi, math.pi, SUN_SAMPLES, endpoint=False) + math.pi / SUN_SAMPLES
    hour_angle = 2.0 * math.pi * (np.arange(angles) + 0.5) / angles
    sun = np.stack([math.cos(dec) * np.cos(hour_angle), math.cos(dec) * np.sin(hour_angle),
                    np.full(angles, math.sin(dec))], axis=-1)
    normal, point = _ground(aspect, v, grid.tube)
    facing = normal @ sun.T                                     # (samples, angles)
    up = facing > 0.0
    blocked = np.zeros_like(up)
    if up.any():
        rows, columns = np.nonzero(up)
        blocked[rows, columns] = _blocked(aspect, point[rows] + 2e-3 * normal[rows], sun[columns],
                                          tube=grid.tube)
    light = np.where(up & ~blocked, facing, 0.0)
    # A cell at u sees the sun at hour angle (clock angle - u).
    u = 2.0 * math.pi * (grid.x_km + grid.width_km / 2.0) / grid.width_km
    clock = 2.0 * math.pi * (float(hour) % hours) / hours
    column = np.floor(((clock - u) % (2.0 * math.pi)) / (2.0 * math.pi) * angles).astype(int) % angles
    row = np.floor(((grid.v + math.pi) % (2.0 * math.pi)) / (2.0 * math.pi) * SUN_SAMPLES).astype(int) % SUN_SAMPLES
    return light[row[:, None], column[None, :]]


# ---------------------------------------------------------------------------
# Terrain
# ---------------------------------------------------------------------------

def shape_continents(score, grid, cfg, coast_noise):
    """Bias the crust before the sea level is chosen, periodic both ways."""
    strength = float(getattr(cfg, "torus_pattern_strength", 0.75))
    landform = getattr(cfg, "torus_landform", "continental")
    if landform == "continental" or not strength:
        return score
    inner = (1.0 - np.cos(grid.v2d)) / 2.0             # 0 on the outer equator, 1 on the inner
    u = 2.0 * math.pi * grid.x2d_km / grid.width_km
    phase = math.tau * ((cfg.seed * 0.618033988749895) % 1)
    if landform == "inner_sea":
        # An ocean all the way round the inner equator, its shore wandering.
        sea = np.clip((inner - 0.62 - 0.12 * coast_noise) / 0.2, 0.0, 1.0)
        return score - 3.0 * strength * sea ** 2
    if landform == "outer_band":
        pattern = -2.4 * np.abs(np.sin(grid.v2d / 2.0) + 0.15 * coast_noise)
    else:  # island chains
        pattern = 1.1 * np.cos(5 * u + phase + 2.0 * coast_noise) * np.cos(2 * grid.v2d + phase) - 0.3
    return (1.0 - 0.8 * strength) * score + strength * pattern


def ruggedness(grid):
    """How much rougher the ground is toward the inner equator: a plate
    drifting there must shrink to (R - r) / (R + r) of its width and folds,
    and one drifting out rifts (Sandberg 2014, Geosphere). Up to half again
    as rough on the inner equator."""
    return 1.0 + 0.5 * np.clip(-np.cos(grid.v2d), 0.0, 1.0)


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------

def _view(width, height, aspect, elevation_deg, tube=CIRCLE):
    """Each pixel's ``(u, v)`` on the torus of section ``tube`` seen from
    ``elevation_deg`` above its equatorial plane (orthographic), with a
    shade, or NaN off it."""
    tilt = math.radians(elevation_deg)
    measures = tube.measures
    half = aspect + measures["outer"]
    top = measures["top"]
    scale = min((width - 12) / (2 * half), (height - 12) / (2 * (half * math.sin(tilt) + top * math.cos(tilt))))
    py, px = np.indices((height, width), dtype=float)
    sx = (px + 0.5 - width / 2) / scale
    sy = (height / 2 - py - 0.5) / scale
    # The camera looks down at ``tilt``: screen up is (0, cos, sin) tipped.
    forward = np.array([0.0, math.cos(tilt), -math.sin(tilt)])
    up = np.array([0.0, math.sin(tilt), math.cos(tilt)])
    right = np.array([1.0, 0.0, 0.0])
    origin = (sx[..., None] * right + sy[..., None] * up) - forward * (2 * half + 2)
    t = np.zeros(sx.shape)
    live = np.ones(sx.shape, dtype=bool)
    hit = np.zeros(sx.shape, dtype=bool)
    for _ in range(140 if tube.circle else int(math.ceil(140 / tube.lipschitz))):
        p = origin + t[..., None] * forward
        d = tube.distance_bound(aspect, p)
        touched = live & (d < 1e-3)
        hit |= touched
        live &= ~touched & (t < 4 * half + 6)
        if not live.any():
            break
        t = np.where(live, t + np.maximum(d, 5e-4), t)
    p = origin + t[..., None] * forward
    u = np.arctan2(p[..., 1], p[..., 0])
    ring = np.hypot(p[..., 0], p[..., 1])
    v = tube.v_of_theta(np.arctan2(p[..., 2], ring - aspect))
    across, rise = tube.normal(v)
    normal = np.stack([across * np.cos(u), across * np.sin(u), rise], axis=-1)
    light = np.array([-0.45, -0.35, 0.82])
    light = light / np.linalg.norm(light)
    shade = np.where(hit, 0.32 + 0.68 * np.clip(normal @ light, 0.0, 1.0), np.nan)
    return np.where(hit, u, np.nan), np.where(hit, v, np.nan), shade


def portrait(relief, cfg, size=(600, 340), elevation_deg=34.0):
    """The doughnut seen from above its equatorial plane, wearing the
    unrolled map (``relief``): the strip's columns round the ring, its rows
    round the tube, the outer equator its middle row."""
    from PIL import Image
    major, minor = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)
    texture = np.asarray(relief.convert("RGB"))
    rows, columns = texture.shape[:2]
    width, height = size
    u, v, shade = _view(width, height, major / minor, elevation_deg, tube_of(cfg))
    on = np.isfinite(u)
    col = ((np.nan_to_num(u) / (2 * math.pi) + 0.5) * columns).astype(int) % columns
    row = ((0.5 - np.nan_to_num(v) / (2 * math.pi)) * rows).astype(int) % rows
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    ink = texture[row, col] * np.nan_to_num(shade)[..., None]
    rgba[on, :3] = np.clip(ink[on], 0, 255).astype(np.uint8)
    rgba[on, 3] = 255
    return Image.fromarray(rgba)


def candidate(request):
    """Draw a doughnut candidate from its normalized workshop request."""
    from .flat_workshop import candidate as draw_candidate
    return draw_candidate(request)
