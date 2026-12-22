"""The Cataclysm Lab: a supervolcano, an asteroid, a great quake or a risen
sea, played over a saved world.

Read from a saved world; nothing here writes beside it. An author clicks a
place on the World map and chooses what happens there; this module answers
with the event's measured consequences and a run of frames the panel plays
with a time scrubber (web/cataclysm-lab.js). Keeping an event is the
author's choice and goes through the paths every other edit takes: a dated
Chronicle event (world/historical_maps.py, with its Undo) and, for an impact
crater or a caldera, an ordinary Crater edit the Sculptor applies with a
rebuild (world/craters.py), so Undo and the kept previous version work.

The physics, its sources and its stated simplifications are written up in
docs/scientific-evidence/cataclysm-lab-2026-11-26/README.md. In short:

* **Tsunami travel time** is the shallow-water wave speed sqrt(g h) over the
  saved bathymetry, solved as a shortest-time path (Dijkstra) over the sea
  cells, so land shadows it and shallow shelves slow it.
* **Wave height** falls with distance from the source as its kind spreads
  (a point source as 1/r, a long rupture first cylindrically), and grows
  over shallow water by Green's law, A ∝ h^(-1/4); the run-up on a coast is
  the wave carried by Green's law into ten metres of water.
* **Ash** is a cloud of seeded particles released into an umbrella cloud
  over the vent, carried by the world's own saved winds for the season of
  the eruption, spread by eddy diffusion and settling out over hours to
  days; the deposit is the erupted volume they carry.
* **Volcanic winter** cools the planet by an amount that grows sublinearly
  with the erupted volume (sulphate aerosol saturates), peaks a year after
  the eruption and fades over a few; land and high latitudes cool more. The
  harvest it costs is read from the world's farmland.
* **Impact** sizes follow the pi-group crater scaling of the Earth Impact
  Effects Program (Collins, Melosh and Marcus 2005), its ejecta blanket
  McGetchin et al. (1973) and its quake magnitude Schultz and Gault (1975)
  as that paper gives them.
* **Megathrust** ruptures take their length and width from the subduction
  scaling of Blaser et al. (2010) and their slip from the seismic moment
  (Hanks and Kanamori 1979).
* **A risen sea** floods the land below the new level that the sea can
  reach, through the lowest ground (a priority flood), so a basin behind a
  ridge stays dry.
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

from .manifest import read_json, saved_world_stamp
from .ui_text import Text


KINDS = ("eruption", "impact", "megathrust", "flood")
SEASONS = ("midwinter", "spring", "midsummer", "autumn")
IMPACTORS = {"rock": 3000.0, "iron": 7800.0, "ice": 1000.0}
#: Frames a played event has, first to last.
FRAMES = 24
#: The widest grid the waves, ash and winter are solved on: the world's own
#: when it is narrower, else an area-mean copy this many cells wide.
SOLVE_WIDTH = 480
#: The widest picture a frame is drawn at.
PICTURE_WIDTH = 1440
#: Each control: (low, high, default, decimals).
CONTROLS = {
    "eruption": {"volume_km3": (0.001, 5000.0, 1.0, 4)},
    "impact": {"diameter_m": (10.0, 20000.0, 1000.0, 0),
               "velocity_kms": (11.0, 72.0, 20.0, 1),
               "angle_deg": (15.0, 90.0, 45.0, 0)},
    "megathrust": {"magnitude": (7.5, 9.6, 9.0, 1)},
    "flood": {"rise_m": (1.0, 300.0, 60.0, 0)},
}

# Physical constants and the stated choices (README, "Parameters").
SEA_WATER = 1000.0          # kg/m^3
TARGET_ROCK = 2500.0        # kg/m^3, crust under an impact
RIGIDITY = 4.0e10           # Pa, a subduction interface (Blaser et al. 2010 use 3-5e10)
UPLIFT_SHARE = 0.5          # sea-floor uplift as a share of the mean slip
SHORE_DEPTH_M = 10.0        # Green's law carries the wave into this depth for its run-up
MIN_DEPTH_M = 10.0
BREAKING = 0.78             # a wave cannot stand higher than this share of the depth
MAX_RUNUP_M = 1500.0
INUNDATION_LOSS_M_PER_KM = 1.0
ASH_PARTICLES = 4000
ASH_DAYS = 10.0
ASH_STEP_H = 3.0
ASH_DIFFUSIVITY = 1.0e5     # m^2/s, synoptic eddy diffusion
FALL_SHARE = 0.5            # of the bulk volume, the rest an ignimbrite near the vent
WINTER_YEARS = 8
GRAIN_SEASON_C = 10.0


def _number(raw: Mapping[str, Any], name: str, low: float, high: float,
            default: float, digits: int) -> float:
    value = raw.get(name, default)
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(Text("{name} must be a number.", name=name)) from None
    if isinstance(value, bool) or not math.isfinite(number):
        raise ValueError(Text("{name} must be a number.", name=name))
    return round(min(high, max(low, number)), digits)


def clean_event(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """The event an author asked for, every value checked and rounded, so
    the same event always reads (and caches) the same."""
    if not isinstance(raw, Mapping):
        raise ValueError(Text("Choose a cataclysm and a place for it."))
    kind = str(raw.get("kind") or "")
    if kind not in KINDS:
        raise ValueError(Text("Choose an eruption, an impact, a great quake or a rising sea."))
    lat = _number(raw, "lat", -90.0, 90.0, math.nan, 2) if "lat" in raw else math.nan
    lon = _number(raw, "lon", -540.0, 540.0, math.nan, 2) if "lon" in raw else math.nan
    if not (math.isfinite(lat) and math.isfinite(lon)) and kind != "flood":
        raise ValueError(Text("Choose a place on the map first."))
    event: Dict[str, Any] = {"kind": kind}
    if math.isfinite(lat) and math.isfinite(lon):
        event["lat"] = max(-89.5, min(89.5, lat))
        event["lon"] = round((lon + 180.0) % 360.0 - 180.0, 2)
    for name, (low, high, default, digits) in CONTROLS[kind].items():
        event[name] = _number(raw, name, low, high, default, digits)
    if kind == "eruption":
        from .eruption import MAGMAS, STYLES
        # Three significant figures, as the Lab's finer slider reads it:
        # 0.0123 km^3, 1,190 km^3.
        volume = event["volume_km3"]
        event["volume_km3"] = float(f"{volume:.3g}")
        season = str(raw.get("season") or "midsummer")
        event["season"] = season if season in SEASONS else "midsummer"
        event["collapse"] = raw.get("collapse", True) is not False
        # The way the author sends the ash, degrees from north; without it
        # the season's own wind carries it.
        toward = raw.get("ash_toward")
        if toward not in (None, ""):
            event["ash_toward"] = round(_number(raw, "ash_toward", -360.0, 720.0, 0.0, 1) % 360.0, 1)
        style = str(raw.get("style") or "auto")
        event["style"] = style if style in STYLES else "auto"
        magma = str(raw.get("magma") or "auto")
        event["magma"] = magma if magma in MAGMAS else "auto"
        # The placed volcano's id; a site as the panel holds it ({id, name,
        # kind}) gives its id too.
        volcano = raw.get("volcano")
        if isinstance(volcano, Mapping):
            volcano = volcano.get("id")
        volcano = str(volcano or "").strip()[:24]
        if volcano and all(ch.isalnum() or ch in "_-" for ch in volcano):
            event["volcano"] = volcano
    if kind == "impact":
        impactor = str(raw.get("impactor") or "rock")
        event["impactor"] = impactor if impactor in IMPACTORS else "rock"
    return event


def clean_subject(raw: Any) -> str:
    """Optional closer-map subject: ``""`` (World map), ``"continent:<N>"``,
    or ``"region:<id>:<level>"``."""
    text = str(raw or "").strip()
    if not text:
        return ""
    parts = text.split(":")
    if parts[0] == "continent" and len(parts) == 2 and parts[1].isdigit():
        return f"continent:{int(parts[1])}"
    if parts[0] == "region" and len(parts) in (2, 3):
        rid = parts[1].strip()
        level = (parts[2].strip() if len(parts) == 3 else "standard") or "standard"
        if rid and all(c.isalnum() or c in "_-" for c in rid) and all(c.isalnum() or c in "_-" for c in level):
            return f"region:{rid}:{level}"
    return ""


def event_key(event: Mapping[str, Any]) -> str:
    return json.dumps(dict(event), sort_keys=True, separators=(",", ":"))


def vei(volume_km3: float) -> int:
    """The Volcanic Explosivity Index of a bulk tephra volume (Newhall and
    Self 1982): each step past VEI 5 (1 km^3) is ten times the volume."""
    from .eruption import vei as eruption_vei
    return eruption_vei(volume_km3)


# ---------------------------------------------------------------------------
# The grid the event is solved on
# ---------------------------------------------------------------------------

class _Grid:
    """An equirectangular grid of ``h`` by ``w`` cells on a sphere."""

    def __init__(self, h: int, w: int, radius_km: float):
        self.h, self.w, self.radius_km = int(h), int(w), float(radius_km)
        self.lat = 90.0 - (np.arange(self.h) + 0.5) * 180.0 / self.h
        self.lon = -180.0 + (np.arange(self.w) + 0.5) * 360.0 / self.w
        self.dlat_km = math.pi * self.radius_km / self.h
        self.dlon_km = np.maximum(2.0 * math.pi * self.radius_km / self.w
                                  * np.cos(np.deg2rad(self.lat)), 1e-3)
        self.area_km2 = (self.dlat_km * self.dlon_km)[:, None] * np.ones((1, self.w))

    def cell(self, lat: float, lon: float) -> Tuple[int, int]:
        row = int(min(self.h - 1, max(0, (90.0 - lat) / 180.0 * self.h)))
        col = int(((lon + 180.0) / 360.0 * self.w) % self.w)
        return row, col

    def distance_km(self, lat: float, lon: float) -> np.ndarray:
        """Great-circle distance of every cell from a point."""
        la = np.deg2rad(self.lat)[:, None]
        lo = np.deg2rad(self.lon)[None, :]
        la0, lo0 = math.radians(lat), math.radians(lon)
        cos_c = (np.sin(la) * math.sin(la0)
                 + np.cos(la) * math.cos(la0) * np.cos(lo - lo0))
        return self.radius_km * np.arccos(np.clip(cos_c, -1.0, 1.0))

    def bearing_deg(self, lat: float, lon: float) -> np.ndarray:
        """Initial bearing from a point to every cell, degrees from north."""
        la = np.deg2rad(self.lat)[:, None]
        lo = np.deg2rad(self.lon)[None, :]
        la0, lo0 = math.radians(lat), math.radians(lon)
        y = np.sin(lo - lo0) * np.cos(la)
        x = math.cos(la0) * np.sin(la) - math.sin(la0) * np.cos(la) * np.cos(lo - lo0)
        return np.degrees(np.arctan2(y, x)) % 360.0

    def offsets_km(self, lat: float, lon: float) -> Tuple[np.ndarray, np.ndarray]:
        """East and north offsets of every cell from a point on its local
        tangent plane (good to a thousand kilometres or so)."""
        dlon = (self.lon[None, :] - lon + 180.0) % 360.0 - 180.0
        north = np.repeat(((self.lat - lat) * math.pi * self.radius_km / 180.0)[:, None],
                          self.w, axis=1)
        east = dlon * math.pi * self.radius_km / 180.0 * math.cos(math.radians(lat))
        return east * np.ones((self.h, 1)), north


def _area_mean(values: np.ndarray, h: int, w: int, how: str = "mean") -> np.ndarray:
    """``values`` on an ``h`` by ``w`` grid of the same globe, each cell the
    mean (or minimum) of the source cells it covers."""
    source = np.asarray(values, dtype=float)
    if source.shape == (h, w):
        return source.copy()
    if source.shape[0] < h or source.shape[1] < w:
        from .grid_sampling import linear_grid
        return linear_grid(source, (h, w))
    rows = np.linspace(0, source.shape[0], h + 1).round().astype(int)
    cols = np.linspace(0, source.shape[1], w + 1).round().astype(int)
    if how == "min":
        by_rows = np.minimum.reduceat(source, rows[:-1], axis=0)
        return np.minimum.reduceat(by_rows, cols[:-1], axis=1)
    by_rows = np.add.reduceat(source, rows[:-1], axis=0) / np.diff(rows)[:, None]
    return np.add.reduceat(by_rows, cols[:-1], axis=1) / np.diff(cols)[None, :]


def _neighbour_max(values: np.ndarray) -> np.ndarray:
    """The largest of each cell's eight neighbours; longitude wraps."""
    north = np.vstack([values[:1], values[:-1]])
    south = np.vstack([values[1:], values[-1:]])
    rings = [north, south, np.roll(values, 1, axis=1), np.roll(values, -1, axis=1),
             np.roll(north, 1, axis=1), np.roll(north, -1, axis=1),
             np.roll(south, 1, axis=1), np.roll(south, -1, axis=1)]
    return np.max(np.stack(rings), axis=0)


