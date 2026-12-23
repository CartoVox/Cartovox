"""The world's natural regions, derived rather than drawn.

CartoVox already had two kinds of area: *realms*, which are travel-cost
territories grown from settlement hearths, and *regional lenses*, which are
windows an author chose to look through. Neither answers the question a
writer actually asks — "what are the natural regions of this world?" The
Broken Coast, the Ash Barrens, the High Steppe. A realm is a polity and moves
when the politics move; a natural region is the ground itself.

This module segments the land into contiguous regions of similar character
and reports each one with its extent, statistics, neighbours and a
descriptive label. Nothing here invents terrain: every boundary follows from
elevation, relief, moisture and temperature that the simulation already
solved.

How a region is decided
-----------------------

Each land cell gets a **landform** from its local relief, its height and how
far it is from the sea, and a **character** from moisture and temperature.
Cells sharing both form connected regions; regions too small to name are
merged into whichever neighbour they touch most. Major river corridors are
then cut out as regions in their own right — a river valley is a place, not
an incidental strip of whatever surrounds it.

Deliberate limits
-----------------

* Tiny nearby islands may share a region with matching ground across a short
  sea gap. Larger islands and remote islands retain their own regions.
* Field availability varies by world age. A world saved before surface
  geology existed has no bedrock, and one built before the resource model has
  no drainage. Every input except elevation and land is optional and the
  classification degrades to what is present, rather than refusing to run.
"""

from __future__ import annotations

import zlib
from typing import Any, Dict, Mapping, Optional

import numpy as np

from .analysis import label_components
from .sphere import jump_flood_distance

SCHEMA_VERSION = 1

#: Landforms, ordered from lowest and flattest to highest and roughest.
LANDFORMS = ("coastal_plain", "plain", "basin", "plateau", "hills", "mountains")

#: Moisture-and-temperature character.
CHARACTERS = ("frozen", "arid", "temperate", "humid")

#: Absolute floor on a region's area, whatever the planet. Roughly Britain:
#: below this an author is naming a landmark, not a region.
MIN_REGION_KM2 = 120_000.0

#: Regions are for referring to in prose, so the count matters more than any
#: fixed area. The threshold is scaled to the world's own land so a small
#: planet does not come out with four regions and a large one with thousands.
TARGET_REGION_COUNT = 160

#: An island this small (in cells) whose landmass is under the region floor
#: shares a region with matching ground across a sea gap of at most this
#: reach: a scatter of skerries belongs to the coast beside it rather than
#: being forty regions of its own (:func:`_group_small_islands`).
ISLAND_CELLS = 8
ISLAND_GROUP_REACH_KM = 350.0

#: A river corridor needs at least this much catchment to be its own region.
RIVER_CORRIDOR_MIN_DRAINAGE_KM2 = 120_000.0

#: Window over which local relief is measured, in kilometres. Relief is a
#: property of a landscape, not of a cell, so it has to be sampled over a
#: distance an observer would actually walk.
RELIEF_WINDOW_KM = 120.0

# Relief and height thresholds are taken from the world's *own* distribution
# rather than from Earth's. A young violent planet carries several times the
# relief of a worn-down one, and physiography should describe the variety a
# world actually has instead of reporting one planet as all mountain and
# another as all plain. The percentiles are then clamped into absolute bounds
# so a nearly flat world does not end up with "mountains" at 40 m of relief.
RELIEF_HILL_PERCENTILE = 35.0
RELIEF_MOUNTAIN_PERCENTILE = 78.0
RELIEF_HILL_BOUNDS = (150.0, 600.0)
RELIEF_MOUNTAIN_BOUNDS = (700.0, 2500.0)
PLATEAU_PERCENTILE = 70.0
PLATEAU_BOUNDS = (600.0, 2500.0)
BASIN_PERCENTILE = 20.0
BASIN_BOUNDS = (80.0, 700.0)
COASTAL_REACH_KM = 200.0
INTERIOR_REACH_KM = 400.0
FROZEN_TEMP_C = -2.0

#: `aridity` is precipitation over its Koeppen threshold, so it runs the other
#: way from its name: **higher is wetter**. Under 1.0 is steppe or desert.
ARID_MOISTURE = 1.0
HUMID_MOISTURE = 3.0

#: Which naming vocabulary suits each landform-and-character pairing. The
#: existing name forge already knows how to name a range, a desert or a wood.
NAMING_KINDS = {
    ("mountains", "frozen"): "range",
    ("mountains", "arid"): "range",
    ("mountains", "temperate"): "range",
    ("mountains", "humid"): "range",
    ("hills", "arid"): "desert",
    ("hills", "humid"): "forest",
    ("plateau", "arid"): "desert",
    ("plain", "arid"): "desert",
    ("basin", "arid"): "desert",
    ("coastal_plain", "arid"): "desert",
    ("plain", "humid"): "forest",
    ("basin", "humid"): "forest",
    ("plateau", "humid"): "forest",
    ("coastal_plain", "humid"): "forest",
}
DEFAULT_NAMING_KIND = "continent"
RIVER_NAMING_KIND = "river"

#: A region mostly wetland is named and described as one: "the Grey Moss",
#: a boggy plain, rather than a humid plain that happens to be bog. Measured
#: on seeds 991 and 31337, a fifth to a quarter of natural regions qualify,
#: nearly all of them the small, low regions the wetlands themselves outline,
#: together 2% of the land.
WETLAND_REGION_SHARE = 0.5
#: Which naming vocabulary each wetland biome takes, and the word for it in
#: the region's label. Salt marsh is named as marsh, mangrove as swamp.
WETLAND_NAMING = {"bog": "bog", "marsh": "marsh", "salt_marsh": "marsh",
                  "swamp": "swamp", "mangrove": "swamp"}
