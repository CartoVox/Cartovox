"""Clouds over the Satellite look, from this world's own saved season.

A derived picture, computed once per saved world and season and kept as a
cache; ``world_data.npz`` is read, never written. Each season's cloud cover
is diagnosed from the saved climate with the kind of schemes a general
circulation model uses when it carries no cloud physics of its own, four
layers combined as if they overlapped at random:

* **Raining cloud**: rain falls from cloud, so the season's own rain rate
  (the saved seasonal rain, calibrated to the annual total as the Köppen
  reading does) is the first evidence. Cover saturates with the rate,
  ``1 - exp(-P / P0)``: the rain belts and storm tracks are grey, the
  deserts clear.
* **Convective cloud** from the same rain rate (Slingo 1987, Q. J. R.
  Meteorol. Soc. 113:899): ``a + b ln P``, the towers over the tropics.
* **Humid rising air** (Sundqvist, Berge & Kalnay 1989, Mon. Wea. Rev.
  117:1641, weighted by ascent as Slingo's middle cloud is): cloud grows
  from a critical humidity to saturation where the season's pressure is
  low. Humidity is the season's saved column moisture over the solver's
  own saturation for a storm track (``climate.magnus_qsat`` times
  ``climate.STORM_TRACK_SATURATION``). Air piled up under high pressure is
  not counted: it is the subsiding, clear air of the subtropics.
* **Marine stratocumulus** over sea colder than its latitude under high
  pressure (Klein & Hartmann 1993, J. Climate 6:1587): the eastern-ocean
  decks off cold coasts.

That much is physically motivated. The constants are calibrated, not
derived, so an Earth-like world is about half cloudy from above. The rest is
illustration:

* individual clouds are seeded noise shaped by that cover, streaked along
  the season's wind; they are not simulated;
* the weather year's storms (world/weather_events.py) are drawn as spiral
  swirls at their tracked positions, sized by their wind; the spiral is a
  drawing, the position, date and strength are the weather year's;
* shadows are offset away from a northwest light much further than real
  cloud shadows fall, so they show at a world map's scale;
* drift carries the cloud texture with the season's saved surface wind.
"""
from __future__ import annotations

from collections import OrderedDict
import io
import math
import os
import threading
from functools import lru_cache

import numpy as np
from PIL import Image

CLOUD_VERSION = 1
SEASONS = ("midwinter", "spring", "midsummer", "autumn")
#: Width of the equirectangular cloud sheet; height is half.
SHEET_WIDTH = 2048
#: Drift frames step this many hours of the world's day; a loop is a day.
DRIFT_STEP_HOURS = 3
DRIFT_FRAMES = 8

#: The rain rate (mm/day) at which raining cloud covers 63 % of the sky.
RAIN_COVER_MM_DAY = 2.0
#: Rain is read smoothed over this many frame cells: cloud is a large-scale
#: field, and the saved rates carry grid-scale speckle over land.
RAIN_SMOOTHING_CELLS = 2.0
#: Sundqvist's critical relative humidity, and the weight of the humid
#: rising air beside the raining cloud; both calibrated.
CRITICAL_HUMIDITY = 0.45
HUMID_AIR_WEIGHT = 0.6
#: The combined cover is read smoothed over this many frame cells: the
#: saved belts end in a step from one cell to the next, a cloud field does not.
COVER_SMOOTHING_CELLS = 1.5
#: Ascent from the season's pressure anomaly (hPa): full at or below
#: ASCENT_LOW, none at ASCENT_HIGH and above.
ASCENT_LOW = -6.0
ASCENT_HIGH = 4.0
#: Slingo's convective cover: a + b ln(P), P in mm/day, at most MAX.
SLINGO_A = -0.006
SLINGO_B = 0.125
SLINGO_MAX = 0.8
#: Marine stratocumulus per °C the sea runs below its latitude's mean, and
#: per hPa of high pressure; the deck's ceiling.
STRATOCUMULUS_PER_C = 0.09
STRATOCUMULUS_PER_HPA = 0.015
STRATOCUMULUS_MAX = 0.6
#: The latitudes the subtropical decks live in.
STRATOCUMULUS_LATITUDES = (8.0, 40.0)

#: The wind (m/s) at which cloud streaks reach their full length.
STREAK_WIND_MS = 8.0
#: How far (pixels of the 2048 sheet) the cover's edges wander.
EDGE_WARP_PX = 70.0
#: The cloud texture: base frequency (per planet radius) and octaves.
TEXTURE_FREQUENCY = 6.0
TEXTURE_OCTAVES = 8
#: Rows of the sheet whose texture is drawn at once (bounds the memory).
TEXTURE_BAND_ROWS = 64
#: Storm swirl radius by kind, km, and how it grows with wind (m/s).
CYCLONE_RADIUS_KM = 560.0
FRONTAL_RADIUS_KM = 900.0
#: Storms within this many days of the date are drawn.
STORM_WINDOW_DAYS = 2.0

