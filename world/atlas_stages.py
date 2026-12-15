"""Illustrated-atlas render stages with explicit inputs and diagnostics.

``world.atlas.render_atlas`` used to be one 900-line function whose stages
shared a dozen closures.  The stages now live here with immutable inputs
(:class:`PlateWindow`, :class:`PlateGeometry`, :class:`PlateFields`) and one
mutable :class:`Canvas` that the raster stages paint into.  Every stage is a
verbatim move of the previous drawing code: ``tests/test_atlas_stage_parity``
hashes rendered plates against a fixture recorded before the split, so the
decomposition cannot change a pixel. Per-pixel arithmetic has since been
moved onto bands of rows (:func:`row_bands`) to bound its memory; the same
fixture holds it to the same pixels.

:class:`StageTimer` records wall time and peak resident memory per stage;
``render_atlas`` stores the rows beside the label audit for local diagnostics.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import time
from typing import Any, Dict, Iterator, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

from . import plate_kernel
from .allocator import release_freed_blocks
from .process_memory import peak_rss_mb as _peak_rss_mb
from .ui_text import Text


# ---------------------------------------------------------------------------
# Immutable stage inputs
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PlateWindow:
    """The cell window one plate crops to.

    Columns run ``c0 <= c < c1``. A window across the date line keeps going
    past the grid's last column: ``c1`` is then greater than ``grid_w`` and
    the columns from ``grid_w`` on are the grid's first ``c1 - grid_w``
    columns again. Everything a stage draws is placed by its *unwrapped*
    column (:meth:`col`), which is the column itself on every window that
    does not cross the line -- so those plates are drawn exactly as before.
    """

    r0: int
    r1: int
    c0: int
    c1: int
    grid_w: int = 0

    def __iter__(self) -> Iterator[int]:
        return iter((self.r0, self.r1, self.c0, self.c1))

    @property
    def nrow(self) -> int:
        return self.r1 - self.r0

    @property
    def ncol(self) -> int:
        return self.c1 - self.c0

    @property
    def wraps(self) -> bool:
        """Whether the window runs over the date line."""
        return 0 < self.grid_w < self.c1

    def col(self, c: Any) -> Any:
        """A grid column (int, float or array) as this window counts it."""
        if not self.wraps:
            return c
        if isinstance(c, np.ndarray):
            return np.where(c < self.c0, c + self.grid_w, c)
        return c + self.grid_w if c < self.c0 else c

    def contains(self, row: Any, col: Any) -> bool:
        return self.r0 <= row < self.r1 and self.c0 <= self.col(col) < self.c1

    def crop(self, a: np.ndarray) -> np.ndarray:
        """``a[r0:r1, c0:c1]``, continued from column 0 past the date line."""
        if not self.wraps:
            return a[self.r0:self.r1, self.c0:self.c1]
        rows = a[self.r0:self.r1]
        return np.concatenate(
            (rows[:, self.c0:], rows[:, :self.c1 - self.grid_w]), axis=1)


def window_of(grid: Any, window: Any) -> PlateWindow:
    """``(r0, r1, c0, c1)`` from :func:`world.atlas.plate_window` on ``grid``."""
    r0, r1, c0, c1 = window
    return PlateWindow(int(r0), int(r1), int(c0), int(c1), int(grid.w))


@dataclass(frozen=True)
class PlateGeometry:
    """Delivered and working pixel geometry plus the drawing language."""

    W: int
    H: int
    SS: int
    Wp: int
    Hp: int
    px_per_cell: float
    sym: float
    km_per_px: float
    mode: str

    @property
    def unit_px(self) -> int:
        return self.SS

    @property
    def unit(self) -> float:
        return self.sym * self.SS

    @property
    def stamped(self) -> bool:
        return self.mode in ("continent", "region")


class Resampler:
    """Crop grid fields to the window and lift them to working pixels."""

    def __init__(self, window: PlateWindow, Wp: int, Hp: int) -> None:
        self.window = window
        self.Wp = int(Wp)
        self.Hp = int(Hp)

    def crop(self, a: np.ndarray) -> np.ndarray:
        return self.window.crop(a)

    def up(self, a: np.ndarray, mode: int = Image.BICUBIC) -> np.ndarray:
        arr = np.asarray(a, dtype=np.float32)
        return np.asarray(
            Image.fromarray(arr, mode="F").resize((self.Wp, self.Hp), mode),
            dtype=np.float32)

    def nearest_int(self, a: np.ndarray) -> np.ndarray:
        return np.asarray(Image.fromarray(a.astype(np.int32), mode="I")
                          .resize((self.Wp, self.Hp), Image.NEAREST),
                          dtype=np.int32)

    def nearest_mask(self, m: np.ndarray) -> np.ndarray:
        return np.asarray(Image.fromarray(m.astype(np.uint8) * 255)
                          .resize((self.Wp, self.Hp), Image.NEAREST)) > 127


@dataclass(frozen=True)
class PlateFields:
    """Cropped simulation fields and their working-pixel counterparts."""

    E: np.ndarray
    L: np.ndarray
    B: np.ndarray
    C: np.ndarray
    RIV: np.ndarray
    DRAIN: np.ndarray
    LAKE: np.ndarray
    PAN: np.ndarray
    LAKE_DRAW: np.ndarray
    PAN_DRAW: np.ndarray
    FID: np.ndarray
    FIN: np.ndarray
    REALM: np.ndarray
    Ep: np.ndarray
    # The shore ramp the coast is drawn from; ``render_atlas`` lets it go once
    # the coast is drawn.
    Lf: np.ndarray | None
    Lp: np.ndarray
    # Working pixels a cell of the ground's own lattice spans: 0 for the
    # plate's cells; a closer look on finer ground (world/plate_zoom_finer.py)
    # has its fields on a lattice several cells to each saved one.
    lattice_px: float = 0.0


def ground_px(fields: PlateFields, geometry: PlateGeometry) -> float:
    """Working pixels a cell of the ground the fields hold spans: what the
    shapes drawn from that ground (the coast, lakes, the forest masses, the
    biome washes) are smoothed by. Realm frontiers, roads and settlements
    keep to the plate's own cells."""
    return fields.lattice_px or geometry.px_per_cell


#: Rows per band for per-pixel arithmetic. Every expression evaluated a band
#: at a time is evaluated element by element exactly as over the whole plate,
#: so the result is the same to the bit; only its temporaries shrink, from a
#: full supersampled plane (or three, for colour) to a strip of one.
BAND_ROWS = 256


def row_bands(height: int) -> Iterator[slice]:
    """Consecutive row slices covering ``height`` rows, ``BAND_ROWS`` at a time."""
    for y0 in range(0, int(height), BAND_ROWS):
        yield slice(y0, min(int(height), y0 + BAND_ROWS))


def with_halo(rows: slice, height: int) -> tuple[slice, slice]:
    """``rows`` widened by one row each side, and where ``rows`` sit inside it.

    ``np.gradient`` of the widened strip, cut back to ``rows``, is the
    gradient of the whole plane on those rows: an interior row's central
    difference sees both neighbours, and a plate edge stays an edge.
    """
    lo, hi = max(rows.start - 1, 0), min(rows.stop + 1, int(height))
    return slice(lo, hi), slice(rows.start - lo, rows.stop - lo)


def banded(height: int, part: Any) -> np.ndarray:
    """A full plane assembled from ``part(rows)``, one band at a time."""
    out = None
    for rows in row_bands(height):
        piece = part(rows)
        if out is None:
            out = np.empty((int(height),) + piece.shape[1:], piece.dtype)
        out[rows] = piece
    return out


class Canvas:
    """The float32 plate the raster stages paint into, in place."""

    def __init__(self, rgb: np.ndarray) -> None:
        self.rgb = rgb
        self.sd: np.ndarray | None = None
        self.drift: np.ndarray | None = None

    def tint_rows(self, rows: slice, mask_a: np.ndarray, colour: tuple) -> None:
        """``tint`` on one band of rows; ``mask_a`` covers just those rows."""
        part = self.rgb[rows]
        # The compiled pass (world/plate_kernel.py) paints the same pixels
        # without the three colour planes of temporaries.
        if plate_kernel.tint_rows(part, mask_a, colour):
            return
        a = np.asarray(mask_a, np.float32) * (colour[3] / 255.0)
        np.clip(a, 0.0, 1.0, out=a)
        a = a[..., None]
        np.multiply(part, 1.0 - a, out=part)
        np.add(part, np.asarray(colour[:3], np.float32) * a, out=part)

    def tint(self, mask_a: np.ndarray, colour: tuple) -> None:
        """Alpha-blend a flat colour into the canvas, in place."""
        mask_a = np.broadcast_to(mask_a, self.rgb.shape[:2])
        for rows in row_bands(self.rgb.shape[0]):
            self.tint_rows(rows, mask_a[rows], colour)

    def over_rows(self, rows: slice, layer: np.ndarray) -> None:
        """``over`` on one band of rows; ``layer`` covers just those rows."""
        part = self.rgb[rows]
        if plate_kernel.over_rows(part, layer):
            return
        a = layer[..., 3:4].astype(np.float32) / 255.0
        np.multiply(part, 1.0 - a, out=part)
        np.add(part, layer[..., :3].astype(np.float32) * a, out=part)

    def over(self, layer: np.ndarray) -> None:
        """Composite a full-size RGBA layer onto the canvas, in place."""
        for rows in row_bands(self.rgb.shape[0]):
            self.over_rows(rows, layer[rows])

    def band_rows(self, rows: slice, centre: float, width: float,
                  feather: float = 0.9) -> np.ndarray:
        """``band`` on one band of rows."""
        t = np.abs(self.sd[rows] - centre)
        return np.clip((width * 0.5 + feather - t) / max(feather, 1e-3), 0, 1)

    def band(self, centre: float, width: float, feather: float = 0.9) -> np.ndarray:
        """Antialiased alpha for a stroke centred `centre` px from the shore."""
        return banded(self.sd.shape[0],
                      lambda rows: self.band_rows(rows, centre, width, feather))

    def to_image(self) -> Image.Image:
        """The finished raster as an RGBA image; the float canvas is let go.

        Converted directly into the target RGBA image a band of rows at a time
        so neither a full uint8 RGB array nor an intermediate RGB Pillow image
        coexists with the float32 canvas.
        """
        hp, wp = self.rgb.shape[:2]
        image = Image.new("RGBA", (wp, hp))
        for rows in row_bands(hp):
            band = np.empty((rows.stop - rows.start, wp, 4), np.uint8)
            band[..., :3] = np.clip(self.rgb[rows], 0, 255).astype(np.uint8)
            band[..., 3] = 255
            image.paste(Image.fromarray(band, "RGBA"), (0, rows.start))
        self.rgb = None
        return image


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

# (stage key, what the author is told, share of a plate's wall clock)
#
# The shares are measured from full 1440x720 publication runs. They only
# steer a bar, and a bar that moves eleven times inside a plate that takes a
# minute -- or an hour, on a machine that is struggling -- is the difference
# between a run that looks alive and one that looks stuck.
PLATE_STAGES: tuple[tuple[str, str, float], ...] = (
    ("preflight", "checking the plate fits in memory", 0.0),
    ("fields", "resampling the world onto the plate", 4.0),
    ("base_paint", "laying the base paint", 5.0),
    ("terrain_wash", "washing the terrain", 5.0),
    ("coast_and_sea", "drawing the coast and the sea", 12.0),
    ("realms", "tinting realms and breaking their frontiers", 14.0),
    ("hydrography", "drawing rivers, deltas and lakes", 12.0),
    ("roads", "drawing roads", 1.0),
    ("symbols", "stamping mountains, forests and towns", 28.0),
    ("leylines", "drawing leylines", 1.0),
    # Only a plate with a subject (a regional plate's realm) has this stage.
    ("subject", "outlining the plate's own region", 1.0),
    ("finalize", "lettering and finishing the sheet", 17.0),
)
STAGE_LABELS = {key: Text(label) for key, label, _w in PLATE_STAGES}
_STAGE_STARTS: dict[str, float] = {}
_acc = 0.0
for _key, _label, _weight in PLATE_STAGES:
    _STAGE_STARTS[_key] = _acc / 100.0
    _acc += _weight
del _acc, _key, _label, _weight

# The no-label companion is a second finalize from the same painted base; it
# is short, so it is reported as the last stretch of the plate.
COMPANION_FRACTION = 0.92
COMPANION_LABEL = Text("finishing the no-label companion sheet")


class StageTimer:
    """Per-stage wall time and peak-resident-memory estimate.

    ``progress(fraction, label)``, if given, is told when each stage begins,
    with ``fraction`` in ``0..1`` across the whole plate.
    """

    def __init__(self, progress: Any = None) -> None:
        self.rows: list[dict[str, Any]] = []
        self._progress = progress

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        self._announce(name)
        started = time.perf_counter()
        try:
            yield
        finally:
            # Each stage frees planes of its own sizes, which the next stage
            # can rarely reuse; on macOS they stay resident until released.
            release_freed_blocks()
            self.rows.append({
                "stage": name,
                "seconds": round(time.perf_counter() - started, 4),
                "peak_rss_mb": round(_peak_rss_mb(), 1),
            })

    def _announce(self, name: str) -> None:
        if self._progress is None:
            return
        seen_before = any(row["stage"] == name for row in self.rows)
        if seen_before:
            fraction, label = COMPANION_FRACTION, COMPANION_LABEL
        else:
            fraction = _STAGE_STARTS.get(name, 0.0)
            label = STAGE_LABELS.get(name, name.replace("_", " "))
        try:
            self._progress(float(fraction), label)
        except Exception as error:
            from .jobs import GenerationCancelled
            if isinstance(error, GenerationCancelled):
                raise
            # A broken display is optional; cooperative cancellation is not.
            pass

    def total_seconds(self) -> float:
        return float(sum(row["seconds"] for row in self.rows))

    def report(self) -> dict[str, Any]:
        return {"stages": [dict(row) for row in self.rows],
                "stage_total_seconds": round(self.total_seconds(), 4)}


