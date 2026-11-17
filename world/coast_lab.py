"""The Coast Lab: what the sea did to a world's coasts, and what it would do.

A tester asked for "an erosion preview that shows more of a depth visual of
the changing coasts". Four steps shape a coast in CartoVox, and each saves
what it did to every cell:

* the waves' wear (world/coastal_erosion.py) as ``coastal_wear_m``: metres,
  negative where a soft coast was cut back to a platform, positive where a
  hard one was raised into a cliff;
* the outlet glaciers' fjords (world/glaciation.py) as ``fjord_density``, 1
  where a trough was cut below the sea, with the cut itself in
  ``glacial_erosion_m``;
* the drowned valleys and estuaries of the last rise of the sea as
  ``coastal_form_m``, the same sign convention as the wear;
* built barriers, lagoons, spits and atolls as ``coastal_deposit_m``.

**What happened** is read from those fields and is exact: the ground before
the sea shaped it is the saved ground minus the saved changes, so its
shoreline is the coast the plates and the ice left, cell for cell. A world
built before one of the fields was saved says so instead of guessing.

**Try settings** runs the same wear on that earlier ground again, at another
strength, and scales the saved fjord troughs to another depth. It is an
approximation and says why: it starts from the finished ground (the rivers
and the author's sculpting have already moved it), the ice is not re-run (a
deeper fjord is the same trough cut further), and a coarser try grid cuts in
coarser steps. On a disc world a try runs again on the disc's own map, its
finer ground and coast (:func:`disc_saved`), measured as the map is and
drawn in the depth view. Nothing is written; applying a try is the Erosion
Lab's accept, a whole rebuild with a restore point.

The sea-level slider lowers the sea from 0 to -120 m, the fall of a glacial
maximum, with the monotonic rule of world/sea_level_scenario.py: a lower sea
only exposes water, and nothing downstream is re-simulated.
"""
from __future__ import annotations

from collections import OrderedDict
import dataclasses
import math
import os
import threading
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

SCHEMA_VERSION = 1

#: Depth contours drawn over the sea, metres below the (chosen) sea level.
CONTOURS_M = (20, 50, 120, 200)
#: The sea-level slider: down to a glacial maximum's lowstand.
SEA_LEVEL_MIN_M = -120.0
SEA_LEVEL_MAX_M = 0.0
SEA_LEVEL_STEP_M = 5.0

#: Grids a try runs on, as divisions of the world's own. The wear cuts at
#: most one cell a pass, so it needs the world's own scale: the Erosion
#: Lab's eightfold reduction would leave a Quick world 426 km a cell, and a
#: soft cape that retreats 80 km would not lose one.
TRY_DIVISORS = (1, 2, 4)
#: The default try grid is the finest of TRY_DIVISORS at most this wide.
TRY_DEFAULT_COLUMNS = 720

#: The settings a try changes, with the config field each one is.
CONTROLS: Tuple[Dict[str, Any], ...] = (
    {"id": "wear", "field": "coastal_erosion", "min": 0.0, "max": 2.0,
     "step": 0.05},
    {"id": "fjord_depth", "field": "glacial_fjord_depth_m", "min": 0.0,
     "max": 1300.0, "step": 50.0, "unit": "m"},
)
CONTROL_IDS = tuple(control["id"] for control in CONTROLS)

#: The depth view's widest image, pixels.
MAX_IMAGE_WIDTH = 1600

# Landform classes on the after-ground, in the order they claim a cell.
LANDFORMS: Tuple[Tuple[str, Tuple[int, int, int]], ...] = (
    ("fjord", (16, 88, 104)),
    ("ria", (188, 72, 140)),
    ("lagoon", (84, 182, 176)),
    ("barrier", (226, 196, 112)),
    ("platform", (232, 150, 86)),
    ("cliff", (178, 64, 52)),
    ("fjord_coast", (96, 84, 164)),
    ("cape", (120, 96, 62)),
    ("bay", (78, 140, 84)),
)
LANDFORM_IDS = tuple(name for name, _rgb in LANDFORMS)
OVERLAYS = ("none", "change", "landforms")

#: Warm for ground the sea took, cool for ground it gave (the Erosion Lab's).
_REMOVE = np.array([232, 118, 74], dtype=float)
_ADD = np.array([96, 156, 214], dtype=float)

# Sea depth colour stops, metres below the sea. Land takes the relief
# map's own ramp, dry ground below the sea in its band (world/render.py).
_SEA_STOPS = ((0.0, (196, 230, 238)), (20.0, (164, 211, 229)),
              (50.0, (126, 186, 217)), (120.0, (88, 152, 201)),
              (200.0, (62, 120, 180)), (1000.0, (38, 82, 142)),
              (4000.0, (22, 46, 98)))
_CONTOUR_INK = np.array([34, 64, 104], dtype=float)
_SHORE_INK = np.array([24, 26, 30], dtype=float)
_BEFORE_INK = np.array([250, 244, 226], dtype=float)
_LAKE = np.array([150, 196, 214], dtype=float)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _saved_config(world_dir: str):
    from .config import load_saved_config
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _migration = load_saved_config(saved)
    return cfg


def world_settings(cfg) -> Dict[str, float]:
    """The world's own value of every control."""
    return {control["id"]: float(getattr(cfg, control["field"], 0.0) or 0.0)
            for control in CONTROLS}


def clean_settings(settings: Optional[Mapping[str, Any]],
                   defaults: Mapping[str, float]) -> Dict[str, float]:
    """Bound every control, the world's own value where none is given."""
    given = settings or {}
    out: Dict[str, float] = {}
    for control in CONTROLS:
        raw = given.get(control["id"], defaults[control["id"]])
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = float(defaults[control["id"]])
        if not math.isfinite(value):
            value = float(defaults[control["id"]])
        value = max(float(control["min"]), min(float(control["max"]), value))
        step = float(control["step"])
        out[control["id"]] = round(round(value / step) * step, 4)
    return out


def clean_sea_level(value: Any) -> float:
    try:
        level = float(value)
    except (TypeError, ValueError):
        level = 0.0
    if not math.isfinite(level):
        level = 0.0
    level = max(SEA_LEVEL_MIN_M, min(SEA_LEVEL_MAX_M, level))
    return round(level / SEA_LEVEL_STEP_M) * SEA_LEVEL_STEP_M + 0.0


def default_divisor(columns: int) -> int:
    for divisor in TRY_DIVISORS:
        if columns % divisor == 0 and columns // divisor <= TRY_DEFAULT_COLUMNS:
            return divisor
    return TRY_DIVISORS[-1]


def clean_divisor(value: Any, columns: int, rows: int) -> int:
    try:
        divisor = int(value)
    except (TypeError, ValueError):
        return default_divisor(columns)
    if divisor not in TRY_DIVISORS or columns % divisor or rows % divisor:
        return default_divisor(columns)
    return divisor


# ---------------------------------------------------------------------------
# A coast, before and after
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class Coast:
    """One coast on one grid: the ground before the sea shaped it, and after."""

    grid: Any
    before: np.ndarray
    after: np.ndarray
    before_land: np.ndarray
    after_land: np.ndarray
    wear: np.ndarray
    form: np.ndarray
    carved: np.ndarray
    fjord_density: np.ndarray
    tide: Optional[np.ndarray]
    #: Lakes: land in the mask, drawn as still water, never as sea.
    lake: Optional[np.ndarray] = None
    divisor: int = 1
    report: Optional[Dict[str, Any]] = None
    deposit: Optional[np.ndarray] = None
    deposit_kind: Optional[np.ndarray] = None

    @property
    def km_per_cell(self) -> float:
        return math.pi * float(self.grid.radius_km) / self.grid.h

    @property
    def change(self) -> np.ndarray:
        return self.after - self.before