#: Cloud shadow offset (pixels of the 2048 sheet) away from the northwest
#: light, and its darkness. Exaggerated on purpose (see the module note).
SHADOW_OFFSET_PX = 3
SHADOW_STRENGTH = 0.32
#: The shadow's softness, pixels of the 2048 sheet.
SHADOW_BLUR = 1.5


def _season_fields(data, season):
    """The saved season's frames needed here, or None without its temperature
    and rain. A world saved without the season's pressure reads as neither
    rising nor sinking, and without its wind as the annual wind (or calm)."""
    names = {key: f"season_{season}_{key}" for key in ("temperature", "precip_raw")}
    if not set(names.values()).issubset(data.files):
        return None
    out = {key: np.asarray(data[name], dtype=np.float32) for key, name in names.items()}
    shape = out["temperature"].shape
    for key in ("pressure", "wind_u", "wind_v"):
        name = f"season_{season}_{key}"
        if name in data.files:
            out[key] = np.asarray(data[name], dtype=np.float32)
        elif key != "pressure" and key in data.files:
            out[key] = _frame_grid(data[key], shape)
        else:
            out[key] = np.zeros(shape, np.float32)
    moisture = [f"season_{season}_moisture_{tracer}" for tracer in ("ocean", "recycled")]
    if set(moisture).issubset(data.files):
        out["moisture"] = sum(np.asarray(data[name], dtype=np.float32) for name in moisture)
    return out


def _humidity(moisture, temperature):
    """Column relative humidity: saved moisture over the solver's saturation.

    The capacity is the solver's own: its column saturation proxy at the
    season's temperature, smoothed as it smooths it, times the share at
    which it treats a storm track's air as saturated
    (``climate.STORM_TRACK_SATURATION``).
    """
    from .climate import STORM_TRACK_SATURATION, magnus_qsat
    from .satellite import blur
    capacity = blur(magnus_qsat(np.clip(temperature, -30.0, 45.0)), 2.0) * STORM_TRACK_SATURATION
    return np.clip(moisture / np.maximum(capacity, 1e-6), 0.0, 1.5)


def layer_cover(humidity, critical=CRITICAL_HUMIDITY):
    """Sundqvist et al. (1989) diagnostic cloud fraction from humidity."""
    relative = np.clip(np.asarray(humidity, dtype=np.float64), 0.0, 1.0)
    excess = np.clip((1.0 - relative) / (1.0 - critical), 0.0, 1.0)
    return np.where(relative > critical, 1.0 - np.sqrt(excess), 0.0)


def raining_cover(rain_mm_day, scale=RAIN_COVER_MM_DAY):
    """Cloud under falling rain, saturating with the rate."""
    rain = np.maximum(np.asarray(rain_mm_day, dtype=np.float64), 0.0)
    return 1.0 - np.exp(-rain / scale)


def ascent(pressure):
    """0-1 how much the season's air rises, from its pressure anomaly."""
    return np.clip((ASCENT_HIGH - np.asarray(pressure, dtype=np.float64))
                   / (ASCENT_HIGH - ASCENT_LOW), 0.0, 1.0)


def convective_cover(rain_mm_day):
    """Slingo (1987) convective cloud fraction from the rain rate."""
    rain = np.maximum(np.asarray(rain_mm_day, dtype=np.float64), 1e-6)
    return np.clip(SLINGO_A + SLINGO_B * np.log(rain), 0.0, SLINGO_MAX)


def stratocumulus_cover(sst_anomaly, pressure, latitude, sea):
    """Low cloud over cold subtropical sea under high pressure."""
    low, high = STRATOCUMULUS_LATITUDES
    band = np.clip((np.abs(latitude) - low) / 6.0, 0.0, 1.0) * np.clip(
        (high - np.abs(latitude)) / 8.0, 0.0, 1.0)
    cover = (STRATOCUMULUS_PER_C * np.clip(-np.asarray(sst_anomaly, dtype=np.float64), 0.0, None)
             + STRATOCUMULUS_PER_HPA * np.clip(pressure, 0.0, None))
    return np.clip(cover, 0.0, STRATOCUMULUS_MAX) * band * sea


def combine(*layers):
    """Independent layers overlap at random: 1 - Π(1 - c)."""
    clear = np.ones_like(np.asarray(layers[0], dtype=np.float64))
    for layer in layers:
        clear = clear * (1.0 - np.clip(layer, 0.0, 1.0))
    return 1.0 - clear


def _frame_grid(values, shape):
    from .grid_sampling import box_grid
    return box_grid(np.asarray(values, dtype=np.float32), shape)


def season_cover(world_dir, season):
    """This season's cloud cover (0-1) on the saved seasonal frame grid.

    Returns ``{"cover", "raining", "convective", "humid", "low",
    "temperature", "wind_u", "wind_v", "latitude"}``, or None when the world
    has no saved season to read.
    """
    from .freshness import stat_stamp
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    return _season_cover(path, stat_stamp(path), season)


