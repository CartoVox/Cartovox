"""Maps of the world's moons and of the other planets in its system.

Every moon authored in Sky & planet (world/sky_observatory.py), the
dominant moon of the world's own settings, the sibling planets of the
orrery (world/planetary_system.py), and, for a world that is itself a moon
(world/exomoon.py), its giant host and that giant's other moons, can be
mapped on request. Nothing here is read by a build: the maps are drawn
from the world's seed, the body's identity and its physical numbers, kept
under ``.body-maps-cache/<body>/`` keyed by those numbers and by the
author's choices (``body_maps.json``), and drawn again whenever either
changes.

What kind of surface a body has is read from its physics, in this order
(sources and numbers: docs/scientific-evidence/body-maps-2026-12-05/):

* **Giant** when it is larger than two Earth radii or heavier than ten
  Earths -- past the radius gap no rocky planet keeps its size (Fulton et
  al. 2017) -- and always for the giant host of a moon world. Below 0.15
  Jupiter masses it is an ice giant.
* **Volcanic** when the tide its host raises heats it by more than
  0.3 W/m^2, over three times Earth's own heat flow: lava and sulfur then
  bury craters faster than they form, as on Io (Segatz et al. 1988;
  Veeder et al. 1994). The heat is world/exomoon.py's Segatz formula. A
  moon's orbit is circular in the sky setup, so its eccentricity is the one
  a mean-motion resonance with a neighbour forces (Io, Europa and
  Enceladus keep ~0.01 that way) or a tidally damped 0.001 without one.
* **Air** follows the "cosmic shoreline" of Zahnle & Catling (2017): a body
  keeps an atmosphere when the fourth power of its escape speed outweighs
  the sunlight it gets. Thick air under more than 1.06 times Earth's
  sunlight runs away into a cloud-wrapped greenhouse (Kopparapu et al.
  2013); under it, a temperate world of seas and land; cold enough to be
  hazy, a Titan; and colder than 60 K its nitrogen freezes out onto the
  ground.
* **Icy** beyond the ice line, where sunlight warms it to less than 150 K.
* **Dusty desert** for thin air: near the shoreline, as Mars is.
* **Airless rock** otherwise.

The author may choose another type, and the crater age, crater density,
mare share and ice share, and roll the seed again.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .orbit import AU_KM, EARTH_GRAVITY_MS2, EARTH_RADIUS_KM, LUNAR_MASS_EARTH
from .ui_text import Text

VERSION = 1
#: The author's choices for each body; a world file the build never reads.
FILE = 'body_maps.json'
#: Built maps, one folder per body (world/storage.py CACHE_DIRS).
CACHE_DIR = '.body-maps-cache'
#: The equirectangular maps' size, and the disc's.
WIDTH, HEIGHT = 1024, 512
DISC_PIXELS = 512
TYPES = ('airless', 'icy', 'volcanic', 'desert', 'cloudy', 'temperate', 'giant')
FILES = ('map', 'disc', 'height', 'radar', 'svg', 'geojson')

G = 6.67430e-11
EARTH_MASS_KG = 5.9722e24
JUPITER_MASS_EARTH = 317.828

#: Zahnle & Catling (2017): the escape speed whose fourth power balances
#: Earth's sunlight on their shoreline, fitted so Mars (thin air) and
#: Ganymede (none) sit on it and Titan above it.
SHORELINE_KMS = 6.2
#: Shoreline ratios: below THIN no air, at THICK and above a thick one.
THIN_AIR = 0.8
THICK_AIR = 2.5
#: Kopparapu et al. (2013): the runaway-greenhouse limit, Earth sunlights.
RUNAWAY_SUNLIGHT = 1.06
#: Water ice is stable below this (the ice line), and nitrogen freezes out
#: of an atmosphere below the second (Triton, Pluto).
ICE_LINE_K = 150.0
FROST_OUT_K = 60.0
#: Tidal heat flow past which the surface is volcanic, W/m^2, and an icy
#: body's that keeps its ice cracking and young.
VOLCANIC_HEAT = 0.3
ACTIVE_ICE_HEAT = 0.01
#: An Earth-like rocky moon's k2/Q (world/exomoon.py).
MOON_K2_OVER_Q = 0.003
#: Eccentricities: forced by a resonance, and tidally damped without one.
RESONANT_E = 0.01
DAMPED_E = 0.001
#: The age of the system's bodies, for tidal locking, Gyr.
SYSTEM_AGE_GYR = 4.5
#: Giants and the radius gap (Fulton et al. 2017), Earth radii and masses.
GIANT_RADIUS_EARTH = 2.0
GIANT_MASS_EARTH = 10.0
ICE_GIANT_MASS_EARTH = 0.15 * JUPITER_MASS_EARTH
#: Head et al. (2010): 5,185 lunar craters 20 km and wider on 3.79e7 km^2,
#: as N(>D) = K D^-2 per km^2 -- the Moon's crater density at equilibrium.
SATURATION_K = 0.0547
SFD_SLOPE = 2.0
#: The age past which a surface's craters are at equilibrium, Gyr.
SATURATION_AGE_GYR = 3.9
#: Pike (1980): the simple-to-complex transition, an Earth-gravity 3 km
#: scaled as one over gravity (Moon 18 km, Mars and Mercury 8 km); ice
#: makes it about eight times smaller (Schenk 2002).
TRANSITION_EARTH_KM = 3.0
ICE_TRANSITION = 0.12
#: Morphology steps as multiples of the transition diameter: central-peak
#: craters up to PEAK_RING, peak-ring basins to MULTI_RING, multi-ring
#: basins beyond (Moon: 18, 180 and 360 km; Mercury's peak rings from ~80).
PEAK_RING = 10.0
MULTI_RING = 20.0
#: Pike (1977): simple crater depth and rim height over diameter; complex
#: craters deepen as the 0.3 power and their rims as the 0.4 power past
#: the transition (world/craters.py uses the same laws).
SIMPLE_DEPTH = 0.2
SIMPLE_RIM = 0.036
#: Rays fade from the youngest craters in about a billion years (Werner &
#: Medvedev 2010); fresh ejecta matures faster.
RAY_GYR = 1.1
FRESH_GYR = 0.4
#: Lunar maria: 17% of the surface (Head 1976), mostly flooded 3.8-3.1 Gyr.
MARE_SHARE = 0.17
MARE_AGE_GYR = 3.5
#: Radebaugh et al. (2001): Io's 417 paterae, mean 41 km; Schenk et al.
#: (2001): its ~115 mountains, mean 6.3 km high.
IO_AREA_KM2 = 4.17e7
IO_PATERAE = 417
IO_MOUNTAINS = 115
IO_GRAVITY = 1.796
#: Pele's red ring is some 1,200 km across on Io.
PELE_RING_KM = 600.0
#: A giant's typical jet speed, m/s, and the rotation a sibling giant is
#: given (it has no authored day).
JET_SPEED = {'gas': 100.0, 'ice': 300.0}
GIANT_DAY_HOURS = (9.5, 17.0)


# ---------------------------------------------------------------------------
# The bodies of the system
# ---------------------------------------------------------------------------

def _stable(*parts) -> int:
    return int.from_bytes(hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).digest()[:8], 'big')


def planet_mass_earth(radius_earth: float) -> float:
    """A sibling planet's mass from its radius (Chen & Kipping 2017): rocky
    as R = M^0.279, Neptunian as R ~ M^0.589, and a giant past 11 radii
    weighs about a Jupiter whatever its size."""
    r = max(float(radius_earth), 1e-3)
    if r < 1.23:
        return r ** (1.0 / 0.279)
    if r < 11.0:
        return 2.04 * (r / 1.23) ** (1.0 / 0.589)
    return JUPITER_MASS_EARTH


def _period_days(host_mass_earth: float, mass_earth: float, distance_km: float) -> float:
    mu = G * (host_mass_earth + mass_earth) * EARTH_MASS_KG
    return 2.0 * math.pi * math.sqrt((distance_km * 1000.0) ** 3 / mu) / 86400.0


def lock_time_gyr(host_mass_earth: float, mass_earth: float, radius_km: float,
                  distance_km: float, k2_over_q: float = MOON_K2_OVER_Q) -> float:
    """How long the host's tide takes to lock a moon's spin (Gladman et al.
    1996): ``w a^6 I Q / (3 G M^2 k2 R^5)`` from a 12-hour day, I = 0.4 m R^2."""
    m = mass_earth * EARTH_MASS_KG
    radius = radius_km * 1000.0
    a = distance_km * 1000.0
    spin = 2.0 * math.pi / (12.0 * 3600.0)
    inertia = 0.4 * m * radius ** 2
    host = host_mass_earth * EARTH_MASS_KG
    seconds = spin * a ** 6 * inertia / (3.0 * G * host ** 2 * k2_over_q * radius ** 5)
    return seconds / 3.15576e16


def tidal_heat_wm2(host_mass_earth: float, radius_km: float, distance_km: float,
                   eccentricity: float, period_days: float) -> float:
    from .exomoon import tidal_heating_wm2
    return tidal_heating_wm2(host_mass_earth, radius_km, distance_km, eccentricity,
                             period_days, MOON_K2_OVER_Q)


def _resonances(rows: List[Dict[str, Any]]) -> Dict[int, str]:
    """Moons whose periods sit within 3% of 2:1 or 3:2 of a neighbour's, by
    index, with the neighbour's name: a resonance keeps both orbits
    stretched, as Io's, Europa's and Ganymede's are."""
    found: Dict[int, str] = {}
    for i, a in enumerate(rows):
        for j, b in enumerate(rows):
            if i == j or not a['period_days'] or not b['period_days']:
                continue
            ratio = b['period_days'] / a['period_days']
            if any(abs(ratio - target) / target < 0.03 for target in (2.0, 1.5)):
                found.setdefault(i, b['name'])
                found.setdefault(j, a['name'])
    return found


def _equilibrium_k(insolation: float, albedo: float) -> float:
    """Equilibrium temperature: Earth's 278.6 K for a black body at 1 AU."""
    return 278.6 * max(insolation, 1e-9) ** 0.25 * max(1.0 - min(albedo, 0.95), 0.05) ** 0.25


def _physics(row: Dict[str, Any], *, insolation: float, distance_au: float) -> Dict[str, Any]:
    mass = max(float(row['mass_earth']), 1e-12)
    radius = max(float(row['radius_km']), 1.0)
    gravity = G * mass * EARTH_MASS_KG / (radius * 1000.0) ** 2
    escape = math.sqrt(2.0 * G * mass * EARTH_MASS_KG / (radius * 1000.0)) / 1000.0
    albedo = float(row.get('albedo', 0.3))
    out = dict(row, mass_earth=mass, radius_km=radius, gravity_ms2=gravity, escape_kms=escape,
               star_distance_au=distance_au, insolation=insolation,
               t_eq_k=_equilibrium_k(insolation, albedo),
               shoreline=(escape / SHORELINE_KMS) ** 4 / max(insolation, 1e-9))
    return out


