"""A region world from an imported or drawn map (Delta V13, regions from a drawing).

Create's Import and Draw paths read a map as a whole planet. When the author
says the map shows a region of a given size instead (``N x M`` miles or km),
the map is the region at its true size: a host planet is built quietly from
the brief (world/region_worlds.py), a window of the region's size and
latitude is placed on it, and the region map is built at the chosen detail
(world/region_generation.py) with the author's map as the region's own:

* **The sheet is the region.** A point ``(u, v)`` of the sheet (fractions,
  ``v`` down) is the point ``x = (u - 1/2) W``, ``y = (1/2 - v) H`` km on the
  region's plane (the frame is centred on the region's middle), so the
  sheet's scale and position are the region's (:func:`plane_of`,
  :func:`sheet_of`).
* **Land and sea.** Every step of the region keeps the author's coastline:
  a step whose cells are coarser than the sheet's pixels takes each cell's
  share of drawn land (more than half is land); a finer one reads the
  signed distance to the drawn coast between pixels, with a sub-pixel
  wander hashed from the plane, so the coast is the drawing's to within a
  cell and never a staircase of its pixels (:func:`drawn_land`). A picture
  larger than the sheet has its coast traced at its own detail
  (world/fine_coast.py), and the finer steps read that.
* **Heights.** The author's heights (a height guide, or a drawing's grey
  heights) set the ground's broad shape; without them each version raises
  its own (:func:`variant`). Each step keeps its own fine detail on top
  (:func:`hold_tile`). Drawn rivers are cut as valleys the water follows and
  held as rivers at every step (:func:`tile_rivers`).
* **Biomes.** A biome or Köppen guide, or painted cover, is followed as the
  world import follows one (``biomes.follow_painted``); where it asks for
  what the host's climate would not grow, :func:`guide_conflicts` says so.
* **Places.** Drawn towns are the region's major places (world/region_peoples.py).

The host gives the climate and the ground beyond the region's edge; the
drawing gives the shape inside it.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .windows_safe import replace_file

SCHEMA_VERSION = 1
#: Names the rules below; a change rebuilds every drawn region.
ALGORITHM = "region-drawing-1"
#: The sheet is kept at most this many pixels on its longer side: all the
#: import bench itself keeps (import_workshop.MAX_WORKING_WIDTH), so a
#: region's coast has every bay the author confirmed there.
MAX_PIXELS = 2048
#: The candidate cards are small pictures, drawn from a sheet of this size.
CARD_PIXELS = 512
#: Where a host world keeps the drawings read for its candidates.
DRAWINGS_DIR = ".drawings"
#: A drawn region's own sheet, beside its region.json.
DRAWING_NAME = "drawing.npz"

#: How each version raises ground the author left without heights: its name
#: and its peak as a share of the host's own relief at the place.
CHARACTERS = (("rolling", 0.55), ("hilly", 1.0), ("rugged", 1.7))
#: Bounds of the peak a version raises (metres).
PEAK_BOUNDS_M = (120.0, 3200.0)
#: Bounds of a peak height the author gave themselves (metres).
ASKED_PEAK_BOUNDS_M = (20.0, 12000.0)
#: What an import may hold that a region has no place for yet; its own
#: realms, roads and names are made for it (world/region_peoples.py).
NOT_CARRIED = ("realms", "provinces", "roads", "sea_lanes", "labels", "markers",
               "religions", "cultures")
#: A drawn coast wanders this share of a pixel either side where cells are
#: finer than the sheet's pixels.
COAST_WANDER_PX = 0.45
#: Land is held at least this far above the sea, the sea this far below.
SHORE_M = 0.5
#: The sea floor falls this many metres per km from the drawn coast, to the
#: shelf's depth.
SEA_SLOPE_M_PER_KM = 30.0
SHELF_M = 180.0
#: A step keeps this share of its own fine detail on the drawn heights, at
#: most this share of the drawing's peak either way.
DETAIL_SHARE = 0.6
DETAIL_CAP_SHARE = 0.2
#: A drawn river's valley: half as wide as this share of the region's side,
#: at least this many pixels; its floor falls to the sea at the mouth.
VALLEY_SIDE_SHARE = 1.0 / 45.0
VALLEY_MIN_PX = 1.5
VALLEY_FLOOR_SHARE = 0.8
#: On the author's own heights a river's bed is this deep, and a river is cut
#: through no ground further above it than this share of the region's peak
#: (at most world/river_guide.py ``CLIMB_M``).
RIVER_BED_M = 10.0
#: Every pixel of a bed stands at least this far above the next one down.
BED_STEP_M = 0.02
CLIMB_PEAK_SHARE = 0.15
#: A drawn lake's middle is at most this deep, its shore and rim this far
#: below and above its level.
LAKE_DEPTH_M = 60.0
LAKE_SHORE_M = 2.0
#: Pixels of open water laid round the sheet while its rivers are read.
SHEET_RIM = 4
#: The numbers of the drawn lakes on a region's tiles start here (above the
#: tiles' own, world/continent_hydrology.py ``FINE_ID_BASE``).
DRAWN_LAKE_ID = 2_000_000_000
#: Salt for the coast's wander.
WANDER_SALT = 0xD7A3_0C05
RELIEF_SALT = 0xD7A3_0E1F


class DrawingError(ValueError):
    """A map that cannot become a region."""


# ---------------------------------------------------------------------------
# The sheet on the region's plane
# ---------------------------------------------------------------------------

def plane_of(u, v, width_km: float, height_km: float) -> Tuple[np.ndarray, np.ndarray]:
    """Plane km (east, north) of sheet fractions ``(u, v)``, ``v`` down."""
    u = np.asarray(u, dtype=float)
    v = np.asarray(v, dtype=float)
    return (u - 0.5) * float(width_km), (0.5 - v) * float(height_km)


def sheet_of(x_km, y_km, width_km: float, height_km: float) -> Tuple[np.ndarray, np.ndarray]:
    """Sheet fractions ``(u, v)`` of plane km: the inverse of :func:`plane_of`."""
    x = np.asarray(x_km, dtype=float)
    y = np.asarray(y_km, dtype=float)
    return x / float(width_km) + 0.5, 0.5 - y / float(height_km)


def sheet_of_lonlat(lon: float, lat: float) -> Tuple[float, float]:
    """A drawn point's sheet fractions: drawings keep their points in the
    degrees of a whole-planet sheet (world/drawn_rivers.py)."""
    return (float(lon) + 180.0) / 360.0, (90.0 - float(lat)) / 180.0


def lonlat_of_sheet(u: float, v: float) -> List[float]:
    """The inverse of :func:`sheet_of_lonlat`, held just inside the sheet:
    its two sides are not one meridian."""
    u, v = min(max(float(u), 0.0), 1.0 - 1e-9), min(max(float(v), 0.0), 1.0 - 1e-9)
    return [u * 360.0 - 180.0, 90.0 - v * 180.0]


# ---------------------------------------------------------------------------
# Reading the import
# ---------------------------------------------------------------------------

def _fit(array: np.ndarray, rows: int, cols: int, how: str) -> np.ndarray:
    from PIL import Image
    if array.shape == (rows, cols):
        return array
    if how == "nearest":
        image = Image.fromarray(np.asarray(array, dtype=np.uint8))
        return np.asarray(image.resize((cols, rows), Image.Resampling.NEAREST))
    image = Image.fromarray(np.asarray(array, dtype=np.float32), mode="F")
    method = Image.Resampling.BOX if how == "area" else Image.Resampling.BILINEAR
    return np.asarray(image.resize((cols, rows), method), dtype=np.float32)


def _working_shape(shape: Sequence[int], longest: int = MAX_PIXELS) -> Tuple[int, int]:
    rows, cols = int(shape[0]), int(shape[1])
    scale = min(1.0, longest / max(rows, cols))
    return max(8, int(round(rows * scale))), max(8, int(round(cols * scale)))


def _tones(image) -> np.ndarray:
    """A grey picture's tones, 0..1. Pillow turns a 16-bit grey above 255 to
    white when it converts one to 8 bits, so those are read as they are."""
    if image.mode.startswith("I;16"):
        return np.asarray(image, dtype=np.float32) / 65535.0
    return np.asarray(image.convert("L"), dtype=np.float32) / 255.0


def for_cards(sheet: Mapping[str, Any]) -> Dict[str, Any]:
    """The sheet at the size its candidate cards are drawn from, under its own
    digest, so every version is the one the region is built to."""
    shape = np.shape(sheet["land"])
    rows, cols = _working_shape(shape, CARD_PIXELS)
    if (rows, cols) == tuple(shape):
        return dict(sheet)
    out = dict(sheet, land=_fit(np.asarray(sheet["land"], dtype=np.float32), rows, cols, "area") > 0.5)
    for name, how in (("relative", "linear"), ("metres", "linear"), ("classes", "nearest")):
        if sheet.get(name) is not None:
            out[name] = _fit(np.asarray(sheet[name]), rows, cols, how)
    return out


def _follows_classes(preparation: Mapping[str, Any]) -> bool:
    flags = preparation.get("class_flags") or {}
    report = preparation.get("report") or {}
    layers = ((report.get("guides") or {}).get("layers") or {})
    cover = (report.get("drawn_canvas") or {}).get("cover")
    return bool(flags.get("follow_biomes") or "biome" in layers or "koppen" in layers or cover)


def from_terrain(terrain: Mapping[str, Any]) -> Dict[str, Any]:
    """The region's sheet from a prepared import (studio_routes/jobs.py
    ``_terrain_upload``): its land, the author's heights if any (relative
    0..1 over the land, or metres), its classes when they are to be
    followed, and its drawn rivers and towns in sheet fractions."""
    from PIL import Image
    preparation = terrain["preparation"]
    report = preparation.get("report") or {}
    if (report.get("world_completion") or {}).get("enabled"):
        raise DrawingError("A region's map is the whole region: it is not placed on a larger world")
    data = preparation["data"]
    # What the author answered about their map (world/import_interview.py).
    asked = (report.get("interview") or {}).get("settings") or {}
    relative = metres = None
    if preparation.get("extension") == ".npz":
        with np.load(io.BytesIO(data), allow_pickle=False) as archive:
            elevation = np.asarray(archive["elevation"], dtype=np.float32)
            land = np.asarray(archive["authored_land"]).astype(bool)
        metres = np.where(land, np.maximum(elevation, SHORE_M), 0.0).astype(np.float32)
    else:
        with Image.open(io.BytesIO(data)) as image:
            mode = preparation.get("terrain_image_mode")
            if mode == "heightfield":
                field = _tones(image)
                sea = float(preparation.get("terrain_sea_level_fraction") or 0.5)
                land = field > sea
                black, white = asked.get("terrain_height_low_m"), asked.get("terrain_height_high_m")
                if asked.get("terrain_height_range") == "metres" and black is not None \
                        and white is not None and white > black:
                    # The author said what black and white stand for.
                    metres = np.where(land, np.maximum(black + field * (white - black), SHORE_M),
                                      0.0).astype(np.float32)
                elif asked.get("terrain_land_heights") != "generated":
                    relative = np.where(land, np.clip((field - sea) / max(1.0 - sea, 1e-6), 0.0, 1.0),
                                        0.0).astype(np.float32)
            else:
                land = np.asarray(image.convert("RGB"), dtype=np.uint8)[..., 0] > 127
    if land.mean() < 0.002:
        raise DrawingError("The map holds no land to make a region of")
    rows, cols = _working_shape(land.shape)
    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "source_shape": [int(land.shape[0]), int(land.shape[1])],
        "land": _fit(land.astype(np.float32), rows, cols, "area") > 0.5,
        "relative": None if relative is None else _fit(relative, rows, cols, "linear"),
        "metres": None if metres is None else _fit(metres, rows, cols, "linear"),
        "classes": None, "class_ids": None,
        "drawn": bool(report.get("drawn_canvas") and not (report.get("drawn_canvas") or {})
                      .get("source")),
    }
    if asked.get("terrain_land_max_m") and relative is not None:
        out["asked_peak_m"] = float(np.clip(asked["terrain_land_max_m"], *ASKED_PEAK_BOUNDS_M))
    classes = preparation.get("class_index")
    if classes is not None and _follows_classes(preparation):
        from .map_reading import CLASS_IDS
        out["classes"] = _fit(np.asarray(classes, dtype=np.uint8), rows, cols, "nearest")
        out["class_ids"] = list(preparation.get("class_ids") or CLASS_IDS)
    canvas = report.get("drawn_canvas") or {}
    # The rivers a world of this map would hold as the author's.
    from .recipe_rivers import rivers_of
    rivers = [[[round(u, 6), round(v, 6)] for u, v in (sheet_of_lonlat(*p) for p in points)]
              for _section, _origin, _index, points, held in rivers_of(report) if held]
    guide = report.get("river_guide") or {}
    lakes = [{"points": [[round(u, 6), round(v, 6)] for u, v in
                         (sheet_of_lonlat(p[0], p[1]) for p in lake["points"])]}
             for lake in ((guide.get("placed") or {}).get("lakes") or [])
             if len(lake.get("points") or []) >= 3]
    cities = []
    # Drawn towns, and the ones read off the picture and accepted.
    from .drawn_rivers import _recipe_cities
    for city in _recipe_cities(report):
        u, v = sheet_of_lonlat(city["lon"], city["lat"])
        if 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0:
            cities.append({"name": str(city["name"]), "kind": str(city.get("kind") or "town"),
                           "u": round(u, 6), "v": round(v, 6)})
    out["rivers"] = rivers
    if lakes:
        out["lakes"] = lakes
    if rivers and (guide.get("placed") or {}).get("rivers"):
        from .river_guide import mode_of
        out["only_mine"] = mode_of(guide) == "only-mine"
    out["cities"] = cities
    source = terrain.get("source_bytes")
    if source is not None and preparation.get("extension") != ".npz":
        from . import fine_coast
        fine = fine_coast.trace(source, report, out["land"],
                                heights=preparation.get("terrain_image_mode") == "heightfield"
                                and report.get("using_kind") == "heightfield")
        if fine is not None:
            out["fine"], out["fine_shape"] = fine_coast.pack(fine), list(fine.shape)
    out["not_carried"] = {key: len(canvas[key]) for key in NOT_CARRIED if canvas.get(key)}
    out["digest"] = digest(out)
    return out


def digest(sheet: Mapping[str, Any]) -> str:
    """A stable name for a sheet: its arrays and what was drawn on it."""
    h = hashlib.sha256(ALGORITHM.encode())
    for name in ARRAYS:
        value = sheet.get(name)
        if value is not None:
            h.update(name.encode())
            h.update(np.ascontiguousarray(value).tobytes())
    meta = {k: sheet.get(k) for k in ("class_ids", "rivers", "cities", "variant", "peak_m")}
    meta.update({k: sheet[k] for k in ("lakes", "only_mine") if sheet.get(k)})
    if sheet.get("asked_peak_m"):
        meta["asked_peak_m"] = sheet["asked_peak_m"]
    h.update(json.dumps(meta, sort_keys=True, default=str).encode())
    return h.hexdigest()[:20]


def heights_given(sheet: Mapping[str, Any]) -> bool:
    return sheet.get("relative") is not None or sheet.get("metres") is not None


# ---------------------------------------------------------------------------
# Keeping a sheet
# ---------------------------------------------------------------------------

ARRAYS = ("land", "relative", "metres", "classes", "height_m", "sdf", "fine")
META = ("schema_version", "source_shape", "class_ids", "drawn", "rivers", "lakes", "only_mine",
        "river_beds", "cities", "digest", "variant", "character", "peak_m", "seed", "width_km",
        "height_km", "base", "asked_peak_m", "not_carried", "fine_shape")


def save(path: str, sheet: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    os.makedirs(os.path.dirname(path), exist_ok=True)
    arrays = {name: np.asarray(sheet[name]) for name in ARRAYS if sheet.get(name) is not None}
    temporary = path + ".part.npz"
    np.savez_compressed(temporary, **arrays)
    replace_file(temporary, path)
    atomic_write_json(path[:-4] + ".json", {k: sheet.get(k) for k in META if k in sheet})


_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}


def load(path: str, expected: Optional[str] = None) -> Dict[str, Any]:
    """A kept sheet; cached per process by its path and digest (a region's
    tiles read it once per worker)."""
    from .manifest import read_json
    key = (path, str(expected or ""))
    if expected and key in _CACHE:
        return _CACHE[key]
    meta = read_json(path[:-4] + ".json", None)
    if not isinstance(meta, Mapping):
        raise FileNotFoundError(path)
    sheet: Dict[str, Any] = dict(meta)
    with np.load(path, allow_pickle=False) as data:
        for name in ARRAYS:
            sheet[name] = np.asarray(data[name]) if name in data.files else None
    if expected and sheet.get("digest") != expected:
        raise FileNotFoundError(f"{path} is not the drawing {expected}")
    if expected:
        _CACHE.clear()
        _CACHE[key] = sheet
    return sheet


def base_path(world_dir: str, name: str) -> str:
    from .region_maps import regions_dir
    if not name.isalnum():
        raise DrawingError("Unknown drawing")
    return os.path.join(regions_dir(world_dir), DRAWINGS_DIR, f"{name}.npz")


def region_path(world_dir: str, rid: str) -> str:
    from .region_maps import region_dir
    return os.path.join(region_dir(world_dir, rid), DRAWING_NAME)


# ---------------------------------------------------------------------------
# A version: the heights the region is built to
# ---------------------------------------------------------------------------

def _distance_px(mask: np.ndarray) -> np.ndarray:
    """Pixels from each pixel of ``mask`` to the nearest pixel outside it."""
    import cv2
    padded = np.pad(np.asarray(mask, dtype=np.uint8), 1, mode="edge")
    return cv2.distanceTransform(padded, cv2.DIST_L2, 5)[1:-1, 1:-1].astype(np.float32)


def signed_distance(land: np.ndarray) -> np.ndarray:
    """Pixels to the drawn coast, positive on land: zero half way between a
    land pixel's centre and the sea pixel beside it."""
    land = np.asarray(land, dtype=bool)
    if land.all():
        return np.full(land.shape, 1e3, dtype=np.float32)
    if not land.any():
        return np.full(land.shape, -1e3, dtype=np.float32)
    return np.where(land, _distance_px(land) - 0.5, 0.5 - _distance_px(~land)).astype(np.float32)