@lru_cache(maxsize=4)
def _season_cover(path, stamp, season):
    del stamp
    if season not in SEASONS:
        raise ValueError("season must be midwinter, spring, midsummer or autumn")
    world_dir = os.path.dirname(path)
    with np.load(path, allow_pickle=False) as data:
        fields = _season_fields(data, season)
        if fields is None:
            return None
        shape = fields["temperature"].shape
        land = _frame_grid(np.asarray(data["land"], dtype=np.float32), shape) > 0.5
        sst = (_frame_grid(data["sst_anomaly"], shape) if "sst_anomaly" in data.files
               else np.zeros(shape, np.float32))
        raw = {name: np.asarray(data[f"season_{name}_precip_raw"], dtype=np.float64)
               for name in SEASONS if f"season_{name}_precip_raw" in data.files}
        annual = (np.asarray(data["precip_annual"], dtype=np.float64)
                  if "precip_annual" in data.files else None)
    temperature = fields["temperature"]
    if "moisture" in fields:
        humidity = _humidity(fields["moisture"], temperature)
    else:
        # Archives without the moisture frames: humidity read from the rain
        # alone, wetter than the season's own median is humid.
        rain = fields["precip_raw"]
        humidity = np.clip(0.5 + 0.3 * np.log1p(rain / max(float(np.median(rain)), 1e-6)), 0, 1)
    if len(raw) == len(SEASONS) and annual is not None:
        from .decision_maps import seasonal_precip_rates, season_weights_for
        from .grid_sampling import linear_grid
        from .satellite import blur
        rates = seasonal_precip_rates(np.stack([raw[name] for name in SEASONS]),
                                      linear_grid(annual, shape), season_weights_for(world_dir))
        rain_mm_day = blur(rates[SEASONS.index(season)] / 365.25, RAIN_SMOOTHING_CELLS)
    else:
        rain_mm_day = np.zeros(shape)
    height = shape[0]
    latitude = (90.0 - (np.arange(height) + 0.5) * 180.0 / height)[:, None] * np.ones((1, shape[1]))
    raining = raining_cover(rain_mm_day)
    convective = convective_cover(rain_mm_day)
    humid = HUMID_AIR_WEIGHT * layer_cover(humidity) * ascent(fields["pressure"])
    low = stratocumulus_cover(sst, fields["pressure"], latitude, ~land)
    from .satellite import blur
    out = {"cover": np.clip(blur(combine(raining, convective, humid, low), COVER_SMOOTHING_CELLS),
                            0.0, 1.0).astype(np.float32),
           "raining": raining.astype(np.float32), "convective": convective.astype(np.float32),
           "humid": humid.astype(np.float32), "low": low.astype(np.float32),
           "temperature": temperature, "wind_u": fields["wind_u"], "wind_v": fields["wind_v"],
           "latitude": latitude.astype(np.float32)}
    for value in out.values():
        value.setflags(write=False)
    return out


def global_mean_cover(cover, latitude):
    """Area-weighted mean cover (cos latitude)."""
    weight = np.cos(np.deg2rad(latitude))
    return float((cover * weight).sum() / weight.sum())


# ---------------------------------------------------------------------------
# The weather year's storms
# ---------------------------------------------------------------------------

def _saved_config(world_dir):
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}))
    return cfg


def season_day(world_dir, season):
    """The calendar day the saved season stands for, or None for a season
    the world does not solve.

    Weather Year's steps (``weather_year.step_date`` with one step per
    season), read from the world's calendar and orbit alone, so a picture
    of one season does not load the whole year's frames.
    """
    from .calendar import day_for_solar_longitude
    from .weather_year import PHASE_ZERO_SOLAR_LONGITUDE_DEG
    from .orbit import precessed_periapsis_phase_deg
    cfg = _saved_config(world_dir)
    seasons = list(getattr(cfg, "seasons", ()) or SEASONS)
    if season not in seasons:
        return None
    longitude = (PHASE_ZERO_SOLAR_LONGITUDE_DEG
                 + 360.0 * seasons.index(season) / len(seasons)) % 360.0
    day = round(day_for_solar_longitude(
        longitude, float(getattr(cfg, "year_length_days", 365.25)),
        float(getattr(cfg, "orbital_eccentricity", 0.0)),
        precessed_periapsis_phase_deg(cfg)), 3)
    return round(day, 2)


