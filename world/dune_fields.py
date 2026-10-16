"""Dune fields: where sand seas form, which dunes they carry, which way they run.

A desert is not all sand. Most of it is stone pavement, gravel plain, bare
rock and dry river beds; the sand seas (ergs) cover about a fifth of the
world's arid land, and they sit where three things meet: a supply of loose
sand, winds strong enough to move it, and ground open enough to keep it --
dry, bare and not too rough (Wilson 1973; Lancaster 1995, ch. 1).

This module derives them from the solved world, as a reading of the ground
it already has. Nothing upstream changes: the biomes, rain and rivers are
read, never edited.

**Wind energy and its direction.** Each season's wind is its solved mean
plus gusts and passing weather (``WIND_SPREAD_MS``), and the sand it can
move is Fryberger's drift potential, ``V^2 (V - Vt) t`` with V in knots, the
threshold Vt = 12 knots and t the share of the time (Fryberger & Dean 1979).
A season frozen or under snow moves none. Adding the seasons as vectors
gives the resultant drift potential (RDP) and its direction (RDD), the way
sand moves over the year, and the ratio RDP/DP says how much the seasons
agree: near 1 every season blows the same way, near 0 they cancel.

**Plants.** Lancaster's mobility index, the windy share of the time over
P/PET, says whether dunes are free, held at all but their crests (the
parabolic form), or fixed (Lancaster 1988).

**Sand supply.** Sand starts where loose sediment lies in dry country: dry
and seasonal river beds and rivers crossing the desert, playas and salt
pans, dry coasts, and soft sandstone and conglomerate bedrock. It is carried
downwind along the resultant drift over dry, open ground, weakening with
distance (an e-folding of ``TRANSPORT_KM``), and is stopped by water, wet or
wooded country and rough uplands. A sand sea is where enough of it arrives
on flat ground that the wind can work and the plants cannot hold.

**Dune type** follows the standard reading of wind regime against sand
supply (McKee 1979; Fryberger & Dean 1979; Wasson & Hyde 1983):

* barchans -- one wind, little sand (RDP/DP >= 0.8, low supply);
* transverse ridges -- one wind, plenty of sand (RDP/DP >= 0.8, high supply);
* linear (seif) dunes -- two winds at an angle (0.3 <= RDP/DP < 0.8), or
  winds from many quarters where sand is short;
* star dunes -- winds from many quarters on a deep sand sea (RDP/DP < 0.3);
* parabolic dunes -- sand on partly vegetated ground (steppe rainfall, or
  a mobility index under 100), where plants pin the arms and the nose runs on.

**Orientation.** The saved drift direction is the resultant drift (the
compass bearing the sand moves toward). Barchan, transverse and parabolic
crests stand across it; linear dunes run along it, the gross-bedform-normal
rule for bidirectional winds (Rubin & Hunter 1987) reducing to the resultant
when one wind dominates. Star dunes have no single trend.

Limits, said plainly: the climate solves four seasons, so wind variability
inside a season is not seen and RDP/DP is read high (the type mix leans to
crescentic dunes); sand is a supply index, not a sediment budget or a
thickness; dunes far smaller than a cell are summarised as the cell's
dominant pattern.

The evidence packet is docs/scientific-evidence/dune-fields-2026-10-15/.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

#: Saved with the fields; bump when the reading changes.
MODEL_VERSION = 1

#: (key, label, colour) by saved ``dune_type_id``; 0 is no dune field.
DUNE_TYPES: Tuple[Tuple[str, str, Tuple[int, int, int]], ...] = (
    ("none", "No dune field", (0, 0, 0)),
    ("barchan", "Barchan dunes", (231, 196, 118)),
    ("transverse", "Transverse dunes", (214, 160, 84)),
    ("linear", "Linear (seif) dunes", (196, 120, 72)),
    ("star", "Star dunes", (156, 84, 60)),
    ("parabolic", "Parabolic dunes", (176, 178, 104)),
)
DUNE_INDEX = {row[0]: index for index, row in enumerate(DUNE_TYPES)}
#: Saved where there is no dune field.
NO_DRIFT = -1.0

#: Fryberger's threshold wind for sand movement, knots at 10 m.
THRESHOLD_KNOTS = 12.0
MS_TO_KNOTS = 1.0 / 0.514444
#: Gusts and passing weather about a season's mean wind, m/s in each
#: component: day-to-day near-surface winds over open land vary by 2-4 m/s
#: about their monthly means. It is what lets a weak mean wind blow from
#: many quarters, and a strong one keep to its own.
WIND_SPREAD_MS = 3.0
#: Fryberger's directional variability classes (Fryberger & Dean 1979):
#: RDP/DP 0.8 and above is a narrow unimodal regime, under 0.3 complex.
UNIDIRECTIONAL = 0.8
MULTIDIRECTIONAL = 0.3
#: Sand supply (0..1) above which a field counts as well supplied: the sand
#: seas' interiors, as against their fringes and lone source plumes.
HIGH_SUPPLY = 0.6

#: Rain against the Köppen dry threshold (saved ``aridity``): under 0.5 is
#: desert, where dunes run free; 0.5 to 1 steppe, where plants hold them
#: into parabolic forms; at 1 and above the country is not dry.
DESERT_ARIDITY = 0.5
STEPPE_ARIDITY = 1.0
#: Plant cover that pins sand partly, and that stops dunes altogether.
VEGETATED_CANOPY = 0.3
#: Lancaster's dune mobility index M = W / (P/PET), W the percentage of the
#: time the wind is above the sand-moving threshold (Lancaster 1988): at 100
#: and above dunes are fully active, from 50 to 100 only their crests are
#: (plants hold the rest, the parabolic form), under 50 they are fixed.
ACTIVE_MOBILITY = 100.0
CREST_MOBILITY = 50.0
#: P/PET from the saved aridity (rain over the Köppen dry threshold): the
#: threshold is about 1.7 times a warm desert's potential evaporation, and
#: about 1.35 times a cool one's; 0.6 sits between.
PET_RATIO_PER_ARIDITY = 0.6

#: How far carried sand lasts (e-folding distance) and the farthest it is
#: followed. Sand seas lie hundreds of kilometres downwind of their sources
#: (the Saharan ergs, the Rub' al Khali, the Simpson).
TRANSPORT_KM = 450.0
REACH_KM = 1500.0
#: Most steps the carry takes, however fine the grid.
MAX_STEPS = 64
#: Sand supply needed for a sand sea.
ERG_SUPPLY = 0.4
#: Ground rougher than this over 120 km (physiography.local_relief) sheds
#: sand; rougher than the second stops carrying it at all.
ERG_RELIEF_M = 1000.0
PASSABLE_RELIEF_M = 2000.0
#: Seasons are counted as thawed from 0 at THAW_RAMP_C below freezing to
#: whole at THAW_RAMP_C above it (a season's mean straddles frosty nights).
THAW_RAMP_C = 2.0
#: A summer no warmer than this leaves snow and frozen ground on the sand
#: most of the year; polar and alpine dune patches are far below a cell.
SNOWBOUND_WARMEST_C = 5.0
#: Drift potential (vector units a year) under which sand barely moves.
MIN_DRIFT_VU = 5.0
#: Smaller dune patches than this are left as sand sheets.
MIN_FIELD_KM2 = 5000.0

#: Source strengths (0..1): how much loose sand each kind of ground offers.
SOURCES = {
    "dry_river": 1.0,       # seasonal and ephemeral channels in dry country
    "river": 0.7,           # a perennial river crossing the desert
    "wadi": 0.8,            # a large dry valley floor (WADI_DRAINAGE_KM2)
    "playa": 1.0,           # salt pans, closed saline and seasonal lakes
    "coast": 0.7,           # a dry coast's beaches
    "sandstone": 0.6,       # soft clastic bedrock weathering to sand
    "alluvium": 0.45,       # alluvial plains in dry country
    "described": 1.0,       # a sand sea an author wrote into a region
}

#: Upstream area that makes a desert valley floor a sediment source.
WADI_DRAINAGE_KM2 = 50000.0

COMPASS16 = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
             "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
COMPASS_WORDS = {"N": "north", "NNE": "north-north-east", "NE": "north-east",
                 "ENE": "east-north-east", "E": "east", "ESE": "east-south-east",
                 "SE": "south-east", "SSE": "south-south-east", "S": "south",
                 "SSW": "south-south-west", "SW": "south-west",
                 "WSW": "west-south-west", "W": "west", "WNW": "west-north-west",
                 "NW": "north-west", "NNW": "north-north-west"}


# ---------------------------------------------------------------------------
# Wind energy
# ---------------------------------------------------------------------------

_TABLE: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = None


def _drift_table() -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Drift potential and resultant drift (VU a year) by seasonal mean wind.

    The wind through a season is its solved mean plus gusts and weather,
    taken as a circular Gaussian of ``WIND_SPREAD_MS`` in each component, so
    speeds follow a Rice distribution (Rayleigh, the Weibull shape 2 of open
    country winds, when the mean is calm) and directions wander most where
    the mean wind is weak. By symmetry the resultant lies along the mean.
    """
    global _TABLE
    if _TABLE is None:
        means = np.linspace(0.0, 60.0, 1201)
        radii = np.linspace(0.0, 8.0 * WIND_SPREAD_MS, 401)[1:] - 4.0 * WIND_SPREAD_MS / 400.0
        density = radii / WIND_SPREAD_MS ** 2 * np.exp(-radii ** 2 / (2.0 * WIND_SPREAD_MS ** 2))
        density /= density.sum()
        angles = (np.arange(72) + 0.5) * (2.0 * math.pi / 72)
        gust_e = (radii[:, None] * np.cos(angles)[None, :]).ravel()
        gust_n = (radii[:, None] * np.sin(angles)[None, :]).ravel()
        weight = np.repeat(density / 72.0, 72)
        dp = np.empty(means.size)
        rdp = np.empty(means.size)
        above = np.empty(means.size)
        for index, mean in enumerate(means):
            east = mean + gust_e
            speed = np.hypot(east, gust_n)
            knots = speed * MS_TO_KNOTS
            # Fryberger's weighting V^2 (V - Vt) times the share of the time
            # (his t in percent over 100).
            q = weight * knots ** 2 * np.maximum(knots - THRESHOLD_KNOTS, 0.0)
            dp[index] = q.sum()
            rdp[index] = (q * east / np.maximum(speed, 1e-9)).sum()
            above[index] = weight[knots > THRESHOLD_KNOTS].sum()
        _TABLE = (means, dp, rdp, above)
    return _TABLE


