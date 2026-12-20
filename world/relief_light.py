"""One light for every terrain map.

The World map's relief, its biome and painted views, and the cartographer's
styles each lit their ground their own way: one sun at 315 degrees on the
relief, a dimmer one on the painted views, two suns blended differently in
each style, and none at all on several. Close to, a range read as a ridge
of bright and dark pixels; from the whole world's fit it hardly read at all.

This module is the one lighting pass they all share. It is three terms, each
measured from the saved heights alone:

* **Multi-directional hillshade.** Four suns round the north-west (the
  oblique-weighted set cartographers use for shaded relief), so a ridge reads
  whichever way it runs and no valley is lost in a single sun's shadow. The
  main sun is relief_depth's (``AZIMUTH_DEG``, ``ALTITUDE_DEG``), so cast
  shadows land where this shading says they should.
* **Ambient occlusion.** How much of the sky a point sees
  (``relief_depth.sky_view``), read on the world's cells: valley floors and
  basins sit back, crests and plateaus stand forward. It gives a massif
  volume at whole-world zoom, where the slopes alone are a few pixels.
* **Valley darkening.** Ground that is concave and sloping -- the floors of
  the valleys the rivers cut -- is darkened a little more, so the drainage
  shows in the relief before a river is drawn on it.

The terms are computed once per world on its cells (``cell_terms``) and read
at any pixel by the caller's own sampler; the hillshade is taken at the
caller's pixels from its own slopes. None of it changes a saved field: it is
shading only.
"""

from __future__ import annotations

import math
from typing import Dict, Tuple

import numpy as np

from .relief_depth import sky_view

#: The main sun: relief_depth's, and the hillshade's own default.
AZIMUTH_DEG = 315.0
ALTITUDE_DEG = 42.0
#: The suns and their shares: the main sun and three round it.
LIGHTS = ((AZIMUTH_DEG, 0.52), (AZIMUTH_DEG - 45.0, 0.18),
          (AZIMUTH_DEG + 45.0, 0.20), (AZIMUTH_DEG - 90.0, 0.10))
#: The heights' exaggeration: twice the world config's hillshade default,
#: because four suns share the light one sun had and each casts a quarter
#: of the contrast; at the whole world's fit a range is a few pixels.
EXAGGERATION = 10.0
#: Sky view on the cells: horizon directions and how many cells out.
SKY_RAYS = 8
SKY_STEPS = 4
#: How far the ambient and valley terms are softened, in cells.
TERM_SMOOTHING_CELLS = 0.8
#: How strongly a closed sky darkens the ground, and a concave slope.
AMBIENT_STRENGTH = 0.55
VALLEY_STRENGTH = 0.35
#: The curvature (metres of height below the neighbours' mean) and the
#: slope (metres a kilometre) at which a valley is fully dark.
VALLEY_CURVATURE_M = 180.0
VALLEY_SLOPE_M_PER_KM = 12.0
#: How far the land's and the sea floor's relief show (0 to 1).
LAND_CONTRAST = 0.80
SEA_CONTRAST = 0.24
#: Cool shadows and warm highlights, in colour levels at full relief.
SHADOW_INK = np.array([-10.0, 0.0, 12.0])
HIGHLIGHT_INK = np.array([15.0, 10.0, 2.0])


def flat_light(altitude_deg: float = ALTITUDE_DEG) -> float:
    """The light flat ground takes: every sun's at its altitude."""
    return float(math.sin(math.radians(altitude_deg)))


def hillshade(east: np.ndarray, south: np.ndarray, *, exaggeration: float = EXAGGERATION,
              altitude_deg: float = ALTITUDE_DEG) -> np.ndarray:
    """The four suns' light, 0 to 1, on ground sloping ``east`` and ``south``
    (metres a metre, toward the east and toward the south); flat ground
    takes ``flat_light``."""
    dzdx = np.asarray(east, dtype=np.float32) * float(exaggeration)
    dzdy = np.asarray(south, dtype=np.float32) * float(exaggeration)
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    alt = math.radians(altitude_deg)
    lit = np.zeros(slope.shape, dtype=np.float32)
    cos_slope, sin_slope = np.cos(slope), np.sin(slope)
    for azimuth, share in LIGHTS:
        az = math.radians(360.0 - azimuth + 90.0)
        lit += share * np.clip(math.sin(alt) * cos_slope
                               + math.cos(alt) * sin_slope * np.cos(az - aspect), 0.0, 1.0)
    return lit


