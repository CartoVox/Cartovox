"""Geosites: volcanoes, caves and coastal landforms as named records.

A tester asked for volcanoes by kind and state (strato, shield, cinder cones,
calderas, geysers, submarine volcanoes, the hotspot tracks), for karst, sinkholes
and caves, and for fjords, atolls, guyots, barrier islands, lagoons, cays and
sounds to be found and named. The simulation already builds most of these into
its fields -- an arc of peaks above a subduction zone, a chain of edifices over a
plume that sink into guyots as the plate carries them away, limestone platforms
in warm wet ground, glacially scoured inlets -- but it never wrote any of them
down as *things*. This module reads them back out of a saved world.

Like the deposits (``world/deposits.py``) it is computed on request from the
saved fields, cached beside the world keyed by the fingerprint of the files it
reads, and never touches generation: a world built before this module existed
gets volcanoes, caves and coastal landforms without a rebuild. The one thing it
cannot recover from old fields is the exact track of each mantle plume; a world
built since the plumes were saved (``mantle_plumes`` in ``world_summary.json``,
written by :func:`plume_records`) draws each chain from its own plume with ages,
and an older world finds its hotspot volcanoes from the relief instead.

Every rule is an interpretation of simulated fields, not a simulation of
eruptions, dissolution or waves; the records say what put them there in plain
words, and the evidence class of the views built from them says so too.

Volcanoes
---------

==============  ==============================================================
kind            where (Earth examples)
==============  ==============================================================
stratovolcano   peaks of the volcanic front 30-400 km inboard of a subduction
                zone or island arc (Fuji, Rainier, Mayon); also called a
                composite volcano. Old arc rock far from any trench keeps
                extinct ones.
caldera         the largest silicic centres: continental arcs on thick crust
                (Toba, Crater Lake) and a plume under a continent (Yellowstone)
shield          the edifices of a hotspot chain on land (Mauna Loa, Piton de la
                Fournaise); without saved plumes, isolated volcanic highs away
                from any arc
fissure         fissure fields where a ridge reaches land (Iceland), along a
                continental rift floor (Afar) and the feeders of flood basalt
cinder          cinder-cone fields on rift shoulders (East Africa, Auvergne)
geyser          geyser fields in the hottest ground near live volcanoes
                (Yellowstone, Iceland, Taupo, El Tatio)
seamount        a submerged volcano; the youngest of a chain may be live (Loihi)
guyot           a flat-topped seamount: planed at sea level, then carried down
==============  ==============================================================

State follows the boundary and the ground. An arc volcano is active where the
plates converge fast over young crust, dormant where they slow, extinct on a
relict arc; a hotspot volcano is active over the plume, dormant within about
three million years of it, extinct beyond; rift vents follow the rift's own
activity and flood-basalt feeders are extinct.

Caves and karst
---------------

Limestone dissolves where rain and permeable carbonate rock meet. The *sinkhole
potential* is carbonate rock x rain x permeability on low, flat ground with a
shallow water table (the cenote plains of Yucatan, Florida); the *cave-forming
potential* is the same rock under relief with a deep unsaturated zone for water
to cut down through (Mammoth Cave, the Dinaric karst, Gunung Mulu). Notable cave
systems are placed where the cave potential is highest, sinkhole fields where
the sinkhole potential is, and lava tubes in young basalt on the flanks of
shield and fissure volcanoes.

Coastal landforms
-----------------

=============  ===============================================================
kind           found from
=============  ===============================================================
fjord          a deep, narrow inlet between steep walls on ground the ice
               scoured (Sognefjord, Milford Sound)
sound          a narrow channel between two separate landmasses, smaller than
               the straits the world already names (Puget Sound, the Solent)
lagoon         shallow water almost enclosed by low land (Venice, Aveiro)
barrier        a run of low, sandy coast over a shallow shelf with modest
               tides, where barrier islands and a lagoon behind them form
               (the Outer Banks, Padre Island, the Frisian islands)
cay            a cluster of tiny, low islands on warm shallow banks (the
               Florida Keys, the Exumas)
atoll          a reef ring on a sunken hotspot volcano in warm water (Bikini,
               the Maldives)
=============  ===============================================================

Names are composed by the world's own tongues -- the tongue of the realm the
site lies in, else of the nearest realm, else the world's old tongue -- with an
English generic ("Mount Varkesh", "Heldrun Fjord", "The Ossa Cays").
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import zlib
from functools import cached_property
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

SCHEMA_VERSION = 1
#: Bump when any rule, count or name changes, so cached files are rebuilt.
RULES_VERSION = 5
CACHE_DIR = ".geosites-cache"
CACHE_FILE = "geosites.json"

FAMILIES = (
    ("volcano", "Volcanoes"),
    ("cave", "Caves and karst"),
    ("coast", "Coastal landforms"),
    ("spring", "Hot springs"),
    ("vent", "Sea-floor vents"),
    ("landmark", "Peaks, waterfalls and oases"),
)
FAMILY_LABELS = dict(FAMILIES)

#: id, family, label, colour, one-line description (hover text, <= 15 words)
KINDS = (
    ("stratovolcano", "volcano", "Stratovolcano", "#b8322a",
     "Steep composite cone of ash and lava above a subduction zone."),
    ("caldera", "volcano", "Caldera", "#8e3b8a",
     "Collapsed crater of a huge silicic eruption."),
    ("shield", "volcano", "Shield volcano", "#d9822b",
     "Broad dome of runny basalt over a mantle plume."),
    ("fissure", "volcano", "Fissure field", "#7a4a2a",
     "Lava welling from long cracks along a rift or ridge."),
    ("cinder", "volcano", "Cinder cone field", "#a5603b",
     "Clusters of small scoria cones on a rift shoulder."),
    ("geyser", "volcano", "Geyser field", "#c99a2e",
     "Hot springs and geysers over shallow magma."),
    ("seamount", "volcano", "Seamount", "#9fbde6",
     "A volcano that never reached, or sank below, the surface."),
    ("guyot", "volcano", "Guyot", "#c6d8ef",
     "Flat-topped seamount, planed by waves before it sank."),
    ("karst_cave", "cave", "Cave system", "#6d5f8f",
     "Passages dissolved in limestone by water sinking underground."),
    ("sinkholes", "cave", "Sinkhole field", "#3f8f6e",
     "Collapse pits and water-filled cenotes in flat limestone country."),
    ("lava_tube", "cave", "Lava tube", "#8a4f3a",
     "Tunnel left by a drained lava river on a volcano's flank."),
    ("fjord", "coast", "Fjord", "#2f6f8f",
     "Deep, narrow inlet cut by glaciers between steep walls."),
    ("sound", "coast", "Sound", "#3f87a6",
     "Narrow sea channel between two landmasses."),
    ("lagoon", "coast", "Lagoon", "#5fb3b0",
     "Shallow water almost cut off from the sea by low land."),
    ("barrier", "coast", "Barrier islands", "#c9a86a",
     "Sandy islands along a low coast, a lagoon behind them."),
    ("cay", "coast", "Cays", "#e0c27a",
     "Tiny low islands of reef sand on warm shallow banks."),
    ("atoll", "coast", "Atoll", "#4fb7a5",
     "Coral ring around the lagoon of a sunken volcano."),
    ("hot_spring", "spring", "Hot spring", "#de6aa6",
     "Ground water heated deep below, rising warm, hot or boiling."),
    ("vent_field", "vent", "Hydrothermal vents", "#f2775a",
     "Sea-floor chimneys gushing hot mineral water; life there needs no sunlight."),
    ("cold_seep", "vent", "Cold seep", "#9fd8c6",
     "Methane and brine seeping from the sea floor, feeding mussel and tube-worm beds."),
    ("peak", "landmark", "Mountain peak", "#886d58",
     "Local summit with over 200 m of relief within two grid cells; not topographic prominence."),
    ("waterfall", "landmark", "Waterfall candidate", "#50a9d1",
     "Routed river reach with over 1% gradient; individual falls cannot be resolved at world-grid scale."),
    ("oasis", "landmark", "Oasis candidate", "#5d9959",
     "Shallow groundwater in desert ground (aridity < 0.5); salinity and drinking-water quality are unknown."),
)
KIND_IDS = tuple(row[0] for row in KINDS)
KIND_FAMILY = {row[0]: row[1] for row in KINDS}
KIND_LABELS = {row[0]: row[2] for row in KINDS}
KIND_COLOURS = {row[0]: row[3] for row in KINDS}
KIND_NOTES = {row[0]: row[4] for row in KINDS}
VOLCANO_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "volcano")
CAVE_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "cave")
COAST_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "coast")
SPRING_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "spring")
VENT_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "vent")
LANDMARK_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "landmark")
#: The classes of the Volcanoes view: atolls are coastal landforms but sit
#: on a hotspot track, so the volcano view draws them too; hot springs and
#: sea-floor vents are the same heat reaching water. New kinds go on the
#: end, so the class values of the old ones never move.
VOLCANO_VIEW_KINDS = VOLCANO_KINDS + ("atoll",) + SPRING_KINDS + VENT_KINDS
STATUSES = ("active", "dormant", "extinct")
#: Hot springs by the temperature their water reaches the surface at.
SPRING_CLASSES = ("warm", "hot", "boiling")
#: Below this a vent's water is a white smoker's, at or above a black smoker's.
BLACK_SMOKER_C = 300

#: Saved fields the rules read. Only ``land`` and ``elevation`` are required.
FIELDS = (
    "land", "elevation", "boundary_type", "boundary_intensity", "bedrock_id",
    "surface_crust_age_myr", "igneous_province_intensity", "resource_geothermal",
    "continental_crust", "precip_annual", "temp_annual", "ice_fraction",
    "permafrost_fraction", "substrate_permeability", "depth_to_water_m",
    "glacial_erosion_m", "glacial_intensity", "coastal_tidal_range_m", "biome_id",
    "lake", "realm", "resource_hydrocarbons", "resource_evaporites",
    "is_river", "flow_receiver_a", "discharge_mean_m3s", "aridity", "salt_pan",
)
#: Files whose change can move or rename a site.
FINGERPRINT_FILES = (
    "world_data.npz", "world_config.json", "world_summary.json",
    "world_brief.json", "lexicon.json", "world_features.geojson",
)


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
    out = a.copy()
    for d in range(1, radius + 1):
        out = np.maximum(out, np.maximum(_shift(a, d, 0, -np.inf), _shift(a, -d, 0, -np.inf)))
    rows = out.copy()
    for d in range(1, radius + 1):
        out = np.maximum(out, np.maximum(np.roll(rows, d, axis=1), np.roll(rows, -d, axis=1)))
    return out


def _window_min(a: np.ndarray, radius: int) -> np.ndarray:
    return -_window_max(-a, radius)


def _window_mean(a: np.ndarray, radius: int) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64)
    total = np.zeros_like(a)
    count = np.zeros_like(a)
    ones = np.ones_like(a)
    for dr in range(-radius, radius + 1):
        shifted = _shift(a, dr, 0, 0.0)
        valid = _shift(ones, dr, 0, 0.0)
        for dc in range(-radius, radius + 1):
            total += np.roll(shifted, dc, axis=1)
            count += np.roll(valid, dc, axis=1)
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
    run_rows, starts, ends = [], [], []
    for r in range(rows):
        s = np.flatnonzero(edges[r] == 1)
        e = np.flatnonzero(edges[r] == -1)
        run_rows.extend([r] * len(s))
        starts.extend(s.tolist())
        ends.extend(e.tolist())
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


def _pick(ground: _Ground, score: np.ndarray, eligible: np.ndarray, count: int,
          spacing_km: float, rng: np.random.Generator,
          taken: Optional[List[np.ndarray]] = None, taken_km: float = 0.0) -> List[Tuple[int, int, float]]:
    """The best-scoring eligible cells, at least ``spacing_km`` apart, with a
    little seeded jitter so ties do not line up on the grid."""
    if count <= 0 or not eligible.any():
        return []
    flat = np.flatnonzero(eligible.reshape(-1))
    s = score.reshape(-1)[flat]
    jitter = 0.85 + 0.3 * rng.random(flat.size)
    order = flat[np.argsort(-(s * jitter), kind="stable")][:20000]
    xyz = ground.grid.xyz.reshape(-1, 3)
    min_dot = math.cos(spacing_km / ground.radius_km)
    taken_dot = math.cos(taken_km / ground.radius_km) if taken_km > 0 else 2.0
    held = np.zeros((0, 3))
    others = np.asarray(taken, dtype=float).reshape(-1, 3) if taken else np.zeros((0, 3))
    out = []
    for index in order:
        v = xyz[index]
        if held.shape[0] and float(np.max(held @ v)) > min_dot:
            continue
        if others.shape[0] and float(np.max(others @ v)) > taken_dot:
            continue
        held = np.vstack([held, v])
        r, c = divmod(int(index), ground.cols)
        out.append((r, c, float(score[r, c])))
        if len(out) >= count:
            break
    return out


def _unitv(lat: float, lon: float) -> np.ndarray:
    a, b = math.radians(lat), math.radians(lon)
    return np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])


def _record(ground: _Ground, kind: str, r: int, c: int, **extra: Any) -> Dict[str, Any]:
    lat, lon = ground.latlon(r, c)
    row = {"kind": kind, "family": KIND_FAMILY[kind], "row": int(r), "col": int(c),
           "lat": round(lat, 4), "lon": round(lon, 4),
           "elevation_m": int(round(float(ground.elevation[r, c])))}
    row.update(extra)
    return row


def _rank_status(rows: List[Dict[str, Any]], activity: Sequence[float],
                 rng: np.random.Generator, shares=(0.35, 0.3)) -> None:
    """Active, dormant and extinct by rank of activity within one setting, so
    every arc world has some of each and the busiest boundaries hold the live
    ones; ground with almost no activity left is extinct whatever its rank."""
    if not rows:
        return
    keyed = sorted(range(len(rows)), key=lambda k: -(activity[k] * (0.9 + 0.2 * rng.random())))
    n = len(rows)
    for rank, k in enumerate(keyed):
        if activity[k] < 0.12:
            status = "extinct"
        elif rank < round(shares[0] * n):
            status = "active"
        elif rank < round((shares[0] + shares[1]) * n):
            status = "dormant"
        else:
            status = "extinct"
        rows[k]["status"] = status


def _hotspot_volcanoes(g: _Ground, plumes: Sequence[Mapping[str, Any]], seed: int
                       ) -> List[Dict[str, Any]]:
    """Each plume's chain read against the relief it built: a shield where the
    edifice stands above the sea (a caldera where the plume sits under a
    continent), a seamount, guyot or atoll where it does not."""
    out: List[Dict[str, Any]] = []
    for plume in plumes or []:
        chain = list(plume.get("chain") or [])
        seen = set()
        for k, link in enumerate(chain):
            try:
                lat, lon = float(link["lat"]), float(link["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            r, c = g.snap_peak(*g.cell(lat, lon), radius=1)
            if (r, c) in seen:
                continue
            seen.add((r, c))
            raw_age = link.get("age_myr")
            age = float(raw_age) if isinstance(raw_age, (int, float)) \
                else 20.0 * float(link.get("age_fraction") or 0.0)
            z = float(g.elevation[r, c])
            tropical = abs(lat) <= 28.0 or float(g.temp[r, c]) >= 20.0
            if k == 0 or age <= 0.4:
                status = "active"
            elif age <= 3.0:
                status = "dormant"
            else:
                status = "extinct"
            common = {"plume": plume.get("id"), "age_myr": round(age, 1), "chain_index": k}
            on_continent = g.land[r, c] and bool(g.continental[r, c]) and g.d_sea[r, c] > 150.0
            if on_continent and k not in (0, 2):
                # Thick crust buries the older centres under later lava, as on
                # the Snake River Plain: the live caldera and one before it.
                continue
            if on_continent:
                out.append(_record(g, "caldera", r, c, status=status, setting="continental_plume",
                                   reason=("A mantle plume under a continent: a supervolcano's caldera"
                                           if k == 0 else
                                           f"An older caldera on the plume's track, about {age:.0f} "
                                           "million years old"), **common))
            elif g.land[r, c]:
                out.append(_record(g, "shield", r, c, status=status, setting="hotspot",
                                   reason=("Standing over a mantle plume today" if k == 0 else
                                           "Built over a mantle plume; the plate has carried it "
                                           f"about {age:.1f} million years away"), **common))
            elif tropical and z > -150.0 and k > 0:
                out.append(_record(g, "atoll", r, c, status="extinct", setting="hotspot",
                                   reason=(f"A hotspot volcano about {age:.1f} million years old, sunk "
                                           "below warm water while its reef kept growing"), **common))
            elif k > 0 and age >= 4.0 and -2600.0 < z <= -150.0:
                out.append(_record(g, "guyot", r, c, status="extinct", setting="hotspot",
                                   reason=(f"A hotspot island about {age:.1f} million years old, planed "
                                           "flat by the waves and then carried down"), **common))
            elif z > -4500.0:
                out.append(_record(g, "seamount", r, c, status=status if k == 0 else "extinct",
                                   setting="hotspot",
                                   reason=("Rising over a mantle plume, still below the sea" if k == 0 else
                                           f"A hotspot volcano about {age:.1f} million years old, "
                                           "under the sea"), **common))
    return out


def _isolated(g: _Ground, r: int, c: int, radius: int, drop_m: float) -> Tuple[int, float]:
    """How many cells within ``radius`` stand within ``drop_m`` of this one,
    and how far it rises above their mean: a lone edifice has few of the first
    and much of the second; a shelf edge or a ridge has many."""
    rows_ = range(max(r - radius, 0), min(r + radius + 1, g.rows))
    cols_ = [(c + d) % g.cols for d in range(-radius, radius + 1)]
    window = g.elevation[np.ix_(list(rows_), cols_)]
    z = float(g.elevation[r, c])
    return int((window > z - drop_m).sum()), z - float(window.mean())


def _detected_hotspots(g: _Ground, seed: int) -> List[Dict[str, Any]]:
    """Hotspot volcanoes of a world built before the plumes were saved: lone
    edifices on ocean crust away from ridges and arcs, and volcanic rock
    standing alone far from any arc on land."""
    rng = _rng(seed, "hotspot-detect")
    radius = max(3, int(round(150.0 / g.cell_km)))
    volcanic = g.rock.get("volcanic_arc", np.zeros(g.shape, bool))
    candidates = g.peak3 & (g.d_ridge > 260.0) & (g.d_arc > 350.0) & (
        (~g.continental & (g.elevation > -3400.0)) | (g.ground & volcanic))
    picks = []
    for r, c in np.argwhere(candidates):
        crowd, rise = _isolated(g, int(r), int(c), radius, 1500.0)
        limit = 0.12 * (2 * radius + 1) ** 2
        if crowd <= limit and rise >= (1800.0 if not g.land[r, c] else 1000.0):
            picks.append((rise, int(r), int(c)))
    if not picks:
        return []
    picks.sort(key=lambda t: (-t[0], t[1], t[2]))
    score = np.zeros(g.shape)
    eligible = np.zeros(g.shape, dtype=bool)
    for rise, r, c in picks:
        score[r, c] = rise
        eligible[r, c] = True
    land_mkm2 = float(g.area[g.land].sum()) / 1e6
    count = int(np.clip(round(4 + 0.25 * land_mkm2), 3, 24))
    chosen = _pick(g, score, eligible, count, 200.0, rng)
    out = []
    island_rows, island_activity = [], []
    for r, c, rise in chosen:
        z = float(g.elevation[r, c])
        lat = float(g.lat_c[r])
        tropical = abs(lat) <= 28.0 or float(g.temp[r, c]) >= 20.0
        if g.land[r, c]:
            row = _record(g, "shield", r, c, status="extinct", setting="hotspot",
                          reason="A lone volcanic high far from any plate boundary: a hotspot volcano")
            island_rows.append(row)
            island_activity.append(min(rise / 4000.0, 1.0))
        elif tropical and z > -150.0:
            row = _record(g, "atoll", r, c, status="extinct", setting="hotspot",
                          reason="A sunken volcano in warm water, ringed by reef")
        elif -2200.0 < z <= -150.0:
            row = _record(g, "guyot", r, c, status="extinct", setting="hotspot",
                          reason="A flat-topped volcano under the sea, far from any boundary")
        else:
            row = _record(g, "seamount", r, c, status="extinct", setting="hotspot",
                          reason="A lone volcano on the ocean floor")
        out.append(row)
    # The tallest island shields are the youngest; without the plume's own
    # track that is the best reading of which still erupt.
    _rank_status(island_rows, island_activity, rng, shares=(0.25, 0.3))
    return out


def _arc_volcanoes(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    rng = _rng(seed, "arc")
    front = smoothstep(420.0, 160.0, g.d_arc) * smoothstep(25.0, 80.0, g.d_arc)
    raised = smoothstep(-600.0, 1200.0, g.elevation)
    volcanic = g.rock.get("volcanic_arc", np.zeros(g.shape, bool)).astype(float)
    score = front * raised * (0.75 + 0.25 * volcanic)
    eligible = (front > 0.25) & g.peak2 & (g.elevation > -250.0) & ~g.lake
    arc_km = float(g._arc_mask.sum()) * g.cell_km
    count = int(np.clip(round(arc_km / 380.0), 0, 45))
    picked = _pick(g, score, eligible, count, 200.0, rng, taken, 150.0)
    out: List[Dict[str, Any]] = []
    activity: List[float] = []
    young = smoothstep(1400.0, 320.0, g.age)
    for r, c, _s in picked:
        convergence = float(np.clip(g.arc_intensity[r, c] / g.bint_top, 0.0, 1.0))
        on_sea_crust = not bool(g.continental[r, c])
        youth = 1.0 if on_sea_crust else float(young[r, c])
        activity.append(0.65 * convergence + 0.35 * youth)
        reason = ("A volcanic island above an ocean plate sinking under another" if on_sea_crust else
                  "On the volcanic front above an ocean plate sinking under the continent")
        out.append(_record(g, "stratovolcano", r, c, status="extinct",
                           setting="island_arc" if on_sea_crust else "continental_arc",
                           reason=reason, convergence=round(convergence, 2)))
    _rank_status(out, activity, rng)
    # Calderas: the largest silicic centres sit on thick continental crust,
    # high on the arc. About one in eight continental arc volcanoes.
    # On a high plateau rather than the tallest summit: a caldera is a cone
    # that fell in, so the arc's highest peaks are the ones that did not.
    def plateau(row):
        z = float(row["elevation_m"])
        return float(smoothstep(800.0, 2000.0, z) * smoothstep(6500.0, 4000.0, z))
    continental = [row for row in out if row["setting"] == "continental_arc"
                   and plateau(row) > 0.2 and g.ice[row["row"], row["col"]] < 0.5]
    continental.sort(key=lambda row: (-(plateau(row) + row["convergence"]), row["row"], row["col"]))
    for row in continental[:len(continental) // 8]:
        row["kind"] = "caldera"
        row["reason"] = ("A great silicic centre on thick continental crust above a subduction zone, "
                         "fallen in on itself")
    # Relict arcs: old arc rock with no trench left beside it.
    relict = g.peak3 & g.ground & g.rock.get("volcanic_arc", np.zeros(g.shape, bool)) \
        & (g.d_arc > 450.0) & (g.d_rift > 250.0) & (g.elevation > 900.0)
    taken2 = taken + [_unitv(row["lat"], row["lon"]) for row in out]
    rel_count = int(np.clip(round(count / 8), 0, 6))
    for r, c, _s in _pick(g, g.elevation / 6000.0, relict, rel_count, 350.0, rng, taken2, 250.0):
        out.append(_record(g, "stratovolcano", r, c, status="extinct", setting="relict_arc",
                           reason="Old arc rock with no subduction zone left beside it: long extinct",
                           convergence=0.0))
    return out


def _rift_volcanoes(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    rng = _rng(seed, "rift")
    out: List[Dict[str, Any]] = []
    basalt = g.rock.get("rift_basalt", np.zeros(g.shape, bool))
    # A spreading ridge that comes ashore (Iceland, Afar): fissure fields.
    ridge_land = g.ground & (g.d_ridge < 140.0)
    ridge_count = int(np.clip(round(float(g.area[ridge_land].sum()) / 80000.0), 0, 5))
    for r, c, _s in _pick(g, smoothstep(160.0, 0.0, g.d_ridge), ridge_land, ridge_count, 300.0,
                          rng, taken, 150.0):
        out.append(_record(g, "fissure", r, c, status="active", setting="ridge",
                           reason="Where a spreading ridge comes ashore, lava wells from open fissures"))
    taken = taken + [_unitv(row["lat"], row["lon"]) for row in out]
    rift_zone = g.ground & (g.d_rift < 220.0) & ~ridge_land
    activity = np.clip(g.rift_intensity / g.bint_top, 0.0, 1.0)
    score = smoothstep(240.0, 20.0, g.d_rift) * (0.6 + 0.4 * basalt) * (0.5 + 0.5 * activity)
    rift_km = float(g._rift_mask.sum()) * g.cell_km
    count = int(np.clip(round(rift_km / 900.0), 0, 12))
    rift_rows: List[Dict[str, Any]] = []
    rift_activity: List[float] = []
    for r, c, _s in _pick(g, score, rift_zone & (score > 0.2), count, 300.0, rng, taken, 180.0):
        floor = g.d_rift[r, c] < 70.0
        kind = "fissure" if floor else "cinder"
        reason = ("Lava from fissures along the floor of a continental rift" if floor else
                  "Scoria cones on the shoulder of a continental rift")
        rift_rows.append(_record(g, kind, r, c, status="extinct", setting="rift", reason=reason))
        rift_activity.append(0.3 + 0.7 * float(activity[r, c]))
    _rank_status(rift_rows, rift_activity, rng, shares=(0.3, 0.35))
    out.extend(rift_rows)
    # Flood basalt: the feeders of each trap province, long extinct.
    traps = g.ground & (np.maximum(g.igneous, 0.0) > 0.35)
    if traps.any():
        labels, n = _components(traps)
        provinces = []
        for cells in _component_cells(labels, n):
            if cells.shape[0] < 6:
                continue
            values = g.igneous[cells[:, 0], cells[:, 1]]
            r, c = cells[int(np.argmax(values))]
            provinces.append((float(g.area[cells[:, 0], cells[:, 1]].sum()), int(r), int(c)))
        provinces.sort(reverse=True)
        for _area, r, c in provinces[:4]:
            out.append(_record(g, "fissure", r, c, status="extinct", setting="flood_basalt",
                               reason="The feeder fissures of a flood-basalt province, cold for ages"))
    return out


def _geysers(g: _Ground, seed: int, live: Sequence[Mapping[str, Any]],
             taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    rng = _rng(seed, "geyser")
    live_v = np.asarray([_unitv(row["lat"], row["lon"]) for row in live
                         if row.get("status") in ("active", "dormant") and row["elevation_m"] > -50],
                        dtype=float).reshape(-1, 3)
    hot = g.ground & (g.ice < 0.4)
    if not live_v.shape[0] or not hot.any():
        return []
    xyz = g.grid.xyz.reshape(-1, 3)
    flat = np.flatnonzero(hot.reshape(-1))
    best = np.max(xyz[flat] @ live_v.T, axis=1)
    near = np.zeros(g.shape)
    near.reshape(-1)[flat] = smoothstep(math.cos(260.0 / g.radius_km), math.cos(40.0 / g.radius_km), best)
    score = g.geothermal * near
    threshold = max(0.45, float(np.quantile(g.geothermal[g.ground], 0.97)))
    eligible = hot & (g.geothermal >= threshold) & (near > 0.2)
    land_mkm2 = float(g.area[g.land].sum()) / 1e6
    count = int(np.clip(round(1 + 0.08 * land_mkm2), 1, 6))
    out = []
    for r, c, _s in _pick(g, score, eligible, count, 500.0, rng, taken, 30.0):
        out.append(_record(g, "geyser", r, c, status="active", setting="geothermal",
                           reason="The hottest ground beside a live volcano: geysers, fumaroles and hot springs"))
    return out


def volcanoes(g: _Ground, seed: int, plumes: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    hot = _hotspot_volcanoes(g, plumes, seed) if plumes else _detected_hotspots(g, seed)
    taken = [_unitv(row["lat"], row["lon"]) for row in hot]
    arc = _arc_volcanoes(g, seed, taken)
    taken += [_unitv(row["lat"], row["lon"]) for row in arc]
    rift = _rift_volcanoes(g, seed, taken)
    taken += [_unitv(row["lat"], row["lon"]) for row in rift]
    geysers = _geysers(g, seed, hot + arc + rift, taken)
    return hot + arc + rift + geysers


# ---------------------------------------------------------------------------
# Hot springs and sea-floor vents
# ---------------------------------------------------------------------------
#
# Read after every other site and placed clear of them, so adding them moved
# no volcano, cave or coast and renamed none.

#: Why a hot spring is where it is, by the setting that heats it.
_SPRING_REASONS = {
    "volcanic": "Ground water heated by the magma under a live volcano",
    "rift": "Water rising hot along the faults of a continental rift",
    "fault": "Water circulating deep along a young fault and rising hot",
    "range_front": "Rain sinks kilometres into the mountains and rises warm at their foot",
    "young_crust": "Hot, young crust close below heats the ground water",
}
_SPRING_SETTINGS = tuple(_SPRING_REASONS)


def _boiling_c(elevation_m: float) -> float:
    """Water boils about a degree cooler for every 300 m of height."""
    return 100.0 - max(float(elevation_m), 0.0) / 300.0


def spring_class(temperature_c: float, elevation_m: float = 0.0) -> str:
    """Warm below 40 C, boiling within 5 C of the boiling point, else hot."""
    if temperature_c >= _boiling_c(elevation_m) - 5.0:
        return "boiling"
    return "hot" if temperature_c >= 40.0 else "warm"


def _spring_heat(g: _Ground, volcano_rows: Sequence[Mapping[str, Any]]) -> Dict[str, np.ndarray]:
    """How much each setting heats the ground water of every cell, 0..1."""
    zero = np.zeros(g.shape)
    terms: Dict[str, np.ndarray] = {}
    live = [(row, 1.0 if row.get("status") == "active" else 0.65) for row in volcano_rows
            if row.get("status") in ("active", "dormant") and row["elevation_m"] > 0
            and row["kind"] != "geyser"]
    near = zero.copy()
    if live and g.ground.any():
        xyz = g.grid.xyz.reshape(-1, 3)
        flat = np.flatnonzero(g.ground.reshape(-1))
        reach = np.zeros(flat.size)
        lo, hi = math.cos(170.0 / g.radius_km), math.cos(25.0 / g.radius_km)
        for row, weight in live:
            dot = xyz[flat] @ _unitv(row["lat"], row["lon"])
            reach = np.maximum(reach, weight * smoothstep(lo, hi, dot))
        near.reshape(-1)[flat] = reach
    terms["volcanic"] = near * (0.7 + 0.3 * np.clip(g.geothermal / 0.8, 0.0, 1.0))
    rift_activity = np.clip(g.rift_intensity / g.bint_top, 0.0, 1.0)
    terms["rift"] = 0.8 * smoothstep(190.0, 15.0, g.d_rift) * (0.4 + 0.6 * rift_activity) \
        * smoothstep(60.0, 160.0, g.d_ridge)
    fault_activity = np.clip(_window_max(np.where(g._fault_mask, g.bint, 0.0),
                                         max(2, int(round(150.0 / g.cell_km)))) / g.bint_top, 0.0, 1.0)
    terms["fault"] = 0.62 * smoothstep(160.0, 10.0, g.d_fault) * (0.5 + 0.5 * fault_activity)
    # Deep circulation: high ground within a hundred kilometres, the foot of it
    # low, and rain enough to feed the water down.
    reach = max(2, int(round(100.0 / g.cell_km)))
    rise = _window_max(np.where(g.land, g.elevation, -1e4), reach) - g.elevation
    terms["range_front"] = 0.5 * smoothstep(900.0, 2400.0, rise) * smoothstep(1600.0, 400.0, g.elevation) \
        * smoothstep(350.0, 1100.0, g.precip)
    terms["young_crust"] = 0.62 * smoothstep(0.25, 0.7, g.geothermal) * smoothstep(450.0, 80.0, g.age)
    usable = g.ground & (g.ice < 0.6)
    return {key: np.where(usable, value, 0.0) for key, value in terms.items()}


def hot_springs(g: _Ground, seed: int, volcano_rows: Sequence[Mapping[str, Any]],
                taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Hot springs, volcanic and not: each setting gets its share of the
    world's springs first, so a rift or a range front with no volcano near it
    still has its own, then the hottest ground left takes the rest."""
    rng = _rng(seed, "hot-springs")
    terms = _spring_heat(g, volcano_rows)
    stack = np.stack([terms[key] for key in _SPRING_SETTINGS])
    heat = stack.max(axis=0)
    setting = stack.argmax(axis=0)
    land_mkm2 = float(g.area[g.land].sum()) / 1e6
    count = int(np.clip(round(2 + 0.1 * land_mkm2), 2, 14))
    share = {"volcanic": 0.3, "rift": 0.2, "fault": 0.15, "range_front": 0.2, "young_crust": 0.15}
    eligible = [(setting == k) & (heat >= 0.3) for k in range(len(_SPRING_SETTINGS))]
    active = [k for k, cells in enumerate(eligible) if cells.any()]
    count = max(count, len(active))
    budgets = {k: 1 for k in active}
    if active:
        remaining = count - len(active)
        total_share = sum(share[_SPRING_SETTINGS[k]] for k in active)
        quotas = {k: remaining * share[_SPRING_SETTINGS[k]] / total_share for k in active}
        budgets = {k: 1 + int(quotas[k]) for k in active}
        leftovers = count - sum(budgets.values())
        for k in sorted(active, key=lambda k: (-(quotas[k] % 1), k))[:leftovers]:
            budgets[k] += 1
    picks: List[Tuple[int, int, float]] = []
    held = list(taken)
    for k, key in enumerate(_SPRING_SETTINGS):
        got = _pick(g, heat, eligible[k], budgets.get(k, 0), 320.0, rng,
                    held + [_unitv(*g.latlon(r, c)) for r, c, _s in picks], 90.0)
        picks.extend(got)
    if len(picks) < count:
        more = _pick(g, heat, heat >= 0.3, count - len(picks), 320.0, rng,
                     held + [_unitv(*g.latlon(r, c)) for r, c, _s in picks], 90.0)
        picks.extend(more)
    out = []
    for r, c, h in picks[:count]:
        key = _SPRING_SETTINGS[int(setting[r, c])]
        z = float(g.elevation[r, c])
        air = float(g.temp[r, c])
        # Deeper heat, hotter water: a range-front spring comes up warm, one
        # beside a live volcano at the boil.
        temperature = min(air + 4.0 + 100.0 * h ** 1.5, _boiling_c(z))
        temperature = int(round(temperature))
        row = _record(g, "hot_spring", r, c, setting=key, temperature_c=temperature,
                      temperature_class=spring_class(temperature, z), heat=round(float(h), 2),
                      reason=_SPRING_REASONS[key])
        out.append(row)
    return out


