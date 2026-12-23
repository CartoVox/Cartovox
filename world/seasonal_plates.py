"""Twelve monthly satellite-look plates and a looping GIF from saved seasons.

Reads ``world_data.npz`` without writing into the world folder. Every plate
is painted from the world's own simulated climate fields in the Satellite look
(world/satellite.py):

* **Snow cover** comes from saved seasonal snow reflection
  (``snow_reflection_<season>_fraction``) on globes, or is derived from saved
  monthly temperatures and precipitation via the periodic snow cycle
  (world/snow_cycle.py and world/snow_reflection.py) on flat, ring and torus
  worlds and older globes.
* **Ground wetness** comes from saved seasonal soil-water storage
  (``soil_water_<season>_storage``) on globes, or is derived from monthly rain,
  snowmelt and evaporative demand through the periodic 150 mm Thornthwaite-
  Mather bucket (world/soil_water.py) on flat, ring, torus and older worlds.
* **Sea ice** (and frozen lakes) grows and melts through the year from the
  saved temperatures using the freezing-degree-day and mixed-layer cycle
  (world/sea_ice_year.py), so ice extent lags winter cold instead of following
  instantaneous air temperature.
* **Vegetation greening** lags the weather (warmth, soil wetness and snow-free
  ground) by about six weeks (1.40 months, ~42.6 Earth days) via a causal
  three-tap memory kernel over the periodic year, modulated by each biome's
  evergreen/deciduous/grassland sensitivity and autumn/dry-season senescence.

Supports planets (in any map projection), flat worlds (rectangular, elliptical
or masked; sea, walled or wrapped edges), ringworlds, torus/doughnut worlds
and disc worlds (one- or two-sided, framed on the disc's plane with its Edge).
Worlds lacking saved seasonal fields are refused plainly; worlds whose sun
does not shift through the year are rendered honestly with a steady-climate
note rather than invented seasons.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import zipfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import planet_palette, satellite
from .biomes import BIOME_INDEX
from .glyph_fallback import draw_text, font_length
from .freshness import digest, file_hash
from .jobs import GenerationCancelled
from .manifest import atomic_write_json, read_json
from .seasonal_temperature import SEASONS, season_temperature_grids
from .ui_text import Text, sidecars
from .windows_safe import rename_path
from .world_ids import export_stem

SCHEMA_VERSION = 1
MONTHS = 12
SUBSTEPS = 24  # Two substeps per month (~15.2 Earth days) for sea ice and greening lag.

#: Offered long-side widths in pixels (height follows the world's aspect).
WIDTHS: Tuple[int, ...] = (720, 1280, 2048, 4096)
DEFAULT_WIDTH = 1280
DEFAULT_FPS = 2
MIN_FPS = 1
MAX_FPS = 12

#: Projections offered in the dialog for planet worlds (any valid world
#: projection is accepted by the server).
PLANET_PROJECTIONS: Tuple[str, ...] = (
    "equal-earth",
    "equirectangular",
    "robinson",
    "mollweide",
    "winkel-tripel",
    "sinusoidal",
    "goode-homolosine",
    "orthographic",
)

#: Causal phenology lag kernel on the 24-substep periodic year (each step = 0.5
#: months). Weights sum to 1.0 with mean lag 0.40*1.0 + 0.40*1.5 + 0.20*2.0 =
#: 1.40 months = 42.6 Earth days (~6.1 weeks).
VEGETATION_LAG_STEPS: Tuple[Tuple[int, float], ...] = (
    (2, 0.40),
    (3, 0.40),
    (4, 0.20),
)
VEGETATION_LAG_MONTHS = sum(step * 0.5 * weight for step, weight in VEGETATION_LAG_STEPS)

#: Thresholds below which a world's climate is reported as steady across months.
STEADY_TEMP_SWING_C = 0.25
STEADY_PRECIP_SWING_RATIO = 0.02

#: Orbital backdrop behind curved projections (and caption bar).
SPACE_BACKDROP_RGB = (10, 15, 24)
CAPTION_BAR_RGB = (18, 24, 34)
CAPTION_TEXT_RGB = (242, 242, 230)

#: Photographic seasonal vegetation targets (sRGB, matched to world/satellite.py).
LUSH_FOREST_RGB = np.array((24.0, 56.0, 26.0), dtype=np.float32)
LUSH_GRASS_RGB = np.array((62.0, 94.0, 44.0), dtype=np.float32)
DORMANT_WOOD_RGB = np.array((102.0, 92.0, 72.0), dtype=np.float32)
DRY_GRASS_RGB = np.array((162.0, 142.0, 100.0), dtype=np.float32)
AUTUMN_WOOD_RGB = np.array((138.0, 88.0, 44.0), dtype=np.float32)
WET_EARTH_RGB = np.array((46.0, 58.0, 42.0), dtype=np.float32)

#: Kept exports per library in ``worlds_root/.seasonal-plates``.
EXPORT_ROOT_NAME = ".seasonal-plates"
KEEP_EXPORTS = 8
EXPORT_ID_RE = re.compile(r"^seasonal_[a-f0-9]{32}$")
DOWNLOAD_FILES = {
    "seasonal_plates.zip": "application/zip",
    "seasonal_year.gif": "image/gif",
    "seasonal_plates.json": "application/json",
}


class SeasonalPlatesError(ValueError):
    """A seasonal plates request that cannot be fulfilled."""


@dataclass
class MonthlyClimate:
    """Twelve monthly fields derived read-only from a saved world."""

    world_shape: str  # planet | flat | ring | torus | disc
    edge: str  # globe | disc | sea | walled | wrap | ring | torus
    grid: Any
    shape: Tuple[int, int]
    elevation: np.ndarray
    land: np.ndarray
    inside: np.ndarray
    biome_id: np.ndarray
    canopy: np.ndarray
    lake: np.ndarray
    salt_pan: np.ndarray
    is_river: np.ndarray
    ice_thickness_m: Optional[np.ndarray]
    ground_surface: Optional[np.ndarray]
    temp_annual: np.ndarray
    temp_coldest: np.ndarray
    temperature_c: np.ndarray  # (12, H, W)
    precip_mm: np.ndarray  # (12, H, W)
    snow_cover: np.ndarray  # (12, H, W) 0..1
    wetness: np.ndarray  # (12, H, W) 0..1
    sea_ice: np.ndarray  # (12, H, W) 0..1
    lake_ice: np.ndarray  # (12, H, W) 0..1
    weather_greenness: np.ndarray  # (12, H, W) 0..1 unlagged growth suitability
    vegetation_greenness: np.ndarray  # (12, H, W) 0..1 ~6-week lagged greening
    months: List[Dict[str, Any]]
    derivations: Dict[str, str]
    steady_climate: bool
    steady_note: Optional[str]
    lag_days: float
    year_length_days: float
    hillshade_exaggeration: float
    palette: str
    disc: Optional[Dict[str, Any]]
    source_inputs: Tuple[str, ...]


@dataclass(frozen=True)
class SeasonalPlatesSpec:
    """Validated export specification for a background job."""

    world_id: str
    world_dir: str
    output_root: str
    export_id: str
    world_shape: str
    width: int
    height: int
    projection: str
    fps: int
    captions: bool
    face: str
    source_cells: int
    fingerprint: str
    inputs: Tuple[str, ...]
    cost: Dict[str, Any]
    steady_climate: bool
    steady_note: Optional[str]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _smoothstep(edge0: float, edge1: float, values: np.ndarray) -> np.ndarray:
    t = np.clip((np.asarray(values, dtype=np.float32) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _even(value: float, minimum: int = 64) -> int:
    rounded = max(int(minimum), int(round(value)))
    return rounded + (rounded % 2)


def _source_fingerprint(world_dir: str, inputs: Sequence[str]) -> str:
    root = Path(world_dir)
    return digest([(name, file_hash(root / name)) for name in inputs])


def _load_config(world_dir: str):
    from .config import load_saved_config
    raw = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(raw)
    return cfg, raw


def _detect_world_shape(world_dir: str, raw_config: Mapping[str, Any]) -> Tuple[str, str, Optional[Dict[str, Any]]]:
    """Return ``(world_shape, edge, disc_record)``."""
    from .disc_worlds import disc_of
    from .flat_library import FLAT_FILE
    from .grid_for import is_flat

    disc = disc_of(world_dir)
    if disc is not None or str(raw_config.get("world_shape") or "") == "disc":
        if disc is None:
            # A standalone disc globe without a region manifest record still keeps its rim.
            radius = float(raw_config.get("radius_km") or 6100.0)
            rim_deg = float(raw_config.get("disc_rim_deg") or 70.0)
            rim_km = 2.0 * radius * math.sin(math.radians(rim_deg) / 2.0)
            disc = {
                "rim_km": rim_km,
                "rim_deg": rim_deg,
                "globe_radius_km": radius,
                "edge": "falls",
                "sun": "hub" if raw_config.get("illumination_mode") == "fixed" else "rim",
                "faces": "two" if int(raw_config.get("disc_faces") or 1) == 2 else "one",
            }
        return "disc", "disc", disc
    if is_flat(raw_config) or os.path.isfile(os.path.join(world_dir, FLAT_FILE)):
        edge = str(raw_config.get("flat_edge") or "sea")
        if edge == "ring":
            return "ring", "ring", None
        if edge == "torus":
            return "torus", "torus", None
        return "flat", edge, None
    return "planet", "globe", None


def _seasonal_blend(stack4: np.ndarray, steps: int) -> np.ndarray:
    """Blend four solved seasons ``(4, H, W)`` across ``steps`` phases in [0, 1).

    Matches ``world/weather_year.py`` ``season_blend``: strictly convex, exact
    at phases 0, 0.25, 0.5, 0.75, never inventing extrema outside the saved
    seasons.
    """
    from .weather_year import season_blend
    stack = np.asarray(stack4, dtype=np.float32)
    out = np.empty((steps,) + stack.shape[1:], dtype=np.float32)
    for index in range(steps):
        low, high, weight = season_blend(4, index / float(steps))
        if weight <= 1e-9:
            out[index] = stack[low]
        else:
            out[index] = (1.0 - weight) * stack[low] + weight * stack[high]
    return out


def _substep_from_monthly(monthly: np.ndarray) -> np.ndarray:
    """Interpolate 12 periodic monthly grids ``(12, H, W)`` onto 24 half-month steps."""
    arr = np.asarray(monthly, dtype=np.float32)
    out = np.empty((SUBSTEPS,) + arr.shape[1:], dtype=np.float32)
    for m in range(MONTHS):
        out[2 * m] = arr[m]
        out[2 * m + 1] = 0.5 * (arr[m] + arr[(m + 1) % MONTHS])
    return out


def _periodic_snow_cover(temp_monthly: np.ndarray, precip_monthly: np.ndarray,
                         land: np.ndarray, cfg, *, snow_band: Tuple[float, float]) -> Tuple[np.ndarray, np.ndarray]:
    """Derive 12 monthly snow cover fractions (0..1) and snowmelt (mm/month).

    Uses ``world/snow_cycle.py`` ``minimum_snow_cycle`` and
    ``world/snow_reflection.py`` ``mean_reflection`` (10–200 mm SWE smoothstep).
    """
    from .snow_cycle import minimum_snow_cycle
    from .snow_reflection import mean_reflection

    cold, warm = snow_band
    temp = np.asarray(temp_monthly, dtype=np.float64)
    precip = np.maximum(np.asarray(precip_monthly, dtype=np.float64), 0.0)
    snow_frac = np.clip((warm - temp) / max(warm - cold, 1e-6), 0.0, 1.0)
    snowfall = precip * snow_frac
    month_days = float(getattr(cfg, "year_length_days", 365.25) or 365.25) / MONTHS
    melt_base = float(getattr(cfg, "snowmelt_base_temperature_c", 0.0))
    melt_factor = float(getattr(cfg, "snowmelt_factor_mm_c_day", 3.0))
    melt_capacity = np.maximum(temp - melt_base, 0.0) * melt_factor * month_days

    cycle = minimum_snow_cycle(snowfall, melt_capacity)
    storage = cycle.initial_storage_mm.copy()
    cover = np.empty_like(snowfall, dtype=np.float32)
    for m in range(MONTHS):
        cover[m] = mean_reflection(storage, snowfall[m] - melt_capacity[m]).astype(np.float32)
        charged = storage + snowfall[m]
        storage = charged - np.minimum(charged, melt_capacity[m])
    cover[:, ~land] = 0.0
    return np.clip(cover, 0.0, 1.0), cycle.melt_mm.astype(np.float32)


def _periodic_soil_wetness(temp_monthly: np.ndarray, precip_monthly: np.ndarray,
                           snow_melt_monthly: np.ndarray, land: np.ndarray,
                           *, snow_band: Tuple[float, float]) -> np.ndarray:
    """Periodic 150 mm Thornthwaite-Mather soil-water bucket (0..1 storage).

    Driven solely by the saved monthly temperatures, rainfall and snowmelt
    (matching ``world/soil_water.py`` ``FIELD_CAPACITY_MM`` and
    ``world/flat_climate.py`` ``PET_MM_PER_C``).
    """
    from .flat_climate import PET_MM_PER_C
    from .soil_water import FIELD_CAPACITY_MM

    cold, warm = snow_band
    temp = np.asarray(temp_monthly, dtype=np.float64)
    precip = np.maximum(np.asarray(precip_monthly, dtype=np.float64), 0.0)
    snow_frac = np.clip((warm - temp) / max(warm - cold, 1e-6), 0.0, 1.0)
    supply = precip * (1.0 - snow_frac) + np.maximum(np.asarray(snow_melt_monthly, dtype=np.float64), 0.0)
    pet = float(PET_MM_PER_C) * np.maximum(temp, 0.0) / MONTHS
    capacity = float(FIELD_CAPACITY_MM)

    storage = np.full(land.shape, 0.5 * capacity, dtype=np.float64)
    out = np.zeros((MONTHS,) + land.shape, dtype=np.float32)
    # Four spin-up years settle the repeating periodic soil-water cycle.
    for year_index in range(4):
        for m in range(MONTHS):
            net = supply[m] - pet[m]
            wet_next = np.minimum(capacity, storage + np.maximum(net, 0.0))
            dry_next = storage * np.exp(-np.maximum(-net, 0.0) / capacity)
            nxt = np.where(net >= 0.0, wet_next, dry_next)
            if year_index == 3:
                out[m] = np.clip(0.5 * (storage + nxt) / capacity, 0.0, 1.0)
            storage = nxt
    out[:, ~land] = 0.0
    return out


def _sea_and_lake_ice(temp_substeps: np.ndarray, land: np.ndarray, lake: np.ndarray,
                      inside: np.ndarray, year_days: float, freezing_c: float,
                      step_days: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
    """Monthly sea-ice and lake-ice concentration (0..1) via ``sea_ice_year.grow``."""
    from .sea_ice_year import cover, grow

    days = (np.full(SUBSTEPS, float(year_days) / SUBSTEPS, dtype=np.float64)
            if step_days is None else np.asarray(step_days, dtype=np.float64))
    temps = np.nan_to_num(np.asarray(temp_substeps, dtype=np.float32), nan=20.0)

    sea_mask = (~land) & inside
    if sea_mask.any():
        sea_thick = grow(temps, days, float(freezing_c), sea_mask)
        sea_conc = cover(sea_thick)[::2]
    else:
        sea_conc = np.zeros((MONTHS,) + land.shape, dtype=np.float32)

    lake_mask = lake & inside
    if lake_mask.any():
        lake_thick = grow(temps, days, 0.0, lake_mask)
        lake_conc = cover(lake_thick)[::2]
    else:
        lake_conc = np.zeros((MONTHS,) + land.shape, dtype=np.float32)
    return sea_conc, lake_conc


def lagged_vegetation_greenness(temp_substeps: np.ndarray, wetness_substeps: np.ndarray,
                                snow_substeps: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Compute instantaneous and ~6-week-lagged vegetation greenness (0..1).

    Returns ``(weather_greenness_12, lagged_greenness_12)``, each ``(12, H, W)``.
    The causal kernel :data:`VEGETATION_LAG_STEPS` averages weather suitability
    from 1.0, 1.5 and 2.0 months earlier (mean lag 1.40 months ≈ 6.1 weeks on an
    Earth year), so vegetation flushes roughly six weeks after rain and warmth
    and stays green into early dry/cool transitions before senescing.
    """
    warmth = _smoothstep(2.0, 16.0, temp_substeps)
    moisture = _smoothstep(0.08, 0.55, wetness_substeps)
    snow_free = np.clip(1.0 - 0.85 * np.asarray(snow_substeps, dtype=np.float32), 0.0, 1.0)
    instant = (warmth * moisture * snow_free).astype(np.float32)
    lagged = np.zeros_like(instant, dtype=np.float32)
    for shift, weight in VEGETATION_LAG_STEPS:
        lagged += float(weight) * np.roll(instant, int(shift), axis=0)
    return instant[::2].copy(), np.clip(lagged[::2], 0.0, 1.0).copy()


