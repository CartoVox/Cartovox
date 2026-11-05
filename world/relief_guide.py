"""A drawing read as a guide: its shape kept, its ground made natural.

An author who draws a world has two readings to choose from today. "Keep my
elevations" reads every grey of the drawing as a height, so the brush's round
dabs and straight strokes stand on the finished world exactly as painted.
"Generate" keeps only the coastline and raises the tectonic seed's own relief
inside it, wherever the seed put its ranges. Neither is what most drawings
mean: *a range about here, a high plateau there, a basin in the middle* --
where the ground is high and low and how much, not the exact shape of each
stroke.

This module is the middle reading. It keeps the drawing at landform scale and
lets CartoVox make the ground below that scale:

* **Shape.** The drawn heights are low-passed inside each side of the coast,
  so where the author put highlands, ranges, basins and plains -- and how
  high each stands against the others -- survives, while the brush's marks
  do not. How closely to follow (``terrain_guide_strength``) sets how fine a
  shape survives and how much of the seed's own relief is mixed in.
* **Grain.** Real ranges are combs of parallel ridges along their strike. The
  crests of the low-passed drawing are found and the generator's own range
  comb (world/tectonics.py ``_range_comb``) is laid across them, so the
  ridges run along the ranges the author drew rather than wherever noise
  puts them; the upland is then dissected and textured the way the
  generator dissects its own orogens.
* **Ground.** The seed's own relief is laid over it: all of its hills,
  valleys and lesser ranges, and only part of its broader lie of the land,
  so a plain painted in one tone rolls and the drawing keeps the broad shape.
* **Heights.** The result is a tone field in the drawing's own units, placed
  by the import's calibration on a real planet's height curve, as relief
  borrowed for a coastline mask is: what stands above what is the drawing's,
  how many metres that is is a planet's (world/hypsometry.py).

Glaciation, river erosion and drainage repair then run on it as on any import.
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

import numpy as np

from .sphere import Noise3D, jump_flood_distance, smoothstep

#: What ``terrain_guide_strength`` means at each end. Loosely, the drawing is
#: followed at the scale of a large region and a share of the seed's own
#: relief is mixed in; closely, it is followed down to a single range and the
#: seed only adds grain.
LOOSE_LENGTH_KM = 520.0
CLOSE_LENGTH_KM = 150.0
LOOSE_GENERATED_SHARE = 0.45
#: The sea floor keeps some of the seed's ridges and trenches however closely
#: the drawing is followed: a painted sea has nothing at that scale.
SEA_GENERATED_FLOOR = 0.2
#: Ground below this share of the drawn land's own relief is plain, and only
#: ground above it raises ranges and is dissected.
PLAIN_PERCENTILE = 40.0
#: A crest of the drawing is a ridge standing at least this share of the way
#: from the plain to the highest drawn ground.
CREST_FLOOR = 0.22
#: How sharply ground must bend across a crest for it to count as a range:
#: a range of the drawing's full relief this many times as wide as the scale
#: it is followed at still does. A canvas brush is several hundred km wide,
#: so drawn ranges are mostly wider than that scale.
CREST_WIDTH = 4.0
#: Crests are read off the shape smoothed this much further, and never over
#: less than this many km: closely followed, a brushed range keeps its flat
#: top, and only a rounder copy of it bends across its crest.
CREST_ROUNDING = 1.5
CREST_MIN_KM = 400.0
#: Fine texture everywhere on land, as a share of the drawn relief: more on
#: high ground, never none.
FINE_SHARE = 0.01
#: How far along-strike variation may raise or lower a stretch of a drawn
#: range, loosely followed (half as far closely).
FABRIC_SHARE = 0.35
#: The seed's own relief laid over the drawing however closely it is
#: followed, as a share of the drawn relief: the rolling hills and valleys
#: a plain painted in one tone does not have.
ROLLING_SHARE = 0.3
#: The seed supplies the scales finer than this multiple of the scale the
#: drawing is followed at; the drawing keeps every broader one.
SEED_CROSSOVER = 2.0
#: How much of the seed's relief broader than that is kept.
SEED_BROAD_KEEP = 0.4
#: The dissection's first octave, as a share of the generator's frequency.
DISSECTION_OCTAVE = 0.45
#: The range comb at half the generator's depth, and never closer than this
#: many cells. A drawn range is a large share of the land it stands on, and
#: the generator's own comb across it, four cells apart, banded the alpine
#: and montane belts into one-cell biome speckle (measured: twice the
#: isolated elevation-band cells of a generated world on a drawn island).
COMB_SHARE = 0.5
COMB_CELLS = 7.0
#: How far inland a shore ramps up from sea level, as a share of the grid
#: width, and how much of the guided height the shore itself keeps.
SHORE_WIDTH_SHARE = 1.0 / 360.0
SHORE_KEEP = 0.3


def length_km(strength: float) -> float:
    """The landform scale a guide is followed at, in km."""
    s = float(np.clip(strength, 0.0, 1.0))
    return LOOSE_LENGTH_KM + (CLOSE_LENGTH_KM - LOOSE_LENGTH_KM) * s


def generated_share(strength: float, floor: float = 0.0) -> float:
    """How much of the seed's own relief is mixed into the guided shape."""
    s = float(np.clip(strength, 0.0, 1.0))
    return float(floor + (LOOSE_GENERATED_SHARE - floor * 0.5) * (1.0 - s))


