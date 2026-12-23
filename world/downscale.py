"""Regional re-simulation: more simulation inside a window, not more pixels.

Everything else that sharpens a zoomed view sharpens the *drawing*. Bicubic
resampling, vector coastlines, sub-cell crinkle — none of them gives the
model anything new to say inside one 26 km cell. This does.

The method is statistical downscaling, which is what atmospheric science does
when it needs kilometre-scale weather out of a hundred-kilometre model. Three
steps, and the distinction between them is the whole point:

1. **Terrain is generated**, not solved. A fractal field conditioned on the
   coarse landscape supplies relief the global grid never resolved. This is
   invention, and it is labelled as such — but it is disciplined invention:
   the fine field averages back to the coarse field *exactly*, and its
   amplitude comes from the roughness the simulation actually produced there,
   so a plain stays a plain and a young orogen gets mountains.

2. **Climate is solved on that terrain.** Once fine relief exists, the
   temperature that follows from it is real physics — the environmental lapse
   rate is a measured constant, not a guess. So is orographic enhancement on
   an upwind slope and the rain shadow behind it. These are consequences, not
   decoration.

3. **Hydrology is solved too.** Depressions are filled, water is routed
   downhill, and catchments accumulate — on the fine grid. The tributaries
   that appear are not drawn; they are where water would actually go on that
   surface. The trunk rivers still agree with the global solution, because
   the terrain they run on still averages to the global terrain.

So the honest summary is: **one generated field, and everything downstream of
it genuinely simulated.** A reader gets told exactly that — `provenance` in
the result names which fields are which.

Why a window rather than the globe
----------------------------------

At eight times resolution a whole planet is sixty-four times the cells, which
is a different program with different memory characteristics. A window is
where an author is actually looking, costs a second, and can be thrown away.

The window is a rectangle in latitude and longitude and does not wrap, so the
global `Grid` and `Hydrology` cannot be reused directly — both assume a
sphere that meets itself. The routing here is written for a bounded patch
whose edges drain outward, with a margin so the edge treatment never reaches
the region an author asked about.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import math
from threading import Condition
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np


class WindowAbandoned(RuntimeError):
    """The reader has left a refinement that has no saved output to finish."""


_WINDOW_CONSUMER: ContextVar[Callable[[], bool] | None] = ContextVar(
    "downscale_window_consumer", default=None)


@contextmanager
def watch_window_consumer(connected: Callable[[], bool]) -> Iterator[None]:
    """Allow a transient map read to stop when its own consumer leaves."""
    token = _WINDOW_CONSUMER.set(connected)
    try:
        yield
    finally:
        _WINDOW_CONSUMER.reset(token)


def _check_consumer() -> None:
    connected = _WINDOW_CONSUMER.get()
    if connected is not None and not connected():
        raise WindowAbandoned()


#: 2 (18 October 2026): a coast guard, and the sub-cell coast the world
#: saved (world/regional_coasts.py): fjords, drowned valleys, worn shores,
#: barriers, lagoons, spits, reefs, cays and atolls.
#: 3 (22 October 2026): spits, cays and narrow barriers are drawn one cell
#: wide at 8x (world/regional_deposits.py DRAW_SHARE).
#: 4 (22 October 2026): every lagoon reaches the open sea, as a child map's
#: (world/regional_deposits.py), and the last of a coarse cell's mean is
#: no longer put on the water and land the coast forms hold (_exact_means).
#: 5 (22 October 2026): the means are put back within the coast guard as a
#: child map's are (world/regional_coasts.py settle): sea the generated coast
#: closed off is opened or made land, and a coarse sea cell stays mostly sea.
#: 6 (23 October 2026): the sub-grid relief's means are put back smoothly
#: (regional_refinement_geometry.conserve), not per block, so no cell edges
#: show as squares on a steep shelf.
#: 7 (23 October 2026): a lone fine cell of land in a parent sea cell is
#: sunk (sink_islets), and the plate draws the sea floor smoothed and the
#: reefs as shapes, so a coast no longer wears a speckled pale fringe.
#: 8 (24 October 2026): a built island is drawn as it is on the world map:
#: flat at its height behind a sheer wall, sealed (no rivers on it), in the
#: Built ground colour, and no coast form or reef of the natural shore is
#: drawn on its wall (world/built_islands.py). A window without one is the
#: same arrays.
#: 9 (29 October 2026): the result carries each cell's downstream cell
#: (``receiver``) for its rivers as lines, and a plate is drawn at the
#: screen's pixels with its coast and rivers as lines (window_geography).
#: 10 (29 October 2026): channels swing on even ground as the world's do and
#: wander across filled flats, a channel on the shore enters the sea, and
#: the plate draws the rivers its scale on the screen calls for, each ending
#: at the drawn coast.
#: 11 (29 October 2026): the world's lakes are drawn (``lake``, standing
#: water the window's fill holds within them) and rivers stop at their shores.
#: 12 (29 October 2026): the world's channel swing turns further on shorter
#: waves (world/channel_wander.py), so a window's courses do too.
#: 13 (30 October 2026): the swing reads a channel's heading as the grid's
#: own neighbours lie, not on the ground, so courses at high latitudes stop
#: running along the rows.
#: 14 (30 October 2026): the courses across a filled hollow run down its own
#: floor, wandering and gathering (channel_wander.flat_courses), not in ruled
#: parallel lines from every cell to its way out.
#: 15 (5 November 2026): a crisp island's edge is the window's coast within a
#: cell and a half of it, drawn as the outline the author drew
#: (world/crisp_coasts.py). A window without one is the same arrays.
#: 16 (6 November 2026): a result names the rectangle its raster covers
#: (``extent``, the window grown to whole saved cells), where the map lays
#: the plate. The arrays are the same.
#: 17 (7 November 2026): the generated relief, worn coasts, flat grain and
#: ecotone warp are drawn on the world's lattice (lattice_noise), so
#: overlapping windows and a window's 2x, 4x and 8x agree; a result carries
#: the refined ground's biomes (``biome_id``), and a plate can be drawn as
#: the World map's biomes, temperature and rainfall (MAP_STYLES).
#: 18 (7 November 2026): the world's narrow straits stay open and its narrow
#: land bridges whole (regional_coasts.block_links).
#: 19 (7 November 2026): barriers, spits, cays, lagoons and inlets keep
#: their own heights and depths when a pinned cell's held cells are let go
#: (regional_refinement_geometry.release_pinned ``keep``).
#: 20 (10 November 2026): the world's rivers enter a window with the land
#: they drain beyond it (``_world_inflow``), so a trunk river crossing it is
#: drawn and cuts its valley as the trunk it is.
#: 21: a river from beyond a window is let in on its course one cell short of
#: the reported window, not two cells in from the padded edge.
#: 22 (11 November 2026): a window holds the World map's drawn river courses
#: (``_course_hold``) as a region's tiles do: its erosion and routing follow
#: them, and its tributaries are its own.
#: 23: a window's rivers are drawn by the World map's course model
#: (``_window_courses``), not as corner-cut chains of cells.
#: 24: a held trunk is drawn meandering by its channel's sinuosity and width
#: (``held_channels``) where the World map's course runs straight.
#: 25: a flat along the shore gathers its water to a few outlets on it
#: (channel_wander.flat_courses ``waters``).
#: 26: a relief plate's edge row and column are not darkened as coast.
#: 27: a window beside a pole reports the rows up to it (``_pole_margins``).
#: 28: neighbouring windows meet: the cut, the runoff, the rain's budget,
#: the river threshold, the courses' hold and the lakes are read off the
#: world round each cell, not off the window.
#: 29: a hollow the world fills holds its water at the world's level in
#: every window (``world_pool_floor``), not at whichever edge cell of a
#: window it reached first.
#: 30: a tributary beside a larger river joins it there, and no more than
#: two channels end in one cell (``joined_channels``).
#: 31: carried tributaries meet the trunk at a finite angle (river geometry 10).
#: 32: natural catchments route around paved ground in a sharpened window.
#: 33: acute tributary approaches use the eased trunk tangent (river geometry 11).
#: 35: a hollow's held water fades back to the ground round its cells
#: instead of ending in a cliff on a cell edge (``world_pool_floor``).
#: 36: a cell the water crosses uphill on the ground is not cut, so a
#: World-map course held over fine ridges is no ladder of pits and knobs
#: (``_no_overshoot``).
#: 37: a window carries the world's ice sheets (``ice_thickness_m``): drawn
#: as ice, as the World map's tiles draw them, with no river on them.
SCHEMA_VERSION = 37

#: Ice this thick, m, carries no river drawn on its surface: the window's
#: routing runs on the ground beneath it, and the World map draws none there.
ICE_RIVER_MAX_M = 50.0

#: Refinement factors an author may ask for. Beyond eight the generated
#: component dominates what the simulation contributed: sixteen and
#: thirty-two are asked for only by the World map zoomed past eight
#: (web/map-sharpen.js), where the alternative is a coarser refinement's
#: cells magnified. A 32x tile is some 3 s since the fill and the
#: accumulation run compiled (world/flood_kernel.py); it was 10 s.
ALLOWED_SCALES = (2, 4, 8, 16, 32)
#: The refinements an HD region and a region world's preview draw.
HD_SCALES = (2, 4, 8)

#: Extra coarse cells carried around the requested window so that depression
#: filling and flow routing never see the edge from inside the region asked
#: about. Trimmed off before anything is reported.
MARGIN_CELLS = 6

#: How much of its height above the sea a window's routing surface loses
#: on the World map's drawn courses (``_course_hold``), fading to nothing
#: half a world cell from them; and the share less each fine cell down a
#: course stands than the one before it.
COURSE_HOLD_SHARE = 0.9
COURSE_STEP_FALL = 1e-4

#: How many world cells past a window's edge a river from beyond it is let
#: in at least (``_world_inflow``): within the margin, away from its
#: draining rim. A river the world carries on into the reported window is
#: let in on its course one cell short of it.
INFLOW_STEPS = 2
#: The least a window lets in from beyond it, in the world's cells of land:
#: below it the difference is the world's split flow, not a river.
INFLOW_MIN_CELLS = 2.0

#: Roughness of generated terrain. Real landscapes sit near 0.7; lower is
#: spikier, higher is smoother.
HURST = 0.72

#: Share of the self-affine expectation actually added. Below one because a
#: coarse cell's relief is partly resolved by its neighbours already, so
#: adding the full theoretical amount double-counts the large scales.
DETAIL_FRACTION = 0.80

#: Typical peak-to-trough range of the normalised fBm, used to convert a
#: target relief into a noise amplitude.
_FBM_RANGE = 1.2

#: Orographic rainfall response, per metre of upwind ascent over the window.
OROGRAPHIC_GAIN_PER_M = 0.00042
OROGRAPHIC_MAX = 2.6
RAIN_SHADOW_MIN = 0.22

#: A fine cell is a channel when this many cells' worth of catchment drains
#: through it. Expressed in cells rather than in square kilometres so that
#: drainage density is the same at every refinement: an absolute threshold
#: makes a fine grid look like a marsh and a coarse one like a desert.
RIVER_MIN_CATCHMENT_CELLS = 45.0

#: Erosion passes run over the generated terrain. Fractal noise alone gives
#: an even "orange peel" texture, because real landscapes get their ridge and
#: valley organisation from running water rather than from noise. A few
#: stream-power passes turn the one into the other.
EROSION_PASSES = 5

#: The rise per cell a filled flat is given toward its way out, metres, and
#: how much a smooth grain (FLAT_GRAIN_CELLS fine cells across at its
#: coarsest) varies it, so courses across flats wander (downscale_window).
FLAT_RISE_M = 1e-3
FLAT_GRAIN = 0.9
FLAT_GRAIN_CELLS = 12
FLAT_GRAIN_SALT = 0x5F1A7

#: Most a channel cuts in one pass, as a multiple of the reference cut.
INCISION_CEILING = 3.0

#: Stream-power incision, dz = -K * A^m * S^n. The exponents are the standard
#: detachment-limited pair; K is set from the relief round each cell so that
#: total incision is a fixed share of the relief present rather than an
#: absolute depth that would flatten a plain and barely scratch a range.
STREAM_POWER_M = 0.5
STREAM_POWER_N = 1.0
EROSION_STRENGTH = 0.22

#: A channel stepping diagonally from one fine cell to the next crosses the
#: corner the two cells share, between the two cells either side of the
#: step: left standing, they closed the channel at every corner and the
#: shaded relief drew it as a dotted chain of pits. Erosion's last pass
#: lowers them to the step's upper end (``_diagonal_saddles``), for steps
#: out of a cell gathering this many (typical) cells' worth of catchment:
#: on an open hillside nothing is closed off, and lowering every corner
#: there cut a window's land 12% more than before rather than 5% (Real
#: Earth at 7.7N 77.2W, 32x).
CHANNEL_CORNER_CELLS = 16.0

#: The stream power, per metre of the relief round a cell, a pass cuts a
#: channel by ``EROSION_STRENGTH / EROSION_PASSES`` of that relief at, by
#: the fine cell's size in kilometres; and the share less each later pass's
#: is. They are what each window's own 99th-percentile power was, per metre
#: of its relief, on a Quick world's tiles at 2x to 32x (geometric means of
#: eight windows each; docs/scientific-evidence/zoom-seamless-2026-11-11).
#: Set by each window's own statistics, two neighbouring tiles cut the same
#: ground by different amounts: their heights parted by tens of metres
#: where they meet, and a small river ran out at the edge of one.
EROSION_POWER_KM = (1.66, 3.33, 6.65, 13.3, 26.6)
EROSION_POWER_PER_M = (0.45e-3, 0.48e-3, 0.61e-3, 0.81e-3, 0.96e-3)
EROSION_PASS_DECAY = 0.94
#: The relief round a cell is the height range (3rd to 97th percentile) of
#: the world's land within this many fine cells of it, plus
#: ``RELIEF_REACH_CELLS`` saved cells: about the ground a window at that
#: refinement held, read off the saved grid wherever the window lies.
RELIEF_REACH_FINE = 128
RELIEF_REACH_CELLS = 8

#: The rainfall a fine cell's runoff is reckoned against: the world's own,
#: smoothed over this many saved cells (a Gaussian's sigma). A window's own
#: mean set it before, and two neighbours' rivers differed by the ratio of
#: their means.
RUNOFF_REFERENCE_CELLS = 8.0
#: The orographic rain moved about a window is put back over this many
#: saved cells (a Gaussian's sigma), so each part of the window keeps the
#: rain the world gives it; the window's whole total was put back before.
RAIN_BUDGET_CELLS = 2.0


def _rng(seed: int, lat0: float, lon0: float, scale: int):
    """Deterministic stream for one window of one world at one scale.

    Keyed on the window itself, so asking for the same patch twice returns
    the same landscape. A window's generated ground is drawn on the world's
    lattice instead (lattice_noise); this stream is left to what the sea
    builds on a coast (world/regional_deposits.py), where two overlapping
    windows can still differ.
    """
    key = (int(seed) * 0x9E3779B97F4A7C15
           + int(round(lat0 * 1000)) * 0xBF58476D1CE4E5B9
           + int(round(lon0 * 1000)) * 0x94D049BB133111EB
           + int(scale) * 0x2545F4914F6CDD1D)
    return np.random.default_rng(key % (2 ** 63))


def _fbm(rng, shape: Tuple[int, int], hurst: float = HURST,
         octaves: int = 6, start: int = 2) -> np.ndarray:
    """Fractional Brownian noise with a self-affine spectrum, mean zero.

    `start` is how many features span the field at the coarsest octave.
    Downscaling needs it set to the *coarse* grid size: an fBm starting at
    two features across is nearly all low frequency, and low frequency is
    exactly what the mean-preserving correction removes again. Started at
    the coarse resolution instead, every octave lands inside a coarse cell,
    which is the only place there was room for new information.
    """
    height, width = shape
    total = np.zeros(shape, dtype=np.float64)
    amplitude, norm = 1.0, 0.0
    size = max(2, int(start))
    for _ in range(octaves):
        rows = max(2, min(height, size))
        columns = max(2, min(width, size))
        layer = rng.normal(0.0, 1.0, (rows, columns))
        # Bilinear enlargement of each octave; cheap and spectrally adequate
        # for a field whose finest detail is a couple of cells across.
        ys = np.linspace(0, rows - 1, height)
        xs = np.linspace(0, columns - 1, width)
        y0 = np.clip(np.floor(ys).astype(int), 0, rows - 1)
        x0 = np.clip(np.floor(xs).astype(int), 0, columns - 1)
        y1 = np.clip(y0 + 1, 0, rows - 1)
        x1 = np.clip(x0 + 1, 0, columns - 1)
        fy = (ys - y0)[:, None]
        fx = (xs - x0)[None, :]
        top = layer[np.ix_(y0, x0)] * (1 - fx) + layer[np.ix_(y0, x1)] * fx
        bottom = layer[np.ix_(y1, x0)] * (1 - fx) + layer[np.ix_(y1, x1)] * fx
        total += (top * (1 - fy) + bottom * fy) * amplitude
        norm += amplitude
        amplitude *= 0.5 ** hurst
        size *= 2
    total /= max(norm, 1e-9)
    return total - total.mean()


#: Salts of a window's generated fields on the world's lattice
#: (lattice_noise), so no two fields draw the same numbers.
RELIEF_SALT = 0x5EA1D7
WEAR_SALT = 0x3EA2B4F
BIOME_WARP_SALTS = (0xB10E01, 0xB10E02)
#: About the largest a field of lattice_noise reaches, for a flat grain
#: that must stay within its bounds wherever a window lies.
_LATTICE_RANGE = 1.2


def lattice_noise(seed: int, salt: int, row0: int, col0: int, shape: Tuple[int, int],
                  scale: int, octaves: int, start_cells: float = 1.0,
                  hurst: float = HURST) -> np.ndarray:
    """Fractional Brownian noise over a window's fine cells, drawn on the
    world's own lattice of saved cells rather than on the window.

    ``row0`` and ``col0`` are the saved row and column of the window's first
    (margin) cell and ``scale`` the fine cells across a saved cell. The
    first octave's lattice points are ``start_cells`` saved cells apart and
    each octave halves it, as _fbm's are with ``start`` its window's cells
    across. _fbm's points were the window's, so two overlapping windows drew
    different ground in their overlap and a pan moved small hills and
    coves; these are the world's (world/continent_tiles.py coordinate_fbm),
    so overlapping windows draw the same numbers there, and a window at 4x
    reads 2x's lattice with one octave more.
    """
    from .continent_tiles import coordinate_fbm
    rows = float(row0) + (np.arange(shape[0]) + 0.5) / scale
    cols = float(col0) + (np.arange(shape[1]) + 0.5) / scale
    return coordinate_fbm(int(seed) ^ int(salt), -rows, cols, float(start_cells),
                          int(octaves), hurst)


def _block_mean(field: np.ndarray, scale: int) -> np.ndarray:
    """Mean of each `scale` by `scale` block, at the coarse shape."""
    height, width = field.shape
    return field.reshape(height // scale, scale,
                         width // scale, scale).mean(axis=(1, 3))


def _expand(field: np.ndarray, scale: int) -> np.ndarray:
    """Nearest-neighbour block expansion."""
    return np.repeat(np.repeat(field, scale, axis=0), scale, axis=1)


def _bilinear(field: np.ndarray, scale: int) -> np.ndarray:
    """Smooth expansion that keeps the coarse field's shape, not its blocks."""
    height, width = field.shape
    ys = (np.arange(height * scale) + 0.5) / scale - 0.5
    xs = (np.arange(width * scale) + 0.5) / scale - 0.5
    y0 = np.clip(np.floor(ys).astype(int), 0, height - 1)
    x0 = np.clip(np.floor(xs).astype(int), 0, width - 1)
    y1 = np.clip(y0 + 1, 0, height - 1)
    x1 = np.clip(x0 + 1, 0, width - 1)
    fy = np.clip(ys - y0, 0.0, 1.0)[:, None]
    fx = np.clip(xs - x0, 0.0, 1.0)[None, :]
    # Across first, on the coarse rows, then down: the same products and
    # sums as interpolating all four corners at every fine cell, so the same
    # bits, for half the gathering.
    across = field[:, x0] * (1 - fx) + field[:, x1] * fx
    return across[y0] * (1 - fy) + across[y1] * fy


def _smooth_relief(coarse: np.ndarray, scale: int) -> np.ndarray:
    """The coarse 3 x 3 height range at the fine shape, as a child map reads
    it (world/regional_refinement_simulation.py): the window's edges
    repeated outward and spread bilinearly. Expanded per block, the detail
    it scales changed strength at every saved cell's edge, and a zoomed
    World map drew the cells as rectangles of rough and smooth ground with
    straight seams between them (CZ1); wrapped round the window, a rim cell
    read the opposite edge's heights as its own relief."""
    from .regional_refinement_geometry import _neighbourhood
    return _bilinear(_neighbourhood(coarse, np.max) - _neighbourhood(coarse, np.min), scale)