#: Why a vent field is where it is.
_VENT_REASONS = {
    "ridge": "On a spreading ridge, where sea water meets new crust and comes back scalding",
    "back_arc": "In a basin pulling apart behind an island arc",
    "submarine_arc": "On a volcano of the island arc that stays below the sea",
    "seamount": "On a live seamount over a mantle plume",
    "passive_margin": "Methane and brine from buried oil and salt, seeping out on a quiet margin",
}


def _rank01(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Each cell's value as its rank among the masked cells, 0..1: the
    boundary intensities bunch near their top, so a fast ridge and a slow
    one would otherwise read alike."""
    out = np.zeros(values.shape)
    pool = np.sort(values[mask])
    if pool.size:
        out = np.searchsorted(pool, values, side="right") / float(pool.size)
    return np.clip(out, 0.0, 1.0)


def _vent_type(temperature_c: float) -> str:
    return "black smokers" if temperature_c >= BLACK_SMOKER_C else "white smokers"


def sea_vents(g: _Ground, seed: int, volcano_rows: Sequence[Mapping[str, Any]],
              taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Hydrothermal vent fields on spreading ridges, in back-arc basins and
    on submarine arc volcanoes and live seamounts; cold seeps where a quiet
    margin's oil and salt run out under the sea."""
    rng = _rng(seed, "sea-vents")
    out: List[Dict[str, Any]] = []
    sea = g.sea & (g.elevation < -200.0)
    held = list(taken)

    def take(rows):
        held.extend(_unitv(row["lat"], row["lon"]) for row in rows)

    # Spreading ridges: the axis, at the depth a ridge crest stands.
    spreading = _rank01(_window_max(np.where(g._ridge_mask, g.bint, 0.0), 2), g._ridge_mask)
    axis = sea & (g.d_ridge < 45.0) & (g.elevation > -4300.0) & (g.elevation < -1200.0)
    ridge_km = float(g._ridge_mask.sum()) * g.cell_km
    ridge_count = int(np.clip(round(ridge_km / 9000.0), 1, 8)) if axis.any() else 0
    ridge_rows = []
    for r, c, s in _pick(g, 0.3 + spreading, axis, ridge_count, 900.0, rng, held, 120.0):
        activity = float(spreading[r, c])
        temperature = int(round(270.0 + 130.0 * activity))
        ridge_rows.append(_record(g, "vent_field", r, c, setting="ridge", temperature_c=temperature,
                                  vent_type=_vent_type(temperature), reason=_VENT_REASONS["ridge"]))
    out.extend(ridge_rows)
    take(ridge_rows)

    # Back-arc basins: deep sea further from the trench than an island arc's
    # volcanoes and on their side of it -- nearer the volcano than the trench
    # is far.
    island = [row for row in volcano_rows if row.get("setting") == "island_arc"]
    if island:
        xyz = g.grid.xyz.reshape(-1, 3)
        band = sea & (g.d_arc > 150.0) & (g.d_arc < 700.0) & (g.elevation < -1000.0) \
            & (g.elevation > -4800.0) & (g.d_ridge > 200.0)
        flat = np.flatnonzero(band.reshape(-1))
        behind = np.zeros(flat.size, dtype=bool)
        d_cell = g.d_arc.reshape(-1)[flat]
        for row in island:
            v = _unitv(row["lat"], row["lon"])
            dist = np.arccos(np.clip(xyz[flat] @ v, -1.0, 1.0)) * g.radius_km
            d_v = float(g.d_arc[row["row"], row["col"]])
            behind |= (dist < 500.0) & (dist + 0.5 * d_v < d_cell)
        mask = np.zeros(g.shape, dtype=bool)
        mask.reshape(-1)[flat[behind]] = True
        arc_activity = _rank01(g.arc_intensity, g._arc_mask)
        count = int(np.clip(math.ceil(len(island) / 6.0), 0, 5))
        rows_ = []
        for r, c, s in _pick(g, 0.3 + arc_activity, mask, count, 600.0, rng, held, 150.0):
            temperature = int(round(240.0 + 120.0 * float(arc_activity[r, c])))
            rows_.append(_record(g, "vent_field", r, c, setting="back_arc", temperature_c=temperature,
                                 vent_type=_vent_type(temperature), reason=_VENT_REASONS["back_arc"]))
        out.extend(rows_)
        take(rows_)

    # Submarine arc volcanoes: summits of the volcanic front under the sea.
    front = smoothstep(420.0, 160.0, g.d_arc) * smoothstep(25.0, 80.0, g.d_arc)
    summits = sea & ~g.continental & (front > 0.35) & g.peak2 & (g.elevation > -2600.0)
    arc_activity = _rank01(g.arc_intensity, g._arc_mask)
    count = int(np.clip(round(float(g._arc_mask.sum()) * g.cell_km / 4000.0), 0, 6))
    rows_ = []
    for r, c, s in _pick(g, front * (0.4 + arc_activity), summits, count, 500.0, rng, held, 110.0):
        temperature = int(round(180.0 + 160.0 * float(arc_activity[r, c])))
        rows_.append(_record(g, "vent_field", r, c, setting="submarine_arc", temperature_c=temperature,
                             vent_type=_vent_type(temperature), reason=_VENT_REASONS["submarine_arc"]))
    # A live seamount over a plume (Loihi) vents too.
    for row in volcano_rows:
        if row["kind"] == "seamount" and row.get("status") == "active":
            temperature = 200
            rows_.append(_record(g, "vent_field", row["row"], row["col"], setting="seamount",
                                 temperature_c=temperature, vent_type=_vent_type(temperature),
                                 host=row.get("id"), reason=_VENT_REASONS["seamount"]))
    out.extend(rows_)
    take(rows_)

    # Cold seeps: the continental slope of a margin far from any boundary,
    # below a coast whose basins hold oil or salt.
    reach = max(2, int(round(250.0 / g.cell_km)))
    source = _window_max(np.where(g.land, np.maximum(g.hydrocarbons, 0.8 * g.evaporites), 0.0), reach)
    quiet = (g.d_arc > 700.0) & (g.d_ridge > 500.0) & (g.d_rift > 400.0) & (g.d_fault > 400.0)
    near_land = _dilate(g.land, max(1, int(round(300.0 / g.cell_km))))
    slope = sea & (g.elevation < -400.0) & (g.elevation > -3200.0) & near_land & quiet
    score = source * smoothstep(-3600.0, -1200.0, g.elevation)
    count = int(np.clip(round(float(g.area[slope & (source >= 0.35)].sum()) / 250000.0), 0, 6))
    rows_ = []
    for r, c, s in _pick(g, score, slope & (source >= 0.35), count, 700.0, rng, held, 150.0):
        rows_.append(_record(g, "cold_seep", r, c, setting="passive_margin",
                             temperature_c=int(round(max(2.0, min(float(g.temp[r, c]), 4.0)))),
                             vent_type="cold seep", reason=_VENT_REASONS["passive_margin"]))
    out.extend(rows_)
    return out


# ---------------------------------------------------------------------------
# Karst and caves
# ---------------------------------------------------------------------------

def karst_fields(fields: Mapping[str, Any], *, radius_km: float = 6100.0,
                 ground: Optional[_Ground] = None) -> Dict[str, np.ndarray]:
    """``sinkhole_potential`` and ``cave_potential``, 0..1 over the land."""
    g = ground or _Ground(fields, radius_km=radius_km)
    none = np.zeros(g.shape, bool)
    platform = g.rock.get("carbonate_platform", none)
    basin = g.rock.get("sedimentary_basin", none)
    carbonate = platform.astype(float)
    # Sedimentary basins carry limestone among their shales and sands, and a
    # young mountain belt beside a platform or basin has folded its limestone
    # up into the light (the Dinaric karst, the Picos de Europa, the Zagros).
    carbonate = np.maximum(carbonate, 0.35 * basin)
    folded = g.rock.get("young_orogen", none) & _dilate(platform | basin,
                                                       max(1, int(round(300.0 / g.cell_km))))
    carbonate = np.maximum(carbonate, 0.6 * folded)
    wet = smoothstep(250.0, 1600.0, g.precip)
    warm = 0.55 + 0.45 * smoothstep(-2.0, 24.0, g.temp)
    frozen = 1.0 - 0.9 * np.maximum(g.permafrost, g.ice)
    perm = smoothstep(0.08, 0.42, g.permeability)
    soluble = carbonate * wet * warm * frozen * (0.4 + 0.6 * perm) * g.ground
    relief = _window_max(g.elevation, 2) - _window_min(np.where(g.land, g.elevation, 0.0), 2)
    flat = smoothstep(450.0, 60.0, relief)
    shallow = smoothstep(120.0, 8.0, g.water_depth)
    low = smoothstep(500.0, 40.0, g.elevation)
    sinkhole = soluble * flat * (0.45 + 0.55 * shallow) * (0.5 + 0.5 * low)
    vadose = smoothstep(15.0, 250.0, g.water_depth)
    steep = smoothstep(120.0, 1100.0, relief)
    cave = soluble * (0.3 + 0.7 * steep) * (0.4 + 0.6 * vadose)
    return {"sinkhole_potential": np.clip(sinkhole, 0.0, 1.0).astype(np.float32),
            "cave_potential": np.clip(cave, 0.0, 1.0).astype(np.float32)}


def caves(g: _Ground, seed: int, volcano_rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    rng = _rng(seed, "caves")
    karst = karst_fields({}, ground=g)
    cave = karst["cave_potential"].astype(float)
    sink = karst["sinkhole_potential"].astype(float)
    out: List[Dict[str, Any]] = []
    land_mkm2 = float(g.area[g.land].sum()) / 1e6
    karst_km2 = float(g.area[cave > 0.25].sum())
    # Grows with the square root of the karst: a world with ten times the
    # limestone has more great caves, not ten times as many.
    count = int(np.clip(round(math.sqrt(karst_km2 / 20000.0)), 0, 12)) if cave.max() >= 0.3 else 0
    best = float(cave.max())
    for r, c, s in _pick(g, cave, g.ground & (cave >= max(0.25, 0.5 * best)), count, 420.0, rng):
        draw = rng.random(2)
        length = int(round(8.0 + 640.0 * (s ** 2.2) * (0.35 + 0.65 * draw[0])))
        depth = int(round(min(2200.0, 80.0 + float(g.water_depth[r, c]) * (0.8 + 1.4 * draw[1])
                                + 900.0 * s)))
        out.append(_record(g, "karst_cave", r, c, setting="karst", potential=round(s, 2),
                           length_km=length, depth_m=depth,
                           reason="Wet limestone above a deep water table: rain has cut caves through it"))
    taken = [_unitv(row["lat"], row["lon"]) for row in out]
    sbest = float(sink.max())
    s_count = int(np.clip(round(float(g.area[sink > 0.25].sum()) / 1500000.0), 0, 8)) if sbest >= 0.3 else 0
    for r, c, s in _pick(g, sink, g.ground & (sink >= max(0.3, 0.55 * sbest)), s_count, 500.0, rng,
                         taken, 150.0):
        out.append(_record(g, "sinkholes", r, c, setting="karst", potential=round(s, 2),
                           reason="Flat, wet limestone with water close below: the roof falls into sinkholes"))
    # Lava tubes: on the flanks of young basaltic volcanoes above the sea.
    hosts = [row for row in volcano_rows if row["kind"] in ("shield", "fissure")
             and row.get("status") in ("active", "dormant") and row["elevation_m"] > 0]
    hosts.sort(key=lambda row: (row["kind"], row["row"], row["col"]))
    picked = 0
    for row in hosts:
        if picked >= 6 or rng.random() > 0.55:
            continue
        r, c = row["row"], row["col"]
        out.append(_record(g, "lava_tube", r, c, setting="basalt", host=row.get("id"),
                           length_km=int(round(2 + 60 * rng.random() ** 2)),
                           reason="A drained lava river on the flank of a young basalt volcano"))
        picked += 1
    return out


# ---------------------------------------------------------------------------
# Coastal landforms
# ---------------------------------------------------------------------------

def coastal_landforms(g: _Ground, seed: int, atolls: Sequence[Mapping[str, Any]],
                      named_waters: Sequence[Tuple[int, int]]) -> List[Dict[str, Any]]:
    """Fjords, sounds, lagoons, barrier coasts and cays, read from the shape
    of the shore, the depth of the water and the ground behind it.

    Only the sea counts: water in a basin smaller than an inland sea (the
    worldbook's 90,000 km2) is a lake whatever its level. A shore broken into
    a scatter of specks -- a fringe of one-cell islands -- is left alone: at
    the grid's scale that is noise, and a named lagoon in it would be too.
    """
    out: List[Dict[str, Any]] = []
    rows, cols = g.shape
    water_labels, water_n = _components(g.sea)
    ocean = np.zeros(g.shape, dtype=bool)
    for cells in _component_cells(water_labels, water_n):
        if float(g.area[cells[:, 0], cells[:, 1]].sum()) >= 90000.0:
            ocean[cells[:, 0], cells[:, 1]] = True
    if not ocean.any():
        return out
    solid = ~ocean                                  # land, lakes and ponds
    land_f1 = _window_mean(solid.astype(float), 1)
    land_f2 = _window_mean(solid.astype(float), 2)
    land_f3 = _window_mean(solid.astype(float), 3)
    coast = solid & _dilate(ocean, 1)
    shore = ocean & _dilate(solid, 1)
    speckle = _window_mean((coast | shore).astype(float), 3)
    open_water = ocean & (land_f3 <= 0.3)
    # Steps along the water from open sea: how far an inlet reaches inland.
    reach = np.full(g.shape, 99, dtype=np.int16)
    reach[open_water] = 0
    frontier = open_water
    for step in range(1, 12):
        frontier = _dilate(frontier, 1) & ocean & (reach == 99)
        if not frontier.any():
            break
        reach[frontier] = step
    # Narrow: land within two cells on both sides, along any of four axes.
    narrow = np.zeros(g.shape, dtype=bool)
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        ahead = _shift(solid, dr, dc, False) | _shift(solid, 2 * dr, 2 * dc, False)
        behind = _shift(solid, -dr, -dc, False) | _shift(solid, -2 * dr, -2 * dc, False)
        narrow |= ahead & behind
    high_land = np.where(solid, g.elevation, -1e4)
    wall1 = _window_max(high_land, 1)
    wall2 = _window_max(high_land, 2)
    # Ground the ice cut or could have: measured glacial scour, ice today,
    # a strong glacial legacy, or a cold coast far enough from the equator
    # that its valleys held glaciers in a colder age.
    scoured = _dilate((g.glacial_erosion > 30.0) | (g.ice > 0.3) | (g.glacial >= 0.6)
                      | ((np.abs(g.lat) >= 48.0) & (g.temp < 5.0)), 2) & (np.abs(g.lat) >= 40.0)
    named = {(int(r), int(c)) for r, c in named_waters}

    # Water within two cells of two separate landmasses of some size: a
    # channel. A channel is a sound, never a fjord, however deep.
    land_labels, land_n = _components(g.land)
    sizes = np.bincount(land_labels[land_labels >= 0], minlength=max(land_n, 1))
    lab = np.where((land_labels >= 0) & (sizes[np.maximum(land_labels, 0)] >= 8), land_labels, -1)
    nearest = np.full(g.shape, -1, dtype=np.int32)
    other = np.zeros(g.shape, dtype=bool)
    for dr in range(-2, 3):
        shifted = _shift(lab, dr, 0, -1)
        for dc in range(-2, 3):
            s = np.roll(shifted, dc, axis=1)
            fresh = (nearest < 0) & (s >= 0)
            nearest = np.where(fresh, s, nearest)
            other |= (s >= 0) & (nearest >= 0) & (s != nearest)
    # Fjords: deep, narrow inlets reaching inland between steep walls, on
    # ground the ice scoured.
    fjord_cells = ocean & (reach >= 2) & (reach < 99) & narrow & (land_f2 >= 0.55) & scoured \
        & (speckle < 0.5) \
        & (wall1 >= 500.0) & (g.elevation <= -80.0) & ~other
    labels, n = _components(fjord_cells)
    fjords = []
    for cells in _component_cells(labels, n):
        depth_reach = reach[cells[:, 0], cells[:, 1]]
        if int(depth_reach.max()) < 3 or cells.shape[0] < 2:
            continue
        r, c = cells[int(np.argmax(depth_reach))]
        length = int(round((int(depth_reach.max()) + 1) * g.cell_km))
        depth = float(-g.elevation[cells[:, 0], cells[:, 1]].min())
        wall = float(wall1[cells[:, 0], cells[:, 1]].max())
        fjords.append((length, int(r), int(c), depth, wall))
    fjords.sort(key=lambda t: (-t[0], -t[4], t[1], t[2]))
    for length, r, c, depth, wall in fjords[:20]:
        out.append(_record(g, "fjord", r, c, length_km=length, depth_m=int(round(depth)),
                           wall_m=int(round(wall)),
                           reason=(f"An inlet reaching about {length:,} km inland between walls of "
                                   f"{int(wall):,} m, on ground the ice scoured")))
    taken = fjord_cells.copy()

    # Sounds: a narrow stretch of sea between two landmasses of some size.
    channel = ocean & other & ~taken & (speckle < 0.55) & (g.ice < 0.5)
    labels, n = _components(channel)
    sounds = []
    for cells in _component_cells(labels, n):
        if cells.shape[0] < 3 or cells.shape[0] > 160:
            continue
        if any((int(a), int(b)) in named for a, b in cells):
            continue
        mid = cells[len(cells) // 2]
        depth = float(-g.elevation[cells[:, 0], cells[:, 1]].mean())
        span = max(np.ptp(cells[:, 0]), min(np.ptp(cells[:, 1]), cols - np.ptp(cells[:, 1])))
        sounds.append((cells.shape[0], int(mid[0]), int(mid[1]), depth, int(span) + 1))
    sounds.sort(key=lambda t: (-t[0], t[1], t[2]))
    for size, r, c, depth, span in sounds[:14]:
        length = int(round(span * g.cell_km))
        out.append(_record(g, "sound", r, c, length_km=length, depth_m=int(round(depth)),
                           reason=f"About {length:,} km of narrow sea between two separate landmasses"))
        taken[r, c] = True

    # Lagoons: shallow water almost enclosed by low land, out of the ice.
    lagoon_cells = ocean & (reach >= 1) & (reach < 99) & (land_f1 >= 0.6) & (g.elevation > -40.0) \
        & (wall2 < 150.0) & ~scoured & (g.temp > 4.0) & ~taken & (speckle < 0.45)
    labels, n = _components(lagoon_cells)
    lagoons = []
    for cells in _component_cells(labels, n):
        if cells.shape[0] > 30:
            continue
        enclosure = land_f1[cells[:, 0], cells[:, 1]]
        r, c = cells[int(np.argmax(enclosure))]
        area = float(g.area[cells[:, 0], cells[:, 1]].sum())
        lagoons.append((area, int(r), int(c)))
    lagoons.sort(key=lambda t: (-t[0], t[1], t[2]))
    for area, r, c in lagoons[:8]:
        out.append(_record(g, "lagoon", r, c, area_km2=int(round(area, -2)),
                           reason="Shallow water almost closed off from the sea by low land"))

    # Barrier coasts: long, fairly straight runs of low sandy coast over a
    # shallow shelf, with small tides and no ice.
    shelf = _window_min(np.where(ocean, g.elevation, 0.0), 2)
    behind = _window_max(np.where(solid, g.elevation, -1e4), 2)
    hard = g.rock.get("ancient_shield", np.zeros(g.shape, bool)) \
        | g.rock.get("young_orogen", np.zeros(g.shape, bool)) \
        | g.rock.get("volcanic_arc", np.zeros(g.shape, bool))
    barrier_cells = coast & g.land & ~g.lake & (g.elevation < 40.0) & (behind < 120.0) \
        & (shelf > -80.0) & (g.tide < 4.0) & ~hard & (g.ice < 0.1) & (g.permafrost < 0.3) \
        & ~scoured & (land_f3 >= 0.3) & (land_f3 <= 0.72) & (speckle < 0.4)
    labels, n = _components(barrier_cells)
    barriers = []
    for cells in _component_cells(labels, n):
        if cells.shape[0] < 6:
            continue
        mid = cells[len(cells) // 2]
        barriers.append((cells.shape[0], int(mid[0]), int(mid[1])))
    barriers.sort(key=lambda t: (-t[0], t[1], t[2]))
    for size, r, c in barriers[:10]:
        length = int(round(size * g.cell_km))
        out.append(_record(g, "barrier", r, c, length_km=length,
                           reason=(f"About {length:,} km of low, sandy coast on a shallow shelf with small "
                                   "tides: barrier islands with a lagoon behind them")))

    # Cays: tiny, low islands standing in open, warm, shallow water.
    island = np.where(land_labels >= 0, sizes[np.maximum(land_labels, 0)], 0)
    bank = _window_min(np.where(ocean, g.elevation, 0.0), 2) > -300.0
    volcanic = g.rock.get("volcanic_arc", np.zeros(g.shape, bool))
    cay_cells = g.land & (island > 0) & (island <= 3) & (g.elevation < 50.0) & bank \
        & (g.temp >= 22.0) & ~volcanic & (land_f3 <= 0.3)
    for row in atolls:
        r, c = int(row["row"]), int(row["col"])
        for dr in range(-3, 4):
            if 0 <= r + dr < rows:
                cay_cells[r + dr, [(c + dc) % cols for dc in range(-3, 4)]] = False
    labels, n = _components(_dilate(cay_cells, 4))
    cays = []
    for group in _component_cells(labels, n):
        members = group[cay_cells[group[:, 0], group[:, 1]]]
        if members.shape[0] < 2:
            continue
        r, c = members[0]
        cays.append((members.shape[0], int(r), int(c)))
    cays.sort(key=lambda t: (-t[0], t[1], t[2]))
    for size, r, c in cays[:10]:
        out.append(_record(g, "cay", r, c, islands=int(size),
                           reason="Tiny, low islands of reef sand in warm, shallow, open water"))
    return _thin(g, out)


#: The least distance between two coastal landforms of one kind: the grid
#: can split one inlet or one barrier coast into pieces, and a map that names
#: each piece names the same place three times.
_SPACING_KM = {"fjord": 140.0, "sound": 260.0, "lagoon": 340.0, "barrier": 320.0,
               "cay": 300.0, "atoll": 120.0}


def _thin(g: _Ground, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    kept: List[Dict[str, Any]] = []
    held: Dict[str, List[np.ndarray]] = {}
    for row in rows:
        v = _unitv(row["lat"], row["lon"])
        limit = math.cos(_SPACING_KM.get(row["kind"], 0.0) / g.radius_km)
        others = held.setdefault(row["kind"], [])
        if others and float(np.max(np.asarray(others) @ v)) > limit:
            continue
        others.append(v)
        kept.append(row)
    return kept


# ---------------------------------------------------------------------------
# Settlements, realms and names
# ---------------------------------------------------------------------------

_GENERICS = {
    "stratovolcano": ("Mount {s}", "Mount {s}", "{s} Volcano", "{s}"),
    "caldera": ("{s} Caldera", "The {s} Caldera"),
    "shield": ("Mount {s}", "{s} Shield", "{s}"),
    "fissure": ("The {s} Fissures", "{s} Lava Field", "The {s} Rift Vents"),
    "cinder": ("The {s} Cones", "{s} Cone Field"),
    "geyser": ("The {s} Geysers", "{s} Hot Springs", "The Springs of {s}"),
    "seamount": ("{s} Seamount",),
    "guyot": ("{s} Guyot", "{s} Tablemount"),
    "karst_cave": ("The {s} Caves", "{s} Cavern", "The Halls of {s}"),
    "sinkholes": ("The {s} Sinks", "The {s} Cenotes", "{s} Sinkholes"),
    "lava_tube": ("The {s} Lava Tube", "{s} Tunnel"),
    "fjord": ("{s} Fjord", "{s} Fjord", "The {s} Fjord"),
    "sound": ("{s} Sound", "The {s} Sound"),
    "lagoon": ("{s} Lagoon", "The {s} Lagoon"),
    "barrier": ("The {s} Banks", "The {s} Barrier Islands", "The {s} Strand"),
    "cay": ("The {s} Cays", "The {s} Keys"),
    "atoll": ("{s} Atoll",),
    "hot_spring": ("{s} Hot Springs", "The Springs of {s}", "{s} Baths", "The {s} Springs"),
    "vent_field": ("The {s} Vents", "The {s} Smokers", "{s} Vent Field"),
    "cold_seep": ("The {s} Seep", "The {s} Seeps"),
}
_GENERICS.update({"peak": ("Mount {s}", "{s} Peak"),
                  "waterfall": ("{s} Falls", "The Falls of {s}"),
                  "oasis": ("{s} Oasis", "The Wells of {s}")})
_COMPOSE_KIND = {
    "volcano": "range", "cave": "range", "coast": "bay", "spring": "river", "vent": "sea",
    "landmark": "range",
}


class _Namer:
    """Names in the tongue of the realm a site lies in, else of the nearest
    realm, else the world's old tongue."""

    def __init__(self, world_dir: str, seed: int, g: _Ground):
        self.seed = int(seed)
        self.languages: Dict[str, Any] = {}
        summary = _read_json(os.path.join(world_dir, "world_summary.json")) or {}
        names = summary.get("names") or {}
        self.realm_families = dict(names.get("languages") or {})
        intent = names.get("language_intent") or {}
        self.ancient = intent.get("ancient_family") or next(iter(self.realm_families.values()), None)
        self.taken = set()
        for bucket in names.values():
            if isinstance(bucket, dict):
                for value in bucket.values():
                    if isinstance(value, str):
                        self.taken.add(value.casefold())
        try:
            from .tongues import specs_from_world_dir
            self.specs = specs_from_world_dir(world_dir)
        except (OSError, ValueError, TypeError, ImportError):
            self.specs = {}
        self.g = g
        self._nearest = None

    def _nearest_realm(self) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        """The nearest realm to every cell and how far it is, measured on a
        coarse grid: which tongue names a remote peak needs no finer."""
        from .sphere import Grid, jump_flood_distance
        realm = self.g.realm
        if not (realm >= 0).any():
            return None
        rows, cols = realm.shape
        f = 1
        while cols // (f * 2) >= 360 and rows % (f * 2) == 0 and cols % (f * 2) == 0:
            f *= 2
        blocks = realm.reshape(rows // f, f, cols // f, f).max(axis=(1, 3))
        dist, seed = jump_flood_distance(Grid(cols // f, rows // f, self.g.radius_km), blocks >= 0)
        label = np.where(seed >= 0, blocks.reshape(-1)[np.maximum(seed, 0)], -1)
        return (np.repeat(np.repeat(dist, f, axis=0), f, axis=1),
                np.repeat(np.repeat(label, f, axis=0), f, axis=1))

    def _family(self, r: int, c: int) -> Optional[str]:
        realm = int(self.g.realm[r, c])
        if realm < 0:
            if self._nearest is None:
                self._nearest = self._nearest_realm() or False
            if self._nearest is not False:
                dist, label = self._nearest
                if dist[r, c] <= 1500.0 and label[r, c] >= 0:
                    realm = int(label[r, c])
        family = self.realm_families.get(f"C{realm + 1}") if realm >= 0 else None
        return family or self.ancient

    def name(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        from .names import FAMILIES as NAME_FAMILIES, Language, installed_tongues
        family = self._family(int(record["row"]), int(record["col"]))
        rng = _rng(self.seed, record["id"], "name")
        patterns = _GENERICS[record["kind"]]
        pattern = patterns[int(rng.integers(len(patterns)))]
        if family is None:
            # A world with no tongues of its own (an imported map, say): the
            # landform takes the name of the town nearest it.
            town = str((record.get("nearest_settlement") or {}).get("name") or "").strip()
            if not town:
                return {}
            full = pattern.format(s=town)
            if full.casefold() in self.taken:
                return {}
            self.taken.add(full.casefold())
            return {"name": full}
        try:
            with installed_tongues(self.specs):
                if family not in NAME_FAMILIES and family not in self.specs:
                    return {}
                language = self.languages.get(family)
                if language is None:
                    language = self.languages[family] = Language(
                        family, zlib.crc32(f"{self.seed}:geosites:{family}".encode()))
                kind = _COMPOSE_KIND[record["family"]]
                for attempt in range(8):
                    draw = np.random.default_rng(zlib.crc32(
                        f"{self.seed}:geosite-name:{record['id']}:{attempt}".encode()))
                    composed = language.compose(draw, kind)
                    stem = str(composed.get("stem") or "").strip()
                    if not stem:
                        continue
                    full = pattern.format(s=stem)
                    if full.casefold() in self.taken or stem.casefold() in self.taken:
                        continue
                    self.taken.add(full.casefold())
                    self.taken.add(stem.casefold())
                    return {"name": full, "name_meaning": composed.get("gloss"),
                            "name_say": composed.get("say"), "name_language": family}
        except (KeyError, ValueError, TypeError, ImportError):
            return {}
        return {}


def volcanic_ground(g: _Ground, sites: Sequence[Mapping[str, Any]]) -> np.ndarray:
    """The ground the Volcanoes view tints, as the class value (1-based
    index in VOLCANO_VIEW_KINDS) of the kind it makes: an arc's volcanic
    front, rifts, ridges ashore and flood basalt, the swell around hotspot
    volcanoes, and the hot ground of the geyser fields; 0 elsewhere."""
    value = {kind: k for k, kind in enumerate(VOLCANO_VIEW_KINDS, 1)}
    out = np.zeros(g.shape, dtype=np.int16)
    front = smoothstep(420.0, 160.0, g.d_arc) * smoothstep(25.0, 80.0, g.d_arc)
    out[(front > 0.35) & (g.elevation > -800.0)] = value["stratovolcano"]
    rift = g.ground & ((g.d_rift < 120.0) | (g.d_ridge < 100.0)
                       | (np.maximum(g.igneous, 0.0) > 0.35))
    out[rift] = value["fissure"]
    reach = max(1, int(round(110.0 / g.cell_km)))
    hot = np.zeros(g.shape, dtype=bool)
    geyser = np.zeros(g.shape, dtype=bool)
    for site in sites:
        if site["kind"] in ("shield", "seamount", "guyot", "atoll") or (
                site["kind"] == "caldera" and site.get("setting") == "continental_plume"):
            hot[site["row"], site["col"]] = True
        elif site["kind"] == "geyser":
            geyser[site["row"], site["col"]] = True
    out[_dilate(hot, reach)] = value["shield"]
    out[_dilate(geyser, reach) & g.ground] = value["geyser"]
    return out


def _settlements(world_dir: str) -> List[Dict[str, Any]]:
    from .deposits import _settlements as settlements
    return settlements(world_dir)


# ---------------------------------------------------------------------------
# The world's geosites, cached
# ---------------------------------------------------------------------------

def _read_json(path: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def fingerprint(world_dir: str) -> str:
    parts: List[str] = [f"schema={SCHEMA_VERSION}", f"rules={RULES_VERSION}"]
    for name in FINGERPRINT_FILES:
        try:
            stat = os.stat(os.path.join(world_dir, name))
        except OSError:
            parts.append(f"{name}:missing")
        else:
            parts.append(f"{name}:{stat.st_size}:{stat.st_mtime_ns}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


_PREFIX = {"volcano": "V", "cave": "K", "coast": "F", "spring": "H", "vent": "D", "landmark": "L"}


def landmarks(g: _Ground, fields: Mapping[str, Any], seed: int) -> List[Dict[str, Any]]:
    """Prominent peaks and evidence-backed water-site candidates.

    Independent seeded streams, appended after all older site families, keep
    their placement and names stable. Missing hydrology never invents falls.
    """
    low = _window_min(g.elevation, 2)
    local_relief = np.maximum(g.elevation - low, 0)
    peak = g.ground & g.peak2 & (g.elevation > 700) & (local_relief > 200)
    rows = [_record(g, "peak", r, c, local_relief_m=round(float(local_relief[r, c]), 1),
                    reason="a local summit with over 200 m of relief within two cells; not topographic prominence")
            for r, c, _ in _pick(g, local_relief, peak, 160, 180, _rng(seed, "landmark-peaks"))]
    if {"is_river", "flow_receiver_a", "discharge_mean_m3s"} <= set(fields):
        receiver = np.asarray(fields["flow_receiver_a"], dtype=int)
        flat = g.elevation.reshape(-1)
        valid = (receiver >= 0) & (receiver < flat.size)
        target = np.clip(receiver, 0, flat.size - 1)
        drop = np.maximum(g.elevation - flat[target], 0)
        river = np.asarray(fields["is_river"], dtype=bool)
        flow = np.asarray(fields["discharge_mean_m3s"], dtype=float)
        xyz = g.grid.xyz.reshape(-1, 3)
        routed = np.flatnonzero(g.ground & river & valid & (flow > 1))
        distance_m = np.arccos(np.clip(np.sum(xyz[routed] * xyz[target.reshape(-1)[routed]], axis=1), -1, 1))
        distance_m *= g.radius_km * 1000
        gradient = np.zeros(g.shape)
        gradient.reshape(-1)[routed] = np.divide(drop.reshape(-1)[routed], distance_m,
            out=np.zeros(routed.size), where=distance_m > 0)
        falls = g.ground & river & valid & g.ground.reshape(-1)[target] & (gradient > .01) & (flow > 1)
        for r, c, _ in _pick(g, drop * np.sqrt(np.maximum(flow, 0)), falls, 80, 140, _rng(seed, "landmark-falls")):
            rows.append(_record(g, "waterfall", r, c, drop_across_cell_m=round(float(drop[r, c]), 1),
                                reach_gradient=round(float(gradient[r, c]), 5),
                                reason="a routed river reach with over 1% gradient; not a measured waterfall"))
    if {"aridity", "depth_to_water_m", "salt_pan"} <= set(fields):
        depth = np.asarray(fields["depth_to_water_m"], dtype=float)
        dry = np.asarray(fields["aridity"], dtype=float) < .5
        pan = np.asarray(fields["salt_pan"], dtype=bool)
        oasis = g.ground & dry & ~pan & np.isfinite(depth) & (depth >= 0) & (depth < 12)
        for r, c, _ in _pick(g, 12 - depth, oasis, 80, 140, _rng(seed, "landmark-oases")):
            rows.append(_record(g, "oasis", r, c, depth_to_water_m=round(float(depth[r, c]), 1),
                                reason="dry ground over shallow groundwater; water salinity and potability are not modelled"))
    return rows


def place(fields: Mapping[str, Any], *, seed: int, radius_km: float = 6100.0,
          plumes: Sequence[Mapping[str, Any]] = (),
          named_waters: Sequence[Tuple[int, int]] = ()) -> Tuple[List[Dict[str, Any]], _Ground]:
    """Every site of one world before names and settlements. Pure: the same
    fields, seed and plumes give the same list."""
    g = _Ground(fields, radius_km=radius_km)
    volcano_rows = volcanoes(g, seed, plumes)
    atolls = [row for row in volcano_rows if row["kind"] == "atoll"]
    volcano_rows = [row for row in volcano_rows if row["kind"] != "atoll"]
    for k, row in enumerate(volcano_rows, 1):
        row["id"] = f"V{k}"
    cave_rows = caves(g, seed, volcano_rows)
    coast_rows = atolls + coastal_landforms(g, seed, atolls, named_waters)
    # Springs and vents last, clear of every other site, so the sites and
    # names above are the same with or without them.
    taken = [_unitv(row["lat"], row["lon"]) for row in volcano_rows + cave_rows + coast_rows]
    spring_rows = hot_springs(g, seed, volcano_rows, taken)
    vent_rows = sea_vents(g, seed, volcano_rows + atolls, taken + [
        _unitv(row["lat"], row["lon"]) for row in spring_rows])
    landmark_rows = landmarks(g, fields, seed)
    for family, rows in (("cave", cave_rows), ("coast", coast_rows),
                         ("spring", spring_rows), ("vent", vent_rows), ("landmark", landmark_rows)):
        for k, row in enumerate(rows, 1):
            row["id"] = f"{_PREFIX[family]}{k}"
    return volcano_rows + cave_rows + coast_rows + spring_rows + vent_rows + landmark_rows, g


def build(world_dir: str) -> Dict[str, Any]:
    """Find, place and name every geosite of a saved world (uncached)."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved data to read volcanoes, caves or coasts from.")
    config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
    summary = _read_json(os.path.join(world_dir, "world_summary.json")) or {}
    seed = int(config.get("seed", 0) or 0)
    radius_km = float(config.get("radius_km", 6100.0) or 6100.0)
    with np.load(path, allow_pickle=False) as data:
        if "land" not in data.files or "elevation" not in data.files:
            raise ValueError("This world's saved data has no land or elevation.")
        fields = {name: data[name] for name in FIELDS if name in data.files}
    plumes = summary.get("mantle_plumes") or []
    named = [(int(site["row"]), int(site["col"]))
             for site in ((summary.get("names") or {}).get("water_sites") or [])
             if isinstance(site, dict) and site.get("row") is not None]
    records, g = place(fields, seed=seed, radius_km=radius_km, plumes=plumes, named_waters=named)
    settlements = _settlements(world_dir)
    s_lat = np.array([s["lat"] for s in settlements], dtype=float)
    s_lon = np.array([s["lon"] for s in settlements], dtype=float)
    namer = _Namer(world_dir, seed, g)
    from .deposits import great_circle_km
    for record in records:
        nearest = None
        if settlements:
            d = great_circle_km(record["lat"], record["lon"], s_lat, s_lon, radius_km)
            k = int(np.argmin(d))
            nearest = {"id": settlements[k]["id"], "name": settlements[k]["name"],
                       "tier": settlements[k]["tier"], "distance_km": round(float(d[k]), 1)}
        record["nearest_settlement"] = nearest
        realm = int(g.realm[record["row"], record["col"]])
        record["realm"] = realm if realm >= 0 else None
        record["kind_label"] = KIND_LABELS[record["kind"]]
        record.update(namer.name(record))
        record.setdefault("name", None)
        record["label"] = record["name"] or KIND_LABELS[record["kind"]]
    counts: Dict[str, int] = {}
    for record in records:
        counts[record["kind"]] = counts.get(record["kind"], 0) + 1
    tracks = []
    for plume in plumes:
        points = [[float(p["lon"]), float(p["lat"])] for p in plume.get("chain") or []
                  if isinstance(p, dict) and "lat" in p and "lon" in p]
        if len(points) >= 2:
            tracks.append({"id": plume.get("id"), "points": points,
                           "ages_myr": [p.get("age_myr") for p in plume.get("chain") or []]})
    return {
        # Not JSON: world_geosites keeps it beside the cache file instead.
        "_volcanic_ground": volcanic_ground(g, records),
        "schema_version": SCHEMA_VERSION,
        "rules_version": RULES_VERSION,
        "seed": seed,
        "shape": [g.rows, g.cols],
        "plumes_saved": bool(plumes),
        "kinds": catalogue(counts),
        "families": [{"id": key, "label": label} for key, label in FAMILIES],
        "tracks": tracks,
        "sites": records,
    }


def catalogue(counts: Optional[Mapping[str, int]] = None) -> List[Dict[str, Any]]:
    rows = []
    for kind, family, label, colour, note in KINDS:
        row = {"id": kind, "family": family, "label": label, "colour": colour, "note": note}
        if counts is not None:
            row["count"] = int(counts.get(kind, 0))
        rows.append(row)
    return rows


_LOCK = threading.Lock()
_MEMORY: Dict[str, tuple] = {}
_BUILDING: Dict[str, threading.Lock] = {}


_GROUND_MEMORY: Dict[str, tuple] = {}
GROUND_FILE = "volcanic_ground.npz"


def _save_ground(world_dir: str, key: str, ground: np.ndarray) -> None:
    path = os.path.join(world_dir, CACHE_DIR, GROUND_FILE)
    temporary = path + ".tmp.npz"
    np.savez_compressed(temporary, ground=ground.astype(np.int16), fingerprint=np.array(key))
    os.replace(temporary, path)


def cached_volcanic_ground(world_dir: str) -> np.ndarray:
    """The Volcanoes view's ground classes, measured with the sites and kept
    in memory and in ``.geosites-cache/volcanic_ground.npz``."""
    world_dir = os.path.abspath(world_dir)
    key = fingerprint(world_dir)
    with _LOCK:
        held = _GROUND_MEMORY.get(world_dir)
    if held and held[0] == key:
        return held[1]
    path = os.path.join(world_dir, CACHE_DIR, GROUND_FILE)
    try:
        with np.load(path, allow_pickle=False) as data:
            if str(data["fingerprint"]) == key:
                ground = np.asarray(data["ground"])
                with _LOCK:
                    _GROUND_MEMORY[world_dir] = (key, ground)
                return ground
    except (OSError, KeyError, ValueError):
        pass
    # Not measured yet: measuring the sites keeps the ground beside them, so
    # the view and its symbols cost one measuring, not two.
    world_geosites(world_dir)
    with _LOCK:
        held = _GROUND_MEMORY.get(world_dir)
    if held and held[0] == key:
        return held[1]
    # Sites cached before the ground was kept, or kept without it: measure
    # both again (the cached sites stay as they are).
    with _LOCK:
        _MEMORY.pop(world_dir, None)
    result = build(world_dir)
    ground = result.pop("_volcanic_ground")
    with _LOCK:
        _GROUND_MEMORY[world_dir] = (key, ground)
        while len(_GROUND_MEMORY) > 8:
            _GROUND_MEMORY.pop(next(iter(_GROUND_MEMORY)))
    try:
        os.makedirs(os.path.join(world_dir, CACHE_DIR), exist_ok=True)
        _save_ground(world_dir, key, ground)
    except OSError:
        pass
    return ground


def cached_geosites(world_dir: str) -> Optional[Dict[str, Any]]:
    """The world's geosites if they are already measured (in memory or in
    the cache file), else None -- for callers that must stay instant, such
    as the map catalogue listing a view's classes."""
    world_dir = os.path.abspath(world_dir)
    key = fingerprint(world_dir)
    with _LOCK:
        held = _MEMORY.get(world_dir)
    if held and held[0] == key:
        return held[1]
    cached = _read_json(os.path.join(world_dir, CACHE_DIR, CACHE_FILE))
    if isinstance(cached, dict) and cached.get("fingerprint") == key \
            and cached.get("schema_version") == SCHEMA_VERSION:
        return cached
    return None


def world_geosites(world_dir: str, *, write_cache: bool = True) -> Dict[str, Any]:
    """Every geosite of a saved world, computed once per data fingerprint and
    kept in ``<world>/.geosites-cache/geosites.json``."""
    world_dir = os.path.abspath(world_dir)
    with _LOCK:
        building = _BUILDING.setdefault(world_dir, threading.Lock())
    with building:
        key = fingerprint(world_dir)
        with _LOCK:
            held = _MEMORY.get(world_dir)
            if held and held[0] == key:
                return held[1]
        cache_path = os.path.join(world_dir, CACHE_DIR, CACHE_FILE)
        cached = _read_json(cache_path)
        if isinstance(cached, dict) and cached.get("fingerprint") == key \
                and cached.get("schema_version") == SCHEMA_VERSION:
            result = cached
        else:
            result = build(world_dir)
            result["fingerprint"] = key
            ground = result.pop("_volcanic_ground", None)
            if ground is not None:
                with _LOCK:
                    _GROUND_MEMORY[world_dir] = (key, ground)
            if write_cache:
                try:
                    from .manifest import atomic_write_json
                    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                    atomic_write_json(cache_path, result, compact=True)
                    if ground is not None:
                        _save_ground(world_dir, key, ground)
                except OSError:
                    pass
        with _LOCK:
            _MEMORY[world_dir] = (key, result)
            if len(_MEMORY) > 8:
                _MEMORY.pop(next(iter(_MEMORY)))
        return result
# ---------------------------------------------------------------------------
# Reading the sites back
# ---------------------------------------------------------------------------

#: gazetteer kind of each family: the id a site opens in the World panel
GAZETTEER_KIND = {"volcano": "volcanoes", "cave": "caves", "coast": "coasts",
                  "spring": "springs", "vent": "vents", "landmark": "landmarks"}


def select(result: Mapping[str, Any], *, families: Optional[Sequence[str]] = None,
           kinds: Optional[Sequence[str]] = None, status: Optional[str] = None
           ) -> List[Dict[str, Any]]:
    """Filter a world's sites by family ids, kind ids and state."""
    family_set = set(families or ())
    if family_set - set(FAMILY_LABELS):
        raise ValueError("family must be one of " + ", ".join(FAMILY_LABELS))
    kind_set = set(kinds or ())
    if kind_set - set(KIND_IDS):
        raise ValueError("kind must be one of " + ", ".join(KIND_IDS))
    if status and status not in STATUSES:
        raise ValueError("status must be one of " + ", ".join(STATUSES))
    out = []
    for site in result.get("sites") or []:
        if family_set and site["family"] not in family_set:
            continue
        if kind_set and site["kind"] not in kind_set:
            continue
        if status and site.get("status") != status:
            continue
        out.append(site)
    return out


def _gazetteer_id(site: Mapping[str, Any]) -> Optional[str]:
    if not site.get("name"):
        return None
    return f"{GAZETTEER_KIND[site['family']]}:{site['id']}"


def near(world_dir: str, lat: float, lon: float, radius_km: Optional[float] = None,
         limit: int = 6) -> List[Dict[str, Any]]:
    """The sites within ``radius_km`` of a point, nearest first, each with
    its ``distance_km`` and the gazetteer id it opens. Without a radius, the
    reach is two cells of the world's own grid (at least 200 km)."""
    result = world_geosites(world_dir)
    sites = result.get("sites") or []
    if not sites:
        return []
    config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
    radius = float(config.get("radius_km", 6100.0) or 6100.0)
    if radius_km is None:
        rows = int((result.get("shape") or [180])[0] or 180)
        radius_km = max(200.0, 2.0 * math.pi * radius / rows)
    from .deposits import great_circle_km
    lats = np.array([s["lat"] for s in sites], dtype=float)
    lons = np.array([s["lon"] for s in sites], dtype=float)
    d = great_circle_km(float(lat), float(lon), lats, lons, radius)
    out = []
    for k in np.argsort(d, kind="stable"):
        if d[k] > radius_km or len(out) >= max(int(limit), 0):
            break
        site = sites[int(k)]
        out.append({**site, "distance_km": round(float(d[k]), 1),
                    "gazetteer_id": _gazetteer_id(site)})
    return out


def route_payload(world_dir: str, *, families: Optional[Sequence[str]] = None,
                  kinds: Optional[Sequence[str]] = None,
                  status: Optional[str] = None) -> Dict[str, Any]:
    """What ``GET /api/worlds/<id>/geosites`` answers."""
    result = world_geosites(world_dir)
    chosen = select(result, families=families, kinds=kinds, status=status)
    return {
        "schema_version": SCHEMA_VERSION,
        "fingerprint": result.get("fingerprint"),
        "kinds": result.get("kinds") or catalogue(),
        "families": result.get("families") or [{"id": k, "label": v} for k, v in FAMILIES],
        "plumes_saved": bool(result.get("plumes_saved")),
        "tracks": result.get("tracks") or [],
        "total": len(result.get("sites") or []),
        "count": len(chosen),
        "sites": [{**site, "gazetteer_id": _gazetteer_id(site)} for site in chosen],
    }


_GEOJSON_TYPES = {"volcano": "Volcano", "cave": "Cave", "coast": "Coastal landform",
                  "spring": "Hot spring", "vent": "Sea-floor vent", "landmark": "Landmark"}


def geojson_features(world_dir: str) -> List[Dict[str, Any]]:
    """Every site as a GeoJSON point (type Volcano, Cave or Coastal landform)
    and every saved hotspot track as a line, for the map-features exports;
    empty when the world cannot be read."""
    try:
        result = world_geosites(world_dir)
    except (OSError, ValueError, KeyError, TypeError):
        return []
    features = []
    for site in result.get("sites") or []:
        props = {"type": _GEOJSON_TYPES[site["family"]], "id": site["id"],
                 "name": site.get("label"), "kind": site["kind"],
                 "kind_label": site.get("kind_label")}
        for key in ("status", "elevation_m", "age_myr", "length_km", "depth_m", "temperature_c",
                    "temperature_class", "vent_type", "reason", "drop_across_cell_m", "depth_to_water_m"):
            if site.get(key) is not None:
                props[key] = site[key]
        town = site.get("nearest_settlement") or {}
        if town.get("name"):
            props["nearest_settlement"] = town["name"]
            props["nearest_settlement_km"] = town.get("distance_km")
        features.append({"type": "Feature",
                         "geometry": {"type": "Point", "coordinates": [site["lon"], site["lat"]]},
                         "properties": props})
    for track in result.get("tracks") or []:
        points = [list(point) for point in track.get("points") or []]
        if len(points) < 2:
            continue
        lines, line = [], [points[0]]
        for a, b in zip(points[:-1], points[1:]):
            if abs(b[0] - a[0]) > 180.0:   # crossing the seam: start a new part
                lines.append(line)
                line = []
            line.append(b)
        lines.append(line)
        lines = [part for part in lines if len(part) >= 2]
        if not lines:
            continue
        geometry = ({"type": "LineString", "coordinates": lines[0]} if len(lines) == 1
                    else {"type": "MultiLineString", "coordinates": lines})
        features.append({"type": "Feature", "geometry": geometry,
                         "properties": {"type": "Hotspot track", "id": track.get("id"),
                                        "ages_myr": ", ".join(
                                            f"{age:g}" for age in track.get("ages_myr") or []
                                            if isinstance(age, (int, float)))}})
    return features
