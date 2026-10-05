"""The ground a Living History run plays out on: the land cut into parcels.

A history run does not re-simulate the planet. It advances polities over the
world as it was solved, and it needs that world in a form a few hundred years
of yearly ticks can afford: the land divided into *parcels*, each a patch of
ground one realm can hold, with what the ground gives (people it can feed,
how much its rain swings from year to year, trade it touches) measured once.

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

GROUND_SCHEMA_VERSION = 1
#: The history grid is at most this many cells across.
MAX_WIDTH = 480
#: A parcel is about this big, unless the world's land asks for fewer.
TARGET_PARCEL_KM2 = 110_000.0
#: And there are never more than this many of them.
MAX_PARCELS = 1400
#: Crossing onto a river draining this much is a step of its own.
RIVER_KM2 = 80_000.0
#: People a square kilometre of the best ground feeds, before any surplus.
PEAK_DENSITY = 30.0
#: Suitability below this feeds nobody.
SUITABILITY_FLOOR = 0.08
#: Two port parcels this close across water trade, and can reach one another.
SEA_LINK_KM = 900.0

_NEIGHBOURS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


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


def _cell_area_km2(H: int, W: int, radius_km: float) -> np.ndarray:
    edges = np.radians(90.0 - np.arange(H + 1) * 180.0 / H)
    band = np.abs(np.sin(edges[:-1]) - np.sin(edges[1:]))
    return (radius_km ** 2 * (2.0 * math.pi / W) * band)[:, None] * np.ones((1, W))


def _lat_lon(H: int, W: int) -> Tuple[np.ndarray, np.ndarray]:
    lat = 90.0 - (np.arange(H) + 0.5) * 180.0 / H
    lon = -180.0 + (np.arange(W) + 0.5) * 360.0 / W
    return lat, lon


def gc_km(lat1, lon1, lat2, lon2, radius_km: float):
    """Great-circle distance, in km, between points in degrees (arrays welcome)."""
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


def read_world(world_dir: str, *, fingerprint_only=False) -> Dict[str, Any]:
    """The saved fields and records a history run reads, and nothing else."""
    path = os.path.join(world_dir, "world_data.npz")
    wanted = ("land", "elevation", "suitability", "realm", "precip_annual", "drainage_km2",
              "resource_development_potential", "lake")
    seasons = [f"season_{name}_precip_raw" for name in ("midwinter", "spring", "midsummer", "autumn")]
    if fingerprint_only:
        wanted, seasons = ("land", "realm", "suitability"), []
    arrays: Dict[str, np.ndarray] = {}
    with np.load(path, allow_pickle=False) as data:
        files = set(data.files)
        for key in wanted + tuple(seasons):
            if key in files:
                arrays[key] = np.asarray(data[key])
    if "land" not in arrays or "realm" not in arrays:
        raise ValueError("This world has no saved realms to run history over; rebuild it once first.")
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    return {"arrays": arrays, "summary": summary, "lore": lore}


@lru_cache(maxsize=32)
def _saved_fingerprint(root, stamp):
    return fingerprint(read_world(root, fingerprint_only=True))


def saved_fingerprint(world_dir):
    from .freshness import input_stamp
    root = os.path.realpath(world_dir)
    stamp = input_stamp(root, ("world_data.npz", "world_summary.json", "world_lore.json"))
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
    """8-connected components, wrapping east-west."""
    H, W = mask.shape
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
                rr, cc = r + dr, (c + dc) % W
                if 0 <= rr < H and mask[rr, cc] and comp[rr, cc] < 0:
                    comp[rr, cc] = n
                    stack.append((rr, cc))
        n += 1
    return comp, n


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
    for key in ("land", "realm", "suitability"):
        if key in arrays:
            value = np.ascontiguousarray(arrays[key])
            digest.update(key.encode())
            digest.update(str(value.shape).encode())
            digest.update(value.tobytes())
    summary, lore = world["summary"], world["lore"]
    towns = [(row["id"], row["row"], row["col"], row["name"]) for row in _settlement_rows(summary)]
    realms = [(row.get("id"), row.get("name"), row.get("capital"))
              for row in lore.get("realms") or [] if isinstance(row, Mapping)]
    digest.update(json.dumps([towns, realms, (summary.get("planet") or {}).get("seed")],
                             sort_keys=True, default=str).encode())
    return digest.hexdigest()[:24]


def build_ground(world: Mapping[str, Any], seed: int) -> Ground:
    """Cut the saved world's land into parcels and measure each one."""
    from .names import _stable_hash

    arrays, summary, lore = world["arrays"], world["summary"], world["lore"]
    land = np.asarray(arrays["land"], bool)
    h, w = land.shape
    k = max(1, -(-w // MAX_WIDTH))
    while h % k or w % k:
        k += 1
        if k > w:
            k = 1
            break
    H, W = h // k, w // k
    radius = float((summary.get("planet") or {}).get("radius_km") or 6371.0)
    lake = np.asarray(arrays.get("lake", np.zeros_like(land)), bool)
    ground_land = land & ~lake
    share = _block(ground_land.astype(np.float32), k)
    L = share >= 0.5
    realm_full = np.asarray(arrays["realm"], np.int32)
    owner_label = _block_mode(realm_full, ground_land, k)
    owner_label = np.where(L, owner_label, -1)
    # A block that is land but whose own cells hold no realm stays unclaimed.
    suit = _block(np.nan_to_num(np.asarray(arrays.get("suitability", land.astype(np.float32)), np.float32)),
                  k, weights=ground_land.astype(np.float32))
    elev = _block(np.nan_to_num(np.asarray(arrays.get("elevation", np.zeros_like(land, np.float32)))),
                  k, weights=ground_land.astype(np.float32))
    precip = _block(np.nan_to_num(np.asarray(arrays.get("precip_annual", np.full(land.shape, 600.0)))),
                    k, weights=ground_land.astype(np.float32))
    drainage = _block(np.nan_to_num(np.asarray(arrays.get("drainage_km2", np.zeros(land.shape)))), k, how="max")
    resource = _block(np.nan_to_num(np.asarray(arrays.get("resource_development_potential",
                                                          np.full(land.shape, 0.4, np.float32)))),
                      k, weights=ground_land.astype(np.float32))
    seasonal = None
    keys = [f"season_{name}_precip_raw" for name in ("midwinter", "spring", "midsummer", "autumn")]
    if all(key in arrays for key in keys):
        stack = np.stack([np.nan_to_num(np.asarray(arrays[key], np.float32)) for key in keys])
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
    cost = 1.0 + 2.0 * np.clip((elev - 900.0) / 1800.0, 0.0, 1.5)

    land_km2 = float(area[L].sum())
    target = max(TARGET_PARCEL_KM2, land_km2 / MAX_PARCELS)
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
    seed_lat: List[float] = []
    seed_lon: List[float] = []
    seed_label: List[int] = []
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
        seed_lat.append(float(lat[r]))
        seed_lon.append(float(lon[c]))
        seed_label.append(label)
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
        seed_lat.append(float(lat[r]))
        seed_lon.append(float(lon[c]))
        seed_label.append(label)
    # Every piece of every realm's ground (and of the unclaimed land) is
    # reached: a piece with no seed of its own gets one if it is big enough,
    # and otherwise joins the nearest parcel of the same owner.
    labels = _flood(L, owner_label, seeds, cost, river, dy, dx)
    stray = L & (labels < 0)
    if stray.any():
        comp, n = _components(stray)
        for index in range(n):
            cells = np.argwhere(comp == index)
            comp_area = float(area[cells[:, 0], cells[:, 1]].sum())
            label = int(owner_label[cells[0, 0], cells[0, 1]])
            same = [s for s, value in enumerate(seed_label) if value == label]
            if comp_area >= target * 0.15 or not same:
                best = max(cells.tolist(), key=lambda rc: (suit[rc[0], rc[1]], -rc[0], -rc[1]))
                seeds.append((best[0], best[1]))
                seed_town.append(None)
                seed_lat.append(float(lat[best[0]]))
                seed_lon.append(float(lon[best[1]]))
                seed_label.append(label)
                labels[cells[:, 0], cells[:, 1]] = len(seeds) - 1
            else:
                cy, cx = cells.mean(axis=0)
                d = gc_km(lat[int(cy)], lon[int(cx)], np.asarray(seed_lat)[same],
                          np.asarray(seed_lon)[same], radius)
                labels[cells[:, 0], cells[:, 1]] = same[int(np.argmin(d))]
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
    p_precip = np.bincount(idx, weights=area_f * precip.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    p_elev = np.bincount(idx, weights=area_f * elev.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    p_resource = np.bincount(idx, weights=area_f * resource.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    p_river = np.bincount(idx, weights=river.ravel()[on].astype(float), minlength=P) > 0
    if seasonal is not None:
        p_season = np.bincount(idx, weights=area_f * seasonal.ravel()[on], minlength=P) / np.maximum(p_area, 1e-9)
    else:
        p_season = np.full(P, 0.32)
    # How much the rain swings from one year to the next. On Earth the
    # coefficient of variation of annual rainfall is about 0.1-0.15 in wet,
    # even climates and 0.3-0.5 in dry or strongly seasonal ones.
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
    for a, b in ((labels, np.roll(labels, -1, axis=1)), (labels[:-1], labels[1:])):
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
    sea_links: List[List[int]] = [[] for _ in range(P)]
    ports = np.flatnonzero(port)
    if len(ports) > 1:
        d = gc_km(cy[ports][:, None], cx[ports][:, None], cy[ports][None, :], cx[ports][None, :], radius)
        for i, a in enumerate(ports.tolist()):
            for j, b in enumerate(ports.tolist()):
                if a < b and d[i, j] <= SEA_LINK_KM and b not in neighbours[a]:
                    sea_links[a].append(b)
                    sea_links[b].append(a)
    # Climate zones: harvests across a region rise and fail together. Zones
    # are tiles about 1,500 km on a side.
    zone_deg = max(6.0, math.degrees(1500.0 / radius))
    zrow = np.floor((90.0 - cy) / zone_deg).astype(int)
    zcols = max(1, int(round(360.0 / zone_deg)))
    zcol = np.floor((cx + 180.0) / 360.0 * zcols).astype(int) % zcols
    zone = zrow * zcols + zcol
    trade = (1.0 + 0.45 * port + 0.25 * p_river + 0.3 * market + 0.5 * np.clip(p_resource, 0.0, 1.0))

    realms = []
    languages = _languages(summary)
    for value, row in sorted(_realm_rows(lore).items()):
        realms.append({"value": int(value), "id": str(row["id"]), "name": str(row.get("name") or row["id"]),
                       "capital": str(row.get("capital") or ""), "culture_id": row.get("culture_id"),
                       "allies": list(row.get("allies") or []), "rivals": list(row.get("rivals") or []),
                       "disputes": [str(d) for d in row.get("disputes") or [] if isinstance(d, str)],
                       "family": languages.get(f"C{value + 1}")})
    return Ground(
        labels=labels, shape=(H, W), step=k, radius_km=radius, area=p_area, capacity=capacity,
        rain_cv=rain_cv, trade=trade, rough=rough, port=port, river=p_river, market=market,
        resource=p_resource, precip=p_precip, elevation=p_elev, seasonality=seasonality,
        lon=cx, lat=cy, seed_lonlat=(p_lon, p_lat), zone=zone, initial_owner=initial, seat=seat,
        towns=parcel_towns, neighbours=neighbours, edge_cells=pairs, sea_links=sea_links,
        settlements=towns, realms=realms, fingerprint=fingerprint(world),
        land_km2=land_km2, target_km2=target)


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
    for parcel in range(ground.count):
        rows_idx, cols_idx = np.nonzero(labels == parcel)
        mask = np.zeros((H, W), bool)
        mask[rows_idx, cols_idx] = True
        rings = []
        for ring in _rings(mask):
            simple = simplify_ring([(float(y), float(x)) for y, x in ring], 0.35)
            if len(simple) >= 3:
                rings.append(_lonlat(simple, H, W))
        parcels.append(rings)
    segments: Dict[Tuple[int, int], List[Tuple[Tuple[int, int], Tuple[int, int]]]] = {}
    right = np.roll(labels, -1, axis=1)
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
