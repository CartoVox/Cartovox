"""Paper textures for Render Studio sheets, drawn from noise rather than photographs.

A parchment wash, a paper's grain, grunge and a linen weave are each a
darkness field over the sheet's own pixels, multiplied over the map below by
default the way a printed map takes the colour of the paper it is printed
on. Nothing is read from the world: a texture is the paper, not the ground.

The noise is value noise on an integer lattice hashed in 32 bits, so any
pixel can be worked out on its own. A tile and its neighbour therefore draw
the same paper across their join, and a 16K sheet tiled at 2,048 pixels
matches one drawn whole. Every feature is sized against the sheet (a
hundredth of its shorter side, as the map furniture is), so the 1,024-pixel
preview shows the paper the 8K sheet will be printed on.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Tuple

import numpy as np

#: The textures an author can choose, the first being the default.
DESIGNS: Tuple[str, ...] = ("parchment", "grain", "grunge", "linen", "cold_press", "woodgrain")

#: What the designs are called where an author chooses one.
DESIGN_LABELS: Dict[str, str] = {
    "parchment": "Parchment", "grain": "Paper grain",
    "grunge": "Grunge", "linen": "Linen weave",
    "cold_press": "Watercolour paper", "woodgrain": "Woodblock grain",
}

#: The stain ink a texture darkens towards until the author picks a colour.
DEFAULT_INK = (122, 92, 56)

_MASK = np.uint64(0xFFFFFFFF)


def _hash(ix: np.ndarray, iy: np.ndarray, seed: int) -> np.ndarray:
    """A 32-bit integer hash of lattice points, as values in 0..1."""
    h = (ix.astype(np.uint64) * np.uint64(374761393)
         + iy.astype(np.uint64) * np.uint64(668265263)
         + np.uint64(seed & 0xFFFFFFFF) * np.uint64(2246822519)) & _MASK
    h = ((h ^ (h >> np.uint64(13))) * np.uint64(1274126177)) & _MASK
    h = h ^ (h >> np.uint64(16))
    return h.astype(np.float64) / 4294967295.0


def value_noise(xs: np.ndarray, ys: np.ndarray, cell: float, seed: int) -> np.ndarray:
    """Smooth noise in 0..1 at sheet coordinates ``xs`` (columns) by ``ys``
    (rows), with features about ``cell`` pixels across."""
    fx = xs / cell
    fy = ys / cell
    x0 = np.floor(fx)
    y0 = np.floor(fy)
    tx = fx - x0
    ty = fy - y0
    tx = tx * tx * (3 - 2 * tx)
    ty = ty * ty * (3 - 2 * ty)
    # Offset so the lattice indices stay positive for any sheet position.
    ix = (x0 + 1048576).astype(np.int64)[None, :]
    iy = (y0 + 1048576).astype(np.int64)[:, None]
    a = _hash(ix, iy, seed)
    b = _hash(ix + 1, iy, seed)
    c = _hash(ix, iy + 1, seed)
    d = _hash(ix + 1, iy + 1, seed)
    top = a + (b - a) * tx[None, :]
    bottom = c + (d - c) * tx[None, :]
    return top + (bottom - top) * ty[:, None]


def fbm(xs: np.ndarray, ys: np.ndarray, cell: float, seed: int, octaves: int = 4) -> np.ndarray:
    """Octaves of value noise, halving in size and weight, in 0..1."""
    total = np.zeros((len(ys), len(xs)))
    weight, norm = 1.0, 0.0
    for octave in range(octaves):
        total += weight * value_noise(xs, ys, cell, seed + 101 * octave)
        norm += weight
        weight *= .5
        cell = max(cell / 2.0, .75)
    return total / norm


def darkness(design: str, xs: np.ndarray, ys: np.ndarray, unit: float, seed: int) -> np.ndarray:
    """How far each pixel darkens towards the stain ink, 0..1."""
    if design == "grain":
        tooth = fbm(xs, ys, max(unit * .18, .75), seed, 2)
        cloud = fbm(xs, ys, unit * 9, seed + 7, 3)
        return np.clip((tooth - .35) * .55 + (cloud - .5) * .18, 0, 1)
    if design == "linen":
        period = max(unit * .45, 2.0)
        wobble = (fbm(xs, ys, unit * 3, seed, 2) - .5) * period * .6
        warp = .5 + .5 * np.sin(2 * np.pi * (xs[None, :] + wobble) / period)
        weft = .5 + .5 * np.sin(2 * np.pi * (ys[:, None] - wobble) / period)
        slub = fbm(xs, ys, unit * .7, seed + 3, 2)
        return np.clip(.05 + .16 * np.maximum(warp, weft) * slub + (slub - .5) * .1, 0, 1)
    if design == "grunge":
        blotch = fbm(xs, ys, unit * 14, seed, 4)
        stains = np.clip((blotch - .55) / .25, 0, 1) ** 1.5
        specks = value_noise(xs, ys, max(unit * .22, .75), seed + 11)
        dust = np.clip((specks - .93) / .07, 0, 1)
        scuff = fbm(xs * .25, ys * 2.5, unit * 2, seed + 5, 3)
        scratches = np.clip((np.abs(scuff - .5) < .012) * 1.0, 0, 1) * .5
        return np.clip(.08 + stains * .55 + dust * .8 + scratches * .35, 0, 1)
    if design == "cold_press":
        # Watercolour paper: pigment settles in the valleys of a rough sheet
        # (granulation, a fine speckle in clumps), and a wash that dried
        # unevenly leaves soft blooms with a darker rim where the water
        # stopped.
        tooth = fbm(xs, ys, max(unit * .3, .75), seed, 3)
        clump = fbm(xs, ys, unit * 2.2, seed + 13, 2)
        granules = np.clip((tooth - .5) * 1.6, 0, 1) * (.35 + .65 * clump)
        bloom = fbm(xs, ys, unit * 16, seed + 41, 4)
        rim = np.clip(1 - np.abs(bloom - .58) / .035, 0, 1)
        pooled = np.clip((bloom - .58) / .25, 0, 1)
        return np.clip(.03 + granules * .3 + rim * .14 + pooled * .1, 0, 1)
    if design == "woodgrain":
        # The block's grain printed through the ink: long rings that wander
        # along the sheet, closer together where the knot pulls them, and
        # the odd gouge left by the knife.
        drift = (fbm(xs * .12, ys, unit * 6, seed, 3) - .5) * unit * 9
        period = max(unit * .9, 3.0)
        rings = .5 + .5 * np.sin(2 * np.pi * (ys[:, None] + drift) / period)
        rings = rings ** 6
        fleck = fbm(xs * .08, ys * 1.5, max(unit * .5, .75), seed + 23, 2)
        gouge = np.clip((fleck - .78) / .12, 0, 1)
        return np.clip(.04 + rings * .16 + gouge * .22, 0, 1)
    # Parchment: a mottled wash, darker stains with a tide mark at their edge,
    # and long fibres laid along the sheet.
    wash = fbm(xs, ys, unit * 22, seed, 5)
    stain = fbm(xs, ys, unit * 11, seed + 17, 3)
    tide = np.clip(1 - np.abs(stain - .64) / .018, 0, 1)
    pooled = np.clip((stain - .64) / .2, 0, 1)
    fibre = fbm(xs * .18, ys, unit * .9, seed + 29, 2)
    return np.clip(.1 + (wash - .5) * .45 + pooled * .22 + tide * .18 + (fibre - .5) * .12, 0, 1)


def render(window: Any) -> np.ndarray:
    """One tile of the paper layer: the stain ink, at each pixel's darkness."""
    from .cartography import style
    spec = style(window.plan, "paper")
    design = spec.get("design", DESIGNS[0])
    width = int(window.plan["resolution"]["width"])
    height = int(window.plan["resolution"]["height"])
    unit = min(width, 2 * height) / 100.0 * float(spec.get("size", 1))
    seed = int(window.source.seed or 0) if window.source is not None else 0
    xs = np.arange(window.size[0], dtype=np.float64) + window.origin[0] + .5
    ys = np.arange(window.size[1], dtype=np.float64) + window.origin[1] + .5
    dark = darkness(design, xs, ys, unit, seed)
    ink = np.array(_ink(spec), dtype=np.float64)
    rgb = 255.0 * (1 - dark[..., None]) + ink * dark[..., None]
    pixels = np.empty(dark.shape + (4,), dtype=np.uint8)
    pixels[..., :3] = np.clip(np.rint(rgb), 0, 255).astype(np.uint8)
    pixels[..., 3] = 255
    return pixels


def _ink(spec: Mapping[str, Any]) -> Tuple[int, int, int]:
    value = spec.get("color")
    if not value:
        return DEFAULT_INK
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def clean_design(layer: str, value: Any) -> str:
    if layer != "paper" or value not in DESIGNS:
        raise ValueError("unknown paper texture")
    return value


def catalog() -> Dict[str, Any]:
    return {"designs": [{"id": design, "label": DESIGN_LABELS[design]} for design in DESIGNS]}