#: The eight steps between neighbouring cells.
_STEPS = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))


def _step_km(grid: _Grid) -> List[List[float]]:
    """Length of each of the eight steps from each row, km."""
    out = []
    for dr, dc in _STEPS:
        lengths = []
        for row in range(grid.h):
            other = min(grid.h - 1, max(0, row + dr))
            dx = 0.5 * (grid.dlon_km[row] + grid.dlon_km[other]) * abs(dc)
            lengths.append(math.hypot(dx, grid.dlat_km * abs(dr)))
        out.append(lengths)
    return out


def travel_times(grid: _Grid, sea: np.ndarray, speed_ms: np.ndarray,
                 sources: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Shortest wave travel time (s) and the length of that path (km) from
    the source cells to every sea cell, the wave moving at ``speed_ms`` in
    each cell (Dijkstra over the eight-neighbour grid; land is a wall)."""
    h, w = sea.shape
    open_sea = sea.ravel().tolist()
    speed = np.asarray(speed_ms, dtype=float).ravel().tolist()
    lengths = _step_km(grid)
    best = [math.inf] * (h * w)
    path = [math.inf] * (h * w)
    heap: List[Tuple[float, int]] = []
    for index in np.flatnonzero(sources & sea).tolist():
        best[index] = 0.0
        path[index] = 0.0
        heap.append((0.0, index))
    heapq.heapify(heap)
    while heap:
        time_s, index = heapq.heappop(heap)
        if time_s > best[index]:
            continue
        row, col = divmod(index, w)
        here = speed[index]
        for step, (dr, dc) in enumerate(_STEPS):
            other_row = row + dr
            if other_row < 0 or other_row >= h:
                continue
            other = other_row * w + (col + dc) % w
            if not open_sea[other]:
                continue
            km = lengths[step][row]
            arrive = time_s + km * 2000.0 / (here + speed[other])
            if arrive < best[other]:
                best[other] = arrive
                path[other] = path[index] + km
                heapq.heappush(heap, (arrive, other))
    return (np.asarray(best, dtype=float).reshape(h, w),
            np.asarray(path, dtype=float).reshape(h, w))


def spill_levels(height: np.ndarray, sea: np.ndarray) -> np.ndarray:
    """The lowest sea level at which the sea reaches each cell: the least,
    over every path from the sea, of the highest ground on the path (a
    priority flood). Sea cells are 0 or their own depth."""
    h, w = height.shape
    ground = np.asarray(height, dtype=float).ravel().tolist()
    level = [math.inf] * (h * w)
    heap: List[Tuple[float, int]] = []
    for index in np.flatnonzero(sea).tolist():
        level[index] = min(0.0, ground[index])
        heap.append((level[index], index))
    heapq.heapify(heap)
    while heap:
        here, index = heapq.heappop(heap)
        if here > level[index]:
            continue
        row, col = divmod(index, w)
        for dr, dc in _STEPS:
            other_row = row + dr
            if other_row < 0 or other_row >= h:
                continue
            other = other_row * w + (col + dc) % w
            need = max(here, ground[other])
            if need < level[other]:
                level[other] = need
                heapq.heappush(heap, (need, other))
    return np.asarray(level, dtype=float).reshape(h, w)


# ---------------------------------------------------------------------------
# Saved fields
# ---------------------------------------------------------------------------

_INPUTS = ("elevation", "land", "lake", "temp_warmest", "farming_potential", "boundary_type", "is_river",
           *(f"season_{season}_wind_{axis}" for season in SEASONS for axis in "uv"),
           "wind_u", "wind_v")


def _config(world_dir: str) -> Dict[str, Any]:
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return saved if isinstance(saved, dict) else {}


def _read_fields(world_dir: str) -> Dict[str, np.ndarray]:
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError(Text("This world has no saved fields. Rebuild it first."))
    out: Dict[str, np.ndarray] = {}
    with np.load(path, allow_pickle=False) as data:
        for name in _INPUTS:
            if name in data.files:
                out[name] = np.asarray(data[name])
    if "elevation" not in out or "land" not in out:
        raise ValueError(Text("This world saved no height or coastline to play a cataclysm on."))
    return out


def _seed(world_dir: str, event: Mapping[str, Any]) -> int:
    seed = _config(world_dir).get("seed", 0)
    digest = hashlib.sha256(f"{seed}|{event_key(event)}".encode()).digest()
    return int.from_bytes(digest[:8], "little")


class _CloserMap:
    """Saved finer elevation, sea depths, and settlements from a generated
    continent or region map."""

    def __init__(self, subject: str, frame: Any, elevation: np.ndarray, land: np.ndarray,
                 known: np.ndarray, extra_places: List[Dict[str, Any]]):
        self.subject = subject
        self.frame = frame
        self.elevation = np.asarray(elevation, dtype=float)
        self.land = np.asarray(land, dtype=bool)
        self.known = np.asarray(known, dtype=bool)
        self.extra_places = extra_places
        self.h, self.w = self.elevation.shape

    def _row_col(self, lat: float, lon: float) -> Optional[Tuple[int, int]]:
        frame = self.frame
        if hasattr(frame, "forward_km") and hasattr(frame, "x_min_km") and hasattr(frame, "y_max_km"):
            x, y = frame.forward_km(lat, lon)
            if not (math.isfinite(float(x)) and math.isfinite(float(y))):
                return None
            col = int(math.floor((float(x) - float(frame.x_min_km)) / float(frame.cell_km)))
            row = int(math.floor((float(frame.y_max_km) - float(y)) / float(frame.cell_km)))
            if 0 <= row < self.h and 0 <= col < self.w and self.known[row, col]:
                return row, col
            return None
        lat_deg = getattr(frame, "lat_deg", None)
        lon_deg = getattr(frame, "lon_deg", None)
        if lat_deg is None or lon_deg is None:
            return None
        dlat = np.asarray(lat_deg, dtype=float) - float(lat)
        dlon = ((np.asarray(lon_deg, dtype=float) - float(lon) + 180.0) % 360.0) - 180.0
        dist2 = np.where(self.known & np.isfinite(dlat) & np.isfinite(dlon), dlat * dlat + dlon * dlon, np.inf)
        flat = int(np.argmin(dist2))
        if not math.isfinite(float(dist2.ravel()[flat])) or float(dist2.ravel()[flat]) > 4.0:
            return None
        row, col = divmod(flat, self.w)
        return row, col

    def contains(self, lat: float, lon: float) -> bool:
        return self._row_col(lat, lon) is not None

    def sample_many(self, lat: np.ndarray, lon: np.ndarray) -> Optional[np.ndarray]:
        """The closer map's height at many points; NaN where it has none
        (None for a frame that cannot place points in bulk)."""
        frame = self.frame
        if not (hasattr(frame, "forward_km") and hasattr(frame, "x_min_km") and hasattr(frame, "y_max_km")):
            return None
        try:
            x, y = frame.forward_km(np.asarray(lat, dtype=float), np.asarray(lon, dtype=float))
        except (TypeError, ValueError):
            return None
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        ok = np.isfinite(x) & np.isfinite(y)
        col = np.floor((np.where(ok, x, 0.0) - float(frame.x_min_km)) / float(frame.cell_km)).astype(int)
        row = np.floor((float(frame.y_max_km) - np.where(ok, y, 0.0)) / float(frame.cell_km)).astype(int)
        ok &= (row >= 0) & (row < self.h) & (col >= 0) & (col < self.w)
        row = np.clip(row, 0, self.h - 1)
        col = np.clip(col, 0, self.w - 1)
        ok &= self.known[row, col]
        return np.where(ok, self.elevation[row, col], np.nan)

    def sample(self, lat: float, lon: float) -> Optional[Tuple[float, bool]]:
        rc = self._row_col(lat, lon)
        if rc is None:
            return None
        r, c = rc
        val = float(self.elevation[r, c])
        if not math.isfinite(val):
            return None
        return val, bool(self.land[r, c])

    def blend_into(self, world: "World") -> None:
        """Overlay finer saved elevation & sea depths onto the solve grid cells
        covered by this closer map."""
        lat_deg = getattr(self.frame, "lat_deg", None)
        lon_deg = getattr(self.frame, "lon_deg", None)
        if lat_deg is None or lon_deg is None:
            return
        lat = np.asarray(lat_deg, dtype=float)
        lon = np.asarray(lon_deg, dtype=float)
        # Subsample huge frames smoothly so blending stays fast (< 250k cells).
        step = max(1, int(math.ceil(math.sqrt(max(1, self.h * self.w) / 250_000.0))))
        lat_s = lat[::step, ::step]
        lon_s = lon[::step, ::step]
        elev_s = self.elevation[::step, ::step]
        land_s = self.land[::step, ::step]
        known_s = self.known[::step, ::step]
        valid = known_s & np.isfinite(lat_s) & np.isfinite(lon_s) & np.isfinite(elev_s)
        if not valid.any():
            return
        hc, wc = world.grid.h, world.grid.w
        rows = np.clip(((90.0 - lat_s[valid]) / 180.0 * hc).astype(int), 0, hc - 1)
        cols = np.floor(((lon_s[valid] + 180.0) / 360.0 * wc)).astype(int) % wc
        idx = rows * wc + cols
        n = hc * wc
        counts = np.bincount(idx, minlength=n)
        hit = counts > 0
        if not hit.any():
            return
        elev_vals = elev_s[valid]
        land_vals = land_s[valid].astype(float)
        sum_e = np.bincount(idx, weights=elev_vals, minlength=n)
        sum_l = np.bincount(idx, weights=land_vals, minlength=n)
        min_e = np.full(n, np.inf, dtype=float)
        np.minimum.at(min_e, idx, elev_vals)

        hit_2d = hit.reshape(hc, wc)
        mean_e = (sum_e / np.maximum(counts, 1)).reshape(hc, wc)
        mean_l = (sum_l / np.maximum(counts, 1)).reshape(hc, wc)
        min_2d = min_e.reshape(hc, wc)

        world.elevation = np.where(hit_2d, mean_e, world.elevation)
        world.lowest = np.where(hit_2d, np.minimum(min_2d, mean_e), world.lowest)
        world.land_share = np.where(hit_2d, mean_l, world.land_share)
        world.sea = world.land_share < 0.5
        world.depth = np.where(world.sea, np.maximum(-world.elevation, MIN_DEPTH_M), 0.0)


def _extract_saved_places(raw: Any) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not isinstance(raw, Mapping):
        return rows
    items = raw.get("places") or raw.get("settlements") or []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name") or item.get("label") or "").strip()
        lat = item.get("lat")
        lon = item.get("lon")
        if not name or lat is None or lon is None:
            continue
        try:
            lat_f, lon_f = float(lat), float(lon)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
            continue
        rows.append({
            "label": name,
            "lat": lat_f,
            "lon": ((lon_f + 180.0) % 360.0) - 180.0,
            "kind": str(item.get("kind") or item.get("tier") or item.get("class") or "village"),
        })
    return rows


def _closer_map_for(world_dir: str, subject: str) -> Optional[_CloserMap]:
    """Load saved finer ground/sea depths and local settlements for a generated
    continent or region map, or None when not generated."""
    subject = clean_subject(subject)
    if not subject:
        return None
    parts = subject.split(":")
    try:
        if parts[0] == "continent":
            number = int(parts[1])
            from . import continent_generation as gen
            from . import continent_peoples as cp
            from . import continent_views as cv
            from . import continents as cn
            record = cn.continent_record(world_dir, number)
            if record.get("status") != "generated":
                return None
            analysis = cn.analyse(world_dir)
            frame = cn._find(analysis, number)["frames"][gen.LEVEL].frame
            arrs = cv.arrays(world_dir, number, ["elevation", "land"])
            elev = np.asarray(arrs["elevation"], dtype=float)
            land = np.asarray(arrs.get("land", elev > 0.0), dtype=bool)
            known = np.isfinite(elev)
            extra: List[Dict[str, Any]] = []
            try:
                saved_places = read_json(cp.record_path(world_dir, number), {})
                extra = _extract_saved_places(saved_places)
            except Exception:  # noqa: BLE001
                extra = []
            return _CloserMap(subject, frame, elev, land, known, extra)
        if parts[0] == "region":
            rid, level = parts[1], parts[2]
            from . import region_generation as rgen
            from . import region_maps as rm
            from . import region_peoples as rp
            from . import region_sculpt as rsc
            spec = rm.read_spec(world_dir, rid)
            plan = rm.plan_level(world_dir, spec, level)
            if rgen.level_status(world_dir, spec, level, plan).get("status") != "generated":
                return None
            steps = plan["steps"]
            sf = steps[rsc.paint_step(steps)]
            frame = sf.frame
            elev, known = rsc.stored_ground(world_dir, rid, level, sf, (0, frame.h, 0, frame.w))
            land = elev > 0.0
            extra: List[Dict[str, Any]] = []
            try:
                peoples_rec = rp.read(world_dir, rid, level, build_missing=False)
                extra = _extract_saved_places(peoples_rec)
            except Exception:  # noqa: BLE001
                pass
            return _CloserMap(subject, frame, elev, land, known, extra)
    except Exception:  # noqa: BLE001
        return None
    return None


class World:
    """The saved fields an event reads, on the solve grid."""

    def __init__(self, world_dir: str, subject: str = ""):
        from .craters import world_gravity_ms2
        from .grid_for import is_flat
        if is_flat(world_dir):
            raise ValueError(Text("The Cataclysm Lab plays on round worlds; a flat world has no globe for waves and winds to cross."))
        config = _config(world_dir)
        self.world_dir = world_dir
        self.subject = clean_subject(subject)
        self.fields = _read_fields(world_dir)
        self.elevation_full = np.asarray(self.fields["elevation"], dtype=float)
        self.land_full = np.asarray(self.fields["land"], dtype=bool)
        self.full_shape = self.elevation_full.shape
        try:
            radius = float(config.get("radius_km") or 6371.0)
        except (TypeError, ValueError):
            radius = 6371.0
        self.radius_km = radius if math.isfinite(radius) and radius > 0 else 6371.0
        self.gravity = world_gravity_ms2(world_dir)
        try:
            pressure = float(config.get("surface_pressure_bar", 1.0))
        except (TypeError, ValueError):
            pressure = 1.0
        self.pressure_bar = pressure if math.isfinite(pressure) and pressure >= 0 else 1.0
        h, w = self.full_shape
        wc = min(w, SOLVE_WIDTH)
        hc = max(2, int(round(h * wc / w)))
        self.grid = _Grid(hc, wc, self.radius_km)
        self.elevation = _area_mean(self.elevation_full, hc, wc)
        self.lowest = _area_mean(self.elevation_full, hc, wc, "min")
        self.land_share = _area_mean(self.land_full.astype(float), hc, wc)
        self.sea = self.land_share < 0.5
        self.depth = np.where(self.sea, np.maximum(-self.elevation, MIN_DEPTH_M), 0.0)
        # Each of the world's own cells' solve cell, and the world's own
        # cells' areas, for what is drawn and measured at full detail.
        self.fine_rows = np.minimum((np.arange(h) * hc) // h, hc - 1)
        self.fine_cols = np.minimum((np.arange(w) * wc) // w, wc - 1)
        self.full_area_km2 = _Grid(h, w, self.radius_km).area_km2
        self._farm = None
        self.closer = _closer_map_for(world_dir, self.subject) if self.subject else None
        if self.closer is not None:
            self.closer.blend_into(self)

    def to_full(self, values: np.ndarray) -> np.ndarray:
        """A solve-grid field on the world's own grid, each cell its solve cell's."""
        return np.asarray(values)[self.fine_rows][:, self.fine_cols]

    def depth_at(self, lat: float, lon: float) -> float:
        """Sea depth under a point on the finer map (if open) or world grid, metres (0 on land)."""
        if self.closer is not None:
            sampled = self.closer.sample(lat, lon)
            if sampled is not None:
                elev_val, is_land = sampled
                return 0.0 if is_land else max(0.0, -elev_val)
        h, w = self.full_shape
        row = int(min(h - 1, max(0, (90.0 - lat) / 180.0 * h)))
        col = int(((lon + 180.0) / 360.0 * w) % w)
        if self.land_full[row, col]:
            return 0.0
        return max(0.0, -float(self.elevation_full[row, col]))

    def height_at(self, lat: float, lon: float) -> float:
        if self.closer is not None:
            sampled = self.closer.sample(lat, lon)
            if sampled is not None:
                return sampled[0]
        h, w = self.full_shape
        row = int(min(h - 1, max(0, (90.0 - lat) / 180.0 * h)))
        col = int(((lon + 180.0) / 360.0 * w) % w)
        return float(self.elevation_full[row, col])

    def farmland(self) -> np.ndarray:
        """How much each solve cell feeds: its farming potential (or, on a
        world that saved none, its land warm enough for grain) times its area."""
        if self._farm is None:
            g = self.grid
            if "farming_potential" in self.fields:
                potential = _area_mean(np.nan_to_num(np.asarray(
                    self.fields["farming_potential"], dtype=float)), g.h, g.w)
            else:
                potential = self.land_share * (self.warmest() >= GRAIN_SEASON_C)
            self._farm = np.clip(potential, 0.0, None) * np.where(self.sea, 0.0, 1.0) * g.area_km2
        return self._farm

    def warmest(self) -> np.ndarray:
        g = self.grid
        if "temp_warmest" not in self.fields:
            return np.full((g.h, g.w), 20.0)
        return _area_mean(np.asarray(self.fields["temp_warmest"], dtype=float), g.h, g.w)

    def wind(self, season: str) -> Tuple[np.ndarray, np.ndarray]:
        """The season's saved wind on the solve grid, m/s east and north;
        the annual wind where a world saved no seasons."""
        g = self.grid
        u = self.fields.get(f"season_{season}_wind_u", self.fields.get("wind_u"))
        v = self.fields.get(f"season_{season}_wind_v", self.fields.get("wind_v"))
        if u is None or v is None:
            return np.zeros((g.h, g.w)), np.zeros((g.h, g.w))
        return (_area_mean(np.nan_to_num(np.asarray(u, dtype=float)), g.h, g.w),
                _area_mean(np.nan_to_num(np.asarray(v, dtype=float)), g.h, g.w))


@lru_cache(maxsize=4)
def _world_cached(world_dir: str, stamp: tuple, subject: str) -> World:
    del stamp
    return World(world_dir, subject=subject)


def world_for(world_dir: str, subject: str = "") -> World:
    real = os.path.realpath(world_dir)
    return _world_cached(real, saved_world_stamp(real), clean_subject(subject))


# ---------------------------------------------------------------------------
# Tsunami
# ---------------------------------------------------------------------------

def _tsunami(world: World, sources: np.ndarray, spread, label: str) -> Optional[Dict[str, Any]]:
    """Arrival time, offshore height and coastal run-up of a wave from the
    ``sources`` cells, its deep-water height at path length r km ``spread(r)``."""
    g = world.grid
    sea = world.sea
    sources = sources & sea
    if not sources.any():
        return None
    speed = np.sqrt(world.gravity * world.depth)
    arrival_s, path_km = travel_times(g, sea, speed, sources)
    reached = np.isfinite(arrival_s)
    source_depth = max(50.0, float(np.mean(world.depth[sources])))
    deep = np.where(reached, spread(np.where(reached, path_km, 0.0)), 0.0)
    # Green's law: the height grows as the depth falls, A h^(1/4) held.
    offshore = deep * (source_depth / np.maximum(world.depth, MIN_DEPTH_M)) ** 0.25
    offshore = np.where(reached, np.minimum(offshore, BREAKING * world.depth), 0.0)
    # A coast cell takes the strongest wave in the sea beside it, carried
    # into ten metres of water for its run-up, and the earliest arrival.
    coast = ~sea & (_neighbour_max(np.where(sea, 1.0, 0.0)) > 0)
    shore_wave = deep * (source_depth / SHORE_DEPTH_M) ** 0.25
    runup = np.where(coast, _neighbour_max(np.where(reached, shore_wave, 0.0)), 0.0)
    runup = np.minimum(runup, MAX_RUNUP_M)
    coast_arrival = np.where(coast, -_neighbour_max(np.where(reached, -arrival_s, -np.inf)), np.inf)
    coast_arrival = np.where(np.isfinite(coast_arrival), coast_arrival, np.inf)
    # The water runs inland while the ground stays under what is left of
    # the run-up, losing a metre for every kilometre it climbs.
    flood = np.where(coast & (world.lowest < runup), runup, 0.0)
    step_km = float(g.dlat_km)
    for _ in range(40):
        reach = _neighbour_max(flood) - INUNDATION_LOSS_M_PER_KM * step_km
        grown = np.where(~sea & (world.lowest < reach) & (reach > flood), reach, flood)
        if np.array_equal(grown, flood):
            break
        flood = grown
    # Drawn and measured on the world's own cells: the land lower than the
    # water that reached its solve cell.
    water = world.to_full(flood)
    inundated = world.land_full & (water > 0) & (world.elevation_full < water)
    # The frames run until the wave has crossed most of the sea and struck
    # the coasts it raises half a metre or more.
    hours = np.concatenate([coast_arrival[coast & (runup > 0.5)] / 3600.0,
                            [np.percentile(arrival_s[reached], 90) / 3600.0]])
    return {
        "arrival_h": np.where(reached, arrival_s / 3600.0, np.inf),
        "offshore_m": offshore,
        "runup_m": runup,
        "coast_arrival_h": coast_arrival / 3600.0,
        "inundated": inundated,
        "source": sources,
        "label": label,
        "end_h": float(np.clip(max(np.percentile(hours, 98), hours[-1]) * 1.05, 1.0, 48.0)),
    }


def _tsunami_summary(world: World, wave: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if wave is None:
        return None
    g = world.grid
    runup = wave["runup_m"]
    coast = runup > 0
    # A coast cell stands for about its own width of shoreline.
    shoreline = np.sqrt(g.area_km2)
    over = lambda metres: float(shoreline[runup >= metres].sum())
    arrival = wave["coast_arrival_h"][coast & (runup >= 1.0)]
    return {
        "max_runup_m": round(float(runup.max()), 1) if coast.any() else 0.0,
        "coast_km_over_1m": round(over(1.0)),
        "coast_km_over_10m": round(over(10.0)),
        "first_landfall_h": round(float(arrival.min()), 2) if arrival.size else None,
        "last_landfall_h": round(float(np.percentile(arrival, 98)), 1) if arrival.size else None,
        "flooded_km2": round(float(world.full_area_km2[wave["inundated"]].sum())),
    }


# ---------------------------------------------------------------------------
# The four events
# ---------------------------------------------------------------------------

def _impact(world: World, event: Mapping[str, Any]) -> Dict[str, Any]:
    """An asteroid's crater, ejecta, quake and (at sea) tsunami.

    Collins, Melosh and Marcus (2005), Earth Impact Effects Program,
    Meteoritics & Planetary Science 40: 817-840 -- transient crater from
    pi-group scaling (their eq. 21, after Schmidt and Housen 1987),
    D_tc = 1.161 (rho_i/rho_t)^(1/3) L^0.78 v^0.44 g^-0.22 sin^(1/3)(theta);
    the final rim diameter 1.25 D_tc for a simple crater and
    1.17 D_tc^1.13 / D_c^0.13 past the simple-to-complex diameter D_c
    (3.2 km on Earth, scaled as 1/g; eq. 27); the ejecta blanket
    t_e = D_tc^4 / (112 r^3) (eq. 28, after McGetchin et al. 1973); the
    quake magnitude 0.67 log10 E - 5.87 (eq. 40); the water layer slowing
    the impactor as exp(-3 rho_w d / (2 rho_i L sin theta)) (eq. 33) and the
    rim wave D_tcw / 14.1 high at 3/4 D_tcw, falling as 1/r (eqs. 51-54).
    """
    g = world.grid
    lat, lon = event["lat"], event["lon"]
    density = IMPACTORS[event["impactor"]]
    size = event["diameter_m"]
    speed = event["velocity_kms"] * 1000.0
    angle = math.radians(event["angle_deg"])
    gravity = world.gravity
    mass = density * math.pi * size ** 3 / 6.0
    energy = 0.5 * mass * speed ** 2
    depth = world.depth_at(lat, lon)
    # Small stony bodies can fragment high above the ground, as observed at
    # Chelyabinsk (Popova et al., Science 342, 2013, doi:10.1126/science.1242642).
    # This is a categorical atlas approximation: a larger atmospheric column
    # encounters a greater share of the body's mass on a shallow trajectory.
    column = world.pressure_bar * 9.81 / gravity / math.sin(angle)
    breakup_size = 30.0 * math.sqrt(column) * (3000.0 / density) * (speed / 20000.0)
    if size <= min(100.0, breakup_size):
        return {"facts": {"airburst": True, "at_sea": depth > 0, "crater_km": 0.0,
                          "water_depth_m": depth, "sound_front_km": 4 * 60 * 0.33}, "wave": None, "terrain": None,
                "distance_km": g.distance_km(lat, lon), "unit": "minutes", "end": 4.0}
    scale = size ** 0.78 * gravity ** -0.22 * math.sin(angle) ** (1.0 / 3.0)
    ground_speed = speed
    wave = None
    rim_wave = None
    if depth > 0:
        water_tc = 1.365 * (density / SEA_WATER) ** (1.0 / 3.0) * scale * speed ** 0.44
        ground_speed = speed * math.exp(-3.0 * SEA_WATER * depth / (2.0 * density * size * math.sin(angle)))
        rim_wave = {"height_m": min(water_tc / 14.1, depth), "radius_km": 0.75 * water_tc / 1000.0,
                    "cavity_km": water_tc / 1000.0}
    transient = 1.161 * (density / TARGET_ROCK) ** (1.0 / 3.0) * scale * ground_speed ** 0.44
    simple_complex = 3200.0 * 9.81 / gravity
    if 1.25 * transient < simple_complex:
        final = 1.25 * transient
    else:
        final = 1.17 * transient ** 1.13 / simple_complex ** 0.13
    # A seafloor crater forms only where the water is shallower than the
    # cavity the impactor opens in it.
    seafloor = depth <= 0 or (rim_wave is not None and depth < rim_wave["cavity_km"] * 1000.0 / (2 * math.sqrt(2)))
    if not seafloor:
        final = 0.0
        transient = 0.0
    distance = g.distance_km(lat, lon)
    ejecta = np.zeros((g.h, g.w))
    if final > 0:
        r_m = np.maximum(distance * 1000.0, final / 2.0)
        ejecta = transient ** 4 / (112.0 * r_m ** 3)
        ejecta[distance * 1000.0 < final / 2.0] = 0.0
    reach_km = (transient ** 4 / 0.112) ** (1.0 / 3.0) / 1000.0 if final > 0 else 0.0
    if rim_wave is not None:
        start_km = max(rim_wave["radius_km"], g.dlat_km * 0.5)
        height = rim_wave["height_m"]
        sources = distance <= start_km
        wave = _tsunami(world, sources, lambda r: height * start_km / (start_km + r), "impact")
    magnitude = 0.67 * math.log10(energy) - 5.87
    facts = {
        "energy_mt": energy / 4.184e15,
        "crater_km": final / 1000.0,
        "transient_km": transient / 1000.0,
        "ejecta_reach_km": reach_km,
        "magnitude": magnitude,
        "water_depth_m": depth,
        "at_sea": depth > 0,
        "seafloor_crater": bool(final > 0 and depth > 0),
        "rim_wave_m": rim_wave["height_m"] if rim_wave else 0.0,
    }
    terrain = None
    if final > 0:
        from .craters import REACH
        terrain = {"mode": "stroke", "tool": "crater", "crater_kind": "impact",
                   "radius_km": round(min(1500.0, max(5.0, final / 2000.0 * REACH)), 1),
                   "keep_lake": True, "lat": lat, "lon": lon}
    # On land the frames are the ejecta landing, a ballistic flight that
    # reaches r in about sqrt(2 r / g); at sea they are the wave.
    if wave is not None:
        unit, end = "hours", wave["end_h"]
    else:
        unit, end = "minutes", max(1.0, math.sqrt(2.0 * max(reach_km, 1.0) * 1000.0 / gravity) / 60.0)
    # Senel et al., Nat. Geosci. 16 (2023), doi:10.1038/s41561-023-01290-4:
    # fine silicate dust can cool a Chicxulub-scale world by around 15 C.
    # Between that end member and a local impact there is no universal
    # energy-to-climate law. This bounded interpolation is an atlas scenario.
    cooling = min(15.0, 15.0 * math.sqrt(energy / 3.0e23))
    winter = _winter_curve(world, lat, cooling, 1.0 + cooling / 6.0, None) if cooling >= 0.1 else None
    return {"facts": facts, "wave": wave, "winter": winter, "ejecta_m": ejecta, "distance_km": distance,
            "crater_km": final / 1000.0, "terrain": terrain, "unit": unit, "end": end}


def _megathrust(world: World, event: Mapping[str, Any]) -> Dict[str, Any]:
    """A great subduction quake and its tsunami.

    The rupture's length and width follow Blaser et al. (2010, BSSA 100:
    2914-2926) for subduction-interface reverse faulting, log10 L = -2.81
    + 0.62 Mw and log10 W = -1.79 + 0.45 Mw (km); its mean slip is the
    seismic moment M0 = 10^(1.5 Mw + 9.1) N m (Hanks and Kanamori 1979)
    over rigidity times area; the sea floor rises by half the slip. The
    rupture runs along the coast (across the slope of the ground there) and
    its wave spreads cylindrically from the line, then as from a point past
    its length, strongest broadside to it.
    """
    g = world.grid
    lat, lon = event["lat"], event["lon"]
    magnitude = event["magnitude"]
    length = 10 ** (-2.81 + 0.62 * magnitude)
    width = 10 ** (-1.79 + 0.45 * magnitude)
    moment = 10 ** (1.5 * magnitude + 9.1)
    slip = moment / (RIGIDITY * length * width * 1.0e6)
    uplift = UPLIFT_SHARE * slip
    # The coast's direction: across the slope of the ground, smoothed over
    # a few hundred kilometres.
    from .hazard_maps import _Geo, _box
    smooth = _box(world.elevation, 300.0, _Geo(g.h, g.w, g.radius_km), passes=1)
    row, col = g.cell(lat, lon)
    north_slope = (smooth[max(0, row - 1), col] - smooth[min(g.h - 1, row + 1), col]) / (2 * g.dlat_km)
    east_slope = (smooth[row, (col + 1) % g.w] - smooth[row, (col - 1) % g.w]) / (2 * g.dlon_km[row])
    if math.hypot(east_slope, north_slope) < 1e-6:
        strike = 0.0
    else:
        # The uphill bearing turned a quarter: the strike runs along the
        # contours.
        strike = (math.degrees(math.atan2(east_slope, north_slope)) + 90.0) % 180.0
    east, north = g.offsets_km(lat, lon)
    along_e, along_n = math.sin(math.radians(strike)), math.cos(math.radians(strike))
    along = east * along_e + north * along_n
    across = -east * along_n + north * along_e
    sources = (np.abs(along) <= length / 2.0) & (np.abs(across) <= max(width / 2.0, g.dlat_km))
    bearing = g.bearing_deg(lat, lon)
    broadside = 0.6 + 0.4 * np.abs(np.sin(np.radians(bearing - strike)))
    half_width = width / 2.0
    wave = _tsunami(world, sources & world.sea,
                    lambda r: uplift * np.sqrt(half_width / (half_width + r))
                    * np.sqrt(length / (length + r)) * broadside, "megathrust")
    seam_km = None
    if "boundary_type" in world.fields:
        kind = np.asarray(world.fields["boundary_type"])
        h, w = kind.shape
        rows, cols = np.nonzero((kind == 2) | (kind == 3))
        if rows.size:
            seam_lat = np.radians(90.0 - (rows + 0.5) * 180.0 / h)
            seam_lon = np.radians(-180.0 + (cols + 0.5) * 360.0 / w)
            la0, lo0 = math.radians(lat), math.radians(lon)
            cos_c = (np.sin(seam_lat) * math.sin(la0)
                     + np.cos(seam_lat) * math.cos(la0) * np.cos(seam_lon - lo0))
            seam_km = float(world.radius_km * np.arccos(np.clip(cos_c, -1, 1)).min())
    facts = {"magnitude": magnitude, "length_km": length, "width_km": width,
             "slip_m": slip, "uplift_m": uplift, "strike_deg": strike,
             "seam_km": seam_km, "on_seam": seam_km is not None and seam_km <= 400.0}
    # Two opposing, tapered lobes approximate the vertical displacement
    # across the rupture. Their scale comes from the slip and rupture above;
    # their shape is illustrative, not an elastic dislocation solution.
    from .brief_placement import destination
    edits = []
    for side, delta in ((-1, uplift), (1, -uplift / 2)):
        centre = destination((lat, lon), strike + side * 90, width / 2, world.radius_km)
        edits.append({"mode": "delta", "delta_m": round(delta, 3), "radius_km": round(width / 2, 2),
                      "aspect": round(min(8.0, length / width), 2), "bearing_deg": round(strike, 2),
                      "lat": round(centre[0], 4), "lon": round(centre[1], 4)})
    return {"facts": facts, "wave": wave, "unit": "hours", "world_edits": edits,
            "end": wave["end_h"] if wave else 6.0, "terrain": None,
            "rupture": sources}


def _winter(world: World, lat: float, volume: float, ash_m: Optional[np.ndarray]) -> Dict[str, Any]:
    """The volcanic winter after an eruption of ``volume`` km^3 and the
    harvests it costs.

    The global-mean cooling peaks at 0.5 C x (V / 10 km^3)^0.3: about half
    a degree for Pinatubo (1991, ~10 km^3), about a degree for Tambora (1815)
    and between two and three for a Toba-sized supereruption, the sublinear
    growth of sulphate aerosol that coagulates into larger, shorter-lived
    particles (Pinto et al. 1989; Timmreck et al. 2010). It rises and fades
    as (t/tau) e^(1 - t/tau) with tau a year (longer for a larger eruption).
    Land cools half again as much as sea, high latitudes more than the
    tropics, and the eruption's own hemisphere more unless it is tropical.
    A grain harvest loses a tenth for each degree its summer cools, all of
    it where the summer falls below 10 C; ash ruins it for that year (fully
    under 10 cm, half under 1 cm) and harms the next.
    """
    peak = 0.5 * (volume / 10.0) ** 0.3
    tau = (volume / 10.0) ** 0.1
    return _winter_curve(world, lat, peak, tau, ash_m)


def _winter_curve(world: World, lat: float, peak: float, tau: float,
                  ash_m: Optional[np.ndarray]) -> Dict[str, Any]:
    g = world.grid
    years = np.arange(WINTER_YEARS)
    curve = (years + 0.5) / tau * np.exp(1.0 - (years + 0.5) / tau)
    phi = np.radians(g.lat)[:, None]
    hemisphere = np.ones((g.h, 1))
    if abs(lat) >= 20.0:
        hemisphere = np.where(np.sign(g.lat)[:, None] == math.copysign(1.0, lat), 1.3, 0.7)
    pattern = (1.0 + 0.5 * world.land_share) * (0.7 + 0.6 * np.abs(np.sin(phi))) * hemisphere
    weights = np.cos(phi) * np.ones((1, g.w))
    pattern = pattern / float((pattern * weights).sum() / weights.sum())
    farm = world.farmland()
    warmest = world.warmest()
    grows = warmest >= GRAIN_SEASON_C
    ash_loss = np.zeros((g.h, g.w))
    if ash_m is not None:
        ash_loss = np.clip(np.log10(np.maximum(ash_m, 1e-9) / 0.001) / 2.0, 0.0, 1.0)
    rows = []
    worst = None
    for year, share in zip(years.tolist(), curve.tolist()):
        cooling = peak * share * pattern
        summer = 1.3 * cooling
        loss = np.clip(0.1 * summer, 0.0, 1.0)
        loss = np.where(grows & (warmest - summer < GRAIN_SEASON_C), 1.0, loss)
        loss = np.maximum(loss, ash_loss * (1.0 if year == 0 else 0.5 if year == 1 else 0.0))
        lost = float((farm * loss).sum() / max(float(farm.sum()), 1e-9))
        rows.append({"year": year, "cooling_c": round(peak * share, 2), "harvest_lost": round(lost, 3)})
        if worst is None or lost > worst[0]:
            worst = (lost, loss, year)
    return {"peak_c": peak, "rows": rows, "pattern": pattern * peak * float(curve.max()),
            "harvest_loss": worst[1] * (farm > 0), "worst_year": worst[2]}


def _eruption(world: World, event: Mapping[str, Any], seed: int) -> Dict[str, Any]:
    """An eruption of any size (world/eruption.py): its ash over the fine
    square about the vent and over the world, the ground it buried, and
    for a great explosive one its caldera, its winter and, from a caldera
    that collapses beside the sea, its tsunami.

    The caldera's rim diameter is 1.8 km x V^0.45, fitted to Crater Lake
    (50 km^3, ~10 km), Long Valley and Yellowstone (2,500 km^3, ~60 km); a
    caldera forms only from 10 km^3 of explosive eruption up.
    """
    from . import eruption as model
    g = world.grid
    lat, lon = event["lat"], event["lon"]
    volume = event["volume_km3"]
    site = model.find_site(world.world_dir, event.get("volcano", ""))
    played = model.run(world, event, seed, site)
    style = played["style"]
    numbers = played["plan"]
    ash_m = played["solve_final_m"]
    big = style == "explosive" and volume >= 1.0 or style == "effusive" and volume >= 5.0
    winter = _winter(world, lat, volume, ash_m) if big else None
    vent_height = world.height_at(lat, lon)
    caldera_km = 1.8 * volume ** 0.45
    collapses = bool(event.get("collapse", True)) and style == "explosive" and volume >= 10.0
    terrain = None
    wave = None
    distance = g.distance_km(lat, lon)
    if collapses:
        from .craters import REACH
        if vent_height > 0:
            terrain = {"mode": "stroke", "tool": "crater", "crater_kind": "caldera",
                       "radius_km": round(min(1500.0, max(5.0, caldera_km / 2.0 * REACH)), 1),
                       "depth_share": 0.3, "keep_lake": True, "lat": lat, "lon": lon}
        # A caldera at or beside the sea drops its roof into the water.
        coast_km = float(distance[world.sea].min()) if world.sea.any() else math.inf
        if coast_km <= caldera_km / 2.0 + g.dlat_km:
            height = 10.0 * (volume / 10.0) ** (1.0 / 3.0)
            start = max(caldera_km / 2.0, g.dlat_km * 0.5)
            sources = (distance <= start + g.dlat_km) & world.sea
            wave = _tsunami(world, sources,
                            lambda r: height * np.sqrt(start / (start + r))
                            * np.sqrt(10 * start / (10 * start + r)), "caldera")
    local = played["local"]
    local_ash = played["local_final_m"]
    over = lambda metres: round(float(g.area_km2[ash_m >= metres].sum()))
    over_local = lambda metres: round(float((local_ash >= metres).sum() * local.area_km2))
    # A small eruption's ash is measured on the fine square, a great one's
    # over the whole world.
    measure = over if played["days"] else over_local
    facts = {"volume_km3": volume, "vei": vei(volume), "magma": played["magma"], "style": style,
             "plume_km": numbers["plume_km"], "duration_h": numbers["duration_h"],
             "umbrella_km": numbers["umbrella_km"],
             "caldera_km": caldera_km if collapses else 0.0,
             "lava_km": played.get("lava_km", 0.0), "lava_km2": played.get("lava_km2", 0.0),
             "pdc_km": played.get("pdc_km", 0.0), "pdc_km2": played.get("pdc_km2", 0.0),
             "lahar_km": played.get("lahar_km", 0.0),
             "ash_km2_1mm": measure(0.001), "ash_km2_1cm": measure(0.01), "ash_km2_10cm": measure(0.1),
             "ash_max_m": float(max(ash_m.max(), local_ash.max())), "on_land": vent_height > 0,
             "vent_height_m": vent_height}
    if site is not None:
        facts["volcano"] = str(site.get("name") or site.get("label") or "")
        facts["volcano_kind"] = str(site.get("kind") or "")
    if played["days"]:
        unit, end = "days", played["end_h"] / 24.0
    else:
        unit, end = "hours", played["end_h"]
    return {"facts": facts, "wave": wave, "unit": unit, "end": end,
            "world_edits": model.flow_edits(world, played),
            "terrain": terrain, "ash": {"deposit": played["solve_deposit"], "airborne": played["solve_air"],
                                        "final_m": ash_m},
            "winter": winter, "played": played}


def _flood(world: World, event: Mapping[str, Any]) -> Dict[str, Any]:
    """The sea risen ``rise_m``: the land below the new level that the sea
    reaches through ground lower than it, on the world's own grid.

    The way in is found on the solve grid through each cell's lowest ground
    (a priority flood), then every fine cell lower than the water whose
    solve cell the sea reaches is under it.
    """
    g = world.grid
    rise = event["rise_m"]
    spill = spill_levels(world.lowest, world.sea)
    # The level at which each land cell goes under; inf where it never does.
    drowns = np.where(world.land_full, np.maximum(world.to_full(spill), world.elevation_full), np.inf)
    area = world.full_area_km2
    land_km2 = float(area[world.land_full].sum())
    lost = float(area[world.land_full & (drowns < rise)].sum())
    facts = {"rise_m": rise, "land_lost_km2": lost,
             "land_lost_share": lost / land_km2 if land_km2 else 0.0}
    from .sea_level_scenario import stage_rise
    # A closer map is a window. Permanent sea level must be chosen with
    # the whole-world coast and basins visible, not just one local window.
    edits = [] if world.closer else stage_rise(world.elevation_full, world.land_full, rise, drowns < rise)
    return {"facts": facts, "wave": None, "unit": "metres", "end": rise,
            "terrain": None, "world_edits": edits, "drowns": drowns}


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def _places(world_dir: str, closer: Optional[_CloserMap] = None) -> List[Dict[str, Any]]:
    from .atlas_scenarios import places
    try:
        base = list(places(world_dir))
    except (OSError, ValueError, TypeError, KeyError):
        base = []
    if closer is None or not closer.extra_places:
        return base
    seen = {(str(p.get("label") or "").casefold(), round(float(p["lat"]), 2), round(float(p["lon"]), 2))
            for p in base if "lat" in p and "lon" in p}
    merged = list(base)
    for row in closer.extra_places:
        key = (row["label"].casefold(), round(row["lat"], 2), round(row["lon"], 2))
        if key not in seen:
            seen.add(key)
            merged.append(row)
    return merged


def _place_rows(world: World, result: Mapping[str, Any], places: Sequence[Mapping[str, Any]]
                ) -> List[Dict[str, Any]]:
    """The settlements in harm's way, worst first."""
    g = world.grid
    rows = []
    wave = result.get("wave")
    ash = (result.get("ash") or {}).get("final_m")
    drowns = result.get("drowns")
    for place in places:
        if world.closer is not None and not world.closer.contains(place["lat"], place["lon"]):
            continue
        row, col = g.cell(place["lat"], place["lon"])
        entry: Dict[str, Any] = {"name": place["label"], "lat": round(place["lat"], 3),
                                 "lon": round(place["lon"], 3)}
        if place.get("kind"):
            entry["kind"] = str(place["kind"])
        score = 0.0
        if wave is not None:
            near = [(row + dr, (col + dc) % g.w) for dr in (-1, 0, 1) for dc in (-1, 0, 1)
                    if 0 <= row + dr < g.h]
            runup = max(float(wave["runup_m"][r, c]) for r, c in near)
            if runup >= 0.5:
                arrival = min(float(wave["coast_arrival_h"][r, c]) for r, c in near)
                entry["runup_m"] = round(runup, 1)
                entry["arrival_h"] = round(arrival, 2) if math.isfinite(arrival) else None
                entry["flooded"] = world.height_at(place["lat"], place["lon"]) < runup
                score = max(score, runup)
        if ash is not None and ash[row, col] >= 0.001:
            entry["ash_m"] = round(float(ash[row, col]), 3)
            score = max(score, float(ash[row, col]) * 100.0)
        if drowns is not None:
            h, w = world.full_shape
            fine_row = int(min(h - 1, max(0, (90.0 - place["lat"]) / 180.0 * h)))
            fine_col = int(((place["lon"] + 180.0) / 360.0 * w) % w)
            level = float(drowns[fine_row, fine_col])
            if world.closer is not None:
                sampled = world.closer.sample(place["lat"], place["lon"])
                if sampled is not None and sampled[1]:
                    level = max(level, sampled[0]) if math.isfinite(level) else sampled[0]
            if level < result["end"]:
                entry["drowned_at_m"] = round(max(level, 0.0), 1)
                score = max(score, 1000.0 - level)
        if score > 0:
            entry["score"] = score
            rows.append(entry)
    rows.sort(key=lambda row: -row.pop("score"))
    return rows[:12]


