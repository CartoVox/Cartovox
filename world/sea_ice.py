"""Annual sea-ice cover and cold-season freezing extent for saved worlds.

The climate solver saves an annual ice-cover fraction and the locally coldest
temperature from twelve orbital phases.  They answer different questions, so
this view keeps them separate: annual ice is shown at explicit cover thresholds
and the outer winter fringe means freezing-temperature exposure, not simulated
seasonal ice dynamics.

The two also differ in shape, and the difference is worth stating because it
is visible and easy to misread in either direction.

``ice_fraction`` is solved from the baseline latitudinal temperature, before
ocean heat transport exists in the solve; over sea the elevation term is
exactly zero, so the field has no zonal variation whatsoever and the annual
classes are a latitude band interrupted only by coastlines.  It is albedo
bookkeeping, not an ice-extent model, and it is the small inner cap here.

``temp_coldest`` is the opposite, and it is what the outer fringe is drawn
from.  The SST anomaly is added to all twelve phases before the minimum is
taken, so the coldest-phase temperature carries the full ocean-current signal
and the freezing boundary bends with warm and cold currents -- 28 degrees of
latitude on the reference world, against roughly 15 to 20 on Earth.  A reader
who sees straight edges is looking at the inner cap, or at a downsampled
image: at 1440x720 the bend is about 110 rows, and a 800 px preview crushes
it to 35.

So the ice edge already responds to currents.  Making ``ice_fraction`` itself
current-aware would mean feeding SST back into a field that the currents
depend on through the albedo term -- a fixed-point iteration on a positive
feedback, changing every generated world, to move a cap that is already
labelled for what it is.
"""

from __future__ import annotations

from functools import lru_cache
import os

import numpy as np

from .climate import ocean_freezing_onset_c
from .manifest import saved_world_stamp


REQUIRED_FIELDS = frozenset({
    "elevation", "land", "ice_fraction", "temp_coldest",
})

# Key, label, colour, and stable field value. Zero remains open water/land and
# is deliberately not painted as a selectable category.
SEA_ICE_CLASSES = (
    ("winter_fringe", "Winter freezing potential only", (67, 151, 195), 1),
    ("annual_partial", "Annual sea ice · 5% to under 50% cover", (142, 211, 229), 2),
    ("annual_heavy", "Annual sea ice · at least 50% cover", (230, 247, 250), 3),
)
SEA_ICE_BY_VALUE = {row[3]: row for row in SEA_ICE_CLASSES}


def classify_arrays(*, land: np.ndarray, ice_fraction: np.ndarray,
                    temp_coldest: np.ndarray,
                    freezing_onset_c: float) -> np.ndarray:
    """Return non-overlapping sea-ice display classes on the saved grid."""
    land = np.asarray(land, dtype=bool)
    ice = np.clip(np.asarray(ice_fraction, dtype=float), 0.0, 1.0)
    coldest = np.asarray(temp_coldest, dtype=float)
    if ice.shape != land.shape or coldest.shape != land.shape:
        raise ValueError("saved sea-ice fields do not share a grid")

    ocean = ~land
    annual = ocean & (ice >= 0.05)
    heavy = ocean & (ice >= 0.50)
    winter_freezing = ocean & (coldest <= float(freezing_onset_c))

    out = np.zeros(land.shape, dtype=np.int8)
    out[winter_freezing & ~annual] = 1
    out[annual & ~heavy] = 2
    out[heavy] = 3
    return out


def _freezing_onset(world_dir: str) -> float:
    from .field_source import WorldFieldSource
    return freezing_onset_from(WorldFieldSource(world_dir))


def freezing_onset_from(source) -> float:
    """The sea's freezing point, from the salinity in a source's world config."""
    try:
        from .config import load_saved_config
        from .manifest import read_json
        saved = read_json(source.path("world_config.json"), {}) or {}
        cfg, _report = load_saved_config(saved)
        return ocean_freezing_onset_c(cfg.ocean_salinity_ppt)
    except (OSError, TypeError, ValueError):
        # The default salinity is 35 ppt and therefore a 0 C onset. This keeps
        # an old archive readable while making the fallback physically clear.
        return 0.0