def drift_potential(mean_speed_ms: Any) -> np.ndarray:
    """Fryberger drift potential, VU per year, of a season-long mean wind.

    Units are Fryberger's vector units (knots cubed times the share of the
    time); see `_drift_table` for the spread of speeds about the mean.
    """
    means, values, _, _ = _drift_table()
    return np.interp(np.asarray(mean_speed_ms, dtype=float), means, values)


def resultant_potential(mean_speed_ms: Any) -> np.ndarray:
    """The part of `drift_potential` that moves sand along the mean wind."""
    means, _, values, _ = _drift_table()
    return np.interp(np.asarray(mean_speed_ms, dtype=float), means, values)


def windy_share(mean_speed_ms: Any) -> np.ndarray:
    """Share of the time (0..1) the wind is above the sand-moving threshold."""
    means, _, _, values = _drift_table()
    return np.interp(np.asarray(mean_speed_ms, dtype=float), means, values)


def thawed(temperature_c: Any) -> np.ndarray:
    """How much of a season the sand is free to move (0..1): snow and frozen
    ground hold it, so a season averaging below freezing moves none."""
    return np.clip((np.asarray(temperature_c, dtype=float) + THAW_RAMP_C)
                   / (2.0 * THAW_RAMP_C), 0.0, 1.0)