@lru_cache(maxsize=4)
def _simulate_cached(world_dir: str, stamp: tuple, key: str, subject: str) -> Dict[str, Any]:
    del stamp
    event = json.loads(key)
    world = world_for(world_dir, subject=subject)
    if event["kind"] == "flood":
        result = _flood(world, event)
    elif event["kind"] == "impact":
        result = _impact(world, event)
    elif event["kind"] == "megathrust":
        result = _megathrust(world, event)
    else:
        result = _eruption(world, event, _seed(world_dir, event))
    result["event"] = event
    end = float(result["end"])
    result["times"] = [end * index / (FRAMES - 1) for index in range(FRAMES)]
    places = _places(world_dir, closer=world.closer)
    if event["kind"] == "eruption":
        from .eruption import fates
        hours = [value * (24.0 if result["unit"] == "days" else 1.0) for value in result["times"]]
        rows = fates(world, result["played"], places, hours)
        if result.get("wave") is not None:
            waves = {row["name"]: row for row in _place_rows(world, {**result, "ash": None}, places)}
            for row in rows:
                for key in ("runup_m", "arrival_h", "flooded"):
                    if key in waves.get(row["name"], {}):
                        row[key] = waves[row["name"]][key]
        result["places"] = rows
    else:
        result["places"] = _place_rows(world, result, places)
    return result


