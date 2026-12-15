"""The Underworld: a subterranean layer read from the surface's saved fields.

The cave scenes (world/cave_scenes.py) lay out a battlemap cave tens of metres
across. This module answers the larger question a writer of deep roads and
sunless seas has: what lies under the whole world, and where does it come up?

Everything is read back from fields the simulation already saved, like the
geosites (world/geosites.py) it builds on, and nothing here changes the
surface. The layer is derived data: computed on request, kept in the world's
``.geosites-cache`` keyed by the fingerprint of the files it reads, and built
again when the surface changes.

What is read, and how
---------------------

* **Openness** -- how hollow the rock beneath a cell is: the karst's cave and
  sinkhole potential (world/geosite_caves.py), rift floors, the hot basalt of
  live volcanic ground, and thick water-bearing rock. Where it is high the
  cell belongs to the underworld's extent.
* **Depth tiers** -- the *upper* realm (the first kilometre: karst galleries
  and cave systems), the *middle* realm (one to four kilometres: thick
  carbonate, aquifer vaults and rift halls) and the *deep* realm (four to ten
  kilometres: the heat under volcanic arcs and deep rifts), by which of those
  readings is strongest.
* **Subterranean biomes** from heat, moisture and depth: dripstone galleries
  (the plain karst), fungal forests (wet, mild, shallow, under living ground),
  bioluminescent lakes (the wettest shallow halls), crystal caverns (hot
  hydrothermal water at depth), lava tubes (the hottest volcanic ground) and
  dead zones (frozen, bone-dry, foul-aired or deep and cold).
* **Geothermal heat zones** near volcanoes, arcs, rifts and the world's
  geothermal resource.
* **Mega-caverns** where the hollowness is greatest in thick carbonate, rift
  floors and hot ground; **tunnels** join them along the cheapest way through
  the rock -- bedding planes in sedimentary rock and faults, never across the
  deep sea.
* **Underground rivers** start where the surface water goes underground (a
  sinkhole field, a cenote, a cave mouth) and follow the surface's own
  drainage (``flow_receiver_a``, always downhill) beneath the karst until they
  come out again: at a spring where the karst ends, on the coast, in an
  underground sea, or at the floor of a closed basin.
* **Underground seas** are the largest, thickest aquifers (world/aquifers.py).
* **Portals** link the layers: cenotes, sinkhole fields, cave mouths and lava
  tubes from the geosites, the shafts of worked mines (world/deposits.py), and
  caldera vents. Each portal stands on its surface feature and leads to the
  cavern its tunnel reaches.

Names come from the world's own tongues through the geosites' namer. Every
rule is an interpretation of saved fields, not a simulation of dissolution or
magma; the records say what put them there.

Size and time are bounded: the reading runs on a grid of at most 720 columns
(a finer world is sampled down), with at most 40 caverns, 60 portals, 40
rivers and 8 seas.
"""

from __future__ import annotations

import math
import os
import threading
import zlib
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from world.geosite_candidates import _pick, _unitv
from world.geosite_ground import _Ground, smoothstep
from world.geosite_inputs import _read_json
from world.geosite_specs import CACHE_DIR, FIELDS, FINGERPRINT_FILES
from .windows_safe import replacing

SCHEMA_VERSION = 1
RULES_VERSION = 1
CACHE_FILE = "underworld.json"
GRID_FILE = "underworld.npz"
UNDERWORLD_EDITS_FILE = "underworld_edits.json"
#: The underworld's reading grid is at most this many columns.
MAX_COLS = 720
MAX_CAVERNS = 40
MAX_PORTALS = 60
MAX_RIVERS = 40
MAX_SEAS = 8
MAX_MINES = 14
#: Openness above which a cell belongs to the underworld.
EXTENT_OPENNESS = 0.2

#: The extra saved files the layer reads beside the geosites'.
UNDERWORLD_FILES = FINGERPRINT_FILES + ("aquifers.json", "transport_source.json")
#: The extra fields it reads beside the geosites'.
EXTRA_FIELDS = ("flow_receiver_a", "aquifer_id")

TIERS = (
    (1, "upper", "Upper realm", "The first kilometre: karst galleries and cave systems."),
    (2, "middle", "Middle realm", "One to four kilometres down: aquifer vaults, thick limestone and rift halls."),
    (3, "deep", "Deep realm", "Four to ten kilometres down, where the rock grows hot."),
)
TIER_NAMES = {value: key for value, key, _label, _note in TIERS}
TIER_DEPTH_M = {1: (120, 950), 2: (1000, 3800), 3: (4000, 9500)}

#: (value, key, label, colour, note) of each subterranean biome.
BIOMES = (
    (1, "dripstone", "Dripstone galleries", "#8a7fa6",
     "Plain karst: stalactites, flowstone and dry galleries."),
    (2, "fungal_forest", "Fungal forests", "#7fae6a",
     "Wet, mild halls under living ground, where fungi feed on what the water carries down."),
    (3, "glow_lakes", "Bioluminescent lakes", "#4fc3c8",
     "The wettest shallow halls: still lakes lit by glowing life."),
    (4, "crystal_caverns", "Crystal caverns", "#c9a6e8",
     "Hot mineral water at depth has grown great crystals."),
    (5, "lava_tubes", "Lava tubes", "#e0703f",
     "Drained lava rivers and live magma halls under the volcanic ground."),
    (6, "dead_zone", "Dead zones", "#6d6a66",
     "Frozen, bone-dry or foul-aired rock where nothing lives."),
    (7, "underground_sea", "Underground seas", "#2f6fa8",
     "The largest, thickest bodies of water-bearing rock."),
)
BIOME_KEYS = {value: key for value, key, _l, _c, _n in BIOMES}
BIOME_VALUES = {key: value for value, key, _l, _c, _n in BIOMES}
BIOME_LABELS = {key: label for _v, key, label, _c, _n in BIOMES}

#: Passage codes on the passage grid.
PASSAGE_TUNNEL, PASSAGE_CAVERN, PASSAGE_SEA, PASSAGE_RIVER, PASSAGE_PORTAL = 1, 2, 3, 4, 5

