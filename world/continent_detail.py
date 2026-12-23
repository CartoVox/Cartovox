"""A continent's finer detail, built on demand (docs/continent-maps.md, C8 and C10).

A generated continent keeps its whole frame at the Standard level
(world/continent_generation.py). Its **Fine** and **Finest** levels
(world/continents.py ``LEVELS``: about 3.5 and 1.7 km cells) are built
only where the author asks for them, tile by tile, under a disk budget:

* **The region engine's nested steps.** A Fine tile is a finer step of the
  Standard tiles, a Finest tile one of the Fine tiles, built by the region
  maps' own tasks (world/region_steps.py ``run_nested_tile``, its water
  pass and world/region_surface.py's surface pass): each Standard cell's
  mean is kept exactly, the Standard rivers are its corridors and the
  Standard water bounds every tile edge. Every level shares the frame's
  extent, so a Fine tile's parent blocks are Standard cells, one for one.
* **Only where asked.** ``generate`` builds the tiles of a level under a
  window of the Standard frame (the view on screen), nearest its middle
  first, and the tiles of the level above they read. Their water and
  surface are routed and classified with the tiles already built round
  them; a tile whose neighbours changed is routed again, so what a tile
  holds is a function of the tiles built, in any order.
* **A disk budget.** Tiles stop being added once the level's estimate
  would pass the budget the author set (:data:`DEFAULT_BUDGET_BYTES` until
  they choose one), and the job says how many were left out.
* **Kept while it holds.** ``detail.json`` beside the continent's record
  holds every built tile's digests and what it was built from (the digests
  of the tiles above it, its cut of the world, the strokes on it). Once
  Standard changes (a sculpt, an update) the detail reads out of date: the
  viewer draws Standard there until ``generate`` builds again only the
  tiles whose sources moved. Generating the continent does this itself.
* **Free finer detail** (:func:`free`) removes both finer levels; Standard
  and the world are untouched.

The world and the continent's Standard files are only read: nothing outside
``continents/<n>/fine``, ``continents/<n>/finest`` and ``detail.json`` is
written.
"""

from __future__ import annotations

import hashlib
import functools
import json
import math
import os
import shutil
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from . import continent_generation as cg
from . import continents as cn
from .ui_text import Text

#: Names how the finer levels are built; a change reads every finer level
#: out of date.
ALGORITHM = "continent-detail-1"
RECORD_NAME = "detail.json"
SCHEMA_VERSION = 1
FINER = ("fine", "finest")
STEEP_LEVELS = ("steep_2", "steep_4", "steep_8", "steep_16", "steep_32", "steep_64", "steep_128")
ALL_FINER = FINER + STEEP_LEVELS

#: The disk the finer levels of one continent may take, until the author
#: chooses: enough for a Sketch world's whole continent at Fine.
DEFAULT_BUDGET_BYTES = 2 * 1024 ** 3
#: The budgets the author chooses from, in MB (of 1024 KB, as the panel
#: counts them): the default among them, so the panel's list shows the
#: budget in force, and each a round size there (512 MB, 1.0 GB ... 20.0 GB;
#: decimal megabytes read as 2.0, 4.9 and 19.5 GB beside a 2 GB default the
#: list could not show).
BUDGET_CHOICES_MB = (512, 1024, 2048, 5120, 10240, 20480)
#: Bytes on disk per stored cell of a finer level, for the budget before a
#: tile is built: a finer simulated step's ground, water and surface
#: (region_maps.DISK_BYTES_PER_CELL and the surface's 30 bytes a cell). A
#: built tile's own bytes replace it.
DISK_BYTES_PER_CELL = 106.0
#: Tiles of a level surveyed for its erosion's yardsticks.
SURVEY_TILES = 8


class DetailRefused(Exception):
    """Finer detail cannot be built now (the continent is not generated, or
    is out of date)."""


# ---------------------------------------------------------------------------
# Paths and frames
# ---------------------------------------------------------------------------

def record_path(world_dir: str, number: int) -> str:
    return os.path.join(cg.continent_dir(world_dir, number), RECORD_NAME)


def level_dir(world_dir: str, number: int, level: str) -> str:
    if level not in FINER:
        raise ValueError("Finer detail is fine or finest")
    return os.path.join(cg.continent_dir(world_dir, number), level)