def simulate(world_dir: str, event: Mapping[str, Any], subject: str = "") -> Dict[str, Any]:
    """The event played over the saved world (or a closer continent/region map):
    its fields, frame times and the places it reaches."""
    cleaned = clean_event(event)
    real = os.path.realpath(world_dir)
    return _simulate_cached(real, saved_world_stamp(real), event_key(cleaned), clean_subject(subject))


def _rounded(facts: Mapping[str, Any]) -> Dict[str, Any]:
    out = {}
    for key, value in facts.items():
        if isinstance(value, float):
            out[key] = round(value, 3 if abs(value) < 10 else 1 if abs(value) < 1000 else 0)
        else:
            out[key] = value
    return out


def reading(world_dir: str, event: Mapping[str, Any], subject: str = "") -> Dict[str, Any]:
    """What the panel shows: the event's numbers, its frames' times, the
    places it reaches and the edits that would keep it."""
    subj = clean_subject(subject)
    result = simulate(world_dir, event, subject=subj)
    world = world_for(world_dir, subject=subj)
    winter = result.get("winter")
    layers = ["event"]
    if winter is not None:
        layers += ["winter", "harvest"]
    out = {
        "event": result["event"],
        "kind": result["event"]["kind"],
        "subject": subj,
        "finer_ground": world.closer is not None,
        "unit": result["unit"],
        "times": [round(value, 3) for value in result["times"]],
        "frames": FRAMES,
        "facts": _rounded(result["facts"]),
        "tsunami": _tsunami_summary(world, result.get("wave")),
        "winter": None if winter is None else {
            "peak_c": round(winter["peak_c"], 2), "years": winter["rows"],
            "worst_year": winter["worst_year"]},
        "places": result["places"],
        "terrain": result.get("terrain"),
        "world_edits": result.get("world_edits", []),
        "layers": layers,
        "solve_grid": [world.grid.w, world.grid.h],
        "area": _event_area(world, result),
    }
    if world.closer is not None:
        out["finer_cells"] = [world.closer.w, world.closer.h]
    if result.get("played") is not None:
        out["scene"] = _scene_meta(result)
    return out


