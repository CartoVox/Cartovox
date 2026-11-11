"""The coast a child map draws below its parent's cell size.

At the Full tier a cell is 26.6 km across and a fjord 1 to 5 km wide, so the
world keeps its sub-cell coast as saved fields rather than cells
(world/glaciation.py, world/coastal_erosion.py, world/coastal_forms.py). A
child map refined 8x or 16x has cells of 3.3 or 1.7 km, and draws them from
those fields on its own ground:

* **Fjords.** Where the world saved ``fjord_density`` (the outlet glaciers'
  trough depth over :data:`world.glaciation.FJORD_NOTCH_M`), the child's own
  valleys that reach the sea become troughs: the ice ran down the valleys to
  the sea, and the world does not save its flow direction, so the trough
  follows the valley's steepest descent to the shore. A valley becomes a
  trough when its catchment is at least :data:`FJORD_CATCHMENT_KM2` over the
  density, so where the density is high the side valleys are troughs too and
  the fjord branches. Its floor stands the glaciation's trough depth below
  the sea (less for a small catchment), with a sill at the mouth as the
  world's fjords have; it is :data:`FJORD_WIDTH_KM` wide, U-shaped, and
  drawn only where it covers half a fine cell, so a 2x map draws none of
  its own and a 16x map draws them three cells wide.
* **Drowned valleys.** Where the world drowned its coast
  (``coastal_form_m`` below zero), the child's own rivers cut their lower
  valleys toward the world's lowstand and the sea stands in them, as the
  world's own step does (:func:`world.coastal_forms.incision_m`), at the
  child's catchments, so a 16x map drowns the side valleys a 26 km cell
  could not. At a mouth with a macrotidal range (``coastal_tidal_range_m``)
  the funnel narrows inland up the child's main river
  (:func:`world.coastal_forms.funnel`).
* **Worn coasts.** Where the waves cut the world's coast back or raised a
  cliff (``coastal_wear_m``), the coast band's generated detail is drawn as
  headlands and bays (a smoother, sharpened pattern) rather than plain
  noise, a cliffed shore stands at the cell's land height at its edge, and a
  cut one keeps its wave-cut platform offshore.

Every drowned cell joins the sea through drowned cells or the sea itself
(never a lake: a hollow the parent holds as land, a lake or a salt pan, and
the cells beside them, are never drowned), and a parent land cell keeps at
least :data:`MIN_BLOCK_LAND` of its fine cells as land, so the coast still
matches the parent's at the parent's scale. The drowned cells are held at
their floor while each parent cell's mean height is put back on the rest
(:func:`world.regional_refinement_geometry.conserve`, ``fixed``): the fjord's
walls rise by what its trough took.

Barrier islands, lagoons, reefs and cays raise sea to land rather than drown
land; :class:`CoastShape` carries ``raised`` and ``top`` for them and the
child's coast guard honours both.

A window with none of these fields, or none set inside it, is refined exactly
as before.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import numpy as np

from . import downscale as ds
from .coastal_erosion import PLATFORM_M
from .coastal_forms import (
    COVER_SHARE,
    ESTUARY_LENGTHS,
    ESTUARY_MIN_TIDE_M,
    MAX_REACH_KM,
    MIN_DEPTH_M,
    funnel,
    incision_m,
    lowstand_m,
    reach_km,
    valley_width_km,
)
from .glaciation import FJORD_NOTCH_M, FJORD_REACH_KM, FJORD_SILL_MIN_M, FJORD_SILL_SHARE
from .regional_deposits import FIELDS as DEPOSIT_FIELDS
from .regional_deposits import KINDS as DEPOSIT_KINDS
from .regional_deposits import MAX_SEA_BLOCK_LAND
from .regional_deposits import SEED_SALT as DEPOSIT_SEED_SALT
from .regional_refinement_geometry import _neighbourhood, _take

#: Saved fields a child map's coast reads. Any may be missing.
COAST_FIELDS = ("fjord_density", "coastal_wear_m", "coastal_form_m", "coastal_tidal_range_m",
                *DEPOSIT_FIELDS)

#: Least fjord density a trough is cut at (a 50 m trough).
FJORD_MIN_DENSITY = 0.2
#: Catchment a valley needs, at a density of 1, to have carried an outlet
#: glacier to the sea (km²); at density d it needs this over d.
FJORD_CATCHMENT_KM2 = 150.0
#: Catchment at which a trough is as deep and wide as its density allows
#: (km²); a smaller one is cut shallower and narrower, by the square root of
#: its share, to no less than :data:`FJORD_SMALLEST`.
FJORD_FULL_KM2 = 2000.0
FJORD_SMALLEST = 0.3
#: A fjord's width, km: Earth's run about 1 to 5 km (Sognefjord 4.5).
FJORD_WIDTH_KM = (1.0, 5.0)
#: How far in from its mouth a fjord stands on its sill, km.
FJORD_SILL_KM = 3.0
#: Least catchment a river needs to open a tidal funnel at its mouth (km²):
#: a stream's mouth on a macrotidal shore is a creek, not an estuary.
ESTUARY_MIN_KM2 = 1000.0
#: Least share of a parent land cell's fine cells left as land.
MIN_BLOCK_LAND = 0.6
#: Wave wear (metres, either sign) at which a coast band is drawn wholly as
#: headlands and bays.
WEAR_FULL_M = 20.0
#: How sharply the headland-and-bay pattern goes from one to the other.
WEAR_SHARPNESS = 2.5
#: Own noise stream for the headlands and bays, so the rest of the child map
#: draws the same numbers whether or not its coast was worn.
WEAR_SEED_SALT = 0xC0A57_B4F
#: Fine cells out from a worn shore the wave-cut platform reaches.
PLATFORM_CELLS = 2
#: Most rounds of tidying the finished coast (:func:`settle`); each ends
#: with every parent cell's mean exact.
SETTLE_ROUNDS = 8

#: What each drawn cell is: drowned land, and what the sea built
#: (world/regional_deposits.py).
KINDS = {"fjord": 1, "drowned_valley": 2, "estuary": 3, **DEPOSIT_KINDS}
#: Kinds drawn as water from their own cells, kinds drawn as land, and the
#: reef classes of the seabed (water left at its depth).
WATER_KINDS = (1, 2, 3, KINDS["lagoon"], KINDS["inlet"])
LAND_KINDS = (KINDS["barrier"], KINDS["spit"], KINDS["cay"], KINDS["atoll_island"])
REEF_KINDS = (KINDS["fringing_reef"], KINDS["barrier_reef"], KINDS["bank_reef"],
              KINDS["atoll_reef"])
SHALLOW_KINDS = (KINDS["lagoon"], KINDS["reef_lagoon"])
#: What the sea sank to a depth of its own: lagoons, inlets and an atoll's
#: lagoon (``CoastShape.forms``).
SUNK_FORM_KINDS = (KINDS["lagoon"], KINDS["inlet"], KINDS["reef_lagoon"])
#: Reef and lagoon tints on the sheets.
REEF_TINT = np.array([86.0, 200.0, 186.0])
LAGOON_TINT = np.array([150.0, 214.0, 206.0])


def settle_seabed(shaped, land):
    """The seabed classes left on what the means put back made land: a
    reef or a reef's lagoon there is not drawn."""
    if shaped is not None:
        seabed = np.isin(shaped.kind, (*REEF_KINDS, KINDS["reef_lagoon"]))
        shaped.kind = np.where(seabed & land, 0, shaped.kind).astype(np.int8)


def drawn_water(kind):
    return np.isin(kind, WATER_KINDS)


