"""Reality check: a saved world's seasons beside Earth's, band by band.

``world/earth_reference.py`` sets an Earth-like world beside Earth on four
annual figures. This reads the saved seasons: air temperature, sea surface
temperature, sea-level pressure, wind, cloud cover and rainfall, in 2.5°
latitude bands, for each of the four saved seasons and the year, split by
the ground under the air: open **sea**, **coast** (land within
:data:`COAST_KM` of the sea) and **inland**. Earth's side is a small table
reduced from public climatologies by ``tools/build_earth_zonal_tables.py``
(``web/assets/reference/earth-zonal-seasons.json``; sources, licences and
method in docs/design/tp6-reality-check.md).

Every figure is a bias, the world's value less Earth's at the same latitudes
and over the same kind of ground, and never a grade: a fantasy world is free
to be warmer, wetter or windier than Earth. Only a planet close enough to
Earth for the comparison to mean anything is compared
(:func:`comparability`): a globe of about Earth's size and gravity, day,
tilt, year, sunlight and air. Any other is reported as not comparable,
with the settings that make it so.

How the two sides are matched:

* **Seasons.** A world's season is a quarter of its year centred on its
  solstice or equinox (``climate.py``: the saved season straddles its phase,
  and phase 0 is the northern midwinter solstice). Earth's is the same
  quarter of its calendar, the 91.3 days centred on 21 December, 20 March,
  21 June or 22 September, from the monthly means weighted by the days each
  month spends in that window (:func:`month_weights`).
* **Bands and ground.** Each side is averaged, area-weighted, over its own
  cells of one kind of ground in a band. A zone's bias weights each band by
  the world's own area of that ground in it, so a world whose inland lies
  further north than Earth's is not read as colder for that alone; bands
  where Earth has none of that ground (inland at 50° S) are left out and
  said to be.
* **Pressure** is compared as the departure from the planet's own mean of
  the season: a world's saved pressure is a departure already, and a 1-hPa
  offset in the mean is not a climate.
  It is left out over ground above :data:`PRESSURE_MAX_GROUND_M`, where
  sea-level pressure is an extrapolation on both sides.
* **Wind speed** is the speed of the season's mean wind, which is what a
  world saves; Earth's is the speed of its season-mean wind, not its mean
  gust-to-gust speed.
* **Sea surface temperature** is the sea cells' temperature floored at
  seawater's freezing point, as the observed record reads it under ice.

The read is pure: it opens ``world_data.npz`` and the config, writes
nothing, and is the same for the same saved files.
"""

from __future__ import annotations

import json
import math
import os
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

SCHEMA_VERSION = 1

#: The Earth table, served from the app's own assets.
TABLE_ASSET = "assets/reference/earth-zonal-seasons.json"

#: Latitude band width, degrees; bands run south to north from -90.
BAND_DEG = 2.5
N_BANDS = int(round(180.0 / BAND_DEG))

#: Land within this distance of a sea cell's centre is coast, km. Wide
#: enough that a world's half-degree season frames and Earth's
#: quarter-degree mask agree on it (the builder's self-check measures how
#: well), narrow enough that the coast is the sea's side of a continent.
COAST_KM = 250.0

EARTH_RADIUS_KM = 6371.0

SURFACES = ("sea", "coast", "inland")
SEA, COAST, INLAND = 0, 1, 2

SEASONS = ("midwinter", "spring", "midsummer", "autumn")
PERIODS = SEASONS + ("year",)
#: The season named for the other hemisphere's calendar.
OPPOSITE = {"midwinter": "midsummer", "spring": "autumn",
            "midsummer": "midwinter", "autumn": "spring", "year": "year"}

#: A 365-day calendar's months.
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
YEAR_DAYS = 365.0
#: Day of the year (Jan 1 00:00 = 0) of the December solstice, 21 Dec noon:
#: phase 0, the northern midwinter. The other seasons follow a quarter of
#: the year apart.
DECEMBER_SOLSTICE_DAY = 354.5

#: Seawater's freezing point, °C: the observed SST record's floor under ice.
SEAWATER_FREEZING_C = -1.8

