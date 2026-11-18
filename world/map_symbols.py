"""Map symbols: the saved, reusable vector drawings the map lays over its terrain.

A mountain, a stand of conifers, a tuft of steppe grass or a reef is drawn
once here as vector paths and reused wherever the placement
(``world/symbol_placement.py``) puts one. The browser draws them as SVG over
the map at any zoom, so a symbol is never a picture scaled up: it is redrawn
from its paths at the size it is seen (docs/continent-maps.md, decision 6
and rule 9).

Each symbol is a list of layers in a unit box centred on the origin, x east
and y down, the symbol one unit across. A layer is one SVG path with a role
(``lit``, ``shade``, ``ink``, ``snow`` and the rest) and the level of detail
it first appears at:

* ``0`` - the silhouette and its outline, for a symbol a few pixels across;
* ``1`` - shaded faces, snow, crowns and water, for an ordinary size;
* ``2`` - hatching, spurs and fronds, for a symbol seen large.

The shapes follow the Illustrated realm's own stamps
(``map_illustration.Stamps``): the same silhouettes, faces, creases and tree
crowns, lit from the west, written as paths instead of painted into sprites.

A **set** colours the roles for one map style. ``illustrated`` takes the
Illustrated artwork's colours (``map_illustration.DEFAULT_COLOURS``);
``relief`` is a quieter ink drawing for the relief looks. A new style's set is
a new entry in ``SETS``: a role-to-paint table, nothing else. ``line_art`` is
the one set with drawings of its own: every subject again in pen and ink,
hatched rather than shaded, for black-and-white maps and book maps.

Every drawing comes from a fixed seed, so the library is the same in every
world and every session, and a client may keep it for good.
"""
from __future__ import annotations

import functools
import math
from typing import Dict, List, Sequence, Tuple

import numpy as np

#: Bumped whenever a drawing or a set's paint changes; it keys clients' copies.
VERSION = 2

#: Fixed seed: the library is one drawing for every world.
LIBRARY_SEED = 20261029

#: Levels of detail, and the size on screen (CSS pixels) from which each is drawn.
LODS = 3
LOD_FROM_PX = (0, 18, 44)

#: Drawings per subject.
VARIANTS = 4
#: Snow on a mountain: none, caps, deep.
SNOW_LEVELS = 3

#: Every subject the placement can choose, in the order the key lists them.
KINDS = (
    "mountain", "peak", "hill", "ridge", "volcano",
    "conifer", "broadleaf", "jungle", "taiga",
    "marsh", "reeds", "dunes", "scrub", "grass", "farmland",
    "glacier", "cliff", "reef",
)
#: Subjects drawn turned to the ground's grain (a ridge's crest, a cliff's
#: edge, a dune's crest); the rest stand upright.
TURNED = frozenset(("ridge", "cliff", "dunes"))
#: The most cells of the level shown a subject is drawn across (the
#: placement keeps CAP cells clear round a coarser symbol). Relief keeps the
#: full CAP; ground cover is drawn smaller, so a coarse tree never stands
#: over the mountains beside it: a sheet ranks its subjects by size, high
#: ground first, as a cartographer draws a range bigger than a wood.
DRAWN_CAP = {
    "conifer": 1.45, "broadleaf": 1.45, "jungle": 1.5, "taiga": 1.45,
    "marsh": 1.4, "reeds": 1.3, "scrub": 1.3, "grass": 1.2, "farmland": 1.5,
}


def drawn_cap(symbol_id: str, cap: float) -> float:
    """Cells of the level shown a symbol is drawn across at most."""
    return min(float(cap), DRAWN_CAP.get(str(symbol_id).split(".")[0], float(cap)))

Point = Tuple[float, float]


def _rng(*keys: int) -> np.random.Generator:
    return np.random.default_rng([LIBRARY_SEED, *[int(k) for k in keys]])


def _n(value: float) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _poly(points: Sequence[Point], closed: bool = True) -> str:
    head, *rest = points
    d = f"M{_n(head[0])} {_n(head[1])}" + "".join(f"L{_n(x)} {_n(y)}" for x, y in rest)
    return d + ("Z" if closed else "")


def _lines(segments: Sequence[Sequence[Point]]) -> str:
    return "".join(_poly(segment, closed=False) for segment in segments)


def _circle(cx: float, cy: float, r: float) -> str:
    return (f"M{_n(cx - r)} {_n(cy)}a{_n(r)} {_n(r)} 0 1 0 {_n(2 * r)} 0"
            f"a{_n(r)} {_n(r)} 0 1 0 {_n(-2 * r)} 0Z")


def _circles(rows: Sequence[Tuple[float, float, float]]) -> str:
    return "".join(_circle(*row) for row in rows)


def _ellipse(cx: float, cy: float, rx: float, ry: float) -> str:
    return (f"M{_n(cx - rx)} {_n(cy)}a{_n(rx)} {_n(ry)} 0 1 0 {_n(2 * rx)} 0"
            f"a{_n(rx)} {_n(ry)} 0 1 0 {_n(-2 * rx)} 0Z")


def _layer(role: str, d: str, lod: int = 0, *, stroke: bool = False, width: float = 0.0,
           opacity: float = 1.0) -> Dict:
    layer = {"role": role, "d": d, "lod": int(lod)}
    if stroke:
        layer["stroke"] = True
        layer["width"] = round(float(width), 4)
    if opacity < 1.0:
        layer["opacity"] = round(float(opacity), 3)
    return layer


# ---------------------------------------------------------------------------
# Drawings
# ---------------------------------------------------------------------------

def _crossing(path: Sequence[Point], y_line: float) -> Point:
    """Where a path walking up from its foot first rises above ``y_line``."""
    for (x0, y0), (x1, y1) in zip(path, path[1:]):
        if (y0 - y_line) * (y1 - y_line) <= 0 and y0 != y1:
            t = (y_line - y0) / (y1 - y0)
            return x0 + (x1 - x0) * t, y_line
    return path[-1]


