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
derived, so an Earth-like world is about half cloudy from above.

**Kinds.** That cloud is split, by optical depth so the parts recombine to
exactly the whole, into five kinds (:func:`kind_shares`): the raining cloud
is convective where the air is warm and a layer deck where it is not; the
convective cloud towers into cumulonimbus where the rain is heavy and stays
cumulus otherwise; the humid rising air's cloud is part cirrus (more of it
where that air is not raining) and part middle layer; the marine decks are
the low kind. Cumulus and cumulonimbus build with the day's heating over
land: their cover follows the sun's height a few hours earlier, scaled so
the day's mean is the season's.

**Drawing.** Each kind is a seeded random field with its own spectrum on
the ground, in km (:data:`LOOKS`): layer cloud and cirrus at the scale of
the weather systems, stratocumulus decks of hundreds of km, cumulonimbus
anvils tens of km across in clusters, cumulus a km or so across in fields.
The field is thresholded so the kind covers its own share of the sky at any
zoom: the scales a map's pixel cannot show are carried as a soft edge, so
the World sheet shows a cumulus field as a textured haze and a region map
shows its cells. Measured against the diagnosed cover per kind in
docs/design/tp2-clouds.md. The cells' places are seeded and illustration;
their cover, kind, size and height are not.

* the weather year's storms (world/weather_events.py) are drawn as spiral
  swirls at their tracked positions, sized by their wind; the spiral is a
  drawing, the position, date and strength are the weather year's;
