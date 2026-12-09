"""Carry a map's meaning into the world built on it.

`map_reading` turns a coloured import into a class per cell: forest, desert,
mountains, ice and the rest. This module is where those classes reach the
simulation, in two bounded ways:

* **Relief.** Painted mountains become ridges in the imported heightfield,
  rising toward the middle of the painted range; painted ice sits on
  higher ground. The coastline the author confirmed does not move.
* **Climate steer.** After the climate model has run, rainfall and
  temperature over classed land are blended part of the way toward what the
  class implies -- wet under forest, dry under desert, cold under ice -- with
  the same per-cell factor applied to every season, so the seasonal shape the
  model solved is kept and only its level shifts. Bounds are explicit and
  recorded: rainfall never drops below 0.4x of the solved value nor rises
  more than the steer fraction of the way to what the class implies, and
  temperature never moves by more than ten degrees.

Everything is gated on the class sidecar that the import writes beside the
prepared heightfield. A world without an imported colour map, or with an
import made before this existed, is byte-for-byte what it was.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional

import numpy as np

from .map_reading import CLASS_IDS, CLASSES, class_spec
from .windows_safe import replacing

SIDECAR_SUFFIX = ".classes.npz"
NO_READING = 255
PRECIP_FLOOR_FACTOR = 0.4
#: A dry solve under a painted forest can sit at 50 mm; a ratio ceiling there
#: would keep it a desert. The bound on wetting is the steer itself: never
#: more than PRECIP_STEER of the way to the class target.
PRECIP_CEILING_FACTOR = None
TEMP_LIMIT_C = 10.0
PRECIP_STEER = 0.6
TEMP_STEER = 0.5


# ---------------------------------------------------------------------------
# The sidecar
# ---------------------------------------------------------------------------

def sidecar_path(heightfield_path: str) -> str:
    """The class raster lives beside the prepared heightfield."""
    stem, _ext = os.path.splitext(str(heightfield_path))
    return stem + SIDECAR_SUFFIX


#: How a build treats the class raster, kept in the sidecar beside it:
#: ``keep_heights`` -- the heights came from a height guide, so no range or
#: ice is raised from the colours; ``follow_biomes`` -- the classes came from
#: a biome guide and become the biomes (world/biomes.py follow_painted).
SIDECAR_FLAGS = ("keep_heights", "follow_biomes")


def write_sidecar(path: str, class_index: np.ndarray,
                  class_ids: Optional[Any] = None,
                  flags: Optional[Mapping[str, Any]] = None,
                  biome_author: Optional[np.ndarray] = None) -> str:
    """Write the class raster atomically and return its path.

    ``biome_author`` is the author's painted biome index (255 unpainted).
    It is written only when some cell is painted, so a sidecar with no
    biome paint is the file it always was.
    """
    raster = np.asarray(class_index)
    ids = np.array(list(class_ids or CLASS_IDS), dtype="U16")
    extra = {name: np.uint8(bool((flags or {}).get(name))) for name in SIDECAR_FLAGS
             if (flags or {}).get(name)}
    if biome_author is not None:
        painted = np.asarray(biome_author, dtype=np.uint8)
        if painted.shape == raster.shape and bool((painted != NO_READING).any()):
            extra["biome_author"] = painted
    # Named .npz, or numpy would append it to the temporary name.
    with replacing(path, ".npz") as temporary:
        np.savez_compressed(temporary, class_index=raster.astype(np.uint8), class_ids=ids, **extra)
    return path


def load_sidecar(path: str) -> Optional[Dict[str, Any]]:
    """The class raster and its vocabulary, or None when absent or unreadable."""
    if not path or not os.path.isfile(path):
        return None
    try:
        with np.load(path, allow_pickle=False) as data:
            if "class_index" not in data.files:
                return None
            raster = np.asarray(data["class_index"], dtype=np.uint8)
            ids = [str(v) for v in data["class_ids"]] if "class_ids" in data.files \
                else list(CLASS_IDS)
            flags = {name: bool(data[name]) if name in data.files else False
                     for name in SIDECAR_FLAGS}
            biome_author = (np.asarray(data["biome_author"], dtype=np.uint8)
                            if "biome_author" in data.files else None)
    except (OSError, ValueError):
        return None
    if raster.ndim != 2:
        return None
    loaded = {"class_index": raster, "class_ids": ids, "flags": flags}
    if biome_author is not None and biome_author.shape == raster.shape:
        loaded["biome_author"] = biome_author
    return loaded


def resize_classes(class_index: np.ndarray, width: int, height: int) -> np.ndarray:
    """Nearest-neighbour resample; classes must not blend."""
    raster = np.asarray(class_index, dtype=np.uint8)
    rows = np.clip((np.arange(height) + 0.5) * raster.shape[0] / height, 0,
                   raster.shape[0] - 1).astype(int)
    cols = np.clip((np.arange(width) + 0.5) * raster.shape[1] / width, 0,
                   raster.shape[1] - 1).astype(int)
    return raster[rows][:, cols]


# ---------------------------------------------------------------------------
# From classes to leanings
# ---------------------------------------------------------------------------

def _class_lookup(class_ids) -> Dict[int, Dict[str, Any]]:
    # A Köppen guide's zones lean toward their own warmth and rainfall.
    return {index: class_spec(cid) for index, cid in enumerate(class_ids)}


def _drop_specks(mask: np.ndarray, minimum_neighbours: int = 2) -> np.ndarray:
    """Keep cells of the mask with at least this many masked neighbours (8-way, wrapping in x)."""
    mask = np.asarray(mask, dtype=bool)
    count = np.zeros(mask.shape, dtype=np.int16)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            shifted = np.roll(mask, dx, axis=1)
            if dy:
                shifted = np.roll(shifted, dy, axis=0)
                if dy > 0:
                    shifted[:dy, :] = False
                else:
                    shifted[dy:, :] = False
            count += shifted
    return mask & (count >= int(minimum_neighbours))


def intent_fields(class_index: np.ndarray, land: np.ndarray, grid,
                  class_ids=None) -> Dict[str, Any]:
    """Grid-sized leanings from a grid-sized class raster.

    ``moisture`` and ``temperature`` are 0..1 with NaN where the map has no
    opinion; ``confidence`` is how much of a cell's neighbourhood carried an
    opinion after smoothing, so a lone pixel steers little and a painted
    region steers fully. ``ridge`` and ``ice`` are the painted relief masks.
    """
    raster = np.asarray(class_index, dtype=np.uint8)
    land = np.asarray(land, dtype=bool)
    lookup = _class_lookup(class_ids or CLASS_IDS)
    moisture = np.full(raster.shape, np.nan, dtype=np.float64)
    temperature = np.full(raster.shape, np.nan, dtype=np.float64)
    ridge = np.zeros(raster.shape, dtype=bool)
    ice = np.zeros(raster.shape, dtype=bool)
    for index, spec in lookup.items():
        mask = (raster == index) & land
        if not mask.any():
            continue
        if spec["moisture"] is not None:
            moisture[mask] = spec["moisture"]
        if spec["temperature"] is not None:
            temperature[mask] = spec["temperature"]
        if spec["relief"] == "ridge":
            ridge[mask] = True
        if spec["relief"] == "high":
            ice[mask] = True

    def soften(values: np.ndarray):
        weight = (~np.isnan(values)).astype(np.float64)
        filled = np.where(weight > 0, values, 0.0)
        num = grid.smooth(filled * weight, passes=3, weight=0.5)
        den = grid.smooth(weight, passes=3, weight=0.5)
        out = np.where(den > 1e-6, num / np.maximum(den, 1e-6), np.nan)
        confidence = np.clip(den, 0.0, 1.0)
        out = np.where(confidence < 0.05, np.nan, out)
        return out, confidence

    moisture_s, moisture_c = soften(moisture)
    temperature_s, temperature_c = soften(temperature)
    share = float(land.sum() and (~np.isnan(moisture) & land).sum() / land.sum())
    # Classed dry land that is neither range, ice nor marsh: a colour map has
    # no relief of its own there, and perfectly flat wet lowland reads as
    # bog, so it gets a little undulation to drain.
    # Unclassed land is included: left at the imported base while its
    # neighbours rise, it was the hollow every lake pooled in.
    lowland = land.copy()
    for index, spec in lookup.items():
        if spec["water"] or spec["relief"] in ("ridge", "high", "low"):
            lowland &= raster != index
    # A lone range cell is a stamp's edge or a stray pixel, not a range:
    # it would rise 350 m on its own and read as a pillar.
    ridge = _drop_specks(ridge, minimum_neighbours=2)
    lakes = np.zeros(raster.shape, dtype=bool)
    for index, spec in lookup.items():
        if spec["water"]:
            lakes |= (raster == index) & land
    # A lone water cell is a drawn river or a stray pixel, not a lake.
    lakes = _drop_specks(lakes, minimum_neighbours=3)
    return {
        "moisture": moisture_s, "moisture_confidence": moisture_c,
        "temperature": temperature_s, "temperature_confidence": temperature_c,
        "ridge": ridge, "ice": ice, "lowland": lowland, "lakes": lakes,
        "classed_land_share": round(share, 4),
    }


# ---------------------------------------------------------------------------
# Relief
# ---------------------------------------------------------------------------

def _components(mask: np.ndarray):
    """Yield (rows, cols) of each 8-connected component of the mask, wrapping in x."""
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    seen = np.zeros(mask.shape, dtype=bool)
    ys, xs = np.nonzero(mask)
    for start_y, start_x in zip(ys, xs):
        if seen[start_y, start_x]:
            continue
        seen[start_y, start_x] = True
        stack = [(int(start_y), int(start_x))]
        rows, cols = [], []
        while stack:
            y, x = stack.pop()
            rows.append(y)
            cols.append(x)
            for dy in (-1, 0, 1):
                ny = y + dy
                if ny < 0 or ny >= height:
                    continue
                for dx in (-1, 0, 1):
                    nx = (x + dx) % width
                    if (dy or dx) and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        yield np.asarray(rows), np.asarray(cols)


def drain_surface(elevation: np.ndarray, land: np.ndarray, *,
                  within: Optional[np.ndarray] = None,
                  lakes: Optional[np.ndarray] = None,
                  lake_depth_m: float = 70.0,
                  shallow_m: float = 8.0,
                  step_m: float = 0.02) -> Dict[str, Any]:
    """Let every basin on a synthetic surface drain to the sea, in place.

    A surface built from a map's colours has hollows the author never drew:
    a valley the ramp reads as low with a range raised around it, the ground
    between two stamped symbols, a brown tint inside a green one. Left alone,
    hydrology fills each one and a quarter of the continent drowns.

    A priority flood from the sea finds every hollow and how it would spill.
    Shallow ones (under ``shallow_m``) are simply raised to their spill
    level, tilted a step per cell so they drain. Deep ones are *breached*
    rather than filled: from each pit the flood's own path back toward the
    sea is followed to the first ground lower than the pit, and that path
    is cut down to a steady descent. A valley the author ringed with
    mountains keeps its floor and gains the gorge its river leaves by,
    instead of becoming a plateau at the height of the pass with rivers
    running in parallel lines across it. Hollows the author *did* draw --
    the ``lakes`` mask, the map's water class inside the land -- are kept,
    sunk a lake's depth below their own floor so hydrology finds them as
    lakes. Nothing outside ``within`` moves.
    """
    import heapq
    elevation = np.asarray(elevation)
    land = np.asarray(land, dtype=bool)
    scope = land & (np.asarray(within, dtype=bool) if within is not None else True)
    height, width = elevation.shape
    surface = elevation.astype(np.float64)
    lake_mask = (np.asarray(lakes, dtype=bool) & scope) if lakes is not None else np.zeros(scope.shape, dtype=bool)
    neighbours = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    report: Dict[str, Any] = {}

    def flood(base: np.ndarray):
        """Spill level and flood parent of every land cell, from the sea.

        Land outside the scope is crossed but never moved, so a hollow whose
        only way out climbs over it is raised to that spill, not breached.
        """
        filled = base.copy()
        parent = np.full(base.shape, -1, dtype=np.int64)
        done = ~land
        sea = done.copy()   # frozen: seeds must not seed their own neighbours
        heap = []
        for dy, dx in neighbours:
            shifted = np.roll(sea, (dy, dx), axis=(0, 1))
            if dy == 1:
                shifted[0, :] = False
            elif dy == -1:
                shifted[-1, :] = False
            for y, x in zip(*np.nonzero(land & shifted)):
                if not done[y, x]:
                    done[y, x] = True
                    heapq.heappush(heap, (filled[y, x], int(y), int(x)))
        while heap:
            level, y, x = heapq.heappop(heap)
            for dy, dx in neighbours:
                ny, nx = y + dy, (x + dx) % width
                if ny < 0 or ny >= height or done[ny, nx]:
                    continue
                done[ny, nx] = True
                parent[ny, nx] = y * width + x
                if filled[ny, nx] <= level:
                    filled[ny, nx] = level + step_m
                heapq.heappush(heap, (filled[ny, nx], ny, nx))
        return filled, parent

    filled, parent = flood(surface)
    depth = np.where(scope, filled - surface, 0.0)
    breached = 0
    channels = 0
    # One gorge per hollow. Each pass finds the deep hollows, breaches each
    # from its lowest cell along the flood's path to the first ground below
    # it, and floods again: the rest of that hollow now drains through the
    # gorge, its own floor kept. Carving from every low cell instead would
    # cut a comb of parallel channels and rivers would run in lines.
    for _pass in range(8):
        deep = scope & (depth > shallow_m) & ~lake_mask
        if not deep.any():
            break
        carved_any = False
        for cells in _components(deep):
            ys, xs = cells
            lowest = int(np.argmin(surface[ys, xs]))
            y, x = int(ys[lowest]), int(xs[lowest])
            pit_level = float(surface[y, x])
            path = [(y, x)]
            cursor = parent[y, x]
            leaves_scope = False
            while cursor >= 0:
                cy, cx = divmod(int(cursor), width)
                if not scope[cy, cx]:
                    leaves_scope = True
                    break
                path.append((cy, cx))
                if surface[cy, cx] < pit_level:
                    break
                cursor = parent[cy, cx]
            if len(path) < 2 or leaves_scope:
                continue
            end_y, end_x = path[-1]
            end_level = min(float(surface[end_y, end_x]), pit_level - 0.5)
            steps = len(path) - 1
            for index, (py, px) in enumerate(path[1:], 1):
                target = pit_level - (pit_level - end_level) * index / steps
                if surface[py, px] > target:
                    surface[py, px] = target
                    breached += 1
            channels += 1
            carved_any = True
        if not carved_any:
            break
        filled, parent = flood(surface)
        depth = np.where(scope, filled - surface, 0.0)
    # What is left is shallow: raise it to its tilted spill level.
    shallow = scope & (depth > 0) & ~lake_mask
    raised = int(shallow.sum())
    surface = np.where(shallow, filled, surface)
    report.update({"gorges": int(channels), "breached_cells": int(breached), "raised_cells": raised,
                   "raised_max_m": round(float(depth[shallow].max()), 1) if raised else 0.0})
    if lake_mask.any():
        floor = float(surface[lake_mask].min())
        surface = np.where(lake_mask, np.maximum(floor - float(lake_depth_m), 1.0), surface)
        report["lake_cells"] = int(lake_mask.sum())
    elevation[...] = np.where(scope, surface, elevation).astype(elevation.dtype)
    return report


def apply_relief(elevation: np.ndarray, land: np.ndarray, ridge: np.ndarray,
                 ice: np.ndarray, grid, *, seed: int = 1,
                 ridge_height_m: float = 2000.0,
                 ice_height_m: float = 320.0,
                 lowland: Optional[np.ndarray] = None,
                 texture_m: float = 160.0,
                 drain: bool = False,
                 lakes: Optional[np.ndarray] = None,
                 within: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Raise painted ranges and ice on the imported surface, in place.

    Ridges rise toward the middle of the painted range (distance to its edge,
    normalised per map), with a little noise for peaks and passes, and never
    below the ground already there. Nothing outside the painted masks moves,
    so the confirmed coastline stays exactly where it was.
    """
    from .sphere import jump_flood_distance
    elevation = np.asarray(elevation)
    land = np.asarray(land, dtype=bool)
    ridge = np.asarray(ridge, dtype=bool) & land
    ice = np.asarray(ice, dtype=bool) & land
    lowland = (np.asarray(lowland, dtype=bool) & land & ~ridge & ~ice
               if lowland is not None else np.zeros(land.shape, dtype=bool))
    report: Dict[str, Any] = {"ridge_cells": int(ridge.sum()), "ice_cells": int(ice.sum()),
                              "textured_cells": int(lowland.sum())}
    if not ridge.any() and not ice.any() and not lowland.any():
        if drain:
            report["drainage"] = drain_surface(elevation, land, within=within, lakes=lakes)
        return report
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    noise = grid.smooth(rng.normal(0.0, 1.0, elevation.shape), passes=4, weight=0.5)
    span = float(noise.std()) or 1.0
    noise = np.clip(0.5 + noise / (4.0 * span), 0.0, 1.0)

    def inward(mask: np.ndarray) -> np.ndarray:
        distance, _label = jump_flood_distance(grid, ~mask)
        inside = np.where(mask, distance, 0.0)
        reach = float(np.percentile(inside[mask], 92)) if mask.any() else 1.0
        return np.clip(inside / max(reach, 1e-6), 0.0, 1.0)

    if lowland.any():
        # A gentle dome rising away from the coast, with a little grain on
        # top: water drains outward instead of pooling in random hollows,
        # which is what pure noise made of a painted forest -- a lake field.
        dome = inward(land)
        fine = grid.smooth(rng.normal(0.0, 1.0, elevation.shape), passes=2, weight=0.5)
        fine = fine / (float(fine.std()) or 1.0)
        undulation = texture_m * (0.35 + 1.3 * np.sqrt(dome)) + fine * texture_m * 0.15
        low = lowland & (elevation < 700.0)
        textured = np.where(low, np.maximum(elevation + undulation, 6.0), elevation)
        report["texture_m"] = float(texture_m)
        elevation[...] = textured

    if ridge.any():
        core = inward(ridge)
        lift = (350.0 + ridge_height_m * np.sqrt(core)) * (0.7 + 0.6 * noise)
        base = np.maximum(elevation, 120.0)
        raised = np.where(ridge, np.maximum(elevation, base + lift), elevation)
        report["ridge_added_max_m"] = round(float((raised - elevation)[ridge].max()), 1)
        elevation[...] = raised
    if ice.any():
        core = inward(ice)
        lift = ice_height_m * (0.4 + 0.6 * core)
        base = np.maximum(elevation, 40.0)
        raised = np.where(ice, np.maximum(elevation, base + lift), elevation)
        report["ice_added_max_m"] = round(float((raised - elevation)[ice].max()), 1)
        elevation[...] = raised
    if drain:
        report["drainage"] = drain_surface(elevation, land, within=within, lakes=lakes)
    return report