def _massif(variant: int, snow: int, steep: bool) -> List[Dict]:
    """A mountain: silhouette, lit west face, shaded east face, crease, snow.

    ``steep`` is a peak: a narrower foot, a higher summit and sharper
    shoulders, the shape a high, steep mountain reads as on a map.
    """
    rng = _rng(10 + int(steep), variant)
    half = 0.36 if steep else 0.5
    base_y = 0.3
    summit = (rng.uniform(-0.1, 0.1) * half * 2, -0.48 if steep else rng.uniform(-0.4, -0.3))
    shoulders = 2 + variant % 2 if steep else 3 + variant % 2
    bump_side, bump_at = int(rng.integers(0, 2)), int(rng.integers(1, shoulders + 1))

    def ridge(x_start, side):
        points = []
        for index in range(1, shoulders + 1):
            t = index / (shoulders + 1)
            x = x_start + (summit[0] - x_start) * t + rng.uniform(-0.03, 0.03)
            y = base_y + (summit[1] - base_y) * (t ** (1.0 if steep else 1.3)) + rng.uniform(-0.04, 0.03)
            if side == bump_side and index == bump_at:
                y -= rng.uniform(0.05, 0.12)
            points.append((x, min(max(y, summit[1] + 0.02), base_y - 0.02)))
        return points

    left = ridge(-half, 0)
    right = ridge(half, 1)[::-1]
    crease_x = summit[0] + rng.uniform(0.06, 0.14) * half * 2
    crease = [(summit[0] + (crease_x - summit[0]) * t + rng.uniform(-0.02, 0.02),
               summit[1] + (base_y - summit[1]) * t) for t in (0.3, 0.6, 0.85)]
    silhouette = [(-half, base_y)] + left + [summit] + right + [(half, base_y)]
    east_face = [summit] + right + [(half, base_y), (crease_x, base_y)] + crease[::-1]
    layers = [
        _layer("lit", _poly(silhouette)),
        _layer("shade", _poly(east_face), 1, opacity=0.55),
    ]
    if snow > 0:
        line_y = summit[1] + (base_y - summit[1]) * (0.28 if snow == 1 else 0.55)
        west = [(-half, base_y)] + left + [summit]
        east = [(half, base_y)] + right[::-1] + [summit]
        a, b = _crossing(west, line_y), _crossing(east, line_y)
        top = [p for p in left + [summit] + right if p[1] < line_y]
        jag = [(x, line_y + (0.035 if index % 2 else -0.02))
               for index, x in enumerate(np.linspace(b[0], a[0], 7)[1:-1])]
        cap = [a] + top + [b] + jag
        layers.append(_layer("snow", _poly(cap), 1))
        layers.append(_layer("snow_shade", _poly([summit] + [p for p in right if p[1] < line_y]
                                                 + [b] + [(crease_x * 0.6 + summit[0] * 0.4, line_y)]), 1,
                             opacity=0.8))
    layers.append(_layer("ink", _poly(silhouette, closed=False), 0, stroke=True, width=0.035))
    layers.append(_layer("ink", _poly([summit] + crease + [(crease_x, base_y)], closed=False), 1,
                         stroke=True, width=0.022, opacity=0.8))
    spurs = []
    for x, y in left[1:] + right[:-1]:
        spurs.append([(x, y), (x + rng.uniform(-0.05, 0.05), min(y + rng.uniform(0.1, 0.18), base_y - 0.03))])
    for t in np.linspace(0.25, 0.8, 4):
        x0 = summit[0] + (crease_x - summit[0]) * t
        y0 = summit[1] + (base_y - summit[1]) * t
        spurs.append([(x0, y0), (x0 + rng.uniform(0.08, 0.16) * half * 2,
                                 min(y0 + rng.uniform(0.03, 0.08), base_y - 0.03))])
    layers.append(_layer("ink", _lines(spurs), 2, stroke=True, width=0.014, opacity=0.6))
    return layers


def _hill(variant: int) -> List[Dict]:
    rng = _rng(20, variant)
    base_y = 0.18
    rise = 0.3 + rng.uniform(-0.04, 0.04)
    dome = [(math.cos(math.pi * (1 - t)) * 0.5,
             base_y - math.sin(math.pi * (1 - t)) * rise * (1 + rng.uniform(-0.05, 0.05)))
            for t in np.linspace(0.0, 1.0, 15)]
    crest = rng.uniform(-0.05, 0.1)
    east = [p for p in dome if p[0] > crest] + [(crest, base_y)]
    hatch = []
    for index in range(3):
        x = crest + 0.08 + index * 0.1
        y = base_y - math.sqrt(max(0.0, 0.25 - x * x)) * rise * 1.8
        hatch.append([(x, y + 0.04), (x + 0.05, min(y + 0.14, base_y - 0.02))])
    return [
        _layer("lit", _poly(dome)),
        _layer("shade", _poly(east), 1, opacity=0.5),
        _layer("ink", _poly(dome, closed=False), 0, stroke=True, width=0.03),
        _layer("ink", _lines(hatch), 2, stroke=True, width=0.014, opacity=0.6),
    ]


def _ridge(variant: int) -> List[Dict]:
    """A long low ridge, crest across the symbol; it is turned to the grain."""
    rng = _rng(25, variant)
    xs = np.linspace(-0.5, 0.5, 11)
    crest = [(x, -0.12 * math.cos(x * math.pi) - rng.uniform(0.0, 0.05) - 0.04) for x in xs]
    foot = [(0.5, 0.12), (-0.5, 0.12)]
    body = crest + foot
    south_face = crest + [(0.5, 0.12)] + [(x, 0.12 - 0.04 * math.cos(x * math.pi)) for x in xs[::-1]][1:]
    hachures = [[(x, y + 0.02), (x + 0.02, y + 0.12 + rng.uniform(0.0, 0.04))]
                for x, y in crest[1:-1]]
    return [
        _layer("lit", _poly(body)),
        _layer("shade", _poly(south_face), 1, opacity=0.45),
        _layer("ink", _poly(crest, closed=False), 0, stroke=True, width=0.035),
        _layer("ink", _lines(hachures), 1, stroke=True, width=0.016, opacity=0.7),
    ]


