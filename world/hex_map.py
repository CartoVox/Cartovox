"""An illustrated hex map: the hexcrawl sheet painted as a picture.

``world/hexcrawl.py`` reads a region of the saved world as numbered hexes and
draws them as flat colour. This paints the same hexes the way a hand-made hex
map is painted: every hex a textured terrain tile (grassland, forest, jungle,
hills, mountains, snow, desert, badlands, swamp, marsh, farmland and a few
more), a handful of stamps in it from the Drawn or Painted set, a textured
sea whose hexes lighten ring by ring towards the coast, rivers drawn as one
continuous curve from hex to hex, lakes, settlement icons, and optionally
names, realm borders along hex edges, hex numbers and a compass rose.

Everything is read, nothing is simulated. The terrain of a hex is the
hexcrawl's own reading (its commonest biome, whether it is mostly land),
folded onto a short list of hex terrains, with relief deciding hills and
mountains. Rivers are the world's own river graph (``hydrology_graph.json``)
laid onto the hex grid, so a river on the hex map runs where it runs on every
other map. A child map refined on its own ground (world/regional_refinement.py)
draws its own, finer rivers, so its hex map takes them from the refinement
instead, as its map does. Textures and stamp positions are seeded per hex from
the world's seed, so the same world, region and size always paint the same
picture.

With ``pins`` the places the author sees as pins on that map are marked too:
their own landmarks and hotspots, the pins of a child map and of the child
maps it was opened from, and the volcanoes and springs the map shows.

Colours are painted for the Illustrated look and carried to the world's own
map look (``map_illustration.look_mover``), the sea taken straight from the
look's sea colours by depth, so the hex map follows the look like every other
illustrated sheet.

A VTT lays its own hex grid over a picture. So the picture's hexes are a
whole number of pixels across, and the PNG carries that number, the hex
orientation and where the first hex's centre sits (``metadata``).
"""

from __future__ import annotations

import io
import json
import math
import os
from collections import deque
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_bbox as fallback_text_bbox
from PIL.PngImagePlugin import PngInfo

from . import hexcrawl
from .hexcrawl import SQRT3

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

#: Long sides a picture may be painted at; the modal offers the same.
LONG_SIDES = (2048, 4096, 8192, 12288, 16384)
DEFAULT_LONG_SIDE = 4096
#: The most pixels a picture may hold. A 16K landscape sheet is about 170
#: million; Pillow keeps four bytes a pixel, so painting one peaked at about
#: 1 GB (measured), which is as much as a desktop export should take.
MAX_PIXELS = 180_000_000
#: A hex narrower than this (flat side to flat side) cannot carry a stamp
#: anyone can read, so a picture that would make them smaller is refused.
MIN_HEX_PX = 24
#: The preview is small and may have hexes of a few pixels; it skips what
#: would not show.
PREVIEW_LONG_SIDE = 1024
#: Paper round the hexes, as a share of the long side.
MARGIN_SHARE = 0.02

#: Relief that makes a hex hills or mountains: its highest point, and how far
#: the ground within reach of it rises above its lowest.
MOUNTAIN_HIGHEST_M = 2400.0
MOUNTAIN_RELIEF_M = 900.0
MOUNTAIN_ALWAYS_M = 3400.0
HILLS_HIGHEST_M = 1100.0
HILLS_RELIEF_M = 380.0
#: How near a settlement a hex of good ground must be to be farmed, in hexes
#: (a capital's or a regional centre's fields reach one hex further).
FARM_REACH = 1
FARM_POTENTIAL = 0.02

#: The share of land hexes rivers may run through. The largest rivers are
#: kept, by discharge, until they reach it; every kept river keeps its whole
#: course to the sea.
RIVER_SHARE = 0.09
#: A refined child map's network is far denser than the world's graph (a
#: channel every few kilometres), so on it the largest channels are kept, by
#: the catchment through each hex, until they cover this share of its land.
FINE_RIVER_SHARE = 0.2
#: Rivers at least this many hexes long are drawn.
MIN_RIVER_HEXES = 2

#: The map's point features drawn as pins, as the map's own layers draw them:
#: the author's landmarks and imported notes, hotspots, and the landmarks the
#: map shows from the start. Settlements and places of power are already the
#: hex map's own icons.
PIN_CATEGORIES = {"story_pins": "pin", "imported_notes": "pin", "hotspots": "hotspot",
                  "active_volcanoes": "landmark", "hot_springs": "landmark"}
PIN_COLOURS = {"pin": "#ef886f", "hotspot": "#f2c14e"}
PIN_INK = (24, 20, 16)
#: What a players' copy leaves out, as its picture's metadata and a VTT
#: bundle's note say.
#: A story pin's own Players box (``overrides.json`` custom_pois): ticked,
#: players' copies show the pin whatever the campaign has revealed; unticked
#: (the default), the campaign's reveal rule decides.
STORY_PIN_PLAYERS = "show_players"
PLAYERS_COPY = ("Players' copy: pins marked GM only, hotspots, and story pins and places of power "
                "the active campaign has not revealed are left out.")

#: Ink is drawn twice the size and reduced, in tiles this many pixels a side,
#: so no mask the size of a 16K picture is ever held.
INK_TILE = 2048
INK_SUPERSAMPLE = 2

#: Noise streams, distinct from the Illustrated sheet's.
TEXTURE_STREAM = 505
STAMP_STREAM = 506
RIVER_STREAM = 507
#: A braided river's gravel bed on the hex map, as a multiple of its stroke:
#: wider than on a sheet, so its threads read at a hex's scale.
HEX_BRAID_CORRIDOR = 2.6

PAPER = (241, 234, 214)
FRAME_INK = (74, 62, 46)
OUTLINE_INK = (52, 44, 34)

#: The hex terrains, in the order the legend and tests read them.
TERRAINS = ("sea", "lake", "grassland", "steppe", "farmland", "forest", "taiga", "jungle", "hills",
            "mountains", "snow", "tundra", "desert", "badlands", "swamp", "marsh")
WATER = frozenset(("sea", "lake"))

#: Each biome's hex terrain before relief is considered.
BIOME_TERRAIN = {
    "ocean": "sea", "shelf": "sea", "reef": "sea", "lake": "lake", "salt_pan": "desert",
    "ice_cap": "snow", "polar_desert": "snow", "tundra": "tundra", "alpine": "mountains",
    "taiga": "taiga", "cold_steppe": "steppe", "cold_desert": "badlands",
    "temperate_forest": "forest", "temperate_rain": "forest", "temperate_grass": "grassland",
    "mediterranean": "forest", "hot_desert": "desert", "semi_arid": "steppe", "savanna": "steppe",
    "monsoon_forest": "jungle", "tropical_rain": "jungle", "marsh": "marsh", "mangrove": "swamp",
    "swamp": "swamp", "bog": "marsh", "salt_marsh": "marsh",
    "sand_dunes": "desert",
    "tall_grass_prairie": "grassland", "short_grass_prairie": "steppe",
    "montane_grassland": "grassland", "flooded_grassland": "marsh",
    "built_ground": "farmland",
}
#: Dry country that turns to badlands, not green hills, where it is rough.
DRY_BIOMES = frozenset(("hot_desert", "cold_desert", "semi_arid", "salt_pan", "sand_dunes"))
#: Terrains relief does not overrule: ice stays ice, and wetlands are flat.
RELIEF_KEEPS = frozenset(("snow", "swamp", "marsh", "lake", "sea"))
FARMABLE = frozenset(("grassland", "steppe", "forest"))

#: Each terrain's paint in the Illustrated look: ground, shade and light.
#: Deep, saturated earth colours, as a painted hex board has them: olive
#: grass, dark forest, grey rock, ochre sand and a brown waste.
PALETTE = {
    "grassland": ((150, 172, 58), (106, 128, 38), (186, 202, 88)),
    "steppe": ((158, 148, 64), (116, 106, 42), (190, 178, 94)),
    "farmland": ((198, 160, 84), (148, 114, 56), (226, 194, 120)),
    "forest": ((72, 110, 50), (38, 70, 32), (106, 142, 70)),
    "taiga": ((60, 90, 62), (32, 56, 40), (92, 120, 86)),
    "jungle": ((46, 102, 48), (20, 64, 28), (82, 138, 62)),
    "hills": ((128, 124, 52), (90, 86, 34), (162, 156, 78)),
    "mountains": ((124, 120, 112), (78, 76, 72), (164, 160, 150)),
    "snow": ((212, 224, 232), (156, 178, 194), (242, 247, 250)),
    "tundra": ((136, 140, 110), (96, 102, 82), (170, 170, 140)),
    "desert": ((196, 164, 104), (152, 120, 74), (222, 194, 138)),
    "badlands": ((104, 80, 60), (68, 50, 38), (140, 110, 82)),
    "swamp": ((72, 88, 56), (42, 54, 34), (100, 116, 76)),
    "marsh": ((104, 128, 76), (68, 90, 54), (138, 158, 100)),
}
#: How far the land's paint moves towards the map look's own colours. Part
#: of the way: the look tints the board, but a hex board's ground stays deep
#: and saturated under a pale look.
LOOK_SHARE = 0.45
#: The sea is one calm slate, the look's deep water greyed towards this, with
#: only the first two rings of hexes off a coast a shade lighter.
SLATE = (90, 114, 128)
SEA_GREY = 0.74
RING_LIGHT = (0.12, 0.05)
BORDER_INK = (150, 40, 44)
#: Water is the look's own sea colour at a depth: the open sea, a lake and
#: a river (which must stand out from both).
SEA_DEPTH_M = -2000.0
LAKE_DEPTH_M = -400.0
RIVER_DEPTH_M = -200.0

# Pointy-top odd-r neighbours, 0-based column and row: east, south-east,
# south-west, west, north-west, north-east. The edge facing direction d runs
# between corners d and d + 1 (corner k at 60k - 30 degrees, y down).
_EVEN = ((1, 0), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1))
_ODD = ((1, 0), (1, 1), (0, 1), (-1, 0), (0, -1), (1, -1))
_CORNERS = [(math.cos(math.radians(60 * k - 30)), math.sin(math.radians(60 * k - 30))) for k in range(6)]

FONT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "web", "vendor", "fonts", "Archivo-Variable.ttf")


def neighbours(column: int, row: int) -> List[Tuple[int, int, int]]:
    """The six hexes round one, as (direction, column, row)."""
    steps = _ODD if row & 1 else _EVEN
    return [(d, column + dc, row + dr) for d, (dc, dr) in enumerate(steps)]


def _cube(column: int, row: int) -> Tuple[int, int, int]:
    x = column - (row - (row & 1)) // 2
    return x, -x - row, row


def hex_distance(a: Tuple[int, int], b: Tuple[int, int]) -> int:
    ax, ay, az = _cube(*a)
    bx, by, bz = _cube(*b)
    return max(abs(ax - bx), abs(ay - by), abs(az - bz))