WETLAND_LABELS = {"bog": "boggy", "marsh": "marshy", "swamp": "swampy"}

#: A region this much covered by a dune field (world/dune_fields.py) is a
#: sand sea, read as sandy ground and named as one: close to the share of
#: the Sahara under sand (28%, Wilson 1973).
ERG_REGION_SHARE = 0.3
#: How a sand sea is named from its region's own name: "erg" is the Saharan
#: word the geographers took (the Grand Erg Oriental), "sand sea" and
#: "sands" the English ones (the Great Sand Sea, the Wahiba Sands).
SAND_SEA_FORMS = ("The {stem} Erg", "The Sand Sea of {stem}", "The {stem} Sands")

#: Adjectives used to build the readable label.
LANDFORM_LABELS = {
    "coastal_plain": "coast",
    "plain": "plain",
    "basin": "basin",
    "plateau": "plateau",
    "hills": "hills",
    "mountains": "mountains",
}
CHARACTER_LABELS = {
    "frozen": "frozen",
    "arid": "arid",
    "temperate": "temperate",
    "humid": "humid",
}


def _seam(grid) -> bool:
    """Whether the grid's east and west edges meet: a globe's (and a disc's)
    always do; a flat world's sheet only on a torus (world/planar_grid.py)."""
    if not getattr(grid, "plane", False):
        return True
    return bool(getattr(grid, "wraps", False))


def _seam_rows(grid) -> bool:
    """Whether the grid's north and south edges meet too: a flat world's
    sheet wrapped both ways (a doughnut planet's, world/torus_world.py, or
    a flat torus). A globe's poles and a ring's rims do not."""
    return bool(getattr(grid, "plane", False) and getattr(grid, "wraps_y", False))


def _label(grid, mask):
    """``label_components`` with the east and west edges joined only where
    the grid's are (:func:`_seam`): on a flat sheet the mask is read one
    closed column wider, so no part runs across the edge. On a sheet
    wrapped both ways ``label_components`` joins the north and south edges
    as well, so a region round a doughnut's tube is one."""
    if _seam(grid):
        return label_components(grid, mask, describe=False)
    from .planar_grid import PlanarGrid
    mask = np.asarray(mask, dtype=bool)
    h, w = mask.shape
    padded = np.zeros((h, w + 1), dtype=bool)
    padded[:, :w] = mask
    labels, components = label_components(PlanarGrid(w + 1, h, grid.cell_km, edge="sea"), padded,
                                          describe=False)
    return labels[:, :w], components


def _window_radius(grid) -> int:
    """Relief window in cells, at least one."""
    km_per_cell = float(np.pi * grid.radius_km / max(grid.h, 1))
    return max(1, int(round(RELIEF_WINDOW_KM / max(km_per_cell, 1e-6))))


def _sweep(field: np.ndarray, radius: int, axis: int, mode: str,
           reduce) -> np.ndarray:
    """One-dimensional running extreme over a window of 2*radius+1 cells."""
    pad = [(0, 0), (0, 0)]
    pad[axis] = (radius, radius)
    padded = np.pad(field, pad, mode=mode)
    out = None
    for offset in range(2 * radius + 1):
        window = (padded[offset:offset + field.shape[0], :] if axis == 0
                  else padded[:, offset:offset + field.shape[1]])
        out = window.copy() if out is None else reduce(out, window, out=out)
    return out


def local_relief(grid, elevation: np.ndarray,
                 sea_level: float = 0.0) -> np.ndarray:
    """Height range of the *land surface* within a window of every cell.

    Relief is a property of a landscape rather than of a cell, so it is
    sampled over a distance somebody would actually cross.

    Everything below sea level is flattened to it first. Measured on raw
    elevation, a 150 m island beside a 3,000 m seafloor reports 3,150 m of
    relief and classifies as mountains — the bathymetry, not the island.
    What an observer on the ground experiences is the range of the land
    surface, with the sea as a floor.

    The window is separable: sweeping rows and then columns costs 2*(2r+1)
    passes instead of the (2r+1)^2 a square window would take — at this
    resolution that is 22 passes rather than 121, and it is the difference
    between this stage being noticeable and being the slowest thing in the
    pipeline.

    Longitude wraps; latitude does not, so the poles replicate their edge row
    rather than folding across. A sheet wrapped both ways (:func:`_seam_rows`)
    folds across its north and south edges too.
    """
    radius = _window_radius(grid)
    field = np.maximum(np.asarray(elevation, dtype=float), float(sea_level))
    # A flat sheet's east and west edges are edges unless it is a torus.
    across = "wrap" if _seam(grid) else "edge"
    down = "wrap" if _seam_rows(grid) else "edge"
    highest = _sweep(field, radius, 0, down, np.maximum)
    highest = _sweep(highest, radius, 1, across, np.maximum)
    lowest = _sweep(field, radius, 0, down, np.minimum)
    lowest = _sweep(lowest, radius, 1, across, np.minimum)
    return highest - lowest