* **shadows** fall from the world's own sun at the frame's hour
  (``sky_observatory.sun_direction``, as the night side's), each kind's
  from its own height: ``height x cot(elevation)`` away from the sun. On the
  World sheet that is under a pixel; on a region map a cumulus field's
  shadows lie beside it;
* drift carries the cloud with the season's wind, smoothed to the weather
  systems' scale, and each octave changes as it goes, smaller ones faster.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import io
import math
import os
import threading
from functools import lru_cache

import numpy as np
from PIL import Image

CLOUD_VERSION = 2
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

#: The wind (m/s) under which cloud is no longer drawn out along it.
STREAK_WIND_MS = 8.0
#: Rows of the sheet whose texture is drawn at once (bounds the memory).
TEXTURE_BAND_ROWS = 64
#: Storm swirl radius by kind, km, and how it grows with wind (m/s).
CYCLONE_RADIUS_KM = 560.0
FRONTAL_RADIUS_KM = 900.0
#: Storms within this many days of the date are drawn.
STORM_WINDOW_DAYS = 2.0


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


#: The five kinds of cloud drawn, top of the picture last.
KINDS = ("low", "cumulus", "layer", "thunderstorm", "cirrus")
#: Rain from warm air is convective: the share of the raining cloud that is
#: convective (cumulus and cumulonimbus, not a layer deck) grows with the
#: surface air from CONVECTIVE_RAIN_C[0] to [1].
CONVECTIVE_RAIN_C = (12.0, 24.0)
#: Of the convective cloud, the share that towers into cumulonimbus grows
#: with the rain from DEEP_RAIN_MM_DAY[0] to [1].
DEEP_RAIN_MM_DAY = (3.0, 10.0)
#: The share of the humid rising air's cloud that is high (cirrus): at
#: least CIRRUS_SHARE[0], up to [1] where that air is not raining (thin,
#: high cloud over the storms' outflow and the jets, not a raining deck).
CIRRUS_SHARE = (0.4, 0.8)


def _depth(cover):
    """The optical depth of a random-overlap cover: ``-ln(1 - c)``. Depths
    add where covers combine at random, so a cover splits by its depth."""
    return -np.log1p(-np.clip(np.asarray(cover, dtype=np.float64), 0.0, 0.999))


def kind_shares(raining, convective, humid, low, rain_mm_day, temperature):
    """Each kind's share (0-1, summing to one where there is cloud) of the
    season's cloud, from the four diagnosed layers:

    * the raining cloud is convective where the air is warm, a layer deck
      (nimbostratus) where it is not;
    * the convective cloud (Slingo's, and the warm share of the raining
      cloud) is cumulonimbus where the rain is heavy, cumulus otherwise;
    * the humid rising air's cloud is part high (cirrus), more of it where
      it is not raining, the rest a middle layer (altostratus);
    * marine stratocumulus is the low kind.

    Covers are split by optical depth, so the kinds put back together at
    random overlap are exactly the season's cloud.
    """
    warm = np.clip((temperature - CONVECTIVE_RAIN_C[0]) / (CONVECTIVE_RAIN_C[1] - CONVECTIVE_RAIN_C[0]),
                   0.0, 1.0)
    deep = np.clip((rain_mm_day - DEEP_RAIN_MM_DAY[0]) / (DEEP_RAIN_MM_DAY[1] - DEEP_RAIN_MM_DAY[0]),
                   0.0, 1.0)
    high = CIRRUS_SHARE[0] + (CIRRUS_SHARE[1] - CIRRUS_SHARE[0]) * (1.0 - np.clip(raining, 0.0, 1.0))
    rain, air = _depth(raining), _depth(humid)
    convective_depth = _depth(convective) + warm * rain
    depth = {"thunderstorm": deep * convective_depth,
             "cumulus": (1.0 - deep) * convective_depth,
             "layer": (1.0 - warm) * rain + (1.0 - high) * air,
             "cirrus": high * air,
             "low": _depth(low)}
    total = sum(depth.values())
    some = total > 1e-9
    return {name: np.where(some, value / np.maximum(total, 1e-9), 1.0 if name == "layer" else 0.0)
            for name, value in depth.items()}


def split_cover(cover, shares):
    """Each kind's own cover from the whole cover and the kinds' shares of
    its optical depth; at random overlap they recombine to ``cover``."""
    clear = 1.0 - np.clip(np.asarray(cover, dtype=np.float64), 0.0, 0.999)
    return {name: (1.0 - clear ** share).astype(np.float32) for name, share in shares.items()}


def _frame_grid(values, shape):
    from .grid_sampling import box_grid
    return box_grid(np.asarray(values, dtype=np.float32), shape)


def season_cover(world_dir, season):
    """This season's cloud cover (0-1) on the saved seasonal frame grid.

    Returns ``{"cover", "raining", "convective", "humid", "low",
    "temperature", "wind_u", "wind_v", "latitude", "land"}`` and each kind's
    own cover as ``kind_<name>`` (:data:`KINDS`, recombining at random
    overlap to ``cover``), or None when the world has no saved season to
    read.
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
    total = np.clip(blur(combine(raining, convective, humid, low), COVER_SMOOTHING_CELLS), 0.0, 1.0)
    shares = kind_shares(raining, convective, humid, low, rain_mm_day, temperature)
    # Shares smoothed as the cover is, then put back to summing to one.
    shares = {name: np.clip(blur(value, COVER_SMOOTHING_CELLS), 0.0, None) for name, value in shares.items()}
    whole = np.maximum(sum(shares.values()), 1e-9)
    kinds = split_cover(total, {name: value / whole for name, value in shares.items()})
    out = {"cover": total.astype(np.float32),
           "raining": raining.astype(np.float32), "convective": convective.astype(np.float32),
           "humid": humid.astype(np.float32), "low": low.astype(np.float32),
           "temperature": temperature, "wind_u": fields["wind_u"], "wind_v": fields["wind_v"],
           "latitude": latitude.astype(np.float32), "land": land,
           **{f"kind_{name}": kinds[name] for name in KINDS}}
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


def _calendar_clock(world_dir):
    """The calendar's year in days, its day in hours, and its days in one turn
    of the planet (world/calendar.py ``counted_calendar``): the weather year's
    storms are dated by them, the sun (:func:`season_day`) by turns."""
    from .calendar import counted_per_turn
    cfg = _saved_config(world_dir)
    turn = float(getattr(cfg, "day_length_hours", 24.0) or 24.0)
    per_turn = counted_per_turn(turn)
    return float(getattr(cfg, "year_length_days", 365.25)) * per_turn, turn / per_turn, per_turn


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
        year_days, day_hours, _per_turn = _calendar_clock(world_dir)
        try:
            events = weather_events(world_dir, storms_only=True)
        except LookupError:
            events = {"available": False}
        out = {"revision": stamp, "available": bool(events.get("available")),
               "year_days": year_days, "day_hours": day_hours,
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
    when = (day * _calendar_clock(world_dir)[2] + float(hours) / year["day_hours"]) % year_days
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


def _hash_unit(ix, iy, iz, salt):
    """A value in [-1, 1) for each integer lattice point: a hash, not a
    table, so the lattice never repeats however fine it is read."""
    with np.errstate(over="ignore"):
        h = (ix.astype(np.int64).view(np.uint64) * np.uint64(0x9E3779B185EBCA87)
             ^ iy.astype(np.int64).view(np.uint64) * np.uint64(0xC2B2AE3D27D4EB4F)
             ^ iz.astype(np.int64).view(np.uint64) * np.uint64(0x165667B19E3779F9)
             ^ np.uint64(salt & 0xFFFFFFFFFFFF) * np.uint64(0x27D4EB2F165667C5))
        h ^= h >> np.uint64(29)
        h *= np.uint64(0xBF58476D1CE4E5B9)
        h ^= h >> np.uint64(32)
    return (h >> np.uint64(40)).astype(np.float32) / np.float32(8388608.0) - np.float32(1.0)


def _value_noise(x, y, z, salt):
    """Trilinear value noise on a hashed integer lattice, smoothstepped."""
    xi, yi, zi = np.floor(x), np.floor(y), np.floor(z)
    fx, fy, fz = x - xi, y - yi, z - zi
    fx, fy, fz = (f * f * (3 - 2 * f) for f in (fx, fy, fz))
    xi, yi, zi = (v.astype(np.int64) for v in (xi, yi, zi))
    out = None
    for dx in (0, 1):
        wx = fx if dx else 1 - fx
        for dy in (0, 1):
            wy = fy if dy else 1 - fy
            for dz in (0, 1):
                wz = fz if dz else 1 - fz
                term = _hash_unit(xi + dx, yi + dy, zi + dz, salt) * (wx * wy * wz)
                out = term if out is None else out + term
    return out.astype(np.float32)


def _nearest_point(x, y, z, salt):
    """Distance (in lattice steps) to the nearest of one seeded point per
    lattice cell (Worley's cellular noise): round cells, not a lattice's
    diamonds."""
    xi, yi, zi = (np.floor(v).astype(np.int64) for v in (x, y, z))
    fx, fy, fz = x - xi, y - yi, z - zi
    best = np.full(np.shape(x), 9.0, dtype=np.float32)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                cx, cy, cz = xi + dx, yi + dy, zi + dz
                px = dx + 0.5 + 0.5 * _hash_unit(cx, cy, cz, salt) - fx
                py = dy + 0.5 + 0.5 * _hash_unit(cx, cy, cz, salt ^ 0x3C3C) - fy
                pz = dz + 0.5 + 0.5 * _hash_unit(cx, cy, cz, salt ^ 0x7E7E) - fz
                np.minimum(best, px * px + py * py + pz * pz, out=best)
    return np.sqrt(best)


@lru_cache(maxsize=1)
def _normal_tables():
    """``(z, Phi(z))`` on a fine grid, and value noise's own quantiles
    against the normal's, so an octave can be read as a unit normal."""
    z = np.linspace(-8.0, 8.0, 4001)
    phi = 0.5 * (1.0 + np.array([math.erf(v / math.sqrt(2.0)) for v in z]))
    rng = np.random.default_rng(20261217)
    sample = _value_noise(*(rng.uniform(-500.0, 500.0, 400_000).astype(np.float32) for _ in range(3)),
                          salt=1)
    ranks = np.linspace(0.0005, 0.9995, 2001)
    cells = -_nearest_point(*(rng.uniform(-500.0, 500.0, 200_000).astype(np.float32) for _ in range(3)),
                            salt=1)
    normals = np.interp(ranks, phi, z)
    return (z, phi, np.quantile(sample, ranks).astype(np.float64), normals,
            np.quantile(cells, ranks).astype(np.float64))


#: Lookup tables are read on a uniform grid of this many steps: an index,
#: not a search (a fifth of a sheet's time went on searching).
LUT_STEPS = 8192


@lru_cache(maxsize=1)
def _luts():
    """Uniform-grid tables: Phi on [-8, 8], its inverse on [0, 1], and value
    and cellular noise to a unit normal on their own ranges."""
    z, phi, quantiles, normals, cells = _normal_tables()
    grid_z = np.linspace(-8.0, 8.0, LUT_STEPS)
    grid_p = np.linspace(0.0, 1.0, LUT_STEPS)
    grid_v = np.linspace(-1.0, 1.0, LUT_STEPS)
    grid_c = np.linspace(float(cells[0]), float(cells[-1]), LUT_STEPS)
    return ((-8.0, 8.0, np.interp(grid_z, z, phi).astype(np.float32)),
            (0.0, 1.0, np.interp(grid_p, phi, z).astype(np.float32)),
            (-1.0, 1.0, np.interp(grid_v, quantiles, normals).astype(np.float32)),
            (float(cells[0]), float(cells[-1]), np.interp(grid_c, cells, normals).astype(np.float32)))


def _lookup(values, table):
    low, high, out = table
    index = (np.asarray(values, dtype=np.float32) - np.float32(low)) * np.float32((LUT_STEPS - 1) / (high - low))
    return out[np.clip(index + np.float32(0.5), 0, LUT_STEPS - 1).astype(np.int32)]


def normal_cdf(x):
    return _lookup(x, _luts()[0])


def normal_quantile(p):
    return _lookup(p, _luts()[1])


def _gaussian_octave(x, y, z, salt):
    """One octave of value noise, read through its own distribution as a
    unit normal (a sum of such octaves is a unit normal too)."""
    return _lookup(_value_noise(x, y, z, salt), _luts()[2])


def _gaussian_cells(x, y, z, salt):
    """Cellular noise (nearness to a seeded point) read as a unit normal:
    thresholded, it is round cells that grow with the cover."""
    return _lookup(-_nearest_point(x, y, z, salt), _luts()[3])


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


def _displaced(field, dx, dy, top=0, wrap=True):
    """``field`` read ``dx``, ``dy`` pixels away, for the band of rows from
    ``top`` that ``dx``, ``dy`` cover: bilinear; longitude wraps unless
    ``wrap`` is off (a map's frame), where the edge is held."""
    height, width = field.shape
    x = np.arange(width)[None, :] + dx
    if not wrap:
        x = np.clip(x, 0.0, width - 1.001)
    y = np.clip(np.arange(top, top + dx.shape[0])[:, None] + dy, 0.0, height - 1.001)
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = x - x0, y - y0
    x0 %= width
    x1 = (x0 + 1) % width
    y1 = np.minimum(y0 + 1, height - 1)
    return ((field[y0, x0] * (1 - fx) + field[y0, x1] * fx) * (1 - fy)
            + (field[y1, x0] * (1 - fx) + field[y1, x1] * fx) * fy).astype(np.float32)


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


@dataclass(frozen=True)
class CloudLook:
    """How a kind of cloud is drawn. Sizes are on the ground (km), so the
    same cloud shows more of itself on a finer map and none of its own cells
    where a pixel is wider than they are."""

    height_km: float       # the height its shadow is cast from
    largest_km: float      # its largest features (wavelength)
    smallest_km: float     # its finest
    gain: float            # amplitude kept per halving of the wavelength
    streak_km: float       # how far it is drawn out along the wind
    soft: float            # its edge, in standard deviations of its field
    opacity: float
    brightness: float
    shadow: float          # how dark its shadow is (how thick it is)
    life_hours: float      # how long its largest features last
    salt: int
    cells_km: float = 0.0  # a field of cells this size and under, gathered
                           # into clusters by the larger scales (0: one field)


#: Heights from the cloud atlas' own levels (low under 2 km, middle 2-7 km,
#: high above); a cumulonimbus is cast from the middle of its tower.
#: Sizes: cumulus about a km across, a few km apart (cells of the 6 km
#: octave), gathered into fields up to 160 km; cumulonimbus anvils tens of
#: km across (cells of the 150 km octave) in clusters up to 600 km;
#: stratocumulus decks of hundreds of km roughened down to 300 m; layer
#: cloud and cirrus at the 1500 km scale of the weather systems that make
#: them, cirrus drawn out 200 km along the wind.
LOOKS = {
    "low": CloudLook(0.8, 400.0, 0.3, 0.55, 0.0, 0.15, 0.80, 0.86, 0.45, 12.0, 0x10F),
    "cumulus": CloudLook(1.5, 160.0, 0.15, 0.6, 0.0, 0.10, 0.92, 0.97, 0.60, 2.0, 0xC0, 6.0),
    "layer": CloudLook(4.0, 1500.0, 1.0, 0.50, 60.0, 0.25, 0.88, 0.82, 0.55, 24.0, 0x1A7),
    "thunderstorm": CloudLook(8.0, 600.0, 0.5, 0.45, 0.0, 0.10, 1.00, 1.00, 0.85, 4.0, 0x7B, 150.0),
    "cirrus": CloudLook(9.0, 1500.0, 1.0, 0.62, 200.0, 0.35, 0.50, 0.98, 0.15, 18.0, 0xC1),
}
#: An octave is drawn once its wavelength spans this many pixels; finer
#: octaves are carried as the edge's softness, so a kind's cover is its own
#: at every zoom and its cells appear as the map is able to show them.
RESOLVE_PX = 4.0
#: Cumulus and cumulonimbus build with the day's heating over land: their
#: cover follows the sun's height this many hours of a 24-hour day earlier,
#: with this much of that swing over the sea (which hardly warms by day).
DIURNAL_LAG_HOURS = {"cumulus": 3.0, "thunderstorm": 5.0}
DIURNAL_SEA_SHARE = 0.1
#: No shadows are cast with the sun lower than this (they run off the map).
SHADOW_MIN_SUN_DEG = 5.0


#: How strongly a cell kind's clusters gather its cells: the clusters'
#: spread beside the cells' own.
CLUSTER_WEIGHT = 0.8


def octaves(look, km_per_px, larger_than=0.0, smaller_than=math.inf):
    """``([(wavelength km, weight)], unresolved)``: the drawn octaves of a
    kind's field (those of wavelength within the bounds) on a map of
    ``km_per_px``, weighted so the whole field (drawn and not) has unit
    variance, and the standard deviation of the part too fine to draw."""
    waves, wave = [], float(look.largest_km)
    while wave >= look.smallest_km * 0.999:
        if larger_than < wave <= smaller_than:
            waves.append(wave)
        wave /= 2.0
    if not waves:
        return [], 0.0
    weights = np.array([look.gain ** math.log2(look.largest_km / wave) for wave in waves])
    weights /= math.sqrt(float((weights ** 2).sum()))
    drawn = [(wave, weight) for wave, weight in zip(waves, weights)
             if wave >= RESOLVE_PX * km_per_px]
    rest = float(np.sqrt(max(0.0, 1.0 - sum(w * w for _wave, w in drawn))))
    return drawn, rest


def kind_density(points, look, amount, *, wind, radius_km, km_per_px, seed, hours=0.0):
    """How much of each point a kind of cloud covers (0-1), and its field
    there. Thresholded so its expected cover is ``amount`` at any zoom.

    Over ``hours`` the cloud is carried by ``wind`` (the weather systems'
    own, smooth wind) and changes as it goes: each octave moves through the
    noise's third dimension one lattice step per lifetime, a lifetime that
    shortens with size as an eddy's turnover does (``wavelength^(2/3)``).
    """
    salt = (int(seed) * 1_000_003 + look.salt) & 0x7FFFFFFFFFFF
    travel = float(hours) * 3600.0 / (radius_km * 1000.0)
    moved = [points[i] - wind[i] * travel for i in range(3)]
    if look.streak_km:
        speed = np.maximum(np.sqrt(sum(w * w for w in wind)), STREAK_WIND_MS)
        scale = 2.0 * radius_km / look.largest_km
        pull = _gaussian_octave(moved[0] * scale + 7.1, moved[1] * scale - 3.3, moved[2] * scale,
                                salt ^ 0x5A5A)
        reach = look.streak_km / radius_km
        moved = [moved[i] + wind[i] / speed * pull * reach for i in range(3)]

    cell_top = max((wave for wave, _w in octaves(look, 0.0, smaller_than=look.cells_km)[0]), default=0.0) \
        if look.cells_km else 0.0

    def field_of(drawn):
        field = np.zeros(np.shape(points[0]), dtype=np.float32)
        for wave, weight in drawn:
            frequency = 2.0 * radius_km / wave
            index = int(round(math.log2(look.largest_km / wave)))
            life = look.life_hours * (wave / look.largest_km) ** (2.0 / 3.0)
            # Along the radius: a step through the noise, not across the ground.
            grow = 1.0 + float(hours) / life / frequency
            shift = 13.7 * index
            # A cell kind's largest cells are round (cellular noise); the
            # finer octaves only roughen their edges.
            octave = _gaussian_cells if look.cells_km and wave == cell_top else _gaussian_octave
            field += np.float32(weight) * octave(
                moved[0] * frequency * grow + shift, moved[1] * frequency * grow - shift,
                moved[2] * frequency * grow + 2 * shift, salt + index)
        return field

    amount = np.clip(np.asarray(amount, dtype=np.float32), 0.0, 1.0)
    if look.cells_km:
        # Cells (the smaller scales, each set of unit variance) gathered
        # into clusters (the larger scales, CLUSTER_WEIGHT of the cells'
        # spread): one unit-variance field, so the cover stays exact.
        big, _none = octaves(look, km_per_px, larger_than=look.cells_km)
        cells, cells_rest = octaves(look, km_per_px, smaller_than=look.cells_km)
        norm = math.sqrt(1.0 + CLUSTER_WEIGHT ** 2)
        field = (CLUSTER_WEIGHT * field_of(big) + field_of(cells)) / np.float32(norm)
        rest = cells_rest / norm
    else:
        drawn, rest = octaves(look, km_per_px)
        field = field_of(drawn)
    edge = math.sqrt(rest * rest + look.soft * look.soft)
    threshold = normal_quantile(1.0 - np.clip(amount, 1e-6, 1.0 - 1e-6)) * math.sqrt(1.0 + look.soft ** 2)
    density = normal_cdf((field - threshold) / edge)
    return np.where(amount > 1e-6, density, 0.0).astype(np.float32), field - threshold


#: The wind clouds drift with: the season's, smoothed over this many km
#: (the weather systems' scale), so a cloud is carried, not torn, by the
#: differences between neighbouring cells of the climate's grid.
DRIFT_SMOOTH_KM = 1500.0


def drift_wind(cover, radius_km):
    """The season's wind smoothed to the weather systems' scale."""
    from .satellite import blur
    cells = DRIFT_SMOOTH_KM / (math.pi * radius_km / cover["wind_u"].shape[0])
    return (blur(np.asarray(cover["wind_u"], dtype=np.float32), cells),
            blur(np.asarray(cover["wind_v"], dtype=np.float32), cells))


#: Cold air holds little water, so its cloud is thin: opacity falls from
#: full at THIN_COLD_C[1] to THIN_FLOOR at THIN_COLD_C[0] and below.
THIN_COLD_C = (-35.0, 10.0)
THIN_FLOOR = 0.35


def draw_clouds(points, lat, lon, amounts, u, v, *, km_per_px, radius_km, seed, hours, period,
                storms, spin, temperature=None):
    """Cloud at points on the sphere, kind by kind.

    ``amounts`` is each kind's cover there; ``u``, ``v`` the drift wind
    (:func:`drift_wind`),
    ``temperature`` its surface air (cold cloud is thin); ``lat``, ``lon``
    in radians. Returns ``(alpha, brightness, shade,
    height)``: the picture's opacity and brightness, how dark a shadow the
    cloud there casts, and the height it is cast from (km).
    """
    east = (-np.sin(lon), np.cos(lon), np.zeros_like(lon))
    north = (-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat))
    wind = [u * east[i] + v * north[i] for i in range(3)]
    swirl = swirl_density(storms, lat, lon, spin, radius_km) if storms else None
    thick = (1.0 if temperature is None else np.clip(
        (temperature - THIN_COLD_C[0]) / (THIN_COLD_C[1] - THIN_COLD_C[0]), THIN_FLOOR, 1.0))
    alpha = np.zeros(np.shape(lat), dtype=np.float32)
    bright = np.zeros(np.shape(lat), dtype=np.float32)
    shade_clear = np.ones(np.shape(lat), dtype=np.float32)
    shade_height = np.zeros(np.shape(lat), dtype=np.float32)
    shade_sum = np.zeros(np.shape(lat), dtype=np.float32)
    for name in KINDS:
        look = LOOKS[name]
        amount = amounts[name]
        if not (amount > 1e-6).any() and not (swirl is not None and name in ("layer", "thunderstorm")):
            continue

        def phase(shift_hours):
            return kind_density(points, look, amount, wind=wind, radius_km=radius_km,
                                km_per_px=km_per_px, seed=seed, hours=shift_hours)
        if hours:
            # Two phases a loop apart, faded, so the day's loop is seamless.
            weight = hours / period
            d0, f0 = phase(hours)
            d1, f1 = phase(hours - period)
            density = d0 * (1.0 - weight) + d1 * weight
            lump = f0 * (1.0 - weight) + f1 * weight
        else:
            density, lump = phase(0.0)
        if swirl is not None:
            # The storms' own cloud: a cyclone's bands are cumulonimbus, a
            # frontal low's comma a layer deck, both through the kind's cells.
            kind_of = [s for s in storms if (s["kind"] == "cyclone") == (name == "thunderstorm")]
            if name in ("layer", "thunderstorm") and kind_of:
                own = swirl_density(kind_of, lat, lon, spin, radius_km)
                density = np.maximum(density, own * (0.55 + 0.45 * normal_cdf(lump)))
        a = look.opacity * density * thick
        # Lumpy tops: thicker, brighter, where the field stands highest.
        b = look.brightness * (0.9 + 0.1 * np.tanh(lump))
        # This kind over what is below it.
        bright = b * a + bright * (1.0 - a)
        alpha = a + alpha * (1.0 - a)
        cast = a * look.shadow
        shade_clear *= 1.0 - cast
        shade_height += cast * look.height_km
        shade_sum += cast
    bright = np.where(alpha > 1e-6, bright / np.maximum(alpha, 1e-6), 0.0)
    height = np.where(shade_sum > 1e-6, shade_height / np.maximum(shade_sum, 1e-6), 0.0)
    return alpha, bright.astype(np.float32), (1.0 - shade_clear).astype(np.float32), height.astype(np.float32)


def sun_at(world_dir, season, hours):
    """The substellar unit vector at the drift frame's hour of the season's
    date (hour of local solar time on the prime meridian), as the Satellite
    look's night side places it."""
    from .sky_observatory import saved_sky, sun_direction
    cfg, setup = saved_sky(world_dir)
    return np.asarray(sun_direction(cfg, setup, season_day(world_dir, season) or 0.0,
                                    float(hours) % float(cfg.day_length_hours)), dtype=np.float64)


def _sun_lat(world_dir, lat_deg):
    """Latitudes the sun is read at: a disc's climate latitudes (as its
    night is), every other world's own."""
    from .disc_shape import climate_lat_deg
    return np.asarray(climate_lat_deg(np.asarray(lat_deg, dtype=float), _saved_config(world_dir)),
                      dtype=float)


def sun_offsets(sun, lat_deg, lon_deg):
    """Where a cloud 1 km up casts its shadow, as (east, north) km on the
    ground, per point: away from the sun, ``cot(elevation)`` km. Zero where
    the sun is down or lower than SHADOW_MIN_SUN_DEG."""
    lat = np.deg2rad(np.asarray(lat_deg, dtype=np.float64))
    lon = np.deg2rad(np.asarray(lon_deg, dtype=np.float64))
    up = np.cos(lat) * (np.cos(lon) * sun[0] + np.sin(lon) * sun[1]) + np.sin(lat) * sun[2]
    east = -np.sin(lon) * sun[0] + np.cos(lon) * sun[1]
    north = -np.sin(lat) * np.cos(lon) * sun[0] - np.sin(lat) * np.sin(lon) * sun[1] + np.cos(lat) * sun[2]
    lit = up > math.sin(math.radians(SHADOW_MIN_SUN_DEG))
    safe = np.where(lit, up, 1.0)
    return (np.where(lit, -east / safe, 0.0).astype(np.float32),
            np.where(lit, -north / safe, 0.0).astype(np.float32))


def diurnal_amounts(world_dir, season, cover, hours):
    """Each kind's cover on the season's grid at the frame's hour.

    Cumulus and cumulonimbus follow the sun's height ``DIURNAL_LAG_HOURS``
    earlier over land (scaled so the day's mean is the season's cover), and
    a tenth of that swing over the sea; a sky nearly overcast all day swings
    less, as far as its afternoon has room. A world whose sun stands still
    (one face to its star) keeps the season's cover all day.
    """
    out = {name: np.asarray(cover[f"kind_{name}"], dtype=np.float32) for name in KINDS}
    from .sky_observatory import saved_sky, sun_direction
    cfg, setup = saved_sky(world_dir)
    day_hours = float(cfg.day_length_hours)
    day = season_day(world_dir, season) or 0.0
    lat = _sun_lat(world_dir, cover["latitude"])
    h, w = lat.shape
    lon = (-180.0 + (np.arange(w) + 0.5) * 360.0 / w)[None, :] * np.ones((h, 1))
    from .satellite_overlays import sun_elevation
    samples = 24
    heights = np.stack([np.clip(np.sin(np.deg2rad(sun_elevation(
        lat, lon, sun_direction(cfg, setup, day, k * day_hours / samples)))), 0.0, None)
        for k in range(samples)])
    mean = heights.mean(axis=0)
    land = np.asarray(cover["land"], dtype=bool)
    for name, lag in DIURNAL_LAG_HOURS.items():
        at = (float(hours) - lag * day_hours / 24.0) % day_hours
        position = at / day_hours * samples
        k0 = int(math.floor(position)) % samples
        k1 = (k0 + 1) % samples
        t = position - math.floor(position)
        now = heights[k0] * (1.0 - t) + heights[k1] * t
        swing = np.where(mean > 1e-6, now / np.maximum(mean, 1e-6), 1.0)
        peak = np.where(mean > 1e-6, heights.max(axis=0) / np.maximum(mean, 1e-6), 1.0)
        # The swing's share: all of it over land, a little over the sea, and
        # never so much that the afternoon's cover would pass the whole sky
        # (so the day's mean stays the season's).
        cover = np.maximum(out[name].astype(np.float64), 1e-6)
        room = np.clip((1.0 / cover - 1.0) / np.maximum(peak - 1.0, 1e-6), 0.0, 1.0)
        share = np.minimum(np.where(land, 1.0, DIURNAL_SEA_SHARE), room)
        out[name] = np.clip(out[name] * (1.0 + share * (swing - 1.0)), 0.0, 1.0).astype(np.float32)
    return out


def cloud_sheet(world_dir, season, frame=0, width=SHEET_WIDTH):
    """The equirectangular cloud layer as RGBA pixels (H, W, 4), uint8.

    ``frame`` steps the drift: the clouds ride the season's wind for
    ``frame * DRIFT_STEP_HOURS`` hours of the world's day, storms move along
    their tracks, cumulus builds and fades with the sun, and shadows fall
    from the sun of that hour. Frame 0 is the still picture.
    """
    cover = season_cover(world_dir, season)
    if cover is None:
        raise LookupError("This world keeps no saved seasons to read clouds from.")
    from .config import load_saved_config, rotation_sign
    from .manifest import read_json
    cfg, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}))
    height = width // 2
    hours = float(int(frame) % DRIFT_FRAMES) * DRIFT_STEP_HOURS
    radius_km = float(cfg.radius_km)
    period = DRIFT_FRAMES * DRIFT_STEP_HOURS
    storms = season_storms(world_dir, season, hours)
    spin = rotation_sign(cfg)
    km_per_px = math.pi * radius_km / height
    amounts = diurnal_amounts(world_dir, season, cover, hours)
    kind_rows = {name: _upsampler(amounts[name], width, height) for name in KINDS}
    drift_u, drift_v = drift_wind(cover, radius_km)
    wind_u, wind_v = _upsampler(drift_u, width, height), _upsampler(drift_v, width, height)
    warmth = _upsampler(cover["temperature"], width, height)
    # The sheet is drawn a band of rows at a time; only the picture and the
    # shadow's darkness and height are whole sheets (the shadow is read
    # across bands).
    alpha = np.empty((height, width), dtype=np.float32)
    brightness = np.empty((height, width), dtype=np.float32)
    shade = np.empty((height, width), dtype=np.float32)
    lift = np.empty((height, width), dtype=np.float32)
    for top in range(0, height, TEXTURE_BAND_ROWS):
        rows = slice(top, top + TEXTURE_BAND_ROWS)
        points, lat, lon = _sphere(width, height, rows)
        alpha[rows], brightness[rows], shade[rows], lift[rows] = draw_clouds(
            points, lat, lon, {name: kind_rows[name](rows) for name in KINDS},
            wind_u(rows), wind_v(rows), km_per_px=km_per_px, radius_km=radius_km,
            seed=int(cfg.seed or 0), hours=hours, period=period, storms=storms, spin=spin,
            temperature=warmth(rows))
    sun = sun_at(world_dir, season, hours)
    lat_deg = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lon_deg = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    sun_lat = _sun_lat(world_dir, lat_deg)
    out = np.empty((height, width, 4), dtype=np.uint8)
    for top in range(0, height, TEXTURE_BAND_ROWS):
        rows = slice(top, top + TEXTURE_BAND_ROWS)
        east, north = sun_offsets(sun, sun_lat[rows][:, None], lon_deg[None, :])
        # The shadow on the ground here is cast by the cloud up-sun of it.
        across = km_per_px * np.maximum(np.cos(np.deg2rad(lat_deg[rows])), 0.02)[:, None]
        dx = -lift[rows] * east / across
        dy = lift[rows] * north / km_per_px
        cast = _displaced(shade, dx, dy, top)
        out[rows] = cloud_pixels(alpha[rows], brightness[rows], cast)
    return out


