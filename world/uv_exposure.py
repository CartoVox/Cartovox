"""UV exposure: how strong the midday ultraviolet is, as an environmental map.

The UV index at local noon, averaged over the year, from what this world
saved: the latitude and the axial tilt (how high the noon sun climbs through
the seasons), the star's flux and the orbit's eccentricity, the height of the
ground, the cloud the rain implies, snow and ice that reflect light back up,
and -- in the second reading -- the forest canopy that shades the ground.

It is computed on request from world_data.npz (every saved world has it) and
is a rule over saved fields, not a radiative-transfer model: clear-sky UV
follows the noon sun's height (on a fixed-light world, the star's fixed
height there) as 12.5 * cos(zenith) ** 2.42 (Madronich's fit
for an Earth-like ozone column), scaled by the star's flux against the Sun's.
The app models a star's brightness, not its colour, so a red dwarf's weaker
ultraviolet is not represented.

Constants, with the measurements they follow:

* altitude: about 7% more UV per kilometre of height (alpine measurements
  run 6-10% per km);
* cloud: up to a quarter less UV under the cloud cover a very wet season
  implies (thick overcast cuts more, but no season is overcast throughout);
* snow and ice: up to 25% more, from a deliberately bounded reflection proxy;
* canopy: a closed forest lets about 15% of the open-sky UV reach the floor.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
import os

import numpy as np

from .manifest import saved_world_stamp

#: Clear-sky UV index for the sun overhead under an Earth-like ozone column.
UVI_OVERHEAD = 12.5
UVI_EXPONENT = 2.42
#: The Sun's flux at Earth in the app's own units (world/orbit.py).
REFERENCE_FLUX_WM2 = 1395.0
ALTITUDE_GAIN_PER_KM = 0.07
CLOUD_LOSS = 0.35
SNOW_GAIN = 0.25
CANOPY_SHADE = 0.85
#: Samples of the orbit; the four saved rain seasons sit at 0, 1/4, 1/2, 3/4.
PHASES = 24
READING_VERSION = 2
SEASONS = ("midwinter", "spring", "midsummer", "autumn")
REQUIRED_FIELDS = frozenset({"land", "elevation", "precip_annual"})
#: WHO UV index bands as a ramp over 0..14: low, moderate, high, very high, extreme.
RAMP = ("#3f7f4a", "#8fbf55", "#f0d040", "#f29a32", "#e2543c", "#b8397c", "#6b3d9a")
VMAX = 14.0


def _smoothstep(edge0, edge1, x):
    t = np.clip((np.asarray(x, dtype=float) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _scalar(value, default: float) -> float:
    try:
        number = float(np.asarray(value, dtype=float).reshape(-1)[0])
    except (TypeError, ValueError, IndexError):
        return default
    return number if np.isfinite(number) else default


def cloud_cover(seasonal_mm: np.ndarray) -> np.ndarray:
    """A cloud share 0.1..0.7 from a season's rain as mm a year."""
    return 0.1 + 0.6 * _smoothstep(150.0, 2600.0, seasonal_mm)