def _coarse_relief(field: np.ndarray, radius: int = 1) -> np.ndarray:
    """Local height range of the coarse field, used to scale added detail."""
    highest = np.full(field.shape, -np.inf)
    lowest = np.full(field.shape, np.inf)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            shifted = np.roll(np.roll(field, dy, axis=0), dx, axis=1)
            np.maximum(highest, shifted, out=highest)
            np.minimum(lowest, shifted, out=lowest)
    return highest - lowest


def refine_elevation(coarse: np.ndarray, scale: int, rng, *,
                     detail_fraction: float = DETAIL_FRACTION,
                     shape_detail=None, noise=None) -> Dict[str, np.ndarray]:
    """Add sub-grid relief that averages back to the coarse field exactly.

    Two properties make this disciplined rather than arbitrary:

    * **Conservative.** The block mean of the detail is subtracted, so every
      coarse cell's mean elevation survives untouched. The global simulation
      is never contradicted, only elaborated.
    * **Locally scaled.** Amplitude follows the coarse relief already present,
      so a flat plain gains centimetres and a young orogen gains hundreds of
      metres. The roughness the simulation produced decides the roughness the
      refinement adds.
    """
    base = _bilinear(coarse, scale)
    relief = _smooth_relief(coarse, scale)

    # Sub-cell octaves only, with an amplitude tied to the relief the coarse
    # cell already shows.
    #
    # The amplitude does *not* fall with `scale`. Within one coarse cell
    # there is the same amount of ground however finely it is sampled; what
    # changes is how much of it a grid can resolve. Scaling the amplitude by
    # scale**-H got that backwards and made 8x smoother than 2x. The octave
    # count carries the scale dependence instead: a finer grid has room for
    # more octaves, so it recovers more of the same sub-grid relief.
    #
    # ``noise`` is that field drawn by the caller (a window draws it from the
    # world's lattice, lattice_noise); otherwise it is drawn from ``rng``.
    if noise is None:
        octaves = max(1, int(round(math.log2(scale))) + 2)
        noise = _fbm(rng, base.shape, octaves=octaves, start=max(coarse.shape))
    detail = noise * relief * float(detail_fraction) / _FBM_RANGE
    if shape_detail is not None:
        detail = shape_detail(detail, relief)

    # Correct the *whole* field, not just the detail. A bilinear base is
    # smooth rather than block-constant, so its own block means already
    # differ from the coarse field — removing only the detail's block mean
    # left errors of thousands of metres against a steep coast. The
    # correction is spread smoothly and iterated, as a child map's is: put
    # back per block, it stepped at every coarse cell edge, and against a
    # steep shelf the sea floor drew as a staircase of squares.
    from .regional_refinement_geometry import conserve
    combined = conserve(base + detail, coarse, scale)
    return {"elevation": combined,
            "base": base,
            "detail": combined - base}


def downscale_temperature(coarse_temp: np.ndarray, fine_elevation: np.ndarray,
                          coarse_elevation: np.ndarray, scale: int,
                          lapse_c_per_km: float, sea_level_m: float = 0.0) -> np.ndarray:
    """Temperature on the fine terrain, by the environmental lapse rate.

    This is the part that is genuinely solved rather than generated. The
    coarse model already applied the lapse rate to the coarse elevation, so
    what is added here is the lapse over the *difference* — the valley floor
    that the global grid averaged away, and the ridge above it. Over the sea
    the air stands at the sea's surface, not on its floor.
    """
    sea = float(sea_level_m)
    base = _bilinear(coarse_temp, scale)
    delta_km = (np.maximum(fine_elevation, sea)
                - _bilinear(np.maximum(coarse_elevation, sea), scale)) / 1000.0
    return base - delta_km * float(lapse_c_per_km)


def downscale_precipitation(coarse_precip: np.ndarray,
                            fine_elevation: np.ndarray, scale: int,
                            wind_u: np.ndarray = None,
                            wind_v: np.ndarray = None,
                            km_per_cell: float = 1.0) -> np.ndarray:
    """Rainfall redistributed by the fine terrain's own slopes.

    Air forced up a slope rains; air descending the far side does not. The
    coarse grid cannot see either, because at 26 km a mountain range is two
    cells wide and has no windward side.

    Water is preserved near where it fell: this moves rain from the lee to
    the windward face rather than creating it, and puts it back over a few
    saved cells (``RAIN_BUDGET_CELLS``), so the same ground gets the same
    rain in every window that holds it. Without a wind field the result is
    the coarse field resampled, which is the honest answer when there is
    nothing to say about direction.
    """
    base = _bilinear(coarse_precip, scale)
    if wind_u is None or wind_v is None:
        return base

    u = _bilinear(np.asarray(wind_u, dtype=float), scale)
    v = _bilinear(np.asarray(wind_v, dtype=float), scale)
    speed = np.hypot(u, v)
    with np.errstate(invalid="ignore", divide="ignore"):
        ux = np.where(speed > 1e-6, u / np.maximum(speed, 1e-6), 0.0)
        vy = np.where(speed > 1e-6, v / np.maximum(speed, 1e-6), 0.0)

    # Ascent the air experiences along its own direction of travel.
    gradient_y, gradient_x = np.gradient(fine_elevation)
    step = max(float(km_per_cell), 1e-6)
    # Row index increases southward, so northward wind reads up the array.
    ascent = (gradient_x * ux - gradient_y * vy) / step

    factor = np.clip(1.0 + ascent * OROGRAPHIC_GAIN_PER_M * 1000.0,
                     RAIN_SHADOW_MIN, OROGRAPHIC_MAX)
    out = base * factor
    # Conserve the water budget round each saved cell: redistribute, never
    # manufacture. Smoothed, so the correction draws no cell edges, and cut
    # off at two and a half sigmas, so a window's edge reaches no further
    # in than its margin.
    import cv2
    sigma = float(RAIN_BUDGET_CELLS)
    size = 2 * int(math.ceil(2.5 * sigma)) + 1

    def budget(field):
        return cv2.GaussianBlur(_block_mean(field, scale).astype(np.float64), (size, size), sigma,
                                borderType=cv2.BORDER_REFLECT)

    before, after = budget(base), budget(out)
    ratio = np.where(after > 1e-9, before / np.maximum(after, 1e-9), 1.0)
    return out * _bilinear(ratio, scale)


def fill_depressions(elevation: np.ndarray, drains: np.ndarray,
                     epsilon: float = 1e-3,
                     max_passes: int = 400, settled: bool = False) -> np.ndarray:
    """Planchon-Darboux on a bounded patch: relax down from the outlets.

    Every cell starts at infinity except the ones that already drain — the
    sea, and the window's own rim — and the surface then settles to the
    lowest value consistent with a downhill path out. Vectorised, so it is a
    few hundred numpy passes rather than a priority queue over a million
    cells.

    ``settled`` asks for the surface the passes settle to, however many
    that takes: flooded once by the compiled kernel
    (world/flood_kernel.py ``fill_rise``), or passed until nothing moves. A
    16x window's flats are wider than ``max_passes`` cells, and its fill
    stopped part way across them; the passes were also most of its time.
    The import readers keep their bounded passes, which their saved
    worlds were read with.
    """
    import cv2

    elevation = np.asarray(elevation, dtype=float)
    drains = np.asarray(drains, dtype=bool)
    if settled:
        from .flood_kernel import fill_rise
        flooded = fill_rise(elevation, drains, epsilon)
        if flooded is not None:
            return flooded
        max_passes = max(int(max_passes), 4 * sum(elevation.shape))
    filled = np.where(drains, elevation, np.inf)
    # The lowest of the four edge neighbours, as one morphological erosion
    # (the same numbers as four shifted copies, in a fraction of the time).
    # A bounded patch: beyond its edge is nothing to drain to.
    cross = np.array([[0, 1, 0], [1, 0, 1], [0, 1, 0]], dtype=np.uint8)

    for step in range(int(max_passes)):
        if step % 8 == 0:
            _check_consumer()
        previous = filled
        neighbours = cv2.erode(filled, cross, borderType=cv2.BORDER_CONSTANT,
                               borderValue=float("inf"))
        lowered = np.minimum(filled, neighbours + epsilon)
        filled = np.where(drains, elevation, np.maximum(elevation, lowered))
        if np.allclose(filled, previous, equal_nan=True):
            break
    return np.where(np.isfinite(filled), filled, elevation)


def accumulate_flow(filled: np.ndarray, land: np.ndarray,
                    weight: np.ndarray, turn=None, ground=None) -> Dict[str, np.ndarray]:
    """Route water downhill and accumulate catchment through every cell.

    Cells are processed in order of descending filled elevation, so each one
    is only visited after everything that drains into it — a single pass,
    with no iteration to convergence. ``turn``, given the receivers (flat
    indices), may send cells to other neighbours lower on ``filled``
    (``_wandering``); every edge still descends, so the order holds. Given
    the ``ground`` under the fill, the turn also draws the courses across
    filled flats down it, along edges that need not descend on ``filled``,
    and the order is taken from the receivers instead.
    """
    filled = np.asarray(filled, dtype=float)
    land = np.asarray(land, dtype=bool)
    height, width = filled.shape
    accumulation = np.asarray(weight, dtype=float).copy()
    receiver = np.full(filled.shape, -1, dtype=np.int64)

    padded = np.full((height + 2, width + 2), np.inf)
    padded[1:-1, 1:-1] = filled
    best = np.full(filled.shape, np.inf)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            neighbour = padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
            lower = neighbour < best
            best = np.where(lower, neighbour, best)
            rows, columns = np.nonzero(lower)
            receiver[rows, columns] = ((rows + dy) * width + (columns + dx))
    # A cell with nowhere lower to go keeps its water.
    receiver = np.where(best < filled, receiver, -1)
    if turn is not None:
        turned = (turn(filled, receiver.reshape(-1)) if ground is None
                  else turn(filled, receiver.reshape(-1), ground))
        from .channel_wander import open_loops
        receiver = open_loops(turned).reshape(filled.shape)

    if turn is not None and ground is not None:
        from .channel_wander import upstream_first
        order = upstream_first(receiver)
    else:
        order = np.argsort(filled.reshape(-1))[::-1]
    flat_accumulation = accumulation.reshape(-1)
    flat_receiver = receiver.reshape(-1)
    from .flood_kernel import accumulate
    # The compiled sweep (world/flood_kernel.py) is the loop below, cell
    # for cell; without the library the loop runs.
    if not accumulate(order, flat_receiver, flat_accumulation):
        for index in order:
            target = flat_receiver[index]
            if target >= 0:
                flat_accumulation[target] += flat_accumulation[index]
    accumulation = flat_accumulation.reshape(filled.shape)
    return {"accumulation": np.where(land, accumulation, 0.0),
            "receiver": receiver}


#: A window's channel beside one carrying at least this many times its water
#: joins it there (:func:`joined_channels`).
JOIN_BESIDE_SHARE = 2.0
#: Channels ending in one cell, at most: the river and its largest feeder.
JOIN_MOST_FEEDERS = 2
#: Rounds of joining: each may make a junction another round moves on.
JOIN_ROUNDS = 4


def joined_channels(receiver: np.ndarray, weight: np.ndarray, routing: np.ndarray,
                    ground: np.ndarray, need: np.ndarray) -> Dict[str, np.ndarray]:
    """A window's receivers with its tributaries joined as rivers join, and
    their catchment again.

    The fine routing steps cell to cell, eight ways: a tributary reaching
    the cell beside a larger river ran on beside it, a cell or two apart,
    to a junction further down (drawn, two rivers side by side meeting at a
    sharp point), and three or four channels could end in one cell (drawn,
    a star). Now a channel cell (``ground`` gathering ``need``) beside a
    channel with :data:`JOIN_BESIDE_SHARE` times its water, larger than the
    cell it drains to and no higher on ``routing``, drains into it there;
    and where more than :data:`JOIN_MOST_FEEDERS` channels end in one cell,
    each smaller one beside the cell that river runs on to joins it there,
    a cell further down. The larger river is never upstream of the cell
    that joins it (it gathers more), so no loop is made."""
    from .channel_wander import upstream_first
    from .flood_kernel import accumulate

    shape = routing.shape
    height, width = shape
    down = np.asarray(receiver, dtype=np.int64).ravel().copy()
    flat_weight = np.asarray(weight, dtype=float).ravel()
    flat_routing = np.asarray(routing, dtype=float).ravel()
    flat_ground = np.asarray(ground, dtype=bool).ravel()
    flat_need = np.asarray(need, dtype=float).ravel()
    rows, cols = np.divmod(np.arange(down.size), width)

    def gathered(down):
        total = flat_weight.copy()
        order = upstream_first(down)
        if not accumulate(order, down, total):
            for index in order:
                if down[index] >= 0:
                    total[down[index]] += total[index]
        return total

    def adjacent(a, b):
        ra, ca = np.divmod(a, width)
        rb, cb = np.divmod(b, width)
        return (np.abs(ra - rb) <= 1) & (np.abs(ca - cb) <= 1) & (a != b)

    total = gathered(down)
    for _round in range(JOIN_ROUNDS):
        channel = flat_ground & (total >= flat_need)
        here = np.flatnonzero(channel)
        if not here.size:
            break
        joined = down.copy()
        best = np.zeros(down.size)
        current = np.where(down >= 0, total[np.maximum(down, 0)], 0.0)
        for dy, dx in ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)):
            r, c = rows[here] + dy, cols[here] + dx
            inside = (r >= 0) & (r < height) & (c >= 0) & (c < width)
            cell = here[inside]
            other = (r * width + c)[inside]
            larger = (channel[other] & (other != down[cell])
                      & (total[other] >= JOIN_BESIDE_SHARE * total[cell])
                      & (total[other] > current[cell]) & (total[other] > best[cell])
                      & (flat_routing[other] <= flat_routing[cell]))
            joined[cell[larger]] = other[larger]
            best[cell[larger]] = total[other[larger]]
        # A star: the smaller feeders of a cell with too many join the cell
        # the river runs on to, where they lie beside it.
        feeding = here[(down[here] >= 0) & channel[np.maximum(down[here], 0)]
                       & (joined[here] == down[here])]
        ends = np.bincount(down[feeding], minlength=down.size)
        crowded = np.flatnonzero(ends > JOIN_MOST_FEEDERS)
        for meeting in crowded.tolist():
            onward = int(down[meeting])
            if onward < 0 or not channel[onward]:
                continue
            feeders = feeding[down[feeding] == meeting]
            feeders = feeders[np.argsort(-total[feeders], kind="stable")][JOIN_MOST_FEEDERS:]
            near = feeders[adjacent(feeders, np.full(feeders.size, onward))
                           & (flat_routing[onward] <= flat_routing[feeders])]
            joined[near] = onward
        if np.array_equal(joined, down):
            break
        down = joined
        total = gathered(down)
    return {"receiver": down.reshape(shape), "accumulation": total.reshape(shape)}


def strahler_orders(receiver: np.ndarray, channels: np.ndarray,
                    accumulation: np.ndarray) -> Dict[str, Any]:
    """Strahler orders of a channel network on the grid, and its Horton ratio.

    Channel cells are visited in order of increasing catchment, so every
    tributary is ordered before the cell it joins. A cell's order is the
    highest order among the channels feeding it, plus one when two or more
    of them share that highest order. A stream is a run of cells of one
    order; the bifurcation ratio is the mean ratio of stream counts between
    successive orders, which on Earth's dendritic networks sits at 3 to 5.
    """
    channels = np.asarray(channels, dtype=bool)
    flat_receiver = np.asarray(receiver).reshape(-1)
    flat_channel = channels.reshape(-1)
    order = np.zeros(flat_channel.shape, dtype=np.int16)
    if not flat_channel.any():
        # A window with no channel (open sea, a desert, a paved built
        # island) has every cell at order 0.
        return {"max_order": 0, "stream_counts": [], "bifurcation_ratio": None,
                "orders": order.reshape(np.asarray(receiver).shape)}
    indices = np.nonzero(flat_channel)[0]
    ranked = indices[np.argsort(np.asarray(accumulation).reshape(-1)[indices])]
    best = np.zeros(flat_channel.shape, dtype=np.int16)
    best_count = np.zeros(flat_channel.shape, dtype=np.int16)
    for index in ranked:
        own = 1 if best[index] == 0 else (
            best[index] + 1 if best_count[index] >= 2 else best[index])
        order[index] = own
        target = flat_receiver[index]
        if target < 0 or not flat_channel[target]:
            continue
        if own > best[target]:
            best[target] = own
            best_count[target] = 1
        elif own == best[target]:
            best_count[target] += 1
    max_order = int(order.max())
    counts = []
    for k in range(1, max_order + 1):
        members = np.nonzero(order == k)[0]
        # A stream of order k ends where its receiver is not order k.
        targets = flat_receiver[members]
        ends = (targets < 0) | (~flat_channel[np.clip(targets, 0, None)]) \
            | (order[np.clip(targets, 0, None)] != k)
        counts.append(int(ends.sum()))
    # The top order is one trunk in a small window; a ratio against a
    # count of one or two says nothing about branching, so it is left out.
    usable = list(counts)
    while len(usable) > 2 and usable[-1] < 3:
        usable.pop()
    ratios = [usable[k] / usable[k + 1] for k in range(len(usable) - 1)
              if usable[k + 1] > 0]
    ratio = round(float(np.mean(ratios)), 2) if ratios else None
    return {"max_order": max_order, "stream_counts": counts,
            "bifurcation_ratio": ratio,
            "orders": order.reshape(np.asarray(receiver).shape)}


def runoff_reference(precip: np.ndarray, rows, columns, scale: int) -> np.ndarray:
    """The rain a window's fine cells' runoff is reckoned against: the
    world's annual rain (``precip``, the saved grid) smoothed over
    RUNOFF_REFERENCE_CELLS saved cells, round the world east to west, at
    the window's ``rows`` and ``columns`` (saved-grid indices), drawn
    smoothly at ``scale``."""
    import cv2

    precip = np.asarray(precip, dtype=np.float64)
    reach = int(math.ceil(4 * RUNOFF_REFERENCE_CELLS))
    wrapped = np.pad(precip, ((0, 0), (reach, reach)), mode="wrap")
    smooth = cv2.GaussianBlur(wrapped, (0, 0), float(RUNOFF_REFERENCE_CELLS),
                              borderType=cv2.BORDER_REFLECT)[:, reach:-reach]
    return _bilinear(smooth[np.ix_(np.asarray(rows), np.asarray(columns))], scale)


def erosion_power(km_per_cell: float) -> float:
    """The stream power per metre of relief a pass cuts at its base rate on
    fine cells ``km_per_cell`` across (EROSION_POWER_PER_M), read between
    the measured sizes on their logarithms and held at the ends."""
    return float(np.exp(np.interp(math.log(max(float(km_per_cell), 1e-6)),
                                  np.log(EROSION_POWER_KM), np.log(EROSION_POWER_PER_M))))