def _month_metadata(world_dir: str, world_shape: str, cfg, data) -> Tuple[List[Dict[str, Any]], np.ndarray]:
    """Calendar metadata for the 12 monthly plates and 24-substep day lengths."""
    year_days = max(float(getattr(cfg, "year_length_days", 365.25) or 365.25), 1.0)
    if world_shape in ("flat", "ring", "torus"):
        months = []
        for m in range(MONTHS):
            day = round((m + 0.5) * year_days / MONTHS, 1)
            months.append({
                "month": m + 1,
                "phase": round(m / float(MONTHS), 4),
                "day_of_year": day,
                "northern_season": None,
                "southern_season": None,
                "label": f"Month {m + 1:02d} of {MONTHS}",
            })
        return months, np.full(SUBSTEPS, year_days / SUBSTEPS, dtype=np.float64)

    from .calendar import build_calendar, date_for_day, day_for_solar_longitude, saved_climate_orbit
    from .environment_maps import saved_orbit
    from .orbit import PHASE_ZERO_SOLAR_LONGITUDE_DEG, fixed_orbital_state
    from .weather_year import season_words

    climate_orbit = saved_orbit(data)
    orbital = fixed_orbital_state(cfg, saved_climate_orbit(world_dir, archive_orbit=climate_orbit))
    calendar = build_calendar(cfg, orbital_state=orbital)

    def day_for_phase(phase: float) -> float:
        longitude = (PHASE_ZERO_SOLAR_LONGITUDE_DEG + 360.0 * (phase % 1.0)) % 360.0
        return float(day_for_solar_longitude(
            longitude, year_days, orbital.eccentricity, orbital.precession_deg))

    months = []
    for m in range(MONTHS):
        phase = m / float(MONTHS)
        day = round(day_for_phase(phase), 2)
        date = date_for_day(calendar, day)
        northern = date.get("season")
        southern = {"spring": "autumn", "summer": "winter",
                    "autumn": "spring", "winter": "summer"}.get(northern)
        season_part = f" · {season_words(date.get('at') or 'northern', northern, bool(date.get('by_light')))}" if northern else ""
        months.append({
            "month": m + 1,
            "phase": round(phase, 4),
            "day_of_year": day,
            "northern_season": northern,
            "southern_season": southern,
            "label": f"Month {m + 1:02d} · Day {int(math.floor(day)) + 1}{season_part}",
        })
    starts = np.array([day_for_phase(k / float(SUBSTEPS)) for k in range(SUBSTEPS)], dtype=np.float64)
    step_days = (np.roll(starts, -1) - starts) % year_days
    step_days[step_days <= 0] = year_days / SUBSTEPS
    return months, step_days