def landform_thresholds(elevation: np.ndarray, land: np.ndarray,
                        relief: np.ndarray) -> Dict[str, float]:
    """Relief and height cut points for this particular world."""
    def cut(field, percentile, bounds):
        if not land.any():
            return float(bounds[0])
        value = float(np.percentile(np.asarray(field)[land], percentile))
        return float(np.clip(value, bounds[0], bounds[1]))

    return {
        "hill_relief_m": round(cut(relief, RELIEF_HILL_PERCENTILE,
                                   RELIEF_HILL_BOUNDS), 1),
        "mountain_relief_m": round(cut(relief, RELIEF_MOUNTAIN_PERCENTILE,
                                       RELIEF_MOUNTAIN_BOUNDS), 1),
        "plateau_elevation_m": round(cut(elevation, PLATEAU_PERCENTILE,
                                         PLATEAU_BOUNDS), 1),
        "basin_elevation_m": round(cut(elevation, BASIN_PERCENTILE,
                                       BASIN_BOUNDS), 1),
    }


def classify_landform(grid, elevation: np.ndarray, land: np.ndarray,
                      relief: np.ndarray = None,
                      coast_km: np.ndarray = None,
                      thresholds: Mapping[str, float] = None) -> np.ndarray:
    """Landform index per cell; -1 off land."""
    elevation = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    if relief is None:
        relief = local_relief(grid, elevation)
    if coast_km is None:
        coast_km, _labels = jump_flood_distance(grid, ~land)
    if thresholds is None:
        thresholds = landform_thresholds(elevation, land, relief)
    hill = thresholds["hill_relief_m"]
    mountain = thresholds["mountain_relief_m"]
    plateau = thresholds["plateau_elevation_m"]
    basin = thresholds["basin_elevation_m"]

    index = {name: number for number, name in enumerate(LANDFORMS)}
    out = np.full(elevation.shape, -1, dtype=np.int16)
    out[land] = index["plain"]

    flat = land & (relief < hill)
    out[land & (relief >= mountain)] = index["mountains"]
    out[land & (relief >= hill) & (relief < mountain)] = index["hills"]
    out[flat & (elevation >= plateau)] = index["plateau"]
    out[flat & (elevation < plateau) & (elevation < basin)
        & (coast_km >= INTERIOR_REACH_KM)] = index["basin"]
    # Assigned last: a low, flat shore is a coast whatever else it resembles.
    out[flat & (elevation < plateau)
        & (coast_km <= COASTAL_REACH_KM)] = index["coastal_plain"]
    return out


def classify_character(land: np.ndarray, moisture: np.ndarray = None,
                       temperature: np.ndarray = None) -> np.ndarray:
    """Character index per cell; -1 off land.

    With neither moisture nor temperature available every land cell is
    "temperate", which is honest: the world simply does not record enough to
    say otherwise.
    """
    land = np.asarray(land, dtype=bool)
    index = {name: number for number, name in enumerate(CHARACTERS)}
    out = np.full(land.shape, -1, dtype=np.int16)
    out[land] = index["temperate"]
    if moisture is not None:
        moisture = np.asarray(moisture, dtype=float)
        out[land & (moisture < ARID_MOISTURE)] = index["arid"]
        out[land & (moisture >= HUMID_MOISTURE)] = index["humid"]
    if temperature is not None:
        temperature = np.asarray(temperature, dtype=float)
        # Cold overrides moisture: an ice desert reads as frozen first.
        out[land & (temperature < FROZEN_TEMP_C)] = index["frozen"]
    return out


def _neighbour_pairs(labels: np.ndarray, wraps: bool = True, wraps_rows: bool = False):
    """Every touching pair of distinct labels, with contact counts.

    Longitude wraps; latitude does not, matching `label_components`. With
    ``wraps`` False (a flat world's sheet that is not a torus) the east and
    west edges do not touch either; with ``wraps_rows`` (a sheet wrapped
    both ways) the north and south edges touch.
    """
    counts: Dict[tuple, int] = {}
    east = (np.roll(labels, -1, axis=1) if wraps
            else np.concatenate([labels[:, 1:], labels[:, -1:]], axis=1))
    south = (np.roll(labels, -1, axis=0) if wraps_rows
             else np.concatenate([labels[1:], labels[-1:]], axis=0))
    for axis, shifted in ((1, east), (0, south)):
        here, there = labels, shifted
        differs = (here != there) & (here >= 0) & (there >= 0)
        if not differs.any():
            continue
        pairs = np.stack([here[differs], there[differs]], axis=1)
        pairs.sort(axis=1)
        unique, tally = np.unique(pairs, axis=0, return_counts=True)
        for (low, high), count in zip(unique.tolist(), tally.tolist()):
            key = (int(low), int(high))
            counts[key] = counts.get(key, 0) + int(count)
    return counts