def _volcano(variant: int) -> List[Dict]:
    rng = _rng(30, variant)
    base_y = 0.3
    top = -0.2 + rng.uniform(-0.03, 0.03)
    crater = 0.08 + rng.uniform(0.0, 0.03)

    def flank(sign):
        return [(sign * (t + rng.uniform(-0.02, 0.02)), y + rng.uniform(-0.02, 0.02))
                for t, y in ((0.32, 0.18), (0.2, 0.02), (0.13, -0.1))]

    left = [(-0.5, base_y)] + flank(-1) + [(-crater, top)]
    right = [(crater, top)] + flank(1)[::-1] + [(0.5, base_y)]
    crease = rng.uniform(0.0, 0.06)
    cone = left + right
    east = right + [(crease, base_y), (crease * 0.4, top)]
    drift = rng.uniform(0.1, 0.25)
    smoke = [(drift * t, top - 0.06 - 0.26 * t, 0.05 + 0.08 * t) for t in np.linspace(0.0, 1.0, 4)]
    lava = []
    for sign in (-1, 1):
        x0 = sign * crater * rng.uniform(0.3, 0.9)
        length = rng.uniform(0.12, 0.26)
        lava.append([(x0, top + 0.01), (x0 + sign * length * 0.4, top + length * 0.6),
                     (x0 + sign * length * 0.7, top + length)])
    return [
        _layer("smoke", _circles(smoke), 1, opacity=0.7),
        _layer("lit", _poly(cone)),
        _layer("shade", _poly(east), 1, opacity=0.55),
        _layer("lava", _lines(lava), 2, stroke=True, width=0.028),
        _layer("lava", _ellipse(0.0, top, crater * 1.15, 0.035), 1),
        _layer("ink", _poly(cone, closed=False), 0, stroke=True, width=0.035),
    ]


def _conifer(cx: float, foot: float, height: float, rng, tiers: int, slim: float = 1.0) -> Tuple[str, str, str]:
    """A tiered conifer: its outline, its lit west half and its trunk."""
    ys = np.linspace(0.0, 0.88, tiers + 1)
    widths = np.linspace(0.0, 0.42, tiers + 1) * rng.uniform(0.9, 1.1, tiers + 1) * slim
    left, right = [], []
    for index in range(1, tiers + 1):
        inner = 0.55 + 0.1 * rng.random()
        left += [(-widths[index], ys[index]), (-widths[index] * inner, ys[index])]
        right += [(widths[index], ys[index]), (widths[index] * inner, ys[index])]
    left = left[:-1] + [(-0.05, 0.88)]
    right = right[:-1] + [(0.05, 0.88)]
    outline = [(0.0, 0.0)] + left + right[::-1]
    west = [(0.0, 0.0)] + left + [(0.0, 0.88)]

    def place(points):
        return [(cx + x * height, foot - height + y * height) for x, y in points]

    trunk = place([(-0.05, 0.88), (-0.05, 1.0), (0.05, 1.0), (0.05, 0.88)])
    return _poly(place(outline)), _poly(place(west)), _poly(trunk)


def _crowns(cx: float, foot: float, height: float, rng, wide: float) -> List[Tuple[float, float, float]]:
    crowns = [(0.0, 0.38, 0.3), (-0.24 * wide, 0.5, 0.22), (0.24 * wide, 0.5, 0.22), (0.0, 0.18, 0.24),
              (-0.17 * wide, 0.28, 0.2), (0.17 * wide, 0.28, 0.2)]
    return [(cx + (x + rng.uniform(-0.03, 0.03)) * height, foot - height + (y + rng.uniform(-0.03, 0.03)) * height,
             r * rng.uniform(0.92, 1.08) * height) for x, y, r in crowns]


#: Where the trees of a forest symbol stand: (x, foot, height), back to front.
_STAND = ((-0.24, 0.12, 0.62), (0.22, 0.1, 0.66), (0.0, 0.42, 0.74))
_TAIGA_STAND = ((-0.3, 0.14, 0.58), (-0.04, 0.06, 0.62), (0.26, 0.16, 0.56), (0.1, 0.44, 0.7))


def _forest(kind: str, variant: int) -> List[Dict]:
    rng = _rng(40 + KINDS.index(kind), variant)
    layers: List[Dict] = []
    stand = _TAIGA_STAND if kind == "taiga" else _STAND
    for x, foot, height in stand:
        x += rng.uniform(-0.03, 0.03)
        foot = foot + 0.08
        height *= rng.uniform(0.92, 1.06)
        if kind in ("conifer", "taiga"):
            outline, west, trunk = _conifer(x, foot, height, rng, 2 if kind == "taiga" else 3,
                                            slim=0.62 if kind == "taiga" else 1.0)
            layers += [
                _layer("trunk", trunk, 1),
                _layer("tree", outline),
                _layer("tree_lit", west, 1, opacity=0.85),
                _layer("tree_ink", outline, 0, stroke=True, width=0.03),
            ]
            if kind == "taiga":
                top_y = foot - height
                layers.append(_layer("snow", _poly([(x, top_y), (x - 0.06 * height, top_y + 0.2 * height),
                                                    (x + 0.06 * height, top_y + 0.2 * height)]), 2))
        else:
            wide = 1.25 if kind == "jungle" else 1.0
            crowns = _crowns(x, foot, height, rng, wide)
            trunk_top = foot - height * (0.3 if kind == "broadleaf" else 0.38)
            layers += [
                _layer("trunk", _poly([(x - 0.025, foot), (x + 0.035, foot), (x + 0.02, trunk_top),
                                       (x - 0.015, trunk_top)]), 1),
                _layer("tree_ink", _circles([(cx, cy, r + 0.03) for cx, cy, r in crowns])),
                _layer("tree", _circles(crowns)),
                _layer("tree_shade", _circles([(cx + 0.03, cy + 0.04, r * 0.8) for cx, cy, r in crowns]), 1,
                       opacity=0.55),
                _layer("tree_lit", _circles([(cx - 0.035, cy - 0.035, r * 0.6) for cx, cy, r in crowns]), 1,
                       opacity=0.85),
            ]
            if kind == "jungle":
                top = foot - height * 0.66
                fronds = [[(x, top), (x + math.cos(a) * 0.3 * height, top + math.sin(a) * 0.22 * height + 0.02)]
                          for a in np.linspace(-2.6, -0.5, 4) + rng.uniform(-0.15, 0.15, 4)]
                layers.append(_layer("tree_ink", _lines(fronds), 2, stroke=True, width=0.016, opacity=0.6))
    return layers