def drift_regime(season_winds: Sequence[Tuple[np.ndarray, np.ndarray]],
                 weights: Optional[Sequence[float]] = None,
                 season_temperatures: Optional[Sequence[np.ndarray]] = None) -> Dict[str, np.ndarray]:
    """Drift potential, resultant drift and its direction from seasonal winds.

    ``season_winds`` is one (eastward, northward) pair of arrays per season,
    in m/s; ``weights`` each season's share of the year (equal if omitted);
    ``season_temperatures`` (°C) take out the time the sand lies frozen or
    under snow. Directions are bearings clockwise from north that the sand
    moves toward.
    """
    count = len(season_winds)
    if count == 0:
        raise ValueError("Dune fields need at least one season of winds")
    shares = (np.full(count, 1.0 / count) if weights is None
              else np.asarray(weights, dtype=float) / max(float(np.sum(weights)), 1e-12))
    total = east = north = None
    windy = 0.0
    temperatures = (list(season_temperatures) if season_temperatures is not None
                    else [None] * count)
    for share, (u, v), temperature in zip(shares, season_winds, temperatures):
        u = np.asarray(u, dtype=float)
        v = np.asarray(v, dtype=float)
        speed = np.hypot(u, v)
        if temperature is not None:
            share = share * thawed(temperature)
        dp = share * drift_potential(speed)
        along = share * resultant_potential(speed)
        windy = windy + share * windy_share(speed)
        unit = np.where(speed > 1e-9, 1.0 / np.maximum(speed, 1e-9), 0.0)
        if total is None:
            total, east, north = dp, along * u * unit, along * v * unit
        else:
            total = total + dp
            east = east + along * u * unit
            north = north + along * v * unit
    resultant = np.hypot(east, north)
    ratio = np.where(total > 1e-9, resultant / np.maximum(total, 1e-9), 0.0)
    bearing = np.degrees(np.arctan2(east, north)) % 360.0
    return {"dp": total, "rdp": resultant, "ratio": np.clip(ratio, 0.0, 1.0),
            "windy_percent": 100.0 * windy,
            "bearing_deg": bearing, "east": east, "north": north}