#: Sea-level pressure is not compared over ground higher than this, m. A
#: reanalysis reduces pressure to sea level through kilometres of imagined
#: air under the Antarctic and Greenland plateaus and Tibet, a convention
#: and not a climate; a world's own reduction there is another convention.
PRESSURE_MAX_GROUND_M = 1000.0

#: What is compared. ``linear`` variables are kept monthly in the table and
#: weighted into seasons; wind speed is not linear in the months and is
#: kept per season. ``notable`` is the bias worth a headline: about the
#: spread between independent observational records of that quantity.
VARIABLES: Dict[str, Dict[str, Any]] = {
    "temperature": {"units": "°C", "surfaces": SURFACES, "linear": True, "notable": 1.5},
    "sst": {"units": "°C", "surfaces": ("sea",), "linear": True, "notable": 1.0},
    "pressure": {"units": "hPa", "surfaces": SURFACES, "linear": True, "notable": 2.0},
    "wind_speed": {"units": "m/s", "surfaces": SURFACES, "linear": False, "notable": 1.0},
    "zonal_wind": {"units": "m/s", "surfaces": SURFACES, "linear": True, "notable": 1.5},
    "cloud": {"units": "%", "surfaces": SURFACES, "linear": True, "notable": 8.0},
    "precip": {"units": "mm/day", "surfaces": SURFACES, "linear": True, "notable": 0.3,
               "notable_share": 0.25},
}

#: The latitude zones a bias is reported in, |latitude| of a band's centre.
ZONE_BANDS = (("tropics", 0.0, 25.0), ("subtropics", 25.0, 35.0),
              ("midlatitudes", 35.0, 60.0), ("high", 60.0, 90.0))
ZONES = tuple({"id": f"{side}_{name}", "hemisphere": side, "band": name,
               "from_deg": low, "to_deg": high}
              for side in ("north", "south") for name, low, high in ZONE_BANDS)

#: A headline needs at least this share of the planet's surface under its
#: zone and ground, and Earth to have the same ground over at least half of it.
HEADLINE_MIN_SHARE = 0.003
HEADLINE_MIN_MATCHED = 0.5
HEADLINES_PER_PERIOD = 6
HEADLINES_PER_VARIABLE = 2

#: What makes a planet comparable with Earth: a range for each setting, in
#: the setting's own units (Earth's value in the middle). Wider than a
#: rounding error, because the Earth-like profile itself is not Earth to
#: the decimal (6,100 km, a 26-hour day), and narrower than any change that
#: moves the climate's belts: a third more or less sunlight, a day twice
#: as long, a tilt of 35°.
EARTH = {"radius_km": 6371.0, "gravity": 9.81, "day_length_hours": 24.0,
         "axial_tilt_deg": 23.44, "year_earth_days": 365.25,
         "stellar_flux_wm2": 1361.0, "orbital_eccentricity": 0.0167,
         "surface_pressure_bar": 1.0}
COMPARABLE_RANGES = {
    "radius_km": (0.85 * 6371.0, 1.15 * 6371.0),
    "gravity": (0.85 * 9.81, 1.15 * 9.81),
    "day_length_hours": (18.0, 32.0),
    "axial_tilt_deg": (18.5, 28.5),
    "year_earth_days": (0.75 * 365.25, 1.25 * 365.25),
    "stellar_flux_wm2": (0.9 * 1361.0, 1.1 * 1361.0),
    "orbital_eccentricity": (0.0, 0.1),
    "surface_pressure_bar": (0.7, 1.4),
}


# ---------------------------------------------------------------------------
# Shared by the table builder and the read
# ---------------------------------------------------------------------------