def _upsample_compact_land(values: np.ndarray, land_full: np.ndarray) -> np.ndarray:
    """Upsample a compact half-res land-only field without coastal ocean dilution."""
    from .grid_sampling import box_grid, linear_grid
    arr = np.asarray(values, dtype=np.float32)
    shape = land_full.shape
    if arr.shape == shape:
        return arr
    land_small = box_grid(land_full.astype(np.float32), arr.shape) > 0.0
    extended = satellite.extend_into_sea(arr, land_small, passes=3)
    return linear_grid(extended, shape).astype(np.float32)


def load_monthly_fields(world_dir: str) -> MonthlyClimate:
    """Load and derive the 12 monthly climate fields for any supported world."""
    npz_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(npz_path):
        raise FileNotFoundError(Text("This world has no saved terrain to export"))
    cfg, raw_config = _load_config(world_dir)
    world_shape, edge, disc = _detect_world_shape(world_dir, raw_config)
    from .climate import ocean_freezing_onset_c
    from .planar_grid import saved_planar_grid
    from .presentation import load_presentation
    from .sphere import Grid

    palette = planet_palette.normalise(load_presentation(world_dir).get("planet_palette"))
    freezing_c = float(ocean_freezing_onset_c(getattr(cfg, "ocean_salinity_ppt", 35.0)))
    year_days = max(float(getattr(cfg, "year_length_days", 365.25) or 365.25), 1.0)
    derivations: Dict[str, str] = {}

    with np.load(npz_path, allow_pickle=False) as data:
        available = set(data.files)
        for required in ("elevation", "land", "biome_id"):
            if required not in available:
                raise SeasonalPlatesError(Text("This world lacks saved terrain fields for seasonal plates."))
        elevation = np.asarray(data["elevation"], dtype=np.float32)
        if elevation.ndim != 2 or min(elevation.shape) < 2 or not np.isfinite(elevation).all():
            raise SeasonalPlatesError(Text("Saved elevation does not match a valid terrain grid."))
        shape = elevation.shape
        land_raw = np.asarray(data["land"], dtype=bool)
        if land_raw.shape != shape:
            raise SeasonalPlatesError(Text("Saved land mask does not match the terrain grid."))
        inside = (np.asarray(data["flat_inside"], dtype=bool)
                  if "flat_inside" in available and data["flat_inside"].shape == shape
                  else np.ones(shape, dtype=bool))
        land = land_raw & inside
        biome_id = np.asarray(data["biome_id"], dtype=np.int32)
        if biome_id.shape != shape:
            raise SeasonalPlatesError(Text("Saved biome grid does not match the terrain grid."))

        def optional(name: str, default=None, dtype=np.float32):
            if name not in available:
                return default
            arr = np.asarray(data[name])
            if arr.shape != shape:
                return default
            return arr.astype(dtype)

        canopy = optional("canopy")
        canopy = np.zeros(shape, dtype=np.float32) if canopy is None else np.clip(canopy, 0.0, 1.0)
        lake = optional("lake", np.zeros(shape, dtype=bool), dtype=bool) & inside
        salt_pan = optional("salt_pan", np.zeros(shape, dtype=bool), dtype=bool) & inside
        is_river = optional("is_river", np.zeros(shape, dtype=bool), dtype=bool) & land
        ice_thickness_m = optional("ice_thickness_m")
        ground_surface = optional("ground_surface", None, dtype=np.int16)
        temp_annual = optional("temp_annual")
        precip_annual = optional("precip_annual")

        if world_shape in ("flat", "ring", "torus"):
            grid = saved_planar_grid(raw_config, shape[1], shape[0], inside=inside)
            inside = grid.inside
            land = land_raw & inside
        else:
            grid = Grid(shape[1], shape[0], float(getattr(cfg, "radius_km", 6100.0) or 6100.0), drawing=True)

        months, step_days = _month_metadata(world_dir, world_shape, cfg, data)

        has_flat_monthly = (
            "flat_temp_monthly" in available
            and np.asarray(data["flat_temp_monthly"]).shape == (MONTHS,) + shape
        )
        has_four_season_temp = (
            temp_annual is not None
            and all(f"season_{s}_temperature" in available for s in SEASONS)
        )
        if not has_flat_monthly and not has_four_season_temp:
            raise SeasonalPlatesError(Text(
                "This world has no saved seasonal climate fields. Re-simulate it before exporting seasonal plates."
            ))

        if has_flat_monthly:
            temp_monthly = np.asarray(data["flat_temp_monthly"], dtype=np.float32)
            temp_monthly = np.where(np.isfinite(temp_monthly), temp_monthly, 0.0)
            derivations["temperature"] = "Read directly from saved flat_temp_monthly (12 simulated months)."
            if "flat_precip_monthly" in available and np.asarray(data["flat_precip_monthly"]).shape == (MONTHS,) + shape:
                precip_monthly = np.maximum(np.nan_to_num(np.asarray(data["flat_precip_monthly"], dtype=np.float32), nan=0.0), 0.0)
                derivations["precipitation"] = "Read directly from saved flat_precip_monthly (12 simulated months)."
            elif precip_annual is not None:
                precip_monthly = np.broadcast_to(np.maximum(precip_annual, 0.0) / MONTHS, (MONTHS,) + shape).astype(np.float32).copy()
                derivations["precipitation"] = "Spread evenly from saved precip_annual (monthly precipitation absent)."
            else:
                precip_monthly = np.zeros((MONTHS,) + shape, dtype=np.float32)
                derivations["precipitation"] = "Unavailable in archive; treated as zero."

            snow_cover, snow_melt = _periodic_snow_cover(temp_monthly, precip_monthly, land, cfg, snow_band=(-2.0, 2.0))
            derivations["snow_cover"] = (
                "Derived from saved flat_temp_monthly and flat_precip_monthly via the periodic snow cycle "
                "(10–200 mm water-equivalent smoothstep cover)."
            )
            wetness = _periodic_soil_wetness(temp_monthly, precip_monthly, snow_melt, land, snow_band=(-2.0, 2.0))
            derivations["wetness"] = (
                "Derived from saved flat_temp_monthly, flat_precip_monthly and snowmelt via a periodic "
                "150 mm Thornthwaite-Mather soil-water bucket."
            )
            temp_sub = _substep_from_monthly(temp_monthly)
            wet_sub = _substep_from_monthly(wetness)
            snow_sub = _substep_from_monthly(snow_cover)
            sea_ice, lake_ice = _sea_and_lake_ice(temp_sub, land, lake, inside, year_days, freezing_c, step_days)
            derivations["sea_ice"] = (
                "Derived from saved flat_temp_monthly using the freezing-degree-day and mixed-layer sea-ice cycle "
                "(lags winter cold)."
            )
            if temp_annual is None:
                temp_annual = temp_monthly.mean(axis=0).astype(np.float32)
            temp_coldest = optional("temp_coldest")
            if temp_coldest is None:
                temp_coldest = temp_monthly.min(axis=0).astype(np.float32)
        else:
            season_temps = season_temperature_grids(data, SEASONS)
            if len(season_temps) != len(SEASONS):
                raise SeasonalPlatesError(Text(
                    "This world has an incomplete set of saved seasonal temperatures."
                ))
            temp4 = np.stack([season_temps[s].astype(np.float32) for s in SEASONS], axis=0)
            temp_sub = _seasonal_blend(temp4, SUBSTEPS)
            temp_monthly = temp_sub[::2].copy()
            derivations["temperature"] = (
                "Reconstructed on the terrain grid from temp_annual and the four saved seasonal temperature "
                "frames, blended across twelve monthly solar phases."
            )

            # Seasonal precipitation
            precip_keys = [f"season_{s}_precip_raw" for s in SEASONS]
            if precip_annual is not None and all(k in available for k in precip_keys):
                from .grid_sampling import linear_grid
                from .seasonal_rainfall import precip_rates
                raw4 = np.stack([
                    linear_grid(np.maximum(np.asarray(data[k], dtype=np.float64), 0.0), shape)
                    for k in precip_keys
                ], axis=0)
                try:
                    rates4 = precip_rates(raw4, np.maximum(precip_annual, 0.0)).astype(np.float32)
                except ValueError:
                    # Fallback if any positive annual cell had zero raw seasonal pattern.
                    total = raw4.mean(axis=0)
                    rates4 = np.where(
                        total[None] > 1e-9,
                        raw4 / np.maximum(total[None], 1e-9) * np.maximum(precip_annual, 0.0)[None],
                        np.maximum(precip_annual, 0.0)[None],
                    ).astype(np.float32)
                precip_monthly = (_seasonal_blend(rates4, MONTHS) / float(MONTHS)).astype(np.float32)
                derivations["precipitation"] = (
                    "Scaled from the four saved seasonal rainfall frames to match saved precip_annual, "
                    "blended across twelve monthly solar phases."
                )
            elif precip_annual is not None:
                precip_monthly = np.broadcast_to(
                    np.maximum(precip_annual, 0.0) / float(MONTHS), (MONTHS,) + shape
                ).astype(np.float32).copy()
                derivations["precipitation"] = "Spread evenly from saved precip_annual (seasonal rainfall absent)."
            else:
                precip_monthly = np.zeros((MONTHS,) + shape, dtype=np.float32)
                derivations["precipitation"] = "Unavailable in archive; treated as zero."

            # Snow cover: prefer saved seasonal snow_reflection_*_fraction
            from .snow_reflection import ANNUAL_FIELD, reflection_fraction, saved_reflection
            snow_saved = None
            try:
                snow_saved = saved_reflection(data, shape)
            except ValueError:
                snow_saved = None
            snow_melt_fallback = None
            if snow_saved is not None:
                if ANNUAL_FIELD in available:
                    snow_sub = np.broadcast_to(snow_saved[0].astype(np.float32), (SUBSTEPS,) + shape).copy()
                    snow_cover = snow_sub[::2].copy()
                    derivations["snow_cover"] = "Held at the saved annual snow reflection grid (no seasonal snow saved)."
                else:
                    snow_sub = _seasonal_blend(snow_saved.astype(np.float32), SUBSTEPS)
                    snow_cover = snow_sub[::2].copy()
                    derivations["snow_cover"] = (
                        "Blended across twelve months from the four saved seasonal snow reflection grids "
                        "(snow_reflection_<season>_fraction)."
                    )
                snow_cover[:, ~land] = 0.0
                snow_sub[:, ~land] = 0.0
            else:
                snow_cover, snow_melt_fallback = _periodic_snow_cover(
                    temp_monthly, precip_monthly, land, cfg, snow_band=(-4.0, 2.0)
                )
                snow_sub = _substep_from_monthly(snow_cover)
                if "snowpack_mm" in available and not precip_monthly.any():
                    base_snow = reflection_fraction(data["snowpack_mm"]).astype(np.float32) * land
                    snow_cover = np.broadcast_to(base_snow, (MONTHS,) + shape).copy()
                    snow_sub = _substep_from_monthly(snow_cover)
                    derivations["snow_cover"] = "Held at saved year-end snowpack_mm smoothstep (no seasonal snow saved)."
                else:
                    derivations["snow_cover"] = (
                        "Derived from seasonal temperature and rainfall via the periodic snow cycle "
                        "(saved snow reflection fields absent)."
                    )

            # Ground wetness: prefer saved seasonal soil_water_<season>_storage
            from .soil_water import STORAGE_STEPS
            soil_keys = [f"soil_water_{s}_storage" for s in SEASONS]
            if all(k in available for k in soil_keys):
                soil4 = np.stack([
                    np.clip(_upsample_compact_land(np.asarray(data[k], dtype=np.float32) / float(STORAGE_STEPS), land), 0.0, 1.0)
                    for k in soil_keys
                ], axis=0)
                wet_sub = _seasonal_blend(soil4, SUBSTEPS)
                wet_sub[:, ~land] = 0.0
                wetness = wet_sub[::2].copy()
                derivations["wetness"] = (
                    "Blended across twelve months from the four saved seasonal soil-water storage grids "
                    "(soil_water_<season>_storage)."
                )
            else:
                if snow_melt_fallback is None:
                    _, snow_melt_fallback = _periodic_snow_cover(
                        temp_monthly, precip_monthly, land, cfg, snow_band=(-4.0, 2.0)
                    )
                wetness = _periodic_soil_wetness(
                    temp_monthly, precip_monthly, snow_melt_fallback, land, snow_band=(-4.0, 2.0)
                )
                wet_sub = _substep_from_monthly(wetness)
                derivations["wetness"] = (
                    "Derived from seasonal temperature, rainfall and snowmelt via a periodic 150 mm "
                    "Thornthwaite-Mather soil-water bucket (saved soil-water storage absent)."
                )

            sea_ice, lake_ice = _sea_and_lake_ice(temp_sub, land, lake, inside, year_days, freezing_c, step_days)
            derivations["sea_ice"] = (
                "Derived from the saved seasonal temperatures via the freezing-degree-day and mixed-layer "
                "sea-ice cycle (lags winter cold)."
            )
            temp_coldest = optional("temp_coldest")
            if temp_coldest is None:
                temp_coldest = temp_monthly.min(axis=0).astype(np.float32)

    weather_green, veg_green = lagged_vegetation_greenness(temp_sub, wet_sub, snow_sub)
    lag_days = round(VEGETATION_LAG_MONTHS / float(MONTHS) * year_days, 1)
    derivations["vegetation"] = (
        f"Derived from monthly temperature, soil wetness and snow-free ground with a causal "
        f"~6-week ({VEGETATION_LAG_MONTHS:.2f}-month, {lag_days:g}-day) phenological lag."
    )

    # Detect steady / non-seasonal climates honestly without fabricating seasons.
    valid_cells = inside
    temp_swing = float((temp_monthly.max(axis=0) - temp_monthly.min(axis=0))[valid_cells].max()) if valid_cells.any() else 0.0
    precip_mean = float(precip_monthly[:, valid_cells].mean()) if valid_cells.any() else 0.0
    precip_swing = float((precip_monthly.max(axis=0) - precip_monthly.min(axis=0))[valid_cells].max()) if valid_cells.any() else 0.0
    steady_climate = (
        temp_swing < STEADY_TEMP_SWING_C
        and (precip_mean <= 1e-6 or precip_swing <= STEADY_PRECIP_SWING_RATIO * max(precip_mean, 1.0))
    )
    steady_note: Optional[str] = None
    if steady_climate:
        if world_shape == "disc" and disc and disc.get("sun") == "hub":
            steady_note = Text(
                "This disc world's sun stands fixed over the hub, so it has no seasons; "
                "all twelve plates honestly show its steady climate."
            )
        elif world_shape == "ring":
            steady_note = Text(
                "This ringworld's light does not shift across the year, so all twelve plates "
                "honestly show its steady climate."
            )
        elif world_shape == "flat":
            steady_note = Text(
                "This flat world's sun stays fixed through the year, so all twelve plates "
                "honestly show its steady climate."
            )
        else:
            steady_note = Text(
                "This world has negligible seasonal climate swing, so all twelve plates "
                "honestly show its steady climate."
            )

    source_inputs = tuple(
        name for name in ("world_data.npz", "world_config.json", "presentation.json")
        if os.path.isfile(os.path.join(world_dir, name))
    )
    return MonthlyClimate(
        world_shape=world_shape,
        edge=edge,
        grid=grid,
        shape=shape,
        elevation=elevation,
        land=land,
        inside=inside,
        biome_id=biome_id,
        canopy=canopy,
        lake=lake,
        salt_pan=salt_pan,
        is_river=is_river,
        ice_thickness_m=ice_thickness_m,
        ground_surface=ground_surface,
        temp_annual=temp_annual.astype(np.float32),
        temp_coldest=temp_coldest.astype(np.float32),
        temperature_c=temp_monthly.astype(np.float32),
        precip_mm=precip_monthly.astype(np.float32),
        snow_cover=snow_cover.astype(np.float32),
        wetness=wetness.astype(np.float32),
        sea_ice=sea_ice.astype(np.float32),
        lake_ice=lake_ice.astype(np.float32),
        weather_greenness=weather_green.astype(np.float32),
        vegetation_greenness=veg_green.astype(np.float32),
        months=months,
        derivations=derivations,
        steady_climate=steady_climate,
        steady_note=steady_note,
        lag_days=lag_days,
        year_length_days=year_days,
        hillshade_exaggeration=float(getattr(cfg, "hillshade_exaggeration", 5.0) or 5.0),
        palette=palette,
        disc=disc,
        source_inputs=source_inputs,
    )


