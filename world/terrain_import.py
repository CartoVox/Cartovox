"""Heightfield foundations for author-supplied worlds.

An import replaces generated relief and coastlines, then the normal climate,
hydrology, biome, settlement, naming, and lore pipeline runs on top.  Plates
remain available as a diagnostic overlay, but the provenance report explicitly
does not claim that they caused imported mountains or trenches.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import shutil
from typing import Any, Optional, Tuple

import numpy as np
from PIL import Image

from .manifest import atomic_write_json
from .windows_safe import replacing


@dataclass
class TerrainImport:
    elevation: np.ndarray
    land: np.ndarray
    report: dict[str, Any]
    local_source: str
    #: Grid-sized leanings read from the map's colours (see map_intent), or
    #: None when the import carried no class raster.
    intent: dict[str, Any] | None = None
    #: Which cells came from the author's sheet, when their map covered part
    #: of the world rather than all of it. None means the whole planet.
    coverage: np.ndarray | None = None
    #: Confirmed imported land; lake solving must not drown these cells.
    authored_land: np.ndarray | None = None
    #: Painted biome indices from the drawn map (255 unpainted), or None
    #: when the author did not paint a biome. Applied after the climate.
    biome_author: np.ndarray | None = None


def _resolve_source(cfg) -> str:
    path = os.path.expanduser(str(cfg.terrain_heightmap_path or "").strip())
    if not path:
        raise ValueError("terrain_heightmap_path is empty")
    if not os.path.isabs(path):
        in_world = os.path.join(cfg.out_dir, path)
        path = in_world if os.path.isfile(in_world) else os.path.abspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Heightfield not found: {path}")
    return os.path.realpath(path)


def _resize_float(field: np.ndarray, width: int, height: int) -> np.ndarray:
    if field.shape == (height, width):
        return np.asarray(field, dtype=np.float32)
    image = Image.fromarray(np.asarray(field, dtype=np.float32), mode="F")
    image = image.resize((width, height), Image.Resampling.BILINEAR)
    return np.asarray(image, dtype=np.float32)


def _confirmed_coast(mask, raw, relative, elevation, grid):
    """A confirmed land/water mask on the build grid, and heights to match it.

    The import review confirms a numeric map's coastline at the file's own
    0 m (world/import_workshop.py reads its land as heights above zero).
    Where the mask only restates that sign, a source sea level given for the
    build moves the coast with it; where the author changed it -- a speck
    removed, a lake filled -- the mask stands. The categories reach the grid
    by nearest neighbour, so every confirmed cell survives resizing; each
    side's heights are interpolated from that side's own cells, so a coast
    enlarged cell by cell is not flattened to +-1 m all along its length.
    Returns ``(land, elevation, cells the source sea level moved)``.
    """
    moved = 0
    if np.any(relative != raw):
        shifted = np.where(mask == (np.asarray(raw) > 0), relative > 0, mask)
        moved = int(np.count_nonzero(shifted != mask))
        mask = shifted
    if mask.shape == (grid.h, grid.w):
        return mask.copy(), elevation, moved
    land = np.asarray(Image.fromarray(mask.astype(np.uint8)).resize(
        (grid.w, grid.h), Image.Resampling.NEAREST), dtype=bool)
    weight = np.zeros(land.shape, np.float32)
    total = np.zeros(land.shape, np.float32)
    for side in (mask, ~mask):
        here = land if side is mask else ~land
        weight[here] = _resize_float(side.astype(np.float32), grid.w, grid.h)[here]
        total[here] = _resize_float(np.where(side, relative, 0.0), grid.w, grid.h)[here]
    # Cells whose neighbourhood is all one side keep the plain interpolation.
    mixed = (weight > 1e-6) & (weight < 1 - 1e-6)
    own = np.divide(total, weight, out=np.zeros_like(total), where=mixed)
    return land, np.where(mixed, own, elevation).astype(np.float32), moved


def _with_reference_detail(elevation: np.ndarray, land: np.ndarray,
                           reference: np.ndarray, grid, *,
                           amplitude_m: float = 110.0,
                           valley_cells: int = 10) -> np.ndarray:
    """Lay the generated relief's valleys over an imported colour-map surface."""
    from .map_reading import _box_blur
    elevation = np.asarray(elevation, dtype=np.float32)
    if reference.shape != elevation.shape:
        reference = _resize_float(reference, elevation.shape[1], elevation.shape[0])
    detail = reference - _box_blur(reference, valley_cells)
    scale = float(np.std(detail[land])) if land.any() else 0.0
    if scale < 1e-6:
        return elevation
    detail = detail / scale
    with_height = np.clip(elevation, 0.0, None) / 1500.0
    added = detail * amplitude_m * (0.6 + with_height)
    return np.where(land, np.maximum(elevation + added, 5.0), elevation).astype(np.float32)


#: How far inland, in km, the coastal belt of borrowed relief peaks and how
#: wide it is; and how far from any coast counts as fully "interior".
COASTAL_BELT_PEAK_KM = 250.0
COASTAL_BELT_WIDTH_KM = 250.0
INTERIOR_REACH_KM = 1200.0
#: Away from the belt the borrowed relief keeps this share of its height, so
#: a placement steers where the ranges gather without flattening the rest.
PLACEMENT_FLOOR = 0.25
LOWLAND_SCALE = 0.35
RELIEF_PLACEMENTS = ("tectonic", "coastal", "interior", "lowland")


def coast_distance_cells(land: np.ndarray, limit: int) -> np.ndarray:
    """Cells from the nearest coast for every land cell, capped at ``limit``.

    Four-neighbour steps, wrapping east to west and not across the poles;
    water cells read 0. A plain flood from the shore, so it needs nothing
    beyond numpy.
    """
    land = np.asarray(land, dtype=bool)
    limit = max(1, int(limit))
    distance = np.where(land, limit, 0).astype(np.int32)
    water = ~land
    touching = (np.roll(water, 1, axis=1) | np.roll(water, -1, axis=1))
    touching[1:] |= water[:-1]
    touching[:-1] |= water[1:]
    frontier = land & touching
    step = 1
    while frontier.any() and step < limit:
        distance[frontier] = step
        grown = np.roll(frontier, 1, axis=1) | np.roll(frontier, -1, axis=1)
        grown[1:] |= frontier[:-1]
        grown[:-1] |= frontier[1:]
        frontier = grown & land & (distance == limit)
        step += 1
    return distance