def catalogue(world_dir) -> Tuple[Any, List[Dict[str, Any]]]:
    """The saved world's config and every body that can be mapped, each with
    its identity and physical numbers."""
    from .planetary_system import system_luminosity
    from .sky_observatory import _saved_sky
    cfg, setup = _saved_sky(world_dir)
    luminosity = float(system_luminosity(cfg))
    home_au = max(float(cfg.orbital_distance_au), 1e-3)
    home_light = luminosity / home_au ** 2
    world_mass = cfg.gravity / EARTH_GRAVITY_MS2 * (cfg.radius_km / EARTH_RADIUS_KM) ** 2
    world = {'name': 'This world', 'mass_earth': world_mass, 'radius_km': float(cfg.radius_km)}

    def moons_of(host, rows, prefix, first=None):
        listed = []
        if first:
            listed.append(first)
        for index, row in enumerate(rows):
            listed.append({'id': f'{prefix}-{index + 1}', 'name': row['name'],
                           'mass_earth': row['mass_lunar'] * LUNAR_MASS_EARTH,
                           'radius_km': row['radius_km'], 'albedo': row['albedo'],
                           'orbit_km': row['distance_km']})
        for row in listed:
            row.update(role='moon' if prefix == 'moon' else 'host_moon', host=dict(host))
            row['period_days'] = (_period_days(host['mass_earth'], row['mass_earth'], row['orbit_km'])
                                  if row['orbit_km'] > host['radius_km'] else 0.0)
        resonant = _resonances(listed)
        for index, row in enumerate(listed):
            row['resonance'] = resonant.get(index)
            row['eccentricity'] = RESONANT_E if index in resonant else DAMPED_E
            touching = row['orbit_km'] <= host['radius_km'] + row['radius_km']
            row['tidal_heat_wm2'] = 0.0 if touching or not row['period_days'] else tidal_heat_wm2(
                host['mass_earth'], row['radius_km'], row['orbit_km'], row['eccentricity'],
                row['period_days'])
            row['lock_gyr'] = (math.inf if touching else
                               lock_time_gyr(host['mass_earth'], row['mass_earth'], row['radius_km'],
                                             row['orbit_km']))
            row['locked'] = row['lock_gyr'] < SYSTEM_AGE_GYR
        return listed

    bodies: List[Dict[str, Any]] = []
    primary = None
    # A flat world is built with no orbit and no moon of its own
    # (world/flat_almanac.py): only the moons and planets its author added
    # in the Sky setup are mapped there.
    flat = cfg.world_shape == 'flat'
    if float(cfg.moon_mass_lunar) > 0 and not flat:
        primary = {'id': 'moon', 'name': 'Dominant moon',
                   'mass_earth': float(cfg.moon_mass_lunar) * LUNAR_MASS_EARTH,
                   'radius_km': float(setup['primary_radius_km']), 'albedo': 0.12,
                   'orbit_km': float(cfg.moon_distance_km)}
    for row in moons_of(world, setup['moons'], 'moon', primary):
        bodies.append(_physics(row, insolation=home_light, distance_au=home_au))
    from .exomoon import enabled
    if enabled(cfg) and not flat:
        from .exomoon import HOST_BOND_ALBEDO, HOST_DAY_HOURS, _Orbit, host_kind
        orbit = _Orbit(cfg)
        host = {'name': 'Giant host', 'mass_earth': orbit.host_mass, 'radius_km': orbit.host_radius_km}
        bodies.append(_physics({'id': 'host', 'name': 'Giant host', 'role': 'host',
                                'mass_earth': orbit.host_mass, 'radius_km': orbit.host_radius_km,
                                'albedo': HOST_BOND_ALBEDO, 'rotation_hours': HOST_DAY_HOURS,
                                'host_kind': host_kind(orbit.host_mass_jupiter),
                                'internal_k': float(orbit.host_temperature_k), 'locked': False},
                               insolation=home_light, distance_au=home_au))
        for row in moons_of(host, setup['host_moons'], 'host-moon'):
            bodies.append(_physics(row, insolation=home_light, distance_au=home_au))
    for index, row in enumerate(setup['planets']):
        au = max(float(row['distance_au']), 1e-3)
        bodies.append(_physics({'id': f'planet-{index + 1}', 'name': row['name'], 'role': 'planet',
                                'mass_earth': planet_mass_earth(row['radius_earth']),
                                'radius_km': float(row['radius_earth']) * EARTH_RADIUS_KM,
                                'albedo': float(row['albedo']), 'locked': False,
                                'colour': row.get('colour')},
                               insolation=luminosity / au ** 2, distance_au=au))
    return cfg, bodies


def auto_type(body: Mapping[str, Any]) -> str:
    """The surface a body's physics gives it (the module's docstring)."""
    radius_earth = body['radius_km'] / EARTH_RADIUS_KM
    if body.get('role') == 'host' or radius_earth >= GIANT_RADIUS_EARTH \
            or body['mass_earth'] >= GIANT_MASS_EARTH:
        return 'giant'
    if body.get('tidal_heat_wm2', 0.0) >= VOLCANIC_HEAT:
        return 'volcanic'
    if body['shoreline'] >= THICK_AIR and body['t_eq_k'] >= FROST_OUT_K:
        if body['insolation'] > RUNAWAY_SUNLIGHT or body['t_eq_k'] < ICE_LINE_K:
            return 'cloudy'
        return 'temperate'
    if body['t_eq_k'] < ICE_LINE_K:
        return 'icy'
    if body['shoreline'] >= THIN_AIR:
        return 'desert'
    return 'airless'


# ---------------------------------------------------------------------------
# The author's choices
# ---------------------------------------------------------------------------

#: name: (low, high) for the numbers an author may set on a body.
CHOICES = {'crater_age_gyr': (0.0, 4.5), 'crater_density': (0.0, 3.0),
           'mare_share': (0.0, 0.6), 'ice_share': (0.0, 1.0), 'seed': (0, 999_999)}


def clean_choices(value: Any) -> Dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError(Text('A body map’s choices must be an object'))
    unknown = set(value) - set(CHOICES) - {'type', 'near_side'}
    if unknown:
        raise ValueError(Text('Unknown body map choice: {name}', name=sorted(unknown)[0]))
    out: Dict[str, Any] = {}
    kind = value.get('type')
    if kind not in (None, '', 'auto'):
        if kind not in TYPES:
            raise ValueError(Text('Unknown body type'))
        out['type'] = kind
    if value.get('near_side') is not None:
        if not isinstance(value['near_side'], bool):
            raise ValueError(Text('Near-side maria is on or off'))
        out['near_side'] = value['near_side']
    for name, (low, high) in CHOICES.items():
        given = value.get(name)
        if given is None or given == '':
            continue
        if isinstance(given, bool):
            raise ValueError(Text('{name} must be a number', name=name))
        try:
            number = float(given)
        except (TypeError, ValueError):
            raise ValueError(Text('{name} must be a number', name=name)) from None
        if not math.isfinite(number) or not low <= number <= high:
            raise ValueError(Text('{name} must be between {low} and {high}', name=name, low=low, high=high))
        out[name] = int(number) if name == 'seed' else number
    return out


def load_choices(world_dir) -> Dict[str, Dict[str, Any]]:
    path = Path(world_dir) / FILE
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    bodies = data.get('bodies') if isinstance(data, Mapping) else None
    return {str(key): clean_choices(row) for key, row in (bodies or {}).items()}


def save_choices(world_dir, body_id: str, choices: Any) -> Dict[str, Any]:
    from .manifest import atomic_write_json
    _cfg, bodies = catalogue(world_dir)
    if body_id not in {row['id'] for row in bodies}:
        raise LookupError(Text('No such body in this world’s sky'))
    every = load_choices(world_dir)
    cleaned = clean_choices(choices)
    if cleaned:
        every[body_id] = cleaned
    else:
        every.pop(body_id, None)
    atomic_write_json(str(Path(world_dir) / FILE), {'schema_version': VERSION, 'bodies': every})
    return cleaned


# ---------------------------------------------------------------------------
# The sphere and its noise
# ---------------------------------------------------------------------------

class Sphere:
    """An equirectangular grid over a body of radius ``radius_km``."""

    def __init__(self, radius_km: float, width: int = WIDTH, height: int = HEIGHT):
        self.radius = float(radius_km)
        self.width, self.height = width, height
        self.lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
        self.lon = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
        self.phi = np.deg2rad(self.lat)
        self.lam = np.deg2rad(self.lon)
        self.sin_phi, self.cos_phi = np.sin(self.phi), np.cos(self.phi)
        cos_lam, sin_lam = np.cos(self.lam), np.sin(self.lam)
        self.xyz = np.stack(np.broadcast_arrays(self.cos_phi[:, None] * cos_lam[None, :],
                                                self.cos_phi[:, None] * sin_lam[None, :],
                                                self.sin_phi[:, None]), axis=-1).astype(np.float32)
        self.weight = np.broadcast_to(self.cos_phi[:, None], (height, width))
        self.km_px = 2.0 * math.pi * self.radius / width

    def share(self, mask) -> float:
        return float((self.weight * mask).sum() / self.weight.sum())

    def window(self, lat0: float, lon0: float, reach_rad: float):
        """The rows and columns within ``reach_rad`` of a point, and the
        great-circle distance (radians) and bearing to each of them."""
        reach = math.degrees(reach_rad)
        top = int(max(0, math.floor((90.0 - (lat0 + reach)) / 180.0 * self.height)))
        bottom = int(min(self.height, math.ceil((90.0 - (lat0 - reach)) / 180.0 * self.height) + 1))
        edge = abs(lat0) + reach
        if edge >= 89.0:
            cols = np.arange(self.width)
        else:
            half = reach / max(math.cos(math.radians(edge)), 1e-3)
            if half >= 180.0:
                cols = np.arange(self.width)
            else:
                first = math.floor((lon0 - half + 180.0) / 360.0 * self.width)
                last = math.ceil((lon0 + half + 180.0) / 360.0 * self.width)
                cols = np.arange(first, last + 1) % self.width
        rows = slice(top, bottom)
        p0, l0 = math.radians(lat0), math.radians(lon0)
        sp, cp = self.sin_phi[rows, None], self.cos_phi[rows, None]
        dl = self.lam[None, cols] - l0
        cos_d = math.sin(p0) * sp + math.cos(p0) * cp * np.cos(dl)
        dist = np.arccos(np.clip(cos_d, -1.0, 1.0))
        bearing = np.arctan2(np.sin(dl) * cp, math.cos(p0) * sp - math.sin(p0) * cp * np.cos(dl))
        return rows, cols, dist, bearing

    def blur(self, field, sigma_px: float):
        """A Gaussian blur that wraps round the longitudes."""
        import cv2
        pad = int(3 * sigma_px) + 1
        padded = np.pad(np.asarray(field, dtype=np.float32), ((pad, pad), (pad, pad)),
                        mode='wrap')
        padded[:pad] = padded[pad:2 * pad][::-1]
        padded[-pad:] = padded[-2 * pad:-pad][::-1]
        out = cv2.GaussianBlur(padded, (0, 0), sigma_px)
        return out[pad:-pad, pad:-pad]

    def random_points(self, rng, count: int):
        lat = np.degrees(np.arcsin(rng.uniform(-1.0, 1.0, count)))
        lon = rng.uniform(-180.0, 180.0, count)
        return lat, lon

    def pixel(self, lat: float, lon: float) -> Tuple[int, int]:
        row = int(np.clip((90.0 - lat) / 180.0 * self.height, 0, self.height - 1))
        col = int(((lon + 180.0) / 360.0 * self.width)) % self.width
        return row, col


def _hash01(ix, iy, iz, seed: int):
    h = (ix.astype(np.uint64) * np.uint64(73856093)) ^ (iy.astype(np.uint64) * np.uint64(19349663)) \
        ^ (iz.astype(np.uint64) * np.uint64(83492791)) ^ np.uint64(seed & 0xFFFFFFFF)
    h ^= h >> np.uint64(13)
    h *= np.uint64(0x5BD1E9955BD1E995)
    h ^= h >> np.uint64(15)
    return (h & np.uint64(0xFFFFFF)).astype(np.float32) / np.float32(0xFFFFFF)


def _value_noise(points, seed: int):
    cell = np.floor(points)
    frac = points - cell
    smooth = frac * frac * (3.0 - 2.0 * frac)
    base = cell.astype(np.int64) + (1 << 20)
    total = np.zeros(points.shape[:-1], dtype=np.float32)
    for dx in (0, 1):
        wx = smooth[..., 0] if dx else 1.0 - smooth[..., 0]
        for dy in (0, 1):
            wy = smooth[..., 1] if dy else 1.0 - smooth[..., 1]
            for dz in (0, 1):
                wz = smooth[..., 2] if dz else 1.0 - smooth[..., 2]
                total += wx * wy * wz * _hash01(base[..., 0] + dx, base[..., 1] + dy,
                                                base[..., 2] + dz, seed)
    return total


def fbm(sphere: Sphere, seed: int, frequency: float, octaves: int = 5, gain: float = 0.5,
        stretch=(1.0, 1.0, 1.0)):
    """Fractal value noise on the sphere, mean about 0 and range about ±1,
    worked out at half the grid and enlarged."""
    import cv2
    half = sphere.xyz[::2, ::2] * np.asarray(stretch, dtype=np.float32)
    total = np.zeros(half.shape[:-1], dtype=np.float32)
    amplitude, norm = 1.0, 0.0
    for octave in range(octaves):
        total += amplitude * (2.0 * _value_noise(half * frequency * 2 ** octave, seed + 7919 * octave) - 1.0)
        norm += amplitude
        amplitude *= gain
    total /= norm
    return cv2.resize(total, (sphere.width, sphere.height), interpolation=cv2.INTER_LINEAR)


def _smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


# ---------------------------------------------------------------------------
# Craters
# ---------------------------------------------------------------------------

def chronology(age_gyr):
    """Neukum's lunar chronology, N(1 km) per km^2 after ``age_gyr``
    (world/impact_history.py)."""
    from .impact_history import chronology as neukum
    return neukum(age_gyr)


_AGES = np.linspace(0.0, 4.6, 461)
_CHRON = chronology(_AGES)


def chronology_age(production):
    return np.interp(production, _CHRON, _AGES)


def transition_km(gravity_ms2: float, icy: bool = False) -> float:
    """The simple-to-complex crater transition diameter (Pike 1980; Schenk
    2002 for ice)."""
    value = TRANSITION_EARTH_KM * EARTH_GRAVITY_MS2 / max(gravity_ms2, 1e-3)
    return float(np.clip(value * (ICE_TRANSITION if icy else 1.0), 0.5, 1e5))


def morphology(diameter_km: float, transition: float) -> str:
    ratio = diameter_km / transition
    if ratio < 1.0:
        return 'simple'
    if ratio < PEAK_RING:
        return 'central_peak'
    if ratio < MULTI_RING:
        return 'peak_ring'
    return 'multi_ring'