def local_relief(elevation: np.ndarray, land: np.ndarray, rows: Tuple[int, int],
                 columns: Tuple[int, int], scale: int) -> np.ndarray:
    """The relief round each fine cell of a window of the saved grid
    (``rows`` and ``columns``, first and one past last, the columns as the
    window counts them, past either edge of the grid), at ``scale``.

    The 3rd to 97th percentile range of the world's land within
    RELIEF_REACH_FINE fine cells and RELIEF_REACH_CELLS saved cells, read
    at points of a lattice on the world's cells and drawn smoothly between
    them: every window that holds a cell gives it the same relief.
    """
    height, width = elevation.shape
    reach = max(RELIEF_REACH_CELLS, int(round(RELIEF_REACH_FINE / scale)) + RELIEF_REACH_CELLS)
    spacing = max(2, reach // 2)
    row0, row1 = rows
    col0, col1 = columns
    anchor_rows = np.arange(math.floor(row0 / spacing) - 1, math.ceil(row1 / spacing) + 2)
    anchor_cols = np.arange(math.floor(col0 / spacing) - 1, math.ceil(col1 / spacing) + 2)
    elevation = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    anchors = np.zeros((anchor_rows.size, anchor_cols.size))
    for a, anchor_row in enumerate(anchor_rows):
        centre = anchor_row * spacing
        span = np.arange(max(0, centre - reach), min(height, centre + reach + 1))
        if span.size == 0:
            continue
        for b, anchor_col in enumerate(anchor_cols):
            cols = np.arange(anchor_col * spacing - reach, anchor_col * spacing + reach + 1) % width
            heights = elevation[np.ix_(span, cols)][land[np.ix_(span, cols)]]
            if heights.size >= 4:
                low, high = np.percentile(heights, [3, 97])
                anchors[a, b] = high - low
    fine_rows = (row1 - row0) * scale
    fine_cols = (col1 - col0) * scale

    def between(count, start, first):
        at = (start + (np.arange(count) + 0.5) / scale - 0.5) / spacing - first
        index = np.clip(np.floor(at).astype(int), 0, None)
        return index, np.clip(at - index, 0.0, 1.0)

    i, ty = between(fine_rows, row0, anchor_rows[0])
    j, tx = between(fine_cols, col0, anchor_cols[0])
    down = anchors[i] * (1 - ty)[:, None] + anchors[i + 1] * ty[:, None]
    return down[:, j] * (1 - tx)[None, :] + down[:, j + 1] * tx[None, :]


def erode(elevation: np.ndarray, land: np.ndarray, drains: np.ndarray,
          cell_area: np.ndarray, km_per_cell: float, *,
          passes: int = EROSION_PASSES,
          strength: float = EROSION_STRENGTH, turn=None,
          rise=1e-3, hold=None, relief=None, floor=None) -> Dict[str, np.ndarray]:
    """Cut valleys into generated terrain with stream-power incision.

    This is the step that turns noise into a landscape. Fractal relief has
    the right statistics and the wrong *structure*: it is evenly rough
    everywhere, whereas real ground is organised into ridges and the valleys
    between them, because water cut the valleys.

    Each pass fills depressions, routes flow, and lowers every cell in
    proportion to how much catchment passes through it and how steeply it
    falls. Sediment is not tracked — this is the detachment-limited case,
    which is the right one for the uplands where the structure is most
    visible and the cheapest to solve.

    ``hold`` (a window's ``_course_hold``: metres from the ground and its
    land) lowers the surface the water is routed over, not the ground: the
    most active channels run along the courses it holds and cut their
    valleys there.

    ``relief`` is the relief round each cell (``local_relief``); without it
    the patch's own. A channel is cut by its stream power over
    ``erosion_power``, the power that cuts its share of that relief, and
    never more than INCISION_CEILING times its share: a cut set by the
    patch's own most active channels differed from one window to the next
    over the same ground.

    ``floor`` (a window's ``world_pool_floor``) gives the level the world
    holds water at over its filled hollows: each pass routes the water over
    the ground raised to it, so a hollow fills to the world's level
    wherever the patch's edge cuts it.
    """
    elevation = np.asarray(elevation, dtype=float).copy()
    land = np.asarray(land, dtype=bool)
    if not land.any() or passes <= 0:
        # Nothing to cut (open sea round a built island, say): no cell
        # drains anywhere.
        return {"elevation": elevation,
                "filled": elevation,
                "accumulation": np.zeros(elevation.shape),
                "receiver": np.full(elevation.shape, -1, dtype=np.int64)}

    if relief is None:
        relief = float(np.percentile(elevation[land], 97)
                       - np.percentile(elevation[land], 3))
    relief = np.maximum(relief, 0.0)
    reference = erosion_power(km_per_cell)
    filled = elevation
    accumulation = np.zeros(elevation.shape)
    receiver = np.full(elevation.shape, -1, dtype=np.int64)
    for step in range(int(passes)):
        _check_consumer()
        routed = elevation if hold is None else elevation - hold(elevation, land)
        if floor is not None:
            routed = np.maximum(routed, floor(routed))
        filled = fill_depressions(routed, drains, epsilon=rise, settled=True)
        flow = accumulate_flow(filled, land, np.where(land, cell_area, 0.0), turn=turn)
        accumulation = flow["accumulation"]

        slope = _steepest_descent(filled, km_per_cell)
        power = (np.maximum(accumulation, 0.0) ** STREAM_POWER_M
                 * np.maximum(slope, 0.0) ** STREAM_POWER_N)
        if not np.any(power[land] > 0.0):
            break
        # A channel at the reference power removes `strength`/passes of the
        # relief round it in one pass; each later pass's reference is a
        # little less, as the cut ground's own most active channels were.
        # The most active cut at most INCISION_CEILING times as much:
        # unbounded, a trunk river crossing steep ground was cut kilometres
        # below the sea.
        share = power / (reference * EROSION_PASS_DECAY ** step * np.maximum(relief, 1.0))
        incision = np.clip(np.minimum(share, INCISION_CEILING) * relief
                           * (strength / max(passes, 1)), 0.0, None)
        # No cell is cut below the cell it drains to, and on the last pass
        # a diagonal step's corner is opened (_no_overshoot, _diagonal_saddles).
        elevation = _no_overshoot(elevation, np.where(land, elevation - incision, elevation),
                                  flow["receiver"], land)
        if step == int(passes) - 1:
            unit = float(np.median(np.broadcast_to(cell_area, elevation.shape)[land]))
            channel = accumulation >= CHANNEL_CORNER_CELLS * unit
            elevation = _diagonal_saddles(elevation, flow["receiver"], land, channel)
        receiver = flow["receiver"]
    return {"elevation": elevation, "filled": filled,
            "accumulation": accumulation, "receiver": receiver}


def _no_overshoot(before: np.ndarray, after: np.ndarray, receiver: np.ndarray,
                  land: np.ndarray) -> np.ndarray:
    """``after`` (a pass's cut ground) with no land cell cut below the cell
    it drains to where it stood above it ``before``, solved from the outlets
    upstream, as the world's erosion is (hydrology.stream_power_surface).

    A pass cuts a window's channels far more than the fall from one cell to
    the next, and a cell falling more steeply than the next one down was cut
    below it: channel floors rose and fell from cell to cell, pit then knob,
    drawn as a chain of beads at any heading. No cell is raised."""
    flat_before = np.asarray(before, dtype=float).ravel()
    out = np.asarray(after, dtype=float).ravel().copy()
    down = np.asarray(receiver, dtype=np.int64).ravel()
    cells = np.arange(down.size)
    held = (down >= 0) & np.asarray(land, dtype=bool).ravel()
    # A cell already standing below the cell it drains to (the water
    # crosses it uphill on the ground: a World-map course held over the
    # window's fine ridges, or a filled hollow) is not cut at all. Cut, it
    # sank further below its receiver every pass, a deep pit between the
    # uncut knobs either side: a ladder of beads beside a drawn river
    # (QA116S). The knob below it is still cut, down to it.
    climbs = held & (flat_before < flat_before[np.maximum(down, 0)])
    out[climbs] = np.maximum(out[climbs], flat_before[climbs])
    held &= ~climbs
    onward = np.where(held, down, cells)
    if not held.any():
        return out.reshape(np.shape(after))
    # Hops to the cell's base by pointer jumping; each hop's cells are then
    # held together, base first.
    hops = held.astype(np.int64)
    jump = onward.copy()
    while True:
        further = jump[jump]
        if np.array_equal(further, jump):
            break
        hops = hops + hops[jump]
        jump = further
    order = np.argsort(hops, kind="stable")
    bounds = np.searchsorted(hops[order], np.arange(int(hops.max()) + 2))
    for hop in range(1, int(hops.max()) + 1):
        group = order[bounds[hop]:bounds[hop + 1]]
        out[group] = np.maximum(out[group], np.minimum(flat_before[group], out[onward[group]]))
    return out.reshape(np.shape(after))


def _diagonal_saddles(ground: np.ndarray, receiver: np.ndarray, land: np.ndarray,
                      channel: np.ndarray) -> np.ndarray:
    """``ground`` with the two land cells beside each diagonal step of the
    routing (``receiver``, flat indices) out of a ``channel`` cell lowered,
    where they stand higher, to the higher of the step's two ends.

    The water crosses the corner those two cells share. Standing above the
    channel, they closed it at every corner: a channel running diagonally
    was a string of pits touching only at their corners, drawn as a dotted
    chain of bright and dark bumps. No cell is raised. (Lowered to halfway
    down the step, a window's filled hollows no longer matched its
    neighbour's: test_downscale.py, a hollow a window's edge cuts.)"""
    flat = np.asarray(ground, dtype=float).ravel().copy()
    down = np.asarray(receiver, dtype=np.int64).ravel()
    width = np.shape(ground)[1]
    source = np.flatnonzero((down >= 0) & np.asarray(channel, dtype=bool).ravel())
    target = down[source]
    row, col = np.divmod(source, width)
    to_row, to_col = np.divmod(target, width)
    diagonal = (row != to_row) & (col != to_col)
    source, target = source[diagonal], target[diagonal]
    row, col, to_row, to_col = row[diagonal], col[diagonal], to_row[diagonal], to_col[diagonal]
    level = np.maximum(flat[source], flat[target])
    on_land = np.asarray(land, dtype=bool).ravel()
    for corner in (row * width + to_col, to_row * width + col):
        np.minimum.at(flat, corner, np.where(on_land[corner], level, np.inf))
    return flat.reshape(np.shape(ground))


class _WindowGrid:
    """A window's fine cells as the sphere grid channel_wander reads: their
    positions on the planet, their sizes and their slopes, the window's edge
    reflecting rather than wrapping."""

    def __init__(self, lat_deg: np.ndarray, lon_deg: np.ndarray, radius_km: float,
                 dlat_km: float, dlon_km: np.ndarray, origin=(0, 0), sheet=None):
        self.h, self.w = lat_deg.size, lon_deg.size
        # The first cell's row and column on the world's grid at this
        # refinement, so a cell draws the same dither in every window.
        self.row0, self.col0 = (int(value) for value in origin)
        self.radius_km = float(radius_km)
        self.dlat_km = float(dlat_km)
        self.dlon_km = np.maximum(np.asarray(dlon_km, dtype=float), 1e-6)[:, None]
        self.lat2d = np.repeat(np.deg2rad(lat_deg)[:, None], self.w, axis=1)
        self.lon2d = np.repeat(np.deg2rad(lon_deg)[None, :], self.h, axis=0)
        cos_lat = np.cos(self.lat2d)
        self.xyz = np.stack((cos_lat * np.cos(self.lon2d), cos_lat * np.sin(self.lon2d),
                             np.sin(self.lat2d)), axis=-1)
        if sheet is not None:
            # A flat world's cells lie on its plane: straight km over the
            # radius, so ``xyz * radius_km`` is where they are on the sheet.
            x_km, y_km = sheet.forward_km(np.rad2deg(self.lat2d), np.rad2deg(self.lon2d))
            self.xyz = np.stack((x_km, y_km, np.zeros_like(x_km)), axis=-1) / self.radius_km

    def gradient(self, field):
        """(d/deast, d/dnorth) per km, one-sided at the window's edge."""
        dn, de = np.gradient(np.asarray(field, dtype=float))
        return de / self.dlon_km, -dn / self.dlat_km


#: The eight neighbours clockwise from north, as (row, column) steps: the
#: order channel_wander's headings count in (sphere.Grid.neighbors8).
_COMPASS = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))


def _wandering(grid: "_WindowGrid", land: np.ndarray, seed: int):
    """The window's routing turned as the world's is (world/channel_wander.py):
    channels swing across even ground and flats, and a channel on the shore
    enters the sea there (world/settled_water._shore_mouths). Without it the
    fine routing ran in ruled parallel lines down every even slope and
    across every filled flat.

    Given the ``ground`` under the fill, the turn also draws the courses
    across each filled hollow down its own floor
    (channel_wander.flat_courses): the swing alone turned every cell of a
    flat the same way, and the courses ran ruled and side by side between
    the lakes. Only the final routing asks for it: erosion cuts next to
    nothing on a flat (the same window's hollows to a cell, either way),
    and every cell's water leaves its hollow where it did."""
    from .channel_wander import (cell_dither, flat_courses, flat_grain, swing_channels,
                                 wander_field)
    from .settled_water import _shore_mouths

    height, width = grid.h, grid.w
    index = np.arange(height * width, dtype=np.int64).reshape(height, width)
    rows, columns = np.indices((height, width))
    adjacent = np.empty((8, height * width), dtype=np.int64)
    distance = np.empty((8, height * width))
    for k, (dy, dx) in enumerate(_COMPASS):
        r, c = rows + dy, columns + dx
        inside = (r >= 0) & (r < height) & (c >= 0) & (c < width)
        adjacent[k] = np.where(inside, index[np.clip(r, 0, height - 1), np.clip(c, 0, width - 1)],
                               index).ravel()
        distance[k] = np.hypot(dy * grid.dlat_km, dx * grid.dlon_km * np.ones((1, width))).ravel() * 1000.0
    flat_land = np.asarray(land, dtype=bool).ravel()
    fixed = np.zeros(flat_land.size, dtype=bool)

    def turn(filled, receiver, ground=None):
        down = swing_channels(grid, filled, flat_land, adjacent, int(seed), receiver, fixed)
        down = _shore_mouths(down, flat_land, filled, adjacent, distance, fixed)
        if ground is None:
            return down
        grain = flat_grain(grid.xyz.reshape(-1, 3) * grid.radius_km, grid.dlat_km, int(seed))
        dither = cell_dither(rows + grid.row0, columns + grid.col0, int(seed)).ravel()
        depth = np.asarray(filled, dtype=float).ravel() - np.asarray(ground, dtype=float).ravel()
        return flat_courses(down, flat_land & (depth > 0.0), depth, grain, dither,
                            adjacent, distance, swing=wander_field(grid, int(seed), 0),
                            waters=np.where(flat_land, -1, 0))

    return turn


#: Depth of standing water, metres, on the filled ground of a world's lake
#: before a window draws it as lake.
LAKE_MIN_DEPTH_M = 0.5
#: How far past the world's lake cells a window's hollow holds water, in
#: world cells (a Gaussian's sigma), and the level of the blurred cells its
#: rounded shore is drawn at.
LAKE_SHORE_CELLS = 0.5
LAKE_SHORE_LEVEL = 0.15
#: A window's lake colour.
LAKE_RGB = np.array([86.0, 140.0, 186.0])


#: A world cell stands this far below its own filled surface before a
#: window holds water over it at the world's level (``world_pool_floor``).
WORLD_POOL_MIN_M = 1.0


def world_pool_floor(surface, coarse_elevation: np.ndarray, coarse_land: np.ndarray,
                     scale: int):
    """The level the world holds water at over the hollows it fills, as a
    function of a window's ground: the floor its water is routed over
    (-inf where it is the ground's own), or None where the world fills no
    hollow in the window.

    ``surface`` is the world's filled hydrology surface on the window's
    cells (``hydrology_filled_elevation_m``). A window's own fill drains
    every hollow through its nearest way out, and its edge is a way out at
    whatever height its edge cell has: a wide hollow cut by one tile's edge
    drained there and filled no higher, while the tile beside it filled the
    same hollow to its real outlet, tens of metres apart. The world solved
    the hollow whole, so its level is every window's: the fine ground below
    it in the world's pooled cells, and the ground joined to that below it
    within a cell of them, is raised to it, and the window's fill settles
    the rest. Raised only within the pooled cells, a fine dip in the cell
    beside one was a cliff the height of the hollow's water, and the cut
    below it differed from tile to tile.
    """
    if surface is None:
        return None
    import cv2

    surface = np.asarray(surface, dtype=float)
    pooled = (np.asarray(coarse_land, dtype=bool)
              & (surface - np.asarray(coarse_elevation, dtype=float) > WORLD_POOL_MIN_M))
    if not pooled.any():
        return None
    level = np.where(pooled, surface, -np.inf).astype(np.float32)
    # The cells round a hollow take the highest level beside them.
    beside = cv2.dilate(level, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_REPLICATE)
    reach = _expand(np.where(pooled, level, beside), scale).astype(float)
    core = _expand(pooled, scale).astype(bool)
    known = np.isfinite(reach)
    # Over the pooled cells the water stands at the level; across the ring
    # round them it fades back to the ground with the distance from them,
    # rounded at their corners. Held at the level to the ring's outer edge,
    # the raised water ended there in a cliff along a saved cell's edge, and
    # the window's erosion cut a straight trench at its foot: a zoomed World
    # map drew dead-straight dotted grooves round a hollow's cells (QA116S).
    distance = cv2.distanceTransform((~core).astype(np.uint8), cv2.DIST_L2, 5)
    weight = np.clip(1.0 - distance / (scale + 1.0), 0.0, 1.0).astype(float)

    def floor(ground):
        ground = np.asarray(ground, dtype=float)
        under = known & (ground < reach)
        count, labels = cv2.connectedComponents(under.astype(np.uint8), connectivity=4)
        joined = np.zeros(count, dtype=bool)
        joined[np.unique(labels[under & core])] = True
        joined[0] = False
        held = np.where(known, ground + weight * (np.where(known, reach, 0.0) - ground), -np.inf)
        return np.where(joined[labels], held, -np.inf)

    return floor


def standing_lakes(coarse_lake, elevation: np.ndarray, filled: np.ndarray,
                   land: np.ndarray, scale: int, surface=None) -> np.ndarray:
    """The world's lakes on a window's ground: the ground below each lake's
    surface in and about the world's lake cells, so the shore follows the
    window's own relief rather than the world's cell edges. Water stands
    within LAKE_SHORE_CELLS of the lake's cells, their outline rounded so no
    shore runs along a cell edge, wherever it joins the water over the
    lake's own cells. A window of a world without lakes has none.

    ``surface`` is the world's lake surface on its cells (its filled
    hydrology surface, ``hydrology_filled_elevation_m``), read on to the
    cells beside each lake; without it, the window's own fill (``filled``).
    The window's fill spilled a hollow running past its edge out there, and
    a lake stood on one side of a tile's edge and not the other: every
    window reads the world's surface alike.
    """
    if coarse_lake is None:
        return np.zeros(elevation.shape, dtype=bool)
    import cv2

    core = np.asarray(coarse_lake, dtype=float) > 0.5
    if not core.any():
        return np.zeros(elevation.shape, dtype=bool)
    inside = _expand(core, scale).astype(bool)
    shore = cv2.GaussianBlur(inside.astype(np.float32), (0, 0), max(LAKE_SHORE_CELLS * scale, 0.5),
                             borderType=cv2.BORDER_REPLICATE) > LAKE_SHORE_LEVEL
    if surface is None:
        level = np.asarray(filled, dtype=float)
    else:
        # Each lake's surface carried a cell on round it, the higher of two
        # lakes' where they meet.
        held = np.where(core, np.asarray(surface, dtype=float), -np.inf).astype(np.float32)
        carried = cv2.dilate(held, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_REPLICATE)
        level = _expand(np.where(core, held, carried), scale).astype(float)
    wet = land & shore & (level - np.asarray(elevation, dtype=float) > LAKE_MIN_DEPTH_M)
    count, labels = cv2.connectedComponents(wet.astype(np.uint8), connectivity=8)
    joined = np.zeros(count, dtype=bool)
    joined[np.unique(labels[wet & inside])] = True
    joined[0] = False
    return joined[labels]


def _steepest_descent(field: np.ndarray, km_per_cell: float) -> np.ndarray:
    """Largest downhill gradient out of every cell, dimensionless."""
    height, width = field.shape
    padded = np.full((height + 2, width + 2), np.inf)
    padded[1:-1, 1:-1] = field
    best = np.zeros(field.shape)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            neighbour = padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
            distance = math.hypot(dy, dx) * max(km_per_cell, 1e-6) * 1000.0
            drop = np.where(np.isfinite(neighbour),
                            (field - neighbour) / distance, 0.0)
            np.maximum(best, drop, out=best)
    return best


def _neighbours(mask: np.ndarray, corners: bool = True) -> np.ndarray:
    """How many of each cell's eight neighbours (four with `corners` off)
    are set; the window's edge counts as unset."""
    padded = np.pad(np.asarray(mask, dtype=bool), 1)
    rows, cols = padded.shape
    return sum(padded[1 + dy:rows - 1 + dy, 1 + dx:cols - 1 + dx].astype(np.int8)
               for dy in (-1, 0, 1) for dx in (-1, 0, 1)
               if (dy or dx) and (corners or not (dy and dx)))


def sink_islets(elevation: np.ndarray, scale: int, *, sea_level: float,
                coarse_land: np.ndarray, held: np.ndarray, shaped=None):
    """Sink the land cells that stand alone in a parent sea cell.

    A fine cell of land with no land among its eight neighbours, over a cell
    the world holds as sea, is the generated relief's finest octave poking
    through the water, not an island the world has; drawn, every one is a
    dark dot along the coast. Each is put a metre under the sea and its
    height given to the sea cells of its own parent cell, in proportion to
    the depth each has to spare, so every parent cell's mean stays exact and
    no new land rises. The coast forms' own islands (barriers, spits, cays
    and motus) and what they hold are left alone, as is a parent cell whose
    sea has too little depth to take the height. Returns the ground and the
    number of cells sunk.
    """
    from .regional_coasts import drawn_land

    z = np.asarray(elevation, dtype=float)
    land = (z > sea_level) | held
    alone = (land & (_neighbours(land) == 0) & ~held
             & _expand(~coarse_land, scale).astype(bool))
    fixed = np.zeros(z.shape, dtype=bool)
    if shaped is not None:
        alone &= ~drawn_land(shaped.kind)
        if shaped.hold is not None:
            fixed |= shaped.hold
        fixed |= shaped.water
    alone &= ~fixed
    if not alone.any():
        return z, 0
    floor = sea_level - 1.0
    excess = np.where(alone, z - floor, 0.0)
    room = np.where(~land & ~fixed, np.maximum(floor - z, 0.0), 0.0)
    owed = _block_mean(excess, scale)
    spare = _block_mean(room, scale)
    # A parent cell that cannot take its islets' height keeps them.
    able = _expand((owed > 0.0) & (spare >= owed), scale).astype(bool)
    share = _expand(np.where(spare > 0.0, owed / np.maximum(spare, 1e-12), 0.0), scale)
    out = np.where(able & alone, floor, z)
    out = np.where(able & (room > 0.0), z + room * share, out)
    return out, int((able & alone).sum())