def _marsh(variant: int) -> List[Dict]:
    rng = _rng(50, variant)
    water = [[(-0.42 + 0.1 * k, 0.22 + 0.06 * k), (-0.2 + 0.1 * k, 0.22 + 0.06 * k)] for k in range(3)]
    water += [[(0.05, 0.36), (0.38, 0.36)], [(-0.3, 0.42), (-0.05, 0.42)]]
    blades = []
    for tuft in (-0.22, 0.18):
        for index in range(5):
            x1 = tuft - 0.16 + 0.32 * index / 4 + rng.uniform(-0.03, 0.03)
            blades.append([(tuft + rng.uniform(-0.03, 0.03), 0.22), (x1, rng.uniform(-0.3, -0.1))])
    return [
        _layer("water", _lines(water), 0, stroke=True, width=0.03),
        _layer("reed", _lines(blades), 0, stroke=True, width=0.026),
    ]


def _reeds(variant: int) -> List[Dict]:
    rng = _rng(55, variant)
    stems, heads = [], []
    for index in range(6):
        x0 = -0.2 + 0.08 * index + rng.uniform(-0.02, 0.02)
        x1 = x0 + rng.uniform(-0.1, 0.1)
        y1 = rng.uniform(-0.42, -0.2)
        stems.append([(x0, 0.3), (x1, y1)])
        if index % 2 == 0:
            heads.append((x1, y1 + 0.06, 0.025, 0.07))
    return [
        _layer("water", _lines([[(-0.4, 0.32), (0.4, 0.32)]]), 1, stroke=True, width=0.03),
        _layer("reed", _lines(stems), 0, stroke=True, width=0.024),
        _layer("reed_head", "".join(_ellipse(*head) for head in heads), 1),
    ]


def _dunes(variant: int) -> List[Dict]:
    """Two or three crescent dunes, horns downwind; turned to the wind."""
    rng = _rng(60, variant)
    lit, shade, ink = [], [], []
    for cx, cy, w in ((-0.18, -0.14, 0.5), (0.2, 0.16, 0.44), (-0.28, 0.3, 0.3))[: 2 + variant % 2]:
        w *= rng.uniform(0.9, 1.1)
        back = [(cx + w / 2 * math.cos(a), cy - w * 0.28 * math.sin(a)) for a in np.linspace(math.pi, 0.0, 9)]
        slip = [(cx + w / 2 * math.cos(a) * 0.7, cy - w * 0.08 * math.sin(a)) for a in np.linspace(0.0, math.pi, 9)]
        lit.append(back + slip)
        shade.append(slip[::-1] + [(cx + w * 0.3, cy + w * 0.05), (cx - w * 0.3, cy + w * 0.05)])
        ink.append(back)
    return [
        _layer("sand", "".join(_poly(p) for p in lit)),
        _layer("sand_shade", "".join(_poly(p) for p in shade), 1, opacity=0.6),
        _layer("sand_ink", _lines(ink), 0, stroke=True, width=0.03),
    ]


def _scrub(variant: int) -> List[Dict]:
    rng = _rng(65, variant)
    bushes = [(rng.uniform(-0.32, 0.32), rng.uniform(-0.2, 0.25), rng.uniform(0.07, 0.12))
              for _ in range(3 + variant % 3)]
    dots = [(x + rng.uniform(-0.1, 0.1), y + 0.12, 0.018) for x, y, _r in bushes]
    return [
        _layer("bush", _circles(bushes)),
        _layer("bush_ink", _circles(bushes), 0, stroke=True, width=0.024),
        _layer("bush_ink", _circles(dots), 2),
    ]


def _grass(variant: int) -> List[Dict]:
    rng = _rng(70, variant)
    tufts = []
    for tx, ty in ((-0.2, 0.2), (0.18, 0.05))[: 1 + variant % 2] + ((0.02, 0.32),):
        for index in range(5):
            angle = -math.pi / 2 + (index - 2) * 0.35 + rng.uniform(-0.08, 0.08)
            length = rng.uniform(0.16, 0.26)
            tufts.append([(tx, ty), (tx + math.cos(angle) * length, ty + math.sin(angle) * length)])
    return [_layer("grass", _lines(tufts), 0, stroke=True, width=0.026)]


def _farmland(variant: int) -> List[Dict]:
    rng = _rng(75, variant)
    split_x, split_y = rng.uniform(-0.12, 0.12), rng.uniform(-0.1, 0.1)
    corners = {
        "nw": [(-0.45, -0.32), (split_x, -0.34), (split_x, split_y), (-0.46, split_y + 0.02)],
        "ne": [(split_x, -0.34), (0.44, -0.3), (0.46, split_y - 0.02), (split_x, split_y)],
        "sw": [(-0.46, split_y + 0.02), (split_x, split_y), (split_x - 0.02, 0.34), (-0.44, 0.32)],
        "se": [(split_x, split_y), (0.46, split_y - 0.02), (0.45, 0.33), (split_x - 0.02, 0.34)],
    }
    furrows = []
    for name in ("nw", "se") if variant % 2 else ("ne", "sw"):
        (x0, y0), (x1, _y1), (_x2, y2), _ = corners[name]
        for t in np.linspace(0.2, 0.8, 4):
            y = y0 + (y2 - y0) * t
            furrows.append([(x0 + 0.04, y), (x1 - 0.04, y)])
    return [
        _layer("field", _poly(corners["nw"]) + _poly(corners["se"])),
        _layer("field_alt", _poly(corners["ne"]) + _poly(corners["sw"])),
        _layer("hedge", "".join(_poly(p) for p in corners.values()), 1, stroke=True, width=0.024),
        _layer("hedge", _lines(furrows), 2, stroke=True, width=0.012, opacity=0.6),
    ]


def _glacier(variant: int) -> List[Dict]:
    rng = _rng(80, variant)
    rim = [(0.46 * math.cos(a) * rng.uniform(0.85, 1.05), 0.3 * math.sin(a) * rng.uniform(0.85, 1.05))
           for a in np.linspace(0.0, 2 * math.pi, 13)[:-1]]
    cracks = [[(x, y), (x + rng.uniform(0.06, 0.14), y + rng.uniform(-0.05, 0.05))]
              for x, y in ((-0.25, -0.08), (0.0, 0.05), (0.12, -0.12), (-0.1, 0.16))]
    return [
        _layer("ice", _poly(rim)),
        _layer("ice_shade", _poly([(x, y) for x, y in rim if y > -0.05] + [(-0.3, 0.05)]), 1, opacity=0.5),
        _layer("ice_ink", _poly(rim), 0, stroke=True, width=0.026),
        _layer("crevasse", _lines(cracks), 1, stroke=True, width=0.02),
    ]