def place_relief(land_shape: np.ndarray, land: np.ndarray, placement: str,
                 *, km_per_cell: float) -> tuple[np.ndarray, dict[str, Any]]:
    """Steer where the borrowed 0..1 land relief gathers; ``tectonic`` is a no-op."""
    placement = str(placement or "tectonic")
    if placement not in RELIEF_PLACEMENTS:
        raise ValueError(
            "terrain_relief_placement must be tectonic, coastal, interior "
            "or lowland")
    shape = np.asarray(land_shape, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    report: dict[str, Any] = {"placement": placement}
    if placement == "tectonic" or not land.any():
        return shape, report
    if placement == "lowland":
        out = np.where(land, shape * LOWLAND_SCALE, shape)
        report["scale"] = LOWLAND_SCALE
        return out, report
    km_per_cell = max(float(km_per_cell), 1e-6)
    reach_km = max(INTERIOR_REACH_KM,
                   COASTAL_BELT_PEAK_KM + 3.0 * COASTAL_BELT_WIDTH_KM)
    limit = int(np.ceil(reach_km / km_per_cell)) + 1
    distance_km = coast_distance_cells(land, limit).astype(np.float64) * km_per_cell
    if placement == "coastal":
        weight = np.exp(-((distance_km - COASTAL_BELT_PEAK_KM)
                          / COASTAL_BELT_WIDTH_KM) ** 2)
        report["belt_peak_km"] = COASTAL_BELT_PEAK_KM
        report["belt_width_km"] = COASTAL_BELT_WIDTH_KM
    else:
        weight = np.clip(distance_km / INTERIOR_REACH_KM, 0.0, 1.0)
        report["interior_reach_km"] = INTERIOR_REACH_KM
    steered = shape * (PLACEMENT_FLOOR + (1.0 - PLACEMENT_FLOOR) * weight)
    sample = steered[land]
    lo, hi = np.percentile(sample, [3, 97])
    steered = np.clip((steered - lo) / max(float(hi - lo), 1e-6), 0.0, 1.0)
    report["floor"] = PLACEMENT_FLOOR
    return np.where(land, steered, shape), report


#: How wide a stretch of the import's edge a cell outside it listens to, as a
#: share of its distance from that edge. A boundary value spreads into the
#: half-plane beyond it as a harmonic membrane does, and the Poisson kernel
#: that describes that spread at distance d is half as tall d to either side;
#: a Gaussian is half as tall 1.18 sigma out, so sigma = 0.85 d matches it.
TRANSITION_SPREAD = 0.85
#: Within this height of the waterline, ground the transition must keep on
#: its own side of it approaches the waterline smoothly instead of crossing.
TRANSITION_SHOAL_M = 250.0
#: The belt keeps ground on its own side of the waterline where no more than
#: this share of the edge in front of it stands on the other side. Between
#: the two, near a coast that crosses the edge, the blended heights alone
#: place the shore.
TRANSITION_SIDE_SHARE = 0.4
#: The finest spread the transition resolves, in cells.
TRANSITION_MIN_SIGMA = 0.5
#: Widths above this many cells are blurred on a grid reduced so that they
#: span about this many of its cells: the average is smooth at that scale.
TRANSITION_FULL_SIGMA = 4.0


def _wrapped_blur(stack: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur of an (h, w, channels) stack that wraps in longitude
    and reflects at the poles; wide blurs run on a reduced grid."""
    import cv2

    h, w = stack.shape[:2]
    factor = 1
    while (sigma / (factor * 2) >= TRANSITION_FULL_SIGMA
           and h // (factor * 2) >= 8 and w // (factor * 2) >= 8):
        factor *= 2
    field = stack
    if factor > 1:
        field = cv2.resize(stack, (max(1, w // factor), max(1, h // factor)),
                           interpolation=cv2.INTER_AREA)
        if field.ndim == 2:
            field = field[..., None]
    local = sigma / factor
    pad = min(field.shape[1], int(np.ceil(4.0 * local)) + 1)
    padded = np.pad(field, ((0, 0), (pad, pad), (0, 0)), mode="wrap")
    blurred = cv2.GaussianBlur(padded, (0, 0), sigmaX=float(local),
                               sigmaY=float(local),
                               borderType=cv2.BORDER_REFLECT)
    if blurred.ndim == 2:
        blurred = blurred[..., None]
    blurred = blurred[:, pad:pad + field.shape[1]]
    if factor > 1:
        blurred = cv2.resize(blurred, (w, h), interpolation=cv2.INTER_LINEAR)
        if blurred.ndim == 2:
            blurred = blurred[..., None]
    return blurred


def _edge_average(values, edge: np.ndarray, sigma: np.ndarray,
                  outside: np.ndarray) -> list:
    """At each outside cell, the average of each field in ``values`` along
    ``edge`` seen through a Gaussian of that cell's own width ``sigma``.

    The widths vary cell by cell, so the averages are taken at octave-spaced
    widths and interpolated in log-width between the two that bracket each
    cell's own.
    """
    weights = edge.astype(np.float64)
    stack = np.stack([weights] + [np.where(edge, value, 0.0) for value in values],
                     axis=-1).astype(np.float64)
    top = float(sigma[outside].max()) if outside.any() else TRANSITION_MIN_SIGMA
    levels = [TRANSITION_MIN_SIGMA]
    while levels[-1] < top:
        levels.append(levels[-1] * 2.0)
    position = np.log2(np.clip(sigma, levels[0], levels[-1]) / levels[0])
    lower = np.clip(np.floor(position).astype(int), 0, len(levels) - 1)
    upper = np.minimum(lower + 1, len(levels) - 1)
    share = position - lower
    results = [np.zeros(edge.shape, dtype=np.float64) for _ in values]
    for index, level in enumerate(levels):
        take = ((lower == index) | (upper == index)) & outside
        if not take.any():
            continue
        blurred = _wrapped_blur(stack, level)
        den = blurred[..., 0]
        part = (np.where(lower == index, 1.0 - share, 0.0)
                + np.where(upper == index, share, 0.0))
        part = np.where(take, part, 0.0)
        for channel, result in enumerate(results, start=1):
            average = np.where(den > 1e-12,
                               blurred[..., channel] / np.maximum(den, 1e-12), 0.0)
            result += average * part
    return results


def _joined_to(mask: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """Cells of ``mask`` four-connected to a seed, wrapping in longitude."""
    import cv2

    width = mask.shape[1]
    tiled = np.tile(mask, (1, 3)).astype(np.uint8)
    _, labels = cv2.connectedComponents(tiled, connectivity=4)
    seeded = np.unique(labels[np.tile(seeds & mask, (1, 3)).astype(bool)])
    seeded = seeded[seeded > 0]
    return np.isin(labels[:, width:2 * width], seeded)


def complete_terrain(elevation: np.ndarray, coverage: np.ndarray,
                     reference: np.ndarray, sea_level_m: float = 0.0
                     ) -> tuple[np.ndarray, dict]:
    """Match the imported boundary through an exterior transition belt.

    Author cells are exact constraints. Their height difference from the
    generated terrain is carried outwards and fades smoothly to zero.
    Longitude wraps; the latitude edges do not connect. No averaging crosses
    a protected coast.

    The difference used to be copied from the *nearest* edge cell, which for
    every cell beside a straight edge of the placed sheet is the edge cell in
    the same row (or column): each row's difference was extruded unchanged,
    so a peninsula that met the sheet's edge ran on into the generated ocean
    as a flat-ended strip with ruled north and south shores, the generated
    seamounts under it came up as round islands and hills, and an edge of
    deep author sea against shallow generated ground dug a hard-edged pit.
    Now a cell hears the whole stretch of edge in front of it, the wider the
    farther it is (``TRANSITION_SPREAD``), the way a membrane pinned along the
    edge would sag: next to the sheet it continues the author's coast, a few
    cells out the edge's features have merged into one smooth offset.

    Nor does the belt draw coasts of its own. Where the generated ground and
    most of the edge in front of it are sea, it stays sea; both land, it
    stays land (``TRANSITION_SIDE_SHARE``). Only near a coast that crosses
    the edge does the blend place a shore, and land it lifts out of the sea
    must join land that was there already.
    """
    import cv2

    coverage = np.asarray(coverage, dtype=bool)
    if not coverage.any() or coverage.all():
        raise ValueError("World completion needs both imported and surrounding cells")
    elevation = np.asarray(elevation, dtype=np.float64)
    reference = np.asarray(reference, dtype=np.float64)
    rows, cols = np.nonzero(coverage)
    radius = max(3, min(round(min(coverage.shape) * 0.12),
                        round(min(np.ptp(rows) + 1, np.ptp(cols) + 1) * 0.25)))
    padded = np.pad(coverage, ((0, 0), (radius, radius)), mode="wrap")
    distance = cv2.distanceTransform(
        (~padded).astype(np.uint8), cv2.DIST_L2, 5)[:, radius:-radius]
    outside = ~coverage
    # The author's cells that touch the world outside them.
    edge = np.zeros_like(coverage)
    edge |= coverage & ~np.roll(coverage, 1, axis=1)
    edge |= coverage & ~np.roll(coverage, -1, axis=1)
    edge[1:] |= coverage[1:] & outside[:-1]
    edge[:-1] |= coverage[:-1] & outside[1:]
    belt = outside & (distance < radius)
    sigma = np.maximum(TRANSITION_MIN_SIGMA, TRANSITION_SPREAD * distance)
    level = float(sea_level_m)
    # The height difference along the edge, and which side of the waterline
    # the stretch of edge in front of each cell stands on.
    correction, edge_land_share = _edge_average(
        [elevation - reference, (elevation > level).astype(np.float64)],
        edge, sigma, belt)
    edge_sea = edge_land_share <= TRANSITION_SIDE_SHARE
    edge_land = edge_land_share >= 1.0 - TRANSITION_SIDE_SHARE
    unit = np.clip(1 - distance / radius, 0, 1)
    weight = unit * unit * (3 - 2 * unit)
    combined = reference + correction * weight
    generated_land = reference > level
    # A smooth ceiling (floor), not a clamp: a seamount lifted toward the
    # surface becomes a bank that shoals toward the waterline, not a flat top.
    above = combined - level
    knee = TRANSITION_SHOAL_M
    ceiling = np.minimum(-knee * knee / np.maximum(above + 2.0 * knee, knee), -0.5)
    floor = np.maximum(knee * knee / np.maximum(2.0 * knee - above, knee), 0.5)
    combined = np.where(~generated_land & edge_sea & (above > -knee),
                        level + ceiling, combined)
    combined = np.where(generated_land & edge_land & (above < knee),
                        level + floor, combined)
    combined = np.where(belt, combined, reference)
    # Ground the belt lifted out of the sea stays land only where it joins
    # land that was already there, the author's or the generated world's:
    # the belt continues coasts, it does not raise islands of its own.
    raised = belt & ~generated_land & (combined > level)
    if raised.any():
        existing = (coverage & (elevation > level)) | (~coverage & generated_land)
        stray = raised & ~_joined_to(raised | existing, existing)
        above = combined - level
        combined = np.where(stray, level + np.minimum(
            -knee * knee / np.maximum(above + 2.0 * knee, knee), -0.5), combined)
    result = np.where(coverage, elevation, combined).astype(np.float32)
    return result, {"method": "exterior height matching", "width_cells": int(radius),
                    "spread_per_cell": TRANSITION_SPREAD,
                    "protected_cells_unchanged": True}


#: A side of a picture carries no heights when its tones span less than this
#: (about eight of 256 grey levels), or when all but ``1 - FLAT_TONE_SHARE``
#: of it sits within ``FLAT_TONE_BAND`` of its own median: a fill, give or
#: take labels and rivers. A drawn range covering a few percent of the land
#: is heights, and must not be mistaken for a label and thrown away.
MIN_TONE_SPREAD = 0.03
FLAT_TONE_BAND = 0.01
FLAT_TONE_SHARE = 0.97
#: The band along the coast left out of that judgement, as a share of the
#: sheet's width: anti-aliasing, a feathered brush edge or a drawn shelf say
#: where the coast is, not how high or deep the ground beyond it stands.
SHORE_BAND_SHARE = 1.0 / 128.0
#: "guide" follows the picture's shape and lets CartoVox make the ground
#: (world/relief_guide.py).
HEIGHT_SOURCES = ("auto", "picture", "guide", "generated")
#: What the simulation may do to imported ground (``cfg.terrain_ground``).
GROUND_CHOICES = ("reconstruct", "as_supplied")


def ground_as_supplied(cfg) -> bool:
    """Whether the author asked for their land and heights as they came in."""
    choice = str(getattr(cfg, "terrain_ground", "reconstruct") or "reconstruct")
    if choice not in GROUND_CHOICES:
        raise ValueError("terrain_ground must be reconstruct or as_supplied")
    return choice == "as_supplied"


def tone_evidence(field: np.ndarray, mask: np.ndarray) -> dict[str, Any]:
    """Whether the tones inside ``mask`` say anything about height."""
    values = np.asarray(field, dtype=np.float64)[np.asarray(mask, dtype=bool)]
    if values.size == 0:
        return {"one_flat_tone": True, "tone_spread": 0.0, "flat_share": 1.0}
    low, high = np.percentile(values, [2.0, 98.0])
    spread = float(high - low)
    share = float(np.mean(np.abs(values - np.median(values)) <= FLAT_TONE_BAND))
    return {"one_flat_tone": bool(spread < MIN_TONE_SPREAD or share >= FLAT_TONE_SHARE),
            "tone_spread": round(spread, 4), "flat_share": round(share, 4)}


def side_evidence(field: np.ndarray, land: np.ndarray,
                  within: np.ndarray | None = None, *, precise: bool = False) -> dict[str, dict[str, Any]]:
    """:func:`tone_evidence` for each side of the coast, away from the shore."""
    land = np.asarray(land, dtype=bool)
    band = max(2, int(round(land.shape[1] * SHORE_BAND_SHARE)))
    out: dict[str, dict[str, Any]] = {}
    for side, mask in (("land", land), ("sea", ~land)):
        if within is not None:
            mask = mask & np.asarray(within, dtype=bool)
        interior = mask & (coast_distance_cells(mask, band + 1) > band)
        # A coast of islets has no interior; judge the whole side then.
        sample = interior if interior.sum() >= 64 else mask
        out[side] = tone_evidence(field, sample)
        if precise and sample.any():
            # A surveyed floodplain can span less than one 8-bit grey level.
            # A varying scalar heightfield is evidence even on that scale.
            out[side]["one_flat_tone"] = bool(np.ptp(field[sample]) == 0)
    return out


def side_sources(cfg, field: np.ndarray, land: np.ndarray,
                 within: np.ndarray | None = None, *, precise: bool = False) -> dict[str, dict[str, Any]]:
    """Where each side of the coastline takes its heights from, and why."""
    evidence = side_evidence(field, land, within, precise=precise)
    out: dict[str, dict[str, Any]] = {}
    for side, setting in (("land", getattr(cfg, "terrain_land_heights", "auto")),
                          ("sea", getattr(cfg, "terrain_sea_floor", "auto"))):
        choice = str(setting or "auto")
        if choice not in HEIGHT_SOURCES:
            raise ValueError(f"terrain_{'land_heights' if side == 'land' else 'sea_floor'} "
                             "must be auto, picture, guide or generated")
        flat = evidence[side]["one_flat_tone"]
        generated = choice == "generated" or (choice in ("auto", "guide") and flat)
        source = ("generated" if generated else
                  "guide" if choice == "guide" else "picture")
        out[side] = {"source": source, "setting": choice, **evidence[side]}
        if choice == "guide" and flat:
            out[side]["note"] = "one flat tone has no shape to follow"
    return out


#: A measured grid's sea is one level when this share of it, away from the
#: shore, lies within a metre of its middle.
LEVEL_SEA_SHARE = 0.98


def one_level_sea(elevation: np.ndarray, sea: np.ndarray) -> bool:
    """Whether a measured grid holds one height under the whole sea."""
    interior = sea & (coast_distance_cells(sea, 3) > 2)
    depths = np.asarray(elevation, dtype=np.float64)[interior if interior.sum() >= 64 else sea]
    return bool(depths.size and np.mean(np.abs(depths - np.median(depths)) <= 1.0) >= LEVEL_SEA_SHARE)


def measured_sea_floor(cfg, grid, elevation: np.ndarray, land: np.ndarray,
                       reference_elevation, within: np.ndarray | None = None
                       ) -> tuple[np.ndarray, dict[str, Any]] | None:
    """The sea floor of a height file that has none, or None to keep its own.

    Most elevation files stop at the coast: the sea is zero, or left blank.
    Taken at its word that is an ocean one metre deep the whole way round the
    planet. A picture whose sea is one flat tone is given a generated floor
    (:func:`side_sources`), and so is this; the land keeps every metre.
    """
    choice = str(getattr(cfg, "terrain_sea_floor", "auto") or "auto")
    sea = ~np.asarray(land, dtype=bool)
    if within is not None:
        sea &= np.asarray(within, dtype=bool)
    if choice == "picture" or not sea.any():
        return None
    level = one_level_sea(elevation, sea)
    if choice != "generated" and not level:
        return None
    from .hypsometry import elevation_from_tone
    tone, _placement = borrowed_tone(cfg, grid, land, reference_elevation)
    floor, _calibration = elevation_from_tone(
        tone, land, summit_m=float(cfg.terrain_land_max_m),
        trench_m=float(cfg.terrain_ocean_depth_m), gamma=float(cfg.terrain_height_gamma),
        within=within, correction="always")
    return np.where(sea, np.minimum(floor, -1.0), elevation).astype(np.float32), {
        "source": "generated", "one_level_in_file": level,
        "note": "the file holds no depths, so CartoVox shaped the sea floor"}


#: Ground raised where an author's land lies over the generated world's sea:
#: how high it rises inland and over what distance from the author's coast,
#: the relief laid over that rise (rolling ground and a finer grain of ridges
#: and valleys), and how far from the generated world's own land it takes to
#: come in fully, so its shore meets that land without a step.
SEA_FLOOR_RISE_M = 600.0
SEA_FLOOR_RISE_KM = 700.0
SEA_FLOOR_ROLLING_M = 600.0
SEA_FLOOR_GRAIN_M = 150.0
SEA_FLOOR_FADE_KM = 400.0
#: The coarsest wave of that relief (a wavelength near 2R/f, about 1,600 km)
#: and the fewest cells its finest wave may span.
SEA_FLOOR_FREQUENCY = 8.0
SEA_FLOOR_CELLS_PER_WAVE = 4.0


def land_over_sea(reference: np.ndarray, land: np.ndarray, grid, seed: int
                  ) -> tuple[np.ndarray, dict[str, Any]]:
    """Generated relief under the author's land, with no sea floor in it.

    A coastline mask borrows the generated world's relief, but the generated
    world has its own continents, and the author's land often lies over its
    sea. Ranked as land, that sea floor is smooth abyssal plain combed by
    ridge-parallel hills and cut by straight fracture zones: a tester's
    continent built on it drained in ruled lines, several side by side, with
    lakes strung along the troughs. Generated land has none of that fabric.

    So land over the generated sea stands on ground of its own: a rise from
    the author's coast inland, which gives every river a way to the sea, with
    rolling relief and a grain of ridges laid over it, so the rivers wander
    as they do on generated land. It comes in gradually from the generated
    world's own land, which keeps its relief, so the two meet without a step.
    Only heights inside the author's land change.
    """
    from .sphere import Noise3D
    reference = np.asarray(reference, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    over_sea = land & (reference <= 0.0)
    report: dict[str, Any] = {"land_share": round(float(over_sea.sum() / max(int(land.sum()), 1)), 4)}
    if not over_sea.any():
        return reference, report
    km_per_cell = 2.0 * np.pi * float(grid.radius_km) / float(grid.w)
    inland_km = coast_distance_cells(
        land, int(np.ceil(4.0 * SEA_FLOOR_RISE_KM / km_per_cell)) + 1) * km_per_cell
    # Measured from the generated shore itself, half a cell before the
    # first cell of sea.
    from_land_km = (coast_distance_cells(
        reference <= 0.0, int(np.ceil(SEA_FLOOR_FADE_KM / km_per_cell)) + 2) - 0.5) * km_per_cell
    # The finest wave this grid draws as landform rather than speckle: a
    # frequency f spans about 2h / (pi f) rows.
    finest = 2.0 * float(grid.h) / (np.pi * SEA_FLOOR_CELLS_PER_WAVE)
    octaves, frequency = 1, SEA_FLOOR_FREQUENCY
    while octaves < 6 and frequency * 2.0 <= finest:
        frequency *= 2.0
        octaves += 1
    noise = Noise3D(int(seed) + 7919)
    rolling = noise.fbm(grid.xyz, octaves, SEA_FLOOR_FREQUENCY, 2.0, 0.55, offset=211.0)
    grain = noise.ridged(grid.xyz, octaves, 2.0 * SEA_FLOOR_FREQUENCY, 2.0, 0.5, offset=97.0)
    ground = (SEA_FLOOR_RISE_M * (1.0 - np.exp(-inland_km / SEA_FLOOR_RISE_KM))
              + SEA_FLOOR_ROLLING_M * rolling + SEA_FLOOR_GRAIN_M * grain)
    fade = np.clip(from_land_km / SEA_FLOOR_FADE_KM, 0.0, 1.0)
    fade = fade * fade * (3.0 - 2.0 * fade)
    report["octaves"] = int(octaves)
    return np.where(land, np.maximum(reference, 0.0) + fade * ground, reference), report


def borrowed_tone(cfg, grid, land: np.ndarray, reference_elevation
                  ) -> tuple[np.ndarray, dict[str, Any]]:
    """The generated relief as one 0..1 tone field inside the author's coast.

    Bright is high ground and bright water is shallow water, each side ranked
    on its own so the coastline cannot move; low shores and shallow shelves
    lead into it, and the land's relief gathers where the author asked.
    """
    reference = np.asarray(reference_elevation, dtype=np.float64)
    if reference.shape != land.shape:
        reference = _resize_float(reference, grid.w, grid.h)
    # The author's land over the generated sea gets land relief, not the
    # sea floor's straight fabric; the sea side keeps the floor it reads.
    land_reference, over_sea_report = land_over_sea(
        reference, land, grid, int(getattr(cfg, "seed", 1) or 1))

    def scaled(values, mask, reverse=False):
        sample = values[mask]
        # Wide percentiles: the calibration reads this field by rank, so
        # clipping a twentieth of the land to one value at each end would
        # only tie its peaks to a single height.
        lo, hi = (np.percentile(sample, [0.2, 99.8])
                  if sample.size else (float(values.min()), float(values.max())))
        unit = np.clip((values - lo) / max(float(hi - lo), 1e-6), 0.0, 1.0)
        return 1.0 - unit if reverse else unit

    land_shape = scaled(land_reference, land)
    # Where that borrowed relief gathers is the author's to say: a
    # silhouette cannot, and the interview asks.
    land_shape, placement_report = place_relief(
        land_shape, land,
        str(getattr(cfg, "terrain_relief_placement", "tectonic")),
        km_per_cell=2.0 * np.pi * float(grid.radius_km) / float(grid.w))
    ocean_shape = scaled(reference, ~land, reverse=True)
    # A silhouette supplies no coastal heights. Build low shores and shallow
    # shelves before rising into the borrowed tectonic relief.
    shore_cells = max(2, int(round(grid.w / 180)))
    inland = np.clip(coast_distance_cells(land, shore_cells) / shore_cells, 0, 1)
    offshore = np.clip(coast_distance_cells(~land, shore_cells * 2) / (shore_cells * 2), 0, 1)
    land_shape *= inland * inland * (3 - 2 * inland)
    ocean_shape *= offshore * offshore * (3 - 2 * offshore)
    # One tone field for both sides of the shore, so the calibration reads a
    # mask exactly the way it reads a heightfield.
    tone = np.where(land, 0.5 + 0.5 * land_shape, 0.5 - 0.5 * ocean_shape)
    placement_report["land_over_generated_sea"] = over_sea_report
    return tone, placement_report


#: The PNG text key a prepared heightmap records its 16-bit stretch under:
#: "low,high", the stored greys (0..1 of 65535) that became black and white.
STORED_TONE_SPAN_KEY = "cartovox_tone_span"


def _stored_tone_span(image) -> Optional[Tuple[float, float]]:
    """The stored greys a prepared heightmap's black and white stand for."""
    text = str(getattr(image, "info", {}).get(STORED_TONE_SPAN_KEY) or "")
    try:
        low, high = (float(part) for part in text.split(","))
    except ValueError:
        return None
    return (low, high) if 0.0 <= low < high <= 1.0 else None


def scalar_height_samples(image, size, *, smooth=True):
    """Read native greys at grid centres and filter heights over covered pixels."""
    raw = np.asarray(image)
    clear = image.info.get("transparency")
    mask = raw != clear if isinstance(clear, int) else None
    values = raw.astype(np.float32)
    if mask is not None:
        values[~mask] = 0
    covered = (np.ones(size[::-1], dtype=bool) if mask is None else
               np.asarray(Image.fromarray(mask).resize(size, Image.Resampling.NEAREST)))
    if image.size == size:
        return values, values, covered
    tones = Image.fromarray(values)
    centres = np.asarray(tones.resize(size, Image.Resampling.NEAREST))
    if not smooth:
        return centres, centres, covered
    filtered = np.asarray(tones.resize(size, Image.Resampling.BILINEAR))
    if mask is not None:
        weights = np.asarray(Image.fromarray(mask.astype(np.float32)).resize(
            size, Image.Resampling.BILINEAR))
        filtered = np.divide(filtered, weights, out=np.zeros_like(filtered), where=weights > 0)
    return centres, filtered, covered


def scalar_height_samples_bands(picture, size, *, smooth=True):
    """``scalar_height_samples`` of a picture read in bands
    (world/import_picture.py): the same three resizes, each band-wise."""
    from .import_picture import resize_bands
    clear = picture.info.get("transparency")
    masked = isinstance(clear, int)
    if tuple(size) == tuple(picture.size):
        image = Image.new(picture.mode, picture.size)
        for top, band in picture.bands():
            image.paste(band, (0, top))
        image.info = dict(picture.info)
        return scalar_height_samples(image, size, smooth=smooth)

    def tones(rows):
        for top, band in picture.bands(rows):
            raw = np.asarray(band)
            values = raw.astype(np.float32)
            if masked:
                values[raw == clear] = 0
            yield top, Image.fromarray(values)

    def coverage(rows, kind):
        for top, band in picture.bands(rows):
            mask = np.asarray(band) != clear
            yield top, Image.fromarray(mask if kind == "1" else mask.astype(np.float32))

    rows = lambda multiple=1, **_: picture.band_rows(multiple, bytes_per_pixel=8)
    covered = (np.ones(size[::-1], dtype=bool) if not masked else np.asarray(
        resize_bands(lambda r: coverage(r, "1"), picture.size, "1", size,
                     Image.Resampling.NEAREST, band_rows=rows)))
    centres = np.asarray(resize_bands(tones, picture.size, "F", size,
                                      Image.Resampling.NEAREST, band_rows=rows))
    if not smooth:
        return centres, centres, covered
    filtered = np.asarray(resize_bands(tones, picture.size, "F", size,
                                       Image.Resampling.BILINEAR, band_rows=rows))
    if masked:
        weights = np.asarray(resize_bands(lambda r: coverage(r, "F"), picture.size, "F",
                                          size, Image.Resampling.BILINEAR, band_rows=rows))
        filtered = np.divide(filtered, weights, out=np.zeros_like(filtered), where=weights > 0)
    return centres, filtered, covered


#: What an import report calls ground whose heights came in as metres.
METRES_KIND = "metres above world sea level"


def import_heightfield(cfg, grid, reference_elevation=None,
                       mountain_guide=None) -> TerrainImport:
    """Load, map, archive, and describe an author-supplied heightfield.

    ``mountain_guide`` is ``(guide, belts_m)`` when the author marked where
    mountains go (world/mountain_guide.py): the belts the tectonics built
    there are laid on the land CartoVox raises inside the author's coast.
    """
    from .terrain_datum import numeric_source_level
    source = _resolve_source(cfg)
    from .tectonic_guide import load_sidecar as load_plates
    plate_guide = load_plates(source, grid.w, grid.h)
    as_supplied = ground_as_supplied(cfg)
    extension = os.path.splitext(source)[1].lower()
    source_kind = (
        "elevation-metres" if extension in (".npy", ".npz")
        else "image-luminance")
    source_level = numeric_source_level(cfg)
    if source_level and source_kind != "elevation-metres":
        raise ValueError('A nonzero source sea level applies only to numeric NPY/NPZ imports')
    coverage = None
    authored_land = None
    snapshot = False
    enclosed_seas = False

    if extension in (".npy", ".npz"):
        loaded = np.load(source, allow_pickle=False)
        if isinstance(loaded, np.lib.npyio.NpzFile):
            if "elevation" not in loaded.files:
                raise ValueError("A completed .npz import needs an elevation grid")
            raw = loaded["elevation"]
            from .terrain_snapshot import read_metadata
            snapshot = read_metadata(loaded) is not None
            if "authored_land" in loaded.files:
                mask = loaded["authored_land"]
                if mask.shape != raw.shape or not np.isin(mask, (0, 1)).all():
                    loaded.close()
                    raise ValueError("Invalid authored land mask")
                authored_land = np.asarray(mask, dtype=bool)
            # A sheet world's own heightmap, back on a sheet: its enclosed
            # seas are seas there (world/import_workshop.py).
            enclosed_seas = "enclosed_seas" in loaded.files and bool(getattr(grid, "plane", False))
            if "coverage" in loaded.files:
                coverage = _resize_float(
                    loaded["coverage"], grid.w, grid.h) >= 0.5
            loaded.close()
        else:
            raw = loaded
        if raw.ndim != 2 or raw.dtype.kind not in 'fiu' or not np.isfinite(raw).all():
            raise ValueError(
                "A numeric heightfield must be a finite two-dimensional array")
        source_shape = tuple(int(v) for v in raw.shape)
        # Translate before conversion to float32/resampling. Otherwise a large
        # source datum can erase small relief before the offset is removed.
        with np.errstate(over='raise', invalid='raise'):
            try:
                relative = np.asarray(raw, dtype=np.float64) - source_level
                # Despike the source at its own resolution before the resize
                # can spread a one-cell spike, then the resampled ground. A
                # saved world's own terrain, or ground kept as supplied, is
                # the author's: its one-cell peaks were drawn, and stay.
                from .dem_despike import despike
                keep_peaks = snapshot or as_supplied
                if not keep_peaks:
                    relative = despike(relative, sea_level=0.0)
                elevation = _resize_float(relative, grid.w, grid.h)
            except FloatingPointError as error:
                raise ValueError('Numeric heightfield exceeds the supported finite elevation range') from error
        if not np.isfinite(elevation).all():
            raise ValueError('Numeric heightfield exceeds the supported finite elevation range')
        # A DEM's one-cell spike becomes a radial bump on every smoother map;
        # despike the resampled ground before its coast is read.
        if not keep_peaks:
            elevation = despike(elevation, sea_level=0.0)
        land = elevation > 0.0
        reconciled_cells = 0
        if snapshot and authored_land is not None:
            # Keep saved dry basins and categorical coasts, while never mixing
            # ocean-floor heights into land (or land heights into ocean) when
            # a preserved foundation moves onto a finer grid. Same-grid data
            # stays exact; no +/-1 m sign reconciliation applies to snapshots.
            authored_land, elevation, _moved = _confirmed_coast(
                authored_land, relative, relative, elevation, grid)
            land = authored_land.copy()
        elif authored_land is not None:
            authored_land, elevation, moved_cells = _confirmed_coast(
                authored_land, raw, relative, elevation, grid)
            land = authored_land.copy()
            # Interpolation of metre heights must not spread water/land into
            # neighbouring categorical cells, especially tiny inland lakes.
            # Reconcile only a sign disagreement. Already consistent supplied
            # heights, even sub-metre land or water, retain their precision.
            reconciled_cells = int(np.count_nonzero(
                (land & (elevation <= 0.0)) | (~land & (elevation >= 0.0))))
            elevation = np.where(land & (elevation <= 0.0), 1.0,
                                 np.where(~land & (elevation >= 0.0), -1.0, elevation))
        # Every downstream altitude, sculpt target and generated completion
        # terrain uses metres above world sea level. Keep the source unchanged
        # on disk and carry its datum in config so rebuilding translates once.
        mapping = {
            "kind": METRES_KIND,
            "source_sea_level_m": source_level,
            "sea_level_m": 0.0,
            "applied_vertical_offset_m": -source_level,
        }
        if authored_land is not None:
            mapping["coastline"] = {
                "source": "confirmed imported land/water mask",
                "resampling": "nearest neighbour",
                "height_resampling": "each side of the coastline from its own cells",
                "height_reconciled_cells": reconciled_cells,
                "conflicting_land_height_m": 1.0,
                "conflicting_water_height_m": -1.0,
                "consistent_heights": "retained",
            }
            if snapshot:
                mapping["coastline"].update(source="saved categorical coastline", height_reconciled_cells=0,
                    conflicting_land_height_m="retained", conflicting_water_height_m="retained")
            if enclosed_seas:
                mapping["coastline"]["enclosed_seas"] = "kept as sea"
            if source_level and not snapshot:
                mapping["coastline"]["moved_with_source_sea_level_cells"] = moved_cells
        if not snapshot and not as_supplied and reference_elevation is not None:
            floor = measured_sea_floor(cfg, grid, elevation, land, reference_elevation, coverage)
            if floor is not None:
                elevation, mapping["sea_floor"] = floor
    else:
        try:
            with Image.open(source) as image:
                source_shape = (int(image.height), int(image.width))
                stored_span = _stored_tone_span(image)
                # A grid cell reads the coast and coverage at its centre.
                # Averaging the ocean colour with adjacent land can move
                # either shore by a whole cell before height calibration.
                size = (grid.w, grid.h)
                scalar = image.mode.startswith("I;16")
                if scalar:
                    # Pillow clips 16-bit greys above 255 when converting to
                    # RGB. Keep float tones through both resampling passes.
                    centres, filtered, coverage = scalar_height_samples(image, size)
                    centres = centres / 65535.0
                    rgb = np.broadcast_to(centres[..., None], centres.shape + (3,))
                    filtered = filtered / 65535.0
                else:
                    source_image = image.convert("RGBA")
                    centres = (source_image if source_image.size == size else
                               source_image.resize(size, Image.Resampling.NEAREST))
                    rgba = np.asarray(centres, dtype=np.float32) / 255.0
                    rgb = rgba[..., :3]
                    coverage = rgba[..., 3] >= 0.5
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read heightfield image: {exc}") from exc

        requested_mode = str(cfg.terrain_image_mode or "auto").strip().lower()
        if requested_mode not in {
                "auto", "heightfield", "land-water", "colour-map",
                "transparent-mask", "hypsometric-map", "contour-map"}:
            raise ValueError(
                "terrain_image_mode must be auto, heightfield, land-water, "
                "colour-map, transparent-mask, hypsometric-map, or contour-map")
        brightness = rgb.mean(axis=2)
        whiteness = ((rgb.max(axis=2) - rgb.min(axis=2)) < 0.13) & (brightness > 0.72)
        blue_water = (((rgb[:, :, 2] - rgb[:, :, 0]) > 0.12)
                      & ((rgb[:, :, 2] - rgb[:, :, 1]) > 0.02))
        detected = None
        if requested_mode == "auto":
            from .import_workshop import detect_kind
            detected = detect_kind({
                "kind": "image", "field": brightness, "rgb": rgb,
                "alpha": coverage.astype(float)})
        detected_kind = detected.get("kind") if detected else ""
        colour_map = requested_mode in {
            "colour-map", "hypsometric-map", "contour-map"} or (
            requested_mode == "auto" and detected
            and detected_kind in {
                "colour-map", "hypsometric-map", "contour-map"})
        transparent_mask = requested_mode == "transparent-mask" or (
            requested_mode == "auto" and detected_kind == "transparent-mask")
        categorical = colour_map or transparent_mask \
            or requested_mode == "land-water" or detected_kind == "land-water" or (
            requested_mode == "auto"
            and float(whiteness.mean()) > 0.03
            and float(blue_water.mean()) > 0.03)
        hypsometric = (requested_mode == "hypsometric-map"
                       or detected_kind == "hypsometric-map")
        relief_rgb = rgb
        if source_shape != (grid.h, grid.w) and (hypsometric or not categorical):
            if scalar:
                relief_rgb = np.broadcast_to(filtered[..., None], filtered.shape + (3,))
            else:
                filtered = source_image.resize(size, Image.Resampling.BILINEAR)
                relief_rgb = np.asarray(filtered, dtype=np.float32)[..., :3] / 255.0
        if not scalar:
            del source_image
        del centres
        interpretation = None
        height_sources = None
        guide_mapping = None
        borrowed_land = False
        if transparent_mask:
            categorical_land = coverage.copy()
            normalized = np.where(
                categorical_land, 0.72, 0.16).astype(np.float32)
            applied_mode = "transparent-mask"
            interpretation = {"method": "image transparency silhouette"}
        elif colour_map:
            from .import_workshop import _colour_map_land, _hypsometric_field
            categorical_land, interpretation = _colour_map_land(rgb)
            if hypsometric:
                normalized = _hypsometric_field(
                    relief_rgb, categorical_land).astype(np.float32)
                applied_mode = "hypsometric-map"
                categorical = False
            else:
                normalized = np.where(
                    categorical_land, 0.72, 0.16).astype(np.float32)
                applied_mode = ("contour-map" if requested_mode == "contour-map"
                                else "colour-map")
        elif categorical:
            from .import_workshop import _land_for_kind
            luminance = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
            if requested_mode == "land-water":
                # Prepared masks are explicit white land / blue water. Their
                # transparent placement margin must never be relearned as
                # the ocean palette, turning the real ocean into land.
                categorical_land = luminance > float(cfg.terrain_sea_level_fraction)
                interpretation = {"method": "explicit light-land mask"}
            else:
                categorical_land, interpretation = _land_for_kind(
                    {"rgb": rgb, "field": luminance}, "land-water",
                    float(cfg.terrain_sea_level_fraction), 0.22, (), auto_mask=True)
            normalized = np.where(categorical_land, 0.72, 0.16).astype(np.float32)
            applied_mode = "land-water"
        else:
            centre_tone = rgb[..., 0] if scalar else (
                rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114)
            normalized = centre_tone
            if relief_rgb is not rgb:
                normalized = relief_rgb[..., 0] if scalar else (
                    relief_rgb[..., 0] * 0.299 + relief_rgb[..., 1] * 0.587
                    + relief_rgb[..., 2] * 0.114)
            applied_mode = "heightfield"
        del relief_rgb

        from .hypsometry import (HYPSOMETRIC_CEILING_SHARE, _latitude_weights,
                                 elevation_from_tone, water_tone)
        sea = float(cfg.terrain_sea_level_fraction)
        gamma = float(cfg.terrain_height_gamma)
        water_line = None
        if categorical or applied_mode == "hypsometric-map":
            # A colour reading already has a coastline; a threshold on the
            # ramp it produced would only be able to disagree with it.
            land = categorical_land
        else:
            if bool(getattr(cfg, "terrain_sea_level_auto", True)):
                # Only the author's sheet carries a water line. A placed
                # canvas's transparent margin is one flat black tone, and
                # read with it that margin is the "clipped floor".
                weights = None
                if coverage is not None and not coverage.all():
                    weights = _latitude_weights(normalized.shape) * coverage
                sea, water_line = water_tone(centre_tone, weights=weights, stated=sea)
            land = centre_tone > sea
            # Keep the interpolated relief wherever it agrees with the drawn
            # coast. At a crossing use the actual source tone on this side.
            if normalized is not centre_tone:
                normalized = np.where((normalized > sea) == land, normalized, centre_tone)
        if plate_guide is not None:
            known_plates = plate_guide["plate_id"] >= 0
            land = np.where(known_plates, plate_guide["authored_land"], land)
            authored_land = plate_guide["authored_land"] & known_plates
        summit_m = float(cfg.terrain_land_max_m)
        if applied_mode == "hypsometric-map":
            # A physical map's tints are shore-to-foothill; its summits are
            # the ranges it paints, which rise from their class below.
            summit_m *= HYPSOMETRIC_CEILING_SHARE
        if categorical and reference_elevation is not None:
            # A colour mask defines coastlines but has no slope to route water
            # across. Reuse the generated tectonic relief *inside* the supplied
            # masks, rescaled separately for land and sea, so rivers have real
            # gradients without moving the author's coastline.
            tone, placement_report = borrowed_tone(
                cfg, grid, land, reference_elevation)
            elevation, calibration = elevation_from_tone(
                tone, land, summit_m=summit_m,
                trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma,
                within=coverage,
                # Borrowed relief is not the author's heights: they drew a
                # coastline. Nothing here is owed the benefit of the doubt.
                correction="always")
            borrowed_land = True
            relief_basis = (
                "author coastline mask with generated tectonic relief rescaled "
                "inside land and water"
                + ("" if placement_report["placement"] == "tectonic"
                   else f", gathered {placement_report['placement']}"))
        else:
            height_range = str(getattr(cfg, "terrain_height_range", "auto") or "auto")
            if applied_mode == "heightfield" and height_range in ("raw", "full", "metres"):
                # The author said how the file's greys are heights, as a
                # terrain tool's file import asks: as stored, stretched to
                # the full range, or between two heights they set.
                from .hypsometry import ranged_elevation
                tones, tone_sea = normalized, sea
                if height_range != "full" and stored_span is not None:
                    # A 16-bit file was stretched to 0..1 on import; raw and
                    # metres read the greys the file actually stored.
                    low, high = stored_span
                    tones = low + normalized * (high - low)
                    tone_sea = low + sea * (high - low)
                elevation, calibration = ranged_elevation(
                    tones, land, mode=height_range, sea_level=tone_sea,
                    summit_m=summit_m, trench_m=float(cfg.terrain_ocean_depth_m),
                    gamma=gamma, low_m=float(cfg.terrain_height_low_m),
                    high_m=float(cfg.terrain_height_high_m))
            elif as_supplied and applied_mode == "heightfield":
                # The author's ramp, measured from the water line they
                # confirmed: no planet curve, nothing re-ranked.
                from .hypsometry import supplied_elevation
                elevation, calibration = supplied_elevation(
                    normalized, land, sea_level=sea, summit_m=summit_m,
                    trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma)
            else:
                elevation, calibration = elevation_from_tone(
                    normalized, land, summit_m=summit_m,
                    trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma,
                    within=coverage,
                    # A colour ramp read off a printed map is an approximation
                    # of somebody's tints, not their heights -- unless the
                    # author asked for exactly what they drew.
                    correction=("never" if as_supplied
                                else "always" if applied_mode == "hypsometric-map"
                                else "as needed"))
            relief_basis = "author image luminance"
            # A side of the picture that is one flat tone carries no heights:
            # land coloured in rather than shaded, or a sea left one blue.
            # Read as it stands it is one flat height -- "it made beautifully
            # sculpted ocean depths, but the land stayed flat". That side is
            # given the relief a mask gets instead; the other keeps the
            # picture's own shading.
            sources = (side_sources(cfg, normalized, land, coverage, precise=scalar or as_supplied)
                       if not categorical else None)
            generated = [side for side, row in (sources or {}).items()
                         if row["source"] == "generated"]
            if generated and reference_elevation is not None:
                tone, placement_report = borrowed_tone(
                    cfg, grid, land, reference_elevation)
                borrowed, borrowed_calibration = elevation_from_tone(
                    tone, land, summit_m=summit_m,
                    trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma,
                    within=coverage, correction="always")
                for side in generated:
                    mask = land if side == "land" else ~land
                    elevation = np.where(mask, borrowed, elevation).astype(np.float32)
                    if side in borrowed_calibration:
                        calibration[side] = borrowed_calibration[side]
                if "land" in generated:
                    borrowed_land = True
                    relief_basis = (
                        "author coastline with generated tectonic relief raised on "
                        "land" + (", and the sea floor shaped too" if "sea" in generated
                                  else ", sea depths read from the image"))
                    if placement_report["placement"] != "tectonic":
                        relief_basis += f", gathered {placement_report['placement']}"
                else:
                    relief_basis = ("author image luminance on land, sea floor "
                                    "shaped from generated tectonic relief")
            elif generated:
                for side in generated:
                    sources[side]["source"] = "picture"
                    sources[side]["note"] = "no generated relief was available to borrow"
            # A side read as a guide keeps the picture's shape at landform
            # scale and takes its ground from CartoVox (world/relief_guide.py).
            guided = [side for side, row in (sources or {}).items()
                      if row["source"] == "guide"]
            if guided and (reference_elevation is None or as_supplied):
                for side in guided:
                    sources[side]["source"] = "picture"
                    sources[side]["note"] = (
                        "ground kept as supplied, so read as drawn" if as_supplied
                        else "no generated relief was available to follow it with")
            elif guided:
                from .relief_guide import guided_tone
                reference = np.asarray(reference_elevation, dtype=np.float64)
                if reference.shape != land.shape:
                    reference = _resize_float(reference, grid.w, grid.h)
                guide_field, guide_mapping = guided_tone(
                    cfg, grid, normalized, land, sea, reference, guided)
                guided_elevation, guided_calibration = elevation_from_tone(
                    guide_field, land, summit_m=summit_m,
                    trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma,
                    within=coverage,
                    # Guided ground is CartoVox's, so it stands on a real
                    # planet's height curve; the drawing's order survives.
                    correction="always")
                for side in guided:
                    mask = land if side == "land" else ~land
                    elevation = np.where(mask, guided_elevation, elevation).astype(np.float32)
                    if side in guided_calibration:
                        calibration[side] = guided_calibration[side]
                words = {"land": "land", "sea": "sea floor"}
                relief_basis = (
                    "author image followed as a guide on the "
                    + " and the ".join(words[side] for side in guided)
                    + ": its shape kept, the ground generated"
                    + ("" if len(guided) == 2 else
                       ", sea floor shaped from generated tectonic relief"
                       if "sea" in generated and reference_elevation is not None else
                       ", land raised from generated tectonic relief"
                       if "land" in generated and reference_elevation is not None else
                       f", {words['sea' if guided == ['land'] else 'land']} read from the image"))
            height_sources = sources
        mapping = {
            "kind": "image tone placed on a hypsometric curve by area rank",
            "requested_image_mode": requested_mode,
            "applied_image_mode": applied_mode,
            "sea_level_fraction": None if categorical else sea,
            "height_gamma": gamma,
            "maximum_land_elevation_m": float(cfg.terrain_land_max_m),
            "maximum_ocean_depth_m": float(cfg.terrain_ocean_depth_m),
            "relief_basis": relief_basis,
            "height_calibration": calibration,
        }
        if water_line is not None:
            mapping["water_line"] = water_line
        if (applied_mode == "heightfield" and not categorical
                and str(getattr(cfg, "terrain_height_range", "auto")) in ("raw", "full", "metres")):
            mapping["kind"] = "image tone read linearly in the height range the author chose"
            mapping["height_range"] = str(cfg.terrain_height_range)
        if mountain_guide is not None:
            if borrowed_land and not as_supplied:
                from .mountain_guide import lay_on_import
                elevation, mapping["mountain_guide"] = lay_on_import(
                    grid, elevation, land, mountain_guide[1], mountain_guide[0],
                    within=coverage)
            else:
                mapping["mountain_guide"] = {
                    "applied": False,
                    "reason": ("your map's own heights place the ground, so the "
                               "mountain guide has no ground of CartoVox's to build on")}
        guided_land = (height_sources or {}).get("land", {}).get("source") == "guide"
        if (borrowed_land or guided_land) and not as_supplied:
            # Relief borrowed into the author's coast keeps the generated
            # world's hollows, and nothing the author drew put them there. No
            # lake may stand on the author's land, so each one was a dry pit
            # that ended every river reaching it: thousands of short strokes,
            # most of a continent draining nowhere. They drain to the sea the
            # way a painted map's do (world/map_intent.py).
            from .map_intent import drain_surface
            elevation = np.asarray(elevation, dtype=np.float32).copy()
            mapping["borrowed_relief_drainage"] = drain_surface(
                elevation, land, within=coverage)
        if categorical and reference_elevation is not None:
            mapping["relief_placement"] = placement_report
        if guide_mapping is not None:
            mapping["relief_guide"] = guide_mapping
        if height_sources is not None:
            mapping["height_sources"] = height_sources
            if (height_sources["land"]["source"] == "generated"
                    and reference_elevation is not None):
                mapping["relief_placement"] = placement_report
        if detected:
            mapping["detected_image_kind"] = detected
        if interpretation:
            mapping["colour_map_interpretation"] = interpretation

    if bool(getattr(cfg, "terrain_complete_world", False)):
        if coverage is None or coverage.all():
            raise ValueError(
                "World completion needs a prepared import coverage mask")
        if reference_elevation is None:
            raise ValueError(
                "World completion needs generated reference terrain")
        reference = np.asarray(reference_elevation, dtype=np.float32)
        if reference.shape != elevation.shape:
            reference = _resize_float(reference, grid.w, grid.h)
        fill = str(getattr(cfg, "terrain_completion_fill", "generated"))
        if fill not in {"generated", "ocean"}:
            raise ValueError("World surroundings must be generated terrain or ocean")
        if fill == "ocean":
            magnitude = np.abs(reference)
            depth = np.clip(magnitude / max(float(np.percentile(magnitude, 97)), 1.0), 0, 1)
            reference = -80.0 - depth * (float(cfg.terrain_ocean_depth_m) - 80.0)
        elevation, transition = complete_terrain(
            elevation, coverage, reference, 0.0)
        if fill == "ocean":
            elevation[~coverage] = np.clip(elevation[~coverage], -float(cfg.terrain_ocean_depth_m), -5.0)
        land = np.where(coverage, land, elevation > 0.0).astype(bool)
        mapping["world_completion"] = {
            "enabled": True,
            "imported_canvas_share": round(float(coverage.mean()), 6),
            "outside_import": "generated tectonic terrain" if fill == "generated" else "ocean",
            "inside_import": "confirmed author terrain",
            "fill": fill,
            "transition": transition,
        }

    # The map's classes, when the import wrote them: painted ranges and ice
    # become relief here; the climate steer happens after the climate runs.
    intent = None
    map_reading_report = None
    biome_author = None
    from .map_intent import (NO_READING, apply_relief, intent_fields, load_sidecar,
                             resize_classes, sidecar_path)
    sidecar = load_sidecar(sidecar_path(source))
    if sidecar is not None:
        classes = resize_classes(sidecar["class_index"], grid.w, grid.h)
        raw_author = sidecar.get("biome_author")
        if raw_author is not None:
            biome_author = resize_classes(
                np.asarray(raw_author, dtype=np.uint8), grid.w, grid.h)
        # A sidecar that only paints biomes must not raise ranges or steer
        # the climate. The class raster is empty; the paint is applied after
        # the climate has run. A sidecar with no biome raster keeps today's
        # path, including an all-unpainted class raster.
        biome_only = (biome_author is not None
                      and not bool(np.any(classes != NO_READING)))
        if not biome_only:
            intent = intent_fields(classes, land, grid, sidecar["class_ids"])
            flags = sidecar.get("flags") or {}
            # A biome guide's classes on this grid, for the biome stage to follow.
            intent["classes"] = classes
            intent["class_ids"] = list(sidecar["class_ids"])
            intent["follow_biomes"] = bool(flags.get("follow_biomes"))
            # Heights from a height guide are the author's: the colours steer the
            # climate but raise no range or ice, and no generated valleys are
            # laid over them. Basins are still drained so rivers reach the sea.
            keep_heights = bool(flags.get("keep_heights"))
            elevation = np.asarray(elevation, dtype=np.float32).copy()
            # Ground kept as supplied is not drained either: its hollows are the
            # author's, and hydrology fills them as lakes on a routing copy.
            land_borrowed = bool(
                (mapping.get("height_sources") or {}).get("land", {}).get("source")
                in ("generated", "guide"))
            if not categorical and reference_elevation is not None and not land_borrowed \
                    and not keep_heights and not as_supplied:
                # A surface read from a map's colours is broad ramp and painted
                # range; it has no valleys, so water runs down its flanks in
                # parallel lines. The generated tectonic relief has the
                # dendritic detail erosion leaves: its fine part is laid over the
                # imported land, gently on lowland and more on highland, without
                # moving the coastline.
                elevation = _with_reference_detail(
                    elevation, land, np.asarray(reference_elevation, dtype=np.float64), grid)
            range_height = float(getattr(cfg, "terrain_range_height_m", 2000.0))
            nothing = np.zeros(land.shape, dtype=bool)
            relief_report = None if as_supplied else apply_relief(
                elevation, land, nothing if keep_heights else intent["ridge"],
                nothing if keep_heights else intent["ice"], grid,
                seed=int(getattr(cfg, "seed", 1) or 1),
                lowland=None if keep_heights else intent["lowland"],
                lakes=intent.get("lakes"), within=coverage, drain=True,
                ridge_height_m=range_height)
            map_reading_report = {
                "classed_land_share": intent["classed_land_share"],
                "heights_kept": keep_heights or as_supplied,
                "biomes_followed": intent["follow_biomes"],
                "relief": relief_report,
                "range_height_m": range_height,
                "sidecar": os.path.basename(sidecar_path(source)),
            }

    # Water the sea does not reach is a lake on the land, painted or not: the
    # hydrology settles it from its own water budget, and it has no ocean
    # tide. Last, so the drainage above still reads it as open water.
    # Real Earth's straits narrower than a cell first: the grid closed them,
    # and the sea behind them must not become land below the datum.
    if getattr(cfg, "real_earth", ""):
        from .earth_coast import reopen_straits
        elevation, land, reopened = reopen_straits(grid, elevation, land)
        if reopened.any():
            mapping["measured_straits"] = {
                "reopened_cells": int(reopened.sum()),
                "source": "Natural Earth 1:10m coast (world/earth_coast.py)"}
    if not snapshot and not enclosed_seas:
        from .sea_basins import lakes_are_land
        land = lakes_are_land(grid, land)
    land_share = float(grid.cell_area_km2[land].sum() / grid.total_area_km2)
    if not land.any() or land.all():
        raise ValueError(
            f"Imported heightfield produces {land_share:.1%} land; adjust the "
            "terrain sea-level fraction so both land and water remain")

    with open(source, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    local_name = f"source_heightfield{extension or '.png'}"
    local_path = os.path.realpath(os.path.join(cfg.out_dir, local_name))
    if source != local_path:
        os.makedirs(cfg.out_dir, exist_ok=True)
        with replacing(local_path) as temp_path:
            shutil.copyfile(source, temp_path)
            from .tectonic_guide import sidecar_path as plate_sidecar, load_sidecar as load_plates, write_sidecar as write_plates
            plate_guide = load_plates(source)
            if plate_guide is not None:
                write_plates(plate_sidecar(local_path), plate_guide)
            else:
                # A replaced foundation cannot inherit the previous file's
                # authored plate geometry or coastline on its next rebuild.
                try:
                    os.unlink(plate_sidecar(local_path))
                except FileNotFoundError:
                    pass
            # Nor its mountain guide; one beside the new source travels.
            from .mountain_guide import sidecar_path as mountain_sidecar
            if os.path.exists(mountain_sidecar(source)):
                shutil.copyfile(mountain_sidecar(source), mountain_sidecar(local_path))
            else:
                try:
                    os.unlink(mountain_sidecar(local_path))
                except FileNotFoundError:
                    pass

    report = {
        "schema_version": 1,
        "kind": "author-supplied heightfield foundation",
        "source_file": local_name,
        "source_sha256": digest,
        "source_kind": source_kind,
        "source_height": source_shape[0],
        "source_width": source_shape[1],
        "simulation_height": int(grid.h),
        "simulation_width": int(grid.w),
        "mapping": mapping,
        "realized_land_fraction": round(land_share, 6),
        "minimum_elevation_m": round(float(elevation.min()), 2),
        "maximum_elevation_m": round(float(elevation.max()), 2),
        "downstream_layers": [
            "climate", "hydrology", "biomes", "settlements", "realms",
            "names", "lore", "cartography",
        ],
        "tectonic_scope": (
            "Generated tectonics fill cells outside the placed author map; "
            "inside its coverage, the confirmed coastline and terrain remain."
            if mapping.get("world_completion") else
            "The author supplied the coastline mask; generated tectonic relief "
            "was rescaled within it."
            if report_mapping_uses_tectonics(mapping) else
            "The generated plate mosaic is a diagnostic overlay. It did not "
            "cause the imported terrain."),
    }
    if map_reading_report is not None:
        report["map_reading"] = map_reading_report
    if authored_land is not None:
        if coverage is not None:
            authored_land &= coverage
        report["water_boundaries"] = {
            "method": "confirmed imported land/water mask",
            "note": "Supplied water boundaries survive resizing; simulated lakes cannot flood confirmed land.",
        }
    if as_supplied:
        # Only written when chosen, so a reconstructed import's report is
        # the one it always was.
        report["ground"] = {
            "choice": "as_supplied",
            "note": ("The imported land and heights are kept as supplied: no "
                     "planet height curve, generated valleys, raised ranges, "
                     "glacial or river wear inside the import."),
        }
    atomic_write_json(os.path.join(cfg.out_dir, "terrain_import.json"), report)
    return TerrainImport(elevation, land.astype(bool), report, local_name,
                         intent, coverage, authored_land, biome_author)


def report_mapping_uses_tectonics(mapping: dict[str, Any]) -> bool:
    return str(mapping.get("relief_basis", "")).startswith("author coastline")