def steps_of(world_dir: str, number: int) -> List[Any]:
    """The continent's levels as the region engine's nested steps: Standard
    (read from the world), Fine (from Standard) and Finest (from Fine), on
    the frame's shared extent. A step's ``factor`` is against the step
    above (the world's cell for Standard)."""
    from .region_maps import StepFrame
    analysis = cn.analyse(world_dir)
    frames = cn._find(analysis, number)["frames"]
    finest = frames["finest"].factor
    out = []
    above = None
    for k, level in enumerate(cn.LEVEL_ORDER):
        cf = frames[level]
        factor = cf.factor if above is None else cf.factor // above.factor
        step = {"step": k, "kind": "simulated", "factor": int(factor),
                "units": int(finest // cf.factor)}
        sf = StepFrame(step, cf.frame, cf.tiles, cf.grid_tiles, cf.reach_km, 0, 0,
                       (cn.TILE_CELLS, cn.TILE_CELLS))
        sf.level = level
        out.append(sf)
        above = cf
    return out


def per_standard(steps: Sequence[Any], level: str) -> int:
    """A level's cells across one Standard cell."""
    index = cn.LEVEL_ORDER.index(level)
    return int(steps[0].units // steps[index].units)


class ContinentLayout:
    """Where each level of a continent keeps its archives, as the region
    engine's tasks ask (region_generation.RegionLayout): Standard's under
    ``standard/``, a finer level's under its own folder. Only tiles built
    are listed."""

    def __init__(self, world_dir: str, number: int):
        self.world_dir, self.number = world_dir, int(number)
        #: A level whose tiles are listed only once their water is routed
        #: (``_build_level``'s early tile), or None.
        self.watered_only: Optional[str] = None

    def tile_path(self, sf, tile_id: str) -> str:
        return cg.tile_path(self.world_dir, self.number, tile_id, sf.level)

    def water_path(self, sf, tile_id: str) -> str:
        return cg.water_path(self.world_dir, self.number, tile_id, sf.level)

    def surface_path(self, sf, tile_id: str) -> str:
        from .continent_surface import surface_path
        return surface_path(self.world_dir, self.number, tile_id, sf.level)

    @functools.cached_property
    def standard_tiles(self) -> list:
        # Standard is an input. Its archives use the cores and halos from
        # the build that wrote them, even if today's tile size differs.
        standard = cn.continent_record(self.world_dir, self.number)
        rows = standard["levels"][cg.LEVEL]["tiles"]
        # These ids become archive paths. Only accept the canonical grid id.
        for tile in rows:
            if tile["id"] != f"{int(tile['row'])}-{int(tile['col'])}":
                raise DetailRefused(Text("A tile is not part of this continent"))
        return rows

    def step_tiles(self, sf) -> list:
        from .region_steps import window_bounds
        out = []
        tiles = self.standard_tiles if sf.step == 0 else sf.tiles
        for tile in tiles:
            path = self.tile_path(sf, tile["id"])
            if not os.path.isfile(path):
                continue
            water = self.water_path(sf, tile["id"])
            if sf.level == self.watered_only and not os.path.isfile(water):
                continue
            surface = self.surface_path(sf, tile["id"])
            out.append({"id": tile["id"], "path": path,
                        "water": water if os.path.isfile(water) else None,
                        "surface": surface if os.path.isfile(surface) else None,
                        "bounds": window_bounds(tile, sf.factor), "core": list(tile["core"])})
        return out


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------

def _empty(budget: int) -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "algorithm": ALGORITHM,
            "budget_bytes": int(budget), "stamp": None, "levels": {}}


def read_record(world_dir: str, number: int) -> Dict[str, Any]:
    """The continent's detail record (an empty one when nothing finer is
    built)."""
    from .manifest import read_json
    stored = read_json(record_path(world_dir, number), None)
    if not isinstance(stored, Mapping) or stored.get("schema_version") != SCHEMA_VERSION:
        return _empty(DEFAULT_BUDGET_BYTES)
    return dict(stored)


def _save(world_dir: str, number: int, record: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(record_path(world_dir, number), record)


def standard_stamp(world_dir: str, number: int,
                   standard: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """What a continent's finer levels are built from, as a digest: its
    Standard tiles' archives, the strokes painted on it and the rules every
    level is built by. None when Standard is not generated and current."""
    from .continent_hydrology import WATER_ALGORITHM
    from .continent_sculpt import digest as edits_digest
    from .continent_sculpt import fold_records
    from .region_generation import TILE_ALGORITHM
    from .region_surface import CONTINENT_ALGORITHM as SURFACE_ALGORITHM
    record = standard if standard is not None else cn.continent_record(world_dir, number)
    if record.get("status") != "generated":
        return None
    tiles = [(t.get("id"), t.get("digest"), t.get("water_digest"), t.get("surface_digest"))
             for t in (record.get("levels") or {}).get(cg.LEVEL, {}).get("tiles") or []]
    key = [ALGORITHM, cg.TERRAIN_ALGORITHM, TILE_ALGORITHM, SURFACE_ALGORITHM, WATER_ALGORITHM,
           edits_digest(fold_records(world_dir)), tiles]
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()[:24]


def disk_bytes(record: Mapping[str, Any]) -> int:
    return int(sum(int(t.get("bytes") or 0) + int(t.get("water_bytes") or 0)
                   + int(t.get("surface_bytes") or 0)
                   for level in (record.get("levels") or {}).values()
                   for t in (level.get("tiles") or {}).values()))


def built_tiles(record: Mapping[str, Any], level: str) -> Dict[str, Dict[str, Any]]:
    """A level's finished tiles (ground, water and surface), by id."""
    tiles = ((record.get("levels") or {}).get(level) or {}).get("tiles") or {}
    return {tile_id: tile for tile_id, tile in tiles.items()
            if tile.get("digest") and tile.get("water_digest") and tile.get("surface_digest")}


def summary(world_dir: str, number: int, standard: Optional[Mapping[str, Any]] = None
            ) -> Dict[str, Any]:
    """What the Continents panel and the viewer say of a continent's finer
    detail: each level's cell, tiles built of tiles listed, the disk it
    takes, the budget, and whether it is current."""
    record = read_record(world_dir, number)
    stamp = standard_stamp(world_dir, number, standard)
    steps = steps_of(world_dir, number)
    levels = {}
    for k, level in enumerate(cn.LEVEL_ORDER[1:], 1):
        sf = steps[k]
        built = built_tiles(record, level)
        levels[level] = {"cell_km": round(sf.frame.cell_km, 6), "per_standard":
                         per_standard(steps, level), "tiles": len(built),
                         "tile_count": len(sf.tiles),
                         "bytes": int(sum(int(t.get("bytes") or 0) + int(t.get("water_bytes")
                                                                          or 0)
                                          + int(t.get("surface_bytes") or 0)
                                          for t in built.values()))}
    # Include sparse software slope-detail micro-patch tiers when built.
    rec_levels = record.get("levels") or {}
    std_cell_km = float(steps[0].frame.cell_km)
    for level in STEEP_LEVELS:
        row = rec_levels.get(level)
        if not isinstance(row, Mapping):
            continue
        built = built_tiles(record, level)
        per = int(row.get("factor") or level.split("_", 1)[1])
        patch_count = int(sum(int(t.get("patches") or 1) for t in built.values()))
        levels[level] = {
            "cell_km": round(float(row.get("cell_km") or (std_cell_km / per)), 6),
            "per_standard": per,
            "tiles": patch_count,
            "chunks": len(built),
            "tile_count": patch_count,
            "kind": "software_steep",
            "bytes": int(sum(int(t.get("bytes") or 0) + int(t.get("water_bytes") or 0)
                             + int(t.get("surface_bytes") or 0)
                             for t in built.values())),
        }
    used = disk_bytes(record)
    current = bool(stamp) and record.get("stamp") == stamp and record.get("algorithm") == ALGORITHM
    built_any = any(row["tiles"] for row in levels.values())
    prev = {"exists": False, "disk_bytes": 0, "timestamp": None, "finest_cell_km": None}
    try:
        from . import continent_slope_detail as csd
        if csd.is_supported_world(world_dir):
            prev = csd.previous_info(world_dir, number)
    except Exception:
        pass
    return {"status": ("none" if not built_any else "current" if current else "out_of_date"),
            "levels": levels, "disk_bytes": used,
            "budget_bytes": int(record.get("budget_bytes") or DEFAULT_BUDGET_BYTES),
            "budget_choices_mb": list(BUDGET_CHOICES_MB),
            "slope_curve": record.get("slope_curve"),
            "slope_curve_active": bool(record.get("slope_curve_active")),
            "previous": prev,
            "revision": revision(record, current)}


def revision(record: Mapping[str, Any], current: bool) -> str:
    """Changes whenever a finer tile is built, freed or goes out of date."""
    tiles = sorted((level, tile_id, t.get("digest"), t.get("water_digest"),
                    t.get("surface_digest"))
                   for level, row in (record.get("levels") or {}).items()
                   for tile_id, t in (row.get("tiles") or {}).items())
    key = json.dumps([ALGORITHM, bool(current), record.get("stamp"), tiles])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def set_budget(world_dir: str, number: int, budget_mb: Any) -> Dict[str, Any]:
    """Keep the author's disk budget for the continent's finer detail."""
    budget = clean_budget(budget_mb)
    record = read_record(world_dir, number)
    record["budget_bytes"] = budget
    _save(world_dir, number, record)
    return summary(world_dir, number)


def clean_budget(budget_mb: Any) -> int:
    try:
        value = int(budget_mb)
    except (TypeError, ValueError):
        raise ValueError("Choose a disk budget in MB") from None
    if value not in BUDGET_CHOICES_MB:
        raise ValueError("Choose one of the disk budgets offered")
    return value * 1024 ** 2


# ---------------------------------------------------------------------------
# Which tiles a request builds
# ---------------------------------------------------------------------------

def tiles_under(sf, window: Optional[Sequence[float]], per: int) -> List[str]:
    """The listed tiles of step ``sf`` whose cores meet ``window`` (rows and
    columns of the Standard frame, ``[r0, r1, c0, c1]``; every tile when
    None), nearest its middle first."""
    if window is None:
        r0, r1, c0, c1 = 0.0, sf.frame.h / per, 0.0, sf.frame.w / per
    else:
        r0, r1, c0, c1 = (float(v) for v in window)
    r0, r1, c0, c1 = r0 * per, r1 * per, c0 * per, c1 * per
    middle = (0.5 * (r0 + r1), 0.5 * (c0 + c1))
    found = []
    for tile in sf.tiles:
        t0, t1, s0, s1 = tile["core"]
        if t0 < r1 and t1 > r0 and s0 < c1 and s1 > c0:
            distance = math.hypot(0.5 * (t0 + t1) - middle[0], 0.5 * (s0 + s1) - middle[1])
            found.append((distance, tile["id"]))
    return [tile_id for _distance, tile_id in sorted(found)]


def parents_needed(sf, above, tile_ids: Iterable[str]) -> List[str]:
    """The tiles of the step above whose cores the tiles ``tile_ids`` of
    ``sf`` read: their windows' parent blocks and the ring of the step
    above's water round them (region_steps.WATER_MARGIN_BLOCKS)."""
    from .region_steps import WATER_MARGIN_BLOCKS, window_bounds
    by_id = {tile["id"]: tile for tile in sf.tiles}
    f = sf.factor
    ring = WATER_MARGIN_BLOCKS
    need = set()
    for tile_id in tile_ids:
        b = window_bounds(by_id[tile_id], f)
        box = (b[0] // f - ring, b[1] // f + ring, b[2] // f - ring, b[3] // f + ring)
        for parent in above.tiles:
            r0, r1, c0, c1 = parent["core"]
            if r0 < box[1] and r1 > box[0] and c0 < box[3] and c1 > box[2]:
                need.add(parent["id"])
    return [tile["id"] for tile in above.tiles if tile["id"] in need]


def _core_cells(sf, tile_id: str) -> int:
    for tile in sf.tiles:
        if tile["id"] == tile_id:
            r0, r1, c0, c1 = tile["core"]
            return int((r1 - r0) * (c1 - c0))
    return 0


# ---------------------------------------------------------------------------
# Mountains and foothills: where a ranges-only build goes
# ---------------------------------------------------------------------------

#: A Standard land cell is part of a range's spine at this height above
#: the sea, or with this much height between the highest and lowest of the
#: 3 x 3 cells round it (a steep coast, a canyon wall).
SPINE_HEIGHT_M = 900.0
SPINE_RELIEF_M = 340.0
#: ...and of its foothills at these.
FOOTHILL_HEIGHT_M = 520.0
FOOTHILL_RELIEF_M = 185.0
#: The plain at the foot of the ranges built with them, as far as this
#: from the nearest spine cell: the piedmont, where the rivers leave the
#: mountains and the fans spread.
APRON_KM = 120.0
#: A tile is the ranges' when this share of its land is spine, or a peak in
#: it stands this high; it is their foothills' and piedmont's at these.
SPINE_SHARE = 0.10
SPINE_PEAK_M = 1950.0
FOOTHILL_SHARE = 0.22
APRON_SHARE = 0.12
FOOTHILL_PEAK_M = 1350.0
#: A tile with less land than this, and fewer than this many land cells,
#: is the open sea's.
OPEN_SEA_SHARE = 0.03
OPEN_SEA_CELLS = 16
#: A Finest mountain build is ringed this far from the spines by Fine
#: tiles, so the cells widen 2x and 2x again (Finest, Fine, Standard)
#: rather than 4x at once.
COLLAR_KM = 225.0
COLLAR_SHARE = 0.06


def _sea_level(world_dir: str) -> float:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        return float(config.get("sea_level_m") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def range_cells(world_dir: str, number: int) -> Dict[str, np.ndarray]:
    """Standard's land cells of the ranges' spines and their foothills, and
    each land cell's distance (km) to the nearest spine cell (inf where the
    continent has none)."""
    import cv2
    from . import continent_views as cv
    fields = cv.arrays(world_dir, number, ("elevation", "land"))
    height = np.asarray(fields["elevation"], dtype=np.float32) - np.float32(_sea_level(world_dir))
    land = np.asarray(fields["land"], dtype=bool)
    padded = np.pad(height, 1, mode="edge")
    rows, cols = height.shape
    around = np.stack([padded[1 + dy:1 + dy + rows, 1 + dx:1 + dx + cols]
                       for dy in (-1, 0, 1) for dx in (-1, 0, 1)])
    relief = around.max(axis=0) - around.min(axis=0)
    spine = land & ((height >= SPINE_HEIGHT_M) | (relief >= SPINE_RELIEF_M))
    foothill = land & ((height >= FOOTHILL_HEIGHT_M) | (relief >= FOOTHILL_RELIEF_M))
    cell_km = float(cn._find(cn.analyse(world_dir), number)["frames"]["standard"].frame.cell_km)
    if spine.any():
        distance = cv2.distanceTransform((~spine).astype(np.uint8), cv2.DIST_L2, 5) * cell_km
    else:
        distance = np.full(height.shape, np.inf, dtype=np.float32)
    return {"spine": spine, "foothill": foothill, "land": land, "height": height,
            "distance_km": distance}


def _touch(a: Sequence[float], b: Sequence[float]) -> bool:
    """Whether two tile cores ``[r0, r1, c0, c1]`` share an edge or a corner."""
    return a[0] <= b[1] and a[1] >= b[0] and a[2] <= b[3] and a[3] >= b[2]


def mountain_tiles(world_dir: str, number: int, sf, per: int, *,
                   apron_km: float = APRON_KM, apron_share: float = APRON_SHARE,
                   ranges: Optional[Mapping[str, np.ndarray]] = None) -> List[str]:
    """The tiles of step ``sf`` (``per`` cells a Standard cell) a
    Mountains and foothills build covers, spines first: the tiles of the
    ranges' spines (or a high peak), then their foothills and the piedmont
    within ``apron_km`` of a spine, then the ring of tiles touching a
    spine tile or two chosen tiles (so a basin among them is built too).
    Open sea is never chosen."""
    ranges = ranges if ranges is not None else range_cells(world_dir, number)
    land, spine, foothill = ranges["land"], ranges["spine"], ranges["foothill"]
    apron = land & (ranges["distance_km"] <= float(apron_km))
    height = ranges["height"]
    rows, cols = land.shape
    stats: Dict[str, tuple] = {}
    spines, slopes = set(), set()
    for order, tile in enumerate(sf.tiles):
        t0, t1, s0, s1 = tile["core"]
        r0, r1 = max(0, int(math.floor(t0 / per))), min(rows, int(math.ceil(t1 / per)))
        c0, c1 = max(0, int(math.floor(s0 / per))), min(cols, int(math.ceil(s1 / per)))
        if r1 <= r0 or c1 <= c0:
            continue
        here = land[r0:r1, c0:c1]
        count = int(here.sum())
        if not count or (float(here.mean()) < OPEN_SEA_SHARE and count < OPEN_SEA_CELLS):
            continue
        spine_share = float(spine[r0:r1, c0:c1][here].mean())
        foot_share = float(foothill[r0:r1, c0:c1][here].mean())
        apron_here = float(apron[r0:r1, c0:c1][here].mean())
        peak = float(height[r0:r1, c0:c1][here].max())
        stats[tile["id"]] = (order, spine_share, apron_here, foot_share, peak, tile["core"])
        if spine_share >= SPINE_SHARE or peak >= SPINE_PEAK_M:
            spines.add(tile["id"])
        elif apron_here >= apron_share or foot_share >= FOOTHILL_SHARE or peak >= FOOTHILL_PEAK_M:
            slopes.add(tile["id"])
    ring = set()
    if spines or slopes:
        spine_cores = [stats[t][5] for t in spines]
        chosen_cores = [stats[t][5] for t in spines | slopes]
        for tile_id, row in stats.items():
            if tile_id in spines or tile_id in slopes:
                continue
            if any(_touch(row[5], core) for core in spine_cores) \
                    or sum(_touch(row[5], core) for core in chosen_cores) >= 2:
                ring.add(tile_id)

    def rank(tile_id):
        order, spine_share, apron_here, foot_share, peak, _core = stats[tile_id]
        tier = 0 if tile_id in spines else 1 if tile_id in slopes else 2
        return (tier, -round(spine_share, 4), -round(apron_here, 4), -round(foot_share, 4),
                -round(peak, 1), order)

    return sorted(spines | slopes | ring, key=rank)


def _shore_grid(land: np.ndarray):
    """Where Standard land meets the sea in a right angle or a straight run.

    ``corners`` marks a grid vertex where the coast turns and does not pass
    straight through. ``h_run`` and ``v_run`` mark an axis-aligned coast
    edge with two more coast edges beside it.
    """
    ground = np.asarray(land, dtype=bool)
    horizontal = ground[:-1, :] != ground[1:, :]
    vertical = ground[:, :-1] != ground[:, 1:]
    straight_h = horizontal[:, :-1] & horizontal[:, 1:]
    straight_v = vertical[:-1, :] & vertical[1:, :]
    corners = ((horizontal[:, :-1] | horizontal[:, 1:])
               & (vertical[:-1, :] | vertical[1:, :])
               & ~straight_h & ~straight_v)
    h_run = horizontal[:, :-2] & horizontal[:, 1:-1] & horizontal[:, 2:]
    v_run = vertical[:-2, :] & vertical[1:-1, :] & vertical[2:, :]
    padded = np.pad(ground, 1, mode="edge")
    surrounded = (padded[1:-1, 1:-1] & padded[:-2, 1:-1] & padded[2:, 1:-1]
                  & padded[1:-1, :-2] & padded[1:-1, 2:])
    coast = ground ^ surrounded
    return coast, corners, h_run, v_run


def _standard_span(core, per: int, height: int, width: int):
    """A finer tile's core as rows and columns of the Standard frame."""
    row0, row1, col0, col1 = (float(v) for v in core)
    top = max(0, int(math.floor(row0 / per)))
    bottom = min(height, max(top + 1, int(math.ceil(row1 / per))))
    left = max(0, int(math.floor(col0 / per)))
    right = min(width, max(left + 1, int(math.ceil(col1 / per))))
    return top, bottom, left, right


def _mask_sum(mask: np.ndarray, top: int, bottom: int, left: int, right: int) -> int:
    if mask.size == 0 or bottom <= top or right <= left:
        return 0
    bottom = min(mask.shape[0], bottom)
    right = min(mask.shape[1], right)
    top = min(max(0, top), bottom)
    left = min(max(0, left), right)
    if bottom <= top or right <= left:
        return 0
    return int(mask[top:bottom, left:right].sum())


#: A shore is listed when the stair-step is long enough to see on Standard:
#: a handful of coast cells, several right angles or a run of three edges,
#: and a score that does not reward a long smooth shore for a few corners.
SHORE_MIN_CELLS = 5
SHORE_MIN_CORNERS = 4
SHORE_MIN_RUNS = 3
SHORE_MIN_SCORE = 1.6
SHORE_CORNER_WEIGHT = 1.35
SHORE_RUN_WEIGHT = 1.75


def blocky_shores(world_dir: str, number: int, level: str = "fine") -> Dict[str, Any]:
    """Standard shore that still steps from cell to cell, and the finer
    tiles that would cover it.

    A tile already built at ``level``, or whose Standard cells are already
    covered by a finer tile, is left out. The list is the most stair-stepped
    first.
    """
    if level not in FINER:
        raise ValueError("Finer detail is fine or finest")
    from .continent_views import arrays
    record = read_record(world_dir, number)
    steps = steps_of(world_dir, number)
    land = np.asarray(arrays(world_dir, number, ("land",))["land"], dtype=bool)
    height, width = land.shape
    if height < 4 or width < 4:
        return {"level": level, "count": 0, "tiles": []}
    coast, corners, h_run, v_run = _shore_grid(land)
    covered = np.zeros(land.shape, dtype=bool)
    for name in FINER:
        per = per_standard(steps, name)
        built = set(built_tiles(record, name))
        step = steps[cn.LEVEL_ORDER.index(name)]
        for tile in step.tiles:
            if tile["id"] not in built:
                continue
            top, bottom, left, right = _standard_span(tile["core"], per, height, width)
            covered[top:bottom, left:right] = True
    open_coast = coast & ~covered
    open_corners = corners & ~covered[:corners.shape[0], :corners.shape[1]]
    open_h = h_run & ~covered[:h_run.shape[0], :h_run.shape[1]]
    open_v = v_run & ~covered[:v_run.shape[0], :v_run.shape[1]]
    target = steps[cn.LEVEL_ORDER.index(level)]
    per = per_standard(steps, level)
    built_here = set(built_tiles(record, level))
    items = []
    for tile in target.tiles:
        if tile["id"] in built_here:
            continue
        top, bottom, left, right = _standard_span(tile["core"], per, height, width)
        patch = land[top:bottom, left:right]
        if patch.size == 0 or patch.all() or not patch.any():
            continue
        if not (~covered[top:bottom, left:right]).any():
            continue
        coast_cells = _mask_sum(open_coast, top, bottom, left, right)
        if coast_cells < SHORE_MIN_CELLS:
            continue
        stair_corners = _mask_sum(open_corners, top, max(top, bottom - 1), left, max(left, right - 1))
        straight_runs = (_mask_sum(open_h, top, max(top, bottom - 1), left, max(left, right - 2))
                         + _mask_sum(open_v, top, max(top, bottom - 2), left, max(left, right - 1)))
        if stair_corners < SHORE_MIN_CORNERS and straight_runs < SHORE_MIN_RUNS:
            continue
        score = round((stair_corners * SHORE_CORNER_WEIGHT + straight_runs * SHORE_RUN_WEIGHT)
                      / max(3.5, math.sqrt(coast_cells)), 2)
        if score < SHORE_MIN_SCORE:
            continue
        row0, row1, col0, col1 = (float(v) for v in tile["core"])
        items.append({
            "tile_id": tile["id"],
            "score": score,
            "coast_cells": coast_cells,
            "stair_corners": stair_corners,
            "straight_runs": straight_runs,
            "fx0": round(col0 / target.frame.w, 5),
            "fy0": round(row0 / target.frame.h, 5),
            "fx1": round(min(1.0, col1 / target.frame.w), 5),
            "fy1": round(min(1.0, row1 / target.frame.h), 5),
        })
    items.sort(key=lambda row: (-row["score"], -row["stair_corners"], row["tile_id"]))
    return {"level": level, "count": len(items), "tiles": items}


def plan(world_dir: str, number: int, level: str, window: Optional[Sequence[float]] = None,
         budget_bytes: Optional[int] = None, *,
         tile_ids: Optional[Sequence[str]] = None,
         mountains: bool = False) -> Dict[str, Any]:
    """What a request for ``level`` under ``window`` would build: the new
    tiles of each finer level (the level's own, and for Finest the Fine
    tiles they read), within the disk budget, and its estimate.

    ``mountains`` builds the whole continent's ranges, foothills and
    piedmont (:func:`mountain_tiles`) instead of a window; at Finest it
    rings them with a collar of Fine tiles out to :data:`COLLAR_KM`."""
    if level not in FINER:
        raise ValueError("Finer detail is fine or finest")
    record = read_record(world_dir, number)
    budget = int(budget_bytes if budget_bytes is not None
                 else record.get("budget_bytes") or DEFAULT_BUDGET_BYTES)
    steps = steps_of(world_dir, number)
    index = cn.LEVEL_ORDER.index(level)
    have = {name: set(built_tiles(record, name)) for name in FINER}
    per = per_standard(steps, level)
    if tile_ids is not None:
        chosen = {str(tile_id) for tile_id in tile_ids}
        known = {tile["id"] for tile in steps[index].tiles}
        if not chosen or chosen - known:
            raise ValueError(Text("A tile is not part of this continent"))
        wanted = [tile["id"] for tile in steps[index].tiles if tile["id"] in chosen]
    elif mountains:
        ranges = range_cells(world_dir, number)
        wanted = mountain_tiles(world_dir, number, steps[index], per, ranges=ranges)
    else:
        wanted = tiles_under(steps[index], window, per)
    room = budget - disk_bytes(record)
    new: Dict[str, List[str]] = {"fine": [], "finest": []}
    left_out = 0
    for tile_id in wanted:
        if tile_id in have[level]:
            continue
        cost = {level: [tile_id]}
        if level == "finest":
            cost["fine"] = [parent for parent in parents_needed(steps[2], steps[1], [tile_id])
                            if parent not in have["fine"] and parent not in new["fine"]]
        bytes_ = sum(_core_cells(steps[cn.LEVEL_ORDER.index(name)], t) * DISK_BYTES_PER_CELL
                     for name, ids in cost.items() for t in ids)
        if bytes_ > room:
            left_out += 1
            continue
        room -= bytes_
        for name, ids in cost.items():
            new[name].extend(ids)
    collar = 0
    if mountains and level == "finest" and wanted:
        # The Fine collar: the cells step 2x at each seam, never 4x.
        for tile_id in mountain_tiles(world_dir, number, steps[1], per_standard(steps, "fine"),
                                      apron_km=COLLAR_KM, apron_share=COLLAR_SHARE,
                                      ranges=ranges):
            if tile_id in have["fine"] or tile_id in new["fine"]:
                continue
            bytes_ = _core_cells(steps[1], tile_id) * DISK_BYTES_PER_CELL
            if bytes_ > room:
                left_out += 1
                continue
            room -= bytes_
            new["fine"].append(tile_id)
            collar += 1
    cells = {name: sum(_core_cells(steps[cn.LEVEL_ORDER.index(name)], t) for t in ids)
             for name, ids in new.items()}
    return {"level": level, "new": new, "left_out": left_out, "wanted": len(wanted),
            "collar": collar, "mountains": bool(mountains), "budget_bytes": budget,
            "used_bytes": disk_bytes(record),
            "estimate_bytes": int(sum(cells.values()) * DISK_BYTES_PER_CELL),
            "cells": cells}


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------

def generate(world_dir: str, number: int, level: Optional[str] = "fine",
             window: Optional[Sequence[float]] = None, *,
             budget_bytes: Optional[int] = None,
             tile_ids: Optional[Sequence[str]] = None,
             mountains: bool = False,
             progress: Optional[Callable[[float, str], None]] = None,
             stop: Optional[Callable[[], bool]] = None, log: Optional[Callable[[str], None]] = None,
             workers: Optional[int] = None) -> Dict[str, Any]:
    """Build ``level`` (fine or finest) of continent ``number`` under
    ``window`` (rows and columns of its Standard frame; the whole continent
    when None), within the disk budget, and bring every finer tile already
    built up to date. ``level`` None only brings them up to date. Returns
    the job's account: the tiles built, kept and left out for the budget,
    and the summary."""
    from . import region_generation as rg
    from . import region_maps as rm
    from . import region_steps as rs
    from . import region_surface as rsf
    from .continent_hydrology import WATER_ALGORITHM
    from .continent_sculpt import fold_records
    from .manifest import read_json
    progress = progress or (lambda _fraction, _label: None)
    stop = stop or (lambda: False)
    log = log or (lambda _line: None)
    started = time.perf_counter()
    standard = cn.continent_record(world_dir, number)
    stamp = standard_stamp(world_dir, number, standard)
    if stamp is None:
        raise DetailRefused("Generate the continent map, or update it, before adding finer "
                            "detail")
    record = read_record(world_dir, number)
    if record.get("algorithm") != ALGORITHM:
        # Built by other rules: nothing of it is kept.
        free(world_dir, number)
        record = _empty(record.get("budget_bytes") or DEFAULT_BUDGET_BYTES)
    if record.get("stamp") != stamp:
        _drop_slope_tiers(world_dir, number, record)
    if budget_bytes is not None:
        record["budget_bytes"] = int(budget_bytes)
    asked = plan(world_dir, number, level, window, record["budget_bytes"],
                 tile_ids=tile_ids, mountains=mountains) if level else {
        "new": {"fine": [], "finest": []}, "left_out": 0, "wanted": 0}
    steps = steps_of(world_dir, number)
    layout = ContinentLayout(world_dir, number)
    analysis = cn.analyse(world_dir)
    continent = cn._find(analysis, number)
    progress(0.01, Text("Reading the world for the finer detail…"))
    inputs = _world_inputs(world_dir, number, analysis, continent, fold_records(world_dir), stamp)
    edits = inputs["edits"]
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    seed = cg.continent_seed(int(config.get("seed") or 0), number)
    record["stamp"] = stamp
    record["algorithm"] = ALGORITHM
    room = rm.machine_room(world_dir)
    counts: Dict[str, Dict[str, int]] = {}
    sizes = {name: len(set(built_tiles(record, name)) | set(asked["new"][name]))
             for name in FINER}
    total = max(1, sum(sizes.values()))
    done_before = 0
    for k, name in enumerate(cn.LEVEL_ORDER[1:], 1):
        tiles = sorted(set(((record.get("levels") or {}).get(name) or {}).get("tiles") or {})
                       | set(asked["new"][name]))
        if not tiles:
            continue
        share = sizes[name] / total
        base = done_before / total

        def step_progress(fraction, label, base=base, share=share):
            progress(0.03 + 0.95 * (base + share * fraction), label)

        # The level asked for shows the new tile nearest the middle of the
        # view first (``_build_level`` ``first``).
        first = asked["new"][name][0] if name == level and asked["new"][name] else None
        with cg.shared_tile_workers():
            counts[name] = _build_level(world_dir, number, steps, k, tiles, record, inputs,
                                        edits, seed, layout, room, workers, step_progress,
                                        stop, log, rg, rm, rs, rsf, WATER_ALGORITHM,
                                        first=first)
        done_before += sizes[name]
    _save(world_dir, number, record)
    out = summary(world_dir, number, standard)
    seconds = round(time.perf_counter() - started, 3)
    progress(1.0, Text("The finer detail is ready"))
    return {"level": level, "counts": counts, "left_out": asked["left_out"],
            "wanted": asked["wanted"], "seconds": seconds, "summary": out}


#: How long the world as the finer tiles read it is kept after a job, so
#: the next place the author looks at does not read the world again.
INPUTS_KEPT_SECONDS = 300.0
_INPUTS_LOCK = threading.Lock()
_INPUTS: Dict[str, Any] = {"key": None, "inputs": None, "timer": None}


def _world_signature(world_dir: str) -> tuple:
    """The world's own files as they stand (name, size, time): a rebuild,
    an edit or a new configuration changes it."""
    rows = []
    with os.scandir(world_dir) as entries:
        for entry in entries:
            if entry.is_file(follow_symlinks=False):
                info = entry.stat(follow_symlinks=False)
                rows.append((entry.name, info.st_size, info.st_mtime_ns))
    return tuple(sorted(rows))


def _forget_inputs() -> None:
    with _INPUTS_LOCK:
        _INPUTS.update(key=None, inputs=None, timer=None)


def _world_inputs(world_dir: str, number: int, analysis, continent,
                  edits: Sequence[Mapping[str, Any]], stamp: str) -> Dict[str, Any]:
    """``continent_generation.world_inputs`` for the continent, kept for
    :data:`INPUTS_KEPT_SECONDS` after its last job while the world's files
    and the continent's Standard hold. The tiles only read it; each job is
    given its own top-level copy."""
    key = (os.path.realpath(world_dir), int(number), stamp, _world_signature(world_dir))
    with _INPUTS_LOCK:
        held = _INPUTS["inputs"] if _INPUTS["key"] == key else None
        if _INPUTS["timer"] is not None:
            _INPUTS["timer"].cancel()
            _INPUTS["timer"] = None
    if held is None:
        held = cg.world_inputs(world_dir, analysis["grid"],
                               analysis["labels"] == continent["label"], edits)
    timer = threading.Timer(INPUTS_KEPT_SECONDS, _forget_inputs)
    timer.daemon = True
    with _INPUTS_LOCK:
        _INPUTS.update(key=key, inputs=held, timer=timer)
    timer.start()
    return {**held, "fields": dict(held["fields"]), "edits": list(held["edits"])}


def _build_level(world_dir, number, steps, k, tile_ids, record, inputs, edits, seed, layout,
                 room, workers, progress, stop, log, rg, rm, rs, rsf, water_algorithm,
                 first=None):
    """Build, route and classify the tiles ``tile_ids`` of finer step ``k``
    (keeping each whose sources hold), and route and classify again the
    built tiles round them whose neighbours changed. A new tile ``first``
    is finished before the others' water and life."""
    sf = steps[k]
    level = sf.level
    entry = record.setdefault("levels", {}).setdefault(level, {"tiles": {}})
    entry.update({"factor": sf.factor, "cell_km": round(sf.frame.cell_km, 9)})
    tiles = entry.setdefault("tiles", {})
    by_id = {tile["id"]: tile for tile in sf.tiles}
    wanted = [by_id[tile_id] for tile_id in tile_ids if tile_id in by_id]
    seed_k = rg.step_seed(seed, k)
    above = steps[k - 1]
    above_digests = _digests(layout, above, record)

    def pool(count):
        if workers is not None:
            return int(workers)
        return rm.step_workers(sf, max(1, count), room)[0]

    def tasks_for(mode, chosen, scales):
        return rg._nested_tasks(world_dir, "", level, steps, k, inputs, scales, mode, chosen,
                                seed_k, edits, layout=layout)

    def publish():
        _save(world_dir, number, record)

    # -- the level's yardsticks, from a few of its tiles -------------------
    # Fine is surveyed over its whole listing (Standard lies under all of
    # it); Finest over the tiles whose Fine tiles are built, at its first
    # build, and kept while Standard holds.
    survey = entry.get("survey") or {}
    if survey.get("stamp") != record["stamp"] or not entry.get("scales"):
        built_above = set(above_digests)
        candidates = [tile for tile in sf.tiles if k == 1 or set(
            parents_needed(sf, above, [tile["id"]])) <= built_above]
        sample = rs.survey_sample(candidates or wanted, SURVEY_TILES)
        results: List[Dict[str, Any]] = []
        progress(0.0, Text("Measuring the ground for {level} detail", level=level))
        cg._run_all(tasks_for("survey", sample, {}), pool(len(sample)), results.append, stop,
                    log, runner=rs.run_nested_tile)
        counts = np.zeros(cg.SURVEY_BINS.size - 1, dtype=np.int64)
        below = 0
        for result in results:
            counts += np.asarray(result["counts"], dtype=np.int64)
            below += int(result["below"])
        entry["scales"] = {"relief_m": cg.yardstick(rs.tile_relief(results)),
                           "power": cg.yardstick(cg._percentile(counts, below, 99.0))}
        entry["survey"] = {"stamp": record["stamp"], "tiles": [t["id"] for t in sample]}
        publish()
    scales = entry["scales"]

    # -- ground --------------------------------------------------------------
    build = {task["tile"]["id"]: task for task in tasks_for("build", wanted, scales)}
    keys = {tile_id: cg.task_key(task, _parents_of(task, above_digests))
            for tile_id, task in build.items()}
    todo = [build[t["id"]] for t in wanted
            if not (tiles.get(t["id"], {}).get("key") == keys[t["id"]]
                    and cg.file_digest(layout.tile_path(sf, t["id"]))
                    == tiles.get(t["id"], {}).get("digest"))]
    built: List[str] = []

    def built_one(result):
        tiles[result["id"]] = {"digest": result["digest"], "bytes": result["bytes"],
                               "cells": result["cells"], "seconds": result["seconds"],
                               "key": keys[result["id"]]}
        built.append(result["id"])
        publish()
        progress(0.6 * len(built) / max(1, len(todo)),
                 Text("Building {level} detail: tile {done} of {total}", level=level,
                      done=len(built), total=len(todo)))

    try:
        cg._run_all(todo, pool(len(todo)), built_one, stop, log, runner=rs.run_nested_tile)
    finally:
        publish()

    own = {t["id"]: t for t in layout.step_tiles(sf)}
    present = [by_id[tile_id] for tile_id in sorted(own) if tile_id in tiles]
    watered: List[str] = []
    classified: List[str] = []

    # -- water: every built tile whose ground round it changed --------------
    def water_pass(chosen, low, high, routed=None):
        water = {task["tile"]["id"]: task for task in tasks_for("water", chosen, scales)}
        water_keys = {tile_id: cg.task_key(task, {
            **_parents_of(task, above_digests),
            **{f"own:{other}": tiles.get(other, {}).get("digest")
               for other, _path in task["water"]["archives"]}})
            for tile_id, task in water.items()}
        thirsty = [water[t["id"]] for t in chosen
                   if not (tiles[t["id"]].get("water_key") == water_keys[t["id"]]
                           and tiles[t["id"]].get("water_algorithm") == water_algorithm
                           and cg.file_digest(layout.water_path(sf, t["id"]))
                           == tiles[t["id"]].get("water_digest"))]
        for task in thirsty:
            for name in ("water_digest", "surface_digest", "surface_key"):
                tiles[task["tile"]["id"]].pop(name, None)
        done: List[str] = []

        def watered_one(result):
            tiles[result["id"]].update({"water_digest": result["digest"],
                                        "water_bytes": result["bytes"],
                                        "water_algorithm": water_algorithm,
                                        "water_key": water_keys[result["id"]]})
            done.append(result["id"])
            watered.append(result["id"])
            publish()
            progress(low + (high - low) * len(done) / max(1, len(thirsty)),
                     Text("Routing the rivers of {level} detail: tile {done} of {total}", level=level,
                          done=len(done), total=len(thirsty)))
            if routed is not None:
                routed(result["id"])

        try:
            cg._run_all(thirsty, pool(len(thirsty)), watered_one, stop, log,
                        runner=rs.run_nested_tile)
        finally:
            publish()

    # -- surface and life ------------------------------------------------------
    def surface_pass(chosen, low, high):
        surface = {task["tile"]["id"]: task for task in rsf.tasks(
            world_dir, "", level, steps, k, inputs, scales, chosen, seed_k, layout=layout)}
        surface_keys = {tile_id: cg.task_key(task, {
            **_parents_of(task, above_digests),
            **{f"own:{other}": f"{tiles.get(other, {}).get('digest')}|"
                               f"{tiles.get(other, {}).get('water_digest')}"
               for other, _path in task["surface"]["archives"]}})
            for tile_id, task in surface.items()}
        bare = [surface[t["id"]] for t in chosen
                if not (tiles[t["id"]].get("surface_key") == surface_keys[t["id"]]
                        and cg.file_digest(layout.surface_path(sf, t["id"]))
                        == tiles[t["id"]].get("surface_digest"))]
        done: List[str] = []

        def surfaced_one(result):
            tiles[result["id"]].update({"surface_digest": result["digest"],
                                        "surface_bytes": result["bytes"],
                                        "surface_key": surface_keys[result["id"]]})
            done.append(result["id"])
            classified.append(result["id"])
            publish()
            progress(low + (high - low) * len(done) / max(1, len(bare)),
                     Text("Classifying the ground and life of {level} detail: tile {done} of {total}",
                          level=level, done=len(done), total=len(bare)))

        try:
            cg._run_all(bare, pool(len(bare)), surfaced_one, stop, log, runner=rsf.runner(k))
        finally:
            publish()

    def early(tile_id):
        # The tile nearest the middle of the view, its water routed (the
        # first sent to the workers), is classified at once against the
        # neighbours whose water is in, while the workers route the rest:
        # the map shows it then, and it is classified again at the end.
        if tile_id != first:
            return
        layout.watered_only = level
        try:
            surface_pass([by_id[first]], 0.6, 0.65)
        finally:
            layout.watered_only = None

    if first in built and len(present) > 1:
        water_pass(sorted(present, key=lambda t: t["id"] != first), 0.65, 0.85, early)
    else:
        water_pass(present, 0.6, 0.85)
    surface_pass(present, 0.85, 1.0)
    log(f"[continent] {level} detail: {len(built)} tiles built, "
        f"{len(wanted) - len(built)} kept, {len(watered)} watered, {len(classified)} classified")
    return {"built": len(built), "kept": len(wanted) - len(built), "watered": len(watered),
            "classified": len(classified)}


def _digests(layout: ContinentLayout, sf, record: Mapping[str, Any]) -> Dict[str, str]:
    """The digests of a step's built tiles (what a finer tile reads of
    them): Standard's from the continent's record, a finer level's from
    the detail record."""
    if sf.step == 0:
        return {t["id"]: f"{t.get('digest')}|{t.get('water_digest')}|{t.get('surface_digest')}"
                for t in layout.standard_tiles if t.get("digest")}
    rows = built_tiles(record, sf.level)
    return {tile_id: f"{t.get('digest')}|{t.get('water_digest')}|{t.get('surface_digest')}"
            for tile_id, t in rows.items()}


def _parents_of(task: Mapping[str, Any], digests: Mapping[str, str]) -> Dict[str, str]:
    return {f"up:{t['id']}": digests.get(t["id"]) for t in task["parent"]["tiles"]}


def _drop_slope_tiers(world_dir: str, number: int, record: Dict[str, Any]) -> None:
    """Forget the slope tiers of a record whose Standard has changed: they
    are cut from it whole, and under its new stamp they would draw the old
    ground over the new. The author's curve stays in the record."""
    levels = record.get("levels") or {}
    if not any(name in levels for name in STEEP_LEVELS):
        return
    record["levels"] = {name: row for name, row in levels.items() if name not in STEEP_LEVELS}
    record["slope_curve_active"] = False
    _save(world_dir, number, record)
    shutil.rmtree(os.path.join(cg.continent_dir(world_dir, number), "steep"), ignore_errors=True)


def has_detail(world_dir: str, number: int) -> bool:
    """Whether any finer tile of the continent is built."""
    record = read_record(world_dir, number)
    return any(((record.get("levels") or {}).get(name) or {}).get("tiles") for name in ALL_FINER)


def update(world_dir: str, number: int, **kwargs) -> Optional[Dict[str, Any]]:
    """Bring the finer tiles already built up to date with Standard (after a
    sculpt, an update), the slope tiers with the curve the author chose; None
    when there are none."""
    if not has_detail(world_dir, number):
        return None
    record = read_record(world_dir, number)
    curve = record.get("slope_curve") if any(built_tiles(record, name) for name in STEEP_LEVELS) else None
    if not curve or record.get("stamp") == standard_stamp(world_dir, number):
        return generate(world_dir, number, None, None, **kwargs)
    from .continent_slope_detail import generate_slope_detail
    progress = kwargs.pop("progress", None) or (lambda _fraction, _label: None)
    out = generate(world_dir, number, None, None,
                   progress=lambda fraction, label: progress(0.3 * fraction, label), **kwargs)
    built = generate_slope_detail(
        world_dir, number, {**curve, "keep_existing_base": True}, stop=kwargs.get("stop"),
        log=kwargs.get("log"), progress=lambda fraction, label: progress(0.3 + 0.7 * fraction, label))
    return {**out, "summary": built["detail"]}


def run_job(handle, world_dir: str, number: int, level: Optional[str],
            window: Optional[Sequence[float]], budget_bytes: Optional[int] = None,
            tile_ids: Optional[Sequence[str]] = None, mountains: bool = False) -> None:
    """The background job behind ``POST …/continents/{n}/detail``."""
    from .jobs import GenerationCancelled
    try:
        result = generate(world_dir, number, level, window, budget_bytes=budget_bytes,
                          tile_ids=tile_ids, mountains=mountains,
                          progress=handle.progress, log=handle.log, stop=handle.stop_requested)
    except (GenerationCancelled, cg.GenerationStopped) as exc:
        handle.cancelled(exc, Text("Stopped; the finished tiles are kept"),
                         "[continent] stopped; the finished finer tiles are kept")
        return
    except Exception as exc:
        handle.fail(exc, Text("The finer detail failed: {error}", error=str(exc)))
        return
    message = ("The finer detail is ready" if not result["left_out"] else
               "The finer detail is ready; the disk budget left out "
               f"{result['left_out']} of {result['wanted']} tiles")
    handle.complete(message, outputs={"continent": int(number), **result})


# ---------------------------------------------------------------------------
# Freeing
# ---------------------------------------------------------------------------

def free(world_dir: str, number: int) -> Dict[str, Any]:
    """Remove the continent's finer levels and their record (they are built
    again on demand); Standard and the world are untouched. The budget the
    author chose is kept."""
    record = read_record(world_dir, number)
    freed = disk_bytes(record)
    for level in FINER:
        shutil.rmtree(level_dir(world_dir, number, level), ignore_errors=True)
    shutil.rmtree(os.path.join(cg.continent_dir(world_dir, number), "steep"), ignore_errors=True)
    if os.path.isfile(record_path(world_dir, number)):
        _save(world_dir, number, _empty(record.get("budget_bytes") or DEFAULT_BUDGET_BYTES))
    with _LOCK:
        _STATES.clear()
    return {"number": int(number), "freed_bytes": int(freed)}


# ---------------------------------------------------------------------------
# Reading (the viewer)
# ---------------------------------------------------------------------------

_LOCK = threading.RLock()
_STATES: Dict[tuple, tuple] = {}


def state(world_dir: str, number: int) -> Optional[Dict[str, Any]]:
    """What the viewer reads of a continent's finer detail while it is
    current: each built level's step, its factor over Standard and its
    tiles (as region_steps.read_window reads them), and the revision; None
    when nothing finer is built or it is out of date. Kept until the detail
    record or Standard's record changes."""
    world_dir = os.path.realpath(world_dir)
    paths = (record_path(world_dir, number), cn.record_path(world_dir, number))
    try:
        stamps = tuple(os.stat(path).st_mtime_ns for path in paths)
    except OSError:
        return None
    key = (world_dir, int(number))
    with _LOCK:
        held = _STATES.get(key)
        if held and held[0] == stamps:
            return held[1]
    found = _state(world_dir, number)
    with _LOCK:
        _STATES[key] = (stamps, found)
        while len(_STATES) > 16:
            _STATES.pop(next(iter(_STATES)))
    return found


def _state(world_dir: str, number: int) -> Optional[Dict[str, Any]]:
    record = read_record(world_dir, number)
    if not any(built_tiles(record, name) for name in ALL_FINER):
        return None
    if record.get("stamp") != standard_stamp(world_dir, number) \
            or record.get("algorithm") != ALGORITHM:
        return None
    steps = steps_of(world_dir, number)
    layout = ContinentLayout(world_dir, number)
    levels = []
    for k, level in enumerate(cn.LEVEL_ORDER[1:], 1):
        built = built_tiles(record, level)
        if not built:
            continue
        sf = steps[k]
        listed = [t for t in layout.step_tiles(sf) if t["id"] in built
                  and t["water"] and t["surface"]]
        if not listed:
            continue
        per = per_standard(steps, level)
        cores = [[c / per for c in t["core"]] for t in listed]
        levels.append({"level": level, "step": sf, "per": per, "tiles": listed,
                       "cores": cores,
                       "feather": feather((steps[0].frame.h, steps[0].frame.w), cores,
                                          steps[0].frame.cell_km,
                                          seed=_feather_seed(world_dir, number, k))})
    # Append sparse software slope-detail micro-patch tiers in ascending resolution.
    std_frame = steps[0].frame
    rec_levels = record.get("levels") or {}
    from types import SimpleNamespace
    from .frames import LAEAFrame
    steep_base = os.path.join(cg.continent_dir(world_dir, number), "steep")
    for level in STEEP_LEVELS:
        built = built_tiles(record, level)
        if not built:
            continue
        per = int((rec_levels.get(level) or {}).get("factor") or level.split("_", 1)[1])
        tier_dir = os.path.join(steep_base, str(per))
        listed = []
        cores = []
        for tile_id, info in sorted(built.items()):
            path = os.path.join(tier_dir, f"{tile_id}.npz")
            if not os.path.isfile(path):
                continue
            bounds = info.get("bounds")
            if not bounds or len(bounds) != 4:
                continue
            listed.append({
                "id": tile_id,
                "path": path,
                "water": None,
                "surface": None,
                "bounds": [int(v) for v in bounds],
                "core": [int(v) for v in bounds],
            })
            active_cores = info.get("active_cores") or [bounds]
            for ac in active_cores:
                cores.append([c / per for c in ac])
        if not listed:
            continue
        tier_frame = LAEAFrame(
            std_frame.lat0, std_frame.lon0, std_frame.cell_km / per,
            std_frame.w * per, std_frame.h * per, std_frame.radius_km,
            x_min_km=std_frame.x_min_km, y_max_km=std_frame.y_max_km,
        )
        sf = SimpleNamespace(frame=tier_frame, level=level, factor=2)
        # Software slope tiers self-taper via continuous blend weight alpha(theta).
        levels.append({"level": level, "step": sf, "per": per, "tiles": listed,
                       "cores": cores, "feather": None, "kind": "software_steep"})
    if not levels:
        # Auto-feed Ringworld World Map's unified adaptive world_steep mesh when present.
        try:
            from . import flat_closer
            from . import world_slope_detail as wsd
            sheet = flat_closer.sheet_for(world_dir)
            ws = wsd.state(world_dir) if sheet is not None else None
            if ws is not None:
                std_f = steps[0].frame
                w_info = ws.get("grid") or {}
                w_cell_km = float(w_info.get("cell_km") or std_f.cell_km)
                for wrow in ws["levels"]:
                    tier_km = float(wrow["cell_km"])
                    if tier_km >= std_f.cell_km * 0.98:
                        continue
                    rel_per = max(2, int(2 ** round(math.log2(std_f.cell_km / max(tier_km, 1e-6)))))
                    tier_frame = LAEAFrame(
                        std_f.lat0, std_f.lon0, std_f.cell_km / rel_per,
                        std_f.w * rel_per, std_f.h * rel_per, std_f.radius_km,
                        x_min_km=std_f.x_min_km, y_max_km=std_f.y_max_km,
                    )
                    sf = SimpleNamespace(frame=tier_frame, level=wrow["level"], factor=2)
                    levels.append({
                        "level": wrow["level"], "step": sf, "per": rel_per,
                        "tiles": [], "cores": [[0.0, float(std_f.h), 0.0, float(std_f.w)]],
                        "feather": None, "kind": "world_steep_virtual",
                        "world_per": int(wrow["per"]),
                    })
        except Exception:
            pass
    if not levels:
        return None
    levels.sort(key=lambda row: (int(row["per"]), 1 if row.get("kind") == "software_steep" else 0))
    return {"levels": levels, "revision": revision(record, True)}


# ---------------------------------------------------------------------------
# The seams: a built level fades into the level below it
# ---------------------------------------------------------------------------

#: How far inside a built level's edge it reaches its own detail: the
#: level below (the next coarser built one, else Standard) fades into it
#: across this much ground, so no seam steps where the built tiles end.
FEATHER_KM = 120.0
#: The fade's contour wanders by up to this share of the ramp, on noise
#: about twice as broad as the ramp, so the seam is no straight line.
FEATHER_WANDER = 0.16
#: The ramp is at most this share of the deepest point inside the built
#: tiles, so a small build still reaches its own detail in its middle.
FEATHER_DEPTH_SHARE = 0.5
FEATHER_SALT = 0x5EA3


def _feather_seed(world_dir: str, number: int, step: int) -> int:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return int(cg.continent_seed(int(config.get("seed") or 0), number)) ^ FEATHER_SALT ^ int(step)


def _wander(shape: tuple, spacing: float, seed: int) -> np.ndarray:
    """Smooth noise in [-1, 1] on ``shape``, varying over ``spacing``
    cells: a random lattice that far apart, read between its points by a
    smoothstep."""
    rows, cols = int(shape[0]), int(shape[1])
    spacing = max(float(spacing), 1.0)
    gr, gc = int(math.ceil(rows / spacing)) + 2, int(math.ceil(cols / spacing)) + 2
    lattice = np.random.default_rng(seed).uniform(-1.0, 1.0, (gr, gc)).astype(np.float32)
    r = np.arange(rows, dtype=np.float32) / np.float32(spacing)
    c = np.arange(cols, dtype=np.float32) / np.float32(spacing)
    r0, c0 = np.floor(r).astype(np.int64), np.floor(c).astype(np.int64)
    fr, fc = r - r0, c - c0
    fr, fc = (fr * fr * (3 - 2 * fr))[:, None], (fc * fc * (3 - 2 * fc))[None, :]
    a, b = lattice[r0[:, None], c0[None, :]], lattice[r0[:, None], c0[None, :] + 1]
    c_, d = lattice[r0[:, None] + 1, c0[None, :]], lattice[r0[:, None] + 1, c0[None, :] + 1]
    return ((a * (1 - fc) + b * fc) * (1 - fr) + (c_ * (1 - fc) + d * fc) * fr).astype(np.float32)


def feather(shape: tuple, cores: Sequence[Sequence[float]], cell_km: float,
            seed: int = 0) -> Optional[np.ndarray]:
    """How much of a built level shows at each Standard cell (``shape``):
    0 off its tiles (``cores``, in Standard cells), rising to 1 over
    :data:`FEATHER_KM` inside their edge, the contour wandering
    (:data:`FEATHER_WANDER`); the frame's own edges are no seam. None where
    the level covers the whole frame (every cell shows it whole)."""
    import cv2
    rows, cols = int(shape[0]), int(shape[1])
    if rows <= 0 or cols <= 0:
        return None
    built = np.zeros((rows, cols), dtype=np.uint8)
    for r0, r1, c0, c1 in cores:
        a, b = max(0, int(round(r0))), min(rows, int(round(r1)))
        c, d = max(0, int(round(c0))), min(cols, int(round(c1)))
        if b > a and d > c:
            built[a:b, c:d] = 1
    if built.all() or not built.any():
        return None
    width = FEATHER_KM / max(float(cell_km), 1e-6)
    pad = int(math.ceil(width)) + 2
    distance = cv2.distanceTransform(np.pad(built, pad, constant_values=1), cv2.DIST_L2,
                                     cv2.DIST_MASK_PRECISE)[pad:pad + rows, pad:pad + cols]
    width = max(1.0, min(width, FEATHER_DEPTH_SHARE * float(distance.max())))
    ramp = np.clip((distance - np.float32(0.5)) / np.float32(width), 0.0, 1.0)
    # The wander moves the contour inside the ramp and leaves its ends:
    # nothing off the tiles shows them, and their middle stays whole.
    wander = _wander((rows, cols), 2.0 * width, seed)
    bump = 4.0 * ramp * (1.0 - ramp)
    return np.clip(ramp + FEATHER_WANDER * wander * bump, 0.0, 1.0).astype(np.float32)


def _class_like(name: str, values: np.ndarray) -> bool:
    from . import continent_views as cv
    return name in cv._CLASS_FIELDS or not np.issubdtype(np.asarray(values).dtype, np.floating)


def _level_values(world_dir: str, number: int, detail: Mapping[str, Any], index: int,
                  rows: np.ndarray, cols: np.ndarray, names: Sequence[str],
                  rev: Optional[str]) -> Dict[str, np.ndarray]:
    """Fields ``names`` at Standard positions ``rows`` by ``cols`` (cell
    centres at whole numbers) as the built levels up to ``detail``'s
    ``index`` show them, each fading into the one below
    (:func:`feathered`); Standard itself for ``index`` -1."""
    from . import continent_slope_detail as csd
    from . import continent_views as cv
    want = list(dict.fromkeys(names))
    if not _smooth_shores(world_dir):
        # A globe's continent keeps its sampling exactly as before: the
        # distance-field shores are the flat sheets' (Slope Detail Curve).
        return _plain_level_values(world_dir, number, detail, index, rows, cols, want, rev)
    if index < 0:
        standard = cv.arrays(world_dir, number, want, rev)
        out: Dict[str, np.ndarray] = {}
        sampled_land = None
        if "land" in standard:
            coast_sdf = csd._compute_sdf(standard["land"], clamp=6.0)
            sampled_land = cv.sample(coast_sdf, rows, cols, nearest=False) > 0.0
            out["land"] = sampled_land.astype(np.asarray(standard["land"]).dtype)
        for name in want:
            if name == "land" or name not in standard:
                continue
            if name == "lake" and np.any(standard["lake"]):
                lk_sdf = csd._compute_sdf(standard["lake"], clamp=6.0)
                lk_mask = cv.sample(lk_sdf, rows, cols, nearest=False) > 0.0
                if sampled_land is not None:
                    lk_mask &= sampled_land
                out[name] = lk_mask.astype(np.asarray(standard[name]).dtype)
            else:
                out[name] = cv.sample(standard[name], rows, cols,
                                      nearest=_class_like(name, standard[name]))
        return out
    row = detail["levels"][index]
    per = int(row["per"])
    f = row["step"].frame
    lrows = (np.asarray(rows, dtype=float) + 0.5) * per - 0.5
    lcols = (np.asarray(cols, dtype=float) + 0.5) * per - 0.5
    r0 = max(int(math.floor(float(lrows.min()))) - 1, 0)
    r1 = min(int(math.ceil(float(lrows.max()))) + 2, f.h)
    c0 = max(int(math.floor(float(lcols.min()))) - 1, 0)
    c1 = min(int(math.ceil(float(lcols.max()))) + 2, f.w)
    r1, c1 = max(r1, r0 + 1), max(c1, c0 + 1)
    own = feathered(world_dir, number, detail, row, (r0, r1, c0, c1), want, rev)
    wr, wc = lrows - r0, lcols - c0
    out = {}
    sampled_land = None
    if "land" in own:
        coast_sdf = csd._compute_sdf(own["land"], clamp=6.0)
        sampled_land = cv.sample(coast_sdf, wr, wc, nearest=False) > 0.0
        out["land"] = sampled_land.astype(np.asarray(own["land"]).dtype)
    for name in want:
        if name == "land" or name not in own:
            continue
        if name == "lake" and np.any(own["lake"]):
            lk_sdf = csd._compute_sdf(own["lake"], clamp=6.0)
            lk_mask = cv.sample(lk_sdf, wr, wc, nearest=False) > 0.0
            if sampled_land is not None:
                lk_mask &= sampled_land
            out[name] = lk_mask.astype(np.asarray(own[name]).dtype)
        else:
            out[name] = cv.sample(own[name], wr, wc, nearest=_class_like(name, own[name]))
    return out


def _smooth_shores(world_dir: str) -> bool:
    """Whether the continent is on a flat sheet, read once per saved config."""
    path = os.path.join(world_dir, "world_config.json")
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return False
    return _flat_sheet_at(os.path.realpath(world_dir), stamp)


@functools.lru_cache(maxsize=32)
def _flat_sheet_at(world_dir: str, _stamp: int) -> bool:
    from .flat_closer import sheet_for
    return sheet_for(world_dir) is not None


def _plain_level_values(world_dir, number, detail, index, rows, cols, names, rev):
    """:func:`_level_values` as it reads a globe's continent."""
    from . import continent_views as cv
    if index < 0:
        standard = cv.arrays(world_dir, number, names, rev)
        return {name: cv.sample(standard[name], rows, cols,
                                nearest=_class_like(name, standard[name]))
                for name in names if name in standard}
    row = detail["levels"][index]
    per = int(row["per"])
    f = row["step"].frame
    lrows = (np.asarray(rows, dtype=float) + 0.5) * per - 0.5
    lcols = (np.asarray(cols, dtype=float) + 0.5) * per - 0.5
    r0 = max(int(math.floor(float(lrows.min()))) - 1, 0)
    r1 = min(int(math.ceil(float(lrows.max()))) + 2, f.h)
    c0 = max(int(math.floor(float(lcols.min()))) - 1, 0)
    c1 = min(int(math.ceil(float(lcols.max()))) + 2, f.w)
    r1, c1 = max(r1, r0 + 1), max(c1, c0 + 1)
    own = feathered(world_dir, number, detail, row, (r0, r1, c0, c1), names, rev)
    wr, wc = lrows - r0, lcols - c0
    return {name: cv.sample(value, wr, wc, nearest=_class_like(name, value))
            for name, value in own.items()}


def feathered(world_dir: str, number: int, detail: Mapping[str, Any], row: Mapping[str, Any],
              bounds: Sequence[int], names: Sequence[str],
              rev: Optional[str] = None) -> Dict[str, np.ndarray]:
    """A built level's fields ``names`` over its cells ``bounds``
    (``[r0, r1, c0, c1]``) as every drawing of it reads them: the relief,
    the canopy and every view, the exports and the rivers. Its own cells
    where it is built, fading (:func:`feather`) into the next coarser built
    level, else Standard, read between their cells (the nearest for
    classes). Measures are blended; the land follows the blended signed
    height, so a coast curves across the seam and a dry hollow below the
    datum stays land; other classes take the side that shows more."""
    from . import continent_views as cv
    if row.get("kind") == "world_steep_virtual":
        from . import flat_closer
        from . import world_slope_detail as wsd
        sheet = flat_closer.sheet_for(world_dir)
        ws = wsd.state(world_dir) if sheet is not None else None
        if ws is not None:
            r0, r1, c0, c1 = (int(v) for v in bounds)
            oh, ow = max(0, r1 - r0), max(0, c1 - c0)
            tf = row["step"].frame
            w_info = ws.get("grid") or {}
            ww, wh = int(w_info.get("width") or 1), int(w_info.get("height") or 1)
            if oh > 0 and ow > 0:
                x0_km = float(tf.x_min_km) + (c0 + 0.5) * float(tf.cell_km)
                x1_km = float(tf.x_min_km) + (c1 - 0.5) * float(tf.cell_km)
                y0_km = float(tf.y_max_km) - (r0 + 0.5) * float(tf.cell_km)
                y1_km = float(tf.y_max_km) - (r1 - 0.5) * float(tf.cell_km)
                lon0_c = float(tf.lon0) + (x0_km / float(sheet.width_km)) * 360.0
                lon1_c = float(tf.lon0) + (x1_km / float(sheet.width_km)) * 360.0
                lat0_c = float(tf.lat0) + (y0_km / float(sheet.height_km)) * 180.0
                lat1_c = float(tf.lat0) + (y1_km / float(sheet.height_km)) * 180.0
                wc0_f = ((lon0_c + 180.0) / 360.0) * ww - 0.5
                wc1_f = ((lon1_c + 180.0) / 360.0) * ww - 0.5
                wr0_f = ((90.0 - lat0_c) / 180.0) * wh - 0.5
                wr1_f = ((90.0 - lat1_c) / 180.0) * wh - 0.5
                saved = wsd.base_arrays(world_dir)
                if saved is not None:
                    b_elev, b_land, b_lake = saved
                    sampled = wsd.sample_world_box(
                        world_dir, wr0_f, wr1_f, wc0_f, wc1_f,
                        oh, ow, float(tf.cell_km), b_elev, b_land, b_lake,
                    )
                    if sampled is not None:
                        se, sl, _ss = sampled
                        out_v: Dict[str, np.ndarray] = {}
                        if "elevation" in names:
                            out_v["elevation"] = se
                        if "land" in names:
                            out_v["land"] = sl
                        rest = [n for n in names if n not in out_v]
                        if rest:
                            per_v = int(row["per"])
                            srows = (np.arange(r0, r1) + 0.5) / per_v - 0.5
                            scols = (np.arange(c0, c1) + 0.5) / per_v - 0.5
                            below_v = _level_values(world_dir, number, {"levels": []}, -1, srows, scols, rest, rev)
                            out_v.update(below_v)
                        return out_v
    names = list(dict.fromkeys(names))
    want = list(names)
    if "land" in want and "elevation" not in want:
        want.append("elevation")
    if "elevation" in want and "land" not in want:
        want.append("land")
    levels = list(detail.get("levels") or ())
    index = next((k for k, other in enumerate(levels) if other is row), None)
    if index is None:
        index = next((k for k, other in enumerate(levels)
                      if other.get("level") is not None and other.get("level") == row.get("level")),
                     None)
    if index is None:
        # A level read on its own: Standard below it.
        detail, index = {"levels": [row]}, 0
    per = int(row["per"])
    r0, r1, c0, c1 = (int(v) for v in bounds)
    fine, known = read(row, (r0, r1, c0, c1), want)
    srows = (np.arange(r0, r1) + 0.5) / per - 0.5
    scols = (np.arange(c0, c1) + 0.5) / per - 0.5
    below = _level_values(world_dir, number, detail, index - 1, srows, scols, want, rev)
    weight = detail["levels"][index].get("feather")
    if weight is None:
        show = known.astype(np.float32)
    else:
        show = cv.sample(weight, srows, scols) * known
    out: Dict[str, np.ndarray] = {}
    for name in want:
        if name not in below:
            continue
        base = below[name]
        if name not in fine:
            out[name] = base
            continue
        mine = np.asarray(fine[name])
        if _class_like(name, base):
            value = np.where(show >= 0.5, mine, base)
        else:
            base32 = np.asarray(base, dtype=np.float32)
            mine32 = np.asarray(mine, dtype=np.float32)
            # Whole where it shows whole: a level built everywhere reads its
            # own values to the bit.
            value = np.where(show >= 1.0, mine32,
                             np.where(show <= 0.0, base32, base32 + show * (mine32 - base32)))
        out[name] = value.astype(np.asarray(base).dtype)
    if not _smooth_shores(world_dir):
        if "land" in out and "elevation" in fine and "elevation" in below and weight is not None:
            # The coast where the signed heights of both sides, blended, cross
            # the datum.
            sea = np.float32(0.0)
            mine = cv.signed_height(fine["elevation"], np.asarray(fine["land"], dtype=bool))
            base = cv.signed_height(below["elevation"], np.asarray(below["land"], dtype=bool))
            out["land"] = (base + show * (mine - base) > sea).astype(np.asarray(below["land"]).dtype)
    elif "land" in out and "land" in fine and "land" in below and not bool(np.all(show >= 1.0)) and not bool(np.all(show <= 0.0)):
        # Flat sheets (Slope Detail Curve): symmetric Euclidean SDF blend
        # across sparse tier edges (preserves dry sunken hollows).
        from . import continent_slope_detail as csd
        mine = csd._compute_sdf(np.asarray(fine["land"], dtype=bool), clamp=6.0)
        base = csd._compute_sdf(np.asarray(below["land"], dtype=bool), clamp=6.0)
        out["land"] = (base + show * (mine - base) > np.float32(0.0)).astype(np.asarray(below["land"]).dtype)
    return {name: out[name] for name in names if name in out}


def extra_levels(detail: Optional[Mapping[str, Any]]) -> int:
    """Tile-pyramid levels the finest built level adds below Standard's."""
    if not detail:
        return 0
    return int(round(math.log2(max(row["per"] for row in detail["levels"]))))


def level_for(detail: Optional[Mapping[str, Any]], scale: float):
    """The built level a tile at ``scale`` pixels per Standard cell is drawn
    from: the coarsest whose cells are no larger than a pixel, else the
    finest built; None where Standard's cells are no larger than a pixel."""
    if not detail or scale <= 1.0:
        return None
    for row in detail["levels"]:
        if row["per"] >= scale:
            return row
    return detail["levels"][-1]


def covers(row: Mapping[str, Any], r0: float, r1: float, c0: float, c1: float) -> bool:
    """Whether any built tile of a level meets the Standard cells
    ``[r0, r1] x [c0, c1]``."""
    return any(a < r1 and b > r0 and c < c1 and d > c0 for a, b, c, d in row["cores"])


def read(row: Mapping[str, Any], bounds: Sequence[int], names: Sequence[str]):
    """A built level's fields ``names`` over its cells ``bounds``, and which
    cells a built tile stores (region_steps.read_window)."""
    from .region_steps import read_window
    r0, r1, c0, c1 = (int(v) for v in bounds)
    touching = [t for t in row["tiles"]
                if t["bounds"][0] < r1 and t["bounds"][1] > r0
                and t["bounds"][2] < c1 and t["bounds"][3] > c0]
    if not touching:
        shape = (max(0, r1 - r0), max(0, c1 - c0))
        return {}, np.zeros(shape, dtype=bool)
    return read_window(touching, bounds, names)