def _cliff(variant: int) -> List[Dict]:
    """A cliff edge with ticks falling to the low side; turned to the slope."""
    rng = _rng(85, variant)
    edge = [(x, -0.08 + rng.uniform(-0.04, 0.04)) for x in np.linspace(-0.5, 0.5, 9)]
    ticks = [[(x, y + 0.02), (x + rng.uniform(-0.02, 0.02), y + 0.22 + rng.uniform(0.0, 0.08))]
             for x, y in edge[:-1]]
    return [
        _layer("rock", _poly(edge + [(0.5, 0.2), (-0.5, 0.2)]), 1, opacity=0.5),
        _layer("ink", _poly(edge, closed=False), 0, stroke=True, width=0.04),
        _layer("ink", _lines(ticks), 0, stroke=True, width=0.022),
    ]


def _reef(variant: int) -> List[Dict]:
    rng = _rng(90, variant)
    arc = [(0.45 * math.cos(a), 0.18 * math.sin(a) - 0.05) for a in np.linspace(math.pi * 1.05, 1.95 * math.pi, 9)]
    corals = [(x + rng.uniform(-0.03, 0.03), y + rng.uniform(-0.03, 0.03), 0.035) for x, y in arc[::2]]
    return [
        _layer("reef_wash", _poly(arc + [(x, y + 0.12) for x, y in arc[::-1]]), 1, opacity=0.6),
        _layer("reef", _lines([arc]), 0, stroke=True, width=0.035),
        _layer("reef", _circles(corals), 1, stroke=True, width=0.02),
    ]


def _drawing(kind: str, variant: int, snow: int = 0) -> List[Dict]:
    if kind in ("mountain", "peak"):
        return _massif(variant, snow, kind == "peak")
    if kind in ("conifer", "broadleaf", "jungle", "taiga"):
        return _forest(kind, variant)
    return {
        "hill": _hill, "ridge": _ridge, "volcano": _volcano, "marsh": _marsh, "reeds": _reeds,
        "dunes": _dunes, "scrub": _scrub, "grass": _grass, "farmland": _farmland,
        "glacier": _glacier, "cliff": _cliff, "reef": _reef,
    }[kind](variant)


# ---------------------------------------------------------------------------
# Line art: the same subjects in pen and ink, for black-and-white maps
# ---------------------------------------------------------------------------
#
# The line-art family draws every subject again as a pen drawing in the
# manner of a hand-inked book map: a mountain is its stroked outline with
# hatching down its shaded east face and a bare summit where snow lies; a
# forest is a stand of scalloped crowns or spiky firs on short trunks; a
# marsh is tufts over ruled water, a desert stippled dunes. Nothing is
# coloured: the ``paper`` role fills a symbol's body so the one in front hides
# the one behind, the ``ink`` role strokes and ``dot`` stipples. The drawings
# keep the colour families' ids, so the same placement serves both.


def _ridge_line(rng, half: float, base_y: float, summit: Point, shoulders: int, side: int,
                bump_side: int, bump_at: int, steep: bool) -> List[Point]:
    x_start = -half if side == 0 else half
    points = []
    for index in range(1, shoulders + 1):
        t = index / (shoulders + 1)
        x = x_start + (summit[0] - x_start) * t + rng.uniform(-0.03, 0.03)
        y = base_y + (summit[1] - base_y) * (t ** (1.0 if steep else 1.25)) + rng.uniform(-0.035, 0.025)
        if side == bump_side and index == bump_at:
            y -= rng.uniform(0.04, 0.1)
        points.append((x, min(max(y, summit[1] + 0.02), base_y - 0.02)))
    return points


def _along(path: Sequence[Point], t: float) -> Point:
    """The point a share ``t`` of the way along a polyline."""
    lengths = [math.dist(a, b) for a, b in zip(path, path[1:])]
    goal = max(0.0, min(1.0, t)) * sum(lengths)
    for (a, b), length in zip(zip(path, path[1:]), lengths):
        if goal <= length and length > 0:
            u = goal / length
            return a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u
        goal -= length
    return path[-1]


def _ink_massif(variant: int, snow: int, steep: bool) -> List[Dict]:
    """A pen mountain: its outline, hatching down the east face, and the
    summit left bare where snow lies."""
    rng = _rng(110 + int(steep), variant)
    half = 0.34 if steep else 0.48
    base_y = 0.3
    summit = (rng.uniform(-0.08, 0.08) * half * 2, -0.5 if steep else rng.uniform(-0.38, -0.3))
    shoulders = 2 + variant % 2 if steep else 3 + variant % 2
    bump_side, bump_at = int(rng.integers(0, 2)), int(rng.integers(1, shoulders + 1))
    left = _ridge_line(rng, half, base_y, summit, shoulders, 0, bump_side, bump_at, steep)
    right = _ridge_line(rng, half, base_y, summit, shoulders, 1, bump_side, bump_at, steep)[::-1]
    silhouette = [(-half, base_y)] + left + [summit] + right + [(half, base_y)]
    east = [summit] + right + [(half, base_y)]
    # A crease from the summit splits the lit face from the shaded one.
    crease_foot = summit[0] + rng.uniform(0.05, 0.12) * half * 2
    crease = [summit, (summit[0] + (crease_foot - summit[0]) * 0.5 + rng.uniform(-0.02, 0.02),
                       (summit[1] + base_y) / 2), (crease_foot, base_y - 0.06)]
    bare = (0.0, 0.18, 0.4)[min(int(snow), 2)]
    lines = {1: [], 2: []}
    count = 7 if steep else 6
    for index in range(count):
        t = bare + (1.0 - bare) * (index + 0.5) / count
        top = _along(east, t * 0.92)
        low = _along(crease, min(1.0, t + 0.15))
        foot = (top[0] + (low[0] - top[0]) * 0.75, top[1] + (low[1] - top[1]) * 0.75 + 0.03)
        foot = (foot[0], min(foot[1], base_y - 0.03))
        lines[1 if index % 2 == 0 else 2].append([top, foot])
    layers = [
        _layer("paper", _poly(silhouette)),
        _layer("ink", _poly(silhouette, closed=False), 0, stroke=True, width=0.04),
        _layer("ink", _poly(crease[: 2 if snow else 3], closed=False), 1, stroke=True, width=0.02),
        _layer("ink", _lines(lines[1]), 1, stroke=True, width=0.018),
        _layer("ink", _lines(lines[2]), 2, stroke=True, width=0.016),
    ]
    # Short foot strokes either side, where the mountain meets the ground.
    feet = [[(-half - 0.06, base_y), (-half + 0.04, base_y)], [(half - 0.04, base_y), (half + 0.08, base_y)]]
    layers.append(_layer("ink", _lines(feet), 2, stroke=True, width=0.016))
    return layers