def classify_source(source) -> np.ndarray:
    """Sea-ice display classes for every cell of a field source's frame."""
    data = source.fields(REQUIRED_FIELDS)
    if not REQUIRED_FIELDS.issubset(data.files):
        missing = sorted(REQUIRED_FIELDS - set(data.files))
        raise ValueError(
            "saved sea-ice fields missing: " + ", ".join(missing))
    return classify_arrays(
        land=np.asarray(data["land"], dtype=bool),
        ice_fraction=np.asarray(data["ice_fraction"], dtype=float),
        temp_coldest=np.asarray(data["temp_coldest"], dtype=float),
        freezing_onset_c=freezing_onset_from(source),
    )


@lru_cache(maxsize=8)
def _classify_saved_cached(world_dir: str, stamp: tuple) -> np.ndarray:
    del stamp
    from .field_source import WorldFieldSource
    return classify_source(WorldFieldSource(world_dir))


def classify_saved_world(world_dir: str) -> np.ndarray:
    real = os.path.realpath(world_dir)
    return _classify_saved_cached(real, saved_world_stamp(real))


def class_row(value: int):
    """Return the display contract for one classified cell, if any."""
    return SEA_ICE_BY_VALUE.get(int(value))


#: A sea whose warmest month stays this far under its freezing onset never
#: thaws: it is drawn as ice all through. The cover eases in over the margin,
#: so the pack's edge follows the summer isotherm, currents and all.
FROZEN_SEA_MARGIN_C = 3.0

# The pack's edge is read from the saved summer sea, but three things the
# saved fields hold only zonally, or not at all, decide where it lies (SI2,
# 2026-12-12). Without them the edge was a ruler-straight latitude line on
# every cold world: the sea's warmest month is dominated by the ice-albedo
# cooling the climate lays down by latitude, a step of 9 C in four degrees on
# an ice age, against which a current's 2 or 3 C moves the edge by a row.
#
# 1. The albedo cooling follows the ice. The climate cools each cell by
#    ``ice_albedo_cooling_c`` times its zonal ice fraction; the drawn pack
#    carries that cooling with it, so the summer sea is read as if the step
#    stood at the pack's own edge (``_albedo_follows_ice``). A warm current
#    then pushes the edge poleward by its warmth over the bare gradient, a
#    cold one equatorward, and a world without currents keeps its line.
# 2. The front is stirred by the sea's eddies. An ice edge is a sharp ocean
#    front, and mesoscale eddies carry its water to and fro by their own
#    excursion (``EDGE_EDDY_EXCURSION_KM``) at their own size
#    (``EDGE_EDDY_WAVELENGTH_KM``); the excursion is applied along the summer
#    sea's local gradient, so it moves the isotherm and nothing else. The eddy
#    field is seeded by the world's seed, the same on every view and rebuild.
# 3. Pack, then drift ice. The summer cover's outer part is loose floes
#    broken off the pack, drifting at ``DRIFT_ICE_SPEED_MS`` until the open
#    sea beside them melts them: a floe of the winter's growth (Lebedev's law
#    on the freezing degree-days) against the sea-to-ice heat flux of
#    McPhee's law on the thaw season's warmth. The margin is as wide as that
#    drift -- tens of km against a warm current, a few hundred over cold
#    water -- measured through the sea only, so it follows coasts. It thins
#    the pack's edge and adds no ice beyond it.

#: Eddy excursion at an ice-edge front, rms (observed ice-edge eddies and
#: polar-front meanders: tens to a few hundred km).
EDGE_EDDY_EXCURSION_KM = 150.0
#: Wavelengths of the stirring, from eddies a few deformation radii across
#: up to the polar front's meanders.
EDGE_EDDY_WAVELENGTH_KM = (300.0, 1000.0)
EDGE_EDDY_WAVES = 48
#: Free drift of pack ice: currents plus about 2% of the wind, 5-15 km a day.
DRIFT_ICE_SPEED_MS = 0.1
#: Drift ice's concentration at the pack's open edge.
DRIFT_ICE_CONCENTRATION = 0.6
#: The margin's e-folding width never exceeds this: marginal ice zones are
#: 100 to 200 km across, as far as the swell gets into the pack.
DRIFT_ICE_REACH_KM = 100.0
_ICE_LATENT_J_M3 = 917.0 * 334000.0
#: McPhee's ocean-to-ice heat flux per degree of water over freezing:
#: rho c_p c_h u* = 1025 * 3990 * 0.006 * 0.01 W m-2 K-1.
_OCEAN_ICE_FLUX_W_M2_K = 1025.0 * 3990.0 * 0.006 * 0.01
_SEASON_PHASES = 24