@dataclasses.dataclass
class Saved:
    """A saved world's coast and what each coastal step saved of it."""

    world_dir: str
    cfg: Any
    coast: Coast
    sources: List[Dict[str, Any]]
    trough: Optional[np.ndarray]
    held: np.ndarray
    rock_inputs: Dict[str, np.ndarray]
    geosites: List[Dict[str, Any]]

    @property
    def exact(self) -> bool:
        return all(source["state"] != "missing" for source in self.sources)


_CACHE: "OrderedDict[tuple, Any]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_SIZE = 6


def _cached(key, build):
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    value = build()
    with _CACHE_LOCK:
        _CACHE[key] = value
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return value


def _data_path(world_dir: str) -> str:
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("world_data.npz is required for the Coast Lab")
    return path


def _stamp(world_dir: str) -> tuple:
    stat = os.stat(_data_path(world_dir))
    config = os.path.join(world_dir, "world_config.json")
    config_stamp = os.stat(config).st_mtime_ns if os.path.isfile(config) else 0
    return (os.path.abspath(world_dir), stat.st_mtime_ns, stat.st_size, config_stamp)


def _touching8(grid, mask: np.ndarray) -> np.ndarray:
    return grid.neighbors8(np.asarray(mask, dtype=np.int8)).max(axis=0) > 0


#: The generator epoch from which every build ran the drowned-valley step
#: (world/coastal_forms.py, world/build_stamp.py).
FORMS_EPOCH = 71
DEPOSITS_EPOCH = 72


def _source(source_id: str, state: str) -> Dict[str, Any]:
    return {"id": source_id, "state": state}


def load(world_dir: str) -> Saved:
    """The saved world's coast, read once per saved archive."""
    return _cached(("saved",) + _stamp(world_dir), lambda: _load(world_dir))