def month_weights(period: str) -> np.ndarray:
    """Each month's weight in a period of Earth's calendar, summing to one.

    A season is the quarter-year centred on its solstice or equinox; the
    year weights each month by its days.
    """
    days = np.asarray(MONTH_DAYS, dtype=float)
    if period == "year":
        return days / days.sum()
    index = SEASONS.index(period)
    centre = DECEMBER_SOLSTICE_DAY + index * YEAR_DAYS / 4.0
    half = YEAR_DAYS / 8.0
    starts = np.concatenate([[0.0], np.cumsum(days)[:-1]])
    weights = np.zeros(12)
    for shift in (-YEAR_DAYS, 0.0, YEAR_DAYS):
        low, high = centre - half + shift, centre + half + shift
        weights += np.clip(np.minimum(starts + days, high) - np.maximum(starts, low), 0.0, None)
    return weights / weights.sum()


def row_latitudes(height: int) -> np.ndarray:
    """Cell-centre latitudes of an equirectangular grid, north to south."""
    return 90.0 - (np.arange(height) + 0.5) * 180.0 / height


def band_index(latitude_deg: np.ndarray) -> np.ndarray:
    """The 2.5° band (0 = southernmost) each latitude falls in."""
    return np.clip(np.floor((np.asarray(latitude_deg, float) + 90.0) / BAND_DEG),
                   0, N_BANDS - 1).astype(int)


def band_centres() -> np.ndarray:
    return -90.0 + (np.arange(N_BANDS) + 0.5) * BAND_DEG


