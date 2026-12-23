"""Biogeographic realms: the parts of a world whose wild life is its own.

Wallace (1876) divided Earth's land into realms whose animals differ more
from each other than they do within, and Holt et al. (2013) redrew them from
the ranges of 21,000 vertebrates. What sets the lines is isolation: the deep
sea between Bali and Lombok, the Sahara between Europe and Africa, the
Himalaya above India. Land that has long been cut off keeps life found nowhere
else (Australia's marsupials, Madagascar's lemurs); land that is joined shares
it (the Great American Interchange came over the Panama isthmus).

This layer draws those realms for every world, from what the world saves:

* **Land bridges at low sea level.** Shelves shallower than ``LOWSTAND_M``
  were dry land in every glacial low stand, so islands on the same shelf
  belong to the same landmass (Sundaland, Sahul); a deep channel, however
  narrow at the scale of the grid, does not join them.
* **Barriers on land.** High mountains, deep desert and ice sheets filter
  life, and so does a neck of land too narrow to carry much across. A
  landmass splits into several realms when its open, passable heart is
  divided by them into parts each large enough to be a realm.
* **Islands.** Land near a realm joins it; far islands that lie together
  form realms of their own (Holt's Oceanian realm).
* **Isolation and endemism.** Between two realms joined by land the barrier
  only filters; between two parted by sea, isolation grows with time. On a
  world without a Deep Time history that time is estimated from the width of
  the sea, opened at ``OPENING_KM_PER_MYR``; on a world built from a Deep Time
  era it is read from the history: the last era in which the two realms'
  crust lay in one landmass. Endemism (the share of a realm's beasts found
  nowhere else) grows with that time.

Deep Time adds lineages. Blocks of crust are tracked through the history as
(terrane, plate) pieces; two present landmasses that once lay in the same
supercontinent share deep lineages (a Gondwana signal), and a landmass made
of blocks that were apart until recently splits along the suture, as the
Oriental and Australian realms meet at Wallace's line.

The species maps read the realms (``species_ranges``): a species that walks
is native to the realm it thrives in most and to realms joined to it by land
within its lineage's age; across older seas it never arrived, however good
the ground. Farming spreads within its cradle's realm first (``domestication``).

Saved: ``bio_realm`` per land cell in world_data.npz (-1 at sea) and the
table in ``biogeographic_realms.json``. These are interpretations at the
scale of continents, not a census of any world's animals.
"""

from __future__ import annotations

import heapq
import json
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

SCHEMA_VERSION = 1
REALM_FILE = "biogeographic_realms.json"
LINEAGE_FILE = "geologic_lineage.json"
LINEAGE_SCHEMA = 1
#: The realms are measured on a grid at most this wide (about a degree):
#: realms are continents, and the flood below is per cell.
WORK_WIDTH = 360
#: Sea shallower than this was dry land at a glacial low stand (Earth's
#: last glacial maximum stood about 120-130 m below today's sea).
LOWSTAND_M = 130.0
#: Ground this high, deep desert (rain under a quarter of the Köppen dry
#: threshold) and ice sheets are barriers to wild life on land.
HIGH_BARRIER_M = 2500.0
DESERT_ARIDITY = 0.25
#: Passable land this close to a barrier or the sea is a neck, not a heart:
#: an isthmus like Panama's carries life across only slowly.
NECK_KM = 150.0
#: A realm's open heart must be at least this large on an Earth-sized planet
#: (scaled by the planet's area), and this share of the world's land.
MIN_CORE_KM2 = 600_000.0
MIN_CORE_LAND_SHARE = 0.025
EARTH_RADIUS_KM = 6371.0
#: Islands this close to a realm's land belong to it; far islands within the
#: second distance of each other form a realm of their own, at most
#: ``MAX_ISLAND_REALMS`` of them.
ISLAND_ATTACH_KM = 1000.0
ISLAND_GROUP_KM = 2000.0
MAX_ISLAND_REALMS = 4
#: A barrier on land costs this many times open ground to cross.
BARRIER_COST = 4.0
#: Without a Deep Time history, a sea between two realms is taken to have
#: opened at this rate (the Atlantic: 3,000-5,000 km in 130-180 Myr).
OPENING_KM_PER_MYR = 30.0
#: Endemism is 1 - exp(-isolation / this), so 25 Myr apart gives 0.63 and
#: 80 Myr 0.96; realms joined across a barrier on land keep the second.
ENDEMISM_MYR = 25.0
FILTER_ENDEMISM = 0.35
#: Deep Time: blocks apart this long before the present are separate realms
#: even where they have since collided; two realms count as joined in an era
#: when this share of their crust lay in one landmass.
RECENT_MYR = 30.0
JOINED_SHARE = 0.25

BARRIER_WORDS = {0: "a narrow neck of land", 1: "high mountains", 2: "deep desert",
                 3: "an ice sheet", 4: "the seam where two continents collided"}
