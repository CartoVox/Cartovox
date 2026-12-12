"""Geosite ground fields, neighbourhoods and mantle-plume geometry."""

from __future__ import annotations

from functools import cached_property
import math
from typing import Any, Dict, List, Mapping, Tuple
import zlib

import numpy as np

from world.geosite_specs import FIELDS


# ---------------------------------------------------------------------------
# Mantle plumes, saved at build time
# ---------------------------------------------------------------------------

def _latlon(xyz) -> tuple:
    v = np.asarray(xyz, dtype=float)
    v = v / max(float(np.linalg.norm(v)), 1e-12)
    return (float(np.rad2deg(np.arcsin(np.clip(v[2], -1.0, 1.0)))),
            float(np.rad2deg(np.arctan2(v[1], v[0]))))


def plume_records(tectonics) -> List[Dict[str, Any]]:
    """The mantle plumes the tectonics drew hotspot chains from, as plain
    JSON: each plume's root (where it rises today), the plate riding over it
    and the chain of edifices it left behind, oldest last, each with an age
    estimated from how far the plate has carried it at the plate's own speed.

    Saved in ``world_summary.json`` under ``mantle_plumes`` so the volcano
    records can draw hotspot tracks; reads only, changes nothing it is given.
    """
    plates = {int(getattr(p, "id", -1)): p for p in getattr(tectonics, "plates", []) or []}
    out: List[Dict[str, Any]] = []
    for index, hotspot in enumerate(getattr(tectonics, "hotspots", []) or []):
        if not isinstance(hotspot, dict) or hotspot.get("root") is None:
            continue
        root = np.asarray(hotspot["root"], dtype=float)
        root = root / max(float(np.linalg.norm(root)), 1e-12)
        plate = plates.get(int(hotspot.get("plate", -1)))
        speed = None
        if plate is not None:
            w = float(getattr(plate, "omega", 0.0)) * np.asarray(plate.euler, dtype=float)
            speed = float(np.linalg.norm(np.cross(w, root)))  # degrees of arc per Myr
        lat, lon = _latlon(root)
        chain = []
        for position, age_fraction in hotspot.get("chain") or []:
            point = np.asarray(position, dtype=float)
            point = point / max(float(np.linalg.norm(point)), 1e-12)
            arc_deg = float(np.rad2deg(np.arccos(np.clip(np.dot(point, root), -1.0, 1.0))))
            age = (arc_deg / speed) if speed and speed > 1e-6 else None
            p_lat, p_lon = _latlon(point)
            chain.append({"lat": round(p_lat, 4), "lon": round(p_lon, 4),
                          "age_fraction": round(float(age_fraction), 4),
                          "age_myr": (round(min(age, 400.0), 2) if age is not None
                                      and math.isfinite(age) else None)})
        row: Dict[str, Any] = {"id": f"P{index + 1}", "lat": round(lat, 4), "lon": round(lon, 4),
                               "plate": int(hotspot.get("plate", -1)), "chain": chain}
        if hotspot.get("intent_name"):
            row["name"] = str(hotspot["intent_name"])
        if hotspot.get("source") == "tidal":
            # Raised by a giant host's tide (world/exomoon.py), not the mantle.
            row["source"] = "tidal"
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# Grid helpers
# ---------------------------------------------------------------------------

