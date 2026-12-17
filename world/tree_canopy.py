"""The Tree canopy view of continent and region maps (FK-7).

Close up, the map's woods are drawn as clumps of tree crowns over the bare
ground the natural colour paints under them, with shrubs and a grass mottle
between; zoomed out the clumps fade into an even tint of the same cover, so
the view never turns to noise. Everything is read from the world's own
fields, cell by cell:

* **Tree cover** is the saved ``canopy``, thinned on steep ground and along
  rivers (the stream's own cell shows through a gap in the crowns) and none
  on lakes or the sea.
* **Shrub and grass cover** come from each biome's share of open ground
  (:data:`COVER`), less where the trees close over it.
* **Steepness** is judged at the crowns' scale: a cell's slope over its
  width understates the ground the trees stand on, so it is carried down to
  :data:`CROWN_KM` by the Hurst exponent the refined relief uses
  (continent_views.REFINE_HURST).

The crowns are placed by position on the map's frame, never by tile: each
lattice point of a level's crown spacing holds at most one crown, its offset,
size, height and tone hashed from the point and the world's seed, so a crown
cut by a tile's edge is drawn whole across it, and a Fine or Finest tile
draws the same crowns over its own cover. Groves (where crowns cluster) are
smooth noise fixed on the frame, so a wood keeps its clearings at every
zoom. A crown's size follows the cover at each pixel, so the crowns at a
wood's edge shrink into it rather than being cut.

Nothing here is saved; the world's files are never written.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

#: The view's id on continent and region maps.
VIEW = "tree_canopy"
#: Bumped when the drawing changes: part of every Tree canopy tile's cache
#: key, so a tile drawn by older rules is never served (the disk cache's
#: names already carry the app's code revision; this holds within one).
VERSION = 1

#: The canopy layer's opacity, in percent: the reader's choice, 10 to 100.
OPACITY_MIN = 10
OPACITY_MAX = 100
OPACITY_DEFAULT = 70

#: Crown spacing in tile pixels: a level draws the lattice whose spacing,
#: a power of two of cells, is from this to twice it.
CROWN_PX = 7.0
#: The coarsest crown lattice, in cells: zoomed out past it, its crowns
#: fade into the even tint between these spacings in pixels.
CROWN_MAX_LOG2 = 0
CROWN_MIN_LOG2 = -7
FADE_PX = (2.5, 6.5)
#: A crown's radius and the share of the spacing its centre may move.
RADIUS = (0.42, 0.60)
JITTER = 0.20
#: A shrub's lattice is half the crowns', its bushes smaller and lower.
SHRUB_RADIUS = (0.30, 0.46)
SHRUB_HEIGHT = 0.45
#: The cover over which a crown grows from nothing to its full size.
GROW = 0.18
#: Light from the north-west, 45 degrees up, as the hill shading's.
LIGHT = np.array((-0.5, -0.5, math.sqrt(0.5)), dtype=np.float32)
#: A crown's shadow falls this share of the spacing to the south-east.
SHADOW_SHIFT = 0.22
SHADOW_DARK = 0.38


def reach_split(radius: Tuple[float, float], px: float) -> Tuple[float, float]:
    """Only the 2 x 2 lattice points nearest a pixel can reach it, so a
    lattice is drawn from four, not nine: a crown, its shadow and its soft
    edge reach past its cell's middle no further than ``split`` on the far
    side. The soft edge is half a pixel, held to the most the margin allows
    (only for the trees, under 7 pixels apart, where they fade out). Returns
    the pixels a lattice unit is drawn at for the edge, and the split."""
    reach = JITTER + radius[1] - 0.5
    room = 0.5 * (1.0 - 2.0 * reach - SHADOW_SHIFT)
    if room <= 0.0:
        raise ValueError("crowns this large reach past the nearest lattice points")
    px = max(float(px), 0.5 / room)
    edge = 0.5 / px
    return px, 0.5 * ((reach + SHADOW_SHIFT + edge) + (1.0 - reach - edge))
#: Groves: smooth noise fixed on the frame, two wavelengths in cells (not
#: powers of two, so no grove lines up with the lattices), and its weight
#: against each crown's own chance.
GROVE_SPACING = (0.37, 1.43)
GROVE_WEIGHT = 0.55
#: The ground a crown stands on, in km: steepness is judged at this scale.
CROWN_KM = 0.03
HURST = 0.75
#: Tree, shrub and grass cover fall to nothing between these slopes (degrees).
TREE_SLOPE = (24.0, 42.0)
SHRUB_SLOPE = (32.0, 50.0)
GRASS_SLOPE = (38.0, 58.0)
#: A river's cell keeps this share of its trees and shrubs.
RIVER_TREES = 0.2
RIVER_SHRUBS = 0.5
#: The even tint is what the crowns average to, so zooming out neither
#: lightens nor darkens a wood. Measured on a level 768-pixel block at 12
#: pixels a cell over three seeds (tests/test_tree_canopy.py holds it): the
#: share of ground the crowns and their shadows cover at cover 0, 0.1 ... 1,
#: and the crowns' mean light.
EVEN_STOPS = np.linspace(0.0, 1.0, 11, dtype=np.float32)
TREE_COVER = (0.0, 0.002, 0.023, 0.099, 0.238, 0.406, 0.564, 0.683, 0.742, 0.759, 0.761)
TREE_SHADOW = (0.0, 0.002, 0.014, 0.048, 0.098, 0.140, 0.164, 0.166, 0.159, 0.155, 0.155)
SHRUB_COVER = (0.0, 0.001, 0.013, 0.056, 0.136, 0.235, 0.333, 0.410, 0.450, 0.461, 0.462)
SHRUB_SHADOW = (0.0, 0.001, 0.010, 0.036, 0.078, 0.124, 0.166, 0.193, 0.204, 0.206, 0.206)
TREE_LIGHT = 0.830
SHRUB_LIGHT = 0.818
#: The grass mottle's mean (``paint``: 0.55 + 0.4 x noise about 0).
GRASS_SHARE = 0.55
SALT = 0x7C3A_9E11

_DEFAULT = (0.15, 0.25, (62, 104, 52), (112, 124, 70), (150, 160, 92))
#: Each generated biome's open ground: shrub and grass shares, then the
#: colours of its crowns, shrubs and grass. Water, ice and bare sand none.
COVER: Dict[str, Tuple[float, float, tuple, tuple, tuple]] = {
    "ocean": (0.0, 0.0, _DEFAULT[2], _DEFAULT[3], _DEFAULT[4]),
    "shelf": (0.0, 0.0, _DEFAULT[2], _DEFAULT[3], _DEFAULT[4]),
    "reef": (0.0, 0.0, _DEFAULT[2], _DEFAULT[3], _DEFAULT[4]),
    "lake": (0.0, 0.0, _DEFAULT[2], _DEFAULT[3], _DEFAULT[4]),
    "salt_pan": (0.0, 0.0, _DEFAULT[2], (150, 140, 100), (190, 180, 140)),
    "ice_cap": (0.0, 0.0, _DEFAULT[2], _DEFAULT[3], _DEFAULT[4]),
    "polar_desert": (0.02, 0.02, _DEFAULT[2], (120, 118, 96), (160, 156, 128)),
    "tundra": (0.35, 0.45, (56, 82, 62), (110, 118, 82), (150, 150, 110)),
    "alpine": (0.20, 0.40, (48, 78, 60), (104, 116, 82), (150, 155, 115)),
    "taiga": (0.20, 0.15, (38, 72, 58), (92, 110, 74), (140, 150, 100)),
    "cold_steppe": (0.25, 0.60, (70, 96, 60), (130, 128, 90), (176, 168, 112)),
    "cold_desert": (0.12, 0.10, (80, 96, 62), (136, 128, 96), (182, 170, 128)),
    "temperate_forest": (0.15, 0.20, (66, 110, 48), (100, 124, 62), (140, 166, 88)),
    "temperate_rain": (0.25, 0.15, (36, 86, 56), (76, 112, 64), (120, 156, 92)),
    "temperate_grass": (0.08, 0.85, (72, 110, 52), (120, 132, 72), (150, 170, 84)),
    "mediterranean": (0.55, 0.30, (92, 108, 58), (118, 122, 72), (186, 170, 108)),
    "hot_desert": (0.06, 0.03, (100, 110, 60), (146, 132, 90), (196, 178, 128)),
    "semi_arid": (0.40, 0.30, (96, 108, 58), (138, 128, 86), (196, 176, 118)),
    "savanna": (0.20, 0.80, (98, 112, 48), (130, 130, 70), (196, 180, 98)),
    "monsoon_forest": (0.20, 0.20, (64, 104, 40), (104, 126, 58), (160, 168, 86)),
    "tropical_rain": (0.20, 0.10, (28, 84, 40), (60, 108, 52), (104, 150, 76)),
    "marsh": (0.15, 0.85, (60, 96, 62), (96, 120, 78), (110, 148, 96)),
    "mangrove": (0.30, 0.15, (42, 90, 62), (80, 110, 72), (110, 140, 92)),
    "swamp": (0.30, 0.40, (40, 78, 52), (78, 104, 66), (108, 140, 90)),
    "bog": (0.30, 0.60, (58, 84, 60), (104, 112, 78), (126, 140, 98)),
    "salt_marsh": (0.10, 0.70, (60, 96, 62), (110, 120, 86), (138, 150, 102)),
    "sand_dunes": (0.02, 0.02, _DEFAULT[2], (150, 140, 100), (200, 184, 136)),
    "tall_grass_prairie": (0.06, 0.90, (70, 108, 50), (118, 132, 70), (148, 172, 80)),
    "short_grass_prairie": (0.08, 0.80, (76, 104, 56), (130, 130, 80), (182, 176, 110)),
    "flooded_grassland": (0.08, 0.85, (60, 100, 60), (100, 124, 78), (118, 160, 104)),
    "montane_grassland": (0.15, 0.75, (52, 86, 58), (110, 122, 80), (150, 162, 104)),
    "built_ground": (0.05, 0.20, _DEFAULT[2], _DEFAULT[3], (150, 158, 104)),
}

#: The map key's swatches: the crowns of the main kinds of wood, then the
#: open ground's cover.
KEY = (
    ("taiga", 2, "Needleleaf crowns"),
    ("temperate_forest", 2, "Broadleaf crowns"),
    ("tropical_rain", 2, "Tropical crowns"),
    ("mediterranean", 3, "Shrubs"),
    ("tall_grass_prairie", 4, "Grass"),
)


def _table() -> np.ndarray:
    """Per biome value: shrub share, grass share, then crown, shrub and grass
    RGB (11 columns); authors' own biomes take the default."""
    from .biomes import GENERATED_BIOMES
    rows = []
    for row in GENERATED_BIOMES:
        shrub, grass, crown, bush, blade = COVER.get(row[0], _DEFAULT)
        rows.append([shrub, grass, *crown, *bush, *blade])
    return np.asarray(rows, dtype=np.float32)


