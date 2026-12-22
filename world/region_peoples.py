"""Peoples on a region map (docs/region-worlds.md, phase R4).

A region map's ground, water and climate are its own (phases R1 to R3); this
module settles it. Everything is read from the region's stored tiles
(world/region_generation.py ``level_fields``) and the world's saved files,
so it works on any built region map, and a region world's home map has it
built with its tiles.

* **The working ground.** Peoples are placed on one nested step of the
  region, the coarsest whose cells are no larger than about a seven
  hundredth of the region's side (a 50-mile county at 160 m, a 300-mile
  kingdom at about a kilometre), pooled when that step is still too large.
  The world adds what the tiles do not keep: its soils, tree cover, biomes,
  resources and realms, read at each cell's place on the world.
* **Suitability** is the world's own rule (world/civilization.py
  ``Civilization.score``, the world's weights and its saved scale): growing
  season, rain, irrigation, reliable water, soil, workable ground, harbours
  and sea access, defensible heights, resources, and the fever and soft
  ground of its biomes, each measured on the fine ground: a river's pull
  within a couple of kilometres, the meeting of two rivers, a harbour's
  shelter within a few, a hilltop above the ground round it.
* **Settlements.** The world's own settlements that fall inside the region
  are its major places, sited within a short reach of where the world put
  them. Towns, villages and hamlets are then placed best ground first, each
  tier at its own spacing, stretched on poorer ground, so the density per
  km² follows the suitability; a tier is not placed on ground below its
  floor. A large region keeps its count bounded by thinning the smallest
  tier first (a kingdom shows its villages, not its hamlets). Castles stand
  on defensible heights near settled ground, river crossings, coasts and
  the world's realm borders. Each place's people come from the ground it
  farms (its catchment), and a town's from the market it holds over the
  places round it.
* **Roads.** One least-cost spread from every place over the world's road
  cost on the fine ground (world/regional_refinement_places.py
  ``road_cost``, with a river's crossing dearer as it widens) finds which
  places are neighbours and the road between each pair; a relative
  neighbourhood test keeps the network sparse and connected. Roads joining
  towns are main roads, a village's road to its nearest town is a road,
  the rest are tracks. Where a road crosses a river it fords a stream,
  bridges a river and takes a ferry over a broad one; coastal places with
  a sheltered shore are harbours.
* **Divisions** sized to the region (baronies for a county, shires for a
  kingdom, provinces past that) grow from the major places across the fine
  ground at a cost that is high on crests and across rivers, so their
  borders follow them; each stays within the world realm its seat lies in.
* **Names** come from each place's realm tongue (world/names.py, the
  world's own tongues), seeded by the world's seed, the region and the
  place, unique within their kind, never one the world already uses.
* **Lore.** Every settlement gets a short account: its people, what it
  lives by (its crops from the world's farming hearths, herds, fishing,
  river trade, timber, mines), its lord and its notable features.

The record is a derived cache, ``regions/<id>/<level>/peoples.json``,
rebuilt the same way from the same inputs; the world is only read.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import os
import threading
import time
import zlib
from collections import OrderedDict
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import region_maps as rm
from .windows_safe import replace_file
from .ui_text import Text

#: Names the rules below; a change rebuilds every peoples record.
PEOPLES_ALGORITHM = "region-peoples-2"
PEOPLES_NAME = "peoples.json"
SCHEMA_VERSION = 1

#: Cells across the region's longer side the working ground aims at, how much
#: coarser than that a step may still be (steps are up to 16 times apart, so
#: the step taken is at most 6.4 times finer than the aim), the largest
#: working frame, and the rows of the step read at once before pooling.
WORK_CELLS = 700
WORK_STEP_SLACK = 2.5
MAX_WORK_CELLS = 1100
BAND_CELLS = 512
#: The most settlements one region holds, castles apart.
MAX_PLACES = 2000
#: Settling a region again after an edit (the world's town hysteresis,
#: world/civilization.py HOLD_MARGIN): a place stands where it stood, with
#: its id and name, while its ground still scores for its tier, its
#: suitability fell by less than HOLD_MARGIN and its ground moved by less
#: than HOLD_HEIGHT_M; only places whose ground really changed are sited
#: again, among those kept. A region's finer steps are eroded and their
#: rivers routed again whole after an edit, so the ground away from it
#: settles a little differently. On a 50-mile region, more than 7.5 km from
#: a 300 m stroke: heights moved 1.6 m at the median, 39 m at the 99th
#: percentile; suitability 0.2% at the median, 2% at the 90th and 22% at the
#: 99th, where a fine river moved. Twice the world's margin, and a height
#: bound above that spread, keep all but those few.
HOLD_MARGIN = 0.10
HOLD_HEIGHT_M = 100.0
#: An edit's reach, as the World map's local rebuild keeps its towns
#: (world/local_peoples.py): when the only change since the last settling is
#: height edits with a place of their own (a stroke's path, a brush's centre
#: and radius), a place farther than this past every changed edit's radius
#: stands where it stood whatever its ground now scores. The region's finer
#: steps are eroded and routed again whole after an edit, and a fine river
#: that moved 20 km from a stroke used to rename the village it ran past.
REACH_MARGIN_KM = 5.0
#: Earlier records kept by their inputs, so an undo settles the region as
#: it was.
HISTORY_DIR = "peoples-history"
HISTORY_KEPT = 4
#: What the settling read of the world under the region when it was last
#: settled: the reference its next reads are measured against
#: (region_generation.reads_hold), so a rebuild after an edit far away,
#: which moves every cell's soils and the world's scale a little, keeps
#: the region's peoples as they were.
WORLD_READS_NAME = "peoples-inputs.npz"

TIERS = ("town", "village", "hamlet")
#: How far apart places of one tier stand on the best ground (km): a market
#: town a day's walk there and back from the next, villages an hour apart,
#: hamlets in between.
TIER_SPACING_KM = {"town": 16.0, "village": 4.5, "hamlet": 2.0}
#: A tier is not placed on ground poorer than this share of the region's
#: good ground (its 95th percentile of suitability).
TIER_FLOOR = {"town": 0.42, "village": 0.24, "hamlet": 0.10}
#: On poorer ground a tier's spacing stretches by up to this share.
POOR_STRETCH = 0.8
#: A place keeps this share of its own spacing from places of larger tiers.
OTHER_TIER_SHARE = 0.6
#: Places per km² of random sequential packing at a spacing: 0.7 / spacing².
PACKING = 0.7
#: The world's own settlements are sited within this reach of where it put
#: them: a share of its cell, at most a share of the region's side.
WORLD_SITE_CELL_SHARE = 0.25
WORLD_SITE_SIDE_SHARE = 0.12

#: People per km² of farmed catchment at full suitability (pre-modern
#: farming), the share of the places round it a town's market draws (and a
#: village's of its hamlets), and how many times its own catchment a town,
#: a village and a hamlet hold (a hamlet's farms are scattered over its
#: ground, some of its people counted in the village they look to).
RURAL_DENSITY = 40.0
MARKET_SHARE = 0.12
VILLAGE_SHARE = 0.10
TOWN_OWN = 2.5
VILLAGE_OWN = 2.0
HAMLET_OWN = 0.6
POPULATION_BOUNDS = {"town": (300, 20000), "village": (60, 1500), "hamlet": (8, 200),
                     "castle": (30, 400)}
#: The world's settlements hold at least these (world/settlement_context.py
#: DESIGN_POPULATION), a capital or a city at least this many times the
#: region's largest town (a world town is a town like the region's own), and
#: each at least the people the World map gives it.
WORLD_POPULATION = {"capital": (12000, 2.0), "city": (3000, 1.25), "town": (800, 0.0)}
CASTLES_PER_TOWN = 0.6
#: A castle stands at least this far from a town or village (km).
CASTLE_APART_KM = 1.2

#: Rivers: bankfull width about 4 Q^0.5 metres on mean flow (Leopold and
#: Maddock, as world/settlement_context.py). A road fords a stream, a track
#: a wider one, bridges the rest and takes a ferry over a broad river.
FORD_MAX_M = 12.0
TRACK_FORD_MAX_M = 30.0
FERRY_MIN_M = 150.0
#: A river cell costs this much more to cross per metre of its width / 30 m.
ROAD_CROSSING_COST = 3.0
#: A coastal place is a harbour where its shore is at least this sheltered.
HARBOUR_MIN = 0.12

#: Division borders: a cell costs 1 to cross, plus these on a crest (0..1)
#: and on a river (by its width), as refined realm borders do
#: (world/regional_refinement_places.py).
BORDER_RIDGE_COST = 8.0
BORDER_RIVER_COST = 12.0
#: Divisions by the region's longer side: up to 150 km a county's baronies,
#: up to 700 km a kingdom's shires, then provinces; their lords' titles.
DIVISION_TERMS = ((150.0, "barony", "Barony of {s}", "Baron"),
                  (700.0, "shire", "{s} Shire", "Earl"),
                  (math.inf, "province", "Province of {s}", "Duke"))

#: A region world no realm of its planet covers is crowned: made one realm
#: of its own, its capital the largest town ranked up (the lead's decision,
#: Delta V13: a tester's "cold coastal kingdom" had 14 earls' shires, no
#: king and a largest town of 664). The realm is the kind Create's Polity
#: menu chose (world/region_worlds.py REGION_CHOICES), else the kind its
#: brief names, else by the region's size as its divisions are: a county
#: of baronies, a kingdom of shires, an empire of provinces. Each kind: its
#: words in the brief, its name and its ruler's title.
POLITIES = {
    "kingdom": (("kingdom", "kingdoms", "realm"), "Kingdom of {s}", "King"),
    "queendom": (("queendom",), "Queendom of {s}", "Queen"),
    "grand_duchy": (("grand duchy",), "Grand Duchy of {s}", "Grand Duke"),
    "duchy": (("duchy", "dukedom"), "Duchy of {s}", "Duke"),
    "principality": (("principality",), "Principality of {s}", "Prince"),
    "county": (("county", "countship"), "County of {s}", "Count"),
    "earldom": (("earldom",), "Earldom of {s}", "Earl"),
    "barony": (("barony",), "Barony of {s}", "Baron"),
    "march": (("march", "marches", "margraviate"), "March of {s}", "Margrave"),
    "empire": (("empire",), "Empire of {s}", "Emperor"),
    "republic": (("republic", "commonwealth"), "Republic of {s}", "First Consul"),
    "free_cities": (("free cities", "free city", "city-states", "city states", "city-state",
                     "league of cities"), "Free Cities of {s}", "Speaker"),
    "confederacy": (("confederacy", "confederation"), "Confederacy of {s}", "High Speaker"),
    "khanate": (("khanate",), "Khanate of {s}", "Khan"),
    "sultanate": (("sultanate",), "Sultanate of {s}", "Sultan"),
    "tribes": (("tribes", "tribal lands", "clans"), "Tribes of {s}", "High Chief"),
}
#: Create's polity choice for a wild land (world/region_worlds.py
#: REGION_CHOICES): no realm rules it, whether or not one of its planet
#: covers the place; it has no divisions, none of the planet's towns, only
#: hamlets scattered :data:`WILD_HAMLET_SPACING_KM` apart on its better
#: ground, joined by tracks. The hidden planet itself is unchanged.
WILD = "wild"
#: A wild land's hamlets: this far apart on its best ground (six times a
#: settled land's), and none on ground poorer than this share of its good
#: ground, so they keep to the sheltered valleys and shores.
WILD_HAMLET_SPACING_KM = 12.0
WILD_HAMLET_FLOOR = 0.3
#: A wild hamlet's people, as a share of a farming hamlet's on that ground.
WILD_PEOPLE_SHARE = 0.35
#: The wild land's settling, in the peoples key: a region chosen wild that
#: was settled before wild meant this settles again.
WILD_ALGORITHM = "wild-2"
#: The kind a crowned region is without a word for it, by its longer side
#: (km), as :data:`DIVISION_TERMS` divides it.
CROWN_BY_SIDE = ((150.0, "county"), (700.0, "kingdom"), (math.inf, "empire"))
#: A crowned capital's people: at least twice the next largest town, and at
#: least the floor for the realm's size (a county seat, a king's city, an
#: emperor's), but never more than this share of the region's people.
CROWN_CAPITAL_FLOOR = ((150.0, 2500), (700.0, 8000), (math.inf, 15000))
CROWN_CAPITAL_TIMES = 2.0
CROWN_CAPITAL_SHARE = 0.2

#: Place classes as the labels and cards know them, largest first.
CLASSES = ("capital", "city", "town", "village", "hamlet", "castle")
ID_PREFIX = {"town": "rt", "village": "rv", "hamlet": "rh", "castle": "rk"}
TIER_WORDS = {"capital": "realm capital", "city": "city", "town": "market town",
              "village": "village", "hamlet": "hamlet", "castle": "castle"}

_LOCK = threading.Lock()
_CACHE: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_BUILDING: Dict[str, threading.Lock] = {}
_KEPT = 4

STEPS8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


class PeoplesNotBuilt(FileNotFoundError):
    """The region map is not built at that level yet."""


def _smoothstep(e0, e1, x):
    from .sphere import smoothstep
    return smoothstep(e0, e1, x)


def _key(*parts: Any) -> str:
    text = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _hash32(*parts: Any) -> int:
    return zlib.crc32(":".join(str(p) for p in parts).encode("utf-8"))


def peoples_path(world_dir: str, rid: str, level: str) -> str:
    from .region_generation import level_dir
    return os.path.join(level_dir(world_dir, rid, level), PEOPLES_NAME)


# ---------------------------------------------------------------------------
# The working ground
# ---------------------------------------------------------------------------

#: What the working ground reads from the region's tiles.
TILE_NAMES = ("elevation", "land", "lake", "is_river", "discharge_mean_m3s", "temp_annual",
              "temp_warmest", "temp_coldest", "precip_annual", "aridity", "wetland_water",
              *(f"season_{s}_temperature" for s in ("midwinter", "spring", "midsummer", "autumn")))
#: What it reads from the world at each cell's place: continuous (bilinear)
#: and categorical (nearest).
WORLD_SMOOTH = ("soil_fertility", "soil_rockiness", "soil_drainage", "soil_depth_m", "canopy",
                "resource_development_potential", "resource_iron", "resource_copper",
                "resource_coal", "resource_precious", "resource_evaporites")
WORLD_NEAREST = ("biome_id", "realm", "farming_origin")


def work_step(steps: Sequence[rm.StepFrame], side_km: float) -> rm.StepFrame:
    """The coarsest step no coarser than the working ground aims at (with
    its slack); the finest when every step is coarser."""
    target = float(side_km) / WORK_CELLS * WORK_STEP_SLACK
    fitting = [sf for sf in steps if sf.frame.cell_km <= target]
    return fitting[0] if fitting else steps[-1]


def _pool(field: np.ndarray, k: int, how: str) -> np.ndarray:
    if k <= 1:
        return field
    h, w = (field.shape[0] // k) * k, (field.shape[1] // k) * k
    blocks = np.asarray(field)[:h, :w].reshape(h // k, k, w // k, k)
    if how == "any":
        return blocks.any(axis=(1, 3))
    if how == "max":
        return blocks.max(axis=(1, 3))
    if how == "majority":
        return blocks.mean(axis=(1, 3)) > 0.5
    return blocks.astype(np.float64).mean(axis=(1, 3)).astype(np.float32)


def _box_mean(field: np.ndarray, radius: int) -> np.ndarray:
    from .regional_refinement_places import _box_mean as box
    return box(field, radius)


def _sample_world(data, name: str, lat: np.ndarray, lon: np.ndarray, nearest: bool):
    """A world field at latitudes and longitudes: its nearest cell, or
    bilinear between the four round it (longitude wrapping)."""
    grid = np.asarray(data[name])
    gh, gw = grid.shape
    fr = (90.0 - lat) * gh / 180.0 - 0.5
    fc = ((lon + 180.0) % 360.0) * gw / 360.0 - 0.5
    if nearest:
        r = np.clip(np.rint(fr).astype(np.int64), 0, gh - 1)
        c = np.mod(np.rint(fc).astype(np.int64), gw)
        return grid[r, c]
    r0 = np.clip(np.floor(fr).astype(np.int64), 0, gh - 1)
    c0 = np.floor(fc).astype(np.int64)
    tr = np.clip(fr - r0, 0.0, 1.0)
    tc = fc - c0
    r1 = np.clip(r0 + 1, 0, gh - 1)
    c0, c1 = np.mod(c0, gw), np.mod(c0 + 1, gw)
    g = grid.astype(np.float64)
    top = g[r0, c0] * (1 - tc) + g[r0, c1] * tc
    bottom = g[r1, c0] * (1 - tc) + g[r1, c1] * tc
    return (top * (1 - tr) + bottom * tr).astype(np.float32)


class Ground:
    """A region's working ground: its fields on one nested step (pooled when
    large), where each cell lies on the plane, on the finest frame and on
    the world, and which cells are inside the region."""

    def __init__(self, world_dir: str, rid: str, level: str, plan: Optional[Mapping] = None):
        import cv2
        from .region_generation import level_fields
        spec = rm.read_spec(world_dir, rid)
        plan = plan or rm.plan_level(world_dir, spec, level)
        self.spec = spec
        self.plan = plan
        steps = plan["steps"]
        self.finest = steps[-1]
        self.shape_of_region = plan["shape"]
        self.side_km = float(plan["shape"].side_km)
        sf = work_step(steps, self.side_km)
        self.step = sf
        k = max(1, int(math.ceil(max(sf.frame.h, sf.frame.w) / MAX_WORK_CELLS)))
        self.pool = k
        how = {"land": "majority", "lake": "majority", "is_river": "any",
               "discharge_mean_m3s": "max", "wetland_water": "max"}
        # Read in bands of whole pooled rows, so a large step is never held
        # whole at its own cell size. A procedural step's climate is read
        # from the simulated step above, smoothly across its cells: each
        # band is read with two of those cells more on either side, so the
        # bands meet without a seam.
        rows = (sf.frame.h // k) * k
        band = k * max(1, BAND_CELLS // k)
        simulated = [s for s in steps[:sf.step + 1] if s.kind == "simulated"][-1]
        margin = 2 * (simulated.units // sf.units)
        parts: Dict[str, List[np.ndarray]] = {}
        for r0 in range(0, rows, band):
            r1 = min(rows, r0 + band)
            top, bottom = max(0, r0 - margin), min(sf.frame.h, r1 + margin)
            raw = level_fields(world_dir, rid, level, TILE_NAMES, step=sf.step, plan=plan,
                               window=(top, bottom, 0, sf.frame.w))
            for name, value in raw.items():
                value = np.asarray(value)[r0 - top:r1 - top]
                parts.setdefault(name, []).append(_pool(value, k, how.get(name, "mean")))
        self.fields = {name: np.concatenate(value, axis=0) for name, value in parts.items()}
        self.h, self.w = self.fields["elevation"].shape
        self.cell_km = float(sf.frame.cell_km) * k
        self.x_min_km = float(sf.frame.x_min_km)
        self.y_max_km = float(sf.frame.y_max_km)
        xs = self.x_min_km + (np.arange(self.w) + 0.5) * self.cell_km
        ys = self.y_max_km - (np.arange(self.h) + 0.5) * self.cell_km
        self.x, self.y = np.meshgrid(xs, ys)
        self.inside = np.asarray(self.shape_of_region.contains(self.x, self.y), dtype=bool)
        lat, lon = self.finest.frame.inverse_km(self.x, self.y)
        self.lat = np.nan_to_num(np.asarray(lat, dtype=np.float64))
        self.lon = np.nan_to_num(np.asarray(lon, dtype=np.float64))
        f = self.fields
        self.elevation = np.asarray(f["elevation"], dtype=np.float64)
        self.land = np.asarray(f["land"], dtype=bool)
        self.lake = np.asarray(f["lake"], dtype=bool) & self.land
        self.sea = ~self.land
        self.dry = self.land & ~self.lake
        self.river = np.asarray(f["is_river"], dtype=bool) & self.dry
        # A river's flow on the working ground: the largest within a cell,
        # as the step's own rivers may sit a cell off its coarser discharge.
        discharge = np.asarray(f["discharge_mean_m3s"], dtype=np.float32)
        near = cv2.dilate(discharge, np.ones((5, 5), np.uint8))
        self.discharge = np.where(self.river, np.maximum(near, 0.0), 0.0).astype(np.float64)
        self.river_width_m = np.where(self.river, np.maximum(4.0 * np.sqrt(self.discharge), 3.0),
                                      0.0)
        gy, gx = np.gradient(self.elevation, self.cell_km * 1000.0)
        self.slope = np.hypot(gy, gx)
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            self.world_grid = tuple(np.asarray(data["land"]).shape)
            self.world = {}
            for name in WORLD_SMOOTH:
                if name in data.files:
                    self.world[name] = _sample_world(data, name, self.lat, self.lon, False)
            for name in WORLD_NEAREST:
                if name in data.files:
                    self.world[name] = _sample_world(data, name, self.lat, self.lon, True)
        gh, gw = self.world_grid
        self.world_cell_km = math.pi * float(self.finest.frame.radius_km) / gh

    # -- where a working cell is ------------------------------------------

    def plane(self, r: float, c: float) -> Tuple[float, float]:
        return (self.x_min_km + (c + 0.5) * self.cell_km, self.y_max_km - (r + 0.5) * self.cell_km)

    def finest_cell(self, r: float, c: float) -> List[int]:
        x, y = self.plane(r, c)
        frame = self.finest.frame
        col = int(min(max(math.floor((x - frame.x_min_km) / frame.cell_km), 0), frame.w - 1))
        row = int(min(max(math.floor((frame.y_max_km - y) / frame.cell_km), 0), frame.h - 1))
        return [row, col]

    def fraction(self, r: float, c: float) -> List[float]:
        """A working cell's centre in fractions of the finest frame, as the
        region viewer places things."""
        x, y = self.plane(r, c)
        frame = self.finest.frame
        return [round((x - frame.x_min_km) / (frame.cell_km * frame.w), 6),
                round((frame.y_max_km - y) / (frame.cell_km * frame.h), 6)]

    def latlon(self, r: int, c: int) -> Tuple[float, float]:
        return round(float(self.lat[r, c]), 5), round(float(self.lon[r, c]), 5)

    def cell_of(self, lat: float, lon: float) -> Optional[Tuple[int, int]]:
        x, y = self.finest.frame.forward_km(np.array([lat]), np.array([lon]))
        x, y = float(x[0]), float(y[0])
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        c = int(math.floor((x - self.x_min_km) / self.cell_km))
        r = int(math.floor((self.y_max_km - y) / self.cell_km))
        return (r, c) if 0 <= r < self.h and 0 <= c < self.w else None


# ---------------------------------------------------------------------------
# Suitability: the world's rule on the fine ground
# ---------------------------------------------------------------------------

def suitability(ground: Ground, cfg, scale: Optional[Mapping[str, Any]]) -> Dict[str, np.ndarray]:
    """Each working cell's suitability (0..1, the world's scale) and the
    terms it is made of (world/civilization.py ``Civilization.score``)."""
    import cv2
    from .biome_traits import get_vocabulary
    g = ground
    f = g.fields
    km = g.cell_km
    t_ann = np.asarray(f["temp_annual"], dtype=np.float64)
    t_cold = np.asarray(f["temp_coldest"], dtype=np.float64)
    t_hot = np.asarray(f["temp_warmest"], dtype=np.float64)
    aridity = np.asarray(f["aridity"], dtype=np.float64)
    elev = g.elevation
    world = g.world

    # -- growing season ----------------------------------------------------
    temps = np.stack([np.asarray(f[name], dtype=np.float64) for name in f
                      if name.startswith("season_") and name.endswith("_temperature")])
    growing = (temps > 6.0).sum(axis=0) / max(1, temps.shape[0])
    season = growing * _smoothstep(40.0, 30.0, t_hot) * _smoothstep(-26.0, -4.0, t_cold)

    # -- water: a river's pull within a couple of km, scaled by the world's
    # own range of rivers -------------------------------------------------
    reach = max(1, int(round(2.0 / km)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1))
    nearby_q = cv2.dilate(g.discharge.astype(np.float32), kernel).astype(np.float64)
    river_log = np.log10(np.maximum(nearby_q * 31_557_600.0, 1.0))
    lo, hi = (scale or {}).get("river") or (float(river_log.min()), float(river_log.max()))
    used = {"river": [float(lo), float(hi)]}
    span = max(float(hi) - float(lo), 1e-9)
    river = _smoothstep(0.55, 0.95, (river_log - float(lo)) / span)
    # A stream of the fine ground that the world's scale does not reach still
    # waters a village: its own share, under the world's rivers.
    stream = np.where(nearby_q > 0, 0.35, 0.0)
    dist_river = cv2.distanceTransform((~g.river).astype(np.uint8), cv2.DIST_L2, 5) * km
    on_water = _smoothstep(1.5, 0.0, dist_river)
    river = np.maximum(river, stream) * np.maximum(on_water, 0.0)
    rain_ok = _smoothstep(0.55, 1.25, aridity) * _smoothstep(3.6, 2.2, aridity)
    irrigation = river * _smoothstep(1.15, 0.45, aridity) * _smoothstep(8.0, 19.0, t_ann)
    # The meeting of two rivers: a river cell with three or more round it.
    river_u8 = g.river.astype(np.uint8)
    neighbours = cv2.filter2D(river_u8, -1, np.ones((3, 3), np.float32),
                              borderType=cv2.BORDER_CONSTANT) - river_u8
    confluence = g.river & (neighbours >= 3)
    dist_meet = cv2.distanceTransform((~confluence).astype(np.uint8), cv2.DIST_L2, 5) * km
    meeting = _smoothstep(1.5, 0.0, dist_meet) if confluence.any() else np.zeros_like(elev)
    dist_lake = (cv2.distanceTransform((~g.lake).astype(np.uint8), cv2.DIST_L2, 5) * km
                 if g.lake.any() else np.full(elev.shape, np.inf))
    reliable = np.maximum(_smoothstep(1.5, 0.0, dist_river) * (nearby_q > 0.5),
                          _smoothstep(1.0, 0.0, dist_lake))

    # -- soil: the world's pedology, richer on a floodplain -----------------
    fertility = world.get("soil_fertility", np.full(elev.shape, 0.5))
    floodplain = _smoothstep(0.03, 0.004, g.slope) * _smoothstep(2.0, 0.0, dist_river) * (nearby_q > 1.0)
    soil = np.clip(np.asarray(fertility, dtype=np.float64) + 0.25 * floodplain, 0.0, 1.0)
    rock = np.asarray(world.get("soil_rockiness", np.zeros(elev.shape)), dtype=np.float64)
    drainage = np.asarray(world.get("soil_drainage", np.full(elev.shape, 0.7)), dtype=np.float64)
    depth = np.asarray(world.get("soil_depth_m", np.full(elev.shape, 1.0)), dtype=np.float64)
    workability = (1.0 - 0.72 * rock) * (0.55 + 0.45 * drainage) * _smoothstep(0.12, 0.85, depth)

    # -- terrain workability: fine slopes run steeper than a world cell's ----
    workable = _smoothstep(0.30, 0.03, g.slope) * _smoothstep(3600.0, 900.0, elev) * workability

    # -- sea access and harbours: shallow water sheltered by land round it --
    coast_dist = (cv2.distanceTransform(g.dry.astype(np.uint8) | g.lake.astype(np.uint8),
                                        cv2.DIST_L2, 5) * km)
    shelter = max(2, int(round(4.0 / km)))
    enclosure = _box_mean(g.land.astype(np.float64), shelter)
    shallow = g.sea & (elev > -60.0)
    sheltered = np.where(shallow, enclosure, 0.0)
    harbour = _box_mean(sheltered, max(1, int(round(1.0 / km))))
    # Measured from the shore: a cell on the water's edge stands a cell's
    # distance from the sea's centre.
    shore_km = np.maximum(coast_dist - km, 0.0)
    harbour = np.where(g.land, harbour, 0.0) * _smoothstep(2.0, 0.0, shore_km)
    sea_access = _smoothstep(8.0, 0.0, coast_dist) if g.sea.any() else np.zeros_like(elev)

    # -- defensible heights: a hilltop above the ground round it ------------
    hill = max(2, int(round(1.5 / km)))
    prominence = elev - _box_mean(elev, hill)
    defensible = _smoothstep(15.0, 120.0, prominence) * _smoothstep(0.45, 0.12, g.slope)
    resources = np.asarray(world.get("resource_development_potential", np.zeros(elev.shape)),
                           dtype=np.float64)

    # -- penalties: deep jungle, fever and soft ground ------------------------
    canopy = np.asarray(world.get("canopy", np.zeros(elev.shape)), dtype=np.float64)
    jungle = 1.0 - 0.30 * _smoothstep(0.75, 0.98, canopy) * _smoothstep(18.0, 25.0, t_ann)
    terrain = get_vocabulary(getattr(cfg, "biome_vocabulary", "terran"))
    biome = np.asarray(world.get("biome_id", np.zeros(elev.shape)), dtype=np.int64)
    disease = 1.0 - 0.22 * terrain.weight(biome, "fevered")
    disease *= 1.0 - 0.2 * terrain.weight(biome, "waterlogged")
    soft = 1.0 - 0.5 * (np.asarray(f["wetland_water"]) > 0)

    agriculture = season * soil * np.clip(rain_ok + cfg.irrigation_gain * irrigation, 0.0, 1.6)
    raw = (cfg.w_agriculture * agriculture
           + cfg.w_water * (0.5 * river + 0.5 * irrigation + 0.15 * reliable + 0.25 * meeting)
           + cfg.w_coast * (0.6 * harbour + 0.4 * sea_access)
           + cfg.w_terrain * workable
           + cfg.w_highland * defensible
           + cfg.w_season * season
           + cfg.w_resources * resources) * jungle * disease * soft
    raw = np.where(g.dry & g.inside, raw, 0.0)
    lo, hi = (scale or {}).get("raw") or (float(raw.min()), float(raw.max()))
    used["raw"] = [float(lo), float(hi)]
    out = np.clip((raw - float(lo)) / max(float(hi) - float(lo), 1e-9), 0.0, 1.0)
    out = np.where(g.dry & g.inside, out, 0.0)
    return {"suitability": out, "scale": used, "agriculture": agriculture, "river": river,
            "irrigation": irrigation, "meeting": meeting, "confluence": confluence,
            "harbour": harbour, "coast_km": coast_dist, "river_km": dist_river,
            "lake_km": dist_lake, "defensible": defensible, "prominence": prominence,
            "workable": workable, "season": season, "discharge_near": nearby_q}


# ---------------------------------------------------------------------------
# Settlements
# ---------------------------------------------------------------------------

class _Spacing:
    """Placed points of one tier, bucketed for quick distance tests (km)."""

    def __init__(self, bucket_km: float):
        self.bucket = max(float(bucket_km), 1e-6)
        self.cells: Dict[Tuple[int, int], List[Tuple[float, float]]] = {}

    def clear(self, x: float, y: float, radius: float) -> bool:
        b = self.bucket
        reach = int(math.ceil(radius / b))
        bx, by = int(math.floor(x / b)), int(math.floor(y / b))
        r2 = radius * radius
        for i in range(bx - reach, bx + reach + 1):
            for j in range(by - reach, by + reach + 1):
                for px, py in self.cells.get((i, j), ()):
                    if (px - x) ** 2 + (py - y) ** 2 < r2:
                        return False
        return True

    def add(self, x: float, y: float) -> None:
        key = (int(math.floor(x / self.bucket)), int(math.floor(y / self.bucket)))
        self.cells.setdefault(key, []).append((x, y))


def plan_spacing(relative: np.ndarray, usable: np.ndarray, cell_km: float) -> Dict[str, float]:
    """Each tier's spacing (km), so the region holds at most
    :data:`MAX_PLACES`: the hamlets thin first and are dropped (``inf``)
    when they would stand as far apart as villages; then villages and towns
    widen together, keeping the hierarchy's proportions."""
    area = cell_km * cell_km
    stretch_area = {}
    for tier in TIERS:
        good = usable & (relative >= TIER_FLOOR[tier])
        stretch = 1.0 + POOR_STRETCH * (1.0 - relative[good])
        stretch_area[tier] = float(np.sum(area / stretch ** 2))
    spacing = dict(TIER_SPACING_KM)

    def estimate(tier):
        s = spacing[tier]
        return 0.0 if not math.isfinite(s) else PACKING * stretch_area[tier] / (s * s)

    total = sum(estimate(t) for t in TIERS)
    if total <= MAX_PLACES:
        return spacing
    room = MAX_PLACES - estimate("town") - estimate("village")
    wanted = (spacing["hamlet"] * math.sqrt(estimate("hamlet") / room)) if room > 0 else math.inf
    if wanted <= 0.85 * spacing["village"]:
        spacing["hamlet"] = wanted
        return spacing
    spacing["hamlet"] = math.inf
    larger = estimate("town") + estimate("village")
    if larger > MAX_PLACES:
        widen = math.sqrt(larger / MAX_PLACES)
        spacing["town"] *= widen
        spacing["village"] *= widen
    return spacing