def smoothstep(edge0, edge1, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _shift(a: np.ndarray, dr: int, dc: int, fill) -> np.ndarray:
    """``a`` moved by (dr, dc): longitude wraps, latitude edges take ``fill``."""
    out = np.roll(a, dc, axis=1) if dc else a.copy()
    if dr > 0:
        out = np.concatenate([np.full((dr,) + a.shape[1:], fill, dtype=a.dtype), out[:-dr]], axis=0)
    elif dr < 0:
        out = np.concatenate([out[-dr:], np.full((-dr,) + a.shape[1:], fill, dtype=a.dtype)], axis=0)
    return out


def _window_max(a: np.ndarray, radius: int) -> np.ndarray:
    # A vertical window does not wrap. Compare the overlapping rows
    # in place, then take both longitude neighbours from one padded copy.
    rows = a.copy()
    for d in range(1, radius + 1):
        np.maximum(rows[d:], a[:-d], out=rows[d:])
        np.maximum(rows[:-d], a[d:], out=rows[:-d])
    padded = np.pad(rows, ((0, 0), (radius, radius)), mode="wrap")
    for d in range(1, radius + 1):
        for start in (radius - d, radius + d):
            np.maximum(rows, padded[:, start:start + a.shape[1]], out=rows)
    return rows


def _window_min(a: np.ndarray, radius: int) -> np.ndarray:
    return -_window_max(-a, radius)


def _window_mean(a: np.ndarray, radius: int) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64)
    total = np.zeros_like(a)
    # All columns have the same number of neighbours. Preserve the
    # original row then column addition order, including at the seam.
    h, w = a.shape
    count = np.zeros((h, 1))
    padded = np.pad(a, ((0, 0), (radius, radius)), mode="wrap")
    for dr in range(-radius, radius + 1):
        source = padded[max(0, -dr):h - max(0, dr)]
        target = slice(max(0, dr), h - max(0, -dr))
        if abs(dr) < h:
            for dc in range(-radius, radius + 1):
                total[target] += source[:, radius - dc:radius - dc + w]
            count[target] += 2 * radius + 1
    return total / np.maximum(count, 1.0)


def _dilate(mask, steps=1):
    out = np.asarray(mask, dtype=bool).copy()
    for _ in range(max(int(steps), 0)):
        grown = out.copy()
        grown[1:] |= out[:-1]
        grown[:-1] |= out[1:]
        grown |= np.roll(out, 1, axis=1) | np.roll(out, -1, axis=1)
        out = grown
    return out


def _components(mask: np.ndarray) -> Tuple[np.ndarray, int]:
    """8-connected components of a mask (longitude wraps), labelled 0..n-1
    in scan order and -1 elsewhere: union-find over the horizontal runs of
    each row, so a continent costs its runs, not its cells."""
    mask = np.asarray(mask, dtype=bool)
    rows, cols = mask.shape
    labels = np.full(mask.shape, -1, dtype=np.int32)
    if not mask.any():
        return labels, 0
    padded = np.zeros((rows, cols + 2), dtype=np.int8)
    padded[:, 1:-1] = mask
    edges = np.diff(padded, axis=1)
    # nonzero visits the starts and ends in the same row-major order.
    rr, left = np.nonzero(edges == 1)
    run_rows, starts = rr.tolist(), left.tolist()
    ends = np.nonzero(edges == -1)[1].tolist()
    n = len(starts)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_row: Dict[int, List[int]] = {}
    for k, r in enumerate(run_rows):
        by_row.setdefault(r, []).append(k)
    for r, ks in by_row.items():
        # A run touching both edges of the row joins across the seam.
        if len(ks) > 1 and starts[ks[0]] == 0 and ends[ks[-1]] == cols:
            union(ks[0], ks[-1])
        above = by_row.get(r - 1)
        if not above:
            continue
        j = 0
        for k in ks:
            # Runs are [start, end): one above touches this one, diagonals
            # included, when it ends at or after this start and starts at or
            # before this end.
            while j < len(above) and ends[above[j]] < starts[k]:
                j += 1
            m = j
            while m < len(above) and starts[above[m]] <= ends[k]:
                union(k, above[m])
                m += 1
        # Diagonal contact across the seam.
        if starts[ks[0]] == 0 and ends[above[-1]] == cols:
            union(ks[0], above[-1])
        if ends[ks[-1]] == cols and starts[above[0]] == 0:
            union(ks[-1], above[0])
    roots: Dict[int, int] = {}
    for k in range(n):
        root = find(k)
        label = roots.setdefault(root, len(roots))
        labels[run_rows[k], starts[k]:ends[k]] = label
    return labels, len(roots)