def sheet_grid(shape: Sequence[int], width_km: float, height_km: float):
    """Plane km of a sheet's pixel centres: its rows' ``y`` and columns' ``x``."""
    rows, cols = int(shape[0]), int(shape[1])
    u = (np.arange(cols) + 0.5) / cols
    v = (np.arange(rows) + 0.5) / rows
    x, _ = plane_of(u, 0.0, width_km, height_km)
    _, y = plane_of(0.0, v, width_km, height_km)
    return y, x


def generated_relief(land: np.ndarray, width_km: float, height_km: float, seed: int
                     ) -> np.ndarray:
    """Ground for a sheet without heights, 0..1 over its land: rising inland
    from the drawn coast, with ridges of the version's own noise. The noise
    is on the region's plane, so a sheet read at another size raises the
    same ground."""
    from .continent_tiles import coordinate_fbm
    rows, cols = land.shape
    px_km = max(width_km / cols, height_km / rows)
    side = max(width_km, height_km)
    y, x = sheet_grid(land.shape, width_km, height_km)
    inland = _distance_px(land) * px_km
    ramp = 1.0 - np.exp(-inland / max(side / 16.0, 2.0 * px_km))
    noise = coordinate_fbm(seed ^ RELIEF_SALT, y, x, side / 2.5, 6, 0.75)
    ridge = 1.0 - np.abs(np.clip(noise / 1.6, -1.0, 1.0))
    broad = 0.5 + 0.5 * np.clip(coordinate_fbm(seed ^ (RELIEF_SALT + 1), y, x, side / 1.5,
                                               3, 0.9) / 1.2, -1.0, 1.0)
    rel = ramp * (0.1 + 0.9 * broad) * (0.4 + 0.6 * ridge ** 2)
    rel = np.where(land, rel, 0.0)
    top = float(rel.max())
    return (rel / top if top > 0 else rel).astype(np.float32)