def _crisp_band(edges, coarse_land, row0, col0, lat_step, lon_step, scale, radius_km):
    """A window's fine cells held to the crisp island edges near them, or
    None: ``land`` and ``sea`` (each side within
    world.crisp_coasts.EDGE_BAND_CELLS world cells of an edge, over parent
    cells that agree with it), ``use`` (both) and ``zone`` (the parent cells
    they touch and those beside them, where no coast form is drawn)."""
    if not edges:
        return None
    from .crisp_coasts import EDGE_BAND_CELLS, agreement, edge_field
    from .regional_refinement_geometry import _neighbourhood
    rows, cols = coarse_land.shape
    coarse_lat = 90.0 - (row0 + np.arange(rows) + 0.5) * lat_step
    coarse_lon = -180.0 + (col0 + np.arange(cols) + 0.5) * lon_step
    fine_lat = 90.0 - (row0 + (np.arange(rows * scale) + 0.5) / scale) * lat_step
    fine_lon = -180.0 + (col0 + (np.arange(cols * scale) + 0.5) / scale) * lon_step
    band_km = EDGE_BAND_CELLS * math.pi * float(radius_km) * lat_step / 180.0
    signed = edge_field(fine_lat[:, None], fine_lon[None, :], edges, radius_km, band_km)
    if signed is None:
        return None
    agree = _expand(_neighbourhood(agreement(coarse_lat, coarse_lon, coarse_land, edges),
                                   np.min), scale).astype(bool)
    use = np.isfinite(signed) & agree
    if not use.any():
        return None
    touched = _block_mean(use.astype(float), scale) > 0.0
    return {"land": use & (signed > 0.0), "sea": use & ~(signed > 0.0), "use": use,
            "zone": _neighbourhood(touched, np.max)}


def _window_slice(bounds, height, width, scale_deg_lat, scale_deg_lon,
                  margin):
    """Coarse index bounds for a lat/lon window, plus its margin."""
    lat1, lat0, lon0, lon1 = bounds
    row0 = int(math.floor((90.0 - lat1) / scale_deg_lat)) - margin
    row1 = int(math.ceil((90.0 - lat0) / scale_deg_lat)) + margin
    col0 = int(math.floor((lon0 + 180.0) / scale_deg_lon)) - margin
    col1 = int(math.ceil((lon1 + 180.0) / scale_deg_lon)) + margin
    row0, row1 = max(0, row0), min(height, row1)
    return row0, row1, col0, col1


def _world_inflow(fields, rows, columns, height, width, scale, planet_radius_km,
                  fine_elevation, fine_land, rim, margin=MARGIN_CELLS, sheet=None) -> np.ndarray:
    """The land the world's rivers drain beyond a window, in square
    kilometres at the fine cell where it joins them; zeros without the
    world's routing (``drainage_km2`` and ``channel_receiver``, or
    ``flow_receiver_a``).

    A window's water is gathered inside it, so a great river crossing it
    used to begin at its edge with nothing upstream: drawn as a brook, or
    not at all, where the World map draws a trunk river. Each world cell of
    the padded window drains its own land and what the window's cells
    upstream of it bring (a lake's cells its whole water, once); whatever
    more the world says it drains came from beyond: a river entering, a
    lake fed from outside letting out (``lake_id`` tells a lake's cells
    apart). That excess, where it is more than ``INFLOW_MIN_CELLS`` cells'
    land, joins at the lowest dry fine cell of the cell on the world's
    course one short of the reported window (``margin`` world cells in), or
    ``INFLOW_STEPS`` cells in where the course does not reach it: let in at
    the padded edge, a trunk's water could take the fine ground's way out
    of the margin, and the plate drew the river the World map draws as a
    brook. A river that left the window and comes back brings back only
    what it gathered outside.
    """
    out = np.zeros(fine_elevation.shape)
    drainage = fields.get("drainage_km2")
    receiver = fields.get("channel_receiver")
    if receiver is None:
        receiver = fields.get("flow_receiver_a")
    if receiver is None or drainage is None:
        return out
    shape = (len(rows), len(columns))
    flat_cells = (np.asarray(rows)[:, None] * width + np.asarray(columns)[None, :]).reshape(-1)
    world_receiver = np.asarray(receiver).reshape(-1).astype(np.int64)
    world_drainage = np.nan_to_num(np.asarray(drainage, dtype=float).reshape(-1))
    if world_receiver.size != height * width or world_drainage.size != height * width:
        return out
    local = {int(cell): k for k, cell in enumerate(flat_cells)}
    count = flat_cells.size
    drains_to = np.array([local.get(int(world_receiver[cell]), -1) for cell in flat_cells])
    area = world_drainage[flat_cells]
    lake = fields.get("lake")
    lake = (np.zeros(count, dtype=bool) if lake is None
            else np.asarray(lake).reshape(-1)[flat_cells] > 0.5)
    lat = np.deg2rad(90.0 - (np.asarray(rows) + 0.5) * 180.0 / height)
    cell_km2 = ((math.pi * planet_radius_km / height) * (2.0 * math.pi * planet_radius_km / width)
                * np.cos(lat))[:, None] * np.ones(shape)
    if sheet is not None:
        # A flat world's cells are one size at every row.
        cell_km2 = np.full(shape, sheet.cell_km2(height, width))
    cell_km2 = cell_km2.reshape(-1)
    # What the window's own cells bring each cell. Every cell of a lake
    # carries the whole lake's water toward its outlet, so a cell fed from a
    # lake is brought the lake once, not once for each lake cell beside it.
    brought = np.zeros(count)
    fed = drains_to >= 0
    np.add.at(brought, drains_to[fed & ~lake], area[fed & ~lake])
    from_lake = np.zeros(count)
    np.maximum.at(from_lake, drains_to[fed & lake], area[fed & lake])
    brought += from_lake
    excess = np.where(lake, 0.0, area - cell_km2 - brought)
    # A lake fed from beyond the window (a lake upstream of it, its own
    # shore outside) lets the difference out where its water leaves it.
    lake_id = fields.get("lake_id")
    # Where each lake's water leaves it, by the lake's cell: a river's course
    # runs on through a lake to its outlet.
    lake_exit = {}
    if lake.any() and lake_id is not None and np.size(lake_id) == height * width:
        ids = np.asarray(lake_id).reshape(-1)[flat_cells].astype(np.int64)
        for key in np.unique(ids[lake]):
            members = lake & (ids == key)
            onward = drains_to[members]
            leaves = onward[(onward >= 0)]
            leaves = leaves[~lake[leaves]]
            if leaves.size == 0:
                continue
            for member in np.flatnonzero(members):
                lake_exit[int(member)] = int(np.bincount(leaves).argmax())
            into = fed & np.isin(drains_to, np.flatnonzero(members)) & ~members
            own = float(area[into & ~lake].sum())
            for other in np.unique(ids[into & lake]):
                own += float(area[into & lake & (ids == other)].max())
            gathered = float(area[members].max()) - own - float(cell_km2[members].sum())
            excess[int(np.bincount(leaves).argmax())] += max(gathered, 0.0)
    # A river back from outside the window brings back what it took out.
    for k in np.flatnonzero((drains_to < 0) & ~lake):
        cursor = int(world_receiver[flat_cells[k]])
        for _step in range(4 * MARGIN_CELLS):
            if cursor < 0:
                break
            onward = int(world_receiver[cursor])
            if onward in local:
                excess[local[onward]] -= area[k]
                break
            cursor = onward
    def reported(cell):
        i, j = divmod(int(cell), shape[1])
        return margin <= i < shape[0] - margin and margin <= j < shape[1] - margin

    for k in np.flatnonzero(excess > INFLOW_MIN_CELLS * cell_km2):
        course = [int(k)]
        crossed = 0
        for _step in range(4 * margin + INFLOW_STEPS):
            onward = int(drains_to[course[-1]])
            if reported(course[-1]) or onward < 0:
                break
            if lake[onward]:
                # On across the lake, from its outlet: let in above it, a
                # trunk could take the fine ground's way round it.
                if onward not in lake_exit or lake_exit[onward] in course:
                    break
                onward = lake_exit[onward]
                crossed = len(course)
            course.append(onward)
        if len(course) > 1 and reported(course[-1]):
            entered = course[max(len(course) - 2, crossed, min(INFLOW_STEPS, len(course) - 1))]
        else:
            entered = course[max(crossed, min(INFLOW_STEPS, len(course) - 1))]
        i, j = divmod(int(entered), shape[1])
        block = (slice(i * scale, (i + 1) * scale), slice(j * scale, (j + 1) * scale))
        dry = fine_land[block] & ~rim[block]
        if not dry.any():
            continue
        heights = np.where(dry, fine_elevation[block], np.inf)
        a, b = np.unravel_index(int(np.argmin(heights)), heights.shape)
        out[i * scale + a, j * scale + b] += float(excess[k])
    return out


def window_courses(world_dir: str, bounds, height: int, width: int,
                   radius_km: float, margin: int = MARGIN_CELLS) -> Optional[Dict[str, Any]]:
    """The World map's drawn river courses round a window (``bounds`` with
    its ``margin``), as a region's crop carries them
    (continent_terrain.world_courses), or None without any. Only the reaches
    with a cell in the padded window are drawn, with two rings of the
    reaches they join, whose first and last legs bend their ends: each
    course is then the one the World map draws. A course entering a lake
    runs on across it to the reach leaving it."""
    import os
    from types import SimpleNamespace

    from .continent_terrain import courses_near, world_courses
    from .manifest import read_json
    from .upsample import saved_river_reaches

    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    raw = graph.get("river_reaches") or []
    if not raw:
        return None
    row0, row1, col0, col1 = _window_slice(bounds, height, width, 180.0 / height,
                                           360.0 / width, margin)
    wanted = set()
    for reach in raw:
        cells = np.asarray(reach.get("cells") or [], dtype=np.int64)
        if reach.get("id") is None or not cells.size:
            continue
        rows, cols = np.divmod(cells, width)
        if np.any((rows >= row0) & (rows < row1) & (np.mod(cols - col0, width) < col1 - col0)):
            wanted.add(int(reach["id"]))
    if not wanted:
        return None
    by_id = {int(reach["id"]): reach for reach in raw if reach.get("id") is not None}
    for _ring in range(2):
        for key in list(wanted):
            reach = by_id.get(key) or {}
            wanted.add(int(reach.get("downstream_reach", -1)))
            wanted.update(int(value) for value in reach.get("upstream_reaches") or [])
    wanted.discard(-1)
    del graph, raw, by_id

    def select(reaches):
        return [reach for reach in reaches
                if reach.get("id") is not None and int(reach["id"]) in wanted]

    latitude = np.radians(90.0 - (np.arange(height) + 0.5) * (180.0 / height))
    grid = SimpleNamespace(
        w=width, h=height, dlat_km=math.pi * radius_km / height,
        dlon_km=np.broadcast_to(np.maximum(2.0 * math.pi * radius_km / width * np.cos(latitude),
                                           1e-6)[:, None], (height, width)))
    onward = None
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        if "channel_receiver" in data.files:
            onward = np.asarray(data["channel_receiver"]).reshape(-1).astype(np.int64)
    if onward is not None and onward.size != height * width:
        onward = None
    reaches = []
    for reach in saved_river_reaches(world_dir, grid, select=select, as_lists=False):
        # A river runs on across the lake it enters to the reach leaving it
        # (river_course.lake_crossing), as a drawing that hides the lake
        # draws it: a course held to the shore ended in a hollow.
        crossing = reach.get("lake_crossing_xy")
        geometry = reach.get("geometry_xy")
        if geometry is None or len(geometry) < 2:
            continue
        geometry = np.asarray(geometry, dtype=float)
        if crossing is not None and crossing is not False and len(crossing) >= 2:
            geometry = np.vstack((geometry, np.asarray(crossing, dtype=float)[1:]))
        elif reach.get("path") is not None and len(reach["path"]) >= 1 and onward is not None:
            # A course ending in a lake (or the sea) runs on to the centre
            # of the cell its water goes to, into the water: held short of
            # it, a trunk's water was walled off from the lake by the
            # shore's few fine cells.
            last = int(np.asarray(reach["path"]).reshape(-1)[-1])
            ends = []
            if int(reach.get("downstream_reach", -1)) < 0 and onward[last] >= 0:
                ends = [last, int(onward[last])]
            for cell in ends:
                row, col = divmod(cell, width)
                end = np.array([col + 0.5, row + 0.5])
                end[0] += width * round((geometry[-1, 0] - end[0]) / width)
                if np.hypot(*(geometry[-1] - end)) > 0.25:
                    geometry = np.vstack((geometry, end))
        reaches.append({**reach, "geometry_xy": geometry})
    courses = world_courses(reaches, height, width)
    # Each course's channel, its sinuosity and bankfull width, for drawing
    # its meanders on the window (``held_channels``): in the order
    # world_courses keeps the courses.
    courses["forms"] = [[float(reach.get("sinuosity_target", 1.0) or 1.0),
                         float(reach.get("bankfull_width_m", 0.0) or 0.0)]
                        for reach in reaches
                        if reach.get("path") is not None and len(reach["path"]) >= 2]
    return courses_near(courses, row0, row1, col0 % width, col1 - col0)


def held_channels(courses, rows, columns, width: int, scale: int, shape):
    """The channel of the World map's course held through each of a
    window's fine cells (``window_courses`` ``forms``): ``(sinuosity,
    bankfull width m)`` rasters, zero off the courses (the widest where two
    meet); None without courses or forms. A trunk the window draws along
    one meanders as that river does (river_course.meander_form) rather than
    following the World map's course straight where it runs straight."""
    forms = (courses or {}).get("forms")
    if not courses or not courses.get("starts") or forms is None:
        return None
    rows = np.asarray(rows)
    columns = np.asarray(columns)
    point_rows = np.asarray(courses["rows"], dtype=float)
    point_cols = np.asarray(courses["cols"], dtype=float)
    y = np.floor((point_rows + 0.5 - int(rows[0])) * scale).astype(np.int64)
    x = np.floor(np.mod(point_cols + 0.5 - int(columns[0]), width) * scale).astype(np.int64)
    sinuosity = np.zeros(shape, dtype=np.float32)
    channel = np.zeros(shape, dtype=np.float32)
    starts = list(courses["starts"]) + [point_rows.size]
    for index, (a, b) in enumerate(zip(starts[:-1], starts[1:])):
        r, c = y[a:b], x[a:b]
        keep = (r >= 0) & (r < shape[0]) & (c >= 0) & (c < shape[1])
        if not keep.any():
            continue
        r, c = r[keep], c[keep]
        wider = channel[r, c] < forms[index][1]
        sinuosity[r[wider], c[wider]] = forms[index][0]
        channel[r[wider], c[wider]] = forms[index][1]
    return sinuosity, channel


def _course_hold(courses, rows, columns, width: int, scale: int, shape, sea_level: float):
    """How far a window's routing surface is lowered along the World map's
    drawn courses (``window_courses``), as a function of the ground and its
    land, which gives metres on the window's fine cells; None without any
    course in the window.

    As a region's tiles hold theirs (continent_hydrology ``_course_hold``),
    a corridor half a world cell either side of each course, fading as the
    square of the distance from it, keeps a river the world carries in its
    valley: there the height above the sea shrinks by up to
    ``COURSE_HOLD_SHARE``, so the ground's order is kept and nothing sinks
    past the sea to pour out at the rim. Each course's own cells are then
    lowered to the least the corridor stands anywhere upstream along it,
    each a little below the last, so the surface never rises down a course:
    the fine relief laid over a world cell rose and fell along it, and a
    trunk entering the window, held only by the corridor, ran up its own
    course or a tributary's to the window's rim; and over a lowland a few
    metres above the sea it ran as readily up a level corridor as down.
    The window's erosion and routing run on the ground less the hold, so a
    trunk keeps to the World map's course through the fine ridges and
    hollows that would send it out of the margin or spill it the other way,
    while every tributary is the window's own."""
    from .regional_refinement_hydrology import corridor_depth

    if not courses or not courses.get("starts"):
        return None
    rows = np.asarray(rows)
    columns = np.asarray(columns)
    row0, col0 = int(rows[0]), int(columns[0])
    point_rows = np.asarray(courses["rows"], dtype=float)
    point_cols = np.asarray(courses["cols"], dtype=float)
    # Fine positions: a world cell's centre is at whole numbers.
    y = (point_rows + 0.5 - row0) * scale
    x = np.mod(point_cols + 0.5 - col0, width) * scale
    inside = (y > -scale) & (y < shape[0] + scale) & (x < shape[1] + scale)
    starts = list(courses["starts"]) + [point_rows.size]
    fixed = []
    lines = []
    for a, b in zip(starts[:-1], starts[1:]):
        cy, cx = y[a:b], x[a:b]
        # A step from one point to the next of a course, both in the window;
        # one wrapped across the window's columns (the seam) is no step.
        step = (inside[a:b - 1] & inside[a + 1:b]
                & (np.hypot(np.diff(cy), np.diff(cx)) < 2.0 * scale))
        fixed.extend(((float(cy[k]), float(cx[k])), (float(cy[k + 1]), float(cx[k + 1])), 1.0)
                     for k in np.flatnonzero(step))
        # The course's own cells, upstream first, every third of a cell or
        # closer, each leg sampled from its own ends: sampled from where the
        # run entered the window, two windows drew a course through
        # different cells and held each other's banks a valley deep.
        for run in np.split(np.arange(b - a), np.flatnonzero(~step) + 1):
            if run.size < 2:
                continue
            legs = np.hypot(np.diff(cy[run]), np.diff(cx[run]))
            counts = np.maximum((legs * 3.0).astype(np.int64), 1)
            leg = np.repeat(np.arange(legs.size), counts)
            t = (np.arange(leg.size) - np.repeat(np.cumsum(counts) - counts, counts)) / counts[leg]
            t = np.append(t, 1.0)
            leg = np.append(leg, legs.size - 1)
            r = np.floor(cy[run][leg] + (cy[run][leg + 1] - cy[run][leg]) * t).astype(np.int64)
            c = np.floor(cx[run][leg] + (cx[run][leg + 1] - cx[run][leg]) * t).astype(np.int64)
            keep = (r >= 0) & (r < shape[0]) & (c >= 0) & (c < shape[1])
            r, c = r[keep], c[keep]
            if r.size < 2:
                continue
            # Edge to edge: the fill (fill_depressions) joins a cell to its
            # four edge neighbours only, so a diagonal step goes by the cell
            # beside both.
            corner = (np.abs(np.diff(r)) == 1) & (np.abs(np.diff(c)) == 1)
            r = np.insert(r, np.flatnonzero(corner) + 1, r[:-1][corner])
            c = np.insert(c, np.flatnonzero(corner) + 1, c[1:][corner])
            cells = r * shape[1] + c
            cells = cells[np.concatenate(([True], np.diff(cells) != 0))]
            lines.append(cells)
    if not fixed:
        return None
    still = np.zeros(shape)
    from .regional_refinement_settings import CORRIDOR_DEPTH_FLOOR_M
    closeness = corridor_depth(shape, [], scale, still, None, warp_noise=(still, still),
                               fixed=fixed) / CORRIDOR_DEPTH_FLOOR_M

    def hold(elevation, land):
        ground = np.asarray(elevation, dtype=float)
        above = ground - sea_level
        # Heights above the sea shrink toward it in the corridors, so their
        # order is kept and nothing is lowered past the sea; the window's
        # draining rim keeps its ground.
        held = np.where(above > 0.0, above * (1.0 - COURSE_HOLD_SHARE * closeness), above)
        held[0, :] = above[0, :]
        held[-1, :] = above[-1, :]
        held[:, 0] = above[:, 0]
        held[:, -1] = above[:, -1]
        flat = held.reshape(-1)
        flat_land = np.asarray(land, dtype=bool).reshape(-1)
        # Until nothing moves, so a course lowered where another joins or
        # crosses it is lowered on below. Each cell stands a little below
        # the last, never past the sea while above it.
        for _ in range(8):
            before = flat.copy()
            for cells in lines:
                cells = cells[flat_land[cells]]
                if cells.size < 2:
                    continue
                lowest = np.minimum.accumulate(flat[cells])
                steps = np.arange(cells.size)
                level = np.where(lowest > 0.0, lowest * np.exp(-COURSE_STEP_FALL * steps),
                                 lowest - 1e-3 * steps)
                flat[cells] = np.minimum(flat[cells], level)
            if np.array_equal(before, flat):
                break
        return np.where(land, above - held, 0.0)

    return hold