def surface_classes(land: np.ndarray, *, coast_km: float = COAST_KM,
                    radius_km: float = EARTH_RADIUS_KM) -> np.ndarray:
    """Sea (0), coast (1) or inland (2) for each cell of a global
    equirectangular grid (rows north to south, columns wrapping).

    Coast is land whose centre lies within ``coast_km`` of a sea cell's
    centre along the sphere; distances are scaled to Earth's radius, so the
    same ground is coast on a world of any size. For each row offset the
    widest column offset still inside ``coast_km`` is solved from the
    spherical law of cosines, and a running sum over the wrapped columns
    asks whether any sea lies inside it.
    """
    land = np.asarray(land, dtype=bool)
    if land.ndim != 2 or not land.size:
        raise ValueError("Surface classes need a two-dimensional land mask")
    height, width = land.shape
    sea = ~land
    lat = np.deg2rad(row_latitudes(height))
    dlon = 2.0 * math.pi / width
    reach = coast_km / radius_km
    rows = int(math.ceil(math.degrees(reach) / (180.0 / height))) + 1
    near = np.zeros_like(land)
    padded = np.concatenate([sea, sea, sea], axis=1).astype(np.int32)
    running = np.concatenate([np.zeros((height, 1), np.int32), np.cumsum(padded, axis=1)], axis=1)
    columns = np.arange(width)
    for offset in range(-rows, rows + 1):
        source = np.arange(height) + offset
        inside = (source >= 0) & (source < height)
        if not inside.any():
            continue
        lat1 = lat[inside]
        lat2 = lat[source[inside]]
        with np.errstate(invalid="ignore", divide="ignore"):
            cos_dlon = ((math.cos(reach) - np.sin(lat1) * np.sin(lat2))
                        / np.maximum(np.cos(lat1) * np.cos(lat2), 1e-12))
        span = np.where(cos_dlon > 1.0, -1,
                        np.where(cos_dlon < -1.0, width // 2,
                                 np.floor(np.arccos(np.clip(cos_dlon, -1.0, 1.0)) / dlon)))
        span = np.minimum(span, width // 2).astype(int)
        target_rows = np.flatnonzero(inside)
        for row, src, half in zip(target_rows, source[inside], span):
            if half < 0:
                continue
            low = columns + width - half
            high = columns + width + half + 1
            near[row] |= (running[src, high] - running[src, low]) > 0
    classes = np.full(land.shape, INLAND, dtype=np.int8)
    classes[land & near] = COAST
    classes[sea] = SEA
    return classes


def band_reduce(values: np.ndarray, classes: np.ndarray,
                valid: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
    """Area-weighted means of ``values`` by band and ground.

    Returns ``(means, shares)``, each ``(N_BANDS, 3)``: the mean of each
    band's cells of each ground (NaN where there are none), and their share
    of the planet's whole surface.
    """
    values = np.asarray(values, dtype=float)
    classes = np.asarray(classes)
    height, width = values.shape
    lat = row_latitudes(height)
    weight = np.broadcast_to(np.cos(np.deg2rad(lat))[:, None], values.shape)
    total = float(weight.sum())
    ok = np.isfinite(values) if valid is None else (np.asarray(valid, bool) & np.isfinite(values))
    bands = np.broadcast_to(band_index(lat)[:, None], values.shape)
    means = np.full((N_BANDS, 3), np.nan)
    shares = np.zeros((N_BANDS, 3))
    for surface in range(3):
        mask = ok & (classes == surface)
        w = np.bincount(bands[mask], weights=weight[mask], minlength=N_BANDS)
        s = np.bincount(bands[mask], weights=(weight * np.where(mask, values, 0.0))[mask],
                        minlength=N_BANDS)
        with np.errstate(invalid="ignore", divide="ignore"):
            means[:, surface] = np.where(w > 0, s / np.maximum(w, 1e-300), np.nan)
        shares[:, surface] = w / total
    return means, shares


def area_mean(values: np.ndarray) -> float:
    """Area-weighted mean of a global grid, finite cells only."""
    values = np.asarray(values, dtype=float)
    weight = np.broadcast_to(np.cos(np.deg2rad(row_latitudes(values.shape[0])))[:, None],
                             values.shape)
    ok = np.isfinite(values)
    return float((values[ok] * weight[ok]).sum() / max(weight[ok].sum(), 1e-300))


def zone_bias(world: np.ndarray, earth: np.ndarray, world_share: np.ndarray,
              low: float, high: float, hemisphere: str) -> Dict[str, Any]:
    """One zone's bias on one ground: bands weighted by the world's area.

    ``world``/``earth`` are per-band means, ``world_share`` the world's
    share of the planet in each band. Returns the world's mean, Earth's at
    the same bands and weights, their difference, the world's share of the
    planet in the zone and the part of it that Earth could be matched on.
    """
    centres = band_centres()
    side = centres > 0 if hemisphere == "north" else centres < 0
    inside = side & (np.abs(centres) >= low) & (np.abs(centres) < high)
    have = inside & np.isfinite(world) & (world_share > 0)
    share = float(world_share[have].sum())
    matched = have & np.isfinite(earth)
    matched_share = float(world_share[matched].sum())
    out = {"share": share, "matched": (matched_share / share) if share > 0 else 0.0,
           "world": None, "earth": None, "bias": None}
    if matched_share > 0:
        w = world_share[matched]
        out["world"] = float((world[matched] * w).sum() / w.sum())
        out["earth"] = float((earth[matched] * w).sum() / w.sum())
        out["bias"] = out["world"] - out["earth"]
    return out


# ---------------------------------------------------------------------------
# The Earth table
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def load_table() -> Dict[str, Any]:
    """The committed Earth table."""
    from .web_assets import WebAssets
    found = WebAssets.default().read(TABLE_ASSET)
    if found is None:
        raise FileNotFoundError(TABLE_ASSET)
    table = json.loads(found[0].decode("utf-8"))
    if int(table.get("schema_version", 0)) != 1:
        raise ValueError("Unknown Earth table schema")
    return table


def earth_profile(table: Mapping[str, Any], variable: str, surface: str,
                  period: str) -> np.ndarray:
    """Earth's per-band means of one variable on one ground in a period."""
    entry = table["variables"].get(variable)
    if entry is None or surface not in entry.get("surfaces", ()):
        return np.full(N_BANDS, np.nan)
    if "monthly" in entry:
        rows = entry["monthly"][surface]
        months = np.array([[np.nan if v is None else float(v) for v in row] for row in rows])
        return months @ month_weights(period)
    rows = entry["seasonal"][surface]
    column = PERIODS.index(period)
    return np.array([np.nan if row[column] is None else float(row[column]) for row in rows])


# ---------------------------------------------------------------------------
# Is the planet Earth's kind?
# ---------------------------------------------------------------------------

def planet_settings(cfg: Any) -> Dict[str, float]:
    """The settings :data:`COMPARABLE_RANGES` reads, from a config."""
    def number(name, default):
        try:
            value = float(getattr(cfg, name, default))
        except (TypeError, ValueError):
            return float("nan")
        return value
    day = number("day_length_hours", 24.0)
    flux = (number("stellar_irradiance_wm2", 1361.0) * number("star_luminosity_solar", 1.0)
            / max(number("orbital_distance_au", 1.0), 1e-9) ** 2)
    return {
        "radius_km": number("radius_km", 6371.0),
        "gravity": number("gravity", 9.81),
        "day_length_hours": day,
        "axial_tilt_deg": number("axial_tilt_deg", 23.44),
        "year_earth_days": number("year_length_days", 365.25) * day / 24.0,
        "stellar_flux_wm2": flux,
        "orbital_eccentricity": number("orbital_eccentricity", 0.0),
        "surface_pressure_bar": number("surface_pressure_bar", 1.0),
    }


def comparability(cfg: Any, world_dir: Optional[str] = None) -> Dict[str, Any]:
    """Whether a world can be set beside Earth, and if not, why.

    A globe (not a disc, a flat sheet, a ring or a region of a hidden
    planet), spinning freely, whose size, gravity, day, tilt, year,
    sunlight, orbit and air each lie within :data:`COMPARABLE_RANGES`.
    """
    reasons: List[Dict[str, Any]] = []
    shape = str(getattr(cfg, "world_shape", "globe") or "globe")
    if shape != "globe":
        reasons.append({"code": "shape", "world": shape})
    if world_dir:
        from .manifest import load_manifest
        manifest = load_manifest(world_dir) or {}
        if manifest.get("region_world"):
            reasons.append({"code": "region"})
    if str(getattr(cfg, "spin_orbit_resonance", "none") or "none") != "none":
        reasons.append({"code": "spin_lock", "world": str(cfg.spin_orbit_resonance)})
    settings = planet_settings(cfg)
    for name, (low, high) in COMPARABLE_RANGES.items():
        value = settings[name]
        if not (np.isfinite(value) and low <= value <= high):
            reasons.append({"code": name, "world": round(value, 4), "earth": EARTH[name],
                            "low": round(low, 4), "high": round(high, 4)})
    return {"comparable": not reasons, "reasons": reasons,
            "settings": {k: round(v, 4) for k, v in settings.items()}}


# ---------------------------------------------------------------------------
# The world's side
# ---------------------------------------------------------------------------

def _frames(data, name):
    return np.asarray(data[name], dtype=float) if name in data.files else None


def world_period_fields(world_dir: str) -> Tuple[Dict[str, Dict[str, np.ndarray]],
                                                 Optional[np.ndarray]]:
    """The world's fields per period on its saved season frames, and the
    frames' land mask. A variable the archive cannot give is left out."""
    from .grid_sampling import box_grid, linear_grid
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    out: Dict[str, Dict[str, np.ndarray]] = {period: {} for period in PERIODS}
    with np.load(path, allow_pickle=False) as data:
        temperature = {s: _frames(data, f"season_{s}_temperature") for s in SEASONS}
        if any(value is None for value in temperature.values()) or "land" not in data.files:
            return out, None
        shape = temperature[SEASONS[0]].shape
        land = box_grid(np.asarray(data["land"], dtype=np.float32), shape) > 0.5
        high = (box_grid(np.maximum(np.asarray(data["elevation"], dtype=np.float32), 0.0), shape)
                > PRESSURE_MAX_GROUND_M) if "elevation" in data.files else np.zeros(shape, bool)
        pressure = {s: _frames(data, f"season_{s}_pressure") for s in SEASONS}
        wind_u = {s: _frames(data, f"season_{s}_wind_u") for s in SEASONS}
        wind_v = {s: _frames(data, f"season_{s}_wind_v") for s in SEASONS}
        raw = {s: _frames(data, f"season_{s}_precip_raw") for s in SEASONS}
        annual = (np.asarray(data["precip_annual"], dtype=float)
                  if "precip_annual" in data.files else None)
    from .decision_maps import season_weights_for, seasonal_precip_rates
    weights = season_weights_for(world_dir)
    weights = (np.full(4, 0.25) if weights is None or len(weights) != 4
               else np.asarray(weights, float) / float(np.sum(weights)))

    def year_of(per_season):
        return sum(w * per_season[s] for w, s in zip(weights, SEASONS))

    for s in SEASONS:
        out[s]["temperature"] = temperature[s]
        out[s]["sst"] = np.where(land, np.nan, np.maximum(temperature[s], SEAWATER_FREEZING_C))
    out["year"]["temperature"] = year_of(temperature)
    out["year"]["sst"] = year_of({s: out[s]["sst"] for s in SEASONS})
    if all(pressure[s] is not None and pressure[s].shape == shape for s in SEASONS):
        departures = {s: np.where(high, np.nan, pressure[s] - area_mean(pressure[s]))
                      for s in SEASONS}
        for s in SEASONS:
            out[s]["pressure"] = departures[s]
        out["year"]["pressure"] = year_of(departures)
    if all(wind_u[s] is not None and wind_v[s] is not None and wind_u[s].shape == shape
           for s in SEASONS):
        for s in SEASONS:
            out[s]["wind_speed"] = np.hypot(wind_u[s], wind_v[s])
            out[s]["zonal_wind"] = wind_u[s]
        mean_u, mean_v = year_of(wind_u), year_of(wind_v)
        out["year"]["wind_speed"] = np.hypot(mean_u, mean_v)
        out["year"]["zonal_wind"] = mean_u
    if annual is not None and all(raw[s] is not None and raw[s].shape == shape for s in SEASONS):
        rates = seasonal_precip_rates(np.stack([raw[s] for s in SEASONS]),
                                      linear_grid(annual, shape), weights)
        for index, s in enumerate(SEASONS):
            out[s]["precip"] = rates[index] / 365.25
        out["year"]["precip"] = year_of({s: out[s]["precip"] for s in SEASONS})
        clouds = _cloud_cover(world_dir, shape)
        if clouds is not None:
            for s in SEASONS:
                out[s]["cloud"] = clouds[s]
            out["year"]["cloud"] = year_of(clouds)
    return out, land


def _cloud_cover(world_dir: str, shape) -> Optional[Dict[str, np.ndarray]]:
    """The Satellite look's diagnosed cloud cover per season, percent
    (world/satellite_clouds.py), or None when it cannot be read."""
    from .satellite_clouds import season_cover
    out = {}
    for s in SEASONS:
        try:
            cover = season_cover(world_dir, s)
        except (KeyError, OSError, ValueError):
            return None
        if cover is None or cover["cover"].shape != tuple(shape):
            return None
        out[s] = np.asarray(cover["cover"], dtype=float) * 100.0
    return out


# ---------------------------------------------------------------------------
# The comparison
# ---------------------------------------------------------------------------

def _rounded(values: Iterable[Optional[float]], digits: int = 2) -> List[Optional[float]]:
    return [None if v is None or not np.isfinite(v) else round(float(v), digits) for v in values]


def compare_fields(fields: Mapping[str, Mapping[str, np.ndarray]], land: np.ndarray,
                   table: Mapping[str, Any]) -> Dict[str, Any]:
    """Every period, variable, ground and zone: the world beside Earth."""
    classes = surface_classes(land)
    results: Dict[str, Any] = {}
    profiles: Dict[str, Any] = {}
    headlines: Dict[str, Any] = {}
    available = sorted({name for period in fields.values() for name in period},
                       key=list(VARIABLES).index)
    for period in PERIODS:
        results[period], profiles[period] = {}, {}
        candidates = []
        for variable in available:
            values = fields[period].get(variable)
            if values is None:
                continue
            spec = VARIABLES[variable]
            means, shares = band_reduce(values, classes)
            results[period][variable], profiles[period][variable] = {}, {}
            for surface in spec["surfaces"]:
                column = SURFACES.index(surface)
                earth = earth_profile(table, variable, surface, period)
                world = means[:, column]
                profiles[period][variable][surface] = {
                    "world": _rounded(world), "earth": _rounded(earth)}
                rows = []
                for zone in ZONES:
                    bias = zone_bias(world, earth, shares[:, column], zone["from_deg"],
                                     zone["to_deg"], zone["hemisphere"])
                    row = {"zone": zone["id"], "share": round(bias["share"], 5),
                           "matched": round(bias["matched"], 3),
                           "world": None if bias["world"] is None else round(bias["world"], 2),
                           "earth": None if bias["earth"] is None else round(bias["earth"], 2),
                           "bias": None if bias["bias"] is None else round(bias["bias"], 2)}
                    if bias["bias"] is not None and variable == "precip" and bias["earth"] > 0:
                        row["relative"] = round(bias["bias"] / bias["earth"], 3)
                    rows.append(row)
                    score = _notable(variable, row)
                    if (score >= 1.0 and bias["share"] >= HEADLINE_MIN_SHARE
                            and bias["matched"] >= HEADLINE_MIN_MATCHED):
                        candidates.append({
                            "variable": variable, "surface": surface, "zone": zone["id"],
                            "hemisphere": zone["hemisphere"], "band": zone["band"],
                            "local_season": (period if zone["hemisphere"] == "north"
                                             else OPPOSITE[period]),
                            "world": row["world"], "earth": row["earth"], "bias": row["bias"],
                            "relative": row.get("relative"), "score": round(score, 2)})
                results[period][variable][surface] = rows
        candidates.sort(key=lambda item: -item["score"])
        # The largest, at most two of any one quantity, so one model's
        # pressure belts do not crowd out its clouds.
        chosen, per_variable = [], {}
        for item in candidates:
            if per_variable.get(item["variable"], 0) < HEADLINES_PER_VARIABLE:
                chosen.append(item)
                per_variable[item["variable"]] = per_variable.get(item["variable"], 0) + 1
            if len(chosen) == HEADLINES_PER_PERIOD:
                break
        headlines[period] = chosen
    weight = np.broadcast_to(np.cos(np.deg2rad(row_latitudes(land.shape[0])))[:, None], land.shape)
    return {"available": available, "results": results, "profiles": profiles,
            "headlines": headlines,
            "ground_share": {surface: round(float(weight[classes == index].sum() / weight.sum()), 4)
                             for index, surface in enumerate(SURFACES)}}


def _notable(variable: str, row: Mapping[str, Any]) -> float:
    """How many times its notable size a bias is (0 when it has none)."""
    if row.get("bias") is None:
        return 0.0
    spec = VARIABLES[variable]
    score = abs(row["bias"]) / spec["notable"]
    if "notable_share" in spec:
        relative = row.get("relative")
        if relative is None:
            return 0.0
        score = min(score, abs(relative) / spec["notable_share"])
    return float(score)


def reality_check(world_dir: str) -> Dict[str, Any]:
    """The seasonal reality check of a saved world, ready to show."""
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    verdict = comparability(cfg, world_dir)
    table = load_table()
    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "comparable": verdict["comparable"],
        "reasons": verdict["reasons"],
        "settings": verdict["settings"],
        "periods": list(PERIODS),
        "surfaces": list(SURFACES),
        "zones": [dict(zone) for zone in ZONES],
        "variables": [{"id": name, "units": spec["units"], "surfaces": list(spec["surfaces"])}
                      for name, spec in VARIABLES.items()],
        "band_deg": BAND_DEG,
        "coast_km": COAST_KM,
        "bands": _rounded(band_centres(), 2),
        "credit": table.get("credit", ""),
        "sources": [{key: source.get(key) for key in ("id", "title", "url", "license", "citation")}
                    for source in table.get("sources", [])],
    }
    if not verdict["comparable"]:
        return out
    fields, land = world_period_fields(world_dir)
    if land is None or not any(fields[period] for period in PERIODS):
        out["comparable"] = False
        out["reasons"] = [{"code": "no_seasons"}]
        return out
    out.update(compare_fields(fields, land, table))
    return out
