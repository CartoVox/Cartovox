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

from . import body_surface
from .orbit import AU_KM, EARTH_GRAVITY_MS2, EARTH_RADIUS_KM, LUNAR_MASS_EARTH
from .ui_text import Text

VERSION = 1
#: The drawing's revision, in every map's cache key: a new one draws every
#: cached map again.
DRAWING = 2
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
    unknown = set(value) - set(CHOICES) - {'type', 'near_side', 'surface'}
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
    if 'surface' in value:
        surface = body_surface.clean(value['surface'])
        if surface:
            out['surface'] = surface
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


def _unit(lat: float, lon: float):
    p, l = math.radians(lat), math.radians(lon)
    return np.array([math.cos(p) * math.cos(l), math.cos(p) * math.sin(l), math.sin(p)])


def _destination(lat, lon, bearing, dist):
    """The point ``dist`` radians from (lat, lon) along ``bearing`` radians
    (clockwise from north), in degrees; any argument may be an array."""
    p1, l1 = np.radians(lat), np.radians(lon)
    p2 = np.arcsin(np.clip(np.sin(p1) * np.cos(dist) + np.cos(p1) * np.sin(dist) * np.cos(bearing), -1, 1))
    l2 = l1 + np.arctan2(np.sin(bearing) * np.sin(dist) * np.cos(p1), np.cos(dist) - np.sin(p1) * np.sin(p2))
    return np.degrees(p2), (np.degrees(l2) + 180.0) % 360.0 - 180.0


def _bearing(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    return math.atan2(math.sin(dl) * math.cos(p2),
                      math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))


def _bowl(radius_px: float, stretch: float):
    """A small bowl crater's shape, 1 deep, ``radius_px`` across its rim and
    ``stretch`` times wider east-west, averaged over each pixel."""
    import cv2
    fine = 4
    half_y = int(math.ceil(2.0 * radius_px)) + 1
    half_x = int(math.ceil(2.0 * radius_px * stretch)) + 1
    y = (np.arange(-half_y * fine, (half_y + 1) * fine) + 0.5 - fine / 2) / fine
    x = (np.arange(-half_x * fine, (half_x + 1) * fine) + 0.5 - fine / 2) / fine
    r = np.sqrt((x[None, :] / stretch) ** 2 + y[:, None] ** 2) / max(radius_px, 1e-3)
    shape = np.where(r < 1.0, -1.0 + 1.18 * r * r,
                     0.18 * np.clip(r, 1.0, None) ** -3.0 * (1.0 - _smoothstep(r - 1.0)))
    return cv2.resize(shape.astype(np.float32), (2 * half_x + 1, 2 * half_y + 1), interpolation=cv2.INTER_AREA)


#: Pit sizes are drawn in bins of these pixel diameters, and the map in
#: bands of latitude, each with its own east-west stretch.
PIT_BINS = (0.8, 1.3, 2.0, 3.2, 5.0, 8.0, 13.0)
PIT_BANDS = 16


def _pits(sphere: Sphere, lat, lon, diameter_km, depth_m):
    """Many small bowl craters at once, as a height field (m): each is an
    impulse at its pixel spread into a bowl of its size, stretched by one
    over the cosine of its latitude so it stays round on the sphere."""
    import cv2
    out = np.zeros((sphere.height, sphere.width), dtype=np.float32)
    if not len(lat):
        return out
    rows = np.clip(((90.0 - np.asarray(lat)) / 180.0 * sphere.height).astype(int), 0, sphere.height - 1)
    cols = ((np.asarray(lon) + 180.0) / 360.0 * sphere.width).astype(int) % sphere.width
    size = np.asarray(diameter_km) / sphere.km_px
    band_rows = np.linspace(0, sphere.height, PIT_BANDS + 1).astype(int)
    for low, high in zip(PIT_BINS[:-1], PIT_BINS[1:]):
        members = (size >= low) & (size < high)
        if not members.any():
            continue
        impulse = np.zeros_like(out)
        np.add.at(impulse, (rows[members], cols[members]), np.asarray(depth_m, dtype=np.float32)[members])
        radius = 0.25 * math.sqrt(low * high)
        for top, bottom in zip(band_rows[:-1], band_rows[1:]):
            middle = 90.0 - (0.5 * (top + bottom)) / sphere.height * 180.0
            kernel = _bowl(radius, min(1.0 / max(math.cos(math.radians(middle)), 1e-3), 8.0))
            ky, kx = kernel.shape[0] // 2, kernel.shape[1] // 2
            first, last = max(0, top - ky), min(sphere.height, bottom + ky)
            strip = impulse[first:last]
            if not strip.any():
                continue
            strip = cv2.copyMakeBorder(strip, 0, 0, kx, kx, cv2.BORDER_WRAP)
            spread = cv2.filter2D(strip, -1, kernel, borderType=cv2.BORDER_CONSTANT)
            out[top:bottom] += spread[top - first:bottom - first, kx:kx + sphere.width]
    return out


#: Topographic diffusion wears craters down: micrometeorites and later
#: impacts creep regolith downslope (Fassett & Thomson 2014). At a map's
#: kilometre scales the effective diffusivity is larger than theirs for
#: kilometre craters, as they found it grows with crater size; km^2/Gyr,
#: set so a 20 km crater on 3.9 Gyr lunar highlands keeps half its relief.
#: Mars's early water and wind wore its craters faster (Craddock & Maxwell
#: 1993); sublimation wears icy moons' small craters (Moore et al. 1999).
KAPPA_KM2_GYR = {'airless': 3.2, 'desert': 10.0, 'icy': 2.0}
#: Ice's density, kg/m^3, for viscous relaxation.
ICE_DENSITY = 920.0
GYR_S = 3.15576e16


def diffusion_relief(kappa: float):
    """The share of a crater's relief left after diffusion for ``age``
    Gyr: a Gaussian bump of width D/4 flattens as 1 / (1 + 32 kappa t / D^2)."""
    return lambda diameter, age: 1.0 / (1.0 + 32.0 * kappa * np.asarray(age) / np.maximum(diameter, 1e-3) ** 2)


def ice_viscosity(t_eq_k: float, heat_wm2: float) -> float:
    """An icy crust's effective viscosity, Pa s: warmer ice and a larger heat
    flow from below make it flow more easily. Set so a 100 km crater on a
    cold, quiet Callisto keeps half its relief over 4 Gyr while one on a
    once tidally heated Ganymede sags nearly flat (Dombard & McKinnon 2006;
    Bland et al. 2017)."""
    warmth = float(np.clip((t_eq_k - 60.0) / 60.0, 0.0, 1.0))
    heated = float(np.clip(math.log10(max(heat_wm2, 1e-6) / 1e-4), 0.0, 2.0))
    return 10.0 ** (26.0 - 1.5 * warmth - 0.25 * heated)


def relaxation_relief(viscosity: float, gravity_ms2: float):
    """The share of a crater's relief left after viscous relaxation: a
    wavelength of twice the diameter relaxes in 4 pi eta / (rho g lambda)
    (Parmentier & Head 1981), so the larger the crater the faster it sags."""
    def relief(diameter, age):
        wavelength = 2.0 * np.maximum(diameter, 1e-3) * 1000.0
        tau = 4.0 * math.pi * viscosity / (ICE_DENSITY * max(gravity_ms2, 0.01) * wavelength)
        return np.exp(-np.asarray(age) * GYR_S / tau)
    return relief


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


def small_craters(sphere: Sphere, rng, *, age_gyr: float, density: float, largest_km: float,
                  relief, weight=None, max_count: int = 30000):
    """The equilibrium population below the craters stamped one by one:
    N(>D) = K D^-2 from one pixel up to ``largest_km``, each with an age
    from the chronology and worn by ``relief(D, age)``. On the oldest
    ground they are at saturation, so most are old and shallow (Gault 1970;
    Hartmann 1984). ``weight`` (0..1 per pixel) thins them on younger ground."""
    area = 4.0 * math.pi * sphere.radius ** 2
    k = crater_density(age_gyr, density)
    smallest = sphere.km_px
    if k <= 0.0 or largest_km <= smallest:
        return np.zeros((sphere.height, sphere.width), dtype=np.float32), 0
    expected = k * area * (smallest ** -SFD_SLOPE - largest_km ** -SFD_SLOPE)
    if expected > max_count:
        smallest = (max_count / (k * area) + largest_km ** -SFD_SLOPE) ** (-1.0 / SFD_SLOPE)
        expected = float(max_count)
    count = int(rng.poisson(expected))
    u = rng.random(count)
    diameter = (smallest ** -SFD_SLOPE - u * (smallest ** -SFD_SLOPE - largest_km ** -SFD_SLOPE)) \
        ** (-1.0 / SFD_SLOPE)
    lat, lon = sphere.random_points(rng, count)
    produced = min(float(chronology(age_gyr)), float(chronology(SATURATION_AGE_GYR)))
    age = np.minimum(chronology_age(rng.random(count) * produced), age_gyr)
    depth = SIMPLE_DEPTH * diameter * 1000.0 * relief(diameter, age)
    if weight is not None and count:
        rows = np.clip(((90.0 - lat) / 180.0 * sphere.height).astype(int), 0, sphere.height - 1)
        cols = ((lon + 180.0) / 360.0 * sphere.width).astype(int) % sphere.width
        depth = depth * np.asarray(weight)[rows, cols]
    return _pits(sphere, lat, lon, diameter, depth), count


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


#: Secondary craters: the largest are about 4% of their primary's diameter
#: (Allen 1979) and shallower than primaries (Pike & Wilhelms 1978); they
#: fall in chains and clusters from about one to several basin radii
#: beyond the rim (Melosh 1989, ch. 6).
SECONDARY_SHARE = (0.015, 0.04)
SECONDARY_DEPTH = 0.1
#: A relaxed crater whose relief has sagged below this share is a
#: palimpsest: a bright, flat ghost of its rim (Jones et al. 2003).
PALIMPSEST_RELIEF = 0.3