# ---------------------------------------------------------------------------
# Sand supply and its carry downwind
# ---------------------------------------------------------------------------

def _neighbour_any(mask: np.ndarray) -> np.ndarray:
    """Cells beside a true cell (8-neighbour; longitude wraps)."""
    padded = np.pad(mask, ((1, 1), (0, 0)), mode="constant")
    out = np.zeros_like(mask)
    for dr in (-1, 0, 1):
        rows = padded[1 + dr:1 + dr + mask.shape[0]]
        for dc in (-1, 0, 1):
            if dr or dc:
                out |= np.roll(rows, dc, axis=1)
    return out


def sand_sources(*, land, aridity, is_river=None, channel_regime=None,
                 salt_pan=None, lake=None, lake_regime=None,
                 lithology_id=None, surface_cover=None, biome_id=None,
                 drainage_km2=None) -> np.ndarray:
    """Loose sand on offer per cell, 0..1, in dry country only."""
    land = np.asarray(land, dtype=bool)
    shape = land.shape
    dry = land & (np.asarray(aridity, dtype=float) < STEPPE_ARIDITY)
    desert = land & (np.asarray(aridity, dtype=float) < DESERT_ARIDITY)
    source = np.zeros(shape, dtype=float)

    def offer(mask, strength):
        np.maximum(source, np.where(mask, strength, 0.0), out=source)

    if is_river is not None:
        river = np.asarray(is_river, dtype=bool)
        regime = (np.asarray(channel_regime) if channel_regime is not None
                  else np.zeros(shape, dtype=np.int8))
        offer(dry & river & np.isin(regime, (2, 3)), SOURCES["dry_river"])
        offer(desert & river, SOURCES["river"])
    if drainage_km2 is not None:
        # Wadi floors: the valleys a desert's rare floods run down, where
        # the sediment they bring from the uplands is left to the wind.
        offer(desert & (np.asarray(drainage_km2, dtype=float) >= WADI_DRAINAGE_KM2),
              SOURCES["wadi"])
    playa = np.zeros(shape, dtype=bool)
    if salt_pan is not None:
        playa |= np.asarray(salt_pan, dtype=bool)
    if lake is not None and lake_regime is not None:
        playa |= np.asarray(lake, dtype=bool) & np.isin(np.asarray(lake_regime), (3, 5))
    if playa.any():
        # The pan itself and its shores: deflation lifts its sediment.
        offer(dry & (playa | _neighbour_any(playa)), SOURCES["playa"])
    offer(desert & _neighbour_any(~land), SOURCES["coast"])
    if lithology_id is not None:
        from .lithology import INDEX
        clastic = np.isin(np.asarray(lithology_id), (INDEX["sandstone"], INDEX["conglomerate"]))
        offer(dry & clastic, SOURCES["sandstone"])
    if surface_cover is not None:
        offer(dry & (np.asarray(surface_cover) == 1), SOURCES["alluvium"])
    if biome_id is not None:
        from .biomes import BIOME_INDEX
        offer(land & (np.asarray(biome_id) == BIOME_INDEX["sand_dunes"]), SOURCES["described"])
    return source