def _world_places(ground: Ground, summary: Mapping[str, Any], suit: np.ndarray,
                  capitals: set) -> List[Dict[str, Any]]:
    """The world's settlements inside the region, each sited on the best
    ground within a short reach of where the world put it."""
    from .continent_places import SETTLEMENT_GROUPS
    names = (summary.get("names") or {}).get("cities") or {}
    reach_km = min(WORLD_SITE_CELL_SHARE * ground.world_cell_km,
                   WORLD_SITE_SIDE_SHARE * ground.side_km)
    reach = max(1, int(round(reach_km / ground.cell_km)))
    gh, gw = ground.world_grid
    out = []
    for group, prefix, kind in SETTLEMENT_GROUPS:
        for index, row in enumerate(summary.get(group) or [], 1):
            if not isinstance(row, Mapping) or row.get("row") is None:
                continue
            place_id = f"{prefix}{index}"
            lat = 90.0 - (int(row["row"]) + 0.5) * 180.0 / gh
            lon = -180.0 + (int(row["col"]) + 0.5) * 360.0 / gw
            lat = float(row.get("lat", lat))
            lon = float(row.get("lon", lon))
            cell = ground.cell_of(lat, lon)
            if cell is None or not ground.inside[cell]:
                continue
            r, c = cell
            r0, r1 = max(0, r - reach), min(ground.h, r + reach + 1)
            c0, c1 = max(0, c - reach), min(ground.w, c + reach + 1)
            window = suit[r0:r1, c0:c1]
            rows, cols = np.mgrid[r0:r1, c0:c1]
            near = np.hypot(rows - r, cols - c) * ground.cell_km
            score = np.where(ground.dry[r0:r1, c0:c1] & ground.inside[r0:r1, c0:c1]
                             & (near <= reach_km + 1e-9), window - 0.5 * near / max(reach_km, 1e-6),
                             -np.inf)
            if not np.isfinite(score).any():
                continue
            at = int(np.argmax(score))
            rr, cc = int(rows.ravel()[at]), int(cols.ravel()[at])
            out.append({"id": place_id, "class": "capital" if place_id in capitals else kind,
                        "world_name": str(names.get(place_id) or row.get("name") or place_id),
                        "cell": (rr, cc), "port": bool(row.get("port")), "from_world": True,
                        "world_people": int(row.get("population") or 0),
                        "moved_km": round(math.hypot(rr - r, cc - c) * ground.cell_km, 2)})
    return out