#: geosite kind -> portal kind
PORTAL_FROM_GEOSITE = {"cenote": "cenote", "sinkholes": "sinkhole", "karst_cave": "cave_mouth",
                       "lava_tube": "lava_tube", "caldera": "caldera_vent"}
PORTAL_LABELS = {"cenote": "Cenote", "sinkhole": "Sinkhole", "cave_mouth": "Cave mouth",
                 "lava_tube": "Lava tube mouth", "caldera_vent": "Caldera vent", "mine": "Mine shaft"}
#: Where each portal kind comes down to.
PORTAL_TIER = {"cenote": 1, "sinkhole": 1, "cave_mouth": 1, "lava_tube": 1, "mine": 2,
               "caldera_vent": 3}
#: The portal kinds whose water goes underground: an underground river starts there.
SINK_PORTALS = ("cenote", "sinkhole", "cave_mouth")
#: Worked deposits mined from the surface or the river, not by a shaft.
_OPEN_WORKINGS = {"limestone", "marble", "geothermal", "phosphate", "obsidian", "petroleum",
                  "natural_gas", "amber", "alum"}
_OPEN_SETTINGS = {"placer", "pan", "salar", "caliche", "laterite", "coastal_forest", "peat", "fumarole"}

CAVERN_KINDS = {"karst": "mega_cavern", "rift": "rift_chasm", "thermal": "magma_hall",
                "aquifer": "aquifer_vault"}
KIND_LABELS = {"mega_cavern": "Mega-cavern", "rift_chasm": "Rift chasm", "magma_hall": "Magma hall",
               "aquifer_vault": "Aquifer vault", "underground_sea": "Underground sea",
               "underground_river": "Underground river", "tunnel": "Tunnel", **PORTAL_LABELS}


def _rng(seed: int, *parts: Any) -> np.random.Generator:
    key = ":".join(str(part) for part in (int(seed), "underworld") + parts)
    return np.random.default_rng(zlib.crc32(key.encode("utf-8")))


def fingerprint(world_dir: str) -> str:
    """Changes when any file the layer reads changes."""
    import hashlib
    parts: List[str] = [f"schema={SCHEMA_VERSION}", f"rules={RULES_VERSION}"]
    for name in UNDERWORLD_FILES:
        try:
            stat = os.stat(os.path.join(world_dir, name))
        except OSError:
            parts.append(f"{name}:missing")
        else:
            parts.append(f"{name}:{stat.st_size}:{stat.st_mtime_ns}")
    # Author edits are part of the reading only when the file exists: a world
    # with no edits file keeps the exact fingerprint (and cache bytes) it had.
    edits_path = os.path.join(world_dir, UNDERWORLD_EDITS_FILE)
    if os.path.isfile(edits_path):
        try:
            with open(edits_path, "rb") as stream:
                digest = hashlib.sha256(stream.read()).hexdigest()
            parts.append(f"{UNDERWORLD_EDITS_FILE}:{digest}")
        except OSError:
            parts.append(f"{UNDERWORLD_EDITS_FILE}:unreadable")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def reading_factor(rows: int, cols: int) -> int:
    """How many native cells one reading cell spans along each axis."""
    factor = 1
    while cols // (factor * 2) >= MAX_COLS and rows % (factor * 2) == 0 and cols % (factor * 2) == 0:
        factor *= 2
    return factor


# ---------------------------------------------------------------------------
# Fields
# ---------------------------------------------------------------------------

class _Reading:
    """The per-cell readings of the underworld on its reading grid."""

    def __init__(self, g: _Ground, karst: Mapping[str, np.ndarray]):
        self.g = g
        none = np.zeros(g.shape, bool)
        cave = np.asarray(karst["cave_potential"], dtype=float)
        sink = np.asarray(karst["sinkhole_potential"], dtype=float)
        rock = g.rock
        sedimentary = (rock.get("carbonate_platform", none) | rock.get("sedimentary_basin", none)).astype(float)
        volcanic = (rock.get("volcanic_arc", none) | rock.get("rift_basalt", none)
                    | rock.get("flood_basalt", none))
        aquifer = smoothstep(40.0, 420.0, getattr(g, "aquifer_thickness", np.zeros(g.shape)))
        # Thick carbonate: a platform or a basin with a thick saturated body.
        thick = np.maximum(rock.get("carbonate_platform", none) * (0.55 + 0.45 * aquifer),
                           0.6 * rock.get("sedimentary_basin", none) * aquifer)
        rift = np.clip(g.rift_intensity / g.bint_top, 0.0, 1.0) * smoothstep(320.0, 0.0, g.d_rift)
        arc = np.clip(g.arc_intensity / g.bint_top, 0.0, 1.0) * smoothstep(320.0, 60.0, g.d_arc)
        heat = np.maximum.reduce([
            np.clip(g.geothermal, 0.0, 1.0),
            0.85 * arc,
            0.8 * rift,
            0.7 * np.clip(g.igneous, 0.0, 1.0),
        ])
        fault = smoothstep(180.0, 0.0, g.d_fault)
        ground = g.land.astype(float)
        self.cave, self.sink, self.thick, self.rift, self.heat = cave, sink, thick, rift, heat
        self.aquifer, self.fault, self.sedimentary, self.volcanic = aquifer, fault, sedimentary, volcanic
        openness = np.maximum.reduce([
            cave, 0.8 * sink, 0.75 * rift, 0.7 * heat * (0.5 + 0.5 * volcanic),
            0.55 * thick, 0.35 * aquifer * sedimentary,
        ]) * ground
        self.openness = np.clip(openness, 0.0, 1.0)
        upper = 1.1 * np.maximum(cave, sink)
        middle = np.maximum.reduce([0.8 * thick, 0.85 * rift, 0.4 * aquifer * sedimentary])
        deep = np.maximum(0.95 * heat, 0.6 * rift * g.continental)
        stack = np.stack([upper, middle, deep])
        self.tier = (np.argmax(stack, axis=0) + 1).astype(np.uint8)
        wet = smoothstep(250.0, 1700.0, g.precip)
        self.moisture = np.clip(0.55 * wet + 0.35 * aquifer + 0.25 * g.river.astype(float), 0.0, 1.0)
        self.cold = np.maximum(g.permafrost, g.ice)
        self.foul = np.maximum(np.clip(g.hydrocarbons, 0, 1), np.clip(g.evaporites, 0, 1))

    def biome(self, extent: np.ndarray, sea: np.ndarray) -> np.ndarray:
        """Each underworld cell's subterranean biome value (0 outside)."""
        g = self.g
        out = np.zeros(g.shape, dtype=np.uint8)
        tier, heat, wet = self.tier, self.heat, self.moisture
        out[extent] = BIOME_VALUES["dripstone"]
        fungal = extent & (wet >= 0.4) & (tier <= 2) & (g.temp > 4.0) & (heat < 0.45)
        out[fungal] = BIOME_VALUES["fungal_forest"]
        glow = extent & (wet >= 0.62) & (tier <= 2) & (heat < 0.4)
        out[glow] = BIOME_VALUES["glow_lakes"]
        crystal = extent & (heat >= 0.3) & (heat < 0.62) & (tier >= 2)
        out[crystal] = BIOME_VALUES["crystal_caverns"]
        dead = extent & ((self.cold >= 0.5) | (wet < 0.12) | (self.foul >= 0.55)
                         | ((tier == 3) & (heat < 0.25)))
        out[dead] = BIOME_VALUES["dead_zone"]
        lava = extent & (heat >= 0.62) & (self.volcanic | (self.rift > 0.5))
        out[lava] = BIOME_VALUES["lava_tubes"]
        out[sea] = BIOME_VALUES["underground_sea"]
        return out

    def heat_class(self, extent: np.ndarray) -> np.ndarray:
        """0 none, 1 warm, 2 searing: the geothermal heat zones."""
        out = np.zeros(self.g.shape, dtype=np.uint8)
        out[extent & (self.heat >= 0.4)] = 1
        out[extent & (self.heat >= 0.68)] = 2
        return out


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------