def stamp_craters(sphere: Sphere, height, bright, craters, *, transition: float, gravity_ms2: float,
                  surface_age: float, rays: bool = True, ray_bright=None, seed: int = 0,
                  relief=None, relax=None, basins: bool = False,
                  palimpsest=None) -> Dict[str, List[Dict[str, Any]]]:
    """Press each crater into the height (m) and brightness fields, oldest
    first: a younger crater erases what was under its floor, older ones are
    subdued by the impacts since, young ones keep bright ejecta, and those
    younger than about a billion years keep their rays.

    ``relief(D, age)`` is the share of a crater's relief that diffusion
    leaves, and ``relax(D, age)`` the share viscous relaxation leaves on
    warm ice. With ``basins`` the largest craters throw out a blanket of
    ejecta grooved toward them and chains of secondary craters. A complex
    crater relaxed nearly flat leaves a bright disc in ``palimpsest``.
    Returns the chains and palimpsests."""
    rng = np.random.default_rng([seed, len(craters['diameter'])])
    found: Dict[str, List[Dict[str, Any]]] = {'catenae': [], 'palimpsests': []}
    pits: List[Tuple[float, float, float, float]] = []
    for lat, lon, diameter, age in zip(craters['lat'], craters['lon'], craters['diameter'], craters['age']):
        morph, depth, rim = crater_shape(float(diameter), transition, gravity_ms2)
        radius = 0.5 * float(diameter) / sphere.radius
        rows, cols, dist, bearing = sphere.window(float(lat), float(lon), min(3.0 * radius, math.pi))
        x = dist / radius
        if relief is None:
            subdued = 1.0 - 0.55 * (float(age) / max(surface_age, 4.5)) ** 1.5
        else:
            subdued = float(relief(float(diameter), float(age)))
        sagged = float(relax(float(diameter), float(age))) if relax is not None else 1.0
        subdued *= sagged
        profile = crater_profile(x, morph, depth, rim)
        big = basins and float(diameter) >= PEAK_RING * transition
        if big:
            # Ejecta scours radial grooves and ridges into the blanket round
            # a basin, like the Imbrium sculpture (Wilhelms 1987).
            twist = float(rng.uniform(0.0, 2.0 * math.pi))
            grooves = np.cos(48.0 * bearing + 2.5 * np.sin(3.0 * bearing + twist))
            blanket = (x > 1.0) * np.clip(x, 1.0, None) ** -2.0 * (1.0 - _smoothstep((x - 1.8) / 0.8))
            profile = profile + 0.5 * rim * grooves * blanket
        profile = profile * subdued
        erase = 0.85 * (1.0 - _smoothstep((x - 0.85) / 0.35))
        patch = height[rows, cols]
        height[rows, cols] = patch * (1.0 - erase) + profile
        if palimpsest is not None and morph != 'simple' and sagged < PALIMPSEST_RELIEF:
            ghost = (1.0 - _smoothstep((x - 0.9) / 0.4)) * (1.0 - sagged / PALIMPSEST_RELIEF)
            palimpsest[rows, cols] = np.maximum(palimpsest[rows, cols], ghost)
            found['palimpsests'].append({'kind': 'facula', 'lat': round(float(lat), 2),
                                         'lon': round(float(lon), 2), 'size_km': round(float(diameter), 1),
                                         'age_gyr': round(float(age), 2)})
        if big and morph == 'multi_ring':
            for _chain in range(int(rng.integers(8, 15))):
                heading = float(rng.uniform(0.0, 2.0 * math.pi))
                size = float(diameter) * float(rng.uniform(*SECONDARY_SHARE))
                if size < 0.8 * sphere.km_px:
                    continue
                start = float(diameter) * 0.5 * float(rng.uniform(1.8, 3.5))
                count = int(rng.integers(4, 10))
                along = start + size * np.arange(count) * rng.uniform(0.8, 1.2, count)
                reach = np.minimum(along / sphere.radius, 0.9 * math.pi)
                drift = heading + rng.normal(0.0, 0.01, count)
                plat, plon = _destination(float(lat), float(lon), drift, reach)
                share = relief(size, float(age)) if relief is not None else subdued
                for a, b in zip(plat, plon):
                    pits.append((float(a), float(b), size, SECONDARY_DEPTH * size * 1000.0 * float(share)))
                mid = count // 2
                found['catenae'].append({'kind': 'catena', 'lat': round(float(plat[mid]), 2),
                                         'lon': round(float(plon[mid]), 2),
                                         'size_km': round(float(along[-1] - along[0] + size), 1)})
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
    if pits:
        plat, plon, size, depth = (np.array(column) for column in zip(*pits))
        height += _pits(sphere, plat, plon, size, depth)
    return found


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


#: Global contraction: a rocky one-plate planet shrinks as it cools, and
#: the more so the larger it is and the larger its iron core. Mercury has
#: shrunk by up to 7 km in radius and the Moon by about 100 m (Watters et
#: al. 2009, 2010; Byrne et al. 2014). The scarps' relief is about half
#: their throw, which is some 0.7% of their length (Watters et al. 2000).
SCARP_RELIEF_PER_LENGTH = 3.5e-3
MERCURY_RADIUS_KM = 2439.7


def contraction(body) -> float:
    """How strongly an airless rock has contracted, 0 (the Moon) to 1
    (Mercury), from its size or its density (its core's share)."""
    radius_m = body['radius_km'] * 1000.0
    density = body['mass_earth'] * EARTH_MASS_KG / (4.0 / 3.0 * math.pi * radius_m ** 3) / 1000.0
    by_size = (body['radius_km'] - 1800.0) / (MERCURY_RADIUS_KM - 1800.0)
    by_core = (density - 3.8) / 1.6
    return float(np.clip(max(by_size, by_core), 0.0, 1.0))


def _scarps(sphere: Sphere, height, rng, strength: float) -> List[Dict[str, Any]]:
    """Lobate scarps: arcs of thrust fault where the crust was pushed over
    itself, a steep face on one side and a gentle back slope on the other,
    highest in the middle. Near the equator they run mostly north-south, as
    Mercury's do (Watters et al. 2015)."""
    count = int(np.clip(round(40.0 * strength * (sphere.radius / MERCURY_RADIUS_KM) ** 2), 0, 60))
    radius = sphere.radius
    found = []
    for _ in range(count):
        lat, lon = (float(v[0]) for v in sphere.random_points(rng, 1))
        length = min(float(rng.uniform(200.0, 900.0)), 0.8 * radius)
        azimuth = float(rng.normal(0.0, 0.35)) if abs(lat) < 50.0 else float(rng.uniform(0.0, math.pi))
        arc = length / radius
        rho = arc / float(rng.uniform(0.3, 0.8))
        side = 1.0 if rng.random() < 0.5 else -1.0
        relief = strength * SCARP_RELIEF_PER_LENGTH * length * 1000.0 * float(rng.uniform(0.6, 1.2))
        back = max(0.12 * length, 2.5 * sphere.km_px)
        middle = _unit(lat, lon)
        p, l = math.radians(lat), math.radians(lon)
        north = np.array([-math.sin(p) * math.cos(l), -math.sin(p) * math.sin(l), math.cos(p)])
        east = np.array([-math.sin(l), math.cos(l), 0.0])
        along_dir = north * math.cos(azimuth) + east * math.sin(azimuth)
        pole = middle * math.cos(rho) + side * np.cross(middle, along_dir) * math.sin(rho)
        u = middle - middle.dot(pole) * pole
        u /= np.linalg.norm(u)
        v = np.cross(pole, u)
        half = 0.5 * arc / max(math.sin(rho), 1e-3)
        rows, cols, _dist, _ = sphere.window(lat, lon, min(0.5 * arc + (back + 2.0 * sphere.km_px) / radius,
                                                           math.pi))
        points = sphere.xyz[rows][:, cols]
        inward = (rho - np.arccos(np.clip(points @ pole.astype(np.float32), -1.0, 1.0))) * radius
        around = np.arctan2(points @ v.astype(np.float32), points @ u.astype(np.float32))
        taper = np.sqrt(np.clip(1.0 - (around / half) ** 2, 0.0, 1.0))
        face = _smoothstep((inward + 0.7 * sphere.km_px) / (1.4 * sphere.km_px))
        slope = np.clip(1.0 - np.maximum(inward, 0.0) / back, 0.0, 1.0) ** 1.5
        height[rows, cols] += (relief * taper * face * slope).astype(np.float32)
        found.append({'kind': 'rupes', 'lat': round(lat, 2), 'lon': round(lon, 2),
                      'size_km': round(length, 1), 'height_m': round(relief)})
    return sorted(found, key=lambda row: -row['size_km'])