def _plan_holds(held: Optional[Mapping[str, Any]], good: float) -> bool:
    if not isinstance(held, Mapping) or not isinstance(held.get("spacing"), Mapping):
        return False
    try:
        kept = float(held["good"])
    except (KeyError, TypeError, ValueError):
        return False
    return abs(good - kept) <= HOLD_MARGIN * max(kept, 1e-6)


#: A drawn town is sited on the best dry ground within this many working
#: cells of where it was drawn (a town drawn on its coast may fall a cell
#: into the sea at the working step).
DRAWN_SITE_CELLS = 3


def _drawn_places(world_dir: str, ground: Ground, suit: np.ndarray
                  ) -> Optional[List[Dict[str, Any]]]:
    """The towns drawn on a region's own map as its major places, each on
    dry ground beside where it was drawn, keeping the author's names (as a
    world's own settlements keep theirs); or ``None`` for a region without
    a drawing."""
    from .region_drawing import load, plane_of, region_path
    meta = ground.spec.get("drawing")
    if not isinstance(meta, Mapping):
        return None
    sheet = load(region_path(world_dir, ground.spec["id"]), meta["digest"])
    out = []
    taken = set()
    reach = DRAWN_SITE_CELLS
    for index, city in enumerate(sheet.get("cities") or [], 1):
        x, y = plane_of(city["u"], city["v"], sheet["width_km"], sheet["height_km"])
        c = int(math.floor((float(x) - ground.x_min_km) / ground.cell_km))
        r = int(math.floor((ground.y_max_km - float(y)) / ground.cell_km))
        if not (0 <= r < ground.h and 0 <= c < ground.w):
            continue
        r0, r1 = max(0, r - reach), min(ground.h, r + reach + 1)
        c0, c1 = max(0, c - reach), min(ground.w, c + reach + 1)
        rows, cols = np.mgrid[r0:r1, c0:c1]
        near = np.hypot(rows - r, cols - c)
        score = np.where(ground.dry[r0:r1, c0:c1] & ground.inside[r0:r1, c0:c1],
                         suit[r0:r1, c0:c1] * 0.05 - near, -np.inf)
        # Two towns of a crowded map never share a cell.
        for row, column in taken:
            if r0 <= row < r1 and c0 <= column < c1:
                score[row - r0, column - c0] = -np.inf
        if not np.isfinite(score).any():
            continue
        at = int(np.argmax(score))
        rr, cc = int(rows.ravel()[at]), int(cols.ravel()[at])
        taken.add((rr, cc))
        out.append({"id": f"ra{index}",
                    "class": "capital" if city.get("kind") == "capital" else "city",
                    "world_name": str(city["name"]), "cell": (rr, cc), "port": False,
                    "from_world": True, "drawn": True,
                    "moved_km": round(math.hypot(rr - r, cc - c) * ground.cell_km, 2)})
    return out


def place_settlements(ground: Ground, suit: Mapping[str, np.ndarray], seed: int,
                      world_places: Sequence[Dict[str, Any]],
                      held: Sequence[Dict[str, Any]] = (),
                      plan: Optional[Mapping[str, Any]] = None,
                      wild: bool = False) -> Dict[str, Any]:
    """The region's places: the world's first, then towns, villages and
    hamlets best ground first at their spacing, then castles. A ``wild``
    land has hamlets alone, far apart (:data:`WILD_HAMLET_SPACING_KM`),
    and no castles.

    Settled again after an edit, ``held`` are the places that stand where
    they stood (:func:`hold_places`): each is placed first in its tier and
    the rest are sited round them; ``plan`` is the last settling's good
    ground and spacing, kept while the good ground moved by less than
    :data:`HOLD_MARGIN`."""
    s = suit["suitability"]
    usable = ground.dry & ground.inside
    good = float(np.percentile(s[usable], 95)) if usable.any() else 0.0
    floors = dict(TIER_FLOOR)
    if wild:
        relative = np.clip(s / max(good, 1e-6), 0.0, 1.0)
        floors["hamlet"] = WILD_HAMLET_FLOOR
        # Wider still where even that many would pass MAX_PLACES.
        room = usable & (relative >= WILD_HAMLET_FLOOR)
        stretch = 1.0 + POOR_STRETCH * (1.0 - relative[room])
        reach = float(np.sum(ground.cell_km ** 2 / stretch ** 2))
        hamlet = max(WILD_HAMLET_SPACING_KM, math.sqrt(PACKING * reach / MAX_PLACES))
        spacing = {"town": math.inf, "village": math.inf, "hamlet": hamlet}
    elif _plan_holds(plan, good):
        good = float(plan["good"])
        relative = np.clip(s / max(good, 1e-6), 0.0, 1.0)
        spacing = {tier: (math.inf if plan["spacing"].get(tier) is None
                          else float(plan["spacing"][tier])) for tier in TIERS}
    else:
        relative = np.clip(s / max(good, 1e-6), 0.0, 1.0)
        spacing = plan_spacing(relative, usable, ground.cell_km)
    km = ground.cell_km
    taken = np.zeros(s.shape, dtype=bool)
    structures = {tier: _Spacing(spacing[tier] if math.isfinite(spacing[tier]) else 1.0)
                  for tier in TIERS}
    places: List[Dict[str, Any]] = []

    def put(place, tier):
        r, c = place["cell"]
        x, y = c * km, r * km
        structures[tier].add(x, y)
        taken[r, c] = True
        place["tier"] = tier
        places.append(place)

    for place in held:
        if place["tier"] != "castle":
            put(dict(place), place["tier"])
    for place in world_places:
        put(dict(place), "town")

    # A fixed jitter per cell, so ties between equal ground break the same way.
    rows, cols = np.nonzero(usable)
    jitter = np.array([(_hash32(seed, "site", int(r), int(c)) % 10007) / 10007.0
                       for r, c in zip(rows.tolist(), cols.tolist())]) if len(rows) else np.zeros(0)
    for tier in TIERS:
        base = spacing[tier]
        if not math.isfinite(base):
            continue
        floor = floors[tier]
        rel = relative[rows, cols]
        pick = rel >= floor
        score = rel * (1.0 + 0.2 * (jitter - 0.5))
        order = np.lexsort((cols[pick], rows[pick], -score[pick]))
        cand_r, cand_c, cand_rel = rows[pick][order], cols[pick][order], rel[pick][order]
        larger = TIERS[:TIERS.index(tier)]
        for r, c, value in zip(cand_r.tolist(), cand_c.tolist(), cand_rel.tolist()):
            if taken[r, c]:
                continue
            radius = base * (1.0 + POOR_STRETCH * (1.0 - value))
            x, y = c * km, r * km
            if not structures[tier].clear(x, y, radius):
                continue
            if any(not structures[t].clear(x, y, OTHER_TIER_SHARE * radius) for t in larger):
                continue
            put({"cell": (r, c), "from_world": False}, tier)
    if wild:
        # No lord holds wild land: it has no castles.
        return {"places": places, "spacing": spacing, "good": good, "relative": relative}
    # Castles: defensible heights near settled ground, crossings, coasts and
    # the world's realm borders.
    towns = sum(1 for p in places if p["tier"] == "town")
    want = max(1 if ground.side_km < 30 else 2, int(round(CASTLES_PER_TOWN * towns)))
    castle_spacing = 0.7 * spacing["town"]
    structures["castle"] = _Spacing(castle_spacing)
    # A castle stands apart from the towns and villages it guards, within
    # reach of them.
    settled = np.zeros(s.shape, dtype=np.uint8)
    for place in places:
        if place["tier"] in ("town", "village"):
            settled[place["cell"]] = 1
    near_settled = cv2_distance(~settled.astype(bool)) * km
    realm = np.asarray(ground.world.get("realm", np.full(s.shape, -1)), dtype=np.int64)
    border = np.zeros(s.shape, dtype=bool)
    border[:, 1:] |= realm[:, 1:] != realm[:, :-1]
    border[1:, :] |= realm[1:, :] != realm[:-1, :]
    border &= usable
    near_border = (cv2_distance(~border) * km) if border.any() else np.full(s.shape, np.inf)
    crossing = _smoothstep(1.5, 0.0, suit["river_km"])
    headland = _smoothstep(1.0, 0.0, suit["coast_km"]) * (suit["prominence"] > 10.0)
    fort_score = (0.55 * suit["defensible"] + 0.25 * crossing + 0.2 * headland
                  + 0.3 * _smoothstep(6.0, 0.0, near_border)) \
        * _smoothstep(3.0 * spacing["village"] if math.isfinite(spacing["village"]) else 15.0,
                      0.0, near_settled)
    fort_score = np.where(usable & ~taken & (near_settled >= CASTLE_APART_KM), fort_score, 0.0)
    flat = np.argsort(-fort_score.ravel(), kind="stable")
    count = 0
    for place in held:
        if place["tier"] == "castle":
            put(dict(place), "castle")
            count += 1
    for index in flat.tolist():
        if count >= want or fort_score.flat[index] <= 0.05:
            break
        r, c = divmod(index, ground.w)
        x, y = c * km, r * km
        if not structures["castle"].clear(x, y, castle_spacing):
            continue
        if not structures["town"].clear(x, y, 0.3 * spacing["town"]):
            continue
        put({"cell": (r, c), "from_world": False}, "castle")
        count += 1
    return {"places": places, "spacing": spacing, "good": good, "relative": relative}


def _world_edits(world_dir: str) -> Dict[str, Any]:
    """What the world was last rebuilt with, for telling which edits changed
    since a settling (:func:`edit_reach`): each height edit by its id, the
    rest of the edits and the settings as digests."""
    from .manifest import read_json
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    nudges = {}
    for number, op in enumerate(overrides.get("elevation_nudges") or []):
        if isinstance(op, Mapping):
            nudges[str(op.get("id") or f"#{number}")] = _key(op)
    # Story pins settle nothing on a region map.
    rest = {k: v for k, v in overrides.items() if k not in ("elevation_nudges", "custom_pois")}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    settings = {k: v for k, v in config.items() if k != "made_with"
                and not (isinstance(v, str) and os.path.isabs(v))}
    return {"nudges": nudges, "rest": _key(rest), "settings": _key(settings)}


def _edit_discs(op: Mapping[str, Any], coarse_km: float = 0.0
                ) -> Optional[List[Tuple[float, float, float]]]:
    """Discs (lat, lon, radius km) an edit's height change lies within, or
    None when it has no place of its own. A stroke's path is filled in
    between its points; a filled shape is held to a disc round its points.
    An edit painted on the World map moves whole world cells, which a region
    reads smoothly across: its discs grow by ``coarse_km``, one world cell. A
    stroke painted on a finer map (a ``fold``) keeps its shape there."""
    try:
        brush = float(op["radius_km"])
        if not op.get("path"):
            # A brush: its long axis when it is drawn out.
            brush *= max(1.0, float(op.get("aspect") or 1.0))
        radius = brush + (0.0 if str(op.get("mode") or "") == "fold" else float(coarse_km))
        if op.get("path"):
            path = [(float(p["lat"]), float(p["lon"])) for p in op.get("path") or []]
            if not path:
                return None
            if str(op.get("fill") or "line") == "polygon":
                lat0 = sum(p[0] for p in path) / len(path)
                lon0 = path[0][1] + sum(((p[1] - path[0][1] + 180.0) % 360.0) - 180.0
                                        for p in path) / len(path)
                span = max(_km((lat0, lon0), p) for p in path)
                return [(lat0, lon0, span + radius)]
            discs = [(path[0][0], path[0][1], radius)]
            for (lat_a, lon_a), (lat_b, lon_b) in zip(path, path[1:]):
                steps = min(200, max(1, int(math.ceil(_km((lat_a, lon_a), (lat_b, lon_b))
                                                      / max(radius * 0.5, 0.5)))))
                dlon = ((lon_b - lon_a + 180.0) % 360.0) - 180.0
                for k in range(1, steps + 1):
                    t = k / steps
                    discs.append((lat_a + t * (lat_b - lat_a), lon_a + t * dlon, radius))
            return discs
        return [(float(op["lat"]), float(op["lon"]), radius)]
    except (KeyError, TypeError, ValueError):
        return None


def _km(a: Tuple[float, float], b: Tuple[float, float], radius_km: float = 6371.0) -> float:
    lat_a, lon_a, lat_b, lon_b = (math.radians(v) for v in (*a, *b))
    h = (math.sin((lat_b - lat_a) / 2) ** 2
         + math.cos(lat_a) * math.cos(lat_b) * math.sin((lon_b - lon_a) / 2) ** 2)
    return 2.0 * radius_km * math.asin(min(1.0, math.sqrt(h)))