def hex_line(a: Tuple[int, int], b: Tuple[int, int]) -> List[Tuple[int, int]]:
    """The hexes from a to b, each next to the one before (a and b included)."""
    steps = hex_distance(a, b)
    if steps == 0:
        return [a]
    ax, ay, az = _cube(*a)
    bx, by, bz = _cube(*b)
    out = []
    for i in range(steps + 1):
        t = i / steps
        # A nudge off the exact midline so ties round the same way every time.
        x, y, z = ax + (bx - ax) * t + 1e-6, ay + (by - ay) * t + 2e-6, az + (bz - az) * t - 3e-6
        rx, ry, rz = round(x), round(y), round(z)
        dx, dy, dz = abs(rx - x), abs(ry - y), abs(rz - z)
        if dx > dy and dx > dz:
            rx = -ry - rz
        elif dy > dz:
            ry = -rx - rz
        else:
            rz = -rx - ry
        column = int(rx + (rz - (int(rz) & 1)) // 2)
        out.append((column, int(rz)))
    return out


# Squares meet four neighbours edge to edge: east, south, west, north. The
# edge facing direction d runs between corners d and d + 1 (corner k at
# 90k - 45 degrees, y down).
_SQUARE = ((1, 0), (0, 1), (-1, 0), (0, -1))


def _square_line(a: Tuple[int, int], b: Tuple[int, int]) -> List[Tuple[int, int]]:
    """The squares from a to b, each sharing an edge with the one before,
    stepping across or down as the straight line between them does."""
    (x, y), (x1, y1) = a, b
    across, down = abs(x1 - x), abs(y1 - y)
    sx, sy = (1 if x1 > x else -1), (1 if y1 > y else -1)
    out = [(x, y)]
    ix = iy = 0
    while ix < across or iy < down:
        if (0.5 + ix) * down < (0.5 + iy) * across:
            x, ix = x + sx, ix + 1
        else:
            y, iy = y + sy, iy + 1
        out.append((x, y))
    return out


def cell_centre(grid: str, column: int, row: int, hex_px: float) -> Tuple[float, float]:
    """A cell's middle in a picture's pixels, before its paper margin, from
    its 0-based column and row as the sheet numbers them: pointy-top hexes
    with odd rows half a hex east, flat-top hexes with odd columns half a
    hex south, or squares. ``hex_px`` is flat side to flat side (a square's
    side)."""
    radius = hex_px / SQRT3
    if grid == "square":
        return hex_px * (column + 0.5), hex_px * (row + 0.5)
    if grid == "flat":
        return radius + 1.5 * radius * column, hex_px * (row + 0.5 * (column & 1)) + hex_px / 2.0
    return hex_px * (column + 0.5 * (row & 1)) + hex_px / 2.0, radius + 1.5 * radius * row


class Layout:
    """How a sheet's cells lie, for reading them and painting them.

    A flat-top sheet is a pointy-top one with its axes swapped
    (world/hexcrawl.py lays it so), so a reading works in its own column and
    row (``inner``), where a flat-top sheet's hexes are pointy-top ones on
    the swapped sheet and keep their pointy-top neighbours and lines; only
    the sheet's numbers and the picture turn them back (``outer``). Squares
    meet their four neighbours edge to edge.
    """

    def __init__(self, grid: str = "pointy"):
        if grid not in hexcrawl.GRIDS:
            raise ValueError("Lay the sheet as pointy-top hexes, flat-top hexes or squares")
        self.grid = grid
        self.sides = 4 if grid == "square" else 6

    def inner(self, column: int, row: int) -> Tuple[int, int]:
        """A sheet's (column, row) as the reading's, and back again."""
        return (row, column) if self.grid == "flat" else (column, row)

    outer = inner

    def neighbours(self, column: int, row: int) -> List[Tuple[int, int, int]]:
        if self.grid == "square":
            return [(d, column + dc, row + dr) for d, (dc, dr) in enumerate(_SQUARE)]
        return neighbours(column, row)

    def line(self, a: Tuple[int, int], b: Tuple[int, int]) -> List[Tuple[int, int]]:
        return _square_line(a, b) if self.grid == "square" else hex_line(a, b)

    def distance(self, a: Tuple[int, int], b: Tuple[int, int]) -> int:
        if self.grid == "square":
            return abs(a[0] - b[0]) + abs(a[1] - b[1])
        return hex_distance(a, b)

    def corners(self, hex_px: float) -> List[Tuple[float, float]]:
        """Each corner's offset from a cell's middle in the picture, corner
        d and d + 1 bounding the edge towards neighbour d."""
        if self.grid == "square":
            half = hex_px / 2.0
            return [(half * a, half * b) for a, b in ((1, -1), (1, 1), (-1, 1), (-1, -1))]
        radius = hex_px / SQRT3
        if self.grid == "flat":
            return [(radius * y, radius * x) for x, y in _CORNERS]
        return [(radius * x, radius * y) for x, y in _CORNERS]

    def centre(self, column: int, row: int, hex_px: float) -> Tuple[float, float]:
        """The middle of the reading's (column, row), before the margin."""
        return cell_centre(self.grid, *self.outer(column, row), hex_px)

    def spread(self) -> Tuple[np.ndarray, float]:
        """The directions of a cell's corners from its middle (degrees, y
        down, as the picture turns) and how far they lie, in hex widths."""
        if self.grid == "square":
            return np.arange(4) * 90.0 + 45.0, 1.0 / math.sqrt(2.0)
        return np.arange(6) * 60.0 - (0.0 if self.grid == "flat" else 30.0), 1.0 / SQRT3


# ---------------------------------------------------------------------------
# The picture's size
# ---------------------------------------------------------------------------

def pixel_plan(columns: int, rows: int, long_side: int, minimum: int = MIN_HEX_PX,
               grid: str = "pointy") -> Dict[str, Any]:
    """How big a picture of ``columns`` by ``rows`` hexes is at a long side.

    Hexes are a whole number of pixels across so a VTT grid can match them.
    A flat-top sheet is a pointy-top one turned, and squares fill a plain
    grid. Mirrored in web/map-exports.js (hexMapPlan); keep the arithmetic
    in the same order so both round alike.
    """
    long_side = int(long_side)
    if long_side not in LONG_SIDES and long_side != PREVIEW_LONG_SIDE:
        raise ValueError("Choose a picture of 2K, 4K, 8K, 12K or 16K")
    margin = int(round(long_side * MARGIN_SHARE))
    room = long_side - 2 * margin
    if grid == "square":
        across, down = float(columns), float(rows)
    else:
        if grid == "flat":
            columns, rows = rows, columns
        across = columns + 0.5
        down = (2 + 1.5 * (rows - 1)) / SQRT3
    hex_px = int(math.floor(room / max(across, down)))
    width = int(math.ceil(hex_px * across)) + 2 * margin
    height = int(math.ceil(hex_px * down)) + 2 * margin
    if grid == "flat":
        width, height = height, width
    out = {"hex_px": hex_px, "width": width, "height": height, "margin": margin,
           "pixels": width * height, "ok": True, "reason": ""}
    if hex_px < minimum:
        out.update(ok=False, reason=f"Each hex would be {hex_px} px across, too small to paint; "
                                    f"choose a larger picture, larger hexes or a smaller region "
                                    f"(at least {minimum} px a hex).")
    elif width * height > MAX_PIXELS:
        out.update(ok=False, reason=f"That picture is {width:,} × {height:,} px, more than "
                                    f"{MAX_PIXELS // 1_000_000} million pixels; choose a smaller one.")
    return out


# ---------------------------------------------------------------------------
# Reading the hexes
# ---------------------------------------------------------------------------

def terrain_of(biome_key: str, land_share: float, highest_m: float, relief_m: float) -> str:
    """A hex's terrain: its biome folded onto the hex terrains, then relief."""
    if land_share < 0.5:
        return "lake" if biome_key == "lake" else "sea"
    # A biome of the author's own reads as the built-in biome it stands for.
    from .custom_biomes import host_key
    base = BIOME_TERRAIN.get(host_key(biome_key), "grassland")
    if base == "sea":
        base = "grassland"
    if base in RELIEF_KEEPS:
        return base
    if highest_m >= MOUNTAIN_ALWAYS_M or (highest_m >= MOUNTAIN_HIGHEST_M and relief_m >= MOUNTAIN_RELIEF_M):
        return "mountains"
    if base == "mountains":
        return base
    if highest_m >= HILLS_HIGHEST_M or relief_m >= HILLS_RELIEF_M:
        return "badlands" if biome_key in DRY_BIOMES else "hills"
    return base


def _local_range(elevation: np.ndarray, *, open_edges: bool = False, ring: bool = False) -> np.ndarray:
    """Highest minus lowest ground in each cell's 3 × 3 neighbourhood (land only)."""
    high = elevation.copy()
    low = np.where(elevation > 0, elevation, np.inf)
    padded = np.pad(elevation, 1, mode="edge") if open_edges else None
    if ring:
        padded = np.pad(np.pad(elevation, ((1, 1), (0, 0)), mode="edge"), ((0, 0), (1, 1)), mode="wrap")
    h, w = elevation.shape
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == dc == 0:
                continue
            shifted = (np.roll(np.roll(elevation, dr, axis=0), dc, axis=1) if padded is None
                       else padded[1 - dr:1 - dr + h, 1 - dc:1 - dc + w])
            high = np.maximum(high, shifted)
            low = np.minimum(low, np.where(shifted > 0, shifted, np.inf))
    return np.where(np.isfinite(low), np.maximum(high - low, 0.0), 0.0).astype(np.float32)


def _sweep(values: np.ndarray, reach: int, pick, fill: float) -> np.ndarray:
    """``pick`` (np.maximum or np.minimum) over each cell's neighbours within
    about ``reach`` cells, a round window rather than a square one.

    A square window copies a single deep valley floor or peak across a
    square, and the hills drawn from it come out as rectangles. The window
    is the union of five rectangles, each found row by row then column by
    column, whose corners lie on the circle. The grid does not wrap: past
    its edge counts as ``fill``.
    """
    out = None
    for angle in (0.0, 22.5, 45.0, 67.5, 90.0):
        part = values
        across = (int(round(reach * math.cos(math.radians(angle)))),
                  int(round(reach * math.sin(math.radians(angle)))))
        for axis, step_reach in enumerate(across):
            if step_reach <= 0:
                continue
            moved = np.moveaxis(part, axis, 0)
            count = moved.shape[0]
            pad = np.full((step_reach,) + moved.shape[1:], fill, dtype=moved.dtype)
            padded = np.concatenate([pad, moved, pad])
            result = moved.copy()
            for step in range(2 * step_reach + 1):
                pick(result, padded[step:step + count], out=result)
            part = np.moveaxis(result, 0, axis)
        out = part if out is None else pick(out, part)
    return out


def _reach_range(elevation: np.ndarray, reach: int, sea_level: float = 0.0) -> np.ndarray:
    """``_local_range`` over a round window ``reach`` cells across each way
    of a refined child map: highest minus lowest ground (land only)."""
    high = _sweep(elevation, reach, np.maximum, -np.inf)
    low = _sweep(np.where(elevation > sea_level, elevation, np.inf).astype(elevation.dtype), reach,
                 np.minimum, np.inf)
    return np.where(np.isfinite(low), np.maximum(high - low, 0.0), 0.0).astype(np.float32)


class Reading:
    """The hexcrawl sheet with what painting needs on top of it."""

    def __init__(self, world_dir: str, size_km: float, bounds: Any = None, project_id: str = "",
                 players: bool = False, grid: str = "pointy", numbering: str = "ccrr"):
        from .biomes import BIOMES
        from .manifest import read_json

        self.world_dir = world_dir
        # A players' copy leaves out what player mode keeps from players:
        # pins marked GM only, hotspots, and the story pins and places of
        # power the active campaign has not revealed.
        self.players = bool(players)
        self.revealed = revealed_to_players(world_dir) if self.players else (frozenset(), frozenset())
        # A child map's hex map reads what its map draws: its own pins, and
        # when it has a fresh refinement, that refinement's ground, lakes,
        # rivers and town sites rather than the world's coarse cells.
        self.project, self.projects, self.refined = child_map(world_dir, project_id) \
            if project_id else (None, {}, None)
        self.sites = ((self.project.get("refinement") or {}).get("settlements") or {}) \
            if self.refined is not None else None
        # The sheet's own grid and numbers; the reading works in its own
        # column and row (``Layout``), and ``key`` turns a hex into them.
        self.layout = Layout(grid)
        self.sheet = hexcrawl.build(world_dir, size_km, bounds, refined=self.refined, sites=self.sites,
                                    grid=grid, numbering=numbering)
        self._rivers: Optional[List[Dict[str, Any]]] = None
        self._braided: Optional[set] = None
        sheet = self.sheet
        self.size_km = float(size_km)
        self.columns, self.rows = self.layout.inner(sheet["columns"], sheet["rows"])
        config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        self.summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        self.seed = int(config.get("seed") or 0)
        region = sheet["region"]
        self.north, self.south, self.west, self.east = (region[k] for k in ("north", "south", "west", "east"))
        self.km_per_degree, self.squeeze = hexcrawl.degree_scale(
            sheet["radius_km"], sheet["middle_latitude"], sheet.get("sheet_km"))

        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            names = set(data.files)
            self.outline = data["flat_inside"].astype(bool, copy=False) if "flat_inside" in names else None
            elevation = np.asarray(data["elevation"], dtype=np.float32)
            canopy = np.asarray(data["canopy"], dtype=np.float32) if "canopy" in names else None
            farming = np.asarray(data["farming_potential"], dtype=np.float32) \
                if "farming_potential" in names else None
            lake = np.asarray(data["lake"]).astype(bool) if "lake" in names else None
        self.grid_shape = elevation.shape
        cells = sheet["hexes"]
        # Relief, canopy and farming at a hex: the most (or the mean) over its
        # middle and six points half-way to its corners, so a hex smaller than
        # a cell reads the cell it is in and a larger one reads across itself.
        spread = self._spread(cells)
        if self.refined is None:
            relief = _local_range(elevation, open_edges=bool(sheet.get("sheet_km") and not sheet["wraps"]),
                                  ring=sheet.get("wraps_y") is False and sheet.get("wraps", False))
            ground = spread
        else:
            # A refined child map's own ground: its relief (``_world_reach``:
            # hills and mountains mean what they mean on the world's hex
            # map) and its canopy. Its lakes are the sheet's, read from its
            # cells. Farming potential is the world's: a refinement has none.
            fine = self.refined
            relief = _reach_range(np.asarray(fine["elevation"], dtype=np.float32), self._world_reach(),
                                  float(fine.get("sea_level", 0.0)))
            canopy = np.asarray(fine["canopy"], dtype=np.float32) if fine.get("canopy") is not None else None
            lake = None
            ground = hexcrawl.fine_cells(fine["window"], relief.shape, *self._spread_points(cells))

        by_name = {name: key for key, name, _rgb in BIOMES}
        present = np.zeros((self.rows, self.columns), dtype=bool)
        self.land = np.zeros((self.rows, self.columns), dtype=bool)
        self.terrain = np.full((self.rows, self.columns), "", dtype=object)
        self.index = {}
        from . import hex_key
        try:
            saved_keys = hex_key.keys_for(world_dir, sheet)
        except (OSError, ValueError):
            saved_keys = {}
        for i, cell in enumerate(cells):
            column, row = self.key(cell)
            present[row, column] = True
            self.index[(column, row)] = i
            points_r, points_c = spread[0][i], spread[1][i]
            ground_r, ground_c = ground[0][i], ground[1][i]
            cell["relief_m"] = float(relief[ground_r, ground_c].max())
            cell["canopy"] = float(np.clip(canopy[ground_r, ground_c], 0, 1).mean()) if canopy is not None else 0.5
            cell["farming"] = float(farming[points_r, points_c].mean()) if farming is not None else 1.0
            cell["lake_cells"] = bool(lake[points_r, points_c].any()) if lake is not None else cell["lake"]
            key = by_name.get(cell["terrain"], "")
            cell["biome_key"] = key
            cell["kind"] = terrain_of(key, cell["land_share"], cell["highest_m"], cell["relief_m"])
            override = saved_keys.get(cell["hex"])
            if override and not (self.players and override.get("gm_only")):
                if override.get("terrain"):
                    cell["kind"] = override["terrain"]
                    cell["terrain_override"] = override["terrain"]
                    cell["terrain"] = hex_key.TERRAIN_LABELS.get(override["terrain"], override["terrain"].capitalize())
                    cell["land_share"] = 0.0 if override["terrain"] in WATER else max(float(cell.get("land_share", 0.0)), 1.0)
                cell["poi"] = override.get("poi", "")
                cell["colour"] = override.get("colour", "")
            else:
                cell["poi"] = ""
                cell["colour"] = ""
            # A lake is water on the hex map, whatever the land mask says.
            self.land[row, column] = cell["kind"] not in WATER
        self.present = present
        self.places = self._places()
        self._farm()
        for cell in cells:
            column, row = self.key(cell)
            self.terrain[row, column] = cell["kind"]
        self.sea_ring = self._sea_rings()
        # The sheet and VTT notes describe the selected paths the picture
        # draws, including on world, regional and unrefined child maps.
        # Raw river cells can include channels omitted by the hex map's
        # existing selection policy. Without graph paths, invent none.
        self._rivers = self.rivers()
        drawn = {key for river in self._rivers for key in river["hexes"]}
        for cell in cells:
            cell["river"] = self.key(cell) in drawn

    # -- positions --------------------------------------------------------

    def key(self, cell: Mapping[str, Any]) -> Tuple[int, int]:
        """A sheet hex's (column, row) in the reading, 0-based."""
        return self.layout.inner(cell["column"] - 1, cell["row"] - 1)

    def _cells_of(self, lats, lons):
        height, width = self.grid_shape
        lats, lons = np.asarray(lats, dtype=float), np.asarray(lons, dtype=float)
        if self.sheet.get("sheet_km"):
            return hexcrawl._sheet_cells(lats, lons, self.grid_shape, self.sheet["wraps"], self.sheet.get("wraps_y"))
        rr = np.clip(((90.0 - lats) / 180.0 * height).astype(int), 0, height - 1)
        cc = (((lons + 180.0) % 360 / 360.0 * width).astype(int)) % width
        return rr, cc

    def _spread_points(self, cells):
        """Each hex's middle and the points half-way to its corners, as
        (latitudes, longitudes), one row a hex."""
        directions, reach = self.layout.spread()
        radius_deg = self.size_km * reach * 0.5 / self.km_per_degree
        lat = np.array([cell["latitude"] for cell in cells])[:, None]
        lon = np.array([cell["longitude"] for cell in cells])[:, None]
        angles = np.radians(directions)
        dlat = np.concatenate([[0.0], -np.sin(angles)]) * radius_deg
        dlon = np.concatenate([[0.0], np.cos(angles)]) * radius_deg / self.squeeze
        if self.sheet.get("sheet_km"):
            return lat + dlat[None, :], lon + dlon[None, :]
        return np.clip(lat + dlat[None, :], -89.99, 89.99), lon + dlon[None, :]

    def _spread(self, cells):
        rows, cols = self._cells_of(*self._spread_points(cells))
        if self.outline is not None:
            valid = self.outline[rows, cols]
            rows = np.where(valid, rows, rows[:, :1])
            cols = np.where(valid, cols, cols[:, :1])
        return rows, cols

    def _world_reach(self) -> int:
        """How far each way a refined child map's relief is measured, in its
        own cells: a round window with the area of one world cell.

        The world's relief is the range of its cells' heights three cells
        across; a refinement's cells keep the peaks and valley floors a world
        cell averages away, so over the same ground it reads far more relief
        (on two refined child maps, every hill country hex and then some).
        Over one world cell's area it reads about as much as the world does:
        hills and mountains keep their meaning and their share of the map.
        """
        window = self.refined["window"]
        fine = window["dlat"] / int(self.refined["factor"])
        return max(1, int(round(180.0 / self.grid_shape[0] / fine / math.sqrt(math.pi))))

    def east_offset(self, lon):
        return hexcrawl.east_offset(lon, self.west, self.sheet.get("wraps", True))

    def hex_of(self, lat, lon):
        """The (column, row) of the hex holding each point, 0-based."""
        x = self.east_offset(np.asarray(lon, dtype=float)) * self.km_per_degree * self.squeeze
        y = (self.north - np.asarray(lat, dtype=float)) * self.km_per_degree
        column, row = hexcrawl._cell_of(x, y, self.size_km, self.layout.grid)
        return self.layout.inner(column, row)

    def terrain_at(self, key: Tuple[int, int]) -> str:
        return self.sheet["hexes"][self.index[key]]["kind"] if key in self.index else ""

    def inside(self, column: int, row: int) -> bool:
        return 0 <= column < self.columns and 0 <= row < self.rows and bool(self.present[row, column])

    # -- settlements, farms and the sea -------------------------------------

    def _places(self) -> Dict[Tuple[int, int], Dict[str, Any]]:
        """The most important place in each hex: capital, city, town or tower."""
        from .gazetteer import build_gazetteer_index

        found: Dict[Tuple[int, int], Dict[str, Any]] = {}
        rows = []
        for entry in build_gazetteer_index(self.world_dir, write_cache=False)["entries"]:
            if entry.get("kind") != "cities" or entry.get("lat") is None:
                continue
            rank = int(entry.get("rank", 2))
            # On a refined child map a town stands where the refined ground
            # put it, inside its own world cell, as the child map draws it.
            lat, lon = hexcrawl.refined_site(entry, self.sites)
            rows.append((rank, entry["name"], lat, lon, ("capital", "city", "town")[min(max(rank, 0), 2)]))
        # A place of power on land stands as a tower: the fantasy map's way of
        # marking somewhere that is not a town but must not be missed. On a
        # players' copy only once a campaign has revealed it, numbered as the
        # lore layer numbers it.
        powers = [row for row in self.summary.get("places_of_power") or [] if isinstance(row, Mapping)]
        for index, power in enumerate(powers, 1):
            if power.get("lat") is None or not power.get("name"):
                continue
            if self.players and not shown_to_players("wonders", power.get("id") or f"power_{index}",
                                                     power["lat"], power.get("lon"), self.revealed):
                continue
            rows.append((3, str(power["name"]), float(power["lat"]), float(power["lon"]), "tower"))
        for rank, name, lat, lon, kind in sorted(rows, key=lambda row: (row[0], row[1])):
            if not (self.south <= lat <= self.north and 0 <= self.east_offset(lon) <= self.east - self.west):
                continue
            column, row = (int(v) for v in self.hex_of(lat, lon))
            if not self.inside(column, row) or (kind == "tower" and not self.land[row, column]):
                continue
            if (column, row) not in found:
                found[(column, row)] = {"name": name, "kind": kind, "rank": rank}
        return found

    def _farm(self) -> None:
        """Good open ground round a settlement is farmland."""
        cells = self.sheet["hexes"]
        for (column, row), place in self.places.items():
            if place["kind"] == "tower":
                continue
            reach = FARM_REACH + (1 if place["kind"] in ("capital", "city") else 0)
            for key, i in self._within(column, row, reach):
                cell = cells[i]
                if not cell.get("terrain_override") and cell["kind"] in FARMABLE and cell["farming"] >= FARM_POTENTIAL and key not in self.places:
                    cell["kind"] = "farmland"

    def _within(self, column: int, row: int, reach: int):
        seen = {(column, row)}
        frontier = [(column, row)]
        for _ in range(reach):
            nxt = []
            for c, r in frontier:
                for _d, nc, nr in self.layout.neighbours(c, r):
                    if (nc, nr) not in seen and self.inside(nc, nr):
                        seen.add((nc, nr))
                        nxt.append((nc, nr))
            frontier = nxt
        return [(key, self.index[key]) for key in seen if key in self.index]

    def _sea_rings(self) -> np.ndarray:
        """Each hex's distance from land, in hexes (0 on land)."""
        far = self.rows + self.columns + 1
        ring = np.full((self.rows, self.columns), far, dtype=np.int32)
        queue = deque()
        for row, column in zip(*np.nonzero(self.land & self.present)):
            ring[row, column] = 0
            queue.append((int(column), int(row)))
        while queue:
            column, row = queue.popleft()
            for _d, nc, nr in self.layout.neighbours(column, row):
                if 0 <= nc < self.columns and 0 <= nr < self.rows and ring[nr, nc] > ring[row, column] + 1:
                    ring[nr, nc] = ring[row, column] + 1
                    queue.append((nc, nr))
        return ring

    # -- rivers -----------------------------------------------------------

    def rivers(self) -> List[Dict[str, Any]]:
        """The world's rivers as hex paths, largest first.

        Each is ``{"hexes": [(column, row), ...], "flow": [...]}`` running
        downstream, every hex next to the one before. Where a tributary joins,
        its path ends in the hex of the river it joins, so the two meet.

        A refined child map's rivers are its refinement's own channels, as
        its map draws them; anywhere else they are the world's river graph.
        Paths are read once: the sheet's river flags and its picture use
        the same selection.
        """
        if self._rivers is not None:
            return self._rivers
        segments = self._refined_segments() if self.refined is not None else self._graph_segments()
        return self._courses(segments) if segments else []

    def _graph_segments(self) -> List[Tuple[List[Optional[Tuple[int, int]]], float]]:
        """The world's chosen reaches as hex paths, each with its discharge."""
        from .manifest import read_json

        graph = read_json(os.path.join(self.world_dir, "hydrology_graph.json"), {}) or {}
        reaches = graph.get("river_reaches") or []
        if not reaches:
            return []
        by_id = {int(reach["id"]): reach for reach in reaches if "id" in reach}
        path_of = self._reach_hexes
        paths = {}
        for rid, reach in by_id.items():
            paths[rid] = path_of(reach)
        # Each landmass has its own share, so a world's largest rivers do not
        # use up the share of every other continent and island: a landmass
        # whose rivers the map draws keeps its largest on the hex map too.
        # With one landmass this is the one share of the whole sheet.
        landmass, sizes = self._landmasses()
        main = max(sizes, key=lambda key: (sizes[key], -key)) if sizes else -1
        budgets = {key: max(4, int(size * RIVER_SHARE)) for key, size in sizes.items()} or {-1: 4}
        covered: Dict[int, set] = {key: set() for key in budgets}

        def home(rid):
            """The landmass a reach drains, by its first hex on land (or on
            its way down to the sea)."""
            seen, walk = set(), rid
            while walk is not None and walk in by_id and walk not in seen:
                seen.add(walk)
                for key in paths[walk]:
                    if key is not None and key in landmass:
                        return landmass[key]
                nxt = int(by_id[walk].get("downstream_reach", -1))
                walk = nxt if nxt >= 0 else None
            return main

        chosen = set()
        for rid in sorted(by_id, key=lambda i: (-float(by_id[i].get("mean_discharge_m3s") or 0.0), i)):
            hexes = {key for key in paths[rid] if key is not None}
            if not hexes:
                continue
            group = home(rid)
            if len(covered[group]) >= budgets[group]:
                continue
            # A river keeps its whole course to the sea: its downstream reaches
            # come with it.
            walk = rid
            while walk is not None and walk not in chosen and walk in by_id:
                chosen.add(walk)
                for key in paths[walk]:
                    if key is not None:
                        covered[landmass.get(key, group)].add(key)
                nxt = int(by_id[walk].get("downstream_reach", -1))
                walk = nxt if nxt >= 0 else None

        segments = []
        for rid in chosen:
            q = float(by_id[rid].get("mean_discharge_m3s") or 0.0)
            path = paths[rid]
            # A reach continues into the start of the one downstream of it.
            nxt = int(by_id[rid].get("downstream_reach", -1))
            if nxt in chosen and paths.get(nxt):
                path = path + [paths[nxt][0]]
            segments.append((path, q))
        return segments

    def _reach_hexes(self, reach: Mapping[str, Any]) -> List[Optional[Tuple[int, int]]]:
        """A graph reach's cells as the hexes it runs through, in order, with
        None where it is off the sheet."""
        height, width = self.grid_shape
        flat = np.asarray(reach.get("cells") or [], dtype=np.int64)
        if not flat.size:
            return []
        rr, cc = flat // width, flat % width
        lats = 90.0 - (rr + 0.5) * 180.0 / height
        lons = -180.0 + (cc + 0.5) * 360.0 / width
        offsets = self.east_offset(lons)
        inside = (lats <= self.north) & (lats >= self.south) & (offsets >= 0) & (offsets <= self.east - self.west)
        columns, rows = self.hex_of(lats, lons)
        out: List[Optional[Tuple[int, int]]] = []
        for ok, column, row in zip(inside, columns, rows):
            key = (int(column), int(row)) if ok and self.inside(int(column), int(row)) else None
            if not out or out[-1] != key:
                out.append(key)
        return out

    def braided_hexes(self) -> set:
        """The hexes whose river is a braided reach of the world's river
        graph (world/hydrology.py): the hex map draws its river there as
        threads between gravel bars. A hex two reaches share is the larger
        river's, so a braided tributary does not braid the confluence of a
        single-thread river it joins. A refined child map's rivers follow
        the same valleys, so they take the world's reaches too."""
        if self._braided is None:
            from .manifest import read_json

            graph = read_json(os.path.join(self.world_dir, "hydrology_graph.json"), {}) or {}
            owner: Dict[Tuple[int, int], Tuple[float, int, bool]] = {}
            for reach in graph.get("river_reaches") or []:
                flow = float(reach.get("end_mean_discharge_m3s", reach.get("mean_discharge_m3s")) or 0.0)
                claim = (flow, -int(reach.get("id", 0)), reach.get("morphology") == "braided")
                # Hexes smaller than the world's cells: the hexes between one
                # cell's hex and the next are the same reach.
                previous = None
                for key in self._reach_hexes(reach):
                    if key is not None:
                        for hex_key in (self.layout.line(previous, key) if previous is not None else [key]):
                            if hex_key not in owner or claim[:2] > owner[hex_key][:2]:
                                owner[hex_key] = claim
                    previous = key
            self._braided = {key for key, claim in owner.items() if claim[2]}
        return self._braided

    def _landmasses(self) -> Tuple[Dict[Tuple[int, int], int], Dict[int, int]]:
        """Each land hex's landmass (hexes joined edge to edge), and each
        landmass's size in hexes."""
        landmass: Dict[Tuple[int, int], int] = {}
        sizes: Dict[int, int] = {}
        for row, column in zip(*np.nonzero(self.land & self.present)):
            start = (int(column), int(row))
            if start in landmass:
                continue
            label = len(sizes)
            landmass[start] = label
            sizes[label] = 1
            queue = deque([start])
            while queue:
                column, row = queue.popleft()
                for _d, nc, nr in self.layout.neighbours(column, row):
                    if (nc, nr) not in landmass and self.inside(nc, nr) and self.land[nr, nc]:
                        landmass[(nc, nr)] = label
                        sizes[label] += 1
                        queue.append((nc, nr))
        return landmass, sizes

    def _refined_segments(self) -> List[Tuple[List[Optional[Tuple[int, int]]], float]]:
        """A refined child map's channels as hex steps, each with its discharge.

        Its map draws every channel of the refinement (``river_drawn``, or
        ``is_river`` in an older archive), routed cell to cell by its own
        receivers. A hex drains where the channel with the largest catchment
        in it goes next: catchment only grows downstream, so that cell is the
        last the river has in the hex and the hexes make a tree, however the
        channel wanders along a hex edge. The largest channels are kept, by
        that catchment, until they cover ``FINE_RIVER_SHARE`` of the land
        hexes: a hex board cannot show the brooks inside one hex.
        """
        data = self.refined
        drawn = data.get("river_drawn")
        rivers = np.asarray(data["is_river"] if drawn is None else drawn, dtype=bool)
        if "receiver" not in data or not rivers.any():
            return []
        rivers = rivers & np.asarray(data.get("land", rivers), dtype=bool)
        height, width = rivers.shape
        receiver = np.asarray(data["receiver"], dtype=np.int64).ravel()
        drainage = np.asarray(data["drainage_km2"], dtype=float).ravel()
        discharge = np.asarray(data.get("discharge_m3s", data["drainage_km2"]), dtype=float).ravel()
        window, factor = data["window"], int(data["factor"])

        def keys_of(flat):
            rr, cc = flat // width, flat % width
            lat = 90.0 - (window["row0"] + (rr + 0.5) / factor) * window["dlat"]
            lon = -180.0 + (window["col0"] + (cc + 0.5) / factor) * window["dlon"]
            offsets = self.east_offset(lon)
            inside = (lat <= self.north) & (lat >= self.south) & (offsets >= 0) & (offsets <= self.east - self.west)
            columns, rows = self.hex_of(lat, lon)
            return [(int(c), int(r)) if ok and self.inside(int(c), int(r)) else None
                    for ok, c, r in zip(inside, columns, rows)]

        cells = np.flatnonzero(rivers.ravel())
        # The last cell of the channel in each hex: its largest catchment.
        last: Dict[Tuple[int, int], int] = {}
        for key, cell in zip(keys_of(cells), cells.tolist()):
            if key is not None and (key not in last or drainage[cell] > drainage[last[key]]):
                last[key] = cell
        if not last:
            return []
        land_hexes = int((self.land & self.present).sum())
        budget = max(4, int(land_hexes * FINE_RIVER_SHARE))
        # Largest first; a hex's onward hex holds more catchment, so it is
        # always kept before the hex that drains into it.
        ranked = sorted(last.items(), key=lambda item: (-drainage[item[1]], item[0]))
        kept = sorted(ranked[:budget])
        targets = np.array([receiver[cell] for _key, cell in kept], dtype=np.int64)
        valid = (targets >= 0) & (targets < height * width)
        onward = keys_of(np.where(valid, targets, 0))
        return [([key, onward[i] if valid[i] else None], float(discharge[cell]))
                for i, (key, cell) in enumerate(kept)]

    def _courses(self, segments) -> List[Dict[str, Any]]:
        """Hex paths with their flow, joined into rivers running downstream."""
        # Hex-level flow: each hex drains to one neighbour, the one its
        # biggest river leaves by.
        down: Dict[Tuple[int, int], Tuple[Tuple[int, int], float]] = {}
        flow: Dict[Tuple[int, int], float] = {}
        for path, q in segments:
            previous = None
            for key in path:
                if key is None:
                    previous = None
                    continue
                flow[key] = max(flow.get(key, 0.0), q)
                if previous is not None and previous != key:
                    steps = self.layout.line(previous, key)
                    for a, b in zip(steps, steps[1:]):
                        if not self.inside(*b):
                            break
                        flow[b] = max(flow.get(b, 0.0), q)
                        if a not in down or down[a][1] < q:
                            down[a] = (b, q)
                previous = key
        # A channel the graph carries on across the sea bed is not a river.
        for key in [key for key in down if self.terrain_at(key) == "sea"]:
            del down[key]
        # Break any loop two crossing reaches made.
        for start in list(down):
            seen, walk = set(), start
            while walk in down:
                if walk in seen:
                    del down[walk]
                    break
                seen.add(walk)
                walk = down[walk][0]

        upstream: Dict[Tuple[int, int], int] = {}
        for a, (b, _q) in down.items():
            upstream[b] = upstream.get(b, 0) + 1
        nodes = set(down) | {b for b, _q in down.values()}
        sources = sorted((key for key in nodes if upstream.get(key, 0) == 0), key=lambda k: (k[1], k[0]))
        # Trunks first, so the biggest river is drawn whole and tributaries end on it.
        def mouth_flow(key):
            best = flow.get(key, 0.0)
            while key in down:
                key = down[key][0]
                best = max(best, flow.get(key, 0.0))
            return best
        sources.sort(key=lambda k: (-mouth_flow(k), k[1], k[0]))
        drawn: set = set()
        started: set = set()
        pending = deque(sources)
        out = []
        while pending:
            source = pending.popleft()
            if source in started:
                continue
            started.add(source)
            hexes = [source]
            walk = source
            while walk in down:
                walk = down[walk][0]
                hexes.append(walk)
                if walk in drawn:
                    break
                # Into the sea or a lake: the river ends at its shore, and
                # whatever leaves the lake starts again from it.
                if not self.land[walk[1], walk[0]]:
                    if walk in down and self.terrain_at(walk) == "lake":
                        pending.append(walk)
                    break
            drawn.update(hexes)
            if len(hexes) >= MIN_RIVER_HEXES:
                out.append({"hexes": hexes, "flow": [flow.get(key, 0.0) for key in hexes]})
        # A river whose hexes run beside its own inflow in the other direction
        # (into a lake and out again within a hex or two) loses the link
        # between them when the loop is broken. A course that starts beside a
        # bigger river it plainly left is joined back to it.
        for river in out:
            first = river["hexes"][0]
            if not self.land[first[1], first[0]]:
                continue
            course = set(river["hexes"])

            def meets(key):
                # A river that flows on into this one is its tributary, not its source.
                seen = set()
                while key in down and key not in seen:
                    seen.add(key)
                    key = down[key][0]
                    if key in course:
                        return True
                return False
            beside = [(flow.get((c, r), 0.0), (c, r)) for _d, c, r in self.layout.neighbours(*first)
                      if (c, r) in nodes and (c, r) not in course and self.land[r, c] and not meets((c, r))]
            if beside:
                best_flow, best = max(beside)
                if best_flow >= river["flow"][0] * 0.5:
                    river["hexes"].insert(0, best)
                    river["flow"].insert(0, best_flow)
        return out

    # -- pins -------------------------------------------------------------

    def pins(self) -> List[Dict[str, Any]]:
        """The places the author sees as pins on this map, inside its hexes.

        On a world map: the author's landmarks and imported notes, its
        hotspots, and the volcanoes and springs the map shows from the start
        (``PIN_CATEGORIES``). On a child map, as well: its own pins, the pins
        of the child maps it was opened from, and its own hotspots. Each is
        ``{"name", "lat", "lon", "kind", "colour", "column", "row"}``, north
        to south.

        A players' copy has only the pins players may see: none of the
        hotspots, story pins only once a campaign reveals them or the author
        ticks their Players box (``STORY_PIN_PLAYERS``), and a child
        map's pins unless marked GM only (``player_visible``, which they keep
        when inherited).
        """
        rows = map_pins(self.world_dir, self.project["id"] if self.project is not None else None,
                        players=self.players, revealed=self.revealed)
        if self.project is not None:
            from .regional_inheritance import inherited_annotations
            inherited = inherited_annotations(self.project, self.projects)["parent_pins"]
            for pin in list(inherited) + list(self.project.get("pins") or []):
                if self.players and not pin.get("player_visible", True):
                    continue
                rows.append((pin.get("title"), pin.get("lat"), pin.get("lon"), "pin",
                             pin.get("colour") or PIN_COLOURS["pin"]))
        out, seen = [], set()
        for name, lat, lon, kind, colour in rows:
            try:
                lat, lon = float(lat), float(lon)
            except (TypeError, ValueError):
                continue
            if not (self.south <= lat <= self.north and 0 <= self.east_offset(lon) <= self.east - self.west):
                continue
            column, row = (int(v) for v in self.hex_of(lat, lon))
            name = str(name or "").strip()
            key = (name.lower(), round(lat, 3), round(lon, 3))
            if not self.inside(column, row) or key in seen:
                continue
            seen.add(key)
            out.append({"name": name, "lat": lat, "lon": lon, "kind": kind, "colour": _rgb(colour),
                        "column": column, "row": row})
        out.sort(key=lambda pin: (-pin["lat"], pin["lon"], pin["name"]))
        return out


def _spot(lat: Any, lon: Any) -> Tuple[float, float]:
    return round(float(lat), 3), round((float(lon) + 180.0) % 360.0 - 180.0, 3)


def revealed_to_players(world_dir: str) -> Tuple[frozenset, frozenset]:
    """What the world's active campaign has revealed to its players: the ids
    the map's lore layer gives them (``lore_map``), and where the revealed
    points of the world's features file stand. Until then player mode keeps
    story pins and places of power secret.

    The lore layer has a place of power twice, as the summary names it
    (``power_1``) and as the features file does (``P1``), at one spot; a
    campaign may reveal either, so a revealed spot counts as well.
    """
    from .campaign import load_campaigns
    from .manifest import read_json
    from .transport_facts import is_transport_feature

    try:
        data = load_campaigns(world_dir)
    except (OSError, ValueError, TypeError):
        return frozenset(), frozenset()
    active = next((row for row in data.get("campaigns") or [] if row.get("id") == data.get("active_id")), None)
    ids = frozenset(str(value) for value in (active or {}).get("revealed_feature_ids") or [])
    spots = set()
    if ids:
        geojson = read_json(os.path.join(world_dir, "world_features.geojson"), {}) or {}
        mapped = [item for item in (geojson.get("features") or [] if isinstance(geojson, Mapping) else [])
                  if isinstance(item, Mapping) and not is_transport_feature(item)]
        # Numbered as the lore layer numbers them.
        for index, item in enumerate(mapped, 1):
            geometry, properties = item.get("geometry") or {}, item.get("properties") or {}
            point = geometry.get("coordinates") or []
            if geometry.get("type") == "Point" and len(point) >= 2 \
                    and str(properties.get("id") or f"geo_{index}") in ids:
                try:
                    spots.add(_spot(point[1], point[0]))
                except (TypeError, ValueError):
                    continue
    return ids, frozenset(spots)


def shown_to_players(category: str, feature_id: str, lat: Any, lon: Any,
                     revealed: Tuple[Iterable[str], Iterable[Tuple[float, float]]]) -> bool:
    """Player mode's rule for a place on the map (``player_handout.visible``),
    without a campaign's choice of layers: hotspots never show; story pins
    and places of power show once a campaign has revealed them (``revealed``
    is ``revealed_to_players``)."""
    from .player_handout import EXCLUDED_CATEGORIES, SECRET_CATEGORIES

    if category in EXCLUDED_CATEGORIES:
        return False
    if category not in SECRET_CATEGORIES:
        return True
    ids, spots = revealed
    if str(feature_id) in ids:
        return True
    try:
        return _spot(lat, lon) in spots
    except (TypeError, ValueError):
        return False


def map_pins(world_dir: str, map_id: Optional[str] = None, *, players: bool = False,
             revealed: Tuple[Iterable[str], Iterable[Tuple[float, float]]] = ((), ())
             ) -> List[Tuple[Any, Any, Any, str, Any]]:
    """The world's pins in ``PIN_CATEGORIES``, as (name, lat, lon, kind, colour).

    Read from the same saved files the map's lore layer reads them from
    (``lore_map.build_lore_overlay``), but without that layer's upkeep of the
    saved political maps: an export only reads. Hotspots are the world map's,
    or with ``map_id`` that child map's and the world map's, as each map shows.
    With ``players`` only what players may see (``shown_to_players``, with
    the ids in ``revealed``).
    """
    from . import annotations as anno
    from .lore_map import CATEGORIES
    from .manifest import read_json

    colours = {row["id"]: row["colour"] for row in CATEGORIES}
    revealed = (frozenset(revealed[0]), frozenset(revealed[1]))
    rows = []

    def add(name, lat, lon, category, feature_id="", for_players=False):
        if players and not for_players and not shown_to_players(category, feature_id, lat, lon, revealed):
            return
        try:
            lat, lon = anno.latitude(lat), anno.longitude(lon)
        except (TypeError, ValueError):
            return
        rows.append((name, lat, lon, PIN_CATEGORIES[category], colours.get(category) or PIN_COLOURS["pin"]))

    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    for index, item in enumerate(overrides.get("custom_pois") or [] if isinstance(overrides, Mapping) else [], 1):
        if isinstance(item, Mapping):
            # Numbered as the lore layer numbers them, which campaigns reveal.
            # A pin the author ticked for players shows whatever the
            # campaign has revealed (``STORY_PIN_PLAYERS``).
            add(item.get("name") or f"Story pin {index}", item.get("lat"), item.get("lon"), "story_pins",
                item.get("id") or f"author_pin_{index}", bool(item.get(STORY_PIN_PLAYERS)))
    try:
        from .geosites import world_geosites
        sites = world_geosites(world_dir, write_cache=False).get("sites") or []
    except (OSError, ValueError, KeyError, TypeError):
        sites = []
    for site in sites:
        if not site.get("name"):
            continue
        if site.get("kind") == "geyser" or site.get("family") == "spring":
            add(site["name"], site.get("lat"), site.get("lon"), "hot_springs")
        elif site.get("family") == "volcano" and site.get("status") == "active":
            add(site["name"], site.get("lat"), site.get("lon"), "active_volcanoes")
    try:
        from .lore_import import mapped_pages
        for note in mapped_pages(world_dir)[0]:
            add(note.get("name"), note.get("lat"), note.get("lon"), "imported_notes")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        from .world_hotspots import read_file
        hotspots = read_file(world_dir).get("pins") or []
    except (OSError, ValueError, KeyError):
        hotspots = []
    for pin in hotspots:
        if not pin.get("map") or pin.get("map") == map_id:
            add(pin.get("label"), pin.get("lat"), pin.get("lon"), "hotspots")
    return rows


def child_map(world_dir: str, project_id: str):
    """A saved child map, every child map by id, and its refinement's arrays.

    The arrays are None unless the child map has a fresh refinement; they are
    simulated again (identically) when the cache was cleared, as opening the
    child map does.
    """
    from .regional_projects import load_regional_projects
    from .regional_refinement import _cached_arrays, is_fresh

    data = load_regional_projects(world_dir, decorate=False)
    projects = {row["id"]: row for row in data.get("projects") or []}
    project = projects.get(str(project_id))
    if project is None:
        raise ValueError("That working map is no longer in this world; choose another region.")
    arrays = None
    if project.get("refinement") and is_fresh(world_dir, project, _projects=projects):
        arrays = _cached_arrays(world_dir, project)
    return project, projects, arrays


def _rgb(colour: Any) -> Tuple[int, int, int]:
    text = str(colour or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    try:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return _rgb(PIN_COLOURS["pin"])


# ---------------------------------------------------------------------------
# Colours under the look
# ---------------------------------------------------------------------------

def look_plan(world_dir: str, stamp_style: str = "drawn", map_style: Optional[str] = None) -> Dict[str, Any]:
    """The render plan's look fields for this world: its saved map look."""
    from .map_painted_stamps import clean_style
    from .presentation import load_presentation

    style = map_style or load_presentation(world_dir)["map_style"]
    return {"map_style": style, "appearance": {"stamp_style": clean_style(stamp_style)}}


def colours(plan: Dict[str, Any]) -> Dict[str, Any]:
    """Every paint the hex map uses, carried to the plan's look."""
    from . import map_illustration as ill
    from .map_appearance import normalise_map_style, ramp, ramp_stops

    move = ill.look_mover(plan)

    def land(value):
        if move is None:
            return tuple(value)
        return _mix(value, tuple(int(v) for v in move(tuple(value), "land")), LOOK_SHARE)

    style = normalise_map_style(plan.get("map_style"))
    custom = (plan.get("appearance") or {}).get("custom_ramp")
    sea_stops = ramp_stops(style, custom)[1]

    def sea(depth):
        return tuple(int(v) for v in np.rint(ramp(np.array([depth]), sea_stops)[0]))

    open_sea = _mix(sea(SEA_DEPTH_M), SLATE, SEA_GREY)
    rings = [_mix(open_sea, (236, 242, 240), share) for share in RING_LIGHT] + [open_sea]
    lake_ground = _mix(sea(LAKE_DEPTH_M), SLATE, 0.58)
    lake = (lake_ground, _mix(lake_ground, (20, 30, 40), 0.25), _mix(lake_ground, (255, 255, 255), 0.25))
    river = _mix(sea(RIVER_DEPTH_M), (46, 136, 186), 0.35)
    out = {name: tuple(land(value) for value in trio) for name, trio in PALETTE.items()}
    out.update({"lake": lake, "river": river, "river_bank": _mix(river, (14, 20, 26), 0.6),
                "river_bar": land(ill.GRAVEL_BAR),
                "surf": _mix(open_sea, (240, 246, 244), 0.45), "coast": _mix(open_sea, (14, 16, 18), 0.75),
                "outline": _mix(open_sea, (16, 18, 20), 0.72), "rings": rings})
    return out


# ---------------------------------------------------------------------------
# Textures
# ---------------------------------------------------------------------------

def _noise(rng: np.random.Generator, size: int, scale: float, octaves: int = 3) -> np.ndarray:
    from .subcell import value_noise
    field = np.asarray(value_noise(rng, (size, size), scale, octaves), dtype=np.float32)
    field = field - field.mean()
    return field / max(float(np.abs(field).max()), 1e-6)


def _mix(a, b, t):
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def _texture(terrain: str, size: int, rng: np.random.Generator, paint: Dict[str, Any],
             ring: Optional[int] = None) -> Image.Image:
    """A square of one terrain's ground, ``size`` pixels a side."""
    if terrain == "sea":
        base = paint["rings"][min(ring or 0, len(paint["rings"]) - 1)]
        dark, light = _mix(base, (0, 0, 0), 0.18), _mix(base, (255, 255, 255), 0.3)
    elif terrain == "lake":
        base, dark, light = paint["lake"]
    else:
        base, dark, light = paint[terrain]
    unit = max(size / 4.0, 4.0)       # about a hex's radius
    broad = _noise(rng, size, unit * 0.9, 3)
    fine = _noise(rng, size, max(unit * 0.18, 2.0), 2)
    t = broad * 0.55 + fine * 0.45
    # Water is calm; ground is mottled enough to read at full size.
    contrast = 0.45 if terrain in WATER else 0.9
    arr = np.empty((size, size, 3), dtype=np.float32)
    for k in range(3):
        arr[..., k] = base[k] + np.where(t > 0, (light[k] - base[k]) * t, (base[k] - dark[k]) * t) * contrast
    image = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(image, "RGBA")
    marks = int(size * size / (unit * unit))
    thin = max(1, int(round(unit / 22)))

    def spots(count):
        return rng.uniform(0, size, (count, 2))

    if terrain in ("grassland", "steppe", "hills", "tundra"):
        # Grass: short strokes leaning with the wind, sparser in dry country.
        count = marks * {"grassland": 26, "hills": 16, "steppe": 12, "tundra": 8}[terrain]
        for x, y in spots(count):
            length = unit * rng.uniform(0.05, 0.11)
            lean = rng.uniform(-0.35, 0.35)
            colour = dark if rng.random() < 0.7 else light
            draw.line([(x, y), (x + lean * length, y - length)], fill=colour + (150,), width=thin)
        if terrain == "tundra":
            for x, y in spots(marks * 3):
                r = unit * rng.uniform(0.03, 0.07)
                draw.ellipse([x - r * 1.6, y - r, x + r * 1.6, y + r], fill=paint["lake"][0] + (170,))
    elif terrain == "farmland":
        # A patchwork of fields, each furrowed its own way.
        field = unit * 0.34
        crops = [_mix(base, dark, 0.35), base, _mix(base, light, 0.55), _mix(light, (214, 180, 100), 0.45),
                 _mix(dark, (120, 96, 62), 0.4)]
        big = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
        fdraw = ImageDraw.Draw(big)
        y = 0.0
        while y < size * 2:
            h = field * rng.uniform(0.6, 1.3)
            x = 0.0
            while x < size * 2:
                w = field * rng.uniform(0.8, 1.9)
                colour = crops[int(rng.integers(len(crops)))]
                fdraw.rectangle([x, y, x + w - thin, y + h - thin], fill=colour + (255,))
                step = max(2.0, h / rng.uniform(3, 6))
                furrow = _mix(colour, dark, 0.35)
                if rng.random() < 0.5:
                    for fy in np.arange(y + step / 2, y + h - thin, step):
                        fdraw.line([(x, fy), (x + w - thin, fy)], fill=furrow + (200,), width=thin)
                else:
                    for fx in np.arange(x + step / 2, x + w - thin, step):
                        fdraw.line([(fx, y), (fx, y + h - thin)], fill=furrow + (200,), width=thin)
                x += w
            y += h
        big = big.rotate(float(rng.uniform(-35, 35)), resample=Image.Resampling.BILINEAR)
        piece = big.crop((size // 2, size // 2, size // 2 + size, size // 2 + size))
        image.paste(piece, (0, 0), piece)
        draw = ImageDraw.Draw(image, "RGBA")
        # Hedgerows between the fields.
        for x, y in spots(marks * 4):
            r = unit * 0.035
            draw.ellipse([x - r, y - r, x + r, y + r], fill=paint["forest"][1] + (190,))
    elif terrain in ("forest", "taiga", "jungle", "swamp"):
        # A canopy seen from above: overlapping crowns, shaded on the east.
        count = marks * {"forest": 30, "taiga": 34, "jungle": 42, "swamp": 12}[terrain]
        for x, y in spots(count):
            r = unit * rng.uniform(0.05, 0.1) * (0.8 if terrain == "taiga" else 1.0)
            draw.ellipse([x - r + r * 0.3, y - r + r * 0.3, x + r + r * 0.3, y + r + r * 0.3], fill=dark + (120,))
            draw.ellipse([x - r, y - r, x + r, y + r], fill=_mix(base, light, rng.uniform(0.0, 0.5)) + (170,))
    if terrain in ("swamp", "marsh"):
        # Standing water between tussocks of reed.
        water = paint["lake"][1]
        for x, y in spots(marks * (5 if terrain == "marsh" else 7)):
            rx, ry = unit * rng.uniform(0.06, 0.15), unit * rng.uniform(0.03, 0.07)
            draw.ellipse([x - rx, y - ry, x + rx, y + ry], fill=water + (200,))
        for x, y in spots(marks * 16):
            length = unit * rng.uniform(0.05, 0.1)
            draw.line([(x - length, y), (x + length, y)], fill=dark + (170,), width=thin)
    elif terrain == "mountains":
        # Scree: short strokes down the fall line.
        for x, y in spots(marks * 18):
            length = unit * rng.uniform(0.06, 0.14)
            draw.line([(x, y), (x + length * 0.5, y + length)], fill=dark + (130,), width=thin)
    elif terrain == "snow":
        # Crevasses and icefall: blue cracks, each with a lit lip above it.
        for x, y in spots(marks * 9):
            length = unit * rng.uniform(0.1, 0.26)
            angle = rng.uniform(-0.45, 0.45)
            end = (x + length * math.cos(angle), y + length * math.sin(angle))
            draw.line([(x, y - thin), (end[0], end[1] - thin)], fill=light + (200,), width=thin)
            draw.line([(x, y), end], fill=dark + (210,), width=thin * 2)
    elif terrain == "desert":
        # Wind ripples: contours of a stretched noise.
        ripple = _noise(rng, size, unit * 0.7, 2)
        yy = np.arange(size, dtype=np.float32)[:, None]
        bands = np.sin((yy / max(unit * 0.12, 2.0) + ripple * 3.0) * math.pi)
        lines = (np.abs(bands) < 0.12).astype(np.uint8) * 90
        image.paste(Image.new("RGB", (size, size), dark), (0, 0), Image.fromarray(lines, "L"))
    elif terrain == "badlands":
        # Strata: bands of colour across eroded ground.
        warp = _noise(rng, size, unit * 0.8, 2)
        yy = np.arange(size, dtype=np.float32)[:, None]
        bands = np.sin((yy / max(unit * 0.16, 2.0) + warp * 2.0) * math.pi)
        light_mask = (np.clip(bands, 0, 1) ** 3 * 120).astype(np.uint8)
        dark_mask = (np.clip(-bands, 0, 1) ** 4 * 110).astype(np.uint8)
        image.paste(Image.new("RGB", (size, size), light), (0, 0), Image.fromarray(light_mask, "L"))
        image.paste(Image.new("RGB", (size, size), dark), (0, 0), Image.fromarray(dark_mask, "L"))
    elif terrain in ("sea", "lake"):
        # A fine chop: many small wave crests, each lit on top and shaded
        # below, laid in rows so the sea reads as one calm texture.
        count = marks * (14 if terrain == "sea" else 8)
        for x, y in spots(count):
            w = unit * rng.uniform(0.05, 0.1)
            box = [x - w, y - w * 0.4, x + w, y + w * 0.4]
            draw.arc(box, 200, 340, fill=light + (120,), width=thin)
            draw.arc([box[0], box[1] + thin * 1.5, box[2], box[3] + thin * 1.5], 200, 340,
                     fill=dark + (90,), width=thin)
    return image


# ---------------------------------------------------------------------------
# Ink: lines drawn supersampled, tile by tile
# ---------------------------------------------------------------------------

class _Ink:
    """Polylines to lay on the picture, one colour per layer."""

    def __init__(self, colour, alpha: int = 255):
        self.colour, self.alpha = tuple(colour), int(alpha)
        self.strokes: List[Tuple[np.ndarray, np.ndarray, Tuple[float, float, float, float]]] = []

    def add(self, points: Sequence[Tuple[float, float]], widths, closed: bool = False, round_ends: bool = True):
        pts = np.asarray(points, dtype=np.float64)
        if len(pts) < 2:
            return
        if closed:
            pts = np.vstack([pts, pts[:1]])
        w = np.broadcast_to(np.asarray(widths, dtype=np.float64), (len(pts),)).copy()
        reach = float(w.max()) / 2 + 2
        box = (pts[:, 0].min() - reach, pts[:, 1].min() - reach, pts[:, 0].max() + reach, pts[:, 1].max() + reach)
        self.strokes.append((pts, w, box, round_ends))

    def lay(self, image: Image.Image) -> None:
        if not self.strokes:
            return
        width, height = image.size
        ss = INK_SUPERSAMPLE
        boxes = np.array([stroke[2] for stroke in self.strokes])
        for ty in range(0, height, INK_TILE):
            for tx in range(0, width, INK_TILE):
                x1, y1 = min(tx + INK_TILE, width), min(ty + INK_TILE, height)
                hits = np.nonzero((boxes[:, 2] >= tx) & (boxes[:, 0] <= x1) &
                                  (boxes[:, 3] >= ty) & (boxes[:, 1] <= y1))[0]
                if not len(hits):
                    continue
                mask = Image.new("L", ((x1 - tx) * ss, (y1 - ty) * ss), 0)
                draw = ImageDraw.Draw(mask)
                for index in hits:
                    pts, w, _box, round_ends = self.strokes[index]
                    local = (pts - (tx, ty)) * ss
                    ws = w * ss
                    for i in range(len(local) - 1):
                        draw.line([tuple(local[i]), tuple(local[i + 1])], fill=255,
                                  width=max(1, int(round((ws[i] + ws[i + 1]) / 2))))
                    # Round joints (and ends), so a bend or a change of width
                    # shows no notch.
                    for i in range(len(local) if round_ends else 0):
                        r = ws[i] / 2
                        if r >= 1.5:
                            x, y = local[i]
                            draw.ellipse([x - r, y - r, x + r, y + r], fill=255)
                mask = mask.reduce(ss)
                if self.alpha < 255:
                    mask = mask.point(lambda v, a=self.alpha: v * a // 255)
                image.paste(self.colour, (tx, ty, x1, y1), mask)


def _chaikin(points: np.ndarray, rounds: int = 3) -> np.ndarray:
    """Corner cutting: a polyline made a smooth curve through the same region."""
    for _ in range(rounds):
        if len(points) < 3:
            return points
        q = points[:-1] * 0.75 + points[1:] * 0.25
        r = points[:-1] * 0.25 + points[1:] * 0.75
        inner = np.empty((len(q) * 2, 2))
        inner[0::2], inner[1::2] = q, r
        points = np.vstack([points[:1], inner, points[-1:]])
    return points


# ---------------------------------------------------------------------------
# Icons the drawn style has no stamp for
# ---------------------------------------------------------------------------

def _glyph(kind: str, size: int, variant: int, mirror: bool, trio) -> Tuple[Image.Image, int, int]:
    """An inked tuft of grass or a dune, ``size`` across, anchored at its foot."""
    ss = 4
    s = size * ss
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    base, dark, light = trio
    ink = _mix(dark, (20, 22, 16), 0.55) + (255,)
    line = max(1, int(s * 0.07))
    rng = np.random.default_rng([TEXTURE_STREAM, 11 if kind == "tuft" else 12, variant])
    foot = int(s * 0.92)
    if kind == "tuft":
        blades = 5 + variant
        for i in range(blades):
            x0 = s * (0.3 + 0.4 * i / max(blades - 1, 1))
            lean = (i - (blades - 1) / 2) / blades * 0.9 + rng.uniform(-0.1, 0.1)
            height = s * rng.uniform(0.5, 0.85) * (1.0 - abs(lean) * 0.4)
            tip = (x0 + lean * height * 0.8, foot - height)
            mid = (x0 + lean * height * 0.2, foot - height * 0.55)
            draw.line([(x0, foot), mid, tip], fill=ink, width=line, joint="curve")
    else:
        # A crescent dune: a lit windward face, a shaded lee and an inked crest.
        crest = [(s * (0.05 + 0.9 * t), foot - s * 0.42 * math.sin(math.pi * t) ** 0.8 * (1 - 0.25 * t))
                 for t in np.linspace(0, 1, 16)]
        draw.polygon(crest + [(s * 0.95, foot), (s * 0.05, foot)], fill=light + (235,))
        peak = int(np.argmin([y for _x, y in crest]))
        draw.polygon(crest[peak:] + [(s * 0.95, foot), (crest[peak][0], foot)], fill=dark + (220,))
        draw.line(crest, fill=ink, width=line, joint="curve")
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    if mirror:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return image, size // 2, int(round(foot / ss))


def _icon(kind: str, size: int, paint: Dict[str, Any]) -> Tuple[Image.Image, int, int]:
    """An inked settlement or tower, ``size`` across, anchored at its foot."""
    ss = 4
    s = size * ss
    image = Image.new("RGBA", (s, int(s * 1.25)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    ink = OUTLINE_INK + (255,)
    wall = (236, 226, 200, 255)
    roof = (168, 72, 54, 255)
    line = max(1, int(s * 0.045))
    foot = int(s * 1.18)

    def house(x, w, h):
        draw.rectangle([x, foot - h, x + w, foot], fill=wall, outline=ink, width=line)
        draw.polygon([(x - line, foot - h), (x + w / 2, foot - h - w * 0.62), (x + w + line, foot - h)],
                     fill=roof, outline=ink)
        draw.line([(x - line, foot - h), (x + w / 2, foot - h - w * 0.62), (x + w + line, foot - h)],
                  fill=ink, width=line)

    def tower(x, w, h, cone=True):
        draw.rectangle([x, foot - h, x + w, foot], fill=wall, outline=ink, width=line)
        if cone:
            draw.polygon([(x - line * 2, foot - h), (x + w / 2, foot - h - w * 1.1), (x + w + line * 2, foot - h)],
                         fill=roof, outline=ink)
        else:
            step = w / 3
            for k in range(2):
                draw.rectangle([x + k * 2 * step, foot - h - step, x + k * 2 * step + step, foot - h],
                               fill=wall, outline=ink, width=line)
        draw.rectangle([x + w * 0.38, foot - h * 0.55, x + w * 0.62, foot - h * 0.38], fill=ink)

    if kind == "town":
        house(s * 0.12, s * 0.3, s * 0.26)
        house(s * 0.52, s * 0.34, s * 0.34)
    elif kind == "city":
        draw.rectangle([s * 0.06, foot - s * 0.34, s * 0.94, foot], fill=wall, outline=ink, width=line)
        for k in range(5):
            x = s * (0.08 + k * 0.18)
            draw.rectangle([x, foot - s * 0.42, x + s * 0.08, foot - s * 0.34], fill=wall, outline=ink, width=line)
        tower(s * 0.36, s * 0.26, s * 0.72)
        draw.rectangle([s * 0.44, foot - s * 0.2, s * 0.56, foot], fill=ink)
    elif kind == "capital":
        tower(s * 0.04, s * 0.24, s * 0.62, cone=False)
        tower(s * 0.72, s * 0.24, s * 0.62, cone=False)
        draw.rectangle([s * 0.26, foot - s * 0.46, s * 0.74, foot], fill=wall, outline=ink, width=line)
        tower(s * 0.36, s * 0.28, s * 0.9)
        top = foot - s * 0.9 - s * 0.28 * 1.1
        draw.line([(s * 0.5, top), (s * 0.5, top - s * 0.2)], fill=ink, width=line)
        draw.polygon([(s * 0.5, top - s * 0.2), (s * 0.72, top - s * 0.15), (s * 0.5, top - s * 0.1)],
                     fill=(160, 40, 40, 255))
        draw.rectangle([s * 0.43, foot - s * 0.22, s * 0.57, foot], fill=ink)
    else:  # tower
        tower(s * 0.34, s * 0.32, s * 0.86)
    image = image.resize((size, int(size * 1.25)), Image.Resampling.LANCZOS)
    return image, size // 2, int(round(foot / ss))


def _poi_icon(kind: str, size: int, paint: Dict[str, Any]) -> Tuple[Image.Image, int, int]:
    """An inked GM point-of-interest stamp (ruin, tower, lair, camp, shrine, hazard)."""
    if kind == "tower":
        return _icon("tower", size, paint)
    ss = 4
    s = size * ss
    image = Image.new("RGBA", (s, int(s * 1.25)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    ink = OUTLINE_INK + (255,)
    stone = (232, 222, 198, 255)
    shade = (164, 152, 132, 255)
    accent = (182, 68, 48, 255)
    gold = (224, 176, 68, 255)
    line = max(1, int(s * 0.045))
    foot = int(s * 1.16)
    if kind == "ruin":
        # Broken stone arch and two weathered columns.
        draw.rectangle([s * 0.16, foot - s * 0.68, s * 0.34, foot], fill=stone, outline=ink, width=line)
        draw.rectangle([s * 0.64, foot - s * 0.44, s * 0.82, foot], fill=stone, outline=ink, width=line)
        draw.polygon([(s * 0.12, foot - s * 0.68), (s * 0.56, foot - s * 0.82),
                      (s * 0.58, foot - s * 0.66), (s * 0.14, foot - s * 0.54)], fill=shade, outline=ink)
        draw.line([(s * 0.12, foot - s * 0.68), (s * 0.56, foot - s * 0.82),
                   (s * 0.58, foot - s * 0.66), (s * 0.14, foot - s * 0.54), (s * 0.12, foot - s * 0.68)],
                  fill=ink, width=line)
        draw.rectangle([s * 0.44, foot - s * 0.16, s * 0.58, foot], fill=shade, outline=ink, width=line)
    elif kind == "lair":
        # Jagged rocky mound with a dark cave mouth.
        draw.polygon([(s * 0.08, foot), (s * 0.24, foot - s * 0.56), (s * 0.5, foot - s * 0.78),
                      (s * 0.76, foot - s * 0.54), (s * 0.92, foot)], fill=shade, outline=ink)
        draw.line([(s * 0.08, foot), (s * 0.24, foot - s * 0.56), (s * 0.5, foot - s * 0.78),
                   (s * 0.76, foot - s * 0.54), (s * 0.92, foot), (s * 0.08, foot)], fill=ink, width=line)
        draw.pieslice([s * 0.26, foot - s * 0.48, s * 0.74, foot + s * 0.38], 180, 360,
                      fill=(28, 22, 18, 255), outline=ink, width=line)
    elif kind == "camp":
        # Pitched pavilion tent with ridge pennant.
        draw.polygon([(s * 0.1, foot), (s * 0.5, foot - s * 0.72), (s * 0.9, foot)], fill=stone, outline=ink)
        draw.polygon([(s * 0.5, foot - s * 0.72), (s * 0.9, foot), (s * 0.58, foot)], fill=shade)
        draw.line([(s * 0.1, foot), (s * 0.5, foot - s * 0.72), (s * 0.9, foot), (s * 0.1, foot)],
                  fill=ink, width=line)
        draw.polygon([(s * 0.42, foot), (s * 0.5, foot - s * 0.34), (s * 0.58, foot)], fill=(44, 34, 24, 255))
        draw.line([(s * 0.5, foot - s * 0.72), (s * 0.5, foot - s * 0.96)], fill=ink, width=line)
        draw.polygon([(s * 0.5, foot - s * 0.96), (s * 0.74, foot - s * 0.88), (s * 0.5, foot - s * 0.80)],
                     fill=accent, outline=ink)
    elif kind == "shrine":
        # Standing stone obelisk with golden sun emblem.
        draw.rectangle([s * 0.22, foot - s * 0.14, s * 0.78, foot], fill=shade, outline=ink, width=line)
        draw.polygon([(s * 0.34, foot - s * 0.14), (s * 0.40, foot - s * 0.76), (s * 0.50, foot - s * 0.94),
                      (s * 0.60, foot - s * 0.76), (s * 0.66, foot - s * 0.14)], fill=stone, outline=ink)
        draw.line([(s * 0.34, foot - s * 0.14), (s * 0.40, foot - s * 0.76), (s * 0.50, foot - s * 0.94),
                   (s * 0.60, foot - s * 0.76), (s * 0.66, foot - s * 0.14)], fill=ink, width=line)
        draw.ellipse([s * 0.41, foot - s * 0.64, s * 0.59, foot - s * 0.46], fill=gold, outline=ink, width=line)
    else:  # hazard
        # Warning triangle with exclamation sigil.
        draw.polygon([(s * 0.5, foot - s * 0.88), (s * 0.90, foot - s * 0.06), (s * 0.10, foot - s * 0.06)],
                     fill=accent, outline=ink)
        draw.line([(s * 0.5, foot - s * 0.88), (s * 0.90, foot - s * 0.06), (s * 0.10, foot - s * 0.06),
                   (s * 0.5, foot - s * 0.88)], fill=ink, width=line)
        draw.line([(s * 0.5, foot - s * 0.60), (s * 0.5, foot - s * 0.32)], fill=(252, 248, 238, 255), width=max(2, line * 2))
        draw.ellipse([s * 0.45, foot - s * 0.24, s * 0.55, foot - s * 0.14], fill=(252, 248, 238, 255))
    image = image.resize((size, int(size * 1.25)), Image.Resampling.LANCZOS)
    return image, size // 2, int(round(foot / ss))


# ---------------------------------------------------------------------------
# Painting
# ---------------------------------------------------------------------------

def _font(size: int, bold: bool = False):
    try:
        font = ImageFont.truetype(FONT_PATH, max(6, int(size)))
        try:
            font.set_variation_by_axes([680 if bold else 460, 100])
        except (OSError, ValueError, AttributeError):
            pass
        return font
    except OSError:
        try:
            return ImageFont.load_default(size=max(6, int(size)))
        except TypeError:
            return ImageFont.load_default()


def _paste(image: Image.Image, sprite: Image.Image, left: int, top: int) -> None:
    image.paste(sprite, (int(left), int(top)), sprite)


def _cover(sheet: Image.Image, width: int, height: int) -> Image.Image:
    """A ground texture large enough to cut a ``width`` x ``height`` hex from.

    Textures are painted at most 1024 px a side; a hex larger than that is
    cut from the texture repeated in mirror image (so no seam shows), with
    half a tile to spare for the per-hex offset. Smaller hexes are cut from
    the texture as it is.
    """
    if sheet.width >= width and sheet.height >= height:
        return sheet
    spare = sheet.width // 2
    pixels = np.asarray(sheet)
    pad = ((0, max(0, height + spare - sheet.height)), (0, max(0, width + spare - sheet.width)))
    pad += ((0, 0),) * (pixels.ndim - 2)
    return Image.fromarray(np.pad(pixels, pad, mode="symmetric"), sheet.mode)


def _hex_mask(radius: float, layout: Optional["Layout"] = None) -> Tuple[Image.Image, int, int]:
    """An antialiased hex (or square) a touch larger than the cell, so
    neighbours overlap."""
    ss = 4
    layout = layout or Layout()
    corners = layout.corners(SQRT3 * (radius + 0.7))
    w = int(math.ceil(2 * max(x for x, _y in corners))) + 2
    h = int(math.ceil(2 * max(y for _x, y in corners))) + 2
    big = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(big).polygon([((w / 2 + cx) * ss, (h / 2 + cy) * ss) for cx, cy in corners], fill=255)
    return big.resize((w, h), Image.Resampling.BOX), w, h


def _rng(seed: int, *streams: int) -> np.random.Generator:
    return np.random.default_rng([int(seed) & 0xFFFFFFFF, *[int(s) & 0xFFFFFFFF for s in streams]])


def _stamp_set(style: str, seed: int, plan: Dict[str, Any]):
    from . import map_illustration as ill
    if style == "painted":
        from .map_painted_stamps import PaintedStamps, painted_colours
        return PaintedStamps(seed, painted_colours(plan))
    return ill.Stamps(seed, ill.look_colours(plan))


def _snow_level(highest_m: float, latitude: float) -> int:
    level = 3 if highest_m >= 4200 else 2 if highest_m >= 3200 else 1 if highest_m >= 2300 else 0
    if abs(latitude) >= 55:
        level = min(3, level + 1)
    return level


def _stamps_for(cell: Dict[str, Any], painted: bool, rng: np.random.Generator) -> List[Tuple[str, Any]]:
    """What stands in a hex: (subject, choice) pairs.

    Nearly every land hex carries its terrain's mark, as a painted hex board
    does: peaks, hills, a stand of trees, reeds, tufts of grass, dunes.
    """
    kind = cell["kind"]
    canopy = cell.get("canopy", 0.5)
    if kind == "mountains":
        return [("peak", 1.0)] + [("peak", 0.55)] * int(rng.integers(1, 3))
    if kind == "hills":
        return [("hill", 0.9)] * int(rng.integers(2, 4))
    if kind == "badlands":
        return [("hill", 0.72)] * int(rng.integers(1, 3)) + [("tree", 3)] * int(rng.random() < 0.5)
    if kind in ("forest", "taiga", "jungle"):
        tree = {"forest": 1, "taiga": 0, "jungle": 2}[kind]
        return [("tree", tree)] * int(min(7, 4 + round(2 * canopy) + rng.integers(0, 2)))
    if kind == "swamp":
        if painted:
            from .map_painted_stamps import SWAMP_TREE
            return [("tree", SWAMP_TREE)] * 3 + [("reeds", 4)] * 2
        return [("tree", 1)] * 3 + [("reeds", 4)] * 2
    if kind == "marsh":
        return [("reeds", 4)] * int(rng.integers(4, 6))
    tuft = ("tuft", None)
    if kind in ("grassland", "steppe", "tundra", "farmland"):
        count = {"grassland": (3, 5), "steppe": (2, 4), "tundra": (2, 3), "farmland": (0, 2)}[kind]
        out = [tuft] * int(rng.integers(*count))
        if kind in ("grassland", "steppe") and rng.random() < 0.4:
            out.append(("tree", 2 if cell.get("biome_key") == "savanna" else 1))
        if kind == "tundra" and rng.random() < 0.3:
            out.append(("tree", 3))
        return out
    if kind == "desert":
        return [("dune", 0.8)] * int(rng.integers(2, 4))
    return []


def _spots(count: int, radius: float, rng: np.random.Generator, avoid: Sequence[Tuple[float, float]],
           ring: bool) -> List[Tuple[float, float]]:
    """Where ``count`` stamps stand in a hex, relative to its middle."""
    out: List[Tuple[float, float]] = []
    tries = 0
    while len(out) < count and tries < count * 20:
        tries += 1
        if ring:
            angle = rng.uniform(0, 2 * math.pi)
            dist = rng.uniform(0.45, 0.62) * radius
        else:
            angle = rng.uniform(0, 2 * math.pi)
            dist = math.sqrt(rng.uniform(0, 1)) * 0.52 * radius
        x, y = dist * math.cos(angle), dist * math.sin(angle) * 0.9 + radius * 0.12
        # A stamp stands on its foot and spreads above it: keep the foot
        # well off the river and the settlement, and clear of the ground above.
        if any((x - ax) ** 2 + (y - ay) ** 2 < (radius * 0.3) ** 2 or
               (abs(x - ax) < radius * 0.28 and 0 < y - ay < radius * 0.42) for ax, ay in avoid):
            continue
        if any((x - ox) ** 2 + (y - oy) ** 2 < (radius * 0.17) ** 2 for ox, oy in out):
            continue
        out.append((x, y))
    return out


def render(world_dir: str, size_km: float, bounds: Any = None, *, long_side: int = DEFAULT_LONG_SIDE,
           stamp_style: str = "drawn", names: bool = True, borders: bool = False, numbers: bool = True,
           compass: bool = True, pins: bool = False, pin_names: bool = True, project_id: str = "",
           players: bool = False, map_style: Optional[str] = None, preview: bool = False,
           grid: str = "pointy", numbering: str = "ccrr",
           reading: Optional[Reading] = None) -> Tuple[Image.Image, Dict[str, Any]]:
    """Paint the hex map; returns the picture and what a VTT needs to know.

    ``project_id`` reads the region as that child map (its refined ground,
    lakes and rivers, and its pins); ``pins`` marks the map's pins, named
    when ``pin_names``; ``players`` paints a players' copy (``Reading``).
    ``grid`` lays pointy-top hexes, flat-top hexes or squares, numbered as
    ``numbering`` says (world/hexcrawl.py). A ``reading`` passed in brings
    its own child map, players' copy and grid.
    """
    read = reading or Reading(world_dir, size_km, bounds, project_id=project_id, players=players,
                              grid=grid, numbering=numbering)
    layout = read.layout
    shape = pixel_plan(read.sheet["columns"], read.sheet["rows"], PREVIEW_LONG_SIDE if preview else long_side,
                       minimum=2 if preview else MIN_HEX_PX, grid=layout.grid)
    if not shape["ok"]:
        raise ValueError(shape["reason"])
    plan = look_plan(world_dir, stamp_style, map_style)
    painted = plan["appearance"]["stamp_style"] == "painted"
    paint = colours(plan)
    hex_w = shape["hex_px"]
    radius = hex_w / SQRT3
    margin = shape["margin"]
    image = Image.new("RGB", (shape["width"], shape["height"]), PAPER)
    cells = read.sheet["hexes"]
    seed = read.seed

    # Every position below is the reading's own (column, row); ``Layout``
    # turns a flat-top sheet's back the right way round on the picture.
    sides = layout.sides
    offsets = layout.corners(hex_w)

    def centre(column: int, row: int) -> Tuple[float, float]:
        x, y = layout.centre(column, row, hex_w)
        return margin + x, margin + y

    def corner(column: int, row: int, k: int) -> Tuple[float, float]:
        cx, cy = centre(column, row)
        return cx + offsets[k % sides][0], cy + offsets[k % sides][1]

    # -- ground -----------------------------------------------------------
    tex_size = int(max(48, min(1024, math.ceil(radius * 4.2))))
    textures: Dict[Any, Image.Image] = {}
    mask, mw, mh = _hex_mask(radius, layout)

    def texture(kind: str, ring: int) -> Image.Image:
        key = (kind, ring if kind == "sea" else 0)
        if key not in textures:
            index = TERRAINS.index(kind)
            textures[key] = _cover(_texture(kind, tex_size, _rng(seed, TEXTURE_STREAM, index, key[1]), paint,
                                            ring=key[1]), mw, mh)
        return textures[key]

    def custom_texture(kind: str, colour_hex: str) -> Image.Image:
        key = ("custom", kind, colour_hex)
        if key not in textures:
            rgb = (int(colour_hex[1:3], 16), int(colour_hex[3:5], 16), int(colour_hex[5:7], 16))
            dark = tuple(max(0, int(round(c * 0.72))) for c in rgb)
            light = tuple(min(255, int(round(c + (255 - c) * 0.24))) for c in rgb)
            custom_paint = dict(paint)
            if kind == "sea":
                custom_paint["rings"] = [(rgb, dark, light)]
            else:
                custom_paint[kind] = (rgb, dark, light)
            index = TERRAINS.index(kind)
            textures[key] = _cover(_texture(kind, tex_size, _rng(seed, TEXTURE_STREAM, index, 99), custom_paint,
                                            ring=0), mw, mh)
        return textures[key]

    rings = len(paint["rings"])
    for cell in cells:
        column, row = read.key(cell)
        kind = cell["kind"]
        if cell.get("colour"):
            sheet = custom_texture(kind, cell["colour"])
        else:
            ring = min(int(read.sea_ring[row, column]), rings) - 1 if kind == "sea" else 0
            sheet = texture(kind, max(ring, 0))
        rng = _rng(seed, TEXTURE_STREAM, column, row)
        ox = int(rng.integers(0, max(1, sheet.width - mw)))
        oy = int(rng.integers(0, max(1, sheet.height - mh)))
        cx, cy = centre(column, row)
        image.paste(sheet.crop((ox, oy, ox + mw, oy + mh)), (int(round(cx - mw / 2)), int(round(cy - mh / 2))), mask)

    # -- lines --------------------------------------------------------------
    # Every hex outlined, sea and land alike, so the picture reads as a board.
    outline = _Ink(paint["outline"], 215 if hex_w >= 16 else 110)
    coast = _Ink(paint["coast"], 245)
    surf = _Ink(paint["surf"], 110)
    echo = _Ink(paint["surf"], 60)
    border = _Ink(BORDER_INK, 200)
    line = max(1.0, hex_w * 0.03)
    for cell in cells:
        column, row = read.key(cell)
        outline.add([corner(column, row, k) for k in range(sides)], line, closed=True, round_ends=False)
        is_land = bool(read.land[row, column])
        for d, nc, nr in layout.neighbours(column, row):
            if not read.inside(nc, nr):
                continue
            other_land = bool(read.land[nr, nc])
            a, b = corner(column, row, d), corner(column, row, d + 1)
            if is_land and not other_land:
                coast.add([a, b], max(1.5, hex_w * 0.06))
                # Two soft echoes of the shore, a little way out in the water.
                cx, cy = centre(nc, nr)
                for share, alpha_line in ((0.13, surf), (0.3, echo)):
                    pa = (a[0] + (cx - a[0]) * share, a[1] + (cy - a[1]) * share)
                    pb = (b[0] + (cx - b[0]) * share, b[1] + (cy - b[1]) * share)
                    alpha_line.add([pa, pb], max(1.0, hex_w * 0.03))
            if borders and is_land and other_land and (nc, nr) > (column, row):
                mine, theirs = cell["realm"], cells[read.index[(nc, nr)]]["realm"]
                if mine != theirs and (mine or theirs):
                    # Dashed: three dashes an edge, drawn on the shared edge.
                    for s0, s1 in ((0.04, 0.26), (0.39, 0.61), (0.74, 0.96)):
                        border.add([(a[0] + (b[0] - a[0]) * s0, a[1] + (b[1] - a[1]) * s0),
                                    (a[0] + (b[0] - a[0]) * s1, a[1] + (b[1] - a[1]) * s1)],
                                   max(1.2, hex_w * 0.06))
    surf.lay(image)
    echo.lay(image)
    outline.lay(image)
    coast.lay(image)
    border.lay(image)

    # -- rivers -------------------------------------------------------------
    rivers = read.rivers()
    river_points: Dict[Tuple[int, int], List[Tuple[float, float]]] = {}
    if rivers:
        from . import map_illustration as ill
        top = max(max(r["flow"]) for r in rivers)
        low = min(min(f for f in r["flow"] if f > 0) if any(f > 0 for f in r["flow"]) else top for r in rivers)
        span = max(math.log1p(top) - math.log1p(low), 1e-6)
        bank = _Ink(paint["river_bank"], 220)
        water = _Ink(paint["river"], 255)
        bars = _Ink(paint["river_bar"], 255)
        braided_hexes = read.braided_hexes()

        def wander(key):
            rng = _rng(seed, RIVER_STREAM, key[0], key[1])
            return rng.uniform(-0.2, 0.2) * radius, rng.uniform(-0.2, 0.2) * radius

        for river in rivers:
            hexes = river["hexes"]
            pts, widths, braided = [], [], []
            for i, key in enumerate(hexes):
                cx, cy = centre(*key)
                t = (math.log1p(max(river["flow"][i], 0.0)) - math.log1p(low)) / span
                width = max(1.2, hex_w * (0.035 + 0.085 * min(max(t, 0.0), 1.0)))
                land_here = bool(read.land[key[1], key[0]])
                if i == 0 and not land_here:
                    # Leaving a lake: the river starts at its shore.
                    nx, ny = centre(*hexes[1])
                    pts.append((cx + (nx - cx) * 0.42, cy + (ny - cy) * 0.42))
                    widths.append(width)
                    braided.append(0.0)
                    continue
                if i > 0:
                    # Through the middle of the edge the two hexes share,
                    # shifted along it a little so the river does not run straight.
                    px, py = centre(*hexes[i - 1])
                    shift = _rng(seed, RIVER_STREAM, *hexes[i - 1], *key).uniform(-0.18, 0.18)
                    mx, my = (px + cx) / 2, (py + cy) / 2
                    ex, ey = -(cy - py), (cx - px)
                    norm = math.hypot(ex, ey) or 1.0
                    edge = (mx + ex / norm * shift * radius, my + ey / norm * shift * radius)
                    pts.append(edge)
                    widths.append(width)
                    braided.append(float(hexes[i - 1] in braided_hexes and key in braided_hexes))
                    # Stamps keep off the river on both sides of the edge.
                    for other, (ox, oy) in ((hexes[i - 1], (px, py)), (key, (cx, cy))):
                        for share in (0.0, 0.25, 0.5, 0.75):
                            river_points.setdefault(other, []).append(
                                (edge[0] + (ox - edge[0]) * share - ox, edge[1] + (oy - edge[1]) * share - oy))
                if not land_here and i > 0:
                    # A river ends a little past the shore of the sea or lake it meets.
                    x0, y0 = pts[-1]
                    pts.append((x0 + (cx - x0) * 0.15, y0 + (cy - y0) * 0.15))
                    widths.append(width)
                    braided.append(0.0)
                    break
                dx, dy = wander(key)
                pts.append((cx + dx, cy + dy))
                widths.append(width)
                braided.append(float(key in braided_hexes))
                river_points.setdefault(key, []).append((dx, dy))
            if len(pts) < 2:
                continue
            smooth = _chaikin(np.asarray(pts), 3)
            along = np.linspace(0, len(widths) - 1, len(smooth))
            w = np.interp(along, np.arange(len(widths)), widths)
            share = np.interp(along, np.arange(len(braided)), braided) if any(braided) else None
            if share is None:
                bank.add(smooth, w + max(1.0, hex_w * 0.03))
                water.add(smooth, w)
                continue
            # A braided stretch: a wider bed of bare gravel, and the river in
            # threads that part and rejoin across it round the bars.
            corridor = w * (1.0 + (HEX_BRAID_CORRIDOR - 1.0) * share)
            bank.add(smooth, corridor + max(1.0, hex_w * 0.03))
            flags = np.concatenate([[False], share >= 0.5, [False]])
            starts = np.flatnonzero(~flags[:-1] & flags[1:])
            stops = np.flatnonzero(flags[:-1] & ~flags[1:])
            single = 0
            for start, stop in zip(starts, stops):
                water.add(smooth[single:start + 1], w[single:start + 1])
                run = smooth[start:stop]
                bars.add(run, corridor[start:stop])
                width = float(w[start:stop].mean())
                for thread in ill.braid_threads(run, width, int(_rng(seed, RIVER_STREAM, *hexes[0], int(start)).integers(1 << 30)),
                                                corridor=HEX_BRAID_CORRIDOR):
                    water.add(thread, max(1.0, width * ill.BRAID_THREAD_SHARE))
                single = stop - 1
            water.add(smooth[single:], w[single:])
        bank.lay(image)
        bars.lay(image)
        water.lay(image)

    # -- stamps -------------------------------------------------------------
    stamps = _stamp_set(plan["appearance"]["stamp_style"], seed, plan) if radius >= 9 else None
    icon_size = max(8, int(round(hex_w * 0.78)))
    glyphs: Dict[Any, Tuple[Image.Image, int, int]] = {}

    def kind_colour(kind):
        return kind if kind in PALETTE else "grassland"

    icons: Dict[Tuple[str, int], Tuple[Image.Image, int, int]] = {}
    label_rows = []
    for cell in sorted(cells, key=lambda c: (c["row"], c["column"])):
        column, row = read.key(cell)
        cx, cy = centre(column, row)
        place = read.places.get((column, row))
        rng = _rng(seed, STAMP_STREAM, column, row)
        if stamps is not None:
            subjects = _stamps_for(cell, painted, rng)
            if place and subjects:
                # Round a settlement: fewer, smaller, at the rim.
                subjects = [(s, 0.5 if s == "peak" else v) for s, v in subjects[:2]]
            avoid = [(0.0, radius * 0.12)] if place else []
            avoid += river_points.get((column, row), [])
            spots = _spots(len(subjects), radius, rng, avoid, ring=bool(place))
            placed = []
            for (subject, choice), (dx, dy) in zip(subjects, spots):
                variant, mirror = int(rng.integers(0, 64)), bool(rng.random() < 0.5)
                if subject == "peak":
                    if place is None and choice == 1.0:
                        dx, dy = dx * 0.3, radius * 0.42
                    sprite = stamps.mountain(variant, max(4, int(radius * 1.7 * choice)),
                                             _snow_level(cell["highest_m"], 0 if read.sheet.get("sheet_km") else cell["latitude"]), mirror)
                elif subject == "hill":
                    sprite = stamps.hill(variant, max(4, int(radius * choice)), mirror)
                elif subject == "dune" and painted:
                    sprite = stamps.dune(variant, max(4, int(radius * choice)), mirror)
                elif subject == "tuft" or (subject == "dune" and not painted):
                    # Inked tufts in both styles (the painted tuft is lost in
                    # a textured hex), and inked dunes where the drawn set has none.
                    size = max(4, int(radius * (0.75 if subject == "dune" else 0.4)))
                    key = (subject, size, variant % 3, mirror, kind_colour(cell["kind"]))
                    if key not in glyphs:
                        glyphs[key] = _glyph(subject, size, variant % 3, mirror, paint[cell["kind"]])
                    sprite = glyphs[key]
                else:
                    tall = {"tree": 0.46, "reeds": 0.34, "tuft": 0.44}[subject]
                    sprite = stamps.tree(choice, variant, max(3, int(radius * tall * rng.uniform(0.85, 1.15))), mirror)
                placed.append((cy + dy, cx + dx, sprite))
            for y, x, (sprite, ax, ay) in sorted(placed, key=lambda item: (item[0], item[1])):
                _paste(image, sprite, round(x) - ax, round(y) - ay)
        if cell.get("lake_cells") and read.land[row, column] and cell["kind"] not in ("swamp", "marsh", "snow"):
            # A lake too small to fill the hex: a pool beside the middle.
            draw = ImageDraw.Draw(image)
            rx, ry = radius * 0.2, radius * 0.12
            lx, ly = cx - radius * 0.3, cy + radius * 0.36
            draw.ellipse([lx - rx, ly - ry, lx + rx, ly + ry], fill=paint["lake"][0], outline=paint["coast"],
                         width=max(1, int(hex_w * 0.02)))
        if place:
            kind = place["kind"]
            size = int(icon_size * (1.2 if kind == "capital" else 1.0 if kind == "city" else 0.8))
            key = (kind, size)
            if key not in icons:
                if painted and kind in ("capital", "city", "town") and stamps is not None:
                    # A painted place draws its buildings smaller within its width.
                    icons[key] = stamps.place(kind, 0, int(size * 2.0), False)
                else:
                    icons[key] = _icon(kind, size, paint)
            sprite, ax, ay = icons[key]
            _paste(image, sprite, round(cx) - ax, round(cy + radius * 0.3) - ay)
            if names:
                label_rows.append((place, cx, cy + radius * 0.34))
        poi = cell.get("poi")
        if poi:
            poi_size = max(8, int(round(hex_w * 0.62)))
            poi_key = ("poi", poi, poi_size)
            if poi_key not in icons:
                icons[poi_key] = _poi_icon(poi, poi_size, paint)
            sprite, ax, ay = icons[poi_key]
            shift_x = radius * 0.28 if place else 0.0
            _paste(image, sprite, round(cx + shift_x) - ax, round(cy + radius * 0.28) - ay)

    # -- pins ---------------------------------------------------------------
    # Each at its own place in its hex, as the map puts it, over the stamps.
    marked = read.pins() if pins else []
    pin_size = max(6 if preview else 12, int(round(hex_w * 0.42)))
    markers: Dict[Tuple[int, int, int], Tuple[Image.Image, int, int]] = {}
    pin_rows = []
    # The first cell's middle stands on the region's north-west corner.
    x0, y0 = centre(0, 0)
    for pin in marked:
        x = x0 + read.east_offset(pin["lon"]) * read.km_per_degree * read.squeeze / read.size_km * hex_w
        y = y0 + (read.north - pin["lat"]) * read.km_per_degree / read.size_km * hex_w
        if pin["colour"] not in markers:
            markers[pin["colour"]] = _pin_marker(pin_size, pin["colour"])
        sprite, ax, ay = markers[pin["colour"]]
        _paste(image, sprite, round(x) - ax, round(y) - ay)
        if pin_names and pin["name"]:
            pin_rows.append((pin["name"], x, y))

    # -- lettering ----------------------------------------------------------
    draw = ImageDraw.Draw(image)
    if names and label_rows and radius >= 10:
        for place, x, y in label_rows:
            big = place["kind"] in ("capital", "city")
            font = _font(hex_w * (0.2 if place["kind"] == "capital" else 0.17 if big else 0.14),
                         bold=place["kind"] == "capital")
            draw_fallback_text(draw, (x, y + 1), place["name"], font, (34, 30, 24),
                               anchor="ma", stroke_width=max(1, int(hex_w * 0.02)),
                               stroke_fill=(246, 240, 224))
    if pin_rows and radius >= 10:
        # Above the pin's head, or under its point at the top of the sheet,
        # and moved in from the frame so no name is cut off.
        font = _font(max(11.0, hex_w * 0.17))
        stroke = max(1, int(hex_w * 0.02))
        inner = margin * 0.45 + max(1, int(margin * 0.08)) + stroke + 2
        for name, x, y in pin_rows:
            above = y - pin_size - 2
            box = fallback_text_bbox(draw, (0, 0), name, font, anchor="ls", stroke_width=stroke)
            text_w, text_h = box[2] - box[0], box[3] - box[1]
            ty = above if above - text_h >= inner else y + text_h + 3
            tx = min(max(x, inner + text_w / 2.0), image.width - inner - text_w / 2.0)
            draw_fallback_text(draw, (tx, ty), name, font, PIN_INK, anchor="ms",
                               stroke_width=stroke, stroke_fill=(246, 240, 224))
    if numbers and hex_w >= 44:
        font = _font(hex_w * 0.13)
        # Under a pointy-top hex's top corner, or a flat top edge.
        lift = radius * (0.86 if layout.grid == "pointy" else 0.74)
        for cell in cells:
            cx, cy = centre(*read.key(cell))
            draw.text((cx, cy - lift), cell["hex"], font=font, fill=(48, 42, 34), anchor="ma")

    # -- furniture ----------------------------------------------------------
    width, height = image.size
    frame = max(1, int(margin * 0.08))
    draw.rectangle([margin * 0.45, margin * 0.45, width - margin * 0.45, height - margin * 0.45],
                   outline=FRAME_INK, width=frame)
    scale_note = (f"One hex: {read.size_km:g} km ({read.size_km / 1.609344:.1f} mi) across, "
                  f"{hex_w} px")
    if compass:
        rose = max(40, int(min(width, height) * 0.09))
        sprite = _compass(rose)
        _paste(image, sprite, width - margin - rose - int(rose * 0.1), height - margin - rose - int(rose * 0.35))
        font = _font(max(10, rose * 0.11))
        draw.text((width - margin - int(rose * 0.1), height - margin - int(rose * 0.28)), scale_note,
                  font=font, fill=(40, 34, 26), anchor="ra", stroke_width=max(1, rose // 60),
                  stroke_fill=(246, 240, 224))

    meta = metadata(read, shape, plan)
    # Written only when asked for, so a picture without them is the same bytes.
    if read.project is not None:
        meta["child_map"] = read.project.get("title") or ""
        meta["rivers_from"] = "refined child map" if read.refined is not None else "world river graph"
    if pins:
        meta["pins"] = [{"name": pin["name"], "kind": pin["kind"],
                         "hex": cells[read.index[(pin["column"], pin["row"])]]["hex"]} for pin in marked]
    if read.players:
        meta["players_copy"] = PLAYERS_COPY
    stamped = [
        {k: cell[k] for k in ("hex", "poi", "terrain_override", "colour") if cell.get(k)}
        for cell in cells
        if cell.get("poi") or cell.get("terrain_override") or cell.get("colour")
    ]
    if stamped:
        meta["stamped_hexes"] = stamped
    return image, meta


def _pin_marker(size: int, colour: Tuple[int, int, int]) -> Tuple[Image.Image, int, int]:
    """A map pin ``size`` tall in ``colour``, with its point as the anchor."""
    ss = 4
    head = size * ss * 0.34
    pad = ss * 2
    width = int(math.ceil(head * 2 + pad * 2))
    height = int(math.ceil(size * ss + pad * 2))
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    cx, cy, tip = width / 2.0, pad + head, pad + size * ss
    edge = max(ss, head * 0.16)

    def shape(inset, fill):
        r = head - inset
        # The sides leave the head where a line from the point touches it.
        reach = tip - inset * 1.6 - cy
        angle = math.asin(min(1.0, r / max(reach, 1e-6)))
        side = (math.cos(angle) * r, math.sin(angle) * r)
        draw.polygon([(cx - side[0], cy + side[1]), (cx + side[0], cy + side[1]), (cx, tip - inset * 1.6)],
                     fill=fill)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)

    shape(0.0, (24, 20, 16, 235))
    shape(edge, (250, 246, 236, 255))
    shape(edge * 2.0, tuple(colour) + (255,))
    dot = head * 0.3
    draw.ellipse([cx - dot, cy - dot, cx + dot, cy + dot], fill=(250, 246, 236, 255))
    sprite = image.resize((max(1, width // ss), max(1, height // ss)), Image.Resampling.LANCZOS)
    return sprite, int(round(cx / ss)), int(round(tip / ss))


def _compass(size: int) -> Image.Image:
    """An eight-point compass rose with north marked, ``size`` across."""
    ss = 4
    s = size * ss
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    c = s / 2
    ink = (46, 38, 30, 255)
    paper = (246, 238, 216, 255)
    draw.ellipse([c - s * 0.36, c - s * 0.36, c + s * 0.36, c + s * 0.36], outline=ink, width=int(ss * 1.5))
    draw.ellipse([c - s * 0.3, c - s * 0.3, c + s * 0.3, c + s * 0.3], outline=ink, width=int(ss))
    for k in range(8):
        angle = math.radians(45 * k - 90)
        long_point = k % 2 == 0
        reach = s * (0.46 if long_point else 0.3)
        side = s * (0.07 if long_point else 0.05)
        tip = (c + reach * math.cos(angle), c + reach * math.sin(angle))
        left = (c + side * math.cos(angle - math.pi / 2), c + side * math.sin(angle - math.pi / 2))
        right = (c + side * math.cos(angle + math.pi / 2), c + side * math.sin(angle + math.pi / 2))
        # Each point half lit, half dark, as a drawn rose is.
        draw.polygon([tip, left, (c, c)], fill=paper, outline=ink)
        draw.polygon([tip, right, (c, c)], fill=ink, outline=ink)
    font = _font(s * 0.14, bold=True)
    draw.text((c, c - s * 0.47), "N", font=font, fill=ink, anchor="md")
    return image.resize((size, size), Image.Resampling.LANCZOS)


def metadata(read: Reading, shape: Dict[str, Any], plan: Dict[str, Any]) -> Dict[str, Any]:
    """What a VTT and the author need to lay a grid over the picture."""
    hex_w = shape["hex_px"]
    radius = hex_w / SQRT3
    region = read.sheet["region"]
    grid = read.layout.grid
    first = cell_centre(grid, 0, 0, hex_w)
    if grid == "square":
        lay = {"hex_height_px": hex_w, "hex_radius_px": round(hex_w / 2.0, 4), "row_spacing_px": hex_w,
               "orientation": "square", "offset": "none"}
    elif grid == "flat":
        lay = {"hex_height_px": hex_w, "hex_radius_px": round(radius, 4),
               "column_spacing_px": round(1.5 * radius, 4),
               "orientation": "flat-top", "offset": "odd columns shifted half a hex south"}
    else:
        lay = {"hex_height_px": round(2 * radius, 4), "hex_radius_px": round(radius, 4),
               "row_spacing_px": round(1.5 * radius, 4),
               "orientation": "pointy-top", "offset": "odd rows shifted half a hex east"}
    return {
        "format": "CartoVox illustrated hex map",
        "width_px": shape["width"], "height_px": shape["height"],
        "hex_width_px": hex_w, **lay, "grid": grid,
        "first_hex_centre_px": [round(shape["margin"] + first[0], 4), round(shape["margin"] + first[1], 4)],
        "columns": read.sheet["columns"], "rows": read.sheet["rows"], "hexes": len(read.sheet["hexes"]),
        "size_km": read.size_km, "size_mi": round(read.size_km / 1.609344, 3),
        "region": region, "middle_latitude": read.sheet["middle_latitude"],
        "map_look": plan["map_style"], "stamp_style": plan["appearance"]["stamp_style"],
        "world": read.sheet.get("world") or "",
    }


def _save(image: Image.Image, meta: Dict[str, Any], target, preview: bool) -> None:
    info = PngInfo()
    info.add_text("Software", "CartoVox")
    info.add_text("Title", f"{meta['world'] or 'World'}: hex map, {meta['size_km']:g} km hexes")
    info.add_text("cartovox:hex_width_px", str(meta["hex_width_px"]))
    info.add_text("cartovox:hexmap", json.dumps(meta, ensure_ascii=False))
    # A light compression: a 16K picture spends most of its time here, and
    # the painted ground does not shrink much further at higher levels.
    image.save(target, format="PNG", pnginfo=info, compress_level=1 if preview else 4)


def png(world_dir: str, size_km: float, bounds: Any = None, **options) -> Tuple[bytes, Dict[str, Any]]:
    """The hex map as PNG bytes, the VTT grid written into its text chunks."""
    image, meta = render(world_dir, size_km, bounds, **options)
    stream = io.BytesIO()
    _save(image, meta, stream, bool(options.get("preview")))
    return stream.getvalue(), meta


def write_png(world_dir: str, target: str, size_km: float, bounds: Any = None, **options) -> Dict[str, Any]:
    """The hex map written straight to a file: a 16K picture is not held twice."""
    image, meta = render(world_dir, size_km, bounds, **options)
    _save(image, meta, target, bool(options.get("preview")))
    return meta