def stage_summary(report: dict[str, Any] | None, top: int = 3) -> str:
    """One line for the generation log: how long a plate took, and where.

    ``"55s — realms 16s, symbols 11s, lettering 10s"``.  Written for the
    author who is wondering whether a plate is slow or stuck, and for the
    report they send when it is.
    """
    stages = list((report or {}).get("stages") or [])
    if not stages:
        return ""
    short = {"fields": "fields", "base_paint": "base paint",
             "terrain_wash": "terrain wash", "coast_and_sea": "coast",
             "realms": "realms", "hydrography": "rivers", "roads": "roads",
             "symbols": "symbols", "leylines": "leylines",
             "finalize": "lettering", "preflight": "preflight"}
    merged: dict[str, float] = {}
    for row in stages:
        merged[row["stage"]] = merged.get(row["stage"], 0.0) + float(row["seconds"])
    total = sum(merged.values())
    parts = sorted(merged.items(), key=lambda kv: kv[1], reverse=True)[:top]
    detail = ", ".join(f"{short.get(k, k)} {v:.0f}s" for k, v in parts if v >= 0.5)
    line = f"{total:.0f}s"
    if detail:
        line += f" — {detail}"
    peak = max((float(row.get("peak_rss_mb") or 0.0) for row in stages), default=0.0)
    if peak >= 1024:
        line += f" (peak {peak / 1024:.1f} GB)"
    return line


# ---------------------------------------------------------------------------
# Stage 1 — fields
# ---------------------------------------------------------------------------

def sea_floor(Ep: np.ndarray, Lp: np.ndarray, cell_px: float) -> np.ndarray:
    """The plate's heights with the sea floor smoothed below a cell.

    Depth is one value per cell, and it changes fast from cell to cell over a
    shelf or a bank. A bicubic lift is separable, so the depth colours and the
    shelf line and isobaths drawn from it showed the grid: banks as rounded
    squares and shelf edges as stairs. The sea is not drawn finer than the
    simulation knows it, but it should not draw the grid either, so a blur of
    about a cell rounds the floor before any of that is drawn from it. Land
    keeps the bicubic heights its relief is shaded from."""
    from .atlas import _soft
    if Lp.all():
        return Ep
    floor = _soft(Ep, max(1.0, cell_px * 0.75), exact=True)
    if not Ep.flags.writeable:
        Ep = Ep.copy()
    np.copyto(Ep, floor, where=~Lp)
    return Ep


def prepare_fields(resampler: Resampler, geometry: PlateGeometry, cfg: Any,
                   grid: Any, elev: np.ndarray, land: np.ndarray,
                   hydro: Any, biome_id: np.ndarray, canopy: np.ndarray,
                   fantasy: Any, settle: Any, names: Any,
                   rng: np.random.Generator, ground: Any = None) -> PlateFields:
    """The window's fields, cropped, and the planes lifted from them.

    ``ground`` (world/plate_zoom_finer.py ``FinerGround``) is finer ground
    over exactly the window's cells: its heights, land, biomes, canopy,
    lakes and river courses stand in for the saved cells', on its own
    lattice, and what it does not hold (realms, magic, salt pans) is the
    saved cells' carried onto that lattice. Omitted, the plate is drawn from
    the saved cells exactly as before."""
    from .atlas import _soft, _value_noise
    from .lake_display import select_lakes_for_display

    crop, up = resampler.crop, resampler.up
    Wp, Hp = geometry.Wp, geometry.Hp
    px_per_cell = geometry.px_per_cell

    E, L, B, C = crop(elev), crop(land), crop(biome_id), crop(canopy)
    RIV, DRAIN = crop(hydro.is_river), crop(hydro.drainage_km2)
    LAKE, PAN = crop(hydro.lake), crop(hydro.salt_pan)
    displayed_lakes = select_lakes_for_display(
        grid, hydro, names=names,
        profile=getattr(cfg, "lake_display_profile", "balanced"))
    LAKE_DRAW = crop(displayed_lakes.lake)
    PAN_DRAW = crop(displayed_lakes.salt_pan)
    FID = crop(fantasy.id_map) if fantasy is not None else np.zeros_like(B)
    FIN = crop(fantasy.intensity) if fantasy is not None else np.zeros(B.shape, np.float32)
    REALM = crop(settle.realm) if settle is not None else np.full(B.shape, -1, np.int16)
    lattice = 0.0
    if ground is not None:
        on = ground.expand
        E, L, B, C = ground.elevation, ground.land, ground.biome_id, ground.canopy
        RIV, LAKE = ground.rivers, ground.lake
        DRAIN = on(DRAIN)
        # A salt pan is the saved cells' and stays off the finer ground's lakes.
        PAN = on(PAN) & L & ~LAKE
        LAKE_DRAW, PAN_DRAW = LAKE, on(PAN_DRAW) & L & ~LAKE
        FID, FIN, REALM = on(FID), on(FIN), on(REALM)
        lattice = px_per_cell / ground.k
        px_per_cell = lattice

    Ep = up(E)

    # The land mask, resolved to something a pen could have drawn.
    #
    # A bilinear upsample of a square grid gives a coastline of 45-degree
    # chamfers -- the shape of the sampling, not the shape of a coast. Bicubic
    # plus a sub-cell blur rounds that off. The crinkle then puts the detail
    # back: the simulation knows where the shore is to about one cell and no
    # better, so within its own tolerance the line may as well behave the way a
    # coast does, which is fractal at every scale. The window keeps the noise on
    # the transition, where the mask is genuinely uncertain, and off the open
    # ocean and the deep interior, where it is not.
    Lf = up(L.astype(np.float32), Image.BICUBIC)
    Lf = _soft(Lf, max(1.0, px_per_cell * 0.28), exact=True)
    if cfg.atlas_coast_detail > 0:
        crink = _value_noise(rng, (Hp, Wp), max(3.0, px_per_cell * 0.85), 4)
        if not Lf.flags.writeable:
            Lf = Lf.copy()
        for rows in row_bands(Hp):
            part = Lf[rows]
            Lf[rows] = part + crink[rows] * cfg.atlas_coast_detail * np.clip(
                4.0 * part * (1 - part), 0, 1)
        del crink
    Lp = Lf > 0.5
    Ep = sea_floor(Ep, Lp, px_per_cell)
    # Canopy and magic intensity at working size are only read by the symbol
    # stage, which lifts them itself rather than carrying two full planes
    # through every raster stage before it.
    return PlateFields(E, L, B, C, RIV, DRAIN, LAKE, PAN, LAKE_DRAW, PAN_DRAW,
                       FID, FIN, REALM, Ep, Lf, Lp, lattice)


# ---------------------------------------------------------------------------
# Stage 2 — painted base
# ---------------------------------------------------------------------------

def stage_base_paint(fields: PlateFields, geometry: PlateGeometry,
                     resampler: Resampler, cfg: Any, magic: bool = True) -> Canvas:
    """The ground's colours; ``magic`` False leaves the magic areas' own
    colours off (a plate whose author turned that layer off)."""
    from .atlas import (BIOME_NAMES, PAPER, PLATE_STYLE, SEA_DEEP, SEA_MID, SEA_SHALLOW,
                        _FALLBACK_PAINT, _paint_for, _soft)
    from .biomes import BIOME_INDEX
    from .fantasy import FANTASY_COLOR

    up = resampler.up
    E, L, B, FID, FIN = fields.E, fields.L, fields.B, fields.FID, fields.FIN
    # The ground's own cells: the plate's, or a finer ground's lattice.
    nrow, ncol = B.shape
    Wp = geometry.Wp

    base = np.zeros((nrow, ncol, 3), np.float32)
    ground = PLATE_STYLE["ground"]
    if ground == "flat":
        # One tone of the look's land: the stamps, the hatching or the
        # hachures carry the terrain, as on a print or a chart.
        base[L] = _FALLBACK_PAINT
    else:
        for i, name in enumerate(BIOME_NAMES):
            m = (B == i) & L
            if m.any():
                colour = _paint_for(name)
                base[m] = colour
                if (i == BIOME_INDEX["ice_cap"] and geometry.mode == "continent"
                        and ground == "paint" and PLATE_STYLE["uphill"] > 0.0):
                    # White upland ice needs room for warm highland paint
                    # and the sun-facing slopes. Fade that headroom in with
                    # height so low ice keeps its own light pigment.
                    headroom = max(0.0, max(colour) - 225.0)
                    upland = np.clip((E[m] - 400.0) / 1200.0, 0.0, 1.0)
                    base[m] -= (headroom * upland)[:, None]

    sea = ~L
    dep = np.clip(-E / 4000.0, 0, 1)
    stops = np.array([0.0, 0.025, 0.13, 1.0])
    cols = np.array([SEA_SHALLOW, SEA_SHALLOW, SEA_MID, SEA_DEEP], dtype=np.float32)
    for k in range(3):
        base[..., k] = np.where(sea, np.interp(dep, stops, cols[:, k]), base[..., k])

    # Magical ground repaints whatever was under it.
    magical = np.zeros(L.shape, bool)
    for fid, col in (FANTASY_COLOR.items() if magic else ()):
        m = FID == fid
        if m.any():
            w = np.clip(FIN[m], 0, 1)[..., None] * 0.88
            base[m] = base[m] * (1 - w) + np.array(col, np.float32) * w
            magical |= m

    # Open sea is coloured per pixel from the plate's smoothed sea floor
    # (``stage_fields``), not per cell: a cell's colour changes a whole depth
    # band at a time over a shelf, and no blur of that hides the grid. The
    # cells hold no colour of their own; their share of each pixel is put back
    # below with the colour of that pixel's depth.
    open_sea = sea & ~magical
    base[open_sea] = 0.0

    # Broad sheets need a quieter ground under their names. Wash the land
    # pigment toward paper without changing any biome, shore or feature mask;
    # regional sheets retain more of the close-view colour separation.
    paper_wash = {"world": 0.14, "continent": 0.10, "region": 0.04}[geometry.mode]
    paper_wash += (1.0 - paper_wash) * float(PLATE_STYLE["paper_mix"])
    base[L] = base[L] * (1 - paper_wash) + np.array(PAPER, np.float32) * paper_wash

    # Filled a channel at a time: stacking three lifted planes held all three
    # beside the stacked copy.
    rgb = np.empty((geometry.Hp, Wp, 3), np.float32)
    for k in range(3):
        rgb[..., k] = up(base[..., k])
    # Soften the ground to sub-cell scale.
    #
    # Biomes are a categorical field at one value per grid cell, so however it
    # is interpolated the boundary between two of them is a step a whole cell
    # wide -- and once a plate is four thousand pixels across, the reader sees
    # the simulation's grid: axis-aligned staircases and isolated square
    # patches. A soft transition is not a fudge here, it is the more truthful
    # picture: the model does not know where the treeline is to better than one
    # cell, and a painted map does not have hard biome edges anyway. The
    # coastline is unaffected -- it is inked afterwards from its own distance
    # field, at its own weight.
    if cfg.atlas_ground_softness > 0:
        # A wash bleeds: its colours run into each other further than a
        # painted ground's.
        bleed = 2.4 if ground == "wash" else 1.0
        r = max(1.0, (Wp / max(ncol, 1)) * cfg.atlas_ground_softness * bleed)
        for k in range(3):
            rgb[..., k] = _soft(rgb[..., k], r, exact=True)
    if open_sea.any():
        share = up(open_sea.astype(np.float32))
        if cfg.atlas_ground_softness > 0:
            share = _soft(share, r, exact=True)
        np.clip(share, 0.0, 1.0, out=share)
        Ep = fields.Ep
        for rows in row_bands(geometry.Hp):
            d = np.clip(-Ep[rows] / 4000.0, 0, 1)
            s = share[rows]
            for k in range(3):
                rgb[rows, :, k] += s * np.interp(d, stops, cols[:, k]).astype(np.float32)
        del share
    if ground == "wash":
        _watercolour_wash(rgb, fields, geometry, resampler)
    return Canvas(rgb)


def _wash_unit(geometry: PlateGeometry) -> float:
    """A watercolour's unit on a plate, in working pixels: an output
    pixel, grown gently with the sheet as a Render Studio ink weight is."""
    return float(geometry.unit_px) * 1.2 * max(1.0, (geometry.Wp / max(geometry.SS, 1)) / 1600.0) ** 0.5