def edit_reach(world_dir: str, previous: Optional[Mapping[str, Any]], radius_km: float,
               coarse_km: float = 0.0
               ) -> Optional[Callable[[np.ndarray, np.ndarray], np.ndarray]]:
    """Which places an edit since the last settling reaches, as a test of
    latitudes and longitudes; None when that cannot be told.

    It can be told when the settings and every edit but the height edits are
    as they were, at least one height edit was added or changed, none taken
    back, and each has a place of its own (:func:`_edit_discs`; ``coarse_km``
    is one world cell). A place reached lies within :data:`REACH_MARGIN_KM`
    past one's radius.
    """
    seen = (previous or {}).get("world_edits") if isinstance(previous, Mapping) else None
    if not isinstance(seen, Mapping):
        return None
    now = _world_edits(world_dir)
    if seen.get("rest") != now["rest"] or seen.get("settings") != now["settings"]:
        return None
    before, after = dict(seen.get("nudges") or {}), now["nudges"]
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    if not changed:
        return None
    from .manifest import read_json
    ops = {str(op.get("id") or f"#{n}"): op for n, op in enumerate(
        (read_json(os.path.join(world_dir, "overrides.json"), {}) or {}).get("elevation_nudges")
        or []) if isinstance(op, Mapping)}
    discs: List[Tuple[float, float, float]] = []
    for k in changed:
        # An edit taken back is not here to say where it was (taken back
        # whole, the region is settled as it was: ``_remember``).
        found = _edit_discs(ops[k], coarse_km) if k in ops else None
        if found is None:
            return None
        discs.extend(found)

    def reached(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        lat = np.radians(np.asarray(lat, dtype=np.float64))
        lon = np.radians(np.asarray(lon, dtype=np.float64))
        out = np.zeros(lat.shape, dtype=bool)
        for d_lat, d_lon, d_radius in discs:
            a, b = math.radians(d_lat), math.radians(d_lon)
            h = (np.sin((lat - a) / 2) ** 2
                 + np.cos(lat) * math.cos(a) * np.sin((lon - b) / 2) ** 2)
            km = 2.0 * float(radius_km) * np.arcsin(np.minimum(1.0, np.sqrt(h)))
            out |= km <= d_radius + REACH_MARGIN_KM
        return out

    return reached


#: How many working cells a place out of an edit's reach may step to dry
#: ground when its own cell went under a lake or the sea.
DRY_STEP_CELLS = 3


def _dry_beside(usable: np.ndarray, r: int, c: int, taken: set) -> Optional[Tuple[int, int]]:
    """The nearest usable cell within :data:`DRY_STEP_CELLS` of (r, c) no
    place holds, nearest first and then by row and column; None if none."""
    h, w = usable.shape
    best = None
    for dr in range(-DRY_STEP_CELLS, DRY_STEP_CELLS + 1):
        for dc in range(-DRY_STEP_CELLS, DRY_STEP_CELLS + 1):
            rr, cc = r + dr, c + dc
            if not (0 <= rr < h and 0 <= cc < w) or not usable[rr, cc] or (rr, cc) in taken:
                continue
            key = (dr * dr + dc * dc, rr, cc)
            if best is None or key < best:
                best = key
    return None if best is None else (best[1], best[2])


def hold_places(previous: Optional[Mapping[str, Any]], ground: Ground,
                suit: Mapping[str, np.ndarray],
                reach: Optional[Callable[[np.ndarray, np.ndarray], np.ndarray]] = None
                ) -> List[Dict[str, Any]]:
    """The places of the last settling that stand where they stood: on the
    same working ground, still dry and inside the region and above their
    tier's floor, their suitability fallen by less than :data:`HOLD_MARGIN`
    and their height within :data:`HOLD_HEIGHT_M` of what they were settled
    on. ``reach`` (:func:`edit_reach`) says which places the edits since
    reach; one it does not reach stands on any dry ground inside the region,
    stepping up to :data:`DRY_STEP_CELLS` to it when a lake or the sea took its cell.
    Each keeps its id, its name and how it was named."""
    if not isinstance(previous, Mapping) or previous.get("algorithm") != PEOPLES_ALGORITHM:
        return []
    work = previous.get("work") or {}
    if [work.get("step"), work.get("pool"), work.get("width"), work.get("height")] != \
            [ground.step.step, ground.pool, ground.w, ground.h]:
        return []
    usable = ground.dry & ground.inside
    s = suit["suitability"]
    # Each tier's floor is a share of the good ground it was settled on.
    try:
        good = float((previous.get("settle") or {})["good"])
        relative = np.clip(s / max(good, 1e-6), 0.0, 1.0)
    except (KeyError, TypeError, ValueError):
        relative = None
    rows = list(previous.get("places") or [])
    reached = np.ones(len(rows), dtype=bool)
    if reach is not None and rows:
        try:
            reached = reach(np.array([float(row["lat"]) for row in rows]),
                            np.array([float(row["lon"]) for row in rows]))
        except (KeyError, TypeError, ValueError):
            reached = np.ones(len(rows), dtype=bool)
    out = []
    # Where the last settling's places stood: a place stepping to dry ground
    # never steps onto another's cell.
    taken = {tuple(row["work_cell"]) for row in rows if isinstance(row.get("work_cell"), list)}
    for row, in_reach in zip(rows, reached.tolist()):
        try:
            r, c = (int(v) for v in row["work_cell"])
            was = float(row["suitability"])
            height = float(row["height_m"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= r < ground.h and 0 <= c < ground.w):
            continue
        if not usable[r, c]:
            # Out of reach, a place whose cell a moved lake or shore took
            # steps onto the nearest dry ground beside it.
            near = None if in_reach else _dry_beside(usable, r, c, taken)
            if near is None:
                continue
            r, c = near
        # A crowned capital was settled as a town and is ranked up again.
        tier = "town" if row.get("from_world") or row.get("crowned") else str(row.get("class"))
        if in_reach and tier in TIER_FLOOR and relative is not None \
                and relative[r, c] < TIER_FLOOR[tier]:
            continue
        if in_reach and was - float(s[r, c]) > HOLD_MARGIN * max(was, 0.05) + 0.0015:
            continue
        if in_reach and abs(float(ground.elevation[r, c]) - height) > HOLD_HEIGHT_M:
            continue
        from_world = bool(row.get("from_world"))
        place = {"id": str(row["id"]), "cell": (r, c), "from_world": from_world,
                 "tier": tier, "held": True,
                 "name": str(row["name"]), "naming": row.get("naming") or {"name": row["name"]},
                 "port": bool(row.get("port")), "was_crowned": bool(row.get("crowned"))}
        if from_world:
            place["class"] = str(row["class"])
            place["world_name"] = str(row["name"])
            place["world_people"] = int(row.get("world_people") or 0)
            place["drawn"] = bool(row.get("drawn"))
            place["moved_km"] = row.get("moved_km", 0.0)
        taken.add((r, c))
        out.append(place)
    return out


def _history_path(world_dir: str, rid: str, level: str, key: str) -> str:
    from .region_generation import level_dir
    return os.path.join(level_dir(world_dir, rid, level), HISTORY_DIR, f"{key[:24]}.json")


def _remember(world_dir: str, rid: str, level: str, record: Mapping[str, Any]) -> None:
    """Keep a settled record by its inputs, the last :data:`HISTORY_KEPT`."""
    path = _history_path(world_dir, rid, level, record["inputs"])
    _write(path, record)
    folder = os.path.dirname(path)
    kept = sorted((os.path.join(folder, name) for name in os.listdir(folder)
                   if name.endswith(".json")), key=os.path.getmtime)
    for old in kept[:-HISTORY_KEPT]:
        os.remove(old)


def cv2_distance(mask: np.ndarray) -> np.ndarray:
    """Distance in cells from each cell to the nearest False cell of ``mask``."""
    import cv2
    return cv2.distanceTransform(np.asarray(mask, dtype=np.uint8), cv2.DIST_L2, 5)


def populations(ground: Ground, suit: Mapping[str, np.ndarray], places: List[Dict[str, Any]],
                spacing: Optional[Mapping[str, float]] = None) -> Dict[str, Any]:
    """Each place's people: its farmed catchment, a town's market over the
    places that look to it, the world's settlements at least their world's
    size; castles their household and garrison."""
    import cv2
    s = suit["suitability"]
    usable = ground.dry & ground.inside
    area = ground.cell_km ** 2
    farm = [p for p in places if p["tier"] != "castle"]
    mask = np.ones(s.shape, dtype=np.uint8)
    for p in farm:
        mask[p["cell"]] = 0
    _distance, labels = cv2.distanceTransformWithLabels(mask, cv2.DIST_L2, 5,
                                                        labelType=cv2.DIST_LABEL_PIXEL)
    # Label k is the k-th zero pixel in row order (OpenCV's numbering).
    zero = np.flatnonzero(mask.ravel() == 0)
    owner_of_label = np.full(int(labels.max()) + 1, -1, dtype=np.int64)
    by_cell = {p["cell"][0] * ground.w + p["cell"][1]: i for i, p in enumerate(farm)}
    owner_of_label[labels.ravel()[zero]] = [by_cell[int(z)] for z in zero]
    owner = owner_of_label[labels]
    # Farmed ground by the region's own measure of good ground, at a density
    # that follows how good the region's best ground is on the world's scale:
    # a poor upland county holds fewer people on its best fields than a rich
    # plain does on its.
    good = float(np.percentile(s[usable], 95)) if usable.any() else 0.0
    relative = np.clip(s / max(good, 1e-6), 0.0, 1.0)
    level = min(max(good / 0.6, 0.3), 1.2)
    weights = np.where(usable, relative * area, 0.0)
    held = owner.ravel() >= 0
    farmed = np.bincount(owner.ravel()[held], weights=weights.ravel()[held], minlength=len(farm))
    rural = RURAL_DENSITY * level * farmed
    # A region too large to show its hamlets still has them: a place shown
    # holds only the share of its ground's people a place at the smallest
    # spacing would, the rest live in farms and hamlets the map leaves out
    # (and still trade at the market).
    smallest = min((v for v in (spacing or {}).values() if math.isfinite(v)),
                   default=TIER_SPACING_KM["hamlet"])
    shown = min(1.0, (TIER_SPACING_KM["hamlet"] / smallest) ** 2)
    # Each smaller place looks to its nearest larger one: a hamlet to its
    # village for its church and mill, every place to its market town.
    market = np.zeros(len(farm))
    for centre, share, served in (("town", MARKET_SHARE, ("village", "hamlet")),
                                  ("village", VILLAGE_SHARE, ("hamlet",))):
        hubs = [i for i, p in enumerate(farm) if p["tier"] == centre]
        if not hubs:
            continue
        hub_xy = np.array([farm[i]["cell"] for i in hubs], dtype=float)
        for i, p in enumerate(farm):
            if p["tier"] not in served:
                continue
            d = np.hypot(hub_xy[:, 0] - p["cell"][0], hub_xy[:, 1] - p["cell"][1])
            market[hubs[int(np.argmin(d))]] += share * rural[i]
    trade = 1.0 + 0.6 * suit["harbour"] + 0.4 * _smoothstep(5.0, 200.0, suit["discharge_near"])
    for i, p in enumerate(farm):
        r, c = p["cell"]
        own = {"town": TOWN_OWN, "village": VILLAGE_OWN}.get(p["tier"], HAMLET_OWN)
        value = own * shown * rural[i] + market[i]
        if p["tier"] == "town":
            value *= float(trade[r, c])
        lo, hi = POPULATION_BOUNDS[p["tier"]]
        p["population"] = int(round(min(max(value, lo), hi)))
    largest = max([p["population"] for p in farm if p["tier"] == "town" and not p["from_world"]],
                  default=POPULATION_BOUNDS["town"][0])
    for p in farm:
        if p["from_world"]:
            least, times = WORLD_POPULATION.get(p["class"], WORLD_POPULATION["town"])
            # The people the World map gives it (world/settlement_population.py),
            # so the region and the world agree on a city's size.
            p["population"] = int(max(p["population"], least, round(times * largest),
                                      int(p.get("world_people") or 0)))
    for p in places:
        if p["tier"] == "castle":
            r, c = p["cell"]
            lo, hi = POPULATION_BOUNDS["castle"]
            p["population"] = int(round(lo + (hi - lo) * 0.25 * (1.0 + 3.0 * float(
                suit["defensible"][r, c]))))
    return {"people": int(round(float(rural.sum()))), "shown_share": round(shown, 3)}


def rank_size(populations_list: Sequence[int]) -> Dict[str, Any]:
    """The rank-size check: the slope of log population on log rank (Zipf's
    rule has it near -1) and how well a line fits."""
    values = np.sort(np.asarray([p for p in populations_list if p > 0], dtype=float))[::-1]
    if len(values) < 3:
        return {"places": int(len(values)), "slope": None, "r2": None}
    x = np.log10(np.arange(1, len(values) + 1))
    y = np.log10(values)
    slope, intercept = np.polyfit(x, y, 1)
    fit = slope * x + intercept
    r2 = 1.0 - float(np.sum((y - fit) ** 2)) / max(float(np.sum((y - y.mean()) ** 2)), 1e-12)
    return {"places": int(len(values)), "slope": round(float(slope), 3), "r2": round(r2, 3),
            "largest": int(values[0]), "median": int(np.median(values))}


# ---------------------------------------------------------------------------
# Least-cost spreads
# ---------------------------------------------------------------------------

def spread(cost: np.ndarray, passable: np.ndarray, sources: Sequence[Tuple[int, int]],
           cell_km: float, zone: Optional[np.ndarray] = None,
           source_zone: Optional[Sequence[int]] = None):
    """A least-cost spread from every source at once over an 8-connected
    grid (no corner cutting): each cell's cost from its nearest source, the
    source it belongs to and the cell it was reached from. With ``zone``, a
    source claims only cells of its own zone. Ties break by cell index."""
    h, w = cost.shape
    n = h * w
    flat_cost = np.asarray(cost, dtype=np.float64).ravel().tolist()
    ok = np.asarray(passable, dtype=bool).ravel().tolist()
    zones = None if zone is None else np.asarray(zone).ravel().tolist()
    dist = [math.inf] * n
    owner = [-1] * n
    parent = [-1] * n
    heap = []
    for index, (r, c) in enumerate(sources):
        cell = int(r) * w + int(c)
        if not ok[cell] or dist[cell] == 0.0:
            continue
        dist[cell] = 0.0
        owner[cell] = index
        heap.append((0.0, cell))
    heapq.heapify(heap)
    straight = cell_km
    diagonal = cell_km * math.sqrt(2.0)
    claims = None if source_zone is None else list(source_zone)
    while heap:
        here, cell = heapq.heappop(heap)
        if here > dist[cell]:
            continue
        r, c = divmod(cell, w)
        mine = owner[cell]
        own_zone = None if claims is None else claims[mine]
        half = 0.5 * flat_cost[cell]
        for dr, dc in STEPS8:
            rr, cc = r + dr, c + dc
            if rr < 0 or rr >= h or cc < 0 or cc >= w:
                continue
            other = rr * w + cc
            if not ok[other]:
                continue
            if own_zone is not None and zones[other] != own_zone:
                continue
            if dr and dc:
                if not ok[r * w + cc] or not ok[rr * w + c]:
                    continue
                step = diagonal
            else:
                step = straight
            value = here + step * (half + 0.5 * flat_cost[other])
            if value < dist[other]:
                dist[other] = value
                owner[other] = mine
                parent[other] = cell
                heapq.heappush(heap, (value, other))
    return (np.array(dist).reshape(h, w), np.array(owner, dtype=np.int64).reshape(h, w),
            np.array(parent, dtype=np.int64))


def _trace(parent: np.ndarray, cell: int) -> List[int]:
    out = [int(cell)]
    while parent[out[-1]] >= 0:
        out.append(int(parent[out[-1]]))
    return out


def neighbour_edges(dist: np.ndarray, owner: np.ndarray, cost: np.ndarray, passable: np.ndarray,
                    cell_km: float) -> Dict[Tuple[int, int], Tuple[float, int, int]]:
    """Where two places' spreads meet: for each pair of neighbours, the
    cheapest road between them and the two cells it crosses between them."""
    h, w = dist.shape
    best: Dict[Tuple[int, int], Tuple[float, int, int]] = {}
    flat = np.arange(h * w).reshape(h, w)
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a = (slice(0, h - dr), slice(max(0, -dc), w - max(0, dc)))
        b = (slice(dr, h), slice(max(0, dc), w - max(0, -dc)))
        valid = passable[a] & passable[b] & (owner[a] >= 0) & (owner[b] >= 0) & (owner[a] != owner[b])
        if dr and dc:
            side_a = (slice(0, h - dr), slice(max(0, dc), w - max(0, -dc)))
            side_b = (slice(dr, h), slice(max(0, -dc), w - max(0, dc)))
            valid &= passable[side_a] & passable[side_b]
        if not valid.any():
            continue
        step = cell_km * (math.sqrt(2.0) if dr and dc else 1.0)
        weight = (dist[a] + dist[b] + step * 0.5 * (cost[a] + cost[b]))[valid]
        oa, ob = owner[a][valid], owner[b][valid]
        ca, cb = flat[a][valid], flat[b][valid]
        order = np.lexsort((ca, weight))
        for k in order.tolist():
            i, j = int(oa[k]), int(ob[k])
            key = (min(i, j), max(i, j))
            if key in best and best[key][0] <= weight[k]:
                continue
            first, second = (int(ca[k]), int(cb[k])) if i < j else (int(cb[k]), int(ca[k]))
            best[key] = (float(weight[k]), first, second)
    return best


def relative_neighbourhood(edges: Mapping[Tuple[int, int], Tuple[float, int, int]]):
    """The edges no third place undercuts: an edge goes when both its ends
    lie nearer a common neighbour than each other. Keeps every component
    joined (each removed edge is bridged by two cheaper ones)."""
    near: Dict[int, Dict[int, float]] = {}
    for (i, j), (weight, _a, _b) in edges.items():
        near.setdefault(i, {})[j] = weight
        near.setdefault(j, {})[i] = weight
    kept = {}
    for (i, j), row in sorted(edges.items()):
        weight = row[0]
        common = set(near.get(i, {})) & set(near.get(j, {}))
        if any(max(near[i][k], near[j][k]) < weight for k in common):
            continue
        kept[(i, j)] = row
    return kept


def _graph_paths(count: int, edges: Iterable[Tuple[int, int, float]], sources: Sequence[int]):
    """Shortest paths over the place graph from ``sources`` at once: each
    node's cost and the edge-node it was reached from."""
    from .graph_routes import shortest_paths
    near: Dict[int, List[Tuple[int, float]]] = {}
    for i, j, weight in edges:
        near.setdefault(i, []).append((j, weight))
        near.setdefault(j, []).append((i, weight))
    for row in near.values():
        row.sort()
    routes = shortest_paths(count, sources, lambda node: near.get(node, ()))
    return routes.distance, routes.previous


def crossing_kind(width_m: float, rank: str) -> str:
    """How a road of ``rank`` (main_road, road or track) crosses a river
    ``width_m`` wide: a ferry over a broad river, a ford over a stream (a
    track fords a wider one), a bridge over the rest. Continent maps cross
    their rivers by the same rule (world/continent_peoples.py)."""
    if width_m >= FERRY_MIN_M:
        return "ferry"
    if width_m <= FORD_MAX_M and rank != "main_road":
        return "ford"
    if width_m <= TRACK_FORD_MAX_M and rank == "track":
        return "ford"
    return "bridge"


def route_roads(ground: Ground, suit: Mapping[str, np.ndarray], places: List[Dict[str, Any]]
                ) -> Dict[str, Any]:
    """Roads and tracks between the places on the fine ground, ranked, with
    their crossings; harbours on the coast."""
    from .regional_refinement_places import road_cost
    km = ground.cell_km
    crossing = np.where(ground.river, 1.0 + ground.river_width_m / 30.0, 0.0)
    dx = np.full(ground.h, km)
    cost = road_cost(ground.elevation, ground.dry, np.zeros_like(ground.dry), crossing, km, dx)
    cost = np.where(ground.river, cost + ROAD_CROSSING_COST * (ground.river_width_m / 30.0), cost)
    passable = ground.dry & ground.inside
    sources = [p["cell"] for p in places]
    dist, owner, parent = spread(cost, passable, sources, km)
    edges = relative_neighbourhood(neighbour_edges(dist, owner, cost, passable, km))
    pairs = sorted(edges)
    weights = [(i, j, edges[(i, j)][0]) for i, j in pairs]
    index_of = {pair: k for k, pair in enumerate(pairs)}
    rank = ["track"] * len(pairs)
    is_town = [p["tier"] == "town" for p in places]
    towns = [i for i, t in enumerate(is_town) if t]

    def edges_on(previous: np.ndarray, node: int) -> List[int]:
        out = []
        while previous[node] >= 0:
            back = int(previous[node])
            out.append(index_of[(min(back, node), max(back, node))])
            node = back
        return out

    # Main roads: between towns no third town lies nearer both (by road).
    trees = {t: _graph_paths(len(places), weights, [t]) for t in towns}
    for a in towns:
        for b in towns:
            if b <= a:
                continue
            d_ab = trees[a][0][b]
            if not math.isfinite(d_ab):
                continue
            if any(max(trees[a][0][c], trees[b][0][c]) < d_ab for c in towns if c not in (a, b)):
                continue
            for k in edges_on(trees[a][1], b):
                rank[k] = "main_road"
    # Roads: each village's way to its nearest town.
    if towns:
        _cost, previous = _graph_paths(len(places), weights, towns)
        for i, p in enumerate(places):
            if p["tier"] in ("village", "town"):
                for k in edges_on(previous, i):
                    if rank[k] == "track":
                        rank[k] = "road"
    kinds = {"main_road": "trunk", "road": "spur", "track": "track"}
    river = ground.river.ravel()
    width = ground.river_width_m.ravel()
    roads, crossings = [], []
    for k, (i, j) in enumerate(pairs):
        _weight, a, b = edges[(i, j)]
        cells = _trace(parent, a)[::-1] + _trace(parent, b)
        length = 0.0
        for u, v in zip(cells[:-1], cells[1:]):
            ur, uc = divmod(u, ground.w)
            vr, vc = divmod(v, ground.w)
            length += km * (math.sqrt(2.0) if ur != vr and uc != vc else 1.0)
        road_id = f"rd{k + 1}"
        run: List[int] = []
        for cell in cells + [-1]:
            if cell >= 0 and river[cell]:
                run.append(cell)
                continue
            if run:
                widest = max(run, key=lambda q: (width[q], q))
                w_m = float(width[widest])
                kind = crossing_kind(w_m, rank[k])
                r, c = divmod(widest, ground.w)
                lat, lon = ground.latlon(r, c)
                crossings.append({"id": f"x{len(crossings) + 1}", "kind": kind, "road": road_id,
                                  "river_width_m": round(w_m, 1),
                                  "discharge_m3s": round(float(ground.discharge.flat[widest]), 2),
                                  "work_cell": [r, c], "at": ground.fraction(r, c),
                                  "lat": lat, "lon": lon})
                run = []
        path = _simplify([divmod(cell, ground.w) for cell in cells], tolerance=0.6)
        roads.append({"id": road_id, "rank": rank[k], "kind": kinds[rank[k]],
                      "endpoints": [places[i]["id"], places[j]["id"]],
                      "length_km": round(length, 2),
                      "path": [ground.fraction(r, c) for r, c in path],
                      "work_path": [[int(r), int(c)] for r, c in path]})
    harbours = []
    for p in places:
        r, c = p["cell"]
        if p["tier"] != "castle" and (p.get("port") or suit["harbour"][r, c] >= HARBOUR_MIN) \
                and suit["coast_km"][r, c] <= 1.5 * km:
            p["port"] = True
            harbours.append({"place": p["id"], "at": ground.fraction(r, c),
                             "lat": ground.latlon(r, c)[0], "lon": ground.latlon(r, c)[1],
                             "shelter": round(float(suit["harbour"][r, c]), 3)})
    joined = {}
    for road in roads:
        for end in road["endpoints"]:
            joined[end] = joined.get(end, 0) + 1
    return {"roads": roads, "crossings": crossings, "harbours": harbours, "joined": joined,
            "owner": owner}


def _simplify(points: List[Tuple[int, int]], tolerance: float) -> List[Tuple[int, int]]:
    """Douglas-Peucker on a cell path, its ends kept."""
    if len(points) <= 2:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        lo, hi = stack.pop()
        (ay, ax), (by, bx) = points[lo], points[hi]
        dy, dx = by - ay, bx - ax
        norm = math.hypot(dy, dx) or 1.0
        far, at = -1.0, -1
        for k in range(lo + 1, hi):
            py, px = points[k]
            d = abs(dy * (px - ax) - dx * (py - ay)) / norm
            if d > far:
                far, at = d, k
        if far > tolerance:
            keep[at] = True
            stack.append((lo, at))
            stack.append((at, hi))
    return [p for p, k in zip(points, keep) if k]


# ---------------------------------------------------------------------------
# Divisions
# ---------------------------------------------------------------------------

def division_terms(side_km: float) -> Tuple[str, str, str]:
    for most, term, pattern, title in DIVISION_TERMS:
        if side_km <= most:
            return term, pattern, title
    return DIVISION_TERMS[-1][1:]


def division_count(side_km: float) -> int:
    """How many divisions a region of this side holds: about nine for a
    50-mile county, twenty for a 300-mile kingdom, at most 28."""
    return int(min(28, max(4, round(6 + 5 * math.log2(max(side_km, 10.0) / 50.0)))))


def crest(z: np.ndarray, land: np.ndarray, radius: int) -> np.ndarray:
    """How much each cell stands out as a ridge, 0..1 (as refined realm
    borders measure it, world/regional_refinement_places.crest_strength)."""
    from .regional_refinement_places import CREST_SIGMA
    mean = _box_mean(z, radius)
    spread_ = np.sqrt(np.maximum(_box_mean(z * z, radius) - mean * mean, 0.0))
    above = (z - mean) / np.maximum(spread_, 1.0)
    return np.where(land, np.clip(above / (2.0 * CREST_SIGMA), 0.0, 1.0), 0.0)


def grow_divisions(ground: Ground, places: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Divisions grown from the major places across the fine ground, their
    borders on crests and rivers, each within its seat's world realm."""
    import cv2
    km = ground.cell_km
    usable = ground.dry & ground.inside
    realm = np.asarray(ground.world.get("realm", np.full(ground.elevation.shape, -1)),
                       dtype=np.int64)
    land_km2 = float(usable.sum()) * km * km
    want = division_count(ground.side_km)
    spacing = 0.55 * math.sqrt(max(land_km2, 1.0) / want)
    order = sorted(range(len(places)), key=lambda i: (
        0 if places[i].get("from_world") else 1,
        {"town": 0, "village": 1, "hamlet": 2, "castle": 3}[places[i]["tier"]],
        -places[i]["population"], places[i]["id"]))
    # A seat on an islet would hold a division of a few km²: a seat stands on
    # a piece of ground of at least a third of a division's share, and every
    # piece of ground larger than a share has one.
    pieces, piece = cv2.connectedComponents(usable.astype(np.uint8), connectivity=4)
    piece_km2 = np.bincount(piece.ravel(), minlength=pieces) * km * km
    share = land_km2 / want
    seats: List[int] = []
    taken = _Spacing(spacing)
    for i in order:
        if places[i]["tier"] in ("hamlet", "castle") or len(seats) >= want:
            continue
        r, c = places[i]["cell"]
        if piece_km2[piece[r, c]] < share / 3.0:
            continue
        if taken.clear(c * km, r * km, spacing):
            seats.append(i)
            taken.add(c * km, r * km)

    def ensure(zone_of, zones, least_km2):
        for zone, count in zones:
            if count * km * km < least_km2:
                continue
            if any(zone_of(places[i]["cell"]) == zone for i in seats):
                continue
            local = [i for i in order if zone_of(places[i]["cell"]) == zone
                     and places[i]["tier"] != "castle"]
            if local:
                seats.append(local[0])

    # Every world realm with a share of the region's ground has a seat, and
    # so does every large island.
    zones, counts = np.unique(realm[usable], return_counts=True)
    ensure(lambda cell: int(realm[cell]), zip(zones.tolist(), counts.tolist()), 0.03 * land_km2)
    ensure(lambda cell: int(piece[cell]),
           [(k, int(round(piece_km2[k] / (km * km)))) for k in range(1, pieces)], share)
    if not seats:
        return {"divisions": [], "owner": np.full(realm.shape, -1, dtype=np.int64),
                "barrier": np.zeros(realm.shape)}
    radius = max(2, int(round(ground.side_km / 100.0 / km)))
    ridge = crest(ground.elevation, ground.land, radius)
    river_w = np.where(ground.river, _smoothstep(3.0, 30.0, ground.river_width_m), 0.0)
    cost = 1.0 + BORDER_RIDGE_COST * ridge + BORDER_RIVER_COST * river_w
    source_zone = [int(realm[places[i]["cell"]]) for i in seats]
    _dist, owner, _parent = spread(cost, usable, [places[i]["cell"] for i in seats], km,
                                   zone=realm, source_zone=source_zone)
    # Ground no seat reached (an island, a realm's corner): the nearest
    # division by distance.
    held = owner >= 0
    if (usable & ~held).any() and held.any():
        distance, labels = cv2.distanceTransformWithLabels(
            (~held).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        rows, cols = np.nonzero(held)
        nearest = np.full(int(labels.max()) + 1, -1, dtype=np.int64)
        nearest[labels[rows, cols]] = owner[rows, cols]
        owner = np.where(usable & ~held, nearest[labels], owner)
    owner = np.where(usable, owner, -1)
    divisions = []
    for d, seat in enumerate(seats):
        mask = owner == d
        if not mask.any():
            continue
        inner = cv2.distanceTransform(np.pad(mask, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1]
        at = int(np.argmax(inner))
        divisions.append({"index": d, "seat": places[seat]["id"], "seat_index": seat,
                          "realm_index": source_zone[d], "cells": int(mask.sum()),
                          "area_km2": round(float(mask.sum()) * km * km, 1),
                          "label_cell": list(divmod(at, ground.w)),
                          "label_width_cells": float(inner.flat[at]) * 2.0})
    barrier = np.maximum(ridge >= 0.5, river_w > 0)
    return {"divisions": divisions, "owner": owner, "barrier": barrier, "ridge": ridge}


def border_agreement(owner: np.ndarray, barrier: np.ndarray, usable: np.ndarray) -> Dict[str, Any]:
    """How much the divisions' borders lie on crests and rivers, against the
    ground as a whole."""
    border = np.zeros(owner.shape, dtype=bool)
    for a, b in (((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                 ((slice(1, None), slice(None)), (slice(None, -1), slice(None)))):
        differ = (owner[a] != owner[b]) & (owner[a] >= 0) & (owner[b] >= 0)
        border[a] |= differ
        border[b] |= differ
    import cv2
    near = cv2.dilate(barrier.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    on = float(near[border].mean()) if border.any() else None
    ground = float(near[usable].mean()) if usable.any() else None
    return {"border_cells": int(border.sum()), "on_crest_or_river": None if on is None else round(on, 3),
            "ground_on_crest_or_river": None if ground is None else round(ground, 3)}


def _outline(ground: Ground, mask: np.ndarray) -> List[List[List[float]]]:
    import cv2
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    rings = []
    for contour in sorted(contours, key=lambda c: (-cv2.contourArea(c), c[0][0][0], c[0][0][1]))[:8]:
        simple = cv2.approxPolyDP(contour, 0.8, True).reshape(-1, 2)
        if len(simple) >= 3:
            rings.append([ground.fraction(float(y), float(x)) for x, y in simple.tolist()])
    return rings


# ---------------------------------------------------------------------------
# Names and lore
# ---------------------------------------------------------------------------

#: How each class is named: the vocabulary its stem is drawn from and the
#: patterns it is written in (None: the tongue's own decorated name).
NAMING = {
    "settlement": ("city", None),
    "castle": ("range", ("{s} Castle", "Castle {s}", "{s} Keep", "Fort {s}", "{s} Tower")),
}


class RegionNamer:
    """Names a region's places in their realms' tongues, deterministic by
    the world's seed, the region and the place."""

    def __init__(self, world_dir: str, rid: str, summary: Mapping[str, Any], seed: int):
        from .continent_names import ContinentNamer
        self.base = ContinentNamer(world_dir, 0, seed=seed, summary=summary)
        self.rid = rid
        self.seed = int(seed)
        self.taken: Dict[str, set] = {}

    def family_for(self, realm: Optional[int], at: Optional[tuple] = None) -> str:
        return self.base.family_for(realm, at)

    def _free(self, kind: str, name: str) -> bool:
        folded = name.casefold()
        return folded not in self.base.world_taken and folded not in self.taken.get(kind, ())

    def keep(self, kind: str, name: str) -> None:
        self.taken.setdefault(kind, set()).add(str(name).casefold())

    def name(self, place_id: str, kind: str, realm: Optional[int],
             at: Optional[tuple] = None) -> Dict[str, Any]:
        from .continent_names import DRAWS, _doubles
        from .names import installed_tongues
        vocabulary, patterns = NAMING[kind]
        family = self.family_for(realm, at)
        language = self.base._language(family)
        chosen = None
        with installed_tongues(self.base.specs):
            for attempt in range(DRAWS):
                rng = np.random.default_rng(_hash32(self.seed, "region", self.rid, place_id, attempt))
                draft = language.draft(rng, vocabulary)
                stem = str(draft[1] or "").strip()
                if not stem:
                    continue
                if patterns:
                    pattern = patterns[int(rng.integers(len(patterns)))]
                    full = (stem if _doubles(pattern, stem) else pattern.format(s=stem))
                else:
                    full = str(draft[0] or stem)
                if chosen is None:
                    chosen = (full, draft)
                if self._free(kind, full):
                    chosen = (full, draft)
                    break
            else:
                if chosen is None:
                    chosen = (place_id, None)
                chosen = (self._qualified(kind, place_id, chosen[0]), chosen[1])
            record = language.record(vocabulary, chosen[1]) if chosen[1] is not None else {}
        self.keep(kind, chosen[0])
        out = {"name": chosen[0], "meaning": record.get("gloss"), "say": record.get("say"),
               "language": family, "named_by": "region"}
        return {k: v for k, v in out.items() if v}

    def _qualified(self, kind: str, place_id: str, name: str) -> str:
        from .continent_names import QUALIFIERS
        start = _hash32(self.seed, place_id, "qualifier") % len(QUALIFIERS)
        for offset in range(len(QUALIFIERS)):
            candidate = f"{QUALIFIERS[(start + offset) % len(QUALIFIERS)]} {name}"
            if self._free(kind, candidate):
                return candidate
        number = 2
        while not self._free(kind, f"{name} {number}"):
            number += 1
        return f"{name} {number}"

    def person(self, key: str, realm: Optional[int]) -> str:
        from .names import installed_tongues
        language = self.base._language(self.family_for(realm))
        with installed_tongues(self.base.specs):
            return str(language.person(np.random.default_rng(
                _hash32(self.seed, "region-person", self.rid, key))))

    def realm(self, pattern: str) -> Dict[str, Any]:
        """A crowned region's realm name in the region's own tongue: a realm
        word drawn there, set in ``pattern`` ("Kingdom of {s}")."""
        from .continent_names import DRAWS
        from .names import installed_tongues
        family = self.family_for(None)
        language = self.base._language(family)
        chosen = None
        with installed_tongues(self.base.specs):
            for attempt in range(DRAWS):
                rng = np.random.default_rng(_hash32(self.seed, "region-realm", self.rid, attempt))
                draft = language.draft(rng, "realm")
                stem = str(draft[1] or "").strip()
                if not stem:
                    continue
                full = pattern.format(s=stem)
                if chosen is None:
                    chosen = (full, draft)
                if self._free("realm", full):
                    chosen = (full, draft)
                    break
            if chosen is None:
                chosen = (pattern.format(s=str(self.base.family_for(None)).title()), None)
            record = language.record("realm", chosen[1]) if chosen[1] is not None else {}
        self.keep("realm", chosen[0])
        out = {"name": chosen[0], "meaning": record.get("gloss"), "say": record.get("say"),
               "language": family, "named_by": "region"}
        return {k: v for k, v in out.items() if v}


def _brief(world_dir: str) -> str:
    """The region world's own brief, as Create kept it."""
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    return str(record.get("brief") or "") if isinstance(record, Mapping) else ""


def _polity_choice(world_dir: str) -> Optional[str]:
    """The polity Create's choices named for the region world, if any."""
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    choices = record.get("choices") if isinstance(record, Mapping) else None
    value = choices.get("polity") if isinstance(choices, Mapping) else None
    return str(value) if value else None


def polity_of(brief: Any, side_km: float, chosen: Optional[str] = None) -> Tuple[str, bool]:
    """The kind of realm a crowned region is: the polity Create's choices
    named, else the earliest :data:`POLITIES` word in its brief, the longer
    of two that start together (so "grand duchy" is not a duchy), else by
    its size. Returns the kind and whether the author named it."""
    import re
    if chosen in POLITIES:
        return str(chosen), True
    text = re.sub(r"\s+", " ", str(brief or "").lower())
    found = []
    for kind, (words, _pattern, _title) in POLITIES.items():
        for word in words:
            match = re.search(rf"\b{re.escape(word)}\b", text)
            if match:
                found.append((match.start(), -len(word), kind))
    if found:
        # The earliest word, the longest where two start together.
        return min(found)[2], True
    return next(kind for most, kind in CROWN_BY_SIDE if side_km <= most), False


def crown(places: List[Dict[str, Any]], suit: Mapping[str, np.ndarray], side_km: float,
          people: int) -> Optional[Dict[str, Any]]:
    """Rank a crowned region's capital up: the largest town, the better
    sited of two alike (its suitability weighs its people), made a capital
    with at least twice the next town's people and the floor for the realm's
    size, held under a share of the region's people. Returns the capital,
    or None for a region without a town."""
    seated = [p for p in places if p.get("class") == "capital"]
    if seated:
        # The world's own capital stands here: it is the crown's seat as it is.
        capital = max(seated, key=lambda p: p["population"])
        capital["crowned"] = True
        return capital
    towns = [p for p in places if p["tier"] == "town"]
    if not towns:
        return None
    s = suit["suitability"]

    def standing(p):
        r, c = p["cell"]
        return (p["population"] * (1.0 + float(s[r, c])), -p["cell"][0], -p["cell"][1])

    # The capital the region was crowned with stays its capital while it stands.
    kept = [p for p in towns if p.get("was_crowned")]
    capital = max(kept or towns, key=standing)
    others = [p["population"] for p in towns if p is not capital]
    floor = next(value for most, value in CROWN_CAPITAL_FLOOR if side_km <= most)
    floor = min(floor, max(capital["population"], int(CROWN_CAPITAL_SHARE * max(people, 0))))
    wanted = max(capital["population"], floor,
                 int(round(CROWN_CAPITAL_TIMES * max(others, default=0))))
    capital["population"] = int(wanted)
    capital["class"] = "capital"
    capital["crowned"] = True
    return capital


def _crops(world_dir: str) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    from .manifest import read_json
    crops = read_json(os.path.join(world_dir, "domestication.json"), {}) or {}
    names = {str(c.get("id")): str(c.get("name") or c.get("id"))
             for c in crops.get("crops") or [] if isinstance(c, Mapping)}
    return list(crops.get("centres") or []), names


def _join(words: Sequence[str]) -> str:
    words = [w for w in words if w]
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def livelihood(ground: Ground, suit: Mapping[str, np.ndarray], place: Mapping[str, Any],
               crops: Tuple[List[Dict[str, Any]], Dict[str, str]],
               crossings: Sequence[Mapping[str, Any]]) -> List[str]:
    """What a place lives by, from its ground: its fields (the crops of the
    world's farming hearth it lies in), herds, fishing, river trade, timber,
    mines, its market, its harbour and its crossings."""
    r, c = place["cell"]
    f = ground.fields
    world = ground.world
    out = []
    if place["tier"] == "castle":
        out.append("the rents and tolls of the land it guards")
    agriculture = float(suit["agriculture"][r, c])
    aridity = float(f["aridity"][r, c])
    centres, names = crops
    origin = int(world.get("farming_origin", np.full(ground.elevation.shape, -1))[r, c]) \
        if "farming_origin" in world else -1
    founder = []
    if 0 <= origin < len(centres):
        founder = [names.get(str(k), str(k)).lower() for k in centres[origin].get("founder_crops") or []][:2]
    if place["tier"] != "castle":
        if agriculture >= 0.15:
            if founder:
                out.append(f"fields of {_join(founder)}")
            else:
                out.append("its fields")
        if float(suit["irrigation"][r, c]) > 0.2:
            out.append("watered plots along the river")
        if float(ground.slope[r, c]) > 0.12 or aridity < 0.5 or float(suit["season"][r, c]) < 0.4:
            out.append("herds on the " + ("hills" if float(ground.slope[r, c]) > 0.12 else "open ground"))
        if float(suit["coast_km"][r, c]) <= 1.5 * ground.cell_km:
            out.append("fishing")
        elif float(suit["lake_km"][r, c]) <= 1.0:
            out.append("fishing on the lake")
        if float(suit["discharge_near"][r, c]) >= 30.0:
            out.append("trade on the river")
        if "canopy" in world and float(world["canopy"][r, c]) > 0.55:
            out.append("timber and charcoal from the woods")
    mines = []
    for name, word in (("resource_iron", "iron"), ("resource_copper", "copper"),
                       ("resource_coal", "coal"), ("resource_precious", "silver and gold"),
                       ("resource_evaporites", "salt")):
        if name in world and float(world[name][r, c]) >= 0.5:
            mines.append(word)
    if mines:
        out.append(f"{_join(mines)} from the hills round it")
    if place["tier"] == "town":
        out.append("its market")
    if place.get("port"):
        out.append("its harbour")
    kinds = {x["kind"] for x in crossings}
    if "ferry" in kinds:
        out.append("its ferry")
    elif "bridge" in kinds and place["tier"] in ("town", "village", "castle"):
        out.append("tolls at its bridge")
    return out or ["what little the ground gives"]


def notable(ground: Ground, suit: Mapping[str, np.ndarray], place: Mapping[str, Any],
            crossings: Sequence[Mapping[str, Any]], castle: Optional[Mapping[str, Any]]) -> List[str]:
    r, c = place["cell"]
    out = []
    if float(suit["prominence"][r, c]) > 25.0 and float(suit["defensible"][r, c]) > 0.3:
        out.append("a hilltop above the ground round it")
    if float(suit["meeting"][r, c]) > 0.5:
        out.append("the meeting of two rivers")
    for x in sorted(crossings, key=lambda x: (-x["river_width_m"], x["id"]))[:2]:
        if x["kind"] == "ferry":
            out.append(f"a ferry over a river {x['river_width_m']:.0f} m wide")
        elif x["kind"] == "bridge":
            out.append(f"a bridge over a river {x['river_width_m']:.0f} m wide")
        else:
            out.append("a ford")
    if place.get("port"):
        out.append("a sheltered harbour")
    elif float(suit["lake_km"][r, c]) <= 1.0:
        out.append("a lake shore")
    if castle is not None:
        out.append(f"{castle['name']} nearby")
    return list(dict.fromkeys(out))


def _lore_text(place: Mapping[str, Any], wild: bool = False) -> str:
    tier = TIER_WORDS[place["class"]]
    people = place["population"]
    article = "an" if tier[0] in "aeiou" else "a"
    lead = (f"{place['name']} is {article} {tier}, held by a household and garrison of about "
            f"{people:,}." if place["class"] == "castle"
            else f"{place['name']} is {article} {tier} of about {people:,} people.")
    lives = f" It lives by {_join(place['lives_by'])}."
    lord = place.get("lord")
    held = (f" Its lord is {lord['title']} {lord['name']} of the {lord['division']}."
            if lord else "")
    if place["class"] == "castle" and place.get("castellan"):
        held = (f" {place['castellan']} keeps it for {lord['title']} {lord['name']}."
                if lord else f" {place['castellan']} keeps it.")
    features = place.get("features") or []
    seen = f" It is known for {_join(features)}." if features else ""
    if wild:
        held = " No lord or realm holds the wild land round it."
    return lead + lives + held + seen


# ---------------------------------------------------------------------------
# Building the record
# ---------------------------------------------------------------------------

def _capitals(world_dir: str, summary: Mapping[str, Any]) -> set:
    """The ids of the world's realm capitals (its lore's, else its founding
    hearths)."""
    from .manifest import read_json
    from .provinces import capitals as lore_capitals
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    try:
        capitals = set(lore_capitals(lore, summary))
    except (TypeError, ValueError, KeyError):
        capitals = set()
    # A world without lore realms: its founding hearths are its capitals.
    return capitals or {f"C{i}" for i in range(1, len(summary.get("cradles") or []) + 1)}


def _stat(path: str) -> Optional[Tuple[int, int]]:
    try:
        held = os.stat(path)
    except OSError:
        return None
    return held.st_mtime_ns, held.st_size


_WORLD_READS: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()


def _world_reads(world_dir: str, rid: str, level: str, built: Mapping[str, Any], *,
                 matched_earth_names: bool) -> Dict[str, Any]:
    """What the settling reads of the world, cut to the world's cells under
    the region's first step and a margin round it (``_crop_for_bounds``):

    * ``local``, read exactly: the world's settlements on those cells (where
      it put them, their names, which are capitals), the names and tongues
      of the realms there, the crops of the farming hearths there, and the
      author's drawing;
    * ``reads``, read within a tolerance (region_generation.reads_hold): the
      world's soils, tree cover, resources, biomes, realms and farming
      hearths on those cells, and the world's suitability scale.

    A rebuild after an edit far away renames and moves the world's places
    elsewhere and nudges every cell's soils and the scale: none of that
    settles the region again. The names the world uses elsewhere are not
    read: a region's own names were drawn clear of them when it was settled,
    and a place held after an edit keeps its name whatever the world has
    named since. Kept in memory by the world files' identity."""
    from .continent_places import SETTLEMENT_GROUPS
    from .manifest import read_json
    from .region_generation import _crop_for_bounds, _numbers
    paths = {name: os.path.join(world_dir, name)
             for name in ("world_data.npz", "world_summary.json", "world_lore.json",
                          "domestication.json")}
    first = dict((built.get("steps") or [{}])[0])
    first.pop("tiles", None)
    spec = rm.read_spec(world_dir, rid)
    stamp = (os.path.realpath(world_dir), rid, level, matched_earth_names,
             tuple(_stat(path) for path in paths.values()),
             json.dumps([first, spec.get("extent"), spec.get("drawing")], sort_keys=True,
                        default=str))
    with _LOCK:
        held = _WORLD_READS.get(stamp)
        if held is not None:
            _WORLD_READS.move_to_end(stamp)
            return held
    plan = rm.plan_level(world_dir, spec, level)
    sf = plan["steps"][0]
    grid = plan["grid"]
    with np.load(paths["world_data.npz"], allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in (*WORLD_SMOOTH, *WORLD_NEAREST)
                  if name in data.files}
    crop = _crop_for_bounds(sf.frame, (0, sf.frame.h, 0, sf.frame.w), grid, fields)
    row0, row1, col0, ncols = (int(crop[k]) for k in ("row0", "row1", "col0", "ncols"))
    summary = read_json(paths["world_summary.json"], {}) or {}
    names = summary.get("names") or {}
    capitals = _capitals(world_dir, summary)
    places = []
    for group, prefix, _kind in SETTLEMENT_GROUPS:
        for index, row in enumerate(summary.get(group) or [], 1):
            if not isinstance(row, Mapping) or row.get("row") is None:
                continue
            r, c = int(row["row"]), int(row["col"])
            if not (row0 <= r < row1 and (c - col0) % grid.w < ncols):
                continue
            place_id = f"{prefix}{index}"
            places.append({"id": place_id, "capital": place_id in capitals,
                           "name": (names.get("cities") or {}).get(place_id),
                           **{k: row.get(k) for k in ("row", "col", "lat", "lon", "port",
                                                      "name")}})
    cut = crop["fields"]
    realms = sorted({int(v) for v in np.unique(cut["realm"]) if v >= 0}) \
        if "realm" in cut else []
    families = names.get("languages") or {}
    intent = names.get("language_intent") or {}
    crops = read_json(paths["domestication.json"], {}) or {}
    centres = list(crops.get("centres") or [])
    crop_names = {str(c.get("id")): c.get("name") for c in crops.get("crops") or []
                  if isinstance(c, Mapping)}
    hearths = {}
    if "farming_origin" in cut:
        for origin in sorted({int(v) for v in np.unique(cut["farming_origin"]) if v >= 0}):
            founders = (list(centres[origin].get("founder_crops") or [])
                        if origin < len(centres) and isinstance(centres[origin], Mapping)
                        else None)
            hearths[str(origin)] = [founders, [crop_names.get(str(k)) for k in founders or []]]
    local = {"crop": {k: crop[k] for k in ("height", "width", "radius_km", "row0", "row1",
                                           "col0", "ncols")},
             "places": places,
             "realms": {f"C{v + 1}": [(names.get("realms") or {}).get(f"C{v + 1}"),
                                      families.get(f"C{v + 1}")] for v in realms},
             # The tongue a place off every realm is named in.
             "ancient": intent.get("ancient_family") or next(
                 (v for v in families.values() if v), None),
             "hearths": hearths, "drawing": spec.get("drawing")}
    statistics: Dict[str, float] = {}
    scale = _numbers(summary.get("suitability_scale"), "suitability_scale", statistics)
    arrays = {f"world/{name}": np.asarray(value) for name, value in sorted(cut.items())}
    reads = {"key": _key(PEOPLES_ALGORITHM, local["crop"], scale, sorted(arrays)),
             "arrays": arrays, "statistics": statistics}
    out = {"local": local, "reads": reads}
    if matched_earth_names:
        out["earth_names"] = {k: sorted((names.get(k) or {}).values()) for k in ("rivers", "lakes", "deserts")}
    with _LOCK:
        _WORLD_READS[stamp] = out
        while len(_WORLD_READS) > _KEPT:
            _WORLD_READS.popitem(last=False)
    return out


def world_reads_path(world_dir: str, rid: str, level: str) -> str:
    from .region_generation import level_dir
    return os.path.join(level_dir(world_dir, rid, level), WORLD_READS_NAME)


def _inputs(world_dir: str, rid: str, level: str, *, keep: bool = False
            ) -> Tuple[str, Dict[str, Any]]:
    """The key of what the settling reads, and the region's build record.
    The world under the region is read by :func:`_world_reads`; with
    ``keep`` (a settling about to run), what it reads now becomes the
    reference when the one kept no longer holds."""
    from .continent_generation import file_digest
    from .freshness import file_hash
    from .manifest import read_json
    from .region_generation import build_path, reads_hold, write_reads
    from .continent_labels import TILE_PX
    rm.read_spec(world_dir, rid)
    built = read_json(build_path(world_dir, rid, level), None)
    if not isinstance(built, Mapping) or built.get("status") != "generated":
        raise PeoplesNotBuilt("Build this region map first")
    tiles = [[t.get("id"), t.get("digest"), t.get("water_digest")]
             for s in built.get("steps") or [] for t in s.get("tiles") or []]
    files = {}
    path = os.path.join(world_dir, "world_brief.json")
    files["world_brief.json"] = file_hash(path) if os.path.isfile(path) else None
    # The config names the world's own folder (out_dir, an imported map's
    # path), which a kept previous version or a moved world rewrites; the
    # peoples read none of it, so its paths are left out of the key.
    config = read_json(os.path.join(world_dir, "world_config.json"), None)
    if isinstance(config, Mapping):
        files["world_config.json"] = _key({key: value for key, value in config.items()
                                           if not (isinstance(value, str) and os.path.isabs(value))})
    earth_mode = (config or {}).get("real_earth")
    world = _world_reads(world_dir, rid, level, built, matched_earth_names=earth_mode == "named")
    reference = world_reads_path(world_dir, rid, level)
    held = reads_hold(reference, world["reads"])
    if keep and not held:
        write_reads(reference, world["reads"])
        held = True
    # The reference's own bytes while the world's cells hold within it: a
    # world that moved past it reads as no settling made yet.
    measured = file_digest(reference) if held else "moved"
    parts = [PEOPLES_ALGORITHM, SCHEMA_VERSION, rid, level, TILE_PX, tiles, files,
             world["local"], measured]
    # Create's polity choice decides the crowning; with none chosen the key
    # is the one it always was.
    polity = _polity_choice(world_dir)
    if polity:
        parts.append(polity)
    if polity == WILD:
        parts.append(WILD_ALGORITHM)
    if earth_mode in ("named", "observed"):
        from .earth_region_names import reference
        parts.extend(("earth-landmarks-3", reference(earth_mode).digest, world.get("earth_names")))
    parts.append("road-grown-seats-and-world-labels")
    return _key(*parts), built


def status(world_dir: str, rid: str, level: str) -> str:
    """``fresh``, ``stale`` or ``missing``: whether the record is built from
    the region's current tiles and the world's current files."""
    from .manifest import read_json
    try:
        key, _built = _inputs(world_dir, rid, level)
    except PeoplesNotBuilt:
        return "missing"
    stored = read_json(peoples_path(world_dir, rid, level), None)
    if not isinstance(stored, Mapping):
        return "missing"
    return "fresh" if stored.get("inputs") == key else "stale"


def build(world_dir: str, rid: str, level: str, *,
          progress: Optional[Callable[[float, str], None]] = None,
          log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Settle a built region map and keep the record. Returns it."""
    from .config import load_saved_config
    from .manifest import read_json
    progress = progress or (lambda _fraction, _label: None)
    log = log or (lambda _line: None)
    started = time.perf_counter()
    timings: Dict[str, float] = {}
    key, built = _inputs(world_dir, rid, level, keep=True)
    previous = read_json(peoples_path(world_dir, rid, level), None)
    if isinstance(previous, Mapping) and previous.get("inputs") == key:
        # Settled from what it reads now (an edit far away): kept as it is.
        _keep_card(world_dir, rid, level, log, only_missing=True)
        progress(1.0, Text("The region's peoples are settled"))
        return dict(previous)
    remembered = read_json(_history_path(world_dir, rid, level, key), None)
    if isinstance(remembered, Mapping) and remembered.get("inputs") == key:
        # Settled from these very inputs before (an edit taken back): the
        # region is settled as it was then.
        _write(peoples_path(world_dir, rid, level), remembered)
        _keep_card(world_dir, rid, level, log)
        progress(1.0, Text("The region's peoples are settled"))
        return dict(remembered)
    clock = time.perf_counter()

    def lap(name):
        nonlocal clock
        now = time.perf_counter()
        timings[name] = round(now - clock, 3)
        clock = now

    progress(0.02, Text("Reading the region's ground for its peoples…"))
    ground = Ground(world_dir, rid, level)
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    seed = int(config.get("seed") or 0)
    cfg, _report = load_saved_config(config)
    lap("read_seconds")
    scale = summary.get("suitability_scale")
    held_settle = (previous or {}).get("settle") if isinstance(previous, Mapping) else None
    if not scale and isinstance(held_settle, Mapping) and isinstance(held_settle.get("scale"),
                                                                      Mapping):
        # A world with no saved scale of its own: the region keeps the one
        # it was settled on, so an edit's new peak does not move every place.
        scale = held_settle["scale"]
    suit = suitability(ground, cfg, scale)
    lap("suitability_seconds")
    progress(0.15, Text("Placing towns, villages and hamlets…"))
    capitals = _capitals(world_dir, summary)
    polity = _polity_choice(world_dir)
    # Create's None/wild: a wild land, whatever its planet holds here.
    wild = polity == WILD and wanted(world_dir, rid)
    held = hold_places(previous, ground, suit,
                       edit_reach(world_dir, previous, ground.finest.frame.radius_km,
                                  ground.world_cell_km))
    if wild:
        held = [p for p in held if p["tier"] == "hamlet"]
    held_ids = {p["id"] for p in held}
    # A region built from the author's own map has the author's towns for
    # its major places, not the host planet's; a wild land has none of the
    # planet's.
    drawn = _drawn_places(world_dir, ground, suit["suitability"])
    if drawn is None:
        drawn = [] if wild else _world_places(ground, summary, suit["suitability"], capitals)
    world_places = [p for p in drawn if p["id"] not in held_ids]
    # The last settling's spacing holds only while the land is as wild as
    # it was: a wild land's has no towns or villages.
    same_kind = bool((previous or {}).get("wild")) == wild
    settled = place_settlements(ground, suit, _hash32(seed, rid), world_places, held=held,
                                plan=(previous or {}).get("settle") if held and same_kind
                                else None, wild=wild)
    places = settled["places"]
    people = populations(ground, suit, places, settled["spacing"])
    if wild:
        # Herders' and hunters' hamlets, a share of a farming hamlet's
        # people; and the land's people are theirs alone, with no farmed
        # country round them.
        least = POPULATION_BOUNDS["hamlet"][0]
        for p in places:
            p["population"] = max(least, int(round(WILD_PEOPLE_SHARE * p["population"])))
        people["people"] = int(sum(p["population"] for p in places))
    lap("settle_seconds")
    # Ids and ranks: by tier, most people first, then by cell. A place held
    # from the last settling keeps its id; new ones are numbered after them.
    counters: Dict[str, int] = {}
    for p in places:
        if p.get("held") and not p["from_world"]:
            number = int(str(p["id"])[len(ID_PREFIX[p["tier"]]):] or 0)
            counters[p["tier"]] = max(counters.get(p["tier"], 0), number)
    order = sorted(places, key=lambda p: ({"town": 0, "village": 1, "hamlet": 2, "castle": 3}[p["tier"]],
                                          -p["population"], p["cell"]))
    for p in order:
        if not p["from_world"] and not p.get("held"):
            counters[p["tier"]] = counters.get(p["tier"], 0) + 1
            p["id"] = f"{ID_PREFIX[p['tier']]}{counters[p['tier']]}"
        if not p["from_world"]:
            p["class"] = p["tier"]
    # The realms of the planet over the region's land; a region world none
    # covers is crowned, its largest town its capital (:func:`crown`).
    from .continent_gazetteer import _realm_lookup
    realm_field = np.asarray(ground.world.get("realm", np.full(ground.elevation.shape, -1)),
                             dtype=np.int64)
    realm_names = (summary.get("names") or {}).get("realms") or {}
    usable = ground.dry & ground.inside
    realms = {}
    values, counts = np.unique(realm_field[usable], return_counts=True)
    for value, count in zip(values.tolist(), counts.tolist()):
        if value >= 0 and not wild:
            realms[value] = count
    progress(0.35, Text("Laying roads and tracks…"))

    def place_rank(place):
        return CLASSES.index(place["class"]), -place["population"], place["id"]

    places = sorted(order, key=place_rank)
    network = route_roads(ground, suit, places)
    # The region's own places grow by the roads laid to them, as the World
    # map's grew by theirs; the World map's places are not grown again. Wild
    # land's herders and hunters keep no market for a road to draw people to.
    if not wild:
        from .settlement_population import grow_region_places
        grow_region_places(places, network["roads"], ground.river)
    # A crowned seat is ranked against the finished towns on its roads.
    capital = None
    if not realms and wanted(world_dir, rid) and polity != WILD:
        capital = crown(places, suit, ground.side_km, people["people"])
        places.sort(key=place_rank)
    by_class: Dict[str, int] = {}
    for p in places:
        by_class[p["class"]] = by_class.get(p["class"], 0) + 1
        p["rank"] = by_class[p["class"]]
    lap("roads_seconds")
    progress(0.65, Text("Drawing baronies and shires…"))
    if wild:
        # No lord's baronies or shires divide wild land.
        grown = {"divisions": [], "owner": np.full(ground.elevation.shape, -1, dtype=np.int64),
                 "barrier": np.zeros(ground.elevation.shape, dtype=bool)}
    else:
        grown = grow_divisions(ground, places)
    lap("divisions_seconds")
    progress(0.8, Text("Naming the places…"))
    # The realm under each place (the nearest within reach off every realm).
    tongue_realm = _realm_lookup(realm_field, ground.land, ground.cell_km)
    namer = RegionNamer(world_dir, rid, summary, seed)
    for p in places:
        if p["from_world"]:
            namer.keep("settlement", p["world_name"])
        elif p.get("held"):
            namer.keep("castle" if p["tier"] == "castle" else "settlement", p["name"])
    for p in places:
        r, c = p["cell"]
        value = int(tongue_realm[r, c])
        realm_index = value if value >= 0 else None
        p["realm_index"] = realm_index
        if p["from_world"]:
            p["name"] = p.pop("world_name")
            p["naming"] = {"name": p["name"],
                           "named_by": "author" if p.get("drawn") else "world"}
            continue
        if p.get("held"):
            continue
        naming = namer.name(p["id"], "castle" if p["tier"] == "castle" else "settlement",
                            realm_index, at=ground.latlon(r, c) if namer.base.realm_tongues else None)
        p["name"] = naming["name"]
        p["naming"] = naming
    # A crowned region's realm, named in its tongue; every place and
    # division is its own.
    crowned = None
    if capital is not None:
        kind, named = polity_of(_brief(world_dir), ground.side_km, polity)
        _words, realm_pattern, realm_title = POLITIES[kind]
        naming = namer.realm(realm_pattern)
        crowned = {"id": "crown", "index": None, "name": naming["name"], "share": 1.0,
                   "crowned": True, "kind": kind, "from_brief": named,
                   "capital": capital["id"], "capital_name": capital["name"],
                   "ruler": {"name": namer.person("ruler", None), "title": realm_title},
                   "naming": naming}

    def realm_ref(index):
        if wild:
            return None
        found = _realm_ref(index, realm_names)
        if found is None and crowned is not None:
            return {"id": crowned["id"], "index": None, "name": crowned["name"]}
        return found

    term, pattern, title = division_terms(ground.side_km)
    owner = grown["owner"]
    divisions = []
    for row in grown["divisions"]:
        seat = places[row["seat_index"]]
        number = len(divisions) + 1
        realm_index = row["realm_index"] if row["realm_index"] >= 0 else seat["realm_index"]
        name = pattern.format(s=seat["name"])
        lord = namer.person(f"lord:{number}", realm_index)
        divisions.append({
            "id": f"rd-{term}-{number}", "index": row["index"], "kind": "division", "term": term,
            "name": name, "seat": seat["id"], "seat_name": seat["name"],
            "realm": realm_ref(realm_index),
            "lord": {"name": lord, "title": title}, "area_km2": row["area_km2"],
            "label_at": ground.fraction(*row["label_cell"]),
            "label_cell": ground.finest_cell(*row["label_cell"]),
            "extent_cells": round(row["label_width_cells"] * ground.cell_km
                                  / ground.finest.frame.cell_km, 1),
            "outline": _outline(ground, owner == row["index"])})
    by_index = {d["index"]: d for d in divisions}
    lap("names_seconds")
    progress(0.9, Text("Writing what each place lives by…"))
    crops = _crops(world_dir)
    crossings_near: Dict[str, List[Dict[str, Any]]] = {}
    reach = max(1.0, 1.2 / ground.cell_km)
    for x in network["crossings"]:
        xr, xc = x["work_cell"]
        for p in places:
            r, c = p["cell"]
            if abs(r - xr) <= reach and abs(c - xc) <= reach:
                crossings_near.setdefault(p["id"], []).append(x)
    castles = [p for p in places if p["class"] == "castle"]
    out_places = []
    for p in places:
        r, c = p["cell"]
        d = by_index.get(int(owner[r, c])) if owner[r, c] >= 0 else None
        if d is not None:
            p["division"] = d["id"]
            p["lord"] = {**d["lord"], "division": d["name"]}
        if p["class"] == "castle":
            p["castellan"] = namer.person(f"castellan:{p['id']}", p["realm_index"])
        near_castle = None
        if p["class"] != "castle" and castles:
            dist = [(math.hypot(q["cell"][0] - r, q["cell"][1] - c), q["id"], q) for q in castles]
            best = min(dist)
            if best[0] * ground.cell_km <= 3.0:
                near_castle = best[2]
        crossings = crossings_near.get(p["id"], [])
        p["lives_by"] = livelihood(ground, suit, p, crops, crossings)
        p["features"] = notable(ground, suit, p, crossings, near_castle)
        p["lore"] = _lore_text(p, wild)
        lat, lon = ground.latlon(r, c)
        out = {"id": p["id"], "name": p["name"], "class": p["class"], "rank": p["rank"],
               "from_world": bool(p["from_world"]), "drawn": bool(p.get("drawn")),
               "population": int(p["population"]),
               **({"ground_population": int(p["ground_population"]), "crossroads": p["crossroads"]}
                  if "crossroads" in p else {}),
               "port": bool(p.get("port")), "lat": lat, "lon": lon,
               "at": ground.fraction(r, c), "cell": ground.finest_cell(r, c), "work_cell": [r, c],
               "height_m": round(float(ground.elevation[r, c]), 0),
               "temp_annual_c": round(float(ground.fields["temp_annual"][r, c]), 1),
               "precip_mm": round(float(ground.fields["precip_annual"][r, c]), 0),
               "suitability": round(float(suit["suitability"][r, c]), 3),
               "realm": realm_ref(p["realm_index"]),
               "division": p.get("division"), "lord": p.get("lord"),
               "naming": p["naming"], "lives_by": p["lives_by"], "features": p["features"],
               "lore": p["lore"], "roads": int(network["joined"].get(p["id"], 0)),
               "actions": ["plan_settlement", "write_scene"]}
        if p.get("castellan"):
            out["castellan"] = p["castellan"]
        if p["from_world"]:
            out["moved_km"] = p["moved_km"]
            if p.get("world_people"):
                out["world_people"] = int(p["world_people"])
        if p.get("crowned"):
            out["crowned"] = True
        out_places.append(out)
    total = max(1, int(usable.sum()))
    ruling = [{**_realm_ref(v, realm_names), "share": round(n / total, 3)}
              for v, n in sorted(realms.items(), key=lambda kv: (-kv[1], kv[0]))]
    if crowned is not None:
        ruling = [crowned]
    agreement = border_agreement(owner, grown["barrier"], usable)
    lap("lore_seconds")
    measured = {
        "places_by_class": by_class,
        "population_by_class": {k: _range([p["population"] for p in out_places if p["class"] == k])
                                for k in by_class},
        "rank_size": {
            "all": rank_size([p["population"] for p in out_places if p["class"] != "castle"]),
            "towns_and_villages": rank_size([p["population"] for p in out_places
                                             if p["class"] not in ("castle", "hamlet")])},
        "roads_km": {rank: round(sum(r["length_km"] for r in network["roads"] if r["rank"] == rank), 1)
                     for rank in ("main_road", "road", "track")},
        "crossings": {kind: sum(1 for x in network["crossings"] if x["kind"] == kind)
                      for kind in ("bridge", "ford", "ferry")},
        "people": people["people"], "shown_share": people["shown_share"],
        "harbours": len(network["harbours"]), "divisions": len(divisions),
        "borders": agreement, "land_km2": round(float(usable.sum()) * ground.cell_km ** 2, 1),
        "spacing_km": {k: (round(v, 2) if math.isfinite(v) else None)
                       for k, v in settled["spacing"].items()},
        "connected": _connected(len(out_places), network["roads"], out_places),
        **waters_and_climate(ground),
    }
    timings["total_seconds"] = round(time.perf_counter() - started, 3)
    record = {
        "schema_version": SCHEMA_VERSION, "algorithm": PEOPLES_ALGORITHM, "inputs": key,
        "region": rid, "level": level,
        "work": {"step": ground.step.step, "pool": ground.pool, "cell_km": round(ground.cell_km, 6),
                 "width": ground.w, "height": ground.h},
        "frame": {"width": ground.finest.frame.w, "height": ground.finest.frame.h,
                  "cell_km": round(ground.finest.frame.cell_km, 6)},
        "side_km": round(ground.side_km, 3), "name": str(ground.spec.get("name") or ""),
        "term": term, "realms": ruling,
        "ruler": ruling[0] if len(ruling) == 1 or (ruling and ruling[0]["share"] >= 0.9) else None,
        "settle": {"good": settled["good"], "scale": suit["scale"],
                   "spacing": {k: (v if math.isfinite(v) else None)
                               for k, v in settled["spacing"].items()},
                   "held": len(held)},
        "places": out_places, "roads": network["roads"], "crossings": network["crossings"],
        "harbours": network["harbours"], "divisions": divisions, "measured": measured,
        # The world's edits it was settled against (:func:`edit_reach`).
        "world_edits": _world_edits(world_dir),
        "timings": timings,
    }
    if config.get("real_earth") in ("named", "observed"):
        from .earth_region_names import location_features
        record["earth_features"] = location_features(ground, summary.get("names") or {},
                                                     config["real_earth"])
    if wild:
        record["wild"] = True
    record["labels"] = _labels(record)
    _write(peoples_path(world_dir, rid, level), record)
    _remember(world_dir, rid, level, record)
    log(f"[region] peoples: {len(out_places)} places, {len(network['roads'])} roads, "
        f"{len(divisions)} {term}s in {timings['total_seconds']} s")
    _keep_card(world_dir, rid, level, log)
    progress(1.0, Text("The region's peoples are settled"))
    return _with_underworld(world_dir, record)


def _keep_card(world_dir: str, rid: str, level: str, log: Callable[[str], None], *,
               only_missing: bool = False) -> None:
    """A region world's Library card for its home region, as now settled
    (world/region_worlds.py ``save_card``). Never fails the settling."""
    from .region_worlds import card_paths, save_card
    if not wanted(world_dir, rid):
        return
    try:
        if only_missing and all(os.path.isfile(p) for p in card_paths(world_dir, rid)):
            return
        save_card(world_dir, rid, level)
    except Exception as exc:  # noqa: BLE001 - the card is a convenience
        log(f"[region] the Library card could not be saved: {exc}")


#: What the region's card counts as a river (one system, its tributaries
#: joined) and as a lake on the working ground.
RIVER_MIN_KM = 3.0
LAKE_MIN_KM2 = 0.1


def waters_and_climate(ground: Ground) -> Dict[str, Any]:
    """The region as its overview says it: its river systems (8-connected
    river cells at least :data:`RIVER_MIN_KM` long), its lakes (at least
    :data:`LAKE_MIN_KM2`) and its land's mean year, coldest and warmest
    month and rain."""
    import cv2
    out: Dict[str, Any] = {}
    river = (ground.river & ground.inside).astype(np.uint8)
    count, labels = cv2.connectedComponents(river, connectivity=8)
    sizes = np.bincount(labels.ravel(), minlength=count)[1:]
    out["rivers"] = int((sizes * ground.cell_km >= RIVER_MIN_KM).sum())
    lake = (ground.lake & ground.inside).astype(np.uint8)
    count, labels = cv2.connectedComponents(lake, connectivity=8)
    sizes = np.bincount(labels.ravel(), minlength=count)[1:]
    out["lakes"] = int((sizes * ground.cell_km ** 2 >= LAKE_MIN_KM2).sum())
    land = ground.land & ground.inside
    if land.any():
        f = ground.fields

        def mean(name):
            return round(float(np.mean(np.asarray(f[name], dtype=np.float64)[land])), 1) \
                if name in f else None

        out["climate"] = {"temp_c": mean("temp_annual"), "coldest_c": mean("temp_coldest"),
                          "warmest_c": mean("temp_warmest"),
                          "rain_mm": None if mean("precip_annual") is None
                          else int(round(mean("precip_annual")))}
    return out


def _range(values: Sequence[int]) -> Dict[str, int]:
    if not values:
        return {}
    return {"min": int(min(values)), "median": int(np.median(values)), "max": int(max(values)),
            "total": int(sum(values))}


def _realm_ref(index: Optional[int], names: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if index is None or index < 0:
        return None
    key = f"C{int(index) + 1}"
    return {"id": key, "index": int(index), "name": names.get(key)}


def _connected(count: int, roads: Sequence[Mapping[str, Any]], places) -> Dict[str, int]:
    """How many groups the roads join the places into."""
    parent = list(range(count))
    index = {p["id"]: i for i, p in enumerate(places)}

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for road in roads:
        a, b = (index[e] for e in road["endpoints"])
        parent[root(a)] = root(b)
    return {"groups": len({root(i) for i in range(count)}) if count else 0}


def _write(path: str, record: Mapping[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(record, handle, separators=(",", ":"), sort_keys=True)
    replace_file(temp, path)


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------

class _FrameLand:
    """The finest frame's land as the label placer asks for it, read from
    the working ground (an Ultra frame is never held whole)."""

    def __init__(self, record: Mapping[str, Any], land: np.ndarray):
        self.land = land
        self.ratio = record["work"]["cell_km"] / record["frame"]["cell_km"]
        self.shape = (record["frame"]["height"], record["frame"]["width"])

    def __getitem__(self, key):
        r, c = key
        rr = min(max(int(r / self.ratio), 0), self.land.shape[0] - 1)
        cc = min(max(int(c / self.ratio), 0), self.land.shape[1] - 1)
        return bool(self.land[rr, cc])


#: The shallowest label zoom each class of a region's places shows at: a
#: region's towns are its major places, named from the start (the region
#: seen whole is label zoom 0 on any screen).
LABEL_ZOOM = {"capital": 0, "city": 0, "town": 0, "castle": 2, "village": 2, "hamlet": 3}
#: The ruling realm's name is placed after the towns and the divisions.
REALM_LABEL_PRIORITY = 40


def label_zooms(width: int, height: int) -> Tuple[int, int]:
    """The label zooms a region view reaches: 0 to its deepest tile level."""
    from .region_views import pyramid
    return 0, max(1, int(pyramid(width, height)["max_level"]))


def _labels(record: Mapping[str, Any]) -> Dict[str, Any]:
    """Every name of the region placed once for all zooms: the ruling
    realm, the divisions and the places (world/continent_labels.py)."""
    from .continent_labels import PLACE_STYLES, STYLES, _candidate, candidates, place
    shape = (record["frame"]["height"], record["frame"]["width"])
    zooms = label_zooms(shape[1], shape[0])
    rows = []
    for p in record["places"]:
        base = min(LABEL_ZOOM.get(p["class"], PLACE_STYLES.get(p["class"], PLACE_STYLES["pin"])[4]),
                   zooms[1])
        # Deep tiers stagger by rank, every place of a class shown a zoom
        # before the view's deepest where it is clear of the others.
        most = 2 ** max(0, 2 * (zooms[1] - 1 - base))
        rows.append({**p, "rank": min(int(p["rank"]), max(1, most))})
    out = candidates([], rows, shape)
    if record.get("earth_features"):
        from .earth_region_names import label_candidates as earth_labels
        out.extend(earth_labels(record["earth_features"], shape))
    if record.get("underworld_features"):
        from .earth_region_names import label_candidates as underworld_labels
        out.extend(underworld_labels(record["underworld_features"], shape))
    world_places = {p["id"] for p in record["places"] if p.get("from_world")}
    for candidate in out:
        # A region's towns are its major places: named from the first zooms.
        if candidate.get("place") and candidate["class"] in LABEL_ZOOM:
            candidate["zoom"] = min(LABEL_ZOOM[candidate["class"]], zooms[1])
        if candidate.get("place") in world_places:
            # A world-scale settlement remains a landmark among the new
            # regional towns, including when the author builds its city.
            candidate["priority"] = max(candidate["priority"], PLACE_STYLES["city"][3])
    for d in record["divisions"]:
        placement, size, upper, track, bold, italic, priority, zoom = STYLES["division"]
        style = {"kind": "division", "class": "division", "placement": placement, "size": size,
                 "upper": upper, "tracking": track, "bold": bold, "italic": italic,
                 "priority": priority, "zoom": zoom, "anchor": [float(v) for v in d["label_cell"]],
                 "extent_cells": float(d["extent_cells"]), "path": None, "feature": d["id"],
                 "mark": False}
        out.append(_candidate({"id": d["id"], "rank": 1}, d["name"].upper(), style, shape=shape,
                              count=1))
    # The world's natural regions on the region, as the author edited them,
    # and the author's own regions over it (world/own_region_maps.py).
    from .own_region_maps import label_candidates
    out.extend(label_candidates(record.get("natural_regions") or [], shape, kind="region"))
    out.extend(label_candidates(record.get("own_regions") or [], shape))
    ruler = record.get("ruler")
    # The ruling realm's name across the region; a region no realm rules
    # (wild land on its planet) carries its own name, so the map seen whole
    # is never unnamed.
    if ruler and ruler.get("name"):
        title, feature = str(ruler["name"]), f"realm-{ruler['id']}"
    else:
        title, feature = str(record.get("name") or ""), f"region-{record['region']}"
    if title:
        placement, size, upper, track, bold, italic, _priority, zoom = STYLES["realm"]
        # It gives way to the region's own places: its capital often stands
        # where the realm's name would.
        style = {"kind": "realm", "class": "realm", "placement": placement, "size": size,
                 "upper": upper, "tracking": track, "bold": bold, "italic": italic,
                 "priority": REALM_LABEL_PRIORITY, "zoom": zoom,
                 "anchor": [shape[0] / 2.0, shape[1] / 2.0],
                 "extent_cells": float(max(shape)), "path": None,
                 "feature": feature, "mark": False}
        out.append(_candidate({"id": feature, "rank": 1}, title.upper(), style, shape=shape, count=1))
    out.sort(key=lambda c: (-c["priority"], c.get("place") not in world_places, c["id"]))
    land = np.ones((1, 1), dtype=bool)
    return place(out, shape, _FrameLand(record, land), zooms=zooms)


# ---------------------------------------------------------------------------
# Reading the record
# ---------------------------------------------------------------------------

def read(world_dir: str, rid: str, level: str, *, build_missing: bool = True) -> Dict[str, Any]:
    """The region's peoples record, built first when missing or out of date
    (and ``build_missing``); kept in memory for the few regions read last."""
    path = peoples_path(world_dir, rid, level)
    key, _built = _inputs(world_dir, rid, level)
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        stamp = None
    cache_key = (os.path.realpath(path), key)
    with _LOCK:
        held = _CACHE.get(cache_key)
        if held is not None and held[0] == stamp:
            _CACHE.move_to_end(cache_key)
            return _with_underworld(world_dir, _with_own_regions(
                world_dir, _with_cities(world_dir, held[1])))
        building = _BUILDING.setdefault(path, threading.Lock())
    with building:
        from .manifest import read_json
        record = read_json(path, None)
        if not isinstance(record, Mapping) or record.get("inputs") != key:
            if not build_missing:
                raise PeoplesNotBuilt("This region map's peoples are not settled yet")
            record = build(world_dir, rid, level)
        stamp = os.stat(path).st_mtime_ns
        with _LOCK:
            _CACHE[cache_key] = (stamp, record)
            while len(_CACHE) > _KEPT:
                _CACHE.popitem(last=False)
    return _with_underworld(world_dir, _with_own_regions(
        world_dir, _with_cities(world_dir, record)))


def _with_own_regions(world_dir: str, record: Dict[str, Any]) -> Dict[str, Any]:
    """The record with the world's natural regions on the region, as the
    author edited them, and the author's own regions drawn over it, laid
    out among its names (world/own_region_maps.region_view)."""
    from .own_region_maps import region_view
    return region_view(world_dir, record)


_UNDERWORLD_VIEWS: "OrderedDict[tuple, tuple]" = OrderedDict()
_UNDERWORLD_HOLD = 4
_UNDERWORLD_LOCK = threading.Lock()


def _with_underworld(world_dir: str, record: Dict[str, Any]) -> Dict[str, Any]:
    """The region map's record with the author-edited Underworld places that
    fall inside its frame, and their names among its labels. A world with no
    edits file (or an empty edit list) returns the record untouched and its
    stored bytes unchanged."""
    try:
        from . import underworld_edits
        active = underworld_edits.active(world_dir)
    except (ImportError, OSError, ValueError):
        active = False
    if not active:
        return record
    from .freshness import stat_stamp
    edits_stamp = stat_stamp(os.path.join(world_dir, "underworld_edits.json"))
    key = (id(record), edits_stamp)
    with _UNDERWORLD_LOCK:
        held = _UNDERWORLD_VIEWS.get(key)
        if held is not None and held[0] is record:
            _UNDERWORLD_VIEWS.move_to_end(key)
            return held[1]
    try:
        from .underworld import named_places, world_underworld
        records, _grids = world_underworld(world_dir)
        rid, level = str(record.get("region")), str(record.get("level") or "standard")
        plan = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)
        frame = plan["steps"][-1].frame
    except (OSError, ValueError, KeyError, TypeError):
        return record
    features = []
    for row in named_places(records):
        if not row.get("name") or row.get("lat") is None or row.get("lon") is None:
            continue
        try:
            x, y = frame.forward_km(np.array([float(row["lat"])]), np.array([float(row["lon"])]))
            fx = (float(x[0]) - frame.x_min_km) / (frame.cell_km * frame.w)
            fy = (frame.y_max_km - float(y[0])) / (frame.cell_km * frame.h)
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if not (math.isfinite(fx) and math.isfinite(fy) and 0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            continue
        cell = [min(frame.h - 1, max(0, int(fy * frame.h))),
                min(frame.w - 1, max(0, int(fx * frame.w)))]
        group = str(row.get("group") or "underworld")
        feature = {
            "id": f"underworld_{row['id']}", "gazetteer_id": f"underworld:{row['id']}",
            "name": str(row["name"]), "kind": "underworld", "group": "underworld",
            "feature_kind": row.get("kind"), "kind_label": row.get("kind_label") or "Underworld place",
            "source": row.get("source") or "derived",
            "lat": round(float(row["lat"]), 5), "lon": round(float(row["lon"]), 5),
            "at": [round(float(fx), 6), round(float(fy), 6)], "cell": cell, "rank": 1,
            "summary": (f"An Underworld {str(row.get('kind_label') or group).lower()} "
                        "in the world beneath this region."),
        }
        features.append(feature)
    view = {**record, "underworld_features": features}
    if features:
        view["labels"] = _labels(view)
    with _UNDERWORLD_LOCK:
        _UNDERWORLD_VIEWS[key] = (record, view)
        while len(_UNDERWORLD_VIEWS) > _UNDERWORLD_HOLD:
            _UNDERWORLD_VIEWS.popitem(last=False)
    return view


#: The class a world's town takes on a region map from the size of the city the
#: author built for it (world/city_world.py size_class).
CITY_CLASSES = {"metropolis": "city", "city": "city", "town": "town", "village": "village"}
_CITY_VIEWS: "OrderedDict[tuple, tuple]" = OrderedDict()


def _with_cities(world_dir: str, record: Dict[str, Any]) -> Dict[str, Any]:
    """The record as the maps read it once the author has built cities: each
    world town with a city takes its name, its people and the class they make
    it, and the labels are laid out again with them. The saved record is the
    region as it was settled and is never written here; nothing else of the
    region is settled again."""
    from .city_world import index_stamp, map_marks
    from .trade_regions import view as with_trade
    record = with_trade(world_dir, record)
    marks = map_marks(world_dir)
    if not any(p.get("id") in marks for p in record.get("places") or []):
        return record
    key = (id(record), index_stamp(world_dir))
    with _LOCK:
        held = _CITY_VIEWS.get(key)
        if held is not None and held[0] is record:
            return held[1]
    places = []
    frame = None
    for p in record["places"]:
        mark = marks.get(p.get("id"))
        if mark:
            p = {**p, "name": mark["name"], "city": {"people": mark["people"], "size": mark["size"]}}
            if p.get("class") != "capital":
                p["class"] = CITY_CLASSES[mark["size"]]
            if "population" in p:
                p["population"] = mark["people"]
            if mark.get("centre"):
                # A river town's dot and name stand where its city does, on
                # its drawn river (continent_places.at_city), as on the World map.
                from .continent_places import at_city
                if frame is None:
                    rid, level = record["region"], record["level"]
                    frame = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)["steps"][-1].frame
                p = at_city(p, mark, frame)
        places.append(p)
    view = {**record, "places": places}
    view["labels"] = _labels(view)
    with _LOCK:
        _CITY_VIEWS[key] = (record, view)
        while len(_CITY_VIEWS) > _KEPT:
            _CITY_VIEWS.popitem(last=False)
    return view


def place_of(record: Mapping[str, Any], place_id: str) -> Optional[Dict[str, Any]]:
    return next((p for p in record["places"] if p["id"] == str(place_id)), None)


def wanted(world_dir: str, rid: str) -> bool:
    """Whether a region map's build settles its peoples: a region world's
    own region always does."""
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    # A two-sided disc's back is the world's own too (world/disc_faces.py).
    return isinstance(record, Mapping) and rid in (record.get("region"),
                                                   record.get("back_region"))
