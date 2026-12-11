"""Seeded regional terrain, climate, biomes and settlement simulation."""

from __future__ import annotations

import math
import time
from typing import Any, Dict, Mapping, Optional

import numpy as np

from . import downscale as ds
from . import regional_coasts as coasts
from world.regional_refinement_geometry import (
    _grid_geometry,
    _neighbourhood,
    _rng,
    _take,
    _window,
    conserve,
    conserve_within,
    fine_cell_area_km2,
    fit_factor,
    ground_spread,
    on_ground,
)
from world.regional_refinement_hydrology import (
    _route,
    _slope_to_receiver,
    _steps_km,
    accumulate,
    corridor_depth,
    parent_boundary,
    prune_stubs,
)
from world.regional_refinement_settings import (
    ANALOGUE_DISTANCE_WEIGHT,
    ANALOGUE_LOG_RAIN,
    ANALOGUE_TEMPERATURE_C,
    CORRIDOR_DEPTH_FLOOR_M,
    EROSION_PASSES,
    EROSION_STRENGTH,
    MIN_CHANNEL_CELLS,
    MIN_HEAD_CELLS,
)


def simulate(fields: Mapping[str, np.ndarray], cfg, bounds, factor: int, seed: int,
             *, settlements=(), roads=(), edits=(),
             source_grid=None,
             timings: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """Refine one child map's window. Pure: reads `fields`, returns arrays.

    `settlements` and `roads` are the world's towns and roads near the
    window (lore-overlay rows); `edits` are the author's sculpting strokes
    on this child map (world/regional_sculpt.py).
    """
    timings = {} if timings is None else timings
    clock = time.perf_counter()

    def lap(name):
        nonlocal clock
        now = time.perf_counter()
        timings[name] = round(timings.get(name, 0.0) + now - clock, 3)
        clock = now

    elevation = np.asarray(fields["elevation"], dtype=float)
    height, width = elevation.shape
    if source_grid is None:
        factor = fit_factor(bounds, factor, height, width)
        window = _window(bounds, height, width, factor)
    else:
        from .regional_inheritance import source_window
        window = source_window(bounds, source_grid, factor)
        height = source_grid["height"]
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    radius_km = float(getattr(cfg, "radius_km", 6100.0))
    dy_km, dx_km, fine_lat = _grid_geometry(window, radius_km, height)
    shape = window["shape"]
    steps = _steps_km(shape, dy_km, dx_km)
    area = np.broadcast_to(fine_cell_area_km2(window, dy_km, dx_km, fine_lat).reshape(-1, 1),
                           shape).copy()
    rng = _rng(seed, bounds, factor)
    spread = ground_spread(dy_km, dx_km)

    if source_grid is not None and factor == 1 and not edits:
        from .regional_inheritance import retain_cells
        return retain_cells(fields, cfg, window, settlements, roads)

    coarse_z = _take(fields, "elevation", window)
    coarse_land = (_take(fields, "land", window, bool) if "land" in fields
                   else coarse_z > sea_level)
    # A built island is refined as the sea it stands in and then stood on it
    # at its height (world/built_islands.py): flat, walled, sealed, paved.
    from . import built_islands
    platform = built_islands.saved_platform(_take(fields, "biome_id", window, float), coarse_land)
    platform_z = coarse_z
    if platform is not None:
        coarse_z = built_islands.ground_without(coarse_z, platform)
        coarse_land = coarse_land & ~platform

    # -- terrain: generated detail, scaled by the relief already there -----
    # The local 3 x 3 range, with the window's edges repeated outward.
    # (`downscale._coarse_relief` wraps round the window, which on a rim
    # with sea along the opposite edge reads the whole coast's height as
    # relief and roughens the rim cells, where the world's rivers enter,
    # by hundreds of metres.)
    relief = ds._bilinear(_neighbourhood(coarse_z, np.max) - _neighbourhood(coarse_z, np.min),
                          factor)
    octaves = max(1, int(round(math.log2(factor))) + 2)
    noise = on_ground(ds._fbm(rng, shape, octaves=octaves, start=max(coarse_z.shape)), spread)
    detail = noise * relief * ds.DETAIL_FRACTION / ds._FBM_RANGE

    # -- coast: interior land stays land, open sea stays sea ----------------
    keep_land = ds._expand(_neighbourhood(coarse_land, np.min), factor).astype(bool)
    keep_sea = ds._expand(~_neighbourhood(coarse_land, np.max), factor).astype(bool)
    # The world's sub-cell coast (fjords, drowned valleys, worn shores:
    # world/regional_coasts.py), when it saved one here.
    coast = coasts.coarse_fields(fields, window)
    if coast is not None and platform is not None:
        coast = coasts.without_wall(coast, built_islands.wall_zone(platform))
    worn = coasts.worn_detail(coast, coarse_land, keep_land, keep_sea, detail, relief,
                              _rng(seed ^ coasts.WEAR_SEED_SALT, bounds, factor), factor, spread)
    if worn is not None:
        detail = worn
    z = conserve(ds._bilinear(coarse_z, factor) + detail, coarse_z, factor)
    detail_amplitude = ds._bilinear(ds._block_mean(np.abs(detail), factor), factor)
    # A hollow below the datum that the parent holds as land -- a dry
    # depression, or a terminal lake's basin (world/sea_basins.py) -- stays
    # land at its own depth: the guard does not lift it to the coast's metre.
    held = keep_land & ds._expand(_neighbourhood(coarse_land & (coarse_z <= sea_level), np.max),
                                  factor).astype(bool)
    # What the coast forms drowned stays at its floor, and what they raise
    # (barriers, cays: none yet) at its height, wherever the guard would hold
    # the parent's land or sea.
    shaped = None

    def guard(values):
        return coasts.guard(values, keep_land=keep_land, keep_sea=keep_sea, held=held,
                            sea_level=sea_level, shaped=shaped)

    def land_of(values):
        return (values > sea_level) | held

    z = guard(z)
    # The author's strokes, laid on the generated relief before the rivers
    # cut it; each parent cell's height target moves by what they added
    # there, so erosion and conservation keep the new ground.
    target_z = coarse_z
    # No sea floor deeper than the world's deepest cells round it allow
    # (continent_terrain.sea_floor_bound), but where the author cut one.
    from .continent_terrain import sea_floor_bound
    deepest = ds._bilinear(sea_floor_bound(coarse_z, sea_level, wrap=False), factor)
    if edits:
        from .regional_sculpt import apply_edits
        sculpted = apply_edits(z, edits, window, dy_km, dx_km)
        target_z = coarse_z + ds._block_mean(sculpted - z, factor)
        deepest = deepest + np.minimum(sculpted - z, 0.0)
        z = guard(sculpted)
    lap("terrain")

    # -- rivers: the parent's courses as corridors, its outlets and inflows -
    coarse_area = (dy_km * factor) * (dx_km[::factor] * factor)
    boundary = parent_boundary(fields, window, coarse_land, coarse_area)
    burn = corridor_depth(shape, boundary["segments"], factor, detail_amplitude, rng, spread)
    above_sea = z > sea_level
    z = np.where(above_sea, np.maximum(z - burn, sea_level + 0.5), z)
    exits = boundary["exits"].copy()
    for row, col in boundary["sinks"]:
        block = z[row * factor:(row + 1) * factor, col * factor:(col + 1) * factor]
        low = np.unravel_index(int(np.argmin(block)), block.shape)
        exits[row * factor + low[0], col * factor + low[1]] = True
    # The world's standing water: where its routing surface stands above its
    # ground, the world routed its water across a lake surface. Settled worlds
    # keep dry hollows at ground height; older worlds also lift their filled
    # basins here. The fine routing follows whichever the parent recorded.
    coarse_routing = _take(fields, "hydrology_routing_elevation_m", window)
    floor = None
    if coarse_routing is not None:
        coarse_lift = np.where(coarse_land, np.maximum(coarse_routing - coarse_z, 0.0), 0.0)
        if coarse_lift.max() > 0.5:
            # The fill level less the corridors, and the unfilled ground
            # without its generated detail: the difference is the texture.
            smooth = ds._bilinear(coarse_z, factor) - burn
            floor = (ds._bilinear(coarse_lift, factor) > 0.5,
                     smooth + ds._bilinear(coarse_lift, factor), smooth)
    lap("boundary")

    # -- erosion at the fine cell size ---------------------------------------
    land = land_of(z)
    if land.any():
        window_relief = float(np.percentile(z[land], 97) - np.percentile(z[land], 3))
        for _ in range(EROSION_PASSES):
            filled, receiver, _order, drainage = _route(
                z, land, exits & land, steps, sea_level, area, boundary["inflow_area"], floor)
            slope = _slope_to_receiver(filled, receiver, dy_km, dx_km)
            power = np.sqrt(np.maximum(drainage, 0.0)) * slope
            peak = float(np.percentile(power[land], 99)) if land.any() else 0.0
            if peak <= 0.0:
                break
            cut = power / peak * window_relief * EROSION_STRENGTH / EROSION_PASSES
            z = np.where(land & (z > sea_level), np.maximum(z - cut, sea_level + 0.5), z)
    lap("erosion")

    # -- coast forms on the eroded ground: the valleys that reach the sea --
    if coast is not None:
        land = land_of(z)
        _filled, coast_receiver, _order, coast_drainage = _route(
            z, land, exits & land, steps, sea_level, area, boundary["inflow_area"], floor)
        protected = held.copy()
        for name, threshold in (("lake", 0.3), ("salt_pan", 0.3)):
            coarse_mask = _take(fields, name, window, float)
            if coarse_mask is not None and coarse_mask.any():
                protected = protected | (ds._bilinear(coarse_mask, factor) > threshold)
        shaped = coasts.carve(z, land, coast, coarse_z, coarse_land, window, cfg,
                              sea_level=sea_level, receiver=coast_receiver,
                              drainage=coast_drainage, dy_km=dy_km, dx_km=dx_km,
                              keep_sea=keep_sea, protected=protected,
                              rng=_rng(seed ^ coasts.DEPOSIT_SEED_SALT, bounds, factor))
        if shaped is not None:
            z = shaped.elevation
    lap("coast")

    # Put the parent's cell means back within the coast guard, exactly: the
    # drowned cells keep their floor, and the sea beside them its depth; the
    # land of their parent cells carries the mean. Sea the generated coast
    # closed off is opened to the sea again or, on the parent's land, made
    # land, and a parent sea cell stays mostly sea.
    # The parent's narrow straits stay open and its land bridges whole.
    z, settled = coasts.settle(z, target_z, factor, keep_land=keep_land, keep_sea=keep_sea,
                               held=held, sea_level=sea_level, shaped=shaped,
                               coarse_land=coarse_land, floor=deepest,
                               links=coasts.block_links(coarse_land, factor))
    fine_built = np.zeros(shape, dtype=bool)
    if platform is not None:
        z, fine_built = built_islands.stand_platform(z, platform_z, platform, factor)
        coasts.clear_wall(shaped, fine_built,
                          ds._expand(built_islands.wall_zone(platform), factor).astype(bool))
    land = land_of(z)
    paved = _take(fields, "sealed_runoff_mask", window, bool)
    if paved is not None:
        fine_built |= ds._expand(paved, factor).astype(bool) & land
    coasts.settle_seabed(shaped, land)
    lap("conservation")

    # -- climate ------------------------------------------------------------
    lapse = float(getattr(cfg, "lapse_rate_c_per_km", 6.2))
    lifted = (np.maximum(z, sea_level) - ds._bilinear(np.maximum(target_z, sea_level), factor)) / 1000.0
    climate = {}
    for name in ("temp_annual", "temp_warmest", "temp_coldest"):
        coarse = _take(fields, name, window)
        if coarse is None:
            continue
        if edits:
            # Sculpted ground changes a parent cell's mean height, and its
            # mean temperature with it, by the world's own lapse rate.
            coarse = coarse - lapse * (np.maximum(target_z, sea_level)
                                       - np.maximum(coarse_z, sea_level)) / 1000.0
        climate[name] = conserve(ds._bilinear(coarse, factor) - lifted * lapse, coarse, factor)
    coarse_rain = _take(fields, "precip_annual", window)
    rain = None
    if coarse_rain is not None:
        base = np.maximum(ds._bilinear(coarse_rain, factor), 0.0)
        wind_u = _take(fields, "wind_u", window)
        wind_v = _take(fields, "wind_v", window)
        if wind_u is not None and wind_v is not None:
            u = ds._bilinear(wind_u, factor)
            v = ds._bilinear(wind_v, factor)
            speed = np.maximum(np.hypot(u, v), 1e-6)
            grad_y, grad_x = np.gradient(np.maximum(z, sea_level))
            # Rows run south, so a northward wind climbs against the row index.
            ascent = (grad_x / (dx_km[:, None] * 1000.0) * u
                      - grad_y / (dy_km * 1000.0) * v) / speed
            factor_rain = np.clip(1.0 + ascent * ds.OROGRAPHIC_GAIN_PER_M * 1000.0,
                                  ds.RAIN_SHADOW_MIN, ds.OROGRAPHIC_MAX)
            base = base * np.where(speed > 1e-3, factor_rain, 1.0)
        rain = conserve(base, np.maximum(coarse_rain, 0.0), factor, multiplicative=True)
    runoff = None
    coarse_runoff = _take(fields, "runoff_annual_mm", window)
    if coarse_runoff is not None:
        scale = (np.ones(shape) if rain is None else
                 rain / np.maximum(ds._bilinear(np.maximum(coarse_rain, 0.0), factor), 1e-6))
        start = np.maximum(ds._bilinear(coarse_runoff, factor), 0.0) * np.clip(scale, 0.0, 6.0)
        runoff = keep_runoff(start, coarse_runoff, land, coarse_land, rain, factor)
    lap("climate")

    # -- water on the finished ground -----------------------------------------
    # A parent lake keeps its place and its size; the fine ground decides its
    # shore: inside the lake's smoothed footprint the lower ground floods
    # first, so the shoreline follows the refined valleys and spurs.
    coarse_lake = _take(fields, "lake", window, float)
    if coarse_lake is not None and coarse_lake.any():
        depth_cue = ((ds._bilinear(coarse_z, factor) - z)
                     / (2.0 * detail_amplitude + CORRIDOR_DEPTH_FLOOR_M))
        lake = land & (ds._bilinear(coarse_lake, factor) + 0.5 * np.clip(depth_cue, -1.0, 1.0) > 0.5)
    else:
        lake = np.zeros(shape, dtype=bool)
    coarse_shown = _take(fields, "lake_displayed", window, float)
    lake_shown = (lake & (ds._bilinear(coarse_shown, factor) > 0.3)) if coarse_shown is not None \
        else lake
    # Salt pans (the floors of dried closed lakes) keep their place the same
    # way, and are land: rivers end on them.
    coarse_pan = _take(fields, "salt_pan", window, float)
    if coarse_pan is not None and coarse_pan.any():
        cue = ((ds._bilinear(coarse_z, factor) - z)
               / (2.0 * detail_amplitude + CORRIDOR_DEPTH_FLOOR_M))
        pan = land & ~lake & (ds._bilinear(coarse_pan, factor)
                              + 0.5 * np.clip(cue, -1.0, 1.0) > 0.5)
    else:
        pan = np.zeros(shape, dtype=bool)
    # Paving is sealed (world/built_ground.py): no lake fills on it, no
    # river rises there, and natural channels follow the bank around it.
    lake &= ~fine_built
    lake_shown &= ~fine_built
    pan &= ~fine_built
    filled, receiver, order, drainage = _route(
        z, land, exits & land, steps, sea_level, area, boundary["inflow_area"], floor, paved=fine_built)
    seconds_year = (float(getattr(cfg, "year_length_days", 365.25))
                    * float(getattr(cfg, "day_length_hours", 24.0)) * 3600.0)
    if runoff is not None:
        local_q = runoff / 1000.0 * area * 1.0e6 / seconds_year
    else:
        local_q = np.zeros(shape)
    discharge = accumulate(np.where(land, local_q, 0.0) + boundary["inflow_discharge"],
                           receiver, order, land)
    # A channel is drawn where the catchment and the flow would be drawn on
    # the parent at the parent's own cell count: the map's density of rivers
    # on the page stays the same and the streams it shows get smaller. On a
    # coarse parent that would mean a channel in nearly every fine cell, so
    # a channel also needs MIN_CHANNEL_CELLS of catchment, which is what the
    # Full tier's own threshold comes to. Both stay far above a real channel
    # head (under a square kilometre), so no stream is drawn that the ground
    # could not carry.
    parent_area = float(getattr(cfg, "river_threshold_km2", 9000.0))
    area_threshold = max(parent_area / factor ** 2,
                         MIN_CHANNEL_CELLS * float(np.median(area)))
    # And it must carry water: at least the world's own minimum discharge
    # per square kilometre of catchment at its threshold (its mean or its
    # flood peak, as the world allows seasonal and flash channels), so a
    # desert wash with a river-sized catchment and little water stays dry
    # at the fine scale as it is in the world. A channel as big as the
    # world's threshold needs the world's own minimum flow.
    mean_minimum = float(getattr(cfg, "river_min_mean_discharge_m3s", 6.0))
    peak_minimum = float(getattr(cfg, "river_min_peak_discharge_m3s", 18.0))
    size = np.clip(drainage / max(parent_area, 1e-6), 0.0, 1.0)
    flow_threshold = mean_minimum * area_threshold / max(parent_area, 1e-6)
    if runoff is not None:
        coarse_mean = _take(fields, "discharge_mean_m3s", window)
        coarse_peak = _take(fields, "discharge_peak_m3s", window)
        mean_flow = discharge
        peak_flow = discharge
        if coarse_mean is not None and coarse_peak is not None:
            peak_flow = discharge * ds._bilinear(
                np.clip(coarse_peak / np.maximum(coarse_mean, 1e-6), 1.0, 60.0), factor)
            # The fine flow is the runoff gathered downhill; the world's flow
            # is what is left of it after evaporation, seepage and closed
            # lakes on the way. Where the world kept less water per square
            # kilometre of catchment than the runoff gives, its yield is the
            # ceiling, so a wash that loses its water stays dry here too.
            catchment = np.maximum(_take(fields, "drainage_km2", window), 1e-6)
            mean_flow = np.minimum(mean_flow, drainage * ds._expand(coarse_mean / catchment, factor))
            peak_flow = np.minimum(peak_flow, drainage * ds._expand(coarse_peak / catchment, factor))
        active = (mean_flow >= mean_minimum * size) | (peak_flow >= peak_minimum * size)
    else:
        active = np.ones(shape, dtype=bool)
    channels = land & (drainage >= area_threshold) & active
    # The world's own rivers are drawn wherever their water runs on the
    # refined ground: a fine cell of a parent river cell that carries at
    # least half that river's catchment. The world decided these carry
    # water (by its seasonal, flash and continuity rules, which a mean
    # discharge alone does not reproduce), and the refinement keeps them.
    coarse_rivers = _take(fields, "is_river", window, bool)
    coarse_drainage = _take(fields, "drainage_km2", window)
    if floor is not None:
        # Across a hollow the world fills for routing, away from the world's
        # own rivers only the through-flow is a river, as across a lake that
        # is not drawn: a filled floor otherwise drains in parallel lines,
        # each a river by its catchment. Near the world's rivers the fine
        # channels stand, so a river the world draws across the hollow is
        # drawn across it here too.
        hollow = floor[0] & land & ~lake
        if coarse_rivers is not None:
            hollow &= ~ds._expand(_neighbourhood(coarse_rivers, np.max), factor).astype(bool)
        channels &= ~_lake_backwater(hollow, drainage)
    if coarse_rivers is not None and coarse_drainage is not None:
        need = ds._expand(np.where(coarse_rivers, 0.5 * coarse_drainage, np.inf), factor)
        channels |= land & (drainage >= need) & (drainage >= area_threshold)
    channels &= ~pan & ~fine_built
    rivers = prune_stubs(channels & ~lake, receiver, drainage, MIN_HEAD_CELLS)
    # The relief sheet leaves out the small lakes the parent's relief leaves
    # out, so there a river is drawn on through them.
    drawn = prune_stubs(channels & ~lake_shown & ~_lake_backwater(lake & ~lake_shown, drainage),
                        receiver, drainage, MIN_HEAD_CELLS)
    lap("hydrology")

    # -- biomes -------------------------------------------------------------
    # Where the world saved its reefs, the reef seabed is theirs as drawn
    # (world/regional_deposits.py), not the warm-shallow-water rule.
    reefs = None
    if fields.get("reef_kind") is not None:
        reefs = (np.zeros(shape, dtype=bool) if shaped is None
                 else np.isin(shaped.kind, coasts.REEF_KINDS))
    biome = _downscale_biomes(fields, window, cfg, z, land, lake, climate, rain,
                              fine_lat, rng, pan=pan, reefs=reefs,
                              built=fine_built if platform is not None else None)
    lap("biomes")

    placed = _site_settlements(settlements, window, z, land, lake, rivers, drainage,
                               dy_km, dx_km, width)
    lap("settlements")

    # -- realms and roads on the refined ground -----------------------------
    from . import regional_refinement_places as places
    coarse_realm = _take(fields, "realm", window, np.int64)
    realm = None
    if coarse_realm is not None:
        realm = places.refine_realms(coarse_realm, factor, z, land, lake, rivers, drainage,
                                     steps, dy_km, coarse_land)
    refined_roads = places.refine_roads(roads, window, z, land, lake, rivers, dy_km, dx_km,
                                        placed) if roads else []
    coarse_canopy = _take(fields, "canopy", window)
    canopy = None if coarse_canopy is None else np.clip(ds._bilinear(coarse_canopy, factor), 0.0, 1.0)
    if canopy is not None and platform is not None:
        canopy = np.where(fine_built, 0.0, canopy)
    lap("places")

    return {
        "window": window, "factor": factor, "dy_km": dy_km, "dx_km": dx_km,
        "fine_lat": fine_lat, "sea_level": sea_level,
        "elevation": z, "land": land, "lake": lake, "lake_shown": lake_shown, "filled": filled,
        "salt_pan": pan,
        "receiver": receiver, "drainage_km2": drainage, "discharge_m3s": discharge,
        "mean_flow_m3s": mean_flow if runoff is not None else discharge,
        "is_river": rivers, "river_drawn": drawn,
        "temperature_c": climate.get("temp_annual"), "precip_mm": rain,
        "temp_warmest": climate.get("temp_warmest"),
        "temp_coldest": climate.get("temp_coldest"), "runoff_annual_mm": runoff,
        "wind_u": None if fields.get("wind_u") is None else ds._bilinear(_take(fields, "wind_u", window), factor),
        "wind_v": None if fields.get("wind_v") is None else ds._bilinear(_take(fields, "wind_v", window), factor),
        "soil_rockiness": None if fields.get("soil_rockiness") is None else ds._bilinear(_take(fields, "soil_rockiness", window), factor),
        "soil_drainage": None if fields.get("soil_drainage") is None else ds._bilinear(_take(fields, "soil_drainage", window), factor),
        "discharge_peak_m3s": peak_flow if runoff is not None else discharge,
        "biome_id": biome, "settlements": placed, "boundary": boundary,
        "realm": realm, "roads": refined_roads, "canopy": canopy,
        "elevation_target": target_z if edits else None, "edit_count": len(edits or ()),
        "coast_kind": None if shaped is None else shaped.kind,
        "coast_forms": None if shaped is None else shaped.report,
        "coast_settled": settled,
        "thresholds": {"area_km2": area_threshold, "discharge_m3s": flow_threshold},
        "lapse_c_per_km": lapse,
        "parent_thresholds": {"area_km2": parent_area, "mean_m3s": mean_minimum,
                              "peak_m3s": peak_minimum},
    }


def keep_runoff(start: np.ndarray, coarse: np.ndarray, land: np.ndarray, coarse_land: np.ndarray,
                rain: Optional[np.ndarray], factor: int) -> np.ndarray:
    """The fine runoff (``start``, the parent's spread by the rain) with each
    parent land cell's runoff kept as the mean of its fine *land*, as a
    continent tile keeps the world's (``continent_climate.keep_runoff``): the
    parent's runoff is a depth over its land, and a fine coast leaves part
    of its cell to the sea.

    No fine cell runs off more than its ``rain``, nor less than nothing; a
    parent cell whose fine land cannot hold its runoff within those bounds
    keeps as much as they allow. Cells under a parent sea cell, and the fine
    sea, keep ``start``."""
    target = np.maximum(np.asarray(coarse, dtype=float), 0.0)
    parent_land = ds._expand(np.asarray(coarse_land, dtype=bool), factor).astype(bool)
    free = land & parent_land
    # The fine sea of a parent land cell stands at the parent's runoff and
    # is held, so a block's mean is the parent's exactly when its land's is;
    # a parent sea cell's block is held as it is.
    value = np.where(free | ~parent_land, start, ds._expand(target, factor))
    goal = np.where(coarse_land, target, ds._block_mean(value, factor))
    high = np.full(value.shape, np.inf) if rain is None else np.maximum(rain, 0.0)
    high = np.where(free, high, value)
    low = np.where(free, 0.0, value)
    kept = conserve_within(value, goal, factor, low, high, fixed=~free)
    return np.where(free, np.clip(kept, 0.0, high), start)


def _lake_backwater(lake: np.ndarray, drainage: np.ndarray) -> np.ndarray:
    """Lake cells off the river that runs through each lake.

    A lake floor is flat, and the water crossing it runs in several parallel
    lines to its outlet. Where a lake is not drawn, only the through-flow is:
    the cells carrying at least half of the most any cell of that lake
    carries.
    """
    if not lake.any():
        return np.zeros(lake.shape, dtype=bool)
    try:
        import cv2
    except ImportError:  # pragma: no cover - cv2 ships with the app
        return lake.copy()
    count, labels = cv2.connectedComponents(lake.astype(np.uint8), connectivity=8)
    largest = np.zeros(count)
    np.maximum.at(largest, labels[lake], drainage[lake])
    return lake & (drainage < 0.5 * largest[labels])


def _downscale_biomes(fields, window, cfg, z, land, lake, climate, rain, fine_lat, rng,
                      pan=None, reefs=None, built=None, warp=None):
    """Analogue downscaling of the parent's biomes onto the fine climate.

    Built ground is no cell's analogue: only a built island's own cells
    (``built``) are paved.

    Each fine cell takes a class drawn on its own side of the polar line, as
    the world's classifier and its smoothing do (biomes.on_polar_side): no
    tundra, polar desert or ice where its own warmest month reaches 10 °C,
    and no forest, steppe or desert where none does. The fine relief moves
    the line as it moves the tree line: a valley under a tundra cell can
    reach 10 °C and a ridge in a forest cell fall short of it.

    ``warp`` is the two noise fields that bend the ecotones, when the caller
    draws them (a World map window draws them on the world's lattice,
    world/downscale.py lattice_noise); otherwise they are drawn from ``rng``.
    """
    from .biomes import BIOME_INDEX, biome_lines, on_polar_side

    factor = window["factor"]
    shape = z.shape
    coarse = _take(fields, "biome_id", window, np.int64)
    if coarse is None:
        return np.zeros(shape, dtype=np.int16)
    coarse_temp = _take(fields, "temp_annual", window)
    coarse_rain = _take(fields, "precip_annual", window)
    fine_temp = climate.get("temp_annual")
    rows, cols = coarse.shape
    first_land = BIOME_INDEX["ice_cap"]
    # Classes no fine cell is drawn from: the water's, and Built ground.
    water_classes = {BIOME_INDEX["lake"], BIOME_INDEX["salt_pan"], BIOME_INDEX["built_ground"]}

    # Where each fine cell sits in its parent cell, warped a little by
    # generated noise so an ecotone the climate says nothing about is not a
    # straight line along the parent grid.
    fine_rows, fine_cols = np.indices(shape).astype(float)
    if warp is None:
        warp = (ds._fbm(rng, shape, octaves=3, start=max(rows, cols)),
                ds._fbm(rng, shape, octaves=3, start=max(rows, cols)))
    fine_rows += warp[0] * 0.35 * factor
    fine_cols += warp[1] * 0.35 * factor
    home_row = np.clip((np.arange(shape[0]) // factor), 0, rows - 1)
    home_col = np.clip((np.arange(shape[1]) // factor), 0, cols - 1)
    home_row = np.broadcast_to(home_row[:, None], shape)
    home_col = np.broadcast_to(home_col[None, :], shape)

    warm, cold = climate.get("temp_warmest"), climate.get("temp_coldest")
    # The world's own tundra line (Rules of the world; Köppen's 10 °C).
    lines = biome_lines(cfg)
    polar = None if warm is None else np.asarray(warm) < lines["tundra"]
    best_cost = np.full(shape, np.inf)
    best = np.full(shape, -1, dtype=np.int64)
    # The closest analogue on either side of the polar line: what a fine
    # cell with no class on its own side nearby stands in for.
    any_cost = np.full(shape, np.inf)
    any_best = np.full(shape, -1, dtype=np.int64)
    log_rain = None if rain is None else np.log(np.maximum(rain, 1.0))
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            source_row = np.clip(home_row + dy, 0, rows - 1)
            source_col = np.clip(home_col + dx, 0, cols - 1)
            candidate = coarse[source_row, source_col]
            usable = (candidate >= first_land) & ~np.isin(candidate, list(water_classes))
            centre_row = (source_row + 0.5) * factor
            centre_col = (source_col + 0.5) * factor
            cost = ANALOGUE_DISTANCE_WEIGHT * (
                (fine_rows + 0.5 - centre_row) ** 2 + (fine_cols + 0.5 - centre_col) ** 2) / factor ** 2
            if fine_temp is not None and coarse_temp is not None:
                cost = cost + ((fine_temp - coarse_temp[source_row, source_col])
                               / ANALOGUE_TEMPERATURE_C) ** 2
            if log_rain is not None and coarse_rain is not None:
                cost = cost + ((log_rain - np.log(np.maximum(
                    coarse_rain[source_row, source_col], 1.0))) / ANALOGUE_LOG_RAIN) ** 2
            closer = usable & (cost < any_cost)
            any_cost = np.where(closer, cost, any_cost)
            any_best = np.where(closer, candidate, any_best)
            if polar is not None:
                usable = usable & on_polar_side(candidate, polar)
            better = usable & (cost < best_cost)
            best_cost = np.where(better, cost, best_cost)
            best = np.where(better, candidate, best)
    if polar is not None:
        # Across the line from every class its parent cell and the eight
        # around it draw, a fine cell looks one parent cell further for one
        # drawn on its own side, and failing that takes the class the world
        # draws there for the same kind of ground.
        lost = land & (best < 0) & (any_best >= 0)
        if lost.any():
            wider = _best_excluding(coarse, home_row, home_col, fine_rows, fine_cols, factor,
                                    fine_temp, coarse_temp, log_rain, coarse_rain,
                                    first_land, water_classes, None, polar=polar, reach=2)
            best = np.where(lost, wider, best)
            still = lost & (best < 0)
            best = np.where(still, _polar_counterpart(any_best, polar, cold, lines["boreal"]), best)

    # The tree line is the one boundary the fine relief genuinely resolves.
    treeline = (float(getattr(cfg, "treeline_base_m", 4300.0))
                - float(getattr(cfg, "treeline_fall_m_per_deg", 55.0)) * np.abs(fine_lat))[:, None]
    if warm is not None:
        # A summer too warm for a tree line (biomes.ALPINE_SUMMER_MARGIN_C).
        from .biomes import ALPINE_SUMMER_MARGIN_C
        treeline = np.where(np.asarray(warm) >= lines["tundra"] + ALPINE_SUMMER_MARGIN_C,
                            np.inf, treeline)
    alpine = land & (z > treeline) & (treeline > 300.0)
    below = land & (best == BIOME_INDEX["alpine"]) & (z < treeline - 150.0)
    if below.any():
        # A valley under a parent alpine cell takes the best non-alpine
        # neighbour, when the parent has one there.
        second = _best_excluding(coarse, home_row, home_col, fine_rows, fine_cols, factor,
                                 fine_temp, coarse_temp, log_rain, coarse_rain,
                                 first_land, water_classes, BIOME_INDEX["alpine"], polar=polar)
        best = np.where(below & (second >= 0), second, best)
    best = np.where(alpine, BIOME_INDEX["alpine"], best)
    if warm is not None:
        best = np.where(alpine & (warm < 0.0), BIOME_INDEX["ice_cap"], best)
    parent_block = coarse[home_row, home_col]
    best = np.where(land & (best < 0), np.maximum(parent_block, first_land), best)
    if polar is not None:
        best = np.where(land & ~on_polar_side(best, polar),
                        _polar_counterpart(best, polar, cold, lines["boreal"]), best)

    # Water: the sea by depth, as the world's own classifier does it.
    out = np.where(land, best, BIOME_INDEX["ocean"])
    sea = ~land
    shelf = sea & (z > -float(getattr(cfg, "shelf_sea_depth_m", 220.0)))
    out = np.where(shelf, BIOME_INDEX["shelf"], out)
    if reefs is not None:
        out = np.where(reefs & sea, BIOME_INDEX["reef"], out)
    elif fine_temp is not None:
        reef = shelf & (z > -float(getattr(cfg, "reef_max_depth_m", 70.0))) & (
            fine_temp > float(getattr(cfg, "reef_min_temp_c", 21.0)))
        out = np.where(reef, BIOME_INDEX["reef"], out)
    out = np.where(lake, BIOME_INDEX["lake"], out)
    if pan is not None:
        out = np.where(pan & land & ~lake, BIOME_INDEX["salt_pan"], out)
    if built is not None:
        out = np.where(built & land, BIOME_INDEX["built_ground"], out)
    return out.astype(np.int16)


def _polar_counterpart(biome, polar, coldest=None, boreal_c=None):
    """The class the world's classifier draws for the same kind of ground on
    the other side of the polar line: a desert is a polar desert where no
    month reaches 10 °C and a cold desert where one does; anything else is
    tundra on the polar side and, on the warm side, forest of the zone the
    coldest month puts it in (boreal below ``BOREAL_COLDEST_C``, temperate
    above). Only for a fine cell with no class drawn on its own side within
    two parent cells."""
    from .biomes import BIOME_INDEX, BOREAL_COLDEST_C
    boreal_c = BOREAL_COLDEST_C if boreal_c is None else boreal_c
    dry = np.isin(biome, [BIOME_INDEX[key] for key in ("hot_desert", "cold_desert", "polar_desert")])
    forest = (BIOME_INDEX["taiga"] if coldest is None else
              np.where(np.asarray(coldest) < boreal_c,
                       BIOME_INDEX["taiga"], BIOME_INDEX["temperate_forest"]))
    return np.where(polar,
                    np.where(dry, BIOME_INDEX["polar_desert"], BIOME_INDEX["tundra"]),
                    np.where(dry, BIOME_INDEX["cold_desert"], forest))


def _best_excluding(coarse, home_row, home_col, fine_rows, fine_cols, factor,
                    fine_temp, coarse_temp, log_rain, coarse_rain, first_land,
                    water_classes, excluded, polar=None, reach=1):
    """The closest analogue among the parent cells within ``reach`` of each
    fine cell's own, other than ``excluded`` and, given ``polar``, drawn on
    the fine cell's side of the polar line."""
    from .biomes import on_polar_side
    rows, cols = coarse.shape
    best_cost = np.full(home_row.shape, np.inf)
    best = np.full(home_row.shape, -1, dtype=np.int64)
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            source_row = np.clip(home_row + dy, 0, rows - 1)
            source_col = np.clip(home_col + dx, 0, cols - 1)
            candidate = coarse[source_row, source_col]
            usable = (candidate >= first_land) & ~np.isin(candidate, list(water_classes))
            if excluded is not None:
                usable = usable & (candidate != excluded)
            if polar is not None:
                usable = usable & on_polar_side(candidate, polar)
            cost = ((fine_rows + 0.5 - (source_row + 0.5) * factor) ** 2
                    + (fine_cols + 0.5 - (source_col + 0.5) * factor) ** 2) / factor ** 2
            if fine_temp is not None and coarse_temp is not None:
                cost = cost + ((fine_temp - coarse_temp[source_row, source_col])
                               / ANALOGUE_TEMPERATURE_C) ** 2
            if log_rain is not None and coarse_rain is not None:
                cost = cost + ((log_rain - np.log(np.maximum(
                    coarse_rain[source_row, source_col], 1.0))) / ANALOGUE_LOG_RAIN) ** 2
            better = usable & (cost < best_cost)
            best_cost = np.where(better, cost, best_cost)
            best = np.where(better, candidate, best)
    return best


# ---------------------------------------------------------------------------
# Settlements on the refined ground
# ---------------------------------------------------------------------------

def _site_settlements(settlements, window, z, land, lake, rivers, drainage,
                      dy_km, dx_km, width):
    """Each town on the best ground inside its own parent cell."""
    factor = window["factor"]
    height_f, width_f = z.shape
    placed = {}
    if not settlements:
        return placed
    gy, gx = np.gradient(z)
    slope = np.hypot(gy / (dy_km * 1000.0), gx / (dx_km[:, None] * 1000.0))
    land_slope = slope[land]
    steep = float(np.percentile(land_slope, 90)) if land_slope.size else 1.0
    by_river = _neighbourhood(rivers, np.max)
    by_sea = land & _neighbourhood(~land, np.max)
    biggest = float(np.log1p(drainage[rivers].max())) if rivers.any() else 1.0
    for row in settlements:
        try:
            lat = float(row["lat"])
            lon = float(row["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        local_row = int(math.floor((90.0 - lat) / window["dlat"])) - window["row0"]
        col = int(math.floor((lon + 180.0) / window["dlon"]))
        local_col = (col - window["col0"]) % int(round(360.0 / window["dlon"]))
        if not (0 <= local_row < window["row1"] - window["row0"]
                and 0 <= local_col < window["col1"] - window["col0"]):
            continue
        rows_ = slice(local_row * factor, (local_row + 1) * factor)
        cols_ = slice(local_col * factor, (local_col + 1) * factor)
        ground = land[rows_, cols_] & ~lake[rows_, cols_]
        if not ground.any():
            continue
        block_z = z[rows_, cols_]
        span = max(float(block_z[ground].max() - block_z[ground].min()), 1.0)
        score = (-np.clip(slope[rows_, cols_] / max(steep, 1e-6), 0.0, 3.0)
                 - 0.3 * (block_z - block_z[ground].min()) / span)
        river_here = by_river[rows_, cols_] & ~rivers[rows_, cols_]
        score = score + np.where(river_here, 2.0 + 0.5 * np.log1p(
            _neighbourhood(np.where(rivers, drainage, 0.0), np.max)[rows_, cols_]) / biggest, 0.0)
        if row.get("port"):
            score = score + np.where(by_sea[rows_, cols_], 1.5, 0.0)
        score = np.where(ground, score, -np.inf)
        best = np.unravel_index(int(np.argmax(score)), score.shape)
        fine_row = local_row * factor + best[0]
        fine_col = local_col * factor + best[1]
        new_lat = 90.0 - (window["row0"] + (fine_row + 0.5) / factor) * window["dlat"]
        new_lon = -180.0 + (window["col0"] + (fine_col + 0.5) / factor) * window["dlon"]
        new_lon = ((new_lon + 180.0) % 360.0) - 180.0
        moved = math.hypot((lat - new_lat) * 111.2,
                           (((lon - new_lon + 180.0) % 360.0) - 180.0) * 111.2
                           * math.cos(math.radians(lat)))
        placed[str(row["id"])] = {
            "lat": round(new_lat, 5), "lon": round(new_lon, 5),
            "from_lat": round(lat, 5), "from_lon": round(lon, 5),
            "moved_km": round(moved, 1),
            "by_river": bool(by_river[fine_row, fine_col]),
            "by_sea": bool(by_sea[fine_row, fine_col]),
        }
    return placed
