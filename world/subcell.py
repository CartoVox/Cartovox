"""Sub-cell shoreline detail, shared between the atlas and the data maps.

The simulation resolves the shore to about one grid cell and no better. A
bilinear upsample of that mask gives a coastline of forty-five degree
chamfers — the shape of the *sampling*, not the shape of a coast. Within the
model's own tolerance the line may as well behave the way a coast actually
does, which is fractal at every scale, so the atlas has always added a seeded
crinkle to its shoreline.

The data maps never had it, because they render one pixel per cell and there
is no room below a pixel to put detail into. This module is the shared piece
that lets both surfaces use the same treatment: the atlas keeps the plate it
already draws, and a data map can be rendered at a multiple of grid
resolution with the same crinkle applied to the same transition band.

Two things this is careful about, because they are what separates detail
from invention:

* **It is off by default.** A relief sheet is a data product first. Anyone
  reading one should get the mask the simulation produced unless they asked
  for something else.
* **It is declared.** When it is on, the dossier says so and says how much,
  so nobody mistakes a crinkled shoreline for resolved coastline.

The noise is deterministic in the world seed, so the same world redrawn
twice is the same picture.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PIL import Image

#: Detail is added only where the upsampled mask is genuinely uncertain —
#: the transition band. Out on open ocean and deep in the interior the model
#: is not in doubt and neither should the drawing be.
TRANSITION_WINDOW = 4.0

#: How soft the upsampled mask is before the crinkle goes on, in output
#: pixels per source cell. Enough to take the chamfers off, not enough to
#: dissolve a strait.
EDGE_SOFTNESS = 0.28

#: Noise wavelength as a share of one source cell.
DETAIL_WAVELENGTH = 0.85

MAX_DETAIL_SCALE = 4


def detail_rng(seed: int, stream: int = 0) -> np.random.Generator:
    """A deterministic generator for one detail layer of one world."""
    return np.random.default_rng((int(seed) * 6364136223846793005
                                  + int(stream) * 1442695040888963407)
                                 % (2 ** 63))


def value_noise(rng, shape, scale, octaves: int = 4,
                gain: float = 0.5) -> np.ndarray:
    """Cheap fBm by upsampling white noise at halving scales.

    Octaves are summed at a reduced working size and the sum is enlarged once
    at the end. Enlarging every octave to the full plate first allocates four
    buffers the size of the sheet to produce one, which on a continent plate
    was gigabytes of transient for a field whose finest detail is several
    pixels across anyway.
    """
    height, width = shape
    finest = float(scale) * (0.5 ** (octaves - 1))
    step = max(1, int(min(finest / 2.0, 8.0)))
    work_h, work_w = max(4, height // step), max(4, width // step)

    total = np.zeros((work_h, work_w), np.float32)
    amplitude, norm, current = 1.0, 0.0, float(scale) / step
    for _ in range(octaves):
        rows = max(2, int(work_h / max(current, 1)))
        columns = max(2, int(work_w / max(current, 1)))
        layer = rng.normal(0, 1, (rows, columns)).astype(np.float32)
        # PIL hands back a read-only view of its own buffer, so the scaling
        # has to go through the accumulate rather than in place.
        layer = np.asarray(Image.fromarray(layer, mode="F")
                           .resize((work_w, work_h), Image.BICUBIC))
        total += layer * amplitude
        del layer
        norm += amplitude
        amplitude *= gain
        current *= 0.5
    total /= max(norm, 1e-6)
    if (work_h, work_w) != (height, width):
        total = np.asarray(Image.fromarray(total, mode="F")
                           .resize((width, height), Image.BICUBIC))
    return total


def _soft(field: np.ndarray, radius: float) -> np.ndarray:
    """A separable box blur in pixels, wrapping in longitude.

    Written out rather than handed to PIL for two reasons: PIL's Gaussian
    filter refuses float images, and more importantly it treats the map seam
    as an edge. A shoreline crossing the antimeridian would soften against
    nothing on one side and come out with a visible join down the middle of
    the ocean.
    """
    radius = int(round(float(radius)))
    if radius < 1:
        return field
    window = 2 * radius + 1
    out = np.asarray(field, dtype=np.float32)
    # Latitude is an edge; longitude is a ring.
    padded = np.pad(out, ((radius, radius), (0, 0)), mode="edge")
    out = sum(padded[offset:offset + out.shape[0], :]
              for offset in range(window)) / window
    padded = np.pad(out, ((0, 0), (radius, radius)), mode="wrap")
    out = sum(padded[:, offset:offset + out.shape[1]]
              for offset in range(window)) / window
    return out


def crinkled_mask(mask: np.ndarray, scale: int, *, detail: float,
                  seed: int, stream: int = 0) -> np.ndarray:
    """Upsample a boolean mask by `scale` and put a coast back on its edge.

    Returns a boolean array `scale` times larger in each direction. With
    `detail` at zero this is a plain smoothed upsample, which is the same
    silhouette the simulation produced, only without the chamfers.
    """
    mask = np.asarray(mask, dtype=bool)
    scale = max(1, int(scale))
    height, width = mask.shape
    if scale == 1 and detail <= 0.0:
        return mask

    target = (width * scale, height * scale)
    soft = np.asarray(Image.fromarray(mask.astype(np.float32), mode="F")
                      .resize(target, Image.BICUBIC))
    soft = _soft(soft, max(1.0, scale * EDGE_SOFTNESS))

    if detail > 0.0:
        rng = detail_rng(seed, stream)
        crinkle = value_noise(rng, soft.shape,
                              max(3.0, scale * DETAIL_WAVELENGTH), 4)
        # The window keeps the noise on the transition, where the mask is
        # genuinely uncertain, and off the open ocean and the deep interior,
        # where it is not.
        window = np.clip(TRANSITION_WINDOW * soft * (1.0 - soft), 0.0, 1.0)
        soft = soft + crinkle * float(detail) * window
    return soft > 0.5


def describe(scale: int, detail: float) -> str:
    """One line for the dossier, or "" when the maps are plain data."""
    scale = max(1, int(scale))
    if scale <= 1 and detail <= 0.0:
        return ""
    parts = []
    if scale > 1:
        parts.append(f"rendered at {scale}x grid resolution")
    if detail > 0.0:
        parts.append(f"sub-cell shoreline detail at {detail:.2f}")
    return ("Data maps: " + ", ".join(parts)
            + ". The shoreline is drawn within the model's own one-cell "
              "tolerance and is not resolved coastline.")


def _fill_from_class(rgb: np.ndarray, source: np.ndarray,
                     grid) -> np.ndarray:
    """Every pixel repainted with the colour of the nearest `source` cell.

    Upsampling a sheet whose land and sea are different colours smears one
    into the other across the shore, so a crinkle that pushes the coast a
    little seaward would paint the new land in half-ocean blue. Filling each
    class outward first means both sides are already the right colour
    wherever the crinkled shoreline lands.
    """
    from .sphere import jump_flood_distance
    _distance, seed = jump_flood_distance(grid, np.asarray(source, dtype=bool))
    flat = rgb.reshape(-1, rgb.shape[-1])
    index = np.clip(seed, 0, flat.shape[0] - 1)
    return np.where(seed[..., None] >= 0, flat[index], rgb)


def apply_detail(rgb: np.ndarray, land: np.ndarray, grid, *, scale: int,
                 detail: float, seed: int, stream: int = 0,
                 coast_darkening: float = 0.42) -> np.ndarray:
    """Redraw a finished data sheet at `scale`, with a crinkled shoreline.

    Takes the sheet the renderer already produced at grid resolution and the
    land mask it was drawn from. Returns a sheet `scale` times larger whose
    land and sea meet along a coast rather than along a staircase.

    The colouring is not recomputed — this is the same map, drawn finer.
    """
    rgb = np.asarray(rgb, dtype=np.float32)
    land = np.asarray(land, dtype=bool)
    scale = max(1, int(scale))
    if scale == 1 and detail <= 0.0:
        return rgb

    height, width = land.shape
    target = (width * scale, height * scale)

    def enlarge(field):
        return np.stack([
            np.asarray(Image.fromarray(field[..., channel], mode="F")
                       .resize(target, Image.BICUBIC))
            for channel in range(field.shape[-1])], axis=-1)

    land_rgb = enlarge(_fill_from_class(rgb, land, grid))
    sea_rgb = enlarge(_fill_from_class(rgb, ~land, grid))
    mask = crinkled_mask(land, scale, detail=detail, seed=seed, stream=stream)
    out = np.where(mask[..., None], land_rgb, sea_rgb)

    # Re-ink the coastline on the shoreline that was actually drawn.
    if coast_darkening < 1.0:
        edge = mask & ~(
            np.roll(mask, 1, 0) & np.roll(mask, -1, 0)
            & np.roll(mask, 1, 1) & np.roll(mask, -1, 1))
        out = np.where(edge[..., None], out * coast_darkening, out)
    return np.clip(out, 0, 255)