def _window_biomes(fields, window, cfg, coarse_biome, elevation, land, lake, temp, precip,
                   built, shaped, months, fine_lat, warp) -> np.ndarray:
    """The biomes of a window's refined ground, as a child map draws its own
    (world/regional_refinement_simulation.py _downscale_biomes): each fine
    cell takes the parent biome nearby whose climate is nearest its own, on
    its own side of the polar line, with the tree line read off the fine
    relief and the sea by depth. ``months`` gives a saved warmest or
    coldest month's temperature on the fine ground."""
    from .biomes import BIOME_INDEX
    from .regional_coasts import REEF_KINDS
    from .regional_refinement_simulation import _downscale_biomes

    scale = int(window["factor"])
    climate = {"temp_annual": temp}
    for name in ("temp_warmest", "temp_coldest"):
        value = months(name)
        if value is not None:
            climate[name] = value
    lake = np.zeros(land.shape, dtype=bool) if lake is None else np.asarray(lake, dtype=bool)
    # A salt pan keeps its place as a child map's does: the parent's pans
    # interpolated, nudged into the fine hollows and off the rises.
    coarse_pan = (np.asarray(coarse_biome) == BIOME_INDEX["salt_pan"]).astype(float)
    pan = np.zeros(land.shape, dtype=bool)
    if coarse_pan.any():
        rows, cols = window["rows"], window["cols"]
        coarse_z = np.asarray(fields["elevation"], dtype=float)[np.ix_(rows, cols)]
        hollow = ((_bilinear(coarse_z, scale) - elevation)
                  / (2.0 * _smooth_relief(coarse_z, scale) * DETAIL_FRACTION + 50.0))
        pan = land & ~lake & (_bilinear(coarse_pan, scale) + 0.5 * np.clip(hollow, -1.0, 1.0) > 0.5)
    reefs = None
    if fields.get("reef_kind") is not None:
        reefs = (np.zeros(land.shape, dtype=bool) if shaped is None
                 else np.isin(shaped.kind, REEF_KINDS))
    return _downscale_biomes(fields, window, cfg, elevation, land, lake, climate, precip,
                             fine_lat, None, pan=pan, reefs=reefs, built=built, warp=warp)


def downscale_window(fields: Mapping[str, np.ndarray], *, bounds,
                     scale: int, seed: int, planet_radius_km: float = 6100.0,
                     lapse_c_per_km: float = 6.2,
                     sea_level_m: float = 0.0,
                     margin: int = MARGIN_CELLS, cfg=None,
                     edges=None, biomes: bool = True,
                     courses: Optional[Mapping[str, Any]] = None,
                     sheet=None) -> Dict[str, Any]:
    """Re-simulate one lat/lon window at `scale` times the global resolution.

    `fields` needs `elevation` and may carry `temp_annual`, `precip_annual`,
    `wind_u` and `wind_v`. `bounds` is (lat_north, lat_south, lon_west,
    lon_east) in degrees. `edges` are the world's crisp island edges
    (world/crisp_coasts.py edge_shapes): within a cell and a half of one the
    window's coast is the edge itself. With ``biomes`` and the world's
    ``biome_id``, the result carries the biomes of the refined ground.
    ``courses`` are the World map's drawn river courses round the window
    (``window_courses``): its erosion and routing hold its rivers along them
    (``_course_hold``).

    ``sheet`` is a flat world's sheet (world/planar_grid.py ``Sheet``,
    docs/design/flat-worlds.md section 15): its frame degrees are linear,
    so every fine cell is the sheet's cell over ``scale`` at any row (no
    ``cos(latitude)``), and the channels' swing reads straight km. None, a
    globe's or a disc's window, is the code it was.
    """
    _check_consumer()
    if int(scale) not in ALLOWED_SCALES:
        raise ValueError(
            f"scale must be one of {ALLOWED_SCALES}, not {scale!r}")
    scale = int(scale)
    elevation = np.asarray(fields["elevation"], dtype=float)
    height, width = elevation.shape
    lat_step = 180.0 / height
    lon_step = 360.0 / width

    row0, row1, col0, col1 = _window_slice(
        bounds, height, width, lat_step, lon_step, margin)
    if row1 - row0 < 2:
        raise ValueError("The window is too short to re-simulate")
    columns = np.arange(col0, col1) % width
    rows = np.arange(row0, row1)
    if columns.size < 2:
        raise ValueError("The window is too narrow to re-simulate")

    def take(name):
        field = fields.get(name)
        if field is None:
            return None
        return np.asarray(field, dtype=float)[np.ix_(rows, columns)]

    coarse_elevation = elevation[np.ix_(rows, columns)]
    sea = float(sea_level_m)
    rng = _rng(seed, bounds[0], bounds[2], scale)
    # The coast guard, as a child map's (world/regional_coasts.py): a cell
    # whose parent and its eight neighbours are land stays land, one whose
    # are all sea stays sea; the coast band between is free, and draws the
    # sub-cell coast the world saved there.
    from . import built_islands
    from . import regional_coasts as coasts
    from .regional_refinement_geometry import _neighbourhood
    saved_land = take("land")
    coarse_land = (coarse_elevation > sea) if saved_land is None else saved_land > 0.5
    # A built island is simulated as the sea it stands in and then stood on
    # it at its height (world/built_islands.py): flat, walled, sealed.
    platform = built_islands.saved_platform(take("biome_id"), coarse_land)
    platform_z = coarse_elevation
    if platform is not None:
        coarse_elevation = built_islands.ground_without(coarse_elevation, platform)
        coarse_land = coarse_land & ~platform
    keep_land = _expand(_neighbourhood(coarse_land, np.min), scale).astype(bool)
    keep_sea = _expand(~_neighbourhood(coarse_land, np.max), scale).astype(bool)
    window = {"rows": rows, "cols": columns, "factor": scale}
    coast = coasts.coarse_fields(fields, window)
    if coast is not None and platform is not None:
        coast = coasts.without_wall(coast, built_islands.wall_zone(platform))
    # A crisp island's edge (world/crisp_coasts.py): land on its land side and
    # sea on the other, within a cell and a half of it where the world agrees,
    # with no generated coast, worn shore or coast form there.
    crisp = _crisp_band(edges, coarse_land, row0, col0, lat_step, lon_step, scale,
                        planet_radius_km)
    if crisp is not None:
        keep_land = (keep_land & ~crisp["sea"]) | crisp["land"]
        keep_sea = (keep_sea & ~crisp["land"]) | crisp["sea"]
        if coast is not None:
            coast = coasts.without_wall(coast, crisp["zone"])
    flat = np.ones(coarse_elevation.shape[0] * scale)
    fine_shape = (coarse_elevation.shape[0] * scale, coarse_elevation.shape[1] * scale)

    def lattice(salt, octaves, start_cells=1.0):
        # Generated detail on the world's lattice, not the window's: two
        # windows that overlap draw the same ground there (lattice_noise).
        return lattice_noise(seed, salt, row0, col0, fine_shape, scale, octaves, start_cells)

    def worn(detail, relief):
        shaped_detail = coasts.worn_detail(
            coast, coarse_land, keep_land, keep_sea, detail, relief,
            None, scale, flat, pattern=lattice(WEAR_SALT, 2))
        return detail if shaped_detail is None else shaped_detail

    refined = refine_elevation(coarse_elevation, scale, rng,
                               shape_detail=None if coast is None else worn,
                               noise=lattice(RELIEF_SALT, max(1, int(round(math.log2(scale))) + 2)))
    fine_elevation = refined["elevation"]
    # A hollow below the datum the world holds as land (world/sea_basins.py)
    # -- a dry depression or a terminal lake's basin -- stays land here.
    held = (np.zeros(fine_elevation.shape, dtype=bool) if saved_land is None else
            _expand(coarse_land & (coarse_elevation <= sea), scale).astype(bool))
    fine_elevation = coasts.guard(fine_elevation, keep_land=keep_land, keep_sea=keep_sea,
                                  held=held, sea_level=sea)
    fine_land = (fine_elevation > sea) | held

    km_per_cell = (math.pi * float(planet_radius_km) / height) / scale
    if sheet is not None:
        # The sheet's cells: one size north-south and east-west at any row.
        km_per_cell = sheet.dy_km(height) / scale
        dx_cell_km = sheet.dx_km(width) / scale

    # Hydrology on the refined surface. The rim of the padded window drains
    # outward, which is why the margin exists: the treatment never reaches
    # the region actually reported.
    rim = np.zeros(fine_elevation.shape, dtype=bool)
    rim[0, :] = rim[-1, :] = True
    rim[:, 0] = rim[:, -1] = True
    drains = (~fine_land) | rim

    cell_area = km_per_cell ** 2 * np.cos(np.deg2rad(np.clip(
        np.linspace(90.0 - row0 * lat_step,
                    90.0 - row1 * lat_step,
                    fine_elevation.shape[0]), -89.9, 89.9)))[:, None]
    cell_area = np.broadcast_to(cell_area, fine_elevation.shape).copy()
    if sheet is not None:
        cell_area = np.full(fine_elevation.shape, km_per_cell * dx_cell_km)

    # The fine cells on the planet, for the channels' swing: the same field
    # as the world's (seeded by the world, read off the sphere), so a window
    # wanders as the world map does.
    fine_rows = fine_elevation.shape[0]
    fine_lat = 90.0 - (row0 + (np.arange(fine_rows) + 0.5) / scale) * lat_step
    fine_lon = -180.0 + (col0 + (np.arange(fine_elevation.shape[1]) + 0.5) / scale) * lon_step
    window_grid = _WindowGrid(
        fine_lat, fine_lon, planet_radius_km, km_per_cell,
        km_per_cell * (lon_step / lat_step) * np.cos(np.deg2rad(np.clip(fine_lat, -89.9, 89.9)))
        if sheet is None else np.full(fine_rows, dx_cell_km),
        origin=(row0 * scale, (col0 % width) * scale), sheet=sheet)
    # Water crossing a filled flat took the shortest way out, and the fill's
    # even rise made that a ruled line, several side by side. The rise is
    # varied by a smooth grain a few cells across, so a course across a flat
    # wanders as one down a slope does; every flat still drains out.
    # On the world's lattice too, its spread a fixed bound rather than the
    # window's own largest value, so overlapping windows fill alike.
    grain = lattice(FLAT_GRAIN_SALT, 3, FLAT_GRAIN_CELLS / scale)
    flat_rise = FLAT_RISE_M * (1.0 + FLAT_GRAIN * np.clip(grain / _LATTICE_RANGE, -1.0, 1.0))

    # Cut valleys into the generated relief, then put the coarse means back.
    # Erosion is what gives ground its ridge-and-valley organisation, and
    # restoring conservation afterwards keeps the global simulation intact:
    # water reorganises the landscape inside a coarse cell without changing
    # the elevation that cell reports.
    # The rivers the world brings in from beyond the window, each entering
    # with the land it already drains, so they cut their valleys and are
    # drawn as the rivers they are.
    # The World map's courses hold the window's rivers: its erosion and
    # routing run on the ground lowered along them, so a trunk crossing the
    # window keeps to the course the World map draws.
    hold = _course_hold(courses, rows, columns, width, scale, fine_elevation.shape, sea)
    channels_held = held_channels(courses, rows, columns, width, scale, fine_elevation.shape)
    inflow = _world_inflow(fields, rows, columns, height, width, scale, float(planet_radius_km),
                           fine_elevation, fine_land, rim, margin, sheet=sheet)
    # Cut by the relief round each cell, read off the saved grid, not by
    # the window's own: two windows over the same ground cut it alike.
    world_land = (elevation > sea) if fields.get("land") is None \
        else np.asarray(fields["land"]) > 0.5
    relief = local_relief(elevation, world_land, (row0, row1), (col0, col1), scale)
    # The world's level over the hollows it fills, so a hollow a tile's
    # edge cuts fills as it does in the tile beside it.
    floor = world_pool_floor(take("hydrology_filled_elevation_m"), coarse_elevation, coarse_land,
                             scale)
    carved = erode(fine_elevation, fine_land, drains, cell_area + inflow, km_per_cell,
                   turn=_wandering(window_grid, fine_land, seed), rise=flat_rise, hold=hold,
                   relief=relief, floor=floor)
    # Rivers cut their valleys down to the sea, not below it, as a child
    # map's do: a channel steeper than the most active one would otherwise
    # be cut without bound.
    fine_elevation = np.where(fine_elevation > sea,
                              np.maximum(carved["elevation"],
                                         np.minimum(fine_elevation, sea + 0.5)),
                              carved["elevation"])
    # The coast the world saved below its cell size, on the eroded ground,
    # its valleys read off the last erosion pass's routing. The sea a drowned
    # cell must reach is the window's own: water joined to the fine sea under
    # the parent's sea cells, or to the window's edge (world/regional_coasts.py).
    shaped = None
    if coast is not None:
        fine_lat = 90.0 - (row0 + (np.arange(fine_elevation.shape[0]) + 0.5) / scale) * lat_step
        dx_km = km_per_cell * (lon_step / lat_step) * np.cos(np.deg2rad(np.clip(fine_lat, -89.9, 89.9)))
        if sheet is not None:
            dx_km = np.full(fine_lat.shape, dx_cell_km)
        protected = held.copy() if crisp is None else held | crisp["use"]
        shaped = coasts.carve(
            fine_elevation, fine_land, coast, coarse_elevation, coarse_land, window, cfg,
            sea_level=sea, receiver=carved["receiver"], drainage=carved["accumulation"],
            dy_km=km_per_cell, dx_km=np.maximum(dx_km, km_per_cell * 0.02), keep_sea=keep_sea,
            protected=protected,
            rng=_rng(seed ^ coasts.DEPOSIT_SEED_SALT, bounds[0], bounds[2], scale))
        if shaped is not None:
            fine_elevation = shaped.elevation
    # Put the coarse means back exactly within the coast guard, as a child
    # map does (world/regional_coasts.py settle): water reorganises the
    # landscape inside a coarse cell without changing the elevation that
    # cell reports. What the coast forms drew holds its ground; the rest of
    # its coarse cell carries the mean. Sea the generated coast closed off
    # is opened again or made land, and a coarse sea cell stays mostly sea.
    # The parent's narrow straits stay open and its land bridges whole.
    _check_consumer()
    links = coasts.block_links(coarse_land, scale)
    if links is not None and crisp is not None:
        links = (links[0] & ~crisp["land"], links[1] & ~crisp["sea"])
    fine_elevation, _settled = coasts.settle(
        fine_elevation, coarse_elevation, scale, keep_land=keep_land, keep_sea=keep_sea,
        held=held, sea_level=sea, shaped=shaped, coarse_land=coarse_land, links=links)
    # A lone fine cell of land in the parent's sea is noise, not an island.
    fine_elevation, _sunk = sink_islets(
        fine_elevation, scale, sea_level=sea, coarse_land=coarse_land,
        held=held if crisp is None else held | crisp["land"], shaped=shaped)
    fine_built = np.zeros(fine_elevation.shape, dtype=bool)
    if platform is not None:
        fine_elevation, fine_built = built_islands.stand_platform(
            fine_elevation, platform_z, platform, scale)
        coasts.clear_wall(shaped, fine_built,
                          _expand(built_islands.wall_zone(platform), scale).astype(bool))
    if crisp is not None and shaped is not None:
        shaped.kind = np.where(crisp["use"], 0, shaped.kind).astype(np.int8)
    fine_land = (fine_elevation > sea) | held
    paved = take("sealed_runoff_mask")
    if paved is not None:
        fine_built |= _expand(paved, scale).astype(bool) & fine_land
    coasts.settle_seabed(shaped, fine_land)
    drains = (~fine_land) | rim

    # Heat and rain on the finished ground.
    coarse_temp = take("temp_annual")
    fine_temp = (None if coarse_temp is None else downscale_temperature(
        coarse_temp, fine_elevation, coarse_elevation, scale, lapse_c_per_km, sea))

    coarse_precip = take("precip_annual")
    fine_precip = (None if coarse_precip is None else downscale_precipitation(
        coarse_precip, fine_elevation, scale, take("wind_u"), take("wind_v"),
        km_per_cell))

    pooled = fine_elevation
    if floor is not None:
        pooled = np.maximum(fine_elevation, floor(fine_elevation))
    filled = fill_depressions(pooled, drains, epsilon=flat_rise, settled=True)
    fine_lake = standing_lakes(take("lake"), fine_elevation, filled, fine_land, scale,
                               surface=take("hydrology_filled_elevation_m"))
    fine_lake &= ~fine_built
    coarse_biome = take("biome_id") if biomes else None
    fine_biome = None
    if coarse_biome is not None:
        _check_consumer()
        fine_biome = _window_biomes(
            fields, window, cfg, coarse_biome, fine_elevation, fine_land, fine_lake,
            fine_temp, fine_precip, fine_built if platform is not None else None, shaped,
            lambda name: None if take(name) is None else downscale_temperature(
                take(name), fine_elevation, coarse_elevation, scale, lapse_c_per_km, sea),
            90.0 - (row0 + (np.arange(fine_elevation.shape[0]) + 0.5) / scale) * lat_step,
            (lattice(BIOME_WARP_SALTS[0], 3), lattice(BIOME_WARP_SALTS[1], 3)))
    runoff = np.ones(fine_elevation.shape)
    if fine_precip is not None:
        # Against the world's rain round the cell (``runoff_reference``),
        # not the window's mean, so every window that holds a cell gives it
        # the same runoff.
        reference = runoff_reference(fields["precip_annual"], rows, columns, scale)
        runoff = np.clip(fine_precip / np.maximum(reference, 1e-6), 0.05, 8.0)
    # The water is routed over the ground less the courses' hold; the lakes
    # stand in the ground's own hollows (above).
    held_ground = fine_elevation
    routing = filled
    if hold is not None:
        held_ground = fine_elevation - hold(fine_elevation, fine_land)
        routed = held_ground
        if floor is not None:
            routed = np.maximum(held_ground, floor(held_ground))
        routing = fill_depressions(routed, drains, epsilon=flat_rise, settled=True)
    runoff_weight = np.where(fine_land, cell_area * runoff + inflow, 0.0)
    _check_consumer()
    flow = accumulate_flow(routing, fine_land, runoff_weight,
                           turn=_wandering(window_grid, fine_land, seed), ground=held_ground)
    if fine_built.any():
        from .regional_refinement_hydrology import _steps_km, divert_built_catchments
        steps = _steps_km(fine_land.shape, window_grid.dlat_km, window_grid.dlon_km[:, 0])
        terrain = held_ground if floor is None else np.maximum(held_ground, floor(held_ground))
        diverted = divert_built_catchments(terrain, fine_land, rim, steps, sea,
                                           flow["receiver"], fine_built)
        if diverted is not None:
            flow["receiver"], affected, natural_fill = diverted
            routing = np.where(affected, natural_fill, routing)
    # A channel drains RIVER_MIN_CATCHMENT_CELLS of its own row's cells: the
    # window's median cell set it before, and a tile north of another
    # asked a fifth more of its rivers at 56 degrees.
    channel_threshold = (float(np.median(cell_area))
                         * RIVER_MIN_CATCHMENT_CELLS)
    # A river stops at a lake's shore, as on the world map; within one the
    # routing crossed the filled bed, ruled along the steps of its cells.
    channel_ground = fine_land & ~fine_built & ~fine_lake
    channel_need = np.broadcast_to(cell_area * RIVER_MIN_CATCHMENT_CELLS, fine_land.shape)
    flow = joined_channels(flow["receiver"], runoff_weight, routing, channel_ground,
                           channel_need)
    accumulation = np.where(fine_land, flow["accumulation"], 0.0)
    rivers = channel_ground & (accumulation >= channel_need)
    # The world's ice sheets, laid over the window's ground as the World
    # map's tiles lay them: a sharpened Antarctica was bare rock threaded
    # with rivers (QA116S).
    coarse_ice = take("ice_thickness_m")
    fine_ice = None
    if coarse_ice is not None and np.any(coarse_ice > 0.0):
        fine_ice = np.where(fine_land, np.maximum(_bilinear(np.maximum(coarse_ice, 0.0), scale), 0.0),
                            0.0)
        rivers &= fine_ice < ICE_RIVER_MAX_M

    # Trim the margin so nothing edge-affected is reported. Beside a pole
    # there is no margin to trim, only the pole: the rows up to it are
    # reported (``_pole_margins``), or the cells nearest each pole were
    # never sharpened.
    trim = margin * scale
    top, bottom = _pole_margins(bounds, height, lat_step, margin)
    inner = (slice(top * scale, (row1 - row0 - bottom) * scale),
             slice(trim, -trim or None))

    def crop(field):
        return None if field is None else field[inner]

    reported_elevation = crop(fine_elevation)
    reported_land = crop(fine_land)
    coarse_inner = platform_z[top:row1 - row0 - bottom,
                              margin:-margin or None]

    network = strahler_orders(flow["receiver"], rivers, accumulation)
    reported_orders = crop(network["orders"])
    reported_receiver = _crop_receiver(flow["receiver"], trim,
                                       top * scale, bottom * scale)

    result = {
        "schema_version": SCHEMA_VERSION,
        "scale": scale,
        "strahler_max_order": int(reported_orders.max()) if reported_orders.size else 0,
        "stream_counts": network["stream_counts"],
        "bifurcation_ratio": network["bifurcation_ratio"],
        "strahler_order": reported_orders,
        "bounds": list(bounds),
        # The raster's own rectangle: the window grown to whole saved cells,
        # less the margin (north, south, west, east).
        "extent": [90.0 - (row0 + top) * lat_step, 90.0 - (row1 - bottom) * lat_step,
                   (col0 + margin) * lon_step - 180.0, (col1 - margin) * lon_step - 180.0],
        "km_per_cell": round(km_per_cell, 3),
        "shape": list(reported_elevation.shape),
        "elevation": reported_elevation,
        "land": reported_land,
        "built": crop(fine_built),
        "temperature_c": crop(fine_temp),
        "precip_mm": crop(fine_precip),
        "flow_accumulation_km2": crop(accumulation),
        "is_river": crop(rivers),
        "ice_thickness_m": crop(fine_ice),
        "lake": crop(fine_lake),
        "biome_id": crop(fine_biome),
        "receiver": reported_receiver,
        "filled_elevation": crop(filled),
        "provenance": {
            "generated": ["elevation detail"],
            "eroded": EROSION_PASSES,
            "solved_on_generated_terrain": sorted(
                name for name, value in (("temperature", fine_temp),
                                         ("precipitation", fine_precip),
                                         ("drainage", accumulation),
                                         ("biomes", fine_biome))
                if value is not None),
            "note": (
                "Sub-grid relief is generated, conditioned on the coarse "
                "landscape and mean-preserving, on the world's own lattice, "
                "so overlapping windows draw the same relief. Everything "
                "derived from it is solved on that terrain, not drawn; "
                "drainage is gathered within the window."),
        },
        "conservation": {
            "coarse_mean_elevation_m": round(float(coarse_inner.mean()), 6),
            "fine_mean_elevation_m": round(
                float(_block_mean(reported_elevation, scale).mean()), 6),
            "max_block_mean_error_m": round(float(np.max(np.abs(
                _block_mean(reported_elevation, scale) - coarse_inner))), 9),
        },
        "river_cells": int(crop(rivers).sum()),
        "coast_kind": None if shaped is None else crop(shaped.kind),
        "coast_forms": None if shaped is None else shaped.report,
        # The crisp edges, for drawing them as drawn (_crisp_sign): where
        # each reported cell is held to one, and the reported window's place.
        "crisp_edges": None if crisp is None else list(edges),
        "crisp_use": None if crisp is None else crop(crisp["use"]),
        "crisp_frame": None if crisp is None else {
            "north": 90.0 - (row0 + top) * lat_step,
            "west": -180.0 + (col0 + margin) * lon_step,
            "dlat": lat_step / scale, "dlon": lon_step / scale,
            "cell_km": km_per_cell, "radius_km": float(planet_radius_km)},
        "channel_threshold_km2": round(float(channel_threshold), 2),
        "relief_gain_m": round(float(
            reported_elevation[reported_land].std()
            - _bilinear(coarse_inner, scale)[reported_land].std()), 2)
        if reported_land.any() else 0.0,
    }
    if channels_held is not None:
        # The World map's channels the window holds, for its trunks' meanders.
        result["held_sinuosity"] = crop(channels_held[0])
        result["held_width_m"] = crop(channels_held[1])
    return result