#: The scene sheet's tiles a side: FRAMES frames and one still.
SCENE_TILES = 5


def _scene_meta(result: Mapping[str, Any]) -> Dict[str, Any]:
    """What the panel needs to animate an eruption's scene sheet."""
    played = result["played"]
    air, deposit = _scene_scales(played)
    numbers = played["plan"]
    return {"local": played["local"].describe(), "tiles": SCENE_TILES, "frames": FRAMES,
            "air_log": [round(air[0], 3), round(air[1], 3)],
            "deposit_log": [round(deposit[0], 3), round(deposit[1], 3)],
            "end_h": played["end_h"], "style": played["style"], "magma": played["magma"],
            "near": played["near"].describe(), "duration_h": round(numbers["duration_h"], 2),
            "plume_km": round(numbers["plume_km"], 1), "vei": result["facts"].get("vei"),
            "umbrella_km": round(float(numbers.get("umbrella_km") or 0.0), 1),
            "caldera_km": round(float(result["facts"].get("caldera_km") or 0.0), 2),
            # The umbrella's spreading (eruption.umbrella_at), the wind it
            # drifts on and the climax, when the first collapse's flows
            # are halfway out.
            "spread_h": round(float(numbers.get("spread_h") or numbers["duration_h"]), 3),
            "drift_kmh": [round(value, 2) for value in played.get("drift_kmh", (0.0, 0.0))],
            "climax_h": played.get("climax_h"),
            "pdc_km": played.get("pdc_km", 0.0),
            # The flows' strip below the frames: the hour each flow reached a
            # cell, how much of it it covers, and its channel.
            "flows": {"top": SCENE_TILES * played["local"].n, "cells": played["near"].n},
            "sea": [list(entry) for entry in played.get("sea_entries") or []]}