def _low_pass(grid, values: np.ndarray, mask: np.ndarray, km: float) -> np.ndarray:
    """``values`` smoothed to ``km`` inside ``mask`` alone (normalised blur).

    Each side of the coast is smoothed on its own cells, so the sea never
    drags a shore down and a range never spills into the shelf beside it.
    """
    mask_f = np.asarray(mask, dtype=np.float64)
    top = grid.smooth_km(np.where(mask, values, 0.0), km)
    bottom = grid.smooth_km(mask_f, km)
    smooth = np.divide(top, bottom, out=np.zeros_like(top), where=bottom > 1e-6)
    return np.where(mask, smooth, values)


def _ranked(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Every cell of ``mask`` by its rank there, 0..1."""
    out = np.zeros(values.shape, dtype=np.float64)
    sample = values[mask]
    if sample.size == 0:
        return out
    order = np.argsort(sample, kind="stable")
    ranks = np.empty(sample.size, dtype=np.float64)
    ranks[order] = np.linspace(0.0, 1.0, sample.size)
    out[mask] = ranks
    return out


def _matched(source: np.ndarray, target: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """``source`` re-valued so its cells in ``mask`` hold ``target``'s distribution."""
    out = np.array(target, dtype=np.float64, copy=True)
    if not mask.any():
        return out
    ranks = _ranked(source, mask)[mask]
    levels = np.sort(np.asarray(target, dtype=np.float64)[mask])
    out[mask] = np.interp(ranks, np.linspace(0.0, 1.0, levels.size), levels)
    return out


def _crests(grid, field: np.ndarray, where: np.ndarray, bend: float) -> np.ndarray:
    """Cells on the crest line of a drawn range.

    A crest is the highest cell across a *linear* ridge: the field curves
    down sharply in one direction (by more than ``bend``, per km squared)
    and much less along the other, and the cell stands above both of its
    neighbours in the sharp direction. A dome or a plateau curves alike
    every way, so it has no crest: a comb laid around a dome is a target of
    rings, which no range on any planet looks like.
    """
    def shifted(dx, dy):
        out = field
        if dy:
            out = grid.roll_y(out, dy)
        if dx:
            out = grid.roll_x(out, dx)
        return out

    ex, wx = shifted(-1, 0), shifted(1, 0)
    north, south = shifted(0, 1), shifted(0, -1)
    dx_km, dy_km = grid.dlon_km, grid.dlat_km
    fxx = (ex - 2.0 * field + wx) / (dx_km * dx_km)
    fyy = (north - 2.0 * field + south) / (dy_km * dy_km)
    fxy = (shifted(-1, 1) - shifted(-1, -1) - shifted(1, 1) + shifted(1, -1)) \
        / (4.0 * dx_km * dy_km)
    mean = 0.5 * (fxx + fyy)
    spread = np.sqrt((0.5 * (fxx - fyy)) ** 2 + fxy * fxy)
    sharp, gentle = mean - spread, mean + spread
    linear = (sharp < -float(bend)) & (gentle > 0.35 * sharp)
    # The sharp direction, as the nearest of the four grid axes.
    angle = 0.5 * np.arctan2(2.0 * fxy, fxx - fyy) + 0.5 * np.pi
    axis = np.mod(np.rint(angle / (0.25 * np.pi)), 4).astype(np.int8)
    crest = np.zeros(field.shape, dtype=bool)
    for index, (dx, dy) in enumerate(((1, 0), (1, 1), (0, 1), (-1, 1))):
        ahead, behind = shifted(-dx, dy), shifted(dx, -dy)
        crest |= (axis == index) & (field >= ahead) & (field >= behind)
    return crest & linear & where


def _comb(grid, noise: Noise3D, distance_km: np.ndarray, seed: np.ndarray,
          spacing_km: float, share: float) -> np.ndarray:
    """The generator's parallel-range comb across a drawn crest.

    The same profile, wander, stretch and along-strike rise and fall as
    ``Tectonics._range_comb``, each read at the crest cell a point belongs to
    and carried across the strike, so every ridge it raises runs parallel to
    the range the author drew. A multiplier centred on one.
    """
    flat_seed = np.maximum(np.asarray(seed).reshape(-1), 0)

    def carry(field):
        return grid.smooth(np.asarray(field).reshape(-1)[flat_seed].reshape(field.shape),
                           passes=2, weight=0.5)

    wander = carry(noise.fbm(grid.xyz, 4, 24.0, 2.05, 0.55, offset=227.0)) * spacing_km * 2.1
    stretch = 0.70 + 0.60 * (0.5 + 0.5 * carry(
        noise.fbm(grid.xyz, 3, 11.0, 2.0, 0.5, offset=240.0)))
    phase = (distance_km + wander) / np.maximum(spacing_km * stretch, 1.0)
    comb = np.abs(np.cos(np.pi * phase)) ** 1.45
    along = 0.40 + 0.60 * smoothstep(0.22, 0.78, 0.5 + 0.5 * carry(
        noise.fbm(grid.xyz, 3, 17.0, 2.0, 0.5, offset=256.0)))
    comb = (comb - float(np.mean(comb))) / max(float(np.std(comb)), 1e-6)
    return np.clip(1.0 + float(share) * along * comb * 0.72, 0.10, 2.1)


def guided_land(cfg, grid, relief: np.ndarray, land: np.ndarray,
                reference: np.ndarray, strength: float
                ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Guided land relief in the drawing's own units (0 at the shore).

    ``relief`` is the drawn height above the water line, 0..1 of the tone
    range above it; ``reference`` the seed's own generated elevation on the
    same grid. Returns the guided relief on land (unchanged elsewhere) and a
    record of how it was made.
    """
    from .tectonics import CELLS_PER_LANDFORM
    from .terrain_import import coast_distance_cells
    land = np.asarray(land, dtype=bool)
    relief = np.asarray(relief, dtype=np.float64)
    km = length_km(strength)
    # The drawing at landform scale: what the author meant, without the
    # brush. Ranges are read off this, never off the seed's relief.
    shape = _low_pass(grid, relief, land, km)
    sample = shape[land]
    plain = float(np.percentile(sample, PLAIN_PERCENTILE))
    top = float(np.percentile(sample, 99.5))
    span = max(top - plain, float(np.ptp(sample)) * 0.25, 1e-6)
    lifted = np.clip((shape - plain) / span, 0.0, None)
    upland = smoothstep(0.08, 0.6, np.clip(lifted, 0.0, 1.0)) * land
    excess = np.maximum(shape - plain, 0.0)
    noise = Noise3D(int(cfg.seed) + 307)

    # Which stretch of a drawn range stands highest, at the generator's own
    # thousand-kilometre wavelength; loosely followed, more of it.
    fabric = 0.5 + 0.5 * noise.ridged(grid.xyz, 4, 6.0, 2.05, 0.5, offset=13.1)
    swing = FABRIC_SHARE * (1.0 - 0.5 * float(np.clip(strength, 0.0, 1.0)))
    excess = excess * (1.0 - swing + swing * 2.0 * fabric)

    # Ranges along the drawn crests, found on a rounder copy of the shape: a
    # range brushed up to the top of the canvas's scale has a flat top, which
    # bends nowhere, and is still a range.
    cell_km = np.pi * float(grid.radius_km) / max(int(grid.h), 1)
    spacing = max(float(cfg.range_spacing_km), COMB_CELLS * cell_km)
    crest_km = max(CREST_ROUNDING * km, spacing, CREST_MIN_KM)
    rounded = _low_pass(grid, shape, land, crest_km)
    crest = _crests(grid, rounded, land & (lifted >= CREST_FLOOR),
                    span / (CREST_WIDTH * crest_km) ** 2)
    share = float(np.clip(cfg.range_relief_share, 0.0, 0.9)) * COMB_SHARE
    if crest.any():
        distance, nearest = jump_flood_distance(grid, crest)
        comb = _comb(grid, noise, distance, nearest, spacing, share)
        # The comb belongs to the range, not to everything high: away from
        # a crest it fades over the width of the drawn range.
        belt = max(km, 2.0 * spacing)
        comb = 1.0 + (comb - 1.0) * np.exp(-(distance / belt) ** 2)
    else:
        comb = np.ones(shape.shape)
    height = np.minimum(shape, plain) + excess * comb

    # Dissection: the generator's own upland carve, at its own wavelength,
    # as deep against the ground's height as the generator cuts its orogens,
    # and weighted to build crests rather than dig closed hollows.
    # Started an octave coarser than the generator's: ground the drawing
    # leaves flat on top (a plateau) is ranked by this carve alone, and at
    # the finest drawable wavelength that ranking reads as speckle.
    drawable = 2.0 * grid.h / (np.pi * CELLS_PER_LANDFORM)
    scale = min(float(cfg.dissection_scale), drawable) * DISSECTION_OCTAVE
    octaves, f = 1, scale
    while octaves < 3 and f * 2.1 <= max(drawable, scale):
        f *= 2.1
        octaves += 1
    grain = noise.ridged(grid.xyz, octaves, scale, 2.1, 0.55, offset=163.7)
    carve = np.clip((1.0 - grain) * 0.5, 0.0, 1.0)
    carve = carve - float(np.mean(carve[land])) if land.any() else carve
    carve = np.where(carve > 0.0, carve * 0.45, carve * 1.55)
    cut = (float(cfg.dissection_m) / max(float(cfg.max_orogeny_m), 1.0)
           * float(cfg.relief_scale))
    height = height - upland * cut * excess * carve

    # The seed's own relief, as an anomaly: its hills, valleys and, loosely
    # followed, its ranges, standing on the drawing rather than replacing it.
    # Ranked inside the author's coast, as a coastline mask borrows it, and
    # read half as a real planet's height curve (a few summits) and half as
    # plain rank (rolling ground). Its scales finer than the drawing is
    # followed at are kept whole -- the hills, valleys and lesser ranges are
    # the seed's -- and its broader ones only in part: the broad shape is the
    # author's, but a plain painted in one tone still needs a broad lie of the
    # land, or the height curve ranks it by the finest texture and mottles it.
    from .hypsometry import LAND_SHARE, RANKS
    mixed = generated_share(strength)
    # Where the author's land lies over the seed's sea, the seed's relief is
    # sea floor, combed straight; it is read as land relief instead, as a
    # coastline mask's is (terrain_import.land_over_sea).
    from .terrain_import import land_over_sea
    on_land, _ = land_over_sea(reference, land, grid, int(getattr(cfg, "seed", 1) or 1))
    rank = _ranked(on_land, land)
    seed_relief = np.interp(rank, RANKS, LAND_SHARE) + 0.5 * rank
    crossover = SEED_CROSSOVER * km
    seed_relief = seed_relief - (1.0 - SEED_BROAD_KEEP) * _low_pass(
        grid, seed_relief, land, crossover)
    height = height + (ROLLING_SHARE + mixed) * span * seed_relief

    # Texture on everything, more on high ground.
    fine_octaves, f = 1, 16.0
    while fine_octaves < 5 and f * 2.1 <= max(drawable, 16.0):
        f *= 2.1
        fine_octaves += 1
    fine = noise.fbm(grid.xyz, fine_octaves, 16.0, 2.1, 0.5, offset=44.4)
    height = height + fine * FINE_SHARE * span * (0.35 + upland)

    # A low shore: the coast itself was the author's, the ground behind it
    # rises into the guided relief.
    shore_cells = max(2, int(round(grid.w * SHORE_WIDTH_SHARE)))
    inland = np.clip(coast_distance_cells(land, shore_cells) / shore_cells, 0.0, 1.0)
    height = height * (SHORE_KEEP + (1.0 - SHORE_KEEP) * smoothstep(0.0, 1.0, inland))
    floor = max(span * 0.004, 1e-4)
    out = np.where(land, np.maximum(height, floor), relief)
    return out, {
        "strength": round(float(np.clip(strength, 0.0, 1.0)), 3),
        "followed_at_km": round(km, 1),
        "generated_share": round(mixed, 3),
        "crest_cells": int(crest.sum()),
        "range_spacing_km": round(spacing, 1),
    }


def guided_sea(cfg, grid, depth: np.ndarray, water: np.ndarray,
               reference: np.ndarray, strength: float
               ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Guided sea depth, 0..1 below the water line, in the drawing's units."""
    from .terrain_import import coast_distance_cells
    water = np.asarray(water, dtype=bool)
    depth = np.asarray(depth, dtype=np.float64)
    km = length_km(strength)
    shape = _low_pass(grid, depth, water, km)
    mixed = generated_share(strength, SEA_GENERATED_FLOOR)
    seed_shape = _matched(-np.asarray(reference, dtype=np.float64), shape, water)
    shape = np.where(water, (1.0 - mixed) * shape + mixed * seed_shape, shape)
    shelf = max(2, int(round(grid.w / 180)))
    offshore = np.clip(coast_distance_cells(water, shelf * 2) / (shelf * 2), 0.0, 1.0)
    shape = shape * (0.15 + 0.85 * smoothstep(0.0, 1.0, offshore))
    out = np.where(water, np.maximum(shape, 1e-4), depth)
    return out, {
        "strength": round(float(np.clip(strength, 0.0, 1.0)), 3),
        "followed_at_km": round(km, 1),
        "generated_share": round(mixed, 3),
    }


def guided_tone(cfg, grid, tone: np.ndarray, land: np.ndarray, sea_level: float,
                reference: np.ndarray, sides) -> Tuple[np.ndarray, Dict[str, Any]]:
    """The picture's tone with each side in ``sides`` read as a guide.

    Same units as the picture -- bright is high, ``sea_level`` the water line
    -- so the import's height calibration reads it exactly as it reads the
    picture itself.
    """
    tone = np.asarray(tone, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    sea = float(np.clip(sea_level, 1e-3, 1.0 - 1e-3))
    reference = np.asarray(reference, dtype=np.float64)
    strength = float(np.clip(getattr(cfg, "terrain_guide_strength", 0.5), 0.0, 1.0))
    out = tone.copy()
    report: Dict[str, Any] = {"strength": round(strength, 3)}
    if "land" in sides:
        relief = np.clip((tone - sea) / (1.0 - sea), 0.0, 1.0)
        guided, report["land"] = guided_land(cfg, grid, relief, land, reference, strength)
        out = np.where(land, sea + (1.0 - sea) * guided, out)
    if "sea" in sides:
        depth = np.clip((sea - tone) / sea, 0.0, 1.0)
        guided, report["sea"] = guided_sea(cfg, grid, depth, ~land, reference, strength)
        out = np.where(land, out, sea - sea * guided)
    return out, report