# ---------------------------------------------------------------------------
# Photographic satellite painter
# ---------------------------------------------------------------------------

def _hillshade_from_grid(grid, elev: np.ndarray, vert_exag: float,
                         azimuth_deg: float, altitude_deg: float) -> np.ndarray:
    """Hillshade using ``grid.gradient`` so spheres, planes, rings and tori all match."""
    de, dn = grid.gradient(np.asarray(elev, dtype=np.float64))
    dzdx = (de / 1000.0) * float(vert_exag)
    dzdy = (-dn / 1000.0) * float(vert_exag)
    az = math.radians(360.0 - float(azimuth_deg) + 90.0)
    alt = math.radians(float(altitude_deg))
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    sh = math.sin(alt) * np.cos(slope) + math.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    return np.clip(sh, 0.0, 1.0).astype(np.float32)


def _biome_phenology_tables(ids: np.ndarray, temp_coldest: np.ndarray, land: np.ndarray):
    """Per-cell seasonal vegetation sensitivity, woody flag and autumn-foliage mask."""
    n = len(satellite.BIOME_TONES)
    sensitivity = np.zeros(n, dtype=np.float32)
    woody = np.zeros(n, dtype=bool)
    autumn_capable = np.zeros(n, dtype=bool)

    for key, value in (
        ("tropical_rain", 0.20),
        ("temperate_rain", 0.24),
        ("mangrove", 0.20),
        ("swamp", 0.30),
        ("taiga", 0.28),
        ("mediterranean", 0.42),
        ("temperate_forest", 0.80),
        ("monsoon_forest", 0.78),
        ("savanna", 0.88),
        ("temperate_grass", 0.88),
        ("cold_steppe", 0.82),
        ("tall_grass_prairie", 0.90),
        ("short_grass_prairie", 0.85),
        ("flooded_grassland", 0.88),
        ("montane_grassland", 0.82),
        ("tundra", 0.84),
        ("alpine", 0.55),
        ("semi_arid", 0.62),
        ("marsh", 0.68),
        ("bog", 0.58),
        ("salt_marsh", 0.55),
    ):
        sensitivity[BIOME_INDEX[key]] = value

    for key in ("tropical_rain", "temperate_rain", "mangrove", "swamp", "taiga",
                "mediterranean", "temperate_forest", "monsoon_forest"):
        woody[BIOME_INDEX[key]] = True

    for key in ("temperate_forest",):
        autumn_capable[BIOME_INDEX[key]] = True

    clipped = np.clip(ids, 0, n - 1)
    cell_sens = sensitivity[clipped] * land
    cell_woody = woody[clipped] & land
    cell_autumn = autumn_capable[clipped] & land
    # Ultra-continental larch taiga sheds needles like deciduous forest.
    larch = (clipped == BIOME_INDEX["taiga"]) & (temp_coldest < -25.0) & land
    cell_sens = np.where(larch, 0.58, cell_sens)
    cell_autumn = cell_autumn | larch
    return cell_sens, cell_woody, cell_autumn