def crater_density(age_gyr: float, density: float = 1.0) -> float:
    """K in N(>D) = K D^-2 for a surface ``age_gyr`` old: the Moon's
    equilibrium density, less for a surface younger than the equilibrium
    age by Neukum's chronology."""
    share = min(1.0, float(chronology(age_gyr) / chronology(SATURATION_AGE_GYR)))
    return SATURATION_K * float(density) * share


def crater_population(rng, sphere: Sphere, *, age_gyr: float, density: float = 1.0,
                      air_cutoff_km: float = 0.0, max_count: int = 4000,
                      smallest_px: float = 2.5) -> Dict[str, np.ndarray]:
    """Craters drawn from the power law N(>D) = K D^-2 between the smallest
    the map can show and 1.4 body radii, placed evenly over the sphere,
    with ages from the chronology over the production that survives at
    equilibrium. Air thins the small ones (world/impact_history.py)."""
    from .impact_history import air_survival
    area = 4.0 * math.pi * sphere.radius ** 2
    k = crater_density(age_gyr, density)
    largest = 1.4 * sphere.radius
    smallest = smallest_px * sphere.km_px
    empty = {key: np.zeros(0) for key in ('lat', 'lon', 'diameter', 'age')}
    if k <= 0.0 or smallest >= largest:
        return empty
    expected = k * area * (smallest ** -SFD_SLOPE - largest ** -SFD_SLOPE)
    if expected > max_count:
        smallest = (max_count / (k * area) + largest ** -SFD_SLOPE) ** (-1.0 / SFD_SLOPE)
        expected = float(max_count)
    count = int(rng.poisson(expected))
    if count == 0:
        return empty
    u = rng.random(count)
    diameter = (smallest ** -SFD_SLOPE - u * (smallest ** -SFD_SLOPE - largest ** -SFD_SLOPE)) \
        ** (-1.0 / SFD_SLOPE)
    lat, lon = sphere.random_points(rng, count)
    kept = rng.random(count) < air_survival(diameter, air_cutoff_km)
    produced = min(float(chronology(age_gyr)), float(chronology(SATURATION_AGE_GYR)))
    age = np.minimum(chronology_age(rng.random(count) * produced), age_gyr)
    rows = {'lat': lat[kept], 'lon': lon[kept], 'diameter': diameter[kept], 'age': age[kept]}
    order = np.argsort(-rows['age'], kind='stable')
    return {key: value[order] for key, value in rows.items()}


def measured_slope(diameter_km, smallest: float) -> float:
    """The cumulative power-law slope of a crater list above ``smallest``,
    by maximum likelihood (Clauset, Shalizi & Newman 2009)."""
    d = np.asarray(diameter_km, dtype=float)
    d = d[d >= smallest]
    return float(len(d) / np.log(d / smallest).sum()) if len(d) else 0.0


def crater_profile(x, morph: str, depth: float, rim: float):
    """Height (m) at ``x`` rim radii from a fresh crater's centre: Pike's
    bowl, a flat floor with a central peak, a peak ring at half the rim,
    or a relaxed multi-ring basin with rings at sqrt(2) spacing (Pike &
    Spudis 1987); ejecta thins as the cube of distance outside the rim
    (McGetchin et al. 1973)."""
    inside = x < 1.0
    h = np.where(inside, 0.0, rim * np.clip(x, 1.0, None) ** -3.0 * (1.0 - _smoothstep((x - 2.0) / 1.0)))
    if morph == 'simple':
        bowl = -depth + (depth + rim) * x * x
    else:
        floor = 0.4 if morph == 'multi_ring' else 0.5
        bowl = -depth + (depth + rim) * _smoothstep((x - floor) / (1.0 - floor))
        if morph == 'central_peak':
            bowl = bowl + 0.5 * depth * np.clip(1.0 - x / 0.2, 0.0, None) ** 2
        elif morph == 'peak_ring':
            bowl = bowl + 0.35 * depth * np.exp(-((x - 0.5) / 0.06) ** 2)
        else:
            bowl = bowl + 0.25 * depth * (np.exp(-((x - 0.5) / 0.05) ** 2)
                                          + np.exp(-((x - 0.71) / 0.05) ** 2))
            h = h + 0.25 * rim * np.exp(-((x - 1.41) / 0.08) ** 2)
    return np.where(inside, bowl, h)


def crater_shape(diameter_km: float, transition: float, gravity_ms2: float):
    """Depth and rim height, metres, for a fresh crater (Pike 1977, with
    the complex law of world/craters.py), and its morphology."""
    morph = morphology(diameter_km, transition)
    d_km = diameter_km
    if morph == 'simple':
        depth = SIMPLE_DEPTH * d_km * 1000.0
        rim = SIMPLE_RIM * d_km * 1000.0
    else:
        depth = SIMPLE_DEPTH * transition * 1000.0 * (d_km / transition) ** 0.3
        rim = SIMPLE_RIM * transition * 1000.0 * (d_km / transition) ** 0.4
    ceiling = 7000.0 * math.sqrt(1.62 / max(gravity_ms2, 0.05))
    depth = min(depth, ceiling)
    if morph == 'multi_ring':
        depth *= 0.6
    return morph, depth, min(rim, 0.4 * depth)


def stamp_craters(sphere: Sphere, height, bright, craters, *, transition: float, gravity_ms2: float,
                  surface_age: float, rays: bool = True, ray_bright=None, seed: int = 0):
    """Press each crater into the height (m) and brightness fields, oldest
    first: a younger crater erases what was under its floor, older ones are
    subdued by the impacts since, young ones keep bright ejecta, and those
    younger than about a billion years keep their rays."""
    rng = np.random.default_rng([seed, len(craters['diameter'])])
    for lat, lon, diameter, age in zip(craters['lat'], craters['lon'], craters['diameter'], craters['age']):
        morph, depth, rim = crater_shape(float(diameter), transition, gravity_ms2)
        radius = 0.5 * float(diameter) / sphere.radius
        rows, cols, dist, bearing = sphere.window(float(lat), float(lon), min(3.0 * radius, math.pi))
        x = dist / radius
        subdued = 1.0 - 0.55 * (float(age) / max(surface_age, 4.5)) ** 1.5
        profile = crater_profile(x, morph, depth, rim) * subdued
        erase = 0.85 * (1.0 - _smoothstep((x - 0.85) / 0.35))
        patch = height[rows, cols]
        height[rows, cols] = patch * (1.0 - erase) + profile
        fresh = math.exp(-float(age) / FRESH_GYR)
        if fresh > 0.02:
            glow = fresh * 0.35 * np.where(x < 1.0, 0.6, np.clip(x, 1.0, None) ** -2.0) * (x < 2.5)
            bright[rows, cols] = bright[rows, cols] + glow
        if rays and float(age) < RAY_GYR and float(diameter) >= 3.0 * sphere.km_px:
            strength = math.exp(-float(age) / 0.35)
            reach = min(12.0 * radius, 0.9 * math.pi)
            rows, cols, dist, bearing = sphere.window(float(lat), float(lon), reach)
            x = dist / radius
            count = int(rng.integers(8, 18))
            angles = rng.uniform(-math.pi, math.pi, count)
            lengths = rng.uniform(4.0, 12.0, count)
            streak = np.zeros_like(x)
            for angle, length in zip(angles, lengths):
                off = (bearing - angle + math.pi) % (2.0 * math.pi) - math.pi
                lateral = off * np.maximum(x, 1.0)
                streak = np.maximum(streak, np.exp(-(lateral / 0.35) ** 2)
                                    * (1.0 - _smoothstep((x - 0.7 * length) / (0.3 * length))))
            streak *= (x > 1.0) * np.clip(x, 1.0, None) ** -0.8 * 0.45 * strength
            target = bright if ray_bright is None else ray_bright
            target[rows, cols] = target[rows, cols] + streak


def ages_of(craters, younger: bool, cut: float):
    keep = craters['age'] < cut if younger else craters['age'] >= cut
    return {key: value[keep] for key, value in craters.items()}


# ---------------------------------------------------------------------------
# The surfaces
# ---------------------------------------------------------------------------

def _mix(a, b, t):
    t = np.asarray(t, dtype=np.float32)[..., None]
    return np.asarray(a, dtype=np.float32) * (1.0 - t) + np.asarray(b, dtype=np.float32) * t


