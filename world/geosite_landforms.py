"""Landforms read from the saved rock, water, climate and ice.

The older geosite families find what the plates, the karst and the sea made.
These rules find the rest of the ground a map-maker names: the tower karst of
a hot, wet limestone upland and the blue holes drowned on its banks; the
tepuis, inselbergs, mesas, badlands and canyons of old and dry plateaus; the
salt flats on desert basin floors; the sea stacks, sea arches and tombolos of
coasts the waves attack or build; the ice age's moraines, drumlins, eskers and
cirques; and the crater lakes, maars and mud volcanoes beside the volcanoes.

Each is an interpretation of fields the build saved, never a simulation of
the process, and each kind is ranked, spaced and capped so a world names a
handful, as Earth's atlases do:

=============  ============================================================
kind           read from (Earth examples)
=============  ============================================================
karst_towers   carbonate rock (``lithology_id``) with relief, in hot, very
               wet ground (Guilin, Ha Long's hinterland, Mulu)
blue_hole      shallow warm sea within two cells of carbonate ground or a
               reef bank (the Great Blue Hole, Dean's Blue Hole)
tepui          the edge-bounded top of an ancient-shield block standing
               500 m above its foot, in the wet tropics (Roraima, Auyán)
inselberg      the highest cell of an old crystalline plain it rises
               150-900 m above, in savanna or desert (Uluru, Sugarloaf)
mesa_country   layered sedimentary rock on a dry plateau, cut by rivers
               (the Colorado Plateau, Monument Valley)
badlands       soft mudstone or shale under a semi-arid sky, with some
               slope for the rain to work (the Dakota Badlands, Bardenas)
canyon         a river reach sunk 600 m or more below the ground two cells
               round it, on a plateau rather than a mountain belt
salt_flat      each saved salt pan (a dry endorheic floor), largest first
               (Uyuni, Bonneville, the Chott el Djerid)
sea_stacks     cliffed shore beside the deepest platform the waves cut
               (``coastal_wear_m``; the Twelve Apostles, Old Man of Hoy)
natural_arch   the same attack on a cape of limestone, chalk or sandstone
               (Durdle Door, Étretat)
tombolo        a small island one or two cells off a large landmass, over
               shallow water on a coast the drift builds (Chesil, Monte
               Argentario, St Michael's Mount)
moraine        thick till at the ice age's outer margin, next to ground the
               ice never reached (``glacial_deposition_m``; Long Island)
drumlins       till under strong, fast ice on flat lowland (Clew Bay)
esker          fast ice on thin till over crystalline rock (the Fennoscandian
               and Canadian shields)
cirque         a steep peak the ice age's mountain glaciers wore deeply
               (``glacial_erosion_m``)
crater_lake    a caldera, or a quiet stratovolcano that collapsed, in a
               climate that fills it (Crater Lake, Toba)
maar           beside a cinder or fissure field over shallow ground
               water (the Eifel, the Auvergne)
mud_volcano    buried hydrocarbons in sediment squeezed by a subduction or
               collision front (Azerbaijan, Makran, Trinidad)
=============  ============================================================

Cenotes (split from the sinkhole fields) are karst: world/geosite_caves.py.
Ice-carved land is a family of its own (``glacial``); the ice the rules read
is the build's ice-age reconstruction (``glacial_intensity``, its till and its
ice flux), not today's ice, which covers the ground those landforms would be.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from world.geosite_candidates import _pick, _record, _unitv
from world.geosite_ground import (
    _Ground,
    _component_cells,
    _components,
    _dilate,
    _rng,
    _window_max,
    _window_mean,
    _window_min,
    smoothstep,
)


#: The most of each kind a world names.
LIMITS = {"karst_towers": 4, "blue_hole": 4, "tepui": 6, "inselberg": 8, "mesa_country": 6,
          "badlands": 6, "canyon": 6, "salt_flat": 8, "sea_stacks": 6, "natural_arch": 5,
          "tombolo": 6, "moraine": 8, "drumlins": 6, "esker": 6, "cirque": 6,
          "crater_lake": 6, "maar": 6, "mud_volcano": 6}
#: The least distance between two sites of one kind (km).
SPACING_KM = {"karst_towers": 500.0, "blue_hole": 450.0, "tepui": 350.0, "inselberg": 450.0,
              "mesa_country": 700.0, "badlands": 600.0, "canyon": 500.0, "sea_stacks": 400.0,
              "natural_arch": 400.0, "tombolo": 300.0, "moraine": 500.0, "drumlins": 600.0,
              "esker": 600.0, "cirque": 300.0, "maar": 300.0, "mud_volcano": 350.0}


# ---------------------------------------------------------------------------
# Rock
# ---------------------------------------------------------------------------

#: The named rocks (world/lithology.py) each rule reads.
CARBONATE_ROCKS = ("limestone", "reef_limestone", "dolostone", "chalk", "marble")
LAYERED_ROCKS = ("sandstone", "siltstone", "mudstone", "shale", "claystone", "conglomerate",
                 "limestone", "dolostone", "chert")
SOFT_ROCKS = ("mudstone", "shale", "claystone", "siltstone")
ARCH_ROCKS = ("limestone", "reef_limestone", "dolostone", "chalk", "sandstone")
CRYSTALLINE_ROCKS = ("granite", "gneiss", "diorite", "quartzite")


def _rock(g: _Ground, names: Sequence[str], *provinces: str) -> np.ndarray:
    """Land of the named rocks where the world saved them, else of the
    parent-material ``provinces`` (world/surface.py) they come from."""
    if "lithology_id" in g.has:
        from .lithology import INDEX
        return g.land & np.isin(g.lithology, [INDEX[name] for name in names])
    none = np.zeros(g.shape, dtype=bool)
    out = none.copy()
    for key in provinces:
        out |= g.rock.get(key, none)
    return out


def _relief(g: _Ground, radius: int = 1) -> np.ndarray:
    ground = np.where(g.land, g.elevation, 0.0)
    return np.maximum(_window_max(ground, radius) - _window_min(ground, radius), 0.0)


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def _clear(g: _Ground, taken: Sequence[np.ndarray]) -> np.ndarray:
    """Cells no site stands on yet: two symbols never share a cell."""
    ok = np.ones(g.shape, dtype=bool)
    if not len(taken):
        return ok
    held = np.asarray(taken, dtype=float).reshape(-1, 3)
    lat = np.degrees(np.arcsin(np.clip(held[:, 2], -1.0, 1.0)))
    lon = np.degrees(np.arctan2(held[:, 1], held[:, 0]))
    rows = np.clip(((90.0 - lat) / 180.0 * g.rows).astype(int), 0, g.rows - 1)
    cols = (((lon + 180.0) / 360.0 * g.cols).astype(int)) % g.cols
    ok[rows, cols] = False
    return ok


def _choose(g: _Ground, kind: str, score: np.ndarray, eligible: np.ndarray, count: int,
            seed: int, taken: List[np.ndarray]) -> List[tuple]:
    """The best cells of one kind, spaced and clear of earlier sites; each
    chosen cell is taken for the kinds after it."""
    count = min(int(count), LIMITS[kind])
    picks = _pick(g, score, eligible & _clear(g, taken), count, SPACING_KM.get(kind, 300.0),
                  _rng(seed, "landform", kind))
    taken.extend(_unitv(*g.latlon(r, c)) for r, c, _ in picks)
    return picks


def _count(g: _Ground, mask: np.ndarray, per_km2: float) -> int:
    """How many sites a stretch of ground earns: one at the least, more with
    the square root of its area (``per_km2`` for each), so a world with ten
    times the ground has more of them, not ten times as many."""
    area = float(g.area[mask].sum())
    if area <= 0.0:
        return 0
    return max(1, int(round(math.sqrt(area / per_km2))))


def _extent(g: _Ground, mask: np.ndarray, r: int, c: int) -> int:
    """km2 of ``mask`` within three cells of a site: how much of its ground
    the map holds there."""
    rows = slice(max(r - 3, 0), r + 4)
    cols = [(c + dc) % g.cols for dc in range(-3, 4)]
    return int(round(float((g.area[rows][:, cols] * mask[rows][:, cols]).sum()), -2))


# ---------------------------------------------------------------------------
# Karst towers and blue holes
# ---------------------------------------------------------------------------

def karst_landforms(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Tower karst (cave family) from the karst view's own tower potential."""
    from .geosite_caves import karst_fields
    tower = karst_fields({}, ground=g)["tower_potential"].astype(float)
    eligible = g.ground & (tower >= 0.3)
    out = []
    for r, c, s in _choose(g, "karst_towers", tower, eligible, _count(g, eligible, 40000.0),
                           seed, taken):
        out.append(_record(g, "karst_towers", r, c, setting="karst", potential=round(s, 2),
                           relief_m=int(round(float(_relief(g)[r, c]))),
                           extent_km2=_extent(g, eligible, r, c),
                           reason="Limestone uplands in hot, very wet ground: rain dissolved all "
                                  "but steep towers"))
    return out