def _ecotone_smooth(rgb: np.ndarray, land: np.ndarray, wraps_x: bool) -> np.ndarray:
    """Soften biome edges within land by one neighbour pass (world/satellite.py)."""
    if wraps_x:
        out = rgb.copy()
        for channel in range(3):
            plane = out[..., channel]
            total, count = satellite._neighbour_mean(plane * land, land)
            out[..., channel] = np.where(
                land,
                (plane + satellite.ECOTONE_WEIGHT / 8.0 * total) / (1.0 + satellite.ECOTONE_WEIGHT / 8.0 * count),
                plane,
            )
        return out
    # Non-wrapping flat sheets pad edges instead of rolling east to west.
    out = rgb.copy()
    weight = land.astype(np.float32)
    padded_w = np.pad(weight, 1, mode="constant", constant_values=0.0)
    count = np.zeros_like(weight)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                count += padded_w[1 + dy:1 + dy + weight.shape[0], 1 + dx:1 + dx + weight.shape[1]]
    for channel in range(3):
        plane = out[..., channel]
        padded_v = np.pad(plane * weight, 1, mode="constant", constant_values=0.0)
        total = np.zeros_like(weight)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx or dy:
                    total += padded_v[1 + dy:1 + dy + weight.shape[0], 1 + dx:1 + dx + weight.shape[1]]
        out[..., channel] = np.where(
            land,
            (plane + satellite.ECOTONE_WEIGHT / 8.0 * total) / (1.0 + satellite.ECOTONE_WEIGHT / 8.0 * count),
            plane,
        )
    return out