SUTURE = 4


# ---------------------------------------------------------------------------
# Deep Time lineages
# ---------------------------------------------------------------------------

def lineage_from_history(history_dir: str, selected_age_myr: float) -> Optional[Dict[str, Any]]:
    """Which landmass each block of crust lay in, era by era, up to the kept era.

    A block is a (terrane, plate) piece of continental crust; the plate keeps
    two halves of a rifted terrane apart. A landmass is land at a low stand
    (above ``-LOWSTAND_M``), as for the present. Crust can change plates in a
    collision, so each era also records the landmass of each terrane as a
    whole, for a block that era does not hold. None when the folder holds no
    saved history."""
    from .geologic_history import CONTINENTAL, history_from_json
    from .geosite_ground import _components
    manifest_path = os.path.join(history_dir, "history.json")
    if not os.path.isfile(manifest_path):
        return None
    manifest = history_from_json(manifest_path)
    config = manifest.get("config") or {}
    n_plates = int(config.get("n_plates", 0) or 0)
    data_path = os.path.join(history_dir, os.path.basename(
        str(manifest.get("history_data_file") or "history_data.npz")))
    if n_plates <= 0 or not os.path.isfile(data_path):
        return None
    rows = sorted((row for row in manifest.get("snapshots") or []
                   if float(row.get("age_myr", 0.0)) <= float(selected_age_myr) + 1e-6),
                  key=lambda row: float(row["age_myr"]))
    snapshots = []
    n_terranes = 0
    with np.load(data_path) as data:
        for row in rows:
            prefix = str(row["array_prefix"])
            try:
                plate = np.asarray(data[f"{prefix}_plate_id"], np.int64)
                kind = np.asarray(data[f"{prefix}_crust_kind"])
                terrane = np.asarray(data[f"{prefix}_terrane_id"], np.int64)
                elevation = np.asarray(data[f"{prefix}_elevation_m"], np.float64)
            except KeyError:
                continue
            n_terranes = max(n_terranes, int(terrane.max()) + 1)
            continental = kind == CONTINENTAL
            labels, count = _components(elevation > -LOWSTAND_M)
            unit = np.where(continental & (terrane >= 0), terrane * n_plates + plate, -1)
            snapshots.append((float(row["age_myr"]), unit, np.where(unit >= 0, terrane, -1),
                              labels, count))
    if not snapshots or n_terranes <= 0:
        return None
    n_units = n_terranes * n_plates
    out = []
    for age, unit, terrane, labels, count in snapshots:
        out.append({"age_myr": round(age, 3),
                    "component": _dominant(unit, labels, count, n_units),
                    "terrane_component": _dominant(terrane, labels, count, n_terranes)})
    return {"schema_version": LINEAGE_SCHEMA, "selected_age_myr": float(selected_age_myr),
            "n_plates": n_plates, "n_terranes": n_terranes, "snapshots": out}


def _dominant(block, labels, count, size):
    """Each block's landmass: the one holding most of it, -1 when absent."""
    component = [-1] * size
    held = (block >= 0) & (labels >= 0)
    if held.any():
        pairs = np.bincount(block[held] * (count + 1) + labels[held],
                            minlength=size * (count + 1)).reshape(size, count + 1)
        for u in np.flatnonzero(pairs.sum(axis=1) > 0):
            component[int(u)] = int(np.argmax(pairs[u]))
    return component


def _components_of(row: Mapping[str, Any], n_plates: int) -> np.ndarray:
    """Per block, its landmass in one era, falling back on its terrane's."""
    component = np.asarray(row["component"], np.int64)
    whole = row.get("terrane_component")
    if whole:
        whole = np.asarray(whole, np.int64)
        terrane = np.arange(len(component)) // max(int(n_plates), 1)
        fallback = np.where(terrane < len(whole), whole[np.minimum(terrane, len(whole) - 1)], -1)
        component = np.where(component >= 0, component, fallback)
    return component


def write_lineage(foundation_path: str, out_dir: str, selected_age_myr: float) -> Optional[Dict[str, Any]]:
    """Keep the history's lineages beside a new world, as its foundation is kept:
    every rebuild reads the copy, not the history folder."""
    from .manifest import atomic_write_json
    if not foundation_path:
        return None
    lineage = lineage_from_history(os.path.dirname(os.path.abspath(foundation_path)),
                                   selected_age_myr)
    if lineage is not None:
        atomic_write_json(os.path.join(out_dir, LINEAGE_FILE), lineage)
    return lineage


def read_lineage(world_dir: str) -> Optional[Dict[str, Any]]:
    path = os.path.join(world_dir, LINEAGE_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, Mapping) or data.get("schema_version") != LINEAGE_SCHEMA:
        return None
    return dict(data)