def _ink_hill(variant: int) -> List[Dict]:
    rng = _rng(120, variant)
    base_y = 0.18
    rise = 0.26 + rng.uniform(-0.04, 0.04)
    dome = [(math.cos(math.pi * (1 - t)) * 0.48, base_y - math.sin(math.pi * (1 - t)) * rise)
            for t in np.linspace(0.0, 1.0, 15)]
    hatch = []
    for index in range(3):
        x = 0.12 + index * 0.1 + rng.uniform(-0.02, 0.02)
        y = base_y - math.sqrt(max(0.0, 0.23 - x * x)) * rise * 2.0
        hatch.append([(x, y + 0.04), (x - 0.03, min(y + 0.15, base_y - 0.02))])
    return [
        _layer("paper", _poly(dome)),
        _layer("ink", _poly(dome, closed=False), 0, stroke=True, width=0.034),
        _layer("ink", _lines(hatch[:2]), 1, stroke=True, width=0.016),
        _layer("ink", _lines(hatch[2:]), 2, stroke=True, width=0.016),
    ]


def _ink_ridge(variant: int) -> List[Dict]:
    rng = _rng(125, variant)
    xs = np.linspace(-0.5, 0.5, 11)
    crest = [(x, -0.12 * math.cos(x * math.pi) - rng.uniform(0.0, 0.05) - 0.04) for x in xs]
    body = crest + [(0.5, 0.12), (-0.5, 0.12)]
    hachures = [[(x, y + 0.02), (x + 0.03, y + 0.13 + rng.uniform(0.0, 0.04))] for x, y in crest[1:-1]]
    return [
        _layer("paper", _poly(body)),
        _layer("ink", _poly(crest, closed=False), 0, stroke=True, width=0.036),
        _layer("ink", _lines(hachures[::2]), 1, stroke=True, width=0.016),
        _layer("ink", _lines(hachures[1::2]), 2, stroke=True, width=0.016),
    ]


def _ink_volcano(variant: int) -> List[Dict]:
    rng = _rng(130, variant)
    base_y = 0.3
    top = -0.2 + rng.uniform(-0.03, 0.03)
    crater = 0.08 + rng.uniform(0.0, 0.03)
    left = [(-0.5, base_y), (-0.3, 0.16), (-0.18, 0.0), (-crater, top)]
    right = [(crater, top), (0.18, 0.0), (0.3, 0.16), (0.5, base_y)]
    cone = left + right
    hatch = [[_along(right, t), (_along(right, t)[0] - 0.08, min(_along(right, t)[1] + 0.12, base_y - 0.03))]
             for t in (0.25, 0.45, 0.65, 0.85)]
    puffs = []
    for index in range(3):
        cx = rng.uniform(-0.04, 0.12) + 0.05 * index
        cy = top - 0.1 - 0.09 * index
        r = 0.04 + 0.015 * index
        puffs.append([(cx + r * math.cos(a), cy + r * math.sin(a)) for a in np.linspace(0.3, 2.0 * math.pi - 0.3, 9)])
    return [
        _layer("paper", _poly(cone)),
        _layer("ink", _poly(cone, closed=False), 0, stroke=True, width=0.036),
        _layer("ink", _ellipse(0.0, top, crater, 0.03), 0, stroke=True, width=0.022),
        _layer("ink", _lines(hatch), 1, stroke=True, width=0.016),
        _layer("ink", _lines(puffs), 1, stroke=True, width=0.016),
    ]


def _scallop(cx: float, cy: float, r: float, bumps: int, rng) -> List[Point]:
    """A tree crown's outline: a circle edged with ``bumps`` scallops."""
    points = []
    for a in np.linspace(0.0, 2.0 * math.pi, bumps * 6 + 1):
        lobe = abs(math.sin(a * bumps / 2.0))
        points.append((cx + r * (0.84 + 0.16 * lobe) * math.cos(a),
                       cy + r * (0.84 + 0.16 * lobe) * math.sin(a) * 0.92))
    return points


def _ink_tree(kind: str, x: float, foot: float, height: float, rng) -> List[Dict]:
    """One pen tree standing at ``x``, ``foot``: a fir of stacked tiers, or a
    scalloped crown on a short trunk."""
    foot = foot + 0.08
    if kind in ("conifer", "taiga"):
        slim = 0.55 if kind == "taiga" else 0.8
        top = foot - height
        body = [(x, top)]
        tiers = 3 if kind == "conifer" else 4
        for index in range(1, tiers + 1):
            y = top + height * 0.85 * index / tiers
            w = height * 0.36 * slim * index / tiers
            body += [(x + w, y), (x + w * 0.45, y - height * 0.05)] if index < tiers else [(x + w, y)]
        left = [(2 * x - px, py) for px, py in body[1:]][::-1]
        outline = body + left
        trunk = [[(x, top + height * 0.85), (x, foot)]]
        return [
            _layer("paper", _poly(outline)),
            _layer("ink", _poly(outline), 0, stroke=True, width=0.026),
            _layer("ink", _lines(trunk), 1, stroke=True, width=0.022),
            _layer("ink", _lines([[(x, top + height * 0.2), (x, top + height * 0.8)]]), 2,
                   stroke=True, width=0.012),
        ]
    wide = 1.3 if kind == "jungle" else 1.0
    r = height * 0.34 * wide
    cy = foot - height + r
    crown = _scallop(x, cy, r, 7 if kind == "broadleaf" else 9, rng)
    trunk = [[(x, cy + r * 0.8), (x, foot)]]
    shade = [[(x + r * 0.2, cy + r * 0.1), (x + r * 0.55, cy + r * 0.45)],
             [(x + r * 0.4, cy - r * 0.15), (x + r * 0.7, cy + r * 0.15)]]
    return [
        _layer("paper", _poly(crown)),
        _layer("ink", _poly(crown), 0, stroke=True, width=0.026),
        _layer("ink", _lines(trunk), 0, stroke=True, width=0.022),
        _layer("ink", _lines(shade), 2, stroke=True, width=0.012),
    ]


