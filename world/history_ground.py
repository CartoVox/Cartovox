"""The ground a Living History run plays out on: the land cut into parcels.

A history run does not re-simulate the planet. It advances polities over the
world as it was solved, and it needs that world in a form a few hundred years
of yearly ticks can afford: the land divided into *parcels*, each a patch of
ground one realm can hold, with scenario capacity and rain variability
inferred once from its saved suitability and climate, and its recorded routes.

Parcels are seeded at the world's own settlements, and at evenly spaced
points on land no settlement claims, then grown from their seeds by travel
cost the way the realms and provinces were (``world/provinces.py``): a
mountain is dear to cross and a great river is a step of its own, so a parcel
edge -- and so every border a history run can move -- falls on a ridge or a
river rather than a straight line. A parcel never straddles the border the
simulation drew, so at the first year of a run the parcels, coloured by their
owners, are exactly the present political map.

Everything here is read from the saved world and is deterministic: the same
world gives the same parcels in any process.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import math
import os
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .manifest import read_json
from .planar_grid import current_sheet

GROUND_SCHEMA_VERSION = 4
#: 5: the fields of the food beyond the fields (history_wild.WILD_FIELDS).
#: 6: the realms of wild life, which say where herds were kept.
FINGERPRINT_VERSION = 6
# Every numerical field consumed by build_ground, including seasonal rain.
GROUND_FIELDS = (
    "land", "elevation", "suitability", "realm", "precip_annual", "drainage_km2",
    "resource_development_potential", "lake",
) + tuple(f"season_{name}_precip_raw" for name in ("midwinter", "spring", "midsummer", "autumn"))
from .history_capacity import FOOD_FIELDS, FOOD_OPTIONAL_FIELDS
GROUND_FIELDS = tuple(dict.fromkeys((*GROUND_FIELDS, *FOOD_FIELDS, *FOOD_OPTIONAL_FIELDS)))
from .history_wild import WILD_FIELDS
#: Everything a history run reads from the saved arrays: the ground's own
#: fields (which the shared population reference also reads) and those of
#: its fisheries, herds and wild food, which only a run reads.
HISTORY_FIELDS = tuple(dict.fromkeys((*GROUND_FIELDS, *WILD_FIELDS)))
HISTORY_INPUT_FILES = (
    "world_data.npz", "world_summary.json", "world_lore.json", "world_features.geojson",
    "world.json", "world_config.json", "world_brief.json", "lexicon.json", "transport_source.json",
    "biogeographic_realms.json", "domestication.json",
)
#: A parcel is about this big, unless the world's land asks for fewer.
TARGET_PARCEL_KM2 = 110_000.0
#: A spacing target, not permission to merge disconnected islands or owners.
TARGET_PARCELS = 1400
#: Crossing onto a river draining this much is a step of its own.
RIVER_KM2 = 80_000.0
#: Scenario residents per square kilometre of the best settlement ground.
PEAK_DENSITY = 30.0
#: Suitability below this contributes no residential capacity.
SUITABILITY_FLOOR = 0.08
#: What a harbour adds to a parcel's trade (1.0 for every parcel, more for a
#: great river, a market town and the resources its ground holds). ``port``
#: is the parcel's harbour at the start: a port town stands in it.
HARBOUR_TRADE = 0.45

_NEIGHBOURS = ((-1, 0), (0, -1), (0, 1), (1, 0))


class Ground:
    """The parcels and what each one holds, as plain arrays (index = parcel)."""

    def __init__(self, **fields: Any) -> None:
        self.__dict__.update(fields)

    @property
    def count(self) -> int:
        return int(self.area.shape[0])


# ---------------------------------------------------------------------------
# Reading the saved world
# ---------------------------------------------------------------------------

def _block(values: np.ndarray, k: int, how: str = "mean",
           weights: Optional[np.ndarray] = None) -> np.ndarray:
    h, w = values.shape
    H, W = h // k, w // k
    v = values[:H * k, :W * k].reshape(H, k, W, k).astype(np.float64)
    if how == "max":
        return v.max(axis=(1, 3))
    if weights is None:
        return v.mean(axis=(1, 3))
    wt = weights[:H * k, :W * k].reshape(H, k, W, k).astype(np.float64)
    total = wt.sum(axis=(1, 3))
    return np.where(total > 0, (v * wt).sum(axis=(1, 3)) / np.maximum(total, 1e-12), 0.0)


def _block_mode(labels: np.ndarray, mask: np.ndarray, k: int) -> np.ndarray:
    """The commonest label among each block's masked cells (-1 when none)."""
    h, w = labels.shape
    H, W = h // k, w // k
    lab = labels[:H * k, :W * k].reshape(H, k, W, k).transpose(0, 2, 1, 3).reshape(H * W, k * k)
    ok = mask[:H * k, :W * k].reshape(H, k, W, k).transpose(0, 2, 1, 3).reshape(H * W, k * k)
    out = np.full(H * W, -1, np.int32)
    if k == 1:
        out = np.where(ok[:, 0], lab[:, 0], -1).astype(np.int32)
        return out.reshape(H, W)
    vals = np.where(ok, lab.astype(np.int64) + 1, 0)  # 0 = not land
    # Count each label per block: offset labels by block so one bincount does it.
    top = int(vals.max()) + 1
    flat = (np.arange(H * W)[:, None] * top + vals).ravel()
    counts = np.bincount(flat, minlength=H * W * top).reshape(H * W, top)
    counts[:, 0] = 0  # sea never wins
    best = counts.argmax(axis=1)
    has = counts.max(axis=1) > 0
    out[has] = best[has] - 1
    return out.reshape(H, W)