def uv_index_arrays(*, land, elevation, precip_annual, obliquity_deg=23.44, eccentricity=0.0,
                    precession_deg=0.0, mean_flux_wm2=REFERENCE_FLUX_WM2,
                    seasonal_precip=None, ice_fraction=None, snowpack_mm=None,
                    canopy=None, seasonal_snow_reflection=None, substellar=None,
                    lat_deg=None, lon_deg=None) -> dict:
    """``{"uv_index_open", "uv_index_canopy"}``: year-round mean of the noon
    UV index on open ground and under the canopy.

    ``substellar`` (latitude, longitude in degrees) is a fixed-light world's
    star position: the star then stands at one height over each place all
    year, and the dark side gets none.

    ``lat_deg`` and ``lon_deg`` are every cell's place on a frame that is
    not the world's grid (a continent's or a region's); by default rows run
    pole to pole and columns round the world.
    """
    land = np.asarray(land, dtype=bool)
    rows, cols = land.shape
    if lat_deg is None:
        lat = np.deg2rad(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)[:, None]
    else:
        lat = np.deg2rad(np.nan_to_num(np.asarray(lat_deg, dtype=float)))
    fixed_mu = None
    if substellar is not None:
        from .orbit import fixed_stellar_insolation
        lon = (np.deg2rad(-180.0 + (np.arange(cols) + 0.5) * 360.0 / cols)[None, :]
               if lon_deg is None else np.deg2rad(np.nan_to_num(np.asarray(lon_deg, dtype=float))))
        fixed_mu = np.clip(fixed_stellar_insolation(lat, lon, *substellar, 1.0), 0.0, 1.0)
    # The tilt the seasons see: 97 degrees is 83 turned over (orbit.py).
    from .orbit import effective_obliquity
    tilt = np.deg2rad(effective_obliquity(np.clip(obliquity_deg, 0.0, 180.0)))
    ecc = float(np.clip(eccentricity, 0.0, 0.9))
    rain = np.maximum(np.asarray(precip_annual, dtype=float), 0.0)

    # Relative rainfall samples become rates with the same duration-weighted
    # annual total as hydrology and the other seasonal readers, then cloud.
    if seasonal_precip is not None:
        raw = np.maximum(np.asarray(seasonal_precip, dtype=float), 0.0)
        from .seasonal_rainfall import precip_rates
        season_anomaly = 2.*np.pi*np.arange(len(SEASONS))/len(SEASONS)-np.deg2rad(float(precession_deg))
        distances = (1.-ecc*ecc)/np.maximum(1.+ecc*np.cos(season_anomaly), 1e-9)
        season_weights = distances*distances
        season_weights /= season_weights.sum()
        season_cloud = cloud_cover(precip_rates(raw, rain, season_weights))
    else:
        season_cloud = np.repeat(cloud_cover(rain)[None], len(SEASONS), axis=0)

    phases = (np.arange(PHASES) + 0.5) / PHASES
    # Kepler: time spent near each solar longitude goes as distance squared,
    # flux as its inverse square (orbit.py's convention: phase 0 is northern
    # midwinter, the precession angle sets where the near point falls).
    anomaly = 2.0 * np.pi * phases - np.deg2rad(float(precession_deg))
    distance = (1.0 - ecc * ecc) / np.maximum(1.0 + ecc * np.cos(anomaly), 1e-9)
    weights = distance * distance
    weights = weights / weights.sum()
    flux = float(mean_flux_wm2) * np.sqrt(max(1.0 - ecc * ecc, 1e-9)) / (distance * distance)

    white = np.zeros(land.shape)
    if ice_fraction is not None:
        white = np.clip(np.asarray(ice_fraction, dtype=float), 0., 1.)
    if seasonal_snow_reflection is not None:
        snow_reflection = np.asarray(seasonal_snow_reflection, dtype=float)
        if (snow_reflection.shape != (len(SEASONS), *land.shape)
                or not np.isfinite(snow_reflection).all()
                or (snow_reflection < 0).any() or (snow_reflection > 1).any()):
            raise ValueError('Seasonal snow reflection must be four finite native-grid fractions from 0 to 1')
    total = np.zeros(land.shape)
    reflected = np.zeros(land.shape)
    for k, phase in enumerate(phases):
        if fixed_mu is not None:
            mu = fixed_mu
        else:
            declination = np.arcsin(np.sin(tilt) * np.sin(2.0 * np.pi * phase - np.pi / 2.0))
            mu = np.clip(np.cos(lat - declination), 0.0, 1.0)
        clear = UVI_OVERHEAD * mu ** UVI_EXPONENT * (flux[k] / REFERENCE_FLUX_WM2)
        # The cloud of the two saved seasons either side of this phase.
        position = phase * len(SEASONS)
        lower = int(np.floor(position)) % len(SEASONS)
        upper = (lower + 1) % len(SEASONS)
        blend = position - np.floor(position)
        cloud = (1.0 - blend) * season_cloud[lower] + blend * season_cloud[upper]
        total = total + weights[k] * clear * (1.0 - CLOUD_LOSS * cloud)
        if seasonal_snow_reflection is not None:
            # Each climate sample represents its centered quarter of solar
            # longitude. Store means belong to those seasons, not year-end.
            season = int(np.floor(phase*len(SEASONS)+.5)) % len(SEASONS)
            reflected += weights[k]*clear*(1.-CLOUD_LOSS*cloud)*np.maximum(white, snow_reflection[season])

    if seasonal_snow_reflection is not None:
        total += SNOW_GAIN*reflected

    height = np.maximum(np.asarray(elevation, dtype=float), 0.0) / 1000.0
    total = total * (1.0 + ALTITUDE_GAIN_PER_KM * height * land)
    if seasonal_snow_reflection is None:
        # Versionless worlds retain an explicitly limited end-storage proxy.
        if snowpack_mm is not None:
            white = np.maximum(white, _smoothstep(10.0, 200.0, snowpack_mm))
        total = total * (1.0 + SNOW_GAIN * white)
    shade = np.zeros(land.shape)
    if canopy is not None:
        shade = np.clip(np.asarray(canopy, dtype=float), 0.0, 1.0)
    under = np.where(land, total * (1.0 - CANOPY_SHADE * shade), np.nan)
    return {"uv_index_open": total.astype(np.float32), "uv_index_canopy": under.astype(np.float32)}