def _merge_small_regions(grid, labels: np.ndarray, areas: Dict[int, float],
                         minimum_km2: float, target_count: int,
                         fixed: frozenset = frozenset()):
    """Merge regions until the map is something an author could refer to.

    Two rules, applied together. A region under `minimum_km2` is always
    merged, and beyond that the smallest regions keep merging until roughly
    `target_count` remain. Merging purely on a size floor overshoots badly:
    each absorbed sliver grows its host past the floor, which cascades, and a
    145 Mkm2 world came out as 31 blobs of hills. Driving to a count instead
    is predictable on any planet.

    A region with no land neighbour is an island and cannot merge into
    anything, so it is never counted against the target.

    Chained merges resolve through union-find, so a sliver joining a sliver
    joining a continent all end up as the continent.

    A local rebuild's ``fixed`` regions keep exactly their saved cells.
    A patch bounded only by fixed regions and sea stands on its own,
    even below the size floor.
    """
    labels = labels.copy()
    areas = dict(areas)
    merged = 0

    for _pass in range(40):
        contacts = _neighbour_pairs(labels, _seam(grid), _seam_rows(grid))
        if not contacts:
            break
        adjacency: Dict[int, Dict[int, int]] = {}
        for (low, high), count in contacts.items():
            if low in fixed or high in fixed:
                continue
            adjacency.setdefault(low, {})[high] = count
            adjacency.setdefault(high, {})[low] = count

        mergeable = [region for region in areas if adjacency.get(region)]
        undersized = [region for region in mergeable
                      if areas[region] < minimum_km2]
        excess = max(0, len(mergeable) - int(target_count))
        if not undersized and not excess:
            break

        parent = {region: region for region in areas}

        def find(region):
            root = region
            while parent[root] != root:
                root = parent[root]
            while parent[region] != root:
                parent[region], region = root, parent[region]
            return root

        # Take the smallest first, so a sliver picks its host before that
        # host is itself absorbed by something larger. Half a pass at a time
        # keeps the adjacency the decisions were made on roughly current.
        budget = max(len(undersized), (excess + 1) // 2)
        ordered = sorted(mergeable, key=lambda region: areas[region])
        moved = 0
        for region in ordered[:budget]:
            source = find(region)
            candidates: Dict[int, int] = {}
            for neighbour, border in adjacency.get(region, {}).items():
                root = find(neighbour) if neighbour in parent else neighbour
                if root == source or root not in areas:
                    continue
                candidates[root] = candidates.get(root, 0) + border
            if not candidates:
                continue
            # Longest shared border wins; ties go to the larger region so a
            # sliver joins the substantial ground beside it.
            target = max(candidates.items(),
                         key=lambda item: (item[1], areas.get(item[0], 0.0)))[0]
            parent[source] = target
            areas[target] = areas.get(target, 0.0) + areas.pop(source, 0.0)
            moved += 1

        if not moved:
            break
        merged += moved
        resolved = {region: find(region) for region in parent}
        changed = {region: root for region, root in resolved.items()
                   if root != region}
        if changed:
            lookup = np.arange(int(labels.max()) + 2, dtype=labels.dtype)
            for region, root in changed.items():
                lookup[region] = root
            positive = labels >= 0
            labels[positive] = lookup[labels[positive]]

    return labels, areas, merged


def _held_labels(grid, held: Mapping[str, Any], land: np.ndarray,
                 area: np.ndarray, reach: int):
    """The saved regions a local rebuild keeps, and the ground it divides again.

    Divide regions reached by the climate and water solves, plus those
    whose relief window reads a changed height. Extending the window around
    every downstream or downwind cell would redraw untouched neighbours.
    The rest keep their saved labels and are ``fixed``.
    The ground divided again is merged down to as many regions as it held
    (those with a land neighbour; an island is never merged), so the count
    the world was divided to stands.
    """
    saved = np.asarray(held["region_map"], dtype=np.int64)
    footprint = np.asarray(held["footprint"], dtype=bool)
    moved = np.asarray(held.get("moved", footprint), dtype=bool)
    near = _sweep(moved, reach, 0, "wrap" if _seam_rows(grid) else "edge", np.maximum)
    near = footprint | _sweep(near, reach, 1, "wrap" if _seam(grid) else "edge", np.maximum)
    touched = np.unique(saved[near & land & (saved >= 0)])
    redivide = land & (np.isin(saved, touched) | (saved < 0))
    labels = np.where(land & ~redivide, saved, -1).astype(np.int32)
    kept = labels.reshape(-1) >= 0
    sizes = np.bincount(labels.reshape(-1)[kept], weights=area.reshape(-1)[kept])
    areas = {int(region): float(size) for region, size in enumerate(sizes) if size > 0.0}
    neighboured = {region for pair in _neighbour_pairs(np.where(land, saved, -1), True, _seam_rows(grid))
                   for region in pair}
    target = sum(1 for region in touched.tolist() if region in neighboured)
    return labels, areas, frozenset(areas), redivide, target, int(touched.size)


def _dominant(values: np.ndarray) -> Optional[int]:
    """The commonest of these class numbers, the lowest of a tie."""
    if values.size == 0:
        return None
    lowest = int(values.min())
    return lowest + int(np.argmax(np.bincount(values - lowest)))


def _cells_by_label(labels: np.ndarray):
    """``cells(label)``: a label's flat cells in raster order, what a boolean
    mask selects, from one stable sort of the raster."""
    flat = labels.ravel()
    ordered = np.argsort(flat, kind="stable")
    # Where each label begins in it, found for all of them at once: asked one
    # at a time, every search converted the whole raster to the label's type.
    lowest = int(flat.min()) if flat.size else 0
    starts = np.concatenate([[0], np.cumsum(np.bincount(flat - lowest))]) if flat.size else np.zeros(1, int)
    none = ordered[:0]

    def cells(label):
        at = int(label) - lowest
        return ordered[starts[at]:starts[at + 1]] if 0 <= at < len(starts) - 1 else none
    return cells


def _wetland_character(biomes: np.ndarray, cell_area: np.ndarray):
    """How much of a region is wetland, and of which kind, or None."""
    from .biomes import BIOME_INDEX
    shares = {}
    total = float(cell_area.sum())
    if total <= 0.0:
        return None
    for key, naming in WETLAND_NAMING.items():
        if key not in BIOME_INDEX:
            continue
        share = float(cell_area[biomes == BIOME_INDEX[key]].sum()) / total
        if share > 0.0:
            shares[naming] = shares.get(naming, 0.0) + share
    if not shares:
        return None
    naming = max(shares, key=shares.get)
    return {"naming_kind": naming, "share": round(sum(shares.values()), 3),
            "shares": {key: round(value, 3) for key, value in shares.items()}}


def _label_for(landform: str, character: str) -> str:
    form = LANDFORM_LABELS.get(landform, landform)
    tone = CHARACTER_LABELS.get(character, character)
    if landform == "coastal_plain":
        return f"{tone} coast"
    return f"{tone} {form}"


def _group_small_islands(grid, labels, classes, areas, landmass_map, landmass_area,
                         minimum, fixed=frozenset()):
    """Attach tiny islands to a nearby region of the same ground.

    An island is tiny when it is a single class of ground, at most
    :data:`ISLAND_CELLS` cells, and every landmass it touches is under the
    region floor. It joins the nearest region at least the floor's size whose
    cells of its class lie within :data:`ISLAND_GROUP_REACH_KM` across the
    sea, measured straight to that region and never hopping along a chain of
    other islands. ``fixed`` regions (a local rebuild's) neither join nor
    take islands. Returns the labels, the areas and how many islands joined.
    """
    counts = np.bincount(labels[labels >= 0])
    cells = _cells_by_label(labels)

    tiny, dominant = [], {}
    for identifier in areas:
        indices = cells(identifier)
        values = classes.ravel()[indices]
        dominant[identifier] = int(_dominant(values))
        masses = np.unique(landmass_map.ravel()[indices])
        if (identifier not in fixed and counts[identifier] <= ISLAND_CELLS
                and areas[identifier] < minimum
                and all(landmass_area.get(int(mass), minimum) < minimum for mass in masses)
                and len(np.unique(values)) == 1):
            tiny.append(identifier)
    hosts = {identifier for identifier in set(areas) - set(tiny) - set(fixed)
             if areas[identifier] >= minimum}
    labels, areas, joined = labels.copy(), dict(areas), 0
    for kind in sorted({dominant[identifier] for identifier in tiny}):
        candidates = [identifier for identifier in hosts if dominant[identifier] == kind]
        if not candidates:
            continue
        mask = np.isin(labels, candidates) & (classes == kind)
        distance, nearest = jump_flood_distance(grid, mask, labels=labels)
        for identifier in tiny:
            if dominant[identifier] != kind:
                continue
            indices = cells(identifier)
            closest = indices[np.argmin(distance.flat[indices])]
            target = int(nearest.flat[closest])
            if target in hosts and distance.flat[closest] <= ISLAND_GROUP_REACH_KM:
                labels.flat[indices] = target
                areas[target] += areas.pop(identifier)
                joined += 1
    return labels, areas, joined


def build_physiography(grid, elevation, land, *, moisture=None,
                       temperature=None, biome_id=None, bedrock_id=None,
                       drainage_km2=None, is_river=None,
                       dune_type=None, dune_drift=None, dune_height=None,
                       minimum_km2: float = None,
                       target_count: int = TARGET_REGION_COUNT,
                       held: Optional[Mapping[str, Any]] = None
                       ) -> Dict[str, Any]:
    """Segment the land into natural regions and describe each one.

    ``held`` (a local rebuild, world/local_rebuild.py) is the saved world's
    ``region_map`` and ``thresholds`` and the edit's ``footprint``: only the
    saved regions the footprint reaches are divided again (:func:`_held_labels`);
    every other region keeps its cells.
    """
    elevation = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    area = np.asarray(grid.cell_area_km2, dtype=float)
    land_area = float(area[land].sum()) if land.any() else 0.0
    if minimum_km2 is None:
        minimum_km2 = MIN_REGION_KM2

    relief = local_relief(grid, elevation)
    coast_km, _seed = jump_flood_distance(grid, ~land)
    # The cut points are percentiles of the whole world's relief and heights:
    # a local rebuild reads them as the saved world measured them, so the
    # ground away from the edit is classed as it was.
    thresholds = (dict(held["thresholds"]) if held is not None
                  else landform_thresholds(elevation, land, relief))
    landform = classify_landform(grid, elevation, land, relief, coast_km,
                                 thresholds)
    character = classify_character(land, moisture, temperature)

    # River corridors are their own class so a valley reads as a place rather
    # than as an incidental strip of whatever surrounds it.
    corridor = np.zeros(land.shape, dtype=bool)
    if drainage_km2 is not None:
        corridor = land & (np.asarray(drainage_km2, dtype=float)
                           >= RIVER_CORRIDOR_MIN_DRAINAGE_KM2)
        if is_river is not None:
            corridor &= np.asarray(is_river, dtype=bool)

    classes = np.full(land.shape, -1, dtype=np.int32)
    combined = landform.astype(np.int32) * len(CHARACTERS) + character
    classes[land] = combined[land]
    river_class = len(LANDFORMS) * len(CHARACTERS)
    classes[corridor] = river_class

    labels = np.full(land.shape, -1, dtype=np.int32)
    areas: Dict[int, float] = {}
    next_label = 0
    fixed: frozenset = frozenset()
    redivided, merge_target = None, target_count
    if held is not None:
        labels, areas, fixed, redivide, merge_target, redivided = _held_labels(
            grid, held, land, area, _window_radius(grid))
        next_label = int(labels.max()) + 1 if labels.size else 0
        classes = np.where(redivide, classes, -1)
    for value in np.unique(classes[classes >= 0]):
        mask = classes == value
        component_map, components = _label(grid, mask)
        # Each component's region, numbered in the order the components come,
        # written in one pass rather than a raster comparison per component.
        region_of = np.full(max([int(component["id"]) for component in components] + [-1])
                            + 2, -1, dtype=np.int32)
        for component in components:
            region = next_label
            next_label += 1
            region_of[int(component["id"])] = region
            areas[region] = float(component["area_km2"])
        in_mask = component_map[mask]
        known = (in_mask >= 0) & (in_mask < len(region_of) - 1)
        written = labels[mask]
        written[known] = region_of[in_mask[known]]
        labels[mask] = written

    labels, areas, merged = _merge_small_regions(
        grid, labels, areas, minimum_km2, merge_target, fixed)

    # Which landmass each region sits on, and how big that landmass is.
    #
    # The size rule cannot apply to a small island: there is no neighbour to
    # merge into. Marking those is more useful than pretending it did — but
    # the test has to be per *landmass*, not per region. A small island whose
    # rim and interior classify differently is two regions that neighbour
    # each other, so "has no neighbour" would miss it entirely.
    landmass_map, landmasses = _label(grid, land)
    landmass_area = {row["id"]: float(row["area_km2"]) for row in landmasses}
    labels, areas, grouped = _group_small_islands(
        grid, labels, classes, areas, landmass_map, landmass_area, minimum_km2, fixed)
    merged += grouped

    contacts = _neighbour_pairs(labels, _seam(grid), _seam_rows(grid))
    adjacency: Dict[int, set] = {}
    for low, high in contacts:
        adjacency.setdefault(low, set()).add(high)
        adjacency.setdefault(high, set()).add(low)

    # A raster comparison per region, and one per field read, was most of the
    # cost of describing the regions.
    cells_of = _cells_by_label(labels)
    width = labels.shape[1]

    def flat(values):
        return np.asarray(values).reshape(-1)

    cell_areas, landforms, characters, corridors = flat(area), flat(landform), flat(character), flat(corridor)
    lats, lons, heights, reliefs = flat(grid.lat2d), flat(grid.lon2d), flat(elevation), flat(relief)
    landmasses_at, coasts = flat(landmass_map), flat(coast_km)
    land_total = max(area[land].sum(), 1.0)
    seam = _seam(grid)
    seam_rows = _seam_rows(grid)
    if dune_type is not None:
        from .dune_fields import in_sand_sea
        sand_sea = in_sand_sea(dune_type)

    regions = []
    for order, region in enumerate(sorted(areas, key=lambda r: -areas[r])):
        cells = cells_of(region)
        if not cells.size:
            continue
        cell_area = cell_areas[cells]
        form_index = _dominant(landforms[cells])
        tone_index = _dominant(characters[cells])
        is_corridor = bool(corridors[cells].mean() > 0.5)
        form = (LANDFORMS[form_index]
                if form_index is not None and 0 <= form_index < len(LANDFORMS)
                else "plain")
        tone = (CHARACTERS[tone_index]
                if tone_index is not None and 0 <= tone_index < len(CHARACTERS)
                else "temperate")
        rows = cells // width
        latitudes = np.rad2deg(lats[cells])
        # Longitude is circular, so a mean is only meaningful through the
        # unit circle; a region straddling the seam would otherwise report a
        # centroid on the far side of the planet.
        longitudes = lons[cells]
        if seam:
            centre_lon = float(np.rad2deg(np.arctan2(
                np.average(np.sin(longitudes), weights=cell_area),
                np.average(np.cos(longitudes), weights=cell_area))))
        else:
            # A flat sheet's frame longitudes do not go round.
            centre_lon = float(np.rad2deg(np.average(longitudes, weights=cell_area)))
        if seam_rows:
            # Round a doughnut's tube the frame latitude goes round too,
            # once in 180 degrees.
            turned = np.deg2rad(2.0 * latitudes)
            centre_lat = 0.5 * float(np.rad2deg(np.arctan2(
                np.average(np.sin(turned), weights=cell_area),
                np.average(np.cos(turned), weights=cell_area))))
        else:
            centre_lat = float(np.average(latitudes, weights=cell_area))
        entry = {
            "id": f"phys_{order:04d}",
            "label": "river corridor" if is_corridor else _label_for(form, tone),
            "landform": "river_corridor" if is_corridor else form,
            "character": tone,
            "naming_kind": (RIVER_NAMING_KIND if is_corridor
                            else NAMING_KINDS.get((form, tone),
                                                  DEFAULT_NAMING_KIND)),
            "area_km2": round(float(areas[region]), 1),
            "area_share": round(float(cell_area.sum() / land_total), 5),
            "cells": int(cells.size),
            "landmass_count": int(len(np.unique(landmasses_at[cells]))),
            "centroid": {
                "latitude_deg": round(centre_lat, 3),
                "longitude_deg": round(centre_lon, 3),
            },
            "row_span": [int(rows.min()), int(rows.max())],
            "elevation_m": {
                "median": round(float(np.median(heights[cells])), 1),
                "min": round(float(heights[cells].min()), 1),
                "max": round(float(heights[cells].max()), 1),
            },
            "relief_m": round(float(np.median(reliefs[cells])), 1),
            "landmass_km2": round(max((float(landmass_area.get(int(mass), 0.0))
                                       for mass in np.unique(landmasses_at[cells])), default=0.0), 1),
            "coast_distance_km": round(float(np.median(coasts[cells])), 1),
            "neighbours": sorted(adjacency.get(region, set())),
        }
        if moisture is not None:
            entry["moisture_index"] = round(
                float(np.median(flat(moisture)[cells])), 3)
        if temperature is not None:
            entry["temperature_c"] = round(
                float(np.median(flat(temperature)[cells])), 2)
        if biome_id is not None:
            entry["dominant_biome_id"] = _dominant(flat(biome_id)[cells])
            wetland = _wetland_character(flat(biome_id)[cells], cell_area)
            if wetland is not None and not is_corridor:
                entry["wetland"] = wetland
                if wetland["share"] >= WETLAND_REGION_SHARE:
                    entry["naming_kind"] = wetland["naming_kind"]
                    entry["label"] = _label_for(
                        form, WETLAND_LABELS[wetland["naming_kind"]])
        if (dune_type is not None and dune_drift is not None and not is_corridor
                and sand_sea.reshape(-1)[cells].any()):
            # Only a region holding some of a sand sea has one to describe.
            from .dune_fields import field_summary
            erg = field_summary(flat(dune_type)[cells], flat(dune_drift)[cells],
                                np.ones(cells.shape, dtype=bool), cell_area,
                                None if dune_height is None else flat(dune_height)[cells])
            if erg is not None:
                entry["erg"] = erg
                if (erg["share"] >= ERG_REGION_SHARE
                        and entry["naming_kind"] not in WETLAND_NAMING.values()):
                    entry["sand_sea"] = True
                    entry["label"] = _label_for(form, "sandy")
        if bedrock_id is not None:
            entry["dominant_bedrock_id"] = _dominant(
                flat(bedrock_id)[cells])
        entry["isolated"] = entry["landmass_km2"] < minimum_km2
        entry["_label_index"] = region
        regions.append(entry)

    # Renumber neighbours onto the published ids, in id order as
    # name_continuity.keep_regions leaves them, so a rebuild that keeps every
    # number lists a region's neighbours as the last one did.
    rename = {entry["_label_index"]: entry["id"] for entry in regions}
    for entry in regions:
        entry["neighbours"] = sorted(rename[value] for value in entry["neighbours"]
                                     if value in rename)
        entry.pop("_label_index")

    published = np.full(land.shape, -1, dtype=np.int32)
    order_of = {entry["id"]: order for order, entry in enumerate(regions)}
    for label, region_id in rename.items():
        published.reshape(-1)[cells_of(label)] = order_of[region_id]

    major = [row for row in regions if row["area_km2"] >= minimum_km2]
    return {
        "schema_version": SCHEMA_VERSION,
        "region_count": len(regions),
        # Regions big enough for the size rule to have applied. The rest are
        # islands, which cannot merge into a neighbour they do not have.
        "major_region_count": len(major),
        "island_count": sum(1 for row in regions if row["isolated"]),
        "land_area_km2": round(land_area, 1),
        "minimum_region_km2": round(float(minimum_km2), 1),
        "target_region_count": int(target_count),
        "landform_thresholds": thresholds,
        "merged_small_regions": int(merged),
        "inputs_used": sorted(
            name for name, value in (("moisture", moisture),
                                     ("temperature", temperature),
                                     ("biome_id", biome_id),
                                     ("bedrock_id", bedrock_id),
                                     ("drainage_km2", drainage_km2))
            if value is not None),
        "regions": regions,
        "region_map": published,
        **({"local_rebuild": {"regions_divided_again": redivided,
                              "regions_kept": len(fixed)}}
           if held is not None else {}),
    }


def region_anchors(regions, region_map, wraps: bool = True, wraps_rows: bool = False) -> Dict[str, tuple]:
    """Each region's anchor: the cell deepest inside it, as (row, column).

    A region's name is drawn from its anchor, not from its number. The
    number is its rank by area, so a regeneration that adds or removes one
    region (an island grouped with its coast, a small region merged away)
    renumbers, and so renamed, most regions whose ground did not change. The
    anchor depends on the region's own cells and nothing else: the cells
    that survive the most four-neighbour erosions of the region (longitude
    wraps, latitude does not, as in :func:`_neighbour_pairs`), the first of
    them in raster order. Deepest rather than first in raster order because
    the first cell lies on the region's edge, where a merged neighbour, a
    grouped island or a split moves it; the deepest cell moves only when
    the region's core does. ``region_map`` holds each region's index in
    ``regions``, as build_physiography and keep_regions leave it. With
    ``wraps`` False (a flat sheet that is not a torus) the east and west
    edges are a region's edge too; with ``wraps_rows`` (a sheet wrapped both
    ways) the north and south edges are not.
    """
    labels = np.asarray(region_map)
    current = np.where(labels >= 0, labels, -1).astype(np.int64)
    depth = np.zeros(labels.shape, dtype=np.int32)
    alive = current >= 0
    while alive.any():
        depth[alive] += 1
        interior = alive.copy()
        sides = ((np.roll(current, 1, axis=1), np.roll(current, -1, axis=1)) if wraps else
                 (np.concatenate([np.full_like(current[:, :1], -1), current[:, :-1]], axis=1),
                  np.concatenate([current[:, 1:], np.full_like(current[:, :1], -1)], axis=1)))
        rows = ((np.roll(current, 1, axis=0), np.roll(current, -1, axis=0)) if wraps_rows else
                (np.concatenate([current[:1], current[:-1]], axis=0),
                 np.concatenate([current[1:], current[-1:]], axis=0)))
        for neighbour in (*sides, *rows):
            interior &= neighbour == current
        if np.array_equal(interior, alive):
            break  # a region with no edge (one region over the whole globe)
        current = np.where(interior, current, -1)
        alive = interior
    flat_labels = labels.reshape(-1)
    inside = np.flatnonzero(flat_labels >= 0)
    # Deepest first within each region, then raster order.
    order = inside[np.lexsort((inside, -depth.reshape(-1)[inside], flat_labels[inside]))]
    ranked = flat_labels[order]
    first = np.flatnonzero(np.r_[True, ranked[1:] != ranked[:-1]])
    width = labels.shape[1]
    cell_of = {int(ranked[at]): int(order[at]) for at in first}
    return {region["id"]: divmod(cell_of[index], width)
            for index, region in enumerate(regions) if index in cell_of}


def name_regions(forge, regions, anchors) -> int:
    """Give each region a generated name, using the world's own languages.

    Named natural regions are the point of the exercise: an author writes
    "the Ash Barrens", not "physiographic region 12". The name forge already
    knows how to name a range, a desert or a wood in the language spoken
    where the feature sits, so each region simply asks for the vocabulary
    that suits its landform.

    Each name is drawn from the region's anchor (:func:`region_anchors`) and
    in the tongue spoken there, so a region on the same ground draws the
    same name whatever its number. They are drawn in number order, largest
    first: a region gained or lost changes only the draws after it, the
    smaller regions, and only where its name stood in the way of theirs.
    """
    named = 0
    for region in regions:
        row, column = anchors[region["id"]]
        try:
            region["name"] = forge.name(region["naming_kind"], region["id"],
                                        row, column, bucket="physiography",
                                        draw=("region", row, column))
            named += 1
        except (KeyError, ValueError, IndexError):
            # A world whose name forge cannot serve this vocabulary keeps the
            # descriptive label rather than losing the region.
            region["name"] = None
        if region.get("sand_sea") and region["name"]:
            _name_sand_sea(forge, region, (row, column))
    return named


def _name_sand_sea(forge, region, anchor) -> None:
    """Name a sand-sea region from the stem of the name the forge gave it.

    Built from the same stem rather than drawn afresh, so the forge's record
    of the names it has used, and every name drawn after this one, is
    exactly what it would have been: the regions named after it keep theirs.
    The form is chosen by the region's anchor, as its name was drawn.
    """
    etymology = getattr(forge, "etymology", {}).get("physiography", {})
    record = etymology.get(region["id"])
    stem = str((record or {}).get("stem") or "").strip()
    if not stem:
        return
    form = SAND_SEA_FORMS[zlib.crc32(f"{anchor[0]},{anchor[1]}".encode()) % len(SAND_SEA_FORMS)]
    region["name"] = form.format(stem=stem)
    etymology[region["id"]] = dict(record, name=region["name"])


def _category_index(value: Any, size: int) -> Optional[int]:
    """Return a safe display-vocabulary index without inventing a class."""
    if isinstance(value, bool):
        return None
    try:
        index = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    return index if 0 <= index < size else None


def _region_sources(report: Mapping[str, Any]) -> dict:
    """Index saved records once, retaining the last record of each ID."""
    if not isinstance(report, Mapping):
        return {}
    regions = [
        row for row in (report.get("regions") or [])
        if isinstance(row, Mapping) and row.get("id") is not None
    ]
    return {str(row.get("id")): row for row in regions}


def region_detail(report: Mapping[str, Any], region_id: str) -> Optional[dict]:
    """Expand one saved physiographic record for an author-facing page.

    The collection sidecar intentionally stays compact: neighbour references
    are stable ids and categorical measurements are numeric array values. A
    detail page needs readable names and link labels, but must derive them
    without mutating the saved report or guessing when an older/corrupt value
    falls outside the current vocabulary.
    """
    if not isinstance(report, Mapping):
        return None
    by_id = _region_sources(report)
    source = by_id.get(str(region_id))
    if source is None:
        return None
    return _expand_region_detail(source, by_id)


def region_details(report: Mapping[str, Any]) -> dict:
    """Expand a collection for one build without repeated full-index scans.

    The lookup is local to this call. A later build reads its current records
    again, including renamed neighbours and changed saved measurements.
    """
    by_id = _region_sources(report)
    return {identity: _expand_region_detail(source, by_id)
            for identity, source in by_id.items()}


def _expand_region_detail(source: Mapping[str, Any], by_id: Mapping[str, Any]) -> dict:

    # Shallow copying is sufficient: nested saved measurements are returned
    # unchanged, while every structure this adapter alters is newly created.
    detail = dict(source)

    if "dominant_biome_id" in source:
        from .biomes import BIOME_NAMES
        biome_id = source.get("dominant_biome_id")
        biome_index = _category_index(biome_id, len(BIOME_NAMES))
        detail["dominant_biome"] = {
            "id": biome_id,
            "name": (BIOME_NAMES[biome_index]
                     if biome_index is not None else None),
        }

    if "dominant_bedrock_id" in source:
        from .surface import BEDROCKS
        bedrock_id = source.get("dominant_bedrock_id")
        bedrock_index = _category_index(bedrock_id, len(BEDROCKS))
        bedrock = (BEDROCKS[bedrock_index]
                   if bedrock_index is not None else None)
        detail["dominant_bedrock"] = {
            "id": bedrock_id,
            "key": bedrock[0] if bedrock else None,
            "name": bedrock[1] if bedrock else None,
        }

    raw_neighbours = source.get("neighbours") or []
    if not isinstance(raw_neighbours, (list, tuple)):
        raw_neighbours = []
    neighbours = []
    for raw_id in raw_neighbours:
        neighbour_id = str(raw_id)
        neighbour = by_id.get(neighbour_id)
        neighbours.append({
            "id": neighbour_id,
            "name": neighbour.get("name") if neighbour else None,
            "label": neighbour.get("label") if neighbour else None,
        })
    detail["neighbours"] = neighbours
    return detail