def track_point(track, day, year_days, window=STORM_WINDOW_DAYS):
    """Where a storm stands on ``day``: (lat, lon, wind) along its track.

    A date up to ``window`` days either side of the track is held at the
    track's end, so a storm of that week is drawn; further off, None.
    """
    if not track:
        return None
    days = np.array([float(point["day"]) for point in track])
    # Bring the date onto the track's own run of days (tracks cross new year).
    target = days[0] + (float(day) - days[0]) % year_days
    if target > days[-1] + window:
        target -= year_days
    if target < days[0] - window or target > days[-1] + window:
        return None
    clamped = float(np.clip(target, days[0], days[-1]))
    if len(days) == 1:
        point = track[0]
        return float(point["lat"]), float(point["lon"]), float(point.get("wind") or 0.0)
    index = int(np.clip(np.searchsorted(days, clamped), 1, len(days) - 1))
    a, b = track[index - 1], track[index]
    f = float(np.clip((clamped - float(a["day"])) / max(float(b["day"]) - float(a["day"]), 1e-6),
                      0.0, 1.0))
    lon_a, lon_b = float(a["lon"]), float(b["lon"])
    if lon_b - lon_a > 180:
        lon_b -= 360
    elif lon_a - lon_b > 180:
        lon_b += 360
    lon = ((lon_a + (lon_b - lon_a) * f + 180.0) % 360.0) - 180.0
    wind_a, wind_b = float(a.get("wind") or 0.0), float(b.get("wind") or 0.0)
    return (float(a["lat"]) + (float(b["lat"]) - float(a["lat"])) * f, lon,
            wind_a + (wind_b - wind_a) * f)


def storm_year(world_dir):
    """The weather year's storm tracks, as the clouds need them.

    ``{"available", "year_days", "day_hours", "events": [{"kind", "name",
    "track"}]}``. Reading the year traces every storm through every saved
    frame, so it is done once per revision of the cloud inputs and kept
    beside the cloud pictures in the map-tile cache.
    """
    from pathlib import Path
    from .manifest import atomic_write_json, read_json
    cache_dir = Path(world_dir) / ".map-tiles"
    if cache_dir.is_symlink():
        raise OSError("The tile cache must be inside the saved world.")
    stamp = revision(world_dir)
    path = cache_dir / f"storms-{stamp}.json"
    with _LOCK:
        drawing = _DRAWING.setdefault(str(path), threading.Lock())
    with drawing:
        kept = read_json(str(path), None)
        if isinstance(kept, dict) and kept.get("revision") == stamp:
            return kept
        from .weather_events import weather_events
        cfg = _saved_config(world_dir)
        try:
            events = weather_events(world_dir, storms_only=True)
        except LookupError:
            events = {"available": False}
        out = {"revision": stamp, "available": bool(events.get("available")),
               "year_days": float(getattr(cfg, "year_length_days", 365.25)),
               "day_hours": float(getattr(cfg, "day_length_hours", 24.0) or 24.0),
               "events": [{"kind": event["kind"], "name": event.get("name"),
                           "track": [{key: point[key] for key in ("day", "lat", "lon", "wind")
                                      if key in point} for point in event.get("track") or []]}
                          for event in events.get("events") or []]}
        if revision(world_dir) == stamp:
            cache_dir.mkdir(exist_ok=True)
            atomic_write_json(str(path), out)
        return out


def season_storms(world_dir, season, hours=0.0):
    """The weather year's storms near this season's date, where they stand.

    Each is ``{"kind", "name", "lat", "lon", "wind"}``. Empty when the world
    keeps no weather year.
    """
    day = season_day(world_dir, season)
    if day is None:
        return []
    year = storm_year(world_dir)
    if not year["available"]:
        return []
    year_days = year["year_days"]
    when = (day + float(hours) / year["day_hours"]) % year_days
    storms = []
    for event in year["events"]:
        stood = track_point(event["track"], when, year_days)
        if stood is None:
            continue
        lat, lon, wind = stood
        storms.append({"kind": event["kind"], "name": event.get("name"),
                       "lat": round(lat, 3), "lon": round(lon, 3), "wind": round(wind, 1)})
    return storms


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _sphere(width, height, rows=slice(None)):
    """Unit vectors and latitude/longitude (radians) of the sheet's pixels in
    ``rows``."""
    lon = ((np.arange(width) + 0.5) / width * 2.0 - 1.0) * np.pi
    lat = (0.5 - (np.arange(height) + 0.5) / height) * np.pi
    lat2, lon2 = np.meshgrid(lat[rows].astype(np.float32), lon.astype(np.float32), indexing="ij")
    cos_lat = np.cos(lat2)
    return (cos_lat * np.cos(lon2), cos_lat * np.sin(lon2), np.sin(lat2)), lat2, lon2


def _lattice(seed, size=64):
    rng = np.random.default_rng((int(seed) * 2654435761 + 0x5EED) % (2 ** 63))
    return rng.uniform(-1.0, 1.0, size ** 3).astype(np.float32), size