def _ink_forest(kind: str, variant: int) -> List[Dict]:
    rng = _rng(140 + KINDS.index(kind), variant)
    stand = _TAIGA_STAND if kind == "taiga" else _STAND
    layers: List[Dict] = []
    for x, foot, height in stand:
        x += rng.uniform(-0.03, 0.03)
        height *= rng.uniform(0.92, 1.06)
        layers += _ink_tree(kind, x, foot, height, rng)
    return layers


def _ink_marsh(variant: int) -> List[Dict]:
    rng = _rng(150, variant)
    water = [[(-0.42 + 0.08 * k, 0.24 + 0.07 * k), (-0.22 + 0.08 * k, 0.24 + 0.07 * k)] for k in range(3)]
    water += [[(0.06, 0.38), (0.36, 0.38)]]
    tufts = []
    for tuft in (-0.2, 0.2):
        for index in range(5):
            angle = -math.pi / 2 + (index - 2) * 0.3 + rng.uniform(-0.06, 0.06)
            length = rng.uniform(0.18, 0.3) * (1.0 if index == 2 else 0.8)
            tufts.append([(tuft, 0.2), (tuft + math.cos(angle) * length, 0.2 + math.sin(angle) * length)])
    return [
        _layer("ink", _lines(tufts), 0, stroke=True, width=0.022),
        _layer("ink", _lines(water), 1, stroke=True, width=0.02),
    ]


def _ink_reeds(variant: int) -> List[Dict]:
    rng = _rng(155, variant)
    stems, heads = [], []
    for index in range(5):
        x0 = -0.18 + 0.09 * index + rng.uniform(-0.02, 0.02)
        x1 = x0 + rng.uniform(-0.08, 0.08)
        y1 = rng.uniform(-0.4, -0.2)
        stems.append([(x0, 0.3), (x1, y1)])
        if index % 2 == 0:
            heads.append(_ellipse(x1, y1 + 0.06, 0.022, 0.065))
    return [
        _layer("ink", _lines(stems), 0, stroke=True, width=0.02),
        _layer("ink", "".join(heads), 1, stroke=True, width=0.016),
        _layer("ink", _lines([[(-0.36, 0.32), (-0.1, 0.32)], [(0.06, 0.32), (0.34, 0.32)]]), 2,
               stroke=True, width=0.016),
    ]


def _stipple(rng, count: int, box: Tuple[float, float, float, float], r: float) -> str:
    x0, y0, x1, y1 = box
    return _circles([(rng.uniform(x0, x1), rng.uniform(y0, y1), r) for _ in range(count)])


def _ink_dunes(variant: int) -> List[Dict]:
    rng = _rng(160, variant)
    crests = []
    for cx, cy, w in ((-0.18, -0.12, 0.5), (0.2, 0.16, 0.44), (-0.26, 0.32, 0.3))[: 2 + variant % 2]:
        w *= rng.uniform(0.9, 1.1)
        crests.append([(cx + w / 2 * math.cos(a), cy - w * 0.26 * math.sin(a)) for a in np.linspace(math.pi, 0.0, 9)])
    return [
        _layer("ink", _lines(crests), 0, stroke=True, width=0.026),
        _layer("dot", _stipple(rng, 14, (-0.42, -0.1, 0.42, 0.4), 0.012), 1),
        _layer("dot", _stipple(rng, 14, (-0.42, -0.3, 0.42, 0.42), 0.01), 2),
    ]


def _ink_scrub(variant: int) -> List[Dict]:
    rng = _rng(165, variant)
    bushes = [(rng.uniform(-0.3, 0.3), rng.uniform(-0.18, 0.22), rng.uniform(0.06, 0.1))
              for _ in range(3 + variant % 2)]
    return [
        _layer("paper", _circles(bushes)),
        _layer("ink", _circles(bushes), 0, stroke=True, width=0.022),
        _layer("dot", _stipple(rng, 8, (-0.38, -0.2, 0.38, 0.36), 0.012), 1),
    ]


def _ink_grass(variant: int) -> List[Dict]:
    return [dict(layer, role="ink") for layer in _grass(variant)]


def _ink_farmland(variant: int) -> List[Dict]:
    """The fields' hedges from the first, their furrows from closer in."""
    hedges = [layer for layer in _farmland(variant) if layer["role"] == "hedge"]
    return [dict(layer, role="ink", lod=index) for index, layer in enumerate(hedges)]


def _ink_glacier(variant: int) -> List[Dict]:
    layers = _glacier(variant)
    rim, cracks = layers[0], layers[3]
    return [
        _layer("paper", rim["d"]),
        _layer("ink", rim["d"], 0, stroke=True, width=0.026),
        _layer("ink", cracks["d"], 1, stroke=True, width=0.016),
    ]


def _ink_cliff(variant: int) -> List[Dict]:
    return [layer for layer in _cliff(variant) if layer["role"] == "ink"]


def _ink_reef(variant: int) -> List[Dict]:
    rng = _rng(190, variant)
    arc = [(0.45 * math.cos(a), 0.18 * math.sin(a) - 0.05) for a in np.linspace(math.pi * 1.05, 1.95 * math.pi, 12)]
    return [
        _layer("dot", _circles([(x + rng.uniform(-0.02, 0.02), y, 0.022) for x, y in arc])),
        _layer("dot", _circles([(x, y + 0.07, 0.012) for x, y in arc[1::2]]), 1),
    ]


def _line_drawing(kind: str, variant: int, snow: int = 0) -> List[Dict]:
    if kind in ("mountain", "peak"):
        return _ink_massif(variant, snow, kind == "peak")
    if kind in ("conifer", "broadleaf", "jungle", "taiga"):
        return _ink_forest(kind, variant)
    return {
        "hill": _ink_hill, "ridge": _ink_ridge, "volcano": _ink_volcano, "marsh": _ink_marsh,
        "reeds": _ink_reeds, "dunes": _ink_dunes, "scrub": _ink_scrub, "grass": _ink_grass,
        "farmland": _ink_farmland, "glacier": _ink_glacier, "cliff": _ink_cliff, "reef": _ink_reef,
    }[kind](variant)