def _component_cells(labels: np.ndarray, count: int) -> List[np.ndarray]:
    """The (row, col) cells of each component, in label order."""
    flat = np.flatnonzero(labels.reshape(-1) >= 0)
    if not flat.size:
        return [np.zeros((0, 2), dtype=np.int64) for _ in range(count)]
    values = labels.reshape(-1)[flat]
    order = np.argsort(values, kind="stable")
    flat, values = flat[order], values[order]
    bounds = np.searchsorted(values, np.arange(count + 1))
    cols = labels.shape[1]
    return [np.stack(np.divmod(flat[bounds[k]:bounds[k + 1]], cols), axis=1)
            for k in range(count)]


def _rng(seed: int, *parts: Any) -> np.random.Generator:
    key = ":".join(str(part) for part in (int(seed), "geosites") + parts)
    return np.random.default_rng(zlib.crc32(key.encode("utf-8")))


class _Ground:
    """The saved fields of one world, read as the terms the rules use."""

    def __init__(self, fields: Mapping[str, Any], *, radius_km: float = 6100.0):
        from .sphere import Grid
        from .tectonics import ARC, COLLIDE, RIDGE, RIFT, SUBDUCT, TRANSFORM

        self.land = np.asarray(fields["land"], dtype=bool)
        self.shape = self.land.shape
        rows, cols = self.shape
        self.rows, self.cols = rows, cols
        self.radius_km = float(radius_km)
        self.grid = Grid(cols, rows, self.radius_km)
        self.cell_km = math.pi * self.radius_km / rows
        self.lat = np.repeat((90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)[:, None], cols, axis=1)
        self.lat_c = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
        self.lon_c = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
        self.area = np.asarray(self.grid.cell_area_km2, dtype=float)

        def get(name, default=0.0, dtype=np.float64):
            value = fields.get(name)
            if value is None or np.shape(value) != self.shape:
                return np.full(self.shape, default, dtype=dtype)
            return np.asarray(value, dtype=dtype)

        self.has = {name for name in FIELDS
                    if fields.get(name) is not None and np.shape(fields.get(name)) == self.shape}
        self.elevation = get("elevation")
        self.lake = get("lake", 0, bool) & self.land
        # Land that is ground, not a lake surface.
        self.ground = self.land & ~self.lake
        self.sea = ~self.land
        self.btype = get("boundary_type", 0, np.int16)
        self.bint = get("boundary_intensity")
        self.bedrock = get("bedrock_id", -1, np.int16)
        self.age = get("surface_crust_age_myr", 1500.0)
        self.igneous = get("igneous_province_intensity")
        self.geothermal = get("resource_geothermal")
        self.continental = get("continental_crust", 0, bool) if "continental_crust" in self.has \
            else self.land.copy()
        self.precip = get("precip_annual", 800.0)
        self.temp = get("temp_annual", 12.0)
        self.ice = np.clip(get("ice_fraction"), 0.0, 1.0)
        self.permafrost = np.clip(get("permafrost_fraction"), 0.0, 1.0)
        self.permeability = get("substrate_permeability", 0.25)
        self.water_depth = get("depth_to_water_m", 30.0)
        self.glacial_erosion = get("glacial_erosion_m")
        self.glacial = get("glacial_intensity")
        self.tide = get("coastal_tidal_range_m", 2.0)
        self.biome = get("biome_id", -1, np.int32)
        self.realm = get("realm", -1, np.int32)
        self.hydrocarbons = get("resource_hydrocarbons")
        self.evaporites = get("resource_evaporites")
        # What the sea built (world/coastal_deposits.py): each cell's built
        # kind (1 barrier, 2 lagoon, 3 inlet, 4 spit, 5 atoll island), the
        # sub-grid barrier, spit and cay densities, and the reef field
        # (1 fringing, 2 barrier, 3 bank, 4 atoll) with its cover.
        self.reef_kind = get("reef_kind", 0, np.int8)
        self.deposit_kind = get("coastal_deposit_kind", 0, np.int8)
        self.barrier_density = get("barrier_density")
        self.spit_density = get("spit_density")
        self.reef_density = get("reef_density")
        self.cay_density = get("cay_density")
        # What the coastal steps did to the ground (world/coastal_erosion.py,
        # world/glaciation.py, world/coastal_forms.py): metres, negative
        # where the sea took ground; the sub-grid fjord troughs, 1 where cut.
        self.wear = get("coastal_wear_m")
        self.form = get("coastal_form_m")
        self.fjord_density = get("fjord_density")
        # The named rock (world/lithology.py), the ice age's till and ice
        # flow (world/glaciation.py), and the water the landforms read
        # (world/geosite_landforms.py).
        self.lithology = get("lithology_id", -1, np.int16)
        self.till = get("glacial_deposition_m")
        self.ice_flux = get("glacial_ice_flux")
        self.aridity = get("aridity", 1.0)
        self.salt_pan = get("salt_pan", 0, bool) & self.land
        self.river = get("is_river", 0, bool) & self.land
        self.discharge = get("discharge_mean_m3s")
        self.lake_regime = get("lake_regime_id", 0, np.int8)

        from .surface import BEDROCK_INDEX
        self.rock = {key: self.land & (self.bedrock == index) for key, index in BEDROCK_INDEX.items()}

        self._arc_mask = np.isin(self.btype, (SUBDUCT, ARC))
        self._rift_mask = self.btype == RIFT
        self._ridge_mask = self.btype == RIDGE
        self._fault_mask = np.isin(self.btype, (TRANSFORM, COLLIDE))
        top = float(np.quantile(self.bint[self.btype > 0], 0.9)) if (self.btype > 0).any() else 1.0
        self.bint_top = max(top, 1e-6)

    # Distances and neighbourhoods are measured only when a rule asks: the
    # karst view needs none of them.
    def _distance(self, mask: np.ndarray) -> np.ndarray:
        from .deposits import distance_km
        return distance_km(mask, self.radius_km)

    @cached_property
    def d_arc(self) -> np.ndarray:
        return self._distance(self._arc_mask)

    @cached_property
    def d_rift(self) -> np.ndarray:
        return self._distance(self._rift_mask)

    @cached_property
    def d_ridge(self) -> np.ndarray:
        return self._distance(self._ridge_mask)

    @cached_property
    def d_sea(self) -> np.ndarray:
        return self._distance(self.sea)

    @cached_property
    def d_fault(self) -> np.ndarray:
        """Distance to a transform or collision boundary: young faults,
        measured on a coarser grid -- the rules ask only within 160 km."""
        from .deposits import distance_km
        return distance_km(self._fault_mask, self.radius_km, max_width=360)

    @cached_property
    def arc_intensity(self) -> np.ndarray:
        """How hard the nearest convergent boundary works, spread into its
        neighbourhood: the volcanic front feels the plates it sits over."""
        values = np.where(self._arc_mask, self.bint, 0.0)
        return _window_max(values, max(2, int(round(300.0 / self.cell_km))))

    @cached_property
    def rift_intensity(self) -> np.ndarray:
        values = np.where(self._rift_mask, self.bint, 0.0)
        return _window_max(values, max(2, int(round(200.0 / self.cell_km))))

    @cached_property
    def peak2(self) -> np.ndarray:
        return self.elevation >= _window_max(self.elevation, 2)

    @cached_property
    def peak3(self) -> np.ndarray:
        return self.elevation >= _window_max(self.elevation, 3)

    def cell(self, lat: float, lon: float) -> Tuple[int, int]:
        r = int(np.clip((90.0 - lat) / 180.0 * self.rows, 0, self.rows - 1))
        c = int(((lon + 180.0) / 360.0 * self.cols) % self.cols)
        return r, c

    def latlon(self, r: int, c: int) -> Tuple[float, float]:
        return float(self.lat_c[r]), float(self.lon_c[c])

    def snap_peak(self, r: int, c: int, radius: int = 2) -> Tuple[int, int]:
        best = (r, c)
        best_z = -np.inf
        for dr in range(-radius, radius + 1):
            rr = r + dr
            if rr < 0 or rr >= self.rows:
                continue
            for dc in range(-radius, radius + 1):
                cc = (c + dc) % self.cols
                z = self.elevation[rr, cc]
                if z > best_z:
                    best, best_z = (rr, cc), z
        return best