def _scene_scales(played: Mapping[str, Any]) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    top_air = math.log10(max(float(played["local_air"].max()), 1e-9))
    top_dep = math.log10(max(float(played["local_final_m"].max()), 1e-3))
    return (top_air - 3.0, top_air), (math.log10(1e-4), max(top_dep, -3.0))


def _bytes(values: np.ndarray, scale: Tuple[float, float]) -> np.ndarray:
    """A log-scaled field as 1..255 (0 where under the scale's foot)."""
    low, high = scale
    logged = np.log10(np.maximum(np.asarray(values, dtype=float), 1e-12))
    out = 1.0 + 254.0 * np.clip((logged - low) / max(high - low, 1e-6), 0.0, 1.0)
    return np.where(logged >= low, np.round(out), 0).astype(np.uint8)


def _arrival_bytes(hours: np.ndarray, end_h: float) -> np.ndarray:
    """When each cell was reached as 1..254 over the eruption's clock; 0
    where it never was."""
    hours = np.asarray(hours, dtype=float)
    reached = np.isfinite(hours) & (hours <= end_h)
    out = 1.0 + 253.0 * np.clip(np.where(reached, hours, 0.0) / max(end_h, 1e-6), 0.0, 1.0)
    return np.where(reached, np.round(out), 0).astype(np.uint8)


