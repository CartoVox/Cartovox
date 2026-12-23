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

**Directional variability.** Four seasonal means hide the weather that
wanders through each season, so over dry ground the direction of drift is
read from the winds of the country around the cell (``WANDER_KM``, land
only): the sand rose those winds make, sixteen sectors as Fryberger drew
them, gives RDD, RDP/DP and the rose's modes -- one lobe, two at an angle,
or many. How much sand moves (DP, the windy share) stays the cell's own.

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
supply (McKee 1979; Fryberger & Dean 1979; Wasson & Hyde 1983), the regime
read from the modes of the sand rose:

* barchans -- one mode (or two at an acute angle), little sand;
* transverse ridges -- one mode, plenty of sand;
* linear (seif) dunes -- two modes at a wide angle (90° or more), or winds
  from many quarters where sand is short;
* star dunes -- three modes or more, or a rose so even that RDP/DP is under
  0.3, on a deep sand sea;
* parabolic dunes -- sand on partly vegetated ground (steppe rainfall, or
  a mobility index under 100), where plants pin the arms and the nose runs on.

**Sand and dune height.** A field's equivalent sand thickness (its sand
spread flat) rises with the sand supply, from 0.3 m on a thin sheet to
30 m on the deepest sand seas, and doubles or halves as the net drift
slackens or quickens downwind; dune height is that thickness over each
form's cross-section and spacing.

**Coastal dune belts.** Where onshore sand-moving winds meet a low, sandy
shore fed by a river mouth, sandy or glacial ground or a shallow shelf, a
belt of coastal dunes runs along the coast, humid or dry. It is a few
kilometres wide, so it is a feature of the cell's coastline, type
``coastal``, never a cell under sand.

**Orientation.** The saved drift direction is the resultant drift (the
compass bearing the sand moves toward). Barchan, transverse and parabolic
crests stand across it; linear dunes run along it, the gross-bedform-normal
rule for bidirectional winds (Rubin & Hunter 1987) reducing to the resultant
when one wind dominates. Star dunes have no single trend.

**Migration.** Dunes advance downwind at c = q / H (Bagnold 1941), the sand
flux over their height, and a field's dunes have run for the Holocene
(``DUNE_FIELD_AGE_YR``) under its resultant drift: small barchans tens of
kilometres, the great linear and star dunes almost nowhere. Each free field
is carried that far along its drift onto ground that can hold it, and piles
up where water, plants or rough ground stop it (``migrate``); plants pin
parabolic dunes where they stand.

Limits, said plainly: the climate solves four seasons, and the wander of
its weather is a reading of their fields, not a weather record; sand is a
supply index, not a sediment budget, so its thickness and the dune heights
are estimates; a field moves as one pattern under one age, not dune by dune;
dunes far smaller than a cell are summarised as the cell's dominant pattern.