def variants(kind: str) -> int:
    return VARIANTS if kind in ("mountain", "peak", "conifer", "broadleaf", "jungle", "taiga", "hill") else 3


def symbol_id(kind: str, variant: int, snow: int = 0) -> str:
    """The library's name for one drawing: ``kind.variant``, and ``.snow``
    for a mountain or peak with snow on it."""
    if kind in ("mountain", "peak") and snow:
        return f"{kind}.{int(variant)}.s{int(snow)}"
    return f"{kind}.{int(variant)}"


# ---------------------------------------------------------------------------
# Sets: one per map style
# ---------------------------------------------------------------------------

def _hex(rgb) -> str:
    return "#" + "".join(f"{int(round(c)):02x}" for c in rgb[:3])


def _illustrated_paint() -> Dict[str, str]:
    from . import map_illustration as ill
    c = ill.DEFAULT_COLOURS
    trees = c["trees"]
    return {
        "lit": _hex(c["rock_lit"]), "shade": _hex(c["rock_ink"]), "ink": _hex(c["rock_ink"]),
        "snow": _hex(c["snow_lit"]), "snow_shade": _hex(c["snow_shade"]),
        "smoke": _hex(c["smoke"]), "lava": _hex(ill.LAVA), "rock": _hex(c["rock_shade"]),
        "tree": _hex(trees["broadleaf"][0]), "tree_lit": _hex(trees["broadleaf"][1]),
        "tree_ink": _hex(trees["broadleaf"][2]), "tree_shade": _hex(trees["broadleaf"][2]),
        "trunk": _hex(trees["broadleaf"][3]),
        "water": _hex(trees["marsh"][3]), "reed": _hex(trees["marsh"][2]), "reed_head": _hex((112, 82, 52)),
        "sand": "#e3c78f", "sand_shade": "#b48a52", "sand_ink": "#8a6436",
        "bush": "#9aa463", "bush_ink": "#566034", "grass": "#6e8a3c",
        "field": "#d9cf86", "field_alt": "#b9c46f", "hedge": "#5e6b34",
        "ice": _hex(c["sea_ice"]), "ice_shade": "#a9c3d2", "ice_ink": "#6f8ea3", "crevasse": "#6f8ea3",
        "reef": _hex((84, 172, 160)), "reef_wash": _hex(c["reef"]),
    }


def _relief_paint() -> Dict[str, str]:
    """A quiet pen drawing that sits on any coloured relief: brown rock, deep
    green trees, blue water, light fills that let the relief show through."""
    return {
        "lit": "#efe6d2", "shade": "#5b4632", "ink": "#4a3a2a",
        "snow": "#ffffff", "snow_shade": "#c9d3db",
        "smoke": "#d6d4d8", "lava": "#d9622b", "rock": "#8a7660",
        "tree": "#6f8f55", "tree_lit": "#9fbb7a", "tree_ink": "#2f4a2c", "tree_shade": "#2f4a2c",
        "trunk": "#5a4630",
        "water": "#3f6f8a", "reed": "#4d6a34", "reed_head": "#6b4f30",
        "sand": "#ead7ad", "sand_shade": "#a9824e", "sand_ink": "#7d5c34",
        "bush": "#a2a774", "bush_ink": "#5a5f38", "grass": "#5f7a3a",
        "field": "#e2d9a0", "field_alt": "#c7cd8e", "hedge": "#5a6338",
        "ice": "#f4f8fa", "ice_shade": "#b8cbd8", "ice_ink": "#6c8799", "crevasse": "#6c8799",
        "reef": "#3d8c8a", "reef_wash": "#bfe8dc",
    }


def _line_art_paint() -> Dict[str, str]:
    """Iron-gall ink on a warm paper, as a hand-inked map is drawn; a book
    map (world/book_map.py) prints the same drawings black on white."""
    return {"paper": "#f6f0e1", "ink": "#2b2620", "dot": "#2b2620"}


#: The line-art family's name: its own drawings, painted in ink alone.
LINE_ART = "line_art"

#: Map style sets: name -> how its roles are painted. ``FOR_STYLE`` says which
#: set each map look draws with; a look not listed draws the relief set.
SETS = {"relief": _relief_paint, "illustrated": _illustrated_paint, LINE_ART: _line_art_paint}
FOR_STYLE = {"illustrated": "illustrated", "ink_wash": LINE_ART, "woodcut": LINE_ART,
             "portolan": LINE_ART}
DEFAULT_SET = "relief"
#: Looks whose symbols are on unless the author turns them off.
SHOWN_BY_DEFAULT = frozenset(("illustrated",))


def set_for_style(map_style: str) -> str:
    return FOR_STYLE.get(str(map_style or ""), DEFAULT_SET)


@functools.lru_cache(maxsize=None)
def _drawings(family: str = "colour") -> Dict[str, Dict]:
    """Every symbol of one drawing family: ``colour`` (the shaded drawings
    the coloured sets paint) or ``line_art``."""
    draw = _line_drawing if family == LINE_ART else _drawing
    out: Dict[str, Dict] = {}
    for kind in KINDS:
        for variant in range(variants(kind)):
            for snow in range(SNOW_LEVELS if kind in ("mountain", "peak") else 1):
                out[symbol_id(kind, variant, snow)] = {
                    "kind": kind, "variant": variant, "snow": snow,
                    "layers": draw(kind, variant, snow)}
    return out


@functools.lru_cache(maxsize=None)
def library(set_name: str = DEFAULT_SET) -> Dict:
    """Every symbol's paths and the set's paint, as the client draws them.

    ``symbols`` maps a symbol id to its layers (``role``, ``d``, ``lod`` and,
    for a line, ``stroke`` and ``width`` in symbol units); ``paint`` maps each
    role to its colour in this set.
    """
    if set_name not in SETS:
        raise ValueError("unknown map symbol set")
    return {
        "version": VERSION, "set": set_name, "lods": LODS, "lod_from_px": list(LOD_FROM_PX),
        "kinds": list(KINDS), "turned": sorted(TURNED), "drawn_cap": dict(DRAWN_CAP),
        "paint": SETS[set_name](),
        "symbols": _drawings(LINE_ART if set_name == LINE_ART else "colour"),
    }