def scene_image(world_dir: str, event: Mapping[str, Any], subject: str = ""):
    """An eruption's scene as one sheet the panel animates: FRAMES tiles of
    the fine square about the vent (red the ash aloft, green the ash on the
    ground, both log-scaled as the reading's ``scene`` says), and under
    them a strip of three tiles on the near square, red for lava, green for
    pyroclastic flows and blue for lahars: the hour each reached a cell
    (1..254 over the clock, 0 never), how much of the cell it covers (a
    half is its edge) and how much of the flow ran there."""
    from PIL import Image
    result = simulate(world_dir, event, subject=clean_subject(subject))
    played = result.get("played")
    if played is None:
        raise ValueError(Text("Only an eruption has a scene to play."))
    air, deposit = _scene_scales(played)
    n = played["local"].n
    near = played["near"].n
    width = max(SCENE_TILES * n, 3 * near)
    sheet = np.zeros((SCENE_TILES * n + near, width, 4), dtype=np.uint8)
    sheet[..., 3] = 255
    for index in range(FRAMES):
        row, col = divmod(index, SCENE_TILES)
        tile = sheet[row * n:(row + 1) * n, col * n:(col + 1) * n]
        tile[..., 0] = _bytes(played["local_air"][index], air)
        tile[..., 1] = _bytes(played["local_deposit"][index], deposit)
    top = SCENE_TILES * n
    for channel, kind in enumerate(("lava", "pdc", "lahar")):
        sheet[top:, :near, channel] = _arrival_bytes(played[kind + "_at"], played["end_h"])
        sheet[top:, near:2 * near, channel] = np.round(
            255.0 * np.clip(played[kind + "_cover"], 0.0, 1.0)).astype(np.uint8)
        sheet[top:, 2 * near:3 * near, channel] = np.round(
            255.0 * np.clip(played[kind + "_channel"], 0.0, 1.0)).astype(np.uint8)
    return Image.fromarray(sheet, mode="RGBA")


def _event_area(world: World, result: Mapping[str, Any]) -> Optional[List[List[float]]]:
    """A ring round what the event struck, for its Chronicle entry: the
    10 cm ash, the ejecta blanket or the flooded coast, as the circle of the
    same reach about the event's place; None for a point."""
    event = result["event"]
    if "lat" not in event:
        return None
    g = world.grid
    distance = result.get("distance_km")
    if distance is None:
        distance = g.distance_km(event["lat"], event["lon"])
    if event["kind"] == "eruption":
        mask = result["ash"]["final_m"] >= 0.1
    elif event["kind"] == "impact" and result.get("ejecta_m") is not None:
        mask = result["ejecta_m"] >= 0.1
    elif result.get("wave") is not None:
        mask = result["wave"]["runup_m"] >= 3.0
    else:
        return None
    if not mask.any():
        return None
    reach_km = float(np.percentile(distance[mask], 90))
    if reach_km < g.dlat_km:
        return None
    ring = []
    lat0, lon0 = math.radians(event["lat"]), math.radians(event["lon"])
    angular = reach_km / g.radius_km
    for step in range(24):
        bearing = 2 * math.pi * step / 24
        lat = math.asin(math.sin(lat0) * math.cos(angular)
                        + math.cos(lat0) * math.sin(angular) * math.cos(bearing))
        lon = lon0 + math.atan2(math.sin(bearing) * math.sin(angular) * math.cos(lat0),
                                math.cos(angular) - math.sin(lat0) * math.sin(lat))
        ring.append([round((math.degrees(lon) + 180.0) % 360.0 - 180.0, 3),
                     round(math.degrees(lat), 3)])
    return ring


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------

def _ramp(values: np.ndarray, stops: Sequence[Tuple[float, Tuple[int, int, int, int]]]) -> np.ndarray:
    """RGBA from a value through colour stops (value, rgba), clamped."""
    keys = np.array([stop[0] for stop in stops], dtype=float)
    colours = np.array([stop[1] for stop in stops], dtype=float)
    flat = np.clip(np.asarray(values, dtype=float), keys[0], keys[-1])
    out = np.stack([np.interp(flat, keys, colours[:, channel]) for channel in range(4)], axis=-1)
    return out


WAVE_STOPS = ((-2.0, (40, 90, 200, 70)), (-1.0, (40, 170, 220, 140)), (0.0, (240, 220, 90, 190)),
              (1.0, (232, 90, 50, 220)), (2.0, (150, 20, 80, 235)))
RUNUP_STOPS = ((-0.3, (255, 230, 120, 230)), (0.5, (245, 140, 40, 245)), (1.3, (205, 30, 40, 250)),
               (2.2, (110, 0, 90, 255)))
ASH_STOPS = ((-3.0, (210, 205, 195, 90)), (-2.0, (175, 160, 140, 170)), (-1.0, (130, 105, 80, 210)),
             (0.0, (80, 60, 45, 235)), (1.0, (40, 30, 25, 245)))
WINTER_STOPS = ((0.0, (90, 120, 230, 0)), (0.5, (110, 150, 235, 110)), (2.0, (70, 90, 220, 190)),
                (5.0, (90, 30, 160, 230)))
HARVEST_STOPS = ((0.0, (240, 200, 60, 0)), (0.05, (240, 200, 60, 90)), (0.3, (230, 130, 40, 180)),
                 (1.0, (170, 20, 40, 230)))


def _log(values: np.ndarray) -> np.ndarray:
    return np.log10(np.maximum(values, 1e-9))