class SeasonalPainter:
    """Precomputes invariant relief and terrain terms, then paints any month."""

    def __init__(self, climate: MonthlyClimate, world_dir: str):
        from .custom_biomes import host_ids, world_biomes
        from .natural_colour import pack_ice
        from .render import _sand_tint

        self.climate = climate
        self.land = climate.land
        self.inside = climate.inside
        self.sea = (~climate.land) & climate.inside
        self.lake = climate.lake
        self.salt_pan = climate.salt_pan
        self.is_river = climate.is_river
        self.wraps_x = climate.world_shape in ("planet", "disc", "ring", "torus") or climate.edge == "wrap"

        with world_biomes(world_dir) as table:
            ids = host_ids(climate.biome_id) if table.specs else climate.biome_id
        self.ids = np.clip(np.asarray(ids, dtype=np.int64), 0, len(satellite.BIOME_TONES) - 1)

        # Base unshaded ground albedo (before seasonal greening, wetness and snow).
        base = satellite.BIOME_TONES[self.ids].copy()
        forest = (0.55 * climate.canopy * self.land)[..., None]
        base = base * (1.0 - forest) + satellite.FOREST * forest
        desert_ids = [BIOME_INDEX[k] for k in ("hot_desert", "semi_arid", "cold_desert")]
        desert = np.isin(self.ids, desert_ids) & self.land
        if desert.any():
            elev = climate.elevation
            around = (climate.grid.roll_x(elev, 1) + climate.grid.roll_x(elev, -1)
                      + climate.grid.roll_y(elev, 1) + climate.grid.roll_y(elev, -1)) * 0.25
            rough = np.clip(np.abs(elev - around) / 260.0
                            + np.clip(elev - 600.0, 0.0, None) / 2400.0, 0.0, 1.0)
            mix = (0.75 * rough * desert)[..., None]
            base = base * (1.0 - mix) + satellite.ROCKY_DESERT * mix
        rock = (np.clip((climate.elevation - 1800.0) / 3200.0, 0.0, 1.0)
                * (1.0 - climate.canopy) * self.land * 0.7)[..., None]
        base = base * (1.0 - rock) + satellite.ROCK * rock
        if climate.ground_surface is not None:
            base = _sand_tint(base.astype(np.float64), climate.grid, self.land,
                              climate.ground_surface, 0.72).astype(np.float32)
        built = (self.ids == BIOME_INDEX["built_ground"]) & self.land
        base[built] = satellite.BIOME_TONES[BIOME_INDEX["built_ground"]]
        self.base_albedo = base.astype(np.float32)
        self.ice_cap = (self.ids == BIOME_INDEX["ice_cap"]) & self.land
        self.flooded = np.isin(self.ids, [BIOME_INDEX[k] for k in ("flooded_grassland", "marsh", "bog", "salt_marsh")]) & self.land
        self.ice_sheet = (
            np.clip(climate.ice_thickness_m / 120.0, 0.0, 1.0) * self.land
            if climate.ice_thickness_m is not None else None
        )
        self.sens, self.woody, self.autumn_capable = _biome_phenology_tables(
            self.ids, climate.temp_coldest, self.land
        )
        self.lush_target = np.where(self.woody[..., None], LUSH_FOREST_RGB, LUSH_GRASS_RGB)
        self.dormant_target = np.where(self.woody[..., None], DORMANT_WOOD_RGB, DRY_GRASS_RGB)
        self.wetness_mean = climate.wetness.mean(axis=0).astype(np.float32)

        # Precompute relief lighting once for all 12 months.
        surface = climate.elevation
        if climate.ice_thickness_m is not None and np.any(climate.ice_thickness_m > 0):
            from .ice_sheets import ice_surface
            surface = ice_surface(climate.elevation, self.land, climate.ice_thickness_m)
        key = _hillshade_from_grid(
            climate.grid, surface, climate.hillshade_exaggeration * 0.8,
            satellite.LIGHT_AZIMUTH_DEG, satellite.LIGHT_ALTITUDE_DEG,
        )
        fill = _hillshade_from_grid(
            climate.grid, surface, climate.hillshade_exaggeration * 0.5,
            satellite.LIGHT_AZIMUTH_DEG + 90.0, 60.0,
        )
        flat = 0.8 * math.sin(math.radians(satellite.LIGHT_ALTITUDE_DEG)) + 0.2 * math.sin(math.radians(60.0))
        self.contrast = np.clip(0.8 * key + 0.2 * fill - flat, -0.7, 0.4).astype(np.float32)
        self.land_relief = (1.0 + satellite.LAND_RELIEF * self.contrast).astype(np.float32)
        self.lake_colour = (satellite.LAKE * (0.92 + 0.12 * key[self.lake])[:, None]).astype(np.float32)
        self.salt_colour = (satellite.SALT_PAN * (0.82 + 0.25 * key[self.salt_pan])[:, None]).astype(np.float32)
        self.sea_floor = satellite.blur(np.where(self.land, 0.0, np.minimum(climate.elevation, 0.0)),
                                        satellite.SEA_FLOOR_SMOOTHING)
        self.river_rgb = np.array(planet_palette.water_ink(satellite.RIVER[:3], climate.palette), dtype=np.float32)
        self.haze_rgb = np.asarray(planet_palette.tint(satellite.HAZE_COLOUR, climate.palette, "sky"), dtype=np.float32)
        self._pack_ice = pack_ice

    def paint_native(self, month_index: int) -> np.ndarray:
        """Render month ``month_index`` (0..11) on the native grid as uint8 RGB."""
        c = self.climate
        m = int(month_index) % MONTHS
        prev = (m - 1) % MONTHS

        green = c.vegetation_greenness[m]
        delta_green = green - c.vegetation_greenness[prev]
        temp = c.temperature_c[m]
        wet = c.wetness[m]
        snow = c.snow_cover[m]
        sea_ice = c.sea_ice[m]
        lake_ice = c.lake_ice[m]

        # 1. Lagged vegetation phenology (dormant <-> lush, plus brief autumn turn)
        rgb = self.base_albedo.copy()
        dormant_share = (np.clip((0.52 - green) / 0.52, 0.0, 1.0) * self.sens * 0.72)[..., None]
        rgb = rgb * (1.0 - dormant_share) + self.dormant_target * dormant_share
        flush_share = (np.clip((green - 0.35) / 0.65, 0.0, 1.0) * self.sens * 0.42)[..., None]
        rgb = rgb * (1.0 - flush_share) + self.lush_target * flush_share

        autumn = (
            self.autumn_capable
            & (delta_green < -0.04)
            & (green > 0.12)
            & (green < 0.78)
            & (temp < 15.0)
        )
        if autumn.any():
            autumn_strength = np.clip(-delta_green / 0.25, 0.0, 1.0) * np.sin(math.pi * np.clip(green, 0.0, 1.0))
            mix = (0.38 * autumn_strength * autumn)[..., None]
            rgb = rgb * (1.0 - mix) + AUTUMN_WOOD_RGB * mix

        # 2. Ground wetness (wet soil/wetlands darken and enrich; parched ground pales)
        exposed = (1.0 - 0.45 * c.canopy) * (self.land & ~self.ice_cap)
        wet_excess = np.clip((wet - 0.45) / 0.55, 0.0, 1.0) * exposed
        dry_excess = np.clip((0.35 - wet) / 0.35, 0.0, 1.0) * exposed
        rgb *= (1.0 - 0.18 * wet_excess + 0.07 * dry_excess)[..., None]
        if self.flooded.any():
            flood_mix = (0.28 * np.clip(wet, 0.0, 1.0) * self.flooded)[..., None]
            rgb = rgb * (1.0 - flood_mix) + WET_EARTH_RGB * flood_mix

        rgb = _ecotone_smooth(rgb, self.land, self.wraps_x)

        # 3. Ocean water (depth + seasonal warmth)
        warmth = np.clip((temp - 12.0) / 14.0, 0.0, 1.0)
        water = satellite.sea_colour(self.sea_floor, warmth).astype(np.float32)
        rgb[self.sea] = water[self.sea]

        # 4. Relief lighting on bare ground and open sea (ice keeps softer relief)
        sea_relief = 1.0 + satellite.SEA_RELIEF * (1.0 - sea_ice * 0.6) * self.contrast
        relief = np.where(self.land, self.land_relief, sea_relief)
        rgb *= relief[..., None]

        # Lakes, salt pans, rivers
        if self.lake.any():
            rgb[self.lake] = self.lake_colour
        if self.salt_pan.any():
            pan_wet = np.clip(wet[self.salt_pan], 0.0, 1.0)[:, None]
            rgb[self.salt_pan] = self.salt_colour * (1.0 - 0.20 * pan_wet) + satellite.LAKE * (0.14 * pan_wet)
        if self.is_river.any():
            river_alpha = 0.72
            rgb[self.is_river] = rgb[self.is_river] * (1.0 - river_alpha) + self.river_rgb * river_alpha

        # 5. Apply alien planet palette to vegetation/soil/rock/ocean BEFORE white snow & ice
        if c.palette != planet_palette.EARTH:
            planet_palette.paint_ground(rgb, c.palette, c.elevation, self.land,
                                        biome_id=c.biome_id, water=self.lake)

        # 6. Snow cover, permanent ice sheets, and sea/lake ice (white under relief)
        snow_frac = np.where(self.ice_cap, np.maximum(snow, 0.78), snow) * self.land * (~self.lake)
        snow_lit = satellite.SNOW * (1.0 + 0.32 * self.contrast)[..., None]
        rgb = rgb * (1.0 - snow_frac[..., None]) + snow_lit * snow_frac[..., None]
        if self.ice_sheet is not None:
            sheet = (self.ice_sheet * (~self.lake))[..., None]
            sheet_lit = satellite.ICE_SHEET * (1.0 + 0.35 * self.contrast)[..., None]
            rgb = rgb * (1.0 - sheet) + sheet_lit * sheet

        if self.sea.any() and sea_ice.any():
            pack = self._pack_ice(sea_ice * self.sea).astype(np.float32)
            ice_lit = satellite.SEA_ICE * (1.0 + 0.14 * self.contrast)[..., None]
            sea_mix = (pack * self.sea)[..., None]
            rgb = rgb * (1.0 - sea_mix) + ice_lit * sea_mix
        if self.lake.any() and lake_ice.any():
            l_mix = (lake_ice * self.lake)[..., None]
            rgb = rgb * (1.0 - l_mix) + satellite.SEA_ICE * l_mix

        # 7. Orbital atmospheric haze
        rgb = rgb * (1.0 - satellite.HAZE) + self.haze_rgb * satellite.HAZE

        # Outside flat outline is void.
        if not self.inside.all():
            from .flat_world import VOID_RGB
            rgb[~self.inside] = VOID_RGB

        return np.clip(rgb, 0.0, 255.0).astype(np.uint8)


# ---------------------------------------------------------------------------
# Framing, projection, captions and planning
# ---------------------------------------------------------------------------

def _normalise_width(value: Any) -> int:
    if value in (None, ""):
        return DEFAULT_WIDTH
    try:
        width = int(value)
    except (TypeError, ValueError) as exc:
        raise SeasonalPlatesError(Text("Choose 720, 1280, 2048 or 4096 pixels wide.")) from exc
    if isinstance(value, bool) or width not in WIDTHS:
        raise SeasonalPlatesError(Text("Choose 720, 1280, 2048 or 4096 pixels wide."))
    return width


def _normalise_fps(value: Any) -> int:
    if value in (None, ""):
        return DEFAULT_FPS
    try:
        fps = int(value)
    except (TypeError, ValueError) as exc:
        raise SeasonalPlatesError(Text("Frames per second must be a whole number from 1 to 12.")) from exc
    if isinstance(value, bool) or not MIN_FPS <= fps <= MAX_FPS:
        raise SeasonalPlatesError(Text("Frames per second must be a whole number from 1 to 12."))
    return fps


def _normalise_captions(value: Any) -> bool:
    if value is None or value == "":
        return True
    if isinstance(value, bool):
        return value
    if str(value).strip().lower() in ("1", "true", "yes", "on"):
        return True
    if str(value).strip().lower() in ("0", "false", "no", "off"):
        return False
    raise SeasonalPlatesError(Text("Choose whether to include month captions."))


def _normalise_projection(world_dir: str, world_shape: str, value: Any) -> str:
    if world_shape == "disc":
        return "disc"
    if world_shape in ("flat", "ring", "torus"):
        return f"{world_shape}_sheet"
    from .presentation import DEFAULT_PROJECTION, PROJECTION_IDS, load_presentation, projection_base
    if value in (None, "", "world"):
        saved = projection_base(load_presentation(world_dir).get("projection") or DEFAULT_PROJECTION)
        return saved if saved in PLANET_PROJECTIONS else DEFAULT_PROJECTION
    key = str(value).strip()
    if key not in PROJECTION_IDS:
        raise SeasonalPlatesError(Text("Choose a supported map projection."))
    return key


def _normalise_face(world_shape: str, disc: Optional[Mapping[str, Any]], value: Any) -> str:
    if world_shape != "disc":
        return "front"
    from .disc_worlds import two_sided
    face = str(value or "front").strip().lower()
    if face not in ("front", "back"):
        raise SeasonalPlatesError(Text("Choose the front or back face of the disc."))
    if face == "back" and not two_sided(disc):
        raise SeasonalPlatesError(Text("This disc has only one face."))
    return face


def _caption_bar_height(width: int) -> int:
    return 44 if int(width) >= 960 else 34