class _CoarseNoise:
    """Plate noise held at a quarter of the working size and read a band
    of rows at a time, bilinearly, so a watercolour's several fields cost
    a sixteenth of the planes they would."""

    K = 4

    def __init__(self, rng: np.random.Generator, Hp: int, Wp: int, scale: float,
                 octaves: int = 3) -> None:
        from .atlas import _value_noise
        k = self.K
        self.Wp = Wp
        plane = _value_noise(rng, (max(4, Hp // k + 2), max(4, Wp // k + 2)),
                             max(2.0, scale / k), octaves=octaves)
        # Roughly -1 to 1, as the sheet's noise is.
        self.plane = np.clip(plane / max(float(np.abs(plane).max()), 1e-6) * 1.6, -1.0, 1.0
                             ).astype(np.float32)

    def rows(self, rows: slice) -> np.ndarray:
        import cv2
        k = float(self.K)
        ys, xs = np.mgrid[rows.start:rows.stop, 0:self.Wp].astype(np.float32)
        return cv2.remap(self.plane, xs / k, ys / k, cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REPLICATE)


def _watercolour_wash(rgb: np.ndarray, fields: PlateFields, geometry: PlateGeometry,
                      resampler: Resampler) -> None:
    """Paint the ground as watercolour, in place (world/map_print_looks.py
    ``wash_land``): the colours read twice a little apart on a ragged field,
    so neighbouring washes overlap, multiply and pool at their edges; the
    dark washes granulate; blooms; bare paper on the sunlit slopes and in
    dry-brush flecks. The coast's paper margin and the sea are laid with the
    coast (``stage_coast_and_sea``), which knows where the shore is."""
    import cv2
    from .atlas import _value_noise
    from .map_print_looks import granules, wash_land

    Wp, Hp = geometry.Wp, geometry.Hp
    unit_px = geometry.unit_px
    unit = _wash_unit(geometry)
    rng = np.random.default_rng(int(Wp) * 7919 + int(Hp))
    L = np.asarray(resampler.up(fields.L.astype(np.float32)), np.float32) > 0.5
    tooth = _value_noise(rng, (Hp, Wp), max(1.5, unit_px * 0.9), octaves=2)
    tooth = np.clip(tooth / max(float(np.abs(tooth).max()), 1e-6) * 1.6, -1.0, 1.0)
    clump = _CoarseNoise(rng, Hp, Wp, unit * 9.0, 2)
    warp_x = _CoarseNoise(rng, Hp, Wp, unit * 30.0)
    warp_y = _CoarseNoise(rng, Hp, Wp, unit * 30.0)
    bloom = _CoarseNoise(rng, Hp, Wp, unit * 80.0, 4)
    fleck = _CoarseNoise(rng, Hp, Wp, unit * 20.0, 3)
    drift = _CoarseNoise(rng, Hp, Wp, unit * 60.0, 3)
    # How far the two readings wander: half a cell of the ground, but never
    # past the band a step behind this one, which is still unpainted.
    reach = min(max(unit * 5.0, ground_px(fields, geometry) * 0.55), BAND_ROWS * 0.45)
    held = None
    for rows in row_bands(Hp):
        ys, xs = np.mgrid[rows.start:rows.stop, 0:Wp].astype(np.float32)
        wx, wy = warp_x.rows(rows) * reach, warp_y.rows(rows) * reach
        first = cv2.remap(rgb, xs + wx, ys + wy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        second = cv2.remap(rgb, xs - wy * 0.9, ys + wx * 0.9, cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REFLECT)
        del xs, ys, wx, wy
        strip, inner = with_halo(rows, Hp)
        light = (relief_shade(fields.Ep[strip], geometry)[inner] - 1.0) / 0.1
        grain = granules(tooth[rows], clump.rows(rows))
        painted = wash_land(first.astype(np.float64), second.astype(np.float64), light,
                            np.zeros(light.shape), grain, bloom.rows(rows),
                            fleck.rows(rows) * 0.6 + tooth[rows] * 0.4, drift.rows(rows))
        painted = np.where(L[rows][..., None], painted, rgb[rows]).astype(np.float32)
        # Written a band late: the next band's readings reach back into this
        # one's rows and must find them as they were.
        if held is not None:
            rgb[held[0]] = held[1]
        held = (rows, painted)
    if held is not None:
        rgb[held[0]] = held[1]


def _wash_sea_rows(canvas: Canvas, geometry: PlateGeometry, Lp: np.ndarray) -> None:
    """A watercolour plate's sea (world/map_print_looks.py ``wash_sea``),
    laid by distance from the shore, and a ragged margin of bare paper just
    inside the coast where the land's wash stopped short of it."""
    from .atlas import PAPER
    from .map_print_looks import granules, wash_sea

    Wp, Hp = geometry.Wp, geometry.Hp
    unit = _wash_unit(geometry)
    sd = canvas.sd
    rng = np.random.default_rng(int(Wp) * 104729 + int(Hp))
    wobble = _CoarseNoise(rng, Hp, Wp, unit * 70.0, 4)
    clump = _CoarseNoise(rng, Hp, Wp, unit * 12.0, 2)
    fine = _CoarseNoise(rng, Hp, Wp, max(8.0, unit * 4.0), 1)
    bloom = _CoarseNoise(rng, Hp, Wp, unit * 90.0, 4)
    drift = _CoarseNoise(rng, Hp, Wp, unit * 110.0, 3)
    ragged = _CoarseNoise(rng, Hp, Wp, unit * 14.0, 3)
    tooth = np.random.default_rng(int(Wp) + 7 * int(Hp))
    for rows in row_bands(Hp):
        part = canvas.rgb[rows]
        sea = ~Lp[rows]
        if sea.any():
            out = np.maximum(-sd[rows], 0.0)
            speckle = tooth.uniform(-1.0, 1.0, out.shape) * 0.5 + fine.rows(rows) * 0.5
            wet = wash_sea(out, unit, wobble.rows(rows), granules(speckle, clump.rows(rows)),
                           bloom.rows(rows), drift.rows(rows))
            part[sea] = wet[sea].astype(np.float32)
        margin = np.clip(1.0 - (sd[rows] - unit * (1.2 + 1.4 * ragged.rows(rows))) / (unit * 0.8),
                         0.0, 1.0) * 0.9 * Lp[rows]
        canvas.tint_rows(rows, margin, (*PAPER, 255))


# ---------------------------------------------------------------------------
# Stage 3 — painterly terrain wash
# ---------------------------------------------------------------------------

def stage_terrain_wash(canvas: Canvas, fields: PlateFields,
                       geometry: PlateGeometry,
                       rng: np.random.Generator) -> None:
    from .atlas import INK, PLATE_STYLE, _brush, _expand_noise, _value_noise, _value_noise_compact

    rgb = canvas.rgb
    Ep, Lp = fields.Ep, fields.Lp
    Wp, Hp = geometry.Wp, geometry.Hp
    relief = PLATE_STYLE["relief"]
    uphill = float(PLATE_STYLE["uphill"])
    unit_px = geometry.unit_px
    if relief == "hatch":
        # Contours a typical slope spaces about five strokes apart: the
        # hatching follows the ground's form, and steeper ground gathers
        # its strokes closer.
        coarse = Ep[::8, ::8].astype(np.float32)
        gy_, gx_ = np.gradient(coarse)
        slope = np.hypot(gx_, gy_)[Lp[::8, ::8]] / 8.0
        typical = float(np.percentile(slope, 75)) if slope.size else 0.0
        interval = max(typical * unit_px * 5.0, 1.0)
        del coarse, gy_, gx_, slope

    # Three separate things, because one noise field does not read as paint:
    # broad tonal drift, directional brush drag, and fine paper tooth.
    # Keep drift compact across subsequent stages; hydrography expands the same
    # tiny plane on demand when lakes are painted.
    drift_compact = _value_noise_compact(rng, (Hp, Wp), max(8, Wp / 26), octaves=4)
    tooth = _value_noise(rng, (Hp, Wp), 3.0, octaves=2)
    strokes = _brush(rng, (Hp, Wp), max(3.0, Wp / 900.0))
    drift = _expand_noise(*drift_compact)

    contrast = {"world": 0.55, "continent": 0.72, "region": 0.90}[geometry.mode]
    # Kept deliberately faint. Brush texture is meant to be felt rather than
    # seen; at full strength the streaks read as weather over the whole sheet
    # and fight every symbol drawn on top of them.
    #
    # Applied a band of rows at a time: the factors below are per pixel, and
    # each was a full supersampled plane -- several hundred megabytes on a
    # large plate -- with two or three of them alive at once.
    for rows in row_bands(Hp):
        part = rgb[rows]
        land_f = Lp[rows].astype(np.float32)
        part *= (1.0 + contrast * (0.055 * drift[rows] + 0.016 * strokes[rows])
                 * land_f)[..., None]
        part *= (1.0 + contrast * 0.018 * tooth[rows])[..., None]
        part *= (1.0 + contrast * 0.035 * drift[rows] * (1 - land_f))[..., None]

        # Elevation gradient: highlands warm and pale, lowlands deeper.
        hi = np.clip((Ep[rows] - 200.0) / 3200.0, 0, 1) * land_f * uphill
        part[..., 0] += hi * 26
        part[..., 1] += hi * 16
        part[..., 2] += hi * 4
        del hi
        low = np.clip((300.0 - Ep[rows]) / 600.0, 0, 1) * land_f
        part *= (1.0 - 0.06 * low)[..., None]
        del low, land_f

        # Relief shading: a lit surface rather than a tilt. Slope and aspect
        # come from the elevation plane in the plate's own metres per pixel,
        # so a continent sheet and a regional one are lit by the same
        # north-west sun and a ridge reads as a ridge at either scale. Flat
        # ground is left at exactly its painted tone; only slopes brighten or
        # fall into shadow.
        strip, inner = with_halo(rows, Hp)
        shade = relief_shade(Ep[strip], geometry)[inner]
        strength = contrast * PLATE_STYLE["relief_strength"]
        part *= np.where(Lp[rows], 1.0 + strength * (shade - 1.0), 1.0)[..., None]
        if relief == "hatch":
            canvas.tint_rows(rows, _engraved_rows(Ep, strip, inner, rows, shade, Lp,
                                                  interval, unit_px), (*INK, 235))
        del shade
    del drift, strokes, tooth
    canvas.drift = drift_compact
    if relief == "hachure":
        _hachures(canvas, fields, geometry)


def _engraved_rows(Ep: np.ndarray, strip: slice, inner: slice, rows: slice,
                   shade: np.ndarray, Lp: np.ndarray, interval: float,
                   unit_px: float) -> np.ndarray:
    """Engraved relief on one band of rows, as alpha: strokes along the
    contours that swell in the shadow and thin to nothing in the light,
    crossed by level cuts where the shadow is deepest."""
    f = Ep[strip].astype(np.float32) / interval
    gy_, gx_ = np.gradient(f)
    f, grad = f[inner], np.hypot(gx_[inner], gy_[inner])
    del gy_, gx_
    dark = np.clip((1.02 - shade) / 0.17, 0.0, 1.0)
    # Pixels from the nearest contour, and how wide the stroke is there:
    # never so wide that neighbouring strokes merge into a blot.
    dist = np.abs(f - np.rint(f)) / np.maximum(grad, 1e-4)
    spacing = 1.0 / np.maximum(grad, 1e-4)
    # Where the contours crowd closer than a cut can hold, keep every
    # second, fourth or eighth: the engraver leaves out lines rather than
    # let them close up into a grey smudge.
    every = 2.0 ** np.clip(np.ceil(np.log2(unit_px * 2.6 / np.maximum(spacing, 1e-4))), 0, 3)
    dist = np.where(np.mod(np.rint(f), every) == 0, dist, np.inf)
    spacing = spacing * every
    width = np.minimum(unit_px * (0.25 + 1.6 * dark), spacing * 0.4)
    feather = max(unit_px * 0.6, 0.5)
    alpha = np.clip((width * 0.5 + feather - dist) / feather, 0.0, 1.0)
    alpha *= np.clip(dark * 3.0, 0.0, 1.0)
    # The deepest shadow takes a second cut across the first.
    y = np.arange(rows.start, rows.stop, dtype=np.float32)[:, None]
    period = unit_px * 3.4
    cross = np.abs((y / period) % 1.0 - 0.5) * period
    deep = np.clip((dark - 0.55) / 0.45, 0.0, 1.0)
    alpha = np.maximum(alpha, np.clip((unit_px * 1.2 * deep + feather - cross) / feather, 0.0, 1.0)
                       * (deep > 0))
    return alpha * Lp[rows]


#: Hachured ground by its true slope, metres a metre: under the first it is
#: left plain, at the second a hachure is drawn at full weight.
HACHURE_GENTLE = 0.006
HACHURE_STEEP = 0.024


def _hachures(canvas: "Canvas", fields: PlateFields, geometry: PlateGeometry) -> None:
    """Hachured relief, as a sea chart shows the land: rows of short strokes
    down the fall line, each row filling the band between two contours, so
    a stroke is as long as the slope is gentle and as heavy as it is steep,
    and level ground is left bare."""
    import contourpy

    Ep, Lp = fields.Ep, fields.Lp
    Wp, Hp = geometry.Wp, geometry.Hp
    unit_px = geometry.unit_px
    step = max(3.0, unit_px * 2.6)          # strokes apart along a row
    k = 4                                   # the contours are traced at a quarter
    coarse = Ep[::k, ::k].astype(np.float64)
    land = Lp[::k, ::k]
    gy_, gx_ = np.gradient(coarse)
    grade = np.hypot(gx_, gy_)[land] / k    # metres per working pixel
    del gy_, gx_
    if grade.size < 16:
        return
    # Slopes in metres a metre, so a plate of gentle country is read as
    # gentle: below HACHURE_GENTLE the ground is left plain, and a plate
    # whose own steepest ground is milder than HACHURE_STEEP spaces its rows
    # as if it were that steep -- fewer, fainter strokes, not the same
    # dense comb stretched over low hills.
    m_per_px = max(geometry.km_per_px * 1000.0 / geometry.SS, 1e-6)
    steep_grade = max(float(np.percentile(grade, 92)), HACHURE_STEEP * m_per_px, 1e-6)
    gentle_grade = HACHURE_GENTLE * m_per_px
    full_grade = max(steep_grade, HACHURE_STEEP * m_per_px)
    # Rows on the steep ground about two stroke-gaps deep.
    interval = steep_grade * step * 2.2
    from .atlas import PLATE_STYLE
    ink = tuple(PLATE_STYLE["hachure_ink"])
    layer = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    generator = contourpy.contour_generator(z=np.where(land, coarse, -1.0))
    top = float(coarse[land].max()) if land.any() else 0.0
    h = max(1, int(round(unit_px)))
    level = interval * 0.5
    while level < top:
        for line in generator.lines(level):
            points = np.asarray(line, dtype=np.float64) * k
            if len(points) < 2:
                continue
            seg = np.hypot(*np.diff(points, axis=0).T)
            run = np.concatenate([[0.0], np.cumsum(seg)])
            if run[-1] < step:
                continue
            at = np.arange(step * 0.5, run[-1], step)
            xs = np.interp(at, run, points[:, 0])
            ys = np.interp(at, run, points[:, 1])
            xi = np.clip(np.rint(xs).astype(int), h, Wp - 1 - h)
            yi = np.clip(np.rint(ys).astype(int), h, Hp - 1 - h)
            keep = Lp[yi, xi]
            if not keep.any():
                continue
            xs, ys, xi, yi = xs[keep], ys[keep], xi[keep], yi[keep]
            dzdx = (Ep[yi, xi + h].astype(np.float64) - Ep[yi, xi - h]) / (2 * h)
            dzdy = (Ep[yi + h, xi].astype(np.float64) - Ep[yi - h, xi]) / (2 * h)
            slope = np.hypot(dzdx, dzdy)
            band = interval / np.maximum(slope, 1e-9)
            for x, y, dx, dy, g, length in zip(xs, ys, dzdx, dzdy, slope, band):
                if length > step * 5.0 or g < gentle_grade:
                    continue                # level ground: no hachure
                t = float(np.clip((g - gentle_grade) / max(full_grade - gentle_grade, 1e-9),
                                  0.0, 1.0))
                ux, uy = dx / g, dy / g
                half = min(length, step * 5.0) * 0.46
                draw.line([(x - ux * half, y - uy * half), (x + ux * half, y + uy * half)],
                          fill=(*ink, int(55 + 155 * t)),
                          width=max(1, int(round(unit_px * (0.3 + 0.9 * t)))))
        level += interval
    del draw
    pixels = np.asarray(layer)
    for rows in row_bands(Hp):
        canvas.over_rows(rows, np.where(Lp[rows, :, None], pixels[rows], 0).astype(np.uint8))


def relief_shade(Ep: np.ndarray, geometry: PlateGeometry,
                 azimuth_deg: float = 315.0, altitude_deg: float = 42.0,
                 exaggeration: float = 5.0) -> np.ndarray:
    """Multiplicative hillshade for a supersampled elevation plane."""
    m_per_px = max(geometry.km_per_px * 1000.0 / geometry.SS, 1.0)
    gy, gx = np.gradient(Ep.astype(np.float32))
    dzdx = gx * (exaggeration / m_per_px)
    dzdy = gy * (exaggeration / m_per_px)
    del gx, gy
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    del dzdx, dzdy
    az = np.deg2rad(360.0 - azimuth_deg + 90.0)
    alt = np.deg2rad(altitude_deg)
    lit = (np.sin(alt) * np.cos(slope)
           + np.cos(alt) * np.sin(slope) * np.cos(az - aspect))
    del slope, aspect
    flat = np.sin(alt)
    return np.clip(1.0 + 0.36 * (lit - flat), 0.76, 1.14).astype(np.float32)


# ---------------------------------------------------------------------------
# Stage 4 — coast and sea
# ---------------------------------------------------------------------------

def signed_px(resampler: Resampler, geometry: PlateGeometry,
              cell_mask: np.ndarray,
              ramp: np.ndarray | None = None,
              cell_px: float | None = None) -> np.ndarray | None:
    """Signed distance to a mask's edge in output pixels, positive inside.
    ``cell_px`` is the working pixels one of the mask's cells spans: the
    plate's cells unless given (:func:`ground_px`)."""
    from .atlas import _soft
    from .labels import depth_inside

    up = resampler.up
    px_per_cell = geometry.px_per_cell if cell_px is None else float(cell_px)
    cm = np.asarray(cell_mask, bool)
    if not cm.any():
        return None
    far = up(depth_inside(cm, border_is_outside=False)
             - depth_inside(~cm, border_is_outside=False),
             Image.BICUBIC)
    # Scaled in place when that keeps the dtype ``far * px_per_cell`` would
    # have; a second full plane otherwise.
    if far.flags.writeable and np.result_type(far, px_per_cell) == far.dtype:
        far *= px_per_cell
    else:
        far = far * px_per_cell
    if ramp is None:
        ramp = _soft(up(cm.astype(np.float32), Image.BICUBIC),
                     max(1.0, px_per_cell * 0.28), exact=True)
    lf = ramp

    # Update ``far`` in place band-by-band: each band reads only ``far[rows]``
    # (no halo) and ``lf[strip]``, avoiding a third full float32 plane.
    for rows in row_bands(lf.shape[0]):
        strip, inner = with_halo(rows, lf.shape[0])
        gy_, gx_ = np.gradient(lf[strip])
        gy_, gx_ = gy_[inner], gx_[inner]
        near = (lf[rows] - 0.5) / np.maximum(np.hypot(gx_, gy_), 1e-4)
        take = np.clip((px_per_cell * 0.55 - np.abs(near))
                       / (px_per_cell * 0.25), 0, 1)
        # Only trust the near field where the far field agrees we are at an
        # edge; well inside, the mask gradient is zero and its reciprocal is
        # meaningless.
        take *= (np.abs(far[rows]) < px_per_cell * 1.2)
        far[rows] = np.where(np.isfinite(near), near, 0.0) * take + far[rows] * (1 - take)
    return far


def stage_coast_and_sea(canvas: Canvas, fields: PlateFields,
                        geometry: PlateGeometry, resampler: Resampler,
                        cfg: Any) -> None:
    from .atlas import (DEPTH_LINE, INK, PLATE_STYLE, RHUMB, SEA_LINE, SHELF_LINE, SHORE_GLOW,
                        _shade)

    _tint_rows, _band_rows = canvas.tint_rows, canvas.band_rows
    style = PLATE_STYLE
    coast_px = cfg.atlas_coast_weight_px * style["coast_weight"]
    hachures = (int(cfg.atlas_coast_hachures) if style["coast_lines"] is None
                else int(style["coast_lines"]))
    Ep, Lp, L, Lf = fields.Ep, fields.Lp, fields.L, fields.Lf
    Wp, Hp, mode = geometry.Wp, geometry.Hp, geometry.mode
    unit_px = geometry.unit_px             # one final-image pixel, in working px

    # A rectangle can contain only ocean or only inland ground. It has no
    # shoreline in frame; use an out-of-band distance instead of an absent
    # field (or an artificial coast along the edge of the crop).
    if not L.any() or L.all():
        canvas.sd = np.full((Hp, Wp), np.inf if L.all() else -np.inf, dtype=np.float32)
    else:
        canvas.sd = signed_px(resampler, geometry, L, ramp=Lf,
                              cell_px=ground_px(fields, geometry))
    sd = canvas.sd

    # Every stroke below is per pixel, so each is drawn a band of rows at a
    # time (``row_bands``); the ones measured off a gradient read one row
    # either side of their band (``with_halo``).

    # Coastal hachures first, so the inked line lands on top of them. Concentric
    # offshore strokes fading outward are the oldest trick in the engraver's
    # book and the single cheapest thing that makes water read as water.
    if style["sea"] == "lines":
        # A cut sea: level lines, close and heavy inshore and opening out
        # to hairlines in the offing, as the block was gouged.
        period = unit_px * 3.6
        feather = max(unit_px * 0.55, 0.5)
        for rows in row_bands(Hp):
            y = np.arange(rows.start, rows.stop, dtype=np.float32)[:, None]
            near = np.exp(-np.maximum(-sd[rows], 0.0) / (unit_px * 70.0))
            width = unit_px * (0.3 + 1.0 * near)
            cut = np.abs((y / period) % 1.0 - 0.5) * period
            a = np.clip((width * 0.5 + feather - cut) / feather, 0.0, 1.0)
            _tint_rows(rows, a * (~Lp[rows]), (*SEA_LINE, 150))
    for k in range(1, hachures + 1):
        off = -unit_px * coast_px * (2.4 + 3.0 * k)
        for rows in row_bands(Hp):
            a = _band_rows(rows, off, unit_px * coast_px * 0.5,
                           feather=unit_px * 0.7)
            _tint_rows(rows, a * (~Lp[rows]),
                       (*SEA_LINE, int((150 if style["sea"] == "lines" else 52)
                                       * (0.50 ** (k - 1)))))

    # The shelf break: one firmer line where the sea floor drops away. It is not
    # decoration -- the shelf is in the elevation field, so this is the map
    # naming a real edge.
    if cfg.atlas_shelf_stroke:
        for rows in row_bands(Hp):
            strip, inner = with_halo(rows, Hp)
            shelf = np.clip((Ep[strip] + 1500.0) / 900.0, 0, 1) * (~Lp[strip])
            gy_, gx_ = np.gradient(shelf)
            edge = np.abs(gy_[inner]) + np.abs(gx_[inner])
            a = (np.clip(edge * (unit_px * 2.2), 0, 1) * (Ep[rows] < -200.0)
                 * (~Lp[rows]))
            _tint_rows(rows, a, (*SHELF_LINE, 80))

    # Depth contours: three engraved isobaths rather than a stipple.
    if cfg.atlas_depth_contours:
        isobaths = (tuple((depth, 150) for depth in style["isobaths"]) if style["isobaths"]
                    else ((-2200.0, 38), (-4400.0, 30)))
        for depth_m, alpha in isobaths:
            for rows in row_bands(Hp):
                strip, inner = with_halo(rows, Hp)
                f = (Ep[strip] - depth_m)
                gyD, gxD = np.gradient(f)
                f, gyD, gxD = f[inner], gyD[inner], gxD[inner]
                dist = np.abs(f) / np.maximum(np.hypot(gxD, gyD), 1e-3)
                a = np.clip((unit_px * 0.8 - dist) / max(unit_px * 0.8, 1e-3), 0, 1)
                _tint_rows(rows, a * (~Lp[rows]), (*DEPTH_LINE, alpha))

    # Rhumb lines: a faint compass web over open water, the way a portolan
    # carries one. Anchored on the deepest point in frame so the rosette never
    # lands on a continent, and kept below the threshold where it competes with
    # type.
    if style["rhumb_roses"] and not Lp.all():
        _rhumb_web(canvas, fields, geometry, int(style["rhumb_roses"]))
    elif cfg.atlas_sea_rhumbs and mode != "region" and not Lp.all():
        deep_idx = int(np.argmax(np.where(~Lp, -Ep, -1e9)))
        ry0, rx0 = divmod(deep_idx, Wp)
        ov = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov, "RGBA")
        reach = float(np.hypot(Wp, Hp))
        for k in range(16):
            ang = 2 * np.pi * k / 16
            od.line([(rx0, ry0),
                     (rx0 + np.cos(ang) * reach, ry0 + np.sin(ang) * reach)],
                    fill=(*RHUMB, 12 if k % 4 else 20),
                    width=max(1, int(unit_px * 0.8)))
        rr = min(Wp, Hp) * 0.075
        od.ellipse([rx0 - rr, ry0 - rr, rx0 + rr, ry0 + rr],
                   outline=(*RHUMB, 20), width=max(1, int(unit_px)))
        del od
        for rows in row_bands(Hp):
            band = np.asarray(ov.crop((0, rows.start, Wp, rows.stop)))
            canvas.over_rows(rows, np.where(Lp[rows, :, None], 0, band).astype(np.uint8))
        del ov

    if style["sea"] == "wash" and not (Lp.all() or not Lp.any()):
        _wash_sea_rows(canvas, geometry, Lp)
    for rows in row_bands(Hp):
        # Inner halo: a narrow pale shelf inside the shore, not the wide fog
        # that made the old coast read as soft.
        inner = np.clip((unit_px * 2.0 - sd[rows]) / (unit_px * 2.0), 0, 1) * Lp[rows]
        _tint_rows(rows, inner ** 1.6, (*SHORE_GLOW, 58))
        if style["coast"] == "red":
            # A portolan colours its shores: a ribbon of red just inside
            # the inked line.
            ribbon = _band_rows(rows, unit_px * coast_px * 2.2, unit_px * coast_px * 2.0,
                                feather=unit_px * 1.2)
            _tint_rows(rows, ribbon * Lp[rows], (178, 62, 40, 120))
        if style["sea"] == "wash":
            # The sea's glazes carry their own pooled shore (``_wash_sea_rows``).
            continue
        if style["coast"] == "wet":
            # No inked shore: the sea's wash dried darker along its edge,
            # and a second, fainter tide line where it stopped further out.
            edge = _band_rows(rows, -unit_px * 1.2, unit_px * 2.4, feather=unit_px * 2.0)
            _tint_rows(rows, edge * (~Lp[rows]), (*SHELF_LINE, 70))
            tide = _band_rows(rows, -unit_px * 16.0, unit_px * 1.4, feather=unit_px * 2.2)
            _tint_rows(rows, tide * (~Lp[rows]), (*SHELF_LINE, 34))
            continue

        # The coastline itself: one crisp dark stroke, drawn last so nothing
        # muddies it.
        coast = _band_rows(rows, 0.0, unit_px * coast_px * 0.8,
                           feather=unit_px * 0.6)
        _tint_rows(rows, coast, (*_shade(INK, 0.95), 220))


#: A portolan's rhumb lines in the chart-makers' colours: the eight
#: principal winds black, the eight half-winds green, the sixteen
#: quarter-winds red (world/map_furniture.py draws its rose in the same).
RHUMB_WIND_INKS = ((43, 33, 26), (52, 112, 70), (168, 50, 30))


def _rhumb_web(canvas: "Canvas", fields: PlateFields, geometry: PlateGeometry,
               roses: int) -> None:
    """A portolan's web: one wind rose near the middle of the sea and the
    rest on a circle round it, each casting thirty-two rhumbs across the
    sheet, so the lines cross and the chart reads as a sea chart even
    where the coast is out of frame. Over the sea; on the land, faint."""
    Ep, Lp = fields.Ep, fields.Lp
    Wp, Hp, unit_px = geometry.Wp, geometry.Hp, geometry.unit_px
    # The centre: the open-sea point nearest the sheet's middle, so the
    # rose sits on water when there is water to sit on.
    sea = ~Lp[::8, ::8]
    ys, xs = np.nonzero(sea)
    if ys.size:
        pick = int(np.argmin((ys * 8 - Hp / 2) ** 2 + (xs * 8 - Wp / 2) ** 2))
        cy, cx = float(ys[pick] * 8), float(xs[pick] * 8)
    else:
        cy, cx = Hp / 2.0, Wp / 2.0
    radius = min(Wp, Hp) * 0.36
    centres = [(cx, cy)] + [(cx + radius * np.cos(2 * np.pi * k / max(roses - 1, 1)),
                             cy + radius * np.sin(2 * np.pi * k / max(roses - 1, 1)))
                            for k in range(max(roses - 1, 0))]
    layer = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    reach = float(np.hypot(Wp, Hp))
    width = max(1, int(round(unit_px * 1.0)))
    # A small plate is not all web: fainter, and no quarter-winds
    # (world/map_print_looks.py ``rhumb_scale``).
    from .map_print_looks import rhumb_scale
    fade, quarters = rhumb_scale(Wp / max(geometry.SS, 1))
    for x0, y0 in centres:
        for k in range(32):
            if k % 2 and not quarters:
                continue
            angle = 2 * np.pi * k / 32
            ink = RHUMB_WIND_INKS[0 if k % 4 == 0 else 1 if k % 2 == 0 else 2]
            draw.line([(x0, y0), (x0 + np.cos(angle) * reach, y0 + np.sin(angle) * reach)],
                      fill=(*ink, int((150 if k % 4 == 0 else 115) * fade)), width=width)
        r = unit_px * 7.0
        draw.ellipse([x0 - r, y0 - r, x0 + r, y0 + r], outline=(*RHUMB_WIND_INKS[2], 200),
                     width=width)
    del draw
    for rows in row_bands(Hp):
        part = np.array(layer.crop((0, rows.start, Wp, rows.stop)), dtype=np.uint8, copy=True)
        part[..., 3] = np.where(Lp[rows], part[..., 3] // 4, part[..., 3])
        canvas.over_rows(rows, part)
    del layer


# ---------------------------------------------------------------------------
# Stage 5 — realms
# ---------------------------------------------------------------------------

def stage_realms(canvas: Canvas, fields: PlateFields, geometry: PlateGeometry,
                 resampler: Resampler, cfg: Any, settle: Any,
                 rng: np.random.Generator, wash: bool = True,
                 borders: bool = True,
                 realm_colours: Optional[Dict[int, str]] = None,
                 realm_palette: Optional[Sequence[Tuple[int, int, int]]] = None) -> None:
    """Realm washes and frontiers; ``wash`` and ``borders`` False leave either
    off. The frontier's dash is drawn from the plate's stream either way, so
    turning a layer off moves no stamp drawn after it."""
    from .atlas import _soft, _value_noise
    from .styles import parse_colour

    from .atlas import PLATE_STYLE
    _tint_rows, _over = canvas.tint_rows, canvas.over
    # A look may wash its realms fainter, or not at all, and rule every
    # frontier in one ink of its own.
    wash_alpha = int(round(40 * float(PLATE_STYLE["realm_wash"])))
    border_ink = PLATE_STYLE["border_ink"]
    band_edge = bool(PLATE_STYLE["border_band"])
    up = resampler.up
    Lp, REALM, sd = fields.Lp, fields.REALM, canvas.sd
    Wp, Hp = geometry.Wp, geometry.Hp
    px_per_cell, unit_px = geometry.px_per_cell, geometry.unit_px

    if settle is not None and (REALM >= 0).any():
        pal = list(realm_palette) if realm_palette else [
               (158, 62, 54), (66, 92, 138), (108, 84, 140), (146, 106, 44),
               (58, 110, 92), (128, 66, 100), (86, 96, 58), (94, 78, 132),
               (150, 92, 60), (72, 104, 112), (126, 110, 52), (110, 62, 74)]
        # A soft territorial wash plus a broken frontier line. A saturated
        # one-pixel Voronoi edge reads as a political GIS layer dropped on top
        # of a painting; a period map tints the province and breaks the border.
        #
        # Both are taken from one smoothed ownership field per realm rather than
        # from a nearest-neighbour upsample of the realm map. The realm solve
        # runs on a grid coarsened by `road_coarsen`, so that upsample is blocky
        # at four cells -- which showed up as a staircase frontier and a wash
        # made of visible tan rectangles once the plates grew past a few
        # thousand pixels. Smoothing at the scale the solve actually resolves is
        # the honest fix: the border is not known any more precisely than that.
        dash = (_value_noise(rng, (Hp, Wp), max(2.0, Wp / 900.0), 2) > -0.15)
        if not (wash or borders):
            return
        wid = unit_px * 1.5
        rblur = max(1.0, px_per_cell * max(1, int(cfg.road_coarsen)) * 0.55)
        # A political line laid along a shore is just a second coastline.
        # Frontiers are drawn inland, where they say something the coast does
        # not.
        # Frontier pixels are kept as a one-byte colour index rather than a
        # full RGBA plane, and laid on through a lookup a band at a time.
        rids = [int(v) for v in np.unique(REALM) if v >= 0]
        bidx = np.zeros((Hp, Wp), np.uint8 if len(rids) < 255 else np.uint16)
        blut = [(0, 0, 0, 0)]
        for idx, rid in enumerate(rids, start=1):
            chosen = parse_colour((realm_colours or {}).get(rid)) if realm_colours else None
            col = chosen if chosen is not None else pal[rid % len(pal)]
            blut.append((*(border_ink or col), 205))
            v = _soft(up((REALM == rid).astype(np.float32), Image.BICUBIC), rblur)
            # A band of rows at a time, the frontier's gradient reading one
            # row either side (``with_halo``).
            for rows in row_bands(Hp):
                # Wash: the smoothed ownership itself is the coverage, so a
                # province fades out at its frontier instead of ending on a
                # square edge.
                if wash and wash_alpha:
                    land_f2 = Lp[rows].astype(np.float32)
                    _tint_rows(rows, np.clip(v[rows] * 1.35 - 0.18, 0, 1) * land_f2,
                               (*col, wash_alpha))
                    del land_f2
                if not borders:
                    continue

                strip, inner = with_halo(rows, Hp)
                gy_, gx_ = np.gradient(v[strip])
                gy_, gx_ = gy_[inner], gx_[inner]
                dist = (v[rows] - 0.5) / np.maximum(np.hypot(gx_, gy_), 1e-6)
                del gy_, gx_
                inland = sd[rows] > px_per_cell * 0.7
                if band_edge:
                    # A watercolour frontier: the realm's colour run
                    # along the inside of its border, strongest at the
                    # line and fading inland, with no ruled line.
                    inside = np.clip(1.0 - dist / (wid * 7.0), 0.0, 1.0) * (dist > 0) * inland
                    _tint_rows(rows, inside * inside, (*col, 95))
                    del dist, inland, inside
                    continue
                a = (np.abs(dist) < wid) & inland & dash[rows]
                del dist, inland
                if a.any():
                    bidx[rows][a] = idx
                del a
            del v
        if borders and not band_edge and bidx.any():
            lut = np.asarray(blut, dtype=np.uint8)
            for rows in row_bands(Hp):
                row_idx = bidx[rows]
                if row_idx.any():
                    canvas.over_rows(rows, lut[row_idx])
        del bidx, dash


# ---------------------------------------------------------------------------
# Stage 6 — hydrography (rivers, deltas, lakes)
# ---------------------------------------------------------------------------

def stage_hydrography(img: Image.Image, fields: PlateFields,
                      geometry: PlateGeometry, resampler: Resampler, cfg: Any,
                      grid: Any, hydro: Any, drift: np.ndarray,
                      rng: np.random.Generator, rivers: Any = None,
                      draw_rivers: bool = True) -> Image.Image:
    """Rivers, deltas and lakes. ``rivers`` are a finer ground's own courses
    (world/plate_zoom_finer.py), already chosen for the plate's scale and
    stopped at its own lakes: drawn in place of the saved reaches, without
    the saved deltas. ``draw_rivers`` False draws the lakes alone."""
    from .atlas import PLATE_STYLE, RIVER_INK, _soft, _stroke, _value_noise

    up = resampler.up
    window = resampler.window
    r0, r1, c0, c1 = window.r0, window.r1, window.c0, window.c1
    ncol = window.ncol
    Wp, Hp, SS = geometry.Wp, geometry.Hp, geometry.SS
    px_per_cell, unit_px, mode = geometry.px_per_cell, geometry.unit_px, geometry.mode
    km_per_px = geometry.km_per_px
    LAKE_DRAW, PAN_DRAW = fields.LAKE_DRAW, fields.PAN_DRAW
    d = ImageDraw.Draw(img, "RGBA")

    # Width comes from drainage area, which is the only honest source for it,
    # but the ramp is steeper than it was and it is measured against the plate's
    # own symbol size. The old ramp put a trunk carrying a hundred times the
    # water of a creek at barely twice its width, so every channel on the sheet
    # looked the same and none of them read as the main stem.
    drain_full = hydro.drainage_km2
    gw = grid.w
    # Both in final-image pixels, so a channel keeps its weight from a world
    # sheet to a river valley. A trunk at four or five pixels against a
    # tributary at one is the ratio a published plate uses; wider than that and
    # the drainage reads as flooding rather than as a river.
    # A look may cut its rivers finer (``PLATE_STYLE["rivers"]``): a
    # woodcut's are engraved lines that swell only towards the mouth.
    scale = float(PLATE_STYLE["rivers"])
    thin = max(1.0, unit_px * 0.85 * min(1.0, max(scale, 0.6)))
    fat = unit_px * (4.0 if mode == "world" else 5.4) * scale
    cased = bool(PLATE_STYLE["river_case"])
    if rivers is not None:
        reach_records = list(rivers)
        # The finer ground's courses end at its own lakes, not the saved ones.
        shown_water = np.zeros((grid.h, gw), dtype=bool)
    else:
        reach_records = getattr(hydro, "river_reaches", None) or getattr(hydro, "rivers", [])
        # The rivers the plate's scale calls for (world/river_display.py): a
        # world plate the great rivers, a valley plate every channel.
        from .river_display import (basin_field, basin_threshold_km2, drawn_reaches,
                                    drawn_threshold_km2)
        plate_km_per_px = float(grid.dlat_km) / max(float(px_per_cell), 1e-9)
        basin_id = getattr(hydro, "drainage_basin_id", None)
        if np.shape(basin_id) != np.shape(drain_full):
            basin_id = None
        reach_records = drawn_reaches(
            reach_records, drawn_threshold_km2(plate_km_per_px), drainage=drain_full,
            basin_km2=basin_threshold_km2(plate_km_per_px),
            basins=None if basin_id is None else basin_field(basin_id, drain_full))
        # A river runs on across a lake the plate does not paint; only the lakes
        # and pans it paints cut its line.
        from .lake_display import select_lakes_for_display
        from .river_display import mask_sea, through_hidden_lakes
        shown = select_lakes_for_display(
            grid, hydro, names=getattr(hydro, "names", None),
            profile=getattr(cfg, "lake_display_profile", "balanced"))
        shown_water = np.asarray(shown.lake, dtype=bool) | np.asarray(shown.salt_pan, dtype=bool)
        ground = getattr(hydro, "land", None)
        reach_records = through_hidden_lakes(
            reach_records, cell=1.0, shown_water=mask_sea(~shown_water),
            is_sea=mask_sea(np.asarray(ground, dtype=bool)) if ground is not None else None,
            width=gw)
    for riv in (reach_records if draw_rivers else ()):
        pts, widths = [], []
        mean_q = float(riv.get("mean_discharge_m3s", 0.0))
        trunk = (int(riv.get("stream_order", 1)) >= 4
                 or riv.get("drainage_km2", 0.0) >= cfg.major_river_threshold_km2)

        # No decorative meander here, deliberately. A reach arrives with
        # `geometry_xy` -- a cubic curve through the flow field whose sinuosity
        # the simulation solved from morphology, confinement and
        # `channel_meander_scale`. Adding a second sine on top of a measured
        # one would be inventing curvature over a curve that was earned. That
        # is what `_meander` is for, and why `styles.py` is its only caller:
        # the style sheets still draw the raw D8 `path`, which genuinely is a
        # 45-degree staircase.
        def flush() -> None:
            if len(pts) >= 2:
                _stroke(d, pts, widths,
                        case_extra=(unit_px * 1.5 if trunk and cased else 0.0),
                        refine="geometry_xy" not in riv)

        prev_col = None
        if riv.get("geometry_xy") is not None:
            routed_points = [
                (float(point[1]), float(point[0]) % gw, None)
                for point in np.asarray(riv["geometry_xy"], dtype=float)]
        else:
            routed_points = [
                (float(divmod(int(fi), gw)[0]), float(divmod(int(fi), gw)[1]), int(fi))
                for fi in riv["path"]]
        for ryf, rxf, fi in routed_points:
            ry = int(np.clip(np.floor(ryf), 0, grid.h - 1))
            rx = int(np.floor(rxf)) % gw
            # A lake receives a river at its shore and, if it overflows, emits a
            # distinct outlet reach.  Never draw the legacy raster centreline
            # across a standing-water polygon the plate paints.
            if bool(shown_water[ry, rx]):
                flush()
                pts, widths = [], []
                prev_col = None
                continue
            # On a sheet across the date line the columns past it count on
            # from the last one, so a channel crossing the line runs on.
            ux = window.col(rx)
            if not (r0 <= ry < r1 and c0 <= ux < c1):
                flush()
                pts, widths = [], []
                prev_col = None
                continue
            # Flow routing wraps in longitude, so a channel can leave one edge
            # of the sheet and arrive at the other. Drawn as one polyline that
            # is a straight line across the whole map.
            if prev_col is not None and abs(int(ux) - prev_col) > ncol // 2:
                flush()
                pts, widths = [], []
            prev_col = int(ux)
            if riv.get("geometry_xy") is not None:
                pts.append(((rxf + (ux - rx) - c0) * px_per_cell,
                            (ryf - r0) * px_per_cell))
                lv = np.log10(max(mean_q, 0.01)) - np.log10(max(
                    float(cfg.river_min_mean_discharge_m3s), 0.01))
            else:
                pts.append(((ux - c0 + 0.5) * px_per_cell,
                            (ry - r0 + 0.5) * px_per_cell))
                lv = np.log10(max(drain_full[ry, rx], 1.0)) - np.log10(
                    max(cfg.river_threshold_km2, 1.0))
            widths.append(float(np.clip(thin + lv * (fat - thin) / 3.1, thin, fat)))
        flush()

    # Distributaries where the simulation found a delta. Only channels are
    # drawn, never new ground: the fan spreads over water that is already
    # there, which is what a delta looks like on a plate and costs the map no
    # invented geography.
    # The atlas's own distributaries are a paler blue than its rivers; a
    # look with its own river ink draws them in that.
    delta_ink = ((76, 118, 146, 165) if tuple(RIVER_INK) == (64, 104, 132, 255)
                 else (*RIVER_INK[:3], 165))
    for dl in (getattr(hydro, "deltas", []) or []) if rivers is None and draw_rivers else []:
        # A built delta's arms are routed river reaches, drawn above.
        if dl.get("built") or not window.contains(dl["row"], dl["col"]):
            continue
        x0 = (window.col(dl["col"]) - c0 + 0.5) * px_per_cell
        y0 = (dl["row"] - r0 + 0.5) * px_per_cell
        reach_px = dl["reach_km"] / max(km_per_px, 1e-6) * SS
        base = float(np.arctan2(dl["dy"], dl["dx"]))
        lv = np.log10(max(dl["drainage_km2"], 1.0)) - np.log10(
            max(cfg.river_threshold_km2, 1.0))
        w0 = float(np.clip(thin + lv * (fat - thin) / 3.1, thin, fat))
        for k, spread in enumerate((-0.40, 0.0, 0.40)):
            ang = base + spread
            n = 7
            arm, wid = [], []
            for t in np.linspace(0.0, 1.0, n):
                # Distributaries bow outward as they prograde, which is what
                # separates a delta from a spray of straight lines.
                bow = spread * 0.55 * t * t
                arm.append((x0 + np.cos(ang + bow) * reach_px * t,
                            y0 + np.sin(ang + bow) * reach_px * t))
                wid.append(max(thin * 0.7, w0 * (0.62 - 0.42 * t)
                               * (1.0 - 0.25 * abs(spread) * 2)))
            _stroke(d, arm, wid, fill=delta_ink)

    # Lakes are filled as a resampled mask. Stamping a circle per cell leaves
    # the individual circle edges showing along every shore. Their shores
    # are smoothed at the scale of the ground's own cells.
    px_per_cell = ground_px(fields, geometry)
    from .atlas import LAKE_INKS, _expand_noise
    drift_full = None
    for m, shallow, deep, rim in (
            (LAKE_DRAW, *LAKE_INKS),
            (PAN_DRAW, (242, 238, 224), (206, 198, 176), (150, 140, 118))):
        if not m.any():
            continue
        # Off the same signed-distance field the coast uses. Thresholding the
        # upsampled cell mask instead gave every lake a staircase shore with
        # 45-degree chamfers -- the shape of the grid, not the shape of a lake.
        lake_ramp = _soft(
            up(m.astype(np.float32), Image.BICUBIC),
            max(1.0, px_per_cell * 0.24), exact=True)
        lake_detail = float(getattr(cfg, "atlas_lake_shore_detail", 0.0))
        if lake_detail > 0.0:
            shore_noise = _value_noise(
                rng, (Hp, Wp), max(3.0, px_per_cell * 0.68), octaves=3)
            if not lake_ramp.flags.writeable:
                lake_ramp = lake_ramp.copy()
            for rows in row_bands(Hp):
                part = lake_ramp[rows]
                uncertainty = np.clip(4.0 * part * (1.0 - part), 0, 1)
                lake_ramp[rows] = part + shore_noise[rows] * lake_detail * uncertainty
            del shore_noise
        sdl = signed_px(resampler, geometry, m, ramp=lake_ramp, cell_px=px_per_cell)
        del lake_ramp
        release_freed_blocks()
        if sdl is None or not (sdl > 0).any():
            continue
        if drift_full is None:
            drift_full = (_expand_noise(*drift) if isinstance(drift, tuple) else drift)
        # Depth from how far inside the shore a pixel is. Composite each band
        # directly into ``img`` in place so neither a full RGBA layer array nor
        # a second full Pillow image is allocated at the plate's peak.
        rim_w = unit_px * cfg.atlas_coast_weight_px * 0.85
        for rows in row_bands(Hp):
            near = sdl[rows]
            prox = np.clip(near / max(px_per_cell * 2.2, unit_px * 8.0), 0, 1) ** 0.7
            col = (np.array(shallow, np.float32)[None, None, :] * (1 - prox[..., None])
                   + np.array(deep, np.float32)[None, None, :] * prox[..., None])
            col *= (1.0 + 0.05 * drift_full[rows])[..., None]
            lay = np.zeros((rows.stop - rows.start, Wp, 4), np.float32)
            lay[..., :3] = col
            lay[..., 3] = np.clip(near / max(unit_px, 1.0) + 0.5, 0, 1) * 255
            edge = np.clip((rim_w - np.abs(near)) / max(rim_w, 1e-3), 0, 1)
            lay[..., :3] = (lay[..., :3] * (1 - edge[..., None] * 0.85)
                            + np.array(rim, np.float32) * edge[..., None] * 0.85)
            lay[..., 3] = np.maximum(lay[..., 3], edge * 235)
            band = Image.fromarray(np.clip(lay, 0, 255).astype(np.uint8), "RGBA")
            img.alpha_composite(band, (0, rows.start))
            del lay, band
        del sdl
        release_freed_blocks()
    del drift_full
    return img


def stage_soundings(img: Image.Image, fields: PlateFields, geometry: PlateGeometry) -> None:
    """Soundings, as a chart prints them: the depth in fathoms at points
    scattered over the sea, closer together inshore where a pilot needs
    them, sparse in the deeps. Each figure is the saved sea floor under it;
    nothing is drawn on land, in a lake or off the plate."""
    from .atlas import INK, _font

    Ep, Lp = fields.Ep, fields.Lp
    Wp, Hp, SS, unit_px = geometry.Wp, geometry.Hp, geometry.SS, geometry.unit_px
    size = max(8, int(round(geometry.W * 0.0062))) * SS
    font = _font(size, "italic@400")
    step = size * 4.2
    rng = np.random.default_rng(int(Wp) * 13 + int(Hp) * 7 + 3)
    ys, xs = np.mgrid[step * 0.5:Hp - step * 0.5:step, step * 0.5:Wp - step * 0.5:step]
    ys = (ys.ravel() + rng.uniform(-0.3, 0.3, ys.size) * step).astype(int)
    xs = (xs.ravel() + rng.uniform(-0.3, 0.3, xs.size) * step).astype(int)
    roll = rng.random(ys.size)
    d = ImageDraw.Draw(img, "RGBA")
    clear = int(size * 0.9)
    for y, x, r in zip(ys, xs, roll):
        y0, y1 = max(0, y - clear), min(Hp, y + clear)
        x0, x1 = max(0, x - clear * 2), min(Wp, x + clear * 2)
        if Lp[y0:y1, x0:x1].any():
            continue
        depth = -float(Ep[y, x])
        if depth <= 0:
            continue
        # Fewer figures out in the deeps: there is nothing there to strike.
        if r > (1.0 if depth < 200 else 0.6 if depth < 2000 else 0.3):
            continue
        fathoms = int(round(depth / 1.8288))
        d.text((x, y), str(fathoms), font=font, fill=(*INK, 200), anchor="mm")


# ---------------------------------------------------------------------------
# Stage 7 — roads and sea lanes
# ---------------------------------------------------------------------------

def stage_roads(img: Image.Image, geometry: PlateGeometry,
                resampler: Resampler, settle: Any) -> None:
    from .atlas import PLATE_STYLE, _chaikin, _dashed

    if settle is None:
        return
    road_ink = PLATE_STYLE["road_ink"]
    d = ImageDraw.Draw(img, "RGBA")
    window = resampler.window
    r0, r1, c0, c1 = window.r0, window.r1, window.c0, window.c1
    ncol = window.ncol
    px_per_cell, sym, SS, mode = (geometry.px_per_cell, geometry.sym,
                                  geometry.SS, geometry.mode)

    # Three weights, because a road network with one weight is a web. The
    # rank comes from what each route joins, which the settlement layer
    # already knows.
    road_weights = {"trunk": (0.20, 0.115), "spur": (0.14, 0.075),
                    "track": (0.09, 0.040)}
    classes = getattr(settle, "road_class", None) or []
    # What each road is on the ground: a royal road, a causeway... drawn
    # with its own symbol (world/route_kinds.py); a rank draws as it always has.
    from .route_kinds import kinds_of, pil_rail, pil_road, rail_kind
    kinds = kinds_of(list(classes), getattr(settle, "road_kind", None))

    def runs_of(path: Any) -> list:
        """
        Split a path into pieces that stay inside the frame *and* do not
        jump the map seam.

        Routes are solved on a grid whose longitude wraps, so a road may
        legitimately leave column 719 and arrive at column 0. Both ends are
        inside a world plate's window, so appending them to one polyline
        drew a dead-straight line from one edge of the sheet to the other,
        across whatever lay between. On a world plate that is a road ruled
        across an ocean.
        """
        out, cur, prev_col = [], [], None
        for ry, rx in path:
            # Counted on past the date line on a sheet that crosses it, so
            # a road over the line is one road there.
            rx = window.col(rx)
            if not (r0 <= ry < r1 and c0 <= rx < c1):
                if cur:
                    out.append(cur)
                    cur = []
                prev_col = None
                continue
            if prev_col is not None and abs(int(rx) - prev_col) > ncol // 2:
                out.append(cur)
                cur = []
            cur.append(((rx - c0 + 0.5) * px_per_cell,
                        (ry - r0 + 0.5) * px_per_cell))
            prev_col = int(rx)
        if cur:
            out.append(cur)
        return out
    for ri, road in enumerate(getattr(settle, "roads", [])):
        cls = classes[ri] if ri < len(classes) else "spur"
        if mode == "world" and cls == "track":
            continue                    # a cart track is not a world-sheet fact
        casing_w, fill_w = road_weights.get(cls, road_weights["spur"])
        kind = kinds[ri] if ri < len(kinds) else cls
        for pts in runs_of(road):
            if len(pts) <= 2:
                continue
            pts = _chaikin(pts, 2)
            if pil_road(d, pts, kind, sym * SS, _dashed):
                continue
            if road_ink is not None:
                # One fine line in the look's ink, no casing.
                d.line(pts, fill=tuple(road_ink), width=max(1, int(sym * SS * fill_w * 0.6)))
                continue
            d.line(pts, fill=(74, 56, 40, 220),
                   width=max(2, int(sym * SS * casing_w)))
            if cls == "track":
                _dashed(d, pts, (222, 204, 166, 210),
                        max(1, int(sym * SS * fill_w)),
                        dash=max(6, int(sym * SS * 0.22)),
                        gap=max(4, int(sym * SS * 0.16)))
            else:
                d.line(pts, fill=(226, 208, 170, 235),
                       width=max(2, int(sym * SS * fill_w)))

    # Railways the author drew: a dark line with ties across it.
    lines = list(getattr(settle, "railway_class", None) or [])
    for ri, rail in enumerate(getattr(settle, "railways", None) or []):
        kind = rail_kind(lines[ri] if ri < len(lines) else None)
        for pts in runs_of(rail):
            if len(pts) <= 2:
                continue
            pil_rail(d, _chaikin(pts, 2), kind, sym * SS)

    # Recorded navigable river services: teal dashed navigation line with
    # directional chevrons (world/route_kinds.py); skipped when empty.
    service_dirs = list(getattr(settle, "river_service_direction", None) or [])
    services = list(getattr(settle, "river_services", None) or [])
    if services:
        from .route_kinds import pil_river_service
        for ri, svc in enumerate(services):
            direction = service_dirs[ri] if ri < len(service_dirs) else "both"
            for pts in runs_of(svc):
                if len(pts) < 2:
                    continue
                drawn_pts = _chaikin(pts, 2) if len(pts) > 2 else pts
                pil_river_service(d, drawn_pts, sym * SS, direction=direction,
                                  ink=tuple(road_ink) if road_ink is not None else None)

    # Sea lanes: dashed ochre, the maritime counterpart of the road, and
    # subject to the same seam.
    for lane in getattr(settle, "sea_lanes", []) or []:
        for pts in runs_of(lane):
            if len(pts) <= 2:
                continue
            _dashed(d, pts, (196, 168, 96, 200),
                    max(2, int(sym * SS * 0.11)),
                    dash=max(10, int(sym * SS * 0.55)),
                    gap=max(7, int(sym * SS * 0.35)))


def stage_walls(img: Image.Image, geometry: PlateGeometry, resampler: Resampler,
                settle: Any, grid: Any) -> None:
    """The author's walls (world/walls.py): the line as drawn, over sea and
    land alike, with its teeth (world/route_kinds.py). A plate without a
    wall draws nothing here."""
    walls = list(getattr(settle, "wall_points", None) or []) if settle is not None else []
    if not walls:
        return
    from .route_kinds import pil_wall, wall_kind
    from .walls import wall_segments
    d = ImageDraw.Draw(img, "RGBA")
    window = resampler.window
    r0, c0 = window.r0, window.c0
    ppc, unit = geometry.px_per_cell, geometry.sym * geometry.SS
    kinds = list(getattr(settle, "wall_class", None) or [])
    for index, points in enumerate(walls):
        kind = wall_kind(kinds[index] if index < len(kinds) else None)
        for run in wall_segments(points):
            pieces, current, previous = [], [], None
            for lon, lat in run:
                # Counted on past the date line on a sheet that crosses it.
                col = window.col((lon + 180.0) / 360.0 * grid.w - 0.5)
                row = (90.0 - lat) / 180.0 * grid.h - 0.5
                if previous is not None and abs(col - previous) > grid.w / 2:
                    pieces.append(current)
                    current = []
                current.append(((col - c0 + 0.5) * ppc, (row - r0 + 0.5) * ppc))
                previous = col
            pieces.append(current)
            for pts in pieces:
                if len(pts) >= 2:
                    pil_wall(d, pts, kind, unit)


# ---------------------------------------------------------------------------
# Stage 8 — symbols and settlements
# ---------------------------------------------------------------------------

def stage_symbols(img: Image.Image, fields: PlateFields, geometry: PlateGeometry,
                  resampler: Resampler, cfg: Any, seed: int,
                  rng: np.random.Generator, tec: Any, civ: Any, settle: Any,
                  fantasy: Any, look: Any = None, grid: Any = None, names: Any = None) -> tuple:
    """Stamp every symbol; return the image, a world sheet's town marks and
    the stamps drawn.

    The body is the original drawing code moved verbatim; only the names it
    closed over are bound explicitly at the top.

    ``look`` (world/atlas_plate_edits.py ``PlateLook``) carries the author's
    stamp edits: stamps hidden, moved, resized or swapped, stamps added, and
    the magic areas' stamps left off. With ``grid`` the stamps drawn are
    returned as ``(key, kind, group, x, y, w, h, flags)`` rows in the
    working image's pixels, for the Atlas screen's editor; without, none.
    Every stamp is scattered first and edited after, so an edit never moves
    a stamp the author did not touch.
    """
    from .atlas import (BIOME_NAMES, _library, _mask_edge, _poisson,
                        _ridge_points, _soft, _value_noise)

    crop = resampler.crop
    window = resampler.window
    r0, r1, c0, c1 = window.r0, window.r1, window.c0, window.c1
    Wp, Hp, SS = geometry.Wp, geometry.Hp, geometry.SS
    px_per_cell, mode, sym = geometry.px_per_cell, geometry.mode, geometry.sym
    Ep, Lp, B, FID = fields.Ep, fields.Lp, fields.B, fields.FID
    Cp = np.clip(resampler.up(fields.C), 0, 1)
    RIV, LAKE, PAN = fields.RIV, fields.LAKE, fields.PAN
    d = ImageDraw.Draw(img, "RGBA")

    stamped = mode in ("continent", "region")

    if B.size and 0 <= int(B.min()) and int(B.max()) <= 255:
        Bp = np.asarray(Image.fromarray(B.astype(np.uint8), mode="L")
                        .resize((Wp, Hp), Image.NEAREST), dtype=np.uint8)
    else:
        Bp = np.asarray(Image.fromarray(B.astype(np.int32), mode="I")
                        .resize((Wp, Hp), Image.NEAREST), dtype=np.int32)
    if FID.size and 0 <= int(FID.min()) and int(FID.max()) <= 255:
        FIDp = np.asarray(Image.fromarray(FID.astype(np.uint8), mode="L")
                          .resize((Wp, Hp), Image.NEAREST), dtype=np.uint8)
    else:
        FIDp = np.asarray(Image.fromarray(FID.astype(np.int32), mode="I")
                          .resize((Wp, Hp), Image.NEAREST), dtype=np.int32)
    water_p = np.zeros((Hp, Wp), bool)
    for m in (RIV, LAKE, PAN):
        water_p |= np.asarray(Image.fromarray(m.astype(np.uint8) * 255)
                              .resize((Wp, Hp), Image.NEAREST)) > 127
    free = Lp & ~water_p
    plain = free & (FIDp == 0)
    name_of = {n: i for i, n in enumerate(BIOME_NAMES)}

    def even(weight: float) -> np.ndarray:
        """A uniform scatter weight: the value a plane of float32 ones times
        ``weight`` held at every pixel, without the plane."""
        return np.broadcast_to(np.float32(1.0) * weight, (Hp, Wp))

    lib = _library(seed, cfg.brush_variants)
    stamps = []
    # A continent is read as terrain first. Smaller accents leave room for
    # river networks, settlements and names between the ridges.
    unit = sym * SS * (0.65 if mode == "continent" else 1.0)

    forest_names = ("Boreal forest", "Temperate rainforest",
                    "Temperate broadleaf forest", "Monsoon forest",
                    "Tropical rainforest", "Mangrove coast",
                    "Swamp forest", "Mediterranean woodland")
    forest_ids = [name_of[k] for k in forest_names if k in name_of]

    # ---- forest as a mass, not a tree per cell ------------------------
    # A hand-drawn forest is a filled shape with a decorated edge. Stamping a
    # crown on every cell of the canopy produces wallpaper.
    from .atlas import PLATE_STYLE
    wash_share = float(PLATE_STYLE["forest_wash"])
    if forest_ids and wash_share > 0:
        fmask = Lp & np.isin(Bp, forest_ids) & (FIDp == 0)
        if fmask.any():
            from .atlas import FOREST_WASH
            deep = np.array(FOREST_WASH, np.float32)
            # Smoothed by a fraction of a *cell*, not of the sheet. The mask
            # comes from a nearest-neighbour biome grid, so the thing being
            # hidden is the cell grid itself: keyed to plate width instead, the
            # radius fell below one cell as the plates grew and the wash came
            # out with the staircase edges it exists to conceal.
            body = np.clip(_soft(fmask.astype(np.float32),
                                 max(3.0, ground_px(fields, geometry) * 0.85)), 0, 1)
            stipple = np.clip(_value_noise(rng, (Hp, Wp), max(3.0, Wp / 620.0), 3), -1, 1)
            del fmask
            # Composite each band directly onto ``img`` in place instead of
            # allocating a full RGBA layer array and a second full Pillow image.
            for rows in row_bands(Hp):
                wash = np.zeros((rows.stop - rows.start, Wp, 4), np.float32)
                wash[..., :3] = deep
                wash[..., 3] = np.clip(body[rows] * (0.30 + 0.20 * Cp[rows]) * 255
                                       * (0.75 + 0.35 * stipple[rows]), 0, 150) * wash_share
                band = Image.fromarray(np.clip(wash, 0, 255).astype(np.uint8), "RGBA")
                img.alpha_composite(band, (0, rows.start))
                del wash, band
            del body, stipple
            d = ImageDraw.Draw(img, "RGBA")
            release_freed_blocks()

    if stamped:
        def add(pts: Any, kind: str, args: tuple, size_of: Any,
                jitter: float = 0.26, source: str = "natural") -> None:
            for y, x in pts:
                j = 1.0 + (rng.random() - 0.5) * 2.0 * jitter
                stamps.append((int(y), int(x), kind, args,
                               float(size_of(int(y), int(x))) * j,
                               int(rng.integers(0, 999)), bool(rng.random() < 0.5),
                               None, source))

        desert_ids = {name_of[k] for k in
                      ("Subtropical desert", "Semi-arid scrub", "Cold desert")
                      if k in name_of}

        # --- mountains walk the ridgeline
        # Continent plates want a line of peaks, not a sausage of identical
        # triangles. Wider spacing and one fewer tier leaves the shoulders empty.
        # Peaks close enough to touch along the crest and well apart across it:
        # a range is read as a chain because its symbols overlap into a ridge,
        # not because there are more of them. Spaced at nearly two symbol
        # widths they came out as a field of separate triangles.
        mrange = plain & (Ep > 780.0)
        crest_sep = unit * (1.35 if mode == "continent" else 0.80)
        crest_tiers = (1.0, 0.56) if mode == "continent" else (1.0, 0.66, 0.44)
        crest_px = None
        skeleton_mask = (getattr(tec, "ridge_skeleton_mask", None)
                         if tec is not None else None)
        if skeleton_mask is not None:
            crest_cells = crop(np.asarray(skeleton_mask, dtype=bool))
            crest_p = np.asarray(Image.fromarray(
                crest_cells.astype(np.uint8) * 255).resize(
                    (Wp, Hp), Image.NEAREST)) > 127
            if crest_p.any():
                crest_px = (_soft(crest_p.astype(np.float32),
                                  max(1, int(unit * 0.35))) > 0.02) & mrange
            del crest_p
        peaks = _ridge_points(Ep, mrange, rng, min_sep_px=crest_sep,
                              tiers=crest_tiers,
                              broad_px=max(8, int(unit * 5)),
                              crest=crest_px)
        del mrange, crest_px
        release_freed_blocks()
        cap = 110 if mode == "continent" else 420
        if len(peaks) > cap:
            peaks = peaks[:cap]
        # Each peak's relief is worked out on its own float32 height, the
        # same arithmetic the whole-plane ``np.clip((Ep - 850) / 2500)`` did,
        # without a supersampled plane for a few hundred lookups.
        for y, x, frac in peaks:
            ev = Ep[y, x]
            relief_val = np.clip((ev - 850.0) / 2500.0, 0, 1)
            snow_raw = float(np.clip((ev - 2500.0) / 1800.0, 0, 1))
            snow = 0.0 if snow_raw < 0.18 else (0.6 if snow_raw < 0.62 else 1.0)
            warm = bool(Bp[y, x] in desert_ids)
            stamps.append((y, x, "mountain", (snow, warm),
                           unit * (1.25 + 2.4 * relief_val) * frac
                           * (1.0 + (rng.random() - 0.5) * 0.5),
                           int(rng.integers(0, 999)), bool(rng.random() < 0.5),
                           None, "natural"))

        # --- hills as a foothill belt outside the range, not everywhere
        high = Ep > 1150.0
        near_range = _soft(high.astype(np.float32), max(3.0, unit * 2.2)) > 0.06
        foot = plain & ~high & near_range & (Ep > 220.0)
        add(_poisson(rng, foot, even(0.55), unit * 1.5), "hill", (),
            lambda y, x: unit * 1.35)
        del high, near_range, foot
        release_freed_blocks()

        # --- volcanoes on the actual volcanic field
        if tec is not None:
            from .tectonics import ARC, SUBDUCT
            volc_cell = (np.isin(tec.btype, (ARC, SUBDUCT))
                         | (getattr(tec, "hotspot_mask", None) is not None
                            and tec.hotspot_mask))
            if np.ndim(volc_cell) == 0:
                volc_cell = np.isin(tec.btype, (ARC, SUBDUCT))
            vc = crop(volc_cell)
            vnear = _soft(np.asarray(Image.fromarray((vc * 255).astype(np.uint8))
                                     .resize((Wp, Hp), Image.NEAREST)).astype(np.float32) / 255.0,
                          max(2.0, unit * 1.5)) > 0.05
            vmask = plain & vnear & (Ep > 900.0)
            del vnear
        else:
            vmask = plain & (Ep > 1500.0)
        add(_poisson(rng, vmask, even(0.30), unit * 6.0), "volcano", (),
            lambda y, x: unit * 2.6)
        del vmask
        release_freed_blocks()

        # --- trees: edge row always, interior only at regional scale. Open
        # grassland (temperate, prairie, montane) has no trees to stamp.
        kinds = {
            "Boreal forest": ("conifer", (84, 114, 96), 1.0),
            "Temperate rainforest": ("conifer", (70, 114, 92), 1.0),
            "Temperate broadleaf forest": ("broad", (100, 140, 80), 1.0),
            "Monsoon forest": ("broad", (108, 148, 72), 0.9),
            "Tropical rainforest": ("broad", (76, 126, 70), 1.0),
            "Mangrove coast": ("palm", (90, 126, 88), 0.8),
            "Mediterranean woodland": ("broad", (138, 148, 82), 0.5),
            "Tropical savanna": ("broad", (148, 154, 76), 0.22),
            "Flooded grassland": ("marsh", (114, 160, 128), 0.35),
            "Marsh": ("marsh", (120, 144, 102), 0.8),
            "Swamp forest": ("broad", (84, 122, 92), 0.9),
            "Bog and fen": ("marsh", (138, 126, 112), 0.5),
            "Salt marsh": ("marsh", (132, 156, 136), 0.6),
            "Tundra": ("conifer", (138, 148, 128), 0.25),
        }
        for bname, (kind, col, mult) in kinds.items():
            bi = name_of.get(bname)
            if bi is None:
                continue
            m = plain & (Bp == bi)
            if not m.any():
                continue
            # The biome grid is speckled at pixel resolution, so the boundary
            # of the raw mask is very nearly the whole mask -- which is how the
            # "decorated edge" treatment turned into a carpet of identical
            # conifers across a continent. Closing the mass first gives the
            # forest a real outline to decorate, and leaves the body to the
            # wash underneath.
            solid = _soft(m.astype(np.float32), max(2.0, unit * 0.55)) > 0.42
            edge = _mask_edge(solid, width=max(2, int(unit * 0.6))) & m
            interior = m & ~edge
            add(_poisson(rng, edge, np.clip(0.40 + Cp * mult * 0.5, 0.08, 0.85),
                         unit * (2.0 if mode == "continent" else 1.25)),
                kind, (col,), lambda y, x: unit * (0.95 + 0.55 * Cp[y, x]))
            if mode == "region":
                # Interior stamps are accents on the wash, not a fill. Dense
                # enough to cover the mass and the forest is wallpaper again --
                # which is the thing the edge-row treatment exists to avoid.
                dens = np.clip(0.02 + Cp * 0.11 * mult, 0.015, 0.10)
                add(_poisson(rng, interior, dens, unit * 3.1),
                    kind, (col,), lambda y, x: unit * (0.9 + 0.5 * Cp[y, x]))
            # Each scatter frees masks and point lists of its own sizes,
            # which macOS would otherwise keep resident for the whole stage.
            del m, solid, edge, interior
            release_freed_blocks()
        del Cp

        for bname in ("Subtropical desert", "Semi-arid scrub", "Cold desert"):
            bi = name_of.get(bname)
            if bi is None:
                continue
            # Ergs are patches in the deep desert, not a mound on every arid cell.
            deep = 0.30 if "desert" in bname.lower() else 0.12
            m = plain & (Bp == bi) & (Ep < 900.0)
            # Ergs are fields, not a uniform sprinkle: the sand seas sit in the
            # driest hollows, so the scatter is concentrated by a slow noise
            # field rather than spread evenly over every arid cell. Evenly
            # spread at this size they read as a flock of clouds.
            if m.any():
                erg = _value_noise(rng, (Hp, Wp), max(6.0, Wp / 22.0), 3) > 0.25
                add(_poisson(rng, m & erg, even(deep), unit * 3.0), "dune", (),
                    lambda y, x: unit * 1.55)
                del erg
            del m
            release_freed_blocks()

        for bname in ("Ice cap", "Polar desert"):
            bi = name_of.get(bname)
            if bi is None:
                continue
            m = Lp & (Bp == bi) & (FIDp == 0)
            if m.any():
                add(_poisson(rng, m, even(0.4), unit * 1.7), "ice_floe", (),
                    lambda y, x: unit * 1.4)
            del m
            release_freed_blocks()

        # --- fantasy stamps
        from .fantasy import FANTASY_INDEX as _FI
        fantasy_syms = [
            ("fungal",     0.75, "mushroom",  ((196, 104, 188),), 1.00),
            ("blightland", 1.05, "deadtree",  ((74, 64, 68),),    1.10),
            ("ashland",    1.30, "deadtree",  ((92, 88, 86),),    1.05),
            ("glasswaste", 0.95, "crystal",   ((206, 214, 236),), 1.05),
            ("feywood",    0.78, "conifer",   ((158, 208, 196),), 1.00),
            ("frostbound", 1.10, "ice_spire", (),                 1.10),
            ("firelands",  1.40, "lava",      (),                 1.60),
            ("skyland",    1.90, "floating",  ((128, 158, 116),), 1.90),
            ("maelstrom",  2.60, "whirl",     (),                 2.60),
            ("sunken",     1.55, "ruin",      (),                 1.40),
        ]
        FINp = np.clip(resampler.up(fields.FIN), 0, 1)
        for key, spacing_mul, kind, args, size_mul in fantasy_syms:
            fid = _FI.get(key)
            if fid is None:
                continue
            m = (FIDp == fid)
            if key not in ("maelstrom", "sunken"):
                m = m & ~water_p
            if not m.any():
                continue
            add(_poisson(rng, m, np.clip(FINp * 1.3, 0.2, 0.9), unit * spacing_mul),
                kind, args, lambda y, x, sm=size_mul: unit * sm, source="magic")
            del m
            release_freed_blocks()
        del FINp

    # ---- settlements: dots at world scale, buildings closer in --------
    # Four symbols, not one: seat of a realm, city, town, and the two that say
    # something a dot cannot -- a port is where you can land, a fortress is
    # where the road cannot go round. The third tier only exists on the
    # close-in plates; on a world sheet it would be a rash of specks.
    town_marks = []
    if civ is not None:
        # Each with its id (``cities:C1``), which an author's stamp edit is
        # keyed by and follows through a rebuild.
        from .nations import civilisation_places, settlement_roles
        roles = settlement_roles(names or {})
        tiers = {"Capital": 3, "City": 2, "Town": 1}
        for key, rec in civilisation_places(civ):
            default = {"C": "Capital", "s": "City", "t": "Town"}[key[0]]
            tier = tiers[roles.get(key, default)]
            if tier == 1 and not stamped:
                continue
            ref = f"cities:{key}"
            if not window.contains(rec["row"], rec["col"]):
                continue
            # On its river's bank or its shore inside the cell (world/settlement_site.py).
            from .settlement_site import site_cell
            ry, rx = site_cell(rec)
            X = (window.col(rec["col"]) + rx - rec["col"] - c0 + 0.5) * px_per_cell
            Y = (ry - r0 + 0.5) * px_per_cell
            town_marks.append((X, Y, tier, rec))
            if stamped:
                kind = "port" if rec.get("port") else "city"
                stamps.append((int(Y), int(X), kind, (tier,),
                               unit * (3.4 if tier >= 3 else 2.6 if tier == 2 else 1.9),
                               int(rng.integers(0, 999)), False, ref, "settlement"))

    if stamped and settle is not None:
        for f in getattr(settle, "forts", []) or []:
            if not window.contains(f["row"], f["col"]):
                continue
            stamps.append((int((f["row"] - r0 + 0.5) * px_per_cell),
                           int((window.col(f["col"]) - c0 + 0.5) * px_per_cell),
                           "fort", (), unit * 2.4,
                           int(rng.integers(0, 999)), False, None, "settlement"))

    # ---- the author's stamp edits ---------------------------------------
    stamps.sort(key=lambda t: t[0])
    missing: list = []
    if stamped and grid is not None:
        stamps, missing = _edited_stamps(stamps, look, window, px_per_cell, Wp, Hp, unit,
                                         grid, civ)
    else:
        stamps = [stamp[:7] + (None, "") for stamp in stamps
                  if look is None or look.shows("magic") or stamp[8] != "magic"]

    # ---- the look's share of each stamp group ---------------------------
    # A sparser look keeps a share of the scatter, picked by each stamp's
    # own variant so the same stamps stay at every redraw; a stamp the
    # author edited or added is always kept.
    from .atlas_plate_edits import KIND_GROUP
    shares = PLATE_STYLE["stamps"]
    if shares:
        stamps = [stamp for stamp in stamps
                  if stamp[8] or (stamp[5] % 1000) < 1000 * shares.get(KIND_GROUP.get(stamp[2]), 1.0)]

    # ---- one sorted paste sweep ---------------------------------------
    drawn: list = []
    from .atlas import toned_stamp
    toned: dict = {}
    for y, x, kind, args, size, variant, flip, key, flags in stamps:
        spr = lib.get(kind, *args, size=size, variant=variant, flip=flip)
        if spr is None:
            continue
        # The look's own inks, once per sprite: a plate stamps the same
        # few dozen sprites many times over.
        sprite_key = (kind, tuple(args), size, variant, flip)
        if sprite_key not in toned:
            toned[sprite_key] = toned_stamp(spr, KIND_GROUP.get(kind))
        spr = toned[sprite_key]
        img.paste(spr, (int(x - spr.width * 0.5), int(y - spr.height * 0.86)), spr)
        if key is not None:
            drawn.append((key, kind, KIND_GROUP.get(kind, "landmark"), x, y,
                          spr.width, spr.height, flags))

    d = ImageDraw.Draw(img, "RGBA")

    if not stamped:
        # World plate: cities are dots with a ring, the way an atlas marks them.
        from .atlas import LETTERING
        mark, halo = LETTERING["mark"], LETTERING["mark_halo"]
        for X, Y, tier, rec in town_marks:
            r = SS * (3.4 if tier >= 3 else 2.2)
            d.ellipse([X - r * 1.9, Y - r * 1.9, X + r * 1.9, Y + r * 1.9],
                      fill=(*halo, 210))
            d.ellipse([X - r, Y - r, X + r, Y + r], fill=(*mark, 255))
            if tier >= 3:
                d.ellipse([X - r * 2.6, Y - r * 2.6, X + r * 2.6, Y + r * 2.6],
                          outline=(*mark, 220), width=max(1, int(SS * 1.4)))

    return img, town_marks, {"rows": drawn, "missing": missing}


def _edited_stamps(stamps: list, look: Any, window: PlateWindow, px_per_cell: float,
                   Wp: int, Hp: int, unit: float, grid: Any, civ: Any) -> list:
    """The scattered stamps with the author's edits (world/atlas_plate_edits.py),
    each with its key and whether it was edited or added, and the keys of
    the edits that found no stamp."""
    from .atlas_plate_edits import PlateLook, apply_stamps, city_place

    look = look if look is not None else PlateLook()
    r0, c0 = window.r0, window.c0

    def to_ground(y: float, x: float) -> tuple:
        lat = 90.0 - (y / px_per_cell + r0) * 180.0 / grid.h
        lon = -180.0 + (x / px_per_cell + c0) * 360.0 / grid.w
        return lat, lon

    def to_px(lat: float, lon: float) -> Any:
        col = ((float(lon) + 180.0) % 360.0) / 360.0 * grid.w
        if window.wraps and col < c0:
            col += grid.w
        x = (col - c0) * px_per_cell
        y = ((90.0 - float(lat)) / 180.0 * grid.h - r0) * px_per_cell
        if not (0 <= x < Wp and 0 <= y < Hp):
            return None
        return y, x

    from .settlement_site import site_cell
    places = {}
    for stamp in look.added:
        place = city_place(civ, stamp.get("ref") or "")
        if place is not None:
            # Where its stamp stands, on its bank or shore inside its cell.
            row, col = site_cell(place)
            places[stamp["ref"]] = (90.0 - (float(row) + 0.5) * 180.0 / grid.h,
                                    -180.0 + (float(col) + 0.5) * 360.0 / grid.w)
    return apply_stamps(stamps, look, to_ground=to_ground, to_px=to_px,
                        unit=unit, places=places)


# ---------------------------------------------------------------------------
# Stage 9 — leylines
# ---------------------------------------------------------------------------

def stage_leylines(img: Image.Image, geometry: PlateGeometry,
                   resampler: Resampler, cfg: Any, grid: Any,
                   fantasy: Any) -> None:
    if not (fantasy is not None and cfg.draw_leylines and geometry.mode == 'region'):
        return
    d = ImageDraw.Draw(img, "RGBA")
    window = resampler.window
    r0, r1, c0, c1 = window.r0, window.r1, window.c0, window.c1
    ncol = window.ncol
    px_per_cell, sym, SS = geometry.px_per_cell, geometry.sym, geometry.SS
    for line in getattr(fantasy, "leylines", []):
        runs, pts, prev_x = [], [], None
        for lat, lon in line:
            x = window.col((lon + 180) / 360 * grid.w)
            y = (90 - lat) / 180 * grid.h
            if not (c0 <= x < c1 and r0 <= y < r1):
                if pts:
                    runs.append(pts)
                    pts = []
                prev_x = None
                continue
            if prev_x is not None and abs(x - prev_x) > ncol / 2:
                runs.append(pts)
                pts = []
            prev_x = x
            pts.append(((x - c0) * px_per_cell, (y - r0) * px_per_cell))
        if pts:
            runs.append(pts)
        for pts in runs:
            if len(pts) <= 2:
                continue
            d.line(pts, fill=(150, 120, 210, 90), width=max(2, int(sym * SS * 0.10)))
            d.line(pts, fill=(220, 200, 255, 120), width=max(1, int(sym * SS * 0.035)))


# ---------------------------------------------------------------------------
# Stage 10 — the plate's own region, marked off from its neighbours
# ---------------------------------------------------------------------------

#: The sheet's paper, which the land outside the subject is quieted toward.
SUBJECT_PAPER = (238, 228, 202)
SUBJECT_RIBBON = (176, 64, 52)
SUBJECT_LINE = (92, 34, 30)


def stage_subject(img: Image.Image, fields: PlateFields, geometry: PlateGeometry,
                  window: PlateWindow, cfg: Any, subject: np.ndarray) -> Image.Image:
    """Draw the border of the region a plate is about, and quiet the rest.

    A regional plate framed on a realm shows its neighbours too, and with
    every realm washed and bordered alike a reader could not tell which of
    them the plate is about. The subject keeps its full colour and gets a
    solid border with a tinted ribbon along its inner edge, as a printed
    atlas marks the country of the page; the land beyond it is faded toward
    the paper. The sea is left alone, so a coast still reads as a coast.

    Drawn on the delivered image after the downsample, so the line is one
    crisp stroke at the sheet's own resolution, and before the names, which
    stay legible on both sides of it. ``subject`` is a grid mask of the land
    the plate is about (:func:`world.plates.subject_mask`).
    """
    from .atlas import _soft

    W, H = geometry.W, geometry.H
    S = window.crop(np.asarray(subject, dtype=bool)).astype(np.float32)
    if not S.any():
        return img
    final = Resampler(window, W, H)
    px_per_cell = W / max(1, window.ncol)
    # Smoothed at the scale the realm solve resolves, as the realm washes are
    # (stage_realms), so this border lies on the frontier they paint.
    r = max(1.0, px_per_cell * max(1, int(cfg.road_coarsen)) * 0.55)
    # The subject's share of the land nearby. Sea counts for neither side, so
    # a narrow peninsula of the subject is wholly inside it and a coast is not
    # a border.
    v = _soft(final.up(S, Image.BILINEAR), r) / np.maximum(
        _soft(final.up(fields.L.astype(np.float32), Image.BILINEAR), r), 1e-3)
    np.clip(v, 0.0, 1.0, out=v)
    land = np.asarray(Image.fromarray(fields.Lp.view(np.uint8)).point(lambda p: p * 255)
                      .resize((W, H), Image.BOX), dtype=np.float32) / 255.0

    gy, gx = np.gradient(v)
    # Signed distance to the border in delivered pixels, positive inside.
    grad = np.hypot(gx, gy, out=gx)
    del gy
    dist = v - 0.5
    dist /= np.maximum(grad, 1e-6, out=grad)
    del grad, gx

    out = np.array(img.convert("RGB"))
    paper = np.array(SUBJECT_PAPER, np.float32)
    ribbon_ink = np.array(SUBJECT_RIBBON, np.float32)
    line_ink = np.array(SUBJECT_LINE, np.float32)
    ribbon_w = max(4.0, W / 150.0)
    half = max(1.2, W / 1100.0)
    # A band of rows at a time: the delivered sheet of a whole realm can be
    # tens of megapixels, and the blend's temporaries are per pixel.
    for y0 in range(0, H, 256):
        rows = slice(y0, min(H, y0 + 256))
        arr = out[rows].astype(np.float32)
        ground, d = land[rows], dist[rows]
        # Beyond the border: toward the paper and away from full colour.
        quiet = (np.clip(1.0 - 2.0 * v[rows], 0.0, 1.0) * ground * 0.7)[..., None]
        lum = (arr @ np.array([0.299, 0.587, 0.114], np.float32))[..., None]
        arr += (lum * 0.3 + paper * 0.7 - arr) * quiet
        # Inside it: a tinted ribbon along the border, as a printed atlas
        # edges the country of the page.
        ribbon = (np.clip(1.0 - d / ribbon_w, 0.0, 1.0) * (d > 0) * ground * 0.5)[..., None]
        arr += (ribbon_ink - arr) * ribbon
        # And the border itself, one solid stroke.
        line = (np.clip(half + 0.5 - np.abs(d), 0.0, 1.0) * ground * 0.92)[..., None]
        arr += (line_ink - arr) * line
        out[rows] = np.clip(arr + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGB")
