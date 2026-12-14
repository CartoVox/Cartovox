"""
Seven cartographers, one world.

The point of this module is *not* six filters over one drawing. Each of these
is a different tradition with its own decisions about what a map is for:

1. **Tolkien sepia** — ink on parchment. Almost no colour. Relief is drawn, not
   shaded: profile carets along the crest of a range, tufts where the canopy
   closes, nothing anywhere else. Emptiness is the point.
2. **Antique nautical** — a working sea chart. The sea is the subject: rhumb
   webs, wind roses, soundings, hachured shores. The land is a blank silhouette
   because a pilot does not care what is inland.
3. **Modern atlas** — hypsometric tint, multidirectional relief, graticule,
   legend. Everything measured, nothing evocative.
4. **Clean base** — an intentionally empty working map: white land, blue
   water, and black outer coasts. No internal lines, labels, or decoration.
5. **Realm territories** — simulated polities grown from hearths and secondary
   seats by travel cost, with unclaimed wilderness left neutral.
6. **Black & white** — clean printable ink. White paper, black coast and type,
   sparse grey hachures, profile peaks, rivers, and forest marks.
7. **Grimdark** — ash and slate. Land is charcoal, snow is bone, and the
   crimson is spent only on dangerous ground and supernatural scars—not
   political boundaries.

They share one skeleton (`_Sheet`), which computes the handful of fields all
six need — a smooth land ramp, a signed distance to the shore in pixels, a
hillshade, the river network. Everything above that is each style's own.

A signed distance is what makes a coastline drawable rather than thresholded: a
line specified in pixels then holds its weight at any output size, and offshore
hachures can be laid at fixed spacings instead of by repeated dilation.
"""

import hashlib
import json
import math
import os
import threading
import tempfile
from collections import deque
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw, PngImagePlugin

from .glyph_fallback import draw_text as draw_fallback_text

from .sphere import Grid
from .windows_safe import replace_file


# ---------------------------------------------------------------------------
# Shared skeleton
# ---------------------------------------------------------------------------

def _font(size, style="body"):
    """Deferred to the atlas so all of the map output uses one type stack."""
    from .atlas import _font as atlas_font
    return atlas_font(size, style)


def _blur(a, r):
    """Separable box blur on a float array (Pillow's blur rejects mode 'F')."""
    k = max(1, int(round(r)))
    out = np.asarray(a, np.float32)
    win = 2 * k + 1
    for _ in range(2):
        pad = np.pad(out, ((k, k), (0, 0)), mode="edge")
        c = np.vstack([np.zeros((1, out.shape[1]), np.float32), np.cumsum(pad, axis=0)])
        out = (c[win:, :] - c[:-win, :]) / win
        pad = np.pad(out, ((0, 0), (k, k)), mode="edge")
        c = np.hstack([np.zeros((out.shape[0], 1), np.float32), np.cumsum(pad, axis=1)])
        out = (c[:, win:] - c[:, :-win]) / win
    return out


def _hash01(ix, iy, salt):
    """A uniform number in [0, 1) for each integer position and salt: the
    same wherever it is asked for, so a window's marks and grain are fixed
    by their place on the world."""
    x = np.asarray(ix, dtype=np.int64).astype(np.uint64)
    y = np.asarray(iy, dtype=np.int64).astype(np.uint64)
    h = (x * np.uint64(0x9E3779B97F4A7C15)) ^ (y * np.uint64(0xC2B2AE3D27D4EB4F)) \
        ^ np.uint64((int(salt) * 0x165667B19E3779F9) % (1 << 64))
    h = h ^ (h >> np.uint64(33))
    h = h * np.uint64(0xFF51AFD7ED558CCD)
    h = h ^ (h >> np.uint64(33))
    h = h * np.uint64(0xC4CEB9FE1A85EC53)
    h = h ^ (h >> np.uint64(33))
    return (h >> np.uint64(11)).astype(np.float64) / float(1 << 53)


#: A window's tree tufts lie one to a lattice cell this many times their
#: spacing across: sparse, as the sheet's capped scatter leaves a forest.
ANCHORED_TUFT_CELL = 1.5


def _ramp(stops, arr):
    vals = np.array([s[0] for s in stops], np.float32)
    cols = np.array([s[1] for s in stops], np.float32)
    out = np.empty(arr.shape + (3,), np.float32)
    for c in range(3):
        out[..., c] = np.interp(arr, vals, cols[:, c])
    return out


def _hillshade(grid: Grid, elev, vert_exag=4.5, az_deg=315.0, alt_deg=42.0):
    dzdx = (np.roll(elev, -1, 1) - np.roll(elev, 1, 1)) / (2 * grid.dlon_km * 1000.0)
    dzdy = (grid.roll_y(elev, -1) - grid.roll_y(elev, 1)) / (2 * grid.dlat_km * 1000.0)
    dzdx = dzdx * vert_exag
    dzdy = dzdy * vert_exag
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    az = np.deg2rad(360.0 - az_deg + 90.0)
    alt = np.deg2rad(alt_deg)
    sh = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    return np.clip(sh, 0.0, 1.0)


class PreparedStyleFields:
    """One batch's immutable geometry, keyed by exact numeric inputs.

    Content keys protect against a caller changing an input in place between
    styles; the fields are read-only. The saved-world drawing keeps the last
    one (``_LAST_SHEET``).
    Random generators and label placement remain private to each drawing.
    """
    def __init__(self):
        self.key = None
        self.fields = {}

    def signature(self, grid, elev, land, hydro, width):
        digest = hashlib.sha256()
        digest.update(repr((width, grid.dlat_km)).encode())
        for value in (elev, land, grid.dlon_km,
                      getattr(hydro, "is_river", np.zeros_like(land)),
                      getattr(hydro, "lake", np.zeros_like(land))):
            array = np.ascontiguousarray(value)
            digest.update(repr((array.shape, array.dtype.str)).encode())
            digest.update(memoryview(array).cast('B'))
        return digest.digest()


#: The shared fields of the last style a saved world was drawn in, as one
#: (key, fields) pair (draw_saved_derived_style). A world's styles are
#: drawn on first use one at a time, as an author picks them, and each drew
#: the same shoreline distances and hillshades again. Only the sheet's own
#: width is kept, about 30 MB; a denser drawing keeps nothing.
_LAST_SHEET: list = [None]
_LAST_SHEET_MAX_WIDTH = 1440
#: Pixels a saved cell is drawn with from which a sheet's rivers have their
#: corners cut (``_cut_corners``): past every sheet a world keeps (eight at
#: a Quick world's densest), only a window drawn for the zoomed World map.
SMOOTH_RIVER_CELL_PX = 12


def _cut_corners(points, widths, rounds=3):
    """A polyline with its corners cut ``rounds`` times (Chaikin), its ends
    kept, and its widths carried along."""
    pts = np.asarray(points, dtype=float)
    wid = np.asarray(widths, dtype=float)
    for _ in range(rounds):
        if len(pts) < 3:
            break
        a, b = pts[:-1], pts[1:]
        wa, wb = wid[:-1], wid[1:]
        middle = np.empty((2 * len(a), 2))
        middle[0::2] = 0.75 * a + 0.25 * b
        middle[1::2] = 0.25 * a + 0.75 * b
        between = np.empty(2 * len(a))
        between[0::2] = 0.75 * wa + 0.25 * wb
        between[1::2] = 0.25 * wa + 0.75 * wb
        pts = np.vstack((pts[:1], middle, pts[-1:]))
        wid = np.concatenate((wid[:1], between, wid[-1:]))
    return [tuple(point) for point in pts], list(wid)


#: The most pixels a cell the styles' light is taken at (``_Sheet._fine_light``);
#: drawn wider, it is read up from there, as fine as the eye needs and a
#: quarter of the work of a 6,000 pixel window at its own pixels.
FINE_LIGHT_MAX_PPC = 12.0