def plate_dimensions(world_shape: str, native_shape: Tuple[int, int], width: int,
                     projection: str, *, captions: bool = False) -> Tuple[int, int]:
    """Output ``(width, height)`` in pixels (even sides, preserving aspect)."""
    src_h, src_w = int(native_shape[0]), int(native_shape[1])
    if world_shape == "disc":
        side = _even(width, 128)
        out_w, out_h = side, side
    elif world_shape in ("flat", "ring", "torus"):
        long_src = max(src_w, src_h, 1)
        scale = float(width) / float(long_src)
        out_w = _even(src_w * scale, 64)
        out_h = _even(src_h * scale, 64)
    elif projection == "equirectangular":
        out_w, out_h = _even(width, 128), _even(width / 2.0, 64)
    else:
        from .presentation import project_image
        probe = project_image(Image.new("RGB", (64, 32), SPACE_BACKDROP_RGB), projection, width=128)
        ratio = probe.height / max(float(probe.width), 1.0)
        out_w, out_h = _even(width, 128), _even(width * ratio, 64)
    if captions:
        out_h += _caption_bar_height(out_w)
    return out_w, out_h


def _frame_disc_rgb(native_rgb: np.ndarray, disc: Mapping[str, Any], face: str, size: int) -> Image.Image:
    """Sample a native globe RGB image onto the disc's LAEA plane with its Edge."""
    from . import disc_shape
    from .disc_worlds import FRAME_PAST_RIM, edge_paint
    from .frame_weather import bilinear
    from .region_worlds import inverse_laea

    rim = float(disc["rim_km"])
    half = rim * FRAME_PAST_RIM
    radius = float(disc["globe_radius_km"])
    t = ((np.arange(size) + 0.5) / size - 0.5) * 2.0 * half
    gx, gy = np.meshgrid(t, -t)
    lat0, lon0 = disc_shape.FACE_CENTRES[face]
    lat, lon = inverse_laea(lat0, lon0, gx, gy, radius)
    out = np.empty((size, size, 3), dtype=np.float64)
    for channel in range(3):
        out[..., channel] = bilinear(native_rgb[..., channel], lat, lon)
    out = edge_paint(out, gx, gy, disc, 2.0 * half / size)
    return Image.fromarray(np.clip(out, 0.0, 255.0).astype(np.uint8), "RGB")