def _load(source) -> dict:
    """``source`` is a field source or a saved world folder."""
    from .grid_sampling import linear_grid
    from .field_source import source_for
    source = source_for(source)
    data = source.fields()
    world = getattr(source, "world", None)
    if world is not None:
        # A continent's or a region's fields, and the world's saved orbit,
        # light and model versions, which are the world's alone.
        data = _WithWorld(data, world.fields(sorted(
            name for name, shape in world.shapes().items() if len(shape) < 2)))
    missing = sorted(REQUIRED_FIELDS - set(data.files))
    if missing:
        raise ValueError("saved UV fields missing: " + ", ".join(missing))
    shape = np.asarray(data["land"]).shape
    names = [f"season_{season}_precip_raw" for season in SEASONS]
    if set(names).issubset(data.files):
        from .seasonal_inputs import validate_seasonal_fields
        validate_seasonal_fields(data, names)
    seasonal = (np.stack([linear_grid(np.asarray(data[name], dtype=float), shape)
                          for name in names])
                if set(names).issubset(data.files) else None)

    def optional(name):
        return np.asarray(data[name]) if name in data.files else None
    orbit = {
        "obliquity_deg": _scalar(optional("orbital_obliquity_deg"), np.nan),
        "eccentricity": _scalar(optional("orbital_eccentricity"), np.nan),
        "precession_deg": _scalar(optional("orbital_precession_deg"), np.nan),
        "mean_flux_wm2": _scalar(optional("annual_mean_stellar_flux_wm2"), np.nan),
    }
    fields = {
        "land": np.asarray(data["land"]), "elevation": np.asarray(data["elevation"]),
        "precip_annual": np.asarray(data["precip_annual"]),
        "ice_fraction": optional("ice_fraction"), "snowpack_mm": optional("snowpack_mm"),
        "canopy": optional("canopy"), "seasonal_precip": seasonal,
    }
    from .snow_reflection import saved_reflection
    fields['seasonal_snow_reflection'] = saved_reflection(data, shape)
    from .orbit import saved_illumination
    light = saved_illumination(data)
    if light["illumination_mode"] == "fixed":
        fields["substellar"] = (light["substellar_lat_deg"], light["substellar_lon_deg"])
    # Worlds that did not save their orbit read it from their config.
    if not all(np.isfinite(value) for value in orbit.values()):
        from .orbit import annual_mean_stellar_flux, fixed_orbital_state
        from .upsample import load_saved_config
        state = fixed_orbital_state(load_saved_config(source.world_dir)[0])
        fallback = {"obliquity_deg": state.obliquity_deg, "eccentricity": state.eccentricity,
                    "precession_deg": state.precession_deg,
                    "mean_flux_wm2": annual_mean_stellar_flux(state)}
        orbit = {key: (value if np.isfinite(value) else fallback[key])
                 for key, value in orbit.items()}
    fields.update(orbit)
    if world is not None:
        frame = source.frame
        fields["lat_deg"] = frame.lat_deg
        fields["lon_deg"] = frame.lon_deg
    return fields


class _WithWorld(Mapping):
    """A frame's fields and, for the names it lacks, the world's saved
    scalars, read as the open archive is (``files``, ``data[name]``)."""

    def __init__(self, own, world):
        self._own = own
        self._world = world
        self.files = tuple(own.files) + tuple(name for name in world.files
                                              if name not in own.files)

    def __getitem__(self, name):
        return self._own[name] if name in self._own.files else self._world[name]

    def __iter__(self):
        return iter(self.files)

    def __len__(self):
        return len(self.files)


def uv_source(source) -> dict:
    """The open-sky and under-canopy UV index for a field source's frame."""
    return uv_index_arrays(**_load(source))


@lru_cache(maxsize=4)
def _cached(world_dir: str, stamp: tuple) -> dict:
    del stamp
    from .field_source import WorldFieldSource
    return uv_source(WorldFieldSource(world_dir))


def uv_saved_world(world_dir: str) -> dict:
    real = os.path.realpath(world_dir)
    return _cached(real, saved_world_stamp(real))