def _bilinear(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Sample at fractional cells; longitude wraps, latitude clamps."""
    h, w = field.shape
    r0 = np.clip(np.floor(rows).astype(np.int64), 0, h - 1)
    r1 = np.minimum(r0 + 1, h - 1)
    fr = np.clip(rows - r0, 0.0, 1.0)
    c0 = np.floor(cols).astype(np.int64)
    fc = cols - c0
    c0 %= w
    c1 = (c0 + 1) % w
    top = field[r0, c0] * (1.0 - fc) + field[r0, c1] * fc
    bottom = field[r1, c0] * (1.0 - fc) + field[r1, c1] * fc
    return top * (1.0 - fr) + bottom * fr


def carry(grid, source: np.ndarray, passable: np.ndarray, east: np.ndarray,
          north: np.ndarray, *, transport_km: float = TRANSPORT_KM,
          reach_km: float = REACH_KM) -> np.ndarray:
    """Sand supply after carrying each source downwind along the drift.

    A cell keeps the strongest sand that reaches it: its own source, or what
    arrives from one step upwind, weakened by the distance. Only passable
    ground relays it; anything else may give sand but passes none on.
    """
    h, w = source.shape
    cell_km = float(grid.dlat_km)
    steps = max(1, min(MAX_STEPS, int(math.ceil(reach_km / cell_km))))
    step_km = reach_km / steps
    keep = math.exp(-step_km / transport_km)
    magnitude = np.hypot(east, north)
    unit_e = np.where(magnitude > 1e-12, east / np.maximum(magnitude, 1e-12), 0.0)
    unit_n = np.where(magnitude > 1e-12, north / np.maximum(magnitude, 1e-12), 0.0)
    dx_km = np.maximum(np.asarray(grid.dlon_km, dtype=float), 0.1 * cell_km)
    rows = np.arange(h, dtype=float)[:, None] + unit_n * step_km / cell_km
    cols = np.arange(w, dtype=float)[None, :] - unit_e * step_km / dx_km
    rows = np.clip(rows, 0.0, h - 1.0)
    still = magnitude <= 1e-12
    carried = np.asarray(source, dtype=float).copy()
    for _ in range(steps):
        arrived = keep * _bilinear(carried, rows, cols)
        arrived[still] = 0.0
        carried = np.where(passable, np.maximum(source, arrived), source)
    return carried


def _remove_small(grid, mask: np.ndarray, minimum_km2: float) -> np.ndarray:
    if not mask.any():
        return mask
    from .analysis import label_components
    labels, components = label_components(grid, mask)
    keep = [row["id"] for row in components if row["area_km2"] >= minimum_km2]
    return mask & np.isin(labels, keep)


# ---------------------------------------------------------------------------
# The fields
# ---------------------------------------------------------------------------

def mobility_index(windy_percent: Any, aridity: Any) -> np.ndarray:
    """Lancaster's dune mobility index from the windy share and the aridity."""
    moisture = PET_RATIO_PER_ARIDITY * np.maximum(np.asarray(aridity, dtype=float), 1e-3)
    return np.asarray(windy_percent, dtype=float) / moisture


def classify(ratio: np.ndarray, supply: np.ndarray, vegetated: np.ndarray) -> np.ndarray:
    """Dune type ids from the wind regime, the sand supply and plant cover."""
    ratio = np.asarray(ratio, dtype=float)
    plenty = np.asarray(supply, dtype=float) >= HIGH_SUPPLY
    out = np.full(ratio.shape, DUNE_INDEX["linear"], dtype=np.int8)
    one_way = ratio >= UNIDIRECTIONAL
    out[one_way & ~plenty] = DUNE_INDEX["barchan"]
    out[one_way & plenty] = DUNE_INDEX["transverse"]
    out[(ratio < MULTIDIRECTIONAL) & plenty] = DUNE_INDEX["star"]
    out[np.asarray(vegetated, dtype=bool)] = DUNE_INDEX["parabolic"]
    return out


def build_dune_fields(grid, *, land, elevation, aridity, canopy, biome_id,
                      season_winds, season_weights=None, is_river=None,
                      channel_regime=None, salt_pan=None, lake=None,
                      lake_regime=None, lithology_id=None, surface_cover=None,
                      ice_fraction=None, temp_warmest=None,
                      drainage_km2=None, season_temperatures=None) -> Dict[str, Any]:
    """Every dune field on the world, its type and drift, and a summary."""
    from .biomes import BIOME_INDEX
    from .physiography import local_relief
    land = np.asarray(land, dtype=bool)
    shape = land.shape
    aridity = np.asarray(aridity, dtype=float)
    canopy = np.asarray(canopy, dtype=float)
    biome = np.asarray(biome_id)
    regime = drift_regime(season_winds, season_weights, season_temperatures)
    relief = local_relief(grid, elevation)

    frozen = np.isin(biome, [BIOME_INDEX[key] for key in ("ice_cap", "polar_desert")])
    if ice_fraction is not None:
        frozen |= np.asarray(ice_fraction, dtype=float) > 0.5
    if temp_warmest is not None:
        frozen |= np.asarray(temp_warmest, dtype=float) < SNOWBOUND_WARMEST_C
    wet = np.zeros(shape, dtype=bool)
    for name in (lake, salt_pan):
        if name is not None:
            wet |= np.asarray(name, dtype=bool)
    dry = land & (aridity < STEPPE_ARIDITY) & (canopy < VEGETATED_CANOPY) & ~frozen
    passable = dry & (relief < PASSABLE_RELIEF_M)

    source = sand_sources(land=land, aridity=aridity, is_river=is_river,
                          channel_regime=channel_regime, salt_pan=salt_pan, lake=lake,
                          lake_regime=lake_regime, lithology_id=lithology_id,
                          surface_cover=surface_cover, biome_id=biome,
                          drainage_km2=drainage_km2)
    supply = carry(grid, source, passable, regime["east"], regime["north"])
    mobility = mobility_index(regime["windy_percent"], aridity)
    # Steppe grass holds all but freshly supplied sand: there a dune field
    # stands beside its source, and only as partly fixed parabolic dunes.
    steppe = aridity >= DESERT_ARIDITY
    field = (dry & ~wet & (mobility >= CREST_MOBILITY) & (supply >= ERG_SUPPLY)
             & ~(steppe & (supply < HIGH_SUPPLY))
             & (relief < ERG_RELIEF_M) & (regime["dp"] >= MIN_DRIFT_VU))
    field = _remove_small(grid, field, MIN_FIELD_KM2)
    vegetated = steppe | (mobility < ACTIVE_MOBILITY)
    types = np.where(field, classify(regime["ratio"], supply, vegetated), 0).astype(np.int8)
    drift = np.where(field, regime["bearing_deg"], NO_DRIFT).astype(np.float32)
    # A bearing that rounds up to 360 in float32 is north.
    drift[drift >= 360.0] = 0.0
    return {"dune_type_id": types, "dune_drift_deg": drift,
            "drift_potential_vu": regime["dp"].astype(np.float32),
            "drift_ratio": regime["ratio"].astype(np.float32),
            "sand_supply": supply.astype(np.float32),
            "mobility": mobility.astype(np.float32),
            "report": summarise(grid, land, aridity, types, drift, regime)}


def cover_sand(surface_cover: np.ndarray, types: np.ndarray) -> np.ndarray:
    """The surficial cover with sand deposits laid over every dune field."""
    from .lithology import COVERS
    cover = np.asarray(surface_cover).copy()
    cover[np.asarray(types) > 0] = COVERS.index("Sand deposits")
    return cover


def summarise(grid, land, aridity, types, drift, regime=None) -> Dict[str, Any]:
    """Area, share of the desert and the type mix, for the world summary."""
    area = np.asarray(grid.cell_area_km2, dtype=float)
    desert = np.asarray(land, bool) & (np.asarray(aridity, dtype=float) < DESERT_ARIDITY)
    erg = np.asarray(types) > 0
    erg_km2 = float(area[erg].sum())
    mix = {}
    for index, (key, _label, _colour) in enumerate(DUNE_TYPES[1:], 1):
        km2 = float(area[types == index].sum())
        if km2 > 0:
            mix[key] = round(km2 / max(erg_km2, 1e-9), 3)
    report = {
        "model_version": MODEL_VERSION,
        "erg_km2": round(erg_km2, 0),
        "desert_km2": round(float(area[desert].sum()), 0),
        "erg_share_of_desert": round(float(area[erg & desert].sum())
                                     / max(float(area[desert].sum()), 1e-9), 4),
        "type_mix": mix,
    }
    if regime is not None and erg.any():
        report["median_drift_potential_vu"] = round(float(np.median(regime["dp"][erg])), 1)
        report["median_drift_ratio"] = round(float(np.median(regime["ratio"][erg])), 3)
    return report


# ---------------------------------------------------------------------------
# Reading it back
# ---------------------------------------------------------------------------

def compass16(bearing_deg: float) -> str:
    return COMPASS16[int(math.floor((float(bearing_deg) % 360.0) / 22.5 + 0.5)) % 16]


def crest_bearing(type_key: str, drift_deg: float) -> Optional[float]:
    """The bearing a crest line runs along (0..180), or None for star dunes."""
    if type_key == "linear":
        return float(drift_deg) % 180.0
    if type_key in ("barchan", "transverse", "parabolic"):
        return (float(drift_deg) + 90.0) % 180.0
    return None


def axis_words(bearing_deg: float) -> str:
    """'NNE–SSW': a line's two ends, the northern one first."""
    bearing = float(bearing_deg) % 180.0
    if bearing > 90.0:
        bearing += 180.0
    return f"{compass16(bearing)}–{compass16(bearing + 180.0)}"


def describe(type_id: int, drift_deg: float) -> Optional[Dict[str, Any]]:
    """What a dune field cell reads as; None where there is no dune field."""
    try:
        index = int(type_id)
    except (TypeError, ValueError):
        return None
    if not 1 <= index < len(DUNE_TYPES) or drift_deg is None or not math.isfinite(float(drift_deg)) \
            or float(drift_deg) < 0.0:
        return None
    key, label, _colour = DUNE_TYPES[index]
    toward = COMPASS_WORDS[compass16(drift_deg)]
    crest = crest_bearing(key, drift_deg)
    if key == "linear":
        text = f"A field of linear dunes running {axis_words(crest)}, along the sand's drift toward the {toward}."
    elif key == "transverse":
        text = (f"A sand sea of transverse dunes, their crests running {axis_words(crest)} "
                f"across the sand's drift toward the {toward}.")
    elif key == "barchan":
        text = (f"A field of barchans, lone crescent dunes on bare ground, their horns "
                f"pointing {toward} with the drift.")
    elif key == "parabolic":
        text = (f"Partly grassed parabolic dunes, their noses running on toward the "
                f"{toward} while plants pin their arms.")
    else:
        text = ("A sand sea of star dunes, great pyramids of sand raised by winds "
                "from many quarters.")
    return {"type": key, "label": label, "drift_deg": round(float(drift_deg), 1),
            "drift_toward": compass16(drift_deg),
            "crest_axis": axis_words(crest) if crest is not None else None,
            "text": text}


def field_summary(types: np.ndarray, drift: np.ndarray, mask: np.ndarray,
                  area: np.ndarray) -> Optional[Dict[str, Any]]:
    """The dune field inside ``mask``: its share, dominant type and trend."""
    mask = np.asarray(mask, dtype=bool)
    total = float(area[mask].sum())
    erg = mask & (np.asarray(types) > 0)
    if total <= 0.0 or not erg.any():
        return None
    weights = area[erg]
    kinds = np.asarray(types)[erg]
    by_type = {int(kind): float(weights[kinds == kind].sum()) for kind in np.unique(kinds)}
    dominant = max(by_type, key=by_type.get)
    chosen = erg & (np.asarray(types) == dominant)
    # The mean drift, as a vector so 359° and 1° agree.
    radians = np.radians(np.asarray(drift, dtype=float)[chosen])
    mean = math.degrees(math.atan2(float(np.sum(area[chosen] * np.sin(radians))),
                                   float(np.sum(area[chosen] * np.cos(radians))))) % 360.0
    reading = describe(dominant, mean)
    return {"share": round(float(weights.sum()) / total, 3),
            "km2": round(float(weights.sum()), 0),
            "dominant": DUNE_TYPES[dominant][0],
            "types": {DUNE_TYPES[kind][0]: round(km2 / float(weights.sum()), 3)
                      for kind, km2 in sorted(by_type.items())},
            "drift_deg": round(mean, 1),
            "crest_axis": reading["crest_axis"] if reading else None,
            "text": reading["text"] if reading else None}