def _load(world_dir: str) -> Saved:
    from .sphere import Grid

    cfg = _saved_config(world_dir)
    from .build_stamp import epoch_of
    from .manifest import read_json
    made = epoch_of(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    with np.load(_data_path(world_dir), allow_pickle=False) as data:
        files = set(data.files)

        def field(name, dtype=np.float64):
            return np.asarray(data[name], dtype=dtype) if name in files else None

        after = field("elevation")
        land = field("land", bool)
        wear = field("coastal_wear_m")
        form = field("coastal_form_m")
        deposit = field("coastal_deposit_m")
        deposit_kind = field("coastal_deposit_kind", np.uint8)
        density = field("fjord_density")
        glacial_cut = field("glacial_erosion_m")
        tide = field("coastal_tidal_range_m")
        lake = field("lake", bool)
        btype = field("boundary_type", np.int16)
        intensity = field("boundary_intensity")
        igneous = field("igneous_province_intensity")
    if after is None:
        raise ValueError("this world saved no elevation")
    shape = after.shape
    if land is None or land.shape != shape:
        land = after > 0.0
    grid = Grid(shape[1], shape[0], float(getattr(cfg, "radius_km", 6100.0)))

    def same(array):
        return array is not None and array.shape == shape

    sources = []
    strength = float(getattr(cfg, "coastal_erosion", 0.0) or 0.0)
    sources.append(_source("wear", "saved" if same(wear)
                           else "off" if strength <= 0.0 else "missing"))
    depth = float(getattr(cfg, "glacial_fjord_depth_m", 0.0) or 0.0)
    glaciated = (bool(getattr(cfg, "glaciation_enabled", True))
                 and float(getattr(cfg, "glacial_history_strength", 1.0) or 0.0) > 0.0)
    sources.append(_source("fjords", "saved" if same(density)
                           else "off" if depth <= 0.0 or not glaciated else "missing"))
    # The drowned valleys follow the glacial history's lowstand: none without
    # it. The step saves its ground only when it drowned something, so a world
    # made since it existed (FORMS_EPOCH) and saving none had none to drown.
    sources.append(_source("forms", "saved" if same(form)
                           else "off" if not glaciated
                           else "saved" if made >= FORMS_EPOCH else "missing"))
    sources.append(_source("deposits", "saved" if same(deposit)
                           else "off" if float(getattr(cfg, "coastal_deposition", 1.0) or 0.0) <= 0.0
                           else "saved" if made >= DEPOSITS_EPOCH else "missing"))

    zero = np.zeros(shape, dtype=np.float64)
    # A centimetre is float rounding, not a step's work.
    wear = np.where(np.abs(wear) < 0.01, 0.0, wear) if same(wear) else zero
    form = np.where(np.abs(form) < 0.01, 0.0, form) if same(form) else zero
    # The deposit field includes float32 rounding; keep every saved metre
    # so reversing it recovers the earlier ground, including shallow lagoons.
    deposit = deposit if same(deposit) else zero
    density = density if same(density) else zero
    carved = (density >= 1.0) & ~land
    fjord_cut = np.where(carved & same(glacial_cut),
                         glacial_cut if same(glacial_cut) else zero, 0.0)
    before = after - deposit - wear - form + fjord_cut
    before_land = _land_before(grid, land, before, wear, form, carved, deposit)

    coast = Coast(grid=grid, before=before, after=after, before_land=before_land,
                  after_land=land.copy(), wear=wear, form=form, carved=carved,
                  fjord_density=density, tide=tide if same(tide) else None,
                  lake=(lake & land) if same(lake) else None,
                  deposit=deposit, deposit_kind=deposit_kind if same(deposit_kind) else None)
    trough = _saved_trough(grid, coast, depth) if sources[1]["state"] == "saved" else None
    rock = {"btype": btype if same(btype) else np.zeros(shape, dtype=np.int16),
            "b_intensity": intensity if same(intensity) else zero,
            "igneous": igneous if same(igneous) else zero}
    return Saved(world_dir=world_dir, cfg=cfg, coast=coast, sources=sources,
                 trough=trough, held=_held(world_dir, cfg, shape),
                 rock_inputs=rock, geosites=_coastal_sites(world_dir))


def _land_before(grid, land, before, wear, form, carved, deposit=None) -> np.ndarray:
    """The coast before the sea shaped it, from what each step saved.

    The waves cut only land and raise only land (a cliff never moves the
    shore), and a fjord is cut only into land, so a cell they cut was land
    and a cliff keeps the saved coast: no height threshold is involved, and
    later steps that moved the ground (rivers, the author's sculpting) do
    not blur it. A hollow below the datum is land while the sea cannot reach
    it (world/sea_basins.py), so a basin a cut opened to the sea was land
    too: the sea's reach over the earlier ground says which. The drowned
    valleys and built shores are judged by their ground before the step.
    """
    from .sea_basins import land_mask

    out = np.asarray(land, dtype=bool).copy()
    out[(wear < 0.0) | carved] = True
    if (wear < 0.0).any() or carved.any():
        out |= ~land & (before <= 0.0) & land_mask(grid, before)
    formed = form != 0.0
    if deposit is not None:
        formed |= deposit != 0.0
    out[formed] = before[formed] > 0.0
    return out


def _land_after(grid, before_land, after, wear, form, carved, deposit=None) -> np.ndarray:
    """A tried coast: land the waves cut below the sea, the fjords, and a
    hollow a cut opened to the sea, are sea."""
    from .sea_basins import land_mask

    out = np.asarray(before_land, dtype=bool) & ~((wear < 0.0) & (after <= 0.0)) & ~carved
    if (wear < 0.0).any() or carved.any():
        out &= ~((after <= 0.0) & ~land_mask(grid, after))
    formed = form != 0.0
    if deposit is not None:
        formed |= deposit != 0.0
    out[formed] = after[formed] > 0.0
    return out


def _held(world_dir: str, cfg, shape) -> np.ndarray:
    """Ground the sea may not touch: an imported or drawn map's whole coast
    (world/coastal_erosion.held_ground) and the author's kept areas."""
    if getattr(cfg, "terrain_heightmap_path", None):
        return np.ones(shape, dtype=bool)
    held = np.zeros(shape, dtype=bool)
    snapshot = os.path.join(world_dir, "terrain_preservation.npz")
    if os.path.isfile(snapshot):
        try:
            with np.load(snapshot, allow_pickle=False) as saved:
                mask = np.asarray(saved["mask"], dtype=bool)
            if mask.shape == shape:
                held |= mask
        except (OSError, KeyError, ValueError):
            pass
    return held


def _coastal_sites(world_dir: str) -> List[Dict[str, Any]]:
    try:
        from .geosites import world_geosites
        sites = world_geosites(world_dir, write_cache=False).get("sites") or []
    except Exception:  # noqa: BLE001 - the lab reads without geosites
        return []
    return [site for site in sites if site.get("family") == "coast"]


def _saved_trough(grid, coast: Coast, depth_m: float) -> Optional[np.ndarray]:
    """How far below the datum the saved troughs were cut, cell by cell.

    world/glaciation.py saves ``fjord_density`` as the trough's depth over
    its notch depth, held at 1, and floors a carved cell at the trough (its
    mouth at the sill's share of it). So a trough is known exactly where it
    stayed shallower than the notch and from the floor where it was carved;
    a deep trough the grid kept as land is known only to reach the notch.
    """
    from .glaciation import FJORD_NOTCH_M, FJORD_SILL_SHARE
    if depth_m <= 0.0 or not coast.fjord_density.any():
        return None
    trough = np.clip(coast.fjord_density, 0.0, 1.0) * FJORD_NOTCH_M
    carved = coast.carved
    if carved.any():
        sea_before = ~(coast.after_land | carved)
        at_sea = carved & _touching8(grid, sea_before)
        mouth = at_sea & _touching8(grid, carved & ~at_sea)
        floor = np.maximum(-coast.after, 0.0)
        carved_trough = np.where(mouth, floor / FJORD_SILL_SHARE, floor)
        trough = np.where(carved, np.maximum(carved_trough, FJORD_NOTCH_M), trough)
    return trough


# ---------------------------------------------------------------------------
# Trying other settings
# ---------------------------------------------------------------------------

def _coarse(field: np.ndarray, divisor: int, how: str = "mean") -> np.ndarray:
    if divisor == 1:
        return field
    h, w = field.shape
    blocks = field.reshape(h // divisor, divisor, w // divisor, divisor)
    return blocks.max(axis=(1, 3)) if how == "max" else blocks.mean(axis=(1, 3))


def try_coast(world_dir: str, settings: Optional[Mapping[str, Any]] = None,
              divisor: Any = None) -> Coast:
    """The coast at the tried settings, on the try grid. Writes nothing."""
    saved = load(world_dir)
    h, w = saved.coast.after.shape
    cleaned = clean_settings(settings, world_settings(saved.cfg))
    chosen = clean_divisor(divisor, w, h)
    key = ("try",) + _stamp(world_dir) + (tuple(sorted(cleaned.items())), chosen)
    return _cached(key, lambda: _try(saved, cleaned, chosen))


def _try(saved: Saved, settings: Mapping[str, float], divisor: int) -> Coast:
    from .coastal_erosion import erode
    from .sea_basins import land_mask
    from .sphere import Grid, jump_flood_distance

    base_coast = saved.coast
    if divisor == 1:
        grid = base_coast.grid
        before = base_coast.before.copy()
        before_land = base_coast.before_land.copy()
    else:
        grid = Grid(base_coast.grid.w // divisor, base_coast.grid.h // divisor,
                    float(base_coast.grid.radius_km))
        before = _coarse(base_coast.before, divisor)
        before_land = land_mask(grid, before)
    convergent = np.isin(saved.rock_inputs["btype"], (1, 2, 3))
    btype = _coarse(np.where(convergent, saved.rock_inputs["btype"], 0), divisor, "max")
    intensity = _coarse(np.where(convergent, saved.rock_inputs["b_intensity"], 0.0),
                        divisor, "max")
    held = _coarse(saved.held.astype(float), divisor, "max") > 0.0
    form = _coarse(base_coast.form, divisor)
    deposit = (_coarse(base_coast.deposit, divisor) if base_coast.deposit is not None
               else np.zeros_like(before))

    ground = before.copy()
    report: Dict[str, Any] = {"wear": None, "fjords": None, "held_everywhere": False}
    if settings["wear"] > 0.0:
        if held[before_land].all():
            report["held_everywhere"] = True
        else:
            # What the tectonics knew, from what the world saved of it: the
            # active margins are measured again from the saved boundaries.
            active = np.isin(btype, (2, 3))
            margin = (jump_flood_distance(grid, active)[0] if active.any()
                      else np.full(btype.shape, grid.radius_km * np.pi))
            tec = SimpleNamespace(
                btype=btype, b_intensity=intensity, active_margin_km=margin,
                igneous_province_intensity=_coarse(saved.rock_inputs["igneous"], divisor))
            cfg = dataclasses.replace(saved.cfg, coastal_erosion=float(settings["wear"]))
            worn, wear_report = erode(cfg, grid, ground, tec, held if held.any() else None)
            ground = np.asarray(worn, dtype=np.float64)
            report["wear"] = {key: wear_report.get(key) for key in (
                "passes", "cells_eroded", "km2_lost", "cliff_cells",
                "tallest_cliff_raise_m")}
    wear = ground - before
    carved = np.zeros(ground.shape, dtype=bool)
    if saved.trough is not None:
        saved_depth = float(getattr(saved.cfg, "glacial_fjord_depth_m", 0.0) or 0.0)
        trough = _coarse(saved.trough, divisor) * (settings["fjord_depth"] / saved_depth)
        land_now = _land_after(grid, before_land, ground, wear, np.zeros_like(ground), carved)
        carved = _cut_fjords(grid, ground, land_now, trough, held)
        if carved.any():
            from .glaciation import FJORD_SILL_MIN_M, FJORD_SILL_SHARE
            sea = ~land_now
            at_sea = carved & _touching8(grid, sea)
            mouth = at_sea & _touching8(grid, carved & ~at_sea)
            floor = -np.where(mouth, np.maximum(FJORD_SILL_SHARE * trough,
                                                FJORD_SILL_MIN_M), trough)
            ground = np.where(carved, np.minimum(ground, floor), ground)
        report["fjords"] = {"cells": int(carved.sum())}
    # Like drowned valleys, saved deposition stays fixed in this approximation;
    # only a whole rebuild can simulate its response to the tried coast.
    after = ground + form + deposit
    after_land = _land_after(grid, before_land, after, wear, form, carved, deposit)
    if divisor == 1:
        density = base_coast.fjord_density
    else:
        density = _coarse(base_coast.fjord_density, divisor)
    return Coast(grid=grid, before=before, after=after, before_land=before_land,
                 after_land=after_land, wear=wear, form=form, carved=carved,
                 fjord_density=np.where(carved, 1.0, np.minimum(density, 0.999)),
                 tide=None, divisor=divisor, report=report, deposit=deposit,
                 deposit_kind=base_coast.deposit_kind if divisor == 1 else None,
                 lake=(None if base_coast.lake is None else
                       _coarse(base_coast.lake.astype(float), divisor) >= 0.5))


def _cut_fjords(grid, ground, land, trough, held) -> np.ndarray:
    """The troughs deep enough to drown a cell, by world/glaciation.py's rules:
    between walls, through their own cells to the ocean, never beside a
    hollow, never splitting or drowning a landmass."""
    from .glaciation import FJORD_NOTCH_M, Glaciation
    from .sea_basins import water_components

    candidate = land & ~held & (ground > 0.0) & (trough >= FJORD_NOTCH_M)
    hollow = land & (ground <= 0.0)
    if hollow.any():
        candidate &= ~_touching8(grid, hollow)
    flanks = grid.neighbors8((land & ~candidate).astype(np.int8)) > 0
    candidate &= np.any(flanks[:4] & flanks[4:], axis=0)
    if not candidate.any():
        return candidate
    sea = ~land
    labels, _ = water_components(grid, sea | candidate)
    carved = candidate & np.isin(labels, np.unique(labels[sea]))
    if not carved.any():
        return carved
    return Glaciation._keep_landmasses_whole(SimpleNamespace(g=grid, land=land), carved)


# ---------------------------------------------------------------------------
# Reading a coast
# ---------------------------------------------------------------------------

def landform_map(coast: Coast, sites: Optional[List[Dict[str, Any]]] = None) -> np.ndarray:
    """Each cell's landform: an index into :data:`LANDFORMS`, or -1."""
    from .coast_metrics import capes_and_bays, shore_cells

    grid = coast.grid
    land = coast.after_land
    out = np.full(land.shape, -1, dtype=np.int16)
    claims: Dict[str, np.ndarray] = {
        "fjord": coast.carved,
        "ria": (coast.form < 0.0),
        "barrier": (coast.form > 0.0) & land,
        "platform": (coast.wear < 0.0) & ~land,
        "cliff": (coast.wear > 0.0) & land,
        "fjord_coast": shore_cells(land) & (coast.fjord_density >= 0.5) & ~coast.carved,
    }
    cape, bay = capes_and_bays(grid, land)
    claims["cape"], claims["bay"] = cape, bay
    lagoon = (coast.deposit_kind == 2 if coast.deposit_kind is not None
              else np.zeros(land.shape, dtype=bool))
    if coast.deposit_kind is not None:
        claims["barrier"] |= (coast.deposit_kind == 1) & land
    for site in sites or ():
        kind = site.get("kind")
        if kind not in ("lagoon", "barrier"):
            continue
        row = int(np.clip(math.floor((90.0 - float(site.get("lat", 0.0))) / 180.0 * grid.h),
                          0, grid.h - 1))
        col = int(math.floor((float(site.get("lon", 0.0)) + 180.0) / 360.0 * grid.w)) % grid.w
        (lagoon if kind == "lagoon" else claims["barrier"])[row, col] = True
    claims["lagoon"] = lagoon
    for index, (name, _rgb) in reversed(list(enumerate(LANDFORMS))):
        out[claims[name]] = index
    return out


def _disc_cells(world_dir: str, grid) -> Optional[np.ndarray]:
    """A disc world's globe cells inside its rim; None on a globe."""
    from .disc_worlds import disc_of
    disc = disc_of(world_dir)
    if disc is None:
        return None
    colatitude = 90.0 - np.asarray(grid.lat2d_deg, dtype=np.float64)
    return colatitude <= float(disc["rim_deg"])


def counts(coast: Coast, within: Optional[np.ndarray] = None) -> Dict[str, Dict[str, Any]]:
    """The measures of the coast before and after, side by side; land as a
    share of the cells ``within`` (a disc's) where they are given."""
    from .coast_metrics import measure
    grid = coast.grid
    area = np.asarray(grid.cell_area_km2, dtype=np.float64)
    before = measure(grid, coast.before_land, within)
    after = measure(grid, coast.after_land, within)
    before["fjord_cells"] = 0
    after["fjord_cells"] = int(coast.carved.sum())
    taken = coast.before_land & ~coast.after_land
    given = coast.after_land & ~coast.before_land
    change = {
        "cells_cut": int(((coast.wear < 0.0) & coast.before_land).sum()),
        "land_taken_km2": round(float(area[taken].sum()), 0),
        "land_given_km2": round(float(area[given].sum()), 0),
        "cliff_cells": int((coast.wear > 0.0).sum()),
        "tallest_cliff_m": round(float(max(coast.wear.max(), 0.0)), 1),
        "deepest_cut_m": round(float(-min(coast.wear.min(), 0.0)), 1),
        "fjord_cells": int(coast.carved.sum()),
        "fjord_area_km2": round(float(area[coast.carved].sum()), 0),
        "deepest_fjord_m": round(float(-coast.after[coast.carved].min())
                                 if coast.carved.any() else 0.0, 1),
        "form_cells": int((coast.form != 0.0).sum()),
    }
    return {"before": before, "after": after, "change": change}


def disc_counts(world_dir: str) -> Optional[Dict[str, Any]]:
    """A disc world's coast as built, measured on the disc's own map
    (world/disc_worlds.py ``disc_map``) inside its rim: finer than its
    globe's, so its shore is longer and more ragged than the globe's
    columns beside it. None on a globe, or before the disc's map is built.
    Its fjords are the globe's, cut below its sea before the map is drawn."""
    from .coast_metrics import PlaneGrid, measure
    from .disc_worlds import disc_map
    plane = disc_map(world_dir, ("land",))
    if plane is None:
        return None
    land = np.asarray(plane["fields"]["land"], dtype=bool) & plane["inside"]
    grid = PlaneGrid(land.shape, plane["cell_km"])
    measured = measure(grid, land, plane["inside"])
    measured["fjord_cells"] = None
    return {"counts": measured, "km_per_cell": round(plane["cell_km"], 2),
            "level": plane["level"]}


#: The finest globe grid a disc's try runs on, in columns: the wear's passes
#: take a few seconds there.
DISC_TRY_COLUMNS = 1440


def _upsampled(field: np.ndarray, factor: int, how: str = "linear") -> np.ndarray:
    """A globe field on a grid ``factor`` times finer each way: measures
    read between cell centres, classes and masks from their own cell."""
    import cv2
    h, w = field.shape
    if how == "nearest":
        return np.repeat(np.repeat(field, factor, axis=0), factor, axis=1)
    out = cv2.resize(np.asarray(field, dtype=np.float32), (w * factor, h * factor),
                     interpolation=cv2.INTER_LINEAR)
    return out.astype(np.float64)


def _on_plane(plane: Mapping[str, Any], field: np.ndarray, grid, nearest: bool = False):
    """The disc map's ``field`` read at each globe cell of ``grid`` inside
    the rim (world/disc_worlds.py ``plane_km``), and where that is."""
    import cv2
    from .disc_worlds import plane_km
    cell = float(plane["cell_km"])
    left = float(plane["x_km"][0]) - 0.5 * cell
    top = float(plane["y_km"][0]) + 0.5 * cell
    x, y = plane_km(plane["disc"], grid.lat2d_deg, grid.lon2d_deg)
    col = ((x - left) / cell - 0.5).astype(np.float32)
    row = ((top - y) / cell - 0.5).astype(np.float32)
    sampled = cv2.remap(np.asarray(field, dtype=np.float32), col, row,
                        cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE)
    return sampled, np.hypot(x, y) <= float(plane["disc"]["rim_km"])


def disc_saved(saved: Saved, plane: Mapping[str, Any]) -> Optional[Saved]:
    """The saved coast of a disc world on a globe grid about as fine as the
    disc's own map, with the map's own ground and coast inside the rim, so
    a try wears the coast the disc shows, not its globe's coarser one.

    The grid is a whole multiple of the globe's (at most DISC_TRY_COLUMNS
    across). What each coastal step did is the globe's, read between its
    cells (the map was drawn from the ground those steps left), so the
    ground before the sea is the map's ground less that change; the plates'
    margins, the held ground and the fjord troughs are the globe's cells.
    None when the disc's map is no finer than its globe."""
    from .sphere import Grid
    base = saved.coast
    h, w = base.after.shape
    factor = int(min(round(base.km_per_cell / float(plane["cell_km"])), DISC_TRY_COLUMNS // w))
    if factor < 2:
        return None
    grid = Grid(w * factor, h * factor, float(base.grid.radius_km))
    fine_ground, inside = _on_plane(plane, plane["fields"]["elevation"], grid)
    fine_land, _inside = _on_plane(plane, plane["fields"]["land"], grid, nearest=True)
    after = np.where(inside, fine_ground, _upsampled(base.after, factor))
    land = np.where(inside, fine_land > 0.5, _upsampled(base.after_land, factor, "nearest"))
    from .sea_basins import land_mask
    wear = _upsampled(base.wear, factor)
    form = _upsampled(base.form, factor)
    deposit = _upsampled(base.deposit if base.deposit is not None else np.zeros_like(base.after),
                         factor)
    carved = _upsampled(base.carved, factor, "nearest") & ~land
    # The ground before the sea: the map's less what the sea did there, its
    # shore where that ground stands above the sea (as a coarser try reads
    # it, _try).
    before = after - _upsampled(base.change, factor)
    before_land = land_mask(grid, before)
    coast = Coast(grid=grid, before=before, after=after, before_land=before_land,
                  after_land=land, wear=wear, form=form, carved=carved,
                  fjord_density=_upsampled(base.fjord_density, factor), tide=None,
                  lake=None if base.lake is None else _upsampled(base.lake, factor, "nearest") & land,
                  deposit=deposit, deposit_kind=None)
    rock = {"btype": _upsampled(saved.rock_inputs["btype"], factor, "nearest"),
            "b_intensity": _upsampled(saved.rock_inputs["b_intensity"], factor, "nearest"),
            "igneous": _upsampled(saved.rock_inputs["igneous"], factor)}
    trough = None if saved.trough is None else _upsampled(saved.trough, factor, "nearest")
    return Saved(world_dir=saved.world_dir, cfg=saved.cfg, coast=coast, sources=saved.sources,
                 trough=trough, held=_upsampled(saved.held, factor, "nearest"),
                 rock_inputs=rock, geosites=[])


#: The disc ground a try last ran on and the last try on it, by the saved
#: archive: one of each at a time, since a fine globe grid's fields are a
#: few hundred megabytes.
_DISC_HELD: Dict[str, tuple] = {}


def _disc_held(name: str, key: tuple, build):
    with _CACHE_LOCK:
        held = _DISC_HELD.get(name)
    if held is not None and held[0] == key:
        return held[1]
    value = build()
    with _CACHE_LOCK:
        _DISC_HELD[name] = (key, value)
    return value


def _disc_try(world_dir: str, settings: Optional[Mapping[str, Any]]):
    """(the disc's own map, its saved coast on the fine grid, the try), or
    None (:func:`disc_try_coast`)."""
    from .disc_worlds import disc_map
    saved = load(world_dir)
    cleaned = clean_settings(settings, world_settings(saved.cfg))
    plane = disc_map(world_dir, ("elevation", "land"))
    if plane is None:
        return None
    stamp = _stamp(world_dir) + (plane["region"], plane["level"])
    fine = _disc_held("saved", stamp, lambda: disc_saved(saved, plane))
    if fine is None:
        return None
    tried = _disc_held("try", stamp + (tuple(sorted(cleaned.items())),),
                       lambda: _try(fine, cleaned, 1))
    return plane, fine, tried


def disc_try_coast(world_dir: str, settings: Optional[Mapping[str, Any]] = None
                   ) -> Optional[Coast]:
    """A try on a disc world's own map (:func:`disc_saved`); None on a
    globe, before the disc's map is built, or where the map is no finer than
    its globe. Writes nothing."""
    found = _disc_try(world_dir, settings)
    return found[2] if found else None


def disc_try_counts(world_dir: str, settings: Optional[Mapping[str, Any]] = None
                    ) -> Optional[Dict[str, Any]]:
    """A try on a disc world's own map, measured as :func:`disc_counts`
    measures the map as built: on the map's own cells inside the rim, each
    the map's land except where the try moved the shore (the before and
    tried coasts), so the column reads beside the map's own. With the try
    grid's cell and size."""
    from .coast_metrics import PlaneGrid, measure
    from .region_worlds import inverse_laea
    saved = load(world_dir)
    cleaned = clean_settings(settings, world_settings(saved.cfg))
    key = ("disc-try",) + _stamp(world_dir) + (tuple(sorted(cleaned.items())),)

    def build():
        found = _disc_try(world_dir, cleaned)
        if found is None:
            return None
        plane, fine, coast = found
        fine, grid = fine.coast, coast.grid
        gx, gy = np.meshgrid(plane["x_km"], plane["y_km"])
        lat, lon = inverse_laea(90.0, 0.0, gx, gy, float(grid.radius_km))
        rows = np.clip(np.floor((90.0 - lat) / 180.0 * grid.h).astype(np.int64), 0, grid.h - 1)
        cols = np.floor((lon + 180.0) / 360.0 * grid.w).astype(np.int64) % grid.w
        inside = np.asarray(plane["inside"], dtype=bool)
        own = np.asarray(plane["fields"]["land"], dtype=bool)

        def on_map(land):
            moved = land[rows, cols] != fine.after_land[rows, cols]
            return np.where(moved, land[rows, cols], own) & inside

        cells = PlaneGrid(own.shape, plane["cell_km"])
        before = measure(cells, on_map(coast.before_land), inside)
        after = measure(cells, on_map(coast.after_land), inside)
        before["fjord_cells"] = after["fjord_cells"] = None
        return {"before": before, "counts": after, "km_per_cell": round(coast.km_per_cell, 1),
                "map_km_per_cell": round(float(plane["cell_km"]), 2),
                "columns": int(grid.w), "rows": int(grid.h)}

    return _cached(key, build)


def _resolution(coast: Coast, source_columns: int, source_rows: int) -> Dict[str, Any]:
    return {"columns": int(coast.grid.w), "rows": int(coast.grid.h),
            "world_columns": int(source_columns), "world_rows": int(source_rows),
            "divisor": int(coast.divisor),
            "km_per_cell": round(coast.km_per_cell, 1)}


def _legend(coast: Coast, classes: np.ndarray) -> List[Dict[str, Any]]:
    tally = np.bincount(classes[classes >= 0], minlength=len(LANDFORMS))
    return [{"id": name, "rgb": list(rgb), "cells": int(tally[index])}
            for index, (name, rgb) in enumerate(LANDFORMS)]


def _tides(coast: Coast) -> Optional[Dict[str, float]]:
    if coast.tide is None:
        return None
    from .coast_metrics import shore_cells
    values = coast.tide[shore_cells(coast.after_land)]
    if not values.size:
        return None
    return {"median_m": round(float(np.median(values)), 1),
            "largest_m": round(float(values.max()), 1)}


def summary(world_dir: str) -> Dict[str, Any]:
    """What happened to this world's coasts, from what it saved. Exact."""
    saved = load(world_dir)
    coast = saved.coast
    classes = landform_map(coast, saved.geosites)
    kinds: Dict[str, int] = {}
    for site in saved.geosites:
        kinds[site["kind"]] = kinds.get(site["kind"], 0) + 1
    h, w = coast.after.shape
    fjord_state = saved.sources[1]["state"]
    return {
        "schema_version": SCHEMA_VERSION,
        "exact": saved.exact,
        "sources": saved.sources,
        "resolution": _resolution(coast, w, h),
        "counts": counts(coast, _disc_cells(world_dir, coast.grid)),
        **({"disc_map": disc_map} if (disc_map := disc_counts(world_dir)) else {}),
        "landforms": _legend(coast, classes),
        "geosites": dict(sorted(kinds.items())),
        "tides": _tides(coast),
        "held": "everywhere" if saved.held.all() else "some" if saved.held.any() else "none",
        "controls": [{**control, "value": world_settings(saved.cfg)[control["id"]],
                      "preview": control["id"] != "fjord_depth" or saved.trough is not None,
                      # Why a fjord depth cannot be tried: the world was
                      # built before fjords were saved, they were off, or
                      # no outlet glacier reached its sea ('none').
                      "unavailable": (None if control["id"] != "fjord_depth"
                                      or saved.trough is not None
                                      else fjord_state if fjord_state != "saved"
                                      else "none")}
                     for control in CONTROLS],
        "divisors": [d for d in TRY_DIVISORS if w % d == 0 and h % d == 0],
        "default_divisor": default_divisor(w),
        "sea_level": {"min_m": SEA_LEVEL_MIN_M, "max_m": SEA_LEVEL_MAX_M,
                      "step_m": SEA_LEVEL_STEP_M},
        "contours_m": list(CONTOURS_M),
        "overlays": list(OVERLAYS),
        # The change overlay's two colours, for the legend beside the picture.
        "inks": {"remove": [int(v) for v in _REMOVE], "add": [int(v) for v in _ADD]},
    }


def try_summary(world_dir: str, settings: Optional[Mapping[str, Any]] = None,
                divisor: Any = None) -> Dict[str, Any]:
    """The coast at other settings, counted on the try grid. Writes nothing."""
    saved = load(world_dir)
    coast = try_coast(world_dir, settings, divisor)
    h, w = saved.coast.after.shape
    cleaned = clean_settings(settings, world_settings(saved.cfg))
    return {
        "schema_version": SCHEMA_VERSION,
        "settings": cleaned,
        "world_settings": world_settings(saved.cfg),
        "resolution": _resolution(coast, w, h),
        "counts": counts(coast, _disc_cells(world_dir, coast.grid)),
        # On a disc world, the same try on the disc's own map, beside its
        # globe's (the Tried on the disc's map column).
        **({"disc_map": disc_map} if (disc_map := disc_try_counts(world_dir, cleaned)) else {}),
        "landforms": _legend(coast, landform_map(coast)),
        "report": coast.report,
        "approximate": True,
    }


# ---------------------------------------------------------------------------
# The depth view
# ---------------------------------------------------------------------------

def _ramp(values: np.ndarray, stops) -> np.ndarray:
    xs = np.array([stop for stop, _rgb in stops], dtype=float)
    rgb = np.array([colour for _stop, colour in stops], dtype=float)
    return np.stack([np.interp(values, xs, rgb[:, k]) for k in range(3)], axis=-1)


def _shade(grid, elevation: np.ndarray) -> np.ndarray:
    """0.7..1.15 hillshade, light from the north-west."""
    de, dn = grid.gradient(np.where(elevation > 0.0, elevation, 0.0))
    # metres per km; a 1:20 slope is a strong shade at this scale.
    light = (-de + dn) / math.sqrt(2.0)
    return np.clip(1.0 + np.tanh(light / 40.0) * 0.22, 0.7, 1.15)


def window_from(values: Mapping[str, Any]) -> Dict[str, float]:
    """A longitude/latitude window: ``west``, ``south``, ``span_lon``, ``span_lat``."""
    def number(key, default):
        try:
            value = float(values.get(key, default))
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be a number")
        if not math.isfinite(value):
            raise ValueError(f"{key} must be a number")
        return value
    span_lon = max(1.0, min(360.0, number("span_lon", 360.0)))
    span_lat = max(0.5, min(180.0, number("span_lat", 180.0)))
    south = max(-90.0, min(90.0 - span_lat, number("south", -90.0)))
    west = ((number("west", -180.0) + 180.0) % 360.0) - 180.0
    return {"west": west, "south": south, "span_lon": span_lon, "span_lat": span_lat}


def plane_window_from(values: Mapping[str, Any], disc: Mapping[str, Any]) -> Dict[str, float]:
    """A square window of a disc world's plane: its centre ``x_km`` and
    ``y_km`` from the hub (right and toward the top of the map) and its
    side ``span_km``; the whole disc and a little of the dark past its rim
    when not given."""
    from .disc_worlds import FRAME_PAST_RIM
    whole = 2.0 * float(disc["rim_km"]) * FRAME_PAST_RIM

    def number(key, default):
        try:
            value = float(values.get(key, default))
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be a number")
        if not math.isfinite(value):
            raise ValueError(f"{key} must be a number")
        return value
    span = max(whole / 64.0, min(whole, number("span_km", whole)))
    reach = (whole - span) / 2.0
    return {"x_km": max(-reach, min(reach, number("x_km", 0.0))),
            "y_km": max(-reach, min(reach, number("y_km", 0.0))), "span_km": span}


def _plane_sample(grid, disc: Mapping[str, Any], window: Mapping[str, float], width: int):
    """The grid cells under a disc plane window's pixels, and each pixel's
    plane point: the disc's map is its globe's cap laid flat round the pole
    (world/disc_worlds.py plane_km)."""
    from .region_worlds import inverse_laea
    half = window["span_km"] / 2.0
    steps = (np.arange(width) + 0.5) / width * 2.0 * half - half
    gx, gy = np.meshgrid(window["x_km"] + steps, window["y_km"] - steps)
    lat, lon = inverse_laea(90.0, 0.0, gx, gy, float(disc["globe_radius_km"]))
    lat = np.nan_to_num(np.asarray(lat, dtype=float), nan=-90.0)
    lon = np.nan_to_num(np.asarray(lon, dtype=float))
    cols = np.floor((lon + 180.0) / 360.0 * grid.w).astype(np.int64) % grid.w
    rows = np.clip(np.floor((90.0 - lat) / 180.0 * grid.h).astype(np.int64), 0, grid.h - 1)
    return rows, cols, gx, gy


def _sample_index(grid, window: Mapping[str, float], width: int, height: int):
    lon = window["west"] + (np.arange(width) + 0.5) / width * window["span_lon"]
    lat = window["south"] + window["span_lat"] - (np.arange(height) + 0.5) / height * window["span_lat"]
    cols = np.floor((lon + 180.0) / 360.0 * grid.w).astype(np.int64) % grid.w
    rows = np.clip(np.floor((90.0 - lat) / 180.0 * grid.h).astype(np.int64), 0, grid.h - 1)
    return rows, cols


def _edges(mask: np.ndarray) -> np.ndarray:
    """Pixels on the near side of a change in ``mask`` (right or below)."""
    out = np.zeros(mask.shape, dtype=bool)
    out[:, :-1] |= mask[:, :-1] != mask[:, 1:]
    out[:-1, :] |= mask[:-1, :] != mask[1:, :]
    return out


def _thick(line: np.ndarray) -> np.ndarray:
    out = line.copy()
    out[:, 1:] |= line[:, :-1]
    out[1:, :] |= line[:-1, :]
    return out


def _blend(pixels: np.ndarray, where: np.ndarray, ink: np.ndarray, alpha) -> None:
    alpha = np.broadcast_to(np.asarray(alpha, dtype=float), where.shape)
    weight = np.where(where, alpha, 0.0)[..., None]
    pixels[:] = pixels * (1.0 - weight) + ink * weight


def view_coast(world_dir: str, mode: str, settings=None, divisor=None) -> Tuple[Coast, Saved]:
    saved = load(world_dir)
    if mode == "try":
        # A disc's try is drawn on its own map's ground where it is built.
        fine = disc_try_coast(world_dir, settings)
        return (fine if fine is not None else try_coast(world_dir, settings, divisor)), saved
    if mode != "saved":
        raise ValueError("mode must be saved or try")
    # A disc's saved coast is drawn from its own map's ground too, as its
    # try is, so the two are drawn at the same grain.
    fine = disc_saved_coast(world_dir)
    return (fine if fine is not None else saved.coast), saved


def disc_saved_coast(world_dir: str) -> Optional[Coast]:
    """A disc world's saved coast on its own map (:func:`disc_saved`); None
    on a globe or before the disc's map is built."""
    from .disc_worlds import disc_map
    plane = disc_map(world_dir, ("elevation", "land"))
    if plane is None:
        return None
    saved = load(world_dir)
    stamp = _stamp(world_dir) + (plane["region"], plane["level"])
    fine = _disc_held("saved", stamp, lambda: disc_saved(saved, plane))
    return fine.coast if fine is not None else None


def depth_image(world_dir: str, *, mode: str = "saved", overlay: str = "none",
                sea_level: Any = 0.0, window: Optional[Mapping[str, Any]] = None,
                width: Any = 720, settings=None, divisor=None):
    """The depth view: shaded sea depth with its contours, the shore before
    (dashed) and after (solid) at the chosen sea level, and an overlay of
    what changed or of the landforms. On a disc world the window is a
    square of the disc's own plane (:func:`plane_window_from`), the Edge
    drawn past its rim."""
    from PIL import Image
    from .map_appearance import land_ramp
    from .render import LAND_RAMP_STOPS
    from .sea_level_scenario import scenario_coast

    if overlay not in OVERLAYS:
        raise ValueError("overlay must be one of " + ", ".join(OVERLAYS))
    from .disc_worlds import disc_of, edge_paint
    coast, saved = view_coast(world_dir, mode, settings, divisor)
    level = clean_sea_level(sea_level)
    try:
        width = int(width)
    except (TypeError, ValueError):
        raise ValueError("width must be a whole number of pixels")
    width = max(64, min(MAX_IMAGE_WIDTH, width))
    disc = disc_of(world_dir)
    if disc is not None:
        plane = plane_window_from(window or {}, disc)
        height = width
        rows, cols, gx, gy = _plane_sample(coast.grid, disc, plane, width)
        pick = (rows, cols)
    else:
        frame = window_from(window or {})
        height = max(32, min(MAX_IMAGE_WIDTH, int(round(width * frame["span_lat"] / frame["span_lon"]))))
        rows, cols = _sample_index(coast.grid, frame, width, height)
        pick = np.ix_(rows, cols)

    after_land = scenario_coast(coast.after, coast.after_land, level)
    before_land = scenario_coast(coast.before, coast.before_land, level)
    land_px = after_land[pick]
    ground = coast.after[pick]
    depth = np.maximum(level - ground, 0.0)
    pixels = np.where(land_px[..., None],
                      land_ramp(ground - level, LAND_RAMP_STOPS)
                      * _shade(coast.grid, coast.after)[pick][..., None],
                      _ramp(depth, _SEA_STOPS))
    if coast.lake is not None:
        _blend(pixels, coast.lake[pick] & land_px, _LAKE, 0.9)
    band = np.searchsorted(np.asarray(CONTOURS_M, dtype=float), depth, side="left")
    # Land counts as the shallowest band, so the shore itself is no contour.
    band = np.where(land_px, 0, band)
    contour = _edges(band) & ~land_px
    _blend(pixels, contour, _CONTOUR_INK, 0.55)

    if overlay == "change":
        change = coast.change
        changed = change != 0.0
        ceiling = float(np.percentile(np.abs(change[changed]), 99)) if changed.any() else 1.0
        # A square root, so a 20 m cliff still reads beside a 400 m cut.
        strength = np.sqrt(np.clip(np.abs(change[pick]) / max(ceiling, 1e-6), 0.0, 1.0))
        _blend(pixels, change[pick] < 0.0, _REMOVE, 0.55 + 0.4 * strength)
        _blend(pixels, change[pick] > 0.0, _ADD, 0.55 + 0.4 * strength)
    elif overlay == "landforms":
        classes = landform_map(coast, saved.geosites if mode == "saved" else None)[pick]
        for index, (_name, rgb) in enumerate(LANDFORMS):
            _blend(pixels, classes == index, np.array(rgb, dtype=float), 0.8)

    # The shore before, dashed, under the shore after, solid: where the two
    # agree only the solid line shows. Both two pixels wide.
    yy, xx = np.mgrid[0:height, 0:width]
    dashed = _thick(_edges(before_land[pick])) & (((xx + yy) // 6) % 2 == 0)
    _blend(pixels, dashed, _BEFORE_INK, 1.0)
    _blend(pixels, _thick(_edges(land_px)), _SHORE_INK, 0.95)
    if disc is not None:
        pixels = edge_paint(pixels, gx, gy, disc, plane["span_km"] / width)
    image = np.clip(pixels, 0, 255).astype(np.uint8)
    return Image.fromarray(image, mode="RGB")


# ---------------------------------------------------------------------------
# The cross-section
# ---------------------------------------------------------------------------

_COMPASS = ("north", "north-east", "east", "south-east", "south", "south-west",
            "west", "north-west")


def cross_section(world_dir: str, lat: Any, lon: Any, *, mode: str = "saved",
                  sea_level: Any = 0.0, settings=None, divisor=None) -> Dict[str, Any]:
    """The ground along a line across the shore nearest a clicked point,
    from inland out to sea: before and after, the sea level, and where the
    line crosses a platform, a cliff or a fjord."""
    from .sea_level_scenario import scenario_coast

    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        raise ValueError("lat and lon must be numbers")
    if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90.0:
        raise ValueError("lat and lon must be a place on the world")
    lon = ((lon + 180.0) % 360.0) - 180.0
    coast, _saved = view_coast(world_dir, mode, settings, divisor)
    level = clean_sea_level(sea_level)
    grid = coast.grid
    after_land = scenario_coast(coast.after, coast.after_land, level)
    before_land = scenario_coast(coast.before, coast.before_land, level)
    from .coast_metrics import shore_cells
    shore = shore_cells(after_land) | shore_cells(before_land)
    cell_km = coast.km_per_cell
    reach_km = max(400.0, 6.0 * cell_km)
    rows, cols = np.nonzero(shore)
    if not rows.size:
        raise LookupError("this world has no coast")
    radius = float(grid.radius_km)
    plat = np.deg2rad(np.asarray(grid.lat_deg)[rows])
    plon = np.deg2rad(np.asarray(grid.lon_deg)[cols])
    la0, lo0 = math.radians(lat), math.radians(lon)
    cosine = (np.sin(la0) * np.sin(plat)
              + np.cos(la0) * np.cos(plat) * np.cos(plon - lo0))
    distance = radius * np.arccos(np.clip(cosine, -1.0, 1.0))
    nearest = int(np.argmin(distance))
    if distance[nearest] > reach_km:
        raise LookupError(f"no coast within {reach_km:,.0f} km of that point")
    r0, c0 = int(rows[nearest]), int(cols[nearest])

    # Seaward is down the land's share, smoothed over a couple of cells.
    share = grid.smooth_km(after_land.astype(np.float64), 2.0 * cell_km)
    de, dn = grid.gradient(share)
    east, north = -float(de[r0, c0]), -float(dn[r0, c0])
    norm = math.hypot(east, north)
    if norm < 1e-9:
        share = grid.smooth_km(before_land.astype(np.float64), 2.0 * cell_km)
        de, dn = grid.gradient(share)
        east, north = -float(de[r0, c0]), -float(dn[r0, c0])
        norm = math.hypot(east, north)
    if norm < 1e-9:
        east, north, norm = 1.0, 0.0, 1.0
    east, north = east / norm, north / norm

    half_km = max(150.0, 6.0 * cell_km)
    step_km = cell_km / 4.0
    along = np.arange(-half_km, half_km + 0.5 * step_km, step_km)
    lat0 = float(grid.lat_deg[r0])
    lon0 = float(grid.lon_deg[c0])
    lats = np.clip(lat0 + np.degrees(along * north / radius), -89.999, 89.999)
    lons = lon0 + np.degrees(along * east / (radius * max(math.cos(math.radians(lat0)), 0.05)))
    sample_rows = np.clip(np.floor((90.0 - lats) / 180.0 * grid.h).astype(np.int64), 0, grid.h - 1)
    sample_cols = np.floor((((lons + 180.0) % 360.0)) / 360.0 * grid.w).astype(np.int64) % grid.w
    before = coast.before[sample_rows, sample_cols]
    after = coast.after[sample_rows, sample_cols]

    kinds = np.full(along.shape, "", dtype=object)
    wear = coast.wear[sample_rows, sample_cols]
    sea_after = ~after_land[sample_rows, sample_cols]
    kinds[(wear < 0.0) & sea_after] = "platform"
    kinds[wear > 0.0] = "cliff"
    kinds[coast.form[sample_rows, sample_cols] < 0.0] = "ria"
    kinds[coast.carved[sample_rows, sample_cols]] = "fjord"
    marks = []
    index = 0
    while index < along.size:
        kind = kinds[index]
        end = index
        while end + 1 < along.size and kinds[end + 1] == kind:
            end += 1
        if kind:
            marks.append({"kind": kind, "from_km": round(float(along[index]), 1),
                          "to_km": round(float(along[end]), 1)})
        index = end + 1
    land_before = before_land[sample_rows, sample_cols]
    moved_km = float((land_before.sum() - (~sea_after).sum()) * step_km)
    bearing = (math.degrees(math.atan2(east, north)) + 360.0) % 360.0
    tide = None
    if coast.tide is not None:
        tide = round(float(coast.tide[r0, c0]), 2)
    from .disc_worlds import disc_of
    disc = disc_of(world_dir)
    on_disc = _disc_heading(lat0, lon0, east, north) if disc is not None else None
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "shore": {"lat": round(lat0, 3), "lon": round(lon0, 3)},
        "bearing_deg": round(bearing, 1),
        "toward": _COMPASS[int(((bearing + 22.5) % 360.0) // 45.0)],
        "sea_level_m": level,
        "tidal_range_m": tide,
        "distance_km": [round(float(value), 2) for value in along],
        "before_m": [round(float(value), 1) for value in before],
        "after_m": [round(float(value), 1) for value in after],
        "marks": marks,
        "shore_moved_km": round(moved_km, 1),
        "km_per_cell": round(cell_km, 1),
        **({"disc": on_disc} if on_disc else {}),
    }


def _disc_heading(lat: float, lon: float, east: float, north: float) -> Dict[str, Any]:
    """Where a line heading ``east`` and ``north`` on a disc's hidden globe
    points on the disc: its bearing on the map (degrees clockwise from the
    top), and whether it runs toward the hub, toward the rim or round the
    disc. The globe's north is toward the hub, its pole."""
    turn = math.radians(lon)
    x = east * math.cos(turn) - north * math.sin(turn)
    y = east * math.sin(turn) + north * math.cos(turn)
    toward = "hub" if north > 0.7 else "rim" if north < -0.7 else "round"
    return {"bearing_deg": round((math.degrees(math.atan2(x, y)) + 360.0) % 360.0, 1),
            "toward": toward}


# ---------------------------------------------------------------------------
# Applying a try
# ---------------------------------------------------------------------------

def _shown(control: Mapping[str, Any], value: float) -> str:
    if control.get("unit") == "m":
        return f"{value:z,.0f} m"
    return f"{value:g}"


def apply_plan(world_dir: str, settings: Mapping[str, Any]) -> Dict[str, Any]:
    """What applying a try writes, before it runs (a whole rebuild with these
    fields in the world's own config, the Erosion Lab's accept).
    ValueError when nothing would change."""
    if not isinstance(settings, Mapping):
        raise ValueError("Coast settings must be an object")
    unknown = sorted(set(settings) - set(CONTROL_IDS))
    if unknown:
        raise ValueError("Not a Coast Lab setting: " + ", ".join(unknown))
    cfg = _saved_config(world_dir)
    current = world_settings(cfg)
    cleaned = clean_settings(settings, current)
    from .ui_text import Joined, Text
    names = {"wear": Text("wave wear"), "fjord_depth": Text("fjord depth")}
    fields: Dict[str, float] = {}
    changed: Dict[str, Dict[str, Any]] = {}
    parts = []
    for control in CONTROLS:
        key = control["id"]
        if key not in settings or cleaned[key] == current[key]:
            continue
        fields[control["field"]] = cleaned[key]
        changed[key] = {"field": control["field"], "from": current[key], "to": cleaned[key]}
        parts.append(Text("{setting} {before} → {after}", setting=names[key],
                          before=_shown(control, current[key]), after=_shown(control, cleaned[key])))
    if not fields:
        raise ValueError("This world already has these coast settings.")
    # A message of its parts, so the World panel's history can say it in
    # the reader's language (world/ui_text.py).
    return {"fields": fields, "changed": changed,
            "label": Text("Coast: {changes}", changes=Joined(parts, ", "))}