# ---------------------------------------------------------------------------
# Climate steer
# ---------------------------------------------------------------------------

def moisture_target_mm(moisture: np.ndarray) -> np.ndarray:
    """What a moisture leaning asks for in annual rainfall, in millimetres."""
    m = np.clip(np.asarray(moisture, dtype=np.float64), 0.0, 1.0)
    return 150.0 + np.power(m, 1.5) * 1800.0


def temperature_target_c(temperature: np.ndarray) -> np.ndarray:
    """What a temperature leaning asks for as annual mean, in Celsius."""
    t = np.clip(np.asarray(temperature, dtype=np.float64), 0.0, 1.0)
    return -12.0 + t * 40.0


def temperature_shift(base_temp, fields: Mapping[str, Any], land: np.ndarray,
                      *, temp_steer: float = TEMP_STEER):
    """The shift `apply_climate_intent` gives each cell's temperatures.

    Returns ``(delta, steered)``: degrees per cell, and where an intent had
    an opinion.

    ``fields`` may carry ``temperature_cooling_c``: the cooling a cell needs
    to reach an aim of its own (NaN where there is none). A placed cold zone
    uses it to bring its winters under Köppen's line where the ten-degree
    pull cannot (`world.climate_zones.cooling_targets`); such a cell takes
    the colder of the two and is never warmed. A map's painted classes
    never carry it.
    """
    land = np.asarray(land, dtype=bool)
    temperature = np.asarray(fields["temperature"], dtype=np.float64)
    t_conf = np.asarray(fields["temperature_confidence"], dtype=np.float64)
    base_temp = np.asarray(base_temp, dtype=np.float64)
    has_t = ~np.isnan(temperature) & land
    delta = np.zeros(base_temp.shape, dtype=np.float64)
    if has_t.any():
        target_t = temperature_target_c(np.where(has_t, temperature, 0.5))
        raw_delta = (target_t - base_temp) * temp_steer * t_conf
        delta = np.where(has_t, np.clip(raw_delta, -TEMP_LIMIT_C, TEMP_LIMIT_C), 0.0)
        cooling = fields.get("temperature_cooling_c")
        if cooling is not None:
            cooling = np.asarray(cooling, dtype=np.float64)
            aimed = has_t & ~np.isnan(cooling)
            delta = np.where(aimed, np.minimum(np.minimum(delta, 0.0),
                                               np.where(aimed, cooling, 0.0)), delta)
    return delta, has_t