def blue_holes(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Drowned sinkholes on shallow, warm carbonate banks (coast family)."""
    carbonate = _rock(g, CARBONATE_ROCKS, "carbonate_platform") | g.rock.get(
        "carbonate_platform", np.zeros(g.shape, bool))
    bank = (g.reef_kind == 3) | (g.cay_density > 0.0)
    near = _dilate(carbonate | bank, 2)
    shallow = g.sea & (g.elevation <= -3.0) & (g.elevation >= -150.0)
    warm = smoothstep(18.0, 25.0, g.temp)
    score = warm * smoothstep(150.0, 15.0, -g.elevation) * (0.6 + 0.4 * bank)
    eligible = shallow & near & (g.temp >= 20.0) & (g.ice < 0.1)
    out = []
    for r, c, s in _choose(g, "blue_hole", score, eligible, _count(g, eligible, 60000.0),
                           seed, taken):
        bank = int(round(-float(g.elevation[r, c])))
        out.append(_record(g, "blue_hole", r, c, reason=(
            f"A bank of limestone under {bank:,} m of warm water: a sinkhole the sea drowned "
            "when it rose after the ice age")))
    return out


# ---------------------------------------------------------------------------
# Tepuis, inselbergs, mesas, badlands, canyons and salt flats
# ---------------------------------------------------------------------------

def dryland_landforms(g: _Ground, seed: int, taken: List[np.ndarray],
                      river_cells: Optional[Mapping[int, str]] = None) -> List[Dict[str, Any]]:
    """Table mountains, rock domes, mesas, badlands, canyons and salt flats
    (landmark family), in that order."""
    out: List[Dict[str, Any]] = []
    z = g.elevation
    ground = np.where(g.land, z, 0.0)
    low2 = _window_min(ground, 2)
    high1 = _window_max(ground, 1)
    relief1 = _relief(g, 1)
    none = np.zeros(g.shape, dtype=bool)
    shield = g.rock.get("ancient_shield", none)
    tropics = np.abs(g.lat) <= 25.0
    quiet = g.ground & (g.ice < 0.2) & (g.permafrost < 0.5)
    # Walls and plains are measured against land: a coast's drop to the sea
    # is not a tepui's cliff, nor the sea an inselberg's plain.
    inland = ~_dilate(g.sea, 3)

    # Tepuis: the flat top of an old shield block with sheer walls, standing
    # above the wet tropical forest round it.
    drop = z - low2
    table = (z >= high1 - 150.0) & (z >= 900.0) & (z <= 3200.0)
    tepui = quiet & inland & shield & table & (drop >= 500.0) & tropics & (g.precip >= 1500.0) \
        & (g.d_arc > 400.0)
    score = drop * smoothstep(1500.0, 3000.0, g.precip)
    for r, c, _ in _choose(g, "tepui", score, tepui, _count(g, tepui, 15000.0), seed, taken):
        out.append(_record(g, "tepui", r, c, relief_m=int(round(float(drop[r, c]))),
                           reason=(f"A block of ancient shield rock standing {int(drop[r, c]):,} m "
                                   "above the wet tropical lowland round it")))

    # Inselbergs: the lone high point of an old crystalline plain.
    base = _window_min(ground, 3)
    rise = z - base
    plain = (_window_mean(ground, 3) - base) < 0.55 * np.maximum(rise, 1.0)
    crystalline = _rock(g, CRYSTALLINE_ROCKS, "ancient_shield", "continental") \
        & (shield | g.rock.get("continental", none))
    dry = (g.precip >= 150.0) & (g.precip <= 1300.0) & (g.temp >= 14.0)
    insel = quiet & inland & crystalline & g.peak2 & (rise >= 120.0) & (rise <= 900.0) & plain & dry \
        & (base < 1500.0) & ~g.river & (g.d_arc > 300.0)
    for r, c, _ in _choose(g, "inselberg", rise, insel, _count(g, insel, 20000.0), seed, taken):
        out.append(_record(g, "inselberg", r, c, relief_m=int(round(float(rise[r, c]))),
                           reason=(f"Crystalline rock rising {int(rise[r, c]):,} m alone from a flat, "
                                   "old plain under a dry sky")))

    # Mesa country: layered rock on a dry plateau, cut into tables by rivers.
    layered = _rock(g, LAYERED_ROCKS, "sedimentary_basin", "carbonate_platform")
    arid = g.aridity < 0.5
    cut = _dilate(g.river, 2)
    mesa = quiet & layered & arid & (z >= 500.0) & (z <= 2800.0) & (relief1 >= 150.0) \
        & (relief1 <= 1200.0) & cut & ~g.salt_pan
    score = relief1 * (1.0 - np.clip(g.aridity, 0.0, 1.0))
    for r, c, _ in _choose(g, "mesa_country", score, mesa, _count(g, mesa, 150000.0), seed, taken):
        out.append(_record(g, "mesa_country", r, c, relief_m=int(round(float(relief1[r, c]))),
                           extent_km2=_extent(g, mesa, r, c),
                           reason="Flat-lying sedimentary rock on a dry plateau, the rivers cutting it "
                                  "into tables and buttes"))

    # Badlands: soft rock, little rain, and slope for what rain falls to work.
    soft = _rock(g, SOFT_ROCKS, "sedimentary_basin")
    bad = quiet & soft & (g.precip >= 120.0) & (g.precip <= 700.0) & (g.aridity < 0.8) \
        & (z >= 150.0) & (z <= 2200.0) & (relief1 >= 80.0) & (relief1 <= 900.0) & ~g.salt_pan
    score = relief1 * smoothstep(800.0, 250.0, g.precip)
    for r, c, _ in _choose(g, "badlands", score, bad, _count(g, bad, 120000.0), seed, taken):
        out.append(_record(g, "badlands", r, c, extent_km2=_extent(g, bad, r, c),
                           reason="Soft mudstone and shale with sparse cover, gullied by rare, "
                                  "violent rain"))

    out.extend(canyons(g, seed, taken, river_cells or {}))
    out.extend(salt_flats(g, seed, taken))
    return out


def canyons(g: _Ground, seed: int, taken: List[np.ndarray],
            river_cells: Mapping[int, str]) -> List[Dict[str, Any]]:
    """River reaches sunk deep below a plateau: one canyon per connected
    stretch, at its deepest cell, named for its river where it has one."""
    if not g.river.any():
        return []
    ground = np.where(g.land, g.elevation, 0.0)
    wall = _window_max(ground, 2) - g.elevation
    none = np.zeros(g.shape, dtype=bool)
    # A plateau's rivers, not a mountain belt's valleys: the young orogens
    # and arcs keep their gorges as valleys between peaks.
    belt = g.rock.get("young_orogen", none) | g.rock.get("volcanic_arc", none)
    sunk = g.river & (g.discharge >= 10.0) & (g.elevation >= 250.0) & (wall >= 600.0) \
        & (g.ice < 0.2) & ~belt
    labels, n = _components(sunk)
    found = []
    for cells in _component_cells(labels, n):
        depth = wall[cells[:, 0], cells[:, 1]]
        k = int(np.argmax(depth))
        r, c = int(cells[k, 0]), int(cells[k, 1])
        found.append((float(depth[k]) * math.sqrt(cells.shape[0]), r, c,
                      float(depth[k]), cells.shape[0]))
    found.sort(key=lambda t: (-t[0], t[1], t[2]))
    spacing = math.cos(SPACING_KM["canyon"] / g.radius_km)
    clear = _clear(g, taken)
    held: List[np.ndarray] = []
    out = []
    for _score, r, c, depth, cells in found:
        if len(out) >= LIMITS["canyon"] or not clear[r, c]:
            continue
        v = _unitv(*g.latlon(r, c))
        if held and float(np.max(np.asarray(held) @ v)) > spacing:
            continue
        held.append(v)
        extra = {}
        river = river_cells.get(r * g.cols + c)
        if river:
            extra["river_id"] = river
        length = int(round(cells * g.cell_km))
        out.append(_record(g, "canyon", r, c, depth_m=int(round(depth)), length_km=length,
                           reason=(f"A river sunk {int(depth):,} m below the plateau it cut through, "
                                   f"for about {length:,} km"), **extra))
    taken.extend(held)
    return out


def salt_flats(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Each saved salt pan (a dry basin floor with no outlet), largest first."""
    # A desert's pans: the cold deserts' frozen ones are not salt flats.
    pan = g.salt_pan & (g.ice < 0.2) & (g.temp >= 0.0) & (g.aridity < 1.0)
    if not pan.any():
        return []
    del seed
    labels, n = _components(pan)
    clear = _clear(g, taken)
    found = []
    for cells in _component_cells(labels, n):
        area = float(g.area[cells[:, 0], cells[:, 1]].sum())
        floor = g.elevation[cells[:, 0], cells[:, 1]]
        r, c = cells[int(np.argmin(floor))]
        found.append((area, int(r), int(c)))
    found.sort(key=lambda t: (-t[0], t[1], t[2]))
    out = []
    for area, r, c in found:
        if len(out) >= LIMITS["salt_flat"]:
            break
        if not clear[r, c]:
            continue
        taken.append(_unitv(*g.latlon(r, c)))
        out.append(_record(g, "salt_flat", r, c, extent_km2=int(round(area, -2)),
                           reason="The dry floor of a basin with no outlet, where water that "
                                  "comes in leaves only its salt"))
    return out


# ---------------------------------------------------------------------------
# Sea stacks, sea arches and tombolos
# ---------------------------------------------------------------------------

def coast_landforms(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Sea stacks and arches on the coasts the waves cut back, tombolos on
    those the drift builds (coast family)."""
    out: List[Dict[str, Any]] = []
    if (g.wear != 0.0).any():
        from .coast_metrics import CAPE_SHARE, shore_cells
        from .coastal_erosion import HEADLAND_KM
        from .geosite_shaped import CLIFF_RAISE_M, _stacks
        shore = shore_cells(g.land)
        platform = (g.wear < 0.0) & g.sea
        cut = _window_max(np.where(platform, -g.wear, 0.0), 1)
        cliff = shore & (g.wear > CLIFF_RAISE_M) & (cut >= 60.0) & (g.ice < 0.3)
        islets = _stacks(g, platform)
        count = _window_max(islets.astype(float), 2) > 0
        score = cut * (1.0 + 0.5 * count)
        for r, c, _ in _choose(g, "sea_stacks", score, cliff, _count(g, cliff, 25000.0),
                               seed, taken):
            out.append(_record(g, "sea_stacks", r, c, cut_m=int(round(float(cut[r, c]))),
                               reason=(f"Cliffs over a platform the swell cut {int(cut[r, c]):,} m "
                                       "back, leaving pillars of rock standing off them")))
        share = g.grid.smooth_km(g.land.astype(np.float64), HEADLAND_KM)
        cape = shore & (share <= CAPE_SHARE + 0.1)
        soluble = _rock(g, ARCH_ROCKS, "carbonate_platform", "sedimentary_basin")
        arch = cape & soluble & (g.wear > 0.0) & (cut >= 40.0) & (g.ice < 0.3)
        for r, c, _ in _choose(g, "natural_arch", cut, arch, _count(g, arch, 15000.0),
                               seed, taken):
            out.append(_record(g, "natural_arch", r, c, cut_m=int(round(float(cut[r, c]))),
                               reason="A cape of bedded limestone or sandstone the swell attacks "
                                      "from both sides, boring it through"))
    out.extend(tombolos(g, seed, taken))
    return out


def tombolos(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Small islands a cell or two off a large landmass over shallow water,
    on a coast the drift builds: the bar the drift lays between them."""
    labels, n = _components(g.land)
    if n < 2:
        return []
    sizes = np.bincount(labels[labels >= 0], minlength=n)
    size = np.where(labels >= 0, sizes[np.maximum(labels, 0)], 0)
    small = g.land & (size >= 1) & (size <= 4)
    mainland = _dilate(g.land & (size >= 60), 2)
    sea_floor = _window_min(np.where(g.sea, g.elevation, 0.0), 1)
    shallow = sea_floor >= -60.0
    if "spit_density" in g.has or "barrier_density" in g.has:
        built = _window_max(np.maximum(g.spit_density, g.barrier_density), 2) > 0.0
    else:
        built = (g.tide < 4.0) & (g.temp > 0.0)
    eligible = small & mainland & shallow & built & (g.ice < 0.3)
    score = (1.0 + _window_max(np.maximum(g.spit_density, g.barrier_density), 2)) \
        * smoothstep(-60.0, -5.0, sea_floor)
    out = []
    for r, c, _ in _choose(g, "tombolo", score, eligible, _count(g, eligible, 4000.0),
                           seed, taken):
        out.append(_record(g, "tombolo", r, c, reason=(
            "A small island over shallow water just off the coast, the drift laying a bar of "
            "sand between them")))
    return out


# ---------------------------------------------------------------------------
# Moraines, drumlins, eskers and cirques
# ---------------------------------------------------------------------------

def glacial_landforms(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """The ice age's landforms on ground its ice has since left, read from
    the build's reconstruction of that ice (world/glaciation.py)."""
    if "glacial_intensity" not in g.has or not (g.glacial > 0.05).any():
        return []
    out: List[Dict[str, Any]] = []
    gone = g.ground & (g.ice < 0.2)
    relief1 = _relief(g, 1)
    beyond = _dilate(g.land & (g.glacial < 0.03), 2)

    # Moraines: the thickest till at the ice's outer margin.
    margin = gone & (g.glacial >= 0.05) & (g.glacial <= 0.45) & (g.till >= 4.0) & beyond
    # The great sheets' lowland moraines over the mountain glaciers' ones,
    # which pile thicker but run shorter.
    score = g.till * (0.5 + smoothstep(2000.0, 300.0, g.elevation))
    for r, c, _ in _choose(g, "moraine", score, margin, _count(g, margin, 30000.0), seed, taken):
        out.append(_record(g, "moraine", r, c, till_m=int(round(float(g.till[r, c]))),
                           reason=(f"About {int(round(float(g.till[r, c]))):,} m of rubble the ice "
                                   "age's glaciers dropped at their farthest reach")))

    # Drumlins: till moulded under strong, fast ice on flat lowland.
    sheet = gone & (g.glacial >= 0.45) & (relief1 < 250.0) & (g.elevation < 800.0)
    drum = sheet & (g.till >= 1.5) & (g.ice_flux >= 0.25)
    score = g.ice_flux * np.sqrt(np.maximum(g.till, 0.0))
    for r, c, _ in _choose(g, "drumlins", score, drum, _count(g, drum, 60000.0), seed, taken):
        out.append(_record(g, "drumlins", r, c, extent_km2=_extent(g, drum, r, c),
                           reason="Till moulded into streamlined hills under fast ice on flat lowland"))

    # Eskers: the beds of rivers that ran under the ice, on its shield.
    none = np.zeros(g.shape, dtype=bool)
    hard = g.rock.get("ancient_shield", none) | g.rock.get("continental", none)
    esk = sheet & hard & (g.glacial >= 0.5) & (g.ice_flux >= 0.35) & (g.till < 8.0)
    score = g.ice_flux * g.glacial
    for r, c, _ in _choose(g, "esker", score, esk, _count(g, esk, 80000.0), seed, taken):
        out.append(_record(g, "esker", r, c, reason=(
            "Fast ice over hard shield rock: its meltwater left gravel ridges along the "
            "tunnels it ran in")))

    # Cirques: the steep peaks the mountain glaciers wore hardest.
    alpine = g.ground & (g.elevation >= 1500.0) & (g.glacial >= 0.25) \
        & (g.glacial_erosion >= 20.0) & (relief1 >= 600.0) & _dilate(g.peak2, 1)
    score = g.glacial_erosion * relief1
    for r, c, _ in _choose(g, "cirque", score, alpine, _count(g, alpine, 8000.0), seed, taken):
        out.append(_record(g, "cirque", r, c,
                           eroded_m=int(round(float(g.glacial_erosion[r, c]))),
                           reason=("A peak the ice age's glaciers wore down "
                                   f"{int(round(float(g.glacial_erosion[r, c]))):,} m, carving "
                                   "hollows below its crest")))
    return out


# ---------------------------------------------------------------------------
# Crater lakes, maars and mud volcanoes
# ---------------------------------------------------------------------------

def volcanic_landforms(g: _Ground, seed: int, volcanoes: Sequence[Mapping[str, Any]],
                       taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Crater lakes in calderas, maars beside the small-vent fields and mud
    volcanoes on squeezed sediment (volcano family)."""
    rng = _rng(seed, "landform", "crater-lakes")
    out: List[Dict[str, Any]] = []
    wet = (g.precip >= 500.0) & (g.aridity >= 0.6) & (g.temp > -2.0) & (g.ice < 0.2)
    hosts = sorted((row for row in volcanoes if row["elevation_m"] > 0
                    and (row["kind"] == "caldera"
                         or (row["kind"] == "stratovolcano" and row.get("status") != "active"))),
                   key=lambda row: (row["kind"] != "caldera", row["row"], row["col"]))
    for row in hosts:
        r, c = int(row["row"]), int(row["col"])
        draw = rng.random()
        if len(out) >= LIMITS["crater_lake"] or not wet[r, c]:
            continue
        if row["kind"] == "stratovolcano" and draw > 0.12:
            continue
        out.append(_record(g, "crater_lake", r, c, host=row.get("id"), reason=(
            "Rain and snow filling the " + ("caldera" if row["kind"] == "caldera"
                                            else "crater of a collapsed cone")
            + " of a quiet volcano")))

    rng = _rng(seed, "landform", "maars")
    # The small-vent fields, not the great shields: a maar is one short
    # blast where a little magma meets water, and one field holds one here.
    fields = sorted((row for row in volcanoes if row["kind"] in ("cinder", "fissure")
                     and row["elevation_m"] > 0), key=lambda row: (row["kind"], row["row"], row["col"]))
    maars = 0
    spacing = math.cos(SPACING_KM["maar"] / g.radius_km)
    held: List[np.ndarray] = []
    for row in fields:
        r, c = int(row["row"]), int(row["col"])
        draw = rng.random(2)
        if maars >= LIMITS["maar"] or draw[0] > 0.6:
            continue
        # The lowest wet ground beside the field, where its magma meets water.
        best = None
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            rr, cc = r + dr, (c + dc) % g.cols
            if 0 <= rr < g.rows and g.ground[rr, cc] and g.water_depth[rr, cc] < 40.0 \
                    and g.precip[rr, cc] >= 400.0 and g.ice[rr, cc] < 0.2 \
                    and g.permafrost[rr, cc] < 0.5 and g.temp[rr, cc] > 0.0:
                key = (float(g.elevation[rr, cc]) + 50.0 * draw[1], rr, cc)
                best = key if best is None or key < best else best
        if best is None:
            continue
        v = _unitv(*g.latlon(best[1], best[2]))
        if held and float(np.max(np.asarray(held) @ v)) > spacing:
            continue
        held.append(v)
        out.append(_record(g, "maar", best[1], best[2], host=row.get("id"),
                           depth_to_water_m=round(float(g.water_depth[best[1], best[2]]), 1),
                           reason="Rising magma beside a field of small vents met shallow ground "
                                  "water and blew out a wide, low crater"))
        maars += 1
    taken.extend(_unitv(row["lat"], row["lon"]) for row in out)

    # Mud volcanoes: hydrocarbons in sediment squeezed by converging plates.
    from .tectonics import COLLIDE
    none = np.zeros(g.shape, dtype=bool)
    d_collide = g._distance(g.btype == COLLIDE)
    squeeze = np.maximum(smoothstep(450.0, 60.0, g.d_arc), smoothstep(300.0, 40.0, d_collide))
    sediment = g.rock.get("sedimentary_basin", none) | (g.sea & g.continental) \
        | _rock(g, LAYERED_ROCKS, "sedimentary_basin")
    gas = smoothstep(0.02, 0.2, g.hydrocarbons)
    score = gas * squeeze
    mud = sediment & (score > 0.15) & (g.elevation > -2500.0) & (g.elevation < 1500.0) \
        & (g.ice < 0.2) & ~g.lake
    for r, c, _ in _choose(g, "mud_volcano", score, mud, _count(g, mud, 30000.0), seed, taken):
        out.append(_record(g, "mud_volcano", r, c, reason=(
            "Gas-charged mud squeezed out of deep sediment by the plates converging nearby")))
    return out


# ---------------------------------------------------------------------------
# The author's own: Sculptor stamps
# ---------------------------------------------------------------------------

def stamped(g: _Ground, stamps: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """A site of each kind the author set down with the Sculptor's stamp
    (``stamp_shape`` a geosite kind), at the stamp's centre."""
    out = []
    for stamp in stamps:
        r, c = g.cell(float(stamp["lat"]), float(stamp["lon"]))
        extra = {"edit_id": str(stamp["edit_id"])} if stamp.get("edit_id") else {}
        if stamp.get("radius_km"):
            extra["radius_km"] = round(float(stamp["radius_km"]), 1)
        row = _record(g, stamp["kind"], r, c, authored=True,
                      reason="Set down here by the author with the Sculptor", **extra)
        row["lat"], row["lon"] = round(float(stamp["lat"]), 4), round(float(stamp["lon"]), 4)
        out.append(row)
    return out


#: Stamp shapes (world/sculpt_stamp.py SHAPES) named otherwise than the
#: geosite kind they make.
STAMP_KINDS = {"sinkhole_field": "sinkholes", "cinder_cone": "cinder", "mesa": "mesa_country",
               "butte": "mesa_country"}


def stamps_from_overrides(overrides: Any) -> List[Dict[str, Any]]:
    """The enabled Sculptor stamps in a world's saved edits whose shape is a
    geosite kind, in the order the author made them."""
    from .geosite_specs import KIND_IDS
    if not isinstance(overrides, Mapping):
        return []
    out = []
    for item in overrides.get("elevation_nudges") or []:
        if not isinstance(item, Mapping) or item.get("enabled") is False:
            continue
        shape = str(item.get("stamp_shape") or "")
        kind = STAMP_KINDS.get(shape, shape)
        if str(item.get("tool") or "") != "stamp" or kind not in KIND_IDS:
            continue
        path = item.get("path") or []
        first = path[0] if path and isinstance(path[0], Mapping) else item
        try:
            lat, lon = float(first.get("lat")), float(first.get("lon"))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lon) and -90.0 <= lat <= 90.0):
            continue
        lon = (lon + 180.0) % 360.0 - 180.0
        out.append({"kind": kind, "lat": lat, "lon": lon,
                    "edit_id": item.get("id"), "radius_km": item.get("radius_km")})
    return out