# ---------------------------------------------------------------------------
# Serving a window from a saved world
# ---------------------------------------------------------------------------

#: Widest window worth re-simulating. Beyond this an author is asking for a
#: continent, and the answer is the global simulation they already have.
#: 90 degrees (60 until 23 October 2026) holds the whole view, with a margin,
#: where the map first offers real detail (a cell five pixels wide on a
#: 1440-wide Full world); the cell budget keeps such a window at 2x.
#: web/map-extras.js REAL_DETAIL_MAX_SPAN_DEG repeats it.
MAX_SPAN_DEG = 90.0
MIN_SPAN_DEG = 2.0

#: ``biome_id`` is read for the built islands' Built ground
#: (world/built_islands.py saved_platform) and, with the warmest and coldest
#: months, for the window's own biomes (_window_biomes).
SOURCE_FIELDS = ("elevation", "land", "temp_annual", "precip_annual",
                 "wind_u", "wind_v", "biome_id", "sealed_runoff_mask", "lake", "temp_warmest", "temp_coldest",
                 "flow_receiver_a", "channel_receiver", "drainage_km2", "lake_id", "is_river",
                 "hydrology_filled_elevation_m", "ice_thickness_m")

#: The sub-cell coast the window reads too, where the world saved it
#: (world/regional_coasts.py COAST_FIELDS).
COAST_SOURCE_FIELDS = (
    "fjord_density", "coastal_wear_m", "coastal_form_m", "coastal_tidal_range_m",
    "coastal_deposit_kind", "barrier_density", "spit_density", "reef_kind",
    "reef_density", "cay_density")


def window_bounds(lat: float, lon: float, span_deg: float):
    """A square-ish window centred on a coordinate, clamped to the sphere."""
    span = float(np.clip(span_deg, MIN_SPAN_DEG, MAX_SPAN_DEG))
    half = span / 2.0
    lat = float(np.clip(lat, -90.0 + half, 90.0 - half))
    lon = ((float(lon) + 180.0) % 360.0) - 180.0
    return (lat + half, lat - half, lon - half, lon + half)


def clamp_bounds(north: float, south: float, west: float, east: float):
    """A rectangle in degrees kept on the sphere and inside the span limits.

    The rectangle keeps its centre; a side shorter than the minimum span
    grows around it and a side longer than the maximum shrinks. A window
    that crosses the antimeridian is expressed with `east` past 180, which
    the column arithmetic wraps.
    """
    north, south = (max(float(north), float(south)),
                    min(float(north), float(south)))
    west, east = float(west), float(east)
    if east < west:
        east += 360.0
    lon_span = float(np.clip(east - west, MIN_SPAN_DEG, MAX_SPAN_DEG))
    lat_span = float(np.clip(north - south, MIN_SPAN_DEG, MAX_SPAN_DEG))
    lat_mid = float(np.clip((north + south) / 2.0,
                            -90.0 + lat_span / 2.0, 90.0 - lat_span / 2.0))
    lon_mid = ((((west + east) / 2.0) + 180.0) % 360.0) - 180.0
    return (lat_mid + lat_span / 2.0, lat_mid - lat_span / 2.0,
            lon_mid - lon_span / 2.0, lon_mid + lon_span / 2.0)


#: Fine cells a single window may hold (margin included). A request past
#: this is served at the next coarser refinement and says so in `scale`.
MAX_FINE_CELLS = 700_000

#: Windows just built, so the JSON summary and the image drawn from the
#: same request do not re-simulate the ground twice.
_RECENT: Dict[tuple, Tuple[Dict[str, Any], bool]] = {}
_RECENT_LIMIT = 6
_WINDOW_READY = Condition()
_BUILDING: set[tuple] = set()


def fit_scale(bounds, scale: int, height: int, width: int,
              margin: int = MARGIN_CELLS) -> int:
    """The requested refinement, or the coarser one the cell budget allows."""
    scale = int(scale)
    if scale not in ALLOWED_SCALES:
        raise ValueError(
            f"scale must be one of {ALLOWED_SCALES}, not {scale!r}")
    north, south, west, east = bounds
    rows = (north - south) / (180.0 / height) + 2 * margin
    cols = (east - west) / (360.0 / width) + 2 * margin
    while scale > min(ALLOWED_SCALES) and rows * cols * scale * scale > MAX_FINE_CELLS:
        scale //= 2
    return scale


def _saved_fields(world_dir: str):
    import os

    from .config import load_saved_config
    from .manifest import read_json

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved data grid")
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(saved)

    with np.load(data_path) as archive:
        fields = {name: np.asarray(archive[name], dtype=float)
                  for name in (*SOURCE_FIELDS, *COAST_SOURCE_FIELDS)
                  if name in archive.files}
    if "elevation" not in fields:
        raise ValueError("This world's data grid has no elevation")
    return fields, cfg, os.stat(data_path).st_mtime_ns


def _resimulate(world_dir: str, bounds, scale: int, biomes: bool = False) -> Dict[str, Any]:
    """A window of the saved world re-simulated, kept for the next request
    for it. Its biomes are solved only when ``biomes`` asks for them (a
    quarter more work at 8x); a window kept with them serves either."""
    import os

    _check_consumer()
    data_path = os.path.join(world_dir, "world_data.npz")
    stamp = os.stat(data_path).st_mtime_ns if os.path.isfile(data_path) else 0
    key = (SCHEMA_VERSION, os.path.abspath(world_dir), stamp,
           tuple(round(float(value), 4) for value in bounds), int(scale))
    # A split plate requests several parts at once. Share their simulation
    # while allowing different windows to build independently. An abandoned
    # request releases the key so a connected reader can take its place.
    with _WINDOW_READY:
        _WINDOW_READY.wait_for(lambda: key not in _BUILDING)
        cached = _RECENT.get(key)
        if cached is not None and (cached[1] or not biomes):
            return cached[0]
        _BUILDING.add(key)
    try:
        _check_consumer()
        result = _build_window(world_dir, bounds, scale, biomes)
        with _WINDOW_READY:
            if key not in _RECENT and len(_RECENT) >= _RECENT_LIMIT:
                _RECENT.pop(next(iter(_RECENT)))
            _RECENT[key] = (result, bool(biomes))
        return result
    finally:
        with _WINDOW_READY:
            _BUILDING.remove(key)
            _WINDOW_READY.notify_all()


def _build_window(world_dir: str, bounds, scale: int, biomes: bool) -> Dict[str, Any]:
    fields, cfg, _stamp = _saved_fields(world_dir)
    height, width = fields["elevation"].shape
    served = fit_scale(bounds, scale, height, width)
    from .crisp_coasts import world_edges
    from .planar_grid import sheet_of
    radius_km = float(getattr(cfg, "radius_km", 6100.0))
    # A flat world's window is re-simulated on its sheet, its equivalent
    # radius setting the cells' north-south km.
    sheet = sheet_of(world_dir)
    if sheet is not None:
        radius_km = sheet.radius_km
    result = downscale_window(
        fields, bounds=bounds, scale=served,
        seed=int(getattr(cfg, "seed", 0)),
        planet_radius_km=radius_km,
        lapse_c_per_km=float(getattr(cfg, "lapse_rate_c_per_km", 6.2)),
        sea_level_m=float(getattr(cfg, "sea_level_m", 0.0)), cfg=cfg,
        edges=world_edges(world_dir)[0], biomes=biomes,
        courses=window_courses(world_dir, bounds, height, width, radius_km), sheet=sheet)
    _check_consumer()
    result["requested_scale"] = int(scale)
    return result


def resimulate_region(world_dir: str, lat: float, lon: float,
                      span_deg: float = 12.0, scale: int = 4
                      ) -> Dict[str, Any]:
    """Re-simulate a square window of a saved world at higher resolution."""
    return _resimulate(world_dir, window_bounds(lat, lon, span_deg), scale)


def resimulate_bounds(world_dir: str, north: float, south: float,
                      west: float, east: float, scale: int = 4, biomes: bool = False
                      ) -> Dict[str, Any]:
    """Re-simulate a rectangle of a saved world at higher resolution, with
    its biomes when ``biomes`` asks for them."""
    return _resimulate(world_dir, clamp_bounds(north, south, west, east), scale, biomes)


def summarise(result: Mapping[str, Any]) -> Dict[str, Any]:
    """The JSON-safe part of a result: everything except the rasters."""
    elevation = result["elevation"]
    land = result["land"]
    out = {key: value for key, value in result.items()
           if not isinstance(value, np.ndarray) and not key.startswith("crisp_")}
    out["land_share"] = round(float(land.mean()), 4)
    if land.any():
        out["elevation_m"] = {
            "min": round(float(elevation[land].min()), 1),
            "median": round(float(np.median(elevation[land])), 1),
            "max": round(float(elevation[land].max()), 1),
        }
    for name, key in (("temperature_c", "temperature_c"),
                      ("precip_mm", "precip_mm")):
        field = result.get(key)
        if field is not None:
            out[name] = {
                "min": round(float(field.min()), 2),
                "median": round(float(np.median(field)), 2),
                "max": round(float(field.max()), 2),
            }
    accumulation = result.get("flow_accumulation_km2")
    rivers = result.get("is_river")
    if accumulation is not None and rivers is not None and rivers.any():
        out["largest_catchment_km2"] = round(
            float(accumulation[rivers].max()), 1)
    out["limits"] = [
        "Catchments are accumulated inside the window only, so a river "
        "entering from outside it carries no upstream area.",
        "Sub-grid relief is generated, on the world's own lattice: two "
        "windows draw the same relief where they overlap, but their rivers "
        "can differ near either window's edge.",
    ]
    return out


#: Ways a re-simulated window can be drawn. Relief is the ground itself;
#: the others are the fields solved on it, shaded by the same ground.
WINDOW_STYLES = ("relief", "temperature", "rainfall", "drainage",
                 "biomes", "temperature_map", "rainfall_bands")
#: The World map's views a window is drawn as when the map sharpens as the
#: author zooms (world/sharpen_window.py): the window's own biomes, and its
#: temperature and rainfall in the World map's own colours.
MAP_STYLES = {"relief": "relief", "biomes": "biomes",
              "temperature": "temperature_map", "precipitation": "rainfall_bands"}


def _ramp(values: np.ndarray, stops) -> np.ndarray:
    """Piecewise-linear colour ramp over values in [0, 1]."""
    positions = [stop[0] for stop in stops]
    flat = np.clip(np.asarray(values, dtype=float), 0.0, 1.0).ravel()
    channels = [np.interp(flat, positions, [stop[1][c] for stop in stops])
                for c in range(3)]
    return np.stack(channels, axis=-1).reshape(values.shape + (3,))


#: How far the sea floor is smoothed before a plate colours and lights it,
#: in parent cells (the Gaussian's standard deviation).
SEABED_DRAWN_CELLS = 0.5


def drawn_seabed(elevation: np.ndarray, land: np.ndarray, scale: int,
                 kept=None) -> np.ndarray:
    """The ground a plate colours and lights: the land as it is, the sea
    floor smoothed over half a parent cell, the shore at 0 m.

    The sub-grid relief is generated on the sea floor as on land, so a
    floor a few tens of metres deep flickers by about as much from one fine
    cell to the next. On land that reads as hills; in the sea colour, which
    changes fastest near 0 m, it drew a speckled pale ring along every
    coast. Smoothed with the land counted at sea level, the water still
    shallows toward the shore, as the world map's shelf does, and the coast
    itself stays the fine land's. Water the coast forms drew (``kept``:
    fjords, drowned valleys, lagoons) keeps its own floor.
    """
    import cv2

    elevation = np.asarray(elevation, dtype=float)
    sea = ~np.asarray(land, dtype=bool)
    if not sea.any():
        return elevation
    sigma = max(SEABED_DRAWN_CELLS * float(scale), 0.5)
    depth = np.where(sea, np.minimum(elevation, 0.0), 0.0)
    smooth = cv2.GaussianBlur(depth, (0, 0), sigma, borderType=cv2.BORDER_REFLECT)
    drawn = sea if kept is None else sea & ~np.asarray(kept, dtype=bool)
    return np.where(drawn, np.minimum(smooth, -1.0), elevation)


def as_shapes(values: np.ndarray) -> np.ndarray:
    """A seabed class on a plate as shapes, not speckle: a cell with none of
    its class among its eight neighbours is not drawn, and a cell with its
    class on all four sides is. A reef rim one cell wide along the shore is
    kept; its stray single cells, left where the coast turned, are not."""
    mask = np.asarray(values, dtype=float) > 0.5
    kept = (mask & (_neighbours(mask) > 0)) | (~mask & (_neighbours(mask, corners=False) == 4))
    return kept.astype(float)


#: The widest plate a window is drawn at, in pixels, and the widest one
#: drawn in parts is laid out at (``render_part``).
MAX_DRAWN_WIDTH = 4096
MAX_PARTED_WIDTH = 8192
#: The most pixels a fine cell is drawn with: twelve keeps a pixel for each
#: of a Retina screen's until a fine cell is six points across, where the
#: World map refines no further and magnifies (it was eight).
MAX_DRAWN_FACTOR = 12


def _crop_receiver(receiver: np.ndarray, trim: int, top: Optional[int] = None,
                   bottom: Optional[int] = None) -> np.ndarray:
    """Each reported cell's downstream cell as a flat index into the
    reported (trimmed) window, -1 where the water leaves it or stops.
    ``top`` and ``bottom`` are the rows trimmed there (``trim`` when None):
    fewer beside a pole."""
    receiver = np.asarray(receiver)
    height, width = receiver.shape
    top = trim if top is None else top
    bottom = trim if bottom is None else bottom
    inner_h, inner_w = height - top - bottom, width - 2 * trim
    flat = receiver.reshape(-1)
    rows, columns = flat // width - top, flat % width - trim
    kept = (flat >= 0) & (rows >= 0) & (rows < inner_h) & (columns >= 0) & (columns < inner_w)
    out = np.where(kept, rows * inner_w + columns, -1).reshape(height, width)
    return out[top:height - bottom, trim:width - trim]


def _pole_margins(bounds, height: int, lat_step: float, margin: int) -> Tuple[int, int]:
    """The saved rows of margin a window has north and south of what it
    reports: ``margin``, or as many as there are before a pole."""
    first = max(0, int(math.floor((90.0 - bounds[0]) / lat_step)))
    last = min(height, int(math.ceil((90.0 - bounds[1]) / lat_step)))
    return min(margin, first), min(margin, height - last)


#: A river cell on ground flatter than this (metres a fine cell, on the
#: filled surface the water is routed over) is drawn only if it carries
#: SHEET_FLOW_RIVER times the channel threshold: on a filled flat the
#: routing runs dozens of parallel diagonal channels, a blue sheet when
#: drawn, where one river crosses.
FLAT_M_PER_CELL = 0.05
SHEET_FLOW_RIVER = 8.0


def drawn_rivers(result: Mapping[str, Any]) -> Optional[np.ndarray]:
    """The river cells a window's plate draws as lines (river_lines)."""
    rivers = result.get("is_river")
    if rivers is None:
        return None
    rivers = np.asarray(rivers, dtype=bool)
    if result.get("lake") is not None:
        rivers = rivers & ~np.asarray(result["lake"], dtype=bool)
    filled = result.get("filled_elevation")
    flow = result.get("flow_accumulation_km2")
    if filled is None or flow is None:
        return rivers
    gy, gx = np.gradient(np.asarray(filled, dtype=float))
    flat = np.hypot(gx, gy) < FLAT_M_PER_CELL
    threshold = max(float(result.get("channel_threshold_km2") or 1.0), 1e-6)
    kept = rivers & ~(flat & (np.asarray(flow, dtype=float) < SHEET_FLOW_RIVER * threshold))
    receiver = result.get("receiver")
    if receiver is None:
        return kept
    # A river drawn above a flat runs on across it, and one drawn below a
    # flat comes down its largest channel across it: left out cell by cell,
    # a river crossing a low coast's flats was drawn as pieces with gaps.
    out = kept.ravel().copy()
    river = rivers.ravel()
    target = np.asarray(receiver).ravel()
    gathered = np.asarray(flow, dtype=float).ravel()
    donors = np.flatnonzero(river & (target >= 0))
    donors = donors[river[target[donors]]]
    donors = donors[np.lexsort((gathered[donors], target[donors]))]
    largest = np.full(river.size, -1, dtype=np.int64)
    largest[target[donors]] = donors
    hidden_above = np.zeros(river.size, dtype=bool)
    hidden_above[target[donors]] = ~out[donors]
    for foot in np.flatnonzero(out & hidden_above).tolist():
        if out[largest[foot]]:
            continue
        cursor = int(largest[foot])
        while cursor >= 0 and not out[cursor]:
            out[cursor] = True
            cursor = int(largest[cursor])
    for head in np.flatnonzero(out).tolist():
        cursor = int(target[head])
        while cursor >= 0 and river[cursor] and not out[cursor]:
            out[cursor] = True
            cursor = int(target[cursor])
    return out.reshape(rivers.shape)