def _value_noise(x, y, z, table):
    """Trilinear value noise on a periodic random lattice, smoothstepped."""
    values, size = table
    xi, yi, zi = np.floor(x), np.floor(y), np.floor(z)
    fx, fy, fz = x - xi, y - yi, z - zi
    fx, fy, fz = (f * f * (3 - 2 * f) for f in (fx, fy, fz))
    xi, yi, zi = (np.mod(v.astype(np.int64), size) for v in (xi, yi, zi))
    x1, y1, z1 = (xi + 1) % size, (yi + 1) % size, (zi + 1) % size

    def at(i, j, k):
        return values[(i * size + j) * size + k]

    near = ((at(xi, yi, zi) * (1 - fx) + at(x1, yi, zi) * fx) * (1 - fy)
            + (at(xi, y1, zi) * (1 - fx) + at(x1, y1, zi) * fx) * fy)
    far = ((at(xi, yi, z1) * (1 - fx) + at(x1, yi, z1) * fx) * (1 - fy)
           + (at(xi, y1, z1) * (1 - fx) + at(x1, y1, z1) * fx) * fy)
    return near * (1 - fz) + far * fz


def _fbm(points, table, base, octaves, gain=0.55):
    """Fractal value noise at points on the unit sphere, about -1 to 1."""
    x, y, z = points
    total = np.zeros(x.shape, dtype=np.float32)
    amplitude, norm, frequency = 1.0, 0.0, base
    for octave in range(octaves):
        shift = 17.31 * octave
        total += amplitude * _value_noise(x * frequency + shift, y * frequency - shift,
                                          z * frequency + 2 * shift, table)
        norm += amplitude
        amplitude *= gain
        frequency *= 2.03
    return total / norm


def _upsampler(values, width, height):
    """A frame-grid field drawn on the sheet, a band of rows at a time.

    ``grid_sampling.linear_grid`` (bilinear, longitude wrapping, latitude
    clamped) to the sheet's shape, in its own arithmetic, but returning
    ``rows(band)`` for just the rows asked for: a whole sheet's float64
    working planes held about a hundred megabytes per field.
    """
    source = np.asarray(np.asarray(values, dtype=np.float32), dtype=float)
    h, w = source.shape
    if source.shape == (height, width):
        return lambda band: source[band].astype(np.float32)
    # Scaled as linear_grid scales it, so the same numbers come out.
    magnitude = max(float(np.max(np.abs(source))), np.finfo(float).tiny)
    scaled = source / magnitude
    low, high = scaled.min(), scaled.max()
    y_all = np.clip((np.arange(height) + 0.5) * h / height - 0.5, 0, h - 1)
    x = (np.arange(width) + 0.5) * w / width - 0.5
    c = np.floor(x).astype(int)
    fx = (x - c)[None, :]
    left, right = c % w, (c + 1) % w

    def rows(band):
        y = y_all[band]
        r = np.floor(y).astype(int)
        fy = (y - r)[:, None]
        lower = np.minimum(r + 1, h - 1)
        top = scaled[np.ix_(r, left)] * (1 - fx) + scaled[np.ix_(r, right)] * fx
        bottom = scaled[np.ix_(lower, left)] * (1 - fx) + scaled[np.ix_(lower, right)] * fx
        out = top * (1 - fy) + bottom * fy
        return (np.clip(out, low, high) * magnitude).astype(np.float32)
    return rows


def _displaced(field, dx, dy, top=0):
    """``field`` read ``dx``, ``dy`` pixels away, for the band of rows from
    ``top`` that ``dx``, ``dy`` cover: bilinear, longitude wraps."""
    height, width = field.shape
    x = np.arange(width)[None, :] + dx
    y = np.clip(np.arange(top, top + dx.shape[0])[:, None] + dy, 0.0, height - 1.001)
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = x - x0, y - y0
    x0 %= width
    x1 = (x0 + 1) % width
    y1 = np.minimum(y0 + 1, height - 1)
    return ((field[y0, x0] * (1 - fx) + field[y0, x1] * fx) * (1 - fy)
            + (field[y1, x0] * (1 - fx) + field[y1, x1] * fx) * fy).astype(np.float32)


def _blur_rows(values, sigma):
    """``satellite.blur`` of a whole sheet, handed out a band of rows at a time.

    The same separable kernel and the same sums in the same order, so the
    same numbers; the across pass is kept whole (one plane) and the down
    pass drawn per band, rather than the five whole planes blur holds.
    """
    radius = max(1, int(np.ceil(3 * sigma)))
    offsets = np.arange(-radius, radius + 1)
    kernel = np.exp(-0.5 * (offsets / float(sigma)) ** 2)
    kernel /= kernel.sum()
    values = np.asarray(values, dtype=np.float32)
    height = values.shape[0]
    across = np.zeros_like(values)
    for top in range(0, height, TEXTURE_BAND_ROWS):
        rows = slice(top, top + TEXTURE_BAND_ROWS)
        for offset, weight in zip(offsets, kernel):
            across[rows] += weight * np.roll(values[rows], int(offset), axis=1)

    def rows(band):
        index = np.arange(height)[band]
        out = np.zeros((len(index), values.shape[1]), dtype=np.float32)
        for offset, weight in zip(offsets, kernel):
            # The poles repeat, as blur pads them.
            out += weight * across[np.clip(index + int(offset), 0, height - 1)]
        return out
    return rows