def _sample(fields: Mapping[str, Any], factor: int) -> Dict[str, Any]:
    if factor == 1:
        return dict(fields)
    out = {}
    for name, value in fields.items():
        array = np.asarray(value)
        if array.ndim == 2:
            # The cell in the middle of each block stands for the block.
            half = factor // 2
            out[name] = array[half::factor, half::factor]
        else:
            out[name] = value
    return out


def _latlon(g: _Ground, r: int, c: int) -> Tuple[float, float]:
    lat, lon = g.latlon(r, c)
    return round(lat, 4), round(lon, 4)


def _points(g: _Ground, cells: Sequence[Tuple[int, int]], every: int = 1) -> List[List[float]]:
    """[lon, lat] points along a path of reading cells, every ``every``-th
    kept (the ends always)."""
    keep = list(cells[::max(1, every)])
    if cells and keep[-1] != cells[-1]:
        keep.append(cells[-1])
    return [[round(float(g.lon_c[c]), 4), round(float(g.lat_c[r]), 4)] for r, c in keep]


def _path_km(g: _Ground, cells: Sequence[Tuple[int, int]]) -> float:
    if len(cells) < 2:
        return 0.0
    xyz = g.grid.xyz[tuple(np.array(cells).T)]
    dots = np.clip(np.sum(xyz[1:] * xyz[:-1], axis=1), -1.0, 1.0)
    return float(np.sum(np.arccos(dots)) * g.radius_km)


def _caverns(g: _Ground, reading: _Reading, extent: np.ndarray, seed: int) -> List[Dict[str, Any]]:
    """The mega-caverns: greatest hollowness in thick carbonate, rift floors
    and hot ground."""
    rng = _rng(seed, "caverns")
    score = reading.openness * np.maximum.reduce([
        0.55 + 0.45 * reading.thick, 0.5 + 0.5 * reading.rift, 0.4 + 0.5 * reading.heat])
    extent_km2 = float(g.area[extent].sum())
    count = int(np.clip(round(math.sqrt(extent_km2 / 90000.0)), 3 if extent.any() else 0, MAX_CAVERNS))
    spacing = max(320.0, 0.06 * g.radius_km)
    out = []
    for r, c, s in _pick(g, score, extent & g.ground, count, spacing, rng):
        settings = {"karst": max(reading.cave[r, c], 0.85 * reading.thick[r, c]),
                    "rift": reading.rift[r, c],
                    "thermal": reading.heat[r, c] * (0.85 + 0.3 * reading.volcanic[r, c]),
                    "aquifer": 0.6 * reading.aquifer[r, c] * reading.sedimentary[r, c]}
        setting = max(settings, key=lambda key: (settings[key], key))
        tier = int(reading.tier[r, c])
        low, high = TIER_DEPTH_M[tier]
        draw = rng.random(2)
        lat, lon = _latlon(g, r, c)
        out.append({
            "kind": CAVERN_KINDS[setting], "setting": setting, "row": int(r), "col": int(c),
            "lat": lat, "lon": lon, "tier": TIER_NAMES[tier],
            "depth_m": int(round(low + (high - low) * draw[0], -1)),
            "span_km": round(4.0 + 70.0 * float(s) ** 2 * (0.4 + 0.6 * draw[1]), 1),
            "openness": round(float(s), 2),
            "reason": {
                "karst": "Thick, wet limestone dissolved into one great hall",
                "rift": "The floor of a rift pulled apart into a chasm under the ground",
                "thermal": "Hot rock and mineral water hollowed a hall above the magma",
                "aquifer": "Thick water-bearing sandstone drained into a vaulted cistern",
            }[setting],
        })
    return out