def _shift(a, n, axis, wrap):
    """out[j] = a[j - n]; edge cells repeat where the grid does not wrap."""
    out = np.roll(a, n, axis=axis)
    if not wrap:
        index = [slice(None)] * a.ndim
        if n > 0:
            index[axis] = slice(0, n)
            out[tuple(index)] = np.take(a, [0], axis=axis)
        else:
            index[axis] = slice(n, None)
            out[tuple(index)] = np.take(a, [a.shape[axis] - 1], axis=axis)
    return out


def _wraps(grid):
    return bool(getattr(grid, "wraps", True)), bool(getattr(grid, "wraps_y", False))


def _cell_km(grid, shape):
    dy = np.broadcast_to(np.asarray(grid.dlat_km, dtype=float), shape)
    dx = np.broadcast_to(np.maximum(np.asarray(grid.dlon_km, dtype=float), 1e-3), shape)
    return dx, dy


def _albedo_follows_ice(sea, warmest, ice_fraction, cooling_c, onset, lat_deg):
    """The summer sea as if the climate's albedo step stood at the pack's
    edge: poleward of it, the zonal ice fraction's cooling beyond what the
    edge itself carries is taken back, hemisphere by hemisphere, so a
    current's warmth moves the edge across the bare gradient."""
    ice = np.clip(np.nan_to_num(np.asarray(ice_fraction, dtype=float)), 0.0, 1.0)
    out = np.array(warmest, dtype=float)
    # Where the pack's cover is one half (``frozen_sea_cover``).
    edge_t = onset - 0.5 * FROZEN_SEA_MARGIN_C
    for hemisphere in (lat_deg >= 0.0, lat_deg < 0.0):
        cells = sea & hemisphere
        if not cells.any():
            continue
        near = cells & (np.abs(warmest - edge_t) <= 1.0)
        if not near.any():
            # No edge in this hemisphere: all ice or all water, and the
            # cooling stays where it is.
            continue
        at_edge = float(np.mean(ice[near]))
        # Only the cooling poleward of the edge moves: the open sea
        # equatorward keeps its summer, so the reading never adds ice.
        out = np.where(cells, out + cooling_c * np.maximum(ice - at_edge, 0.0), out)
    return out


def _eddy_excursion(grid, seed, cells):
    """Seeded eddy displacement (east, north) in km at ``cells``, rms
    ``EDGE_EDDY_EXCURSION_KM``: a sum of plane waves over the sphere (or the
    flat sheet), so it has no seam and does not depend on the grid."""
    if hasattr(grid, "x2d_km"):
        pos = np.stack([grid.x2d_km[cells], grid.y2d_km[cells],
                        np.zeros(int(cells.sum()))], axis=-1)
    else:
        pos = np.asarray(grid.xyz)[cells] * float(grid.radius_km)
    rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, 0x51CE])
    lo, hi = EDGE_EDDY_WAVELENGTH_KM
    out = []
    for _component in range(2):
        field = np.zeros(pos.shape[0])
        for _wave in range(EDGE_EDDY_WAVES):
            k = rng.normal(size=3)
            k /= max(float(np.linalg.norm(k)), 1e-12)
            wavenumber = 2.0 * np.pi / rng.uniform(lo, hi)
            field += np.cos(wavenumber * (pos @ k) + rng.uniform(0.0, 2.0 * np.pi))
        out.append(field * EDGE_EDDY_EXCURSION_KM / np.sqrt(EDGE_EDDY_WAVES / 2.0))
    return out