def cell_terms(elevation: np.ndarray, land: np.ndarray, km_x, km_y: float, *,
               wrap: bool = True) -> Dict[str, np.ndarray]:
    """The ambient and valley terms on a world's (or a window's) cells.

    ``km_x`` is each cell's width (a number, or one per row or cell) and
    ``km_y`` its height, in kilometres. ``ambient`` is 1 under an open sky
    and less where the horizon closes; ``valley`` is 0 off the valley floors
    and up to 1 on a steep, concave one. The sea's ambient is its own
    floor's, the land's its own ground's.
    """
    z = np.asarray(elevation, dtype=np.float32)
    land = np.asarray(land, dtype=bool)
    rows, columns = z.shape
    km_x = np.broadcast_to(np.asarray(km_x, dtype=np.float64).reshape(
        (-1, 1) if np.ndim(km_x) == 1 else np.shape(km_x)), z.shape)
    # Round the world the horizon is read across the antimeridian.
    pad = SKY_STEPS if wrap and columns > 2 * SKY_STEPS else 0
    wide = np.pad(z, ((0, 0), (pad, pad)), mode="wrap") if pad else z
    wide_x = np.pad(km_x, ((0, 0), (pad, pad)), mode="edge") if pad else km_x
    sky = sky_view(wide, metres_per_pixel_x=np.maximum(wide_x, 1e-3) * 1000.0,
                   metres_per_pixel_y=float(km_y) * 1000.0, exaggeration=EXAGGERATION,
                   rays=SKY_RAYS, steps=SKY_STEPS)
    if pad:
        sky = sky[:, pad:-pad]
    ambient = 1.0 - AMBIENT_STRENGTH * (1.0 - sky)
    # Valley floors: below their neighbours' mean, on sloping ground.
    if wrap:
        east, west = np.roll(z, -1, 1), np.roll(z, 1, 1)
    else:
        east = np.concatenate([z[:, 1:], z[:, -1:]], axis=1)
        west = np.concatenate([z[:, :1], z[:, :-1]], axis=1)
    north = np.concatenate([z[:1], z[:-1]], axis=0)
    south = np.concatenate([z[1:], z[-1:]], axis=0)
    hollow = (east + west + north + south) / 4.0 - z
    # The walls' rise: on a valley's floor the slope either side of it,
    # which a centred difference reads as level.
    rise = np.maximum(np.maximum(east, west) - z, 0.0) / np.maximum(km_x, 1e-3)
    rise = np.maximum(rise, np.maximum(np.maximum(north, south) - z, 0.0) / float(km_y))
    valley = (np.clip(hollow / VALLEY_CURVATURE_M, 0.0, 1.0)
              * np.clip(rise / VALLEY_SLOPE_M_PER_KM, 0.0, 1.0))
    valley = np.where(land, valley, 0.0)
    # Softened over a cell, so a sampler reads a term, not each cell's block.
    from .coastline import _smooth
    return {"ambient": _smooth(ambient.astype(np.float32), TERM_SMOOTHING_CELLS, wrap),
            "valley": _smooth(valley.astype(np.float32), TERM_SMOOTHING_CELLS, wrap)}


def map_terms(elevation, land, km_x, km_y, previous=None):
    """Relight the changed native map cells, including their horizon halo.

    The map source has one cell width per row. Its inputs include ice and
    the extended shore, so even a change away from the brush is picked up.
    Keep the previous arrays intact for tiles still using the old revision.
    """
    if previous is None:
        return cell_terms(elevation, land, km_x, km_y)
    old_z, old_land, terms = previous
    if old_z.shape != elevation.shape:
        return cell_terms(elevation, land, km_x, km_y)
    changed = (elevation != old_z) | (land != old_land)
    if not changed.any():
        return terms
    from .local_crop import Crop
    reach = max(1, SKY_STEPS) + max(1, math.ceil(3 * TERM_SMOOTHING_CELLS))
    bounds = Crop.bounds(changed, 2 * reach)
    if bounds is None:
        return cell_terms(elevation, land, km_x, km_y)
    top, bottom, cols = bounds
    rows = slice(top, bottom)
    patch = cell_terms(elevation[rows, cols], land[rows, cols], km_x[rows], km_y)
    # At real boundaries the normal solver already applies the right rule.
    # At an artificial edge only the inner values have a complete stencil.
    y = slice(reach if top else 0, -reach if bottom < land.shape[0] else None)
    x = slice(reach, -reach) if len(cols) < land.shape[1] else slice(None)
    result = {}
    for name, values in patch.items():
        result[name] = terms[name].copy()
        result[name][rows][y, cols[x]] = values[y, x]
    return result