def swirl_density(storms, lat, lon, spin, radius_km):
    """Spiral storm cloud: arms, a dense core, and a clear eye in a strong one.

    ``lat``, ``lon`` are pixel positions in radians; ``spin`` the planet's
    rotation sign. Cyclonic turning is anticlockwise seen from above in the
    northern hemisphere of a prograde planet, and mirrors with either.
    """
    density = np.zeros(np.shape(lat), dtype=np.float32)
    for storm in storms:
        cyclone = storm["kind"] == "cyclone"
        wind = max(float(storm["wind"]), 12.0)
        reach = (CYCLONE_RADIUS_KM * (0.7 + wind / 60.0) if cyclone
                 else FRONTAL_RADIUS_KM * (0.8 + wind / 80.0)) / float(radius_km)
        clat, clon = math.radians(storm["lat"]), math.radians(storm["lon"])
        # Local east and north offsets, in radians of arc.
        dlon = (lon - clon + np.pi) % (2 * np.pi) - np.pi
        east = dlon * np.cos(lat)
        north = lat - clat
        r = np.hypot(east, north)
        near = r < reach * 2.2
        if not near.any():
            continue
        rr = r[near] / reach
        theta = np.arctan2(north[near], east[near])
        turn = float(spin) * (1.0 if storm["lat"] >= 0 else -1.0)
        # Whole arms, so the bands close round the centre: a cyclone's
        # rain bands, or a frontal low's single comma.
        arms = 2 if cyclone else 1
        tightness = 2.4 if cyclone else 1.4
        # Outward along a band the angle falls (anticlockwise inflow).
        band = 0.5 + 0.5 * np.cos(arms * (theta + turn * tightness * np.log(rr + 0.06)))
        envelope = np.exp(-rr ** 2 * 1.6)
        core = np.exp(-(rr / (0.3 if cyclone else 0.25)) ** 2)
        swirl = np.clip(band ** 1.3 * envelope * 1.4 + core, 0.0, 1.0)
        if cyclone and wind >= 33.0:
            eye = 0.035 + 0.02 * min(1.0, (wind - 33.0) / 30.0)
            swirl *= np.clip((rr - eye) / eye, 0.0, 1.0)
        density[near] = np.maximum(density[near], swirl.astype(np.float32))
    return density


def cloud_sheet(world_dir, season, frame=0, width=SHEET_WIDTH):
    """The equirectangular cloud layer as RGBA pixels (H, W, 4), uint8.

    ``frame`` steps the drift: the cloud texture rides the season's wind
    for ``frame * DRIFT_STEP_HOURS`` hours of the world's day, and storms
    move along their tracks. Frame 0 is the still picture.
    """
    cover = season_cover(world_dir, season)
    if cover is None:
        raise LookupError("This world keeps no saved seasons to read clouds from.")
    from .config import load_saved_config, rotation_sign
    from .manifest import read_json
    cfg, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}))
    height = width // 2
    table = _lattice(int(cfg.seed or 0))
    hours = float(int(frame) % DRIFT_FRAMES) * DRIFT_STEP_HOURS
    radius_m = float(cfg.radius_km) * 1000.0
    period = DRIFT_FRAMES * DRIFT_STEP_HOURS
    storms = season_storms(world_dir, season, hours)
    spin = rotation_sign(cfg)
    # The sheet is drawn a band of rows at a time: whole-sheet working
    # planes (the noise's lattice indices, float64 resampling) held several
    # hundred megabytes. Only the cover the edge warp reads across bands,
    # and the alpha and brightness the shadow needs, are whole sheets.
    cover_rows = _upsampler(cover["cover"], width, height)
    wind_u, wind_v = (_upsampler(cover[key], width, height) for key in ("wind_u", "wind_v"))
    temperature = _upsampler(cover["temperature"], width, height)
    sky = np.empty((height, width), dtype=np.float32)
    for top in range(0, height, TEXTURE_BAND_ROWS):
        rows = slice(top, top + TEXTURE_BAND_ROWS)
        sky[rows] = cover_rows(rows)
    alpha = np.empty((height, width), dtype=np.float32)
    brightness = np.empty((height, width), dtype=np.float32)
    for top in range(0, height, TEXTURE_BAND_ROWS):
        rows = slice(top, top + TEXTURE_BAND_ROWS)
        points, lat, lon = _sphere(width, height, rows)
        # Cover is a smooth climatology; the edges of real cloud fields are
        # ragged, so it is read through a gentle noise warp (EDGE_WARP_PX).
        dx, dy = edge_warp(points, table)
        amount = _displaced(sky, dx * width / SHEET_WIDTH, dy * width / SHEET_WIDTH, top)
        alpha[rows], brightness[rows] = cloud_density(
            points, lat, lon, amount, wind_u(rows), wind_v(rows), temperature(rows), table,
            hours=hours, period=period, radius_m=radius_m, storms=storms, spin=spin,
            radius_km=float(cfg.radius_km))
    del sky
    # Shadows fall away from the northwest light: south and east.
    shadow = np.roll(np.roll(alpha, SHADOW_OFFSET_PX, axis=1), SHADOW_OFFSET_PX, axis=0)
    shadow[:SHADOW_OFFSET_PX] = 0.0
    shadow_rows = _blur_rows(shadow, SHADOW_BLUR)
    del shadow
    out = np.empty((height, width, 4), dtype=np.uint8)
    for top in range(0, height, TEXTURE_BAND_ROWS):
        rows = slice(top, top + TEXTURE_BAND_ROWS)
        out[rows] = cloud_pixels(alpha[rows], brightness[rows], shadow_rows(rows))
    return out