def unit_map(plate_id, terrane_id, crust_kind, n_plates: int) -> np.ndarray:
    """The block of crust under each cell of the finished world, -1 where
    the foundation had none (seafloor, and land built since)."""
    plate = np.asarray(plate_id, np.int64)
    terrane = np.asarray(terrane_id, np.int64)
    continental = np.asarray(crust_kind) > 0
    return np.where(continental & (terrane >= 0) & (plate >= 0),
                    terrane * int(n_plates) + plate, -1).astype(np.int32)


# ---------------------------------------------------------------------------
# The working grid
# ---------------------------------------------------------------------------

class _Work:
    """The world's grid reduced to at most WORK_WIDTH, by block index.

    ``sheet`` (world/planar_grid.py ``Sheet``) is a flat world's: every
    block the same size, its east and west edges joined only on a torus."""

    def __init__(self, shape: Tuple[int, int], radius_km: float, sheet=None):
        h, w = shape
        self.fine = (h, w)
        self.w = min(w, WORK_WIDTH)
        self.h = max(2, int(round(h * self.w / w)))
        self.radius_km = float(radius_km)
        self.rows = (np.arange(h) * self.h) // h
        self.cols = (np.arange(w) * self.w) // w
        self.index = (self.rows[:, None] * self.w + self.cols[None, :]).ravel()
        self.n = self.h * self.w
        lat = np.deg2rad(90.0 - (np.arange(self.h) + 0.5) * 180.0 / self.h)
        self.lat = lat
        self.dy = math.pi * self.radius_km / self.h
        self.dx = 2.0 * math.pi * self.radius_km / self.w * np.maximum(np.cos(lat), 1e-3)
        self.area = (self.dy * self.dx)[:, None] * np.ones((1, self.w))
        self.sheet = sheet
        self.wraps = sheet is None or sheet.wraps
        if sheet is not None:
            self.dy = sheet.dy_km(self.h)
            self.dx = np.full(self.h, sheet.dx_km(self.w))
            self.area = np.full((self.h, self.w), self.dy * sheet.dx_km(self.w))

    def count(self, mask) -> np.ndarray:
        return np.bincount(self.index, weights=np.asarray(mask, np.float64).ravel(),
                           minlength=self.n).reshape(self.h, self.w)

    def share(self, mask) -> np.ndarray:
        total = np.bincount(self.index, minlength=self.n).reshape(self.h, self.w)
        return self.count(mask) / np.maximum(total, 1)

    def maximum(self, values) -> np.ndarray:
        out = np.full(self.n, -np.inf)
        np.maximum.at(out, self.index, np.asarray(values, np.float64).ravel())
        return out.reshape(self.h, self.w)

    def mean_where(self, values, where) -> np.ndarray:
        where = np.asarray(where, bool).ravel()
        weights = np.where(where, np.asarray(values, np.float64).ravel(), 0.0)
        total = np.bincount(self.index, weights=weights, minlength=self.n)
        count = np.bincount(self.index, weights=where.astype(np.float64), minlength=self.n)
        return np.where(count > 0, total / np.maximum(count, 1), np.nan).reshape(self.h, self.w)

    def mode(self, labels, where, size: int) -> np.ndarray:
        """The commonest non-negative label of each block, -1 when none."""
        labels = np.asarray(labels, np.int64).ravel()
        keep = np.asarray(where, bool).ravel() & (labels >= 0)
        out = np.full(self.n, -1, np.int64)
        if not keep.any() or size <= 0:
            return out.reshape(self.h, self.w)
        pairs = np.bincount(self.index[keep] * size + labels[keep], minlength=self.n * size)
        pairs = pairs.reshape(self.n, size)
        held = pairs.sum(axis=1) > 0
        out[held] = np.argmax(pairs[held], axis=1)
        return out.reshape(self.h, self.w)

    def grid(self):
        if self.sheet is not None:
            from .planar_grid import sheet_grid
            return sheet_grid(self.sheet, self.h, self.w)
        from .sphere import Grid
        return Grid(self.w, self.h, self.radius_km)

    def parts(self, mask) -> Tuple[np.ndarray, int]:
        """8-connected parts of ``mask`` (world/geosite_ground.py
        ``_components``), the east and west edges joined only where the
        world's are: a sheet that is not a torus is read one closed column
        wider."""
        from .geosite_ground import _components
        if self.wraps:
            return _components(mask)
        mask = np.asarray(mask, dtype=bool)
        padded = np.zeros((mask.shape[0], mask.shape[1] + 1), dtype=bool)
        padded[:, :-1] = mask
        labels, count = _components(padded)
        return labels[:, :-1], count


#: The eight cells around one, in the order the flood asks them.
_AROUND = tuple((di, dj) for di in (-1, 0, 1) for dj in (-1, 0, 1) if di or dj)