def _sheet_network(height: np.ndarray, land: np.ndarray, sheet: Mapping[str, Any],
                   climb_m: float, heights_win: bool):
    """Which way each drawn river runs on the sheet and the cells of each
    drawn lake (world/author_drainage.py), on the sheet with a rim of
    SHEET_RIM pixels of open water round it: a river that leaves the sheet
    has its mouth there, and the sheet's two sides never touch."""
    from .author_drainage import drain, lake_numbers
    from .river_inclusion import _lowest_beside, line_cells
    rows, cols = land.shape
    lakes = [{"points": [lonlat_of_sheet(u, v) for u, v in lake["points"]]}
             for lake in sheet.get("lakes") or []]
    numbers, status = lake_numbers(lakes, land.ravel(), cols)
    paths = []
    for points in sheet.get("rivers") or []:
        cells = line_cells({"points": [lonlat_of_sheet(u, v) for u, v in points]}, cols, rows)
        paths.append((cells // cols + SHEET_RIM) * (cols + 2 * SHEET_RIM) + cells % cols + SHEET_RIM)
    ground, wide_land = np.pad(height, SHEET_RIM), np.pad(land, SHEET_RIM)
    if heights_win:
        ground = _lowest_beside(np.where(wide_land, ground, np.inf))
    network = drain(ground.ravel(), wide_land.ravel(), paths,
                    np.pad(numbers.reshape(rows, cols), SHEET_RIM).ravel(),
                    cols + 2 * SHEET_RIM, climb_m=climb_m if heights_win else np.inf)
    network.lakes, network.heights_win = status, heights_win
    return network


def _shape_water(height: np.ndarray, land: np.ndarray, sheet: Mapping[str, Any],
                 px_km: float, side_km: float, heights_win: bool
                 ) -> Tuple[np.ndarray, List[List[List[float]]], List[Dict[str, Any]]]:
    """The sheet's ground with its drawn rivers and lakes in it: each river
    in a bed that falls all the way to its mouth, each lake a bowl whose rim
    holds it.

    Which end of a river is its mouth is read from the ground, whichever way
    it was drawn. On ground a version raised the bed lies in a valley; on
    the author's heights it is RIVER_BED_M deep and nothing beside it is
    carved, and a river is not cut through ground far above it
    (world/river_guide.py ``shape_ground``). Returns the ground, each
    river's bed (sheet fractions and metres, about a point a pixel) and each
    lake with its ``level_m``."""
    import cv2
    from types import SimpleNamespace
    from .river_guide import CLIMB_M, shape_ground
    if not sheet.get("rivers") and not sheet.get("lakes"):
        return height, [], []
    rows, cols = height.shape
    peak = float(height.max())
    network = _sheet_network(height, land, sheet, min(CLIMB_M, CLIMB_PEAK_SHARE * peak),
                             heights_win)
    if not network.order:
        return height, [], []
    h, w = rows + 2 * SHEET_RIM, cols + 2 * SHEET_RIM
    lon, lat = np.meshgrid(np.zeros(w), np.zeros(h))
    grid = SimpleNamespace(w=w, h=h, radius_km=px_km * h / math.pi, lon2d_deg=lon, lat2d_deg=lat)
    network.heights_win = True      # the valley beside a river is this module's own
    graded, report = shape_ground(grid, np.pad(height, SHEET_RIM), np.pad(land, SHEET_RIM), (),
                                  basins=False, lake_depth_m=min(LAKE_DEPTH_M, 0.1 * peak),
                                  network=network)
    levels = {int(row["key"]): float(row["level_m"]) for row in report["lakes"]}
    down, number = network.down, network.lake
    level_of: Dict[int, float] = {}
    for cell in np.flatnonzero(number).tolist():
        if cell in levels:
            level_of[int(number[cell])] = levels[cell]
    # From the mouths up: each bed below its own ground, never below the
    # water it runs to.
    flat = graded.ravel()
    bed = np.full(flat.size, np.inf)
    for cell in network.order:
        if number[cell]:
            bed[cell] = level_of[int(number[cell])]
            continue
        own = float(flat[cell])
        want = own - min(RIVER_BED_M, 0.5 * own) if heights_win else own * VALLEY_FLOOR_SHARE
        bed[cell] = max(want, bed[down[cell]] + BED_STEP_M if down[cell] >= 0 else 0.0)
    inner = (slice(SHEET_RIM, -SHEET_RIM),) * 2
    graded = graded[inner]
    lake = number.reshape(h, w)[inner] > 0
    floor = np.where(lake, np.inf, bed.reshape(h, w)[inner])
    river = np.isfinite(floor)
    carved = graded
    beds: List[List[List[float]]] = []
    if river.any():
        distance, labels = cv2.distanceTransformWithLabels((~river).astype(np.uint8), cv2.DIST_L2, 5,
                                                           labelType=cv2.DIST_LABEL_PIXEL)
        # Label k is the k-th zero pixel in row-major order.
        order = np.zeros(int(labels.max()) + 1, dtype=np.int64)
        cells = np.flatnonzero(river.ravel())
        order[1:len(cells) + 1] = cells
        nearest = floor.ravel()[order[labels.ravel()]].reshape(height.shape)
        half = VALLEY_MIN_PX if heights_win else max(VALLEY_MIN_PX,
                                                     side_km * VALLEY_SIDE_SHARE / px_km)
        weight = np.exp(-(distance / half) ** 2)
        shore = cv2.dilate(lake.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        beside = land & ~river & ~shore & (not heights_win)
        carved = np.where(beside, np.minimum(graded, nearest + (graded - nearest) * (1.0 - weight)),
                          np.where(river, floor, graded))
        surface = np.where(lake, bed.reshape(h, w)[inner], nearest)
        for points in sheet.get("rivers") or []:
            u, v = _dense(np.asarray(points, dtype=float), cols, rows)
            if len(u) < 2:
                continue            # a dot, from a double click: no river
            r = np.clip(np.floor(v * rows).astype(int), 0, rows - 1)
            c = np.clip(np.floor(u * cols).astype(int), 0, cols - 1)
            # A level stands at the middle of the line's run over its pixel,
            # and the bed slopes between them.
            starts = np.flatnonzero(np.r_[True, (np.diff(r) != 0) | (np.diff(c) != 0)])
            middle = (starts + np.r_[starts[1:], len(r)] - 1) / 2.0
            level = np.interp(np.arange(len(r)), middle, surface[r[starts], c[starts]])
            beds.append([[round(float(a), 6), round(float(b), 6), round(float(z), 3)]
                         for a, b, z in zip(u, v, level)])
    held = []
    for status in network.lakes:
        points = sheet["lakes"][int(status["lake"])]["points"]
        inside = _polygon(points, np.arange(cols) + 0.5, np.arange(rows) + 0.5, cols, rows)
        found = number.reshape(h, w)[inner][inside]
        found = found[found > 0]
        if not found.size:
            # Smaller than a pixel: it stands in the ground at its middle.
            u, v = np.asarray(points, dtype=float).mean(axis=0)
            r = min(rows - 1, max(0, int(v * rows)))
            c = min(cols - 1, max(0, int(u * cols)))
            near = number.reshape(h, w)[inner][r, c]
            level = level_of[int(near)] if near else float(carved[r, c])
        else:
            level = level_of[int(np.bincount(found).argmax())]
        held.append({"points": points, "level_m": round(max(level, SHORE_M), 2)})
    return carved.astype(np.float32), beds, held


def _dense(points: np.ndarray, cols: int, rows: int) -> Tuple[np.ndarray, np.ndarray]:
    """A drawn line's ``(u, v)`` about every half pixel of its sheet."""
    lengths = np.hypot(*(np.diff(points, axis=0) * [cols, rows]).T)
    at = np.r_[0.0, np.cumsum(lengths)]
    along = np.union1d(np.linspace(0.0, at[-1], max(2, int(math.ceil(at[-1] * 2)) + 1)), at)
    return np.interp(along, at, points[:, 0]), np.interp(along, at, points[:, 1])


def _polygon(points: Sequence[Sequence[float]], x: np.ndarray, y: np.ndarray, width: float,
             height: float) -> np.ndarray:
    """Which cells (columns at ``x``, rows at ``y``) lie inside a polygon of
    fractions of ``width`` and ``height``."""
    ring = np.asarray(points, dtype=float) * [width, height]
    inside = np.zeros((len(y), len(x)), dtype=bool)
    rows = np.flatnonzero((y >= ring[:, 1].min()) & (y <= ring[:, 1].max()))
    x0, y0 = ring.T
    x1, y1 = np.roll(ring, -1, axis=0).T
    for row in rows.tolist():
        cross = (y0 > y[row]) != (y1 > y[row])
        at = np.sort(x0[cross] + (y[row] - y0[cross]) * (x1 - x0)[cross] / (y1 - y0)[cross])
        inside[row] = np.searchsorted(at, x, side="right") % 2 == 1
    return inside


def peak_for(host_highest_m: float, variant: int, sheet: Mapping[str, Any]) -> float:
    """The peak a version raises: the height the author gave their highest
    peak, or a share of the host's relief at the place."""
    if sheet.get("asked_peak_m"):
        return float(sheet["asked_peak_m"])
    base = float(np.clip(host_highest_m or 0.0, 400.0, 2400.0))
    share = CHARACTERS[int(variant) % len(CHARACTERS)][1]
    if sheet.get("relative") is not None:
        share = 1.0
    return float(np.clip(base * share, *PEAK_BOUNDS_M))


def variant(sheet: Mapping[str, Any], number: int, *, width_km: float, height_km: float,
            peak_m: float) -> Dict[str, Any]:
    """One version of the region built from a sheet: its heights in metres
    above the sea (the author's, scaled to ``peak_m`` when they are
    relative, or raised by the version's own seed), its rivers cut in, and
    the signed distance to its coast."""
    land = np.asarray(sheet["land"], dtype=bool)
    rows, cols = land.shape
    px_km = max(width_km / cols, height_km / rows)
    seed = int(hashlib.sha256(f"{sheet['digest']}:{int(number)}".encode()).hexdigest()[:8], 16)
    if sheet.get("metres") is not None:
        height = np.asarray(sheet["metres"], dtype=np.float32)
        character = "yours"
        peak_m = float(height[land].max()) if land.any() else 0.0
    elif sheet.get("relative") is not None:
        height = np.asarray(sheet["relative"], dtype=np.float32) * float(peak_m)
        character = "yours"
    else:
        height = generated_relief(land, width_km, height_km, seed) * float(peak_m)
        character = CHARACTERS[int(number) % len(CHARACTERS)][0]
    height, beds, lakes = _shape_water(height, land, sheet, px_km, max(width_km, height_km),
                                       heights_given(sheet))
    out = {k: sheet.get(k) for k in META if k in sheet}
    out.update({"land": land, "classes": sheet.get("classes"), "fine": sheet.get("fine"),
                "height_m": np.where(land, np.maximum(height, 0.0), 0.0).astype(np.float32),
                "sdf": signed_distance(land), "variant": int(number), "character": character,
                "peak_m": round(float(peak_m), 1), "seed": seed, "width_km": float(width_km),
                "height_km": float(height_km), "base": sheet.get("digest")})
    if beds:
        out["river_beds"] = beds
    if lakes:
        out["lakes"] = lakes
    out["digest"] = digest(out)
    return out


# ---------------------------------------------------------------------------
# A tile of a region step
# ---------------------------------------------------------------------------

def task_drawing(world_dir: str, spec: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """What a region's tasks carry of its drawing (``None`` for a region
    without one): where its sheet is and its frame on the plane."""
    meta = spec.get("drawing")
    if not isinstance(meta, Mapping):
        # A region framed on Real Earth holds Earth's measured coast the
        # same way (world/earth_region_ground.py).
        from .earth_region_ground import task
        return task(world_dir, spec)
    return {"path": region_path(world_dir, spec["id"]), "digest": meta["digest"],
            "width_km": float(meta["width_km"]), "height_km": float(meta["height_km"])}


def _bilinear(field: np.ndarray, fr: np.ndarray, fc: np.ndarray) -> np.ndarray:
    rows, cols = field.shape
    fr = np.clip(fr, 0.0, rows - 1.0)
    fc = np.clip(fc, 0.0, cols - 1.0)
    r0 = np.minimum(np.floor(fr).astype(np.int64), max(rows - 2, 0))
    c0 = np.minimum(np.floor(fc).astype(np.int64), max(cols - 2, 0))
    r1, c1 = np.minimum(r0 + 1, rows - 1), np.minimum(c0 + 1, cols - 1)
    tr, tc = fr - r0, fc - c0
    f = np.asarray(field)
    top = f[r0, c0] * (1 - tc) + f[r0, c1] * tc
    bottom = f[r1, c0] * (1 - tc) + f[r1, c1] * tc
    return top * (1 - tr) + bottom * tr


def _box_share(land: np.ndarray, r0, r1, c0, c1) -> np.ndarray:
    """The share of land pixels in boxes of the sheet (pixel edges, floats)."""
    table = np.zeros((land.shape[0] + 1, land.shape[1] + 1))
    np.cumsum(np.cumsum(land, axis=0, dtype=np.float64), axis=1, out=table[1:, 1:])

    def at(r, c):
        # The summed table read between its corners, bilinearly.
        return _bilinear(table, r, c)

    total = at(r1, c1) - at(r0, c1) - at(r1, c0) + at(r0, c0)
    area = np.maximum((r1 - r0) * (c1 - c0), 1e-9)
    return total / area


def drawn_land(sheet: Mapping[str, Any], y_km: np.ndarray, x_km: np.ndarray,
               cell_km: float) -> Tuple[np.ndarray, np.ndarray]:
    """Which cells of a window (rows at ``y_km``, columns at ``x_km``, plane
    km, cells ``cell_km`` across) are drawn land, and which lie on the sheet.

    A cell coarser than the sheet's pixels is land when more than half of
    the sheet under it is; a finer one where the signed distance to the
    drawn coast, read between pixels and wandering by
    :data:`COAST_WANDER_PX`, is above zero."""
    from .continent_tiles import coordinate_fbm
    land = np.asarray(sheet["land"], dtype=bool)
    rows, cols = land.shape
    width_km, height_km = float(sheet["width_km"]), float(sheet["height_km"])
    u, _ = sheet_of(np.asarray(x_km, dtype=float), 0.0, width_km, height_km)
    _, v = sheet_of(0.0, np.asarray(y_km, dtype=float), width_km, height_km)
    on = (v[:, None] >= 0.0) & (v[:, None] <= 1.0) & (u[None, :] >= 0.0) & (u[None, :] <= 1.0)
    px_km = max(width_km / cols, height_km / rows)
    if sheet.get("fine") is not None and cell_km <= 1.5 * px_km:
        return _fine_land(sheet, u, v, y_km, x_km, cell_km) & on, on
    if cell_km > 1.5 * px_km:
        half_r = 0.5 * cell_km / height_km * rows
        half_c = 0.5 * cell_km / width_km * cols
        cr, cc = (v * rows)[:, None], (u * cols)[None, :]
        r0 = np.clip(cr - half_r, 0, rows) + 0 * cc
        r1 = np.clip(cr + half_r, 0, rows) + 0 * cc
        c0 = np.clip(cc - half_c, 0, cols) + 0 * cr
        c1 = np.clip(cc + half_c, 0, cols) + 0 * cr
        return (_box_share(land, r0, r1, c0, c1) > 0.5) & on, on
    sdf = np.asarray(sheet["sdf"], dtype=np.float64)
    fr = (v * rows - 0.5)[:, None] + 0 * u[None, :]
    fc = (u * cols - 0.5)[None, :] + 0 * v[:, None]
    distance = _bilinear(sdf, fr, fc)
    wander = coordinate_fbm(int(sheet.get("seed") or 0) ^ WANDER_SALT, y_km, x_km,
                            4.0 * px_km, 3, 0.7)
    return (distance + COAST_WANDER_PX * np.clip(wander / 1.2, -1.0, 1.0) > 0.0) & on, on


def _fine_land(sheet: Mapping[str, Any], u: np.ndarray, v: np.ndarray, y_km: np.ndarray,
               x_km: np.ndarray, cell_km: float) -> np.ndarray:
    """:func:`drawn_land` on the coast traced at the picture's own detail
    (world/fine_coast.py), of which only the window's part is opened."""
    from .continent_tiles import coordinate_fbm
    from .fine_coast import window
    rows, cols = (int(value) for value in sheet["fine_shape"])
    width_km, height_km = float(sheet["width_km"]), float(sheet["height_km"])
    px_km = max(width_km / cols, height_km / rows)
    # Room round the window for its cells' own width and for the distance to
    # a shore, which is read no further than a few pixels off.
    rim = 8 + int(np.ceil(cell_km / min(width_km / cols, height_km / rows)))
    fr, fc = np.clip(v, 0.0, 1.0) * rows, np.clip(u, 0.0, 1.0) * cols
    r0, r1 = max(0, int(fr.min()) - rim), min(rows, int(fr.max()) + rim + 1)
    c0, c1 = max(0, int(fc.min()) - rim), min(cols, int(fc.max()) + rim + 1)
    land = window(sheet["fine"], cols, r0, r1, c0, c1)
    fr, fc = (fr - r0)[:, None], (fc - c0)[None, :]
    if cell_km > 1.5 * px_km:
        half_r = 0.5 * cell_km / height_km * rows
        half_c = 0.5 * cell_km / width_km * cols
        top, bottom = np.clip(fr - half_r, 0, r1 - r0), np.clip(fr + half_r, 0, r1 - r0)
        left, right = np.clip(fc - half_c, 0, c1 - c0), np.clip(fc + half_c, 0, c1 - c0)
        return _box_share(land, top + 0 * fc, bottom + 0 * fc, left + 0 * fr, right + 0 * fr) > 0.5
    distance = _bilinear(signed_distance(land), fr - 0.5 + 0 * fc, fc - 0.5 + 0 * fr)
    wander = coordinate_fbm(int(sheet.get("seed") or 0) ^ WANDER_SALT, y_km, x_km,
                            4.0 * px_km, 3, 0.7)
    return distance + COAST_WANDER_PX * np.clip(wander / 1.2, -1.0, 1.0) > 0.0


def drawn_height(sheet: Mapping[str, Any], y_km: np.ndarray, x_km: np.ndarray
                 ) -> Tuple[np.ndarray, np.ndarray]:
    """The drawing's height above the sea and its signed distance to the
    coast in km at a window's cells, read between pixels."""
    rows, cols = np.asarray(sheet["land"]).shape
    width_km, height_km = float(sheet["width_km"]), float(sheet["height_km"])
    u, _ = sheet_of(np.asarray(x_km, dtype=float), 0.0, width_km, height_km)
    _, v = sheet_of(0.0, np.asarray(y_km, dtype=float), width_km, height_km)
    fr = (v * rows - 0.5)[:, None] + 0 * u[None, :]
    fc = (u * cols - 0.5)[None, :] + 0 * v[:, None]
    px_km = max(width_km / cols, height_km / rows)
    return (_bilinear(np.asarray(sheet["height_m"]), fr, fc),
            _bilinear(np.asarray(sheet["sdf"]), fr, fc) * px_km)


def hold_tile(z: np.ndarray, land: np.ndarray, window, drawing: Mapping[str, Any], *,
              sea_level: float, strokes: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A tile's finished ground with the drawing held on it: drawn land
    above the sea at the drawing's heights, drawn sea below it, each with
    this step's own fine detail kept. Cells beyond the sheet are the host's.
    Returns the heights, the land and which cells changed side. ``strokes``
    is what the author's strokes moved, which only Earth's coast reads."""
    if drawing.get("earth"):
        from .earth_region_ground import hold
        return hold(z, land, window, drawing, sea_level=sea_level, strokes=strokes)
    from . import downscale as ds
    sheet = load(drawing["path"], drawing["digest"])
    factor = int(window.factor)
    land_d, on = drawn_land(sheet, window.y_km, window.x_km, window.cell_km)
    height, distance_km = drawn_height(sheet, window.y_km, window.x_km)
    z = np.asarray(z, dtype=np.float64)
    if z.shape[0] % factor == 0 and z.shape[1] % factor == 0 and factor > 1:
        smooth = ds._bilinear(ds._block_mean(z, factor), factor)
    else:
        smooth = z
    cap = DETAIL_CAP_SHARE * max(float(sheet.get("peak_m") or 0.0), 50.0)
    detail = np.clip((z - smooth) * DETAIL_SHARE, -cap, cap)
    low = sea_level + SHORE_M
    on_land = np.maximum(sea_level + SHORE_M + height + detail, low + 0.5 * np.abs(detail))
    depth = np.minimum(SHELF_M, 2.0 + SEA_SLOPE_M_PER_KM * np.maximum(-distance_km, 0.0))
    on_sea = np.minimum(sea_level - SHORE_M - depth + 0.3 * detail, sea_level - SHORE_M)
    lake, level = tile_lakes(sheet, window)
    river, bed = _tile_lines(sheet, window)
    if np.isfinite(bed).any():
        # A drawn river's bed falls to its mouth whatever detail lies there.
        on_land = np.where(np.isfinite(bed), np.minimum(on_land, sea_level + np.maximum(bed, SHORE_M)),
                           on_land)
        _run_down(bed, _down_the_beds(bed, land_d, np.zeros_like(land_d)), lowest=on_land)
    if lake is not None:
        import cv2
        top = np.where(lake >= 0, sea_level + level, -np.inf)
        around = cv2.dilate(top, np.ones((3, 3), np.uint8))
        rim = np.isfinite(around) & (lake < 0) & ~river
        on_land = np.where(lake >= 0, np.minimum(sea_level + height, top - LAKE_SHORE_M),
                           np.where(rim, np.maximum(on_land, around + LAKE_SHORE_M), on_land))
    held = np.where(on, np.where(land_d, on_land, on_sea), z)
    was = np.asarray(land, dtype=bool)
    out = np.where(on, land_d, was)
    return held, out, on & (out != was)


def _line_window(points: np.ndarray, sheet: Mapping[str, Any], window):
    """The window's cells a line crosses, one cell wide, and each one's place
    along the line's points. The whole line is walked, so every window that
    holds a cell of it walks it alike."""
    width_km, height_km = float(sheet["width_km"]), float(sheet["height_km"])
    cell = float(window.cell_km)
    rows, cols = len(window.y_km), len(window.x_km)
    x, y = plane_of(points[:, 0], points[:, 1], width_km, height_km)
    fc = (x - float(window.x_km[0])) / cell + 0.5
    fr = (float(window.y_km[0]) - y) / cell + 0.5
    none = (np.empty(0, dtype=int), np.empty(0, dtype=int), np.empty(0))
    if fc.max() < 0 or fc.min() >= cols or fr.max() < 0 or fr.min() >= rows:
        return none
    index = np.arange(len(points), dtype=float)
    steps = np.maximum(1, np.ceil(2.0 * np.hypot(np.diff(fc), np.diff(fr)))).astype(int)
    at = np.r_[np.repeat(index[:-1], steps)
               + np.concatenate([np.arange(n) / n for n in steps.tolist()]), index[-1]]
    c = np.floor(np.interp(at, index, fc)).astype(int)
    r = np.floor(np.interp(at, index, fr)).astype(int)
    new = np.r_[True, (np.diff(r) != 0) | (np.diff(c) != 0)]
    # A corner cell whose neighbours along the line touch is left out: it
    # would be a side channel one cell long.
    path: List[Tuple[int, int, float]] = []
    for here in zip(r[new].tolist(), c[new].tolist(), at[new].tolist()):
        while len(path) >= 2 and max(abs(path[-2][0] - here[0]), abs(path[-2][1] - here[1])) <= 1:
            path.pop()
        path.append(here)
    r, c, at = (np.array(part) for part in zip(*path))
    keep = (r >= 0) & (r < rows) & (c >= 0) & (c < cols)
    return r[keep], c[keep], at[keep]


def _tile_lines(sheet: Mapping[str, Any], window) -> Tuple[np.ndarray, np.ndarray]:
    """The cells of a window the drawn rivers run through, and the level of
    their beds there (metres above the sea, infinite off them)."""
    shape = (len(window.y_km), len(window.x_km))
    mask, bed = np.zeros(shape, dtype=bool), np.full(shape, np.inf)
    beds = sheet.get("river_beds")
    for points in beds or sheet.get("rivers") or []:
        line = np.asarray(points, dtype=float)
        r, c, at = _line_window(line, sheet, window)
        mask[r, c] = True
        if beds and len(r):
            np.minimum.at(bed, (r, c), np.interp(at, np.arange(len(line)), line[:, 2]))
    return mask, bed


def tile_rivers(drawing: Optional[Mapping[str, Any]], window) -> Optional[np.ndarray]:
    """The cells of a window a drawn river runs through, or ``None``."""
    if not drawing or drawing.get("earth"):
        return None
    mask, _bed = _tile_lines(load(drawing["path"], drawing["digest"]), window)
    return mask if mask.any() else None


def _down_the_beds(bed: np.ndarray, land: np.ndarray, wet: np.ndarray) -> np.ndarray:
    """Which way each drawn river cell's water goes, as a move code into the
    tiles' OFFSETS: to the lowest bed beside it below its own, else to the
    sea or a lake beside it, else nowhere (-1)."""
    from .continent_hydrology import OFFSETS
    code = np.full(bed.shape, -1, dtype=np.int64)
    best = np.where(np.isfinite(bed), bed, -np.inf)
    padded = np.pad(np.where(land, bed, np.inf), 1, constant_values=np.inf)
    water = np.pad(~land | wet, 1)
    rows, cols = bed.shape
    for k, (dy, dx) in enumerate(OFFSETS):
        beside = padded[1 + dy:1 + dy + rows, 1 + dx:1 + dx + cols]
        lower = beside < best
        code, best = np.where(lower, k, code), np.where(lower, beside, best)
    ends = np.isfinite(bed) & (code < 0)
    # Straight across an edge before across a corner.
    for k, (dy, dx) in sorted(enumerate(OFFSETS), key=lambda row: abs(row[1][0]) + abs(row[1][1])):
        into = ends & (code < 0) & water[1 + dy:1 + dy + rows, 1 + dx:1 + dx + cols]
        code = np.where(into, k, code)
    return np.where(np.isfinite(bed) & land, code, -1)


def _run_down(bed: np.ndarray, code: np.ndarray, *, lowest: Optional[np.ndarray] = None,
              largest: Sequence[np.ndarray] = ()) -> None:
    """Down every drawn river of a window, in place: ``lowest`` never rises
    on the way, and each of ``largest`` never falls."""
    from .continent_hydrology import OFFSETS
    rows, cols = np.nonzero(code >= 0)
    for i in np.argsort(-bed[rows, cols], kind="stable").tolist():
        r, c = int(rows[i]), int(cols[i])
        dy, dx = OFFSETS[int(code[r, c])]
        rr, cc = r + dy, c + dx
        if not (0 <= rr < bed.shape[0] and 0 <= cc < bed.shape[1]) or not np.isfinite(bed[rr, cc]):
            continue
        if lowest is not None and lowest[rr, cc] > lowest[r, c]:
            lowest[rr, cc] = lowest[r, c]
        for values in largest:
            if values[rr, cc] < values[r, c]:
                values[rr, cc] = values[r, c]


def tile_lakes(sheet: Mapping[str, Any], window
               ) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    """Each window cell's drawn lake (its place in the sheet's list, -1 off
    them) and that lake's level in metres above the sea; ``(None, None)``
    where no lake reaches the window."""
    lakes = sheet.get("lakes") or []
    if not lakes:
        return None, None
    width_km, height_km = float(sheet["width_km"]), float(sheet["height_km"])
    u, _ = sheet_of(np.asarray(window.x_km, dtype=float), 0.0, width_km, height_km)
    _, v = sheet_of(0.0, np.asarray(window.y_km, dtype=float), width_km, height_km)
    owner = np.full((len(v), len(u)), -1, dtype=np.int64)
    level = np.full(owner.shape, np.nan)
    for index, lake in enumerate(lakes):
        if lake.get("level_m") is None:
            continue
        us, vs = np.asarray(lake["points"], dtype=float).T
        rows = np.flatnonzero((v >= vs.min()) & (v <= vs.max()))
        cols = np.flatnonzero((u >= us.min()) & (u <= us.max()))
        if not rows.size or not cols.size:
            continue
        box = np.ix_(rows, cols)
        inside = _polygon(lake["points"], u[cols], v[rows], 1.0, 1.0) & (owner[box] < 0)
        owner[box] = np.where(inside, index, owner[box])
        level[box] = np.where(inside, float(lake["level_m"]), level[box])
    return (owner, level) if (owner >= 0).any() else (None, None)


def hold_water(fields: Dict[str, Any], drawing: Mapping[str, Any], window, land: np.ndarray,
               sea_level: float) -> None:
    """The drawn rivers and lakes held on a tile's finished water, in place:
    every cell a drawn river crosses is a river running down its own bed
    with the water found beside it, every cell of a drawn lake is that lake
    at its level, and where the author asked for only their own waters no
    other river runs on their map (nor, once they drew lakes, any other
    lake). Real Earth's own coast (world/earth_region_ground.py) is held the
    way a drawing's is and draws no water: its rivers are the climate's."""
    if drawing.get("earth"):
        return
    import cv2
    sheet = load(drawing["path"], drawing["digest"])
    ground = np.asarray(land, dtype=bool) & ~np.asarray(fields["sealed_runoff_mask"], dtype=bool)
    drawn, bed = _tile_lines(sheet, window)
    owner, level = tile_lakes(sheet, window)
    if not drawn.any() and owner is None and not sheet.get("only_mine"):
        return
    was = river = np.asarray(fields["is_river"], dtype=bool)
    lake = np.asarray(fields["lake"], dtype=bool)
    if sheet.get("only_mine"):
        river = np.zeros_like(river)
        if sheet.get("lakes"):
            lake = np.zeros_like(lake)
    river = river | (drawn & ground)
    mine = np.zeros(river.shape, dtype=bool) if owner is None else (owner >= 0) & ground
    lake = lake | mine
    river = river & ~mine
    block = np.ones((3, 3), np.uint8)
    elevation = np.array(fields["elevation"], dtype=float)
    if mine.any():
        top = np.where(mine, sea_level + np.nan_to_num(level), -np.inf)
        elevation = np.where(mine, np.minimum(elevation, top - LAKE_SHORE_M), elevation)
        rim = cv2.dilate(top, block)
        elevation = np.where(np.isfinite(rim) & ground & ~lake & ~river,
                             np.maximum(elevation, rim), elevation)
        fields["lake_id"] = np.where(mine, DRAWN_LAKE_ID + owner, fields["lake_id"])
        fields["lake_depth_m"] = np.where(mine, top - elevation, fields["lake_depth_m"])
        if "lake_regime_id" in fields:
            from .settled_water import REGIME_IDS
            regime = np.asarray(fields["lake_regime_id"])
            fields["lake_regime_id"] = np.where(mine & (regime == 0),
                                                REGIME_IDS["small_freshwater_lake"], regime)
    run = drawn & river & np.isfinite(bed)
    if run.any():
        own = np.where(run | (drawn & mine), bed, np.inf)
        code = _down_the_beds(own, np.asarray(land, dtype=bool), lake)
        code = np.where(run, code, -1)
        flows = {}
        for name in fields:
            if name == "drainage_km2" or name.startswith("discharge_"):
                values = np.array(fields[name], dtype=float)
                beside = cv2.dilate(np.where(was, values, 0.0), block)
                flows[name] = np.where(run & ~was, np.maximum(values, beside), values)
        _run_down(own, code, lowest=elevation, largest=list(flows.values()))
        if mine.any():
            # A bed that enters a lake stands at its shore, not under it.
            elevation = np.where(run & np.isfinite(rim) & (sea_level + own >= rim),
                                 np.maximum(elevation, rim), elevation)
        fields.update(flows)
        fields["flow_direction"] = np.where(run, code, fields["flow_direction"])
        if "stream_order" in fields:
            order = np.asarray(fields["stream_order"])
            beside = cv2.dilate(order.astype(np.float32), block)
            fields["stream_order"] = np.where(run & (order < 1), np.maximum(beside, 1), order)
        if "channel_regime_id" in fields:
            # A line the ground brings no water to is a bed that runs dry.
            regime = np.asarray(fields["channel_regime_id"])
            fields["channel_regime_id"] = np.where(run & (regime < 1), 3, regime)
    fields["elevation"] = elevation
    fields["is_river"], fields["lake"] = river, lake
    for name, off in (("lake_id", -1), ("lake_depth_m", 0.0), ("lake_regime_id", 0)):
        if name in fields:
            fields[name] = np.where(lake, fields[name], off)
    for name, off in (("stream_order", 0), ("channel_regime_id", 0)):
        if name in fields:
            fields[name] = np.where(river, fields[name], off)


def tile_painted(drawing: Optional[Mapping[str, Any]], window) -> Optional[Dict[str, Any]]:
    """The drawing's classes at a window's cells, as ``biomes.classify``
    follows a biome guide's, or ``None``."""
    from .map_intent import NO_READING
    if not drawing or drawing.get("earth"):
        return None
    sheet = load(drawing["path"], drawing["digest"])
    classes = sheet.get("classes")
    if classes is None:
        return None
    rows, cols = classes.shape
    width_km, height_km = float(sheet["width_km"]), float(sheet["height_km"])
    u, _ = sheet_of(np.asarray(window.x_km, dtype=float), 0.0, width_km, height_km)
    _, v = sheet_of(0.0, np.asarray(window.y_km, dtype=float), width_km, height_km)
    r = np.floor(v * rows).astype(int)
    c = np.floor(u * cols).astype(int)
    inside_r = (r >= 0) & (r < rows)
    inside_c = (c >= 0) & (c < cols)
    out = classes[np.clip(r, 0, rows - 1)[:, None], np.clip(c, 0, cols - 1)[None, :]]
    out = np.where(inside_r[:, None] & inside_c[None, :], out, NO_READING).astype(np.uint8)
    return {"classes": out, "class_ids": list(sheet.get("class_ids") or [])}


# ---------------------------------------------------------------------------
# Where a guide fights the host's climate
# ---------------------------------------------------------------------------

#: A class and the climate it will not grow in, in plain words.
FIGHTS = (
    ("desert", lambda t, p: p > 900.0,
     "Your guide paints desert, but this place gets about {rain} mm of rain a year: "
     "the desert is kept as drawn, against its climate."),
    ("forest", lambda t, p: p < 300.0 or t < -8.0,
     "Your guide paints forest, but this place is too {why} for trees ({temp} °C, "
     "{rain} mm a year): the forest is kept as drawn, against its climate."),
    ("ice", lambda t, p: t > 4.0,
     "Your guide paints ice, but this place averages {temp} °C: "
     "the ice is kept as drawn, against its climate."),
    ("tundra", lambda t, p: t > 9.0,
     "Your guide paints tundra, but this place averages {temp} °C: "
     "the tundra is kept as drawn, against its climate."),
    ("wetland", lambda t, p: p < 300.0,
     "Your guide paints wetland, but this place gets only about {rain} mm of rain a year: "
     "the wetland is kept as drawn, against its climate."),
)
#: A class counts once it covers this share of the drawn land.
FIGHT_SHARE = 0.03


def class_shares(sheet: Mapping[str, Any]) -> Dict[str, float]:
    """Each followed class's share of the drawn land, by its cover name."""
    from .map_reading import cover_class
    classes = sheet.get("classes")
    land = np.asarray(sheet["land"], dtype=bool)
    if classes is None or not land.any():
        return {}
    out: Dict[str, float] = {}
    for index, name in enumerate(sheet.get("class_ids") or []):
        share = float(((np.asarray(classes) == index) & land).sum() / land.sum())
        if share > 0:
            key = cover_class(name)
            out[key] = out.get(key, 0.0) + share
    return out


def guide_conflicts(shares: Mapping[str, float], temp_c: float, rain_mm: float) -> List[str]:
    """Plain sentences for the guide's classes the host's climate at a place
    would not grow."""
    out = []
    for name, fights, text in FIGHTS:
        if shares.get(name, 0.0) < FIGHT_SHARE or not fights(temp_c, rain_mm):
            continue
        why = "cold" if temp_c < -8.0 else "dry"
        out.append(text.format(rain=f"{rain_mm:,.0f}", temp=f"{temp_c:z.1f}", why=why))
    return out


# ---------------------------------------------------------------------------
# Versions on the host planet
# ---------------------------------------------------------------------------

def edge_aim(land: np.ndarray) -> str:
    """What the sheet's edges ask of the host round the region: islands in
    open sea, a coast, or land all round."""
    land = np.asarray(land, dtype=bool)
    edge = np.r_[land[0], land[-1], land[:, 0], land[:, -1]].mean()
    if edge < 0.05:
        return "islands"
    if edge > 0.97 and land.mean() > 0.97:
        return "interior"
    return "coast"


def _flow_rivers(height: np.ndarray, land: np.ndarray, share: float = 0.012) -> np.ndarray:
    """A sketch of where the water gathers on a version's ground: each land
    cell drains to its lowest neighbour after its hollows are filled
    (priority flood from the sea), and cells draining more than ``share`` of
    the land are rivers."""
    import heapq
    rows, cols = height.shape
    z = np.where(land, height, -1.0).astype(np.float64)
    filled = z.copy()
    done = ~land
    heap = []
    edge = np.zeros(land.shape, dtype=bool)
    edge[[0, -1], :] = True
    edge[:, [0, -1]] = True
    starts = (~land) | edge
    for r, c in zip(*np.nonzero(starts)):
        heapq.heappush(heap, (filled[r, c], int(r), int(c)))
        done[r, c] = True
    order = []
    receiver = np.full(land.shape, -1, dtype=np.int64)
    steps = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))
    while heap:
        value, r, c = heapq.heappop(heap)
        order.append(r * cols + c)
        for dr, dc in steps:
            rr, cc = r + dr, c + dc
            if 0 <= rr < rows and 0 <= cc < cols and not done[rr, cc]:
                done[rr, cc] = True
                filled[rr, cc] = max(filled[rr, cc], value + 1e-3)
                receiver[rr, cc] = r * cols + c
                heapq.heappush(heap, (filled[rr, cc], rr, cc))
    area = land.astype(np.float64).ravel()
    flat_receiver = receiver.ravel()
    for cell in reversed(order):
        to = flat_receiver[cell]
        if to >= 0:
            area[to] += area[cell]
    total = max(float(land.sum()), 1.0)
    return (area.reshape(land.shape) > share * total) & land


def preview_png(sheet: Mapping[str, Any], *, temp_c: float, rain_mm: float,
                pixels: int = 176) -> bytes:
    """A version's picture: its ground shaded and coloured by the host's
    climate at its place, the water's gathering lines and the drawn towns."""
    from PIL import Image, ImageDraw
    from .continent_views import hill_shade
    from .map_appearance import land_ramp, ramp, ramp_stops
    land = np.asarray(sheet["land"], dtype=bool)
    rows, cols = land.shape
    width_km, height_km = float(sheet["width_km"]), float(sheet["height_km"])
    # Drawn at the region's own shape, not the sheet's.
    scale = pixels / max(width_km, height_km)
    size = (max(8, int(round(width_km * scale))), max(8, int(round(height_km * scale))))
    small_land = _fit(land.astype(np.float32), size[1], size[0], "area") > 0.5
    height = _fit(np.asarray(sheet["height_m"], dtype=np.float32), size[1], size[0], "linear")
    km = max(width_km / size[0], height_km / size[1])
    px_km = max(width_km / cols, height_km / rows)
    sdf = _fit(np.asarray(sheet["sdf"], dtype=np.float32), size[1], size[0], "linear")
    signed = np.where(small_land, np.maximum(height, 1.0),
                      -np.minimum(SHELF_M, 2.0 - SEA_SLOPE_M_PER_KM * sdf * px_km))
    land_stops, sea_stops = ramp_stops("natural")
    rgb = np.where(small_land[..., None], land_ramp(signed, land_stops),
                   ramp(np.minimum(signed, 0.0), sea_stops))
    # The host's climate tints the land: dry ground browner, cold ground paler.
    dry = float(np.clip((700.0 - rain_mm) / 600.0, 0.0, 1.0))
    cold = float(np.clip((2.0 - temp_c) / 14.0, 0.0, 1.0))
    tint = np.array([196.0, 170.0, 120.0]) * dry + np.array([232.0, 238.0, 240.0]) * cold
    weight = 0.45 * dry + 0.55 * cold
    if weight > 0:
        rgb = np.where(small_land[..., None], rgb * (1 - weight) + tint / max(dry + cold, 1e-6)
                       * weight, rgb)
    shade = hill_shade(signed, km)
    rgb = rgb * np.where(small_land[..., None], (0.62 + 0.5 * shade)[..., None],
                         (0.85 + 0.25 * shade)[..., None])
    if not sheet.get("only_mine"):
        rgb[_flow_rivers(height, small_land)] = (58, 110, 170)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(image)
    for points in sheet.get("rivers") or []:
        line = [(u * size[0], v * size[1]) for u, v in points]
        # A map of hundreds of rivers keeps the ground between them in sight.
        draw.line(line, fill=(40, 92, 160), width=2 if len(sheet["rivers"]) <= 60 else 1)
    for lake in sheet.get("lakes") or []:
        draw.polygon([(u * size[0], v * size[1]) for u, v in lake["points"]],
                     fill=(58, 110, 170), outline=(40, 92, 160))
    for city in sheet.get("cities") or []:
        x, y = city["u"] * size[0], city["v"] * size[1]
        radius = 3 if city.get("kind") == "capital" else 2
        draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                     fill=(250, 247, 238), outline=(122, 32, 52))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def versions(count: int, heights: bool) -> Tuple[int, Tuple[int, ...]]:
    """How many places and which versions at each make ``count`` cards: one
    version a place when the author gave the heights, three otherwise."""
    if heights:
        return count, (0,)
    return int(math.ceil(count / len(CHARACTERS))), tuple(range(len(CHARACTERS)))


def search(world_dir: str, size: Mapping[str, Any], sheet: Mapping[str, Any], text: Any,
           latitude_band: Optional[str] = None, *, count: int = 9) -> Dict[str, Any]:
    """Versions of a drawn region on a saved host planet: places of the
    region's size whose latitude and surroundings fit the brief and the
    sheet's edges, each with its own ground when the author gave none.
    Every version keeps the drawing."""
    from . import region_worlds as rw
    reading = rw.read_aim(text, latitude_band)
    aim = dict(reading["aim"])
    aim["coast"] = edge_aim(sheet["land"])
    fields = rw.read_host(world_dir)
    places, numbers = versions(count, heights_given(sheet))
    found = rw.search_fields(fields, size, {**reading, "aim": aim}, count=places)
    shares = class_shares(sheet)
    cards = []
    small = for_cards(sheet)
    for place in found:
        for number in numbers:
            if len(cards) >= count:
                break
            peak = peak_for(place["highest_m"], number, sheet)
            version = variant(small, number, width_km=size["width_km"],
                              height_km=size["height_km"], peak_m=peak)
            picture = preview_png(version, temp_c=place["temperature_c"],
                                  rain_mm=place["precipitation_mm"])
            cards.append({
                **{k: place[k] for k in ("lat", "lon", "score", "temperature_c",
                                         "precipitation_mm", "meets", "rank")},
                "version": len(cards) + 1, "variant": number,
                "character": version["character"], "peak_m": version["peak_m"],
                "conflicts": guide_conflicts(shares, place["temperature_c"],
                                             place["precipitation_mm"]),
                "preview": "data:image/png;base64," + base64.b64encode(picture).decode("ascii")})
    aspect = sheet["source_shape"][1] / max(sheet["source_shape"][0], 1)
    region_aspect = size["width_km"] / max(size["height_km"], 1e-9)
    note = None
    if abs(math.log(aspect / region_aspect)) > math.log(1.15):
        note = (f"Your map is {aspect:.2f} : 1 and the region {region_aspect:.2f} : 1: "
                "the map is stretched to fill the region.")
    return {"size": dict(size), "label": rw.size_label(size), "reading": reading,
            "aim": aim, "drawing": sheet["digest"], "heights_given": heights_given(sheet),
            "towns": len(sheet.get("cities") or []), "rivers": len(sheet.get("rivers") or []),
            "lakes": len(sheet.get("lakes") or []),
            "not_carried": dict(sheet.get("not_carried") or {}),
            "classes": shares, "aspect_note": note, "candidates": cards}


def place_peak(world_dir: str, size: Mapping[str, Any], lat: float, lon: float) -> float:
    """The host's highest land in a window, as the search measured it."""
    from . import region_worlds as rw
    fields = rw.read_host(world_dir)
    stats = rw.window_stats(fields, [lat], [lon], size["width_km"], size["height_km"],
                            rw.window_samples(fields, size))
    return float(round(float(stats["highest"][0])))