def _wraps() -> bool:
    """Whether the history grid's east and west edges meet: always on a
    globe, only on a torus on the flat world's sheet a run measures on
    (world/planar_grid.py ``measuring``)."""
    sheet = current_sheet()
    return sheet is None or sheet.wraps


def _east(labels: np.ndarray) -> np.ndarray:
    """Each cell's east neighbour; at a flat sheet's east edge, itself."""
    if _wraps():
        return np.roll(labels, -1, axis=1)
    return np.concatenate([labels[:, 1:], labels[:, -1:]], axis=1)


def _cell_area_km2(H: int, W: int, radius_km: float) -> np.ndarray:
    sheet = current_sheet()
    if sheet is not None:
        return np.full((H, W), sheet.cell_km2(H, W))
    edges = np.radians(90.0 - np.arange(H + 1) * 180.0 / H)
    band = np.abs(np.sin(edges[:-1]) - np.sin(edges[1:]))
    return (radius_km ** 2 * (2.0 * math.pi / W) * band)[:, None] * np.ones((1, W))


def _lat_lon(H: int, W: int) -> Tuple[np.ndarray, np.ndarray]:
    lat = 90.0 - (np.arange(H) + 0.5) * 180.0 / H
    lon = -180.0 + (np.arange(W) + 0.5) * 360.0 / W
    return lat, lon


def gc_km(lat1, lon1, lat2, lon2, radius_km: float):
    """Great-circle distance, in km, between points in degrees (arrays welcome);
    straight across the flat world's sheet a run measures on."""
    sheet = current_sheet()
    if sheet is not None:
        return sheet.km(lat1, lon1, lat2, lon2)
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dl = np.radians(np.asarray(lon2) - np.asarray(lon1))
    cos = np.sin(p1) * np.sin(p2) + np.cos(p1) * np.cos(p2) * np.cos(dl)
    return radius_km * np.arccos(np.clip(cos, -1.0, 1.0))


def _realm_rows(lore: Mapping[str, Any]) -> Dict[int, Dict[str, Any]]:
    from .provinces import _realm_rows as rows
    return rows(lore)


def _languages(summary: Mapping[str, Any]) -> Dict[str, str]:
    names = summary.get("names") or {}
    return {str(k): str(v) for k, v in (names.get("languages") or {}).items() if v}


#: The last archives' history fields, by path and file stamp: every lore save
#: read them again (35 ms at Quick) from an archive it does not change.
_FIELDS: Dict[str, Tuple[tuple, Dict[str, np.ndarray]]] = {}


def _saved_fields(path: str) -> Dict[str, np.ndarray]:
    """The archive's :data:`HISTORY_FIELDS`, each a copy of its own."""
    stat = os.stat(path)
    stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    real = os.path.realpath(path)
    held = _FIELDS.get(real)
    if held is None or held[0] != stamp:
        arrays: Dict[str, np.ndarray] = {}
        with np.load(path, allow_pickle=False) as data:
            files = set(data.files)
            for key in HISTORY_FIELDS:
                if key in files:
                    arrays[key] = np.asarray(data[key])
        _FIELDS.pop(real, None)
        _FIELDS[real] = held = (stamp, arrays)
        while len(_FIELDS) > 2:
            _FIELDS.pop(next(iter(_FIELDS)))
    return {key: value.copy() for key, value in held[1].items()}