def _caption_plate(image: Image.Image, text: str) -> Image.Image:
    """Attach a crisp dark month bar above the plate without clipping."""
    width, height = image.size
    bar = _caption_bar_height(width)
    font_size = 18 if width >= 960 else 14
    canvas = Image.new("RGB", (width, height + bar), CAPTION_BAR_RGB)
    canvas.paste(image.convert("RGB"), (0, bar))
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", font_size)
    except OSError:
        font = ImageFont.load_default(size=font_size)
    draw = ImageDraw.Draw(canvas)
    label = text
    while len(label) > 6 and font_length(label, font) > width - 24:
        label = label[:-2].rstrip(" ·") + "…"
    y = max(4, (bar - font_size) // 2 - 1)
    draw_text(draw, (12, y), label, font, CAPTION_TEXT_RGB)
    return canvas


def render_month_image(painter: SeasonalPainter, month_index: int, *,
                       world_dir: str, width: int, height: int,
                       projection: str, captions: bool, face: str = "front") -> Image.Image:
    """Render one monthly plate as an RGB PIL Image at ``(width, height)``."""
    climate = painter.climate
    map_height = height - (_caption_bar_height(width) if captions else 0)
    native_rgb = painter.paint_native(month_index)
    if climate.world_shape == "disc" and climate.disc is not None:
        plate = _frame_disc_rgb(native_rgb, climate.disc, face, width)
    elif climate.world_shape in ("flat", "ring", "torus"):
        plate = Image.fromarray(native_rgb, "RGB").resize((width, map_height), Image.Resampling.LANCZOS)
        if climate.edge == "walled":
            from .flat_world import WALL_RGB
            draw = ImageDraw.Draw(plate)
            thick = max(2, int(round(max(width, map_height) / 400.0)))
            draw.rectangle([0, 0, plate.width - 1, plate.height - 1], outline=WALL_RGB, width=thick)
    else:
        from .presentation import project_image, with_world_meridian
        source = Image.fromarray(native_rgb, "RGB")
        if projection == "equirectangular":
            drawn = with_world_meridian(world_dir, projection)
            warped = project_image(source, drawn, background=SPACE_BACKDROP_RGB)
            plate = warped.resize((width, map_height), Image.Resampling.LANCZOS)
        else:
            drawn = with_world_meridian(world_dir, projection)
            warped = project_image(source, drawn, width=width, background=SPACE_BACKDROP_RGB)
            plate = warped.resize((width, map_height), Image.Resampling.LANCZOS) if warped.size != (width, map_height) else warped
    if captions:
        plate = _caption_plate(plate, climate.months[month_index]["label"])
    return plate


def plan(world_dir: str, options: Optional[Mapping[str, Any]] = None, *,
         room: Optional[Tuple[int, int]] = None, preview_month: Optional[int] = None) -> Dict[str, Any]:
    """Validate options, inspect saved seasonal evidence and quote machine cost."""
    from .job_costs import seasonal_plates_cost
    from .presentation import PROJECTIONS as PRESENTATION_PROJECTIONS

    options = dict(options or {})
    climate = load_monthly_fields(world_dir)
    width = _normalise_width(options.get("width"))
    fps = _normalise_fps(options.get("fps"))
    captions = _normalise_captions(options.get("captions"))
    projection = _normalise_projection(world_dir, climate.world_shape, options.get("projection"))
    face = _normalise_face(climate.world_shape, climate.disc, options.get("face"))

    out_w, out_h = plate_dimensions(climate.world_shape, climate.shape, width, projection, captions=captions)
    candidate_dims = [
        plate_dimensions(climate.world_shape, climate.shape, w, projection, captions=captions)
        for w in WIDTHS
    ]
    source_cells = climate.shape[0] * climate.shape[1]
    cost = seasonal_plates_cost(out_w, out_h, source_cells, months=MONTHS,
                                widths=candidate_dims, room=room)
    two_sided_disc = bool(climate.world_shape == "disc" and climate.disc and climate.disc.get("faces") == "two")
    snow_desc = climate.derivations.get("snow_cover", "")
    wet_desc = climate.derivations.get("wetness", "")
    source_modes = {
        "snow": "saved" if "snow_reflection" in snow_desc else ("annual" if "Held at" in snow_desc else "derived"),
        "wetness": "saved" if "soil_water" in wet_desc else "derived",
        "sea_ice": "derived",
        "vegetation": "lagged",
    }
    preview = []
    if preview_month is not None and cost["fits"] is not False:
        import base64
        import io
        if not 1 <= preview_month <= MONTHS:
            raise SeasonalPlatesError(Text("Choose a month from 1 to 12."))
        painter = SeasonalPainter(climate, world_dir)
        w, h = plate_dimensions(climate.world_shape, climate.shape, 320, projection)
        # One painter, one projection and the same ground on both sides.
        for m in (preview_month - 1, (preview_month + 5) % MONTHS):
            frame = render_month_image(painter, m, world_dir=world_dir, width=w, height=h,
                                       projection=projection, face=face, captions=False)
            out = io.BytesIO()
            frame.save(out, format="PNG")
            preview.append({"month": m + 1, "png": base64.b64encode(out.getvalue()).decode("ascii")})
    return sidecars({
        **({"preview": preview} if preview else {}),
        "schema_version": SCHEMA_VERSION,
        "world_shape": climate.world_shape,
        "edge": climate.edge,
        "native_width": climate.shape[1],
        "native_height": climate.shape[0],
        "width": out_w,
        "height": out_h,
        "requested_width": width,
        "widths": list(WIDTHS),
        "projection": projection,
        "projections": (
            [{"id": key, "label": PRESENTATION_PROJECTIONS[key]["short"]}
             for key in PLANET_PROJECTIONS if key in PRESENTATION_PROJECTIONS]
            if climate.world_shape == "planet" else []
        ),
        "fps": fps,
        "captions": captions,
        "face": face,
        "two_sided_disc": two_sided_disc,
        "months": MONTHS,
        "lag_months": round(VEGETATION_LAG_MONTHS, 2),
        "lag_days": climate.lag_days,
        "steady_climate": climate.steady_climate,
        "steady_note": climate.steady_note,
        "source_modes": source_modes,
        "derivations": dict(climate.derivations),
        "cost": cost,
        "fits": cost["fits"] is not False,
        "_source_inputs": climate.source_inputs,
    })


def prepare(world_id: str, world_dir: str, output_root: str, export_id: str,
            options: Optional[Mapping[str, Any]] = None, *,
            room: Optional[Tuple[int, int]] = None) -> SeasonalPlatesSpec:
    """Build a verified specification before launching the background job."""
    planned = plan(world_dir, options, room=room)
    inputs = tuple(planned["_source_inputs"])
    return SeasonalPlatesSpec(
        world_id=str(world_id),
        world_dir=str(world_dir),
        output_root=str(output_root),
        export_id=str(export_id),
        world_shape=planned["world_shape"],
        width=planned["width"],
        height=planned["height"],
        projection=planned["projection"],
        fps=planned["fps"],
        captions=planned["captions"],
        face=planned["face"],
        source_cells=planned["native_width"] * planned["native_height"],
        fingerprint=_source_fingerprint(world_dir, inputs),
        inputs=inputs,
        cost=planned["cost"],
        steady_climate=planned["steady_climate"],
        steady_note=planned["steady_note"],
    )


def _prune_old_exports(root: Path, keep: int = KEEP_EXPORTS) -> None:
    if not root.is_dir():
        return
    entries = [p for p in root.iterdir() if p.is_dir() and EXPORT_ID_RE.fullmatch(p.name)]
    entries.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in entries[keep:]:
        shutil.rmtree(stale, ignore_errors=True)


def export_seasonal_plates(spec: SeasonalPlatesSpec, *,
                           progress: Optional[Callable[[float, Any], None]] = None,
                           stop: Optional[Callable[[], bool]] = None,
                           protect: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Render all 12 monthly plates, a looping GIF and a ZIP bundle atomically.

    Never writes inside ``spec.world_dir``; outputs are staged and published in
    ``spec.output_root / spec.export_id``.
    """
    from PIL import GifImagePlugin

    progress = progress or (lambda _fraction, _label: None)
    stop = stop or (lambda: False)

    def check():
        if stop():
            raise GenerationCancelled("Seasonal plates export stopped; previous exports are kept.")

    if _source_fingerprint(spec.world_dir, spec.inputs) != spec.fingerprint:
        raise SeasonalPlatesError(Text("The saved world changed while preparing the export. Retry from this view."))

    progress(0.05, Text("Reading saved seasonal fields…"))
    check()
    climate = load_monthly_fields(spec.world_dir)
    painter = SeasonalPainter(climate, spec.world_dir)

    root = Path(spec.output_root)
    root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".seasonal-", dir=root))
    target = root / spec.export_id
    zip_path = temporary / "seasonal_plates.zip"
    gif_path = temporary / "seasonal_year.gif"
    info_path = temporary / "seasonal_plates.json"

    delay_ms = round(100 / spec.fps) * 10
    month_records: List[Dict[str, Any]] = []
    land_mask = climate.land
    sea_mask = (~climate.land) & climate.inside
    has_land = bool(land_mask.any())
    has_sea = bool(sea_mask.any())

    try:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            with open(gif_path, "wb") as gif_handle:
                for m in range(MONTHS):
                    check()
                    progress(0.10 + 0.72 * (m / float(MONTHS)),
                             Text("Drawing month {month} of 12", month=m + 1))
                    plate = render_month_image(
                        painter, m,
                        world_dir=spec.world_dir,
                        width=spec.width,
                        height=spec.height,
                        projection=spec.projection,
                        captions=spec.captions,
                        face=spec.face,
                    )
                    png_name = f"month_{m + 1:02d}.png"
                    png_bytes = BytesIO()
                    plate.save(png_bytes, format="PNG", compress_level=4)
                    bundle.writestr(png_name, png_bytes.getvalue(), compress_type=zipfile.ZIP_STORED)

                    # Stream each quantized frame straight into the looping GIF.
                    quantized = plate.convert("RGB").quantize(colors=256)
                    if m == 0:
                        header, _used = GifImagePlugin.getheader(quantized, info={"loop": 0})
                        gif_handle.write(b"".join(header))
                    for chunk in GifImagePlugin.getdata(quantized, duration=delay_ms, disposal=1,
                                                        include_color_table=True):
                        gif_handle.write(chunk)
                    quantized.close()
                    plate.close()

                    snow_share = float((climate.snow_cover[m][land_mask] > 0.25).mean()) if has_land else 0.0
                    ice_share = float((climate.sea_ice[m][sea_mask] > 0.15).mean()) if has_sea else 0.0
                    mean_wet = float(climate.wetness[m][land_mask].mean()) if has_land else 0.0
                    mean_green = float(climate.vegetation_greenness[m][land_mask].mean()) if has_land else 0.0
                    month_records.append({
                        **climate.months[m],
                        "file": png_name,
                        "snow_land_share": round(snow_share, 4),
                        "sea_ice_share": round(ice_share, 4),
                        "mean_wetness": round(mean_wet, 4),
                        "mean_greenness": round(mean_green, 4),
                    })
                gif_handle.write(b";")

            progress(0.88, Text("Verifying the seasonal plates and GIF…"))
            check()
            with Image.open(gif_path) as saved_gif:
                if saved_gif.n_frames != MONTHS:
                    raise SeasonalPlatesError(Text("The seasonal GIF could not be verified. Retry the export."))
                for index in range(saved_gif.n_frames):
                    check()
                    saved_gif.seek(index)
                    saved_gif.load()

            two_sided = bool(climate.world_shape == "disc" and climate.disc and climate.disc.get("faces") == "two")
            manifest = {
                "schema_version": SCHEMA_VERSION,
                "kind": "seasonal_plates",
                "world_id": spec.world_id,
                "world_shape": climate.world_shape,
                "edge": climate.edge,
                "face": spec.face if climate.world_shape == "disc" else None,
                "two_sided_disc": two_sided,
                "projection": spec.projection,
                "width": spec.width,
                "height": spec.height,
                "captions": spec.captions,
                "fps": spec.fps,
                "months_count": MONTHS,
                "vegetation_lag_months": round(VEGETATION_LAG_MONTHS, 2),
                "vegetation_lag_days": climate.lag_days,
                "steady_climate": climate.steady_climate,
                "steady_note": climate.steady_note,
                "derivations": dict(climate.derivations),
                "source_fingerprint": spec.fingerprint,
                "gif_file": "seasonal_year.gif",
                "months": month_records,
            }
            manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
            bundle.write(gif_path, arcname="seasonal_year.gif", compress_type=zipfile.ZIP_STORED)
            bundle.writestr("seasonal_plates.json", manifest_text, compress_type=zipfile.ZIP_DEFLATED)

        atomic_write_json(str(info_path), manifest)
        check()
        if _source_fingerprint(spec.world_dir, spec.inputs) != spec.fingerprint:
            raise SeasonalPlatesError(Text(
                "The saved world changed during export. Start a fresh export; nothing was published."
            ))
        if protect:
            protect("Publishing the seasonal plates")
        rename_path(temporary, target)
        _prune_old_exports(root)

        from urllib.parse import quote
        stem = export_stem(spec.world_dir)
        face_suffix = f"_{spec.face}" if two_sided else ""
        base = f"/api/worlds/{quote(spec.world_id, safe='')}/seasonal-plates/download?id={spec.export_id}"
        return {
            "seasonal_plates": {
                "export_id": spec.export_id,
                "zip_url": f"{base}&file=seasonal_plates.zip",
                "zip_name": f"{stem}{face_suffix}_seasonal_plates.zip",
                "gif_url": f"{base}&file=seasonal_year.gif",
                "gif_name": f"{stem}{face_suffix}_seasonal_plates.gif",
                "info_url": f"{base}&file=seasonal_plates.json",
                "months": MONTHS,
                "width": spec.width,
                "height": spec.height,
            }
        }
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def run_job(handle, spec: SeasonalPlatesSpec) -> None:
    """Background job entrypoint for Studio's job registry."""
    try:
        outputs = export_seasonal_plates(
            spec,
            progress=handle.progress,
            stop=handle.stop_requested,
            protect=handle.protect,
        )
        handle.complete(Text("Seasonal plates ready to download"), outputs=outputs)
    except GenerationCancelled as error:
        handle.cancelled(error, Text("Seasonal plates export stopped"), str(error))
    except Exception as error:
        handle.fail(error, Text("Seasonal plates export failed: {error}", error=str(error)))


def resolve_download(worlds_root: str, world_id: str, world_dir: str,
                     export_id: str, filename: str) -> Tuple[Path, str, str]:
    """Verify and return ``(path, download_name, content_type)`` for a published export."""
    if not EXPORT_ID_RE.fullmatch(str(export_id or "")) or filename not in DOWNLOAD_FILES:
        raise SeasonalPlatesError(Text("Choose a valid seasonal plates download."))
    library = Path(worlds_root).resolve()
    root = (library / EXPORT_ROOT_NAME).resolve()
    folder = (root / export_id).resolve()
    path = (folder / filename).resolve()
    if (not root.is_relative_to(library)
            or not folder.is_relative_to(root)
            or not path.is_relative_to(folder)
            or not path.is_file()):
        raise FileNotFoundError(Text("This seasonal plates export is no longer available. Start a fresh export."))
    info = read_json(str(folder / "seasonal_plates.json"), {}) or {}
    if info.get("world_id") != world_id:
        raise FileNotFoundError(Text("This seasonal plates export is no longer available. Start a fresh export."))
    stem = export_stem(world_dir)
    face = info.get("face")
    face_suffix = f"_{face}" if face in ("front", "back") and info.get("two_sided_disc") else ""
    download_map = {
        "seasonal_plates.zip": f"{stem}{face_suffix}_seasonal_plates.zip",
        "seasonal_year.gif": f"{stem}{face_suffix}_seasonal_plates.gif",
        "seasonal_plates.json": f"{stem}{face_suffix}_seasonal_plates.json",
    }
    return path, download_map[filename], DOWNLOAD_FILES[filename]