def _stirred(grid, sea, warmest, onset, seed):
    """The summer sea with the ice-edge front moved by the eddies' excursion
    along its own gradient (sea cells only; land is not read)."""
    h, w = warmest.shape
    wrap_x, wrap_y = _wraps(grid)
    dx, dy = _cell_km(grid, warmest.shape)

    def neighbour(n, axis, wrap):
        value = _shift(warmest, n, axis, wrap)
        wet = _shift(sea, n, axis, wrap)
        return np.where(wet, value, warmest)

    # Row 0 is north.
    grad_n = (neighbour(1, 0, wrap_y) - neighbour(-1, 0, wrap_y)) / (2.0 * dy)
    grad_e = (neighbour(-1, 1, wrap_x) - neighbour(1, 1, wrap_x)) / (2.0 * dx)
    # Only the sea that eddies could carry across the edge needs the field.
    reach = (3.0 * EDGE_EDDY_EXCURSION_KM) * np.hypot(grad_n, grad_e)
    cells = sea & (np.abs(warmest - onset) <= FROZEN_SEA_MARGIN_C + reach)
    out = np.array(warmest, dtype=float)
    if cells.any():
        east, north = _eddy_excursion(grid, seed, cells)
        out[cells] -= east * grad_e[cells] + north * grad_n[cells]
    return out


def _drift_ice(grid, sea, pack, warmest, coldest, onset):
    """The pack's outer margin as drift ice: the concentration each pack cell
    keeps, 1 deep in the pack and ``DRIFT_ICE_CONCENTRATION`` at its edge,
    over the width the floes drift before the open sea beside them melts
    them. Measured through the sea only, from the nearest open water."""
    dx, dy = _cell_km(grid, pack.shape)
    wrap_x, wrap_y = _wraps(grid)
    # A floe: the winter's growth, out of the coldest and warmest months.
    mean = 0.5 * (warmest + coldest) - onset
    swing = 0.5 * np.maximum(warmest - coldest, 0.0)
    phase = np.cos(np.linspace(0.0, 2.0 * np.pi, _SEASON_PHASES, endpoint=False))
    freezing_dd = np.zeros_like(mean)
    thaw_c = np.zeros_like(mean)
    for c in phase:
        t = mean + swing * c
        freezing_dd += np.maximum(-t, 0.0)
        thaw_c += np.maximum(t, 0.0)
    freezing_dd *= 365.0 / _SEASON_PHASES
    thaw_c /= _SEASON_PHASES
    floe_m = np.clip(0.0133 * freezing_dd ** 0.58, 0.3, 4.0)   # Lebedev
    flux = _OCEAN_ICE_FLUX_W_M2_K * np.maximum(thaw_c, 1e-3)    # McPhee
    life_s = floe_m * _ICE_LATENT_J_M3 / flux
    reach_km = np.clip(DRIFT_ICE_SPEED_MS * life_s / 1000.0, 1.0, DRIFT_ICE_REACH_KM)
    inside = sea & (pack >= 0.5)
    open_sea = sea & ~inside
    # Distance into the pack from the nearest open water, carrying that
    # water's reach with it.
    distance = np.where(open_sea, 0.0, np.inf)
    source = np.where(open_sea, reach_km, 1.0)
    steps = int(np.ceil(3.0 * DRIFT_ICE_REACH_KM / max(float(np.min(dy)), 1e-3)))
    for _ in range(steps):
        changed = False
        for n, axis, step, wrap in ((1, 0, dy, wrap_y), (-1, 0, dy, wrap_y),
                                    (1, 1, dx, wrap_x), (-1, 1, dx, wrap_x)):
            candidate = _shift(distance, n, axis, wrap) + step
            better = inside & (candidate < distance)
            if better.any():
                changed = True
                distance = np.where(better, candidate, distance)
                source = np.where(better, _shift(source, n, axis, wrap), source)
        if not changed:
            break
    loose = (1.0 - DRIFT_ICE_CONCENTRATION) * np.exp(-distance / source)
    return np.where(inside, 1.0 - loose, 1.0)