class _Sheet:
    """The fields every style needs, computed once at output resolution."""

    def __init__(self, grid, elev, land, hydro, width_px, biome_id=None,
                 canopy=None, prepared=None, anchor=None):
        self.grid = grid
        self.rng = np.random.default_rng(20240818)
        # A window of the world drawn on its own (draw_style_window): where
        # its first pixel lies on the world drawn at its density, so its
        # marks, grain and roses are placed by the world's position and the
        # window beside it places the same ones (_WindowAnchor).
        self.anchor = anchor
        h, w = elev.shape
        self.W = int(width_px)
        self.H = int(width_px * h / w)
        self.ppc = self.W / w                      # output pixels per grid cell
        self.land_cells = land
        self.elev_cells = elev

        def up(a, mode=Image.BICUBIC):
            return np.asarray(Image.fromarray(np.asarray(a, np.float32), mode="F")
                              .resize((self.W, self.H), mode), np.float32)

        self.up = up
        self.hydro = hydro
        self.biome = biome_id
        self.canopy = canopy
        key = prepared.signature(grid, elev, land, hydro, self.W) if prepared is not None else None
        if prepared is not None and prepared.key == key:
            self.__dict__.update(prepared.fields)
            return
        self.elev = up(elev)

        # The shore as the World map draws it (world/coastline.py): where
        # the land's smoothed sign crosses zero, read along a seeded fractal
        # edge laid on the world's cells. A cell's centre keeps its own side,
        # so the coast is a pen's line that never contradicts the cells.
        lc = np.asarray(land, bool)
        sign = self.shore_sign(lc)
        gy, gx = np.gradient(sign)
        # Signed distance to the shore near it, in output pixels.
        near = sign / np.maximum(np.hypot(gx, gy), 1e-4)
        self.lf = np.clip(0.5 + near, 0.0, 1.0).astype(np.float32)
        self.mask = sign > 0

        # Signed distance to the shore, in output pixels, positive on land:
        # the sub-pixel reading beside the line, each side's distance to
        # the other's nearest pixel beyond it.
        import cv2
        inside = cv2.distanceTransform(self.mask.astype(np.uint8), cv2.DIST_L2,
                                       cv2.DIST_MASK_PRECISE)
        outside = cv2.distanceTransform((~self.mask).astype(np.uint8), cv2.DIST_L2,
                                        cv2.DIST_MASK_PRECISE)
        far = np.where(self.mask, inside - 0.5, 0.5 - outside)
        near = np.where(np.isfinite(near), near, far)
        self.sd = np.where(np.abs(far) < 1.5, np.clip(near, -1.5, 1.5), far).astype(np.float32)

        # The map's one light (world/relief_light.py): four suns, the sky's
        # openness and the valley floors.
        from . import relief_light
        wrap = anchor is None
        # The land's own heights: lit with the sea floor, every coast was a
        # cliff into it and shaded as one.
        ground = np.maximum(np.asarray(elev, dtype=np.float32), 0.0)
        terms = relief_light.cell_terms(ground, lc, grid.dlon_km, grid.dlat_km, wrap=wrap)
        east, south = relief_light.slopes(ground, grid.dlon_km, grid.dlat_km, wrap=wrap)
        self.hill = up(relief_light.shaded(relief_light.hillshade(east, south),
                                           terms["ambient"], terms["valley"]))
        self.hill2 = up(relief_light.shaded(
            _hillshade(grid, ground, vert_exag=6.0, az_deg=225.0), terms["ambient"]))
        # Drawn a cell over a few pixels (a window zoomed in), the light is
        # taken again at the pixels from relief finer than a cell
        # (world/relief_detail.py): read up from the cells, a range was a
        # soft blur at 4x.
        fine = self._fine_light(ground, terms, grid)
        if fine is not None:
            self.hill, self.hill2, heights = fine
            # The land's colour follows the same finer relief, so a tint by
            # height is not a smooth swell under a textured light.
            self.elev = np.where(self.elev > 0.0, np.maximum(heights, 0.0), self.elev).astype(np.float32)
        self.river = up(getattr(hydro, "is_river", np.zeros_like(land)).astype(np.float32),
                        Image.BILINEAR)
        self.lake = up(getattr(hydro, "lake", np.zeros_like(land)).astype(np.float32),
                       Image.BILINEAR)
        self.hydro = hydro
        self.biome = biome_id
        self.canopy = canopy
        if prepared is not None:
            fields = {name: getattr(self, name) for name in
                      ("elev", "lf", "mask", "sd", "hill", "hill2", "river", "lake")}
            for value in fields.values():
                value.flags.writeable = False
            prepared.key, prepared.fields = key, fields

    def _fine_light(self, ground, terms, grid):
        """``hill``, ``hill2`` and the land's heights at the sheet's own
        pixels (taken at most FINE_LIGHT_MAX_PPC a cell, read up from
        there): the cells' heights with relief finer than a cell, held within
        the saved heights round each point, and lit there; None when the
        sheet is drawn too small for it."""
        from . import relief_detail, relief_light
        h, w = ground.shape
        ppc = min(float(self.ppc), FINE_LIGHT_MAX_PPC)
        if not relief_detail.shows(ppc):
            return None
        wrap = self.anchor is None
        fw, fh = max(1, int(round(w * ppc))), max(1, int(round(h * ppc)))

        def at(a, mode=Image.BICUBIC, size=(fw, fh)):
            return np.asarray(Image.fromarray(np.asarray(a, np.float32), mode="F")
                              .resize(size, mode), np.float32)
        if self.anchor is None:
            left = top = 0
            columns = w
        else:
            left = self.anchor.x0 // self.anchor.cell_px
            top = self.anchor.y0 // self.anchor.cell_px
            columns = self.anchor.world_w // self.anchor.cell_px
        low, high = relief_detail.envelope(ground, wrap=wrap)
        gx = (np.arange(fw) + 0.5) * (w / fw) - 0.5 + left
        gy = (np.arange(fh) + 0.5) * (h / fh) - 0.5 + top
        noise = relief_detail.detail(*np.meshgrid(gx, gy), columns, ppc)
        z = relief_detail.add(at(ground), noise, at(low, Image.BILINEAR),
                              at(high, Image.BILINEAR), relief_detail.LAND_SHARE)
        # Each fine row's cell size, its cell row's.
        dlon = np.asarray(grid.dlon_km, dtype=np.float64)
        dlon = dlon.reshape(-1) if dlon.ndim < 2 else dlon[:, 0]
        if dlon.size == 1:
            dlon = np.full(h, float(dlon[0]))
        row = np.clip(((np.arange(fh) + 0.5) * h / fh).astype(int), 0, h - 1)
        km_x = dlon[row] * (w / fw)
        km_y = float(np.mean(grid.dlat_km)) * (h / fh)
        east, south = relief_light.slopes(z, km_x, km_y, wrap=wrap)
        ambient, valley = at(terms["ambient"]), at(terms["valley"])
        hill = relief_light.shaded(relief_light.hillshade(east, south), ambient, valley)
        fine_grid = SimpleNamespace(
            dlon_km=km_x[:, None], dlat_km=km_y,
            roll_y=lambda field, shift: np.concatenate([field[:1], field[:-1]], axis=0)
            if shift > 0 else np.concatenate([field[1:], field[-1:]], axis=0))
        hill2 = relief_light.shaded(_hillshade(fine_grid, z, vert_exag=6.0, az_deg=225.0),
                                    ambient)
        if (fw, fh) != (self.W, self.H):
            hill, hill2, z = (at(a, size=(self.W, self.H)) for a in (hill, hill2, z))
        return hill.astype(np.float32), hill2.astype(np.float32), z.astype(np.float32)

    def shore_sign(self, land):
        """The coast's sign (world/coastline.py ``sign_field``) at the
        sheet's pixels, read along the world's fractal edge."""
        from . import coastline
        h, w = land.shape
        wrap = self.anchor is None
        field = coastline.sign_field(land, wrap=wrap)
        # Each pixel's centre in cells, a cell's centre at a whole number,
        # and the window's first cell's place on the world.
        if self.anchor is None:
            left = top = 0
            columns = w
        else:
            left = self.anchor.x0 // self.anchor.cell_px
            top = self.anchor.y0 // self.anchor.cell_px
            columns = self.anchor.world_w // self.anchor.cell_px
        sign = np.array(self.up(field))
        # Only within two cells of a cell of the other side can the edge
        # move the line; elsewhere the plain reading stands.
        import cv2
        kernel = np.ones((5, 5), np.uint8)
        pad = 2 if wrap else 0
        cells = np.pad(land, ((0, 0), (pad, pad)), mode="wrap") if pad else land
        near = (cv2.dilate(cells.astype(np.uint8), kernel)
                & cv2.dilate((~cells).astype(np.uint8), kernel))
        near = near[:, pad:pad + w] if pad else near
        band = np.asarray(Image.fromarray(near * 255).resize((self.W, self.H), Image.NEAREST)) > 0
        ys, xs = np.nonzero(band)
        if not len(ys):
            return sign
        gx = (xs + 0.5) * (w / self.W) - 0.5 + left
        gy = (ys + 0.5) * (h / self.H) - 0.5 + top
        warp = coastline.fractal_warp(gx, gy, columns, self.ppc,
                                      salt=coastline.FRACTAL_SALT)
        if warp is None:
            return sign
        sign[ys, xs] = coastline.sample_cubic(field, warp[0] - left, warp[1] - top, wrap=wrap)
        return sign

    # -- drawing helpers ------------------------------------------------

    def band(self, centre, width, feather=1.0):
        """Antialiased alpha for a stroke `centre` pixels from the shoreline."""
        t = np.abs(self.sd - centre)
        return np.clip((width * 0.5 + feather - t) / max(feather, 1e-3), 0, 1)

    def planet_colours(self, img, options):
        from . import planet_palette
        palette = options.get("_palette", planet_palette.EARTH)
        if palette == planet_palette.EARTH:
            return img
        pixels = np.array(img)
        biomes = options.get("_palette_biomes")
        if biomes is not None:
            biomes = self.up(biomes, Image.NEAREST).astype(np.int16)
        planet_palette.paint_ground(pixels[..., :3], palette, self.elev, self.mask,
                                    biome_id=biomes, water=self.lake > .5)
        return Image.fromarray(pixels)

    def tint(self, img, alpha, colour):
        lay = np.zeros((self.H, self.W, 4), np.uint8)
        lay[..., 0], lay[..., 1], lay[..., 2] = colour[:3]
        lay[..., 3] = np.clip(alpha * colour[3], 0, 255).astype(np.uint8)
        return Image.alpha_composite(img, Image.fromarray(lay))

    def coast(self, img, colour, weight=1.6, hachures=0, spacing=4.0,
              hachure_colour=None, fade=0.6, band="fade"):
        """Inked shore, with one coastal band out to sea where ``hachures``
        asks for one: as wide as that many strokes ``spacing`` weights
        apart reached, in ``hachure_colour``. ``band`` "fade" is a wash
        that fades out to sea; "hatch" is engraved diagonal hatching that
        fades the same way. The concentric strokes it replaces drew the
        cells' coast again and again, rings round every island."""
        if hachures:
            col = hachure_colour or colour
            reach = max(3.0, weight * spacing * (hachures + 0.5))
            t = np.clip(-self.sd / reach, 0.0, 1.0)
            # Strongest against the coast, gone at the band's reach.
            alpha = (1.0 - t) ** (1.0 + 2.0 * fade) * (~self.mask)
            if band == "hatch":
                alpha = alpha * self.hatching(max(3.0, weight * 2.6), max(0.8, weight * 0.7))
                img = self.tint(img, alpha, col)
            else:
                img = self.tint(img, alpha * 0.85, col)
        return self.tint(img, self.band(0.0, weight, feather=0.8), colour)

    def sea_depth(self):
        """The depth a sea pixel is coloured as: the floor softened over a
        cell, so a shelf's edge is no staircase of pale squares, and the
        shelf drawn as a chart draws it, one tone to a crisp edge at its
        isobath (the World map's own, world/map_tiles.py ``_sea_tone``),
        stepping down there (map_appearance ``shelf_step``). Coloured by the
        softened floor alone, the shelf's edge was a pale haze."""
        from .coastline import _smooth
        from .map_appearance import shelf_step
        from .map_tiles import _sea_tone
        floor = np.minimum(np.asarray(self.elev_cells, dtype=np.float32), 0.0)
        drawn = self.up(_smooth(floor, 0.8, self.anchor is None))
        return shelf_step(_sea_tone(drawn, drawn, "glow"))

    def shadow(self, gain=1.0):
        """How shaded each pixel is by the map's light, 0 lit or flat to 1:
        for the styles that draw relief as ink rather than as a tint."""
        from .relief_light import flat_light
        return np.clip((flat_light() - self.hill) * gain, 0.0, 1.0)

    def hatching(self, period, width):
        """Anti-aliased diagonal lines ``period`` pixels apart, laid on the
        world (``sheet_grid``), so a window hatches as the sheet does."""
        yy, xx, _h, _w = self.sheet_grid()
        along = (xx + yy) / (period * math.sqrt(2.0))
        distance = np.abs(along - np.round(along)) * period
        return np.clip(width * 0.5 + 0.5 - distance, 0.0, 1.0)

    def rivers(self, img, colour, weight=1.0, threshold=0.28):
        a = np.clip((self.river - threshold) * 3.0, 0, 1) * self.mask
        return self.tint(img, a ** (1.0 / max(weight, 0.2)), colour)

    def river_lines(self, img, colour, top=44, thin=1.0, fat=3.4):
        """
        The main stems only, drawn as tapered polylines.

        A hand-drawn map does not show the whole dendritic network -- at world
        scale that is a texture, and it turns a parchment sheet into a dark
        smear. It shows the rivers a traveller would name, thickening toward
        the sea.
        """
        rivers = sorted(getattr(self.hydro, "rivers", []),
                        key=lambda r: -r["drainage_km2"])[:top]
        if not rivers and getattr(self.hydro, "traced", False):
            # A window none of the world's largest rivers crosses: it has
            # none to draw. The mask below drew every river cell in it as a
            # fat worm of water at 4x.
            return img
        if not rivers:
            # Saved raw worlds retain the river mask even when their traced
            # polyline catalogue predates this style. Use that measured mask
            # for lazy derived renders instead of dropping rivers altogether.
            return self.rivers(img, colour, weight=max(0.8, fat / 2.0),
                               threshold=0.18)
        drain = getattr(self.hydro, "drainage_km2", None)
        # Built ground a river runs under in culverts: the pen lifts there.
        culvert = getattr(self.hydro, "channel_exclusion_mask", None)
        culvert = (None if culvert is None
                   else np.asarray(culvert, dtype=bool).reshape(-1))
        gw = self.grid.w
        lay = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay, "RGBA")
        from .atlas import _meander
        for riv in rivers:
            phase = float((int(riv.get("mouth", 0)) % 977) * 0.0643)
            runs, pts, wid = [], [], []
            for fi in riv["path"]:
                if culvert is not None and culvert[int(fi)]:
                    if pts:
                        runs.append((pts, wid))
                    pts, wid = [], []
                    continue
                ry, rx = divmod(int(fi), gw)
                pts.append(((rx + 0.5) * self.ppc, (ry + 0.5) * self.ppc))
                lv = (np.log10(max(float(drain[ry, rx]), 1.0)) - 3.9
                      if drain is not None else 1.0)
                wid.append(float(np.clip(thin + lv * (fat - thin) / 3.0, thin, fat)))
            if pts:
                runs.append((pts, wid))
            for pts, wid in runs:
                if len(pts) < 2:
                    continue
                if self.ppc >= SMOOTH_RIVER_CELL_PX:
                    # Drawn this large (a window of the sheet on the World
                    # map zoomed in), a course from cell centre to cell
                    # centre is a zigzag: its corners are cut first.
                    pts, wid = _cut_corners(pts, wid)
                pts = _meander(pts, self.ppc * 0.38, self.ppc * 3.1, phase)
                for i in range(len(pts) - 1):
                    # Longitude wraps; a segment that jumps the seam would be
                    # drawn straight across the whole sheet.
                    if abs(pts[i][0] - pts[i + 1][0]) > self.W * 0.5:
                        continue
                    d.line([pts[i], pts[i + 1]], fill=colour,
                           width=int(round((wid[i] + wid[i + 1]) * 0.5)))
        return Image.alpha_composite(img, lay)

    def ridge_marks(self, threshold_m=1500.0, spacing_px=13.0, cap=2600):
        """
        Points along the crests of the high ground, for styles that *draw*
        relief instead of shading it.

        Ridgeness is elevation above its own local mean, which is positive
        exactly on a crest; greedy selection in descending order with a spacing
        rule then walks the crest instead of filling the massif.
        """
        m = self.mask & (self.elev > threshold_m)
        if not m.any():
            return np.zeros((0, 3))
        broad = _blur(self.elev, max(4.0, spacing_px * 3.0))
        ridgeness = (self.elev - broad) * m
        if self.anchor is not None:
            return self._anchored_ridge_marks(m, ridgeness, threshold_m, spacing_px)
        thr = float(np.percentile(ridgeness[m], 62))
        cand = m & (ridgeness > thr)
        ys, xs = np.nonzero(cand)
        if not len(ys):
            return np.zeros((0, 3))
        order = np.argsort(-ridgeness[ys, xs])
        ys, xs = ys[order], xs[order]
        step = max(1, len(ys) // 60000)
        # Preserve the original last-300 rule exactly. Nearby candidates
        # need only inspect adjacent spacing-sized buckets, while accepted
        # marks leave the index at the same point they left that scan.
        recent, buckets, out = deque(), {}, []
        s2 = spacing_px * spacing_px
        cell_size = max(1.0, abs(spacing_px))
        for y, x in zip(ys[::step], xs[::step]):
            y, x = int(y), int(x)
            cell = (math.floor(y / cell_size), math.floor(x / cell_size))
            ok = True
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if any((y - ty) ** 2 + (x - tx) ** 2 < s2
                           for ty, tx in buckets.get((cell[0] + dy, cell[1] + dx), ())):
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                point = (y, x)
                buckets.setdefault(cell, set()).add(point)
                recent.append((cell, point))
                if len(recent) > 300:
                    old_cell, old_point = recent.popleft()
                    buckets[old_cell].remove(old_point)
                    if not buckets[old_cell]:
                        del buckets[old_cell]
                out.append((y, x, float(np.clip((self.elev[y, x] - threshold_m)
                                                / 2600.0, 0.15, 1.0))))
                if len(out) >= cap:
                    break
        return np.array(out)

    def canopy_marks(self, spacing_px=16.0, min_canopy=0.45, cap=2400):
        """Blue-noise points in closed canopy, for hand-drawn tree tufts."""
        if self.canopy is None:
            return np.zeros((0, 2))
        c = self.up(self.canopy, Image.BILINEAR)
        m = self.mask & (c > min_canopy) & (self.river < 0.3)
        if self.anchor is not None:
            return self.lattice_points(m, spacing_px * ANCHORED_TUFT_CELL, salt=1)
        ys, xs = np.nonzero(m)
        if not len(ys):
            return np.zeros((0, 2))
        pick = self.rng.permutation(len(ys))[:cap * 14]
        cell = max(1.0, spacing_px / math.sqrt(2))
        gh, gw = int(self.H / cell) + 2, int(self.W / cell) + 2
        grid = -np.ones((gh, gw), np.int32)
        pts = []
        s2 = spacing_px * spacing_px
        for k in pick:
            y, x = int(ys[k]), int(xs[k])
            gy, gx = int(y / cell), int(x / cell)
            ok = True
            for dy in (-2, -1, 0, 1, 2):
                for dx in (-2, -1, 0, 1, 2):
                    ny, nx = gy + dy, gx + dx
                    if 0 <= ny < gh and 0 <= nx < gw and grid[ny, nx] >= 0:
                        py, px = pts[grid[ny, nx]]
                        if (y - py) ** 2 + (x - px) ** 2 < s2:
                            ok = False
                            break
                if not ok:
                    break
            if ok:
                grid[gy, gx] = len(pts)
                pts.append((y, x))
                if len(pts) >= cap:
                    break
        return np.array(pts) if pts else np.zeros((0, 2))

    # -- a window placed by the world's position --------------------------

    def lattice_points(self, mask, cell, salt):
        """One point in each cell of a lattice laid on the world (``cell``
        pixels at this density), jittered by a hash of the cell, kept where
        ``mask`` holds: a window places the points its neighbour does where
        they overlap. Returns (y, x) pixels."""
        a = self.anchor
        cell = max(1.0, float(cell))
        gx = np.arange(math.floor(a.x0 / cell), math.floor((a.x0 + self.W) / cell) + 1)
        gy = np.arange(math.floor(a.y0 / cell), math.floor((a.y0 + self.H) / cell) + 1)
        gx, gy = np.meshgrid(gx, gy)
        # The lattice's columns round the world, so a cell east of the
        # antimeridian hashes as the one it is.
        wrap = max(1, int(round(a.world_w / cell)))
        jx = 0.2 + 0.6 * _hash01(gx % wrap, gy, 2 * salt)
        jy = 0.2 + 0.6 * _hash01(gx % wrap, gy, 2 * salt + 1)
        xs = np.floor((gx + jx) * cell - a.x0).astype(np.int64).ravel()
        ys = np.floor((gy + jy) * cell - a.y0).astype(np.int64).ravel()
        inside = (xs >= 0) & (xs < self.W) & (ys >= 0) & (ys < self.H)
        xs, ys = xs[inside], ys[inside]
        keep = np.asarray(mask)[ys, xs]
        return np.column_stack([ys[keep], xs[keep]]) if keep.any() else np.zeros((0, 2))

    def _anchored_ridge_marks(self, m, ridgeness, threshold_m, spacing_px):
        """``ridge_marks`` for a window placed by the world's position. The
        sheet's rule read the window: its crest threshold (a percentile of
        its own high ground), a sample of every so many candidates, a cap
        and a check against only the last 300 marks, so a window placed
        more, fewer or other marks than the one beside it. Here the
        threshold is the whole world's (_WindowAnchor) and the crest is
        marked at the points of a lattice laid on the world, one jittered
        point a spacing across, wherever it falls on the crest: each mark
        reads only the ground under it, so neighbouring windows agree."""
        a = self.anchor
        thr = a.ridge_threshold(threshold_m, max(4.0, spacing_px * 3.0), self.ppc)
        points = self.lattice_points(m & (ridgeness > thr), spacing_px, salt=2)
        if not len(points):
            return np.zeros((0, 3))
        ys, xs = points[:, 0], points[:, 1]
        mag = np.clip((self.elev[ys, xs] - threshold_m) / 2600.0, 0.15, 1.0)
        return np.column_stack([ys, xs, mag]).astype(float)

    def noise(self):
        """Unit normal noise over the sheet, for its paper grain and spots:
        the sheet's own draw, or for a window one fixed by each pixel's
        place on the world."""
        if self.anchor is None:
            return self.rng.normal(0, 1, (self.H, self.W)).astype(np.float32)
        a = self.anchor
        xs = ((np.arange(self.W) + a.x0) % a.world_w)[None, :]
        ys = (np.arange(self.H) + a.y0)[:, None]
        u1 = np.maximum(_hash01(xs, ys, 7), 1e-12)
        u2 = _hash01(xs, ys, 8)
        return (np.sqrt(-2.0 * np.log(u1)) * np.cos(2.0 * np.pi * u2)).astype(np.float32)

    def sheet_grid(self):
        """Each pixel's row and column on the whole sheet, and the sheet's
        height and width: for a window, its place on the world drawn at
        its density, so the paper's vignette is the world's."""
        yy, xx = np.mgrid[0:self.H, 0:self.W]
        if self.anchor is None:
            return yy, xx, self.H, self.W
        a = self.anchor
        return yy + a.y0, xx + a.x0, a.world_h, a.world_w

    def label(self, img, names, *, ink, halo, face="display", track=2,
              sea_ink=None, sea_halo=None, scale=1.0, oceans=True):
        """
        Continent and ocean names, placed by the atlas's own engine.

        Styles differ in their type, not in their standards: the same clipping,
        collision and on-its-own-feature rules apply here as on a plate.
        """
        if not names:
            return img
        from .analysis import CONTINENT_MIN_AREA_KM2, label_components
        from .labels import LabelPlacer, component_interior_points, dilate
        from .map_name_style import read as read_names, FACES, OUTLINE, background_alpha

        typography = read_names(names)
        override = FACES.get(typography["font"])
        outline = OUTLINE[typography["outline"]]
        face = override or face
        sea_face = override or "italic"
        wet = ~self.land_cells
        lp = LabelPlacer(img, margin=max(10.0, self.W * 0.012), water=wet,
                         ppc=self.ppc)
        base = round(max(11, int(self.W * 0.016 * scale)) * typography["scale"] / 100)
        f_cont = [(_font(base, face), track, None),
                  (_font(int(base * 0.78), face), track, None),
                  (_font(int(base * 0.62), face), 1, None)]
        f_sea = [(_font(int(base * 0.78), sea_face), track, None),
                 (_font(int(base * 0.6), sea_face), 1, None)]

        def xy(row, col):
            return ((col + 0.5) * self.ppc, (row + 0.5) * self.ppc)

        if oceans:
            for site in names.get("ocean_sites", []):
                lp.area([xy(site["row"], site["col"])], site["name"], f_sea,
                        fill=sea_ink or ink, halo=sea_halo or halo, halo_w=round(3 * outline),
                        pad=10, want="water", wet_max=0.10)

        _lab, comps = label_components(self.grid, self.land_cells,
                                       min_area_km2=CONTINENT_MIN_AREA_KM2)
        for i, c in enumerate(comps[:8], 1):
            nm = names.get("continents", {}).get(f"L{i}")
            if not nm:
                continue
            m = np.zeros_like(self.land_cells)
            cells = c["cells"]
            m[cells[:, 0], cells[:, 1]] = True
            # The landmass's own box, not the planet: the same points.
            cands = [xy(y, x) for y, x, _d in component_interior_points(
                cells, m.shape, n=3)]
            if cands:
                lp.area(cands, nm, f_cont, fill=ink, halo=halo, halo_w=round(4 * outline), pad=12,
                        on=dilate(m, 2), on_min=0.80)
        alpha = background_alpha(typography)
        if alpha and lp.boxes:
            from PIL import ImageColor
            plates = Image.new("RGBA", img.size)
            draw = ImageDraw.Draw(plates)
            rgb = ImageColor.getrgb(halo) if isinstance(halo, str) else halo
            for box, _group in lp.boxes:
                draw.rectangle(box, fill=tuple(rgb[:3]) + (round(alpha * 255),))
            img.paste(plates, mask=plates.getchannel("A"))
        lp.flush()
        img.info[STYLE_LABEL_BOXES] = json.dumps([list(box) for box, _group in lp.boxes])
        return img


# ---------------------------------------------------------------------------
# 1. Tolkien sepia: ink on parchment
# ---------------------------------------------------------------------------

def render_tolkien_style(grid, elev, land, hydro, names=None, width_px=1440,
                         biome_id=None, canopy=None, **_kw):
    """
    Ink on warm parchment, in the manner of the Middle-earth endpapers.

    Six marks and nothing else: shoreline, offshore hachures, profile ranges,
    forest tufts, rivers, names. No hillshade, no colour ramp, no biome fill --
    the old version shaded every slope that faced away from the sun, which on a
    continent is most of it, and the landmasses came out as black blobs.
    """
    sh = _Sheet(grid, elev, land, hydro, width_px, biome_id, canopy,
                prepared=_kw.get("_prepared"), anchor=_kw.get("_anchor"))
    PAPER = (238, 227, 201)
    LAND = (243, 233, 209)
    INK = (58, 44, 30)

    img = Image.new("RGBA", (sh.W, sh.H), (*PAPER, 255))
    # Land sits a shade lighter than the sea, which is the whole tonal range.
    img = sh.tint(img, np.clip(sh.lf * 1.4 - 0.2, 0, 1), (*LAND, 255))
    img = sh.tint(img, np.clip(1.0 - sh.lf * 1.6, 0, 1), (206, 194, 170, 120))

    # The relief as a pen shades it: a sepia wash on the slopes away from
    # the light and in the valleys, never a fill (world/relief_light.py).
    img = sh.tint(img, sh.shadow(1.5) * sh.lf, (110, 86, 58, 120))
    img = sh.planet_colours(img, _kw)

    w = max(1.2, sh.W / 900.0)
    img = sh.coast(img, (*INK, 235), weight=w, hachures=4, spacing=4.2,
                   hachure_colour=(96, 80, 58, 96), fade=0.60)

    d = ImageDraw.Draw(img, "RGBA")

    # Rivers: main stems only, as ink lines that thicken downstream.
    img = sh.river_lines(img, (78, 64, 46, 225), top=46,
                         thin=max(1.0, sh.W / 1400.0),
                         fat=max(2.4, sh.W / 380.0))
    d = ImageDraw.Draw(img, "RGBA")

    # Forest: a tuft, three strokes, the way it is drawn by hand.
    # Sparse on purpose. A tuft on every closed-canopy pixel is a texture, not
    # a forest, and it swallows the ranges the sheet is really about.
    tufts = sh.canopy_marks(spacing_px=max(11.0, sh.W / 78.0), min_canopy=0.58,
                            cap=900)
    tf = max(2.4, sh.W / 260.0)
    for y, x in tufts:
        d.arc([x - tf, y - tf * 1.1, x + tf, y + tf * 0.5], 180, 360,
              fill=(104, 88, 62, 190), width=max(1, int(tf / 3)))
        d.line([(x, y), (x, y + tf * 0.55)], fill=(104, 88, 62, 165),
               width=max(1, int(tf / 4)))

    # Ranges: profile carets on the crest, biggest first, so a chain reads as a
    # chain of drawn peaks rather than as a grey smear.
    peaks = sh.ridge_marks(threshold_m=1300.0,
                           spacing_px=max(6.0, sh.W / 155.0), cap=1500)
    if len(peaks):
        peaks = peaks[np.argsort(peaks[:, 0])]      # back to front
        for y, x, mag in peaks:
            s = max(3.2, sh.W / 235.0) * (0.72 + 1.05 * mag)
            apex = (x, y - s * 1.5)
            d.polygon([(x - s, y), apex, (x + s, y)], fill=(238, 228, 204, 255))
            d.line([(x - s, y), apex, (x + s, y)], fill=(62, 48, 32, 235),
                   width=max(1, int(s / 5)))
            # one hachure down the shadowed face
            d.line([apex, (x + s * 0.45, y)], fill=(96, 78, 54, 190),
                   width=max(1, int(s / 7)))

    img = sh.label(img, names, ink=(52, 40, 26), halo=(242, 232, 208),
                   sea_ink=(96, 82, 60), sea_halo=(232, 222, 198),
                   face="display", track=3, scale=1.05)

    d = ImageDraw.Draw(img, "RGBA")
    pad = max(5, int(sh.W * 0.006))
    d.rectangle([0, 0, sh.W - 1, sh.H - 1], outline=(84, 64, 42, 235), width=pad)
    d.rectangle([pad * 2, pad * 2, sh.W - pad * 2 - 1, sh.H - pad * 2 - 1],
                outline=(122, 98, 66, 150), width=max(1, pad // 3))

    # Paper: tone drift and a warm vignette, so the sheet reads as a sheet.
    arr = np.asarray(img.convert("RGB"), np.float32)
    yy, xx, sheet_h, sheet_w = sh.sheet_grid()
    rad = np.hypot((xx - sheet_w / 2) / (sheet_w / 2), (yy - sheet_h / 2) / (sheet_h / 2))
    vig = np.clip(1.04 - 0.26 * np.clip(rad - 0.5, 0, 2) ** 1.4, 0.6, 1.04)
    grain = _blur(sh.noise(), 2.0)
    arr *= (vig * (1.0 + 0.035 * grain))[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


# ---------------------------------------------------------------------------
# 2. Antique nautical: the sea is the subject
# ---------------------------------------------------------------------------

def render_nautical_style(grid, elev, land, hydro, names=None, width_px=1440,
                          biome_id=None, canopy=None, **_kw):
    """
    A working chart: rhumb webs, wind roses, soundings, hachured shores.

    The land is left a blank silhouette on purpose. A pilot's chart says
    nothing about what is inland because nothing inland can sink you.
    """
    sh = _Sheet(grid, elev, land, hydro, width_px, biome_id, canopy,
                prepared=_kw.get("_prepared"), anchor=_kw.get("_anchor"))
    VELLUM = (240, 231, 206)
    SEA = (196, 214, 214)
    INK = (52, 44, 34)

    img = Image.new("RGBA", (sh.W, sh.H), (*VELLUM, 255))
    img = sh.tint(img, np.clip(1.0 - sh.lf * 1.5, 0, 1), (*SEA, 155))
    # Depth: the chart darkens as the bottom drops away, which is the one thing
    # it is really for.
    deep = np.clip(-sh.elev / 4500.0, 0, 1) * (~sh.mask)
    img = sh.tint(img, deep ** 0.8, (108, 142, 150, 130))

    w = max(1.2, sh.W / 950.0)

    # Rhumb web first, under everything, from roses on open water.
    d = ImageDraw.Draw(img, "RGBA")
    centres = []
    if sh.anchor is not None:
        # A window draws the world's roses where they lie, on it or off it.
        centres = sh.anchor.rose_centres()
    work = np.where(~sh.mask, sh.sd * -1.0, -1e9) if sh.anchor is None else None
    for _ in range(4 if sh.anchor is None else 0):
        idx = int(np.argmax(work))
        cy, cx = divmod(idx, sh.W)
        if work[cy, cx] <= 0:
            break
        centres.append((cx, cy))
        yy, xx = np.mgrid[0:sh.H, 0:sh.W]
        work = np.where((yy - cy) ** 2 + (xx - cx) ** 2
                        < (sh.W * 0.26) ** 2, -1e9, work)
    reach = math.hypot(sh.W, sh.H)
    if centres and sh.anchor is not None:
        reach += max(math.hypot(cx - sh.W / 2, cy - sh.H / 2) for cx, cy in centres)
    for cx, cy in centres:
        for k in range(32):
            ang = 2 * math.pi * k / 32
            col = (128, 84, 66, 46) if k % 8 == 0 else (66, 92, 106, 30)
            d.line([(cx, cy), (cx + math.cos(ang) * reach,
                               cy + math.sin(ang) * reach)], fill=col, width=1)
    # Keep the web off the land: a rhumb line is a bearing over water.
    lay = np.asarray(img).copy()
    base = np.zeros_like(lay)
    base[..., :3] = VELLUM
    base[..., 3] = 255
    img = Image.fromarray(np.where(sh.mask[..., None], base, lay))
    img = sh.planet_colours(img, _kw)

    d = ImageDraw.Draw(img, "RGBA")
    for cx, cy in centres:
        ro, ri = sh.W * 0.022, sh.W * 0.006
        for k in range(8):
            a = k * math.pi / 4
            am = a + math.pi / 8
            d.polygon([(cx, cy),
                       (cx + ro * math.cos(a), cy + ro * math.sin(a)),
                       (cx + ri * math.cos(am), cy + ri * math.sin(am))],
                      fill=(150, 92, 62, 190) if k % 2 == 0 else (46, 40, 34, 210))
        d.ellipse([cx - ro * 1.5, cy - ro * 1.5, cx + ro * 1.5, cy + ro * 1.5],
                  outline=(70, 60, 48, 120), width=1)

    img = sh.coast(img, (*INK, 250), weight=w, hachures=5, spacing=3.6,
                   hachure_colour=(62, 98, 112, 150), fade=0.66, band="hatch")

    # Soundings: a scatter of depths on the shelf, as a chart carries.
    d = ImageDraw.Draw(img, "RGBA")
    fs = _font(max(7, int(sh.W * 0.0072)), "body")
    shelf = (~sh.mask) & (sh.elev > -900.0) & (sh.sd < -sh.W * 0.004)
    ys, xs = np.nonzero(shelf)
    if len(ys) and sh.anchor is not None:
        for y, x in sh.lattice_points(shelf, sh.W * 0.022 * 1.25, salt=3):
            d.text((int(x), int(y)), f"{int(round(-sh.elev[y, x] / 10) * 10)}",
                   font=fs, anchor="mm", fill=(66, 88, 100, 190))
    elif len(ys):
        pick = sh.rng.permutation(len(ys))[:260]
        placed = []
        for k in pick:
            y, x = int(ys[k]), int(xs[k])
            if any((y - py) ** 2 + (x - px) ** 2 < (sh.W * 0.022) ** 2
                   for py, px in placed[-90:]):
                continue
            placed.append((y, x))
            d.text((x, y), f"{int(round(-sh.elev[y, x] / 10) * 10)}",
                   font=fs, anchor="mm", fill=(66, 88, 100, 190))

    img = sh.label(img, names, ink=(56, 46, 34), halo=(240, 232, 210),
                   sea_ink=(48, 78, 92), sea_halo=(226, 236, 234),
                   face="display", track=3, scale=1.0)

    d = ImageDraw.Draw(img, "RGBA")
    pad = max(5, int(sh.W * 0.006))
    d.rectangle([0, 0, sh.W - 1, sh.H - 1], outline=(74, 54, 38, 235), width=pad)
    d.rectangle([pad * 2, pad * 2, sh.W - pad * 2 - 1, sh.H - pad * 2 - 1],
                outline=(146, 116, 78, 160), width=max(1, pad // 3))

    # Cartouche, bottom left, on its own panel of vellum: the sheet's, not
    # every window's.
    if sh.anchor is None:
        world = (names or {}).get("world") or "Orbis"
        ft = _font(max(13, int(sh.W * 0.017)), "display")
        fsub = _font(max(9, int(sh.W * 0.0095)), "italic")
        bw, bh = int(sh.W * 0.30), int(sh.H * 0.10)
        bx, by = pad * 3, sh.H - pad * 3 - bh
        d.rectangle([bx, by, bx + bw, by + bh], fill=(243, 235, 212, 232),
                    outline=(112, 86, 58, 210), width=max(1, pad // 3))
        draw_fallback_text(d, (bx + bw * 0.5, by + bh * 0.38),
                           f"TYPVS ORBIS {world.upper()}", ft, (58, 44, 30), anchor="mm")
        draw_fallback_text(d, (bx + bw * 0.5, by + bh * 0.72),
                           "descripta ex mensuris", fsub, (104, 82, 56), anchor="mm")

    # Foxing: the age spots a four-hundred-year-old chart carries.
    arr = np.asarray(img.convert("RGB"), np.float32)
    spots = _blur(sh.noise(), max(2.0, sh.W / 260.0))
    fox = np.clip((spots - 0.9) * 1.6, 0, 1)
    arr[..., 0] -= fox * 14
    arr[..., 1] -= fox * 26
    arr[..., 2] -= fox * 38
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


# ---------------------------------------------------------------------------
# 3. Modern atlas: measured, not evocative
# ---------------------------------------------------------------------------

LAND_COLOR_RAMP = [
    (0.0,    (122, 158, 108)),
    (250.0,  (168, 186, 122)),
    (600.0,  (200, 194, 138)),
    (1200.0, (204, 172, 124)),
    (2000.0, (180, 140, 110)),
    (3200.0, (154, 122, 110)),
    (4500.0, (196, 188, 188)),
    (6000.0, (248, 250, 253)),
]

SEA_COLOR_RAMP = [
    (-9000.0, (16, 38, 72)),
    (-4500.0, (28, 66, 112)),
    (-1500.0, (46, 100, 150)),
    (-300.0,  (68, 138, 182)),
    (-60.0,   (112, 178, 210)),
    (0.0,     (156, 210, 230)),
]


def render_modern_style(grid, elev, land, hydro, names=None, width_px=1440,
                        biome_id=None, canopy=None, **_kw):
    """Hypsometric tint, multidirectional relief, graticule and a legend."""
    sh = _Sheet(grid, elev, land, hydro, width_px, biome_id, canopy,
                prepared=_kw.get("_prepared"), anchor=_kw.get("_anchor"))
    rgb = np.where(sh.mask[..., None],
                   _ramp(LAND_COLOR_RAMP, sh.elev),
                   _ramp(SEA_COLOR_RAMP, sh.sea_depth()))
    hs = sh.hill * 0.7 + sh.hill2 * 0.3
    rgb = rgb * np.where(sh.mask, hs * 0.62 + 0.72, 1.0)[..., None]
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).convert("RGBA")
    img = sh.planet_colours(img, _kw)

    img = sh.river_lines(img, (34, 96, 148, 240), top=90,
                         thin=max(1.0, sh.W / 1500.0),
                         fat=max(2.4, sh.W / 400.0))
    img = sh.tint(img, np.clip((sh.lake - 0.4) * 2.5, 0, 1) * sh.mask,
                  (78, 148, 190, 245))
    img = sh.coast(img, (22, 32, 44, 220), weight=max(1.0, sh.W / 1300.0),
                   hachures=3, spacing=4.0, hachure_colour=(228, 240, 246, 120), fade=0.4)

    d = ImageDraw.Draw(img, "RGBA")
    # Every 30 degrees on the world: a window (draw_style_window) places
    # them by its place on the world, not as if it were the world, which
    # spread twelve meridians across every window at 4x.
    if sh.anchor is None:
        x0, y0, world_w, world_h = 0, 0, sh.W, sh.H
    else:
        a = sh.anchor
        x0, y0, world_w, world_h = a.x0, a.y0, a.world_w, a.world_h
    for lat in range(-60, 90, 30):
        y = (90 - lat) / 180 * world_h - y0
        if 0 <= y < sh.H:
            d.line([(0, y), (sh.W, y)], fill=(255, 255, 255, 40), width=1)
    for lon in range(-150, 180, 30):
        across = (lon + 180) / 360 * world_w - x0
        # Longitude wraps: a window past the seam meets the line again.
        for x in (across - world_w, across, across + world_w):
            if 0 <= x < sh.W:
                d.line([(x, 0), (x, sh.H)], fill=(255, 255, 255, 40), width=1)

    img = sh.label(img, names, ink=(250, 250, 250), halo=(30, 40, 52),
                   sea_ink=(232, 244, 250), sea_halo=(20, 44, 70),
                   face="body", track=2, scale=0.95)
    if sh.anchor is not None:
        # A window of the World map: its key is the map's, and it has no
        # frame of its own. Drawn in every window, the key's pale box was a
        # streak across the open sea at 4x.
        return img.convert("RGB")

    # Hypsometric key, because this is the style that owes the reader one.
    d = ImageDraw.Draw(img, "RGBA")
    fk = _font(max(8, int(sh.W * 0.0085)), "body")
    kw, kh = int(sh.W * 0.24), int(sh.H * 0.028)
    kx, ky = int(sh.W * 0.035), sh.H - int(sh.H * 0.085)
    d.rectangle([kx - 8, ky - 22, kx + kw + 8, ky + kh + 10],
                fill=(255, 255, 255, 178), outline=(40, 50, 60, 200), width=1)
    for i in range(kw):
        m = i / kw * 6000.0
        col = tuple(int(v) for v in _ramp(LAND_COLOR_RAMP, np.array([m]))[0])
        d.line([(kx + i, ky), (kx + i, ky + kh)], fill=col)
    d.text((kx, ky - 18), "elevation, metres", font=fk, fill=(28, 36, 46))
    for frac, lab in ((0.0, "0"), (0.5, "3,000"), (1.0, "6,000")):
        d.text((kx + kw * frac, ky + kh + 3), lab, font=fk,
               anchor="ma" if frac == 0.5 else ("la" if frac == 0 else "ra"),
               fill=(28, 36, 46))

    d.rectangle([0, 0, sh.W - 1, sh.H - 1], outline=(30, 40, 52, 255),
                width=max(2, int(sh.W * 0.002)))
    return img.convert("RGB")


# ---------------------------------------------------------------------------
# 4. Clean base: white land, blue water, and outer coastline only
# ---------------------------------------------------------------------------

def render_political_base_style(grid, elev, land, hydro, names=None,
                                width_px=1440, biome_id=None, canopy=None,
                                settle=None, **_kw):
    """Minimal editable base map with no internal marks of any kind."""
    sh = _Sheet(grid, elev, land, hydro, width_px, biome_id, canopy,
                prepared=_kw.get("_prepared"), anchor=_kw.get("_anchor"))
    img = Image.new("RGBA", (sh.W, sh.H), (70, 137, 184, 255))
    img = sh.tint(img, sh.lf, (255, 255, 255, 255))
    img = sh.planet_colours(img, _kw)
    img = sh.coast(
        img, (20, 34, 44, 255), weight=max(1.2, sh.W / 900.0))
    return img.convert("RGB")


# ---------------------------------------------------------------------------
# 5. Realm territories: simulated political reach and wilderness
# ---------------------------------------------------------------------------

REALM_PALETTE = (
    (187, 111, 101), (104, 137, 183), (144, 118, 176), (190, 151, 84),
    (91, 151, 129), (169, 103, 137), (133, 145, 94), (126, 111, 166),
    (192, 129, 94), (101, 151, 158), (170, 151, 83), (152, 96, 108),
)


def parse_colour(value):
    """An author's ``#rrggbb`` as an (r, g, b) tuple, or None if it is not one."""
    text = str(value or "").strip()
    if len(text) != 7 or text[0] != "#":
        return None
    try:
        return tuple(int(text[index:index + 2], 16) for index in (1, 3, 5))
    except ValueError:
        return None


def realm_colour(realm_id, author=None, palette=None):
    """The one colour of realm ``realm_id`` (the realm map's value), as RGB.

    Every picture that colours realms asks here -- the realm sheet, its
    legend and the filtered in-app map, the vector export, the arms, the
    campaign table, Living History, the regional maps -- so a realm is the
    same colour wherever it is drawn. The author's own per-nation colour
    always wins (``author``: realm value -> ``#rrggbb``,
    world/nations.author_colours); otherwise ``palette`` (a saved realm
    palette from world/colour_ramps.py), or the built-in palette by the
    realm's number.
    """
    chosen = parse_colour((author or {}).get(int(realm_id))) if author else None
    if chosen is not None:
        return chosen
    if palette:
        entry = palette[int(realm_id) % len(palette)]
        parsed = parse_colour(entry) if isinstance(entry, str) else tuple(entry)
        if parsed is not None:
            return parsed
    return REALM_PALETTE[int(realm_id) % len(REALM_PALETTE)]


def realm_colour_hex(realm_id, author=None, palette=None):
    """:func:`realm_colour` as ``#rrggbb``."""
    return "#%02x%02x%02x" % tuple(realm_colour(realm_id, author, palette))


STYLE_LABEL_BOXES = "cartovox_style_label_boxes"


#: 4/3: keep name bounds in the exact image the label placer produced.
#: 3/2: the World map's coast (a fractal edge on the cells' smoothed sign),
#: one coastal band for the concentric strokes, and the map's one light.
DERIVED_STYLE_VERSIONS = {"political": 3, "grimdark": 4, "imhof": 3,
                          "tolkien": 3, "nautical": 3, "modern": 3, "ink": 3, "realms": 2}
_STYLE_DRAW_LOCK = threading.Lock()


def _smooth_realm_ownership(realm, width, height):
    """Upsample coarse travel-cost territories without staircase frontiers."""
    realm = np.asarray(realm, dtype=np.int32)
    owner = np.full((height, width), -1, dtype=np.int32)
    best = np.zeros((height, width), dtype=np.float32)
    for realm_id in [int(value) for value in np.unique(realm)]:
        confidence = np.asarray(
            Image.fromarray((realm == realm_id).astype(np.uint8) * 255, mode="L")
            .resize((width, height), Image.Resampling.BICUBIC),
            dtype=np.float32,
        ) / 255.0
        replace = confidence > best
        owner[replace] = realm_id
        best[replace] = confidence[replace]
    return owner


def render_realm_territory_style(grid, elev, land, hydro, names=None,
                                 width_px=1440, biome_id=None, canopy=None,
                                 settle=None, realm_colours=None,
                                 realm_palette=None, **_kw):
    """Render the simulated polities separately from the clean authoring base.

    ``realm_colours`` is the author's own colour per realm value, if any
    (:func:`realm_colour`); ``realm_palette`` is a saved realm palette's RGB
    list (world/colour_ramps.py); a world without either draws as before.
    """
    sh = _Sheet(grid, elev, land, hydro, width_px, biome_id, canopy,
                prepared=_kw.get("_prepared"), anchor=_kw.get("_anchor"))
    img = Image.new("RGBA", (sh.W, sh.H), (74, 132, 171, 255))
    img = sh.tint(img, sh.lf, (241, 238, 226, 255))
    img = sh.tint(img, sh.shadow(1.3) * sh.lf, (70, 62, 54, 70))
    img = sh.planet_colours(img, _kw)

    realm_source = getattr(settle, "realm", None) if settle is not None else None
    if realm_source is not None and np.any(np.asarray(realm_source) >= 0):
        owner = _smooth_realm_ownership(realm_source, sh.W, sh.H)
        owner = np.where(sh.mask, owner, -1)
        for realm_id in [int(value) for value in np.unique(owner) if value >= 0]:
            colour = realm_colour(realm_id, realm_colours, realm_palette)
            img = sh.tint(
                img, ((owner == realm_id) & sh.mask).astype(np.float32),
                (*colour, 122))

        borders = np.zeros((sh.H, sh.W), dtype=bool)
        horizontal = (owner != np.roll(owner, 1, axis=1)) \
            & sh.mask & np.roll(sh.mask, 1, axis=1)
        borders |= horizontal | np.roll(horizontal, -1, axis=1)
        vertical = (owner[1:] != owner[:-1]) & sh.mask[1:] & sh.mask[:-1]
        borders[1:] |= vertical
        borders[:-1] |= vertical
        img = sh.tint(img, borders.astype(np.float32), (45, 48, 52, 225))

    img = sh.coast(
        img, (20, 34, 44, 255), weight=max(1.2, sh.W / 900.0))
    return img.convert("RGB")


# ---------------------------------------------------------------------------
# 6. Black and white: printable working ink
# ---------------------------------------------------------------------------

def render_ink_style(grid, elev, land, hydro, names=None, width_px=1440,
                     biome_id=None, canopy=None, **_kw):
    """High-contrast linework for printing, annotation, and photocopying."""
    sh = _Sheet(grid, elev, land, hydro, width_px, biome_id, canopy,
                prepared=_kw.get("_prepared"), anchor=_kw.get("_anchor"))
    img = Image.new("RGBA", (sh.W, sh.H), (255, 255, 255, 255))

    # Keep tonal ink scarce. Land is only just off-white; the coast, named
    # rivers, symbols, and labels carry the hierarchy when printed cheaply.
    img = sh.tint(img, np.clip(sh.lf * 1.4 - 0.2, 0, 1), (246, 246, 246, 255))
    img = sh.tint(img, sh.shadow(1.4) * sh.lf, (60, 60, 60, 70))
    img = sh.planet_colours(img, _kw)
    img = sh.coast(
        img, (8, 8, 8, 255), weight=max(1.2, sh.W / 1000.0),
        hachures=4, spacing=4.2, hachure_colour=(72, 72, 72, 170), fade=0.62, band="hatch")
    img = sh.river_lines(
        img, (18, 18, 18, 235), top=54,
        thin=max(1.0, sh.W / 1500.0), fat=max(2.4, sh.W / 410.0))

    d = ImageDraw.Draw(img, "RGBA")
    # Closed canopy is indicated with sparse edge-like tufts, leaving generous
    # blank ground for an author to write on the printout.
    tufts = sh.canopy_marks(
        spacing_px=max(13.0, sh.W / 68.0), min_canopy=0.60, cap=760)
    tf = max(2.1, sh.W / 310.0)
    for y, x in tufts:
        d.arc([x - tf, y - tf, x + tf, y + tf * 0.55], 190, 350,
              fill=(42, 42, 42, 205), width=max(1, int(tf / 3)))
        d.line([(x, y), (x, y + tf * 0.62)], fill=(42, 42, 42, 180),
               width=max(1, int(tf / 4)))

    peaks = sh.ridge_marks(
        threshold_m=1350.0, spacing_px=max(7.0, sh.W / 150.0), cap=1450)
    if len(peaks):
        for y, x, mag in peaks[np.argsort(peaks[:, 0])]:
            size = max(3.0, sh.W / 250.0) * (0.70 + 1.0 * mag)
            apex = (x, y - size * 1.45)
            d.line([(x - size, y), apex, (x + size, y)],
                   fill=(12, 12, 12, 245), width=max(1, int(size / 5)))
            d.line([apex, (x + size * 0.42, y)],
                   fill=(88, 88, 88, 190), width=max(1, int(size / 7)))

    img = sh.label(
        img, names, ink=(0, 0, 0), halo=(255, 255, 255),
        sea_ink=(54, 54, 54), sea_halo=(255, 255, 255),
        face="display", track=3, scale=1.02)
    d = ImageDraw.Draw(img, "RGBA")
    pad = max(4, int(sh.W * 0.004))
    d.rectangle([pad, pad, sh.W - pad - 1, sh.H - pad - 1],
                outline=(0, 0, 0, 255), width=max(2, pad // 2))
    return img.convert("L")


# ---------------------------------------------------------------------------
# 6. Grimdark: ash, slate, and crimson spent sparingly
# ---------------------------------------------------------------------------

def render_grimdark_style(grid, elev, land, hydro, names=None, width_px=1440,
                          biome_id=None, canopy=None, fantasy=None, settle=None,
                          **_kw):
    """
    Charcoal ground, bone snow, black water, and crimson kept for the things
    that kill you.

    The previous version filled every land pixel with red, which read as a heat
    map and told the reader nothing. Red is a scarce resource here: volcanic,
    blighted, and supernaturally dangerous ground gets it. Political frontiers
    belong to the separate realm-territory map.
    """
    sh = _Sheet(grid, elev, land, hydro, width_px, biome_id, canopy,
                prepared=_kw.get("_prepared"), anchor=_kw.get("_anchor"))
    img = Image.new("RGBA", (sh.W, sh.H), (12, 14, 19, 255))

    # Water: near-black, lifting a little on the shelf.
    shelfy = np.clip((sh.elev + 3000.0) / 3000.0, 0, 1) * (~sh.mask)
    img = sh.tint(img, shelfy, (26, 32, 42, 210))

    # Land: charcoal, lit hard from the north-west so ridges tear white.
    img = sh.tint(img, np.clip(sh.lf * 1.5 - 0.25, 0, 1), (44, 46, 52, 255))
    hs = sh.hill
    lit = np.clip((hs - 0.55) / 0.45, 0, 1) * sh.mask
    img = sh.tint(img, lit ** 1.4, (206, 210, 220, 235))
    dark = np.clip((0.34 - hs) / 0.34, 0, 1) * sh.mask
    img = sh.tint(img, dark ** 1.2, (10, 11, 15, 210))

    # Ash: high ground goes pale, the way a burnt country does.
    ash = np.clip((sh.elev - 2600.0) / 2200.0, 0, 1) * sh.mask
    img = sh.tint(img, ash, (176, 172, 168, 190))
    img = sh.planet_colours(img, _kw)

    img = sh.river_lines(img, (14, 17, 24, 235), top=70,
                         thin=max(1.0, sh.W / 1500.0),
                         fat=max(2.2, sh.W / 430.0))
    img = sh.coast(img, (196, 200, 210, 245), weight=max(1.2, sh.W / 1100.0),
                   hachures=2, spacing=3.2, hachure_colour=(72, 80, 94, 150))

    # The crimson budget: volcanic ground first.
    if fantasy is not None:
        from .fantasy import FANTASY_INDEX
        fid = getattr(fantasy, "id_map", None)
        if fid is not None:
            burn = np.isin(fid, [v for k, v in FANTASY_INDEX.items()
                                 if k in ("firelands", "ashland", "blightland")])
            if burn.any():
                a = sh.up(burn.astype(np.float32), Image.BILINEAR)
                img = sh.tint(img, np.clip(a * 1.6 - 0.2, 0, 1), (168, 40, 44, 190))

    img = sh.label(img, names, ink=(222, 220, 216), halo=(10, 12, 16),
                   sea_ink=(150, 158, 172), sea_halo=(8, 10, 14),
                   face="display", track=3, scale=1.0)

    d = ImageDraw.Draw(img, "RGBA")
    pad = max(4, int(sh.W * 0.004))
    d.rectangle([0, 0, sh.W - 1, sh.H - 1], outline=(8, 8, 10, 255), width=pad * 2)
    d.rectangle([pad * 2, pad * 2, sh.W - pad * 2 - 1, sh.H - pad * 2 - 1],
                outline=(132, 28, 34, 210), width=max(1, pad // 2))
    return img.convert("RGB")


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# 8. Swiss analytical relief, after Imhof
# ---------------------------------------------------------------------------

IMHOF_LAND_RAMP = (
    (0.0,    (204, 214, 186)),
    (300.0,  (212, 210, 178)),
    (900.0,  (210, 196, 162)),
    (1800.0, (200, 182, 156)),
    (3000.0, (196, 186, 176)),
    (4500.0, (206, 202, 198)),
    (6500.0, (236, 236, 236)),
)
IMHOF_SEA_RAMP = (
    (-6000.0, (118, 148, 178)),
    (-2500.0, (146, 174, 200)),
    (-600.0,  (172, 196, 216)),
    (0.0,     (198, 216, 228)),
)
IMHOF_HAZE = np.array([226, 231, 236], np.float32)
IMHOF_WARM = np.array([255, 234, 184], np.float32)
IMHOF_COOL = np.array([92, 100, 156], np.float32)


def imhof_shade(rgb, mask, height, light):
    """Imhof's colour logic on a base tint, as one pure step.

    `height` is 0..1 up the range, `light` the multidirectional shade in
    0..1 with 0.5 as flat ground. Lit slopes warm toward amber and brighten,
    shadowed slopes cool toward violet-blue and darken, both more strongly
    the higher the ground; then the lowlands sink into haze.
    """
    rgb = np.asarray(rgb, np.float32)
    mask = np.asarray(mask, bool)
    contrast = np.where(mask, 1.3 + 1.4 * height, 0.5)
    signed = (np.asarray(light, np.float32) - 0.5) * contrast
    warm = np.clip(signed, 0.0, 1.0)[..., None]
    cool = np.clip(-signed, 0.0, 1.0)[..., None]
    rgb = rgb * (1.0 + 0.32 * warm) * (1.0 - 0.7 * cool)
    rgb = rgb * (1.0 - 0.4 * warm) + IMHOF_WARM * 0.4 * warm
    rgb = rgb * (1.0 - 0.6 * cool) + IMHOF_COOL * 0.6 * cool
    haze = np.where(mask, 0.2 * (1.0 - height) ** 1.5, 0.08)[..., None]
    return rgb * (1.0 - haze) + IMHOF_HAZE * haze


def render_imhof_style(grid, elev, land, hydro, names=None, width_px=1440,
                       biome_id=None, canopy=None, **_kw):
    """
    Analytical hillshading in the manner of Eduard Imhof.

    Three things distinguish it from a single lamp at the north-west:

    * the light comes from several directions at once, weighted so a ridge
      running north-south is lit as clearly as one running east-west;
    * lit slopes warm toward amber and shadowed slopes cool toward violet-blue,
      which is how the eye reads sunlit ground, so form shows without heavy
      contrast;
    * aerial perspective: lowlands are softened toward a pale haze while the
      high ground keeps its full contrast, so the crests come forward and the
      plains lie back.
    """
    sh = _Sheet(grid, elev, land, hydro, width_px, biome_id, canopy,
                prepared=_kw.get("_prepared"), anchor=_kw.get("_anchor"))
    north = sh.up(_hillshade(grid, elev, vert_exag=5.0, az_deg=0.0))
    west = sh.up(_hillshade(grid, elev, vert_exag=5.0, az_deg=270.0))
    light = 0.5 * sh.hill + 0.2 * north + 0.18 * west + 0.12 * sh.hill2
    height = np.clip(sh.elev / 3200.0, 0.0, 1.0)

    rgb = np.where(sh.mask[..., None],
                   _ramp(IMHOF_LAND_RAMP, np.maximum(sh.elev, 0.0)),
                   _ramp(IMHOF_SEA_RAMP, sh.sea_depth()))
    # Land below the sea's level in its own band. Read from the cells, not
    # the smoothed heights, which dip below zero along every coast.
    hollow = np.asarray(land, dtype=bool) & (np.asarray(elev) < 0.0)
    if hollow.any():
        from .map_appearance import below_sea_land_colour
        below = sh.mask & (sh.up(hollow.astype(np.float64)) > 0.5) & (sh.elev < 0.0)
        rgb = np.where(below[..., None], below_sea_land_colour(IMHOF_LAND_RAMP), rgb)
    rgb = imhof_shade(rgb, sh.mask, height, light)
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).convert("RGBA")
    img = sh.planet_colours(img, _kw)

    img = sh.river_lines(img, (62, 104, 150, 230), top=90,
                         thin=max(0.9, sh.W / 1600.0),
                         fat=max(2.2, sh.W / 460.0))
    img = sh.tint(img, np.clip((sh.lake - 0.4) * 2.5, 0, 1) * sh.mask,
                  (150, 186, 212, 235))
    img = sh.coast(img, (60, 74, 96, 170), weight=max(0.9, sh.W / 1500.0),
                   hachures=3, spacing=4.0, hachure_colour=(240, 244, 246, 110), fade=0.4)
    img = sh.label(img, names, ink=(62, 54, 48), halo=(236, 236, 232),
                   sea_ink=(64, 92, 122), sea_halo=(222, 232, 240),
                   face="body", track=2, scale=0.92)
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, sh.W - 1, sh.H - 1], outline=(70, 76, 88, 255),
                width=max(2, int(sh.W * 0.002)))
    return img.convert("RGB")


STYLE_RENDERERS = {
    "tolkien": ("Tolkien Sepia Hand-Drawn", render_tolkien_style),
    "nautical": ("Antique Renaissance Chart", render_nautical_style),
    "modern": ("Modern Color Atlas", render_modern_style),
    "political": ("Clean Land & Water Base", render_political_base_style),
    "realms": ("Simulated Realm Territories", render_realm_territory_style),
    "ink": ("Black & White Print Map", render_ink_style),
    "grimdark": ("Grimdark Obsidian & Blood", render_grimdark_style),
    "imhof": ("Swiss Analytical Relief", render_imhof_style),
}


def _saved_style_fields(world_dir):
    """What every style is drawn from, read off the saved world: its grid's
    fields, its rivers and lakes, its names and its realm colours."""
    def read_json(path):
        if not os.path.isfile(path):
            return {}
        # Through the manifest's reader, so a caller's shared reads
        # (render_saved_derived_style) parse the large summary once.
        from .manifest import load_json
        return load_json(path)

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("world_data.npz is required to derive the ink style")
    config = read_json(os.path.join(world_dir, "world_config.json"))
    summary = read_json(os.path.join(world_dir, "world_summary.json"))
    with np.load(data_path) as data:
        elevation = np.asarray(data["elevation"], dtype=float)
        fields = SimpleNamespace(
            elevation=elevation,
            land=np.asarray(data["land"], dtype=bool),
            rivers=np.asarray(data["is_river"], dtype=bool),
            lakes=np.asarray(data["lake"], dtype=bool),
            drainage=(np.asarray(data["drainage_km2"], dtype=float)
                      if "drainage_km2" in data else None),
            canopy=(np.asarray(data["canopy"], dtype=float)
                    if "canopy" in data else np.zeros_like(elevation)),
            biome_id=(np.asarray(data["biome_id"]) if "biome_id" in data else None),
            realm=(np.asarray(data["realm"], dtype=np.int32)
                   if "realm" in data else np.full(elevation.shape, -1, np.int32)),
            fantasy_id=(np.asarray(data["fantasy_id"], dtype=np.int16)
                        if "fantasy_id" in data else np.zeros(elevation.shape, np.int16)),
            fantasy_intensity=(
                np.asarray(data["fantasy_intensity"], dtype=np.float32)
                if "fantasy_intensity" in data else np.zeros(elevation.shape, np.float32)))
    fields.radius_km = float(config.get("radius_km", 6371.0))
    fields.names = summary.get("names") or {}
    # The main stems as generation traced them, so a redrawn style draws the
    # same tapered rivers as the sheet drawn with the world rather than
    # stamping every river cell (hydrology_export.saved_main_rivers).
    from .hydrology_export import saved_main_rivers
    fields.main_rivers = saved_main_rivers(world_dir)
    return fields


def _render_style(world_dir, style_key, grid, fields, hydro, width_px, prepared, names,
                  anchor=None):
    """One style drawn from the saved fields (``_saved_style_fields``, or a
    window of them placed on the world by ``anchor``) on ``grid``."""
    from .presentation import load_presentation
    presentation = load_presentation(world_dir)
    palette = {"_palette": presentation.get("planet_palette", "earth"),
               "_palette_biomes": fields.biome_id}
    if names:
        typography = presentation.get("map_names")
        if typography:
            names = {**names, "map_names": typography}
    if style_key in {"tolkien", "nautical", "modern"}:
        return STYLE_RENDERERS[style_key][1](
            grid, fields.elevation, fields.land, hydro, names=names,
            width_px=width_px, biome_id=fields.biome_id, canopy=fields.canopy,
            _prepared=prepared, _anchor=anchor, **palette)
    if style_key == "ink":
        return render_ink_style(
            grid, fields.elevation, fields.land, hydro, names=names,
            width_px=width_px, canopy=fields.canopy, _prepared=prepared, _anchor=anchor, **palette)
    if style_key == "political":
        return render_political_base_style(
            grid, fields.elevation, fields.land, hydro, width_px=width_px,
            _prepared=prepared, _anchor=anchor, **palette)
    if style_key == "imhof":
        return render_imhof_style(
            grid, fields.elevation, fields.land, hydro, names=names,
            width_px=width_px, _prepared=prepared, _anchor=anchor, **palette)
    if style_key == "realms":
        from .colour_ramps import realm_palette_colours
        from .nations import author_colours
        return render_realm_territory_style(
            grid, fields.elevation, fields.land, hydro, width_px=width_px,
            settle=SimpleNamespace(realm=fields.realm),
            realm_colours=author_colours(world_dir),
            realm_palette=realm_palette_colours(world_dir, None),
            _prepared=prepared, _anchor=anchor, **palette)
    return render_grimdark_style(
        grid, fields.elevation, fields.land, hydro, names=names, width_px=width_px,
        fantasy=SimpleNamespace(id_map=fields.fantasy_id, intensity=fields.fantasy_intensity),
        _prepared=prepared, _anchor=anchor, **palette)


def draw_saved_derived_style(world_dir, style_key, width_px=1440):
    """Draw one derived style from the saved world, without keeping it.

    The sheet a world keeps is drawn at 1440 px; the dashboard's denser
    drawings of it (world.sheet_density) are this same drawing at a greater
    width, so both come from here. Every style can be drawn this way, and on
    seed 991 each one drawn here at 1440 px is the sheet generation drew,
    pixel for pixel; only the five derived ones are also added lazily to a
    world that lacks them (render_saved_derived_style).
    """
    if style_key not in STYLE_RENDERERS:
        raise ValueError(f"unsupported style: {style_key}")
    fields = _saved_style_fields(world_dir)
    elevation = fields.elevation
    grid = Grid(elevation.shape[1], elevation.shape[0], fields.radius_km)
    hydro = SimpleNamespace(is_river=fields.rivers, lake=fields.lakes,
                            rivers=fields.main_rivers)
    if fields.drainage is not None:
        hydro.drainage_km2 = fields.drainage
    # The sheet's shared fields (_Sheet) of the last style drawn here, so the
    # next style drawn of the same world at the same width starts from them;
    # PreparedStyleFields keys them by the exact inputs.
    prepared = PreparedStyleFields()
    held = _LAST_SHEET[0]
    if held is not None:
        prepared.key, prepared.fields = held
    image = _render_style(world_dir, style_key, grid, fields, hydro, width_px, prepared,
                          fields.names)
    if prepared.key is not None and width_px <= _LAST_SHEET_MAX_WIDTH:
        _LAST_SHEET[0] = (prepared.key, prepared.fields)
    return image


#: Screen pixels drawn round a window of a style sheet and cut off, at the
#: least, so its blurred shore, light and marks meet the next window's; and
#: the most pixels a saved cell is drawn with.
STYLE_WINDOW_MARGIN_PX = 96
STYLE_WINDOW_MAX_CELL_PX = 256
#: The widest window a style is drawn at, and the step its width is rounded
#: up to: the screen's own device pixels (a 2560 screen at 2x is 5,120),
#: never fewer. Rounded to a power of two, a Retina laptop's 2,880 pixels
#: were drawn 2,048 wide and stretched.
STYLE_WINDOW_MAX_PX = 6144
STYLE_WINDOW_STEP_PX = 256


def style_window_pixels(pixels):
    """The width a style's window is drawn at for ``pixels`` asked for:
    rounded up to STYLE_WINDOW_STEP_PX, at most STYLE_WINDOW_MAX_PX."""
    step = STYLE_WINDOW_STEP_PX
    return int(min(STYLE_WINDOW_MAX_PX, max(step, math.ceil(float(pixels) / step) * step)))
#: The rivers a sheet draws (``_Sheet.river_lines``), the world's largest:
#: a window draws the same ones, not the largest of its own.
STYLE_RIVERS = 44
#: Bumped when a window's drawing changes: kept windows go. 2: marks, tufts,
#: soundings, roses, grain and vignette placed by the world's position.
#: 3: the fractal coast, one coastal band and the map's one light.
#: 4: Modern's graticule placed on the world and no key or frame in a
#: window; the shelf one tone to a crisp edge (``_Sheet.sea_depth``).
STYLE_WINDOW_VERSION = 4


def style_window_size(world_shape, bounds, pixels):
    """Where a window of a style sheet lies on the saved grid and how it is
    drawn: its rows and columns (first and one past last, the columns past
    either edge of the grid), the pixels a saved cell is drawn with, and the
    plate's width and height."""
    height, width = int(world_shape[0]), int(world_shape[1])
    north, south, west, east = bounds
    lat_step, lon_step = 180.0 / height, 360.0 / width
    row0 = max(0, int(math.floor((90.0 - north) / lat_step + 1e-9)))
    row1 = min(height, int(math.ceil((90.0 - south) / lat_step - 1e-9)))
    col0 = int(math.floor((west + 180.0) / lon_step + 1e-9))
    col1 = int(math.ceil((east + 180.0) / lon_step - 1e-9))
    if row1 <= row0 or col1 <= col0:
        raise ValueError("The window holds no saved cells")
    cell_px = int(min(STYLE_WINDOW_MAX_CELL_PX, max(1, math.ceil(float(pixels) / (col1 - col0)))))
    return (row0, row1), (col0, col1), cell_px, ((col1 - col0) * cell_px, (row1 - row0) * cell_px)


class _WindowAnchor:
    """Where a window of a style sheet lies on the whole world drawn at its
    density (``cell_px`` pixels a saved cell), and what the window reads off
    the whole world rather than itself, so the window beside it draws the
    same relief marks, tufts, soundings, roses, grain and vignette where
    they overlap: ``x0``, ``y0`` its first pixel's place, ``world_w`` and
    ``world_h`` the world's size in those pixels."""

    def __init__(self, fields, cell_px, left, top):
        self.fields = fields
        self.cell_px = int(cell_px)
        height, width = fields.elevation.shape
        self.x0, self.y0 = int(left) * self.cell_px, int(top) * self.cell_px
        self.world_w, self.world_h = width * self.cell_px, height * self.cell_px
        self._thresholds = {}

    def ridge_threshold(self, threshold_m, radius_px, ppc):
        """The crest threshold ``ridge_marks`` takes off its own pixels (the
        62nd percentile of the high ground's ridgeness), read off the whole
        world's cells: a window read its own and placed more or fewer marks
        than the window beside it. The ridgeness is the height above the
        sheet's two box blurs of ``radius_px``: off a blur of the cells as
        wide, or under a cell, the curvature's term of it (a smooth field's
        height above a blur of variance v is -v/2 of its Laplacian)."""
        key = (float(threshold_m), float(radius_px), float(ppc))
        if key in self._thresholds:
            return self._thresholds[key]
        import cv2

        elevation = np.asarray(self.fields.elevation, dtype=np.float32)
        high = np.asarray(self.fields.land, dtype=bool) & (elevation > threshold_m)
        k = max(1, int(round(radius_px)))
        variance = 2.0 * k * (k + 1) / 3.0 / float(ppc) ** 2
        if variance >= 1.0:
            pad = int(math.ceil(4 * math.sqrt(variance)))
            wide = np.pad(elevation, ((0, 0), (pad, pad)), mode="wrap")
            broad = cv2.GaussianBlur(wide, (0, 0), math.sqrt(variance),
                                     borderType=cv2.BORDER_REPLICATE)[:, pad:-pad]
            ridgeness = elevation - broad
        else:
            rows = np.pad(elevation, ((1, 1), (0, 0)), mode="edge")
            laplacian = (np.roll(elevation, 1, 1) + np.roll(elevation, -1, 1)
                         + rows[:-2] + rows[2:] - 4.0 * elevation)
            ridgeness = -0.5 * variance * laplacian
        value = float(np.percentile(ridgeness[high], 62)) if high.any() else 0.0
        self._thresholds[key] = value
        return value

    def rose_centres(self):
        """The nautical sheet's four wind roses, on the world: the open
        water farthest from any shore, each a quarter of the world's width
        from the others (``render_nautical_style``), in the window's
        pixels, with a copy a world to either side."""
        if not hasattr(self, "_roses"):
            from .labels import depth_inside

            land = np.asarray(self.fields.land, dtype=bool)
            height, width = land.shape
            work = np.where(~land, depth_inside(~land, border_is_outside=False), -1e9)
            yy, xx = np.mgrid[0:height, 0:width]
            roses = []
            for _ in range(4):
                idx = int(np.argmax(work))
                row, col = divmod(idx, width)
                if work[row, col] <= 0:
                    break
                roses.append((col + 0.5, row + 0.5))
                across = np.minimum(np.abs(xx - col), width - np.abs(xx - col))
                work = np.where(across ** 2 + (yy - row) ** 2 < (width * 0.26) ** 2, -1e9, work)
            self._roses = roses
        out = []
        for col, row in self._roses:
            for turn in (-1, 0, 1):
                out.append((col * self.cell_px + turn * self.world_w - self.x0,
                            row * self.cell_px - self.y0))
        return out


def draw_style_window(world_dir, style_key, bounds, pixels):
    """A style sheet drawn over a window of the world (``bounds``: north,
    south, west, east in degrees) at ``pixels`` wide or a little wider, for
    the World map zoomed into it (web/map-sharpen.js): the same style drawn
    from the window's saved cells and a margin round them at the screen's
    pixels, the margin cut off. Returns the image and the rectangle it
    covers (the window grown to whole saved cells: north, south, west,
    east).

    Its names are left to the World map's own lettering, drawn as vectors
    over it (web/map-names.js); its rivers are the world's largest, as the
    sheet's; its relief marks and tree tufts are laid at the screen's
    spacing, so they stay the size they are drawn at on the sheet.
    """
    if style_key not in STYLE_RENDERERS:
        raise ValueError(f"unsupported style: {style_key}")
    fields = _saved_style_fields(world_dir)
    height, width = fields.elevation.shape
    (row0, row1), (col0, col1), cell_px, size = style_window_size(
        fields.elevation.shape, bounds, pixels)
    margin = max(2, int(math.ceil(STYLE_WINDOW_MARGIN_PX / cell_px)))
    top, bottom = max(0, row0 - margin), min(height, row1 + margin)
    left, right = col0 - margin, col1 + margin
    rows = np.arange(top, bottom)
    columns = np.arange(left, right) % width

    def cut(field):
        return None if field is None else np.asarray(field)[np.ix_(rows, columns)]

    window = SimpleNamespace(**{name: cut(getattr(fields, name)) for name in (
        "elevation", "land", "rivers", "lakes", "drainage", "canopy", "biome_id", "realm",
        "fantasy_id", "fantasy_intensity")})
    world = Grid(width, height, fields.radius_km, drawing=True)
    dlon_km = np.broadcast_to(np.asarray(world.dlon_km)[top:bottom, :1], (rows.size, columns.size))
    grid = SimpleNamespace(w=columns.size, h=rows.size, dlat_km=world.dlat_km, dlon_km=dlon_km,
                           roll_y=lambda field, shift: np.roll(field, shift, axis=0))
    # The world's largest rivers, each run of its course inside the window
    # on the window's cells.
    local = {}
    for k, column in enumerate(columns):
        local.setdefault(int(column), k)
    rivers = []
    largest = sorted(fields.main_rivers or [], key=lambda river: -river["drainage_km2"])[:STYLE_RIVERS]
    for river in largest:
        run = []
        for cell in river["path"]:
            row, column = divmod(int(cell), width)
            if top <= row < bottom and int(column) in local:
                run.append((row - top) * columns.size + local[int(column)])
            elif run:
                rivers.append({**river, "path": run})
                run = []
        if run:
            rivers.append({**river, "path": run})
    hydro = SimpleNamespace(is_river=window.rivers, lake=window.lakes, rivers=rivers,
                            traced=bool(largest))
    if window.drainage is not None:
        hydro.drainage_km2 = window.drainage
    drawn_width = columns.size * cell_px
    anchor = _WindowAnchor(fields, cell_px, left, top)
    image = _render_style(world_dir, style_key, grid, window, hydro, drawn_width, None, None,
                          anchor)
    # The sheet keeps its own height from its width; read the pixels a row
    # took back from it.
    row_px = image.height / rows.size
    box = ((col0 - left) * cell_px, int(round((row0 - top) * row_px)),
           (col1 - left) * cell_px, int(round((row1 - top) * row_px)))
    plate = image.crop(box)
    if plate.size != size:
        plate = plate.resize(size, Image.BICUBIC)
    lat_step, lon_step = 180.0 / height, 360.0 / width
    extent = [90.0 - row0 * lat_step, 90.0 - row1 * lat_step,
              col0 * lon_step - 180.0, col1 * lon_step - 180.0]
    return plate, extent


def can_draw_saved_style(world_dir):
    try:
        with np.load(os.path.join(world_dir, 'world_data.npz'), allow_pickle=False) as data:
            return {'elevation', 'land', 'is_river', 'lake'}.issubset(data.files)
    except (OSError, ValueError, EOFError):
        return False


def _style_source(world_dir, style_key=None):
    from .freshness import file_hash
    from .manifest import read_json
    source = {'fields': file_hash(os.path.join(world_dir, 'world_data.npz')),
              'config': file_hash(os.path.join(world_dir, 'world_config.json')),
              'rivers': file_hash(os.path.join(world_dir, 'hydrology_graph.json')),
              'names': (read_json(os.path.join(world_dir, 'world_summary.json'), {}) or {}).get('names', {})}
    # The author's realm colours redraw the realm sheet. Only that sheet of
    # a world that has some carries the key, so every other style, and every
    # world without one, stays current.
    from .presentation import load_presentation
    presentation = load_presentation(world_dir)
    if "planet_palette" in presentation:
        source["planet_palette"] = presentation["planet_palette"]
    if style_key in {"tolkien", "nautical", "modern", "ink", "imhof", "grimdark"}:
        typography = presentation.get("map_names")
        if typography:
            source["map_names"] = typography
    if style_key != 'realms':
        return source
    from .colour_ramps import realm_palette_colours
    from .nations import author_colours
    colours = author_colours(world_dir)
    if colours:
        source['realm_colours'] = {str(key): value for key, value in sorted(colours.items())}
    palette = realm_palette_colours(world_dir, None)
    if palette:
        source['realm_palette'] = [list(rgb) for rgb in palette]
    return source


def style_png_info(image, info=None):
    """Carry the baked name rectangles when a style is saved or re-encoded."""
    if info is None:
        info = PngImagePlugin.PngInfo()
    boxes = image.info.get(STYLE_LABEL_BOXES)
    if boxes is not None:
        info.add_text(STYLE_LABEL_BOXES, boxes)
    return info


def style_label_boxes(path, projection, centre_lon):
    """Return image-fraction rectangles covering only its rendered names."""
    with Image.open(path) as image:
        width, height = image.size
        try:
            boxes = json.loads(image.info.get(STYLE_LABEL_BOXES, "[]"))
        except (ValueError, TypeError):
            return []
    if not isinstance(boxes, list):
        return []
    source_boxes = [
        (max(0, math.floor(left)), max(0, math.floor(top)),
         min(width, math.ceil(right)), min(height, math.ceil(bottom)))
        for box in boxes if isinstance(box, list) and len(box) == 4
        and all(isinstance(value, (int, float)) and math.isfinite(value) for value in box)
        for left, top, right, bottom in [box]
    ]
    source_boxes = [box for box in source_boxes if box[0] < box[2] and box[1] < box[3]]
    if not source_boxes:
        return []
    # Match the raster's whole-pixel roll. A name crossing the new seam
    # leaves two small boxes at the edges, not one across the whole sheet.
    shift = int(round(centre_lon / 360.0 * width))
    turned = []
    for left, top, right, bottom in source_boxes:
        x = (left - shift) % width
        end = x + right - left
        turned.append([x / width, top / height, min(width, end) / width, bottom / height])
        if end > width:
            turned.append([0.0, top / height, (end - width) / width, bottom / height])
    if projection == "equirectangular":
        return turned

    import cv2
    from .presentation import project_image

    # Sample the occupied rectangles on the same projection as the picture.
    # A mask at ordinary style-sheet width is sufficient for placement and
    # keeps the work bounded when the displayed image is a denser drawing.
    mask_width = min(width, 1440)
    mask_height = max(2, round(mask_width * height / width))
    mask = np.zeros((mask_height, mask_width, 4), dtype=np.uint8)
    for left, top, right, bottom in turned:
        x0, x1 = math.floor(left * mask_width), math.ceil(right * mask_width)
        y0, y1 = math.floor(top * mask_height), math.ceil(bottom * mask_height)
        mask[y0:y1, x0:x1] = 255
    drawn = project_image(Image.fromarray(mask), projection)
    ink = np.asarray(drawn.getchannel("A"), dtype=np.uint8) > 0
    _, _, components, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=4)
    return [[x / drawn.width, y / drawn.height, (x + w) / drawn.width, (y + h) / drawn.height]
            for x, y, w, h, _area in components[1:]]


def render_saved_derived_style(world_dir, style_key, width_px=1440):
    """Draw a style on first use; serialize, verify inputs and publish atomically."""
    if style_key not in STYLE_RENDERERS:
        raise ValueError(f"unsupported derived style: {style_key}")
    from .manifest import shared_reads
    # Checking, drawing and recording one style read the world summary four
    # times; every reader here only reads it.
    with _STYLE_DRAW_LOCK, shared_reads():
        output = os.path.join(world_dir, 'styles', f'style_{style_key}.png')
        if (os.path.isfile(output) and not can_draw_saved_style(world_dir)) or not saved_derived_style_needs_refresh(world_dir, style_key):
            return output
        before = _style_source(world_dir, style_key)
        image = draw_saved_derived_style(world_dir, style_key, width_px)
        styles_dir = os.path.dirname(output)
        os.makedirs(styles_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.style-draw-', dir=styles_dir) as temporary:
            ready = os.path.join(temporary, 'style.png')
            image.save(ready, pnginfo=style_png_info(image))
            if _style_source(world_dir, style_key) != before:
                raise ValueError('The saved world changed while drawing this style. Select it again to retry; previous artwork was kept.')
            replace_file(ready, output)
            mark_derived_style_current(styles_dir, style_key, source=before)
        return output


def mark_derived_style_current(styles_dir, style_key, *, source=None):
    """Keep renderer and saved-source provenance beside a completed style."""
    from .manifest import atomic_write_json
    from .freshness import file_hash
    version = DERIVED_STYLE_VERSIONS.get(style_key)
    if version is not None:
        with open(os.path.join(styles_dir, f'.style_{style_key}.version'),
                  'w', encoding='utf-8') as handle:
            handle.write(str(version))
        atomic_write_json(os.path.join(styles_dir, f'.style_{style_key}.source.json'),
                          {'version': version, 'png_hash': file_hash(os.path.join(styles_dir, f'style_{style_key}.png')), 'source': source if source is not None
                           else _style_source(os.path.dirname(styles_dir), style_key)})


def saved_derived_style_needs_refresh(world_dir, style_key):
    from .manifest import read_json
    output = os.path.join(world_dir, 'styles', f'style_{style_key}.png')
    if not os.path.isfile(output):
        return True
    expected = DERIVED_STYLE_VERSIONS.get(style_key)
    if expected is None:
        return False
    try:
        marker = read_json(os.path.join(world_dir, 'styles', f'.style_{style_key}.source.json'), {}) or {}
    except (OSError, ValueError):
        return True
    if not isinstance(marker, dict):
        return True
    from .freshness import file_hash
    return (marker.get('version') != expected or marker.get('source') != _style_source(world_dir, style_key)
            or marker.get('png_hash') != file_hash(output))


def deferred_style_state(world_dir):
    """Generation saves fields once; style pictures are made when opened/exported."""
    return {'policy': 'draw_on_first_use', 'styles': [
        {'key': key, 'state': 'deferred' if saved_derived_style_needs_refresh(world_dir, key) else 'ready'}
        for key in STYLE_RENDERERS]}


def render_saved_ink_style(world_dir, width_px=1440):
    """Lazily add the print style to a world generated before it existed."""
    return render_saved_derived_style(world_dir, "ink", width_px)


def render_saved_political_style(world_dir, width_px=1440):
    """Lazily add the clean land-and-water base to an older saved world."""
    return render_saved_derived_style(world_dir, "political", width_px)


def render_saved_realm_style(world_dir, width_px=1440):
    """Lazily add simulated realm territories to an older saved world."""
    return render_saved_derived_style(world_dir, "realms", width_px)