def drawn_land(kind):
    return np.isin(kind, LAND_KINDS)


def seabed_masks(kind, sample):
    """Reef and lagoon masks at a sheet's pixels: ``sample`` interpolates a
    fine field to them, so their edges are as smooth as the coast's."""
    kind = np.asarray(kind)
    return (sample(np.isin(kind, REEF_KINDS).astype(float)) > 0.5,
            sample(np.isin(kind, SHALLOW_KINDS).astype(float)) > 0.5)


def tint_seabed(rgb, reef, shallow, stipple=False):
    """Reefs and lagoons on a sheet; an art view's reefs are stippled as well
    as tinted."""
    rgb = np.where(shallow[..., None], rgb * 0.6 + LAGOON_TINT * 0.4, rgb)
    rgb = np.where(reef[..., None], rgb * 0.55 + REEF_TINT * 0.45, rgb)
    if stipple and reef.any():
        rows, cols = np.indices(reef.shape)
        dots = reef & (rows % 3 == 0) & ((cols + rows // 3) % 3 == 0)
        rgb = np.where(dots[..., None], rgb * 0.7, rgb)
    return rgb


@dataclass
class CoastShape:
    """What a child map's coast forms did: cells put below the sea (``water``
    at ``floor``), cells raised above it (``raised`` to ``top``; none yet),
    the ground with its cliffs and platforms, and the cells held while the
    parent's cell means are put back (``hold``)."""

    elevation: np.ndarray
    water: np.ndarray
    floor: np.ndarray
    kind: np.ndarray
    raised: Optional[np.ndarray] = None
    top: Optional[np.ndarray] = None
    #: Cells the parent's cell means are not put back on: the drowned cells
    #: and the sea that joins them to the open sea.
    hold: Optional[np.ndarray] = None
    #: Held cells that are what the sea built at its own height or depth
    #: (barriers, spits, cays and atoll islands at their crests; lagoons and
    #: inlets at their floors): never let go to share a parent cell's mean.
    forms: Optional[np.ndarray] = None
    report: Dict[str, Any] = field(default_factory=dict)


#: How far above the datum the guard keeps interior land, and below it open
#: sea, metres.
GUARD_MARGIN_M = 1.0


def guard(values, *, keep_land, keep_sea, held, sea_level, shaped=None,
          margin=GUARD_MARGIN_M):
    """The coast guard: interior land stays land and open sea stays sea,
    except what the coast forms drowned (held at its floor) and what the sea
    built (held at its top). A hollow below the datum the parent holds as
    land (``held``) keeps its own depth."""
    low, high = bounds(keep_land=keep_land, keep_sea=keep_sea, held=held,
                       sea_level=sea_level, shaped=shaped, margin=margin)
    return np.minimum(np.maximum(values, low), high)


def bounds(*, keep_land, keep_sea, held, sea_level, shaped=None, margin=GUARD_MARGIN_M):
    """The coast guard as each cell's least and greatest height (minus and
    plus infinity where it sets none): ``guard`` is the values clipped to them."""
    low = np.full(keep_land.shape, -np.inf)
    high = np.full(keep_land.shape, np.inf)
    water = np.zeros(keep_land.shape, dtype=bool) if shaped is None else shaped.water
    raised = None if shaped is None else shaped.raised
    low = np.where(keep_land & ~held & ~water, sea_level + margin, low)
    high = np.where(keep_sea if raised is None else keep_sea & ~raised, sea_level - margin, high)
    if raised is not None:
        low = np.where(raised, np.maximum(low, shaped.top), low)
    if shaped is not None:
        high = np.where(water, np.minimum(high, shaped.floor), high)
    return low, high


#: A strait or land bridge is narrow, and its link is kept, when the other
#: kind lies within this many parent cells on both sides across it.
LINK_REACH_CELLS = 2
#: Half the width of a kept link, fine cells: three cells wide, so it is
#: joined side to side however the fine grid lies across the parent's.
LINK_HALF_WIDTH_CELLS = 1.5


def _shifted(mask, dy, dx, wrap):
    """``mask`` read ``dy`` rows and ``dx`` columns away: edges repeat,
    columns wrap when ``wrap``."""
    h, w = mask.shape
    rows = np.clip(np.arange(h) + dy, 0, h - 1)
    cols = np.arange(w) + dx
    cols = np.mod(cols, w) if wrap else np.clip(cols, 0, w - 1)
    return mask[rows][:, cols]


def narrow_pairs(parent_land, reach=LINK_REACH_CELLS, wrap=False):
    """The parent's narrow links: ``(east, south)``, true at a cell whose
    pair with its east (south) neighbour is one kind, sea or land, with the
    other kind within ``reach`` cells on both sides across the pair. A
    strait one parent cell wide is a row of such pairs, and so is a land
    bridge. Pairs are side to side, as the world joins its sea and its land
    (world/analysis.py label_components); columns wrap when ``wrap``."""
    land = np.asarray(parent_land, dtype=bool)
    h, w = land.shape
    east = np.zeros(land.shape, dtype=bool)
    south = np.zeros(land.shape, dtype=bool)
    for kind in (False, True):
        mine = land == kind
        other = ~mine
        near = {}
        for name, (dy, dx) in (("north", (-1, 0)), ("south", (1, 0)),
                               ("west", (0, -1)), ("east", (0, 1))):
            found = np.zeros(land.shape, dtype=bool)
            for k in range(1, int(reach) + 1):
                found |= _shifted(other, dy * k, dx * k, wrap)
            near[name] = found
        # The pair beside: with no wrap the last column (row) has none.
        mine_e = _shifted(mine, 0, 1, wrap)
        north_e = _shifted(near["north"], 0, 1, wrap)
        south_e = _shifted(near["south"], 0, 1, wrap)
        pair = mine & mine_e & (near["north"] | north_e) & (near["south"] | south_e)
        if not wrap:
            pair[:, -1] = False
        east |= pair
        mine_s = _shifted(mine, 1, 0, False)
        west_s = _shifted(near["west"], 1, 0, False)
        east_s = _shifted(near["east"], 1, 0, False)
        pair = mine & mine_s & (near["west"] | west_s) & (near["east"] | east_s)
        pair[-1, :] = False
        south |= pair
    return east, south


def _per_cell(values, wrap_width=None):
    """How far ``values`` (fine-shaped parent coordinates) move per fine
    cell, in any direction: the length of its gradient."""
    values = np.asarray(values, dtype=float)
    out = np.zeros(values.shape)
    for axis in (0, 1):
        if values.shape[axis] < 2:
            continue
        step = np.diff(values, axis=axis)
        if wrap_width:
            step = (step + wrap_width / 2.0) % wrap_width - wrap_width / 2.0
        pad = [(0, 0), (0, 0)]
        pad[axis] = (0, 1)
        forward = np.pad(step, pad, mode="edge")
        out += forward * forward
    return np.sqrt(out)


def narrow_links(parent_land, row, col, fy, fx, *, wrap_width=None,
                 reach=LINK_REACH_CELLS, half_width=LINK_HALF_WIDTH_CELLS):
    """The fine cells that keep the parent's narrow straits open and its
    narrow land bridges whole: ``(sea, land)`` masks, or ``(None, None)``.

    Each narrow pair (:func:`narrow_pairs`) is joined by a band
    ``2 * half_width`` fine cells wide from one cell's centre to the other's,
    on those two cells only: sea for a strait, land for a bridge. The fine
    coast may move anywhere else within its cells, but cannot close a
    strait the parent has open or cut a bridge it has whole, so what joins
    on the parent joins at every finer level. ``row`` and ``col`` are each
    fine cell's parent cell, ``fy`` and ``fx`` its parent coordinates (cell
    centres at whole numbers); ``wrap_width``, when the parent's columns
    wrap, is their count."""
    land = np.asarray(parent_land, dtype=bool)
    east, south = narrow_pairs(land, reach, wrap=bool(wrap_width))
    if not east.any() and not south.any():
        return None, None
    h, w = land.shape
    row = np.asarray(row, dtype=np.int64)
    col = np.asarray(col, dtype=np.int64)
    dy = np.asarray(fy, dtype=float) - row
    dx = np.asarray(fx, dtype=float) - col
    if wrap_width:
        dx = (dx + wrap_width / 2.0) % wrap_width - wrap_width / 2.0
    # Half the band, in parent cells, at each fine cell.
    half_y = np.minimum(half_width * _per_cell(fy), 0.5)
    half_x = np.minimum(half_width * _per_cell(fx, wrap_width), 0.5)
    west_col = np.mod(col - 1, w) if wrap_width else np.maximum(col - 1, 0)
    has_west = np.ones(col.shape, dtype=bool) if wrap_width else col > 0
    across = (np.abs(dy) <= half_y) & (np.abs(dx) <= 0.5)
    band = across & (((dx >= 0.0) & east[row, col])
                     | ((dx <= 0.0) & has_west & east[row, west_col]))
    along = (np.abs(dx) <= half_x) & (np.abs(dy) <= 0.5)
    band |= along & (((dy >= 0.0) & south[row, col])
                     | ((dy <= 0.0) & (row > 0) & south[np.maximum(row - 1, 0), col]))
    if not band.any():
        return None, None
    parent = land[row, col]
    sea, kept = _side_to_side(band & ~parent), _side_to_side(band & parent)
    # A corner taken for one link is never taken from another's band.
    return sea & ~(band & parent), kept & ~(band & ~parent) & ~sea


def _side_to_side(band):
    """``band`` with a cell added at every corner its cells meet only at,
    so it is joined side to side: near the poles a world cell is narrower
    than a fine cell, and a band one cell across steps diagonally."""
    out = band.copy()
    for dx in (-1, 1):
        # Cells that touch diagonally (down a row and dx along), with
        # neither cell between them on the band: take the one below.
        diagonal = np.zeros(band.shape, dtype=bool)
        below = np.zeros(band.shape, dtype=bool)
        beside = np.zeros(band.shape, dtype=bool)
        if dx > 0:
            diagonal[:-1, :-1] = band[1:, 1:]
            beside[:, :-1] = band[:, 1:]
        else:
            diagonal[:-1, 1:] = band[1:, :-1]
            beside[:, 1:] = band[:, :-1]
        below[:-1] = band[1:]
        lone = band & diagonal & ~below & ~beside
        out[1:] |= lone[:-1]
    return out


# ---------------------------------------------------------------------------
# A finer step's own coast
# ---------------------------------------------------------------------------

#: How far the finer heights' detail moves a finer step's coast, in the
#: step above's cells: where the ground stands higher the land reaches
#: further out.
SHORE_HEIGHT_WEIGHT = 0.5
#: How far the coast's own noise moves it, in the step above's cells.
SHORE_NOISE_WEIGHT = 1.0
#: The coast's own noise's longest wave, in the step above's cells: its
#: bays and headlands are a few cells across, not one.
SHORE_NOISE_CELLS = 4
#: The step above's land is read between its cells' middles blurred over
#: this many of its cells (a Gaussian's sigma), so a corner of its cells is
#: rounded and a straight run of them is a coast the noise can move.
SHORE_BLUR_CELLS = 1.0
#: Passes putting the step above's land back over each 3 x 3 of its cells.
SHORE_AREA_PASSES = 3
#: How far each 3 x 3 of the step above's cells may hold more or less land
#: than it does before a pass moves the coast back, as a share of a cell
#: (averaged over the nine).
SHORE_AREA_TOLERANCE = 0.1
#: How strongly each pass moves the coast towards the step above's land,
#: per cell of land too many or too few over a 3 x 3 of its cells.
SHORE_AREA_GAIN = 1.0


def shore_skeleton(coarse_land, factor):
    """The fine cells of a finer step whose land or sea is the step above's,
    and that kind: ``(forced, land)``, fine-shaped.

    Each cell of the step above keeps a fine cell of its own kind (its
    anchor: at its middle, or pushed to its side away from the cells of
    the other kind round it), a line of them from it to each side
    neighbour of its own kind (meeting the neighbour's along the edge they
    share), and where four of its cells meet as a checkerboard (a saddle:
    land corner to corner, sea corner to corner) a stair from it to that
    corner. So the fine land of each of its islands is joined side to side
    as its cells are, the fine sea of each of its seas likewise, and
    neither crosses the other: what is one island or one sea on the step
    above is one on the finer step, and what is two is two. Along a coast
    the lines keep to the side away from it, so the coast is free to move
    most of a cell either way. ``factor`` fine cells to a cell, blocks
    aligned."""
    land = np.asarray(coarse_land, dtype=bool)
    f = int(factor)
    mid = (f - 1) // 2
    rows, cols = land.shape
    padded = np.pad(land, 1, mode="edge")

    def beside(dy, dx):
        return padded[1 + dy:1 + dy + rows, 1 + dx:1 + dx + cols]

    # The anchor, pushed away from the other kind round the cell.
    push_y = np.zeros(land.shape, dtype=int)
    push_x = np.zeros(land.shape, dtype=int)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                other = beside(dy, dx) != land
                push_y += dy * other
                push_x += dx * other
    places = np.array([f - 1, mid, 0])
    anchor_row = places[np.sign(push_y) + 1]
    anchor_col = places[np.sign(push_x) + 1]

    def template(cells):
        out = np.zeros((f, f), dtype=np.uint8)
        for row, col in cells:
            out[row, col] = 1
        return out

    forced = np.zeros((rows * f, cols * f), dtype=bool)

    def lay(where, cells):
        if where.any():
            forced[...] |= np.kron(where.astype(np.uint8), template(cells)).astype(bool)

    def line(a, b):
        """Fine cells from ``a`` to ``b`` (row, col), side to side: along
        the row first, then the column."""
        (r0, c0), (r1, c1) = a, b
        cells = [(r0, c) for c in range(min(c0, c1), max(c0, c1) + 1)]
        cells += [(r, c1) for r in range(min(r0, r1), max(r0, r1) + 1)]
        return cells

    same = {name: np.zeros(land.shape, dtype=bool) for name in ("east", "south", "west", "north")}
    same["east"][:, :-1] = land[:, :-1] == land[:, 1:]
    same["south"][:-1, :] = land[:-1, :] == land[1:, :]
    same["west"][:, 1:] = same["east"][:, :-1]
    same["north"][1:, :] = same["south"][:-1, :]
    east_row = np.zeros(land.shape, dtype=int)
    east_row[:, :-1] = anchor_row[:, 1:]
    south_col = np.zeros(land.shape, dtype=int)
    south_col[:-1, :] = anchor_col[1:, :]
    # Saddles: the corner between rows i, i+1 and columns j, j+1, from
    # each of its four cells.
    corners = []
    if rows > 1 and cols > 1:
        saddle = ((land[:-1, :-1] == land[1:, 1:]) & (land[:-1, 1:] == land[1:, :-1])
                  & (land[:-1, :-1] != land[:-1, 1:]))
        for (dy, dx), end in (((0, 0), (f - 1, f - 1)), ((0, 1), (f - 1, 0)),
                              ((1, 0), (0, f - 1)), ((1, 1), (0, 0))):
            where = np.zeros(land.shape, dtype=bool)
            where[dy:dy + saddle.shape[0], dx:dx + saddle.shape[1]] |= saddle
            if where.any():
                corners.append((where, end))
    for ar in sorted(set(places.tolist())):
        for ac in sorted(set(places.tolist())):
            here = (anchor_row == ar) & (anchor_col == ac)
            lay(here, [(ar, ac)])
            lay(here & same["west"], line((ar, ac), (ar, 0)))
            lay(here & same["north"], line((ar, ac), (0, ac)))
            for other in sorted(set(places.tolist())):
                # To the east and south neighbours' anchors' rows and
                # columns, along this cell's own edge.
                lay(here & same["east"] & (east_row == other), line((ar, ac), (other, f - 1)))
                lay(here & same["south"] & (south_col == other),
                    [(r, ac) for r in range(ar, f)] + [(f - 1, c) for c in
                                                       range(min(ac, other), max(ac, other) + 1)])
            for corner, end in corners:
                lay(here & corner, _stair((ar, ac), end))
    return forced, ds._expand(land, f).astype(bool)


def _stair(start, end):
    """Fine cells from ``start`` to ``end`` (row, col), side to side, one
    step across and one down in turn."""
    row, col = start
    cells = [(row, col)]
    while (row, col) != end:
        if col != end[1]:
            col += 1 if end[1] > col else -1
            cells.append((row, col))
        if row != end[0]:
            row += 1 if end[0] > row else -1
            cells.append((row, col))
    return cells


def free_shore(coarse_land, factor, wander):
    """A finer step's own land: its coast drawn where the fine ground puts
    it, not along the step above's cell edges.

    The step above's land, blurred over :data:`SHORE_BLUR_CELLS` of its
    cells and read smoothly between their middles (half way is the coast),
    is moved by ``wander`` (fine-shaped, in the step above's cells: the
    finer heights' detail and the coast's own noise), so the coast cuts
    across the step above's cells as the ground runs. Over
    each 3 x 3 of the step above's cells the land is kept to its land
    (:data:`SHORE_AREA_PASSES` passes moving the coast towards it), the
    fine cells :func:`shore_skeleton` names keep their kind, so islands and
    straits join as the step above's do, and a speck of land or water the
    wandering left apart from any is given back to what is round it."""
    import cv2
    land = np.asarray(coarse_land, dtype=bool)
    f = int(factor)
    forced, kind = shore_skeleton(land, f)
    read = cv2.GaussianBlur(land.astype(np.float32), (0, 0), SHORE_BLUR_CELLS,
                            borderType=cv2.BORDER_REPLICATE).astype(float)
    score = ds._bilinear(read, f) - 0.5 + np.asarray(wander, dtype=float)

    def draw():
        return np.where(forced, kind, score > 0.0)

    shore = draw()
    for _ in range(SHORE_AREA_PASSES):
        error = _neighbourhood(ds._block_mean(shore.astype(float), f) - land, np.mean)
        excess = np.sign(error) * np.maximum(np.abs(error) - SHORE_AREA_TOLERANCE, 0.0)
        score = score - SHORE_AREA_GAIN * ds._bilinear(excess, f)
        shore = draw()
    # Specks: fine land holding none of the step above's land (and fine
    # water none of its water) that the window's edge does not cut.
    for kind_of in (True, False):
        mine = shore == kind_of
        count, labels = cv2.connectedComponents(mine.astype(np.uint8), connectivity=4)
        held = np.zeros(count, dtype=bool)
        held[np.unique(labels[forced & (kind == kind_of)])] = True
        held[np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))] = True
        held[0] = True
        shore = np.where(held[labels], shore, not kind_of)
    return shore