def _rgb(hex_or_tuple):
    if isinstance(hex_or_tuple, str):
        value = hex_or_tuple.lstrip('#')
        return np.array([int(value[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32) / 255.0
    return np.asarray(hex_or_tuple, dtype=np.float32) / 255.0


def _hex(colour) -> str:
    c = np.clip(np.asarray(colour) * 255.0, 0, 255).astype(int)
    return '#%02x%02x%02x' % tuple(int(v) for v in c)


class Surface:
    """What one generator returns: the colour (0..1), the height in metres,
    the named features, its legend and anything said about it."""

    def __init__(self, colour, height, features, legend, facts=None, radar=None):
        self.colour = colour
        self.height = height
        self.features = features
        self.legend = legend
        self.facts = facts or {}
        self.radar = radar


def _largest_craters(craters, transition: float, count: int, smallest_km: float):
    order = np.argsort(-craters['diameter'], kind='stable')
    out = []
    for index in order[:count]:
        d = float(craters['diameter'][index])
        if d < smallest_km:
            break
        out.append({'kind': 'basin' if morphology(d, transition) == 'multi_ring' else 'crater',
                    'lat': round(float(craters['lat'][index]), 2),
                    'lon': round(float(craters['lon'][index]), 2),
                    'size_km': round(d, 1), 'age_gyr': round(float(craters['age'][index]), 2),
                    'morphology': morphology(d, transition)})
    return out


def _peaks(sphere: Sphere, height, count: int, apart_deg: float = 25.0):
    """The highest points, kept at least ``apart_deg`` from one another."""
    smooth = sphere.blur(height, 2.0)
    order = np.argsort(-smooth, axis=None)
    found: List[Tuple[float, float]] = []
    for flat in order[:20000]:
        row, col = divmod(int(flat), sphere.width)
        lat, lon = float(sphere.lat[row]), float(sphere.lon[col])
        if abs(lat) > 80:
            continue
        if all(_angle(lat, lon, a, b) > apart_deg for a, b in found):
            found.append((lat, lon))
            if len(found) >= count:
                break
    return found


def _angle(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(math.radians(lon1 - lon2))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _regions(sphere: Sphere, mask, smallest_share: float, kind: str, limit: int = 8):
    """Connected parts of ``mask``, as features at their centres, largest first."""
    import cv2
    count, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
    if count <= 1:
        return []
    weights = sphere.weight.ravel()
    flat = labels.ravel()
    area = np.bincount(flat, weights=weights, minlength=count) / sphere.weight.sum()
    xyz = sphere.xyz.reshape(-1, 3).astype(np.float64)
    sums = np.stack([np.bincount(flat, weights=xyz[:, k] * weights, minlength=count) for k in range(3)], 1)
    out = []
    for label in np.argsort(-area)[:limit + 1]:
        if label == 0 or area[label] < smallest_share:
            continue
        v = sums[label] / max(np.linalg.norm(sums[label]), 1e-12)
        out.append({'kind': kind, 'lat': round(math.degrees(math.asin(np.clip(v[2], -1, 1))), 2),
                    'lon': round(math.degrees(math.atan2(v[1], v[0])), 2),
                    'size_km': round(math.sqrt(area[label] * 4.0 * math.pi) * sphere.radius, 1),
                    'share': round(float(area[label]), 4)})
    return out[:limit]


def _weighted_quantile(values, weights, share_above: float) -> float:
    order = np.argsort(values, axis=None)
    v = values.ravel()[order]
    w = weights.ravel()[order]
    cumulative = np.cumsum(w) / w.sum()
    return float(np.interp(1.0 - share_above, cumulative, v))


def airless(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Moon- or Mercury-like: highlands saturated with craters, dark
    basalt in the oldest low basins."""
    g = body['gravity_ms2']
    age = float(choices.get('crater_age_gyr', 4.4))
    transition = transition_km(g)
    height = (fbm(sphere, seed, 2.0, 5) * 1500.0).astype(np.float32)
    bright = (0.05 * fbm(sphere, seed + 1, 6.0, 4)).astype(np.float32)
    craters = crater_population(rng, sphere, age_gyr=age, density=choices.get('crater_density', 1.0))
    default_share = MARE_SHARE * float(np.clip((sphere.radius - 500.0) / 1000.0, 0.0, 1.0))
    mare_share = float(choices.get('mare_share', default_share))
    if age < MARE_AGE_GYR + 0.2:
        mare_share = float(choices.get('mare_share', 0.0))
    near = bool(choices.get('near_side', body.get('locked', False))) and bool(body.get('locked'))
    old = ages_of(craters, False, MARE_AGE_GYR)
    stamp_craters(sphere, height, bright, old, transition=transition, gravity_ms2=g, surface_age=age,
                  seed=seed)
    mare = np.zeros(height.shape, dtype=bool)
    if mare_share > 0.0:
        mare = _flood(sphere, height, old, transition, mare_share, near, seed)
    young = ages_of(craters, True, MARE_AGE_GYR)
    bright_young = np.zeros_like(bright)
    stamp_craters(sphere, height, bright_young, young, transition=transition, gravity_ms2=g,
                  surface_age=age, seed=seed + 1)
    tint = fbm(sphere, seed + 2, 4.0, 3)
    highland = _mix(_rgb((176, 172, 164)), _rgb((196, 190, 178)), 0.5 + 0.5 * tint)
    # Titanium-rich basalt is bluer and darker, poorer flows redder
    # (Pieters 1978): the seas vary in tone, flow by flow.
    flows = fbm(sphere, seed + 13, 7.0, 4)
    basalt = _mix(_rgb((84, 86, 92)), _rgb((110, 102, 92)), np.clip(0.5 + 1.2 * flows, 0, 1))
    soft = sphere.blur(mare.astype(np.float32), 1.8)
    colour = _mix(highland, basalt, soft) * (1.0 + bright[..., None]) + 0.9 * bright_young[..., None]
    features = _largest_craters(craters, transition, 18, 4.0 * sphere.km_px)
    seas = _regions(sphere, mare, 0.002, 'mare')
    if seas and seas[0]['share'] > 0.04:
        seas[0]['kind'] = 'oceanus'
    features += seas
    features += [{'kind': 'mons', 'lat': round(a, 2), 'lon': round(b, 2), 'size_km': 0.0}
                 for a, b in _peaks(sphere, height, 3)]
    legend = [('#c0bbb0', Text('Cratered highlands')), ('#5a5a60', Text('Dark mare basalt')),
              ('#f2efe8', Text('Young crater and rays'))]
    near_share = far_share = 0.0
    if mare.any():
        front = sphere.xyz[..., 0] > 0
        near_share = sphere.share(mare & front) * 2.0
        far_share = sphere.share(mare & ~front) * 2.0
    facts = {'craters': int(len(craters['diameter'])), 'age_gyr': age, 'transition_km': transition,
             'mare_share': round(sphere.share(mare), 4), 'near_side': near,
             'near_mare_share': round(near_share, 4), 'far_mare_share': round(far_share, 4),
             'smallest_km': round(float(craters['diameter'].min()), 1) if len(craters['diameter']) else 0.0,
             'slope': round(measured_slope(craters['diameter'], float(craters['diameter'].min())), 3)
             if len(craters['diameter']) > 20 else None}
    return Surface(colour, height, features, legend, facts)


def _flood(sphere: Sphere, height, craters, transition, share, near, seed):
    """Dark basalt fills the lowest ground of the old basins until it covers
    ``share`` of the surface; on a locked moon with near-side maria the
    thinner crust facing the host lets it through there first, as on the
    Moon (Wieczorek et al. 2006)."""
    import cv2
    smooth = sphere.blur(height, max(2.0, sphere.width / 120.0))
    mean = float((smooth * sphere.weight).sum() / sphere.weight.sum())
    spread = float(np.sqrt((((smooth - mean) ** 2) * sphere.weight).sum() / sphere.weight.sum())) or 1.0
    basins = np.zeros(height.shape, dtype=np.float32)
    for lat, lon, diameter in zip(craters['lat'], craters['lon'], craters['diameter']):
        if diameter < PEAK_RING * transition:
            continue
        radius = 0.5 * float(diameter) / sphere.radius
        rows, cols, dist, _ = sphere.window(float(lat), float(lon), radius)
        basins[rows, cols] = np.maximum(basins[rows, cols], (dist < 0.9 * radius).astype(np.float32))
    score = -(smooth - mean) / spread + 1.2 * basins + 0.8 * fbm(sphere, seed + 11, 3.0, 4)
    if near:
        score = score + 3.0 * sphere.xyz[..., 0]
    level = _weighted_quantile(score, sphere.weight, share)
    mare = (score >= level).astype(np.uint8)
    mare = cv2.morphologyEx(mare, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    count, labels = cv2.connectedComponents(mare.astype(np.uint8), connectivity=8)
    if count > 1:
        sums = np.bincount(labels.ravel(), weights=height.ravel(), minlength=count)
        sizes = np.maximum(np.bincount(labels.ravel(), minlength=count), 1)
        floor = (sums / sizes)[labels] - 0.3 * spread
        wrinkles = 40.0 * fbm(sphere, seed + 12, 24.0, 2)
        height[mare] = (floor + wrinkles)[mare]
    return mare


def icy(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Europa, Ganymede, Callisto or Enceladus: water ice cracked into
    ridges where tides heat it, belts of grooves on a big moon's old crust,
    few craters on a young surface, tiger stripes on a small active moon."""
    import cv2
    g = body['gravity_ms2']
    heat = float(body.get('tidal_heat_wm2', 0.0))
    active = heat >= ACTIVE_ICE_HEAT
    default_age = 0.1 if heat >= 3 * ACTIVE_ICE_HEAT else (1.0 if active else 4.0)
    age = float(choices.get('crater_age_gyr', default_age))
    transition = transition_km(g, icy=True)
    height = (fbm(sphere, seed, 2.5, 5) * 600.0).astype(np.float32)
    bright = np.zeros(height.shape, dtype=np.float32)
    grooved = sphere.radius > 1000.0 and not active
    ice_share = float(choices.get('ice_share', 0.6 if grooved else (0.9 if active else 0.3)))
    craters = crater_population(rng, sphere, age_gyr=age, density=choices.get('crater_density', 1.0))
    clean = np.zeros(height.shape, dtype=np.float32)
    features: List[Dict[str, Any]] = []
    if grooved:
        # Bright lanes of younger, grooved ice wind between polygons of the
        # dark old crust; each set of grooves runs its own way, and sets
        # meet at angles, as on Ganymede (Pappalardo et al. 2004).
        lanes = fbm(sphere, seed + 21, 2.2, 5)
        cut = _weighted_quantile(lanes, sphere.weight, ice_share)
        clean = _smoothstep((lanes - cut) / 0.04).astype(np.float32)
        centres = rng.normal(size=(30, 3)).astype(np.float32)
        centres /= np.linalg.norm(centres, axis=1, keepdims=True)
        cell = np.argmax(sphere.xyz @ centres.T, axis=-1)
        wave = max(4.0 * sphere.km_px, 8.0) / sphere.radius
        dirs = rng.normal(size=(30, 3)).astype(np.float32)
        dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
        phase = np.einsum('hwk,hwk->hw', sphere.xyz, dirs[cell])
        swell = 0.5 + 0.5 * fbm(sphere, seed + 22, 6.0, 3)
        height += clean * swell * 150.0 * np.sin(2.0 * math.pi * phase / wave).astype(np.float32)
        # The grooved belts are younger than the dark crust: only craters
        # younger than about two billion years survive on them.
        if len(craters['lat']):
            where = np.array([sphere.pixel(a, b) for a, b in zip(craters['lat'], craters['lon'])])
            keep = (clean[where[:, 0], where[:, 1]] < 0.5) | (craters['age'] < 2.0)
            craters = {key: value[keep] for key, value in craters.items()}
        features += [dict(row, kind='sulcus') for row in _regions(sphere, clean > 0.5, 0.01, 'sulcus', 4)]
        features += [dict(row, kind='regio') for row in _regions(sphere, clean < 0.5, 0.02, 'regio', 3)]
    else:
        clean[:] = ice_share
    stamp_craters(sphere, height, bright, craters, transition=transition, gravity_ms2=g, surface_age=age,
                  seed=seed)
    lines = np.zeros((sphere.height, sphere.width), dtype=np.uint8)
    # Lineae crack only a crust the tides still flex (Hoppa et al. 1999).
    count = 40 if active else 0
    arcs = []
    for index in range(count):
        pole = rng.normal(size=3)
        pole /= np.linalg.norm(pole)
        e1 = np.cross(pole, [0.0, 0.0, 1.0] if abs(pole[2]) < 0.9 else [1.0, 0.0, 0.0])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(pole, e1)
        start = rng.uniform(0.0, 2.0 * math.pi)
        length = rng.uniform(0.4, 1.6)
        wobble = rng.uniform(0.0, 0.03) if active and index % 3 == 0 else 0.0
        theta = start + np.linspace(0.0, length, 240)
        offset = wobble * np.abs(np.sin(theta * 9.0))
        points = (np.cos(theta)[:, None] * e1 + np.sin(theta)[:, None] * e2) * np.sqrt(
            1.0 - offset[:, None] ** 2) + offset[:, None] * pole
        lat = np.degrees(np.arcsin(np.clip(points[:, 2], -1, 1)))
        lon = np.degrees(np.arctan2(points[:, 1], points[:, 0]))
        _polyline(lines, sphere, lat, lon, 255, 2 if index % 4 == 0 else 1)
        mid = len(lat) // 2
        arcs.append({'kind': 'linea', 'lat': round(float(lat[mid]), 2), 'lon': round(float(lon[mid]), 2),
                     'size_km': round(length * sphere.radius, 1)})
    features += sorted(arcs, key=lambda row: -row['size_km'])[:6]
    stripes = active and sphere.radius < 400.0
    if stripes:
        n = np.array([1.0, 0.0, 0.0])
        m = np.array([0.0, 1.0, 0.0])
        spacing = 35.0 / sphere.radius
        half_length = min(65.0 / sphere.radius, 0.5)
        for k in range(4):
            c = (k - 1.5) * spacing
            s = np.linspace(-half_length, half_length, 120)
            points = c * n + s[:, None] * m
            points = points - np.sqrt(np.clip(1.0 - (points ** 2).sum(1), 0.0, 1.0))[:, None] * np.array([0, 0, 1.0])
            lat = np.degrees(np.arcsin(np.clip(points[:, 2], -1, 1)))
            lon = np.degrees(np.arctan2(points[:, 1], points[:, 0]))
            _polyline(lines, sphere, lat, lon, 255, 3)
        features.append({'kind': 'sulci', 'lat': -88.0, 'lon': 0.0, 'size_km': 130.0})
    ridge = cv2.GaussianBlur(lines.astype(np.float32) / 255.0, (0, 0), 0.8)
    height += ridge * 200.0
    tint = fbm(sphere, seed + 3, 5.0, 4)
    old = _mix(_rgb((128, 116, 104)), _rgb((150, 140, 128)), 0.5 + 0.5 * tint)
    ice = _mix(_rgb((200, 204, 210)), _rgb((214, 208, 196)), 0.5 + 0.5 * tint)
    colour = _mix(old, ice, sphere.blur(clean, 1.0))
    colour = _mix(colour, _rgb((150, 96, 70)), np.clip(ridge * 0.9, 0, 1))
    if stripes:
        polar = sphere.lat[:, None] < -78
        colour = _mix(colour, _rgb((132, 160, 190)), np.clip(ridge * 1.2, 0, 1) * polar)
    colour = colour * (1.0 + bright[..., None])
    features += _largest_craters(craters, transition, 8, 4.0 * sphere.km_px)
    legend = [('#e4e6e8', Text('Clean ice')), ('#8a7c6e', Text('Older, darker crust')),
              ('#966046', Text('Lineae: ridges and cracks'))]
    if stripes:
        legend.append(('#84a0be', Text('Tiger stripes')))
    facts = {'craters': int(len(craters['diameter'])), 'age_gyr': age, 'active': active,
             'grooved': grooved, 'tiger_stripes': stripes, 'transition_km': transition}
    return Surface(colour, height, features, legend, facts)


def _polyline(image, sphere: Sphere, lat, lon, value, thickness):
    """Draw a path of points on the equirectangular image, broken where it
    crosses the date line."""
    import cv2
    x = (np.asarray(lon) + 180.0) / 360.0 * sphere.width
    y = (90.0 - np.asarray(lat)) / 180.0 * sphere.height
    jumps = np.where(np.abs(np.diff(x)) > sphere.width / 2)[0] + 1
    for part_x, part_y in zip(np.split(x, jumps), np.split(y, jumps)):
        if len(part_x) < 2:
            continue
        points = np.stack([part_x, part_y], 1).round().astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(image, [points], False, int(value), int(thickness), cv2.LINE_AA)


def _sample_by(rng, sphere: Sphere, weight_fn, count: int):
    """``count`` points drawn in proportion to ``weight_fn(lat, lon)`` (0..1)."""
    lats, lons = [], []
    for _ in range(40):
        lat, lon = sphere.random_points(rng, count * 3)
        keep = rng.random(count * 3) < weight_fn(np.radians(lat), np.radians(lon))
        lats.extend(lat[keep])
        lons.extend(lon[keep])
        if len(lats) >= count:
            break
    return np.array(lats[:count]), np.array(lons[:count])


def volcanic(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Io: sulfur plains, dark paterae where the tide flexes the crust most,
    red and white plume rings, isolated mountains and no craters."""
    from .exomoon import FLEX_PEAK, tidal_flexing
    g = body['gravity_ms2']
    heat = max(float(body.get('tidal_heat_wm2', 0.0)), VOLCANIC_HEAT)
    area = 4.0 * math.pi * sphere.radius ** 2
    height = (fbm(sphere, seed, 2.0, 4) * 500.0).astype(np.float32)
    n1, n2, n3 = (fbm(sphere, seed + k, f, 4) for k, f in ((1, 3.0), (2, 6.0), (3, 12.0)))
    colour = _mix(_rgb((226, 204, 108)), _rgb((214, 150, 70)), np.clip(0.5 + n1, 0, 1))
    colour = _mix(colour, _rgb((238, 234, 214)), np.clip(n2 * 2.0, 0, 1) * 0.7)
    colour = _mix(colour, _rgb((150, 96, 60)), np.clip(n3 * 2.0 - 0.4, 0, 1) * 0.6)
    polar = _smoothstep((np.abs(sphere.lat)[:, None] - 45.0) / 30.0)
    colour = _mix(colour, _rgb((132, 92, 70)), polar * 0.65)
    count = int(np.clip(IO_PATERAE * area / IO_AREA_KM2 * heat / 2.5, 6, 220))
    lat, lon = _sample_by(rng, sphere, lambda p, l: 0.35 + 0.65 * tidal_flexing(p, l) / FLEX_PEAK, count)
    diameter = np.clip(rng.lognormal(math.log(30.0), 0.7, len(lat)), 5.0, 200.0)
    diameter = np.maximum(diameter, 2.0 * sphere.km_px)
    floor = np.zeros(height.shape, dtype=np.float32)
    green = np.zeros(height.shape, dtype=np.float32)
    greenish = rng.random(len(lat)) < 0.3
    for a, b, d, tinted in zip(lat, lon, diameter, greenish):
        radius = 0.5 * d / sphere.radius
        rows, cols, dist, bearing = sphere.window(float(a), float(b), 1.3 * radius)
        turn = float(rng.uniform(0, 2 * math.pi))
        edge = radius * (1.0 + 0.18 * np.sin(2.0 * bearing + turn) + 0.08 * np.sin(5.0 * bearing - turn))
        inside = _smoothstep((edge - dist) / (0.25 * radius)).astype(np.float32)
        floor[rows, cols] = np.maximum(floor[rows, cols], inside)
        if tinted:
            green[rows, cols] = np.maximum(green[rows, cols], inside)
        height[rows, cols] = height[rows, cols] - inside * 300.0
    order = np.argsort(-diameter)
    rings = np.zeros(height.shape, dtype=np.float32)
    frost = np.zeros(height.shape, dtype=np.float32)
    plumes = []
    for rank, index in enumerate(order[:8]):
        big = rank == 0
        ring = min((PELE_RING_KM if big else 120.0) * IO_GRAVITY / max(g, 0.1), 0.5 * math.pi * sphere.radius)
        reach = ring / sphere.radius
        rows, cols, dist, _ = sphere.window(float(lat[index]), float(lon[index]), 1.4 * reach)
        band = np.exp(-((dist - reach) / (0.18 * reach)) ** 2)
        (rings if big else frost)[rows, cols] = np.maximum((rings if big else frost)[rows, cols], band)
        plumes.append({'kind': 'plume', 'lat': round(float(lat[index]), 2), 'lon': round(float(lon[index]), 2),
                       'size_km': round(2 * ring, 1)})
    colour = _mix(colour, _rgb((196, 78, 50)), rings * 0.75)
    colour = _mix(colour, _rgb((246, 242, 228)), frost * 0.6)
    # Some paterae floors are greenish, as Io's are where sulfur coats
    # warm silicate lava; most are near black.
    floor_colour = _mix(_rgb((40, 34, 30)), _rgb((70, 84, 52)), green)
    colour = _mix(colour, floor_colour, sphere.blur(floor, 0.7))
    mountains = int(np.clip(IO_MOUNTAINS * area / IO_AREA_KM2, 3, 200))
    mlat, mlon = sphere.random_points(rng, mountains)
    peaks = []
    for a, b in zip(mlat, mlon):
        tall = min(float(rng.lognormal(math.log(6300.0), 0.5)) * IO_GRAVITY / max(g, 0.1), 30000.0)
        length = float(rng.uniform(80.0, 220.0))
        width = length * float(rng.uniform(0.3, 0.6))
        angle = float(rng.uniform(0, math.pi))
        rows, cols, dist, bearing = sphere.window(float(a), float(b), 1.2 * length / sphere.radius)
        along = dist * np.cos(bearing - angle) * sphere.radius / (0.5 * length)
        across = dist * np.sin(bearing - angle) * sphere.radius / (0.5 * width)
        lump = np.exp(-(along ** 2 + across ** 2) * 2.0)
        height[rows, cols] = height[rows, cols] + tall * lump
        peaks.append((tall, a, b))
    features = []
    for rank, index in enumerate(order[:10]):
        features.append({'kind': 'patera', 'lat': round(float(lat[index]), 2),
                         'lon': round(float(lon[index]), 2), 'size_km': round(float(diameter[index]), 1)})
    features += plumes[:3]
    features += [{'kind': 'mons', 'lat': round(float(a), 2), 'lon': round(float(b), 2),
                  'size_km': 0.0, 'height_m': round(t)} for t, a, b in sorted(peaks, reverse=True)[:4]]
    legend = [('#e2cc6c', Text('Sulfur plains')), ('#28221e', Text('Paterae: volcanic craters')),
              ('#c44e32', Text('Red plume deposits')), ('#f6f2e4', Text('Sulfur dioxide frost'))]
    facts = {'paterae': int(len(lat)), 'mountains': mountains, 'heat_wm2': heat, 'craters': 0}
    return Surface(colour, height, features, legend, facts)


def desert(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Mars: old cratered highlands, smooth northern lowlands, a volcanic
    rise with shields, a canyon down its flank, dark dunes and polar ice."""
    import cv2
    g = body['gravity_ms2']
    age = float(choices.get('crater_age_gyr', 4.0))
    transition = transition_km(g)
    warp = fbm(sphere, seed, 1.5, 4)
    boundary = 25.0 + 15.0 * warp
    lowland = _smoothstep((sphere.lat[:, None] - boundary + 8.0) / 16.0)
    height = (fbm(sphere, seed + 1, 3.0, 5) * 1200.0 - lowland * 4000.0).astype(np.float32)
    lon0 = float(rng.uniform(-180, 180))
    rise_lat = float(rng.uniform(-10, 10))
    rows, cols, dist, _ = sphere.window(rise_lat, lon0, math.pi)
    height[rows, cols] += (7000.0 * np.exp(-(dist / 0.45) ** 2)).astype(np.float32)
    tallest = min(22000.0 * 3.71 / max(g, 0.3), 40000.0)
    shields = []
    for k in range(4):
        a = rise_lat + float(rng.uniform(-12, 12))
        b = lon0 + (k - 1.5) * 9.0 + float(rng.uniform(-3, 3))
        size = float(rng.uniform(250.0, 600.0)) if k else 600.0
        tall = tallest * (1.0 if k == 0 else float(rng.uniform(0.4, 0.7)))
        rows, cols, dist, _ = sphere.window(a, b, size / sphere.radius)
        x = dist * sphere.radius / (0.5 * size)
        cone = tall * np.clip(1.0 - x, 0.0, None) ** 1.5 - 0.15 * tall * (x < 0.12)
        height[rows, cols] += cone.astype(np.float32)
        shields.append({'kind': 'mons', 'lat': round(a, 2), 'lon': round(((b + 180) % 360) - 180, 2),
                        'size_km': round(size, 1), 'height_m': round(tall)})
    canyon = np.zeros((sphere.height, sphere.width), dtype=np.uint8)
    length = min(0.2 * 2.0 * math.pi * sphere.radius, 4500.0)
    span = math.degrees(length / sphere.radius)
    # A rift system down the rise's flank, as Valles Marineris runs from
    # Tharsis: parallel troughs, widest in the middle, meandering a little.
    along = np.linspace(0.0, 1.0, 200)
    clat = rise_lat - 8.0 + along * rng.uniform(-6, 6) + 1.5 * np.sin(along * 7.0 + rng.uniform(0, 6))
    clon = lon0 + 20.0 + along * span
    widest = max(2.0, 250.0 / sphere.km_px)
    for offset, share in ((0.0, 1.0), (2.2, 0.5), (-2.0, 0.4)):
        for start in range(0, 200, 20):
            part = slice(start, min(start + 21, 200))
            middle = along[min(start + 10, 199)]
            thick = max(1, int(round(widest * share * math.sin(math.pi * middle) ** 0.6)))
            _polyline(canyon, sphere, clat[part] + offset, ((clon[part] + 180) % 360) - 180, 255, thick)
    trough = cv2.GaussianBlur(canyon.astype(np.float32) / 255.0, (0, 0), 2.0)
    height -= trough * 7000.0
    craters = crater_population(rng, sphere, age_gyr=age, density=choices.get('crater_density', 1.0),
                                air_cutoff_km=0.0)
    if len(craters['lat']):
        where = np.array([sphere.pixel(a, b) for a, b in zip(craters['lat'], craters['lon'])])
        buried = lowland[where[:, 0], where[:, 1]] > 0.5
        keep = ~buried | (rng.random(len(buried)) < chronology(3.0) / chronology(age))
        craters = {key: value[keep] for key, value in craters.items()}
    bright = np.zeros(height.shape, dtype=np.float32)
    stamp_craters(sphere, height, bright, craters, transition=transition, gravity_ms2=g,
                  surface_age=age, rays=False, seed=seed)
    dark = np.clip(fbm(sphere, seed + 4, 3.5, 5) * 2.2, 0, 1)
    colour = _mix(_rgb((196, 120, 76)), _rgb((168, 96, 62)), 0.5 + 0.5 * fbm(sphere, seed + 5, 8.0, 3))
    colour = _mix(colour, _rgb((96, 72, 62)), dark * 0.8)
    t_eq = body['t_eq_k']
    cap = float(np.clip(8.0 * (210.0 / max(t_eq, 50.0)) ** 3, 3.0, 40.0))
    cap *= float(choices.get('ice_share', 0.5)) / 0.5 if 'ice_share' in choices else 1.0
    cap_edge = 90.0 - cap + 2.0 * warp
    ice = _smoothstep((np.abs(sphere.lat)[:, None] - cap_edge) / 2.0)
    ice = ice * np.where(sphere.lat[:, None] > 0, 1.0, 0.7)
    ripple = 0.5 + 0.5 * np.sin(sphere.lam[None, :] * 260.0 + 6.0 * warp)
    band = _smoothstep((sphere.lat[:, None] - (cap_edge - 8.0)) / 2.0) * (1.0 - _smoothstep(
        (sphere.lat[:, None] - (cap_edge - 1.0)) / 2.0))
    dunes = band * (0.6 + 0.4 * ripple)
    colour = _mix(colour, _rgb((60, 52, 50)), dunes * 0.8)
    colour = _mix(colour, _rgb((210, 112, 70)) * 0.8, trough * 0.6)
    colour = _mix(colour, _rgb((244, 244, 240)), ice)
    features = [{'kind': 'planitia', 'lat': 55.0, 'lon': round((lon0 % 360.0) - 180.0, 2),
                 'size_km': round(math.sqrt(sphere.share(lowland > 0.5) * 4 * math.pi) * sphere.radius, 1)}]
    features.append({'kind': 'planum', 'lat': round(rise_lat, 2), 'lon': round(lon0, 2), 'size_km': 0.0})
    features += shields
    mid = len(clat) // 2
    features.append({'kind': 'chasma', 'lat': round(float(clat[mid]), 2),
                     'lon': round(float(((clon[mid] + 180) % 360) - 180), 2), 'size_km': round(length, 1)})
    if band.max() > 0.2:
        features.append({'kind': 'undae', 'lat': round(85.0 - cap, 2), 'lon': round(lon0, 2), 'size_km': 0.0})
    features += _largest_craters(craters, transition, 10, 4.0 * sphere.km_px)
    legend = [('#c4784c', Text('Dusty plains')), ('#60483e', Text('Dark sand and dunes')),
              ('#f4f4f0', Text('Polar ice')), ('#a85a38', Text('Canyon'))]
    facts = {'craters': int(len(craters['diameter'])), 'age_gyr': age, 'cap_deg': round(cap, 1),
             'transition_km': transition}
    return Surface(colour, height, features, legend, facts)


def cloudy(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Venus (or hazy Titan): unbroken cloud over a young volcanic surface,
    which the radar view shows -- plains, highlands, coronae, shields and a
    few hundred craters, the small ones stopped by the air."""
    from .impact_history import air_cutoff_km
    g = body['gravity_ms2']
    hazy = body['t_eq_k'] < ICE_LINE_K
    age = float(choices.get('crater_age_gyr', 0.7))
    transition = transition_km(g, icy=hazy)
    ground = fbm(sphere, seed, 1.8, 6)
    height = (ground * 1500.0).astype(np.float32)
    highland = ground > 0.35
    height += (highland * 2500.0).astype(np.float32)
    rough = np.abs(fbm(sphere, seed + 1, 18.0, 3)) * highland
    area = 4.0 * math.pi * sphere.radius ** 2
    coronae = int(np.clip(300 * area / 4.6e8, 2, 120)) if not hazy else 0
    clat, clon = sphere.random_points(rng, coronae)
    features: List[Dict[str, Any]] = []
    for index, (a, b) in enumerate(zip(clat, clon)):
        size = float(np.clip(rng.lognormal(math.log(200.0), 0.5), 60.0, 0.8 * sphere.radius))
        rows, cols, dist, _ = sphere.window(float(a), float(b), size / sphere.radius)
        x = dist * sphere.radius / (0.5 * size)
        height[rows, cols] += (600.0 * np.exp(-((x - 0.9) / 0.12) ** 2)
                               + 300.0 * np.exp(-(x / 0.4) ** 2)).astype(np.float32)
        if index < 3:
            features.append({'kind': 'corona', 'lat': round(float(a), 2), 'lon': round(float(b), 2),
                             'size_km': round(size, 1)})
    pressure = 90.0 if not hazy else 1.5
    craters = crater_population(rng, sphere, age_gyr=age, density=choices.get('crater_density', 1.0),
                                air_cutoff_km=air_cutoff_km(pressure, g), smallest_px=2.0)
    radar_bright = np.zeros(height.shape, dtype=np.float32)
    stamp_craters(sphere, height, radar_bright, craters, transition=transition, gravity_ms2=g,
                  surface_age=age, rays=False, seed=seed)
    lakes = np.zeros(height.shape, dtype=bool)
    if hazy:
        lakes = (sphere.lat[:, None] > 65) & (ground < -0.05)
        dunes = (np.abs(sphere.lat)[:, None] < 30) & ~highland
        ripple = 0.5 + 0.5 * np.sin(sphere.lam[None, :] * 300.0 + 5 * ground)
        radar_bright += (dunes * (ripple - 0.5) * 0.25).astype(np.float32)
    # Radar brightness is roughness at the wavelength's scale, with slopes
    # facing the antenna brighter (Ford & Pettengill 1992): lava flows of
    # different ages make the plains mottled.
    flows = fbm(sphere, seed + 7, 9.0, 4)
    slope_x = np.gradient(height, axis=1) / max(sphere.km_px * 1000.0, 1e-3)
    facing = slope_x / max(float(np.percentile(np.abs(slope_x), 98)), 1e-6)
    radar = 0.3 + 0.25 * flows + 0.9 * rough + radar_bright + 0.25 * np.clip(facing, -1.0, 1.0)
    radar = np.clip(radar, 0.0, 1.4)
    radar[lakes] = 0.05
    radar_rgb = _mix(_rgb((40, 26, 8)), _rgb((255, 200, 110)), np.clip(radar / 1.4, 0, 1))
    if hazy:
        n = fbm(sphere, seed + 6, 2.0, 3, stretch=(0.3, 0.3, 3.0))
        clouds = _mix(_rgb((196, 140, 70)), _rgb((222, 170, 92)), 0.5 + 0.5 * n)
        clouds = _mix(clouds, _rgb((150, 112, 70)), _smoothstep((sphere.lat[:, None] - 55) / 20.0) * 0.6)
    else:
        streaks = fbm(sphere, seed + 6, 2.5, 5, stretch=(0.35, 0.35, 3.5))
        lon_rel = ((sphere.lon[None, :] - float(rng.uniform(-180, 180)) + 180) % 360) - 180
        # The dark Y the superrotating cloud tops draw (Rossow et al. 1980):
        # a stem along the equator opening into two arms toward the poles.
        ahead = _smoothstep((lon_rel + 10.0) / 20.0)
        stem = np.exp(-(sphere.lat[:, None] / 6.0) ** 2) * (1.0 - ahead) * _smoothstep((lon_rel + 90.0) / 30.0)
        arms = np.exp(-((np.abs(sphere.lat[:, None]) - 0.25 * np.clip(lon_rel, 0, None)) / 6.0) ** 2) * ahead
        arm = np.maximum(stem, arms) * (1.0 - _smoothstep((lon_rel - 120.0) / 50.0))
        clouds = _mix(_rgb((240, 228, 196)), _rgb((222, 204, 160)), np.clip(0.5 + streaks, 0, 1))
        clouds = _mix(clouds, _rgb((176, 150, 108)), np.clip(arm * 0.55, 0, 1))
    if hazy:
        features += _regions(sphere, lakes, 0.0005, 'mare', 3)
    else:
        features += [dict(row, kind='terra') for row in _regions(sphere, highland, 0.01, 'terra', 3)]
        features += [dict(row, kind='tessera') for row in
                     _regions(sphere, rough > 0.25, 0.002, 'tessera', 2)]
    features += _largest_craters(craters, transition, 8, 4.0 * sphere.km_px)
    legend = [(_hex(clouds[sphere.height // 2, 0]), Text('Cloud tops')),
              ('#ffc86e', Text('Radar-bright rough ground')), ('#28190a', Text('Radar-dark smooth plains'))]
    facts = {'craters': int(len(craters['diameter'])), 'age_gyr': age, 'hazy': hazy,
             'coronae': coronae, 'transition_km': transition}
    return Surface(clouds, height, features, legend, facts, radar=radar_rgb)


def temperate(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Thick air under gentle sunlight: seas and continents, deserts under
    the subtropical highs, forest and grass between, and ice where the
    poles are cold enough."""
    ground = fbm(sphere, seed, 1.6, 6)
    ocean = float(rng.uniform(0.5, 0.8))
    level = _weighted_quantile(ground, sphere.weight, 1.0 - ocean)
    land = ground > level
    height = np.where(land, (ground - level) * 6000.0, (ground - level) * 9000.0).astype(np.float32)
    lat = np.abs(sphere.lat)[:, None]
    dry = np.exp(-((lat - 25.0) / 9.0) ** 2)
    moisture = np.clip(0.55 + 0.6 * fbm(sphere, seed + 1, 4.0, 4) - dry * 0.7, 0, 1)
    green = _mix(_rgb((92, 122, 64)), _rgb((48, 92, 52)), _smoothstep(1.0 - lat / 60.0))
    colour = _mix(_rgb((196, 170, 120)), green, moisture)
    colour = _mix(colour, _rgb((128, 120, 104)), _smoothstep((lat - 55.0) / 15.0))
    sea = _mix(_rgb((22, 54, 98)), _rgb((48, 98, 140)), _smoothstep((ground - level + 0.08) / 0.08))
    colour = np.where(land[..., None], colour, sea)
    t_eq = body['t_eq_k']
    colat = float(np.clip(20.0 * (255.0 / max(t_eq, 100.0)) ** 4, 4.0, 85.0))
    if 'ice_share' in choices:
        colat = float(np.clip(90.0 * float(choices['ice_share']), 0.0, 90.0))
    ice = _smoothstep((lat - (90.0 - colat) + 4.0 * fbm(sphere, seed + 2, 5.0, 4)) / 3.0)
    colour = _mix(colour, _rgb((240, 244, 248)), ice)
    features = [dict(row, kind='terra') for row in _regions(sphere, land, 0.01, 'terra', 4)]
    features += [dict(row, kind='oceanus') for row in _regions(sphere, ~land, 0.05, 'oceanus', 2)]
    legend = [('#163662', Text('Ocean')), ('#305c34', Text('Forest and grass')),
              ('#c4aa78', Text('Desert')), ('#f0f4f8', Text('Ice'))]
    facts = {'ocean_share': round(ocean, 3), 'ice_colatitude_deg': round(colat, 1), 'craters': 0}
    return Surface(colour, height, features, legend, facts)


#: Sudarsky, Burrows & Pinto (2000): a giant's top clouds by temperature,
#: as (upper limit K, zone colour, belt colour, class).
SUDARSKY = (
    (150.0, (236, 222, 196), (176, 120, 80), 'ammonia'),
    (350.0, (246, 246, 244), (196, 204, 214), 'water'),
    (800.0, (110, 150, 214), (70, 104, 170), 'clear'),
    (1400.0, (70, 60, 66), (40, 30, 36), 'alkali'),
    (math.inf, (180, 150, 140), (120, 80, 70), 'silicate'),
)


def giant_class(body) -> Tuple[str, str]:
    """('gas' or 'ice' or 'brown dwarf', top-cloud class)."""
    if body.get('host_kind') == 'brown dwarf':
        return 'brown dwarf', 'silicate'
    kind = 'ice' if (body.get('host_kind') == 'ice giant'
                     or body['mass_earth'] < ICE_GIANT_MASS_EARTH) else 'gas'
    temperature = body['t_eq_k']
    for limit, _zone, _belt, name in SUDARSKY:
        if temperature < limit:
            return kind, name
    return kind, 'silicate'


def giant_bands(rotation_hours: float, radius_km: float, kind: str) -> int:
    """Jets each side of the equator, from the Rhines scale: their number
    grows as the square root of rotation rate times radius over jet speed
    (Rhines 1975; Williams 1978). Jupiter has about six, Neptune two."""
    omega = 2.0 * math.pi / (max(rotation_hours, 1.0) * 3600.0)
    ratio = omega * radius_km * 1000.0 / JET_SPEED['ice' if kind == 'ice' else 'gas']
    return int(np.clip(round(0.55 * math.sqrt(ratio)), 2, 10))


def giant(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """A giant: zones and belts set by its rotation, turbulent edges, ovals
    in the bands and a hood of haze at the poles."""
    kind, clouds = giant_class(body)
    hours = float(body.get('rotation_hours') or rng.uniform(*GIANT_DAY_HOURS))
    bands = giant_bands(hours, sphere.radius, kind)
    if kind == 'ice':
        zone, belt = np.array((170, 214, 226)), np.array((110, 160, 200))
        if body['t_eq_k'] < 60:
            zone, belt = np.array((120, 160, 220)), np.array((70, 110, 190))
    elif kind == 'brown dwarf':
        zone, belt = np.array((170, 70, 60)), np.array((110, 36, 40))
    else:
        row = next(r for r in SUDARSKY if r[3] == clouds)
        zone, belt = np.array(row[1]), np.array(row[2])
    turb = fbm(sphere, seed, 3.0, 5, stretch=(1.0, 1.0, 4.0))
    calm = 0.15 if kind == 'ice' else 0.6
    lat = sphere.lat[:, None] + calm * turb * (90.0 / (bands * 2 + 1))
    width = 70.0 / (bands + 0.5)
    # Band edges of uneven width, a little different in each hemisphere:
    # the band coordinate counts half-bands from the equatorial zone.
    lat_abs = np.abs(lat)
    coordinate = np.zeros_like(lat_abs)
    for north in (True, False):
        steps = np.concatenate([[0.5 * width * rng.uniform(0.8, 1.2)],
                                width * rng.uniform(0.6, 1.4, 2 * bands + 2)])
        edges = np.concatenate([[0.0], np.cumsum(steps)])
        side = (lat >= 0) if north else (lat < 0)
        coordinate = np.where(side, np.interp(lat_abs, edges, np.arange(len(edges))), coordinate)
    phase = np.cos(np.pi * coordinate)
    tone = rng.uniform(-0.12, 0.12, 64)[np.clip(coordinate.astype(int), 0, 63)]
    jitter = fbm(sphere, seed + 1, 1.0, 2, stretch=(0.1, 0.1, 6.0))
    colour = _mix(_rgb(belt), _rgb(zone), np.clip(0.5 + 0.6 * phase + 0.15 * jitter + tone, 0, 1))
    hood = _smoothstep((np.abs(sphere.lat)[:, None] - 65.0) / 15.0)
    colour = _mix(colour, _rgb(belt) * 0.8, hood * 0.6)
    fine = fbm(sphere, seed + 2, 12.0, 3, stretch=(0.4, 0.4, 2.0))
    colour = colour * (1.0 + 0.06 * fine[..., None])
    height = (phase * 50.0 + fine * 10.0).astype(np.float32)
    storms = []
    count = bands * 2 + int(rng.integers(0, 4))
    for index in range(count):
        big = index == 0
        hemisphere = -1.0 if rng.random() < 0.6 else 1.0
        band = int(rng.integers(0, bands))
        a = float(hemisphere * (band + 0.5 + rng.uniform(-0.15, 0.15)) * width) if not big else -(1.5 * width)
        a = float(np.clip(a, -70.0, 70.0))
        b = float(rng.uniform(-180, 180))
        tall = (0.45 if big else rng.uniform(0.12, 0.3)) * width
        rows, cols, dist, bearing = sphere.window(a, b, math.radians(2.6 * tall))
        dlat = dist * np.cos(bearing)
        dlon = dist * np.sin(bearing)
        r = np.sqrt((dlat / math.radians(tall)) ** 2 + (dlon / math.radians(2.0 * tall)) ** 2)
        swirl = np.exp(-r ** 4 * 1.5) * (0.85 + 0.15 * np.cos(6.0 * r + 3.0 * bearing))
        tone = _rgb((196, 96, 70)) if big and kind == 'gas' else (
            _rgb((40, 56, 120)) if kind == 'ice' else _rgb((248, 244, 236)))
        patch = colour[rows, cols]
        colour[rows, cols] = patch * (1.0 - swirl[..., None] * 0.85) + tone * swirl[..., None] * 0.85
        storms.append({'kind': 'oval', 'lat': round(a, 2), 'lon': round(b, 2),
                       'size_km': round(math.radians(4.0 * tall) * sphere.radius, 1)})
    features = sorted(storms, key=lambda row: -row['size_km'])[:5]
    legend = [(_hex(_rgb(zone)), Text('Zones: rising, bright cloud')),
              (_hex(_rgb(belt)), Text('Belts: sinking, darker cloud')),
              ('#c46046' if kind == 'gas' else '#283878', Text('Storms and ovals'))]
    facts = {'kind': kind, 'clouds': clouds, 'bands': bands, 'rotation_hours': round(hours, 2),
             'storms': count, 'craters': 0}
    return Surface(colour, height, features, legend, facts)


GENERATORS = {'airless': airless, 'icy': icy, 'volcanic': volcanic, 'desert': desert,
              'cloudy': cloudy, 'temperate': temperate, 'giant': giant}


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

#: What features of each kind are named for, after what the IAU names them
#: for: seas of weather and moods, mountains for height, valleys for
#: rivers. (words, English said by a world with no tongue).
MEANINGS = {
    'mare': ((('calm', 'sea'), 'Sea of Calm'), (('rain', 'sea'), 'Sea of Rain'),
             (('cold', 'sea'), 'Sea of Cold'), (('cloud', 'sea'), 'Sea of Clouds'),
             (('dream', 'lake'), 'Lake of Dreams'), (('storm', 'sea'), 'Sea of Storms'),
             (('quiet', 'bay'), 'Quiet Bay'), (('honey', 'sea'), 'Sea of Honey')),
    'oceanus': ((('storm', 'ocean'), 'Ocean of Storms'), (('deep', 'ocean'), 'Deep Ocean')),
    'mons': ((('high', 'stone'), 'High Stone'), (('white', 'peak'), 'White Peak'),
             (('old', 'mountain'), 'Old Mountain'), (('fire', 'peak'), 'Fire Peak')),
    'linea': ((('long', 'road'), 'Long Road'), (('red', 'thread'), 'Red Thread'),
              (('crack',), 'Crack'), (('scar',), 'Scar'), (('rope',), 'Rope'), (('vein',), 'Vein')),
    'sulcus': ((('furrow',), 'Furrow'), (('plough', 'field'), 'Ploughed Field'),
               (('comb',), 'Comb'), (('ridge',), 'Ridges')),
    'regio': ((('dark', 'land'), 'Dark Land'), (('old', 'land'), 'Old Land'), (('ash', 'land'), 'Ash Land')),
    'sulci': ((('tiger', 'stripe'), 'Tiger Stripes'),),
    'patera': ((('fire', 'pit'), 'Fire Pit'), (('forge',), 'Forge'), (('smoke',), 'Smoke')),
    'plume': ((('fountain',), 'Fountain'), (('breath',), 'Breath'), (('red', 'rain'), 'Red Rain')),
    'planitia': ((('low', 'plain'), 'Low Plain'),),
    'planum': ((('high', 'plain'), 'High Plain'),),
    'chasma': ((('great', 'rift'), 'Great Rift'),),
    'undae': ((('dune', 'sea'), 'Dune Sea'),),
    'corona': ((('crown',), 'Crown'), (('ring', 'fire'), 'Fire Ring'), (('wreath',), 'Wreath')),
    'terra': ((('high', 'land'), 'High Land'), (('gold', 'land'), 'Gold Land'),
              (('far', 'land'), 'Far Land'), (('green', 'land'), 'Green Land')),
    'tessera': ((('tile', 'land'), 'Tiled Land'), (('broken', 'land'), 'Broken Land')),
    'oval': ((('red', 'eye'), 'Red Eye'), (('white', 'eye'), 'White Eye'), (('storm', 'eye'), 'Storm Eye'),
             (('dark', 'eye'), 'Dark Eye'), (('pearl',), 'Pearl')),
}
#: Craters and basins are named for people, as the Moon's are.
PERSON_KINDS = ('crater', 'basin')


def name_features(world_dir, seed: int, body_id: str, features: List[Dict[str, Any]]) -> None:
    """Name every feature in the world's own tongues: people for craters,
    what it looks like for the rest (world/calendar_designer.py _Namer);
    in English meanings on a world with no tongue."""
    from .calendar_designer import _Namer
    from .weather_events import StormNamer
    people = StormNamer(str(world_dir), seed)
    used: Dict[str, int] = {}
    try:
        with _Namer(str(world_dir), None, ('body map', body_id, seed)) as namer:
            for index, feature in enumerate(features):
                kind = feature['kind']
                if kind in PERSON_KINDS:
                    made = people.compose_name(index, 'person')
                    if made:
                        feature['name'] = made
                        continue
                    options = MEANINGS['mons']
                else:
                    options = MEANINGS.get(kind) or MEANINGS['terra']
                turn = used.get(kind, 0)
                used[kind] = turn + 1
                words, english = options[turn % len(options)]
                said = namer.word(list(words), english)
                feature['name'] = said['name']
                feature['meaning'] = said.get('meaning') or ' '.join(words)
    finally:
        people.close()


# ---------------------------------------------------------------------------
# Building, caching and exporting
# ---------------------------------------------------------------------------

def _names_stamp(world_dir) -> str:
    from .freshness import digest, input_stamp
    return digest(input_stamp(world_dir, ('world_brief.json', 'lexicon.json', 'world_names.generated.json')))


def _key(cfg, body, choices, names) -> str:
    from .freshness import digest
    numbers = {key: (round(value, 6) if isinstance(value, float) and math.isfinite(value) else value)
               for key, value in body.items() if key not in ('host',)}
    numbers['host'] = body.get('host')
    return digest({'version': VERSION, 'size': [WIDTH, HEIGHT, DISC_PIXELS], 'seed': int(cfg.seed or 0),
                   'body': numbers, 'choices': choices, 'names': names}, default=str)


def body_seed(cfg, body_id: str, choices) -> int:
    return _stable('body map', int(cfg.seed or 0), body_id, int(choices.get('seed', 0))) % (2 ** 31)


def generate(world_dir, cfg, body: Mapping[str, Any], choices: Mapping[str, Any]) -> Dict[str, Any]:
    """Draw one body: its type, colour map, height (m), disc and named
    features. Deterministic in the world seed, the body and the choices."""
    kind = choices.get('type') or auto_type(body)
    seed = body_seed(cfg, body['id'], choices)
    rng = np.random.default_rng(seed)
    sphere = Sphere(body['radius_km'])
    surface = GENERATORS[kind](sphere, body, choices, rng, seed)
    colour = _shade(sphere, surface.colour, surface.height, kind)
    colour = _normalise(sphere, colour, body.get('albedo', 0.3), kind)
    centre = (0.0, 0.0) if body.get('locked') else (0.0, float(_stable(seed, 'face') % 360) - 180.0)
    disc = orthographic(colour, centre, limb=0.6 if kind in ('giant', 'cloudy') else 0.15)
    for index, feature in enumerate(surface.features):
        feature['id'] = f"{feature['kind']}-{index + 1}"
    name_features(world_dir, seed, body['id'], surface.features)
    return {'type': kind, 'colour': colour, 'height': surface.height, 'disc': disc,
            'radar': surface.radar, 'features': surface.features, 'legend': surface.legend,
            'facts': surface.facts, 'centre': centre, 'seed': seed}


def _shade(sphere: Sphere, colour, height, kind):
    """The colour lit from the north-west by the height's slopes."""
    if kind == 'giant':
        return np.clip(colour, 0.0, 1.0)
    h = np.asarray(height, dtype=np.float32)
    dx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) / (
        2.0 * sphere.km_px * 1000.0 * np.maximum(sphere.cos_phi[:, None], 0.05))
    dy = np.zeros_like(h)
    dy[1:-1] = (h[:-2] - h[2:]) / (2.0 * sphere.km_px * 1000.0)
    slope = np.sqrt(dx * dx + dy * dy)
    exaggeration = float(np.clip(0.35 / max(float(np.percentile(slope, 95)), 1e-5), 1.0, 12.0))
    nx, ny = -dx * exaggeration, -dy * exaggeration
    light = np.array([-0.5, 0.5, 0.707])
    light /= np.linalg.norm(light)
    shade = (nx * light[0] + ny * light[1] + light[2]) / np.sqrt(nx * nx + ny * ny + 1.0) / light[2]
    strength = 0.35 if kind in ('cloudy', 'temperate') else 0.9
    shade = 1.0 + strength * (np.clip(shade, 0.2, 1.8) - 1.0)
    if kind == 'cloudy':
        return np.clip(colour, 0.0, 1.0)
    return np.clip(colour * shade[..., None], 0.0, 1.0)


def _normalise(sphere: Sphere, colour, albedo: float, kind: str):
    """Scale the picture so its mean brightness says the body's albedo: a
    gentle curve, so a dark moon is grey and a bright one near white."""
    target = 0.25 + 0.75 * math.sqrt(float(np.clip(albedo, 0.01, 1.0)))
    lum = (colour @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32))
    mean = float((lum * sphere.weight).sum() / sphere.weight.sum())
    if mean <= 1e-6:
        return colour
    give = 0.5 if kind in ('temperate', 'giant', 'volcanic', 'desert', 'icy') else 1.0
    factor = float(np.clip((target / mean) ** give, 0.6, 1.6))
    return np.clip(colour * factor, 0.0, 1.0)


def orthographic(colour, centre: Tuple[float, float], size: int = DISC_PIXELS, limb: float = 0.15):
    """The face of the body centred on (lat, lon), RGBA, as seen from far
    off: an orthographic disc, a little darker at the limb."""
    import cv2
    height, width = colour.shape[:2]
    lat0, lon0 = map(math.radians, centre)
    u = (np.arange(size) + 0.5) / size * 2.0 - 1.0
    x, y = np.meshgrid(u, -u)
    rho = np.sqrt(x * x + y * y)
    inside = rho <= 1.0
    c = np.arcsin(np.clip(rho, 0.0, 1.0))
    with np.errstate(invalid='ignore', divide='ignore'):
        lat = np.arcsin(np.clip(np.cos(c) * math.sin(lat0) + np.where(rho > 0, y * np.sin(c) * math.cos(lat0) / rho, 0.0), -1, 1))
        lon = lon0 + np.arctan2(x * np.sin(c), rho * np.cos(c) * math.cos(lat0) - y * np.sin(c) * math.sin(lat0))
    map_x = (((np.degrees(lon) + 180.0) % 360.0) / 360.0 * width - 0.5).astype(np.float32)
    map_y = ((90.0 - np.degrees(lat)) / 180.0 * height - 0.5).astype(np.float32)
    rgb = cv2.remap(colour.astype(np.float32), map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
    mu = np.sqrt(np.clip(1.0 - rho * rho, 0.0, 1.0))
    rgb = rgb * ((1.0 - limb) + limb * mu)[..., None]
    alpha = np.clip((1.0 - rho) * size / 2.0, 0.0, 1.0) * inside
    return np.dstack([np.clip(rgb, 0, 1), alpha])


def _png(array, mode=None) -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    if mode == 'I;16':
        Image.fromarray(array.astype(np.uint16)).save(buffer, format='PNG', optimize=True)
    else:
        Image.fromarray(np.clip(np.asarray(array) * 255.0 + 0.5, 0, 255).astype(np.uint8)).save(
            buffer, format='PNG', optimize=True)
    return buffer.getvalue()


def _folder(world_dir, body_id: str) -> Path:
    return Path(world_dir) / CACHE_DIR / body_id


def _write(path: Path, data: bytes) -> None:
    from .windows_safe import atomic_write_bytes
    atomic_write_bytes(path, data)


def _lookup(world_dir, body_id: str):
    cfg, bodies = catalogue(world_dir)
    body = next((row for row in bodies if row['id'] == body_id), None)
    if body is None:
        raise LookupError(Text('No such body in this world’s sky'))
    choices = load_choices(world_dir).get(body_id, {})
    return cfg, body, choices


def build(world_dir, body_id: str) -> Dict[str, Any]:
    """The body's map record, drawn now when the cache is missing or keyed
    to other settings."""
    cfg, body, choices = _lookup(world_dir, body_id)
    key = _key(cfg, body, choices, _names_stamp(world_dir))
    folder = _folder(world_dir, body_id)
    meta_path = folder / 'meta.json'
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
            if meta.get('key') == key and all((folder / f'{name}.png').exists() for name in meta['images']):
                return _answer(body, choices, meta)
        except (OSError, ValueError, KeyError):
            pass
    drawn = generate(world_dir, cfg, body, choices)
    folder.mkdir(parents=True, exist_ok=True)
    # The height field is kept at half the map's size: a sixteen-bit
    # picture is the largest file here, and a quarter of it is plenty to
    # model or shade from.
    import cv2
    height = cv2.resize(np.asarray(drawn['height'], dtype=np.float32), (WIDTH // 2, HEIGHT // 2),
                        interpolation=cv2.INTER_AREA)
    low, high = float(height.min()), float(height.max())
    scaled = (height - low) / max(high - low, 1e-6) * 65535.0
    _write(folder / 'map.png', _png(drawn['colour']))
    _write(folder / 'disc.png', _png(drawn['disc']))
    _write(folder / 'height.png', _png(scaled, 'I;16'))
    images = ['map', 'disc', 'height']
    if drawn['radar'] is not None:
        _write(folder / 'radar.png', _png(drawn['radar']))
        images.append('radar')
    meta = {'key': key, 'version': VERSION, 'type': drawn['type'], 'seed': drawn['seed'],
            'images': images, 'height_m': [round(low, 1), round(high, 1)],
            'centre': list(drawn['centre']), 'features': drawn['features'],
            'legend': [[colour, str(label)] for colour, label in drawn['legend']],
            'facts': _plain(drawn['facts']), 'size': [WIDTH, HEIGHT]}
    from .manifest import atomic_write_json
    atomic_write_json(str(meta_path), meta)
    return _answer(body, choices, meta, drawn['legend'])


def _plain(value):
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (np.floating, float)):
        return round(float(value), 4) if math.isfinite(float(value)) else None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def _answer(body, choices, meta, legend=None) -> Dict[str, Any]:
    """What the viewer reads: the record with its legend and its reasons in
    the reader's language."""
    labels = {str(label): label for _colour, label in (legend or [])}
    out = {key: value for key, value in meta.items() if key != 'key'}
    out['revision'] = meta['key'][:16]
    out['legend'] = [{'colour': colour, 'label': labels.get(label) or Text(label)}
                     for colour, label in meta['legend']]
    out['body'] = summary(body, choices)
    out['why'] = why(body, meta['type'], meta.get('facts') or {}, choices)
    return out


TYPE_NAMES = {'airless': 'Airless rock', 'icy': 'Icy', 'volcanic': 'Volcanic',
              'desert': 'Dusty desert', 'cloudy': 'Cloud-covered', 'temperate': 'Temperate',
              'giant': 'Giant'}


def summary(body, choices=None) -> Dict[str, Any]:
    """A body's line in the list: who it is and what it is."""
    choices = choices or {}
    automatic = auto_type(body)
    host = body.get('host')
    return {'id': body['id'], 'name': body['name'], 'role': body['role'],
            'host': host['name'] if host else None,
            'auto_type': automatic, 'type': choices.get('type') or automatic,
            'choices': dict(choices), 'locked': bool(body.get('locked')),
            'radius_km': round(body['radius_km'], 1), 'gravity_ms2': round(body['gravity_ms2'], 3),
            'escape_kms': round(body['escape_kms'], 3), 't_eq_k': round(body['t_eq_k'], 1),
            'insolation': round(body['insolation'], 5),
            'tidal_heat_wm2': round(float(body.get('tidal_heat_wm2', 0.0)), 5)}


def why(body, kind: str, facts: Mapping[str, Any], choices: Mapping[str, Any]) -> List[Any]:
    """Why the body looks as it does, in a few plain sentences from its physics."""
    said: List[Any] = []
    if choices.get('type') and choices['type'] != auto_type(body):
        said.append(Text('You chose this type. From its physics alone it would be {type}.',
                         type=Text(TYPE_NAMES[auto_type(body)])))
    temp = int(round(body['t_eq_k']))
    host = (body.get('host') or {}).get('name')
    host_text = Text('this world') if host == 'This world' else (Text('its giant host') if host == 'Giant host' else host)
    heat = round(float(body.get('tidal_heat_wm2', 0.0)), 3)
    age = round(float(facts.get('age_gyr') or 0.0), 1)
    if kind == 'airless':
        said.append(Text('Too small to keep air: its escape speed is {speed} km/s against {light} times Earth’s sunlight.',
                         speed=round(body['escape_kms'], 2), light=round(body['insolation'], 2)))
        said.append(Text('About {age} billion years of impacts: {count} craters on this map, fewer of each size the larger they are.',
                         age=age, count=facts.get('craters', 0)))
        if facts.get('mare_share'):
            said.append(Text('Dark basalt flooded the oldest, lowest basins: {share}% of the surface.',
                             share=round(100 * facts['mare_share'])))
        if facts.get('near_side'):
            said.append(Text('Most maria face {host}: the crust is thinner on the near side, so lava reached the surface there, as on the Moon.',
                             host=host_text))
    elif kind == 'icy':
        said.append(Text('Beyond the ice line: sunlight warms it only to about {temp} K, so its crust is water ice.', temp=temp))
        if facts.get('active'):
            said.append(Text('Tides from {host} heat it by {heat} W/m²: the ice cracks into long ridges, and few craters survive.',
                             host=host_text, heat=heat))
        if facts.get('tiger_stripes'):
            said.append(Text('Small and tidally heated: jets of vapour rise from four parallel fractures near its south pole.'))
        if facts.get('grooved'):
            said.append(Text('Old tectonics pulled the bright ice into belts of parallel grooves; the dark crust between is older and cratered.'))
        if not facts.get('active') and not facts.get('grooved'):
            said.append(Text('Cold and quiet for billions of years: craters cover its dark, dirty ice.'))
    elif kind == 'volcanic':
        said.append(Text('Tides from {host} heat it by {heat} W/m²: lava and sulfur bury craters faster than they form.',
                         host=host_text, heat=heat))
        said.append(Text('{count} volcanic paterae gather where the tide flexes the crust most; the largest plumes rain red sulfur in rings.',
                         count=facts.get('paterae', 0)))
    elif kind == 'desert':
        said.append(Text('Its escape speed of {speed} km/s barely holds a thin atmosphere at this distance from its star.',
                         speed=round(body['escape_kms'], 2)))
        said.append(Text('Wind gathers dark sand into dunes; the cold poles keep caps of ice.'))
        said.append(Text('Old southern highlands keep their craters; the northern lowlands were resurfaced and are smoother.'))
    elif kind == 'cloudy':
        if facts.get('hazy'):
            said.append(Text('Cold, yet heavy enough to keep a thick, hazy atmosphere: orange smog hides the ground.'))
        else:
            said.append(Text('Thick air under {light} times Earth’s sunlight: a runaway greenhouse hides the ground under unbroken cloud.',
                             light=round(body['insolation'], 2)))
        said.append(Text('The radar view shows the ground: volcanic plains and a few craters, all younger than about {age} billion years.',
                         age=age))
    elif kind == 'temperate':
        said.append(Text('Thick air and gentle sunlight: seas and land, deserts under the subtropical highs, and ice where the poles are cold enough.'))
    elif kind == 'giant':
        said.append(Text('A giant: no solid surface, only decks of cloud.'))
        said.append(Text('It turns once every {hours} hours: fast rotation stretches its weather into {bands} bands each side of the equator.',
                         hours=facts.get('rotation_hours'), bands=facts.get('bands')))
        clouds = {'ammonia': Text('At about {temp} K its top clouds are ammonia ice: cream and brown bands.', temp=temp),
                  'water': Text('At about {temp} K its top clouds are water: bright white bands.', temp=temp),
                  'clear': Text('At about {temp} K it has no high clouds: it looks deep blue.', temp=temp),
                  'alkali': Text('At about {temp} K sodium and potassium make it very dark.', temp=temp),
                  'silicate': Text('Hot enough for clouds of rock dust, glowing dull red.')}
        if facts.get('kind') == 'ice':
            said.append(Text('An ice giant: methane in its air absorbs red light, so it looks blue-green.'))
        else:
            said.append(clouds.get(facts.get('clouds'), clouds['ammonia']))
    if body.get('role') in ('moon', 'host_moon') and kind != 'giant':
        if body.get('locked'):
            said.append(Text('Locked to {host}: the same face always turns toward it. The disc shows that face.', host=host_text))
        else:
            said.append(Text('Not yet locked to {host}: it turns, and the disc shows one face.', host=host_text))
    return said


def body_list(world_dir) -> Dict[str, Any]:
    _cfg, bodies = catalogue(world_dir)
    choices = load_choices(world_dir)
    return {'bodies': [summary(row, choices.get(row['id'])) for row in bodies],
            'types': list(TYPES)}


MEDIA = {'map': 'image/png', 'disc': 'image/png', 'height': 'image/png', 'radar': 'image/png',
         'svg': 'image/svg+xml', 'geojson': 'application/geo+json'}


def _slug(text: str) -> str:
    import re
    return re.sub(r'[^a-z0-9]+', '-', str(text).lower()).strip('-') or 'body'


def body_file(world_dir, body_id: str, what: str) -> Tuple[bytes, str, str]:
    """One output of a body's map: ``(bytes, media type, download name)``."""
    if what not in MEDIA:
        raise ValueError(Text('Unknown body map file'))
    answer = build(world_dir, body_id)
    folder = _folder(world_dir, body_id)
    name = _slug(answer['body']['name'])
    if what in ('map', 'disc', 'height', 'radar'):
        if what not in answer['images']:
            raise LookupError(Text('This body has no radar view'))
        return (folder / f'{what}.png').read_bytes(), MEDIA[what], f'{name}-{what}.png'
    if what == 'geojson':
        return geojson(answer).encode('utf-8'), MEDIA[what], f'{name}.geojson'
    return svg(answer, (folder / 'map.png').read_bytes()).encode('utf-8'), MEDIA[what], f'{name}-map.svg'


def geojson(answer) -> str:
    """The named features as points on the body's own longitudes and latitudes."""
    features = [{'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [row['lon'], row['lat']]},
                 'properties': {key: row.get(key) for key in ('id', 'name', 'kind', 'size_km', 'meaning',
                                                              'morphology', 'age_gyr', 'height_m')
                                if row.get(key) is not None}}
                for row in answer['features']]
    return json.dumps({'type': 'FeatureCollection', 'name': answer['body']['name'],
                       'body': {'id': answer['body']['id'], 'type': answer['type'],
                                'radius_km': answer['body']['radius_km']},
                       'features': features}, ensure_ascii=False, indent=1)


#: A feature's dot on a map, its radius in pixels; the SVG's names'
#: size and an average letter's width in ems, for placing them.
DOT_RADIUS = 2.5
SVG_FONT_PX = 12.0
LABEL_EM = 0.6


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def place_label(x: float, y: float, across: float, size: float, names, dots, bounds=None):
    """Where a feature's dot and name go among the names and dots already
    drawn (boxes ``(left, top, right, bottom)``), largest feature first:
    None when its dot would sit on a name or a dot, else ``(dot, box,
    (x, y))``, its name's box and baseline start beside its dot on the first
    side clear of every name and dot (and inside ``bounds``, the picture's
    box, when given), right, left, above then below, or ``box`` None when
    none is. The viewer places them the same way
    (web/body-maps.js ``placeLabel``)."""
    reach = DOT_RADIUS + 1.5
    dot = (x - reach, y - reach, x + reach, y + reach)
    if any(_overlaps(dot, other) for other in names) or any(_overlaps(dot, other) for other in dots):
        return None
    gap = DOT_RADIUS + 2.5
    sides = ((x + gap, y + size * 0.35), (x - gap - across, y + size * 0.35),
             (x - across / 2, y - gap - size * 0.25 - 1), (x - across / 2, y + gap + size * 0.8))
    for left, base in sides:
        box = (left - 1, base - size * 0.8 - 1, left + across + 1, base + size * 0.25 + 1)
        inside = bounds is None or (box[0] >= bounds[0] and box[1] >= bounds[1]
                                    and box[2] <= bounds[2] and box[3] <= bounds[3])
        if inside and not any(_overlaps(box, other) for other in names) \
                and not any(_overlaps(box, other) for other in dots) and not _overlaps(box, dot):
            return dot, box, (left, base)
    return dot, None, None


def svg(answer, png: bytes) -> str:
    """The map with its feature names over it, as SVG text an artist can restyle."""
    import base64
    from xml.sax.saxutils import escape
    width, height = answer['size']
    rows = []
    names: List[Tuple[float, float, float, float]] = []
    dots: List[Tuple[float, float, float, float]] = []
    for row in answer['features']:
        x = (row['lon'] + 180.0) / 360.0 * width
        y = (90.0 - row['lat']) / 180.0 * height
        name = str(row.get('name', ''))
        spot = place_label(x, y, LABEL_EM * SVG_FONT_PX * len(name), SVG_FONT_PX, names, dots,
                           (0.0, 0.0, float(width), float(height)))
        if spot is None:
            continue
        dot, box, at = spot
        dots.append(dot)
        text = ''
        if box is not None:
            names.append(box)
            text = f'<text x="{at[0]:.1f}" y="{at[1]:.1f}">{escape(name)}</text>'
        rows.append(f'<g class="feature {escape(row["kind"])}"><circle cx="{x:.1f}" cy="{y:.1f}" r="{DOT_RADIUS}"/>'
                    f'{text}</g>')
    picture = base64.b64encode(png).decode('ascii')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
            f'<title>{escape(answer["body"]["name"])}</title>'
            '<style>text{font:12px sans-serif;fill:#fff;stroke:#000;stroke-width:2.5px;paint-order:stroke}'
            'circle{fill:#fff;stroke:#000}</style>'
            f'<image width="{width}" height="{height}" xlink:href="data:image/png;base64,{picture}"/>'
            f'<g id="names">{"".join(rows)}</g></svg>')