def _flood(work: _Work, passable: np.ndarray, cost: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """Which seed each passable cell is nearest by travel (costed km)."""
    from .flood_kernel import nearest_seed
    cells = np.flatnonzero((seeds >= 0) & passable)
    swept = nearest_seed(passable, cost, cells, seeds.ravel()[cells], dy=work.dy, dx=work.dx,
                         moves=_AROUND, wraps=work.wraps, mean=True)
    if swept is not None:
        return swept
    h, w = passable.shape
    ok = passable.ravel().tolist()
    step_cost = cost.ravel().tolist()
    dist = [math.inf] * (h * w)
    own = [-1] * (h * w)
    heap: List[Tuple[float, int]] = []
    for flat in cells:
        dist[int(flat)], own[int(flat)] = 0.0, int(seeds.ravel()[flat])
        heap.append((0.0, int(flat)))
    heapq.heapify(heap)
    dx = work.dx.tolist()
    dy = work.dy
    wraps = work.wraps
    while heap:
        d, f = heapq.heappop(heap)
        if d > dist[f]:
            continue
        i, j = divmod(f, w)
        for di, dj in _AROUND:
            ni = i + di
            if ni < 0 or ni >= h:
                continue
            if not wraps and not 0 <= j + dj < w:
                continue
            g = ni * w + (j + dj) % w
            if not ok[g]:
                continue
            step = math.hypot(dj * 0.5 * (dx[i] + dx[ni]), di * dy) \
                * 0.5 * (step_cost[f] + step_cost[g])
            if d + step < dist[g]:
                dist[g], own[g] = d + step, own[f]
                heapq.heappush(heap, (d + step, g))
    return np.asarray(own, np.int32).reshape(h, w)


def _neighbour_pairs(labels: np.ndarray, wraps: bool = True):
    """(a, b, cell a, cell b) for 8-neighbours with different non-negative
    labels, longitude wrapping (with ``wraps``: a flat sheet's edges meet
    only on a torus)."""
    h, w = labels.shape
    out = []
    for di, dj in ((0, 1), (1, -1), (1, 0), (1, 1)):
        a = labels[:h - di] if di else labels
        b = np.roll(labels, -dj, axis=1)[di:] if di else np.roll(labels, -dj, axis=1)
        rows = np.arange(h - di)[:, None] * np.ones((1, w), int)
        cols = np.ones((h - di, 1), int) * np.arange(w)[None, :]
        diff = (a >= 0) & (b >= 0) & (a != b)
        if not wraps:
            diff &= (cols + dj >= 0) & (cols + dj < w)
        if diff.any():
            ra, ca = rows[diff], cols[diff]
            out.append((a[diff], b[diff], ra * w + ca, (ra + di) * w + (ca + dj) % w))
    return out


# ---------------------------------------------------------------------------
# The realms
# ---------------------------------------------------------------------------

def build_realms(land, elevation, *, radius_km: float, aridity=None, biome_id=None,
                 units=None, lineage: Optional[Mapping[str, Any]] = None,
                 sheet=None) -> Dict[str, Any]:
    """Realms for one world: ``realm_map`` (int16, -1 at sea), the table,
    and the pairwise ``isolation_myr`` and ``gap_km`` between realms.

    ``units`` and ``lineage`` are a Deep Time world's blocks of crust
    (:func:`unit_map`) and their history (:func:`lineage_from_history`).

    ``sheet`` (world/planar_grid.py ``Sheet``) is a flat world's: blocks
    of one size, distances straight, the edges joined only on a torus,
    the size rules scaled by the sheet's area, and realms named by the part
    of the sheet they lie in."""
    from .sphere import jump_flood_distance
    land = np.asarray(land, bool)
    elevation = np.asarray(elevation, np.float64)
    work = _Work(land.shape, radius_km, sheet=sheet)
    _components = work.parts
    shape = (work.h, work.w)
    land_c = work.count(land) > 0
    low_c = land_c | (work.share(land | (elevation > -LOWSTAND_M)) >= 0.5)
    scale = (float(radius_km) / EARTH_RADIUS_KM) ** 2
    if sheet is not None:
        scale = sheet.width_km * sheet.height_km / (4.0 * math.pi * EARTH_RADIUS_KM ** 2)
    land_km2 = float(work.area[land_c].sum())
    min_core = max(MIN_CORE_KM2 * scale, MIN_CORE_LAND_SHARE * land_km2)

    # Barriers on land: 1 mountains, 2 desert, 3 ice.
    barrier = np.zeros(shape, np.int8)
    if biome_id is not None:
        from .biomes import BIOME_INDEX
        ice = work.share(land & (np.asarray(biome_id) == BIOME_INDEX["ice_cap"])) \
            / np.maximum(work.share(land), 1e-9)
        barrier[land_c & (ice >= 0.5)] = 3
    if aridity is not None:
        dry = work.mean_where(aridity, land)
        barrier[land_c & (barrier == 0) & (np.nan_to_num(dry, nan=9.0) < DESERT_ARIDITY)] = 2
    high = work.maximum(np.where(land, elevation, -np.inf))
    barrier[land_c & (high >= HIGH_BARRIER_M)] = 1

    # Deep Time: blocks of crust and which were apart RECENT_MYR ago.
    deep = units is not None and lineage is not None and lineage.get("snapshots")
    unit_c = None
    group_c = np.zeros(shape, np.int64)
    if deep:
        units = np.asarray(units, np.int64)
        n_units = int(lineage["n_plates"]) * int(lineage["n_terranes"])
        units = np.where(units < n_units, units, -1)
        unit_c = work.mode(units, land, n_units)
        selected = float(lineage["selected_age_myr"])
        recent = [row for row in lineage["snapshots"]
                  if float(row["age_myr"]) <= selected - RECENT_MYR + 1e-6]
        if recent:
            component = _components_of(recent[-1], lineage["n_plates"])
            group_c = np.where(unit_c >= 0, component[np.maximum(unit_c, 0)], -1)
            # Land built since (arcs, hotspots) belongs with the crust beside it.
            if (group_c >= 0).any():
                _, nearest = jump_flood_distance(work.grid(), group_c >= 0, labels=group_c)
                group_c = np.where(group_c >= 0, group_c, nearest)

    # A realm's heart is dry land; shelves only join landmasses.
    passable = land_c & (barrier == 0)
    open_heart = passable & (jump_flood_distance(work.grid(), ~passable)[0] > NECK_KM)
    seeds = np.full(shape, -1, np.int32)
    count = 0
    for group in np.unique(group_c[open_heart]):
        labels, n = _components(open_heart & (group_c == group))
        if not n:
            continue
        areas = np.bincount(labels[labels >= 0], weights=work.area[labels >= 0], minlength=n)
        for k in np.flatnonzero(areas >= min_core):
            seeds[labels == k] = count
            count += 1
    masses, n_masses = _components(low_c)
    dry = (masses >= 0) & land_c
    mass_area = np.bincount(masses[dry], weights=work.area[dry],
                            minlength=n_masses) if n_masses else np.zeros(0)
    # A landmass large enough to be a realm without an open heart (long and
    # narrow, or all desert) is one realm; with no realm-sized land at all,
    # the largest landmasses are.
    seeded = set(np.unique(masses[seeds >= 0]).tolist())
    for k in range(n_masses):
        if k not in seeded and mass_area[k] >= min_core:
            seeds[masses == k] = count
            count += 1
    if not count and n_masses:
        for k in np.flatnonzero(mass_area >= 0.25 * mass_area.max()):
            seeds[masses == k] = count
            count += 1
    cost = np.where(barrier > 0, BARRIER_COST, 1.0)
    labels = _flood(work, low_c, cost, seeds) if count else np.full(shape, -1, np.int32)

    # Islands: near ones join the nearest realm, far ones that lie together
    # form realms of their own.
    island = low_c & (labels < 0)
    island_realms = set()
    if island.any() and count:
        grid = work.grid()
        island_labels, n_islands = _components(island)
        # A bank with no dry land on it is sea, not an island.
        banks = np.bincount(island_labels[island & land_c], minlength=n_islands) == 0
        island &= ~np.isin(island_labels, np.flatnonzero(banks))
        attach = np.zeros(n_islands, bool)
        # Stepping stones: an island near one that has joined a realm joins it too.
        while True:
            near_km, near = jump_flood_distance(grid, labels >= 0, labels=labels)
            gap = np.full(n_islands, np.inf)
            np.minimum.at(gap, island_labels[island], near_km[island])
            joining = (gap <= ISLAND_ATTACH_KM) & ~attach & ~banks
            if not joining.any():
                break
            for k in np.flatnonzero(joining):
                cells = island_labels == k
                labels[cells] = int(near[cells][np.argmin(near_km[cells])])
            attach |= joining
        far = island & np.isin(island_labels, np.flatnonzero(~attach))
        if far.any():
            within = jump_flood_distance(grid, far)[0] <= ISLAND_GROUP_KM / 2.0
            clusters, n_clusters = _components(within)
            sizes = np.bincount(clusters[far & land_c], weights=work.area[far & land_c],
                                minlength=n_clusters)
            order = [int(k) for k in np.argsort(-sizes, kind="stable") if sizes[k] > 0]
            for k in order[:MAX_ISLAND_REALMS]:
                labels[far & (clusters == k)] = count
                island_realms.add(count)
                count += 1
            rest = far & (labels < 0)
            if rest.any():
                _, nearest = jump_flood_distance(grid, labels >= 0, labels=labels)
                labels[rest] = nearest[rest]
    labels = np.where(low_c, labels, -1).astype(np.int32)

    before = labels
    labels = _renumber(labels, land_c, work)
    island_realms = {int(labels[before == k][0]) for k in island_realms if (before == k).any()}
    island_realms.discard(-1)
    count = int(labels.max()) + 1 if (labels >= 0).any() else 0
    fine = np.where(land, labels.ravel()[work.index].reshape(land.shape), -1).astype(np.int16)
    if not count:
        return {"schema_version": SCHEMA_VERSION, "realm_map": fine, "realms": [],
                "isolation_myr": [], "gap_km": [], "linked": [], "basis": "none"}

    # Between realms: land links and the narrowest sea.
    linked = np.zeros((count, count), bool)
    link_barrier = np.zeros((count, count, 5), np.int64)
    for a, b, fa, fb in _neighbour_pairs(np.where(low_c, labels, -1), work.wraps):
        linked[a, b] = linked[b, a] = True
        kinds = np.maximum(barrier.ravel()[fa], barrier.ravel()[fb]).astype(np.int64)
        seam = (kinds == 0) & (group_c.ravel()[fa] != group_c.ravel()[fb])
        kinds[seam] = SUTURE
        np.add.at(link_barrier, (a, b, kinds), 1)
        np.add.at(link_barrier, (b, a, kinds), 1)
    grid = work.grid()
    gap = np.zeros((count, count))
    on_land = land_c & (labels >= 0)
    for a in range(count):
        distance = jump_flood_distance(grid, on_land & (labels == a))[0]
        for b in range(count):
            if b != a:
                cells = on_land & (labels == b)
                gap[a, b] = float(distance[cells].min()) if cells.any() else math.inf
    gap = np.minimum(gap, gap.T)
    gap[linked] = 0.0
    isolation = np.where(linked, 0.0, gap / OPENING_KM_PER_MYR)
    np.fill_diagonal(isolation, 0.0)
    basis = np.full((count, count), "sea_width", dtype=object)
    basis[linked] = "land"
    if deep and unit_c is not None:
        isolation, basis = _deep_isolation(work, labels, land_c, unit_c, lineage,
                                           isolation, basis, linked)
    realms = _table(work, labels, land_c, isolation, gap, linked, link_barrier, basis,
                    island_realms)
    return {"schema_version": SCHEMA_VERSION, "realm_map": fine, "realms": realms,
            "isolation_myr": [[round(float(v), 1) for v in row] for row in isolation],
            "gap_km": [[round(float(v), 0) if math.isfinite(v) else None for v in row]
                       for row in gap],
            "linked": linked.astype(int).tolist(),
            "basis": "deep_time" if deep else "present_geography"}


def _renumber(labels: np.ndarray, land_c: np.ndarray, work: _Work) -> np.ndarray:
    """Realms numbered largest first by dry land, so a world's numbering
    reads by size; a realm with no dry land is none."""
    held = labels >= 0
    if not held.any():
        return labels
    dry = held & land_c
    size = np.bincount(labels[dry], weights=work.area[dry], minlength=int(labels.max()) + 1)
    order = np.argsort(-size, kind="stable")
    order = [int(k) for k in order if size[k] > 0]
    lookup = np.full(int(labels.max()) + 1, -1, np.int32)
    lookup[order] = np.arange(len(order), dtype=np.int32)
    return np.where(held, lookup[np.maximum(labels, 0)], -1).astype(np.int32)


def _deep_isolation(work, labels, land_c, unit_c, lineage, isolation, basis, linked):
    """Myr since each pair of realms' crust last lay in one landmass."""
    count = isolation.shape[0]
    n_units = int(lineage["n_plates"]) * int(lineage["n_terranes"])
    weights = np.zeros((count, n_units))
    held = land_c & (labels >= 0) & (unit_c >= 0)
    np.add.at(weights, (labels[held], unit_c[held]), work.area[held])
    selected = float(lineage["selected_age_myr"])
    # The present is the finished world's own coast, which already parts
    # them; the history says since when.
    snapshots = sorted((row for row in lineage["snapshots"]
                        if float(row["age_myr"]) < selected - 1e-6),
                       key=lambda row: -float(row["age_myr"]))
    if not snapshots:
        return isolation, basis
    first = float(snapshots[-1]["age_myr"])
    known = weights.sum(axis=1) > 0
    out, why = isolation.copy(), basis.copy()
    last = np.full((count, count), np.nan)
    for row in snapshots:
        component = _components_of(row, lineage["n_plates"])
        valid = component >= 0
        if not valid.any():
            continue
        size = int(component.max()) + 1
        mass = np.zeros((count, size))
        for u in np.flatnonzero(valid & (weights.sum(axis=0) > 0)):
            mass[:, component[u]] += weights[:, u]
        total = mass.sum(axis=1)
        share = (mass @ mass.T) / np.maximum(np.outer(total, total), 1e-12)
        newly = np.isnan(last) & (share >= JOINED_SHARE) & (np.outer(total, total) > 0)
        last[newly] = float(row["age_myr"])
    for a in range(count):
        for b in range(count):
            if a == b or linked[a, b] or not (known[a] and known[b]):
                continue
            out[a, b] = selected - (last[a, b] if np.isfinite(last[a, b]) else first)
            why[a, b] = "deep_time" if np.isfinite(last[a, b]) else "deep_time_never"
    return out, why


def endemism(isolation_myr: Optional[float], linked: bool) -> float:
    """The share of a realm's beasts found nowhere else."""
    if isolation_myr is None:
        return 1.0
    sea = 1.0 - math.exp(-max(float(isolation_myr), 0.0) / ENDEMISM_MYR)
    return max(sea, FILTER_ENDEMISM) if linked else sea


def endemism_words(score: float) -> str:
    if score >= 0.7:
        return "most of its beasts live nowhere else"
    if score >= 0.4:
        return "many of its beasts live nowhere else"
    if score >= 0.15:
        return "some of its beasts live nowhere else"
    return "nearly all its beasts are shared with its neighbours"


def _band(lat: float, island: bool) -> str:
    if lat >= 55:
        word = "Boreal"
    elif lat >= 23:
        word = "Northern"
    elif lat > -23:
        word = "Tropical"
    elif lat > -55:
        word = "Southern"
    else:
        word = "Austral"
    return word + (" island" if island else "")


_SIDES = {2: ("Western", "Eastern"), 3: ("Western", "Central", "Eastern"),
          4: ("Western", "West-central", "East-central", "Eastern"),
          5: ("Western", "West-central", "Central", "East-central", "Eastern")}
_ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")


def _sheet_band(lat: float, island: bool) -> str:
    """A flat world's band: the third of the sheet a realm lies in, north
    the top (its frame degrees are a position, never a latitude)."""
    word = "Northern" if lat > 30.0 else "Southern" if lat < -30.0 else "Middle"
    return word + (" island" if island else "")


def _names(rows: Sequence[Dict[str, Any]], sheet=None) -> List[str]:
    """Names by where a realm lies: its latitude band, and west to east
    within a band that holds several (on a flat world's ``sheet``, the third
    of the sheet it lies in)."""
    band_of = _band if sheet is None else _sheet_band
    bands: Dict[str, List[int]] = {}
    for index, row in enumerate(rows):
        bands.setdefault(band_of(row["centroid"]["latitude_deg"], row["island"]), []).append(index)
    names = [""] * len(rows)
    for band, members in bands.items():
        if len(members) == 1:
            names[members[0]] = f"{band} realm"
            continue
        ordered = sorted(members, key=lambda i: rows[i]["centroid"]["longitude_deg"])
        sides = _SIDES.get(len(ordered))
        for place, index in enumerate(ordered):
            if not sides:
                names[index] = f"{band} realm {_ROMAN[place] if place < len(_ROMAN) else place + 1}"
            elif band in ("Northern", "Southern"):
                names[index] = f"{band[:5]}-{sides[place].lower()} realm"
            else:
                names[index] = f"{sides[place]} {band.lower()} realm"
    return names


def _table(work, labels, land_c, isolation, gap, linked, link_barrier, basis, island_realms):
    count = isolation.shape[0]
    xyz = np.stack([np.cos(work.lat)[:, None] * np.cos(np.deg2rad(
        -180.0 + (np.arange(work.w) + 0.5) * 360.0 / work.w))[None, :],
        np.cos(work.lat)[:, None] * np.sin(np.deg2rad(
            -180.0 + (np.arange(work.w) + 0.5) * 360.0 / work.w))[None, :],
        np.sin(work.lat)[:, None] * np.ones((1, work.w))], axis=-1)
    land_total = float(work.area[land_c].sum()) or 1.0
    rows = []
    for a in range(count):
        cells = land_c & (labels == a)
        area = float(work.area[cells].sum())
        centre = (xyz[cells] * work.area[cells][:, None]).sum(axis=0)
        norm = float(np.linalg.norm(centre)) or 1.0
        lat = math.degrees(math.asin(max(-1.0, min(1.0, centre[2] / norm))))
        lon = math.degrees(math.atan2(centre[1], centre[0]))
        if work.sheet is not None and cells.any():
            # A flat sheet's middle is its blocks' mean in frame degrees.
            rr, cc = np.nonzero(cells)
            lat = float(90.0 - (rr.mean() + 0.5) * 180.0 / work.h)
            lon = float(-180.0 + (cc.mean() + 0.5) * 360.0 / work.w)
        others = [b for b in range(count) if b != a]
        if others:
            iso = min(float(isolation[a, b]) for b in others)
            sisters = sorted(others, key=lambda b: (float(isolation[a, b]), float(gap[a, b])))
            sisters = [b for b in sisters if float(isolation[a, b]) <= iso * 1.25 + 1.0][:3]
        else:
            iso, sisters = None, []
        joined = bool(linked[a].any())
        score = endemism(iso, joined)
        links = []
        for b in np.flatnonzero(linked[a]):
            kinds = link_barrier[a, b]
            links.append({"realm": int(b), "barrier": BARRIER_WORDS[int(np.argmax(kinds))]})
        nearest = sisters[0] if sisters else None
        rows.append({
            "id": a, "key": f"B{a + 1}",
            "area_km2": round(area, 0), "land_share": round(area / land_total, 4),
            "centroid": {"latitude_deg": round(lat, 2), "longitude_deg": round(lon, 2)},
            "island": a in island_realms,
            "isolation_myr": None if iso is None else round(iso, 1),
            "isolation_basis": (None if nearest is None else str(basis[a, nearest])),
            "sea_gap_km": (None if nearest is None or linked[a, nearest]
                           or not math.isfinite(gap[a, nearest]) else round(float(gap[a, nearest]), 0)),
            "endemism": round(score, 3),
            "endemism_words": endemism_words(score),
            "sister_realms": [int(b) for b in sisters],
            "land_links": links,
        })
    for row, name in zip(rows, _names(rows, work.sheet)):
        row["name"] = name
    for row in rows:
        row["sister_names"] = [rows[b]["name"] for b in row["sister_realms"]]
        row["text"] = realm_sentence(row, rows)
    return rows


def _myr(value: float) -> str:
    value = float(value)
    if value >= 10:
        return f"{int(round(value / 5.0) * 5):,} million years"
    if value >= 1:
        return f"{round(value):,} million years"
    return "less than a million years"


def realm_sentence(row: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> str:
    """One plain sentence for a cell or a place in this realm."""
    name = row.get("name") or "a realm"
    words = row.get("endemism_words") or endemism_words(float(row.get("endemism") or 0))
    iso = row.get("isolation_myr")
    if iso is None:
        return f"Part of the {name}, the world's only realm: all its beasts are its own."
    links = row.get("land_links") or []
    if links and float(iso) <= 0:
        other = rows[int(links[0]["realm"])]["name"] if int(links[0]["realm"]) < len(rows) else "next"
        return (f"Part of the {name}, joined by land to the {other} across "
                f"{links[0]['barrier']}: {words}.")
    basis = row.get("isolation_basis")
    if basis == "deep_time":
        return f"Part of the {name}, isolated for {_myr(iso)}: {words}."
    if basis == "deep_time_never":
        return (f"Part of the {name}, never joined to another realm in the {_myr(iso)} "
                f"of the world's record: {words}.")
    gap = row.get("sea_gap_km")
    sea = f"{int(round(float(gap) / 100.0) * 100):,} km of open sea" if gap else "open sea"
    return f"Part of the {name}, cut off by {sea}, perhaps for {_myr(iso)}: {words}."


# ---------------------------------------------------------------------------
# Saved worlds
# ---------------------------------------------------------------------------

def summarise(result: Mapping[str, Any]) -> Dict[str, Any]:
    """The JSON-safe table: everything except the raster."""
    return {key: value for key, value in result.items() if not isinstance(value, np.ndarray)}


def published(result: Mapping[str, Any]) -> Dict[str, Any]:
    """A short summary for world_summary.json."""
    return {
        "count": len(result.get("realms") or []),
        "basis": result.get("basis"),
        "realms": [{key: row[key] for key in ("id", "name", "area_km2", "isolation_myr", "endemism")}
                   for row in result.get("realms") or []],
    }


def read_table(world_dir: str) -> Optional[Dict[str, Any]]:
    """The saved realm table, or None when the world has none."""
    if not world_dir:
        return None
    try:
        with open(os.path.join(world_dir, REALM_FILE), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, Mapping) and data.get("realms") is not None else None


def reachable(table: Mapping[str, Any], origin: int, lineage_myr: float) -> List[int]:
    """Realms a walker could reach from ``origin``: every realm joined to it
    (through any chain of realms) by land within the lineage's age."""
    isolation = np.asarray(table.get("isolation_myr") or [], np.float64)
    count = isolation.shape[0] if isolation.ndim == 2 else 0
    if not 0 <= origin < count:
        return []
    seen = {origin}
    stack = [origin]
    while stack:
        a = stack.pop()
        for b in np.flatnonzero(isolation[a] <= float(lineage_myr)):
            if int(b) not in seen:
                seen.add(int(b))
                stack.append(int(b))
    return sorted(seen)


def land_groups(table: Mapping[str, Any]) -> List[int]:
    """Each realm's group of realms joined to it by land."""
    linked = np.asarray(table.get("linked") or [], bool)
    count = linked.shape[0] if linked.ndim == 2 else 0
    group = [-1] * count
    for start in range(count):
        if group[start] >= 0:
            continue
        group[start] = start
        stack = [start]
        while stack:
            a = stack.pop()
            for b in np.flatnonzero(linked[a]):
                if group[int(b)] < 0:
                    group[int(b)] = start
                    stack.append(int(b))
    return group