def frozen_sea_cover(land, temp_warmest, freezing_onset_c: float, *, grid=None,
                     temp_coldest=None, ice_fraction=None,
                     albedo_cooling_c: float = 0.0, seed=None) -> np.ndarray:
    """How much of each sea cell the map draws as standing ice, 0 to 1.

    The general maps drew every sea as open water, so a snowball's -50 C
    oceans were blue on the relief and biome sheets and ice only on the sea
    ice layer (world sweep, 2026-12-11). Only the sea that does not thaw in
    its warmest month is drawn: perennial pack, not the winter fringe.

    With the world's ``grid`` (and its ice fraction, albedo cooling, seed and
    coldest month) the pack's edge is read as the notes above say: the albedo
    step follows the ice, eddies stir the front, and drift ice makes a margin
    beyond it. Without them the cover is the summer isotherm cell by cell."""
    land = np.asarray(land, dtype=bool)
    warmest = np.asarray(temp_warmest, dtype=float)
    onset = float(freezing_onset_c)
    sea = ~land
    summer = warmest
    if grid is not None:
        lat_deg = np.broadcast_to(np.asarray(grid.lat2d_deg, dtype=float), land.shape)
        if ice_fraction is not None and albedo_cooling_c:
            summer = _albedo_follows_ice(sea, summer, ice_fraction,
                                         float(albedo_cooling_c), onset, lat_deg)
        if seed is not None:
            summer = _stirred(grid, sea, summer, onset, seed)
    below = np.clip((onset - summer) / FROZEN_SEA_MARGIN_C, 0.0, 1.0)
    cover = below * below * (3.0 - 2.0 * below)
    cover = np.where(land, 0.0, cover)
    if grid is not None and temp_coldest is not None and np.any(cover >= 0.5):
        coldest = np.minimum(np.asarray(temp_coldest, dtype=float), warmest)
        cover = cover * _drift_ice(grid, sea, cover, warmest, coldest, onset)
    return cover.astype(np.float32)


def frozen_sea_of(data, cfg=None, salinity_ppt=None) -> np.ndarray | None:
    """``frozen_sea_cover`` from saved fields (an npz or a mapping), or None
    for a world saved without its warmest month. ``cfg`` (the world's
    config) gives its grid, seed, albedo cooling and salinity."""
    files = getattr(data, "files", None) or list(data)
    if "temp_warmest" not in files or "land" not in files:
        return None
    if salinity_ppt is None and cfg is not None:
        salinity_ppt = getattr(cfg, "ocean_salinity_ppt", None)
    onset = ocean_freezing_onset_c(35.0 if salinity_ppt is None else salinity_ppt)
    land = np.asarray(data["land"], dtype=bool)
    extra = {}
    if cfg is not None:
        from .grid_for import grid_for
        h, w = land.shape
        extra = dict(
            grid=grid_for(cfg, w, h, float(cfg.radius_km)),
            temp_coldest=data["temp_coldest"] if "temp_coldest" in files else None,
            ice_fraction=data["ice_fraction"] if "ice_fraction" in files else None,
            albedo_cooling_c=float(getattr(cfg, "ice_albedo_cooling_c", 0.0) or 0.0),
            seed=getattr(cfg, "seed", None))
    return frozen_sea_cover(land, data["temp_warmest"], onset, **extra)


@lru_cache(maxsize=8)
def _frozen_sea_saved_cached(world_dir: str, stamp: tuple):
    del stamp
    from .config import load_saved_config
    from .manifest import read_json
    try:
        cfg, _report = load_saved_config(
            read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    except (OSError, TypeError, ValueError):
        cfg = None
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        cover = frozen_sea_of(data, cfg)
    if cover is not None:
        cover.setflags(write=False)
    return cover


def frozen_sea_saved(world_dir: str) -> np.ndarray | None:
    """``frozen_sea_of`` a saved world folder, with its saved config. Read
    once per change of the world's files; the array is read-only."""
    real = os.path.realpath(world_dir)
    return _frozen_sea_saved_cached(real, saved_world_stamp(real))


def wash_frozen_sea(rgb, cover):
    """Wash the drawn sea toward the ice sheets' white where it stays frozen,
    a band of rows at a time, in place; ``rgb`` is returned."""
    if cover is None:
        return rgb
    from .ice_sheets import ICE_SHEET_WASH, ICE_SHEET_WHITE, WASH_BAND_ROWS
    cover = np.asarray(cover)
    if not cover.any():
        return rgb
    for top in range(0, rgb.shape[0], WASH_BAND_ROWS):
        rows = slice(top, top + WASH_BAND_ROWS)
        wash = ICE_SHEET_WASH * cover[rows]
        keep = 1.0 - wash
        for channel, white in enumerate(ICE_SHEET_WHITE):
            rgb[rows, :, channel] *= keep
            rgb[rows, :, channel] += white * wash
    return rgb