The evidence packets are docs/scientific-evidence/dune-fields-2026-10-15/,
docs/scientific-evidence/dunes-2-2026-10-16/ and
docs/scientific-evidence/terrain-limits-2026-11-10/.
"""
from __future__ import annotations

import math
import threading
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

from .read_cache import ReadCache


# Each block reads a bounded band of seasonal fields. Keep no world or
# climate arrays between builds, and return independent results to callers.
_WANDER_READINGS = ReadCache(32 * 1024 * 1024, max_entries=4096)

#: Saved with the fields; bump when the reading changes.
MODEL_VERSION = 2

#: (key, label, colour) by saved ``dune_type_id``; 0 is no dune field.
DUNE_TYPES: Tuple[Tuple[str, str, Tuple[int, int, int]], ...] = (
    ("none", "No dune field", (0, 0, 0)),
    ("barchan", "Barchan dunes", (231, 196, 118)),
    ("transverse", "Transverse dunes", (214, 160, 84)),
    ("linear", "Linear (seif) dunes", (196, 120, 72)),
    ("star", "Star dunes", (156, 84, 60)),
    ("parabolic", "Parabolic dunes", (79, 91, 34)),
    # A belt along the shore, narrower than a cell: a coastline feature,
    # not a cell under sand.
    ("coastal", "Coastal dune belt", (222, 178, 46)),
)
DUNE_INDEX = {row[0]: index for index, row in enumerate(DUNE_TYPES)}
COASTAL = DUNE_INDEX["coastal"]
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
#: Fryberger's directional variability (Fryberger & Dean 1979): RDP/DP
#: under 0.3 is a complex regime, the sand driven from many quarters.
MULTIDIRECTIONAL = 0.3
#: How far the weather that steers the desert winds wanders through a
#: season, km (the spread of a two-dimensional Gaussian). The climate keeps
#: four seasonal means; between them the highs, lows and fronts drift to and
#: fro by about a quarter of a synoptic wavelength (some 4,000 km), so a
#: place feels, day by day, the winds of the country around it. Near a
#: pressure centre, or where two wind belts meet, that turns the sand-moving
#: winds toward several quarters. It is read for which way sand moves only:
#: how much moves stays the place's own.
WANDER_KM = 800.0
#: The wander as rings of samples (radius in WANDER_KM, count, weight): the
#: place itself for the inner third of a two-dimensional Gaussian, then the
#: middle and outer thirds at their mean radii. Only samples on land count:
#: the winds that move a desert's sand are the desert's, not the sea's.
WANDER_RINGS = ((0.0, 1, 1.0 / 3.0), (1.18, 6, 1.0 / 3.0), (2.0, 12, 1.0 / 3.0))
#: Fryberger's sand roses have sixteen compass sectors.
ROSE_SECTORS = 16
#: A lobe of the sand rose is a mode at a tenth of the strongest or more,
#: and two lobes are separate modes where the rose between them falls under
#: three quarters of the smaller.
MODE_SHARE = 0.10
MODE_DIP = 0.75
#: Two modes this far apart or more are a wide-angle bimodal regime, under
#: which dunes grow along the resultant rather than across it (Rubin &
#: Hunter 1987; Parteli et al. 2009; Reffet et al. 2010).
WIDE_ANGLE_DEG = 90.0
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

#: Equivalent sand thickness (the depth of a field's sand spread flat;
#: Wasson & Hyde 1983), m: a thin sheet where a sand sea first holds dunes
#: (sand supply ERG_SUPPLY) to the deepest sand seas (supply 1), rising
#: geometrically between. Barchan fields hold well under a metre, the great
#: linear and star dune seas tens of metres.
THIN_SAND_M = 0.3
DEEP_SAND_M = 30.0
#: The sand a field gathers also follows the wind: it piles up where the
#: net drift slackens downwind and thins where it quickens. The resultant
#: drift this far upwind over the cell's own scales the thickness, within
#: these bounds.
SLACKENING_KM = 300.0
SLACKENING_RANGE = (0.5, 2.0)
#: Dune height over equivalent sand thickness, from each form's cross-section
#: and spacing: barchans stand apart over bare ground (about a fifth of it
#: covered, H ≈ 15 EST); transverse ridges, a 10° back and 33° slip face
#: about 15 heights apart (≈ 4); linear dunes, flanks near 17° about 20
#: heights apart (≈ 6); star dunes, 20° pyramids about 8 heights apart (≈ 8);
#: coastal dunes, ridges like transverse ones (≈ 4); parabolic dunes, held by
#: plants, spread their sand in low arms and sheets (≈ 2).
HEIGHT_PER_SAND_M = {"barchan": 15.0, "transverse": 4.0, "linear": 6.0,
                     "star": 8.0, "parabolic": 2.0, "coastal": 4.0}
#: Bulk sand flux, m3 across a metre of ground a year, per vector unit of
#: drift potential (Fryberger et al. 1984: 1 VU is about 0.07).
FLUX_PER_VU = 0.07
#: How long a sand sea's dunes have run under the present winds, years: most
#: active ergs were reworked after the last glacial maximum, and their dune
#: patterns are Holocene ones (Lancaster 1995).
DUNE_FIELD_AGE_YR = 10_000.0
#: A sheet of sand lower than this has no slip face to advance, m.
MIN_MIGRATING_HEIGHT_M = 1.0
#: The farthest a field's dunes are carried, km.
MAX_MIGRATION_KM = 300.0
#: A coastal dune belt's equivalent sand thickness, m, from a fringe of low
#: foredunes (coastal sand supply COASTAL_SUPPLY) to a deep transgressive
#: dune sheet (supply 1): the Landes, Oregon and Fraser Island belts.
COASTAL_THIN_SAND_M = 1.5
COASTAL_DEEP_SAND_M = 10.0

#: Coastal dune belts (Hesp 2002; Martínez & Psuty 2004). Onshore drift
#: potential, VU a year, that blows a beach's sand inland: half Fryberger's
#: low-energy bound (200 VU), since a beach is a source on the spot.
COASTAL_ONSHORE_VU = 100.0
#: Coastal sand supply (0..1) needed for a belt.
COASTAL_SUPPLY = 0.5
#: Cell-mean ground above this, m, is a high, rocky or cliffed coast.
COASTAL_LOW_M = 150.0
#: A river this large brings sand to its mouth, and the longshore drift
#: spreads it along the coast with this e-folding distance.
MOUTH_DRAINAGE_KM2 = 20000.0
ALONGSHORE_KM = 300.0
#: The mean sea floor within two cells shallower than this, m below sea
#: level, is a sandy shelf: the sand the sea's rise after the last ice age
#: drove ashore.
SHELF_DEPTH_M = 100.0
#: Coastal sand sources (0..1).
COASTAL_SOURCES = {
    "river_mouth": 1.0,     # a large river's sand, spread by longshore drift
    "sandy_ground": 0.7,    # sandstone, conglomerate, alluvium or sand at the shore
    "glacial": 0.6,         # glacial outwash and till (Denmark, Cape Cod)
    "shelf": 0.6,           # a broad shallow shelf
}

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

_TABLE: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = None
_TABLE_LOCK = threading.Lock()


def work_out_ahead() -> None:
    """Start working the drift table out on a worker thread, once a process.

    It depends on nothing but this module's constants and takes about half a
    second, nearly all of it NumPy with the interpreter let go; a build
    starts it while its climate solves (world/override.py), so the dunes
    find it done. ``_drift_table`` waits for it, or works it out itself.
    """
    if _TABLE is None and not _TABLE_LOCK.locked():
        threading.Thread(target=_drift_table, name="dune-drift-table", daemon=True).start()


def adopt_table(table) -> None:
    """Take a table another process of this build worked out."""
    global _TABLE
    if _TABLE is None and table is not None:
        with _TABLE_LOCK:
            _TABLE = table


def _drift_table() -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Drift potential and resultant drift (VU a year) by seasonal mean wind,
    with the share of the time above threshold and the sand rose.

    The wind through a season is its solved mean plus gusts and weather,
    taken as a circular Gaussian of ``WIND_SPREAD_MS`` in each component, so
    speeds follow a Rice distribution (Rayleigh, the Weibull shape 2 of open
    country winds, when the mean is calm) and directions wander most where
    the mean wind is weak. By symmetry the resultant lies along the mean.
    The rose is the drift potential by compass sector, sector 0 along the
    mean and counting clockwise.
    """
    if _TABLE is None:
        with _TABLE_LOCK:
            if _TABLE is None:
                _work_out_table()
    return _TABLE


def _work_out_table() -> None:
    global _TABLE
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
    rose = np.empty((means.size, ROSE_SECTORS))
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
        # The mean blows along +east here; a gust turned toward +north is
        # turned anticlockwise, so its bearing is the mean's less the angle.
        clockwise = (-np.degrees(np.arctan2(gust_n, east))) % 360.0
        sector = np.rint(clockwise / (360.0 / ROSE_SECTORS)).astype(np.int64) % ROSE_SECTORS
        rose[index] = np.bincount(sector, weights=q, minlength=ROSE_SECTORS)
    _TABLE = (means, dp, rdp, above, rose)


def drift_potential(mean_speed_ms: Any) -> np.ndarray:
    """Fryberger drift potential, VU per year, of a season-long mean wind.

    Units are Fryberger's vector units (knots cubed times the share of the
    time); see `_drift_table` for the spread of speeds about the mean.
    """
    means, values = _drift_table()[:2]
    return np.interp(np.asarray(mean_speed_ms, dtype=float), means, values)