def edge_warp(points, table):
    """The noise warp (pixels of the World sheet across and down) the cloud
    cover is read through at points on the sphere."""
    shifted = [points[0] + 0.31, points[1] - 0.17, points[2] + 0.53]
    return (_fbm(points, table, 4.0, 3) * EDGE_WARP_PX,
            _fbm(shifted, table, 4.0, 3) * EDGE_WARP_PX)


def cloud_density(points, lat, lon, amount, u, v, temperature, table, *, hours, period,
                  radius_m, storms, spin, radius_km, detail=None):
    """Cloud at points on the sphere: its opacity and brightness (0-1).

    ``amount`` is the cover read there, ``u``, ``v`` and ``temperature`` the
    season's wind and warmth; ``lat``, ``lon`` in radians. The texture rides
    the wind for ``hours`` of a loop of ``period`` hours. ``detail``
    (frequency, weight) blends in the same texture at a finer scale, for a
    map much finer than the World sheet, where the World's texture is one
    smooth blob.
    """
    # The wind as a direction on the sphere, for streaks and drift.
    east = (-np.sin(lon), np.cos(lon), np.zeros_like(lon))
    north = (-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat))
    wind = [u * east[i] + v * north[i] for i in range(3)]
    # Streaks lengthen with the wind and vanish in a calm, so they turn
    # smoothly where the winds reverse rather than flipping at a latitude.
    speed = np.maximum(np.sqrt(sum(w * w for w in wind)), STREAK_WIND_MS)

    def texture_at(shift_hours):
        # Carried downwind, then streaked along the wind.
        travel = shift_hours * 3600.0 / radius_m
        moved = [points[i] - wind[i] * travel for i in range(3)]
        streak = _fbm(moved, table, 3.0, 2)
        warped = [moved[i] + wind[i] / speed * streak * 0.08 for i in range(3)]
        texture = _fbm(warped, table, TEXTURE_FREQUENCY, TEXTURE_OCTAVES)
        if detail is None:
            return texture
        frequency, weight = detail
        return texture * (1.0 - weight) + _fbm(warped, table, frequency, TEXTURE_OCTAVES) * weight

    if hours:
        # Two texture phases a loop apart, faded so the loop is seamless.
        weight = hours / period
        noise = texture_at(hours) * (1.0 - weight) + texture_at(hours - period) * weight
    else:
        noise = texture_at(0.0)
    texture = np.clip(0.5 + noise * 1.35, 0.0, 1.0)
    # Cover decides how much of the sky the texture fills; a cell is never
    # a flat sheet, so even an overcast season keeps breaks in it.
    soft = 0.11
    density = np.clip((texture - (1.0 - 0.92 * amount) + soft) / (2.0 * soft), 0.0, 1.0)
    density = density * density * (3.0 - 2.0 * density)
    # Thickness: warm, wet air builds deep bright cloud; cold air thin cloud.
    warm = np.clip((temperature + 35.0) / 45.0, 0.35, 1.0)
    density = density * (0.45 + 0.55 * amount) * warm
    if storms:
        swirl = swirl_density(storms, lat, lon, spin, radius_km)
        # The swirl is cloud too: the same texture runs through its bands.
        density = np.maximum(density, np.clip(swirl * (0.35 + 0.9 * texture), 0.0, 1.0))
    # Inside a cloud field the tops are lumpy: thinner and greyer where the
    # texture dips, so an overcast region still reads as cloud, not paint.
    alpha = np.clip(density, 0.0, 1.0) ** 0.85 * (0.72 + 0.24 * texture)
    brightness = 0.78 + 0.1 * density + 0.12 * texture
    return alpha, brightness


def cloud_pixels(alpha, brightness, shadow):
    """RGBA uint8 of cloud (opacity, brightness) over its own ``shadow``."""
    white = np.array((250.0, 251.0, 253.0), np.float32)
    dark = np.array((10.0, 14.0, 22.0), np.float32)
    s = shadow * SHADOW_STRENGTH
    out_alpha = alpha + s * (1.0 - alpha)
    rgb = ((brightness[..., None] * white * alpha[..., None]
            + dark * (s * (1.0 - alpha))[..., None]) / np.maximum(out_alpha, 1e-6)[..., None])
    return np.dstack((np.clip(rgb, 0, 255), np.clip(out_alpha * 255.0, 0, 255))).astype(np.uint8)