def _portals(g: _Ground, factor: int, sites: Sequence[Mapping[str, Any]],
             deposits: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Every portal on its surface feature, geosites first, then mine shafts."""
    out: List[Dict[str, Any]] = []
    for site in sites:
        kind = PORTAL_FROM_GEOSITE.get(site.get("kind"))
        if not kind:
            continue
        if kind == "caldera_vent" and site.get("status") == "extinct":
            continue
        out.append({"kind": kind, "source": "geosite", "source_id": site["id"],
                    "source_kind": site["kind"], "name": site.get("name"),
                    "lat": float(site["lat"]), "lon": float(site["lon"]),
                    "native": [int(site["row"]), int(site["col"])],
                    "row": int(site["row"]) // factor, "col": int(site["col"]) // factor,
                    "elevation_m": site.get("elevation_m")})
    out.sort(key=lambda row: (list(PORTAL_LABELS).index(row["kind"]), row["source_id"]))
    out = out[:MAX_PORTALS - MAX_MINES]
    taken = [_unitv(row["lat"], row["lon"]) for row in out]
    mines = [row for row in deposits if row.get("worked") and row.get("group") in ("metals", "gems", "other")
             and row.get("mineral") not in _OPEN_WORKINGS and row.get("setting") not in _OPEN_SETTINGS
             and not row.get("offshore")]
    mines.sort(key=lambda row: (-float(row.get("richness") or 0.0), str(row.get("id"))))
    min_dot = math.cos(200.0 / g.radius_km)
    shafts = 0
    for row in mines:
        if shafts >= MAX_MINES:
            break
        v = _unitv(float(row["lat"]), float(row["lon"]))
        if taken and float(np.max(np.asarray(taken) @ v)) > min_dot:
            continue
        taken.append(v)
        shafts += 1
        out.append({"kind": "mine", "source": "deposit", "source_id": row["id"],
                    "source_kind": row.get("mineral"), "name": row.get("name"),
                    "mineral": row.get("mineral_name") or row.get("mineral"),
                    "lat": float(row["lat"]), "lon": float(row["lon"]),
                    "native": [int(row["row"]), int(row["col"])],
                    "row": int(row["row"]) // factor, "col": int(row["col"]) // factor,
                    "elevation_m": int(round(float(g.elevation[int(row["row"]) // factor,
                                                               int(row["col"]) // factor])))})
    for k, row in enumerate(out, 1):
        row["id"] = f"P{k}"
        row["tier"] = TIER_NAMES[PORTAL_TIER[row["kind"]]]
        row["kind_label"] = PORTAL_LABELS[row["kind"]]
    return out


def _seas(g: _Ground, factor: int, aquifer_id: Optional[np.ndarray], thickness: np.ndarray,
          table: Sequence[Mapping[str, Any]]) -> Tuple[List[Dict[str, Any]], np.ndarray]:
    """The underground seas: the thickest, largest aquifers, each the
    thickest part of its body. Returns the seas and each cell's sea (its
    index, -1 elsewhere)."""
    which = np.full(g.shape, -1, dtype=np.int16)
    if aquifer_id is None or not table:
        return [], which
    rows = [row for row in table if isinstance(row, Mapping) and row.get("id")
            and float(row.get("saturated_thickness_m") or 0.0) >= 150.0]
    rows.sort(key=lambda row: (-float(row.get("stored_water_km3") or 0.0), str(row["id"])))
    out = []
    for row in rows[:MAX_SEAS]:
        try:
            number = int(str(row["id"]).split("_")[-1])
        except ValueError:
            continue
        body = (aquifer_id == number) & g.land
        if body.sum() < 3:
            continue
        thick = thickness[body]
        core = body & (thickness >= np.quantile(thick, 0.7)) & (which < 0)
        if core.sum() < 2:
            continue
        which[core] = len(out)
        cells = np.argwhere(core)
        k = int(np.argmax(thickness[core]))
        r, c = (int(v) for v in cells[k])
        lat, lon = _latlon(g, r, c)
        out.append({"kind": "underground_sea", "aquifer": row["id"], "row": r, "col": c,
                    "lat": lat, "lon": lon, "tier": "middle",
                    "area_km2": round(float(g.area[core].sum()), -2),
                    "depth_m": int(round(float(np.median(g.water_depth[core])) + 600.0, -1)),
                    "thickness_m": int(round(float(row.get("saturated_thickness_m") or 0.0))),
                    "stored_water_km3": round(float(row.get("stored_water_km3") or 0.0)),
                    "renewable": bool(row.get("renewable")),
                    "reason": "The thickest part of a great body of water-bearing rock: a sea without a sky"})
    for k, row in enumerate(out, 1):
        row["id"] = f"S{k}"
    return out, which


def _rivers(g: _Ground, native: Mapping[str, np.ndarray], factor: int, open_ground: np.ndarray,
            portals: Sequence[Dict[str, Any]], seas: Sequence[Mapping[str, Any]], sea_of: np.ndarray,
            river_cells: Mapping[int, str]) -> List[Dict[str, Any]]:
    """Underground rivers from the sinks, beneath the karst along the
    surface's own drainage, to where they come out."""
    receiver = native.get("flow_receiver_a")
    land = np.asarray(native["land"], dtype=bool)
    elevation = np.asarray(native["elevation"], dtype=float)
    if receiver is None or np.shape(receiver) != land.shape:
        return []
    receiver = np.asarray(receiver, dtype=np.int64).reshape(-1)
    rows, cols = land.shape
    flat_land = land.reshape(-1)
    out = []
    seen: set = set()
    for portal in portals:
        if portal["kind"] not in SINK_PORTALS or len(out) >= MAX_RIVERS:
            continue
        r0, c0 = portal["native"]
        cell = r0 * cols + c0
        if cell in seen:
            continue
        path = [cell]
        outlet = None
        outlet_sea = None
        steps = 0
        while steps < 4 * (rows + cols):
            steps += 1
            nxt = int(receiver[cell])
            if nxt < 0 or nxt == cell:
                outlet = "sump"
                break
            if not flat_land[nxt]:
                # Out under the shore: a spring on the sea floor off it.
                path.append(nxt)
                outlet = "coast"
                break
            nr, nc = divmod(nxt, cols)
            cr, cc = min(nr // factor, g.rows - 1), min(nc // factor, g.cols - 1)
            path.append(nxt)
            cell = nxt
            if sea_of[cr, cc] >= 0:
                outlet = "sea"
                outlet_sea = seas[int(sea_of[cr, cc])]["id"]
                break
            if not open_ground[cr, cc]:
                outlet = "spring"
                break
        if outlet is None or len(path) < 2:
            continue
        seen.update(path)
        cells = [divmod(int(k), cols) for k in path]
        native_lat = 90.0 - (np.array([r for r, _ in cells]) + 0.5) * 180.0 / rows
        native_lon = -180.0 + (np.array([c for _, c in cells]) + 0.5) * 360.0 / cols
        points = [[round(float(lon), 4), round(float(lat), 4)] for lat, lon in zip(native_lat, native_lon)]
        xyz = np.stack([np.cos(np.radians(native_lat)) * np.cos(np.radians(native_lon)),
                        np.cos(np.radians(native_lat)) * np.sin(np.radians(native_lon)),
                        np.sin(np.radians(native_lat))], axis=1)
        length = float(np.sum(np.arccos(np.clip(np.sum(xyz[1:] * xyz[:-1], axis=1), -1, 1)))) * g.radius_km
        end = path[-1]
        joins = river_cells.get(int(end)) if outlet == "spring" else None
        out.append({
            "kind": "underground_river", "sink_portal": portal["id"], "outlet": outlet,
            "lat": points[0][1], "lon": points[0][0],
            "outlet_lat": points[-1][1], "outlet_lon": points[-1][0],
            "native_path": [int(k) for k in path],
            "points": points, "length_km": round(length, 1),
            "sink_elevation_m": int(round(float(elevation.reshape(-1)[path[0]]))),
            "outlet_elevation_m": int(round(float(elevation.reshape(-1)[end]))),
            "joins_river": joins, "outlet_sea": outlet_sea, "tier": "upper",
            "reason": {"spring": "Swallowed by the karst and given back at a spring where the limestone ends",
                       "coast": "Swallowed by the karst and run out under the shore into the sea",
                       "sea": "Swallowed by the karst and drained into an underground sea",
                       "sump": "Swallowed by the karst and lost in a sump under a closed basin"}[outlet],
        })
    for k, row in enumerate(out, 1):
        row["id"] = f"R{k}"
    return out


def _tunnels(g: _Ground, reading: _Reading, nodes: Sequence[Dict[str, Any]],
             caverns: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[List[Tuple[int, int]]]]:
    """Tunnels joining the caverns (a spanning tree and a few loops) and
    each portal and sea to its nearest cavern, carved along the cheapest way
    through the rock."""
    from .transport_routing import NativeRouter
    mask = g.land | (g.elevation > -250.0)
    ease = np.clip(reading.openness + 0.5 * reading.fault + 0.3 * reading.sedimentary, 0.0, 1.0)
    cost = 1.0 / (0.2 + 0.8 * ease)
    router = NativeRouter(mask, g.radius_km)
    labels = router.labels
    xyz = np.array([_unitv(n["lat"], n["lon"]) for n in caverns]) if caverns else np.zeros((0, 3))
    pairs: List[Tuple[int, int]] = []
    index = {id(n): k for k, n in enumerate(nodes)}
    cav_index = [index[id(n)] for n in caverns]
    # A spanning tree of the caverns in each connected body of rock (Prim's).
    groups: Dict[int, List[int]] = {}
    for k, n in enumerate(caverns):
        groups.setdefault(int(labels[n["row"], n["col"]]), []).append(k)
    for members in groups.values():
        if len(members) < 2:
            continue
        inside = {members[0]}
        best = {m: (float(np.arccos(np.clip(xyz[m] @ xyz[members[0]], -1, 1))), members[0])
                for m in members[1:]}
        lengths = []
        while best:
            m = min(best, key=lambda key: (best[key][0], key))
            d, parent = best.pop(m)
            pairs.append((cav_index[parent], cav_index[m]))
            lengths.append(d)
            inside.add(m)
            for o in best:
                dd = float(np.arccos(np.clip(xyz[o] @ xyz[m], -1, 1)))
                if dd < best[o][0]:
                    best[o] = (dd, m)
        # A few loops: each cavern's nearest other cavern, when the tree
        # did not already join them and it is not far.
        longest = max(lengths) if lengths else 0.0
        loops = 0
        for m in members:
            if loops >= max(1, len(members) // 3):
                break
            others = [o for o in members if o != m]
            o = min(others, key=lambda key: (float(np.arccos(np.clip(xyz[key] @ xyz[m], -1, 1))), key))
            pair = (cav_index[min(m, o)], cav_index[max(m, o)])
            if pair in pairs or pair[::-1] in pairs:
                continue
            if float(np.arccos(np.clip(xyz[o] @ xyz[m], -1, 1))) <= 0.8 * longest:
                pairs.append(pair)
                loops += 1
    # Every portal and sea to its nearest cavern in the same body of rock.
    for n in nodes:
        if n["kind"] in CAVERN_KINDS.values():
            continue
        label = int(labels[n["row"], n["col"]]) if mask[n["row"], n["col"]] else -1
        same = [k for k, c in enumerate(caverns) if int(labels[c["row"], c["col"]]) == label]
        if not same:
            continue
        v = _unitv(n["lat"], n["lon"])
        k = min(same, key=lambda key: (float(np.arccos(np.clip(xyz[key] @ v, -1, 1))), key))
        n["leads_to"] = caverns[k]["id"]
        if (n["row"], n["col"]) != (caverns[k]["row"], caverns[k]["col"]):
            pairs.append((index[id(n)], cav_index[k]))
    out, carved = [], []
    for a, b in pairs:
        na, nb = nodes[a], nodes[b]
        path = router.solve(cost, (na["row"], na["col"]), (nb["row"], nb["col"]))
        if not path or len(path) < 2:
            continue
        cells = [tuple(int(v) for v in cell) for cell in path]
        along = tuple(np.array(cells).T)
        settings = {"bedding": float(np.mean(reading.sedimentary[along])),
                    "fault": float(np.mean(np.maximum(reading.fault[along], reading.rift[along]))),
                    "lava": float(np.mean(reading.heat[along] * (0.5 + 0.5 * reading.volcanic[along])))}
        kind = max(settings, key=lambda key: (settings[key], key))
        if settings[kind] < 0.2:
            kind = "fissure"
        under_sea = int(np.sum(~g.land[along]))
        out.append({"a": na["id"], "b": nb["id"], "kind": kind,
                    "length_km": round(_path_km(g, cells), 1),
                    "under_sea_cells": under_sea,
                    "points": _points(g, cells, 2)})
        carved.append(cells)
    for k, row in enumerate(out, 1):
        row["id"] = f"T{k}"
    return out, carved


# ---------------------------------------------------------------------------
# The whole layer
# ---------------------------------------------------------------------------

def place(fields: Mapping[str, Any], *, seed: int, radius_km: float,
          sites: Sequence[Mapping[str, Any]] = (), deposits: Sequence[Mapping[str, Any]] = (),
          aquifers: Sequence[Mapping[str, Any]] = (),
          river_cells: Optional[Mapping[int, str]] = None) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """The underworld of one world's fields, before names. Pure: the same
    fields, seed, sites, deposits and aquifers give the same layer.

    Returns the records and the reading grids (biome, tier, heat, passage)."""
    from world.geosite_caves import karst_fields
    land = np.asarray(fields["land"], dtype=bool)
    rows, cols = land.shape
    factor = reading_factor(rows, cols)
    small = _sample(fields, factor)
    g = _Ground(small, radius_km=radius_km)
    thickness = np.asarray(small.get("aquifer_thickness_m", np.zeros(g.shape)), dtype=float)
    if thickness.shape != g.shape:
        thickness = np.zeros(g.shape)
    g.aquifer_thickness = thickness
    karst = karst_fields(small, ground=g)
    reading = _Reading(g, karst)
    open_ground = reading.openness >= EXTENT_OPENNESS
    aquifer_id = small.get("aquifer_id")
    aquifer_id = np.asarray(aquifer_id) if aquifer_id is not None and np.shape(aquifer_id) == g.shape else None
    seas, sea_of = _seas(g, factor, aquifer_id, thickness, aquifers)
    sea_mask = sea_of >= 0
    extent = open_ground | sea_mask
    caverns = _caverns(g, reading, extent, seed)
    for k, row in enumerate(caverns, 1):
        row["id"] = f"C{k}"
    portals = _portals(g, factor, sites, deposits)
    rivers = _rivers(g, fields, factor, open_ground, portals, seas, sea_of, river_cells or {})
    nodes = list(caverns) + list(portals) + list(seas)
    tunnels, carved = _tunnels(g, reading, nodes, caverns)
    passage = np.zeros(g.shape, dtype=np.uint8)
    for cells in carved:
        passage[tuple(np.array(cells).T)] = PASSAGE_TUNNEL
        # A diagonal step is cut through a corner too, so the tunnel is one
        # passage edge to edge, as a journey's router reads it.
        for (r0, c0), (r1, c1) in zip(cells[:-1], cells[1:]):
            if r0 != r1 and c0 != c1:
                passage[r0, c1] = PASSAGE_TUNNEL
    for row in rivers:
        cells = {(min((k // cols) // factor, g.rows - 1), min((k % cols) // factor, g.cols - 1))
                 for k in row["native_path"]}
        for cell in cells:
            if passage[cell] == 0:
                passage[cell] = PASSAGE_RIVER
    passage[sea_mask] = PASSAGE_SEA
    for row in caverns:
        passage[row["row"], row["col"]] = PASSAGE_CAVERN
    for row in portals:
        passage[row["row"], row["col"]] = PASSAGE_PORTAL
    # Tunnels, rivers and halls are underworld wherever they run.
    extent = extent | (passage > 0)
    biome = reading.biome(extent, sea_mask)
    heat = reading.heat_class(extent)
    tier = np.where(extent, reading.tier, 0).astype(np.uint8)
    for row in caverns + seas:
        row["biome"] = BIOME_KEYS.get(int(biome[row["row"], row["col"]]), "dripstone")
    for row in portals:
        row["biome"] = BIOME_KEYS.get(int(biome[row["row"], row["col"]]), "dripstone")
    area = g.area
    counts = {
        "extent_km2": round(float(area[extent].sum()), -3),
        "land_share": round(float(area[extent & g.land].sum()) / max(float(area[g.land].sum()), 1.0), 3),
        "caverns": len(caverns), "tunnels": len(tunnels), "rivers": len(rivers), "seas": len(seas),
        "portals": len(portals),
        "portal_kinds": {kind: sum(1 for p in portals if p["kind"] == kind) for kind in PORTAL_LABELS
                         if any(p["kind"] == kind for p in portals)},
        "biomes_km2": {key: round(float(area[biome == value].sum()), -3) for value, key, *_ in BIOMES
                       if (biome == value).any()},
        "tiers_km2": {TIER_NAMES[value]: round(float(area[tier == value].sum()), -3) for value in (1, 2, 3)},
        "heat_km2": round(float(area[heat > 0].sum()), -3),
        "tunnel_km": round(sum(t["length_km"] for t in tunnels)),
    }
    records = {"shape": [g.rows, g.cols], "native_shape": [rows, cols], "factor": factor,
               "caverns": caverns, "portals": portals, "rivers": rivers, "seas": seas,
               "tunnels": tunnels, "counts": counts}
    grids = {"biome": biome, "tier": tier, "heat": heat, "passage": passage}
    return records, grids


def _name_all(world_dir: str, seed: int, records: Dict[str, Any], sites: Sequence[Mapping[str, Any]]) -> None:
    """Names in the world's tongues for the caverns, seas and rivers, and for
    the portals that have none of their own."""
    from world import geosite_naming
    # The namer reads the realm grid to choose a tongue; the reading grid's
    # realms are enough.
    g = records.pop("_ground")
    namer = geosite_naming._Namer(world_dir, seed, g)
    for site in sites:
        if site.get("name"):
            namer.taken.add(str(site["name"]).casefold())
    # A world without tongues of its own names a place for its nearest town.
    from world.geosite_inputs import _settlements
    from .deposits import great_circle_km
    towns = _settlements(world_dir)
    town_lat = np.array([town["lat"] for town in towns], dtype=float)
    town_lon = np.array([town["lon"] for town in towns], dtype=float)

    def draft(row, kind, cell):
        # Composed as a cave's name is (world/geosite_naming.py), by an id of
        # its own so a new cavern never renames a cave.
        out = {"kind": kind, "family": "cave", "id": f"U{row['id']}", "row": cell[0], "col": cell[1]}
        if towns:
            lat, lon = g.latlon(*cell)
            k = int(np.argmin(great_circle_km(lat, lon, town_lat, town_lon, g.radius_km)))
            out["nearest_settlement"] = {"name": towns[k]["name"]}
        return out

    for group in ("caverns", "seas", "rivers"):
        for row in records[group]:
            cell = (records["_river_cells"][row["id"]] if group == "rivers"
                    else (row.get("row", 0), row.get("col", 0)))
            named = namer.name(draft(row, row["kind"], cell))
            row.update({key: value for key, value in named.items() if value})
            row["kind_label"] = KIND_LABELS[row["kind"]]
            row["label"] = row.get("name") or KIND_LABELS[row["kind"]]
    for row in records["portals"]:
        if not row.get("name"):
            kind = row["kind"] if row["kind"] in ("mine", "caldera_vent") else "mega_cavern"
            named = namer.name(draft(row, kind, (row["row"], row["col"])))
            row.update({key: value for key, value in named.items() if value})
        row["label"] = row.get("name") or PORTAL_LABELS[row["kind"]]
    records.pop("_river_cells", None)


def build(world_dir: str, *, write_cache: bool = True) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """Read, place and name the underworld of a saved world (uncached).

    It reads the geosites (kept in the same .geosites-cache as the
    underworld itself, when ``write_cache``) and the worked deposits, which
    it never writes: the mineral layer's own cache is that layer's to keep,
    and a reader that only opens the underworld must leave the world's
    other files as they were."""
    import time
    started = time.perf_counter()
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved data to read an underworld from.")
    config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
    seed = int(config.get("seed", 0) or 0)
    radius_km = float(config.get("radius_km", 6100.0) or 6100.0)
    with np.load(path, allow_pickle=False) as data:
        if "land" not in data.files or "elevation" not in data.files:
            raise ValueError("This world's saved data has no land or elevation.")
        fields = {name: np.asarray(data[name]) for name in FIELDS + EXTRA_FIELDS if name in data.files}
    from world.geosites import world_geosites
    sites = world_geosites(world_dir, write_cache=write_cache).get("sites") or []
    try:
        from world.deposits import world_deposits
        deposits = world_deposits(world_dir, write_cache=False).get("deposits") or []
    except (OSError, ValueError, KeyError, TypeError):
        deposits = []
    aquifers = (_read_json(os.path.join(world_dir, "aquifers.json")) or {}).get("aquifers") or []
    summary = _read_json(os.path.join(world_dir, "world_summary.json")) or {}
    from world.geosite_inputs import _river_cells
    river_cells = _river_cells(world_dir, summary)
    records, grids = place(fields, seed=seed, radius_km=radius_km, sites=sites, deposits=deposits,
                           aquifers=aquifers, river_cells=river_cells)
    factor = records["factor"]
    rows, cols = records["native_shape"]
    records["_ground"] = _Ground(_sample(fields, factor), radius_km=radius_km)
    # A river is named for the ground halfway along it.
    records["_river_cells"] = {}
    for row in records["rivers"]:
        middle = row["native_path"][len(row["native_path"]) // 2]
        records["_river_cells"][row["id"]] = (min((middle // cols) // factor, records["shape"][0] - 1),
                                              min((middle % cols) // factor, records["shape"][1] - 1))
    _name_all(world_dir, seed, records, sites)
    names = (summary.get("names") or {}).get("rivers") or {}
    for row in records["rivers"]:
        if row.get("joins_river"):
            row["joins_river_name"] = names.get(row["joins_river"])
        row.pop("native_path", None)
    # Author edits are laid over the named rule reading, in order. With no
    # edits file nothing here runs, so records, grids and cache bytes are
    # exactly the rule reading's own.
    from . import underworld_edits
    if underworld_edits.has_edits(world_dir):
        document = underworld_edits.read(world_dir)
        if document["edits"]:
            underworld_edits.apply(records, grids, document["edits"],
                                   fields=fields, radius_km=radius_km)
    records["counts"]["seconds"] = round(time.perf_counter() - started, 2)
    records.update(schema_version=SCHEMA_VERSION, rules_version=RULES_VERSION, seed=seed,
                   radius_km=radius_km,
                   tiers=[{"key": key, "label": label, "note": note} for _v, key, label, note in TIERS],
                   biomes=[{"key": key, "label": label, "colour": colour, "note": note}
                           for _v, key, label, colour, note in BIOMES])
    return records, grids


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()
_MEMORY: Dict[str, tuple] = {}
_BUILDING: Dict[str, threading.Lock] = {}


def _load_cached(world_dir: str, key: str):
    cache = os.path.join(world_dir, CACHE_DIR)
    records = _read_json(os.path.join(cache, CACHE_FILE))
    if not (isinstance(records, dict) and records.get("fingerprint") == key
            and records.get("schema_version") == SCHEMA_VERSION):
        return None
    try:
        with np.load(os.path.join(cache, GRID_FILE), allow_pickle=False) as data:
            if str(data["fingerprint"]) != key:
                return None
            grids = {name: np.asarray(data[name]) for name in ("biome", "tier", "heat", "passage")}
    except (OSError, KeyError, ValueError):
        return None
    return records, grids


def world_underworld(world_dir: str, *, write_cache: bool = True) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """The underworld of a saved world, computed once per fingerprint and
    kept in ``<world>/.geosites-cache/underworld.json`` and ``underworld.npz``."""
    world_dir = os.path.abspath(world_dir)
    with _LOCK:
        building = _BUILDING.setdefault(world_dir, threading.Lock())
    with building:
        key = fingerprint(world_dir)
        with _LOCK:
            held = _MEMORY.get(world_dir)
        if held and held[0] == key:
            return held[1]
        found = _load_cached(world_dir, key)
        if found is None:
            records, grids = build(world_dir, write_cache=write_cache)
            records["fingerprint"] = key
            found = (records, grids)
            if write_cache:
                try:
                    from .manifest import atomic_write_json
                    cache = os.path.join(world_dir, CACHE_DIR)
                    os.makedirs(cache, exist_ok=True)
                    atomic_write_json(os.path.join(cache, CACHE_FILE), records, compact=True)
                    with replacing(os.path.join(cache, GRID_FILE), ".npz") as temporary:
                        np.savez_compressed(temporary, fingerprint=np.array(key), **grids)
                except OSError:
                    pass
        with _LOCK:
            _MEMORY[world_dir] = (key, found)
            while len(_MEMORY) > 4:
                _MEMORY.pop(next(iter(_MEMORY)))
        return found


def cached_underworld(world_dir: str) -> Optional[Dict[str, Any]]:
    """The records if already measured, else None (for callers that must
    stay instant)."""
    world_dir = os.path.abspath(world_dir)
    key = fingerprint(world_dir)
    with _LOCK:
        held = _MEMORY.get(world_dir)
    if held and held[0] == key:
        return held[1][0]
    found = _load_cached(world_dir, key)
    return found[0] if found else None


def named_places(records: Mapping[str, Any]) -> Iterable[Dict[str, Any]]:
    """Every named cavern, sea, river and portal, each with its ``group``.

    An author's named tunnel joins them; rule-made tunnels carry no names,
    so a world without edits yields exactly the places it always did.
    """
    for group in ("caverns", "seas", "rivers", "portals", "tunnels"):
        for row in records.get(group) or []:
            if group == "tunnels" and row.get("source") != "author":
                continue
            if row.get("name"):
                yield {**row, "group": group}


def find(records: Mapping[str, Any], fid: str) -> Optional[Dict[str, Any]]:
    for row in named_places(records):
        if row["id"] == fid:
            return row
    return None


# ---------------------------------------------------------------------------
# Travel
# ---------------------------------------------------------------------------

#: The going on each kind of passage, as a multiple of the underworld pace:
#: a hall is easier than a tunnel, a raft over a sunless sea easier still,
#: and wading an underground river harder.
PASSAGE_GOING = {PASSAGE_TUNNEL: 1.0, PASSAGE_CAVERN: 0.85, PASSAGE_SEA: 0.7,
                 PASSAGE_RIVER: 1.35, PASSAGE_PORTAL: 1.0}
#: How far a party walks on the surface to reach a portal, at most.
PORTAL_REACH_KM = 900.0


def travel_surface(world_dir: str, shape: Tuple[int, int]) -> Dict[str, np.ndarray]:
    """Where a party can go under the world and its going, on the world's
    own grid: ``passable``, ``cost`` (heat and dead air slow it), ``portal``
    (the cells a party goes down or comes up at), ``biome`` and ``heat``."""
    _records, grids = world_underworld(world_dir)
    passage = _spread_to(grids["passage"], shape)
    biome = _spread_to(grids["biome"], shape)
    heat = _spread_to(grids["heat"], shape)
    cost = np.ones(shape, dtype=float)
    for code, going in PASSAGE_GOING.items():
        cost[passage == code] = going
    cost += 0.35 * (heat == 1) + 0.8 * (heat >= 2)
    cost += 0.4 * (biome == BIOME_VALUES["dead_zone"])
    return {"passable": passage > 0, "cost": cost, "portal": passage == PASSAGE_PORTAL,
            "passage": passage, "biome": biome, "heat": heat}


def _spread_to(grid: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    rows, cols = shape
    if grid.shape == (rows, cols):
        return grid
    return np.repeat(np.repeat(grid, max(1, rows // grid.shape[0]), axis=0),
                     max(1, cols // grid.shape[1]), axis=1)[:rows, :cols]


def journey_reading(world_dir: str, path: Sequence[Tuple[int, int]], shape: Tuple[int, int],
                    weights: np.ndarray) -> Dict[str, Any]:
    """What an underworld journey passes through: the named caverns, seas
    and portals on its way, its biomes by share, and its hazards."""
    records, _grids = world_underworld(world_dir)
    surface = travel_surface(world_dir, shape)
    rows, cols = shape
    factor_r = rows // records["shape"][0]
    factor_c = cols // records["shape"][1]
    on_path = {(int(r) // factor_r, int(c) // factor_c) for r, c in path}
    passed = []
    for group in ("portals", "caverns", "seas"):
        for row in records.get(group) or []:
            if (row["row"], row["col"]) in on_path and row.get("name"):
                passed.append({"id": row["id"], "name": row["name"], "kind": row["kind"],
                               "kind_label": KIND_LABELS.get(row["kind"], row["kind"])})
    total = float(weights.sum()) or 1.0
    biome = np.array([int(surface["biome"][cell]) for cell in path])
    heat = np.array([int(surface["heat"][cell]) for cell in path])
    shares = {}
    for value, key, label, _colour, _note in BIOMES:
        share = float(np.dot(biome == value, weights)) / total
        if share >= 0.02:
            shares[key] = {"label": label, "share": round(share, 3)}
    hazards = [{"label": "lightless passages", "share": 1.0}]
    hot = float(np.dot(heat > 0, weights)) / total
    if hot >= 0.02:
        hazards.append({"label": "geothermal heat", "share": round(hot, 3)})
    dead = shares.get("dead_zone", {}).get("share", 0.0)
    if dead >= 0.02:
        hazards.append({"label": "dead air", "share": dead})
    wet = float(np.dot([surface["passage"][cell] == PASSAGE_RIVER for cell in path], weights)) / total
    if wet >= 0.02:
        hazards.append({"label": "underground rivers to wade", "share": round(wet, 3)})
    return {"passes": passed, "biomes": shares, "hazards": hazards}