def river_lines(result: Mapping[str, Any], threshold_km2: float = 0.0) -> list:
    """A window's rivers as lines along its fine cells, each run from a
    source or a confluence to the next confluence or its mouth, with the
    flow at its foot. Each is drawn by the World map's course model
    (``_window_courses``): corner cutting alone left a small stream as runs
    square and diagonal to the grid joined by wiggles a cell long. Its ends
    stay on their cells' centres, but a mouth, which ran on to the centre
    of its sea cell, stops at the drawn coast and meets it square on
    (world/river_display.py). A river runs on to the centre of the lake
    cell it drains into, and one leaving a lake starts on it; a lake
    draining straight into a junction, or into a river part-way along a
    run, has a line of its own to it.

    ``threshold_km2`` leaves out the channels draining less, so a river is
    drawn from where it has gathered that much (``window_geography``)."""
    from .map_tiles import _sign_field
    from .river_display import heights_sea, meet_the_sea

    rivers = drawn_rivers(result)
    rivers = np.zeros((0, 0), dtype=bool) if rivers is None else rivers
    receiver = result.get("receiver")
    if rivers.size == 0 or receiver is None or not rivers.any():
        return []
    flow = np.asarray(result.get("flow_accumulation_km2"), dtype=float)
    if threshold_km2 > 0.0:
        rivers = rivers & (flow >= float(threshold_km2))
        if not rivers.any():
            return []
    flow = flow.reshape(-1)
    receiver = np.asarray(receiver).reshape(-1)
    land = np.asarray(result["land"], dtype=bool)
    is_sea = heights_sea(_sign_field(land, wrap=False)) if not land.all() else None
    height, width = rivers.shape
    river = rivers.reshape(-1)
    cells = np.flatnonzero(river)
    below = receiver[cells]
    joins = below[(below >= 0)]
    joins = joins[river[joins]]
    upstream = np.bincount(joins, minlength=river.size)
    lake = result.get("lake")
    sources = {}
    if lake is not None and np.size(lake) == river.size:
        from .continent_hydrology import lake_sources
        sources = lake_sources(receiver, np.asarray(lake, dtype=bool).reshape(-1), river, width)
    chains = []
    for start in cells[upstream[cells] != 1]:
        chain = [int(start)]
        if not upstream[start] and int(start) in sources:
            chain.insert(0, sources[int(start)])
        current = int(start)
        while True:
            following = int(receiver[current])
            if following < 0 or following in chain[-2:]:
                break
            chain.append(following)
            if not river[following] or upstream[following] != 1:
                break
            current = following
        if len(chain) >= 2:
            chains.append(chain)
    courses = _window_courses(result, chains, flow, width, height)
    lines = []
    drawn = []
    for chain, course in zip(chains, courses):
        if course is None:
            points = np.column_stack((np.array(chain) % width + 0.5,
                                      np.array(chain) // width + 0.5)).astype(float)
            for _ in range(2):
                if len(points) < 3:
                    break
                middle = np.empty((2 * (len(points) - 1), 2))
                middle[0::2] = 0.75 * points[:-1] + 0.25 * points[1:]
                middle[1::2] = 0.25 * points[:-1] + 0.75 * points[1:]
                points = np.vstack((points[:1], middle, points[-1:]))
        else:
            points = course
        foot = chain[-1] if river[chain[-1]] else chain[-2]
        mouth = not land.reshape(-1)[chain[-1]]
        if is_sea is not None and (mouth or bool(is_sea(points[-1:])[0])):
            points = meet_the_sea(points, is_sea, 1.0, mouth=mouth)
        lines.append({"points": points, "flow_km2": float(flow[foot])})
        drawn.append(points)
        if upstream[chain[0]] and chain[0] in sources:
            # A lake draining straight into a junction other rivers feed
            # drains by a line of its own on to the junction's point.
            wet = sources[chain[0]]
            shore = np.array([[wet % width + 0.5, wet // width + 0.5], points[0]], dtype=float)
            lines.append({"points": shore, "flow_km2": float(flow[wet])})
    # A lake whose water runs into a river part-way along one of its runs
    # drains by a line of its own on to the river's point at that cell,
    # after the rest so none of them moves.
    along = {}
    for index, chain in enumerate(chains):
        for cell in chain[1:]:
            along.setdefault(cell, index)
    for onto, wet in sorted(sources.items()):
        if upstream[onto] != 1 or onto not in along:
            continue
        chain, points = chains[along[onto]], drawn[along[onto]]
        legs = len(chain) - 1
        if (len(points) - 1) % legs == 0:
            # A run's course keeps each cell's place among its samples.
            meet = points[chain.index(onto) * ((len(points) - 1) // legs)]
        else:
            centre = np.array([onto % width + 0.5, onto // width + 0.5])
            meet = points[int(np.argmin(np.hypot(*(points - centre).T)))]
        shore = np.array([[wet % width + 0.5, wet // width + 0.5], meet], dtype=float)
        lines.append({"points": shore, "flow_km2": float(flow[wet])})
    return lines


def _window_courses(result, chains, flow, width: int, height: int) -> list:
    """Each chain of a window's river cells (``river_lines``) drawn by the
    World map's course model (world/river_course.py): eased through its
    cells and swung across even ground, joining its river square, as the
    World map draws its rivers; a chain along a course the window holds
    meanders as that river does (``held_channels``). None for a chain it
    gave no course."""
    from .river_course import courses_for_reaches
    lake = result.get("lake")
    wet = (np.asarray(lake, dtype=bool).reshape(-1) if lake is not None
           and np.size(lake) == width * height else np.zeros(width * height, dtype=bool))
    # A chain leaving a lake starts on it: a river entering that lake ends
    # on the lake, and does not run on into the river leaving it.
    first = {chain[0]: k for k, chain in enumerate(chains) if not wet[chain[0]]}
    held_sinuosity = result.get("held_sinuosity")
    held_width = result.get("held_width_m")
    reaches = []
    for k, chain in enumerate(chains):
        reach = {"id": k, "path": np.asarray(chain, dtype=np.int64),
                 "downstream_reach": first.get(chain[-1], -1),
                 "upstream_reaches": [],
                 "mean_discharge_m3s": float(flow[chain[-2]])}
        if held_width is not None:
            # A chain along a course the window holds is that river: it
            # meanders by its channel's sinuosity and width.
            path = np.asarray(chain, dtype=np.int64)
            widths = np.asarray(held_width).reshape(-1)[path]
            on = widths > 0.0
            if on.sum() * 2 >= path.size:
                reach["bankfull_width_m"] = float(np.median(widths[on]))
                reach["sinuosity_target"] = float(np.median(
                    np.asarray(held_sinuosity).reshape(-1)[path][on]))
        reaches.append(reach)
    for k, reach in enumerate(reaches):
        if reach["downstream_reach"] >= 0:
            reaches[reach["downstream_reach"]]["upstream_reaches"].append(k)
    km = float(result.get("km_per_cell") or 1.0)
    north, south = (result.get("extent") or result.get("bounds") or (0.0, 0.0))[:2]
    lat = np.linspace(float(north), float(south), height + 1)
    lat = 0.5 * (lat[:-1] + lat[1:])
    dlon = np.broadcast_to((km * np.cos(np.deg2rad(lat)))[:, None], (height, width))
    lake = result.get("lake")
    courses_for_reaches(reaches, width, height, land=np.asarray(result["land"], dtype=bool),
                        lake=None if lake is None else np.asarray(lake, dtype=bool),
                        elevation=np.asarray(result["elevation"], dtype=float),
                        dlon_km=dlon, dlat_km=km)
    return [None if reach.get("geometry_xy") is None
            else _beside_its_cells(np.asarray(reach["geometry_xy"], float), reach["path"], width)
            for reach in reaches]


def _beside_its_cells(points: np.ndarray, path: np.ndarray, width: int) -> np.ndarray:
    """A course's points on its own side of the window. The course model's
    columns go round the globe, but a window's do not: a river swinging a
    hair past the window's edge came back at the other one, and was drawn as
    a straight line across the picture."""
    if len(points) < 2:
        return points
    out = points.copy()
    out[:, 0] = np.unwrap(out[:, 0], period=width)
    beside = float(np.median(np.asarray(path) % width)) + 0.5
    out[:, 0] += width * round((beside - float(np.median(out[:, 0]))) / width)
    return out


def window_geography(result: Mapping[str, Any], pixels=None,
                     max_width: int = MAX_DRAWN_WIDTH, *, sharpen=False) -> Dict[str, Any]:
    """A window's coast and rivers as lines on its plate (render_window with
    the same ``pixels``), in the plate's pixels: drawn by the browser over
    the picture, sharp at any zoom. A river's width grows with its flow."""
    from .map_tiles import _contours, _path, _sign_field

    factor = drawing_factor(result, pixels, max_width) if pixels else 1
    land = np.asarray(result["land"], dtype=bool)
    height, width = land.shape
    paths = []
    if land.any() and not land.all():
        import cv2
        sign = _sign_field(land, wrap=False)
        if factor > 1:
            sign = cv2.resize(sign, (width * factor, height * factor),
                              interpolation=cv2.INTER_CUBIC)
        sign = _crisp_sign(result, sign, factor)
        for points in _contours(sign, 0.0):
            paths.append({"d": _path(points + 0.5), "kind": "coastline",
                          "colour": "#364a39", "width": 0.7})
    threshold = max(float(result.get("channel_threshold_km2") or 1.0), 1e-6)
    # The rivers the window's scale on the screen calls for: ``pixels`` is
    # its width there (world/river_display.py).
    from .river_display import WINDOW_SPACING_PX, drawn_threshold_km2
    km_per_px = float(result.get("km_per_cell") or 0.0) * width / float(pixels or width)
    minimum = drawn_threshold_km2(km_per_px, WINDOW_SPACING_PX)
    if sharpen:
        # A visible channel drains at least one saved cell, irrespective
        # of how many finer cells now route it. The solver retains its own
        # smaller streams for drainage and inspection.
        scale = int(result.get("scale") or 1)
        minimum = max(minimum, threshold * scale ** 2 / RIVER_MIN_CATCHMENT_CELLS)
    for line in river_lines(result, minimum):
        weight = float(np.clip(0.55 + 0.45 * np.log10(1.0 + line["flow_km2"] / threshold),
                               0.55, 3.2))
        paths.append({"d": _path(line["points"] * factor), "kind": "rivers",
                      "colour": "#4076b0", "width": round(weight, 2)})
    return {"width": width * factor, "height": height * factor, "factor": factor,
            "paths": paths, "extent": result.get("extent"), "source": "downscale"}


def _crisp_sign(result: Mapping[str, Any], sign: np.ndarray, factor: int) -> np.ndarray:
    """A window's coast sign at ``factor`` pixels a fine cell with each crisp
    island edge drawn as the author drew it: at every pixel of the cells
    held to an edge, its distance to the edge in fine cells, so the coast
    traced at zero is the outline itself, straight and sharp-cornered at any
    zoom (world/crisp_coasts.py)."""
    edges = result.get("crisp_edges")
    use = result.get("crisp_use")
    if not edges or use is None or not np.any(use):
        return sign
    from .crisp_coasts import EDGE_BAND_CELLS, edge_field
    frame = result["crisp_frame"]
    height, width = sign.shape
    rows = np.clip(((np.arange(height) + 0.5) / factor).astype(int), 0, use.shape[0] - 1)
    cols = np.clip(((np.arange(width) + 0.5) / factor).astype(int), 0, use.shape[1] - 1)
    drawn = np.asarray(use, dtype=bool)[rows[:, None], cols[None, :]]
    py, px = np.nonzero(drawn)
    lat = frame["north"] - (py + 0.5) / factor * frame["dlat"]
    lon = frame["west"] + (px + 0.5) / factor * frame["dlon"]
    cell_km = float(frame["cell_km"])
    signed = edge_field(lat, lon, edges, frame["radius_km"],
                        EDGE_BAND_CELLS * cell_km * int(result.get("scale") or 1))
    if signed is None:
        return sign
    out = np.asarray(sign, dtype=np.float32).copy()
    known = np.isfinite(signed)
    out[py[known], px[known]] = np.clip(signed[known] / cell_km, -4.0, 4.0)
    return out


def drawing_factor(result: Mapping[str, Any], pixels=None,
                   max_width: int = MAX_DRAWN_WIDTH) -> int:
    """Pixels a fine cell is drawn with, so the plate is at least ``pixels``
    wide (the window's width on the screen, in its own pixels): 1 when no
    width is asked for, at most MAX_DRAWN_FACTOR and ``max_width``."""
    width = int(np.shape(result["land"])[1])
    if not pixels or width <= 0:
        return 1
    wanted = int(math.ceil(float(pixels) / width))
    return max(1, min(MAX_DRAWN_FACTOR, wanted, max(1, int(max_width) // width)))


def _drawn(result: Mapping[str, Any], factor: int, *, marine_biomes=False, relief_plate=False) -> Dict[str, Any]:
    """A window's fields at ``factor`` pixels a fine cell, drawn crisp.

    Magnified by the browser, the plate's one pixel a cell was a blur and
    its rivers a stair of cell pixels. Drawn finer here instead: the land is
    a smoothed sign of the fine land that keeps every cell on its side
    (map_tiles._sign_field), each side's heights are sampled apart and held
    within the four cells round a pixel, and classes stay nearest-cell. The
    rivers are not painted at all; they are lines (window_geography).
    """
    import cv2
    from .map_tiles import _extend, _sign_field, _within_cells
    from .regional_coasts import drawn_water

    land = np.asarray(result["land"], dtype=bool)
    kind = result.get("coast_kind")
    elevation = drawn_seabed(np.asarray(result["elevation"], dtype=float), land,
                             int(result.get("scale") or 1),
                             kept=None if kind is None else drawn_water(kind))
    out = {"land": land, "elevation": elevation, "kind": kind,
           "built": result.get("built"), "rivers": result.get("is_river"),
           "lake": result.get("lake"),
           "temperature_c": result.get("temperature_c"),
           "precip_mm": result.get("precip_mm"),
           "flow_accumulation_km2": result.get("flow_accumulation_km2"),
           "biome_id": result.get("biome_id"),
           "ice_thickness_m": result.get("ice_thickness_m"),
           "sign": None, "factor": 1}
    if factor <= 1:
        return out
    height, width = land.shape
    size = (width * factor, height * factor)

    def cubic(field):
        return cv2.resize(np.asarray(field, dtype=np.float32), size,
                          interpolation=cv2.INTER_CUBIC)

    def nearest(field):
        return cv2.resize(np.asarray(field).astype(np.float32), size,
                          interpolation=cv2.INTER_NEAREST)

    # Pixel centres as fine-cell indices, a centre at a whole number.
    sx, sy = np.meshgrid((np.arange(size[0]) + 0.5) / factor - 0.5,
                         (np.arange(size[1]) + 0.5) / factor - 0.5)
    sign = _crisp_sign(result, cubic(_sign_field(land, wrap=False)), factor)
    drawn_land = sign > 0
    land_side = _extend(elevation, land, wrap=False)
    sea_side = _extend(elevation, ~land, wrap=False)
    # Each side lit by its own slopes, found on the cells and drawn between
    # them: the slopes of a bicubic surface ring at every cell and the light
    # drew a fine checker over the hills.
    gradients = []
    if not relief_plate:
        for side in (land_side, sea_side):
            gy, gx = np.gradient(side)
            gradients.append((cv2.resize(gy.astype(np.float32), size, interpolation=cv2.INTER_LINEAR),
                              cv2.resize(gx.astype(np.float32), size, interpolation=cv2.INTER_LINEAR)))
    # OpenCV's cubic (-0.75) changes the slope even on a plane, in each
    # screen axis once per fine cell. The physical relief plate lights these
    # pixels directly. Catmull-Rom (-0.5) reproduces the plane at every phase.
    def height_pixels(side):
        if relief_plate:
            from PIL import Image
            return np.asarray(Image.fromarray(side.astype(np.float32)).resize(
                size, Image.Resampling.BICUBIC))
        return cubic(side)

    if relief_plate:
        land_side = _above_datum(height_pixels(land_side), land_side, sx, sy)
    else:
        land_side = _within_cells(height_pixels(land_side), land_side, sx, sy)
    sea_side = _within_cells(height_pixels(sea_side), sea_side, sx, sy)
    # The sea floor's shelf breaks, canyons, ridge fabric and seamounts,
    # held within the saved cells under the window, and their rise in the
    # light (world/seafloor_detail.py).
    from . import seafloor_detail
    lit = sea_side
    under = seafloor_detail.window_floor(result)
    if under is not None:
        floor, x0, y0 = under
        scale = max(1, int(result.get("scale") or 1))
        base = sea_side
        sea_side, lit = seafloor_detail.draw(base, x0 + (sx + 0.5) / scale - 0.5,
                                             y0 + (sy + 0.5) / scale - 0.5, factor * scale,
                                             floor, ~drawn_land)
        if not relief_plate and lit is not base:
            # Slopes per fine cell, as the cells' own are.
            rise_y, rise_x = np.gradient(lit - base)
            gradients[1] = (gradients[1][0] + rise_y * factor,
                            gradients[1][1] + rise_x * factor)
    if relief_plate:
        from .relief_light import drawing_gradient
        # Work on each shore separately. The slope units, like those of the
        # other window views below, are metres per fine cell.
        for side in (land_side, lit):
            east, south = drawing_gradient(side)
            gradients.append((south * factor, east * factor))
    heights = np.where(drawn_land, land_side, sea_side)
    gradient_y = np.where(drawn_land, gradients[0][0], gradients[1][0])
    gradient_x = np.where(drawn_land, gradients[0][1], gradients[1][1])
    out.update(land=drawn_land, elevation=heights.astype(float), sign=sign, factor=factor,
               gradients=(gradient_y.astype(float), gradient_x.astype(float)),
               kind=None if kind is None else nearest(kind).astype(np.asarray(kind).dtype),
               built=None if out["built"] is None else nearest(out["built"]) > 0.5,
               lake=(None if out["lake"] is None else
                     (cubic(_sign_field(np.asarray(out["lake"], dtype=bool), wrap=False)) > 0)
                     & drawn_land),
               rivers=None)
    biome = out["biome_id"]
    if biome is not None:
        drawn = _drawn_classes(np.asarray(biome, dtype=np.int64), land, drawn_land,
                               sx, sy, nearest, origin=result.get("drawn_origin", (0, 0)),
                               columns=result.get("drawn_columns"), marine_biomes=marine_biomes,
                               cell_px=factor)
        if marine_biomes:
            out["biome_id"], out["marine_coverage"] = drawn
        else:
            out["biome_id"] = drawn
    for name in ("temperature_c", "precip_mm", "flow_accumulation_km2"):
        if out[name] is not None:
            out[name] = cubic(out[name]).astype(float)
    if out["ice_thickness_m"] is not None:
        out["ice_thickness_m"] = np.where(drawn_land, np.maximum(
            cv2.resize(np.asarray(out["ice_thickness_m"], dtype=np.float32), size,
                       interpolation=cv2.INTER_LINEAR), 0.0), 0.0).astype(float)
    return out


def _above_datum(values: np.ndarray, field: np.ndarray, sx, sy) -> np.ndarray:
    """A relief plate's land heights (``values``, the bicubic surface over
    ``field``) never below the datum where the four cells round a pixel
    stand above it, nor below the least of them where they do not: a rim
    is never drawn as land below sea level.

    Held within the four cells (map_tiles._within_cells) as the World map's
    saved tiles are, the surface was cut flat wherever it dipped past a
    cell: in every valley, and wherever cells stand level, a carved
    channel's floor and the sides of its corners among them. The plate
    lights these pixels directly, and each flat was drawn as a small
    octagon, a chain of them down every valley (CZ2b)."""
    height, width = field.shape
    x, y = np.floor(sx).astype(int), np.floor(sy).astype(int)
    x0, x1 = np.clip(x, 0, width - 1), np.clip(x + 1, 0, width - 1)
    y0, y1 = np.clip(y, 0, height - 1), np.clip(y + 1, 0, height - 1)
    least = np.minimum.reduce((field[y0, x0], field[y0, x1], field[y1, x0], field[y1, x1]))
    return np.maximum(values, np.minimum(least, 0.0))


def _carried(classes: np.ndarray, known: np.ndarray, steps: int = 3) -> np.ndarray:
    """``classes`` on ``known`` cells, carried ``steps`` cells beyond them
    from a known neighbour, for a plate drawn finer than its cells."""
    out = np.asarray(classes).copy()
    known = np.asarray(known, dtype=bool).copy()
    for _ in range(steps):
        if known.all():
            break
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            near = np.roll(known, shift, axis)
            # Nothing is carried round the window's edges.
            edge = slice(0, shift) if shift > 0 else slice(shift, None)
            if axis == 0:
                near[edge] = False
            else:
                near[:, edge] = False
            reached = ~known & near
            out = np.where(reached, np.roll(out, shift, axis), out)
            known = known | reached
    return out


def _drawn_classes(classes: np.ndarray, land: np.ndarray, drawn_land: np.ndarray,
                   sx: np.ndarray, sy: np.ndarray, nearest, origin=(0, 0),
                   columns=None, *, marine_biomes=False, cell_px=1):
    """A window's classes on a plate drawn finer than its cells, their
    edges curves between cell centres as the World map's biome tiles draw
    theirs (world/map_tiles.py _smoothed_classes), not a staircase of
    cells. Each side's classes are carried across the coast, so a pixel the
    drawn coast puts on land takes a land class and one at sea a sea class.
    Only the pixels of cells beside another class are interpolated.

    ``origin`` and ``columns`` place a part of a window (``crop_result``)
    in the whole: its edges wander as the whole plate's do there."""
    from .map_tiles import _class_sampler, _smoothed_classes

    drawn = np.where(drawn_land, nearest(_carried(classes, land)),
                     nearest(_carried(classes, ~land))).astype(np.int64)
    # The cells beside another class or across the coast.
    differs = np.zeros(classes.shape, dtype=bool)
    for dy, dx in _COMPASS:
        differs |= np.roll(np.roll(classes, dy, 0), dx, 1) != classes
        differs |= np.roll(np.roll(land, dy, 0), dx, 1) != land
    pixels = nearest(differs.astype(np.float32)) > 0.5
    if not pixels.any():
        drawn = drawn.astype(np.int16)
        return (drawn, None) if marine_biomes else drawn
    # Padded with its edge cells, so the sampler's wrap reads the edge.
    pad = 2
    padded = np.pad(classes, pad, mode="edge")
    width = padded.shape[1] if columns is None else int(columns) + 2 * pad
    sampler = _class_sampler(sx[pixels] + pad, sy[pixels] + pad, 0, width, origin=origin)
    drawn[pixels] = _smoothed_classes(padded, np.pad(land, pad, mode="edge"), drawn[pixels],
                                      drawn_land[pixels], sampler)
    if marine_biomes:
        # Use the World tiles' signed class edges at sea. Binary ocean
        # coverage remains independent of which reef or shelf class wins.
        sea_edges = pixels & ~drawn_land
        values = np.unique(classes[~land])
        coverage = None
        if sea_edges.any() and values.size > 1:
            from .map_tiles import (
                _marine_biome_edges, _marine_biome_sign, _marine_biome_warp, _marine_coverage,
            )
            offshore = _carried(classes, ~land)
            signs = [(value, _marine_biome_sign(offshore == value, wrap=False)) for value in values]
            warp = _marine_biome_warp(columns or classes.shape[1], cell_px, origin)
            x, y = sx[sea_edges], sy[sea_edges]
            if warp is not None:
                x, y = warp(x, y)
            drawn[sea_edges] = _marine_biome_edges(drawn[sea_edges], signs, x, y, wrap=False)
            inside = sea_edges & ~(nearest(land) > 0.5)
            coverage = _marine_coverage(drawn, signs, sx, sy, inside, wrap=False, warp=warp)
        return drawn.astype(np.int16), coverage
    return drawn.astype(np.int16)


def _map_colours(style: str, drawn: Mapping[str, Any], land: np.ndarray,
                 elevation: np.ndarray, shade: np.ndarray, include=None, lakes=True,
                 look=("natural", "glow"), soften_px: float = 0.0) -> Optional[np.ndarray]:
    """A window in the colours of the World map's own view (MAP_STYLES):
    the biome tiles' classes lit over the plain ground (world/map_tiles.py),
    the temperature sheet's ramp and the rainfall sheet's bands
    (world/render.py), or None when the window lacks the field. The bands
    read the rain smoothed over ``soften_px`` pixels."""
    if style == "biomes":
        classes = drawn.get("biome_id")
        if classes is None:
            return None
        from .biomes import BIOME_COLORS, BIOME_INDEX
        from .dynamic_map_paint import neutral_colours
        rgb = neutral_colours(elevation, land, shade, *look)
        classes = np.clip(np.asarray(classes, dtype=np.int64), 0, len(BIOME_COLORS) - 1)
        chosen = np.ones(len(BIOME_COLORS), dtype=bool)
        if include is not None:
            chosen[:] = False
            chosen[[BIOME_INDEX[key] for key in include if key in BIOME_INDEX]] = True
        palette = BIOME_COLORS.astype(float)
        light = (0.76 + 0.31 * shade)[..., None]
        neutral = rgb
        rgb = np.where(chosen[classes][..., None], palette[classes] * light, neutral)
        coverage = drawn.get("marine_coverage")
        if coverage is not None:
            at, votes = coverage
            rgb[at] = sum(np.where(chosen[vote][..., None], palette[vote] * light[at], neutral[at])
                          for vote in votes) / len(votes)
        lake = drawn.get("lake")
        if lakes and lake is not None:
            rgb = np.where(np.asarray(lake, dtype=bool)[..., None],
                           np.array([65.0, 120.0, 176.0]), rgb)
        return rgb
    if style == "temperature_map":
        temperature = drawn.get("temperature_c")
        if temperature is None:
            return None
        from matplotlib import colormaps
        field = np.clip((np.asarray(temperature, dtype=float) + 45.0) / 80.0, 0.0, 1.0)
        return colormaps["RdYlBu_r"](field)[..., :3] * 255.0
    if style == "rainfall_bands":
        rain = drawn.get("precip_mm")
        if rain is None:
            return None
        from PIL import ImageColor
        from .render import (PRECIPITATION_BOUNDS_MM, PRECIPITATION_COLORS,
                             PRECIPITATION_OCEAN_COLOR, PRECIPITATION_OVER_COLOR)
        palette = np.array([ImageColor.getrgb(colour) for colour in
                            (*PRECIPITATION_COLORS, PRECIPITATION_OVER_COLOR)], dtype=float)
        rain = np.asarray(rain, dtype=np.float32)
        if soften_px > 0.5:
            # The bands read the rain over half a saved cell: drawn round
            # every hillside's windward face they striped the plate.
            import cv2
            rain = cv2.GaussianBlur(rain, (0, 0), float(soften_px), borderType=cv2.BORDER_REFLECT)
        band = np.digitize(np.maximum(rain.astype(float), 0.0),
                           PRECIPITATION_BOUNDS_MM[1:], right=False)
        rgb = palette[np.clip(band, 0, len(palette) - 1)]
        return np.where(land[..., None], rgb,
                        np.array(ImageColor.getrgb(PRECIPITATION_OCEAN_COLOR), dtype=float))
    return None


def _sea_light(rgb, land, gradient_x, gradient_y, metres_per_cell: float, shallows):
    """``rgb``'s sea lit by the World map's one light (world/relief_light.py)
    on its floor's slopes (``gradient_x``, ``gradient_y``: metres a fine
    cell, east and south), as much as the look's shallows show it."""
    from . import relief_light
    from .map_appearance import sea_relief_shading
    land = np.asarray(land, dtype=bool)
    lit = relief_light.hillshade(np.asarray(gradient_x) / metres_per_cell,
                                 np.asarray(gradient_y) / metres_per_cell)
    value = np.where(land, 0.0, relief_light.relief(lit))
    return relief_light.apply(np.asarray(rgb, dtype=np.float32), value,
                              np.zeros(land.shape, dtype=bool),
                              sea=sea_relief_shading(shallows))


def render_window(result: Mapping[str, Any], out_path: str,
                  max_width: int = 1600, style: str = "relief",
                  pixels=None, include=None, lakes: bool = True,
                  look=("natural", "glow"), *, vector_water=False, relief_config=None,
                  palette="earth") -> str:
    """A shaded plate of a re-simulated window, with its own rivers.

    `style` picks what the shading carries: the ground's own height,
    or the temperature, rainfall or drainage solved on that ground.
    `pixels` asks for a plate that wide or wider (drawing_factor); drawn
    finer than its cells it has no river pixels, its rivers and coast are
    window_geography's lines. The MAP_STYLES draw it as the World map's own
    views; ``include`` (biome keys), ``lakes`` and ``look`` (its map style
    and shallows) are the biome view's choices.
    """
    from PIL import Image
    from . import planet_palette

    if style not in WINDOW_STYLES:
        raise ValueError(
            f"style must be one of {WINDOW_STYLES}, not {style!r}")

    factor = drawing_factor(result, pixels, max(max_width, MAX_DRAWN_WIDTH)) if pixels else 1
    drawn = _drawn(result, factor, marine_biomes=style == "biomes",
                   relief_plate=relief_config is not None and style == "relief")
    land, elevation, kind = drawn["land"], drawn["elevation"], drawn["kind"]
    rivers = drawn["rivers"]
    if relief_config is not None and style == "relief":
        from dataclasses import replace
        from types import SimpleNamespace
        from .render import render_relief
        from .sphere import Grid

        height, width = land.shape
        grid = Grid(width, height, relief_config.radius_km, drawing=True)
        north, south, west, east = result["extent"]
        grid.lat_deg = north - (np.arange(height) + 0.5) * (north - south) / height
        grid.lon_deg = west + (np.arange(width) + 0.5) * (east - west) / width
        grid.lat, grid.lon = np.deg2rad(grid.lat_deg), np.deg2rad(grid.lon_deg)
        grid.dlat_km = float(result.get("km_per_cell") or 1.0) / factor
        x_km = grid.dlat_km * (east - west) * height / ((north - south) * width)
        widths = x_km * np.maximum(np.cos(grid.lat[:, None]), 0.01)
        grid.dlon_km = np.broadcast_to(widths, land.shape)
        gradients = drawn.get("gradients")
        if gradients is None:
            from .relief_light import drawing_gradient
            east, south = drawing_gradient(elevation)
        else:
            south, east = gradients
        grid.terrain_slopes = (east / (factor * 1000 * grid.dlon_km),
                               south / (factor * 1000 * grid.dlat_km))
        lake = drawn["lake"] if lakes and drawn["lake"] is not None else np.zeros_like(land)
        water = SimpleNamespace(lake=lake, salt_pan=np.zeros_like(land))
        hydro = SimpleNamespace(displayed_lakes=water, displayed_delta_fan=np.zeros_like(land),
                                lake=lake, salt_pan=water.salt_pan)
        cfg = replace(relief_config, draw_graticule=False)
        render_relief(grid, cfg, elevation, land, hydro, out_path, map_style=look[0],
                      shallows=look[1], biome_id=drawn["biome_id"], draw_geography=False,
                      draw_rivers=False, ice_thickness=drawn.get("ice_thickness_m"),
                      palette=palette)
        return out_path

    # The same lighting as the world's relief sheet (render.hillshade),
    # on the window's own cell size.
    metres_per_cell = max(float(result.get("km_per_cell") or 1.0), 1e-3) * 1000.0
    if drawn.get("gradients") is not None:
        # Per fine cell already, each side's own (_drawn).
        gradient_y, gradient_x = drawn["gradients"]
    else:
        gradient_y, gradient_x = np.gradient(elevation)
    dzdx = gradient_x / metres_per_cell * 5.0
    dzdy = -gradient_y / metres_per_cell * 5.0
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    azimuth = np.deg2rad(360.0 - 315.0 + 90.0)
    altitude = np.deg2rad(42.0)
    shade = np.clip(np.sin(altitude) * np.cos(slope)
                    + np.cos(altitude) * np.sin(slope) * np.cos(azimuth - aspect),
                    0.0, 1.0)
    if land.any():
        low = float(np.percentile(elevation[land], 2))
        high = float(np.percentile(elevation[land], 98))
    else:
        low, high = -1.0, 1.0
    ramp = np.clip((elevation - low) / max(high - low, 1.0), 0.0, 1.0)
    sea = np.array([28.0, 62.0, 104.0])

    temperature = drawn["temperature_c"]
    precip = drawn["precip_mm"]
    flow = drawn["flow_accumulation_km2"]
    mapped = _map_colours(style, drawn, land, elevation, shade, include, lakes, look,
                          0.5 * int(result.get("scale") or 1) * int(drawn.get("factor") or 1))
    if mapped is not None:
        rgb = mapped
    elif style == "temperature" and temperature is not None:
        field = np.clip((np.asarray(temperature, dtype=float) + 25.0) / 60.0,
                        0.0, 1.0)
        tint = _ramp(field, [
            (0.0, (38, 52, 150)), (0.3, (98, 176, 226)), (0.5, (236, 236, 214)),
            (0.7, (238, 176, 70)), (1.0, (168, 28, 30))])
        rgb = tint * (0.55 + 0.6 * shade)[..., None]
        rgb = np.where(land[..., None], rgb, rgb * 0.72)
    elif style == "rainfall" and precip is not None:
        field = np.log1p(np.clip(np.asarray(precip, dtype=float), 0.0, None)) \
            / math.log1p(3000.0)
        tint = _ramp(field, [
            (0.0, (206, 172, 108)), (0.45, (168, 194, 96)),
            (0.7, (66, 152, 96)), (1.0, (30, 78, 160))])
        rgb = tint * (0.55 + 0.6 * shade)[..., None]
        rgb = np.where(land[..., None], rgb,
                       sea * (0.75 + 0.45 * shade[..., None]))
    elif style == "drainage" and flow is not None:
        accumulation = np.clip(np.asarray(flow, dtype=float), 0.0, None)
        top = float(accumulation[land].max()) if land.any() else 1.0
        field = np.log1p(accumulation) / max(math.log1p(top), 1e-6)
        base = np.stack([150 + 40 * ramp, 150 + 30 * ramp, 120 + 30 * ramp],
                        axis=-1) * (0.5 + 0.6 * shade)[..., None]
        wet = _ramp(field, [
            (0.0, (0, 0, 0)), (0.35, (120, 170, 210)), (1.0, (40, 110, 210))])
        mix = np.clip((field - 0.25) / 0.75, 0.0, 1.0)[..., None]
        rgb = base * (1.0 - mix) + wet * mix
        rgb = np.where(land[..., None], rgb,
                       sea * (0.75 + 0.45 * shade[..., None]))
    else:
        from .render import LAND_RAMP_STOPS, SEA_RAMP, land_ramp
        rgb = np.where(land[..., None], land_ramp(elevation, LAND_RAMP_STOPS),
                       SEA_RAMP(np.minimum(elevation, 0.0)))
        if drawn.get("ice_thickness_m") is not None:
            # An ice sheet drawn as ice, as the World map's relief draws it.
            from .ice_sheets import wash_ice_sheets
            rgb = wash_ice_sheets(np.array(rgb, dtype=float), land, drawn["ice_thickness_m"])
        rgb = rgb * np.where(land, 0.42 + 0.78 * shade, 1.0)[..., None]
        # The sea floor in the World map's one light, as its tiles' sea is.
        rgb = _sea_light(rgb, land, gradient_x, gradient_y, metres_per_cell, look[1])
        shelf = (~land) & (elevation > -260.0)
        rgb = np.where(shelf[..., None],
                       rgb * 0.85 + np.array([110.0, 168.0, 190.0]) * 0.15, rgb)
        if kind is not None and np.any(kind):
            # Reefs and lagoons, a seabed class (world/regional_deposits.py),
            # drawn as shapes.
            from .regional_coasts import seabed_masks, tint_seabed
            reef, shallow = seabed_masks(kind, as_shapes)
            rgb = np.where(land[..., None], rgb, tint_seabed(rgb, reef, shallow))
        built = drawn["built"]
        if built is not None and np.any(built):
            # A built island's paving in its own colour, as on the world map.
            from .biomes import BIOME_COLORS, BIOME_INDEX
            paving = BIOME_COLORS[BIOME_INDEX["built_ground"]].astype(float)
            rgb = np.where((np.asarray(built, dtype=bool) & land)[..., None],
                           paving * (0.42 + 0.78 * shade)[..., None], rgb)
        # Padded with its own edge, not rolled: rolled, the plate's first
        # row and column read the far edge's sea and were darkened as
        # coast, a dark seam between two windows laid side by side.
        around = np.pad(land, 1, mode="edge")
        coast = land & ~(around[:-2, 1:-1] & around[2:, 1:-1]
                         & around[1:-1, :-2] & around[1:-1, 2:])
        rgb = np.where(coast[..., None], rgb * 0.55, rgb)
        lake = drawn.get("lake")
        if lake is not None and np.any(lake):
            # The world's lakes, still water lit like the sea's shallows.
            rgb = np.where(np.asarray(lake, dtype=bool)[..., None],
                           LAKE_RGB * (0.86 + 0.18 * shade)[..., None], rgb)
    if rivers is not None and not vector_water and style in ("relief", "drainage", "biomes"):
        rgb[np.asarray(rivers, dtype=bool)] = np.array([64.0, 118.0, 176.0])
    if palette != planet_palette.EARTH and style in {"relief", "biomes"}:
        wet = drawn.get("lake") if lakes else None
        if rivers is not None and not vector_water:
            wet = np.asarray(rivers, dtype=bool) if wet is None else wet | rivers
        planet_palette.paint_ground(rgb, palette, elevation, land,
                                    biome_id=drawn["biome_id"], water=wet)

    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    if factor == 1 and image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.LANCZOS)
    image.save(out_path)
    return out_path


#: The parts a plate may be split into each way (web/map-sharpen.js): drawn
#: whole past 2,048 pixels, a 32x tile on large cells took 3.6 s and 1.7 GB,
#: and the browser held every pixel of it whether on screen or not.
PART_COUNTS = (2, 3, 4)
#: Fine cells a part is drawn with beyond its own on every side and then cut
#: off, so its smoothed coast, classes and light meet the next part's.
PART_PAD_CELLS = 4


def part_cells(size: int, part: int, count: int) -> Tuple[int, int]:
    """The fine cells, first and one past last, of part ``part`` of
    ``count`` along a side ``size`` fine cells long: whole divisions, as
    web/map-sharpen.js ``partCells`` takes them (a rounded half rounds
    differently there)."""
    return (int(part) * int(size) // int(count), (int(part) + 1) * int(size) // int(count))


def crop_result(result: Mapping[str, Any], rows: slice, columns: slice) -> Dict[str, Any]:
    """A re-simulated window cut to its fine ``rows`` and ``columns``, for
    drawing part of its plate: every field on its fine cells cut, its place
    (``extent``, the crisp edges' frame) moved to match. The routing's
    receivers point across the whole window and are left out."""
    land = np.asarray(result["land"])
    height, width = land.shape
    top, bottom = rows.start or 0, height if rows.stop is None else rows.stop
    left, right = columns.start or 0, width if columns.stop is None else columns.stop
    out: Dict[str, Any] = {}
    for name, value in result.items():
        if isinstance(value, np.ndarray) and value.shape[:2] == (height, width):
            out[name] = value[top:bottom, left:right]
        else:
            out[name] = value
    out["receiver"] = None
    out["shape"] = [bottom - top, right - left]
    # Where the part lies in the whole, for the class edges' wander.
    before = result.get("drawn_origin", (0, 0))
    out["drawn_origin"] = (before[0] + left, before[1] + top)
    out["drawn_columns"] = result.get("drawn_columns", width)
    # The whole window, for what a part reads off it all (the sea floor's
    # bounds, world/seafloor_detail.py ``window_floor``).
    out["whole"] = result.get("whole") or result
    north, south, west, east = result["extent"]
    dlat, dlon = (north - south) / height, (east - west) / width
    out["extent"] = [north - top * dlat, north - bottom * dlat,
                     west + left * dlon, west + right * dlon]
    frame = result.get("crisp_frame")
    if frame:
        out["crisp_frame"] = {**frame, "north": frame["north"] - top * frame["dlat"],
                              "west": frame["west"] + left * frame["dlon"]}
    return out


def part_crop(result: Mapping[str, Any], part: Tuple[int, int, int], factor: int,
              pad: int = PART_PAD_CELLS):
    """The window cut to part ``(column, row, count)`` and ``pad`` fine cells
    beyond it (``crop_result``), the slices that cut it from the window's
    fine cells, and the box (left, top, right, bottom), in the cut window's
    pixels at ``factor`` a fine cell, that is the part's own plate."""
    column, row, count = (int(value) for value in part)
    if count not in PART_COUNTS or not (0 <= column < count and 0 <= row < count):
        raise ValueError(f"part must be a column and a row under a count of {PART_COUNTS}")
    height, width = np.shape(result["land"])
    x0, x1 = part_cells(width, column, count)
    y0, y1 = part_cells(height, row, count)
    top, bottom = max(0, y0 - pad), min(height, y1 + pad)
    left, right = max(0, x0 - pad), min(width, x1 + pad)
    rows, columns = slice(top, bottom), slice(left, right)
    box = ((x0 - left) * factor, (y0 - top) * factor, (x1 - left) * factor, (y1 - top) * factor)
    return crop_result(result, rows, columns), (rows, columns), box


def render_part(result: Mapping[str, Any], out_path: str, part: Tuple[int, int, int],
                pixels: int, style: str = "relief", include=None, lakes: bool = True,
                look=("natural", "glow"), *, vector_water=False, relief_config=None,
                palette="earth") -> str:
    """Part ``(column, row, count)`` of the plate a window is drawn as at
    ``pixels`` wide or wider, up to MAX_PARTED_WIDTH (window_geography with
    the same ``pixels`` and width lays its lines on that whole plate): the
    same pixels, drawn from the part's own fine cells and a few beyond it,
    so only the part is drawn."""
    from PIL import Image

    factor = drawing_factor(result, pixels, MAX_PARTED_WIDTH)
    pad = PART_PAD_CELLS
    if style == "rainfall_bands":
        # Its bands read the rain smoothed over half a saved cell.
        pad += int(math.ceil(1.5 * int(result.get("scale") or 1)))
    elif style == "biomes":
        # Marine classes can be carried three cells, then filtered over
        # three more and sampled with two cells of bicubic support.
        pad = max(pad, 8)
    piece, _cut, box = part_crop(result, part, factor, pad)
    drawn_width = factor * int(np.shape(piece["land"])[1])
    render_window(piece, out_path, max_width=drawn_width, style=style, pixels=drawn_width,
                  include=include, lakes=lakes, look=look,
                  vector_water=vector_water, relief_config=relief_config, palette=palette)
    with Image.open(out_path) as image:
        cut = image.crop(box)
        cut.load()
    cut.save(out_path)
    return out_path