# ---------------------------------------------------------------------------
# The served layer
# ---------------------------------------------------------------------------

#: What a cloud picture is drawn from. The weather sheet holds the weather
#: year's seed, so its storms.
DEPENDENCIES = ("world_data.npz", "world_config.json", "weather_sheet.json")
_LOCK = threading.Lock()
_DRAWING: dict = {}
_PROJECTED: "OrderedDict[tuple, bytes]" = OrderedDict()
PROJECTED_KEPT = 6


def revision(world_dir):
    """Names this world's cloud inputs; any change draws the clouds again."""
    from .freshness import digest, input_stamp
    return digest({"clouds": CLOUD_VERSION, "inputs": input_stamp(world_dir, DEPENDENCIES)})[:24]


def normalise_season(value):
    season = str(value or "").strip().lower()
    if season not in SEASONS:
        raise ValueError("season must be midwinter, spring, midsummer or autumn")
    return season


def normalise_frame(value):
    try:
        frame = int(value or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("frame must be a whole number") from exc
    if not 0 <= frame < DRIFT_FRAMES:
        raise ValueError(f"frame must be between 0 and {DRIFT_FRAMES - 1}")
    return frame


def season_summary(world_dir, season):
    """What a season's clouds are drawn from, for the controls beside them."""
    season = normalise_season(season)
    cover = season_cover(world_dir, season)
    if cover is None:
        return {"available": False, "season": season,
                "note": "This world keeps no saved seasons to read clouds from."}
    storms = season_storms(world_dir, season)
    day = season_day(world_dir, season)
    # Every saved season's day, so the look can follow the date the Weather
    # year or the Sky window is moved to (web/shared-helpers.js shareWorldDate).
    days = {name: season_day(world_dir, name) for name in SEASONS}
    return {"available": True, "season": season, "revision": revision(world_dir),
            "day_of_year": day,
            "season_days": {name: value for name, value in days.items() if value is not None},
            "year_days": float(getattr(_saved_config(world_dir), "year_length_days", 365.25)),
            "cover": round(global_mean_cover(cover["cover"], cover["latitude"]), 3),
            "storms": storms,
            "drift": {"frames": DRIFT_FRAMES, "step_hours": DRIFT_STEP_HOURS}}


def sheet_path(world_dir, season, frame=0):
    """The equirectangular cloud picture, drawn once and kept as a cache.

    Kept in the world's map-tile cache (a derived drawing the storage panel
    can reclaim), keyed by the inputs' revision, never beside saved files.
    """
    from pathlib import Path
    from . import map_tiles
    from .windows_safe import replace_file
    season, frame = normalise_season(season), normalise_frame(frame)
    cache_dir = Path(world_dir) / ".map-tiles"
    if cache_dir.is_symlink():
        raise OSError("The tile cache must be inside the saved world.")
    cache_dir.mkdir(exist_ok=True)
    stamp = revision(world_dir)
    path = cache_dir / f"clouds-{stamp}-{season}-{frame}.webp"
    with _LOCK:
        drawing = _DRAWING.setdefault(str(path), threading.Lock())
    try:
        with drawing:
            if not path.exists():
                pixels = cloud_sheet(world_dir, season, frame)
                if revision(world_dir) != stamp:
                    raise OSError("The world changed while its clouds were drawing.")
                body = io.BytesIO()
                Image.fromarray(pixels, "RGBA").save(body, format="WEBP", quality=82, method=2)
                temporary = path.with_suffix(".tmp")
                temporary.write_bytes(body.getvalue())
                replace_file(temporary, path)
                map_tiles._trim(cache_dir)
    finally:
        with _LOCK:
            if _DRAWING.get(str(path)) is drawing and not drawing.locked():
                del _DRAWING[str(path)]
    return path


def cloud_layer(world_dir, season, frame=0, *, projection="equirectangular", centre_lon=0.0):
    """The cloud picture as served: WebP bytes, in the map's projection.

    Turned and warped exactly as the map's own sheet is
    (``presentation.turn_source`` and ``project_image``), so laid over the
    map's box it lands on the same ground.
    """
    from .presentation import normalise_projection, project_image, turn_source
    path = sheet_path(world_dir, season, frame)
    projection = normalise_projection(projection)
    centre = ((float(centre_lon) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    if projection == "equirectangular" and not centre:
        return path.read_bytes()
    key = (str(path), projection, round(centre, 3))
    with _LOCK:
        if key in _PROJECTED:
            _PROJECTED.move_to_end(key)
            return _PROJECTED[key]
    with Image.open(path) as image:
        image.load()
        warped = project_image(turn_source(image.convert("RGBA"), centre), projection)
    body = io.BytesIO()
    warped.save(body, format="WEBP", quality=82, method=2)
    with _LOCK:
        _PROJECTED[key] = body.getvalue()
        while len(_PROJECTED) > PROJECTED_KEPT:
            _PROJECTED.popitem(last=False)
    return _PROJECTED[key]