_TABLE: Optional[np.ndarray] = None


def table() -> np.ndarray:
    global _TABLE
    if _TABLE is None:
        _TABLE = _table()
    return _TABLE


def _rows(biome: np.ndarray) -> np.ndarray:
    t = table()
    return t[np.clip(np.asarray(biome, dtype=np.int64), 0, len(t) - 1)]


def _smoothstep(low: float, high: float, value: np.ndarray) -> np.ndarray:
    t = np.clip((np.asarray(value, dtype=np.float32) - low) / (high - low), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def crown_slope(elevation: np.ndarray, cell_km: float) -> np.ndarray:
    """Each cell's slope in degrees at the crowns' scale (:data:`CROWN_KM`):
    its slope over the cell carried down by the Hurst scaling."""
    z = np.asarray(elevation, dtype=np.float32)
    if min(z.shape) < 2:
        return np.zeros(z.shape, dtype=np.float32)
    step = max(float(cell_km), 1e-6) * 1000.0
    dy, dx = np.gradient(z, step)
    tangent = np.hypot(dx, dy)
    carried = (max(float(cell_km), CROWN_KM) / CROWN_KM) ** (1.0 - HURST)
    return np.degrees(np.arctan(tangent * carried)).astype(np.float32)


def cover(fields: Mapping[str, np.ndarray], cell_km: float) -> np.ndarray:
    """Tree, shrub and grass cover (0..1) of each cell, ``(h, w, 3)``, from
    the saved canopy, biomes, slope, rivers and lakes."""
    land = np.asarray(fields["land"], dtype=bool)
    canopy = np.clip(np.asarray(fields["canopy"], dtype=np.float32), 0.0, 1.0)
    lake = np.asarray(fields["lake"], dtype=bool) if "lake" in fields else np.zeros_like(land)
    river = (np.asarray(fields["is_river"], dtype=bool) if "is_river" in fields
             else np.zeros_like(land)) & land
    slope = crown_slope(fields["elevation"], cell_km)
    rows = _rows(fields["biome_id"])
    ground = (land & ~lake).astype(np.float32)
    open_ground = 1.0 - 0.6 * canopy
    trees = canopy * (1.0 - _smoothstep(*TREE_SLOPE, slope)) \
        * np.where(river, RIVER_TREES, 1.0)
    shrubs = rows[..., 0] * open_ground * (1.0 - _smoothstep(*SHRUB_SLOPE, slope)) \
        * np.where(river, RIVER_SHRUBS, 1.0)
    grass = rows[..., 1] * open_ground * (1.0 - _smoothstep(*GRASS_SLOPE, slope))
    out = np.stack([trees, shrubs, grass], axis=-1) * ground[..., None]
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def ground_rgb(fields: Mapping[str, np.ndarray], radius_km: float) -> np.ndarray:
    """The ground under the trees: the natural colour of the cells with
    their canopy taken off (continent_views.natural_rgb), unshaded."""
    from .continent_views import natural_rgb
    bare = dict(fields)
    bare["canopy"] = np.zeros(np.shape(fields["land"]), dtype=np.float32)
    return natural_rgb(bare, radius_km)


def parse_opacity(text) -> int:
    """The opacity asked for, in percent, held to 10..100; the default when
    none or an unreadable one is asked."""
    if text is None or text == "":
        return OPACITY_DEFAULT
    try:
        value = int(round(float(str(text))))
    except (TypeError, ValueError):
        return OPACITY_DEFAULT
    if not math.isfinite(value):
        return OPACITY_DEFAULT
    return max(OPACITY_MIN, min(OPACITY_MAX, value))


def seed(world_dir: str, subject) -> int:
    """The crowns' seed: the world's own, mixed with the map it is on."""
    import zlib
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        world = int(config.get("seed") or 0)
    except (TypeError, ValueError):
        world = 0
    return (world * 0x9E3779B1 + zlib.crc32(str(subject).encode("utf-8")) + SALT) & 0xFFFFFFFF


# ---------------------------------------------------------------------------
# The crowns at the pixels
# ---------------------------------------------------------------------------

def lattice_log2(scale: float) -> Tuple[int, float]:
    """The crown lattice a level draws (its spacing, ``2 ** k`` cells) and
    how much of it shows (1 close up, fading to 0 as it nears a pixel)."""
    k = int(math.ceil(math.log2(CROWN_PX / max(float(scale), 1e-9))))
    k = max(CROWN_MIN_LOG2, min(CROWN_MAX_LOG2, k))
    spacing_px = (2.0 ** k) * float(scale)
    shown = float(_smoothstep(FADE_PX[0], FADE_PX[1], np.float32(spacing_px)))
    return k, shown


def _hashes(ly: np.ndarray, lx: np.ndarray, seed_value: int, count: int) -> list:
    from .continent_views import _hash_unit
    return [_hash_unit(ly, lx, (seed_value * 0x2545F491 + 0x9E37 * (k + 1)) & 0xFFFFFFFF)
            .astype(np.float32) for k in range(count)]


def _layer(rows: np.ndarray, cols: np.ndarray, spacing: float, scale: float,
           density: np.ndarray, seed_value: int, radius: Tuple[float, float],
           height: float) -> Dict[str, np.ndarray]:
    """One lattice of crowns over the pixels: for each pixel the highest
    crown over it (its height in cells, its surface's light and its tone),
    how much of the pixel crowns cover, and how much a crown's shadow does.

    ``rows`` and ``cols`` are the pixels' positions on the frame in cells
    (1-D each), ``density`` the cover at each pixel. Every value is a
    function of the position and the seed alone."""
    gy = np.asarray(rows, dtype=np.float64) / spacing
    gx = np.asarray(cols, dtype=np.float64) / spacing
    iy = np.floor(gy).astype(np.int64)
    ix = np.floor(gx).astype(np.int64)
    fy = (gy - iy).astype(np.float32)
    fx = (gx - ix).astype(np.float32)
    ly = np.arange(int(iy.min()) - 1, int(iy.max()) + 2)
    lx = np.arange(int(ix.min()) - 1, int(ix.max()) + 2)
    jx, jy, size, lift, tone, chance = _hashes(ly, lx, seed_value, 6)
    from .continent_views import gradient_noise
    grove = np.zeros(chance.shape, dtype=np.float32)
    for k, wavelength in enumerate(GROVE_SPACING):
        grove += gradient_noise((ly + 0.5) * spacing, (lx + 0.5) * spacing, wavelength,
                                (seed_value ^ (0x51F1 * (k + 3))) & 0xFFFFFFFF).astype(np.float32)
    grove = np.clip(0.5 + 0.35 * grove, 0.0, 1.0)
    # A crown's threshold: its own chance, pulled toward its grove's.
    threshold = (1.0 - GROVE_WEIGHT) * chance + GROVE_WEIGHT * grove
    cx = 0.5 + JITTER * (2.0 * jx - 1.0)
    cy = 0.5 + JITTER * (2.0 * jy - 1.0)
    full = radius[0] + (radius[1] - radius[0]) * size
    lift = 0.35 * lift
    # Per pixel, the 2 x 2 lattice points that can reach it (SPLIT): from
    # ``low`` on each axis, and that point and the next.
    px, split = reach_split(radius, float(spacing) * float(scale))
    px = np.float32(px)
    low_y = np.where(fy < split, -1, 0)
    low_x = np.where(fx < split, -1, 0)
    r0 = (iy - ly[0]) + low_y
    c0 = (ix - lx[0]) + low_x
    fy = fy - low_y.astype(np.float32)
    fx = fx - low_x.astype(np.float32)
    shape = (len(gy), len(gx))
    best = np.full(shape, -1.0, dtype=np.float32)
    covered = np.zeros(shape, dtype=np.float32)
    shadow = np.zeros(shape, dtype=np.float32)
    win = np.full(shape, -1, dtype=np.int8)
    density = np.asarray(density, dtype=np.float32)
    half = np.float32(0.5)
    k = 0
    for dj in (0, 1):
        rr = (r0 + dj)[:, None]
        oy = (fy - dj)[:, None]
        for di in (0, 1):
            cc = (c0 + di)[None, :]
            dx = (fx - di)[None, :] - cx[rr, cc]
            dy = oy - cy[rr, cc]
            grown = np.clip((density - threshold[rr, cc]) * np.float32(1.0 / GROW) + half,
                            0.0, 1.0)
            r = full[rr, cc] * np.sqrt(grown)
            some = r > 0.0
            d2 = dx * dx + dy * dy
            z = np.sqrt(np.maximum(r * r - d2, 0.0)) + lift[rr, cc] * r
            edge = np.clip((r - np.sqrt(d2)) * px + half, 0.0, 1.0) * some
            take = (edge > 0.0) & (z > best)
            np.copyto(best, z, where=take)
            np.copyto(win, np.int8(k), where=take)
            np.maximum(covered, edge, out=covered)
            dx -= np.float32(SHADOW_SHIFT)
            dy -= np.float32(SHADOW_SHIFT)
            cast = np.clip((r - np.sqrt(dx * dx + dy * dy)) * px + half, 0.0, 1.0)
            np.maximum(shadow, cast * some, out=shadow)
            k += 1
    # The highest crown over each pixel, read again.
    wdj = np.maximum(win, 0) // 2
    wdi = np.maximum(win, 0) % 2
    rr = r0[:, None] + wdj
    cc = c0[None, :] + wdi
    nx = fx[None, :] - wdi - cx[rr, cc]
    ny = fy[:, None] - wdj - cy[rr, cc]
    grown = np.clip((density - threshold[rr, cc]) * np.float32(1.0 / GROW) + half, 0.0, 1.0)
    rad = np.maximum(full[rr, cc] * np.sqrt(grown), 1e-6)
    tint = np.where(win >= 0, tone[rr, cc], 0.0)
    # The dome's light at the pixel.
    ux = np.clip(nx / rad, -1.0, 1.0)
    uy = np.clip(ny / rad, -1.0, 1.0)
    uz = np.sqrt(np.maximum(1.0 - ux * ux - uy * uy, 0.0))
    light = np.clip(ux * LIGHT[0] + uy * LIGHT[1] + uz * LIGHT[2], 0.0, 1.0)
    return {"height": np.maximum(best, 0.0) * spacing * height, "cover": covered,
            "shadow": shadow * (1.0 - covered), "light": light, "tone": tint}


def _colours(biome: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    rows = _rows(biome)
    return rows[..., 2:5], rows[..., 5:8], rows[..., 8:11]


def paint(values: Mapping[str, np.ndarray], land: np.ndarray, shade: np.ndarray, *,
          opacity: Optional[int] = None) -> np.ndarray:
    """RGB (0..255, float) of the Tree canopy view from fields sampled at the
    pixels: ``_canopy`` (tree, shrub and grass cover), ``_canopy_ground``
    (the bare ground's colour), ``biome_id`` and the light ``shade``.

    ``values["_canopy_at"]`` is ``(rows, cols, scale, seed)``: the pixels'
    positions on the frame in cells, pixels a cell, and the crowns' seed.
    Without it (a whole picture with no tiles) the view is its even tint."""
    opacity = parse_opacity(opacity) / 100.0
    land = np.asarray(land, dtype=bool)
    shade = np.asarray(shade, dtype=np.float32)
    ground = np.asarray(values["_canopy_ground"], dtype=np.float32) \
        * np.where(land, 0.78 + 0.30 * shade, 1.0)[..., None]
    amount = np.clip(np.asarray(values["_canopy"], dtype=np.float32), 0.0, 1.0)
    amount = amount * land[..., None]
    trees, shrubs, grass = amount[..., 0], amount[..., 1], amount[..., 2]
    crown_rgb, shrub_rgb, grass_rgb = _colours(values["biome_id"])
    lit = (0.85 + 0.25 * shade)[..., None]
    # The even tint: the crowns' averages (TREE_COVER ...) as shares of the
    # ground: crowns, the shrubs they leave in sight, and the open ground
    # (its grass), of which the shadows (cast only on open ground) darken a part.
    tree_f = np.interp(trees, EVEN_STOPS, TREE_COVER).astype(np.float32)
    tree_s = np.interp(trees, EVEN_STOPS, TREE_SHADOW).astype(np.float32)
    shrub_f = np.interp(shrubs, EVEN_STOPS, SHRUB_COVER).astype(np.float32) * (1.0 - tree_f)
    shrub_s = np.interp(shrubs, EVEN_STOPS, SHRUB_SHADOW).astype(np.float32) * (1.0 - tree_f)
    open_ground = np.maximum(1.0 - tree_f - shrub_f, 0.0)
    shadow = np.minimum(tree_s + 0.5 * shrub_s, open_ground)
    blades = GRASS_SHARE * grass[..., None]
    floor = ground * (1.0 - blades) + grass_rgb * lit * blades
    even = (floor * (open_ground - SHADOW_DARK * shadow)[..., None]
            + shrub_rgb * lit * SHRUB_LIGHT * shrub_f[..., None]
            + crown_rgb * lit * TREE_LIGHT * tree_f[..., None])
    at = values.get("_canopy_at")
    shown = 0.0
    if at is not None:
        rows, cols, scale, seed_value = at
        k, shown = lattice_log2(scale)
    if shown <= 0.0 or not (trees.any() or shrubs.any() or grass.any()):
        layer = even
    else:
        spacing = 2.0 ** k
        tree = _layer(rows, cols, spacing, scale, trees, seed_value, RADIUS, 1.0)
        bush = _layer(rows, cols, spacing / 2.0, scale, shrubs, seed_value ^ 0x5B5B,
                      SHRUB_RADIUS, SHRUB_HEIGHT) if shrubs.any() else None
        # Grass: the ground mottled at the crowns' scale and half of it.
        from .continent_views import gradient_noise
        mottle = (gradient_noise(rows, cols, spacing * 0.9, seed_value ^ 0x6A11)
                  + 0.5 * gradient_noise(rows, cols, spacing * 0.37, seed_value ^ 0x6A12))
        mottle = np.clip(0.55 + 0.4 * mottle.astype(np.float32), 0.0, 1.0)
        blades = (grass * mottle)[..., None]
        detail = ground * (1.0 - blades) + grass_rgb * lit * blades
        shadow = tree["shadow"]
        if bush is not None:
            shadow = np.maximum(shadow, 0.5 * bush["shadow"])
        detail = detail * (1.0 - SHADOW_DARK * shadow)[..., None]
        if bush is not None:
            b = bush["cover"][..., None]
            bush_lit = (0.55 + 0.55 * bush["light"] + 0.16 * (bush["tone"] - 0.5))[..., None]
            on_top = (bush["height"] > tree["height"])[..., None]
            under = b * np.where(on_top, 1.0, 1.0 - tree["cover"][..., None])
            detail = detail * (1.0 - under) + shrub_rgb * lit * bush_lit * under
        c = tree["cover"][..., None]
        crown_lit = (0.55 + 0.55 * tree["light"] + 0.18 * (tree["tone"] - 0.5))[..., None]
        detail = detail * (1.0 - c) + crown_rgb * lit * crown_lit * c
        layer = shown * detail + (1.0 - shown) * even
    out = ground * (1.0 - opacity) + layer * opacity
    return np.where(land[..., None], out, ground)


def key_entries() -> list:
    """The map key's swatches, as :func:`paint`'s even tint draws them."""
    from .biomes import BIOME_INDEX
    t = table()
    out = []
    for biome, column, label in KEY:
        row = t[BIOME_INDEX[biome]]
        rgb = row[2 + 3 * (column - 2):5 + 3 * (column - 2)]
        out.append(["#%02x%02x%02x" % tuple(int(round(float(v))) for v in rgb), label])
    return out