def airless(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Moon- or Mercury-like: highlands saturated with craters worn soft by
    age, basins wrapped in grooved ejecta and chains of secondaries, dark
    basalt wrinkled by ridges in the oldest low basins, and on a large or
    iron-rich body the lobate scarps of a shrinking planet."""
    g = body['gravity_ms2']
    age = float(choices.get('crater_age_gyr', 4.4))
    density = choices.get('crater_density', 1.0)
    transition = transition_km(g)
    # Only the longest waves are left to the crust's uneven thickness:
    # every shorter shape is an impact or a fault.
    height = (fbm(sphere, seed, 1.2, 3) * 1200.0).astype(np.float32)
    bright = (0.05 * fbm(sphere, seed + 1, 6.0, 4)).astype(np.float32)
    craters = crater_population(rng, sphere, age_gyr=age, density=density)
    relief = diffusion_relief(KAPPA_KM2_GYR['airless'])
    default_share = MARE_SHARE * float(np.clip((sphere.radius - 500.0) / 1000.0, 0.0, 1.0))
    mare_share = float(choices.get('mare_share', default_share))
    if age < MARE_AGE_GYR + 0.2:
        mare_share = float(choices.get('mare_share', 0.0))
    near = bool(choices.get('near_side', body.get('locked', False))) and bool(body.get('locked'))
    old = ages_of(craters, False, MARE_AGE_GYR)
    found = stamp_craters(sphere, height, bright, old, transition=transition, gravity_ms2=g, surface_age=age,
                          seed=seed, relief=relief, basins=True)
    mare = np.zeros(height.shape, dtype=bool)
    ridges = np.zeros(height.shape, dtype=bool)
    if mare_share > 0.0:
        mare, ridges = _flood(sphere, height, old, transition, mare_share, near, seed)
    strength = contraction(body)
    scarps = _scarps(sphere, height, rng, strength) if strength > 0.0 else []
    young = ages_of(craters, True, MARE_AGE_GYR)
    bright_young = np.zeros_like(bright)
    later = stamp_craters(sphere, height, bright_young, young, transition=transition, gravity_ms2=g,
                          surface_age=age, seed=seed + 1, relief=relief, basins=True)
    # Below the craters drawn one by one, the equilibrium crowd of small
    # ones; the maria have gathered only what fell after they cooled.
    smallest = float(craters['diameter'].min()) if len(craters['diameter']) else 2.5 * sphere.km_px
    since = min(1.0, float(chronology(MARE_AGE_GYR) / chronology(max(age, MARE_AGE_GYR))))
    pitted, small = small_craters(sphere, rng, age_gyr=age, density=density, largest_km=smallest,
                                  relief=relief, weight=np.where(mare, since, 1.0))
    height += pitted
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
    features += _regions(sphere, ridges, 0.0002, 'dorsum', 3)
    features += scarps[:4]
    chains = sorted(found['catenae'] + later['catenae'], key=lambda row: -row['size_km'])
    features += chains[:3]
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
             if len(craters['diameter']) > 20 else None,
             'small_craters': small, 'saturated': age >= SATURATION_AGE_GYR,
             'catenae': len(chains), 'wrinkle_ridges': bool(ridges.any()),
             'scarps': len(scarps), 'contraction': round(strength, 3)}
    return Surface(colour, height, features, legend, facts)


#: Wrinkle ridges ring a flooded basin at about two thirds of its radius,
#: where the sagging load of lava is compressed (Solomon & Head 1980), and
#: wind across the open maria; they stand a few hundred metres high
#: (Watters 1988).
WRINKLE_M = 220.0


def _flood(sphere: Sphere, height, craters, transition, share, near, seed):
    """Dark basalt fills the lowest ground of the old basins until it covers
    ``share`` of the surface; on a locked moon with near-side maria the
    thinner crust facing the host lets it through there first, as on the
    Moon (Wieczorek et al. 2006). Returns the maria and their wrinkle ridges."""
    import cv2
    smooth = sphere.blur(height, max(2.0, sphere.width / 120.0))
    mean = float((smooth * sphere.weight).sum() / sphere.weight.sum())
    spread = float(np.sqrt((((smooth - mean) ** 2) * sphere.weight).sum() / sphere.weight.sum())) or 1.0
    basins = np.zeros(height.shape, dtype=np.float32)
    rings = np.zeros(height.shape, dtype=np.float32)
    for lat, lon, diameter in zip(craters['lat'], craters['lon'], craters['diameter']):
        if diameter < PEAK_RING * transition:
            continue
        radius = 0.5 * float(diameter) / sphere.radius
        rows, cols, dist, bearing = sphere.window(float(lat), float(lon), radius)
        x = dist / radius
        basins[rows, cols] = np.maximum(basins[rows, cols], (x < 0.9).astype(np.float32))
        wobble = 0.06 * np.sin(5.0 * bearing + float(lat) + float(lon))
        rings[rows, cols] = np.maximum(rings[rows, cols], np.exp(-((x - 0.68 - wobble) / 0.04) ** 2))
    score = -(smooth - mean) / spread + 1.2 * basins + 0.8 * fbm(sphere, seed + 11, 3.0, 4)
    if near:
        score = score + 3.0 * sphere.xyz[..., 0]
    level = _weighted_quantile(score, sphere.weight, share)
    mare = (score >= level).astype(np.uint8)
    mare = cv2.morphologyEx(mare, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    ridge = np.zeros(height.shape, dtype=np.float32)
    count, labels = cv2.connectedComponents(mare.astype(np.uint8), connectivity=8)
    if count > 1:
        sums = np.bincount(labels.ravel(), weights=height.ravel(), minlength=count)
        sizes = np.maximum(np.bincount(labels.ravel(), minlength=count), 1)
        floor = (sums / sizes)[labels] - 0.3 * spread
        sinuous = 1.0 - _smoothstep(np.abs(fbm(sphere, seed + 12, 5.0, 3)) / 0.03)
        ridge = np.maximum(0.8 * sinuous, rings)
        height[mare] = (floor + WRINKLE_M * ridge)[mare]
    return mare, (ridge > 0.5) & mare


#: A big icy moon whose tides heat it by more than this, W/m^2, but not
#: enough to keep it active today was heated in the past: a resonance
#: passage is thought to have cracked Ganymede into its bright, grooved
#: lanes (Showman & Malhotra 1997). Callisto, never heated, has none.
PAST_ICE_HEAT = 1e-3
#: Bright grooved terrain lies a few hundred metres below the dark
#: (Pappalardo et al. 2004); furrows in the dark terrain are the arcs of
#: an ancient impact, some 50 km apart (Galileo Regio, Schenk & McKinnon 1987).
BRIGHT_DROP_M = 300.0
FURROW_KM = 55.0
#: Europa: chaos covers about a fifth of its surface (Figueredo & Greeley
#: 2004), rafts of ridged plains adrift in a lumpy matrix that stands a
#: little above the plains (Schmidt et al. 2011); double ridges some
#: 100-300 m high cover the plains between (Kattenhorn & Hurford 2009).
CHAOS_SHARE = 0.2
CHAOS_LIFT_M = 150.0
RIDGED_M = 60.0


def _two_nearest(points, centres):
    """For each point, the nearest and second-nearest of ``centres`` and
    the angular distance to the boundary between them (radians)."""
    dots = points @ centres.T.astype(np.float32)
    first = np.argmax(dots, axis=-1)
    best = np.take_along_axis(dots, first[..., None], -1)[..., 0]
    np.put_along_axis(dots, first[..., None], -np.inf, -1)
    second = np.argmax(dots, axis=-1)
    runner = np.take_along_axis(dots, second[..., None], -1)[..., 0]
    gap = np.linalg.norm(centres[first] - centres[second], axis=-1)
    return first, second, (best - runner) / np.maximum(gap, 1e-6)


def icy(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Europa, Ganymede, Callisto or Enceladus: on a tidally flexed crust,
    ridged plains broken by chaos and cut by long lineae; on a once-heated
    big moon, bright grooved lanes between polygons of dark, furrowed,
    cratered crust; on a cold quiet one, craters everywhere, the largest
    relaxed flat on warm ice; tiger stripes on a small active moon."""
    import cv2
    g = body['gravity_ms2']
    heat = float(body.get('tidal_heat_wm2', 0.0))
    active = heat >= ACTIVE_ICE_HEAT
    default_age = 0.1 if heat >= 3 * ACTIVE_ICE_HEAT else (1.0 if active else 4.0)
    age = float(choices.get('crater_age_gyr', default_age))
    density = choices.get('crater_density', 1.0)
    transition = transition_km(g, icy=True)
    height = (fbm(sphere, seed, 1.5, 3) * 500.0).astype(np.float32)
    bright = np.zeros(height.shape, dtype=np.float32)
    grooved = sphere.radius > 1000.0 and not active and heat >= PAST_ICE_HEAT
    stripes = active and sphere.radius < 400.0
    europan = active and not stripes
    ice_share = float(choices.get('ice_share', 0.6 if grooved else (0.9 if active else 0.3)))
    craters = crater_population(rng, sphere, age_gyr=age, density=density)
    viscosity = ice_viscosity(body['t_eq_k'], heat)
    relief = diffusion_relief(KAPPA_KM2_GYR['icy'])
    sag = relaxation_relief(viscosity, g)
    clean = np.zeros(height.shape, dtype=np.float32)
    ridged = np.zeros(height.shape, dtype=np.float32)
    features: List[Dict[str, Any]] = []
    if grooved:
        # Bright lanes of younger, grooved ice run along the edges of
        # polygons of the dark old crust; each swath of grooves runs along
        # its lane, turned a little its own way, so sets meet at angles
        # (Pappalardo et al. 2004).
        centres = rng.normal(size=(24, 3))
        centres /= np.linalg.norm(centres, axis=1, keepdims=True)
        first, second, edge = _two_nearest(sphere.xyz, centres)
        edge = edge + 0.08 * fbm(sphere, seed + 21, 4.0, 4)
        cut = _weighted_quantile(edge, sphere.weight, 1.0 - ice_share)
        clean = _smoothstep((cut - edge) / 0.012).astype(np.float32)
        swaths = rng.normal(size=(60, 3))
        swaths /= np.linalg.norm(swaths, axis=1, keepdims=True)
        swath = np.argmax(sphere.xyz @ swaths.T.astype(np.float32), axis=-1)
        turn = rng.uniform(-0.6, 0.6, 60)[swath][..., None]
        across = centres[second] - centres[first]
        across /= np.maximum(np.linalg.norm(across, axis=-1, keepdims=True), 1e-6)
        axis = swaths[swath]
        turned = (across * np.cos(turn) + np.cross(axis, across) * np.sin(turn)
                  + axis * (axis * across).sum(-1, keepdims=True) * (1.0 - np.cos(turn)))
        phase = np.einsum('hwk,hwk->hw', sphere.xyz, turned.astype(np.float32))
        wave = max(4.0 * sphere.km_px, 8.0) / sphere.radius
        swell = 0.5 + 0.5 * fbm(sphere, seed + 22, 6.0, 3)
        height += clean * (swell * 90.0 * np.sin(2.0 * math.pi * phase / wave) - BRIGHT_DROP_M)
        # Furrows: the arcs of an ancient impact, kept only in the dark
        # terrain, which the bright lanes later cut.
        dark_centres = [c for c in centres
                        if clean[sphere.pixel(math.degrees(math.asin(c[2])),
                                              math.degrees(math.atan2(c[1], c[0])))] < 0.5]
        if dark_centres:
            c = dark_centres[0]
            flat, flon = math.degrees(math.asin(c[2])), math.degrees(math.atan2(c[1], c[0]))
            towards = float(rng.uniform(0.0, 2.0 * math.pi))
            rows, cols, dist, bearing = sphere.window(flat, flon, 0.7)
            spacing = FURROW_KM / sphere.radius
            ring = np.abs((dist / spacing) % 1.0 - 0.5) * 2.0
            arcs = _smoothstep((ring - 0.75) / 0.25) * (dist > 0.15) * (1.0 - _smoothstep((dist - 0.55) / 0.15))
            arcs = arcs * _smoothstep((np.cos(bearing - towards) + 0.2) / 0.4)
            height[rows, cols] -= (200.0 * arcs * (1.0 - clean[rows, cols])).astype(np.float32)
            alat, alon = _destination(flat, flon, towards, 0.35)
            features.append({'kind': 'fossae', 'lat': round(float(alat), 2), 'lon': round(float(alon), 2),
                             'size_km': round(0.8 * sphere.radius, 1)})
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
    if europan:
        # Ridged plains: set after set of ridges, each set dominant over
        # its own patches of the crust.
        wave = max(4.0 * sphere.km_px, 8.0) / sphere.radius
        warp = fbm(sphere, seed + 23, 3.0, 3)
        for k in range(4):
            d = rng.normal(size=3).astype(np.float32)
            d /= np.linalg.norm(d)
            u = (sphere.xyz @ d) / wave + 0.5 * warp * (k + 1)
            crest = np.abs(u % 1.0 - 0.5) * 2.0
            domain = _smoothstep(2.5 * fbm(sphere, seed + 24 + k, 2.0, 2) + 0.5)
            ridged = np.maximum(ridged, _smoothstep((crest - 0.8) / 0.2) * domain)
        height += ridged * RIDGED_M
    palimpsest = np.zeros(height.shape, dtype=np.float32)
    found = stamp_craters(sphere, height, bright, craters, transition=transition, gravity_ms2=g,
                          surface_age=age, seed=seed, relief=relief, relax=sag, basins=True,
                          palimpsest=palimpsest)
    smallest = float(craters['diameter'].min()) if len(craters['diameter']) else 2.5 * sphere.km_px
    pitted, small = small_craters(sphere, rng, age_gyr=age, density=density, largest_km=smallest,
                                  relief=relief, weight=1.0 - 0.8 * clean if grooved else None)
    height += pitted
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
    chaos = np.zeros(height.shape, dtype=np.float32)
    if europan:
        # Chaos, last of all: the crust breaks over warm ice into rafts that
        # keep their ridges, adrift in a lumpy matrix that buries the rest.
        share = float(np.clip(CHAOS_SHARE * (1.0 + 0.5 * math.log10(heat / (5 * ACTIVE_ICE_HEAT))), 0.05, 0.4))
        patches = fbm(sphere, seed + 31, 3.5, 5)
        level = _weighted_quantile(patches, sphere.weight, share)
        chaos = _smoothstep((patches - level) / 0.03).astype(np.float32)
        rafts = _smoothstep((fbm(sphere, seed + 32, 16.0, 2) - 0.15) / 0.05)
        matrix = CHAOS_LIFT_M + 60.0 * fbm(sphere, seed + 33, 30.0, 2)
        loose = chaos * (1.0 - rafts)
        height = (height * (1.0 - loose) + matrix * loose + CHAOS_LIFT_M * chaos * rafts).astype(np.float32)
        ridge = ridge * (1.0 - loose)
        features += [dict(row, kind='chaos') for row in _regions(sphere, chaos > 0.5, 0.001, 'chaos', 3)]
    tint = fbm(sphere, seed + 3, 5.0, 4)
    old = _mix(_rgb((128, 116, 104)), _rgb((150, 140, 128)), 0.5 + 0.5 * tint)
    ice = _mix(_rgb((200, 204, 210)), _rgb((214, 208, 196)), 0.5 + 0.5 * tint)
    colour = _mix(old, ice, sphere.blur(clean, 1.0))
    colour = _mix(colour, _rgb((150, 96, 70)), np.clip(ridge * 0.9, 0, 1))
    if europan:
        colour = _mix(colour, _rgb((166, 122, 98)), np.clip(sphere.blur(loose, 1.0) * 0.75, 0, 1))
    if stripes:
        polar = sphere.lat[:, None] < -78
        colour = _mix(colour, _rgb((132, 160, 190)), np.clip(ridge * 1.2, 0, 1) * polar)
    # A palimpsest is brighter than the crust round it: fresh ice welled up
    # as the crater sagged (Jones et al. 2003).
    colour = _mix(colour, _rgb((214, 212, 204)), np.clip(palimpsest * 0.55, 0, 1))
    colour = colour * (1.0 + bright[..., None])
    features += _largest_craters(craters, transition, 8, 4.0 * sphere.km_px)
    ghosts = sorted(found['palimpsests'], key=lambda row: -row['size_km'])
    features += ghosts[:3]
    features += sorted(found['catenae'], key=lambda row: -row['size_km'])[:2]
    legend = [('#e4e6e8', Text('Clean ice')), ('#8a7c6e', Text('Older, darker crust')),
              ('#966046', Text('Lineae: ridges and cracks'))]
    if europan:
        legend.append(('#a67a62', Text('Chaos: rafts in a lumpy matrix')))
    if stripes:
        legend.append(('#84a0be', Text('Tiger stripes')))
    facts = {'craters': int(len(craters['diameter'])), 'age_gyr': age, 'active': active,
             'grooved': grooved, 'tiger_stripes': stripes, 'transition_km': transition,
             'chaos_share': round(sphere.share(chaos > 0.5), 4), 'ridged_plains': europan,
             'palimpsests': len(ghosts), 'viscosity_pa_s': viscosity, 'small_craters': small,
             'relaxed': bool(sag(100.0, age) < 0.5)}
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


#: Smith et al. (1999): MOLA found the northern lowlands some 3-6 km below
#: the southern highlands, and the boundary no line of latitude but the
#: rim of a giant northern basin, an ellipse about 10,600 by 8,500 km
#: (Andrews-Hanna et al. 2008): here a cap some 60 degrees across, its
#: centre 55-75 degrees north.
DICHOTOMY_M = 4500.0
#: Tharsis: a rise some 5,000 km across and 7 km above its surroundings,
#: on the dichotomy boundary, with three shields in a line across its crest,
#: the tallest volcano off its flank and a broad low one to the north
#: (Carr 2006). Valles Marineris runs radially away from it for 4,000 km
#: and up to 7 km deep; radial graben ring it (Banerdt et al. 1992).
RISE_M = 7000.0
CANYON_M = 7000.0
GRABEN_M = 400.0
#: Outflow channels: floods from collapsed ground at the canyon's end cut
#: channels 1-2 km deep down into the lowlands (Baker 1982; Carr 2006).
CHANNEL_M = 2000.0
#: Polar layered deposits: domes of ice and dust some 3 km thick, cut by
#: spiral troughs that winds turned by the planet's spin carve (Smith &
#: Holt 2010).
LAYERED_M = 3000.0
TROUGH_M = 450.0
#: Hellas and Argyre: the two great basins of the southern highlands, as a
#: share of the planet's radius in diameter.
GREAT_BASINS = ((0.68, -40.0, 180.0), (0.53, -48.0, 60.0))


def _descend(sphere: Sphere, guide, lowland, lat: float, lon: float, steps: int = 500):
    """The path water takes from (lat, lon) down ``guide`` (a smoothed
    height): always to the lowest unvisited neighbour, straight on across a
    hollow, until it has run well into the lowlands."""
    row, col = sphere.pixel(lat, lon)
    seen = {(row, col)}
    path = [(row, col)]
    heading = (1, 0)
    inside = 0
    for _ in range(steps):
        best = None
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                r, c = row + dr, (col + dc) % sphere.width
                if (dr or dc) and 0 <= r < sphere.height and (r, c) not in seen:
                    if best is None or guide[r, c] < guide[best]:
                        best = (r, c)
        if best is None:
            break
        if guide[best] > guide[row, col]:
            r, c = row + heading[0], (col + heading[1]) % sphere.width
            if 0 <= r < sphere.height and (r, c) not in seen:
                best = (r, c)
        heading = (best[0] - row, (best[1] - col + sphere.width // 2) % sphere.width - sphere.width // 2)
        row, col = best
        seen.add(best)
        path.append(best)
        inside = inside + 1 if lowland[row, col] > 0.97 else 0
        if inside > 15:
            break
    rows, cols = np.array(path).T
    return sphere.lat[rows], sphere.lon[cols]


def _trace(image, sphere: Sphere, lat, lon, widest_px: float, value: int = 255, taper=None):
    """Draw a path of points as segments whose width follows ``taper``
    (0..1 along it; by default widest in the middle)."""
    count = len(lat)
    for start in range(0, count - 1, 10):
        part = slice(start, min(start + 11, count))
        middle = min(start + 5, count - 1) / max(count - 1, 1)
        share = math.sin(math.pi * middle) ** 0.6 if taper is None else taper(middle)
        _polyline(image, sphere, lat[part], lon[part], value, max(1, int(round(widest_px * share))))


def desert(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Mars: smooth northern lowlands below old cratered southern highlands,
    a volcanic rise on the boundary with its shields and radial graben, a
    canyon system running away from it, outflow channels from its end into
    the lowlands, layered polar domes cut by spiral troughs, and dunes in
    the basins."""
    import cv2
    g = body['gravity_ms2']
    age = float(choices.get('crater_age_gyr', 4.0))
    density = choices.get('crater_density', 1.0)
    transition = transition_km(g)
    radius = sphere.radius
    warp = fbm(sphere, seed, 1.5, 4)
    # The dichotomy: a giant northern basin.
    north_lat, north_lon = float(rng.uniform(55.0, 75.0)), float(rng.uniform(-180.0, 180.0))
    reach = float(rng.uniform(1.05, 1.2))
    apart = np.arccos(np.clip(sphere.xyz @ _unit(north_lat, north_lon).astype(np.float32), -1.0, 1.0))
    lowland = _smoothstep((reach + 0.15 * warp - apart) / 0.12 + 0.5)
    height = (fbm(sphere, seed + 1, 2.0, 4) * 900.0 * (1.0 - 0.75 * lowland)
              - DICHOTOMY_M * lowland).astype(np.float32)
    # The volcanic rise, on the boundary.
    rise_lat, rise_lon = (float(v) for v in _destination(north_lat, north_lon,
                                                          math.pi + float(rng.uniform(-0.5, 0.5)), reach - 0.05))
    _rows, _cols, rise_dist, _ = sphere.window(rise_lat, rise_lon, math.pi)
    height += (RISE_M * np.exp(-(rise_dist / 0.45) ** 2)).astype(np.float32)
    upslope = _bearing(rise_lat, rise_lon, north_lat, north_lon)
    tallest = min(22000.0 * 3.71 / max(g, 0.3), 40000.0)
    line = upslope + float(rng.uniform(-0.7, 0.7))
    side = 1.0 if rng.random() < 0.5 else -1.0
    vents = [(line, k * 0.2, float(rng.uniform(380.0, 500.0)), tallest * float(rng.uniform(0.5, 0.7)), False)
             for k in (-1, 0, 1)]
    vents.append((upslope - side * float(rng.uniform(1.3, 1.9)), 0.42, 600.0, tallest, True))
    vents.append((upslope + float(rng.uniform(-0.3, 0.3)), 0.45, 1000.0, 0.3 * tallest, False))
    shields = []
    for heading, away, size, tall, escarped in vents:
        a, b = (float(v) for v in _destination(rise_lat, rise_lon, heading, away))
        size = min(size, radius)
        rows, cols, dist, _ = sphere.window(a, b, size / radius)
        x = dist * radius / (0.5 * size)
        cone = tall * np.clip(1.0 - x, 0.0, None) ** 1.3
        if escarped:
            # The tallest stands on a cliff several kilometres high, as
            # Olympus Mons does.
            cone = cone + 0.25 * tall * _smoothstep((1.0 - x) / 0.05)
        cone = cone - 0.12 * tall * (1.0 - _smoothstep((x - 0.07) / 0.03))
        height[rows, cols] += cone.astype(np.float32)
        shields.append({'kind': 'mons', 'lat': round(a, 2), 'lon': round(b, 2),
                        'size_km': round(size, 1), 'height_m': round(tall)})
    shields.sort(key=lambda row: -row['height_m'])
    # Craters: buried on the lowlands and the young lavas of the rise; the
    # larger buried ones still show as faint rings (Frey et al. 2002).
    craters = crater_population(rng, sphere, age_gyr=age, density=density)
    for share, lat, turn in GREAT_BASINS:
        a = lat + float(rng.uniform(-6.0, 6.0))
        b = (rise_lon + turn + float(rng.uniform(-25.0, 25.0)) + 180.0) % 360.0 - 180.0
        for key, value in (('lat', a), ('lon', b), ('diameter', share * radius), ('age', min(age, 4.05))):
            craters[key] = np.concatenate([[value], craters[key]])
    order = np.argsort(-craters['age'], kind='stable')
    craters = {key: value[order] for key, value in craters.items()}
    relief = diffusion_relief(KAPPA_KM2_GYR['desert'])
    ghosts = {key: np.zeros(0) for key in craters}
    if len(craters['lat']):
        where = np.array([sphere.pixel(a, b) for a, b in zip(craters['lat'], craters['lon'])])
        flooded = np.maximum(lowland[where[:, 0], where[:, 1]],
                             (rise_dist[where[:, 0], where[:, 1]] < 0.4).astype(np.float32)) > 0.5
        since = chronology(3.0) / chronology(max(age, 3.0))
        buried = flooded & (rng.random(len(flooded)) >= since)
        large = craters['diameter'] >= 6.0 * sphere.km_px
        ghosts = {key: value[buried & large] for key, value in craters.items()}
        craters = {key: value[~buried] for key, value in craters.items()}
    bright = np.zeros(height.shape, dtype=np.float32)
    stamp_craters(sphere, height, bright, ghosts, transition=transition, gravity_ms2=g, surface_age=age,
                  rays=False, seed=seed + 2, relief=lambda d, a: 0.12 * relief(d, a))
    # The lowland plains are the smoothest ground on the planet
    # (Kreslavsky & Head 2000).
    height = (height * (1.0 - 0.8 * lowland) + sphere.blur(height, 3.0) * 0.8 * lowland).astype(np.float32)
    found = stamp_craters(sphere, height, bright, craters, transition=transition, gravity_ms2=g,
                          surface_age=age, rays=False, seed=seed, relief=relief, basins=True)
    smallest = float(craters['diameter'].min()) if len(craters['diameter']) else 2.5 * sphere.km_px
    young = np.maximum(lowland, np.exp(-(rise_dist / 0.4) ** 2))
    pitted, small = small_craters(sphere, rng, age_gyr=age, density=density, largest_km=smallest,
                                  relief=relief, weight=1.0 - 0.85 * young)
    height += pitted
    # Water runs down the regional slope toward the northern basin, round
    # the craters and not into the canyon cut later.
    guide = sphere.blur(height, 8.0) + 800.0 * apart + 500.0 * fbm(sphere, seed + 6, 6.0, 3)
    # Radial graben round the rise.
    graben = np.zeros((sphere.height, sphere.width), dtype=np.uint8)
    for _ in range(14):
        heading = float(rng.uniform(0.0, 2.0 * math.pi))
        glat, glon = _destination(rise_lat, rise_lon, heading, np.linspace(0.3, float(rng.uniform(0.6, 0.9)), 60))
        _polyline(graben, sphere, glat, glon, 255, 1)
    height -= cv2.GaussianBlur(graben.astype(np.float32) / 255.0, (0, 0), 0.7) * GRABEN_M
    fossae_lat, fossae_lon = (float(v) for v in _destination(rise_lat, rise_lon, upslope + math.pi, 0.6))
    # The canyon system, radial to the rise: parallel troughs widest in the
    # middle, a labyrinth of short ones where it starts.
    canyon = np.zeros((sphere.height, sphere.width), dtype=np.uint8)
    maze = np.zeros_like(canyon)
    heading = upslope + side * (0.5 * math.pi + float(rng.uniform(0.1, 0.35)))
    length = min(0.2 * 2.0 * math.pi * radius, 4500.0) / radius
    along = np.linspace(0.0, 1.0, 200)
    out = 0.2 + along * length
    turn = heading + 0.05 * np.sin(along * 7.0 + float(rng.uniform(0.0, 6.0)))
    widest = max(2.0, 250.0 / sphere.km_px)
    for offset, share, first, last in ((0.0, 1.0, 0, 200), (1.0, 0.5, 40, 160), (-0.9, 0.4, 60, 150)):
        lateral = offset * 1.3 * widest * sphere.km_px / radius / np.maximum(np.sin(out), 0.2)
        clat, clon = _destination(rise_lat, rise_lon, turn + lateral, out)
        _trace(canyon, sphere, clat[first:last], clon[first:last], widest * share)
    clat, clon = _destination(rise_lat, rise_lon, turn, out)
    for _ in range(10):
        start_lat, start_lon = _destination(float(clat[0]), float(clon[0]), float(rng.uniform(0, 2 * math.pi)),
                                            float(rng.uniform(0.0, 0.08)))
        mlat, mlon = _destination(float(start_lat), float(start_lon), float(rng.uniform(0, 2 * math.pi)),
                                  np.linspace(0.0, float(rng.uniform(0.03, 0.08)), 20))
        _polyline(maze, sphere, mlat, mlon, 255, int(rng.integers(1, 3)))
    trough = cv2.GaussianBlur(canyon.astype(np.float32) / 255.0, (0, 0), 2.0)
    maze_trough = cv2.GaussianBlur(maze.astype(np.float32) / 255.0, (0, 0), 1.2)
    height -= trough * CANYON_M + maze_trough * 0.5 * CANYON_M
    # Floods burst from the canyon's end and from collapsed ground beside
    # it, and ran down into the lowlands.
    end_lat, end_lon = float(clat[-1]), float(clon[-1])
    rows, cols, dist, _ = sphere.window(end_lat, end_lon, 0.08)
    height[rows, cols] -= (1200.0 * np.exp(-(dist / 0.05) ** 2)).astype(np.float32)
    channels = np.zeros_like(canyon)
    floods = []
    sources = [(end_lat, end_lon)] + [tuple(float(v) for v in _destination(
        end_lat, end_lon, float(rng.uniform(0, 2 * math.pi)), float(rng.uniform(0.08, 0.15)))) for _ in range(2)]
    channel_px = max(2.0, 120.0 / sphere.km_px)
    for a, b in sources:
        flat, flon = _descend(sphere, guide, lowland, a, b)
        if len(flat) < 8:
            continue
        for jitter in (0.0, 0.6, -0.6):
            _trace(channels, sphere, flat + jitter * sphere.km_px / radius * 57.3 * 0.8, flon,
                   channel_px * (0.6 if jitter else 1.0), taper=lambda t: 0.4 + 0.6 * t)
        mid = len(flat) // 2
        floods.append({'kind': 'vallis', 'lat': round(float(flat[mid]), 2), 'lon': round(float(flon[mid]), 2),
                       'size_km': round(len(flat) * sphere.km_px, 1)})
    carved = cv2.GaussianBlur(channels.astype(np.float32) / 255.0, (0, 0), 0.7)
    height -= carved * CHANNEL_M
    # Polar layered domes with their spiral troughs, and ice on top.
    t_eq = body['t_eq_k']
    cap = float(np.clip(8.0 * (210.0 / max(t_eq, 50.0)) ** 3, 3.0, 40.0))
    cap *= float(choices.get('ice_share', 0.5)) / 0.5 if 'ice_share' in choices else 1.0
    dome_deg = min(1.4 * cap, 45.0)
    colat = 90.0 - np.abs(sphere.lat)[:, None]
    spin = np.where(sphere.lat[:, None] > 0, 2.0, -2.0)
    dome = LAYERED_M * np.sqrt(np.clip(1.0 - (colat / max(dome_deg, 1e-3)) ** 2, 0.0, 1.0)) * np.sqrt(cap / 8.0)
    dome = np.minimum(dome, LAYERED_M * 1.5) * np.where(sphere.lat[:, None] > 0, 1.0, 0.9)
    phase = 2.0 * math.pi * colat / max(dome_deg / 3.0, 1e-3) + spin * sphere.lam[None, :]
    spiral = _smoothstep((np.cos(phase) - 0.7) / 0.3) * (colat > 0.15 * dome_deg) * (colat < 0.95 * dome_deg)
    layered = (dome > 1.0).astype(np.float32)
    # The domes are young and bury the craters under them.
    buried = _smoothstep(dome / (0.2 * LAYERED_M))
    height = height * (1.0 - buried) + sphere.blur(height, 6.0) * buried
    height = (height + dome - TROUGH_M * spiral * layered).astype(np.float32)
    # Dark sand: the dunes round the north cap, and dunes on the floors of
    # basins and large craters in the highlands.
    floors = (sphere.blur(height, 2.0) < sphere.blur(height, 24.0) - 1200.0) & (lowland < 0.5) \
        & (np.abs(sphere.lat)[:, None] < 70.0)
    cap_edge = 90.0 - cap + 2.0 * warp
    ripple = 0.5 + 0.5 * np.sin(sphere.lam[None, :] * 260.0 + 6.0 * warp)
    band = _smoothstep((sphere.lat[:, None] - (cap_edge - 8.0)) / 2.0) * (1.0 - _smoothstep(
        (sphere.lat[:, None] - (cap_edge - 1.0)) / 2.0))
    basin_sand = sphere.blur(floors.astype(np.float32), 1.5)
    dunes = np.maximum(band, basin_sand) * (0.6 + 0.4 * ripple)
    ice = _smoothstep((np.abs(sphere.lat)[:, None] - cap_edge) / 2.0)
    ice = ice * np.where(sphere.lat[:, None] > 0, 1.0, 0.7)
    dark = np.clip(fbm(sphere, seed + 4, 3.5, 5) * 2.2, 0, 1) * (1.0 - 0.5 * lowland)
    dusty = np.exp(-(rise_dist / 0.5) ** 2)
    colour = _mix(_rgb((196, 120, 76)), _rgb((168, 96, 62)), 0.5 + 0.5 * fbm(sphere, seed + 5, 8.0, 3))
    colour = _mix(colour, _rgb((96, 72, 62)), dark * 0.8 * (1.0 - dusty))
    colour = _mix(colour, _rgb((214, 150, 104)), dusty * 0.5)
    colour = _mix(colour, _rgb((60, 52, 50)), dunes * 0.8)
    colour = _mix(colour, _rgb((210, 112, 70)) * 0.8, np.clip(trough + maze_trough, 0, 1) * 0.6)
    colour = _mix(colour, _rgb((136, 88, 64)), carved * 0.6)
    colour = _mix(colour, _rgb((222, 196, 168)), layered * 0.85)
    colour = _mix(colour, _rgb((150, 116, 96)), spiral * layered * 0.7)
    colour = _mix(colour, _rgb((244, 244, 240)), ice)
    features = [{'kind': 'planitia', 'lat': round(north_lat, 2), 'lon': round(north_lon, 2),
                 'size_km': round(math.sqrt(sphere.share(lowland > 0.5) * 4 * math.pi) * radius, 1)}]
    features.append({'kind': 'planum', 'lat': round(rise_lat, 2), 'lon': round(rise_lon, 2), 'size_km': 0.0})
    features += shields
    mid = len(clat) // 2
    features.append({'kind': 'valles', 'lat': round(float(clat[mid]), 2), 'lon': round(float(clon[mid]), 2),
                     'size_km': round(length * radius, 1)})
    features.append({'kind': 'labyrinthus', 'lat': round(float(clat[0]), 2), 'lon': round(float(clon[0]), 2),
                     'size_km': round(0.16 * radius, 1)})
    features += floods
    features.append({'kind': 'chaos', 'lat': round(end_lat, 2), 'lon': round(end_lon, 2),
                     'size_km': round(0.1 * radius, 1)})
    features.append({'kind': 'fossae', 'lat': round(fossae_lat, 2), 'lon': round(fossae_lon, 2),
                     'size_km': round(0.6 * radius, 1)})
    for north in (True, False):
        features.append({'kind': 'planum', 'lat': 87.0 if north else -87.0, 'lon': round(north_lon, 2),
                         'size_km': round(2.0 * math.radians(dome_deg) * radius, 1)})
    if band.max() > 0.2:
        features.append({'kind': 'undae', 'lat': round(85.0 - cap, 2), 'lon': round(rise_lon, 2), 'size_km': 0.0})
    features += [dict(row, kind='undae') for row in _regions(sphere, basin_sand > 0.5, 0.0005, 'undae', 1)]
    features += _largest_craters(craters, transition, 10, 4.0 * sphere.km_px)
    features += sorted(found['catenae'], key=lambda row: -row['size_km'])[:1]
    legend = [('#c4784c', Text('Dusty plains')), ('#60483e', Text('Dark sand and dunes')),
              ('#f4f4f0', Text('Polar ice')), ('#a85a38', Text('Canyon')),
              ('#dec4a8', Text('Layered polar deposits'))]
    north_mean = float((height * sphere.weight)[: sphere.height // 2].sum() / sphere.weight[: sphere.height // 2].sum())
    south_mean = float((height * sphere.weight)[sphere.height // 2:].sum() / sphere.weight[sphere.height // 2:].sum())
    facts = {'craters': int(len(craters['diameter'])), 'age_gyr': age, 'cap_deg': round(cap, 1),
             'transition_km': transition, 'lowland_share': round(sphere.share(lowland > 0.5), 4),
             'lowland_mean_m': round(float((height * sphere.weight * (lowland > 0.5)).sum()
                                           / max((sphere.weight * (lowland > 0.5)).sum(), 1e-9))),
             'highland_mean_m': round(float((height * sphere.weight * (lowland < 0.5)).sum()
                                            / max((sphere.weight * (lowland < 0.5)).sum(), 1e-9))),
             'north_mean_m': round(north_mean), 'south_mean_m': round(south_mean),
             'tallest_m': round(tallest), 'channels': len(floods), 'small_craters': small,
             'dune_share': round(sphere.share(basin_sand > 0.5), 4)}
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


#: Sea floor deepens with its age away from a ridge: 2.6 km + 365 m times
#: the square root of its age in Myr for the first 20 Myr, then flattening
#: toward 5.65 km as the plate stops cooling (Stein & Stein 1992's GDH1,
#: after Parsons & Sclater 1977), spread at a half-rate of 30 km/Myr.
RIDGE_DEPTH_M = 2600.0
SUBSIDENCE_M = 365.0
ABYSS_M = 5651.0
HALF_SPREAD_KM_MYR = 30.0


def ocean_depth_m(age_myr):
    """Stein & Stein (1992)'s GDH1 depth of sea floor ``age_myr`` old."""
    age = np.asarray(age_myr, dtype=np.float32)
    young = RIDGE_DEPTH_M + SUBSIDENCE_M * np.sqrt(age)
    old = ABYSS_M - 2473.0 * np.exp(-0.0278 * age)
    return np.where(age < 20.0, young, old)
#: Continental shelves: about 130 m deep and 80 km wide on average, then a
#: slope some 150 km wide down to the deep floor (Shepard 1963).
SHELF_M = 130.0
SHELF_KM = 80.0
SLOPE_KM = 150.0
#: A belt of mountains along a converging plate edge, about 250 km wide
#: and up to 6 km high (the Andes, the Himalaya).
BELT_RAD = 0.04
BELT_M = 6000.0
#: Annual mean temperatures: ice holds the ground below -10 C and the sea
#: below about -8 C (where it stays frozen through the summer); air cools
#: 6.5 K per km of height.
LAND_ICE_K = 263.0
SEA_ICE_K = 265.0
LAPSE_K_PER_M = 6.5e-3


def _wrap_distance(mask, km_px: float):
    """Each pixel's distance to the nearest pixel of ``mask``, km, wrapping
    round the longitudes."""
    import cv2
    pad = mask.shape[1] // 8
    padded = cv2.copyMakeBorder((~mask).astype(np.uint8), 0, 0, pad, pad, cv2.BORDER_WRAP)
    return cv2.distanceTransform(padded, cv2.DIST_L2, 5)[:, pad:-pad] * km_px


def temperate(sphere: Sphere, body, choices, rng, seed) -> Surface:
    """Thick air under gentle sunlight: plates whose collisions raise
    mountain belts along the edges of continents and whose ridges split
    the ocean floor; shelves round the coasts; and a climate of ice at the
    poles, deserts near 30 degrees and behind mountains, and green belts in
    the wet tropics and mid-latitudes."""
    import cv2
    half = sphere.xyz[::2, ::2]
    plates = int(rng.integers(9, 15))
    centres = rng.normal(size=(plates, 3))
    centres /= np.linalg.norm(centres, axis=1, keepdims=True)
    # Each plate turns about its own Euler pole (as plates do); the plate
    # edges wander a little.
    spins = rng.normal(size=(plates, 3)) * rng.uniform(0.5, 1.5, (plates, 1))
    bias = rng.uniform(-1.0, 1.0, plates)
    lon = sphere.lam[::2][None, :]
    lat = sphere.phi[::2][:, None]
    east = np.stack(np.broadcast_arrays(-np.sin(lon), np.cos(lon), np.zeros_like(lat * lon)), -1)
    north = np.stack(np.broadcast_arrays(-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon),
                                         np.cos(lat) + 0 * lon), -1)
    small = Sphere(sphere.radius, sphere.width // 2, sphere.height // 2)
    shove = 0.12 * (fbm(small, seed + 3, 2.0, 4)[..., None] * east + fbm(small, seed + 4, 2.0, 4)[..., None] * north)
    moved = half + shove.astype(np.float32)
    moved /= np.linalg.norm(moved, axis=-1, keepdims=True)
    first, second, gap = _two_nearest(moved, centres)
    across = centres[second] - centres[first]
    across = across - (across * moved).sum(-1, keepdims=True) * moved
    across /= np.maximum(np.linalg.norm(across, axis=-1, keepdims=True), 1e-6)
    closing = (np.cross(spins[first], moved) - np.cross(spins[second], moved)) * across
    closing = closing.sum(-1)
    closing /= max(float(np.percentile(np.abs(closing), 95)), 1e-6)
    near = np.exp(-(gap / BELT_RAD) ** 2)
    collide = near * np.clip(closing, 0.0, 1.0)
    part = np.exp(-(gap / (0.5 * BELT_RAD)) ** 2) * np.clip(-closing, 0.0, 1.0)

    def full(field):
        return cv2.resize(np.asarray(field, dtype=np.float32), (sphere.width, sphere.height),
                          interpolation=cv2.INTER_LINEAR)

    # A plate's share of light crust fades across its edges rather than
    # stopping at them.
    collide, part = full(collide), full(part)
    plate_bias = full(cv2.GaussianBlur(bias[first].astype(np.float32), (0, 0), 4.0))
    # Continents: a plate rich in light crust carries more of them, and
    # collisions thicken the crust along their edges.
    ridged = 1.0 - np.abs(fbm(sphere, seed + 5, 9.0, 3))
    crust = 0.55 * fbm(sphere, seed, 1.4, 5) + 0.3 * plate_bias + 0.35 * collide * (0.3 + 0.7 * ridged)
    ocean = float(rng.uniform(0.5, 0.8))
    level = _weighted_quantile(crust, sphere.weight, 1.0 - ocean)
    land = crust > level
    mountains = np.where(land, collide * (0.45 + 0.55 * ridged ** 2) * BELT_M, 0.0)
    land_height = 150.0 + 2500.0 * (crust - level) + mountains - 800.0 * part
    # The sea floor: shelf, slope, then a floor that deepens with its age
    # away from the ridges, and trenches where plates dive.
    coast_km = _wrap_distance(land, sphere.km_px)
    ridges = (part > 0.2) & ~land
    if ridges.any():
        age_myr = _wrap_distance(ridges, sphere.km_px) / HALF_SPREAD_KM_MYR
        floor = ocean_depth_m(age_myr)
    else:
        floor = np.full(land.shape, 0.9 * ABYSS_M, dtype=np.float32)
    depth = SHELF_M + (floor - SHELF_M) * _smoothstep((coast_km - SHELF_KM) / SLOPE_KM)
    depth = depth + 3000.0 * collide * np.exp(-(coast_km / 150.0) ** 2) * (coast_km > SHELF_KM)
    height = np.where(land, land_height, -depth).astype(np.float32)
    # Climate: the ice line where the body's warmth puts it, temperature
    # falling poleward and with height.
    t_eq = body['t_eq_k']
    colat = float(np.clip(20.0 * (255.0 / max(t_eq, 100.0)) ** 4, 4.0, 85.0))
    if 'ice_share' in choices:
        colat = float(np.clip(90.0 * float(choices['ice_share']), 0.0, 90.0))
    edge = math.radians(90.0 - colat)
    wobble = 4.0 * fbm(sphere, seed + 2, 5.0, 4)
    phi = np.radians(np.clip(np.abs(sphere.lat)[:, None] + wobble, 0.0, 90.0))
    temperature = LAND_ICE_K + 45.0 * (math.sin(edge) ** 2 - np.sin(phi) ** 2) \
        - LAPSE_K_PER_M * np.maximum(height, 0.0)
    # Rain: wet under the rising air of the tropics and the mid-latitude
    # storm tracks, dry under the sinking air near 30 degrees (the Hadley
    # cells) and at the poles, drier far inland and in the lee of
    # mountains -- downwind of them, east of a range in the westerlies and
    # west of one in the trade winds.
    absolute = np.abs(sphere.lat)[:, None]
    rain = (0.3 + 0.9 * np.exp(-(absolute / 12.0) ** 2) + 0.75 * np.exp(-((absolute - 50.0) / 14.0) ** 2)
            - 0.75 * np.exp(-((absolute - 27.0) / 8.0) ** 2))
    inland = _wrap_distance(~land, sphere.km_px)
    rain = rain * (0.5 + 0.5 * np.exp(-inland / 1500.0))
    tall = np.clip(mountains / 3000.0, 0.0, 1.0).astype(np.float32)
    westerly = ((absolute > 30.0) & (absolute < 60.0)).astype(np.float32)
    step = max(1, int(round(100.0 / sphere.km_px)))
    shadow = np.zeros_like(tall)
    for k in range(1, 13):
        upwind = np.roll(tall, k * step, axis=1) * westerly + np.roll(tall, -k * step, axis=1) * (1.0 - westerly)
        shadow = np.maximum(shadow, upwind * 0.9 ** k)
    moisture = np.clip(rain - 0.6 * shadow + 0.25 * fbm(sphere, seed + 1, 5.0, 3), 0.0, 1.0)
    warmth = _smoothstep((temperature - 275.0) / 25.0)
    wet = _mix(_rgb((52, 82, 58)), _rgb((36, 90, 46)), warmth)
    grass = _mix(_rgb((118, 128, 78)), _rgb((150, 148, 82)), warmth)
    dry = _mix(_rgb((150, 140, 116)), _rgb((212, 186, 130)), warmth)
    colour = np.where((moisture < 0.5)[..., None], _mix(dry, grass, moisture / 0.5),
                      _mix(grass, wet, (moisture - 0.5) / 0.5))
    colour = _mix(colour, _rgb((128, 124, 108)), _smoothstep((271.0 - temperature) / 5.0))
    colour = _mix(colour, _rgb((122, 114, 104)), _smoothstep((height - 2500.0) / 1500.0) * land)
    sea = _mix(_rgb((14, 38, 80)), _rgb((26, 64, 112)), _smoothstep((ABYSS_M - depth) / (ABYSS_M - RIDGE_DEPTH_M)))
    sea = _mix(sea, _rgb((52, 110, 150)), _smoothstep((600.0 - depth) / 470.0))
    colour = np.where(land[..., None], colour, sea)
    ice = np.where(land, _smoothstep((LAND_ICE_K - temperature) / 3.0),
                   _smoothstep((SEA_ICE_K - temperature) / 3.0) * 0.85)
    colour = _mix(colour, _rgb((240, 244, 248)), ice)
    features = [dict(row, kind='terra') for row in _regions(sphere, land, 0.01, 'terra', 4)]
    features += [dict(row, kind='oceanus') for row in _regions(sphere, ~land, 0.05, 'oceanus', 2)]
    features += [dict(row, kind='montes') for row in _regions(sphere, mountains > 2000.0, 0.0005, 'montes', 3)]
    legend = [('#163662', Text('Ocean')), ('#34708e', Text('Continental shelf')),
              ('#305c34', Text('Forest and grass')), ('#c4aa78', Text('Desert')),
              ('#7a7268', Text('Mountain belts')), ('#f0f4f8', Text('Ice'))]
    arid = land & (moisture < 0.25) & (ice < 0.5)
    desert_share = sphere.share(arid) / max(sphere.share(land), 1e-9)
    weights = sphere.weight * arid
    desert_lat = float((weights * absolute).sum() / max(weights.sum(), 1e-9))
    facts = {'ocean_share': round(ocean, 3), 'ice_colatitude_deg': round(colat, 1), 'craters': 0,
             'plates': plates, 'mountain_share': round(sphere.share(mountains > 2000.0), 4),
             'desert_share': round(desert_share, 4), 'desert_lat_deg': round(desert_lat, 1)}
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
    'planum': ((('high', 'plain'), 'High Plain'), (('ice', 'plain'), 'Ice Plain'),
               (('white', 'plain'), 'White Plain')),
    'valles': ((('great', 'rift'), 'Great Rift'),),
    'vallis': ((('flood',), 'Flood'), (('dry', 'river'), 'Dry River'), (('torrent',), 'Torrent')),
    'labyrinthus': ((('night', 'maze'), 'Night Maze'),),
    'chaos': ((('broken', 'ground'), 'Broken Ground'), (('raft',), 'Rafts'), (('jumble',), 'Jumble')),
    'fossae': ((('long', 'ditch'), 'Long Ditches'), (('furrow',), 'Furrows')),
    'undae': ((('dune', 'sea'), 'Dune Sea'), (('black', 'sand'), 'Black Sands')),
    'catena': ((('chain',), 'Chain'), (('bead', 'string'), 'String of Beads'), (('stepping', 'stone'), 'Stepping Stones')),
    'dorsum': ((('wrinkle',), 'Wrinkle'), (('spine',), 'Spine'), (('fold',), 'Fold')),
    'rupes': ((('far', 'ship'), 'Far Ship'), (('sail',), 'Sail'), (('high', 'cliff'), 'High Cliff'),
              (('step',), 'Step')),
    'facula': ((('pale', 'ring'), 'Pale Ring'), (('ghost',), 'Ghost'), (('old', 'ring'), 'Old Ring')),
    'montes': ((('grey', 'mountain'), 'Grey Mountains'), (('snow', 'mountain'), 'Snow Mountains'),
               (('spine', 'world'), 'Spine of the World')),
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
    return digest({'version': VERSION, 'drawing': DRAWING, 'size': [WIDTH, HEIGHT, DISC_PIXELS],
                   'seed': int(cfg.seed or 0), 'body': numbers, 'choices': choices, 'names': names},
                  default=str)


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
    legend = surface.legend
    if choices.get('surface'):
        colour, legend = _surface_appearance(sphere, colour, legend,
                                             body_surface.describe(choices['surface']), seed)
    centre = (0.0, 0.0) if body.get('locked') else (0.0, float(_stable(seed, 'face') % 360) - 180.0)
    disc = orthographic(colour, centre, limb=0.6 if kind in ('giant', 'cloudy') else 0.15)
    for index, feature in enumerate(surface.features):
        feature['id'] = f"{feature['kind']}-{index + 1}"
    name_features(world_dir, seed, body['id'], surface.features)
    return {'type': kind, 'colour': colour, 'height': surface.height, 'disc': disc,
            'radar': surface.radar, 'features': surface.features, 'legend': legend,
            'facts': surface.facts, 'centre': centre, 'seed': seed}


def _surface_appearance(sphere, colour, legend, appearance, seed):
    # The author's palette still shows the relief and banding.
    base, vein = appearance.get('base_colour'), appearance.get('vein_colour')
    if base:
        luminance = colour @ np.array([.2126, .7152, .0722], dtype=np.float32)
        low, high = np.percentile(luminance, [5, 95])
        tone = np.clip((luminance - low) / max(high - low, .08), 0, 1)
        colour = np.clip(_rgb(base) * (.69 + .38 * tone[..., None]), 0, 1)
        material = appearance.get('material')
        label = body_surface.MATERIALS[material][0] if material else 'Surface colour'
        legend = [(base, Text(label))]
    if vein:
        # Threshold bands of a warped field on the sphere so a vein crosses
        # the map's seam and the textured globe at the same longitude.
        folded = (2.7 * fbm(sphere, seed + 91, 3.3, 5)
                  + .7 * fbm(sphere, seed + 169, 10.5, 3)
                  + .8 * sphere.xyz[..., 2])
        stripe = np.abs(np.sin(np.pi * folded))
        coverage = 1.0 - _smoothstep((stripe - .045) / .15)
        colour = _mix(colour, _rgb(vein), coverage * .86)
        legend = [*legend, (vein, Text('Veins'))]
    return colour, legend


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
            'appearance': body_surface.describe(choices.get('surface', {})),
            'radius_km': round(body['radius_km'], 1), 'gravity_ms2': round(body['gravity_ms2'], 3),
            'escape_kms': round(body['escape_kms'], 3), 't_eq_k': round(body['t_eq_k'], 1),
            'insolation': round(body['insolation'], 5),
            'tidal_heat_wm2': round(float(body.get('tidal_heat_wm2', 0.0)), 5)}


def why(body, kind: str, facts: Mapping[str, Any], choices: Mapping[str, Any]) -> List[Any]:
    """Why the body looks as it does, in a few plain sentences from its physics."""
    said: List[Any] = []
    appearance = body_surface.describe(choices.get('surface', {}))
    if 'base_colour' in appearance or 'vein_colour' in appearance:
        said.append(Text('The surface colours follow your appearance choices.'))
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
        if facts.get('saturated'):
            said.append(Text('The oldest highlands are saturated: each new crater erases older ones as fast as they form, so most small craters are old and worn shallow.'))
        said.append(Text('Micrometeorites and later impacts slowly creep loose dust downslope, so the older and smaller a crater is, the softer its rim.'))
        if facts.get('catenae'):
            said.append(Text('The largest basins are wrapped in ejecta grooved toward them, with chains of secondary craters running out from them.'))
        if facts.get('wrinkle_ridges'):
            said.append(Text('As the lava in the maria cooled and sank, its surface buckled into wrinkle ridges.'))
        if facts.get('scarps'):
            said.append(Text('Its large iron core cooled and shrank, so the crust buckled into {count} long lobate scarps: cliffs where one side was thrust up over the other.',
                             count=facts['scarps']))
    elif kind == 'icy':
        said.append(Text('Beyond the ice line: sunlight warms it only to about {temp} K, so its crust is water ice.', temp=temp))
        if facts.get('active'):
            said.append(Text('Tides from {host} heat it by {heat} W/m²: the ice cracks into long ridges, and few craters survive.',
                             host=host_text, heat=heat))
        if facts.get('tiger_stripes'):
            said.append(Text('Small and tidally heated: jets of vapour rise from four parallel fractures near its south pole.'))
        if facts.get('ridged_plains'):
            said.append(Text('Double ridges, raised along cracks the daily tide works open and shut, cover its plains set over set.'))
        if facts.get('chaos_share'):
            said.append(Text('Over warm ice below, the crust has broken into chaos: rafts of ridged plains adrift in a lumpy matrix, over {share}% of the surface.',
                             share=round(100 * facts['chaos_share'])))
        if facts.get('grooved'):
            said.append(Text('Old tectonics pulled the bright ice into belts of parallel grooves; the dark crust between is older and cratered.'))
            said.append(Text('A resonance with a neighbour once heated it: the bright lanes cut the dark terrain into polygons, and arcs of furrows in the dark terrain are all that is left of an ancient impact.'))
        if not facts.get('active') and not facts.get('grooved'):
            said.append(Text('Cold and quiet for billions of years: craters cover its dark, dirty ice.'))
        if facts.get('palimpsests'):
            said.append(Text('Its ice is warm enough to flow very slowly: its largest old craters have sagged flat, {count} of them to bright ghost rings.',
                             count=facts['palimpsests']))
        elif facts.get('relaxed'):
            said.append(Text('Its ice is warm enough to flow very slowly, so its largest old craters have sagged.'))
    elif kind == 'volcanic':
        said.append(Text('Tides from {host} heat it by {heat} W/m²: lava and sulfur bury craters faster than they form.',
                         host=host_text, heat=heat))
        said.append(Text('{count} volcanic paterae gather where the tide flexes the crust most; the largest plumes rain red sulfur in rings.',
                         count=facts.get('paterae', 0)))
    elif kind == 'desert':
        said.append(Text('Its escape speed of {speed} km/s barely holds a thin atmosphere at this distance from its star.',
                         speed=round(body['escape_kms'], 2)))
        said.append(Text('Old southern highlands keep their craters; the northern lowlands were resurfaced and are smoother.'))
        if facts.get('highland_mean_m') is not None and facts.get('lowland_mean_m') is not None:
            said.append(Text('The lowlands lie about {depth} km below the highlands, on the floor of a giant ancient basin.',
                             depth=round((facts['highland_mean_m'] - facts['lowland_mean_m']) / 1000.0, 1)))
        said.append(Text('A volcanic rise straddles the boundary, crowned by shield volcanoes up to {height} km high and ringed by cracks; a canyon system splits away from it.',
                         height=round(float(facts.get('tallest_m') or 0.0) / 1000.0)))
        if facts.get('channels'):
            said.append(Text('Floods once burst from the canyon’s end and ran down outflow channels into the lowlands.'))
        said.append(Text('Layers of ice and dust build domes at the poles, cut by spiral troughs that the winds carve; dark dunes gather on basin floors.'))
    elif kind == 'cloudy':
        if facts.get('hazy'):
            said.append(Text('Cold, yet heavy enough to keep a thick, hazy atmosphere: orange smog hides the ground.'))
        else:
            said.append(Text('Thick air under {light} times Earth’s sunlight: a runaway greenhouse hides the ground under unbroken cloud.',
                             light=round(body['insolation'], 2)))
        said.append(Text('The radar view shows the ground: volcanic plains and a few craters, all younger than about {age} billion years.',
                         age=age))
    elif kind == 'temperate':
        said.append(Text('Plates drift over a hot mantle: where they collide, mountain belts rise along the edges of continents; where they part, ridges split the ocean floor, which deepens as it ages away from them.'))
        said.append(Text('Shallow shelves fringe the coasts. Deserts lie near 30° under the sinking air at the edge of the tropics, far inland and in the lee of mountains; rain keeps the tropics and mid-latitudes green, and ice holds the poles.'))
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
            'types': list(TYPES),
            'materials': [{'id': key, 'label': Text(row[0])}
                          for key, row in body_surface.MATERIALS.items()]}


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
    body = answer['body']
    appearance = {key: value for key, value in body.get('appearance', {}).items() if key != 'unread'}
    return json.dumps({'type': 'FeatureCollection', 'name': body['name'],
                       'body': {'id': body['id'], 'type': answer['type'], 'radius_km': body['radius_km'],
                                **({'appearance': appearance} if appearance else {})},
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