def cloud_pixels(alpha, brightness, shadow):
    """RGBA uint8 of cloud (opacity, brightness) over the ``shadow`` (0-1
    how dark) cast on the ground beneath it."""
    white = np.array((250.0, 251.0, 253.0), np.float32)
    dark = np.array((10.0, 14.0, 22.0), np.float32)
    s = np.clip(shadow, 0.0, 1.0)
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
    year_days, _day_hours, per_turn = _calendar_clock(world_dir)

    def dated(name):
        turned = season_day(world_dir, name)
        return None if turned is None else round(turned * per_turn, 2)
    day = dated(season)
    # Every saved season's day, so the look can follow the date the Weather
    # year or the Sky window is moved to (web/shared-helpers.js shareWorldDate).
    days = {name: dated(name) for name in SEASONS}
    return {"available": True, "season": season, "revision": revision(world_dir),
            "day_of_year": day,
            "season_days": {name: value for name, value in days.items() if value is not None},
            "year_days": year_days,
            "cover": round(global_mean_cover(cover["cover"], cover["latitude"]), 3),
            # Each kind's own share of the sky (they overlap at random, so
            # they add up to more than the cover).
            "kinds": {name: round(global_mean_cover(cover[f"kind_{name}"], cover["latitude"]), 3)
                      for name in KINDS},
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