def relief(lit: np.ndarray, ambient=None, valley=None) -> np.ndarray:
    """The ground's light against flat open ground: 0 on a plain, below 0
    in shade, hollows and valleys, above 0 on lit slopes."""
    out = np.asarray(lit, dtype=np.float32) - flat_light()
    if ambient is not None:
        # A closed sky dims the light the ground takes, in proportion.
        out = out - (1.0 - np.asarray(ambient, dtype=np.float32)) * 0.9
    if valley is not None:
        out = out - VALLEY_STRENGTH * np.asarray(valley, dtype=np.float32)
    return out


def shaded(lit: np.ndarray, ambient=None, valley=None) -> np.ndarray:
    """``lit`` with the ambient and valley terms, 0 to 1, for a style that
    reads a hillshade (``_Sheet.hill``): flat open ground keeps
    ``flat_light``."""
    return np.clip(relief(lit, ambient, valley) + flat_light(), 0.0, 1.0)


def apply(rgb: np.ndarray, value: np.ndarray, land: np.ndarray, *,
          sea=1.0, land_contrast: float = LAND_CONTRAST,
          sea_contrast: float = SEA_CONTRAST) -> np.ndarray:
    """Light ``rgb`` (float, 0..255, worked in place and returned) by the
    ground's ``relief``: darker and cooler in shade, warmer where lit. The
    sea takes ``sea`` (a number, or one a pixel) of its own floor's relief
    (the Shallows choice)."""
    land = np.asarray(land, dtype=bool)
    value = np.asarray(value, dtype=np.float32)
    weight = np.where(land, float(land_contrast),
                      float(sea_contrast) * np.asarray(sea, dtype=np.float32))
    rgb *= (1.0 + weight * value)[..., None]
    shadow = np.clip(-value, 0.0, 0.6) * (weight / max(land_contrast, 1e-6))
    highlight = np.clip(value, 0.0, 0.4) * (weight / max(land_contrast, 1e-6))
    for channel in range(3):
        rgb[..., channel] += shadow * SHADOW_INK[channel] + highlight * HIGHLIGHT_INK[channel]
    return rgb


# East derivative in metres per drawing pixel. At each radius the centred
# difference reads the adjacent rows with weights 1:4:1. Its leading error
# is proportional to the Laplacian in every direction. Combining the one-
# and two-pixel estimates as (4 D1 - D2)/3 cancels that error, retaining
# the contrast of narrow ridges. Transposing gives the south derivative.
_DRAWING_DX = np.array([
    [1,   0, 0,  0, -1],
    [0,  -8, 0,  8,  0],
    [4, -32, 0, 32, -4],
    [0,  -8, 0,  8,  0],
    [1,   0, 0,  0, -1],
], dtype=np.float32) / 72


def drawing_gradient(height, *, sphere=False):
    """East and south rise per pixel. A complete sphere meets across its
    meridian and poles. A cropped drawing holds at its outer boundary."""
    import cv2
    z = np.asarray(height, dtype=np.float32)
    if sphere:
        # Crossing a pole reads the same row on the opposite meridian.
        poles = np.pad(z, ((2, 2), (0, 0)), mode="symmetric")
        poles[:2] = np.roll(poles[:2], z.shape[1] // 2, axis=1)
        poles[-2:] = np.roll(poles[-2:], z.shape[1] // 2, axis=1)
        z = np.pad(poles, ((0, 0), (2, 2)), mode="wrap")
    east, south = (cv2.filter2D(z, -1, kernel, borderType=cv2.BORDER_REPLICATE)
                   for kernel in (_DRAWING_DX, _DRAWING_DX.T))
    if sphere:
        return east[2:-2, 2:-2], south[2:-2, 2:-2]
    return east, south


def slopes(elevation: np.ndarray, km_x, km_y: float, *, wrap: bool = True
           ) -> Tuple[np.ndarray, np.ndarray]:
    """East and south slopes (metres a metre) of ``elevation`` on cells
    ``km_x`` by ``km_y`` kilometres; the poles (or a window's edges) hold."""
    z = np.asarray(elevation, dtype=np.float32)
    km_x = np.asarray(km_x, dtype=np.float64)
    if np.ndim(km_x) == 1:
        km_x = km_x[:, None]
    if wrap:
        east, west = np.roll(z, -1, 1), np.roll(z, 1, 1)
    else:
        east = np.concatenate([z[:, 1:], z[:, -1:]], axis=1)
        west = np.concatenate([z[:, :1], z[:, :-1]], axis=1)
    north = np.concatenate([z[:1], z[:-1]], axis=0)
    south = np.concatenate([z[1:], z[-1:]], axis=0)
    return ((east - west) / (2000.0 * np.maximum(km_x, 1e-3))).astype(np.float32), \
        ((south - north) / (2000.0 * float(km_y))).astype(np.float32)
