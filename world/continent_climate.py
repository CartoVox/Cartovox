"""Climate on a continent tile's finer ground (docs/continent-maps.md, phase C3).

The world solved its climate on its own cells: circulation, transport and
the rain's calibration are global and are not solved again. A continent map
reads them from the world and moves heat and water about *inside* each world
cell, by what the finer ground resolves:

* **Temperature**, for the year, its warmest and coldest month and each of
  the four seasons:
  - the world's lapse rate on the fine relief: a fine cell above its world
    cell's smooth height is colder, one below it warmer;
  - cold air pooling in fine basins: ground below its surroundings within
    :data:`POOL_RADIUS_KM` is colder, most in the cold season;
  - a coastal band: within a few tens of km of the sea a fine cell's
    seasons stand nearer the year's mean.
* **Rain**, each season: the world's season's rain, lifted on fine slopes
  that face the season's wind and dried on those in its lee (the child
  maps' orographic rule, world/regional_refinement_simulation.py). The
  year's rain is the seasons' together.
* **Kept per world cell.** Every field's mean over a world cell's fine cells
  is put back to the world's value there, exactly: the year's, the
  extremes' and each season's temperature (the season as every reader
  reads it, world/seasonal_temperature.py) and each season's rain (as
  world/seasonal_rainfall.py reads it).
* **What follows from them** runs the world's own relations on the fine
  cells: the snow cycle (world/snow_cycle.py), the soil-water year and its
  evaporation (world/soil_water.py), Köppen's dryness ratio (world/biomes.py),
  and the runoff, its world-cell totals kept to the world's.

Winds, pressure, sea surface and moisture provenance stay the world's.
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Dict, Mapping, Optional, Sequence

import numpy as np

from .continent_tiles import TileWindow, WorldCrop, tile_distance_km

SEASONS = ("midwinter", "spring", "midsummer", "autumn")

#: Cold air drains into ground below its surroundings within this radius
#: (valley and basin floors a few kilometres to tens of kilometres across).
POOL_RADIUS_KM = 20.0
#: Degrees colder per kilometre below those surroundings, by field: winter
#: nights' inversions are several degrees in a valley a few hundred metres
#: deep (Whiteman 2000, *Mountain Meteorology*), summer's afternoons mix
#: them out. Each field's mean over a world cell is the world's still: the
#: pooling moves the cold into the hollows from the slopes around them.
POOL_C_PER_KM = {"annual": 2.5, "coldest": 6.0, "warmest": 0.5,
                 "midwinter": 6.0, "spring": 3.0, "midsummer": 0.5, "autumn": 3.0}
#: The coastal band: a fine cell's seasons move this share of the way to the
#: year's mean at the shore, less with distance (e-folding over the second).
COAST_MODERATION = 0.3
COAST_E_FOLD_KM = 25.0

#: Fields a tile's climate reads from the world, cell by cell.
FIELDS = ("temp_annual", "temp_warmest", "temp_coldest", "precip_annual", "wind_u", "wind_v",
          "runoff_annual_mm", "substrate_permeability", "elevation", "land")
#: Measured once on the world's grid for every tile: each season's
#: temperature, rain and wind on the land grid.
AID_FIELDS = tuple(f"_season_{s}_{q}" for s in SEASONS
                   for q in ("temperature", "precip", "wind_u", "wind_v"))

#: The fields a tile keeps from its climate, with their archive types: the
#: world archive's (its seasonal frames are half precision).
TILE_FIELDS = {
    "temp_annual": np.float32, "temp_warmest": np.float32, "temp_coldest": np.float32,
    **{f"season_{s}_temperature": np.float16 for s in SEASONS},
    "precip_annual": np.float32,
    **{f"season_{s}_precip_mm": np.float16 for s in SEASONS},
    "snowpack_mm": np.float32, "snow_accumulation_mm_yr": np.float32,
    "snow_seasons": np.int8, "land_ice": np.bool_,
    "land_evapotranspiration_mm": np.float32, "aridity": np.float32,
    "runoff_annual_mm": np.float32,
    **{f"runoff_{s}_mm": np.float32 for s in SEASONS},
}


# ---------------------------------------------------------------------------
# Measured once on the world
# ---------------------------------------------------------------------------

def world_aids(fields: Mapping[str, np.ndarray], weights: Sequence[float]) -> Dict[str, np.ndarray]:
    """Each season's temperature, rain rate (mm/year) and wind on the
    world's land grid, as the world's readers read its half-resolution
    frames. A world without seasonal frames has none (the tiles then read
    its extremes).

    The rain frames are sampled convexly (``grid_sampling.linear_grid``), as
    Köppen and every other seasonal-rain reader samples them: a bicubic
    resize overshoots below zero in every season on a desert cell beside a
    wet one, which left positive annual rain with no seasons to carry it."""
    from .grid_sampling import linear_grid
    from .koppen import _resize_continuous
    from .seasonal_rainfall import precip_rates
    from .seasonal_temperature import season_temperature_grids
    shape = np.shape(fields["temp_annual"])
    out: Dict[str, np.ndarray] = {}
    temperatures = season_temperature_grids(fields)
    raw_names = [f"season_{s}_precip_raw" for s in SEASONS]
    if len(temperatures) == len(SEASONS) and all(name in fields for name in raw_names):
        raw = np.stack([linear_grid(fields[name], shape) for name in raw_names])
        rates = precip_rates(raw, np.asarray(fields["precip_annual"], dtype=float), weights)
        for k, season in enumerate(SEASONS):
            out[f"_season_{season}_temperature"] = temperatures[season].astype(np.float32)
            out[f"_season_{season}_precip"] = rates[k].astype(np.float32)
            for q in ("wind_u", "wind_v"):
                name = f"season_{season}_{q}"
                value = (_resize_continuous(np.asarray(fields[name], dtype=float), shape)
                         if name in fields else np.asarray(fields.get(q, np.zeros(shape))))
                out[f"_season_{season}_{q}"] = np.asarray(value, dtype=np.float32)
    return out


# ---------------------------------------------------------------------------
# Keeping the world's means
# ---------------------------------------------------------------------------

def keep_means(values: np.ndarray, window: TileWindow, crop: WorldCrop, target: np.ndarray,
               *, multiplicative: bool = False, iterations: int = 6,
               where: Optional[np.ndarray] = None, low: Optional[np.ndarray] = None,
               high: Optional[np.ndarray] = None) -> np.ndarray:
    """``values`` with every world cell's mean over its fine cells put back
    to ``target`` (crop-shaped): spread smoothly, then exact per world cell
    (as ``continent_terrain.keep_world_means``, without bounds). A rain
    field is scaled (``multiplicative``), so it stays nonnegative.

    ``where`` limits the cells that are counted and moved (the rest keep
    their values); a world cell whose ``target`` is not finite is left as
    the fine field has it. With ``low`` and ``high`` (fine-shaped) no cell
    leaves its bounds: the smooth result is clipped, and each world cell's
    mean is put back by moving its cells a common share of their room
    towards the bound, as near the target as their room allows."""
    row, col = crop.cell_of(window.lat, window.lon)
    blocks = crop.shape[0] * crop.shape[1]
    reached = window.reached.ravel()
    if where is not None:
        reached = reached & np.asarray(where, dtype=bool).ravel()
    block = np.where(reached, (row * crop.shape[1] + col).ravel(), blocks)
    counts = np.bincount(block, minlength=blocks + 1).astype(float)
    goal = np.r_[np.asarray(target, dtype=float).ravel(), 0.0]
    present = (counts > 0) & np.isfinite(goal)
    present[blocks] = False
    goal = np.where(present, goal, 0.0)
    fy, fx = crop.local(window.lat, window.lon)
    out = np.asarray(values, dtype=float).ravel().copy()

    def mean(v):
        return np.bincount(block, weights=v, minlength=blocks + 1) / np.maximum(counts, 1.0)

    for _ in range(int(iterations)):
        current = mean(out)
        if multiplicative:
            ratio = np.where(present & (current > 1e-9), goal / np.maximum(current, 1e-9), 1.0)
            spread = crop.bilinear(ratio[:blocks].reshape(crop.shape), fy, fx).ravel()
            out = np.where(reached, out * np.maximum(spread, 0.0), out)
        else:
            residual = np.where(present, goal - current, 0.0)
            spread = crop.bilinear(residual[:blocks].reshape(crop.shape), fy, fx).ravel()
            out = np.where(reached, out + spread, out)
    current = mean(out)
    if multiplicative:
        scale = np.where(present & (current > 1e-9), goal / np.maximum(current, 1e-9), 1.0)
        out = np.where(reached, out * scale[block], out)
        # A world cell the fine field left dry, where the world is not: its
        # cells take the world's value evenly.
        dry = present & (current <= 1e-9) & (goal > 0)
        out = np.where(reached & dry[block], goal[block], out)
    else:
        out = np.where(reached, out + np.where(present, goal - current, 0.0)[block], out)
    if low is not None and high is not None:
        lo = np.broadcast_to(np.asarray(low, dtype=float), np.shape(values)).ravel()
        hi = np.maximum(np.broadcast_to(np.asarray(high, dtype=float), np.shape(values)).ravel(),
                        lo)
        out = np.where(reached, np.clip(out, lo, hi), out)
        current = mean(out)
        up_room = mean(np.where(reached, hi - out, 0.0))
        down_room = mean(np.where(reached, out - lo, 0.0))
        rise = np.clip((goal - current) / np.maximum(up_room, 1e-12), 0.0, 1.0)
        fall = np.clip((current - goal) / np.maximum(down_room, 1e-12), 0.0, 1.0)
        rise = np.where(present & (goal > current), rise, 0.0)
        fall = np.where(present & (goal < current), fall, 0.0)
        out = np.where(reached, out + rise[block] * (hi - out) - fall[block] * (out - lo), out)
    return out.reshape(np.shape(values))


def keep_runoff(annual: np.ndarray, seasons: np.ndarray, precip: np.ndarray, pet: np.ndarray,
                land: np.ndarray, rain_depth: np.ndarray, window: TileWindow, crop: WorldCrop
                ) -> tuple:
    """The fine land's runoff for the year and each season, with the world
    cell's runoff kept as the mean of its fine *land* (the world's runoff
    is a depth over its land, and a fine coast leaves part of the cell to
    the sea): the soil's year shares it among the fine cells by their own
    water and demand.

    No cell runs off more than its rain and snow, nor so little that it
    would evaporate more than its potential (``precip - pet``); a world
    cell whose runoff its fine land cannot hold within those bounds keeps
    as much as they allow. Fine land under a world sea cell has no runoff
    of the world's to keep, and keeps the soil's.

    ``seasons`` and ``rain_depth`` are ``(season, ...)``: the soil's runoff
    and the rain and snow falling in each season, which shares out a year
    the soil left dry."""
    fields = crop.fields
    target = np.maximum(np.asarray(fields["runoff_annual_mm"], dtype=float), 0.0)
    if "land" in fields:
        target = np.where(np.asarray(fields["land"], dtype=bool), target, np.nan)
    precip = np.maximum(np.asarray(precip, dtype=float), 0.0)
    low = np.where(land, np.clip(precip - np.asarray(pet, dtype=float), 0.0, precip), 0.0)
    high = np.where(land, precip, 0.0)
    kept = keep_means(annual, window, crop, target, multiplicative=True, where=land,
                      low=low, high=high)
    kept = np.where(land, kept, 0.0)
    scale = np.where(annual > 1e-9, kept / np.maximum(annual, 1e-9), 0.0)
    share = np.asarray(rain_depth, dtype=float) / np.maximum(
        np.sum(rain_depth, axis=0), 1e-9)[None]
    seasons = np.where((annual > 1e-9)[None], seasons * scale[None], kept[None] * share)
    return kept, seasons


# ---------------------------------------------------------------------------
# On the tile
# ---------------------------------------------------------------------------

def _box_mean(values: np.ndarray, radius: int) -> np.ndarray:
    import cv2
    size = 2 * int(radius) + 1
    return cv2.blur(np.asarray(values, dtype=np.float64), (size, size),
                    borderType=cv2.BORDER_REPLICATE)


def _nearest_rows(masked: np.ndarray) -> np.ndarray:
    """Each row's own index, or where ``masked`` the nearest unmasked
    row's (every row's own where all are masked)."""
    count = len(masked)
    index = np.arange(count)
    if masked.all() or not masked.any():
        return index
    before = np.maximum.accumulate(np.where(masked, -1, index))
    after = np.minimum.accumulate(np.where(masked, count, index)[::-1])[::-1]
    use_after = (before < 0) | ((after < count) & (after - index < index - before))
    return np.where(masked, np.where(use_after, after, before), index)


def tile_climate(window: TileWindow, crop: WorldCrop, ground: Mapping[str, np.ndarray], cfg,
                 *, season_samples: Mapping[str, Mapping[str, float]],
                 weights: Sequence[float]) -> Dict[str, np.ndarray]:
    """The climate fields of one tile's window, on its finished ground."""
    from . import downscale as ds
    from .allocator import release_freed_blocks
    fields = crop.fields
    z = np.asarray(ground["elevation"], dtype=float)
    land = np.asarray(ground["land"], dtype=bool)
    shape = z.shape
    cell_km = window.cell_km
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    lapse = float(getattr(cfg, "lapse_rate_c_per_km", 6.2))
    fy, fx = crop.local(window.lat, window.lon)

    space_world = fields.get("_airless")
    space = None
    if space_world is not None and np.any(space_world):
        # A ring's strip beyond its field: each side of the field reads its
        # own side's climate, so neither the vacuum's cold nor the air's
        # rain is smeared across it (and kept means cannot overshoot).
        space_world = np.asarray(space_world, dtype=bool)
        row_c, col_c = crop.cell_of(window.lat, window.lon)
        space = space_world[row_c, col_c]
        # The strip is whole rows of the belt: each side's rows are read
        # from the nearest row of the other's where it has none.
        strip_rows = space_world.any(axis=1)
        air_rows = _nearest_rows(strip_rows)
        strip_from = _nearest_rows(~strip_rows)

    def smooth(name):
        values = np.asarray(fields[name], dtype=float)
        if space is None:
            return crop.bilinear(values, fy, fx)
        air, strip = values[air_rows], values[strip_from]
        return np.where(space, crop.bilinear(strip, fy, fx), crop.bilinear(air, fy, fx))

    # -- what the fine ground changes inside a world cell ----------------------
    surface = np.maximum(z, sea_level)
    lifted = (surface - smooth("elevation").clip(min=sea_level)) / 1000.0
    radius = max(1, int(round(POOL_RADIUS_KM / cell_km)))
    hollow = np.where(land, np.maximum(_box_mean(surface, radius) - surface, 0.0) / 1000.0, 0.0)
    distance = tile_distance_km(~land, cell_km)
    coastal = np.where(land, COAST_MODERATION * np.exp(-distance / COAST_E_FOLD_KM), 0.0)
    annual_world = smooth("temp_annual")
    has_seasons = all(f"_season_{s}_temperature" in fields for s in SEASONS)

    def temperature(name, world_name):
        base = smooth(world_name)
        fine = base - lapse * lifted - POOL_C_PER_KM[name] * hollow
        if name != "annual":
            # Nearer the sea, nearer the year's mean.
            fine = fine - coastal * (base - annual_world)
        return keep_means(fine, window, crop, fields[world_name])

    out: Dict[str, np.ndarray] = {
        "temp_annual": temperature("annual", "temp_annual"),
        "temp_warmest": temperature("warmest", "temp_warmest"),
        "temp_coldest": temperature("coldest", "temp_coldest"),
    }
    weights = np.asarray(weights, dtype=float)
    weights = weights / max(float(weights.sum()), 1e-12)
    season_t, season_p = [], []
    for season in SEASONS:
        if has_seasons:
            t = temperature(season, f"_season_{season}_temperature")
            base = smooth(f"_season_{season}_precip")
            u, v = smooth(f"_season_{season}_wind_u"), smooth(f"_season_{season}_wind_v")
            target = fields[f"_season_{season}_precip"]
        else:
            # A world without seasonal frames: its extremes stand for the
            # cold and warm seasons, its mean for the two between.
            t = out[{"midwinter": "temp_coldest", "midsummer": "temp_warmest"}.get(
                season, "temp_annual")]
            base = smooth("precip_annual")
            u, v = smooth("wind_u"), smooth("wind_v")
            target = fields["precip_annual"]
        speed = np.maximum(np.hypot(u, v), 1e-6)
        grad_y, grad_x = np.gradient(surface)
        # Rows run south, so a northward wind climbs against the row index.
        ascent = (grad_x * u - grad_y * v) / (cell_km * 1000.0) / speed
        lift = np.clip(1.0 + ascent * ds.OROGRAPHIC_GAIN_PER_M * 1000.0,
                       ds.RAIN_SHADOW_MIN, ds.OROGRAPHIC_MAX)
        rain = np.maximum(base, 0.0) * np.where(speed > 1e-3, lift, 1.0)
        rain = keep_means(rain, window, crop, np.maximum(np.asarray(target, dtype=float), 0.0),
                          multiplicative=True)
        out[f"season_{season}_temperature"] = t
        out[f"season_{season}_precip_mm"] = rain
        season_t.append(t)
        season_p.append(rain)
    precip = np.tensordot(weights, np.stack(season_p), axes=(0, 0))
    out["precip_annual"] = precip

    # -- the snow cycle and the soil-water year on the fine land ------------------
    from .snow_cycle import minimum_snow_cycle
    from .soil_water import canopy_interception, solve
    temps = np.stack(season_t)
    rains = np.stack(season_p)
    durations = weights[:, None, None]
    depth = np.maximum(rains, 0.0) * durations
    snow_fraction = np.clip((2.0 - temps) / 6.0, 0.0, 1.0)
    melt = (np.maximum(temps - float(cfg.snowmelt_base_temperature_c), 0.0)
            * float(cfg.snowmelt_factor_mm_c_day) * float(cfg.year_length_days) * durations)
    snow = minimum_snow_cycle(depth * snow_fraction, melt)
    out["snowpack_mm"] = np.where(land, snow.final_storage_mm, 0.0)
    out["snow_accumulation_mm_yr"] = np.where(land, snow.accumulation_mm_year, 0.0)
    # Seasons that end with snow lying.
    storage = np.asarray(snow.initial_storage_mm, dtype=float)
    lying = np.zeros(shape, dtype=np.int8)
    for k in range(len(SEASONS)):
        storage = np.maximum(storage + depth[k] * snow_fraction[k] - snow.melt_mm[k], 0.0)
        lying += (storage > 1.0).astype(np.int8)
    out["snow_seasons"] = np.where(land, lying, 0).astype(np.int8)
    out["land_ice"] = land & ((out["temp_warmest"] < 0.0) | (snow.accumulation_mm_year > 0.0))
    if space is not None:
        # No snow falls without air: the strip's ground is bare, not ice.
        out["land_ice"] &= ~space
    seasons = {season: {"precip_mm": season_p[k], "temperature": season_t[k],
                        "declination_deg": float((season_samples.get(season) or {})
                                                 .get("declination_deg", 0.0)),
                        "stellar_flux_wm2": (season_samples.get(season) or {})
                        .get("stellar_flux_wm2")}
               for k, season in enumerate(SEASONS)}
    climate = SimpleNamespace(seasons=seasons, season_weights=weights, orbital_state=None)
    where = SimpleNamespace(lat2d=np.deg2rad(window.lat), lon2d=np.deg2rad(window.lon))
    permeability = (smooth("substrate_permeability") if "substrate_permeability" in fields
                    else np.full(shape, 0.4))
    infiltrability = np.clip(permeability * float(cfg.runoff_infiltration_scale), 0.0, 1.0)
    # The seasons' and the snow's working planes are freed: handed back
    # before the soil's year makes its own (world/allocator.py).
    release_freed_blocks()
    water = solve(where, cfg, climate, land, infiltrability=infiltrability,
                  interception=canopy_interception(cfg, precip, out["temp_annual"]))
    release_freed_blocks()
    runoff = np.stack([water.season("surplus_mm", k) for k in range(len(SEASONS))])
    aet = sum(water.season("aet_mm", k) for k in range(len(SEASONS)))
    out["land_evapotranspiration_mm"] = np.where(land, aet, 0.0)
    annual = np.where(land, runoff.sum(axis=0), 0.0)
    if "runoff_annual_mm" in fields:
        annual, runoff = keep_runoff(annual, runoff, precip, water.annual_pet_mm, land,
                                     depth, window, crop)
        # The year's water closes on every fine cell: what does not run off
        # is evaporated (never more than the ground could evaporate).
        out["land_evapotranspiration_mm"] = np.where(land, np.maximum(precip - annual, 0.0), 0.0)
    out["runoff_annual_mm"] = annual
    for k, season in enumerate(SEASONS):
        out[f"runoff_{season}_mm"] = np.where(land, runoff[k], 0.0)

    # -- Köppen's dryness ratio, the biomes' own (world/biomes.py) --------------
    from .biomes import dry_line
    order = np.argsort(temps, axis=0)
    warm_half = (np.take_along_axis(rains, order[-1:], 0)[0] * weights[order[-1]]
                 + np.take_along_axis(rains, order[-2:-1], 0)[0] * weights[order[-2]])
    share = np.divide(warm_half, np.maximum(precip, 1e-9), out=np.full(shape, 0.5),
                      where=precip > 1e-9)
    threshold = dry_line(cfg, SimpleNamespace(precip_warm_half_share=share,
                                              precip_annual=precip),
                         out["temp_annual"])
    out["aridity"] = precip / np.maximum(threshold, 1e-6)
    return out


def season_inputs(world_dir: str):
    """The world's season weights and each season's declination and flux."""
    from .field_source import WorldFieldSource
    from .koppen import season_weights_from
    from .manifest import read_json
    source = WorldFieldSource(world_dir)
    forcing = read_json(os.path.join(world_dir, "orbital_forcing.json"), {}) or {}
    samples = forcing.get("seasonal_samples") if isinstance(forcing, dict) else None
    return (np.asarray(season_weights_from(source), dtype=float),
            {name: dict(value) for name, value in (samples or {}).items()
             if isinstance(value, Mapping)})