def block_links(coarse_land, factor):
    """:func:`narrow_links` on a window refined ``factor`` times in plain
    blocks (a child map, the HD region)."""
    rows, cols = np.asarray(coarse_land).shape
    fy = np.broadcast_to(((np.arange(rows * factor) + 0.5) / factor - 0.5)[:, None],
                         (rows * factor, cols * factor))
    fx = np.broadcast_to(((np.arange(cols * factor) + 0.5) / factor - 0.5)[None, :],
                         (rows * factor, cols * factor))
    row = np.broadcast_to((np.arange(rows * factor) // factor)[:, None], fy.shape)
    col = np.broadcast_to((np.arange(cols * factor) // factor)[None, :], fy.shape)
    sea, land = narrow_links(coarse_land, row, col, fy, fx)
    return None if sea is None else (sea, land)


def settle(z, target, factor, *, keep_land, keep_sea, held, sea_level, shaped, coarse_land,
           margin=GUARD_MARGIN_M, conserve=None, floor=None, links=None, own_coast=False):
    """The finished ground: each parent cell's mean put back exactly
    (``target``) with the coast guard kept, and the coast tidied at the
    parent's scale. Rounds, each ending exact
    (:func:`world.regional_refinement_geometry.conserve_within`); between
    them, water the generated coast closed off from the open sea is dealt
    with. Water mostly over the parent's sea is the parent's, and is joined
    to the open sea again by its cheapest way, as a lagoon is
    (:func:`world.regional_deposits._open_lagoons`), the way held a metre
    under; a pool mostly over the parent's land is lifted a metre above the
    sea (it is not sea; the parent's lakes are drawn on the land later),
    unless the coast forms hold it. A parent sea cell more than
    :data:`MAX_SEA_BLOCK_LAND` land sinks its land nearest the open sea,
    lowest first, a metre under. Returns the ground and what was done.

    The cells the coast forms hold (``shaped.hold``) keep their heights,
    unless every cell of their parent cell is held, or so many are that the
    mean would fall on a handful of cells
    (:func:`world.regional_refinement_geometry.release_pinned`); what the
    sea built (``shaped.forms``) keeps its heights then too.

    ``margin`` is the guard's (:data:`GUARD_MARGIN_M`), and the metre pools
    are lifted and land sunk by. ``conserve`` keeps the means (by default
    ``conserve_within``, which clips to the bounds); ``floor``, when given,
    is the deepest its sea may go: a bound the default clips to, or passed
    on to ``conserve`` (one that takes it: ``conserve_within_room``).

    ``links`` (:func:`block_links`, sea and land) keep the parent's narrow
    straits sea and its narrow land bridges land: a fjord or drowned valley
    across a bridge is not drawn there; what the sea built stands, its
    lagoons open to the sea by their own ways.

    ``own_coast``: the coast guard holds a finer step's own coast
    (:func:`free_shore`), whose land over a parent sea cell is its own, so
    no parent sea cell's land is sunk to :data:`MAX_SEA_BLOCK_LAND`."""
    import cv2
    from .regional_deposits import _open_lagoons
    from .regional_refinement_geometry import conserve_within, release_pinned
    conserve_within = conserve or conserve_within
    low, high = bounds(keep_land=keep_land, keep_sea=keep_sea, held=held,
                       sea_level=sea_level, shaped=shaped, margin=margin)
    fixed = None if shaped is None else shaped.hold
    # A kept land bridge is never cut to open a lagoon.
    bridge = np.zeros(z.shape, dtype=bool)
    if links is not None:
        sea_link, land_link = links
        sea_link = sea_link & ~held
        land_link = land_link & ~held
        bridge = land_link
        drawn_wet = np.zeros(z.shape, dtype=bool) if shaped is None else shaped.water
        drawn_dry = (np.zeros(z.shape, dtype=bool) if shaped is None or shaped.raised is None
                     else shaped.raised)
        # What the sea built (barriers, spits, cays) stands: its lagoons
        # keep their own ways to the sea (_open_lagoons). A fjord or drowned
        # valley the coast forms cut across a bridge is not drawn there.
        sea_link = sea_link & ~drawn_dry
        crossing = land_link & drawn_wet
        low = np.where(land_link, np.maximum(low, sea_level + margin), low)
        high = np.where(land_link & drawn_wet, np.inf, high)
        high = np.where(sea_link, np.minimum(high, sea_level - margin), high)
        if fixed is not None:
            fixed = fixed & ~crossing
        if shaped is not None:
            shaped.kind = np.where(crossing, 0, shaped.kind).astype(np.int8)
            shaped.water = shaped.water & ~land_link
    edge = np.zeros(z.shape, dtype=bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    rows, cols = coarse_land.shape
    ceiling = int(MAX_SEA_BLOCK_LAND * factor * factor)
    parent_sea = ds._expand(~coarse_land, factor).astype(bool)
    block_of = ((np.arange(z.shape[0])[:, None] // factor) * cols
                + (np.arange(z.shape[1])[None, :] // factor))
    free = np.ones(z.shape, dtype=bool) if fixed is None else ~fixed
    near_held = _neighbourhood(held, np.max)
    raised = (np.zeros(z.shape, dtype=bool) if shaped is None or shaped.raised is None
              else shaped.raised)
    # The parent's sea that its open sea or the window's edge reaches, corner
    # to corner as the world's sea is joined; what it does not reach, and
    # what no way reaches here, is the parent's own closed water: left be.
    _count, parent_labels = cv2.connectedComponents((~coarse_land).astype(np.uint8),
                                                    connectivity=8)
    rim = np.zeros(coarse_land.shape, dtype=bool)
    rim[0, :] = rim[-1, :] = rim[:, 0] = rim[:, -1] = True
    reached = np.unique(parent_labels[~coarse_land & (rim | ~_neighbourhood(coarse_land, np.max))])
    parent_open = ds._expand(~coarse_land & np.isin(parent_labels, reached), factor).astype(bool)
    kept = np.zeros(z.shape, dtype=bool)
    report = {"rounds": 0, "pool_cells_lifted": 0, "sea_cells_joined": 0,
              "channel_cells_opened": 0, "sea_cells_sunk": 0}

    def loose():
        # A parent cell the coast forms hold whole, whose mean their own
        # heights cannot make: its water stays the least depth any is drawn
        # at, and what the sea raised a metre up.
        if shaped is None:
            return None
        lifted = np.zeros(z.shape, dtype=bool) if shaped.raised is None else shaped.raised
        return (np.where(lifted, sea_level + margin, low),
                np.where(shaped.water, sea_level - MIN_DEPTH_M, high))

    def keep_means(z, low, high):
        # The held cells that would leave a parent cell's correction to a
        # handful of its cells move too: no lone pit beside a held fjord.
        hold = None if fixed is None else release_pinned(z, block_of, target, low, high, fixed,
                                                          floor=floor, keep=shaped.forms)
        if floor is None:
            return conserve_within(z, target, factor, low, high, fixed=hold, loose=loose())
        if conserve is not None:
            return conserve_within(z, target, factor, low, high, fixed=hold, loose=loose(),
                                   floor=floor)
        # Clipped, the sea stops at its floor; a parent cell whose mean the
        # floor cannot hold is kept within the bounds without it.
        floored = np.where(np.isfinite(low), low, np.minimum(floor, high))
        return conserve_within(z, target, factor, floored, high, fixed=hold,
                               loose=loose() or (low, high))

    z = keep_means(z, low, high)
    for _ in range(SETTLE_ROUNDS):
        land = (z > sea_level) | held
        wet = ~land
        # Water joined side to side to the open sea or the map's edge.
        count, labels = cv2.connectedComponents(wet.astype(np.uint8), connectivity=4)
        open_labels = np.unique(labels[wet & (keep_sea | edge | kept)])
        closed = wet & ~np.isin(labels, open_labels)
        size = np.bincount(labels[closed], minlength=count)
        on_open = np.bincount(labels[closed & parent_open], minlength=count)
        on_sea = np.bincount(labels[closed & parent_sea], minlength=count)
        # Water the coast forms drew or hold was joined to the sea when it
        # was drawn, and is joined again where the means closed it; a fjord
        # or drowned valley joined at a corner is joined by its own rule.
        drawn = np.bincount(labels[closed & ~free], minlength=count) > 0
        if drawn.any():
            _count8, corners = cv2.connectedComponents(wet.astype(np.uint8), connectivity=8)
            touching = np.isin(corners, np.unique(corners[wet & (keep_sea | edge | kept)]))
            kept |= closed & drawn[labels] & touching
            closed &= ~kept
        theirs = closed & ((2 * on_sea[labels] >= size[labels]) | drawn[labels])
        kept |= theirs & (on_open[labels] == 0) & ~drawn[labels]
        theirs &= ~kept
        pools = closed & ~theirs & ~kept & free & ~np.isfinite(high) & ~parent_sea
        cut = np.zeros(z.shape, dtype=bool)
        if theirs.any():
            # Through what the sea raised (a new inlet) before the coast's
            # own ground; never through the parent's interior or what the
            # coast forms otherwise hold.
            opened, channel, stranded = _open_lagoons(
                raised, land, theirs, keep_sea, keep_land | (land & ~free & ~raised) | bridge,
                parent_sea, near_held, theirs)
            kept |= stranded
            cut = opened | channel
            if (opened & raised).any():
                shaped.kind[opened & raised] = KINDS["inlet"]
            report["sea_cells_joined"] += int((theirs & ~stranded).sum())
            report["channel_cells_opened"] += int(opened.sum())
        # Land over a parent sea cell's ceiling, nearest the open sea first.
        sink = np.zeros(z.shape, dtype=bool)
        over = sink
        if not own_coast:
            counts = np.bincount(block_of[land], minlength=rows * cols)
            over = (parent_sea & (counts[block_of] > ceiling) & land & free & ~held
                    & ~np.isfinite(low) & ~cut)
        if over.any():
            reach = cv2.distanceTransform((closed | land).astype(np.uint8), cv2.DIST_L1, 3)
            cells = np.flatnonzero(over)
            owner = block_of.ravel()[cells]
            cells = cells[np.lexsort((z.ravel()[cells], reach.ravel()[cells], owner))]
            owner = block_of.ravel()[cells]
            rank = np.arange(cells.size) - np.searchsorted(owner, owner, side="left")
            sink.flat[cells[rank < (counts - ceiling)[owner]]] = True
        if not pools.any() and not cut.any() and not sink.any():
            break
        report["rounds"] += 1
        report["pool_cells_lifted"] += int(pools.sum())
        report["sea_cells_sunk"] += int(sink.sum())
        low = np.where(pools, sea_level + margin, np.where(cut, -np.inf, low))
        high = np.where(cut | sink, np.minimum(high, sea_level - margin), high)
        z = keep_means(z, low, high)
    report["closed_sea_left"] = int((kept & (z <= sea_level) & ~held).sum())
    return z, report


def coarse_fields(fields, window) -> Optional[Dict[str, np.ndarray]]:
    """The window's saved coast fields that say anything, or None."""
    out = {}
    for name in COAST_FIELDS:
        value = _take(fields, name, window)
        if value is not None and np.any(np.abs(value) > 0.0):
            out[name] = value
    if "coastal_tidal_range_m" in out and "coastal_form_m" not in out:
        del out["coastal_tidal_range_m"]
    density = out.get("fjord_density")
    if density is not None and not np.any(density >= FJORD_MIN_DENSITY):
        del out["fjord_density"]
    return out or None


def without_wall(coast, zone) -> Optional[Dict[str, np.ndarray]]:
    """The window's coast fields with nothing on a built island's wall
    (``zone``: its cells and the cells touching them, world/built_islands.py
    wall_zone), or None when nothing is left: a sea wall wears no headlands
    and grows no spit, barrier or reef."""
    out = {name: np.where(zone, 0.0, value) for name, value in coast.items()}
    return {name: value for name, value in out.items() if np.any(np.abs(value) > 0.0)} or None


def clear_wall(shaped, built, zone) -> None:
    """A built island's fine cells (``built``) carry no coast class once it
    stands on them, and the sea a parent cell round it (``zone``) no reef or
    reef lagoon: one spread there from a reef further out would be drawn on
    the wall."""
    if shaped is None:
        return
    seabed = np.isin(shaped.kind, (*REEF_KINDS, KINDS["reef_lagoon"]))
    shaped.kind = np.where(built | (zone & seabed), 0, shaped.kind).astype(np.int8)


def worn_detail(coast, coarse_land, keep_land, keep_sea, detail, relief, rng, factor, spread,
                pattern=None):
    """The coast band's generated detail as headlands and bays where the
    waves wore the parent's coast, or None where they did not.

    ``pattern`` is the two-octave noise the headlands are drawn from, when
    the caller draws it (a continent tile draws it from continent-wide
    coordinates, world/continent_tiles.py); otherwise it is drawn from ``rng``.
    """
    wear = None if coast is None else coast.get("coastal_wear_m")
    if wear is None:
        return None
    from .regional_refinement_geometry import on_ground
    share = ds._bilinear(_neighbourhood(np.clip(np.abs(wear) / WEAR_FULL_M, 0.0, 1.0), np.max),
                         factor)
    # Over the coast band, fading out across its edge rather than stopping
    # at the guard's blocks, where it would draw their outline in the sea.
    band = _neighbourhood(coarse_land, np.max) & ~_neighbourhood(coarse_land, np.min)
    share = np.clip(share, 0.0, 1.0) * np.clip(ds._bilinear(band.astype(float), factor), 0.0, 1.0)
    if not share[~keep_land & ~keep_sea].any():
        return None
    # Two octaves from the parent cell's size down: stretches of hard and
    # soft coast half a cell to a cell long, sharpened so a headland stands
    # out and a bay between two is one smooth arc.
    if pattern is None:
        pattern = on_ground(ds._fbm(rng, detail.shape, octaves=2, start=max(coarse_land.shape)),
                            spread)
    pattern = np.tanh(WEAR_SHARPNESS * pattern / max(float(pattern.std()), 1e-9))
    shaped = pattern * relief * ds.DETAIL_FRACTION / ds._FBM_RANGE
    return detail * (1.0 - share) + shaped * share


def carve(z, land, coarse, coarse_z, coarse_land, window, cfg, *, sea_level, receiver,
          drainage, dy_km, dx_km, keep_sea, protected, rng=None,
          fjord_reach=None) -> Optional[CoastShape]:
    """Drown the child's fjords and valleys and steepen its worn shores.

    ``z`` and ``land`` are the eroded fine ground, ``receiver`` and
    ``drainage`` its routing; ``protected`` is ground no water may reach
    (dry hollows, lakes, salt pans). ``fjord_reach``, when given, is the
    fine ground a fjord may be cut into; a fjord stops where it ends.
    Returns None when nothing changes.
    """
    factor = window["factor"]
    shape = z.shape
    painter = _Painter(z, dy_km, dx_km, sea_level)
    walk = _Valleys(land, receiver, drainage, dy_km, dx_km)
    report: Dict[str, Any] = {}

    density = coarse.get("fjord_density")
    fjord_zone = np.zeros(shape, dtype=bool)
    if density is not None:
        coarse_d = np.where(coarse_land, np.clip(density, 0.0, 1.0), 0.0)
        # The world cut its deepest troughs into the grid as sea: their own
        # depth, and the density of the land beside them, reach the sea cells.
        carved_sea = ~coarse_land & (density >= 1.0)
        trough = np.where(carved_sea, np.maximum(sea_level - coarse_z, FJORD_NOTCH_M),
                          coarse_d * FJORD_NOTCH_M)
        coarse_d = np.where(coarse_land, coarse_d, _neighbourhood(coarse_d, np.max))
        trough = np.where(coarse_land | carved_sea, trough, _neighbourhood(trough, np.max))
        fine_d = np.clip(ds._bilinear(coarse_d, factor), 0.0, 1.0)
        fine_trough = np.maximum(ds._bilinear(trough, factor), 0.0)
        fjord_zone = fine_d >= FJORD_MIN_DENSITY
        need = FJORD_CATCHMENT_KM2 / np.maximum(fine_d, FJORD_MIN_DENSITY)
        candidate = fjord_zone & land & ~protected & (drainage >= need)
        if fjord_reach is not None:
            candidate &= fjord_reach
        for mouth in walk.mouths(candidate):
            for cell, along in walk.upstream(mouth, candidate, FJORD_REACH_KM):
                size = float(np.clip(math.sqrt(drainage.flat[cell] / FJORD_FULL_KM2),
                                     FJORD_SMALLEST, 1.0))
                depth = float(fine_trough.flat[cell]) * size
                sill = cell == mouth or along < FJORD_SILL_KM
                if sill:
                    depth = min(depth, max(FJORD_SILL_SHARE * depth, FJORD_SILL_MIN_M))
                breadth = FJORD_WIDTH_KM[0] + (FJORD_WIDTH_KM[1] - FJORD_WIDTH_KM[0]) * \
                    float(fine_d.flat[cell]) * size
                if depth < MIN_DEPTH_M or not painter.wide_enough(cell, breadth):
                    walk.stop()
                    continue
                for spot in painter.with_bridge(cell, walk.down(cell)):
                    painter.trough(spot, breadth, depth, KINDS["fjord"], power=4, sill=sill)
                painter.line(KINDS["fjord"], mouth, cell, breadth, walk.step_km(cell))
        if fjord_reach is not None:
            # Nor does a trough's breadth spill past it at the fjord's head.
            beyond = ~fjord_reach & (painter.kind == KINDS["fjord"])
            painter.floor[beyond] = np.inf
            painter.kind[beyond] = 0

    form = coarse.get("coastal_form_m")
    lowstand = lowstand_m(cfg)
    if form is not None and lowstand > 0.0:
        formed = ds._expand(_neighbourhood(form < -0.5, np.max), factor).astype(bool) & ~fjord_zone
        candidate = formed & land & ~protected
        tide = coarse.get("coastal_tidal_range_m")
        tide_near = None if tide is None else ds._expand(_neighbourhood(np.abs(tide), np.max), factor)
        for mouth in walk.mouths(candidate):
            area = float(drainage.flat[mouth])
            cut0 = max(float(z.flat[mouth]) - sea_level, 0.0) + incision_m(area, lowstand)
            # The cut fades inland as the world's does, cell by cell up the
            # tree (a cell is reached after the one below it).
            cuts = {}
            for cell, along in walk.upstream(mouth, candidate, MAX_REACH_KM):
                cut = cut0 if cell == mouth else cuts[walk.down(cell)] * math.exp(
                    -walk.step_km(cell) / float(reach_km(drainage.flat[cell])))
                cuts[cell] = cut
                breadth = float(valley_width_km(drainage.flat[cell]))
                if (cut <= MIN_DEPTH_M or float(z.flat[cell]) - cut >= sea_level - MIN_DEPTH_M
                        or not painter.wide_enough(cell, breadth)):
                    walk.stop()
                    continue
                for spot in painter.with_bridge(cell, walk.down(cell)):
                    painter.valley(spot, breadth, cut, KINDS["drowned_valley"])
                painter.line(KINDS["drowned_valley"], mouth, cell, breadth, walk.step_km(cell))
            if (tide_near is None or area < ESTUARY_MIN_KM2
                    or float(tide_near.flat[mouth]) < ESTUARY_MIN_TIDE_M):
                continue
            shape_m = funnel(float(tide_near.flat[mouth]), area)
            mouth_width, length = shape_m["width_km"], shape_m["convergence_km"]
            depth0 = min(shape_m["depth_m"], lowstand)
            for cell, along in walk.main_stem(mouth, candidate):
                breadth = mouth_width * math.exp(-along / length)
                if along > ESTUARY_LENGTHS * length or not painter.wide_enough(cell, breadth):
                    break
                depth = max(depth0 * math.exp(-along / (2.0 * length)), MIN_DEPTH_M + 0.5)
                for spot in painter.with_bridge(cell, walk.down(cell)):
                    painter.trough(spot, breadth, depth, KINDS["estuary"], power=2)
                painter.line(KINDS["estuary"], mouth, cell, breadth, walk.step_km(cell))

    # Barrier islands, spits, lagoons and cays, once the world saves them,
    # come in here: a lagoon's floor is painted like a trough's, and the
    # barrier or cay goes in ``raised`` at its ``top``.
    water = painter.drowned(land, protected)
    water = _join_the_sea(water, land, coarse_land, factor)
    water = _keep_parent_land(water, land, coarse_land, factor, drainage)
    water = _join_the_sea(water, land, coarse_land, factor)
    out = z.copy()
    floor = np.where(water, np.minimum(painter.floor, z), np.inf)
    out = np.where(water, floor, out)

    wear = coarse.get("coastal_wear_m")
    if wear is not None:
        out = _worn_shore(out, land & ~water, wear, coarse_z, coarse_land, factor, sea_level,
                          keep_sea, protected)

    kind = np.where(water, painter.kind, 0).astype(np.int8)
    report.update(painter.summary(water, kind, out))
    # The sea within a parent cell of the drowned cells is held too, so the
    # walls rising to keep each cell's mean cannot close a fjord's mouth.
    near = _neighbourhood(water.reshape(coarse_land.shape[0], factor, coarse_land.shape[1],
                                        factor).any(axis=(1, 3)), np.max)
    hold = water | (~land & ds._expand(near, factor).astype(bool))

    # What the sea built, on the coast as it now stands.
    raised = top = forms = None
    built = None
    if rng is not None:
        from .regional_deposits import build
        built = build(out, land & ~water, coarse, coarse_z, coarse_land, factor,
                      sea_level=sea_level, dy_km=dy_km, dx_km=dx_km, keep_sea=keep_sea,
                      protected=protected, avoid=water, rng=rng)
    if built is not None:
        raised, top = built.raised, built.top
        out = np.where(raised, top, np.where(built.water, built.floor, out))
        floor = np.where(built.water, built.floor, floor)
        water = water | built.water
        kind = np.where(built.kind > 0, built.kind, kind).astype(np.int8)
        hold = hold | raised | built.water
        forms = raised | (built.water & np.isin(built.kind, SUNK_FORM_KINDS))
        report["deposits"] = built.report
    if not water.any() and raised is None and np.array_equal(out, z):
        return None
    return CoastShape(elevation=out, water=water, floor=floor, kind=kind, hold=hold,
                      raised=raised, top=top, forms=forms, report=report)


# ---------------------------------------------------------------------------
# Valleys to the sea
# ---------------------------------------------------------------------------

class _Valleys:
    """The child's drainage tree, walked up from the sea."""

    def __init__(self, land, receiver, drainage, dy_km, dx_km):
        self.land = land.ravel()
        self.receiver = receiver.ravel()
        self.drainage = drainage.ravel()
        self.width = land.shape[1]
        self.dy_km = dy_km
        self.dx_km = np.asarray(dx_km, dtype=float)
        order = np.argsort(self.receiver, kind="stable")
        counts = np.bincount(np.maximum(self.receiver, 0), minlength=self.receiver.size)
        counts[0] -= int((self.receiver < 0).sum())
        self.starts = np.concatenate(([0], np.cumsum(counts)))
        self.children = order[int((self.receiver < 0).sum()):]
        self._stopped = False

    def mouths(self, candidate):
        """Candidate cells that pour into the sea, largest catchment first."""
        flat = candidate.ravel()
        cells = np.flatnonzero(flat & (self.receiver >= 0))
        cells = cells[~self.land[self.receiver[cells]]]
        return cells[np.argsort(-self.drainage[cells], kind="stable")].tolist()

    def down(self, cell):
        return int(self.receiver[cell])

    def step_km(self, cell):
        below = int(self.receiver[cell])
        if below < 0:
            return 0.5 * self.dy_km
        row, col = divmod(cell, self.width)
        row_b, col_b = divmod(below, self.width)
        return math.hypot((row_b - row) * self.dy_km, (col_b - col) * float(self.dx_km[row]))

    def _up(self, cell):
        return self.children[self.starts[cell]:self.starts[cell + 1]]

    def stop(self):
        """Walk no further up from the cell just yielded."""
        self._stopped = True

    def upstream(self, mouth, candidate, reach):
        """Each candidate cell up the tree from ``mouth`` with its distance
        from the sea, downstream before upstream, within ``reach`` km."""
        flat = candidate.ravel()
        stack = [(int(mouth), self.step_km(int(mouth)))]
        while stack:
            cell, along = stack.pop()
            self._stopped = False
            yield cell, along
            if self._stopped or along > reach:
                continue
            for child in self._up(cell).tolist():
                if flat[child]:
                    stack.append((child, along + self.step_km(child)))

    def main_stem(self, mouth, candidate):
        """Up the largest tributary at every junction."""
        flat = candidate.ravel()
        cell, along = int(mouth), self.step_km(int(mouth))
        while True:
            yield cell, along
            up = [child for child in self._up(cell).tolist() if flat[child]]
            if not up:
                return
            cell = max(up, key=lambda child: self.drainage[child])
            along += self.step_km(cell)


class _Painter:
    """Floors laid along valleys, a disc of the valley's width at a time."""

    def __init__(self, z, dy_km, dx_km, sea_level):
        self.z = z
        self.shape = z.shape
        self.dy_km = float(dy_km)
        self.dx_km = np.asarray(dx_km, dtype=float)
        self.sea = float(sea_level)
        self.floor = np.full(z.shape, np.inf)
        self.kind = np.zeros(z.shape, dtype=np.int8)
        self.sill = np.full(z.shape, -np.inf)
        self.lines = []

    def line(self, kind, mouth, cell, breadth_km, step_km):
        """Note a centre-line cell, for the report."""
        self.lines.append((kind, int(mouth), int(cell), float(breadth_km), float(step_km)))

    def summary(self, water, kind, ground):
        """Per kind: how many reached the sea, their centre-line length and
        the longest system's (a mouth and its branches), their widths, their cells and the deepest floor."""
        out = {}
        flat = water.ravel()
        for name, code in KINDS.items():
            rows = [row for row in self.lines if row[0] == code and flat[row[2]]]
            cells = kind == code
            if not rows and not cells.any():
                continue
            length = {}
            for _kind, mouth, _cell, _breadth, step in rows:
                length[mouth] = length.get(mouth, 0.0) + step
            widths = np.array([row[3] for row in rows]) if rows else np.zeros(1)
            out[name] = {"count": len(length), "cells": int(cells.sum()),
                         "centre_line_km": round(sum(length.values()), 1),
                         "longest_system_km": round(max(length.values(), default=0.0), 1),
                         "width_km_p10_p50_p90": [round(float(v), 2) for v in
                                                  np.percentile(widths, [10, 50, 90])],
                         "deepest_m": round(float(self.sea - ground[cells].min()), 1)
                         if cells.any() else 0.0}
        return out

    def cell_km(self, cell):
        row = cell // self.shape[1]
        return math.sqrt(self.dy_km * float(self.dx_km[row]))

    def with_bridge(self, cell, below):
        """The cell, and where its water steps diagonally to the next, the
        lower of the two cells between, so a channel a cell wide is joined
        edge to edge and not only at its corners."""
        if below < 0:
            return (cell,)
        row, col = divmod(int(cell), self.shape[1])
        row_b, col_b = divmod(int(below), self.shape[1])
        if row == row_b or col == col_b:
            return (cell,)
        one, two = row * self.shape[1] + col_b, row_b * self.shape[1] + col
        return (cell, one if self.z.flat[one] <= self.z.flat[two] else two)

    def wide_enough(self, cell, breadth_km):
        return breadth_km >= COVER_SHARE * self.cell_km(cell)

    def _disc(self, cell, breadth_km):
        row, col = divmod(int(cell), self.shape[1])
        half = 0.5 * breadth_km
        dx = float(self.dx_km[row])
        reach_r, reach_c = int(half / self.dy_km), int(half / dx)
        r0, r1 = max(row - reach_r, 0), min(row + reach_r + 1, self.shape[0])
        c0, c1 = max(col - reach_c, 0), min(col + reach_c + 1, self.shape[1])
        rows, cols = np.mgrid[r0:r1, c0:c1]
        rho = np.hypot((rows - row) * self.dy_km, (cols - col) * dx) / max(half, 1e-9)
        inside = rho <= 1.0
        inside[row - r0, col - c0] = True
        return (slice(r0, r1), slice(c0, c1)), np.minimum(rho, 1.0), inside

    def _lay(self, window, floors, inside, kind):
        current = self.floor[window]
        lower = inside & (floors < current)
        current[lower] = floors[lower]
        self.kind[window][lower] = kind

    def trough(self, cell, breadth_km, depth_m, kind, power, sill=False):
        """A trough ``depth_m`` below the sea at its middle, ``power`` its
        cross-section (4 a glacier's U, 2 a tidal channel's). A sill's floor
        stands where the trough behind it would cut deeper."""
        window, rho, inside = self._disc(cell, breadth_km)
        floors = self.sea - depth_m * (1.0 - rho ** power)
        self._lay(window, floors, inside, kind)
        if sill:
            current = self.sill[window]
            np.copyto(current, np.maximum(current, floors), where=inside)

    def valley(self, cell, breadth_km, cut_m, kind):
        """A valley cut ``cut_m`` into its own ground at its middle."""
        window, rho, inside = self._disc(cell, breadth_km)
        self._lay(window, self.z[window] - cut_m * (1.0 - rho ** 2), inside, kind)

    def drowned(self, land, protected):
        """Land cells whose floor stands under the sea."""
        self.floor = np.maximum(self.floor, self.sill)
        near = _neighbourhood(protected, np.max)
        return land & ~near & np.isfinite(self.floor) & (self.floor < self.sea - MIN_DEPTH_M)


def _join_the_sea(water, land, coarse_land, factor):
    """``water`` without the cells that do not reach the open sea through it:
    those would be lakes. The open sea is the fine sea under the parent's."""
    if not water.any():
        return water
    import cv2
    wet = ~land | water
    count, labels = cv2.connectedComponents(wet.astype(np.uint8), connectivity=8)
    parent_sea = ds._expand(~coarse_land, factor).astype(bool) & ~land
    open_labels = np.unique(labels[parent_sea])
    return water & np.isin(labels, open_labels[open_labels > 0])


def _keep_parent_land(water, land, coarse_land, factor, drainage):
    """At most what leaves a parent land cell :data:`MIN_BLOCK_LAND` land:
    the cells of the largest valleys stay drowned, the smallest go back."""
    if not water.any():
        return water
    rows, cols = coarse_land.shape
    blocks = lambda values: values.reshape(rows, factor, cols, factor).sum(axis=(1, 3))
    after = blocks((land & ~water).astype(np.int64))
    floor_count = math.ceil(MIN_BLOCK_LAND * factor * factor)
    over = coarse_land & (after < floor_count)
    if not over.any():
        return water
    budget = np.maximum(blocks(land.astype(np.int64)) - floor_count, 0).ravel()
    block_of = ((np.arange(water.shape[0])[:, None] // factor) * cols
                + (np.arange(water.shape[1])[None, :] // factor)).ravel()
    cells = np.flatnonzero(water.ravel() & over.ravel()[block_of])
    # Within each over-full block, largest catchment first.
    cells = cells[np.lexsort((-drainage.ravel()[cells], block_of[cells]))]
    blocks_of_cells = block_of[cells]
    first = np.searchsorted(blocks_of_cells, blocks_of_cells, side="left")
    rank = np.arange(cells.size) - first
    out = water.copy().ravel()
    out[cells[rank >= budget[blocks_of_cells]]] = False
    return out.reshape(water.shape)


def _worn_shore(z, land, wear, coarse_z, coarse_land, factor, sea_level, keep_sea, protected):
    """A cliffed shore stands at its cell's land height at the edge; a cut
    one keeps its wave-cut platform offshore."""
    out = z.copy()
    shore = land & ~_neighbourhood(land, np.min) & ~protected
    cliffed = ds._expand(_neighbourhood(wear > 0.5, np.max), factor).astype(bool)
    if (shore & cliffed).any():
        height = ds._bilinear(np.where(coarse_land, np.maximum(coarse_z - sea_level, 0.0),
                                       _neighbourhood(np.where(coarse_land, coarse_z - sea_level,
                                                               0.0), np.max)), factor)
        # Never above the ground behind it, so the cliff dams no water.
        behind = _neighbourhood(np.where(land, z, -np.inf), np.max)
        top = np.minimum(sea_level + height, behind)
        out = np.where(shore & cliffed, np.maximum(out, top), out)
    # The platform: deeper sea next to a cut shore is lifted toward the
    # platform's floor, fully at the shore and less with each cell out,
    # blended in over the cut stretch so it has no edge of its own.
    cut = np.clip(ds._bilinear(_neighbourhood(wear < -0.5, np.max).astype(float), factor), 0.0, 1.0)
    reach = np.zeros(z.shape)
    near = land.copy()
    for step in range(PLATFORM_CELLS):
        grown = _neighbourhood(near, np.max)
        reach = np.where(grown & ~near, 1.0 - step / PLATFORM_CELLS, reach)
        near = grown
    weight = np.where(~land & ~keep_sea & ~protected, cut * reach, 0.0)
    if weight.any():
        lifted = np.maximum(out, sea_level - PLATFORM_M[1])
        out = out + weight * (lifted - out)
    return out
