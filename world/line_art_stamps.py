"""The line-art symbols as Render Studio stamps.

Render Studio's Illustrated mountains and forests are sprites stamped where
the sheet places them (world/map_illustration.py ``render_mountains`` and
``render_forests``); the drawn and painted stamp styles each make their own.
The ``line_art`` stamp style makes them from the line-art symbol family
(world/map_symbols.py): the same pen drawings the World map and the book map
use, rasterised once per size, so a Render Studio sheet can carry the
hatched mountains and scalloped woods of a hand-inked map.

The calls are ``map_illustration.Stamps``'s; each returns ``(image,
anchor_x, anchor_y)`` with the anchor where the stamp stands, within the
reach the layers allow for the drawn stamps.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw

from . import map_symbols as ms
from .symbol_paths import subpaths

SUPERSAMPLE = 3
CACHE_LIMIT = 2048
INK = (43, 38, 32, 255)
PAPER = (246, 240, 225, 255)
#: Trees stand this tall in their drawing's units (world/map_symbols.py).
TREE_UNITS = 0.85
#: The drawn stamps' tree kinds (map_illustration.TREE_KINDS), as line art.
TREES = {0: "conifer", 1: "broadleaf", 2: "jungle", 3: "dead", 4: "reeds"}


def _lod(px: float) -> int:
    lod = 0
    for index, edge in enumerate(ms.LOD_FROM_PX):
        if px >= edge:
            lod = index
    return lod


def _raster(layers: List[Dict[str, Any]], scale: float, anchor: Tuple[float, float],
            box: Tuple[float, float, float, float], lod: int) -> Tuple[Image.Image, int, int]:
    """A drawing's layers at ``scale`` pixels a unit, cropped to ``box`` (in
    units), with ``anchor`` (in units) as the stamp's foot."""
    x0, y0, x1, y1 = box
    width = max(2, int(math.ceil((x1 - x0) * scale)))
    height = max(2, int(math.ceil((y1 - y0) * scale)))
    k = scale * SUPERSAMPLE
    image = Image.new("RGBA", (width * SUPERSAMPLE, height * SUPERSAMPLE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def at(points):
        return [((x - x0) * k, (y - y0) * k) for x, y in points]
    for layer in layers:
        if layer["lod"] > lod:
            continue
        for points, closed in subpaths(layer["d"]):
            xy = at(points)
            if layer.get("stroke"):
                if closed:
                    xy = xy + xy[:1]
                draw.line(xy, fill=INK, width=max(1, int(round(float(layer["width"]) * k))), joint="curve")
            elif len(xy) >= 3:
                draw.polygon(xy, fill=INK if layer["role"] == "dot" else PAPER)
    image = image.resize((width, height), Image.Resampling.LANCZOS)
    ax = int(round((anchor[0] - x0) * scale))
    ay = int(round((anchor[1] - y0) * scale))
    return image, ax, ay


def _dead_tree(variant: int) -> List[Dict[str, Any]]:
    """A bare tree: a trunk and a few forked branches, no crown."""
    rng = ms._rng(170, variant)
    foot, top = 0.42, 0.42 - TREE_UNITS
    trunk = [[(0.0, foot), (0.0, top + 0.25)]]
    branches = []
    for side in (-1, 1):
        for index in range(2):
            y = top + 0.3 + 0.18 * index + rng.uniform(-0.03, 0.03)
            branches.append([(0.0, y), (side * rng.uniform(0.14, 0.22), y - rng.uniform(0.12, 0.2))])
    return [ms._layer("ink", ms._lines(trunk), 0, stroke=True, width=0.04),
            ms._layer("ink", ms._lines(branches), 0, stroke=True, width=0.024)]


def _tree_layers(kind: int, variant: int) -> List[Dict[str, Any]]:
    name = TREES.get(int(kind), "broadleaf")
    if name == "dead":
        return _dead_tree(variant)
    if name == "reeds":
        return ms._ink_reeds(variant % ms.variants("reeds"))
    rng = ms._rng(175, ms.KINDS.index(name), variant)
    return ms._ink_tree(name, 0.0, 0.42 - 0.08, TREE_UNITS, rng)


class LineArtStamps:
    """Pen-and-ink sprites, drawn once per size and shape and reused."""

    painted = False

    def __init__(self, seed: int, colours: Any = None):
        self.seed = int(seed)
        self.cache: Dict[Any, Tuple[Image.Image, int, int]] = {}

    def _get(self, key, mirror: bool, builder):
        sized = key + (bool(mirror),)
        if sized in self.cache:
            return self.cache[sized]
        if key not in self.cache:
            if len(self.cache) >= CACHE_LIMIT:
                self.cache.clear()
            self.cache[key] = builder()
        image, ax, ay = self.cache[key]
        if mirror:
            image, ax = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT), image.width - 1 - ax
        self.cache[sized] = (image, ax, ay)
        return self.cache[sized]

    def tree(self, kind: int, variant: int, height: int, mirror: bool):
        height = max(int(height), 2)
        scale = height / TREE_UNITS
        return self._get(("tree", int(kind), int(variant) % 4, height), mirror,
                         lambda: _raster(_tree_layers(kind, int(variant) % 4), scale, (0.0, 0.42),
                                         (-0.5, 0.42 - TREE_UNITS - 0.05, 0.5, 0.46), _lod(height)))

    def mountain(self, variant: int, width: int, snow: int, mirror: bool):
        width = max(int(width), 4)
        v, s = int(variant) % ms.variants("mountain"), max(0, min(int(snow), ms.SNOW_LEVELS - 1))
        return self._get(("mountain", v, s, width), mirror,
                         lambda: _raster(ms._ink_massif(v, s, False), width, (0.0, 0.3),
                                         (-0.62, -0.56, 0.62, 0.34), _lod(width)))

    def hill(self, variant: int, width: int, mirror: bool):
        width = max(int(width), 4)
        v = int(variant) % ms.variants("hill")
        return self._get(("hill", v, width), mirror,
                         lambda: _raster(ms._ink_hill(v), width, (0.0, 0.18), (-0.52, -0.14, 0.52, 0.22),
                                         _lod(width)))

    def volcano(self, variant: int, width: int, mirror: bool):
        width = max(int(width), 4)
        v = int(variant) % ms.variants("volcano")
        return self._get(("volcano", v, width), mirror,
                         lambda: _raster(ms._ink_volcano(v), width, (0.0, 0.3), (-0.54, -0.62, 0.54, 0.34),
                                         _lod(width)))

    def dune(self, variant: int, width: int, mirror: bool):
        width = max(int(width), 4)
        v = int(variant) % ms.variants("dunes")
        return self._get(("dune", v, width), mirror,
                         lambda: _raster(ms._ink_dunes(v), width, (0.0, 0.3), (-0.5, -0.4, 0.5, 0.46),
                                         _lod(width)))