def apply_climate_intent(climate, fields: Mapping[str, Any], land: np.ndarray,
                         *, precip_steer: float = PRECIP_STEER,
                         temp_steer: float = TEMP_STEER,
                         precip_floor: float = PRECIP_FLOOR_FACTOR) -> Dict[str, Any]:
    """Blend the solved climate part of the way toward the map's classes.

    One factor per cell scales every rainfall field; one delta per cell shifts
    every temperature field. Both fall to nothing where the map had no
    opinion. Returns what was done, in numbers the dossier can print.

    ``fields`` may carry ``precip_target_mm``: rainfall a cell aims at in
    place of what its moisture leaning implies (NaN where the leaning
    stands). A placed desert uses it to aim under Köppen's dryness line
    where it lies (`world.climate_zones`); a map's painted classes never do.
    An aimed cell is pulled toward its aim in ratio rather than in
    millimetres, so wet ground dries as surely as dry ground does: a linear
    pull keeps a tenth of the solve at a zone's core and more on its soft
    edge, which on cold, wet ground was still steppe.
    """
    land = np.asarray(land, dtype=bool)
    moisture = np.asarray(fields["moisture"], dtype=np.float64)
    m_conf = np.asarray(fields["moisture_confidence"], dtype=np.float64)

    annual = np.asarray(climate.precip_annual, dtype=np.float64)
    has_m = ~np.isnan(moisture) & land
    factor = np.ones(annual.shape, dtype=np.float64)
    if has_m.any():
        target = moisture_target_mm(np.where(has_m, moisture, 0.5))
        aimed = fields.get("precip_target_mm")
        if aimed is not None:
            aimed = np.asarray(aimed, dtype=np.float64)
            target = np.where(np.isnan(aimed), target, aimed)
        blended = annual + (target - annual) * precip_steer * m_conf
        if aimed is not None:
            # Bone-dry ground has no ratio to scale and keeps the linear pull.
            by_ratio = has_m & ~np.isnan(aimed) & (annual > 1e-6)
            ratio = np.maximum(target, 0.0) / np.maximum(annual, 1e-6)
            blended = np.where(by_ratio, annual * np.power(ratio, precip_steer * m_conf),
                               blended)
        raw = np.where(annual > 1e-6, blended / np.maximum(annual, 1e-6),
                       np.where(blended > 0, 1e6, 1.0))
        factor = np.where(has_m, np.maximum(raw, precip_floor), 1.0)
        # Where the solve was bone dry the ratio is meaningless; write the
        # blended value itself by scaling from a small floor.
        dry = has_m & (annual <= 1e-6)
        if dry.any():
            annual = np.where(dry, 1e-6, annual)
            factor = np.where(dry, np.maximum(blended, 0.0) / 1e-6, factor)
        # Rain over the sea is the model's; the seam between steered land and
        # its coast should not be a step.
        factor = np.where(land, factor, 1.0)

    delta, has_t = temperature_shift(climate.temp_annual, fields, land,
                                     temp_steer=temp_steer)

    changed_precip = bool(np.any(factor != 1.0))
    changed_temp = bool(np.any(delta != 0.0))
    if changed_precip:
        for name in ("precip_annual", "precip_wettest", "precip_driest",
                     "precip_warm_season", "precip_cold_season",
                     "precip_cold_half", "precip_warm_half",
                     "precip_ocean_source_mm", "precip_recycled_source_mm",
                     "precip_unresolved_source_mm"):
            value = getattr(climate, name, None)
            if isinstance(value, np.ndarray) and value.shape == factor.shape:
                setattr(climate, name, (value * factor).astype(value.dtype, copy=False))
        for season in (vars(climate).get("seasons") or {}).values():
            for key in ("precip_mm", "precip_raw", "precip_source_raw"):
                value = season.get(key)
                if isinstance(value, np.ndarray) and value.shape == factor.shape:
                    season[key] = (value * factor).astype(value.dtype, copy=False)
    if changed_temp:
        for name in ("temp_annual", "temp_warmest", "temp_coldest"):
            value = getattr(climate, name, None)
            if isinstance(value, np.ndarray) and value.shape == delta.shape:
                setattr(climate, name, (value + delta).astype(value.dtype, copy=False))
        for season in (vars(climate).get("seasons") or {}).values():
            value = season.get("temperature")
            if isinstance(value, np.ndarray) and value.shape == delta.shape:
                season["temperature"] = (value + delta).astype(value.dtype, copy=False)

    steered = has_m | has_t
    # Ratios are only meaningful where something fell to begin with.
    measured = has_m & (annual >= 5.0)
    return {
        "applied": bool(changed_precip or changed_temp),
        "steered_land_share": round(float(steered[land].mean()) if land.any() else 0.0, 4),
        "rainfall_factor_range": [round(float(factor[measured].min()), 3),
                                  round(float(factor[measured].max()), 3)] if measured.any() else None,
        "rainfall_factor_mean": round(float(factor[measured].mean()), 3) if measured.any() else None,
        "temperature_shift_range_c": [round(float(delta[has_t].min()), 2),
                                      round(float(delta[has_t].max()), 2)] if has_t.any() else None,
        "rainfall_change_mm_range": [
            round(float(((annual * factor) - annual)[has_m].min()), 1),
            round(float(((annual * factor) - annual)[has_m].max()), 1)] if has_m.any() else None,
        "bounds": {
            "rainfall_floor_factor": precip_floor,
            "rainfall_ceiling": "never more than the steer fraction of the way to the class target",
            "temperature_shift_c": TEMP_LIMIT_C,
            "rainfall_steer": precip_steer,
            "temperature_steer": temp_steer,
        },
        "note": ("Rainfall and temperature over classed land were blended part "
                 "of the way toward what the map's classes imply, with one "
                 "factor per cell applied to every season. Unclassed land and "
                 "the sea are the model's own."),
    }


def apply_configured_climate_intent(climate, tectonics, land, cfg):
    """Use the same author-selected class strength on every simulation path."""
    strength = float(cfg.terrain_class_steer)
    report = apply_climate_intent(climate, {
        "moisture": tectonics.map_moisture_intent,
        "moisture_confidence": tectonics.map_moisture_confidence,
        "temperature": tectonics.map_temperature_intent,
        "temperature_confidence": tectonics.map_temperature_confidence,
    }, land, precip_steer=min(0.95, PRECIP_STEER * strength),
        temp_steer=min(0.95, TEMP_STEER * strength))
    report["class_steer"] = strength
    return report