def _layer_rgba(world: World, result: Mapping[str, Any], layer: str, index: int,
                ash_drawn: bool = True) -> np.ndarray:
    """The frame's RGBA on the solve grid (the flood's on the world's grid);
    without ``ash_drawn`` an eruption's ash is left to the panel's scene."""
    g = world.grid
    index = int(min(FRAMES - 1, max(0, index)))
    clock = result["times"][index]
    if layer == "winter" and result.get("winter"):
        return _ramp(result["winter"]["pattern"], WINTER_STOPS)
    if layer == "harvest" and result.get("winter"):
        return _ramp(result["winter"]["harvest_loss"], HARVEST_STOPS)
    if result["event"]["kind"] == "flood":
        level = clock
        drowns = result["drowns"]
        rgba = np.zeros((*drowns.shape, 4))
        under = drowns < level
        fresh = under & (drowns >= level - max(result["end"] / (FRAMES - 1), 0.5))
        rgba[under] = (60, 170, 200, 200)
        rgba[fresh] = (150, 235, 245, 235)
        return rgba
    rgba = np.zeros((g.h, g.w, 4))

    if result["facts"].get("airburst"):
        # A propagating sound front, not an overpressure or damage contour.
        distance = result["distance_km"]
        front = clock * 60.0 * 0.33
        ring = np.abs(distance - front) <= max(3.0, g.dlat_km * 0.5)
        row, col = g.cell(result["event"]["lat"], result["event"]["lon"])
        ring[row, col] = True
        rgba[ring] = (250, 199, 114, 210)
        return rgba

    def over(layer_rgba: np.ndarray, mask: np.ndarray) -> None:
        alpha = layer_rgba[..., 3:4] / 255.0 * mask[..., None]
        rgba[..., :3] = rgba[..., :3] * (1 - alpha) + layer_rgba[..., :3] * alpha
        rgba[..., 3:4] = np.maximum(rgba[..., 3:4], layer_rgba[..., 3:4] * mask[..., None])

    ash = result.get("ash") if ash_drawn else None
    if ash is not None:
        airborne = ash["airborne"][index]
        cloud = np.clip(_log(airborne) + 4.0, 0.0, 3.0) / 3.0
        over(np.stack([np.full_like(cloud, 120.0), np.full_like(cloud, 118.0),
                       np.full_like(cloud, 125.0), 150.0 * cloud], axis=-1), cloud > 0)
        deposit = ash["deposit"][index]
        over(_ramp(_log(deposit), ASH_STOPS), deposit >= 0.001)
    ejecta = result.get("ejecta_m")
    if ejecta is not None and result.get("crater_km", 0) > 0:
        distance = result["distance_km"]
        if result["unit"] == "minutes":
            # Ejecta landing at r after a ballistic flight of sqrt(2 r / g).
            landed = np.sqrt(2.0 * distance * 1000.0 / world.gravity) / 60.0 <= clock
        else:
            landed = np.ones_like(distance, dtype=bool)
        over(_ramp(_log(ejecta), ASH_STOPS), landed & (ejecta >= 0.001))
        rim = np.abs(distance - result["crater_km"] / 2.0) <= max(g.dlat_km * 0.6, result["crater_km"] * 0.08)
        over(np.broadcast_to(np.array([30, 20, 15, 255.0]), rgba.shape).copy(), rim)
    wave = result.get("wave")
    if wave is not None:
        hours = _hours(result, index)
        arrival = wave["arrival_h"]
        passed = np.isfinite(arrival) & (arrival <= hours)
        over(_ramp(_log(np.maximum(wave["offshore_m"], 1e-3)), WAVE_STOPS), passed)
        band = max(wave["end_h"] / (FRAMES - 1), 0.25)
        front = passed & (arrival > hours - band)
        over(np.broadcast_to(np.array([250, 250, 245, 235.0]), rgba.shape).copy(), front)
        hit = (wave["runup_m"] > 0.1) & (wave["coast_arrival_h"] <= hours)
        over(_ramp(_log(wave["runup_m"]), RUNUP_STOPS), hit)
    if result.get("rupture") is not None:
        over(np.broadcast_to(np.array([180, 30, 120, 200.0]), rgba.shape).copy(),
             result["rupture"] & _edge(result["rupture"]))
    return rgba


def _edge(mask: np.ndarray) -> np.ndarray:
    inside = mask.astype(float)
    return mask & (-_neighbour_max(-inside) < 1)


def frame_image(world_dir: str, event: Mapping[str, Any], index: int, layer: str = "event",
                width: Optional[int] = None, subject: str = "", ash: bool = True):
    """One frame as an equirectangular RGBA picture of the whole world (using
    a closer map's finer saved ground when ``subject`` names one)."""
    from PIL import Image
    subj = clean_subject(subject)
    result = simulate(world_dir, event, subject=subj)
    world = world_for(world_dir, subject=subj)
    if layer not in ("event", "winter", "harvest"):
        raise ValueError(Text("Choose the event, its volcanic winter or its harvest."))
    rgba = _layer_rgba(world, result, layer, index, ash_drawn=ash)
    image = Image.fromarray(np.clip(rgba, 0, 255).astype(np.uint8), mode="RGBA")
    h, w = world.full_shape
    target_w = int(width or min(w, PICTURE_WIDTH))
    target_h = max(1, int(round(target_w * h / w)))
    if image.size != (target_w, target_h):
        resample = Image.Resampling.NEAREST if result["event"]["kind"] == "flood" else Image.Resampling.BILINEAR
        image = image.resize((target_w, target_h), resample)
    wave = result.get("wave")
    if layer == "event" and wave is not None:
        # The flooded land, at the world's own detail, once the wave is there.
        hours = _hours(result, index)
        arrived = world.to_full(wave["coast_arrival_h"] <= hours
                                + max(wave["end_h"] / (FRAMES - 1), 0.25))
        under = wave["inundated"] & _neighbour_max(arrived.astype(float)).astype(bool)
        if under.any():
            mask = Image.fromarray((under * 255).astype(np.uint8), mode="L").resize(
                (target_w, target_h), Image.Resampling.NEAREST)
            water = Image.new("RGBA", (target_w, target_h), (90, 200, 230, 190))
            image.paste(water, (0, 0), mask)
    return image


def _hours(result: Mapping[str, Any], index: int) -> float:
    """The hours since the event a frame shows."""
    clock = result["times"][int(min(FRAMES - 1, max(0, index)))]
    return {"days": clock * 24.0, "minutes": clock / 60.0}.get(result["unit"], clock)


def relief_base(world_dir: str, width: int):
    """A plain shaded base map for exported frames: sea by depth, land by height."""
    from PIL import Image
    world = world_for(world_dir)
    height = world.elevation_full
    land = world.land_full
    rgb = np.empty((*height.shape, 3))
    depth = np.clip(-height / 6000.0, 0, 1)[..., None]
    rgb[:] = np.array([40, 70, 110]) * (1 - depth) + np.array([14, 26, 48]) * depth
    rise = np.clip(height / 4000.0, 0, 1)[..., None]
    ground = np.array([96, 120, 78]) * (1 - rise) + np.array([206, 196, 170]) * rise
    rgb[land] = ground[land]
    image = Image.fromarray(rgb.astype(np.uint8), mode="RGB")
    h, w = height.shape
    return image.resize((width, max(1, round(width * h / w))), Image.Resampling.BILINEAR)


def caption(result: Mapping[str, Any], index: int) -> str:
    """An exported frame's caption, in English as every exported caption is."""
    event = result["event"]
    value = result["times"][int(index)]
    names = {"eruption": "Eruption", "impact": "Impact", "megathrust": "Great quake",
             "flood": "Rising sea"}
    if result["unit"] == "metres":
        when = f"sea {value:.0f} m higher"
    elif result["unit"] == "days":
        when = f"day {value:.1f}"
    elif result["unit"] == "minutes":
        when = f"{value:.0f} min after impact"
    else:
        hours, minutes = int(value), int(round((value - int(value)) * 60))
        when = f"{hours} h {minutes:02d} min after"
    return f"{names[event['kind']]} | {when} | frame {int(index) + 1}/{FRAMES}"


# ---------------------------------------------------------------------------
# Keeping an event in the Chronicle
# ---------------------------------------------------------------------------

def _era_for(eras: Sequence[Mapping[str, Any]], year: int) -> Optional[Mapping[str, Any]]:
    """The era a year falls in: the one that spans it, else the latest that
    began before it, else the first; None when there is no era."""
    dated = [era for era in eras if era.get("start_year") is not None]
    for era in dated:
        end = era.get("end_year")
        if era["start_year"] <= year and (end is None or year < end):
            return era
    before = [era for era in dated if era["start_year"] <= year]
    if before:
        return max(before, key=lambda era: era["start_year"])
    return eras[0] if eras else None


def keep_in_chronicle(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Write a played event into the Chronicle as a dated disaster, through
    the Chronicle's own edit (so its Undo takes it back out).

    ``body`` carries the cleaned event, the author's ``title``,
    ``description`` and ``year`` (already in the author's language, from the
    panel), the measured lines to keep with it (``evidence``) and the title
    for a new era if the Chronicle has none (``era_title``). The event's
    place on the Chronicle map is a ring round what it struck, or its point.
    """
    from .historical_maps import _year, historical_eras, update_historical_map
    event = clean_event(body.get("event") or {})
    title = str(body.get("title") or "").strip()
    if not title:
        raise ValueError(Text("Give the event a title."))
    year = _year(body.get("year"))
    if year is None:
        raise ValueError(Text("Give the year it happened as a whole number."))
    subject = clean_subject(body.get("subject"))
    result = simulate(world_dir, event, subject=subject)
    area = _event_area(world_for(world_dir, subject=subject), result)
    if area:
        geometry = {"type": "area", "coordinates": area}
    elif "lat" in event:
        geometry = {"type": "point", "coordinates": [event["lon"], event["lat"]]}
    else:
        geometry = {"type": "point", "coordinates": []}
    evidence = [row for row in (body.get("evidence") or []) if isinstance(row, Mapping)][:12]
    record = {
        "type": "disaster",
        "title": title,
        "description": str(body.get("description") or ""),
        "year": year,
        "geometry": geometry,
        "persistent": True,
        "source_event_id": "cataclysm:" + hashlib.sha256(
            event_key(event).encode()).hexdigest()[:16],
        "canon_status": "author_canon",
        "measured_evidence": [{"label": str(row.get("label") or ""), "value": str(row.get("value") or ""),
                               "source": "Cataclysm Lab"} for row in evidence],
    }
    era = _era_for(historical_eras(world_dir), year)
    if era is None:
        era_title = str(body.get("era_title") or "").strip() or title
        command = {"action": "add_era", "era": {"title": era_title, "start_year": year,
                                                "year_label": str(year), "events": [record]}}
    else:
        command = {"action": "save_event", "era_id": era["id"], "event": record}
    saved = update_historical_map(world_dir, command)
    kept = next((row for row in saved.get("eras") or []
                 for item in row.get("events") or []
                 if item.get("source_event_id") == record["source_event_id"]
                 and item.get("title") == record["title"]), None)
    return {"era_id": kept["id"] if kept else None,
            "era_title": kept["title"] if kept else None,
            "year": year, "undo": saved.get("undo")}