def resultant_potential(mean_speed_ms: Any) -> np.ndarray:
    """The part of `drift_potential` that moves sand along the mean wind."""
    means, values = _drift_table()[0], _drift_table()[2]
    return np.interp(np.asarray(mean_speed_ms, dtype=float), means, values)


def windy_share(mean_speed_ms: Any) -> np.ndarray:
    """Share of the time (0..1) the wind is above the sand-moving threshold."""
    means, values = _drift_table()[0], _drift_table()[3]
    return np.interp(np.asarray(mean_speed_ms, dtype=float), means, values)


def season_rose(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """The sand rose of one season's mean wind per cell: drift potential (VU
    a year) by compass sector, sector k blowing toward bearing k·22.5°,
    shape (cells, ROSE_SECTORS)."""
    means, rose = _drift_table()[0], _drift_table()[4]
    u = np.asarray(u, dtype=float).ravel()
    v = np.asarray(v, dtype=float).ravel()
    step = means[1] - means[0]
    row = np.clip(np.rint(np.hypot(u, v) / step).astype(np.int64), 0, means.size - 1)
    table = rose[row]
    # The mean's bearing between two sectors: split each sector's sand
    # between the two it falls across.
    position = (np.degrees(np.arctan2(u, v)) % 360.0) / (360.0 / ROSE_SECTORS)
    low = np.floor(position).astype(np.int64)
    part = (position - low)[:, None]
    offset = (np.arange(ROSE_SECTORS)[None, :] - low[:, None]) % ROSE_SECTORS
    return ((1.0 - part) * np.take_along_axis(table, offset, axis=1)
            + part * np.take_along_axis(table, (offset - 1) % ROSE_SECTORS, axis=1))


def thawed(temperature_c: Any) -> np.ndarray:
    """How much of a season the sand is free to move (0..1): snow and frozen
    ground hold it, so a season averaging below freezing moves none."""
    return np.clip((np.asarray(temperature_c, dtype=float) + THAW_RAMP_C)
                   / (2.0 * THAW_RAMP_C), 0.0, 1.0)


def _season_shares(count: int, weights: Optional[Sequence[float]]) -> np.ndarray:
    if count == 0:
        raise ValueError("Dune fields need at least one season of winds")
    return (np.full(count, 1.0 / count) if weights is None
            else np.asarray(weights, dtype=float) / max(float(np.sum(weights)), 1e-12))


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
    shares = _season_shares(count, weights)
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


def _wander_samples(grid, cells: np.ndarray, land: np.ndarray):
    """Where each cell's wandering weather is sampled: (rows, cols, weight)
    per sample, fractional cells; weights count land only and sum to one."""
    h, w = np.asarray(land).shape
    rows0, cols0 = np.divmod(np.asarray(cells, dtype=np.int64), w)
    cell_km = float(grid.dlat_km)
    dx_km = np.maximum(np.broadcast_to(np.asarray(grid.dlon_km, dtype=float), (h, w))[rows0, cols0],
                       0.1 * cell_km)
    on_land = np.asarray(land, dtype=float)
    samples = []
    for radius, count, share in WANDER_RINGS:
        for k in range(count):
            angle = 2.0 * math.pi * (k + 0.5 * (count > 6)) / count
            east_km = radius * WANDER_KM * math.sin(angle)
            north_km = radius * WANDER_KM * math.cos(angle)
            rows = np.clip(rows0 - north_km / cell_km, 0.0, h - 1.0)
            cols = cols0 + east_km / dx_km
            ground = _bilinear(on_land, rows, cols) >= 0.5 if radius else np.ones(rows0.size, bool)
            samples.append((rows, cols, np.where(ground, share / count, 0.0)))
    total = np.maximum(sum(weight for _rows, _cols, weight in samples), 1e-12)
    return [(rows, cols, weight / total) for rows, cols, weight in samples]


def _sample_keys(grid, land, winds, weights, temperatures, rose):
    """Fingerprint all possible sources *before* interpolating 19 winds.

    A complete band of rows covers every longitude, even a sample wrapping
    at a pole. One extra row takes in the far corner of a bilinear stencil.
    Each input plane is hashed only once across all the blocks of this read.
    """
    from hashlib import blake2b
    height, width = land.shape
    step = float(grid.dlat_km)
    halo = int(math.ceil(max(r for r, _, _ in WANDER_RINGS) * WANDER_KM / step)) + 1
    digest = blake2b(digest_size=24)
    digest.update(repr((MODEL_VERSION, land.shape, step, bool(rose), WANDER_KM,
                        WANDER_RINGS, len(winds), temperatures is not None)).encode())
    digest.update(_season_shares(len(winds), weights).tobytes())
    dx = np.broadcast_to(grid.dlon_km, land.shape)
    planes = [land, *(field for pair in winds for field in pair)]
    if temperatures is not None:
        planes.extend(temperatures)
    # Summarise in strips so neighbouring reads share the expensive part.
    strips = []
    for i in range(0, height, 8):
        h = blake2b(digest_size=24)
        for field in planes:
            rows = np.ascontiguousarray(np.asarray(field)[i:i + 8])
            h.update(rows.dtype.str.encode())
            h.update(rows)
        strips.append(h.digest())

    def key(cells):
        start = max(0, int(cells.min()) // width - halo)
        stop = min(height - 1, int(cells.max()) // width + halo)
        h = digest.copy()
        h.update(cells.tobytes())
        h.update(dx[np.divmod(cells, width)].astype(float).tobytes())
        h.update(b''.join(strips[start // 8:stop // 8 + 1]))
        return h.hexdigest()
    return key


def remember_winds(dunes):
    """Warm the new build process from the last terrain checkpoint."""
    for key, values in (dunes or {}).get("_wander", {}).items():
        _WANDER_READINGS.put(key, values)


def wandered_regime(grid, season_winds, land, cells, weights=None,
                    season_temperatures=None, rose: bool = False,
                    readings=None, keep=None) -> Dict[str, np.ndarray]:
    """The sand-moving winds ``cells`` (flat indices) feel as the weather
    wanders (``WANDER_KM``): drift potential, resultant drift (east, north)
    and its direction, RDP/DP and, with ``rose``, the sand rose by sector.

    Each sample is a season's solved wind somewhere in the country around
    the cell, with the same gusts as `drift_regime`; frozen seasons are the
    cell's own and move none of its sand.
    """
    cells = np.asarray(cells, dtype=np.int64)
    if cells.size:
        # Stable native bands contain sparse desert cells. Split dense
        # ones again to bound the seasonal rose working set.
        blocks = cells // 16384
        breaks = np.flatnonzero(np.diff(blocks)) + 1
        out = {}
        on_land = np.asarray(land, dtype=float)
        if readings is not None:
            key_for = _sample_keys(grid, land, season_winds, weights, season_temperatures, rose)
        bounds = np.r_[0, breaks, cells.size]
        chunks = ((start, min(start + 4096, end))
                  for left, end in zip(bounds, bounds[1:]) for start in range(left, end, 4096))
        for start, stop in chunks:
            block = cells[start:stop]
            key = key_for(block) if readings is not None else None
            part = readings.get(key) if readings is not None else None
            if part is None:
                part = _wandered_block(grid, season_winds, on_land, block,
                                       weights, season_temperatures, rose)
                if readings is not None:
                    readings.put(key, part)
            if keep is not None and key is not None:
                # Ground checkpoints round writable fields in place. These
                # are intermediate sums (including direction bins), not
                # display fields: retain their exact bits on every reopen.
                for value in part.values():
                    value.flags.writeable = False
                keep[key] = part
            for key, values in part.items():
                if key not in out:
                    out[key] = np.empty((cells.size, *values.shape[1:]), dtype=values.dtype)
                out[key][start:stop] = values
        return out
    return _wandered_block(grid, season_winds, land, cells, weights,
                           season_temperatures, rose)


def _wandered_block(grid, season_winds, land, cells, weights,
                    season_temperatures, rose):
    shares = _season_shares(len(season_winds), weights)
    temperatures = (list(season_temperatures) if season_temperatures is not None
                    else [None] * len(season_winds))
    samples = _wander_samples(grid, cells, land)
    prepared = []
    for share, (u, v), temperature in zip(shares, season_winds, temperatures):
        # Bilinear weights promote float32 to float64. Avoid widening an
        # entire saved wind plane just to read this block's sampled cells.
        u, v = np.asarray(u), np.asarray(v)
        if u.dtype not in (np.dtype('float32'), np.dtype('float64')):
            u = u.astype(float)
        if v.dtype not in (np.dtype('float32'), np.dtype('float64')):
            v = v.astype(float)
        season = np.full(cells.size, float(share))
        if temperature is not None:
            season = season * thawed(np.asarray(temperature).ravel()[cells].astype(float))
        for rows, cols, weight in samples:
            us = _bilinear(u, rows, cols)
            vs = _bilinear(v, rows, cols)
            part = season * weight
            prepared.append((part, us, vs))
    dp = np.zeros(cells.size)
    east = np.zeros(cells.size)
    north = np.zeros(cells.size)
    sectors = np.zeros((cells.size, ROSE_SECTORS)) if rose else None
    for part, us, vs in prepared:
        speed = np.hypot(us, vs)
        along = part * resultant_potential(speed) / np.maximum(speed, 1e-9)
        dp += part * drift_potential(speed)
        east += along * us
        north += along * vs
        if rose:
            sectors += part[:, None] * season_rose(us, vs)
    resultant = np.hypot(east, north)
    out = {"dp": dp, "east": east, "north": north,
           "ratio": np.clip(np.where(dp > 1e-9, resultant / np.maximum(dp, 1e-9), 0.0), 0.0, 1.0),
           "bearing_deg": np.degrees(np.arctan2(east, north)) % 360.0}
    if rose:
        out["rose"] = sectors
    return out


def rose_modes(rose: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """How many modes each sand rose has, and the angle (degrees) between
    its two strongest (0 with one).

    A mode is a lobe at ``MODE_SHARE`` of the strongest or more that stands
    clear of every stronger lobe: on the way round to the nearest stronger
    sector, either way, the rose dips under ``MODE_DIP`` of it.
    """
    rose = np.asarray(rose, dtype=float)
    n, sectors = rose.shape
    # Break exact ties (a flat rose, a plateau) by sector, so one lobe is one mode.
    rose = rose * (1.0 + 1e-9 * np.arange(sectors))[None, :]
    top = rose.max(axis=1, keepdims=True)
    peak = (rose > np.roll(rose, 1, axis=1)) & (rose > np.roll(rose, -1, axis=1)) & (top > 0.0)

    def col(direction):
        # The lowest point passed before reaching a stronger sector.
        lowest = np.full((n, sectors), np.inf)
        found = np.zeros((n, sectors), dtype=bool)
        out = np.full((n, sectors), np.inf)
        for step in range(1, sectors):
            ahead = np.roll(rose, -direction * step, axis=1)
            stronger = ~found & (ahead > rose)
            out = np.where(stronger, lowest, out)
            found |= stronger
            lowest = np.minimum(lowest, ahead)
        return out, found

    clockwise, found = col(1)
    anticlockwise, _ = col(-1)
    clear = ~found | (np.maximum(clockwise, anticlockwise) < MODE_DIP * rose)
    # Each lobe's sand: every sector climbs the rose to its peak, and a peak
    # gathers the drift of all the sectors that reach it.
    reach = np.broadcast_to(np.arange(sectors), (n, sectors)).copy()
    for _ in range(sectors // 2):
        here = np.take_along_axis(rose, reach, axis=1)
        left = (reach - 1) % sectors
        right = (reach + 1) % sectors
        up_left = np.take_along_axis(rose, left, axis=1)
        up_right = np.take_along_axis(rose, right, axis=1)
        reach = np.where((up_left > here) & (up_left >= up_right), left,
                         np.where(up_right > here, right, reach))
    lobe = np.stack([np.where(reach == k, rose, 0.0).sum(axis=1) for k in range(sectors)], axis=1)
    strongest = np.where(peak & clear, lobe, 0.0).max(axis=1, keepdims=True)
    modes = peak & clear & (lobe >= MODE_SHARE * strongest)
    count = modes.sum(axis=1)
    order = np.argsort(np.where(modes, -lobe, np.inf), axis=1, kind="stable")
    gap = np.abs(order[:, 0] - order[:, 1]) % sectors
    angle = np.minimum(gap, sectors - gap) * (360.0 / sectors)
    return count, np.where(count >= 2, angle, 0.0)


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
    # The same arithmetic, compiled (world/ground_kernel.py).
    from . import ground_kernel
    compiled = ground_kernel.bilinear(field, rows, cols)
    if compiled is not None:
        return compiled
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
    from . import ground_kernel
    compiled = ground_kernel.carry(np.asarray(source, dtype=float), passable, still,
                                   rows, cols, keep, steps)
    if compiled is not None:
        return compiled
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
    labels, components = label_components(grid, mask, describe=False)
    keep = [row["id"] for row in components if row["area_km2"] >= minimum_km2]
    return mask & np.isin(labels, keep)


# ---------------------------------------------------------------------------
# The fields
# ---------------------------------------------------------------------------

def mobility_index(windy_percent: Any, aridity: Any) -> np.ndarray:
    """Lancaster's dune mobility index from the windy share and the aridity."""
    moisture = PET_RATIO_PER_ARIDITY * np.maximum(np.asarray(aridity, dtype=float), 1e-3)
    return np.asarray(windy_percent, dtype=float) / moisture


def classify(modes: np.ndarray, angle: np.ndarray, ratio: np.ndarray,
             supply: np.ndarray, vegetated: np.ndarray) -> np.ndarray:
    """Dune type ids from the sand rose (its modes and the angle between the
    two strongest), RDP/DP, the sand supply and plant cover.

    One mode, or two at an acute angle, is crescentic (barchans where sand
    is short, transverse ridges where it is plentiful); two modes at a wide
    angle raise linear dunes; three or more, or a rose so even that RDP/DP
    falls under ``MULTIDIRECTIONAL``, raise star dunes on plentiful sand and
    linear ones where it is short.
    """
    modes = np.asarray(modes)
    plenty = np.asarray(supply, dtype=float) >= HIGH_SUPPLY
    complex_ = (modes >= 3) | (np.asarray(ratio, dtype=float) < MULTIDIRECTIONAL)
    wide = (modes == 2) & (np.asarray(angle, dtype=float) >= WIDE_ANGLE_DEG)
    out = np.where(plenty, DUNE_INDEX["transverse"], DUNE_INDEX["barchan"]).astype(np.int8)
    out[wide | complex_] = DUNE_INDEX["linear"]
    out[complex_ & plenty] = DUNE_INDEX["star"]
    out[np.asarray(vegetated, dtype=bool)] = DUNE_INDEX["parabolic"]
    return out


def sand_thickness(supply: Any, floor: float = ERG_SUPPLY, thin_m: float = THIN_SAND_M,
                   deep_m: float = DEEP_SAND_M) -> np.ndarray:
    """Equivalent sand thickness (m) from a sand supply index, rising
    geometrically from ``thin_m`` at ``floor`` to ``deep_m`` at 1."""
    level = np.clip((np.asarray(supply, dtype=float) - floor) / (1.0 - floor), 0.0, 1.0)
    return thin_m * (deep_m / thin_m) ** level


def slackening(grid, east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """How much more net sand-moving power arrives than leaves: the
    resultant drift ``SLACKENING_KM`` upwind over the cell's own, bounded to
    ``SLACKENING_RANGE``. Sand piles up where the drift slackens downwind and
    is stripped where it quickens (Wilson 1971; Fryberger & Ahlbrandt 1979)."""
    east = np.asarray(east, dtype=float)
    north = np.asarray(north, dtype=float)
    h, w = east.shape
    magnitude = np.hypot(east, north)
    unit_e = np.where(magnitude > 1e-12, east / np.maximum(magnitude, 1e-12), 0.0)
    unit_n = np.where(magnitude > 1e-12, north / np.maximum(magnitude, 1e-12), 0.0)
    cell_km = float(grid.dlat_km)
    dx_km = np.maximum(np.broadcast_to(np.asarray(grid.dlon_km, dtype=float), (h, w)), 0.1 * cell_km)
    rows = np.clip(np.arange(h, dtype=float)[:, None] + unit_n * SLACKENING_KM / cell_km, 0.0, h - 1.0)
    cols = np.arange(w, dtype=float)[None, :] - unit_e * SLACKENING_KM / dx_km
    upwind = _bilinear(magnitude, rows, cols)
    low, high = SLACKENING_RANGE
    return np.clip(upwind / np.maximum(magnitude, 1e-9), low, high)


def dune_height(types: np.ndarray, thickness: np.ndarray) -> np.ndarray:
    """Dune height (m) from the type and the equivalent sand thickness."""
    types = np.asarray(types)
    ratio = np.zeros(types.shape)
    for key, per in HEIGHT_PER_SAND_M.items():
        ratio[types == DUNE_INDEX[key]] = per
    return ratio * np.asarray(thickness, dtype=float)


def migration_km(rdp_vu: Any, height_m: Any, age_yr: float = DUNE_FIELD_AGE_YR) -> np.ndarray:
    """How far a field's dunes have run downwind in ``age_yr``, km.

    A dune advances as fast as the sand crossing its crest can rebuild it a
    height further on: celerity c = q / H (Bagnold 1941), with q the bulk
    sand flux, ``FLUX_PER_VU`` m3 per metre a year for each vector unit of the
    resultant drift (Fryberger et al. 1984). A 5 m barchan under 400 VU runs
    about 6 m a year, within the 5-95 m a year measured on barchans; a 100 m
    star or linear dune under a weak resultant hardly moves."""
    height = np.maximum(np.asarray(height_m, dtype=float), MIN_MIGRATING_HEIGHT_M)
    celerity = FLUX_PER_VU * np.maximum(np.asarray(rdp_vu, dtype=float), 0.0) / height
    return np.minimum(celerity * age_yr / 1000.0, MAX_MIGRATION_KM)


def migrate(grid, types: np.ndarray, drift: np.ndarray, thickness: np.ndarray,
            east: np.ndarray, north: np.ndarray, hold: np.ndarray):
    """Each free dune field run on downwind by ``migration_km``.

    The dunes of a cell are carried along their own resultant drift, half a
    cell at a time, over every cell they cross, and stop where the next step
    would leave ground that can ``hold`` them: water, wet or wooded country
    and rough uplands pile them up instead. The sand that fed them still
    arrives, so the field's upwind edge stays where its supply puts it and its
    downwind edge has run on (an erg's dune corridors). Where two fields cross
    one cell the deeper sand stands. Parabolic dunes are pinned by their
    plants and stay. Returns (types, drift, thickness)."""
    types, drift, thickness = (np.asarray(a).copy() for a in (types, drift, thickness))
    moving = (types > 0) & (types != DUNE_INDEX["parabolic"]) & (types != COASTAL)
    cells = np.flatnonzero(moving)
    if not cells.size:
        return types, drift, thickness
    h, w = types.shape
    east, north = np.asarray(east, dtype=float), np.asarray(north, dtype=float)
    rdp = np.hypot(east, north).reshape(-1)[cells]
    remaining = migration_km(rdp, dune_height(types, thickness).reshape(-1)[cells])
    unit_e = east.reshape(-1)[cells] / np.maximum(rdp, 1e-12)
    unit_n = north.reshape(-1)[cells] / np.maximum(rdp, 1e-12)
    row, col = (cells // w).astype(float), (cells % w).astype(float)
    cell_km = float(grid.dlat_km)
    step_km = 0.5 * cell_km
    dlon = np.maximum(np.broadcast_to(np.asarray(grid.dlon_km, dtype=float), (h, w))[:, 0],
                      0.1 * cell_km)
    alive = remaining > 0.0
    crossed, by = [], []
    for _ in range(int(math.ceil(MAX_MIGRATION_KM / step_km))):
        if not alive.any():
            break
        step = np.minimum(remaining, step_km)
        next_row = row - unit_n * step / cell_km
        next_col = col + unit_e * step / dlon[np.clip(np.rint(row).astype(int), 0, h - 1)]
        r, c = np.rint(next_row).astype(int), np.rint(next_col).astype(int) % w
        ok = alive & (r >= 0) & (r < h)
        ok &= hold[np.clip(r, 0, h - 1), c]
        crossed.append(np.clip(r, 0, h - 1)[ok] * w + c[ok])
        by.append(np.flatnonzero(ok))
        row, col = np.where(ok, next_row, row), np.where(ok, next_col, col)
        remaining = np.where(ok, remaining - step, remaining)
        alive = ok & (remaining > 0.0)
    if not crossed:
        return types, drift, thickness
    target, source = np.concatenate(crossed), cells[np.concatenate(by)]
    # The field as it stood, then every cell its dunes ran over, the deeper
    # sand written last so that it is the one that stands.
    flat = [a.reshape(-1) for a in (types, drift, thickness)]
    here = np.flatnonzero(flat[0] > 0)
    target, source = np.concatenate([here, target]), np.concatenate([here, source])
    order = np.argsort(flat[2][source], kind="stable")
    values = [a[source[order]] for a in flat]
    for a, carried in zip(flat, values):
        a[target[order]] = carried
    return types, drift, thickness


def _shore_normal(grid, land: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The landward unit vector (east, north) on each shore cell, from the
    sea cells beside it; zero inland and at sea."""
    h, w = land.shape
    cell_km = float(grid.dlat_km)
    dx_km = np.maximum(np.broadcast_to(np.asarray(grid.dlon_km, dtype=float), (h, w)), 0.1 * cell_km)
    padded = np.pad(~land, ((1, 1), (0, 0)), mode="constant")
    # Only the land with sea in the eight cells round it has a shore.
    near = padded[:-2] | padded[1:-1] | padded[2:]
    r, c = np.nonzero(land & (near | np.roll(near, 1, axis=1) | np.roll(near, -1, axis=1)))
    dx = dx_km[r, c]
    east = np.zeros(r.shape)
    north = np.zeros(r.shape)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr or dc:
                beside = padded[1 + dr + r, (c + dc) % w]
                de, dn = dc * dx, -dr * cell_km
                length = np.hypot(de, dn)
                east -= beside * de / length
                north -= beside * dn / length
    size = np.hypot(east, north)
    shore = size > 1e-9
    r, c, size = r[shore], c[shore], np.maximum(size[shore], 1e-9)
    landward_e, landward_n = np.zeros((h, w)), np.zeros((h, w))
    landward_e[r, c] = east[shore] / size
    landward_n[r, c] = north[shore] / size
    return landward_e, landward_n


def coastal_dune_belts(grid, *, land, elevation, season_winds, season_weights=None,
                       season_temperatures=None, open_ground=None, is_river=None,
                       drainage_km2=None, lithology_id=None,
                       surface_cover=None) -> Dict[str, np.ndarray]:
    """Coastal dune belts: shores where onshore winds blow a sandy beach's
    sand inland (Hesp 2002). A belt is a few kilometres wide, far narrower
    than a cell, so it is a feature of the cell's coastline, not a cell
    under sand.

    A belt needs low ground at the shore (``COASTAL_LOW_M``), onshore
    sand-moving winds (``COASTAL_ONSHORE_VU``: the seasons' drift toward the
    land) and sand (``COASTAL_SUPPLY``): a large river's mouth and the
    longshore drift from it, sandy or glacial ground at the shore, or a
    broad shallow shelf. Plants do not stop it: humid coasts keep their
    dunes as grassed foredunes and parabolic dunes. ``open_ground`` is where
    a belt may lie (not frozen, not already a sand sea).
    """
    from .lithology import COVERS, INDEX
    from .sphere import jump_flood_distance
    land = np.asarray(land, dtype=bool)
    shape = land.shape
    heights = np.asarray(elevation, dtype=float)
    landward_e, landward_n = _shore_normal(grid, land)
    shore = (landward_e != 0.0) | (landward_n != 0.0)
    # Everything below is asked of the shore's own cells alone.
    r, c = np.nonzero(shore)
    elevation = heights[r, c]
    landward_e, landward_n = landward_e[r, c], landward_n[r, c]
    shares = _season_shares(len(season_winds), season_weights)
    temperatures = (list(season_temperatures) if season_temperatures is not None
                    else [None] * len(season_winds))
    onshore = np.zeros(r.shape)
    east = np.zeros(r.shape)
    north = np.zeros(r.shape)
    for share, (u, v), temperature in zip(shares, season_winds, temperatures):
        u = np.asarray(u, dtype=float)[r, c]
        v = np.asarray(v, dtype=float)[r, c]
        speed = np.hypot(u, v)
        part = share * (thawed(np.asarray(temperature)[r, c]) if temperature is not None else 1.0)
        along = part * resultant_potential(speed) / np.maximum(speed, 1e-9)
        toward_land = along * (u * landward_e + v * landward_n)
        # Only a season blowing onto the land drives the beach's sand inland.
        inland = toward_land > 0.0
        onshore += np.where(inland, toward_land, 0.0)
        east += np.where(inland, along * u, 0.0)
        north += np.where(inland, along * v, 0.0)

    supply = np.zeros(r.shape)
    if is_river is not None and drainage_km2 is not None:
        mouths = shore & np.asarray(is_river, dtype=bool) \
            & (np.asarray(drainage_km2, dtype=float) >= MOUTH_DRAINAGE_KM2)
        if mouths.any():
            distance, _ = jump_flood_distance(grid, mouths)
            supply = np.maximum(supply, COASTAL_SOURCES["river_mouth"]
                                * np.exp(-np.asarray(distance)[r, c] / ALONGSHORE_KM))
    if lithology_id is not None:
        clastic = np.isin(np.asarray(lithology_id)[r, c], (INDEX["sandstone"], INDEX["conglomerate"]))
        supply = np.maximum(supply, np.where(clastic, COASTAL_SOURCES["sandy_ground"], 0.0))
    if surface_cover is not None:
        cover = np.asarray(surface_cover)[r, c]
        sandy = np.isin(cover, (COVERS.index("Alluvium"), COVERS.index("Sand deposits")))
        supply = np.maximum(supply, np.where(sandy, COASTAL_SOURCES["sandy_ground"], 0.0))
        supply = np.maximum(supply, np.where(cover == COVERS.index("Glacial deposits"),
                                             COASTAL_SOURCES["glacial"], 0.0))
    # A broad shallow shelf: the mean depth of the sea within two cells.
    depth_sum = np.zeros(r.shape)
    sea_count = np.zeros(r.shape)
    seabed = np.pad(np.where(land, 0.0, heights), ((2, 2), (0, 0)), mode="constant")
    wet = np.pad(~land, ((2, 2), (0, 0)), mode="constant")
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            beside = 2 + dr + r, (c + dc) % shape[1]
            depth_sum += seabed[beside]
            sea_count += wet[beside]
    shelf = depth_sum / np.maximum(sea_count, 1.0) > -SHELF_DEPTH_M
    supply = np.maximum(supply, np.where(shelf, COASTAL_SOURCES["shelf"], 0.0))

    belt = (elevation < COASTAL_LOW_M) & (onshore >= COASTAL_ONSHORE_VU) \
        & (supply >= COASTAL_SUPPLY)
    if open_ground is not None:
        belt &= np.asarray(open_ground, dtype=bool)[r, c]
    drift = np.where(belt, np.degrees(np.arctan2(east, north)) % 360.0, NO_DRIFT)

    def on_map(values, elsewhere):
        out = np.full(shape, elsewhere, dtype=values.dtype)
        out[r, c] = values
        return out
    return {"belt": on_map(belt, False), "drift_deg": on_map(drift, NO_DRIFT),
            "supply": on_map(supply, 0.0), "onshore_vu": on_map(onshore, 0.0), "shore": shore}


def build_dune_fields(grid, *, land, elevation, aridity, canopy, biome_id,
                      season_winds, season_weights=None, is_river=None,
                      channel_regime=None, salt_pan=None, lake=None,
                      lake_regime=None, lithology_id=None, surface_cover=None,
                      ice_fraction=None, temp_warmest=None,
                      drainage_km2=None, season_temperatures=None) -> Dict[str, Any]:
    """Every dune field on the world, its type, drift, sand and dune height,
    the coastal dune belts, and a summary."""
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

    # Which way the sand goes over dry ground is read from the winds it
    # feels as the weather wanders; how much moves stays its own.
    cells = np.flatnonzero(dry)
    # The ground checkpoint carries sparse readings between spawned jobs.
    # Bound extra data to 50k × (5 drift + 5 rose + 16 sectors) doubles.
    keep = {} if cells.size <= 50_000 else None
    wander = wandered_regime(grid, season_winds, land, cells, season_weights,
                             season_temperatures, readings=_WANDER_READINGS, keep=keep)
    for key in ("east", "north", "ratio", "bearing_deg"):
        regime[key] = np.asarray(regime[key], dtype=float).copy()
        regime[key].flat[cells] = wander[key]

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

    # The type from the sand rose of each field cell.
    inside = np.flatnonzero(field)
    modes = np.zeros(shape, dtype=np.int8)
    angle = np.zeros(shape)
    if inside.size:
        rose = wandered_regime(grid, season_winds, land, inside, season_weights,
                               season_temperatures, rose=True, readings=_WANDER_READINGS, keep=keep)["rose"]
        count, between = rose_modes(rose)
        modes.flat[inside] = np.minimum(count, 127)
        angle.flat[inside] = between
    types = np.where(field, classify(modes, angle, regime["ratio"], supply, vegetated),
                     0).astype(np.int8)
    drift = np.where(field, regime["bearing_deg"], NO_DRIFT)
    thickness = np.where(field, sand_thickness(supply)
                         * slackening(grid, regime["east"], regime["north"]), 0.0)
    # The dunes have run downwind since they formed, onto ground that can hold them.
    hold = dry & ~wet & (relief < ERG_RELIEF_M) & (mobility >= CREST_MOBILITY)
    types, drift, thickness = migrate(grid, types, drift, thickness, regime["east"],
                                      regime["north"], hold)
    field = types > 0

    coast = coastal_dune_belts(
        grid, land=land, elevation=elevation, season_winds=season_winds,
        season_weights=season_weights, season_temperatures=season_temperatures,
        open_ground=~frozen & ~wet & ~field, is_river=is_river,
        drainage_km2=drainage_km2, lithology_id=lithology_id, surface_cover=surface_cover)
    belt = coast["belt"]
    types[belt] = COASTAL
    drift = np.where(belt, coast["drift_deg"], drift).astype(np.float32)
    # A bearing that rounds up to 360 in float32 is north.
    drift[drift >= 360.0] = 0.0
    thickness = np.where(belt, sand_thickness(coast["supply"], COASTAL_SUPPLY,
                                              COASTAL_THIN_SAND_M, COASTAL_DEEP_SAND_M),
                         thickness).astype(np.float32)
    height = dune_height(types, thickness).astype(np.float32)
    return {"_wander": keep or {}, "dune_type_id": types, "dune_drift_deg": drift,
            "dune_sand_thickness_m": thickness, "dune_height_m": height,
            "drift_potential_vu": regime["dp"].astype(np.float32),
            "drift_ratio": regime["ratio"].astype(np.float32),
            "wind_modes": modes, "wind_mode_angle_deg": angle.astype(np.float32),
            "sand_supply": supply.astype(np.float32),
            "coastal_onshore_vu": coast["onshore_vu"].astype(np.float32),
            "mobility": mobility.astype(np.float32),
            "report": summarise(grid, land, aridity, types, drift, regime, height=height,
                                shore=coast["shore"] & ~frozen)}


def in_sand_sea(types: np.ndarray) -> np.ndarray:
    """Cells under a dune field (a sand sea), as against a coastal dune belt."""
    types = np.asarray(types)
    return (types > 0) & (types != COASTAL)


def cover_sand(surface_cover: np.ndarray, types: np.ndarray) -> np.ndarray:
    """The surficial cover with sand deposits laid over every sand sea; a
    coastal dune belt is too narrow to be the cell's cover."""
    from .lithology import COVERS
    cover = np.asarray(surface_cover).copy()
    cover[in_sand_sea(types)] = COVERS.index("Sand deposits")
    return cover


def summarise(grid, land, aridity, types, drift, regime=None, height=None,
              shore=None) -> Dict[str, Any]:
    """Area, share of the desert, the type mix and dune heights, and the
    coastal dune belts' share of the unfrozen sea shore, for the world summary."""
    area = np.asarray(grid.cell_area_km2, dtype=float)
    types = np.asarray(types)
    desert = np.asarray(land, bool) & (np.asarray(aridity, dtype=float) < DESERT_ARIDITY)
    erg = in_sand_sea(types)
    erg_km2 = float(area[erg].sum())
    mix = {}
    for index, (key, _label, _colour) in enumerate(DUNE_TYPES[1:], 1):
        km2 = float(area[types == index].sum())
        if km2 > 0 and index != COASTAL:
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
    if height is not None:
        heights = {}
        for index, (key, _label, _colour) in enumerate(DUNE_TYPES[1:], 1):
            here = types == index
            if here.any():
                heights[key] = round(float(np.median(np.asarray(height)[here])), 1)
        if heights:
            report["median_dune_height_m"] = heights
    belts = types == COASTAL
    report["coastal_dune_cells"] = int(belts.sum())
    if shore is not None and np.asarray(shore).any():
        report["coastal_dune_share_of_shore"] = round(
            float((belts & np.asarray(shore, bool)).sum()) / float(np.asarray(shore, bool).sum()), 4)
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


def _height_words(height_m: Optional[float]) -> str:
    """' Its dunes stand about 40 m high.' or '' without a height."""
    if height_m is None or not math.isfinite(float(height_m)) or float(height_m) <= 0.0:
        return ""
    height = float(height_m)
    rounded = int(round(height, -1)) if height >= 20.0 else max(1, int(round(height)))
    return f" Its dunes stand about {rounded:,} m high."


def describe(type_id: int, drift_deg: float,
             height_m: Optional[float] = None) -> Optional[Dict[str, Any]]:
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
    elif key == "coastal":
        text = (f"A belt of coastal dunes along the shore, a few kilometres wide, the beach's "
                f"sand blown inland toward the {toward} by onshore winds.")
    else:
        text = ("A sand sea of star dunes, great pyramids of sand raised by winds "
                "from many quarters.")
    text += _height_words(height_m)
    reading = {"type": key, "label": label, "drift_deg": round(float(drift_deg), 1),
               "drift_toward": compass16(drift_deg),
               "crest_axis": axis_words(crest) if crest is not None else None,
               "text": text}
    if _height_words(height_m):
        reading["height_m"] = round(float(height_m), 1)
    return reading


def field_summary(types: np.ndarray, drift: np.ndarray, mask: np.ndarray,
                  area: np.ndarray, height: Optional[np.ndarray] = None) -> Optional[Dict[str, Any]]:
    """The sand sea inside ``mask``: its share, dominant type, trend and,
    with ``height``, the dominant dunes' typical height. Coastal dune belts
    are a feature of the shore, not part of a sand sea."""
    mask = np.asarray(mask, dtype=bool)
    total = float(area[mask].sum())
    erg = mask & in_sand_sea(types)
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
    typical = (float(np.median(np.asarray(height, dtype=float)[chosen]))
               if height is not None else None)
    reading = describe(dominant, mean, typical)
    summary = {"share": round(float(weights.sum()) / total, 3),
               "km2": round(float(weights.sum()), 0),
               "dominant": DUNE_TYPES[dominant][0],
               "types": {DUNE_TYPES[kind][0]: round(km2 / float(weights.sum()), 3)
                         for kind, km2 in sorted(by_type.items())},
               "drift_deg": round(mean, 1),
               "crest_axis": reading["crest_axis"] if reading else None,
               "text": reading["text"] if reading else None}
    if reading and "height_m" in reading:
        summary["height_m"] = reading["height_m"]
    return summary