def read_world(world_dir: str, *, fingerprint_only=False,
               summary: Optional[Dict[str, Any]] = None,
               lore: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One input snapshot for the engine and its freshness proof.

    ``fingerprint_only`` remains accepted for callers of the older API, but
    cannot omit fields the engine uses. The saved fingerprint is memoized by
    all its input file stamps instead. A caller already holding the saved
    summary or lore (a lore save, world/population.saved_reference) passes
    it rather than have 15 MB of JSON read again.
    """
    arrays = _saved_fields(os.path.join(world_dir, "world_data.npz"))
    if "land" not in arrays or "realm" not in arrays:
        raise ValueError("This world has no saved realms to run history over; rebuild it once first.")
    if summary is None:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    if lore is None:
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    from .manager import saved_world_seed
    from .tongues import specs_from_world_dir
    from .decision_maps import season_weights_for
    from .biogeography import read_table
    seed = saved_world_seed(world_dir)
    if seed is None:
        seed = (summary.get("planet") or {}).get("seed")
    return {"arrays": arrays, "summary": summary, "lore": lore,
            "seed": seed, "routes": history_routes(world_dir, summary=summary,
                shape=arrays["land"].shape, radius_km=(summary.get("planet") or {}).get("radius_km") or 6371.0),
            "tongue_specs": specs_from_world_dir(world_dir),
            "bio_realms": read_table(world_dir),
            "farming_cradles": [(int(row["row"]), int(row["column"])) for row in
                                (read_json(os.path.join(world_dir, "domestication.json"), {}) or {})
                                .get("centres") or [] if "row" in row and "column" in row],
            "growing_season_weights": season_weights_for(world_dir).tolist()}


def history_routes(world_dir, **kwargs):
    """The exact map routes used by the current history engine, without prose."""
    from .history_transport import read_routes
    return read_routes(world_dir, **kwargs)


def political_sources(row):
    from .lore_status import field_status
    return {key: field_status(row, key) for key in ("allies", "rivals", "disputes")}


@lru_cache(maxsize=32)
def _saved_fingerprint(root, stamp):
    return fingerprint(read_world(root, fingerprint_only=True))


def saved_fingerprint(world_dir):
    from .freshness import input_stamp
    root = os.path.realpath(world_dir)
    stamp = input_stamp(root, HISTORY_INPUT_FILES)
    return _saved_fingerprint(root, stamp)


# ---------------------------------------------------------------------------
# Seeds and the flood
# ---------------------------------------------------------------------------

def _settlement_rows(summary: Mapping[str, Any]) -> List[Dict[str, Any]]:
    from .provinces import settlements
    rows = settlements(summary)
    tiers = {"cradles": 0, "secondary_centres": 1, "towns": 2}
    detail = {}
    for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        for index, row in enumerate(summary.get(key) or [], 1):
            if isinstance(row, Mapping):
                detail[f"{prefix}{index}"] = row
    for row in rows:
        source = detail.get(row["id"], {})
        row["port"] = bool(source.get("port"))
        row["tier"] = tiers.get({"C": "cradles", "s": "secondary_centres", "t": "towns"}[row["id"][0]], 2)
    return rows


def _snap(L: np.ndarray, r: int, c: int, radius: int = 3) -> Optional[Tuple[int, int]]:
    H, W = L.shape
    if 0 <= r < H and L[r, c % W]:
        return r, c % W
    best = None
    for d in range(1, radius + 1):
        for dr in range(-d, d + 1):
            for dc in range(-d, d + 1):
                rr, cc = r + dr, (c + dc) % W
                if 0 <= rr < H and L[rr, cc]:
                    score = dr * dr + dc * dc
                    if best is None or score < best[0]:
                        best = (score, rr, cc)
        if best:
            return best[1], best[2]
    return None


def _components(mask: np.ndarray) -> Tuple[np.ndarray, int]:
    """Edge-connected components, wrapping east-west (on a flat sheet, only a torus)."""
    H, W = mask.shape
    wraps = _wraps()
    comp = np.full(mask.shape, -1, np.int32)
    n = 0
    for r0, c0 in zip(*np.nonzero(mask)):
        if comp[r0, c0] >= 0:
            continue
        stack = [(int(r0), int(c0))]
        comp[r0, c0] = n
        while stack:
            r, c = stack.pop()
            for dr, dc in _NEIGHBOURS:
                if not wraps and not 0 <= c + dc < W:
                    continue
                rr, cc = r + dr, (c + dc) % W
                if 0 <= rr < H and mask[rr, cc] and comp[rr, cc] < 0:
                    comp[rr, cc] = n
                    stack.append((rr, cc))
        n += 1
    return comp, n


def _label_boxes(labels: np.ndarray, count: int):
    """Bounding slices for dense labels without an optional SciPy dependency."""
    rows, cols = np.nonzero(labels >= 0)
    indices = labels[rows, cols]
    low_r, low_c = np.full(count, labels.shape[0]), np.full(count, labels.shape[1])
    high_r, high_c = np.full(count, -1), np.full(count, -1)
    np.minimum.at(low_r, indices, rows)
    np.minimum.at(low_c, indices, cols)
    np.maximum.at(high_r, indices, rows)
    np.maximum.at(high_c, indices, cols)
    return [(slice(int(r0), int(r1) + 1), slice(int(c0), int(c1) + 1))
            for r0, r1, c0, c1 in zip(low_r, high_r, low_c, high_c)]


def _flood(L: np.ndarray, owner_label: np.ndarray, seeds: Sequence[Tuple[int, int]],
           cost: np.ndarray, river: np.ndarray, dy: float, dx: np.ndarray) -> np.ndarray:
    """Which seed each land cell is nearest by travel, never across a realm border."""
    H, W = L.shape
    n = H * W
    ok = L.ravel().tolist()
    lab = owner_label.ravel().tolist()
    cost_l = cost.ravel().tolist()
    river_l = river.ravel().tolist()
    dx_l = dx.tolist()
    dist = [math.inf] * n
    own = [-1] * n
    heap: List[Tuple[float, int, int]] = []
    for index, (r, c) in enumerate(seeds):
        f = r * W + c
        if ok[f] and own[f] < 0:
            dist[f], own[f] = 0.0, index
            heap.append((0.0, f, index))
    heapq.heapify(heap)
    river_step = 0.8 * dy
    wraps = _wraps()
    while heap:
        d, f, s = heapq.heappop(heap)
        if d > dist[f] or own[f] != s:
            continue
        i, j = divmod(f, W)
        here = lab[f]
        for di, dj in _NEIGHBOURS:
            ni = i + di
            if ni < 0 or ni >= H:
                continue
            if not wraps and not 0 <= j + dj < W:
                continue
            g = ni * W + (j + dj) % W
            if not ok[g] or lab[g] != here:
                continue
            step = math.hypot(dj * 0.5 * (dx_l[i] + dx_l[ni]), di * dy) * cost_l[g]
            if river_l[g] and not river_l[f]:
                step += river_step
            nd = d + step
            if nd < dist[g]:
                dist[g], own[g] = nd, s
                heapq.heappush(heap, (nd, g, s))
    return np.asarray(own, np.int32).reshape(H, W)


# ---------------------------------------------------------------------------
# The ground
# ---------------------------------------------------------------------------

def fingerprint(world: Mapping[str, Any]) -> str:
    """What a history run depends on, hashed: if it changes, the run is stale."""
    arrays = world["arrays"]
    digest = hashlib.sha256()
    digest.update(f"history-inputs-v{FINGERPRINT_VERSION}".encode())
    from .history_capacity import VERSION as food_version
    digest.update(f"food-capacity-v{food_version}".encode())
    from .history_wild import VERSION as wild_version
    digest.update(f"wild-food-v{wild_version}".encode())
    for key in HISTORY_FIELDS:
        digest.update(key.encode())
        if key in arrays:
            value = np.ascontiguousarray(arrays[key])
            digest.update(str(value.dtype).encode())
            digest.update(str(value.shape).encode())
            digest.update(value.tobytes())
        else:
            digest.update(b"missing")
    summary, lore = world["summary"], world["lore"]
    planet = summary.get("planet") or {}
    realms = [{"owner": owner, "political_sources": political_sources(row), **{key: row.get(key) for key in
               ("id", "name", "capital", "culture_id", "allies", "rivals", "disputes")}}
              for owner, row in sorted(_realm_rows(lore).items())]
    # Empty custom-tongue mappings may still carry a catalogue lexicon overlay.
    specs = world.get("tongue_specs", {})
    inputs = {"towns": _settlement_rows(summary), "realms": realms,
              "languages": _languages(summary),
              "seed": world.get("seed", planet.get("seed")),
              "radius_km": planet.get("radius_km") or 6371.0,
              "growing_season_weights": world.get("growing_season_weights"),
              "farming_cradles": world.get("farming_cradles") or [],
              "bio_realms": [[row.get("id") for row in (world.get("bio_realms") or {}).get("realms") or []],
                             (world.get("bio_realms") or {}).get("gap_km")],
              "routes": world.get("routes") or [],
              "tongues": dict(specs), "lexicon": getattr(specs, "lexicon", None)}
    digest.update(json.dumps(inputs, sort_keys=True, separators=(",", ":"), default=str).encode())
    return digest.hexdigest()[:24]


def _flood_by_owner(land, owners, seeds, cost, river, dy, dx, memo, *, full_labels=None):
    """Reuse independently solved owner regions, using current ground and seeds.

    The full flood never steps into another owner's cells. Relative raster
    order and seed order stay identical in each subproblem, including ties.
    Global seed numbering and all following aggregate calculations are fresh.
    A full audit supplies the oracle labels instead of reading any receipt.
    """
    from .publication_cache import input_digest

    result = np.full(land.shape, -1, dtype=np.int32) if full_labels is None else full_labels
    by_owner = {}
    for index, (row, col) in enumerate(seeds):
        by_owner.setdefault(int(owners[row, col]), []).append((index, row, col))
    wraps = _wraps()
    for owner, entries in by_owner.items():
        rows, cols = np.nonzero(land & (owners == owner))
        top, bottom = int(rows.min()), int(rows.max()) + 1
        # A wrapped owner can cross the seam. Keep the world's exact wrap
        # distance; on flat ground a crop cannot create an edge connection.
        left, right = (0, land.shape[1]) if wraps else (int(cols.min()), int(cols.max()) + 1)
        window = (slice(top, bottom), slice(left, right))
        inside = (owners[window] == owner) & land[window]
        local_seeds = [(r - top, c - left) for _, r, c in entries]
        row_distances = dx[top:bottom]
        # Values outside this mask can never be visited by the owner's flood.
        key = input_digest((wraps, inside, local_seeds, cost[window][inside],
                            river[window][inside], dy, row_distances))
        current = np.asarray([index for index, _, _ in entries], dtype=np.int32)
        if full_labels is not None:
            labels = full_labels[rows, cols]
            positions = np.searchsorted(current, labels)
            memo.put(key, np.where(labels >= 0, positions, -1).tolist())
            continue
        size, seed_count = len(rows), len(entries)

        def valid(value):
            return (isinstance(value, list) and len(value) == size
                    and all(type(n) is int and -1 <= n < seed_count for n in value))

        held = memo.get(key, accept=valid)
        if held is None:
            # Only this owner is traversable; all its cells have the same
            # owner value regardless of absolute position or numeric ID.
            labels = _flood(inside, inside, local_seeds, cost[window], river[window],
                            dy, row_distances)[inside]
            memo.put(key, labels.tolist())
        else:
            labels = np.asarray(held, dtype=np.int32)
        result[rows, cols] = np.where(labels >= 0, current[np.maximum(labels, 0)], -1)
    return result


def build_ground(world: Mapping[str, Any], seed: int, *, flood_memo=None, prime_flood=False) -> Ground:
    """Cut the saved world's land into parcels and measure each one."""
    from .names import _stable_hash

    arrays, summary, lore = world["arrays"], world["summary"], world["lore"]
    from .history_parcels import MAX_HISTORY_CELLS, MAX_HISTORY_PARCELS
    land = np.asarray(arrays["land"])
    if land.ndim != 2 or not land.size or land.size > MAX_HISTORY_CELLS:
        raise ValueError(f"History needs a two-dimensional ground grid of at most {MAX_HISTORY_CELLS:,} cells.")
    if land.dtype.kind not in "biu" or not np.isin(land, [0, 1]).all():
        raise ValueError("History land must be a binary cell mask.")
    land = land.astype(bool, copy=False)
    H, W = land.shape
    k = 1  # Never replace coastlines or owner boundaries with a block majority.
    radius = float((summary.get("planet") or {}).get("radius_km", 6371.0))
    if not np.isfinite(radius) or radius <= 0:
        raise ValueError("History needs a finite positive planet radius.")
    lake = np.asarray(arrays.get("lake", np.zeros_like(land)))
    if lake.shape != land.shape or lake.dtype.kind not in "biu" or not np.isin(lake, [0, 1]).all():
        raise ValueError("History lakes must be a binary mask on the saved land grid.")
    lake = lake.astype(bool, copy=False)
    L = land & ~lake
    if not L.any():
        raise ValueError("This world has no non-lake land on which to run history.")
    realm_full = np.asarray(arrays["realm"])
    if (realm_full.shape != land.shape or realm_full.dtype.kind not in "iu"
            or realm_full.min() < -1 or realm_full.max() > np.iinfo(np.int32).max):
        raise ValueError("History realm owners must be integer IDs on the saved land grid.")
    realm_full = realm_full.astype(np.int32, copy=False)
    owner_label = np.where(L, realm_full, -1)
    unknown_owners = set(np.unique(owner_label[L]).tolist()) - {-1} - set(_realm_rows(lore))
    if unknown_owners:
        raise ValueError("History cannot identify all saved realm owners; restore the realm records or rebuild this world.")
    missing = []

    def field(key, fallback):
        if key not in arrays:
            missing.append(key)
        value = np.asarray(arrays[key] if key in arrays else fallback(), np.float64)
        if value.shape != land.shape or not np.isfinite(value).all():
            raise ValueError(f"History {key} must contain finite values on the saved ground grid.")
        return value

    suit = field("suitability", lambda: land.astype(float))
    elev = field("elevation", lambda: np.zeros(land.shape))
    precip = field("precip_annual", lambda: np.full(land.shape, 600.0))
    drainage = field("drainage_km2", lambda: np.zeros(land.shape))
    resource = field("resource_development_potential", lambda: np.full(land.shape, 0.4))
    seasonal = None
    keys = [f"season_{name}_precip_raw" for name in ("midwinter", "spring", "midsummer", "autumn")]
    if all(key in arrays for key in keys):
        stack = np.stack([np.asarray(arrays[key], np.float32) for key in keys])
        if stack.ndim != 3 or not stack.size or not np.isfinite(stack).all():
            raise ValueError("History seasonal rain must have matching finite grids.")
        total = np.maximum(stack.sum(axis=0), 1e-6)
        peak = stack.max(axis=0) / total  # 0.25 = even through the year
        sh, sw = peak.shape
        # Season fields are kept at half resolution; sample them onto the
        # history grid at each cell's centre.
        rows_at = np.minimum(((np.arange(H) + 0.5) * sh / H).astype(int), sh - 1)
        cols_at = np.minimum(((np.arange(W) + 0.5) * sw / W).astype(int), sw - 1)
        seasonal = peak[rows_at][:, cols_at]
    river = drainage >= RIVER_KM2
    area = _cell_area_km2(H, W, radius)
    lat, lon = _lat_lon(H, W)
    dy = math.pi * radius / H
    dx = np.maximum(2.0 * math.pi * radius / W * np.cos(np.radians(lat)), 0.05 * dy)
    if current_sheet() is not None:
        # A flat world's sheet: square cells at every row.
        dy = current_sheet().dy_km(H)
        dx = np.full(H, current_sheet().dx_km(W))
    cost = 1.0 + 2.0 * np.clip((elev - 900.0) / 1800.0, 0.0, 1.5)

    land_km2 = float(area[L].sum())
    target = max(TARGET_PARCEL_KM2, land_km2 / TARGET_PARCELS)
    spacing = math.sqrt(target) * 1.05

    # Seeds: settlements first, then evenly spaced ground none of them claims.
    towns = _settlement_rows(summary)
    seeds: List[Tuple[int, int]] = []
    seed_town: List[Optional[int]] = []
    town_cell: List[Optional[Tuple[int, int]]] = []
    for row in towns:
        cell = _snap(L, int(row["row"]) // k, int(row["col"]) // k)
        town_cell.append(cell)
    order = sorted(range(len(towns)), key=lambda i: (towns[i]["tier"], -towns[i]["score"], towns[i]["id"]))
    # The distance from each cell to the nearest seed of the same owner,
    # kept within one spacing of every seed (further is "far enough").
    nearest = np.full((H, W), np.inf)
    reach_rows = int(math.ceil(spacing / dy)) + 1

    def near_seed(r: int, c: int, limit: float, label: int) -> bool:
        return bool(nearest[r, c] < limit)

    def place(r: int, c: int, label: int) -> None:
        r0, r1 = max(0, r - reach_rows), min(H, r + reach_rows + 1)
        span = int(math.ceil(spacing / max(float(dx[r0:r1].min()), 1e-6))) + 1
        cols = np.arange(c - min(span, W // 2), c + min(span, W // 2) + 1) % W
        if not _wraps():
            cols = np.arange(max(0, c - span), min(W, c + span + 1))
        d = gc_km(lat[r0:r1, None], lon[None, cols], lat[r], lon[c], radius)
        window = nearest[r0:r1][:, cols]
        same = owner_label[r0:r1][:, cols] == label
        nearest[np.arange(r0, r1)[:, None], cols[None, :]] = np.where(same, np.minimum(window, d), window)

    for i in order:
        cell = town_cell[i]
        if cell is None:
            continue
        r, c = cell
        label = int(owner_label[r, c])
        limit = spacing * (0.35 if towns[i]["tier"] < 2 else 0.55)
        if near_seed(r, c, limit, label):
            continue
        seeds.append((r, c))
        seed_town.append(i)
        place(r, c, label)
    rng = np.random.default_rng(_stable_hash((int(seed), "living-history/ground")) % (2 ** 31))
    rr, cc = np.nonzero(L)
    for idx in rng.permutation(len(rr)):
        r, c = int(rr[idx]), int(cc[idx])
        label = int(owner_label[r, c])
        if near_seed(r, c, spacing, label):
            continue
        seeds.append((r, c))
        seed_town.append(None)
        place(r, c, label)
        if len(seeds) > MAX_HISTORY_PARCELS:
            raise ValueError("This ground needs too many separate history parcels; reduce the source grid detail.")
    # Every disconnected piece needs its own parcel. Assigning a tiny island
    # to a distant parcel would silently create transport and a shared granary.
    if flood_memo is None or prime_flood:
        labels = _flood(L, owner_label, seeds, cost, river, dy, dx)
        if prime_flood and flood_memo is not None:
            _flood_by_owner(L, owner_label, seeds, cost, river, dy, dx, flood_memo,
                            full_labels=labels)
    else:
        labels = _flood_by_owner(L, owner_label, seeds, cost, river, dy, dx, flood_memo)
    stray = L & (labels < 0)
    if stray.any():
        for label in np.unique(owner_label[stray]):
            comp, n = _components(stray & (owner_label == label))
            if len(seeds) + n > MAX_HISTORY_PARCELS:
                raise ValueError("This ground needs too many separate history parcels; reduce the source grid detail.")
            boxes = _label_boxes(comp, n)
            for index, box in enumerate(boxes):
                rows, cols = np.nonzero(comp[box] == index)
                cells = np.column_stack((rows + box[0].start, cols + box[1].start))
                best = max(cells.tolist(), key=lambda rc: (suit[rc[0], rc[1]], -rc[0], -rc[1]))
                seeds.append((best[0], best[1]))
                seed_town.append(None)
                labels[cells[:, 0], cells[:, 1]] = len(seeds) - 1
    # Seeds whose parcel ended up empty are dropped, and the rest renumbered.
    used = np.unique(labels[labels >= 0])
    remap = np.full(len(seeds), -1, np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    labels = np.where(labels >= 0, remap[np.maximum(labels, 0)], -1).astype(np.int32)
    P = len(used)
    seed_town = [seed_town[i] for i in used]
    seeds = [seeds[i] for i in used]

    flat = labels.ravel()
    on = flat >= 0
    idx = flat[on]
    area_f = area.ravel()[on]
    p_area = np.bincount(idx, weights=area_f, minlength=P)
    density = PEAK_DENSITY * np.clip(suit.ravel()[on] - SUITABILITY_FLOOR, 0.0, None) ** 1.6
    capacity = np.bincount(idx, weights=area_f * density, minlength=P)
    suitability = np.bincount(idx, weights=area_f * suit.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    from .history_capacity import food_density
    crop_density, food_evidence = food_density(arrays, radius,
        season_weights=world.get("growing_season_weights"))
    food_capacity = capacity if crop_density is None else np.bincount(
        idx, weights=area_f * crop_density.ravel()[on], minlength=P)
    food_evidence['total_person_years'] = float(food_capacity.sum())
    p_precip = np.bincount(idx, weights=area_f * precip.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    p_elev = np.bincount(idx, weights=area_f * elev.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    p_resource = np.bincount(idx, weights=area_f * resource.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    p_river = np.bincount(idx, weights=river.ravel()[on].astype(float), minlength=P) > 0
    if seasonal is not None:
        p_season = np.bincount(idx, weights=area_f * seasonal.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    else:
        p_season = np.full(P, 0.32)
    # Scenario variability inferred from static rainfall and seasonal contrast,
    # not an observed annual-rainfall series or a calibrated climate prediction.
    seasonality = np.clip((p_season - 0.25) / 0.5, 0.0, 1.0)
    rain_cv = np.clip(0.08 + 0.28 * np.exp(-p_precip / 500.0) + 0.12 * seasonality, 0.08, 0.5)
    rough = np.clip((p_elev - 400.0) / 2200.0, 0.0, 1.0)
    p_lat = np.zeros(P)
    p_lon = np.zeros(P)
    for parcel, (r, c) in enumerate(seeds):
        p_lat[parcel], p_lon[parcel] = float(lat[r]), float(lon[c])
    # The parcel's centre of ground (its seed may sit at a town on its edge).
    rows_idx, cols_idx = np.nonzero(labels >= 0)
    lab_on = labels[rows_idx, cols_idx]
    wgt = area[rows_idx, cols_idx]
    cy = np.bincount(lab_on, weights=wgt * lat[rows_idx], minlength=P) / np.maximum(p_area, 1e-9)
    ang = np.radians(lon[cols_idx])
    sx = np.bincount(lab_on, weights=wgt * np.cos(ang), minlength=P)
    sy = np.bincount(lab_on, weights=wgt * np.sin(ang), minlength=P)
    cx = np.degrees(np.arctan2(sy, sx))

    initial = np.full(P, -1, np.int32)
    for parcel, (r, c) in enumerate(seeds):
        initial[parcel] = int(owner_label[r, c])

    # Towns in each parcel; the highest-tier one is its seat.
    parcel_towns: List[List[int]] = [[] for _ in range(P)]
    for i, cell in enumerate(town_cell):
        if cell is None:
            continue
        parcel = int(labels[cell[0], cell[1]])
        if parcel >= 0:
            parcel_towns[parcel].append(i)
    seat = np.full(P, -1, np.int32)
    port = np.zeros(P, bool)
    market = np.zeros(P, bool)
    for parcel, members in enumerate(parcel_towns):
        if members:
            members.sort(key=lambda i: (towns[i]["tier"], -towns[i]["score"], towns[i]["id"]))
            seat[parcel] = members[0]
            port[parcel] = any(towns[i]["port"] for i in members)
            market[parcel] = any(towns[i]["tier"] < 2 for i in members)
    # Adjacency: shared cell edges (4-neighbour, wrapping east-west).
    pairs: Dict[Tuple[int, int], int] = {}
    for a, b in ((labels, _east(labels)), (labels[:-1], labels[1:])):
        differ = (a != b) & (a >= 0) & (b >= 0)
        aa, bb = a[differ], b[differ]
        lo, hi = np.minimum(aa, bb), np.maximum(aa, bb)
        keys, counts = np.unique(lo.astype(np.int64) * P + hi, return_counts=True)
        for key, count in zip(keys.tolist(), counts.tolist()):
            pair = (key // P, key % P)
            pairs[pair] = pairs.get(pair, 0) + int(count)
    neighbours: List[Dict[int, int]] = [dict() for _ in range(P)]
    for (a, b), count in pairs.items():
        neighbours[a][b] = count
        neighbours[b][a] = count
    # Climate zones: harvests across a region rise and fail together. Zones
    # are tiles about 1,500 km on a side.
    zone_deg = max(6.0, math.degrees(1500.0 / radius))
    zrow = np.floor((90.0 - cy) / zone_deg).astype(int)
    zcols = max(1, int(round(360.0 / zone_deg)))
    zcol = np.floor((cx + 180.0) / 360.0 * zcols).astype(int) % zcols
    zone = zrow * zcols + zcol
    # A harbour's share stays apart: Living History keeps it only while a
    # port town stands in the parcel (history_engine.Engine.harbour).
    trade_inland = 1.0 + 0.25 * p_river + 0.3 * market + 0.5 * np.clip(p_resource, 0.0, 1.0)
    trade = trade_inland + HARBOUR_TRADE * port

    realms = []
    languages = _languages(summary)
    for value, row in sorted(_realm_rows(lore).items()):
        realms.append({"value": int(value), "id": str(row["id"]), "name": str(row.get("name") or row["id"]),
                       "capital": str(row.get("capital") or ""), "culture_id": row.get("culture_id"),
                       "allies": list(row.get("allies") or []), "rivals": list(row.get("rivals") or []),
                       "political_sources": political_sources(row),
                       "disputes": [str(d) for d in row.get("disputes") or [] if isinstance(d, str)],
                       "family": languages.get(f"C{value + 1}")})
    ground = Ground(
        labels=labels, shape=(H, W), step=k, radius_km=radius, area=p_area, capacity=capacity,
        food_capacity=food_capacity, suitability=suitability,
        rain_cv=rain_cv, trade=trade, trade_inland=trade_inland, rough=rough, port=port,
        river=p_river, market=market,
        resource=p_resource, precip=p_precip, elevation=p_elev, seasonality=seasonality,
        lon=cx, lat=cy, seed_lonlat=(p_lon, p_lat), zone=zone, initial_owner=initial, seat=seat,
        towns=parcel_towns, neighbours=neighbours, edge_cells=pairs,
        settlements=towns, realms=realms, fingerprint=fingerprint(world),
        land_km2=land_km2, target_km2=target, crop_density=crop_density)
    from .history_transport import project_routes
    ground.recorded_routes, ground.transport_evidence = project_routes(ground, world.get("routes") or [])
    sea_links = [set() for _ in range(P)]
    land_links = set()
    for route in ground.recorded_routes:
        for a, b in zip(route["parcels"], route["parcels"][1:]):
            if route["kind"] == "sea_lane":
                sea_links[a].add(b)
                sea_links[b].add(a)
            else:
                land_links.add((min(a, b), max(a, b)))
    ground.sea_links = [sorted(links) for links in sea_links]
    ground.land_route_links = sorted(land_links)
    ground.evidence = {
        "version": GROUND_SCHEMA_VERSION, "method": "native_grid_connected_parcels",
        "source_shape": [H, W], "represented_land_km2": float(p_area.sum()),
        "source_land_km2": land_km2, "parcels": P,
        "capacity_people": float(capacity.sum()),
        "capacity_basis": "Sum of cell area in km2 × 30 × max(settlement suitability − 0.08, 0)^1.6. A scenario capacity proxy for residence, growth and storage, not crop yield or a measured population.",
        "food_capacity": food_evidence,
        "suitability_basis": "Area-weighted mean of saved settlement suitability on non-lake parcel land; not inferred by inverting population capacity.",
        "variability_basis": "Scenario rain variability inferred from static rainfall and seasonal concentration; no observed interannual series.",
        "fallback_fields": missing + ([] if seasonal is not None else ["seasonal_rain"])
            + ([] if "lake" in arrays else ["lake"]),
        "limits": "Land is the saved non-lake cell mask. A parcel retains its source owner and edge-connected land. Cell detail below the saved resolution is unknown; suggested parcel spacing never overrides islands or realm boundaries.",
    }
    return ground


def parcel_at(ground: Ground, lon: float, lat: float) -> int:
    H, W = ground.shape
    r = int(np.clip((90.0 - lat) / 180.0 * H, 0, H - 1))
    c = int(np.clip((lon + 180.0) / 360.0 * W, 0, W - 1))
    parcel = int(ground.labels[r, c])
    if parcel >= 0:
        return parcel
    # A click on the sea beside a coast reads the nearest parcel.
    for d in range(1, 4):
        window = ground.labels[max(0, r - d):r + d + 1, [(c + dc) % W for dc in range(-d, d + 1)]]
        found = window[window >= 0]
        if found.size:
            values, counts = np.unique(found, return_counts=True)
            return int(values[np.argmax(counts)])
    return -1


# ---------------------------------------------------------------------------
# Geometry for the scrubber
# ---------------------------------------------------------------------------

def _lonlat(points: Sequence[Tuple[float, float]], H: int, W: int) -> List[List[float]]:
    return [[round(-180.0 + x * 360.0 / W, 3), round(90.0 - y * 180.0 / H, 3)] for y, x in points]


def geometry(ground: Ground) -> Dict[str, Any]:
    """Each parcel as rings, and each shared edge between two parcels as lines.

    The scrubber fills parcels in their owner's colour and draws an edge as a
    border only where the owners differ, so a year redraws without asking the
    server for anything.
    """
    from .provinces import _chains, _simplify as simplify_line
    from .realm_shapes import _rings, _simplify as simplify_ring

    labels = ground.labels
    H, W = labels.shape
    parcels = []
    for parcel, box in enumerate(_label_boxes(labels, ground.count)):
        mask = labels[box] == parcel
        rings = []
        for ring in _rings(mask):
            simple = simplify_ring([(float(y + box[0].start), float(x + box[1].start))
                                    for y, x in ring], 0.35)
            if len(simple) >= 3:
                rings.append(_lonlat(simple, H, W))
        parcels.append(rings)
    segments: Dict[Tuple[int, int], List[Tuple[Tuple[int, int], Tuple[int, int]]]] = {}
    right = _east(labels)
    differ = (labels != right) & (labels >= 0) & (right >= 0)
    for r, c in zip(*np.nonzero(differ)):
        a, b = int(labels[r, c]), int(right[r, c])
        segments.setdefault((min(a, b), max(a, b)), []).append(((int(r), int(c) + 1), (int(r) + 1, int(c) + 1)))
    below = labels[1:]
    differ = (labels[:-1] != below) & (labels[:-1] >= 0) & (below >= 0)
    for r, c in zip(*np.nonzero(differ)):
        a, b = int(labels[r, c]), int(below[r, c])
        segments.setdefault((min(a, b), max(a, b)), []).append(((int(r) + 1, int(c)), (int(r) + 1, int(c) + 1)))
    edges = []
    for (a, b), segs in sorted(segments.items()):
        lines = []
        for chain in _chains(segs):
            points = simplify_line([(float(y), float(x)) for y, x in chain], 0.35)
            if len(points) >= 2:
                lines.append(_lonlat(points, H, W))
        if lines:
            edges.append([a, b, lines])
    return {"shape": [H, W], "parcels": parcels, "edges": edges}
